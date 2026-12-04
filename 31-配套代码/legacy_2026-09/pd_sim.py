"""第 31 讲配套代码：预填充与解码分离（P/D）的直观模拟。

两种部署，GPU 数量相同（2 个 worker）：
  混合部署：2 个 worker，各自同时做预填充和解码（分块预填充，每轮最多 2048 Token）；
  P/D 分离：1 个 worker 只做预填充，1 个 worker 只做解码，KV Cache 通过网络传输；
  选择性 P/D：只有长 Prompt 交给预填充 worker，短 Prompt 在解码 worker 上本地预填充
             （对应 llm-d 中按 Prompt 长度和缓存命中决定是否分离的做法）。
一轮迭代的耗时 = 基础耗时 + 解码批大小 × 单请求开销 + 本轮预填充 Token × 每 Token 开销。
混合部署中，长 Prompt 的预填充块会插进解码迭代里，拉长所有正在解码的请求的 Token 间隔（ITL）。
只依赖 Python 标准库。数字用于说明趋势。
"""
import random

BASE, PER_SEQ, PER_PREFILL_TOK = 0.012, 0.00005, 0.00004   # 秒
CHUNK = 2048                        # 分块预填充：每轮最多处理的预填充 Token
KV_XFER_PER_TOK = 2e-6              # KV 传输耗时（秒/Token），10k Token 约 20 ms
OSL = 200                           # 每个请求输出 200 个 Token
RATE, DURATION = 3.5, 300.0         # 每秒请求数，模拟时长


def workload(seed=3):
    rnd, t, reqs = random.Random(seed), 0.0, []
    while t < DURATION:
        t += rnd.expovariate(RATE)
        isl = 10000 if rnd.random() < 0.3 else 500           # 30% 为长 Prompt
        reqs.append({"arrive": t, "isl": isl})
    return reqs


class Worker:
    """一个推理 worker 的迭代式调度：每轮先推进解码，再塞入一块预填充。"""

    def __init__(self, do_prefill=True, do_decode=True):
        self.t, self.pf_queue, self.decoding = 0.0, [], []
        self.do_prefill, self.do_decode = do_prefill, do_decode

    def step(self, on_prefill_done):
        pf_tokens = 0
        if self.do_prefill and self.pf_queue:
            head = self.pf_queue[0]
            pf_tokens = min(CHUNK if self.do_decode else 16384, head["left"])
        dt = BASE + PER_SEQ * len(self.decoding) + PER_PREFILL_TOK * pf_tokens
        self.t += dt
        for r in self.decoding:                             # 本轮每个解码中的请求得到一个 Token
            r["itl"].append(dt)
            r["out"] += 1
        self.decoding = [r for r in self.decoding if r["out"] < OSL]
        if pf_tokens:
            head["left"] -= pf_tokens
            if head["left"] == 0:
                self.pf_queue.pop(0)
                on_prefill_done(head, self.t)


def simulate(mode):
    reqs = workload()
    for r in reqs:
        r.update(left=r["isl"], out=0, itl=[], ttft=None)
    if mode == "混合部署":
        ws = [Worker(), Worker()]
    elif mode == "P/D 分离":
        ws = [Worker(do_decode=False), Worker(do_prefill=False)]
    else:
        ws = [Worker(do_decode=False), Worker()]
    pending = sorted(reqs, key=lambda r: r["arrive"])
    handoff = []                                            # P/D：等待 KV 传输完成后进入解码的请求
    i = 0

    def done_colocated(w):
        def f(r, t):
            r["ttft"] = t - r["arrive"]
            w.decoding.append(r)
        return f

    def done_pd(r, t, local=False):
        if local:
            r["ttft"] = t - r["arrive"]
            ws[1].decoding.append(r)
            return
        ready = t + r["isl"] * KV_XFER_PER_TOK
        r["ttft"] = ready - r["arrive"]
        handoff.append((ready, r))

    while True:
        w = min(ws, key=lambda x: x.t)
        # 把已到达的请求分配出去
        while i < len(pending) and pending[i]["arrive"] <= w.t:
            r = pending[i]
            if mode == "混合部署":   # 发给待处理预填充最少的 worker
                tgt = min(ws, key=lambda x: sum(q["left"] for q in x.pf_queue) + 50 * len(x.decoding))
            elif mode == "P/D 分离" or r["isl"] > 2000:
                tgt = ws[0]
            else:
                tgt = ws[1]
            tgt.pf_queue.append(r)
            tgt.t = max(tgt.t, r["arrive"]) if not (tgt.pf_queue[:-1] or tgt.decoding) else tgt.t
            i += 1
        if mode != "混合部署":
            for ready, r in list(handoff):
                if ready <= ws[1].t:
                    ws[1].decoding.append(r)
                    handoff.remove((ready, r))
        idle = [x for x in ws if not x.pf_queue and not x.decoding]
        if len(idle) == len(ws) and i >= len(pending) and not handoff:
            break
        if not w.pf_queue and not w.decoding:
            nxt = [pending[i]["arrive"]] if i < len(pending) else []
            if mode != "混合部署" and w is ws[1] and handoff:
                nxt.append(min(h[0] for h in handoff))
            w.t = min(nxt) if nxt else float("inf")
            continue
        if mode == "混合部署":
            w.step(done_colocated(w))
        else:
            w.step(done_pd if w is ws[0] else (lambda r, t: done_pd(r, t, local=True)))

    itl = sorted(x for r in reqs for x in r["itl"])
    ttft = sorted(r["ttft"] for r in reqs)
    q = lambda a, p: a[int(p * (len(a) - 1))]
    return dict(itl50=q(itl, .5) * 1000, itl99=q(itl, .99) * 1000,
                ttft50=q(ttft, .5), ttft99=q(ttft, .99))


if __name__ == "__main__":
    print(f"{'部署方式':<10}{'ITL P50':>10}{'ITL P99':>10}{'TTFT P50':>11}{'TTFT P99':>11}")
    for m in ["混合部署", "P/D 分离", "选择性 P/D"]:
        s = simulate(m)
        print(f"{m:<10}{s['itl50']:>8.0f}ms{s['itl99']:>8.0f}ms{s['ttft50']:>10.2f}s{s['ttft99']:>10.2f}s")

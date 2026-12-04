"""第 30 讲配套代码：前缀缓存感知路由的模拟。

场景（参照 llm-d 公开基准的形态做了缩小）：
  8 个推理副本；150 个客户，每个客户有一段 6000 Token 的共享上下文（系统提示 + 知识库片段），
  每次提问再附加 1200 Token 的独有内容；客户的活跃度服从 Zipf 分布。
  每个副本的前缀缓存容量有限（按 LRU 淘汰），预填充速度固定，排队按 FIFO。
比较五种路由策略的首 Token 延迟与缓存命中率：
  random        随机
  least_load    选待处理工作量最少的副本
  affinity      按客户哈希固定到一个副本（只看缓存，不看负载）
  approx        按“路由历史”估计缓存位置，再结合负载打分（近似前缀感知）
  precise       知道每个副本真实的缓存内容，再结合负载打分（精确前缀感知，对应 KV 事件）
只依赖 Python 标准库。
"""
import random
from collections import OrderedDict

R, CUSTOMERS, PREFIX, SUFFIX = 8, 150, 6000, 1200
PREFILL_TPS = 10000                        # 每个副本每秒可预填充的 Token 数
CACHE_TOKENS = 110_000                     # 每个副本可缓存的前缀 Token 数
RATE, N = 13.0, 30000                       # 每秒请求数；请求总数
APPROX_TTL = 60.0


class Replica:
    def __init__(self):
        self.busy_until = 0.0
        self.cache = OrderedDict()         # 客户 → 前缀 Token 数（LRU）
        self.used = 0

    def has(self, c):
        return c in self.cache

    def touch(self, c):
        if c in self.cache:
            self.cache.move_to_end(c)
            return
        self.cache[c] = PREFIX
        self.used += PREFIX
        while self.used > CACHE_TOKENS:
            _, sz = self.cache.popitem(last=False)
            self.used -= sz


def run(policy, zipf, seed=7):
    rnd = random.Random(seed)
    weights = [1 / (i + 1) ** zipf for i in range(CUSTOMERS)]
    reps = [Replica() for _ in range(R)]
    history = {}                           # 近似索引：(客户, 副本) → 最近一次路由时间
    t, ttfts, hit_tokens, prompt_tokens = 0.0, [], 0, 0
    for _ in range(N):
        t += rnd.expovariate(RATE)
        c = rnd.choices(range(CUSTOMERS), weights)[0]
        backlog = [max(0.0, r.busy_until - t) for r in reps]   # 各副本待处理的秒数
        if policy == "random":
            i = rnd.randrange(R)
        elif policy == "least_load":
            i = min(range(R), key=lambda k: backlog[k])
        elif policy == "affinity":
            i = hash((c, 12345)) % R
        else:
            def cached(k):
                if policy == "precise":
                    return reps[k].has(c)
                return t - history.get((c, k), -1e9) < APPROX_TTL
            # 分数 = 预计首 Token 时间：排队时间 + 需要重新计算的 Token / 预填充速度
            est = lambda k: backlog[k] + (SUFFIX + (0 if cached(k) else PREFIX)) / PREFILL_TPS
            i = min(range(R), key=lambda k: (round(est(k), 3), rnd.random()))  # 平局时随机
        r = reps[i]
        hit = r.has(c)
        work = (SUFFIX + (0 if hit else PREFIX)) / PREFILL_TPS
        start = max(t, r.busy_until)
        r.busy_until = start + work
        r.touch(c)
        history[(c, i)] = t
        ttfts.append(r.busy_until - t)
        hit_tokens += PREFIX if hit else 0
        prompt_tokens += PREFIX + SUFFIX
    ttfts.sort()
    q = lambda p: ttfts[int(p * (len(ttfts) - 1))]
    return dict(mean=sum(ttfts) / len(ttfts), p90=q(.9), p99=q(.99), hit=hit_tokens / prompt_tokens)


if __name__ == "__main__":
    demand = CUSTOMERS * PREFIX / (R * CACHE_TOKENS)
    print(f"8 个副本；前缀总量 / 集群缓存容量 = {demand:.0%}；无缓存时负载约 "
          f"{RATE * (PREFIX + SUFFIX) / PREFILL_TPS / R:.0%}")
    for zipf, name in [(1.0, "客户活跃度较均匀"), (1.5, "少数客户非常活跃（热点）")]:
        print(f"\n【{name}，Zipf={zipf}】")
        print(f"{'策略':<12}{'TTFT 均值':>10}{'P90':>10}{'P99':>10}{'Token 命中率':>14}")
        for p in ["random", "least_load", "affinity", "approx", "precise"]:
            m = run(p, zipf)
            print(f"{p:<12}{m['mean']:>9.2f}s{m['p90']:>9.2f}s{m['p99']:>9.2f}s{m['hit']:>13.1%}")

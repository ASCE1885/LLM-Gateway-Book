"""第 31 讲：双 worker 的离散事件教学模型，不是 GPU 或 llm-d 实测。

预填充完成不向用户输出 Token；所有输出在后续解码迭代完成时产生。
TTFT 从到达算到第一个输出；ITL 仅记录相邻输出，共 OSL-1 个。
"""
import argparse
from collections import Counter, deque
from dataclasses import asdict, dataclass, field, replace
import hashlib
import heapq
import json
import math
from pathlib import Path
import platform
import random
import statistics

MODES = ('colocated', 'pd', 'selective')
LABELS = dict(zip(MODES, ('混合部署', 'PD 分离', '选择性 PD')))
CASES = {'baseline': 2e-6, 'slow_link': 2e-5}


@dataclass(frozen=True)
class Config:
    rate: float = 3.5
    duration: float = 300.0
    long_fraction: float = .3
    short_tokens: int = 500
    long_tokens: int = 10000
    output_tokens: int = 200
    base_seconds: float = .012
    seconds_per_decode: float = .00005
    seconds_per_prefill_token: float = .00004
    mixed_chunk: int = 2048
    pure_chunk: int = 16384
    pd_threshold: int = 2000
    transfer_seconds_per_token: float = 2e-6
    max_drain: float = 86400.0

    def validate(self):
        for name in ('rate', 'duration', 'base_seconds', 'seconds_per_prefill_token', 'max_drain'):
            value = getattr(self, name)
            if not finite(value) or value <= 0:
                raise ValueError(name + ' must be finite and positive')
        for name in ('seconds_per_decode', 'transfer_seconds_per_token'):
            value = getattr(self, name)
            if not finite(value) or value < 0:
                raise ValueError(name + ' must be finite and nonnegative')
        for name in ('short_tokens', 'long_tokens', 'output_tokens', 'mixed_chunk', 'pure_chunk'):
            if type(getattr(self, name)) is not int or getattr(self, name) <= 0:
                raise ValueError(name + ' must be a positive integer')
        if type(self.pd_threshold) is not int or self.pd_threshold < 0:
            raise ValueError('pd_threshold must be a nonnegative integer')
        if not finite(self.long_fraction) or not 0 <= self.long_fraction <= 1:
            raise ValueError('long_fraction must be in [0,1]')


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True)
class Request:
    id: int
    arrival: float
    input_tokens: int


def workload(cfg=Config(), seed=1):
    cfg.validate()
    rnd, t, requests = random.Random(seed), 0.0, []
    while True:
        t += rnd.expovariate(cfg.rate)
        if t >= cfg.duration:
            return tuple(requests)
        tokens = cfg.long_tokens if rnd.random() < cfg.long_fraction else cfg.short_tokens
        requests.append(Request(len(requests), t, tokens))


def workload_hash(requests):
    serial = [(r.id, float(r.arrival).hex(), r.input_tokens) for r in requests]
    return hashlib.sha256(json.dumps(serial, separators=(',', ':')).encode()).hexdigest()


def quantile(values, p):
    if not 0 < p <= 1:
        raise ValueError('p must be in (0,1]')
    return sorted(values)[math.ceil(p * len(values)) - 1] if values else None


@dataclass
class State:
    request: Request
    left: int
    stage: str = 'not_arrived'
    prefill_worker: int = -1
    decode_worker: int = -1
    remote: bool = False
    prefill_done: object = None
    transfer_start: object = None
    transfer_end: object = None
    first_token: object = None
    last_token: object = None
    completed_at: object = None
    out: int = 0
    token_times: list = field(default_factory=list)


@dataclass
class Worker:
    do_prefill: bool
    do_decode: bool
    prefill: deque = field(default_factory=deque)
    decoding: list = field(default_factory=list)
    busy: object = None
    kick_pending: bool = False
    iterations: int = 0
    mixed_iterations: int = 0
    busy_seconds: float = 0.0


def simulate(requests, mode, cfg=Config(), seed=1, trace=False):
    cfg.validate()
    if mode not in MODES:
        raise ValueError('unknown mode')
    previous = -1.0
    for i, r in enumerate(requests):
        if (type(r.id) is not int or r.id != i or not finite(r.arrival)
                or not 0 <= r.arrival < cfg.duration or r.arrival < previous
                or type(r.input_tokens) is not int or r.input_tokens <= 0):
            raise ValueError('invalid or unordered request')
        previous = r.arrival
    states = [State(r, r.input_tokens) for r in requests]
    workers = ([Worker(True, True), Worker(True, True)] if mode == 'colocated'
               else [Worker(True, False), Worker(mode == 'selective', True)])
    routing_random = random.Random(seed + 100003)
    events, serial, timeline = [], 0, []
    itls, completed, output_count, prefill_tokens = [], 0, 0, 0
    cutoff, link_free, transfer_count, link_busy, transfer_wait = None, 0.0, 0, 0.0, 0.0

    def push(t, kind, payload):
        nonlocal serial
        serial += 1
        priority = {'finish': 0, 'transfer': 1, 'arrival': 2, 'kick': 3}[kind]
        heapq.heappush(events, (t, priority, serial, kind, payload))

    def kick(i, t):
        w = workers[i]
        if w.busy is None and not w.kick_pending:
            w.kick_pending = True
            push(t, 'kick', i)

    def snapshot():
        counts = Counter(s.stage for s in states)
        return {name: counts[name] for name in ('prefill', 'transfer', 'decode', 'completed')}

    for r in requests:
        push(r.arrival, 'arrival', r.id)
    while events:
        t, _, _, kind, payload = heapq.heappop(events)
        if cutoff is None and t > cfg.duration:
            cutoff = snapshot()
        if t > cfg.duration + cfg.max_drain:
            raise RuntimeError('drain limit exceeded; no partial results published')
        if kind == 'arrival':
            s = states[payload]
            if mode == 'colocated':
                # Actual recorded remaining prompt work; never future completion times.
                scores = [sum(states[j].left for j in w.prefill) + 50 * len(w.decoding) for w in workers]
                best = min(scores)
                target = routing_random.choice([i for i,v in enumerate(scores) if v == best])
            else:
                target = 0 if mode == 'pd' or s.request.input_tokens > cfg.pd_threshold else 1
            s.prefill_worker = target
            s.decode_worker = target if mode == 'colocated' else 1
            s.remote = target != s.decode_worker
            s.stage = 'prefill'
            workers[target].prefill.append(payload)
            kick(target, t)
        elif kind == 'kick':
            i, w = payload, workers[payload]
            w.kick_pending = False
            if w.busy is not None or not (w.prefill or w.decoding):
                continue
            head = w.prefill[0] if w.prefill else None
            chunk = cfg.mixed_chunk if w.do_decode else cfg.pure_chunk
            tokens = min(states[head].left, chunk) if head is not None else 0
            batch = tuple(w.decoding) if w.do_decode else ()
            dt = cfg.base_seconds + cfg.seconds_per_decode * len(batch) + cfg.seconds_per_prefill_token * tokens
            w.busy = (t, head, tokens, batch)
            w.iterations += 1
            w.mixed_iterations += bool(tokens and batch)
            w.busy_seconds += dt
            push(t + dt, 'finish', i)
        elif kind == 'transfer':
            s = states[payload]
            s.stage = 'decode'
            workers[s.decode_worker].decoding.append(payload)
            kick(s.decode_worker, t)
        else:
            i, w = payload, workers[payload]
            began, head, tokens, batch = w.busy
            w.busy = None
            if trace:
                timeline.append(dict(start=began, end=t, worker=i, prefill_request=head,
                                     prefill_tokens=tokens, decode_requests=list(batch)))
            for j in batch:
                s = states[j]
                if s.first_token is None:
                    s.first_token = t
                else:
                    itls.append(t - s.last_token)
                s.last_token = t
                s.out += 1
                output_count += 1
                if trace:
                    s.token_times.append(t)
                if s.out == cfg.output_tokens:
                    s.completed_at, s.stage = t, 'completed'
                    completed += 1
            w.decoding = [j for j in w.decoding if states[j].stage != 'completed']
            if head is not None:
                s = states[head]
                s.left -= tokens
                prefill_tokens += tokens
                if s.left == 0:
                    if w.prefill.popleft() != head:
                        raise RuntimeError('prefill FIFO corrupted')
                    s.prefill_done = t
                    if s.remote:
                        s.stage = 'transfer'
                        s.transfer_start = max(t, link_free)
                        s.transfer_end = s.transfer_start + s.request.input_tokens * cfg.transfer_seconds_per_token
                        link_free = s.transfer_end
                        link_busy += s.transfer_end - s.transfer_start
                        transfer_wait += s.transfer_start - t
                        transfer_count += 1
                        push(s.transfer_end, 'transfer', head)
                    else:
                        s.stage = 'decode'
                        workers[s.decode_worker].decoding.append(head)
            kick(i, t)
    if cutoff is None:
        cutoff = snapshot()
    n = len(requests)
    if completed != n or sum(cutoff.values()) != n or output_count != n * cfg.output_tokens:
        raise RuntimeError('request or output conservation failed')
    if len(itls) != n * (cfg.output_tokens - 1) or prefill_tokens != sum(r.input_tokens for r in requests):
        raise RuntimeError('interval or input conservation failed')
    ttfts = [s.first_token - s.request.arrival for s in states]
    completions = [s.completed_at - s.request.arrival for s in states]
    result = dict(mode=mode, seed=seed, workload_sha256=workload_hash(requests), arrivals=n,
                  completed=completed, cutoff=cutoff, output_tokens=output_count, itl_count=len(itls),
                  prefill_tokens=prefill_tokens, ttft_p50=quantile(ttfts,.5), ttft_p99=quantile(ttfts,.99),
                  itl_p50=quantile(itls,.5), itl_p99=quantile(itls,.99),
                  completion_p99=quantile(completions,.99),
                  final_completion=max((s.completed_at for s in states),default=0),
                  transfer_count=transfer_count, transfer_busy_seconds=link_busy,
                  transfer_wait_seconds=transfer_wait,
                  remote_fraction=transfer_count/n if n else None,
                  per_worker=[dict(iterations=w.iterations, mixed_iterations=w.mixed_iterations,
                                   busy_seconds=w.busy_seconds) for w in workers])
    for name, pred in [('short',lambda r:r.input_tokens<=cfg.pd_threshold),('long',lambda r:r.input_tokens>cfg.pd_threshold)]:
        group=[s.first_token-s.request.arrival for s in states if pred(s.request)]
        result[name]=dict(requests=len(group),ttft_p50=quantile(group,.5),ttft_p99=quantile(group,.99))
    if trace:
        result['records'] = [dict(id=s.request.id,arrival=s.request.arrival,input_tokens=s.request.input_tokens,
            prefill_worker=s.prefill_worker, decode_worker=s.decode_worker,remote=s.remote,
            prefill_done=s.prefill_done,transfer_start=s.transfer_start,transfer_end=s.transfer_end,
            token_times=s.token_times,completed_at=s.completed_at) for s in states]
        result['timeline'] = sorted(timeline,key=lambda x:(x['start'],x['worker']))
    return result


def summarize(runs):
    rows=[]
    for case in CASES:
        for mode in MODES:
            selected=[r for r in runs if r['case']==case and r['mode']==mode]
            row=dict(case=case,mode=mode,runs=len(selected))
            for key in ('ttft_p50','ttft_p99','itl_p50','itl_p99','completion_p99','remote_fraction'):
                values=[r[key] for r in selected if r[key] is not None]
                row[key]=dict(median=statistics.median(values),min=min(values),max=max(values)) if values else None
            rows.append(row)
    return rows


def format_summary(data):
    return '\n'.join(f"{r['case']:<10} {r['mode']:<10} ITL P50/P99={1000*r['itl_p50']['median']:.2f}/{1000*r['itl_p99']['median']:.2f} ms; TTFT P50/P99={r['ttft_p50']['median']:.3f}/{r['ttft_p99']['median']:.3f} s"
                     for r in data['summary'] if r['itl_p50'] is not None)+'\n'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seconds',type=float,default=300)
    p.add_argument('--seeds',type=int,default=10)
    p.add_argument('--output',type=Path,default=Path(__file__).with_name('results.json'))
    args=p.parse_args()
    if args.seeds<=0:p.error('--seeds must be positive')
    base=Config(duration=args.seconds);base.validate()
    inputs={seed:workload(base,seed) for seed in range(1,args.seeds+1)}
    runs=[]
    for case, coefficient in CASES.items():
        cfg=replace(base,transfer_seconds_per_token=coefficient)
        for seed,requests in inputs.items():
            for mode in MODES:
                row=simulate(requests,mode,cfg,seed);row['case']=case;runs.append(row)
    data=dict(schema=2,config=asdict(base),cases=CASES,modes=MODES,labels=LABELS,
              seeds=list(inputs),python=platform.python_version(),
              source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              methodology='Common arrivals; empty start; fixed arrival window and full drain; output timestamps; nearest-rank; median and range across seeds.',
              runs=runs,summary=summarize(runs))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    staging=args.output.with_suffix(args.output.suffix+'.tmp')
    staging.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n');staging.replace(args.output)
    print(format_summary(data),end='')


if __name__=='__main__':main()

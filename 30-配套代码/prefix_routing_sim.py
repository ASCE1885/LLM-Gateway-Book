"""离散事件的预填充/缓存教学模型；不模拟 GPU、解码或真实 KV Events。

共同到达流，独立路由随机源；缓存完成时写入，事件延迟后更新索引。
调度器只读取在途数量与自身的索引，不读取未来完成时间或排队任务内容。
"""
import argparse
from bisect import bisect_left
from collections import OrderedDict, deque
from dataclasses import asdict, dataclass, field
import hashlib
import heapq
import json
import math
from pathlib import Path
import platform
import random
import statistics

POLICIES = ('random', 'least_inflight', 'affinity', 'history', 'events')
LABELS = dict(zip(POLICIES, ('随机', '最少在途', '固定亲和', '历史估计', '事件索引')))


@dataclass(frozen=True)
class Config:
    replicas: int = 8
    customers: int = 150
    prefix_tokens: int = 6000
    suffix_tokens: int = 1200
    cache_tokens: int = 110000
    prefill_tps: float = 10000.0
    rate: float = 13.0
    duration: float = 1800.0
    history_ttl: float = 60.0
    event_delay: float = 0.05
    seconds_per_inflight: float = 0.30
    max_drain: float = 86400.0

    def validate(self):
        for name in ('replicas', 'customers', 'prefix_tokens', 'suffix_tokens'):
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(name + ' must be a positive integer')
        if type(self.cache_tokens) is not int or self.cache_tokens < 0:
            raise ValueError('cache_tokens must be a nonnegative integer')
        for name in ('prefill_tps', 'rate', 'duration', 'history_ttl', 'max_drain'):
            value = getattr(self, name)
            if not finite(value) or value <= 0:
                raise ValueError(name + ' must be finite and positive')
        for name in ('event_delay', 'seconds_per_inflight'):
            value = getattr(self, name)
            if not finite(value) or value < 0:
                raise ValueError(name + ' must be finite and nonnegative')


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True)
class Request:
    id: int
    arrival: float
    customer: int


def workload_hash(requests):
    data = [(r.id, float(r.arrival).hex(), r.customer) for r in requests]
    return hashlib.sha256(json.dumps(data, separators=(',', ':')).encode()).hexdigest()


def generate_workload(cfg, zipf, seed):
    cfg.validate()
    if not finite(zipf) or zipf < 0:
        raise ValueError('zipf must be finite and nonnegative')
    rnd = random.Random(seed)
    cumulative, total = [], 0.0
    for i in range(cfg.customers):
        total += 1 / (i + 1) ** zipf
        cumulative.append(total)
    requests, t = [], 0.0
    while True:
        t += rnd.expovariate(cfg.rate)
        if t >= cfg.duration:
            break
        customer = bisect_left(cumulative, rnd.random() * total)
        requests.append(Request(len(requests), t, customer))
    return tuple(requests)


def affinity_target(customer, replicas):
    # Stable across Python processes/versions; placement is fixed across seeds.
    digest = hashlib.sha256(('customer:' + str(customer)).encode()).digest()
    return int.from_bytes(digest[:8], 'big') % replicas


class PrefixCache:
    """Equal-size whole customer prefixes; not vLLM block-level LRU."""
    def __init__(self, capacity, prefix_tokens):
        self.slots = capacity // prefix_tokens
        self.entries = OrderedDict()

    def complete(self, customer):
        """Update only after prefill completes. Return membership-change events."""
        if self.slots == 0:
            return []
        if customer in self.entries:
            self.entries.move_to_end(customer)
            return []
        changes = []
        if len(self.entries) == self.slots:
            old, _ = self.entries.popitem(last=False)
            changes.append(('remove', old))
        self.entries[customer] = None
        changes.append(('add', customer))
        return changes


@dataclass
class Replica:
    cache: PrefixCache
    queue: deque = field(default_factory=deque)
    active: object = None
    completed: int = 0
    hits: int = 0
    busy_seconds: float = 0.0

    @property
    def inflight(self):
        return len(self.queue) + (self.active is not None)


def choose(policy, customer, t, inflight, history, index, cfg, rnd):
    """No simulator truth cache, service completion time, or future arrivals here."""
    if policy == 'random':
        return rnd.randrange(cfg.replicas), None
    if policy == 'affinity':
        return affinity_target(customer, cfg.replicas), None
    if policy == 'least_inflight':
        scores, predictions = list(inflight), [None] * cfg.replicas
    else:
        predictions = [
            (t - history.get((customer, i), -math.inf) < cfg.history_ttl)
            if policy == 'history' else customer in index[i]
            for i in range(cfg.replicas)
        ]
        scores = [inflight[i] * cfg.seconds_per_inflight
                  + (cfg.suffix_tokens + (0 if predictions[i] else cfg.prefix_tokens)) / cfg.prefill_tps
                  for i in range(cfg.replicas)]
    best = min(scores)
    tied = [i for i, score in enumerate(scores) if math.isclose(score, best, abs_tol=1e-12, rel_tol=0)]
    selected = rnd.choice(tied)
    return selected, predictions[selected]


def quantile(values, p):
    if not values:
        return None
    if not 0 < p <= 1:
        raise ValueError('quantile p must be in (0, 1]')
    return sorted(values)[math.ceil(p * len(values)) - 1]


def simulate(requests, policy, cfg=Config(), seed=1, trace=False):
    cfg.validate()
    if policy not in POLICIES:
        raise ValueError('unknown policy')
    previous = -1.0
    for i, req in enumerate(requests):
        if (req.id != i or not finite(req.arrival) or not 0 <= req.arrival < cfg.duration
                or req.arrival < previous or type(req.customer) is not int
                or not 0 <= req.customer < cfg.customers):
            raise ValueError('requests must have sequential IDs, ordered arrivals, and valid customers')
        previous = req.arrival
    rnd = random.Random(seed + 1000003 + 1009 * POLICIES.index(policy))
    reps = [Replica(PrefixCache(cfg.cache_tokens, cfg.prefix_tokens)) for _ in range(cfg.replicas)]
    history, index = {}, [set() for _ in reps]
    events, serial = [], 0
    records, timeline, latencies, waits = [], [], [], []
    completed, token_hits, computed_tokens, evictions = 0, 0, 0, 0
    predicted_positive, true_positive, false_negative = 0, 0, 0
    cutoff = None
    cache_events_sent, cache_events_received = 0, 0
    final_completion = 0.0

    def push(t, kind, payload):
        nonlocal serial
        priority = {'complete': 0, 'cache': 1, 'arrival': 2}[kind]
        serial += 1
        heapq.heappush(events, (t, priority, serial, kind, payload))

    def note(t, kind, **values):
        if trace:
            timeline.append(dict(time=t, kind=kind, **values))

    def start(i, t):
        nonlocal computed_tokens
        rep = reps[i]
        if rep.active is not None or not rep.queue:
            return
        req, predicted = rep.queue.popleft()
        hit = req.customer in rep.cache.entries
        tokens = cfg.suffix_tokens + (0 if hit else cfg.prefix_tokens)
        service = tokens / cfg.prefill_tps
        rep.active = (req, t, hit, predicted)
        computed_tokens += tokens
        rep.busy_seconds += service
        push(t + service, 'complete', i)
        note(t, 'start', request=req.id, replica=i, customer=req.customer, actual_hit=hit)

    for req in requests:
        push(req.arrival, 'arrival', req)
    while events:
        t, _, _, kind, payload = heapq.heappop(events)
        if cutoff is None and t > cfg.duration:
            cutoff = dict(completed=completed, running=sum(r.active is not None for r in reps),
                          waiting=sum(len(r.queue) for r in reps))
        if t > cfg.duration + cfg.max_drain:
            raise RuntimeError('drain limit exceeded; no partial result published')
        if kind == 'arrival':
            req = payload
            i, predicted = choose(policy, req.customer, t, [r.inflight for r in reps],
                                  history, index, cfg, rnd)
            if policy == 'history':
                history[(req.customer, i)] = t  # Intentionally a dispatch assumption, not a cache event.
            reps[i].queue.append((req, predicted))
            note(t, 'route', request=req.id, replica=i, predicted_hit=predicted)
            start(i, t)
        elif kind == 'complete':
            i, rep = payload, reps[payload]
            req, began, hit, predicted = rep.active
            rep.active = None
            completed += 1
            rep.completed += 1
            rep.hits += int(hit)
            token_hits += cfg.prefix_tokens if hit else 0
            latencies.append(t - req.arrival)
            waits.append(began - req.arrival)
            final_completion = t
            if predicted is not None:
                predicted_positive += int(predicted)
                true_positive += int(predicted and hit)
                false_negative += int(not predicted and hit)
            if trace:
                records.append(dict(id=req.id, arrival=req.arrival, start=began, finish=t,
                                    replica=i, customer=req.customer, actual_hit=hit, predicted_hit=predicted))
            changes = rep.cache.complete(req.customer)
            evictions += sum(action == 'remove' for action, _ in changes)
            note(t, 'complete', request=req.id, replica=i, cache=list(rep.cache.entries))
            if policy == 'events' and changes:
                cache_events_sent += 1
                push(t + cfg.event_delay, 'cache', (i, changes))
            start(i, t)  # Same-replica FIFO; newly completed prefix is now usable.
        else:
            i, changes = payload
            for action, customer in changes:
                if action == 'add':
                    index[i].add(customer)
                else:
                    index[i].discard(customer)
            cache_events_received += 1
            note(t, 'index', replica=i, cache=sorted(index[i]))
    if cutoff is None:
        cutoff = dict(completed=completed, running=0, waiting=0)
    total = len(requests)
    if completed != total or sum(cutoff.values()) != total:
        raise RuntimeError('request conservation failed')
    prompt_tokens = total * (cfg.prefix_tokens + cfg.suffix_tokens)
    if computed_tokens + token_hits != prompt_tokens:
        raise RuntimeError('token conservation failed')
    if policy == 'events' and any(index[i] != set(r.cache.entries) for i, r in enumerate(reps)):
        raise RuntimeError('delivered index and cache diverged')
    result = dict(policy=policy, seed=seed, workload_sha256=workload_hash(requests), arrivals=total,
                  completed=completed, cutoff=cutoff, final_completion=final_completion,
                  ttft_mean=statistics.mean(latencies) if latencies else None,
                  ttft_p90=quantile(latencies, .9), ttft_p99=quantile(latencies, .99),
                  queue_p99=quantile(waits, .99), prompt_tokens=prompt_tokens,
                  hit_tokens=token_hits, computed_tokens=computed_tokens,
                  token_hit_fraction=token_hits/prompt_tokens if prompt_tokens else None,
                  evictions=evictions, predicted_positive=predicted_positive,
                  prediction_true_positive=true_positive, prediction_false_negative=false_negative,
                  prediction_false_positive=predicted_positive-true_positive,
                  cache_event_batches_sent=cache_events_sent, cache_event_batches_received=cache_events_received,
                  per_replica=[dict(completed=r.completed, hits=r.hits, busy_seconds=r.busy_seconds,
                                    final_cached_prefixes=len(r.cache.entries)) for r in reps])
    if trace:
        result.update(records=sorted(records, key=lambda r: r['id']), timeline=timeline)
    return result


def summarize(runs):
    summary = []
    for zipf in sorted({r['zipf'] for r in runs}):
        for policy in POLICIES:
            selected = [r for r in runs if r['zipf'] == zipf and r['policy'] == policy]
            row = dict(zipf=zipf, policy=policy, runs=len(selected))
            for name in ('ttft_mean', 'ttft_p90', 'ttft_p99', 'queue_p99', 'token_hit_fraction'):
                values = [r[name] for r in selected if r[name] is not None]
                row[name] = (dict(median=statistics.median(values), min=min(values), max=max(values))
                             if values else None)
            summary.append(row)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=1800)
    parser.add_argument('--seeds', type=int, default=10)
    parser.add_argument('--event-delay', type=float, default=.05)
    parser.add_argument('--output', type=Path, default=Path(__file__).with_name('results.json'))
    args = parser.parse_args()
    if args.seeds <= 0:
        parser.error('--seeds must be positive')
    cfg = Config(duration=args.seconds, event_delay=args.event_delay)
    cfg.validate()
    runs = []
    for zipf in (0.0, 1.0, 1.5):
        for seed in range(1, args.seeds + 1):
            requests = generate_workload(cfg, zipf, seed)
            for policy in POLICIES:
                row = simulate(requests, policy, cfg, seed)
                row['zipf'] = zipf
                runs.append(row)
        print('Finished Zipf=' + str(zipf), flush=True)
    data = dict(schema=2, config=asdict(cfg), python=platform.python_version(),
                source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                policies=list(POLICIES), labels=LABELS, seeds=list(range(1, args.seeds+1)),
                methodology='Empty start, fixed arrival window, drain all, nearest-rank quantiles; median and range across seeds.',
                runs=runs, summary=summarize(runs))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    staging = args.output.with_suffix(args.output.suffix + '.tmp')
    staging.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    staging.replace(args.output)
    for row in data['summary']:
        if row['ttft_p99'] is not None:
            print(f"Zipf={row['zipf']:<3} {row['policy']:<15} mean={row['ttft_mean']['median']:.3f}s "
                  f"P99={row['ttft_p99']['median']:.3f}s hit={row['token_hit_fraction']['median']:.1%}")


if __name__ == '__main__':
    main()

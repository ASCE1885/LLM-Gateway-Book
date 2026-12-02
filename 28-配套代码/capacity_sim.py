"""Finite-window queueing experiment, not a GPU/continuous-batching benchmark.

Generate one immutable workload for A/B/C. Drain every admitted request;
deferred jobs remain explicitly unresolved. Python standard library only.
"""
import argparse
from collections import deque
from dataclasses import asdict, dataclass
import hashlib
import heapq
import json
import math
from pathlib import Path
import platform
import random
import statistics


@dataclass(frozen=True)
class Config:
    slots: int = 32
    mean_service: float = 4.0
    prefill: float = 0.2
    cloud_ttft: float = 0.8
    interactive_fraction: float = 0.7
    spill_threshold: float = 1.0
    defer_threshold: float = 120.0
    batch_deadline: float = 300.0
    max_drain: float = 86400.0

    def validate(self):
        if type(self.slots) is not int or self.slots < 1:
            raise ValueError('slots must be a positive integer')
        for name, value in asdict(self).items():
            if not math.isfinite(value) or value < 0:
                raise ValueError(f'invalid {name}')
        if self.mean_service <= self.prefill or self.max_drain <= 0:
            raise ValueError('service must exceed prefill; drain must be positive')
        if not 0 <= self.interactive_fraction <= 1:
            raise ValueError('invalid interactive fraction')

    @property
    def capacity(self):
        return self.slots / self.mean_service


@dataclass(frozen=True)
class Request:
    id: int
    arrival: float
    interactive: bool
    service: float


def workload(load, horizon, seed, cfg=Config()):
    cfg.validate()
    if not math.isfinite(load) or load <= 0 or not math.isfinite(horizon) or horizon <= 0:
        raise ValueError('load and horizon must be positive and finite')
    arrivals_rng = random.Random(seed)
    attrs_rng = random.Random(seed + 1000003)
    result, now = [], 0.0
    while True:
        now += arrivals_rng.expovariate(load * cfg.capacity)
        if now >= horizon:
            break
        interactive = attrs_rng.random() < cfg.interactive_fraction
        decode = attrs_rng.lognormvariate(-0.6**2 / 2, 0.6) * (cfg.mean_service - cfg.prefill)
        result.append(Request(len(result), now, interactive, cfg.prefill + decode))
    return tuple(result)


def percentile(values, p):
    """Nearest-rank quantile, null for an empty cohort."""
    if not 0 < p <= 1:
        raise ValueError('percentile must be in (0, 1]')
    return sorted(values)[math.ceil(p * len(values)) - 1] if values else None


def fingerprint(requests):
    encoded = json.dumps([asdict(r) for r in requests], sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(encoded.encode()).hexdigest()


def simulate(requests, horizon, policy, cfg=Config(), include_records=False):
    cfg.validate()
    if policy not in ('A', 'B', 'C') or not math.isfinite(horizon) or horizon <= 0:
        raise ValueError('invalid policy or horizon')
    requests = tuple(requests)
    if any(type(r.id) is not int or r.id != i or type(r.interactive) is not bool
           or not math.isfinite(r.arrival) or not 0 <= r.arrival < horizon
           or not math.isfinite(r.service) or r.service <= cfg.prefill
           or (i and r.arrival < requests[i-1].arrival)
           for i, r in enumerate(requests)):
        raise ValueError('requests must have ordered arrivals, consecutive IDs and valid service times')
    records = [dict(id=r.id, interactive=r.interactive, arrival=r.arrival,
                    route=None, start=None, first=None, end=None) for r in requests]
    busy, fifo, urgent, batch = [], deque(), deque(), deque()

    def queue_length():
        return len(urgent) + len(batch) if policy == 'C' else len(fifo)

    def start(rid, now):
        r = requests[rid]
        records[rid].update(start=now, first=now + cfg.prefill, end=now + r.service)
        heapq.heappush(busy, (now + r.service, rid))

    def release(until):
        while busy and busy[0][0] <= until:
            now, _ = heapq.heappop(busy)
            if queue_length():
                q = (urgent if urgent else batch) if policy == 'C' else fifo
                start(q.popleft(), now)

    for r in requests:
        release(r.arrival)
        rec = records[r.id]
        if len(busy) < cfg.slots:
            rec['route'] = 'local'
            start(r.id, r.arrival)
            continue
        # Coarse estimate, NOT a deadline guarantee; ignores future priority arrivals.
        ahead = len(urgent) if policy == 'C' and r.interactive else queue_length()
        estimate = (ahead + 1) / cfg.capacity
        if policy == 'C' and not r.interactive and estimate > cfg.defer_threshold:
            rec['route'] = 'deferred'
        elif policy in ('B', 'C') and estimate > cfg.spill_threshold and (policy == 'B' or r.interactive):
            rec.update(route='cloud', start=r.arrival, first=r.arrival + cfg.cloud_ttft,
                       end=r.arrival + cfg.cloud_ttft + r.service - cfg.prefill)
        else:
            rec['route'] = 'local'
            q = (urgent if r.interactive else batch) if policy == 'C' else fifo
            q.append(r.id)

    release(horizon)
    cutoff = {
        'local_waiting': sum(r['route'] == 'local' and r['start'] is None for r in records),
        'local_running': sum(r['route'] == 'local' and r['end'] is not None and r['end'] > horizon for r in records),
        'cloud_inflight': sum(r['route'] == 'cloud' and r['end'] > horizon for r in records),
        'completed': sum(r['end'] is not None and r['end'] <= horizon for r in records),
        'deferred': sum(r['route'] == 'deferred' for r in records),
    }
    if sum(cutoff.values()) != len(requests):
        raise RuntimeError('cutoff accounting mismatch')
    while busy:
        if busy[0][0] > horizon + cfg.max_drain:
            raise RuntimeError('drain limit exceeded; no partial result published')
        release(busy[0][0])
    admitted = [r for r in records if r['route'] != 'deferred']
    if queue_length() or any(r['end'] is None for r in admitted):
        raise RuntimeError('admitted request lost')
    end = max([horizon] + [r['end'] for r in admitted])
    if end > horizon + cfg.max_drain:
        raise RuntimeError('cloud drain limit exceeded')
    groups = {}
    for label, flag in [('interactive', True), ('batch', False)]:
        cohort = [r for r in records if r['interactive'] == flag]
        served = [r for r in cohort if r['end'] is not None]
        ttfts = [r['first'] - r['arrival'] for r in served]
        latency = [r['end'] - r['arrival'] for r in served]
        on_time = sum(x <= cfg.batch_deadline for x in latency) if label == 'batch' else None
        groups[label] = dict(arrived=len(cohort), completed=len(served),
            local=sum(r['route'] == 'local' for r in cohort),
            cloud=sum(r['route'] == 'cloud' for r in cohort),
            deferred=sum(r['route'] == 'deferred' for r in cohort),
            ttft_p99=percentile(ttfts, .99), completion_p99=percentile(latency, .99),
            deadline_met=on_time,
            deadline_met_fraction=on_time / len(cohort) if label == 'batch' and cohort else None)
    counts = {route: sum(r['route'] == route for r in records) for route in ('local','cloud','deferred')}
    n = len(requests)
    result = dict(policy=policy, arrived=n, workload_sha256=fingerprint(requests),
        routes=counts, cutoff=cutoff, completed_after_drain=len(admitted),
        unresolved_deferred=counts['deferred'], drain_seconds=end-horizon,
        fractions={k:v/n if n else None for k,v in counts.items()}, groups=groups)
    if include_records:
        result['records'] = records
    return result


def summary(runs):
    result = []
    for load in sorted({r['load'] for r in runs}):
        for policy in 'ABC':
            selected = [r for r in runs if r['load'] == load and r['policy'] == policy]
            fields = {
                'interactive_p99': [r['groups']['interactive']['ttft_p99'] for r in selected],
                'batch_completion_p99': [r['groups']['batch']['completion_p99'] for r in selected],
                'batch_deadline_met_fraction': [r['groups']['batch']['deadline_met_fraction'] for r in selected],
                'cloud_fraction': [r['fractions']['cloud'] for r in selected],
                'deferred_fraction': [r['fractions']['deferred'] for r in selected],
                'batch_deferred_fraction': [r['groups']['batch']['deferred']/r['groups']['batch']['arrived'] if r['groups']['batch']['arrived'] else None for r in selected],
                'cutoff_waiting_fraction': [r['cutoff']['local_waiting']/r['arrived'] if r['arrived'] else None for r in selected],
            }
            stats = {}
            for key, values in fields.items():
                known = [x for x in values if x is not None]
                stats[key] = dict(median=statistics.median(known), min=min(known), max=max(known)) if known else dict(median=None,min=None,max=None)
            result.append(dict(load=load, policy=policy, seeds=len(selected), **stats))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=float, default=3600)
    parser.add_argument('--seeds', type=int, default=10)
    parser.add_argument('--output', type=Path, default=Path(__file__).with_name('results.json'))
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds <= 0 or args.seeds < 1:
        parser.error('seconds and seeds must be positive')
    cfg, runs = Config(), []
    for load in (.7, .9, 1.0, 1.1, 1.3):
        for seed in range(1, args.seeds + 1):
            reqs = workload(load, args.seconds, seed, cfg)
            for policy in 'ABC':
                runs.append(dict(load=load, seed=seed, **simulate(reqs, args.seconds, policy, cfg)))
        print(f'completed load {load:.0%}', flush=True)
    data = dict(schema=2, date='2026-11-28', python=platform.python_version(),
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        config=asdict(cfg), horizon_seconds=args.seconds, seeds=list(range(1,args.seeds+1)),
        quantile='nearest-rank; summary = median and min/max of per-seed values',
        runs=runs, summary=summary(runs))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + '.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    temporary.replace(args.output)
    for row in data['summary']:
        print(f"{row['load']:.0%} {row['policy']}: interactive P99={row['interactive_p99']['median']:.2f}s; "
              f"cloud={row['cloud_fraction']['median']:.2%}; deferred={row['deferred_fraction']['median']:.2%}")


if __name__ == '__main__':
    main()

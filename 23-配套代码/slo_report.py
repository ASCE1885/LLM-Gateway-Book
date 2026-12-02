"""第 23 讲：离线合成数据上的时延、请求结果与 SLO 统计。

只依赖标准库。输入是每个逻辑请求的一条去重结果事实，不是原始 HTTP/SSE 日志。
分类依赖已核实的契约与证据；示例不实现鉴权、配额检测、取消识别或生产归因。
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path


class State(str, Enum):
    GOOD = "good"
    BAD = "bad"
    EXCLUDED = "excluded"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Timing:
    ttft_s: float | None
    tpot_s: float | None
    max_gap_s: float | None
    e2e_s: float | None
    tpot_applicable: bool = True
    gap_applicable: bool = True

    def __post_init__(self):
        for value in (self.ttft_s, self.tpot_s, self.max_gap_s, self.e2e_s):
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError("latencies must be finite and nonnegative")
        if self.ttft_s is not None and self.e2e_s is not None and self.ttft_s > self.e2e_s:
            raise ValueError("first content cannot follow completion")
        if not self.tpot_applicable and self.tpot_s is not None:
            raise ValueError("not-applicable TPOT cannot contain a value")
        if not self.gap_applicable and self.max_gap_s is not None:
            raise ValueError("not-applicable gap cannot contain a value")


def measure_content(start_s, content_times_s, finish_s, output_tokens, *, complete=True,
                    token_scope_matches=True):
    """同一测量位置的首尾内容近似值。输入只包含指定类型的有效内容事件。

    finish_s 是选定请求完成边界，可能晚于末内容；这部分不加入 TPOT。
    未知 Token 数、范围不匹配或中断时不计算正常 TPOT；不是零。
    """
    times = tuple(content_times_s)
    if not all(math.isfinite(v) for v in (start_s, finish_s, *times)):
        raise ValueError("timestamps must be finite")
    if finish_s < start_s or any(v < start_s or v > finish_s for v in times):
        raise ValueError("timestamps outside request interval")
    if any(b < a for a, b in zip(times, times[1:])):
        raise ValueError("content events must be ordered")
    if output_tokens is not None and (type(output_tokens) is not int or output_tokens < 0):
        raise ValueError("output token count must be a nonnegative integer or None")
    if output_tokens == 0 and times and token_scope_matches:
        raise ValueError("content present with zero matching tokens")
    gaps = tuple(b-a for a, b in zip(times, times[1:]))
    applicable = not (output_tokens is not None and output_tokens <= 1 and token_scope_matches)
    tpot = ((times[-1]-times[0])/(output_tokens-1)
            if complete and token_scope_matches and times and output_tokens is not None and output_tokens > 1
            else None)
    return Timing(times[0]-start_s if times else None, tpot,
                  max(gaps) if gaps else None, finish_s-start_s,
                  tpot_applicable=applicable, gap_applicable=len(times) > 1)


@dataclass(frozen=True)
class Request:
    request_id: str
    outcome: str
    stage: str = "unknown"
    http_status: int | None = None
    evidence: str | None = None
    timing: Timing | None = None
    bucket: str = "short"
    model: str = "example"
    attempts: int = 1
    # 只有已证实违反该请求的服务截止条件，才设 True。
    deadline_breached: bool = False


@dataclass(frozen=True)
class Contract:
    # 本例统计“契约范围内完整回答”的服务。预期策略拒绝单独排除并公开数量。
    exclude_expected_policy: bool = True
    short_ttft_s: float = 2.0
    long_ttft_s: float = 6.0
    tpot_s: float = 0.060
    max_gap_s: float = 0.500
    e2e_s: float = 60.0
    target: float = 0.99

    def __post_init__(self):
        if not 0 < self.target < 1:
            raise ValueError("target must be between 0 and 1")
        if any(not math.isfinite(v) or v <= 0 for v in
               (self.short_ttft_s, self.long_ttft_s, self.tpot_s, self.max_gap_s, self.e2e_s)):
            raise ValueError("thresholds must be positive and finite")


@dataclass(frozen=True)
class Decision:
    state: State
    reason: str


# 结果表示交付失败，stage/evidence 另用于定位，不在此强行指定责任团队。
FAILURE_OUTCOMES = {"invalid_request", "auth_failed", "quota_rejected", "upstream_limited",
                    "overloaded", "upstream_error", "timeout", "stream_interrupted",
                    "truncated", "schema_invalid", "empty_answer", "policy_refused"}


def timing_checks(request, contract):
    timing = request.timing
    if timing is None:
        return []
    ttft_limit = {"short": contract.short_ttft_s, "long": contract.long_ttft_s}.get(request.bucket)
    checks = [("ttft", timing.ttft_s, ttft_limit), ("e2e", timing.e2e_s, contract.e2e_s)]
    if timing.tpot_applicable:
        checks.append(("tpot", timing.tpot_s, contract.tpot_s))
    if timing.gap_applicable:
        checks.append(("max_gap", timing.max_gap_s, contract.max_gap_s))
    return checks


def classify(request, contract=Contract()):
    """分类最终逻辑请求；已恢复的失败尝试不会再次成为请求级失败。"""
    if request.attempts < 1:
        raise ValueError("attempts must be positive")
    excluded = {
        ("invalid_request", "admission", "caller_input_invalid"): "caller_input_invalid",
        ("auth_failed", "admission", "caller_credential_invalid"): "caller_credential_invalid",
        ("quota_rejected", "admission", "caller_contract_quota_exceeded"): "caller_contract_quota_exceeded",
    }
    key = (request.outcome, request.stage, request.evidence)
    if key in excluded:
        return Decision(State.EXCLUDED, excluded[key])
    if (request.outcome == "policy_refused" and request.evidence == "expected_policy_denial"
            and contract.exclude_expected_policy):
        return Decision(State.EXCLUDED, "expected_policy_denial")
    if request.deadline_breached:
        return Decision(State.BAD, "service_deadline_breached")
    if request.outcome == "cancelled":
        if any(value is not None and limit is not None and value > limit
               for _, value, limit in timing_checks(request, contract)):
            return Decision(State.BAD, "latency_breached_before_cancel")
        if request.evidence == "voluntary_before_slo_no_service_failure":
            return Decision(State.EXCLUDED, "verified_voluntary_cancel")
        if request.evidence == "abandoned_due_to_service_failure":
            return Decision(State.BAD, "service_induced_abandonment")
        return Decision(State.UNKNOWN, "cancellation_cause_unconfirmed")
    if request.outcome == "complete":
        return Decision(State.GOOD, "complete_result")
    if request.outcome in FAILURE_OUTCOMES:
        return Decision(State.BAD, request.outcome)
    # 未识别结果、资格待确认和未完成记录均可留在待确认池，不静默排除。
    return Decision(State.UNKNOWN, "unconfirmed_result")


def slo_decision(request, contract=Contract()):
    decision = classify(request, contract)
    if decision.state != State.GOOD:
        return decision
    timing = request.timing
    if timing is None:
        return Decision(State.UNKNOWN, "missing_timing")
    checks = timing_checks(request, contract)
    # 已知超标优先于缺失值：不能因为另一项丢失而隐藏已确认的不达标。
    for name, value, limit in checks:
        if value is not None and limit is not None and value > limit:
            return Decision(State.BAD, name + "_exceeded")
    if any(value is None or limit is None for _, value, limit in checks):
        return Decision(State.UNKNOWN, "incomplete_measurement")
    return Decision(State.GOOD, "all_applicable_conditions_met")


def percentile(values, p):
    """最近秩法：排序后第 ceil(p*n/100) 项，p=0 取最小值；空样本返回 None。"""
    if not 0 <= p <= 100:
        raise ValueError("percentile must lie in [0, 100]")
    xs = sorted(values)
    if not all(math.isfinite(v) for v in xs):
        raise ValueError("samples must be finite")
    return xs[max(0, math.ceil(p*len(xs)/100)-1)] if xs else None


def aggregate(requests, *, composite=False, contract=Contract()):
    ids = [r.request_id for r in requests]
    if any(not i for i in ids) or len(ids) != len(set(ids)):
        raise ValueError("one unique final record per logical request is required")
    choose = slo_decision if composite else classify
    decisions = [choose(r, contract) for r in requests]
    counts = Counter(d.state.value for d in decisions)
    counts = {state.value: counts[state.value] for state in State}
    included = counts["good"] + counts["bad"] + counts["unknown"]
    # 待确认保留在保守分母里；同时公开上下界与覆盖率，不输出伪精确可用性。
    lower = counts["good"]/included if included else None
    upper = (counts["good"]+counts["unknown"])/included if included else None
    return {"total": len(requests), **counts, "included_or_pending": included,
            "good_ratio_lower": lower, "good_ratio_upper": upper,
            "decision_coverage": (counts["good"]+counts["bad"])/included if included else None,
            "excluded_by_reason": dict(Counter(d.reason for d in decisions if d.state == State.EXCLUDED))}


def burn_rate(bad, included, target):
    if type(bad) is not int or type(included) is not int or not 0 <= bad <= included or not 0 < target < 1:
        raise ValueError("invalid counts or target")
    return (bad/included)/(1-target) if included else None


def paired_workload(n=20000, seed=7):
    """同一批合成已完成请求的配对对照：仅改变 large/long 的首内容耗时。"""
    rng = random.Random(seed)
    before, after = [], []
    for i in range(n):
        model = rng.choices(["small", "large"], [0.6, 0.4])[0]
        long_ctx = rng.random() < .15
        tokens_in = rng.randint(9000, 30000) if long_ctx else rng.randint(200, 3000)
        tokens_out = rng.randint(50, 800)
        per_k = .035 if model == "small" else .09
        ttft = .15 + tokens_in/1000*per_k*rng.lognormvariate(0, .35)
        tpot = (.018 if model == "small" else .040)*rng.lognormvariate(0, .25)
        # 本组构造为均匀输出，故最大间隔等于 TPOT；不是从真实日志推断。
        timing = Timing(ttft, tpot, tpot, ttft+tpot*(tokens_out-1))
        request = Request(f"before-{i}", "complete", "gateway", 200, timing=timing,
                          bucket="long" if long_ctx else "short", model=model)
        factor = 2.2 if model == "large" and long_ctx else 1
        changed = replace(timing, ttft_s=ttft*factor, e2e_s=timing.e2e_s+ttft*(factor-1))
        before.append(request)
        after.append(replace(request, request_id=f"after-{i}", timing=changed))
    return before, after


def summarize_groups(before, after):
    rows = []
    for label, model, bucket in [("整体", None, None)] + [
            (f"{m}/{b}", m, b) for m in ("small", "large") for b in ("short", "long")]:
        for period, requests in ((1, before), (2, after)):
            selected = [r for r in requests if (model is None or r.model == model)
                        and (bucket is None or r.bucket == bucket)]
            xs = [r.timing.ttft_s for r in selected if r.timing and r.timing.ttft_s is not None]
            stats = aggregate(selected, composite=True)
            rows.append({"group": label, "period": period, "count": len(selected),
                         "share": len(selected)/len(requests) if requests else None,
                         "mean_ttft": math.fsum(xs)/len(xs) if xs else None,
                         "p50_ttft": percentile(xs, 50), "p95_ttft": percentile(xs, 95),
                         "good_ratio": stats["good_ratio_lower"]})
    return rows


def stall_example():
    gaps = [.03]*199
    gaps[120] = 3.0
    times = [.5]
    for gap in gaps:
        times.append(times[-1]+gap)
    timing = measure_content(0, times, times[-1]+.2, 200)
    request = Request("stall", "complete", "gateway", 200, timing=timing)
    return {"output_tokens": 200, "gap_count": len(gaps), "tpot_ms": timing.tpot_s*1000,
            "p50_gap_ms": percentile(gaps, 50)*1000, "p95_gap_ms": percentile(gaps, 95)*1000,
            "p99_gap_ms": percentile(gaps, 99)*1000, "max_gap_ms": max(gaps)*1000,
            "composite_state": slo_decision(request).state.value}


def outcome_fixture():
    # 与原稿相同的 10000 条构成；新契约要求完整回答，故 120 条截断计入失败。
    groups = [
        (9400, "complete", "gateway", 200, None),
        (120, "truncated", "upstream", 200, None),
        (90, "invalid_request", "admission", 400, "caller_input_invalid"),
        (60, "auth_failed", "admission", 401, "caller_credential_invalid"),
        (110, "quota_rejected", "admission", 429, "caller_contract_quota_exceeded"),
        (70, "upstream_limited", "upstream", 429, None),
        (40, "overloaded", "upstream", 529, None),
        (15, "upstream_error", "upstream", 500, None),
        (25, "timeout", "unknown", 504, None),
        (20, "stream_interrupted", "transport", 200, None),
        (35, "policy_refused", "gateway", 200, "expected_policy_denial"),
        (10, "policy_refused", "upstream", 200, "expected_policy_denial"),
        (5, "schema_invalid", "validation", 200, None),
    ]
    return [Request(f"result-{k}-{i}", outcome, stage, status, evidence)
            for k, (n, outcome, stage, status, evidence) in enumerate(groups) for i in range(n)]


def build_report():
    before, after = paired_workload()
    outcomes = outcome_fixture()
    return {"schema_version": 1, "seed": 7, "requests_per_period": len(before),
            "contract": {"result": "complete_answer", "scope": "verified contract-eligible requests",
                         "excluded": "verified caller invalidity, quota excess, expected policy denial",
                         "short_ttft_s": 2, "long_ttft_s": 6, "tpot_s": .060,
                         "max_gap_s": .500, "e2e_s": 60, "target": .99},
            "groups": summarize_groups(before, after), "stall": stall_example(),
            "outcomes": aggregate(outcomes),
            "http_2xx_ratio": sum(r.http_status is not None and 200 <= r.http_status < 300
                                   for r in outcomes)/len(outcomes),
            "burn_example": {"target": .99, "included": 10000, "bad": 300,
                             "burn_rate": burn_rate(300, 10000, .99)}}


def print_report(report):
    print("== 一、同一批请求的配对对照（单位：秒；全部为合成已完成请求）")
    print("分组           窗口      n      占比     均值     P50     P95   复合达标率")
    for row in report["groups"]:
        print(f"{row['group']:<13} {row['period']}  {row['count']:6}  {row['share']:6.2%}  "
              f"{row['mean_ttft']:6.2f}  {row['p50_ttft']:6.2f}  {row['p95_ttft']:6.2f}  {row['good_ratio']:8.1%}")
    stall = report["stall"]
    print("\n== 二、一次停顿：平均与 P99 都可能掩盖")
    print(f"TPOT={stall['tpot_ms']:.0f} ms；间隔 P50/P95/P99="
          f"{stall['p50_gap_ms']:.0f}/{stall['p95_gap_ms']:.0f}/{stall['p99_gap_ms']:.0f} ms；"
          f"最大间隔={stall['max_gap_ms']:.0f} ms；复合判定={stall['composite_state']}")
    stats = report["outcomes"]
    print("\n== 三、完整回答契约下的结果统计（与上面的时延样本集独立）")
    for key in ("total", "good", "bad", "excluded", "unknown", "included_or_pending"):
        print(f"{key}={stats[key]}")
    print(f"HTTP 2xx 比例={report['http_2xx_ratio']:.2%}")
    print(f"契约内完整交付率={stats['good_ratio_lower']:.2%}；判定覆盖率={stats['decision_coverage']:.2%}")
    print("排除原因：", stats["excluded_by_reason"])
    print(f"\n== 四、燃烧率：99% 目标，3% 不达标 → {report['burn_example']['burn_rate']:.1f} 倍")
    print("未知结果保留在保守分母中并展示上下界；无流量返回 None，不显示为 100%。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, help="可选：保存本次合成实验结果")
    args = parser.parse_args()
    report = build_report()
    print_report(report)
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

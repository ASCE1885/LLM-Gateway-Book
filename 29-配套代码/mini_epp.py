"""第 29 讲：纯内存调度算法演示，不是 ext_proc gRPC 服务器。

服务资格 → 指标检查与容量准入 → 打分 → 有序候选列表。
Policy 来自可信服务端配置；prefix_hits 来自内部索引的合成估计。
没有 Kubernetes 发现、指标采集、动态加载、并发预留、等待或重试执行。
"""
from dataclasses import dataclass, field
import math
from typing import Dict, FrozenSet, Optional, Sequence, Tuple


@dataclass(frozen=True)
class Endpoint:
    addr: str
    base_model: str
    waiting: Optional[int]
    kv_util: Optional[float]       # 归一化到 0～1，不是 GPU 计算利用率
    metrics_age_s: Optional[float] = 0.0
    servable_loras: FrozenSet[str] = frozenset()  # 已配置且获准服务/加载
    loaded_loras: FrozenSet[str] = frozenset()    # 当前已驻留；只影响偏好
    ready: bool = True


@dataclass(frozen=True)
class Request:
    model: str                   # 已解析的基础模型或适配器名
    prefix_hits: Dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Policy:
    base_model: str = "qwen3-32b"
    allowed_loras: FrozenSet[str] = frozenset({"sql-lora", "legal-lora"})
    sheddable: bool = False       # 由认证后的服务端策略决定，不接受调用方自报
    queue_limit: int = 20         # 教学阈值；达到上限不再接纳
    kv_limit: float = 0.95
    max_metrics_age_s: float = 5.0
    fallbacks: int = 2


@dataclass(frozen=True)
class Decision:
    status: int                  # 200 仅表示选出端点，不表示推理请求成功
    reason: str
    endpoints: Tuple[str, ...] = ()
    scores: Dict[str, float] = field(default_factory=dict)

    @property
    def endpoint_header(self):
        return ",".join(self.endpoints) if self.endpoints else None


def finite_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def validate_policy(policy):
    if not policy.base_model or policy.base_model in policy.allowed_loras:
        raise ValueError("基础模型与适配器目录必须明确且不重名")
    if type(policy.queue_limit) is not int or policy.queue_limit <= 0:
        raise ValueError("queue_limit 必须是正整数")
    if not finite_number(policy.kv_limit) or not 0 < policy.kv_limit <= 1:
        raise ValueError("kv_limit 必须在 (0, 1] 内")
    if (not finite_number(policy.max_metrics_age_s)
            or policy.max_metrics_age_s < 0):
        raise ValueError("指标最大年龄必须是非负有限数")
    if type(policy.fallbacks) is not int or policy.fallbacks < 0:
        raise ValueError("fallbacks 必须是非负整数")
    if type(policy.sheddable) is not bool:
        raise ValueError("sheddable 必须是服务端确定的布尔值")


def metrics_usable(endpoint, policy):
    return (type(endpoint.waiting) is int and endpoint.waiting >= 0
            and finite_number(endpoint.kv_util) and 0 <= endpoint.kv_util <= 1
            and finite_number(endpoint.metrics_age_s)
            and 0 <= endpoint.metrics_age_s <= policy.max_metrics_age_s)


def score(req, endpoint, policy, adapter):
    # 权重仅用于演示，分数不是毫秒，也未测得缓存收益。
    queue = 1 - endpoint.waiting / policy.queue_limit
    kv = 1 - endpoint.kv_util
    prefix = req.prefix_hits.get(endpoint.addr, 0.0)
    if not finite_number(prefix) or not 0 <= prefix <= 1:
        prefix = 0.0             # 可选估计无效时取消亲和加分
    resident = 1.0 if adapter in endpoint.loaded_loras else 0.0
    return queue + kv + 2.0 * prefix + 1.5 * resident


def pick(req: Request, endpoints: Sequence[Endpoint], policy: Policy = Policy(),
         subset: Optional[FrozenSet[str]] = None) -> Decision:
    """只对当前池的输入快照决策；subset=None 与空集合严格区分。

    无并发预留，不能用多次独立调用证明生产容量上限得到保证。
    """
    validate_policy(policy)
    if len({e.addr for e in endpoints}) != len(endpoints):
        raise ValueError("同一池的端点地址不能重复")
    if req.model == policy.base_model:
        adapter = None
    elif req.model in policy.allowed_loras:
        adapter = req.model
    else:
        # 本例的入口校验约定，不是 Endpoint Picker 协议强制的状态码。
        return Decision(400, "unknown_or_disallowed_model")

    # 不因空子集、缓存分数或负载高低而放宽服务资格。
    eligible = [e for e in endpoints
                if (subset is None or e.addr in subset)
                and e.ready and e.base_model == policy.base_model
                and (adapter is None or adapter in e.servable_loras)]
    if not eligible:
        return Decision(503, "no_eligible_endpoint")

    known = [e for e in eligible if metrics_usable(e, policy)]
    if not known:
        return Decision(503, "metrics_unavailable")
    admitted = [e for e in known
                if e.waiting < policy.queue_limit and e.kv_util < policy.kv_limit]
    if not admitted:
        if policy.sheddable:
            return Decision(429, "shed_at_capacity")
        # 本例不实现等待队列；非可丢弃请求也不无界放行。
        return Decision(503, "capacity_exhausted")

    scores = {e.addr: score(req, e, policy, adapter) for e in admitted}
    ordered = sorted(admitted, key=lambda e: (-scores[e.addr], e.addr))
    selected = tuple(e.addr for e in ordered[:1 + policy.fallbacks])
    return Decision(200, "selected", selected, scores)


def demo_cases():
    model = "qwen3-32b"
    sql = frozenset({"sql-lora"})
    legal = frozenset({"legal-lora"})
    pool = [
        Endpoint("10.0.0.11:8000", model, 2, 0.55, servable_loras=sql, loaded_loras=sql),
        Endpoint("10.0.0.12:8000", model, 9, 0.88, servable_loras=sql),
        Endpoint("10.0.0.13:8000", model, 0, 0.30, servable_loras=legal, loaded_loras=legal),
        Endpoint("10.0.0.14:8000", model, 25, 0.97, servable_loras=sql, loaded_loras=sql),
    ]
    busy = [Endpoint("10.0.1.11:8000", model, 1000, 0.999)]
    stale = [Endpoint("10.0.2.11:8000", model, 0, 0.1, metrics_age_s=10)]
    return [
        ("普通请求", pick(Request(model), pool)),
        ("合成前缀估计：副本 12 命中 90%", pick(Request(model, {pool[1].addr: 0.9}), pool)),
        ("sql-lora：11 已加载，12 获准按需加载", pick(Request("sql-lora"), pool)),
        ("未知或未获准的模型", pick(Request("private-lora"), pool)),
        ("显式空候选子集", pick(Request(model), pool, subset=frozenset())),
        ("全部饱和：可丢弃请求", pick(Request(model), busy, Policy(sheddable=True))),
        ("全部饱和：非可丢弃请求", pick(Request(model), busy)),
        ("全部指标过期", pick(Request(model), stale)),
        ("没有就绪副本", pick(Request(model), [Endpoint("10.0.3.11:8000", model, 0, 0.1, ready=False)])),
    ]


def format_demo():
    lines = []
    for name, result in demo_cases():
        lines.append(name)
        lines.append(f"  → {result.status} {result.reason}")
        if result.endpoints:
            lines.append(f"  候选：{result.endpoint_header}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(format_demo(), end="")

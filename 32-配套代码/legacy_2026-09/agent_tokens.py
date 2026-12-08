"""第 32 讲配套代码：一个 Agent 任务到底消耗多少 Token？

模型：每一步把“系统提示 + 工具定义 + 全部历史”作为输入，输出一次思考与工具调用；
工具结果再追加进历史。与一次普通对话相比，输入 Token 随步数近似平方增长。
价格为示意值（每百万 Token）：输入 1.0，缓存命中的输入 0.1，输出 4.0。
第二部分演示“失控循环”：Agent 反复调用同一个工具，网关如何用任务级预算和重复检测叫停。
只依赖 Python 标准库。
"""
import hashlib

SYSTEM, TOOLS_DEF = 3000, 2000          # 系统提示、工具定义的 Token 数
STEP_OUT, TOOL_RESULT = 300, 800        # 每步输出、每次工具结果的 Token 数
P_IN, P_CACHED, P_OUT = 1.0, 0.1, 4.0   # 每百万 Token 的价格（示意）


def task(steps, cache=True):
    hist, total_in, cached_in, total_out = 0, 0, 0, 0
    for i in range(steps):
        prompt = SYSTEM + TOOLS_DEF + hist
        total_in += prompt
        if cache and i > 0:             # 除最新追加的部分外，前缀都能命中缓存
            cached_in += prompt - (STEP_OUT + TOOL_RESULT)
        total_out += STEP_OUT
        hist += STEP_OUT + TOOL_RESULT
    cost = ((total_in - cached_in) * P_IN + cached_in * P_CACHED + total_out * P_OUT) / 1e6
    return total_in, total_out, cached_in, cost


def chat_turn():
    return SYSTEM + 500, 400, 0, ((SYSTEM + 500) * P_IN + 400 * P_OUT) / 1e6


print("== 一、一次对话与一个 Agent 任务")
i, o, _, c = chat_turn()
print(f"{'一次普通对话':<16} 输入 {i:>9,}  输出 {o:>6,}  成本 ${c:.4f}")
for n in (10, 30, 60):
    i, o, ci, c0 = task(n, cache=False)
    _, _, ci, c1 = task(n, cache=True)
    print(f"{f'Agent 任务 {n} 步':<14} 输入 {i:>9,}  输出 {o:>6,}  成本 ${c0:.4f}（无缓存） / "
          f"${c1:.4f}（缓存命中 {ci / i:.0%}）")

print("\n== 二、失控循环：网关的任务级护栏")


class TaskGuard:
    def __init__(self, budget_usd=0.50, max_steps=40, max_repeats=3):
        self.budget, self.max_steps, self.max_repeats = budget_usd, max_steps, max_repeats
        self.spent, self.steps, self.seen = 0.0, 0, {}

    def check(self, step_cost, tool_name, tool_args):
        self.steps += 1
        self.spent += step_cost
        key = hashlib.sha256(f"{tool_name}:{tool_args}".encode()).hexdigest()[:12]
        self.seen[key] = self.seen.get(key, 0) + 1
        if self.seen[key] > self.max_repeats:
            return f"拦截：同一工具调用重复 {self.seen[key]} 次（{tool_name}）"
        if self.steps > self.max_steps:
            return f"拦截：超过最大步数 {self.max_steps}"
        if self.spent > self.budget:
            return f"拦截：任务花费 ${self.spent:.4f} 超出预算 ${self.budget}"
        return None


g, hist = TaskGuard(), 0
for step in range(1, 200):
    prompt = SYSTEM + TOOLS_DEF + hist
    cost = (prompt * P_IN + STEP_OUT * P_OUT) / 1e6
    # 前 8 步正常，之后 Agent 陷入循环：反复用相同参数调用 search
    name, args = ("search", "q=库存 SKU-42") if step > 8 else ("step", str(step))
    verdict = g.check(cost, name, args)
    hist += STEP_OUT + TOOL_RESULT
    if verdict:
        print(f"第 {step} 步 {verdict}；此时已花费 ${g.spent:.4f}")
        break

g2, hist = TaskGuard(max_repeats=10 ** 9), 0     # 只靠预算兜底
for step in range(1, 200):
    prompt = SYSTEM + TOOLS_DEF + hist
    verdict = g2.check((prompt * P_IN + STEP_OUT * P_OUT) / 1e6, "search", "q=库存 SKU-42")
    hist += STEP_OUT + TOOL_RESULT
    if verdict:
        print(f"（若没有重复检测，只靠预算）第 {step} 步 {verdict}")
        break

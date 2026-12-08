"""第 32 讲：完整历史的 Token 算例，以及调用前预留 / 调用后结算。

仅为离线教学代码；不调用模型或工具，不实现认证、持久化或跨进程账本。
"""
import argparse
from collections import deque
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import platform
from threading import RLock

D = Decimal
SYSTEM, TOOLS_DEF = 3000, 2000
STEP_OUT, TOOL_RESULT = 300, 800
P_IN, P_CACHED, P_OUT = D('1.0'), D('0.1'), D('4.0')  # USD / million tokens


def integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(name + ' must be an integer >= ' + str(minimum))
    return value


def amount(value):
    if isinstance(value, bool):
        raise ValueError('invalid monetary value')
    try:
        result = D(str(value))
    except Exception as exc:
        raise ValueError('invalid monetary value') from exc
    if not result.is_finite() or result < 0:
        raise ValueError('amount must be finite and nonnegative')
    return result


def cost(input_tokens, output_tokens, cached_tokens=0):
    for name, value in [('input', input_tokens), ('output', output_tokens), ('cached', cached_tokens)]:
        integer(value, name)
    if cached_tokens > input_tokens:
        raise ValueError('cached tokens exceed input')
    return ((input_tokens-cached_tokens)*P_IN + cached_tokens*P_CACHED + output_tokens*P_OUT)/D(1000000)


def task(steps):
    """All previous input prefixes hit; new suffix and first input pay base price."""
    integer(steps, 'steps')
    total, cached, output, last = 0, 0, 0, 0
    for i in range(steps):
        last = SYSTEM + TOOLS_DEF + i*(STEP_OUT+TOOL_RESULT)
        total += last
        if i:
            cached += last-(STEP_OUT+TOOL_RESULT)
        output += STEP_OUT
    no_cache, ideal = cost(total, output), cost(total, output, cached)
    return dict(steps=steps, input_tokens=total, output_tokens=output, last_prompt_tokens=last,
                cached_tokens=cached, cache_fraction=cached/total if total else None,
                no_cache_usd=str(no_cache), ideal_cache_usd=str(ideal),
                saving_fraction=float(1-ideal/no_cache) if no_cache else None)


class PolicyStop(Exception):
    """A policy decision, distinct from invalid input or a duplicate settlement."""


class BudgetLedger:
    """One trusted root task, shared by child calls. Atomic within this process only.

    Call IDs identify attempts and must not be reused. Unknown usage keeps its
    reservation; settle it when evidence arrives. Stop blocks new reservations,
    but existing work can still be settled. This class does not cancel that work.
    """
    def __init__(self, budget_usd='0.50'):
        self.budget = amount(budget_usd)
        self.spent = D(0)
        self.pending, self.used = {}, set()
        self.stopped = None
        self.lock = RLock()

    def reserve(self, call_id, upper_usd):
        upper = amount(upper_usd)
        if not isinstance(call_id, str) or not call_id:
            raise ValueError('call_id is required')
        with self.lock:
            if call_id in self.used:
                raise ValueError('call_id already used')
            if self.stopped:
                raise PolicyStop(self.stopped)
            if self.spent + sum(self.pending.values(), D(0)) + upper > self.budget:
                raise PolicyStop('budget')
            self.pending[call_id] = upper
            self.used.add(call_id)

    def settle(self, call_id, actual_usd):
        actual = amount(actual_usd)
        with self.lock:
            if call_id not in self.pending:
                raise ValueError('unknown or already settled call')
            reserved = self.pending.pop(call_id)
            self.spent += actual
            # A bound violation is evidence to stop, not permission to hide usage.
            if actual > reserved:
                self.stopped = self.stopped or 'estimate_overrun'
            return actual > reserved

    def release_undispatched(self, call_id, *, confirmed=False):
        """Only when the caller has confirmed that dispatch never happened."""
        if confirmed is not True:
            raise ValueError('dispatch status must be confirmed')
        with self.lock:
            if call_id not in self.pending:
                raise ValueError('unknown or completed call')
            del self.pending[call_id]

    def stop(self, reason):
        with self.lock:
            self.stopped = self.stopped or reason

    def snapshot(self):
        with self.lock:
            reserved = sum(self.pending.values(), D(0))
            return dict(budget_usd=str(self.budget), spent_usd=str(self.spent),
                        reserved_usd=str(reserved), available_usd=str(self.budget-self.spent-reserved),
                        pending_calls=len(self.pending), stopped=self.stopped)


def canonical_arguments(args):
    """Canonicalize JSON objects, preserving array order and value types.

    No semantic equivalence inference (e.g. 1 versus 1.0 or whitespace in strings).
    """
    def validate(value):
        if value is None or type(value) in (str, bool, int):
            return
        if type(value) is float:
            if not D(str(value)).is_finite():
                raise ValueError('non-finite JSON number')
            return
        if type(value) is list:
            for item in value: validate(item)
            return
        if type(value) is dict and all(type(k) is str for k in value):
            for item in value.values(): validate(item)
            return
        raise ValueError('arguments must contain only JSON values with string keys')
    if type(args) is not dict:
        raise ValueError('tool arguments must be an object')
    validate(args)
    return json.dumps(args, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


class TaskGuard:
    """Sequential local task guard; the root ledger alone supports concurrent calls.

    now is elapsed monotonic time, progress is a trusted runtime revision, and
    polling_tools is configured by the tool registry, never by a model proposal.
    Tool checks here are loop policy only: resource authorization is external.
    """
    def __init__(self, ledger=None, max_steps=40, max_repeats=3, window_seconds=60,
                 deadline_seconds=120, polling_tools=(), detect_repeats=True):
        self.ledger = ledger if ledger is not None else BudgetLedger()
        self.max_steps = integer(max_steps, 'max_steps', 1)
        self.max_repeats = integer(max_repeats, 'max_repeats', 1)
        self.window = amount(window_seconds)
        self.deadline = amount(deadline_seconds)
        if self.window == 0 or self.deadline == 0:
            raise ValueError('window and deadline must be positive')
        self.polling_tools = frozenset(polling_tools)
        self.detect_repeats = detect_repeats
        self.steps, self.tool_calls = 0, 0
        self.history, self.progress = deque(), None
        self.last_time = D(0)

    def halt(self, reason):
        self.ledger.stop(reason)
        raise PolicyStop(reason)

    def check_time(self, now):
        now = amount(now)
        if now < self.last_time:
            raise ValueError('elapsed time must not move backwards')
        self.last_time = now
        stopped = self.ledger.snapshot()['stopped']
        if stopped:
            raise PolicyStop(stopped)
        if now >= self.deadline:
            self.halt('deadline')
        return now

    def start_model(self, call_id, upper_usd, now):
        self.check_time(now)
        if self.steps >= self.max_steps:
            self.halt('steps')
        try:
            self.ledger.reserve(call_id, upper_usd)
        except PolicyStop as exc:
            self.halt(str(exc))
        self.steps += 1

    def before_tool(self, tool_id, args, now, progress):
        now = self.check_time(now)
        if not isinstance(tool_id, str) or not tool_id:
            raise ValueError('trusted tool_id is required')
        if not isinstance(progress, str):
            raise ValueError('trusted progress revision must be a string')
        canonical = canonical_arguments(args)
        key = hashlib.sha256(json.dumps([tool_id, canonical],ensure_ascii=False).encode()).hexdigest()
        if progress != self.progress:
            self.history.clear()
            self.progress = progress
        while self.history and self.history[0][0] <= now-self.window:
            self.history.popleft()
        repeats = 1 + sum(k == key for _, k in self.history)
        if self.detect_repeats and tool_id not in self.polling_tools and repeats > self.max_repeats:
            self.halt('repeat')
        self.history.append((now, key))
        self.tool_calls += 1
        return repeats


def loop_demo(detect_repeats=True):
    """Known, uncached model costs; tools are synthetic and have no separate fee."""
    g, history, events = TaskGuard(detect_repeats=detect_repeats), 0, []
    for step in range(1, 100):
        now, call_id = step, 'model-' + str(step)
        prompt = SYSTEM + TOOLS_DEF + history
        charge = cost(prompt, STEP_OUT)
        stage = 'before_model'
        try:
            g.start_model(call_id, charge, now)
            g.ledger.settle(call_id, charge)  # actual == known bound in this model
            history += STEP_OUT
            stage = 'before_tool'
            args = {'q': 'SKU-42'} if step > 8 else {'q': 'normal-' + str(step)}
            repeats = g.before_tool('catalog.search:v1', args, now, 'progress-' + str(min(step,8)))
            # Only admitted tool executions add a result to context.
            history += TOOL_RESULT
            events.append(dict(step=step, input_tokens=prompt, model_usd=str(charge), tool_executed=True, repeats=repeats))
        except PolicyStop as exc:
            events.append(dict(step=step, input_tokens=prompt,
                model_usd=str(charge) if stage=='before_tool' else '0',tool_executed=False,reason=str(exc)))
            return dict(detect_repeats=detect_repeats,stop_step=step,stop_stage=stage,reason=str(exc),
                        model_calls=g.steps,tool_calls=g.tool_calls,history_tokens=history,
                        ledger=g.ledger.snapshot(),events=events)
    raise RuntimeError('demo did not stop')


def build_results():
    return dict(schema=2,python=platform.python_version(),
        assumptions=dict(system_tokens=SYSTEM,tools_tokens=TOOLS_DEF,step_output_tokens=STEP_OUT,
            tool_result_tokens=TOOL_RESULT,input_usd_per_million=str(P_IN),cached_usd_per_million=str(P_CACHED),
            output_usd_per_million=str(P_OUT),cache='ideal previous-input prefix; no write premium, expiry or eviction'),
        chat=dict(input_tokens=3500,output_tokens=400,cost_usd=str(cost(3500,400))),
        curve=[task(n) for n in range(1,61)],examples=[task(n) for n in (10,30,60)],
        guard_demos=[loop_demo(True),loop_demo(False)],
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())


def format_output(data):
    lines=['== 完整历史与理想前缀缓存；价格为教学假设 ==']
    for r in data['examples']:
        lines.append(f"{r['steps']:2} 步 | 累计输入 {r['input_tokens']:,} | 本步输入 {r['last_prompt_tokens']:,} | 输出 {r['output_tokens']:,} | 无缓存 ${D(r['no_cache_usd']):.4f} | 理想缓存 ${D(r['ideal_cache_usd']):.4f} | 命中 {r['cache_fraction']:.1%} | 节省 {r['saving_fraction']:.1%}")
    lines.append('== 调用前预留与调用后结算；工具无单独费用 ==')
    for r in data['guard_demos']:
        label='重复检测 + 预算' if r['detect_repeats'] else '仅预算触发停止'
        stage='工具执行前' if r['stop_stage']=='before_tool' else '模型调用前'
        lines.append(f"{label}：第 {r['stop_step']} 步，{stage}停止（{r['reason']}）；已花费 ${D(r['ledger']['spent_usd']):.4f}，模型调用 {r['model_calls']} 次，工具执行 {r['tool_calls']} 次")
    return '\n'.join(lines)+'\n'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=Path(__file__).with_name('results.json'))
    args=p.parse_args();data=build_results()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(format_output(data),end='')


if __name__=='__main__':main()

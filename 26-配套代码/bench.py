"""Linux 教学压测驱动（schema 2）。新运行写入独立目录，不覆盖历史结果。
资源窗口覆盖整个 loadgen 子进程（含发压、排空和结果写出）；不是请求内部 CPU 计时。
"""
import argparse
import importlib.metadata
import hashlib
import socket
import json
import os
from pathlib import Path
import platform
import random
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = Path(__file__).resolve().parent
PORTS = {"direct": 9000, "go": 9001, "rust": 9002, "python": 9003, "litellm": 9004}
SCENARIOS = {
    "overhead": ((0, 20, 0), ["-rate", "20"], "10s"),
    "throughput": ((0, 20, 0), ["-c", "50"], "10s"),
    "realistic": ((300, 50, 20), [], "15s"),
    "bigbody": ((0, 20, 0), ["-c", "10", "-kb", "200"], "10s"),
}


def write_json(path, value):
    with Path(path).open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def tree_pids(pid):
    result = subprocess.run(["ps", "-o", "pid=", "--ppid", str(pid)], capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"无法枚举进程树：{result.stderr}")
    return [pid] + [child for p in result.stdout.split() for child in tree_pids(int(p))]


def resource_snapshot(pid):
    cpus, rss = {}, 0
    for p in tree_pids(pid):
        fields = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
        cpus[p] = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
        match = re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{p}/status").read_text())
        if match is None:
            raise RuntimeError(f"进程 {p} 没有 RSS 数据")
        rss += int(match.group(1)) * 1024
    return cpus, rss


def resource_metrics(before, after, rss_bytes, wall_seconds, completed):
    # 不把退出/新建的进程当作零 CPU，不能用两个不一致的进程集合直接相减。
    valid = set(before) == set(after) and all(after[p] >= before[p] for p in before)
    cpu = sum(after[p] - before[p] for p in before) if valid else None
    return {
        "collector_wall_seconds": wall_seconds,
        "cpu_seconds_process_tree": cpu,
        "cpu_cores_mean": cpu / wall_seconds if valid and wall_seconds > 0 else None,
        "cpu_ms_per_delivered_request": cpu * 1000 / completed if valid and completed > 0 else None,
        "rss_end_bytes_sum": rss_bytes,
        "rss_end_mib_sum": rss_bytes / (1024 * 1024),
        "cpu_process_set_stable": valid,
        "cpu_note": "窗口内所有进程工作/失败请求也消耗 CPU；每成功请求成本不等于单次成功处理的独占 CPU",
        "rss_note": "结束单点、进程树 RSS 相加，共享页可能重复；非峰值或唯一物理内存",
    }


def stop_process(p):
    if p is None:
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        p.wait(timeout=8)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait(timeout=5)


def ensure_port_free(port):
    with socket.socket() as connection:
        connection.settimeout(0.2)
        if connection.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"端口 {port} 已有服务，拒绝把既有服务混入本次实验")


def wait_ready(p, port, timeout=60):
    deadline = time.monotonic() + timeout
    data = json.dumps({"model": "bench", "messages": [{"role": "user", "content": "hi"}]}).encode()
    while time.monotonic() < deadline:
        if p.poll() is not None:
            raise RuntimeError(f"进程提前退出，返回码 {p.returncode}；请检查运行目录中的日志")
        req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=data,
            headers={"Authorization": "Bearer sk-bench", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=2) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.1)
    raise RuntimeError(f"端口 {port} 未在规定时间内就绪")


def load(binary, cpu, name, args):
    command = ["taskset", "-c", str(cpu), str(binary), "-url", f"http://127.0.0.1:{PORTS[name]}/v1/chat/completions"] + args
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    if data.get("schema_version") != 2:
        raise RuntimeError("loadgen 版本不匹配，请重新构建；不接受旧版键值输出")
    return command, data


def run_case(options, folder, name, repetition, mock_args, load_args):
    tag = f"{repetition:02d}-{name}"
    processes = []
    logs = []
    try:
        def start(command, env, log_name, cwd=None):
            f = (folder / log_name).open("x", encoding="utf-8")
            logs.append(f)
            p = subprocess.Popen(command, env=env, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(p)
            return p
        ensure_port_free(PORTS["direct"])
        if name != "direct":
            ensure_port_free(PORTS[name])
        ttft, chunks, gap = mock_args
        env = dict(os.environ, PORT="9000", TTFT_MS=str(ttft), CHUNKS=str(chunks), GAP_MS=str(gap))
        mock = start(["taskset", "-c", str(options.load_cpu), str(options.bin_dir / "mockup")], env, tag+"-mock.log")
        wait_ready(mock, PORTS["direct"])
        target = mock
        if name != "direct":
            commands = {
                "go": [str(options.bin_dir / "gwgo")],
                "rust": [str(options.bin_dir / "gwrust")],
                "python": [sys.executable, "-m", "uvicorn", "gw:app", "--loop", "uvloop", "--http", "httptools", "--no-access-log", "--log-level", "warning"],
                "litellm": ["litellm", "--config", str(HERE / "litellm_config.yaml"), "--num_workers", "1"],
            }
            cmd = commands[name]
            if name in ("python", "litellm"):
                cmd += ["--port", str(PORTS[name])]
            env = dict(os.environ, PORT=str(PORTS[name]), UPSTREAM="http://127.0.0.1:9000")
            target = start(["taskset", "-c", str(options.gateway_cpu)] + cmd, env, tag+"-gateway.log", HERE / "gw-python")
            wait_ready(target, PORTS[name])
        _, warm = load(options.bin_dir / "loadgen", options.load_cpu, name, ["-c", "10", "-d", "2s"])
        if warm["counts"]["delivery_failed"] or warm["counts"]["not_started"] or not warm["counts"]["delivery_complete"]:
            raise RuntimeError(f"{name} 预热未满足文本交付契约：{warm['outcomes']}")
        before, _ = resource_snapshot(target.pid)
        begin = time.monotonic()
        command, measurements = load(options.bin_dir / "loadgen", options.load_cpu, name,
            load_args + ["-samples", str(folder / (tag+"-requests.jsonl")), "-first-limit", options.first_limit,
                         "-completion-limit", options.completion_limit])
        after, rss = resource_snapshot(target.pid)
        resources = resource_metrics(before, after, rss, time.monotonic()-begin, measurements["counts"]["delivery_complete"])
        value = {"gateway": name, "repetition": repetition, "resource_target": "mock" if name == "direct" else "gateway_process_tree",
                 "command": command, "measurements": measurements, "resources": resources}
        write_json(folder / (tag+"-result.json"), value)
        print(f"{tag}: started={measurements['counts']['started']}, delivered={measurements['counts']['delivery_complete']}, not_started={measurements['counts']['not_started']}", flush=True)
        return value
    finally:
        for p in reversed(processes):
            stop_process(p)
        for f in logs:
            f.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=SCENARIOS)
    parser.add_argument("names", nargs="?", default=",".join(PORTS))
    parser.add_argument("--rate", type=int, default=int(os.environ.get("RATE", "100")))
    parser.add_argument("--duration", help="Go duration 格式，例如 60s；默认保留历史的 10s/15s 教学窗口")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--first-limit", default="0s")
    parser.add_argument("--completion-limit", default="0s")
    parser.add_argument("--gateway-cpu", type=int)
    parser.add_argument("--load-cpu", type=int)
    parser.add_argument("--bin-dir", type=Path, default=Path("/tmp"))
    parser.add_argument("--output-dir", type=Path)
    options = parser.parse_args()
    if sys.platform != "linux":
        parser.error("资源基准需要 Linux taskset 与 /proc；当前系统可运行 Go 离线测试及协议冒烟，但不生成替代性能结论")
    allowed = sorted(os.sched_getaffinity(0))
    if len(allowed) < 2:
        parser.error("需要至少两个允许使用的逻辑 CPU")
    options.load_cpu = allowed[0] if options.load_cpu is None else options.load_cpu
    options.gateway_cpu = allowed[1] if options.gateway_cpu is None else options.gateway_cpu
    if options.load_cpu == options.gateway_cpu or any(c not in allowed for c in (options.load_cpu, options.gateway_cpu)):
        parser.error("指定 CPU 必须不同且都在允许集合内")
    names = options.names.split(",")
    if len(set(names)) != len(names) or any(n not in PORTS for n in names) or options.repeat < 1 or options.rate < 1:
        parser.error("检查网关列表、重复次数和到达率")
    options.bin_dir = options.bin_dir.resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = options.output_dir or HERE / "runs" / stamp
    folder.mkdir(parents=True, exist_ok=False)
    mock_args, args, default_duration = SCENARIOS[options.scenario]
    args = list(args) + ["-d", options.duration or default_duration]
    if options.scenario == "realistic":
        args += ["-rate", str(options.rate)]
    versions = {}
    for package in ("litellm", "uvicorn", "httpx", "orjson", "uvloop", "httptools"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    write_json(folder / "manifest.json", {"schema_version": 2, "created_at_utc": stamp,
        "source_sha256": {str(p.relative_to(HERE)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(HERE.rglob("*")) if p.is_file() and p.suffix in (".go", ".py", ".rs", ".toml", ".lock", ".yaml") and not any(part in ("runs", "historical_harness_before_revision") for part in p.relative_to(HERE).parts)},
        "scenario": options.scenario, "mock": dict(zip(("ttft_ms", "chunks", "gap_ms"), mock_args)),
        "load_args": args, "python": sys.version, "platform": platform.platform(), "versions": versions,
        "allowed_cpus": allowed, "load_cpu": options.load_cpu, "gateway_cpu": options.gateway_cpu,
        "cpu_model_lines": [s for s in Path("/proc/cpuinfo").read_text().splitlines() if s.startswith("model name")][:1],
        "note": "CPU affinity 不等于独占物理核或 cgroup 配额；每档仍需检查宿主负载、限额及压测器余量"})
    results = []
    try:
        for repetition in range(1, options.repeat+1):
            order = list(names)
            random.Random(26+repetition).shuffle(order)
            for name in order:
                results.append(run_case(options, folder, name, repetition, mock_args, args))
        write_json(folder / "results.json", results)
    except Exception as exc:
        write_json(folder / "failed.json", {"error": str(exc), "completed_cases": len(results)})
        raise
    print(folder)


if __name__ == "__main__":
    main()

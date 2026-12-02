"""仅检查本地 HTTP/SSE 功能与新统计链路；不绑核、不生成资源性能结论。"""
import argparse
import json
import os
from pathlib import Path
import platform
import signal
import socket
import subprocess
import time
import urllib.request


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=Path("/tmp"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    processes = []
    mock_port, gateway_port = free_port(), free_port()
    try:
        for name, port, binary, extra in [
            ("mock", mock_port, "mockup", {"TTFT_MS": "10", "CHUNKS": "5", "GAP_MS": "2"}),
            ("go", gateway_port, "gwgo", {"UPSTREAM": f"http://127.0.0.1:{mock_port}"}),
        ]:
            p = subprocess.Popen([str(args.bin_dir / binary)], env=dict(os.environ, PORT=str(port), **extra),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
            processes.append(p)
            for _ in range(40):
                try:
                    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                        data=b'{"model":"bench","stream":false}',
                        headers={"Authorization": "Bearer sk-bench", "Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=.5) as response:
                        if response.status != 200:
                            raise RuntimeError("not ready")
                    break
                except Exception:
                    if p.poll() is not None:
                        raise RuntimeError(p.stderr.read().decode())
                    time.sleep(.05)
            else:
                raise RuntimeError(f"{name} 未启动")
        for label, port, options in [
            ("direct-open", mock_port, ["-rate", "10"]),
            ("go-open", gateway_port, ["-rate", "10"]),
            ("go-closed", gateway_port, ["-c", "2"]),
            ("go-nonstream", gateway_port, ["-rate", "10", "-stream=false"]),
        ]:
            command = [str(args.bin_dir / "loadgen"), "-url", f"http://127.0.0.1:{port}/v1/chat/completions",
                "-d", "500ms", "-completion-limit", "2s", "-samples", str(args.output_dir / (label+"-requests.jsonl"))] + options
            if label != "go-nonstream":
                command += ["-first-limit", "1s"]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            data = json.loads(result.stdout)
            counts = data["counts"]
            if counts["started"] <= 0 or counts["delivery_failed"] or counts["not_started"] or counts["latency_pass"] != counts["started"]:
                raise RuntimeError(f"{label}: {counts}")
            if label.endswith("open") and counts["planned"] != 5:
                raise RuntimeError(f"{label}: schedule {counts}")
            with (args.output_dir / (label+"-result.json")).open("x") as f:
                f.write(result.stdout)
            print(label, counts)
        scope = {"kind": "functional-smoke-only", "platform": platform.platform(),
            "upstream": "local synthetic Go mock", "gateway": "existing minimal Go gateway",
            "mock": {"first_wait_ms": 10, "content_events": 5, "gap_ms": 2}, "arrival_window_ms": 500,
            "not_a_resource_benchmark": True, "note": "本地协议和测量链路检查；不与 Linux 历史性能比较。"}
        with (args.output_dir / "scope.json").open("x") as f:
            json.dump(scope, f, ensure_ascii=False, indent=2)
    finally:
        for p in reversed(processes):
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
            p.wait(timeout=3)


if __name__ == "__main__":
    main()

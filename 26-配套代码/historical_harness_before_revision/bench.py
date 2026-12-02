"""压测驱动：依次启动各网关（绑定到 CPU 1），用 loadgen（CPU 0）压测，记录延迟、吞吐、CPU 与内存。
在 2 vCPU 的沙箱中运行，结果只用于横向比较，不代表生产环境的绝对性能。"""
import os, re, signal, subprocess, sys, time, json

HERE = os.path.dirname(os.path.abspath(__file__))
GWS = {
    "direct":  None,
    "go":      ["/tmp/gwgo"],
    "rust":    ["/tmp/gwrust"],
    "python":  [sys.executable, "-m", "uvicorn", "gw:app", "--loop", "uvloop", "--http", "httptools",
                "--no-access-log", "--log-level", "warning"],
    "litellm": ["litellm", "--config", os.path.join(HERE, "litellm_config.yaml"), "--num_workers", "1"],
}
PORTS = {"direct": 9000, "go": 9001, "rust": 9002, "python": 9003, "litellm": 9004}


def tree_pids(pid):
    out = subprocess.run(["ps", "-o", "pid=", "--ppid", str(pid)], capture_output=True, text=True).stdout.split()
    return [pid] + [q for p in out for q in tree_pids(int(p))]


def cpu_seconds(pid):
    t = 0
    for p in tree_pids(pid):
        try:
            f = open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()
            t += (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
        except FileNotFoundError:
            pass
    return t


def rss_mb(pid):
    t = 0
    for p in tree_pids(pid):
        try:
            m = re.search(r"VmRSS:\s+(\d+)", open(f"/proc/{p}/status").read())
            t += int(m.group(1)) / 1024
        except (FileNotFoundError, AttributeError):
            pass
    return t


def start_mock(ttft, chunks, gap):
    env = dict(os.environ, PORT="9000", TTFT_MS=str(ttft), CHUNKS=str(chunks), GAP_MS=str(gap))
    p = subprocess.Popen(["taskset", "-c", "0", "/tmp/mockup"], env=env)
    time.sleep(0.5)
    return p


def start_gw(name):
    if GWS[name] is None:
        return None
    env = dict(os.environ, PORT=str(PORTS[name]), UPSTREAM="http://127.0.0.1:9000")
    cmd = ["taskset", "-c", "1"] + GWS[name]
    if name in ("python",):
        cmd += ["--port", str(PORTS[name])]
    if name == "litellm":
        cmd += ["--port", str(PORTS[name])]
    p = subprocess.Popen(cmd, env=env, cwd=os.path.join(HERE, "gw-python"),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    # 等待就绪
    for _ in range(120):
        r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-X", "POST",
                            f"http://127.0.0.1:{PORTS[name]}/v1/chat/completions",
                            "-H", "Authorization: Bearer sk-bench", "-H", "content-type: application/json",
                            "-d", '{"model":"bench","messages":[{"role":"user","content":"hi"}]}'],
                           capture_output=True, text=True)
        if r.stdout == "200":
            break
        time.sleep(0.5)
    return p


def load(name, args):
    url = f"http://127.0.0.1:{PORTS[name]}/v1/chat/completions"
    out = subprocess.run(["taskset", "-c", "0", "/tmp/loadgen", "-url", url] + args,
                         capture_output=True, text=True).stdout.strip()
    return dict(kv.split("=") for kv in out.split())


def run(scenario, mock_args, load_args, names):
    mock = start_mock(*mock_args)
    rows = []
    for n in names:
        gw = start_gw(n)
        pid = gw.pid if gw else mock.pid
        subprocess.run(["taskset", "-c", "0", "/tmp/loadgen", "-url", f"http://127.0.0.1:{PORTS[n]}/v1/chat/completions", "-c", "10", "-d", "2s"], capture_output=True)  # 预热
        c0, t0 = cpu_seconds(pid), time.time()
        res = load(n, load_args)
        cpu = (cpu_seconds(pid) - c0) / (time.time() - t0)
        res.update(cpu=f"{cpu*100:.0f}%", rss=f"{rss_mb(pid):.0f}MB")
        rows.append((n, res))
        print(scenario, n, res, flush=True)
        if gw:
            os.killpg(gw.pid, signal.SIGTERM)
            try:
                gw.wait(8)
            except subprocess.TimeoutExpired:
                os.killpg(gw.pid, signal.SIGKILL)
            time.sleep(1)
    mock.terminate(); mock.wait()
    return rows


if __name__ == "__main__":
    which = sys.argv[1]
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else list(GWS)
    S = {
        # 场景 1：低负载下的纯开销。上游立即返回 20 个分片，开环每秒 20 个请求。
        "overhead": ((0, 20, 0), ["-rate", "20", "-d", "10s"]),
        # 场景 2：吞吐上限。上游立即返回，50 个并发（闭环），看网关单核能处理多少请求。
        "throughput": ((0, 20, 0), ["-c", "50", "-d", "10s"]),
        # 场景 3：真实形态。上游 TTFT 300ms、50 个分片间隔 20ms（约 1.3 s），开环每秒 N 个请求。
        "realistic": ((300, 50, 20), ["-rate", os.environ.get("RATE", "100"), "-d", "15s"]),
        # 场景 4：长 Prompt。请求体 200KB，10 个并发。
        "bigbody": ((0, 20, 0), ["-c", "10", "-d", "10s", "-kb", "200"]),
    }
    mock_args, load_args = S[which]
    rows = run(which, mock_args, load_args, names)
    with open(os.path.join(HERE, f"result_{which}_{os.environ.get('RATE','')}.json"), "w") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)

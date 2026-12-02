"""只读取历史汇总，生成正文/图表使用的派生值；不重写历史，不假装重新运行。"""
import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAMES = ("go", "rust", "python", "litellm")


def read_rows(folder, name):
    pairs = json.loads((folder / name).read_text())
    if len({n for n, _ in pairs}) != len(pairs):
        raise ValueError(f"重复网关：{name}")
    return dict(pairs)


def derive(folder):
    overhead = read_rows(folder, "result_overhead_.json")
    short = read_rows(folder, "result_throughput_.json")
    big = read_rows(folder, "result_bigbody_.json")
    baseline = Decimal(overhead["direct"]["ttft_p50"])
    result = []
    for name in NAMES:
        row = {"gateway": name, "first_text_p50_ms": float(overhead[name]["ttft_p50"]),
               "direct_first_text_p50_ms": float(baseline),
               "p50_distribution_difference_ms": float(Decimal(overhead[name]["ttft_p50"])-baseline),
               "overhead_samples": int(overhead[name]["ok"])}
        for label, records in (("short", short), ("bigbody", big)):
            r = records[name]
            rate = Decimal(r["rps"])
            # 原始文件只有取整后的百分比和整 RPS，结果只能视为近似重建。
            cpu = Decimal(r["cpu"].rstrip("%")) / Decimal(100)
            row[label+"_cpu_ms_per_completed_estimate"] = float(cpu/rate*1000) if rate > 0 else None
            row[label+"_rss_end_mib"] = int(r["rss"].removesuffix("MB"))
        result.append(row)
    realistic = {}
    for rate in (15, 100, 150):
        realistic[str(rate)] = read_rows(folder, f"result_realistic_{rate}.json")
    return {"low_load_and_resources": result, "realistic": realistic}


def summary():
    return {"provenance": "保存的历史汇总；本次未执行资源基准复跑", "main_batch": "recheck_2026-10",
            "metric_notes": {"delta": "两个分布的 P50 之差；不是逐请求开销分布的 P50",
                "cpu": "CPU比例 / 完成RPS × 1000；输入已取整，仅近似，数值单位为毫秒/请求，也等于CPU秒/千请求",
                "rss": "旧驱动 /proc VmRSS kB 除以1024，实际为 MiB；结束单点、进程树相加",
                "old_rps": "成功数 / 含排空的全程秒数，不是计划到达率",
                "quantile": "旧负载器 floor(q*(n-1))；没有原始样本，保留旧口径",
                "success": "仅旧判定下 err=0；无法据汇总重算新版完成契约或 SLO"},
            "original": derive(ROOT), "recheck_2026_10": derive(ROOT / "recheck_2026-10")}


if __name__ == "__main__":
    target = ROOT / "historical-summary.json"
    target.write_text(json.dumps(summary(), ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(target)

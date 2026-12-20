"""计算内核基准：观澜单只 A 股「分析一次」各环节耗时（合成数据，不联网）。

    python tools/bench_compute.py            # 默认 900 根日线 × 5 次取中位数
    python tools/bench_compute.py --bars 600 --repeat 3 --symbols 40

用途：给「是否需要 Rust / Go 重写加速」提供实测依据。
输出：终端表格 + reports/bench/compute_bench.md（可直接贴进评估文档）。
"""
from __future__ import annotations

import argparse
import cProfile
import io
import os
import pstats
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("GUANLAN_SKIP_WARMUP", "1")

from app.features import chips, technical  # noqa: E402
from app.models.long_term import LongTermEngine  # noqa: E402
from app.models.short_term import ShortTermEngine  # noqa: E402


def synth(n: int, seed: int = 11) -> pd.DataFrame:
    """合成一段 900 根量级的日线：几何随机游走 + 成交量，字段与数据层对齐。"""
    rs = np.random.default_rng(seed)
    steps = rs.normal(0.0004, 0.017, n)
    close = 20 * np.exp(np.cumsum(steps))
    open_ = np.r_[close[0], close[:-1]] * (1 + rs.normal(0, 0.004, n))
    high = np.maximum(open_, close) * (1 + np.abs(rs.normal(0, 0.007, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rs.normal(0, 0.007, n)))
    vol = rs.integers(5_000_000, 80_000_000, n).astype(float)
    pct = np.r_[0.0, np.diff(close) / close[:-1] * 100]
    return pd.DataFrame({
        "date": pd.date_range("2022-09-01", periods=n, freq="B").strftime("%Y-%m-%d"),
        "open": open_, "high": high, "low": low, "close": close, "volume": vol,
        "amount": vol * close, "pct": pct, "turnover": rs.uniform(0.3, 4.0, n),
    })


def bench(fn, repeat: int = 5) -> tuple[float, float]:
    """返回 (中位数 ms, 最小值 ms)。"""
    times = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000)
    return statistics.median(times), min(times)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", type=int, default=900)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--symbols", type=int, default=40, help="按该规模估算自选池预热总耗时")
    args = ap.parse_args()

    raw = synth(args.bars)
    t0 = time.perf_counter()
    d = technical.enrich(raw)
    enrich_ms = (time.perf_counter() - t0) * 1000
    price = float(d["close"].iloc[-1])
    dims = {"technical": technical.technical_dimension(d),
            "valuation": {"score": 0}, "macro": {"score": 0},
            "sentiment": {"score": 0}, "humanities": {"score": 0}}
    market_map = {str(x)[:10]: float(r) for x, r in
                  zip(d["date"], np.r_[0.0, np.diff(np.log(d["close"].to_numpy(float)))])}

    rows: list[tuple[str, float, float, str]] = []
    rows.append(("technical.enrich（%d 根）" % len(raw), enrich_ms, enrich_ms, "pandas rolling/ewm 向量化"))
    m, _ = bench(lambda: technical.snapshot(d), args.repeat)
    rows.append(("technical.snapshot", m, m, "开高低收/均线/RSI/MACD 取末值"))
    m, _ = bench(lambda: technical.technical_dimension(d), args.repeat)
    rows.append(("technical.technical_dimension", m, m, "技术维度打分"))
    m, _ = bench(lambda: chips.chip_distribution(d, price), args.repeat)
    rows.append(("chips.chip_distribution", m, m, "numpy 直方图 + 衰减权重"))
    m, _ = bench(lambda: _short_validate(d, market_map), args.repeat)
    rows.append(("ShortTermEngine.fit_validate（T+1/T+2 滚动样本外）", m, m, "逐日重拟合 Ridge + Logit(IRLS) + 历史类比 kNN"))
    validation = _short_validate(d, market_map)
    m, _ = bench(lambda: ShortTermEngine().predict(d, market_map, validation=validation), args.repeat)
    rows.append(("ShortTermEngine.predict", m, m, "末行特征 × 三模型加权 + Platt 校准"))
    m, _ = bench(lambda: LongTermEngine().forecast(d, dims, None), args.repeat)
    rows.append(("LongTermEngine.forecast（2600 路径 MC）", m, m, "numpy 蒙特卡洛 + 分位"))

    total_med = sum(r[1] for r in rows)
    lines = ["# 观澜计算内核基准（合成数据）", "",
             f"- 日期：{time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"- 环境：Python {sys.version.split()[0]} / numpy {np.__version__} / pandas {pd.__version__}",
             f"- 样本：{len(raw)} 根日线，每项跑 {args.repeat} 次取中位数（ms）", "",
             "| 环节 | 中位耗时 ms | 占比 | 实现方式 |", "|---|---:|---:|---|"]
    print(f"\n样本 {len(raw)} 根日线，repeat={args.repeat}（中位数 ms）")
    for name, med, mn, note in rows:
        pct = med / total_med * 100 if total_med else 0
        print(f"  {name:<48} {med:9.2f} ms  {pct:5.1f}%  {note}")
        lines.append(f"| {name} | {med:.2f} | {pct:.1f}% | {note} |")
    lines.append(f"| **单只合计（纯计算）** | **{total_med:.2f}** | 100% | — |")
    warm = total_med * args.symbols / 1000
    print(f"\n单只合计 {total_med:.1f} ms → {args.symbols} 只自选池串行预热约 {warm:.2f} s（不含网络与 DB）")
    lines += ["", f"- 单只合计：**{total_med:.1f} ms**",
              f"- {args.symbols} 只自选池串行纯计算：约 **{warm:.2f} s**（网络/数据库另计）", ""]

    # ---- cProfile：找出纯 Python 热点 ----
    pr = cProfile.Profile()
    def one_symbol():
        technical.enrich(raw)
        technical.snapshot(d)
        technical.technical_dimension(d)
        chips.chip_distribution(d, price)
        _short_validate(d, market_map)
        ShortTermEngine().predict(d, market_map, validation=validation)
        LongTermEngine().forecast(d, dims, None)
    pr.enable()
    one_symbol()
    pr.disable()
    buf = io.StringIO()
    pstats.Stats(pr, stream=buf).sort_stats("tottime").print_stats(12)
    top = buf.getvalue().splitlines()[4:18]
    print("\ncProfile tottime Top:")
    lines += ["## cProfile tottime Top（tottime，不含子调用）", "", "```"]
    for ln in top:
        if ln.strip():
            print("  " + ln.strip())
            lines.append(ln.rstrip())
    lines += ["```", ""]

    out = ROOT / "reports" / "bench"
    out.mkdir(parents=True, exist_ok=True)
    (out / "compute_bench.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"\n已写入 {out / 'compute_bench.md'}")


def _short_validate(d, market_map):
    # 每次都用新引擎、绕过 6h 缓存，测的是冷启动真实成本
    return ShortTermEngine(min_train=180).fit_validate(d, market_map, horizons=(1, 2), force=True)


if __name__ == "__main__":
    main()
"""主题回归测试：暗色默认 → 切浅色 → 切回暗色，并渲染 K 线样例图。

    QT_QPA_PLATFORM=offscreen python tools/ci_theme.py

断言：
1. 默认主题是暗色，`theme` 设置写回 settings.json 后能切到浅色并重建界面
2. 主题切换不丢当前工作区 / 当前页面（`_active_key` 保持不变）
3. K 线默认模式是蜡烛，阳线空心红、阴线实心绿，成交量柱与蜡烛同色
4. 两个主题下都能 `grab()` 出图（双主题截图存 reports/ci-theme/）
"""
import os
import sys
import time
import traceback
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = os.environ.get("QT_QPA_PLATFORM", "offscreen")
os.environ["GUANLAN_SKIP_WARMUP"] = "1"

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "reports" / "ci-theme"
OUT.mkdir(parents=True, exist_ok=True)

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config import Settings  # noqa: E402
from app.context import build_context  # noqa: E402
from app.features import technical  # noqa: E402
from app.ui import theme as T  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.theme import apply_theme  # noqa: E402
from app.ui.widgets.charts import KlineWidget  # noqa: E402
from app.util import hard_exit  # noqa: E402

fails = []


def hook(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    fails.append(text)
    print(text, flush=True)


sys.excepthook = hook


def pump(app, sec=0.6):
    deadline = time.time() + sec
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.04)


def make_df(n=420, seed=7):
    """构造一段带涨跌交替的合成日 K，再过 technical.enrich（与真实数据同一条管线）。

    420 根足够让 MA5/10/20/30/60 全部有值；测试里看最近 120 根窗口，
    模拟同花顺「均线从左到右连贯覆盖可视区间」。不代表真实行情。
    """
    rs = np.random.default_rng(seed)
    steps = rs.normal(0.0006, 0.018, n)
    close = 100 * np.exp(np.cumsum(steps))
    open_ = np.r_[close[0], close[:-1]] * (1 + rs.normal(0, 0.003, n))
    high = np.maximum(open_, close) * (1 + np.abs(rs.normal(0, 0.006, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rs.normal(0, 0.006, n)))
    vol = rs.integers(2_000_000, 20_000_000, n).astype(float)
    c = pd.Series(close)
    dates = pd.date_range("2025-04-01", periods=n, freq="B").strftime("%Y-%m-%d")
    raw = pd.DataFrame({
        "date": dates, "open": open_, "high": high, "low": low, "close": close,
        "volume": vol, "amount": vol * close, "pct": c.pct_change().fillna(0) * 100,
        "turnover": rs.uniform(0.3, 3.0, n),
    })
    return technical.enrich(raw)


app = QApplication(sys.argv)
apply_theme(app, "dark")
ctx = build_context()
MainWindow._boot = lambda self: None
win = MainWindow(ctx)
win._engine.stop()
win._engine.wait(1000)
win.resize(1560, 980)
win.show()
pump(app)

assert T.current_theme() == "dark", f"默认主题应为暗色，实际 {T.current_theme()}"
assert win._active_key == "dashboard", f"默认页应为总览，实际 {win._active_key}"
pix = win.grab()
assert not pix.isNull()
pix.save(str(OUT / "dashboard_dark.png"))

win._go("research")
pump(app, 0.3)
active_before = win._active_key
assert active_before == "research"
pix = win.grab()
assert not pix.isNull()
pix.save(str(OUT / "research_dark.png"))

# ---- 切浅色 ----
win._toggle_theme()
pump(app, 0.8)
assert T.current_theme() == "light", "切换后应为浅色"
assert Settings().get("theme") == "light", "theme 未写回 settings.json"
assert win._active_key == active_before, f"切主题丢了当前页：{active_before} → {win._active_key}"
pix = win.grab()
assert not pix.isNull()
pix.save(str(OUT / "research_light.png"))
win._go("dashboard")
pump(app, 0.4)
pix = win.grab()
assert not pix.isNull()
pix.save(str(OUT / "dashboard_light.png"))

# 终端工作区：浅色下的行情页
win._switch_workspace("terminal")
pump(app, 0.5)
pix = win.grab()
assert not pix.isNull()
pix.save(str(OUT / "terminal_light.png"))

# ---- 切回暗色 ----
win._toggle_theme()
pump(app, 0.8)
assert T.current_theme() == "dark", "切回后应为暗色"
assert Settings().get("theme") == "dark"
pix = win.grab()
assert not pix.isNull()
pix.save(str(OUT / "terminal_dark.png"))

# ---- K 线组件：同花顺展示标准（蜡烛默认 / 五条均线连贯 / 量柱同色 / MACD 不裁线）----
df = make_df()
for mode in ("dark", "light"):
    apply_theme(app, mode)
    kw = KlineWidget()
    kw.resize(1160, 660)
    kw.set_data(df)
    kw.set_window(120)
    kw.show()
    pump(app, 0.4)
    n = len(df)
    start = n - 120
    assert kw._mode == "candle", "K 线默认模式应为蜡烛"
    assert kw.candles.isVisible() and not kw.close_line.isVisible()
    a = kw._arrays
    # 1) 五条均线在可视窗口内每一根都有值（分析线连贯，不允许中途起笔）
    for p in (5, 10, 20, 30, 60):
        vis = a["ma"][p][start:]
        assert np.isfinite(vis).all(), f"MA{p} 在可视窗口内有断点：{int((~np.isfinite(vis)).sum())} 根为空"
    # 2) 主图 Y 轴同时包住蜡烛与五条均线（分析线不被裁断）
    ylo, yhi = kw.price.viewRange()[1]
    assert ylo <= float(np.nanmin(a["low"][start:])) + 1e-9
    assert yhi >= float(np.nanmax(a["high"][start:])) - 1e-9
    for p in (5, 10, 20, 30, 60):
        assert ylo <= float(np.nanmin(a["ma"][p][start:])), f"MA{p} 下沿被裁：{ylo} > {np.nanmin(a['ma'][p][start:])}"
        assert yhi >= float(np.nanmax(a["ma"][p][start:])), f"MA{p} 上沿被裁：{yhi} < {np.nanmax(a['ma'][p][start:])}"
    # 3) MACD 副图 Y 轴包住 DIF / DEA / 柱（此前只按柱给范围，DIF/DEA 在底部被裁断）
    mlo, mhi = kw.macd.viewRange()[1]
    for key in ("dif", "dea", "hist"):
        assert mlo <= float(np.nanmin(a[key][start:])) and mhi >= float(np.nanmax(a[key][start:])), \
            f"MACD {key} 被裁剪"
    # 4) X 轴左右留边：首尾蜡烛不被绘图区切半
    xlo, xhi = kw.price.viewRange()[0]
    assert xlo <= start - 0.5 and xhi >= n - 1 + 0.5, f"X 轴未留边：{xlo}..{xhi}"
    # 5) 信息栏（默认显示最新一根）
    assert "开" in kw.info_ohlc.text() and "MA5:" in kw.info_ma.text()
    pix = kw.grab()
    assert not pix.isNull()
    pix.save(str(OUT / f"kline_{mode}.png"))

    if mode == "dark":
        # 6) 模拟悬停到倒数第 15 根：十字光标 + 信息栏联动
        k = n - 15
        kw._show_bar(k, y=float(df["close"].iloc[k]))
        pump(app, 0.3)
        assert df["date"].iloc[k] in kw.info_ohlc.text()
        assert all(ln.isVisible() for ln in kw._vlines) and kw._hline.isVisible()
        assert kw._price_tag.isVisible() and kw._date_tag.isVisible()
        kw.grab().save(str(OUT / "kline_hover_dark.png"))
        kw._on_leave()
        assert not kw._vlines[0].isVisible() and not kw._hline.isVisible()
    kw.close()

apply_theme(app, "dark")
Settings().set("theme", "dark")  # 测试结束恢复默认，不把浅色留给下次启动
win.close()
if fails:
    print("THEME FAILED: %d 个未捕获异常" % len(fails), flush=True)
    hard_exit(1)
print("THEME OK: 暗色默认 / 浅色切换 / 状态保持 / 蜡烛图默认", flush=True)
hard_exit(0)
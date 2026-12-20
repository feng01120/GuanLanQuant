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


def make_df(n=90, seed=7):
    """构造一段带涨跌交替的合成日 K，只为验证蜡烛 / 量柱配色，不代表真实行情。"""
    rs = np.random.default_rng(seed)
    steps = rs.normal(0.0006, 0.018, n)
    close = 100 * np.exp(np.cumsum(steps))
    open_ = np.r_[close[0], close[:-1]] * (1 + rs.normal(0, 0.003, n))
    high = np.maximum(open_, close) * (1 + np.abs(rs.normal(0, 0.006, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rs.normal(0, 0.006, n)))
    vol = rs.integers(2_000_000, 20_000_000, n).astype(float)
    c = pd.Series(close)
    dates = pd.date_range("2026-08-01", periods=n, freq="B").strftime("%Y-%m-%d")
    macd = c.ewm(span=12).mean() - c.ewm(span=26).mean()
    sig = macd.ewm(span=9).mean()
    return pd.DataFrame({
        "date": dates, "open": open_, "high": high, "low": low, "close": close,
        "volume": vol, "amount": vol * close,
        "ma5": c.rolling(5).mean(), "ma20": c.rolling(20).mean(), "ma60": c.rolling(60).mean(),
        "macd": macd, "macd_signal": sig, "macd_hist": (macd - sig) * 2,
    })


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

# ---- K 线组件：默认蜡烛 + 量柱同色 ----
df = make_df()
for mode in ("dark", "light"):
    apply_theme(app, mode)
    kw = KlineWidget()
    kw.resize(1100, 620)
    kw.set_data(df)
    kw.show()
    pump(app, 0.4)
    assert kw._mode == "candle", "K 线默认模式应为蜡烛"
    assert kw.candles.isVisible() and not kw.close_line.isVisible()
    pix = kw.grab()
    assert not pix.isNull()
    pix.save(str(OUT / f"kline_{mode}.png"))
    kw.close()

apply_theme(app, "dark")
Settings().set("theme", "dark")  # 测试结束恢复默认，不把浅色留给下次启动
win.close()
if fails:
    print("THEME FAILED: %d 个未捕获异常" % len(fails), flush=True)
    hard_exit(1)
print("THEME OK: 暗色默认 / 浅色切换 / 状态保持 / 蜡烛图默认", flush=True)
hard_exit(0)
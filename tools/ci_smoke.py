"""CI 冒烟：不需要网络，也不等预热。

断言三件事：
1. `app.data` 数据层可导入，五个模块齐全（防止 .gitignore 再次把源码包吞掉）
2. 主窗口能构建，`PAGE_ORDER` 十一个页面都能切过去
3. 逐页 `grab()` 都出图，且过程中没有未捕获异常

    QT_QPA_PLATFORM=offscreen python tools/ci_smoke.py

失败时退出码 1，CI 直接红。
"""

import os
import sys
import time
import traceback
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = os.environ.get("QT_QPA_PLATFORM", "offscreen")
os.environ["GUANLAN_SKIP_WARMUP"] = "1"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "reports" / "ci-smoke"
OUT.mkdir(parents=True, exist_ok=True)

# 1. 数据层：模块与关键类必须在（防止 .gitignore 再次吞掉 app/data）
from app.data import http, models, sources, store  # noqa: E402
from app.data.http import HttpClient  # noqa: E402
from app.data.sources import EastmoneySource, SinaSource, TencentSource  # noqa: E402
from app.data.store import Store  # noqa: E402

assert hasattr(models, "Quote") and hasattr(models, "Bar"), "models 缺 Quote/Bar"
for cls in (HttpClient, EastmoneySource, TencentSource, SinaSource, Store):
    assert isinstance(cls, type) and callable(cls), f"{cls} 不是可调用类"

# 2. 窗口 + 页面
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.context import build_context  # noqa: E402
from app.ui.main_window import MainWindow, PAGE_ORDER  # noqa: E402
from app.ui.theme import apply_theme  # noqa: E402
from app.util import hard_exit  # noqa: E402

fails = []


def hook(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    fails.append(text)
    print(text, flush=True)


sys.excepthook = hook
app = QApplication(sys.argv)
apply_theme(app)
ctx = build_context()
assert isinstance(ctx.store, Store), "ctx.store 不是 Store 实例"
assert isinstance(ctx.store.stats(), dict), "ctx.store.stats() 未返回字典"

MainWindow._boot = lambda self: None  # 跳过启动线程，CI 不联网
win = MainWindow(ctx)
win._engine.stop()
win._engine.wait(1000)
win.show()

assert len(PAGE_ORDER) == 11, f"页面数变了：{len(PAGE_ORDER)}"
assert set(PAGE_ORDER) <= set(win.page_index), "有页面没进 stack"

for key in PAGE_ORDER:
    win._go(key)
    assert win._active_key == key, f"切页失败：{key}"
    deadline = time.time() + 0.8
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.05)
    pix = win.grab()
    path = OUT / f"{key}.png"
    assert not pix.isNull(), f"{key} 抓图为空"
    pix.save(str(path))
    assert path.stat().st_size > 1024, f"{key} 截图过小"

win.close()
if fails:
    print("SMOKE FAILED: %d 个未捕获异常" % len(fails), flush=True)
    hard_exit(1)
print("SMOKE OK: 数据层 4 模块 + %d 个页面" % len(PAGE_ORDER), flush=True)
hard_exit(0)

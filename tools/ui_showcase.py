"""真实启动并逐页截图，供 README 的 UI 概览动图使用。

与 `ui_sweep.py` 的区别：那个脚本跳过预热、只做渲染冒烟；这个脚本**等真实数据**落地
（指数、自选池报价到了才开拍），所以截图里不是“等待数据 / 预热中”的空壳。

    QT_QPA_PLATFORM=offscreen python tools/ui_showcase.py --wait 120

产物：`reports/ui-showcase/<page>.png`，顺序与 `PAGE_ORDER` 一致。
无头环境用 `offscreen`；有桌面时去掉环境变量即可（会弹出真窗口）。
"""

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from app.context import build_context
from app.ui.main_window import MainWindow, PAGE_ORDER
from app.ui.theme import apply_theme
from app.util import hard_exit

OUT = ROOT / 'reports' / 'ui-showcase'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--wait', type=int, default=120, help='等数据落地的上限（秒）')
    ap.add_argument('--per-page', type=float, default=2.6, help='单页停留（秒）')
    args = ap.parse_args(argv)

    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    apply_theme(app)
    ctx = build_context()
    win = MainWindow(ctx)
    win.show()

    # 等真实行情：K线入库 + 自选池首行出现报价，才算预热完成
    deadline = time.time() + args.wait
    ready = False
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.1)
        try:
            bars = ctx.store.stats().get('bars', 0)
            cell = win.dashboard.table.item(0, 1)
            price_text = cell.text() if cell else ''
            ready = bars > 0 and price_text not in ('', '--', '...')
        except Exception:
            ready = False
        if ready:
            break
    spent = int(args.wait - max(0, deadline - time.time()))
    print('预热%s，用时约 %d 秒（K线 %s 根）' % (
        '完成' if ready else '超时（按现状截）', spent,
        ctx.store.stats().get('bars', 0)), flush=True)

    for key in PAGE_ORDER:
        win._go(key)
        t0 = time.time()
        while time.time() - t0 < args.per_page:
            app.processEvents()
            time.sleep(0.05)
        path = OUT / ('%s.png' % key)
        win.grab().save(str(path))
        print('%-10s -> %s (%d B)' % (key, path.name, path.stat().st_size), flush=True)

    win.close()
    try:
        win.shutdown()
    except Exception:
        pass
    hard_exit(0)


if __name__ == '__main__':
    main()

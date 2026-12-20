"""图表组件：K线、迷你走势、情绪仪表、蒙特卡洛扇形图、筹码分布、校准图。

全部颜色取自 `app.ui.theme` 当前调色板（暗色默认 / 浅色可切），
语义硬约束：红涨绿跌（A 股惯例），红绿只用于涨跌方向，不作装饰。
雷达图按《研究台设计规范》已移除（量纲不一致时误导）。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPicture)
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from .. import theme as T

pg.setConfigOptions(antialias=True, foreground=T.MUTED)


class Sparkline(QWidget):
    def __init__(self, values=None, color: str | None = None, parent=None):
        super().__init__(parent)
        self._values = list(values or [])
        self._color = color
        self.setMinimumHeight(30)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, values, color: str | None = None):
        self._values = [float(x) for x in (values or []) if x is not None and np.isfinite(x)]
        if color:
            self._color = color
        self.update()

    def paintEvent(self, event):
        if len(self._values) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        pad = 2
        vals = self._values
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-9:
            hi = lo + 1
        color = QColor(self._color or (T.UP if vals[-1] >= vals[0] else T.DOWN))
        path = QPainterPath()
        for i, v in enumerate(vals):
            x = pad + i / max(1, len(vals) - 1) * (w - 2 * pad)
            y = h - pad - (v - lo) / (hi - lo) * (h - 2 * pad)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        fill = QPainterPath(path)
        fill.lineTo(w - pad, h - pad)
        fill.lineTo(pad, h - pad)
        fill.closeSubpath()
        grad = QLinearGradient(0, 0, 0, h)
        c1 = QColor(color)
        c1.setAlpha(55)
        c2 = QColor(color)
        c2.setAlpha(0)
        grad.setColorAt(0, c1)
        grad.setColorAt(1, c2)
        p.fillPath(fill, QBrush(grad))
        p.setPen(QPen(color, 1.4))
        p.drawPath(path)


class Gauge(QWidget):
    """-100 ~ 100 的情绪/宏观温度计。"""

    def __init__(self, value: float = 0, label: str = "", parent=None):
        super().__init__(parent)
        self._value = value
        self._label = label
        self.setMinimumSize(170, 145)

    def set_value(self, value: float, label: str | None = None):
        self._value = max(-100, min(100, float(value)))
        if label is not None:
            self._label = label
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h * 0.58
        r = min(w * 0.42, h * 0.46)
        rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
        p.setPen(QPen(QColor(T.PROGRESS_BG), 9))
        p.drawArc(rect, 210 * 16, -240 * 16)
        v = self._value
        color = QColor(T.UP if v > 0 else T.DOWN if v < 0 else T.FLAT)
        if abs(v) > 1:
            span = -240 * (v / 100)
            p.setPen(QPen(color, 9))
            p.drawArc(rect, 210 * 16, int(span * 16))
        # 刻度
        p.setPen(QPen(QColor(T.BORDER_STRONG), 1))
        for k in range(5):
            ang = math.radians(210 - 60 * k)
            x1 = cx + (r - 10) * math.cos(ang)
            y1 = cy - (r - 10) * math.sin(ang)
            x2 = cx + (r + 1) * math.cos(ang)
            y2 = cy - (r + 1) * math.sin(ang)
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        # 指针
        ang = math.radians(210 - 240 * (v + 100) / 200)
        p.setPen(QPen(color, 2))
        p.drawLine(QPointF(cx, cy), QPointF(cx + r * 0.72 * math.cos(ang), cy - r * 0.72 * math.sin(ang)))
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, cy), 5, 5)
        p.setPen(QPen(QColor(T.TEXT)))
        p.setFont(T.num_font(16, bold=True))
        p.drawText(QRectF(cx - 60, cy + 12, 120, 28), Qt.AlignCenter, f"{v:+.0f}")
        p.setPen(QPen(QColor(T.MUTED)))
        p.setFont(T.ui_font(8))
        p.drawText(QRectF(cx - 80, cy + 40, 160, 20), Qt.AlignCenter, self._label)
        p.setFont(T.ui_font(7))
        p.drawText(QRectF(cx - r, cy + r * 0.45, 40, 18), Qt.AlignLeft, "冰点")
        p.drawText(QRectF(cx + r - 40, cy + r * 0.45, 40, 18), Qt.AlignRight, "亢奋")


class FanChart(QWidget):
    """蒙特卡洛 5/25/50/75/95 分位扇形图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fan = None
        self._last = 0.0
        self._title = ""
        self.setMinimumHeight(250)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, fan: dict | None, last_close: float, title: str = ""):
        if fan and "q5" in fan and "q05" not in fan:
            fan = dict(fan)
            fan["q05"] = fan["q5"]
        self._fan = fan
        self._last = float(last_close or 0)
        self._title = title
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        ml, mr, mt, mb = 52, 20, 24, 30
        p.setPen(QPen(QColor(T.MUTED)))
        p.setFont(T.ui_font(9))
        p.drawText(QRectF(ml, 2, w - ml - mr, 18), Qt.AlignLeft, self._title)
        if not self._fan or not self._fan.get("q50"):
            p.setPen(QPen(QColor(T.MUTED)))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "暂无长周期预测")
            return
        days = self._fan["days"]
        q05, q25, q50, q75, q95 = (np.asarray(self._fan[k], dtype=float) for k in
                                   ("q05", "q25", "q50", "q75", "q95"))
        lo = float(np.nanmin(q05))
        hi = float(np.nanmax(q95))
        if hi - lo < 1e-6:
            hi = lo + 1
        pad_y = (hi - lo) * 0.08
        lo -= pad_y
        hi += pad_y

        def X(d):
            return ml + (w - ml - mr) * d / max(1, days[-1])

        def Y(v):
            return mt + (h - mt - mb) * (1 - (v - lo) / (hi - lo))

        # 网格
        p.setPen(QPen(QColor(T.GRID), 1, Qt.DashLine))
        for i in range(5):
            v = lo + (hi - lo) * i / 4
            y = Y(v)
            p.drawLine(QPointF(ml, y), QPointF(w - mr, y))
            p.setPen(QPen(QColor(T.MUTED)))
            p.setFont(T.num_font(8))
            p.drawText(QRectF(4, y - 9, ml - 8, 18), Qt.AlignRight | Qt.AlignVCenter, f"{v:.2f}")
            p.setPen(QPen(QColor(T.GRID), 1, Qt.DashLine))

        # 区间带
        def band(a, b, color: QColor):
            path = QPainterPath()
            path.moveTo(X(days[0]), Y(a[0]))
            for i, d in enumerate(days):
                path.lineTo(X(d), Y(a[i]))
            for i in range(len(days) - 1, -1, -1):
                path.lineTo(X(days[i]), Y(b[i]))
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawPath(path)

        c95 = QColor(T.BLUE)
        c95.setAlpha(30)
        band(q05, q95, c95)
        c50 = QColor(T.ACCENT)
        c50.setAlpha(34)
        band(q25, q75, c50)

        # 中位线与现价
        p.setPen(QPen(QColor(T.ACCENT), 2))
        path = QPainterPath()
        for i, d in enumerate(days):
            if i == 0:
                path.moveTo(X(d), Y(q50[i]))
            else:
                path.lineTo(X(d), Y(q50[i]))
        p.drawPath(path)
        p.setPen(QPen(QColor(T.TEXT), 1, Qt.DashLine))
        p.drawLine(QPointF(ml, Y(self._last)), QPointF(w - mr, Y(self._last)))
        p.setPen(QPen(QColor(T.MUTED)))
        p.setFont(T.num_font(8))
        p.drawText(QRectF(ml - 46, Y(self._last) - 9, 44, 18), Qt.AlignRight | Qt.AlignVCenter,
                   f"{self._last:.2f}")
        # x 轴
        for d in (0, 5, 10, 15, 20, days[-1]):
            if d > days[-1]:
                continue
            x = X(d)
            p.setPen(QPen(QColor(T.AXIS), 1))
            p.drawLine(QPointF(x, h - mb), QPointF(x, h - mb + 4))
            p.setPen(QPen(QColor(T.MUTED)))
            p.setFont(T.ui_font(8))
            p.drawText(QRectF(x - 20, h - mb + 5, 40, 16), Qt.AlignCenter,
                       "今日" if d == 0 else f"T+{d}")


BODY_W = 0.86  # 蜡烛 / 量柱宽度（单位=1 根 K），同花顺式无缝排列


class DateAxis(pg.AxisItem):
    def __init__(self, dates: list[str], **kwargs):
        super().__init__(orientation="bottom", **kwargs)
        self.dates = dates
        self.setStyle(tickFont=T.num_font(7), tickLength=3)

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            i = int(round(v))
            out.append(self.dates[i][2:7] if 0 <= i < len(self.dates) else "")
        return out


class CandlestickItem(pg.GraphicsObject):
    def __init__(self, data=None):
        super().__init__()
        self.data = data or []
        self.picture = QPicture()
        self._generate()

    def set_data(self, data):
        self.data = data
        self._generate()
        self.informViewBoundsChanged()
        self.update()

    def _generate(self):
        self.picture = QPicture()
        painter = QPainter(self.picture)
        painter.setRenderHint(QPainter.Antialiasing, False)
        for i, o, h, l, c in self.data:
            if c >= o:
                # A 股惯例：阳线空心红框（空心处透出画布底色）
                color = QColor(T.UP)
                fill = QColor(T.CANVAS)
            else:
                # 阴线实心绿
                color = QColor(T.DOWN)
                fill = QColor(T.DOWN)
            # cosmetic：1px 设备像素。QPicture 画在数据坐标系里，非 cosmetic 的 1.0 线宽
            # 会随缩放变成 ~12px，把空心阳线糊成实心红块。
            pen = QPen(color, 1.0)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(QBrush(fill))
            painter.drawLine(QPointF(i, l), QPointF(i, h))
            body_h = abs(c - o)
            if body_h < 1e-9:
                # 十字星：开=收，只留一条水平线，不能画成一条看不清的细缝
                painter.drawLine(QPointF(i - BODY_W / 2, c), QPointF(i + BODY_W / 2, c))
            else:
                painter.drawRect(QRectF(i - BODY_W / 2, min(o, c), BODY_W, body_h))
        painter.end()

    def paint(self, painter, *args):
        painter.drawPicture(0, 0, self.picture)

    def boundingRect(self):
        r = self.picture.boundingRect()
        return QRectF(r)


class _HoverPlot(pg.PlotWidget):
    """主图 / 量能 / MACD 三窗格共用：把鼠标位置换算成视图坐标发出去，用于联动十字光标。"""

    hover_pos = Signal(float, float)
    hover_left = Signal()

    def __init__(self, parent=None, **kwargs):
        super().__init__(parent, **kwargs)
        self.setMouseTracking(True)

    def mouseMoveEvent(self, ev):
        super().mouseMoveEvent(ev)
        try:
            if self.sceneBoundingRect().contains(ev.position()):
                pt = self.getPlotItem().vb.mapSceneToView(ev.position())
                self.hover_pos.emit(float(pt.x()), float(pt.y()))
        except Exception:
            pass

    def leaveEvent(self, ev):
        super().leaveEvent(ev)
        self.hover_left.emit()


MA_PERIODS = (5, 10, 20, 30, 60)


def _ma_color(n: int) -> str:
    """同花顺默认均线色：MA5 白 / MA10 黄 / MA20 紫 / MA30 青绿 / MA60 蓝（按主题校准）。"""
    return {5: T.MA5, 10: T.MA10, 20: T.MA20, 30: T.MA30, 60: T.MA60}[n]


class KlineWidget(QWidget):
    """同花顺展示标准的 A 股 K 线工作区。

    主图：蜡烛图（阳线空心红、阴线实心绿，十字星画横线，实体宽 0.86 无缝排列）
          + MA5/10/20/30/60 五条均线（同花顺配色，整段可视区间连续，不被 Y 轴裁切）。
    副图一：成交量柱，颜色与当日蜡烛同向（红涨绿跌）。
    副图二：MACD(12,26,9)，DIF（白）、DEA（黄）、红绿柱，Y 轴范围同时包住三条序列。
    顶部：两行信息栏（日期/开高低收/涨跌/涨幅/振幅/量/额 + 均线值 + MACD 值），
          三窗格联动十字光标（竖线贯穿三图、主图横线 + 价格标签、底部日期标签）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)

        info_css = f"color:{T.TEXT2}; padding:0 2px; font-family:{T.NUM_FONT_CSS}; font-size:10px;"
        self.info_ohlc = QLabel("")
        self.info_ma = QLabel("")
        for lbl in (self.info_ohlc, self.info_ma):
            lbl.setTextFormat(Qt.RichText)
            lbl.setStyleSheet(info_css)
            lbl.setMinimumHeight(15)
            lbl.setMaximumHeight(18)
            lay.addWidget(lbl)

        self.price = _HoverPlot(background=T.CANVAS)
        self.volume = _HoverPlot(background=T.CANVAS)
        self.macd = _HoverPlot(background=T.CANVAS)
        lay.addWidget(self.price, 5)
        lay.addWidget(self.volume, 2)
        lay.addWidget(self.macd, 2)
        for pw in (self.price, self.volume, self.macd):
            pw.setMenuEnabled(False)
            pw.hideButtons()
            pw.setMouseEnabled(x=True, y=False)
            pw.showGrid(x=False, y=True, alpha=0.14)
            p = pw.getPlotItem()
            for side in ("left", "bottom"):
                p.getAxis(side).setPen(pg.mkPen(T.AXIS))
                p.getAxis(side).setTextPen(pg.mkPen(T.MUTED))
                p.getAxis(side).setTickFont(T.num_font(7))
                p.getAxis(side).setStyle(tickLength=3)
        self.price.setLabel("left", "价格", color=T.MUTED)
        self.volume.setLabel("left", "量(万手)", color=T.MUTED)
        self.macd.setLabel("left", "MACD", color=T.MUTED)
        self.price.getPlotItem().hideAxis("bottom")
        self.volume.getPlotItem().hideAxis("bottom")
        self.volume.setXLink(self.price)
        self.macd.setXLink(self.price)
        self.price.getViewBox().enableAutoRange(x=False, y=True)

        # ---- 主图：蜡烛 + 收盘线（折线模式）+ 五条均线 ----
        self.candles = CandlestickItem()
        self.price.addItem(self.candles)
        self.close_line = self.price.plot([], pen=pg.mkPen(T.ACCENT2, width=1.6),
                                          connect="finite", name="收盘")
        self.ma_lines = {}
        for n in MA_PERIODS:
            self.ma_lines[n] = self.price.plot([], pen=pg.mkPen(_ma_color(n), width=1.15),
                                               connect="finite", name=f"MA{n}")
        # 兼容旧属性名（外部脚本可能引用）
        self.ma5, self.ma20, self.ma60 = self.ma_lines[5], self.ma_lines[20], self.ma_lines[60]

        # ---- 副图一：成交量（与蜡烛同色同向）----
        up_brush = QColor(T.UP); up_brush.setAlpha(175)
        dn_brush = QColor(T.DOWN); dn_brush.setAlpha(175)
        self.vol_up = pg.BarGraphItem(x=[], height=[], width=BODY_W, brush=pg.mkBrush(up_brush))
        self.vol_dn = pg.BarGraphItem(x=[], height=[], width=BODY_W, brush=pg.mkBrush(dn_brush))
        self.volume.addItem(self.vol_up)
        self.volume.addItem(self.vol_dn)

        # ---- 副图二：MACD（DIF 白、DEA 黄、柱红正绿负）----
        hist_up = QColor(T.UP); hist_up.setAlpha(215)
        hist_dn = QColor(T.DOWN); hist_dn.setAlpha(185)
        self.macd_up = pg.BarGraphItem(x=[], height=[], width=0.72, brush=pg.mkBrush(hist_up))
        self.macd_dn = pg.BarGraphItem(x=[], height=[], width=0.72, brush=pg.mkBrush(hist_dn))
        self.macd.addItem(self.macd_up)
        self.macd.addItem(self.macd_dn)
        self.macd_dif = self.macd.plot([], pen=pg.mkPen(T.DIF, width=1.15), connect="finite")
        self.macd_dea = self.macd.plot([], pen=pg.mkPen(T.DEA, width=1.15), connect="finite")
        self.macd_line, self.signal_line = self.macd_dif, self.macd_dea

        # ---- 联动十字光标 ----
        dash = pg.mkPen(T.MUTED, width=1, style=Qt.DashLine)
        self._vlines = []
        for pw in (self.price, self.volume, self.macd):
            ln = pg.InfiniteLine(angle=90, movable=False, pen=dash)
            ln.setZValue(50)
            ln.setVisible(False)
            pw.addItem(ln)
            self._vlines.append(ln)
        self._hline = pg.InfiniteLine(angle=0, movable=False, pen=dash)
        self._hline.setZValue(50)
        self._hline.setVisible(False)
        self.price.addItem(self._hline)
        tag_style = dict(fill=pg.mkBrush(QColor(T.CARD)), border=pg.mkPen(T.BORDER), color=T.TEXT)
        self._price_tag = pg.TextItem(anchor=(1, 0.5), **tag_style)  # 贴右边缘向左画，避免被裁掉
        self._date_tag = pg.TextItem(anchor=(0.5, 1), **tag_style)
        for tag in (self._price_tag, self._date_tag):
            tag.setFont(T.num_font(7.5))
            tag.setZValue(60)
            tag.setVisible(False)
        self.price.addItem(self._price_tag)
        self.macd.addItem(self._date_tag)
        for pw in (self.price, self.volume, self.macd):
            pw.hover_pos.connect(self._on_hover)
            pw.hover_left.connect(self._on_leave)

        # 空态：给出可读占位与稳定坐标范围，避免空白图出现 -400..400 这种无意义刻度
        self._empty_tip = pg.TextItem("等待 K 线数据…", color=T.MUTED, anchor=(0.5, 0.5))
        self._empty_tip.setPos(5, 50)
        self.price.addItem(self._empty_tip)
        self.price.setXRange(0, 10, padding=0)
        self.price.setYRange(0, 100, padding=0)
        self.volume.setYRange(0, 1, padding=0)
        self.macd.setYRange(-1, 1, padding=0)

        self._n = 0
        self._window = 120
        self._df = None
        self._dates = []
        self._arrays: dict = {}
        self._hover_i = None
        self._mode = "candle"
        self.set_mode("candle")  # 规范 §1.1：蜡烛图是默认主图
        self._render_info(None)

    # ------------------------------------------------------------------ 数据
    @staticmethod
    def _ma_series(df: pd.DataFrame) -> dict[int, np.ndarray]:
        """取（或补算）MA5/10/20/30/60。enrich 已算好时直接复用，保证与后端口径一致。"""
        out: dict[int, np.ndarray] = {}
        close = df["close"]
        for n in MA_PERIODS:
            col = f"ma{n}"
            arr = pd.to_numeric(df[col], errors="coerce").to_numpy(float) if col in df.columns \
                else np.full(len(df), np.nan)
            if not np.isfinite(arr).any():
                arr = close.rolling(n, min_periods=max(2, n // 2)).mean().to_numpy(float)
            out[n] = arr
        return out

    def set_data(self, df):
        if df is None or len(df) < 5:
            return
        df = df.reset_index(drop=True)
        self._df = df
        n = len(df)
        self._n = n
        self._empty_tip.setVisible(False)
        x = np.arange(n)
        o = df["open"].to_numpy(float)
        h = df["high"].to_numpy(float)
        l = df["low"].to_numpy(float)
        c = df["close"].to_numpy(float)
        self.candles.set_data([(i, o[i], h[i], l[i], c[i]) for i in range(n)])
        self.close_line.setData(x, c)
        dates = [str(d)[:10] for d in df["date"].tolist()]
        self._dates = dates
        mas = self._ma_series(df)
        for period, line in self.ma_lines.items():
            line.setData(x, mas[period])

        # 量柱：与蜡烛同一判定（收 >= 开为红）
        up = c >= o
        vol = df["volume"].to_numpy(float) / 1e4
        self.vol_up.setOpts(x=x[up], height=vol[up])
        self.vol_dn.setOpts(x=x[~up], height=vol[~up])

        # MACD：优先用 enrich 的列，缺失时按 12/26/9 现算
        if all(k in df.columns for k in ("macd", "macd_signal", "macd_hist")):
            dif = np.nan_to_num(df["macd"].to_numpy(float))
            dea = np.nan_to_num(df["macd_signal"].to_numpy(float))
            hist = np.nan_to_num(df["macd_hist"].to_numpy(float))
        else:
            ema12 = df["close"].ewm(span=12, adjust=False).mean()
            ema26 = df["close"].ewm(span=26, adjust=False).mean()
            dif = (ema12 - ema26).to_numpy(float)
            dea = pd.Series(dif).ewm(span=9, adjust=False).mean().to_numpy(float)
            hist = (dif - dea) * 2
        self.macd_dif.setData(x, dif)
        self.macd_dea.setData(x, dea)
        self.macd_up.setOpts(x=x[hist >= 0], height=hist[hist >= 0])
        self.macd_dn.setOpts(x=x[hist < 0], height=hist[hist < 0])

        axis = DateAxis(dates)
        self.macd.setAxisItems({"bottom": axis})
        amt = df["amount"].to_numpy(float) if "amount" in df.columns else None
        self._arrays = {"open": o, "high": h, "low": l, "close": c, "volume": vol,
                        "amount": amt, "ma": mas, "dif": dif, "dea": dea, "hist": hist}
        self._hover_i = None
        self._apply_range()
        self._refresh_ticks()
        self._set_y_ranges()
        self._hide_crosshair()
        self._render_info(n - 1)

    def _visible_start(self) -> int:
        w = self._window if self._window > 0 else self._n
        return max(0, self._n - w)

    def _refresh_ticks(self):
        if not self._dates:
            return
        n = len(self._dates)
        start = self._visible_start()
        # 五个内缩刻度，避免首尾标签被坐标轴 / 右侧价格标签裁掉
        idxs = sorted({start + int(round((n - 1 - start) * f))
                       for f in (0.05, 0.27, 0.5, 0.73, 0.95)})
        axis = self.macd.getAxis("bottom")
        if isinstance(axis, DateAxis):
            axis.setTicks([[(i, self._dates[i][2:7]) for i in idxs]])

    def set_mode(self, mode: str):
        """candle = 蜡烛图（默认）；line = 收盘价折线（仅趋势对比时选用）。"""
        self._mode = "line" if str(mode).lower() == "line" else "candle"
        is_line = self._mode == "line"
        self.candles.setVisible(not is_line)
        self.close_line.setVisible(is_line)
        for line in self.ma_lines.values():
            line.setVisible(True)

    def _set_y_ranges(self):
        """Y 轴范围同时包住蜡烛、五条均线与 MACD 三条序列——分析线不允许被裁断。"""
        if self._df is None or self._n <= 0:
            return
        a = self._arrays
        s = self._visible_start()
        lo = float(np.nanmin(a["low"][s:]))
        hi = float(np.nanmax(a["high"][s:]))
        for n in MA_PERIODS:
            v = a["ma"][n][s:]
            if np.isfinite(v).any():
                lo = min(lo, float(np.nanmin(v)))
                hi = max(hi, float(np.nanmax(v)))
        pad = (hi - lo) * 0.05 + 1e-6
        self.price.setYRange(lo - pad, hi + pad, padding=0)

        vol = a["volume"][s:]
        vmax = float(np.nanmax(vol)) if np.isfinite(vol).any() else 1.0
        self.volume.setYRange(0, vmax * 1.15 + 1e-6, padding=0)

        m = 1e-9
        for key in ("hist", "dif", "dea"):
            v = a[key][s:]
            if np.isfinite(v).any():
                m = max(m, abs(float(np.nanmin(v))), abs(float(np.nanmax(v))))
        self.macd.setYRange(-m * 1.18, m * 1.18, padding=0)

    def _apply_range(self):
        if self._n <= 0:
            return
        s = self._visible_start()
        # 左右各留 0.8 根 K 的边距：首尾蜡烛与虚线不被绘图区边缘切半（同花顺同样留边）
        self.price.setXRange(s - 0.8, self._n - 1 + 0.8, padding=0)

    def set_window(self, days: int):
        self._window = days
        self._apply_range()
        self._refresh_ticks()
        self._set_y_ranges()
        self._hide_crosshair()
        if self._n > 0:
            self._render_info(self._n - 1)

    # ------------------------------------------------------------------ 十字光标 + 信息栏
    def _hide_crosshair(self):
        for ln in self._vlines:
            ln.setVisible(False)
        self._hline.setVisible(False)
        self._price_tag.setVisible(False)
        self._date_tag.setVisible(False)

    def _on_hover(self, x: float, y: float):
        if self._n <= 0 or not self._arrays:
            return
        i = int(round(x))
        s = self._visible_start()
        if i < s or i > self._n - 1:
            return
        self._show_bar(i, y)

    def _on_leave(self):
        self._hover_i = None
        self._hide_crosshair()
        if self._n > 0:
            self._render_info(self._n - 1)

    def _show_bar(self, i: int, y: float | None = None):
        """把十字光标与两行信息栏定位到第 i 根 K（同时供鼠标悬停与回归测试调用）。"""
        if self._n <= 0 or not self._arrays:
            return
        i = max(0, min(self._n - 1, int(i)))
        self._hover_i = i
        for ln in self._vlines:
            ln.setPos(i)
            ln.setVisible(True)
        self._render_info(i)
        if y is not None:
            self._hline.setPos(y)
            self._hline.setVisible(True)
            xr = self.price.viewRange()[0][1]
            self._price_tag.setText(f"{y:.2f}")
            self._price_tag.setPos(xr - 0.35, y)
            self._price_tag.setVisible(True)
        if self._dates:
            yb, yt = self.macd.viewRange()[1]
            self._date_tag.setText(self._dates[i])
            self._date_tag.setPos(i, yb + (yt - yb) * 0.015)
            self._date_tag.setVisible(True)

    @staticmethod
    def _sp(text: str, color: str) -> str:
        return f'<span style="color:{color}">{text}</span>'

    def _render_info(self, i):
        if i is None or self._n <= 0 or not self._arrays:
            self.info_ohlc.setText("")
            self.info_ma.setText("")
            return
        i = max(0, min(self._n - 1, int(i)))
        a = self._arrays
        o, h, l, c = (float(a[k][i]) for k in ("open", "high", "low", "close"))
        prev = float(a["close"][i - 1]) if i > 0 else o
        chg = c - prev
        pctv = (chg / prev * 100.0) if prev else 0.0
        amp = ((h - l) / prev * 100.0) if prev else 0.0
        up, dn = chg > 1e-9, chg < -1e-9
        tone = T.UP if up else T.DOWN if dn else T.FLAT
        arrow = "▲" if up else "▼" if dn else "—"
        sp = self._sp

        def cc(v: float) -> str:  # 同花顺规则：开/高/低/收 相对昨收着色
            return T.UP if v > prev + 1e-12 else T.DOWN if v < prev - 1e-12 else T.TEXT

        parts = [
            sp(self._dates[i], T.TEXT2),
            sp("开", T.MUTED), sp(f"{o:.2f}", cc(o)),
            sp("高", T.MUTED), sp(f"{h:.2f}", cc(h)),
            sp("低", T.MUTED), sp(f"{l:.2f}", cc(l)),
            sp("收", T.MUTED), sp(f"{c:.2f}", cc(c)),
            sp("涨跌", T.MUTED), sp(f"{chg:+.2f}", tone),
            sp("涨幅", T.MUTED), sp(f"{arrow} {pctv:+.2f}%", tone),
            sp("振幅", T.MUTED), sp(f"{amp:.2f}%", T.TEXT2),
            sp("量", T.MUTED), sp(f"{float(a['volume'][i]):.2f}万手", T.TEXT2),
        ]
        amt = a.get("amount")
        if amt is not None and np.isfinite(amt[i]):
            parts += [sp("额", T.MUTED), sp(f"{amt[i] / 1e8:.2f}亿", T.TEXT2)]
        self.info_ohlc.setText("  ".join(parts))

        ma_parts = []
        for n in MA_PERIODS:
            v = float(a["ma"][n][i])
            txt = f"{v:.2f}" if np.isfinite(v) else "--"
            ma_parts.append(sp(f"MA{n}: {txt}", _ma_color(n)))
        hist_v = float(a["hist"][i])
        macd_parts = [
            sp("MACD(12,26,9)", T.MUTED),
            sp(f"DIF: {float(a['dif'][i]):+.3f}", T.DIF),
            sp(f"DEA: {float(a['dea'][i]):+.3f}", T.DEA),
            sp(f"柱: {hist_v:+.3f}", T.UP if hist_v >= 0 else T.DOWN),
        ]
        self.info_ma.setText("   ".join(ma_parts) + "      " + "  ".join(macd_parts))


class ChipChart(QWidget):
    """筹码分布横向柱：现价以下为获利盘（红），以上为套牢盘（蓝）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._chips = {}
        self.setMinimumWidth(250)
        self.setMinimumHeight(320)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, chips: dict | None):
        self._chips = chips or {}
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if not self._chips:
            p.setPen(QPen(QColor(T.MUTED)))
            p.setFont(T.ui_font(9))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "等待筹码数据")
            return
        ml, mr, mt, mb = 44, 42, 22, 18
        centers = self._chips.get("centers", [])
        weights = self._chips.get("weights", [])
        if not centers or not weights:
            return
        lo = float(self._chips.get("low", min(centers)))
        hi = float(self._chips.get("high", max(centers)))
        if hi - lo < 1e-9:
            hi = lo + 1
        price = float(self._chips.get("price", 0))
        maxw = max(weights) or 1.0
        n = len(centers)
        ph = (h - mt - mb) / max(1, n)
        bar_h = max(2.0, ph * 0.72)
        # 价格网格
        p.setFont(T.num_font(8))
        for k in range(5):
            v = hi - (hi - lo) * k / 4
            y = mt + (h - mt - mb) * k / 4
            p.setPen(QPen(QColor(T.GRID), 1, Qt.DashLine))
            p.drawLine(QPointF(ml, y), QPointF(w - mr, y))
            p.setPen(QPen(QColor(T.MUTED)))
            p.drawText(QRectF(0, y - 8, ml - 5, 16), Qt.AlignRight | Qt.AlignVCenter, f"{v:.2f}")
        # 筹码条
        for c, wt in zip(centers, weights):
            y = mt + (hi - c) / (hi - lo) * (h - mt - mb)
            x2 = ml + (w - ml - mr) * min(1.0, float(wt) / maxw)
            color = QColor(T.UP if c <= price else T.BLUE)
            color.setAlpha(170 if c <= price else 130)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRect(QRectF(ml, y - bar_h / 2, max(1.0, x2 - ml), bar_h))
        # 现价线（中性注释线：用主文字色，不占用涨跌语义色）
        y_price = mt + (hi - price) / (hi - lo) * (h - mt - mb)
        p.setPen(QPen(QColor(T.TEXT), 1.4, Qt.DashLine))
        p.drawLine(QPointF(ml, y_price), QPointF(w - mr + 4, y_price))
        p.setPen(QPen(QColor(T.TEXT)))
        p.setFont(T.num_font(8, bold=True))
        p.drawText(QRectF(w - mr + 2, y_price - 9, mr - 2, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{price:.2f}")
        # 图例（附 ▲/▼ 符号，颜色不是唯一信息通道）
        p.setFont(T.ui_font(8))
        p.setPen(QPen(QColor(T.UP)))
        p.drawText(QRectF(ml, 2, 90, 16), Qt.AlignLeft, "▲ 获利盘")
        p.setPen(QPen(QColor(T.BLUE)))
        p.drawText(QRectF(ml + 76, 2, 90, 16), Qt.AlignLeft, "▼ 套牢盘")


class LineChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.plot = pg.PlotWidget(background=T.CANVAS)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.plot.showGrid(x=False, y=True, alpha=0.12)
        p = self.plot.getPlotItem()
        for name in ("left", "bottom"):
            p.getAxis(name).setPen(pg.mkPen(T.AXIS))
            p.getAxis(name).setTextPen(pg.mkPen(T.MUTED))
            p.getAxis(name).setTickFont(T.num_font(7))
        lay.addWidget(self.plot)
        self._line = self.plot.plot([], pen=pg.mkPen(T.ACCENT, width=1.4))
        self._base = self.plot.plot([], pen=pg.mkPen(T.AXIS, width=1, style=Qt.DashLine))
        self.setMinimumHeight(150)

    def set_series(self, values, baseline: float | None = None, color: str | None = None):
        color = color or T.ACCENT
        vals = np.asarray(values, dtype=float)
        if vals.size == 0:
            return
        x = np.arange(len(vals))
        self._line.setData(x, vals, pen=pg.mkPen(color, width=1.4))
        if baseline is not None:
            self._base.setData(x, np.full(len(vals), baseline))
        lo, hi = np.nanmin(vals), np.nanmax(vals)
        if baseline is not None:
            lo, hi = min(lo, baseline), max(hi, baseline)
        # 净值/情绪序列可能完全平直；给一个最小可视跨度，避免纵轴出现
        # 1.0000005 / 0.9999995 这种无意义的浮点刻度。
        if hi - lo < 0.01:
            mid = (hi + lo) / 2
            lo, hi = mid - 0.005, mid + 0.005
        pad = (hi - lo) * 0.08
        self.plot.setYRange(lo - pad, hi + pad, padding=0)
        self.plot.setXRange(0, max(1, len(vals) - 1), padding=0)


class CalibrationChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._data = []
        self.setMinimumHeight(150)

    def set_data(self, data):
        self._data = data or []
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        ml, mr, mt, mb = 38, 16, 12, 24
        p.setPen(QPen(QColor(T.BORDER), 1))
        p.setBrush(QColor(T.CARD))
        p.drawRect(QRectF(ml, mt, w - ml - mr, h - mt - mb))
        p.setPen(QPen(QColor(T.AXIS), 1, Qt.DashLine))
        p.drawLine(QPointF(ml, h - mb), QPointF(w - mr, mt))
        p.setPen(QPen(QColor(T.MUTED)))
        p.setFont(T.ui_font(8))
        p.drawText(QRectF(ml, h - mb + 4, w - ml - mr, 16), Qt.AlignCenter, "预测概率")
        p.drawText(QRectF(0, mt, ml - 4, h - mt - mb), Qt.AlignCenter, "实际")
        for d in self._data:
            x = ml + float(d["pred"]) * (w - ml - mr)
            y = h - mb - float(d["real"]) * (h - mt - mb)
            p.setBrush(QColor(T.ACCENT))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(x, y), max(3, min(6, 2 + d.get("n", 1) ** 0.5)), max(3, min(6, 2 + d.get("n", 1) ** 0.5)))
        p.setPen(QPen(QColor(T.MUTED)))
        p.setFont(T.num_font(7))
        p.drawText(QRectF(ml - 30, mt - 2, 28, 14), Qt.AlignRight, "1.0")
        p.drawText(QRectF(ml - 30, h - mb - 12, 28, 14), Qt.AlignRight, "0.0")

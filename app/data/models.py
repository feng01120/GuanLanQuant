"""数据模型。"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Quote:
    symbol: str
    name: str
    price: float = 0.0
    prev_close: float = 0.0
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    volume: float = 0.0
    amount: float = 0.0
    pct: float = 0.0
    turnover: float = 0.0
    pe: float = 0.0
    pb: float = 0.0
    market_cap: float = 0.0
    float_cap: float = 0.0
    industry: str = ""
    up_count: int | None = None
    down_count: int | None = None
    flat_count: int | None = None
    ts: float = 0.0
    source: str = ""
    authority: str = ""
    is_index: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    pct: float = 0.0
    turnover: float = 0.0

    def to_tuple(self, symbol: str) -> tuple:
        return (symbol, self.date, self.open, self.high, self.low, self.close,
                self.volume, self.amount, self.pct, self.turnover)


@dataclass
class NewsItem:
    time: str
    title: str
    summary: str = ""
    url: str = ""
    source: str = "东方财富"
    sentiment: float = 0.0
    tags: list[str] = field(default_factory=list)


@dataclass
class Board:
    code: str
    name: str
    pct: float
    amount: float = 0.0
    inflow: float = 0.0
    up: int = 0
    down: int = 0
    leader: str = ""


@dataclass
class MacroPoint:
    key: str
    label: str
    value: float
    unit: str
    date: str
    source: str
    authority: str
    change: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Announcement:
    time: str
    title: str
    url: str = ""
    source: str = "巨潮资讯"
    kind: str = ""

"""SQLite 持久层：K线、预测、校准记录、组合、插件健康。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from ..config import DB_PATH
from ..util import log


SCHEMA = """
CREATE TABLE IF NOT EXISTS bars(
  symbol TEXT NOT NULL, date TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL,
  volume REAL, amount REAL, pct REAL, turnover REAL,
  PRIMARY KEY(symbol, date)
);
CREATE INDEX IF NOT EXISTS idx_bars_symbol_date ON bars(symbol, date);

CREATE TABLE IF NOT EXISTS quotes(
  symbol TEXT PRIMARY KEY, name TEXT, price REAL, pct REAL, ts REAL, payload TEXT
);

CREATE TABLE IF NOT EXISTS forecasts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, symbol TEXT, name TEXT,
  horizon INTEGER, prob REAL, exp_ret REAL, low REAL, high REAL,
  score REAL, model TEXT, target_date TEXT, evaluated INTEGER DEFAULT 0, realized REAL
);

CREATE TABLE IF NOT EXISTS cycles(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, status TEXT, message TEXT, stats TEXT
);

CREATE TABLE IF NOT EXISTS sentiment(
  ts REAL, score REAL, breadth REAL, limit_up INTEGER, limit_down INTEGER,
  amount REAL, note TEXT
);

CREATE TABLE IF NOT EXISTS weights(
  model TEXT, horizon INTEGER, weight REAL, hit REAL, n INTEGER, updated REAL,
  PRIMARY KEY(model, horizon)
);

CREATE TABLE IF NOT EXISTS plugin_health(
  plugin TEXT PRIMARY KEY, ok INTEGER, latency REAL, message TEXT, ts REAL
);

CREATE TABLE IF NOT EXISTS portfolio(
  id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, name TEXT, qty REAL, cost REAL,
  ts REAL, note TEXT
);

CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.Lock()
        self.init()

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=8000")
            self._local.conn = c
        return c

    def init(self) -> None:
        with self._write_lock:
            self._conn().executescript(SCHEMA)
            self._conn().commit()

    # ------------------------------------------------------------------ bars
    def upsert_bars(self, symbol: str, bars: Iterable) -> int:
        rows = [b.to_tuple(symbol) if hasattr(b, "to_tuple") else tuple(b) for b in bars]
        if not rows:
            return 0
        with self._write_lock:
            c = self._conn()
            c.executemany(
                "INSERT INTO bars(symbol,date,open,high,low,close,volume,amount,pct,turnover) "
                "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,date) DO UPDATE SET "
                "open=excluded.open,high=excluded.high,low=excluded.low,close=excluded.close,"
                # 腾讯/新浪 K 线没有成交额、换手率字段，回退源补 K 线时
                # 不能用 0 覆盖东财已有的真实值。
                "volume=excluded.volume,"
                "amount=CASE WHEN excluded.amount>0 THEN excluded.amount ELSE bars.amount END,"
                "pct=CASE WHEN excluded.pct<>0 THEN excluded.pct ELSE bars.pct END,"
                "turnover=CASE WHEN excluded.turnover>0 THEN excluded.turnover ELSE bars.turnover END",
                rows,
            )
            c.commit()
        return len(rows)

    def set_bar_amount(self, symbol: str, date: str, amount: float) -> None:
        """用实时报价补当天日 K 的成交额。

        东财 K 线被网络拦截时，腾讯/新浪日 K 没有成交额字段，日 K 里的
        amount 会是 0。实时报价本身有成交额，用它补齐当天这一根，后续
        20 日均量才有真实数据可用。
        """
        if not amount or amount <= 0:
            return
        with self._write_lock:
            c = self._conn()
            c.execute("UPDATE bars SET amount=? WHERE symbol=? AND date=? "
                      "AND (amount<=0 OR amount<?)",
                      (float(amount), symbol, str(date)[:10], float(amount)))
            c.commit()

    def get_bars(self, symbol: str, limit: int = 900) -> pd.DataFrame:
        cur = self._conn().execute(
            "SELECT date,open,high,low,close,volume,amount,pct,turnover FROM bars "
            "WHERE symbol=? ORDER BY date DESC LIMIT ?", (symbol, int(limit)))
        rows = cur.fetchall()
        if not rows:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close",
                                         "volume", "amount", "pct", "turnover"])
        df = pd.DataFrame([dict(r) for r in rows])
        return df.sort_values("date").reset_index(drop=True)

    def last_bar_date(self, symbol: str) -> str | None:
        cur = self._conn().execute("SELECT MAX(date) AS d FROM bars WHERE symbol=?", (symbol,))
        row = cur.fetchone()
        return row["d"] if row and row["d"] else None

    def bar_count(self, symbol: str) -> int:
        cur = self._conn().execute("SELECT COUNT(*) AS n FROM bars WHERE symbol=?", (symbol,))
        return int(cur.fetchone()["n"])

    # ------------------------------------------------------------------ quotes
    def save_quote(self, q) -> None:
        # 备用源通常不带行业字段；覆盖前保留上一次已知行业，避免页面变“未分类”。
        if not getattr(q, "industry", ""):
            old = self.get_quote(q.symbol) or {}
            old_industry = old.get("industry", "") if isinstance(old, dict) else ""
            if old_industry:
                try:
                    q.industry = old_industry
                except Exception:
                    pass
        payload = json.dumps(q.to_dict(), ensure_ascii=False)
        with self._write_lock:
            self._conn().execute(
                "INSERT INTO quotes(symbol,name,price,pct,ts,payload) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(symbol) DO UPDATE SET "
                "name=CASE WHEN excluded.name<>'' THEN excluded.name ELSE quotes.name END,"
                "price=CASE WHEN excluded.price>0 THEN excluded.price ELSE quotes.price END,"
                "pct=excluded.pct,ts=excluded.ts,"
                "payload=CASE WHEN excluded.price>0 AND excluded.name<>'' "
                "THEN excluded.payload ELSE quotes.payload END",
                (q.symbol, q.name, q.price, q.pct, q.ts, payload),
            )
            self._conn().commit()

    def get_quote(self, symbol: str) -> dict | None:
        cur = self._conn().execute("SELECT payload FROM quotes WHERE symbol=?", (symbol,))
        row = cur.fetchone()
        if not row:
            return None
        try:
            return json.loads(row["payload"])
        except Exception:
            return None

    # ------------------------------------------------------------------ forecasts
    def save_forecast(self, symbol: str, name: str, horizon: int, prob: float, exp_ret: float,
                      low: float, high: float, score: float, model: str, target_date: str) -> int:
        with self._write_lock:
            cur = self._conn().execute(
                "INSERT INTO forecasts(ts,symbol,name,horizon,prob,exp_ret,low,high,score,model,target_date) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), symbol, name, horizon, prob, exp_ret, low, high, score, model, target_date),
            )
            self._conn().commit()
            return int(cur.lastrowid)

    def has_forecast_since(self, symbol: str, horizon: int, target_date: str, since_ts: float) -> bool:
        cur = self._conn().execute(
            "SELECT 1 FROM forecasts WHERE symbol=? AND horizon=? AND target_date=? AND ts>=? LIMIT 1",
            (symbol, int(horizon), target_date, since_ts))
        return cur.fetchone() is not None

    def forecast_symbols(self) -> list[str]:
        cur = self._conn().execute("SELECT DISTINCT symbol FROM forecasts")
        return [r["symbol"] for r in cur.fetchall()]

    def pending_forecasts(self, last_dates: dict[str, str]) -> list[dict]:
        """返回已到验证日、尚未评估的预测。"""
        cur = self._conn().execute(
            "SELECT * FROM forecasts WHERE evaluated=0 ORDER BY ts ASC LIMIT 500")
        rows = [dict(r) for r in cur.fetchall()]
        ready = []
        for r in rows:
            ld = last_dates.get(r["symbol"])
            if ld and r["target_date"] and r["target_date"] <= ld:
                ready.append(r)
        return ready

    def mark_evaluated(self, fid: int, realized: float, hit: int) -> None:
        with self._write_lock:
            self._conn().execute(
                "UPDATE forecasts SET evaluated=1, realized=? WHERE id=?", (realized, fid))
            self._conn().commit()

    def save_weights(self, weights: list[dict]) -> None:
        with self._write_lock:
            c = self._conn()
            for w in weights:
                c.execute(
                    "INSERT INTO weights(model,horizon,weight,hit,n,updated) VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(model,horizon) DO UPDATE SET weight=excluded.weight,"
                    "hit=excluded.hit,n=excluded.n,updated=excluded.updated",
                    (w["model"], int(w["horizon"]), float(w["weight"]), float(w["hit"]),
                     int(w["n"]), time.time()))
            c.commit()

    def load_weights(self) -> list[dict]:
        cur = self._conn().execute("SELECT * FROM weights ORDER BY horizon, model")
        return [dict(r) for r in cur.fetchall()]

    def forecast_accuracy(self) -> list[dict]:
        cur = self._conn().execute(
            "SELECT horizon, COUNT(*) n, AVG(ABS(prob-0.5)) conf, "
            "AVG(CASE WHEN (prob>0.5 AND realized>0) OR (prob<=0.5 AND realized<=0) THEN 1.0 ELSE 0 END) hit "
            "FROM forecasts WHERE evaluated=1 GROUP BY horizon ORDER BY horizon")
        return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------ cycles
    def add_cycle(self, status: str, message: str, stats: dict | None = None) -> None:
        with self._write_lock:
            self._conn().execute(
                "INSERT INTO cycles(ts,status,message,stats) VALUES(?,?,?,?)",
                (time.time(), status, message, json.dumps(stats or {}, ensure_ascii=False)))
            self._conn().commit()

    def recent_cycles(self, n: int = 30) -> list[dict]:
        cur = self._conn().execute(
            "SELECT ts,status,message,stats FROM cycles ORDER BY id DESC LIMIT ?", (n,))
        return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------ sentiment
    def save_sentiment(self, score: float, breadth: float, limit_up: int, limit_down: int,
                       amount: float, note: str) -> None:
        with self._write_lock:
            self._conn().execute(
                "INSERT INTO sentiment(ts,score,breadth,limit_up,limit_down,amount,note) "
                "VALUES(?,?,?,?,?,?,?)",
                (time.time(), score, breadth, limit_up, limit_down, amount, note))
            self._conn().commit()

    def sentiment_history(self, n: int = 200) -> list[dict]:
        cur = self._conn().execute(
            "SELECT ts,score,breadth,limit_up,limit_down,amount,note FROM sentiment ORDER BY ts DESC LIMIT ?",
            (n,))
        return [dict(r) for r in reversed(cur.fetchall())]

    # ------------------------------------------------------------------ plugins
    def save_plugin_health(self, plugin: str, ok: bool, latency: float, message: str) -> None:
        with self._write_lock:
            self._conn().execute(
                "INSERT INTO plugin_health(plugin,ok,latency,message,ts) VALUES(?,?,?,?,?) "
                "ON CONFLICT(plugin) DO UPDATE SET ok=excluded.ok,latency=excluded.latency,"
                "message=excluded.message,ts=excluded.ts",
                (plugin, int(ok), latency, message, time.time()))
            self._conn().commit()

    def plugin_health(self) -> list[dict]:
        cur = self._conn().execute("SELECT * FROM plugin_health")
        return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------ portfolio
    def portfolio_list(self) -> list[dict]:
        cur = self._conn().execute("SELECT * FROM portfolio ORDER BY id")
        return [dict(r) for r in cur.fetchall()]

    def portfolio_add(self, symbol: str, name: str, qty: float, cost: float, note: str = "") -> int:
        with self._write_lock:
            cur = self._conn().execute(
                "INSERT INTO portfolio(symbol,name,qty,cost,ts,note) VALUES(?,?,?,?,?,?)",
                (symbol, name, qty, cost, time.time(), note))
            self._conn().commit()
            return int(cur.lastrowid)

    def portfolio_update(self, pid: int, qty: float, cost: float) -> None:
        with self._write_lock:
            self._conn().execute("UPDATE portfolio SET qty=?, cost=? WHERE id=?", (qty, cost, pid))
            self._conn().commit()

    def portfolio_delete(self, pid: int) -> None:
        with self._write_lock:
            self._conn().execute("DELETE FROM portfolio WHERE id=?", (pid,))
            self._conn().commit()

    # ------------------------------------------------------------------ meta
    def meta_set(self, key: str, value: Any) -> None:
        with self._write_lock:
            self._conn().execute(
                "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))
            self._conn().commit()

    def meta_get(self, key: str, default=None):
        cur = self._conn().execute("SELECT value FROM meta WHERE key=?", (key,))
        row = cur.fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    def stats(self) -> dict:
        out = {}
        for table in ("bars", "forecasts", "cycles", "sentiment", "portfolio"):
            try:
                out[table] = self._conn().execute(f"SELECT COUNT(*) n FROM {table}").fetchone()["n"]
            except Exception:
                out[table] = 0
        try:
            out["db_mb"] = round(self.path.stat().st_size / 1024 / 1024, 2)
        except Exception:
            out["db_mb"] = 0
        return out

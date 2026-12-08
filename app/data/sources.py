"""行情与官方数据源。

权威等级说明：
- official  : 交易所/巨潮/外汇交易中心/统计局原始数据
- public    : 公开行情接口（东方财富/腾讯/新浪），非官方授权通道，仅作展示
- fallback  : 备用通道
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Iterable

from ..util import log, safe_float
from .http import HttpClient
from .models import Announcement, Bar, Board, MacroPoint, NewsItem, Quote

EM_QUOTE_FIELDS = ("f1,f2,f3,f4,f5,f6,f8,f9,f10,f12,f13,f14,f15,f16,f17,f18,"
                   "f20,f23,f62,f100,f104,f105,f106,f127,f162,f167")
EM_INDEX_SECIDS = {"1.000001", "0.399001", "0.399006", "1.000300", "1.000016", "1.000688"}


def symbol_to_secid(symbol: str) -> str:
    s = str(symbol).strip().upper()
    if "." in s:
        return s
    s = s.replace("SH", "").replace("SZ", "").replace("BJ", "").zfill(6)
    if s.startswith(("6", "9", "5")) or s.startswith("688"):
        return f"1.{s}"
    return f"0.{s}"


def secid_to_symbol(secid: str, is_index: bool = False) -> str:
    return secid if is_index else secid.split(".")[-1]


def market_prefix(symbol: str) -> str:
    """腾讯/新浪行情代码前缀。

    这里不能只看 ``symbol_to_secid`` 的 1/0 市场位：北交所的东财 secid
    也是 0.xxxxxx，但腾讯/新浪使用 bj 前缀。按原始六位代码判断更稳妥。
    """
    raw = str(symbol or "").strip().lower()
    if raw.startswith(("sh", "sz", "bj")):
        return raw[:2]
    if "." in raw:
        market, code = raw.split(".", 1)
        code = code.zfill(6)
        if code.startswith(("4", "8", "920")):
            return "bj"
        return "sh" if market == "1" else "sz"
    code = raw.split(".")[-1].zfill(6)
    if code.startswith(("4", "8", "920")):
        return "bj"
    return "sh" if code.startswith(("6", "9", "5")) else "sz"


def _f(row: dict, key: str, default=0.0) -> float:
    return safe_float(row.get(key), default)


class EastmoneySource:
    id = "datasource.eastmoney"
    name = "东方财富公开行情"
    authority = "public"
    capabilities = ["quote.realtime", "bar.daily", "bar.intraday", "moneyflow",
                    "market.breadth", "board.list", "limit.pool", "stock.list",
                    "stock.search", "news.market", "announcement.stock"]

    def __init__(self, http: HttpClient):
        self.http = http

    # ------------------------------------------------------------------ 实时
    def quotes(self, symbols: Iterable[str], index_secids: set[str] | None = None) -> dict[str, Quote]:
        secids = []
        is_index_map = {}
        for s in symbols:
            secid = symbol_to_secid(s)
            secids.append(secid)
            is_index_map[secid] = secid in (index_secids or EM_INDEX_SECIDS)
        if not secids:
            return {}
        data = self.http.get_json(
            "https://push2.eastmoney.com/api/qt/ulist.np/get",
            params={"fltt": 2, "invt": 2, "secids": ",".join(secids), "fields": EM_QUOTE_FIELDS},
        )
        out: dict[str, Quote] = {}
        for row in (data.get("data") or {}).get("diff") or []:
            secid = f"{row.get('f13')}.{row.get('f12')}"
            is_idx = is_index_map.get(secid, False) or secid in EM_INDEX_SECIDS
            q = Quote(
                symbol=secid if is_idx else str(row.get("f12")),
                name=str(row.get("f14") or ""),
                price=_f(row, "f2"), prev_close=_f(row, "f18"),
                open=_f(row, "f17"), high=_f(row, "f15"), low=_f(row, "f16"),
                volume=_f(row, "f5"), amount=_f(row, "f6"), pct=_f(row, "f3"),
                turnover=_f(row, "f8"), pe=_f(row, "f9"), pb=_f(row, "f23"),
                market_cap=_f(row, "f20"), float_cap=_f(row, "f20"),
                industry=str(row.get("f100") or ""),
                up_count=int(_f(row, "f104")) if str(row.get("f104")).lstrip("-").isdigit() else None,
                down_count=int(_f(row, "f105")) if str(row.get("f105")).lstrip("-").isdigit() else None,
                flat_count=int(_f(row, "f106")) if str(row.get("f106")).lstrip("-").isdigit() else None,
                ts=time.time(), source="eastmoney", authority="public", is_index=is_idx,
            )
            out[q.symbol] = q
        return out

    def quote(self, symbol: str) -> Quote | None:
        q = self.quotes([symbol])
        return q.get(symbol) or (next(iter(q.values())) if q else None)

    # ------------------------------------------------------------------ K线
    def bars(self, symbol: str, limit: int = 900) -> list[Bar]:
        secid = symbol_to_secid(symbol)
        data = self.http.get_json(
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            params={"secid": secid, "klt": 101, "fqt": 1, "beg": 0, "end": 20500101,
                    "lmt": max(60, min(int(limit), 1500)),
                    "fields1": "f1,f2,f3,f4,f5,f6",
                    "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"},
            cache_ttl=0,
        )
        d = data.get("data") or {}
        out: list[Bar] = []
        for line in d.get("klines") or []:
            p = line.split(",")
            if len(p) < 7:
                continue
            close = safe_float(p[2])
            if close <= 0.01:  # 前复权早期可能出现负价，丢弃
                continue
            out.append(Bar(
                date=p[0], open=safe_float(p[1]), close=close, high=safe_float(p[3]),
                low=safe_float(p[4]), volume=safe_float(p[5]), amount=safe_float(p[6]),
                pct=safe_float(p[8]) if len(p) > 8 else 0.0,
                turnover=safe_float(p[10]) if len(p) > 10 else 0.0,
            ))
        return out[-max(60, int(limit)):]

    def intraday(self, symbol: str, klt: int = 5, limit: int = 240) -> list[Bar]:
        secid = symbol_to_secid(symbol)
        data = self.http.get_json(
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            params={"secid": secid, "klt": klt, "fqt": 1, "beg": 0, "end": 20500101,
                    "lmt": limit, "fields1": "f1,f2,f3,f4,f5,f6",
                    "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"},
        )
        out = []
        for line in (data.get("data") or {}).get("klines") or []:
            p = line.split(",")
            if len(p) < 7:
                continue
            out.append(Bar(date=p[0], open=safe_float(p[1]), close=safe_float(p[2]),
                           high=safe_float(p[3]), low=safe_float(p[4]),
                           volume=safe_float(p[5]), amount=safe_float(p[6]),
                           pct=safe_float(p[8]) if len(p) > 8 else 0.0))
        return out

    # ------------------------------------------------------------------ 资金流
    def money_flow(self, symbol: str, limit: int = 60) -> list[dict]:
        secid = symbol_to_secid(symbol)
        data = self.http.get_json(
            "https://push2.eastmoney.com/api/qt/stock/fflow/kline/get",
            params={"lmt": limit, "klt": 101, "secid": secid,
                    "fields1": "f1,f2,f3,f7",
                    "fields2": "f51,f52,f53,f54,f55,f56"},
        )
        out = []
        for line in (data.get("data") or {}).get("klines") or []:
            p = line.split(",")
            if len(p) < 3:
                continue
            out.append({
                "date": p[0], "main": safe_float(p[1]), "small": safe_float(p[2]),
                "mid": safe_float(p[3]) if len(p) > 3 else 0.0,
                "large": safe_float(p[4]) if len(p) > 4 else 0.0,
                "xlarge": safe_float(p[5]) if len(p) > 5 else 0.0,
            })
        return out

    # ------------------------------------------------------------------ 市场宽度
    def market_snapshot(self) -> dict:
        from ..config import INDICES
        qs = self.quotes([s for s, _, _ in INDICES])
        up = sum((q.up_count or 0) for q in qs.values())
        down = sum((q.down_count or 0) for q in qs.values())
        flat = sum((q.flat_count or 0) for q in qs.values())
        amount = sum(q.amount for q in qs.values())
        return {"quotes": qs, "up": up, "down": down, "flat": flat, "amount": amount,
                "breadth": (up / max(1, up + down))}

    def boards(self, limit: int = 60) -> list[Board]:
        data = self.http.get_json(
            "https://push2.eastmoney.com/api/qt/clist/get",
            params={"pn": 1, "pz": limit, "po": 1, "np": 1, "fltt": 2, "fid": "f3",
                    "fs": "m:90+t:2", "fields": "f12,f14,f3,f6,f62,f104,f105,f128"},
        )
        out = []
        for row in (data.get("data") or {}).get("diff") or []:
            out.append(Board(
                code=str(row.get("f12") or ""), name=str(row.get("f14") or ""),
                pct=_f(row, "f3"), amount=_f(row, "f6"), inflow=_f(row, "f62"),
                up=int(_f(row, "f104")), down=int(_f(row, "f105")),
                leader=str(row.get("f128") or ""),
            ))
        return out

    def limit_pool(self, d: date | None = None) -> dict:
        d = d or date.today()
        ds = d.strftime("%Y%m%d")
        out = {"date": ds, "up_count": 0, "down_count": 0, "up": [], "down": []}
        try:
            data = self.http.get_json(
                "https://push2ex.eastmoney.com/getTopicZTPool",
                params={"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
                        "Pageindex": 0, "pagesize": 100, "sort": "fbt:asc", "date": ds},
                cache_ttl=60,
            )
            out["up_count"] = int((data.get("data") or {}).get("tc") or 0)
            for row in (data.get("data") or {}).get("pool") or []:
                out["up"].append({"code": row.get("c"), "name": row.get("n"),
                                  "pct": row.get("zdp"), "boards": row.get("lbc"),
                                  "industry": row.get("hybk")})
        except Exception as e:
            log.warning(f"涨停池失败: {e}")
        try:
            data = self.http.get_json(
                "https://push2ex.eastmoney.com/getTopicDTPool",
                params={"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
                        "Pageindex": 0, "pagesize": 100, "sort": "fund:asc", "date": ds},
                cache_ttl=60,
            )
            out["down_count"] = int((data.get("data") or {}).get("tc") or 0)
        except Exception:
            out["down_count"] = 0
        return out

    def stock_list(self, limit: int = 100, sort_field: str = "f6") -> list[dict]:
        data = self.http.get_json(
            "https://push2.eastmoney.com/api/qt/clist/get",
            params={"pn": 1, "pz": min(limit, 500), "po": 1, "np": 1, "fltt": 2,
                    "fid": sort_field,
                    "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",
                    "fields": "f12,f14,f2,f3,f5,f6,f8,f9,f10,f20,f23,f62,f100"},
            cache_ttl=120,
        )
        rows = []
        for row in (data.get("data") or {}).get("diff") or []:
            rows.append({"symbol": str(row.get("f12")), "name": str(row.get("f14")),
                         "price": _f(row, "f2"), "pct": _f(row, "f3"),
                         "amount": _f(row, "f6"), "turnover": _f(row, "f8"),
                         "pe": _f(row, "f9"), "pb": _f(row, "f23"),
                         "market_cap": _f(row, "f20"), "inflow": _f(row, "f62"),
                         "industry": str(row.get("f100") or "")})
        return rows

    def board_stocks(self, board_code: str, limit: int = 40) -> list[dict]:
        """板块成分股，按成交额排序；用于热门板块的候选池扩展。"""
        data = self.http.get_json(
            "https://push2.eastmoney.com/api/qt/clist/get",
            params={"pn": 1, "pz": min(limit, 100), "po": 1, "np": 1, "fltt": 2,
                    "fid": "f6", "fs": f"b:{board_code}",
                    "fields": "f12,f14,f2,f3,f5,f6,f8,f9,f10,f20,f23,f62,f100"},
            cache_ttl=180,
        )
        rows = []
        for row in (data.get("data") or {}).get("diff") or []:
            rows.append({"symbol": str(row.get("f12")), "name": str(row.get("f14")),
                         "price": _f(row, "f2"), "pct": _f(row, "f3"),
                         "amount": _f(row, "f6"), "turnover": _f(row, "f8"),
                         "pe": _f(row, "f9"), "pb": _f(row, "f23"),
                         "market_cap": _f(row, "f20"), "inflow": _f(row, "f62"),
                         "industry": str(row.get("f100") or "")})
        return rows


    def search(self, keyword: str, count: int = 8) -> list[dict]:
        data = self.http.get_json(
            "https://searchapi.eastmoney.com/api/suggest/get",
            params={"input": keyword, "type": 14,
                    "token": "D43BF722C8E33BDC906FB84D85E326E8", "count": count},
            cache_ttl=600,
        )
        rows = []
        for row in ((data.get("QuotationCodeTable") or {}).get("Data") or []):
            rows.append({"symbol": str(row.get("Code")), "name": str(row.get("Name")),
                         "secid": str(row.get("QuoteID") or ""),
                         "market": str(row.get("MktNum") or ""),
                         "type": str(row.get("SecurityTypeName") or "")})
        return rows

    # ------------------------------------------------------------------ 资讯
    def news(self, limit: int = 30) -> list[NewsItem]:
        data = self.http.get_json(
            "https://np-listapi.eastmoney.com/comm/web/getNewsByColumns",
            params={"client": "web", "biz": "web_news_col", "column": 350, "order": 1,
                    "needInteractData": 0, "page_index": 1, "page_size": limit,
                    "req_trace": str(int(time.time()))},
            cache_ttl=180,
        )
        out = []
        for row in ((data.get("data") or {}).get("list") or []):
            out.append(NewsItem(
                time=str(row.get("showTime") or ""),
                title=str(row.get("title") or ""),
                summary=str(row.get("summary") or ""),
                url=str(row.get("uniqueUrl") or row.get("url") or ""),
                source=str(row.get("mediaName") or "东方财富"),
            ))
        return out

    def announcements(self, symbol: str, limit: int = 8) -> list[Announcement]:
        data = self.http.get_json(
            "https://np-anotice-stock.eastmoney.com/api/security/ann",
            params={"sr": -1, "page_size": limit, "page_index": 1, "ann_type": "A",
                    "client_source": "web", "stock_list": symbol},
            cache_ttl=300,
        )
        out = []
        for row in ((data.get("data") or {}).get("list") or []):
            d = str(row.get("display_time") or row.get("notice_date") or "")[:10]
            code = str(row.get("art_code") or "")
            out.append(Announcement(
                time=d, title=str(row.get("title") or ""),
                url=f"https://data.eastmoney.com/notices/detail/{symbol}/{code}.html" if code else "",
                source="东方财富公告", kind="公告",
            ))
        return out

    # ------------------------------------------------------------------ 健康
    def health(self) -> tuple[bool, float, str]:
        t0 = time.time()
        try:
            q = self.quote("000001")
            if q and q.price > 0:
                return True, (time.time() - t0) * 1000, f"{q.name} {q.price}"
            return False, (time.time() - t0) * 1000, "返回空行情"
        except Exception as e:
            return False, (time.time() - t0) * 1000, str(e)[:120]


class TencentSource:
    id = "datasource.tencent"
    name = "腾讯行情（备用）"
    authority = "public"
    capabilities = ["quote.realtime", "bar.daily"]

    def __init__(self, http: HttpClient):
        self.http = http

    def quote(self, symbol: str) -> Quote | None:
        return self.quotes([symbol]).get(str(symbol).strip().upper())

    def quotes(self, symbols: Iterable[str]) -> dict[str, Quote]:
        """批量腾讯报价；一次最多 30 个代码，避免 URL 过长。"""
        requested = []
        for s in symbols:
            code = str(s).strip().upper()
            if code and code not in requested:
                requested.append(code)
        if not requested:
            return {}
        # 腾讯行情代码：sh600519 / sz000858 / sh000001；指数保留原始 secid。
        req = {market_prefix(s) + s.split(".")[-1]: s for s in requested}
        out: dict[str, Quote] = {}
        for i in range(0, len(req), 30):
            chunk = dict(list(req.items())[i:i + 30])
            text = self.http.get_text(
                "https://qt.gtimg.cn/q=" + ",".join(chunk.keys()),
                encoding="gbk", cache_ttl=0, timeout=10,
            )
            for line in text.splitlines():
                m = re.search(r'v_([a-zA-Z0-9]+)="([^"]*)"', line.strip())
                if not m:
                    continue
                code, raw = m.group(1), m.group(2)
                if code not in chunk:
                    continue
                parts = raw.split("~")
                if len(parts) < 45:
                    continue
                requested_symbol = chunk[code]
                out_symbol = requested_symbol if "." in requested_symbol else str(parts[2])
                out[requested_symbol] = Quote(
                    symbol=out_symbol, name=parts[1], price=safe_float(parts[3]),
                    prev_close=safe_float(parts[4]), open=safe_float(parts[5]),
                    volume=safe_float(parts[6]) * 100, amount=safe_float(parts[37]) * 10000,
                    high=safe_float(parts[33]), low=safe_float(parts[34]),
                    pct=safe_float(parts[32]), turnover=safe_float(parts[38]),
                    pe=safe_float(parts[39]), pb=safe_float(parts[46]) if len(parts) > 46 else 0,
                    market_cap=safe_float(parts[45]) * 1e8 if len(parts) > 45 else 0,
                    ts=time.time(), source="tencent", authority="public",
                    is_index=requested_symbol in EM_INDEX_SECIDS,
                )
        return out

    def bars(self, symbol: str, limit: int = 900) -> list[Bar]:
        prefix = market_prefix(symbol)
        name = f"{prefix}{symbol.split('.')[-1]}"
        data = self.http.get_json(
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
            params={"param": f"{name},day,,,{max(60, min(limit, 1200))},qfq"},
            cache_ttl=120,
        )
        d = (data.get("data") or {}).get(name) or {}
        rows = d.get("qfqday") or d.get("day") or []
        out = []
        prev = None
        for p in rows:
            if len(p) < 6:
                continue
            close = safe_float(p[2])
            if close <= 0:
                continue
            pct = (close / prev - 1) * 100 if prev else 0.0
            out.append(Bar(date=p[0], open=safe_float(p[1]), close=close,
                           high=safe_float(p[3]), low=safe_float(p[4]),
                           volume=safe_float(p[5]) * 100, amount=0.0, pct=pct))
            prev = close
        return out[-max(60, int(limit)):]

    def health(self) -> tuple[bool, float, str]:
        t0 = time.time()
        try:
            q = self.quote("600519")
            return bool(q and q.price), (time.time() - t0) * 1000, "ok" if q else "空"
        except Exception as e:
            return False, (time.time() - t0) * 1000, str(e)[:120]


class SinaSource:
    id = "datasource.sina"
    name = "新浪行情（备用）"
    authority = "public"
    capabilities = ["quote.realtime", "bar.daily"]

    def __init__(self, http: HttpClient):
        self.http = http

    # ------------------------------------------------------------------ 实时
    @staticmethod
    def _sina_symbol(code: str) -> str:
        c = str(code or "").strip().lower()
        if c.startswith(("sh", "sz", "bj")):
            return c
        if "." in c:
            market, raw = c.split(".", 1)
            raw = raw.zfill(6)
            if raw.startswith(("4", "8", "920")):
                return "bj" + raw
            return ("sh" if market == "1" else "sz") + raw
        c = c.zfill(6)
        return market_prefix(c) + c

    def quotes(self, symbols: Iterable[str]) -> dict[str, Quote]:
        req = {self._sina_symbol(s): str(s) for s in symbols}
        if not req:
            return {}
        text = self.http.get_text(
            "https://hq.sinajs.cn/list=" + ",".join(req.keys()),
            headers={"Referer": "https://finance.sina.com.cn/"},
            cache_ttl=0, encoding="gbk", timeout=8,
        )
        out: dict[str, Quote] = {}
        for line in text.splitlines():
            m = re.search(r'hq_str_([a-z0-9]+)="([^"]*)"', line.strip(), re.I)
            if not m:
                continue
            code, payload = m.group(1).lower(), m.group(2)
            requested = req.get(code)
            if not requested:
                continue
            p = payload.split(",")
            if len(p) < 10:
                continue
            price = safe_float(p[3])
            prev = safe_float(p[2])
            if price <= 0:
                continue
            out[requested] = Quote(
                symbol=requested, name=p[0].strip(), price=price, prev_close=prev,
                open=safe_float(p[1]), high=safe_float(p[4]), low=safe_float(p[5]),
                volume=safe_float(p[8]), amount=safe_float(p[9]),
                pct=(price / prev - 1) * 100 if prev else 0.0,
                ts=time.time(), source="sina", authority="public",
                is_index=requested in EM_INDEX_SECIDS,
            )
        return out

    def quote(self, symbol: str) -> Quote | None:
        return self.quotes([symbol]).get(str(symbol))

    # ------------------------------------------------------------------ 行业板块
    def boards(self, limit: int = 90) -> list[Board]:
        """新浪行业板块。字段：代码,名称,家数,均价,均涨跌,涨跌幅,成交量,成交额,龙头..."""
        text = self.http.get_text(
            "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php",
            cache_ttl=90, encoding="gb18030", timeout=10,
        )
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise RuntimeError("新浪行业返回格式异常")
        data = json.loads(text[start:end + 1])
        out: list[Board] = []
        for key, raw in data.items():
            parts = str(raw).split(",")
            if len(parts) < 9:
                continue
            try:
                name = parts[1].strip()
                pct = safe_float(parts[5])
                amount = safe_float(parts[7])
                leader = parts[12].strip() if len(parts) > 12 else ""
            except Exception:
                continue
            if not name:
                continue
            out.append(Board(code=str(parts[0] or key), name=name, pct=pct, amount=amount,
                             inflow=0.0, up=0, down=0, leader=leader))
        out.sort(key=lambda b: b.amount, reverse=True)
        return out[:max(1, int(limit))]

    def board_stocks(self, board_code: str, limit: int = 40) -> list[dict]:
        rows = self._node_rows(board_code, limit)
        out = []
        for r in rows:
            sym = str(r.get("code") or "")
            if not sym.isdigit():
                continue
            out.append({
                "symbol": sym, "name": str(r.get("name") or ""),
                "price": safe_float(r.get("trade")), "pct": safe_float(r.get("changepercent")),
                "amount": safe_float(r.get("amount")), "turnover": safe_float(r.get("turnoverratio")),
                "pe": safe_float(r.get("per")), "pb": safe_float(r.get("pb")),
                "market_cap": safe_float(r.get("mktcap")) * 1e4,
                "inflow": 0.0, "industry": "",
            })
        return out

    def stock_list(self, limit: int = 100) -> list[dict]:
        rows = self._node_rows("hs_a", limit)
        out = []
        for r in rows:
            sym = str(r.get("code") or "")
            if not sym.isdigit():
                continue
            out.append({
                "symbol": sym, "name": str(r.get("name") or ""),
                "price": safe_float(r.get("trade")), "pct": safe_float(r.get("changepercent")),
                "amount": safe_float(r.get("amount")), "turnover": safe_float(r.get("turnoverratio")),
                "pe": safe_float(r.get("per")), "pb": safe_float(r.get("pb")),
                "market_cap": safe_float(r.get("mktcap")) * 1e4,
                "inflow": 0.0, "industry": "",
            })
        return out

    def market_breadth(self, max_pages: int = 80) -> dict:
        """用新浪全市场分页补涨跌家数与成交额。

        东财 push2 的 ulist 空响应时，指数报价拿不到 f104/f105/f106，
        但新浪 Market_Center 仍可用。这里按页拉取 hs_a，逐页累计，
        不改动东财主通道；单页失败会让整次补数失败，避免用残缺样本
        冒充全市场宽度。
        """
        count_text = self.http.get_json(
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "Market_Center.getHQNodeStockCount",
            params={"node": "hs_a"}, cache_ttl=180, timeout=10,
        )
        try:
            total = int(float(count_text))
        except Exception:
            total = 0
        pages = min(max_pages, max(1, (total + 99) // 100)) if total else 0

        def fetch(page: int) -> list[dict]:
            return self._node_page("hs_a", page, 100, "symbol", 1, 180)

        rows: list[dict] = []
        if pages:
            with ThreadPoolExecutor(max_workers=4) as pool:
                for batch in pool.map(fetch, range(1, pages + 1)):
                    rows.extend(batch)
        else:
            for page in range(1, max_pages + 1):
                batch = fetch(page)
                if not batch:
                    break
                rows.extend(batch)

        seen = set()
        up = down = flat = 0
        amount = 0.0
        for r in rows:
            code = str(r.get("code") or "")
            if not code.isdigit() or code in seen:
                continue
            seen.add(code)
            pct = safe_float(r.get("changepercent"))
            amount += safe_float(r.get("amount"))
            if pct > 0:
                up += 1
            elif pct < 0:
                down += 1
            else:
                flat += 1
        if not seen:
            raise RuntimeError("新浪全市场分页返回空")
        return {"up": up, "down": down, "flat": flat, "amount": amount,
                "total": len(seen), "breadth": up / max(1, up + down)}

    def _node_page(self, node: str, page: int, num: int = 100,
                   sort: str = "amount", asc: int = 0, cache_ttl: float = 60) -> list[dict]:
        data = self.http.get_json(
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "Market_Center.getHQNodeData",
            params={"node": node, "num": max(1, min(int(num), 100)), "page": max(1, int(page)),
                    "sort": sort, "asc": asc},
            cache_ttl=cache_ttl, timeout=10,
        )
        return data if isinstance(data, list) else []

    def _node_rows(self, node: str, limit: int) -> list[dict]:
        return self._node_page(node, 1, limit, "amount", 0, 60)

    def bars(self, symbol: str, limit: int = 900) -> list[Bar]:
        name = self._sina_symbol(symbol)
        data = self.http.get_json(
            "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData",
            params={"symbol": name, "scale": 240, "ma": "no", "datalen": max(60, min(limit, 1023))},
            cache_ttl=120,
        )
        if not isinstance(data, list):
            return []
        out, prev = [], None
        for p in data:
            close = safe_float(p.get("close"))
            if close <= 0:
                continue
            pct = (close / prev - 1) * 100 if prev else 0.0
            out.append(Bar(date=str(p.get("day")), open=safe_float(p.get("open")), close=close,
                           high=safe_float(p.get("high")), low=safe_float(p.get("low")),
                           volume=safe_float(p.get("volume")), amount=0.0, pct=pct))
            prev = close
        return out[-max(60, int(limit)):]

    def health(self) -> tuple[bool, float, str]:
        t0 = time.time()
        try:
            bars = self.bars("600519", 30)
            return bool(bars), (time.time() - t0) * 1000, f"{len(bars)} bars"
        except Exception as e:
            return False, (time.time() - t0) * 1000, str(e)[:120]


class OfficialSource:
    id = "datasource.official"
    name = "官方披露与宏观"
    authority = "official"
    capabilities = ["announcement.cninfo", "macro.statistics", "fx.official"]

    def __init__(self, http: HttpClient):
        self.http = http

    # ---------------------------------------------------------------- 巨潮
    def cninfo(self, symbol: str, days: int = 180, limit: int = 10) -> list[Announcement]:
        code = symbol.split(".")[-1].zfill(6)
        org = ("gssh0" if code.startswith(("6", "9")) else "gssz0") + code
        column = "sse" if code.startswith(("6", "9")) else "szse"
        start = (date.today() - timedelta(days=days)).isoformat()
        end = date.today().isoformat()
        form = {"pageNum": 1, "pageSize": limit, "column": column, "tabName": "fulltext",
                "plate": "", "stock": f"{code},{org}", "searchkey": "", "secid": "",
                "category": "", "trade": "", "seDate": f"{start}~{end}", "sortName": "",
                "sortType": "", "isHLtitle": "true"}
        try:
            data = self.http.post_json(
                "http://www.cninfo.com.cn/new/hisAnnouncement/query", data=form,
                headers={"X-Requested-With": "XMLHttpRequest"})
        except Exception as e:
            log.warning(f"巨潮公告失败 {symbol}: {e}")
            return []
        out = []
        for row in data.get("announcements") or []:
            ts = row.get("announcementTime")
            try:
                d = datetime.fromtimestamp(int(ts) / 1000).strftime("%Y-%m-%d")
            except Exception:
                d = ""
            url = ("http://static.cninfo.com.cn/" + str(row.get("adjunctUrl") or "")).rstrip("/")
            out.append(Announcement(time=d, title=str(row.get("announcementTitle") or ""),
                                    url=url, source="巨潮资讯", kind="官方披露"))
        return out

    # ---------------------------------------------------------------- 汇率
    def fx_history(self, currency: str = "USD/CNY", days: int = 45) -> list[dict]:
        start = (date.today() - timedelta(days=days)).isoformat()
        end = date.today().isoformat()
        data = self.http.get_json(
            "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-ccpr/CcprHisNew",
            params={"lang": "CN", "startDate": start, "endDate": end, "currency": currency,
                    "pageNum": 1, "pageSize": 60},
            cache_ttl=3600,
        )
        out = []
        for row in data.get("records") or []:
            vals = row.get("values") or []
            if vals:
                out.append({"date": row.get("date"), "value": safe_float(vals[0])})
        out.sort(key=lambda x: x["date"] or "")
        return out

    # ---------------------------------------------------------------- 宏观
    def macro(self, report_name: str, limit: int = 12) -> list[dict]:
        data = self.http.get_json(
            "https://datacenter-web.eastmoney.com/api/data/v1/get",
            params={"reportName": report_name, "columns": "ALL", "pageNumber": 1,
                    "pageSize": limit, "sortColumns": "REPORT_DATE", "sortTypes": "-1",
                    "source": "WEB", "client": "WEB"},
            cache_ttl=6 * 3600,
        )
        rows = (data.get("result") or {}).get("data") or []
        return rows

    def macro_points(self) -> list[MacroPoint]:
        points: list[MacroPoint] = []
        try:
            cpi = self.macro("RPT_ECONOMY_CPI", 2)
            if cpi:
                latest = cpi[0]
                prev = cpi[1] if len(cpi) > 1 else None
                yoy = safe_float(latest.get("NATIONAL_SAME"))
                points.append(MacroPoint(
                    key="cpi", label="CPI 同比", value=yoy, unit="%",
                    date=str(latest.get("TIME") or ""), source="国家统计局",
                    authority="official",
                    change=(yoy - safe_float(prev.get("NATIONAL_SAME"))) if prev else 0.0,
                    extra={"yoy": yoy, "seq": safe_float(latest.get("NATIONAL_SEQUENTIAL"))},
                ))
        except Exception as e:
            log.warning(f"CPI 失败: {e}")
        try:
            pmi = self.macro("RPT_ECONOMY_PMI", 3)
            if pmi:
                latest = pmi[0]
                v = safe_float(latest.get("MAKE_INDEX"))
                points.append(MacroPoint(
                    key="pmi", label="制造业 PMI", value=v, unit="",
                    date=str(latest.get("TIME") or ""), source="国家统计局",
                    authority="official",
                    change=v - safe_float(pmi[1].get("MAKE_INDEX")) if len(pmi) > 1 else 0.0,
                    extra={"non_make": safe_float(latest.get("NMAKE_INDEX"))},
                ))
        except Exception as e:
            log.warning(f"PMI 失败: {e}")
        try:
            ppi = self.macro("RPT_ECONOMY_PPI", 2)
            if ppi:
                latest = ppi[0]
                points.append(MacroPoint(
                    key="ppi", label="PPI 同比", value=safe_float(latest.get("BASE_SAME")), unit="%",
                    date=str(latest.get("TIME") or ""), source="国家统计局", authority="official",
                    change=safe_float(latest.get("BASE_SAME")) - safe_float(ppi[1].get("BASE_SAME"))
                    if len(ppi) > 1 else 0.0,
                ))
        except Exception as e:
            log.warning(f"PPI 失败: {e}")
        try:
            gdp = self.macro("RPT_ECONOMY_GDP", 3)
            if gdp:
                latest = gdp[0]
                points.append(MacroPoint(
                    key="gdp", label="GDP 同比", value=safe_float(latest.get("SUM_SAME")), unit="%",
                    date=str(latest.get("TIME") or ""), source="国家统计局", authority="official",
                    change=safe_float(latest.get("SUM_SAME")) - safe_float(gdp[1].get("SUM_SAME"))
                    if len(gdp) > 1 else 0.0,
                ))
        except Exception as e:
            log.warning(f"GDP 失败: {e}")
        try:
            m2 = self.macro("RPT_ECONOMY_CURRENCY_SUPPLY", 2)
            if m2:
                latest = m2[0]
                points.append(MacroPoint(
                    key="m2", label="M2 同比", value=safe_float(latest.get("BASIC_CURRENCY_SAME")),
                    unit="%", date=str(latest.get("TIME") or ""), source="中国人民银行",
                    authority="official",
                    change=safe_float(latest.get("BASIC_CURRENCY_SAME")) -
                    safe_float(m2[1].get("BASIC_CURRENCY_SAME")) if len(m2) > 1 else 0.0,
                    extra={"m1_yoy": safe_float(latest.get("CURRENCY_SAME")),
                           "m2_stock": safe_float(latest.get("BASIC_CURRENCY"))},
                ))
        except Exception as e:
            log.warning(f"M2 失败: {e}")
        return points

    def health(self) -> tuple[bool, float, str]:
        t0 = time.time()
        try:
            fx = self.fx_history(days=10)
            if fx:
                return True, (time.time() - t0) * 1000, f"USD/CNY {fx[-1]['value']}"
            return False, (time.time() - t0) * 1000, "无汇率记录"
        except Exception as e:
            return False, (time.time() - t0) * 1000, str(e)[:120]

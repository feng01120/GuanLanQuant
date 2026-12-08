"""HTTP 客户端：线程本地会话、限速、磁盘缓存、失败回退。"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from ..config import CACHE_DIR
from ..util import log

# 东方财富 push2/push2his 的 CNAME 是 push2ipv6.trafficmanager.cn，
# 解析结果会把 AAAA 排在 A 前面。当前网络下 IPv6 端点能完成 TCP/TLS，
# 但 HTTP 请求后返回空响应并断开；urllib3 不会在 TLS 成功后再回退 IPv4，
# 于是表现为 RemoteDisconnected。这里只对 push2 系列做 IPv4 优先解析，
# 不影响其他域名的 IPv6 使用。
_IPV4_ONLY_EM_HOSTS = {
    "push2.eastmoney.com",
    "push2his.eastmoney.com",
    "push2ex.eastmoney.com",
    "push2delay.eastmoney.com",
}
_ORIG_GETADDRINFO = socket.getaddrinfo


def _em_ipv4_first_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    name = host.decode("ascii", "ignore") if isinstance(host, bytes) else str(host)
    name = name.rstrip(".").lower()
    if family in (0, socket.AF_UNSPEC) and (
            name in _IPV4_ONLY_EM_HOSTS or name.endswith(".push2.eastmoney.com")):
        try:
            v4 = _ORIG_GETADDRINFO(host, port, socket.AF_INET, type, proto, flags)
            if v4:
                return v4
        except socket.gaierror:
            pass
    return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)


if not getattr(socket.getaddrinfo, "_guanlan_em_ipv4", False):
    setattr(_em_ipv4_first_getaddrinfo, "_guanlan_em_ipv4", True)
    socket.getaddrinfo = _em_ipv4_first_getaddrinfo

DEFAULT_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/128.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
}

REFERERS = {
    "eastmoney.com": "https://quote.eastmoney.com/",
    "push2ex.eastmoney.com": "https://quote.eastmoney.com/ztb/detail",
    "np-listapi.eastmoney.com": "https://finance.eastmoney.com/",
    "np-anotice-stock.eastmoney.com": "https://data.eastmoney.com/notices/",
    "datacenter-web.eastmoney.com": "https://data.eastmoney.com/",
    "searchapi.eastmoney.com": "https://www.eastmoney.com/",
    "sina.com.cn": "https://finance.sina.com.cn/",
    "sinajs.cn": "https://finance.sina.com.cn/",
    "gtimg.cn": "https://gu.qq.com/",
    "cninfo.com.cn": "http://www.cninfo.com.cn/",
    "chinamoney.com.cn": "https://www.chinamoney.com.cn/",
    "stats.gov.cn": "https://data.stats.gov.cn/",
    "sse.com.cn": "https://www.sse.com.cn/",
    "szse.cn": "https://www.szse.cn/",
}


class HttpClient:
    def __init__(self, cache_dir: Path = CACHE_DIR, timeout: float = 12.0, min_interval: float = 0.12):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.min_interval = min_interval
        self._local = threading.local()
        self._rate_lock = threading.Lock()
        self._last_hit: dict[str, float] = {}
        # 连续失败的域名短暂熔断：东财 push2 在当前网络被出口 IP 拦截时，
        # 不要让每个页面、每只股票都重新等 3 次 12 秒超时。
        self._fail_lock = threading.Lock()
        self._fail_count: dict[str, int] = {}
        self._fail_until: dict[str, float] = {}
        self._fail_reason: dict[str, str] = {}
        self._health_path = self.cache_dir / "host_health.json"
        self._load_health()

    # ------------------------------------------------------------------
    def _load_health(self) -> None:
        """把东财 push2 的熔断状态跨进程保留，避免每次启动都重新等超时。"""
        try:
            raw = json.loads(self._health_path.read_text(encoding="utf-8"))
        except Exception:
            return
        now = time.time()
        for host, item in (raw or {}).items():
            if host not in _IPV4_ONLY_EM_HOSTS or not isinstance(item, dict):
                continue
            until = float(item.get("until", 0) or 0)
            if until > now + 1:
                self._fail_until[host] = until
                self._fail_reason[host] = str(item.get("reason", "上次运行连续失败"))[:160]

    def _save_health(self) -> None:
        now = time.time()
        data = {}
        with self._fail_lock:
            for host, until in self._fail_until.items():
                if until <= now:
                    continue
                data[host] = {"until": until, "reason": self._fail_reason.get(host, "")[:160]}
        try:
            tmp = self._health_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._health_path)
        except Exception:
            pass

    # ------------------------------------------------------------------
    def _host_blocked(self, host: str) -> str | None:
        with self._fail_lock:
            until = self._fail_until.get(host, 0.0)
            if until > time.time():
                return self._fail_reason.get(host) or "连续失败，熔断中"
        return None

    def _mark_success(self, host: str) -> None:
        with self._fail_lock:
            changed = host in self._fail_until or host in self._fail_count
            self._fail_count.pop(host, None)
            self._fail_until.pop(host, None)
            self._fail_reason.pop(host, None)
        if changed:
            self._save_health()

    def _mark_failure(self, host: str, error: Exception | str) -> None:
        with self._fail_lock:
            n = int(self._fail_count.get(host, 0)) + 1
            self._fail_count[host] = n
            # 东财 push2 两个请求就熔断；其他域名给三次机会，避免偶发抖动误伤。
            limit = 2 if host in _IPV4_ONLY_EM_HOSTS else 3
            if n >= limit:
                cooldown = 1800.0 if host in _IPV4_ONLY_EM_HOSTS else 90.0
                self._fail_until[host] = time.time() + cooldown
                self._fail_reason[host] = str(error)[:160]
                log.warning(f"{host} 连续失败 {n} 次，冷却 {int(cooldown)} 秒：{str(error)[:120]}")
        self._save_health()

    # ------------------------------------------------------------------
    def _session(self) -> requests.Session:
        s = getattr(self._local, "session", None)
        if s is None:
            s = requests.Session()
            s.headers.update(DEFAULT_HEADERS)
            adapter = requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=8, max_retries=1)
            s.mount("https://", adapter)
            s.mount("http://", adapter)
            self._local.session = s
        return s

    def _throttle(self, host: str) -> None:
        with self._rate_lock:
            last = self._last_hit.get(host, 0.0)
            wait = self.min_interval - (time.time() - last)
            if wait > 0:
                time.sleep(wait)
            self._last_hit[host] = time.time()

    def _headers(self, url: str, extra: dict | None) -> dict:
        host = urlparse(url).hostname or ""
        h = {"Referer": "https://www.eastmoney.com/"}
        for key, ref in REFERERS.items():
            if key in host:
                h["Referer"] = ref
                break
        if extra:
            h.update({k: v for k, v in extra.items() if v})
        return h

    # ------------------------------------------------------------------
    def request(self, method: str, url: str, *, params=None, data=None, json_body=None,
                headers=None, timeout=None, retries=2) -> requests.Response:
        host = urlparse(url).hostname or "unknown"
        blocked = self._host_blocked(host)
        if blocked:
            raise RuntimeError(f"{host} 已熔断：{blocked}")
        # 东财 push2 的请求在当前网络下通常直接断连；缩短单次超时并只试一次，
        # 失败后由调用方回退腾讯/新浪，不让整个页面被 3×12 秒拖死。
        em_host = host in _IPV4_ONLY_EM_HOSTS
        last_error: Exception | None = None
        attempts = 1 if em_host else max(1, retries + 1)
        effective_timeout = min(float(timeout or self.timeout), 6.0) if em_host else (timeout or self.timeout)
        for attempt in range(attempts):
            self._throttle(host)
            try:
                r = self._session().request(
                    method, url, params=params, data=data, json=json_body,
                    headers=self._headers(url, headers), timeout=effective_timeout,
                )
                if r.status_code == 200:
                    self._mark_success(host)
                    return r
                last_error = RuntimeError(f"HTTP {r.status_code} {url}")
                if r.status_code in (403, 404, 429, 500, 502, 503):
                    time.sleep(0.4 * (attempt + 1))
            except Exception as e:  # noqa: BLE001
                last_error = e
                if attempt + 1 < attempts:
                    time.sleep(0.4 * (attempt + 1))
        if last_error is not None:
            self._mark_failure(host, last_error)
        raise RuntimeError(str(last_error))

    # ------------------------------------------------------------------
    def get_json(self, url: str, params=None, headers=None, cache_ttl: float = 0,
                 timeout=None) -> Any:
        cache_key = self._key(url, params)
        if cache_ttl > 0:
            cached = self._cache_read(cache_key, cache_ttl)
            if cached is not None:
                return cached
        try:
            r = self.request("GET", url, params=params, headers=headers, timeout=timeout)
            data = r.json()
            if cache_ttl > 0:
                self._cache_write(cache_key, data)
            return data
        except Exception as e:
            cached = self._cache_read(cache_key, 0)  # 任意旧缓存
            if cached is not None:
                log.warning(f"接口失败，使用旧缓存 {url}: {e}")
                return cached
            raise

    def get_text(self, url: str, params=None, headers=None, cache_ttl: float = 0,
                 encoding: str | None = None, timeout=None) -> str:
        cache_key = "text_" + self._key(url, params)
        if cache_ttl > 0:
            cached = self._cache_read(cache_key, cache_ttl)
            if isinstance(cached, str):
                return cached
        try:
            r = self.request("GET", url, params=params, headers=headers, timeout=timeout)
            if encoding:
                r.encoding = encoding
            text = r.text
            if cache_ttl > 0:
                self._cache_write(cache_key, text)
            return text
        except Exception as e:
            cached = self._cache_read(cache_key, 0)
            if isinstance(cached, str):
                log.warning(f"文本接口失败，使用旧缓存 {url}: {e}")
                return cached
            raise

    def post_json(self, url: str, data=None, headers=None, timeout=None) -> Any:
        r = self.request("POST", url, data=data, headers=headers, timeout=timeout)
        return r.json()

    # ------------------------------------------------------------------
    def _key(self, url: str, params) -> str:
        raw = url + "?" + json.dumps(params or {}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _cache_read(self, key: str, ttl: float) -> Any | None:
        p = self._cache_path(key)
        if not p.exists():
            return None
        try:
            if ttl > 0 and time.time() - p.stat().st_mtime > ttl:
                return None
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _cache_write(self, key: str, data: Any) -> None:
        try:
            p = self._cache_path(key)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
        except Exception:
            pass

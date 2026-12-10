"""Серверы Speedtest by Ookla (их тысячи, как на speedtest.net).

Как это устроено у Speedtest:
  * список серверов: https://www.speedtest.net/api/js/servers?engine=js — JSON-массив ~100
    ближайших к IP клиента серверов (id, name/город, sponsor/провайдер, country, cc, host "имя:8080",
    url ".../speedtest/upload.php", lat/lon, distance в км). Поиск по городу/провайдеру — ?search=…;
  * выбор: клиент пингует несколько ближайших и берёт сервер с минимальной задержкой;
  * сам сервер (OoklaServer) по HTTP(S) на порту из host отдаёт:
      новый протокол — /hello (пинг), /download?size=N (N байт), POST /upload;
      старый (speedtest-cli) — /speedtest/latency.txt, /speedtest/random4000x4000.jpg, POST /speedtest/upload.php.
    Какой поддерживается, выясняется пробным запросом (probe), сначала HTTPS, потом HTTP.

Скорость меряется тем же движком, что и Cloudflare (speed.CloudflareTest): параллельные потоки,
семплы каждые 100 мс, задержка под нагрузкой (HTTP-запросы к тому же серверу).
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import math
import os
import ssl
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from . import paths, probes
from .speed import CloudflareTest

log = logging.getLogger("netcheck.ookla")

# Меняется только в симуляции/тестах (tests/sim).
OOKLA = {"list_url": "https://www.speedtest.net/api/js/servers?engine=js&https_functional=true&limit=%(limit)d",
         "allow_private": False}
CACHE_TTL = 3600.0
_HEADERS = {"User-Agent": probes.UA, "Accept": "*/*", "Cache-Control": "no-cache"}
DOWN_SIZE = 25_000_000


def _f(v: Any) -> Optional[float]:
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2 +
         math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(min(1.0, math.sqrt(a)))


def normalize(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Одна запись списка → {id, name, sponsor, country, cc, host, port, lat, lon, distance}. Мусор → None."""
    if not isinstance(item, dict):
        return None
    hostport = str(item.get("host") or "")
    if not hostport and item.get("url"):
        u = urllib.parse.urlsplit(str(item["url"]))
        hostport = u.netloc
    if not hostport:
        return None
    host, port = hostport, 8080
    if hostport.startswith("["):  # [IPv6]:port
        h, _, rest = hostport[1:].partition("]")
        host = h
        if rest.startswith(":") and rest[1:].isdigit():
            port = int(rest[1:])
    elif hostport.count(":") == 1:
        h, p = hostport.split(":")
        host = h
        if p.isdigit():
            port = int(p)
    if not host or len(host) > 253 or any(c in host for c in "/ ?#@"):
        return None
    return {
        "id": str(item.get("id") or host)[:32],
        "name": str(item.get("name") or "")[:80],
        "sponsor": str(item.get("sponsor") or "")[:80],
        "country": str(item.get("country") or "")[:60],
        "cc": str(item.get("cc") or "")[:3].upper(),
        "host": host, "port": port,
        "lat": _f(item.get("lat")), "lon": _f(item.get("lon")),
        "distance": _f(item.get("distance")),
    }


def parse_list(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, dict):  # на всякий случай: {"servers": [...]}
        data = data.get("servers") or []
    out, seen = [], set()
    for it in data if isinstance(data, list) else []:
        s = normalize(it)
        if s and (s["host"], s["port"]) not in seen:
            seen.add((s["host"], s["port"]))
            out.append(s)
    return out


def _cache_path(search: str) -> str:
    key = "".join(c for c in search.lower() if c.isalnum())[:40] or "near"
    return os.path.join(paths.cache_dir(), "ookla_%s.json" % key)


def fetch_servers(limit: int = 60, search: str = "", home: Optional[Dict[str, Any]] = None,
                  refresh: bool = False, timeout: float = 8.0) -> Dict[str, Any]:
    """Список серверов (кэш на час). → {"servers": [...], "source": "live|cache|stale", "error"}."""
    search = (search or "").strip()[:60]
    cp = _cache_path(search)
    cached: Optional[Dict[str, Any]] = None
    try:
        with open(cp, encoding="utf-8") as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = None
    if cached and not refresh and time.time() - float(cached.get("t", 0)) < CACHE_TTL:
        servers, source, err = cached.get("servers") or [], "cache", None
    else:
        url = OOKLA["list_url"] % {"limit": max(10, min(100, int(limit)))}
        if search:
            url += "&search=" + urllib.parse.quote(search)
        err = None
        servers = []
        try:
            req = urllib.request.Request(url, headers=_HEADERS)
            ctx = probes.ssl_context() if url.startswith("https") else None
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                servers = parse_list(json.loads(r.read(4_000_000).decode("utf-8", "replace")))
            source = "live"
            if servers:
                try:
                    tmp = cp + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump({"t": time.time(), "servers": servers}, f, ensure_ascii=False)
                    os.replace(tmp, cp)
                except OSError as e:
                    log.debug("кэш Ookla: %s", e)
        except (OSError, ValueError, http.client.HTTPException) as e:
            err = "список серверов Speedtest недоступен: %s" % (getattr(e, "reason", None) or e)
            log.warning("%s", err)
            source = "error"
            if cached:
                servers, source = cached.get("servers") or [], "stale"
    if home and isinstance(home.get("lat"), (int, float)):
        for s in servers:
            if s.get("lat") is not None and s.get("lon") is not None:
                s["home_km"] = round(km(home["lat"], home["lon"], s["lat"], s["lon"]))
    return {"servers": servers, "source": source, "error": err}


def _public(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    return a.is_global and not a.is_multicast


def ping_servers(servers: List[Dict[str, Any]], tries: int = 3, workers: int = 16,
                 cancel: Optional[threading.Event] = None) -> List[Dict[str, Any]]:
    """TCP-пинг (время рукопожатия) к каждому серверу; добавляет ping_ms (минимум из tries) и сортирует."""
    def one(s):
        ips, _, err = probes.resolve(s["host"])
        if err or not ips:
            s["ping_ms"], s["ping_error"] = None, err or "нет адреса"
            return s
        if not OOKLA["allow_private"] and not _public(ips[0]):
            # список приходит из интернета: не даём ему направить нас на роутер/принтер в домашней сети
            s["ping_ms"], s["ping_error"] = None, "адрес не в интернете"
            return s
        best = None
        for _ in range(tries):
            if cancel is not None and cancel.is_set():
                break
            ms, e = probes.tcp_rtt_once(ips[0], s["port"], timeout=1.5)
            if ms is not None and e is None:
                best = ms if best is None else min(best, ms)
        s["ping_ms"] = round(best, 1) if best is not None else None
        if best is None:
            s["ping_error"] = "нет ответа"
        return s
    if not servers:
        return []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(servers)))) as ex:
        res = list(ex.map(one, [dict(s) for s in servers]))
    res.sort(key=lambda s: (s.get("ping_ms") is None, s.get("ping_ms") or 0, s.get("distance") or 0))
    return res


class OoklaTest(CloudflareTest):
    """Тот же движок, что у Cloudflare, но пути и сервер — Ookla."""

    def __init__(self, cancel: threading.Event, server: Dict[str, Any], live=None):
        super().__init__(cancel, live=live, host=server["host"], port=int(server.get("port") or 8080),
                         use_tls=True, headers=_HEADERS)
        self.info = server
        self.legacy = False
        self.server = {"provider": "ookla", "id": server.get("id"), "host": server["host"],
                       "name": server.get("name"), "sponsor": server.get("sponsor"),
                       "country": server.get("country"), "cc": server.get("cc"),
                       "distance": server.get("distance"), "ping_ms": server.get("ping_ms")}
        self.up_chunk = 4_000_000

    def _nc(self) -> str:
        return "%d%04d" % (time.time() * 1000, int.from_bytes(os.urandom(2), "big") % 10000)

    def down_path(self) -> str:
        if self.legacy:
            return "/speedtest/random4000x4000.jpg?x=" + self._nc()
        return "/download?nocache=%s&size=%d" % (self._nc(), DOWN_SIZE)

    def _try(self, path: str) -> Optional[int]:
        c = None
        try:
            c = self._connect(timeout=5)
            c.request("GET", path, headers=self.headers)
            r = c.getresponse()
            r.read(2_000_000)
            return r.status
        except (OSError, http.client.HTTPException, ssl.SSLError) as e:
            log.debug("ookla probe %s%s: %s", self.host, path, e)
            return None
        finally:
            self._release(c)

    def probe(self) -> Optional[str]:
        """Выясняет схему (HTTPS/HTTP) и протокол (новый/старый). None — сервер годится, иначе текст ошибки."""
        for tls in (True, False):
            self.use_tls = tls
            if self._try("/hello?nocache=" + self._nc()) == 200 and self._try("/download?size=1000") == 200:
                self.legacy = False
                self.lat_path, self.up_path, self.up_ctype = "/hello", "/upload", "application/octet-stream"
                break
            if self._try("/speedtest/latency.txt?x=" + self._nc()) == 200:
                self.legacy = True
                self.lat_path, self.up_path = "/speedtest/latency.txt", "/speedtest/upload.php"
                self.up_ctype = "application/x-www-form-urlencoded"
                break
        else:
            return "сервер %s не ответил ни по одному протоколу Speedtest" % self.host
        self.server["scheme"] = "https" if self.use_tls else "http"
        self.server["protocol"] = "legacy" if self.legacy else "http"
        return None


def choose(cancel: threading.Event, setting: str, home: Optional[Dict[str, Any]] = None,
           live=None) -> Dict[str, Any]:
    """setting: "ookla:auto" или "ookla:<id>". → {"test": OoklaTest|None, "candidates": [...], "error"}.
    Если ни один сервер из кэша не ответил — список скачивается заново и попытка повторяется."""
    r = _choose(cancel, setting, home, live, refresh=False)
    if r["test"] is None and r.get("source") in ("cache", "stale") and not cancel.is_set():
        log.info("серверы Speedtest из кэша не ответили — обновляю список")
        r = _choose(cancel, setting, home, live, refresh=True)
    return r


def _choose(cancel: threading.Event, setting: str, home: Optional[Dict[str, Any]], live, refresh: bool) -> Dict[str, Any]:
    lst = fetch_servers(home=home, refresh=refresh)
    servers = lst["servers"]
    if not servers:
        return {"test": None, "candidates": [], "error": lst.get("error") or "список серверов Speedtest пуст",
                "source": lst.get("source")}
    want = setting.split(":", 1)[1] if ":" in setting else "auto"
    if want != "auto":
        picked = [s for s in servers if s["id"] == want]
        if not picked:  # сервера нет в ближайших 60 — ищем по id в полном кэше нельзя, берём авто
            log.info("сервер Ookla %s не найден в списке — выбираю автоматически", want)
        cand = ping_servers(picked, cancel=cancel) if picked else []
    else:
        cand = []
    if not cand or cand[0].get("ping_ms") is None:
        # как у Speedtest: пингуем ~10 ближайших и берём самый быстрый
        near = sorted(servers, key=lambda s: s.get("distance") if s.get("distance") is not None else 1e9)[:10]
        cand = ping_servers(near, cancel=cancel)
    errors = []
    for s in cand[:4]:
        if s.get("ping_ms") is None or cancel.is_set():
            continue
        t = OoklaTest(cancel, s, live=live)
        err = t.probe()
        if err is None:
            return {"test": t, "candidates": cand[:10], "error": None, "source": lst.get("source")}
        errors.append(err)
    return {"test": None, "candidates": cand[:10], "source": lst.get("source"),
            "error": "; ".join(errors[:2]) or "ни один сервер Speedtest не ответил на пинг"}


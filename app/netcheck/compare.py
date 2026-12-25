"""Сравнение серверов скорости одним заходом: Cloudflare, Speedtest (ближайший, Киев, Будапешт)
и тестовые файлы европейских дата-центров (Hetzner, OVH, Leaseweb, Linode — только скачивание).

Каждый сервер — короткий замер тем же движком (speed.CloudflareTest): задержка в покое, скачивание
и, где сервер умеет принимать данные, отдача. Разброс результатов показывает, одинаково ли хорошо
провайдер связан с разными направлениями.
"""
from __future__ import annotations

import http.client
import logging
import ssl
import threading
from typing import Any, Callable, Dict, List, Optional

from . import online, ookla, probes
from .speed import CloudflareTest

log = logging.getLogger("netcheck.compare")

# Публичные тестовые файлы дата-центров (только скачивание). Меняется в симуляции/тестах.
MIRRORS: List[Dict[str, Any]] = [
    {"id": "hetzner-fsn", "name": "Hetzner · Фалькенштайн", "cc": "DE", "host": "fsn1-speed.hetzner.com", "path": "/1GB.bin"},
    {"id": "hetzner-hel", "name": "Hetzner · Хельсинки", "cc": "FI", "host": "hel1-speed.hetzner.com", "path": "/1GB.bin"},
    {"id": "ovh", "name": "OVH · Рубе", "cc": "FR", "host": "proof.ovh.net", "path": "/files/1Gb.dat"},
    {"id": "leaseweb", "name": "Leaseweb · Амстердам", "cc": "NL", "host": "mirror.nl.leaseweb.net", "path": "/speedtest/1000mb.bin"},
    {"id": "linode-fra", "name": "Linode · Франкфурт", "cc": "DE", "host": "speedtest.frankfurt.linode.com", "path": "/100MB-frankfurt.bin"},
]
OOKLA_CITIES = [("Kyiv", "Speedtest · Киев"), ("Budapest", "Speedtest · Будапешт")]
_HEADERS = {"User-Agent": probes.UA, "Accept": "*/*", "Cache-Control": "no-cache"}


class FileTest(CloudflareTest):
    """Скачивание большого статического файла несколькими потоками; задержка — HEAD-запросы."""

    def __init__(self, cancel: threading.Event, mirror: Dict[str, Any], tls: bool = True, port: Optional[int] = None):
        super().__init__(cancel, host=mirror["host"], port=port or (443 if tls else 80), use_tls=tls, headers=_HEADERS)
        self.mirror = mirror
        self.lat_method, self.lat_path = "HEAD", mirror["path"]
        self.server = {"provider": "mirror", "host": mirror["host"], "name": mirror["name"]}

    def down_path(self) -> str:
        return self.mirror["path"]

    def probe(self) -> Optional[str]:
        for tls in ((True, False) if self.use_tls else (False,)):
            self.use_tls = tls
            if tls and self.port == 80:
                self.port = 443
            elif not tls and self.port == 443:
                self.port = 80
            c = None
            try:
                c = self._connect(timeout=6)
                c.request("HEAD", self.mirror["path"], headers=self.headers)
                r = c.getresponse()
                r.read()
                if r.status == 200 and int(r.getheader("Content-Length") or 0) >= 10_000_000:
                    return None
            except (OSError, http.client.HTTPException, ssl.SSLError, ValueError) as e:
                log.debug("%s: %s", self.host, e)
            finally:
                self._release(c)
        return "файл %s%s недоступен" % (self.mirror["host"], self.mirror["path"])


def _measure(t: CloudflareTest, down_s: float, up_s: float, streams: int, upload: bool) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    lat = t.idle_latency(count=5, interval=0.1)
    out["ping"] = (lat.get("http") or {}).get("median")
    d = t.run_direction("download", down_s, streams)
    out["down"] = (d.get("mbps") or {}).get("mean")
    out["down_peak"] = (d.get("mbps") or {}).get("peak")
    out["loaded_ping"] = (d.get("latency") or {}).get("median")
    if upload and not t.cancel.is_set():
        u = t.run_direction("upload", up_s, max(2, streams // 2))
        out["up"] = (u.get("mbps") or {}).get("mean")
    if online.cut_at(d) or (out.get("up") is not None and online.cut_at(u)):
        out["cut"] = True
    errs = (d.get("errors") or [])[:2]
    if errs and not out["down"]:
        out["error"] = "; ".join(errs)
    return out


def run(cancel: threading.Event, down_s: float = 5.0, up_s: float = 4.0, streams: int = 6,
        progress: Optional[Callable[[float, str], None]] = None, skip_hosts: Optional[List[str]] = None,
        multi_s: float = 0.0, live: Optional[Callable[[float], None]] = None,
        silent: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
    """→ {"rows": [{id, name, kind, ping, down, up, loaded_ping, error}], "best", "spread", "multi"}
    silent вызывается, когда передача оборвалась или подряд не ответили два сервера: проверить, не пропал ли интернет."""
    progress = progress or (lambda frac, text: None)
    rows: List[Dict[str, Any]] = []
    plan: List[Dict[str, Any]] = [{"id": "cloudflare", "name": "Cloudflare", "kind": "cloudflare", "cc": None}]
    plan.append({"id": "ookla-near", "name": "Speedtest · ближайший", "kind": "ookla", "search": ""})
    for city, name in OOKLA_CITIES:
        plan.append({"id": "ookla-" + city.lower(), "name": name, "kind": "ookla", "search": city})
    for m in MIRRORS:
        plan.append(dict(m, kind="mirror"))
    used_hosts = set(skip_hosts or [])
    tests: Dict[str, CloudflareTest] = {}
    now: Dict[str, float] = {}

    def feed(tid: str) -> Callable[[str, Dict[str, Any]], None]:
        """Мгновенная скорость для спидометра; когда серверов несколько сразу — их сумма."""
        def cb(kind: str, data: Dict[str, Any]) -> None:
            if live is not None and kind == "speed":
                now[tid] = data["mbps"]
                live(round(sum(now.values()), 2))
        return cb
    n_steps = len(plan) + (1 if multi_s else 0)
    for i, item in enumerate(plan):
        if cancel.is_set():
            break
        progress(i / n_steps, item["name"])
        row = {"id": item["id"], "name": item["name"], "kind": item["kind"], "cc": item.get("cc")}
        try:
            if item["kind"] == "cloudflare":
                t: Optional[CloudflareTest] = CloudflareTest(cancel)
            elif item["kind"] == "ookla":
                t = _ookla(cancel, item.get("search") or "", used_hosts, row)
            else:
                t = FileTest(cancel, item, tls=item.get("tls", True), port=item.get("port"))
                err = t.probe()
                if err:
                    t = None
                    row["error"] = err
            if t is not None:
                now.clear()
                t.live = feed(item["id"])
                row.update(_measure(t, down_s, up_s, streams, upload=item["kind"] != "mirror"))
                if row.get("down"):
                    tests[item["id"]] = t
                if item["kind"] == "cloudflare":
                    row["sub"] = "узел " + (t.server.get("colo") or "?")
        except Exception as e:  # один сервер не должен ломать сравнение
            log.exception("сравнение: %s", item["name"])
            row["error"] = online.reason(e)
        rows.append(row)
        if silent is not None and (row.get("cut") or len(rows) >= 2 and not any(r.get("down") for r in rows[-2:])):
            silent()
    ok = [r for r in rows if r.get("down")]
    best = max(ok, key=lambda r: r["down"]) if ok else None
    spread = None
    if len(ok) >= 2:
        lo, hi = min(r["down"] for r in ok), max(r["down"] for r in ok)
        spread = round((hi - lo) / hi * 100) if hi else None
    out = {"rows": rows, "best": best["id"] if best else None, "spread": spread,
           "duration": {"down": down_s, "up": up_s, "streams": streams}}
    if multi_s and len(ok) >= 2 and not cancel.is_set():
        progress(len(plan) / n_steps, "одновременно к нескольким серверам")
        now.clear()
        try:
            out["multi"] = run_multi(cancel, ok, tests, multi_s, streams)
        except Exception as e:
            log.exception("multi")
            out["multi"] = {"error": online.reason(e)}
        if silent is not None and any(s["cut"] for s in out["multi"].get("servers") or []):
            silent()
    progress(1.0, "готово")
    return out


MULTI_N = 4


def run_multi(cancel: threading.Event, ok_rows: List[Dict[str, Any]], tests: Dict[str, CloudflareTest],
              duration: float, streams: int) -> Dict[str, Any]:
    """Скачивание СРАЗУ с нескольких лучших серверов (как режим Multi у Speedtest).
    Сумма ≈ лучший одиночный → упор в линию/тариф; сумма заметно больше → один сервер линию не загружает."""
    rows = [r for r in sorted(ok_rows, key=lambda r: -r["down"]) if r["id"] in tests][:MULTI_N]
    if len(rows) < 2:
        return {"error": "мало серверов"}
    per = max(2, round(streams * 1.5 / len(rows)))
    res: Dict[str, Dict[str, Any]] = {}

    def one(r):
        try:
            res[r["id"]] = tests[r["id"]].run_direction("download", duration, per)
        except Exception as e:  # noqa: BLE001
            res[r["id"]] = {"errors": [online.reason(e)]}
    th = [threading.Thread(target=one, args=(r,), daemon=True, name="multi-" + r["id"]) for r in rows]
    for t in th:
        t.start()
    for t in th:
        t.join(timeout=duration + 20)
    servers = []
    for r in rows:
        d = res.get(r["id"]) or {}
        servers.append({"id": r["id"], "name": r["name"], "down": (d.get("mbps") or {}).get("mean"), "alone": r["down"], "cut": bool(online.cut_at(d))})
    total = round(sum(s["down"] or 0 for s in servers), 1)
    single = max(r["down"] for r in ok_rows)
    gain = round((total / single - 1) * 100) if single else None
    if gain is None or total <= 0:
        verdict = "none"
    elif gain <= 15:
        verdict = "line"
    else:
        verdict = "servers"
    return {"servers": servers, "total": total, "best_single": single, "gain": gain, "verdict": verdict,
            "duration": duration, "streams_each": per}


def _ookla(cancel: threading.Event, search: str, used: set, row: Dict[str, Any]) -> Optional[CloudflareTest]:
    lst: Dict[str, Any] = {}
    for refresh in (False, True):  # кэш на час: если его серверы молчат — свежий список
        lst = ookla.fetch_servers(search=search, refresh=refresh)
        t = _ookla_pick(cancel, search, used, row, lst["servers"])
        if t is not None or cancel.is_set() or lst.get("source") == "live":
            break
    if t is None:
        row["error"] = lst.get("error") or "сервер Speedtest не ответил"
    return t


def _ookla_pick(cancel: threading.Event, search: str, used: set, row: Dict[str, Any],
                servers: List[Dict[str, Any]]) -> Optional[CloudflareTest]:
    if search:
        servers = [s for s in servers if search.lower() in (s.get("name") or "").lower()] or servers
    servers = sorted(servers, key=lambda s: s.get("distance") if s.get("distance") is not None else 1e9)[:8]
    cand = [s for s in ookla.ping_servers(servers, tries=2, cancel=cancel) if s.get("ping_ms") is not None]
    for s in cand[:3]:
        if s["host"] in used:
            continue
        t = ookla.OoklaTest(cancel, s)
        if t.probe() is None:
            used.add(s["host"])
            row["sub"] = " · ".join(x for x in (s.get("sponsor"), s.get("name")) if x)
            return t
    return None

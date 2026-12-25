"""Тест видео: какое качество стрима потянет линия и как быстро стартует ролик.

Как плеер YouTube/Netflix: ОДНО соединение к CDN (Cloudflare), видео качается сегментами.
1) Старт: новое соединение (TCP+TLS) и первый сегмент 2 с видео — отмечаем момент, когда
   набралось 2 с видео каждого качества → время старта для 480p…4K.
2) Просмотр: сегменты подряд по keep-alive; по накопленным байтам симулируем плеер с
   буфером на каждом битрейте → были ли подвисания (буферизация) и сколько.
Итог: лучшее качество без подвисаний с запасом 25 % к битрейту.
"""
from __future__ import annotations

import http.client
import logging
import ssl
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import online
from .speed import CloudflareTest
from .stats import percentile

log = logging.getLogger("netcheck.video")

# (качество, битрейт Мбит/с) — типичные значения стриминговых сервисов (H.264/VP9, 30–60 к/с)
TIERS: List[Tuple[str, float]] = [("480p", 1.5), ("720p", 3.0), ("1080p", 6.0), ("1440p", 10.0), ("4K", 20.0)]
HEADROOM = 1.25
START_BUF_S = 2.0
MIN_SEG, MAX_SEG = 1_000_000, 40_000_000


def _read_segment(c: http.client.HTTPConnection, path: str, headers: Dict[str, str], t0: float,
                  timeline: List[Tuple[float, int]], base: int, cancel: threading.Event, deadline: float,
                  live: Optional[Callable[[float], None]] = None) -> int:
    c.request("GET", path, headers=headers)
    r = c.getresponse()
    if r.status != 200:
        r.read()
        raise http.client.HTTPException("HTTP %d" % r.status)
    got, last = 0, 0.0
    shown = timeline[-1]
    while True:
        data = r.read(65536)
        if not data:
            break
        got += len(data)
        now = time.perf_counter() - t0
        if now - last >= 0.02:
            timeline.append((now, base + got))
            last = now
            if live is not None and now - shown[0] >= 0.25:
                live(round((base + got - shown[1]) * 8 / 1e6 / (now - shown[0]), 2))
                shown = (now, base + got)
        if cancel.is_set() or now >= deadline:
            raise TimeoutError("конец замера")
    timeline.append((time.perf_counter() - t0, base + got))
    return got


def simulate(timeline: List[Tuple[float, int]], mbps: float, end: float) -> Dict[str, Any]:
    """Плеер на битрейте mbps по графику скачанных байт: старт после 2 с буфера, дальше подвисания."""
    bps = mbps * 1e6 / 8
    need = bps * START_BUF_S
    start = next((t for t, b in timeline if b >= need), None)
    if start is None:
        return {"startup_s": None, "stall_s": None, "stalls": None}
    pos, stall, stalls, stalled = 0.0, 0.0, 0, False
    i, t, dt = 0, start, 0.05
    while t < end:
        while i + 1 < len(timeline) and timeline[i + 1][0] <= t:
            i += 1
        have = timeline[i][1] / bps  # секунд видео скачано
        if have - pos >= dt:
            pos += dt
            stalled = False
        else:
            stall += dt
            if not stalled:
                stalls += 1
                stalled = True
        t += dt
    return {"startup_s": round(start, 2), "stall_s": round(stall, 1), "stalls": stalls}


def run(cancel: threading.Event, duration: float = 10.0,
        progress: Optional[Callable[[float, str], None]] = None,
        live: Optional[Callable[[float], None]] = None) -> Dict[str, Any]:
    progress = progress or (lambda f, t: None)
    cf = CloudflareTest(cancel)
    timeline: List[Tuple[float, int]] = [(0.0, 0)]
    out: Dict[str, Any] = {"duration": duration, "server": None}
    t0 = time.perf_counter()
    c = None
    total, errors = 0, []
    try:
        c = cf._connect(timeout=8)
        out["connect_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        seg = int(max(b for _, b in TIERS) * 1e6 / 8 * START_BUF_S)  # первый сегмент: 2 с видео 4K
        while not cancel.is_set():
            now = time.perf_counter() - t0
            if now >= duration:
                break
            progress(now / duration, "%s скачано" % _mb(total))
            t_seg = now
            try:
                got = _read_segment(c, "/__down?bytes=%d" % seg, cf.headers, t0, timeline, total, cancel, duration, live)
            except TimeoutError:
                total = timeline[-1][1]
                break
            total += got
            took = max(0.05, time.perf_counter() - t0 - t_seg)
            seg = int(min(MAX_SEG, max(MIN_SEG, got / took * 4)))  # следующий сегмент ≈ 4 с при текущей скорости
    except (OSError, http.client.HTTPException, ssl.SSLError) as e:
        errors.append(online.reason(e))
        log.debug("видео: %s", e)
    finally:
        cf._release(c)
    end = timeline[-1][0]
    out["server"] = cf.server.get("colo")
    out["bytes"] = timeline[-1][1]
    if out["bytes"] <= 0 or end <= 0:
        out["error"] = "; ".join(errors) or "CDN не ответил"
        return out
    if errors and end < min(3.0, duration * 0.5):
        # замер оборвался в самом начале — по такому куску нельзя судить о качестве видео
        out["error"] = "замер оборвался через %.1f с: %s" % (end, "; ".join(errors))
        return out
    # скорость одного соединения по секундам (как у плеера)
    per_s: List[float] = []
    j = 0
    for k in range(1, int(end) + 1):
        while j + 1 < len(timeline) and timeline[j + 1][0] <= k:
            j += 1
        prev = per_s and sum(per_s) or 0.0
        per_s.append(round(timeline[j][1] * 8 / 1e6 - prev, 2))
    out["per_second"] = per_s
    out["mbps"] = round(out["bytes"] * 8 / 1e6 / end, 1)
    steady = per_s[1:] if len(per_s) > 2 else per_s
    out["min_mbps"] = round(percentile(steady, 10), 1) if steady else None
    tiers, best = [], None
    for q, rate in TIERS:
        sim = simulate(timeline, rate, end)
        ok = sim["startup_s"] is not None and not sim["stalls"] and out["mbps"] >= rate * HEADROOM \
            and (out["min_mbps"] or 0) >= rate
        tiers.append(dict(sim, q=q, mbps=rate, ok=ok))
        if ok:
            best = q
    out["tiers"] = tiers
    out["best"] = best
    if errors:
        out["errors"] = errors[:3]
    progress(1.0, "готово")
    return out


def _mb(n: int) -> str:
    return "%.0f МБ" % (n / 1e6)

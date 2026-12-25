"""Скорость интернета: собственный замер через Cloudflare и Apple networkQuality.

Cloudflare (speed.cloudflare.com): несколько параллельных HTTPS-потоков качают/отдают
случайные данные; каждые 100 мс фиксируется общий объём → скорость по секундам
(пик, среднее, медиана, p95, стабильность) и живой график. Одновременно меряется
задержка под нагрузкой (HTTP-запросы к Cloudflare + TCP RTT глазами сервера).
"""
from __future__ import annotations

import http.client
import logging
import os
import socket
import ssl
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from . import online, parsers, paths, proc, probes
from .stats import median, rpm_from_ms, summarize, throughput_stats

log = logging.getLogger("netcheck.speed")

# Сервер замера. Меняется только в симуляции/тестах (tests/sim) — в приложении всегда Cloudflare.
CF = {"host": "speed.cloudflare.com", "port": 443, "tls": True}
CF_HOST = CF["host"]
CF_HEADERS = {"Referer": "https://speed.cloudflare.com/", "User-Agent": probes.UA,
              "Accept": "*/*", "Cache-Control": "no-cache"}
DOWN_CHUNK = 50_000_000
UP_CHUNK = 8_000_000
UP_SNDBUF = 512 * 1024
WARMUP_S = 2.0
LiveCB = Callable[[str, Dict[str, Any]], None]


class _Counter:
    def __init__(self):
        self.lock = threading.Lock()
        self.total = 0

    def add(self, n: int) -> None:
        with self.lock:
            self.total += n

    def get(self) -> int:
        with self.lock:
            return self.total


class CloudflareTest:
    def __init__(self, cancel: threading.Event, live: Optional[LiveCB] = None, host: Optional[str] = None,
                 port: Optional[int] = None, use_tls: Optional[bool] = None, headers: Optional[Dict[str, str]] = None):
        self.cancel = cancel
        self.live = live or (lambda kind, data: None)
        self.host = host or CF["host"]
        self.port = port or CF["port"]
        self.use_tls = CF["tls"] if use_tls is None else use_tls
        self.headers = dict(headers or CF_HEADERS)
        self.server: Dict[str, Any] = {}
        # пути протокола (у серверов Ookla свои — см. ookla.OoklaTest)
        self.lat_path = "/__down?bytes=0"
        self.lat_method = "GET"
        self.up_path = "/__up"
        self.up_ctype = "application/octet-stream"
        self.up_chunk = UP_CHUNK
        self._conns: List[http.client.HTTPConnection] = []
        self._conns_lock = threading.Lock()

    # ------------------------------------------------------------------ соединения
    def _connect(self, timeout: float = 10.0) -> http.client.HTTPConnection:
        # timeout соединения не распространяется на поиск адреса: без связи macOS ищет его до полуминуты
        _, _, err = probes.resolve(self.host, timeout=min(timeout, 5.0))
        if err:
            raise OSError(err)
        if self.use_tls:
            c = http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=probes.ssl_context())
        else:
            c = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        c.connect()
        with self._conns_lock:
            self._conns.append(c)
        return c

    def _release(self, c: Optional[http.client.HTTPConnection]) -> None:
        if c is None:
            return
        try:
            c.close()
        except OSError:
            pass
        with self._conns_lock:
            if c in self._conns:
                self._conns.remove(c)

    def _close_all(self) -> None:
        with self._conns_lock:
            conns = list(self._conns)
            self._conns.clear()
        for c in conns:
            try:
                if c.sock:
                    c.sock.close()
            except OSError:
                pass

    def down_path(self) -> str:
        return "/__down?bytes=%d" % DOWN_CHUNK

    def _note_headers(self, resp: http.client.HTTPResponse) -> None:
        if self.server:
            return
        h = {k.lower(): v for k, v in resp.getheaders()}
        ray = h.get("cf-ray", "")
        self.server = {
            "host": self.host,
            "colo": h.get("cf-meta-colo") or (ray.rsplit("-", 1)[-1] if "-" in ray else None),
            "city": h.get("cf-meta-city"), "country": h.get("cf-meta-country"),
            "asn": h.get("cf-meta-asn"), "ip": h.get("cf-meta-ip"),
        }

    # ------------------------------------------------------------------ задержка
    def latency_sample(self, conn_holder: List) -> Optional[Dict[str, Any]]:
        """Один HTTP-запрос __down?bytes=0 по keep-alive. → {"ms", "server_rtt_ms"} или None."""
        try:
            if not conn_holder or conn_holder[0] is None:
                conn_holder[:] = [self._connect(timeout=5)]
            c = conn_holder[0]
            t0 = time.perf_counter()
            c.request(self.lat_method, self.lat_path, headers=self.headers)
            r = c.getresponse()
            ms = (time.perf_counter() - t0) * 1000
            r.read()
            self._note_headers(r)
            st = parsers.parse_server_timing(r.getheader("server-timing", "") + "," + (r.getheader("Server-Timing", "") or ""))
            srv = None
            if isinstance(st.get("rtt"), float):
                srv = st["rtt"] / 1000.0
            # время обработки на стороне Cloudflare не относится к сети — вычитаем, если известно
            proc_ms = (st.get("cfSpeedEdge_dur") or 0) if isinstance(st.get("cfSpeedEdge_dur"), float) else 0
            return {"ms": max(0.1, ms - proc_ms), "raw_ms": ms, "server_rtt_ms": srv}
        except (OSError, http.client.HTTPException, ssl.SSLError) as e:
            log.debug("замер задержки: %s", e)
            if conn_holder and conn_holder[0] is not None:
                self._release(conn_holder[0])
            conn_holder[:] = [None]
            return None

    def idle_latency(self, count: int = 20, interval: float = 0.15) -> Dict[str, Any]:
        holder: List = [None]
        self.latency_sample(holder)  # прогрев: TLS-рукопожатие не считаем
        samples: List[Optional[float]] = []
        server: List[Optional[float]] = []
        for i in range(count):
            if self.cancel.is_set():
                break
            r = self.latency_sample(holder)
            samples.append(r["ms"] if r else None)
            server.append(r["server_rtt_ms"] if r else None)
            if r:
                self.live("latency", {"phase": "idle", "ms": round(r["ms"], 1)})
            if len(samples) >= 3 and not any(x is not None for x in samples):
                break       # сервер молчит: ждать все двадцать ответов незачем
            self.cancel.wait(interval)
        self._release(holder[0] if holder else None)
        return {"http": summarize(samples), "server_rtt": summarize(server), "samples": samples}

    # ------------------------------------------------------------------ потоки данных
    def _down_worker(self, counter: _Counter, stop: threading.Event, errors: List[str], ttfb: List[float]) -> None:
        c = None
        while not stop.is_set():
            try:
                if c is None:
                    c = self._connect()
                t0 = time.perf_counter()
                c.request("GET", self.down_path(), headers=self.headers)
                r = c.getresponse()
                ttfb.append((time.perf_counter() - t0) * 1000)
                self._note_headers(r)
                if r.status != 200:
                    errors.append("HTTP %d при скачивании" % r.status)
                    r.read()
                    stop.wait(1.0)
                    if r.status in (403, 429):
                        return
                    continue
                while not stop.is_set():
                    data = r.read(65536)
                    if not data:
                        break
                    counter.add(len(data))
                if stop.is_set():
                    break
            except (OSError, http.client.HTTPException, ssl.SSLError) as e:
                if not stop.is_set():
                    log.debug("%s: %s", self.host, e)
                    errors.append(online.reason(e))
                    stop.wait(0.3)
                self._release(c)
                c = None
        self._release(c)

    @staticmethod
    def _limit_sndbuf(c: http.client.HTTPConnection) -> None:
        """Счётчик отдачи видит байты, ушедшие в буфер сокета, а не в сеть. С огромным буфером (автонастройка ОС)
        первые мегабайты «уходят» мгновенно, а потом счётчик стоит — скорость врёт. 512 КБ на поток: этого
        хватает на ~1 Гбит/с при 8 потоках и 30 мс, а ошибка счётчика ограничена и съедается разгоном."""
        try:
            if c.sock is not None:
                c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, UP_SNDBUF)
        except OSError:
            pass

    def _up_worker(self, counter: _Counter, stop: threading.Event, errors: List[str], payload: bytes) -> None:
        c = None
        while not stop.is_set():
            try:
                if c is None:
                    c = self._connect()
                    self._limit_sndbuf(c)
                c.putrequest("POST", self.up_path, skip_accept_encoding=True)
                for k, v in self.headers.items():
                    if k.lower() != "accept":
                        c.putheader(k, v)
                chunk = self.up_chunk
                c.putheader("Content-Type", self.up_ctype)
                c.putheader("Content-Length", str(chunk))
                c.endheaders()
                sent = 0
                block = 65536
                while sent < chunk and not stop.is_set():
                    n = min(block, chunk - sent)
                    off = sent % (len(payload) - block)
                    c.sock.sendall(payload[off:off + n])
                    sent += n
                    counter.add(n)
                if stop.is_set():
                    break
                r = c.getresponse()
                r.read()
                self._note_headers(r)
                if r.status != 200:
                    errors.append("HTTP %d при отдаче" % r.status)
                    stop.wait(1.0)
                    if r.status in (403, 413, 429):
                        return
            except (OSError, http.client.HTTPException, ssl.SSLError) as e:
                if not stop.is_set():
                    log.debug("%s: %s", self.host, e)
                    errors.append(online.reason(e))
                    stop.wait(0.3)
                self._release(c)
                c = None
        self._release(c)

    def run_direction(self, direction: str, duration: float, streams: int,
                      extra_monitors: Optional[Callable[[threading.Event], None]] = None) -> Dict[str, Any]:
        """Один этап (download/upload): потоки данных + семплер + задержка под нагрузкой."""
        counter = _Counter()
        stop = threading.Event()
        errors: List[str] = []
        ttfb: List[float] = []
        workers = []
        payload = os.urandom(1 << 20) if direction == "upload" else b""
        for i in range(streams):
            if direction == "download":
                t = threading.Thread(target=self._down_worker, args=(counter, stop, errors, ttfb),
                                     name="cf-down-%d" % i, daemon=True)
            else:
                t = threading.Thread(target=self._up_worker, args=(counter, stop, errors, payload),
                                     name="cf-up-%d" % i, daemon=True)
            workers.append(t)

        lat_samples: List[Optional[float]] = []
        srv_samples: List[Optional[float]] = []
        lat_times: List[float] = []

        def latency_loop():
            holder: List = [None]
            self.latency_sample(holder)
            while not stop.is_set():
                r = self.latency_sample(holder)
                lat_samples.append(r["ms"] if r else None)
                srv_samples.append(r["server_rtt_ms"] if r else None)
                lat_times.append(time.monotonic() - t_start)
                if r:
                    self.live("latency", {"phase": direction, "ms": round(r["ms"], 1)})
                stop.wait(0.25)
            self._release(holder[0] if holder else None)

        samples: List[tuple] = []  # (t, всего байт)
        t_start = time.monotonic()
        for t in workers:
            t.start()
        lat_thread = threading.Thread(target=latency_loop, name="cf-lat", daemon=True)
        lat_thread.start()
        mon_thread = None
        if extra_monitors:
            mon_thread = threading.Thread(target=extra_monitors, args=(stop,), name="load-monitors", daemon=True)
            mon_thread.start()
        last_push = 0.0
        try:
            while True:
                now = time.monotonic() - t_start
                total = counter.get()
                samples.append((now, total))
                if now - last_push >= 0.25 and len(samples) > 3 and now >= 0.75:
                    # мгновенная скорость по окну ~0.5 с
                    j = len(samples) - 1
                    while j > 0 and now - samples[j][0] < 0.5:
                        j -= 1
                    dt = now - samples[j][0]
                    mbps = (total - samples[j][1]) * 8 / dt / 1e6 if dt > 0 else 0.0
                    self.live("speed", {"dir": direction, "t": round(now, 2), "mbps": round(mbps, 2),
                                        "progress": min(1.0, now / duration)})
                    last_push = now
                if now >= duration or self.cancel.is_set():
                    break
                if errors and all(not w.is_alive() for w in workers):
                    break  # все потоки умерли (403/429) — нет смысла ждать
                time.sleep(0.1)
        finally:
            stop.set()
            self._close_all()
            for t in workers:
                t.join(timeout=3)
            lat_thread.join(timeout=3)
            if mon_thread:
                mon_thread.join(timeout=8)
        end = samples[-1][0] if samples else 0.0
        return self._summarize(direction, samples, end, streams, errors, ttfb, lat_samples, srv_samples, lat_times)

    def _summarize(self, direction, samples, end, streams, errors, ttfb, lat, srv, lat_times) -> Dict[str, Any]:
        # скорость по секундам (после разгона)
        per_second: List[float] = []
        t = WARMUP_S if end > WARMUP_S + 2 else 0.0
        def total_at(x):
            # линейная интерполяция объёма в момент x
            prev = samples[0]
            for s in samples:
                if s[0] >= x:
                    if s[0] == prev[0]:
                        return s[1]
                    return prev[1] + (s[1] - prev[1]) * (x - prev[0]) / (s[0] - prev[0])
                prev = s
            return samples[-1][1]
        while samples and t + 1.0 <= end + 1e-6:
            per_second.append((total_at(t + 1.0) - total_at(t)) * 8 / 1e6)
            t += 1.0
        series = []
        for i in range(1, len(samples)):
            # график: точки каждые ~0.25 с, окно 0.5 с; первые 0.75 с не рисуем — там ОС заполняет буфер сокета
            # и «скорость» отдачи выглядит в разы выше реальной
            if i % 2 or samples[i][0] < 0.75:
                continue
            j = i
            while j > 0 and samples[i][0] - samples[j][0] < 0.5:
                j -= 1
            dt = samples[i][0] - samples[j][0]
            if dt > 0:
                series.append([round(samples[i][0], 2), round((samples[i][1] - samples[j][1]) * 8 / dt / 1e6, 2)])
        total = samples[-1][1] if samples else 0
        if not total:       # не передано ни байта: скорость неизвестна, а не равна нулю
            per_second, series = [], []
        warm_t = WARMUP_S if end > WARMUP_S + 2 else 0.0
        warm_bytes = total_at(warm_t) if samples else 0
        mean_mbps = ((total - warm_bytes) * 8 / (end - warm_t) / 1e6) if total and end > warm_t else None
        tp = throughput_stats(per_second)
        tp["mean"] = round(mean_mbps, 2) if mean_mbps is not None else tp["mean"]
        if tp["peak"] is None and series:  # слишком короткий замер — пик по графику после разгона
            late = [v for t_, v in series if t_ >= min(WARMUP_S, end / 2)]
            tp["peak"] = round(max(late), 2) if late else None
        uniq_errors: List[str] = []
        for e in errors:
            if e not in uniq_errors:
                uniq_errors.append(e)
        return {
            "direction": direction, "streams": streams, "duration": round(end, 2), "bytes": total,
            "mbps": tp, "per_second": [round(x, 2) for x in per_second], "series": series,
            "ttfb_ms": round(median(ttfb), 1) if ttfb else None,
            "latency": summarize(lat), "latency_samples": [None if x is None else round(x, 1) for x in lat],
            "latency_times": [round(x, 2) for x in lat_times],
            "server_rtt": summarize(srv), "errors": uniq_errors[:8],
            "ok": total > 0 and (mean_mbps or 0) > 0,
        }


# ----------------------------------------------------------------------------- Apple networkQuality

def network_quality_available() -> bool:
    return paths.is_macos() and proc.which("networkQuality") is not None


def run_network_quality(cancel: threading.Event, sequential: bool = False) -> Dict[str, Any]:
    """Запуск /usr/bin/networkQuality (macOS 12+). Формат вывода зависит от версии — см. parsers."""
    exe = proc.which("networkQuality")
    if not paths.is_macos() or not exe:
        return {"available": False, "reason": "networkQuality есть только в macOS 12 и новее"}
    cmd = [exe, "-c"]
    if sequential:
        cmd.append("-s")
    t0 = time.time()
    r = proc.run(cmd, timeout=120 if sequential else 75, cancel=cancel)
    if r.cancelled:
        return {"available": True, "cancelled": True}
    parsed = parsers.parse_networkquality(r.stdout)
    if parsed.get("dl_mbps") is None and parsed.get("ul_mbps") is None:
        # старые версии или ошибка флага -c → пробуем текстовый режим
        if not r.cancelled and ("illegal option" in r.stderr or "usage" in (r.stderr + r.stdout).lower()):
            r = proc.run([exe] + (["-s"] if sequential else []), timeout=120, cancel=cancel)
            parsed = parsers.parse_networkquality(r.stdout + "\n" + r.stderr)
    parsed["available"] = True
    parsed["duration"] = round(time.time() - t0, 1)
    parsed["sequential"] = sequential
    if parsed.get("dl_mbps") is None and parsed.get("ul_mbps") is None:
        parsed["error"] = parsed.get("error") or r.describe_failure()
        log.warning("networkQuality не дал результата: %s", parsed["error"])
    if parsed.get("loaded_latency_ms") is None and parsed.get("rpm"):
        parsed["loaded_latency_ms"] = round(60000.0 / parsed["rpm"], 1)
    parsed["rpm_from_latency"] = rpm_from_ms(parsed.get("loaded_latency_ms"))
    return parsed

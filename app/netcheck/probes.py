"""Методы замера задержки.

  icmp — системный ping (как в Терминале); показывает, отвечает ли узел на ICMP;
  tcp  — время TCP-рукопожатия (SYN → SYN/ACK) до порта сервиса, ≈ 1 RTT;
  http — время HTTP-запроса по уже открытому соединению (для узлов за anycast-фронтом);
  mc   — Minecraft status-ping: обмен ping/pong проходит до самого сервера за прокси.

Каждый замер возвращает одинаковую структуру (см. ProbeResult) и умеет прерываться.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import random
import socket
import ssl
import struct
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import parsers, paths, proc
from .stats import summarize

log = logging.getLogger("netcheck.probes")

UA = "NetCheck/2.0 (macOS network diagnostics)"


class Cancelled(Exception):
    pass


def _cancelled(cancel: "Optional[threading.Event]") -> bool:
    return cancel is not None and cancel.is_set()


def _sleep(t: float, cancel: "Optional[threading.Event]") -> None:
    if cancel is None:
        time.sleep(t)
    elif cancel.wait(t):
        raise Cancelled()


def new_result(method: str, host: str, port: Optional[int] = None) -> Dict[str, Any]:
    return {"method": method, "host": host, "port": port, "ip": None, "samples": [], "times": [],
            "status": "pending", "error": None, "note": None, "stats": None, "started": time.time()}


def finish(res: Dict[str, Any]) -> Dict[str, Any]:
    st = summarize(res["samples"])
    res["stats"] = st
    if res.get("status") in ("error", "cancelled"):
        return res
    if st["recv"] == 0:
        res["status"] = "no-reply" if not res.get("error") else "error"
    elif st["loss"] and st["loss"] > 0:
        res["status"] = "partial"
    else:
        res["status"] = "ok"
    return res


# ----------------------------------------------------------------------------- DNS

def resolve(host: str, timeout: float = 4.0) -> Tuple[List[str], Optional[float], Optional[str]]:
    """Системный резолвер. → (IPv4-адреса, время мс, ошибка)."""
    try:
        socket.inet_aton(host)
        if host.count(".") == 3:
            return [host], 0.0, None
    except OSError:
        pass
    result: Dict[str, Any] = {}

    def work():
        t0 = time.perf_counter()
        try:
            infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
            ips = []
            for info in infos:
                ip = info[4][0]
                if ip not in ips:
                    ips.append(ip)
            result["ips"] = ips
        except socket.gaierror as e:
            result["error"] = "DNS: %s" % (e.strerror or e)
        except OSError as e:
            result["error"] = "DNS: %s" % e
        result["ms"] = (time.perf_counter() - t0) * 1000

    th = threading.Thread(target=work, daemon=True, name="resolve")
    th.start()
    th.join(timeout)
    if th.is_alive():
        return [], None, "DNS: нет ответа за %.0f с" % timeout
    if "error" in result:
        return [], result.get("ms"), result["error"]
    return result.get("ips", []), result.get("ms"), None


# ----------------------------------------------------------------------------- ICMP

def ping_command(target: str, count: int, interval: float, timeout_s: float) -> List[str]:
    exe = proc.which("ping") or "ping"
    interval = max(0.2, interval)  # меньше 0.2 с без root нельзя ни на macOS, ни на Linux
    if paths.is_macos():
        return [exe, "-n", "-c", str(count), "-i", "%.2f" % interval, "-W", str(int(timeout_s * 1000)),
                "-t", str(int(count * interval + timeout_s + 2)), target]
    return [exe, "-n", "-c", str(count), "-i", "%.2f" % interval, "-W", str(max(1, int(round(timeout_s)))),
            "-O", target]


def icmp_ping(target: str, count: int = 20, interval: float = 0.2, timeout_s: float = 2.0,
              cancel: "Optional[threading.Event]" = None,
              on_sample: "Optional[Callable[[int, Optional[float]], None]]" = None,
              host_label: Optional[str] = None) -> Dict[str, Any]:
    """ICMP через системный ping. on_sample(seq, rtt|None) вызывается по мере ответов.

    «Request timeout for icmp_seq N» в macOS (и «no answer yet» в Linux с -O) — не потеря: ping печатает
    его, когда ответ не успел прийти до отправки следующего пакета (RTT > интервала, обычное дело под
    нагрузкой). Ответ часто приходит следом. Поэтому живая «потеря» сообщается, только если ответа нет
    дольше timeout_s; итоговая статистика и так считает поздние ответы полученными (parse_ping_output).
    """
    res = new_result("icmp", host_label or target)
    if not proc.which("ping"):
        res.update(status="error", error="команда ping недоступна")
        return finish(res)
    cmd = ping_command(target, count, interval, timeout_s)
    seen: set = set()
    pending: Dict[int, float] = {}   # seq → когда ping сообщил «нет ответа»

    def flush(final: bool = False) -> None:
        if not pending:
            return
        now = time.monotonic()
        for seq in sorted(pending):
            if final or now - pending[seq] >= timeout_s:
                del pending[seq]
                if seq not in seen:
                    seen.add(seq)
                    if on_sample:
                        on_sample(seq, None)

    def on_line(line: str) -> None:
        ev = parsers.parse_ping_line(line)
        if not ev:
            return
        if ev[0] == "header" and not res["ip"]:
            res["ip"] = ev[1]
        elif ev[0] == "reply" and ev[1] not in seen:
            seen.add(ev[1])
            pending.pop(ev[1], None)
            res["ip"] = res["ip"] or ev[3]
            if on_sample:
                on_sample(ev[1], ev[2])
        elif ev[0] == "timeout" and ev[1] not in seen:
            pending.setdefault(ev[1], time.monotonic())
        elif ev[0] == "unreachable" and ev[1] not in seen:
            seen.add(ev[1])          # «Destination unreachable» — ответа точно не будет
            pending.pop(ev[1], None)
            if on_sample:
                on_sample(ev[1], None)
        flush()

    r = proc.stream(cmd, on_line, timeout=count * interval + timeout_s + 8, cancel=cancel, use_pty=True)
    if not r.cancelled and ("too short" in r.stderr or "minimal interval" in r.stderr):
        # некоторые версии ping не дают обычному пользователю интервал < 1 с — повторяем медленнее
        log.warning("ping отклонил интервал %.2f с, повтор с интервалом 1 с", interval)
        count = min(count, 10)
        interval = 1.0
        cmd = ping_command(target, count, interval, timeout_s)
        r = proc.stream(cmd, on_line, timeout=count * interval + timeout_s + 8, cancel=cancel, use_pty=True)
        res["note"] = "ping разрешил только интервал 1 с"
    if not r.cancelled:
        flush(final=True)   # ping завершился сам — кто так и не ответил, тот потерян
    parsed = parsers.parse_ping_output(r.stdout + "\n" + r.stderr, count=count)
    res["ip"] = res["ip"] or parsed["ip"]
    res["samples"] = parsed["samples"][:count] if parsed["samples"] else [None] * count
    if len(res["samples"]) < count and not r.cancelled:
        res["samples"] += [None] * (count - len(res["samples"]))
    res["ttl"] = parsed.get("ttl")
    if r.cancelled:
        res["status"] = "cancelled"
    elif parsed["error"]:
        res["error"] = parsed["error"]
    elif r.error:
        res.update(status="error", error=r.error)
    elif not parsed["recv"] and r.returncode not in (0, 1, 2):
        res["error"] = r.describe_failure()
    if r.timed_out:
        res["note"] = "ping завершён по таймауту"
    return finish(res)


# ----------------------------------------------------------------------------- TCP

def tcp_rtt_once(ip: str, port: int, timeout: float = 2.0) -> Tuple[Optional[float], Optional[str]]:
    """Время TCP-рукопожатия в мс. RST (порт закрыт) — это тоже полноценный ответ сервера."""
    fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
    s = socket.socket(fam, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    t0 = time.perf_counter()
    try:
        s.connect((ip, port))
        return (time.perf_counter() - t0) * 1000, None
    except ConnectionRefusedError:
        return (time.perf_counter() - t0) * 1000, "rst"
    except socket.timeout:
        return None, "timeout"
    except OSError as e:
        return None, (e.strerror or str(e))
    finally:
        try:
            s.close()
        except OSError:
            pass


def tcp_ping(host: str, port: int, count: int = 10, interval: float = 0.25, timeout_s: float = 2.0,
             cancel: "Optional[threading.Event]" = None,
             on_sample: "Optional[Callable[[int, Optional[float]], None]]" = None,
             ip: Optional[str] = None) -> Dict[str, Any]:
    res = new_result("tcp", host, port)
    if not ip:
        ips, _, err = resolve(host)
        if err or not ips:
            res.update(status="error", error=err or "DNS: адрес не найден")
            return finish(res)
        ip = ips[0]
    res["ip"] = ip
    rst = 0
    errors: Dict[str, int] = {}
    try:
        for i in range(count):
            if _cancelled(cancel):
                raise Cancelled()
            t0 = time.monotonic()
            ms, err = tcp_rtt_once(ip, port, timeout_s)
            if err == "rst":
                rst += 1
            elif err:
                errors[err] = errors.get(err, 0) + 1
            res["samples"].append(round(ms, 2) if ms is not None else None)
            if on_sample:
                on_sample(i, ms)
            wait = interval - (time.monotonic() - t0)
            if wait > 0 and i < count - 1:
                _sleep(wait, cancel)
    except Cancelled:
        res["status"] = "cancelled"
    if rst:
        res["note"] = "порт закрыт, сервер ответил RST — время ответа всё равно точное"
    if errors and not any(s is not None for s in res["samples"]):
        res["error"] = "; ".join("%s ×%d" % kv for kv in errors.items())
    return finish(res)


FALLBACK_PORTS = (443, 80)


def tcp_with_fallback(spec: Dict[str, Any], count: int, interval: float, cancel=None, on_sample=None) -> Dict[str, Any]:
    """TCP-пинг; если основной порт молчит (только таймауты), пробуем запасные порты того же сервера.
    RST от закрытого порта — это ответ, запасной порт тогда не нужен."""
    port = spec["port"]
    r = tcp_ping(spec["host"], port, count=count, interval=interval, cancel=cancel, on_sample=on_sample)
    if r.get("status") == "cancelled" or not r.get("ip") or any(x is not None for x in r["samples"]):
        return r
    for alt in [p for p in list(spec.get("alt_ports") or []) + list(FALLBACK_PORTS) if p != port]:
        if _cancelled(cancel):
            break
        ms, err = tcp_rtt_once(r["ip"], alt, 1.5)
        if ms is None:
            continue
        r2 = tcp_ping(spec["host"], alt, count=count, interval=interval, cancel=cancel, ip=r["ip"], on_sample=on_sample)
        if any(x is not None for x in r2["samples"]):
            r2["port_fallback"] = {"from": port, "to": alt}
            r2["note"] = "порт %d не ответил — замер по запасному порту %d того же сервера%s" % (
                port, alt, ("; " + r2["note"]) if r2.get("note") else "")
            log.info("%s: порт %d молчит, использован запасной %d", spec["host"], port, alt)
            return r2
    return r


# ----------------------------------------------------------------------------- HTTP

def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    # Python из Command Line Tools иногда не видит системные корни — подложим /etc/ssl/cert.pem
    if sys.platform == "darwin" and os.path.exists("/etc/ssl/cert.pem"):
        try:
            ctx.load_verify_locations("/etc/ssl/cert.pem")
        except (ssl.SSLError, OSError):
            pass
    return ctx


_SSL = None


def ssl_context() -> ssl.SSLContext:
    global _SSL
    if _SSL is None:
        _SSL = _ssl_context()
    return _SSL


def http_ping(url: str, count: int = 10, interval: float = 0.3, timeout_s: float = 4.0,
              cancel: "Optional[threading.Event]" = None,
              on_sample: "Optional[Callable[[int, Optional[float]], None]]" = None,
              headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """RTT HTTP-запроса по открытому keep-alive соединению (первый запрос — прогрев, не считается)."""
    from urllib.parse import urlsplit
    u = urlsplit(url)
    host = u.hostname or ""
    port = u.port or (443 if u.scheme == "https" else 80)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    res = new_result("http", host, port)
    hdrs = {"User-Agent": UA, "Accept": "*/*", "Cache-Control": "no-cache"}
    hdrs.update(headers or {})

    def connect():
        if u.scheme == "https":
            c = http.client.HTTPSConnection(host, port, timeout=timeout_s, context=ssl_context())
        else:
            c = http.client.HTTPConnection(host, port, timeout=timeout_s)
        c.connect()
        try:
            res["ip"] = c.sock.getpeername()[0]
        except (OSError, AttributeError):
            pass
        return c

    conn = None
    errors: Dict[str, int] = {}
    try:
        try:
            conn = connect()
            conn.request("GET", path, headers=hdrs)
            r = conn.getresponse()
            r.read()
            if r.status >= 500:
                res["note"] = "HTTP %d" % r.status
        except (OSError, http.client.HTTPException, ssl.SSLError) as e:
            res.update(status="error", error="соединение: %s" % e)
            return finish(res)
        for i in range(count):
            if _cancelled(cancel):
                raise Cancelled()
            t0 = time.monotonic()
            ms = None
            try:
                if conn is None:
                    conn = connect()
                t1 = time.perf_counter()
                conn.request("GET", path, headers=hdrs)
                r = conn.getresponse()
                ms = (time.perf_counter() - t1) * 1000
                r.read()
                if r.getheader("connection", "").lower() == "close":
                    conn.close()
                    conn = None
            except (OSError, http.client.HTTPException, ssl.SSLError) as e:
                key = type(e).__name__
                errors[key] = errors.get(key, 0) + 1
                try:
                    if conn:
                        conn.close()
                except OSError:
                    pass
                conn = None
            res["samples"].append(round(ms, 2) if ms is not None else None)
            if on_sample:
                on_sample(i, ms)
            wait = interval - (time.monotonic() - t0)
            if wait > 0 and i < count - 1:
                _sleep(wait, cancel)
    except Cancelled:
        res["status"] = "cancelled"
    finally:
        if conn:
            try:
                conn.close()
            except OSError:
                pass
    if errors and not any(s is not None for s in res["samples"]):
        res["error"] = "; ".join("%s ×%d" % kv for kv in errors.items())
    return finish(res)


# ----------------------------------------------------------------------------- Minecraft status-ping

def _varint(n: int) -> bytes:
    out = b""
    n &= 0xFFFFFFFF
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def _read_varint(sock: socket.socket) -> int:
    n = 0
    for i in range(5):
        ch = sock.recv(1)
        if not ch:
            raise ConnectionError("соединение закрыто")
        b = ch[0]
        n |= (b & 0x7F) << (7 * i)
        if not b & 0x80:
            return n
    raise ValueError("слишком длинный VarInt")


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("соединение закрыто")
        buf += chunk
    return buf


def mc_packet(packet_id: int, payload: bytes) -> bytes:
    body = _varint(packet_id) + payload
    return _varint(len(body)) + body


def mc_handshake(host: str, port: int, protocol: int = 765) -> bytes:
    hb = host.encode("utf-8")
    payload = _varint(protocol) + _varint(len(hb)) + hb + struct.pack(">H", port) + _varint(1)
    return mc_packet(0x00, payload)


def mc_ping_once(host: str, port: int, ip: str, timeout: float = 4.0) -> Dict[str, Any]:
    """Один цикл: TCP → handshake → status → ping/pong. Возвращает задержки в мс."""
    out: Dict[str, Any] = {"connect_ms": None, "status_ms": None, "pong_ms": None, "players": None, "version": None}
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        t0 = time.perf_counter()
        s.connect((ip, port))
        out["connect_ms"] = (time.perf_counter() - t0) * 1000
        s.sendall(mc_handshake(host, port))
        t1 = time.perf_counter()
        s.sendall(mc_packet(0x00, b""))
        _read_varint(s)  # длина пакета
        pid = _read_varint(s)
        if pid != 0x00:
            raise ValueError("неожиданный пакет %d" % pid)
        slen = _read_varint(s)
        status = _recv_exact(s, slen)
        out["status_ms"] = (time.perf_counter() - t1) * 1000
        try:
            info = json.loads(status.decode("utf-8", "replace"))
            out["players"] = (info.get("players") or {}).get("online")
            out["version"] = (info.get("version") or {}).get("name")
        except ValueError:
            pass
        token = random.getrandbits(63)
        t2 = time.perf_counter()
        s.sendall(mc_packet(0x01, struct.pack(">q", token)))
        _read_varint(s)
        pid = _read_varint(s)
        data = _recv_exact(s, 8)
        if pid == 0x01 and struct.unpack(">q", data)[0] == token:
            out["pong_ms"] = (time.perf_counter() - t2) * 1000
    finally:
        try:
            s.close()
        except OSError:
            pass
    return out


def mc_ping(host: str, port: int = 25565, count: int = 6, interval: float = 0.4, timeout_s: float = 4.0,
            cancel: "Optional[threading.Event]" = None,
            on_sample: "Optional[Callable[[int, Optional[float]], None]]" = None) -> Dict[str, Any]:
    res = new_result("mc", host, port)
    ips, _, err = resolve(host)
    if err or not ips:
        res.update(status="error", error=err or "DNS: адрес не найден")
        return finish(res)
    res["ip"] = ips[0]
    edge: List[Optional[float]] = []
    errors: Dict[str, int] = {}
    try:
        for i in range(count):
            if _cancelled(cancel):
                raise Cancelled()
            t0 = time.monotonic()
            ms = None
            try:
                r = mc_ping_once(host, port, ips[0], timeout_s)
                ms = r["pong_ms"]
                edge.append(r["connect_ms"])
                if r.get("players") is not None:
                    res["note"] = "онлайн: %s игроков" % r["players"]
            except (OSError, ValueError, ConnectionError) as e:
                key = type(e).__name__
                errors[key] = errors.get(key, 0) + 1
                edge.append(None)
            res["samples"].append(round(ms, 2) if ms is not None else None)
            if on_sample:
                on_sample(i, ms)
            wait = interval - (time.monotonic() - t0)
            if wait > 0 and i < count - 1:
                _sleep(wait, cancel)
    except Cancelled:
        res["status"] = "cancelled"
    res["edge"] = summarize(edge)
    if errors and not any(s is not None for s in res["samples"]):
        res["error"] = "; ".join("%s ×%d" % kv for kv in errors.items())
    return finish(res)


# ----------------------------------------------------------------------------- DNS-запросы напрямую к резолверу

def dns_build_query(name: str, qtype: int = 1, qid: Optional[int] = None) -> Tuple[int, bytes]:
    qid = random.randint(0, 0xFFFF) if qid is None else qid
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)  # RD=1
    q = b""
    for label in name.rstrip(".").split("."):
        lb = label.encode("idna") if any(ord(c) > 127 for c in label) else label.encode("ascii")
        q += bytes([len(lb)]) + lb
    q += b"\x00" + struct.pack(">HH", qtype, 1)
    return qid, header + q


def _skip_name(data: bytes, off: int) -> int:
    while True:
        if off >= len(data):
            raise ValueError("обрезанный ответ")
        ln = data[off]
        if ln == 0:
            return off + 1
        if ln & 0xC0 == 0xC0:
            return off + 2
        off += 1 + ln


def dns_parse_response(data: bytes, qid: Optional[int] = None) -> Dict[str, Any]:
    if len(data) < 12:
        raise ValueError("слишком короткий ответ")
    rid, flags, qd, an, ns, ar = struct.unpack(">HHHHHH", data[:12])
    if qid is not None and rid != qid:
        raise ValueError("чужой ответ (id не совпал)")
    rcode = flags & 0x0F
    off = 12
    for _ in range(qd):
        off = _skip_name(data, off) + 4
    answers = []
    for _ in range(an):
        off = _skip_name(data, off)
        rtype, rclass, ttl, rdlen = struct.unpack(">HHIH", data[off:off + 10])
        off += 10
        rdata = data[off:off + rdlen]
        off += rdlen
        if rtype == 1 and rdlen == 4:
            answers.append(socket.inet_ntoa(rdata))
        elif rtype == 28 and rdlen == 16:
            answers.append(socket.inet_ntop(socket.AF_INET6, rdata))
        elif rtype == 16:  # TXT: одна или несколько строк <длина><текст>
            parts, i = [], 0
            while i < len(rdata):
                ln = rdata[i]
                parts.append(rdata[i + 1:i + 1 + ln].decode("utf-8", "replace"))
                i += 1 + ln
            answers.append("".join(parts))
    return {"rcode": rcode, "answers": answers, "truncated": bool(flags & 0x0200)}


RCODES = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED"}


def dns_query(server: str, name: str, qtype: int = 1, timeout: float = 2.0) -> Dict[str, Any]:
    """Один UDP-запрос к конкретному DNS-серверу. → {"ms", "rcode", "answers", "error"}."""
    qid, pkt = dns_build_query(name, qtype)
    fam = socket.AF_INET6 if ":" in server else socket.AF_INET
    s = socket.socket(fam, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t0 = time.perf_counter()
        s.sendto(pkt, (server, 53))
        deadline = t0 + timeout
        while True:
            data, _ = s.recvfrom(4096)
            try:
                parsed = dns_parse_response(data, qid)
                break
            except ValueError:
                if time.perf_counter() > deadline:
                    raise socket.timeout()
                continue
        ms = (time.perf_counter() - t0) * 1000
        return {"ms": round(ms, 2), "rcode": RCODES.get(parsed["rcode"], str(parsed["rcode"])),
                "answers": parsed["answers"], "error": None}
    except socket.timeout:
        return {"ms": None, "rcode": None, "answers": [], "error": "нет ответа"}
    except OSError as e:
        return {"ms": None, "rcode": None, "answers": [], "error": str(e)}
    finally:
        s.close()


def run_probe(spec: Dict[str, Any], count: int, cancel=None, on_sample=None, interval: Optional[float] = None) -> Dict[str, Any]:
    """Универсальный запуск по спецификации задачи {"method", "host", "port", "url"}."""
    m = spec["method"]
    try:
        if m == "icmp":
            return icmp_ping(spec["host"], count=count, interval=interval or 0.2, cancel=cancel, on_sample=on_sample)
        if m == "tcp":
            return tcp_with_fallback(spec, max(3, count // 2), interval or 0.25, cancel, on_sample)
        if m == "http":
            return http_ping(spec["url"], count=max(3, count // 2), interval=interval or 0.3, cancel=cancel,
                             on_sample=on_sample)
        if m == "mc":
            return mc_ping(spec["host"], spec.get("port") or 25565, count=max(3, count // 3),
                           interval=interval or 0.4, cancel=cancel, on_sample=on_sample)
    except Cancelled:
        r = new_result(m, spec.get("host", ""), spec.get("port"))
        r["status"] = "cancelled"
        return finish(r)
    except Exception as e:  # неожиданная ошибка — в журнал и в результат, но не роняем тест
        log.exception("сбой замера %s %s", m, spec.get("host"))
        r = new_result(m, spec.get("host", ""), spec.get("port"))
        r.update(status="error", error="внутренняя ошибка: %s" % e)
        return finish(r)
    r = new_result(m, spec.get("host", ""), spec.get("port"))
    r.update(status="error", error="неизвестный метод %s" % m)
    return finish(r)

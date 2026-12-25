"""Сведения о сети: роутер, интерфейс, Wi-Fi, DNS, провайдер, IPv6, MTU, traceroute.

Каждая функция возвращает словарь и не бросает исключений: при сбое внутри есть "error",
а сама ошибка записана в журнал.
"""
from __future__ import annotations

import http.client
import json
import logging
import platform
import random
import socket
import string
import sys
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from . import online, parsers, paths, proc, probes, speed
from .stats import median, summarize

log = logging.getLogger("netcheck.netinfo")


def _safe(fn):
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as e:  # pragma: no cover - защитная сетка
            log.exception("%s: неожиданная ошибка", fn.__name__)
            return {"error": "%s: %s" % (type(e).__name__, e)}
    wrapper.__name__ = fn.__name__
    return wrapper


# ----------------------------------------------------------------------------- система

@_safe
def os_info() -> Dict[str, Any]:
    info = {"platform": sys.platform, "python": platform.python_version(), "machine": platform.machine()}
    if paths.is_macos():
        r = proc.run(["sw_vers"], timeout=5)
        if r.ok:
            kv = parsers.parse_sw_vers(r.stdout)
            info["os"] = "macOS %s" % kv.get("ProductVersion", "?")
            info["build"] = kv.get("BuildVersion")
        else:
            info["os"] = "macOS (sw_vers: %s)" % r.describe_failure()
    else:
        info["os"] = "%s %s" % (platform.system(), platform.release())
    return info


@_safe
def default_route() -> Dict[str, Any]:
    if paths.is_macos():
        r = proc.run(["route", "-n", "get", "default"], timeout=5)
        out = parsers.parse_route_get(r.stdout) if r.ok else {"gateway": None, "interface": None}
    else:
        r = proc.run(["ip", "route", "show", "default"], timeout=5)
        out = parsers.parse_ip_route(r.stdout) if r.ok else {"gateway": None, "interface": None}
    if not out.get("gateway"):
        r2 = proc.run(["netstat", "-rn"], timeout=5)
        if r2.ok:
            alt = parsers.parse_netstat_rn(r2.stdout)
            out["gateway"] = out.get("gateway") or alt["gateway"]
            out["interface"] = out.get("interface") or alt["interface"]
    if not out.get("gateway"):
        out["error"] = "не найден маршрут по умолчанию (нет подключения к сети?)"
    return out


@_safe
def interface_info(iface: Optional[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": iface, "type": "unknown", "port": None, "mtu": None, "ipv4": [], "ipv6": []}
    if not iface:
        return out
    if paths.is_macos():
        r = proc.run(["networksetup", "-listallhardwareports"], timeout=8)
        if r.ok:
            ports = parsers.parse_hardware_ports(r.stdout)
            out["port"] = ports.get(iface)
    r = proc.run(["ifconfig", iface], timeout=5)
    if r.ok:
        out.update({k: v for k, v in parsers.parse_ifconfig(r.stdout).items() if v})
    port = (out.get("port") or "").lower()
    if "wi-fi" in port or "airport" in port or iface.startswith("wl"):
        out["type"] = "wifi"
    elif any(x in port for x in ("ethernet", "lan", "thunderbolt", "usb")) or iface.startswith("eth"):
        out["type"] = "ethernet"
    elif "iphone" in port or iface.startswith(("ppp", "utun", "ipsec")):
        out["type"] = "other"
    elif paths.is_macos() and iface == "en0" and not out.get("port"):
        out["type"] = "wifi"  # на ноутбуках Mac en0 — почти всегда Wi-Fi
    return out


@_safe
def awdl_status() -> Dict[str, Any]:
    """AWDL (awdl0) — канал AirDrop/Handoff/AirPlay/Sidecar. Пока он активен, Wi-Fi-модуль Mac периодически
    уходит на другой канал: пакеты в эти мгновения задерживаются, иногда теряются (скачки пинга в играх)."""
    if not paths.is_macos():
        return {"available": False}
    r = proc.run(["ifconfig", "awdl0"], timeout=4)
    if not r.ok or "awdl0" not in r.stdout:
        return {"available": False}
    up = bool(re.search(r"flags=\w+<[^>]*\bUP\b", r.stdout))
    active = bool(re.search(r"status:\s*active", r.stdout))
    return {"available": True, "up": up, "active": up and active}


@_safe
def wifi_info() -> Dict[str, Any]:
    if not paths.is_macos():
        return {"available": False, "error": "сведения о Wi-Fi доступны только на macOS"}
    r = proc.run(["system_profiler", "SPAirPortDataType", "-json"], timeout=30)
    if r.ok and r.stdout.strip().startswith("{"):
        info = parsers.parse_airport_json(r.stdout)
        info["source"] = "system_profiler -json"
        if info.get("available"):
            return info
    log.info("system_profiler -json не дал данных (%s), пробую текстовый вывод", r.describe_failure() if not r.ok else "пусто")
    r2 = proc.run(["system_profiler", "SPAirPortDataType"], timeout=30)
    if r2.ok:
        info = parsers.parse_airport_text(r2.stdout)
        info["source"] = "system_profiler (текст)"
        return info
    return {"available": False, "error": "system_profiler: %s" % r2.describe_failure()}


@_safe
def dns_servers() -> Dict[str, Any]:
    if paths.is_macos():
        r = proc.run(["scutil", "--dns"], timeout=5)
        if r.ok:
            return {"servers": parsers.parse_scutil_dns(r.stdout)}
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as f:
            return {"servers": parsers.parse_resolv_conf(f.read())}
    except OSError as e:
        return {"servers": [], "error": str(e)}


# ----------------------------------------------------------------------------- внешний мир

def _cf_get(path: str, timeout: float = 6.0, family: int = 0) -> Dict[str, Any]:
    """GET к серверу замера (speed.cloudflare.com); family=AF_INET6 — принудительно по IPv6."""
    cf = speed.CF
    host, port = cf["host"], cf["port"]
    hdrs = dict(speed.CF_HEADERS)
    t0 = time.perf_counter()
    if cf["tls"]:
        conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=probes.ssl_context())
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    if family:
        infos = socket.getaddrinfo(host, port, family, socket.SOCK_STREAM)
        if not infos:
            raise OSError("нет адреса нужного семейства")
        raw = socket.socket(family, socket.SOCK_STREAM)
        raw.settimeout(timeout)
        try:
            raw.connect(infos[0][4])
            conn.sock = probes.ssl_context().wrap_socket(raw, server_hostname=host) if cf["tls"] else raw
        except (OSError, ValueError):
            raw.close()
            raise
    try:
        conn.request("GET", path, headers=hdrs)
        r = conn.getresponse()
        body = r.read(200_000)
        return {"status": r.status, "body": body.decode("utf-8", "replace"), "headers": dict(r.getheaders()),
                "ms": (time.perf_counter() - t0) * 1000,
                "peer": conn.sock.getpeername()[0] if conn.sock else None}
    finally:
        conn.close()


@_safe
def isp_info() -> Dict[str, Any]:
    """Внешний IP, провайдер, ASN, город и ближайший узел Cloudflare."""
    out: Dict[str, Any] = {}
    _, _, err = probes.resolve(speed.CF["host"], timeout=5.0)   # без связи поиск адреса мог бы занять до полуминуты
    if err:
        return {"error": "не удалось узнать внешний IP: %s" % online.reason(err)}
    try:
        r = _cf_get("/meta")
        if r["status"] == 200:
            m = json.loads(r["body"])
            colo = m.get("colo") or {}
            out.update({"ip": m.get("clientIp"), "asn": m.get("asn"), "isp": m.get("asOrganization"),
                        "city": m.get("city"), "region": m.get("region"), "country": m.get("country"),
                        "colo": colo.get("iata") if isinstance(colo, dict) else colo,
                        "colo_city": colo.get("city") if isinstance(colo, dict) else None,
                        "http": m.get("httpProtocol"), "source": "speed.cloudflare.com/meta"})
            return out
        out["meta_error"] = "HTTP %s" % r["status"]
    except (OSError, ValueError, http.client.HTTPException) as e:
        out["meta_error"] = online.reason(e)
        log.warning("Cloudflare /meta недоступен: %s", e)
    # запасной путь: /cdn-cgi/trace + ASN через DNS (Team Cymru)
    try:
        r = _cf_get("/cdn-cgi/trace")
        kv = parsers.parse_kv_lines(r["body"])
        out.update({"ip": kv.get("ip"), "country": kv.get("loc"), "colo": kv.get("colo"), "source": "cdn-cgi/trace"})
        if out.get("ip") and ":" not in out["ip"]:
            out.update(asn_lookup(out["ip"]))
    except (OSError, ValueError, http.client.HTTPException) as e:
        out["error"] = "не удалось узнать внешний IP: %s" % online.reason(e)
        log.warning("внешний IP: %s", e)
    return out


def asn_lookup(ip: str, resolver: str = "1.1.1.1") -> Dict[str, Any]:
    """ASN и название провайдера по IP через DNS-сервис Team Cymru (без сторонних API)."""
    rev = ".".join(reversed(ip.split(".")))
    q = probes.dns_query(resolver, rev + ".origin.asn.cymru.com", qtype=16, timeout=3)
    if not q["answers"]:
        return {}
    parts = [p.strip() for p in q["answers"][0].split("|")]
    try:
        asn = int(parts[0].split()[0])
    except (ValueError, IndexError):
        return {}
    out: Dict[str, Any] = {"asn": asn}
    q2 = probes.dns_query(resolver, "AS%d.asn.cymru.com" % asn, qtype=16, timeout=3)
    if q2["answers"]:
        out["isp"] = q2["answers"][0].split("|")[-1].strip()
    return out


@_safe
def ipv6_check() -> Dict[str, Any]:
    """Есть ли рабочий IPv6 до интернета (TCP к Cloudflare по IPv6 + внешний IPv6-адрес)."""
    out: Dict[str, Any] = {"available": False}
    ms, err = probes.tcp_rtt_once("2606:4700:4700::1111", 443, timeout=3)
    if ms is None:
        out["reason"] = "нет связи по IPv6 (%s)" % (err or "таймаут")  # это результат, а не ошибка
        return out
    out["available"] = True
    out["tcp_ms"] = round(ms, 1)
    try:
        r = _cf_get("/cdn-cgi/trace", timeout=5, family=socket.AF_INET6)
        kv = parsers.parse_kv_lines(r["body"])
        out["ip"] = kv.get("ip")
    except (OSError, ValueError, http.client.HTTPException) as e:
        out["note"] = "IPv6 есть, но HTTPS по IPv6 не прошёл: %s" % online.reason(e)
    return out


@_safe
def path_mtu(target: str = "1.1.1.1", cancel: "Optional[threading.Event]" = None) -> Dict[str, Any]:
    """Максимальный пакет без фрагментации до target (бинарный поиск ping с флагом DF)."""
    exe = proc.which("ping")
    if not exe:
        return {"error": "ping недоступен"}

    def fits(payload: int) -> Optional[bool]:
        if paths.is_macos():
            cmd = [exe, "-n", "-c", "1", "-D", "-s", str(payload), "-W", "1500", "-t", "3", target]
        else:
            cmd = [exe, "-n", "-c", "1", "-M", "do", "-s", str(payload), "-W", "2", target]
        r = proc.run(cmd, timeout=6, cancel=cancel)
        if r.cancelled:
            raise probes.Cancelled()
        text = r.stdout + r.stderr
        if "bytes from" in text:
            return True
        if "too long" in text.lower() or "frag needed" in text.lower() or "message too long" in text.lower():
            return False
        return False if r.returncode not in (0, None) else None

    if fits(64) is not True:
        return {"error": "%s не отвечает на ping — MTU не проверить" % target}
    lo, hi = 1200, 1472
    if fits(hi):
        return {"mtu": hi + 28, "payload": hi, "target": target, "note": "стандартные 1500 байт проходят"}
    if not fits(lo):
        lo, hi = 548, 1200
        if not fits(lo):
            return {"mtu": None, "target": target, "error": "даже 576 байт не проходят без фрагментации"}
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if fits(mid):
            lo = mid
        else:
            hi = mid
    return {"mtu": lo + 28, "payload": lo, "target": target}


@_safe
def traceroute(target: str = "1.1.1.1", cancel: "Optional[threading.Event]" = None, max_hops: int = 18) -> Dict[str, Any]:
    exe = proc.which("traceroute")
    if not exe:
        return {"error": "traceroute недоступен"}
    base = [exe, "-n", "-q", "3", "-w", "1", "-m", str(max_hops)]
    r = None
    if paths.is_macos():
        r = proc.run(base[:1] + ["-I"] + base[1:] + [target], timeout=60, cancel=cancel)
        if not r.ok and not parsers.parse_traceroute(r.stdout):
            r = None  # ICMP-режим недоступен — обычный UDP
    if r is None:
        r = proc.run(base + [target], timeout=60, cancel=cancel)
    if r.cancelled:
        return {"error": "отменено"}
    hops = parsers.parse_traceroute(r.stdout)
    if not hops:
        return {"error": "traceroute: %s" % r.describe_failure()}
    return {"target": target, "hops": hops, "analysis": analyze_hops(hops, target)}


def analyze_hops(hops: List[Dict[str, Any]], target: str) -> Dict[str, Any]:
    """Где появляется задержка: на роутере, у провайдера или дальше."""
    rows = []
    prev = None
    worst_jump = None
    for h in hops:
        med = median(h["rtts"]) if h["rtts"] else None
        rows.append({"hop": h["hop"], "ip": h["ips"][0] if h["ips"] else None, "median": med, "loss": h["loss"]})
        if med is not None:
            if prev is not None:
                jump = med - prev
                if worst_jump is None or jump > worst_jump["jump"]:
                    worst_jump = {"hop": h["hop"], "jump": round(jump, 1), "ip": h["ips"][0] if h["ips"] else None}
            prev = med if prev is None else max(prev, med)
    reached = bool(hops and target in hops[-1]["ips"])
    first = rows[0] if rows else None
    return {"reached": reached, "first_hop_ms": first["median"] if first else None,
            "final_ms": rows[-1]["median"] if rows else None, "biggest_jump": worst_jump, "rows": rows}


# ----------------------------------------------------------------------------- DNS: сравнение резолверов

PUBLIC_RESOLVERS = [("1.1.1.1", "Cloudflare"), ("8.8.8.8", "Google"), ("9.9.9.9", "Quad9")]
DNS_TEST_NAMES = ["www.google.com", "www.youtube.com", "store.steampowered.com", "www.epicgames.com",
                  "www.wikipedia.org", "www.apple.com"]


def _rand_label(n: int = 12) -> str:
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


@_safe
def dns_benchmark(system_servers: List[str], cancel: "Optional[threading.Event]" = None) -> Dict[str, Any]:
    """Сравнить системный DNS с 1.1.1.1 / 8.8.8.8 / 9.9.9.9: «тёплые» и «холодные» запросы, подмена NXDOMAIN."""
    resolvers = []
    for s in system_servers[:2]:
        if ":" not in s or not s.lower().startswith("fe80"):
            resolvers.append((s, "Системный (%s)" % s))
    resolvers += [r for r in PUBLIC_RESOLVERS if r[0] not in [x[0] for x in resolvers]]
    results: Dict[str, Any] = {}

    def bench(server: str) -> Dict[str, Any]:
        warm: List[Optional[float]] = []
        cold: List[Optional[float]] = []
        failures = 0
        for name in DNS_TEST_NAMES:
            if cancel is not None and cancel.is_set():
                break
            probes.dns_query(server, name, timeout=2.0)  # прогрев: имя попадает в кеш резолвера
            r = probes.dns_query(server, name, timeout=2.0)
            warm.append(r["ms"])
            failures += r["error"] is not None
            if failures >= 3 and not any(x is not None for x in warm):      # этот сервер молчит: дальше ждать нечего
                return {"warm": summarize(warm), "cold": summarize([]), "failures": failures, "nxdomain_hijack": False, "hijack_answer": []}
        for _ in range(3):
            if cancel is not None and cancel.is_set():
                break
            r = probes.dns_query(server, "%s.example.com" % _rand_label(), timeout=3.0)
            cold.append(r["ms"])
            failures += r["error"] is not None
        hijack = probes.dns_query(server, "%s-netcheck.invalid" % _rand_label(), timeout=3.0)
        hijacked = bool(hijack["answers"]) and hijack["rcode"] == "NOERROR"
        return {"warm": summarize(warm), "cold": summarize(cold), "failures": failures,
                "nxdomain_hijack": hijacked, "hijack_answer": hijack["answers"][:2] if hijacked else []}

    with ThreadPoolExecutor(max_workers=len(resolvers) or 1) as ex:
        futs = {ex.submit(bench, srv): (srv, label) for srv, label in resolvers}
        for fut, (srv, label) in futs.items():
            try:
                res = fut.result(timeout=60)
            except Exception as e:
                log.warning("DNS-тест %s: %s", srv, e)
                res = {"error": str(e)}
            res["label"] = label
            res["system"] = label.startswith("Системный")
            results[srv] = res
    # системный резолвер через getaddrinfo (то, что реально использует macOS, с кешем)
    sys_ms = []
    for name in DNS_TEST_NAMES[:4]:
        _, ms, err = probes.resolve(name)
        sys_ms.append(ms if not err else None)
    return {"resolvers": results, "getaddrinfo": summarize(sys_ms), "order": [r[0] for r in resolvers]}

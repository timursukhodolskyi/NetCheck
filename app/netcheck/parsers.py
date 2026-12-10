"""Разбор вывода системных утилит. Все функции «терпимые»: отсутствующие поля → None, без исключений.

Покрыты форматы macOS 11–15 и Linux (для разработки и тестов). Образцы вывода лежат
в tests/fixtures, тесты — tests/test_parsers.py.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

# ----------------------------------------------------------------------------- ping

_RE_REPLY = re.compile(
    r"bytes from (?:[^\s(]+ \()?(?P<ip>[0-9a-fA-F.:]+)\)?:?\s.*?(?:icmp_seq|seq)=(?P<seq>\d+)"
    r"(?:.*?ttl=(?P<ttl>\d+))?.*?time[=<](?P<time>[\d.]+)\s*ms")
_RE_TIMEOUT_MAC = re.compile(r"Request timeout for icmp_seq[= ](?P<seq>\d+)")
_RE_TIMEOUT_LINUX = re.compile(r"no answer yet for icmp_seq=(?P<seq>\d+)")
_RE_UNREACH = re.compile(r"(?:From (?P<ip>\S+)\s+)?icmp_seq=(?P<seq>\d+)\s+(?P<msg>Destination .*|Time to live exceeded.*)", re.I)
_RE_HEADER = re.compile(r"^PING\s+(?P<host>\S+)\s+\((?P<ip>[0-9a-fA-F.:]+)\)")
_RE_SUMMARY = re.compile(r"(?P<sent>\d+) packets transmitted, (?P<recv>\d+) (?:packets )?received")
_RE_RTT = re.compile(r"(?:round-trip|rtt) min/avg/max/(?:stddev|mdev) = (?P<min>[\d.]+)/(?P<avg>[\d.]+)/(?P<max>[\d.]+)")
_RE_RESOLVE_FAIL = re.compile(r"(cannot resolve|Unknown host|Name or service not known|"
                              r"Temporary failure in name resolution|nodename nor servname|bad address)", re.I)


def parse_ping_line(line: str) -> Optional[tuple]:
    """Одна строка вывода ping → событие.

    ("reply", seq, rtt_ms, ip, ttl) | ("timeout", seq) | ("unreachable", seq, msg) |
    ("header", ip) | ("resolve_error", text) | None
    """
    m = _RE_REPLY.search(line)
    if m:
        return ("reply", int(m.group("seq")), float(m.group("time")), m.group("ip"),
                int(m.group("ttl")) if m.group("ttl") else None)
    m = _RE_TIMEOUT_MAC.search(line) or _RE_TIMEOUT_LINUX.search(line)
    if m:
        return ("timeout", int(m.group("seq")))
    m = _RE_UNREACH.search(line)
    if m and "bytes from" not in line:
        return ("unreachable", int(m.group("seq")), m.group("msg").strip())
    m = _RE_HEADER.search(line)
    if m:
        return ("header", m.group("ip"))
    if _RE_RESOLVE_FAIL.search(line):
        return ("resolve_error", line.strip())
    return None


def parse_ping_output(text: str, count: Optional[int] = None) -> Dict[str, Any]:
    """Весь вывод ping → {"ip", "samples": [rtt|None по порядку], "sent", "recv", "error", "summary"}."""
    replies: Dict[int, float] = {}
    lost: set = set()
    ip = None
    error = None
    seqs: List[int] = []
    ttl = None
    for line in text.splitlines():
        ev = parse_ping_line(line)
        if not ev:
            continue
        if ev[0] == "reply":
            seq = ev[1]
            if seq not in replies:  # дубликаты (DUP!) не считаем
                replies[seq] = ev[2]
                seqs.append(seq)
            ip = ip or ev[3]
            ttl = ttl or ev[4]
        elif ev[0] in ("timeout", "unreachable"):
            lost.add(ev[1])
            seqs.append(ev[1])
            if ev[0] == "unreachable":
                error = error or ev[2]
        elif ev[0] == "header":
            ip = ip or ev[1]
        elif ev[0] == "resolve_error":
            error = "не удалось найти адрес (DNS)"
    summary = {}
    m = _RE_SUMMARY.search(text)
    if m:
        summary["sent"] = int(m.group("sent"))
        summary["recv"] = int(m.group("recv"))
    m = _RE_RTT.search(text)
    if m:
        summary.update({"min": float(m.group("min")), "avg": float(m.group("avg")), "max": float(m.group("max"))})
    sent = summary.get("sent") or count or (max(seqs) + 1 if seqs else 0)
    base = 0 if (0 in replies or 0 in lost) else (1 if seqs and min(seqs) >= 1 else 0)
    samples: List[Optional[float]] = []
    for i in range(sent):
        samples.append(replies.get(base + i))
    return {"ip": ip, "samples": samples, "sent": sent, "recv": len(replies), "error": error,
            "summary": summary, "ttl": ttl}


# ----------------------------------------------------------------------------- traceroute

_RE_HOP = re.compile(r"^\s*(?P<hop>\d+)\s+(?P<rest>.*)$")
# порядок важен: сначала «12.345 ms», иначе число съест шаблон IP-адреса
_RE_TR_TOKEN = re.compile(r"(\*|[\d.]+\s*ms\b|[0-9a-fA-F]+(?:[.:][0-9a-fA-F]*)+|!\S*)")


def parse_traceroute(text: str) -> List[Dict[str, Any]]:
    """Вывод traceroute (-n) → [{"hop", "ips", "rtts", "timeouts", "loss"}]."""
    hops: List[Dict[str, Any]] = []

    def consume(rest: str, hop: Dict[str, Any]) -> None:
        for tok in _RE_TR_TOKEN.findall(rest):
            tok = tok.strip()
            if tok == "*":
                hop["timeouts"] += 1
            elif tok.endswith("ms"):
                try:
                    hop["rtts"].append(float(tok[:-2].strip()))
                except ValueError:
                    pass
            elif tok.startswith("!"):
                hop["flags"].append(tok)
            elif re.match(r"^\d+\.\d+\.\d+\.\d+$", tok) or ":" in tok:  # IPv4/IPv6 адрес
                if tok not in hop["ips"]:
                    hop["ips"].append(tok)

    for line in text.splitlines():
        if line.lower().startswith("traceroute") or not line.strip():
            continue
        m = _RE_HOP.match(line)
        if m:
            hop = {"hop": int(m.group("hop")), "ips": [], "rtts": [], "timeouts": 0, "flags": []}
            consume(m.group("rest"), hop)
            hops.append(hop)
        elif hops and line[:1].isspace():
            # macOS: ответы с других адресов того же шага печатаются продолжением на новой строке
            consume(line, hops[-1])
    for hop in hops:
        probes = len(hop["rtts"]) + hop["timeouts"]
        hop["loss"] = round(100.0 * hop["timeouts"] / probes, 0) if probes else None
    return hops


# ----------------------------------------------------------------------------- routes / interfaces

def parse_route_get(text: str) -> Dict[str, Optional[str]]:
    """macOS: `route -n get default`."""
    out: Dict[str, Optional[str]] = {"gateway": None, "interface": None}
    for line in text.splitlines():
        k, _, v = line.strip().partition(":")
        k = k.strip()
        v = v.strip()
        if k == "gateway" and v:
            out["gateway"] = v
        elif k == "interface" and v:
            out["interface"] = v
    return out


def parse_ip_route(text: str) -> Dict[str, Optional[str]]:
    """Linux: `ip route show default`."""
    m = re.search(r"default\s+via\s+(\S+)(?:.*?\sdev\s+(\S+))?", text)
    if not m:
        m2 = re.search(r"default\s+dev\s+(\S+)", text)
        return {"gateway": None, "interface": m2.group(1) if m2 else None}
    return {"gateway": m.group(1), "interface": m.group(2)}


def parse_netstat_rn(text: str) -> Dict[str, Optional[str]]:
    """Запасной вариант: `netstat -rn` (macOS/Linux)."""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("default", "0.0.0.0") and re.match(r"^\d+\.\d+\.\d+\.\d+$", parts[1]):
            iface = None
            for p in reversed(parts):
                if re.match(r"^(en|eth|wl|utun|bridge|ppp)\w*", p):
                    iface = p
                    break
            return {"gateway": parts[1], "interface": iface}
    return {"gateway": None, "interface": None}


def parse_scutil_dns(text: str) -> List[str]:
    """`scutil --dns` → список DNS-серверов (без mDNS/локальных доменов), по порядку приоритета."""
    servers: List[str] = []
    block: Dict[str, Any] = {}
    blocks: List[Dict[str, Any]] = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("resolver #"):
            if block:
                blocks.append(block)
            block = {"ns": [], "domain": None, "options": ""}
        elif s.startswith("nameserver["):
            block.setdefault("ns", []).append(s.split(":", 1)[1].strip())
        elif s.startswith("domain") and ":" in s:
            block["domain"] = s.split(":", 1)[1].strip()
        elif s.startswith("options") and ":" in s:
            block["options"] = s.split(":", 1)[1].strip()
        elif s.startswith("DNS configuration (for scoped queries)"):
            if block:
                blocks.append(block)
            block = {}
            break
    if block:
        blocks.append(block)
    for b in blocks:
        if b.get("domain") and b["domain"] not in ("", "."):
            continue  # резолверы для отдельных доменов (local, VPN-домены)
        if "mdns" in (b.get("options") or ""):
            continue
        for ns in b.get("ns", []):
            if ns not in servers:
                servers.append(ns)
    return servers


def parse_resolv_conf(text: str) -> List[str]:
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver" and parts[1] not in out:
            out.append(parts[1])
    return out


def parse_hardware_ports(text: str) -> Dict[str, str]:
    """`networksetup -listallhardwareports` → {"en0": "Wi-Fi", ...}."""
    out: Dict[str, str] = {}
    port = None
    for line in text.splitlines():
        if line.startswith("Hardware Port:"):
            port = line.split(":", 1)[1].strip()
        elif line.startswith("Device:") and port:
            out[line.split(":", 1)[1].strip()] = port
            port = None
    return out


def parse_ifconfig(text: str) -> Dict[str, Any]:
    """`ifconfig en0` → {"mtu", "ipv4": [...], "ipv6": [...], "status"}."""
    out: Dict[str, Any] = {"mtu": None, "ipv4": [], "ipv6": [], "status": None}
    m = re.search(r"\bmtu\s+(\d+)", text)
    if m:
        out["mtu"] = int(m.group(1))
    for m in re.finditer(r"\binet\s+(?:addr:)?(\d+\.\d+\.\d+\.\d+)", text):
        out["ipv4"].append(m.group(1))
    for m in re.finditer(r"\binet6\s+(?:addr:\s*)?([0-9a-fA-F:]+)(?:%\S+)?(?:/\d+)?\s.*?(?:scopeid\s+\S+)?", text):
        addr = m.group(1)
        if not addr.lower().startswith("fe80"):
            out["ipv6"].append(addr)
    m = re.search(r"status:\s*(\w+)", text)
    if m:
        out["status"] = m.group(1)
    return out


# ----------------------------------------------------------------------------- Wi-Fi (system_profiler)

_RE_CHANNEL = re.compile(r"(?P<ch>\d+)(?:\s*\((?P<band>[\d.]+)\s*GHz(?:,\s*(?P<width>\d+)\s*MHz)?\))?", re.I)
_RE_SIGNAL = re.compile(r"(-?\d+)\s*dBm\s*/\s*(-?\d+)\s*dBm", re.I)


def _band_from_channel(ch: Optional[int]) -> Optional[str]:
    if ch is None:
        return None
    if 1 <= ch <= 14:
        return "2.4"
    if 32 <= ch <= 177:
        return "5"
    return None


def parse_channel(value: Any) -> Tuple[Optional[int], Optional[str], Optional[int]]:
    """'149 (5GHz, 80MHz)' | 149 | '6 (2GHz, 20MHz)' | '149,80' → (канал, диапазон, ширина МГц)."""
    if value is None:
        return None, None, None
    if isinstance(value, (int, float)):
        ch = int(value)
        return ch, _band_from_channel(ch), None
    s = str(value).strip()
    m = _RE_CHANNEL.search(s)
    if not m:
        return None, None, None
    ch = int(m.group("ch"))
    band = m.group("band")
    if band:
        band = "2.4" if band.startswith("2") else band.split(".")[0]
    else:
        band = _band_from_channel(ch)
    width = int(m.group("width")) if m.group("width") else None
    if width is None:
        m2 = re.search(r",\s*(\d+)\s*$", s)  # старый формат «149,80»
        if m2 and int(m2.group(1)) in (20, 40, 80, 160, 320):
            width = int(m2.group(1))
    return ch, band, width


def parse_signal_noise(value: Any) -> Tuple[Optional[int], Optional[int]]:
    if value is None:
        return None, None
    m = _RE_SIGNAL.search(str(value))
    if m:
        noise = int(m.group(2))
        # у соседних сетей macOS пишет шум «0 dBm» — это значит «неизвестно»
        return int(m.group(1)), (noise if noise < 0 else None)
    m = re.search(r"(-\d+)\s*dBm", str(value))
    if m:
        return int(m.group(1)), None
    return None, None


def _clean_enum(v: Any, prefix: str) -> Optional[str]:
    if v is None:
        return None
    s = str(v)
    if s.startswith(prefix):
        s = s[len(prefix):]
    return s.replace("_", " ").strip() or None


def _network_from_dict(d: Dict[str, Any]) -> Dict[str, Any]:
    ch, band, width = parse_channel(d.get("spairport_network_channel"))
    if width is None and d.get("spairport_network_channel_width"):
        try:
            width = int(re.search(r"\d+", str(d["spairport_network_channel_width"])).group(0))
        except (AttributeError, ValueError):
            pass
    rssi, noise = parse_signal_noise(d.get("spairport_signal_noise"))
    if rssi is None and d.get("spairport_network_rssi") is not None:
        try:
            rssi = int(d["spairport_network_rssi"])
        except (TypeError, ValueError):
            pass
    name = d.get("_name")
    rate = d.get("spairport_network_rate")
    try:
        rate = int(float(rate)) if rate is not None else None
    except (TypeError, ValueError):
        rate = None
    mcs = d.get("spairport_network_mcs")
    try:
        mcs = int(mcs) if mcs is not None else None
    except (TypeError, ValueError):
        mcs = None
    return {
        "ssid": name,
        "redacted": bool(name) and ("redacted" in str(name).lower()),
        "channel": ch, "band": band, "width": width,
        "phy": d.get("spairport_network_phymode"),
        "rssi": rssi, "noise": noise,
        "snr": (rssi - noise) if (rssi is not None and noise is not None) else None,
        "tx_rate": rate, "mcs": mcs,
        "security": _clean_enum(d.get("spairport_security_mode"), "spairport_security_mode_"),
        "country": d.get("spairport_network_country_code"),
    }


def parse_airport_json(obj: Any) -> Dict[str, Any]:
    """`system_profiler SPAirPortDataType -json` → сведения о Wi-Fi (или {"available": False})."""
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except ValueError:
            return {"available": False, "error": "некорректный JSON от system_profiler"}
    out: Dict[str, Any] = {"available": False}
    try:
        top = obj.get("SPAirPortDataType") or []
    except AttributeError:
        return out
    for entry in top if isinstance(top, list) else []:
        for iface in entry.get("spairport_airport_interfaces", []) or []:
            name = iface.get("_name", "")
            if name.startswith("awdl") or name.startswith("llw"):
                continue
            status = _clean_enum(iface.get("spairport_status_information"), "spairport_status_")
            out = {"available": True, "interface": name, "status": status,
                   "card": iface.get("spairport_wireless_card_type"),
                   "supported_phy": iface.get("spairport_supported_phymodes"),
                   "country": iface.get("spairport_wireless_country_code"),
                   "connected": False, "neighbors": []}
            cur = iface.get("spairport_current_network_information")
            if isinstance(cur, dict) and cur:
                out.update(_network_from_dict(cur))
                out["connected"] = True
            neighbors = None
            for k, v in iface.items():
                if "other_local_wireless_networks" in k and isinstance(v, list):
                    neighbors = v
                    break
            for n in neighbors or []:
                if isinstance(n, dict):
                    out["neighbors"].append(_network_from_dict(n))
            return out
    return out


def parse_airport_text(text: str) -> Dict[str, Any]:
    """Текстовый вывод `system_profiler SPAirPortDataType` (если -json недоступен)."""
    out: Dict[str, Any] = {"available": False}
    lines = text.splitlines()
    section = None
    cur_net: Optional[Dict[str, Any]] = None
    nets_neighbors: List[Dict[str, Any]] = []
    net_indent = None
    iface_name = None

    def flush():
        if cur_net is not None:
            if section == "current":
                out["_current"] = cur_net
            elif section == "other":
                nets_neighbors.append(cur_net)

    iface_indent = None
    for raw in lines:
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip())
        s = raw.strip()
        if re.match(r"^(en|wl)\w*:$", s) and not out.get("available"):
            iface_name = s[:-1]
            iface_indent = indent
            out = {"available": True, "interface": iface_name, "connected": False, "neighbors": []}
            section = None
            continue
        if not out.get("available"):
            continue
        if s.endswith(":") and iface_indent is not None and indent <= iface_indent:
            break  # начался следующий интерфейс (awdl0 и т. п.) — берём только первый Wi-Fi
        if s.startswith("Current Network Information:"):
            flush()
            section, cur_net, net_indent = "current", None, None
            continue
        if s.startswith("Other Local Wi-Fi Networks:"):
            flush()
            section, cur_net, net_indent = "other", None, None
            continue
        if s.startswith("Status:") and section is None:
            out["status"] = s.split(":", 1)[1].strip().lower()
            continue
        if section in ("current", "other"):
            if s.endswith(":") and net_indent is not None and indent < net_indent:
                flush()
                section, cur_net = None, None
                continue
            if s.endswith(":") and (net_indent is None or indent == net_indent):
                flush()
                net_indent = indent
                cur_net = {"_name": s[:-1]}
                continue
            if cur_net is not None and ":" in s:
                k, v = [x.strip() for x in s.split(":", 1)]
                key = {"PHY Mode": "spairport_network_phymode", "Channel": "spairport_network_channel",
                       "Country Code": "spairport_network_country_code", "Security": "spairport_security_mode",
                       "Signal / Noise": "spairport_signal_noise", "Transmit Rate": "spairport_network_rate",
                       "MCS Index": "spairport_network_mcs"}.get(k)
                if key:
                    cur_net[key] = v
    flush()
    if out.get("available"):
        cur = out.pop("_current", None)
        if cur:
            out.update(_network_from_dict(cur))
            out["connected"] = True
        out["neighbors"] = [_network_from_dict(n) for n in nets_neighbors]
    return out


# ----------------------------------------------------------------------------- networkQuality

def _num(v: Any) -> Optional[float]:
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _lat_list(v: Any) -> List[float]:
    if isinstance(v, list):
        return [float(x) for x in v if isinstance(x, (int, float))]
    if isinstance(v, (int, float)):
        return [float(v)]
    return []


def parse_networkquality(text: str) -> Dict[str, Any]:
    """Вывод `networkQuality -c` (JSON, macOS 12–15) или обычный текст → единый словарь.

    Поля в разных версиях отличаются (macOS 12 даёт только пропускную способность и
    responsiveness, 13+ — base_rtt и списки задержек), отсутствующие → None.
    """
    from .stats import median  # локальный импорт — parsers не должен зависеть от остального при импорте

    out: Dict[str, Any] = {"format": None, "dl_mbps": None, "ul_mbps": None, "rpm": None, "dl_rpm": None,
                           "ul_rpm": None, "base_rtt_ms": None, "idle_latency_ms": None, "loaded_latency_ms": None,
                           "dl_flows": None, "ul_flows": None, "interface": None, "endpoint": None,
                           "os_version": None, "rating": None, "error": None}
    s = (text or "").strip()
    data = None
    if s.startswith("{"):
        try:
            data = json.loads(s)
        except ValueError:
            # иногда перед JSON бывают предупреждения — ищем последний объект
            idx = s.rfind("\n{")
            if idx >= 0:
                try:
                    data = json.loads(s[idx + 1:])
                except ValueError:
                    data = None
    elif "{" in s and s.rstrip().endswith("}"):
        try:
            data = json.loads(s[s.index("{"):])
        except ValueError:
            data = None
    if isinstance(data, dict):
        out["format"] = "json"
        dl = _num(data.get("dl_throughput"))
        ul = _num(data.get("ul_throughput"))
        out["dl_mbps"] = round(dl / 1e6, 2) if dl is not None else None
        out["ul_mbps"] = round(ul / 1e6, 2) if ul is not None else None
        rpm = _num(data.get("responsiveness"))
        out["rpm"] = int(round(rpm)) if rpm is not None else None
        for k_src, k_dst in (("dl_responsiveness", "dl_rpm"), ("ul_responsiveness", "ul_rpm")):
            val = _num(data.get(k_src))
            out[k_dst] = int(round(val)) if val is not None else None
        brtt = _num(data.get("base_rtt"))
        out["base_rtt_ms"] = round(brtt, 1) if brtt is not None else None
        il = _lat_list(data.get("il_h2_req_resp"))
        if il:
            out["idle_latency_ms"] = round(median(il), 1)
        elif brtt is not None:
            out["idle_latency_ms"] = round(brtt, 1)
        loaded: List[float] = []
        for key in ("lud_foreign_h2_req_resp", "lud_self_h2_req_resp"):
            loaded += _lat_list(data.get(key))
        if not loaded:  # последовательный режим (-s) пишет задержки отдельно для скачивания и загрузки
            for key, val in data.items():
                if key.startswith("lud_") and key.endswith("h2_req_resp"):
                    loaded += _lat_list(val)
        if loaded:
            out["loaded_latency_ms"] = round(median(loaded), 1)
        elif out["rpm"]:
            out["loaded_latency_ms"] = round(60000.0 / out["rpm"], 1)
        for d in ("dl", "ul"):
            lst = _lat_list(data.get("lud_foreign_%s_h2_req_resp" % d)) + _lat_list(data.get("lud_self_%s_h2_req_resp" % d))
            if lst:
                out["%s_loaded_latency_ms" % d] = round(median(lst), 1)
        for k in ("dl_flows", "ul_flows"):
            val = _num(data.get(k))
            out[k] = int(val) if val is not None else None
        out["interface"] = data.get("interface_name")
        out["endpoint"] = data.get("test_endpoint")
        out["os_version"] = data.get("os_version")
        if data.get("error_code") or data.get("error_domain"):
            out["error"] = "%s %s" % (data.get("error_domain", ""), data.get("error_code", ""))
        out["raw_keys"] = sorted(data.keys())
        return out
    # --- текстовый формат
    if not s:
        out["error"] = "пустой вывод"
        return out
    out["format"] = "text"
    m = re.search(r"(?:Downlink|Download) capacity:\s*([\d.]+)\s*([MGK]bps)", s, re.I)
    if m:
        out["dl_mbps"] = _to_mbps(float(m.group(1)), m.group(2))
    m = re.search(r"(?:Uplink|Upload) capacity:\s*([\d.]+)\s*([MGK]bps)", s, re.I)
    if m:
        out["ul_mbps"] = _to_mbps(float(m.group(1)), m.group(2))
    m = re.search(r"Responsiveness:\s*(\w+)\s*\((?:([\d.]+)\s*milliseconds\s*\|\s*)?([\d.]+)\s*RPM\)", s, re.I)
    if m:
        out["rating"] = m.group(1)
        out["rpm"] = int(round(float(m.group(3))))
        if m.group(2):
            out["loaded_latency_ms"] = round(float(m.group(2)), 1)
        else:
            out["loaded_latency_ms"] = round(60000.0 / out["rpm"], 1) if out["rpm"] else None
    for direction, key in (("Downlink", "dl_rpm"), ("Uplink", "ul_rpm")):
        m = re.search(direction + r" Responsiveness:\s*\w+\s*\((?:[\d.]+\s*milliseconds\s*\|\s*)?([\d.]+)\s*RPM\)", s, re.I)
        if m:
            out[key] = int(round(float(m.group(1))))
    m = re.search(r"Idle Latency:\s*([\d.]+)\s*milliseconds", s, re.I)
    if m:
        out["idle_latency_ms"] = round(float(m.group(1)), 1)
        out["base_rtt_ms"] = out["idle_latency_ms"]
    m = re.search(r"(?:Download|Downlink) flows:\s*(\d+)", s, re.I)
    if m:
        out["dl_flows"] = int(m.group(1))
    m = re.search(r"(?:Upload|Uplink) flows:\s*(\d+)", s, re.I)
    if m:
        out["ul_flows"] = int(m.group(1))
    m = re.search(r"Interface:\s*(\S+)", s)
    if m:
        out["interface"] = m.group(1)
    if out["dl_mbps"] is None and out["ul_mbps"] is None:
        out["error"] = s.splitlines()[-1][:200]
    return out


def _to_mbps(value: float, unit: str) -> float:
    unit = unit.lower()
    if unit.startswith("g"):
        return round(value * 1000, 2)
    if unit.startswith("k"):
        return round(value / 1000, 3)
    return round(value, 2)


# ----------------------------------------------------------------------------- прочее

def parse_kv_lines(text: str, sep: str = "=") -> Dict[str, str]:
    """Cloudflare /cdn-cgi/trace и подобные «ключ=значение»."""
    out = {}
    for line in (text or "").splitlines():
        if sep in line:
            k, v = line.split(sep, 1)
            out[k.strip()] = v.strip()
    return out


def parse_server_timing(value: str) -> Dict[str, Any]:
    """Заголовок Server-Timing Cloudflare: cfL4;desc="?proto=TCP&rtt=9822&min_rtt=..." → словарь.

    rtt/min_rtt даны в микросекундах — это задержка TCP глазами сервера.
    """
    out: Dict[str, Any] = {}
    for part in (value or "").split(","):
        part = part.strip()
        name = part.split(";", 1)[0].strip()
        m = re.search(r'dur=([\d.]+)', part)
        if m:
            out[name + "_dur"] = float(m.group(1))
        m = re.search(r'desc="\??([^"]*)"', part)
        if m and "=" in m.group(1):
            for kv in m.group(1).split("&"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    try:
                        out[k] = float(v) if re.match(r"^-?[\d.]+$", v) else v
                    except ValueError:
                        out[k] = v
    return out


def parse_sw_vers(text: str) -> Dict[str, str]:
    return parse_kv_lines(text, ":")

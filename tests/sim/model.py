"""Модель задержек для симуляции (используется фальшивым ping и подменёнными TCP-замерами).

Базовые RTT — реальные цифры, измеренные при проверке целей с пробы в Киеве
(tools/verification.json). Под нагрузкой (состояние пишет mock Cloudflare в файл)
добавляется «bufferbloat», чтобы было видно, как растёт пинг игр.
"""
import hashlib
import json
import os
import random
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
VERIF = os.path.join(ROOT, "tools", "verification.json")
STATE = os.environ.get("NETCHECK_SIM_STATE", "/tmp/netcheck-sim-state.json")
NET = os.environ.get("NETCHECK_SIM_NET", "")

GATEWAY = "192.168.1.1"
FIXED = {GATEWAY: 2.2, "1.1.1.1": 9.0, "8.8.8.8": 12.5, "9.9.9.9": 24.0, "127.0.0.1": 0.1}
BLOAT_DOWN = float(os.environ.get("NETCHECK_SIM_BLOAT_DOWN", "85"))   # мс к задержке при скачивании
BLOAT_UP = float(os.environ.get("NETCHECK_SIM_BLOAT_UP", "32"))     # мс при загрузке

_verif = None


def _load():
    global _verif
    if _verif is None:
        try:
            with open(VERIF, encoding="utf-8") as f:
                _verif = json.load(f)
        except (OSError, ValueError):
            _verif = {"dns": {}, "measure": {}}
    return _verif


def net():
    """Связь в симуляции: "" — всё работает, "offline" — роутер есть, интернета нет, "nowifi" — Wi-Fi выключен.
    Меняется на ходу: слово записывают в файл из NETCHECK_SIM_NET, а чтобы связь вернулась, файл удаляют."""
    try:
        with open(NET, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def reachable(ip):
    state = net()
    return ip == "127.0.0.1" or not state or (state == "offline" and ip == GATEWAY)


def resolve(host):
    if all(c.isdigit() or c == "." for c in host):
        return host
    d = _load()["dns"].get(host)
    if d and d.get("ips"):
        return d["ips"][0]
    hsh = int(hashlib.md5(host.encode()).hexdigest()[:6], 16)
    return "10.%d.%d.%d" % ((hsh >> 16) & 255, (hsh >> 8) & 255, hsh & 255 or 1)


def _host_for_ip(ip):
    for host, d in _load()["dns"].items():
        if ip in (d.get("ips") or []):
            return host
    return ip


def base_rtt(host_or_ip, method="icmp", port=None):
    """→ (rtt мс или None если узел «не отвечает»)."""
    if host_or_ip in FIXED:
        return FIXED[host_or_ip]
    v = _load()
    keys = []
    host = host_or_ip if not all(c.isdigit() or c == "." for c in host_or_ip) else _host_for_ip(host_or_ip)
    if method == "icmp":
        keys = ["icmp|" + host_or_ip, "icmp|" + host]
    else:
        keys = ["tcp%s|%s" % (port, host_or_ip), "tcp%s|%s" % (port, host)]
    for k in keys:
        m = v["measure"].get(k)
        if m:
            return m.get("avg") if m.get("rcv") else None
    # не измеряли: детерминированная «правдоподобная» задержка
    hsh = int(hashlib.md5(host_or_ip.encode()).hexdigest()[:4], 16)
    return 30.0 + hsh % 150


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            st = json.load(f)
        if time.time() - st.get("t", 0) > 30:
            return {"down": 0, "up": 0}
        return st
    except (OSError, ValueError):
        return {"down": 0, "up": 0}


def sample(host_or_ip, method="icmp", port=None):
    """Один замер: RTT с джиттером и нагрузкой; None — потеря."""
    if not reachable(host_or_ip):
        return None
    b = base_rtt(host_or_ip, method, port)
    if b is None:
        return None
    st = load_state()
    extra = 0.0
    if st.get("down"):
        extra += BLOAT_DOWN * random.uniform(0.75, 1.25) * (0.15 if host_or_ip == GATEWAY else 1.0)
    if st.get("up"):
        extra += BLOAT_UP * random.uniform(0.7, 1.3) * (0.15 if host_or_ip == GATEWAY else 1.0)
    if random.random() < (0.012 if extra else 0.002):
        return None
    jitter = random.gauss(0, max(0.3, b * 0.04))
    return max(0.2, b + extra + jitter)

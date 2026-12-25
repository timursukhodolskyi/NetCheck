#!/usr/bin/env python3
"""Запуск NetPulse в режиме симуляции «как на Mac» — для разработки и проверки интерфейса без сети.

  python3 tests/sim/run_sim.py --port 8770 --token dev

Что подменяется (только в этом процессе; приложение в .app об этом не знает):
  * PATH: фальшивые ping, traceroute, networkQuality, system_profiler, route, scutil... (tests/sim/fakebin);
  * NETCHECK_PLATFORM=darwin — идут macOS-ветки кода;
  * сервер скорости — локальный mock Cloudflare (с шейпингом и bufferbloat);
  * показатели Mac — придуманные числа от fake_sensors.py;
  * DNS, TCP- и MC-замеры — модель задержек на основе реальных замеров из tools/verification.json.
Данные (история, настройки) — во временной папке, если не задан NETCHECK_DATA_DIR.

Обрыв связи на ходу: echo offline > <папка данных>/sim-net (роутер есть, интернета нет), echo nowifi > … (Wi-Fi выключен),
rm …/sim-net — связь вернулась.
"""
import os
import random
import socket
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))

os.environ["PATH"] = os.path.join(HERE, "fakebin") + os.pathsep + os.environ.get("PATH", "")
os.environ["NETCHECK_PLATFORM"] = "darwin"
os.environ.setdefault("NETCHECK_SIM_STATE", os.path.join(tempfile.gettempdir(), "netcheck-sim-%d.json" % os.getpid()))
if "NETCHECK_DATA_DIR" not in os.environ:
    os.environ["NETCHECK_DATA_DIR"] = tempfile.mkdtemp(prefix="netcheck-sim-data-")
os.environ.setdefault("NETCHECK_SIM_NET", os.path.join(os.environ["NETCHECK_DATA_DIR"], "sim-net"))
os.environ.setdefault("NETCHECK_LOG_DIR", os.path.join(os.environ["NETCHECK_DATA_DIR"], "logs"))
os.environ.setdefault("NETCHECK_SENSORS", os.path.join(HERE, "fake_sensors.py"))
os.environ.setdefault("NETCHECK_OLD_DATA_DIR", os.path.join(os.environ["NETCHECK_DATA_DIR"], "no-old-data"))
down = float(os.environ.setdefault("NETCHECK_SIM_DOWN", "95"))
up = float(os.environ.setdefault("NETCHECK_SIM_UP", "22"))

import model  # noqa: E402
import mock_cloudflare  # noqa: E402
from netcheck import main as nc_main, probes, speed  # noqa: E402

# Симуляция не ходит в интернет: и за обновлениями тоже
from netcheck import server as nc_server  # noqa: E402
nc_server.updater_loop = nc_main.updater_loop = lambda app: None
srv, mock = mock_cloudflare.start(down, up)
speed.CF.update({"host": "127.0.0.1", "port": srv.server_address[1], "tls": False})
from netcheck import ookla  # noqa: E402
ookla.OOKLA["list_url"] = "http://127.0.0.1:%d/api/js/servers?limit=%%(limit)d" % srv.server_address[1]
ookla.OOKLA["allow_private"] = True
from netcheck import compare  # noqa: E402
compare.MIRRORS[:] = [{"id": "sim-dc", "name": "Sim DC · Франкфурт", "cc": "DE", "host": "127.0.0.1",
                       "port": srv.server_address[1], "tls": False, "path": "/file.bin"}]


def cut(ip):
    """Адрес сейчас недоступен. Сервер скорости в симуляции стоит на этом же компьютере, но считается интернетом."""
    return bool(model.net()) if ip == "127.0.0.1" else not model.reachable(ip)


_connect = socket.create_connection


def sim_connect(address, *args, **kwargs):
    if address[1] == srv.server_address[1] and model.net():
        raise socket.gaierror(8, "nodename nor servname provided, or not known")
    return _connect(address, *args, **kwargs)


socket.create_connection = sim_connect


def sim_resolve(host, timeout=4.0):
    if model.net():
        return [], 5.0, "DNS: Unknown host"
    if host in ("127.0.0.1", "localhost"):  # «серверы Speedtest» — тот же mock
        return ["127.0.0.1"], 0.1, None
    if host.endswith(".invalid"):
        return [], 2.0, "DNS: Unknown host"
    return [model.resolve(host)], random.uniform(1, 4), None


def sim_tcp(ip, port, timeout=2.0):
    if cut(ip):
        if model.net() == "offline":
            time.sleep(timeout)
            return None, "timeout"
        return None, "No route to host"
    if ip == "127.0.0.1":
        ms = mock.base_ms + random.uniform(0, 3) + (11 if port % 2 else 0)
        time.sleep(ms / 1000.0)
        return ms, None
    if ":" in ip:  # IPv6 — в симуляции у «провайдера» его нет
        time.sleep(min(timeout, 0.3))
        return None, "timeout"
    r = model.sample(ip, "tcp", port)
    if r is None:
        time.sleep(min(timeout, 0.5))
        return None, "timeout"
    time.sleep(r / 1000.0)
    return r, None


def sim_mc_once(host, port, ip, timeout=4.0):
    if cut(ip):
        raise OSError(65, "No route to host")
    edge = model.sample(ip, "tcp", port) or 14.0
    pong = 118.0 + random.gauss(0, 3) + (model.BLOAT_DOWN if model.load_state().get("down") else 0)
    time.sleep((edge + pong) / 1000.0)
    return {"connect_ms": edge, "status_ms": pong + 4, "pong_ms": pong, "players": 31234, "version": "Requires MC 1.8 / 1.21"}


DNS_MODEL = {"192.168.1.1": (19.0, 64.0), "1.1.1.1": (9.5, 28.0), "8.8.8.8": (12.8, 35.0), "9.9.9.9": (24.5, 49.0)}


def sim_dns(server, name, qtype=1, timeout=2.0):
    if cut(server):
        time.sleep(min(timeout, 0.5))
        return {"ms": None, "rcode": None, "answers": [], "error": "timeout"}
    warm, cold = DNS_MODEL.get(server, (30.0, 80.0))
    if "origin.asn.cymru.com" in name or name.startswith("AS"):
        return {"ms": warm, "rcode": "NOERROR", "answers": ["64500 | 203.0.113.0/24 | DE | ripencc"], "error": None}
    is_cold = name.endswith(".example.com") or name.endswith(".invalid")
    ms = (cold if is_cold else warm) * random.uniform(0.85, 1.2)
    time.sleep(ms / 1000.0)
    if name.endswith(".invalid") or is_cold:
        return {"ms": round(ms, 2), "rcode": "NXDOMAIN", "answers": [], "error": None}
    return {"ms": round(ms, 2), "rcode": "NOERROR", "answers": ["142.250.0.1"], "error": None}


probes.resolve = sim_resolve
probes.tcp_rtt_once = sim_tcp
probes.mc_ping_once = sim_mc_once
probes.dns_query = sim_dns
# «Телефон» в симуляции — другой браузер на этом же компьютере: доступ слушает только 127.0.0.1
from netcheck import lan  # noqa: E402
lan.Lan.__init__.__defaults__ = (lambda: (lan.Address("en0", "127.0.0.1", "255.0.0.0"), ""), lambda address, salt: "sim-network")
print("Симуляция: mock Cloudflare на 127.0.0.1:%d (%.0f/%.0f Мбит/с), данные: %s" % (
    srv.server_address[1], down, up, os.environ["NETCHECK_DATA_DIR"]), flush=True)
sys.exit(nc_main.main(sys.argv[1:]))

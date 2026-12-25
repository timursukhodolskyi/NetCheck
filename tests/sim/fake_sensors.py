"""Поддельная программа датчиков: тот же разговор строками JSON, что и у app/sensors, но числа придуманы.

Нужна для тестов и для снимков экрана: в ней нет ни одного настоящего имени, адреса или программы.
Через переменные окружения можно изобразить неполадки:
  FAKE_LOG=файл            записывать каждый запрос (время, операция, что просили)
  FAKE_DIE_AFTER=5         завершиться после пятого запроса
  FAKE_HANG=sample         не отвечать на эту операцию
  FAKE_MISSING=1           Mac без батареи, видеокарты и датчиков температуры
"""
import json
import math
import os
import sys
import threading
import time

LOG = os.environ.get("FAKE_LOG")
DIE = int(os.environ.get("FAKE_DIE_AFTER") or 0)
HANG = os.environ.get("FAKE_HANG")
MISSING = bool(os.environ.get("FAKE_MISSING"))
GB = 1024 ** 3
BOOT = time.time() - 3 * 86400 - 5 * 3600

APPS = [  # имя, путь, пояснение, процессы, доли: процессор, память ГБ, видеокарта, диск, сеть
    ("Браузер", "/Applications/Browser.app/Contents/MacOS/Browser", None, 14, 38, 1.9, 6, 2.1e5, 1.4e6),
    ("WindowServer", "/System/Library/PrivateFrameworks/SkyLight.framework/Resources/WindowServer", "рисует окна на экране", 1, 14, .42, 11, None, 0),
    ("Музыка", "/System/Applications/Music.app/Contents/MacOS/Music", None, 2, 6, .31, .4, 6.0e4, 1.6e5),
    ("Редактор", "/Applications/Editor.app/Contents/MacOS/Editor", None, 9, 21, 1.2, 1.5, 9.0e5, 2.1e3),
    ("kernel_task", "kernel_task", "ядро macOS", 1, 8, .05, 0, None, 0),
    ("Почта", "/System/Applications/Mail.app/Contents/MacOS/Mail", None, 3, 1.2, .28, 0, 1.2e4, 3.0e3),
    ("Игра", "/Applications/Game.app/Contents/MacOS/Game", None, 2, 74, 2.4, 41, 3.0e5, 9.0e4),
    ("mds_stores", "/System/Library/Frameworks/CoreServices.framework/mds_stores", "поиск Spotlight", 1, 3.1, .09, 0, 4.2e6, 0),
    ("Терминал", "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal", None, 4, .9, .12, .2, 0, 0),
    ("bluetoothd", "/usr/sbin/bluetoothd", "Bluetooth", 1, .6, .02, 0, None, 0),
    ("coreaudiod", "/usr/sbin/coreaudiod", "звук", 1, 2.2, .03, 0, None, 0),
    ("mDNSResponder", "/usr/sbin/mDNSResponder", "ищет адреса сайтов и устройств", 1, .3, .01, 0, None, 1.5e3),
]

requests = 0
apps_seen = 0.0
out_lock = threading.Lock()


def wave(t, period, low, high, shift=0.0):
    return low + (high - low) * (0.5 + 0.34 * math.sin(2 * math.pi * t / period + shift) + 0.16 * math.sin(2 * math.pi * t / (period * 0.37) + shift * 3))


def net():
    """Связь в симуляции: пусто, offline или nowifi (см. model.py)."""
    try:
        with open(os.environ.get("NETCHECK_SIM_NET", ""), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def sample(groups, t):
    s = {"t": t, "at": time.time()}
    total = 16 * GB
    if "cpu" in groups:
        cores = [round(wave(t, 23 + 5 * i, 4, 96 - 7 * i, i), 1) for i in range(8)]
        s.update(cpu_user=round(wave(t, 41, 8, 46), 2), cpu_system=round(wave(t, 29, 3, 14, 1), 2), cores=cores, loads=[2.4, 2.1, 1.9])
    if "gpu" in groups:
        s.update(gpu=None if MISSING else round(wave(t, 37, 4, 58, 2), 1), gpu_mem=int(1.3 * GB))
    if "memory" in groups:
        s.update(mem_total=total, mem_app=int(wave(t, 300, 6.1, 7.4) * GB), mem_wired=int(1.9 * GB), mem_compressed=int(1.4 * GB),
                 mem_squeezed=int(3.6 * GB), mem_cached=int(3.2 * GB), swap=int(.4 * GB), pressure=1)
    if "disk" in groups:
        s.update(disk_read=max(0, wave(t, 17, -4e6, 2.6e7)), disk_write=max(0, wave(t, 13, -2e6, 1.4e7, 2)), disk_reads=212.0, disk_writes=98.0)
    if "space" in groups:
        s.update(disk_total=494384795648, disk_free=187200000000)
    if "network" in groups:
        s.update(links={"en0": [int(4e9 + t * 2.4e6 + 9e6 * math.sin(t / 9)), int(9e8 + t * 3.1e5 + 1.2e6 * math.sin(t / 7))]}, links_t=t, links_exact=True)
    if "temp" in groups:
        s.update(t_cpu=None if MISSING else round(wave(t, 90, 44, 63), 1), t_gpu=None if MISSING else round(wave(t, 80, 41, 58, 1), 1),
                 t_max=None if MISSING else 71.2, t_ssd=None if MISSING else 38.0, t_battery=None if MISSING else 31.0, thermal=0)
    if "watts" in groups:
        s.update(watts=None if MISSING else round(wave(t, 47, 5.2, 17), 2))
    if "battery" in groups:
        s.update(battery=None if MISSING else {"percent": 82, "charging": False, "plugged": False, "minutes": 344, "cycles": 87, "health": 96})
    if "tasks" in groups:
        s.update(tasks=512, threads=2984)
    if "fans" in groups:
        s.update(fans=[])
    if "perf" in groups:
        s.update(e_mhz=round(wave(t, 31, 1100, 2700)), p_mhz=round(wave(t, 27, 1500, 4000)), gpu_mhz=round(wave(t, 25, 400, 1380)), gpu_watts=round(wave(t, 25, .1, 4), 2))
    return s


def apps(network, t):
    global apps_seen
    rated, apps_seen = t - apps_seen < 20, t
    rows = []
    for i, (name, path, note, count, cpu, mem, gpu, disk, net) in enumerate(APPS):
        pid, k = 400 + i * 40, wave(t, 19 + i * 3, .5, 1.5, i)
        whole = {"cpu": round(cpu * k, 2) if rated else 0, "memory": int(mem * GB), "gpu": None if MISSING else round(gpu * k, 2) if rated else None,
                 "disk": round(disk * k) if disk is not None and rated else None, "network": round(net * k) if network and rated else None}
        members = [{"id": pid + n, "path": path, "name": path.split("/")[-1] + (" Helper" if n else ""),
                    **{key: None if v is None else round(v / count, 2) for key, v in whole.items()}} for n in range(count)]
        rows.append(dict(whole, id=pid, path=path, name=name, note=note, members=members))
    return {"apps": rows, "rated": rated, "complete": rated, "t": t}


def details(parts):
    all_parts = {
        "smart": {"wear": 4, "read": 61.4e12, "written": 38.2e12, "hours": 2140, "cycles": 310, "warning": False},
        "volumes": [{"id": "/", "name": "Macintosh HD", "total": 494384795648, "free": 187200000000, "external": False},
                    {"id": "/Volumes/Backup", "name": "Резервная копия", "total": 1000204886016, "free": 412000000000, "external": True}],
        "link": {"device": "en0", "address": "192.0.2.24", "router": "192.0.2.1", "vpn": False, "name": "Wi-Fi", "signal": -52, "noise": -92,
                 "rate": 1200.0, "channel": 48, "band": 5},
        "health": 96,
    }
    if net() == "nowifi":
        all_parts["link"] = None
    return {k: v for k, v in all_parts.items() if k in parts}


def icon(path):
    import struct
    import zlib
    if ".app/" not in path:
        return None
    hue = sum(map(ord, path)) % 6
    r, g, b = [(37, 125, 224), (244, 114, 48), (0, 184, 148), (242, 166, 0), (106, 76, 226), (236, 70, 71)][hue]
    side, rows = 40, []
    for y in range(side):
        row = bytearray([0])
        for x in range(side):
            dx, dy = max(0, abs(x - 19.5) - 9), max(0, abs(y - 19.5) - 9)
            row += bytes((r, g, b, 255 if dx * dx + dy * dy <= 81 else 0))
        rows.append(bytes(row))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    import base64
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")
    return base64.b64encode(png).decode()


def answer(r):
    op, t = r.get("op"), time.monotonic() + 1000
    if op == "hello":
        return {"version": "3.0.0", "locked": True, "model": "MacBook Pro (14 дюймов)", "chip": "Apple M3", "system": "macOS 27.0", "memory": 16 * GB,
                "booted": BOOT, "gpu": "Apple M3", "gpu_cores": 10, "cores": 8, "efficiency": [0, 1, 2, 3]}
    if op == "reset":
        return {}
    if op == "sample":
        return sample(r.get("groups") or [], t)
    if op == "apps":
        return apps(bool(r.get("network")), t)
    if op == "details":
        return details(r.get("parts") or [])
    if op == "icon":
        return {"png": icon(r.get("path") or "")}
    raise ValueError("неизвестный запрос")


def send(obj):
    with out_lock:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def main():
    global requests
    for line in sys.stdin:
        r = json.loads(line)
        requests += 1
        if LOG:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": time.monotonic(), "op": r["op"], "groups": r.get("groups"), "network": r.get("network"), "parts": r.get("parts")}) + "\n")
        if DIE and requests > DIE:
            os._exit(1)
        if HANG == r["op"]:
            continue
        try:
            send({"id": r["id"], "ok": True, "data": answer(r)})
        except ValueError as e:
            send({"id": r["id"], "ok": False, "error": str(e)})


if __name__ == "__main__":
    main()

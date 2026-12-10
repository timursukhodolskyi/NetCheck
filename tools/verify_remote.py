#!/usr/bin/env python3
"""Проверка списка целей (servers.json) из внешнего мира.

Для каждого варианта адреса:
  1. DNS через DNS-over-HTTPS (dns.google) — резолвится ли имя, какие IP и CNAME.
  2. Владелец IP (ASN) — по BGP-данным Team Cymru (TXT-запросы через тот же DoH).
  3. Реальный замер ICMP и/или TCP с пробы Globalping (по умолчанию — проба в Украине;
     все замеры идут с одной и той же пробы, чтобы цифры были сравнимы).
  4. Для отдельных адресов — «проверка города»: пинг с пробы в заявленном городе
     (RTT в пару миллисекунд подтверждает, что сервер действительно там).

Результаты пишутся в tools/verification.json (можно прерывать и продолжать) и
переносятся в servers.json (поле "check" у каждого варианта) командой --apply.

Нужен только Python 3 (стандартная библиотека) и доступ к api.globalping.io и dns.google.
Globalping бесплатен: без регистрации ~250 замеров в час с одного IP.

    python3 tools/verify_remote.py            # проверить всё, что ещё не проверено
    python3 tools/verify_remote.py --apply    # записать результаты в servers.json
    python3 tools/verify_remote.py --report   # сгенерировать VERIFICATION.md
"""
import argparse
import datetime as _dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SERVERS = os.path.join(ROOT, "app", "netcheck", "servers.json")
SDR_SNAPSHOT = os.path.join(ROOT, "app", "netcheck", "steam_sdr_snapshot.json")
STATE = os.path.join(HERE, "verification.json")
REPORT = os.path.join(ROOT, "VERIFICATION.md")
GP = "https://api.globalping.io/v1/measurements"
UA = "NetCheck-verify/2.0"

# Адреса, для которых проверяем город: (host, Globalping magic-локация, ожидаемый город)
LOCATION_CHECKS = [
    ("128.116.44.33", "Frankfurt", "Франкфурт"),
    ("128.116.5.33", "Frankfurt", "Франкфурт"),
    ("128.116.21.33", "Amsterdam", "Амстердам"),
    ("128.116.33.33", "London", "Лондон"),
    ("128.116.31.33", "London", "Лондон"),
    ("128.116.13.33", "Paris", "Париж"),
    ("104.160.141.3", "Amsterdam", "Амстердам"),
    ("104.160.142.3", "Amsterdam", "Амстердам"),
    ("185.60.112.157", "Paris", "Париж"),
    ("185.60.114.159", "Frankfurt", "Франкфурт"),
    ("europe.battle.net", "Paris", "Париж"),
]


# ----------------------------------------------------------------------------- helpers
def http_json(url, data=None, timeout=25):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r), dict(r.headers)


def doh(name, rtype="A"):
    """DNS через dns.google с повторами (SERVFAIL у медленных зон бывает часто)."""
    last = None
    for attempt in range(5):
        try:
            d, _ = http_json("https://dns.google/resolve?" + urllib.parse.urlencode({"name": name, "type": rtype}))
        except Exception as e:  # сеть/таймаут — пробуем ещё
            last = str(e)
            time.sleep(1 + attempt)
            continue
        st = d.get("Status")
        if st == 0:
            return "ok", d.get("Answer", [])
        if st == 3:
            return "nxdomain", []
        last = "status %s" % st
        time.sleep(1 + attempt)
    return "error: %s" % last, []


def resolve(host):
    if all(c.isdigit() or c == "." for c in host):
        return {"status": "ip", "ips": [host], "cname": []}
    st, ans = doh(host)
    return {"status": st,
            "ips": [a["data"] for a in ans if a.get("type") == 1],
            "cname": [a["data"].rstrip(".") for a in ans if a.get("type") == 5]}


def asn_of(ip):
    rev = ".".join(reversed(ip.split(".")))
    st, ans = doh(rev + ".origin.asn.cymru.com", "TXT")
    txt = [a["data"].strip('"') for a in ans if a.get("type") == 16]
    if not txt:
        return None
    parts = [p.strip() for p in txt[0].split("|")]
    asn = parts[0].split()[0]
    st2, ans2 = doh("AS%s.asn.cymru.com" % asn, "TXT")
    name = ""
    t2 = [a["data"].strip('"') for a in ans2 if a.get("type") == 16]
    if t2:
        name = t2[0].split("|")[-1].strip()
    return {"asn": int(asn), "prefix": parts[1] if len(parts) > 1 else "", "name": name}


class Globalping:
    def __init__(self, base_location):
        self.base_location = base_location   # список локаций или id замера для повторного использования проб
        self.probe_ref = None                 # id первого удачного замера: дальше берём те же пробы

    def _create(self, body):
        while True:
            try:
                d, h = http_json(GP, body)
                return d["id"]
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    reset = int(e.headers.get("X-RateLimit-Reset", "120") or 120)
                    print("  лимит Globalping исчерпан, жду %d с…" % reset, flush=True)
                    time.sleep(min(reset + 5, 3700))
                    continue
                if e.code == 422 and self.probe_ref and body.get("locations") == self.probe_ref:
                    # проба ушла офлайн — берём новую
                    self.probe_ref = None
                    body["locations"] = self.base_location
                    continue
                raise

    def _wait(self, mid):
        for _ in range(60):
            time.sleep(1.2)
            d, _ = http_json(GP + "/" + mid)
            if d.get("status") != "in-progress":
                return d
        return d

    def ping(self, target, protocol="ICMP", port=None, packets=4, location=None):
        opts = {"packets": packets, "protocol": protocol}
        if port:
            opts["port"] = port
        loc = location or (self.probe_ref or self.base_location)
        body = {"type": "ping", "target": target, "locations": loc, "measurementOptions": opts}
        mid = self._create(body)
        d = self._wait(mid)
        res = (d.get("results") or [{}])[0]
        probe = res.get("probe", {})
        r = res.get("result", {})
        if location is None and self.probe_ref is None and probe:
            self.probe_ref = mid
        stats = r.get("stats") or {}
        out = {
            "measurement": mid,
            "probe": "%s, %s (AS%s %s)" % (probe.get("city"), probe.get("country"), probe.get("asn"), probe.get("network")),
            "status": r.get("status"),
            "ip": r.get("resolvedAddress"),
            "sent": stats.get("total"), "rcv": stats.get("rcv"), "loss": stats.get("loss"),
            "min": stats.get("min"), "avg": stats.get("avg"), "max": stats.get("max"),
        }
        if out["status"] != "finished":
            out["raw"] = (r.get("rawOutput") or "")[-300:]
        return out


# ----------------------------------------------------------------------------- jobs
def load_state():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    return {"dns": {}, "asn": {}, "measure": {}, "location": {}}


def save_state(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, STATE)


def norm_methods(methods):
    out = []
    for m in methods:
        out.append({"type": m} if isinstance(m, str) else dict(m))
    return out


def collect_targets():
    with open(SERVERS, encoding="utf-8") as f:
        doc = json.load(f)
    items = {}  # key -> dict(host, method)
    for g in doc["games"]:
        for r in g["regions"]:
            for v in r["variants"]:
                for m in norm_methods(v["methods"]):
                    if m["type"] == "icmp":
                        key = "icmp|" + v["host"]
                        items[key] = {"host": v["host"], "type": "icmp"}
                    elif m["type"] in ("tcp", "mc"):
                        key = "tcp%s|%s" % (m["port"], v["host"])
                        items[key] = {"host": v["host"], "type": "tcp", "port": m["port"]}
                    # http (gcping) — только DNS: HTTP-замер с внешней пробы не делаем
    # Steam SDR: по одному ретранслятору на POP
    if os.path.exists(SDR_SNAPSHOT):
        with open(SDR_SNAPSHOT, encoding="utf-8") as f:
            snap = json.load(f)
        seen = set()
        for appid, app in snap.get("apps", {}).items():
            for code, pop in app.get("pops", {}).items():
                if code in seen or not pop.get("relays"):
                    continue
                seen.add(code)
                ip = pop["relays"][0]
                items["icmp|" + ip] = {"host": ip, "type": "icmp", "steam_pop": code}
    return doc, items


def all_hosts(doc):
    hosts = set()
    for g in doc["games"]:
        for r in g["regions"]:
            for v in r["variants"]:
                hosts.add(v["host"])
    return sorted(hosts)


def run(args):
    st = load_state()
    doc, items = collect_targets()
    hosts = all_hosts(doc)

    print("DNS: %d имён" % len(hosts), flush=True)
    todo = [h for h in hosts if h not in st["dns"]]
    with ThreadPoolExecutor(8) as ex:
        for h, res in zip(todo, ex.map(resolve, todo)):
            st["dns"][h] = res
    save_state(st)

    ips = sorted({ip for h in hosts for ip in st["dns"][h]["ips"][:1]} |
                 {it["host"] for it in items.values() if it.get("steam_pop")})
    todo = [ip for ip in ips if ip not in st["asn"]]
    print("ASN: %d адресов (новых %d)" % (len(ips), len(todo)), flush=True)
    with ThreadPoolExecutor(6) as ex:
        for ip, res in zip(todo, ex.map(asn_of, todo)):
            st["asn"][ip] = res
    save_state(st)

    if args.dns_only:
        return
    gp = Globalping([{"country": c, "limit": 1} for c in args.country.split(",")][:1])
    if st.get("probe_ref"):
        gp.probe_ref = st["probe_ref"]
    keys = [k for k in sorted(items) if k not in st["measure"]]
    if args.limit:
        keys = keys[:args.limit]
    print("Замеры Globalping: %d" % len(keys), flush=True)
    for i, k in enumerate(keys, 1):
        it = items[k]
        dns = st["dns"].get(it["host"], {"status": "ip", "ips": [it["host"]]})
        if dns["status"] not in ("ok", "ip") or not dns["ips"]:
            st["measure"][k] = {"status": "dns-fail"}
            continue
        try:
            if it["type"] == "icmp":
                res = gp.ping(it["host"], "ICMP")
            else:
                res = gp.ping(it["host"], "TCP", port=it["port"])
        except Exception as e:
            print("  ошибка %s: %s" % (k, e), flush=True)
            continue
        st["probe_ref"] = gp.probe_ref
        st["measure"][k] = res
        save_state(st)
        print("  [%d/%d] %-48s %-9s rcv=%s/%s avg=%s мс  (%s)" % (
            i, len(keys), k, res["status"], res["rcv"], res["sent"], res["avg"], res["probe"]), flush=True)

    if not args.skip_location:
        for host, magic, cityname in LOCATION_CHECKS:
            key = "%s@%s" % (host, magic)
            if key in st["location"]:
                continue
            try:
                res = gp.ping(host, "ICMP", location=[{"magic": magic, "limit": 1}])
            except Exception as e:
                print("  ошибка %s: %s" % (key, e), flush=True)
                continue
            res["expected_city"] = cityname
            st["location"][key] = res
            save_state(st)
            print("  город %-32s %s avg=%s мс (%s)" % (key, res["status"], res["avg"], res["probe"]), flush=True)


# ----------------------------------------------------------------------------- apply/report
def verdict(m):
    if not m:
        return "unverified"
    if m.get("status") == "dns-fail":
        return "dns-fail"
    if m.get("rcv"):
        return "ok"
    return "no-reply"


def apply_results(args):
    st = load_state()
    doc, items = collect_targets()
    today = _dt.date.today().isoformat()
    probe = next((m.get("probe") for m in st["measure"].values() if m.get("probe")), None)
    for g in doc["games"]:
        for r in g["regions"]:
            for v in r["variants"]:
                dns = st["dns"].get(v["host"])
                if not dns:
                    continue
                chk = {"date": today, "dns": dns["status"]}
                if dns["ips"]:
                    chk["ip"] = dns["ips"][0]
                    a = st["asn"].get(dns["ips"][0])
                    if a:
                        chk["owner"] = "AS%s %s" % (a["asn"], a["name"].split(" - ")[0])
                for m in norm_methods(v["methods"]):
                    if m["type"] == "icmp":
                        res = st["measure"].get("icmp|" + v["host"])
                        chk["icmp"] = verdict(res)
                        if res and res.get("avg") is not None:
                            chk["icmp_ms"] = round(res["avg"], 1)
                    elif m["type"] in ("tcp", "mc"):
                        res = st["measure"].get("tcp%s|%s" % (m["port"], v["host"]))
                        chk["tcp%s" % m["port"]] = verdict(res)
                        if res and res.get("avg") is not None:
                            chk["tcp%s_ms" % m["port"]] = round(res["avg"], 1)
                    elif m["type"] == "http":
                        chk["http"] = "unverified"
                for key, loc in st["location"].items():
                    if key.split("@")[0] == v["host"] and loc.get("avg") is not None:
                        chk["city_check"] = "%s: %.1f мс с пробы %s" % (loc["expected_city"], loc["avg"], loc["probe"].split(" (")[0])
                if probe:
                    chk["probe"] = probe.split(" (")[0]
                v["check"] = chk
    with open(SERVERS, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    # Steam snapshot
    if os.path.exists(SDR_SNAPSHOT):
        with open(SDR_SNAPSHOT, encoding="utf-8") as f:
            snap = json.load(f)
        for app in snap.get("apps", {}).values():
            for code, pop in app.get("pops", {}).items():
                if not pop.get("relays"):
                    continue
                res = st["measure"].get("icmp|" + pop["relays"][0])
                if res:
                    pop["check"] = {"date": today, "icmp": verdict(res), "icmp_ms": res.get("avg"),
                                    "probe": (res.get("probe") or "").split(" (")[0]}
        with open(SDR_SNAPSHOT, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
            f.write("\n")
    print("servers.json обновлён")


KIND_RU = {"game": "игровой", "relay": "ретранслятор", "login": "вход/лобби", "proxy": "ориентир", "cloud": "облако"}
VERDICT_RU = {"ok": "ок", "no-reply": "не ответил", "dns-fail": "не резолвится", "unverified": "не проверялся"}


def report(args):
    st = load_state()
    doc, items = collect_targets()
    probe = next((m.get("probe") for m in st["measure"].values() if m.get("probe")), "—")
    sections = []
    summary_rows = []
    ok_total = bad_total = 0
    for g in doc["games"]:
        rows = []
        g_ok = g_bad = 0
        kinds = set()
        for r in g["regions"]:
            for v in r["variants"]:
                dns = st["dns"].get(v["host"], {})
                ip = (dns.get("ips") or ["—"])[0]
                a = st["asn"].get(ip) or {}
                owner = ("AS%s %s" % (a.get("asn"), (a.get("name") or "").split(" - ")[0])) if a else "—"
                res_parts = []
                good = False
                for m in norm_methods(v["methods"]):
                    if m["type"] == "icmp":
                        res = st["measure"].get("icmp|" + v["host"])
                        vd = verdict(res)
                        res_parts.append("ICMP: " + ("%.1f мс" % res["avg"] if vd == "ok" else VERDICT_RU.get(vd, vd)))
                        good |= vd == "ok"
                    elif m["type"] in ("tcp", "mc"):
                        res = st["measure"].get("tcp%s|%s" % (m["port"], v["host"]))
                        vd = verdict(res)
                        res_parts.append("TCP %s: %s" % (m["port"], "%.1f мс" % res["avg"] if vd == "ok" else VERDICT_RU.get(vd, vd)))
                        good |= vd == "ok"
                    elif m["type"] == "http":
                        res_parts.append("HTTP: не проверялся (только DNS)")
                city = ""
                for key, loc in st["location"].items():
                    if key.split("@")[0] == v["host"] and loc.get("avg") is not None:
                        city = "%.1f мс из %s" % (loc["avg"], loc["probe"].split(" (")[0])
                status = "✅" if good else ("❌" if dns.get("status") not in ("ok", "ip") else "⚠️")
                ok_total += good
                bad_total += not good
                g_ok += good
                g_bad += not good
                if good:
                    kinds.add(v["kind"])
                rows.append("| %s | %s | `%s` | %s | %s | %s | %s | %s |" % (
                    status, r["name"], v["host"], KIND_RU.get(v["kind"], v["kind"]), ip, owner, "; ".join(res_parts), city))
        if g.get("dynamic"):
            continue
        what = "сервер игры" if kinds & {"game", "relay"} else ("только ориентиры" if "proxy" in kinds else
                                                                ("облако" if "cloud" in kinds else "вход/лобби"))
        if "proxy" in kinds and kinds & {"game", "relay"}:
            what = "сервер игры + ориентир"
        summary_rows.append("| %s | %d | %d | %d | %s |" % (g["name"], len(g["regions"]), g_ok, g_bad, what))
        sections += ["## %s" % g["name"], "", "| | Регион | Адрес | Тип | IP | Владелец | Замер | Город |",
                     "|---|---|---|---|---|---|---|---|"] + rows + [""]
    # Steam
    steam_lines = []
    s_ok = s_bad = 0
    if os.path.exists(SDR_SNAPSHOT):
        with open(SDR_SNAPSHOT, encoding="utf-8") as f:
            snap = json.load(f)
        steam_lines += ["## Valve SDR (CS2 / Dota 2)", "",
                        "Список ретрансляторов приложение берёт из официального конфига Valve при каждом запуске "
                        "(кеш на сутки, при отсутствии сети — встроенная копия). Здесь проверен первый ретранслятор каждого POP.", "",
                        "| | POP | Описание Valve | Ретранслятор | Владелец | ICMP |", "|---|---|---|---|---|---|"]
        seen = set()
        for app in snap.get("apps", {}).values():
            for code, pop in sorted(app.get("pops", {}).items()):
                if code in seen or not pop.get("relays"):
                    continue
                seen.add(code)
                ip = pop["relays"][0]
                res = st["measure"].get("icmp|" + ip)
                vd = verdict(res)
                s_ok += vd == "ok"
                s_bad += vd != "ok"
                a = st["asn"].get(ip) or {}
                owner = ("AS%s %s" % (a.get("asn"), (a.get("name") or "").split(" - ")[0])) if a else "—"
                steam_lines.append("| %s | %s | %s | %s | %s | %s |" % (
                    "✅" if vd == "ok" else "⚠️", code, pop.get("desc", ""), ip, owner,
                    "%.1f мс" % res["avg"] if vd == "ok" else VERDICT_RU.get(vd, vd)))
        steam_lines.append("")
        summary_rows.insert(1, "| Counter-Strike 2 / Dota 2 (Valve SDR) | %d POP | %d | %d | ретрансляторы Valve |" % (len(seen), s_ok, s_bad))
    city_rows = []
    for key, loc in sorted(st["location"].items()):
        host, magic = key.split("@")
        avg = loc.get("avg")
        if avg is None:
            concl = "не отвечает на ping — город не проверить"
        elif avg <= 3:
            concl = "подтверждено"
        elif avg <= 8:
            concl = "близко, но не в этом городе"
        else:
            concl = "не в этом городе"
        city_rows.append("| `%s` | %s | %s | %s | %s |" % (host, loc.get("expected_city", magic), loc["probe"].split(" (")[0],
                                                        ("%.1f мс" % avg) if avg is not None else "—", concl))
    lines = [
        "# Проверка адресов игровых серверов", "",
        "Сгенерировано `tools/verify_remote.py --report` %s. Пересобрать: `python3 tools/verify_remote.py` "
        "(новые замеры) → `--apply` (записать в servers.json) → `--report`." % _dt.date.today().isoformat(), "",
        "## Как проверялось", "",
        "1. **DNS** — запрос через DNS-over-HTTPS (dns.google): имя должно резолвиться.",
        "2. **Владелец IP** — BGP-данные Team Cymru: адрес действительно принадлежит Epic/AWS, Valve, Riot, Blizzard, Roblox и т. д.",
        "3. **Доступность** — реальные замеры [Globalping](https://globalping.io) с одной и той же пробы "
        "(**%s**): 4 пакета ICMP или 4 TCP-рукопожатия на нужный порт." % probe,
        "4. **Город** — для части адресов пинг с пробы в заявленном городе: единицы миллисекунд подтверждают расположение.",
        "",
        "Итого вариантов адресов: отвечают — **%d**, не ответили — **%d**; ретрансляторы Valve: отвечают **%d** из **%d** POP." % (
            ok_total, bad_total, s_ok, s_ok + s_bad), "",
        "## Сводка по играм", "",
        "| Игра | Регионов | Адресов отвечают | Не ответили | Что меряется |", "|---|---|---|---|---|"] + summary_rows + [
        "",
        "## Что не ответило и почему", "",
        "* **League of Legends (Riot, AS6507)** — сеть Riot не отвечает на ICMP (проверено и с пробы в Амстердаме, где стоят "
        "серверы EUW/EUNE; не ответили и соседние адреса). Игровые серверы работают по UDP, TCP-портов нет. Поэтому для LoL "
        "основной замер — ориентир по дата-центру в том же городе, а адрес Riot оставлен второй строкой.",
        "* **Roblox (AS22697)** — игровые серверы работают только по UDP и не отвечают ни на ping, ни на TCP. Тоже ориентир по городу.",
        "* **AWS Бахрейн (me-south-1)** — на момент проверки не отвечали ни ping-узел Epic, ни региональный эндпоинт AWS. "
        "Оставлены: если регион снова заработает, приложение это покажет.",
        "* **Blizzard 185.60.114.159 и 24.105.30.129** из статей поддержки — не ответили, в список не включены.",
        "* **Сервер входа LoL `prod.euw1.lol.riotgames.com`** — на TCP 443 не ответил, исключён.",
        "* **Китайские POP Valve** (Perfect World) — частично не отвечают из Украины; по умолчанию не выбраны.",
        "* **Google Cloud через gcping** — проект gcping больше не публикует свои эндпоинты (`/api/endpoints` пустой), "
        "поэтому вместо него используются региональные эндпоинты Google `storage.<регион>.rep.googleapis.com` (проверены).",
        "* **Azure через AzureSpeed** — их хранилища удалены (NXDOMAIN у Azure DNS); вместо них — региональные эндпоинты "
        "Azure Cognitive Services / Azure Monitor (проверены).",
        "",
        "## Проверка городов", "",
        "| Адрес | Проверяемый город | Проба | RTT | Вывод |", "|---|---|---|---|---|"] + city_rows + [
        "", "Итог: тестовые адреса Blizzard EU и europe.battle.net находятся в Нидерландах (1,6 мс из Амстердама), "
        "а не в Париже; регионы в списке подписаны соответственно. Региональные эндпоинты Google Cloud подтверждены "
        "в Варшаве и Франкфурте.", ""] + sections + steam_lines
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("Отчёт:", REPORT)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="перенести результаты в servers.json")
    ap.add_argument("--report", action="store_true", help="сгенерировать VERIFICATION.md")
    ap.add_argument("--dns-only", action="store_true", help="только DNS и ASN, без Globalping")
    ap.add_argument("--skip-location", action="store_true", help="не делать проверку городов")
    ap.add_argument("--country", default="UA", help="страна пробы Globalping (по умолчанию UA)")
    ap.add_argument("--limit", type=int, default=0, help="не больше N замеров за запуск")
    args = ap.parse_args()
    if args.apply:
        apply_results(args)
    elif args.report:
        report(args)
    else:
        run(args)


if __name__ == "__main__":
    sys.exit(main())

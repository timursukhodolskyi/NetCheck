"""Где именно набирается задержка до игрового сервера: дом → провайдер → магистраль → сеть игры.

Берём traceroute и для каждого узла — минимальное время ответа. Промежуточные роутеры часто отвечают
на ICMP медленно (это их низкий приоритет, а не задержка пути), поэтому «реальная» задержка до узла i —
минимум времени по всем узлам от i до конца (суффиксный минимум). Прирост этого минимума между узлами
и есть вклад участка. Владельца узла определяем по ASN (DNS Team Cymru): ASN провайдера → «провайдер»,
ASN конечного сервера → «сеть игры», прочие → «магистраль»; частные адреса → дом/сеть провайдера.
"""
from __future__ import annotations

import ipaddress
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger("netcheck.routes")

SEGMENTS = {
    "home": ("Дом: Wi-Fi и роутер", "Задержка появляется уже до роутера — виноваты Wi-Fi или сам роутер. "
             "Кабель или 5 ГГц ближе к роутеру обычно убирают её полностью."),
    "isp": ("Провайдер", "Задержка набирается внутри сети вашего провайдера — до выхода в интернет. "
            "Если так постоянно, стоит написать в поддержку провайдера и приложить этот отчёт."),
    "transit": ("Магистраль", "Задержка набирается между провайдером и сетью игры: длинный маршрут или "
                "перегруженный стык операторов. Помогает выбрать другой регион игры; иногда — VPN/другой провайдер."),
    "dest": ("Сеть игры", "Задержка — внутри сети дата-центра игры: от вас это почти не зависит."),
}
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def _private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a in _CGNAT or a.is_link_local


def analyze(hops: List[Dict[str, Any]], dest_ip: Optional[str], isp_asn: Optional[int],
            asn_lookup: Callable[[str], Dict[str, Any]]) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for h in hops:
        ip = (h.get("ips") or [None])[0]
        rtts = [x for x in (h.get("rtts") or []) if isinstance(x, (int, float))]
        rows.append({"hop": h.get("hop"), "ip": ip, "min": round(min(rtts), 1) if rtts else None,
                     "avg": round(sum(rtts) / len(rtts), 1) if rtts else None, "loss": h.get("loss")})
    # владельцы узлов (параллельно, без повторов)
    public = sorted({r["ip"] for r in rows if r["ip"] and not _private(r["ip"])} | ({dest_ip} if dest_ip else set()))
    owners: Dict[str, Dict[str, Any]] = {}
    if public:
        with ThreadPoolExecutor(max_workers=min(8, len(public))) as ex:
            for ip, info in zip(public, ex.map(lambda x: _safe_lookup(asn_lookup, x), public)):
                owners[ip] = info
    dest_asn = (owners.get(dest_ip) or {}).get("asn") if dest_ip else None
    at_home = True   # ещё не вышли из домашней сети (роутер, за ним бывает модем провайдера в режиме роутера)
    for i, r in enumerate(rows):
        ip = r["ip"]
        if not ip:
            r["cls"] = None
            continue
        if _private(ip):
            # первый узел — ваш роутер; частные адреса дальше — сеть провайдера (CGNAT и т. п.)
            at_home = at_home and (i == 0 or ip.startswith("192.168."))   # 192.168.x сразу за роутером — тоже дом
            r["cls"] = "home" if at_home else "isp"
            continue
        at_home = False
        o = owners.get(ip) or {}
        r["asn"], r["owner"] = o.get("asn"), o.get("isp")
        if dest_asn and o.get("asn") == dest_asn:
            r["cls"] = "dest"
        elif isp_asn and o.get("asn") == isp_asn:
            r["cls"] = "isp"
        elif not o.get("asn") and not any(x.get("cls") in ("transit", "dest") for x in rows[:i]):
            r["cls"] = "isp"  # владелец неизвестен, но магистраль ещё не началась
        else:
            r["cls"] = "transit"
    # суффиксный минимум и вклад участков
    best: Optional[float] = None
    for r in reversed(rows):
        if r["min"] is not None:
            best = r["min"] if best is None else min(best, r["min"])
        r["real"] = best
    seg = {k: 0.0 for k in SEGMENTS}
    prev = 0.0
    worst = None
    for r in rows:
        if r["real"] is None or r.get("cls") is None:
            continue
        if r["min"] is None or r["min"] > r["real"] + 0.05:
            # узел сам отвечает медленно (низкий приоритет служебных пакетов) — рост задержки засчитаем
            # тому узлу дальше по пути, где он действительно измерен
            r["slow"] = r["min"] is not None
            continue
        added = max(0.0, r["real"] - prev)
        r["added"] = round(added, 1)
        seg[r["cls"]] += added
        if worst is None or added > worst["added"]:
            worst = r
        prev = max(prev, r["real"])
    total = round(prev, 1) if prev else None
    reached = bool(dest_ip and rows and rows[-1]["ip"] == dest_ip)
    # потери, которые доходят до конца маршрута — настоящие (а не просто «молчащий» роутер)
    tail_loss = None
    if rows and rows[-1].get("loss") is not None and rows[-1]["ip"]:
        tail_loss = rows[-1]["loss"]
    main = max(seg, key=lambda k: seg[k]) if total else None
    out = {"rows": rows, "segments": {k: round(v, 1) for k, v in seg.items()}, "total": total,
           "reached": reached, "tail_loss": tail_loss, "dest_asn": dest_asn,
           "dest_owner": (owners.get(dest_ip) or {}).get("isp") if dest_ip else None}
    if main and total:
        name, text = SEGMENTS[main]
        share = round(seg[main] / total * 100) if total else 0
        out["verdict"] = {"segment": main, "title": "Больше всего задержки — «%s»: %d мс из %d (%d%%)" % (
            name, round(seg[main]), round(total), share), "text": text}
        if worst and worst.get("added", 0) >= 15:
            out["verdict"]["jump"] = "Самый большой скачок: +%d мс на узле %s (%s%s)" % (
                round(worst["added"]), worst["hop"], worst["ip"],
                (", " + worst["owner"]) if worst.get("owner") else "")
    return out


def _safe_lookup(fn, ip):
    try:
        return fn(ip) or {}
    except Exception as e:  # DNS Team Cymru недоступен — маршрут всё равно покажем
        log.debug("ASN %s: %s", ip, e)
        return {}

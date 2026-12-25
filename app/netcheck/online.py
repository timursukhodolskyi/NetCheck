"""Была ли связь во время теста и где обрыв.

Без интернета выводы про каждую игру и «скорость 0 Мбит/с» ничего не говорят: важно одно — что связи нет и с какой
стороны роутера её искать. Что за роутером никто не отвечает, решает не догадка по пустым замерам, а прямая проверка
(jobs.Runner.need_internet); здесь по её итогу выбираются слова.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .verdict import _c, ms

OUTSIDE = ("1.1.1.1", "8.8.8.8")
DIRECTIONS = {"download": "скачивание", "upload": "отдача"}
QUIET_S = 2     # столько последних секунд подряд без единого байта — передача оборвалась

_REASONS = [(re.compile(p, re.I), text) for p, text in (
    (r"nodename nor servname|name or service not known|temporary failure in name|no address associated|unknown host|cannot resolve|getaddrinfo", "адрес сервера не найден"),
    (r"network is (unreachable|down)|can't assign requested address", "нет сети"),
    (r"no route to host|host is down", "до сервера нет пути"),
    (r"refused", "сервер отклонил соединение"),
    (r"timed? ?out|timeout", "сервер не ответил вовремя"),
    (r"reset by peer|broken pipe|remote end closed|connection aborted|bad file descriptor|incomplete ?read|not connected|unexpected_eof|eof occurred", "соединение оборвалось"),
    (r"certificate", "не удалось проверить сертификат сервера"),
)]


def reason(error: Any) -> str:
    """Ошибка соединения простыми словами. Незнакомая остаётся как есть: её текст пригодится в журнале."""
    text = str(error) or error.__class__.__name__
    return next((words for pattern, words in _REASONS if pattern.search(text)), text)


def got(measure: Optional[Dict[str, Any]]) -> bool:
    """Пришёл ли хоть один ответ на этот замер."""
    return bool(((measure or {}).get("stats") or {}).get("recv"))


def _answers(result: Dict[str, Any]) -> bool:
    """Отвечал ли во время теста хоть кто-нибудь за роутером."""
    base, cf = result.get("base") or {}, (result.get("speed") or {}).get("cloudflare") or {}
    return (any(got(base.get(k)) for k in OUTSIDE)
            or any(got(m) for m in ((result.get("measurements") or {}).get("idle") or {}).values())
            or bool(((result.get("network") or {}).get("isp") or {}).get("ip"))
            or bool(((cf.get("latency") or {}).get("idle") or {}).get("recv"))
            or any((cf.get(d) or {}).get("bytes") for d in DIRECTIONS))


def state(result: Dict[str, Any]) -> Optional[str]:
    """None — связь была; "network" — Mac ни к чему не подключён; "internet" — за роутером не ответил никто;
    "lost" — связь пропала посреди теста; "server" — молчал только сервер скорости."""
    if result.get("offline"):
        if _answers(result):
            return "lost"
        route = (result.get("network") or {}).get("route") or {}
        return "internet" if route.get("gateway") or route.get("interface") else "network"
    done = [d for d in (((result.get("speed") or {}).get("cloudflare") or {}).get(k) for k in DIRECTIONS) if d]
    return "server" if done and not any(d.get("bytes") for d in done) else None


def cut_at(direction: Optional[Dict[str, Any]], quiet_s: int = QUIET_S) -> Optional[int]:
    """На какой секунде оборвалась передача; None — дошла до конца (или не начиналась)."""
    d = direction or {}
    per = d.get("per_second") or []
    quiet = 0
    while quiet < len(per) and not per[-1 - quiet]:
        quiet += 1
    return max(1, round((d.get("duration") or len(per)) - quiet)) if d.get("bytes") and quiet >= quiet_s else None


def broken(result: Dict[str, Any]) -> List[str]:
    """Направления, по которым числа ничего не значат: не передано ни байта или передача оборвалась."""
    cf = (result.get("speed") or {}).get("cloudflare") or {}
    return [k for k in DIRECTIONS if cf.get(k) and (not cf[k].get("bytes") or (result.get("offline") and cut_at(cf[k], 1)))]


def headline(link: Optional[str]) -> Optional[str]:
    return {"network": "Mac не подключён к сети", "internet": "Нет интернета", "lost": "Связь пропала во время теста"}.get(link or "")


def conclusion(result: Dict[str, Any], link: str) -> Dict[str, Any]:
    net, base = result.get("network") or {}, result.get("base") or {}
    wifi, iface = net.get("wifi") or {}, net.get("interface") or {}
    vpn = str(iface.get("name") or "").startswith(("utun", "ppp", "ipsec"))
    if link == "network":
        if wifi.get("connected"):
            return _c("bad", "link", "Роутер не выдал адрес",
                      "Mac подключён к Wi-Fi, но адреса в этой сети не получил, поэтому наружу ничего не проходит.",
                      "Выключите и снова включите Wi-Fi. Если не поможет, перезагрузите роутер.")
        return _c("bad", "link", "Mac не подключён к сети", "Нет ни Wi-Fi, ни кабеля, поэтому измерять нечего.",
                  "Включите Wi-Fi или подключите кабель и повторите тест.")
    if link == "internet":
        gw = base.get("gateway")
        cafe = " В кафе или отеле откройте браузер: сеть может ждать входа на своей странице."
        if got(gw):
            return _c("bad", "link", "Нет интернета, хотя роутер отвечает",
                      "До роутера %s, а дальше не отозвался никто: ни 1.1.1.1, ни 8.8.8.8. Ваш %s в порядке, связь обрывается "
                      "в самом роутере или у провайдера." % (ms(gw["stats"].get("median")), "Wi-Fi" if iface.get("type") == "wifi" else "участок сети"),
                      "Перезагрузите роутер. Если не поможет, напишите провайдеру: роутер отвечает, а 1.1.1.1 нет." + cafe)
        return _c("bad", "link", "Нет интернета",
                  "Не ответили ни роутер, ни серверы за ним: ни 1.1.1.1, ни 8.8.8.8.",
                  ("Сейчас включён VPN: отключите его и повторите тест. " if vpn else "")
                  + "Проверьте Wi-Fi или кабель, затем перезагрузите роутер." + cafe)
    if link == "lost":
        cf = (result.get("speed") or {}).get("cloudflare") or {}
        parts = []
        for key in broken(result):
            at = cut_at(cf[key], 1)
            parts.append("%s %s" % (DIRECTIONS[key], "оборвал%s на %d-й секунде" % ("ось" if key == "download" else "ась", at) if at else "не измерен" + ("о" if key == "download" else "а")))
        what = "Сначала серверы отвечали, потом замолчали все сразу"
        what += ": " + ", ".join(parts) + "." if parts else "."
        router = (result.get("offline") or {}).get("router")
        if router:
            what += " Роутер при этом отвечал: обрыв за ним, скорее всего у провайдера."
        elif router is False:
            what += " Роутер тоже не ответил: похоже, пропал сам Wi-Fi или завис роутер."
        return _c("bad", "link", "Связь пропала во время теста", what,
                  "Повторите тест. Если обрывы повторяются, оставьте включённым «Монитор»: он запишет время каждого, "
                  "и этот список можно показать провайдеру.")
    srv = (((result.get("speed") or {}).get("cloudflare") or {}).get("server") or {}).get("provider")
    return _c("warn", "speed", "Сервер замера скорости не ответил",
              "Интернет есть, но %s не передал ни байта, поэтому скорость неизвестна." % ("сервер Speedtest" if srv == "ookla" else "Cloudflare"),
              "Повторите тест или выберите другой сервер: кнопка «Сервер» на экране «Скорость».")

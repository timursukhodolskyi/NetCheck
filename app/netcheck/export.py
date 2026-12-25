"""Экспорт: история тестов в CSV (для Numbers/Excel) и отчёт для провайдера.

Отчёт для провайдера — простой текст, который можно вставить в чат поддержки или письмо. В нём то, что
поддержка обычно спрашивает, и то, что показывает, где проблема: фоновые замеры монитора за период
(роутер, интернет, игровые серверы), скачки пинга с отметкой, отвечал ли в это время роутер (если да —
дома всё в порядке, проблема дальше), маршрут до игрового сервера по участкам и тесты скорости.
Выводы осторожные: только то, что следует из замеров.
"""
from __future__ import annotations

import csv
import io
import time
from typing import Any, Dict, Iterable, List, Optional

from . import __version__
from .monitor import lossy
from .stats import median, percentile

MODE_TEXT = {"ping": "пинг", "speed": "скорость", "full": "общий"}
LINK_TEXT = {"network": " (нет сети)", "internet": " (нет интернета)", "lost": " (обрыв связи)"}
GATEWAY = "base:gateway"
INTERNET = "base:1.1.1.1"


# ----------------------------------------------------------------------------- CSV
def _num(v: Any) -> str:
    """Число с десятичной запятой (русские Numbers/Excel), пусто — если нет."""
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)):
        return ""
    s = ("%.1f" % v).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)
    return s.replace(".", ",")


def _text(v: Any) -> str:
    """Текст без формул: ячейка, начинающаяся с = + - @, в таблице выполнится как формула."""
    s = "" if v is None else str(v)
    s = s.replace("\r", " ").replace("\n", " ")
    if s[:1] in ("=", "+", "-", "@", "\t"):
        s = "'" + s
    return s


def filter_items(items: Iterable[Dict[str, Any]], days: Optional[float] = None, mode: Optional[str] = None,
                 now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = time.time() if now is None else now
    out = []
    for x in items:
        if mode and x.get("mode") != mode:
            continue
        if days:
            t = _parse_time(x.get("started_at"))
            if t is None or t < now - days * 86400:
                continue
        out.append(x)
    return out


def _parse_time(s: Any) -> Optional[float]:
    if not isinstance(s, str) or len(s) < 19:
        return None
    import datetime as _dt
    try:
        d = _dt.datetime.fromisoformat(s)
    except ValueError:
        try:
            d = _dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
    return d.timestamp()


def history_csv(items: List[Dict[str, Any]], labels: Optional[Dict[str, str]] = None, max_games: int = 24) -> str:
    """Сводки истории (как в index.json) → CSV: «;» и десятичная запятая, BOM — чтобы Excel узнал UTF-8.
    Игровые серверы — отдельными столбцами (те, что встречаются чаще всего)."""
    labels = labels or {}
    counts: Dict[str, int] = {}
    for x in items:
        for k, v in (x.get("games") or {}).items():
            if isinstance(v, (int, float)):
                counts[k] = counts.get(k, 0) + 1
    game_keys = [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], labels.get(kv[0], kv[0])))][:max_games]
    head = ["Дата", "Время", "Тест", "Сеть", "Провайдер", "Скачивание, Мбит/с", "Отдача, Мбит/с",
            "Пинг в покое, мс", "Пинг под нагрузкой, мс", "Bufferbloat", "Пинг роутера, мс",
            "Лучший игровой сервер", "Лучший игровой пинг, мс"]
    head += ["%s, мс" % labels.get(k, k) for k in game_keys]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(head)
    for x in sorted(items, key=lambda i: i.get("started_at") or ""):
        st = x.get("started_at") or ""
        best = x.get("game_best") or ""
        if " — " in best:
            best = best.split(" — ")[0]
        row = [st[:10], st[11:16], MODE_TEXT.get(x.get("mode"), _text(x.get("mode"))) + LINK_TEXT.get(x.get("link") or "", ""), _text(x.get("network")),
               _text(x.get("isp")), _num(x.get("download")), _num(x.get("upload")), _num(x.get("idle_ping")),
               _num(x.get("loaded_ping")), _text(x.get("grade")), _num(x.get("gateway_ping")), _text(best),
               _num(x.get("game_ping"))]
        g = x.get("games") or {}
        row += [_num(g.get(k)) for k in game_keys]
        w.writerow(row)
    return "﻿" + buf.getvalue()


def history_csv_filename(now: Optional[float] = None) -> str:
    return "NetPulse-история-%s.csv" % time.strftime("%Y-%m-%d", time.localtime(time.time() if now is None else now))


# ----------------------------------------------------------------------------- отчёт для провайдера
def _ms(v: Optional[float]) -> str:
    return "—" if v is None else "%d мс" % round(v)


def _pct(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return ("%.1f%%" % v).replace(".", ",")


def _dt(t: float, with_year: bool = False) -> str:
    return time.strftime("%d.%m.%Y %H:%M" if with_year else "%d.%m %H:%M", time.localtime(t))


def is_spike(ms: Optional[float], loss: Optional[float], base: Optional[float], sent: Optional[int] = None) -> bool:
    """Тот же порог, что у уведомлений монитора: рост в 1,8 раза и минимум на 25 мс, потери от 10% (и не меньше
    двух пакетов — один потерянный из шести ничего не доказывает) или нет ответа."""
    if ms is None:
        return True
    if lossy(loss, sent):
        return True
    return base is not None and ms > base * 1.8 and ms - base > 25


def _target_stats(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    vals = sorted(s["ms"] for s in samples if isinstance(s.get("ms"), (int, float)))
    losses = [s["loss"] for s in samples if isinstance(s.get("loss"), (int, float))]
    base = median(vals) if vals else None
    spikes = [s for s in samples if is_spike(s.get("ms"), s.get("loss"), base, s.get("n"))]
    return {"n": len(samples), "base": base, "p95": percentile(vals, 95) if vals else None,
            "max": vals[-1] if vals else None, "loss": sum(losses) / len(losses) if losses else None,
            "no_reply": sum(1 for s in samples if s.get("ms") is None), "spikes": spikes}


def _pick(results: List[Dict[str, Any]], pred) -> Optional[Dict[str, Any]]:
    for r in results:  # от новых к старым
        if pred(r):
            return r
    return None


def provider_report(samples: List[Dict[str, Any]], results: List[Dict[str, Any]], summaries: List[Dict[str, Any]],
                    hours: float, now: Optional[float] = None, labels: Optional[Dict[str, str]] = None,
                    interval: Optional[int] = None) -> Dict[str, Any]:
    """samples — записи монитора {"t","k","ms","loss","l"} за период; results — полные результаты тестов (новые первыми);
    summaries — сводки истории (новые первыми). → {"text", "summary": {...}}"""
    now = time.time() if now is None else now
    since = now - hours * 3600
    labels = dict(labels or {})
    labels.setdefault(GATEWAY, "Роутер")
    labels.setdefault(INTERNET, "Интернет (1.1.1.1)")
    samples = [s for s in samples if isinstance(s.get("t"), (int, float)) and s["t"] >= since and s.get("k")]
    for s in samples:
        if s.get("l") and s["k"] not in (GATEWAY, INTERNET):
            labels.setdefault(s["k"], str(s["l"]))
    by_key: Dict[str, List[Dict[str, Any]]] = {}
    for s in samples:
        by_key.setdefault(s["k"], []).append(s)
    for v in by_key.values():
        v.sort(key=lambda s: s["t"])
    stats = {k: _target_stats(v) for k, v in by_key.items()}
    gw_at = {s["t"]: s for s in by_key.get(GATEWAY, [])}
    gw_base = (stats.get(GATEWAY) or {}).get("base")

    L: List[str] = []
    add = L.append
    add("Отчёт о качестве интернета (NetPulse %s)" % __version__)
    add("Период: %s — %s" % (_dt(since, True), _dt(now, True)))
    add("")

    # --- подключение: из последнего теста с данными провайдера
    res_net = _pick(results, lambda r: ((r.get("network") or {}).get("isp") or {}).get("isp")
                    or ((r.get("network") or {}).get("isp") or {}).get("ip"))
    iface_type = None
    add("Подключение")
    if res_net:
        net = res_net.get("network") or {}
        isp = net.get("isp") or {}
        iface = net.get("interface") or {}
        iface_type = iface.get("type")
        name = isp.get("isp") or "—"
        if isp.get("asn"):
            name += " (AS%s)" % isp["asn"]
        add("  Провайдер: %s" % name)
        if isp.get("ip"):
            add("  Внешний IP: %s" % isp["ip"])
        place = ", ".join(x for x in (isp.get("city"), isp.get("country")) if x)
        if place:
            add("  Город по IP: %s" % place)
        add("  Компьютер подключён: %s" % {"wifi": "по Wi-Fi", "ethernet": "кабелем (Ethernet)"}.get(iface_type, "—"))
        add("  (по тесту от %s)" % (res_net.get("started_at") or "")[:16].replace("T", " "))
    else:
        add("  Нет теста с данными о провайдере — запустите в NetPulse тест «Пинг» или «Общий».")
    add("")

    # --- скачки: для интернета и игр смотрим, что в тот же момент было с роутером
    incidents: List[Dict[str, Any]] = []
    for k, st in stats.items():
        if k == GATEWAY:
            continue
        for s in st["spikes"]:
            g = gw_at.get(s["t"])
            gw_ok = None
            if g is not None:
                gw_ok = not is_spike(g.get("ms"), g.get("loss"), gw_base, g.get("n"))
            incidents.append({"t": s["t"], "k": k, "ms": s.get("ms"), "loss": s.get("loss"), "base": st["base"],
                              "gw_ok": gw_ok, "gw_ms": g.get("ms") if g else None})
    # моменты (один замер монитора = одно время у всех целей): тормозил ли в этот момент роутер
    moments: Dict[float, Dict[str, Any]] = {}
    for i in incidents:
        m = moments.setdefault(i["t"], {"t": i["t"], "items": [], "gw_ok": i["gw_ok"], "gw_ms": i["gw_ms"]})
        m["items"].append(i)
    with_gw = [m for m in moments.values() if m["gw_ok"] is not None]
    outside = [m for m in with_gw if m["gw_ok"]]
    inside = [m for m in with_gw if not m["gw_ok"]]
    net_st = stats.get(INTERNET)

    # --- итог
    add("Итог")
    concl: List[str] = []
    verdict = "no_data"
    if not samples:
        concl.append("Фоновых замеров за этот период нет. Включите «Монитор» в NetPulse и оставьте программу открытой "
                     "(можно только в строке меню) — через день-два отчёт покажет, когда и где лагает.")
    else:
        total = len({s["t"] for s in samples})
        concl.append("Фоновых замеров: %d (раз в %s), с %s по %s." % (
            total, _every(interval), _dt(samples[0]["t"] if samples else since),
            _dt(max(s["t"] for s in samples))))
        if not incidents:
            verdict = "ok"
            concl.append("Скачков пинга и потерь за период не было: связь стабильная.")
        else:
            concl.append("Скачки пинга или потери были в %d замерах из %d (%s)." % (
                len(moments), total, _pct(len(moments) / total * 100 if total else None)))
            if with_gw:
                if len(outside) >= max(1, len(with_gw) * 0.7):
                    verdict = "beyond_home"
                    concl.append("В %d из %d случаев роутер в тот же момент отвечал нормально (обычно %s): домашняя "
                                 "сеть в порядке, задержка возникает дальше — в сети провайдера или на пути к серверам."
                                 % (len(outside), len(with_gw), _ms(gw_base)))
                elif len(inside) >= max(1, len(with_gw) * 0.7):
                    verdict = "home"
                    concl.append("В %d из %d случаев в тот же момент тормозил и сам роутер: причина, скорее всего, дома "
                                 "(Wi-Fi, роутер или кто-то загружает сеть), а не у провайдера." % (len(inside), len(with_gw)))
                else:
                    verdict = "mixed"
                    concl.append("Часть скачков — дома (роутер тоже тормозил: %d), часть — дальше роутера (%d)." % (
                        len(inside), len(outside)))
            if net_st and net_st["loss"] is not None and net_st["loss"] >= 1:
                concl.append("Средние потери до 1.1.1.1: %s." % _pct(net_st["loss"]))
        if iface_type == "wifi" and verdict in ("home", "mixed"):
            concl.append("Компьютер подключён по Wi-Fi: перед обращением стоит проверить по кабелю — так провайдер "
                         "не сможет списать проблему на Wi-Fi.")
    res_route = _pick(results, lambda r: any((x.get("analysis") or {}).get("verdict") for x in r.get("routes") or []))
    if res_route:
        isp_routes = [x for x in res_route["routes"] if ((x.get("analysis") or {}).get("verdict") or {}).get("segment") == "isp"
                      and ((x["analysis"].get("segments") or {}).get("isp") or 0) >= 15]
        if isp_routes:
            x = isp_routes[0]
            concl.append("Маршрут до %s: %d мс задержки набирается внутри сети провайдера." % (
                x.get("label") or x.get("host"), round(x["analysis"]["segments"]["isp"])))
    for c in concl:
        add("  • " + c)
    add("")

    # --- таблица по целям
    if stats:
        add("Пинг в фоне по целям")
        keys = sorted(stats, key=lambda k: (k != GATEWAY, k != INTERNET, labels.get(k, k)))
        w = max(len(labels.get(k, k)) for k in keys)
        w = min(max(w, 10), 40)
        add("  %-*s  %7s %7s %7s %8s %10s %7s" % (w, "Цель", "обычно", "95%", "макс", "потери", "без ответа", "скачков"))
        for k in keys:
            st = stats[k]
            add("  %-*s  %7s %7s %7s %8s %10s %7s" % (
                w, labels.get(k, k)[:w], _ms(st["base"]), _ms(st["p95"]), _ms(st["max"]), _pct(st["loss"]),
                "%d из %d" % (st["no_reply"], st["n"]), str(len(st["spikes"]))))
        add("  «обычно» — медиана за период; скачок — пинг в 1,8 раза выше обычного и минимум на 25 мс, потери от 10% (минимум 2 пакета) или нет ответа.")
        add("")

    # --- самые сильные скачки (по моментам)
    if moments:
        def severity(i):
            if i["ms"] is None:
                return 1e9
            return (i["ms"] - (i["base"] or 0)) + (i["loss"] or 0) * 10
        top = sorted(moments.values(), key=lambda m: max(severity(i) for i in m["items"]), reverse=True)[:15]
        add("Самые сильные скачки")
        for m in sorted(top, key=lambda m: m["t"]):
            parts = []
            for i in sorted(m["items"], key=lambda i: (i["k"] != INTERNET, labels.get(i["k"], i["k"]))):
                what = "нет ответа" if i["ms"] is None else "%s (обычно %s)" % (_ms(i["ms"]), _ms(i["base"]))
                if i["loss"]:
                    what += ", потери %s" % _pct(i["loss"])
                parts.append("%s %s" % (labels.get(i["k"], i["k"]), what))
            gw = ""
            if m["gw_ok"] is True:
                gw = "; роутер в это время — %s, норма" % _ms(m["gw_ms"])
            elif m["gw_ok"] is False:
                gw = "; роутер тоже тормозил (%s)" % ("нет ответа" if m["gw_ms"] is None else _ms(m["gw_ms"]))
            add("  %s  %s%s" % (_dt(m["t"]), ", ".join(parts), gw))
        add("")
        hours_txt = _worst_hours(list(moments))
        if hours_txt:
            add("Чаще всего скачки бывают: " + hours_txt)
            add("")

    # --- маршрут
    if res_route:
        add("Маршрут до игровых серверов (тест от %s)" % (res_route.get("started_at") or "")[:16].replace("T", " "))
        names = {"home": "дом", "isp": "провайдер", "transit": "магистраль", "dest": "сеть игры"}
        for x in res_route["routes"]:
            a = x.get("analysis") or {}
            if not a.get("verdict"):
                continue
            seg = a.get("segments") or {}
            add("  %s (%s): всего %s — %s" % (x.get("label") or x.get("host"), x.get("ip") or "—", _ms(a.get("total")),
                                             ", ".join("%s %s" % (names[k], _ms(seg.get(k))) for k in names if seg.get(k))))
            if a["verdict"].get("jump"):
                add("    " + a["verdict"]["jump"])
            for r in a.get("rows") or []:
                if not r.get("ip"):
                    add("    %2s  *" % r.get("hop"))
                    continue
                owner = r.get("owner") or ("частная сеть" if r.get("cls") in ("home", "isp") and not r.get("asn") else "")
                if r.get("asn"):
                    owner = "AS%s %s" % (r["asn"], owner or "")
                add("    %2s  %-15s  %7s  %s" % (r.get("hop"), r["ip"], _ms(r.get("min")), owner.strip()))
        add("")

    # --- скорость
    speed = [x for x in summaries if x.get("download") is not None and (_parse_time(x.get("started_at")) or 0) >= since]
    if speed:
        add("Тесты скорости за период")
        add("  %-16s %10s %10s %8s %14s %4s" % ("Дата", "↓ Мбит/с", "↑ Мбит/с", "пинг", "под нагрузкой", "BB"))
        for x in sorted(speed, key=lambda i: i.get("started_at") or "")[-15:]:
            add("  %-16s %10s %10s %8s %14s %4s" % (
                (x.get("started_at") or "")[:16].replace("T", " "), _mb(x.get("download")), _mb(x.get("upload")),
                _ms(x.get("idle_ping")), _ms(x.get("loaded_ping")), x.get("grade") or "—"))
        add("")

    add("Как измерено: NetPulse на компьютере раз в %s отправляет по 6 пакетов ICMP или TCP (при потерях — до 20) до роутера, 1.1.1.1 и "
        "выбранных игровых серверов; во время тестов скорости фоновые замеры не делаются. Маршрут — traceroute, "
        "владельцы узлов — по ASN." % _every(interval))
    return {"text": "\n".join(L) + "\n",
            "summary": {"samples": len(samples), "incidents": len(moments), "outside_home": len(outside),
                        "inside_home": len(inside), "verdict": verdict}}


def _mb(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return ("%.0f" % v if v >= 100 else "%.1f" % v).replace(".", ",")


def _every(interval: Optional[int]) -> str:
    if not interval:
        return "минуту"
    if interval % 60 == 0:
        m = interval // 60
        return "минуту" if m == 1 else "%d мин" % m
    return "%d с" % interval


def _worst_hours(times: List[float]) -> str:
    """Часы суток, на которые приходится большинство скачков, — только если они явно выделяются."""
    if len(times) < 6:
        return ""
    by_hour = [0] * 24
    for t in times:
        by_hour[time.localtime(t).tm_hour] += 1
    total = len(times)
    top = [h for h in sorted(range(24), key=lambda h: -by_hour[h]) if by_hour[h] >= 2][:4]
    if not top or sum(by_hour[h] for h in top) < total * 0.6:
        return ""
    return ", ".join("%02d:00–%02d:59 (%d)" % (h, h, by_hour[h]) for h in sorted(top))


def provider_report_filename(now: Optional[float] = None) -> str:
    return "NetPulse-отчёт-для-провайдера-%s.txt" % time.strftime("%Y-%m-%d", time.localtime(time.time() if now is None else now))


def unique_path(directory: str, name: str) -> str:
    import os
    base, ext = os.path.splitext(name)
    path = os.path.join(directory, name)
    i = 1
    while os.path.exists(path):
        path = os.path.join(directory, "%s-%d%s" % (base, i, ext))
        i += 1
    return path


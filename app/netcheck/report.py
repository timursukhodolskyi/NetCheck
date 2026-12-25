"""Отчёт в виде текста (для копирования и файла .txt) и JSON."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from .verdict import mbps, ms, num, pct

LEVEL_MARK = {"good": "✓", "info": "•", "warn": "!", "bad": "✗"}
KIND_TEXT = {"game": "сервер игры", "relay": "ретранслятор Valve", "login": "вход/лобби", "proxy": "ориентир",
             "cloud": "облако"}
METHOD_TEXT = {"icmp": "ICMP", "tcp": "TCP", "http": "HTTP", "mc": "MC-ping"}


def _rc_note(r: Optional[Dict[str, Any]]) -> str:
    """Пометка перепроверки потерь: сколько было в общем замере и что показала проверка поодиночке."""
    rc = (r or {}).get("recheck") or {}
    v = rc.get("verdict")
    if v == "artifact":
        return " (в общем замере %s — при перепроверке не повторились)" % pct(rc.get("loss_first"))
    if v == "confirmed":
        return " (в общем замере %s, подтвердились при перепроверке)" % pct(rc.get("loss_first"))
    if v == "inconclusive":
        return " (перепроверка не получила ответов)"
    return ""


def _stats_line(st: Optional[Dict[str, Any]]) -> str:
    if not st or not st.get("recv"):
        return "нет ответа"
    return "медиана %s · мин %s · p95 %s · макс %s · джиттер %s · потери %s" % (
        ms(st.get("median")), ms(st.get("min")), ms(st.get("p95")), ms(st.get("max")), ms(st.get("jitter")),
        pct(st.get("loss")))


def _date(iso: Optional[str]) -> str:
    """«2026-12-25T09:29:33…» → «25.12.2026, 09:29»."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d)", iso or "")
    return "%s.%s.%s, %s" % (m.group(3), m.group(2), m.group(1), m.group(4)) if m else (iso or "—")


PROFILES = {"quick": "быстрый", "standard": "стандартный", "detailed": "подробный"}


def to_text(res: Dict[str, Any]) -> str:
    a = res.get("analysis") or {}
    net = res.get("network") or {}
    lines: List[str] = []
    add = lines.append
    add("NetPulse — %s" % (res.get("title") or res.get("mode")))
    add("Дата: %s   Длительность: %s с   Профиль: %s" % (_date(res.get("started_at")), num(res.get("duration_s")),
                                                         PROFILES.get(res.get("profile") or "", res.get("profile") or "—")))
    if res.get("cancelled"):
        add("MAC СПАЛ ВО ВРЕМЯ ТЕСТА: данные неполные" if res.get("slept") else "ТЕСТ ОТМЕНЁН: данные неполные")
    add("")
    if a.get("headline"):
        add(a["headline"])
        add("")
    # сеть
    iface = net.get("interface") or {}
    isp = net.get("isp") or {}
    wifi = net.get("wifi") or {}
    osn = net.get("os") or {}
    add("== Сеть ==")
    add("Система: %s" % osn.get("os", "—"))
    if iface.get("name"):
        add("Подключение: %s (%s)   Роутер: %s" % (iface.get("port") or {"wifi": "Wi-Fi", "ethernet": "Ethernet"}.get(iface.get("type") or "", "—"),
                                                   iface["name"], (net.get("route") or {}).get("gateway") or "—"))
    else:
        add("Подключение: нет")
    if isp:
        add("Провайдер: %s%s   Внешний IP: %s   Город: %s   Узел Cloudflare: %s" % (
            isp.get("isp") or "—", (" (AS%s)" % isp["asn"]) if isp.get("asn") else "", isp.get("ip") or "—",
            ", ".join(x for x in (isp.get("city"), isp.get("country")) if x) or "—", isp.get("colo") or "—"))
    if wifi.get("connected"):
        add("Wi-Fi: %s, канал %s (%s ГГц, %s МГц), сигнал %s дБм, шум %s дБм, скорость связи %s Мбит/с, %s" % (
            "имя скрыто macOS" if wifi.get("redacted") else (wifi.get("ssid") or "—"), wifi.get("channel"),
            num(wifi.get("band")), num(wifi.get("width")), num(wifi.get("rssi")), num(wifi.get("noise")), num(wifi.get("tx_rate")),
            wifi.get("phy") or "—"))
    dns = (net.get("dns") or {}).get("servers")
    if dns:
        add("DNS: %s" % ", ".join(dns))
    add("")
    base = res.get("base") or {}
    if any(base.values()):
        add("== Базовая сеть (ICMP) ==")
        for key, label in (("gateway", "Роутер"), ("1.1.1.1", "1.1.1.1"), ("8.8.8.8", "8.8.8.8"), ("dns", "DNS")):
            r = base.get(key)
            if r:
                add("%-9s %s%s" % (label + ":", _stats_line(r.get("stats")), _rc_note(r)))
        add("")
    # скорость
    sp = res.get("speed") or {}
    cf = sp.get("cloudflare") or {}
    if cf:
        srv = cf.get("server") or {}
        if srv.get("provider") == "ookla":
            add("== Скорость (Speedtest by Ookla: %s) ==" % ", ".join(str(x) for x in (srv.get("sponsor"), srv.get("name"), srv.get("host")) if x))
        else:
            add("== Скорость (Cloudflare%s) ==" % ((", сервер " + srv["colo"]) if srv.get("colo") else ""))
        if cf.get("fallback"):
            add("Сервер Speedtest не ответил (%s) — замер через Cloudflare." % cf["fallback"])
        for d, label in (("download", "Скачивание"), ("upload", "Отдача")):
            x = cf.get(d) or {}
            m = x.get("mbps") or {}
            if m:
                add("%s: среднее %s · пик %s · медиана %s · p95 %s · стабильность %s · потоков %s" % (
                    label, mbps(m.get("mean")), mbps(m.get("peak")), mbps(m.get("median")), mbps(m.get("p95")),
                    pct(m.get("stability")), num(x.get("streams"))))
        lat = cf.get("latency") or {}
        add("Задержка в покое: %s" % _stats_line(lat.get("idle")))
        for d, label in (("download", "при скачивании"), ("upload", "при отдаче")):
            x = cf.get(d) or {}
            if x.get("latency"):
                add("Задержка %s: %s%s" % (label, _stats_line(x["latency"]),
                                           "; потери ICMP " + pct(x["icmp_loss"]) if x.get("icmp_loss") is not None else ""))
        s = a.get("speed") or {}
        if s.get("grade"):
            add("Bufferbloat: %s (скачивание %s, отдача %s), RPM ≈ %s" % (s["grade"], s.get("grade_download") or "—",
                                                                         s.get("grade_upload") or "—", s.get("rpm") or "—"))
    ap = sp.get("apple") or {}
    if ap.get("dl_mbps") is not None or ap.get("ul_mbps") is not None:
        add("Apple networkQuality: %s / %s, responsiveness %s RPM, базовая задержка %s, под нагрузкой %s%s" % (
            mbps(ap.get("dl_mbps")), mbps(ap.get("ul_mbps")), ap.get("rpm") or "—", ms(ap.get("base_rtt_ms")),
            ms(ap.get("loaded_latency_ms")), (", сервер " + ap["endpoint"]) if ap.get("endpoint") else ""))
    elif ap and ap.get("reason"):
        add("Apple networkQuality: %s" % ap["reason"])
    if cf or ap:
        add("")
    # игры
    games = a.get("games") or []
    if games:
        add("== Пинг до игровых серверов (в покое) ==")
        for g in games:
            add("%s%s" % (g["name"], "  [только ориентиры — адреса серверов не публикуются]" if g.get("proxy_only") else ""))
            for r in g["regions"]:
                p = r.get("primary")
                if p:
                    add("  %-34s %-8s %s  [%s, %s]%s" % (r["name"][:34], ms(r["median"]), _stats_line(p["stats"]),
                                                       METHOD_TEXT.get(p["method"], p["method"]),
                                                       KIND_TEXT.get(r.get("kind"), r.get("kind") or ""), _rc_note(p)))
                else:
                    add("  %-34s нет ответа" % r["name"][:34])
        add("")
    ul = a.get("under_load") or []
    if ul:
        add("== Пинг игр под нагрузкой ==")
        for row in ul:
            add("  %s — %s%s: покой %s, скачивание %s, отдача %s%s" % (
                row["game"], row["region"], " (ориентир)" if row.get("estimate") else "", ms(row["idle"]),
                ms(row["download"]), ms(row["upload"]),
                ("  (+%s, оценка %s)" % (ms(row["increase"]), row["grade"])) if row.get("increase") is not None else ""))
        add("")
    # выводы
    concl = a.get("conclusions") or []
    if concl:
        add("== Выводы ==")
        for c in concl:
            add("%s %s" % (LEVEL_MARK.get(c["level"], "•"), c["title"]))
            if c.get("text"):
                add("    %s" % c["text"])
            if c.get("advice"):
                add("    Совет: %s" % c["advice"])
        add("")
    caps = a.get("capabilities") or []
    if caps:
        add("== Что потянет интернет ==")
        for c in caps:
            add("  %s %s — %s" % ({"ok": "✓", "warn": "!", "bad": "✗"}.get(c["verdict"], "·"), c["activity"], c["reason"]))
        add("")
    tr = a.get("transfer") or {}
    if tr.get("download"):
        add("== Сколько будет качаться (≈ %s МБ/с) ==" % num(tr.get("mb_per_s_down")))
        for row in tr["download"]:
            add("  %-36s %s" % (row["item"], row["text"]))
        for row in tr.get("upload") or []:
            add("  ↑ %-34s %s" % (row["item"], row["text"]))
        add("")
    ex = res.get("extras") or {}
    trc = ex.get("traceroute") or {}
    if trc.get("hops"):
        add("== Маршрут до %s ==" % trc.get("target"))
        for h in trc["hops"]:
            add("  %2d  %-16s %s" % (h["hop"], (h["ips"] or ["*"])[0],
                                     " ".join(ms(x) for x in h["rtts"]) + ("  *" * h["timeouts"] if h["timeouts"] else "")))
        add("")
    cmp_ = (res.get("speed") or {}).get("compare") or {}
    if cmp_.get("rows"):
        add("== Сравнение серверов скорости ==")
        for r in cmp_["rows"]:
            if r.get("error"):
                add("  %-28s недоступен: %s" % (r["name"], r["error"][:80]))
            else:
                add("  %-28s пинг %-8s ↓ %-14s ↑ %-14s %s" % (r["name"], ms(r.get("ping")), mbps(r.get("down")),
                                                            mbps(r.get("up")) if r.get("up") is not None else "—", r.get("sub") or ""))
        if cmp_.get("spread") is not None:
            add("  Разброс скачивания между серверами: %d%%" % cmp_["spread"])
        mu = cmp_.get("multi") or {}
        if mu.get("servers"):
            add("  Одновременно (%d с): всего %s, лучший одиночный %s, прирост %s" % (
                mu.get("duration") or 0, mbps(mu.get("total")), mbps(mu.get("best_single")), pct(mu.get("gain"))))
            for s_ in mu["servers"]:
                add("    %-28s ↓ %s (отдельно %s)" % (s_["name"], mbps(s_.get("down")), mbps(s_.get("alone"))))
            add("  " + {"line": "Итог: упор в линию/тариф, не в серверы.",
                        "servers": "Итог: линия шире, чем отдаёт один сервер."}.get(mu.get("verdict"), ""))
        add("")
    vd = (res.get("speed") or {}).get("video") or {}
    if vd.get("tiers") or vd.get("error"):
        add("== Тест видео (одно соединение к CDN, %s с) ==" % num(vd.get("duration")))
        if vd.get("error"):
            add("  не удалось: %s" % vd["error"])
        else:
            add("  Скорость одного соединения: %s (провалы до %s), подключение %s" % (
                mbps(vd.get("mbps")), mbps(vd.get("min_mbps")), ms(vd.get("connect_ms"))))
            for t in vd["tiers"]:
                add("  %-6s %5s Мбит/с  старт %-7s подвисаний %s%s" % (
                    t["q"], num(t["mbps"]), num(t["startup_s"]) + " с" if t.get("startup_s") is not None else "—",
                    t.get("stalls") if t.get("stalls") is not None else "—", "  ✓" if t.get("ok") else ""))
            add("  Итог: стабильно до %s" % (vd.get("best") or "ниже 480p"))
        add("")
    for rt in res.get("routes") or []:
        a = rt.get("analysis") or {}
        add("== Маршрут до %s (%s) ==" % (rt.get("label"), rt.get("ip") or rt.get("host")))
        if rt.get("error"):
            add("  не удалось: %s" % rt["error"])
        for h in a.get("rows") or []:
            add("  %2s  %-16s %-8s +%-7s %-10s %s" % (h.get("hop"), h.get("ip") or "*", ms(h.get("min")),
                                                    ms(h.get("added")) if h.get("added") is not None else "—",
                                                    {"home": "дом", "isp": "провайдер", "transit": "магистраль", "dest": "сеть игры"}.get(h.get("cls") or "", ""),
                                                    ("AS%s %s" % (h["asn"], h.get("owner") or "")) if h.get("asn") else ""))
        v = a.get("verdict")
        if v:
            add("  Итог: %s. %s" % (v["title"], v["text"]))
            if v.get("jump"):
                add("  %s." % v["jump"])
        add("")
    w = (res.get("analysis") or {}).get("wifi")
    if w:
        add("== Wi-Fi ==")
        add("  Качество сигнала: %s/100 (%s), RSSI %s дБм, шум %s дБм, сигнал/шум %s дБ" % (
            num(w.get("quality")), w.get("label") or "—", num(w.get("rssi")), num(w.get("noise")), num(w.get("snr"))))
        add("  Канал %s (%s ГГц, %s МГц), скорость связи %s Мбит/с, соседних сетей: %s" % (
            num(w.get("channel")), num(w.get("band")), num(w.get("width")), num(w.get("tx_rate")), num(w.get("neighbors"))))
        add("  Лучшие каналы сейчас: 2,4 ГГц — %s, 5 ГГц — %s" % (num((w.get("recommend") or {}).get("2.4")), num((w.get("recommend") or {}).get("5"))))
        for t in w.get("tips") or []:
            add("  • " + t)
        add("")
    for sec in (res.get("analysis") or {}).get("explain") or []:
        add("== Подробный разбор: %s ==" % re.sub(r"^\W+", "", sec["title"]))
        for it in sec["items"]:
            add("  %s: %s" % (it["name"], it["value"]))
            add("    %s" % it["text"])
        add("")
    errs = res.get("errors") or []
    if errs:
        add("== Ошибки при замерах ==")
        for e in errs[:20]:
            add("  %s: %s" % (e.get("where"), (e.get("message") or "")[:300]))
        add("")
    add("Отчёт создан NetPulse %s" % res.get("app_version", ""))
    return "\n".join(lines)


def to_json(res: Dict[str, Any]) -> str:
    return json.dumps(res, ensure_ascii=False, indent=1)


def filename(res: Dict[str, Any], ext: str) -> str:
    rid = res.get("id") or "result"
    return "NetPulse-%s.%s" % (rid, ext)

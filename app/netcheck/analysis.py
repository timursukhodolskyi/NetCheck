"""Анализ результатов: игры (основной замер, ориентиры, под нагрузкой), сравнение с историей и сборка выводов.

Числовые пороги и форматирование — verdict.py, советы по сети/Wi-Fi/скорости — advice.py
(их имена реэкспортируются отсюда для удобства).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .advice import (DOWNLOAD_ITEMS, UPLOAD_ITEMS, _stats, analyze_base, analyze_extras, analyze_speed,  # noqa: F401
                     analyze_losses, analyze_wifi, capabilities, suggest_channel, transfer_times)
from . import explain, online
from .advice import wifi_report
from .stats import median
from .verdict import (GRADE_ORDER, GRADES, KIND_PRIORITY, TOLERANCE, TOLERANCE_TEXT, _c, _plural,  # noqa: F401
                      duration_text, grade_for_increase, mbps, ms, pct, ping_verdict, worse_grade)


# ----------------------------------------------------------------------------- игры

def method_result(measure: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
    r = measure.get(key)
    return r if r and r.get("stats") else None


def pick_primary(variant: Dict[str, Any], measure: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Какой из методов варианта считать основным: mc → ICMP → TCP → HTTP (первый с ответами)."""
    results = [(k, method_result(measure, k)) for k in variant.get("tasks", [])]
    results = [(k, r) for k, r in results if r]
    order = {"mc": 0, "icmp": 1, "tcp": 2, "http": 3}
    results.sort(key=lambda kr: order.get(kr[1]["method"], 9))
    for k, r in results:
        if r["stats"]["recv"]:
            return {"key": k, "method": r["method"], "stats": r["stats"], "ip": r.get("ip")}
    return None


def region_summary(region: Dict[str, Any], measure: Dict[str, Any], tolerance: Optional[str] = None) -> Dict[str, Any]:
    """Сводка по региону: основной вариант, оценка, пометка «ориентир», статус настоящего сервера."""
    variants = sorted(region.get("variants", []), key=lambda v: KIND_PRIORITY.get(v.get("kind"), 5))
    primary = None
    primary_variant = None
    game_failed = []
    for v in variants:
        p = pick_primary(v, measure)
        if p and primary is None and v.get("kind") != "login":
            primary, primary_variant = p, v
        if not p and v.get("kind") in ("game", "relay"):
            statuses = [(measure.get(k) or {}).get("status") for k in v.get("tasks", [])]
            game_failed.append({"label": v.get("label"), "statuses": statuses})
    if primary is None:  # только вход/лобби ответили
        for v in variants:
            p = pick_primary(v, measure)
            if p:
                primary, primary_variant = p, v
                break
    out = {"key": region.get("key"), "name": region.get("name"), "group": region.get("group"),
           "favorite": region.get("favorite", False), "primary": primary,
           "kind": primary_variant.get("kind") if primary_variant else None,
           "label": primary_variant.get("label") if primary_variant else None,
           "estimate": bool(primary_variant and primary_variant.get("kind") in ("proxy",)),
           "login_only": bool(primary_variant and primary_variant.get("kind") == "login"),
           "game_failed": game_failed}
    med = primary["stats"]["median"] if primary else None
    out["median"] = med
    out["level"], out["verdict"] = ping_verdict(med, tolerance)
    if primary:
        st = primary["stats"]
        if st.get("loss") and st["loss"] >= 5:
            out["level"], out["verdict"] = "bad", "потери пакетов"
        elif st.get("jitter") and st["jitter"] > 20 and out["level"] in ("good", "ok"):
            out["level"], out["verdict"] = "warn", "нестабильный пинг"
    return out


def games_table(plan: Dict[str, Any], measure: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for g in plan.get("games", []):
        regions = [region_summary(r, measure, g.get("tolerance")) for r in g["regions"]]
        candidates = [r for r in regions if r["median"] is not None and not r["login_only"]]
        if not candidates:  # у игры есть только сервер лобби (Brawl Stars, Clash Royale)
            candidates = [r for r in regions if r["median"] is not None]
        best = min(candidates, key=lambda r: r["median"]) if candidates else None
        out.append({"id": g["id"], "name": g["name"], "category": g.get("category"), "tolerance": g.get("tolerance"),
                    "proxy_only": g.get("proxy_only", False), "regions": regions,
                    "best": {"key": best["key"], "name": best["name"], "median": best["median"],
                             "estimate": best["estimate"], "login_only": best["login_only"]} if best else None})
    return out


def under_load_table(plan: Dict[str, Any], measurements: Dict[str, Dict[str, Any]],
                     load_keys: List[str]) -> List[Dict[str, Any]]:
    """Пинг игр в покое / при скачивании / при отдаче: по строке на игру (избранные регионы — дополнительно).

    Облака сюда не попадают — это ориентиры, а не игры. Если несколько игр делят один дата-центр-ориентир,
    у каждой всё равно своя строка: так видно, что будет с каждой игрой.
    """
    idle = measurements.get("idle", {})
    down = measurements.get("download", {})
    up = measurements.get("upload", {})

    def med_of(x):
        return x["stats"]["median"] if x and x.get("stats") and x["stats"]["recv"] else None

    def loss_of(x):
        return x["stats"]["loss"] if x and x.get("stats") else None

    rows = []
    for g in plan.get("games", []):
        if g.get("category") == "cloud":
            continue
        candidates = []
        for r in g["regions"]:
            s = region_summary(r, idle, g.get("tolerance"))
            if not s["primary"] or s["primary"]["key"] not in load_keys:
                continue
            k = s["primary"]["key"]
            mi, md, mu = med_of(idle.get(k)), med_of(down.get(k)), med_of(up.get(k))
            if md is None and mu is None:
                continue
            worst = max([x for x in (md, mu) if x is not None], default=None)
            inc = (worst - mi) if (worst is not None and mi is not None) else None
            candidates.append({"game": g["name"], "game_id": g["id"], "tolerance": g.get("tolerance"),
                               "region": r["name"], "region_key": r["key"], "key": k,
                               "favorite": bool(r.get("favorite")), "kind": s["kind"], "estimate": s["estimate"],
                               "method": (idle.get(k) or down.get(k) or up.get(k) or {}).get("method"),
                               "idle": mi, "download": md, "upload": mu,
                               "loss_download": loss_of(down.get(k)), "loss_upload": loss_of(up.get(k)),
                               "increase": round(inc, 1) if inc is not None else None,
                               "grade": grade_for_increase(inc)})
        if not candidates:
            continue
        favs = [c for c in candidates if c["favorite"]]
        if favs:
            rows.extend(favs)
        else:
            rows.append(min(candidates, key=lambda c: (c["estimate"], c["idle"] if c["idle"] is not None else 1e9)))
    return rows


def under_load_sentence(row: Dict[str, Any]) -> str:
    parts = ["в покое %s" % ms(row["idle"])]
    if row.get("download") is not None:
        parts.append("при скачивании %s" % ms(row["download"]))
    if row.get("upload") is not None:
        parts.append("при отдаче %s" % ms(row["upload"]))
    est = " (ориентир)" if row.get("estimate") else ""
    return "%s — %s%s: %s" % (row["game"], row["region"], est, ", ".join(parts))


def compare_with_history(summary: Dict[str, Any], history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Сравнение с предыдущими запусками (из индекса истории, без текущего)."""
    prev = [h for h in history if h.get("id") != summary.get("id") and not h.get("link")]   # тесты с обрывом — не «обычно»
    out: Dict[str, Any] = {"count": len(prev), "metrics": []}
    if not prev:
        return out
    last = prev[0]
    window = prev[:5]
    for key, label, unit, better in (("download", "Скачивание", "Мбит/с", "higher"), ("upload", "Отдача", "Мбит/с", "higher"),
                                     ("idle_ping", "Пинг в покое", "мс", "lower"), ("loaded_ping", "Пинг под нагрузкой", "мс", "lower"),
                                     ("game_ping", "Пинг до игр (лучший)", "мс", "lower")):
        cur = summary.get(key)
        vals = [h.get(key) for h in window if h.get(key) is not None]
        if cur is None or not vals:
            continue
        avg = sum(vals) / len(vals)
        delta = cur - avg
        pct = (delta / avg * 100) if avg else None
        good = (delta >= 0) if better == "higher" else (delta <= 0)
        same = pct is not None and abs(pct) < 3
        out["metrics"].append({"key": key, "label": label, "unit": unit, "current": cur, "average": round(avg, 1),
                               "last": last.get(key), "delta": round(delta, 1),
                               "pct": round(pct, 0) if pct is not None else None,
                               "better": good, "same": same, "runs": len(vals)})
    return out


def _measured(result: Dict[str, Any], link: str) -> Dict[str, Any]:
    """Копия результата, где осталось только то, что действительно измерено: без связи — роутер и Wi-Fi, при обрыве —
    всё, кроме оборванной передачи. Остальное дало бы десятки строк «не ответил» и «0 Мбит/с» об одной причине."""
    out = dict(result)
    if link in ("network", "internet"):
        base = result.get("base") or {}
        out["base"] = {k: v for k, v in base.items() if k == "gateway" and online.got(v)}
        out.update(plan={}, measurements={}, speed={}, extras={}, routes=[])
        return out
    out["base"] = {k: v for k, v in (result.get("base") or {}).items() if online.got(v)}
    cut = online.broken(result)
    speed = dict(result.get("speed") or {})
    speed["cloudflare"] = {k: v for k, v in (speed.get("cloudflare") or {}).items() if k not in cut}
    out["speed"] = speed
    out["measurements"] = {k: v for k, v in (result.get("measurements") or {}).items() if k not in cut}
    return out


def build(result: Dict[str, Any], history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Собрать весь анализ для результата теста."""
    whole, link = result, online.state(result)
    if link:
        result = _measured(result, link)
    plan = result.get("plan") or {}
    meas = result.get("measurements") or {}
    net = result.get("network") or {}
    iface = net.get("interface") or {}
    concl: List[Dict[str, Any]] = [online.conclusion(whole, link)] if link else []
    analysis: Dict[str, Any] = {"link": link} if link else {}

    concl += analyze_base(result.get("base") or {}, iface)
    games = games_table(plan, meas.get("idle") or {}) if plan.get("games") else []
    analysis["games"] = games
    speed_summary: Dict[str, Any] = {}
    if result.get("speed"):
        sc, speed_summary = analyze_speed(result["speed"], result.get("base") or {})
        concl += sc
    analysis["speed"] = speed_summary
    concl += analyze_wifi(net.get("wifi") or {}, iface, speed_summary.get("download"))
    concl += analyze_losses(result, iface)
    concl += analyze_extras(result.get("extras") or {})

    # игры: лучший регион + предупреждения
    game_regions = [r for g in games if g["category"] == "game" for r in g["regions"]]
    real = [r for r in game_regions if r["median"] is not None and not r["estimate"] and not r["login_only"]]
    best_game = min(real, key=lambda r: r["median"]) if real else None
    comp = [r for g in games if g["category"] == "game" and (g.get("tolerance") or "competitive") == "competitive"
            for r in g["regions"] if r["median"] is not None and not r["login_only"]]
    comp_real = [r for r in comp if not r["estimate"]] or comp
    best_comp = min(comp_real, key=lambda r: r["median"]) if comp_real else best_game
    clouds = [r for g in games if g["category"] == "cloud" for r in g["regions"] if r["median"] is not None]
    best_cloud = min(clouds, key=lambda r: r["median"]) if clouds else None
    good_games: List[str] = []
    silent: List[str] = []
    for g in games:
        if g["category"] != "game":
            continue
        if not g["best"]:
            silent.append(g["name"])
            continue
        b = g["best"]
        lvl, verdict = ping_verdict(b["median"], g.get("tolerance"))
        if lvl == "good" and not b.get("login_only"):
            good_games.append("%s — %s %s%s" % (g["name"], b["name"], ms(b["median"]), " (ориентир)" if b["estimate"] else ""))
            continue
        tol = TOLERANCE_TEXT.get(g.get("tolerance") or "competitive", "")
        extra = ""
        if b["estimate"]:
            extra = " Адреса серверов игры не публикуются, поэтому это пинг до дата-центра в том же городе."
        elif b.get("login_only"):
            extra = " Это сервер лобби, через который идёт вход и подбор; сами бои могут идти через другие серверы."
        level = {"good": "good", "ok": "info", "warn": "warn", "bad": "bad"}[lvl]
        if b.get("login_only") and level in ("warn", "bad"):
            level = "info"  # у игры один сервер лобби на весь мир — выбрать другой нельзя, это справка
        concl.append(_c(level, "games",
                        "%s: %s — %s, %s%s" % (g["name"], "лобби" if b.get("login_only") else "лучший регион", b["name"],
                                              ms(b["median"]), " (ориентир)" if b["estimate"] else ""),
                        "%s %s.%s" % (verdict.capitalize(), tol, extra)))
    if good_games:
        concl.append(_c("good", "games", "Пинг до игр в норме (%d %s)" % (len(good_games), _plural(len(good_games), "игра", "игры", "игр")),
                        "Лучшие регионы: " + "; ".join(good_games) + ". «Ориентир» — дата-центр в том же городе, "
                        "когда адреса серверов игры не публикуются."))
    if silent and link != "lost":       # связь пропала посреди теста: игры молчат из-за неё
        concl.append(_c("warn", "games", "Ни один сервер не ответил: %s" % ", ".join(silent),
                        "Адреса %s не ответили ни по одному методу. Возможно, игровая сеть блокирует служебные пакеты "
                        "или провайдер не пропускает этот трафик." % ("этой игры" if len(silent) == 1 else "этих игр")))
    no_icmp = [r for r in game_regions if r["game_failed"] and r["primary"]]
    if no_icmp:
        concl.append(_c("info", "games", "Часть игровых узлов не отвечает на ICMP (%d)" % len(no_icmp),
                        "Для них показан запасной метод (TCP или ориентир по дата-центру) — он отмечен в таблице. "
                        "Это не значит, что сервер недоступен: многие игровые сети просто не отвечают на ping."))
    # под нагрузкой
    load_rows = under_load_table(plan, meas, result.get("load_keys") or [])
    analysis["under_load"] = load_rows
    if load_rows:
        sensitive = [r for r in load_rows if r["increase"] is not None and r.get("tolerance") != "async"]
        worst = max(sensitive or [r for r in load_rows if r["increase"] is not None], key=lambda r: r["increase"], default=None)
        if worst and worst["increase"] is not None:
            lvl = "good" if worst["increase"] < 30 else ("warn" if worst["increase"] < 100 else "bad")
            incs = sorted(r["increase"] for r in (sensitive or load_rows) if r["increase"] is not None)
            spread = (" У остальных игр рост от %s до %s." % (ms(max(0, incs[0])), ms(max(0, incs[-1])))) if len(incs) > 2 else ""
            concl.append(_c(lvl, "games", "Игры под нагрузкой: пинг растёт до +%s" % ms(worst["increase"]),
                            under_load_sentence(worst) + "." + spread,
                            None if lvl == "good" else "Пока кто-то качает или отправляет файлы, пинг в игре растёт. "
                            "Включите SQM/QoS на роутере или ограничьте фоновые загрузки."))
    base_stats = [_stats((result.get("base") or {}).get(k)) for k in ("1.1.1.1", "8.8.8.8")]
    base_stats = [s for s in base_stats if s]
    jitter = max([s.get("jitter") or 0 for s in base_stats], default=None)
    loss = max([s.get("loss") or 0 for s in base_stats], default=None)
    if speed_summary and not link:
        analysis["capabilities"] = capabilities(speed_summary, best_comp["median"] if best_comp else None,
                                                best_cloud["median"] if best_cloud else None, jitter, loss, games_tested=bool(games))
        cfd = ((result.get("speed") or {}).get("cloudflare") or {})
        analysis["transfer"] = transfer_times(speed_summary, ((cfd.get("download") or {}).get("mbps") or {}).get("median"),
                                              ((cfd.get("upload") or {}).get("mbps") or {}).get("median"))
    # сводка для истории
    idle_ping = speed_summary.get("idle")
    if idle_ping is None and base_stats:
        idle_ping = median([s["median"] for s in base_stats])
    hist = {
        "id": result.get("id"), "mode": result.get("mode"), "started_at": result.get("started_at"),
        "download": speed_summary.get("download"), "upload": speed_summary.get("upload"),
        "idle_ping": round(idle_ping, 1) if idle_ping is not None else None,
        "loaded_ping": max([x for x in (speed_summary.get("loaded_download"), speed_summary.get("loaded_upload")) if x is not None], default=None),
        "grade": speed_summary.get("grade"),
        "game_ping": best_game["median"] if best_game else None,
        "game_best": ("%s — %s" % (best_game.get("name"), ms(best_game["median"]))) if best_game else None,
        "gateway_ping": (_stats((result.get("base") or {}).get("gateway")) or {}).get("median"),
        "network": (net.get("wifi") or {}).get("ssid") if (net.get("wifi") or {}).get("ssid") and not (net.get("wifi") or {}).get("redacted") else iface.get("port") or iface.get("name"),
        "isp": (net.get("isp") or {}).get("isp"),
        "games": {r["key"]: r["median"] for g in games for r in g["regions"] if r["median"] is not None},
    }
    if link:
        hist["link"] = link
    analysis["history_summary"] = hist
    analysis["comparison"] = compare_with_history(hist, history)
    for m in analysis["comparison"].get("metrics", []):
        if m["pct"] is not None and abs(m["pct"]) >= 25 and m["runs"] >= 2:
            concl.append(_c("info" if m["better"] else "warn", "history",
                            "%s %s обычного: %s против %s в среднем" % (m["label"], "лучше" if m["better"] else "хуже",
                                                                       _fmt_metric(m["current"], m["unit"]), _fmt_metric(m["average"], m["unit"])),
                            "Сравнение с последними тестами: %d. Если хуже обычного — возможно, сейчас час пик у провайдера "
                            "или кто-то дома нагружает сеть." % m["runs"]))
    # Wi-Fi, маршруты до игр, сравнение серверов
    analysis["wifi"] = wifi_report(net.get("wifi") or {})
    for r in result.get("routes") or []:
        a = r.get("analysis") or {}
        v = a.get("verdict")
        seg = v and v["segment"]
        if v and seg in ("home", "isp") and (a["segments"].get(seg) or 0) >= 15:
            concl.append(_c("warn", "route", "%s: %d мс задержки набирается %s" % (
                r.get("label") or r.get("host"), round(a["segments"][seg]), "дома (Wi-Fi/роутер)" if seg == "home" else "у провайдера"),
                v["text"] + ((" " + v["jump"] + ".") if v.get("jump") else "")))
    cmp_ = (result.get("speed") or {}).get("compare") or {}
    if (cmp_.get("spread") or 0) >= 50:
        ok = sorted([x for x in cmp_.get("rows") or [] if x.get("down")], key=lambda x: x["down"])
        concl.append(_c("warn", "speed", "Скорость сильно зависит от направления: от %s до %s" % (mbps(ok[0]["down"]), mbps(ok[-1]["down"])),
                        "Самый медленный — %s, самый быстрый — %s. Провайдер хуже связан с частью Европы: загрузки игр "
                        "и обновлений с таких серверов будут медленнее, чем показывает обычный тест." % (ok[0]["name"], ok[-1]["name"])))
    mu = cmp_.get("multi") or {}
    if mu.get("verdict") == "servers":
        concl.append(_c("info", "speed", "Одновременно с %d %s — %s, на %s больше лучшего одиночного" % (
            len(mu["servers"]), _plural(len(mu["servers"]), "сервера", "серверов", "серверов"), mbps(mu["total"]), pct(mu["gain"])),
            "Линия шире, чем отдаёт один сервер: обычный тест занижает скорость. Торренты, Steam и обновления, "
            "которые качают из многих источников, получат больше."))
    elif mu.get("verdict") == "line":
        concl.append(_c("info", "speed", "Предел линии — около %s" % mbps(mu["total"]),
                        "Несколько серверов сразу дали столько же, сколько лучший по одному: упор в тариф, роутер или Wi-Fi, а не в серверы."))
    vd = (result.get("speed") or {}).get("video") or {}
    if vd.get("tiers"):
        bad = [t for t in vd["tiers"] if t.get("stalls")]
        if not vd.get("best"):
            concl.append(_c("bad", "speed", "Видео будет подвисать даже в 480p",
                            "Одно соединение даёт %s — меньше, чем нужно для стабильного стрима." % mbps(vd.get("mbps"))))
        elif vd["best"] in ("480p", "720p", "1080p") and bad:
            concl.append(_c("warn", "speed", "Видео стабильно только до %s" % vd["best"],
                            "Выше — подвисания: одно соединение %s, провалы до %s." % (mbps(vd.get("mbps")), mbps(vd.get("min_mbps")))))
    try:
        analysis["explain"] = explain.build(result, analysis)
    except Exception as e:  # разбор — дополнение, он не должен ломать анализ
        analysis["explain"] = []
        concl.append(_c("info", "internal", "Подробный разбор не построен: %s" % e, ""))
    order = {"bad": 0, "warn": 1, "info": 2, "good": 3}
    concl.sort(key=lambda c: order.get(c["level"], 4))
    analysis["conclusions"] = concl
    analysis["headline"] = online.headline(link) or headline(concl, speed_summary, best_game)
    return analysis


def _fmt_metric(v, unit):
    return mbps(v) if unit == "Мбит/с" else ms(v)


def headline(concl: List[Dict[str, Any]], speed_summary: Dict[str, Any], best_game: Optional[Dict[str, Any]]) -> str:
    bad = [c for c in concl if c["level"] == "bad"]
    warn = [c for c in concl if c["level"] == "warn"]
    parts = []
    if speed_summary.get("download") is not None:
        parts.append("%s / %s" % (mbps(speed_summary["download"]), mbps(speed_summary.get("upload"))))
    if speed_summary.get("grade"):
        parts.append("bufferbloat %s" % speed_summary["grade"])
    if best_game:
        parts.append("лучший игровой пинг %s" % ms(best_game["median"]))
    state = "Серьёзные проблемы" if len(bad) > 1 else "Есть проблема" if bad else ("Есть замечания" if warn else "Всё хорошо")
    return state + (": " + ", ".join(parts) if parts else "")

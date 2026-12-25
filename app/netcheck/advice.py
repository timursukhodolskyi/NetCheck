"""Советы по сети: роутер и провайдер, Wi-Fi, скорость и bufferbloat, DNS/MTU/IPv6/маршрут,
«что потянет интернет» и время загрузки типичных файлов."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .stats import median
from .verdict import GRADE_ORDER, SIGNAL_WORDS, _c, _plural, grade_for_increase, mbps, ms, num, pct, signal_word, worse_grade, duration_text


# ----------------------------------------------------------------------------- база: роутер/интернет

def _stats(res: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:  # noqa: D401
    return res.get("stats") if res and res.get("stats") and res["stats"].get("recv") else None


def analyze_base(base: Dict[str, Any], iface: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    gw = _stats(base.get("gateway"))
    inet = [_stats(base.get(k)) for k in ("1.1.1.1", "8.8.8.8")]
    inet = [s for s in inet if s]
    wifi = iface.get("type") == "wifi"
    if base.get("gateway") and not gw:
        out.append(_c("info", "router", "Роутер не отвечает на ping",
                      "Многие роутеры отключают ответы на ICMP — это не ошибка. Поэтому отделить проблемы Wi-Fi от "
                      "проблем провайдера по пингу роутера не получится."))
    elif gw:
        lost = (gw.get("sent") or 0) - (gw.get("recv") or 0)
        problems = []
        if gw["median"] is not None and gw["median"] > 10:
            problems.append("задержка %s" % ms(gw["median"]))
        if (gw.get("jitter") or 0) > 8:
            problems.append("джиттер %s" % ms(gw.get("jitter")))
        if lost:
            problems.append("потеряно %d из %d пакетов" % (lost, gw.get("sent") or 0))
        if problems:
            cause = "Wi-Fi" if wifi else "локальной сети"
            serious = lost >= 2 and (gw.get("loss") or 0) >= 5 or (gw["median"] or 0) > 30 or (gw.get("jitter") or 0) > 20
            out.append(_c("bad" if serious else "warn", "router",
                          "Проблема уже до роутера: " + ", ".join(problems),
                          "Пакеты до вашего же роутера должны идти за 1–5 мс и без потерь. Раз отклонение есть уже здесь, "
                          "причина в %s, а не у провайдера или игрового сервера.%s" % (
                              cause, " Один потерянный пакет может быть случайностью — повторите тест." if lost == 1 and len(problems) == 1 else ""),
                          "Подключите компьютер кабелем или перейдите ближе к роутеру; используйте 5 ГГц; перезагрузите "
                          "роутер; проверьте, не качает ли что-то другое устройство." if wifi else
                          "Проверьте кабель и порт роутера, перезагрузите роутер."))
        else:
            out.append(_c("good", "router", "До роутера всё в порядке: %s" % ms(gw["median"]),
                          "Домашняя сеть отвечает быстро и без потерь — локальных проблем не видно."))
    dns = (base.get("dns") or {}).get("stats") or {}
    if dns.get("sent"):
        if not dns.get("recv"):
            out.append(_c("bad", "dns", "DNS не отвечает",
                          "Системный DNS не смог найти ни одного адреса — сайты и лаунчеры игр не будут открываться.",
                          "Проверьте подключение; укажите DNS 1.1.1.1 или 8.8.8.8 в настройках сети или роутера."))
        elif (dns.get("loss") or 0) > 0 or (dns.get("median") or 0) > 150:
            out.append(_c("warn", "dns", "DNS отвечает медленно или с ошибками: %s, ошибок %s" % (ms(dns.get("median")), pct(dns.get("loss") or 0)),
                          "На пинг в матче это не влияет, но замедляет запуск игр, лаунчеров и открытие сайтов.",
                          "Попробуйте DNS 1.1.1.1 или 8.8.8.8 (Системные настройки → Сеть → Подробнее → DNS)."))
    if inet:
        med = median([s["median"] for s in inet])
        loss = max(s.get("loss") or 0 for s in inet)
        jit = max(s.get("jitter") or 0 for s in inet)
        isp_part = (med - gw["median"]) if (gw and gw.get("median") is not None and med is not None) else None
        lost_inet = max((s.get("sent") or 0) - (s.get("recv") or 0) for s in inet)
        if lost_inet == 1 and not (gw and (gw.get("loss") or 0) > 0):
            out.append(_c("info", "isp", "До интернета потерян один пакет — вероятно, случайность",
                          "Один пакет за тест ещё не проблема. Если это повторяется, смотрите потери за сутки во вкладке «Монитор»."))
        elif loss > 0 and not (gw and (gw.get("loss") or 0) > 0):
            out.append(_c("bad", "isp", "Потери пакетов в интернете (%s), а до роутера — нет" % pct(loss),
                          "Раз до роутера пакеты доходят все, а дальше теряются, проблема на линии провайдера или на его "
                          "оборудовании.",
                          "Повторите тест в другое время; если потери остаются — обратитесь к провайдеру и приложите "
                          "отчёт (кнопка «Сохранить»)."))
        if med is not None and med > 40:
            out.append(_c("warn", "isp", "Высокий пинг до ближайших узлов интернета: %s" % ms(med),
                          "1.1.1.1 и 8.8.8.8 обслуживаются ближайшими дата-центрами (обычно в вашей стране или соседней). "
                          "Пинг выше 40 мс до них%s говорит о медленном подключении или неудачной маршрутизации у провайдера."
                          % ((" (из них %s — участок провайдера)" % ms(isp_part)) if isp_part is not None else ""),
                          "Если подключение мобильное или спутниковое — это ожидаемо. Иначе спросите провайдера о маршрутизации."))
        elif med is not None:
            out.append(_c("good", "isp", "Пинг до интернета: %s, джиттер %s" % (ms(med), ms(jit)),
                          "Канал до ближайших узлов интернета быстрый."))
    return out


# ----------------------------------------------------------------------------- Wi-Fi

def analyze_losses(result: Dict[str, Any], iface: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Итог перепроверки потерь и подсказка про AWDL (AirDrop/Handoff) на Wi-Fi."""
    out: List[Dict[str, Any]] = []
    items = [v for k, v in (result.get("base") or {}).items() if k != "dns" and v]
    items += list(((result.get("measurements") or {}).get("idle") or {}).values())
    checked = [r for r in items if r.get("recheck")]
    fake = [r for r in checked if r["recheck"].get("verdict") == "artifact"]
    real = [r for r in checked if r["recheck"].get("verdict") == "confirmed"]
    if fake:
        worst = max((r["recheck"].get("loss_first") or 0) for r in fake)
        out.append(_c("info", "loss", "Потери не повторились у %d из %d целей (в общем замере было до %s)" % (
            len(fake), len(checked), pct(worst)),
            "В общем замере десятки серверов пингуются одновременно, по 5 пакетов в секунду каждый. Роутеры, "
            "провайдеры и сами серверы часто ограничивают частоту ping (ICMP) — часть ответов просто не "
            "присылается. При перепроверке поодиночке и реже потерь не было: скорее всего, это такое ограничение "
            "или единичная случайность. Совсем редкие потери (1–2%) короткая проверка может не поймать — если в играх "
            "есть рывки, посмотрите вкладку «Монитор» за день. В выводах учтены перепроверенные цифры."))
    if real:
        names = ", ".join(sorted({(r.get("label") or r.get("host") or "?") for r in real})[:4])
        out.append(_c("warn", "loss", "Потери подтвердились при перепроверке: %s" % names,
                      "Пакеты пропадали и при спокойной проверке поодиночке — это настоящие потери на пути к этим "
                      "серверам (Wi-Fi, линия провайдера или сеть до сервера). Где именно — подскажут строки «до роутера» "
                      "и «в интернете» выше и маршрут до серверов."))
    aw = (result.get("network") or {}).get("awdl") or {}
    if iface.get("type") == "wifi" and aw.get("active"):
        gw = _stats((result.get("base") or {}).get("gateway")) or {}
        spiky = (gw.get("jitter") or 0) > 4 or ((gw.get("p95") or 0) - (gw.get("median") or 0)) > 15
        if real or spiky or (gw.get("loss") or 0) > 0:
            out.append(_c("warn", "wifi", "AirDrop/Handoff (AWDL) может давать скачки пинга и потери на Wi-Fi",
                          "Для AirDrop, Handoff, AirPlay и Sidecar macOS периодически переключает Wi-Fi-модуль на другой "
                          "канал (интерфейс awdl0). В эти доли секунды пакеты ждут или теряются — в игре это короткие "
                          "скачки пинга. Сейчас awdl0 активен, а пинг до роутера неровный.",
                          "На время игры: Пункт управления → AirDrop → «Приём выключен» и отключите Handoff "
                          "(Системные настройки → Основные → AirDrop и Handoff). Надёжнее всего — команда "
                          "«sudo ifconfig awdl0 down» в Терминале (действует до перезагрузки). Или подключите Mac кабелем."))
    return out


def analyze_wifi(wifi: Dict[str, Any], iface: Dict[str, Any], download_mbps: Optional[float]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if iface.get("type") == "ethernet":
        out.append(_c("good", "wifi", "Подключение по кабелю", "Кабель даёт самую стабильную задержку — для игр это лучший вариант."))
        return out
    if not wifi or not wifi.get("available") or not wifi.get("connected"):
        return out
    rssi, snr, band, width = wifi.get("rssi"), wifi.get("snr"), wifi.get("band"), wifi.get("width")
    if rssi is not None:
        title = "Сигнал Wi-Fi %s: %s дБм" % (signal_word(rssi), num(rssi))
        if rssi >= -55:
            out.append(_c("good", "wifi", title, "Уровень выше −55 дБм — сигнал не ограничивает скорость."))
        elif rssi >= -67:
            out.append(_c("good", "wifi", title, "Для игр и видео этого достаточно."))
        elif rssi >= -75:
            out.append(_c("warn", "wifi", title,
                          "При сигнале ниже −67 дБм растут повторные передачи: пинг начинает скакать, скорость падает.",
                          "Переставьте роутер выше и ближе (без стен и металла между вами), или используйте кабель/mesh-систему."))
        else:
            out.append(_c("bad", "wifi", title,
                          "Ниже −75 дБм соединение работает на пределе: потери и рывки пинга почти неизбежны.",
                          "Подключитесь кабелем или поставьте усилитель/mesh-точку рядом."))
    if snr is not None and snr < 25:
        out.append(_c("warn", "wifi", "Много помех: сигнал/шум всего %d дБ" % snr,
                      "Чем ниже отношение сигнал/шум, тем чаще пакеты приходится пересылать — отсюда джиттер.",
                      "Уберите роутер от микроволновки, радиотелефонов и USB 3.0-устройств; смените канал."))
    if band == "2.4":
        out.append(_c("warn", "wifi", "Вы на 2,4 ГГц (канал %s)" % wifi.get("channel"),
                      "Диапазон 2,4 ГГц медленнее и забит соседями, микроволновками и Bluetooth — пинг в играх скачет чаще.",
                      "Подключитесь к сети 5 ГГц (часто это отдельное имя сети с «5G») или разделите диапазоны в настройках роутера."))
    if band == "5" and width == 20:
        out.append(_c("info", "wifi", "Ширина канала 20 МГц на 5 ГГц",
                      "Узкий канал ограничивает скорость Wi-Fi примерно в 4 раза по сравнению с 80 МГц.",
                      "В настройках роутера выберите ширину 80 МГц (если рядом мало соседних сетей)."))
    tx = wifi.get("tx_rate")
    if tx and download_mbps and tx < download_mbps * 1.6 and tx < 300:
        out.append(_c("warn", "wifi", "Скорость связи с роутером всего %d Мбит/с" % tx,
                      "Реальная скорость Wi-Fi обычно вдвое ниже канальной — значит, сейчас Wi-Fi может быть узким местом, "
                      "а не тариф провайдера.", "Подойдите ближе к роутеру или используйте 5 ГГц / кабель."))
    phy = (wifi.get("phy") or "").lower()
    if phy and any(phy.endswith(x) for x in ("11g", "11b", "11a", "11n", "b/g", "b/g/n")):
        out.append(_c("info", "wifi", "Старый стандарт Wi-Fi (%s)" % wifi.get("phy"),
                      "Wi-Fi 4 (802.11n) и старше заметно медленнее и хуже справляется с помехами.",
                      "Если роутер поддерживает Wi-Fi 5/6 — проверьте, что не включён режим совместимости только с n."))
    # соседние сети
    nb = wifi.get("neighbors") or []
    ch = wifi.get("channel")
    if ch and nb:
        def overlaps(n):
            nch = n.get("channel")
            if nch is None or n.get("band") != band:
                return False
            if band == "2.4":
                return abs(nch - ch) < 5
            return nch == ch
        strong = [n for n in nb if overlaps(n) and (n.get("rssi") is None or n["rssi"] > -80)]
        if len(strong) >= 3:
            free = suggest_channel(nb, band)
            out.append(_c("warn", "wifi", "%d %s на том же канале %s" % (len(strong), _plural(len(strong), "соседняя сеть", "соседние сети", "соседних сетей"), ch),
                          "Сети на одном канале делят эфир: когда соседи качают, ваш пинг растёт.",
                          ("Попробуйте канал %s — на нём меньше всего соседей." % free) if free else
                          "Смените канал в настройках роутера на менее загруженный."))
        elif nb:
            out.append(_c("info", "wifi", "Соседних сетей рядом: %d, на вашем канале: %d" % (len(nb), len(strong)),
                          "Загруженность эфира невысокая."))
    if wifi.get("redacted"):
        out.append(_c("info", "wifi", "macOS скрывает имя сети",
                      "Начиная с macOS 14.4 имя сети (SSID) доступно приложениям только с разрешением на геолокацию. "
                      "Остальные параметры Wi-Fi получены полностью."))
    return out


def suggest_channel(neighbors: List[Dict[str, Any]], band: Optional[str]) -> Optional[int]:
    if band == "2.4":
        options = [1, 6, 11]
        load = {c: 0.0 for c in options}
        for n in neighbors:
            if n.get("band") != "2.4" or n.get("channel") is None:
                continue
            w = 1.0 if (n.get("rssi") or -70) > -70 else 0.5
            for c in options:
                if abs(n["channel"] - c) < 5:
                    load[c] += w
        return min(options, key=lambda c: load[c])
    if band == "5":
        options = [36, 40, 44, 48, 149, 153, 157, 161]
        load = {c: 0 for c in options}
        for n in neighbors:
            if n.get("band") == "5" and n.get("channel") in load:
                load[n["channel"]] += 1
        return min(options, key=lambda c: load[c])
    return None


# ----------------------------------------------------------------------------- скорость

def analyze_speed(speed: Dict[str, Any], base: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    cf = speed.get("cloudflare") or {}
    apple = speed.get("apple") or {}
    d = (cf.get("download") or {}).get("mbps") or {}
    u = (cf.get("upload") or {}).get("mbps") or {}
    lat = cf.get("latency") or {}
    idle = (lat.get("idle") or {}).get("median")
    ld = ((cf.get("download") or {}).get("latency") or {}).get("median")
    lu = ((cf.get("upload") or {}).get("latency") or {}).get("median")
    inc_d = (ld - idle) if (ld is not None and idle is not None) else None
    inc_u = (lu - idle) if (lu is not None and idle is not None) else None
    g_d, g_u = grade_for_increase(inc_d), grade_for_increase(inc_u)
    grade = worse_grade(g_d, g_u)
    summary = {"download": d.get("mean"), "upload": u.get("mean"), "idle": idle, "loaded_download": ld,
               "loaded_upload": lu, "increase_download": inc_d, "increase_upload": inc_u,
               "grade_download": g_d, "grade_upload": g_u, "grade": grade,
               "rpm": int(round(60000 / max(ld or 0, lu or 0))) if (ld or lu) else None,
               "stability_download": d.get("stability"), "stability_upload": u.get("stability")}
    if d.get("mean") is not None:
        txt = "Среднее %s, пик %s, медиана по секундам %s, p95 %s." % (mbps(d.get("mean")), mbps(d.get("peak")),
                                                                     mbps(d.get("median")), mbps(d.get("p95")))
        lvl = "good" if d["mean"] >= 50 else ("ok" if d["mean"] >= 15 else "warn")
        out.append(_c("good" if lvl == "good" else ("info" if lvl == "ok" else "warn"), "speed",
                      "Скачивание: %s" % mbps(d["mean"]), txt,
                      None if lvl != "warn" else "Для 4K-видео и быстрых загрузок игр нужно от 25–50 Мбит/с."))
        if d.get("stability") is not None and d["stability"] < 60:
            out.append(_c("warn", "speed", "Скорость скачивания скачет (стабильность %d%%)" % d["stability"],
                          "За секунды теста скорость менялась сильнее, чем обычно: так бывает при помехах Wi-Fi или "
                          "перегрузке сети провайдера в часы пик.", "Сравните с тестом по кабелю и в другое время суток."))
    if u.get("mean") is not None:
        out.append(_c("good" if u["mean"] >= 20 else ("info" if u["mean"] >= 5 else "warn"), "speed",
                      "Отдача: %s" % mbps(u["mean"]),
                      "Среднее %s, пик %s, медиана %s, p95 %s." % (mbps(u.get("mean")), mbps(u.get("peak")),
                                                                  mbps(u.get("median")), mbps(u.get("p95"))),
                      "Для стримов и видеозвонков в HD нужна отдача хотя бы 5–8 Мбит/с." if u["mean"] < 5 else None))
    for key, title in (("download", "Скачивание не измерено"), ("upload", "Отдача не измерена")):
        x = cf.get(key) or {}
        if x and not x.get("bytes") and x.get("errors"):
            out.append(_c("warn", "speed", title, "Причина: %s. Другое направление и пинг измерены нормально." % "; ".join(x["errors"][:2]),
                          "Повторите тест или выберите другой сервер: кнопка «Сервер» на экране «Скорость»."))
    if grade:
        worst_inc = max([x for x in (inc_d, inc_u) if x is not None], default=0)
        direction = "скачивании" if (inc_d or 0) >= (inc_u or 0) else "отдаче"
        if GRADE_ORDER[grade] <= GRADE_ORDER["A"]:
            out.append(_c("good", "bufferbloat", "Bufferbloat: оценка %s" % grade,
                          "Под нагрузкой пинг вырос всего на %s — роутер не копит очередь пакетов. "
                          "Загрузки в фоне почти не мешают играм." % ms(worst_inc)))
        elif GRADE_ORDER[grade] <= GRADE_ORDER["B"]:
            out.append(_c("info", "bufferbloat", "Bufferbloat: оценка %s" % grade,
                          "При %s пинг вырастает на %s. Терпимо, но в соревновательных играх загрузки в фоне будут "
                          "заметны." % (direction, ms(worst_inc)),
                          "Если роутер умеет SQM/Smart Queue (fq_codel, CAKE) или «адаптивный QoS» — включите его."))
        else:
            local = _local_bloat(cf)
            out.append(_c("bad", "bufferbloat", "Bufferbloat: оценка %s — пинг растёт на %s при %s" % (grade, ms(worst_inc), direction),
                          "Когда канал загружен, пакеты стоят в очереди в буфере %s, и каждый пакет игры ждёт своей "
                          "очереди. Отсюда лаги, когда кто-то дома смотрит видео, качает обновление или отправляет файлы."
                          % ("Wi-Fi/роутера (задержка растёт уже до роутера)" if local else "модема/роутера на выходе в интернет"),
                          "Включите на роутере SQM / Smart Queue Management (fq_codel или CAKE) и задайте лимит ~90%% от "
                          "измеренной скорости (%s на скачивание, %s на отдачу). Если такой функции нет — ограничьте скорость загрузок "
                          "в Steam/Epic/торренте и не запускайте облачные бэкапы во время игры."
                          % (mbps((d.get("mean") or 0) * 0.9), mbps((u.get("mean") or 0) * 0.9))))
    for direction, key in (("скачивании", "download"), ("отдаче", "upload")):
        loss = (cf.get(key) or {}).get("icmp_loss")
        if loss is not None and loss >= 2:
            out.append(_c("warn", "bufferbloat", "Потери пакетов при %s: %s" % (direction, pct(loss)),
                          "Под нагрузкой роутер или линия начинают отбрасывать пакеты — в игре это рывки и «телепорты».",
                          "Помогает SQM/QoS на роутере и ограничение скорости фоновых загрузок."))
    if apple.get("dl_mbps") and d.get("mean"):
        diff = abs(apple["dl_mbps"] - d["mean"]) / max(apple["dl_mbps"], d["mean"])
        if diff > 0.35:
            prov = "Speedtest" if (cf.get("server") or {}).get("provider") == "ookla" else "Cloudflare"
            out.append(_c("info", "speed", "%s и Apple показали разную скорость (%s и %s)" % (prov, mbps(d["mean"]), mbps(apple["dl_mbps"])),
                          "Тесты идут к разным серверам: разница больше 35%% обычно означает, что маршрут провайдера к одной "
                          "из сетей загружен, или скорость колебалась во время замеров."))
    return out, summary


def _local_bloat(cf: Dict[str, Any]) -> bool:
    """Растёт ли под нагрузкой пинг уже до роутера (значит, очередь в Wi-Fi/роутере)."""
    gw_idle = ((cf.get("gateway_idle") or {}).get("median"))
    for key in ("download", "upload"):
        gw = ((cf.get(key) or {}).get("gateway") or {}).get("median")
        if gw is not None and gw_idle is not None and gw - gw_idle > 30:
            return True
    return False


# ----------------------------------------------------------------------------- что потянет / сколько качать

def capabilities(speed_summary: Dict[str, Any], best_game_ping: Optional[float], best_cloud_ping: Optional[float],
                 jitter: Optional[float], loss: Optional[float], games_tested: bool = True) -> List[Dict[str, Any]]:
    """games_tested=False: в этом тесте игровые серверы не пинговались (тест скорости), о пинге судить нельзя."""
    d = speed_summary.get("download")
    u = speed_summary.get("upload")
    grade = speed_summary.get("grade")
    g_bad = grade is not None and GRADE_ORDER.get(grade, 0) >= GRADE_ORDER["C"]
    bloat = "bufferbloat %s" % grade if g_bad else ""
    rows = []

    def row(name, ok, warn, reason_ok, reason_bad, need):
        verdict = "ok" if ok else ("warn" if warn else "bad")
        rows.append({"activity": name, "verdict": verdict, "need": need, "reason": reason_ok if ok else reason_bad})

    def skip(name, need, reason):
        rows.append({"activity": name, "verdict": "skip", "need": need, "reason": reason})

    def lacks(enough, low, high, *hurts):
        """Чего не хватает: скорости (low) или, когда её достаточно (high), мешает что-то другое."""
        return "%s, мешает %s" % (high, " и ".join(x for x in hurts if x)) if enough else low

    gp = best_game_ping
    if gp is None and not games_tested:
        why = "пинг до игр в этом тесте не измерялся, его покажет «Общий тест»"
        skip("Соревновательные онлайн-игры", "пинг ≤ 60 мс, без потерь, bufferbloat не хуже B", why + ("; уже мешает %s" % bloat if bloat else ""))
        skip("Казуальные игры, MMO, стратегии", "пинг ≤ 120 мс", why)
    else:
        said = "пинг %s" % ms(gp) if gp is not None else "нет ответа от игровых серверов"
        lost = ", потери %s" % pct(loss) if (loss or 0) >= 1 else ""
        row("Соревновательные онлайн-игры", gp is not None and gp <= 60 and not g_bad and (loss or 0) < 1 and (jitter or 0) <= 10,
            gp is not None and gp <= 100, "пинг до ближайших игровых серверов %s, стабильно" % ms(gp),
            said + (", %s" % bloat if bloat else "") + (", джиттер %s" % ms(jitter) if (jitter or 0) > 10 else "") + lost,
            "пинг ≤ 60 мс, без потерь, bufferbloat не хуже B")
        row("Казуальные игры, MMO, стратегии", gp is not None and gp <= 120 and (loss or 0) < 3, gp is not None and gp <= 180,
            "пинг %s — достаточно" % ms(gp), said + lost, "пинг ≤ 120 мс")
    cp = best_cloud_ping if best_cloud_ping is not None else gp

    def cloud(name, need_d, warn_d):
        need, enough = "≥ %d Мбит/с, пинг ≤ 40 мс" % need_d, (d or 0) >= need_d
        if cp is None and not games_tested and enough and not g_bad:
            skip(name, need, "скорости хватает (%s), а пинг до дата-центров измерит «Общий тест»" % mbps(d))
            return
        far = cp if cp is not None else (999 if games_tested else 0)
        row(name, enough and far <= 40 and not g_bad, (d or 0) >= warn_d and far <= 80, "%s и пинг до дата-центров %s" % (mbps(d), ms(cp)),
            lacks(enough, "нужно ≥ %d Мбит/с, сейчас %s" % (need_d, mbps(d)), "скорости хватает (%s)" % mbps(d),
                  ("пинг %s" % ms(cp) if cp is not None else "нет ответа от дата-центров") if far > 40 else "", bloat), need)

    cloud("Облачный гейминг 1080p (GeForce NOW, Xbox Cloud)", 25, 15)
    cloud("Облачный гейминг 4K", 45, 35)
    row("Видео 4K (YouTube, Netflix)", (d or 0) >= 25, (d or 0) >= 15, "%s — с запасом" % mbps(d),
        "для 4K нужно ≥ 25 Мбит/с, сейчас %s" % mbps(d), "≥ 25 Мбит/с")
    row("Видео Full HD", (d or 0) >= 8, (d or 0) >= 5, "%s — с запасом" % mbps(d), "сейчас %s" % mbps(d), "≥ 5–8 Мбит/с")
    both = (u or 0) >= 4 and (d or 0) >= 4
    row("Видеозвонки HD (Zoom, Discord, FaceTime)", both and not g_bad, (u or 0) >= 2 and (d or 0) >= 2, "отдача %s" % mbps(u),
        lacks(both, "нужно ≥ 4 Мбит/с в обе стороны, сейчас %s / %s" % (mbps(d), mbps(u)), "скорости хватает (отдача %s)" % mbps(u), bloat),
        "≥ 4 Мбит/с в обе стороны")
    row("Стрим на Twitch/YouTube 1080p60", (u or 0) >= 9 and not g_bad, (u or 0) >= 5, "отдача %s — хватит на 6000 кбит/с" % mbps(u),
        lacks((u or 0) >= 9, "нужно ≥ 9 Мбит/с отдачи, сейчас %s" % mbps(u), "отдачи хватает (%s)" % mbps(u), bloat), "отдача ≥ 9 Мбит/с")
    family = (d or 0) >= 50 and (u or 0) >= 10
    row("Вся семья одновременно (4K + игра + звонок)", family and not g_bad, (d or 0) >= 30 and (u or 0) >= 5, "запаса хватает",
        lacks(family, "нужно ≥ 50/10 Мбит/с, сейчас %s / %s" % (mbps(d), mbps(u)), "скорости хватает (%s / %s)" % (mbps(d), mbps(u)), bloat),
        "≥ 50/10 Мбит/с и bufferbloat не хуже B")
    return rows


DOWNLOAD_ITEMS = [
    ("Файл 1 ГБ", 1.0),
    ("Обновление игры (~5 ГБ)", 5.0),
    ("Обновление macOS (~13 ГБ)", 13.0),
    ("Фильм 4K (~20 ГБ)", 20.0),
    ("Counter-Strike 2 целиком (~35 ГБ)", 35.0),
    ("Fortnite целиком (~40 ГБ)", 40.0),
    ("Call of Duty целиком (~150 ГБ)", 150.0),
]
UPLOAD_ITEMS = [
    ("100 фото (~0,5 ГБ)", 0.5),
    ("Видео 1 ГБ на YouTube", 1.0),
    ("Резервная копия 10 ГБ в iCloud", 10.0),
]


def transfer_times(speed_summary: Dict[str, Any], sustained_down: Optional[float], sustained_up: Optional[float]) -> Dict[str, Any]:
    """Время передачи типичных объёмов. Берём устойчивую скорость (медиану по секундам) с поправкой 10%
    на служебный трафик — так оценка ближе к тому, что покажет Steam/Epic."""
    def rows(items, rate):
        out = []
        for name, gb in items:
            if not rate:
                out.append({"item": name, "size_gb": gb, "seconds": None, "text": "—"})
                continue
            sec = gb * 8000 / (rate * 0.9)
            out.append({"item": name, "size_gb": gb, "seconds": round(sec), "text": duration_text(sec)})
        return out
    down = sustained_down or speed_summary.get("download")
    up = sustained_up or speed_summary.get("upload")
    return {"download": rows(DOWNLOAD_ITEMS, down), "upload": rows(UPLOAD_ITEMS, up),
            "mb_per_s_down": round(down * 0.9 / 8, 1) if down else None,
            "mb_per_s_up": round(up * 0.9 / 8, 1) if up else None}


# ----------------------------------------------------------------------------- прочее

def analyze_extras(extras: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    dns = extras.get("dns") or {}
    res = dns.get("resolvers") or {}
    if res:
        sys_r = [r for r in res.values() if r.get("system") and (r.get("warm") or {}).get("median") is not None]
        pub = [(ip, r) for ip, r in res.items() if not r.get("system") and (r.get("warm") or {}).get("median") is not None]
        best = min(pub, key=lambda x: x[1]["warm"]["median"]) if pub else None
        if sys_r and best:
            s = sys_r[0]
            sm, bm = s["warm"]["median"], best[1]["warm"]["median"]
            if sm > 2 * bm and sm - bm > 15:
                out.append(_c("warn", "dns", "DNS провайдера медленный: %s против %s у %s" % (ms(sm), ms(bm), best[1]["label"]),
                              "DNS не влияет на пинг в матче, но замедляет открытие сайтов, запуск лаунчеров и подбор серверов.",
                              "Укажите DNS %s в Системных настройках → Сеть → Подробнее → DNS (или в роутере)." % best[0]))
            else:
                out.append(_c("good", "dns", "DNS отвечает быстро: %s" % ms(sm),
                              "Системный DNS не уступает публичным резолверам."))
        hij = [r["label"] for r in res.values() if r.get("nxdomain_hijack")]
        if hij:
            out.append(_c("warn", "dns", "DNS подменяет несуществующие адреса (%s)" % ", ".join(hij),
                          "Вместо ошибки «нет такого сайта» резолвер возвращает свой адрес (обычно страницу с рекламой). "
                          "Это может ломать некоторые программы.", "Используйте 1.1.1.1 или 8.8.8.8."))
        fails = [r["label"] for r in res.values() if (r.get("failures") or 0) >= 3]
        if fails:
            out.append(_c("warn", "dns", "DNS-серверы не отвечают на часть запросов: %s" % ", ".join(fails),
                          "Это бывает, если провайдер блокирует сторонние DNS или сеть теряет UDP-пакеты."))
    mtu = extras.get("mtu") or {}
    if mtu.get("mtu"):
        if mtu["mtu"] >= 1500:
            out.append(_c("good", "mtu", "MTU 1500 — без ограничений", "Пакеты максимального размера проходят без фрагментации."))
        elif mtu["mtu"] >= 1480:
            out.append(_c("info", "mtu", "MTU %d" % mtu["mtu"], "Похоже на PPPoE или туннель провайдера — это нормально."))
        else:
            out.append(_c("warn", "mtu", "MTU всего %d" % mtu["mtu"],
                          "Маленький MTU часто бывает из-за VPN или туннеля. Если сайты или игры «подвисают» на загрузке, "
                          "причина может быть здесь.", "Проверьте, не включён ли VPN; при PPPoE в роутере обычно ставят 1492."))
    v6 = extras.get("ipv6") or {}
    if v6:
        if v6.get("available"):
            out.append(_c("info", "ipv6", "IPv6 работает", "Провайдер выдаёт IPv6%s." % ((" (%s)" % v6["ip"]) if v6.get("ip") else "")))
        else:
            out.append(_c("info", "ipv6", "IPv6 нет", "Для игр это не важно: все игровые серверы доступны по IPv4."))
    tr = extras.get("traceroute") or {}
    an = tr.get("analysis") or {}
    if an.get("biggest_jump") and an["biggest_jump"]["jump"] >= 25:
        j = an["biggest_jump"]
        where = ("на первом шаге — то есть в Wi-Fi/роутере" if j["hop"] <= 1 else
                 "на участке провайдера" if j["hop"] <= 3 else "дальше, в магистральной сети")
        out.append(_c("info", "traceroute", "Самый большой скачок задержки — на %d-м узле (+%s)" % (j["hop"], ms(j["jump"])),
                      "Маршрут до 1.1.1.1: задержка прибавляется %s (%s)." % (where, j.get("ip") or "узел без ответа")))
    return out


# ----------------------------------------------------------------------------- Wi-Fi: подробный разбор

CH24 = list(range(1, 14))
CH5 = [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 149, 153, 157, 161, 165]
DFS = set(range(52, 145))


def _score(v: Optional[float], lo: float, hi: float) -> Optional[float]:
    if v is None:
        return None
    return max(0.0, min(100.0, (v - lo) / (hi - lo) * 100))


def wifi_report(wifi: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Качество сигнала (0–100), занятость каналов соседями и лучший канал для 2,4 и 5 ГГц."""
    if not wifi or not wifi.get("connected"):
        return None
    rssi, noise = wifi.get("rssi"), wifi.get("noise")
    snr = wifi.get("snr") if wifi.get("snr") is not None else (rssi - noise if rssi is not None and noise is not None else None)
    parts = [x for x in (_score(rssi, -90, -50), _score(snr, 10, 40)) if x is not None]
    quality = round(sum(parts) / len(parts)) if parts else None
    # Слово — худшее из двух: силы сигнала и качества вместе с шумом. Так оно не спорит с выводами.
    word = None if quality is None else SIGNAL_WORDS[0 if quality >= 80 else 1 if quality >= 60 else 2 if quality >= 40 else 3]
    label = word if word is None or rssi is None else max(word, signal_word(rssi), key=SIGNAL_WORDS.index)
    band, ch = wifi.get("band"), wifi.get("channel")
    nb = [n for n in (wifi.get("neighbors") or []) if n.get("channel") is not None]
    occ: Dict[str, List[Dict[str, Any]]] = {}
    for b, chans in (("2.4", CH24), ("5", CH5)):
        rows = []
        for c in chans:
            same = [n for n in nb if n.get("band") == b and n["channel"] == c]
            # на 2,4 ГГц соседние каналы перекрываются (±4) — считаем их помехой с половинным весом
            near = [n for n in nb if b == "2.4" and n.get("band") == b and 0 < abs(n["channel"] - c) < 5]
            load = sum(1.0 if (n.get("rssi") or -75) > -70 else 0.5 for n in same) + 0.5 * len(near)
            if same or near or (band == b and ch == c) or c in (1, 6, 11, 36, 40, 44, 48, 149, 153, 157, 161):
                rows.append({"ch": c, "n": len(same), "strong": sum(1 for n in same if (n.get("rssi") or -90) > -70),
                             "load": round(load, 1), "mine": band == b and ch == c, "dfs": b == "5" and c in DFS})
        occ[b] = rows
    rec = {"2.4": suggest_channel(nb, "2.4"), "5": suggest_channel(nb, "5")}
    tips: List[str] = []
    if quality is not None and quality < 60:
        tips.append("Сигнал %s: подойдите ближе к роутеру или уберите преграды (стены, зеркала, аквариум)." % label)
    if band == "2.4":
        tips.append("Вы на 2,4 ГГц — для игр лучше 5 ГГц (меньше помех и соседей).")
    if band and ch and rec.get(band) and rec[band] != ch:
        mine = next((r for r in occ.get(band, []) if r["mine"]), None)
        best = next((r for r in occ.get(band, []) if r["ch"] == rec[band]), None)
        if mine and best and mine["load"] - best["load"] >= 1:
            tips.append("Смените канал роутера %s → %s: на вашем канале нагрузка от соседей %s, на %s — %s." % (
                ch, rec[band], num(mine["load"]), rec[band], num(best["load"])))
    if wifi.get("width") and band == "5" and wifi["width"] < 80:
        tips.append("Ширина канала %d МГц — на 5 ГГц можно 80 МГц, если соседей мало." % wifi["width"])
    return {"quality": quality, "label": label, "rssi": rssi, "noise": noise, "snr": snr, "band": band,
            "channel": ch, "width": wifi.get("width"), "tx_rate": wifi.get("tx_rate"), "phy": wifi.get("phy"),
            "ssid": None if wifi.get("redacted") or str(wifi.get("ssid") or "").startswith("<") else wifi.get("ssid"),
            "neighbors": len(nb), "occupancy": occ, "recommend": rec, "tips": tips}

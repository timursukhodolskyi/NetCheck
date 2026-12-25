"""«Подробный разбор»: каждая метрика — значение, оценка и объяснение простыми словами.

Выводы (analysis.conclusions) говорят, ЧТО не так; разбор объясняет, ЧТО ЗНАЧИТ каждое число
и на что его хватает: игры, стримы, видеозвонки, загрузки.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .stats import median
from .verdict import _plural


def _num(v: float) -> str:
    """До десяти: один знак после запятой, дальше целые."""
    return ("%.1f" % v).replace(".", ",") if v < 10 else "%d" % round(v)


def _ms(v: Optional[float]) -> str:
    return "—" if v is None else _num(v) + " мс"


def _mb(v: Optional[float]) -> str:
    return "—" if v is None else _num(v) + " Мбит/с"


def _item(name: str, value: str, level: str, text: str) -> Dict[str, str]:
    return {"name": name, "value": value, "level": level, "text": text}


def _dur(sec: float) -> str:
    if sec < 90:
        return "%d с" % round(sec)
    if sec < 5400:
        return "%d мин" % round(sec / 60)
    return _num(sec / 3600) + " ч"


def build(result: Dict[str, Any], analysis: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    sp = analysis.get("speed") or {}
    base = result.get("base") or {}

    def st(k):
        v = base.get(k) or {}
        return v.get("stats") or {}
    # ---------------------------------------------------------------- задержка
    items = []
    gw = st("gateway")
    if gw.get("recv"):
        m, j = gw.get("median"), gw.get("jitter")
        lvl = "good" if (m or 99) < 5 and (j or 0) < 3 else "warn" if (m or 99) < 20 else "bad"
        items.append(_item("До роутера", "%s, разброс %s" % (_ms(m), _ms(j)), lvl,
                           "Это ваш Wi-Fi или кабель — первый участок пути. По кабелю норма 1 мс, по хорошему Wi-Fi — до 5 мс "
                           "с разбросом до 3 мс. Больше — помехи, далеко от роутера или роутер занят чем-то ещё; "
                           "этот разброс добавляется к пингу в любой игре."))
    inet = [s for s in (st("1.1.1.1"), st("8.8.8.8")) if s.get("recv")]
    if inet:
        m = median([s["median"] for s in inet if s.get("median") is not None])
        j = max(s.get("jitter") or 0 for s in inet)
        loss = max(s.get("loss") or 0 for s in inet)
        lvl = "good" if m is not None and m < 25 else "warn" if m is not None and m < 60 else "bad"
        items.append(_item("До интернета (1.1.1.1 / 8.8.8.8)", _ms(m), lvl,
                           "Время до ближайших узлов Cloudflare и Google — нижняя граница пинга до чего угодно в интернете. "
                           "До 20 мс — отлично, 20–40 — нормально, больше 60 — далеко или перегруженный провайдер."))
        lvl = "good" if j < 5 else "warn" if j < 15 else "bad"
        items.append(_item("Джиттер (разброс пинга)", _ms(j), lvl,
                           "Насколько пинг «скачет» от пакета к пакету. Для игр джиттер важнее самого пинга: "
                           "до 5 мс незаметен, 5–15 — редкие подтормаживания, больше 15 — рывки и «телепорты» противников."))
        lvl = "good" if loss == 0 else "warn" if loss < 2 else "bad"
        items.append(_item("Потери пакетов", "%s%%" % (("%.1f" % loss).replace(".", ",")), lvl,
                           "Пакет, который не дошёл, в игре — это пропущенный выстрел или откат позиции. Норма — 0%; "
                           "даже 1–2% уже заметны в шутерах. Потери до роутера — Wi-Fi, дальше — провайдер."))
    games = analysis.get("games") or []
    best = [dict(g["best"], game=g.get("name")) for g in games if g.get("best")]
    if best:
        b = min(best, key=lambda x: x["median"])
        items.append(_item("Лучший игровой сервер", "%s, %s — %s" % (b.get("game") or "", b["name"], _ms(b["median"])),
                           "good" if b["median"] < 40 else "warn" if b["median"] < 80 else "bad",
                           "Пинг до ближайшего сервера из выбранных игр. Для шутеров хорошо до 60 мс, для MOBA — до 80, "
                           "для MMO и мобильных — до 100. Чем дальше дата-центр, тем больше пинг: ~1 мс на каждые 100 км пути."))
    if items:
        out.append({"title": "Задержка", "items": items})
    # ---------------------------------------------------------------- скорость
    items = []
    d, u = sp.get("download"), sp.get("upload")
    if d is not None:
        streams4k = int(d // 25)
        game100 = 100 * 8000 / d if d else None
        items.append(_item("Скачивание", _mb(d), "good" if d >= 100 else "warn" if d >= 25 else "bad",
                           "Хватит на %s. Игра на 100 ГБ скачается примерно за %s "
                           "(без учёта скорости сервера магазина). Для самой игры по сети скорость почти не важна — "
                           "онлайн-матч использует меньше 1 Мбит/с." % (
                               ("%d %s 4K одновременно (≈25 Мбит/с каждый)" % (streams4k, _plural(streams4k, "поток", "потока", "потоков"))) if streams4k >= 2
                               else ("один поток 4K (≈25 Мбит/с)" if streams4k == 1 else "видео в HD, но не в 4K: ему нужно ≈25 Мбит/с"),
                               _dur(game100) if game100 else "—")))
    if u is not None:
        items.append(_item("Отдача", _mb(u), "good" if u >= 20 else "warn" if u >= 6 else "bad",
                           "Нужна для стримов, видеозвонков и облачных бэкапов. Стрим 1080p60 на Twitch — 6–8 Мбит/с, "
                           "видеозвонок HD — 3–4 Мбит/с. Если отдача занята (бэкап, торрент), пинг в играх растёт сильнее всего."))
    for key, name in (("stability_download", "Стабильность скачивания"), ("stability_upload", "Стабильность отдачи")):
        v = sp.get(key)
        if v is not None:
            items.append(_item(name, "%d%%" % round(v), "good" if v >= 85 else "warn" if v >= 65 else "bad",
                               "Насколько ровно шла скорость по секундам (100% — идеально ровно). Ниже 70% — скорость "
                               "«пилит»: делится с кем-то дома, Wi-Fi теряет пакеты или провайдер ограничивает поток."))
    if sp.get("grade"):
        inc = max([x for x in (sp.get("increase_download"), sp.get("increase_upload")) if x is not None], default=None)
        g = sp["grade"]
        items.append(_item("Bufferbloat (пинг под нагрузкой)", "оценка %s, +%s" % (g, _ms(inc)),
                           "good" if g in ("A+", "A") else "warn" if g in ("B", "C") else "bad",
                           "Насколько растёт пинг, когда канал загружен: кто-то смотрит видео или качает обновление. "
                           "A — почти не растёт, C — играть мешает, D–F — лаги гарантированы. Лечится SQM/QoS на роутере "
                           "(fq_codel/CAKE), а не более дорогим тарифом."))
    if sp.get("rpm"):
        items.append(_item("Отзывчивость (RPM)", str(sp["rpm"]), "good" if sp["rpm"] >= 800 else "warn" if sp["rpm"] >= 300 else "bad",
                           "Сколько «туда-обратно» сеть успевает за минуту под нагрузкой (метрика Apple). Больше 800 — "
                           "отлично, меньше 300 — интерфейсы и игры ощутимо «тупят», когда сеть занята."))
    if items:
        out.append({"title": "Скорость", "items": items})
    # ---------------------------------------------------------------- сравнение серверов
    cmp_ = (result.get("speed") or {}).get("compare") or {}
    ok = [r for r in cmp_.get("rows") or [] if r.get("down")]
    if len(ok) >= 2:
        hi = max(ok, key=lambda r: r["down"])
        lo = min(ok, key=lambda r: r["down"])
        spread = cmp_.get("spread") or 0
        out.append({"title": "Направления", "items": [_item(
            "Разброс между серверами", "%d%%: от %s (%s) до %s (%s)" % (spread, _mb(lo["down"]), lo["name"], _mb(hi["down"]), hi["name"]),
            "good" if spread < 30 else "warn" if spread < 60 else "bad",
            "Одна и та же линия до разных городов и дата-центров. Маленький разброс — провайдер хорошо связан со всей "
            "Европой; большой — к части направлений канал узкий (стыки операторов), и скорость скачивания игр и "
            "пинг будут зависеть от того, где стоит сервер.")]})
    # ---------------------------------------------------------------- маршруты
    items = []
    for r in result.get("routes") or []:
        a = r.get("analysis") or {}
        v = a.get("verdict")
        if v:
            items.append(_item(r.get("label") or r.get("host"), _ms(a.get("total")), "warn" if v["segment"] in ("home", "isp") and
                               (a["segments"].get(v["segment"]) or 0) > 15 else "info",
                               v["title"] + ". " + v["text"] + ((" " + v["jump"] + ".") if v.get("jump") else "")))
    if items:
        out.append({"title": "Маршрут до игр", "items": items})
    # ---------------------------------------------------------------- Wi-Fi
    w = analysis.get("wifi")
    if w:
        items = [_item("Сигнал Wi-Fi", "%s/100 (%s), %s дБм, сигнал/шум %s дБ" % (
            w.get("quality") if w.get("quality") is not None else "—", w.get("label") or "—",
            w.get("rssi") if w.get("rssi") is not None else "—", w.get("snr") if w.get("snr") is not None else "—"),
            "good" if (w.get("quality") or 0) >= 60 else "warn" if (w.get("quality") or 0) >= 40 else "bad",
            "Уровень сигнала (RSSI): −50 дБм — отлично, −67 — граница для стабильных игр и звонков, ниже −75 — "
            "обрывы и рост пинга. Сигнал/шум выше 25 дБ — чисто, ниже 15 — эфир зашумлён.")]
        if w.get("channel"):
            items.append(_item("Канал", "%s (%s ГГц%s), соседних сетей: %d" % (
                w["channel"], w.get("band") or "?", (", %d МГц" % w["width"]) if w.get("width") else "", w.get("neighbors") or 0),
                "info", "Сети на одном канале делят эфир по очереди. Лучшие каналы сейчас: 2,4 ГГц — %s, 5 ГГц — %s." % (
                    (w.get("recommend") or {}).get("2.4") or "—", (w.get("recommend") or {}).get("5") or "—")))
        out.append({"title": "Wi-Fi", "items": items})
    return out

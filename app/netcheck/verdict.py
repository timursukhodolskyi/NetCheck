"""Форматирование чисел и пороги оценок (общие для анализа и советов)."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Optional, Tuple

KIND_PRIORITY = {"game": 0, "relay": 0, "login": 2, "proxy": 3, "cloud": 3}
GRADES = [("A+", 5), ("A", 30), ("B", 60), ("C", 200), ("D", 400), ("F", float("inf"))]
GRADE_ORDER = {g: i for i, (g, _) in enumerate(GRADES)}


def ms(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return "%d мс" % round(v) if v >= 10 else ("%.1f мс" % v).replace(".", ",")


def mbps(v: Optional[float]) -> str:
    if v is None:
        return "—"
    if v >= 100:
        return "%d Мбит/с" % round(v)
    return ("%.1f Мбит/с" % v).replace(".", ",")


def num(v: Any) -> str:
    """Число для текста: запятая вместо точки, без хвоста «,0», со знаком «−»; нет значения — прочерк."""
    if v is None or v == "":
        return "—"
    if isinstance(v, float):
        v = "%.1f" % v
        v = v[:-2] if v.endswith(".0") else v
    return str(v).replace(".", ",").replace("-", "−")


def pct(v: Optional[float]) -> str:
    return "—" if v is None else num(v) + "%"


SIGNAL_WORDS = ("отличный", "хороший", "средний", "слабый")


def signal_word(rssi: float) -> str:
    """Сила сигнала Wi-Fi одним словом: одна шкала для выводов, разбора и раздела «Подключение» (там она в system.js)."""
    return SIGNAL_WORDS[0 if rssi >= -55 else 1 if rssi >= -67 else 2 if rssi >= -75 else 3]


def duration_text(seconds: float) -> str:
    if seconds is None or math.isinf(seconds):
        return "—"
    s = int(round(seconds))
    if s < 60:
        return "%d с" % max(1, s)
    m, s = divmod(s, 60)
    if m < 60:
        return "%d мин %d с" % (m, s) if s and m < 10 else "%d мин" % (m + (1 if s >= 30 else 0))
    h, m = divmod(m, 60)
    if h < 24:
        return "%d ч %d мин" % (h, m) if m else "%d ч" % h
    d, h = divmod(h, 24)
    return "%d д %d ч" % (d, h)


def grade_for_increase(increase: Optional[float]) -> Optional[str]:
    if increase is None:
        return None
    for g, limit in GRADES:
        if increase < limit:
            return g
    return "F"


def worse_grade(*grades: Optional[str]) -> Optional[str]:
    gs = [g for g in grades if g]
    if not gs:
        return None
    return max(gs, key=lambda g: GRADE_ORDER.get(g, 0))


# Пороги пинга (мс) для «отлично / хорошо / приемлемо / заметно»; выше — «высокий пинг».
TOLERANCE = {
    "competitive": (30, 60, 90, 130),
    "moba": (40, 80, 120, 160),
    "casual": (60, 100, 150, 220),
    "async": (100, 200, 300, 450),
}
TOLERANCE_TEXT = {
    "competitive": "для соревновательной игры",
    "moba": "для MOBA",
    "casual": "для такой игры",
    "async": "— игра асинхронная, задержка почти не важна",
}


def ping_verdict(med: Optional[float], tolerance: Optional[str] = None) -> Tuple[str, str]:
    """→ (уровень good|ok|warn|bad, текст). Пороги зависят от типа игры."""
    if med is None:
        return "bad", "нет ответа"
    t = TOLERANCE.get(tolerance or "competitive", TOLERANCE["competitive"])
    if med <= t[0]:
        return "good", "отлично"
    if med <= t[1]:
        return "good", "хорошо"
    if med <= t[2]:
        return "ok", "приемлемо"
    if med <= t[3]:
        return "warn", "заметная задержка"
    return "bad", "высокий пинг"


def _c(level: str, area: str, title: str, text: str, advice: Optional[str] = None) -> Dict[str, Any]:
    # проценты — с запятой, как все остальные числа в интерфейсе: «3,3%», а не «3.3%»
    fix = lambda t: re.sub(r"(\d)\.(\d+)%", r"\1,\2%", t) if t else t
    return {"level": level, "area": area, "title": fix(title), "text": fix(text), "advice": fix(advice)}


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many

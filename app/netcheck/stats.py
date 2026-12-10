"""Статистика по замерам: медиана, p95, джиттер, потери, стабильность скорости."""
from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence


def _clean(values: Iterable[Optional[float]]) -> List[float]:
    return [float(v) for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]


def percentile(values: Sequence[float], p: float) -> Optional[float]:
    """Перцентиль с линейной интерполяцией (как numpy.percentile по умолчанию)."""
    vals = sorted(_clean(values))
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    k = (len(vals) - 1) * (p / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return vals[int(k)]
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def median(values: Sequence[float]) -> Optional[float]:
    return percentile(values, 50)


def mean(values: Sequence[float]) -> Optional[float]:
    vals = _clean(values)
    return sum(vals) / len(vals) if vals else None


def stdev(values: Sequence[float]) -> Optional[float]:
    vals = _clean(values)
    if len(vals) < 2:
        return 0.0 if vals else None
    m = sum(vals) / len(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))


def jitter(samples: Sequence[Optional[float]]) -> Optional[float]:
    """Средняя разница между соседними ответами (по порядку отправки, потерянные пропускаются).

    Так джиттер считают игры и большинство тестов скорости (упрощение RFC 3550).
    """
    vals = _clean(samples)
    if len(vals) < 2:
        return 0.0 if vals else None
    diffs = [abs(b - a) for a, b in zip(vals, vals[1:])]
    return sum(diffs) / len(diffs)


def _r(v: Optional[float], nd: int = 1) -> Optional[float]:
    return None if v is None else round(v, nd)


def summarize(samples: Sequence[Optional[float]], sent: Optional[int] = None) -> dict:
    """Сводка по ряду RTT (None = потерянный пакет)."""
    n = len(samples) if sent is None else max(sent, len(samples))
    vals = _clean(samples)
    recv = len(vals)
    loss = (100.0 * (n - recv) / n) if n else None
    return {
        "sent": n,
        "recv": recv,
        "loss": _r(loss, 1),
        "min": _r(min(vals)) if vals else None,
        "median": _r(median(vals)),
        "mean": _r(mean(vals)),
        "p95": _r(percentile(vals, 95)),
        "max": _r(max(vals)) if vals else None,
        "jitter": _r(jitter(samples)),
        "stdev": _r(stdev(vals)),
    }


def throughput_stats(per_interval_mbps: Sequence[float]) -> dict:
    """Сводка по скорости, посчитанной по секундам (или другим равным интервалам)."""
    vals = _clean(per_interval_mbps)
    if not vals:
        return {"peak": None, "mean": None, "median": None, "p95": None, "p5": None, "stability": None, "cv": None}
    m = sum(vals) / len(vals)
    sd = stdev(vals) or 0.0
    cv = (sd / m) if m > 0 else None
    # Стабильность: 100% — скорость не скачет вообще; 0% — разброс не меньше самой скорости.
    stability = None if cv is None else max(0.0, min(100.0, 100.0 * (1.0 - cv)))
    return {
        "peak": _r(max(vals), 2),
        "mean": _r(m, 2),
        "median": _r(median(vals), 2),
        "p95": _r(percentile(vals, 95), 2),
        "p5": _r(percentile(vals, 5), 2),
        "stability": _r(stability, 0),
        "cv": _r(cv, 3),
    }


def bucketize(events: Sequence[tuple], start: float, end: float, width: float) -> List[float]:
    """events = [(t, bytes), ...] → Мбит/с в каждом интервале шириной width секунд."""
    if end <= start or width <= 0:
        return []
    nb = int(math.ceil((end - start) / width))
    buckets = [0.0] * nb
    for t, b in events:
        if t < start or t >= end:
            continue
        idx = min(nb - 1, int((t - start) / width))
        buckets[idx] += b
    # последний интервал может быть неполным
    out = []
    for i, b in enumerate(buckets):
        w = min(width, end - (start + i * width))
        if w <= width * 0.3:  # совсем короткий хвост искажает статистику
            continue
        out.append(b * 8 / w / 1e6)
    return out


def rpm_from_ms(latency_ms: Optional[float]) -> Optional[int]:
    """Round-trips Per Minute — сколько обменов в минуту даёт сеть при такой задержке."""
    if not latency_ms or latency_ms <= 0:
        return None
    return int(round(60000.0 / latency_ms))

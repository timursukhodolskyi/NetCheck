"""«Спросить в Claude»: готовый текст для чата claude.ai (работает по обычной подписке, без ключа API).

Собираем инструкцию + отчёт теста (без IP-адресов) + сводку мониторинга + вопрос. Страница копирует его
в буфер обмена и открывает claude.ai — пользователь вставляет и отправляет.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, Optional

from . import paths

MAX_CHARS = 60_000
INTRO = """Ты — помощник по домашней сети. Ниже отчёт теста программы NetCheck (Mac). Я обычный пользователь и геймер, \
не сетевой инженер. Ответь по-русски, коротко и по делу (3–8 предложений или короткий список), опирайся на числа \
из отчёта и не придумывай замеры, которых в нём нет. «Ориентир» в отчёте — дата-центр в том же городе, а не сам \
сервер игры; «вход/лобби» — не сервер матча. Причины лагов ищи по цепочке: Wi-Fi/роутер → bufferbloat под нагрузкой → \
провайдер → маршрут → далёкий сервер. Советы — конкретные, выполнимые дома, самое действенное сначала."""

_IP4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IP6 = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}\b")


def redact(text: str) -> str:
    """Убираем IP-адреса (внешний IP, адреса в домашней сети) — для ответа они не нужны."""
    return _IP6.sub("[адрес]", _IP4.sub("[адрес]", text))


def monitor_text(monitor: Optional[Dict[str, Any]]) -> str:
    if not monitor or not monitor.get("series"):
        return ""
    lines = ["== Фоновый мониторинг за последние сутки =="]
    for k, pts in monitor["series"].items():
        vals = sorted(v for _, v, _ in pts if v is not None)
        if vals:
            label = (monitor.get("labels") or {}).get(k, k)
            lines.append("  %s: медиана %.0f мс, худшее %.0f мс, замеров %d" % (label, vals[len(vals) // 2], vals[-1], len(pts)))
    for a in (monitor.get("alerts") or [])[:10]:
        lines.append("  скачок %s: %s" % (time.strftime("%d.%m %H:%M", time.localtime(a["t"])), a["text"]))
    return "\n".join(lines) if len(lines) > 1 else ""


def build_prompt(report_text: str, question: str, monitor: Optional[Dict[str, Any]] = None) -> str:
    question = (question or "").strip()[:2000] or "Что в моей сети работает плохо и что исправить в первую очередь?"
    body = redact("\n\n".join(x for x in (report_text, monitor_text(monitor)) if x))[:MAX_CHARS]
    return "%s\n\n<report>\n%s\n</report>\n\nМой вопрос: %s" % (INTRO, body, question)


def forget_old_key() -> None:
    """В 2.3 помощник хранил ключ API — теперь он не нужен: удаляем файл, если остался."""
    try:
        os.remove(os.path.join(paths.data_dir(), "anthropic_key"))
    except OSError:
        pass

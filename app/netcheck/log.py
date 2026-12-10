"""Логирование: файл с ротацией + кольцевой буфер предупреждений и ошибок для интерфейса.

Ошибки не проглатываются молча: всё, что уровня WARNING и выше, попадает и в файл, и в
буфер, который страница показывает пользователю (вкладка «Настройки» → «Журнал»).
"""
from __future__ import annotations

import collections
import logging
import logging.handlers
import os
import threading
import time
import traceback

_LOCK = threading.Lock()
_BUFFER: "collections.deque[dict]" = collections.deque(maxlen=300)
_SEQ = 0

log = logging.getLogger("netcheck")


class _BufferHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - тривиально
        global _SEQ
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(record.msg)
        exc = None
        if record.exc_info:
            exc = "".join(traceback.format_exception(*record.exc_info))[-2000:]
        with _LOCK:
            _SEQ += 1
            _BUFFER.append({
                "id": _SEQ, "time": record.created, "level": record.levelname,
                "where": record.name.replace("netcheck.", ""), "message": msg, "trace": exc,
            })


def setup(log_dir: "str | None" = None, level: int = logging.INFO, to_stderr: bool = True) -> "str | None":
    """Настроить логирование. Возвращает путь к файлу журнала (или None)."""
    root = logging.getLogger("netcheck")
    root.setLevel(logging.DEBUG)
    for h in list(root.handlers):
        root.removeHandler(h)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    path = None
    if log_dir:
        try:
            os.makedirs(log_dir, exist_ok=True)
            path = os.path.join(log_dir, "netcheck.log")
            fh = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            fh.setFormatter(fmt)
            fh.setLevel(logging.DEBUG)
            root.addHandler(fh)
        except OSError as e:  # нет прав на запись — пишем хотя бы в stderr
            path = None
            print("NetCheck: не удалось открыть журнал: %s" % e)
    if to_stderr:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        sh.setLevel(level)
        root.addHandler(sh)
    bh = _BufferHandler()
    bh.setLevel(logging.WARNING)
    root.addHandler(bh)
    root.propagate = False
    return path


def recent(since: int = 0, limit: int = 100) -> list:
    with _LOCK:
        items = [e for e in _BUFFER if e["id"] > since]
    return items[-limit:]


def last_id() -> int:
    with _LOCK:
        return _SEQ


def client_error(message: str, detail: "str | None" = None) -> None:
    """Ошибка JavaScript со страницы — тоже в журнал."""
    logging.getLogger("netcheck.ui").error("%s%s", message[:500], ("\n" + detail[:2000]) if detail else "")


def ts() -> float:
    return time.time()

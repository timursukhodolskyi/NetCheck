"""Где лежат данные, логи и ресурсы приложения."""
from __future__ import annotations

import errno
import os
import sys

from . import APP_NAME, OLD_NAME

PKG_DIR = os.path.dirname(os.path.abspath(__file__))


def is_macos() -> bool:
    """macOS? (NETCHECK_PLATFORM=darwin позволяет прогнать macOS-ветки в симуляции на другой ОС)."""
    return sys.platform == "darwin" or os.environ.get("NETCHECK_PLATFORM") == "darwin"


def _ensure(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def data_dir() -> str:
    """~/Library/Application Support/NetPulse на macOS (можно переопределить NETCHECK_DATA_DIR)."""
    env = os.environ.get("NETCHECK_DATA_DIR")
    if env:
        return _ensure(env)
    if is_macos():
        return _ensure(os.path.expanduser("~/Library/Application Support/" + APP_NAME))
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return _ensure(os.path.join(base, APP_NAME))


def old_data_dir() -> str:
    """Данные прежнего NetCheck. Только читаем, сами её не создаём."""
    env = os.environ.get("NETCHECK_OLD_DATA_DIR")
    if env:
        return env
    if is_macos() and not os.environ.get("NETCHECK_DATA_DIR"):
        return os.path.expanduser("~/Library/Application Support/" + OLD_NAME)
    return ""       # тесты и симуляция: чужие данные не ищем


def old_pulse_settings() -> str:
    """Настройки «Пульса». Только читаем."""
    env = os.environ.get("NETCHECK_OLD_PULSE_PLIST")
    if env:
        return env
    if is_macos() and not os.environ.get("NETCHECK_DATA_DIR"):
        return os.path.expanduser("~/Library/Preferences/app.pulse.monitor.plist")
    return ""


def problem(e: OSError) -> str:
    """Почему не получилось записать или прочитать файл, простыми словами."""
    where = "~/Library/Application Support/" + APP_NAME
    if e.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return "нет права записи в папку данных (%s)" % where
    if e.errno in (errno.ENOSPC, errno.EDQUOT):
        return "на диске кончилось место"
    return "ошибка чтения или записи: %s" % (e.strerror or e)


def history_dir() -> str:
    return _ensure(os.path.join(data_dir(), "history"))


def cache_dir() -> str:
    return _ensure(os.path.join(data_dir(), "cache"))


def log_dir() -> str:
    """~/Library/Logs/NetPulse на macOS — эти логи видно в приложении «Консоль»."""
    env = os.environ.get("NETCHECK_LOG_DIR")
    if env:
        return _ensure(env)
    if is_macos():
        return _ensure(os.path.expanduser("~/Library/Logs/" + APP_NAME))
    return _ensure(os.path.join(data_dir(), "logs"))


def export_dir() -> str:
    """Куда сохранять отчёты, если нет нативного диалога: Загрузки → Рабочий стол → дом."""
    for cand in ("~/Downloads", "~/Desktop", "~"):
        p = os.path.expanduser(cand)
        if os.path.isdir(p) and os.access(p, os.W_OK):
            return p
    return data_dir()


def sensors() -> str:
    """Программа датчиков: её путь передаёт лаунчер. Нет — раздел «Mac» объяснит, почему он пуст."""
    return os.environ.get("NETCHECK_SENSORS") or ""


def web_dir() -> str:
    env = os.environ.get("NETCHECK_WEB_DIR")
    if env:
        return env
    return os.path.join(os.path.dirname(PKG_DIR), "web")


def resource(*parts: str) -> str:
    return os.path.join(PKG_DIR, *parts)

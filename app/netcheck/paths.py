"""Где лежат данные, логи и ресурсы приложения."""
from __future__ import annotations

import os
import sys

PKG_DIR = os.path.dirname(os.path.abspath(__file__))


def is_macos() -> bool:
    """macOS? (NETCHECK_PLATFORM=darwin позволяет прогнать macOS-ветки в симуляции на другой ОС)."""
    return sys.platform == "darwin" or os.environ.get("NETCHECK_PLATFORM") == "darwin"


def _ensure(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def data_dir() -> str:
    """~/Library/Application Support/NetCheck на macOS (можно переопределить NETCHECK_DATA_DIR)."""
    env = os.environ.get("NETCHECK_DATA_DIR")
    if env:
        return _ensure(env)
    if is_macos():
        return _ensure(os.path.expanduser("~/Library/Application Support/NetCheck"))
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return _ensure(os.path.join(base, "NetCheck"))


def history_dir() -> str:
    return _ensure(os.path.join(data_dir(), "history"))


def cache_dir() -> str:
    return _ensure(os.path.join(data_dir(), "cache"))


def log_dir() -> str:
    """~/Library/Logs/NetCheck на macOS — эти логи видно в приложении «Консоль»."""
    env = os.environ.get("NETCHECK_LOG_DIR")
    if env:
        return _ensure(env)
    if is_macos():
        return _ensure(os.path.expanduser("~/Library/Logs/NetCheck"))
    return _ensure(os.path.join(data_dir(), "logs"))


def export_dir() -> str:
    """Куда сохранять отчёты, если нет нативного диалога: Загрузки → Рабочий стол → дом."""
    for cand in ("~/Downloads", "~/Desktop", "~"):
        p = os.path.expanduser(cand)
        if os.path.isdir(p) and os.access(p, os.W_OK):
            return p
    return data_dir()


def web_dir() -> str:
    env = os.environ.get("NETCHECK_WEB_DIR")
    if env:
        return env
    return os.path.join(os.path.dirname(PKG_DIR), "web")


def resource(*parts: str) -> str:
    return os.path.join(PKG_DIR, *parts)

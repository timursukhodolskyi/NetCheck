"""Открывать NetPulse при входе в систему: LaunchAgent, который запускает само приложение.

Программа — это лаунчер, окно и сервер, поэтому SMAppService для неё не подходит. Файл один, выключение его удаляет.
"""
from __future__ import annotations

import logging
import os
import plistlib
from typing import Any, Dict, Optional

from . import APP_NAME

log = logging.getLogger("netcheck.autostart")
LABEL = "local.netpulse.NetPulse.login"


def _agents_dir() -> str:
    return os.environ.get("NETCHECK_AGENTS_DIR") or os.path.expanduser("~/Library/LaunchAgents")


def _path() -> str:
    return os.path.join(_agents_dir(), LABEL + ".plist")


def app_path() -> Optional[str]:
    p = os.environ.get("NETCHECK_APP_PATH") or ""
    return p if p.endswith(".app") and os.path.isdir(p) else None


def state() -> Dict[str, Any]:
    p = app_path()
    reason = None
    if p is None:
        reason = "Автозапуск доступен, когда NetPulse открыт как приложение."
    elif "/AppTranslocation/" in p or p.startswith("/Volumes/"):
        reason = "Перенесите %s в папку «Программы» и откройте оттуда: из временной папки автозапуск не сработает." % APP_NAME
    return {"available": reason is None, "enabled": os.path.isfile(_path()), "reason": reason}


def _write(p: str) -> None:
    os.makedirs(_agents_dir(), exist_ok=True)
    tmp = _path() + ".tmp"
    with open(tmp, "wb") as f:
        plistlib.dump({"Label": LABEL, "ProgramArguments": ["/usr/bin/open", "-g", p, "--args", "--background"],
                       "RunAtLoad": True, "LimitLoadToSessionType": "Aqua"}, f)
    os.replace(tmp, _path())


def set_enabled(on: bool) -> Dict[str, Any]:
    st = state()
    if on:
        if not st["available"]:
            raise ValueError(st["reason"])
        _write(app_path() or "")
    else:
        try:
            os.remove(_path())
        except FileNotFoundError:
            pass
    log.info("автозапуск %s", "включён" if on else "выключен")
    return state()


def refresh() -> None:
    """Приложение перенесли в другую папку — поправить путь в автозапуске."""
    p = app_path()
    if not p or not state()["available"] or not os.path.isfile(_path()):
        return
    try:
        with open(_path(), "rb") as f:
            if p not in (plistlib.load(f).get("ProgramArguments") or []):
                _write(p)
    except (OSError, ValueError, plistlib.InvalidFileException) as e:
        log.warning("автозапуск: %s", e)

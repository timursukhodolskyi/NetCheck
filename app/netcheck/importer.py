"""Перенос данных прежних приложений: история, монитор и настройки NetCheck, внешний вид «Пульса».

Прежние данные только читаются, в них ничего не меняется и не удаляется.
Перенос повторяется при каждом запуске и берёт лишь новое: список перенесённого лежит в import.json,
поэтому запись, удалённая в NetPulse, сама не вернётся.
"""
from __future__ import annotations

import json
import logging
import os
import plistlib
import re
import shutil
import time
from typing import Any, Dict, List

from . import OLD_NAME, history, paths

log = logging.getLogger("netcheck.importer")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.jsonl$")
PULSE_MENU = {"mbCPU": ("mb_cpu", True), "mbGPU": ("mb_gpu", True), "mbMemory": ("mb_memory", True),   # ключ «Пульса»: настройка и значение по умолчанию
              "mbTemp": ("mb_temp", False), "mbPower": ("mb_power", False), "mbNetwork": ("mb_network", False)}


def _state_path() -> str:
    return os.path.join(paths.data_dir(), "import.json")


def load_state() -> Dict[str, Any]:
    try:
        with open(_state_path(), encoding="utf-8") as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def summary() -> Dict[str, Any]:
    """Коротко для экрана настроек."""
    s = load_state()
    return {"results": len(s.get("results") or []), "days": len(s.get("days") or {}), "at": s.get("at"),
            "settings": bool(s.get("settings")), "pulse": bool(s.get("pulse")),
            "pulse_menubar": s.get("pulse_menubar") or []}


def settings() -> None:
    """Настройки: до запуска интерфейса, чтобы он сразу открылся в привычном виде. Делается один раз."""
    state = load_state()
    if state.get("settings_done"):
        return
    old = _old_dir()
    state["settings"] = bool(old) and _settings(old)
    state["pulse"] = _pulse(paths.old_pulse_settings(), state)
    state["settings_done"] = True
    _save_state(state)


def data() -> Dict[str, int]:
    """История и монитор: в фоне, при каждом запуске, только новое. Ошибка одного файла не мешает остальным."""
    done = {"results": 0, "days": 0}
    old = _old_dir()
    if not old:
        return done
    state = load_state()
    done["results"] = _results(os.path.join(old, "history"), state)
    done["days"] = _monitor(os.path.join(old, "monitor"), state)
    if done["results"] or done["days"]:
        state["at"] = round(time.time())
        _save_state(state)
        log.info("перенесено из прежнего приложения: тестов %d, дней монитора %d", done["results"], done["days"])
    return done


def _old_dir() -> str:
    old = paths.old_data_dir()
    return old if old and os.path.isdir(old) and os.path.realpath(old) != os.path.realpath(paths.data_dir()) else ""


def _save_state(state: Dict[str, Any]) -> None:
    try:
        history._atomic_write(_state_path(), state)
    except OSError as e:
        log.warning("перенос: не удалось записать список перенесённого: %s", e)


def _results(src: str, state: Dict[str, Any]) -> int:
    seen: List[str] = [x for x in state.get("results") or [] if isinstance(x, str)]
    known = set(seen)
    try:
        names = sorted(os.listdir(src))
    except OSError:
        return 0
    fresh = [n[:-5] for n in names if n.endswith(".json") and history.valid_id(n[:-5]) and n[:-5] not in known]
    added: List[Dict[str, Any]] = []
    taken = {s.get("id") for s in history.list_results()} if fresh else set()
    for rid in fresh:
        try:
            with open(os.path.join(src, rid + ".json"), encoding="utf-8") as f:
                res = json.load(f)
            if not isinstance(res, dict):
                raise ValueError("не объект")
            here = history.load_result(rid)
            if here is not None and here.get("imported_from") == OLD_NAME:      # прошлый перенос прервали до записи списка
                if rid not in taken:
                    added.append(history.summary_of(here))
                    taken.add(rid)
                seen.append(rid)
                continue
            new = history.unique_id(rid, taken)     # тесты двух приложений в одну секунду не затирают друг друга
            res["id"] = new
            s = (res.get("analysis") or {}).get("history_summary")
            if isinstance(s, dict):
                s["id"] = new
            res["imported_from"] = OLD_NAME
            history._atomic_write(os.path.join(paths.history_dir(), new + ".json"), res)
        except (OSError, ValueError, AttributeError) as e:      # файл могли дописывать: попробуем в следующий раз
            log.warning("перенос: не читается %s: %s", rid, e)
            continue
        added.append(history.summary_of(res))
        taken.add(new)
        seen.append(rid)
    if added:
        history.add_summaries(added)
    if len(seen) > len(known):
        state["results"] = seen
        _save_state(state)
    return len(added)


def _records(path: str) -> Dict[Any, str]:
    out: Dict[Any, str] = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                try:
                    r = json.loads(line)
                    out[(float(r["t"]), str(r["k"]))] = line
                except (ValueError, KeyError, TypeError):
                    continue                        # недописанная последняя строка
    except OSError:
        pass
    return out


def _monitor(src: str, state: Dict[str, Any]) -> int:
    days = state.get("days") if isinstance(state.get("days"), dict) else {}
    try:
        names = sorted(n for n in os.listdir(src) if _DAY_RE.match(n))
    except OSError:
        return 0
    count = 0
    dst = os.path.join(paths.data_dir(), "monitor")
    os.makedirs(dst, exist_ok=True)
    for name in names:
        try:
            st = os.stat(os.path.join(src, name))
        except OSError:
            continue
        mark = [st.st_size, round(st.st_mtime, 3)]
        if days.get(name) == mark:
            continue
        theirs = _records(os.path.join(src, name))
        ours = _records(os.path.join(dst, name))
        add = {k: v for k, v in theirs.items() if k not in ours}
        if add:
            ours.update(add)
            tmp = os.path.join(dst, name + ".tmp")
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.writelines(ours[k] + "\n" for k in sorted(ours))
                os.replace(tmp, os.path.join(dst, name))
            except OSError as e:
                log.warning("перенос монитора %s: %s", name, e)
                continue
        days[name] = mark
        count += 1
    state["days"] = days
    return count


def _settings(old: str) -> bool:
    """Настройки NetCheck — только если своих ещё нет. Адрес обновлений остаётся новым: в старом канале другое приложение."""
    if os.path.exists(history._settings_path()):
        return True
    try:
        with open(os.path.join(old, "settings.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    data.pop("update_source", None)
    history.save_settings(data)
    user = os.path.join(old, "servers.json")        # свой список серверов, если его клали в папку данных
    if os.path.isfile(user) and not os.path.exists(os.path.join(paths.data_dir(), "servers.json")):
        try:
            shutil.copyfile(user, os.path.join(paths.data_dir(), "servers.json"))
        except OSError as e:
            log.warning("перенос servers.json: %s", e)
    return True


def _pulse(path: str, state: Dict[str, Any]) -> bool:
    """Из «Пульса»: прозрачность, анимация, частота, период графиков. Числа в строке меню не включаются сами:
    ради них датчики читались бы и при закрытом окне. Их список показывается в настройках, включить можно одним нажатием."""
    if not path or not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as f:
            d = plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False
    if not isinstance(d, dict):
        return False
    patch: Dict[str, Any] = {}
    for theirs, ours in (("interval", "sys_interval"), ("transparency", "transparency"), ("range", "chart_range")):
        v = d.get(theirs)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            patch[ours] = int(v) if ours != "transparency" and v == int(v) else v
    if "animated" in d:
        patch["animated"] = bool(d["animated"])
    history.save_settings(patch)
    if bool(d.get("menuBar", True)):
        state["pulse_menubar"] = [ours for key, (ours, default) in PULSE_MENU.items() if bool(d.get(key, default))]
    return True

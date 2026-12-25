"""История тестов и настройки (JSON-файлы в ~/Library/Application Support/NetPulse/).

history/<id>.json — полный результат теста; history/index.json — краткие сводки для списка
и графиков (пересобирается автоматически, если повреждён). Запись атомарная (tmp + rename).
"""
from __future__ import annotations

import copy
import json
import logging
import math
import os
import re
import threading
from typing import Any, Dict, List, Optional

from . import paths

log = logging.getLogger("netcheck.history")
_LOCK = threading.RLock()
MAX_RESULTS = 2000          # с запасом: вместе с историей, перенесённой из NetCheck
_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-(ping|speed|full)(-[0-9]{1,3})?$")

_SRV_RE = re.compile(r"^(cloudflare|ookla:(auto|[A-Za-z0-9._-]{1,32}))$")

DEFAULT_SETTINGS: Dict[str, Any] = {
    "profile": "standard",          # quick | standard | detailed
    "ping_count": None,             # None → по профилю
    "speed_duration": None,
    "streams": None,
    "load_targets": None,
    "parallel": 16,
    "use_network_quality": True,
    "selection": None,              # None → выбор по умолчанию (Европа)
    "favorites": [],
    "only_favorites": False,
    "theme": "auto",                # auto | light | dark
    "home": None,                   # {"name","lat","lon"}; None → середина Европы из servers.json
    "show_all_groups": False,
    "speed_server": "cloudflare",   # cloudflare | ookla:auto | ookla:<id>
    "speed_server_label": "",       # подпись выбранного сервера для интерфейса
    "video_test": True,             # тест видео (качество стрима, старт, подвисания)
    "compare_servers": True,        # сравнение серверов в стандартном/подробном тесте скорости
    "monitor_enabled": True,        # фоновый пинг, пока NetPulse открыт (окно или строка меню)
    "monitor_interval": 60,         # секунд между замерами мониторинга
    "monitor_alerts": True,         # уведомления macOS при скачке пинга/потерях
    "keep_in_menubar": True,        # значок в строке меню; закрытие окна оставляет NetPulse работать
    "update_source": "https://raw.githubusercontent.com/timursukhodolskyi/NetCheck/main/updates/netpulse.json",  # «владелец/репозиторий» GitHub или https-адрес JSON
    "auto_update": True,            # ставить найденные обновления сами
    # --- показатели Mac и внешний вид (из «Пульса»)
    "sys_interval": 2,              # секунд между замерами: 1, 2 или 5
    "sys_background": False,        # раз в минуту записывать показатели и при закрытом окне
    "transparency": 0.75,           # прозрачность окна, 0…1
    "animated": True,               # плавная анимация
    "clawds": True,                 # Клоды на экранах проверок
    "last_page": "overview",        # открыть тот же раздел, что был
    "chart_range": 180,             # период графиков: 3 минуты, час, сутки
    "mb_ping": True,                # строка меню: пинг…
    "mb_cpu": False,                # …и показатели Mac. Пока включены, читаются и при закрытом окне
    "mb_gpu": False,
    "mb_memory": False,
    "mb_temp": False,
    "mb_power": False,
    "mb_network": False,
    "lan_enabled": False,           # доступ с телефона по Wi-Fi
}

_FLAGS = ("compare_servers", "video_test", "monitor_enabled", "monitor_alerts", "keep_in_menubar", "auto_update",
          "use_network_quality", "only_favorites", "show_all_groups", "sys_background", "animated", "clawds",
          "mb_ping", "mb_cpu", "mb_gpu", "mb_memory", "mb_temp", "mb_power", "mb_network", "lan_enabled")


def _atomic_write(path: str, data: Any) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def valid_id(rid: str) -> bool:
    return bool(_ID_RE.match(rid or ""))


def unique_id(base: str, taken: "Optional[set]" = None) -> str:
    """Два запуска в одну секунду не должны перезаписать друг друга: base, base-2, base-3…"""
    rid, n = base, 1
    while (taken and rid in taken) or os.path.exists(os.path.join(paths.history_dir(), rid + ".json")):
        n += 1
        rid = "%s-%d" % (base, n)
    return rid


# ----------------------------------------------------------------------------- результаты

def _index_path() -> str:
    return os.path.join(paths.history_dir(), "index.json")


def _load_index() -> List[Dict[str, Any]]:
    try:
        with open(_index_path(), encoding="utf-8") as f:
            idx = json.load(f)
        if isinstance(idx, list):
            return [s for s in map(_tidy, idx) if s]
    except FileNotFoundError:
        return _rebuild_index()
    except (OSError, ValueError) as e:
        log.warning("индекс истории повреждён (%s) — пересобираю", e)
        return _rebuild_index()
    return _rebuild_index()


def _rebuild_index() -> List[Dict[str, Any]]:
    idx = []
    d = paths.history_dir()
    for name in sorted(os.listdir(d), reverse=True):
        if not name.endswith(".json") or name == "index.json":
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                res = json.load(f)
            if isinstance(res, dict) and valid_id(str(res.get("id") or "")):
                idx.append(summary_of(res))
        except (OSError, ValueError) as e:
            log.warning("пропускаю повреждённый файл истории %s: %s", name, e)
    idx.sort(key=lambda s: s.get("id") or "", reverse=True)
    try:
        _atomic_write(_index_path(), idx)
    except OSError as e:
        log.warning("не удалось записать индекс истории: %s", e)
    return idx


def summary_of(res: Dict[str, Any]) -> Dict[str, Any]:
    """Краткая сводка для списка. В самых старых записях её нет: остаются номер, вид теста и время."""
    a = res.get("analysis")
    s = _tidy(a.get("history_summary")) if isinstance(a, dict) else None
    return s or {"id": res.get("id"), "mode": res.get("mode"), "started_at": res.get("started_at")}


_NUMBERS = ("download", "upload", "idle_ping", "loaded_ping", "game_ping", "gateway_ping")
_TEXTS = ("mode", "started_at", "grade", "game_best", "network", "isp", "link")


def _tidy(s: Any) -> Optional[Dict[str, Any]]:
    """Запись списка с понятными значениями или None: один испорченный файл не должен ломать историю, монитор и тесты."""
    if not isinstance(s, dict) or not isinstance(s.get("id"), str) or not valid_id(s["id"]):
        return None
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    s = {k: v for k, v in s.items() if v is None or not (k in _NUMBERS and not number(v) or k in _TEXTS and not isinstance(v, str))}
    if "games" in s:
        g = s["games"]
        s["games"] = {k: v for k, v in g.items() if number(v)} if isinstance(g, dict) else {}
    return s


_PARTS = ("analysis", "network", "base", "plan", "measurements", "speed", "extras", "settings")


def save_result(result: Dict[str, Any]) -> str:
    with _LOCK:
        rid = result["id"]
        path = os.path.join(paths.history_dir(), rid + ".json")
        _atomic_write(path, result)
        summary = summary_of(result)
        idx = [s for s in _load_index() if s.get("id") != rid]
        idx.insert(0, summary)
        idx.sort(key=lambda s: s.get("id") or "", reverse=True)
        for old in idx[MAX_RESULTS:]:
            try:
                os.remove(os.path.join(paths.history_dir(), old["id"] + ".json"))
            except OSError:
                pass
        idx = idx[:MAX_RESULTS]
        _atomic_write(_index_path(), idx)
        return path


def add_summaries(items: List[Dict[str, Any]]) -> None:
    """Дописать в список результаты, чьи файлы уже лежат в папке истории (перенос из прежнего приложения)."""
    ids = {s.get("id") for s in items}
    with _LOCK:
        idx = [s for s in _load_index() if s.get("id") not in ids] + items
        idx.sort(key=lambda s: s.get("id") or "", reverse=True)
        _atomic_write(_index_path(), idx)


def version() -> int:
    """Меняется с каждым изменением списка: страница перечитывает историю, если тест запустили с другого устройства."""
    try:
        return os.stat(_index_path()).st_mtime_ns // 1000000
    except OSError:
        return 0


def list_results(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    with _LOCK:
        idx = _load_index()
    return idx[:limit] if limit else idx


def load_result(rid: str) -> Optional[Dict[str, Any]]:
    if not valid_id(rid):
        return None
    path = os.path.join(paths.history_dir(), rid + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            res = json.load(f)
        if not isinstance(res, dict):
            raise ValueError("не объект")
        return {k: v for k, v in res.items() if not (k in _PARTS and not isinstance(v, dict))}
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("не удалось прочитать %s: %s", path, e)
        return None


def delete_result(rid: str) -> bool:
    if not valid_id(rid):
        return False
    with _LOCK:
        try:
            os.remove(os.path.join(paths.history_dir(), rid + ".json"))
        except FileNotFoundError:
            pass
        idx = [s for s in _load_index() if s.get("id") != rid]
        _atomic_write(_index_path(), idx)
    return True


def clear() -> int:
    with _LOCK:
        n = 0
        for name in os.listdir(paths.history_dir()):
            if name.endswith(".json") and (valid_id(name[:-5]) or name == "index.json"):
                try:
                    os.remove(os.path.join(paths.history_dir(), name))
                    n += name != "index.json"
                except OSError:
                    pass
        return n


# ----------------------------------------------------------------------------- настройки

def _settings_path() -> str:
    return os.path.join(paths.data_dir(), "settings.json")


_cached: Dict[str, Any] = {"key": None, "value": {}}


def load_settings() -> Dict[str, Any]:
    """Настройки из файла. Файл перечитывается, только если изменился: их спрашивают каждую секунду."""
    path = _settings_path()
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return copy.deepcopy(DEFAULT_SETTINGS)
    with _LOCK:
        if _cached["key"] != key:
            s = dict(DEFAULT_SETTINGS)
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    s.update(_clean_settings(data))  # файл могли поправить руками — неверные значения не должны ронять тест
            except (OSError, ValueError) as e:
                log.warning("settings.json повреждён (%s) — использую значения по умолчанию", e)
            _cached["key"], _cached["value"] = key, s
        return copy.deepcopy(_cached["value"])


def _clean_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in patch.items():
        if k not in DEFAULT_SETTINGS:
            continue
        if k == "profile" and v not in ("quick", "standard", "detailed"):
            continue
        if k == "speed_server" and not (isinstance(v, str) and _SRV_RE.match(v)):
            continue
        if k == "monitor_interval":
            try:
                v = max(30, min(600, int(v)))
            except (TypeError, ValueError, OverflowError):
                continue
        if k == "update_source":
            v = str(v or "").strip()[:300]
            if v and not (re.match(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$", v) or v.startswith("https://")):
                continue
        if k in _FLAGS:
            v = bool(v)
        if k in ("sys_interval", "chart_range"):
            if isinstance(v, bool) or v not in {"sys_interval": (1, 2, 5), "chart_range": (180, 3600, 86400)}[k]:
                continue
            v = int(v)
        if k == "transparency":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                continue
            v = max(0.0, min(1.0, float(v)))
        if k == "last_page" and not (isinstance(v, str) and re.match(r"^[a-z]{2,20}$", v)):
            continue
        if k == "speed_server_label":
            v = str(v or "")[:120]
        if k == "theme" and v not in ("auto", "light", "dark"):
            continue
        if k in ("ping_count", "speed_duration", "streams", "load_targets", "parallel"):
            if v is None:
                out[k] = None
                continue
            try:
                v = int(v)
            except (TypeError, ValueError, OverflowError):
                continue
            limits = {"ping_count": (5, 100), "speed_duration": (5, 60), "streams": (1, 16),
                      "load_targets": (0, 40), "parallel": (1, 48)}[k]
            v = max(limits[0], min(limits[1], v))
        if k in ("selection", "favorites"):
            if v is None and k == "selection":
                out[k] = None
                continue
            if not isinstance(v, list):
                continue
            v = [str(x)[:120] for x in v if isinstance(x, str)][:3000]
        if k == "home":
            if v is not None:
                # только конечные координаты в допустимых пределах (NaN/∞ ломали JSON для интерфейса)
                if not isinstance(v, dict):
                    continue
                lat, lon = v.get("lat"), v.get("lon")
                if (not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or isinstance(lat, bool)
                        or isinstance(lon, bool) or not math.isfinite(lat) or not math.isfinite(lon)
                        or not -90 <= lat <= 90 or not -180 <= lon <= 180):
                    continue
                v = {"name": str(v.get("name") or "")[:80], "lat": float(lat), "lon": float(lon)}
        out[k] = v
    return out


def save_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        s = load_settings()
        s.update(_clean_settings(patch))
        _atomic_write(_settings_path(), s)
        return s

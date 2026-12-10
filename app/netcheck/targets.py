"""Цели замеров: загрузка servers.json, Steam SDR, выбор пользователя, план задач.

Схема servers.json (подробно — в README):
  games[] → {id, name, category: game|cloud, regions[] → {id, group, name, lat, lon,
  variants[] → {id, host, kind, methods[], label, note, check}}}
  kind: game | relay | login | proxy | cloud;  methods: "icmp" | {"type":"tcp","port":443} |
  {"type":"http","url":...} | {"type":"mc","port":25565}

Пользователь может положить свой servers.json в ~/Library/Application Support/NetCheck/ —
игры с тем же id заменят встроенные, новые добавятся. Логику править не нужно.
"""
from __future__ import annotations

import copy
import json
import logging
import math
import os
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional, Set, Tuple

from . import paths

log = logging.getLogger("netcheck.targets")

KINDS = ("game", "relay", "login", "proxy", "cloud")
METHODS = ("icmp", "tcp", "http", "mc")
SDR_URL = "https://api.steampowered.com/ISteamApps/GetSDRConfig/v1/?appid=%s"
SDR_MAX_AGE = 24 * 3600

# Valve POP → (название, группа, широта, долгота). Неизвестные коды берутся из описания Valve.
STEAM_POPS: Dict[str, Tuple[str, str, float, float]] = {
    "waw": ("Польша, Варшава", "eu", 52.23, 21.01),
    "vie": ("Австрия, Вена", "eu", 48.21, 16.37),
    "dvie": ("Австрия, Вена (Datapacket)", "eu", 48.21, 16.37),
    "fra": ("Германия, Франкфурт", "eu", 50.11, 8.68),
    "dfra": ("Германия, Франкфурт (Datapacket)", "eu", 50.11, 8.68),
    "fsn": ("Германия, Фалькенштайн (Hetzner)", "eu", 50.48, 12.37),
    "ams": ("Нидерланды, Амстердам", "eu", 52.37, 4.90),
    "par": ("Франция, Париж", "eu", 48.86, 2.35),
    "lhr": ("Великобритания, Лондон", "eu", 51.51, -0.13),
    "dlhr": ("Великобритания, Лондон (Datapacket)", "eu", 51.51, -0.13),
    "mad": ("Испания, Мадрид", "eu", 40.42, -3.70),
    "sto": ("Швеция, Стокгольм (Kista)", "eu", 59.40, 17.95),
    "sto2": ("Швеция, Стокгольм (Bromma)", "eu", 59.34, 17.87),
    "dsto": ("Швеция, Стокгольм (Datapacket)", "eu", 59.33, 18.07),
    "hel": ("Финляндия, Хельсинки (Hetzner)", "eu", 60.17, 24.94),
    "dxb": ("ОАЭ, Дубай", "me", 25.20, 55.27),
    "dfjr": ("ОАЭ, Фуджейра (Datapacket)", "me", 25.12, 56.33),
    "bom2": ("Индия, Мумбаи", "asia", 19.08, 72.88),
    "maa2": ("Индия, Ченнаи", "asia", 13.08, 80.27),
    "iad": ("США, Стерлинг (Вирджиния)", "na", 39.01, -77.43),
    "atl": ("США, Атланта", "na", 33.75, -84.39),
    "ord": ("США, Чикаго", "na", 41.88, -87.63),
    "dfw": ("США, Даллас", "na", 32.78, -96.80),
    "lax": ("США, Лос-Анджелес", "na", 34.05, -118.24),
    "sea": ("США, Сиэтл", "na", 47.61, -122.33),
    "eat": ("США, Уэнатчи", "na", 47.42, -120.31),
    "gru": ("Бразилия, Сан-Паулу", "sa", -23.55, -46.63),
    "eze": ("Аргентина, Буэнос-Айрес", "sa", -34.60, -58.38),
    "scl": ("Чили, Сантьяго", "sa", -33.45, -70.67),
    "lim": ("Перу, Лима", "sa", -12.05, -77.04),
    "hkg": ("Гонконг", "asia", 22.32, 114.17),
    "sgp": ("Сингапур", "asia", 1.35, 103.82),
    "seo": ("Южная Корея, Сеул", "asia", 37.57, 126.98),
    "tyo": ("Япония, Токио", "asia", 35.68, 139.69),
    "gum": ("Гуам", "oce", 13.44, 144.79),
    "syd": ("Австралия, Сидней", "oce", -33.87, 151.21),
    "jnb": ("ЮАР, Йоханнесбург", "af", -26.20, 28.05),
}
_CN_CITIES = {"pek": "Пекин", "pvg": "Шанхай", "ctu": "Чэнду", "tgd": "Гуанчжоу"}
_CN_NET = {"m": "China Mobile", "t": "China Telecom", "u": "China Unicom"}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ----------------------------------------------------------------------------- нормализация

def normalize_method(m: Any) -> Optional[Dict[str, Any]]:
    if isinstance(m, str):
        m = {"type": m}
    if not isinstance(m, dict) or m.get("type") not in METHODS:
        return None
    out = {"type": m["type"]}
    if m["type"] in ("tcp", "mc"):
        try:
            out["port"] = int(m.get("port") or (25565 if m["type"] == "mc" else 443))
        except (TypeError, ValueError):
            return None
        if not 0 < out["port"] < 65536:
            return None
    if m["type"] == "http":
        url = m.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return None
        out["url"] = url
    return out


def task_key(method: Dict[str, Any], host: str) -> str:
    t = method["type"]
    if t == "http":
        return "http:" + method["url"]
    if t in ("tcp", "mc"):
        return "%s:%s:%d" % (t, host, method["port"])
    return "icmp:" + host


def task_spec(method: Dict[str, Any], host: str) -> Dict[str, Any]:
    spec = {"key": task_key(method, host), "method": method["type"], "host": host}
    if "port" in method:
        spec["port"] = method["port"]
    if "url" in method:
        spec["url"] = method["url"]
    return spec


def _validate(doc: Dict[str, Any], warnings: List[str], source: str) -> List[Dict[str, Any]]:
    groups = {g["id"] for g in doc.get("groups", [])} or {"eu", "me", "na", "sa", "asia", "oce", "af", "cn"}
    games = []
    for gi, g in enumerate(doc.get("games", []) or []):
        if not isinstance(g, dict) or not g.get("id") or not g.get("name"):
            warnings.append("%s: игра #%d без id/name — пропущена" % (source, gi))
            continue
        g = copy.deepcopy(g)
        g.setdefault("category", "game")
        regions = []
        for r in g.get("regions", []) or []:
            if not isinstance(r, dict) or not r.get("id") or not r.get("name"):
                warnings.append("%s/%s: регион без id/name — пропущен" % (source, g["id"]))
                continue
            if r.get("group") not in groups:
                warnings.append("%s/%s/%s: неизвестная группа %r → «eu»" % (source, g["id"], r["id"], r.get("group")))
                r["group"] = "eu"
            variants = []
            for v in r.get("variants", []) or []:
                if not isinstance(v, dict) or not isinstance(v.get("host"), str) or not v["host"].strip():
                    warnings.append("%s/%s/%s: вариант без host — пропущен" % (source, g["id"], r["id"]))
                    continue
                methods = [normalize_method(m) for m in (v.get("methods") or ["icmp"])]
                if any(m is None for m in methods):
                    warnings.append("%s/%s/%s: неверный метод у %s — пропущен" % (source, g["id"], r["id"], v["host"]))
                    methods = [m for m in methods if m]
                if not methods:
                    continue
                v = dict(v)
                v["host"] = v["host"].strip()
                v["methods"] = methods
                if v.get("kind") not in KINDS:
                    v["kind"] = "game"
                v.setdefault("id", v["host"])
                v.setdefault("label", v["host"])
                variants.append(v)
            if variants:
                r["variants"] = variants
                regions.append(r)
        g["regions"] = regions
        if regions or g.get("dynamic"):
            games.append(g)
    return games


def load_catalog(user_dir: Optional[str] = None) -> Dict[str, Any]:
    """Встроенный servers.json + пользовательский (если есть). Не бросает исключений."""
    warnings: List[str] = []
    with open(paths.resource("servers.json"), encoding="utf-8") as f:
        doc = json.load(f)
    games = _validate(doc, warnings, "servers.json")
    user_path = os.path.join(user_dir or paths.data_dir(), "servers.json")
    if os.path.exists(user_path):
        try:
            with open(user_path, encoding="utf-8") as f:
                udoc = json.load(f)
            ugames = _validate(udoc, warnings, "пользовательский servers.json")
            by_id = {g["id"]: i for i, g in enumerate(games)}
            for ug in ugames:
                if ug["id"] in by_id:
                    games[by_id[ug["id"]]] = ug
                else:
                    games.append(ug)
            log.info("подключён пользовательский список целей: %s (%d игр)", user_path, len(ugames))
        except (OSError, ValueError) as e:
            warnings.append("не удалось прочитать %s: %s" % (user_path, e))
    for w in warnings:
        log.warning(w)
    return {"schema": doc.get("schema", 1), "updated": doc.get("updated"), "home": doc.get("home"),
            "groups": doc.get("groups", []), "kinds": doc.get("kinds", {}), "games": games,
            "warnings": warnings}


# ----------------------------------------------------------------------------- Steam SDR

_SDR_LOCK = threading.Lock()
_SDR_MEMO: Dict[str, Tuple[float, Dict[str, Any], str]] = {}


def _snapshot() -> Dict[str, Any]:
    try:
        with open(paths.resource("steam_sdr_snapshot.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        log.warning("нет снимка SDR: %s", e)
        return {"apps": {}}


def _pops_from_api(data: Dict[str, Any]) -> Dict[str, Any]:
    pops = {}
    for code, p in (data.get("pops") or {}).items():
        relays = p.get("relays") or []
        pops[code] = {"desc": p.get("desc", ""), "geo": p.get("geo"),
                      "relays": [r.get("ipv4") for r in relays if r.get("ipv4")][:4],
                      "ports": relays[0].get("port_range") if relays else None}
    return pops


def fetch_sdr(appid: int, allow_network: bool = True, timeout: float = 6.0) -> Tuple[Dict[str, Any], str]:
    """POP'ы Valve для appid: живой конфиг → кеш на диске → встроенный снимок. → (pops, источник)."""
    key = str(appid)
    with _SDR_LOCK:
        memo = _SDR_MEMO.get(key)
        if memo and time.time() - memo[0] < 3600:
            return memo[1], memo[2]
    cache_path = os.path.join(paths.cache_dir(), "sdr_%s.json" % key)
    cached = None
    try:
        with open(cache_path, encoding="utf-8") as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = None
    if cached and time.time() - cached.get("fetched", 0) < SDR_MAX_AGE:
        res = (cached["pops"], "кеш от %s" % time.strftime("%d.%m %H:%M", time.localtime(cached["fetched"])))
    else:
        res = None
        if allow_network:
            try:
                from .probes import UA, ssl_context
                req = urllib.request.Request(SDR_URL % key, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
                    data = json.load(r)
                pops = _pops_from_api(data)
                if not pops:
                    raise ValueError("пустой список POP")
                tmp = cache_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"fetched": time.time(), "pops": pops}, f)
                os.replace(tmp, cache_path)
                res = (pops, "загружен с api.steampowered.com")
            except Exception as e:  # сеть, JSON, SSL — используем запасной вариант, но сообщаем
                log.warning("не удалось загрузить SDR-конфиг Valve (appid %s): %s", key, e)
        if res is None and cached:
            res = (cached["pops"], "кеш от %s (сеть недоступна)" % time.strftime("%d.%m.%Y", time.localtime(cached.get("fetched", 0))))
        if res is None:
            snap = _snapshot()
            app = snap.get("apps", {}).get(key) or {}
            res = (app.get("pops", {}), "встроенная копия от %s" % snap.get("fetched", "?"))
    with _SDR_LOCK:
        _SDR_MEMO[key] = (time.time(), res[0], res[1])
    return res


def _pop_info(code: str, pop: Dict[str, Any]) -> Tuple[str, str, Optional[float], Optional[float]]:
    if code in STEAM_POPS:
        name, group, lat, lon = STEAM_POPS[code]
        return name, group, lat, lon
    base = code.rstrip("mtu") if len(code) == 4 else code
    if code[:3] in _CN_CITIES:
        net = _CN_NET.get(code[3:4], "")
        return ("Китай, %s%s" % (_CN_CITIES[code[:3]], (" (%s)" % net) if net else "")), "cn", None, None
    geo = pop.get("geo") or [None, None]
    lon, lat = (geo + [None, None])[:2]
    group = "eu"
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        if lon < -30:
            group = "na" if lat > 12 else "sa"
        elif lon > 100 and lat < -5:
            group = "oce"
        elif lon > 60:
            group = "asia"
        elif lon > 34 and lat < 35:
            group = "me"
        elif lat < 0:
            group = "af"
    _ = base
    return pop.get("desc") or code, group, lat, lon


def steam_regions(appid: int, allow_network: bool = True) -> Tuple[List[Dict[str, Any]], str]:
    pops, source = fetch_sdr(appid, allow_network)
    snap_checks = {}
    for app in _snapshot().get("apps", {}).values():
        for code, p in app.get("pops", {}).items():
            if p.get("check"):
                snap_checks[code] = p["check"]
    regions = []
    for code, pop in pops.items():
        relays = [ip for ip in (pop.get("relays") or []) if ip]
        if not relays:
            continue  # POP без публичных ретрансляторов (партнёрские) — пинговать нечего
        name, group, lat, lon = _pop_info(code, pop)
        variants = []
        for i, ip in enumerate(relays[:2]):
            v = {"id": "%s-r%d" % (code, i + 1), "host": ip, "kind": "relay",
                 "methods": [{"type": "icmp"}], "label": "Ретранслятор Valve %s" % ip,
                 "note": "Через этот ретранслятор Valve идёт игровой трафик (Steam Datagram Relay)."}
            if i == 0 and code in snap_checks:
                v["check"] = snap_checks[code]
            variants.append(v)
        regions.append({"id": code, "group": group, "name": name, "lat": lat, "lon": lon,
                        "note": "Valve POP «%s»: %s" % (code, pop.get("desc", "")), "variants": variants})
    return regions, source


def expand_dynamic(catalog: Dict[str, Any], allow_network: bool = True) -> Dict[str, Any]:
    """Подставить регионы для динамических игр (CS2/Dota 2). Возвращает копию каталога."""
    cat = dict(catalog)
    games = []
    for g in catalog["games"]:
        dyn = g.get("dynamic") or {}
        if dyn.get("type") == "steam_sdr":
            g = dict(g)
            try:
                regions, source = steam_regions(int(dyn.get("appid", 730)), allow_network)
                g["regions"] = regions
                g["dynamic_source"] = source
            except Exception as e:
                log.exception("ошибка разбора SDR для %s", g["id"])
                g["regions"] = []
                g["dynamic_source"] = "ошибка: %s" % e
        games.append(g)
    cat["games"] = games
    return cat


# ----------------------------------------------------------------------------- выбор и порядок

def region_key(game_id: str, region_id: str) -> str:
    return "%s/%s" % (game_id, region_id)


def sort_regions(catalog: Dict[str, Any], home: Optional[Dict[str, Any]] = None) -> None:
    """Порядок: сначала Европа (по удалённости от дома), затем остальные группы."""
    order = {g["id"]: i for i, g in enumerate(catalog.get("groups") or [])}
    home = home or catalog.get("home") or {"lat": 48.62, "lon": 22.29}
    for g in catalog["games"]:
        def key(r):
            d = 1e9
            if isinstance(r.get("lat"), (int, float)) and isinstance(r.get("lon"), (int, float)):
                d = haversine_km(home["lat"], home["lon"], r["lat"], r["lon"])
            login_only = all(v.get("kind") == "login" for v in r.get("variants", [])) if r.get("variants") else False
            return (order.get(r.get("group"), 99), login_only, d, r.get("name", ""))
        g["regions"].sort(key=key)
        for r in g["regions"]:
            if isinstance(r.get("lat"), (int, float)) and isinstance(r.get("lon"), (int, float)):
                r["distance_km"] = int(haversine_km(home["lat"], home["lon"], r["lat"], r["lon"]))


def default_selection(catalog: Dict[str, Any]) -> List[str]:
    """По умолчанию: все европейские регионы игр; если у игры нет Европы — все её регионы;
    у облаков — 4 ближайших европейских региона."""
    sel: List[str] = []
    for g in catalog["games"]:
        if g.get("default") is False:
            continue
        regions = g["regions"]
        if g.get("category") == "cloud":
            eu = [r for r in regions if r.get("group") == "eu"]
            eu.sort(key=lambda r: r.get("distance_km", 1e9))
            sel += [region_key(g["id"], r["id"]) for r in eu[:4]]
            continue
        eu = [r for r in regions if r.get("group") == "eu"]
        chosen = eu or [r for r in regions if r.get("group") != "cn"]
        sel += [region_key(g["id"], r["id"]) for r in chosen]
    return sel


def selected_regions(catalog: Dict[str, Any], settings: Dict[str, Any]) -> List[Tuple[Dict, Dict]]:
    sel = settings.get("selection")
    keys: Set[str] = set(sel) if isinstance(sel, list) else set(default_selection(catalog))
    favs = set(settings.get("favorites") or [])
    if settings.get("only_favorites") and favs:
        keys = keys & favs if keys & favs else favs
    out = []
    for g in catalog["games"]:
        for r in g["regions"]:
            if region_key(g["id"], r["id"]) in keys:
                out.append((g, r))
    return out


def build_plan(catalog: Dict[str, Any], settings: Dict[str, Any]) -> Dict[str, Any]:
    """План: выбранные игры/регионы/варианты + уникальные задачи замера (без дублей между играми)."""
    tasks: Dict[str, Dict[str, Any]] = {}
    games: Dict[str, Dict[str, Any]] = {}
    favs = set(settings.get("favorites") or [])
    for g, r in selected_regions(catalog, settings):
        gd = games.setdefault(g["id"], {
            "id": g["id"], "name": g["name"], "publisher": g.get("publisher"), "category": g.get("category", "game"),
            "tolerance": g.get("tolerance"), "proxy_only": bool(g.get("proxy_only")), "note": g.get("note"),
            "source": g.get("source"), "dynamic_source": g.get("dynamic_source"), "regions": []})
        rd = {k: r.get(k) for k in ("id", "group", "name", "lat", "lon", "note", "distance_km")}
        rd["key"] = region_key(g["id"], r["id"])
        rd["favorite"] = rd["key"] in favs
        rd["variants"] = []
        for v in r["variants"]:
            vd = {k: v.get(k) for k in ("id", "host", "kind", "label", "note", "check")}
            vd["tasks"] = []
            for m in v["methods"]:
                spec = task_spec(m, v["host"])
                tasks.setdefault(spec["key"], spec)
                vd["tasks"].append(spec["key"])
            rd["variants"].append(vd)
        gd["regions"].append(rd)
    return {"games": list(games.values()), "tasks": tasks}


def catalog_for_ui(catalog: Dict[str, Any], settings: Dict[str, Any]) -> Dict[str, Any]:
    """Сжатое дерево для экрана выбора игр (без технических деталей замеров)."""
    sel = settings.get("selection")
    keys = set(sel) if isinstance(sel, list) else set(default_selection(catalog))
    favs = set(settings.get("favorites") or [])
    games = []
    for g in catalog["games"]:
        regions = []
        for r in g["regions"]:
            k = region_key(g["id"], r["id"])
            kinds = sorted({v.get("kind", "game") for v in r["variants"]})
            checks = [v.get("check") or {} for v in r["variants"]]
            verified = any(c.get("icmp") == "ok" or any(c.get(x) == "ok" for x in c if x.startswith("tcp")) or
                           c.get("http") == "unverified" and c.get("dns") == "ok" for c in checks)
            regions.append({"key": k, "id": r["id"], "name": r["name"], "group": r.get("group"),
                            "distance_km": r.get("distance_km"), "selected": k in keys, "favorite": k in favs,
                            "kinds": kinds, "variants": len(r["variants"]), "verified": verified})
        games.append({"id": g["id"], "name": g["name"], "publisher": g.get("publisher"),
                      "category": g.get("category", "game"), "proxy_only": bool(g.get("proxy_only")),
                      "note": g.get("note"), "source": g.get("source"), "dynamic_source": g.get("dynamic_source"),
                      "regions": regions})
    return {"groups": catalog.get("groups", []), "kinds": catalog.get("kinds", {}), "games": games,
            "updated": catalog.get("updated"), "warnings": catalog.get("warnings", []),
            "default_selection": default_selection(catalog)}

"""Обновление NetPulse на лету — без переустановки и без перезапуска окна.

Пакет обновления (.ncupdate) — zip:
  manifest.json  {"app": "NetPulse", "version": "3.0.1", "min_base": "3.0.0", "files": {"netcheck/x.py": "<sha256>", "web/x.js": ...}}
  manifest.sig   подпись manifest.json: RSA-3072, PKCS#1 v1.5, SHA-256 (закрытый ключ есть только у автора)
  netcheck/…, web/…  файлы приложения

Установка: проверить подпись → версию (только новее) → хеш каждого файла → пути (только netcheck/ и web/,
без «..», только .py/.json/.js/.css/.html/.svg/.png) → распаковать в «Application Support/NetPulse/app/<версия>».
При каждом запуске run.py снова проверяет подпись и хеши установленного обновления кодом ИЗ ПРИЛОЖЕНИЯ
(ключ в нём), и только тогда подключает его. Испорченное или подменённое обновление игнорируется.
Применение: сервер перезапускает сам себя (os.execv) на том же порту с тем же ключом доступа — окно остаётся
открытым, страница перезагружается.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import io
import json
import os
import re
import shutil
import zipfile
import zlib
from typing import Any, Dict, Optional, Tuple

from . import APP_NAME

PUB_N = int("C276D9E602513D939EBFF7943874F83EEC8735B5B76957A2DC3F39263E34CBE12868F6278B5DF9F3BF67F5A72186E2BE4F4BC04E9D608B49A815EA69B2C2C4E3CC7E8E06454F08072039651E5B7CAE38C9670E66ECB3DF52E3D2573A4F2BAB6236BED68443932632025CAE3D25F03BED49008CD4BD8A50C854F2373845A969CDBF6E3FC4905EDDF43400C9290FDC7E4FBD4CC5F3F38765B3B65A197E49B14A92F66E437FE7FC30C31222680FFBCB6BF7B78EDC0A7A4FBFA3890DF254670307F162F18F1111897BF4A6977BC1B29418D0A1EECD3DCFB9B4B3AEDD4F28E6A945076FAEA12A32F08B25133F7B77F2695BA0BA7ACDC607B62C26EE714A85D16A727B1623D476F2559AADE13EA3BF1A2E81DC99DBFA9813C80A67D4323E39DD8514EFCF02B36AE52327F593F0436521E0F027BE01ED59428918E38F85FCE4952135759B3D81ABD91C76AA512B2A3B784CA0AD03264CF0D59CC7A776E28690A4312F04D475A68E5B6980EBC17326A20D067C29D5B319CE1240EEBB004F82E87247B1E1", 16)
PUB_E = 65537
# DigestInfo для SHA-256 (RFC 8017, 9.2)
_DI = bytes.fromhex("3031300d060960864801650304020105000420")
MAX_PACKAGE = 20_000_000
MAX_FILES = 400
MAX_UNPACKED = 40_000_000
_PATH_RE = re.compile(r"^(netcheck|web)/[A-Za-z0-9_][A-Za-z0-9_.-]{0,80}\.(py|json|js|css|html|svg|png)$")
_VER_RE = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")


class UpdateError(Exception):
    pass


def vtuple(v: str) -> Tuple[int, ...]:
    if not isinstance(v, str) or not _VER_RE.match(v):
        raise UpdateError("неверный номер версии: %r" % (v,))
    return tuple(int(x) for x in v.split("."))


def verify_sig(data: bytes, sig: bytes, n: Optional[int] = None, e: Optional[int] = None) -> bool:
    """RSA PKCS#1 v1.5 + SHA-256. Сравниваем всю ожидаемую кодировку целиком (без разбора — нет атак на парсер)."""
    n = n or PUB_N
    e = e or PUB_E
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = _DI + hashlib.sha256(data).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def _check_manifest(raw: bytes, sig: bytes) -> Dict[str, Any]:
    if not verify_sig(raw, sig):
        raise UpdateError("подпись обновления неверна — файл не от автора %s или повреждён" % APP_NAME)
    try:
        m = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise UpdateError("манифест обновления повреждён")
    if not isinstance(m, dict) or m.get("app") != APP_NAME or not isinstance(m.get("files"), dict):
        raise UpdateError("это не обновление %s" % APP_NAME)
    vtuple(m.get("version"))
    if len(m["files"]) > MAX_FILES:
        raise UpdateError("слишком много файлов в обновлении")
    for p, h in m["files"].items():
        if not isinstance(p, str) or not _PATH_RE.match(p) or not isinstance(h, str) or not re.match(r"^[0-9a-f]{64}$", h):
            raise UpdateError("недопустимый путь в обновлении: %r" % (p,))
    for need in ("netcheck/__init__.py", "netcheck/main.py", "netcheck/update.py", "web/index.html"):
        if need not in m["files"]:
            raise UpdateError("в обновлении нет %s" % need)
    return m


def updates_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "app")


def install(package: bytes, data_dir: str, current_version: str) -> Dict[str, Any]:
    """Проверить и установить пакет. → {"version", "files"}. Ошибка → UpdateError с понятным текстом."""
    try:
        return _install(package, data_dir, current_version)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as e:
        raise UpdateError("файл обновления повреждён: %s" % e)
    except OSError as e:
        raise UpdateError("не удалось записать обновление: %s" % (e.strerror or e))


def _install(package: bytes, data_dir: str, current_version: str) -> Dict[str, Any]:
    if len(package) > MAX_PACKAGE:
        raise UpdateError("файл обновления слишком большой")
    try:
        z = zipfile.ZipFile(io.BytesIO(package))
    except zipfile.BadZipFile:
        raise UpdateError("это не файл обновления %s (.ncupdate)" % APP_NAME)
    with z:
        names = set(z.namelist())
        if "manifest.json" not in names or "manifest.sig" not in names:
            raise UpdateError("в файле нет подписанного манифеста")
        m = _check_manifest(z.read("manifest.json"), z.read("manifest.sig"))
        if vtuple(m["version"]) <= vtuple(current_version):
            raise UpdateError("версия %s не новее установленной %s" % (m["version"], current_version))
        if m.get("min_base") and vtuple(current_version) < vtuple(m["min_base"]):
            raise UpdateError("это обновление ставится на версию %s и новее — скачайте приложение целиком" % m["min_base"])
        total = 0
        blobs: Dict[str, bytes] = {}
        for p, h in m["files"].items():
            info = z.getinfo(p) if p in names else None
            if info is None:
                raise UpdateError("в пакете нет файла %s" % p)
            total += info.file_size
            if total > MAX_UNPACKED:
                raise UpdateError("обновление распаковывается в слишком большой объём")
            data = z.read(p)
            if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), h):
                raise UpdateError("файл %s повреждён (хеш не совпал)" % p)
            blobs[p] = data
        raw_m, raw_s = z.read("manifest.json"), z.read("manifest.sig")
    base = updates_dir(data_dir)
    os.makedirs(base, exist_ok=True)
    final = os.path.join(base, m["version"])
    tmp = final + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    for p, data in blobs.items():
        dst = os.path.join(tmp, *p.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
    with open(os.path.join(tmp, "manifest.json"), "wb") as f:
        f.write(raw_m)
    with open(os.path.join(tmp, "manifest.sig"), "wb") as f:
        f.write(raw_s)
    shutil.rmtree(final, ignore_errors=True)
    os.replace(tmp, final)
    _write_current(base, m["version"])
    # старые версии больше не нужны
    for d in os.listdir(base):
        full = os.path.join(base, d)
        if d not in (m["version"], "current") and os.path.isdir(full):
            shutil.rmtree(full, ignore_errors=True)
    return {"version": m["version"], "files": len(blobs)}


def _write_current(base: str, version: str) -> None:
    tmp = os.path.join(base, "current.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(version)
    os.replace(tmp, os.path.join(base, "current"))


def verify_installed(path: str) -> Optional[Dict[str, Any]]:
    """Проверка установленного обновления при запуске: подпись + хеш каждого файла + нет лишних .py."""
    try:
        with open(os.path.join(path, "manifest.json"), "rb") as f:
            raw = f.read()
        with open(os.path.join(path, "manifest.sig"), "rb") as f:
            sig = f.read()
        m = _check_manifest(raw, sig)
        for p, h in m["files"].items():
            with open(os.path.join(path, *p.split("/")), "rb") as f:
                if not hmac.compare_digest(hashlib.sha256(f.read()).hexdigest(), h):
                    return None
        listed = set(m["files"])
        for sub in ("netcheck", "web"):
            for name in os.listdir(os.path.join(path, sub)):
                full = os.path.join(path, sub, name)
                if os.path.isdir(full):
                    if name != "__pycache__":
                        return None
                elif sub + "/" + name not in listed:
                    return None  # подброшенный файл — обновление не используем
        return m
    except (OSError, UpdateError, ValueError):
        return None


def select(data_dir: str, bundled_version: str) -> Optional[Tuple[str, str]]:
    """Какое обновление подключить при запуске: (путь, версия) или None — работать на встроенной версии."""
    base = updates_dir(data_dir)
    try:
        with open(os.path.join(base, "current"), encoding="utf-8") as f:
            ver = f.read().strip()
        if vtuple(ver) <= vtuple(bundled_version):
            return None  # приложение уже новее обновления (поставили свежий .app)
    except (OSError, UpdateError):
        return None
    path = os.path.join(base, ver)
    m = verify_installed(path)
    if m is None or m.get("version") != ver:
        return None
    return path, ver


# ----------------------------------------------------------------------------- автообновление из сети

_GH_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")


def feed_url(source: str) -> Tuple[str, str]:
    """«владелец/репозиторий» GitHub → API последнего релиза; https-адрес → свой JSON {"version", "url"}."""
    source = (source or "").strip()
    if _GH_RE.match(source):
        return "https://api.github.com/repos/%s/releases/latest" % source, "github"
    if source.startswith("https://") and len(source) <= 300:
        return source, "json"
    raise UpdateError("источник обновлений: «владелец/репозиторий» на GitHub или https-адрес")


def _get(url: str, limit: int, timeout: float = 30.0, accept: str = "application/json") -> bytes:
    import urllib.request
    from .probes import UA, ssl_context
    if not url.startswith("https://"):
        raise UpdateError("обновления скачиваются только по https")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as r:
            if not r.geturl().startswith("https://"):
                raise UpdateError("сервер обновлений перенаправил на не-https адрес")
            data = r.read(limit + 1)
    except (OSError, http.client.HTTPException) as e:  # HTTPException — загрузка оборвалась на середине
        raise UpdateError("сервер обновлений недоступен: %s" % (getattr(e, "reason", None) or e or type(e).__name__))
    if len(data) > limit:
        raise UpdateError("ответ сервера обновлений слишком большой")
    return data


def check_remote(source: str, current: str) -> Dict[str, Any]:
    """→ {"available", "version", "url", "notes"}; ошибки — UpdateError с понятным текстом."""
    url, kind = feed_url(source)
    try:
        data = json.loads(_get(url, 2_000_000, accept="application/vnd.github+json" if kind == "github" else "application/json"))
    except ValueError:
        raise UpdateError("сервер обновлений вернул не JSON")
    if not isinstance(data, dict):
        raise UpdateError("неверный ответ сервера обновлений")
    if kind == "github":
        ver = str(data.get("tag_name") or "").lstrip("vV")
        assets = [a for a in data.get("assets") or [] if isinstance(a, dict) and str(a.get("name", "")).endswith(".ncupdate")]
        pkg = str(assets[0].get("browser_download_url") or "") if assets else ""
        notes = str(data.get("body") or "")[:3000]
    else:
        ver, pkg, notes = str(data.get("version") or ""), str(data.get("url") or ""), str(data.get("notes") or "")[:3000]
    vtuple(ver)
    if not pkg.startswith("https://"):
        raise UpdateError("в релизе %s нет файла .ncupdate" % ver)
    return {"available": vtuple(ver) > vtuple(current), "version": ver, "url": pkg, "notes": notes}


def download(url: str) -> bytes:
    return _get(url, MAX_PACKAGE, timeout=90, accept="application/octet-stream")

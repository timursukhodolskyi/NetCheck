#!/usr/bin/env python3
"""Собрать подписанный пакет обновления: dist/NetPulse-<версия>.ncupdate.

  python3 tools/make_update.py [--key signing/update-key.pem]

Подпись делает openssl закрытым ключом (он не попадает ни в .app, ни в архивы). Приложение проверяет
подпись встроенным открытым ключом (netcheck/update.py, PUB_N) — без ключа автора пакет не установится.
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app")  # можно заменить --app (для тестов)
EXT = (".py", ".json", ".js", ".css", ".html", ".svg", ".png")


def collect(APP=APP):
    files = {}
    for sub in ("netcheck", "web"):
        d = os.path.join(APP, sub)
        for name in sorted(os.listdir(d)):
            full = os.path.join(d, name)
            if os.path.isfile(full) and name.endswith(EXT) and not name.startswith("."):
                with open(full, "rb") as f:
                    files[sub + "/" + name] = f.read()
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default=os.path.join(ROOT, "signing", "update-key.pem"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--app", default=APP)
    ap.add_argument("--min-base", default="3.0.0", help="самая старая версия приложения, на которую ставится пакет")
    a = ap.parse_args()
    if not os.path.isfile(a.key):
        sys.exit("нет закрытого ключа %s — пакет обновления не собран" % a.key)
    with open(os.path.join(a.app, "netcheck", "__init__.py"), encoding="utf-8") as f:
        text = f.read()
    version = re.search(r'^__version__ = "(.+?)"', text, re.M).group(1)
    name = re.search(r'^APP_NAME = "(.+?)"', text, re.M).group(1)
    files = collect(a.app)
    manifest = json.dumps({"app": name, "version": version, "min_base": a.min_base,
                           "files": {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}},
                          ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
    with tempfile.TemporaryDirectory() as td:
        mp = os.path.join(td, "m.json")
        with open(mp, "wb") as f:
            f.write(manifest)
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", a.key, mp], check=True,
                             stdout=subprocess.PIPE).stdout
    sys.path.insert(0, APP)
    from netcheck import update  # проверяем той же функцией, что и приложение
    if not update.verify_sig(manifest, sig):
        sys.exit("подпись не проходит проверку открытым ключом из netcheck/update.py — ключи не совпадают")
    out = a.out or os.path.join(ROOT, "dist", "%s-%s.ncupdate" % (name, version))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", manifest)
        z.writestr("manifest.sig", sig)
        for p, b in files.items():
            z.writestr(p, b)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "wb") as f:
        f.write(buf.getvalue())
    print("обновление %s: %s (%d файлов, %d КБ)" % (version, out, len(files), len(buf.getvalue()) // 1024))


if __name__ == "__main__":
    main()

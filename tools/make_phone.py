#!/usr/bin/env python3
"""Собрать страницу «только телефон» в docs/: её показывает GitHub Pages.

    python3 tools/make_phone.py          — записать файлы
    python3 tools/make_phone.py --check  — только проверить, что docs/ не отстаёт от исходников

Исходники: папка phone/ и общие файлы интерфейса из app/web. К ссылкам добавляется отпечаток
содержимого: после обновления браузер не смешает старые файлы с новыми.
"""
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWN = ("phone.js", "phone.css")
SHARED = ("look.js", "charts.js", "style.css", "icon.png")


def read(*parts):
    with open(os.path.join(ROOT, *parts), "rb") as f:
        return f.read()


def build():
    """→ {имя файла в docs/: содержимое}"""
    version = re.search(r'^__version__ = "(.+?)"', read("app", "netcheck", "__init__.py").decode("utf-8"), re.M).group(1)
    out = {n: read("phone", n) for n in OWN}
    out.update({n: read("app", "web", n) for n in SHARED})
    icon = "icon.png?v=" + hashlib.sha256(out["icon.png"]).hexdigest()[:10]
    out["manifest.webmanifest"] = json.dumps({
        "name": "NetPulse: скорость и задержка", "short_name": "NetPulse", "lang": "ru", "start_url": "./", "scope": "./",
        "display": "standalone", "background_color": "#f3f3f6", "theme_color": "#f3f3f6",
        "icons": [{"src": icon, "sizes": "192x192", "type": "image/png"}]}, ensure_ascii=False, indent=1).encode("utf-8")
    html = read("phone", "index.html").decode("utf-8").replace('data-version=""', 'data-version="%s"' % version)

    def stamp(m):
        return '%s="%s?v=%s"' % (m.group(1), m.group(2), hashlib.sha256(out[m.group(2)]).hexdigest()[:10])
    out["index.html"] = re.sub(r'(src|href)="([A-Za-z.]+\.(?:js|css|png|webmanifest))"', stamp, html).encode("utf-8")
    out[".nojekyll"] = b""      # GitHub Pages отдаёт файлы как есть
    return out


def stale():
    bad = []
    for name, data in build().items():
        if not os.path.isfile(os.path.join(ROOT, "docs", name)) or read("docs", name) != data:
            bad.append(name)
    return bad


def main():
    if "--check" in sys.argv:
        bad = stale()
        print("docs/ отстаёт: " + ", ".join(bad) if bad else "docs/ в порядке")
        return 1 if bad else 0
    files = build()
    for name, data in files.items():
        with open(os.path.join(ROOT, "docs", name), "wb") as f:
            f.write(data)
    print("страница собрана: docs/ (%d файлов, %d КБ)" % (len(files), sum(map(len, files.values())) // 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Статические проверки кода и ресурсов (без запуска сети)."""
import ast
import os
import re
import unittest

from tests.helpers import APP, ROOT

PKG = os.path.join(APP, "netcheck")
WEB = os.path.join(APP, "web")


def py_files():
    for name in sorted(os.listdir(PKG)):
        if name.endswith(".py"):
            yield os.path.join(PKG, name)


class FormatStringTest(unittest.TestCase):
    def test_percent_formats_are_valid(self):
        """Строки с оператором % не должны падать (например, «90%% от» вместо «90% от»)."""
        def collect(n):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                return n.value
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                left, right = collect(n.left), collect(n.right)
                if left is not None and right is not None:
                    return left + right
            return None

        bad = []
        for path in py_files():
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
                    s = collect(node.left)
                    if s is None:
                        continue
                    n = s.count("%") - 2 * s.count("%%")
                    try:
                        s % (tuple([1] * n) if n != 1 else 1)
                    except (TypeError, ValueError) as e:
                        if "format character" in str(e) or "incomplete format" in str(e):
                            bad.append("%s:%d %s" % (os.path.basename(path), node.lineno, e))
        self.assertEqual(bad, [])


class Py39CompatTest(unittest.TestCase):
    def test_no_new_syntax(self):
        """macOS даёт /usr/bin/python3 3.9: никаких match/case, «X | None» вне аннотаций и т. п."""
        for path in py_files():
            with open(path, encoding="utf-8") as f:
                src = f.read()
            tree = ast.parse(src)
            self.assertIn("from __future__ import annotations", src, path) if "->" in src and os.path.basename(path) not in ("__init__.py", "__main__.py") else None
            for node in ast.walk(tree):
                self.assertNotEqual(type(node).__name__, "Match", path)
            self.assertNotRegex(src, r"removeprefix|removesuffix|zip\([^)]*strict=", path)


class WebAssetsTest(unittest.TestCase):
    PAGES = ("index.html", "panel.html")

    @staticmethod
    def read(name, folder=WEB):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return f.read()

    def test_references_exist_and_no_cdn(self):
        for page in self.PAGES:
            for ref in re.findall(r'(?:src|href)="([^"#]+)"', self.read(page)):
                self.assertTrue(os.path.exists(os.path.join(WEB, ref)), ref)
        for name in os.listdir(WEB):
            if name.endswith(".png"):
                continue
            self.assertNotRegex(self.read(name), r"https?://(?!127\.0\.0\.1|www\.w3\.org/2000/svg|claude\.ai/new\")", "внешний адрес в %s" % name)

    def test_no_inline_scripts_or_eval(self):
        for page in self.PAGES:
            html = self.read(page)
            self.assertNotRegex(html, r"<script>(?s:.)+?</script>")
            self.assertNotRegex(html, r"\son[a-z]+=")  # обработчики только в файлах .js (CSP script-src 'self')
        names = [n for n in os.listdir(WEB) if n.endswith(".js")]
        self.assertGreaterEqual(len(names), 14)
        for name in names:
            js = self.read(name)
            self.assertNotIn("eval(", js)
            self.assertNotIn("innerHTML", js)  # данные вставляются только через textContent

    def test_icons_exist(self):
        """Каждый значок, который просит код, есть на странице: иначе на его месте была бы пустота."""
        scripts = {"index.html": [n for n in os.listdir(WEB) if n.endswith(".js") and n != "panel.js"], "panel.html": ["panel.js", "parts.js"]}
        for page, names in scripts.items():
            html = self.read(page)
            have = set(re.findall(r'<symbol id="i-([a-z]+)"', html))
            used = set(re.findall(r'href="#i-([a-z]+)"', html))
            for name in names:
                js = self.read(name)
                used |= set(re.findall(r'\bicon\("([a-z]+)"', js)) | set(re.findall(r'\bicon: "([a-z]+)"', js)) | set(re.findall(r'\bbutton\((?:"[^"]*"|[^",]+), "([a-z]+)"', js))
            self.assertGreater(len(used), 0 if page == "panel.html" else 20)
            self.assertEqual(used - have, set(), page)

    def test_window_and_page_speak_the_same_language(self):
        """Окно понимает всё, что шлёт страница, а страница умеет всё, о чём просит окно."""
        swift = self.read("Window.swift", APP)
        known = set(re.findall(r'case "([A-Za-z]+)"', swift))
        for name in ("app.js", "look.js", "pages.js", "panel.js"):
            for action in re.findall(r'action: "([A-Za-z]+)"', self.read(name)):
                self.assertIn(action, known, name)
        for call in set(re.findall(r'\.set\("([a-z]+)"', swift)):
            for name in ("app.js", "panel.js") if call != "fullscreen" else ("app.js",):
                self.assertRegex(self.read(name).split("NetCheckNative = {", 1)[1], r"\b%s: on =>" % call)
        for call in ("onSaved", "go"):
            self.assertIn("NetCheckNative.%s(" % call, swift)
            self.assertIn("%s: " % call, self.read("app.js").split("NetCheckNative = {", 1)[1])

    def test_swift_and_launcher_present(self):
        swift = self.read("Window.swift", APP)
        for needed in ("WKScriptMessageHandler", "runJavaScriptConfirmPanelWithMessage", "NSSavePanel",
                       "applicationWillTerminate", "\"copy\"", "\"save\"", "\"quit\""):
            self.assertIn(needed, swift)
        launcher = self.read("launcher.sh", APP)
        for needed in ("NETCHECK_SENSORS", "NETCHECK_APP_PATH", "--background", "compile.sh"):
            self.assertIn(needed, launcher)
        # окно и лаунчер показывают тот журнал, который пишет сервер
        name = re.search(r'os\.path\.join\(log_dir, "([^"]+)"\)', self.read(os.path.join("netcheck", "log.py"), APP)).group(1)
        for text in (swift, launcher):
            self.assertEqual(set(re.findall(r"[a-z]+\.log\b", text)) - {"launcher.log", "console.log"}, {name})
        # новое приложение не трогает ни данные, ни журналы прежнего NetCheck
        self.assertNotRegex(launcher, r"(Application Support|Logs)/NetCheck")
        self.assertIn('--parent-pid "$PPID"', launcher)      # сервер следит за окном, которое его запустило
        self.assertIn('exec "$PY"', launcher)                # и остаётся его прямым потомком: окну виден код завершения
        for mode in ("--serve", "--failed", "--background", "--app", "--again"):
            self.assertIn(mode, swift)
            self.assertIn(mode, launcher)
        self.assertIn('"$APP/Contents/MacOS/NetPulse" "$TMPB/arm64/NetPulseWindow"', self.read("build.sh", ROOT))   # главный файл — окно
        self.assertIn("-B -E -s", launcher)  # без .pyc внутри .app и без пользовательских PYTHON*-переменных
        self.assertTrue(launcher.startswith("#!/bin/bash"))

    def test_build_script_exists(self):
        self.assertTrue(os.access(os.path.join(ROOT, "build.sh"), os.X_OK))


if __name__ == "__main__":
    unittest.main()

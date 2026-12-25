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
    def test_index_references_exist_and_no_cdn(self):
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            html = f.read()
        for ref in re.findall(r'(?:src|href)="([^"#]+)"', html):
            self.assertTrue(os.path.exists(os.path.join(WEB, ref)), ref)
        for name in os.listdir(WEB):
            if name.endswith(".png"):
                continue
            with open(os.path.join(WEB, name), encoding="utf-8") as f:
                text = f.read()
            self.assertNotRegex(text, r"https?://(?!127\.0\.0\.1|www\.w3\.org/2000/svg|claude\.ai/new\")", "внешний адрес в %s" % name)

    def test_no_inline_scripts_or_eval(self):
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertNotRegex(html, r"<script>(?s:.)+?</script>")
        self.assertNotRegex(html, r"\son[a-z]+=")  # обработчики только в файлах .js (CSP script-src 'self')
        names = [n for n in os.listdir(WEB) if n.endswith(".js")]
        self.assertGreaterEqual(len(names), 14)
        for name in names:
            with open(os.path.join(WEB, name), encoding="utf-8") as f:
                js = f.read()
            self.assertNotIn("eval(", js)
            self.assertNotIn("innerHTML", js)  # данные вставляются только через textContent

    def test_swift_and_launcher_present(self):
        with open(os.path.join(APP, "Window.swift"), encoding="utf-8") as f:
            swift = f.read()
        for needed in ("WKScriptMessageHandler", "runJavaScriptConfirmPanelWithMessage", "NSSavePanel",
                       "applicationWillTerminate", "\"copy\"", "\"save\"", "\"quit\""):
            self.assertIn(needed, swift)
        with open(os.path.join(APP, "launcher.sh"), encoding="utf-8") as f:
            launcher = f.read()
        self.assertIn("--parent-pid $$", launcher)
        self.assertIn("exec \"$WIN\"", launcher)
        self.assertIn("-B -E -s", launcher)  # без .pyc внутри .app и без пользовательских PYTHON*-переменных
        self.assertTrue(launcher.startswith("#!/bin/bash"))

    def test_build_script_exists(self):
        self.assertTrue(os.access(os.path.join(ROOT, "build.sh"), os.X_OK))


if __name__ == "__main__":
    unittest.main()

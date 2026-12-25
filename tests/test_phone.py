"""Страница «только телефон»: собрана из свежих исходников, обращается только к серверам замера, считает как программа на Mac."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import unittest

from .helpers import ROOT
from netcheck import stats

DOCS = os.path.join(ROOT, "docs")
HOSTS = {"https://speed.cloudflare.com", "https://*.amazonaws.com"}

# Минимум браузера, чтобы загрузить phone.js в node и достать формулы
STUB = """
const fs = require("fs"), vm = require("vm");
const seen = {};
const win = { Charts: {}, Look: {}, addEventListener() {} };
const ctx = { window: win, navigator: {}, console, performance, setTimeout, clearTimeout, setInterval, clearInterval, Blob: function () {},
  document: { documentElement: { dataset: {} }, addEventListener() {}, getElementById() { return null; } }, localStorage: { getItem() { return null; } }, seen };
let code = fs.readFileSync(process.argv[2], "utf8");
code = code.replace(/\\}\\)\\(\\);\\s*$/, "Object.assign(seen, { summary, grade, buckets, measure, percentile, jitter, REGIONS, mbps, ms, good }); })();");
vm.runInNewContext(code, ctx);
const input = JSON.parse(fs.readFileSync(0, "utf8")), S = ctx.seen;
process.stdout.write(JSON.stringify(input.map(x => S[x[0]].apply ? S[x[0]].apply(null, x[1]) : S[x[0]])));
"""


def text(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class PhonePageTest(unittest.TestCase):
    def test_docs_are_fresh(self):
        spec = importlib.util.spec_from_file_location("make_phone", os.path.join(ROOT, "tools", "make_phone.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.stale(), [], "запустите python3 tools/make_phone.py")
        html = mod.build()["index.html"].decode("utf-8")
        for name in re.findall(r'(?:src|href)="([^"#?]+)(?:\?[^"]*)?"', html):
            self.assertTrue(os.path.isfile(os.path.join(DOCS, name)), name)

    def test_talks_only_to_test_servers(self):
        html, js = text("phone", "index.html"), text("phone", "phone.js")
        policy = re.search(r'Content-Security-Policy" content="([^"]+)"', html).group(1)
        rules = dict((r.split()[0], r.split()[1:]) for r in policy.split("; "))
        self.assertEqual(set(rules["connect-src"]), HOSTS)
        self.assertEqual((rules["default-src"], rules["script-src"]), (["'none'"], ["'self'"]))
        found = set(re.findall(r"https?://[A-Za-z0-9.-]*", js + text("phone", "phone.css")))
        self.assertEqual(found, {"https://speed.cloudflare.com", "https://dynamodb.", "http://www.w3.org"})
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("eval(", js)
        self.assertNotRegex(html, r"\son[a-z]+=")
        self.assertNotRegex(html, r"<script>(?s:.)+?</script>")

    def test_icons_exist(self):
        html, js = text("phone", "index.html"), text("phone", "phone.js")
        have = set(re.findall(r'<symbol id="i-([a-z]+)"', html))
        used = set(re.findall(r'\bicon\("([a-z]+)"', js)) | set(re.findall(r'\["[a-z]+", "[^"]+", "([a-z]+)", [a-z]+View', js))
        used |= set(re.findall(r'\["([a-z]+)", "[^"]+", "(?:браузер|датчики|страница)', js)) | {"out", "copy"}
        self.assertGreater(len(used), 9)
        self.assertEqual(used - have, set())

    def test_nothing_personal(self):
        for name in sorted(os.listdir(DOCS)):
            if name.endswith((".js", ".css", ".html", ".webmanifest", ".md")):
                body = text("docs", name)
                self.assertNotRegex(body, r"\b(?:192\.168|10\.\d+)\.\d+\.\d+\b", name)
                self.assertNotIn("@gmail", body, name)

    @unittest.skipUnless(shutil.which("node"), "нет node")
    def test_same_formulas_as_on_mac(self):
        samples = [12.5, 14.0, None, 11.2, 40.3, 13.3, 12.9, 13.1]
        marks = [[t, 125000] for t in range(100, 8000, 100)]        # по 125 кБ каждые 0,1 с: ровно 10 Мбит/с
        speed_ok = {"t": 1, "kind": "speed", "idle": {}, "down": {"bytes": 1, "latency": {}, "errors": []}, "up": {"bytes": 1, "latency": {}, "errors": []}}
        ask = [["summary", [samples]], ["grade", [10, 14]], ["grade", [10, 39]], ["grade", [10, 69]], ["grade", [10, 200]], ["grade", [10, 400]], ["grade", [10, 500]], ["grade", [None, 5]],
               ["measure", [marks, 8000, 9875000, [[1500, 20], [2500, 30], [3500, None]], ["a", "a"], False]], ["measure", [[], 5000, 0, [], [], False]],
               ["measure", [[[100, 1000000], [180, 1000000]], 200, 2000000, [], [], True]], ["mbps", [9.96]], ["ms", [9.96]], ["ms", [12.4]],
               ["good", [speed_ok]], ["good", [{"t": 1, "kind": "speed"}]], ["good", [None]], ["good", [{"t": 1, "kind": "latency", "rows": []}]], ["REGIONS"]]
        r = subprocess.run(["node", "-e", STUB, "-", os.path.join(ROOT, "phone", "phone.js")], input=json.dumps(ask).encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        got = json.loads(r.stdout.decode("utf-8"))
        mine = stats.summarize(samples)
        for k in ("sent", "recv", "min", "median", "p95", "max", "jitter"):
            self.assertAlmostEqual(got[0][k], mine[k], delta=0.051, msg=k)
        self.assertEqual(got[1:8], ["A+", "A", "B", "C", "D", "F", None])
        self.assertAlmostEqual(got[8]["mbps"], 10, delta=0.3)
        self.assertAlmostEqual(got[8]["peak"], 10, delta=0.3)
        self.assertEqual((got[8]["errors"], got[8]["latency"]["sent"], got[8]["latency"]["recv"]), (["a"], 3, 2))
        self.assertEqual((got[9]["mbps"], got[9]["peak"]), (None, None))
        self.assertAlmostEqual(got[10]["mbps"], 80, delta=1)        # «Экономно» на быстрой сети: 2 МБ за 0,2 с
        self.assertEqual(got[11].replace("\u00a0", " ").replace("\u2060", ""), "10,0 Мбит/с")
        self.assertEqual([x.replace("\u00a0", " ") for x in got[12:14]], ["10 мс", "12 мс"])
        self.assertEqual(got[14:18], [True, False, False, False])
        hosts = {v["host"] for g in json.loads(text("app", "netcheck", "servers.json"))["games"] for reg in g["regions"] for v in reg["variants"]}
        for row in got[18]:
            self.assertIn("dynamodb.%s.amazonaws.com" % row[0], hosts, row[1])       # города совпадают с проверенным каталогом программы


if __name__ == "__main__":
    unittest.main()

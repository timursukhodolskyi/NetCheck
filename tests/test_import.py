"""Перенос из NetCheck и «Пульса»: ничего не потерять, ничего не испортить у прежних приложений."""
import json
import os
import plistlib
import shutil
import tempfile
import unittest
from unittest import mock

from . import helpers  # noqa: F401
from netcheck import history, importer, monitor


def snapshot(d):
    out = {}
    for root, _, files in os.walk(d):
        for name in files:
            p = os.path.join(root, name)
            with open(p, "rb") as f:
                out[os.path.relpath(p, d)] = (f.read(), os.stat(p).st_mtime_ns)
    return out


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.new, self.old = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.plist = os.path.join(self.old, "pulse.plist")
        p = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.new, "NETCHECK_OLD_DATA_DIR": self.old, "NETCHECK_OLD_PULSE_PLIST": self.plist})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.new)
        self.addCleanup(shutil.rmtree, self.old)
        os.makedirs(os.path.join(self.old, "history"))
        os.makedirs(os.path.join(self.old, "monitor"))

    def result(self, rid, **extra):
        mode = rid.split("-")[2]
        r = dict({"id": rid, "mode": mode, "started_at": "2026-12-01T10:00:00", "analysis": {"history_summary": {"id": rid, "mode": mode, "download": 95.5}}}, **extra)
        with open(os.path.join(self.old, "history", rid + ".json"), "w", encoding="utf-8") as f:
            json.dump(r, f)

    def day(self, name, rows, tail=""):
        with open(os.path.join(self.old, "monitor", name), "a", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)
            f.write(tail)

    def test_everything_moves_and_source_is_untouched(self):
        for i in range(12):
            self.result("202612%02d-101500-speed" % (i + 1))
        self.result("20261220-101500-full-2")
        self.day("2026-12-01.jsonl", [{"t": 100 + i, "k": "base:gateway", "ms": 1.5, "loss": 0} for i in range(50)], tail='{"t": 1')
        with open(os.path.join(self.old, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"theme": "dark", "favorites": ["cs2:fra"], "profile": "quick", "update_source": "https://example.com/latest.json"}, f)
        before = snapshot(self.old)
        importer.settings()
        self.assertEqual(importer.data(), {"results": 13, "days": 1})
        self.assertEqual(snapshot(self.old), before)
        items = history.list_results()
        self.assertEqual(len(items), 13)
        self.assertEqual(items[0]["id"], "20261220-101500-full-2")
        self.assertEqual(items[-1]["download"], 95.5)
        self.assertEqual(history.load_result("20261203-101500-speed")["imported_from"], "NetCheck")
        self.assertEqual(len(monitor.load_samples(0, 1e12) if False else open(os.path.join(self.new, "monitor", "2026-12-01.jsonl")).readlines()), 50)
        s = history.load_settings()
        self.assertEqual((s["theme"], s["favorites"], s["profile"]), ("dark", ["cs2:fra"], "quick"))
        self.assertEqual(s["update_source"], history.DEFAULT_SETTINGS["update_source"])          # канал обновлений — свой
        self.assertEqual((importer.summary()["results"], importer.summary()["days"], importer.summary()["settings"]), (13, 1, True))

    def test_second_run_adds_only_new_and_respects_deletion(self):
        self.result("20261201-101500-ping")
        self.result("20261202-101500-ping")
        importer.data()
        history.delete_result("20261201-101500-ping")
        self.assertEqual(importer.data(), {"results": 0, "days": 0})
        self.result("20261203-101500-ping")                          # прежним приложением пользуются дальше
        self.assertEqual(importer.data()["results"], 1)
        self.assertEqual([s["id"] for s in history.list_results()], ["20261203-101500-ping", "20261202-101500-ping"])

    def test_same_second_in_both_apps(self):
        rid = "20261201-101500-speed"
        history.save_result({"id": rid, "mode": "speed", "mine": True, "analysis": {"history_summary": {"id": rid}}})
        self.result(rid)
        importer.data()
        self.assertTrue(history.load_result(rid)["mine"])
        self.assertEqual(sorted(s["id"] for s in history.list_results()), [rid, rid + "-2"])
        self.assertEqual(history.load_result(rid + "-2")["id"], rid + "-2")

    def test_broken_files_do_not_stop_the_rest(self):
        self.result("20261201-101500-ping")
        for name, text in (("20261202-101500-ping.json", "{oops"), ("20261203-101500-ping.json", "[1]"), ("20261204-101500-ping.json", '{"analysis": 5}'),
                           ("../evil.json", "{}"), ("index.json", "[]"), ("notes.txt", "x")):
            with open(os.path.join(self.old, "history", os.path.basename(name)), "w", encoding="utf-8") as f:
                f.write(text)
        self.assertEqual(importer.data()["results"], 1)
        with open(os.path.join(self.old, "history", "20261202-101500-ping.json"), "w", encoding="utf-8") as f:   # файл дописали — берём со второго раза
            json.dump({"id": "20261202-101500-ping", "mode": "ping"}, f)
        self.assertEqual(importer.data()["results"], 1)

    def test_monitor_days_merge(self):
        self.day("2026-12-05.jsonl", [{"t": 100, "k": "a", "ms": 1}, {"t": 300, "k": "a", "ms": 3}])
        os.makedirs(os.path.join(self.new, "monitor"))
        with open(os.path.join(self.new, "monitor", "2026-12-05.jsonl"), "w", encoding="utf-8") as f:
            f.write('{"t": 200, "k": "a", "ms": 2}\n{"t": 300, "k": "a", "ms": 9}\n')
        importer.data()
        self.day("2026-12-05.jsonl", [{"t": 400, "k": "a", "ms": 4}])
        os.utime(os.path.join(self.old, "monitor", "2026-12-05.jsonl"), (5, 5))
        self.assertEqual(importer.data()["days"], 1)
        with open(os.path.join(self.new, "monitor", "2026-12-05.jsonl"), encoding="utf-8") as f:
            rows = [json.loads(x) for x in f]
        self.assertEqual([(r["t"], r["ms"]) for r in rows], [(100, 1), (200, 2), (300, 9), (400, 4)])   # своё не затирается

    def test_old_days_survive_pruning(self):
        for d in range(1, 29):
            self.day("2026-01-%02d.jsonl" % d, [{"t": d, "k": "a", "ms": 1}])
        importer.data()
        monitor.Monitor(lambda: False, mock.Mock())._prune()
        self.assertEqual(len(os.listdir(os.path.join(self.new, "monitor"))), 28)

    def test_own_settings_win(self):
        history.save_settings({"theme": "light"})
        with open(os.path.join(self.old, "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"theme": "dark"}, f)
        importer.settings()
        self.assertEqual(history.load_settings()["theme"], "light")

    def test_pulse_look(self):
        with open(self.plist, "wb") as f:
            plistlib.dump({"interval": 1.0, "transparency": 0.0, "animated": False, "range": 3600.0, "mbTemp": True, "mbCPU": False, "page": "cpu"}, f)
        importer.settings()
        s = history.load_settings()
        self.assertEqual((s["sys_interval"], s["transparency"], s["animated"], s["chart_range"]), (1, 0.0, False, 3600))
        self.assertFalse(any(s[k] for k in ("mb_cpu", "mb_gpu", "mb_memory", "mb_temp")))      # числа сами не включаются…
        self.assertEqual(importer.summary()["pulse_menubar"], ["mb_gpu", "mb_memory", "mb_temp"])   # …но предлагаются
        history.save_settings({"transparency": 0.5})
        importer.settings()
        self.assertEqual(history.load_settings()["transparency"], 0.5)                         # второй раз не перезаписывает

    def test_nothing_to_import(self):
        shutil.rmtree(os.path.join(self.old, "history"))
        shutil.rmtree(os.path.join(self.old, "monitor"))
        importer.settings()
        self.assertEqual(importer.data(), {"results": 0, "days": 0})
        with mock.patch.dict(os.environ, {"NETCHECK_OLD_DATA_DIR": self.new}):          # сам себя не переносит
            history.save_result({"id": "20261201-101500-ping", "mode": "ping"})
            self.assertEqual(importer.data()["results"], 0)


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.dir})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir)

    def test_new_keys_validated(self):
        s = history.save_settings({"sys_interval": 3, "transparency": 7, "last_page": "../x", "chart_range": True, "mb_cpu": 1, "lan_enabled": 0})
        self.assertEqual((s["sys_interval"], s["transparency"], s["last_page"], s["chart_range"], s["mb_cpu"], s["lan_enabled"]), (2, 1.0, "overview", 180, True, False))
        s = history.save_settings({"sys_interval": 5, "transparency": float("nan"), "last_page": "network", "chart_range": 86400})
        self.assertEqual((s["sys_interval"], s["transparency"], s["last_page"], s["chart_range"]), (5, 1.0, "network", 86400))

    def test_cache_sees_outside_changes_and_is_not_shared(self):
        history.save_settings({"favorites": ["a"]})
        s = history.load_settings()
        s["favorites"].append("чужое")
        self.assertEqual(history.load_settings()["favorites"], ["a"])
        with open(os.path.join(self.dir, "settings.json"), "w", encoding="utf-8") as f:
            f.write('{"theme": "dark"}')
        self.assertEqual(history.load_settings()["theme"], "dark")
        os.remove(os.path.join(self.dir, "settings.json"))
        self.assertEqual(history.load_settings()["theme"], "auto")


if __name__ == "__main__":
    unittest.main()

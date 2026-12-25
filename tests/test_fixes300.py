"""Ошибки, найденные вторым проходом проверки 3.0: каждая закреплена тестом."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from . import helpers
from .test_lan import LanCase
from netcheck import analysis, history, importer, jobs, monitor, paths, probes, server


class DataDir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.dir})
        p.start()
        self.addCleanup(p.stop)


class LanStopTest(LanCase):
    def test_new_connection_during_shutdown_does_not_hang(self):
        """Сервер останавливается под замком, а поток приёма в эту минуту впускает телефон: раньше они ждали друг друга вечно."""
        self.lan.enable()
        srv = self.lan._server
        self.assertIsNotNone(srv)
        host, port = self.lan.host.split(":")
        inside, real = threading.Event(), self.lan.admit

        def slow(sock, ip):
            inside.set()
            time.sleep(0.5)         # остановка успевает взять замок
            return real(sock, ip)
        self.lan.admit = slow
        with socket.create_connection((host, int(port)), timeout=5):
            self.assertTrue(inside.wait(5))
            t = threading.Thread(target=self.lan.stop, daemon=True)
            t.start()
            t.join(6)
        self.assertFalse(t.is_alive(), "остановка доступа зависла")


class MonitorTest(DataDir):
    def setUp(self):
        super().setUp()
        self.sent, self.route, self.ms = [], {"gateway": "192.0.2.1"}, {}
        self.m = monitor.Monitor(lambda: False, threading.Event())
        for p in (mock.patch.object(monitor.netinfo, "default_route", lambda: self.route), mock.patch.object(probes, "run_probe", self.probe),
                  mock.patch.object(monitor, "notify", lambda t, x: self.sent.append(x))):
            p.start()
            self.addCleanup(p.stop)

    def probe(self, spec, count, interval=None, cancel=None):
        v = self.ms.get(spec["key"], 20.0)
        return {"stats": {"median": v, "loss": 0 if v else 100, "sent": count, "recv": count if v else 0}}

    @staticmethod
    def log():
        now = time.time()
        return monitor.load_samples(now - 3600, now + 5)

    def aim(self, *keys):
        self.m._targets = [{"key": k, "label": k, "method": "icmp", "host": "192.0.2.9"} for k in keys]
        self.m._targets_t, self.m._gw = time.time(), self.route["gateway"]

    def cut(self, *silent):
        for _ in range(12):
            self.m.tick({})
        self.ms = {k: None for k in silent}

    def test_provider_is_blamed_only_when_the_router_answered(self):
        self.aim("base:gateway", "base:1.1.1.1", "g/a")
        self.cut("base:1.1.1.1", "g/a")
        self.m.tick({})
        self.assertEqual(self.sent, ["Интернет пропал, роутер отвечает — похоже, дело в провайдере"])

    def test_no_wifi_is_one_alert_about_the_mac(self):
        self.aim("base:gateway", "base:1.1.1.1", "g/a")
        self.cut("base:1.1.1.1", "g/a")
        self.route = {"gateway": None}
        self.aim("base:1.1.1.1", "g/a")         # роутера больше нет среди целей
        for _ in range(3):
            self.m.tick({})
            self.m.cool.clear()                 # будто прошло 15 минут
        self.assertEqual(self.sent, ["Нет связи: Mac не подключён к сети"])

    def test_removed_region_leaves_the_menu_bar(self):
        self.aim("base:1.1.1.1", "g/old")
        self.m.tick({})
        self.aim("base:1.1.1.1", "g/new")
        self.m.tick({})
        self.assertEqual(set(self.m.read(24)["last"]), {"base:1.1.1.1", "g/new"})
        again = monitor.Monitor(lambda: False, threading.Event())       # и после перезапуска
        with open(os.path.join(monitor.monitor_dir(), time.strftime("%Y-%m-%d") + ".jsonl"), "r+", encoding="utf-8") as f:
            rows = [json.loads(x) for x in f]
            for r in rows[:2]:
                r["t"] -= 60
            f.seek(0)
            f.truncate()
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        self.assertEqual(set(again.read(24)["last"]), {"base:1.1.1.1", "g/new"})

    def test_broken_bytes_do_not_hide_the_log(self):
        now = int(time.time())
        day = os.path.join(monitor.monitor_dir(), time.strftime("%Y-%m-%d") + ".jsonl")
        good = json.dumps({"t": now, "k": "g/a", "ms": 20, "loss": 0}).encode()
        with open(day, "wb") as f:
            f.write(b"\xff\xfe\x00\n" + good + b"\n[1]\nnull\n" + b'{"t": 1e400, "k": "g/a"}\n{"t": ' + str(now).encode() + b', "k": "g/a", "ms": "x", "loss": {}}\n')
        with open(os.path.join(monitor.monitor_dir(), monitor.ALERTS), "wb") as f:
            f.write(b"\xd0\n" + json.dumps({"t": now, "key": "g/a", "text": "скачок"}).encode() + b"\n" + b'{"t": 1e400, "key": "a", "text": "b"}\n')
        self.m.start()
        self.addCleanup(self.m.quit.set)
        for hours in (24, 168):
            d = self.m.read(hours)
            self.assertIn(20, [p[1] for p in d["series"]["g/a"]])
            self.assertEqual([a["text"] for a in d["alerts"]], ["скачок"])
        self.assertGreaterEqual(len(monitor.load_samples(now - 100)), 1)

    def test_measurement_broken_by_sleep_is_dropped(self):
        self.aim("base:1.1.1.1", "g/a")
        self.cut("base:1.1.1.1", "g/a")
        real, jump = time.time, [0.0]
        probe = self.probe

        def asleep(spec, count, interval=None, cancel=None):
            jump[0] = 900.0
            return probe(spec, count)
        before = len(self.log())
        with mock.patch.object(probes, "run_probe", asleep), mock.patch.object(monitor.time, "time", lambda: real() + jump[0]):
            self.assertFalse(self.m.tick({}))
        self.assertEqual((self.sent, len(self.log())), ([], before))
        self.assertFalse(self.m.tick({}, quiet=True, waking=True), "Wi-Fi после сна ещё не поднялся: это не потери")
        self.assertEqual(len(self.log()), before)

    def test_request_during_a_measurement_is_not_lost(self):
        ticks = []

        def tick(s, quiet=False, waking=False):
            ticks.append(time.monotonic())
            if len(ticks) == 1:
                self.m.wake.set()           # «Измерить сейчас» посреди замера
            return True
        self.m.tick = tick
        self.m.quit = mock.Mock(is_set=lambda: len(ticks) > 1, wait=lambda t: False)
        t = threading.Thread(target=self.m._loop, daemon=True)
        t.start()
        t.join(5)
        self.assertEqual(len(ticks), 2)

    def test_folder_without_write_access(self):
        self.aim("base:1.1.1.1")
        real = open

        def deny(path, mode="r", *a, **k):
            if "a" in mode:
                raise PermissionError(13, "Permission denied")
            return real(path, mode, *a, **k)
        with mock.patch("builtins.open", deny):
            self.m.tick({})
        self.assertIn("нет права записи", self.m.read(24)["trouble"])
        self.m.tick({})
        self.assertIsNone(self.m.read(24)["trouble"])


class JobTest(DataDir):
    def job(self, mode="speed"):
        j = jobs.Job(mode, {})
        return j, jobs.Runner(j, lambda: [])

    def measured(self, r):
        r.result["speed"]["cloudflare"] = {"download": {"ok": True, "bytes": 5e7, "mbps": {"mean": 90.0, "median": 91.0, "peak": 95.0}, "latency": {"median": 40, "recv": 9}},
                                           "latency": {"idle": {"median": 12.0, "recv": 20}}}

    def test_cancelled_test_keeps_what_was_measured(self):
        j, r = self.job()

        def measure():
            self.measured(r)
            j.cancel.set()
            j.check()
        r.measure = measure
        r.run()
        self.assertEqual((j.state, j.result["analysis"]["speed"]["download"]), ("cancelled", 90.0))
        self.assertEqual((j.result["analysis"]["headline"], j.result["analysis"]["conclusions"]), ("Тест отменён", []))
        self.assertEqual(history.list_results(), [])

    def test_cancel_at_the_very_end_is_a_cancel(self):
        j, r = self.job()
        r.measure = lambda: j.cancel.set()
        r.run()
        self.assertEqual((j.state, history.list_results()), ("cancelled", []))

    def test_sleep_during_a_test_is_not_a_result(self):
        j, r = self.job()
        real, jump = time.time, [0.0]

        def measure():
            self.measured(r)
            j.step("down", "running")
            time.sleep(0.2)
            jump[0] = 600.0
            self.assertTrue(j.cancel.wait(5), "сон не замечен")
            j.check()
        r.measure = measure
        with mock.patch.object(jobs.time, "time", lambda: real() + jump[0]):
            r.run()
        self.assertEqual((j.state, j.result["analysis"]["headline"]), ("cancelled", "Mac спал во время теста"))
        self.assertGreater(j.result["slept"], 500)
        self.assertNotIn("download", j.result["speed"]["cloudflare"])      # во время сна шло именно скачивание
        self.assertEqual(history.list_results(), [])

    def test_cancelled_result_can_be_saved_after_the_next_test(self):
        m = jobs.JobManager()
        with mock.patch.object(jobs.Runner, "measure", lambda r: r.job.cancel.set()):
            first = m.start("ping", {})
            first.thread.join(5)
            second = m.start("ping", {})
            second.thread.join(5)
        self.assertEqual(m.result(first.id)["id"], first.id)
        self.assertEqual(m.result(second.id)["id"], second.id)
        self.assertIsNone(m.result("20200101-000000-ping"))


class HistoryTest(DataDir):
    def test_strange_values_do_not_break_the_list(self):
        d = paths.history_dir()
        good = {"id": "20261201-101500-speed", "mode": "speed", "download": 90.5, "games": {"g/a": 20}}
        rows = [None, 5, [], {"id": 7}, {"id": "../x"}, good, {"id": "20261202-101500-ping", "download": "быстро", "started_at": 5, "games": ["g/a"]}]
        with open(os.path.join(d, "index.json"), "w") as f:
            json.dump(rows, f)
        got = history.list_results()
        self.assertEqual(got, [good, {"id": "20261202-101500-ping", "games": {}}])
        analysis.build({"id": "x", "mode": "speed"}, got)
        monitor.Monitor(lambda: False, threading.Event()).targets({})
        os.remove(os.path.join(d, "index.json"))
        for rid, a in (("20261203-101500-ping", []), ("20261204-101500-ping", {"history_summary": [1]})):
            with open(os.path.join(d, rid + ".json"), "w") as f:
                json.dump({"id": rid, "analysis": a}, f)
        self.assertEqual([x["id"] for x in history.list_results()], ["20261204-101500-ping", "20261203-101500-ping"])
        self.assertNotIn("analysis", history.load_result("20261203-101500-ping"))

    def test_interrupted_import_leaves_no_doubles(self):
        old = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, old)
        os.makedirs(os.path.join(old, "history"))
        for n in range(6):
            rid = "2026120%d-101500-speed" % (n + 1)
            with open(os.path.join(old, "history", rid + ".json"), "w") as f:
                json.dump({"id": rid, "mode": "speed"}, f)
        real, n = history._atomic_write, [0]

        def dies(path, data):
            n[0] += 1
            if n[0] > 3:
                raise KeyboardInterrupt
            real(path, data)
        with mock.patch.dict(os.environ, {"NETCHECK_OLD_DATA_DIR": old}):
            with mock.patch.object(history, "_atomic_write", dies), self.assertRaises(KeyboardInterrupt):
                importer.data()
            importer.data()
            importer.data()
        self.assertEqual(len(history.list_results()), 6)
        self.assertEqual(len([x for x in os.listdir(paths.history_dir()) if x != "index.json"]), 6)


class ServerTest(DataDir):
    def test_goodbye_is_not_activity(self):
        app = server.App("tok")
        srv = server.make_server(app)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        app.sensors = mock.Mock()
        import http.client
        for path in ("/api/bye", "/api/system/leave?viewer=x"):
            c = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
            c.request("POST", path, headers={"X-NetCheck-Token": "tok", "Content-Length": "0"})
            self.assertEqual(c.getresponse().status, 200)
            c.close()
        self.assertLessEqual(app.last_seen, app.bye_at)

    def test_disk_errors_in_plain_words(self):
        self.assertIn("нет права записи", paths.problem(PermissionError(13, "Permission denied")))
        self.assertIn("кончилось место", paths.problem(OSError(28, "No space left on device")))


@unittest.skipUnless(os.path.exists("/usr/local/bin/python3") or sys.platform == "darwin", "лаунчер ищет Python там, где он бывает на Mac")
class LauncherTest(unittest.TestCase):
    """Настоящий launcher.sh: окно запускает его и получает работающий сервер, а потом его код завершения."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        res = os.path.join(self.dir, "NetPulse.app", "Contents", "Resources")
        os.makedirs(res)
        for name in ("run.py", "launcher.sh", "Window.swift", "compile.sh"):
            shutil.copy(os.path.join(helpers.APP, name), res)
        for name in ("netcheck", "web", "sensors"):
            shutil.copytree(os.path.join(helpers.APP, name), os.path.join(res, name), ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(self.dir, "home", "Desktop"))
        self.res = res
        self.port = os.path.join(self.dir, "port")
        self.env = {"PATH": os.environ["PATH"], "HOME": os.path.join(self.dir, "home"), "NETCHECK_DATA_DIR": os.path.join(self.dir, "data"),
                    "NETCHECK_LOG_DIR": os.path.join(self.dir, "logs")}

    def serve(self):
        p = subprocess.Popen(["/bin/bash", os.path.join(self.res, "launcher.sh"), "--serve", self.port], env=self.env, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        end = time.monotonic() + 30
        while time.monotonic() < end and p.poll() is None:
            try:
                with open(self.port) as f:
                    text = f.read()
                if text.endswith("\n"):
                    return p, text.split()
            except OSError:
                pass
            time.sleep(0.05)
        self.fail("сервер не ответил")

    def test_serve_and_quit(self):
        import http.client
        p, (port, token) = self.serve()
        c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=5)
        c.request("POST", "/api/quit", headers={"X-NetCheck-Token": token, "Content-Length": "0"})
        self.assertEqual(c.getresponse().status, 200)
        c.close()
        self.assertEqual(p.wait(12), 0)     # тот же процесс, что запустило окно: код завершения виден сразу

    def test_crash_is_visible(self):
        with open(os.path.join(self.res, "run.py"), "w") as f:
            f.write("raise SystemExit(7)\n")
        p = subprocess.run(["/bin/bash", os.path.join(self.res, "launcher.sh"), "--serve", self.port], env=self.env, stdin=subprocess.DEVNULL, timeout=30)
        self.assertEqual(p.returncode, 7)

    @unittest.skipIf(sys.platform == "darwin", "показал бы настоящий диалог")
    def test_failure_report(self):
        subprocess.run(["/bin/bash", os.path.join(self.res, "launcher.sh"), "--failed", "проверка отчёта"], env=self.env, stdin=subprocess.DEVNULL, timeout=30)
        desk = os.path.join(self.dir, "home", "Desktop")
        names = os.listdir(desk)
        self.assertEqual(len(names), 1)
        with open(os.path.join(desk, names[0]), encoding="utf-8") as f:
            self.assertIn("Причина: проверка отчёта", f.read())


if __name__ == "__main__":
    unittest.main()

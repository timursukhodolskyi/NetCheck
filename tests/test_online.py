"""Нет интернета, нет Wi-Fi, обрыв посреди теста: программа не ждёт впустую, называет одну причину и не портит историю нулями."""
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.helpers import ROOT  # noqa: F401
from tests.test_server_jobs import NET_PATCHES, small_catalog
from netcheck import analysis, compare, export, history, jobs, monitor, netinfo, online, probes, report, speed, targets


class WordsTest(unittest.TestCase):
    def test_errors_in_plain_words(self):
        for error, words in ((socket.gaierror(8, "nodename nor servname provided, or not known"), "адрес сервера не найден"),
                             ("DNS: nodename nor servname provided, or not known", "адрес сервера не найден"),
                             (OSError(51, "Network is unreachable"), "нет сети"),
                             (OSError(65, "No route to host"), "до сервера нет пути"),
                             (socket.timeout("timed out"), "сервер не ответил вовремя"),
                             (TimeoutError(60, "Operation timed out"), "сервер не ответил вовремя"),
                             (ConnectionResetError(54, "Connection reset by peer"), "соединение оборвалось"),
                             (BrokenPipeError(32, "Broken pipe"), "соединение оборвалось"),
                             (ConnectionRefusedError(61, "Connection refused"), "сервер отклонил соединение")):
            self.assertEqual(online.reason(error), words, repr(error))
        self.assertEqual(online.reason("HTTP 503 при скачивании"), "HTTP 503 при скачивании")
        self.assertEqual(online.reason(ValueError()), "ValueError")

    def test_cut_is_found_by_the_quiet_tail(self):
        d = {"bytes": 5, "duration": 8.0, "per_second": [90, 91, 0, 0, 0]}
        self.assertEqual(online.cut_at(d), 5)
        self.assertIsNone(online.cut_at(dict(d, per_second=[90, 0, 0, 91])))        # провал, но передача дошла до конца
        self.assertIsNone(online.cut_at(dict(d, per_second=[90, 91, 0])))           # одна тихая секунда ещё не обрыв…
        self.assertEqual(online.cut_at(dict(d, per_second=[90, 91, 0]), 1), 7)      # …если не известно, что связь пропала
        self.assertIsNone(online.cut_at({"bytes": 0, "per_second": []}))
        self.assertIsNone(online.cut_at(None))

    def test_nothing_transferred_is_unknown_not_zero(self):
        t = speed.CloudflareTest(threading.Event())
        samples = [(i * 0.1, 0) for i in range(81)]
        r = t._summarize("download", samples, 8.0, 4, ["нет сети"], [], [None], [None], [0.1])
        self.assertFalse(r["ok"])
        self.assertEqual((r["mbps"]["mean"], r["mbps"]["peak"], r["per_second"], r["series"]), (None, None, [], []))


def direction(name, mbps=80.0, per=None):
    per = per if per is not None else [mbps] * 6
    sent = sum(per)
    return {"direction": name, "streams": 4, "duration": 8.0, "bytes": int(sent * 125000), "ok": sent > 0, "per_second": per, "series": [],
            "mbps": {"mean": mbps if sent else None, "peak": mbps if sent else None, "median": mbps if sent else None, "p95": mbps if sent else None, "stability": 95 if sent else None},
            "latency": {"sent": 5, "recv": 5 if sent else 0, "median": 40.0 if sent else None}, "errors": [] if sent else ["адрес сервера не найден"]}


class FakeServer:
    """Сервер скорости: по одному ответу на каждый этап."""
    idle, stages = True, {}

    def __init__(self, cancel, live=None):
        self.server = {"host": "test", "colo": "FRA"}

    def idle_latency(self, count=20):
        st = {"sent": 5, "recv": 5, "median": 12.0} if self.idle else {"sent": 3, "recv": 0, "median": None}
        return {"http": st, "server_rtt": {}, "samples": []}

    def run_direction(self, name, duration, streams, extra_monitors=None):
        return self.stages[name]


class NoInternetTest(unittest.TestCase):
    """Настоящий сценарий теста, где подменены только замеры: alive — кто отвечает прямо сейчас."""
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.alive = {"gateway"}
        self.probed = []
        nets = dict(NET_PATCHES, isp_info=lambda: {"error": "не удалось узнать внешний IP: нет сети"} if "isp" not in self.alive
                    else {"ip": "203.0.113.5", "isp": "Test ISP"})

        def probe(spec, count, cancel=None, on_sample=None, interval=None):
            self.probed.append(spec["host"])
            r = probes.new_result(spec["method"], spec["host"], spec.get("port"))
            who = "gateway" if spec["host"] == "192.168.1.1" else "internet"
            r["samples"] = [2.0 if who == "gateway" else 15.0] * count if who in self.alive else [None] * count
            return probes.finish(r)
        ps = [mock.patch.object(netinfo, k, v) for k, v in nets.items()] + [
            mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.dir}),
            mock.patch.object(probes, "run_probe", probe),
            mock.patch.object(probes, "icmp_ping", lambda host, count=5, cancel=None, **k: probe({"method": "icmp", "host": host}, count)),
            mock.patch.object(probes, "tcp_rtt_once", lambda ip, port, timeout=2.0: (15.0, None) if "internet" in self.alive else (None, "timeout")),
            mock.patch.object(probes, "resolve", lambda host, timeout=4.0: (["192.0.2.9"], 1.0, None) if "internet" in self.alive else ([], None, "DNS: Unknown host")),
            mock.patch.object(targets, "load_catalog", lambda *a, **k: small_catalog()),
            mock.patch.object(speed, "network_quality_available", lambda: False),
            mock.patch.object(speed, "CloudflareTest", FakeServer)]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)

    def run_job(self, mode, **settings):
        m = jobs.JobManager()
        j = m.start(mode, dict({"profile": "quick", "selection": ["g/r1", "g/r2"], "video_test": False}, **settings))
        j.thread.join(20)
        self.assertEqual(j.state, "done", j.errors)
        r = history.load_result(j.id)
        self.assertEqual(r["analysis"], json.loads(json.dumps(j.result["analysis"])))
        return j, r, r["analysis"]

    def titles(self, a, *levels):
        return [c["title"] for c in a["conclusions"] if c["level"] in levels]

    def test_no_internet_is_one_answer(self):
        for mode in ("ping", "speed", "full"):
            t0 = time.time()
            j, r, a = self.run_job(mode, profile="detailed")
            self.assertLess(time.time() - t0, 5, "без интернета остальные шаги не ждут")
            self.assertEqual((a["link"], a["headline"]), ("internet", "Нет интернета"))
            self.assertEqual(self.titles(a, "bad", "warn"), ["Нет интернета, хотя роутер отвечает"])
            self.assertIn("До роутера 2,0 мс", a["conclusions"][0]["text"])
            states = {s["id"]: s["state"] for s in j.steps}
            self.assertEqual((states.pop("net"), states.pop("analysis")), ("error", "done"))
            self.assertEqual(set(states.values()), {"skipped"})
            self.assertEqual(j.progress, 1.0)
            row = history.list_results()[0]
            self.assertEqual((row["link"], row["download"], row["upload"], row["idle_ping"], row["game_ping"], row["games"]), ("internet", None, None, None, None, {}))
            text = report.to_text(r)
            self.assertIn("Нет интернета", text)
            self.assertNotIn("0,0 Мбит/с", text)
            self.assertNotIn("Что потянет интернет", text)

    def test_router_is_silent_too(self):
        self.alive = set()
        _, r, a = self.run_job("ping")
        self.assertEqual(self.titles(a, "bad", "warn"), ["Нет интернета"])
        self.assertEqual(r["offline"], {"router": False})

    def test_no_network_at_all(self):
        with mock.patch.object(netinfo, "default_route", lambda: {"gateway": None, "interface": None, "error": "нет маршрута"}), \
                mock.patch.object(netinfo, "wifi_info", lambda: {"available": True, "connected": False}):
            _, _, a = self.run_job("full")
        self.assertEqual((a["link"], a["headline"]), ("network", "Mac не подключён к сети"))
        self.assertEqual(self.titles(a, "bad", "warn", "info", "good"), ["Mac не подключён к сети"])
        self.assertEqual(self.probed, [], "без сети и спрашивать некого")

    def test_wifi_without_address(self):
        with mock.patch.object(netinfo, "default_route", lambda: {"gateway": None, "interface": None}):
            _, _, a = self.run_job("ping")
        self.assertEqual(self.titles(a, "bad"), ["Роутер не выдал адрес"])

    def test_provider_lookup_failed_but_internet_works(self):
        self.alive = {"gateway", "internet"}
        j, _, a = self.run_job("ping")
        self.assertNotIn("link", a)
        self.assertEqual({s["state"] for s in j.steps}, {"done"})
        self.assertEqual(history.list_results()[0]["game_ping"], 15.0)

    def test_ping_blocked_but_internet_works(self):
        """Сеть режет ping: ни один сервер не ответил, но TCP проходит — это не «нет интернета»."""
        self.alive = {"gateway", "isp"}
        with mock.patch.object(probes, "tcp_rtt_once", lambda ip, port, timeout=2.0: (15.0, None)):
            _, _, a = self.run_job("ping")
        self.assertNotIn("link", a)
        self.assertIn("Ни один сервер не ответил: Игра", self.titles(a, "warn"))

    def test_connection_lost_between_download_and_upload(self):
        self.alive = {"gateway", "internet", "isp"}

        class Dropping(FakeServer):
            def run_direction(srv, name, duration, streams, extra_monitors=None):
                if name == "upload":
                    self.alive = {"gateway"}
                    return direction(name, per=[])
                return direction(name)
        with mock.patch.object(speed, "CloudflareTest", Dropping):
            j, _, a = self.run_job("full")
        self.assertEqual((a["link"], a["headline"]), ("lost", "Связь пропала во время теста"))
        self.assertEqual(self.titles(a, "bad", "warn"), ["Связь пропала во время теста"])
        self.assertIn("отдача не измерена", a["conclusions"][0]["text"])
        self.assertIn("Роутер при этом отвечал", a["conclusions"][0]["text"])
        self.assertEqual((a["speed"]["download"], a["speed"]["upload"]), (80.0, None))
        self.assertNotIn("capabilities", a)
        self.assertEqual([s["state"] for s in j.steps if s["id"] in ("down", "up")], ["done", "error"])

    def test_cut_download_is_not_a_result(self):
        self.alive = {"gateway", "internet", "isp"}

        class Cut(FakeServer):
            def run_direction(srv, name, duration, streams, extra_monitors=None):
                self.alive = set()
                return direction(name, mbps=30.0, per=[90.0, 90.0, 0.0, 0.0, 0.0, 0.0])
        with mock.patch.object(speed, "CloudflareTest", Cut):
            _, r, a = self.run_job("speed")
        self.assertIn("скачивание оборвалось на 4-й секунде", a["conclusions"][0]["text"])
        self.assertIn("Роутер тоже не ответил", a["conclusions"][0]["text"])
        self.assertIsNone(a["history_summary"]["download"], "среднее по оборванной передаче в историю не идёт")
        self.assertEqual(r["speed"]["cloudflare"]["download"]["mbps"]["mean"], 30.0, "сами замеры остаются в отчёте")

    def test_only_speed_server_is_silent(self):
        self.alive = {"gateway", "internet", "isp"}

        class Silent(FakeServer):
            idle, stages = False, {"download": direction("download", per=[]), "upload": direction("upload", per=[])}
        with mock.patch.object(speed, "CloudflareTest", Silent):
            j, _, a = self.run_job("speed")
        self.assertEqual(a["link"], "server")
        self.assertEqual(self.titles(a, "bad", "warn"), ["Сервер замера скорости не ответил"])
        self.assertTrue(a["headline"].startswith("Есть замечания"))
        self.assertNotIn("0,0", a["headline"])

    def test_one_direction_failed(self):
        self.alive = {"gateway", "internet", "isp"}

        class NoUpload(FakeServer):
            stages = {"download": direction("download"), "upload": dict(direction("upload", per=[]), errors=["HTTP 403 при отдаче"])}
        with mock.patch.object(speed, "CloudflareTest", NoUpload):
            _, _, a = self.run_job("speed")
        self.assertNotIn("link", a)
        self.assertIn("Отдача не измерена", self.titles(a, "warn"))

    def test_cancel_while_checking_the_internet(self):
        started, go = threading.Event(), threading.Event()

        def slow(ip, port, timeout=2.0):
            started.set()
            go.wait(3)
            return None, "timeout"
        with mock.patch.object(probes, "tcp_rtt_once", slow):
            m = jobs.JobManager()
            j = m.start("ping", {"profile": "quick"})
            self.assertTrue(started.wait(5))
            self.assertTrue(m.cancel())
            go.set()
            j.thread.join(5)
        self.assertEqual(j.state, "cancelled")
        self.assertEqual(history.list_results(), [])


class CompareTest(unittest.TestCase):
    def test_asks_once_two_servers_in_a_row_are_silent(self):
        calls = []

        def silent():
            calls.append(1)
            raise jobs.NoInternet()
        with mock.patch.object(compare, "_measure", side_effect=OSError(51, "Network is unreachable")), \
                mock.patch.object(compare, "_ookla", side_effect=OSError(51, "Network is unreachable")):
            with self.assertRaises(jobs.NoInternet):
                compare.run(threading.Event(), silent=silent)
        self.assertEqual(calls, [1])

    def test_asks_at_once_when_a_transfer_breaks(self):
        asked = []
        with mock.patch.object(compare, "_measure", return_value={"down": 20.0, "cut": True}):
            with self.assertRaises(jobs.NoInternet):
                compare.run(threading.Event(), silent=lambda: asked.append(1) or (_ for _ in ()).throw(jobs.NoInternet()))
        self.assertEqual(asked, [1])

    def test_silent_dns_server_is_left_quickly(self):
        asked = []

        def query(server, name, qtype=1, timeout=2.0):
            asked.append(server)
            ok = server == "192.0.2.53"
            return {"ms": 5.0 if ok else None, "rcode": "NOERROR" if ok else None, "answers": [], "error": None if ok else "timeout"}
        with mock.patch.object(probes, "dns_query", query), mock.patch.object(probes, "resolve", lambda *a, **k: ([], None, "DNS: нет ответа")):
            r = netinfo.dns_benchmark(["192.0.2.53"])["resolvers"]
        self.assertEqual(r["192.0.2.53"]["failures"], 0)
        self.assertEqual({k: v["failures"] for k, v in r.items() if k != "192.0.2.53"}, {ip: 3 for ip, *_ in netinfo.PUBLIC_RESOLVERS})
        self.assertEqual(asked.count("8.8.8.8"), 6, "три имени по два запроса — и хватит")

    def test_broken_tests_do_not_change_the_usual(self):
        hist = [{"id": "b", "download": None, "idle_ping": 300.0, "link": "lost"}, {"id": "c", "download": 100.0, "idle_ping": 10.0}]
        c = analysis.compare_with_history({"id": "a", "download": 100.0, "idle_ping": 10.0}, hist)
        self.assertEqual((c["count"], [m["average"] for m in c["metrics"]]), (1, [100.0, 10.0]))

    def test_csv_names_the_reason(self):
        text = export.history_csv([{"id": "a", "mode": "ping", "started_at": "2026-01-02T03:04:05", "link": "internet"}])
        self.assertIn(";пинг (нет интернета);", text)


class MonitorMemoryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        for p in (mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.dir}), mock.patch.object(monitor, "notify", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)

    def mk(self):
        quit_event = threading.Event()
        m = monitor.Monitor(lambda: False, quit_event)
        self.addCleanup(quit_event.set)
        return m

    def test_spikes_survive_a_restart(self):
        m = self.mk()
        m._alert([("g/a", "Игра: пинг 200 мс — обычно 30 мс", False)], 3)
        again = self.mk()
        again.start()
        self.assertEqual([a["text"] for a in again.read(24)["alerts"]], ["Игра: пинг 200 мс — обычно 30 мс"])
        self.assertTrue(again.now()["alert"], "скачок был только что: перезапуск этого не отменяет")
        again._alert([("g/b", "Другая: потери 40%", False)], 3)
        self.assertEqual([a["key"] for a in again.read(24)["alerts"]], ["g/b", "g/a"])

    def test_old_and_broken_lines_are_dropped(self):
        path = os.path.join(monitor.monitor_dir(), monitor.ALERTS)
        now = int(time.time())
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"t": now - 40 * 86400, "key": "g/a", "text": "давно"}) + "\n{не json\n[1]\n")
            for i in range(2100):
                f.write(json.dumps({"t": now - 5000 + i, "key": "g/a", "text": "скачок %d" % i}, ensure_ascii=False) + "\n")
        got = monitor.load_alerts()
        self.assertEqual((len(got), got[0]["text"], got[-1]["text"]), (50, "скачок 2099", "скачок 2050"))
        with open(path, encoding="utf-8") as f:
            self.assertEqual(len(f.readlines()), 1000, "разросшийся список укорочен")

    def test_monitor_ignores_the_list_of_spikes(self):
        self.mk()._alert([("g/a", "скачок", False)], 3)
        self.assertEqual(monitor.load_samples(time.time() - 86400), [])
        self.mk()._prune()
        self.assertTrue(os.path.exists(os.path.join(monitor.monitor_dir(), monitor.ALERTS)))

    def test_router_that_appears_later_is_watched(self):
        """Mac включился раньше, чем поднялся Wi-Fi: роутер добавляется к целям сразу, а не через полчаса."""
        m, route = self.mk(), {"gateway": None}
        seen = []

        def probe(spec, count, interval=None, cancel=None):
            seen.append(spec["key"])
            r = probes.new_result("icmp", spec["host"])
            r["samples"] = [10.0] * count
            return probes.finish(r)
        with mock.patch.object(netinfo, "default_route", lambda: route), mock.patch.object(probes, "run_probe", probe):
            m.tick({"monitor_alerts": True})
            self.assertEqual(seen, ["base:1.1.1.1"])
            route["gateway"] = "192.168.1.1"
            m.tick({"monitor_alerts": True})
        self.assertIn("base:gateway", seen)


if __name__ == "__main__":
    unittest.main()

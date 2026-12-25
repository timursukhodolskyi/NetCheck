"""Версия 2.2: маршруты до игр, Wi-Fi, подробный разбор, мониторинг, запасные порты, лента обновлений, сравнение."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.helpers import HERE  # noqa: F401
from netcheck import advice, compare, explain, history, monitor, probes, routes, update

SIM = os.path.join(HERE, "sim")
if SIM not in sys.path:
    sys.path.insert(0, SIM)
os.environ.setdefault("NETCHECK_SIM_STATE", os.path.join(tempfile.mkdtemp(), "state.json"))
import mock_cloudflare  # noqa: E402


def hop(n, ip, rtts, timeouts=0):
    return {"hop": n, "ips": [ip] if ip else [], "rtts": rtts, "timeouts": timeouts, "loss": None}


class RoutesTest(unittest.TestCase):
    OWN = {"81.1.1.1": {"asn": 100, "isp": "Мой провайдер"}, "81.1.1.2": {"asn": 100, "isp": "Мой провайдер"},
           "62.0.0.1": {"asn": 200, "isp": "Транзит"}, "155.133.1.1": {"asn": 32590, "isp": "Valve"},
           "155.133.1.9": {"asn": 32590, "isp": "Valve"}}

    def lookup(self, ip):
        return self.OWN.get(ip, {})

    def test_segments_and_slow_router(self):
        hops = [hop(1, "192.168.1.1", [2.0, 2.5]), hop(2, "100.64.0.1", [8.0]), hop(3, "81.1.1.1", [9.0]),
                hop(4, "81.1.1.2", [60.0, 61.0]),                       # медленно отвечает сам, путь дальше быстрее
                hop(5, "62.0.0.1", [35.0]), hop(6, None, [], 3), hop(7, "155.133.1.1", [38.0]), hop(8, "155.133.1.9", [39.0])]
        a = routes.analyze(hops, "155.133.1.9", 100, self.lookup)
        cls = [r.get("cls") for r in a["rows"]]
        self.assertEqual(cls, ["home", "isp", "isp", "isp", "transit", None, "dest", "dest"])
        self.assertEqual(a["total"], 39.0)
        self.assertTrue(a["reached"])
        self.assertEqual(a["rows"][3]["real"], 35.0)  # 60 мс у роутера — его приоритет ICMP, а не задержка пути
        self.assertAlmostEqual(sum(a["segments"].values()), 39.0, places=1)
        self.assertEqual(a["verdict"]["segment"], "transit")
        self.assertIn("Магистраль", a["verdict"]["title"])
        self.assertIn("+26", a["verdict"]["jump"])

    def test_empty_and_unreachable(self):
        a = routes.analyze([], "1.2.3.4", None, lambda ip: {})
        self.assertIsNone(a["total"])
        self.assertNotIn("verdict", a)
        a = routes.analyze([hop(1, "192.168.0.1", [1.0]), hop(2, None, [], 3)], "1.2.3.4", None,
                           lambda ip: (_ for _ in ()).throw(OSError("dns")))
        self.assertFalse(a["reached"])
        self.assertEqual(a["verdict"]["segment"], "home")


class WifiTest(unittest.TestCase):
    def test_report(self):
        w = {"connected": True, "rssi": -58, "noise": -92, "band": "5", "channel": 149, "width": 40, "tx_rate": 866,
             "ssid": "<redacted>", "redacted": True,
             "neighbors": [{"band": "5", "channel": 149, "rssi": -60}, {"band": "5", "channel": 149, "rssi": -65},
                           {"band": "2.4", "channel": 6, "rssi": -50}, {"band": "2.4", "channel": 1, "rssi": -80},
                           {"band": "5", "channel": None}]}
        r = advice.wifi_report(w)
        self.assertEqual(r["quality"], 80)
        self.assertEqual(r["label"], "хороший")   # как в выводах: −58 дБм
        self.assertIsNone(r["ssid"])
        self.assertEqual(r["recommend"]["5"], 36)
        self.assertEqual(r["recommend"]["2.4"], 11)
        mine = [o for o in r["occupancy"]["5"] if o["mine"]]
        self.assertEqual(mine[0]["n"], 2)
        self.assertTrue(any("149 → 36" in t for t in r["tips"]))
        self.assertTrue(any("40 МГц" in t for t in r["tips"]))
        self.assertIsNone(advice.wifi_report({"connected": False}))
        self.assertIsNotNone(advice.wifi_report({"connected": True}))  # без чисел — не падает


class ExplainTest(unittest.TestCase):
    def test_partial_results_do_not_crash(self):
        self.assertEqual(explain.build({}, {}), [])
        res = {"base": {"gateway": {"stats": {"recv": 10, "median": 2.1, "jitter": 0.4}},
                        "1.1.1.1": {"stats": {"recv": 10, "median": 9.0, "jitter": 1.0, "loss": 0}}},
               "speed": {"compare": {"rows": [{"name": "A", "down": 100.0}, {"name": "B", "down": 40.0}], "spread": 60}},
               "routes": [{"label": "CS2", "analysis": {"total": 30, "segments": {"isp": 20, "home": 2, "transit": 8, "dest": 0},
                                                        "verdict": {"segment": "isp", "title": "t", "text": "x"}}}]}
        an = {"speed": {"download": 300.0, "upload": 5.0, "stability_download": 90, "grade": "B", "rpm": 500},
              "games": [{"name": "CS2", "best": {"name": "Вена", "median": 22.0}}], "wifi": None}
        secs = explain.build(res, an)
        titles = [s["title"] for s in secs]
        self.assertEqual(titles, ["Задержка", "Скорость", "Направления", "Маршрут до игр"])
        down = secs[1]["items"][0]
        self.assertIn("12 потоков 4K", down["text"])
        self.assertIn("CS2, Вена", secs[0]["items"][-1]["value"])
        self.assertEqual(secs[2]["items"][0]["level"], "bad")
        self.assertEqual(secs[3]["items"][0]["level"], "warn")


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.dir})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_tick_read_alert(self):
        m = monitor.Monitor(lambda: False, threading.Event())
        m._targets = [{"key": "base:1.1.1.1", "label": "Интернет", "method": "icmp", "host": "1.1.1.1"}]
        m._targets_t = time.time()
        vals = iter([10.0] * 12 + [80.0])

        def fake(spec, count, interval=None, cancel=None):
            return {"stats": {"median": next(vals), "loss": 0, "sent": 6, "recv": 6}}
        sent = []
        # роутер этого компьютера среди целей не нужен: он добавил бы лишние замеры
        with mock.patch.object(monitor.netinfo, "default_route", lambda: {"gateway": None}), mock.patch.object(probes, "run_probe", fake), mock.patch.object(monitor, "notify", lambda t, x: sent.append(x)):
            for _ in range(13):
                m.tick({"monitor_alerts": True})
        self.assertEqual(len(sent), 1)
        self.assertIn("80 мс", sent[0])
        d = m.read(24)
        self.assertEqual(len(d["series"]["base:1.1.1.1"]), 13)
        self.assertEqual(d["labels"]["base:1.1.1.1"], "Интернет")
        self.assertEqual(d["hourly"]["base:1.1.1.1"].count(None), 23)
        now = m.now()
        self.assertEqual((now["title"], now["ms"], now["alert"]), ("80 мс", 80.0, True))
        self.assertEqual(now["targets"], [{"key": "base:1.1.1.1", "label": "Интернет", "ms": 80.0, "loss": 0, "state": "high"}])
        # после «перезапуска» данные берутся из журнала
        m2 = monitor.Monitor(lambda: False, threading.Event())
        d2 = m2.read(6)
        self.assertEqual(d2["last"]["base:1.1.1.1"]["ms"], 80.0)
        self.assertGreater(d2["last_tick"], 0)
        # мусор в журнале не ломает чтение
        with open(os.path.join(monitor.monitor_dir(), time.strftime("%Y-%m-%d") + ".jsonl"), "a") as f:
            f.write("{oops\n" + json.dumps({"t": "x", "k": 1}) + "\n")
        self.assertEqual(len(m2.read(24)["series"]["base:1.1.1.1"]), 13)

    def test_target_states(self):
        m = monitor.Monitor(lambda: False, threading.Event())
        for key, ms, loss, sent in (("cs2/waw", 20.0, 0, 6), ("base:1.1.1.1", 9.0, 16.7, 6), ("base:gateway", None, 100, 20), ("dota2/vie", 30.0, 25, 20)):
            m.last[key] = {"ms": ms, "loss": loss, "n": sent, "label": key}
        got = [(t["key"], t["state"]) for t in m.now()["targets"]]
        # роутер, интернет, потом игры; один потерянный пакет из шести тревогой не считается
        self.assertEqual(got, [("base:gateway", "none"), ("base:1.1.1.1", "ok"), ("cs2/waw", "ok"), ("dota2/vie", "loss")])

    def test_disabled_title(self):
        history.save_settings({"monitor_enabled": False})
        self.assertEqual(monitor.Monitor(lambda: False, threading.Event()).now()["title"], "выкл")


class FallbackPortTest(unittest.TestCase):
    def test_alt_port_used_only_when_primary_silent(self):
        def rtt(ip, port, timeout=2.0):
            return (None, "timeout") if port == 7777 else (12.0, None)
        with mock.patch.object(probes, "resolve", lambda h, timeout=4.0: (["10.0.0.5"], 1.0, None)), \
                mock.patch.object(probes, "tcp_rtt_once", rtt):
            r = probes.run_probe({"method": "tcp", "host": "game.example", "port": 7777}, count=6, interval=0.001)
        self.assertEqual(r["port_fallback"], {"from": 7777, "to": 443})
        self.assertIn("запасному порту 443", r["note"])
        self.assertEqual(r["stats"]["recv"], 3)
        # RST на основном порту — это ответ, запасной не нужен
        with mock.patch.object(probes, "resolve", lambda h, timeout=4.0: (["10.0.0.5"], 1.0, None)), \
                mock.patch.object(probes, "tcp_rtt_once", lambda ip, port, timeout=2.0: (5.0, "rst")):
            r = probes.run_probe({"method": "tcp", "host": "game.example", "port": 7777}, count=6, interval=0.001)
        self.assertNotIn("port_fallback", r)


class FeedTest(unittest.TestCase):
    def test_sources(self):
        self.assertEqual(update.feed_url("owner/repo")[1], "github")
        self.assertEqual(update.feed_url("https://ex.com/feed.json")[1], "json")
        for bad in ("", "http://ex.com/f", "a/b/c", "../x", "javascript:alert(1)"):
            with self.assertRaises(update.UpdateError):
                update.feed_url(bad)

    def test_github_release_parsing(self):
        rel = {"tag_name": "v2.3.0", "body": "что нового", "assets": [
            {"name": "NetCheck-2.3.0.zip", "browser_download_url": "https://github.com/o/r/releases/download/v2.3.0/x.zip"},
            {"name": "NetCheck-2.3.0.ncupdate", "browser_download_url": "https://github.com/o/r/releases/download/v2.3.0/u.ncupdate"}]}
        with mock.patch.object(update, "_get", lambda url, limit, timeout=30.0, accept="": json.dumps(rel).encode()):
            r = update.check_remote("o/r", "2.2.0")
            self.assertTrue(r["available"])
            self.assertTrue(r["url"].endswith("u.ncupdate"))
            self.assertFalse(update.check_remote("o/r", "2.3.0")["available"])
        rel["assets"] = []
        with mock.patch.object(update, "_get", lambda url, limit, timeout=30.0, accept="": json.dumps(rel).encode()):
            with self.assertRaises(update.UpdateError):
                update.check_remote("o/r", "2.2.0")
        with mock.patch.object(update, "_get", lambda url, limit, timeout=30.0, accept="": b"<html>"):
            with self.assertRaises(update.UpdateError):
                update.check_remote("https://ex.com/f.json", "2.2.0")

    def test_settings_validation(self):
        d = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": d}):
            history.save_settings({"update_source": "javascript:alert(1)", "monitor_interval": 5})
            s = history.load_settings()
            self.assertEqual(s["update_source"], "https://raw.githubusercontent.com/timursukhodolskyi/NetCheck/main/updates/netpulse.json")  # мусор не принят, остался источник по умолчанию
            self.assertEqual(s["monitor_interval"], 30)
            history.save_settings({"update_source": " owner/NetCheck ", "monitor_interval": "9999"})
            s = history.load_settings()
            self.assertEqual(s["update_source"], "owner/NetCheck")
            self.assertEqual(s["monitor_interval"], 600)


class CompareTest(unittest.TestCase):
    def test_compare_with_mock(self):
        srv, _ = mock_cloudflare.start(down=60.0, up=15.0)
        port = srv.server_address[1]
        from netcheck import ookla, speed
        old = (dict(speed.CF), list(compare.MIRRORS), dict(ookla.OOKLA))
        try:
            speed.CF.update({"host": "127.0.0.1", "port": port, "tls": False})
            ookla.OOKLA.update({"list_url": "http://127.0.0.1:%d/api/js/servers?limit=%%(limit)d" % port, "allow_private": True})
            compare.MIRRORS[:] = [{"id": "m", "name": "DC", "host": "127.0.0.1", "port": port, "tls": False, "path": "/file.bin"},
                                  {"id": "dead", "name": "Мёртвый", "host": "127.0.0.1", "port": 9, "tls": False, "path": "/x"}]
            compare.OOKLA_CITIES[:] = []
            with mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": tempfile.mkdtemp()}):
                r = compare.run(threading.Event(), down_s=2.5, up_s=2.5, streams=2)
        finally:
            speed.CF.clear(); speed.CF.update(old[0])
            compare.MIRRORS[:] = old[1]
            ookla.OOKLA.clear(); ookla.OOKLA.update(old[2])
            srv.shutdown()
        rows = {x["id"]: x for x in r["rows"]}
        self.assertGreater(rows["cloudflare"]["down"], 20)
        self.assertGreater(rows["ookla-near"]["down"], 20)
        self.assertGreater(rows["ookla-near"]["up"] or 0, 3)
        self.assertGreater(rows["m"]["down"], 20)
        self.assertIsNone(rows["m"].get("up"))
        self.assertIn("недоступен", rows["dead"]["error"])
        self.assertIsNotNone(r["best"])


if __name__ == "__main__":
    unittest.main()

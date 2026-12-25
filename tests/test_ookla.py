import os
import sys
import tempfile
import threading
import unittest

from tests.helpers import HERE  # noqa: F401
from netcheck import ookla

SIM = os.path.join(HERE, "sim")
if SIM not in sys.path:
    sys.path.insert(0, SIM)
os.environ.setdefault("NETCHECK_SIM_STATE", os.path.join(tempfile.mkdtemp(), "state.json"))
os.environ.setdefault("NETCHECK_DATA_DIR", tempfile.mkdtemp(prefix="nc-ookla-"))
import mock_cloudflare  # noqa: E402


class ParseTest(unittest.TestCase):
    def test_normalize(self):
        lst = ookla.parse_list([
            {"host": "speedtest.example.net:8080", "id": "123", "name": "Frankfurt", "sponsor": "ISP",
             "country": "Germany", "cc": "de", "lat": "50.1", "lon": "8.7", "distance": "3"},
            {"url": "http://sp2.example.org:5060/speedtest/upload.php", "id": 7},
            {"host": "[2001:db8::1]:8080", "id": "6"},
            {"host": "speedtest.example.net:8080", "id": "dup"},
            {"host": "bad host/x:80"}, "junk", None, {"name": "no host"},
        ])
        self.assertEqual([s["host"] for s in lst], ["speedtest.example.net", "sp2.example.org", "2001:db8::1"])
        self.assertEqual(lst[0]["port"], 8080)
        self.assertEqual(lst[0]["cc"], "DE")
        self.assertEqual(lst[0]["distance"], 3.0)
        self.assertEqual(lst[1]["port"], 5060)
        self.assertEqual(lst[1]["id"], "7")
        self.assertEqual(ookla.parse_list({"servers": [{"host": "a.b:1"}]})[0]["port"], 1)
        self.assertEqual(ookla.parse_list("nope"), [])

    def test_private_blocked(self):
        old = ookla.OOKLA["allow_private"]
        ookla.OOKLA["allow_private"] = False
        try:
            r = ookla.ping_servers([{"host": "127.0.0.1", "port": 9, "id": "1"}, {"host": "192.168.1.1", "port": 80, "id": "2"}], tries=1)
            self.assertTrue(all(x["ping_ms"] is None and x["ping_error"] == "адрес не в интернете" for x in r))
        finally:
            ookla.OOKLA["allow_private"] = old

    def test_km(self):
        self.assertAlmostEqual(ookla.km(52.52, 13.405, 48.857, 2.352), 878, delta=10)


class MockServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, _ = mock_cloudflare.start(down=40.0, up=10.0)
        cls.port = cls.srv.server_address[1]
        ookla.OOKLA["list_url"] = "http://127.0.0.1:%d/api/js/servers?limit=%%(limit)d" % cls.port
        ookla.OOKLA["allow_private"] = True

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_list_ping_choose_and_run(self):
        lst = ookla.fetch_servers(refresh=True, home={"lat": 50.11, "lon": 8.68})
        self.assertEqual(lst["source"], "live")
        self.assertEqual(len(lst["servers"]), 2)
        self.assertEqual(lst["servers"][0]["home_km"], 0)
        self.assertEqual(ookla.fetch_servers()["source"], "cache")
        pinged = ookla.ping_servers(lst["servers"], tries=1)
        self.assertIsNotNone(pinged[0]["ping_ms"])
        pick = ookla.choose(threading.Event(), "ookla:70001")
        t = pick["test"]
        self.assertIsNotNone(t, pick)
        self.assertEqual(t.server["provider"], "ookla")
        self.assertEqual(t.server["scheme"], "http")
        self.assertFalse(t.legacy)
        lat = t.idle_latency(count=3, interval=0.01)
        self.assertEqual(lat["http"]["recv"], 3)
        r = t.run_direction("download", 3.0, 2)
        self.assertTrue(r["ok"], r["errors"])
        self.assertGreater(r["mbps"]["mean"], 15)
        u = t.run_direction("upload", 3.0, 2)
        self.assertTrue(u["ok"], u["errors"])

    def test_stale_cache_is_refreshed(self):
        # в кэше — сервер, который уже не отвечает (переехал/выключен): выбор должен скачать свежий список
        import json as _json
        import time as _time
        dead = {"id": "1", "name": "Old", "sponsor": "Gone", "country": "", "cc": "DE", "host": "127.0.0.1", "port": 9,
                "lat": None, "lon": None, "distance": 1.0}
        with open(ookla._cache_path(""), "w", encoding="utf-8") as f:
            _json.dump({"t": _time.time(), "servers": [dead]}, f)
        pick = ookla.choose(threading.Event(), "ookla:auto")
        self.assertIsNotNone(pick["test"], pick.get("error"))
        self.assertEqual(pick["test"].port, self.port)

    def test_unreachable_list(self):
        old = ookla.OOKLA["list_url"]
        ookla.OOKLA["list_url"] = "http://127.0.0.1:9/x?limit=%(limit)d"
        try:
            r = ookla.fetch_servers(search="nowhere", refresh=True)
            self.assertEqual(r["servers"], [])
            self.assertIn("недоступен", r["error"])
        finally:
            ookla.OOKLA["list_url"] = old


if __name__ == "__main__":
    unittest.main()

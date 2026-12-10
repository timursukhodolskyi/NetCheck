import os
import sys
import tempfile
import threading
import time
import unittest

from tests.helpers import HERE  # noqa: F401
from netcheck import speed

SIM = os.path.join(HERE, "sim")
if SIM not in sys.path:
    sys.path.insert(0, SIM)
os.environ.setdefault("NETCHECK_SIM_STATE", os.path.join(tempfile.mkdtemp(), "state.json"))
import mock_cloudflare  # noqa: E402


class CloudflareEngineTest(unittest.TestCase):
    """Движок скорости против локальной имитации Cloudflare (40/10 Мбит/с, bufferbloat ~85/32 мс)."""

    @classmethod
    def setUpClass(cls):
        cls.srv, cls.mock = mock_cloudflare.start(down=40.0, up=10.0)
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def make(self, cancel=None, live=None):
        return speed.CloudflareTest(cancel or threading.Event(), live=live, host="127.0.0.1", port=self.port, use_tls=False)

    def test_idle_latency(self):
        # отдельный mock: у общего после тестов загрузки ещё минутами «дочитываются» буферы loopback
        srv, _ = mock_cloudflare.start(down=40.0, up=10.0)
        try:
            t = speed.CloudflareTest(threading.Event(), host="127.0.0.1", port=srv.server_address[1], use_tls=False)
            r = t.idle_latency(count=6, interval=0.02)
        finally:
            srv.shutdown()
        self.assertEqual(r["http"]["recv"], 6)
        self.assertGreater(r["http"]["median"], 5)
        self.assertLess(r["http"]["median"], 20)
        self.assertGreater(r["server_rtt"]["median"], 5)  # из заголовка Server-Timing

    def test_download_upload_rates_and_loaded_latency(self):
        events = []
        t = self.make(live=lambda k, d: events.append((k, d)))
        down = t.run_direction("download", 5.0, 3)
        self.assertTrue(down["ok"], down.get("errors"))
        self.assertAlmostEqual(down["mbps"]["mean"], 40, delta=6)
        self.assertLessEqual(down["mbps"]["peak"], 50)
        self.assertGreater(down["latency"]["median"], 60)  # пинг под нагрузкой вырос (bufferbloat)
        self.assertEqual(t.server.get("colo"), "KBP")
        up = t.run_direction("upload", 5.0, 3)
        self.assertTrue(up["ok"], up.get("errors"))
        self.assertAlmostEqual(up["mbps"]["mean"], 10, delta=3)
        # пик не должен «взлетать» из-за буфера сокета в первые доли секунды
        self.assertLess(up["mbps"]["peak"], 20)
        self.assertTrue(all(t_ >= 0.75 for t_, _ in up["series"]))
        self.assertTrue(any(k == "speed" for k, _ in events))
        self.assertTrue(any(k == "latency" for k, _ in events))

    def test_cancel_stops_quickly(self):
        ev = threading.Event()
        threading.Timer(0.8, ev.set).start()
        t0 = time.time()
        r = self.make(cancel=ev).run_direction("download", 20.0, 3)
        self.assertLess(time.time() - t0, 5)
        self.assertLess(r["duration"], 3)

    def test_referer_required_like_real_cloudflare(self):
        t = self.make()
        t.headers.pop("Referer")
        r = t.run_direction("download", 2.0, 1)
        self.assertFalse(r["ok"])
        self.assertTrue(any("403" in e for e in r["errors"]))


class NetworkQualityRunTest(unittest.TestCase):
    def test_not_available_off_mac(self):
        if speed.network_quality_available():
            self.skipTest("на этом Mac networkQuality есть — проверяется отдельно")
        r = speed.run_network_quality(threading.Event())
        self.assertFalse(r["available"])
        self.assertIn("macOS 12", r["reason"])


if __name__ == "__main__":
    unittest.main()

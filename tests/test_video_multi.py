import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

from tests.helpers import HERE  # noqa: F401
from netcheck import compare, report, speed, video

SIM = os.path.join(HERE, "sim")
if SIM not in sys.path:
    sys.path.insert(0, SIM)
os.environ.setdefault("NETCHECK_SIM_STATE", os.path.join(tempfile.mkdtemp(), "state.json"))
import mock_cloudflare  # noqa: E402


class SimulateTest(unittest.TestCase):
    def test_steady_line_no_stalls(self):
        tl = [(t / 10, int(t / 10 * 10e6 / 8)) for t in range(0, 101)]  # ровно 10 Мбит/с
        r = video.simulate(tl, 6.0, 10.0)
        self.assertEqual(r["stalls"], 0)
        self.assertAlmostEqual(r["startup_s"], 1.2, delta=0.15)
        self.assertGreater(video.simulate(tl, 20.0, 10.0)["stalls"], 0)

    def test_gap_causes_stall(self):
        tl = [(0.0, 0), (1.0, 3_000_000), (6.0, 3_000_000), (10.0, 9_000_000)]
        r = video.simulate(tl, 6.0, 10.0)
        self.assertGreaterEqual(r["stalls"], 1)
        self.assertGreater(r["stall_s"], 1.0)

    def test_never_buffers(self):
        self.assertIsNone(video.simulate([(0.0, 0), (5.0, 1000)], 20.0, 5.0)["startup_s"])


class VideoRunTest(unittest.TestCase):
    def test_against_mock(self):
        srv, _ = mock_cloudflare.start(down=12.0, up=5.0)
        try:
            with mock.patch.dict(speed.CF, {"host": "127.0.0.1", "port": srv.server_address[1], "tls": False}):
                r = video.run(threading.Event(), duration=4.0)
        finally:
            srv.shutdown()
        self.assertNotIn("error", r)
        self.assertAlmostEqual(r["mbps"], 12.0, delta=4.0)
        ok = {t["q"]: t["ok"] for t in r["tiers"]}
        self.assertTrue(ok["720p"])
        self.assertFalse(ok["4K"])
        self.assertIn(r["best"], ("720p", "1080p"))
        txt = report.to_text({"speed": {"video": r}, "analysis": {}})
        if txt:
            self.assertIn("Тест видео", txt)


class MultiTest(unittest.TestCase):
    def test_verdict_line_vs_servers(self):
        class T:
            def __init__(self, v):
                self.v = v

            def run_direction(self, d, dur, streams):
                return {"mbps": {"mean": self.v}}
        rows = [{"id": "a", "name": "A", "down": 100.0}, {"id": "b", "name": "B", "down": 80.0}]
        r = compare.run_multi(threading.Event(), rows, {"a": T(55.0), "b": T(50.0)}, 1.0, 8)
        self.assertEqual(r["verdict"], "line")
        self.assertEqual(r["total"], 105.0)
        r = compare.run_multi(threading.Event(), rows, {"a": T(100.0), "b": T(80.0)}, 1.0, 8)
        self.assertEqual(r["verdict"], "servers")
        self.assertEqual(r["gain"], 80)
        self.assertEqual(compare.run_multi(threading.Event(), rows[:1], {"a": T(1)}, 1.0, 8).get("error"), "мало серверов")


if __name__ == "__main__":
    unittest.main()


class VideoAbortTest(unittest.TestCase):
    def test_early_abort_is_error_not_verdict(self):
        srv, _ = mock_cloudflare.start(down=12.0, up=5.0)
        port = srv.server_address[1]
        orig = video._read_segment

        def broken(c, path, headers, t0, timeline, base, cancel, deadline, live=None):
            got = orig(c, "/__down?bytes=200000", headers, t0, timeline, base, cancel, deadline)
            raise OSError("соединение сброшено")
        try:
            with mock.patch.dict(speed.CF, {"host": "127.0.0.1", "port": port, "tls": False}), \
                    mock.patch.object(video, "_read_segment", side_effect=broken):
                r = video.run(threading.Event(), duration=6.0)
        finally:
            srv.shutdown()
        self.assertIn("оборвался", r.get("error", ""))
        self.assertNotIn("tiers", r)

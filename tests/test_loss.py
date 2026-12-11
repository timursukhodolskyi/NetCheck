"""Потери пакетов: «Request timeout» в macOS — не потеря; перепроверка; AWDL."""
import unittest
from unittest import mock

from tests.helpers import HERE  # noqa: F401
from netcheck import advice, jobs, probes, proc

APPLE = """PING 1.1.1.1 (1.1.1.1): 56 data bytes
64 bytes from 1.1.1.1: icmp_seq=0 ttl=57 time=180.100 ms
Request timeout for icmp_seq 1
64 bytes from 1.1.1.1: icmp_seq=1 ttl=57 time=260.400 ms
64 bytes from 1.1.1.1: icmp_seq=2 ttl=57 time=230.000 ms
Request timeout for icmp_seq 3
64 bytes from 1.1.1.1: icmp_seq=4 ttl=57 time=150.000 ms

--- 1.1.1.1 ping statistics ---
5 packets transmitted, 4 packets received, 20.0% packet loss
"""


def fake_stream(text, cancelled=False):
    def stream(cmd, on_line, timeout, cancel=None, use_pty=False):
        r = proc.Result(cmd)
        for line in text.splitlines():
            on_line(line)
        r.stdout, r.returncode, r.cancelled = text, 0, cancelled
        return r
    return stream


class LiveLossTest(unittest.TestCase):
    def run_ping(self, text, cancelled=False):
        got = []
        with mock.patch.object(probes.proc, "which", return_value="/sbin/ping"), \
                mock.patch.object(probes.proc, "stream", side_effect=fake_stream(text, cancelled)):
            r = probes.icmp_ping("1.1.1.1", count=5, interval=0.2, on_sample=lambda s, ms: got.append((s, ms)))
        return r, got

    def test_late_reply_is_not_live_loss(self):
        r, got = self.run_ping(APPLE)
        self.assertIn((1, 260.4), got)                     # ответ после «Request timeout» засчитан
        self.assertNotIn((1, None), got)
        self.assertEqual([s for s, ms in got if ms is None], [3])   # потерян только seq 3 (в конце)
        self.assertEqual(r["samples"][1], 260.4)
        self.assertIsNone(r["samples"][3])
        self.assertEqual(r["stats"]["loss"], 20.0)

    def test_cancelled_run_does_not_report_in_flight_as_lost(self):
        text = APPLE.split("\n--- ")[0]
        _, got = self.run_ping(text, cancelled=True)
        self.assertNotIn((3, None), got)


class RecheckTest(unittest.TestCase):
    def mk(self, samples):
        r = probes.new_result("icmp", "x")
        r["samples"] = samples
        return probes.finish(r)

    def test_artifact(self):
        r = self.mk([10.0] * 27 + [None] * 3)
        self.assertEqual(r["status"], "partial")
        v = jobs.apply_recheck(r, self.mk([11.0] * 20))
        self.assertEqual(v, "artifact")
        self.assertEqual(r["stats"]["loss"], 0.0)
        self.assertEqual(r["recheck"]["loss_first"], 10.0)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(len(r["samples"]), 30)            # исходный график не трогаем

    def test_confirmed_and_inconclusive(self):
        r = self.mk([10.0] * 27 + [None] * 3)
        self.assertEqual(jobs.apply_recheck(r, self.mk([11.0] * 18 + [None] * 2)), "confirmed")
        self.assertEqual(r["stats"]["loss"], 10.0)
        r2 = self.mk([10.0] * 29 + [None])
        self.assertEqual(jobs.apply_recheck(r2, self.mk([None] * 20)), "inconclusive")
        self.assertAlmostEqual(r2["stats"]["loss"], 3.3, places=1)

    def test_conclusions(self):
        gw = self.mk([2.0, 2.1, 9.5, 2.0, 30.0, 2.2, 2.0, 2.1, 25.0, 2.0])
        art = self.mk([10.0] * 27 + [None] * 3)
        jobs.apply_recheck(art, self.mk([11.0] * 20))
        res = {"base": {"gateway": gw, "1.1.1.1": art}, "measurements": {"idle": {}},
               "network": {"awdl": {"available": True, "up": True, "active": True}}}
        c = advice.analyze_losses(res, {"type": "wifi"})
        titles = " | ".join(x["title"] for x in c)
        self.assertIn("не подтвердились", titles)
        self.assertIn("AWDL", titles)
        self.assertEqual(advice.analyze_losses(res, {"type": "ethernet"})[-1]["title"].count("AWDL"), 0)


if __name__ == "__main__":
    unittest.main()

"""Ошибки, найденные при чтении кода перед 2.11."""
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.helpers import HERE  # noqa: F401
from netcheck import export, history, jobs, monitor, netinfo, probes, routes, server, update


class DataDir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.dir, "NETCHECK_LOG_DIR": self.dir})
        p.start()
        self.addCleanup(p.stop)


class ServerTest(DataDir):
    def setUp(self):
        super().setUp()
        self.app = server.App("tok")
        self.srv = server.make_server(self.app)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def test_rejected_body_is_not_parsed_as_next_request(self):
        c = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        c.request("POST", "/api/settings", body=b'{"theme":"dark"}', headers={"X-NetCheck-Token": "bad"})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 403)
        self.assertEqual(r.getheader("Connection") or "close", "close")
        try:
            left = b"" if r.will_close or c.sock is None else c.sock.recv(1)
        except ConnectionResetError:        # macOS сообщает о том же иначе
            left = b""
        self.assertEqual(left, b"")         # сервер закрыл соединение
        c.close()

    def test_unrelated_setting_keeps_catalog(self):
        self.app._catalog = {"x": 1}
        c = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        h = {"X-NetCheck-Token": "tok"}
        c.request("POST", "/api/settings", body=b'{"theme":"dark"}', headers=h)
        c.getresponse().read()
        self.assertIsNotNone(self.app._catalog)
        c.request("POST", "/api/settings", body=json.dumps({"home": {"name": "x", "lat": 1, "lon": 2}}).encode(), headers=h)
        c.getresponse().read()
        self.assertIsNone(self.app._catalog)
        c.close()

    def test_export_image_accepts_only_png(self):
        import base64
        out = tempfile.mkdtemp()
        rid = "20261222-084621-full"

        def post(png, i=rid):
            c = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
            c.request("POST", "/api/export/image", body=json.dumps({"id": i, "png": png}).encode(), headers={"X-NetCheck-Token": "tok"})
            r = c.getresponse()
            d = json.loads(r.read())
            c.close()
            return r.status, d
        with mock.patch.object(server.paths, "export_dir", lambda: out):
            good = base64.b64encode(b"\x89PNG\r\n\x1a\n123").decode()
            st, d = post(good)
            self.assertEqual(st, 200)
            self.assertTrue(os.path.exists(d["path"]))
            self.assertEqual(post(base64.b64encode(b"<script>").decode())[0], 400)
            self.assertEqual(post("%%%")[0], 400)
            self.assertEqual(post(good, "../../evil")[0], 400)
            self.assertEqual(len(os.listdir(out)), 1)
            # настоящая карточка 2400×1260 с переливами фона занимает мегабайты: раньше сервер её не принимал
            st, d = post(base64.b64encode(b"\x89PNG\r\n\x1a\n" + bytes(4_000_000)).decode())
            self.assertEqual(st, 200, d)
            self.assertEqual(len(os.listdir(out)), 2)
            # слишком большую сервер отклоняет по заголовку, не принимая самих данных
            c = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
            c.request("POST", "/api/export/image", headers={"X-NetCheck-Token": "tok", "Content-Length": str(server.MAX_PICTURE + 1)})
            self.assertEqual(c.getresponse().status, 400)
            c.close()
            self.assertEqual(len(os.listdir(out)), 2)

    def test_updater_survives_any_error(self):
        history.save_settings({"update_source": "https://ex.com/f.json"})
        with mock.patch.object(update, "check_remote", side_effect=RuntimeError("бум")):
            self.assertIn("бум", server.check_updates(self.app, auto=True)["error"])

    def test_broken_download_and_package(self):
        with mock.patch("urllib.request.urlopen", side_effect=http.client.IncompleteRead(b"x")):
            with self.assertRaises(update.UpdateError):
                update.download("https://ex.com/a.ncupdate")
        with self.assertRaises(update.UpdateError):
            update.install(b"PK\x03\x04 broken", self.dir, "2.0.0")


class SettingsTest(DataDir):
    def test_hand_edited_file_is_sanitized(self):
        with open(os.path.join(self.dir, "settings.json"), "w") as f:
            json.dump({"parallel": "много", "profile": 7, "streams": 4}, f)
        s = history.load_settings()
        self.assertEqual((s["parallel"], s["profile"], s["streams"]), (16, "standard", 4))
        history.save_settings({"ping_count": float("inf")})

    def test_zero_load_targets_respected(self):
        self.assertEqual(jobs.Job("full", {"load_targets": 0}).profile["load_targets"], 0)


class JobResultTest(DataDir):
    def run_job(self):
        r = None
        m = jobs.JobManager()
        with mock.patch.object(jobs.Runner, "step_net", lambda self: self.job.add_error("сеть", "проверка")), \
                mock.patch.object(jobs.Runner, "step_ping", lambda self: None), \
                mock.patch.object(jobs.Runner, "step_verify", lambda self: None):
            j = m.start("ping", {"profile": "quick"})
            seen = []
            while j.thread.is_alive():
                s = j.snapshot()
                seen.append((s["state"], "result" in s))
            r = history.load_result(j.id)
        return j, r, seen

    def test_saved_result_has_duration_and_errors(self):
        j, r, seen = self.run_job()
        self.assertEqual(j.state, "done")
        self.assertIsNotNone(r["duration_s"])
        self.assertTrue(r["finished_at"])
        self.assertEqual([e["where"] for e in r["errors"]], ["сеть"])
        self.assertEqual([e["where"] for e in j.result["errors"]], ["сеть"])   # без дублей
        self.assertNotIn(("done", False), seen)                                 # «готово» всегда вместе с результатом


class MonitorTest(DataDir):
    def mk(self):
        m = monitor.Monitor(lambda: False, threading.Event())
        m._targets = [{"key": "base:gateway", "label": "Роутер", "method": "icmp", "host": "192.168.0.1"},
                      {"key": "base:1.1.1.1", "label": "Интернет", "method": "icmp", "host": "1.1.1.1"},
                      {"key": "g/a", "label": "Игра", "method": "icmp", "host": "2.2.2.2"}]
        m._targets_t, m._gw = time.time(), "192.168.0.1"
        return m

    @staticmethod
    def res(samples):
        r = probes.new_result("icmp", "x")
        r["samples"] = samples
        return probes.finish(r)

    def ticks(self, m, script, gateway="192.168.0.1", **kw):
        sent, calls = [], []

        def fake(spec, count, interval=None, cancel=None):
            calls.append((spec["key"], count))
            return self.res(script(spec["key"], count))
        with mock.patch.object(probes, "run_probe", fake), mock.patch.object(monitor, "notify", lambda t, x: sent.append(t + "|" + x)), \
                mock.patch.object(netinfo, "default_route", lambda: {"gateway": gateway}):
            m.tick({"monitor_alerts": True}, **kw)
        return sent, calls

    def test_single_lost_packet_is_rechecked_and_silent(self):
        m = self.mk()
        sent, calls = self.ticks(m, lambda k, n: [10.0] * 5 + [None] if (k, n) == ("g/a", 6) else [10.0] * n)
        self.assertEqual(sent, [])
        self.assertIn(("g/a", monitor.RECHECK), calls)
        self.assertEqual(m.last["g/a"]["loss"], 5.0)
        self.assertEqual(m.last["g/a"]["n"], 20)

    def test_real_loss_alerts(self):
        sent, _ = self.ticks(self.mk(), lambda k, n: ([10.0, None] * n)[:n] if k == "g/a" else [10.0] * n)
        self.assertEqual(len(sent), 1)
        self.assertIn("потери 50%", sent[0])

    def test_outage_is_one_notification(self):
        m = self.mk()
        for _ in range(10):
            self.ticks(m, lambda k, n: [10.0] * n)
        sent, _ = self.ticks(m, lambda k, n: [None] * n if k != "base:gateway" else [2.0] * n)
        self.assertEqual(len(sent), 1)
        self.assertIn("Интернет пропал", sent[0])

    def test_quiet_after_sleep(self):
        m = self.mk()
        for _ in range(10):
            self.ticks(m, lambda k, n: [10.0] * n)
        self.assertEqual(self.ticks(m, lambda k, n: [None] * n, quiet=True)[0], [])

    def test_network_change_rebuilds_targets(self):
        m = self.mk()
        self.ticks(m, lambda k, n: [10.0] * n, gateway="10.0.0.1")
        self.assertEqual(m._gw, "10.0.0.1")
        self.assertEqual([t["host"] for t in m._targets if t["key"] == "base:gateway"], ["10.0.0.1"])

    def test_old_single_loss_is_not_a_spike(self):
        self.assertFalse(export.is_spike(10.0, 16.7, 10.0))
        self.assertTrue(export.is_spike(10.0, 33.3, 10.0))
        self.assertTrue(export.is_spike(10.0, 10.0, 10.0, 20))


class RouteTest(unittest.TestCase):
    def test_double_nat_is_home(self):
        hops = [{"hop": 1, "ips": ["192.168.0.1"], "rtts": [2]}, {"hop": 2, "ips": ["192.168.1.1"], "rtts": [30]},
                {"hop": 3, "ips": ["10.5.0.1"], "rtts": [35]}]
        a = routes.analyze(hops, None, None, lambda ip: {})
        self.assertEqual([r["cls"] for r in a["rows"]], ["home", "home", "isp"])


if __name__ == "__main__":
    unittest.main()

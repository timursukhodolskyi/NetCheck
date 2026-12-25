import html
import http.client
import json
import os
import re
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.helpers import ROOT  # noqa: F401
from netcheck import jobs, log as nclog, netinfo, probes, server, speed, targets
from netcheck.stats import summarize


def fake_probe(spec, count, cancel=None, on_sample=None, interval=None):
    """Мгновенный «замер» без сети: 10 мс, кроме *.slow — те идут долго (для проверки отмены)."""
    r = probes.new_result(spec["method"], spec.get("host", ""), spec.get("port"))
    slow = spec.get("host", "").endswith(".slow")
    for i in range(count):
        if cancel is not None and cancel.is_set():
            r["status"] = "cancelled"
            break
        if slow:
            time.sleep(0.2)
        r["samples"].append(10.0)
        if on_sample:
            on_sample(i, 10.0)
    r["ip"] = "10.0.0.1"
    return probes.finish(r)


NET_PATCHES = {
    "os_info": lambda: {"os": "macOS 15.1"},
    "default_route": lambda: {"gateway": "192.168.1.1", "interface": "en0"},
    "interface_info": lambda iface: {"name": iface, "type": "wifi", "port": "Wi-Fi"},
    "wifi_info": lambda: {"available": True, "connected": True, "rssi": -55, "noise": -90, "snr": 35, "band": "5",
                          "channel": 36, "width": 80, "neighbors": []},
    "dns_servers": lambda: {"servers": ["192.168.1.1"]},
    "isp_info": lambda: {"ip": "203.0.113.5", "isp": "Test ISP", "asn": 64500},
    "ipv6_check": lambda: {"available": False, "reason": "нет"},
    "dns_benchmark": lambda servers, cancel=None: {"resolvers": {}, "order": []},
}


def small_catalog():
    return {"schema": 1, "updated": "test", "home": {"lat": 48.6, "lon": 22.3},
            "groups": [{"id": "eu", "name": "Европа"}], "kinds": {}, "warnings": [],
            "games": [{"id": "g", "name": "Игра", "category": "game", "regions": [
                {"id": "r1", "group": "eu", "name": "Франкфурт", "lat": 50.1, "lon": 8.7,
                 "variants": [{"id": "v", "host": "game.test", "kind": "game", "methods": [{"type": "icmp"}], "label": "x"}]},
                {"id": "r2", "group": "eu", "name": "Медленный", "lat": 52, "lon": 21,
                 "variants": [{"id": "v2", "host": "game.slow", "kind": "game", "methods": [{"type": "icmp"}], "label": "y"}]}]}]}


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.env = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": cls.tmp})
        cls.env.start()
        nclog.setup(None, to_stderr=False)
        cls.app = server.App("secret-token")
        cls.srv = server.make_server(cls.app, 0)
        cls.port = cls.app.port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.env.stop()

    def req(self, method, path, body=None, token="secret-token", host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host or "127.0.0.1:%d" % self.port}
        if token:
            headers["X-NetCheck-Token"] = token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw.decode())
        except ValueError:
            return r.status, raw.decode()

    def test_binds_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_token_and_host_required(self):
        self.assertEqual(self.req("GET", "/api/info", token=None)[0], 403)
        self.assertEqual(self.req("GET", "/api/info", token="wrong")[0], 403)
        self.assertEqual(self.req("GET", "/api/info", host="evil.example:%d" % self.port)[0], 403)
        st, info = self.req("GET", "/api/info")
        self.assertEqual(st, 200)
        from netcheck import __version__
        self.assertEqual(info["version"], __version__)
        self.assertEqual(self.req("GET", "/api/info?token=secret-token", token=None)[0], 200)

    def test_static_and_traversal(self):
        st, body = self.req("GET", "/", token=None)
        self.assertEqual(st, 200)
        self.assertIn("<title>NetPulse</title>", body)
        # вид приходит вместе со страницей: и в окно, и в панель строки меню
        for page in ("/", "/panel.html"):
            look = re.search(r'<html [^>]*data-look="([^"]*)"', self.req("GET", page, token=None)[1]).group(1)
            self.assertEqual(sorted(json.loads(html.unescape(look))), ["animated", "theme", "transparency"], page)
        self.assertEqual(self.req("GET", "/../netcheck/main.py", token=None)[0], 404)
        self.assertEqual(self.req("GET", "/%2e%2e/netcheck/main.py", token=None)[0], 404)
        self.assertEqual(self.req("GET", "/nope.js", token=None)[0], 404)

    def test_settings_roundtrip_and_bad_json(self):
        st, s = self.req("POST", "/api/settings", {"profile": "quick", "favorites": ["g/r1"]})
        self.assertEqual((st, s["profile"], s["favorites"]), (200, "quick", ["g/r1"]))
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("POST", "/api/settings", body=b"{oops", headers={"X-NetCheck-Token": "secret-token",
                                                                     "Host": "127.0.0.1:%d" % self.port})
        self.assertEqual(c.getresponse().status, 400)
        c.close()

    def test_history_404_and_invalid_id(self):
        self.assertEqual(self.req("GET", "/api/history/20260101-000000-ping")[0], 404)
        self.assertEqual(self.req("GET", "/api/history/../../x")[0], 404)
        self.assertEqual(self.req("POST", "/api/export", {"id": "x", "format": "exe"})[0], 400)

    def test_unknown_mode_rejected(self):
        self.assertEqual(self.req("POST", "/api/start", {"mode": "hack"})[0], 400)

    def test_client_error_logged(self):
        st, _ = self.req("POST", "/api/clientlog", {"message": "boom", "stack": "at x"})
        self.assertEqual(st, 200)
        st, log = self.req("GET", "/api/log")
        self.assertTrue(any("boom" in e["message"] for e in log["items"]))

    def test_ping_job_end_to_end_and_cancel(self):
        patches = [mock.patch.object(netinfo, k, v) for k, v in NET_PATCHES.items()]
        patches += [mock.patch.object(probes, "run_probe", fake_probe),
                    mock.patch.object(targets, "load_catalog", lambda *a, **k: small_catalog()),
                    mock.patch.object(speed, "network_quality_available", lambda: False)]
        for p in patches:
            p.start()
        try:
            st, r = self.req("POST", "/api/start", {"mode": "ping", "settings": {"profile": "quick", "selection": ["g/r1"]}})
            self.assertEqual(st, 200)
            self.assertEqual(self.req("POST", "/api/start", {"mode": "ping"})[0], 409)  # второй тест не стартует
            snap = self._wait()
            self.assertEqual(snap["state"], "done", snap.get("errors"))
            res = snap["result"]
            self.assertEqual(res["base"]["gateway"]["stats"]["median"], 10.0)
            self.assertEqual(list(res["measurements"]["idle"]), ["icmp:game.test"])
            self.assertTrue(res["saved"])
            st, txt = self.req("GET", "/api/report/%s.txt" % res["id"])
            self.assertIn("Пинг до игровых серверов", txt)
            st, hist = self.req("GET", "/api/history")
            self.assertEqual(hist["items"][0]["id"], res["id"])
            # отмена: медленная цель
            st, r = self.req("POST", "/api/start", {"mode": "ping", "settings": {"profile": "detailed", "selection": ["g/r2"]}})
            time.sleep(0.6)
            self.assertTrue(self.req("POST", "/api/cancel")[1]["cancelled"])
            snap = self._wait()
            self.assertEqual(snap["state"], "cancelled")
            self.assertTrue(snap["result"]["cancelled"])
            self.assertLess(snap["elapsed"], 6)
            st, hist = self.req("GET", "/api/history")
            self.assertNotIn(snap["id"], [i["id"] for i in hist["items"]])  # отменённый тест не сохраняется
            # версия: без изменений сервер отвечает коротко
            st, same = self.req("GET", "/api/status?v=%d" % snap["version"])
            self.assertTrue(same.get("unchanged"))
        finally:
            for p in patches:
                p.stop()

    def _wait(self, timeout=20):
        t0 = time.time()
        while time.time() - t0 < timeout:
            st, snap = self.req("GET", "/api/status")
            if snap.get("state") in ("done", "cancelled", "error"):
                return snap
            time.sleep(0.1)
        self.fail("тест не завершился")

    def test_quit_sets_event(self):
        app = server.App("t2")
        srv = server.make_server(app, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        c = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)
        c.request("POST", "/api/quit", headers={"X-NetCheck-Token": "t2", "Host": "127.0.0.1:%d" % app.port})
        self.assertEqual(c.getresponse().status, 200)
        self.assertTrue(app.quit_event.wait(2))
        srv.shutdown()
        srv.server_close()


class JobStateTest(unittest.TestCase):
    def test_snapshot_is_a_copy_and_thread_safe(self):
        job = jobs.Job("ping", {"profile": "quick"})
        job.add_step("a", "Шаг")
        stop = threading.Event()

        def writer():
            i = 0
            while not stop.is_set():
                job.push_live("target", {"key": "k%d" % (i % 50), "label": "x", "phase": "idle", "ms": 1.0})
                job.push_live("latency", {"phase": "idle", "ms": 2.0})
                i += 1

        ts = [threading.Thread(target=writer) for _ in range(4)]
        for t in ts:
            t.start()
        for _ in range(200):
            snap = job.snapshot()
            json.dumps(snap)  # снимок сериализуется, пока другие потоки пишут
        stop.set()
        for t in ts:
            t.join()
        snap = job.snapshot()
        snap["steps"][0]["title"] = "изменено"
        self.assertEqual(job.snapshot()["steps"][0]["title"], "Шаг")
        self.assertLessEqual(len(snap["live"]["latency"]), 400)

    def test_choose_load_tasks_one_per_game_first(self):
        plan = {"games": [
            {"id": "a", "category": "game", "regions": [
                {"key": "a/1", "variants": [{"kind": "game", "tasks": ["icmp:a1"]}]},
                {"key": "a/2", "variants": [{"kind": "game", "tasks": ["icmp:a2"]}]}]},
            {"id": "b", "category": "game", "regions": [
                {"key": "b/1", "variants": [{"kind": "proxy", "tasks": ["tcp:b1:443"]}]}]},
            {"id": "c", "category": "cloud", "regions": [
                {"key": "c/1", "variants": [{"kind": "cloud", "tasks": ["tcp:c1:443"]}]}]}]}
        idle = {k: {"method": k.split(":")[0], "stats": summarize([v])} for k, v in
                [("icmp:a1", 50.0), ("icmp:a2", 20.0), ("tcp:b1:443", 30.0), ("tcp:c1:443", 5.0)]}
        self.assertEqual(jobs.choose_load_tasks(plan, idle, 2, []), ["icmp:a2", "tcp:b1:443"])
        self.assertEqual(jobs.choose_load_tasks(plan, idle, 2, ["a/1"])[0], "icmp:a1")  # избранное — первым
        self.assertEqual(len(jobs.choose_load_tasks(plan, idle, 10, [])), 4)


if __name__ == "__main__":
    unittest.main()

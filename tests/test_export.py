import csv
import http.client
import io
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.helpers import ROOT  # noqa: F401
from netcheck import export, history, log as nclog, monitor, server

NOW = time.mktime((2026, 12, 12, 20, 0, 0, 0, 0, -1))


def summary(i, **kw):
    t = time.localtime(NOW - i * 3600)
    s = {"id": time.strftime("%Y%m%d-%H%M%S", t) + "-full", "mode": "full",
         "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", t) + "+02:00",
         "download": 95.5, "upload": 40.25, "idle_ping": 12.3, "loaded_ping": 48.0, "grade": "B",
         "game_ping": 33.0, "game_best": "Fortnite · Франкфурт — 33 мс", "gateway_ping": 2.1,
         "network": "Дом", "isp": "Test ISP", "games": {"fortnite/eu-fra": 33.0, "cs2/waw": 18.0}}
    s.update(kw)
    return s


def tick(t, gw, net, game=None, loss=0.0):
    out = [{"t": t, "k": "base:gateway", "ms": gw, "loss": 0.0, "l": "Роутер"},
           {"t": t, "k": "base:1.1.1.1", "ms": net, "loss": loss, "l": "Интернет (1.1.1.1)"}]
    if game is not None:
        out.append({"t": t, "k": "fortnite/eu-fra", "ms": game, "loss": 0.0, "l": "Fortnite · Франкфурт"})
    return out


def week_samples(spike_gw):
    """Сутки замеров раз в 10 минут: 6 скачков интернета; spike_gw — тормозит ли в эти моменты роутер."""
    out = []
    for i in range(144):
        t = NOW - 86400 + i * 600
        bad = i % 24 == 5
        out += tick(t, (40.0 if spike_gw else 2.0) if bad else 2.0, 150.0 if bad else 12.0, 160.0 if bad else 33.0)
    return out


class CsvTest(unittest.TestCase):
    def rows(self, text):
        self.assertTrue(text.startswith("﻿"))
        return list(csv.reader(io.StringIO(text[1:]), delimiter=";"))

    def test_basic(self):
        rows = self.rows(export.history_csv([summary(1), summary(2, mode="ping", download=None, upload=None)],
                                            labels={"fortnite/eu-fra": "Fortnite · Франкфурт"}))
        self.assertEqual(rows[0][:3], ["Дата", "Время", "Тест"])
        self.assertIn("Fortnite · Франкфурт, мс", rows[0])
        self.assertIn("cs2/waw, мс", rows[0])  # нет названия — ключ
        # по времени: старый первым
        self.assertEqual(rows[1][2], "пинг")
        self.assertEqual(rows[1][5], "")
        self.assertEqual(rows[2][5], "95,5")
        self.assertEqual(rows[2][6], "40,2")  # одна цифра после запятой
        self.assertEqual(rows[2][11], "Fortnite · Франкфурт")
        self.assertEqual(rows[2][rows[0].index("Fortnite · Франкфурт, мс")], "33")

    def test_formula_and_empty(self):
        rows = self.rows(export.history_csv([summary(1, isp="=HYPERLINK(\"x\")", network="-1", games=None)]))
        self.assertEqual(rows[1][4], "'=HYPERLINK(\"x\")")
        self.assertEqual(rows[1][3], "'-1")
        self.assertEqual(len(rows[0]), 13)
        self.assertEqual(len(self.rows(export.history_csv([]))), 1)

    def test_filter(self):
        items = [summary(1), summary(30, mode="speed"), summary(24 * 40)]
        self.assertEqual(len(export.filter_items(items, days=7, now=NOW)), 2)
        self.assertEqual(len(export.filter_items(items, mode="speed", now=NOW)), 1)
        self.assertEqual(len(export.filter_items(items, days=None, mode=None, now=NOW)), 3)


class ProviderReportTest(unittest.TestCase):
    def result(self, routes=True):
        r = {"id": "x", "mode": "full", "started_at": "2026-12-12T18:00:00+02:00",
             "network": {"isp": {"isp": "Test ISP", "asn": 64500, "ip": "203.0.113.5", "city": "Frankfurt", "country": "DE"},
                         "interface": {"type": "wifi"}}}
        if routes:
            r["routes"] = [{"label": "Fortnite · Франкфурт", "host": "ping.test", "ip": "198.51.100.1", "analysis": {
                "total": 40.0, "segments": {"home": 1.0, "isp": 30.0, "transit": 8.0, "dest": 1.0},
                "verdict": {"segment": "isp", "title": "t", "text": "x", "jump": "Самый большой скачок: +25 мс на узле 3"},
                "rows": [{"hop": 1, "ip": "192.168.1.1", "min": 1.0, "cls": "home"},
                         {"hop": 2, "ip": None},
                         {"hop": 3, "ip": "203.0.113.1", "min": 31.0, "cls": "isp", "asn": 64500, "owner": "Test ISP"}]}}]
        return r

    def test_beyond_home(self):
        rep = export.provider_report(week_samples(False), [self.result()], [summary(1)], 24, now=NOW, interval=600)
        s, text = rep["summary"], rep["text"]
        self.assertEqual(s["verdict"], "beyond_home")
        self.assertEqual(s["outside_home"], s["incidents"])
        self.assertIn("роутер в тот же момент отвечал нормально", text)
        self.assertIn("203.0.113.5", text)
        self.assertIn("AS64500", text)
        self.assertIn("внутри сети провайдера", text)
        self.assertIn("Самые сильные скачки", text)
        self.assertIn("Тесты скорости за период", text)
        self.assertIn("95,5", text)
        self.assertIn("раз в 10 мин", text)
        self.assertIn("Fortnite · Франкфурт", text)

    def test_home(self):
        rep = export.provider_report(week_samples(True), [self.result(routes=False)], [], 24, now=NOW)
        self.assertEqual(rep["summary"]["verdict"], "home")
        self.assertIn("по кабелю", rep["text"])  # Wi-Fi и проблема дома — совет проверить кабелем
        self.assertNotIn("Маршрут до игровых", rep["text"])

    def test_ok_and_no_data(self):
        calm = []
        for i in range(50):
            calm += tick(NOW - 3600 + i * 60, 2.0, 12.0)
        rep = export.provider_report(calm, [], [], 6, now=NOW)
        self.assertEqual(rep["summary"]["verdict"], "ok")
        self.assertIn("Нет теста с данными о провайдере", rep["text"])
        empty = export.provider_report([], [], [], 24, now=NOW)
        self.assertEqual(empty["summary"]["verdict"], "no_data")
        self.assertIn("Включите «Монитор»", empty["text"])

    def test_no_reply_counts(self):
        s = tick(NOW - 100, 2.0, None)
        for i in range(20):
            s += tick(NOW - 3000 + i * 60, 2.0, 12.0)
        rep = export.provider_report(s, [], [], 2, now=NOW)
        self.assertIn("нет ответа", rep["text"])
        self.assertEqual(rep["summary"]["incidents"], 1)

    def test_old_samples_ignored(self):
        rep = export.provider_report(tick(NOW - 48 * 3600, 2.0, None), [], [], 24, now=NOW)
        self.assertEqual(rep["summary"]["samples"], 0)


class LoadSamplesTest(unittest.TestCase):
    def test_reads_jsonl(self):
        tmp = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": tmp}):
            now = time.time()
            day = time.strftime("%Y-%m-%d", time.localtime(now))
            with open(os.path.join(monitor.monitor_dir(), day + ".jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"t": round(now) - 10, "k": "base:gateway", "ms": 2.0, "loss": 0}) + "\n")
                f.write("мусор\n")
                f.write(json.dumps({"t": round(now) - 5, "k": "base:1.1.1.1", "ms": "x", "loss": None}) + "\n")
                f.write(json.dumps({"t": round(now) - 99999, "k": "base:1.1.1.1", "ms": 1}) + "\n")
            got = monitor.load_samples(now - 3600, now)
        self.assertEqual([g["k"] for g in got], ["base:gateway", "base:1.1.1.1"])
        self.assertIsNone(got[1]["ms"])


class ExportServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.exp = tempfile.mkdtemp()
        cls.env = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": cls.tmp})
        cls.env.start()
        cls.exp_patch = mock.patch("netcheck.paths.export_dir", lambda: cls.exp)
        cls.exp_patch.start()
        nclog.setup(None, to_stderr=False)
        cls.app = server.App("tok")
        cls.srv = server.make_server(cls.app, 0)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        res = {"id": "20261212-180000-full", "mode": "full", "started_at": "2026-12-12T18:00:00+02:00",
               "network": {"isp": {"isp": "Test ISP", "ip": "203.0.113.5"}},
               "analysis": {"history_summary": summary(0, id="20261212-180000-full")}}
        history.save_result(res)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.exp_patch.stop()
        cls.env.stop()

    def req(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=10)
        headers = {"Host": "127.0.0.1:%d" % self.app.port, "X-NetCheck-Token": "tok"}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            headers["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        out = (r.status, r.getheader("Content-Type"), r.read())
        c.close()
        return out

    def test_csv(self):
        st, ct, body = self.req("GET", "/api/history.csv?mode=full")
        self.assertEqual(st, 200)
        self.assertTrue(ct.startswith("text/csv"))
        self.assertIn("Test ISP", body.decode("utf-8"))
        self.assertEqual(self.req("GET", "/api/history.csv?mode=bad")[0], 400)

    def test_provider_and_save(self):
        st, _, body = self.req("GET", "/api/provider_report?hours=24")
        self.assertEqual(st, 200)
        rep = json.loads(body)
        self.assertIn("203.0.113.5", rep["text"])
        st, _, body = self.req("POST", "/api/export/file", {"kind": "provider", "hours": 24})
        self.assertEqual(st, 200)
        path = json.loads(body)["path"]
        self.assertTrue(path.startswith(self.exp) and path.endswith(".txt") and os.path.exists(path))
        st, _, body = self.req("POST", "/api/export/file", {"kind": "history_csv", "days": 3650})
        p2 = json.loads(body)["path"]
        with open(p2, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("﻿"))
        st, _, body = self.req("POST", "/api/export/file", {"kind": "history_csv", "days": 3650})
        self.assertNotEqual(json.loads(body)["path"], p2)  # не перезаписывает
        self.assertEqual(self.req("POST", "/api/export/file", {"kind": "../x"})[0], 400)


if __name__ == "__main__":
    unittest.main()

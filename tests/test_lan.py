"""Доступ с телефона: незнакомец не получает ни байта полезного, телефон владельца — только разрешённое."""
import gzip
import json
import os
import re
import shutil
import socket
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import quote

from . import helpers  # noqa: F401
from netcheck import history, lan, monitor, server, system

NOTHING = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1"
RID = "20261201-101500-speed"


class Reply:
    def __init__(self, raw):
        self.raw = raw
        head, _, body = raw.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        self.code = int(lines[0].split()[1]) if raw else 0
        self.headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(": ")
            self.headers[k.lower()] = v
        self.body = gzip.decompress(body) if self.headers.get("content-encoding") == "gzip" else body

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class LanCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.dir})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir)
        self.app = server.App("main-token")
        self.app.monitor = monitor.Monitor(self.app.jobs.busy, self.app.quit_event)
        self.app.sensors = system.SensorHub("", history.load_settings, self.app.jobs.busy, self.app.quit_event)
        self.net = "home"
        self.where = (lan.Address("lo", "127.0.0.1", "255.0.0.0"), "")
        self.lan = self.app.lan = lan.Lan(self.app, find=lambda: self.where, ident=lambda a, salt: self.net)
        self.addCleanup(self.lan.stop)
        self.addCleanup(self.app.quit_event.set)

    def raw(self, data, timeout=5):
        host, port = self.lan.host.split(":")
        with socket.create_connection((host, int(port)), timeout=timeout) as s:
            s.sendall(data)
            out = b""
            while True:
                try:
                    part = s.recv(65536)
                except (ConnectionResetError, socket.timeout):
                    break
                if not part:
                    break
                out += part
            return out

    def req(self, method, path, body=None, cookie=None, headers=None, host=None):
        h = {"Host": host or self.lan.host, "Connection": "close", "User-Agent": IPHONE}
        if path.startswith("/api/") or path == "/pair":
            h["X-NetPulse"] = "1"
        if cookie:
            h["Cookie"] = "a=b; np=" + cookie
        data = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        if data:
            h["Content-Length"] = str(len(data))
        for k, v in (headers or {}).items():
            if v is None:
                h.pop(k, None)
            else:
                h[k] = v
        head = "%s %s HTTP/1.1\r\n" % (method, path) + "".join("%s: %s\r\n" % kv for kv in h.items()) + "\r\n"
        return Reply(self.raw(head.encode("latin-1") + data))

    def pair(self):
        """→ cookie подключённого телефона"""
        self.lan.open_door()
        r = self.req("POST", "/pair", {"code": self.lan.view()["door"]["code"]})
        self.assertEqual(r.code, 200, r.raw)
        return re.match(r"np=([^;]+)", r.headers["set-cookie"]).group(1)


def everything():
    """Все действия программы и все файлы страницы."""
    out = list(server.ROUTES) + [("GET", "/api/history/" + RID), ("DELETE", "/api/history/" + RID), ("GET", "/api/report/%s.txt" % RID)]
    web = os.path.join(helpers.APP, "web")
    out += [("GET", "/" + name) for name in sorted(os.listdir(web))]
    out += [("GET", p) for p in ("/", "", "//", "/index.html?x=1", "/../netcheck/lan.py", "/p/", "/p/" + "a" * 32, "/pair", "/api/", "/api/nope", "/favicon.ico")]
    out += [("POST", "/pair"), ("POST", "/"), ("HEAD", "/"), ("OPTIONS", "/api/info"), ("PUT", "/api/info"), ("TRACE", "/"), ("CONNECT", "x:1"), ("BREW", "/")]
    return out


class StrangerTest(LanCase):
    def test_off_by_default(self):
        self.lan.start()
        self.assertEqual((self.lan.view()["enabled"], self.lan.view()["state"], self.lan.host, self.lan._server), (False, "off", "", None))
        self.assertFalse(history.DEFAULT_SETTINGS["lan_enabled"])
        with self.assertRaises(ValueError):
            self.lan.open_door()

    def test_nothing_without_pairing(self):
        history.save_result({"id": RID, "mode": "speed", "analysis": {"history_summary": {"id": RID, "download": 77}}})
        self.lan.enable()
        for method, path in everything():
            for kw in ({}, {"cookie": "x" * 43}, {"headers": {"X-NetCheck-Token": "main-token"}}, {"body": {"key": "", "code": ""}}):
                r = self.req(method, path + ("" if "?" in path or not path.startswith("/api") else "?token=main-token"), **kw)
                self.assertEqual(r.raw, NOTHING, (method, path, kw))

    def test_garbage(self):
        self.lan.enable()
        for data in (b"\r\n\r\n", b"GET\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n", b"GET / HTTP/1.0\r\n\r\n", b"GET /\r\n", b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03" + b"\0" * 80 + b"\r\n",
                     b"GET http://[::1 HTTP/1.1\r\nHost: x\r\n\r\n", b"GET / HTTP/1.1\r\n" + b"A: b\r\n" * 200 + b"\r\n", b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n\r\n",
                     b"POST /pair HTTP/1.1\r\nHost: %s\r\nX-NetPulse: 1\r\nContent-Length: abc\r\n\r\n" % self.lan.host.encode(),
                     b"POST /pair HTTP/1.1\r\nHost: %s\r\nX-NetPulse: 1\r\nContent-Length: -5\r\n\r\n" % self.lan.host.encode()):
            out = self.raw(data, timeout=1)
            self.assertIn(out, (b"", NOTHING), data[:60])

    def test_other_subnet_and_flood_are_refused(self):
        self.lan.enable()
        srv = self.lan._server
        self.assertFalse(srv.verify_request(object(), ("8.8.8.8", 1)))
        self.assertFalse(srv.verify_request(object(), ("не адрес", 1)))
        self.assertEqual(sum(srv.verify_request(object(), ("127.0.0.7", 1)) for _ in range(30)), lan.PER_ADDRESS)
        self.assertEqual(sum(self.lan.admit(object(), "127.0.1.%d" % (i // 8)) for i in range(lan.MAX_CONNECTIONS + 5)), lan.MAX_CONNECTIONS - lan.PER_ADDRESS)
        for m in list(self.lan._conns):
            self.lan.gone(m)

    def test_silent_connection_is_dropped(self):
        self.lan.enable()
        with mock.patch.object(lan, "STRANGER_SECONDS", 0.2):
            host, port = self.lan.host.split(":")
            with socket.create_connection((host, int(port)), timeout=5) as s:
                s.sendall(b"GET / HTTP/1.1\r\nHost")
                time.sleep(0.4)
                self.lan._expel()
                try:
                    self.assertIn(s.recv(500), (b"", NOTHING))
                except ConnectionResetError:
                    pass

    def test_door_page_says_nothing_about_us(self):
        self.lan.enable()
        self.assertEqual(self.req("GET", "/").raw, NOTHING)
        self.lan.open_door()
        for path in ("/", "/p/" + self.lan._door["key"]):
            r = self.req("GET", path)
            self.assertEqual(r.code, 200)
            text = (r.raw + r.body).decode("utf-8", "replace").lower()
            for word in ("netpulse/", "netcheck", "python", "server:", "3.0.0", "mac<", self.lan._door["code"], self.lan._door["key"].lower()):
                self.assertNotIn(word, text)
            self.assertIn("script-src 'sha256-", r.headers["content-security-policy"])
        for method, path in everything():
            if path not in ("/", "//", "", "/pair"):
                self.assertEqual(self.req(method, path).raw, NOTHING, (method, path))
        self.lan.close_door()
        self.assertEqual(self.req("GET", "/").raw, NOTHING)

    def test_foreign_host_or_site(self):
        self.lan.enable()
        self.lan.open_door()
        code = self.lan._door["code"]
        self.assertEqual(self.req("GET", "/", host="evil.example").raw, NOTHING)
        self.assertEqual(self.req("POST", "/pair", {"code": code}, headers={"Origin": "http://evil.example"}).raw, NOTHING)
        self.assertEqual(self.req("POST", "/pair", {"code": code}, headers={"Origin": "null"}).raw, NOTHING)
        self.assertEqual(self.req("POST", "/pair", {"code": code}, headers={"X-NetPulse": None}).raw, NOTHING)
        self.assertEqual(self.lan._door["tries"], lan.CODE_TRIES)          # чужой сайт не может сжечь попытки
        cookie = self.pair()
        self.assertEqual(self.req("GET", "/api/info", cookie=cookie, host="evil.example").raw, NOTHING)
        self.assertEqual(self.req("GET", "/api/info", cookie=cookie, headers={"X-NetPulse": None}).raw, NOTHING)
        self.assertEqual(self.req("POST", "/api/start", {"mode": "ping"}, cookie=cookie, headers={"Origin": "http://evil.example"}).raw, NOTHING)
        self.assertFalse(self.app.jobs.busy())


class PairingTest(LanCase):
    def setUp(self):
        super().setUp()
        self.lan.enable()

    def test_code_five_tries_for_everyone(self):
        self.lan.open_door()
        code, key = self.lan._door["code"], self.lan._door["key"]
        wrong = "%08d" % ((int(code) + 1) % 10 ** 8)
        self.assertEqual([self.req("POST", "/pair", {"code": wrong}).json()["left"] for _ in range(5)], [4, 3, 2, 1, 0])
        self.assertEqual(self.req("POST", "/pair", {"code": code}).code, 403)          # верный код после пяти ошибок уже не годится
        self.assertIsNone(self.lan.view()["door"]["code"])
        self.assertEqual(self.req("GET", "/").raw, NOTHING)
        self.assertEqual(self.req("POST", "/pair", {"key": key}).code, 200)            # QR-код при этом жив: его не подобрать

    def test_key_is_single_use_and_get_does_not_spend_it(self):
        self.lan.open_door()
        key = self.lan._door["key"]
        for _ in range(3):
            self.assertEqual(self.req("GET", "/p/" + key).code, 200)                   # предпросмотр ссылки камерой
        self.assertEqual(self.req("GET", "/p/" + key[:-1] + ("a" if key[-1] == "_" else "_")).raw, NOTHING)
        self.assertEqual(self.req("POST", "/pair", {"key": key + "x"}).code, 403)
        r = self.req("POST", "/pair", {"key": key})
        self.assertEqual(r.code, 200)
        self.assertRegex(r.headers["set-cookie"], r"^np=[\w-]{40,}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Strict$")
        self.assertEqual(self.req("POST", "/pair", {"key": key}).raw, NOTHING)
        self.assertEqual(self.req("GET", "/p/" + key).raw, NOTHING)
        self.assertEqual(self.lan.view()["welcomed"], "iPhone · Safari")

    def test_door_closes_by_itself(self):
        self.lan.open_door()
        d = self.lan._door
        d["until"] = time.monotonic() - 1
        self.assertIsNone(self.lan.view()["door"])
        self.lan._door = d
        self.assertEqual(self.req("POST", "/pair", {"code": d["code"]}).raw, NOTHING)

    def test_odd_bodies(self):
        self.lan.open_door()
        for body in (b"[]", b"{", b'{"code": 12345678}', b'{"code": null}', b'{"key": 5}', b"{}", b"x" * 500, b'{"code": "' + "ё".encode() * 20 + b'"}'):
            self.assertNotEqual(self.req("POST", "/pair", body).code, 200, body)
        self.assertEqual(self.lan.view()["devices"], [])

    def test_secret_is_not_on_disk(self):
        cookie = self.pair()
        path = os.path.join(self.dir, "lan.json")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn(cookie, text)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        again = lan.Lan(self.app, find=lambda: self.where, ident=lambda a, salt: self.net)       # перезапуск программы
        self.lan.stop()
        self.lan = self.app.lan = again
        self.addCleanup(again.stop)
        history.save_settings({"lan_enabled": True})
        again.start()
        self.assertEqual(self.req("GET", "/api/info", cookie=cookie).code, 200)

    def test_qr_matches_address(self):
        self.lan.open_door()
        d = self.lan.view()["door"]
        self.assertEqual(d["url"], "http://%s/p/%s" % (self.lan.host, self.lan._door["key"]))
        self.assertEqual(len(d["qr"]), len(d["qr"][0]))
        self.assertRegex(d["code"], r"^\d{8}$")
        self.assertTrue(170 < d["left"] <= 180)

    def test_known_phone_scans_again(self):
        cookie = self.pair()
        self.lan.open_door()
        r = self.req("GET", "/p/" + self.lan._door["key"], cookie=cookie)
        self.assertEqual((r.code, r.headers["location"]), (302, "/"))
        self.assertIsNone(self.lan.view()["door"])
        self.assertEqual(len(self.lan.view()["devices"]), 1)

    def test_device_limit_drops_the_oldest(self):
        first = self.pair()
        for i in range(lan.MAX_DEVICES):
            self.lan._store["devices"][0]["seen"] -= 5
            self.pair()
        self.assertEqual(len(self.lan.view()["devices"]), lan.MAX_DEVICES)
        self.assertEqual(self.req("GET", "/api/info", cookie=first).raw, NOTHING)


class PhoneTest(LanCase):
    def setUp(self):
        super().setUp()
        self.lan.enable()
        self.cookie = self.pair()

    def call(self, method, path, body=None, **kw):
        return self.req(method, path, body, cookie=self.cookie, **kw)

    def test_whitelist(self):
        allowed = set(lan.PHONE_ROUTES)
        forbidden = set(server.ROUTES) - allowed
        for must in (("POST", "/api/quit"), ("POST", "/api/update"), ("POST", "/api/update/remote"), ("POST", "/api/update/check"), ("POST", "/api/update/reset"),
                     ("POST", "/api/reveal"), ("POST", "/api/system/reveal"), ("POST", "/api/export"), ("POST", "/api/export/file"), ("POST", "/api/export/image"),
                     ("POST", "/api/history/clear"), ("GET", "/api/lan"), ("POST", "/api/lan"), ("GET", "/api/log"), ("POST", "/api/autostart"), ("POST", "/api/bye"),
                     ("GET", "/api/menubar"), ("GET", "/api/update/status")):
            self.assertIn(must, forbidden)
        history.save_result({"id": RID, "mode": "speed", "analysis": {"history_summary": {"id": RID}}})
        for method, path in sorted(forbidden) + [("DELETE", "/api/history/" + RID)]:
            r = self.call(method, path, {"id": RID, "action": "disable", "enabled": True})
            self.assertEqual(r.code, 404, (method, path))
            self.assertEqual(set(r.json()), {"error"})
        self.assertFalse(self.app.quit_event.is_set())
        self.assertIsNotNone(history.load_result(RID))
        self.assertEqual(self.lan.view()["state"], "on")

    def test_page_and_data(self):
        page = self.call("GET", "/")
        self.assertEqual(page.code, 200)
        self.assertIn(b"<html", page.body)
        self.assertIn("np=" + self.cookie, page.headers["set-cookie"])             # срок cookie продлевается
        self.assertNotIn("server", page.headers)
        for path in ("/api/info", "/api/settings", "/api/status", "/api/history", "/api/system/now", "/api/system/history?range=180&m=cpu", "/api/monitor/now", "/api/catalog"):
            r = self.call("GET", path)
            self.assertEqual(r.code, 200, path)
            self.assertNotIn("set-cookie", r.headers)
            for secret in (self.dir, os.path.expanduser("~"), "update_source", "main-token", "lan_enabled"):
                self.assertNotIn(secret, r.body.decode("utf-8"), path)
        self.assertEqual(self.call("GET", "/../lan.json").code, 404)
        self.assertEqual(self.call("GET", "/%2e%2e/netcheck/lan.py").code, 404)
        self.assertEqual(self.call("POST", "/index.html", {}).raw, NOTHING)

    def test_info_is_only_what_the_page_needs(self):
        info = self.call("GET", "/api/info").json()
        self.assertEqual(set(info), {"version", "platform", "phone", "device", "busy", "network_quality", "settings", "sensors"})
        self.assertIs(info["phone"], True)
        self.assertEqual(set(info["settings"]), set(lan.PHONE_READS))
        for private in ("update_source", "auto_update", "lan_enabled", "keep_in_menubar", "background"):
            self.assertNotIn(private, info["settings"])

    def test_phone_keeps_its_own_look(self):
        """Тему телефон помнит сам: страница приходит без оформления, выбранного на Mac."""
        self.app.apply_settings({"theme": "dark", "transparency": 0.2})
        page = self.call("GET", "/").body
        self.assertIn(b'data-look=""', page)
        self.assertNotIn(b"transparency&quot;", page)
        self.assertNotIn(b"main-token", page)

    def test_report_without_mac_paths(self):
        history.save_result({"id": RID, "mode": "speed", "started_at": "2026-12-20T10:00:00", "analysis": {"history_summary": {"id": RID}, "conclusions": []}, "network": {}, "base": {}})
        for path in ("/api/history/" + RID, "/api/report/%s.txt" % RID, "/api/report/%s.json" % RID, "/api/history.csv", "/api/provider_report"):
            r = self.call("GET", path)
            self.assertEqual(r.code, 200, path)
            self.assertNotIn(self.dir, r.body.decode("utf-8"), path)

    def test_phone_is_a_separate_viewer(self):
        """Телефон не может выдать себя за окно на Mac: иначе он гасил бы или будил датчики вместо него."""
        seen = []
        with mock.patch.object(self.app.sensors, "view", side_effect=lambda *a: seen.append(("view", a[0])) or {"seq": 0}), \
             mock.patch.object(self.app.sensors, "release", side_effect=lambda viewer: seen.append(("release", viewer))):
            for page in ("overview", "side", "panel", "programs", "нет такого"):
                self.assertEqual(self.call("GET", "/api/system/now?viewer=window&page=" + quote(page)).code, 200, page)
            self.assertEqual(self.call("POST", "/api/system/leave?viewer=window", {}).code, 200)
        self.assertEqual({k for k, _ in seen}, {"view", "release"})
        device = self.lan.view()["devices"][0]["id"]
        for _, viewer in seen:
            self.assertEqual(viewer, "phone-%s-window" % device)

    def test_odd_numbers_in_the_address(self):
        for q in ("since=abc", "wait=x", "apps=1.5", "since=-1&wait=-5", "wait=nan", "wait=inf", "open=1,x,-3," + "9" * 50, "viewer=" + "%2e%2e%2f" * 20):
            code = self.call("GET", "/api/system/now?" + q).code
            self.assertIn(code, (200, 400), q)
        for q in ("range=5", "range=x", "range=180&m=../../etc"):
            self.assertIn(self.call("GET", "/api/system/history?" + q).code, (200, 400), q)

    def test_measure_now_and_tests_from_phone(self):
        self.assertEqual(self.call("POST", "/api/monitor/refresh", {}).code, 200)
        self.assertEqual(self.call("POST", "/api/start", {"mode": "nope"}).code, 400)
        with mock.patch.object(self.app.jobs, "start", return_value=mock.Mock(id=RID, version=1)) as start:
            r = self.call("POST", "/api/start", {"mode": "ping", "settings": {"profile": "quick"}})
        self.assertEqual(r.code, 200, r.raw)
        self.assertEqual(start.call_count, 1)
        self.assertEqual(self.call("POST", "/api/cancel", {}).code, 200)

    def test_compressed(self):
        r = self.call("GET", "/api/catalog", headers={"Accept-Encoding": "gzip, deflate"})
        self.assertEqual(r.headers["content-encoding"], "gzip")
        self.assertIn("games", r.json())

    def test_only_test_settings(self):
        before = history.load_settings()
        r = self.call("POST", "/api/settings", {"profile": "quick", "update_source": "https://evil.example/x.json", "auto_update": False, "lan_enabled": False,
                                                "keep_in_menubar": False, "mb_cpu": True, "theme": "dark"})
        self.assertEqual(r.code, 200)
        after = history.load_settings()
        self.assertEqual({k for k in after if after[k] != before[k]}, {"profile"})

    def test_errors_do_not_leak_paths(self):
        with mock.patch.object(history, "list_results", side_effect=OSError(2, "нет файла", "/Users/someone/secret")):
            r = self.call("GET", "/api/history")
        self.assertEqual(r.code, 500)
        self.assertNotIn("secret", r.body.decode("utf-8"))
        self.assertEqual(self.call("POST", "/api/start", b"{oops").code, 400)
        self.assertEqual(self.call("POST", "/api/start", b"x" * (lan.MAX_BODY + 1)).code, 400)

    def test_forget_cuts_at_once(self):
        host, port = self.lan.host.split(":")
        done = threading.Event()

        def hang():
            with socket.create_connection((host, int(port)), timeout=10) as s:
                s.sendall(("GET /api/info HTTP/1.1\r\nHost: %s\r\nX-NetPulse: 1\r\nCookie: np=%s\r\n\r\n" % (self.lan.host, self.cookie)).encode())
                s.recv(65536)
                try:
                    while s.recv(65536):
                        pass
                except OSError:
                    pass
                done.set()
        threading.Thread(target=hang, daemon=True).start()
        time.sleep(0.3)
        self.assertFalse(done.is_set())
        device = self.lan.view()["devices"][0]
        self.assertTrue(device["online"])
        self.assertTrue(self.lan.forget(device["id"]))
        self.assertTrue(done.wait(3))
        self.assertEqual(self.call("GET", "/api/info").raw, NOTHING)

    def test_phone_disconnects_itself(self):
        r = self.call("POST", "/api/phone/forget", {})
        self.assertEqual(r.code, 200)
        self.assertIn("Max-Age=0", r.headers["set-cookie"])
        self.assertEqual(self.call("GET", "/").raw, NOTHING)

    def test_cookie_expires(self):
        self.lan._store["devices"][0]["seen"] -= lan.COOKIE_DAYS * 86400 + 5
        self.assertEqual(self.call("GET", "/").raw, NOTHING)
        self.assertEqual(self.lan.view()["devices"], [])

    def test_phone_does_not_keep_mac_awake(self):
        seen = self.app.last_seen
        self.call("GET", "/api/status")
        self.assertEqual(self.app.last_seen, seen)
        self.assertFalse(self.app.client_seen)

    def test_disable_closes_the_port(self):
        host, port = self.lan.host.split(":")
        self.lan.disable()
        with self.assertRaises(OSError):
            socket.create_connection((host, int(port)), timeout=1).close()
        self.assertFalse(history.load_settings()["lan_enabled"])
        self.assertEqual(self.lan.view()["state"], "off")
        self.lan.enable()
        self.assertEqual(self.lan.host, "%s:%s" % (host, port))                    # порт прежний: закладка на телефоне жива
        self.assertEqual(self.call("GET", "/api/info").code, 200)


class NetworkTest(LanCase):
    def test_other_network_pauses(self):
        self.lan.enable()
        cookie = self.pair()
        port = int(self.lan.host.split(":")[1])
        self.net = "cafe"
        with self.lan._lock:
            self.lan._check(now=True)
        self.assertEqual((self.lan.view()["state"], self.lan.view()["url"]), ("paused", None))
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        self.net = "home"
        with self.lan._lock:
            self.lan._check(now=True)
        self.assertEqual(self.req("GET", "/api/info", cookie=cookie).code, 200)

    def test_restart_in_other_network_stays_closed(self):
        self.lan.enable()
        self.lan.stop()
        self.net = "cafe"
        again = lan.Lan(self.app, find=lambda: self.where, ident=lambda a, salt: self.net)
        self.addCleanup(again.stop)
        again.start()
        self.assertEqual((again.view()["enabled"], again.view()["state"]), (True, "paused"))
        again.enable()                                                             # владелец разрешил и здесь
        self.assertEqual(again.view()["state"], "on")

    def test_wifi_off_and_on(self):
        self.lan.enable()
        host = self.lan.host
        for why in ("offline", "public"):
            self.where = (None, why)
            with self.lan._lock:
                self.lan._check()
            self.assertEqual(self.lan.view()["state"], why)
        self.where = (lan.Address("lo", "127.0.0.1", "255.0.0.0"), "")
        with self.lan._lock:
            self.lan._check()
        self.assertEqual((self.lan.view()["state"], self.lan.host), ("on", host))

    def test_busy_port_moves(self):
        self.lan.enable()
        port = int(self.lan.host.split(":")[1])
        self.lan.disable()
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))
            s.listen(1)
            self.lan.enable()
            self.assertEqual(self.lan.view()["state"], "on")
            self.assertNotEqual(int(self.lan.host.split(":")[1]), port)

    def test_real_interfaces(self):
        rows = lan.interfaces()
        lo = next(r for r in rows if r[2] == "127.0.0.1")
        self.assertEqual(lo[3], "255.0.0.0")
        self.assertTrue(lo[1] & 0x8)
        a, why = lan.find_address()
        self.assertTrue(a is None and why in ("offline", "public") or lan.is_home_address(a.ip))
        if a:
            self.assertRegex(lan.identify(a, "соль"), r"^[0-9a-f]{24}$")
            self.assertNotEqual(lan.identify(a, "соль"), lan.identify(a, "другая"))

    def test_only_home_addresses(self):
        for ip, good in (("192.168.1.5", True), ("10.0.0.9", True), ("172.20.10.2", True), ("172.32.0.1", False), ("100.64.1.1", False), ("169.254.3.3", False), ("8.8.8.8", False)):
            self.assertEqual(lan.is_home_address(ip), good, ip)
        up = 0x1 | 0x40
        with mock.patch.object(lan, "interfaces", return_value=[("en0", up, "93.184.216.34", "255.255.255.0")]):
            self.assertEqual(lan.find_address(), (None, "public"))
        with mock.patch.object(lan, "interfaces", return_value=[("lo0", up | 0x8, "127.0.0.1", "255.0.0.0"), ("utun3", up | 0x10, "10.8.0.2", "255.255.255.255"),
                                                                ("en0", 0x1, "192.168.1.5", "255.255.255.0"), ("en1", up, "169.254.9.9", "255.255.0.0")]):
            self.assertEqual(lan.find_address(), (None, "offline"))
        with mock.patch.object(lan, "interfaces", return_value=[("en7", up, "192.168.5.5", "255.255.255.0"), ("en0", up, "192.168.1.5", "255.255.255.0")]), \
                mock.patch.object(lan, "_route_ip", return_value="10.8.0.2"):
            self.assertEqual(lan.find_address()[0].iface, "en0")                   # VPN включён: берём Wi-Fi

    def test_device_names(self):
        for ua, name in ((IPHONE, "iPhone · Safari"), ("Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36", "Android · Chrome"),
                         ("Mozilla/5.0 (iPhone) CriOS/140 Safari", "iPhone · Chrome"), ("", "Устройство"), ("<script>", "Устройство")):
            self.assertEqual(lan.device_name(ua), name)


class MainServerTest(LanCase):
    """Управление доступом — только с самого Mac."""

    def setUp(self):
        super().setUp()
        self.srv = server.make_server(self.app)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def main(self, method, path, body=None, token="main-token"):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        try:
            c.request(method, path, None if body is None else json.dumps(body), {"X-NetCheck-Token": token})
            r = c.getresponse()
            return r.status, json.loads(r.read().decode("utf-8"))
        finally:
            c.close()

    def test_flow(self):
        self.assertEqual(self.main("POST", "/api/lan", {"action": "enable"}, token="x")[0], 403)
        self.assertEqual(self.main("GET", "/api/lan")[1]["state"], "off")
        self.assertEqual(self.main("POST", "/api/lan", {"action": "open"})[0], 400)
        self.main("POST", "/api/settings", {"lan_enabled": True})
        self.assertEqual((self.main("GET", "/api/lan")[1]["state"], history.load_settings()["lan_enabled"]), ("off", False))     # только явной кнопкой
        self.assertEqual(self.main("POST", "/api/lan", {"action": "enable"})[1]["state"], "on")
        door = self.main("POST", "/api/lan", {"action": "open"})[1]["door"]
        r = self.req("POST", "/pair", {"code": door["code"]})
        cookie = r.headers["set-cookie"].split(";")[0][3:]
        st = self.main("GET", "/api/lan")[1]
        self.assertEqual((st["door"], st["welcomed"], len(st["devices"])), (None, "iPhone · Safari", 1))
        self.assertNotIn("hash", st["devices"][0])
        self.main("POST", "/api/lan", {"action": "forget", "id": st["devices"][0]["id"]})
        self.assertEqual(self.req("GET", "/api/info", cookie=cookie).raw, NOTHING)
        self.assertEqual(self.main("POST", "/api/lan", {"action": "что-то"})[0], 400)
        self.assertEqual(self.main("POST", "/api/lan", {"action": "disable"})[1]["enabled"], False)

    def test_new_endpoints(self):
        self.assertFalse(self.main("GET", "/api/system/now?page=cpu&since=0&wait=0")[1]["available"])
        self.assertEqual(self.main("GET", "/api/system/now?since=x")[0], 400)
        self.assertEqual(self.main("GET", "/api/system/history?range=99")[0], 400)
        self.assertEqual(self.main("GET", "/api/system/history?range=3600&m=cpu,evil")[1], {"t": [], "cpu": []})
        self.assertEqual(self.main("POST", "/api/system/icons", {"ids": "нет"})[1], {"icons": {}})
        self.assertEqual(self.main("POST", "/api/system/reveal", {"id": 1})[0], 404)
        self.assertEqual(self.main("GET", "/api/menubar")[1], {"show": True, "columns": [["ПИНГ", "—"]], "monitor": True, "every": 15})
        self.assertEqual(self.main("GET", "/api/monitor/now")[1]["targets"], [])
        # мониторинг выключен или пинг в строке меню не нужен: столбика нет, останется просто значок
        for patch in ({"monitor_enabled": False}, {"monitor_enabled": True, "mb_ping": False}):
            history.save_settings(patch)
            self.assertEqual(self.main("GET", "/api/menubar")[1]["columns"], [], patch)
        history.save_settings({"mb_ping": True, "keep_in_menubar": False})
        self.app.monitor.alerts.appendleft({"t": time.time(), "key": "base:1.1.1.1", "text": "скачок"})
        got = self.main("GET", "/api/menubar")[1]
        self.assertEqual((got["show"], got["columns"]), (False, [["ПИНГ !", "—"]]))
        self.assertIsInstance(self.main("GET", "/api/status")[1]["history"], int)
        info = self.main("GET", "/api/info")[1]
        self.assertEqual((info["app"], info["phone"], info["sensors"]), ("NetPulse", False, False))


class AutostartTest(unittest.TestCase):
    def test_plist(self):
        import plistlib
        from netcheck import autostart
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        app, moved = os.path.join(d, "Тест & Ко.app"), os.path.join(d, "Новое.app")
        os.makedirs(app)
        os.makedirs(moved)
        with mock.patch.dict(os.environ, {"NETCHECK_AGENTS_DIR": os.path.join(d, "agents"), "NETCHECK_APP_PATH": app}):
            self.assertEqual(autostart.state(), {"available": True, "enabled": False, "reason": None})
            self.assertTrue(autostart.set_enabled(True)["enabled"])
            with open(autostart._path(), "rb") as f:
                p = plistlib.load(f)
            self.assertEqual(p["ProgramArguments"], ["/usr/bin/open", "-g", app, "--args", "--background"])
            os.environ["NETCHECK_APP_PATH"] = moved                                  # приложение перенесли
            autostart.refresh()
            with open(autostart._path(), "rb") as f:
                self.assertIn(moved, plistlib.load(f)["ProgramArguments"])
            self.assertFalse(autostart.set_enabled(False)["enabled"])
            self.assertFalse(autostart.set_enabled(False)["enabled"])
            os.environ["NETCHECK_APP_PATH"] = "/private/var/folders/x/AppTranslocation/Y/d/NetPulse.app"
            with mock.patch("os.path.isdir", return_value=True):
                self.assertIn("Программы", autostart.state()["reason"])
                with self.assertRaises(ValueError):
                    autostart.set_enabled(True)
            os.environ["NETCHECK_APP_PATH"] = ""
            self.assertFalse(autostart.state()["available"])


if __name__ == "__main__":
    unittest.main()

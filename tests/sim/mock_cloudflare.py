"""Имитация speed.cloudflare.com для симуляции: шейпинг скорости и «bufferbloat».

/__down?bytes=N — N байт со скоростью DOWN Мбит/с (общая на все соединения);
/__up          — приём тела со скоростью UP Мбит/с;
/__down?bytes=0 — ответ с задержкой: базовая + рост, пока идут передачи;
/meta, /cdn-cgi/trace — как у Cloudflare. Состояние нагрузки пишется в файл для фальшивого ping.
"""
import json
import os
import random
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import model


class Bucket:
    def __init__(self, mbps):
        self.rate = mbps * 1e6 / 8
        self.lock = threading.Lock()
        self.next_free = time.monotonic()

    def take(self, n):
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_free)
            self.next_free = start + n / self.rate
            wait = self.next_free - now
        if wait > 0:
            time.sleep(wait)


class Mock:
    def __init__(self, down=95.0, up=22.0, base_ms=9.0):
        self.down = Bucket(down)
        self.up = Bucket(up)
        self.base_ms = base_ms
        self.active = {"down": 0, "up": 0}
        self.lock = threading.Lock()
        self._write_state()

    def _write_state(self):
        tmp = model.STATE + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"down": self.active["down"], "up": self.active["up"], "t": time.time()}, f)
        os.replace(tmp, model.STATE)

    def change(self, kind, delta):
        with self.lock:
            self.active[kind] += delta
            self._write_state()

    def latency(self):
        extra = 0.0
        if self.active["down"]:
            extra += model.BLOAT_DOWN * random.uniform(0.75, 1.25)
        if self.active["up"]:
            extra += model.BLOAT_UP * random.uniform(0.7, 1.3)
        return self.base_ms + extra + random.gauss(0, 0.6)


def make_handler(mock):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _headers(self, code, length, ctype="application/octet-stream", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            lat = mock.latency()
            self.send_header("Server-Timing", 'cfSpeedEdge;dur=1, cfL4;desc="?proto=TCP&rtt=%d&min_rtt=%d"' % (lat * 1000, mock.base_ms * 1000))
            self.send_header("cf-meta-colo", "FRA")
            self.send_header("cf-meta-city", "Frankfurt")
            self.send_header("cf-meta-country", "DE")
            self.send_header("CF-RAY", "8f00000000000000-FRA")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def do_GET(self):
            u = urlsplit(self.path)
            # --- имитация сервера Speedtest (Ookla): список, /hello, /download?size=N
            if u.path == "/api/js/servers":
                port = self.server.server_address[1]
                lst = [{"url": "http://127.0.0.1:%d/speedtest/upload.php" % port, "lat": "50.11", "lon": "8.68",
                        "distance": 2, "name": "Frankfurt", "country": "Germany", "cc": "DE", "sponsor": "SimTelecom",
                        "id": "70001", "host": "127.0.0.1:%d" % port},
                       {"url": "http://localhost:%d/speedtest/upload.php" % port, "lat": "52.23", "lon": "21.01",
                        "distance": 690, "name": "Warsaw", "country": "Poland", "cc": "PL", "sponsor": "SimNet",
                        "id": "70002", "host": "localhost:%d" % port},
                       {"name": "broken", "id": "x"}]
                body = json.dumps(lst).encode()
                self._headers(200, len(body), "application/json")
                self.wfile.write(body)
                return
            if u.path == "/hello":
                time.sleep(mock.latency() / 1000.0)
                self._headers(200, 5, "text/plain")
                self.wfile.write(b"hello")
                return
            if u.path == "/file.bin":  # «тестовый файл дата-центра» (Hetzner/OVH/…): 1 ГБ
                u = urlsplit("/__down?bytes=1000000000")
            elif u.path == "/download":
                u = urlsplit("/__down?bytes=" + (parse_qs(u.query).get("size") or ["0"])[0])
            elif self.headers.get("Referer") != "https://speed.cloudflare.com/":
                self._headers(403, 2, "application/json")
                self.wfile.write(b"{}")
                return
            if u.path == "/__down":
                n = int((parse_qs(u.query).get("bytes") or ["0"])[0])
                if n == 0:
                    time.sleep(mock.latency() / 1000.0)
                    self._headers(200, 0)
                    return
                self._headers(200, n)
                mock.change("down", +1)
                try:
                    chunk = b"\0" * 65536
                    sent = 0
                    while sent < n:
                        k = min(len(chunk), n - sent)
                        mock.down.take(k)
                        if model.net():
                            raise ConnectionResetError      # связь пропала посреди передачи
                        self.wfile.write(chunk[:k])
                        sent += k
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    mock.change("down", -1)
                return
            if u.path == "/meta":
                body = json.dumps({"hostname": "speed.cloudflare.com", "clientIp": "203.0.113.17", "httpProtocol": "HTTP/1.1",
                                   "asn": 64500, "asOrganization": "Example ISP", "country": "DE", "city": "Frankfurt",
                                   "region": "Hesse", "colo": {"iata": "FRA", "city": "Frankfurt", "cca2": "DE"}}).encode()
                self._headers(200, len(body), "application/json", {"Access-Control-Allow-Origin": "*"})
                self.wfile.write(body)
                return
            if u.path == "/cdn-cgi/trace":
                body = b"fl=1\nh=speed.cloudflare.com\nip=203.0.113.17\ncolo=FRA\nloc=DE\nhttp=http/1.1\n"
                self._headers(200, len(body), "text/plain")
                self.wfile.write(body)
                return
            self._headers(404, 0)

        def do_HEAD(self):
            if urlsplit(self.path).path == "/file.bin":
                self.send_response(200)
                self.send_header("Content-Length", "1000000000")
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
            else:
                self._headers(404, 0)

        def do_POST(self):
            u = urlsplit(self.path)
            if u.path not in ("/__up", "/upload"):
                self._headers(404, 0)
                return
            n = int(self.headers.get("Content-Length") or 0)
            mock.change("up", +1)
            got = 0
            try:
                while got < n:
                    k = min(65536, n - got)
                    mock.up.take(k)
                    if model.net():
                        self.close_connection = True
                        return
                    data = self.rfile.read(k)
                    if not data:
                        break
                    got += len(data)
            except (ConnectionResetError, OSError):
                pass
            finally:
                mock.change("up", -1)
            if got >= n:
                self._headers(200, 0, extra={"cf-meta-upload-bytes": str(got)})
    return H


def start(down=95.0, up=22.0):
    mock = Mock(down, up)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(mock))
    srv.daemon_threads = True
    # Скорость здесь ограничивает сама программа, а не провод: без предела macOS раздувает приёмный буфер на мегабайты,
    # и отправитель успевает «передать» то, чего сервер ещё не читал. Соединения наследуют размер.
    srv.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
    th = threading.Thread(target=srv.serve_forever, daemon=True, name="mock-cf")
    th.start()
    return srv, mock

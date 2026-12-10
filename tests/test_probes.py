import http.server
import socket
import struct
import threading
import unittest

from tests.helpers import ROOT  # noqa: F401
from netcheck import probes, proc


class DnsWireTest(unittest.TestCase):
    def test_build_query(self):
        qid, pkt = probes.dns_build_query("www.example.com", qid=0x1234)
        self.assertEqual(qid, 0x1234)
        self.assertEqual(pkt[:12], struct.pack(">HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0))
        self.assertIn(b"\x03www\x07example\x03com\x00", pkt)

    def _answer(self, qid, rcode=0, answers=()):
        _, q = probes.dns_build_query("example.com", qid=qid)
        header = struct.pack(">HHHHHH", qid, 0x8180 | rcode, 1, len(answers), 0, 0)
        body = q[12:]
        for rtype, rdata in answers:
            body += b"\xc0\x0c" + struct.pack(">HHIH", rtype, 1, 60, len(rdata)) + rdata
        return header + body

    def test_parse_a_and_txt(self):
        resp = self._answer(7, answers=[(1, socket.inet_aton("93.184.215.14")), (16, b"\x0b15895 | x.y")])
        r = probes.dns_parse_response(resp, 7)
        self.assertEqual(r["rcode"], 0)
        self.assertEqual(r["answers"], ["93.184.215.14", "15895 | x.y"])

    def test_parse_nxdomain_and_wrong_id(self):
        self.assertEqual(probes.dns_parse_response(self._answer(9, rcode=3), 9)["rcode"], 3)
        with self.assertRaises(ValueError):
            probes.dns_parse_response(self._answer(9), 10)
        with self.assertRaises(ValueError):
            probes.dns_parse_response(b"\x00\x01", None)

    def test_query_against_local_udp_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]

        def serve():
            data, addr = srv.recvfrom(512)
            qid = struct.unpack(">H", data[:2])[0]
            srv.sendto(self._answer(qid, answers=[(1, socket.inet_aton("10.1.2.3"))]), addr)

        threading.Thread(target=serve, daemon=True).start()
        orig = probes.socket.socket.sendto

        # dns_query всегда шлёт на порт 53 — подменим адрес назначения на тестовый порт
        class S(socket.socket):
            def sendto(self, data, addr):
                return orig(self, data, ("127.0.0.1", port))
        real = probes.socket.socket
        probes.socket.socket = S
        try:
            r = probes.dns_query("127.0.0.1", "example.com", timeout=2)
        finally:
            probes.socket.socket = real
            srv.close()
        self.assertEqual(r["answers"], ["10.1.2.3"])
        self.assertEqual(r["rcode"], "NOERROR")
        self.assertIsNotNone(r["ms"])


class MinecraftWireTest(unittest.TestCase):
    def test_varint(self):
        self.assertEqual(probes._varint(0), b"\x00")
        self.assertEqual(probes._varint(300), b"\xac\x02")
        self.assertEqual(probes._varint(-1), b"\xff\xff\xff\xff\x0f")

    def test_handshake_packet(self):
        pkt = probes.mc_handshake("mc.hypixel.net", 25565, protocol=765)
        self.assertEqual(pkt[1], 0x00)  # id пакета handshake
        self.assertIn(b"mc.hypixel.net", pkt)
        self.assertEqual(pkt[-3:-1], struct.pack(">H", 25565))
        self.assertEqual(pkt[-1], 1)  # next state = status

    def test_ping_against_fake_server(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def read_packet(c):
            ln = 0
            for i in range(5):
                b = c.recv(1)[0]
                ln |= (b & 0x7F) << (7 * i)
                if not b & 0x80:
                    break
            data = b""
            while len(data) < ln:
                data += c.recv(ln - len(data))
            return data

        def serve():
            c, _ = srv.accept()
            read_packet(c)  # handshake
            read_packet(c)  # status request
            status = b'{"version":{"name":"1.21"},"players":{"online":42}}'
            body = probes._varint(0) + probes._varint(len(status)) + status
            c.sendall(probes._varint(len(body)) + body)
            ping = read_packet(c)
            c.sendall(probes._varint(len(ping)) + ping)  # pong с тем же числом
            c.close()

        threading.Thread(target=serve, daemon=True).start()
        r = probes.mc_ping_once("localhost", port, "127.0.0.1", timeout=3)
        srv.close()
        self.assertIsNotNone(r["pong_ms"])
        self.assertEqual(r["players"], 42)
        self.assertEqual(r["version"], "1.21")


class TcpHttpTest(unittest.TestCase):
    def test_tcp_open_and_refused(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(5)
        port = srv.getsockname()[1]
        ms, err = probes.tcp_rtt_once("127.0.0.1", port, 1)
        self.assertIsNone(err)
        self.assertLess(ms, 500)
        srv.close()
        ms, err = probes.tcp_rtt_once("127.0.0.1", port, 1)  # порт закрыт → RST: время ответа всё равно есть
        self.assertEqual(err, "rst")
        self.assertIsNotNone(ms)
        res = probes.tcp_ping("localhost", port, count=3, interval=0.01, ip="127.0.0.1")
        self.assertEqual(res["stats"]["recv"], 3)
        self.assertIn("RST", res["note"])

    def test_http_ping_keepalive(self):
        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        r = probes.http_ping("http://127.0.0.1:%d/ping" % srv.server_address[1], count=4, interval=0.01)
        srv.shutdown()
        self.assertEqual(r["stats"]["recv"], 4)
        self.assertEqual(r["status"], "ok")

    def test_unknown_method_and_dns_fail(self):
        r = probes.run_probe({"method": "udp", "host": "x"}, 5)
        self.assertEqual(r["status"], "error")
        r = probes.run_probe({"method": "tcp", "host": "nonexistent.invalid", "port": 443}, 4)
        self.assertEqual(r["status"], "error")
        self.assertIn("DNS", r["error"])


class ProcTest(unittest.TestCase):
    def test_run_timeout_and_cancel(self):
        r = proc.run(["sleep", "5"], timeout=0.3)
        self.assertTrue(r.timed_out)
        ev = threading.Event()
        threading.Timer(0.2, ev.set).start()
        r = proc.run(["sleep", "5"], timeout=10, cancel=ev)
        self.assertTrue(r.cancelled)
        self.assertLess(r.duration, 3)
        self.assertEqual(proc.running_count(), 0)

    def test_stream_lines(self):
        lines = []
        r = proc.stream(["sh", "-c", "echo one; echo two"], lines.append, timeout=5)
        self.assertEqual(lines, ["one", "two"])
        self.assertEqual(r.returncode, 0)

    def test_missing_command(self):
        r = proc.run(["definitely-not-a-command-xyz"], timeout=2)
        self.assertFalse(r.ok)
        self.assertIn("не удалось запустить", r.error)


if __name__ == "__main__":
    unittest.main()

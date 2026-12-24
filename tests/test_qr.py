"""QR-код: каждая версия и каждая маска читаются настоящим распознавателем (zbarimg), размеры и служебные узоры верны."""
import os
import random
import shutil
import string
import struct
import subprocess
import tempfile
import unittest
import zlib

from . import helpers  # noqa: F401
from netcheck import qr


def png(rows, path, scale=5, quiet=4):
    n = len(rows) + quiet * 2
    raw = b""
    for y in range(n):
        line = b"\0"
        for x in range(n):
            r, c = y - quiet, x - quiet
            dark = 0 <= r < len(rows) and 0 <= c < len(rows) and rows[r][c] == "1"
            line += (b"\0" if dark else b"\xff") * scale
        raw += line * scale

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n * scale, n * scale, 8, 0, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class QRTest(unittest.TestCase):
    def test_shape(self):
        for length, size in ((14, 21), (15, 25), (26, 25), (27, 29), (62, 33), (122, 45), (152, 49), (213, 57)):
            rows = qr.encode("a" * length)
            self.assertEqual((len(rows), {len(r) for r in rows}), (size, {size}), length)
            for r, c in ((0, 0), (0, size - 7), (size - 7, 0)):      # три угловые метки целы
                self.assertEqual([rows[r + i][c:c + 7] for i in range(7)],
                                 ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"])
            self.assertEqual(rows[size - 8][8], "1")
        with self.assertRaises(ValueError):
            qr.encode("a" * 214)

    @unittest.skipUnless(shutil.which("zbarimg"), "нет zbarimg")
    def test_every_version_and_mask_reads_back(self):
        rnd = random.Random(1)
        cases = [(n, None) for n in (1, 14, 15, 26, 27, 42, 43, 62, 63, 84, 85, 106, 107, 122, 123, 152, 153, 180, 181, 213)]
        cases += [(n, mask) for n in (14, 62, 122, 213) for mask in range(8)]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "qr.png")
            for n, mask in cases:
                text = "".join(rnd.choice(string.ascii_letters + string.digits + ":/.-_?=#") for _ in range(n))
                png(qr.encode(text, mask), path)
                out = subprocess.run(["zbarimg", "-q", "--raw", path], capture_output=True, text=True).stdout.rstrip("\n")
                self.assertEqual(out, text, "длина %d, маска %s" % (n, mask))


if __name__ == "__main__":
    unittest.main()

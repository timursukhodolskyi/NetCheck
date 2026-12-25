import os
import tempfile
import unittest
from unittest import mock

from tests.helpers import HERE  # noqa: F401
from netcheck import askclaude


class AskClaudeTest(unittest.TestCase):
    def test_prompt(self):
        t = askclaude.build_prompt("Внешний IP: 203.0.113.17, роутер 192.168.1.1, v6 2001:db8:1000:5::1, пинг 12,5 мс",
                                   "  Почему лагает?  ",
                                   {"series": {"base:1.1.1.1": [[1, 9.0, 0], [2, 30.0, 0]]}, "labels": {"base:1.1.1.1": "Интернет"}})
        for ip in ("203.0", "192.168", "2001", "db8"):
            self.assertNotIn(ip, t)
        self.assertIn("12,5 мс", t)
        self.assertIn("Интернет: медиана 30 мс", t)
        self.assertTrue(t.endswith("Мой вопрос: Почему лагает?"))
        self.assertIn("в первую очередь", askclaude.build_prompt("x", ""))

    def test_addresses_are_hidden(self):
        """Прячутся все виды адресов, в том числе короткие IPv6; время, числа и общеизвестные серверы остаются."""
        for text, want in (
                ("DNS: 192.168.1.1, 2001:db8::1", "DNS: [адрес], [адрес]"),
                ("fe80::1%en0", "[адрес]"),
                ("2a00:1450:4001:82a::200e", "[адрес]"),
                ("2a00:1450:4001:082a:0000:0000:0000:200e.", "[адрес]."),
                ("::ffff:10.0.0.7", "[адрес]"),
                ("порт 192.0.2.4:443", "порт [адрес]:443"),
                ("сеть 2001:db8:1::/48, 10.0.0.0/8", "сеть [адрес]/48, [адрес]/8"),
                ("роутер a4:83:e7:12:34:56", "роутер [адрес]"),
                ("Роутер 192.0.2.1: 2 мс. Потом 192.0.2.7.", "Роутер [адрес]: 2 мс. Потом [адрес]."),
                ("Дата: 25.12.2026, 09:29:33", "Дата: 25.12.2026, 09:29:33"),
                ("2026-12-25 09:29:33", "2026-12-25 09:29:33"),
                ("1.1.1.1:  медиана 9 мс, 8.8.8.8", "1.1.1.1:  медиана 9 мс, 8.8.8.8"),
                ("скачки 12:30–14:20, 1.5 и 2,5 ГГц, AS64500, macOS 15.1", "скачки 12:30–14:20, 1.5 и 2,5 ГГц, AS64500, macOS 15.1")):
            self.assertEqual(askclaude.redact(text), want)

    def test_old_key_removed(self):
        d = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": d}):
            p = os.path.join(d, "anthropic_key")
            open(p, "w").write("sk-ant-x")
            askclaude.forget_old_key()
            self.assertFalse(os.path.exists(p))
            askclaude.forget_old_key()  # повторно — без ошибок


if __name__ == "__main__":
    unittest.main()

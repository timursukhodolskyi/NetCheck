import os
import tempfile
import unittest
from unittest import mock

from tests.helpers import HERE  # noqa: F401
from netcheck import askclaude


class AskClaudeTest(unittest.TestCase):
    def test_prompt(self):
        t = askclaude.build_prompt("Внешний IP: 91.200.80.17, роутер 192.168.1.1, v6 2a02:2378:1000:5::1, пинг 12.5 мс",
                                   "  Почему лагает?  ",
                                   {"series": {"base:1.1.1.1": [[1, 9.0, 0], [2, 30.0, 0]]}, "labels": {"base:1.1.1.1": "Интернет"}})
        for ip in ("91.200", "192.168", "2a02"):
            self.assertNotIn(ip, t)
        self.assertIn("12.5 мс", t)
        self.assertIn("Интернет: медиана 30 мс", t)
        self.assertTrue(t.endswith("Мой вопрос: Почему лагает?"))
        self.assertIn("в первую очередь", askclaude.build_prompt("x", ""))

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

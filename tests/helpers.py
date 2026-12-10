"""Общие помощники тестов: путь к пакету, фикстуры, временная папка данных."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "app")
FIX = os.path.join(HERE, "fixtures")
if APP not in sys.path:
    sys.path.insert(0, APP)

# все тесты пишут историю/настройки во временную папку, а не в ~/Library
_TMP = tempfile.mkdtemp(prefix="netcheck-test-")
os.environ["NETCHECK_DATA_DIR"] = _TMP
os.environ["NETCHECK_LOG_DIR"] = os.path.join(_TMP, "logs")


def fixture(name: str) -> str:
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def fixture_json(name: str):
    return json.loads(fixture(name))

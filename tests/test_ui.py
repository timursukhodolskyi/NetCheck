"""Интерфейс целиком: симуляция и настоящий браузер (Chromium). Без node и Playwright проверка пропускается.

Отключить на время правок: NETCHECK_SKIP_UI=1. Одна часть: python3 -m unittest tests.test_ui, или node tests/ui/ui.js <порт> вёрстка
"""
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _node_env():
    """→ окружение, в котором node находит Playwright, или None."""
    if os.environ.get("NETCHECK_SKIP_UI") or not shutil.which("node") or not shutil.which("npm"):
        return None
    env = dict(os.environ)
    try:
        env.setdefault("NODE_PATH", subprocess.run(["npm", "root", "-g"], stdout=subprocess.PIPE, timeout=20).stdout.decode().strip())
        found = subprocess.run(["node", "-e", "require('fs').accessSync(require('playwright').chromium.executablePath())"], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None
    return env if found else None


NODE_ENV = _node_env()


@unittest.skipUnless(NODE_ENV, "нужны node и Playwright")
class InterfaceTest(unittest.TestCase):
    def test_everything(self):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = dict(os.environ, HOME=home, NETCHECK_DATA_DIR=os.path.join(home, "data"), PYTHONDONTWRITEBYTECODE="1")
        os.makedirs(os.path.join(home, "Downloads"))
        sim = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "sim", "run_sim.py"), "--port", str(port), "--token", "dev"],
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(sim.wait)
        self.addCleanup(os.killpg, sim.pid, signal.SIGTERM)
        plain = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(100):
            try:
                plain.open("http://127.0.0.1:%d/api/info?token=dev" % port, timeout=2).read()
                break
            except OSError:
                time.sleep(0.1)
        done = subprocess.run(["node", os.path.join(ROOT, "tests", "ui", "ui.js"), str(port)], env=dict(NODE_ENV, UI_SIM_NET=os.path.join(home, "data", "sim-net")), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
        self.assertEqual(done.returncode, 0, "\n" + done.stdout.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()

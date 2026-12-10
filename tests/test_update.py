"""Обновления: подпись, защита от подмены, установка и перезапуск сервера на лету."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import zipfile

from tests.helpers import HERE  # noqa: F401
from netcheck import update

ROOT = os.path.dirname(HERE)
KEY = os.path.join(ROOT, "signing", "update-key.pem")
HAVE_OPENSSL = shutil.which("openssl") is not None


def sign(data, key):
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(data)
    try:
        return subprocess.run(["openssl", "dgst", "-sha256", "-sign", key, f.name], check=True, stdout=subprocess.PIPE).stdout
    finally:
        os.unlink(f.name)


def package(key, version="9.9.9", files=None, extra=None, manifest_patch=None, tamper=None):
    files = files or {"netcheck/__init__.py": b'__version__ = "%s"\n' % version.encode(), "netcheck/main.py": b"",
                      "netcheck/update.py": b"", "web/index.html": b"<!doctype html>"}
    m = {"app": "NetCheck", "version": version, "min_base": "2.1.0",
         "files": {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}}
    m.update(manifest_patch or {})
    raw = json.dumps(m).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", raw)
        z.writestr("manifest.sig", sign(raw, key))
        for p, b in files.items():
            z.writestr(p, tamper.get(p, b) if tamper else b)
        for p, b in (extra or {}).items():
            z.writestr(p, b)
    return buf.getvalue()


@unittest.skipUnless(HAVE_OPENSSL, "нужен openssl")
class SignatureTest(unittest.TestCase):
    """Тестовый ключ вместо настоящего: подменяем открытый ключ в модуле."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.key = os.path.join(cls.dir, "k.pem")
        subprocess.run(["openssl", "genrsa", "-out", cls.key, "3072"], check=True, stderr=subprocess.DEVNULL)
        mod = subprocess.run(["openssl", "rsa", "-in", cls.key, "-noout", "-modulus"], check=True,
                             stdout=subprocess.PIPE).stdout.decode().strip().split("=", 1)[1]
        cls.old_n = update.PUB_N
        update.PUB_N = int(mod, 16)
        cls.other = os.path.join(cls.dir, "other.pem")
        subprocess.run(["openssl", "genrsa", "-out", cls.other, "3072"], check=True, stderr=subprocess.DEVNULL)

    @classmethod
    def tearDownClass(cls):
        update.PUB_N = cls.old_n
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        self.data = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)

    def bad(self, pkg, text, current="2.1.0"):
        with self.assertRaises(update.UpdateError) as cm:
            update.install(pkg, self.data, current)
        self.assertIn(text, str(cm.exception))
        self.assertIsNone(update.select(self.data, current))

    def test_install_select_and_tamper(self):
        r = update.install(package(self.key), self.data, "2.1.0")
        self.assertEqual(r["version"], "9.9.9")
        path, ver = update.select(self.data, "2.1.0")
        self.assertEqual(ver, "9.9.9")
        self.assertIsNone(update.select(self.data, "9.9.9"))  # приложение не старее обновления
        with open(os.path.join(path, "netcheck", "main.py"), "ab") as f:  # подмена файла после установки
            f.write(b"import os; os.system('evil')")
        self.assertIsNone(update.select(self.data, "2.1.0"))

    def test_planted_file_rejected(self):
        update.install(package(self.key), self.data, "2.1.0")
        path, _ = update.select(self.data, "2.1.0")
        with open(os.path.join(path, "netcheck", "sitecustomize.py"), "w") as f:
            f.write("x=1")
        self.assertIsNone(update.select(self.data, "2.1.0"))

    def test_rejections(self):
        self.bad(b"not a zip", "не файл обновления")
        self.bad(package(self.other), "подпись")                                   # чужой ключ
        self.bad(package(self.key, tamper={"netcheck/main.py": b"evil"}), "хеш")   # файл подменён в пакете
        self.bad(package(self.key, version="2.0.9"), "не новее")                   # откат на старую
        self.bad(package(self.key, manifest_patch={"min_base": "3.0.0"}), "ставится на версию")
        for evil in ("netcheck/../../x.py", "../x.py", "/etc/x.py", "netcheck/x.sh", "netcheck/sub/x.py", "Contents/x.py"):
            self.bad(package(self.key, files={evil: b"x", "netcheck/__init__.py": b"", "netcheck/main.py": b"",
                                              "netcheck/update.py": b"", "web/index.html": b""}), "недопустимый путь")
        self.assertFalse(os.path.exists(os.path.join(self.data, "x.py")))

    def test_signature_edge_cases(self):
        k = (update.PUB_N.bit_length() + 7) // 8
        self.assertFalse(update.verify_sig(b"x", b""))
        self.assertFalse(update.verify_sig(b"x", b"\x00" * k))
        self.assertFalse(update.verify_sig(b"x", b"\xff" * k))
        self.assertFalse(update.verify_sig(b"x", (1).to_bytes(k, "big")))


@unittest.skipUnless(HAVE_OPENSSL and os.path.isfile(KEY), "нужен ключ подписи signing/update-key.pem")
class LiveUpdateTest(unittest.TestCase):
    """Сервер 2.1.0 получает пакет 2.1.1 и перезапускается на нём: тот же порт, тот же ключ доступа."""

    def test_live(self):
        tmp = tempfile.mkdtemp()
        try:
            app2 = os.path.join(tmp, "app")
            shutil.copytree(os.path.join(ROOT, "app"), app2, ignore=shutil.ignore_patterns("__pycache__"))
            init = os.path.join(app2, "netcheck", "__init__.py")
            with open(init, encoding="utf-8") as f:
                src = f.read()
            from netcheck import __version__ as cur
            major, minor, patch = cur.split(".")
            newv = "%s.%s.%d" % (major, minor, int(patch) + 1)
            with open(init, "w", encoding="utf-8") as f:
                f.write(src.replace('"%s"' % cur, '"%s"' % newv))
            pkg = os.path.join(tmp, "u.ncupdate")
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_update.py"), "--app", app2, "--out", pkg,
                            "--min-base", cur], check=True, stdout=subprocess.DEVNULL)
            env = dict(os.environ, NETCHECK_DATA_DIR=os.path.join(tmp, "data"), NETCHECK_LOG_DIR=os.path.join(tmp, "logs"))
            env.pop("NETCHECK_WEB_DIR", None)
            p = subprocess.Popen([sys.executable, os.path.join(ROOT, "app", "run.py"), "--port", "0", "--token", "tt",
                                  "--port-file", os.path.join(tmp, "port")], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(100):
                    if os.path.exists(os.path.join(tmp, "port")):
                        break
                    time.sleep(0.1)
                with open(os.path.join(tmp, "port")) as f:
                    port = int(f.read().split()[0])

                def call(method, path, data=None):
                    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, method=method,
                                                 headers={"X-NetCheck-Token": "tt"})
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return json.loads(r.read())
                self.assertEqual(call("GET", "/api/info")["version"], cur)
                with open(pkg, "rb") as f:
                    r = call("POST", "/api/update", f.read())
                self.assertEqual(r["version"], newv)
                info = None
                for _ in range(60):
                    time.sleep(0.25)
                    try:
                        info = call("GET", "/api/info")
                        if info["version"] == newv:
                            break
                    except OSError:
                        pass
                self.assertEqual(info["version"], newv)
                self.assertEqual(info["base_version"], cur)
                self.assertIsNone(p.poll(), "процесс должен остаться тем же (execv)")
                call("POST", "/api/update/reset")
                for _ in range(60):
                    time.sleep(0.25)
                    try:
                        info = call("GET", "/api/info")
                        if info["version"] == cur:
                            break
                    except OSError:
                        pass
                self.assertEqual(info["version"], cur)
            finally:
                p.terminate()
                p.wait(timeout=10)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

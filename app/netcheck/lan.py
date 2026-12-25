"""Доступ с телефона по Wi-Fi: телефон в той же сети открывает интерфейс, а всё измеряет Mac.

Как устроена защита:
  * выключено, пока владелец не включит в настройках. Слушает отдельный порт на адресе Wi-Fi, а не на всех сразу;
  * незнакомое устройство получает пустой ответ 404: ни страницы, ни названия программы, ни версии;
  * «Подключить телефон» на три минуты открывает вход: QR-код с длинным ключом и код из 8 цифр (5 попыток на всех).
    И то и другое одноразовое: подошло — вход закрылся;
  * дальше телефон узнаётся по cookie (HttpOnly, SameSite=Strict, 30 дней), на диске лежит только её SHA-256;
  * список разрешённых действий свой: с телефона нельзя обновлять и закрывать программу, менять доступ,
    записывать и открывать файлы на Mac, стирать историю;
  * в другой сети доступ сам приостанавливается;
  * соединение внутри Wi-Fi не шифруется (http) — об этом прямо сказано в интерфейсе.
"""
from __future__ import annotations

import base64
import collections
import gzip
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import __version__, history, parsers, paths, proc, qr, speed
from .server import Handler

log = logging.getLogger("netcheck.lan")

DOOR_SECONDS = 180.0        # сколько открыт вход для нового телефона
CODE_TRIES = 5
COOKIE = "np"
COOKIE_DAYS = 30
MAX_DEVICES = 12
MAX_CONNECTIONS = 64
PER_ADDRESS = 16
STRANGER_SECONDS = 15.0     # столько держится соединение, которое так и не представилось
MAX_BODY = 200_000
CHECK_EVERY = 5.0
IDENTIFY_EVERY = 60.0

Address = collections.namedtuple("Address", "iface ip mask")


# ----------------------------------------------------------------------------- адрес Mac в сети

def interfaces() -> List[Tuple[str, int, str, str]]:
    """(интерфейс, флаги, адрес, маска) для IPv4 — через getifaddrs, без запуска ifconfig каждые пять секунд."""
    import ctypes

    class IfAddrs(ctypes.Structure):
        pass
    IfAddrs._fields_ = [("next", ctypes.POINTER(IfAddrs)), ("name", ctypes.c_char_p), ("flags", ctypes.c_uint),
                        ("addr", ctypes.c_void_p), ("mask", ctypes.c_void_p), ("dst", ctypes.c_void_p), ("data", ctypes.c_void_p)]
    libc = ctypes.CDLL(None)
    libc.getifaddrs.argtypes = [ctypes.POINTER(ctypes.POINTER(IfAddrs))]
    libc.freeifaddrs.argtypes = [ctypes.POINTER(IfAddrs)]
    libc.freeifaddrs.restype = None
    bsd = sys.platform == "darwin"

    def ipv4(ptr: Optional[int], mask: bool = False) -> Optional[str]:
        if not ptr:
            return None
        if bsd:                                        # в маске хвост из нулей бывает отрезан: длина в первом байте
            raw = ctypes.string_at(ptr, max(2, min(16, ctypes.string_at(ptr, 1)[0]))).ljust(8, b"\0")
            family = raw[1]
        else:
            raw = ctypes.string_at(ptr, 8)
            family = int.from_bytes(raw[:2], sys.byteorder)
        return socket.inet_ntoa(raw[4:8]) if family == socket.AF_INET or mask else None

    out = []
    head = ctypes.POINTER(IfAddrs)()
    if libc.getifaddrs(ctypes.byref(head)) != 0:
        return out
    try:
        p = head
        while p:
            a = p.contents
            ip = ipv4(a.addr)
            if ip:
                out.append(((a.name or b"").decode("ascii", "replace"), int(a.flags), ip, ipv4(a.mask, mask=True) or "255.255.255.255"))
            p = a.next
    finally:
        libc.freeifaddrs(head)
    return out


def _route_ip() -> Optional[str]:
    """Адрес, с которого Mac выходит в сеть. connect() у UDP ничего не отправляет."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def is_home_address(ip: str) -> bool:
    """Обычный адрес домашней сети: 10/8, 172.16/12, 192.168/16. Остальные могут быть видны из интернета."""
    a = ipaddress.ip_address(ip)
    return any(a in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def find_address() -> Tuple[Optional[Address], str]:
    """→ (адрес, причина отказа). Только Wi-Fi или кабель: не VPN, не виртуальные машины."""
    up = [(n, ip, m) for n, flags, ip, m in interfaces()
          if flags & 0x1 and flags & 0x40 and not flags & 0x18 and (n.startswith("en") or not paths.is_macos())]
    home = [x for x in up if is_home_address(x[1])]
    if not home:
        public = [x for x in up if not ipaddress.ip_address(x[1]).is_link_local]
        return None, "public" if public else "offline"
    main = _route_ip()
    home.sort(key=lambda x: (x[1] != main, x[0]))
    return Address(*home[0]), ""


def identify(a: Address, salt: str) -> str:
    """Отпечаток сети: MAC роутера, а если его не узнать — адрес роутера и подсеть. Сами адреса не храним."""
    if paths.is_macos():
        r = proc.run(["route", "-n", "get", "-ifscope", a.iface, "default"], timeout=3)
        gw = (parsers.parse_route_get(r.stdout) if r.ok else {}).get("gateway")
    else:
        r = proc.run(["ip", "route", "show", "default", "dev", a.iface], timeout=3)
        gw = (parsers.parse_ip_route(r.stdout) if r.ok else {}).get("gateway")
    mac = None
    if gw:
        r = proc.run(["arp", "-n", gw], timeout=3)
        m = re.search(r"\b([0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5})\b", (r.stdout or "").lower())
        if m:
            mac = ":".join(x.zfill(2) for x in m.group(1).split(":"))
    text = "mac " + mac if mac else "net %s %s" % (gw, ipaddress.ip_interface("%s/%s" % (a.ip, a.mask)).network)
    return hashlib.sha256((salt + text).encode("utf-8")).hexdigest()[:24]


def device_name(ua: str) -> str:
    """«iPhone · Safari» — чтобы владелец узнал свой телефон в списке."""
    kind = next((name for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
                                        ("Macintosh", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux")) if key in ua), "Устройство")
    browser = next((name for key, name in (("YaBrowser", "Яндекс Браузер"), ("SamsungBrowser", "Samsung Internet"), ("Edg", "Edge"), ("OPR", "Opera"),
                                           ("FxiOS", "Firefox"), ("Firefox", "Firefox"), ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari"))
                    if key in ua), "")
    return kind + (" · " + browser if browser else "")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


# ----------------------------------------------------------------------------- страница входа

_DOOR_JS = """(function () {
  var f = document.forms[0], i = f.elements[0], b = f.elements[1], s = document.querySelector("p"), h = document.querySelector("h1");
  function fail(text) { f.hidden = false; b.disabled = false; h.textContent = "Введите код"; s.className = "bad"; s.textContent = text; }
  function send(body) {
    b.disabled = true;
    fetch("/pair", {method: "POST", credentials: "same-origin", headers: {"Content-Type": "application/json", "X-NetPulse": "1"}, body: JSON.stringify(body)})
      .then(function (r) {
        if (r.ok) { location.replace("/"); return; }
        return r.text().then(function (t) {
          var left = 0;
          try { left = JSON.parse(t).left; } catch (e) { left = 0; }
          i.value = "";
          fail(left ? "Код не подошёл. Осталось попыток:\\u00a0" + left : "Код больше не действует. Запросите новый.");
        });
      })
      .catch(function () { fail("Нет связи. Проверьте Wi-Fi и попробуйте ещё раз."); });
  }
  f.addEventListener("submit", function (e) {
    e.preventDefault();
    var code = i.value.replace(/\\D/g, "");
    if (code.length !== 8) { fail("В коде 8 цифр."); return; }
    send({code: code});
  });
  var m = /^\\/p\\/([\\w-]{20,64})$/.exec(location.pathname);
  if (m) {
    f.hidden = true; h.textContent = "Подключаю…"; s.textContent = "";
    history.replaceState(null, "", "/");
    send({key: m[1]});
  } else { i.focus(); }
})();"""

_DOOR = ("""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex"><meta name="color-scheme" content="light dark"><title>Вход</title>
<style>
:root{--bg:#f3f4f6;--ink:#1b1b1f;--dim:#5d5d66;--line:rgba(0,0,0,.18);--field:#fff;--key:#1262c4;--bad:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#1b1c1f;--ink:#f2f2f5;--dim:#a9a9b2;--line:rgba(255,255,255,.22);--field:#2a2b2f;--key:#2f7de0;--bad:#ff8a80}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);font:17px/1.45 -apple-system,system-ui,sans-serif}
main{width:min(20rem,calc(100vw - 40px));text-align:center}
h1{font-size:26px;margin:0 0 18px}
input{width:100%;height:58px;border:1px solid var(--line);border-radius:14px;background:var(--field);color:inherit;text-align:center;font:600 28px/1 ui-rounded,-apple-system,system-ui,sans-serif;letter-spacing:.14em}
button{width:100%;height:50px;margin-top:12px;border:0;border-radius:14px;background:var(--key);color:#fff;font:600 17px/1 -apple-system,system-ui,sans-serif}
button:disabled{opacity:.5}
p{min-height:3em;color:var(--dim)}p.bad{color:var(--bad)}
[hidden]{display:none}
</style></head><body><main><h1>Введите код</h1>
<form autocomplete="off"><input inputmode="numeric" autocomplete="one-time-code" maxlength="11" aria-label="Код из 8 цифр"><button type="submit">Войти</button></form>
<p role="status">Код из 8 цифр.</p></main><script>""" + _DOOR_JS + "</script></body></html>").encode("utf-8")

_DOOR_CSP = ("default-src 'none'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
             "script-src 'sha256-" + base64.b64encode(hashlib.sha256(_DOOR_JS.encode("utf-8")).digest()).decode("ascii") + "'")


# ----------------------------------------------------------------------------- запросы телефона

PHONE_SETTINGS = ("profile", "ping_count", "speed_duration", "streams", "load_targets", "use_network_quality", "selection", "favorites",
                  "only_favorites", "home", "show_all_groups", "speed_server", "speed_server_label", "video_test", "compare_servers",
                  "monitor_enabled", "monitor_interval", "monitor_alerts")
PHONE_READS = PHONE_SETTINGS + ("theme", "transparency", "animated", "clawds", "last_page", "chart_range", "sys_interval")


class LanHandler(Handler):
    """Ничего не наследует из списка маршрутов: разрешено только то, что перечислено в PHONE_ROUTES."""
    timeout = 20
    lan: "Lan" = None                  # type: ignore[assignment]  # выставляется в LanServer
    device: Optional[Dict[str, Any]] = None

    # --- ни одного лишнего байта незнакомцам
    def _nothing(self) -> None:
        self.close_connection = True
        try:
            self.wfile.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass

    def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
        self._nothing()

    def send_response(self, code: int, message: Optional[str] = None) -> None:
        self.send_response_only(code, message)         # без заголовков Server и Date

    def handle_expect_100(self) -> bool:
        return True

    def _send(self, code: int, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None) -> None:
        extra = dict(extra or {})
        if len(body) > 1400 and "gzip" in (self.headers.get("Accept-Encoding") or "") and not ctype.startswith("image/"):
            body = gzip.compress(body, 5)              # меньше трафика по Wi-Fi, пока идёт замер скорости
            extra["Content-Encoding"] = "gzip"
        super()._send(code, body, ctype, extra)

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").lower() == self.lan.host

    def _origin_ok(self) -> bool:
        """Запросы — только со своей страницы: заголовок X-NetPulse чужой сайт поставить не может."""
        origin = self.headers.get("Origin")
        return self.headers.get("X-NetPulse") == "1" and origin in (None, "http://" + self.lan.host)

    def _body(self, limit: int = MAX_BODY) -> Dict[str, Any]:
        if self.headers.get("Transfer-Encoding"):
            raise ValueError("слишком большой запрос")
        return super()._body(min(limit, MAX_BODY))     # с телефона больших запросов не бывает

    def _cookie(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE:
                return value
        return ""

    def _set_cookie(self, token: str) -> Dict[str, str]:
        return {"Set-Cookie": "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (COOKIE, token, COOKIE_DAYS * 86400)}

    def _dispatch(self, method: str) -> None:
        self._body_read = False
        self.device = None
        try:
            u = urlsplit(self.path)
            token = self._cookie()
            self.device = self.lan.recognise(token, self.connection) if self._host_ok() else None
            if self.device is None:
                self._stranger(method, u.path)
                return
            if u.path.startswith("/api/"):
                self._api(method, u.path, parse_qs(u.query))
            elif method not in ("GET", "HEAD"):
                self._nothing()
            elif u.path.startswith("/p/"):             # знакомый телефон снова навёл камеру на QR-код
                self.lan.greet(u.path[3:], self.device)
                self._send(302, b"", "text/plain", {"Location": "/"})
            else:
                self._cookie_again = self._set_cookie(token) if u.path in ("", "/") else {}
                self._static(u.path)
        except ValueError as e:
            self._error(400, str(e)) if self.device else self._nothing()
        except Exception:
            log.exception("запрос с телефона: %s", method)
            self._error(500, "внутренняя ошибка, подробности в журнале на Mac") if self.device else self._nothing()

    _cookie_again: Dict[str, str] = {}

    def end_headers(self) -> None:
        for k, v in self._cookie_again.items():
            self.send_header(k, v)
        self._cookie_again = {}
        super().end_headers()

    def _stranger(self, method: str, path: str) -> None:
        if self._host_ok():
            if method == "GET" and (path == "/" or path.startswith("/p/")) and self.lan.door_open(path[3:] if path != "/" else None):
                self._send(200, _DOOR, "text/html; charset=utf-8", {"Content-Security-Policy": _DOOR_CSP})
                return
            if method == "POST" and path == "/pair" and self._origin_ok() and 0 < int(self.headers.get("Content-Length") or 0) <= 400:
                token, left = self.lan.pair(self._body(), self.headers.get("User-Agent") or "", self.connection)
                if token:
                    self._send(200, b"{}", "application/json", self._set_cookie(token))
                    return
                if left is not None:
                    self._json(403, {"left": left})
                    return
        self._nothing()

    def _api(self, method: str, path: str, qs: Dict[str, List[str]]) -> None:
        if not self._origin_ok():
            self._nothing()
            return
        route = PHONE_ROUTES.get((method, path))
        if route is not None:
            route(self, qs)
            return
        for (m, pattern), fn in PHONE_PATTERNS:
            mm = re.match(pattern + "$", path) if m == method else None
            if mm:
                fn(self, qs, *mm.groups())
                return
        self._error(404, "с телефона это недоступно")

    def _viewer(self, qs: Dict[str, List[str]]) -> str:
        return "phone-" + str((self.device or {}).get("id")) + "-" + super()._viewer(qs)

    # --- то, что для телефона отвечает иначе
    def phone_info(self, qs) -> None:
        self._json(200, {"version": __version__, "platform": sys.platform, "phone": True, "device": (self.device or {}).get("name"), "busy": self.app.jobs.busy(),
                         "network_quality": speed.network_quality_available(), "settings": self._readable(), "sensors": self.app.sensors is not None and self.app.sensors.helper is not None})

    def _look(self) -> bytes:
        return b'data-look=""'                # тему и прозрачность каждый телефон помнит сам

    @staticmethod
    def _readable() -> Dict[str, Any]:
        s = history.load_settings()
        return {k: s[k] for k in PHONE_READS}

    def phone_settings_get(self, qs) -> None:
        self._json(200, self._readable())

    def phone_settings_post(self, qs) -> None:
        body = self._body()
        self.app.apply_settings({k: v for k, v in body.items() if k in PHONE_SETTINGS})
        self._json(200, self._readable())

    def phone_forget(self, qs) -> None:
        """«Отключить этот телефон» с самого телефона."""
        device = self.device or {}
        self._send(200, b"{}", "application/json", {"Set-Cookie": "%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict" % COOKIE})
        self.close_connection = True
        self.lan.forget(str(device.get("id")), keep=self.connection)


PHONE_ROUTES: Dict[Tuple[str, str], Callable] = {
    ("GET", "/api/info"): LanHandler.phone_info,
    ("GET", "/api/settings"): LanHandler.phone_settings_get,
    ("POST", "/api/settings"): LanHandler.phone_settings_post,
    ("POST", "/api/phone/forget"): LanHandler.phone_forget,
    ("GET", "/api/catalog"): Handler.api_catalog,
    ("GET", "/api/speed_servers"): Handler.api_speed_servers,
    ("POST", "/api/start"): Handler.api_start,
    ("POST", "/api/cancel"): Handler.api_cancel,
    ("GET", "/api/status"): Handler.api_status,
    ("GET", "/api/history"): Handler.api_history,
    ("GET", "/api/history.csv"): Handler.api_history_csv,
    ("GET", "/api/provider_report"): Handler.api_provider_report,
    ("GET", "/api/monitor"): Handler.api_monitor,
    ("GET", "/api/monitor/now"): Handler.api_monitor_now,
    ("POST", "/api/monitor/refresh"): Handler.api_monitor_refresh,
    ("POST", "/api/ai/prompt"): Handler.api_ai_prompt,
    ("POST", "/api/clientlog"): Handler.api_clientlog,
    ("GET", "/api/system/now"): Handler.api_system_now,
    ("GET", "/api/system/history"): Handler.api_system_history,
    ("POST", "/api/system/icons"): Handler.api_system_icons,
    ("POST", "/api/system/leave"): Handler.api_system_leave,
}
_RID = r"([0-9]{8}-[0-9]{6}-[a-z]+(?:-[0-9]{1,3})?)"
PHONE_PATTERNS = [
    (("GET", r"/api/history/" + _RID), Handler.api_history_item),
    (("GET", r"/api/report/" + _RID + r"\.(txt|json)"), Handler.api_report),
]


class LanServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, lan: "Lan", address: Address, port: int):
        self.lan = lan
        self.network = ipaddress.ip_interface("%s/%s" % (address.ip, address.mask)).network
        super().__init__((address.ip, port), type("BoundLanHandler", (LanHandler,), {"app": lan.app, "lan": lan}))

    def server_bind(self) -> None:                     # без обратного запроса имени в DNS, который делает HTTPServer
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address[:2]

    def verify_request(self, request, client_address) -> bool:
        try:
            near = ipaddress.ip_address(client_address[0]) in self.network
        except ValueError:
            near = False
        return near and self.lan.admit(request, client_address[0])

    def close_request(self, request) -> None:
        self.lan.gone(request)
        super().close_request(request)

    def handle_error(self, request, client_address) -> None:
        log.debug("соединение с телефоном оборвалось", exc_info=True)


# ----------------------------------------------------------------------------- включение, вход, список телефонов

class Lan:
    def __init__(self, app: Any, find: Callable[[], Tuple[Optional[Address], str]] = find_address,
                 ident: Callable[[Address, str], str] = identify):
        self.app = app
        self.find = find
        self.ident = ident
        self.host = ""
        self.state = "off"                             # off | on | offline | public | paused | error
        self.error: Optional[str] = None
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._on = False
        self._server: Optional[LanServer] = None
        self._address: Optional[Address] = None
        self._network: Optional[str] = None
        self._identified = 0.0
        self._clock = 0.0
        self._door: Optional[Dict[str, Any]] = None
        self._welcomed: Optional[Dict[str, Any]] = None
        # Свой замок: новое соединение принимает поток сервера, а остановка сервера ждёт этот поток, держа _lock.
        self._conns: Dict[Any, Dict[str, Any]] = {}
        self._conns_lock = threading.Lock()
        self._saved = 0.0
        self._store = self._load()

    # ------------------------------------------------------------------ файл с устройствами
    @staticmethod
    def _path() -> str:
        return os.path.join(paths.data_dir(), "lan.json")

    def _load(self) -> Dict[str, Any]:
        try:
            with open(self._path(), encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            s = None
        s = s if isinstance(s, dict) else {}
        devices = [d for d in s.get("devices") or [] if isinstance(d, dict) and isinstance(d.get("hash"), str) and isinstance(d.get("id"), str)]
        port = s.get("port")
        return {"salt": str(s.get("salt") or secrets.token_hex(16)), "port": port if isinstance(port, int) and 1024 < port < 65536 else 0,
                "networks": [str(n) for n in s.get("networks") or []][-20:], "devices": devices[-MAX_DEVICES:]}

    def _save(self) -> None:
        tmp = self._path() + ".tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._store, f, ensure_ascii=False)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._path())
            self._saved = time.monotonic()
        except OSError as e:
            log.warning("список телефонов не записан: %s", e)

    # ------------------------------------------------------------------ включить и выключить
    def start(self) -> None:
        """При запуске программы: включить, если владелец оставил включённым."""
        if history.load_settings().get("lan_enabled"):
            self._launch(trust=False)

    def enable(self) -> None:
        history.save_settings({"lan_enabled": True})
        self._launch(trust=True)

    def _launch(self, trust: bool) -> None:
        with self._lock:
            first = not self._on
            self._on = True
            self._check(trust=trust, now=True)
        if first:
            threading.Thread(target=self._watch, name="lan-watch", daemon=True).start()

    def disable(self) -> None:
        history.save_settings({"lan_enabled": False})
        self.stop()

    def stop(self) -> None:
        with self._lock:
            self._on = False
            self._door = None
            self._close()
            self.state, self.error = "off", None
        self._wake.set()

    def _watch(self) -> None:
        while True:
            self._wake.wait(CHECK_EVERY)
            with self._lock:
                self._wake.clear()
                if not self._on or self.app.quit_event.is_set():
                    return
                try:
                    self._check()
                except Exception:
                    log.exception("доступ с телефона")
                self._expel()

    def _check(self, trust: bool = False, now: bool = False) -> None:
        """Слушаем ли мы там, где надо: сеть сменилась, Wi-Fi выключили, Mac проснулся в другом месте."""
        address, why = self.find()
        if address is None:
            self._close()
            self._address = None
            self.state = why
            return
        clock = time.time() - time.monotonic()         # часы разошлись: Mac спал
        slept, self._clock = abs(clock - self._clock) > 20, clock
        if now or slept or address != self._address or time.monotonic() - self._identified > IDENTIFY_EVERY:
            self._network = self.ident(address, self._store["salt"])
            self._identified = time.monotonic()
        if trust and self._network not in self._store["networks"]:
            self._store["networks"] = (self._store["networks"] + [self._network])[-20:]
            self._save()
        if self._network not in self._store["networks"]:
            self._close()
            self._address = address
            self.state = "paused"
            return
        if self._server is not None and address == self._address:
            self.state = "on"
            return
        self._close()
        self._address = address
        self._open(address)

    def _open(self, address: Address) -> None:
        for attempt in range(12):
            port = self._store["port"] if attempt == 0 and self._store["port"] else 49200 + secrets.randbelow(16000)
            try:
                srv = LanServer(self, address, port)
            except OSError as e:
                self.state, self.error = "error", "не удалось открыть порт: %s" % (e.strerror or e)
                continue
            self._server = srv
            self.host = "%s:%d" % (address.ip, srv.server_address[1])
            self.state, self.error = "on", None
            if self._store["port"] != srv.server_address[1]:
                self._store["port"] = srv.server_address[1]
                self._save()
            threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.25}, name="lan", daemon=True).start()
            log.info("доступ с телефона включён")
            return
        log.warning("доступ с телефона: %s", self.error)

    def _close(self) -> None:
        srv, self._server = self._server, None
        self.host = ""
        if srv is None:
            return
        srv.shutdown()
        srv.server_close()
        for sock in self._connections():
            self._cut(sock)
        log.info("доступ с телефона закрыт")

    # ------------------------------------------------------------------ соединения
    @staticmethod
    def _cut(sock: Any) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def admit(self, sock: Any, ip: str) -> bool:
        with self._conns_lock:
            if self._server is None or len(self._conns) >= MAX_CONNECTIONS or sum(c["ip"] == ip for c in self._conns.values()) >= PER_ADDRESS:
                return False
            self._conns[sock] = {"ip": ip, "at": time.monotonic(), "device": None}
            return True

    def gone(self, sock: Any) -> None:
        with self._conns_lock:
            self._conns.pop(sock, None)

    def _connections(self) -> Dict[Any, Dict[str, Any]]:
        with self._conns_lock:
            return {s: dict(c) for s, c in self._conns.items()}

    def _belongs(self, sock: Any, device_id: str) -> None:
        with self._conns_lock:
            if sock in self._conns:
                self._conns[sock]["device"] = device_id

    def _expel(self) -> None:
        """Кто подключился и молчит или тянет время — отключается, чтобы не занимать место."""
        now = time.monotonic()
        for sock, c in self._connections().items():
            if c["device"] is None and now - c["at"] > STRANGER_SECONDS:
                self._cut(sock)

    # ------------------------------------------------------------------ кто это
    def recognise(self, token: str, sock: Any) -> Optional[Dict[str, Any]]:
        if not token or len(token) > 200:
            return None
        h = _digest(token)
        now = time.time()
        with self._lock:
            if self._server is None:
                return None
            found = None
            for d in self._store["devices"]:
                if hmac.compare_digest(d["hash"], h):
                    found = d
            if found is None or now - (found.get("seen") or 0) > COOKIE_DAYS * 86400:
                return None
            found["seen"] = round(now)
            if time.monotonic() - self._saved > 600:
                self._save()
            self._belongs(sock, found["id"])
            return found

    def forget(self, device_id: str, keep: Any = None) -> bool:
        with self._lock:
            before = len(self._store["devices"])
            self._store["devices"] = [d for d in self._store["devices"] if d["id"] != device_id]
            for sock, c in self._connections().items():
                if c["device"] == device_id and sock is not keep:
                    self._cut(sock)
            self._save()
            return len(self._store["devices"]) < before

    def forget_all(self) -> int:
        with self._lock:
            ids = [d["id"] for d in self._store["devices"]]
            for i in ids:
                self.forget(i)
            return len(ids)

    # ------------------------------------------------------------------ вход для нового телефона
    def open_door(self) -> None:
        with self._lock:
            if self._server is None:
                raise ValueError("сначала включите доступ с телефона")
            self._welcomed = None
            self._door = {"key": secrets.token_urlsafe(24), "code": "%08d" % secrets.randbelow(10 ** 8), "until": time.monotonic() + DOOR_SECONDS, "tries": CODE_TRIES}

    def close_door(self) -> None:
        with self._lock:
            self._door = None

    def _current_door(self) -> Optional[Dict[str, Any]]:
        if self._door is not None and time.monotonic() > self._door["until"]:
            self._door = None
        return self._door

    def door_open(self, key: Optional[str]) -> bool:
        """key=None — главная страница: показать ввод кода. С ключом — только если он верный."""
        with self._lock:
            d = self._current_door()
            if d is None:
                return False
            return d["tries"] > 0 if key is None else hmac.compare_digest(_digest(key), _digest(d["key"]))

    def greet(self, key: str, device: Dict[str, Any]) -> None:
        with self._lock:
            if self.door_open(key):
                self._door = None
                self._welcomed = {"name": device.get("name"), "at": time.monotonic()}

    def pair(self, body: Dict[str, Any], ua: str, sock: Any) -> Tuple[Optional[str], Optional[int]]:
        """→ (ключ для cookie, None) или (None, сколько попыток осталось); (None, None) — входа нет."""
        with self._lock:
            d = self._current_door()
            if d is None:
                return None, None
            key, code = body.get("key"), body.get("code")
            if isinstance(key, str):
                ok = hmac.compare_digest(_digest(key), _digest(d["key"]))
            elif isinstance(code, str) and d["tries"] > 0:
                d["tries"] -= 1
                ok = hmac.compare_digest(_digest(code), _digest(d["code"]))
            else:
                ok = False
            if not ok:
                return None, d["tries"]
            self._door = None                          # ключ и код одноразовые
            token = secrets.token_urlsafe(32)
            now = round(time.time())
            device = {"id": secrets.token_hex(6), "name": device_name(ua), "hash": _digest(token), "added": now, "seen": now}
            devices = sorted(self._store["devices"], key=lambda x: x.get("seen") or 0)
            self._store["devices"] = devices[-(MAX_DEVICES - 1):] + [device]
            self._save()
            self._welcomed = {"name": device["name"], "at": time.monotonic()}
            self._belongs(sock, device["id"])
            log.info("подключено устройство: %s", device["name"])
            return token, None

    # ------------------------------------------------------------------ для настроек на Mac
    def view(self) -> Dict[str, Any]:
        with self._lock:
            now, online = time.time(), {c["device"] for c in self._connections().values()}
            d = self._current_door()
            out: Dict[str, Any] = {
                "enabled": self._on, "state": self.state, "error": self.error, "url": "http://" + self.host if self.host else None,
                "devices": [{"id": x["id"], "name": x.get("name"), "added": x.get("added"), "seen": x.get("seen"),
                             "online": x["id"] in online or now - (x.get("seen") or 0) < 15}
                            for x in sorted(self._store["devices"], key=lambda x: -(x.get("seen") or 0))
                            if now - (x.get("seen") or 0) < COOKIE_DAYS * 86400],
                "door": None, "welcomed": None}
            if d is not None and self.host:
                url = "http://%s/p/%s" % (self.host, d["key"])
                out["door"] = {"left": round(d["until"] - time.monotonic()), "tries": d["tries"], "code": d["code"] if d["tries"] > 0 else None, "url": url, "qr": qr.encode(url)}
            if self._welcomed and time.monotonic() - self._welcomed["at"] < 60:
                out["welcomed"] = self._welcomed["name"]
            return out

"""Локальный HTTP-сервер: интерфейс и API. Слушает только 127.0.0.1.

Безопасность: каждый запуск получает случайный токен (передаётся окну в URL);
все /api/* требуют его в заголовке X-NetCheck-Token. Заголовок Host проверяется
(защита от DNS rebinding), так что посторонние сайты в браузере не могут дёргать API.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import logging
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from . import __version__, askclaude, export, history, jobs, log as nclog, monitor, ookla, paths, report, speed, targets, update

log = logging.getLogger("netcheck.server")
MAX_BODY = 2_000_000


class App:
    """Состояние сервера: токен, менеджер тестов, отметка активности для сторожа."""

    def __init__(self, token: str, web_dir: Optional[str] = None):
        self.token = token
        self.web_dir = os.path.realpath(web_dir or paths.web_dir())
        self.jobs = jobs.JobManager()
        self.last_seen = time.monotonic()
        self.client_seen = False
        self.quit_event = threading.Event()
        self._catalog_lock = threading.Lock()
        self._catalog: Optional[Dict[str, Any]] = None
        self._catalog_time = 0.0
        self.port: Optional[int] = None
        self.window_mode = False
        self.bye_at: Optional[float] = None   # страница сообщила, что закрывается
        self.restart_requested = False        # установлено обновление — перезапуститься на новом коде
        self.monitor = None                   # monitor.Monitor (запускает main)
        self.update_status: Dict[str, Any] = {}
        self._update_lock = threading.Lock()

    def touch(self) -> None:
        self.last_seen = time.monotonic()
        self.client_seen = True

    def catalog(self, refresh: bool = False) -> Dict[str, Any]:
        with self._catalog_lock:
            if self._catalog is None or refresh or time.time() - self._catalog_time > 3600:
                cat = targets.load_catalog()
                cat = targets.expand_dynamic(cat, allow_network=True)
                settings = history.load_settings()
                targets.sort_regions(cat, settings.get("home"))
                self._catalog = cat
                self._catalog_time = time.time()
            return self._catalog


class Handler(BaseHTTPRequestHandler):
    server_version = "NetCheck/" + __version__
    protocol_version = "HTTP/1.1"
    timeout = 30  # недописанный запрос не держит поток вечно (slowloris)
    _body_read = False
    app: App = None  # type: ignore  # выставляется в make_server

    # ------------------------------------------------------------------ служебное
    def log_message(self, fmt: str, *args: Any) -> None:  # тихий журнал: только отладка
        log.debug("%s %s", self.address_string(), fmt % args)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        allowed = {"127.0.0.1:%s" % self.app.port, "localhost:%s" % self.app.port}
        return host in allowed

    def _token_ok(self, qs: Dict[str, Any]) -> bool:
        tok = self.headers.get("X-NetCheck-Token") or (qs.get("token") or [""])[0]
        return bool(tok) and hmac.compare_digest(tok, self.app.token)

    def _send(self, code: int, body: bytes, ctype: str, extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, code: int, obj: Any) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, code: int, message: str) -> None:
        if not self._body_read and self.headers.get("Content-Length") not in (None, "0"):
            # тело запроса не прочитано: в этом же соединении его приняли бы за следующий запрос
            self.close_connection = True
        self._json(code, {"error": message})

    def _body(self) -> Dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        if n > MAX_BODY:
            raise ValueError("слишком большой запрос")
        raw = self.rfile.read(n)
        self._body_read = True
        data = json.loads(raw.decode("utf-8")) if raw else {}
        if not isinstance(data, dict):
            raise ValueError("ожидался JSON-объект")
        return data

    # ------------------------------------------------------------------ маршруты
    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        self._body_read = False
        u = urlsplit(self.path)
        qs = parse_qs(u.query)
        if not self._host_ok():
            self._error(403, "неверный Host")
            return
        try:
            if u.path.startswith("/api/"):
                if not self._token_ok(qs):
                    self._error(403, "нет доступа (токен)")
                    return
                if u.path != "/api/bye":
                    self.app.touch()
                route = ROUTES.get((method, u.path))
                if route is None:
                    for (m, pattern), fn in PATTERN_ROUTES:
                        if m == method:
                            mm = re.match(pattern + "$", u.path)
                            if mm:
                                fn(self, qs, *mm.groups())
                                return
                    self._error(404, "нет такого метода API")
                    return
                route(self, qs)
                return
            if method != "GET" and method != "HEAD":
                self._error(405, "метод не поддерживается")
                return
            self._static(u.path)
        except ValueError as e:
            self._error(400, str(e))
        except Exception as e:  # ошибка не теряется: журнал + ответ интерфейсу
            log.exception("ошибка обработки %s %s", method, u.path)
            self._error(500, "внутренняя ошибка: %s" % e)

    def _static(self, path: str) -> None:
        if path in ("", "/"):
            path = "/index.html"
        rel = os.path.normpath(path.lstrip("/"))
        if rel.startswith("..") or os.path.isabs(rel):
            self._error(404, "не найдено")
            return
        full = os.path.realpath(os.path.join(self.app.web_dir, rel))
        if not full.startswith(self.app.web_dir + os.sep) or not os.path.isfile(full):
            self._error(404, "не найдено")
            return
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            body = f.read()
        self._send(200, body, ctype, {"Content-Security-Policy":
                                      "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                      "connect-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; "
                                      "form-action 'none'; frame-ancestors 'none'"})

    # ------------------------------------------------------------------ API
    def api_info(self, qs) -> None:
        self._json(200, {
            "version": __version__, "platform": sys.platform, "python": sys.version.split()[0],
            "network_quality": speed.network_quality_available(), "data_dir": paths.data_dir(),
            "log_dir": paths.log_dir(), "export_dir": paths.export_dir(), "window": self.app.window_mode,
            "busy": self.app.jobs.busy(), "settings": history.load_settings(),
            "base_version": os.environ.get("NETCHECK_BASE_VERSION") or __version__,
        })

    def api_catalog(self, qs) -> None:
        cat = self.app.catalog(refresh=bool(qs.get("refresh")))
        self._json(200, targets.catalog_for_ui(cat, history.load_settings()))

    def api_speed_servers(self, qs) -> None:
        """Серверы Speedtest рядом (как кнопка «Сменить сервер» на speedtest.net) с пингом до каждого."""
        st = history.load_settings()
        lst = ookla.fetch_servers(search=(qs.get("search") or [""])[0],
                                  home=st.get("home"), refresh=bool(qs.get("refresh")))
        servers = sorted(lst["servers"], key=lambda s: s.get("distance") if s.get("distance") is not None else 1e9)[:30]
        self._json(200, {"servers": ookla.ping_servers(servers, tries=2), "source": lst["source"], "error": lst["error"],
                         "selected": st.get("speed_server")})

    def api_settings_get(self, qs) -> None:
        self._json(200, history.load_settings())

    def api_settings_post(self, qs) -> None:
        body = self._body()
        s = history.save_settings(body)
        if self.app.monitor is not None and any(k in body for k in ("favorites", "monitor_enabled", "monitor_interval", "home")):
            self.app.monitor.invalidate()
        if "home" in body:  # порядок регионов зависит от дома; другие настройки каталог не меняют
            with self.app._catalog_lock:
                self.app._catalog = None
        self._json(200, s)

    def api_start(self, qs) -> None:
        body = self._body()
        mode = body.get("mode")
        settings = history.load_settings()
        overrides = body.get("settings") or {}
        if isinstance(overrides, dict):
            settings.update(history._clean_settings(overrides))
        try:
            job = self.app.jobs.start(mode, settings)
        except RuntimeError as e:
            self._error(409, str(e))
            return
        self._json(200, {"id": job.id, "version": job.version})

    def api_cancel(self, qs) -> None:
        self._json(200, {"cancelled": self.app.jobs.cancel()})

    def api_status(self, qs) -> None:
        since = int((qs.get("v") or ["0"])[0] or 0)
        st = self.app.jobs.status(since)
        st["app_version"] = __version__  # страница перезагрузится сама, если версия сменилась (автообновление)
        self._json(200, st)

    def _monitor(self):
        if self.app.monitor is None:
            raise ValueError("мониторинг не запущен")
        return self.app.monitor

    def api_monitor(self, qs) -> None:
        try:
            hours = float((qs.get("hours") or ["24"])[0])
        except ValueError:
            hours = 24.0
        self._json(200, self._monitor().read(hours))

    def api_monitor_now(self, qs) -> None:
        self._json(200, self._monitor().now())

    def api_monitor_refresh(self, qs) -> None:
        self._monitor().invalidate()
        self._json(200, {"ok": True})

    def api_update_status(self, qs) -> None:
        st = dict(self.app.update_status)
        s = history.load_settings()
        st.update({"current": __version__, "source": s.get("update_source"), "auto": s.get("auto_update", True)})
        self._json(200, st)

    def api_update_check(self, qs) -> None:
        st = check_updates(self.app, auto=False)
        st["current"] = __version__
        self._json(200, st)

    def api_update_remote(self, qs) -> None:
        if self.app.jobs.busy():
            self._error(409, "дождитесь окончания теста — потом обновим")
            return
        st = check_updates(self.app, auto=True)
        if st.get("error"):
            self._error(400, st["error"])
            return
        self._json(200, st)

    def api_history(self, qs) -> None:
        self._json(200, {"items": history.list_results()})

    def api_history_item(self, qs, rid) -> None:
        if self.command == "DELETE":
            self._json(200, {"deleted": history.delete_result(rid)})
            return
        res = history.load_result(rid)
        if res is None:
            self._error(404, "результат не найден")
            return
        self._json(200, res)

    def api_history_clear(self, qs) -> None:
        self._json(200, {"deleted": history.clear()})

    def _result_for(self, rid: str) -> Optional[Dict[str, Any]]:
        res = history.load_result(rid)
        if res is None:
            job = self.app.jobs.current
            if job and job.id == rid and job.result:
                res = job.result
        return res

    def api_report(self, qs, rid, fmt) -> None:
        res = self._result_for(rid)
        if res is None:
            self._error(404, "результат не найден")
            return
        if fmt == "txt":
            self._send(200, report.to_text(res).encode("utf-8"), "text/plain; charset=utf-8")
        else:
            self._send(200, report.to_json(res).encode("utf-8"), "application/json; charset=utf-8")

    def api_export(self, qs) -> None:
        """Сохранить отчёт в папку «Загрузки» (если окно не умеет показывать диалог сохранения)."""
        body = self._body()
        rid, fmt = str(body.get("id") or ""), body.get("format")
        if fmt not in ("txt", "json"):
            raise ValueError("формат txt или json")
        res = self._result_for(rid)
        if res is None:
            self._error(404, "результат не найден")
            return
        text = report.to_text(res) if fmt == "txt" else report.to_json(res)
        d = paths.export_dir()
        name = report.filename(res, fmt)
        path = os.path.join(d, name)
        i = 1
        while os.path.exists(path):
            path = os.path.join(d, name.replace("." + fmt, "-%d.%s" % (i, fmt)))
            i += 1
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        log.info("отчёт сохранён: %s", path)
        self._json(200, {"path": path})

    def api_reveal(self, qs) -> None:
        path = os.path.realpath(str(self._body().get("path") or ""))
        allowed = [os.path.realpath(paths.export_dir()), os.path.realpath(paths.data_dir()),
                   os.path.realpath(paths.log_dir())]
        if not any(path == a or path.startswith(a + os.sep) for a in allowed) or not os.path.exists(path):
            self._error(400, "путь недоступен")
            return
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._json(200, {"ok": True})

    def api_log(self, qs) -> None:
        since = int((qs.get("since") or ["0"])[0] or 0)
        self._json(200, {"items": nclog.recent(since), "last": nclog.last_id(), "log_dir": paths.log_dir()})

    def api_clientlog(self, qs) -> None:
        b = self._body()
        nclog.client_error(str(b.get("message") or "ошибка страницы"), str(b.get("stack") or ""))
        self._json(200, {"ok": True})

    def api_heartbeat(self, qs) -> None:
        self._json(200, {"ok": True, "busy": self.app.jobs.busy()})

    def api_bye(self, qs) -> None:
        """Вкладка браузера закрывается (navigator.sendBeacon). Если страница не вернётся — сторож выключит сервер."""
        self.app.bye_at = time.monotonic()
        self._json(200, {"ok": True})

    def api_update(self, qs) -> None:
        """Установить обновление (.ncupdate, тело запроса — сам файл) и перезапуститься на новом коде."""
        if self.app.jobs.busy():
            self._error(409, "дождитесь окончания теста — потом обновим")
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > update.MAX_PACKAGE:
            self._error(400, "файл обновления пустой или слишком большой")
            return
        data = self.rfile.read(n)
        self._body_read = True
        try:
            res = update.install(data, paths.data_dir(), __version__)
        except update.UpdateError as e:
            log.warning("обновление отклонено: %s", e)
            self._error(400, str(e))
            return
        log.info("установлено обновление %s (%d файлов) — перезапускаюсь", res["version"], res["files"])
        self._json(200, {"ok": True, "version": res["version"], "from": __version__})
        self.app.restart_requested = True
        threading.Timer(0.4, self.app.quit_event.set).start()

    def api_update_reset(self, qs) -> None:
        """Вернуться к версии, встроенной в приложение (удалить установленные обновления)."""
        if self.app.jobs.busy():
            self._error(409, "дождитесь окончания теста")
            return
        shutil.rmtree(update.updates_dir(paths.data_dir()), ignore_errors=True)
        log.info("обновления удалены — перезапускаюсь на встроенной версии")
        self._json(200, {"ok": True})
        self.app.restart_requested = True
        threading.Timer(0.4, self.app.quit_event.set).start()

    # ------------------------------------------------------------------ «Спросить в Claude»
    def api_ai_prompt(self, qs) -> None:
        """Готовый текст для claude.ai: инструкция + отчёт (без IP) + мониторинг + вопрос. Ключ API не нужен."""
        b = self._body()
        res = self._result_for(str(b.get("result_id") or ""))
        if res is None:
            self._error(404, "результат теста не найден")
            return
        mon = self.app.monitor.read(24) if self.app.monitor is not None else None
        self._json(200, {"text": askclaude.build_prompt(report.to_text(res), str(b.get("question") or ""), mon)})

    # ------------------------------------------------------------------ экспорт: CSV истории, отчёт для провайдера
    def _history_csv(self, qs_or_body) -> str:
        def g(name):
            v = qs_or_body.get(name)
            return (v[0] if isinstance(v, list) else v) if v not in (None, [], "") else None
        try:
            days = float(g("days") or 0) or None
        except (TypeError, ValueError):
            days = None
        mode = g("mode")
        if mode not in (None, "ping", "speed", "full"):
            raise ValueError("тест: ping, speed или full")
        items = export.filter_items(history.list_results(), days=days, mode=mode)
        return export.history_csv(items, labels=region_labels())

    def api_history_csv(self, qs) -> None:
        self._send(200, self._history_csv(qs).encode("utf-8"), "text/csv; charset=utf-8")

    def _provider(self, hours: Any) -> Dict[str, Any]:
        try:
            hours = max(1.0, min(24.0 * monitor.KEEP_DAYS, float(hours or 168)))
        except (TypeError, ValueError):
            hours = 168.0
        now = time.time()
        summaries = history.list_results()
        results = []
        for s in summaries[:25]:  # подключение и маршрут — из последних тестов
            if s.get("mode") in ("ping", "full", "speed"):
                r = history.load_result(str(s.get("id") or ""))
                if r:
                    results.append(r)
        labels = region_labels()
        if self.app.monitor is not None:
            with self.app.monitor.lock:
                labels.update(self.app.monitor.labels)
        st = history.load_settings()
        rep = export.provider_report(monitor.load_samples(now - hours * 3600, now), results, summaries, hours, now=now,
                                     labels=labels, interval=int(st.get("monitor_interval") or 60))
        rep["hours"] = hours
        return rep

    def api_provider_report(self, qs) -> None:
        self._json(200, self._provider((qs.get("hours") or ["168"])[0]))

    def api_export_file(self, qs) -> None:
        """Сохранить CSV истории или отчёт для провайдера в «Загрузки» (и в окне, и в браузере)."""
        b = self._body()
        kind = b.get("kind")
        if kind == "history_csv":
            text, name = self._history_csv(b), export.history_csv_filename()
        elif kind == "provider":
            text, name = self._provider(b.get("hours"))["text"], export.provider_report_filename()
        else:
            raise ValueError("что сохранить: history_csv или provider")
        path = export.unique_path(paths.export_dir(), name)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        log.info("сохранено: %s", path)
        self._json(200, {"path": path})

    def api_export_image(self, qs) -> None:
        """Карточка-картинка с результатом (PNG рисует страница) → «Загрузки»."""
        b = self._body()
        rid = str(b.get("id") or "")
        if not history.valid_id(rid):
            raise ValueError("неизвестный результат")
        try:
            data = base64.b64decode(str(b.get("png") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("картинка повреждена")
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("ожидалась картинка PNG")
        path = export.unique_path(paths.export_dir(), "NetCheck-%s.png" % rid)
        with open(path, "wb") as f:
            f.write(data)
        log.info("сохранено: %s", path)
        self._json(200, {"path": path})

    def api_quit(self, qs) -> None:
        self._json(200, {"ok": True})
        log.info("получен запрос на выход")
        self.app.quit_event.set()


ROUTES: Dict[Tuple[str, str], Callable] = {
    ("GET", "/api/info"): Handler.api_info,
    ("GET", "/api/catalog"): Handler.api_catalog,
    ("GET", "/api/settings"): Handler.api_settings_get,
    ("GET", "/api/speed_servers"): Handler.api_speed_servers,
    ("POST", "/api/settings"): Handler.api_settings_post,
    ("POST", "/api/start"): Handler.api_start,
    ("POST", "/api/cancel"): Handler.api_cancel,
    ("GET", "/api/status"): Handler.api_status,
    ("GET", "/api/history"): Handler.api_history,
    ("POST", "/api/history/clear"): Handler.api_history_clear,
    ("POST", "/api/export"): Handler.api_export,
    ("POST", "/api/reveal"): Handler.api_reveal,
    ("GET", "/api/log"): Handler.api_log,
    ("POST", "/api/clientlog"): Handler.api_clientlog,
    ("POST", "/api/heartbeat"): Handler.api_heartbeat,
    ("GET", "/api/heartbeat"): Handler.api_heartbeat,
    ("POST", "/api/quit"): Handler.api_quit,
    ("POST", "/api/ai/prompt"): Handler.api_ai_prompt,
    ("POST", "/api/update"): Handler.api_update,
    ("GET", "/api/update/status"): Handler.api_update_status,
    ("POST", "/api/update/check"): Handler.api_update_check,
    ("POST", "/api/update/remote"): Handler.api_update_remote,
    ("GET", "/api/monitor"): Handler.api_monitor,
    ("GET", "/api/monitor/now"): Handler.api_monitor_now,
    ("POST", "/api/monitor/refresh"): Handler.api_monitor_refresh,
    ("POST", "/api/update/reset"): Handler.api_update_reset,
    ("POST", "/api/bye"): Handler.api_bye,
    ("GET", "/api/history.csv"): Handler.api_history_csv,
    ("GET", "/api/provider_report"): Handler.api_provider_report,
    ("POST", "/api/export/file"): Handler.api_export_file,
    ("POST", "/api/export/image"): Handler.api_export_image,
}
PATTERN_ROUTES = [
    (("GET", r"/api/history/([0-9]{8}-[0-9]{6}-[a-z]+(?:-[0-9]{1,3})?)"), Handler.api_history_item),
    (("DELETE", r"/api/history/([0-9]{8}-[0-9]{6}-[a-z]+(?:-[0-9]{1,3})?)"), Handler.api_history_item),
    (("GET", r"/api/report/([0-9]{8}-[0-9]{6}-[a-z]+(?:-[0-9]{1,3})?)\.(txt|json)"), Handler.api_report),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def handle_error(self, request, client_address) -> None:
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            log.debug("клиент %s оборвал соединение", client_address)   # закрыли вкладку/окно — не ошибка
            return
        log.exception("ошибка соединения %s", client_address)


def region_labels() -> Dict[str, str]:
    """Ключ региона → «Игра · Регион» (из встроенного каталога, без сети)."""
    try:
        cat = targets.expand_dynamic(targets.load_catalog(), allow_network=False)
    except Exception as e:
        log.warning("названия регионов: %s", e)
        return {}
    return {targets.region_key(g["id"], r["id"]): "%s · %s" % (g["name"], r["name"])
            for g in cat.get("games", []) for r in g.get("regions", [])}


def check_updates(app: App, auto: bool) -> Dict[str, Any]:
    """Проверить источник обновлений; auto=True — сразу скачать, проверить подпись, установить и перезапуститься."""
    with app._update_lock:
        s = history.load_settings()
        src = s.get("update_source") or ""
        st: Dict[str, Any] = {"checked_at": round(time.time()), "source": src}
        if not src:
            st["error"] = "источник обновлений не задан (Настройки → Обновление)"
            app.update_status = st
            return st
        try:
            info = update.check_remote(src, __version__)
            st.update(info)
            if info["available"] and auto:
                if app.jobs.busy():
                    st["note"] = "идёт тест — обновлю после него"
                    st["retry"] = True
                else:
                    res = update.install(update.download(info["url"]), paths.data_dir(), __version__)
                    log.info("автообновление: установлена %s — перезапускаюсь", res["version"])
                    st["installed"] = res["version"]
                    app.restart_requested = True
                    threading.Timer(0.5, app.quit_event.set).start()
        except update.UpdateError as e:
            st["error"] = str(e)
            log.warning("обновление: %s", e)
        except Exception as e:  # диск, оборванная загрузка… — поток автообновления должен пережить что угодно
            st["error"] = "обновление не удалось: %s" % (e or type(e).__name__)
            log.exception("обновление")
        app.update_status = st
        return st


def updater_loop(app: App) -> None:
    """Раз в 6 часов (и через 2 минуты после запуска) проверяет обновления; ставит сам, если разрешено."""
    if app.quit_event.wait(120):
        return
    while True:
        s = history.load_settings()
        delay = 6 * 3600
        if s.get("update_source"):
            st = check_updates(app, auto=bool(s.get("auto_update", True)))
            if st.get("retry"):
                delay = 600
        if app.quit_event.wait(delay):
            return


def make_server(app: App, port: int = 0) -> Server:
    handler = type("BoundHandler", (Handler,), {"app": app})
    srv = Server(("127.0.0.1", port), handler)
    app.port = srv.server_address[1]
    return srv

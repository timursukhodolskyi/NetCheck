"""Точка входа: python3 -m netcheck (или Resources/run.py из .app).

Сервер не остаётся висеть в фоне:
  * --parent-pid: окно приложения умерло → выходим через ~1 с. Скрытое окно ничего не опрашивает,
    поэтому при живом окне молчание страницы — не повод выходить;
  * в режиме браузера: нет запросов от страницы дольше --idle-timeout (и не идёт тест) → выходим;
  * если за --startup-grace секунд никто не подключился → выходим;
  * POST /api/quit, SIGTERM/SIGINT/SIGHUP → аккуратная остановка (отмена теста, убийство ping и т. п.),
    а если что-то зависло — принудительный выход через 6 секунд.
"""
from __future__ import annotations

import argparse
import logging
import os
import secrets
import signal
import subprocess
import sys
import threading
import time
import webbrowser

from . import APP_NAME, __version__, askclaude, autostart, history, importer, log as nclog, monitor, paths, proc, system
from .lan import Lan
from .server import App, make_server, updater_loop

log = logging.getLogger("netcheck.main")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _write_port_file(path: str, port: int, token: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("%d %s\n" % (port, token))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def app_url(app: App) -> str:
    return "http://127.0.0.1:%d/?t=%s" % (app.port, app.token)


def _open_url(url: str) -> None:
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            webbrowser.open(url)
    except OSError as e:
        log.error("не удалось открыть браузер: %s", e)


def _still_launcher(pid: int) -> bool:
    """Процесс pid — ещё лаунчер (bash собирает окно при первом запуске, до минуты) или уже само окно?"""
    try:
        r = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3)
        name = os.path.basename(r.stdout.decode("utf-8", "replace").strip().lstrip("-"))
        return name in ("bash", "sh", "zsh", "launcher.sh")
    except (OSError, subprocess.SubprocessError):
        return False


def watchdog(app: App, args: argparse.Namespace) -> None:
    started = time.monotonic()
    building = bool(args.window and args.parent_pid)   # отсчёт «окно не загрузилось» — с момента, когда окно появилось
    opened: list = []
    while not app.quit_event.wait(1.0):
        if args.parent_pid and not _pid_alive(args.parent_pid) and not app.client_seen and not opened:
            # окно упало, не успев загрузить страницу — работаем дальше через браузер
            log.warning("окно (pid %s) завершилось сразу после запуска — открываю интерфейс в браузере", args.parent_pid)
            args.parent_pid = 0
            args.window = False
            args.idle_timeout = args.idle_timeout or 600
            app.window_mode = False
            opened.append(1)
            _open_url(app_url(app))
            continue
        if args.parent_pid and not _pid_alive(args.parent_pid):
            log.info("окно (pid %s) закрыто — выходим", args.parent_pid)
            app.quit_event.set()
            return
        if building and not app.client_seen and time.monotonic() - started < 600:
            if _still_launcher(args.parent_pid):
                continue
            building = False
            started = time.monotonic()
        idle = time.monotonic() - app.last_seen
        busy = app.jobs.busy()
        if args.window and not app.client_seen and not opened and time.monotonic() - started > 15:
            # окно запустилось, но страница в нём так и не загрузилась (бывает на новых macOS) — открываем браузер
            opened.append(1)
            log.warning("окно не загрузило страницу за 15 с — открываю интерфейс в браузере")
            _open_url(app_url(app))
        if not app.client_seen and time.monotonic() - started > args.startup_grace:
            log.warning("за %d с страница так и не подключилась — выходим", args.startup_grace)
            app.quit_event.set()
            return
        if args.idle_timeout and app.client_seen and not busy and idle > args.idle_timeout:
            log.info("страница не отвечает %d с — выходим", int(idle))
            app.quit_event.set()
            return
        if app.bye_at and not busy and app.last_seen <= app.bye_at and time.monotonic() - app.bye_at > 8:
            log.info("страница закрыта — выходим")
            app.quit_event.set()
            return
        if args.idle_timeout and busy and idle > max(args.idle_timeout, 1800):
            log.warning("тест идёт, но страница молчит %d с — отменяю и выхожу", int(idle))
            app.quit_event.set()
            return


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="netcheck", description="NetPulse — проверка сети и показатели Mac")
    ap.add_argument("--port", type=int, default=0, help="порт (0 — любой свободный)")
    ap.add_argument("--port-file", help="записать сюда «порт токен» после запуска")
    ap.add_argument("--token", help="токен доступа (по умолчанию случайный)")
    ap.add_argument("--parent-pid", type=int, default=0, help="выйти, когда этот процесс завершится")
    ap.add_argument("--open-browser", action="store_true", help="открыть интерфейс в браузере")
    ap.add_argument("--window", action="store_true", help="интерфейс показывает нативное окно")
    ap.add_argument("--idle-timeout", type=int, default=0, help="выход, если страница молчит N секунд")
    ap.add_argument("--startup-grace", type=int, default=120)
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args(argv)
    if not args.idle_timeout and not args.parent_pid:
        args.idle_timeout = 600     # браузер: открытая вкладка даёт о себе знать хотя бы раз в минуту

    log_path = nclog.setup(paths.log_dir(), logging.DEBUG if args.debug else logging.INFO)
    log.info("%s %s, Python %s, %s; данные: %s; журнал: %s", APP_NAME, __version__, sys.version.split()[0],
             sys.platform, paths.data_dir(), log_path)
    token = args.token or secrets.token_urlsafe(24)
    importer.settings()
    app = App(token)
    app.window_mode = bool(args.window)
    try:
        srv = make_server(app, args.port)
    except OSError as e:
        log.error("не удалось открыть порт %s: %s", args.port, e)
        print("%s: не удалось открыть порт: %s" % (APP_NAME, e), file=sys.stderr)
        return 2
    url = "http://127.0.0.1:%d/?t=%s" % (app.port, token)
    if args.port_file:
        _write_port_file(args.port_file, app.port, token)
    log.info("сервер слушает 127.0.0.1:%d", app.port)
    print("%s: %s" % (APP_NAME, url), flush=True)

    def on_signal(signum, frame):
        log.info("сигнал %s — выходим", signum)
        app.quit_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, on_signal)

    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.25}, name="http", daemon=True)
    th.start()
    wd = threading.Thread(target=watchdog, args=(app, args), name="watchdog", daemon=True)
    wd.start()
    askclaude.forget_old_key()
    app.monitor = monitor.Monitor(app.jobs.busy, app.quit_event)
    app.sensors = system.SensorHub(paths.sensors(), history.load_settings, app.jobs.busy, app.quit_event)
    app.sensors.start()
    app.lan = Lan(app)
    threading.Thread(target=_after_start, args=(app,), name="after-start", daemon=True).start()
    threading.Thread(target=updater_loop, args=(app,), name="updater", daemon=True).start()
    if args.open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    try:
        while not app.quit_event.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass

    # --- остановка
    def force_exit():
        log.error("остановка зависла — принудительный выход")
        logging.shutdown()
        os._exit(3)

    killer = threading.Timer(6.0, force_exit)
    killer.daemon = True
    killer.start()
    app.sensors.stop()
    app.lan.stop()
    app.jobs.shutdown(timeout=4)
    n = proc.kill_all()
    if n:
        log.info("остановлено дочерних процессов: %d", n)
    srv.shutdown()
    srv.server_close()
    killer.cancel()
    log.info("сервер остановлен")
    if app.restart_requested:
        _reexec(args, app)
    logging.shutdown()
    return 0


def _after_start(app: App) -> None:
    """То, чего интерфейсу ждать не нужно: перенос истории, затем монитор, доступ с телефона, путь автозапуска."""
    for step in (importer.data, app.monitor.start, app.lan.start, autostart.refresh):
        try:
            if not app.quit_event.is_set():
                step()
        except Exception:
            log.exception("запуск")


def _reexec(args: argparse.Namespace, app: App) -> None:
    """Перезапуск сервера на новом коде: тот же PID (окно и сторож не замечают), тот же порт и ключ доступа."""
    argv = [sys.executable, "-B", "-E", "-s", os.path.abspath(sys.argv[0]), "--port", str(app.port), "--token", app.token,
            "--startup-grace", "600"]
    if args.parent_pid:
        argv += ["--parent-pid", str(args.parent_pid)]
    if args.window:
        argv.append("--window")
    if args.idle_timeout:
        argv += ["--idle-timeout", str(args.idle_timeout)]
    if args.debug:
        argv.append("--debug")
    log.info("перезапуск на обновлённом коде")
    logging.shutdown()
    try:
        os.execv(sys.executable, argv)
    except OSError as e:  # не вышло — просто выходим, окно покажет «нет связи»
        sys.stderr.write("%s: перезапуск не удался: %s\n" % (APP_NAME, e))


if __name__ == "__main__":
    sys.exit(main())

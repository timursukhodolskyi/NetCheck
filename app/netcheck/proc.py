"""Запуск внешних команд (ping, traceroute, networkQuality...) с таймаутом и отменой.

Все процессы регистрируются: при отмене теста или выходе из приложения они
гарантированно убиваются вместе с группой процессов, ничего не остаётся в фоне.
"""
from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from typing import Callable, List, Optional

log = logging.getLogger("netcheck.proc")

_EXTRA_PATH = ["/sbin", "/usr/sbin", "/bin", "/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"]
_RUNNING: "set[subprocess.Popen]" = set()
_LOCK = threading.Lock()


class Result:
    __slots__ = ("cmd", "returncode", "stdout", "stderr", "timed_out", "cancelled", "error", "duration")

    def __init__(self, cmd):
        self.cmd = cmd
        self.returncode: Optional[int] = None
        self.stdout = ""
        self.stderr = ""
        self.timed_out = False
        self.cancelled = False
        self.error: Optional[str] = None
        self.duration = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.cancelled and self.error is None

    def describe_failure(self) -> str:
        if self.error:
            return self.error
        if self.cancelled:
            return "отменено"
        if self.timed_out:
            return "превышено время ожидания"
        tail = (self.stderr or self.stdout).strip().splitlines()[-1:] or [""]
        return "код %s: %s" % (self.returncode, tail[0][:200])


def which(name: str) -> Optional[str]:
    p = shutil.which(name)
    if p:
        return p
    for d in _EXTRA_PATH:
        cand = os.path.join(d, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _env():
    env = dict(os.environ)
    path = env.get("PATH", "")
    for d in _EXTRA_PATH:
        if d not in path.split(":"):
            path = path + ":" + d if path else d
    env["PATH"] = path
    env["LC_ALL"] = "C"   # стабильный английский вывод утилит для парсинга
    env["LANG"] = "C"
    return env


def _kill(p: subprocess.Popen) -> None:
    if p.poll() is not None:
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            p.terminate()
        except OSError:
            pass
    try:
        p.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                p.kill()
            except OSError:
                pass


def _spawn(cmd: List[str]) -> subprocess.Popen:
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                         env=_env(), start_new_session=True, text=True, errors="replace", bufsize=1)
    with _LOCK:
        _RUNNING.add(p)
    return p


def _forget(p: subprocess.Popen) -> None:
    with _LOCK:
        _RUNNING.discard(p)


def run(cmd: List[str], timeout: float, cancel: "Optional[threading.Event]" = None) -> Result:
    """Выполнить команду целиком. Никогда не бросает исключений — смотрите Result."""
    res = Result(cmd)
    t0 = time.monotonic()
    try:
        p = _spawn(cmd)
    except (OSError, ValueError) as e:
        res.error = "не удалось запустить %s: %s" % (cmd[0], e)
        log.warning(res.error)
        return res
    out_parts: List[str] = []
    err_parts: List[str] = []
    try:
        while True:
            remaining = timeout - (time.monotonic() - t0)
            if remaining <= 0:
                res.timed_out = True
                break
            if cancel is not None and cancel.is_set():
                res.cancelled = True
                break
            try:
                out, err = p.communicate(timeout=min(0.25, remaining))
                out_parts.append(out or "")
                err_parts.append(err or "")
                break
            except subprocess.TimeoutExpired:
                continue
        if res.timed_out or res.cancelled:
            _kill(p)
            try:
                out, err = p.communicate(timeout=2)
                out_parts.append(out or "")
                err_parts.append(err or "")
            except (subprocess.TimeoutExpired, ValueError, OSError):
                pass
        res.returncode = p.returncode
    finally:
        _forget(p)
        if p.poll() is None:
            _kill(p)
    res.stdout = "".join(out_parts)
    res.stderr = "".join(err_parts)
    res.duration = time.monotonic() - t0
    return res


def _spawn_pty(cmd: List[str]):
    """Запуск с псевдотерминалом на stdout: утилиты вроде ping тогда пишут построчно, без буферизации."""
    import pty
    master, slave = pty.openpty()
    try:
        p = subprocess.Popen(cmd, stdout=slave, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=_env(),
                             start_new_session=True, text=True, errors="replace")
    finally:
        os.close(slave)
    with _LOCK:
        _RUNNING.add(p)
    return p, os.fdopen(master, "r", errors="replace")


def _pty_lines(f):
    try:
        for line in f:
            yield line.replace("\r", "")
    except OSError:  # Linux: EIO, когда процесс закрыл терминал — это обычный конец вывода
        return


def stream(cmd: List[str], on_line: Callable[[str], None], timeout: float,
           cancel: "Optional[threading.Event]" = None, use_pty: bool = False) -> Result:
    """Выполнить команду, передавая строки stdout в on_line по мере появления (для живых графиков)."""
    res = Result(cmd)
    t0 = time.monotonic()
    out_file = None
    try:
        if use_pty:
            try:
                p, out_file = _spawn_pty(cmd)
            except (OSError, ImportError) as e:
                log.debug("pty недоступен (%s) — обычный канал", e)
                p = _spawn(cmd)
        else:
            p = _spawn(cmd)
    except (OSError, ValueError) as e:
        res.error = "не удалось запустить %s: %s" % (cmd[0], e)
        log.warning(res.error)
        return res
    done = threading.Event()

    def watchdog():
        while not done.wait(0.2):
            if time.monotonic() - t0 > timeout:
                res.timed_out = True
                _kill(p)
                return
            if cancel is not None and cancel.is_set():
                res.cancelled = True
                _kill(p)
                return

    wd = threading.Thread(target=watchdog, name="proc-watchdog", daemon=True)
    wd.start()
    lines: List[str] = []
    try:
        source = _pty_lines(out_file) if out_file is not None else p.stdout
        assert source is not None
        for line in source:
            lines.append(line)
            try:
                on_line(line.rstrip("\n"))
            except Exception:  # ошибка в обработчике не должна ронять замер
                log.exception("ошибка обработки строки вывода %s", cmd[0])
        try:
            res.stderr = p.stderr.read() if p.stderr else ""
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _kill(p)
        res.returncode = p.returncode
    finally:
        done.set()
        _forget(p)
        if p.poll() is None:
            _kill(p)
        if out_file is not None:
            try:
                out_file.close()
            except OSError:
                pass
    res.stdout = "".join(lines)
    res.duration = time.monotonic() - t0
    return res


def kill_all() -> int:
    """Убить все ещё работающие дочерние процессы (при выходе/отмене)."""
    with _LOCK:
        procs = list(_RUNNING)
    for p in procs:
        _kill(p)
    return len(procs)


def running_count() -> int:
    with _LOCK:
        return sum(1 for p in _RUNNING if p.poll() is None)

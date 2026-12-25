"""Показатели Mac: процессор, память, накопитель, сеть, температура, энергия, программы.

Читает их отдельная маленькая программа (app/sensors). Этот модуль решает, КОГДА её спрашивать:
  * никто не смотрит — никто и не опрашивает, через 20 с программа датчиков завершается;
  * идёт тест сети — раз в 10 с и без списка программ, чтобы монитор не искажал замер;
  * включены числа в строке меню — читаются только они;
  * включена история в фоне — лёгкий набор раз в минуту.
«Смотрит» тот, кто прислал запрос недавно: окно, панель строки меню или подключённый телефон.
История живёт только в памяти: последний час подробно, последние сутки по минутам.
"""
from __future__ import annotations

import bisect
import json
import logging
import math
import os
import subprocess
import sys
import threading
import time
from array import array
from typing import Any, Callable, Dict, List, Optional, Tuple

log = logging.getLogger("netcheck.system")

METRICS = ("cpu", "gpu", "memory", "disk_read", "disk_write", "net_down", "net_up", "t_cpu", "t_gpu", "watts", "battery")
RANGES = (180, 3600, 86400)
# side: открыт раздел проверок, а рядом боковая панель с живыми числами; none: показатели не нужны вовсе
PAGES = ("overview", "cpu", "gpu", "memory", "disk", "network", "power", "temperature", "programs", "panel", "side", "none")
INTERVALS = (1, 2, 5)

BASE = ["cpu", "gpu", "memory", "disk", "network", "temp", "watts", "battery", "space", "tasks", "fans"]
LIGHT = ["cpu", "gpu", "memory", "disk", "network", "temp", "watts", "battery"]
PERF_PAGES = ("cpu", "gpu")
APP_PAGES = ("overview", "cpu", "gpu", "memory", "disk", "network", "programs", "panel")
TRAFFIC_PAGES = ("network", "programs")
DETAIL_PARTS = {"disk": ("smart", "volumes"), "network": ("link",), "power": ("health",)}
APP_KEY = {"overview": "cpu", "panel": "cpu", "cpu": "cpu", "gpu": "gpu", "memory": "memory", "disk": "disk", "network": "network"}
APP_COUNT = {"overview": 5, "panel": 4}
APP_LEAST = {"cpu": 0.1, "gpu": 0.1, "memory": 0, "disk": 1000, "network": 1000}

TEST_INTERVAL = 10.0       # пока идёт тест сети
BACKGROUND_INTERVAL = 60.0
STALE = 15.0               # после такой паузы скорости считаются заново
LINGER = 20.0              # сколько программа датчиков живёт без дела
MAX_WAIT = 12.0


class SensorError(Exception):
    pass


# ----------------------------------------------------------------------------- программа датчиков

class Helper:
    """Запрос и ответ — по одной строке JSON. Программа сама ничего не опрашивает и завершается вместе с нами."""

    timeout = 8.0

    def __init__(self, path: str):
        self.path = path
        self.proc: Optional[subprocess.Popen] = None
        self.hello: Dict[str, Any] = {}
        self._id = 0
        self._lock = threading.Lock()
        self._waiting: Dict[int, List[Any]] = {}

    def alive(self) -> bool:
        p = self.proc
        return p is not None and p.poll() is None

    def start(self) -> None:
        argv = [sys.executable, "-B", self.path] if self.path.endswith(".py") else [self.path]
        try:
            p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True, cwd="/")
        except OSError as e:
            raise SensorError("программа датчиков не запускается: %s" % (e.strerror or e))
        self.proc = p
        threading.Thread(target=self._read, args=(p,), name="sensors-out", daemon=True).start()
        threading.Thread(target=self._errors, args=(p,), name="sensors-err", daemon=True).start()
        self.hello = self.call("hello", timeout=20)

    def _read(self, p: subprocess.Popen) -> None:
        try:
            for line in p.stdout:                      # type: ignore[union-attr]
                try:
                    r = json.loads(line.decode("utf-8"))
                    slot = self._waiting.pop(r.get("id"), None)
                except (ValueError, AttributeError, TypeError):
                    continue
                if slot:
                    slot[1] = r
                    slot[0].set()
        except (OSError, ValueError):
            pass
        for rid in list(self._waiting):                # программа завершилась: никто больше не ответит
            slot = self._waiting.pop(rid, None)
            if slot:
                slot[0].set()

    @staticmethod
    def _errors(p: subprocess.Popen) -> None:
        try:
            for n, line in enumerate(p.stderr):        # type: ignore[arg-type]
                if n < 50:
                    log.info("датчики: %s", line.decode("utf-8", "replace").rstrip()[:300])
        except (OSError, ValueError):
            pass

    def call(self, op: str, timeout: Optional[float] = None, **args: Any) -> Dict[str, Any]:
        timeout = self.timeout if timeout is None else timeout
        slot: List[Any] = [threading.Event(), None]
        with self._lock:
            p = self.proc
            if p is None or p.poll() is not None:
                raise SensorError("программа датчиков завершилась")
            self._id += 1
            rid = self._id
            self._waiting[rid] = slot
            try:
                p.stdin.write((json.dumps(dict(args, id=rid, op=op)) + "\n").encode("utf-8"))   # type: ignore[union-attr]
                p.stdin.flush()                        # type: ignore[union-attr]
            except (OSError, ValueError):
                self._waiting.pop(rid, None)
                raise SensorError("программа датчиков завершилась")
        if not slot[0].wait(timeout):
            self._waiting.pop(rid, None)
            raise SensorError("программа датчиков не ответила за %d с" % timeout)
        r = slot[1]
        if not isinstance(r, dict):
            raise SensorError("программа датчиков завершилась")
        if not r.get("ok"):
            raise SensorError(str(r.get("error") or "ошибка датчиков"))
        data = r.get("data")
        return data if isinstance(data, dict) else {}

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.stdin.close()                            # type: ignore[union-attr]
        except (OSError, ValueError):
            pass
        try:
            p.wait(1.5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


# ----------------------------------------------------------------------------- история

class Timeline:
    """Время и ряд значений на каждый показатель. Нет замера — не число."""

    def __init__(self, span: float):
        self.span = span
        self.t = array("d")
        self.rows = {m: array("f") for m in METRICS}

    def append(self, t: float, values: Dict[str, float]) -> None:
        if self.t and t <= self.t[-1]:
            return
        self.t.append(t)
        for m in METRICS:
            self.rows[m].append(values.get(m, math.nan))
        old = bisect.bisect_left(self.t, t - self.span)
        if old > 256:                                  # пачками, чтобы не сдвигать массивы на каждом шаге
            del self.t[:old]
            for m in METRICS:
                del self.rows[m][:old]

    def cut(self, since: float) -> int:
        """Первая запись не раньше since и ещё одна перед ней: чтобы линия начиналась за левым краем графика."""
        return max(0, bisect.bisect_left(self.t, since) - 1)


class History:
    def __init__(self) -> None:
        self.fine = Timeline(3660.0)
        self.coarse = Timeline(86460.0)
        self._minute: Optional[int] = None
        self._sums: Dict[str, List[float]] = {}

    def append(self, t: float, values: Dict[str, float]) -> None:
        self.fine.append(t, values)
        minute = int(t // 60)
        if minute != self._minute:
            if self._minute is not None:
                self.coarse.append(self._minute * 60 + 30.0, {m: s / n for m, (s, n) in self._sums.items() if n})
            self._minute, self._sums = minute, {}
        for m, v in values.items():
            if v == v:
                a = self._sums.setdefault(m, [0.0, 0])
                a[0] += v
                a[1] += 1

    def read(self, span: float, metrics: List[str], now: float) -> Dict[str, Any]:
        line = self.coarse if span > 3600 else self.fine
        i = line.cut(now - span - 15)
        times = line.t[i:]
        step = span / 600.0 if span == 3600 and len(times) > 700 else 0   # час по секундам: 600 точек вместо 3600
        if not step:
            out: Dict[str, Any] = {"t": [round(v, 2) for v in times]}
            for m in metrics:
                out[m] = [None if v != v else round(v, 2) for v in line.rows[m][i:]]
            return out
        ends: List[int] = []                           # границы шагов привязаны ко времени: точки не «дышат» от запроса к запросу
        for k in range(1, len(times)):
            if times[k] // step != times[k - 1] // step:
                ends.append(k)
        ends.append(len(times))
        starts = [0] + ends[:-1]
        out = {"t": [round(sum(times[a:b]) / (b - a), 2) for a, b in zip(starts, ends)]}
        for m in metrics:
            row = line.rows[m][i:]
            vals = []
            for a, b in zip(starts, ends):
                good = [v for v in row[a:b] if v == v]
                vals.append(round(sum(good) / len(good), 2) if good else None)
            out[m] = vals
        return out

    def peak(self, metric: str, span: float, now: float) -> Optional[float]:
        line = self.coarse if span > 3600 else self.fine
        row = [v for v in line.rows[metric][line.cut(now - span):] if v == v]
        return round(max(row), 2) if row else None


# ----------------------------------------------------------------------------- вспомогательное

def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def counter_delta(new: int, old: int, exact: bool) -> int:
    """Прирост счётчика байтов. Меньше прежнего: интерфейс пересоздан или счётчик обрезан до 32 бит и пошёл по кругу."""
    if new >= old:
        return new - old
    if not exact and 3 << 30 < old < 1 << 32:
        return new + (1 << 32) - old
    return 0


def derive(s: Dict[str, Any]) -> Dict[str, Any]:
    """Досчитать доли: загрузка процессора целиком, занятая память, занятое место."""
    u, y = _num(s.get("cpu_user")), _num(s.get("cpu_system"))
    if u is not None and y is not None:
        s["cpu"] = round(u + y, 2)
    total = _num(s.get("mem_total"))
    parts = [_num(s.get(k)) for k in ("mem_app", "mem_wired", "mem_compressed")]
    if total and None not in parts:
        used = min(total, sum(parts))                  # type: ignore[arg-type]
        s["mem_used"] = used
        s["mem_free"] = max(0.0, total - used - (_num(s.get("mem_cached")) or 0))
        s["memory"] = round(100 * used / total, 2)
    dt, df = _num(s.get("disk_total")), _num(s.get("disk_free"))
    if dt and df is not None:
        s["disk_used"] = max(0.0, dt - df)
        s["disk"] = round(100 * s["disk_used"] / dt, 2)
    return s


def bundle_path(path: str) -> str:
    """Путь к самой программе (….app), а не к файлу внутри неё."""
    i = path.find(".app/")
    return path[:i + 4] if i >= 0 else path


# ----------------------------------------------------------------------------- опрос

class SensorHub:
    def __init__(self, path: Optional[str], settings: Callable[[], Dict[str, Any]], busy: Callable[[], bool],
                 quit_event: threading.Event):
        self.path = path if path and os.path.isfile(path) else None
        self.settings = settings
        self.busy = busy
        self.quit = quit_event
        self.helper = Helper(self.path) if self.path else None
        self.cond = threading.Condition()
        self.viewers: Dict[str, Tuple[str, float]] = {}
        self.history = History()
        self.seq = 0
        self.now: Dict[str, Any] = {}
        self.taken = 0.0                               # когда получен последний снимок (наши часы)
        self.watched = False                           # последний снимок сделан для зрителя, а не в фоне
        self.stale = 0                                 # снимки до этого номера устарели: зритель ждёт свежий
        self.apps: List[Dict[str, Any]] = []
        self.apps_seq = 0
        self.apps_rated = False
        self.apps_traffic = False
        self.details: Dict[str, Any] = {}
        self.hello: Dict[str, Any] = {}
        self.error: Optional[str] = None if self.path else "программа датчиков не собрана"
        self._links: Dict[str, List[int]] = {}
        self._links_t = 0.0
        self._total = [0, 0]
        self._wake = False
        self._slow_wake = False
        self._failures = 0
        self._retry_at = 0.0
        self._slept = False
        self._icons: Dict[str, Optional[str]] = {}
        self._threads: List[threading.Thread] = []

    # ------------------------------------------------------------------ зрители
    def _alive_viewers(self) -> List[str]:
        now = time.monotonic()
        for k in [k for k, (_, until) in self.viewers.items() if until < now]:
            del self.viewers[k]
        return [page for page, _ in self.viewers.values()]

    def interval(self) -> float:
        try:
            v = float(self.settings().get("sys_interval") or 2)
        except (TypeError, ValueError):
            v = 2.0
        return v if v in INTERVALS else 2.0

    def _lease(self, viewer: str, page: str, hold: float) -> None:
        first = not [p for p in self._alive_viewers() if p != "none"]
        old = self.viewers.get(viewer)
        self.viewers[viewer] = (page, time.monotonic() + hold)
        if len(self.viewers) > 40:                     # защита от бесконечного числа «зрителей»
            del self.viewers[min(self.viewers, key=lambda k: self.viewers[k][1])]
        if first and page != "none":
            if time.monotonic() - self.taken > STALE or not self.watched:
                self.stale = self.seq
            self._wake = True
        if page in PERF_PAGES and (old is None or old[0] not in PERF_PAGES):
            self._wake = True                          # частоты читаются только здесь: не ждать очередного замера
        if first or old is None or old[0] != page:
            self._slow_wake = True
            self.cond.notify_all()

    def release(self, viewer: str) -> None:
        """Зритель ушёл: окно свернули, закрыли или перекрыли другим."""
        with self.cond:
            if self.viewers.pop(viewer, None):
                self.cond.notify_all()

    def poke(self) -> None:
        """Сменились настройки."""
        with self.cond:
            self._wake = self._slow_wake = True
            self.cond.notify_all()

    def view(self, viewer: str, page: str, since: int, wait: float, apps_since: int = -1, opened: Optional[List[int]] = None) -> Dict[str, Any]:
        """Снимок новее since. Ждёт его не дольше wait секунд, сам запрос означает «я смотрю»."""
        page = page if page in PAGES else "overview"
        wait = max(0.0, min(MAX_WAIT, wait))
        started = time.monotonic()
        hold = self.interval() * 2 + 3
        with self.cond:
            self._lease(viewer, page, wait + hold)
            while self.helper is not None and self.seq <= max(since, self.stale) and not self.quit.is_set():
                # Датчики не отвечают: ответить быстрее, чтобы страница показала причину, но не сразу, чтобы не частила.
                left = started + (min(wait, 2.0) if self.error else wait) - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            if viewer in self.viewers:                 # за время ожидания зритель мог уйти
                self._lease(viewer, page, hold)
            return self._public(page, since, apps_since, opened or [])

    def _public(self, page: str, since: int, apps_since: int, opened: List[int]) -> Dict[str, Any]:
        fresh = self.seq > self.stale
        out: Dict[str, Any] = {"seq": self.seq if fresh else 0, "ready": fresh and "cpu" in self.now, "available": self.helper is not None,
                               "error": self.error, "interval": self.interval(), "testing": self.busy(), "mac": self.hello}
        if fresh and self.seq > since:
            out["now"] = self.now
            out["age"] = round(time.monotonic() - self.taken, 3)
            if page == "gpu":
                out["gpu_peak"] = self.history.peak("gpu", 3600, self.now.get("t") or 0)
        parts = DETAIL_PARTS.get(page)
        if parts:
            out["details"] = {k: self.details[k] for k in parts if k in self.details}
        if page in APP_PAGES:
            out["apps_seq"] = self.apps_seq
            out["rated"] = self.apps_rated
            if self.apps_seq != apps_since:
                out["apps"] = self._apps_for(page, opened)
                out["apps_total"] = len(self.apps)
        return out

    def _apps_for(self, page: str, opened: List[int]) -> List[Dict[str, Any]]:
        def short(a: Dict[str, Any], members: bool) -> Dict[str, Any]:
            b = {k: a.get(k) for k in ("id", "name", "note", "path", "cpu", "memory", "gpu", "disk", "network")}
            m = a.get("members") or []
            b["count"] = len(m)
            if members:
                b["members"] = m
            return b
        if page == "programs":
            out = []
            for a in self.apps:
                b = short(a, a.get("id") in opened)
                names = {str(m.get("name")) for m in a.get("members") or []} - {a.get("name")}
                if names:
                    b["inside"] = " ".join(sorted(names))[:400]
                out.append(b)
            return out
        key = APP_KEY[page]
        ready = self.apps_rated if key in ("cpu", "gpu", "disk") else self.apps_traffic if key == "network" else bool(self.apps)
        if not ready:
            return []
        rows = [a for a in self.apps if (_num(a.get(key)) or 0) > APP_LEAST[key]]
        rows.sort(key=lambda a: (-(_num(a.get(key)) or 0), a.get("id") or 0))
        return [short(a, False) for a in rows[:APP_COUNT.get(page, 8)]]

    def read_history(self, span: float, metrics: List[str]) -> Dict[str, Any]:
        with self.cond:
            now = (self.now.get("t") or 0) + (time.monotonic() - self.taken if self.now else 0)
            return self.history.read(span, [m for m in metrics if m in METRICS], now)

    # ------------------------------------------------------------------ когда и что читать
    def _plan(self) -> Optional[Tuple[List[str], float, bool]]:
        """→ (что читать, как часто, смотрит ли кто-то) или None: читать незачем."""
        pages = [p for p in self._alive_viewers() if p != "none"]
        busy = self.busy()
        if pages:
            groups = BASE + (["perf"] if not busy and any(p in PERF_PAGES for p in pages) else [])
            return groups, TEST_INTERVAL if busy else self.interval(), True
        if "menubar" in self.viewers:
            groups = menubar_groups(self.settings())
            if groups:
                return groups, self.menubar_every(), False
        if self.settings().get("sys_background"):
            return LIGHT, BACKGROUND_INTERVAL, False
        return None

    def menubar_every(self) -> float:
        """Как часто читаются числа строки меню."""
        return TEST_INTERVAL if self.busy() else max(2.0, self.interval())

    def menubar(self) -> List[List[str]]:
        """Числа для строки меню. Запрос продлевает опрос; если строка меню не спрашивает, датчики молчат."""
        s = self.settings()
        if self.helper is None or not menubar_groups(s):
            return []
        with self.cond:
            new = "menubar" not in self.viewers
            self.viewers["menubar"] = ("none", time.monotonic() + self.menubar_every() * 3 + 2)
            if new:
                self._wake = True
                self.cond.notify_all()
            now = self.now if time.monotonic() - self.taken < BACKGROUND_INTERVAL + STALE else {}
            return menubar_items(s, now)

    def start(self) -> None:
        if self.helper is None:
            return
        for target, name in ((self._loop, "sensors"), (self._slow_loop, "sensors-slow")):
            th = threading.Thread(target=target, name=name, daemon=True)
            th.start()
            self._threads.append(th)

    def stop(self) -> None:
        with self.cond:
            self.cond.notify_all()
        if self.helper is not None:
            self.helper.stop()

    def _loop(self) -> None:
        idle_since = time.monotonic()
        while not self.quit.is_set():
            with self.cond:
                plan = self._plan()
                self._wake = False
                if plan is None:
                    alive = self.helper.alive()        # type: ignore[union-attr]
                    left = idle_since + LINGER - time.monotonic()
                    if not alive or left > 0:
                        self.cond.wait(max(0.05, left) if alive else 30.0)
                        continue
            if plan is None:
                self.helper.stop()                     # type: ignore[union-attr]
                continue
            started = time.monotonic()
            if started < self._retry_at:
                self._pause(started, self._retry_at - started)
                continue
            try:
                self._measure(plan)
            except SensorError as e:
                self._failed(e)
            idle_since = time.monotonic()
            self._pause(started, plan[1], testing=plan[1] == TEST_INTERVAL)

    def _pause(self, started: float, seconds: float, testing: bool = False) -> None:
        """Подождать следующего замера. Новый зритель, новые настройки и конец теста прерывают ожидание."""
        end = started + seconds
        with self.cond:
            while not self._wake and not self.quit.is_set():
                left = end - time.monotonic()
                if left <= 0 or testing and not self.busy():
                    return
                self.cond.wait(min(left, 1.0) if testing else left)

    def _failed(self, e: Exception) -> None:
        self._failures += 1
        log.warning("датчики: %s", e)
        self.helper.stop()                             # type: ignore[union-attr]
        with self.cond:
            self._retry_at = time.monotonic() + min(60.0, 2.0 ** self._failures)
            self.error = str(e)
            self.cond.notify_all()

    def _measure(self, plan: Tuple[List[str], float, bool]) -> None:
        groups, every, watched = plan
        helper = self.helper
        assert helper is not None
        if not helper.alive():
            helper.start()
            self.hello = helper.hello
            self.taken = 0.0
        pause = time.monotonic() - self.taken
        # Свежая точка отсчёта нужна в начале и после паузы: иначе вышло бы среднее за всю паузу.
        if not self.taken or pause > max(STALE, every * 1.5) or (watched and not self.watched):
            helper.call("reset")
            self._take(helper.call("sample", groups=groups, watched=watched), every, publish=False)
            if self.quit.wait(0.6):
                return
        elif pause < 0.5:
            if self.quit.wait(0.5):
                return
        if not self._take(helper.call("sample", groups=groups, watched=watched), every, watched=watched) and not self.quit.wait(0.6):
            self._take(helper.call("sample", groups=groups, watched=watched), every, watched=watched)

    def _take(self, s: Dict[str, Any], every: float, publish: bool = True, watched: bool = False) -> bool:
        t = _num(s.get("t"))
        if t is None:
            raise SensorError("программа датчиков прислала снимок без времени")
        # Часы датчиков идут и во сне, наши стоят. Mac спал: скорости в этом снимке размазаны по всему сну.
        slept = self.now and publish and t - (self.now.get("t") or t) > time.monotonic() - self.taken + 5
        self._network(s, every)
        derive(s)
        if not publish:
            return False
        if slept and not self._slept:
            self._slept = True
            return False
        self._slept = False
        values = {m: v for m, v in ((m, _num(s.get(m))) for m in METRICS if m != "battery") if v is not None}
        b = s.get("battery")
        if isinstance(b, dict) and _num(b.get("percent")) is not None:
            values["battery"] = float(b["percent"])
        with self.cond:
            self.now = s
            self.taken = time.monotonic()
            self.watched = watched
            self.seq += 1
            self.error = None
            self._failures = 0
            self.history.append(t, values)
            self.cond.notify_all()
        return True

    def _network(self, s: Dict[str, Any], every: float) -> None:
        links, at, exact = s.pop("links", None), _num(s.pop("links_t", None)), bool(s.pop("links_exact", False))
        if not isinstance(links, dict) or at is None:
            return
        down = up = 0
        for name, v in links.items():
            old = self._links.get(name)
            if old:
                down += counter_delta(int(v[0]), old[0], exact)
                up += counter_delta(int(v[1]), old[1], exact)
        elapsed = at - self._links_t
        if self._links and 0.2 < elapsed <= max(20.0, every * 1.5):
            s["net_down"], s["net_up"] = round(down / elapsed, 1), round(up / elapsed, 1)
        self._total[0] += down
        self._total[1] += up
        s["net_total_down"], s["net_total_up"] = self._total
        self._links = {k: [int(v[0]), int(v[1])] for k, v in links.items()}
        self._links_t = at

    # ------------------------------------------------------------------ программы и редкие сведения
    def _slow_wants(self) -> Optional[Tuple[List[str], bool, bool]]:
        pages = [p for p in self._alive_viewers() if p != "none"]
        if not pages or self.busy() or not self.helper.alive():        # type: ignore[union-attr]
            return None
        parts = [x for p in pages for x in DETAIL_PARTS.get(p, ())]
        apps = any(p in APP_PAGES for p in pages)
        return (parts, apps, any(p in TRAFFIC_PAGES for p in pages)) if parts or apps else None

    def _slow_loop(self) -> None:
        attempt, before = 0, None
        while not self.quit.is_set():
            with self.cond:
                want = self._slow_wants()
                self._slow_wake = False
                if want is None:
                    before = None
                    self.cond.wait(2.0 if self.viewers else 30.0)
                    continue
            parts, apps, traffic = want
            if before != (apps, traffic):              # просят другое: снова нужны два замера подряд
                attempt, before = 0, (apps, traffic)
            started = time.monotonic()
            pause = max(3.0, self.interval())
            try:
                if parts:
                    d = self.helper.call("details", timeout=20, parts=parts)          # type: ignore[union-attr]
                    with self.cond:
                        self.details.update(d)
                if apps:
                    r = self.helper.call("apps", timeout=15, network=traffic)          # type: ignore[union-attr]
                    attempt += 1
                    with self.cond:
                        if isinstance(r.get("apps"), list):
                            self.apps = r["apps"]
                            self.apps_rated = bool(r.get("rated"))
                            self.apps_traffic = any(a.get("network") is not None for a in self.apps)
                            self.apps_seq += 1
                    # Первый замер даёт память, второй через секунду даёт скорости. Не вышло и после четырёх: дальше без спешки.
                    if not r.get("complete") and attempt <= 4:
                        pause = 1.0
            except SensorError as e:
                log.info("датчики, программы: %s", e)
                pause = 5.0
            end = started + pause
            with self.cond:
                while not self._slow_wake and not self.quit.is_set():
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    self.cond.wait(left)

    def _app(self, pid: Any) -> Optional[Dict[str, Any]]:
        with self.cond:
            return next((a for a in self.apps if a.get("id") == pid), None)

    def icons(self, ids: List[Any]) -> Dict[str, Optional[str]]:
        """Значки программ из последнего списка: номер → картинка (data:) или None."""
        out: Dict[str, Optional[str]] = {}
        for pid in ids[:80]:
            a = self._app(pid)
            if a is None or self.helper is None:
                continue
            key = bundle_path(str(a.get("path") or ""))
            if key not in self._icons:
                try:
                    png = self.helper.call("icon", timeout=5, pid=pid, path=str(a.get("path") or "")).get("png")
                except SensorError:
                    break
                if len(self._icons) > 600:
                    self._icons.clear()
                self._icons[key] = "data:image/png;base64," + png if isinstance(png, str) else None
            out[str(pid)] = self._icons[key]
        return out

    def app_bundle(self, pid: Any) -> Optional[str]:
        a = self._app(pid)
        return bundle_path(str(a.get("path") or "")) if a else None


# ----------------------------------------------------------------------------- строка меню

MENUBAR = (  # настройка, подпись, что читать, показатель
    ("mb_cpu", "ЦП", "cpu", "cpu"), ("mb_gpu", "ГП", "gpu", "gpu"), ("mb_memory", "ОЗУ", "memory", "memory"),
    ("mb_temp", "ЧИП", "temp", "t_cpu"), ("mb_power", "ВТ", "watts", "watts"), ("mb_network", "", "network", ""))


def menubar_groups(settings: Dict[str, Any]) -> List[str]:
    return [group for key, _, group, _ in MENUBAR if settings.get(key)]


def fmt_number(v: float, digits: int) -> str:
    return ("%.*f" % (digits, v)).replace(".", ",")


def fmt_rate(v: Optional[float]) -> str:
    """Как в интерфейсе: по 1000, ниже килобайта — ноль."""
    if v is None:
        return "—"
    if v < 1000:
        return "0 кБ/с"
    for unit, size in (("ГБ", 1e9), ("МБ", 1e6), ("кБ", 1e3)):
        if v >= size:
            x = v / size
            return fmt_number(x, 1 if unit != "кБ" and x < 100 else 0) + " " + unit + "/с"
    return "0 кБ/с"


def menubar_items(settings: Dict[str, Any], now: Dict[str, Any]) -> List[List[str]]:
    out: List[List[str]] = []
    for key, title, _, metric in MENUBAR:
        if not settings.get(key):
            continue
        if key == "mb_network":
            out.append(["↑ " + fmt_rate(_num(now.get("net_up"))), "↓ " + fmt_rate(_num(now.get("net_down")))])
            continue
        v = _num(now.get(metric))
        out.append([title, "—" if v is None else "%d" % round(v) + {"mb_temp": "°", "mb_power": ""}.get(key, "%")])
    return out

"""Фоновый мониторинг пинга — пока NetPulse открыт (в окне или только в строке меню).

Раз в минуту (настройка monitor_interval) короткий замер до роутера, 1.1.1.1 и «ваших» игровых серверов:
любимые регионы ★, а если их нет — три лучших по последнему тесту. Каждый замер — строка в
monitor/ГГГГ-ММ-ДД.jsonl (хранятся последние 30 дней с записями). Во время теста мониторинг молчит, чтобы не мешать замерам.

Тревога: пинг вырос в 1,8 раза и минимум на 25 мс относительно обычного (медиана последних замеров),
потери ≥ 10% или сервер перестал отвечать → уведомление macOS (не чаще раза в 15 минут на цель).
Чтобы не пугать зря: один потерянный пакет из шести — это уже «17%», поэтому при потерях цель сразу
перепроверяется (всего до 20 пакетов) и тревога нужна минимум на 2 потерянных; первый замер после сна Mac или смены сети
тревог не даёт; если пропало всё сразу — одно уведомление, а не восемь.
"""
from __future__ import annotations

import collections
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from . import APP_NAME, history, netinfo, paths, probes, targets
from .stats import median, summarize

log = logging.getLogger("netcheck.monitor")
KEEP_DAYS = 30       # столько дней с записями. Считаются файлы, а не даты: перенесённое из NetCheck не пропадёт
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.jsonl$")
ALERTS = "alerts.jsonl"     # скачки и обрывы: список в «Мониторе» не должен пропадать после перезапуска
COOLDOWN = 900.0
COUNT = 6          # пакетов в обычном замере
NAP = 5.0          # часы ушли вперёд больше, чем шёл сам замер: Mac спал
LONGEST = 120.0    # дольше обычный замер не длится
RECHECK = 14       # ещё столько, если были потери


def lossy(loss: Optional[float], sent: Optional[int] = None) -> bool:
    """Потери, о которых стоит говорить: от 10% и минимум 2 пакета. В старых записях числа пакетов нет — там было 6."""
    if not isinstance(loss, (int, float)) or loss < 10:
        return False
    return loss * (sent or COUNT) / 100.0 > 1.5


def _number(v: Any) -> Optional[float]:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def spike(ms: Optional[float], usual: Optional[float]) -> bool:
    """Пинг заметно выше обычного: в 1,8 раза и хотя бы на 25 мс."""
    return ms is not None and usual is not None and ms > usual * 1.8 and ms - usual > 25


class _Stop:
    """Прервать фоновый замер, если приложение закрывается или стартовал тест (для probes это обычный Event)."""

    def __init__(self, *checks: Callable[[], bool]):
        self.checks = checks

    def is_set(self) -> bool:
        return any(c() for c in self.checks)

    def wait(self, timeout: float = 0.0) -> bool:
        end = time.monotonic() + timeout
        while not self.is_set():
            left = end - time.monotonic()
            if left <= 0:
                return False
            time.sleep(min(0.1, left))
        return True


def monitor_dir() -> str:
    d = os.path.join(paths.data_dir(), "monitor")
    os.makedirs(d, exist_ok=True)
    return d


def load_alerts(limit: int = 50) -> List[Dict[str, Any]]:
    """Скачки и обрывы за последние KEEP_DAYS дней, новые первыми. Файл заодно укорачивается, если разросся."""
    path, since, rows, total = os.path.join(monitor_dir(), ALERTS), time.time() - KEEP_DAYS * 86400, [], 0
    try:
        with open(path, encoding="utf-8", errors="replace") as f:       # оборванная строка не должна прятать остальные
            for line in f:
                total += 1
                try:
                    r = json.loads(line)
                    if float(r["t"]) >= since:
                        rows.append({"t": int(r["t"]), "key": str(r["key"]), "text": str(r["text"])})
                except (ValueError, KeyError, TypeError, OverflowError):
                    continue
        if total > 2000:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows[-1000:]))
            os.replace(path + ".tmp", path)
    except OSError:
        pass
    return rows[::-1][:limit]


def notify(title: str, text: str) -> None:
    """Уведомление macOS. Текст передаётся аргументом osascript, а не вклеивается в скрипт — без инъекций."""
    if sys.platform != "darwin":
        return
    try:
        subprocess.Popen(["/usr/bin/osascript", "-e", "on run argv", "-e",
                          "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run",
                          title[:120], text[:240]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.debug("уведомление: %s", e)


def load_samples(since: float, until: Optional[float] = None) -> List[Dict[str, Any]]:
    """Все записи журнала мониторинга за период (без усреднения): {"t", "k", "ms", "loss", "m", "l"}."""
    until = time.time() if until is None else until
    out: List[Dict[str, Any]] = []
    day = since - 86400
    names = set()
    while day <= until + 86400:
        names.add(time.strftime("%Y-%m-%d", time.localtime(day)))
        day += 86400
    for name in sorted(names):
        try:
            f = open(os.path.join(monitor_dir(), name + ".jsonl"), encoding="utf-8", errors="replace")
        except OSError:
            continue
        with f:
            for line in f:
                try:
                    r = json.loads(line)
                    t = float(r["t"])
                    if not isinstance(r.get("k"), str):
                        continue
                except (ValueError, KeyError, TypeError):
                    continue
                if since <= t <= until:
                    ms = r.get("ms")
                    loss = r.get("loss")
                    n = r.get("n")
                    out.append({"t": t, "k": r["k"], "ms": ms if isinstance(ms, (int, float)) else None,
                                "loss": loss if isinstance(loss, (int, float)) else None, "l": r.get("l"),
                                "n": n if isinstance(n, int) else None})
    out.sort(key=lambda r: r["t"])
    return out


class Monitor:
    def __init__(self, busy: Callable[[], bool], quit_event: threading.Event):
        self.busy = busy
        self.quit = quit_event
        self.lock = threading.Lock()
        self.last: Dict[str, Dict[str, Any]] = {}
        self.labels: Dict[str, str] = {}
        self.hist: Dict[str, collections.deque] = {}
        self.alerts: collections.deque = collections.deque(maxlen=50)
        self.cool: Dict[str, float] = {}
        self.outage = False                 # об этом обрыве уже сказали: повторять каждые 15 минут незачем
        self.trouble: Optional[str] = None  # почему замеры не записываются
        self._targets: Optional[List[Dict[str, Any]]] = None
        self._targets_t = 0.0
        self._gw: Optional[str] = None      # роутер, для которого собраны цели
        self._pruned = 0.0
        self.last_tick = 0.0
        self.wake = threading.Event()
        self.thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ цели
    def invalidate(self) -> None:
        self._targets = None
        self.wake.set()

    def targets(self, settings: Dict[str, Any]) -> List[Dict[str, Any]]:
        cached = self._targets
        if cached is not None and time.time() - self._targets_t < 1800:
            return cached
        out: List[Dict[str, Any]] = []
        gw = (netinfo.default_route() or {}).get("gateway")
        self._gw = gw
        if gw:
            out.append({"key": "base:gateway", "label": "Роутер", "method": "icmp", "host": gw})
        out.append({"key": "base:1.1.1.1", "label": "Интернет (1.1.1.1)", "method": "icmp", "host": "1.1.1.1"})
        keys = list(settings.get("favorites") or [])[:6]
        auto = not keys
        if auto:  # нет любимых — три лучших региона по последнему тесту пинга
            for item in history.list_results(30):
                g = item.get("games") or {}
                if g:
                    keys = [k for k, v in sorted(g.items(), key=lambda kv: kv[1]) if v is not None]
                    break
        if keys:
            try:
                cat = targets.expand_dynamic(targets.load_catalog(), allow_network=False)
                plan = targets.build_plan(cat, dict(settings, selection=keys, only_favorites=False))
                order = {k: i for i, k in enumerate(keys)}
                specs: List[tuple] = []
                for g in plan["games"]:
                    if auto and g.get("category") == "cloud":
                        continue   # облако — ориентир, а не игра
                    for r in g["regions"]:
                        v = r["variants"][0] if r["variants"] else None
                        if v and v["tasks"]:
                            spec = dict(plan["tasks"][v["tasks"][0]])
                            spec["label"] = "%s · %s" % (g["name"], r["name"])
                            spec["key"] = r["key"]
                            specs.append((order.get(r["key"], 999), spec))
                specs.sort(key=lambda x: x[0])
                out += [s for _, s in specs[:3 if auto else 6]]
            except Exception as e:  # каталог/сеть — мониторим хотя бы роутер и интернет
                log.warning("цели мониторинга: %s", e)
        self._targets, self._targets_t = out, time.time()
        with self.lock:
            self.labels.update({t["key"]: t["label"] for t in out})
        return out

    # ------------------------------------------------------------------ замер
    def _network_changed(self) -> bool:
        """Другой Wi-Fi/кабель → другой роутер: прежние цели и «обычный» пинг больше не годятся.
        Сюда же — роутер, которого не было при запуске: Mac включился раньше, чем поднялся Wi-Fi."""
        if self._targets is None:
            return False
        gw = (netinfo.default_route() or {}).get("gateway")
        if not gw or gw == self._gw:
            return False
        log.info("сеть сменилась: роутер %s → %s", self._gw or "не было", gw)
        self._targets = None
        self.hist.clear()
        return True

    def tick(self, settings: Dict[str, Any], quiet: bool = False, waking: bool = False) -> bool:
        """Один замер всех целей. → False, если записывать нечего: шёл тест, Mac уснул или (waking) сеть ещё не поднялась."""
        quiet = self._network_changed() or quiet
        specs = self.targets(settings)
        if not specs:
            return False
        wall, mono = time.time(), time.monotonic()
        stop = _Stop(self.quit.is_set, self.busy)

        def one(spec):
            r = probes.run_probe(spec, count=COUNT, interval=0.2, cancel=stop)
            st = r.get("stats") or {}
            if st.get("loss") and not stop.is_set():   # что-то потерялось — перепроверяем, прежде чем верить
                r2 = probes.run_probe(spec, count=RECHECK, interval=0.2, cancel=stop)
                both = list(r.get("samples") or []) + list(r2.get("samples") or [])
                if both:
                    r = dict(r, stats=summarize(both))
            return spec, r
        with ThreadPoolExecutor(max_workers=min(6, len(specs))) as ex:
            results = list(ex.map(one, specs))
        if self.busy() or self.quit.is_set():
            return False  # за время замера стартовал тест — канал под нагрузкой, такие числа исказят график и дадут ложную тревогу
        now, spent = time.time(), time.monotonic() - mono
        if now - wall - spent > NAP or spent > LONGEST:
            log.info("замер прерван сном Mac: не записываю")
            return False
        alive = sum(1 for _, r in results if ((r.get("stats") or {}).get("median")) is not None)
        if waking and not alive:
            return False
        lines = []
        msgs: List[tuple] = []
        for spec, r in results:
            st = r.get("stats") or {}
            ms = st.get("median")
            loss = st.get("loss")
            rec = {"t": round(now), "k": spec["key"], "ms": round(ms, 1) if ms is not None else None,
                   "loss": loss, "n": st.get("sent") or 0, "m": spec["method"], "l": spec["label"]}
            lines.append(json.dumps(rec, ensure_ascii=False))
            with self.lock:
                self.last[spec["key"]] = dict(rec, label=spec["label"])
            msg = self._check(spec["key"], spec["label"], ms, loss, st.get("sent") or 0)
            if msg and not quiet and settings.get("monitor_alerts", True):
                msgs.append((spec["key"], msg, ms is None))
        keys = {s["key"] for s in specs}
        with self.lock:                     # регион больше не измеряется: его последнее число не должно застыть в строке меню
            self.last = {k: v for k, v in self.last.items() if k in keys}
        self._alert(msgs, len(results), alive)
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        try:
            with open(os.path.join(monitor_dir(), day + ".jsonl"), "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            self.trouble = None
        except OSError as e:
            log.warning("журнал мониторинга: %s", e)
            self.trouble = paths.problem(e)
        self.last_tick = now
        return True

    def _check(self, key: str, label: str, ms: Optional[float], loss: Optional[float], sent: int) -> Optional[str]:
        """Сравнивает замер с обычным пингом цели. → текст тревоги или None."""
        h = self.hist.setdefault(key, collections.deque(maxlen=60))
        base = median(list(h)) if len(h) >= 10 else None
        msg = None
        if ms is None and base is not None:
            msg = "%s не отвечает (обычно %d мс)" % (label, round(base))
        elif spike(ms, base):
            msg = "%s: пинг %d мс — обычно %d мс" % (label, round(ms or 0), round(base or 0))
        elif lossy(loss, sent):
            msg = "%s: потери %d%%" % (label, round(loss or 0))
        if ms is not None:
            h.append(ms)
        return msg

    def _outage_text(self) -> str:
        """Где обрыв. Про провайдера говорим, только если роутер действительно ответил."""
        if not (netinfo.default_route() or {}).get("gateway"):
            return "Нет связи: Mac не подключён к сети"
        with self.lock:
            router = self.last.get("base:gateway")
        if router is None:
            return "Интернет пропал"
        return "Нет связи: не отвечают ни роутер, ни интернет" if router.get("ms") is None else "Интернет пропал, роутер отвечает — похоже, дело в провайдере"

    def _alert(self, msgs: List[tuple], total: int, alive: Optional[int] = None) -> None:
        now = time.time()
        if alive is None:
            alive = total - sum(1 for m in msgs if m[2])
        everything = total >= 2 and alive <= 1 and total - alive >= 2   # молчат все (кроме, может быть, роутера)
        if not everything:
            self.outage = False
        elif self.outage:
            return
        fresh = [m for m in msgs if now - self.cool.get(m[0], 0) > COOLDOWN]
        if not fresh:
            return
        for key, _, _ in fresh:
            self.cool[key] = now
        down = [m for m in fresh if m[2]]
        if everything:                                  # это одно событие
            self.outage = True
            texts = [("base:1.1.1.1", self._outage_text())]
        else:
            texts = [(k, t) for k, t, _ in fresh]
        rows = [{"t": round(now), "key": key, "text": text} for key, text in texts]
        with self.lock:
            self.alerts.extendleft(rows)
        try:
            with open(os.path.join(monitor_dir(), ALERTS), "a", encoding="utf-8") as f:
                f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        except OSError as e:
            log.warning("список скачков: %s", e)
        for _, text in texts:
            log.warning("мониторинг: %s", text)
        extra = " и ещё %d" % (len(texts) - 1) if len(texts) > 1 else ""
        notify(APP_NAME + ": " + ("нет связи" if len(texts) == 1 and len(down) > 1 else "связь ухудшилась"), texts[0][1] + extra)

    # ------------------------------------------------------------------ поток
    def start(self) -> None:
        old = load_alerts()
        with self.lock:
            self.alerts.extend(old)
        self.thread = threading.Thread(target=self._loop, name="monitor", daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        self._prune()
        if self.quit.wait(20):
            return
        woke = time.time()
        while not self.quit.is_set():
            if time.time() - self._pruned > 86400:   # NetPulse может неделями жить в строке меню
                self._prune()
            s = history.load_settings()
            interval = max(30, min(600, int(s.get("monitor_interval") or 60)))
            slept = time.time() - woke > interval + 60   # ждали дольше, чем просили: Mac спал
            if s.get("monitor_enabled", True) and not self.busy():
                try:
                    if slept:                     # Wi-Fi после сна поднимается от нескольких секунд до минуты
                        for _ in range(6):
                            if self.quit.wait(10):
                                return
                            if self.tick(s, quiet=True, waking=True) or self.busy():
                                break
                        else:
                            self.tick(s, quiet=True)
                    else:
                        self.tick(s)
                except Exception:
                    log.exception("мониторинг")
            woke = time.time()
            if self.quit.wait(0) or self.wake.wait(interval):
                if self.quit.is_set():
                    return
            self.wake.clear()                     # просьба, пришедшая во время замера, не теряется

    def _prune(self) -> None:
        self._pruned = time.time()
        try:
            days = sorted(name for name in os.listdir(monitor_dir()) if _DAY_RE.match(name))
            for name in days[:-KEEP_DAYS]:
                os.remove(os.path.join(monitor_dir(), name))
        except OSError:
            pass

    # ------------------------------------------------------------------ данные для интерфейса
    def read(self, hours: float = 24) -> Dict[str, Any]:
        hours = max(1.0, min(24 * KEEP_DAYS, float(hours)))
        since = time.time() - hours * 3600
        series: Dict[str, List[List[Any]]] = {}
        file_labels: Dict[str, str] = {}
        file_last: Dict[str, Dict[str, Any]] = {}
        hourly: Dict[str, List[List[float]]] = {}   # по часам суток за 7 дней: [сумма, n]
        week = time.time() - 7 * 86400
        days = sorted({time.strftime("%Y-%m-%d", time.localtime(t))
                       for t in (week + i * 86400 for i in range(8))} |
                      {time.strftime("%Y-%m-%d", time.localtime(since + i * 86400)) for i in range(int(hours // 24) + 2)})
        for day in days:
            try:
                f = open(os.path.join(monitor_dir(), day + ".jsonl"), encoding="utf-8", errors="replace")
            except OSError:
                continue
            with f:
                for line in f:
                    try:
                        r = json.loads(line)
                        t, k, v, lost = float(r["t"]), str(r["k"]), _number(r.get("ms")), _number(r.get("loss"))
                        if not t < 1e11:
                            continue
                    except (ValueError, KeyError, TypeError):
                        continue
                    if r.get("l"):
                        file_labels[k] = str(r["l"])
                    if t >= since:
                        series.setdefault(k, []).append([int(t), v, lost])
                    if t >= file_last.get(k, {}).get("t", 0):
                        file_last[k] = {"t": int(t), "ms": v, "loss": lost, "label": r.get("l")}
                    if t >= week and v is not None:
                        hb = hourly.setdefault(k, [[0.0, 0] for _ in range(24)])
                        hb[time.localtime(t).tm_hour][0] += v
                        hb[time.localtime(t).tm_hour][1] += 1
        if hours > 30:  # длинный период — средние по 5 минут, чтобы не гонять тысячи точек
            for k, pts in series.items():
                buckets: Dict[int, List[Any]] = {}
                for t, v, loss in pts:
                    b = buckets.setdefault(t // 300 * 300, [[], []])
                    if v is not None:
                        b[0].append(v)
                    if loss is not None:
                        b[1].append(loss)
                series[k] = [[t, round(sum(b[0]) / len(b[0]), 1) if b[0] else None,
                              round(sum(b[1]) / len(b[1]), 1) if b[1] else None] for t, b in sorted(buckets.items())]
        with self.lock:
            labels = dict(file_labels)
            labels.update(self.labels)
            last = {k: dict(v) for k, v in self.last.items()}
            if not last:                 # после перезапуска — последний замер из журнала
                newest = max([v["t"] for v in file_last.values()], default=0)
                last = {k: v for k, v in file_last.items() if v["t"] >= newest - 5}
            alerts = list(self.alerts)
        labels.setdefault("base:gateway", "Роутер")
        labels.setdefault("base:1.1.1.1", "Интернет (1.1.1.1)")
        s = history.load_settings()
        return {"series": series, "labels": labels, "last": last, "alerts": alerts,
                "hourly": {k: [round(a / n, 1) if n else None for a, n in hb] for k, hb in hourly.items()},
                "enabled": bool(s.get("monitor_enabled", True)), "interval": s.get("monitor_interval") or 60, "trouble": self.trouble,
                "last_tick": round(self.last_tick or max([v.get("t", 0) for v in file_last.values()], default=0)), "hours": hours}

    def now(self) -> Dict[str, Any]:
        """Коротко для строки меню и обзора: пинг, последний замер каждой цели, был ли недавно скачок (alert)."""
        s = history.load_settings()
        with self.lock:
            last = {k: dict(v) for k, v in self.last.items()}
            alert = bool(self.alerts) and time.time() - self.alerts[0]["t"] < 600
            usual = {k: median(list(h)) for k, h in self.hist.items() if len(h) >= 10}
        games = [v for k, v in last.items() if not k.startswith("base:") and v.get("ms") is not None]
        main = min(games, key=lambda v: v["ms"]) if games else last.get("base:1.1.1.1")
        if not s.get("monitor_enabled", True):
            title = "выкл"
        elif main and main.get("ms") is not None:
            title = "%d мс" % round(main["ms"])
        else:
            title = "—"
        rows = []
        for k, v in sorted(last.items(), key=lambda kv: (not kv[0].startswith("base:"), kv[0] != "base:gateway", kv[0])):
            ms, loss = v.get("ms"), v.get("loss")
            how = "none" if ms is None else "loss" if lossy(loss, v.get("n")) else "high" if spike(ms, usual.get(k)) else "ok"
            rows.append({"key": k, "label": v.get("label") or k, "ms": ms, "loss": loss, "state": how})
        return {"title": title, "ms": (main or {}).get("ms"), "label": (main or {}).get("label"), "targets": rows[:8], "enabled": bool(s.get("monitor_enabled", True)),
                "keep_in_menubar": bool(s.get("keep_in_menubar", True)), "alert": alert}

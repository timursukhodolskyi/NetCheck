"""Выполнение тестов: один активный тест за раз, потокобезопасное состояние, отмена.

Состояние теста меняется только через методы Job под одной блокировкой; страница
получает копию (snapshot) с номером версии и запрашивает только изменения.
Отмена: Job.cancel — общий Event для всех потоков; внешние процессы (ping, traceroute,
networkQuality) убиваются через proc, HTTP-соединения закрываются.
"""
from __future__ import annotations

import copy
import datetime as _dt
import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional

from . import __version__, analysis, compare, history, netinfo, online, ookla, probes, proc, routes, speed, targets, verdict, video

log = logging.getLogger("netcheck.jobs")

PROFILES = {
    "quick":    {"ping_count": 10, "speed_duration": 8,  "streams": 4,  "load_targets": 8,  "extras": [],
                 "routes": 0, "compare": False, "video": 0, "multi": 0},
    "standard": {"ping_count": 30, "speed_duration": 15, "streams": 8,  "load_targets": 12, "extras": ["ipv6", "dns"],
                 "routes": 2, "compare": True, "video": 10, "multi": 6},
    "detailed": {"ping_count": 60, "speed_duration": 25, "streams": 12, "load_targets": 20,
                 "extras": ["ipv6", "dns", "mtu", "traceroute"], "routes": 4, "compare": True, "video": 15, "multi": 8},
}
MODE_TITLES = {"ping": "Тест пинга", "speed": "Тест скорости", "full": "Общий тест"}
BASE_TARGETS = [("1.1.1.1", "Cloudflare 1.1.1.1"), ("8.8.8.8", "Google 8.8.8.8")]


class JobCancelled(Exception):
    pass


class NoInternet(Exception):
    """За роутером не отвечает никто: оставшиеся шаги только ждали бы ответа впустую."""


class Job:
    def __init__(self, mode: str, settings: Dict[str, Any]):
        now = _dt.datetime.now()
        self.id = now.strftime("%Y%m%d-%H%M%S") + "-" + mode
        self.mode = mode
        self.settings = settings
        prof = dict(PROFILES.get(settings.get("profile") or "standard", PROFILES["standard"]))
        for k in ("ping_count", "speed_duration", "streams", "load_targets"):
            if settings.get(k) is not None:   # 0 — допустимое значение (не пинговать игры под нагрузкой)
                prof[k] = int(settings[k])
        self.profile = prof
        self.cancel = threading.Event()
        self.slept = 0                 # столько секунд Mac спал посреди теста: числа испорчены
        self._lock = threading.RLock()
        self.version = 1
        self.state = "running"
        self.started = time.time()
        self.finished: Optional[float] = None
        self.steps: List[Dict[str, Any]] = []
        self.progress = 0.0
        self.step_text = "Подготовка…"
        self.live: Dict[str, Any] = {"speed": [], "latency": [], "targets": {}, "current": {}}
        self.errors: List[Dict[str, Any]] = []
        self.result: Optional[Dict[str, Any]] = None
        self.saved_path: Optional[str] = None
        self.thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ состояние (под блокировкой)
    def _bump(self) -> None:
        self.version += 1

    def add_step(self, sid: str, title: str) -> None:
        with self._lock:
            self.steps.append({"id": sid, "title": title, "state": "pending", "detail": None})
            self._bump()

    def step(self, sid: str, state: str, detail: Optional[str] = None) -> None:
        with self._lock:
            for s in self.steps:
                if s["id"] == sid:
                    s["state"] = state
                    if detail is not None:
                        s["detail"] = detail
                    if state == "running":
                        s["started"] = time.time()
                        self.step_text = s["title"] + (" — " + detail if detail else "")
                    elif state in ("done", "error", "skipped"):
                        s["finished"] = time.time()
            done = sum(1 for s in self.steps if s["state"] in ("done", "error", "skipped"))
            self.progress = done / max(1, len(self.steps))
            self._bump()

    def step_progress(self, sid: str, frac: float, detail: Optional[str] = None) -> None:
        with self._lock:
            idx = next((i for i, s in enumerate(self.steps) if s["id"] == sid), None)
            if idx is None:
                return
            done = sum(1 for s in self.steps if s["state"] in ("done", "error", "skipped"))
            self.progress = min(0.999, (done + max(0.0, min(1.0, frac))) / max(1, len(self.steps)))
            if detail:
                self.steps[idx]["detail"] = detail
                self.step_text = self.steps[idx]["title"] + " — " + detail
            self._bump()

    def push_live(self, kind: str, data: Dict[str, Any]) -> None:
        with self._lock:
            t = round(time.time() - self.started, 2)
            if kind == "speed":
                self.live["speed"].append({"t": data.get("t"), "mbps": data["mbps"], "dir": data["dir"]})
                self.live["current"].update({"phase": data["dir"], "mbps": data["mbps"]})
                if len(self.live["speed"]) > 400:
                    del self.live["speed"][:100]
            elif kind == "latency":
                self.live["latency"].append({"t": t, "ms": data["ms"], "phase": data["phase"]})
                self.live["current"]["ping"] = data["ms"]
                if len(self.live["latency"]) > 400:
                    del self.live["latency"][:100]
            elif kind == "target":
                tg = self.live["targets"].setdefault(data["key"], {"label": data.get("label"), "samples": [], "phase": None})
                if tg["phase"] != data["phase"]:
                    tg["phase"] = data["phase"]
                    tg["samples"] = []
                tg["samples"].append(data["ms"])
                if len(tg["samples"]) > 60:
                    del tg["samples"][:20]
            elif kind == "gauge":   # скорость прямо сейчас в сравнении/видео: только стрелка, без точек на графике
                self.live["current"]["mbps"] = data["mbps"]
            elif kind == "phase":
                self.live["current"]["phase"] = data["phase"]
                self.live["current"]["mbps"] = None
            self._bump()

    def add_error(self, where: str, message: str) -> None:
        with self._lock:
            self.errors.append({"time": time.time(), "where": where, "message": message})
            self._bump()
        log.warning("%s: %s", where, message)

    def snapshot(self, include_result: bool = True) -> Dict[str, Any]:
        with self._lock:
            snap = {
                "id": self.id, "mode": self.mode, "title": MODE_TITLES.get(self.mode, self.mode),
                "state": self.state, "version": self.version, "started": self.started, "finished": self.finished,
                "elapsed": round((self.finished or time.time()) - self.started, 1),
                "progress": round(self.progress, 3), "step": self.step_text,
                "steps": copy.deepcopy(self.steps), "errors": copy.deepcopy(self.errors),
                "live": copy.deepcopy(self.live), "profile": dict(self.profile),
            }
            if include_result and self.result is not None and self.state != "running":
                snap["result"] = self.result
        return snap

    def give_up(self, why: str) -> None:
        """Пометить всё, что ещё не сделано, кроме выводов: шаг, на котором остановились, — ошибкой, остальные — пропущенными."""
        with self._lock:
            for s in self.steps:
                if s["id"] != "analysis" and s["state"] in ("pending", "running"):
                    s["state"], s["detail"] = "error" if s["state"] == "running" else "skipped", why
            self._bump()

    def check(self) -> None:
        if self.cancel.is_set():
            raise JobCancelled()


# ----------------------------------------------------------------------------- шаги

def _run_tasks(job: Job, tasks: Dict[str, Dict[str, Any]], phase: str, count: int, step_id: str,
               labels: Dict[str, str], parallel: int = 16) -> Dict[str, Dict[str, Any]]:
    """Параллельный замер набора задач (каждая — уникальный host+метод)."""
    results: Dict[str, Dict[str, Any]] = {}
    total = len(tasks)
    if not total:
        return results
    done = [0]
    lock = threading.Lock()

    def one(spec):
        def on_sample(seq, ms):
            job.push_live("target", {"key": spec["key"], "label": labels.get(spec["key"], spec["host"]),
                                     "phase": phase, "ms": None if ms is None else round(ms, 1)})
        r = probes.run_probe(spec, count, cancel=job.cancel, on_sample=on_sample)
        r["label"] = labels.get(spec["key"])
        with lock:
            done[0] += 1
            n = done[0]
        job.step_progress(step_id, n / total, "%d из %d" % (n, total))
        return spec["key"], r

    with ThreadPoolExecutor(max_workers=max(1, min(parallel, total)), thread_name_prefix="probe") as ex:
        futs = [ex.submit(one, spec) for spec in tasks.values()]
        for f in as_completed(futs):
            try:
                k, r = f.result()
                results[k] = r
            except Exception as e:  # не должно случаться — run_probe ловит всё сам
                job.add_error("замер", "%s" % e)
    job.check()
    return results


NAP = 8.0               # пауза между двумя секундными проверками, после которой ясно, что Mac спал
SLEPT_STEPS = {"down": ("cloudflare", "download"), "up": ("cloudflare", "upload"), "idle": ("cloudflare", "latency"),
               "nq": ("speed", "apple"), "video": ("speed", "video"), "compare": ("speed", "compare")}
VERIFY_MAX = 8          # сколько целей с потерями перепроверять
VERIFY_COUNT = 40       # пакетов при перепроверке: на 20 редкие потери (~3%) легко не заметить
VERIFY_INTERVAL = 0.3   # реже, чем в общем замере (0.2 с)


def apply_recheck(r: Dict[str, Any], rr: Dict[str, Any]) -> str:
    """Подставляет в результат r итог перепроверки rr. → "artifact" | "confirmed" | "inconclusive".

    Исходные отсчёты (samples) не трогаем — графики показывают, как было; меняется только сводка потерь,
    по которой строятся выводы. Если перепроверка не получила ни одного ответа — оставляем как было."""
    first = dict(r.get("stats") or {})
    st2 = (rr or {}).get("stats") or {}
    if not st2.get("recv"):
        r["recheck"] = {"verdict": "inconclusive", "loss_first": first.get("loss")}
        return "inconclusive"
    verdict = "artifact" if not st2.get("loss") else "confirmed"
    r["recheck"] = {"verdict": verdict, "loss_first": first.get("loss"), "sent_first": first.get("sent"),
                    "recv_first": first.get("recv"), "loss": st2.get("loss"), "sent": st2.get("sent"),
                    "recv": st2.get("recv"), "median": st2.get("median")}
    st = r.setdefault("stats", {})
    st["loss"], st["sent"], st["recv"] = st2.get("loss"), st2.get("sent"), st2.get("recv")
    if r.get("status") == "partial" and not st2.get("loss"):
        r["status"] = "ok"
    return verdict


def _labels(plan: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for g in plan["games"]:
        for r in g["regions"]:
            for v in r["variants"]:
                for k in v["tasks"]:
                    out.setdefault(k, "%s · %s" % (g["name"], r["name"]))
    return out


def _base_tasks(gateway: Optional[str]) -> Dict[str, Dict[str, Any]]:
    t: Dict[str, Dict[str, Any]] = {}
    if gateway:
        t["base:gateway"] = {"key": "base:gateway", "method": "icmp", "host": gateway}
    for ip, _ in BASE_TARGETS:
        t["base:" + ip] = {"key": "base:" + ip, "method": "icmp", "host": ip}
    return t


def choose_load_tasks(plan: Dict[str, Any], idle: Dict[str, Any], limit: int, favorites: List[str]) -> List[str]:
    """Какие игровые цели пинговать во время нагрузки: по одной лучшей на игру, затем избранные и ближайшие."""
    favs = set(favorites or [])
    per_game: List[tuple] = []
    others: List[tuple] = []
    for g in plan["games"]:
        best = None
        for r in g["regions"]:
            s = analysis.region_summary(r, idle, g.get("tolerance"))
            if not s["primary"] or s["login_only"]:
                continue
            kind_rank = {"game": 0, "relay": 0, "proxy": 2, "cloud": 3}.get(s["kind"], 4)
            cat_rank = 1 if g.get("category") == "cloud" else 0
            score = (0 if r["key"] in favs else 1, cat_rank, kind_rank, s["median"])
            item = (score, s["primary"]["key"])
            others.append(item)
            if best is None or score < best[0]:
                best = item
        if best and g.get("category") != "cloud":
            per_game.append(best)
    chosen: List[str] = []
    for _, key in sorted(per_game):
        if key not in chosen:
            chosen.append(key)
    for _, key in sorted(others):
        if len(chosen) >= limit:
            break
        if key not in chosen:
            chosen.append(key)
    return chosen[:limit]


def _monitor_runner(job: Job, specs: Dict[str, Dict[str, Any]], phase: str, duration: float,
                    labels: Dict[str, str], out: Dict[str, Dict[str, Any]]) -> Callable[[threading.Event], None]:
    """Мониторы задержки, работающие во время скачивания/отдачи (пока не выставлен stop)."""
    def run(stop: threading.Event) -> None:
        if stop.wait(1.5):  # пропускаем разгон TCP
            return
        threads = []
        for key, spec in specs.items():
            def work(spec=spec, key=key):
                def on_sample(seq, ms):
                    job.push_live("target", {"key": key, "label": labels.get(key, spec["host"]), "phase": phase,
                                             "ms": None if ms is None else round(ms, 1)})
                try:
                    if spec["method"] == "icmp":
                        n = max(5, int((duration - 1.5) / 0.2))
                        # под нагрузкой ответ может опоздать на секунды (bufferbloat) — это задержка, а не потеря
                        r = probes.icmp_ping(spec["host"], count=n, interval=0.2, timeout_s=3.0, cancel=stop,
                                             on_sample=on_sample)
                        if r.get("status") == "cancelled":
                            # остановлены по концу этапа — это нормально, учитываем полученные ответы
                            got = [s for s in r["samples"]]
                            while got and got[-1] is None:
                                got.pop()
                            r["samples"] = got
                            r["status"] = "ok"
                            probes.finish(r)
                    else:
                        r = _loop_probe(spec, stop, on_sample)
                    r["label"] = labels.get(key)
                    out[key] = r
                except Exception as e:
                    log.exception("монитор %s", key)
                    job.add_error("монитор под нагрузкой", "%s: %s" % (key, e))
            t = threading.Thread(target=work, name="mon-" + key[:20], daemon=True)
            threads.append(t)
            t.start()
        for t in threads:
            t.join(timeout=duration + 10)
    return run


def _loop_probe(spec: Dict[str, Any], stop: threading.Event, on_sample) -> Dict[str, Any]:
    """TCP/HTTP/MC-замеры в цикле до stop (по одному каждые ~0.3 с)."""
    res = probes.new_result(spec["method"], spec["host"], spec.get("port"))
    ip = None
    if spec["method"] in ("tcp", "mc"):
        ips, _, err = probes.resolve(spec["host"])
        if err or not ips:
            res.update(status="error", error=err)
            return probes.finish(res)
        ip = ips[0]
        res["ip"] = ip
    i = 0
    while not stop.is_set():
        if spec["method"] == "tcp":
            ms, err = probes.tcp_rtt_once(ip, spec["port"], 2.0)
        elif spec["method"] == "mc":
            try:
                ms = probes.mc_ping_once(spec["host"], spec.get("port") or 25565, ip, 3.0)["pong_ms"]
            except (OSError, ValueError, ConnectionError):
                ms = None
        else:
            r = probes.http_ping(spec["url"], count=1, cancel=stop)
            ms = r["samples"][0] if r["samples"] else None
            res["ip"] = res["ip"] or r.get("ip")
        if stop.is_set() and ms is None:
            break
        res["samples"].append(None if ms is None else round(ms, 2))
        on_sample(i, ms)
        i += 1
        stop.wait(0.3)
    res["status"] = "pending"
    return probes.finish(res)


# ----------------------------------------------------------------------------- сценарий

class Runner:
    def __init__(self, job: Job, history_list: Callable[[], List[Dict[str, Any]]]):
        self.job = job
        self.history_list = history_list
        self.result: Dict[str, Any] = {
            "id": job.id, "app_version": __version__, "mode": job.mode, "title": MODE_TITLES.get(job.mode),
            "started_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "profile": job.settings.get("profile", "standard"), "settings": dict(job.profile),
            "network": {}, "base": {}, "plan": {}, "measurements": {}, "speed": {}, "extras": {},
            "load_keys": [], "errors": [],
        }

    # шаги объявляются заранее, чтобы прогресс-бар был честным
    def declare(self) -> None:
        j = self.job
        j.add_step("net", "Сведения о сети")
        if j.mode in ("ping", "full"):
            j.add_step("ping", "Пинг роутера, интернета и игровых серверов")
            j.add_step("verify", "Перепроверка потерь: поодиночке и медленнее")
        if j.mode in ("speed", "full"):
            srv = str(j.settings.get("speed_server") or "cloudflare")
            j.add_step("idle", "Задержка в покое (%s)" % ("Speedtest" if srv.startswith("ookla") else "Cloudflare"))
            j.add_step("down", "Скачивание" + (" + пинг игр под нагрузкой" if j.mode == "full" else ""))
            j.add_step("up", "Отдача" + (" + пинг игр под нагрузкой" if j.mode == "full" else ""))
            if self.use_nq():
                j.add_step("nq", "Apple networkQuality")
            if self.use_video():
                j.add_step("video", "Тест видео: какое качество потянет линия")
            if j.profile.get("compare") and j.settings.get("compare_servers", True):
                j.add_step("compare", "Сравнение серверов: Cloudflare, Speedtest, дата-центры Европы")
        if j.mode in ("ping", "full") and j.profile.get("routes"):
            j.add_step("route", "Маршрут до игровых серверов: где набирается задержка")
        for ex in j.profile["extras"]:
            j.add_step("x-" + ex, {"ipv6": "Проверка IPv6", "dns": "Сравнение DNS-серверов",
                                   "mtu": "MTU пути", "traceroute": "Маршрут до 1.1.1.1 (traceroute)"}[ex])
        j.add_step("analysis", "Выводы и сохранение")

    def use_video(self) -> bool:
        return bool(self.job.profile.get("video")) and self.job.settings.get("video_test", True) is not False

    def step_video(self) -> None:
        j = self.job
        dur = float(j.profile["video"])
        j.step("video", "running", "одно соединение, как у плеера, %d с" % dur)
        j.push_live("phase", {"phase": "video"})
        try:
            r = video.run(j.cancel, duration=dur, progress=lambda f, t: j.step_progress("video", f, t),
                          live=lambda v: j.push_live("gauge", {"mbps": v}))
        except Exception as e:
            log.exception("video")
            r = {"error": online.reason(e)}
        j.check()
        self.result["speed"]["video"] = r
        if r.get("error"):
            self.need_internet()
            j.add_error("тест видео", r["error"])
        j.step("video", "done" if r.get("tiers") else "error",
               ("до %s, одно соединение %s" % (r.get("best") or "<480p", analysis.mbps(r.get("mbps")))) if r.get("tiers")
               else (r.get("error") or "нет данных"))

    def use_nq(self) -> bool:
        return bool(self.job.settings.get("use_network_quality", True)) and speed.network_quality_available()

    def _guard(self) -> None:
        """Mac уснул посреди теста: пауза попала бы в скорость и потери. Останавливаем и честно говорим почему."""
        j, last = self.job, time.time()
        while not self._over.wait(1.0):
            now = time.time()
            if now - last > NAP and not j.cancel.is_set():
                log.warning("тест %s: Mac спал %d с, останавливаю", j.id, now - last)
                j.slept = round(now - last)
                j.cancel.set()
                proc.kill_all()
                return
            last = now

    def _partial(self) -> None:
        """Отменённый тест: плитки и таблицы показывают то, что успело измериться, советов по неполным данным нет."""
        j, sp = self.job, (self.result["speed"].get("cloudflare") or {})
        self.result["cancelled"] = True
        if j.slept:
            self.result["slept"] = j.slept
            for step in j.steps:                       # замер, на который пришёлся сон, ничего не значит
                if step["state"] == "running" and step["id"] in SLEPT_STEPS:
                    where, key = SLEPT_STEPS[step["id"]]
                    (sp if where == "cloudflare" else self.result[where]).pop(key, None)
                    self.result["measurements"].pop(key, None)
        try:
            a = analysis.build(self.result, [])
        except Exception:
            log.exception("разбор отменённого теста")
            a = {}
        a.update(conclusions=[], headline="Mac спал во время теста" if j.slept else "Тест отменён")
        self.result["analysis"] = a

    def run(self) -> None:
        j = self.job
        self._over = threading.Event()
        threading.Thread(target=self._guard, name="job-guard", daemon=True).start()
        state = "error"
        try:
            self.declare()
            try:
                self.measure()
            except NoInternet:
                log.warning("тест %s: интернета нет, оставшиеся шаги пропущены", j.id)
                j.give_up("нет интернета")
            self.step_analysis()
            state = "done"
        except JobCancelled:
            state = "cancelled"
            self._partial()
            with j._lock:
                for s in j.steps:
                    if s["state"] in ("pending", "running"):
                        s["state"] = "skipped"
            log.info("тест %s отменён", j.id)
        except Exception as e:
            log.exception("тест %s упал", j.id)
            j.add_error("тест", "%s: %s" % (type(e).__name__, e))
            self.result["errors"].append({"where": "тест", "message": traceback.format_exc()[-1500:]})
        finally:
            self._over.set()
            proc.kill_all() if j.cancel.is_set() else None
            self._finalize()
            with j._lock:   # состояние, результат и время меняются разом: страница не увидит «готово» без результата
                j.finished = time.time()
                j.result = self.result
                j.state = state
                j.progress = 1.0 if state == "done" else j.progress
                j._bump()

    def measure(self) -> None:
        j = self.job
        self.step_net()
        if j.mode in ("ping", "full"):
            self.step_ping()
            self.step_verify()
        if j.mode in ("speed", "full"):
            self.step_speed()
            if self.use_video():
                self.step_video()
            if j.profile.get("compare") and j.settings.get("compare_servers", True):
                self.step_compare()
        if j.mode in ("ping", "full") and j.profile.get("routes"):
            self.step_routes()
        for ex in j.profile["extras"]:
            self.step_extra(ex)

    def need_internet(self) -> None:
        """Вызывается, когда шаг ничего не дал: проверяет, есть ли сейчас интернет, и останавливает замеры, если нет.

        Спрашиваем разными способами (ping и TCP по адресу, TCP по имени), чтобы запрет одного из них не сошёл за обрыв.
        Обычный тест сюда не заходит."""
        j, base = self.job, self.result["base"]
        route = self.result["network"].get("route") or {}
        gw = route.get("gateway")
        if not gw and not route.get("interface"):
            self.result["offline"] = {"router": None}
            raise NoInternet()

        def by_name() -> bool:
            ips, _, _ = probes.resolve("www.apple.com", timeout=3.0)
            return bool(ips) and probes.tcp_rtt_once(ips[0], 443, 3.0)[0] is not None
        with ThreadPoolExecutor(max_workers=6, thread_name_prefix="online") as ex:
            pings = {k[5:]: ex.submit(probes.run_probe, spec, 5, cancel=j.cancel) for k, spec in _base_tasks(gw).items()}
            tcp = [ex.submit(probes.tcp_rtt_once, ip, 443, 3.0) for ip, _ in BASE_TARGETS]
            name = ex.submit(by_name)
            now = {k: f.result() for k, f in pings.items()}
            alive = [f.result()[0] is not None for f in tcp] + [name.result()]
        j.check()
        for k, r in now.items():        # что ответило сейчас, пригодится в выводах, если раньше этого не мерили
            if not online.got(base.get(k)):
                base[k] = r
        if any(alive) or any(online.got(now[ip]) for ip, _ in BASE_TARGETS):
            return
        self.result["offline"] = {"router": online.got(now["gateway"]) if gw else None}
        raise NoInternet()

    # ------------------------------------------------------------------ шаги
    def step_net(self) -> None:
        j = self.job
        j.step("net", "running")
        net = self.result["network"]
        with ThreadPoolExecutor(max_workers=6, thread_name_prefix="net") as ex:
            f_os = ex.submit(netinfo.os_info)
            f_route = ex.submit(netinfo.default_route)
            f_wifi = ex.submit(netinfo.wifi_info)
            f_dns = ex.submit(netinfo.dns_servers)
            f_isp = ex.submit(netinfo.isp_info)
            f_cat = ex.submit(self._load_plan)
            route = f_route.result()
            net["route"] = route
            net["interface"] = netinfo.interface_info(route.get("interface"))
            net["os"] = f_os.result()
            net["dns"] = f_dns.result()
            j.step_progress("net", 0.5, "Wi-Fi и провайдер")
            net["wifi"] = f_wifi.result()
            net["isp"] = f_isp.result()
            try:
                f_cat.result()
            except Exception as e:
                j.add_error("список серверов", str(e))
        for key in ("route", "wifi", "isp"):
            err = (net.get(key) or {}).get("error")
            if err and not (key == "wifi" and net.get("interface", {}).get("type") == "ethernet"):
                j.add_error({"route": "маршрут", "wifi": "Wi-Fi", "isp": "провайдер"}[key], err)
        if not (net.get("isp") or {}).get("ip"):
            self.need_internet()
        iface = net.get("interface") or {}
        if iface.get("type") == "wifi":
            net["awdl"] = netinfo.awdl_status()
        j.step("net", "done", "%s%s" % (iface.get("port") or iface.get("name") or "сеть",
                                         (", " + net["isp"]["isp"]) if (net.get("isp") or {}).get("isp") else ""))
        j.check()

    def _load_plan(self) -> None:
        cat = targets.load_catalog()
        need_steam = self.job.mode in ("ping", "full")
        cat = targets.expand_dynamic(cat, allow_network=need_steam)
        targets.sort_regions(cat, self.job.settings.get("home"))
        plan = targets.build_plan(cat, self.job.settings) if need_steam else {"games": [], "tasks": {}}
        for w in cat.get("warnings", []):
            self.result["errors"].append({"where": "servers.json", "message": w})
        self.result["plan"] = plan
        self.result["catalog_updated"] = cat.get("updated")

    def step_ping(self) -> None:
        j = self.job
        j.step("ping", "running")
        j.push_live("phase", {"phase": "idle"})
        plan = self.result["plan"]
        labels = _labels(plan)
        gw = (self.result["network"].get("route") or {}).get("gateway")
        base = _base_tasks(gw)
        labels.update({"base:gateway": "Роутер %s" % gw if gw else "Роутер",
                       "base:1.1.1.1": "Cloudflare 1.1.1.1", "base:8.8.8.8": "Google 8.8.8.8"})
        all_tasks = dict(base)
        all_tasks.update(plan.get("tasks", {}))
        count = j.profile["ping_count"]
        res = _run_tasks(j, all_tasks, "idle", count, "ping", labels,
                         parallel=int(j.settings.get("parallel") or 16))
        self.result["base"] = {"gateway": res.get("base:gateway"), "1.1.1.1": res.get("base:1.1.1.1"),
                               "8.8.8.8": res.get("base:8.8.8.8"), "dns": self._dns_quick()}
        self.result["measurements"]["idle"] = {k: v for k, v in res.items() if not k.startswith("base:")}
        ok = sum(1 for k, v in res.items() if v["stats"]["recv"])
        if ok * 2 < len(res) or not any(online.got(res.get("base:" + ip)) for ip, _ in BASE_TARGETS):
            self.need_internet()    # молчит больше половины: либо сеть режет ping, либо связь пропала
        j.step("ping", "done", "ответили %d из %d" % (ok, len(res)))
        j.check()

    def step_verify(self) -> None:
        """Перепроверка потерь. В общем замере десятки серверов пингуются одновременно (до 16 параллельно,
        по 5 пакетов/с каждый). Роутеры, провайдеры и сами серверы часто ограничивают частоту ICMP — тогда
        часть ответов пропадает, хотя линия ни при чём (игровой трафик это не затрагивает). Цели с потерями
        пингуем ещё раз — по 3 одновременно, реже — и считаем потерями то, что подтвердилось."""
        j = self.job
        j.step("verify", "running")
        j.push_live("phase", {"phase": "verify"})
        base = self.result.get("base") or {}
        idle = (self.result.get("measurements") or {}).get("idle") or {}
        gw = (self.result["network"].get("route") or {}).get("gateway")
        specs = dict(_base_tasks(gw))
        specs.update((self.result.get("plan") or {}).get("tasks") or {})
        pool: List[tuple] = []
        for key, r in [("base:" + k, v) for k, v in base.items() if k != "dns"] + list(idle.items()):
            st = (r or {}).get("stats") or {}
            if key in specs and st.get("recv") and (st.get("loss") or 0) > 0 and (st.get("sent") or 0) >= 5:
                pool.append((-(st["loss"] or 0), key, r))
        if not pool:
            j.step("verify", "done", "потерь не было — перепроверять нечего")
            return
        pool.sort()
        pool = pool[:VERIFY_MAX]
        done = [0]
        lock = threading.Lock()

        def one(item):
            _, key, r = item
            rr = probes.run_probe(specs[key], VERIFY_COUNT, cancel=j.cancel, interval=VERIFY_INTERVAL)
            with lock:
                done[0] += 1
                j.step_progress("verify", done[0] / len(pool), "%d из %d" % (done[0], len(pool)))
            return key, r, rr

        confirmed = artifacts = unanswered = 0
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="verify") as ex:
            for f in as_completed([ex.submit(one, it) for it in pool]):
                key, r, rr = f.result()
                verdict = apply_recheck(r, rr)
                confirmed += verdict == "confirmed"
                artifacts += verdict == "artifact"
                unanswered += verdict == "inconclusive"
        j.check()
        if unanswered == len(pool):
            self.need_internet()
        self.result["loss_check"] = {"checked": len(pool), "confirmed": confirmed, "artifacts": artifacts}
        j.step("verify", "done", "перепроверено %d: подтвердились у %d, не подтвердились у %d" % (len(pool), confirmed, artifacts))

    def _dns_quick(self) -> Dict[str, Any]:
        """Быстрая проверка системного DNS (как в старой версии): время резолва трёх популярных имён."""
        names = ["www.google.com", "www.youtube.com", "store.steampowered.com"]
        times: List[Optional[float]] = []
        errors: List[str] = []
        for n in names:
            _, ms_, err = probes.resolve(n)
            times.append(None if err else ms_)
            if err:
                errors.append("%s: %s" % (n, err))
        from .stats import summarize
        return {"stats": summarize(times), "names": names, "errors": errors}

    def _speed_server(self, out: Dict[str, Any]) -> "speed.CloudflareTest":
        """Cloudflare или сервер Speedtest (Ookla) — по настройке speed_server; при сбое Ookla — Cloudflare."""
        j = self.job
        setting = str(j.settings.get("speed_server") or "cloudflare")
        out["provider"] = "cloudflare"
        if not setting.startswith("ookla"):
            return speed.CloudflareTest(j.cancel, live=j.push_live)
        j.step("idle", "running", "выбор сервера Speedtest…")
        try:
            pick = ookla.choose(j.cancel, setting, home=j.settings.get("home"), live=j.push_live)
        except Exception as e:  # сеть/парсинг — не роняем тест, просто Cloudflare
            log.exception("ookla")
            pick = {"test": None, "candidates": [], "error": online.reason(e)}
        out["candidates"] = [{k: c.get(k) for k in ("id", "name", "sponsor", "cc", "distance", "ping_ms")}
                             for c in pick.get("candidates") or []]
        if pick.get("test") is not None:
            out["provider"] = "ookla"
            return pick["test"]
        j.add_error("Speedtest", (pick.get("error") or "сервер недоступен") + " — замер через Cloudflare")
        out["fallback"] = pick.get("error")
        return speed.CloudflareTest(j.cancel, live=j.push_live)

    def step_speed(self) -> None:
        j = self.job
        out: Dict[str, Any] = {}
        self.result["speed"]["cloudflare"] = out  # ключ исторический: здесь результат выбранного сервера
        cf = self._speed_server(out)
        gw = (self.result["network"].get("route") or {}).get("gateway")
        # --- покой
        j.step("idle", "running")
        j.push_live("phase", {"phase": "idle"})
        holder: Dict[str, Any] = {}

        def icmp_idle():
            if gw:
                holder["gw"] = probes.icmp_ping(gw, count=15, cancel=j.cancel)
            holder["cf1"] = probes.icmp_ping("1.1.1.1", count=15, cancel=j.cancel)
        th = threading.Thread(target=icmp_idle, daemon=True, name="idle-icmp")
        th.start()
        try:
            out["latency"] = {"idle": None}
            idle = cf.idle_latency(count=20)
            out["latency"]["idle"] = idle["http"]
            out["latency"]["idle_server_rtt"] = idle["server_rtt"]
        except Exception as e:
            log.exception("idle latency")
            j.add_error("задержка в покое", online.reason(e))
        th.join(timeout=20)
        if holder.get("gw"):
            out["gateway_idle"] = holder["gw"]["stats"]
        if holder.get("cf1"):
            out["icmp_idle"] = holder["cf1"]["stats"]
            if not self.result["base"].get("1.1.1.1"):
                self.result["base"]["1.1.1.1"] = holder["cf1"]
        if holder.get("gw") and not self.result["base"].get("gateway"):
            self.result["base"]["gateway"] = holder["gw"]
        out["server"] = cf.server
        if not (out["latency"].get("idle") or {}).get("recv"):
            self.need_internet()
            j.add_error("Скорость", "сервер замера скорости недоступен, хотя интернет есть")
        j.step("idle", "done", "%s" % analysis.ms((out["latency"].get("idle") or {}).get("median")))
        j.check()

        # --- под нагрузкой
        load_keys: List[str] = []
        plan = self.result.get("plan") or {}
        labels = _labels(plan) if plan.get("games") else {}
        if j.mode == "full" and plan.get("games"):
            load_keys = choose_load_tasks(plan, self.result["measurements"].get("idle", {}),
                                          j.profile["load_targets"], j.settings.get("favorites") or [])
        self.result["load_keys"] = load_keys
        duration = float(j.profile["speed_duration"])
        streams = int(j.profile["streams"])
        for direction, sid, title in (("download", "down", "Скачивание"), ("upload", "up", "Отдача")):
            j.step(sid, "running", "%d %s, %d с" % (streams, verdict._plural(streams, "поток", "потока", "потоков"), duration))
            j.push_live("phase", {"phase": direction})
            specs: Dict[str, Dict[str, Any]] = {}
            if gw:
                specs["base:gateway"] = {"key": "base:gateway", "method": "icmp", "host": gw}
            specs["base:1.1.1.1"] = {"key": "base:1.1.1.1", "method": "icmp", "host": "1.1.1.1"}
            for k in load_keys:
                spec = plan["tasks"].get(k)
                if spec:
                    specs[k] = spec
            mon_out: Dict[str, Dict[str, Any]] = {}
            lbl = dict(labels)
            lbl.update({"base:gateway": "Роутер", "base:1.1.1.1": "Cloudflare 1.1.1.1"})
            runner = _monitor_runner(j, specs, direction, duration, lbl, mon_out)
            try:
                res = cf.run_direction(direction, duration, streams, extra_monitors=runner)
            except Exception as e:
                log.exception("%s", direction)
                j.add_error(title, online.reason(e))
                res = {"direction": direction, "ok": False, "errors": [online.reason(e)]}
            gwr = mon_out.pop("base:gateway", None)
            c1 = mon_out.pop("base:1.1.1.1", None)
            res["gateway"] = gwr["stats"] if gwr else None
            res["icmp_1111"] = c1["stats"] if c1 else None
            res["icmp_loss"] = c1["stats"]["loss"] if c1 and c1.get("stats") else None
            out[direction] = res
            self.result["measurements"][direction] = mon_out
            for e in res.get("errors") or []:
                j.add_error(title, e)
            mb = (res.get("mbps") or {}).get("mean")
            j.check()
            if not res.get("ok") or online.cut_at(res):
                self.need_internet()
            j.step(sid, "done" if res.get("ok") else "error", analysis.mbps(mb) if mb else "нет данных")
            j.check()
        # --- Apple networkQuality
        if self.use_nq():
            j.step("nq", "running", "~20 с")
            j.push_live("phase", {"phase": "nq"})
            nq = speed.run_network_quality(j.cancel, sequential=j.settings.get("profile") == "detailed")
            self.result["speed"]["apple"] = nq
            if nq.get("error"):
                j.add_error("networkQuality", nq["error"])
            j.step("nq", "done" if nq.get("dl_mbps") else "error",
                   ("%s / %s, %s RPM" % (analysis.mbps(nq.get("dl_mbps")), analysis.mbps(nq.get("ul_mbps")), nq.get("rpm")))
                   if nq.get("dl_mbps") else (nq.get("error") or "нет данных"))
            j.check()
        else:
            self.result["speed"]["apple"] = {"available": False,
                                             "reason": "отключено в настройках" if speed.network_quality_available()
                                             else "networkQuality есть только в macOS 12+"}

    def step_compare(self) -> None:
        j = self.job
        j.step("compare", "running")
        j.push_live("phase", {"phase": "compare"})
        detailed = j.settings.get("profile") == "detailed"
        main_srv = ((self.result["speed"].get("cloudflare") or {}).get("server") or {}).get("host")

        def progress(frac, text):
            j.step_progress("compare", frac, text)
        try:
            r = compare.run(j.cancel, down_s=8.0 if detailed else 6.0, up_s=7.0 if detailed else 5.0,
                            streams=min(8, int(j.profile["streams"])), progress=progress,
                            skip_hosts=[main_srv] if main_srv and main_srv != speed.CF["host"] else None,
                            multi_s=float(j.profile.get("multi") or 0), live=lambda v: j.push_live("gauge", {"mbps": v}),
                            silent=self.need_internet)
        except (NoInternet, JobCancelled):
            raise
        except Exception as e:
            log.exception("compare")
            j.add_error("сравнение серверов", online.reason(e))
            r = {"rows": [], "error": online.reason(e)}
        j.check()
        self.result["speed"]["compare"] = r
        ok = [x for x in r.get("rows") or [] if x.get("down")]
        mu = r.get("multi") or {}
        j.step("compare", "done" if ok else "error",
               ("%d %s, лучший %s%s" % (len(ok), verdict._plural(len(ok), "сервер", "сервера", "серверов"), analysis.mbps(max(x["down"] for x in ok)),
                                             (", вместе %s" % analysis.mbps(mu["total"])) if mu.get("total") else ""))
               if ok else "серверы не ответили")

    def _route_targets(self, limit: int) -> List[Dict[str, Any]]:
        """Любимые регионы ★, затем лучший регион каждой игры — по одному хосту на регион, без повторов."""
        plan = self.result.get("plan") or {}
        idle = self.result["measurements"].get("idle") or {}
        favs = set(self.job.settings.get("favorites") or [])
        cand = []
        for g in plan.get("games", []):
            for r in g["regions"]:
                best = None
                for v in r["variants"]:
                    for k in v["tasks"]:
                        m = ((idle.get(k) or {}).get("stats") or {}).get("median")
                        if m is not None and (best is None or m < best[0]):
                            best = (m, v["host"], k)
                if best:
                    cand.append({"fav": r["key"] in favs, "ms": best[0], "host": best[1], "key": r["key"],
                                 "label": "%s · %s" % (g["name"], r["name"]), "game": g["id"]})
        cand.sort(key=lambda c: (not c["fav"], c["ms"]))
        out, hosts, games_seen = [], set(), set()
        for c in cand:
            if c["host"] in hosts or (not c["fav"] and c["game"] in games_seen):
                continue
            hosts.add(c["host"])
            games_seen.add(c["game"])
            out.append(c)
            if len(out) >= limit:
                break
        return out

    def step_routes(self) -> None:
        j = self.job
        j.step("route", "running")
        tg = self._route_targets(int(j.profile.get("routes") or 2))
        isp_asn = (self.result["network"].get("isp") or {}).get("asn")
        out: List[Dict[str, Any]] = []

        def one(t):
            ips, _, err = probes.resolve(t["host"])
            if err or not ips:
                return dict(t, error=err or "нет адреса")
            tr = netinfo.traceroute(ips[0], cancel=j.cancel)
            if tr.get("error") and not tr.get("hops"):
                return dict(t, ip=ips[0], error=tr["error"])
            return dict(t, ip=ips[0], analysis=routes.analyze(tr.get("hops") or [], ips[0], isp_asn, netinfo.asn_lookup))
        if tg:
            with ThreadPoolExecutor(max_workers=min(4, len(tg)), thread_name_prefix="route") as ex:
                for i, r in enumerate(ex.map(one, tg)):
                    out.append(r)
                    j.step_progress("route", (i + 1) / len(tg), r["label"])
        j.check()
        ok = [r for r in out if r.get("analysis")]
        if tg and not ok:
            self.need_internet()
        self.result["routes"] = out
        j.step("route", "done" if ok else ("skipped" if not tg else "error"),
               "; ".join("%s: %s" % (r["label"].split(" · ")[0], ((r["analysis"].get("verdict") or {}).get("segment") and
                                                                  routes.SEGMENTS[r["analysis"]["verdict"]["segment"]][0]) or "—")
                         for r in ok) if ok else ("нет отвечающих игровых серверов" if not tg else "traceroute не удался"))

    def step_extra(self, ex: str) -> None:
        j = self.job
        sid = "x-" + ex
        j.step(sid, "running")
        try:
            if ex == "ipv6":
                r = netinfo.ipv6_check()
                detail = "есть" if r.get("available") else "нет"
            elif ex == "dns":
                servers = (self.result["network"].get("dns") or {}).get("servers") or []
                r = netinfo.dns_benchmark(servers, cancel=j.cancel)
                n = len(r.get("resolvers", {}))
                detail = "%d %s" % (n, verdict._plural(n, "DNS-сервер", "DNS-сервера", "DNS-серверов"))
            elif ex == "mtu":
                r = netinfo.path_mtu(cancel=j.cancel)
                detail = str(r.get("mtu") or r.get("error") or "")
            else:
                r = netinfo.traceroute(cancel=j.cancel)
                hops = len(r.get("hops") or [])
                detail = "%d %s" % (hops, verdict._plural(hops, "узел", "узла", "узлов")) if hops else (r.get("error") or "")
        except probes.Cancelled:
            raise JobCancelled()
        j.check()
        asked = [(x.get("warm") or {}).get("recv") for x in (r.get("resolvers") or {}).values()]
        if r.get("error") or asked and not any(asked):
            self.need_internet()
        self.result["extras"][ex] = r
        if r.get("error"):
            j.add_error({"ipv6": "IPv6", "dns": "DNS", "mtu": "MTU", "traceroute": "traceroute"}[ex], r["error"])
        j.step(sid, "error" if r.get("error") else "done", detail)
        j.check()

    def _finalize(self) -> None:
        """Время, длительность и ошибки — до сохранения в историю (иначе в сохранённом тесте их не было)."""
        j = self.job
        self.result["finished_at"] = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
        self.result["duration_s"] = round(time.time() - j.started, 1)
        have = {(e.get("where"), e.get("message")) for e in self.result["errors"]}
        self.result["errors"] += [{"where": e["where"], "message": e["message"]} for e in list(j.errors)
                                  if (e["where"], e["message"]) not in have]

    def step_analysis(self) -> None:
        j = self.job
        j.check()
        j.step("analysis", "running")
        try:
            hist = self.history_list()
        except Exception as e:
            j.add_error("история", str(e))
            hist = []
        try:
            self.result["analysis"] = analysis.build(self.result, hist)
        except Exception as e:
            log.exception("analysis")
            j.add_error("анализ", "%s: %s" % (type(e).__name__, e))
            self.result["analysis"] = {"conclusions": [], "headline": "Анализ не удался — см. журнал"}
        self._finalize()
        try:
            j.saved_path = history.save_result(self.result)
            self.result["saved"] = True
        except OSError as e:
            j.add_error("сохранение", "результат не сохранён: %s" % paths.problem(e))
        j.step("analysis", "done")


class JobManager:
    def __init__(self):
        self._lock = threading.Lock()
        self.current: Optional[Job] = None
        self.unsaved: Dict[str, Dict[str, Any]] = {}    # отменённых тестов нет в истории, но с экрана их ещё можно сохранить

    def result(self, rid: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self.current
            if job and job.id == rid and job.result:
                return job.result
            return self.unsaved.get(rid)

    def start(self, mode: str, settings: Dict[str, Any]) -> Job:
        if mode not in MODE_TITLES:
            raise ValueError("неизвестный режим %s" % mode)
        with self._lock:
            if self.current and self.current.state == "running":
                raise RuntimeError("тест уже идёт")
            old = self.current
            if old and old.result and not old.saved_path:
                self.unsaved[old.id] = old.result
                for rid in list(self.unsaved)[:-5]:
                    del self.unsaved[rid]
            job = Job(mode, settings)
            job.id = history.unique_id(job.id, {self.current.id} if self.current else None)
            runner = Runner(job, lambda: history.list_results(limit=30))
            job.thread = threading.Thread(target=runner.run, name="job-" + job.id, daemon=True)
            self.current = job
            job.thread.start()
            log.info("старт: %s (%s)", mode, settings.get("profile"))
            return job

    def cancel(self) -> bool:
        with self._lock:
            job = self.current
        if not job or job.state != "running":
            return False
        job.cancel.set()
        proc.kill_all()
        return True

    def status(self, since: int = 0) -> Dict[str, Any]:
        with self._lock:
            job = self.current
        if not job:
            return {"state": "idle", "version": 0}
        if since and since == job.version:
            return {"unchanged": True, "version": job.version, "state": job.state}
        return job.snapshot()

    def busy(self) -> bool:
        with self._lock:
            return bool(self.current and self.current.state == "running")

    def shutdown(self, timeout: float = 5.0) -> None:
        with self._lock:
            job = self.current
        if job and job.state == "running":
            job.cancel.set()
            proc.kill_all()
            if job.thread:
                job.thread.join(timeout)

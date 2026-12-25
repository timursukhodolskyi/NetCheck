"""Показатели Mac: когда датчики опрашиваются, а когда молчат; скорости, история, сбои программы датчиков."""
import json
import math
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from . import helpers  # noqa: F401
from netcheck import history, system

FAKE = os.path.join(helpers.HERE, "sim", "fake_sensors.py")


def until(check, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = check()
        if v:
            return v
        time.sleep(0.02)
    return check()


class HubCase(unittest.TestCase):
    env = {}
    settings = {"sys_interval": 1}

    def setUp(self):
        fd, self.log = tempfile.mkstemp()
        os.close(fd)
        patches = [mock.patch.dict(os.environ, dict(self.env, FAKE_LOG=self.log)), mock.patch.object(system, "LINGER", 0.6),
                   mock.patch.object(system, "TEST_INTERVAL", 1.6)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.busy = threading.Event()
        self.quit = threading.Event()
        self.conf = dict(history.DEFAULT_SETTINGS, **self.settings)
        self.hub = system.SensorHub(FAKE, lambda: self.conf, self.busy.is_set, self.quit)
        self.hub.start()
        self.addCleanup(self.finish)

    def finish(self):
        self.quit.set()
        self.hub.stop()
        for t in self.hub._threads:
            t.join(5)
            self.assertFalse(t.is_alive(), t.name)
        os.unlink(self.log)

    def calls(self, op=None):
        with open(self.log, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.endswith("\n")]
        return [r for r in rows if op is None or r["op"] == op]

    def view(self, page="overview", since=0, wait=5.0, viewer="w", apps=-1, opened=None):
        return self.hub.view(viewer, page, since, wait, apps, opened)


class HubTest(HubCase):
    def test_nobody_watches_nothing_runs(self):
        time.sleep(0.8)
        self.assertIsNone(self.hub.helper.proc)
        self.assertEqual(self.calls(), [])

    def test_first_view_has_everything(self):
        started = time.monotonic()
        r = self.view()
        self.assertLess(time.monotonic() - started, 4)
        self.assertTrue(r["ready"])
        now = r["now"]
        for key in ("cpu", "cores", "memory", "mem_free", "disk", "disk_read", "net_down", "net_up", "net_total_down", "t_cpu", "watts", "battery", "tasks"):
            self.assertIsNotNone(now.get(key), key)
        self.assertAlmostEqual(now["cpu"], now["cpu_user"] + now["cpu_system"], places=1)
        self.assertNotIn("links", now)                     # сырые счётчики наружу не отдаются
        self.assertEqual(r["mac"]["cores"], 8)
        json.dumps(r, allow_nan=False)

    def test_next_view_waits_for_new_sample(self):
        a = self.view()
        started = time.monotonic()
        b = self.view(since=a["seq"])
        self.assertEqual(b["seq"], a["seq"] + 1)
        self.assertGreater(time.monotonic() - started, 0.4)
        c = self.view(since=b["seq"], wait=0)
        self.assertNotIn("now", c)                         # нового нет — старое не повторяется

    def test_hidden_window_stops_sensors(self):
        self.view()
        self.assertTrue(self.hub.helper.alive())
        self.hub.release("w")
        self.assertTrue(until(lambda: self.hub.helper.proc is None))
        n = len(self.calls())
        time.sleep(1.3)
        self.assertEqual(len(self.calls()), n)

    def test_forgotten_viewer_expires(self):
        self.view()
        self.hub.viewers["w"] = ("overview", time.monotonic() + 0.1)      # вкладку закрыли без предупреждения
        self.assertTrue(until(lambda: self.hub.helper.proc is None))

    def test_return_after_pause_measures_again(self):
        a = self.view()
        self.hub.release("w")
        until(lambda: self.hub.helper.proc is None)
        self.hub.taken -= 60                                # будто прошла минута
        r = self.view()
        self.assertTrue(r["ready"])
        self.assertGreater(r["seq"], a["seq"])
        self.assertLess(r["age"], 1)                        # показан новый замер, а не вчерашний
        self.assertEqual(self.calls()[-1]["op"] in ("sample", "apps", "details", "icon"), True)
        self.assertGreaterEqual(len(self.calls("reset")), 2)

    def test_quiet_while_network_test_runs(self):
        self.view("network")
        until(lambda: self.calls("apps"))
        self.busy.set()
        time.sleep(0.3)
        mark = time.monotonic()
        seq = self.hub.seq
        end = mark + 3.6
        # на занятом компьютере редкий замер может прийти позже: ждём его, но не дольше 15 с
        while time.monotonic() < end or (time.monotonic() < mark + 15 and not [c for c in self.calls("sample") if c["at"] > mark]):
            r = self.view("network", since=seq, wait=1.0)
            seq = r["seq"] or seq
        self.assertTrue(r["testing"])
        during = [c for c in self.calls() if c["at"] > mark]
        self.assertEqual({c["op"] for c in during}, {"sample"})             # ни списка программ, ни сведений о сети
        self.assertLessEqual(len(during), 4 + int((time.monotonic() - end) / 0.9))
        for c in during:
            self.assertNotIn("perf", c["groups"])
        self.busy.clear()
        self.assertTrue(until(lambda: self.view("network", since=self.hub.seq, wait=0.5) and [c for c in self.calls("apps") if c["at"] > end]))

    def test_apps_and_details_only_where_shown(self):
        self.view("temperature")
        time.sleep(0.5)
        self.assertEqual(self.calls("apps") + self.calls("details"), [])
        self.view("cpu")
        self.assertTrue(until(lambda: self.calls("apps")))
        self.assertFalse(any(c["network"] for c in self.calls("apps")))     # nettop нужен только разделам «Сеть» и «Программы»
        self.assertTrue(until(lambda: "perf" in self.calls("sample")[-1]["groups"], 1))
        self.view("network")
        self.assertTrue(until(lambda: any(c["network"] for c in self.calls("apps"))))
        self.assertEqual({tuple(c["parts"]) for c in self.calls("details")}, {("link",)})

    def test_apps_ranked_and_expandable(self):
        self.view("cpu")
        until(lambda: self.hub.apps_rated)
        r = self.view("cpu", wait=0)
        cpu = [a["cpu"] for a in r["apps"]]
        self.assertEqual(cpu, sorted(cpu, reverse=True))
        self.assertLessEqual(len(cpu), 8)
        self.assertNotIn("members", r["apps"][0])
        self.assertNotIn("apps", self.view("cpu", wait=0, apps=r["apps_seq"]))       # тот же список второй раз не шлём
        pid = r["apps"][0]["id"]
        full = self.view("programs", wait=0, opened=[pid])
        self.assertEqual(len(full["apps"]), len(self.hub.apps))
        opened = [a for a in full["apps"] if "members" in a]
        self.assertEqual([a["id"] for a in opened], [pid])
        self.assertEqual(len(opened[0]["members"]), opened[0]["count"])

    def test_icons_only_for_listed_programs(self):
        self.view("programs")
        until(lambda: self.hub.apps)
        browser = next(a for a in self.hub.apps if a["name"] == "Браузер")
        daemon = next(a for a in self.hub.apps if a["name"] == "coreaudiod")
        got = self.hub.icons([browser["id"], daemon["id"], 999999, "x"])
        self.assertTrue(got[str(browser["id"])].startswith("data:image/png;base64,"))
        self.assertIsNone(got[str(daemon["id"])])
        self.assertEqual(len(got), 2)
        self.assertEqual(self.hub.app_bundle(browser["id"]), "/Applications/Browser.app")
        self.assertIsNone(self.hub.app_bundle(999999))

    def test_two_viewers_share_one_measurement(self):
        self.view("cpu", viewer="mac")
        self.view("memory", viewer="phone")
        self.hub.release("mac")
        time.sleep(1.0)
        self.assertTrue(self.hub.helper.alive())            # телефон ещё смотрит
        n = len(self.calls("sample"))
        for _ in range(2):
            self.view("memory", viewer="phone", since=self.hub.seq, wait=2)
        self.assertLessEqual(len(self.calls("sample")) - n, 3)


class MenubarTest(HubCase):
    def test_off_by_default(self):
        self.assertEqual(self.hub.menubar(), [])
        time.sleep(0.4)
        self.assertEqual(self.calls(), [])

    def test_only_what_is_shown_is_read(self):
        self.conf["mb_cpu"] = self.conf["mb_network"] = True
        self.hub.menubar()
        self.assertTrue(until(lambda: self.hub.menubar()[0][1] != "—"))
        items = self.hub.menubar()
        self.assertEqual(items[0][0], "ЦП")
        self.assertRegex(items[0][1], r"^\d+%$")
        self.assertRegex(items[1][0], r"^↑ [\d,]+ (кБ|МБ)/с$")
        for c in self.calls("sample"):
            self.assertEqual(sorted(c["groups"]), ["cpu", "network"])
        self.assertEqual(self.calls("apps"), [])
        # Открыли окно: данные для него берутся заново и целиком, а не из урезанного снимка.
        self.assertIsNotNone(self.view()["now"].get("memory"))

    def test_period(self):
        """Окно спрашивает строку меню так часто, как читаются датчики, и за время теста не теряет место в очереди."""
        self.conf["mb_cpu"] = True
        self.assertEqual(self.hub.menubar_every(), 2.0)
        self.conf["sys_interval"] = 5
        self.assertEqual(self.hub.menubar_every(), 5.0)
        self.busy.set()
        self.assertEqual(self.hub.menubar_every(), system.TEST_INTERVAL)
        self.hub.menubar()
        self.assertGreater(self.hub.viewers["menubar"][1] - time.monotonic(), system.TEST_INTERVAL * 3)

    def test_background_history(self):
        with mock.patch.object(system, "BACKGROUND_INTERVAL", 1.0):
            self.conf["sys_background"] = True
            self.hub.poke()
            self.assertTrue(until(lambda: self.hub.seq >= 2))
            self.assertEqual(self.calls("apps"), [])
            self.assertNotIn("tasks", self.calls("sample")[-1]["groups"])


class DyingTest(HubCase):
    env = {"FAKE_DIE_AFTER": "4"}

    def test_crash_is_shown_and_recovered(self):
        r = self.view("temperature")
        self.assertTrue(r["ready"])
        self.assertTrue(until(lambda: self.view("temperature", since=self.hub.seq, wait=0.2)["error"]))
        self.assertIn("завершилась", self.hub.error)
        self.assertTrue(until(lambda: self.view("temperature", since=self.hub.seq, wait=0.3) and self.hub.error is None, 9))


class HangingTest(HubCase):
    env = {"FAKE_HANG": "sample"}

    def test_hang_is_an_error_not_a_freeze(self):
        with mock.patch.object(system.Helper, "timeout", 0.5):
            r = self.view(wait=4)
            self.assertFalse(r["ready"])
            self.assertIn("не ответила", r["error"])


class MissingSensorsTest(HubCase):
    env = {"FAKE_MISSING": "1"}

    def test_absent_values_are_none(self):
        r = self.view()
        now = r["now"]
        self.assertTrue(r["ready"])
        for key in ("gpu", "t_cpu", "watts", "battery"):
            self.assertIsNone(now[key])
        h = self.hub.read_history(180, ["gpu", "cpu"])
        self.assertEqual(set(h["gpu"]), {None})
        self.assertIsNotNone(h["cpu"][-1])
        json.dumps(h, allow_nan=False)


class NoHelperTest(unittest.TestCase):
    def test_answers_at_once(self):
        hub = system.SensorHub("", lambda: dict(history.DEFAULT_SETTINGS, mb_cpu=True), lambda: False, threading.Event())
        hub.start()
        t = time.monotonic()
        r = hub.view("w", "cpu", 0, 10)
        self.assertLess(time.monotonic() - t, 0.3)
        self.assertFalse(r["available"])
        self.assertFalse(r["ready"])
        self.assertTrue(r["error"])
        self.assertEqual((hub.menubar(), hub.icons([1]), hub.app_bundle(1)), ([], {}, None))
        hub.stop()


class MathTest(unittest.TestCase):
    def test_counter_delta(self):
        d = system.counter_delta
        self.assertEqual(d(150, 100, True), 50)
        self.assertEqual(d(10, 100, True), 0)                       # интерфейс пересоздан
        self.assertEqual(d(500, (1 << 32) - 500, False), 1000)      # 32-битный счётчик пошёл по кругу
        self.assertEqual(d(500, (1 << 32) - 500, True), 0)          # точный счётчик по кругу не ходит
        self.assertEqual(d(500, 1 << 20, False), 0)

    def hub(self):
        return system.SensorHub("", lambda: dict(history.DEFAULT_SETTINGS), lambda: False, threading.Event())

    def test_network_speed_and_totals(self):
        hub = self.hub()

        def feed(t, links, every=1.0, exact=True):
            s = {"links": links, "links_t": t, "links_exact": exact}
            hub._network(s, every)
            return s
        self.assertNotIn("net_down", feed(10, {"en0": [1000, 500]}))
        s = feed(12, {"en0": [5000, 1500]})
        self.assertEqual((s["net_down"], s["net_up"], s["net_total_down"], s["net_total_up"]), (2000, 500, 4000, 1000))
        s = feed(13, {"en0": [5000, 1500], "en5": [9_000_000, 9_000_000]})      # подключили кабель: его прошлое не считается
        self.assertEqual((s["net_down"], s["net_total_down"]), (0, 4000))
        s = feed(14, {"en5": [9_001_000, 9_000_000]})
        self.assertEqual(s["net_down"], 1000)
        s = feed(4000, {"en5": [9_901_000, 9_000_000]})                         # после сна: в итог попадает, в скорость нет
        self.assertNotIn("net_down", s)
        self.assertEqual(s["net_total_down"], 905000)

    def test_sleep_does_not_smear_speeds(self):
        hub = self.hub()
        self.assertTrue(hub._take({"t": 100.0, "cpu_user": 5, "cpu_system": 5}, 1.0))
        hub.taken = time.monotonic() - 1
        self.assertFalse(hub._take({"t": 9000.0, "cpu_user": 1, "cpu_system": 0}, 1.0))    # часы датчиков ушли вперёд: Mac спал
        self.assertEqual(hub.now["t"], 100.0)
        self.assertTrue(hub._take({"t": 9001.0, "cpu_user": 7, "cpu_system": 1}, 1.0))
        self.assertEqual(hub.now["cpu"], 8)

    def test_derive(self):
        s = system.derive({"cpu_user": 12.5, "cpu_system": 3.5, "mem_total": 100, "mem_app": 40, "mem_wired": 10, "mem_compressed": 5,
                           "mem_cached": 20, "disk_total": 1000, "disk_free": 250})
        self.assertEqual((s["cpu"], s["mem_used"], s["mem_free"], s["memory"], s["disk_used"], s["disk"]), (16, 55, 25, 55, 750, 75))
        self.assertEqual(system.derive({"cpu_user": float("nan"), "cpu_system": 1, "disk_total": 0, "disk_free": 5}).get("cpu"), None)
        over = system.derive({"mem_total": 10, "mem_app": 9, "mem_wired": 5, "mem_compressed": 1, "mem_cached": 3})
        self.assertEqual((over["memory"], over["mem_free"]), (100, 0))

    def test_history_ranges(self):
        h = system.History()
        for i in range(7300):                                       # два часа по секунде, с провалом
            if not 4000 <= i < 4300:
                h.append(1000.0 + i, {"cpu": float(i % 100), "gpu": math.nan if i % 2 else 5.0})
        now = 1000.0 + 7299
        short = h.read(180, ["cpu", "gpu"], now)
        self.assertTrue(180 <= len(short["t"]) <= 200)
        self.assertEqual(short["t"][-1], now)
        hour = h.read(3600, ["cpu"], now)
        self.assertTrue(540 <= len(hour["t"]) <= 560, len(hour["t"]))     # 600 точек без провала в 300 с
        self.assertTrue(all(b > a for a, b in zip(hour["t"], hour["t"][1:])))
        day = h.read(86400, ["cpu"], now)
        self.assertTrue(110 <= len(day["t"]) <= 121)
        gaps = [b - a for a, b in zip(day["t"], day["t"][1:])]
        self.assertGreater(max(gaps), 200)                          # провал не склеен
        self.assertAlmostEqual(h.peak("cpu", 3600, now), 99, delta=0.01)
        self.assertIsNone(h.peak("watts", 3600, now))
        json.dumps([short, hour, day], allow_nan=False)
        self.assertLess(len(h.fine.t), 4200)                        # старое удаляется

    def test_hour_points_do_not_shimmer(self):
        h = system.History()
        for i in range(3700):
            h.append(1000.0 + i, {"cpu": float(i % 7)})
        a = h.read(3600, ["cpu"], 4699.0)
        h.append(4700.0, {"cpu": 3.0})
        b = h.read(3600, ["cpu"], 4700.0)
        inner = dict(zip(a["t"][2:-2], a["cpu"][2:-2]))
        self.assertTrue(all(inner[t] == v for t, v in zip(b["t"], b["cpu"]) if t in inner))
        self.assertGreater(len(set(b["t"]) & set(inner)), 590)

    def test_menubar_text(self):
        s = dict(history.DEFAULT_SETTINGS, mb_cpu=True, mb_temp=True, mb_power=True, mb_network=True)
        got = system.menubar_items(s, {"cpu": 12.6, "t_cpu": 47.4, "watts": 8.6, "net_down": 1234567.0, "net_up": 350.0})
        self.assertEqual(got, [["ЦП", "13%"], ["ЧИП", "47°"], ["ВТ", "9"], ["↑ 0 кБ/с", "↓ 1,2 МБ/с"]])
        self.assertEqual(system.menubar_items(s, {})[0], ["ЦП", "—"])
        self.assertEqual([system.fmt_rate(v) for v in (None, 999, 1000, 99_400_000, 250e6, 1.5e9)],
                         ["—", "0 кБ/с", "1 кБ/с", "99,4 МБ/с", "250 МБ/с", "1,5 ГБ/с"])


if __name__ == "__main__":
    unittest.main()

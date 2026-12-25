import unittest

from tests.helpers import fixture  # noqa: F401
from netcheck import analysis, stats


class StatsTest(unittest.TestCase):
    def test_summarize_with_loss(self):
        st = stats.summarize([10.0, None, 12.0, 11.0, None])
        self.assertEqual((st["sent"], st["recv"], st["loss"]), (5, 3, 40.0))
        self.assertEqual((st["min"], st["median"], st["max"]), (10.0, 11.0, 12.0))
        self.assertEqual(st["jitter"], 1.5)  # |12-10|, |11-12| → среднее 1.5

    def test_summarize_empty(self):
        st = stats.summarize([None, None])
        self.assertEqual((st["recv"], st["loss"], st["median"], st["jitter"]), (0, 100.0, None, None))
        self.assertEqual(stats.summarize([])["loss"], None)

    def test_percentile(self):
        self.assertEqual(stats.percentile([1, 2, 3, 4], 50), 2.5)
        self.assertAlmostEqual(stats.percentile(list(range(1, 101)), 95), 95.05)
        self.assertIsNone(stats.percentile([], 50))

    def test_throughput_stability(self):
        steady = stats.throughput_stats([100, 100, 100, 100])
        self.assertEqual((steady["peak"], steady["stability"]), (100, 100))
        jumpy = stats.throughput_stats([10, 100, 10, 100])
        self.assertLess(jumpy["stability"], 10)
        self.assertEqual(stats.throughput_stats([])["peak"], None)

    def test_bucketize(self):
        ev = [(0.1, 1_250_000), (0.6, 1_250_000), (1.2, 2_500_000)]
        self.assertEqual(stats.bucketize(ev, 0, 2, 1), [20.0, 20.0])

    def test_rpm(self):
        self.assertEqual(stats.rpm_from_ms(100), 600)
        self.assertIsNone(stats.rpm_from_ms(0))


class GradeTest(unittest.TestCase):
    def test_bufferbloat_grades(self):
        cases = [(0, "A+"), (4.9, "A+"), (5, "A"), (29, "A"), (30, "B"), (59, "B"), (60, "C"), (199, "C"),
                 (200, "D"), (399, "D"), (400, "F"), (2000, "F"), (None, None)]
        for inc, g in cases:
            self.assertEqual(analysis.grade_for_increase(inc), g, inc)
        self.assertEqual(analysis.worse_grade("A", "C", None), "C")
        self.assertEqual(analysis.worse_grade(None), None)

    def test_ping_verdict_depends_on_game_type(self):
        self.assertEqual(analysis.ping_verdict(125, "competitive")[0], "warn")
        self.assertEqual(analysis.ping_verdict(125, "async")[0], "good")
        self.assertEqual(analysis.ping_verdict(None)[0], "bad")
        self.assertEqual(analysis.ping_verdict(25)[1], "отлично")

    def test_formatting(self):
        self.assertEqual(analysis.ms(4.25), "4,2 мс")
        self.assertEqual(analysis.ms(35.6), "36 мс")
        self.assertEqual(analysis.mbps(94.96), "95,0 Мбит/с")
        self.assertEqual(analysis.mbps(312.4), "312 Мбит/с")
        self.assertEqual(analysis.duration_text(45), "45 с")
        self.assertEqual(analysis.duration_text(94), "1 мин 34 с")
        self.assertEqual(analysis.duration_text(3 * 3600 + 54 * 60), "3 ч 54 мин")


def _probe(samples, method="icmp", ip="1.2.3.4"):
    from netcheck.stats import summarize
    return {"method": method, "ip": ip, "samples": samples, "stats": summarize(samples), "status": "ok"}


def _plan():
    return {"games": [
        {"id": "fortnite", "name": "Fortnite", "category": "game", "tolerance": "competitive", "regions": [
            {"key": "fortnite/de", "name": "Германия, Франкфурт", "group": "eu", "variants": [
                {"id": "epic-de", "host": "ping-de", "kind": "game", "tasks": ["icmp:ping-de"]},
                {"id": "aws", "host": "dynamodb", "kind": "proxy", "tasks": ["tcp:dynamodb:443"]}]},
            {"key": "fortnite/gb", "name": "Великобритания, Лондон", "group": "eu", "variants": [
                {"id": "epic-gb", "host": "ping-gb", "kind": "game", "tasks": ["icmp:ping-gb"]}]}]},
        {"id": "lol", "name": "League of Legends", "category": "game", "tolerance": "moba", "proxy_only": True, "regions": [
            {"key": "lol/euw", "name": "EU West (Амстердам)", "group": "eu", "variants": [
                {"id": "azure", "host": "westeurope", "kind": "proxy", "tasks": ["tcp:westeurope:443"]},
                {"id": "riot", "host": "104.160.141.3", "kind": "game", "tasks": ["icmp:104.160.141.3"]}]}]},
        {"id": "bs", "name": "Brawl Stars", "category": "game", "tolerance": "casual", "regions": [
            {"key": "bs/global", "name": "США, Орегон", "group": "na", "variants": [
                {"id": "bs", "host": "game.brawlstarsgame.com", "kind": "login", "tasks": ["tcp:game.brawlstarsgame.com:9339"]}]}]},
    ], "tasks": {}}


class GamesAnalysisTest(unittest.TestCase):
    def setUp(self):
        self.idle = {
            "icmp:ping-de": _probe([35.0, 34.0, 36.0, 35.0]),
            "tcp:dynamodb:443": _probe([36.0, 37.0], "tcp"),
            "icmp:ping-gb": _probe([None, None, None, None]),
            "tcp:westeurope:443": _probe([40.0, 41.0], "tcp"),
            "icmp:104.160.141.3": _probe([None, None]),
            "tcp:game.brawlstarsgame.com:9339": _probe([175.0, 176.0], "tcp"),
        }

    def test_real_server_preferred_over_estimate(self):
        g = analysis.games_table(_plan(), self.idle)[0]
        de = g["regions"][0]
        self.assertEqual(de["kind"], "game")
        self.assertFalse(de["estimate"])
        self.assertEqual(de["median"], 35.0)
        gb = g["regions"][1]
        self.assertIsNone(gb["median"])
        self.assertEqual(gb["verdict"], "нет ответа")
        self.assertEqual(g["best"]["key"], "fortnite/de")

    def test_estimate_is_flagged_when_game_server_silent(self):
        lol = analysis.games_table(_plan(), self.idle)[1]
        r = lol["regions"][0]
        self.assertTrue(r["estimate"])
        self.assertEqual(r["kind"], "proxy")
        self.assertEqual(r["median"], 40.5)
        self.assertEqual(len(r["game_failed"]), 1)  # адрес Riot не ответил — это видно, а не скрыто

    def test_login_only_game_still_reported(self):
        bs = analysis.games_table(_plan(), self.idle)[2]
        self.assertTrue(bs["best"]["login_only"])
        self.assertEqual(bs["best"]["median"], 175.5)

    def test_under_load_rows_and_sentence(self):
        meas = {"idle": self.idle,
                "download": {"icmp:ping-de": _probe([180.0, 175.0, 185.0])},
                "upload": {"icmp:ping-de": _probe([60.0, 62.0])}}
        rows = analysis.under_load_table(_plan(), meas, ["icmp:ping-de"])
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["idle"], r["download"], r["upload"], r["increase"], r["grade"]), (35.0, 180.0, 61.0, 145.0, "C"))
        self.assertEqual(analysis.under_load_sentence(r),
                         "Fortnite — Германия, Франкфурт: в покое 35 мс, при скачивании 180 мс, при отдаче 61 мс")


class SpeedAnalysisTest(unittest.TestCase):
    def _speed(self, idle, down_lat, up_lat, down=95.0, up=20.0):
        return {"cloudflare": {
            "latency": {"idle": {"median": idle}},
            "download": {"mbps": {"mean": down, "peak": down * 1.05, "median": down, "p95": down, "stability": 95},
                         "latency": {"median": down_lat}, "icmp_loss": 0},
            "upload": {"mbps": {"mean": up, "peak": up * 1.1, "median": up, "p95": up, "stability": 90},
                       "latency": {"median": up_lat}, "icmp_loss": 3.0}}}

    def test_bufferbloat_conclusion_explains_and_advises(self):
        concl, summary = analysis.analyze_speed(self._speed(10, 95, 40), {})
        self.assertEqual(summary["grade"], "C")
        self.assertEqual(summary["grade_download"], "C")
        self.assertEqual(summary["grade_upload"], "B")  # +30 мс — уже B (A — меньше 30)
        bb = [c for c in concl if c["area"] == "bufferbloat" and c["level"] == "bad"][0]
        self.assertIn("SQM", bb["advice"])
        self.assertIn("85,5 Мбит/с", bb["advice"])  # 90% от 95
        self.assertTrue(any("Потери пакетов при отдаче" in c["title"] for c in concl))

    def test_good_connection(self):
        concl, summary = analysis.analyze_speed(self._speed(10, 12, 13), {})
        self.assertEqual(summary["grade"], "A+")  # +2/+3 мс
        self.assertFalse([c for c in concl if c["level"] == "bad"])

    def test_capabilities_and_transfer(self):
        _, summary = analysis.analyze_speed(self._speed(10, 12, 13, down=30, up=3), {})
        caps = {c["activity"]: c["verdict"] for c in analysis.capabilities(summary, 25, 20, 2, 0)}
        self.assertEqual(caps["Видео 4K (YouTube, Netflix)"], "ok")
        self.assertEqual(caps["Облачный гейминг 4K"], "bad")
        self.assertEqual(caps["Стрим на Twitch/YouTube 1080p60"], "bad")
        # тест скорости не пингует игры: вывод «нет ответа от игровых серверов» был бы неправдой
        blind = {c["activity"]: c for c in analysis.capabilities(summary, None, None, 2, 0, games_tested=False)}
        self.assertEqual(blind["Соревновательные онлайн-игры"]["verdict"], "skip")
        self.assertNotIn("нет ответа", " ".join(c["reason"] for c in blind.values()))
        silent = {c["activity"]: c for c in analysis.capabilities(summary, None, None, 2, 0)}
        self.assertEqual((silent["Казуальные игры, MMO, стратегии"]["verdict"], silent["Казуальные игры, MMO, стратегии"]["reason"]), ("bad", "нет ответа от игровых серверов"))
        # скорости с запасом, но под нагрузкой растёт пинг: причина именно в этом, а не «нужно ≥ 45, сейчас 95»
        _, lagging = analysis.analyze_speed(self._speed(10, 150, 60, down=95, up=22), {})
        caps = {c["activity"]: c for c in analysis.capabilities(lagging, 25, 20, 2, 0)}
        for name in ("Облачный гейминг 4K", "Стрим на Twitch/YouTube 1080p60", "Видеозвонки HD (Zoom, Discord, FaceTime)"):
            self.assertEqual(caps[name]["verdict"], "warn", name)
            self.assertIn("мешает bufferbloat", caps[name]["reason"], name)
            self.assertNotIn("нужно ≥", caps[name]["reason"], name)
        tr = analysis.transfer_times(summary, 30, 3)
        one_gb = tr["download"][0]
        self.assertEqual(one_gb["item"], "Файл 1 ГБ")
        self.assertEqual(one_gb["seconds"], round(8000 / 27))  # 1 ГБ = 8000 Мбит при 90% от 30 Мбит/с
        self.assertEqual(tr["mb_per_s_down"], 3.4)


class WifiAnalysisTest(unittest.TestCase):
    def test_weak_24ghz_crowded(self):
        from netcheck import parsers
        from tests.helpers import fixture_json
        w = parsers.parse_airport_json(fixture_json("airport_macos12.json"))
        concl = analysis.analyze_wifi(w, {"type": "wifi"}, 120)
        titles = " | ".join(c["title"] for c in concl)
        self.assertIn("слабый", titles)
        self.assertIn("2,4 ГГц", titles)
        self.assertIn("соседних сетей на том же канале", titles)
        crowd = [c for c in concl if "соседних" in c["title"]][0]
        self.assertIn("канал 1", crowd["advice"])  # 1 свободнее, чем 6 и 11 у соседей
        self.assertTrue(any("144" in c["title"] for c in concl))  # скорость связи ограничивает

    def test_ethernet(self):
        concl = analysis.analyze_wifi({}, {"type": "ethernet"}, 100)
        self.assertEqual(concl[0]["title"], "Подключение по кабелю")


class BaseAnalysisTest(unittest.TestCase):
    def test_local_wifi_problem(self):
        base = {"gateway": _probe([2.0, 45.0, 3.0, None, 60.0]), "1.1.1.1": _probe([20.0, 60.0, 22.0, 70.0])}
        concl = analysis.analyze_base(base, {"type": "wifi"})
        self.assertEqual(concl[0]["area"], "router")
        self.assertIn("причина в Wi-Fi", concl[0]["text"])

    def test_isp_loss_only(self):
        base = {"gateway": _probe([1.0, 1.2, 1.1, 1.0]), "1.1.1.1": _probe([9.0, None, 9.5, None, 9.2])}
        concl = analysis.analyze_base(base, {"type": "ethernet"})
        self.assertTrue(any(c["area"] == "isp" and c["level"] == "bad" for c in concl))
        one = analysis.analyze_base({"gateway": _probe([1.0] * 4), "1.1.1.1": _probe([9.0, None, 9.5, 9.2])}, {"type": "ethernet"})
        self.assertTrue(any(c["area"] == "isp" and c["level"] == "info" for c in one))  # один пакет — только справка


class DnsBaseTest(unittest.TestCase):
    def test_dns_failures_and_slowness(self):
        from netcheck.stats import summarize
        dead = analysis.analyze_base({"dns": {"stats": summarize([None, None, None])}}, {})
        self.assertEqual((dead[0]["area"], dead[0]["level"]), ("dns", "bad"))
        slow = analysis.analyze_base({"dns": {"stats": summarize([200.0, 400.0, None])}}, {})
        self.assertEqual(slow[0]["level"], "warn")
        fine = analysis.analyze_base({"dns": {"stats": summarize([12.0, 15.0, 9.0])}}, {})
        self.assertFalse([c for c in fine if c["area"] == "dns"])


class RouterSeverityTest(unittest.TestCase):
    def test_single_lost_packet_is_only_a_warning(self):
        concl = analysis.analyze_base({"gateway": _probe([2.0] * 9 + [None])}, {"type": "wifi"})
        self.assertEqual(concl[0]["level"], "warn")
        self.assertIn("потеряно 1 из 10", concl[0]["title"])
        self.assertNotIn("задержка", concl[0]["title"])

    def test_repeated_loss_is_serious(self):
        concl = analysis.analyze_base({"gateway": _probe([2.0] * 8 + [None, None])}, {"type": "wifi"})
        self.assertEqual(concl[0]["level"], "bad")


class HistoryCompareTest(unittest.TestCase):
    def test_compare(self):
        hist = [{"id": "b", "download": 100.0, "idle_ping": 10.0}, {"id": "c", "download": 100.0, "idle_ping": 10.0}]
        cmp = analysis.compare_with_history({"id": "a", "download": 50.0, "idle_ping": 10.1}, hist)
        m = {x["key"]: x for x in cmp["metrics"]}
        self.assertEqual(m["download"]["pct"], -50)
        self.assertFalse(m["download"]["better"])
        self.assertTrue(m["idle_ping"]["same"])


if __name__ == "__main__":
    unittest.main()

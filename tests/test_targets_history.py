import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.helpers import ROOT  # noqa: F401
from netcheck import history, paths, targets


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_bundled_catalog_valid(self):
        cat = targets.load_catalog(self.tmp)
        self.assertEqual(cat["warnings"], [])
        ids = [g["id"] for g in cat["games"]]
        for need in ("fortnite", "cs2", "dota2", "valorant", "lol", "apex", "overwatch2", "cod", "rocketleague",
                     "hypixel", "pubg", "roblox", "wow", "brawlstars", "clashroyale", "clashofclans", "aws", "gcp", "azure"):
            self.assertIn(need, ids)
        fortnite = [g for g in cat["games"] if g["id"] == "fortnite"][0]
        groups = {r["group"] for r in fortnite["regions"]}
        self.assertTrue({"eu", "na", "sa", "asia", "oce", "me"} <= groups)  # все регионы, не только Европа

    def test_every_variant_has_check_or_is_dynamic(self):
        """Каждый адрес в каталоге проверен перед выпуском (DNS + ping/TCP) — либо помечен."""
        with open(paths.resource("servers.json"), encoding="utf-8") as f:
            doc = json.load(f)
        for g in doc["games"]:
            for r in g["regions"]:
                for v in r["variants"]:
                    self.assertIn("check", v, "%s/%s/%s" % (g["id"], r["id"], v["host"]))
                    self.assertIn(v["check"]["dns"], ("ok", "ip"), v["host"])

    def test_proxies_are_labelled(self):
        cat = targets.load_catalog(self.tmp)
        for g in cat["games"]:
            for r in g["regions"]:
                for v in r["variants"]:
                    if v["kind"] == "proxy":
                        self.assertIn("ориентир", (v.get("label") or "") + (v.get("note") or "") + (g.get("note") or ""),
                                      "ориентир должен быть подписан: %s" % v["host"])

    def test_user_override_and_validation(self):
        user = {"games": [
            {"id": "fortnite", "name": "Fortnite (мой)", "regions": [
                {"id": "x", "group": "eu", "name": "Мой сервер", "variants": [{"host": "10.0.0.1", "methods": ["icmp", {"type": "tcp", "port": 7777}]}]}]},
            {"id": "mygame", "name": "Моя игра", "regions": [
                {"id": "r", "group": "zz", "name": "Регион", "variants": [
                    {"host": "example.org", "methods": [{"type": "udp"}]},
                    {"host": "example.com", "methods": [{"type": "tcp", "port": 99999}, "icmp"]}]}]},
            {"name": "без id"}]}
        with open(os.path.join(self.tmp, "servers.json"), "w", encoding="utf-8") as f:
            json.dump(user, f, ensure_ascii=False)
        cat = targets.load_catalog(self.tmp)
        by = {g["id"]: g for g in cat["games"]}
        self.assertEqual(by["fortnite"]["name"], "Fortnite (мой)")
        self.assertEqual(by["fortnite"]["regions"][0]["variants"][0]["methods"][1], {"type": "tcp", "port": 7777})
        mg = by["mygame"]["regions"][0]
        self.assertEqual(mg["group"], "eu")  # неизвестная группа → eu, с предупреждением
        self.assertEqual([v["host"] for v in mg["variants"]], ["example.com"])
        self.assertEqual(mg["variants"][0]["methods"], [{"type": "icmp"}])
        self.assertTrue(any("без id" in w or "#2" in w for w in cat["warnings"]))
        self.assertTrue(any("неверный метод" in w for w in cat["warnings"]))

    def test_broken_user_file_does_not_crash(self):
        with open(os.path.join(self.tmp, "servers.json"), "w") as f:
            f.write("{сломано")
        cat = targets.load_catalog(self.tmp)
        self.assertTrue(cat["games"])
        self.assertTrue(any("не удалось прочитать" in w for w in cat["warnings"]))

    def test_task_keys(self):
        self.assertEqual(targets.task_key({"type": "icmp"}, "h"), "icmp:h")
        self.assertEqual(targets.task_key({"type": "tcp", "port": 443}, "h"), "tcp:h:443")
        self.assertEqual(targets.task_key({"type": "http", "url": "https://x/y"}, "h"), "http:https://x/y")


class SteamAndPlanTest(unittest.TestCase):
    def test_sdr_snapshot_fallback_and_grouping(self):
        with mock.patch.object(targets, "_SDR_MEMO", {}), mock.patch("netcheck.paths.cache_dir", return_value=tempfile.mkdtemp()):
            regions, source = targets.steam_regions(730, allow_network=False)
        self.assertIn("встроенная копия", source)
        by = {r["id"]: r for r in regions}
        self.assertEqual(by["waw"]["name"], "Польша, Варшава")
        self.assertEqual(by["waw"]["group"], "eu")
        self.assertEqual(by["waw"]["variants"][0]["kind"], "relay")
        self.assertEqual(by["sgp"]["group"], "asia")
        self.assertNotIn("ctu", by)  # POP без ретрансляторов пропускается
        self.assertTrue(any(r["group"] == "cn" for r in regions))

    def test_sort_europe_first_by_distance(self):
        cat = targets.expand_dynamic(targets.load_catalog(tempfile.mkdtemp()), allow_network=False)
        targets.sort_regions(cat, {"lat": 50.0, "lon": 15.0})
        cs2 = [g for g in cat["games"] if g["id"] == "cs2"][0]
        self.assertEqual(cs2["regions"][0]["group"], "eu")
        self.assertIn(cs2["regions"][0]["id"], ("waw", "vie", "dvie"))  # ближайшие к середине Европы
        groups = [r["group"] for r in cs2["regions"]]
        self.assertEqual(groups, sorted(groups, key=lambda x: ["eu", "me", "na", "sa", "asia", "oce", "af", "cn"].index(x)))
        ow = [g for g in cat["games"] if g["id"] == "overwatch2"][0]
        eu = [r for r in ow["regions"] if r["group"] == "eu"]
        self.assertEqual(eu[-1]["id"], "eu-login")  # вход — после игровых адресов

    def test_plan_dedupes_tasks_and_respects_favorites(self):
        cat = targets.expand_dynamic(targets.load_catalog(tempfile.mkdtemp()), allow_network=False)
        targets.sort_regions(cat)
        settings = {"selection": ["valorant/fra", "apex/fra", "aws/eu-central-1", "fortnite/de"], "favorites": ["fortnite/de"]}
        plan = targets.build_plan(cat, settings)
        self.assertEqual(sorted(g["id"] for g in plan["games"]), ["apex", "aws", "fortnite", "valorant"])
        keys = list(plan["tasks"])
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys.count("tcp:dynamodb.eu-central-1.amazonaws.com:443"), 1)  # один замер на 4 игры
        only_fav = targets.build_plan(cat, dict(settings, only_favorites=True))
        self.assertEqual([g["id"] for g in only_fav["games"]], ["fortnite"])
        self.assertTrue(only_fav["games"][0]["regions"][0]["favorite"])

    def test_default_selection_is_europe(self):
        cat = targets.expand_dynamic(targets.load_catalog(tempfile.mkdtemp()), allow_network=False)
        targets.sort_regions(cat)
        sel = targets.default_selection(cat)
        self.assertIn("fortnite/de", sel)
        self.assertNotIn("fortnite/va", sel)
        self.assertIn("hypixel/na", sel)  # у игры нет Европы — берём её регион


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"NETCHECK_DATA_DIR": self.tmp})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _res(self, rid, dl):
        return {"id": rid, "mode": "speed", "started_at": "2026-12-02T10:00:00+02:00",
                "analysis": {"history_summary": {"id": rid, "mode": "speed", "download": dl}}}

    def test_save_list_load_delete(self):
        history.save_result(self._res("20261202-100000-speed", 50))
        history.save_result(self._res("20261202-110000-speed", 60))
        items = history.list_results()
        self.assertEqual([i["id"] for i in items], ["20261202-110000-speed", "20261202-100000-speed"])
        self.assertEqual(history.load_result("20261202-100000-speed")["id"], "20261202-100000-speed")
        self.assertIsNone(history.load_result("../../etc/passwd"))
        self.assertTrue(history.delete_result("20261202-100000-speed"))
        self.assertEqual(len(history.list_results()), 1)

    def test_corrupt_index_is_rebuilt(self):
        history.save_result(self._res("20261202-100000-speed", 50))
        with open(os.path.join(paths.history_dir(), "index.json"), "w") as f:
            f.write("{oops")
        self.assertEqual([i["id"] for i in history.list_results()], ["20261202-100000-speed"])

    def test_settings_validation(self):
        s = history.save_settings({"profile": "turbo", "ping_count": 1000, "theme": "dark", "selection": ["a/b", 5],
                                   "favorites": "x", "unknown": 1, "home": {"lat": 50.0, "lon": 30.0}})
        self.assertEqual(s["profile"], "standard")
        self.assertEqual(s["ping_count"], 100)
        self.assertEqual(s["theme"], "dark")
        self.assertEqual(s["selection"], ["a/b"])
        self.assertEqual(s["favorites"], [])
        self.assertNotIn("unknown", s)
        self.assertEqual(history.load_settings()["home"], {"name": "", "lat": 50.0, "lon": 30.0})
        # NaN/∞, координаты вне Земли и огромное имя не сохраняются (NaN ломал JSON для интерфейса)
        for bad in ({"lat": float("nan"), "lon": 1}, {"lat": 1, "lon": float("inf")}, {"lat": 91, "lon": 0},
                    {"lat": True, "lon": 0}, "x"):
            history.save_settings({"home": bad})
            self.assertEqual(history.load_settings()["home"], {"name": "", "lat": 50.0, "lon": 30.0})
        history.save_settings({"home": {"name": "A" * 10000, "lat": 1, "lon": 2, "evil": 1}})
        self.assertEqual(history.load_settings()["home"], {"name": "A" * 80, "lat": 1.0, "lon": 2.0})
        s = history.save_settings({"selection": None})
        self.assertIsNone(s["selection"])


if __name__ == "__main__":
    unittest.main()

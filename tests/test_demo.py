"""The invented server goes through the real engine: a cheap test of the whole chain."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machinemap import config as cfg
from machinemap import demo
from machinemap.engine import Engine
from machinemap.i18n import Translator
from machinemap.place import Rules


class Demo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        with open(os.path.join(self.tmp.name, "config.json"), "w", encoding="utf8") as f:
            json.dump({"docker": False, "n8n": False, "databases": False, "disk_walk": False, "jobs": {"file": os.path.join(self.tmp.name, "jobs.txt")}}, f)
        os.makedirs(os.path.join(self.tmp.name, "connectors"))
        with open(os.path.join(self.tmp.name, "jobs.txt"), "w", encoding="utf8") as f:
            f.write("Copy of the accounts | 0 3 * * * | 2026-01-31T03:00:00Z | failed\n")
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "examples", "connectors", "example.py"), encoding="utf8") as f, open(os.path.join(self.tmp.name, "connectors", "jobs.py"), "w", encoding="utf8") as g:
            g.write(f.read())
        self.system = demo.System()
        with open(os.path.join(self.tmp.name, "sizes.json"), "w", encoding="utf8") as f:
            json.dump(demo.sizes(self.system), f)
        with open(os.path.join(self.tmp.name, "rules.json"), "w", encoding="utf8") as f:
            json.dump({"rules": [{"match": "c:grafana", "n": "Curves"}, {"match": "c:*", "n": "Too late", "r": "x"}, {"match": "s:printing", "hide": True}]}, f)
        self.e = Engine(cfg.load(self.tmp.name), self.system, Translator("en"))
        self.e.measure()
        self.e.inventory()
        self.e.summarise()

    def tearDown(self):
        self.e.history.close()
        self.tmp.cleanup()

    def test_nothing_is_lost(self):
        self.assertEqual({k: v for k, v in self.e.sources.items() if not v["ok"]}, {})
        c = self.e.coverage()
        self.assertGreater(c["total"], 45)
        self.assertGreaterEqual(c["mem"], 99)
        self.assertGreaterEqual(c["disk"], 97)

    def test_first_rule_wins(self):
        self.assertEqual(self.e.pieces["c:Grafana"]["n"], "Curves")
        self.assertEqual(self.e.pieces["c:Grafana"]["r"], "x")
        self.assertNotIn("s:Printing", self.e.pieces)

    def test_example_connector(self):
        q = self.e.pieces["t:jobs:Copy of the accounts"]
        self.assertEqual((q["s"], q["p"], q["when"]), ("ko", "Automations", "every day at 3:00"))
        self.assertEqual(self.e.connectors["jobs"].runs()[0][3], 1)
        self.assertEqual(self.e.connectors["jobs"].runs(), [])

    def test_questions_of_the_page(self):
        now = time.time()
        self.e.history.add(now // 60 * 60, {"*": (1, 1, 0, 0)}, 10, 100, 70, {"Shop": (1, 1)})
        for q in (("state", {}), ("night", {"n": "0"}), ("replay", {}), ("replay", {"day": time.strftime("%Y-%m-%d")}), ("disk", {}), ("run", {"key": "t:Night backup"}), ("inside", {"id": "c:Immich"})):
            json.dumps(self.e.ask(*q))

    def test_a_rule_without_explanation_hides_nothing(self):
        n = self.e.coverage()["unknown"]
        self.e.placer.rules.list = []
        self.e.publish()
        self.assertGreaterEqual(self.e.coverage()["unknown"], n - 1)


class Files(unittest.TestCase):
    def test_measure_of_a_folder(self):
        from machinemap import sizes
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "disk", "films"))
            for n in ("a.mkv", "copy.mkv"):
                with open(os.path.join(d, "disk", "films", n), "wb") as h:
                    h.write(b"x" * 60_000_000)
            r = sizes.measure({"nt": "windows", "posix": "macos" if sys.platform == "darwin" else "linux"}[os.name], [os.path.join(d, "disk")], [], os.path.join(d, "sizes.json"))
            self.assertEqual(r["files"], 2)
            # asked directly: what lies in a temporary folder is "to have back", so it is not looked at for duplicates
            films = [(60_000_000, os.path.join(d, "disk", "films", n)) for n in ("a.mkv", "copy.mkv")]
            self.assertEqual([len(paths) for _, paths in sizes.same(films)[0]], [2])

    def test_mark_of_windows_editors_and_mistakes(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "config.json")
            with open(f, "w", encoding="utf-8-sig") as h:
                h.write('{"name": "Ok"}')
            self.assertEqual(cfg.load(d)["name"], "Ok")
            with open(f, "w", encoding="utf8") as h:
                h.write('{"name": }')
            with self.assertRaisesRegex(ValueError, "config.json is not valid JSON"):
                cfg.load(d)
            for text in ("[{]", '[{"n": "no match"}]'):
                with open(os.path.join(d, "rules.json"), "w", encoding="utf8") as h:
                    h.write(text)
                self.assertIn("rules.json", Rules(os.path.join(d, "rules.json")).error)


@unittest.skipUnless(os.name == "nt", "Windows only")
class Windows(unittest.TestCase):
    def test_several_triggers(self):
        from machinemap.systems.windows import schedule
        self.assertEqual(schedule([{"t": 9}, {"t": 1, "i": "PT1H", "s": "2026-01-01T08:00:00"}]), "@every 3600")
        self.assertEqual(schedule([{"t": 9}, {"t": 2, "s": "2026-01-01T08:05:00"}, {"t": 1, "i": "PT5M", "e": False}]), "5 8 * * *")
        self.assertEqual(schedule([]), "")

    def test_store_names(self):
        from machinemap.systems.windows import store_name
        self.assertEqual(store_name("Microsoft.WinAppRuntime.Main.1.8", ""), "Win App Runtime")
        self.assertEqual(store_name("1527c705-839a-4832-9118-54d4Bd6a0c89", "C:\\Windows\\SystemApps\\Microsoft.Windows.FilePicker_cw5n1h2txyewy"), "File Picker")


if __name__ == "__main__":
    unittest.main()

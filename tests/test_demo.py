"""The invented server goes through the real engine: a cheap test of the whole chain."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machinemap import config as cfg
from machinemap import demo, disks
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


class Disks(unittest.TestCase):
    G = 1e9

    def volume(self, name, disk, total, used, free, **more):
        return {"path": "/v/" + name, "name": name, "label": name, "total": total * self.G, "used": used * self.G, "free": free * self.G, "main": False, "disk": disk, "pool": disk, "kind": "disk", "hw": ""} | more

    def test_volumes_of_one_disk_are_counted_once(self):
        # an APFS disk: every volume answers with the size of the whole, except the one that has a limit of its own
        d = disks.group([self.volume("Limited", "a", 200, 84, 116), self.volume("Films", "a", 4000, 900, 2400), self.volume("Games", "a", 4000, 616, 2400), self.volume("/", "b", 250, 200, 50, main=True, kind="ssd")])
        self.assertEqual([(x["id"], round(x["total"] / self.G), round(x["used"] / self.G)) for x in d], [("b", 250, 200), ("a", 4000, 1600)])

    def test_names(self):
        with tempfile.TemporaryDirectory() as f:
            drives = [self.volume("/", "in", 250, 200, 50, main=True, kind="ssd"), self.volume("Work", "s", 1024, 1, 1023, kind="ssd"), self.volume("Films", "d", 4000, 1, 3999), self.volume("Old", "e", 4000, 1, 3999), self.volume("K", "k", 64, 1, 63, kind="stick")]
            names = lambda lang, own=None: [x["n"] for x in disks.Disks(f, demo.System, Translator(lang), own).refresh(drives)]
            self.assertEqual(names("en"), ["Internal", "SSD 1 TB", "Disk 4 TB, Films", "Disk 4 TB, Old", "USB stick"])
            self.assertEqual(names("fr", {"Work": "Bureau"}), ["Interne", "Bureau", "Disque 4 To, Films", "Disque 4 To, Old", "Clé USB"])

    def test_an_unplugged_disk_stays(self):
        with tempfile.TemporaryDirectory() as f:
            a, b = self.volume("/", "in", 250, 200, 50, main=True), self.volume("Work", "s", 1000, 400, 600, kind="ssd")
            d = disks.Disks(f, demo.System, Translator("en"))
            d.refresh([a, b])
            d.refresh([a])
            self.assertEqual([(x["id"], x["on"], x["used"]) for x in d.rows()], [("in", True, 200000), ("s", False, 400000)])
            again = disks.Disks(f, demo.System, Translator("en"))       # and after a restart as well
            self.assertEqual([x["on"] for x in again.refresh([a])], [True, False])
            again.known["s"]["seen"] -= disks.FORGET + 1
            self.assertEqual([x["id"] for x in again.refresh([a])], ["in"])

    def test_measure(self):
        with tempfile.TemporaryDirectory() as d:
            v = os.path.join(d, "disk")
            os.makedirs(os.path.join(v, "Photos", "2026"))
            os.makedirs(os.path.join(v, "Films"))
            for p, mb in ((("Photos", "2026", "a.mov"), 40), (("Films", "b.mkv"), 20), (("loose.zip",), 5)):
                with open(os.path.join(v, *p), "wb") as h:
                    h.write(b"x" * mb * 1_000_000)
            kind = {"nt": "windows", "posix": "macos" if sys.platform == "darwin" else "linux"}[os.name]
            drives = [self.volume("X", "x", 1, .065, .935, path=v)]
            disks.measure(kind, drives, d)
            x = disks.Disks(d, demo.System, Translator("en"))
            x.refresh(drives)
            t = x.one("x")["vols"][0]
            self.assertEqual([k["n"] for k in t["k"]], ["Photos", "Films", "Small folders and loose files"])
            self.assertAlmostEqual(t["k"][0]["mb"], 40, delta=1)
            self.assertEqual(t["k"][0]["k"][0][0], "2026")
            self.assertEqual(disks.due(d, disks.group(drives), time.time()), [])

    def test_what_goes_wrong_with_a_disk(self):
        with tempfile.TemporaryDirectory() as d:
            v = os.path.join(d, "disk")
            os.makedirs(os.path.join(v, "Films"))
            with open(os.path.join(v, "Films", "a.mkv"), "wb") as h:
                h.write(b"x" * 9_000_000)
            kind = {"nt": "windows", "posix": "macos" if sys.platform == "darwin" else "linux"}[os.name]
            drives = [self.volume("X", "x", 1, .009, .991, path=v)]
            disks.measure(kind, drives, d)
            before = disks.read(d, "outside.json")
            # unplugged on the way: what was known stays
            drives[0]["path"] = v + "-gone"
            self.assertRaises(OSError, disks.measure, kind, drives, d)
            self.assertEqual(disks.read(d, "outside.json"), before)
            # the same disk behind another letter is still known, a new volume asks for a measure
            self.assertEqual(disks.due(d, disks.group(drives), time.time()), [])
            self.assertEqual(disks.due(d, disks.group([*drives, self.volume("Y", "x", 1, .1, .9)]), time.time()), ["x"])
            # two volumes of the same name are two volumes, and a name that is not valid text can be written
            twins = disks.group([self.volume("Backup", "x", 1, .1, .9, path="/a"), self.volume("Backup", "x", 1, .1, .9, path="/b")])[0]["vols"]
            self.assertEqual(len({x["n"] for x in twins}), 2)
            disks.write(d, "t.json", [disks.base("/x/\udce9t\udce9")])

    def test_a_disk_that_fails_does_not_hold_the_others(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "config.json"), "w", encoding="utf8") as f:
                json.dump({"docker": False, "n8n": False, "databases": False}, f)
            s, asked = demo.System(), []
            e = Engine(cfg.load(d), s, Translator("en"))
            e.size_state["at"] = time.time()

            def command(*what):
                asked.append(what[1])
                if what[1] == "demo-ssd":
                    raise OSError("bad")
                return True
            e.sizes_command = command
            e.walk_disk()
            e.walk_disk()
            self.assertEqual(asked, ["demo-ssd", "demo-disk", "demo-disk"])
            e.history.close()

    def test_two_disks_inside(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "config.json"), "w", encoding="utf8") as f:
                json.dump({"docker": False, "n8n": False, "databases": False, "disk_walk": False}, f)
            s = demo.System()
            s.drives = lambda: [self.volume("/", "one", 480, 300, 180, main=True, path="/"), self.volume("films", "two", 200, 74.8, 125.2, main=True, path="/srv/films")]
            with open(os.path.join(d, "sizes.json"), "w", encoding="utf8") as f:
                json.dump(demo.sizes(s), f)
            e = Engine(cfg.load(d), s, Translator("en"))
            e.measure()
            e.inventory()
            e.summarise()
            on = e.summary["on"]
            self.assertEqual(sorted(on), ["one", "two"])
            self.assertEqual({k: v for k, v in on["two"].items() if v}, {"d:/srv/films": 74800})
            self.assertNotIn("d:/srv/films", on["one"])
            e.history.close()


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

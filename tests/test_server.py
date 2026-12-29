"""python -m unittest discover tests"""
import http.client
import json
import os
import sys
import tempfile
import threading
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machinemap import config as cfg
from machinemap import server


def engine():
    e = types.SimpleNamespace(system=types.SimpleNamespace(kind="linux"), t=None, sources={}, pieces={}, count={}, ready=threading.Event(), pages=set())
    e.ask = lambda what, q: {"asked": what}
    return e


class Web(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.c = cfg.load(self.tmp.name)
        self.c["port"] = 0
        cfg.write(self.c, "machines.json", [{"id": "other", "name": "Other", "agent": "http://127.0.0.1:9"}])

    def start(self):
        s = server.serve(self.c, engine())
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.port = s.server_address[1]

    def tearDown(self):
        self.doCleanups()
        self.tmp.cleanup()

    def ask(self, method, path, body=None, **headers):
        k = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        k.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = k.getresponse()
        d = r.read()
        k.close()
        return r.status, json.loads(d) if d[:1] in b"{[" else d

    def test_alone_by_default(self):
        self.start()
        self.assertEqual([m["id"] for m in self.ask("GET", "/api/machines")[1]["machines"]], ["self"])
        self.assertEqual(self.ask("GET", "/m/other/api/state")[0], 404)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "token")))

    def test_group_is_an_option(self):
        self.c["group"] = True
        self.start()
        self.assertEqual([m["id"] for m in self.ask("GET", "/api/machines")[1]["machines"]], ["self", "other"])
        self.assertEqual(self.ask("GET", "/m/other/api/state")[0], 502)

    def test_other_sites_are_refused(self):
        self.start()
        self.assertEqual(self.ask("GET", "/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("GET", "/api/state")[1], {"asked": "state"})

    def test_projects(self):
        self.start()
        v = [{"id": "v1", "name": "Shop", "machine": "self", "projects": ["Shop"]}]
        here = f"127.0.0.1:{self.port}"
        self.assertEqual(self.ask("POST", "/api/views", json.dumps(v), Origin="http://evil.example", Content_Type="application/json")[0], 403)
        self.assertEqual(self.ask("POST", "/api/views", json.dumps(v), Origin="http://" + here, Content_Type="application/json")[1]["views"], v)


if __name__ == "__main__":
    unittest.main()

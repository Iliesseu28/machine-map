"""n8n workflows, on or off, and their runs, through the official API.

config.json: "n8n": {"url": "https://n8n.example.com", "key_env": "N8N_API_KEY"}. The key is read from the environment or from "key_file": it is never written in config.json.
n8n on this same machine with its default SQLite file: {"url": "...", "database": "/path/to/database.sqlite"} needs no key; the file is opened read only.
"""
import contextlib
import glob
import json
import os
import sqlite3
import time
import urllib.request

from ..history import epoch


class Connector:
    def __init__(self, config, system):
        self.url = (config.get("url") or "").rstrip("/")
        if not self.url:
            raise LookupError("n8n")
        self.config, self.seen, self.file = config, set(), config.get("database")

    def rows(self, sql):
        found = glob.glob(os.path.expanduser(self.file))
        if not found:
            raise OSError("n8n database not found: " + self.file)
        with contextlib.closing(sqlite3.connect(f"file:{found[0]}?mode=ro", uri=True, timeout=3)) as c:
            c.row_factory = sqlite3.Row
            return [dict(x) for x in c.execute(sql)]

    def workflows(self):
        if self.file:
            for w in self.rows("select * from workflow_entity"):
                yield w | {"nodes": json.loads(w["nodes"] or "[]")}
            return
        cursor = ""
        while cursor is not None:
            d = self.get("workflows?limit=100" + cursor)
            yield from d["data"]
            cursor = "&cursor=" + d["nextCursor"] if d.get("nextCursor") else None

    def executions(self):
        """The last ones, newest first."""
        if not self.file:
            return self.get("executions?limit=250").get("data", [])
        utc = lambda x: x and x.replace(" ", "T").rstrip("Z") + "Z"      # written in UTC, without saying so
        rows = self.rows("select id, workflowId, status, startedAt, stoppedAt from execution_entity where id > (select max(id) from execution_entity) - 4000 order by id desc")
        return [x | {"startedAt": utc(x["startedAt"]), "stoppedAt": utc(x["stoppedAt"])} for x in rows]

    def key(self):
        f = self.config.get("key_file")
        if f:
            with open(os.path.expanduser(f), encoding="utf8") as h:
                return h.read().strip()
        return os.environ[self.config.get("key_env", "N8N_API_KEY")]

    def get(self, path):
        q = urllib.request.Request(self.url + "/api/v1/" + path, headers={"X-N8N-API-KEY": self.key(), "Accept": "application/json"})
        with urllib.request.urlopen(q, timeout=20) as r:
            return json.load(r)

    @staticmethod
    def cron(w):
        for n in w.get("nodes") or []:
            if n.get("disabled") or "schedule" not in n.get("type", "").lower() and "cron" not in n.get("type", "").lower():
                continue
            for i in (n.get("parameters", {}).get("rule") or {}).get("interval") or []:
                f, h, m = i.get("field", "days"), i.get("triggerAtHour", 0), i.get("triggerAtMinute", 0)
                if f == "cronExpression":
                    return " ".join(i.get("expression", "").split()[-5:])
                if f in ("minutes", "hours"):
                    return f"@every {i.get(f + 'Interval', 5 if f == 'minutes' else 1) * (60 if f == 'minutes' else 3600)}"
                if f == "days":
                    return f"{m} {h} * * *"
                if f == "weeks":
                    return f"{m} {h} * * {','.join(map(str, i.get('triggerAtDay') or [0]))}"
        return ""

    def items(self):
        r = []
        for w in self.workflows():
            if w.get("isArchived"):
                continue
            r.append({"id": "n8n:" + str(w["id"]), "g": "task", "n": w["name"], "tech": "n8n " + str(w["id"]), "s": "on" if w.get("active") else "off", "cron": self.cron(w), "look": "n8n", "app": "n8n", "own": True, "url": f"{self.url}/workflow/{w['id']}", "where": "n8n"})
        last = {}
        for e in self.executions():
            last.setdefault("n8n:" + str(e.get("workflowId")), e)
        for x in r:
            e = last.get(x["id"])
            if e:
                x["last"] = e.get("startedAt") or ""
                if x["s"] == "on" and e.get("status") in ("error", "crashed"):
                    x["s"], x["say"] = "ko", "last run failed"
                elif e.get("status") == "running" and x["s"] == "on":
                    x["s"] = "busy"
        return r

    def runs(self):
        r = []
        for e in self.executions():
            if e["id"] in self.seen or not e.get("stoppedAt"):
                continue
            self.seen.add(e["id"])
            a = epoch(e.get("startedAt"))
            if a and a > time.time() - 8 * 86400:
                r.append(("n8n:" + str(e["workflowId"]), a, epoch(e["stoppedAt"]), int(e.get("status") in ("error", "crashed"))))
        return r

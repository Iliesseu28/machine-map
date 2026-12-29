"""A connector to copy: jobs written one per line in a text file by a home-made scheduler.

    cp examples/connectors/example.py ~/.machine-map/connectors/jobs.py
    config.json:  "jobs": {"file": "~/jobs.txt"}

Each line of the file:  name | cron | last run, 2026-01-31T03:00:00Z | ok or failed
"""
import os

from machinemap.history import epoch


class Connector:
    def __init__(self, config, system):
        self.file = os.path.expanduser(config.get("file", ""))
        if not self.file:
            raise LookupError("no file given")          # nothing to connect to: the connector is left out in silence
        self.told = set()

    def jobs(self):
        with open(self.file, encoding="utf8") as f:
            for line in f:
                x = [y.strip() for y in line.split("|")]
                if len(x) == 4:
                    yield x

    def items(self):
        """What exists. Called every 15 minutes."""
        return [{"id": "t:jobs:" + name, "g": "task", "n": name, "p": "Automations", "b": "Jobs", "r": "", "cron": cron, "last": last, "own": True,
                 "s": "on" if state == "ok" else "ko", "say": "" if state == "ok" else "the last run failed"} for name, cron, last, state in self.jobs()]

    def runs(self):
        """The runs not told yet: (id, start, stop or None, failed). Called every minute, feeds the Night page."""
        new = [("t:jobs:" + name, epoch(last), None, int(state != "ok")) for name, _, last, state in self.jobs() if last]
        new = [x for x in new if x[:2] not in self.told]
        self.told |= {x[:2] for x in new}
        return new

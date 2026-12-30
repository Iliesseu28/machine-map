"""The live picture of one machine: gathers the system and the connectors, places everything, measures, keeps the history, warns, and pushes every change to the pages.

Read only. Each source is on its own: when one breaks, the last known information stays, and the page says who is silent."""
import collections
import datetime
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time

from . import connectors, disks, schedule, watch
from .history import History
from .icons import Shelf
from .place import Placer, squash

HIDDEN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
# folders at the root of a disk that belong to the system; any other one was made by the owner
OS_ROOTS = set(("windows,program files,program files (x86),programdata,users,recovery,perflogs,msocache,intel,amd,nvidia,drivers,inetpub,onedrivetemp,$recycle.bin,system volume information,documents and settings" if os.name == "nt" else
                "bin,boot,cdrom,dev,etc,lib,lib32,lib64,libx32,lost+found,proc,root,run,sbin,snap,sys,tmp,usr,var,home,opt,srv,mnt,media,applications,library,system,private,cores,volumes,network").split(","))
OWNER_ROOTS = {"opt", "srv", "mnt", "media", "home"}     # the system made them, the owner fills them
RESIDUE = {"sys:shared", "sys:kernel", "sys:os"}


class Engine:
    def __init__(self, config, system, t):
        self.c, self.system, self.t, self.dir = config, system, t, config["dir"]
        self.lock, self.pages, self.watched = threading.RLock(), {}, 0
        self.items, self.pieces, self.measures, self.machine = {}, {}, {}, {}
        self.sources, self.log, self.routine = {}, collections.deque(maxlen=60), collections.deque(maxlen=30)
        self.placer, self.shelf, self.icons = Placer(self.dir, system, t), Shelf(self.dir, t), {}
        self.os_slug = {"windows": "microsoft-windows", "macos": "apple", "linux": "ubuntu-linux" if "buntu" in system.name else "linux"}.get(system.kind, "")
        system.name = config.get("system_name") or system.name      # the name of the project that holds the system
        self.history = History(os.path.join(self.dir, "history.db"))
        self.connectors = connectors.load(config, system, self.dir, self.fault)
        self.alerts, self.summary, self.sizes, self.inside_disk, self.extra_sizes, self.details = {"a": [], "top": []}, {"r": {}, "st": {}, "inside": {}, "grow": {}, "since": ""}, {}, {}, {}, {}
        self.minute, self.count, self.ready = [], {}, threading.Event()
        if self.placer.rules.error:
            self.fault("rules", ValueError(self.placer.rules.error))
        self.size_state = {"at": 0, "denied": 0, "asks": []}
        self.disks, self.plugged = disks.Disks(self.dir, system, t, config.get("disk_names"), self.placer.rules), []
        self.failed = {}

    # ---- pages

    def listen(self):
        q = queue.Queue(maxsize=400)
        with self.lock:
            self.pages[id(q)] = q
            self.watched = time.time()
            q.put_nowait(("state", self.state()))
        return q

    def leave(self, q):
        with self.lock:
            self.pages.pop(id(q), None)

    def push(self, kind, data):
        with self.lock:
            for k, q in list(self.pages.items()):
                try:
                    q.put_nowait((kind, data))
                except queue.Full:          # a page that no longer reads
                    self.pages.pop(k, None)

    def state(self):
        with self.lock:
            return {"v": 1, "name": self.c["name"], "icons": self.icons, "os": self.system.kind, "lang": self.t.lang, "pieces": list(self.pieces.values()), "measures": self.measures, "machine": self.machine,
                    "sources": self.sources, "summary": self.summary, "alerts": self.alerts, "count": self.count, "log": list(self.log), "routine": list(self.routine), "groups": self.c.get("groups", []), "disks": self.plugged}

    # ---- sources

    def fault(self, name, e):
        self.sources[name] = {"ok": False, "say": f"{type(e).__name__}: {e}"[:200], "t": int(time.time())}
        print(f"[{name}] {type(e).__name__}: {str(e)[:300]}", file=sys.stderr, flush=True)

    def source(self, name, fn, *a):
        """Runs one source. A failure is written down and never reaches the others."""
        try:
            r, ok = fn(*a), {"ok": True, "t": int(time.time())}
        except Exception as e:
            old = self.sources.get(name, {}).get("ok")
            self.fault(name, e)
            if old is not False:
                self.push("sources", self.sources)
            return None
        old, self.sources[name] = self.sources.get(name, {}).get("ok"), ok
        if old is False:
            self.push("sources", self.sources)
        return r

    def inventory(self):
        """Everything that exists. The items of a silent source are kept as they were."""
        self.placer.rules.reload()
        got = {}
        for name, fn in [("system", self.system.inventory)] + [(k, c.items) for k, c in self.connectors.items() if hasattr(c, "items")]:
            x = self.source(name, fn)
            got[name] = {i["id"]: i | {"src": name} for i in x} if x is not None else {k: v for k, v in self.items.items() if v.get("src") == name}
        got["disk"] = self.folders({k: v for m in got.values() for k, v in m.items()})
        with self.lock:
            self.items = {k: v for m in got.values() for k, v in m.items()}
        self.source("states", self.states)
        self.publish()
        self.ready.set()

    def states(self):
        """Cheap refresh between two inventories."""
        for name in [k for k, c in self.connectors.items() if k == "docker"]:
            x = self.source(name, self.connectors[name].items)
            if x is not None:
                with self.lock:
                    new = {i["id"]: i | {"src": name} for i in x}
                    self.items = {k: v for k, v in self.items.items() if v.get("src") != name} | new
        for i, v in (self.system.states(self.items) or {}).items():
            with self.lock:
                if i in self.items:
                    self.items[i] = self.items[i] | v
                elif "g" in v:
                    self.items[i] = v | {"src": "seen"}
        with self.lock:
            live = getattr(self.system, "programs", {})
            self.items = {k: v for k, v in self.items.items() if v["g"] != "program" or k in live} | {k: dict(v) | {"src": "seen"} for k, v in live.items()}
        self.publish()

    def folders(self, items):
        """The sizes of the disk, folder by folder -> pieces, or added to the app they belong to."""
        try:
            with open(os.path.join(self.dir, "sizes.json"), encoding="utf8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {"days": {}, "inside": {}, "repos": []}
        self.size_state = {"at": d.get("at", 0), "denied": d.get("denied", 0), "asks": d.get("asks", [])}
        places = {os.path.normcase(k): v for k, v in self.system.places().items()}
        names = {squash(x[k]): i for i, x in items.items() if x["g"] == "app" for k in ("n", "tech") if x.get(k) and x.get("app") != "os"}
        repos, home = {os.path.normcase(x) for x in d.get("repos", []) if ".stversions" not in x}, os.path.normcase(os.path.expanduser("~"))
        cat, r, owner = self.placer.catalog, {}, {}
        paths = {p for v in d["days"].values() for p in v}
        for p in sorted(paths, key=len):
            n, base = os.path.normcase(p), os.path.basename(p.rstrip("\\/")) or p
            up = os.path.dirname(n)
            near = next((owner[u] for u in self.parents(n) if u in owner), None)
            tag = places.get(n)
            if n in repos:
                i = "d:" + p
                r[i] = {"id": i, "n": base, "app": "repo"}
            elif tag and ":" in tag:
                i = tag
            elif squash(re.sub(r"_\w{13}$", "", base)) in names and tag is None:
                i = names[squash(re.sub(r"_\w{13}$", "", base))]
            elif near and ":" in near and not near.startswith("d:"):        # a folder inside the folder of an app
                i = near
            else:
                i = "d:" + p
                in_repo = near and near.startswith("d:") and r.get(near, {}).get("app") == "repo"
                known = cat.find("\\" + base.lower() + "\\") if tag != "os" and base not in ("Windows",) else None
                a = "repo" if in_repo else tag if tag in ("os", "files") else "" if known else "files" if n.startswith(home + os.sep) or n == home else "files" if near in r and (r[near]["app"] == "files" or up.lstrip("/") in OWNER_ROOTS) else ("os" if up == n or base.lower() in OS_ROOTS else "files") if up in ("/", "") or n.count(os.sep) < 2 else r.get(near, {}).get("app", "files")
                r[i] = {"id": i, "n": base if len(base) > 1 else p, "app": a}
                if in_repo:
                    r[i] |= {"p": self.t("My projects"), "b": r[near].get("b") or r[near]["n"]}
                elif known and a == "":
                    r[i]["look"] = "\\" + base.lower() + "\\"
                elif near in r and r[near].get("look") and tag is None:      # a folder inside the folder of a known program or game
                    r[i] |= {"app": "", "look": r[near]["look"]}
            owner[n] = i
        for i, x in r.items():
            x |= {"g": "folder", "s": "on", "tech": i[2:], "path": i[2:], "look": x.get("look") or "", "src": "disk"}
            if any(os.path.normcase(q) != os.path.normcase(i[2:]) and os.path.normcase(q).startswith(os.path.normcase(i[2:]).rstrip("\\/") + os.sep) for q in paths) and x["app"] != "repo":
                x["n"] = self.t("The rest of {0}", x["n"])
            if "$recycle.bin" in i.lower() or i.endswith("/.Trash"):
                x["n"] = self.t("The bin")
            if os.path.basename(i) == ".stversions":
                x["n"] = self.t("Old versions")
        root = self.system.root_files()
        for i, (n, _) in root.items():
            r[i] = {"id": i, "g": "folder", "n": n, "s": "on", "app": "os", "tech": i[2:], "src": "disk"}
        r["d:rest"] = {"id": "d:rest", "g": "folder", "n": self.t("Not measured"), "s": "on", "app": "os", "src": "disk", "r": self.t("Space the page may not look into without administrator rights, and what the system keeps for itself.")}
        self.days, inside, self.owner = {}, {}, owner
        for day, v in d["days"].items():
            z = collections.Counter({i: round(s / 1e6) for i, (_, s) in root.items()})
            for p, mb in v.items():
                z[owner[os.path.normcase(p)]] += mb
            self.days[day] = z
        self.last_day = d["days"][max(d["days"])] if d["days"] else {}
        for p, l in d.get("inside", {}).items():
            if os.path.normcase(p) in owner:
                inside.setdefault(owner[os.path.normcase(p)], []).extend(l)
        self.disk = {"back": d.get("back", []), "twins": [[mb, l, [next((owner[u] for u in self.parents(os.path.normcase(p)) if u in owner), "") for p in l]] for mb, l in d.get("twins", [])], "twins_left": d.get("twins_left", 0), "at": d.get("at", 0), "files": d.get("files", 0), "seconds": d.get("seconds", 0),
                     "big": [[mb, t, p, k, next((owner[u] for u in self.parents(os.path.normcase(p)) if u in owner), ""), was] for mb, t, p, k, was in d.get("big", [])]}
        self.shares = {}
        for p, x in d.get("shares", {}).items():
            i = owner.get(os.path.normcase(p))
            if i:
                o = self.shares.setdefault(i, [[0] * len(x[0]), [0] * len(x[1])])
                self.shares[i] = [[a + b for a, b in zip(o[k], x[k])] for k in (0, 1)]
        self.inside_disk = {i: sorted(l, key=lambda x: -x[1])[:40] for i, l in inside.items()}
        return r

    @staticmethod
    def parents(p):
        while os.path.dirname(p) != p:
            p = os.path.dirname(p)
            yield p

    def publish(self):
        """items -> pieces, and tells the pages what changed."""
        with self.lock:
            new, t = {}, self.t
            self.shelf.refresh()
            for i, x in self.items.items():
                q = self.placer.place(x, self.items)
                if not q:
                    continue
                say = x.get("say") or ""
                q["say"] = t(say[0], *say[1:]) if isinstance(say, (tuple, list)) else t(say) if say else ""
                shift = round((datetime.datetime.now().astimezone().utcoffset() or datetime.timedelta()).total_seconds() / 3600) if x.get("utc") else 0
                q["when"] = schedule.sentence(x.get("cron"), t, shift)
                last = x.get("last") or (datetime.datetime.fromtimestamp(x["lastt"], datetime.timezone.utc).isoformat(timespec="seconds") if x.get("lastt") else "")
                since = datetime.datetime.fromtimestamp(x["since"], datetime.timezone.utc).isoformat(timespec="seconds") if x.get("since") else ""
                holds = x.get("holds") or (t("{0} GB used out of {1}", *(round(y / 1e9) for y in x["holds_size"])) if x.get("holds_size") else "")
                q |= {"last": last, "since": since, "holds": holds, "tech": str(x.get("tech") or "")[:300], "image": x.get("image", ""), "restarts": x.get("restarts", 0), "url": q.get("url") or x.get("url", ""), "where": x.get("where", "")}
                q["i"] = self.shelf.piece(q, q.pop("ruled"), self.os_slug)
                del q["ic"]
                new[i] = q
            icons, old_icons = self.shelf.groups_of(new.values(), self.c.get("icons"), self.system.name.split(",")[0], self.os_slug), self.icons
            self.icons = icons
            old, first = self.pieces, not self.pieces
            changed = [q for i, q in new.items() if old.get(i) != q]
            gone = [i for i in old if i not in new]
            self.pieces = new
            self.count = self.coverage()
            if not first:
                for q in changed:
                    self.fact(old.get(q["id"]), q)
                for i in gone:
                    if old[i]["g"] == "container":
                        self.tell(old[i], t("was removed"), "")
        if changed or gone or icons != old_icons:
            self.push("pieces", {"new": changed, "gone": gone, "count": self.count, "icons": icons})

    def fact(self, a, z):
        t = self.t
        if a is None:
            if z["g"] in ("container", "task", "service") and z["s"] != "off":
                self.tell(z, t("is new"), "")
        elif a["s"] != z["s"] and z["g"] != "app":
            if z["s"] == "ko" or z["s"] == "warn":
                self.tell(z, z["say"] or t("is in trouble"), "ko")
            elif a["s"] in ("ko", "warn"):
                self.tell(z, t("works again"), "")
            elif z["g"] in ("container", "service") and "busy" not in (a["s"], z["s"]):
                self.tell(z, t("stopped") if z["s"] == "off" else t("started"), "" if z["s"] == "off" else "auto")

    def tell(self, q, text, tone):
        f = {"t": int(time.time()), "id": q["id"], "who": q["n"], "x": text, "tone": tone}
        (self.routine if tone == "auto" else self.log).appendleft(f)
        self.push("event", f)

    def coverage(self):
        """What the page shows against what the machine holds: nothing may be missing in silence."""
        P, m = self.pieces, self.machine
        kinds = collections.Counter(q["g"] for q in P.values())
        st = self.summary["st"]
        mem = sum(v[0] for v in self.measures.values())
        named = sum(v[0] for i, v in self.measures.items() if i not in RESIDUE)
        used = m.get("disk", 0) * 1000 or 1
        return {"total": len(P), "asleep": sum(q["s"] == "off" for q in P.values()), "kinds": dict(kinds), "unknown": sum(not q["known"] for q in P.values()), "mem": round(min(1, mem / max(1, m.get("ram", 1))) * 100), "named": round(named / max(1, mem) * 100),
                "disk": round(min(1, max(0, 1 - st.get("d:rest", used) / used)) * 100) if self.size_state["at"] else None, "sized": self.size_state["at"], "asks": len(self.size_state["asks"])}

    # ---- measures

    def measure(self):
        m, r = self.system.fast()
        for name, c in self.connectors.items():
            if hasattr(c, "measures"):
                x = self.source(name, c.measures) or {}
                for i, v in x.items():
                    r[i] = [a + b for a, b in zip(r.get(i, [0, 0, 0, 0]), v)]
                if x and "sys:vm" in r:             # what runs in the virtual machine is not counted twice
                    for k in range(2):
                        r["sys:vm"][k] = max(0, r["sys:vm"][k] - sum(v[k] for v in x.values()))
        now, cores = time.time(), m["cores"]
        fresh = {i: [round(v[0]), round(v[1] / cores * 100, 1)] for i, v in r.items() if v[0] >= 1 or v[1] >= .005}
        with self.lock:
            missing = [i for i in fresh if i not in self.pieces]
            diff = {i: v for i, v in fresh.items() if self.measures.get(i) != v} | {i: None for i in self.measures if i not in fresh}
            self.measures, self.machine = fresh, m
        self.push("measures", {"m": diff, "machine": m})
        self.minute.append((now, m["cpu"], r))
        if len(missing) > 0 and self.ready.is_set() and now - getattr(self, "asked", 0) > 12:
            self.asked = now
            self.source("states", self.states)
        if now // 60 != self.minute[0][0] // 60:
            self.keep()

    def keep(self):
        """One minute of measures -> the history, by piece, block, project and for the whole machine."""
        l, self.minute = self.minute, []
        t, n, m = l[0][0] // 60 * 60, len(l), self.machine
        acc = {}
        for _, _, r in l:
            for i, v in r.items():
                a = acc.setdefault(i, [0, 0, 0, 0])
                for k in range(4):
                    a[k] += v[k]
        val, proj = {}, {}
        for i, a in acc.items():
            v, q = (a[1] / n, a[0] / n, a[2], a[3]), self.pieces.get(i)
            for key in (i, f"b:{q['p']}/{q['b']}", "p:" + q["p"]) if q else (i,):
                o = val.get(key, (0, 0, 0, 0))
                val[key] = tuple(x + y for x, y in zip(o, v))
            if q:
                o = proj.get(q["p"], (0, 0))
                proj[q["p"]] = (o[0] + v[0], o[1] + v[1])
        cpu = sum(x[1] for x in l) / n
        val["*"] = (cpu / 100 * m["cores"], m["ram"], 0, 0)
        free = sum(d["total"] - d["used"] for d in self.system.drives() if d["main"]) / 1e9
        self.history.add(t, val, cpu, m["ram"], free, proj)

    def summarise(self):
        """Usual use over 7 days, sizes and what grew."""
        days = getattr(self, "days", {})
        st = dict(days[max(days)]) if days else {}
        extra = {i: round(v) for i, v in self.extra_sizes.items() if v >= 1}
        inside = {i: v for i, v in extra.items() if i.startswith("d:docker-")} if self.system.kind != "linux" else {}
        if inside:              # Docker keeps its data in one big file, already counted
            host = max((i for i in st if any(w in i.lower() for w in ("docker", "colima", "orbstack"))), key=lambda i: st[i], default=None)
            if host and st[host] >= sum(inside.values()):
                st[host] -= sum(inside.values())
            else:               # that file is on another disk: it takes nothing here
                extra = {i: v for i, v in extra.items() if i not in inside}
        st |= {i: st.get(i, 0) + v for i, v in extra.items()}
        drives = self.system.drives()
        for d in drives:        # a disk inside a file: its folders are counted one by one, the file keeps what is left
            host = next((self.owner[u] for u in self.parents(os.path.normcase(d["file"])) if u in self.owner), "") if d.get("file") else ""
            if host:
                st[host] = max(0, st.get(host, 0) - round(d["used"] / 1e6))
        st = {i: v for i, v in st.items() if v > 0}
        used = sum(d["used"] for d in drives if d["main"]) / 1e6
        if days:
            st["d:rest"] = max(0, round(used - sum(st.values())))
        grow, since = {}, ""
        if len(days) > 2:
            since = min(d for d in days if d >= (datetime.date.today() - datetime.timedelta(days=8)).isoformat())
            grow = {i: v - days[since].get(i, 0) for i, v in days[max(days)].items() if i in days[since] and v - days[since][i] >= 50}
        s = {"r": self.history.summary(), "st": st, "inside": self.inside_disk | self.details, "grow": grow, "since": since, "on": self.by_disk(drives, st)}
        with self.lock:
            changed, self.summary = s != self.summary, s
            self.count = self.coverage()
        if changed:
            self.push("summary", s)

    def look_at_disks(self):
        """Who is plugged in, and what each one holds."""
        if self.c.get("other_disks") is False:
            return
        self.disks.refresh(self.system.drives())
        rows = self.disks.rows()
        if [r | {"seen": 0} for r in rows if r["on"]] + [r for r in rows if not r["on"]] != getattr(self, "told_disks", None):
            self.told_disks = [r | {"seen": 0} for r in rows if r["on"]] + [r for r in rows if not r["on"]]
            self.plugged = rows
            self.push("disks", rows)

    def by_disk(self, drives, st):
        """Several disks in the machine: {disk: {piece: MB}}, so that each one has its own map. {} when there is only one."""
        main = [d for d in disks.group(drives) if d["main"]]
        if len(main) < 2 or not getattr(self, "days", None):
            return {}
        roots = sorted(((os.path.normcase(v["path"]).rstrip("\\/") + os.sep, d["id"]) for d in main for v in d["vols"]), key=lambda x: -len(x[0]))
        r, seen = {d["id"]: collections.Counter() for d in main}, collections.Counter()
        for p, mb in self.last_day.items():
            n = os.path.normcase(p)
            k = next((d for q, d in roots if (n.rstrip("\\/") + os.sep).startswith(q)), main[0]["id"])
            r[k][self.owner[n]] += mb
            seen[self.owner[n]] += mb
        for i, mb in st.items():        # what is not a folder (the images of Docker, the files of the system): on the first disk
            if mb > seen[i] and i != "d:rest":
                r[main[0]["id"]][i] += mb - seen[i]
        return {k: {i: v for i, v in x.items() if v > 0} | {"d:rest": max(0, round(next(d["used"] for d in main if d["id"] == k) / 1e6 - sum(x.values())))} for k, x in r.items()}

    def warn(self):
        now = time.time()
        a, info = watch.look(self, now)
        opened = self.history.alerts(now, [{"key": x["key"], "s": x["s"], "t": x["t"]} for x in a] + [{"key": "p:" + q["id"], "s": q["s"], "t": f"{q['n']}: {q['say']}"} for q in list(self.pieces.values()) if q["s"] == "ko"][:40])
        for x in a:
            x["q"] = opened.get(x["key"])
        top = sorted(((i, v[1]) for i, v in self.measures.items()), key=lambda x: -x[1])[:5]
        new = {"a": a, "top": top, **info}
        if new != self.alerts:
            self.alerts = new
            self.push("alerts", new)

    def runs(self):
        for fn in [self.system.runs] + [c.runs for c in self.connectors.values() if hasattr(c, "runs")]:
            for i, a, z, ko in fn() or []:
                self.history.run(i, a, z, ko)
                q = self.pieces.get(i)
                if q and time.time() - a < 7200:
                    self.tell(q, self.t("failed") if ko else self.t("ran"), "ko" if ko else "auto")

    def connector_sizes(self):
        for name, c in self.connectors.items():
            if hasattr(c, "sizes"):
                self.extra_sizes |= self.source(name, c.sizes) or {}
            if hasattr(c, "details"):
                self.details |= c.details()

    def walk_disk(self):
        """Once a day, in a separate process of low priority. A disk that was just plugged in does not wait for its turn."""
        if self.c.get("disk_walk") is False:
            return
        if time.time() - self.size_state["at"] >= 20 * 3600 and self.measure_apart("--main"):
            self.source("system", self.inventory)
        for i in disks.due(self.dir, disks.group(self.system.drives()), time.time()) if self.c.get("other_disks") is not False else []:
            if self.measure_apart("--others", i):
                self.source("disks", self.look_at_disks)

    def measure_apart(self, *what):
        """One measure, on its own: a disk that fails never holds back the next one, and is tried again two hours later. -> True when it went well"""
        if time.time() - self.failed.get(what, 0) < 7200:
            return False
        self.failed[what] = time.time()
        if self.source("disk walk", self.sizes_command, *what):
            del self.failed[what]
        return what not in self.failed

    def sizes_command(self, *what):
        p = subprocess.run([sys.executable, "-m", "machinemap", "sizes", *what, "--dir", self.dir], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))), capture_output=True, text=True, timeout=5 * 3600, check=False, **HIDDEN)
        if p.returncode:
            raise OSError(p.stderr.strip()[-200:])
        return True

    # ---- questions of the page

    def ask(self, what, q):
        if what == "state":
            return self.state()
        if what == "run":
            i = q.get("key", "")
            p = self.pieces.get(i)
            return self.history.month(i) if p and p["g"] == "task" else self.history.week(i)
        if what == "night":
            return self.history.agenda(min(6, max(0, int(q.get("n", 0)))), {i: p["last"] for i, p in self.pieces.items() if p["g"] == "task"})
        if what == "replay":
            m = self.machine
            if q.get("day"):
                datetime.date.fromisoformat(q["day"])
                return self.history.day(q["day"], m["cores"], m["ram_total"], m["disk_total"])
            return self.history.overview(m.get("cores", 1))
        if what == "disk" and q.get("id"):
            return self.disks.one(q["id"])
        if what == "disk":
            return getattr(self, "disk", {}) | {"shares": getattr(self, "shares", {})}
        if what == "inside":
            for c in self.connectors.values():
                x = c.inside(q.get("id")) if hasattr(c, "inside") else None
                if x:
                    return x
            return self.system.inside(q.get("id"))
        raise KeyError(what)

    # ---- life

    def start(self):
        def loop(name, every, fn, first=0):
            def run():
                time.sleep(first)
                while True:
                    self.source(name, fn)
                    time.sleep(every() if callable(every) else every)
            threading.Thread(target=run, daemon=True, name=name).start()
        self.source("measures", self.measure)
        loop("measures", lambda: 2 if self.pages else 30, self.measure, 1)
        loop("inventory", 900, self.inventory)
        loop("states", 15, lambda: self.ready.is_set() and self.states(), 20)
        loop("runs", 60, lambda: self.ready.is_set() and self.runs(), 25)
        loop("summary", 120, lambda: self.ready.is_set() and self.summarise(), 8)
        loop("alerts", 30, lambda: self.ready.is_set() and self.warn(), 12)
        loop("connector sizes", 6 * 3600, lambda: self.ready.wait(300) and self.connector_sizes(), 5)
        loop("disks", 20, self.look_at_disks)
        loop("disk walk", 300, lambda: self.ready.wait(300) and self.walk_disk(), 10)
        threading.Thread(target=self.rules_watch, daemon=True).start()

    def rules_watch(self):
        """A rule just written shows on the page within seconds."""
        while True:
            time.sleep(3)
            if self.ready.is_set():
                try:
                    if self.placer.rules.reload():
                        self.sources.pop("rules", None)
                        self.publish()
                        self.push("sources", self.sources)
                except Exception as e:
                    self.fault("rules", e)
                    self.push("sources", self.sources)

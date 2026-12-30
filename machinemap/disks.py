"""The disks as a person knows them: the one inside the machine, the SSD on the desk, the big one for the backups, a USB stick.

A system gives its volumes (see systems/__init__.py), with the physical disk each one is on. Here they are gathered disk by disk:
    main disks     those the machine lives on: their folders are measured by sizes.py and shared between the projects
    other disks    each has its own map, volume by volume, folder by folder, measured on its own

Two files in the settings folder: disks.json (written by the engine: every disk seen lately, so that an unplugged one stays on the page with what it held)
and outside.json (written by `machinemap sizes`: the folders of the other disks). Read only as well: nothing is ever written on a disk.
"""
import hashlib
import json
import os
import re
import shutil
import time

from . import walk

FORGET = 60 * 86400                     # a disk not seen for two months leaves the page
AGAIN = 20 * 3600
ICON = {"ssd": "zap", "disk": "hard-drive", "stick": "usb"}
INSIDE = {"windows": "monitor", "macos": "laptop"}
# what a folder probably holds, from its name: only the drawing depends on it
LOOKS = [(re.compile(x, re.I), i) for x, i in (
    (r"back.?up|sauvegarde|time machine", "history"), (r"photo|picture|image|dcim", "image"), (r"film|movie|video|vidéo|séries?\b|series\b", "film"), (r"music|musique|audio|sound|voix|voice|podcast", "music"),
    (r"game|jeux?\b|steam|epic|console|retro|rétro|switch|emul|\broms?\b", "gamepad-2"), (r"archive|old|ancien", "archive"), (r"project|projet|repos?\b|\bgit\b|\bdev(eloper)?\b|\bcode\b|\bsrc\b", "folder-git-2"),
    (r"cache|temp|tmp", "refresh-cw"), (r"docker|colima|container|\bvms?\b|virtual", "container"), (r"\bapps?\b|application|program|xcode", "package"), (r"model|ollama|\bia\b|\bai\b", "brain"), (r"document|book|livre", "book-open"), (r"trash|recycle|corbeille", "trash-2"))]
HIDDEN = re.compile(r"^(\.Spotlight-V100|\.fseventsd|\.TemporaryItems|\.DocumentRevisions-V100|System Volume Information|lost\+found|\$RECYCLE\.BIN|\.Trashes|\.Trash-\d+)$", re.I)


def label(size):
    """A disk is sold by round numbers: 1024 GB is '1 TB'. -> (number, unit)"""
    g = size / 1e9
    if g >= 950:
        return f"{g / 1000:.1f}".replace(".0", "") if g < 9500 else f"{g / 1000:.0f}", "TB"
    return f"{g:.0f}", "GB"


def group(drives):
    """[volume] -> [disk]. Volumes that share their place (APFS) are counted once."""
    r = {}
    for d in drives:
        if d.get("file"):               # a disk kept in a file of another one: the other one counts it
            continue
        k = d.get("disk") or hashlib.sha1(d["path"].encode("utf8", "replace")).hexdigest()[:10]
        o = r.setdefault(k, {"id": k, "kind": d.get("kind") or "disk", "hw": d.get("hw") or "", "main": False, "vols": [], "pools": {}})
        o["main"] |= bool(d["main"])
        p = o["pools"].setdefault(d.get("pool") or d["path"], [0, 0])     # a volume with a limit of its own says less than its disk: the largest answer is the right one
        p[0], p[1] = max(p[0], d["total"]), max(p[1], d["free"] if d.get("free") is not None else d["total"] - d["used"])
        o["vols"].append({"path": d["path"], "n": d["name"] if d["main"] else d.get("label") or d["name"], "used": d["used"], "copy": bool(d.get("copy"))})
    for o in r.values():
        p = o.pop("pools").values()
        o["total"], o["used"] = sum(x[0] for x in p), sum(x[0] - x[1] for x in p)
        names = [v["n"] for v in o["vols"]]
        for v in o["vols"]:             # two volumes of the same name: told apart, since a name is what a volume is known by (its letter can change)
            if names.count(v["n"]) > 1:
                v["n"] += f" ({v['path']})"
    return sorted(r.values(), key=lambda o: (not o["main"], {"ssd": 0, "disk": 1, "stick": 2}[o["kind"]], -o["total"]))


def read(folder, name):
    try:
        with open(os.path.join(folder, name), encoding="utf8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write(folder, name, data):
    f = os.path.join(folder, name)
    tmp = f"{f}.{os.getpid()}.tmp"      # the engine and a measure asked by hand may write at the same moment
    with open(tmp, "w", encoding="utf8") as h:
        json.dump(data, h, ensure_ascii=False)
    for i in range(6):
        try:
            return os.replace(tmp, f)
        except PermissionError:         # Windows, while someone reads it
            if i == 5:
                raise
            time.sleep(.2)


# ---- measure

def base(p):
    """The name of a folder, always writable: old disks hold names that are not valid text."""
    return os.path.basename(p).encode("utf8", "replace").decode()


def room(v):
    """The size of a volume, None when it is not there. An unplugged disk leaves an empty folder, which has the size of another one."""
    try:
        os.scandir(v["path"]).close()
    except PermissionError:
        pass
    except OSError:
        return None
    try:
        return shutil.disk_usage(v["path"]).total
    except OSError:
        return None


def volume(system, v, skip=(), gentle=False):
    """One volume -> ([[folder, MB, [[folder inside, MB]]]] the biggest first, MB read in all). What could not be read is left to the page to say."""
    if v["copy"]:                       # the copies made by Time Machine: one block, thousands of folders that all look the same
        return [], 0
    w = walk.walk(system, [v["path"]], skip, 2, workers=2 if gentle else min(4, os.cpu_count() or 2))
    own, root = w["own"], v["path"]
    kids = {}
    for p, q in w["parent"].items():
        if q is not None and p in own:
            kids.setdefault(q, []).append(p)
    mb = lambda p: own[p][0] / 1e6
    total = own[root][0] / 1e6 if root in own else 0
    least = max(1, total * .002)
    r = []
    for p in sorted(kids.get(root, ()), key=mb, reverse=True):
        if len(r) >= 30 or mb(p) < least:
            break
        if not HIDDEN.match(os.path.basename(p)):
            r.append([base(p), round(mb(p)), [[base(k), round(mb(k))] for k in sorted(kids.get(p, ()), key=mb, reverse=True)[:14] if mb(k) >= max(1, mb(p) * .01)]])
    return r, round(total)


def due(folder, disks, now):
    """The disks plugged in now, that nobody measured for a day, or that show a volume nobody measured."""
    at = read(folder, "outside.json")
    return [d["id"] for d in disks if not d["main"] and (now - at.get(d["id"], {}).get("at", 0) > AGAIN or {v["n"] for v in d["vols"]} - {v["n"] for v in at[d["id"]]["vols"]})]


def measure(system, drives, folder, skip=(), only=None, say=lambda *a: None):
    """Measures the other disks and writes outside.json, disk after disk: a slow one never holds back what is already known."""
    gone = []
    for d in group(drives):
        if d["main"] or (only is not None and d["id"] not in only):
            continue
        vols, before = [], [room(v) for v in d["vols"]]
        for v in d["vols"]:
            k, mb = volume(system, v, skip, d["kind"] != "ssd")
            vols.append({"n": v["n"], "path": v["path"], "k": k, "mb": mb})
        if None in before or [room(v) for v in d["vols"]] != before:       # unplugged on the way: what was known of it is better than half a measure
            gone.append(d["hw"] or d["id"])
            continue
        data = read(folder, "outside.json")
        data[d["id"]] = {"at": int(time.time()), "vols": vols}
        write(folder, "outside.json", {k: v for k, v in data.items() if v["at"] > time.time() - FORGET})
        say(d)
    if gone:
        raise OSError("unplugged while it was measured: " + ", ".join(gone))


# ---- what the page shows

class Disks:
    def __init__(self, folder, system, t, names=None, rules=None):
        self.dir, self.system, self.t, self.names, self.rules = folder, system, t, names or {}, rules
        self.known, self.list, self.wrote = read(folder, "disks.json"), [], 0

    def refresh(self, drives):
        """Every disk: those plugged in now, and those seen lately."""
        now, live = int(time.time()), group(drives)
        for d in live:
            self.known[d["id"]] = {k: d[k] for k in ("kind", "hw", "main", "total", "used", "vols")} | {"seen": now}
        on = {d["id"] for d in live}
        for i in [i for i, d in self.known.items() if i not in on and (d["main"] or now - d["seen"] > FORGET)]:
            del self.known[i]
        rows = live + sorted(({"id": i} | d for i, d in self.known.items() if i not in on), key=lambda d: -d["seen"])
        names = self.name(rows)
        self.list = [d | {"n": names[d["id"]], "on": d["id"] in on, "seen": self.known[d["id"]]["seen"]} for d in rows]
        if now - self.wrote > 600 or on != getattr(self, "on", None):
            self.wrote, self.on = now, on
            write(self.dir, "disks.json", self.known)
        return self.list

    def name(self, rows):
        """'Internal', 'SSD 1 TB', 'USB stick'... or the name the owner gave to the disk, to its model or to one of its volumes."""
        t, r = self.t, {}
        inside = [d for d in rows if d["main"]]
        for d in rows:
            own = next((self.names[k] for k in (d["id"], d["hw"], *(v["n"] for v in d["vols"]), *(v["path"] for v in d["vols"])) if k in self.names), "")
            x, unit = label(d["total"])
            r[d["id"]] = own or (t("Internal") if d["main"] and len(inside) == 1 else ", ".join(v["n"] for v in d["vols"][:2]) if d["main"] else t("USB stick") if d["kind"] == "stick" else t("SSD {0}" if d["kind"] == "ssd" else "Disk {0}", (x.replace(".", ",") if t.lang == "fr" else x) + t(" " + unit)))
        for n in {n for n in r.values() if list(r.values()).count(n) > 1}:      # two alike: told apart by their volume
            for d in rows:
                if r[d["id"]] == n and d["vols"]:
                    r[d["id"]] = f"{n}, {d['vols'][0]['n']}"
        return r

    def rule(self, i, name, path):
        """rules.json can name a volume (x:Volume) and a folder of it (x:Volume/Folder), like everything else."""
        x = self.rules.find({"id": i, "n": name, "path": path}) if self.rules else {}
        k = (x.get("icon") or "")
        drawn = "i-" + k[7:] if k.startswith("lucide:") else "i-" + next((i for p, i in LOOKS if p.search(name)), "folder")
        return {"n": x.get("n", name), "r": x.get("r", ""), "i": drawn, "hide": x.get("hide", False)}

    def tree(self, d):
        """[{"n", "r", "i", "mb", "path", "k": [{"n", "r", "i", "mb", "k": [[name, MB]]}]}]: the volumes of one of the other disks"""
        t, r = self.t, []
        got = {v["n"]: v for v in read(self.dir, "outside.json").get(d["id"], {}).get("vols", [])}
        for v in d["vols"]:
            m, used = got.get(v["n"]), v["used"] / 1e6
            q = self.rule("x:" + v["n"], v["n"], v["path"])
            if q["i"] == "i-folder":
                q["i"] = "i-" + ICON[d["kind"]]
            k = []
            if v.get("copy"):
                q["i"] = "i-history"
                k.append({"n": t("Copies of the machine"), "r": t("Made by Time Machine: older copies leave by themselves when room is needed."), "i": "i-history", "mb": round(used), "k": []})
            elif not m:
                k.append({"n": t("Not measured yet"), "r": "", "i": "i-circle-help", "mb": round(used), "k": []})
            else:
                share = min(1, used / m["mb"]) if m["mb"] else 1        # copies that share their place (APFS) are read twice: brought back to what the disk says
                for n, mb, inside in m["k"]:
                    f = self.rule(f"x:{v['n']}/{n}", n, v["path"].rstrip("\\/") + "/" + n)
                    if f["hide"]:
                        continue
                    k.append({"n": f["n"], "r": f["r"], "i": f["i"], "mb": round(mb * share), "k": [[a, round(b * share)] for a, b in inside]})
                loose, lost = m["mb"] * share - sum(x["mb"] for x in k), used - m["mb"] * share
                if loose > max(1, used * .002):
                    k.append({"n": t("Small folders and loose files"), "r": "", "i": "i-boxes", "mb": round(loose), "k": []})
                if lost > max(50, used * .01):
                    k.append({"n": t("Not measured"), "r": t("Space this program may not look into, and what the disk keeps for itself."), "i": "i-circle-help", "mb": round(lost), "k": []})
            r.append({"n": q["n"], "r": q["r"], "i": q["i"], "mb": round(used), "path": v["path"], "k": k})
        return sorted(r, key=lambda v: -v["mb"])

    def rows(self):
        """What the home page needs: one line per disk, and its biggest parts."""
        r = []
        at = read(self.dir, "outside.json")
        for d in self.list:
            x = {"id": d["id"], "n": d["n"], "hw": d["hw"], "main": d["main"], "on": d["on"], "seen": d["seen"], "total": round(d["total"] / 1e6), "used": round(d["used"] / 1e6),
                 "i": "i-" + (INSIDE.get(self.system.kind, "server") if d["main"] else ICON[d["kind"]])}
            if d["main"]:
                x["paths"] = [v["path"] for v in d["vols"]]
            else:
                vols = self.tree(d)
                x["at"] = at.get(d["id"], {}).get("at", 0)
                parts = [[v["n"], v["mb"], v["i"], ""] for v in vols] if len(vols) > 2 else [[k["n"], k["mb"], k["i"], v["n"] if len(vols) > 1 else ""] for v in vols for k in v["k"]]
                x["parts"] = sorted((p for p in parts if p[1] > 0), key=lambda p: -p[1])[:40]
            r.append(x)
        return r

    def one(self, i):
        d = next((d for d in self.list if d["id"] == i and not d["main"]), None)
        return {"id": i, "vols": self.tree(d)} if d else {"id": i, "vols": []}

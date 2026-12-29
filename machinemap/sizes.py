"""Where the disk space goes. One walk of the disks, once a day, by several processes of low priority: folders are cut finer where they are big.

Runs in its own process (`machinemap sizes`), so a slow disk can never slow the page. Read only: it writes only its own sizes.json.
macOS asks the person before a program reads Desktop, Documents, Photos and so on: those folders are left out unless "protected_folders"
is true in config.json, and their size is reported as "not measured", never silently forgotten.
"""
import datetime
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import reclaim, twins, walk

MAC_ASKS = ("Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music", "Library/Mobile Documents", "Library/CloudStorage", "Library/Mail", "Library/Messages", "Library/Safari",
            "Library/Calendars", "Library/Reminders", "Library/Photos", "Library/Application Support/AddressBook", "Library/Application Support/com.apple.TCC", "Library/Containers",
            "Library/Group Containers", "Library/Suggestions", "Library/HomeKit", "Library/Cookies", "Library/Metadata", "Library/IdentityServices", "Library/Accounts", ".Trash")
SKIP = {"linux": ("/proc", "/sys", "/dev", "/run", "/tmp/.mount_"), "macos": ("/dev", "/System/Volumes", "/Volumes", "/.vol", "/net", "/home"), "windows": ()}


def cut(sizes, wanted, total, most=220):
    """Chooses the folders to show: every wanted one, and any folder too big to say something by itself is replaced by what it holds.

    Returns {folder: [MB, [[name, MB] biggest things inside]]}. The sizes add up: what is cut out of a folder is taken off it.
    """
    kids = {}
    for p in sizes:
        q = os.path.dirname(p)
        if q != p and q in sizes:
            kids.setdefault(q, []).append(p)
    norm = {os.path.normcase(p): p for p in sizes}
    chosen = {norm[os.path.normcase(w)] for w in wanted if os.path.normcase(w) in norm}
    roots = [p for p in sizes if os.path.dirname(p) not in sizes or os.path.dirname(p) == p]
    big = max(total * .015, 1e9)
    todo = sorted(roots, key=lambda p: -sizes[p])
    chosen.update(roots)
    while todo and len(chosen) < most + len(wanted):
        p = todo.pop(0)
        inside = sorted(kids.get(p, ()), key=lambda k: -sizes[k])
        for k in inside:
            if sizes[k] >= big * .4 or (p in roots and sizes[k] > 5e7):
                chosen.add(k)
                if sizes[k] >= big * 1.6:
                    todo.append(k)
        todo.sort(key=lambda p: -sizes[p])
    out = {p: sizes[p] for p in chosen}
    for p in sorted(chosen, key=len, reverse=True):     # what has its own rectangle is not counted in the folder around it
        q = os.path.dirname(p)
        while q and q not in chosen and os.path.dirname(q) != q:
            q = os.path.dirname(q)
        if q in out and q != p:
            out[q] -= sizes[p]
    r = {}
    for p, v in out.items():
        inside = [[os.path.basename(k), round(sizes[k] / 1e6)] for k in sorted(kids.get(p, ()), key=lambda k: -sizes[k]) if k not in chosen and sizes[k] >= 1e6][:40]
        r[p] = [max(0, round(v / 1e6)), inside]
    return r


def shares(own, chosen):
    """{folder: [[MB by kind], [MB by age]]}, what has its own rectangle taken off the folder around it, like the sizes."""
    r = {p: [list(own[p][1]), list(own[p][2])] for p in chosen}
    for p in sorted(chosen, key=len, reverse=True):
        q = os.path.dirname(p)
        while q not in r and os.path.dirname(q) != q:
            q = os.path.dirname(q)
        if q in r and q != p:
            for i in (0, 1):
                r[q][i] = [a - b for a, b in zip(r[q][i], own[p][i + 1])]
    return {p: [[max(0, round(v / 1e6)) for v in l] for l in x] for p, x in r.items()}


def before_bin(path):
    """Windows renames what goes to its bin ($RXXXXXX.ext) and keeps the old path in a small file beside it ($IXXXXXX.ext) -> that old path, or ''"""
    l = path.split("\\")
    i = next((i for i, x in enumerate(l) if x.lower() == "$recycle.bin"), None)
    if i is None or len(l) < i + 3 or not l[i + 2].startswith("$R"):
        return ""
    try:
        with open("\\".join([*l[:i + 2], "$I" + l[i + 2][2:]]), "rb") as f:
            b = f.read(4096)
    except OSError:
        return ""
    name = b[28:28 + int.from_bytes(b[24:28], "little") * 2] if b[:1] == b"\x02" else b[24:544]
    return "\\".join([name.decode("utf-16-le", "replace").split("\0")[0], *l[i + 3:]])


def back(system, claims):
    """The space that could be had back, checked folder by folder -> [[level, what, how, path, MB, last change]]"""
    rules, r = reclaim.Rules(system), []

    def one(x):
        p, (size, _, t, old) = x
        rule = rules.again(p)
        if not rule:
            return None
        level, _, what, how = rule
        if what == reclaim.TEMP:
            size = old
        if size < 1e6 or (level != "decide" and not rules.zone(p) and reclaim.kept_by_git(p)):
            return None
        if level != "decide" and size > 3e7:
            size *= 1 - reclaim.linked(p)
        return [level, what, how, p, round(size / 1e6), int(t)] if size >= 1e6 else None
    with ThreadPoolExecutor(4) as pool:
        r = [x for x in pool.map(one, claims.items()) if x]
    return sorted(r, key=lambda x: -x[4])


def same(files):
    """Files that are the same twice or more, what git keeps for itself left out -> ([[MB of one, [paths]]], groups not compared)"""
    git = os.sep + ".git" + os.sep
    g, left = twins.find([x for x in files if git not in x[1]])
    return [[round(s / 1e6), l] for s, l in g[:BIG]], left


def measure(system, roots, wanted, out, protected=False, extra_skip=(), depth=6):
    """roots: where to walk. Writes {"days": {day: {path: MB}}, "inside": {path: [...]}, "at", "denied", "asks": [...]}"""
    try:
        with open(out, encoding="utf8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    home, asks = os.path.expanduser("~"), []
    if system == "macos" and not protected:
        users = [os.path.join("/Users", u) for u in os.listdir("/Users")] if os.path.isdir("/Users") else [home]
        asks = [os.path.join(u, x) for u in users for x in MAC_ASKS]
        asks += [os.path.join("/System/Volumes/Data", x.lstrip("/")) for x in asks]
    w = walk.walk(system, roots, [*SKIP[system], *extra_skip, *asks], depth, workers=2 if system == "linux" else min(8, os.cpu_count() or 2))     # a server has other things to do
    sizes, today = {p: x[0] for p, x in w["own"].items()}, datetime.date.today()
    repos = sorted((r for r in w["repos"] if sizes.get(r, 0) > 2e6), key=lambda r: -sizes[r])[:90]
    found = cut(sizes, [*wanted, *repos], sum(sizes[r] for r in roots if r in sizes))
    days = {d: v for d, v in (old.get("days") or {}).items() if d >= (today - datetime.timedelta(days=KEEP)).isoformat()}
    days[today.isoformat()] = {p: x[0] for p, x in found.items()}
    data = {"days": days, "inside": {p: x[1] for p, x in found.items() if x[1]}, "repos": repos, "at": int(time.time()), "denied": w["denied"], "files": w["files"], "seconds": w["seconds"],
            "asks": [a for a in asks if a.startswith("/Users") and os.path.lexists(a)], "shares": shares(w["own"], found), "big": [[round(s / 1e6), t, p, walk.kind(os.path.basename(p)), before_bin(p)] for s, t, p in w["big"][:BIG]], "back": back(system, w["claims"])}
    data["twins"], data["twins_left"] = same(w["twins"])
    with open(out + ".tmp", "w", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(out + ".tmp", out)
    return data


KEEP, BIG = 40, 200


def background():
    """Low priority: the person comes first."""
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)
    elif hasattr(os, "nice"):
        os.nice(15)

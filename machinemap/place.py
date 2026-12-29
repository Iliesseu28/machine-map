"""Gives every item its place on the map: project > block > name, what it is for, and its icon. In this order:

    1. rules.json, written by the owner (or by their AI): always wins
    2. what the source says (the project of a container...)
    3. catalog.txt: about 200 known programs
    4. a safe default, by kind
"""
import fnmatch
import os
import re

from .config import parse

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ("p", "b", "n", "r", "icon", "url", "admin", "backup")


def squash(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def nice(s):
    """'my-app_web' -> 'My app web'. Names already written for people are left alone."""
    s = s.strip()
    if re.fullmatch(r"[a-z0-9._-]+", s):
        s = re.sub(r"[-_]+", " ", s).strip()
        s = s[:1].upper() + s[1:]
    return s


class Catalog:
    def __init__(self, folder=""):
        self.rows, self.words = [], []
        for f in (os.path.join(HERE, "catalog.txt"), os.path.join(folder, "catalog.txt")):
            if not os.path.exists(f):
                continue
            with open(f, encoding="utf-8-sig") as h:
                for line in h:
                    x = [y.strip() for y in line.split("|")]
                    if len(x) == 5 and not line.startswith("#"):
                        k = len(self.rows)
                        self.rows.append(dict(zip(("name", "cat", "icon", "role"), x[1:])))
                        self.words += [(w.strip().lower().replace("/", "\\") if "\\" in w or "/" in w else w.strip().lower(), k) for w in x[0].split(",") if w.strip()]
        self.words.sort(key=lambda x: (-len(x[0]), -x[1]))
        self.names = {r["name"].lower(): k for k, r in enumerate(self.rows)}
        self.known = {}

    def find(self, text):
        text = (text or "").lower()
        if text in self.names:
            return self.rows[self.names[text]]
        if text not in self.known:
            alt, hit = text.replace("/", "\\"), None
            for w, k in self.words:
                i = (alt if "\\" in w else text).find(w)
                while i >= 0 and hit is None:       # short words must be whole words: 'arc' is not in 'search'
                    a, z = text[i - 1:i], text[i + len(w):i + len(w) + 1]
                    if (not a.isalnum() or not w[0].isalnum()) and (not z.isalnum() or not w[-1].isalnum() or len(w) > 6):
                        hit = k
                    i = text.find(w, i + 1)
                if hit is not None:
                    break
            self.known[text] = None if hit is None else self.rows[hit]
        return self.known[text]


class Rules:
    """rules.json: a list of {"match": "pattern" or [patterns], "p", "b", "n", "r", "icon", "url", "admin", "backup", "hide"}.

    A pattern (* and ?) is compared with the id, the technical name, the path, the name, the project, the image and the command of each item. For each field, the first rule that gives it wins.
    """
    def __init__(self, path):
        self.path, self.at, self.list, self.error = path, 0, [], ""
        try:
            self.reload()
        except ValueError as e:         # the map starts all the same, and says it
            self.error = str(e)

    def reload(self):
        at = os.path.getmtime(self.path) if os.path.exists(self.path) else 0
        if at == self.at:
            return False
        self.at, rows = at, []
        if at:
            data = parse(self.path)
            for k, x in enumerate(data.get("rules", data) if isinstance(data, dict) else data):
                if not isinstance(x, dict) or not x.get("match"):
                    raise ValueError(f"{self.path}: rule number {k + 1} has no \"match\"")
                m = x["match"] if isinstance(x["match"], list) else [x["match"]]
                rows.append((re.compile("|".join(fnmatch.translate(str(y).lower().replace("\\", "/")) for y in m)), x))
        self.list = rows
        return True

    def find(self, x):
        r = {}
        words = [str(x.get(k) or "").lower().replace("\\", "/") for k in ("id", "key", "tech", "path", "n", "p", "image", "cmd")]
        for m, rule in self.list:
            if any(w and m.match(w) for w in words):
                for k in (*FIELDS, "hide"):
                    if k in rule:
                        r.setdefault(k, rule[k])
        return r


OWN = {"task": "Planned tasks", "program": "Running scripts", "service": "Services", "app": "Apps", "folder": "Files"}
OS_BLOCK = {"task": "Planned tasks", "service": "Services", "app": "Included apps", "system": "Core", "folder": "Files", "program": "Core"}


class Placer:
    def __init__(self, folder, system, t):
        self.catalog, self.rules, self.system, self.t = Catalog(folder), Rules(os.path.join(folder, "rules.json")), system, t

    def place(self, x, items):
        """item -> the piece shown by the page (short keys: see docs/PROTOCOL.md), or None when a rule hides it."""
        t, g = self.t, x["g"]
        own, c = self.rules.find(x), self.catalog.find(x.get("look") or x["n"])
        host = items.get(x.get("app") or "") if ":" in (x.get("app") or "") else None
        os_part = x.get("app") == "os" or bool(x.get("store") and not c and str(x.get("tech")).lower().startswith(("microsoft.", "microsoftwindows.", "microsoftcorporationii.")))
        name = x["n"]
        owner = items.get(x.get("of") or "")
        if owner and owner is not x:        # a volume or a job of a database lives with its container
            q = self.place(owner, items) or {}
            p, b = q.get("p", t("To sort")), q.get("b", t("To sort"))
        elif x.get("p"):
            p, b = nice(x["p"]), nice(x.get("b") or x["p"])
        elif os_part:
            p, b = self.system.name.split(",")[0], t(OS_BLOCK[g])
        elif x.get("app") == "drives":
            p, b = t("Other drives"), t("Other drives")
        elif x.get("app") == "files":
            p, b = t("My files"), x.get("b") or t("Files")
        elif x.get("app") == "repo":
            p, b = t("My projects"), nice(x["n"])
        elif host and host is not x:
            q = self.place(host, items) or {}
            p, b = q.get("p", t("To sort")), q.get("b", t("To sort"))
            c = c or self.catalog.find(host.get("look"))
        elif x.get("own") and not (c and g in ("app", "service")):
            p, b = t("My automations"), t(OWN[g])
        elif c:
            p, b = t(c["cat"]), t(c["name"])
        elif g == "app":
            p, b = t("Other apps"), name
        elif g == "container":
            p, b = nice(name), nice(name)
        elif g == "folder":
            p, b = t("My files"), t("Files")
        else:
            p, b = t("To sort"), t(OWN.get(g, "Services"))
        role = x.get("r") or (t(c["role"]) if c and g in ("app", "container") else "") or (t("Part of {0}.", (self.place(host, items) or {}).get("n") or host["n"]) if host and host is not x else "")
        role = role or (t("Data of {0}.", (self.place(owner, items) or {}).get("n") or owner["n"]) if owner and owner is not x else t("Part of {0}.", t(c["name"])) if c and not x.get("own") else "")
        icon = own.get("icon") or x.get("icon") or (c["icon"] if c else "")
        r = {"id": x["id"], "p": own.get("p", p), "b": own.get("b", b), "n": own.get("n", name if x.get("store") else t(nice(name) if g in ("container", "folder") else name)), "r": own.get("r", t(role) if role else ""), "g": g, "s": x["s"], "ic": icon, "ruled": "icon" in own, "known": bool(os_part or role or own.get("r"))}
        if g == "app" and c and "n" not in own and x.get("store") is None and len(r["n"]) > 28:
            r["n"] = t(c["name"])
        return None if own.get("hide") else r | {k: own[k] for k in ("url", "admin", "backup") if k in own}

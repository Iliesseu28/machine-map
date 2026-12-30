"""`machinemap demo`: an invented server, shown by the real program. Nothing of your machine is read, and everything written goes away with it.

Every name, size and number below is made up. It is also the shortest example of what a system must answer (see systems/__init__.py)."""
import contextlib
import datetime
import json
import math
import os
import random
import shutil
import tempfile
import threading
import time

from . import config as cfg
from . import disks
from .i18n import Translator

CORES, RAM, DISK = 8, 32000, 480
DOCK = "/var/lib/docker/volumes/"
# project, block, name, kind, icon, what it is for, state, MB of memory, cores used, MB on the disk, where
THINGS = [
    ("Shop", "Website", "Shop website", "container", "nodejs", "The pages customers see.", "on", 780, .42, 640, ""),
    ("Shop", "Website", "Payments", "container", "stripe", "Receives the payments.", "on", 240, .05, 120, ""),
    ("Shop", "Database", "Shop database", "container", "postgresql", "Customers, products and orders.", "on", 1900, .3, 90, ""),
    ("Shop", "Database", "Orders and products", "folder", "postgresql", "The data of the database.", "on", 0, 0, 38200, DOCK + "shop-db"),
    ("Shop", "Database", "Cache", "container", "redis", "Answers kept ready.", "on", 310, .03, 40, ""),
    ("Shop", "Emails", "Newsletter queue", "container", "listmonk", "Sends the newsletters.", "ko", 60, 0, 210, ""),
    ("Shop", "Emails", "Newsletter sending", "task", "lucide:mail", "Sends the newsletter that is ready.", "on", 0, 0, 0, "0 8 * * 2"),
    ("Shop", "Files", "Product pictures", "folder", "minio", "The pictures of the shop.", "on", 0, 0, 46100, DOCK + "shop-media"),
    ("Photos", "Immich", "Immich", "container", "immich", "The family photos.", "on", 1450, .22, 310, ""),
    ("Photos", "Immich", "Face recognition", "container", "immich", "Finds who is on a photo.", "on", 2100, .08, 2900, ""),
    ("Photos", "Immich", "Photo library", "folder", "immich", "Photos and videos.", "on", 0, 0, 121000, "/srv/photos"),
    ("Photos", "Immich", "Face search", "task", "immich", "Looks at the photos of the day.", "on", 0, 0, 0, "30 2 * * *"),
    ("Films", "Jellyfin", "Jellyfin", "container", "jellyfin", "Films and series on the television.", "on", 620, .06, 410, ""),
    ("Films", "Jellyfin", "Film library", "folder", "jellyfin", "The films.", "on", 0, 0, 74800, "/srv/films"),
    ("AI", "Ollama", "Ollama", "container", "ollama", "AI models that answer without leaving the server.", "on", 4200, .5, 380, ""),
    ("AI", "Ollama", "AI models", "folder", "ollama", "The models that were downloaded.", "on", 0, 0, 29500, DOCK + "ollama"),
    ("AI", "Assistant", "Assistant", "container", "open-webui", "The page to talk to the models.", "on", 540, .04, 900, ""),
    ("Automations", "n8n", "n8n", "container", "n8n", "Runs the automations.", "on", 690, .12, 450, ""),
    ("Automations", "n8n", "Orders of the day", "task", "n8n", "Sends the sales of the day by message.", "on", 0, 0, 0, "0 23 * * *"),
    ("Automations", "n8n", "Stock check", "task", "n8n", "Warns when a product runs out.", "on", 0, 0, 0, "0 */2 * * *"),
    ("Automations", "n8n", "Invoices to the accountant", "task", "n8n", "Sends the invoices of the week.", "on", 0, 0, 0, "0 6 * * *"),
    ("Automations", "n8n", "Automation data", "folder", "n8n", "What the automations remember.", "on", 0, 0, 2300, DOCK + "n8n"),
    ("Monitoring", "Uptime Kuma", "Uptime Kuma", "container", "uptime-kuma", "Warns when a site stops answering.", "on", 180, .03, 390, ""),
    ("Monitoring", "Grafana", "Grafana", "container", "grafana", "Curves.", "on", 260, .02, 420, ""),
    ("Passwords", "Vaultwarden", "Vaultwarden", "container", "vaultwarden", "The passwords of the family.", "on", 90, .01, 60, ""),
    ("Files", "Nextcloud", "Nextcloud", "container", "nextcloud", "Shared files and calendars.", "on", 720, .07, 1200, ""),
    ("Files", "Nextcloud", "Shared files", "folder", "nextcloud", "The files everyone shares.", "on", 0, 0, 24400, DOCK + "nextcloud"),
    ("Blog", "Ghost", "Blog", "container", "ghost", "The blog of the shop.", "on", 330, .02, 610, ""),
    ("Blog", "Old blog", "Old blog", "container", "wordpress", "Replaced by the new one.", "off", 0, 0, 540, ""),
    ("Blog", "Old blog", "Pages of the old blog", "folder", "wordpress", "Kept just in case.", "off", 0, 0, 5200, DOCK + "old-blog"),
    ("Backups", "Night backup", "Night backup", "task", "restic", "Copies everything to another place.", "on", 0, 0, 0, "15 3 * * *"),
    ("Backups", "Night backup", "Check of the backup", "task", "restic", "Reads the copy again to be sure of it.", "on", 0, 0, 0, "45 4 * * *"),
    ("Backups", "Night backup", "Last copies", "folder", "restic", "The last seven nights.", "on", 0, 0, 21600, "/srv/backups"),
    ("Web entrance", "Traefik", "Traefik", "container", "traefik", "Sends each address to the right program.", "on", 140, .06, 180, ""),
    ("Web entrance", "Certificates", "Renewal of the certificates", "task", "lucide:shield-check", "Keeps the padlock of the sites.", "on", 0, 0, 0, "20 1 * * *"),
    ("Linux", "Services", "Docker", "service", "docker", "Runs the containers.", "on", 410, .09, 0, ""),
    ("Linux", "Services", "Remote access", "service", "lucide:terminal", "Lets the administrator in.", "on", 24, 0, 0, ""),
    ("Linux", "Services", "Printing", "service", "lucide:printer", "Never used here.", "off", 0, 0, 0, ""),
    ("Linux", "Services", "Docker images", "folder", "docker", "The programs of the containers.", "on", 0, 0, 23800, "/var/lib/docker/image"),
    ("Linux", "Planned tasks", "Cleaning of temporary files", "task", "lucide:brush-cleaning", "", "on", 0, 0, 0, "10 0 * * *"),
    ("Linux", "Planned tasks", "Updates", "task", "linux", "Security updates.", "on", 0, 0, 0, "0 5 * * *"),
]
NIGHTS = {"Night backup": (52, 2.6), "Check of the backup": (31, 1.4), "Face search": (38, 3.1), "Updates": (6, .8), "Orders of the day": (.4, .1), "Stock check": (.3, .1), "Cleaning of temporary files": (1.5, .2),
          "Renewal of the certificates": (.2, 0), "Invoices to the accountant": (1.1, .2), "Newsletter sending": (12, .5)}
MORE = {"/usr": 7400, "/var/log": 3900, "/var/cache": 1700, "/home/alex": 2600, "/home/alex/projects/shop": 1900, "/home/alex/projects/blog": 700, "/home/alex/projects/recipes": 420, "/home/alex/.cache": 3100}
GB = 1000
FILES = [("/srv/films/Mountain documentary.mkv", 14.2, 0, 400), ("/srv/films/Concert 2024.mkv", 11.8, 0, 700), ("/srv/films/The old lighthouse.mp4", 8.4, 0, 200), ("/srv/films/Winter road.mkv", 7.1, 0, 900), ("/srv/films/Space for children.mp4", 5.2, 0, 90),
         ("/srv/photos/2026/Wedding, full film.mov", 9.6, 0, 120), ("/srv/photos/2025/Holidays by the sea.mov", 4.4, 0, 480), ("/srv/photos/2026/Drone.mov", 3.8, 0, 60), ("/srv/photos/2023/Birthday.mp4", 2.1, 0, 1100), ("/srv/photos/exports/Album 2025.zip", 3.3, 4, 330),
         (DOCK + "ollama/models/large.gguf", 17.4, 7, 45), (DOCK + "ollama/models/small.gguf", 4.7, 7, 200), (DOCK + "ollama/models/vision.gguf", 6.1, 7, 20), (DOCK + "shop-db/base/orders", 12.3, 7, 0), (DOCK + "shop-db/base/visits", 9.8, 7, 0),
         ("/srv/backups/monday.tar.zst", 3.4, 4, 5), ("/srv/backups/tuesday.tar.zst", 3.4, 4, 4), ("/srv/backups/before the move.tar", 6.8, 4, 610), ("/home/alex/projects/shop/catalogue.pdf", .4, 3, 75), (DOCK + "shop-media/raw/spring.zip", 5.9, 4, 260), ("/var/log/journal/system.journal", 2.2, 7, 0)]
TWINS = [("/srv/photos/2026/Wedding, full film.mov", "/srv/films/Wedding, full film.mov", 9600), (DOCK + "shop-media/raw/spring.zip", "/home/alex/spring.zip", 1900), ("/srv/photos/exports/Album 2025.zip", "/srv/photos/exports/Album 2025 (1).zip", 3300),
         ("/srv/films/Winter road.mkv", DOCK + "nextcloud/films/Winter road.mkv", 7100), ("/home/alex/projects/shop/catalogue.pdf", DOCK + "nextcloud/catalogue.pdf", 400)]
BACK = [("back", "Cache of a program", "", "/home/alex/.cache/browser", 1700, 2), ("back", "Updates already installed", "", "/var/cache/apt/archives", 1400, 12), ("back", "Logs of the system", "", "/var/log/journal", 2600, 0), ("back", "Temporary files, 7 days old or more", "", "/tmp", 900, 30),
        ("rebuild", "Parts downloaded for a project", "npm install", "/home/alex/projects/shop/node_modules", 1100, 40), ("rebuild", "Parts downloaded for a project", "npm install", "/home/alex/projects/blog/node_modules", 480, 210), ("rebuild", "Result of a build", "npm run build", "/home/alex/projects/shop/.next", 390, 40),
        ("rebuild", "Downloads kept by a tool", "npm install", "/home/alex/.npm/_cacache", 1300, 9), ("decide", "AI models", "", DOCK + "ollama/models", 28200, 20), ("decide", "The bin", "", "/home/alex/.local/share/Trash", 2300, 60)]
# the disks around the machine: id, kind, model, GB, [volume, [folder, GB, [folder inside, GB]]]
AROUND = [("demo-ssd", "ssd", "Pocket SSD 1TB", 1000, [("Work", [("Projects", 212, [("shop", 96), ("mobile app", 61), ("website", 38)]), ("Videos to edit", 168, [("Summer film", 92), ("Interviews", 54)]), ("Photos of the year", 94, []), ("AI models", 71, []), ("Music", 38, [])])]),
          ("demo-disk", "disk", "Desk Drive 4TB", 4000, [("Backups", [("Copies of the server", 820, [("December", 310), ("November", 290), ("October", 210)]), ("Phones", 140, [])]), ("Films", [("Films", 610, []), ("Series", 290, [])]), ("Games", [("Games", 240, [])]), ("Old projects", [("Archives", 130, [])])]),
          ("demo-stick", "stick", "USB Flash", 64, [("HOLIDAYS", [("Photos", 31, []), ("Films for the train", 14, [])])])]
BY_KIND = {"photos": [64, 33, 0, 0, 3, 0, 0, 0, 0], "films": [97, 0, 2, 1, 0, 0, 0, 0, 0], "shop-media": [2, 80, 0, 3, 15, 0, 0, 0, 0], "ollama": [0, 0, 0, 0, 0, 0, 0, 100, 0], "backups": [0, 0, 0, 0, 100, 0, 0, 0, 0], "usr": [0, 0, 0, 2, 3, 70, 12, 8, 5], "projects": [0, 8, 0, 6, 0, 4, 78, 2, 2]}


def ident(x):
    return {"container": "c:", "folder": "d:", "task": "t:", "service": "s:"}[x[3]] + (x[10] if x[3] == "folder" else x[2])


def runs_between(x, a, z):
    """The runs an ordinary cron line would have made: only the shapes used above are understood."""
    m, h, _, _, wd = x[10].split()
    d = datetime.datetime.fromtimestamp(a).replace(hour=0, minute=0, second=0, microsecond=0)
    while d.timestamp() < z:
        for hour in range(0, 24, 2) if h == "*/2" else [int(h)]:
            t = d.replace(hour=hour, minute=int(m)).timestamp()
            if a <= t < z and (wd == "*" or d.isoweekday() % 7 == int(wd)):
                yield t
        d += datetime.timedelta(days=1)


class System:
    kind, name, programs = "demo", "Linux", {}

    def __init__(self):
        now = time.time()
        self.born, self.told = now, now
        self.agenda = sorted((t, t + NIGHTS[x[2]][0] * 60 * (.85 + .3 * random.Random(f"{x[2]}{int(t)}").random()), i, NIGHTS[x[2]][1]) for i, x in enumerate(THINGS) if x[3] == "task" for t in runs_between(x, now - 9 * 86400, now + 3 * 86400))

    def load(self, t):
        """{piece: [MB, cores, MB read, MB written]} at a moment, the same answer each time it is asked."""
        d = datetime.datetime.fromtimestamp(t)
        hour, r, r0 = d.hour + d.minute / 60, {}, random.Random(int(t) // 20)
        r1 = random.Random(int(t) // 1500)
        day = .35 + .65 * max(0, math.sin((hour - 7) / 16 * math.pi)) ** 1.5
        for x in THINGS:
            if x[7]:
                wave = day * (.75 + .3 * r0.random() + .4 * r1.random()) * (6 if x[2] == "Ollama" and r1.random() > .8 else 1)
                r[ident(x)] = [x[7] * (.94 + .1 * day + .01 * r0.random()), x[8] * wave, 0, 0]
        for a, z, i, c in self.agenda:
            if a <= t < z:
                r[ident(THINGS[i])] = [420 + 300 * c, c * (.8 + .4 * r0.random()), 60, 45]
        r["sys:os"] = [1500, .12 + .1 * r0.random(), 0, 0]
        return r

    def free(self, t):
        return 71 + 4.1 * (self.born - t) / 86400 + .5 * math.sin(t / 9000)

    def total(self, r):
        return {"cpu": round(min(100, sum(v[1] for v in r.values()) / CORES * 100), 1), "ram": round(sum(v[0] for v in r.values())), "ram_total": RAM, "cores": CORES, "disk": round(DISK - self.free(time.time())), "disk_total": DISK, "t": int(time.time())}

    def fast(self):
        r = self.load(time.time())
        return self.total(r), r

    def inventory(self):
        r = []
        for x in THINGS:
            p, b, n, g, icon, role, s = x[:7]
            i = {"id": ident(x), "g": g, "p": p, "b": b, "n": n, "icon": icon, "r": role, "s": s, "look": n, "tech": x[10] if g == "folder" else n.lower().replace(" ", "-")}
            if g == "task":
                i |= {"cron": x[10], "s": "on"}
            if g == "container" and s == "on":
                i["since"] = self.born - 86400 * (3 + len(n) % 17)
            if s == "ko":
                i |= {"say": "keeps restarting", "restarts": 41}
            r.append(i)
        r.append({"id": "sys:os", "g": "system", "n": "Linux, the system itself", "s": "on", "app": "os", "look": "Linux"})
        return r

    def states(self, items):
        now, r = time.time(), {}
        for a, z, i, _ in self.agenda:
            if a <= now:
                r[ident(THINGS[i])] = {"s": "busy" if now < z else "on", "last": datetime.datetime.fromtimestamp(a, datetime.timezone.utc).isoformat(timespec="seconds")}
        return r

    def runs(self):
        a, self.told = self.told, time.time()
        return [(ident(THINGS[i]), s, z, 0) for s, z, i, _ in self.agenda if a <= z < self.told]

    def inside(self, i):
        v = self.load(time.time()).get(i)
        return [["main program", round(v[0] * .7), round(v[1] * .8 / CORES * 100, 1)], ["helper", round(v[0] * .3), round(v[1] * .2 / CORES * 100, 1)]] if v else []

    def drives(self):
        return [{"path": "/", "name": "/", "total": DISK * 1e9, "used": (DISK - self.free(time.time())) * 1e9, "main": True, "disk": "demo", "kind": "ssd"}] + [
            {"path": f"/media/{v}", "name": v, "label": v, "total": gb * 1e9, "used": sum(k[1] for k in ks) * 1e9, "free": (gb - sum(k[1] for _, x in vs for k in x)) * 1e9, "main": False, "disk": i, "pool": i, "kind": kind, "hw": hw}
            for i, kind, hw, gb, vs in AROUND if kind != "stick" for v, ks in vs]

    def places(self):
        return {x[10]: ident(x) for x in THINGS if x[3] == "folder"} | {"/usr": "os", "/var/log": "os", "/var/cache": "os", "/home/alex": "files"}

    def root_files(self):
        return {}


def sizes(system):
    """What the walk of the disk would have written, day by day, so that the page can say what grew."""
    today, now = datetime.date.today(), int(time.time())
    base = {x[10]: x[9] for x in THINGS if x[3] == "folder"} | MORE
    lack = (DISK - system.free(now)) * GB - sum(base.values()) - 2100
    grow = {DOCK + "shop-db": 1500, "/srv/photos": 1900, "/var/log": 260, "/srv/backups": 400}
    base["/srv/photos"] += max(0, round(lack))
    days = {(today - datetime.timedelta(days=d)).isoformat(): {p: max(1, v - grow.get(p, 0) * d) for p, v in base.items()} for d in range(8, -1, -1)}
    shares = {p: [[round(v * k / 100) for k in next((q for n, q in BY_KIND.items() if n in p), [0, 3, 0, 5, 7, 5, 5, 65, 10])], [round(v * a) for a in ((.7, .2, .06, .04) if p in grow else (.1, .25, .25, .4))]] for p, v in base.items()}
    return {"days": days, "inside": {}, "repos": [p for p in base if "/projects/" in p], "at": now, "denied": 0, "asks": [], "files": 1284000, "seconds": 21.4, "shares": shares, "twins_left": 0,
            "big": sorted(([round(g * GB), now - age * 86400, p, k, ""] for p, g, k, age in FILES), reverse=True), "twins": [[mb, [a, b]] for a, b, mb in TWINS], "back": [[lv, what, how, p, mb, now - age * 86400] for lv, what, how, p, mb, age in BACK]}


def around(folder):
    """What was read on the other disks, and the stick that was unplugged three days ago."""
    now = int(time.time())
    disks.write(folder, "outside.json", {i: {"at": now - 7200, "vols": [{"n": v, "path": f"/media/{v}", "mb": sum(k[1] for k in ks) * GB, "k": [[n, g * GB, [[a, b * GB] for a, b in inside]] for n, g, inside in ks]} for v, ks in vs]} for i, _, _, _, vs in AROUND})
    i, kind, hw, gb, vs = AROUND[-1]
    used = sum(k[1] for _, ks in vs for k in ks) * 1e9
    disks.write(folder, "disks.json", {i: {"kind": kind, "hw": hw, "main": False, "total": gb * 1e9, "used": used, "vols": [{"path": f"/media/{v}", "n": v, "used": used, "copy": False} for v, _ in vs], "seen": now - 3 * 86400}})


def fill(e, system):
    """Eight days of history: every minute for the last two, one minute out of five before."""
    now = int(time.time() // 60 * 60)
    place = {i: (p["p"], p["b"]) for i, p in e.pieces.items()}
    for t in [*range(now - 8 * 86400, now - 2 * 86400, 300), *range(now - 2 * 86400, now, 60)]:
        r, val, proj = system.load(t), {}, {}
        for i, v in r.items():
            p, b = place.get(i, ("Linux", "Core"))
            for k in (i, f"b:{p}/{b}", "p:" + p):
                o = val.get(k, (0, 0, 0, 0))
                val[k] = (o[0] + v[1], o[1] + v[0], o[2] + v[2], o[3] + v[3])
            o = proj.get(p, (0, 0))
            proj[p] = (o[0] + v[1], o[1] + v[0])
        m = system.total(r)
        val["*"] = (m["cpu"] / 100 * CORES, m["ram"], 0, 0)
        e.history.add(t, val, m["cpu"], m["ram"], system.free(t), proj)
    for d in range(7, 0, -1):
        e.history.disk(now - d * 86400, system.free(now - d * 86400), DISK)
    for a, z, i, _ in system.agenda:
        if z < now:
            e.history.run(ident(THINGS[i]), a, z, int(THINGS[i][2] == "Check of the backup" and now - 4 * 86400 < a < now - 3 * 86400))


@contextlib.contextmanager
def folder_for_now():
    d = tempfile.mkdtemp(prefix="machine-map-demo-")
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)        # Windows may still hold the history for a moment


def run(port, lang="en", offline=False):
    from .engine import Engine
    from .icons import gather
    from .server import serve
    with folder_for_now() as d:
        with open(os.path.join(d, "config.json"), "w", encoding="utf8") as f:
            json.dump({"name": "Demo", "lang": lang, "port": port, "demo": True, "disk_walk": False, "docker": False, "n8n": False, "databases": False}, f)
        c, system = cfg.load(d), System()
        with open(os.path.join(d, "sizes.json"), "w", encoding="utf8") as f:
            json.dump(sizes(system), f)
        around(d)
        e = Engine(c, system, Translator(lang))
        e.measure()
        e.extra_sizes = {ident(x): x[9] for x in THINGS if x[3] == "container"}
        e.inventory()
        fill(e, system)
        s = serve(c, e)
        if not offline:
            threading.Thread(target=lambda: (gather(c, system, list(e.items.values()), e.placer), e.publish()), daemon=True).start()
        e.start()
        print(f"machine-map, invented server: http://localhost:{port}/   (Ctrl+C to stop)", flush=True)
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            e.history.close()

"""python -m machinemap <command> [--dir FOLDER]

    serve        the page and the live channel (default)
    check        what the page shows against what the machine really holds: the proof that nothing is missing
    scan         everything found, as JSON (for an AI that writes rules.json)
    unknown      only what has no name or no explanation yet
    icons        gathers the logos (--offline: only those of the installed programs)
    sizes        measures the disks now (--main: only those of the machine, --others: only those plugged in from outside)
    install      starts the page with the machine, and keeps it running     uninstall   the opposite
    token        where the password for the other machines is kept
    demo         an invented server, to see the page without installing anything
"""
import argparse
import json
import os
import sys
import time

from . import config as cfg
from .i18n import Translator


def make(a):
    c = cfg.load(a.dir)
    if a.port:
        c["port"] = a.port
    from . import systems
    return c, systems.load(), Translator(c["lang"])


def others(c, system, only=None):
    """The disks plugged in from outside, one after the other."""
    from . import disks, sizes
    if c.get("other_disks") is False:
        return
    sizes.background()
    disks.measure(system.kind, system.drives(), c["dir"], [os.path.expanduser(x) for x in c.get("skip", [])], only, lambda d: print(f"{d['hw'] or d['kind']}: {round(d['used'] / 1e9)} GB used", flush=True))


def sizes(c, system):
    from . import connectors
    from . import sizes as z
    skip = []
    for k in connectors.load(c, system, c["dir"], lambda *x: None).values():
        skip += [x for x in getattr(k, "roots", list)() if x]
    if hasattr(system, "installed"):
        for x in system.installed().values():
            if x["dir"]:
                system.dirs[x["dir"]] = "a:" + x["dir"].lower()
    roots = [d["path"] for d in system.drives() if d["main"] or d.get("file")] + c.get("walk", [])
    if system.kind == "macos":
        roots += ["/System/Volumes/Data"]
        skip += system.twice()
    z.background()
    return z.measure(system.kind, roots, list(system.places()), os.path.join(c["dir"], "sizes.json"), c.get("protected_folders", False), [*skip, *c.get("skip", [])])


def main():
    for s in (sys.stdout, sys.stderr):
        if s and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="machinemap", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="?", default="serve", choices="serve check scan unknown icons sizes install uninstall token demo".split())
    p.add_argument("--dir")
    p.add_argument("--port", type=int)
    p.add_argument("--lang", help="language of the demo (en, fr); elsewhere it is \"lang\" in config.json")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--main", action="store_true")
    p.add_argument("--others", nargs="?", const="", metavar="ID,ID")
    a = p.parse_args()
    if a.command == "demo":
        from . import demo
        return demo.run(a.port or 8098, a.lang or "en", a.offline)
    try:
        c, system, t = make(a)
    except ValueError as e:
        sys.exit(str(e))
    if a.command == "token":
        cfg.token(c)
        return print(os.path.join(c["dir"], "token"))
    if a.command in ("install", "uninstall"):
        from . import install
        return getattr(install, a.command)(c)
    if a.command == "sizes":
        if a.others is None:
            d = sizes(c, system)
            print(json.dumps({"files": d["files"], "not readable": d["denied"], "folders": len(next(reversed(d["days"].values())))}), flush=True)
        return None if a.main else others(c, system, a.others.split(",") if a.others else None)
    from .engine import Engine
    e = Engine(c, system, t)
    if a.command == "serve":
        from .server import serve
        s = serve(c, e)
        e.start()
        print(f"machine-map: http://{'localhost' if c['bind'] in ('127.0.0.1', '0.0.0.0') else c['bind']}:{c['port']}/", flush=True)
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            e.history.close()
        return None
    e.measure()
    e.inventory()
    if a.command == "icons":
        from .icons import gather
        miss = gather(c, system, list(e.items.values()), e.placer, a.offline)
        n = len(os.listdir(os.path.join(c["dir"], "icons")))
        return print(f"{n} logos in {os.path.join(c['dir'], 'icons')}" + (f". Not found: {', '.join(miss)}" if miss else ""))
    if a.command in ("scan", "unknown"):
        keep = ("id", "g", "p", "b", "n", "r", "s", "say", "when", "last", "tech", "image", "url", "where", "known")
        rows = [{k: q[k] for k in keep if q.get(k) not in ("", None)} | ({"cmd": e.items[i]["cmd"]} if e.items[i].get("cmd") else {}) for i, q in e.pieces.items()]
        if a.command == "unknown":
            rows = [x for x in rows if not x["known"]]
        return print(json.dumps(rows, ensure_ascii=False, indent=1))
    from .check import report
    time.sleep(2)
    e.measure()
    e.connector_sizes()
    e.summarise()
    e.look_at_disks()
    return sys.exit(report(e, a.json))


if __name__ == "__main__":
    main()

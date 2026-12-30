"""The proof: counts the machine in another way than the page does, and compares. Exit code 1 when something is missing."""
import json
import os
import subprocess

HIDDEN = {"creationflags": 0x08000000} if os.name == "nt" else {}


def lines(*cmd):
    try:
        return [x.strip() for x in subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=60, check=False, **HIDDEN).stdout.splitlines() if x.strip()]
    except (OSError, subprocess.SubprocessError):
        return None


def counters(e):
    """[(what, names seen by an independent command, names shown by the page)]"""
    k, P, I = e.system.kind, e.pieces, e.items
    tech = lambda g: {str(I[i].get("tech")).lower() for i in P if P[i]["g"] == g}
    out = []
    if k == "windows":
        x = lines("sc", "query", "type=", "service", "state=", "all") or []
        out.append(("services", {y.split(":", 1)[1].strip().lower() for y in x if y.upper().startswith(("SERVICE_NAME", "NOM_SERVICE"))}, tech("service")))
        x = lines("schtasks", "/query", "/fo", "csv", "/nh") or []
        out.append(("planned tasks", {y.split('","')[0].strip('"').lower() for y in x if y.startswith('"\\')}, tech("task")))
    elif k == "linux":
        x = lines("systemctl", "list-units", "--type=service", "--state=active,failed", "--no-legend", "--plain", "--no-pager") or []
        out.append(("services", {y.split()[0].lower() for y in x} - {s.lower() for s in e.system.timed} - {y.split()[0].lower() for y in x if "@" in y}, tech("service")))
        x = lines("systemctl", "list-timers", "--all", "--no-legend", "--plain", "--no-pager") or []
        out.append(("timers", {w.lower() for y in x for w in y.split() if w.endswith(".timer")}, tech("task")))
    elif k == "macos":
        x = lines("launchctl", "list") or []
        mine = {f.rsplit("/", 1)[-1][:-6].lower() for d in ("~/Library/LaunchAgents", "/Library/LaunchAgents") for f in (lines("ls", os.path.expanduser(d)) or []) if f.endswith(".plist")}
        out.append(("background jobs", {y.split("\t")[-1].lower() for y in x} & mine, tech("service") | tech("task")))
        out.append(("apps", {y[:-4].lower() for y in lines("ls", "/Applications") or [] if y.endswith(".app")}, {os.path.basename(str(I[i].get("path")))[:-4].lower() for i in P if P[i]["g"] == "app"}))
    if "docker" in e.connectors and e.connectors["docker"].seen:
        b = e.connectors["docker"].bin
        out.append(("containers", {y.lower() for y in lines(b, "ps", "-a", "--format", "{{.Names}}") or []}, tech("container")))
        out.append(("volumes", {y.lower() for y in lines(b, "volume", "ls", "-q") or []}, {str(I[i].get("tech")).lower() for i in P if i.startswith("vol:")}))
    return out


def report(e, as_json):
    ok, r = True, {"machine": e.c["name"], "system": e.system.name, "counts": [], "coverage": e.coverage(), "silent sources": {k: v["say"] for k, v in e.sources.items() if not v["ok"]}}
    for what, real, shown in counters(e):
        miss = sorted(real - shown)
        ok &= not miss
        r["counts"].append({"what": what, "on the machine": len(real), "on the page": len(real) - len(miss), "missing": miss[:20]})
    r["cpu"] = {"machine %": e.machine["cpu"], "added up %": round(sum(v[1] for v in e.measures.values()), 1)}
    r["memory"] = {"used MB": e.machine["ram"], "added up MB": sum(v[0] for v in e.measures.values())}
    held, used = round(sum(e.summary["st"].values()) / 1000), round(sum(d["used"] for d in e.system.drives() if d["main"]) / 1e9)
    r["disk"] = {"used GB": used, "added up GB": held}
    twice = not e.c.get("walk") and held > used * 1.4 + 5       # a little more is normal: files with two names (Windows has many), copies that share their place
    ok &= not twice
    others = [d for d in e.disks.rows() if not d["main"]]
    r["other disks"] = [{"name": d["n"], "model": d["hw"], "plugged in": d["on"], "GB": round(d["total"] / 1000), "used GB": round(d["used"] / 1000), "measured": bool(d["at"]), "explained %": round(100 * (1 - sum(p[1] for p in d["parts"] if p[2] == "i-circle-help") / max(1, d["used"])))} for d in others]
    ok &= all(d["at"] for d in others if d["on"]) or e.c.get("disk_walk") is False
    ok &= not r["silent sources"] and r["coverage"]["mem"] >= 97
    ok &= r["coverage"]["disk"] is not None or e.c.get("disk_walk") is False
    r["complete"] = bool(ok)
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        c = r["coverage"]
        print(f"{r['machine']} ({r['system']}): {'COMPLETE' if ok else 'NOT COMPLETE'}")
        for x in r["counts"]:
            print(f"  {x['what']}: {x['on the page']} shown out of {x['on the machine']}" + (f", missing: {', '.join(x['missing'])}" if x["missing"] else ""))
        print(f"  memory: {c['mem']} % of what is used is on the page ({c['named']} % under the name of a program, the rest is the system)")
        print(f"  disk: {'not measured yet, run: machinemap sizes' if c['disk'] is None else str(c['disk']) + ' % of what is used is explained'}" + (f", {c['asks']} protected folders left alone" if c["asks"] else ""))
        for d in r["other disks"]:
            print(f"  {d['name']} ({d['model'] or 'model unknown'}): {d['used GB']} GB used out of {d['GB']}, " + ("unplugged, last measure kept" if not d["plugged in"] else f"{d['explained %']} % explained" if d["measured"] else "not measured yet, run: machinemap sizes"))
        if twice:
            print(f"  disk: {held} GB on the page for {used} GB used, something is counted twice")
        print(f"  {c['total']} things, {c['asleep']} off or closed, {c['unknown']} without explanation (machinemap unknown)")
        for k, v in r["silent sources"].items():
            print(f"  SILENT: {k}: {v}")
    return 0 if ok else 1

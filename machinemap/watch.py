"""What deserves a look, by plain rules (no AI): each alert says what, why and what to do."""
import itertools
import statistics


def slope(points):
    """points: [(epoch, GB free)] -> GB lost per day, None under three days. Median of all the slopes: one big copy does not change it."""
    if len(points) < 2 or points[-1][0] - points[0][0] < 3 * 86400:
        return None
    return statistics.median((a[1] - z[1]) / (z[0] - a[0]) * 86400 for a, z in itertools.combinations(points, 2) if z[0] - a[0] > 43200)


def look(e, now):
    """-> ([alerts], {"disk": ..., "cpu": average of the last 15 minutes})"""
    t, m, a = e.t, e.machine, []

    def add(key, s, title, why, do, pid=""):
        a.append({"key": key, "s": s, "t": title, "d": why, "f": do, "id": pid})
    main = [d for d in e.system.drives() if d["main"]]
    free, total = sum(d["total"] - d["used"] for d in main) / 1e9, sum(d["total"] for d in main) / 1e9
    lost = slope(e.history.disk(now, free, total))
    days = round(free / lost) if lost and lost > .2 else None
    disk = {"free": round(free), "total": round(total), "perday": None if lost is None else round(lost, 1), "days": days}
    for d in main:
        left, share = (d["total"] - d["used"]) / 1e9, d["used"] / d["total"]
        soon = days if len(main) == 1 else None
        if share > .9 or (soon is not None and soon <= 21):
            why = t("{0} GB left out of {1}.", round(left), round(d["total"] / 1e9)) + (" " + t("At this pace, it is full in {0} days.", soon) if soon is not None and soon < 90 else "")
            add("disk:" + d["name"], "ko" if share > .96 or (soon is not None and soon <= 7) else "warn", t("The disk {0} is almost full", "" if len(main) == 1 else d["name"]).replace("  ", " ").strip(), why, t("Look at the map in Storage view: the biggest rectangles are the first to lighten."))
    for d in e.disks.list:
        if d["on"] and not d["main"] and d["kind"] != "stick" and not all(v["copy"] for v in d["vols"]) and d["used"] / d["total"] > .95:
            add("disk:" + d["id"], "warn", t("The disk {0} is almost full", d["n"]), t("{0} GB left out of {1}.", round((d["total"] - d["used"]) / 1e9), round(d["total"] / 1e9)), t("Look at its map: the biggest rectangles are the first to lighten."))
    if m.get("ram_total") and m["ram"] / m["ram_total"] > .9:
        add("ram", "ko" if m["ram"] / m["ram_total"] > .96 else "warn", t("Memory is almost full"), t("{0} % of the memory is taken.", round(m["ram"] / m["ram_total"] * 100)), t("Look at the map in Memory view: the biggest rectangle is the first suspect."))
    with e.history.lock:
        cpu = [x[0] for x in e.history.db.execute("select cpu from minutes where t >= ?", (now - 960,))]
    avg = round(sum(cpu) / len(cpu)) if len(cpu) >= 10 else None
    if avg is not None and avg > 85:
        add("cpu", "warn", t("The machine is overloaded"), t("Processor at {0} % on average for 15 minutes: everything slows down.", avg), t("Look at the map in Processor view: the biggest rectangle is the first suspect."))
    for c in e.connectors.values():
        if hasattr(c, "alerts"):
            a += c.alerts() or []
    return a, {"disk": disk, "cpu": avg}

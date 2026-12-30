"""History behind the map, in one SQLite file: hours (average AND peak), minutes (for the replay), runs of tasks, alerts, free disk space.

An average hides a program that works two minutes a day, so every hour keeps its busiest minute next to its average.
Keys: a piece id, "b:Project/Block", "p:Project", "*" the whole machine. The peak of a project is measured (its pieces are
added minute by minute), separate peaks are never summed.
"""
import collections
import contextlib
import datetime
import json
import sqlite3
import threading
import time
import zlib

DAYS = 7                # what the page shows
KEEP = 40               # days kept, hour by hour
KEEP_MINUTES = 8        # days of the replay
NIGHT = (22, 12)        # the night starts at 22:00 and lasts 12 hours
FREQUENT = 12           # above this number of runs in a night, a task is counted instead of drawn

SCHEMA = """
create table if not exists hours(key text, h integer, avg real, peak real, mem integer, rd real, wr real, n integer, primary key(key, h)) without rowid;
create index if not exists hours_h on hours(h);
create table if not exists minutes(t integer primary key, cpu real, mem integer, free real, detail blob);
create table if not exists runs(key text, start integer, stop integer, ko integer, primary key(key, start)) without rowid;
create index if not exists runs_start on runs(start);
create table if not exists days(key text, day text, n integer, longest integer, ko integer, primary key(key, day)) without rowid;
create table if not exists disk(day text primary key, t integer, free real, total integer) without rowid;
create table if not exists alerts(key text, start integer, stop integer, tone text, title text, primary key(key, start)) without rowid;
create table if not exists meta(k text primary key, v text) without rowid;
"""


def day_of(t):
    return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d")


def midnight(days_ago=0):
    d = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - datetime.timedelta(days=days_ago)
    return int(d.timestamp())


def epoch(iso):
    if not iso:
        return None
    try:
        d = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()


class History:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self.db.executescript("pragma journal_mode=wal; pragma synchronous=normal;" + SCHEMA)
        if "total" not in [c[1] for c in self.db.execute("pragma table_info(disk)")]:
            self.db.execute("alter table disk add column total integer")
        self.hour, self.sums, self.flushed, self.cleaned = None, {}, 0.0, ""

    def close(self):
        with self.lock:
            with contextlib.suppress(sqlite3.OperationalError):     # `check` closes while the program at work is writing: its own minute is not worth an error
                self.flush()
            self.db.close()

    # ---- measures, one call a minute

    def add(self, t, values, cpu, mem, free, detail):
        """values: key -> (cores, MB, MB read, MB written) over the last minute. detail: project -> [cores, MB]."""
        h = int(t // 3600 * 3600)
        with self.lock:
            if h != self.hour:
                self.flush()
                self.hour = h       # after a restart, the hour in progress goes on where it was
                self.sums = {r[0]: list(r[1:]) for r in self.db.execute("select key, n, avg * n, peak, mem, rd, wr from hours where h = ?", (h,))}
            for key, (c, m, rd, wr) in values.items():
                a = self.sums.setdefault(key, [0, 0.0, 0.0, 0, 0.0, 0.0])
                a[0], a[1], a[2], a[3], a[4], a[5] = a[0] + 1, a[1] + c, max(a[2], c), max(a[3] or 0, m), a[4] + rd, a[5] + wr
            blob = zlib.compress(json.dumps({k: [round(v[0] * 100), round(v[1])] for k, v in detail.items() if v[0] >= .005 or v[1] >= 1}, ensure_ascii=False, separators=(",", ":")).encode())
            self.db.execute("insert or replace into minutes values(?,?,?,?,?)", (int(t), round(cpu, 1), round(mem), round(free, 2), blob))
            if t - self.flushed >= 300:
                self.flushed = t
                self.flush()

    def flush(self):
        with self.lock:
            self.db.executemany("insert or replace into hours values(?,?,?,?,?,?,?,?)",
                                [(k, self.hour, round(a[1] / a[0], 4), round(a[2], 3), round(a[3] or 0), round(a[4], 1), round(a[5], 1), a[0]) for k, a in self.sums.items() if a[0]])
            today = day_of(time.time())
            if self.cleaned != today:
                self.cleaned = today
                self.db.execute("delete from hours where h < ?", (midnight(KEEP),))
                self.db.execute("delete from minutes where t < ?", (midnight(KEEP_MINUTES),))
                self.db.execute("delete from runs where start < ?", (midnight(KEEP_MINUTES),))
                self.db.execute("delete from days where day < ?", (day_of(midnight(KEEP)),))
                self.db.execute("delete from alerts where coalesce(stop, start) < ? and stop is not null", (midnight(KEEP),))
            self.db.commit()

    def summary(self):
        """key -> [usual cores (median hour), peak, hour of the peak, highest memory] over the last 7 days."""
        with self.lock:
            rows = self.db.execute("select key, avg, peak, h, mem from hours where h >= ? order by key, avg", (midnight(DAYS - 1),)).fetchall()
        by = collections.defaultdict(list)
        for key, *x in rows:
            by[key].append(x)
        r = {}
        for key, x in by.items():
            top = max(x, key=lambda y: y[1])
            r[key] = [round(x[len(x) // 2][0], 3), round(top[1], 2), top[2], max(y[3] or 0 for y in x)]
        return r

    def week(self, key):
        with self.lock:
            h = self.db.execute("select h, peak, avg from hours where key = ? and h >= ? order by h", (key, midnight(DAYS - 1))).fetchall()
        return {"start": midnight(DAYS - 1), "h": [[a, round(b, 2), round(c, 3)] for a, b, c in h]}

    def disk(self, t, free, total=None):
        """Keeps the free space of each day. -> [(epoch, GB free)] over the last 8 days, for disks of the same total size."""
        with self.lock:
            self.db.execute("insert or replace into disk(day, t, free, total) values(?,?,?,?)", (day_of(t), int(t), round(free, 2), total and round(total)))
            self.db.execute("delete from disk where day < ?", (day_of(midnight(KEEP)),))
            self.db.commit()
            return self.db.execute("select t, free from disk where t >= ? and total is ? order by t", (t - 8 * 86400, total and round(total))).fetchall()

    # ---- alerts: opened when seen, closed when gone

    def alerts(self, t, now):
        """now: [{key, s, t}] open at this minute."""
        with self.lock:
            known = {k: s for k, s in self.db.execute("select key, start from alerts where stop is null")}
            seen = {a["key"]: a for a in now}
            for k, a in seen.items():
                if k not in known:
                    self.db.execute("insert or ignore into alerts values(?,?,null,?,?)", (k, int(t), a["s"], a["t"]))
            for k, start in known.items():
                if k not in seen:
                    self.db.execute("update alerts set stop = ? where key = ? and start = ?", (int(t), k, start))
            self.db.commit()
            return {k: s for k, s in self.db.execute("select key, start from alerts where stop is null")}

    def past_alerts(self, a, z):
        with self.lock:
            return [list(r) for r in self.db.execute("select start, stop, tone, title from alerts where start < ? and (stop is null or stop > ?) order by start desc limit 60", (z, a))]

    # ---- runs of the tasks

    def run(self, key, start, stop, ko):
        """stop None: only the moment of the run is known."""
        with self.lock:
            if self.db.execute("insert or ignore into runs values(?,?,?,?)", (key, int(start), None if stop is None else int(stop), ko)).rowcount == 1:
                longest = None if stop is None else int(stop - start)
                self.db.execute("insert into days values(?,?,1,?,?) on conflict(key, day) do update set n = n + 1, longest = max(coalesce(longest, excluded.longest), coalesce(excluded.longest, longest)), ko = ko + excluded.ko",
                                (key, day_of(start), longest, ko))
                self.db.commit()

    def month(self, key):
        """Last 30 days of a task: [day, runs, longest run in seconds or None, failures]. A day without a run is None, None, None."""
        with self.lock:
            r = {d: [n, l, ko] for d, n, l, ko in self.db.execute("select day, n, longest, ko from days where key = ? and day >= ?", (key, day_of(midnight(29))))}
        return {"days": [[d, *r.get(d, [None, None, None])] for d in (day_of(midnight(29 - i) + 43200) for i in range(30))]}

    def agenda(self, back, tasks):
        """One night: CPU of the machine minute by minute, and which task was running. tasks: {key: last run or ''}."""
        here = datetime.datetime.now()
        evening = (here if here.hour >= NIGHT[0] else here - datetime.timedelta(days=1)).replace(hour=NIGHT[0], minute=0, second=0, microsecond=0)
        t0 = (evening - datetime.timedelta(days=back)).timestamp()
        end, now = t0 + NIGHT[1] * 3600, time.time()
        x = collections.defaultdict(list)
        with self.lock:
            for key, a, z, ko in self.db.execute("select key, start, stop, ko from runs where start >= ? and start < ? and (start >= ? or stop > ?)", (t0 - 86400, end, t0, t0)):
                x[key].append([a, z, ko])
            cpu = self.db.execute("select t, cpu from minutes where t >= ? and t < ? order by t", (t0, end)).fetchall()
        for key, last in tasks.items():
            t = epoch(last) if key not in x else None
            if t and t0 <= t < end:
                x[key].append([t, None, 0])
        rows, often = [], []
        for key, p in x.items():
            if key not in tasks:
                continue
            p = [[round((a - t0) / 60, 1), None if z is None else round(max(0, z - a) / 60, 2), ko] for a, z, ko in sorted(p, key=lambda y: y[0])]
            if len(p) > FREQUENT:
                often.append([key, len(p), max((y[1] for y in p if y[1] is not None), default=None)])
            else:
                rows.append([key, p])
        rows.sort(key=lambda y: (y[1][0][0], y[0]))
        often.sort(key=lambda y: -y[1])
        return {"t0": int(t0), "minutes": NIGHT[1] * 60, "now": round((now - t0) / 60) if now < end else None, "cpu": [[round((t - t0) / 60), c] for t, c in cpu], "rows": rows, "often": often}

    # ---- replay

    def overview(self, cores):
        """What the home page and the replay need before opening a day."""
        with self.lock:
            rows = self.db.execute("select t, cpu from minutes order by t").fetchall()
            last = self.db.execute("select t, detail from minutes where t >= ? order by t", (time.time() - 86400,)).fetchall()
        r = {"days": [], "curve": [], "past": [], "proj": {}}
        if not rows:
            return r
        days, five, end = {}, {}, rows[-1][0]
        for t, v in rows:
            d = day_of(t)
            if v >= days.get(d, (-1, 0))[0]:
                days[d] = (v, t)
            if t > end - 86400 and v > five.get(t // 300, (0, -1))[1]:
                five[t // 300] = (t, v)
        r["days"], r["curve"] = [[d, v, t] for d, (v, t) in sorted(days.items())], [list(x) for x in five.values()]
        for a, z, tone, title in self.past_alerts(end - KEEP_MINUTES * 86400, end + 60):
            inside = [x for x in rows if a - 60 <= x[0] <= (z or end)]
            r["past"].append([a, z, tone, title, max(inside, key=lambda x: x[1])[0] if inside else None])
        half = {}
        for t, blob in last:
            s = min(47, max(0, int((t - end + 86400) // 1800)))
            for k, (c, m) in json.loads(zlib.decompress(blob)).items():
                p = half.setdefault(k, [[[] for _ in range(48)] for _ in range(2)])
                p[0][s].append(c / cores)
                p[1][s].append(m)
        r["proj"] = {k: [[round(sum(s) / len(s), 1) if s else None for s in q] for q in v] for k, v in half.items()}
        return r

    def day(self, day, cores, ram, disk):
        """One day to play back. Lists are indexed by minute since midnight, None where nothing was measured."""
        d = datetime.date.fromisoformat(day)
        start = int(time.mktime(d.timetuple()))
        end = int(time.mktime((d + datetime.timedelta(days=1)).timetuple()))
        n, names = (end - start) // 60, {}
        r = {"start": start, "cores": cores, "ram_total": ram, "disk_total": disk, **{k: [None] * n for k in ("cpu", "mem", "free", "p", "m")}}
        with self.lock:
            rows = self.db.execute("select t, cpu, mem, free, detail from minutes where t >= ? and t < ? order by t", (start, end)).fetchall()
        for t, cpu, mem, free, blob in rows:
            i, x = (t - start) // 60, json.loads(zlib.decompress(blob))
            r["cpu"][i], r["mem"][i], r["free"][i] = cpu, mem, free
            r["p"][i], r["m"][i] = ({names.setdefault(k, len(names)): v[q] for k, v in x.items()} for q in (0, 1))
        r["alerts"], r["names"] = self.past_alerts(start, end), list(names)
        for key in ("p", "m"):
            r[key] = [x and [x.get(k, 0) for k in range(len(names))] for x in r[key]]
        return r

    def meta(self, k, v=None):
        with self.lock:
            if v is None:
                return (self.db.execute("select v from meta where k = ?", (k,)).fetchone() or [None])[0]
            self.db.execute("insert or replace into meta values(?,?)", (k, v))
            self.db.commit()

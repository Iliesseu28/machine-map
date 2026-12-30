"""macOS, without administrator rights and without ever triggering a permission window: protected folders are left alone (see sizes.py)."""
import ctypes
import ctypes.util
import glob
import hashlib
import os
import plistlib
import re
import subprocess
import time

from . import climb, runtime, script_of

LIB = ctypes.CDLL(ctypes.util.find_library("System") or "/usr/lib/libSystem.B.dylib")
HOME, UID = os.path.expanduser("~"), os.getuid()
NOT_PARENTS = {"launchd", "loginwindow", "windowserver", ""}


def sh(*cmd, timeout=20):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def sysctl(name):
    v, n = ctypes.c_uint64(), ctypes.c_size_t(8)
    LIB.sysctlbyname(name.encode(), ctypes.byref(v), ctypes.byref(n), None, 0)
    return v.value


def footprint(pid):
    """The memory Activity Monitor shows, for the processes of this user."""
    b = (ctypes.c_uint64 * 40)()
    return b[9] / 1e6 if LIB.proc_pid_rusage(pid, 2, b) == 0 else None      # ri_phys_footprint after 16 bytes of uuid


def diskutil(*what):
    try:
        return plistlib.loads(subprocess.run(["diskutil", *what, "-plist"] if what[0] == "apfs" else ["diskutil", what[0], "-plist", *what[1:]], capture_output=True, timeout=30, check=False).stdout)
    except Exception:                   # an unreadable disk: shown without its model
        return {}


def seconds(t):
    d, _, t = t.rpartition("-")
    n = 0
    for x in t.split(":"):
        n = n * 60 + float(x.replace(",", "."))
    return n + 86400 * int(d or 0)


def calendar(c):
    """StartCalendarInterval -> five cron fields."""
    if isinstance(c, list):
        if not c:
            return ""
        hours = {x.get("Hour") for x in c}
        if len({x.get("Minute", 0) for x in c}) == 1 and None not in hours and not any("Weekday" in x or "Day" in x for x in c):
            return f"{c[0].get('Minute', 0)} {','.join(str(h) for h in sorted(hours))} * * *"
        days = sorted({x["Weekday"] for x in c if "Weekday" in x})
        if len(hours) == 1 and days:
            return f"{c[0].get('Minute', 0)} {c[0].get('Hour', 0)} * * {','.join(map(str, days))}"
        return f"0 {','.join(str(h) for h in sorted(h for h in hours if h is not None)) or '*'} * * *"
    f = lambda k: str(c[k]) if k in c else "*"
    return f"{f('Minute')} {f('Hour')} {f('Day')} {f('Month')} {f('Weekday')}"


class System:
    kind, name = "macos", "macOS"

    def __init__(self):
        self.cores, self.last, self.times, self.cpu, self.procs, self.owner, self.cmds = os.cpu_count() or 1, {}, None, 0, {}, {}, {}
        self.jobs, self.pids, self.counts, self.new_runs, self.programs, self.bundles = {}, {}, {}, [], {}, {}
        self.devices, self.wholes, self.roles = {}, {}, {}
        self.page, self.ram = sysctl("hw.pagesize") or 16384, sysctl("hw.memsize")

    def machine(self):
        LIB.mach_host_self.restype = ctypes.c_uint
        h, n = LIB.mach_host_self(), ctypes.c_uint(4)
        c = (ctypes.c_uint * 4)()
        LIB.host_statistics(h, 3, c, ctypes.byref(n))
        t = (sum(c), c[2])
        if self.times and t[0] > self.times[0]:
            self.cpu = 100 * (1 - (t[1] - self.times[1]) / (t[0] - self.times[0]))
        self.times = t
        v, n = (ctypes.c_uint * 40)(), ctypes.c_uint(38)
        LIB.host_statistics64(h, 4, v, ctypes.byref(n))
        # free, active, inactive, wire (4 x u32), 8 x u64 counters, purgeable, speculative, ... compressor at u32 index 32, internal at 35
        wired, purge, comp, internal = v[3], v[22], v[32], v[35]
        used = (wired + comp + max(0, internal - purge)) * self.page
        s = re.search(r"total = ([\d.,]+)M\s+used = ([\d.,]+)M", sh("sysctl", "-n", "vm.swapusage"))
        dr = [d for d in self.drives() if d["main"]]
        self.wired, self.compressed = wired * self.page / 1e6, comp * self.page / 1e6
        return {"ram": round(used / 1e6), "ram_total": round(self.ram / 1e6), "cpu": round(self.cpu, 1), "cores": self.cores, "swap": round(float(s[2].replace(",", "."))) if s else 0, "swap_total": round(float(s[1].replace(",", "."))) if s else 0,
                "disk": round(sum(d["used"] for d in dr) / 1e9), "disk_total": round(sum(d["total"] for d in dr) / 1e9), "t": int(time.time())}

    def device(self, dev):
        """What macOS says of one volume: its name, and the physical disk under it."""
        v = diskutil("info", dev)
        if v.get("BusProtocol") == "Disk Image" or set(self.roles.get(v.get("DeviceIdentifier"), [])) - {"Data", "Backup"}:
            return None                 # an installer that was opened, or a part of the system
        part = (v.get("APFSPhysicalStores") or [{}])[0].get("APFSPhysicalStore") or v.get("DeviceIdentifier") or os.path.basename(dev)
        whole = re.match(r"(disk\d+|.*)", part)[1]
        if whole not in self.wholes:
            w = diskutil("info", whole)
            parts = next(iter(diskutil("list", whole).get("AllDisksAndPartitions", [])), {}).get("Partitions", [])
            mark = next((p.get("DiskUUID") or p.get("VolumeUUID") for p in parts if p.get("DiskUUID") or p.get("VolumeUUID")), "")       # always the first one, mounted or not
            hw = re.sub(r" Media$", "", w.get("IORegistryEntryName") or w.get("MediaName") or "").strip()
            self.wholes[whole] = {"disk": hashlib.sha1((f"{hw}|{w.get('TotalSize')}|{mark}" if w else whole).encode()).hexdigest()[:10], "hw": hw,
                                  "kind": "stick" if w.get("RemovableMedia") else "ssd" if w.get("SolidState") else "disk"}
        return self.wholes[whole] | {"label": v.get("VolumeName") or "", "pool": v.get("APFSContainerReference") or dev, "copy": "Backup" in self.roles.get(v.get("DeviceIdentifier"), [])}

    def drives(self):
        r, seen = [], []
        for x in sh("df", "-Pk").splitlines()[1:]:
            m = re.match(r"(/dev/\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+\S+\s+(/.*)$", x)
            if m and int(m[2]) >= 3e5 and (m[5] == "/System/Volumes/Data" or m[5].startswith(("/Volumes/", "/Users/"))) and not m[5].startswith("/Volumes/."):
                seen.append((m[1], int(m[2]) * 1024, int(m[3]) * 1024, int(m[4]) * 1024, m[5]))
        known = {(x[0], x[4]) for x in seen}
        if known != set(self.devices):              # diskutil is slow: asked again only when a disk comes or goes
            self.roles = {v["DeviceIdentifier"]: v.get("Roles") or [] for c in diskutil("apfs", "list").get("Containers", []) for v in c.get("Volumes", [])}
            self.wholes, self.devices = {}, {(d, p): self.device(d) for d, p in sorted(known)}
        for dev, total, used, free, path in seen:
            x, main = self.devices[dev, path], path == "/System/Volumes/Data"
            if x is not None:
                r.append({"path": "/" if main else path, "name": "Macintosh HD" if main else x["label"] or os.path.basename(path), "total": total, "used": total - free if main else used, "free": free, "main": main, "dev": dev} | x)
        return r

    def processes(self):
        r = {}
        for x in sh("ps", "-axo", "pid=,ppid=,rss=,time=,comm=").splitlines():
            f = x.split(None, 4)
            if len(f) == 5:
                pid = int(f[0])
                r[pid] = {"ppid": int(f[1]), "mem": footprint(pid) or int(f[2]) / 1024 * 1.048, "cpu": seconds(f[3]), "path": f[4], "name": os.path.basename(f[4]).lstrip("-")}
        return r

    def belongs(self, pid):
        p = self.procs[pid]
        if pid in self.pids:
            return self.pids[pid]
        path = p["path"]
        m = re.match(r"(/.*?\.app)/", path)
        if m and not path.startswith("/System/Library/"):
            return self.bundles.get(m[1], "a:" + m[1].lower())
        if runtime(p["name"]) or p["name"].lower().startswith("python"):
            q = pid
            for _ in range(20):         # a job of launchd names everything it starts
                if q in self.pids:
                    return self.pids[q]
                q = self.procs.get(q, {}).get("ppid", 0)
                if q <= 1:
                    break
            q = climb(pid, self.procs, lambda n: runtime(n) or n.lower().startswith("python"), NOT_PARENTS)
            if q and q != pid:
                return self.belongs(q)
            top = pid
            for _ in range(20):
                par = self.procs.get(self.procs[top]["ppid"])
                if not par or not (runtime(par["name"]) or par["name"].lower().startswith("python")):
                    break
                top = self.procs[top]["ppid"]
            for x in dict.fromkeys((top, pid)):
                if x not in self.cmds:
                    self.cmds[x] = [time.time(), sh("ps", "-o", "command=", "-p", str(x)).split()]
                s = script_of(self.cmds[x][1])
                if s and time.time() - self.cmds[x][0] > 90:
                    i = "r:" + s
                    self.programs[i] = {"id": i, "g": "program", "n": os.path.basename(s.replace("-m ", "")), "tech": " ".join(self.cmds[x][1])[:300], "path": s, "s": "on", "own": True, "seen": time.time(), "look": p["name"]}
                    return i
        if path.startswith(("/System/", "/usr/libexec/", "/usr/sbin/", "/sbin/", "/usr/bin/", "/bin/", "/Library/Apple/")) or not path.startswith("/"):
            return "sys:os"
        q = p["ppid"]
        if q in self.pids:
            return self.pids[q]
        par = self.procs.get(q)
        if par and q > 1 and re.search(r"\.app/", par["path"]):
            return self.belongs(q)
        m = re.match(r"(?:/opt/homebrew|/usr/local)/(?:Cellar|opt)/([^/]+)", os.path.realpath(path) if path.startswith(("/opt/", "/usr/local/")) else path)
        return "a:brew:" + m[1] if m else "a:" + os.path.dirname(path).lower()

    def fast(self):
        m, now, r, last = self.machine(), time.time(), {}, {}
        self.procs = self.processes()
        dt = max(.2, now - self.last.get("t", now - 1))
        for pid, p in self.procs.items():
            i = self.owner.get(pid)
            if i is None or i[1] != p["path"] or not int(now) % 30:
                i = self.owner[pid] = (self.belongs(pid), p["path"])
            if i[0] in self.programs:
                self.programs[i[0]]["seen"] = now
            last[pid] = p["cpu"]
            a, o = r.setdefault(i[0], [0, 0, 0, 0]), self.last.get(pid)
            a[0] += p["mem"]
            if o is not None:
                a[1] += max(0, p["cpu"] - o) / dt
        for d in (self.owner, self.cmds):
            for k in [k for k in d if k not in last]:
                del d[k]
        for i in [i for i, x in self.programs.items() if now - x["seen"] > 45]:
            del self.programs[i]
        self.last = last | {"t": now}
        total = sum(x[0] for x in r.values())
        if total > m["ram"]:                    # part of it is compressed: everybody is reduced by the same share, so that it adds up
            q = max(1, m["ram"] - self.wired) / total
            for x in r.values():
                x[0] *= q
            total *= q
        r.setdefault("sys:kernel", [0, 0, 0, 0])[0] += max(0, m["ram"] - total)
        a = r.setdefault("sys:os", [0, 0, 0, 0])
        a[1] += max(0, m["cpu"] / 100 * self.cores - sum(x[1] for x in r.values()))
        return m, r

    def inside(self, i):
        r = {}
        for pid, p in list(self.procs.items()):
            if self.owner.get(pid, ("",))[0] == i:
                x = r.setdefault(p["name"], [0, 0])
                x[0] += p["mem"]
                x[1] += 1
        return sorted(([n + (f" ({c})" if c > 1 else ""), round(m), None] for n, (m, c) in r.items()), key=lambda x: -x[1])

    # ---- inventory

    def launchd(self):
        """{label: (pid, last exit code)}"""
        r = {}
        for x in sh("launchctl", "list").splitlines()[1:]:
            f = x.split("\t")
            if len(f) == 3:
                r[f[2]] = (int(f[0]) if f[0].isdigit() else 0, int(f[1]) if re.fullmatch(r"-?\d+", f[1]) else 0)
        return r

    @staticmethod
    def bundle(path):
        try:
            with open(path + "/Contents/Info.plist", "rb") as f:
                return plistlib.load(f)
        except Exception:       # a damaged bundle must not hide the others
            return {}

    def inventory(self):
        items, bundles = {}, {}
        for d, own in (("/Applications", 0), (HOME + "/Applications", 0), ("/System/Applications", 1)):
            for p in sorted(glob.glob(d + "/*.app") + glob.glob(d + "/*/*.app")):
                b, i = self.bundle(p), "a:" + p.lower()
                n = b.get("CFBundleDisplayName") or b.get("CFBundleName") or os.path.basename(p)[:-4]
                items[i] = {"id": i, "g": "app", "n": n, "s": "off", "tech": b.get("CFBundleIdentifier") or "", "path": p, "look": f"{n} {b.get('CFBundleIdentifier') or ''}", "app": "os" if own else "", "icon_from": b.get("CFBundleIconFile") or "AppIcon"}
                bundles[p] = i
        self.bundles, now, self.jobs = bundles, self.launchd(), {}
        for d in (HOME + "/Library/LaunchAgents", "/Library/LaunchAgents", "/Library/LaunchDaemons"):
            for f in sorted(glob.glob(d + "/*.plist")):
                try:
                    with open(f, "rb") as h:
                        b = plistlib.load(h)
                except Exception:       # unreadable without administrator rights: still listed
                    b = {}
                label = b.get("Label") or os.path.basename(f)[:-6]
                args = b.get("ProgramArguments") or [b.get("Program") or ""]
                cron = calendar(b["StartCalendarInterval"]) if b.get("StartCalendarInterval") else f"@every {b['StartInterval']}" if b.get("StartInterval") else ""
                keep = b.get("KeepAlive")
                exe = str(args[0])
                app = next((bundles[p] for p in bundles if any(str(a).startswith(p + "/") for a in args)), "")
                script = script_of([str(a) for a in args]) if runtime(os.path.basename(exe)) else ""
                own = d.startswith(HOME) and not app and not re.match(r"com\.(google|adobe|microsoft|apple|docker|spotify|valve)|homebrew\.", label)
                i = ("t:" if cron else "s:") + label
                items[i] = {"id": i, "g": "task" if cron else "service", "n": label.split(".", 2)[-1] if label.count(".") > 1 else label, "tech": label, "path": f, "cmd": " ".join(map(str, args))[:300], "cron": cron or ("@login" if b.get("RunAtLoad") and not keep else ""), "look": f"{label} {exe} {script}",
                            "own": own, "app": app, "keep": bool(keep), "daemon": "Daemons" in d, "disabled": bool(b.get("Disabled"))}
                self.jobs[label] = i
                items[i]["s"], items[i]["say"] = self.job_state(items[i], now)
        for x in sh("crontab", "-l").splitlines():
            m = re.match(r"(@\w+\s+|[\d*][\d*/,-]*\s+(?:[\w*/,-]+\s+){4})(.+)", x.strip())
            if m:
                from .linux import cron_name
                n = cron_name(m[2])
                items["t:cron:" + n] = {"id": "t:cron:" + n, "g": "task", "n": re.sub(r"\.\w+$", "", n), "tech": n, "cmd": m[2][:300], "s": "on", "cron": m[1].strip(), "look": m[2], "own": True}
        for d in ("/opt/homebrew/Cellar", "/usr/local/Cellar"):
            if os.path.isdir(d):
                n = sorted(os.listdir(d))
                items["a:" + d.lower()] = {"id": "a:" + d.lower(), "g": "app", "n": "Homebrew", "s": "off", "tech": d, "path": d, "look": "homebrew", "holds": f"{len(n)}: " + ", ".join(n[:14]), "count": len(n)}
        items["sys:os"] = {"id": "sys:os", "g": "system", "n": "macOS", "s": "on", "app": "os", "look": "macos apple"}
        items["sys:kernel"] = {"id": "sys:kernel", "g": "system", "n": "Kernel and graphics memory", "s": "on", "app": "os"}
        volumes = self.drives()
        for d in volumes:
            if not d["main"] and d["disk"] in {x["disk"] for x in volumes if x["main"]}:        # the other disks have their own map: see disks.py
                items["v:" + d["name"]] = {"id": "v:" + d["name"], "g": "folder", "n": d["name"], "s": "on", "app": "drives", "holds_size": (d["used"], d["total"])}
        self.pids = {pid: self.jobs[k] for k, (pid, _) in now.items() if pid and k in self.jobs}
        return list(items.values())

    def job_state(self, x, now):
        if x["disabled"]:
            return "off", ""
        if x["tech"] not in now:                        # system daemons are not listed without administrator rights
            return ("quiet", "") if x["daemon"] else ("off", "")
        pid, code = now[x["tech"]]
        if pid:
            return ("busy" if x["g"] == "task" else "on"), ""
        if code not in (0, -15, -9, 143, 137):
            return "warn", ("last run ended with code {0}", code)
        return ("ko", ("should be running, stopped with code {0}", code)) if x["keep"] and code else ("on", "")

    def states(self, items):
        now, r, run = self.launchd(), {}, {x[0] for x in self.owner.values()}
        self.pids = {pid: self.jobs[k] for k, (pid, _) in now.items() if pid and k in self.jobs}
        for i, x in items.items():
            if i.startswith(("s:", "t:")) and x["tech"] in self.jobs:
                s, say = self.job_state(x, now)
                if x["daemon"] and s == "quiet" and i in run:
                    s = "on"
            elif x["g"] == "app":
                s, say = ("on" if i in run else "off"), ""
            else:
                continue
            if (s, say) != (x["s"], x.get("say", "")):
                r[i] = {"s": s, "say": say}
        for i in run:
            if i not in items and i.startswith("a:"):
                p = next((os.path.dirname(q["path"]) for k, q in self.procs.items() if self.owner.get(k, ("",))[0] == i), i[2:])
                m = re.match(r"(/.*?\.app)", p)
                r[i] = {"id": i, "g": "app", "n": os.path.basename(m[1])[:-4] if m else i[7:] if i.startswith("a:brew:") else os.path.basename(p), "s": "on", "tech": p, "path": m[1] if m else p, "look": p}
        return r

    def runs(self):
        """launchd counts the runs of each job: one more than last time means that it ran since."""
        r, now = [], time.time()
        for label, i in self.jobs.items():
            if not i.startswith("t:"):
                continue
            t = sh("launchctl", "print", f"gui/{UID}/{label}", timeout=5)
            m, c = re.search(r"^\s*runs = (\d+)", t, re.M), re.search(r"last exit code = (\d+)", t)
            if not m:
                continue
            n, old = int(m[1]), self.counts.get(i)
            if old is not None and n > old[0]:
                running = "state = running" in t
                r.append((i, now - 30, None if not running else None, int(bool(c and int(c[1]) and not running))))
            self.counts[i] = (n, now)
        return r

    def twice(self):
        """macOS shows the same folders at two places: /Users is also /System/Volumes/Data/Users. When the walk of / goes through these doors ("firmlinks"), the second place is left out."""
        data = "/System/Volumes/Data"
        try:
            with open("/usr/share/firmlinks", encoding="utf8") as f:
                doors = [x.rstrip("\n").split("\t") for x in f if "\t" in x]
        except OSError:
            doors = [["/" + x, x] for x in ("Applications", "Library", "Users", "Volumes", "cores", "opt", "private", "usr/local")]
        r, root = [], os.stat("/").st_dev
        for here, there in doors:
            try:
                a, b = os.stat(here), os.stat(f"{data}/{there}")
            except OSError:
                continue
            if a.st_dev == root and a.st_ino == b.st_ino:
                r.append(f"{data}/{there}")
        return r

    def places(self):
        r = {f: "os" for f in ("/System", "/usr", "/private", "/Library", "/private/var/vm", "/System/Volumes/Preboot", "/cores")}
        for f in ("Developer", "Projects", "Movies", "Library/Developer", "Library/Caches", "Library/Application Support", ".cache", ".docker", ".ollama", ".npm", ".gradle", "go"):
            r[os.path.join(HOME, f)] = "files"
        r.update(self.bundles)
        return r

    def root_files(self):
        return {}

"""Linux with systemd. Everything is measured through control groups, so what is shown adds up to the whole machine.

Works without root; root adds the size of protected folders, everybody's cron tables and the exact runs of cron tasks."""
import contextlib
import glob
import hashlib
import json
import os
import re
import subprocess
import time

from .. import schedule as sch

CG = "/sys/fs/cgroup"
CRON_DISTRO = {"e2scrub_all", "staticroute", "sysstat", "popularity-contest", "anacron", "0hourly", "raid-check", "mdadm", "certbot-distro"}
CONTAINER = re.compile(r"(?:docker-|cri-containerd-|libpod-|/docker/)([0-9a-f]{64})")


def read(path):
    try:
        with open(path, encoding="utf8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def sh(*cmd, timeout=20, input=None):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, input=input, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def cron_lines(text, with_user):
    r = []
    for x in text.splitlines():
        m = re.match(r"(@\w+\s+|[\d*][\d*/,-]*\s+(?:[\w*/,-]+\s+){4})(.+)", x.strip())
        if m:
            cmd = m[2].split(None, 1)
            r.append((m[1].strip(), cmd[1] if with_user and len(cmd) > 1 else m[2]))
    return r


def cron_name(cmd):
    """What names a cron line: the last script it runs, or its first word."""
    cmd = re.split(r"\s*(?:>>|>|\s#\s)", cmd)[0]
    s = re.findall(r"[\w./~$-]+\.(?:py|sh|js|mjs|php|rb|pl)\b", cmd)
    if s:
        return os.path.basename(s[-1])
    words = [x for x in re.split(r"\s+|&&|;|\|", cmd) if x and "=" not in x and x not in ("cd", "nice", "flock", "-n", "root", "test", "[", "command", "-v", "sudo")]
    return os.path.basename(words[0]) if words else cmd[:40]


class System:
    kind, name = "linux", "Linux"

    def __init__(self):
        self.cores = os.cpu_count() or 1
        self.last, self.times, self.cpu, self.timed, self.devices = {}, None, 0, {}, {}
        self.commands, self.cursor, self.open, self.jobs = {}, None, {}, []
        self.root = hasattr(os, "geteuid") and os.geteuid() == 0
        rel = read("/etc/os-release")
        self.name = (re.search(r'^NAME="?([^"\n]+)', rel, re.M) or [0, "Linux"])[1]
        self.v2 = os.path.exists(CG + "/cgroup.controllers") and bool(glob.glob(CG + "/system.slice"))

    def machine(self):
        m = {k: int(v.split()[0]) for k, v in (x.split(":", 1) for x in read("/proc/meminfo").splitlines() if ":" in x)}
        c = [int(x) for x in read("/proc/stat").split("\n", 1)[0].split()[1:9]]
        t = (sum(c), c[3] + c[4])
        if self.times and t[0] > self.times[0]:
            self.cpu = 100 * (1 - (t[1] - self.times[1]) / (t[0] - self.times[0]))
        self.times = t
        dr = [d for d in self.drives() if d["main"]]
        k = 1.024e-3
        return {"ram": round((m["MemTotal"] - m["MemAvailable"]) * k), "ram_total": round(m["MemTotal"] * k), "cpu": round(self.cpu, 1), "cores": self.cores, "swap": round((m["SwapTotal"] - m["SwapFree"]) * k),
                "swap_total": round(m["SwapTotal"] * k), "disk": round(sum(d["used"] for d in dr) / 1e9), "disk_total": round(sum(d["total"] for d in dr) / 1e9), "t": int(time.time())}

    @staticmethod
    def file_behind(dev):
        """An encrypted or virtual disk can live in one big file of another disk: its path, or ''."""
        todo = [os.path.basename(os.path.realpath(dev))]
        while todo:
            n = todo.pop()
            f = read(f"/sys/class/block/{n}/loop/backing_file").strip()
            if f:
                return f
            try:
                todo += os.listdir(f"/sys/class/block/{n}/slaves")
            except OSError:
                pass
        return ""

    def device(self, dev, path="/"):
        """The physical disk behind a partition, an encrypted volume... -> {"disk", "kind", "hw", "label"}"""
        n = os.path.basename(os.path.realpath(dev))
        if n in self.devices:
            return self.devices[n]
        key = n
        if not os.path.exists("/sys/class/block/" + n):         # "/dev/root", said by some systems for the disk they started on
            with contextlib.suppress(OSError):
                s = os.stat(path).st_dev
                n = os.path.basename(os.path.realpath(f"/sys/dev/block/{os.major(s)}:{os.minor(s)}"))
        up = n
        for _ in range(8):
            base = f"/sys/class/block/{up}"
            below = sorted(os.listdir(base + "/slaves")) if os.path.isdir(base + "/slaves") else []
            if below:
                up = below[0]
            elif os.path.exists(base + "/partition"):
                up = os.path.basename(os.path.dirname(os.path.realpath(base)))
            else:
                break
        at = f"/sys/class/block/{up}"
        if not os.path.isdir(at):
            return {}
        x = lambda f: read(f"{at}/{f}").strip()
        usb = "/usb" in os.path.realpath(at)
        kind = "stick" if x("removable") == "1" or up.startswith("mmcblk") and x("device/type") == "SD" else "disk" if x("queue/rotational") == "1" else "ssd"
        hw = " ".join(y for y in (x("device/vendor"), x("device/model")) if y and y not in ("ATA", "0x1af4"))
        serial = x("device/serial") or x("device/wwid") or x("wwid") or x("device/vpd_pg80")
        label = next((l.replace("\\x20", " ") for l in (os.listdir("/dev/disk/by-label") if os.path.isdir("/dev/disk/by-label") else []) if os.path.basename(os.path.realpath("/dev/disk/by-label/" + l)) == n), "")
        r = self.devices[key] = {"disk": hashlib.sha1(f"{hw}|{serial or up}".encode("utf8", "replace")).hexdigest()[:10], "kind": kind, "hw": hw, "outside": usb, "label": label}
        return r

    def drives(self):
        r, seen = [], set()
        for x in read("/proc/self/mounts").splitlines():
            dev, path, fs = x.split()[:3]
            path = path.replace("\\040", " ")
            if not (dev.startswith("/dev/") or fs in ("zfs", "btrfs")) or "/loop" in dev or fs in ("squashfs", "iso9660") or dev in seen or (path.startswith(("/snap", "/var/lib/docker", "/run/")) and not path.startswith("/run/media/")):
                if not (path == "/" and "/" not in {d["path"] for d in r}):
                    continue
            try:
                s = os.statvfs(path)
            except OSError:
                continue
            seen.add(dev)
            total, free = s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize
            if total > 3e8:
                behind = self.file_behind(dev) if dev.startswith("/dev/") else ""       # counted once, by the disk that holds the file
                x = self.device(dev, path) if dev.startswith("/dev/") else {}
                r.append({"path": path, "name": path, "total": total, "used": total - free, "main": not path.startswith(("/mnt", "/media", "/run/media")) and not behind, "file": behind} | x | {"label": path if path == "/" or not x.get("label") else x["label"]})
        self.devices = {k: v for k, v in self.devices.items() if k in {os.path.basename(os.path.realpath(y)) for y in seen}}
        whole = {d["disk"] for d in r if d["main"] and d.get("disk")}
        for d in r:                     # a partition of the disk of the system stays with it, wherever it is mounted
            d["main"] = d["main"] or (d.get("disk") in whole and not d["file"])
        return r

    # ---- fast

    def groups(self):
        """Every unit and container: [(piece id, folder)]"""
        out = []

        def walk(folder, user):
            try:
                kids = [e for e in os.scandir(folder) if e.is_dir(follow_symlinks=False)]
            except OSError:
                return
            for e in kids:
                n = e.name
                c = CONTAINER.search(e.path + "/")
                if c or re.fullmatch(r"[0-9a-f]{64}", n):
                    out.append(("c:" + (c[1] if c else n)[:12], e.path))
                elif n.startswith("user@") or n.endswith(".slice") or n in ("docker", "system", "user", "kubepods", "buildkit", "actions_job"):
                    walk(e.path, user or n.startswith("user@"))
                elif n.endswith(".scope") or n == "init.scope":
                    m = re.match(r"(?:app-(?:gnome|flatpak|dbus|org\.\w+)-|snap\.)(.+?)[-.](?:\d+|[0-9a-f-]{30,})\.scope", n)
                    out.append(("sys:os" if n == "init.scope" else "a:" + m[1].replace("\\x2d", "-").lower() if m else "sys:sessions", e.path))
                elif "." in n:
                    out.append((("u:" if user else "s:") + re.sub(r"@.*\.service$", "@.service", n) if n.startswith("app-") else ("u:" if user else "s:") + n, e.path))
        walk(CG, False)
        return out

    def fast(self):
        m, now, r, last = self.machine(), time.time(), {}, {}
        dt = max(.2, now - self.last.get("t", now - 1))
        if self.v2:
            for i, d in self.groups():
                try:
                    cur = int(read(d + "/memory.current") or 0)
                except ValueError:
                    cur = 0
                s = re.search(r"^inactive_file (\d+)", read(d + "/memory.stat"), re.M)
                u = re.search(r"usage_usec (\d+)", read(d + "/cpu.stat"))
                io = read(d + "/io.stat")
                v = (int(u[1]) / 1e6 if u else 0, sum(map(int, re.findall(r"rbytes=(\d+)", io))) / 1e6, sum(map(int, re.findall(r"wbytes=(\d+)", io))) / 1e6)
                self.add(r, last, i, d, max(0, cur - int(s[1] if s else 0)) / 1e6, v, dt)
        else:
            for pid, p in self.processes().items():
                self.add(r, last, p["piece"], pid, p["mem"], (p["cpu"], 0, 0), dt)
        self.last = last | {"t": now}
        rest, cpu = m["ram"] - sum(x[0] for x in r.values()), m["cpu"] / 100 * self.cores - sum(x[1] for x in r.values())
        a = r.setdefault("sys:os", [0, 0, 0, 0])       # the kernel, and what lived less than a measure
        a[0], a[1] = a[0] + max(0, rest), a[1] + max(0, cpu)
        return m, r

    def add(self, r, last, i, key, mem, v, dt):
        o, a = self.last.get(key), r.setdefault(i, [0, 0, 0, 0])
        last[key] = v
        a[0] += mem
        if o:
            a[1] += max(0, v[0] - o[0]) / dt
            a[2] += max(0, v[1] - o[1])
            a[3] += max(0, v[2] - o[2])

    def processes(self):
        r, tick, page = {}, os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
        for pid in filter(str.isdigit, os.listdir("/proc")):
            s = read(f"/proc/{pid}/stat")
            if not s:
                continue
            name, f = s[s.index("(") + 1:s.rindex(")")], s[s.rindex(")") + 2:].split()
            cg = read(f"/proc/{pid}/cgroup")
            c, u = CONTAINER.search(cg), re.search(r"/([^/\n]+\.service)", cg)
            r[pid] = {"name": name, "cpu": (int(f[11]) + int(f[12])) / tick, "mem": max(0, int(f[21]) * page / 1e6), "piece": "c:" + c[1][:12] if c else "s:" + u[1] if u else "sys:os" if f[1] in ("0", "2") else "sys:sessions"}
        return r

    def inside(self, i):
        folders = [d for k, d in self.groups() if k == i] if self.v2 else []
        pids = set()
        for d in folders:
            for f in [d, *glob.glob(d + "/**/", recursive=True)]:
                pids |= set(read(os.path.join(f, "cgroup.procs")).split())
        r = {}
        for pid, p in self.processes().items():
            if pid in pids or (not self.v2 and p["piece"] == i):
                w = read(f"/proc/{pid}/cmdline").split("\0")
                from . import runtime, script_of
                n = os.path.basename(script_of(w)) if runtime(p["name"]) and script_of(w) else p["name"]
                x = r.setdefault(n, [0, 0])
                x[0] += p["mem"]
                x[1] += 1
        return sorted(([n + (f" ({c})" if c > 1 else ""), round(m), None] for n, (m, c) in r.items()), key=lambda x: -x[1])

    # ---- inventory

    def show(self, user, *patterns):
        out, r = sh("systemctl", *(["--user"] if user else []), "show", *patterns, "--all", "-p", "Id,Description,LoadState,ActiveState,SubState,Result,FragmentPath,NRestarts,ActiveEnterTimestamp,UnitFileState,ExecStart,TimersCalendar,TimersMonotonic,Unit,LastTriggerUSec,TriggeredBy,Type", timeout=40), {}
        for b in out.split("\n\n"):
            x = dict(y.split("=", 1) for y in b.splitlines() if "=" in y)
            if x.get("Id") and x.get("LoadState") in ("loaded", None, "masked"):
                r[x["Id"]] = x
        return r

    @staticmethod
    def when(text):
        """'Tue 2026-12-29 03:10:02 CET' -> epoch"""
        m = re.search(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)", text or "")
        return time.mktime(time.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H:%M:%S")) if m else None

    def units(self, user):
        pre, items = "u:" if user else "s:", {}
        files = {x.split()[0]: x.split()[1] for x in sh("systemctl", *(["--user"] if user else []), "list-unit-files", "--type=service,timer", "--no-legend", "--plain", "--no-pager").splitlines() if len(x.split()) > 1}
        x_all = self.show(user, "*.service", "*.timer")
        sleeping = [f for f in files if f not in x_all and "@." not in f and files[f] not in ("alias", "generated", "transient")]
        for k in range(0, len(sleeping), 80):
            x_all.update(self.show(user, *sleeping[k:k + 80]))
        idle, timed = [], {}
        for n, x in x_all.items():
            if n.endswith(".timer"):
                timed[x.get("Unit") or n[:-6] + ".service"] = n
        for n, x in x_all.items():
            if not n.endswith(".service"):
                continue
            path, st, state = x.get("FragmentPath") or "", x.get("ActiveState"), x.get("UnitFileState") or files.get(n, "")
            own = path.startswith(("/etc/systemd/", "/run/systemd/", os.path.expanduser("~/.config/systemd/"))) and not os.path.islink(path)
            if n in timed or x.get("LoadState") == "masked":
                continue
            if st == "inactive" and state not in ("enabled", "disabled", "enabled-runtime") and not own:
                idle.append(n)
                continue
            done = st == "inactive" and state.startswith("enabled")         # started at boot, did its work, ended well
            s = {"active": "on", "failed": "ko", "activating": "busy", "deactivating": "busy"}.get(st, "off")
            exe = (re.search(r"path=(\S+)", x.get("ExecStart") or "") or [0, ""])[1]
            if done or (st == "active" and x.get("SubState") == "exited"):
                s = "on"
            items[pre + n] = {"id": pre + n, "g": "service", "n": x.get("Description") if own and x.get("Description") else n[:-8], "tech": n, "path": path, "r": "" if own else x.get("Description") or "", "s": s,
                              "say": ("stopped on an error ({0})", x.get("Result")) if s == "ko" else "", "since": self.when(x.get("ActiveEnterTimestamp")), "restarts": int(x.get("NRestarts") or 0), "look": f"{n} {exe}", "own": own, "app": "" if own else "os", "cmd": exe}
        for srv, n in timed.items():
            t, x = x_all[n], x_all.get(srv, {})
            own = (t.get("FragmentPath") or "").startswith(("/etc/systemd/", os.path.expanduser("~/.config/systemd/")))
            cal, mono = re.search(r"OnCalendar=([^;}]+)", t.get("TimersCalendar") or ""), re.search(r"On(?:UnitActive|UnitInactive|Active)USec=([^;}]+)", t.get("TimersMonotonic") or "")
            every = sum(float(a) * {"ms": .001, "s": 1, "min": 60, "h": 3600, "d": 86400, "w": 604800}.get(b, 0) for a, b in re.findall(r"([\d.]+)(ms|min|[shdw])", mono[1])) if mono else 0
            s = "ko" if x.get("ActiveState") == "failed" else "busy" if x.get("ActiveState") in ("activating", "active") and x.get("SubState") not in ("exited",) else "on" if t.get("ActiveState") == "active" else "off"
            i, last = "t:" + pre + n, self.when(t.get("LastTriggerUSec"))
            items[i] = {"id": i, "g": "task", "n": (x.get("Description") or t.get("Description") or n[:-6]) if own else n[:-6], "r": "" if own else x.get("Description") or t.get("Description") or "", "tech": n, "path": t.get("FragmentPath"), "s": s,
                        "say": ("last run failed ({0})", x.get("Result")) if s == "ko" else "", "cron": sch.from_calendar(cal[1]) if cal else f"@every {every}" if every else "", "last": last and time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(last)),
                        "look": f"{n} {x.get('ExecStart') or ''}"[:300], "own": own, "app": "" if own else "os"}
            self.timed[srv] = i
        if idle:
            items[pre + "idle"] = {"id": pre + "idle", "g": "system", "n": "Services on demand" + (" (user)" if user else ""), "s": "off", "app": "os", "holds": f"{len(idle)}: " + ", ".join(x[:-8] for x in sorted(idle)[:14]), "count": len(idle)}
        return items

    def cron(self):
        r, src = {}, []
        for f in ["/etc/crontab", *sorted(glob.glob("/etc/cron.d/*"))]:
            src.append((f, cron_lines(read(f), True)))
        tabs = sorted(glob.glob("/var/spool/cron/crontabs/*") + glob.glob("/var/spool/cron/[a-z]*"))
        src += [(f, cron_lines(read(f), False)) for f in tabs if os.path.isfile(f)]
        if not self.root:
            src.append(("crontab -l", cron_lines(sh("crontab", "-l"), False)))
        for f, lines in src:
            distro = f == "/etc/crontab" or os.path.basename(f) in CRON_DISTRO
            for expr, cmd in lines:
                n = cron_name(cmd)
                run = re.search(r"/etc/cron\.(hourly|daily|weekly|monthly)", cmd)
                n = "cron." + run[1] if run else n
                i, k = "t:cron:" + n, 2
                if i in r and r[i]["cmd"] != cmd[:300]:       # same script name elsewhere: the folder tells them apart
                    home = re.search(r"cd\s+(\S+)", cmd) or re.search(r"(/\S+)/" + re.escape(n), cmd)
                    i += "@" + os.path.basename(home[1].rstrip("/")) if home else ""
                while i in r and r[i]["cmd"] != cmd[:300]:
                    i, k = re.sub(r"(:\d+)?$", "", i) + f":{k}", k + 1
                r[i] = {"id": i, "g": "task", "n": re.sub(r"\.\w+$", "", n).replace("-", " ").replace("_", " "), "tech": n, "path": f, "cmd": cmd[:300], "s": "on", "cron": expr, "look": cmd[:300], "own": not distro, "app": "os" if distro else ""}
                self.commands[cmd] = i
        return r

    def inventory(self):
        self.timed = {}
        items = self.units(False)
        if os.environ.get("XDG_RUNTIME_DIR") or not self.root:
            items.update(self.units(True))
        items.update(self.cron())
        seen = set()
        for x in sh("snap", "list").splitlines()[1:]:
            n = x.split()[0]
            seen.add(n)
            items["a:" + n] = {"id": "a:" + n, "g": "app", "n": n, "s": "off", "tech": "snap " + n, "path": "/snap/" + n, "look": n, "app": "os" if re.match(r"core\d*$|bare|snapd|gnome-\d|gtk-common|mesa", n) else ""}
        for x in sh("flatpak", "list", "--app", "--columns=application,name").splitlines():
            a = x.split("\t")
            items["a:" + a[0].lower()] = {"id": "a:" + a[0].lower(), "g": "app", "n": a[-1], "s": "off", "tech": a[0], "look": x}
        for f in glob.glob("/usr/share/applications/*.desktop") + glob.glob(os.path.expanduser("~/.local/share/applications/*.desktop")):
            t = read(f)
            if re.search(r"^(NoDisplay|Hidden)=true", t, re.M):
                continue
            n, e, ic = (re.search(rf"^{k}=(.+)$", t, re.M) for k in ("Name", "Exec", "Icon"))
            b = os.path.basename(f)[:-8].lower()
            if n and "a:" + b not in items and b.split("_")[0] not in seen:
                items["a:" + b] = {"id": "a:" + b, "g": "app", "n": n[1], "s": "off", "tech": b, "path": f, "look": f"{n[1]} {e[1] if e else ''}", "icon_from": ic[1] if ic else "", "app": ""}
        for f, n in (("/opt/*", 1), ("/usr/local/bin/*", 0)):
            pass
        items["sys:os"] = {"id": "sys:os", "g": "system", "n": f"{self.name}, the system itself", "s": "on", "app": "os", "look": self.name}
        items["sys:sessions"] = {"id": "sys:sessions", "g": "system", "n": "Open sessions", "s": "on", "app": "os", "look": "terminal ssh"}
        return list(items.values())

    def states(self, items):
        r = {}
        for user, pre in ((False, "s:"), (True, "u:")):
            if user and not any(i.startswith("u:") for i in items):
                continue
            for x in sh("systemctl", *(["--user"] if user else []), "list-units", "--type=service", "--all", "--no-legend", "--plain", "--no-pager").splitlines():
                f = x.split(None, 4)
                if len(f) < 4:
                    continue
                s = {"active": "on", "failed": "ko", "activating": "busy", "deactivating": "busy", "reloading": "busy"}.get(f[2])
                i = self.timed.get(f[0]) or pre + f[0]
                if i in items and s:
                    if i.startswith("t:"):
                        s = "ko" if f[2] == "failed" else "busy" if f[2] == "activating" or f[3] == "running" else "on" if items[i]["s"] != "off" else "off"
                    if s != items[i]["s"]:
                        r[i] = {"s": s, "say": ("stopped on an error ({0})", "failed") if s == "ko" else ""}
                elif i not in items and f[2] in ("active", "failed", "activating") and not re.search(r"@|^run-|^app-", f[0]):
                    r[i] = {"id": i, "g": "service", "n": f[0][:-8], "r": f[4] if len(f) > 4 else "", "tech": f[0], "s": s or "on", "look": f[0], "app": "os"}
        live = {i for i, _ in self.groups()} if self.v2 else set()
        for i, x in items.items():
            if x["g"] == "app" and x["s"] != ("on" if i in live else "off"):
                r[i] = {"s": "on" if i in live else "off", "say": ""}
        return r

    def runs(self):
        """Exact start and end of crons and timers, read in the journal since the last call."""
        units = {u: i for u, i in self.timed.items()}
        flt = ["SYSLOG_IDENTIFIER=CRON"]
        for u in units:
            flt += ["+", "_PID=1", f"UNIT={u}"]
        since = ["--after-cursor", self.cursor] if self.cursor else ["--since", "-3 days"]
        r = []
        for line in sh("journalctl", "-q", "-o", "json", "--no-pager", "--output-fields=MESSAGE,_AUDIT_SESSION,UNIT,_PID,SYSLOG_IDENTIFIER", *since, *flt, timeout=60).splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            self.cursor = e.get("__CURSOR") or self.cursor
            text, t = e.get("MESSAGE"), int(e["__REALTIME_TIMESTAMP"]) / 1e6
            if not isinstance(text, str):
                continue
            u = e.get("UNIT")
            if u in units:
                if text.startswith("Starting "):
                    self.open[u] = [t, units[u]]
                elif u in self.open and (text.startswith(("Finished ", "Failed to start ")) or "Failed with result" in text):
                    r.append((units[u], self.open.pop(u)[0], t, int("ailed" in text)))
                continue
            s = e.get("_AUDIT_SESSION")
            if not s and " CMD (" in text:          # without audit: the start only
                i = max((c for c in self.commands if c[:60] in text), key=len, default=None)
                if i:
                    r.append((self.commands[i], t, None, 0))
            elif s and "session opened" in text:
                self.open[s] = [t, None]
            elif s in self.open and " CMD (" in text:
                self.open[s][1] = self.commands.get(max((c for c in self.commands if c[:60] in text), key=len, default=None))
            elif s in self.open and "session closed" in text:
                a, i = self.open.pop(s)
                if i:
                    r.append((i, a, t, 0))
        while len(self.open) > 500:
            self.open.pop(next(iter(self.open)))
        return r

    # ---- disk

    def places(self):
        r = {f: "os" for f in ("/usr", "/boot", "/var/log", "/var/cache", "/var/backups", "/snap", "/var/lib/snapd", "/etc", "/swap.img", "/swapfile", "/lib", "/tmp", "/var/tmp", "/lost+found")}
        for h in glob.glob("/home/*") + ["/root"]:
            r[h] = "files"
        for f in glob.glob("/opt/*") + glob.glob("/srv/*") + glob.glob("/var/www/*"):
            r[f] = ""
        return r

    def root_files(self):
        return {"d:" + f: ("Memory kept on disk", os.stat(f).st_blocks * 512) for f in ("/swap.img", "/swapfile") if os.path.exists(f)}

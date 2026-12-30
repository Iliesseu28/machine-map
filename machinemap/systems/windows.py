"""Windows 10 and 11, without administrator rights. Processes and services come from the system calls Task Manager uses."""
import base64
import ctypes
import datetime
import hashlib
import json
import os
import re
import shlex
import struct
import subprocess
import time
import winreg
from ctypes import wintypes as w

from . import RUNTIMES, climb, runtime, script_of

NT, K32, ADV = ctypes.WinDLL("ntdll"), ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)
WINDIR = os.environ.get("SystemRoot", "C:\\Windows").lower() + "\\"
HIDDEN = 0x08000000     # CREATE_NO_WINDOW


class US(ctypes.Structure):
    _fields_ = [("Length", w.USHORT), ("Max", w.USHORT), ("Buffer", ctypes.c_void_p)]


class SPI(ctypes.Structure):
    _fields_ = [("Next", w.ULONG), ("Threads", w.ULONG), ("PrivateWS", ctypes.c_longlong), ("Faults", w.ULONG), ("ThreadsHigh", w.ULONG), ("Cycle", ctypes.c_ulonglong),
                ("Create", ctypes.c_longlong), ("User", ctypes.c_longlong), ("Kernel", ctypes.c_longlong), ("Name", US), ("Prio", w.LONG), ("Pid", ctypes.c_void_p), ("Parent", ctypes.c_void_p),
                ("Handles", w.ULONG), ("Session", w.ULONG), ("Key", ctypes.c_void_p), ("PeakV", ctypes.c_size_t), ("V", ctypes.c_size_t), ("PF", w.ULONG), ("PeakWS", ctypes.c_size_t), ("WS", ctypes.c_size_t),
                ("a", ctypes.c_size_t * 4), ("Pagefile", ctypes.c_size_t), ("PeakPagefile", ctypes.c_size_t), ("Private", ctypes.c_size_t), ("ro", ctypes.c_longlong), ("wo", ctypes.c_longlong),
                ("oo", ctypes.c_longlong), ("rb", ctypes.c_longlong), ("wb", ctypes.c_longlong), ("ob", ctypes.c_longlong)]


class PidPath(ctypes.Structure):
    _fields_ = [("Pid", ctypes.c_void_p), ("Image", US)]


class Mem(ctypes.Structure):
    _fields_ = [("n", w.DWORD), ("load", w.DWORD), ("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("ptotal", ctypes.c_ulonglong), ("pfree", ctypes.c_ulonglong), ("vt", ctypes.c_ulonglong),
                ("vf", ctypes.c_ulonglong), ("x", ctypes.c_ulonglong)]


class Perf(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), *((x, ctypes.c_size_t) for x in ("commit", "limit", "peak", "phys", "avail", "cache", "ktotal", "kpaged", "knon", "page")), ("h", w.DWORD), ("pc", w.DWORD), ("th", w.DWORD)]


class SvcStatus(ctypes.Structure):
    _fields_ = [("name", w.LPWSTR), ("label", w.LPWSTR), ("type", w.DWORD), ("state", w.DWORD), ("accept", w.DWORD), ("exit", w.DWORD), ("spec", w.DWORD), ("check", w.DWORD), ("wait", w.DWORD), ("pid", w.DWORD), ("flags", w.DWORD)]


def drive_letters():
    """'\\Device\\HarddiskVolume3' -> 'C:'"""
    r, b = {}, ctypes.create_unicode_buffer(1024)
    for x in range(26):
        d = chr(65 + x) + ":"
        if K32.QueryDosDeviceW(d, b, 1024):
            r[b.value] = d
    return r


def device(letter):
    """The physical disk behind a letter, without administrator rights -> {"disk": id, "kind": "ssd|disk|stick", "hw": model, "outside": plugged from outside}"""
    K32.CreateFileW.restype = ctypes.c_void_p
    h = K32.CreateFileW("\\\\.\\" + letter, 0, 3, None, 3, 0, None)
    if h in (None, ctypes.c_void_p(-1).value):
        return {}
    try:
        def ask(code, data=b""):
            b, n = ctypes.create_string_buffer(32768), w.DWORD()
            ok = K32.DeviceIoControl(ctypes.c_void_p(h), code, data or None, len(data), b, 32768, ctypes.byref(n), None)
            return b.raw[:n.value] if ok else b""
        number, what, seek = ask(0x2D1080), ask(0x2D1400, bytes(12)), ask(0x2D1400, struct.pack("<III", 7, 0, 0))
        if len(what) < 32:
            return {}
        removable, bus = what[10], struct.unpack_from("<I", what, 28)[0]
        text = lambda at: what[at:what.index(b"\0", at)].decode("ascii", "replace").strip() if 0 < at < len(what) and b"\0" in what[at:] else ""
        maker, model, serial = (text(struct.unpack_from("<I", what, i)[0]) for i in (12, 16, 24))
        hw = " ".join(x for x in (maker.rstrip(", "), model) if x)
        outside = bus in (4, 7, 12, 13)                 # FireWire, USB, SD and MMC cards
        kind = "stick" if removable or bus in (12, 13) else "ssd" if bus == 17 or (len(seek) >= 9 and not seek[8]) else "disk"
        table = ask(0x70050)                            # the mark written on the disk itself: some USB boxes all have the same serial number
        mark = table[8:24].hex() if table[:1] == b"\1" else table[8:12].hex()
        name = f"{hw}|{serial}|{mark}" if mark.strip("0") or serial.strip("0 _.") else f"{hw}|{struct.unpack('<3I', number)[1] if len(number) == 12 else letter}"
        return {"disk": hashlib.sha1(name.encode()).hexdigest()[:10], "kind": kind, "hw": hw, "outside": outside}
    finally:
        K32.CloseHandle(ctypes.c_void_p(h))


def processes():
    size = 1 << 20
    while True:
        buf, need = ctypes.create_string_buffer(size), w.ULONG()
        st = NT.NtQuerySystemInformation(5, buf, size, ctypes.byref(need))
        if st & 0xFFFFFFFF == 0xC0000004:
            size = need.value + (1 << 17)
            continue
        if st:
            raise OSError(f"NtQuerySystemInformation {st & 0xFFFFFFFF:x}")
        break
    r, at = {}, 0
    while True:
        p = SPI.from_buffer(buf, at)
        name = ctypes.wstring_at(p.Name.Buffer, p.Name.Length // 2) if p.Name.Buffer else ""
        r[p.Pid or 0] = {"name": name, "ppid": p.Parent or 0, "mem": p.PrivateWS / 1e6, "cpu": (p.User + p.Kernel) / 1e7, "rd": p.rb / 1e6, "wr": p.wb / 1e6, "born": p.Create / 1e7 - 11644473600}
        if not p.Next:
            return r
        at += p.Next


def path_of(pid, letters):
    b = ctypes.create_unicode_buffer(2048)
    x = PidPath(pid, US(0, 4094, ctypes.cast(b, ctypes.c_void_p)))
    if NT.NtQuerySystemInformation(88, ctypes.byref(x), ctypes.sizeof(x), None):
        return ""
    p = b.value
    for dev, d in letters.items():
        if p.startswith(dev + "\\"):
            return d + p[len(dev):]
    return p


def command_of(pid):
    h = K32.OpenProcess(0x1000, False, pid)
    if not h:
        return []
    try:
        b, need = ctypes.create_string_buffer(65536), w.ULONG()
        if NT.NtQueryInformationProcess(w.HANDLE(h), 60, b, 65536, ctypes.byref(need)):
            return []
        u = US.from_buffer(b)
        text = ctypes.wstring_at(u.Buffer, u.Length // 2) if u.Buffer else ""
        try:
            return [x.strip('"') for x in shlex.split(text, posix=False)]
        except ValueError:
            return text.split()
    finally:
        K32.CloseHandle(w.HANDLE(h))


ADV.OpenSCManagerW.restype = ctypes.c_void_p


def service_states():
    """{service: (state 1 stopped..4 running, pid, exit code)}"""
    m = ADV.OpenSCManagerW(None, None, 4)
    if not m:
        return {}
    try:
        need, count, resume = w.DWORD(), w.DWORD(), w.DWORD()
        ADV.EnumServicesStatusExW(ctypes.c_void_p(m), 0, 0x30, 3, None, 0, ctypes.byref(need), ctypes.byref(count), ctypes.byref(resume), None)
        b = ctypes.create_string_buffer(need.value + 8192)
        resume.value = 0
        if not ADV.EnumServicesStatusExW(ctypes.c_void_p(m), 0, 0x30, 3, b, len(b), ctypes.byref(need), ctypes.byref(count), ctypes.byref(resume), None):
            return {}
        return {x.name: (x.state, x.pid, x.exit) for x in (SvcStatus * count.value).from_buffer(b)}
    finally:
        ADV.CloseServiceHandle(ctypes.c_void_p(m))


# one hidden PowerShell every few minutes: services with their description, scheduled tasks with their last run, store apps
SCRIPT = r"""
$ErrorActionPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8
$sv=@(Get-CimInstance Win32_Service|%{@{n=$_.Name;l=$_.DisplayName;d=$_.Description;p=$_.PathName;m=$_.StartMode}})
$ts=New-Object System.Collections.ArrayList;$c=New-Object -ComObject Schedule.Service;$c.Connect()
function Walk-Folder($f){foreach($t in $f.GetTasks(1)){$d=$t.Definition;$a=@($d.Actions|%{"$($_.Path) $($_.Arguments)"});$g=@($d.Triggers|%{@{t=$_.Type;s=$_.StartBoundary;e=$_.Enabled;i=$_.Repetition.Interval;dd=$_.DaysInterval;dw=$_.DaysOfWeek;dm=$_.DaysOfMonth}})
[void]$ts.Add(@{p=$t.Path;s=$t.State;e=$t.Enabled;l=$t.LastRunTime.ToUniversalTime().ToString('s');r=$t.LastTaskResult;a=$a;g=$g;d=$d.RegistrationInfo.Description;u=$d.RegistrationInfo.Author})};foreach($x in $f.GetFolders(0)){Walk-Folder $x}}
Walk-Folder $c.GetFolder('\')
$ax=@(Get-AppxPackage|?{-not $_.IsFramework -and -not $_.IsResourcePackage}|%{@{n=$_.Name;p=$_.InstallLocation;s=("$($_.SignatureKind)")}})
@{sv=$sv;ts=@($ts);ax=$ax}|ConvertTo-Json -Depth 6 -Compress
"""
VENDORS = {"microsoft", "google", "common files", "nvidia corporation", "adobe", "intel", "amd", "jetbrains", "hp", "dell", "lenovo", "asus", "realtek", "packages", "programs", "apple", "mozilla", "epic games", "electronic arts",
           "ubisoft", "rockstar games", "steam", "logitech", "corsair", "razer", "windowsapps"}
WALK_UP = {"bin", "app", "x64", "x86", "win64", "win32", "current", "application", "program", "resources", "cef", "release", "dist"}
NOT_PARENTS = {"explorer.exe", "svchost.exe", "services.exe", "wininit.exe", "winlogon.exe", "userinit.exe", "taskhostw.exe", "sihost.exe", "runtimebroker.exe", ""}
SPECIAL = {"Memory Compression": ("sys:memory", "Compressed memory"), "Registry": ("sys:os", "Windows"), "System": ("sys:os", "Windows"), "Secure System": ("sys:os", "Windows"), "": ("", "")}


def app_folder(path):
    """The folder that names a program: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe' -> 'C:\\Program Files\\Google\\Chrome'"""
    p = path.split("\\")
    low = [x.lower() for x in p]
    if len(p) < 3:
        return path
    if "windowsapps" in low:
        i = low.index("windowsapps")
        return "\\".join(p[:i + 2])
    for root in (("program files",), ("program files (x86)",), ("programdata",), ("appdata", "local", "programs"), ("appdata", "local"), ("appdata", "roaming"), ("scoop", "apps"), (".local", "share")):
        n = len(root)
        for i in range(1, len(low) - n):
            if tuple(low[i:i + n]) == root:
                j = i + n
                if low[j] in VENDORS and j + 1 < len(p) - 1:
                    j += 1
                return "\\".join(p[:j + 1]) if j < len(p) - 1 else "\\".join(p[:-1])
    j = len(p) - 1
    while j > 2 and (low[j - 1] in WALK_UP or re.fullmatch(r"[\d.]+|app-[\d.]+", low[j - 1])):
        j -= 1
    return "\\".join(p[:j])


def store_name(name, path):
    """'Microsoft.WindowsCalculator' -> 'Windows Calculator'. Numbers, 'Main' or 'Stable' at the end name nothing, and some system apps only have a number: their folder says more."""
    if re.fullmatch(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f-]{20,}", name):
        name = os.path.basename(path).rsplit("_", 1)[0] or name
    x = name.split(".")
    while len(x) > 1 and (len(x[-1]) < 3 or re.fullmatch(r"[\d_]+|main|stable|source|app|desktop|client|core|cbs|x64|x86", x[-1], re.I)):
        x.pop()
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", x[-1])


def squash(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def schedule(triggers):
    """Windows triggers -> five cron fields, '@login', '@reboot', '@every n' or ''. With several triggers, the one that runs the most often."""
    def pace(x):
        return int(x[7:]) if x.startswith("@every") else 1e9 if x[:1] in ("@", "") else 86400 if x.endswith("* * *") else 7 * 86400 if x.split()[2] == "*" else 30 * 86400
    return min((x for x in (one(g) for g in triggers) if x), key=pace, default="")


def one(g):
    t, i = g.get("t"), g.get("i") or ""
    if g.get("e") is False:
        return ""
    if i:
        m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", i)
        if m:
            d, h, mi, s = (int(x or 0) for x in m.groups())
            n = d * 86400 + h * 3600 + mi * 60 + s
            if n:
                return f"@every {n}"
    m = re.search(r"T(\d\d):(\d\d)", g.get("s") or "")
    hm = f"{int(m[2])} {int(m[1])}" if m else "0 0"
    if t == 2:
        return f"{hm} * * *" if (g.get("dd") or 1) == 1 else f"@every {g['dd'] * 86400}"
    if t == 3:
        days = [str(k) for k in range(7) if (g.get("dw") or 0) >> k & 1]
        return f"{hm} * * {'*' if len(days) in (0, 7) else ','.join(days)}"
    if t in (4, 5):
        days = [str(k + 1) for k in range(31) if (g.get("dm") or 0) >> k & 1]
        return f"{hm} {days[0] if days else 1} * *"
    if t == 9:
        return "@login"
    if t == 8:
        return "@reboot"
    return ""


class System:
    kind, name = "windows", "Windows"

    def __init__(self):
        K32.SetErrorMode(1)             # an empty card reader never opens a window
        self.letters, self.cores, self.devices = drive_letters(), os.cpu_count() or 1, {}
        self.paths, self.cmds = {}, {}      # (pid, birth) -> path, words
        self.last, self.times, self.owner, self.services = {}, None, {}, {}
        self.labels, self.dirs, self.names, self.tasks_seen, self.new_runs = {}, {}, {}, {}, []
        self.programs = {}                  # scripts that run on their own: id -> item
        self.procs = {}

    # ---- fast

    def machine(self):
        m = Mem(n=ctypes.sizeof(Mem))
        K32.GlobalMemoryStatusEx(ctypes.byref(m))
        i, k, u = (ctypes.c_ulonglong() for _ in range(3))
        K32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))
        t, cpu = (i.value, k.value + u.value), 0
        if self.times and t[1] > self.times[1]:
            cpu = 100 * (1 - (t[0] - self.times[0]) / (t[1] - self.times[1]))
        self.times = t
        dr = [d for d in self.drives() if d["main"]]
        return {"ram": round((m.total - m.free) / 1e6), "ram_total": round(m.total / 1e6), "cpu": round(max(0, min(100, cpu)), 1), "cores": self.cores, "swap": round(max(0, (m.ptotal - m.pfree) - (m.total - m.free)) / 1e6),
                "swap_total": round((m.ptotal - m.total) / 1e6), "disk": round(sum(d["used"] for d in dr) / 1e9), "disk_total": round(sum(d["total"] for d in dr) / 1e9), "t": int(time.time())}

    def drives(self):
        if time.time() - getattr(self, "drives_at", 0) < 20:
            return self.known_drives
        r, self.letters = [], drive_letters()           # a disk can be plugged in at any time
        for d in sorted(self.letters.values()):
            kind = K32.GetDriveTypeW(d + "\\")
            if kind not in (2, 3):
                continue
            free, total = ctypes.c_ulonglong(), ctypes.c_ulonglong()
            if K32.GetDiskFreeSpaceExW(d + "\\", None, ctypes.byref(total), ctypes.byref(free)) and total.value:
                key = (d, total.value)
                if key not in self.devices:
                    n = ctypes.create_unicode_buffer(260)
                    K32.GetVolumeInformationW(d + "\\", n, 260, None, None, None, None, 0)
                    self.devices[key] = device(d) | {"label": n.value or d}
                x = self.devices[key]
                r.append({"path": d + "\\", "name": d, "total": total.value, "used": total.value - free.value, "main": kind == 3 and not x.get("outside")} | x)
        self.devices = {k: v for k, v in self.devices.items() if k[0] in {x["name"] for x in r}}
        self.known_drives, self.drives_at = r, time.time()
        return r

    def belongs(self, pid):
        """pid -> piece id"""
        p = self.procs[pid]
        if pid in (0, 4) or p["name"] in SPECIAL:
            return SPECIAL.get(p["name"], ("sys:os",))[0] or "sys:os"
        key = (pid, p["born"])
        if key not in self.paths:
            self.paths[key] = path_of(pid, self.letters)
        if pid in self.services:
            return "s:" + self.services[pid]
        if p["name"].lower().startswith("vmmem"):
            return "sys:vm"
        if runtime(p["name"]):
            q = climb(pid, self.procs, runtime, NOT_PARENTS)
            if q is not None and q != pid:
                return self.belongs(q)
            if q is None:
                top = pid                   # the script the first runner of the family executes names the whole family
                for _ in range(20):
                    par = self.procs.get(self.procs[top]["ppid"])
                    if not par or not runtime(par["name"]):
                        break
                    top = self.procs[top]["ppid"]
                for x in dict.fromkeys((top, pid)):
                    k = (x, self.procs[x]["born"])
                    if k not in self.cmds:
                        self.cmds[k] = command_of(x)
                    s = script_of(self.cmds[k])
                    if s:
                        i = "r:" + s.lower()
                        if time.time() - self.procs[x]["born"] > 90:
                            self.programs[i] = {"id": i, "g": "program", "n": os.path.basename(s.replace("-m ", "")), "tech": " ".join(self.cmds[k])[:300], "path": s, "s": "on", "since": self.procs[x]["born"], "own": True, "seen": time.time(), "look": p["name"]}
                            return i
                        break
        path = self.paths[key]
        if not path:
            return "sys:os"
        low = path.lower()
        if low.startswith(WINDIR):
            return "sys:os"
        return self.app_id(path)

    def app_id(self, path):
        low = path.lower()
        best = max((d for d in self.dirs if low.startswith(d + "\\")), key=len, default=None)
        if best:
            return self.dirs[best]
        folder = app_folder(path)
        name = squash(re.sub(r"_\w{13}$", "", os.path.basename(folder)))
        if "\\appdata\\" in low and name in self.names:      # the data folder of an installed app
            return self.names[name]
        i = "a:" + re.sub(r"_[\d.]+_.*$", "", folder.lower())
        self.labels.setdefault(i, folder)
        return i

    def fast(self):
        m, now = self.machine(), time.time()
        self.procs = processes()
        self.services = {}
        for n, (st, pid, _) in self.svc().items():
            if pid and st != 1:
                self.services.setdefault(pid, n)
        r, last = {}, {}
        dt = max(.2, now - self.last.get("t", now - 1))
        for pid, p in self.procs.items():
            if pid == 0:
                continue
            k = (pid, p["born"])
            last[k] = (p["cpu"], p["rd"], p["wr"])
            i = self.owner.get(k)
            if i is None or not int(now) % 30:
                i = self.owner[k] = self.belongs(pid)
            elif i in self.programs:
                self.programs[i]["seen"] = now
            a, o = r.setdefault(i, [0, 0, 0, 0]), self.last.get(k)
            a[0] += p["mem"]
            if o:
                a[1] += (p["cpu"] - o[0]) / dt
                a[2] += p["rd"] - o[1]
                a[3] += p["wr"] - o[2]
        for d in (self.owner, self.paths, self.cmds):
            for k in [k for k in d if k not in last]:
                del d[k]
        self.last = last | {"t": now}
        for i in [i for i, x in self.programs.items() if now - x["seen"] > 45]:
            del self.programs[i]
        rest = m["ram"] - sum(x[0] for x in r.values())     # drivers, kernel and pages shared between programs
        if rest > 0:
            r.setdefault("sys:shared", [0, 0, 0, 0])[0] += rest
        return m, r

    def svc(self):
        if time.time() - getattr(self, "svc_at", 0) > 10:
            self.svc_now, self.svc_at = service_states(), time.time()
        return self.svc_now

    def inside(self, i):
        if i == "sys:shared":
            p = Perf(cb=ctypes.sizeof(Perf))
            K32.K32GetPerformanceInfo(ctypes.byref(p), p.cb)
            return [["Drivers and kernel", round((p.kpaged + p.knon) * p.page / 1e6), None], ["File cache in use", round(p.cache * p.page / 1e6), None]]
        r, dt = {}, 1
        for pid, p in list(self.procs.items()):
            if self.owner.get((pid, p["born"])) == i:
                x = r.setdefault(p["name"].removesuffix(".exe") or "Windows", [0, 0])
                x[0] += p["mem"] * dt
                x[1] += 1
        return sorted(([n + (f" ({c})" if c > 1 else ""), round(m), None] for n, (m, c) in r.items()), key=lambda x: -x[1])

    # ---- inventory

    def installed(self):
        r = {}
        for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                          (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")):
            try:
                k = winreg.OpenKey(hive, key)
            except OSError:
                continue
            for n in range(winreg.QueryInfoKey(k)[0]):
                try:
                    s = winreg.OpenKey(k, winreg.EnumKey(k, n))
                    v = {}
                    for i in range(winreg.QueryInfoKey(s)[1]):
                        a, b, _ = winreg.EnumValue(s, i)
                        v[a] = b
                except OSError:
                    continue
                name = str(v.get("DisplayName") or "").strip()
                if not name or v.get("SystemComponent") == 1 or v.get("ParentKeyName") or re.search(r"^(Update for|Security Update|KB\d)|Update \(KB", name):
                    continue
                d = str(v.get("InstallLocation") or "").strip('" \\')
                web = "--uninstall-app-id" in str(v.get("UninstallString") or "")       # a site installed as an app: it has no folder of its own
                if not web and len(d) < 5:
                    m = re.match(r'"?([A-Za-z]:\\[^"]*?\.(?:exe|ico))', str(v.get("DisplayIcon") or "") or "")
                    d = app_folder(m[1]) if m and WINDIR not in m[1].lower() and "package cache" not in m[1].lower() else ""
                r[name] = {"dir": d, "mb": round((v.get("EstimatedSize") or 0) / 1000), "by": str(v.get("Publisher") or ""), "icon": str(v.get("DisplayIcon") or ""), "web": web, "gone": bool(re.match(r"[A-Za-z]:\\", d)) and not os.path.exists(d)}
        return r

    def startup(self):
        r = []
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for key in (r"Software\Microsoft\Windows\CurrentVersion\Run", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"):
                try:
                    k = winreg.OpenKey(hive, key)
                    r += [(a, os.path.expandvars(str(b))) for a, b, _ in (winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1]))]
                except OSError:
                    pass
        for f in (os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"), os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs\StartUp")):
            if os.path.isdir(f):
                r += [(os.path.splitext(x)[0], os.path.join(f, x)) for x in os.listdir(f) if x != "desktop.ini"]
        return r

    def inventory(self):
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(SCRIPT.encode("utf-16-le")).decode()], capture_output=True, text=True, encoding="utf8", timeout=240, creationflags=HIDDEN | 0x4000, check=False)
        line = next((x for x in out.stdout.splitlines() if x.startswith("{")), None)
        if not line:
            raise OSError("PowerShell inventory: " + (out.stderr or out.stdout)[-200:].strip())
        d, items, dirs = json.loads(line), {}, {}
        inst = self.installed()
        for name, x in inst.items():
            low = x["dir"].lower()
            i = dirs.get(low) if low else None
            if i:
                continue
            i = "a:" + (low or name.lower())
            if low and not low.startswith(WINDIR[:-1]) and low.count("\\") > 1:
                dirs[low] = i
            items[i] = {"id": i, "g": "app", "n": re.sub(r"\s*(\(?(current user|x64|x86|64-bit|32-bit|64 bit|user|machine-wide|fr|en-us|fr-fr)[^)]*\)?|v?\d+(\.\d+)+.*)$", "", re.sub(r" - \w\w-\w\w$", "", name), flags=re.I).strip(" -") or name, "s": "off", "tech": name, "path": x["dir"], "by": x["by"], "mb": x["mb"], "look": name, "icon_from": x["icon"], "r": "A web site installed as an app." if x["web"] else "Its folder is gone, probably a leftover." if x["gone"] else ""}
        for x in d.get("ax") or []:
            p = x.get("p") or ""
            i = "a:" + re.sub(r"_[\d.]+_.*$", "", p.lower()) if p else "a:" + x["n"].lower()
            system = x.get("s") == "System" or p.lower().startswith(WINDIR)
            items.setdefault(i, {"id": i, "g": "app", "n": store_name(x["n"], p), "s": "off", "tech": x["n"], "path": p, "look": x["n"].replace(".", " "), "app": "os" if system else "", "store": True})
            if p and not system:
                dirs[p.lower()] = i
        self.dirs = dirs
        self.names = {squash(x[k]): i for i, x in items.items() for k in ("tech", "n") if x.get("app") != "os"}
        st = self.svc()
        for x in d.get("sv") or []:
            n, path = x["n"], os.path.expandvars((x.get("p") or "").strip())
            exe = (re.match(r'"([^"]+)"|(.+?\.(?:exe|sys))', path, re.I) or [""])[0].strip('"')
            i, s = "s:" + n, st.get(n, (1, 0, 0))
            base = re.sub(r"_[0-9a-f]{4,8}$", "", n)
            mine = not exe.lower().startswith(WINDIR) and bool(exe)
            items[i] = {"id": i, "g": "service", "n": (x.get("l") or n).removesuffix("_" + n.rsplit("_", 1)[-1]), "tech": n, "path": exe, "r": x.get("d") or "", "look": f"{base} {exe}", "app": self.app_id(exe) if mine else "os", "auto": x.get("m") == "Auto", "mode": x.get("m")}
            items[i]["s"], items[i]["say"] = self.svc_state(items[i], s)
        seen = {}
        for x in d.get("ts") or []:
            i, ms = "t:" + x["p"].lower(), x["p"].lower().startswith("\\microsoft\\")
            act = (x.get("a") or [""])[0].strip()
            exe = (re.match(r'"([^"]+)"|(\S+)', os.path.expandvars(act)) or [""])[0].strip('"')
            last = x["l"] + "Z" if x.get("l", "").startswith("20") else ""
            code = (x.get("r") or 0) & 0xFFFFFFFF
            bad = code not in (0, 0x41300, 0x41301, 0x41302, 0x41303, 0x41304, 0x41305, 0x41306, 0x41325, 0x8004131F, 0x800710E0, 0xC000013A, 0x40010004) and last
            s = "off" if not x.get("e") else "busy" if x.get("s") == 4 else "warn" if bad and not ms else "on"
            own = not ms and exe.lower().split("\\")[-1].removesuffix(".exe") in RUNTIMES | {"wscript", "cscript"}
            items[i] = {"id": i, "g": "task", "n": x["p"].split("\\")[-1], "tech": x["p"], "path": exe, "r": x.get("d") or "", "s": s, "say": ("last run ended with code {0}", hex(code)) if s == "warn" else "", "cron": schedule(x.get("g") or []), "last": last,
                        "look": x["p"] + " " + act, "app": "os" if ms else self.app_id(exe) if re.match(r"[a-z]:\\", exe, re.I) and not exe.lower().startswith(WINDIR) and not own else "", "own": own, "cmd": act[:300]}
            if last:
                seen[i] = (last, bool(bad))
        for i, (last, bad) in seen.items():
            if self.tasks_seen and self.tasks_seen.get(i, ("",))[0] != last:
                self.new_runs.append((i, datetime.datetime.fromisoformat(last.replace("Z", "+00:00")).timestamp(), None, int(bad)))
        self.tasks_seen = seen
        for name, cmd in self.startup():
            exe = (re.match(r'"([^"]+)"|(.+?\.(?:exe|vbs|bat|cmd|ps1|lnk))', cmd, re.I) or [cmd])[0].strip('"')
            i = "t:startup:" + name.lower()
            gone = bool(re.match(r"[A-Za-z]:\\", exe)) and not os.path.exists(exe)
            items[i] = {"id": i, "g": "task", "n": name, "tech": cmd[:200], "path": exe, "s": "off" if gone else "on", "say": "its program is gone, probably a leftover" if gone else "", "cron": "@login", "look": f"{name} {exe}", "app": self.app_id(exe) if exe.lower().endswith(".exe") and not exe.lower().startswith(WINDIR) else "", "own": not exe.lower().endswith(".exe")}
        items.update(self.wsl())
        items["sys:os"] = {"id": "sys:os", "g": "system", "n": "Windows", "s": "on", "app": "os", "look": "windows", "tech": "C:\\Windows"}
        items["sys:shared"] = {"id": "sys:shared", "g": "system", "n": "Drivers and shared memory", "s": "on", "app": "os"}
        items["sys:memory"] = {"id": "sys:memory", "g": "system", "n": "Compressed memory", "s": "on", "app": "os"}
        return list(items.values())

    def wsl(self):
        try:
            o = subprocess.run(["wsl.exe", "-l", "-v"], capture_output=True, timeout=15, creationflags=HIDDEN, check=False).stdout.decode("utf-16-le", "replace")
        except (OSError, subprocess.SubprocessError):
            return {}
        r = {}
        for x in o.splitlines()[1:]:
            m = re.match(r"\s*\*?\s*(\S+)\s+(Running|Stopped|\S+)\s+\d", x)
            if m:
                i = "s:wsl:" + m[1]
                r[i] = {"id": i, "g": "service", "n": "Linux " + m[1], "s": "on" if m[2] == "Running" else "off", "tech": "WSL " + m[1], "look": "wsl linux", "app": "wsl"}
        if r:
            r["sys:vm"] = {"id": "sys:vm", "g": "system", "n": "Linux virtual machine", "s": "on" if any(x["s"] == "on" for x in r.values()) else "off", "look": "wsl linux", "app": "wsl"}
        return r

    @staticmethod
    def svc_state(x, s):
        if s[0] == 4:
            return "on", ""
        if s[0] in (2, 3, 5, 6):
            return "busy", ""
        if x.get("auto") and s[2] not in (0, 1077) and x["app"] != "os":
            return "warn", ("should be running, stopped with code {0}", s[2])
        return "off", ""

    def states(self, items):
        st, now = self.svc(), {}
        run = {i for i in self.owner.values()}
        for i, x in items.items():
            if x["g"] == "service" and x["tech"] in st:
                s, say = self.svc_state(x, st[x["tech"]])
            elif x["g"] == "app":
                s, say = ("on" if i in run else "off"), ""
            else:
                continue
            if (s, say) != (x["s"], x.get("say", "")):
                now[i] = {"s": s, "say": say}
        for i in run:
            if i not in items and i.startswith("a:"):
                p = self.labels.get(i, i[2:])
                now[i] = {"id": i, "g": "app", "n": re.sub(r"_[\d.]+_.*$", "", os.path.basename(p)), "s": "on", "tech": p, "path": p, "look": p}
        return now

    def runs(self):
        r, self.new_runs = self.new_runs, []
        return r

    # ---- disk

    def places(self):
        """Folders worth a rectangle of their own, and where each one belongs."""
        h, r = os.path.expanduser("~"), {}
        for f in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "OneDrive"):
            r[os.path.join(h, f)] = "files"
        for f in ("C:\\Windows", "C:\\$Recycle.Bin", "C:\\System Volume Information", "C:\\Recovery", "C:\\$WINDOWS.~BT", "C:\\Windows.old", "C:\\Windows\\WinSxS", "C:\\Windows\\Installer", "C:\\ProgramData\\Package Cache", "C:\\MSOCache", "C:\\PerfLogs"):
            r[f] = "os"
        for d, i in self.dirs.items():
            r[d] = i
        return r

    def root_files(self):
        """Big files at the root of the drive: paged memory and hibernation."""
        r = {}
        for f, n in (("C:\\pagefile.sys", "Memory kept on disk"), ("C:\\hiberfil.sys", "Hibernation"), ("C:\\swapfile.sys", "Memory kept on disk, store apps")):
            try:
                with os.scandir("C:\\") as it:
                    r.update({"d:" + f.lower(): (n, e.stat().st_size) for e in it if e.path.lower() == f.lower()})
            except OSError:
                pass
        return r

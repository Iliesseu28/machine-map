"""Logos. Three sources, from the safest to the widest:

    1. the icons of the programs installed on this machine, taken from the programs themselves (no network)
    2. Dashboard Icons (github.com/homarr-labs/dashboard-icons), one file per known program that is really present here
    3. Logo.dev, only with your own free key in LOGO_DEV_TOKEN, for what is still missing

The files stay in <config>/icons: no logo is shipped with this project, brands belong to their owners.
"""
import base64
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

CDN = "https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/{0}/{1}.{0}"
HIDDEN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
EXTS = (".webp", ".png", ".svg")
KIND = {"app": "i-app-window", "service": "i-cog", "task": "i-calendar-clock", "container": "i-container", "folder": "i-folder", "program": "i-scroll-text", "system": "i-cpu"}
GROUP = {"Browsers": "globe", "AI": "brain", "Development": "code", "Containers": "boxes", "Databases": "database", "Web": "globe", "Files and sync": "folder-sync", "Utilities": "wrench", "Network": "network", "Security": "shield-check", "Communication": "message-circle", "Office": "file-text",
         "Creation": "palette", "Games": "gamepad-2", "Hardware": "circuit-board", "Media": "music", "Automation": "zap", "Monitoring": "activity", "System": "cog", "My projects": "folder-git-2", "My files": "folder", "My automations": "list-todo", "Other apps": "app-window", "To sort": "circle-help", "Other drives": "hard-drive"}


def app_file(i):
    return "app-" + hashlib.sha1(i.encode()).hexdigest()[:12]


class Shelf:
    """Which icon each piece, block and project wears."""
    def __init__(self, folder, t):
        self.dir, self.t, self.files, self.at = os.path.join(folder, "icons"), t, {}, 0
        self.groups = {t(k): "i-" + v for k, v in GROUP.items()}

    def refresh(self):
        at = os.path.getmtime(self.dir) if os.path.isdir(self.dir) else 0
        if at != self.at:
            self.at, self.files = at, {os.path.splitext(f)[0]: f for f in sorted(os.listdir(self.dir)) if f.endswith(EXTS)}

    def logo(self, slug):
        return "f:" + self.files[slug] if slug in self.files else ""

    def piece(self, q, own, os_slug):
        want = q.get("ic") or ""
        if want.startswith("lucide:"):
            drawn = "i-" + want[7:]
        else:
            drawn = ""
        return (own and self.logo(want)) or (own and drawn) or self.logo(app_file(q["id"])) or self.logo(want) or drawn or (self.logo(os_slug) if q["g"] == "system" else "") or KIND[q["g"]]

    def groups_of(self, pieces, wanted, os_name, os_slug):
        """{project: icon, 'project/block': icon}"""
        r, first = {}, {}
        rank = {"app": 0, "container": 1, "service": 2, "system": 3, "program": 4, "task": 5, "folder": 6}
        for q in sorted(pieces, key=lambda q: (rank[q["g"]], q["s"] == "off")):
            for k in (q["p"], q["p"] + "/" + q["b"]):
                if q["i"].startswith("f:"):
                    first.setdefault(k, q["i"])
                else:
                    r.setdefault(k, q["i"])
        for k in {**r, **first}:
            p = k.split("/")[0]
            r[k] = first.get(k) or r[k]
            if k == p:
                r[k] = self.groups.get(p) or (self.logo(os_slug) or "i-monitor" if p == os_name else r[k])
        for k, v in (wanted or {}).items():
            r[k] = "i-" + v[7:] if v.startswith("lucide:") else self.logo(v) or r.get(k, "i-container")
        return r


def from_windows(items, folder):
    """The icon of each program, as Windows shows it."""
    jobs = []
    for x in items:
        out = os.path.join(folder, app_file(x["id"]) + ".png")
        if x["g"] not in ("app", "task", "service") or x.get("app") == "os" or os.path.exists(out):
            continue
        d, src = x.get("path") or "", re.sub(r",-?\d+$", "", (x.get("icon_from") or "").strip('"'))
        if x.get("store") and os.path.isdir(d):         # store apps ship pictures
            m = next((os.path.join(r, f) for r, _, fs in os.walk(d) for f in sorted(fs, key=len) if re.search(r"(44x44|StoreLogo|AppList|Square150|icon).*\.png$", f, re.I)), "")
            if m:
                best = sorted((os.path.join(os.path.dirname(m), f) for f in os.listdir(os.path.dirname(m)) if re.search(r"(44x44|AppList).*(targetsize-(48|64|96|256)|scale-200).*\.png$", f, re.I) and "contrast" not in f.lower()), key=len)
                shutil.copyfile(best[0] if best else m, out)
            continue
        if not src.lower().endswith((".exe", ".ico")) or not os.path.isfile(src):
            src = d if d.lower().endswith(".exe") else ""
            if not src and os.path.isdir(d):
                exe = [os.path.join(r, f) for r, ds, fs in os.walk(d) if r.count(os.sep) - d.count(os.sep) < 3 for f in fs if f.lower().endswith(".exe") and not re.search(r"unins|setup|update|crash|helper|install", f, re.I)]
                exe.sort(key=lambda f: (os.path.basename(f)[:-4].lower() not in x["n"].lower(), -os.path.getsize(f)))
                src = exe[0] if exe else ""
        if src and os.path.isfile(src):
            jobs.append([src, out])
    if not jobs:
        return
    ps = r"""
Add-Type -AssemblyName System.Drawing;Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class X{[DllImport("user32.dll",CharSet=CharSet.Unicode)]public static extern int PrivateExtractIcons(string f,int i,int w,int h,IntPtr[] p,int[] d,int n,int g);[DllImport("user32.dll")]public static extern bool DestroyIcon(IntPtr h);}'
$l=[Console]::In.ReadToEnd()|ConvertFrom-Json
foreach($j in $l){try{$p=New-Object IntPtr[] 1;$d=New-Object int[] 1;[void][X]::PrivateExtractIcons($j[0],0,64,64,$p,$d,1,0);if($p[0] -ne [IntPtr]::Zero){$b=[Drawing.Icon]::FromHandle($p[0]).ToBitmap();$b.Save($j[1],[Drawing.Imaging.ImageFormat]::Png);$b.Dispose();[void][X]::DestroyIcon($p[0])}}catch{}}"""
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.b64encode(ps.encode("utf-16-le")).decode()], input=json.dumps(jobs), capture_output=True, text=True, errors="replace", timeout=180, check=False, **HIDDEN)


def from_macos(items, folder):
    for x in items:
        out = os.path.join(folder, app_file(x["id"]) + ".png")
        if x["g"] != "app" or not str(x.get("path")).endswith(".app") or os.path.exists(out):
            continue
        res = x["path"] + "/Contents/Resources/"
        n = x.get("icon_from") or "AppIcon"
        f = next((res + c for c in (n, n + ".icns", "AppIcon.icns", "icon.icns", "electron.icns") if os.path.isfile(res + c)), None) or next((res + c for c in (os.listdir(res) if os.path.isdir(res) else []) if c.endswith(".icns")), None)
        if f:
            subprocess.run(["sips", "-s", "format", "png", "-Z", "96", f, "--out", out], capture_output=True, timeout=30, check=False)


def from_linux(items, folder):
    import glob
    for x in items:
        n, out = x.get("icon_from") or "", os.path.join(folder, app_file(x["id"]))
        if x["g"] != "app" or not n or glob.glob(out + ".*"):
            continue
        c = [n] if n.startswith("/") else sorted(glob.glob(f"/usr/share/icons/hicolor/*/apps/{glob.escape(n)}.*") + glob.glob(f"/usr/share/pixmaps/{glob.escape(n)}.*"), key=lambda f: ("128x128" not in f and "96x96" not in f, "scalable" not in f, len(f)))
        if c and os.path.splitext(c[0])[1] in EXTS and os.path.isfile(c[0]):
            shutil.copyfile(c[0], out + os.path.splitext(c[0])[1])


def fetch(slug, folder, names):
    """One logo from Dashboard Icons, then from Logo.dev. True when found."""
    for kind in ("webp", "png", "svg"):
        try:
            with urllib.request.urlopen(urllib.request.Request(CDN.format(kind, urllib.parse.quote(slug)), headers={"User-Agent": "machine-map"}), timeout=15) as r:
                data = r.read(2_000_000)
            with open(os.path.join(folder, f"{slug}.{kind}"), "wb") as f:
                f.write(data)
            return True
        except urllib.error.HTTPError:
            continue
        except OSError:
            return False
    key = os.environ.get("LOGO_DEV_TOKEN")
    if key:
        q = urllib.parse.urlencode({"token": key, "size": 96, "format": "png", "fallback": "404"})
        try:
            with urllib.request.urlopen(f"https://img.logo.dev/name/{urllib.parse.quote(names.get(slug, slug))}?{q}", timeout=15) as r:
                data = r.read(2_000_000)
            with open(os.path.join(folder, slug + ".png"), "wb") as f:
                f.write(data)
            return True
        except OSError:
            pass
    return False


def gather(config, system, items, placer, offline=False):
    """Fills <config>/icons. Returns the slugs that no source knows."""
    folder = os.path.join(config["dir"], "icons")
    {"windows": from_windows, "macos": from_macos, "linux": from_linux}.get(system.kind, lambda *a: None)(items, folder)
    if offline:
        return []
    have = {os.path.splitext(f)[0] for f in os.listdir(folder)}
    want, names = {{"windows": "microsoft-windows", "macos": "apple", "linux": "ubuntu-linux" if "buntu" in system.name else "linux"}[system.kind]} if system.kind != "demo" else set(), {}
    by = {x["id"]: x for x in items}
    for x in items:
        q = placer.place(x, by)
        s = (q or {}).get("ic") or ""
        if s and not s.startswith("lucide:"):
            want.add(s)
            names[s] = q["b"]
    for _, rule in placer.rules.list:
        want.add(rule.get("icon") or "")
    want |= set(config.get("icons", {}).values()) if isinstance(config.get("icons"), dict) else set()
    todo = sorted(s for s in want if re.fullmatch(r"[a-z0-9-]+", s) and s not in have)
    with concurrent.futures.ThreadPoolExecutor(6) as g:
        ok = list(g.map(lambda s: fetch(s, folder, names), todo))
    return [s for s, k in zip(todo, ok) if not k]

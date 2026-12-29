"""Starts the map with the machine, with the tool of the system itself: a scheduled task on Windows, systemd on Linux, a LaunchAgent on macOS.

Run `install` again after an update: it replaces the previous start-up entry and starts the new version. `uninstall` removes the entry and keeps the settings.
"""
import getpass
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import time
import urllib.request
from xml.sax.saxutils import escape

NAME, LABEL = "machine-map", "org.machine-map"
HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIDDEN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def run(*a, ok=False):
    p = subprocess.run(a, capture_output=True, text=True, errors="replace", check=False, **HIDDEN)
    if p.returncode and not ok:
        raise SystemExit(f"{a[0]} failed: {(p.stderr or p.stdout).strip()[-400:]}")
    return p.returncode == 0


def arguments(c):
    return ["-m", "machinemap", "serve", "--dir", c["dir"], "--port", str(c["port"])]


def health(c):
    host = "127.0.0.1" if c["bind"] in ("0.0.0.0", "") else c["bind"]
    try:
        with urllib.request.urlopen(f"http://{host}:{c['port']}/health", timeout=3) as r:
            return json.load(r)
    except (OSError, ValueError):
        return None


# ---- Windows

TASK = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
 <RegistrationInfo><Description>Live map of this machine, read only: http://localhost:{port}/</Description></RegistrationInfo>
 <Triggers><LogonTrigger><UserId>{user}</UserId></LogonTrigger></Triggers>
 <Principals><Principal id="A"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
 <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
  <ExecutionTimeLimit>PT0S</ExecutionTimeLimit><RestartOnFailure><Interval>PT1M</Interval><Count>99</Count></RestartOnFailure><Priority>7</Priority></Settings>
 <Actions Context="A"><Exec><Command>{python}</Command><Arguments>{arguments}</Arguments><WorkingDirectory>{home}</WorkingDirectory></Exec></Actions>
</Task>"""


def windows(c):
    python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    user = f"{os.environ.get('USERDOMAIN', '')}\\{getpass.getuser()}".lstrip("\\")
    text = TASK.format(port=c["port"], user=escape(user), python=escape(python if os.path.exists(python) else sys.executable), arguments=escape(subprocess.list2cmdline(arguments(c))), home=escape(HOME))
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "task.xml")
        with open(f, "w", encoding="utf-16") as h:
            h.write(text)
        run("schtasks", "/End", "/TN", NAME, ok=True)
        run("schtasks", "/Create", "/TN", NAME, "/XML", f, "/F")
    freed(c)
    run("schtasks", "/Run", "/TN", NAME)
    return f"scheduled task '{NAME}', at each logon"


# ---- Linux

UNIT = """# Live map of this machine, read only. Written by `machinemap install`.
[Unit]
Description=Live map of this machine (read only)
After=network-online.target docker.service

[Service]
WorkingDirectory={home}
ExecStart={command}
Restart=always
RestartSec=10
Nice=10
CPUWeight=20
IOWeight=20
MemoryMax=1G
NoNewPrivileges=yes
{more}
[Install]
WantedBy={target}
"""
# root is needed to see the containers and the files of everyone: everything is then read-only for it, except its own settings
GUARD = """ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths={dir}
ProtectKernelTunables=yes
ProtectKernelModules=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
Environment=DOCKER_CONFIG=/nonexistent PYTHONDONTWRITEBYTECODE=1
Environment="TMPDIR={dir}"
"""


def linux(c):
    root = os.geteuid() == 0
    folder = "/etc/systemd/system" if root else os.path.expanduser("~/.config/systemd/user")
    ctl = ["systemctl"] if root else ["systemctl", "--user"]
    os.makedirs(folder, exist_ok=True)
    quote = lambda x: '"' + x.replace("%", "%%").replace('"', '\\"') + '"'
    with open(os.path.join(folder, NAME + ".service"), "w", encoding="utf8") as h:
        h.write(UNIT.format(home=HOME, command=" ".join(map(quote, [sys.executable, *arguments(c)])), more=GUARD.format(dir=c["dir"]) if root else "", target="multi-user.target" if root else "default.target"))
    run(*ctl, "daemon-reload")
    run(*ctl, "enable", NAME)
    run(*ctl, "stop", NAME, ok=True)
    freed(c)
    run(*ctl, "start", NAME)
    if not root and not run("loginctl", "enable-linger", getpass.getuser(), ok=True):
        print("Note: it stops when you log out. To keep it on: sudo loginctl enable-linger " + getpass.getuser())
    return f"systemd service '{NAME}'" + ("" if root else " of your account")


# ---- macOS

def macos(c):
    f, domain = os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist"), f"gui/{os.getuid()}"
    os.makedirs(os.path.dirname(f), exist_ok=True)
    run("launchctl", "bootout", f"{domain}/{LABEL}", ok=True)
    log = os.path.join(c["dir"], "machine-map.log")
    with open(f, "wb") as h:
        plistlib.dump({"Label": LABEL, "ProgramArguments": [sys.executable, *arguments(c)], "WorkingDirectory": HOME, "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30, "Nice": 5, "LowPriorityIO": True, "StandardOutPath": log, "StandardErrorPath": log,
                       "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"}}, h)
    freed(c)
    for _ in range(5):      # launchd needs a moment after a bootout
        if run("launchctl", "bootstrap", domain, f, ok=True):
            break
        time.sleep(1)
    else:
        run("launchctl", "bootstrap", domain, f)
    return f"LaunchAgent '{LABEL}', at each login"


# ---- both ways

def freed(c):
    for _ in range(10):
        if not health(c):
            return
        time.sleep(1)
    raise SystemExit(f"Port {c['port']} already answers: stop the map started by hand first, or change \"port\" in config.json.")


SYSTEM = {"win32": windows, "linux": linux, "darwin": macos}


def install(c):
    how = SYSTEM[sys.platform](c)
    for _ in range(60):
        h = health(c)
        if h:
            return print(f"Installed: {how}.\nOpen http://localhost:{c['port']}/\nSettings: {c['dir']}")
        time.sleep(1)
    raise SystemExit("Installed, but the page does not answer after a minute. Start it by hand to read the error: python -m machinemap")


def uninstall(c):
    if sys.platform == "win32":
        run("schtasks", "/End", "/TN", NAME, ok=True)
        gone = run("schtasks", "/Delete", "/TN", NAME, "/F", ok=True)
    elif sys.platform == "darwin":
        f = os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")
        gone = run("launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}", ok=True) | os.path.exists(f)
        if os.path.exists(f):
            os.remove(f)
    else:
        root = os.geteuid() == 0
        ctl, f = (["systemctl"], f"/etc/systemd/system/{NAME}.service") if root else (["systemctl", "--user"], os.path.expanduser(f"~/.config/systemd/user/{NAME}.service"))
        gone = os.path.exists(f)
        run(*ctl, "disable", "--now", NAME, ok=True)
        if gone:
            os.remove(f)
        run(*ctl, "daemon-reload", ok=True)
    print(("Removed from start-up." if gone else "It was not installed.") + f" Your settings are kept in {c['dir']}")

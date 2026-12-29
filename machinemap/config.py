"""Settings, all in one folder (~/.machine-map by default): nothing personal is ever written in the program's own folder.

    config.json    name, lang, port, hosts, system_name, connectors...      machines.json   the other machines, only read when "group" is true
    rules.json     names, projects and explanations            views.json      the "projects" created from the page
    icons/         logos            connectors/  yours         history.db, sizes.json, token   written by the program
"""
import json
import os
import platform
import secrets

DEFAULTS = {"name": "", "lang": "en", "port": 8099, "bind": "127.0.0.1", "hosts": [], "group": False}


def folder(path=None):
    return os.path.abspath(os.path.expanduser(path or os.environ.get("MACHINE_MAP_DIR") or "~/.machine-map"))


def parse(path):
    """A JSON file written by a person: the invisible mark some Windows editors put first is accepted, and a mistake is told with its place."""
    with open(path, encoding="utf-8-sig") as f:
        try:
            return json.load(f)
        except ValueError as e:
            raise ValueError(f"{path} is not valid JSON: {e}") from None


def load(path=None):
    d = folder(path)
    os.makedirs(os.path.join(d, "icons"), exist_ok=True)
    c = dict(DEFAULTS)
    f = os.path.join(d, "config.json")
    if os.path.exists(f):
        c |= parse(f)
    c["dir"] = d
    c["name"] = c["name"] or platform.node().split(".")[0] or "This machine"
    return c


def read(c, name, default):
    try:
        return parse(os.path.join(c["dir"], name))
    except FileNotFoundError:
        return default


def write(c, name, data):
    f = os.path.join(c["dir"], name)
    with open(f + ".tmp", "w", encoding="utf8") as h:
        json.dump(data, h, ensure_ascii=False, indent=1)
    os.replace(f + ".tmp", f)


def token(c):
    """The password another machine needs to read this one. Made on demand only (`machinemap token`), readable by the owner only."""
    f = os.path.join(c["dir"], "token")
    if not os.path.exists(f):
        with open(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as h:
            h.write(secrets.token_urlsafe(32))
    with open(f, encoding="ascii") as h:
        return h.read().strip()

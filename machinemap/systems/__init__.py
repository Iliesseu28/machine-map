"""One module per operating system. Each one exposes the same class, System, so the engine never asks which machine it is on.

    fast()       -> (machine, {piece id: [MB, cores, MB read, MB written]})   called every 2 to 30 s: must stay cheap
    inventory()  -> [item]                                                    everything that exists, awake or asleep: every few minutes
    states(items)-> updates the state of known items                          every 15 s
    inside(id)   -> [[program, MB, % of the machine]]                         what runs in one piece
    drives()     -> [{"path", "name", "total", "used", "main"}]               bytes. "main": the machine lives on it. Also, when known:
                    "disk" (id of the physical disk), "kind" (ssd|disk|stick), "hw" (model), "label" (name given by the owner), "pool" and "free"
                    (volumes that share one place), "copy" (Time Machine), "file" (this disk is kept in a file of another one)
    runs()       -> [(piece id, start, stop or None, failed)]                 runs of tasks seen since the last call

An item is a plain dict. Only id, g (kind) and n (name) are required:
    id, g: app|service|task|container|folder|system|program, n, s: on|busy|warn|ko|off|quiet, say (why it is not fine), tech, path,
    look (words used to recognise it in the catalogue), app (group it belongs to), own (made by the owner of the machine), when, last, since, holds, url
"""
import sys


def load():
    if sys.platform == "win32":
        from . import windows as m
    elif sys.platform == "darwin":
        from . import macos as m
    else:
        from . import linux as m
    return m.System()


def climb(pid, procs, is_runtime, stop):
    """A script runner (python, node, bash...) belongs to the program that started it. Returns that program's pid, or None."""
    seen = set()
    while pid in procs and pid not in seen:
        seen.add(pid)
        if procs[pid]["name"].lower() in stop:
            return None
        if not is_runtime(procs[pid]["name"]):
            return pid
        pid = procs[pid]["ppid"]
    return None


RUNTIMES = {"python", "python3", "pythonw", "node", "deno", "bun", "ruby", "perl", "php", "java", "javaw", "bash", "sh", "zsh", "fish", "dash", "pwsh", "powershell", "cmd", "conhost", "git", "npm", "npx",
            "uv", "uvx", "tail", "sleep", "cat", "ssh", "env", "login", "sudo", "tmux", "screen", "timeout", "rg", "winpty", "winpty-agent", "openconsole", "git-remote-https", "caffeinate"}


def runtime(name):
    n = name.lower().removesuffix(".exe")
    return n in RUNTIMES or n.rstrip("0123456789.") in RUNTIMES


def script_of(words):
    """The script a runner executes: ['python', '-u', 'C:/x/job.py', '--fast'] -> 'C:/x/job.py'."""
    for i, w in enumerate(words[1:], 1):
        if w == "-m" and i + 1 < len(words):
            return "-m " + words[i + 1]
        if w in ("-c", "-e", "/c", "/C", "-Command", "-EncodedCommand"):
            return ""
        if w.startswith("-"):
            continue
        if w.lower().endswith((".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".rb", ".sh", ".ps1", ".bat", ".cmd", ".jar", ".php")):
            return w.replace("\\", "/")
        return ""
    return ""

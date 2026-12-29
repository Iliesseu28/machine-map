"""Every sentence of the program, for the translators: python tests/words.py [lang] lists what a language still misses."""
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "machinemap")
STR = r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""


def words():
    r = set()
    for d, _, fs in os.walk(ROOT):
        for f in fs:
            if not f.endswith((".py", ".js", ".html")) or f.startswith("d3") or f == "demo.py":
                continue
            with open(os.path.join(d, f), encoding="utf8") as h:
                t = h.read()
            if f.endswith(".html"):
                r |= set(re.findall(r"\{\{(.+?)\}\}", t))
            elif f.endswith(".js"):
                r |= {(a or b).replace("\\'", "'") for a, b in re.findall(r"(?<![\w$.])_\(" + STR, t)}
                r |= {(c or d_).replace("\\'", "'") for c, d_ in re.findall(r"(?<![\w$.])_\([^'\"]{1,24}\?" + STR, t)} | {(c or d_) for c, d_ in re.findall(r"(?<![\w$.])_\([^'\"]{1,24}\?'[^']*':" + STR, t)}
            else:
                r |= {a or b for a, b in re.findall(r"(?<![\w.])(?:self\.)?t\(" + STR, t)}
                if f in ("windows.py", "linux.py", "macos.py", "docker.py", "n8n.py", "databases.py"):
                    r |= {a or b for a, b in re.findall(r"""(?:"say": \(?|, \(|"r": |"(?:warn|ko|off|busy)", \(?)""" + STR, t)} | {x for x in re.findall(r'"n": "([^"]+)"', t)}
    from machinemap.place import OS_BLOCK, OWN, Catalog
    from machinemap.schedule import DAYS
    c = Catalog()
    r |= {x["cat"] for x in c.rows} | {x["role"] for x in c.rows} | set(DAYS) | set(OWN.values()) | set(OS_BLOCK.values())
    return {x for x in r if re.search(r"[A-Za-z]{2}", x) and x not in ("warn", "ko", "off", "busy", "on", "os", "")}


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(ROOT))
    sys.stdout.reconfigure(encoding="utf-8")
    lang, d = (sys.argv[1:] or ["en"])[0], {}
    if os.path.exists(f"{ROOT}/lang/{lang}.json"):
        with open(f"{ROOT}/lang/{lang}.json", encoding="utf8") as h:
            d = json.load(h)
    miss = sorted(words() - set(d))
    print("\n".join(miss))
    sys.exit(bool(miss) and lang != "en")

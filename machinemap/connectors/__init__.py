"""A connector adds a source the operating system does not know: Docker, n8n, a database that plans its own jobs...

Drop yours in <config>/connectors/<name>.py: it is loaded on its own. It holds one class, Connector, where every method is optional:

    __init__(self, config, system)   config: the block of the same name in config.json; raise LookupError when there is nothing to connect to
    items()     -> [item]            same items as in systems/__init__.py; set "p" (project) and "b" (block) when the source knows them
    measures()  -> {id: [MB, cores, MB read, MB written]}     only what the operating system does not measure
    runs()      -> [(id, start, stop or None, failed)]
    sizes()     -> {id: MB}          disk space, asked a few times a day
    inside(id)  -> [[name, MB, None]] or None
    alerts()    -> [{"key", "s": "ko" or "warn", "t": title, "d": why, "f": what to do, "id": piece}]
Read only: a connector never starts, stops, writes or sends anything.
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(config, system, folder, log):
    r = {}
    for d in (HERE, os.path.join(folder, "connectors")):
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            name = f[:-3]
            if not f.endswith(".py") or f.startswith("_"):
                continue
            block = config.get(name, {})
            if block is False:
                continue
            try:
                if d == HERE:
                    m = importlib.import_module(f"machinemap.connectors.{name}")
                else:
                    spec = importlib.util.spec_from_file_location("machinemap_user_" + name, os.path.join(d, f))
                    m = importlib.util.module_from_spec(spec)
                    sys.modules[spec.name] = m
                    spec.loader.exec_module(m)
                r[name] = m.Connector(block, system)
            except LookupError:
                r.pop(name, None)
            except Exception as e:      # a broken connector is reported, the others go on
                log(name, e)
    return r

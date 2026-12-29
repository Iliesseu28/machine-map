"""The web side: one page and the live channel of this machine. Nothing leaves the machine.

Listens on 127.0.0.1 only unless told otherwise. From another address, every request needs the token of this machine, and none exists
until `machinemap token` is run. Showing other machines on the same page is an option, off unless "group" is true in config.json.
    /                       the page                         /m/<machine>/flux         live channel of a machine (self: this one)
    /api/machines           what the chooser shows           /m/<machine>/api/<what>   its questions
    /api/views  (POST)      saves the projects made on the page     /m/<machine>/icon/<file>  its logos
"""
import gzip
import hmac
import http.client
import http.server
import ipaddress
import json
import os
import queue
import re
import threading
import time
import urllib.parse

from . import config as cfg
from . import page

TYPES = {".png": "image/png", ".webp": "image/webp", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".jpg": "image/jpeg"}
CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class Hub:
    def __init__(self, config, engine):
        self.c, self.engine = config, engine
        self.token = cfg.token(config) if os.path.exists(os.path.join(config["dir"], "token")) else ""
        self.hosts = {"127.0.0.1", "localhost", "::1", *config["hosts"]}
        self.html, self.lock = page.build(engine.t if engine else None, config).encode(), threading.Lock()
        self.packed, self.up = gzip.compress(self.html, 9), {}

    def remotes(self):
        if self.c["group"] is not True:
            return {}
        return {m["id"]: m for m in cfg.read(self.c, "machines.json", []) if re.fullmatch(r"[\w-]{1,40}", m.get("id", "")) and m["id"] != "self"}

    def machines(self):
        me = [{"id": "self", "name": self.c["name"], "icon": "", "os": self.engine.system.kind}] if self.engine else []
        return {"machines": me + [{"id": i, "name": m.get("name", i), "os": m.get("os", ""), "open": m.get("open", ""), "up": self.up.get(i)} for i, m in self.remotes().items()], "views": cfg.read(self.c, "views.json", [])}

    def save_views(self, data):
        ok = []
        for v in data[:60]:
            ok.append({"id": re.sub(r"[^\w-]", "", str(v["id"]))[:40], "name": str(v["name"])[:60], "machine": str(v["machine"])[:40], "projects": [str(p)[:120] for p in v["projects"]][:200]})
        with self.lock:
            cfg.write(self.c, "views.json", ok)
        return self.machines()

    def secret(self, m):
        if m.get("token_file"):
            with open(os.path.expanduser(m["token_file"]), encoding="utf8") as f:
                return f.read().strip()
        return os.environ.get(m.get("token_env") or "", "")

    def dial(self, m, path, timeout):
        u = urllib.parse.urlsplit(m["agent"])
        k = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.hostname, u.port, timeout=timeout)
        h = {"Accept-Encoding": "identity"}
        s = self.secret(m)
        if s:
            h["Authorization"] = "Bearer " + s
        k.request("GET", u.path.rstrip("/") + path, headers=h)
        return k, k.getresponse()


def handler(hub):
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version, server_version, sys_version = "HTTP/1.1", "machine-map", ""
        timeout = 60

        def log_message(self, *a):
            pass

        def allowed(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            local = ipaddress.ip_address(self.client_address[0].split("%")[0].removeprefix("::ffff:")).is_loopback
            if local:
                return host in hub.hosts          # a page of another site cannot use the visitor's browser to read this one
            given = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            return bool(hub.token) and hmac.compare_digest(given.encode(), hub.token.encode())

        def send(self, code, body, kind="application/json; charset=utf-8", extra=()):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
            zip_ = len(body) > 1500 and "gzip" in (self.headers.get("Accept-Encoding") or "") and not kind.startswith("image/")
            self.send_response(code)
            if zip_:
                body = hub.packed if body is hub.html else gzip.compress(body, 5)
                self.send_header("Content-Encoding", "gzip")
            for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), *(extra or (("Cache-Control", "no-store"),))):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                self.get()
            except (BrokenPipeError, ConnectionError, TimeoutError):
                self.close_connection = True
            except (KeyError, ValueError):
                self.send(404, {"error": "not found"})

        def get(self):
            if not self.allowed():
                return self.send(403, {"error": "forbidden"})
            u = urllib.parse.urlsplit(self.path)
            q, path = dict(urllib.parse.parse_qsl(u.query)), urllib.parse.unquote(u.path)
            if path in ("/", "/index.html"):
                return self.send(200, hub.html, "text/html; charset=utf-8", (("Content-Security-Policy", CSP), ("Cache-Control", "no-cache")))
            if path == "/api/machines":
                return self.send(200, hub.machines())
            m = re.match(r"/m/([\w-]+)(/.*)", path)
            who, path = (m[1], m[2]) if m else ("self", path)
            if who != "self":
                r = hub.remotes().get(who)
                return self.relay(r, path + ("?" + u.query if u.query else "")) if r and r.get("agent") and re.match(r"/(flux$|api/\w+$|icon/[\w.-]+$)", path) else self.send(404, {"error": "unknown machine"})
            if not hub.engine:
                return self.send(404, {"error": "this page only relays other machines"})
            if path == "/health":
                s = hub.engine.sources
                return self.send(200, {"ok": hub.engine.ready.is_set(), "pieces": len(hub.engine.pieces), "sources": s, "coverage": hub.engine.count})
            if path == "/flux":
                return self.stream()
            if path.startswith("/icon/"):
                return self.icon(path[6:])
            if path.startswith("/api/"):
                return self.send(200, hub.engine.ask(path[5:], q))
            return self.send(404, {"error": "not found"})

        def do_POST(self):
            origin = urllib.parse.urlsplit(self.headers.get("Origin") or "").netloc
            n = int(self.headers.get("Content-Length") or 0)
            if not self.allowed() or not origin or origin != self.headers.get("Host") or self.headers.get("Content-Type") != "application/json" or self.path != "/api/views" or n > 200000:
                self.close_connection = True
                return self.send(403, {"error": "forbidden"})
            try:
                self.send(200, hub.save_views(json.loads(self.rfile.read(n))))
            except (ValueError, KeyError, TypeError):
                self.send(400, {"error": "bad request"})

        def icon(self, name):
            f = os.path.join(hub.c["dir"], "icons", name)
            kind = TYPES.get(os.path.splitext(name)[1])
            if not re.fullmatch(r"[\w.-]+", name) or not kind or not os.path.isfile(f):
                return self.send(404, {"error": "no icon"})
            with open(f, "rb") as h:
                self.send(200, h.read(), kind, (("Cache-Control", "max-age=86400"), ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")))

        def open_stream(self):
            self.send_response(200)
            for k, v in (("Content-Type", "text/event-stream; charset=utf-8"), ("Cache-Control", "no-store"), ("X-Accel-Buffering", "no"), ("Connection", "close")):
                self.send_header(k, v)
            self.end_headers()
            self.close_connection = True

        def stream(self):
            self.open_stream()
            hub.engine.ready.wait(40)
            box = hub.engine.listen()
            try:
                while True:
                    try:
                        kind, data = box.get(timeout=10)
                        text = f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"
                    except queue.Empty:
                        text = "event: alive\ndata: {}\n\n"
                    self.wfile.write(text.encode())
                    self.wfile.flush()
                    if id(box) not in hub.engine.pages:
                        break
            finally:
                hub.engine.leave(box)

        def relay(self, m, path):
            live = path == "/flux"
            try:
                k, r = hub.dial(m, path, 25)
            except OSError as e:
                hub.up[m["id"]] = False
                return self.send(502, {"error": f"{m.get('name', m['id'])}: {type(e).__name__}"})
            hub.up[m["id"]] = r.status == 200
            try:
                if not live or r.status != 200:
                    kind = r.getheader("Content-Type") or "application/json"
                    return self.send(r.status, r.read(40_000_000), kind, (("Cache-Control", r.getheader("Cache-Control") or "no-store"), ("Content-Security-Policy", "default-src 'none'; sandbox")))
                self.open_stream()
                while True:
                    b = r.read1(65536)
                    if not b:
                        break
                    self.wfile.write(b)
                    self.wfile.flush()
            finally:
                k.close()
    return H


class Server(http.server.ThreadingHTTPServer):
    daemon_threads, allow_reuse_address = True, os.name != "nt"

    def handle_error(self, request, client_address):
        pass


def ping(hub):
    """Every minute: which of the other machines answer."""
    while True:
        for i, m in hub.remotes().items():
            if m.get("agent"):
                try:
                    k, r = hub.dial(m, "/health", 6)
                    hub.up[i] = r.status == 200
                    k.close()
                except OSError:
                    hub.up[i] = False
        time.sleep(60)


def serve(config, engine):
    hub = Hub(config, engine)
    s = Server((config["bind"], config["port"]), handler(hub))
    if config["group"] is True:
        threading.Thread(target=ping, args=(hub,), daemon=True).start()
    return s

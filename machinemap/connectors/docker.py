"""Docker, on any system, through its command line: containers (running or not), images, volumes. Podman works too ("command": "podman")."""
import datetime
import json
import re
import shutil
import subprocess
import time

HIDDEN = {"creationflags": 0x08000000} if hasattr(subprocess, "STARTUPINFO") else {}
SIZE = {"B": 1e-6, "kB": 1e-3, "KB": 1e-3, "MB": 1, "GB": 1e3, "TB": 1e6, "KiB": 1.024e-3, "MiB": 1.0486, "GiB": 1073.7, "TiB": 1099512}


def mb(text):
    m = re.match(r"([\d.]+)\s*([kKMGT]?i?B)", text or "")
    return float(m[1]) * SIZE[m[2]] if m else 0


class Connector:
    def __init__(self, config, system):
        self.bin = shutil.which(config.get("command", "docker"))
        if not self.bin:
            raise LookupError("docker")
        self.system, self.last, self.volumes, self.seen, self.down = system, {}, {}, 0, ""

    def run(self, *a, timeout=25):
        p = subprocess.run([self.bin, *a], capture_output=True, text=True, encoding="utf8", errors="replace", timeout=timeout, check=False, **HIDDEN)
        if p.returncode:
            raise OSError((p.stderr or p.stdout).strip().splitlines()[-1][:200] if (p.stderr or p.stdout).strip() else "docker")
        return p.stdout

    def items(self):
        try:
            ids = self.run("ps", "-aq", "--no-trunc").split()
        except (OSError, subprocess.SubprocessError) as e:
            if re.search(r"daemon|connect|pipe|socket|running", str(e), re.I) and "permission" not in str(e).lower():
                self.seen = 0
                return [{"id": "s:docker-engine", "g": "service", "n": "Docker", "s": "off", "look": "docker", "app": "docker", "r": "", "tech": self.bin}]      # installed, not started: that is a state, not a fault
            raise
        r, used, self.seen = [], {}, len(ids)
        for k in range(0, len(ids), 60):
            for c in json.loads(self.run("inspect", *ids[k:k + 60])):
                L, st, name = c["Config"].get("Labels") or {}, c["State"], c["Name"].lstrip("/")
                health = (st.get("Health") or {}).get("Status")
                s, say = "on", ""
                if st["Status"] == "running":
                    s, say = ("ko", "its own health check fails") if health == "unhealthy" else ("busy", "") if health == "starting" else ("on", "")
                elif st["Status"] == "restarting":
                    s, say = "ko", "keeps restarting"
                elif st["Status"] == "paused":
                    s, say = "off", "paused"
                else:
                    always = (c["HostConfig"].get("RestartPolicy") or {}).get("Name") in ("always", "unless-stopped")
                    bad = st.get("ExitCode") not in (0, 143, 137, None)
                    s, say = ("ko", ("stopped on an error, code {0}", st.get("ExitCode"))) if bad and always else ("off", "")
                project = L.get("coolify.projectName") or L.get("com.docker.stack.namespace") or L.get("com.docker.compose.project") or ""
                block = L.get("coolify.resourceName") or L.get("coolify.serviceName") or ""
                service = L.get("com.docker.compose.service") or L.get("coolify.name") or name
                url = next((u for u in (L.get("caddy_0"), *re.findall(r"Host\(`([^`]+)`", " ".join(v for a, v in L.items() if "traefik" in a and a.endswith(".rule")))) if u), "")
                ports = sorted({f"{b['HostPort']}" for p in (c["NetworkSettings"].get("Ports") or {}).values() for b in p or []})
                started = (st.get("StartedAt") or "")[:19]
                i = "c:" + c["Id"][:12]
                vols = [m.get("Name") for m in c.get("Mounts") or [] if m.get("Type") == "volume"]
                for v in vols:
                    used.setdefault(v, []).append(i)
                r.append({"id": i, "g": "container", "n": re.sub(rf"^{re.escape(project)}[-_]|[-_]?[a-z0-9]{{24}}([-_]?\d*)$|[-_]1$", "", service or name) or name, "tech": name, "key": f"c:{project}/{service}" if project else "c:" + name, "image": c["Config"].get("Image", ""), "s": s, "say": say,
                          "p": project, "b": block, "since": datetime.datetime.fromisoformat(started).replace(tzinfo=datetime.timezone.utc).timestamp() if st.get("Running") and not started.startswith("0001") else None,
                          "restarts": c.get("RestartCount") or 0, "url": (url if "://" in url else "https://" + url) if url else "", "holds": ("ports " + ", ".join(ports)) if ports else "", "look": f"{c['Config'].get('Image', '')} {service}", "vols": vols,
                          "dir": L.get("com.docker.compose.project.working_dir") or ""})
        by = {x["id"]: x for x in r}
        for x in self.run("volume", "ls", "--format", "{{json .}}").splitlines():
            v = json.loads(x)
            o = [by[i] for i in used.get(v["Name"], [])]
            n = re.sub(r"^[a-z0-9]{24}[-_]", "", v["Name"])
            r.append({"id": "vol:" + v["Name"], "g": "folder", "n": n if len(n) < 50 else "Unnamed volume " + n[:8], "s": "on" if any(y["s"] != "off" for y in o) else "off", "tech": v["Name"], "p": o[0]["p"] if o else (re.search(r"com\.docker\.compose\.project=([^,]+)", v.get("Labels") or "") or [0, ""])[1],
                      "b": o[0]["b"] if o else "", "of": o[0]["id"] if o else "", "look": o[0]["look"] if o else "docker volume", "r": "" if o else "Docker volume that no container uses any more.", "orphan": not o, "volume": True})
        r.append({"id": "d:docker-images", "g": "folder", "n": "Docker images", "s": "on", "look": "docker", "app": "docker", "tech": "docker image ls"})
        r.append({"id": "d:docker-cache", "g": "folder", "n": "Docker build cache", "s": "off", "look": "docker", "app": "docker", "tech": "docker builder du"})
        return r

    def measures(self):
        """Linux already measures every container. Elsewhere they live in a virtual machine: Docker is asked, and that is slow."""
        if self.system.kind == "linux" or not self.seen or time.time() - self.last.get("t", 0) < 20:
            return self.last.get("m", {})
        m = {}
        for x in self.run("stats", "--no-stream", "--no-trunc", "--format", "{{json .}}").splitlines():
            d = json.loads(x)
            m["c:" + d["ID"][:12]] = [mb(d["MemUsage"].split("/")[0]), float(d["CPUPerc"].rstrip("%") or 0) / 100, 0, 0]
        self.last = {"t": time.time(), "m": m}
        return m

    def sizes(self):
        if not self.seen:
            return {}
        d, r = json.loads(self.run("system", "df", "-v", "--format", "{{json .}}", timeout=900)), {}
        for v in d.get("Volumes") or []:
            r["vol:" + v["Name"]] = mb(v.get("Size"))
        for c in d.get("Containers") or []:
            r["c:" + c["ID"][:12]] = mb((c.get("Size") or "").split(" (")[0])
        images = [x for x in d.get("Images") or []]
        unique = sum(mb(x.get("UniqueSize")) for x in images)
        shared = max([mb(x.get("SharedSize")) for x in images] or [0])
        r["d:docker-images"] = unique + shared
        r["d:docker-cache"] = sum(mb(x.get("Size")) for x in d.get("BuildCache") or [])
        self.images = sorted(([(x.get("Repository") or "?").split("/")[-1], round(mb(x.get("UniqueSize")))] for x in images), key=lambda x: -x[1])[:60]
        return r

    def details(self):
        """What is inside the big folders: [[name, MB]] by piece."""
        return {"d:docker-images": getattr(self, "images", [])}

    def roots(self):
        """Folders the disk walk must leave alone: they are counted here."""
        if self.system.kind != "linux":
            return []
        try:
            return [self.run("info", "--format", "{{.DockerRootDir}}").strip(), "/var/lib/containerd"]
        except (OSError, subprocess.SubprocessError):
            return []

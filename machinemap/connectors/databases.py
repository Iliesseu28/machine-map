"""Jobs planned inside PostgreSQL databases (pg_cron, used by Supabase): invisible to the machine, so they are asked to each database container."""
import json
import re
import subprocess

SQL = """select coalesce(json_agg(x), '[]') from (select jobid, coalesce(jobname, '') nom, schedule, active, (select row_to_json(d) from (select status, extract(epoch from start_time) t from cron.job_run_details r
 where r.jobid = j.jobid and r.runid > (select coalesce(max(runid), 0) - 3000 from cron.job_run_details) order by runid desc limit 1) d) last from cron.job j order by jobid) x"""


class Connector:
    def __init__(self, config, system):
        from .docker import Connector as Docker
        self.docker = Docker(config.get("docker", {}), system)
        self.users = config.get("users", ["postgres", "supabase_admin"])

    def items(self):
        r = []
        try:
            rows = self.docker.run("ps", "--format", '{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Label "com.docker.compose.project"}}\t{{.Label "coolify.projectName"}}').splitlines()
        except (OSError, subprocess.SubprocessError):
            return []
        for x in rows:
            i, name, image, compose, coolify = (x.split("\t") + ["", ""])[:5]
            if not re.search(r"postgres|timescale|pgvector", image) or re.search(r"exporter|rest|meta|backup", image + name):
                continue
            for u in self.users:
                p = subprocess.run([self.docker.bin, "exec", "-i", "-e", "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=6000", i, "psql", "-U", u, "-d", "postgres", "-At"], input=SQL, capture_output=True, text=True, timeout=15, check=False)
                if p.returncode == 0 and p.stdout.strip().startswith("["):
                    for j in json.loads(p.stdout):
                        d = j.get("last") or {}
                        s = "off" if not j["active"] else "warn" if d.get("status") == "failed" else "on"
                        raw = j["nom"] or f"job {j['jobid']}"
                        r.append({"id": f"pg:{name}:{j['jobid']}", "g": "task", "n": raw.replace("_", " ").replace("-", " "), "tech": raw, "s": s, "say": "last run failed" if s == "warn" else "", "cron": j["schedule"], "utc": True, "p": coolify or compose, "of": "c:" + i[:12], "look": "postgresql",
                                  "lastt": d.get("t"), "own": True, "where": name})
                    break
        return r

"""One fast walk of the disks. Several processes read several folders at once, as gdu, WinDirStat and disktree do; that is the whole secret.

Each process is given a few folders, works for a moment, and hands back what it has not opened yet: no process stays idle beside a big folder.
In the same pass, for nothing more: kinds and ages of files, the biggest ones, the space that could be had back, the candidates for duplicates.
"""
import concurrent.futures as cf
import heapq
import os
import stat
import sys
import time

from . import reclaim

REPARSE, CLOUD, ODD = 0x400, 0x440000, 0x800 | 0x200      # link to elsewhere; only online; compressed or full of holes
KINDS = ("video", "image", "audio", "document", "archive", "program", "code", "data", "other")
EXT = {e: i for i, l in enumerate((
    "mp4 mov mkv avi webm m4v ts wmv flv mts prproj", "jpg jpeg png gif webp heic heif tif tiff bmp psd svg raw cr2 nef arw dng ai blend exr hdr", "mp3 wav m4a flac ogg aac opus aif aiff wma",
    "pdf doc docx xls xlsx ppt pptx txt md csv epub odt rtf pages numbers key html htm", "zip rar 7z tar gz tgz bz2 xz zst iso dmg pkg msi cab apk aab ipa nupkg whl jar deb rpm nsz nsp xci szs lz4 br vdm",
    "exe dll sys so dylib node lib a o obj pdb msix ocx efi mui pyd pcm dill hbc dex class aar car", "js ts tsx jsx py java kt swift c h cpp hpp cs go rs rb php css scss json xml yaml yml toml sh ps1 map dart lua sql vue ipynb",
    "db sqlite sqlite3 mdb parquet arrow bin gguf safetensors pt pth onnx npy npz pack idx vhdx vmdk vdi qcow2 img log wal dat ldb pak faiss h5 pkl etl evtx jsonl i8 vdex bak")) for e in l.split()}
AGES = (30, 180, 365)                       # days: this month, 6 months, a year, older
TOP, TWIN = 400, 10_000_000                 # biggest files kept; smallest file compared for duplicates
W = {}


def kind(n):
    if n in ("pagefile.sys", "hiberfil.sys", "swapfile.sys"):
        return 8
    return EXT.get(n[n.rfind(".") + 1:].lower(), 8)


def start(system, skip, depth, now):
    """Runs once in each process."""
    W.update(windows=system == "windows", skip=frozenset(skip), depth=depth, now=now, rules=reclaim.Rules(system))
    if system == "windows":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCompressedFileSizeW.argtypes, k.GetCompressedFileSizeW.restype = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)], ctypes.c_ulong
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x4000)                  # below normal: the page and the person come first

        def real(p, size):
            hi = ctypes.c_ulong(0)
            lo = k.GetCompressedFileSizeW(p, ctypes.byref(hi))
            return size if lo == 0xFFFFFFFF and not hi.value else (hi.value << 32) + lo
        W["real"] = real
    elif hasattr(os, "nice"):
        os.nice(15)


def work(todo, dev, seconds):
    """todo: [(folder, level, owner, claimed by, zone)]. Gives back what was measured and what is left to open."""
    windows, skip, depth, now, rules = W["windows"], W["skip"], W["depth"], W["now"], W["rules"]
    own, parent, claims, big, twins, links, repos, files, denied = {}, {}, {}, [], [], {}, [], 0, 0
    end, least = time.time() + seconds, 0
    y1, y2, y3 = (now - d * 86400 for d in AGES)
    while todo and time.time() < end:
        path, level, owner, claim, zone = todo.pop()
        if level <= depth:
            parent[path] = owner
            owner = path
        o = own.get(owner)
        if o is None:
            o = own[owner] = [0, [0] * len(KINDS), [0] * 4]
        try:
            with os.scandir(path) as it:
                entries = list(it)
        except OSError:
            denied += 1
            continue
        beside, dirs, git = None, [], os.sep + ".git" + os.sep in path + os.sep
        for e in entries:
            try:
                s = e.stat(follow_symlinks=False)
                m = s.st_mode
                if windows:
                    a = s.st_file_attributes
                    if a & REPARSE and not a & CLOUD:
                        continue
                if stat.S_ISDIR(m):
                    if windows or s.st_dev == dev:
                        dirs.append(e)
                    continue
                if not stat.S_ISREG(m):
                    continue
                if windows:
                    size = 0 if a & CLOUD else W["real"](e.path, s.st_size) if a & ODD else s.st_size
                    t = max(s.st_mtime, getattr(s, "st_birthtime", s.st_ctime))     # a copied file keeps its old date: when it came here counts too
                else:
                    size = s.st_blocks * 512
                    t = max(s.st_mtime, s.st_ctime)
                    if s.st_nlink > 1:
                        links[s.st_ino] = (owner, size)             # counted once, at the end, by the parent process
                        size = 0
            except OSError:
                denied += 1
                continue
            files += 1
            n = e.name
            o[0] += size
            o[1][6 if git else kind(n)] += size
            o[2][0 if t >= y1 else 1 if t >= y2 else 2 if t >= y3 else 3] += size
            if claim:
                c = claims.get(claim)
                if c is None:
                    c = claims[claim] = [0, 0, 0, 0]
                c[0] += size
                c[1] += 1
                c[2] = max(c[2], t)
                if t < now - reclaim.WEEK:
                    c[3] += size
            if size > least:
                heapq.heappush(big, (size, int(t), e.path))
                if len(big) > TOP:
                    least = heapq.heappop(big)[0]
            if size >= TWIN and not claim and zone != "program":
                twins.append((size, e.path))
        for e in dirs:
            p = e.path
            if os.path.normcase(p) in skip:
                continue
            n = e.name
            if n == ".git" and level and ".stversions" not in path:
                repos.append(path)
            z, c = zone if zone == "program" else rules.zone(p), claim
            if not c:
                if beside is None:
                    beside = {x.name.lower() for x in entries} if len(entries) < 3000 else set()
                r = rules.of(n, p, beside, z)
                if r:
                    c = p
                    claims.setdefault(p, [0, 0, 0, 0])
            todo.append((p, level + 1, owner, c, z))
    return own, parent, claims, big, twins, links, repos, files, denied, todo


def walk(system, roots, skip=(), depth=6, workers=0, minutes=60):
    """Everything about the disks, in one dictionary."""
    cores = os.cpu_count() or 2
    workers = workers or max(2, min(12, cores))
    now, r = time.time(), {"own": {}, "parent": {}, "claims": {}, "big": [], "twins": [], "repos": set(), "files": 0, "denied": 0, "zones": {}}
    skip, links = {os.path.normcase(os.path.normpath(x)) for x in skip}, {}
    rules = reclaim.Rules(system)
    with cf.ProcessPoolExecutor(workers, initializer=start, initargs=(system, skip, depth, now)) as pool:
        for root in roots:
            try:
                dev = os.stat(root).st_dev
            except OSError:
                continue
            run = {pool.submit(work, [(root, 0, None, "", rules.zone(root))], dev, .05)}
            while run and time.time() - now < minutes * 60:
                done, run = cf.wait(run, return_when=cf.FIRST_COMPLETED)
                left = []
                for f in done:
                    own, parent, claims, big, twins, li, repos, files, denied, more = f.result()
                    for k, v in own.items():
                        o = r["own"].get(k)
                        if o is None:
                            r["own"][k] = v
                        else:
                            o[0] += v[0]
                            o[1] = [a + b for a, b in zip(o[1], v[1])]
                            o[2] = [a + b for a, b in zip(o[2], v[2])]
                    for k, v in claims.items():
                        c = r["claims"].setdefault(k, [0, 0, 0, 0])
                        r["claims"][k] = [c[0] + v[0], c[1] + v[1], max(c[2], v[2]), c[3] + v[3]]
                    r["parent"].update(parent)
                    r["big"] = heapq.nlargest(TOP, r["big"] + big)
                    r["twins"] += twins
                    r["repos"].update(repos)
                    r["files"] += files
                    r["denied"] += denied
                    for i, (owner, size) in li.items():
                        if (dev, i) not in links:
                            links[dev, i] = 1
                            r["own"][owner][0] += size
                    left += more
                if left:                                    # the oldest folders are the highest, so the biggest: spread them over everybody
                    parts = min(len(left), max(1, workers * 2 - len(run)))
                    for i in range(parts):
                        run.add(pool.submit(work, left[i::parts], dev, .25))
    for p in sorted(r["parent"], key=len, reverse=True):    # a folder holds what its folders hold
        q = r["parent"][p]
        if q is not None and p in r["own"]:
            a, b = r["own"][q], r["own"][p]
            a[0] += b[0]
            a[1] = [x + y for x, y in zip(a[1], b[1])]
            a[2] = [x + y for x, y in zip(a[2], b[2])]
    r["seconds"] = round(time.time() - now, 1)
    return r


if __name__ == "__main__":
    k = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    x = walk(k, [sys.argv[1]], workers=int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    print(x["seconds"], "s", x["files"], "files", x["own"][sys.argv[1]][0], "bytes,", len(x["claims"]), "claims", x["denied"], "denied")

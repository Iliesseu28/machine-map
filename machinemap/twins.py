"""Files that are exactly the same, twice or more. Same three steps as WinDirStat and TreeMap: same size, then same beginning and end, then every
byte compared by its fingerprint (SHA-256). Two names of one single file (hard link) are not duplicates: removing one frees nothing."""
import collections
import concurrent.futures as cf
import hashlib
import os
import stat

EDGE = 65536


def edges(p, size):
    with open(p, "rb", buffering=0) as f:
        h = hashlib.sha256(f.read(EDGE))
        if size > EDGE:
            f.seek(max(EDGE, size - EDGE))
            h.update(f.read(EDGE))
    return h.digest()


def whole(p, size):
    with open(p, "rb") as f:
        h = hashlib.sha256()
        while b := f.read(1 << 20):
            h.update(b)
        return h.digest()


def find(files, workers=4, budget=60_000_000_000):
    """files: [(size, path)] -> [[size, [paths]]], most space to win first. budget: bytes read at most, the rest is reported."""
    same = collections.defaultdict(list)
    for size, p in files:
        same[size].append(p)
    groups, left = [], 0
    for size, l in same.items():
        seen, k = set(), []
        for p in l if len(l) > 1 else ():
            try:
                s = os.stat(p, follow_symlinks=False)
            except OSError:
                continue
            if s.st_size == size and stat.S_ISREG(s.st_mode) and (s.st_dev, s.st_ino) not in seen:
                seen.add((s.st_dev, s.st_ino))
                k.append(p)
        if len(k) > 1:
            groups.append((size, k))
    with cf.ThreadPoolExecutor(workers) as pool:
        for how in (edges, whole):
            if how is whole:
                groups.sort(key=lambda g: -g[0] * (len(g[1]) - 1))
                keep = []
                for size, l in groups:
                    if budget >= size * len(l):
                        budget -= size * len(l)
                        keep.append((size, l))
                    else:
                        left += 1
                groups = keep

            def one(x, how=how):
                try:
                    return how(x[1], x[0])
                except OSError:
                    return None
            flat = [(size, p) for size, l in groups for p in l]
            by = collections.defaultdict(list)
            for (size, p), h in zip(flat, pool.map(one, flat)):
                if h:
                    by[size, h].append(p)
            groups = [(size, l) for (size, _), l in by.items() if len(l) > 1]
    return sorted(([s, sorted(l, key=len)] for s, l in groups), key=lambda g: -g[0] * (len(g[1]) - 1)), left

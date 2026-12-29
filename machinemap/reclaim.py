"""Which space could be had back, and how sure that is. Nothing is ever deleted: this only counts.

The method is the one shared by the open source cleaners (disktree and TreeMap, both MIT; dua; the public notes of MangoDisk): a folder is
recognised by its name AND by the proof next to it, `target` is a build folder only beside a Cargo.toml. Four safeguards are added, because each
of those tools lacks at least one of them:
    1. nothing inside an installed program counts (its node_modules are the program itself)
    2. nothing that git keeps counts (a `dist` that was committed is a source)
    3. in temporary folders, only what nobody touched for 7 days counts
    4. a file that has a second name on the disk (hard link) frees nothing: it is taken off

Levels:  back      it comes back by itself, nothing to do
         rebuild   it can be built or downloaded again, by a command
         decide    only a person can say: never added to the total
"""
import os
import re
import subprocess
import sys

TEMP = "Temporary files, 7 days old or more"
HIDDEN = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
GRADLE = ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
WEB = ("package.json",)
# name: (level, one of these must sit beside it, what it is, how it comes back)
PROJECT = {
    "node_modules": ("rebuild", ("package.json", "pnpm-workspace.yaml"), "Parts downloaded for a project", "npm install"),
    ".next": ("rebuild", WEB, "Result of a build", "npm run build"), ".nuxt": ("rebuild", WEB, "Result of a build", "npm run build"),
    ".svelte-kit": ("rebuild", WEB, "Result of a build", "npm run build"), ".angular": ("rebuild", WEB, "Result of a build", "npm run build"),
    ".turbo": ("back", WEB, "Cache of a tool", ""), ".parcel-cache": ("back", WEB, "Cache of a tool", ""), ".expo": ("back", WEB, "Cache of a tool", ""),
    "dist": ("rebuild", WEB, "Result of a build", "npm run build"), "coverage": ("rebuild", ("package.json", "pubspec.yaml"), "Result of tests", "npm test"),
    "pods": ("rebuild", ("podfile",), "Parts downloaded for a project", "pod install"),
    ".venv": ("rebuild", ("pyproject.toml", "requirements.txt", "setup.py", "pipfile"), "Parts downloaded for a project", "pip install -r requirements.txt"),
    "venv": ("rebuild", ("pyproject.toml", "requirements.txt", "setup.py", "pipfile"), "Parts downloaded for a project", "pip install -r requirements.txt"),
    "target": ("rebuild", ("cargo.toml", "pom.xml", "build.sbt"), "Result of a build", "cargo build"),
    "build": ("rebuild", (*GRADLE, "pubspec.yaml", "cmakelists.txt"), "Result of a build", "build again"),
    ".gradle": ("back", GRADLE, "Cache of a tool", ""), ".cxx": ("rebuild", GRADLE, "Result of a build", "build again"),
    ".dart_tool": ("back", ("pubspec.yaml",), "Cache of a tool", ""), "deriveddata": ("rebuild", None, "Result of a build", "build again"),
    ".terraform": ("rebuild", (".terraform.lock.hcl",), "Parts downloaded for a project", "terraform init"),
    "__pycache__": ("back", None, "Cache of a tool", ""), ".pytest_cache": ("back", None, "Cache of a tool", ""), ".mypy_cache": ("back", None, "Cache of a tool", ""), ".ruff_cache": ("back", None, "Cache of a tool", ""), ".tox": ("rebuild", None, "Result of tests", "tox"),
    ".stversions": ("decide", None, "Old versions kept by Syncthing", ""),
}
# only below the folders where programs keep their own data: elsewhere, a folder called "cache" may be somebody's work
APPDATA = {k: ("back", None, "Cache of a program", "") for k in ("cache", "caches", "code cache", "gpucache", "dawncache", "dawngraphitecache", "dawnwebgpucache", "shadercache", "grshadercache", "cacheddata", "cachedextensionvsixs", "crashpad", "crashdumps", "d3dscache", "dxcache", "glcache", "inetcache", "_cacache")} | {"logs": ("back", None, "Logs of a program", "")}
PLACES = {
    "windows": [("back", "{local}/Temp", TEMP, ""), ("back", "{win}/Temp", TEMP, ""), ("back", "{win}/SoftwareDistribution/Download", "Windows updates already installed", ""), ("decide", "{drive}/$Recycle.Bin", "The bin", ""), ("decide", "{drive}/tmp", "A folder called tmp, but nothing says it is empty of work", ""),
                ("rebuild", "{local}/npm-cache", "Downloads kept by a tool", "npm install"), ("rebuild", "{local}/pip/cache", "Downloads kept by a tool", "pip install"), ("rebuild", "{local}/uv/cache", "Downloads kept by a tool", "uv sync"), ("rebuild", "{local}/Yarn/Cache", "Downloads kept by a tool", "yarn"),
                ("rebuild", "{local}/pnpm/store", "Downloads kept by a tool", "pnpm install"), ("rebuild", "{local}/Pub/Cache", "Downloads kept by a tool", "flutter pub get"), ("rebuild", "{local}/go-build", "Downloads kept by a tool", "go build"), ("rebuild", "{local}/ms-playwright", "Browsers for tests", "npx playwright install"), ("rebuild", "{home}/.nuget/packages", "Downloads kept by a tool", "dotnet restore"),
                ("rebuild", "{local}/electron/Cache", "Downloads kept by a tool", "npm install"), ("rebuild", "{local}/electron-builder/Cache", "Downloads kept by a tool", "npm install"), ("decide", "{drive}/Windows.old", "The Windows from before the last big update", "")],
    "macos": [("rebuild", "{home}/Library/Developer/Xcode/DerivedData", "Result of a build", "build again"), ("rebuild", "{home}/Library/Developer/Xcode/iOS DeviceSupport", "Downloads kept by a tool", "plug the iPhone in"), ("back", "{home}/Library/Developer/CoreSimulator/Caches", "Cache of a tool", ""), ("decide", "{home}/.Trash", "The bin", ""),
              ("rebuild", "{home}/Library/pnpm/store", "Downloads kept by a tool", "pnpm install"), ("decide", "{home}/Library/Developer/Xcode/Archives", "Versions of apps already sent, needed to read their crashes", ""), ("decide", "{home}/Library/Developer/CoreSimulator/Devices", "Simulated iPhones", "")],
    "linux": [("back", "/var/cache/apt/archives", "Updates already installed", ""), ("back", "/var/log/journal", "Logs of the system", ""), ("back", "/tmp", TEMP, ""), ("back", "/var/tmp", TEMP, ""), ("decide", "{home}/.local/share/Trash", "The bin", ""),
              ("rebuild", "{home}/.local/share/pnpm/store", "Downloads kept by a tool", "pnpm install")],
    "all": [("rebuild", "{home}/.npm/_cacache", "Downloads kept by a tool", "npm install"), ("rebuild", "{home}/.gradle/caches", "Downloads kept by a tool", "build again"), ("rebuild", "{home}/.m2/repository", "Downloads kept by a tool", "build again"), ("rebuild", "{home}/.cargo/registry", "Downloads kept by a tool", "cargo build"),
            ("rebuild", "{home}/go/pkg/mod", "Downloads kept by a tool", "go build"), ("rebuild", "{home}/.pub-cache", "Downloads kept by a tool", "flutter pub get"), ("decide", "{home}/.cache/huggingface", "AI models", ""), ("decide", "{home}/.cache/whisper", "AI models", ""), ("decide", "{home}/.ollama/models", "AI models", ""), ("decide", "{home}/.lmstudio/models", "AI models", "")],
}
UNSURE = ("decide", None, "Looks like the result of a build, but nothing beside it proves it", "")
WEEK = 7 * 86400


def places(system):
    """{normal path: (level, None, what, how)}"""
    home = os.path.expanduser("~")
    v = {"home": home, "local": os.environ.get("LOCALAPPDATA", ""), "win": os.environ.get("WINDIR", ""), "drive": os.environ.get("SystemDrive", "")}
    r = {}
    for level, p, what, how in PLACES[system] + PLACES["all"]:
        p = p.format(**v)
        if not p.startswith("/") or system != "windows":
            r[os.path.normcase(os.path.normpath(p))] = (level, None, what, how)
    return r


def zones(system):
    """(folders of installed programs: project rules are off there, folders where programs keep their data)"""
    home, e, n = os.path.expanduser("~"), os.environ.get, lambda *x: tuple(os.path.normcase(os.path.normpath(p)) + os.sep for p in x if p)
    if system == "windows":
        data = n(e("LOCALAPPDATA"), e("APPDATA"), os.path.join(home, "AppData", "LocalLow"))
        return n(e("WINDIR"), e("ProgramFiles"), e("ProgramFiles(x86)"), e("ProgramData"), os.path.join(home, "scoop"), os.path.join(home, ".vscode"), os.path.join(home, ".cursor")) + data, data
    if system == "macos":
        data = n(home + "/Library/Caches", home + "/Library/Application Support", home + "/.cache")
        return n("/Applications", "/System", "/Library", "/usr", "/opt", home + "/Library", home + "/.vscode", home + "/.cursor", home + "/Applications"), data
    data = n(home + "/.cache", home + "/.config", "/var/cache", home + "/.local/share")
    return n("/usr", "/opt", "/lib", "/snap", "/var/lib", "/etc", home + "/.vscode-server", home + "/.vscode", home + "/.local", home + "/.nvm"), data


INSTALLED = re.compile(r"[\\/](site-packages|dist-packages|resources[\\/]app)([\\/]|$)", re.I)


class Rules:
    def __init__(self, system):
        self.places, (self.programs, self.data) = places(system), zones(system)

    def zone(self, path):
        """'' own work, 'data' data of programs, 'program' an installed program"""
        p = os.path.normcase(path) + os.sep
        return "data" if p.startswith(self.data) else "program" if p.startswith(self.programs) or INSTALLED.search(p) else ""

    def of(self, name, path, beside, zone):
        """The rule of a folder, or None. beside: the lower case names around it."""
        r = self.places.get(os.path.normcase(path))
        if r:
            return r
        low = name.lower()
        if zone == "data":
            return APPDATA.get(low)
        r = PROJECT.get(low) if not zone else None
        if r and (r[1] is None or not beside.isdisjoint(r[1])):
            return r
        return UNSURE if r and low in ("build", "dist", "target") else None

    def again(self, path):
        """The same rule, for a folder already recognised during the walk."""
        try:
            beside = {x.lower() for x in os.listdir(os.path.dirname(path))}
        except OSError:
            beside = set()
        return self.of(os.path.basename(path), path, beside, self.zone(path))


def kept_by_git(path):
    """True when git keeps files of this folder: then it is somebody's work, whatever its name."""
    try:
        p = subprocess.run(["git", "-c", "safe.directory=*", "-C", os.path.dirname(path), "ls-files", "-z", "--", os.path.basename(path)], capture_output=True, timeout=20, check=False, **HIDDEN)
        return p.returncode == 0 and bool(p.stdout)
    except (OSError, subprocess.SubprocessError):
        return False


def linked(path, most=60000):
    """Share of the bytes that also live under another name outside this folder: deleting them frees nothing."""
    all_, two, n = 0, 0, 0
    seen = {}
    for d, _, fs in os.walk(path):
        for f in fs:
            try:
                s = os.stat(os.path.join(d, f), follow_symlinks=False)
            except OSError:
                continue
            n, all_ = n + 1, all_ + s.st_size
            if s.st_nlink > 1:
                k = (s.st_dev, s.st_ino)
                seen[k] = [seen.get(k, [0])[0] + 1, s.st_nlink, s.st_size]
        if n > most:
            break
    two = sum(z for a, b, z in seen.values() if a < b)
    return two / all_ if all_ else 0

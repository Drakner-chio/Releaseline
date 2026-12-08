"""Daily dependency check.

For every addon: which other addons it uses (TOC and .pkgmeta), whether those changed since
the last check, whether the addon's own tests still pass against their newest release, and
whether files copied from them (Gatherline's walking search) are behind."""
import base64
import fnmatch
import os
import re
import shutil
import subprocess

from . import versions

# Addon name or CurseForge slug -> where its source lives. Extend in config.json ("catalog").
CATALOG = {
    "shortestpathforever": "https://github.com/cjber/shortest-path-forever.git",
    "shortest-path-forever": "https://github.com/cjber/shortest-path-forever.git",
    "rxpguides": "https://github.com/RestedXP/RXPGuides.git",
    "restedxp-guide": "https://github.com/RestedXP/RXPGuides.git",
    "rxp-guides": "https://github.com/RestedXP/RXPGuides.git",
    "questiedb": "https://github.com/Questie/QuestieDB.git",
    "gathermate2": "https://github.com/Nevcairiel/GatherMate2.git",
    "gatherlite": "https://github.com/Wuild/GatherLite.git",
    "pawn": "https://github.com/VgerMods/Pawn.git",
    "naowhforever": "https://github.com/naowh-gaming/NaowhForever.git",
    "naowh-forever": "https://github.com/naowh-gaming/NaowhForever.git",
    "ellesmereui": "https://github.com/EllesmereGaming/EllesmereUI.git",
    "elvui": "https://github.com/tukui-org/ElvUI.git",
    "eui-restedxp": "https://github.com/Fr33noX/EUI-RestedXP.git",
    "gatherpathforever": "https://github.com/severd8/gatherpathforever.git",
}
# One mirror per source, however many names point at it
NAME_OF_URL = {}
for _k, _u in CATALOG.items():
    NAME_OF_URL.setdefault(_u, _k)

# Extra tests and copied files per addon (defaults; config.json can add more)
DEFAULT_EXTRAS = {
    "Gatherline": {
        "tests": [
            ["luajit", "tests/shared_data_spec.lua", "{dep:shortestpathforever}"],
            ["luajit", "tests/walk_spec.lua", "{dep:shortestpathforever}"],
        ],
        "copies": [{"files": "Routing/*.lua", "dep": "shortestpathforever", "upstream": "Routing"}],
    },
}
COPY_COMMIT = re.compile(r"\(commit ([0-9a-f]{7,40})\b")
TEST_TIMEOUT = 900


def norm(name):
    return re.sub(r"[^a-z0-9-]", "", (name or "").lower())


GIT_AUTH = []  # set by run(): token for the owner's private repositories, never written to disk


def git(args, cwd=None, timeout=600):
    r = subprocess.run(["git", *GIT_AUTH, *args], cwd=cwd, capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "git failed")
    return r.stdout.strip()


def clear_locks(path):
    """Lock files left behind by an interrupted git (restart, lost connection). Only one check runs
    at a time, so any lock found here is stale."""
    gitdir = os.path.join(path, ".git")
    for d, _, files in os.walk(gitdir):
        for f in files:
            if f.endswith(".lock"):
                try:
                    os.remove(os.path.join(d, f))
                except OSError:
                    pass


def sync(url, path, _retry=True):
    """Clone or update a full-history, blob-less mirror with a working tree.
    A mirror that git can't use any more is thrown away and cloned again once."""
    try:
        return _sync(url, path)
    except (RuntimeError, subprocess.TimeoutExpired):
        if not _retry:
            raise
        shutil.rmtree(path, ignore_errors=True)
        return sync(url, path, _retry=False)


def _sync(url, path):
    if os.path.isdir(os.path.join(path, ".git")):
        clear_locks(path)
        git(["fetch", "-q", "--tags", "--force", "--prune", "origin"], cwd=path)
    else:
        if os.path.exists(path):
            shutil.rmtree(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        git(["clone", "-q", "--filter=blob:none", url, path])
    try:
        return git(["symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"], cwd=path)
    except RuntimeError:
        git(["remote", "set-head", "origin", "--auto"], cwd=path)
        return git(["symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"], cwd=path)


STALE_TAG_DAYS = 14


def newest_release(path, head):
    """Newest version tag; the default branch if there is none, or if the project stopped tagging
    (its branch has moved on for weeks past the newest tag)."""
    tags = git(["tag", "--list"], cwd=path).split()
    best = versions.highest(tags)
    if not best:
        return head
    try:
        t_tag = int(git(["log", "-1", "--format=%ct", best], cwd=path))
        t_head = int(git(["log", "-1", "--format=%ct", head], cwd=path))
        if t_head - t_tag > STALE_TAG_DAYS * 86400:
            return head
    except (RuntimeError, ValueError):
        pass
    return best


def checkout(path, ref):
    clear_locks(path)
    git(["checkout", "-q", "--force", "--detach", ref], cwd=path)
    return git(["rev-parse", "--short", "HEAD"], cwd=path)


def deps_of(addon, catalog, own):
    """Normalised dependency names with a known source; own addons resolve to their repo."""
    names = []
    d = addon.get("deps", {})
    for key in ("toc_required", "toc_optional", "cf_required", "cf_optional"):
        for n in d.get(key, []):
            n = norm(n)
            if n and n not in names and n != norm(addon["name"]):
                names.append(n)
    known, unknown, seen_urls = {}, [], set()
    for n in names:
        url = catalog.get(n) or own.get(n)
        if not url:
            unknown.append(n)
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        known[NAME_OF_URL.get(url, n)] = url
    return known, unknown


def default_tests(path):
    tests = []
    if os.path.exists(os.path.join(path, "tests/run.lua")):
        tests.append(["lua5.1", "tests/run.lua"])
    if os.path.exists(os.path.join(path, "tests/run_tests.py")):
        tests.append(["python3", "-I", "tests/run_tests.py"])
    return tests


def run_test(cmd, cwd, dep_paths):
    args = []
    for a in cmd:
        m = re.fullmatch(r"\{dep:([\w-]+)\}", a)
        if m:
            p = dep_paths.get(m.group(1))
            if not p:
                return {"cmd": " ".join(cmd), "ok": None, "out": f"Abhängigkeit {m.group(1)} nicht verfügbar"}
            a = p
        args.append(a)
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=TEST_TIMEOUT)
        out = (r.stdout + r.stderr).strip()
        ok = r.returncode == 0 and not re.search(r"\b[1-9]\d* failed\b|FAILED", out)
        return {"cmd": " ".join(cmd), "ok": ok, "out": "\n".join(out.splitlines()[-12:])}
    except subprocess.TimeoutExpired:
        return {"cmd": " ".join(cmd), "ok": False, "out": "Zeitüberschreitung"}
    except FileNotFoundError as e:
        return {"cmd": " ".join(cmd), "ok": None, "out": f"Programm fehlt: {e.filename}"}


def check_copies(addon_path, copies, dep_paths, dep_refs):
    """Files copied from a dependency with '(commit abc1234)' in their header: has the original moved on?"""
    out = []
    for c in copies:
        upstream = dep_paths.get(c["dep"])
        if not upstream:
            continue
        for local in sorted(fnmatch.filter(_files(addon_path), c["files"])):
            with open(os.path.join(addon_path, local), encoding="utf-8", errors="replace") as f:
                head = "".join(f.readline() for _ in range(4))
            m = COPY_COMMIT.search(head)
            if not m:
                continue
            base = m.group(1)
            name = os.path.basename(local)
            up = f"{c['upstream'].rstrip('/')}/{name}"
            try:
                changed = subprocess.run(["git", "diff", "--quiet", base, "HEAD", "--", up], cwd=upstream).returncode == 1
                tag = git(["describe", "--tags", "--abbrev=0", base], cwd=upstream) if changed else None
            except (RuntimeError, OSError):
                changed, tag = None, None
            out.append({"file": local, "from": base, "from_tag": tag, "now": dep_refs.get(c["dep"]),
                        "behind": changed, "dep": c["dep"]})
    return out


def _files(root):
    out = []
    for d, _, fs in os.walk(root):
        if "/.git" in d:
            continue
        out += [os.path.relpath(os.path.join(d, f), root) for f in fs]
    return out


def commits_between(path, old, new, n=10):
    if not old or old == new:
        return []
    try:
        log = git(["log", "--oneline", "--no-decorate", f"-{n}", f"{old}..{new}"], cwd=path)
    except RuntimeError:
        return []
    return log.splitlines()


def run(addons, data_dir, state, config, token=""):
    """One full check. Returns the result; updates state['deps'] (last seen per dependency)."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    GIT_AUTH[:] = ["-c", f"http.https://github.com/{config.get('owner', '')}/.extraheader=Authorization: Basic {basic}"] if token else []
    catalog = {**CATALOG, **{norm(k): v for k, v in config.get("catalog", {}).items()}}
    own = {norm(a["name"]): f"https://github.com/{a['repo']}.git" for a in addons}
    extras = {**DEFAULT_EXTRAS, **config.get("extras", {})}
    seen = state.setdefault("deps", {})
    mirrors = os.path.join(data_dir, "mirrors")
    result = {"deps": {}, "addons": {}}

    wanted = {}
    per_addon = {}
    for a in addons:
        known, unknown = deps_of(a, catalog, own)
        per_addon[a["name"]] = (known, unknown)
        wanted.update(known)

    dep_paths, dep_refs = {}, {}
    for name, url in sorted(wanted.items()):
        path = os.path.join(mirrors, "deps", name)
        info = {"url": url}
        try:
            head = sync(url, path)
            ref = newest_release(path, head)
            sha = checkout(path, ref)
            last = seen.get(name, {})
            prev = last.get("ref")
            if prev and prev.startswith("origin/"):  # no version numbers: name the old state by its date
                prev = f"Stand vom {last['date']}" if last.get("date") else "letztem Check"
            info.update(ref=ref, sha=sha, previous=prev,
                        changed=bool(last) and last.get("sha") != sha,
                        commits=commits_between(path, last.get("sha"), sha))
            seen[name] = {"ref": ref, "sha": sha,
                          "date": git(["log", "-1", "--format=%cd", "--date=format:%d.%m.", "HEAD"], cwd=path)}
            dep_paths[name], dep_refs[name] = path, ref
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            info["error"] = f"Quelle nicht erreichbar: {e}"
        result["deps"][name] = info

    for a in addons:
        known, unknown = per_addon[a["name"]]
        path = os.path.join(mirrors, "addons", a["name"])
        r = {"deps": sorted(known), "no_source": unknown, "tests": [], "copies": []}
        try:
            sync(f"https://github.com/{a['repo']}.git", path)
            r["sha"] = checkout(path, f"origin/{a['branch']}")
            ex = extras.get(a["name"], {})
            for cmd in default_tests(path) + ex.get("tests", []):
                r["tests"].append(run_test(cmd, path, dep_paths))
            r["copies"] = check_copies(path, ex.get("copies", []), dep_paths, dep_refs)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            r["error"] = str(e)
        failed = [t for t in r["tests"] if t["ok"] is False]
        behind = [c for c in r["copies"] if c["behind"]]
        changed = [d for d in r["deps"] if result["deps"].get(d, {}).get("changed")]
        r["level"] = "error" if failed or r.get("error") else "warn" if behind else "info" if changed else "ok"
        r["summary"] = (
            f"{len(failed)} Test(s) schlagen fehl" if failed else
            f"Fehler: {r['error']}" if r.get("error") else
            f"{len(behind)} kopierte Datei(en) hinter {behind[0]['dep']} {behind[0]['now']}" if behind else
            "Abhängigkeiten geändert, Tests grün" if changed else
            "Alles in Ordnung")
        result["addons"][a["name"]] = r
    return result

"""Finding the addons and working out where each one stands on GitHub and CurseForge."""
import datetime as dt
import re

from . import changelog, curseforge, versions
from .github import GitHubError

TOC_FIELD = re.compile(r"^##\s*([\w-]+)\s*:\s*(.*?)\s*$", re.M)
WORKFLOW = "release.yml"
# Changes here never need a release of their own
ALWAYS_IGNORED = (".github/", ".gitignore", ".gitattributes", "CHANGELOG.md", "README.md", "LICENSE")
CF_GRACE_MINUTES = 30
LEVELS = {"ok": 0, "info": 1, "warn": 2, "error": 3}


def now():
    return dt.datetime.now(dt.timezone.utc)


def parse_time(text):
    if not text:
        return None
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def toc_fields(text):
    return {k: v for k, v in TOC_FIELD.findall(text or "")}


def pkgmeta_lists(text):
    """{'ignore': [...], 'required-dependencies': [...], ...} from a .pkgmeta (simple YAML lists)."""
    out, key = {}, None
    for line in (text or "").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([\w-]+):\s*(.*)$", line)
        if m:
            key = m.group(1)
            if m.group(2).strip():
                out[key] = m.group(2).strip()
                key = None
            else:
                out[key] = []
            continue
        m = re.match(r"^\s+-\s+(.+?)\s*(?:#.*)?$", line)
        if m and key and isinstance(out.get(key), list):
            out[key].append(m.group(1).strip().strip("\"'"))
    return out


def split_list(text):
    return [x.strip() for x in (text or "").split(",") if x.strip()]


# --- discovery ------------------------------------------------------------------------

def discover(gh, owner, only=None, skip=()):
    """Every repository of the owner with a .toc carrying X-Curse-Project-ID is an addon."""
    found = []
    for repo in gh.repos(owner):
        name = repo["name"]
        if repo.get("archived") or repo.get("fork") or name in skip:
            continue
        if only and name not in only:
            continue
        full, branch = repo["full_name"], repo.get("default_branch", "main")
        tocs = [f for f in gh.listing(full, "", branch) if f["name"].endswith(".toc")]
        if not tocs:
            continue
        toc = gh.file(full, tocs[0]["path"], branch) or ""
        fields = toc_fields(toc)
        cf = fields.get("X-Curse-Project-ID")
        if not cf:
            continue
        meta = pkgmeta_lists(gh.file(full, ".pkgmeta", branch) or "")
        found.append({
            "name": tocs[0]["name"][:-4],
            "repo": full,
            "branch": branch,
            "private": repo.get("private", False),
            "cf_id": cf.strip(),
            "toc": tocs[0]["path"],
            "deps": {
                "toc_required": split_list(fields.get("Dependencies") or fields.get("RequiredDeps")),
                "toc_optional": split_list(fields.get("OptionalDeps")),
                "cf_required": meta.get("required-dependencies") or [],
                "cf_optional": meta.get("optional-dependencies") or [],
            },
            "ignore": meta.get("ignore") or [],
        })
    return sorted(found, key=lambda a: a["name"].lower())


# --- status ---------------------------------------------------------------------------

def needs_release(path, ignore):
    if path.startswith(ALWAYS_IGNORED) or path in ALWAYS_IGNORED:
        return False
    for entry in ignore:
        entry = entry.rstrip("/")
        if path == entry or path.startswith(entry + "/"):
            return False
    return True


_upload_cache = {}  # run id -> {zip name: True/False}; finished runs never change


def uploads_of_run(gh, repo, run):
    """{zip: ok} for the CurseForge uploads the packager logged in a release run."""
    rid = run.get("id")
    if rid in _upload_cache:
        return _upload_cache[rid]
    log = gh.run_log(repo, rid) if rid and hasattr(gh, "run_log") else ""
    found = {}
    lines = [re.sub(r"^\S+Z ", "", l) for l in log.splitlines()]
    for i, line in enumerate(lines):
        m = re.match(r"Uploading (\S+\.zip)\b.*curseforge", line, re.I)  # not the GitHub upload
        if not m:
            continue
        rest = " ".join(lines[i + 1:i + 3])
        found[m.group(1)] = rest.lstrip().startswith("Success!")
    if run.get("status") == "completed":
        _upload_cache[rid] = found
    return found


def uploaded_to_cf(gh, repo, runs, tag):
    """True if a release run logged a successful CurseForge upload of this version, False if it
    logged a failed one, None if no run says anything about it."""
    verdict = None
    for run in runs:
        if run.get("status") != "completed":
            continue
        for zipname, ok in uploads_of_run(gh, repo, run).items():
            if f"-{tag}-" in zipname or zipname.endswith(f"-{tag}.zip"):
                if ok:
                    return True
                verdict = False
    return verdict


def problem(level, text, hint=None):
    return {"level": level, "text": text, "hint": hint}


def status(gh, cf, addon):
    repo, branch = addon["repo"], addon["branch"]
    out = {"name": addon["name"], "repo": repo, "branch": branch, "cf_id": addon["cf_id"],
           "url": f"https://github.com/{repo}", "cf_url": f"https://www.curseforge.com/projects/{addon['cf_id']}",
           "problems": [], "checked": now().isoformat()}
    P = out["problems"]

    # GitHub
    tags = [t["name"] for t in gh.tags(repo)]
    version_tags = [t for t in tags if versions.parse(t)]
    last_tag = versions.highest(version_tags)
    releases = [{"tag": r["tag_name"], "date": r.get("published_at") or r.get("created_at"),
                 "pre": r.get("prerelease", False), "draft": r.get("draft", False), "url": r.get("html_url")}
                for r in gh.releases(repo)]
    releases = [r for r in releases if not r["draft"]]
    text = gh.file(repo, "CHANGELOG.md", branch) or ""
    top = changelog.top_version(text)
    pending = changelog.unreleased(text)
    out.update(last_tag=last_tag, changelog_top=top, changelog_unreleased=bool(pending),
               releases=releases[:8])

    # Code since the last release
    commits, files = [], []
    if last_tag:
        cmp = gh.compare(repo, last_tag, branch)
        if cmp:
            commits = [{"sha": c["sha"][:7], "msg": c["commit"]["message"].splitlines()[0],
                        "date": c["commit"]["committer"]["date"]} for c in cmp.get("commits", [])]
            files = [f["filename"] for f in cmp.get("files", [])]
    code = [f for f in files if needs_release(f, addon.get("ignore", []))]
    out.update(commits_since=commits[-15:][::-1], commit_count=len(commits), changed_files=code)

    # Release runs
    runs = gh.runs(repo, WORKFLOW, 5)
    out["runs"] = [{"status": r["status"], "conclusion": r.get("conclusion"), "date": r["created_at"],
                    "url": r["html_url"], "title": r.get("display_title"), "id": r.get("id")} for r in runs]
    if runs:
        r = runs[0]
        if r["status"] != "completed":
            P.append(problem("info", "Ein Release läuft gerade.", r["html_url"]))
        elif r.get("conclusion") == "failure":
            P.append(problem("error", "Der letzte Release-Lauf ist fehlgeschlagen (meist falsche oder schon vergebene Nummer).", r["html_url"]))

    # Numbers going down: the newest release has a lower number than one before it
    dated = sorted([r for r in releases if versions.parse(r["tag"])], key=lambda r: r["date"] or "")
    seen_max = versions.highest([r["tag"] for r in dated])
    if dated and seen_max and versions.key(dated[-1]["tag"]) < versions.key(seen_max):
        wrong = [r["tag"] for r in dated if r["date"] and dated[-1]["date"] and
                 versions.key(r["tag"]) < versions.key(seen_max) and
                 r["date"] > next(x["date"] for x in dated if x["tag"] == seen_max)]
        P.append(problem("error", f"{', '.join(wrong)} kam nach {seen_max}, hat aber eine kleinere Nummer.",
                         f"Wahrscheinlich vertippt. Nächstes Release mit einer Nummer über {versions.clean(seen_max)}."))
    # The highest number by date, not by tag: a typo'd 0.4.2 after 1.11.0 still means 1.11.x is next
    if seen_max and (not last_tag or versions.key(seen_max) > versions.key(last_tag)):
        last_tag = seen_max
        out["last_tag"] = last_tag

    # Changelog vs. releases
    ahead = top and (not last_tag or versions.key(top) > versions.key(last_tag))
    if last_tag and text and not ahead and not changelog.has(text, last_tag) and versions.parse(last_tag)[3] == 2:
        P.append(problem("warn", f"Im Changelog fehlt ein Abschnitt für {versions.clean(last_tag)}.",
                         "Auf CurseForge steht dann der Text der Version davor."))

    if code:
        if ahead:
            P.append(problem("warn", f"Fertig für {top}: {len(commits)} Commit(s) seit {last_tag}, noch nicht released."))
            suggestion = top
        elif pending:
            P.append(problem("warn", f"{len(commits)} Commit(s) seit {last_tag} noch nicht released (im Changelog unter „Unreleased“)."))
            suggestion = versions.bump(last_tag)
        else:
            P.append(problem("warn", f"{len(commits)} Commit(s) mit Code seit {last_tag}, aber kein neuer Changelog-Eintrag."))
            suggestion = versions.bump(last_tag)
    else:
        suggestion = versions.bump(last_tag) if last_tag else (top or "0.1.0")
        if ahead and last_tag:
            P.append(problem("warn", f"Changelog steht auf {top}, released ist {versions.clean(last_tag)}, ohne Code danach.",
                             f"{top} ist vermutlich unter falscher Nummer rausgegangen. Nächstes Mal "
                             f"{versions.bump(top)} nehmen."))
            suggestion = versions.bump(top)
        elif files and not code:
            out["only_docs"] = True
    if suggestion and last_tag and versions.key(suggestion) <= versions.key(last_tag):
        suggestion = versions.bump(last_tag)
    out["next_version"] = versions.clean(suggestion) if suggestion else None

    # CurseForge
    try:
        files_cf = cf.files(addon["cf_id"], 10)
        out["cf_files"] = files_cf
        newest = next((r for r in releases if versions.parse(r["tag"])), None)
        if newest and not curseforge.has_version(files_cf, newest["tag"]):
            t = parse_time(newest["date"])
            age = (now() - t).total_seconds() / 60 if t else 9999
            # The list of CurseForge files can lag behind (CFWidget caches); the release run's own log
            # says whether the upload went through.
            uploaded = uploaded_to_cf(gh, repo, runs, newest["tag"])
            if uploaded:
                out["cf_uploaded"] = newest["tag"]
                if age > 24 * 60 and getattr(cf, "api_key", "") :
                    P.append(problem("warn", f"{newest['tag']} wurde zu CurseForge hochgeladen, ist dort aber nach einem Tag noch nicht sichtbar.",
                                     "Im CurseForge-Autorenbereich unter Files nachsehen (Prüfung?)."))
            elif uploaded is False:
                P.append(problem("error", f"Der Upload von {newest['tag']} zu CurseForge ist fehlgeschlagen.",
                                 "Im Release-Lauf steht der Grund (oft .pkgmeta oder Spielversion)."))
            elif age < CF_GRACE_MINUTES:
                P.append(problem("info", f"{newest['tag']} ist auf GitHub, CurseForge verarbeitet es noch."))
            elif not files_cf:
                P.append(problem("warn", f"Auf CurseForge ist noch keine Datei sichtbar, obwohl {newest['tag']} released wurde.",
                                 "Neue Projekte warten auf die Freigabe durch CurseForge (Autorenbereich → Files)."))
            else:
                P.append(problem("warn", f"{newest['tag']} ist auf GitHub released, ob es auf CurseForge ist, ist unklar.",
                                 "Kein Release-Lauf dazu gefunden; im CurseForge-Autorenbereich unter Files nachsehen."))
        elif not files_cf:
            P.append(problem("warn", "Auf CurseForge ist noch keine Datei sichtbar."))
    except curseforge.CurseForgeError as e:
        out["cf_files"] = None
        out["cf_error"] = str(e)

    out["level"] = max((p["level"] for p in P), key=LEVELS.get, default="ok")
    out["release_ready"] = bool(code)
    return out


def safe_status(gh, cf, addon, previous=None):
    """Status of one addon; on a network problem the last good status stays, marked as old."""
    try:
        return status(gh, cf, addon)
    except (GitHubError, OSError) as e:
        if previous and previous.get("releases") is not None:
            old = dict(previous)
            old["stale"] = str(e)
            return old
        return {"name": addon["name"], "repo": addon["repo"], "level": "error",
                "url": f"https://github.com/{addon['repo']}", "cf_url": f"https://www.curseforge.com/projects/{addon['cf_id']}",
                "problems": [problem("error", str(e))], "checked": now().isoformat()}

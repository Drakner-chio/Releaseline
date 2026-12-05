"""Starting a release: check the number first, then run the addon's own release workflow."""
from . import versions
from .addons import WORKFLOW
from .github import GitHubError


def validate(st, version):
    """(errors, warnings) for releasing `version` of an addon with status `st`."""
    errors, warnings = [], []
    v = (version or "").strip().lstrip("vV")
    if not versions.INPUT_RE.match(v):
        errors.append("Die Nummer muss wie 1.2.3 oder 1.2.3-beta2 aussehen.")
        return v, errors, warnings
    last = st.get("last_tag")
    if last and versions.key(v) <= versions.key(last):
        errors.append(f"{v} ist nicht größer als die letzte Version {versions.clean(last)}.")
    if any(versions.same(r["tag"], v) for r in st.get("releases", [])):
        errors.append(f"{v} gibt es schon.")
    top = st.get("changelog_top")
    if top and not versions.same(top, v) and not st.get("changelog_unreleased"):
        warnings.append(f"Im Changelog steht {top} ganz oben, nicht {v}. CurseForge zeigt dann den alten Text.")
    if not top:
        warnings.append("Kein Changelog-Eintrag gefunden.")
    if not st.get("changed_files") and not (top and last and versions.key(top) > versions.key(last)):
        warnings.append(f"Seit {versions.clean(last) if last else 'dem letzten Release'} hat sich am Addon-Code nichts geändert.")
    if last and versions.parse(v) and versions.parse(last):
        a, b = versions.parse(v), versions.parse(last)
        if a[0] > b[0] + 1 or (a[0] == b[0] and a[1] > b[1] + 1):
            warnings.append(f"Großer Sprung von {versions.clean(last)} auf {v} – vertippt?")
    if any(r["status"] != "completed" for r in st.get("runs", [])[:1]):
        errors.append("Es läuft schon ein Release für dieses Addon.")
    return v, errors, warnings


def start(gh, st, version, confirmed=False):
    v, errors, warnings = validate(st, version)
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings}
    if warnings and not confirmed:
        return {"ok": False, "confirm": True, "warnings": warnings, "version": v}
    try:
        gh.dispatch(st["repo"], WORKFLOW, st.get("branch", "main"), {"version": v})
    except GitHubError as e:
        hint = " Der Token braucht „Actions: Read and write“." if e.status in (403, 404) else ""
        return {"ok": False, "errors": [f"Konnte den Release nicht starten: {e}.{hint}"]}
    return {"ok": True, "version": v,
            "url": f"https://github.com/{st['repo']}/actions/workflows/{WORKFLOW}"}

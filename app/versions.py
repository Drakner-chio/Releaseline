"""Version numbers as the addons use them: 1.11.0, v0.3.0-beta2, 0.1.0-alpha1."""
import re

VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-(alpha|beta)(\d*))?$", re.I)
VERSION_PREFIX = re.compile(r"v?\d+\.\d+\.\d+(?:-(?:alpha|beta)\d*)?(?![\d.])", re.I)
# What the release workflows accept as input (no leading v)
INPUT_RE = re.compile(r"^\d+\.\d+\.\d+(?:-(?:alpha|beta)\d*)?$")
STAGE = {"alpha": 0, "beta": 1, None: 2}


def parse(text):
    """'v1.2.3-beta2' -> (1, 2, 3, stage, n) or None for anything else (uploader-latest, ...)."""
    if not text:
        return None
    m = VERSION_RE.match(text.strip())
    if not m:
        return None
    major, minor, patch, stage, n = m.groups()
    stage = stage.lower() if stage else None
    return (int(major), int(minor), int(patch), STAGE[stage], int(n) if n else 0)


def key(text):
    """Sort key; things that aren't versions sort below every version."""
    p = parse(text)
    return p if p else (-1, -1, -1, -1, -1)


def clean(text):
    """'v1.2.3' -> '1.2.3'."""
    return text.strip()[1:] if text and text.strip()[:1] in ("v", "V") else (text or "").strip()


def is_prerelease(text):
    p = parse(text)
    return bool(p) and p[3] < 2


def highest(texts):
    vs = [t for t in texts if parse(t)]
    return max(vs, key=key) if vs else None


def bump(text):
    """The next number after a released version.

    1.11.0 -> 1.11.1, 0.3.0-beta2 -> 0.3.0-beta3, 0.1.0-beta -> 0.1.0-beta2."""
    p = parse(text)
    if not p:
        return "0.1.0"
    major, minor, patch, stage, n = p
    if stage < 2:
        name = "alpha" if stage == 0 else "beta"
        return f"{major}.{minor}.{patch}-{name}{max(n, 1) + 1}"
    return f"{major}.{minor}.{patch + 1}"


def same(a, b):
    pa, pb = parse(a), parse(b)
    return pa is not None and pa == pb

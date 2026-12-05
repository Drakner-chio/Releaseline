"""Reading the addons' CHANGELOG.md: which versions have a section, what is still unreleased."""
import re

from . import versions

HEADING = re.compile(r"^##\s+(.+?)\s*$")
VERSION_IN = re.compile(r"v?\d+\.\d+\.\d+(?:-(?:alpha|beta)\d*)?", re.I)


def sections(text):
    """[(title, version or None, body)] in file order. 'Unreleased' has version None."""
    out, title, body = [], None, []
    for line in (text or "").splitlines():
        m = HEADING.match(line)
        if m:
            if title is not None:
                out.append((title, _version(title), "\n".join(body).strip()))
            title, body = m.group(1), []
        elif title is not None:
            body.append(line)
    if title is not None:
        out.append((title, _version(title), "\n".join(body).strip()))
    return out


def _version(title):
    m = VERSION_IN.search(title)
    return versions.clean(m.group(0)) if m else None


def top_version(text):
    """The newest version with its own section (the first one in the file)."""
    for _, v, _ in sections(text):
        if v:
            return v
    return None


def unreleased(text):
    """Body of an 'Unreleased' section, if it has content."""
    for title, v, body in sections(text):
        if v is None and title.lower().startswith(("unreleased", "unveröffentlicht")) and body:
            return body
    return None


def has(text, version):
    return any(v and versions.same(v, version) for _, v, _ in sections(text))


def body_of(text, version):
    for _, v, body in sections(text):
        if v and versions.same(v, version):
            return body
    return None

"""Discord messages for new problems (each problem only once until it is gone)."""
import hashlib
import json
import urllib.request


def fingerprint(addon, text):
    return hashlib.sha1(f"{addon}|{text}".encode()).hexdigest()[:16]


def new_problems(statuses, check, state):
    """Problems worth a message that weren't sent before. Updates state['notified']."""
    current = {}
    for st in statuses:
        for p in st.get("problems", []):
            if p["level"] in ("warn", "error"):
                current[fingerprint(st["name"], p["text"])] = f"**{st['name']}**: {p['text']}"
    for name, r in (check or {}).get("addons", {}).items():
        if r.get("level") in ("warn", "error"):
            current[fingerprint(name, r["summary"])] = f"**{name}** (Abhängigkeiten): {r['summary']}"
    sent = set(state.get("notified", []))
    fresh = [msg for fp, msg in current.items() if fp not in sent]
    state["notified"] = sorted(current)  # solved problems drop out and can be sent again later
    return fresh


def send(webhook, lines, title="Releaseline", url=None, opener=None):
    if not webhook or not lines:
        return False
    body = "\n".join(f"• {l}" for l in lines[:20])
    if url:
        body += f"\n<{url}>"
    data = json.dumps({"username": "Releaseline", "content": f"**{title}**\n{body}"[:1990]}).encode()
    req = urllib.request.Request(webhook, data=data, headers={"Content-Type": "application/json",
                                                              "User-Agent": "Releaseline"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=20):
            return True
    except OSError:
        return False

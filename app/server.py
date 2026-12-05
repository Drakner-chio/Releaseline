"""Releaseline: one page for all addons – GitHub, CurseForge, releases, dependency check."""
import base64
import datetime as dt
import hmac
import json
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

from . import addons, deps, notify, release
from .curseforge import CurseForge
from .github import GitHub, GitHubError

STATIC = os.path.join(os.path.dirname(__file__), "static")


def env(name, default=""):
    return os.environ.get(name, default).strip()


class Core:
    def __init__(self, data_dir=None, gh=None, cf=None):
        self.data = data_dir or env("DATA_DIR", "/data")
        os.makedirs(self.data, exist_ok=True)
        self.config = self._load("config.json", {})
        self.owner = env("GITHUB_OWNER") or self.config.get("owner") or "Drakner-chio"
        self.config["owner"] = self.owner
        self.token = env("GITHUB_TOKEN")
        self.gh = gh or GitHub(self.token)
        self.cf = cf or CurseForge(env("CF_API_KEY"))
        self.webhook = env("DISCORD_WEBHOOK")
        self.public_url = env("PUBLIC_URL")
        self.tz = ZoneInfo(env("TZ", "Europe/Berlin") or "Europe/Berlin")
        self.state = self._load("state.json", {})
        self.lock = threading.RLock()
        self.busy = {"refresh": False, "check": False}
        self.addons = self.state.get("addons", [])
        self.statuses = self.state.get("statuses", [])
        self.last_error = None

    # --- persistence --------------------------------------------------------------
    def _load(self, name, default):
        try:
            with open(os.path.join(self.data, name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def save(self):
        with self.lock:
            self.state["addons"], self.state["statuses"] = self.addons, self.statuses
            tmp = os.path.join(self.data, "state.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=1)
            os.replace(tmp, os.path.join(self.data, "state.json"))

    # --- work ---------------------------------------------------------------------
    def refresh(self, rediscover=False):
        if self.busy["refresh"]:
            return
        self.busy["refresh"] = True
        try:
            age = time.time() - self.state.get("discovered_at", 0)
            if rediscover or not self.addons or age > 3600:
                try:
                    self.addons = addons.discover(self.gh, self.owner, self.config.get("only"), self.config.get("skip", []))
                    self.state["discovered_at"] = time.time()
                except (GitHubError, OSError):
                    if not self.addons:
                        raise  # nothing known yet: show the error; otherwise keep the list we have
            before = {s["name"]: s for s in self.statuses}
            self.statuses = [addons.safe_status(self.gh, self.cf, a, before.get(a["name"])) for a in self.addons]
            self.state["refreshed_at"] = time.time()
            self.last_error = None
            self._notify()
        except Exception as e:  # keep the server alive whatever GitHub says
            self.last_error = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        finally:
            self.busy["refresh"] = False
            self.save()

    def check(self):
        if self.busy["check"]:
            return
        self.busy["check"] = True
        try:
            if not self.addons:
                self.refresh(rediscover=True)
            result = deps.run(self.addons, self.data, self.state, self.config, self.token)
            result["at"] = time.time()
            self.state["check"] = result
            self.state["checked_day"] = dt.datetime.now(self.tz).date().isoformat()
            self._notify()
        except Exception as e:
            self.last_error = f"Abhängigkeits-Check: {type(e).__name__}: {e}"
            traceback.print_exc()
        finally:
            self.busy["check"] = False
            self.save()

    def _notify(self):
        lines = notify.new_problems(self.statuses, self.state.get("check"), self.state)
        if lines:
            notify.send(self.webhook, lines, url=self.public_url or None)

    def start_release(self, name, version, confirmed):
        st = next((s for s in self.statuses if s["name"] == name), None)
        if not st:
            return {"ok": False, "errors": [f"Addon {name} unbekannt."]}
        if not self.token:
            return {"ok": False, "errors": ["Kein GitHub-Token eingetragen (GITHUB_TOKEN)."]}
        res = release.start(self.gh, st, version, confirmed)
        if res.get("ok"):
            self.state.setdefault("history", []).insert(0, {"addon": name, "version": res["version"], "at": time.time()})
            self.state["history"] = self.state["history"][:50]
            self.save()
            threading.Timer(45, self.refresh).start()
            threading.Timer(240, self.refresh).start()
        return res

    def snapshot(self):
        return {
            "owner": self.owner,
            "addons": self.statuses,
            "check": self.state.get("check"),
            "refreshed_at": self.state.get("refreshed_at"),
            "busy": self.busy,
            "error": self.last_error,
            "history": self.state.get("history", [])[:10],
            "setup": {"token": bool(self.token), "cf_key": bool(env("CF_API_KEY")),
                      "discord": bool(self.webhook), "rate_left": self.gh.rate_left,
                      "check_hour": int(env("CHECK_HOUR", "6") or 6)},
        }

    # --- schedule -----------------------------------------------------------------
    def loop(self):
        refresh_every = max(5, int(env("REFRESH_MINUTES", "15") or 15)) * 60
        check_hour = int(env("CHECK_HOUR", "6") or 6)
        self.refresh(rediscover=True)
        last = time.time()
        while True:
            time.sleep(30)
            nowl = dt.datetime.now(self.tz)
            if check_hour >= 0 and nowl.hour >= check_hour and self.state.get("checked_day") != nowl.date().isoformat():
                self.check()
            if time.time() - last >= refresh_every:
                self.refresh()
                last = time.time()


def make_handler(core, password):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Releaseline"

        def log_message(self, fmt, *args):
            if "/api/status" not in (args[0] if args else ""):
                super().log_message(fmt, *args)

        def _authed(self):
            if not password:
                return True
            h = self.headers.get("Authorization", "")
            if h.startswith("Basic "):
                try:
                    _, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                    if hmac.compare_digest(pw, password):
                        return True
                except ValueError:
                    pass
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Releaseline"')
            self.end_headers()
            return False

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _file(self, name, ctype):
            try:
                with open(os.path.join(STATIC, name), "rb") as f:
                    body = f.read()
            except OSError:
                return self._json({"error": "not found"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                return self._json({"ok": True})
            if not self._authed():
                return
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                return self._file("index.html", "text/html; charset=utf-8")
            if path == "/icon.png":
                return self._file("icon.png", "image/png")
            if path == "/api/status":
                return self._json(core.snapshot())
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            if not self._authed():
                return
            if self.headers.get("X-Releaseline") != "1":  # a page elsewhere can't set this header
                return self._json({"error": "forbidden"}, 403)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except ValueError:
                return self._json({"error": "bad json"}, 400)
            path = self.path.split("?")[0]
            if path == "/api/refresh":
                threading.Thread(target=core.refresh, kwargs={"rediscover": True}, daemon=True).start()
                return self._json({"ok": True})
            if path == "/api/check":
                threading.Thread(target=core.check, daemon=True).start()
                return self._json({"ok": True})
            if path == "/api/release":
                return self._json(core.start_release(body.get("addon"), body.get("version"), bool(body.get("confirmed"))))
            self._json({"error": "not found"}, 404)

    return Handler


def main():
    core = Core()
    threading.Thread(target=core.loop, daemon=True).start()
    port = int(env("PORT", "8790") or 8790)
    srv = ThreadingHTTPServer(("0.0.0.0", port), make_handler(core, env("PASSWORD")))
    print(f"Releaseline on :{port} for {core.owner} (token: {'yes' if core.token else 'no'})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

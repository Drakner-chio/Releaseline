"""Files of a CurseForge project.

Without a key: CFWidget (api.cfwidget.com), a free public mirror of CurseForge project data,
then the JSON the CurseForge website loads (often blocked from servers). With a CurseForge Core
API key (on application at CurseForge) the official API."""
import json
import urllib.error
import urllib.request

from . import versions

CORE = "https://api.curseforge.com/v1"
SITE = "https://www.curseforge.com/api/v1"
WIDGET = "https://api.cfwidget.com"
RELEASE_TYPE = {1: "release", 2: "beta", 3: "alpha"}


class CurseForgeError(Exception):
    pass


class CurseForge:
    def __init__(self, api_key="", opener=None):
        self.api_key = api_key
        self.open = opener or urllib.request.urlopen

    def _get(self, url, headers):
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": "Mozilla/5.0 Releaseline", **headers})
        try:
            with self.open(req, timeout=30) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            if e.code == 403 and not self.api_key:
                raise CurseForgeError("CurseForge blockt die Abfrage vom Server.") from None
            if e.code == 403:
                raise CurseForgeError("CurseForge lehnt den API-Schlüssel ab.") from None
            raise CurseForgeError(f"CurseForge antwortet mit Fehler {e.code}.") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise CurseForgeError(f"CurseForge nicht erreichbar: {e}") from None

    def files(self, project_id, n=10):
        """[{name, date, type}] newest first. Files still in moderation are not listed."""
        if self.api_key:
            data = self._get(f"{CORE}/mods/{project_id}/files?pageSize={n}&index=0",
                             {"x-api-key": self.api_key})
            items = sorted(data.get("data", []), key=lambda f: f.get("fileDate", ""), reverse=True)
            return [{"name": f.get("displayName") or f.get("fileName"), "date": f.get("fileDate", ""),
                     "type": RELEASE_TYPE.get(f.get("releaseType"), "?"), "downloads": f.get("downloadCount")}
                    for f in items[:n]]
        try:
            data = self._get(f"{WIDGET}/{project_id}", {})
            if "files" not in data:
                raise CurseForgeError(data.get("error") or "CFWidget kennt das Projekt noch nicht (kommt nach ein paar Minuten).")
            items = sorted(data["files"], key=lambda f: f.get("uploaded_at", ""), reverse=True)
            return [{"name": f.get("display") or f.get("name"), "date": f.get("uploaded_at", ""),
                     "type": f.get("type", "?"), "downloads": f.get("downloads")} for f in items[:n]]
        except CurseForgeError as widget_error:
            try:
                data = self._get(f"{SITE}/mods/{project_id}/files?pageIndex=0&pageSize={n}"
                                 "&sort=dateCreated&sortDescending=true&removeAlphas=false", {})
            except CurseForgeError:
                raise widget_error from None
        return [{"name": f.get("displayName") or f.get("fileName"), "date": f.get("dateCreated", ""),
                 "type": RELEASE_TYPE.get(f.get("releaseType"), "?"), "downloads": f.get("totalDownloads")}
                for f in data.get("data", [])]


def has_version(files, version):
    """CurseForge names files like 'v1.11.0-forever' or 'v0.3.0-beta2-forever'."""
    for f in files:
        m = versions.VERSION_PREFIX.match((f.get("name") or "").strip())
        if m and versions.same(m.group(0), version):
            return True
    return False

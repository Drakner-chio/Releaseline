"""Small GitHub REST client (no GraphQL, no extra packages)."""
import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"


class GitHubError(Exception):
    def __init__(self, status, message):
        super().__init__(f"GitHub {status}: {message}")
        self.status = status


class GitHub:
    def __init__(self, token="", api=API, opener=None):
        self.token = token
        self.api = api.rstrip("/")
        self.open = opener or urllib.request.urlopen
        self.rate_left = None

    def request(self, method, path, body=None, raw=False):
        url = path if path.startswith("http") else self.api + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "Releaseline")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for attempt in range(4):
            try:
                with self.open(req, timeout=30) as resp:
                    left = resp.headers.get("X-RateLimit-Remaining")
                    if left is not None:
                        self.rate_left = int(left)
                    payload = resp.read()
                break
            except urllib.error.HTTPError as e:
                if e.code in (500, 502, 503, 504) and attempt < 3 and method == "GET":
                    time.sleep(2 * (attempt + 1))
                    continue
                try:
                    msg = json.loads(e.read() or b"{}").get("message", e.reason)
                except ValueError:
                    msg = e.reason
                raise GitHubError(e.code, msg) from None
            except (urllib.error.URLError, OSError) as e:
                # connection reset, timeout, DNS hiccup: try again, then give up for this call
                if attempt < 3 and method == "GET":
                    time.sleep(2 * (attempt + 1))
                    continue
                raise GitHubError(0, f"GitHub nicht erreichbar ({getattr(e, 'reason', e)})") from None
        if raw:
            return payload
        return json.loads(payload) if payload else None

    def get(self, path):
        return self.request("GET", path)

    def get_or_none(self, path):
        try:
            return self.get(path)
        except GitHubError as e:
            if e.status in (404, 409):  # 409: empty repository
                return None
            raise

    # --- what Releaseline needs -------------------------------------------------------

    def repos(self, owner):
        """All repositories of the owner; private ones too when the token is the owner's."""
        def pages(path):
            out, page = [], 1
            while page <= 10:
                sep = "&" if "?" in path else "?"
                batch = self.get(f"{path}{sep}per_page=100&page={page}")
                out += batch
                if len(batch) < 100:
                    break
                page += 1
            return out
        found = []
        if self.token:
            try:
                found = [r for r in pages("/user/repos?affiliation=owner")
                         if r["owner"]["login"].lower() == owner.lower()]
            except GitHubError:
                found = []
        return found or pages(f"/users/{owner}/repos")

    def file(self, repo, path, ref=None):
        """Text of a file, or None."""
        q = f"?ref={urllib.parse.quote(ref)}" if ref else ""
        data = self.get_or_none(f"/repos/{repo}/contents/{urllib.parse.quote(path)}{q}")
        if not data or isinstance(data, list) or "content" not in data:
            return None
        return base64.b64decode(data["content"]).decode("utf-8", "replace")

    def listing(self, repo, path="", ref=None):
        q = f"?ref={urllib.parse.quote(ref)}" if ref else ""
        sub = f"/{urllib.parse.quote(path)}" if path else ""
        data = self.get_or_none(f"/repos/{repo}/contents{sub}{q}")
        return data if isinstance(data, list) else []

    def tags(self, repo):
        out, page = [], 1
        while page <= 5:
            batch = self.get_or_none(f"/repos/{repo}/tags?per_page=100&page={page}") or []
            out += batch
            if len(batch) < 100:
                break
            page += 1
        return out

    def releases(self, repo, n=30):
        return self.get_or_none(f"/repos/{repo}/releases?per_page={n}") or []

    def compare(self, repo, base, head):
        return self.get_or_none(f"/repos/{repo}/compare/{urllib.parse.quote(base)}...{urllib.parse.quote(head)}")

    def runs(self, repo, workflow, n=5):
        data = self.get_or_none(f"/repos/{repo}/actions/workflows/{workflow}/runs?per_page={n}")
        return (data or {}).get("workflow_runs", [])

    def run_log(self, repo, run_id):
        """Plain text log of a workflow run's first job (GitHub redirects to a short-lived blob URL,
        which must not get our token)."""
        jobs = (self.get_or_none(f"/repos/{repo}/actions/runs/{run_id}/jobs") or {}).get("jobs", [])
        if not jobs:
            return ""
        req = urllib.request.Request(f"{self.api}/repos/{repo}/actions/jobs/{jobs[0]['id']}/logs")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("User-Agent", "Releaseline")
        if self.token:
            req.add_unredirected_header("Authorization", f"Bearer {self.token}")
        try:
            with self.open(req, timeout=60) as resp:
                return resp.read().decode("utf-8", "replace")
        except (urllib.error.URLError, OSError):
            return ""

    def dispatch(self, repo, workflow, ref, inputs):
        self.request("POST", f"/repos/{repo}/actions/workflows/{workflow}/dispatches",
                     {"ref": ref, "inputs": inputs})
        return time.time()

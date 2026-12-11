"""Rules of Releaseline, with cases taken from the real addons (Dec 2026)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import addons, changelog, curseforge, notify, release, versions  # noqa: E402


def iso(days_ago=0, minutes_ago=0):
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago, minutes=minutes_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGH:
    def __init__(self, tags, releases, changelog_text, compare=None, runs=None):
        self._tags, self._releases, self._cl = tags, releases, changelog_text
        self._compare, self._runs = compare, runs or []

    def tags(self, repo):
        return [{"name": t} for t in self._tags]

    def releases(self, repo, n=30):
        return [{"tag_name": t, "published_at": d, "prerelease": versions.is_prerelease(t), "draft": False,
                 "html_url": f"https://x/{t}"} for t, d in self._releases]

    def file(self, repo, path, ref=None):
        return self._cl if path == "CHANGELOG.md" else None

    def compare(self, repo, base, head):
        commits, files = self._compare or ([], [])
        return {"commits": [{"sha": "abcdef1234", "commit": {"message": m, "committer": {"date": iso()}}} for m in commits],
                "files": [{"filename": f} for f in files]}

    def runs(self, repo, wf, n=5):
        return self._runs


class FakeCF:
    def __init__(self, names):
        self.names = names

    def files(self, pid, n=10):
        return [{"name": x, "date": iso(), "type": "release"} for x in self.names]


ADDON = {"name": "X", "repo": "o/X", "branch": "main", "cf_id": "1", "ignore": ["docs", "tests", "README.md"]}


def texts(st):
    return [p["text"] for p in st["problems"]]


class Versions(unittest.TestCase):
    def test_order(self):
        self.assertGreater(versions.key("1.11.0"), versions.key("v0.4.2"))
        self.assertGreater(versions.key("0.3.0"), versions.key("0.3.0-beta2"))
        self.assertGreater(versions.key("0.3.0-beta2"), versions.key("0.3.0-alpha5"))
        self.assertEqual(versions.highest(["v0.4.2", "v1.11.0", "uploader-latest"]), "v1.11.0")

    def test_bump(self):
        self.assertEqual(versions.bump("v1.11.0"), "1.11.1")
        self.assertEqual(versions.bump("0.3.0-beta2"), "0.3.0-beta3")
        self.assertEqual(versions.bump("0.1.0-beta"), "0.1.0-beta2")

    def test_input(self):
        self.assertTrue(versions.INPUT_RE.match("1.2.3-beta2"))
        self.assertFalse(versions.INPUT_RE.match("v1.2"))


class Changelog(unittest.TestCase):
    TEXT = "# NameScore\n\n## Unreleased\n- new names\n\n## v1.1.1\n- fix\n\n## v1.1.0\n- x\n"

    def test_parse(self):
        self.assertEqual(changelog.top_version(self.TEXT), "1.1.1")
        self.assertEqual(changelog.unreleased(self.TEXT), "- new names")
        self.assertTrue(changelog.has(self.TEXT, "v1.1.0"))
        self.assertFalse(changelog.has(self.TEXT, "1.2.0"))
        self.assertEqual(changelog.top_version("## 0.1.0 – 2026-12-04\nErste Version."), "0.1.0")


class CurseForgeNames(unittest.TestCase):
    def test_match(self):
        files = [{"name": "v1.1.0-beta2-forever"}, {"name": "v0.22.0-forever"}]
        self.assertTrue(curseforge.has_version(files, "v0.22.0"))
        self.assertFalse(curseforge.has_version(files, "1.1.0"))
        self.assertTrue(curseforge.has_version(files, "1.1.0-beta2"))


class Status(unittest.TestCase):
    def test_gatherline_typo_release(self):
        """1.11.0, then 0.4.1 and 0.4.2 by mistake; 0.4.2 never shows on CurseForge."""
        gh = FakeGH(["v1.11.0", "v0.4.1", "v0.4.2"],
                    [("v0.4.2", iso(2)), ("v0.4.1", iso(2, 8)), ("v1.11.0", iso(3))],
                    "## v1.11.0\n- map\n", (["Walking search 1.51.5"], ["Routing/PathGrid.lua"]))
        st = addons.status(gh, FakeCF(["v1.11.0-forever"]), ADDON)
        t = " | ".join(texts(st))
        self.assertIn("kleinere Nummer", t)
        self.assertIn("auf CurseForge ist, ist unklar", t)
        self.assertIn("kein neuer Changelog-Eintrag", t)
        self.assertEqual(st["next_version"], "1.11.1")
        self.assertEqual(st["level"], "error")

    def test_heatline_released_under_old_number(self):
        gh = FakeGH(["v0.2.1", "v0.2.2"], [("v0.2.2", iso(0, 60)), ("v0.2.1", iso(4))],
                    "## 0.4.0\n- a\n## 0.3.0\n- b\n## 0.2.0\n- c\n")
        st = addons.status(gh, FakeCF(["v0.2.2-forever"]), ADDON)
        self.assertTrue(any("ohne Code danach" in x for x in texts(st)))
        self.assertEqual(st["next_version"], "0.4.1")

    def test_namescore_unreleased_and_missing_section(self):
        gh = FakeGH(["v1.1.1", "v1.2.0"], [("v1.2.0", iso(1)), ("v1.1.1", iso(18))], Changelog.TEXT,
                    (["names"], ["Locale.lua", "discord-bot/web.py", "docs/a.md"]))
        meta = dict(ADDON, ignore=["discord-bot", "docs"])
        st = addons.status(gh, FakeCF(["v1.2.0-forever"]), meta)
        t = " | ".join(texts(st))
        self.assertIn("fehlt ein Abschnitt für 1.2.0", t)
        self.assertIn("Unreleased", t)
        self.assertEqual(st["changed_files"], ["Locale.lua"])
        self.assertEqual(st["next_version"], "1.2.1")

    def test_ready_from_changelog(self):
        gh = FakeGH(["v0.1.0-beta1"], [("v0.1.0-beta1", iso(1))], "## 0.1.0-beta2\n- fix\n## 0.1.0\n- first\n",
                    (["fix"], ["RXP.lua", "tests/tests.lua"]))
        st = addons.status(gh, FakeCF([]), ADDON)
        t = " | ".join(texts(st))
        self.assertIn("Fertig für 0.1.0-beta2", t)
        self.assertIn("noch keine Datei sichtbar", t)
        self.assertEqual(st["next_version"], "0.1.0-beta2")

    def test_docs_only_is_fine(self):
        gh = FakeGH(["v0.4.4"], [("v0.4.4", iso(1))], "## 0.4.4\n- x\n", (["docs"], ["docs/curseforge.md", "README.md"]))
        st = addons.status(gh, FakeCF(["v0.4.4-forever"]), ADDON)
        self.assertEqual(st["level"], "ok")
        self.assertFalse(st["release_ready"])

    def test_fresh_release_not_yet_on_cf_is_info(self):
        gh = FakeGH(["v0.4.4", "v0.4.5"], [("v0.4.5", iso(0, 5)), ("v0.4.4", iso(1))], "## 0.4.5\n- x\n")
        st = addons.status(gh, FakeCF(["v0.4.4-forever"]), ADDON)
        self.assertEqual(st["level"], "info")

    def test_failed_run(self):
        gh = FakeGH(["v1.0.0"], [("v1.0.0", iso(1))], "## 1.0.0\n- x\n",
                    runs=[{"status": "completed", "conclusion": "failure", "created_at": iso(), "html_url": "u"}])
        st = addons.status(gh, FakeCF(["v1.0.0-forever"]), ADDON)
        self.assertEqual(st["level"], "error")


class UploadFromRunLog(unittest.TestCase):
    """The CurseForge file list can lag (CFWidget caches); the release run's log decides."""
    LOG_OK = ("2026-12-11T13:04:40Z Uploading GearShare-v0.5.0-forever.zip (1.60.1 release) to https://wow.curseforge.com/projects/1\n"
              "2026-12-11T13:04:41Z Success!\n2026-12-11T13:04:42Z Uploading GearShare-v0.5.0-forever.zip... Success!\n")
    LOG_BAD = ("2026-12-11T13:04:40Z Uploading GearShare-v0.5.0-forever.zip (1.60.1 release) to https://wow.curseforge.com/projects/1\n"
               "2026-12-11T13:04:41Z Error! (400) {\"errorMessage\": \"invalid slug\"}\n"
               "2026-12-11T13:04:42Z Uploading GearShare-v0.5.0-forever.zip... Success!\n")

    def gh(self, log, rid):
        gh = FakeGH(["v0.4.1", "v0.5.0"], [("v0.5.0", iso(0, 120)), ("v0.4.1", iso(3))], "## v0.5.0\n- x\n",
                    runs=[{"id": rid, "status": "completed", "conclusion": "success", "created_at": iso(0, 121), "html_url": "u"}])
        gh.run_log = lambda repo, run_id: log
        return gh

    def test_uploaded_but_list_stale(self):
        st = addons.status(self.gh(self.LOG_OK, 901), FakeCF(["v0.4.1-forever"]), ADDON)
        self.assertEqual(st["level"], "ok")
        self.assertEqual(st["cf_uploaded"], "v0.5.0")

    def test_upload_failed(self):
        st = addons.status(self.gh(self.LOG_BAD, 902), FakeCF(["v0.4.1-forever"]), ADDON)
        self.assertEqual(st["level"], "error")
        self.assertTrue(any("fehlgeschlagen" in t for t in texts(st)))

    def test_no_run_found(self):
        st = addons.status(self.gh("", 903), FakeCF(["v0.4.1-forever"]), ADDON)
        self.assertEqual(st["level"], "warn")


class Release(unittest.TestCase):
    ST = {"repo": "o/X", "branch": "main", "last_tag": "v1.11.0", "changelog_top": "1.11.1",
          "releases": [{"tag": "v1.11.0"}], "changed_files": ["a.lua"], "runs": []}

    def test_checks(self):
        _, err, warn = release.validate(self.ST, "0.4.2")
        self.assertTrue(any("nicht größer" in e for e in err))
        _, err, warn = release.validate(self.ST, "1.11.0")
        self.assertTrue(err)
        _, err, warn = release.validate(self.ST, "1.11.1")
        self.assertEqual((err, warn), ([], []))
        _, err, warn = release.validate(self.ST, "1.12")
        self.assertTrue(err)
        _, err, warn = release.validate(self.ST, "1.14.0")
        self.assertTrue(any("Sprung" in w for w in warn))

    def test_confirm_then_dispatch(self):
        calls = []

        class GH:
            def dispatch(self, repo, wf, ref, inputs):
                calls.append((repo, wf, ref, inputs))

        st = dict(self.ST, changelog_top="1.11.0")
        r = release.start(GH(), st, "1.11.1")
        self.assertTrue(r.get("confirm"))
        self.assertEqual(calls, [])
        r = release.start(GH(), st, "1.11.1", confirmed=True)
        self.assertTrue(r["ok"])
        self.assertEqual(calls, [("o/X", "release.yml", "main", {"version": "1.11.1"})])

    def test_running_blocks(self):
        st = dict(self.ST, runs=[{"status": "in_progress"}])
        _, err, _ = release.validate(st, "1.11.1")
        self.assertTrue(any("läuft schon" in e for e in err))


class Notify(unittest.TestCase):
    def test_once(self):
        state = {}
        sts = [{"name": "X", "problems": [{"level": "error", "text": "kaputt"}, {"level": "info", "text": "egal"}]}]
        self.assertEqual(len(notify.new_problems(sts, None, state)), 1)
        self.assertEqual(notify.new_problems(sts, None, state), [])
        self.assertEqual(notify.new_problems([], None, state), [])
        self.assertEqual(len(notify.new_problems(sts, None, state)), 1)  # back again after it was gone


class Discovery(unittest.TestCase):
    def test_pkgmeta(self):
        meta = addons.pkgmeta_lists("package-as: X\n\nrequired-dependencies:\n  - questiedb\noptional-dependencies:\n"
                                    "  - restedxp-guide   # RXP\nignore:\n  - README.md\n  - docs\n")
        self.assertEqual(meta["required-dependencies"], ["questiedb"])
        self.assertEqual(meta["optional-dependencies"], ["restedxp-guide"])
        self.assertEqual(meta["ignore"], ["README.md", "docs"])

    def test_needs_release(self):
        self.assertFalse(addons.needs_release("docs/x.md", ["docs"]))
        self.assertFalse(addons.needs_release(".github/workflows/release.yml", []))
        self.assertTrue(addons.needs_release("docsy.lua", ["docs"]))
        self.assertTrue(addons.needs_release(".pkgmeta", []))


if __name__ == "__main__":
    unittest.main()

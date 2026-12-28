"""Tests for :mod:`system.reflect.from_marks` — lessons earning trust from real use.

Covers PR-backed holds, local commit-backed holds, owner-word holds, append-only
``failures.md`` notes, ``validated-once`` -> ``validated-repeatedly`` progression,
and failure precedence.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT_ROOT = Path(__file__).resolve().parents[2]
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from system import location, loop  # noqa: E402
from system.brain import lessons, log  # noqa: E402
from system.reflect import from_marks  # noqa: E402


def _git(cwd: Path, *args: str, date_iso: str = "2026-05-01T12:00:00Z") -> str:
    env = {
        **location.git_environment(),
        "GIT_AUTHOR_NAME": "Pat",
        "GIT_AUTHOR_EMAIL": "pat@example.com",
        "GIT_COMMITTER_NAME": "Pat",
        "GIT_COMMITTER_EMAIL": "pat@example.com",
        "GIT_AUTHOR_DATE": date_iso,
        "GIT_COMMITTER_DATE": date_iso,
    }
    done = subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, env=env)
    return done.stdout.strip()


class FromMarksTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.log_dir = self.root / "scratch" / "marks-log"
        patch = mock.patch.dict(os.environ, {log.VARIABLE: str(self.log_dir)})
        patch.start()
        self.addCleanup(patch.stop)

        (self.root / "system" / "curator").mkdir(parents=True)
        (self.root / "system" / "curator" / "rubric.md").write_text("policy: delegated-v1\n", encoding="utf-8")
        (self.root / "knowledge" / "domains").mkdir(parents=True)
        (self.root / "knowledge" / "domains" / "tooling.md").write_text(
            "# Tooling\n\n"
            "## Always pass UTF-8 to redirected output (PR #5, unverified)\n\n"
            "**Not yet validated** — promote with a live-test/evidence citation once confirmed.\n\n"
            "- **Lesson:** Set UTF-8 encoding before writing to piped stdout on Windows.\n"
            "- **Type:** pattern\n"
            "- **Source:** PR #5.\n"
            "- **Confidence:** low (harvested from a commit trailer).\n",
            encoding="utf-8",
        )
        (self.root / "knowledge" / "programs" / "crm").mkdir(parents=True)
        (self.root / "knowledge" / "programs" / "crm" / "failures.md").write_text(
            "# Failures\n\n"
            "### 2026-05-01 — Export stops at 10,000 rows (PR #5)\n\n"
            "**Lesson:** Paginate CRM exports by quarter.\n"
            "**Outcome:** unverified — captured from git commit; confirm and promote (or supersede) before relying on it.\n"
            "**Confidence:** low (machine-harvested).\n"
            "**Source:** PR #5.\n",
            encoding="utf-8",
        )
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "Harvest initial lessons (#5)", date_iso="2026-05-01T12:00:00Z")

        # Two later commits/PRs landed on main after the lessons were already on file.
        (self.root / "notes.txt").write_text("run 1\n", encoding="utf-8")
        _git(self.root, "add", "notes.txt")
        _git(self.root, "commit", "-q", "-m", "Verify UTF-8 export (#11)", date_iso="2026-05-03T12:00:00Z")
        self.sha_11 = _git(self.root, "rev-parse", "HEAD")

        (self.root / "notes.txt").write_text("run 2\n", encoding="utf-8")
        _git(self.root, "add", "notes.txt")
        _git(self.root, "commit", "-q", "-m", "Confirm pagination on Q2 export (#14)", date_iso="2026-05-05T12:00:00Z")
        self.sha_14 = _git(self.root, "rev-parse", "HEAD")

    def test_pr_marks_promote_once_then_repeatedly_and_failure_outranks(self) -> None:
        domain_lesson = [l for l in lessons.load(self.root) if l.scope == "domain:tooling"][0]
        log.write(
            "marks",
            {
                "by": "gemini",
                "lesson": domain_lesson.id,
                "outcome": "held",
                "pr": "#11",
                "note": "Verified on Windows pipe test",
            },
            repo_root=self.root,
        )
        summary = loop.run_loop(repo_root=self.root, offline=True)
        self.assertEqual(len(summary["collected"]["marks"]["changed"]), 1)
        self.assertEqual(summary["collected"]["marks"]["changed"][0]["now"], "validated-once")
        after_one = [l for l in lessons.load(self.root) if l.id == domain_lesson.id][0]
        self.assertEqual(after_one.checked, "validated-once")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "Harvest mark 1", date_iso="2026-05-06T12:00:00Z")

        # Second independent PR promotes to validated-repeatedly.
        log.write(
            "marks",
            {
                "by": "gemini",
                "lesson": domain_lesson.id,
                "outcome": "held",
                "pr": "#14",
                "note": "Confirmed on second Windows run",
            },
            repo_root=self.root,
        )
        summary2 = loop.run_loop(repo_root=self.root, offline=True)
        self.assertEqual(summary2["collected"]["marks"]["changed"][0]["now"], "validated-repeatedly")
        after_two = [l for l in lessons.load(self.root) if l.id == domain_lesson.id][0]
        self.assertEqual(after_two.checked, "validated-repeatedly")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "Harvest mark 2", date_iso="2026-05-07T12:00:00Z")

        # One failure outranks validated-repeatedly.
        log.write(
            "marks",
            {
                "by": "gemini",
                "lesson": domain_lesson.id,
                "outcome": "failed",
                "pr": "#14",
                "note": "Not needed once Python UTF-8 mode is active",
            },
            repo_root=self.root,
        )
        summary3 = loop.run_loop(repo_root=self.root, offline=True)
        self.assertEqual(summary3["collected"]["marks"]["changed"][0]["now"], "failed")
        after_fail = [l for l in lessons.load(self.root) if l.id == domain_lesson.id][0]
        self.assertEqual(after_fail.checked, "failed")

    def test_commit_mark_appends_dated_note_to_failures_md(self) -> None:
        fail_lesson = [l for l in lessons.load(self.root) if l.scope == "program:crm"][0]
        log.write(
            "marks",
            {
                "by": "claude-code",
                "lesson": fail_lesson.id,
                "outcome": "held",
                "commit": self.sha_14[:8],
                "note": "Quarterly export stayed under 10k rows",
            },
            repo_root=self.root,
        )
        summary = loop.run_loop(repo_root=self.root, offline=True)
        self.assertEqual(len(summary["collected"]["marks"]["changed"]), 1)
        f_text = (self.root / "knowledge" / "programs" / "crm" / "failures.md").read_text(encoding="utf-8")
        # Original entry stayed intact; a dated note with **About:** was appended.
        self.assertIn("### 2026-05-01 — Export stops at 10,000 rows (PR #5)", f_text)
        self.assertIn(f"**About:** {fail_lesson.id}", f_text)
        updated = [l for l in lessons.load(self.root) if l.id == fail_lesson.id][0]
        self.assertEqual(updated.checked, "validated-once")

    def test_owner_word_promotes_once_when_heard(self) -> None:
        domain_lesson = [l for l in lessons.load(self.root) if l.scope == "domain:tooling"][0]
        log.write(
            "marks",
            {
                "by": "claude-code",
                "lesson": domain_lesson.id,
                "outcome": "held",
                "owner": "yes that matches what I saw",
                "heard": "sess-123",
                "note": "Owner confirmed directly",
            },
            repo_root=self.root,
        )
        res = from_marks.harvest(repo_root=self.root, dry_run=True)
        self.assertEqual(len(res["changed"]), 1)
        self.assertEqual(res["changed"][0]["now"], "validated-once")
        self.assertIn("Owner's word", res["changed"][0]["why"])
        self.assertEqual(
            from_marks._parse_iso_timestamp("2026-12-28T05:25:40Z"),
            from_marks._parse_iso_timestamp("2026-12-28T05:25:40+00:00"),
        )

    def test_pr_and_matching_commit_alias_count_as_one_confirmation(self) -> None:
        domain_lesson = [l for l in lessons.load(self.root) if l.scope == "domain:tooling"][0]
        # Single mark naming both PR #11 and #11's own commit SHA must NOT jump to validated-repeatedly.
        log.write(
            "marks",
            {
                "by": "gemini",
                "lesson": domain_lesson.id,
                "outcome": "held",
                "pr": "#11",
                "commit": self.sha_11[:8],
                "note": "Verified once with both PR and commit listed",
            },
            repo_root=self.root,
        )
        summary = loop.run_loop(repo_root=self.root, offline=True)
        self.assertEqual(len(summary["collected"]["marks"]["changed"]), 1)
        self.assertEqual(summary["collected"]["marks"]["changed"][0]["now"], "validated-once")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "Harvest single aliased mark", date_iso="2026-05-06T12:00:00Z")

        # A later separate mark citing the same commit SHA (after #11 is already recorded) must also stay validated-once.
        log.write(
            "marks",
            {
                "by": "claude-code",
                "lesson": domain_lesson.id,
                "outcome": "held",
                "commit": self.sha_11[:10],
                "note": "Repeat mention of the same commit",
            },
            repo_root=self.root,
        )
        summary2 = loop.run_loop(repo_root=self.root, offline=True)
        self.assertEqual(summary2["collected"]["marks"]["changed"], [])
        still_once = [l for l in lessons.load(self.root) if l.id == domain_lesson.id][0]
        self.assertEqual(still_once.checked, "validated-once")


if __name__ == "__main__":
    unittest.main()

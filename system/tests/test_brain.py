"""Tests for Project Brain: SQLite FTS5 search, lesson/work readers, logging, scorecards, and ask.py.

Run from the repository root (standard library only):

    python -m unittest system.tests.test_brain
"""

from __future__ import annotations

import io
import json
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

from system import ask, location  # noqa: E402
from system.brain import lessons, log, records, said, scorecard, search, work  # noqa: E402


def _git(cwd: Path, *args: str) -> None:
    env = {
        **location.git_environment(),
        "GIT_AUTHOR_NAME": "Pat",
        "GIT_AUTHOR_EMAIL": "pat@example.com",
        "GIT_COMMITTER_NAME": "Pat",
        "GIT_COMMITTER_EMAIL": "pat@example.com",
    }
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=env)


class SearchAndLessonsTests(unittest.TestCase):
    def test_fts5_stems_and_splits_camel_case(self) -> None:
        idx = search.Index([
            "ConvertToJson drops UTF-8 arrows on piped stdout",
            "Retry policy for database timeouts",
            "Pressure sensors drift after cold soak",
        ])
        self.assertEqual(idx.find("convert json arrows", 5), [0])
        self.assertEqual(idx.find("sensor drifting", 5), [2])
        self.assertEqual(idx.find("the and of", 5), [])

    def test_lessons_reader_parses_standing_pr_and_append_only_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            fdir = root / "knowledge" / "programs" / "crm"
            fdir.mkdir(parents=True)
            text = (
                "# CRM failures\n\n"
                "### 2026-04-01 — Export stops at 10,000 rows (PR #12)\n\n"
                "**Context:** harvested from commit \"Add quarterly export (#12)\".\n"
                "**Lesson:** Filter by quarter before exporting deals.\n"
                "**Outcome:** unverified — captured from git commit.\n"
                "**Confidence:** low (machine-harvested).\n"
                "**Source:** PR #12.\n"
            )
            (fdir / "failures.md").write_text(text, encoding="utf-8")
            loaded = lessons.load(root)
            self.assertEqual(len(loaded), 1)
            item = loaded[0]
            self.assertEqual(item.scope, "program:crm")
            self.assertEqual(item.kind, "failure")
            self.assertEqual(item.pr, "#12")
            self.assertEqual(item.filed, "2026-04-01")
            self.assertIsNone(item.checked)
            self.assertTrue(item.names("#12"))
            self.assertFalse(item.names("#19"))

            # Append a dated note updating standing (append-only failures.md rule).
            note = (
                f"\n### 2026-04-10 — Held: Export stops at 10,000 rows\n\n"
                f"**About:** {item.id}, the entry of 2026-04-01.\n"
                f"**Confidence:** validated-once. Held in #19 (2026-04-10): confirmed on Q2 export.\n"
            )
            (fdir / "failures.md").write_text(text + note, encoding="utf-8")
            reloaded = lessons.load(root)
            self.assertEqual(len(reloaded), 1)
            self.assertEqual(reloaded[0].checked, "validated-once")
            self.assertTrue(reloaded[0].names("#19"))


class RecordsWorkAndAskCLITests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.log_dir = self.root / "scratch" / "test-log"
        patch = mock.patch.dict(os.environ, {log.VARIABLE: str(self.log_dir)})
        patch.start()
        self.addCleanup(patch.stop)

        # Build a tiny workbench repository with lessons and work documents.
        (self.root / "knowledge" / "domains").mkdir(parents=True)
        (self.root / "knowledge" / "domains" / "tooling.md").write_text(
            "# Tooling\n\n"
            "## Always drain POST bodies before refusing (PR #4, unverified)\n\n"
            "- **Lesson:** Drain incoming HTTP request bodies before returning 403 on Windows.\n"
            "- **Confidence:** low (harvested from commit).\n"
            "- **Source:** PR #4.\n",
            encoding="utf-8",
        )
        proj = self.root / "projects" / "billing"
        (proj / "decisions").mkdir(parents=True)
        (proj / "README.md").write_text(
            "# Billing migration\n\n"
            "**Status (2026-05-01):** Pilot invoices verified on staging.\n\n"
            "## Open questions\n\n"
            "- [ ] Confirm tax rounding rule for annual renewals.\n",
            encoding="utf-8",
        )
        (proj / "decisions" / "2026-04-20-currency.md").write_text(
            "# 2026-04-20: Store money as integer cents\n\nAvoid floating-point rounding drift.\n",
            encoding="utf-8",
        )
        (proj / "failures.md").write_text(
            "# Failures\n\n### 2026-04-25 — CSV import dropped negative credits\n\nSign stripped.\n",
            encoding="utf-8",
        )
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "Initial billing setup (#4)")

    def test_ask_lessons_find_show_and_mark(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        rc = ask.main(
            ["lessons", "find", "refusing HTTP POST bodies on Windows"],
            repo_root=self.root,
            stdout=out,
            stderr=err,
        )
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn("Drain incoming HTTP request bodies", out.getvalue())

        lesson = lessons.load(self.root)[0]
        show_out = io.StringIO()
        rc = ask.main(["lessons", "show", lesson.id[:6]], repo_root=self.root, stdout=show_out, stderr=io.StringIO())
        self.assertEqual(rc, 0)
        self.assertIn("knowledge/domains/tooling.md", show_out.getvalue())

        # Marking with the same PR that taught it is refused for 'held'.
        bad_err = io.StringIO()
        rc = ask.main(
            ["lessons", "mark", lesson.id[:6], "held", "--pr", "4", "--note", "saw again"],
            repo_root=self.root,
            stdout=io.StringIO(),
            stderr=bad_err,
        )
        self.assertEqual(rc, 2)
        self.assertIn("already cites #4", bad_err.getvalue())

        # Marking with a later PR succeeds and writes a mark file.
        mark_out = io.StringIO()
        rc = ask.main(
            ["lessons", "mark", lesson.id[:6], "held", "--pr", "9", "--note", "reproduced in server tests"],
            repo_root=self.root,
            stdout=mark_out,
            stderr=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertIn("Marked", mark_out.getvalue())
        found_marks, unread = log.marks(repo_root=self.root)
        self.assertEqual(unread, 0)
        self.assertEqual(len(found_marks[lesson.id]), 1)

    def test_ask_work_now_find_and_missed(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        rc = ask.main(["work", "now", "billing"], repo_root=self.root, stdout=out, stderr=err)
        self.assertEqual(rc, 0, err.getvalue())
        text = out.getvalue()
        self.assertIn("Pilot invoices verified on staging", text)
        self.assertIn("Confirm tax rounding rule", text)
        self.assertIn("Store money as integer cents", text)
        self.assertIn("CSV import dropped negative credits", text)

        find_out = io.StringIO()
        rc = ask.main(
            ["work", "find", "why integer cents currency", "--in", "billing"],
            repo_root=self.root,
            stdout=find_out,
            stderr=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertIn("2026-04-20-currency.md", find_out.getvalue())

        miss_out = io.StringIO()
        rc = ask.main(
            ["work", "missed", "renewal discount rule", "--at", "projects/billing/README.md:3"],
            repo_root=self.root,
            stdout=miss_out,
            stderr=io.StringIO(),
        )
        self.assertEqual(rc, 0)
        self.assertIn("Kept.", miss_out.getvalue())
        self.assertEqual(len(list((self.log_dir / "missed").glob("*.json"))), 1)

    def test_scorecard_runners(self) -> None:
        all_lessons = lessons.load(self.root)
        lid = all_lessons[0].id
        lesson_card = {
            "lessons": lid,
            "best": {"useful": 0.5},
            "jobs": [
                {
                    "title": "Fix Windows HTTP 403 reset",
                    "folders": ["system/server"],
                    "search_terms": "drain POST body Windows",
                    "on_file": 1,
                    "grades": {"3": lid},
                }
            ],
        }
        res = scorecard.run(all_lessons, lesson_card)
        self.assertEqual(res.jobs, 1)
        self.assertEqual(res.useful, 1.0)
        self.assertIn("useful lessons", scorecard.report(res))

        work_card = {
            "best": {"anywhere": 1, "inside": 1},
            "questions": [
                {
                    "ask": "why store money as integer cents",
                    "in": "billing",
                    "shows": ["floating-point rounding"],
                }
            ],
        }
        ans = scorecard.run_work(self.root, work_card)
        self.assertEqual(ans.anywhere, [1])
        self.assertEqual(ans.inside, [1])
        self.assertIn("past questions", scorecard.report_work(ans))

    def test_said_filters_pasted_content_and_keeps_human_words(self) -> None:
        tfile = self.root / "session.jsonl"
        rows = [
            {
                "type": "user",
                "origin": {"kind": "human"},
                "message": {
                    "content": "Yes that fix worked cleanly <pasted_content id=\"1\">do not match pasted words</pasted_content>"
                },
            }
        ]
        tfile.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        self.assertTrue(said.heard("that fix worked cleanly", tfile))
        self.assertFalse(said.heard("do not match pasted", tfile))


if __name__ == "__main__":
    unittest.main()

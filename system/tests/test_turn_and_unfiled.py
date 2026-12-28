"""Tests for :mod:`system.turn`, :mod:`system.reflect.unfiled`, and index protection in ``writer.py``."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from system import location, loop, scaffold, turn  # noqa: E402
from system.absorb import writer  # noqa: E402
from system.reflect import from_manual, unfiled  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    env = {
        **location.git_environment(),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Pat",
        "GIT_AUTHOR_EMAIL": "pat@example.com",
        "GIT_COMMITTER_NAME": "Pat",
        "GIT_COMMITTER_EMAIL": "pat@example.com",
    }
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr}")
    return done.stdout.strip()


class TurnAndUnfiledTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "hub"
        (self.root / "knowledge" / "domains").mkdir(parents=True)
        (self.root / "knowledge" / "domains" / "tooling.md").write_text("# Tooling\n", encoding="utf-8")
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "Initial commit")

    def test_turn_refuses_when_uncommitted_harvest_waits_and_allows_mine(self) -> None:
        (self.root / "knowledge" / "domains" / "tooling.md").write_text("# Tooling\n\nPending edit.\n", encoding="utf-8")
        err = io.StringIO()
        rc = loop.main(["--offline"], repo_root=self.root, stdout=io.StringIO(), stderr=err)
        self.assertEqual(rc, turn.EXIT)
        self.assertIn("harvest waits here", err.getvalue())

        # --mine permits continuing the same harvest before committing.
        out = io.StringIO()
        rc2 = loop.main(["--mine", "--offline"], repo_root=self.root, stdout=out, stderr=io.StringIO())
        self.assertEqual(rc2, 0)

    def test_turn_refuses_when_behind_origin_main(self) -> None:
        origin = self.base / "origin"
        origin.mkdir()
        (origin / "knowledge" / "domains").mkdir(parents=True)
        (origin / "knowledge" / "domains" / "tooling.md").write_text("# Tooling\n", encoding="utf-8")
        _git(origin, "init", "-q", "-b", "main")
        _git(origin, "add", "-A")
        _git(origin, "commit", "-q", "-m", "Commit 1")

        # Sync self.root to Commit 1 via fetch + reset, then advance origin to Commit 2.
        _git(self.root, "remote", "add", "origin", str(origin))
        _git(self.root, "fetch", "-q", "origin", "main")
        _git(self.root, "reset", "--hard", "-q", "FETCH_HEAD")

        (origin / "extra.txt").write_text("ahead\n", encoding="utf-8")
        _git(origin, "add", "extra.txt")
        _git(origin, "commit", "-q", "-m", "Commit 2")

        err = io.StringIO()
        rc = loop.main([], repo_root=self.root, stdout=io.StringIO(), stderr=err)
        self.assertEqual(rc, turn.EXIT)
        self.assertIn("behind origin/main by 1", err.getvalue())

    def test_unfiled_detects_merged_trailer_and_clears_after_harvest(self) -> None:
        (self.root / "work.txt").write_text("v1\n", encoding="utf-8")
        _git(self.root, "add", "work.txt")
        _git(
            self.root,
            "commit",
            "-q",
            "-m",
            "Fix CSV parser (#7)\n\nLesson: Strip UTF-8 BOM before parsing CSV headers.\nScope: domain:tooling\nLessonType: pattern\n",
        )
        found = unfiled.find(self.root)
        self.assertEqual(len(found["commits"]), 1)
        self.assertEqual(found["commits"][0]["pull_request"], "#7")
        self.assertIn("1 merged lesson", unfiled.summary(found) or "")

        # Harvesting the commit clears it from unfiled.
        summary = loop.run_loop(repo_root=self.root, max_count=1, offline=True)
        self.assertEqual(summary["absorbed"]["changed"], 1)
        self.assertEqual(summary["unfiled"]["commits"], [])

    def test_writer_refuses_editing_generated_index_block(self) -> None:
        scaffold.refresh_index(self.root)
        idx = self.root / "knowledge" / "index.md"
        text = idx.read_text(encoding="utf-8")
        self.assertIn(scaffold.INDEX_BEGIN, text)
        env_doc = from_manual.build_envelope(
            claim="Attempt to alter generated table",
            evidence="test",
            scope="domain:tooling",
            lesson_type="pattern",
            confidence="medium",
            destination="knowledge/index.md",
            operation="supersede",
            content="Replace:\n\n    ## Domains\n\nwith:\n\n    ## Altered\n",
            repo_root=self.root,
        )
        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.apply_envelope(env_doc, repo_root=self.root)
        self.assertIn("scaffold.py", str(ctx.exception))

        # Editing prose OUTSIDE the generated markers still succeeds.
        ok_env = from_manual.build_envelope(
            claim="Clarify intro line outside markers",
            evidence="test",
            scope="domain:tooling",
            lesson_type="pattern",
            confidence="medium",
            destination="knowledge/index.md",
            operation="supersede",
            content="Replace:\n\n    # Knowledge index\n\nwith:\n\n    # Knowledge map\n",
            repo_root=self.root,
        )
        res = writer.apply_envelope(ok_env, repo_root=self.root)
        self.assertTrue(res["changed"])


if __name__ == "__main__":
    unittest.main()

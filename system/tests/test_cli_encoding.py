"""CLIs that print knowledge text survive a legacy Windows code page.

On Windows a piped stdout uses the legacy code page (often cp1252), and printing a
character it lacks, such as an arrow in a lesson, used to crash the command. These
tests run the real CLIs in a subprocess with ``PYTHONIOENCODING=cp1252``, which
reproduces that console on any platform.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
ARROW_TEXT = "Map the old field → the new field before importing."


class LegacyCodePageTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # The CLIs find the repository from their own location, so each test gets a copy.
        shutil.copytree(
            KIT_ROOT / "system",
            self.root / "system",
            ignore=shutil.ignore_patterns("__pycache__", "tests", "proposed"),
        )

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONDONTWRITEBYTECODE": "1"}
        env.pop("PYTHONUTF8", None)
        return subprocess.run([sys.executable, *args], cwd=self.root, capture_output=True, env=env)

    def test_recall_prints_characters_the_code_page_lacks(self) -> None:
        domain = self.root / "knowledge" / "domains" / "imports.md"
        domain.parent.mkdir(parents=True)
        domain.write_text(f"# Imports\n\n- {ARROW_TEXT}\n", encoding="utf-8")
        done = self.run_cli(str(self.root / "system" / "recall.py"), "domain:imports", "--cat")
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        self.assertIn(ARROW_TEXT, done.stdout.decode("utf-8"))

    def test_digest_prints_characters_the_code_page_lacks(self) -> None:
        log = self.root / "system" / "curator" / "log.jsonl"
        log.write_text(
            json.dumps(
                {
                    "decided_at": "2026-01-02T00:00:00Z",
                    "action": "escalate",
                    "envelope_id": "11111111-2222-4333-8444-555555555555",
                    "reason": ARROW_TEXT,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        done = self.run_cli(str(self.root / "system" / "digest" / "weekly.py"))
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        self.assertIn(ARROW_TEXT, done.stdout.decode("utf-8"))

    def test_the_failure_this_guards_against_is_real(self) -> None:
        # Without the fix, plain printing under cp1252 raises; if this ever stops failing,
        # the two tests above no longer prove anything on this interpreter.
        done = self.run_cli("-c", f"print({ARROW_TEXT!r})")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"UnicodeEncodeError", done.stderr)


if __name__ == "__main__":
    unittest.main()

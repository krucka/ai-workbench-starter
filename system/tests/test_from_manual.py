"""Tests for the manual lesson collector, :mod:`system.reflect.from_manual`."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from system.reflect import from_manual  # noqa: E402


def cli_args(**overrides: str) -> list[str]:
    """A valid from_manual CLI argument list; ``overrides`` replace flag values."""
    values = {
        "--claim": "Validate first.",
        "--evidence": "Review finding.",
        "--scope": "program:crm",
        "--type": "pattern",
        "--confidence": "low",
        "--destination": "knowledge/programs/crm/failures.md",
        "--content": "Validated first.",
    }
    values.update({f"--{key.replace('_', '-')}": value for key, value in overrides.items()})
    args: list[str] = []
    for flag, value in values.items():
        if value is not None:
            args += [flag, value]
    return args


class FromManualTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.pending = self.tmp / "system" / "proposed" / "pending"

    def test_build_envelope_matches_universal_shape(self) -> None:
        envelope = from_manual.build_envelope(
            claim="Validate the CRM field type before writing a value.",
            evidence="A review found post-write validation could corrupt records.",
            scope="program:crm",
            lesson_type="pattern",
            confidence="low",
            destination="knowledge/programs/crm/failures.md",
            operation="append",
            content="### Lesson\n\nValidate first.",
            repo_root=self.tmp,
            reference="https://example.com/reviews/21",
            actor="Claude",
            envelope_id="11111111-2222-4333-8444-555555555555",
            captured_at="2026-05-12T04:30:00Z",
        )

        self.assertEqual(envelope["id"], "11111111-2222-4333-8444-555555555555")
        self.assertEqual(envelope["source"], "manual")
        self.assertEqual(
            envelope["source_context"],
            {
                "collector": "system/reflect/from_manual.py",
                "captured_at": "2026-05-12T04:30:00Z",
                "actor": "Claude",
                "reference": "https://example.com/reviews/21",
            },
        )
        self.assertEqual(envelope["proposed_lesson"]["scope"], "program:crm")
        self.assertEqual(envelope["proposed_lesson"]["type"], "pattern")
        self.assertEqual(envelope["proposed_lesson"]["confidence"], "low")
        self.assertEqual(
            envelope["proposed_destination"], "knowledge/programs/crm/failures.md"
        )
        self.assertEqual(
            envelope["proposed_edit"],
            {"operation": "append", "content": "### Lesson\n\nValidate first."},
        )

    def test_write_envelope_creates_pending_queue(self) -> None:
        envelope = from_manual.build_envelope(
            claim="A shallow export copy is not source-safe.",
            evidence="Exports can reference attachments outside the run folder.",
            scope="program:crm",
            lesson_type="failure",
            confidence="low",
            destination="knowledge/programs/crm/failures.md",
            operation="append",
            content="### Export copy isolation\n\nUse the full archive export.",
            repo_root=self.tmp,
            envelope_id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            captured_at="2026-05-12T04:31:00Z",
        )

        path = from_manual.write_envelope(envelope, repo_root=self.tmp)

        self.assertEqual(path.parent, self.pending)
        self.assertTrue(path.name.startswith("20260512T043100Z_a-shallow-export-copy"))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), envelope)

    def test_invalid_scope_rejected(self) -> None:
        for scope in ("crm", "program/", "program:", "meta:notes"):
            with self.subTest(scope=scope):
                with self.assertRaises(from_manual.EnvelopeError):
                    from_manual.build_envelope(
                        claim="Claim",
                        evidence="Evidence",
                        scope=scope,
                        lesson_type="pattern",
                        confidence="low",
                        destination="knowledge/programs/crm/failures.md",
                        operation="append",
                        content="Content",
                        repo_root=self.tmp,
                    )

    def test_invalid_destination_rejected(self) -> None:
        for destination in (
            "docs/notes.md",
            "../knowledge/programs/crm/failures.md",
            "knowledge/../docs/notes.md",
        ):
            with self.subTest(destination=destination):
                with self.assertRaises(from_manual.EnvelopeError):
                    from_manual.build_envelope(
                        claim="Claim",
                        evidence="Evidence",
                        scope="program:crm",
                        lesson_type="pattern",
                        confidence="low",
                        destination=destination,
                        operation="append",
                        content="Content",
                        repo_root=self.tmp,
                    )

    def test_main_dry_run_prints_json_without_writing(self) -> None:
        stdout = io.StringIO()

        rc = from_manual.main(
            cli_args() + ["--dry-run"], repo_root=self.tmp, stdout=stdout
        )

        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(stdout.getvalue())["source"], "manual")
        self.assertFalse(self.pending.exists())

    def test_main_writes_pending_envelope(self) -> None:
        stdout = io.StringIO()

        rc = from_manual.main(cli_args(), repo_root=self.tmp, stdout=stdout)

        self.assertEqual(rc, 0)
        written = Path(stdout.getvalue().strip())
        self.assertTrue(written.exists())
        self.assertEqual(written.parent, self.pending)

    def test_main_reports_validation_errors(self) -> None:
        stderr = io.StringIO()

        rc = from_manual.main(
            cli_args(claim="Nope", evidence="Nope", content="Nope", destination="docs/notes.md"),
            repo_root=self.tmp,
            stderr=stderr,
        )

        self.assertEqual(rc, 2)
        self.assertIn("destination must be under knowledge/", stderr.getvalue())

    def test_main_returns_2_when_a_text_file_is_missing(self) -> None:
        """A missing --content-file (or --evidence-file) is an error exit, not a traceback."""
        missing = self.tmp / "missing-lesson.md"
        for flag in ("content", "evidence"):
            with self.subTest(flag=flag):
                stdout, stderr = io.StringIO(), io.StringIO()
                args = cli_args(**{flag: None}) + [f"--{flag}-file", str(missing)]

                rc = from_manual.main(args, repo_root=self.tmp, stdout=stdout, stderr=stderr)

                self.assertEqual(rc, 2)
                self.assertTrue(stderr.getvalue().startswith("from_manual.py: "))
                self.assertIn("missing-lesson.md", stderr.getvalue())
                self.assertEqual(stdout.getvalue(), "")
                self.assertFalse(self.pending.exists())


if __name__ == "__main__":
    unittest.main()

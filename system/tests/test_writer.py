"""Tests for :mod:`system.absorb.writer`.

The ``append`` path is also exercised end to end by ``test_pipeline.py``; this
file focuses on the ``modify`` and ``supersede`` operations, ``append``'s
new-file behavior, the dry-run preflight, and the guards in
``_validate_operation_target`` (``knowledge/meta`` and unsupported operations).
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from system import envelope as env  # noqa: E402
from system.absorb import writer  # noqa: E402


# ---- Helpers ----------------------------------------------------------

API_REF_HEADER = """# API reference

## Connection

| Interface | Signature | Source | Confidence |
|---|---|---|---|
"""


def _make_api_reference(directory: Path, rows: list[tuple[str, str, str, str]]) -> Path:
    """Write a minimal api-reference.md-shaped file with the given rows.

    Each row is ``(interface, signature, source, confidence)``.
    """
    text = API_REF_HEADER + "\n".join(
        f"| {iface} | {sig} | {source} | {conf} |"
        for iface, sig, source, conf in rows
    ) + "\n"
    path = directory / "api-reference.md"
    path.write_text(text, encoding="utf-8")
    return path


def _make_repo(root: Path) -> Path:
    """Create a minimal repo skeleton with a knowledge/programs/foo/ folder."""
    prog_dir = root / "knowledge" / "programs" / "foo"
    prog_dir.mkdir(parents=True)
    (prog_dir / "SKILL.md").write_text("# foo\n", encoding="utf-8")
    return root


def _make_modify_envelope(
    repo_root: Path,
    *,
    content: str,
    destination: str = "knowledge/programs/foo/api-reference.md",
    envelope_id: str = "33333333-4444-4555-8666-777777777777",
) -> dict:
    return env.validate_envelope(
        {
            "id": envelope_id,
            "source": "manual",
            "source_context": {
                "collector": "system/reflect/from_manual.py",
                "captured_at": "2026-05-14T22:00:00Z",
            },
            "proposed_lesson": {
                "claim": "Promote rows after live validation.",
                "evidence": "Test fixture.",
                "scope": "program:foo",
                "type": "api-reference",
                "confidence": "medium",
            },
            "proposed_destination": destination,
            "proposed_edit": {
                "operation": "modify",
                "content": content,
            },
        },
        repo_root=repo_root,
        require_destination_exists=True,
    )


def _make_supersede_envelope(
    *,
    content: str,
    destination: str = "knowledge/programs/foo/api-reference.md",
) -> dict:
    return {
        "id": "44444444-5555-4666-8777-888888888888",
        "source": "manual",
        "source_context": {
            "collector": "system/reflect/from_manual.py",
            "captured_at": "2026-05-14T22:00:00Z",
        },
        "proposed_lesson": {
            "claim": "Supersede a stale citation.",
            "evidence": "regression",
            "scope": "program:foo",
            "type": "api-reference",
            "confidence": "medium",
        },
        "proposed_destination": destination,
        "proposed_edit": {
            "operation": "supersede",
            "content": content,
        },
    }


SUPERSEDE_CONTENT = (
    "Fix a dead branch-SHA citation (why-prose is ignored by the parser).\n"
    "\n"
    "Replace:\n"
    "\n"
    "    **Repro 2026-05-23** (commit 1a2b3c4 on `feature/export-fix`):\n"
    "\n"
    "with:\n"
    "\n"
    "    **Repro 2026-05-23** (branch commit `1a2b3c4`, unreachable post-squash; landed via PR #12):\n"
)

STALE_LINE = "**Repro 2026-05-23** (commit 1a2b3c4 on `feature/export-fix`):\n"


def _bare_modify_envelope(*, destination: str) -> dict:
    """A modify envelope dict that has NOT been pre-validated.

    :func:`_make_modify_envelope` passes ``require_destination_exists=True``,
    which refuses to build an envelope whose destination is missing: exactly
    the case the dry-run tests need. So this one is hand-rolled.
    """
    return {
        "id": "77777777-8888-4999-8aaa-bbbbbbbbbbbb",
        "source": "manual",
        "source_context": {
            "collector": "system/reflect/from_manual.py",
            "captured_at": "2026-05-25T22:00:00Z",
        },
        "proposed_lesson": {
            "claim": "Dry-run preflight regression.",
            "evidence": "Dry-run preflight regression fixture.",
            "scope": "program:foo",
            "type": "api-reference",
            "confidence": "medium",
        },
        "proposed_destination": destination,
        "proposed_edit": {
            "operation": "modify",
            "content": (
                "| Interface | New Source | New Confidence |\n"
                "|---|---|---|\n"
                "| `Foo.A()` | new | validated-once |\n"
            ),
        },
    }


class TempDirTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()


# ---- modify_markdown_table -------------------------------------------


class ModifyTableTests(TempDirTestCase):
    def test_modify_single_row_replaces_source_and_confidence(self) -> None:
        path = _make_api_reference(
            self.tmp,
            [
                ("`Foo.Bar()`", "Returns int.", "design-intent: foo.py", "unverified"),
                ("`Foo.Baz()`", "Returns str.", "design-intent: foo.py", "unverified"),
            ],
        )
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            "| `Foo.Bar()` | design-intent: foo.py + live-test 2026-05-14 | validated-once |\n"
        )

        changed = writer.modify_markdown_table(path, content)

        self.assertIs(changed, True)
        text = path.read_text(encoding="utf-8")
        self.assertIn(
            "| `Foo.Bar()` | Returns int. | "
            "design-intent: foo.py + live-test 2026-05-14 | validated-once |",
            text,
        )
        # Unrelated row untouched.
        self.assertIn(
            "| `Foo.Baz()` | Returns str. | design-intent: foo.py | unverified |", text
        )

    def test_modify_multiple_rows_in_one_envelope(self) -> None:
        path = _make_api_reference(
            self.tmp,
            [
                ("`Foo.A()`", "sig A", "design-intent: a", "unverified"),
                ("`Foo.B()`", "sig B", "design-intent: b", "unverified"),
                ("`Foo.C()`", "sig C", "design-intent: c", "unverified"),
            ],
        )
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            "| `Foo.A()` | design-intent: a + live | validated-once |\n"
            "| `Foo.C()` | design-intent: c + live | validated-once |\n"
        )

        changed = writer.modify_markdown_table(path, content)

        self.assertIs(changed, True)
        text = path.read_text(encoding="utf-8")
        self.assertIn("| `Foo.A()` | sig A | design-intent: a + live | validated-once |", text)
        # Middle row untouched (not in envelope).
        self.assertIn("| `Foo.B()` | sig B | design-intent: b | unverified |", text)
        self.assertIn("| `Foo.C()` | sig C | design-intent: c + live | validated-once |", text)

    def test_modify_is_idempotent_when_already_applied(self) -> None:
        path = _make_api_reference(
            self.tmp,
            [("`Foo.A()`", "sig A", "design-intent: a + live", "validated-once")],
        )
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            "| `Foo.A()` | design-intent: a + live | validated-once |\n"
        )

        before = path.read_text(encoding="utf-8")
        changed = writer.modify_markdown_table(path, content)

        self.assertIs(changed, False)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_modify_missing_key_raises(self) -> None:
        path = _make_api_reference(
            self.tmp, [("`Foo.A()`", "sig A", "design-intent: a", "unverified")]
        )
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            "| `Foo.Missing()` | new source | validated-once |\n"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, content)

        self.assertIn("not found", str(ctx.exception))
        self.assertIn("Foo.Missing()", str(ctx.exception))

    def test_modify_ambiguous_key_raises(self) -> None:
        path = _make_api_reference(
            self.tmp,
            [
                ("`Foo.A()`", "sig A1", "design-intent: a", "unverified"),
                ("`Foo.A()`", "sig A2", "design-intent: a", "unverified"),
            ],
        )
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            "| `Foo.A()` | new source | validated-once |\n"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, content)

        self.assertIn("ambiguous", str(ctx.exception))

    def test_modify_empty_content_raises(self) -> None:
        path = _make_api_reference(
            self.tmp, [("`Foo.A()`", "sig A", "design-intent: a", "unverified")]
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, "No table here, just prose.\n")

        self.assertIn("no data rows", str(ctx.exception))

    def test_modify_row_with_too_few_columns_raises(self) -> None:
        # Destination has a 3-column row; modify needs >= 4.
        text = (
            "# API\n\n"
            "| Interface | Source | Confidence |\n"
            "|---|---|---|\n"
            "| `Foo.A()` | design-intent: a | unverified |\n"
        )
        path = self.tmp / "api-reference.md"
        path.write_text(text, encoding="utf-8")
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            "| `Foo.A()` | new source | validated-once |\n"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, content)

        self.assertIn("fewer than 4 columns", str(ctx.exception))

    def test_modify_preserves_signature_column(self) -> None:
        """The signature column (col 2) must remain byte-identical after a modify."""
        path = _make_api_reference(
            self.tmp,
            [
                (
                    "`Client.OpenDocument(path, docType, options, config, errorsVar, warningsVar)`",
                    "`docType`: 1=invoice, 2=quote, 3=order. byref shape v-version.",
                    "design-intent: connection.py",
                    "unverified",
                ),
            ],
        )
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            "| `Client.OpenDocument(path, docType, options, config, errorsVar, warningsVar)`"
            " | design-intent: connection.py + live-test 2026-05-14 | validated-once |\n"
        )

        writer.modify_markdown_table(path, content)
        text = path.read_text(encoding="utf-8")

        self.assertIn(
            "`docType`: 1=invoice, 2=quote, 3=order. byref shape v-version.", text
        )
        self.assertIn("validated-once", text)

    def test_modify_can_rekey_interface_column(self) -> None:
        path = _make_api_reference(
            self.tmp,
            [
                (
                    "`Records.GetRows(rowType, visibleOnly)`",
                    "`rowType=0` returns data rows.",
                    "design-intent: core/rows.py",
                    "unverified",
                ),
            ],
        )
        content = (
            "| Interface | New Interface | New Source | New Confidence |\n"
            "|---|---|---|---|\n"
            "| `Records.GetRows(rowType, visibleOnly)` | "
            "`Table.GetRows(rowType, visibleOnly)` | "
            "design-intent: core/rows.py + live-test 2026-05-15 | "
            "validated-once |\n"
        )

        changed = writer.modify_markdown_table(path, content)
        text = path.read_text(encoding="utf-8")

        self.assertIs(changed, True)
        self.assertNotIn("`Records.GetRows(rowType, visibleOnly)`", text)
        self.assertIn(
            "| `Table.GetRows(rowType, visibleOnly)` | "
            "`rowType=0` returns data rows. | "
            "design-intent: core/rows.py + live-test 2026-05-15 | "
            "validated-once |",
            text,
        )

    def test_modify_rekey_refuses_existing_interface_key(self) -> None:
        path = _make_api_reference(
            self.tmp,
            [
                ("`Foo.Old()`", "old sig", "design-intent: old", "unverified"),
                ("`Foo.New()`", "new sig", "design-intent: new", "unverified"),
            ],
        )
        content = (
            "| Interface | New Interface | New Source | New Confidence |\n"
            "|---|---|---|---|\n"
            "| `Foo.Old()` | `Foo.New()` | new source | validated-once |\n"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, content)

        self.assertIn("already exists", str(ctx.exception))

    def test_modify_rekey_refuses_in_envelope_collision(self) -> None:
        """Two envelope rows renaming to the same target must raise.

        The destination-side collision check only sees the destination as it
        was before the rename loop, so a pre-scan of ``updates`` for duplicate
        ``new_interface`` values must raise before any mutation.
        """
        path = _make_api_reference(
            self.tmp,
            [
                ("`Foo.A()`", "sig A", "design-intent: a", "unverified"),
                ("`Foo.B()`", "sig B", "design-intent: b", "unverified"),
            ],
        )
        content = (
            "| Interface | New Interface | New Source | New Confidence |\n"
            "|---|---|---|---|\n"
            "| `Foo.A()` | `Foo.NEW()` | source 1 | validated-once |\n"
            "| `Foo.B()` | `Foo.NEW()` | source 2 | validated-once |\n"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, content)

        self.assertIn("renames multiple keys to the same target", str(ctx.exception))
        # Destination must be untouched.
        text = path.read_text(encoding="utf-8")
        self.assertIn("`Foo.A()`", text)
        self.assertIn("`Foo.B()`", text)
        self.assertNotIn("`Foo.NEW()`", text)

    def test_modify_rekey_refuses_blank_new_interface(self) -> None:
        """A blank `New Interface` cell would silently wipe the Interface column."""
        path = _make_api_reference(
            self.tmp, [("`Foo.A()`", "sig A", "design-intent: a", "unverified")]
        )
        content = (
            "| Interface | New Interface | New Source | New Confidence |\n"
            "|---|---|---|---|\n"
            "| `Foo.A()` |   | new source | validated-once |\n"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, content)

        self.assertIn("blank", str(ctx.exception).lower())
        text = path.read_text(encoding="utf-8")
        self.assertIn("`Foo.A()`", text)  # untouched

    def test_modify_rejects_unrecognized_header(self) -> None:
        """Malformed headers must fail loudly, not silently misalign columns.

        A substring match on the header (``"new interface" in header``) with
        hard-coded column indices would route a ``Notes`` column into the
        source slot; the strict header check rejects it instead.
        """
        path = _make_api_reference(
            self.tmp, [("`Foo.A()`", "sig A", "design-intent: a", "unverified")]
        )
        content = (
            "| Interface | Notes | New Source | New Confidence |\n"
            "|---|---|---|---|\n"
            "| `Foo.A()` | misc note | new source | validated-once |\n"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.modify_markdown_table(path, content)

        self.assertIn("not a recognized shape", str(ctx.exception))

    def test_modify_preserves_escaped_pipe_in_signature(self) -> None:
        r"""Signatures may contain ``\|`` (a literal pipe escaped for markdown).

        The splitter must treat ``\|`` as part of the cell, not as a column
        boundary; otherwise the row's column count grows and the re-formatted
        row corrupts the signature with extra spaces and pipes.
        """
        iface = (
            "`Client.OpenDocument(path, docType, options, config, "
            "errorsVar, warningsVar)`"
        )
        sig_with_escaped_pipe = (
            r"`docType`: 1=invoice. `errorsVar` and `warningsVar` must be "
            r"`Flags(BYREF \| INT32, 0)` for the client."
        )
        path = _make_api_reference(
            self.tmp,
            [(iface, sig_with_escaped_pipe, "design-intent: connection.py", "unverified")],
        )
        content = (
            "| Interface | New Source | New Confidence |\n"
            "|---|---|---|\n"
            f"| {iface} | design-intent: connection.py + live-test | validated-once |\n"
        )

        changed = writer.modify_markdown_table(path, content)
        text = path.read_text(encoding="utf-8")

        self.assertIs(changed, True)
        # The signature column must round-trip verbatim, including the escaped
        # pipe, with no extra whitespace introduced.
        self.assertIn(sig_with_escaped_pipe, text)
        # And the row is still exactly 4 columns (not split into 5).
        matching = [
            line for line in text.splitlines()
            if line.startswith("| `Client.OpenDocument")
        ]
        self.assertEqual(len(matching), 1)
        cells = writer._split_table_row(matching[0])
        self.assertIsNotNone(cells)
        self.assertEqual(len(cells), 4)
        self.assertEqual(cells[-1], "validated-once")


# ---- append_markdown new-file behavior -------------------------------


class AppendMarkdownTests(TempDirTestCase):
    def test_append_markdown_creates_missing_file(self) -> None:
        dest = self.tmp / "knowledge" / "programs" / "foo" / "patterns" / "new.md"
        self.assertFalse(dest.exists())
        content = "## Title\n\nFirst body paragraph."

        changed = writer.append_markdown(dest, content)

        self.assertIs(changed, True)
        self.assertTrue(dest.exists())
        self.assertEqual(dest.read_text(encoding="utf-8"), content + "\n")

    def test_append_markdown_creates_missing_parent_dirs(self) -> None:
        dest = self.tmp / "a" / "b" / "c" / "deep.md"
        self.assertFalse(dest.parent.exists())

        writer.append_markdown(dest, "## body")

        self.assertTrue(dest.exists())
        self.assertTrue(dest.parent.is_dir())

    def test_append_markdown_new_file_is_idempotent_on_second_call(self) -> None:
        dest = self.tmp / "new.md"
        content = "## Body block"

        first = writer.append_markdown(dest, content)
        second = writer.append_markdown(dest, content)

        self.assertIs(first, True)
        self.assertIs(second, False)
        # And the file body wasn't doubled.
        self.assertEqual(dest.read_text(encoding="utf-8").count("## Body block"), 1)

    def test_append_markdown_can_extend_after_creating(self) -> None:
        dest = self.tmp / "grow.md"

        writer.append_markdown(dest, "## First")
        writer.append_markdown(dest, "## Second")

        text = dest.read_text(encoding="utf-8")
        self.assertIn("## First", text)
        self.assertIn("## Second", text)
        # Standard separator between blocks.
        self.assertIn("## First\n\n## Second", text)


# ---- apply_envelope wiring -------------------------------------------


class ApplyEnvelopeTests(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = _make_repo(self.tmp)

    def test_apply_envelope_dispatches_modify(self) -> None:
        root = self.root
        api_ref = _make_api_reference(
            root / "knowledge" / "programs" / "foo",
            [("`Foo.A()`", "sig A", "design-intent: a", "unverified")],
        )
        # The helper wrote into the folder it was given; check the envelope
        # destination resolves to the same file.
        self.assertEqual(api_ref, root / "knowledge" / "programs" / "foo" / "api-reference.md")

        envelope = _make_modify_envelope(
            root,
            content=(
                "| Interface | New Source | New Confidence |\n"
                "|---|---|---|\n"
                "| `Foo.A()` | design-intent: a + live | validated-once |\n"
            ),
        )
        result = writer.apply_envelope(envelope, repo_root=root)

        self.assertEqual(result["operation"], "modify")
        self.assertIs(result["changed"], True)
        self.assertIn(
            "design-intent: a + live | validated-once",
            api_ref.read_text(encoding="utf-8"),
        )

    def test_apply_envelope_append_creates_new_file(self) -> None:
        """append with a missing destination creates the file (and parent dirs)."""
        root = self.root
        dest_rel = "knowledge/programs/foo/patterns/annotate-occurrence.md"
        dest_abs = root / dest_rel
        self.assertFalse(dest_abs.exists())

        envelope = env.validate_envelope(
            {
                "id": "55555555-6666-4777-8888-999999999999",
                "source": "manual",
                "source_context": {
                    "collector": "system/reflect/from_manual.py",
                    "captured_at": "2026-05-25T22:00:00Z",
                },
                "proposed_lesson": {
                    "claim": "Create a brand-new pattern file via append.",
                    "evidence": "Regression test for new-file append.",
                    "scope": "program:foo",
                    "type": "pattern",
                    "confidence": "medium",
                },
                "proposed_destination": dest_rel,
                "proposed_edit": {
                    "operation": "append",
                    "content": "# Annotate occurrence\n\nBody.\n",
                },
            },
            repo_root=root,
        )

        result = writer.apply_envelope(envelope, repo_root=root)

        self.assertEqual(result["operation"], "append")
        self.assertIs(result["changed"], True)
        self.assertTrue(dest_abs.exists())
        self.assertIn("# Annotate occurrence", dest_abs.read_text(encoding="utf-8"))

    def test_apply_envelope_modify_still_requires_destination(self) -> None:
        """`modify` must NOT create a file: it edits an existing table."""
        root = self.root
        dest_rel = "knowledge/programs/foo/api-reference.md"
        self.assertFalse((root / dest_rel).exists())

        envelope = {
            "id": "66666666-7777-4888-8999-aaaaaaaaaaaa",
            "source": "manual",
            "source_context": {
                "collector": "system/reflect/from_manual.py",
                "captured_at": "2026-05-25T22:00:00Z",
            },
            "proposed_lesson": {
                "claim": "Try modify with missing destination.",
                "evidence": "regression",
                "scope": "program:foo",
                "type": "api-reference",
                "confidence": "medium",
            },
            "proposed_destination": dest_rel,
            "proposed_edit": {
                "operation": "modify",
                "content": (
                    "| Interface | New Source | New Confidence |\n"
                    "|---|---|---|\n"
                    "| `Foo.A()` | new | validated-once |\n"
                ),
            },
        }

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.apply_envelope(envelope, repo_root=root)

        self.assertIn("destination does not exist", str(ctx.exception))
        self.assertIn("modify", str(ctx.exception))


# ---- supersede --------------------------------------------------------


class SupersedeTests(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = _make_repo(self.tmp)
        self.dest = self.root / "knowledge" / "programs" / "foo" / "api-reference.md"

    def test_supersede_replaces_exact_text(self) -> None:
        self.dest.write_text(
            "# API\n\n## Section\n\n" + STALE_LINE + "\n- detail line\n",
            encoding="utf-8",
        )
        result = writer.apply_envelope(
            _make_supersede_envelope(content=SUPERSEDE_CONTENT), repo_root=self.root
        )
        self.assertIs(result["changed"], True)
        text = self.dest.read_text(encoding="utf-8")
        self.assertIn("unreachable post-squash; landed via PR #12", text)
        self.assertNotIn("feature/export-fix", text)
        self.assertIn("- detail line", text)  # surrounding content untouched

    def test_supersede_is_idempotent_when_already_applied(self) -> None:
        self.dest.write_text(
            "# API\n\n**Repro 2026-05-23** (branch commit `1a2b3c4`, unreachable "
            "post-squash; landed via PR #12):\n",
            encoding="utf-8",
        )
        result = writer.apply_envelope(
            _make_supersede_envelope(content=SUPERSEDE_CONTENT), repo_root=self.root
        )
        self.assertIs(result["changed"], False)

    def test_supersede_missing_target_raises(self) -> None:
        self.dest.write_text("# API\n\nnothing matching here\n", encoding="utf-8")
        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.apply_envelope(
                _make_supersede_envelope(content=SUPERSEDE_CONTENT), repo_root=self.root
            )
        self.assertIn("not found", str(ctx.exception))

    def test_supersede_ambiguous_target_raises(self) -> None:
        self.dest.write_text("# API\n\n" + STALE_LINE + "\n" + STALE_LINE, encoding="utf-8")
        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.apply_envelope(
                _make_supersede_envelope(content=SUPERSEDE_CONTENT), repo_root=self.root
            )
        self.assertIn("ambiguous", str(ctx.exception))

    def test_supersede_multiline_block(self) -> None:
        self.dest.write_text(
            "# API\n\nold line one\nold line two\n\ntail\n", encoding="utf-8"
        )
        content = (
            "Replace:\n\n    old line one\n    old line two\n\n"
            "with:\n\n    new line one\n    new line two\n"
        )
        result = writer.apply_envelope(
            _make_supersede_envelope(content=content), repo_root=self.root
        )
        self.assertIs(result["changed"], True)
        self.assertIn(
            "new line one\nnew line two\n\ntail", self.dest.read_text(encoding="utf-8")
        )

    def test_supersede_malformed_content_raises(self) -> None:
        _make_api_reference(
            self.root / "knowledge" / "programs" / "foo",
            [("`Foo.A()`", "sig A", "design-intent: a", "unverified")],
        )
        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.apply_envelope(
                _make_supersede_envelope(content="anything"), repo_root=self.root
            )
        self.assertIn("Replace:/with:", str(ctx.exception))

        # Unterminated pair (Replace: with no with:) also raises.
        with self.assertRaises(writer.AbsorbError):
            writer.apply_envelope(
                _make_supersede_envelope(content="Replace:\n\n    old text\n"),
                repo_root=self.root,
            )

    def test_supersede_and_modify_refused_on_failure_logs(self) -> None:
        """Failure logs are append-only: supersede an entry with a dated APPEND."""
        dest_dir = self.root / "knowledge" / "programs" / "foo"
        (dest_dir / "failures.md").write_text(
            "# Failures\n\nold line one\n", encoding="utf-8"
        )
        content = "Replace:\n\n    old line one\n\nwith:\n\n    new line one\n"
        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.apply_envelope(
                _make_supersede_envelope(
                    content=content,
                    destination="knowledge/programs/foo/failures.md",
                ),
                repo_root=self.root,
            )
        self.assertIn("append-only", str(ctx.exception))

    def test_preflight_envelope_validates_without_writing(self) -> None:
        original = "# API\n\n" + STALE_LINE
        self.dest.write_text(original, encoding="utf-8")

        would_change = writer.preflight_envelope(
            _make_supersede_envelope(content=SUPERSEDE_CONTENT), repo_root=self.root
        )

        self.assertIs(would_change, True)
        self.assertEqual(self.dest.read_text(encoding="utf-8"), original)  # nothing written


# ---- absorb_file --dry-run preflight ---------------------------------
#
# The dry-run branch returns before apply_envelope runs, so it must make the
# same per-operation target checks itself. Otherwise it reports `changed: null`
# for envelopes that would fail in a real absorb, which makes it useless as a
# preflight.


class DryRunPreflightTests(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = _make_repo(self.tmp)
        self.accepted_dir = env.proposed_dir(self.root, "accepted")
        self.accepted_dir.mkdir(parents=True)

    def test_dry_run_rejects_modify_with_missing_destination(self) -> None:
        """A modify envelope whose destination is missing must FAIL in dry-run.

        Without this, operators get a misleading `changed: null` from
        `absorb_file --dry-run` and only discover the failure on the real pass.
        """
        dest_rel = "knowledge/programs/foo/api-reference.md"
        self.assertFalse((self.root / dest_rel).exists())
        accepted_path = self.accepted_dir / "modify-missing.json"
        accepted_path.write_text(
            json.dumps(_bare_modify_envelope(destination=dest_rel)), encoding="utf-8"
        )

        with self.assertRaises(writer.AbsorbError) as ctx:
            writer.absorb_file(accepted_path, repo_root=self.root, dry_run=True)

        self.assertIn("destination does not exist", str(ctx.exception))
        self.assertIn("modify", str(ctx.exception))
        # And the envelope must NOT have moved out of accepted/ on a failed preflight.
        self.assertTrue(accepted_path.exists())

    def test_dry_run_passes_modify_with_existing_destination(self) -> None:
        """Sanity check: dry-run still succeeds for modify when the file exists."""
        _make_api_reference(
            self.root / "knowledge" / "programs" / "foo",
            [("`Foo.A()`", "sig A", "design-intent: a", "unverified")],
        )
        envelope = _make_modify_envelope(
            self.root,
            content=(
                "| Interface | New Source | New Confidence |\n"
                "|---|---|---|\n"
                "| `Foo.A()` | design-intent: a + live | validated-once |\n"
            ),
        )
        accepted_path = self.accepted_dir / "modify-ok.json"
        accepted_path.write_text(json.dumps(envelope), encoding="utf-8")

        result = writer.absorb_file(accepted_path, repo_root=self.root, dry_run=True)

        self.assertEqual(result["operation"], "modify")
        self.assertIsNone(result["changed"])  # dry-run reports null, edits nothing
        # Envelope stays in accepted/ on a dry run.
        self.assertTrue(accepted_path.exists())

    def test_dry_run_passes_append_with_missing_destination(self) -> None:
        """Dry-run of an append envelope is fine when the file doesn't exist.

        append legitimately creates missing destinations on a real run, so
        dry-run must not refuse it just because the destination is missing.
        """
        dest_rel = "knowledge/programs/foo/patterns/new.md"
        self.assertFalse((self.root / dest_rel).exists())
        envelope = {
            "id": "88888888-9999-4aaa-8bbb-cccccccccccc",
            "source": "manual",
            "source_context": {
                "collector": "system/reflect/from_manual.py",
                "captured_at": "2026-05-25T22:00:00Z",
            },
            "proposed_lesson": {
                "claim": "Append-creates dry-run check.",
                "evidence": "regression",
                "scope": "program:foo",
                "type": "pattern",
                "confidence": "medium",
            },
            "proposed_destination": dest_rel,
            "proposed_edit": {
                "operation": "append",
                "content": "# Body.\n",
            },
        }
        accepted_path = self.accepted_dir / "append-missing.json"
        accepted_path.write_text(json.dumps(envelope), encoding="utf-8")

        result = writer.absorb_file(accepted_path, repo_root=self.root, dry_run=True)

        self.assertEqual(result["operation"], "append")
        self.assertIsNone(result["changed"])
        # And dry-run mustn't have actually created the file.
        self.assertFalse((self.root / dest_rel).exists())

    def test_dry_run_rejects_knowledge_meta_path(self) -> None:
        """knowledge/meta is owner-protected; dry-run must enforce, not skip."""
        # Make the meta dir + file exist so the failure is from path protection,
        # not from "destination doesn't exist".
        meta_dir = self.root / "knowledge" / "meta"
        meta_dir.mkdir(parents=True)
        (meta_dir / "rubric.md").write_text("# rubric\n", encoding="utf-8")
        envelope = {
            "id": "99999999-aaaa-4bbb-8ccc-dddddddddddd",
            "source": "manual",
            "source_context": {
                "collector": "system/reflect/from_manual.py",
                "captured_at": "2026-05-25T22:00:00Z",
            },
            "proposed_lesson": {
                "claim": "Try to write meta.",
                "evidence": "regression",
                "scope": "domain:anything",
                "type": "meta",
                "confidence": "low",
            },
            "proposed_destination": "knowledge/meta/rubric.md",
            "proposed_edit": {
                "operation": "append",
                "content": "## injection",
            },
        }
        accepted_path = self.accepted_dir / "meta-attack.json"
        accepted_path.write_text(json.dumps(envelope), encoding="utf-8")

        # validate_envelope itself refuses knowledge/meta paths, so EnvelopeError
        # (from validation) arrives before AbsorbError. Either way the dry-run
        # must refuse, not silently report `changed: null`.
        with self.assertRaises((writer.AbsorbError, env.EnvelopeError)):
            writer.absorb_file(accepted_path, repo_root=self.root, dry_run=True)
        self.assertTrue(accepted_path.exists())


# ---- absorb_file integration (modify flow end to end) ----------------


class AbsorbFileTests(TempDirTestCase):
    def test_absorb_file_moves_modify_envelope_to_absorbed(self) -> None:
        root = _make_repo(self.tmp)
        _make_api_reference(
            root / "knowledge" / "programs" / "foo",
            [("`Foo.A()`", "sig A", "design-intent: a", "unverified")],
        )
        envelope = _make_modify_envelope(
            root,
            content=(
                "| Interface | New Source | New Confidence |\n"
                "|---|---|---|\n"
                "| `Foo.A()` | design-intent: a + live | validated-once |\n"
            ),
        )
        accepted_dir = env.proposed_dir(root, "accepted")
        accepted_dir.mkdir(parents=True)
        accepted_path = accepted_dir / "modify.json"
        accepted_path.write_text(json.dumps(envelope), encoding="utf-8")

        result = writer.absorb_file(accepted_path, repo_root=root)

        self.assertEqual(result["operation"], "modify")
        self.assertIs(result["changed"], True)
        absorbed_dir = env.proposed_dir(root, "absorbed")
        self.assertEqual((root / result["moved_to"]).parent, absorbed_dir)
        log_file = root / "system" / "absorb" / "log.jsonl"
        self.assertTrue(log_file.exists())
        log_lines = log_file.read_text(encoding="utf-8").strip().splitlines()
        last_record = json.loads(log_lines[-1])
        self.assertEqual(last_record["operation"], "modify")
        self.assertIs(last_record["changed"], True)


# ---- _validate_operation_target guards --------------------------------


class OperationTargetTests(TempDirTestCase):
    """The guards every real and dry-run absorb passes through.

    ``validate_envelope`` already refuses unknown operations and
    ``knowledge/meta/`` paths, so these guards are defense in depth; they are
    called directly here with already-checked dicts.
    """

    def setUp(self) -> None:
        super().setUp()
        self.root = _make_repo(self.tmp)

    def test_unknown_operation_is_not_supported_by_the_absorber(self) -> None:
        checked = {
            "proposed_destination": "knowledge/programs/foo/api-reference.md",
            "proposed_edit": {"operation": "delete", "content": "x"},
        }
        with self.assertRaises(writer.AbsorbError) as ctx:
            writer._validate_operation_target(checked, repo_root=self.root)
        self.assertEqual(
            str(ctx.exception), "operation 'delete' is not supported by the absorber"
        )

    def test_knowledge_meta_is_protected_for_every_operation(self) -> None:
        for operation in ("append", "modify", "supersede"):
            with self.subTest(operation=operation):
                checked = {
                    "proposed_destination": "knowledge/meta/rubric.md",
                    "proposed_edit": {"operation": operation, "content": "x"},
                }
                with self.assertRaises(writer.AbsorbError) as ctx:
                    writer._validate_operation_target(checked, repo_root=self.root)
                self.assertEqual(str(ctx.exception), "knowledge/meta is protected")


if __name__ == "__main__":
    unittest.main()

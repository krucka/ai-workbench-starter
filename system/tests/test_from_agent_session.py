"""Tests for the session-marker collector, :mod:`system.reflect.from_agent_session`."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from system import envelope as env  # noqa: E402
from system.curator import classifier  # noqa: E402
from system.reflect import from_agent_session as ses  # noqa: E402


def write_jsonl(path: Path, records: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def assistant_record(text: str) -> dict:
    """A Claude Code-style transcript record with assistant content blocks."""
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def _user_record(content) -> dict:
    return {"type": "user", "message": {"role": "user", "content": content}}


def scaffold_knowledge(root: Path) -> None:
    crm = root / "knowledge" / "programs" / "crm"
    crm.mkdir(parents=True)
    (crm / "failures.md").write_text("# Failures\n\n## Entries\n", encoding="utf-8")
    (crm / "api-reference.md").write_text("# API\n", encoding="utf-8")


class TempDirTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.log = self.tmp / "t.jsonl"

    def pending(self) -> list[Path]:
        return sorted((self.tmp / "system" / "proposed" / "pending").glob("*.json"))


# --- marker parsing -----------------------------------------------------------


class MarkerParsingTests(unittest.TestCase):
    def test_parse_full_marker(self) -> None:
        text = (
            "I learned [[lesson: The CRM search caps at 100 rows | scope: program:crm "
            "| type: api-reference]] today."
        )
        markers = ses.parse_markers(text)
        self.assertEqual(len(markers), 1)
        m = markers[0]
        self.assertEqual(m.text, "The CRM search caps at 100 rows")
        self.assertEqual(m.scope, "program:crm")
        self.assertEqual(m.type, "api-reference")

    def test_parse_marker_without_lesson_keyword_uses_first_field(self) -> None:
        # The 'lesson:' keyword inside is required by the regex, but the value may
        # be a bare first field; scope/type still parse.
        text = "[[lesson: bare text here | scope: program:crm]]"
        markers = ses.parse_markers(text)
        self.assertEqual(markers[0].text, "bare text here")
        self.assertEqual(markers[0].scope, "program:crm")
        self.assertIsNone(markers[0].type)

    def test_parse_marker_scope_and_type_optional(self) -> None:
        markers = ses.parse_markers("[[lesson: just a lesson]]")
        self.assertEqual(markers[0].text, "just a lesson")
        self.assertIsNone(markers[0].scope)
        self.assertIsNone(markers[0].type)

    def test_parse_multiple_markers_in_one_blob(self) -> None:
        text = "[[lesson: one | scope: program:crm]] and [[lesson: two | scope: project:website]]"
        markers = ses.parse_markers(text)
        self.assertEqual([m.text for m in markers], ["one", "two"])

    def test_parse_marker_case_insensitive_keyword(self) -> None:
        markers = ses.parse_markers("[[LESSON: caps keyword | scope: program:crm]]")
        self.assertEqual(markers[0].text, "caps keyword")

    def test_empty_lesson_marker_ignored(self) -> None:
        self.assertEqual(ses.parse_markers("[[lesson:   ]]"), [])


# --- text extraction ----------------------------------------------------------


class TextExtractionTests(TempDirTestCase):
    def test_extract_text_from_nested_record(self) -> None:
        rec = assistant_record("hello [[lesson: x | scope: program:crm]] world")
        blob = ses.extract_text_from_record(rec)
        self.assertIn("[[lesson: x", blob)

    def test_iter_transcript_supports_jsonl_and_array(self) -> None:
        write_jsonl(self.log, [assistant_record("x"), assistant_record("y")])
        recs = list(ses.iter_transcript_records(self.log.read_text(encoding="utf-8")))
        self.assertEqual(len(recs), 2)

        array = self.tmp / "b.json"
        array.write_text(json.dumps([assistant_record("x")]), encoding="utf-8")
        recs2 = list(ses.iter_transcript_records(array.read_text(encoding="utf-8")))
        self.assertEqual(len(recs2), 1)

    def test_top_level_role_assistant_record_is_assistant_text(self) -> None:
        """Generic message lists put ``role`` at the top level, without ``type``."""
        plain = {"role": "assistant", "content": "[[lesson: a | scope: program:crm]]"}
        blocks = {
            "role": "assistant",
            "content": [{"type": "text", "text": "[[lesson: b | scope: program:crm]]"}],
        }
        self.assertTrue(ses._is_assistant_record(plain))
        self.assertTrue(ses._is_assistant_record(blocks))
        self.assertEqual(ses.extract_assistant_text(plain), "[[lesson: a | scope: program:crm]]")
        self.assertEqual(ses.extract_assistant_text(blocks), "[[lesson: b | scope: program:crm]]")

    def test_top_level_role_user_record_is_ignored(self) -> None:
        record = {"role": "user", "content": "[[lesson: from a user | scope: program:crm]]"}
        self.assertFalse(ses._is_assistant_record(record))
        self.assertEqual(ses.extract_assistant_text(record), "")


# --- envelope construction ----------------------------------------------------


class EnvelopeConstructionTests(TempDirTestCase):
    def test_failure_marker_envelope_dated_header_low_append(self) -> None:
        m = ses.Marker(
            text="exports of archived deals return an empty file",
            scope="program:crm",
            lesson_type="failure",
            raw="[[lesson: ...]]",
        )
        envelope = ses.build_envelope_for_marker(m, repo_root=self.tmp, default_scope=None)
        self.assertIsNotNone(envelope)
        self.assertEqual(envelope["source"], "agent_session")
        self.assertEqual(envelope["proposed_lesson"]["confidence"], "low")
        self.assertEqual(envelope["proposed_edit"]["operation"], "append")
        self.assertEqual(envelope["proposed_lesson"]["type"], "failure")
        self.assertTrue(envelope["proposed_edit"]["content"].startswith("### "))
        self.assertEqual(envelope["proposed_destination"], "knowledge/programs/crm/failures.md")

    def test_marker_without_scope_returns_none(self) -> None:
        m = ses.Marker(text="orphan", scope=None, lesson_type=None, raw="[[lesson: orphan]]")
        self.assertIsNone(ses.build_envelope_for_marker(m, repo_root=self.tmp, default_scope=None))
        # With a default scope it builds.
        envelope = ses.build_envelope_for_marker(m, repo_root=self.tmp, default_scope="program:crm")
        self.assertIsNotNone(envelope)
        self.assertEqual(envelope["proposed_lesson"]["type"], "pattern")  # default type

    def test_all_marker_envelopes_validate(self) -> None:
        for ltype in ("failure", "api-reference", "pattern", "meta"):
            with self.subTest(type=ltype):
                m = ses.Marker("some lesson", "program:crm", ltype, "[[lesson: ...]]")
                env_obj = ses.build_envelope_for_marker(m, repo_root=self.tmp, default_scope=None)
                env.validate_envelope(env_obj, repo_root=self.tmp)

    def test_build_content_failure_shape(self) -> None:
        m = ses.Marker("Exports need an explicit time zone.", "program:crm", "failure", "raw")
        self.assertEqual(
            ses.build_content(marker=m, lesson_type="failure", date="2026-01-02"),
            "\n".join(
                [
                    "### 2026-01-02 — Exports need an explicit time zone. (agent session)",
                    "",
                    "**Context:** harvested by `system/reflect/from_agent_session.py` from an "
                    "inline `[[lesson: ...]]` marker in an agent transcript.",
                    "**Lesson:** Exports need an explicit time zone.",
                    "**Outcome:** unverified; captured from an in-session marker. Confirm "
                    "and promote (or supersede) before relying on it.",
                    "**Confidence:** low (machine-harvested from a session marker).",
                    "**Source:** agent transcript marker.",
                ]
            ),
        )

    def test_build_content_section_shape(self) -> None:
        m = ses.Marker("Footers need a real link target.", "project:website", None, "raw")
        self.assertEqual(
            ses.build_content(marker=m, lesson_type="pattern", date="2026-01-02"),
            "\n".join(
                [
                    "## Footers need a real link target. (agent session, unverified)",
                    "",
                    "Harvested by `system/reflect/from_agent_session.py` from an inline "
                    "`[[lesson: ...]]` marker in an agent transcript. **Not yet validated**: "
                    "promote with a test or evidence citation once confirmed.",
                    "",
                    "- **Lesson:** Footers need a real link target.",
                    "- **Type:** pattern",
                    "- **Confidence:** low (harvested from a session marker).",
                ]
            ),
        )


# --- harvest + dedup ----------------------------------------------------------


class HarvestTests(TempDirTestCase):
    def test_harvest_extracts_markers_from_transcript(self) -> None:
        write_jsonl(
            self.log,
            [
                assistant_record("normal text, no marker"),
                assistant_record("[[lesson: a failure | scope: program:crm | type: failure]]"),
                assistant_record("[[lesson: an api note | scope: program:crm | type: api-reference]]"),
            ],
        )
        summary = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(summary["markers_total"], 2)
        self.assertEqual(summary["newly_harvested"], 2)
        self.assertEqual(len(self.pending()), 2)

    def test_harvest_dedups_same_marker(self) -> None:
        write_jsonl(self.log, [assistant_record("[[lesson: dup | scope: program:crm]]")])
        first = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(first["newly_harvested"], 1)
        second = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(second["newly_harvested"], 0)
        self.assertEqual(len(self.pending()), 1)

    def test_harvest_dedups_repeated_marker_within_transcript(self) -> None:
        # The same marker text appears twice (the agent restated it) -> one envelope.
        write_jsonl(
            self.log,
            [
                assistant_record("[[lesson: same | scope: program:crm]]"),
                assistant_record("[[lesson: same | scope: program:crm]]"),
            ],
        )
        summary = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(summary["markers_total"], 2)
        self.assertEqual(summary["newly_harvested"], 1)

    def test_harvest_skips_scopeless_without_default(self) -> None:
        write_jsonl(self.log, [assistant_record("[[lesson: orphan]]")])
        summary = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(summary["skipped_no_scope"], 1)
        self.assertEqual(summary["newly_harvested"], 0)

        summary2 = ses.harvest(self.log, repo_root=self.tmp, default_scope="program:crm")
        self.assertEqual(summary2["newly_harvested"], 1)

    def test_harvest_dry_run_writes_nothing(self) -> None:
        write_jsonl(self.log, [assistant_record("[[lesson: x | scope: program:crm]]")])
        summary = ses.harvest(self.log, repo_root=self.tmp, dry_run=True)
        self.assertEqual(summary["newly_harvested"], 1)
        self.assertFalse((self.tmp / "system" / "proposed" / "pending").exists())

    def test_harvest_reads_generic_message_list_with_top_level_roles(self) -> None:
        """A JSON array of ``{"role", "content"}`` messages: only the assistant's harvest."""
        self.log.write_text(
            json.dumps(
                [
                    {"role": "user", "content": "note [[lesson: from a user | scope: program:crm]]"},
                    {"role": "assistant", "content": "[[lesson: from the assistant | scope: program:crm]]"},
                    {"role": "system", "content": "[[lesson: from the system | scope: program:crm]]"},
                ]
            ),
            encoding="utf-8",
        )
        summary = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(summary["markers_total"], 1)
        self.assertEqual(summary["newly_harvested"], 1)
        raw = self.pending()[0].read_text(encoding="utf-8")
        self.assertIn("from the assistant", raw)
        self.assertNotIn("from a user", raw)
        self.assertNotIn("from the system", raw)


# --- pipeline integration + CLI -----------------------------------------------


class PipelineAndCliTests(TempDirTestCase):
    def test_harvested_marker_auto_accepted(self) -> None:
        scaffold_knowledge(self.tmp)
        write_jsonl(
            self.log,
            [assistant_record("[[lesson: a real failure | scope: program:crm | type: failure]]")],
        )
        ses.harvest(self.log, repo_root=self.tmp)
        pending = self.pending()
        self.assertEqual(len(pending), 1)
        decision = classifier.process_file(pending[0], repo_root=self.tmp)
        self.assertEqual(decision["action"], "auto_accept", decision["reason"])

    def test_main_cli(self) -> None:
        write_jsonl(self.log, [assistant_record("[[lesson: x | scope: program:crm]]")])
        stdout = io.StringIO()
        rc = ses.main(["--file", str(self.log)], repo_root=self.tmp, stdout=stdout)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(stdout.getvalue())["newly_harvested"], 1)

    def test_main_cli_missing_file(self) -> None:
        stderr = io.StringIO()
        rc = ses.main(["--file", str(self.tmp / "nope.jsonl")], repo_root=self.tmp, stderr=stderr)
        self.assertEqual(rc, 2)
        self.assertIn("not found", stderr.getvalue())


# --- only the assistant's own prose is harvested --------------------------------


class AssistantOnlyTests(TempDirTestCase):
    def test_harvest_ignores_non_assistant_markers(self) -> None:
        """Markers quoted in user prompts or tool output are NOT harvested."""
        write_jsonl(self.log, [
            _user_record("please note [[lesson: from a user | scope: program:crm]]"),
            _user_record([
                {"type": "tool_result",
                 "content": "[[lesson: from tool output | scope: program:crm]]"},
            ]),
            assistant_record("[[lesson: from the assistant | scope: program:crm]]"),
        ])
        summary = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(summary["markers_total"], 1)  # only the assistant's
        self.assertEqual(summary["newly_harvested"], 1)
        pending = self.pending()
        self.assertEqual(len(pending), 1)
        raw = pending[0].read_text(encoding="utf-8")
        self.assertIn("from the assistant", raw)
        self.assertNotIn("from a user", raw)
        self.assertNotIn("from tool output", raw)

    def test_harvest_ignores_assistant_tool_call_markers(self) -> None:
        """A marker inside the assistant's own tool-call arguments (code it wrote)
        is not a lesson: only assistant text blocks are harvested."""
        write_jsonl(self.log, [{
            "type": "assistant",
            "message": {"role": "assistant", "content": [
                {"type": "tool_use", "name": "Write",
                 "input": {"content": "x = '[[lesson: in code | scope: program:crm]]'"}},
            ]},
        }])
        summary = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(summary["markers_total"], 0)
        self.assertEqual(summary["newly_harvested"], 0)

    def test_harvest_ignores_top_level_role_user_records(self) -> None:
        """A top-level ``"role": "user"`` record in JSONL is never harvested."""
        write_jsonl(self.log, [
            {"role": "user", "content": "[[lesson: from a user | scope: program:crm]]"},
            {"role": "assistant", "content": [
                {"type": "text", "text": "[[lesson: from the assistant | scope: program:crm]]"},
            ]},
        ])
        summary = ses.harvest(self.log, repo_root=self.tmp)
        self.assertEqual(summary["markers_total"], 1)
        self.assertEqual(summary["newly_harvested"], 1)
        raw = self.pending()[0].read_text(encoding="utf-8")
        self.assertIn("from the assistant", raw)
        self.assertNotIn("from a user", raw)


if __name__ == "__main__":
    unittest.main()

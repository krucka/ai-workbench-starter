"""Tests for the commit-trailer collector, :mod:`system.reflect.from_git_commit`.

Every test runs against a temporary hub with a fake ``git`` runner, except where
the parsed log is fed in directly; nothing here touches a real repository.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from system import envelope as env  # noqa: E402
from system.absorb import writer as absorb_writer  # noqa: E402
from system.curator import classifier  # noqa: E402
from system.reflect import from_git_commit as gc  # noqa: E402


@dataclass
class FakeCompleted:
    returncode: int
    stdout: str = ""
    stderr: str = ""


def make_runner(commits: list[tuple[str, str, str]], *, returncode: int = 0, stderr: str = ""):
    """Build a fake subprocess.run that emits the collector's separator-delimited log.

    Each commit is (sha, subject, body), newest first as ``git log`` lists them.
    """
    records = []
    for sha, subject, body in commits:
        records.append(gc._FIELD_SEP.join([sha, subject, body]) + gc._RECORD_SEP)
    output = "\n".join(records)

    def runner(cmd, capture_output=True, text=True, encoding="utf-8"):  # noqa: ARG001
        return FakeCompleted(returncode=returncode, stdout=output, stderr=stderr)

    return runner


def scaffold_knowledge(root: Path) -> None:
    crm = root / "knowledge" / "programs" / "crm"
    crm.mkdir(parents=True)
    (crm / "failures.md").write_text("# Failures\n\n## Entries\n", encoding="utf-8")
    (crm / "api-reference.md").write_text("# API\n", encoding="utf-8")


def pending_files(root: Path) -> list[Path]:
    return sorted((root / "system" / "proposed" / "pending").glob("*.json"))


def _routed(triples):
    return [
        (e["proposed_lesson"]["scope"], e["proposed_lesson"]["type"], e["proposed_destination"])
        for _, _, e in triples
    ]


class TempDirTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()


# --- trailer parsing ----------------------------------------------------------


class TrailerParsingTests(unittest.TestCase):
    def test_parse_trailers_basic(self) -> None:
        body = (
            "Some body text.\n\n"
            "Lesson: The CRM search API caps results at 100 rows.\n"
            "Scope: program:crm\n"
            "LessonType: api-reference\n"
        )
        trailers = gc.parse_trailers(body)
        self.assertEqual(trailers["lesson"], ["The CRM search API caps results at 100 rows."])
        self.assertEqual(trailers["scope"], ["program:crm"])
        self.assertEqual(trailers["lessontype"], ["api-reference"])

    def test_parse_trailers_multiple_lessons(self) -> None:
        body = "Lesson: first lesson.\nLesson: second lesson.\nScope: program:crm\n"
        trailers = gc.parse_trailers(body)
        self.assertEqual(trailers["lesson"], ["first lesson.", "second lesson."])

    def test_parse_trailers_ignores_non_trailer_lines(self) -> None:
        body = "Just prose here.\nNo colon trailers.\n"
        self.assertEqual(gc.parse_trailers(body), {})


# --- scope / type --------------------------------------------------------------


class ScopeTypeTests(unittest.TestCase):
    def test_group_scope_prefers_valid_trailer(self) -> None:
        commit = gc.Commit("abc", "subj", "Lesson: x\nScope: program:crm\n")
        groups, _ = gc.parse_lesson_groups(commit.body)
        self.assertEqual(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None),
            "program:crm",
        )

    def test_group_scope_falls_back_to_default_for_freeform_scope(self) -> None:
        # An attribution Scope: trailer is free-form, so it is not a lesson scope.
        commit = gc.Commit("abc", "subj", "Lesson: x\nScope: collector cleanup\n")
        groups, _ = gc.parse_lesson_groups(commit.body)
        self.assertIsNone(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None)
        )
        self.assertEqual(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope="program:crm"),
            "program:crm",
        )

    def test_group_type_defaults_to_pattern(self) -> None:
        self.assertEqual(gc.resolve_type_for_group(None), "pattern")
        self.assertEqual(gc.resolve_type_for_group("failure"), "failure")
        # Unknown type -> default.
        self.assertEqual(gc.resolve_type_for_group("bogus"), "pattern")


# --- per-lesson grouping (squash-merge bodies) ----------------------------------


class PerLessonGroupingTests(TempDirTestCase):
    def test_squash_body_groups_scope_and_type_per_lesson(self) -> None:
        """The squash shape: attribution scopes and per-lesson trailers interleaved."""
        body = (
            "Squash summary prose.\n"
            "\n"
            "Scope: spreadsheet-automation M1\n"  # free-form attribution: ignored
            "\n"
            "Lesson: recovery model lesson.\n"
            "Scope: program:spreadsheet\n"
            "LessonType: pattern\n"
            "\n"
            "Lesson: a failure lesson.\n"
            "Scope: program:spreadsheet\n"
            "LessonType: failure\n"
            "\n"
            "Lesson: a crm lesson.\n"
            "Scope: program:crm\n"
            "LessonType: api-reference\n"
        )
        commit = gc.Commit("mainsha", "subj (#9)", body)
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(len(triples), 3)
        routed = _routed(triples)
        self.assertEqual(
            routed[0],
            (
                "program:spreadsheet", "pattern",
                "knowledge/programs/spreadsheet/patterns/lessons-from-commits.md",
            ),
        )
        self.assertEqual(
            routed[1],
            ("program:spreadsheet", "failure", "knowledge/programs/spreadsheet/failures.md"),
        )
        self.assertEqual(
            routed[2],
            ("program:crm", "api-reference", "knowledge/programs/crm/api-reference.md"),
        )

    def test_block_defaults_apply_to_following_lesson(self) -> None:
        body = (
            "Scope: program:crm\n"
            "LessonType: failure\n"
            "Lesson: trailer block with scope first.\n"
        )
        groups, prose = gc.parse_lesson_groups(body)
        self.assertEqual(prose, 0)
        self.assertEqual(
            groups,
            [{"text": "trailer block with scope first.", "scope": "program:crm", "type": "failure"}],
        )

    def test_orphan_scope_after_blank_line_recovered_via_commit_fallback(self) -> None:
        body = "Lesson: x.\n\nScope: program:crm\n"
        commit = gc.Commit("abc", "subj", body)
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(len(triples), 1)
        self.assertEqual(triples[0][2]["proposed_lesson"]["scope"], "program:crm")

    def test_shared_trailing_trailers_apply_to_all_lessons_in_block(self) -> None:
        """Several Lesson: lines followed by ONE shared Scope: + LessonType: must
        all route as that scope and type, not default to pattern."""
        body = (
            "Lesson: The CRM bulk API rejects batches over 200 records.\n"
            "Lesson: The CRM search endpoint lags writes by about a minute.\n"
            "Lesson: CRM webhooks retry three times, then drop the event.\n"
            "Lesson: The CRM export reports times in the account's time zone.\n"
            "Scope: program:crm\n"
            "LessonType: api-reference\n"
        )
        commit = gc.Commit("abcd1234aaaa", "subj (#9)", body)
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(len(triples), 4)
        for _, _, envelope in triples:
            self.assertEqual(envelope["proposed_lesson"]["scope"], "program:crm")
            self.assertEqual(envelope["proposed_lesson"]["type"], "api-reference")
            self.assertEqual(
                envelope["proposed_destination"], "knowledge/programs/crm/api-reference.md"
            )

    def test_wrapped_lesson_continuation_joined(self) -> None:
        """Real lessons wrap at the commit editor's ~72 columns: following
        non-trailer lines are continuation text, not prose."""
        body = (
            "Lesson: CRM merge-duplicates on contacts that share an email silently fuses\n"
            "them; a contact-count check after the merge is the cheap tripwire.\n"
            "Scope: program:crm\n"
            "LessonType: pattern\n"
        )
        groups, prose = gc.parse_lesson_groups(body)
        self.assertEqual(prose, 0)
        self.assertEqual(
            groups,
            [
                {
                    "text": (
                        "CRM merge-duplicates on contacts that share an email silently fuses "
                        "them; a contact-count check after the merge is the cheap tripwire."
                    ),
                    "scope": "program:crm",
                    "type": "pattern",
                }
            ],
        )

    def test_distinct_types_in_block_do_not_bleed_to_untyped_lesson(self) -> None:
        body = (
            "Lesson: typed as failure.\n"
            "LessonType: failure\n"
            "Lesson: typed as api-reference.\n"
            "LessonType: api-reference\n"
            "Lesson: untyped stays default.\n"
            "Scope: program:crm\n"
        )
        groups, _ = gc.parse_lesson_groups(body)
        self.assertEqual([g["type"] for g in groups], ["failure", "api-reference", None])
        self.assertEqual(gc.resolve_type_for_group(groups[2]["type"]), "pattern")
        # The single distinct Scope: is shared by every lesson in the block.
        self.assertTrue(all(g["scope"] == "program:crm" for g in groups))

    def test_wrapped_prose_lesson_line_skipped(self) -> None:
        # Wrapped prose can put "Lesson:" at the start of a line.
        body = (
            "knowledge/index.md deliberately untouched (curator-mediated); the five\n"
            "Lesson: trailers from this session are harvested into\n"
            "system/proposed/pending/ for classification.\n"
            "\n"
            "Lesson: a real lesson.\n"
            "Scope: program:spreadsheet\n"
        )
        groups, prose = gc.parse_lesson_groups(body)
        self.assertEqual(prose, 1)
        self.assertEqual([g["text"] for g in groups], ["a real lesson."])

    def test_harvest_reports_skipped_prose(self) -> None:
        runner = make_runner(
            [("sha1", "docs commit",
              "prose mentioning the convention wraps like\n"
              "Lesson: trailers from this session are harvested into\n"
              "the pending queue.\n")]
        )
        summary = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(summary["skipped_prose"], 1)
        self.assertEqual(summary["newly_harvested"], 0)


# --- trailer-routing contract locks -------------------------------------------
#
# Explicitly named tests for the per-lesson resolution contract documented in
# the module docstring and docs/knowledge-loop.md. They overlap with the tests
# above on purpose so the contract is unmistakable; they must never contradict
# them.

# (1) Several Lesson: lines in ONE contiguous block, each with its own trailers.

_CONTIGUOUS_PER_LESSON_BODY = (
    "Lesson: The CRM search API caps results at 100 rows.\n"
    "Scope: program:crm\n"
    "LessonType: api-reference\n"
    "Lesson: Spreadsheet macros must release their file handles on close.\n"
    "Scope: program:spreadsheet\n"
    "LessonType: failure\n"
)

# (2) A squash-merge body: several commit footers concatenated, each carrying
#     routing trailers PLUS attribution trailers.

_SQUASH_BODY = (
    "* first commit subject\n"
    "\n"
    "Lesson: lesson from commit A.\n"
    "Scope: program:crm\n"
    "LessonType: api-reference\n"
    "\n"
    "Agent: Claude\n"
    "Session: 2026-08-01\n"
    "Scope: crm search fix\n"
    "\n"
    "* second commit subject\n"
    "\n"
    "Lesson: lesson from commit B.\n"
    "Scope: program:spreadsheet\n"
    "LessonType: failure\n"
    "\n"
    "Agent: Claude\n"
    "Session: 2026-08-02\n"
    "Scope: spreadsheet macro cleanup\n"
)

# (3) Free-form attribution Scope: values are never routing scopes.

_FREEFORM_SCOPES = [
    "operating doctrine docs",
    "from-git-commit",
    "spreadsheet-automation M1",
]


class RoutingContractTests(TempDirTestCase):
    def test_contiguous_block_each_lesson_takes_its_own_following_scope_and_type(self) -> None:
        """No blank lines at all: ``Lesson; Scope; LessonType; Lesson; Scope;
        LessonType``. Each lesson must pick up the trailers that FOLLOW it, not the
        other lesson's (unlike the blank-separated squash shape and the
        single-shared-Scope shape)."""
        groups, prose = gc.parse_lesson_groups(_CONTIGUOUS_PER_LESSON_BODY)
        self.assertEqual(prose, 0)
        self.assertEqual(
            groups,
            [
                {
                    "text": "The CRM search API caps results at 100 rows.",
                    "scope": "program:crm",
                    "type": "api-reference",
                },
                {
                    "text": "Spreadsheet macros must release their file handles on close.",
                    "scope": "program:spreadsheet",
                    "type": "failure",
                },
            ],
        )

    def test_contiguous_block_per_lesson_trailers_route_destinations_independently(self) -> None:
        commit = gc.Commit("abc", "subj", _CONTIGUOUS_PER_LESSON_BODY)
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(
            _routed(triples),
            [
                ("program:crm", "api-reference", "knowledge/programs/crm/api-reference.md"),
                ("program:spreadsheet", "failure", "knowledge/programs/spreadsheet/failures.md"),
            ],
        )
        # Sanity: neither lesson bled into the other's routing.
        texts = [e["source_context"]["lesson_text"] for _, _, e in triples]
        self.assertEqual(
            texts,
            [
                "The CRM search API caps results at 100 rows.",
                "Spreadsheet macros must release their file handles on close.",
            ],
        )

    def test_squash_merge_concatenated_footers_each_lesson_keeps_own_scope_and_type(self) -> None:
        groups, prose = gc.parse_lesson_groups(_SQUASH_BODY)
        self.assertEqual(prose, 0)
        self.assertEqual(
            groups,
            [
                {"text": "lesson from commit A.", "scope": "program:crm", "type": "api-reference"},
                {"text": "lesson from commit B.", "scope": "program:spreadsheet", "type": "failure"},
            ],
        )

    def test_squash_merge_concatenated_footers_route_without_default_scope(self) -> None:
        commit = gc.Commit("mainsha", "feature branch (#15)", _SQUASH_BODY)
        # Attribution Scope: values ARE parsed as trailers at the commit level...
        self.assertIn("crm search fix", commit.trailers["scope"])
        self.assertIn("spreadsheet macro cleanup", commit.trailers["scope"])
        # ...but never become routing scopes.
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(
            _routed(triples),
            [
                ("program:crm", "api-reference", "knowledge/programs/crm/api-reference.md"),
                ("program:spreadsheet", "failure", "knowledge/programs/spreadsheet/failures.md"),
            ],
        )
        scopes = {e["proposed_lesson"]["scope"] for _, _, e in triples}
        self.assertNotIn("crm search fix", scopes)
        self.assertNotIn("spreadsheet macro cleanup", scopes)

    def test_squash_merge_concatenated_footers_harvest_both_lessons(self) -> None:
        runner = make_runner([("mainsha", "feature branch (#15)", _SQUASH_BODY)])
        summary = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(summary["commits_with_lessons"], 1)
        self.assertEqual(summary["skipped_no_scope"], 0)
        self.assertEqual(summary["newly_harvested"], 2)
        pending = pending_files(self.tmp)
        self.assertEqual(len(pending), 2)
        written = {
            (d["proposed_lesson"]["scope"], d["proposed_lesson"]["type"])
            for d in (json.loads(p.read_text(encoding="utf-8")) for p in pending)
        }
        self.assertEqual(
            written, {("program:crm", "api-reference"), ("program:spreadsheet", "failure")}
        )

    def test_freeform_attribution_scope_is_not_a_routing_scope(self) -> None:
        for freeform in _FREEFORM_SCOPES:
            with self.subTest(freeform=freeform):
                body = f"Lesson: some lesson.\nScope: {freeform}\n"
                commit = gc.Commit("abc", "subj", body)
                groups, _ = gc.parse_lesson_groups(body)
                # The parser attaches the raw string to the group...
                self.assertEqual(groups[0]["scope"], freeform)
                # ...but resolution rejects it, and with nothing else it is None.
                self.assertIsNone(
                    gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None)
                )
                self.assertEqual(
                    gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None),
                    [],
                )

    def test_freeform_attached_scope_falls_back_to_valid_commit_level_scope(self) -> None:
        """A lesson whose OWN Scope: is free-form still routes to the first VALID
        Scope: found anywhere in the commit, never to the free-form string."""
        for freeform in _FREEFORM_SCOPES:
            with self.subTest(freeform=freeform):
                body = (
                    f"Lesson: some lesson.\n"
                    f"Scope: {freeform}\n"
                    "\n"
                    "Agent: Claude\n"
                    "Session: 2026-08-14\n"
                    "Scope: program:crm\n"
                )
                commit = gc.Commit("abc", "subj", body)
                groups, _ = gc.parse_lesson_groups(body)
                self.assertEqual(groups[0]["scope"], freeform)
                self.assertEqual(
                    gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None),
                    "program:crm",
                )
                triples = gc.build_envelopes_for_commit(
                    commit, repo_root=self.tmp, default_scope=None
                )
                self.assertEqual(len(triples), 1)
                self.assertEqual(triples[0][2]["proposed_lesson"]["scope"], "program:crm")
                self.assertNotEqual(triples[0][2]["proposed_lesson"]["scope"], freeform)

    def test_freeform_attached_scope_falls_back_to_later_lessons_valid_scope_in_squash_body(
        self,
    ) -> None:
        """Squash-style concatenated body: lesson A carries ONLY a free-form
        attribution Scope:; lesson B (a later commit's footer) has a real
        ``Scope: program:spreadsheet``. Current behavior: the commit-level
        first-valid-Scope fallback routes lesson A to program:spreadsheet (B's
        scope), never to the free-form string, while A keeps its own LessonType."""
        body = (
            "* first commit subject\n"
            "\n"
            "Lesson: lesson from commit A.\n"
            "Scope: crm search fix\n"  # free-form attribution only
            "LessonType: api-reference\n"
            "\n"
            "Agent: Claude\n"
            "Session: 2026-08-01\n"
            "\n"
            "* second commit subject\n"
            "\n"
            "Lesson: lesson from commit B.\n"
            "Scope: program:spreadsheet\n"
            "LessonType: failure\n"
            "\n"
            "Agent: Claude\n"
            "Session: 2026-08-02\n"
            "Scope: spreadsheet macro cleanup\n"
        )
        commit = gc.Commit("mainsha", "feature branch (#16)", body)
        groups, prose = gc.parse_lesson_groups(body)
        self.assertEqual(prose, 0)
        # Parse level: A's own scope IS the free-form string; B's is valid.
        self.assertEqual(
            groups,
            [
                {"text": "lesson from commit A.", "scope": "crm search fix", "type": "api-reference"},
                {"text": "lesson from commit B.", "scope": "program:spreadsheet", "type": "failure"},
            ],
        )
        self.assertEqual(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None),
            "program:spreadsheet",
        )
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(
            _routed(triples),
            [
                (
                    "program:spreadsheet", "api-reference",
                    "knowledge/programs/spreadsheet/api-reference.md",
                ),
                ("program:spreadsheet", "failure", "knowledge/programs/spreadsheet/failures.md"),
            ],
        )
        for _, _, envelope in triples:
            self.assertNotIn(
                envelope["proposed_lesson"]["scope"],
                ("crm search fix", "spreadsheet macro cleanup"),
            )

    def test_freeform_scope_before_lesson_block_does_not_leak_as_leading_default(self) -> None:
        """Attribution Scope: ABOVE the lesson. Blank-separated it is not even a
        leading default; contiguous it IS picked up as the block's leading
        default at parse level, but either way resolution rejects it and the
        lesson is skipped."""
        separated = (
            "Scope: spreadsheet-automation M1\n"
            "\n"
            "Lesson: some lesson.\n"
            "LessonType: failure\n"
        )
        commit = gc.Commit("abc", "subj", separated)
        groups, _ = gc.parse_lesson_groups(separated)
        self.assertEqual(groups, [{"text": "some lesson.", "scope": None, "type": "failure"}])
        self.assertIsNone(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None)
        )
        self.assertEqual(
            gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None), []
        )

        contiguous = (
            "Scope: spreadsheet-automation M1\n"
            "Lesson: some lesson.\n"
            "LessonType: failure\n"
        )
        commit = gc.Commit("abc", "subj", contiguous)
        groups, _ = gc.parse_lesson_groups(contiguous)
        self.assertEqual(
            groups,
            [{"text": "some lesson.", "scope": "spreadsheet-automation M1", "type": "failure"}],
        )
        self.assertIsNone(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None)
        )
        self.assertEqual(
            gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None), []
        )

    # (4) No resolvable scope -> skipped, never guessed.

    def test_lesson_with_no_scope_anywhere_is_skipped_not_guessed(self) -> None:
        # The lesson text, the type and the subject all point loudly at the crm
        # program; the collector must NOT infer program:crm from any of it.
        body = (
            "Lesson: crm search caps at 100 rows (knowledge/programs/crm).\n"
            "LessonType: api-reference\n"
        )
        commit = gc.Commit("abc", "crm: fix the search page size", body)
        groups, _ = gc.parse_lesson_groups(body)
        self.assertIsNone(groups[0]["scope"])
        self.assertIsNone(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None)
        )
        self.assertEqual(
            gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None), []
        )

    def test_lesson_with_only_freeform_scope_is_skipped_not_guessed(self) -> None:
        body = (
            "Lesson: crm search caps at 100 rows.\n"
            "LessonType: api-reference\n"
            "\n"
            "Agent: Claude\n"
            "Session: 2026-08-14\n"
            "Scope: from-git-commit\n"
        )
        commit = gc.Commit("abc", "crm: fix the search page size", body)
        self.assertEqual(commit.trailers["scope"], ["from-git-commit"])
        groups, _ = gc.parse_lesson_groups(body)
        self.assertIsNone(
            gc.resolve_scope_for_group(groups[0]["scope"], commit, default_scope=None)
        )
        self.assertEqual(
            gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None), []
        )

    def test_harvest_skips_unscoped_lessons_and_writes_nothing(self) -> None:
        runner = make_runner(
            [
                # (a) Lesson: with no Scope: at all.
                ("sha1", "crm: fix the search page size",
                 "Lesson: crm search caps at 100 rows.\nLessonType: api-reference\n"),
                # (b) Lesson: whose only Scope: is free-form attribution.
                ("sha2", "docs: operating doctrine",
                 "Lesson: doctrine lesson.\n\nAgent: Claude\nScope: operating doctrine docs\n"),
            ]
        )
        summary = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(summary["commits_scanned"], 2)
        self.assertEqual(summary["skipped_no_scope"], 2)
        self.assertEqual(summary["commits_with_lessons"], 0)
        self.assertEqual(summary["newly_harvested"], 0)
        self.assertEqual(summary["written"], [])
        self.assertFalse((self.tmp / "system" / "proposed" / "pending").exists())


# (5) Blank-line regression lock. This encodes CURRENT collector behavior: a
#     blank line between the Lesson: line(s) and the Scope:/LessonType: lines
#     changes what is harvested. Scope survives via the commit-level fallback;
#     LessonType has no such fallback and is LOST (falls to ``pattern``). Do not
#     "fix" these expectations without changing the collector deliberately.

_PAIRED_LESSONS = "Lesson: first lesson.\nLesson: second lesson.\n"
_PAIRED_TRAILERS = "Scope: program:crm\nLessonType: api-reference\n"
_CONTIGUOUS_BODY = _PAIRED_LESSONS + _PAIRED_TRAILERS
_BLANK_SEPARATED_BODY = _PAIRED_LESSONS + "\n" + _PAIRED_TRAILERS


class BlankLineLockTests(TempDirTestCase):
    def test_locked_blank_line_before_trailers_contiguous_side_keeps_scope_and_type(self) -> None:
        groups, prose = gc.parse_lesson_groups(_CONTIGUOUS_BODY)
        self.assertEqual(prose, 0)
        self.assertEqual(
            groups,
            [
                {"text": "first lesson.", "scope": "program:crm", "type": "api-reference"},
                {"text": "second lesson.", "scope": "program:crm", "type": "api-reference"},
            ],
        )
        self.assertEqual(
            [gc.resolve_type_for_group(g["type"]) for g in groups],
            ["api-reference", "api-reference"],
        )

    def test_locked_blank_line_before_trailers_keeps_scope_but_drops_type_blank_side(self) -> None:
        groups, prose = gc.parse_lesson_groups(_BLANK_SEPARATED_BODY)
        self.assertEqual(prose, 0)
        # The blank line closes the lesson block: neither lesson gets the trailers.
        self.assertEqual(
            groups,
            [
                {"text": "first lesson.", "scope": None, "type": None},
                {"text": "second lesson.", "scope": None, "type": None},
            ],
        )
        # Type resolution has no commit-level fallback -> default ``pattern``.
        self.assertEqual(
            [gc.resolve_type_for_group(g["type"]) for g in groups], ["pattern", "pattern"]
        )
        # Scope resolution DOES fall back to the first valid Scope: in the commit.
        commit = gc.Commit("abc", "subj", _BLANK_SEPARATED_BODY)
        self.assertEqual(
            [gc.resolve_scope_for_group(g["scope"], commit, default_scope=None) for g in groups],
            ["program:crm", "program:crm"],
        )

    def test_locked_blank_line_before_trailers_paired_envelope_comparison(self) -> None:
        contiguous = gc.build_envelopes_for_commit(
            gc.Commit("abc", "subj", _CONTIGUOUS_BODY), repo_root=self.tmp, default_scope=None
        )
        blank = gc.build_envelopes_for_commit(
            gc.Commit("abc", "subj", _BLANK_SEPARATED_BODY), repo_root=self.tmp, default_scope=None
        )
        # Both sides still emit one envelope per lesson (scope was recovered).
        self.assertEqual(len(contiguous), 2)
        self.assertEqual(len(blank), 2)
        self.assertEqual(
            _routed(contiguous),
            [
                ("program:crm", "api-reference", "knowledge/programs/crm/api-reference.md"),
                ("program:crm", "api-reference", "knowledge/programs/crm/api-reference.md"),
            ],
        )
        # LOCKED DIFFERENCE: the blank line silently downgrades api-reference ->
        # pattern and re-routes both lessons to the patterns file.
        self.assertEqual(
            _routed(blank),
            [
                ("program:crm", "pattern", "knowledge/programs/crm/patterns/lessons-from-commits.md"),
                ("program:crm", "pattern", "knowledge/programs/crm/patterns/lessons-from-commits.md"),
            ],
        )
        self.assertNotEqual(_routed(contiguous), _routed(blank))

    def test_locked_blank_line_before_trailers_harvest_counts_match_on_both_sides(self) -> None:
        contiguous_root = self.tmp / "contiguous"
        blank_root = self.tmp / "blank"
        contiguous_root.mkdir()
        blank_root.mkdir()
        a = gc.harvest(
            repo_root=contiguous_root,
            runner=make_runner([("sha1", "subj", _CONTIGUOUS_BODY)]),
        )
        b = gc.harvest(
            repo_root=blank_root,
            runner=make_runner([("sha1", "subj", _BLANK_SEPARATED_BODY)]),
        )
        for summary in (a, b):
            self.assertEqual(summary["commits_with_lessons"], 1)
            self.assertEqual(summary["skipped_no_scope"], 0)
            self.assertEqual(summary["newly_harvested"], 2)
        a_types = sorted(
            json.loads(p.read_text(encoding="utf-8"))["proposed_lesson"]["type"]
            for p in pending_files(contiguous_root)
        )
        b_types = sorted(
            json.loads(p.read_text(encoding="utf-8"))["proposed_lesson"]["type"]
            for p in pending_files(blank_root)
        )
        self.assertEqual(a_types, ["api-reference", "api-reference"])
        self.assertEqual(b_types, ["pattern", "pattern"])  # LOCKED: type lost across the blank line

    def test_locked_blank_line_between_lessons_isolates_first_lesson_from_trailers(self) -> None:
        """A blank line BETWEEN two Lesson: lines. The first lesson is in its own
        block with no trailers; the second keeps its own. Current behavior: the
        first lesson gets its scope via the commit fallback but its type falls to
        ``pattern``; the second lesson keeps api-reference."""
        body = (
            "Lesson: first lesson.\n"
            "\n"
            "Lesson: second lesson.\n"
            "Scope: program:crm\n"
            "LessonType: api-reference\n"
        )
        groups, prose = gc.parse_lesson_groups(body)
        self.assertEqual(prose, 0)
        self.assertEqual(
            groups,
            [
                {"text": "first lesson.", "scope": None, "type": None},
                {"text": "second lesson.", "scope": "program:crm", "type": "api-reference"},
            ],
        )
        triples = gc.build_envelopes_for_commit(
            gc.Commit("abc", "subj", body), repo_root=self.tmp, default_scope=None
        )
        self.assertEqual(
            _routed(triples),
            [
                ("program:crm", "pattern", "knowledge/programs/crm/patterns/lessons-from-commits.md"),
                ("program:crm", "api-reference", "knowledge/programs/crm/api-reference.md"),
            ],
        )

    def test_destination_routing(self) -> None:
        cases = [
            ("program:crm", "failure", "knowledge/programs/crm/failures.md"),
            ("program:crm", "api-reference", "knowledge/programs/crm/api-reference.md"),
            ("program:crm", "pattern", "knowledge/programs/crm/patterns/lessons-from-commits.md"),
            ("program:crm", "meta", "knowledge/programs/crm/patterns/lessons-from-commits.md"),
            # Project scopes route typed lessons like programs do.
            ("project:onboarding", "failure", "knowledge/projects/onboarding/failures.md"),
            ("project:onboarding", "api-reference", "knowledge/projects/onboarding/api-reference.md"),
            ("project:website", "pattern", "knowledge/projects/website/lessons-from-commits.md"),
            ("project:website", "meta", "knowledge/projects/website/lessons-from-commits.md"),
            # A domain is a single file: every type lands there.
            ("domain:writing", "pattern", "knowledge/domains/writing.md"),
            ("domain:writing", "failure", "knowledge/domains/writing.md"),
            ("domain:writing", "api-reference", "knowledge/domains/writing.md"),
        ]
        for scope, ltype, expected in cases:
            with self.subTest(scope=scope, type=ltype):
                self.assertEqual(gc.destination_for(scope, ltype), expected)


# --- envelope construction ----------------------------------------------------


class EnvelopeConstructionTests(TempDirTestCase):
    def test_failure_envelope_has_dated_header_and_is_low_append(self) -> None:
        commit = gc.Commit(
            "deadbeefcafe", "fix the thing",
            "Lesson: exports of archived deals return an empty file.\n"
            "Scope: program:crm\nLessonType: failure\n",
        )
        pairs = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(len(pairs), 1)
        sha_hash, content_hash, envelope = pairs[0]
        self.assertEqual(sha_hash, "deadbeefcafe:0")
        self.assertTrue(content_hash.startswith("lesson:"))
        self.assertEqual(envelope["source"], "git_commit")
        self.assertEqual(envelope["proposed_lesson"]["confidence"], "low")
        self.assertEqual(envelope["proposed_edit"]["operation"], "append")
        self.assertEqual(envelope["proposed_lesson"]["type"], "failure")
        self.assertTrue(envelope["proposed_edit"]["content"].startswith("### "))
        self.assertEqual(
            envelope["proposed_destination"], "knowledge/programs/crm/failures.md"
        )

    def test_all_envelopes_pass_validate(self) -> None:
        commit = gc.Commit(
            "abc123", "subj",
            "Lesson: a pattern lesson.\nLesson: another one.\nScope: program:crm\n",
        )
        pairs = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(len(pairs), 2)
        for _, _, envelope in pairs:
            env.validate_envelope(envelope, repo_root=self.tmp)

    def test_envelope_source_context_carries_full_lesson_text(self) -> None:
        long_text = "a lesson far beyond the two-hundred-character claim truncation " * 5
        long_text = long_text.strip()
        commit = gc.Commit("abc123", "subj", f"Lesson: {long_text}\nScope: program:crm\n")
        _, content_hash, envelope = gc.build_envelopes_for_commit(
            commit, repo_root=self.tmp, default_scope=None
        )[0]
        self.assertEqual(envelope["source_context"]["lesson_text"], long_text)
        # The dedup key comes from the full lesson text, not the truncated claim.
        self.assertTrue(envelope["proposed_lesson"]["claim"].endswith("…"))
        recovered = gc.lesson_content_hash(
            scope="program:crm", lesson_type="pattern", text=long_text
        )
        self.assertEqual(recovered, content_hash)


# --- durable citations ------------------------------------------------------------


class DurableCitationTests(TempDirTestCase):
    def test_pr_number_from_subject(self) -> None:
        self.assertEqual(gc.pr_number_from_subject("fix the thing (#12)"), 12)
        self.assertEqual(gc.pr_number_from_subject("fix the thing (#12) "), 12)
        self.assertIsNone(gc.pr_number_from_subject("fix the thing #12"))
        self.assertIsNone(gc.pr_number_from_subject("revert (#12) then more words"))
        self.assertIsNone(gc.pr_number_from_subject("plain subject"))

    def test_content_cites_pr_for_squash_merge_subject(self) -> None:
        commit = gc.Commit(
            "0abc1234deadbeef", "crm: close stale sessions (#34)",
            "Lesson: open sessions need a close handler.\n"
            "Scope: program:crm\nLessonType: failure\n",
        )
        _, _, envelope = gc.build_envelopes_for_commit(
            commit, repo_root=self.tmp, default_scope=None
        )[0]
        content = envelope["proposed_edit"]["content"]
        self.assertIn("PR #34", content)
        self.assertIn("squash-merge commit `0abc1234`", content)
        self.assertIn('"crm: close stale sessions (#34)"', content)
        # The bare full SHA is not presented as the citation.
        self.assertNotIn("commit `0abc1234deadbeef`", content)
        self.assertEqual(envelope["source_context"]["pr_number"], 34)
        self.assertIn("PR #34", envelope["proposed_lesson"]["evidence"])

    def test_content_labels_branch_sha_ephemeral_without_pr(self) -> None:
        commit = gc.Commit(
            "feedc0ffee123456", "website: fix the footer",
            "Lesson: the footer needs a real link target.\nScope: project:website\n",
        )
        _, _, envelope = gc.build_envelopes_for_commit(
            commit, repo_root=self.tmp, default_scope=None
        )[0]
        content = envelope["proposed_edit"]["content"]
        self.assertIn("branch commit `feedc0ff`", content)
        self.assertIn("may be unreachable after a squash-merge", content)
        # The commit subject is the durable locator and must be present.
        self.assertIn('"website: fix the footer"', content)
        self.assertNotIn("pr_number", envelope["source_context"])
        self.assertIn('"website: fix the footer"', envelope["proposed_lesson"]["evidence"])

    def test_pr_hint_cited_for_branch_commits(self) -> None:
        commit = gc.Commit(
            "feedc0ffee123456", "website: fix the footer",
            "Lesson: the footer needs a real link target.\nScope: project:website\n",
        )
        _, _, envelope = gc.build_envelopes_for_commit(
            commit, repo_root=self.tmp, default_scope=None, pr_hint=7
        )[0]
        content = envelope["proposed_edit"]["content"]
        self.assertIn("superseded when PR #7 squash-merges", content)
        self.assertEqual(envelope["source_context"]["pr_number"], 7)

    def test_subject_pr_beats_pr_hint(self) -> None:
        commit = gc.Commit(
            "0abc1234deadbeef", "merged already (#34)",
            "Lesson: x.\nScope: program:crm\n",
        )
        _, _, envelope = gc.build_envelopes_for_commit(
            commit, repo_root=self.tmp, default_scope=None, pr_hint=7
        )[0]
        self.assertEqual(envelope["source_context"]["pr_number"], 34)
        self.assertIn("PR #34", envelope["proposed_edit"]["content"])

    def test_commit_without_lesson_yields_nothing(self) -> None:
        commit = gc.Commit("abc", "subj", "Scope: program:crm\n")
        self.assertEqual(
            gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None), []
        )

    def test_commit_without_scope_skipped(self) -> None:
        commit = gc.Commit("abc", "subj", "Lesson: orphan lesson with no scope.\n")
        self.assertEqual(
            gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None), []
        )

    def test_commit_reference_shapes(self) -> None:
        squash = gc.Commit("0abc1234deadbeef", "crm: close stale sessions (#34)", "")
        branch = gc.Commit("feedc0ffee123456", "website: fix the footer", "")
        self.assertEqual(
            gc.commit_reference(squash, pr_hint=7),
            ("PR #34", "PR #34 (squash-merge commit `0abc1234`).", 34),
        )
        self.assertEqual(
            gc.commit_reference(branch, pr_hint=7),
            (
                "PR #7",
                "branch commit `feedc0ff`, superseded when PR #7 squash-merges; "
                "cite the PR and the commit subject above.",
                7,
            ),
        )
        self.assertEqual(
            gc.commit_reference(branch, pr_hint=None),
            (
                "commit feedc0ff",
                "branch commit `feedc0ff`; the SHA may be unreachable after a "
                "squash-merge, so locate this lesson by the commit subject above "
                "or the merging PR.",
                None,
            ),
        )

    def test_build_content_failure_shape(self) -> None:
        commit = gc.Commit("0abc1234deadbeef", "crm: fix the export (#34)", "")
        content = gc.build_content(
            lesson_text="Exports need an explicit time zone.",
            lesson_type="failure",
            commit=commit,
            date="2026-01-02",
        )
        self.assertEqual(
            content,
            "\n".join(
                [
                    "### 2026-01-02 — Exports need an explicit time zone. (PR #34)",
                    "",
                    "**Context:** harvested by `system/reflect/from_git_commit.py` "
                    'from commit "crm: fix the export (#34)".',
                    "**Lesson:** Exports need an explicit time zone.",
                    "**Outcome:** unverified; captured from a commit trailer. Confirm "
                    "and promote (or supersede) before relying on it.",
                    "**Confidence:** low (machine-harvested from a commit trailer).",
                    "**Source:** PR #34 (squash-merge commit `0abc1234`).",
                ]
            ),
        )

    def test_build_content_section_shape(self) -> None:
        commit = gc.Commit("feedc0ffee123456", "website: fix the footer", "")
        content = gc.build_content(
            lesson_text="Footers need a real link target.",
            lesson_type="pattern",
            commit=commit,
            date="2026-01-02",
        )
        self.assertEqual(
            content,
            "\n".join(
                [
                    "## Footers need a real link target. (commit feedc0ff, unverified)",
                    "",
                    "Harvested by `system/reflect/from_git_commit.py` from commit "
                    '"website: fix the footer". **Not yet validated**: promote with a '
                    "test or evidence citation once confirmed.",
                    "",
                    "- **Lesson:** Footers need a real link target.",
                    "- **Type:** pattern",
                    "- **Source:** branch commit `feedc0ff`; the SHA may be unreachable "
                    "after a squash-merge, so locate this lesson by the commit subject "
                    "above or the merging PR.",
                    "- **Confidence:** low (harvested from a commit trailer).",
                ]
            ),
        )

    def test_build_content_headings_truncate_long_lessons(self) -> None:
        commit = gc.Commit("feedc0ffee123456", "subj", "")
        text = "word " * 40  # 200 characters
        failure = gc.build_content(
            lesson_text=text, lesson_type="failure", commit=commit, date="2026-01-02"
        )
        section = gc.build_content(
            lesson_text=text, lesson_type="pattern", commit=commit, date="2026-01-02"
        )
        clean = text.strip()
        self.assertEqual(
            failure.splitlines()[0],
            f"### 2026-01-02 — {clean[:79].rstrip()}… (commit feedc0ff)",
        )
        self.assertEqual(
            section.splitlines()[0],
            f"## {clean[:69].rstrip()}… (commit feedc0ff, unverified)",
        )
        # The full text still lands in the body.
        self.assertIn(f"**Lesson:** {text}", failure)


# --- git log parsing + harvest ------------------------------------------------


class HarvestTests(TempDirTestCase):
    def test_parse_git_log_roundtrip(self) -> None:
        runner = make_runner(
            [
                ("sha1", "subject one", "Lesson: l1.\nScope: program:crm\n"),
                ("sha2", "subject two", "no trailers here"),
            ]
        )
        output = gc.run_git_log(
            repo_root=Path("."), rev_range=None, since_ref=None, max_count=None, runner=runner
        )
        commits = gc.parse_git_log(output)
        self.assertEqual([c.sha for c in commits], ["sha1", "sha2"])
        self.assertEqual(commits[0].subject, "subject one")
        self.assertEqual(commits[0].trailers["lesson"], ["l1."])

    def test_harvest_writes_and_dedups(self) -> None:
        runner = make_runner(
            [
                ("sha1", "subj", "Lesson: lesson one.\nScope: program:crm\nLessonType: failure\n"),
                ("sha2", "subj", "plain commit, no lesson"),
            ]
        )
        first = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(first["commits_scanned"], 2)
        self.assertEqual(first["commits_with_lessons"], 1)
        self.assertEqual(first["newly_harvested"], 1)
        self.assertEqual(len(pending_files(self.tmp)), 1)

        # Re-run the identical log -> dedup, nothing new.
        second = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(second["newly_harvested"], 0)
        self.assertEqual(len(pending_files(self.tmp)), 1)

    def test_harvest_counts_skipped_no_scope(self) -> None:
        runner = make_runner([("sha1", "subj", "Lesson: orphan, no scope trailer.\n")])
        summary = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(summary["skipped_no_scope"], 1)
        self.assertEqual(summary["newly_harvested"], 0)

        # With a default scope it now harvests.
        summary2 = gc.harvest(repo_root=self.tmp, default_scope="program:crm", runner=runner)
        self.assertEqual(summary2["newly_harvested"], 1)

    def test_harvest_dry_run_writes_nothing(self) -> None:
        runner = make_runner([("sha1", "subj", "Lesson: x.\nScope: program:crm\n")])
        summary = gc.harvest(repo_root=self.tmp, dry_run=True, runner=runner)
        self.assertEqual(summary["newly_harvested"], 1)
        self.assertFalse((self.tmp / "system" / "proposed" / "pending").exists())

    def test_git_log_failure_raises(self) -> None:
        runner = make_runner([], returncode=128, stderr="fatal: bad revision")
        with self.assertRaises(gc.EnvelopeError) as ctx:
            gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertIn("git log failed (exit 128): fatal: bad revision", str(ctx.exception))

    def test_post_squash_reharvest_dedups_by_content(self) -> None:
        """A lesson harvested before the merge must not re-emit from the squash commit.

        A squash merge's default message concatenates the branch commit
        messages, so the same Lesson: trailer reappears under a brand-new SHA on
        main.
        """
        branch_runner = make_runner(
            [("branchsha1", "website: fix footer",
              "Lesson: the footer needs a real link target.\nScope: project:website\n")]
        )
        first = gc.harvest(repo_root=self.tmp, runner=branch_runner)
        self.assertEqual(first["newly_harvested"], 1)

        squash_runner = make_runner(
            [("mainsha2", "website: fix footer (#34)",
              "* website: fix footer\n\n"
              "Lesson: the footer needs a real link target.\nScope: project:website\n")]
        )
        second = gc.harvest(repo_root=self.tmp, runner=squash_runner)
        self.assertEqual(second["newly_harvested"], 0)
        self.assertEqual(len(pending_files(self.tmp)), 1)

        # Whitespace/case drift in the concatenated message still dedups.
        drift_runner = make_runner(
            [("mainsha3", "website: fix footer (#34)",
              "Lesson: The footer  needs a real link target.\nScope: project:website\n")]
        )
        third = gc.harvest(repo_root=self.tmp, runner=drift_runner)
        self.assertEqual(third["newly_harvested"], 0)

        # A genuinely different lesson under the same subject still harvests.
        new_runner = make_runner(
            [("mainsha4", "website: fix footer (#34)",
              "Lesson: a different lesson entirely.\nScope: project:website\n")]
        )
        fourth = gc.harvest(repo_root=self.tmp, runner=new_runner)
        self.assertEqual(fourth["newly_harvested"], 1)


# --- attribution: stacked-PR squash bodies credit the originating PR ----------
#
# A stacked PR (branch B cut from branch A before A merged) squash-merges with
# A's whole concatenated message re-listed at the top of B's body, Lesson:
# trailers included, ahead of B's own sections. A newest-first walk would meet
# A's lessons on B's squash commit first and credit B in every absorbed
# `**Source:**` line, so commits are walked oldest-first. The bodies keep the
# real shape: `* subject` section separators, an attribution tail with a
# free-form Scope:, and the later PR's own new lesson AFTER the re-listed body.

_EARLY_SQUASH_BODY = """\
* onboarding: kickoff checklist r2 - the hand-off gap

Lesson: After closing a customer's trial account, wait for billing to show it closed before opening the paid one - a same-day switch double-billed the first invoice.
Scope: project:onboarding
LessonType: failure
Agent: Claude
Session: 2026-03-11
Scope: onboarding kickoff checklist r2
"""

_LATE_SQUASH_BODY = _EARLY_SQUASH_BODY + """\

* onboarding: welcome call script v3

Lesson: A welcome call booked on top of an open billing ticket measures the ticket, not the call - resolve the ticket first.
Scope: project:onboarding
LessonType: failure
Agent: Claude
Session: 2026-03-14
Scope: onboarding welcome call - step ledger
"""

_SHA_EARLY = "e1" * 20
_SHA_LATE = "f2" * 20
_SUBJECT_EARLY = "onboarding: kickoff checklist arc - trial hand-off keeper (#501)"
_SUBJECT_LATE = "onboarding: welcome call script v3 (candidate) (#502)"


def _stacked_runner():
    # Newest-first, exactly as `git log` lists main after both merges landed.
    return make_runner(
        [
            (_SHA_LATE, _SUBJECT_LATE, _LATE_SQUASH_BODY),
            (_SHA_EARLY, _SUBJECT_EARLY, _EARLY_SQUASH_BODY),
        ]
    )


def _pending_by_lesson(root: Path) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in pending_files(root):
        data = json.loads(path.read_text(encoding="utf-8"))
        out[data["source_context"]["lesson_text"]] = data
    return out


def _scaffold_onboarding(root: Path) -> Path:
    project = root / "knowledge" / "projects" / "onboarding"
    project.mkdir(parents=True)
    failures = project / "failures.md"
    failures.write_text("# Failures\n\n## Entries\n", encoding="utf-8")
    return failures


class AttributionTests(TempDirTestCase):
    def test_stacked_squash_body_credits_originating_pr(self) -> None:
        summary = gc.harvest(repo_root=self.tmp, runner=_stacked_runner())
        self.assertEqual(summary["commits_scanned"], 2)
        self.assertEqual(summary["commits_with_lessons"], 2)
        # The shared lesson emits once; the later PR's own lesson is the second envelope.
        self.assertEqual(summary["newly_harvested"], 2)

        by_lesson = _pending_by_lesson(self.tmp)
        shared = next(v for k, v in by_lesson.items() if k.startswith("After closing"))
        own = next(v for k, v in by_lesson.items() if k.startswith("A welcome call"))

        ctx = shared["source_context"]
        self.assertEqual(ctx["commit_sha"], _SHA_EARLY)
        self.assertEqual(ctx["commit_subject"], _SUBJECT_EARLY)
        self.assertEqual(ctx["pr_number"], 501)
        content = shared["proposed_edit"]["content"]
        self.assertIn("**Source:** PR #501 (squash-merge commit `e1e1e1e1`).", content)
        self.assertTrue(content.splitlines()[0].endswith("(PR #501)"))
        self.assertIn(f'from commit "{_SUBJECT_EARLY}"', content)
        self.assertNotIn("502", content)
        self.assertIn("(PR #501)", shared["proposed_lesson"]["evidence"])

        # The later PR keeps the credit for the lesson it actually introduced.
        self.assertEqual(own["source_context"]["pr_number"], 502)
        self.assertEqual(own["source_context"]["commit_sha"], _SHA_LATE)
        self.assertIn(
            "PR #502 (squash-merge commit `f2f2f2f2`)", own["proposed_edit"]["content"]
        )

    def test_stacked_squash_body_records_both_shas_and_stays_deduped(self) -> None:
        runner = _stacked_runner()
        gc.harvest(repo_root=self.tmp, runner=runner)
        cursor = gc.harvest_cursor.load_cursor(self.tmp)
        seen = set(cursor[f"git:{self.tmp.resolve()}"])
        # The re-listing on the later PR is recorded (never re-emitted) even
        # though it lost the credit; the origin's own key is there too.
        self.assertIn(f"{_SHA_EARLY}:0", seen)
        self.assertIn(f"{_SHA_LATE}:0", seen)
        self.assertIn(f"{_SHA_LATE}:1", seen)
        self.assertTrue(any(key.startswith("lesson:") for key in seen))

        again = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(again["newly_harvested"], 0)
        self.assertEqual(len(pending_files(self.tmp)), 2)

    def test_earlier_pr_harvested_first_keeps_its_credit_when_later_body_relists(self) -> None:
        """Harvests before and after the merge agree: the early PR alone, then both."""
        only_early = make_runner([(_SHA_EARLY, _SUBJECT_EARLY, _EARLY_SQUASH_BODY)])
        first = gc.harvest(repo_root=self.tmp, runner=only_early)
        self.assertEqual(first["newly_harvested"], 1)

        second = gc.harvest(repo_root=self.tmp, runner=_stacked_runner())
        self.assertEqual(second["newly_harvested"], 1)  # only the later PR's own lesson is new
        by_lesson = _pending_by_lesson(self.tmp)
        shared = next(v for k, v in by_lesson.items() if k.startswith("After closing"))
        self.assertEqual(shared["source_context"]["pr_number"], 501)

    def test_oldest_carrier_wins_not_oldest_commit_in_range(self) -> None:
        """Credit goes to the earliest commit that CARRIES the lesson, not to the
        range's oldest commit: an unrelated older commit must not absorb it."""
        runner = make_runner(
            [
                ("sha3" * 10, "third (#703)",
                 "* third\n\nLesson: shared lesson.\nScope: program:crm\n"),
                ("sha2" * 10, "second (#702)",
                 "* second\n\nLesson: shared lesson.\nScope: program:crm\n"),
                ("sha1" * 10, "first (#701)",
                 "* first\n\nLesson: unrelated lesson.\nScope: program:crm\n"),
            ]
        )
        summary = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(summary["newly_harvested"], 2)
        by_lesson = _pending_by_lesson(self.tmp)
        self.assertEqual(by_lesson["shared lesson."]["source_context"]["pr_number"], 702)
        self.assertEqual(by_lesson["shared lesson."]["source_context"]["commit_sha"], "sha2" * 10)
        self.assertEqual(by_lesson["unrelated lesson."]["source_context"]["pr_number"], 701)

    def test_dry_run_credits_originating_pr_too(self) -> None:
        summary = gc.harvest(repo_root=self.tmp, runner=_stacked_runner(), dry_run=True)
        self.assertEqual(summary["newly_harvested"], 2)
        # Oldest-first walk: the origin's envelope is listed before the later PR's own.
        self.assertEqual(
            summary["written"],
            [
                "(dry-run) knowledge/projects/onboarding/failures.md",
                "(dry-run) knowledge/projects/onboarding/failures.md",
            ],
        )
        self.assertFalse((self.tmp / "system" / "proposed").exists())

    def test_run_git_log_requests_date_order(self) -> None:
        """Reversing git log only credits ancestors first if no parent is ever
        listed before its children; --date-order guarantees that, while the
        default timestamp walk merely approximates it."""
        captured: dict[str, list[str]] = {}

        def runner(cmd, capture_output=True, text=True, encoding="utf-8"):  # noqa: ARG001
            captured["cmd"] = list(cmd)
            return FakeCompleted(returncode=0, stdout="")

        gc.run_git_log(
            repo_root=Path("."), rev_range=None, since_ref="origin/main",
            max_count=None, runner=runner,
        )
        cmd = captured["cmd"]
        self.assertIn("--date-order", cmd)
        self.assertLess(cmd.index("log"), cmd.index("--date-order"))
        self.assertLess(cmd.index("--date-order"), cmd.index("origin/main..HEAD"))

    def test_stacked_squash_lesson_absorbs_with_originating_pr_source(self) -> None:
        """End to end: harvest -> classify -> absorb lands `PR #501` in failures.md."""
        failures = _scaffold_onboarding(self.tmp)
        gc.harvest(repo_root=self.tmp, runner=_stacked_runner())
        decisions = [
            classifier.process_file(path, repo_root=self.tmp)
            for path in classifier.pending_files(self.tmp)
        ]
        self.assertEqual([d["action"] for d in decisions], ["auto_accept", "auto_accept"])
        for path in absorb_writer.accepted_files(self.tmp):
            absorb_writer.absorb_file(path, repo_root=self.tmp, write_log=False)

        text = failures.read_text(encoding="utf-8")
        shared_start = text.index("After closing a customer's trial account")
        own_start = text.index("A welcome call booked on top of an open billing ticket")
        if shared_start < own_start:
            shared_entry = text[shared_start:own_start]
        else:
            shared_entry = text[shared_start:]
        self.assertIn("**Source:** PR #501 (squash-merge commit `e1e1e1e1`).", shared_entry)
        self.assertNotIn("502", shared_entry)
        self.assertIn("**Source:** PR #502 (squash-merge commit `f2f2f2f2`).", text)


# --- pipeline integration + CLI -----------------------------------------------


class PipelineAndCliTests(TempDirTestCase):
    def test_harvested_failure_is_auto_accepted(self) -> None:
        scaffold_knowledge(self.tmp)
        runner = make_runner(
            [("sha1", "subj", "Lesson: a real failure.\nScope: program:crm\nLessonType: failure\n")]
        )
        gc.harvest(repo_root=self.tmp, runner=runner)
        pending = pending_files(self.tmp)
        self.assertEqual(len(pending), 1)
        decision = classifier.process_file(pending[0], repo_root=self.tmp)
        self.assertEqual(decision["action"], "auto_accept", decision["reason"])

    def test_main_cli(self) -> None:
        runner = make_runner([("sha1", "subj", "Lesson: x.\nScope: program:crm\n")])
        stdout = io.StringIO()
        rc = gc.main([], repo_root=self.tmp, stdout=stdout, runner=runner)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(stdout.getvalue())["newly_harvested"], 1)

    def test_main_cli_pr_flag(self) -> None:
        runner = make_runner([("sha1", "subj", "Lesson: x.\nScope: program:crm\n")])
        stdout = io.StringIO()
        rc = gc.main(["--pr", "7"], repo_root=self.tmp, stdout=stdout, runner=runner)
        self.assertEqual(rc, 0)
        envelope = json.loads(pending_files(self.tmp)[0].read_text(encoding="utf-8"))
        self.assertEqual(envelope["source_context"]["pr_number"], 7)
        self.assertIn("PR #7", envelope["proposed_edit"]["content"])


# --- regression: long squash-merge bodies ------------------------------------------
#
# Two long squash bodies built like real ones. Every structural feature of a
# squash concatenation is kept: `* subject` section separators, wrapped prose
# paragraphs, contiguous trailer blocks whose attribution tails carry free-form
# `Scope:` values and `Co-Authored-By:` trailers, an attribution-only block with
# no lessons, a `Revert "..."` section, and the trailing `---------` +
# `Co-authored-by:` line. These pin both halves: per-lesson Scope:/LessonType:
# attachment keeps working, and routing honors the type (a project's failure
# lessons land in failures.md, api-reference lessons in api-reference.md).

_COHORT_SQUASH_BODY = """\
* onboarding: the first pilot cohort, its two failures, and the evidence

The pilot ran 2026-03-02 09:00 -> 2026-03-06 17:00 and STOPPED early, but 12 of
14 accounts finished setup. Commits the run notes (raw exports stay out of git),
the checklist version it was bound to, and a post-mortem with a source for every
claim.

The import step failing is DETERMINISTIC, not flaky - the importer rejects any
file over 10,000 rows, and the two largest customers sent 14,000.

Lesson: A guard that reads a hard-coded absolute limit off one environment silently becomes wrong when the environment changes; the 10,000-row import cap held for the pilot accounts and fails every time for the two largest customers.
Scope: project:onboarding
LessonType: failure
Lesson: Any wait on an external party needs a deadline. The kickoff checklist bounded the contract wait and left the data-export wait unbounded, and the unbounded one cost a week of the pilot.
Scope: project:onboarding
LessonType: pattern
Lesson: A status dashboard cannot detect a stalled account. Every alert is a ceiling, so an account that stops responding looks identical to one that finished - the bound must live in the process, not the monitor.
Scope: project:onboarding
LessonType: pattern
Agent: Claude
Session: 2026-03-07
Scope: pilot cohort 1 post-mortem and evidence

* onboarding: re-audit corrections - the record now matches the evidence

A second review (independent checks of every committed document, a blind
recount of every number the conclusions rest on, plus a pass over the notes)
found 12 defects in the session's write-ups.

The pull request title and body are corrected in place and say what changed.

Lesson: A summary written from independently checked studies is itself unchecked output; the re-audit found 12 defects in final write-ups whose inputs had all been verified.
Scope: project:onboarding
LessonType: meta
Lesson: Spreadsheet exports do not zero-pad time fields - single-digit minutes and seconds both occur; an exact-format parse silently rejects those rows, and skipping bad rows makes the rejection invisible.
Scope: project:onboarding
LessonType: failure
Lesson: A completion count read from the sign-up list inflates when an account fails after signing up; derive headline counts from outcomes, never from the registration list.
Scope: project:onboarding
LessonType: pattern
Agent: Claude
Session: 2026-03-08
Scope: re-audit corrections
"""


_CHECKLIST_SQUASH_BODY = """\
* onboarding: pilot resume evidence - 14/14 accounts live, verdict INVALID from two process defects

First live use of the v2 checklist on the March cohort:
-redo the import step for the two largest accounts, attended.

Wrap-up verdict INVALID - the review traced both reasons to process defects
(the resume check judging paperwork; the version check against a blank
version field), plus one honest missed heartbeat.

Agent: Claude
Session: 2026-03-09
Scope: onboarding pilot resume evidence
Co-Authored-By: Example Agent <agent@example.com>

* onboarding: checklist v2.1 - identity-not-paperwork checks, fallback ids, atomic saves, retraction ledger

Fixes the three defects the resume verdict exposed, and gives the append-only
verdict record a recovery path from its own false accusations.

checklist/tests/test-retraction.md walks 35 checks (each step, the refusal
ladder, the happy path, append-only, amend-after-retract). All 15 checks green.

Lesson: A resume check must compare identity, not paperwork - paperwork a freshness gate forces to refresh on every compliant resume cannot also be what invalidates the run, or compliance itself becomes the violation.
Scope: project:onboarding
LessonType: failure
Lesson: The billing system exports a blank version field (both version columns empty), so a version check there can never succeed; fall back to an operator-supplied value and then the file's own checksum - a present export is never 'unrecorded'.
Scope: project:onboarding
LessonType: api-reference
Lesson: Saving over a shared file is not atomic, and the replace is refused while any reader (a backup agent included) holds it open; write to a temporary file and swap it in with a replace that tolerates readers.
Scope: project:onboarding
LessonType: failure
Lesson: An append-only verdict record needs an operator retraction ledger for the process's own false accusations - annotate the reason forever and stop counting it; filtering history and living with a wrong verdict are both worse.
Scope: project:onboarding
LessonType: pattern
Agent: Claude
Session: 2026-03-09
Scope: onboarding checklist v2.1
Co-Authored-By: Example Agent <agent@example.com>

* Revert "onboarding: retract the two defect-born INVALID reasons on the March cohort"

This reverts commit 0123456789abcdef0123456789abcdef01234567.

* onboarding: address review round 1 - a retraction MOVES its occurrence, atomically

- P1: retraction binds to the OCCURRENCE, not the text: the exact reason moves
  out of the open list into the ledger, so the raw list IS the effective list,
  a genuine recurrence re-appends and counts, and is retractable again.

Lesson: Suppressing recorded reasons by TEXT match suppresses future genuine recurrences too - bind corrections to the occurrence by moving it into the ledger, so identical text re-emitted later re-enters the record and counts.
Scope: project:onboarding
LessonType: failure
Agent: Claude
Session: 2026-03-10
Scope: onboarding checklist v2.1 round 2
Co-Authored-By: Example Agent <agent@example.com>

* onboarding: address review round 2 - the move takes exactly one occurrence

A first-match loop (not a text-wide filter) moves a single occurrence per
retraction, and the two producers that never deduplicated (missing contact,
missing export) are deduped so repeated wrap-ups stop minting duplicates of a
standing gap.

Lesson: When a correction consumes one occurrence from an append-only list, remove exactly one - a text-wide filter erases a defect-born occurrence and a later genuine one under a single ledger row; and audit the producers for dedup before trusting occurrence counts.
Scope: project:onboarding
LessonType: failure
Agent: Claude
Session: 2026-03-10
Scope: onboarding checklist v2.1 round 3
Co-Authored-By: Example Agent <agent@example.com>

---------

Co-authored-by: Example Agent <agent@example.com>
"""

_COHORT_SHA = "aaaa0001" + "0" * 32
_COHORT_SUBJECT = (
    "onboarding: first pilot cohort - 12/14 accounts live, two failures root-caused (#61)"
)
_CHECKLIST_SHA = "bbbb0003" + "0" * 32
_CHECKLIST_SUBJECT = (
    "onboarding: checklist v2.1 - the resume verdict round (identity checks, "
    "fallback ids, atomic saves, retraction ledger) (#63)"
)


class SquashBodyRegressionTests(TempDirTestCase):
    def test_cohort_squash_body_attaches_type_per_lesson(self) -> None:
        groups, prose = gc.parse_lesson_groups(_COHORT_SQUASH_BODY)
        self.assertEqual(prose, 0)
        self.assertEqual(
            [g["type"] for g in groups],
            ["failure", "pattern", "pattern", "meta", "failure", "pattern"],
        )
        self.assertEqual({g["scope"] for g in groups}, {"project:onboarding"})

    def test_checklist_squash_body_attaches_type_per_lesson(self) -> None:
        groups, prose = gc.parse_lesson_groups(_CHECKLIST_SQUASH_BODY)
        self.assertEqual(prose, 0)
        self.assertEqual(
            [g["type"] for g in groups],
            ["failure", "api-reference", "failure", "pattern", "failure", "failure"],
        )
        self.assertEqual({g["scope"] for g in groups}, {"project:onboarding"})

    def test_cohort_squash_body_routes_project_failures_to_failures_md(self) -> None:
        commit = gc.Commit(_COHORT_SHA, _COHORT_SUBJECT, _COHORT_SQUASH_BODY)
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        self.assertEqual(
            [(e["proposed_lesson"]["type"], e["proposed_destination"]) for _, _, e in triples],
            [
                ("failure", "knowledge/projects/onboarding/failures.md"),
                ("pattern", "knowledge/projects/onboarding/lessons-from-commits.md"),
                ("pattern", "knowledge/projects/onboarding/lessons-from-commits.md"),
                ("meta", "knowledge/projects/onboarding/lessons-from-commits.md"),
                ("failure", "knowledge/projects/onboarding/failures.md"),
                ("pattern", "knowledge/projects/onboarding/lessons-from-commits.md"),
            ],
        )
        # failures.md appends must carry the dated `### ` header shape the
        # classifier's failure-log gate demands.
        for _, _, e in triples:
            if e["proposed_destination"].endswith("failures.md"):
                self.assertTrue(e["proposed_edit"]["content"].startswith("### "))
            self.assertIn("PR #61", e["proposed_lesson"]["evidence"])

    def test_checklist_squash_body_routes_api_reference_to_api_reference_md(self) -> None:
        commit = gc.Commit(_CHECKLIST_SHA, _CHECKLIST_SUBJECT, _CHECKLIST_SQUASH_BODY)
        triples = gc.build_envelopes_for_commit(commit, repo_root=self.tmp, default_scope=None)
        destinations = [e["proposed_destination"] for _, _, e in triples]
        self.assertEqual(
            destinations,
            [
                "knowledge/projects/onboarding/failures.md",
                "knowledge/projects/onboarding/api-reference.md",
                "knowledge/projects/onboarding/failures.md",
                "knowledge/projects/onboarding/lessons-from-commits.md",
                "knowledge/projects/onboarding/failures.md",
                "knowledge/projects/onboarding/failures.md",
            ],
        )

    def test_project_failure_lesson_from_squash_body_auto_accepts(self) -> None:
        """End to end: harvest the checklist body, and every envelope (including the
        failures.md and api-reference.md ones) clears the curator without the owner."""
        runner = make_runner(
            [(_CHECKLIST_SHA, "onboarding: checklist v2.1 - the resume verdict round (#63)",
              _CHECKLIST_SQUASH_BODY)]
        )
        summary = gc.harvest(repo_root=self.tmp, runner=runner)
        self.assertEqual(summary["newly_harvested"], 6)
        pending = pending_files(self.tmp)
        self.assertEqual(len(pending), 6)
        for path in pending:
            decision = classifier.process_file(path, repo_root=self.tmp)
            self.assertEqual(decision["action"], "auto_accept", decision["reason"])


if __name__ == "__main__":
    unittest.main()

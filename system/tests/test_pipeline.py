"""End-to-end tests of the knowledge loop: capture -> classify -> absorb -> digest.

Covers the curator's two policy tiers (bootstrap and the delegated rubric), the
absorber, recall, the one-call loop runner (including its knowledge-map
refresh) and the digest window.

Run from the repository root (stdlib only, no third-party packages)::

    python -m unittest discover -s system/tests -v
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from system import envelope as env  # noqa: E402
from system import loop  # noqa: E402
from system import recall  # noqa: E402
from system.absorb import writer  # noqa: E402
from system.curator import classifier  # noqa: E402
from system.digest import weekly  # noqa: E402
from system.reflect import from_manual  # noqa: E402


def make_repo(root: Path) -> Path:
    crm = root / "knowledge" / "programs" / "crm"
    crm.mkdir(parents=True)
    (crm / "SKILL.md").write_text("# CRM\n", encoding="utf-8")
    (crm / "api-reference.md").write_text("# API\n", encoding="utf-8")
    (crm / "failures.md").write_text("# Failures\n\n## Entries\n", encoding="utf-8")
    (crm / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    return root


def make_failure_envelope(root: Path, *, content: str | None = None) -> dict:
    return from_manual.build_envelope(
        claim="Validate before write.",
        evidence="Regression test.",
        scope="program:crm",
        lesson_type="failure",
        confidence="low",
        destination="knowledge/programs/crm/failures.md",
        operation="append",
        content=content
        or "### 2026-05-12 - Validate before write\n\n**Context:** test.",
        repo_root=root,
        envelope_id="11111111-2222-4333-8444-555555555555",
        captured_at="2026-05-12T04:30:00Z",
    )


def make_rubric(root: Path, *, policy: str = "delegated-v1") -> Path:
    rubric = root / "system" / "curator" / "rubric.md"
    rubric.parent.mkdir(parents=True, exist_ok=True)
    rubric.write_text(
        f"# Curator rubric\n\npolicy: {policy}\n\nProse describing the policy.\n",
        encoding="utf-8",
    )
    return rubric


def make_supersede_envelope(root: Path, *, content: str) -> dict:
    return from_manual.build_envelope(
        claim="Citation must reference the durable squash commit.",
        evidence="verified against origin/main",
        scope="program:crm",
        lesson_type="api-reference",
        confidence="medium",
        destination="knowledge/programs/crm/api-reference.md",
        operation="supersede",
        content=content,
        repo_root=root,
        envelope_id="55555555-6666-4777-8888-999999999999",
        captured_at="2026-07-03T21:00:00Z",
    )


SUPERSEDE_CONTENT = (
    "Why-prose is ignored.\n\n"
    "Replace:\n\n    old citation line\n\n"
    "with:\n\n    new durable citation line\n"
)


class RepoTestCase(unittest.TestCase):
    """A fresh repository skeleton with one program (``crm``) per test."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = make_repo(Path(tmp.name).resolve())
        self.crm = self.root / "knowledge" / "programs" / "crm"
        self.failures = self.crm / "failures.md"
        self.api_ref = self.crm / "api-reference.md"


# --- bootstrap curator + absorber ------------------------------------------------


class CuratorTests(RepoTestCase):
    def test_curator_accepts_safe_append_and_absorber_writes_it(self) -> None:
        root = self.root
        pending = from_manual.write_envelope(make_failure_envelope(root), repo_root=root)

        decision = classifier.process_file(pending, repo_root=root)
        self.assertEqual(decision["action"], "auto_accept")
        accepted = root / decision["moved_to"]
        self.assertEqual(accepted.parent, env.proposed_dir(root, "accepted"))
        self.assertTrue((root / "system" / "curator" / "log.jsonl").exists())

        result = writer.absorb_file(accepted, repo_root=root)
        self.assertIs(result["changed"], True)
        self.assertEqual(
            (root / result["moved_to"]).parent, env.proposed_dir(root, "absorbed")
        )
        self.assertIn(
            "### 2026-05-12 - Validate before write",
            self.failures.read_text(encoding="utf-8"),
        )
        self.assertTrue((root / "system" / "absorb" / "log.jsonl").exists())

    def test_curator_escalates_non_append_operation(self) -> None:
        root = self.root
        envelope = make_failure_envelope(root)
        envelope["proposed_edit"]["operation"] = "modify"
        pending_dir = env.proposed_dir(root, "pending")
        pending_dir.mkdir(parents=True)
        path = pending_dir / "modify.json"
        path.write_text(json.dumps(envelope), encoding="utf-8")

        decision = classifier.process_file(path, repo_root=root)

        self.assertEqual(decision["action"], "escalate")
        self.assertEqual(
            decision["reason"],
            "operation 'modify' needs owner review in bootstrap curator",
        )
        self.assertEqual(
            (root / decision["moved_to"]).parent, env.proposed_dir(root, "needs-review")
        )

    def test_curator_rejects_duplicate_content(self) -> None:
        root = self.root
        duplicate = "### 2026-05-12 - Already here\n\n**Context:** test."
        self.failures.write_text(
            self.failures.read_text(encoding="utf-8") + "\n" + duplicate,
            encoding="utf-8",
        )
        pending = from_manual.write_envelope(
            make_failure_envelope(root, content=duplicate), repo_root=root
        )

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "auto_reject")
        self.assertEqual(
            (root / decision["moved_to"]).parent, env.proposed_dir(root, "rejected")
        )

    def test_curator_rejects_reharvested_lesson_with_different_wrapper(self) -> None:
        """Same lesson, new citation wrapper (a re-harvest after a merge) -> reject.

        A harvest before the merge absorbed the lesson citing the branch commit;
        a harvest of the squash commit regenerates the section with a PR
        citation, so the exact-content duplicate check misses. The normalized
        lesson text is the invariant.
        """
        root = self.root
        lesson_text = (
            "the CRM export hung forever on large accounts: paging by 500 rows "
            "plus a retry on timeout is the fix."
        )
        self.failures.write_text(
            self.failures.read_text(encoding="utf-8")
            + f"\n### 2026-05-24 — {lesson_text} (commit deadbeef)\n\n"
            f"**Lesson:** {lesson_text}\n**Source:** commit `deadbeef`.\n",
            encoding="utf-8",
        )
        envelope = from_manual.build_envelope(
            claim=lesson_text,
            evidence="re-harvest of the squash commit",
            scope="program:crm",
            lesson_type="failure",
            confidence="low",
            destination="knowledge/programs/crm/failures.md",
            operation="append",
            content=(
                f"### 2026-07-03 — {lesson_text} (PR #12)\n\n"
                f"**Lesson:** {lesson_text}\n**Source:** PR #12 (squash `c0ffee1`).\n"
            ),
            repo_root=root,
            envelope_id="33333333-4444-4555-8666-777777777777",
            captured_at="2026-07-03T20:00:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "auto_reject")
        self.assertIn("duplicate harvest", decision["reason"])

    def test_short_claims_do_not_trigger_duplicate_guard(self) -> None:
        """Claims under the length floor can collide with prose: never dup-reject."""
        root = self.root
        self.failures.write_text(
            self.failures.read_text(encoding="utf-8")
            + "\nvalidate before write appears in prose.\n",
            encoding="utf-8",
        )
        # make_failure_envelope's claim is "Validate before write." (short).
        pending = from_manual.write_envelope(make_failure_envelope(root), repo_root=root)

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "auto_accept", decision["reason"])

    def test_pipeline_creates_new_file_via_auto_accepted_append(self) -> None:
        """New-file workflow: the curator auto-accepts, the absorber creates the file.

        The scope-vs-destination match is already enforced by
        ``system/envelope.py``, so an append to a file that does not exist yet
        needs no review; the absorber creates the file (and parent dirs) with
        the envelope content as the body.
        """
        root = self.root
        new_dest = "knowledge/programs/crm/patterns/custom-fields.md"
        self.assertFalse((root / new_dest).exists())

        envelope = from_manual.build_envelope(
            claim="Use CRM custom fields to record why a deal was discounted.",
            evidence="Pipeline regression for new-file append.",
            scope="program:crm",
            lesson_type="pattern",
            confidence="medium",
            destination=new_dest,
            operation="append",
            content="# Record intent in custom fields\n\nBody.\n",
            repo_root=root,
            envelope_id="22222222-3333-4444-8555-666666666666",
            captured_at="2026-05-25T22:00:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)

        # 1. The curator auto-accepts: a new file is fine for `append`.
        decision = classifier.process_file(pending, repo_root=root)
        self.assertEqual(decision["action"], "auto_accept", decision["reason"])
        accepted_path = root / decision["moved_to"]
        self.assertEqual(accepted_path.parent, env.proposed_dir(root, "accepted"))

        # 2. The absorber creates the file and its parent dirs.
        result = writer.absorb_file(accepted_path, repo_root=root)
        self.assertEqual(result["operation"], "append")
        self.assertIs(result["changed"], True)
        created = root / new_dest
        self.assertTrue(created.exists())
        self.assertIn(
            "# Record intent in custom fields", created.read_text(encoding="utf-8")
        )
        # And the envelope moved to absorbed/.
        self.assertEqual(
            (root / result["moved_to"]).parent, env.proposed_dir(root, "absorbed")
        )

    def test_meta_destination_is_refused_even_if_scope_matching_admits_it(self) -> None:
        """knowledge/meta is owner-protected at the envelope layer.

        No scope matches a ``knowledge/meta/`` path, so the scope check refuses
        such an envelope first; this exercises the defense-in-depth guard behind
        it by letting the scope check pass.
        """
        raw = make_failure_envelope(self.root)
        raw["proposed_destination"] = "knowledge/meta/rubric.md"

        with self.assertRaises(env.EnvelopeError) as ctx:
            env.validate_envelope(raw, repo_root=self.root)
        self.assertIn("does not match proposed_lesson.scope", str(ctx.exception))

        with mock.patch.object(env, "scope_matches_destination", return_value=True):
            with self.assertRaises(env.EnvelopeError) as ctx:
                env.validate_envelope(raw, repo_root=self.root)
        self.assertEqual(str(ctx.exception), "knowledge/meta is owner-protected")


# --- delegated rubric -------------------------------------------------------------


class DelegatedPolicyTests(RepoTestCase):
    def test_delegated_rubric_auto_accepts_valid_supersede_end_to_end(self) -> None:
        root = self.root
        make_rubric(root)
        self.api_ref.write_text("# API\n\nold citation line\n", encoding="utf-8")
        pending = from_manual.write_envelope(
            make_supersede_envelope(root, content=SUPERSEDE_CONTENT), repo_root=root
        )

        decision = classifier.process_file(pending, repo_root=root)
        self.assertEqual(decision["action"], "auto_accept", decision["reason"])
        self.assertIn("delegated-v1", decision["reason"])

        result = writer.absorb_file(root / decision["moved_to"], repo_root=root)
        self.assertIs(result["changed"], True)
        self.assertIn(
            "new durable citation line", self.api_ref.read_text(encoding="utf-8")
        )

    def test_without_rubric_supersede_still_escalates(self) -> None:
        root = self.root
        self.api_ref.write_text("# API\n\nold citation line\n", encoding="utf-8")
        pending = from_manual.write_envelope(
            make_supersede_envelope(root, content=SUPERSEDE_CONTENT), repo_root=root
        )

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "escalate")
        self.assertIn("bootstrap", decision["reason"])
        self.assertEqual(
            decision["reason"],
            "operation 'supersede' needs owner review in bootstrap curator",
        )

    def test_rubric_with_unknown_policy_stays_bootstrap(self) -> None:
        root = self.root
        make_rubric(root, policy="delegated-v99")
        self.api_ref.write_text("# API\n\nold citation line\n", encoding="utf-8")
        pending = from_manual.write_envelope(
            make_supersede_envelope(root, content=SUPERSEDE_CONTENT), repo_root=root
        )

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "escalate")

    def test_delegated_escalates_structurally_broken_supersede(self) -> None:
        root = self.root
        make_rubric(root)
        self.api_ref.write_text("# API\n\nsomething else entirely\n", encoding="utf-8")
        pending = from_manual.write_envelope(
            make_supersede_envelope(root, content=SUPERSEDE_CONTENT), repo_root=root
        )

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "escalate")
        self.assertIn("preflight failed", decision["reason"])
        self.assertIn("not found", decision["reason"])

    def test_delegated_rejects_already_applied_supersede(self) -> None:
        root = self.root
        make_rubric(root)
        self.api_ref.write_text("# API\n\nnew durable citation line\n", encoding="utf-8")
        pending = from_manual.write_envelope(
            make_supersede_envelope(root, content=SUPERSEDE_CONTENT), repo_root=root
        )

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "auto_reject")
        self.assertIn("already applied", decision["reason"])

    def test_delegated_still_escalates_failure_log_supersede(self) -> None:
        """Failure logs are append-only even under full delegation."""
        root = self.root
        make_rubric(root)
        self.failures.write_text(
            self.failures.read_text(encoding="utf-8") + "\nold citation line\n",
            encoding="utf-8",
        )
        envelope = from_manual.build_envelope(
            claim="Try to rewrite failure history.",
            evidence="should not be allowed",
            scope="program:crm",
            lesson_type="failure",
            confidence="medium",
            destination="knowledge/programs/crm/failures.md",
            operation="supersede",
            content=SUPERSEDE_CONTENT,
            repo_root=root,
            envelope_id="66666666-7777-4888-8999-aaaaaaaaaaaa",
            captured_at="2026-07-03T21:10:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "escalate")
        self.assertIn("append-only", decision["reason"])


# --- recall -----------------------------------------------------------------------


class RecallTests(RepoTestCase):
    def test_recall_lists_program_knowledge_files(self) -> None:
        manifest = recall.make_manifest("program:crm", repo_root=self.root)

        self.assertEqual(
            [item["path"] for item in manifest["files"]],
            [
                "knowledge/programs/crm/SKILL.md",
                "knowledge/programs/crm/api-reference.md",
                "knowledge/programs/crm/failures.md",
                "knowledge/programs/crm/CHANGELOG.md",
            ],
        )

    def test_recall_includes_patterns_subdir(self) -> None:
        """Absorbed lessons in patterns/ must be visible to recall."""
        patterns = self.crm / "patterns"
        patterns.mkdir()
        (patterns / "lessons-from-commits.md").write_text("## L\n", encoding="utf-8")

        manifest = recall.make_manifest("program:crm", repo_root=self.root)

        self.assertIn(
            "knowledge/programs/crm/patterns/lessons-from-commits.md",
            [item["path"] for item in manifest["files"]],
        )
        # Canonical files keep their stable order at the front.
        self.assertEqual(
            manifest["files"][0]["path"], "knowledge/programs/crm/SKILL.md"
        )


# --- loop runner + digest window --------------------------------------------------


class LoopTests(RepoTestCase):
    def test_loop_runs_pending_work_end_to_end(self) -> None:
        """One call: classify queued envelopes, absorb accepted, refresh the map, digest."""
        root = self.root
        make_rubric(root)
        self.api_ref.write_text("# API\n\nold citation line\n", encoding="utf-8")
        from_manual.write_envelope(make_failure_envelope(root), repo_root=root)
        from_manual.write_envelope(
            make_supersede_envelope(root, content=SUPERSEDE_CONTENT), repo_root=root
        )

        summary = loop.run_loop(repo_root=root)

        self.assertEqual(summary["policy"], "delegated-v1")
        self.assertEqual(summary["classified"]["total"], 2)
        self.assertEqual(summary["classified"]["auto_accept"], 2)
        self.assertEqual(summary["absorbed"]["total"], 2)
        self.assertEqual(summary["absorbed"]["changed"], 2)
        self.assertIn(
            "new durable citation line", self.api_ref.read_text(encoding="utf-8")
        )
        self.assertIn(
            "Validate before write", self.failures.read_text(encoding="utf-8")
        )
        # The knowledge map is regenerated with the new lesson count.
        self.assertIs(summary["index_changed"], True)
        index = (root / "knowledge" / "index.md").read_text(encoding="utf-8")
        self.assertIn("| `crm` | CRM | `programs/crm/SKILL.md` | 2 |", index)
        # The digest is windowed to this run and reflects the absorptions.
        self.assertEqual(summary["digest"]["absorptions"], 2)
        self.assertEqual(summary["digest"]["needs_review_pending"], 0)

    def test_loop_dry_run_moves_and_writes_nothing(self) -> None:
        root = self.root
        make_rubric(root)
        pending = from_manual.write_envelope(make_failure_envelope(root), repo_root=root)

        summary = loop.run_loop(repo_root=root, dry_run=True)

        self.assertEqual(summary["classified"]["total"], 1)
        self.assertTrue(pending.exists())  # not moved
        self.assertNotIn(
            "Validate before write", self.failures.read_text(encoding="utf-8")
        )
        self.assertIs(summary["index_changed"], False)
        self.assertFalse((root / "knowledge" / "index.md").exists())

    def test_loop_without_rubric_escalates_supersede_to_needs_review(self) -> None:
        root = self.root
        self.api_ref.write_text("# API\n\nold citation line\n", encoding="utf-8")
        from_manual.write_envelope(
            make_supersede_envelope(root, content=SUPERSEDE_CONTENT), repo_root=root
        )

        summary = loop.run_loop(repo_root=root)

        self.assertEqual(summary["policy"], "bootstrap")
        self.assertEqual(summary["classified"]["escalate"], 1)
        self.assertEqual(summary["absorbed"]["total"], 0)
        self.assertEqual(summary["digest"]["needs_review_pending"], 1)
        self.assertIn("old citation line", self.api_ref.read_text(encoding="utf-8"))
        # Nothing absorbed, so the knowledge map is left alone.
        self.assertIs(summary["index_changed"], False)
        self.assertFalse((root / "knowledge" / "index.md").exists())


class DigestTests(RepoTestCase):
    def write_logs(self) -> None:
        curator_log = self.root / "system" / "curator" / "log.jsonl"
        curator_log.parent.mkdir(parents=True, exist_ok=True)
        curator_log.write_text(
            json.dumps({"decided_at": "2026-06-01T00:00:00Z", "action": "auto_accept"})
            + "\n"
            + json.dumps(
                {
                    "decided_at": "2026-07-02T00:00:00Z",
                    "action": "escalate",
                    "envelope_id": "e-2",
                    "reason": "needs judgment",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        absorb_log = self.root / "system" / "absorb" / "log.jsonl"
        absorb_log.parent.mkdir(parents=True, exist_ok=True)
        absorb_log.write_text(
            json.dumps(
                {
                    "absorbed_at": "2026-07-02T01:00:00Z",
                    "changed": True,
                    "destination": "knowledge/programs/crm/failures.md",
                    "operation": "append",
                    "envelope_id": "e-3",
                }
            )
            + "\n",
            encoding="utf-8",
        )

    def test_digest_since_windows_the_logs(self) -> None:
        self.write_logs()

        windowed = weekly.summarize(self.root, since="2026-07-01")

        self.assertEqual(windowed["curator_decisions"], 1)
        self.assertEqual(windowed["curator_actions"], {"escalate": 1})
        self.assertEqual(windowed["escalations"][0]["envelope_id"], "e-2")
        self.assertEqual(
            windowed["absorbed_entries"][0]["destination"],
            "knowledge/programs/crm/failures.md",
        )

        all_time = weekly.summarize(self.root, since=None)
        self.assertEqual(all_time["curator_decisions"], 2)

    def test_digest_markdown_lists_absorptions_and_escalations(self) -> None:
        self.write_logs()

        markdown = weekly.make_markdown(weekly.summarize(self.root, since="2026-07-01"))

        self.assertTrue(markdown.startswith("# Knowledge Digest\n"))
        self.assertIn("Window: since 2026-07-01", markdown)
        self.assertIn(
            "\n## Absorbed\n- 2026-07-02T01:00:00Z `append` -> "
            "knowledge/programs/crm/failures.md (e-3)\n",
            markdown,
        )
        self.assertIn(
            "\n## Escalated (needs owner review)\n"
            "- 2026-07-02T00:00:00Z e-2: needs judgment\n",
            markdown,
        )

        stdout = io.StringIO()
        self.assertEqual(weekly.main([], repo_root=self.root, stdout=stdout), 0)
        self.assertTrue(stdout.getvalue().startswith("# Knowledge Digest\n"))


# --- routing guards by scope kind -------------------------------------------------


class ScopeRoutingTests(RepoTestCase):
    def test_project_scoped_failure_lesson_auto_accepts_into_failures_md(self) -> None:
        """A project-scoped failure lesson routes to the project's failures.md inside
        knowledge/ (the absorber creates it on first append) and clears the curator
        without the owner."""
        root = self.root
        dest = root / "knowledge" / "projects" / "onboarding"
        dest.mkdir(parents=True)

        envelope = from_manual.build_envelope(
            claim="Hold the customer go-live until the data import is confirmed complete.",
            evidence="Regression test for the project failures.md path.",
            scope="project:onboarding",
            lesson_type="failure",
            confidence="low",
            destination="knowledge/projects/onboarding/failures.md",
            operation="append",
            content="### 2026-07-10 - Go-live gate\n\n**Lesson:** hold the go-live.",
            repo_root=root,
            envelope_id="21111111-2222-4333-8444-555555555555",
            captured_at="2026-07-10T04:30:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "auto_accept", decision)
        accepted = root / decision["moved_to"]
        result = writer.absorb_file(accepted, repo_root=root)
        self.assertIs(result["changed"], True)
        text = (dest / "failures.md").read_text(encoding="utf-8")
        self.assertIn("### 2026-07-10 - Go-live gate", text)

    def test_project_scoped_failure_lesson_escalates_when_colocated(self) -> None:
        """A project failure lesson filed anywhere other than that project's
        failures.md needs the owner. The guard stays satisfiable: the collectors
        route project failures to failures.md."""
        root = self.root
        dest = root / "knowledge" / "projects" / "onboarding"
        dest.mkdir(parents=True)
        (dest / "lessons-from-commits.md").write_text("# Lessons\n", encoding="utf-8")

        envelope = from_manual.build_envelope(
            claim="Hold the customer go-live until the data import is confirmed complete.",
            evidence="Regression test for the misroute guard.",
            scope="project:onboarding",
            lesson_type="failure",
            confidence="low",
            destination="knowledge/projects/onboarding/lessons-from-commits.md",
            operation="append",
            content="### 2026-07-10 - Go-live gate\n\n**Lesson:** hold the go-live.",
            repo_root=root,
            envelope_id="51111111-2222-4333-8444-555555555555",
            captured_at="2026-07-10T04:30:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "escalate", decision)
        self.assertEqual(
            decision["reason"], "failure lessons should land in failures.md"
        )

    def test_knowledge_map_can_be_superseded_through_the_curator(self) -> None:
        """knowledge/index.md is the map: any scope may target it, and a delegated
        supersede lands through the loop with its audit trail instead of a hand edit."""
        root = self.root
        make_rubric(root)  # a supersede auto-accepts only under the delegated rubric
        (root / "knowledge" / "domains").mkdir(parents=True, exist_ok=True)
        index = root / "knowledge" / "index.md"
        index.write_text(
            "# Map\n\n## Domains\n\nCross-cutting lessons land in `domains/`. Currently empty.\n",
            encoding="utf-8",
        )
        self.assertTrue(env.scope_matches_destination("domain:writing", "knowledge/index.md"))
        self.assertTrue(
            env.scope_matches_destination("project:onboarding", "knowledge/index.md")
        )
        self.assertFalse(
            env.scope_matches_destination("domain:writing", "knowledge/README.md")
        )

        envelope = from_manual.build_envelope(
            claim="index.md said domains/ was empty while domain files existed.",
            evidence="ls knowledge/domains",
            scope="domain:writing",
            lesson_type="meta",
            confidence="high",
            destination="knowledge/index.md",
            operation="supersede",
            content=(
                "Replace:\n\n    Cross-cutting lessons land in `domains/`. Currently empty.\n\n"
                "with:\n\n    Cross-cutting lessons land in `domains/`; populated since 2026-08.\n"
            ),
            repo_root=root,
            envelope_id="31111111-2222-4333-8444-666666666666",
            captured_at="2026-09-05T07:00:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)
        result = classifier.process_file(pending, repo_root=root)
        self.assertEqual(result["action"], "auto_accept", result)
        accepted = root / result["moved_to"]
        self.assertTrue(accepted.exists())
        writer.absorb_file(accepted, repo_root=root)
        self.assertIn("populated since 2026-08", index.read_text(encoding="utf-8"))
        self.assertNotIn("Currently empty", index.read_text(encoding="utf-8"))

    def test_domain_scoped_failure_lesson_auto_accepts_colocated(self) -> None:
        root = self.root
        domains = root / "knowledge" / "domains"
        domains.mkdir(parents=True)
        (domains / "writing.md").write_text("# Writing\n", encoding="utf-8")

        envelope = from_manual.build_envelope(
            claim="Passive voice in status updates hides who owns the next step.",
            evidence="Regression test for the domain co-location path.",
            scope="domain:writing",
            lesson_type="failure",
            confidence="low",
            destination="knowledge/domains/writing.md",
            operation="append",
            content="### 2026-07-19 - Passive status updates\n\n**Lesson:** name the owner.",
            repo_root=root,
            envelope_id="31111111-2222-4333-8444-555555555555",
            captured_at="2026-07-19T04:30:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)

        self.assertEqual(
            classifier.process_file(pending, repo_root=root)["action"], "auto_accept"
        )

    def test_program_scoped_failure_lesson_still_escalates_when_misrouted(self) -> None:
        """A program's failure lesson filed anywhere other than that program's
        failures.md still needs the owner."""
        root = self.root
        envelope = from_manual.build_envelope(
            claim="The CRM bulk update needs a batch id.",
            evidence="Regression test for the program guard.",
            scope="program:crm",
            lesson_type="failure",
            confidence="low",
            destination="knowledge/programs/crm/api-reference.md",
            operation="append",
            content="### 2026-05-12 - Misrouted\n\n**Context:** test.",
            repo_root=root,
            envelope_id="41111111-2222-4333-8444-555555555555",
            captured_at="2026-05-12T04:30:00Z",
        )
        pending = from_manual.write_envelope(envelope, repo_root=root)

        decision = classifier.process_file(pending, repo_root=root)

        self.assertEqual(decision["action"], "escalate", decision)
        self.assertEqual(
            decision["reason"], "failure lessons should land in failures.md"
        )


if __name__ == "__main__":
    unittest.main()

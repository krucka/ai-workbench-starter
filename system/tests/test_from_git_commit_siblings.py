"""Cross-repo (sibling checkout -> hub) harvest for ``from_git_commit.py``.

Everything runs in a temporary directory with a fake ``git`` runner keyed by
the ``git -C <path>`` argument; none of these tests touch a real checkout.
"""

from __future__ import annotations

import inspect
import io
import json
import sys
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

KIT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT_ROOT))

from system import envelope as env  # noqa: E402
from system import loop  # noqa: E402
from system.reflect import from_git_commit as gc  # noqa: E402


@dataclass
class FakeCompleted:
    returncode: int
    stdout: str = ""
    stderr: str = ""


def _log_output(commits: list[tuple[str, str, str]]) -> str:
    records = [
        gc._FIELD_SEP.join([sha, subject, body]) + gc._RECORD_SEP
        for sha, subject, body in commits
    ]
    return "\n".join(records)


@dataclass
class SiblingRunner:
    """Fake ``subprocess.run`` that serves a per-repo commit log.

    ``logs`` maps a repo path to its commits ``(sha, subject, body)``. A
    ``git -C <path>`` for a path not in ``logs`` fails like a non-repo
    (exit 128). Every call's ``-C`` path is recorded in ``seen_paths``.
    """

    logs: dict[Path, list[tuple[str, str, str]]]
    seen_paths: list[Path] = field(default_factory=list)

    def __call__(self, cmd, capture_output=True, text=True, encoding="utf-8"):  # noqa: ARG002
        repo = Path(cmd[cmd.index("-C") + 1]).resolve()
        self.seen_paths.append(repo)
        for path, commits in self.logs.items():
            if path.resolve() == repo:
                return FakeCompleted(returncode=0, stdout=_log_output(commits))
        return FakeCompleted(
            returncode=128, stderr=f"fatal: not a git repository: {repo}"
        )


SCOPED = "Lesson: scoped lesson.\nScope: program:crm\n"
UNSCOPED = "Lesson: unscoped lesson.\nLessonType: pattern\n"


def write_registry(hub: Path, entries: list[dict]) -> Path:
    path = gc.registry_path(hub)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"repos": entries}), encoding="utf-8")
    return path


def pending_envelopes(hub: Path) -> list[dict]:
    queue = hub / "system" / "proposed" / "pending"
    if not queue.exists():
        return []
    return [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted(queue.glob("*.json"))
    ]


def all_envelopes(hub: Path) -> list[dict]:
    """Every git_commit envelope in any queue (run_loop moves them out of pending)."""
    base = hub / "system" / "proposed"
    out: list[dict] = []
    for queue in ("pending", "accepted", "needs-review", "rejected", "absorbed"):
        if (base / queue).exists():
            out.extend(
                json.loads(p.read_text(encoding="utf-8"))
                for p in sorted((base / queue).glob("*.json"))
            )
    return [e for e in out if e.get("source") == gc.SOURCE]


class HubTestCase(unittest.TestCase):
    """A temporary parent folder holding the hub and its sibling checkouts."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.hub = self.tmp / "hub"
        self.hub.mkdir()

    def make_source(self, name: str) -> Path:
        src = self.tmp / name
        src.mkdir()
        return src

    @staticmethod
    def sibling(path: Path, name: str = "sib", scope: str = "project:sib") -> gc.SiblingRepo:
        return gc.SiblingRepo(name=name, path=path.resolve(), default_scope=scope)


# --- registry ---------------------------------------------------------------


class RegistryTests(HubTestCase):
    def test_committed_registry_loads_and_resolves_hub_relative(self) -> None:
        write_registry(self.hub, [
            {"name": "another-repo", "path": "../another-repo",
             "default_scope": "project:another-repo"},
            {"name": "abs", "path": str(self.tmp / "abs"), "default_scope": "project:abs"},
        ])
        entries = gc.load_sibling_registry(self.hub)
        self.assertEqual([e.name for e in entries], ["another-repo", "abs"])
        self.assertEqual(entries[0].path, (self.tmp / "another-repo").resolve())
        self.assertEqual(entries[1].path, (self.tmp / "abs").resolve())
        self.assertEqual(entries[0].default_scope, "project:another-repo")

    def test_registry_missing_yields_empty_and_bad_scope_is_hard_error(self) -> None:
        self.assertEqual(gc.load_sibling_registry(self.hub), [])
        write_registry(self.hub, [{"name": "x", "path": "../x", "default_scope": "not-a-scope"}])
        with self.assertRaises(gc.EnvelopeError):
            gc.load_sibling_registry(self.hub)

    def test_registry_override_path_and_shape_errors(self) -> None:
        alt = self.tmp / "alt.json"
        alt.write_text(json.dumps({"repos": [
            {"name": "a", "path": "../a", "default_scope": "project:a"}
        ]}), encoding="utf-8")
        self.assertEqual([e.name for e in gc.load_sibling_registry(self.hub, path=alt)], ["a"])
        alt.write_text(json.dumps({"nope": []}), encoding="utf-8")
        with self.assertRaises(gc.EnvelopeError):
            gc.load_sibling_registry(self.hub, path=alt)
        alt.write_text(json.dumps({"repos": [
            {"name": "a", "path": "../a", "default_scope": "project:a"},
            {"name": "a", "path": "../b", "default_scope": "project:b"},
        ]}), encoding="utf-8")
        with self.assertRaisesRegex(gc.EnvelopeError, "duplicate"):
            gc.load_sibling_registry(self.hub, path=alt)

    def test_shipped_registry_is_well_formed(self) -> None:
        """The registry committed with this repository loads cleanly.

        It ships empty; owners add their own sibling checkouts (a deleted file
        loads as an empty registry). Whatever it lists must parse, with unique
        names and a valid default scope each.
        """
        entries = gc.load_sibling_registry(KIT_ROOT)
        self.assertIsInstance(entries, list)
        for entry in entries:
            self.assertEqual(env.validate_scope(entry.default_scope), entry.default_scope)
            self.assertTrue(entry.path.is_absolute())


# --- (1) source vs hub split -------------------------------------------------


class SourceSplitTests(HubTestCase):
    def test_harvest_source_logs_in_source_writes_in_hub(self) -> None:
        src = self.make_source("sib")
        runner = SiblingRunner({src: [("s1", "subj", SCOPED)]})
        reg = [self.sibling(src)]

        summary = gc.harvest(repo_root=self.hub, source_repo=src, registry=reg, runner=runner)

        self.assertEqual(runner.seen_paths, [src.resolve()])
        self.assertEqual(summary["newly_harvested"], 1)
        self.assertEqual(summary["source_repo"], str(src.resolve()))
        self.assertEqual(summary["source_repo_name"], "sib")
        # Envelopes and the cursor live in the hub, nothing in the source.
        self.assertEqual(len(pending_envelopes(self.hub)), 1)
        self.assertFalse((src / "system").exists())
        cursor = gc.harvest_cursor.load_cursor(self.hub)
        self.assertIn(f"git:{src.resolve()}", cursor)
        self.assertNotIn(f"git:{self.hub.resolve()}", cursor)
        self.assertFalse(gc.harvest_cursor.cursor_path(src).exists())

    def test_source_equal_to_hub_is_plain_hub_harvest(self) -> None:
        runner = SiblingRunner({self.hub: [("h1", "subj (#12)", SCOPED)]})
        summary = gc.harvest(repo_root=self.hub, source_repo=self.hub, runner=runner)
        self.assertNotIn("source_repo", summary)
        envelope = pending_envelopes(self.hub)[0]
        self.assertNotIn("source_repo", envelope["source_context"])
        self.assertIn("PR #12", envelope["proposed_edit"]["content"])


# --- (2) registry default scope --------------------------------------------


class RegistryScopeTests(HubTestCase):
    def test_registry_match_supplies_default_scope_for_unscoped_lesson(self) -> None:
        src = self.make_source("sib")
        runner = SiblingRunner({src: [("s1", "subj", UNSCOPED)]})
        reg = [self.sibling(src)]

        summary = gc.harvest(repo_root=self.hub, source_repo=src, registry=reg, runner=runner)
        self.assertEqual(summary["newly_harvested"], 1)
        self.assertEqual(summary["default_scope"], "project:sib")
        self.assertEqual(pending_envelopes(self.hub)[0]["proposed_lesson"]["scope"], "project:sib")

    def test_cli_default_scope_does_not_override_registry_match(self) -> None:
        src = self.make_source("sib")
        runner = SiblingRunner({src: [("s1", "subj", UNSCOPED)]})
        reg = [self.sibling(src)]
        gc.harvest(
            repo_root=self.hub, source_repo=src, registry=reg, runner=runner,
            default_scope="program:crm",
        )
        self.assertEqual(pending_envelopes(self.hub)[0]["proposed_lesson"]["scope"], "project:sib")

    def test_unregistered_source_skips_unscoped_unless_cli_default_scope(self) -> None:
        src = self.make_source("other")
        runner = SiblingRunner({src: [("s1", "subj", UNSCOPED)]})

        skipped = gc.harvest(repo_root=self.hub, source_repo=src, registry=[], runner=runner)
        self.assertEqual(skipped["newly_harvested"], 0)
        self.assertEqual(skipped["skipped_no_scope"], 1)
        self.assertEqual(skipped["source_repo_name"], "other")  # folder name
        self.assertEqual(pending_envelopes(self.hub), [])

        harvested = gc.harvest(
            repo_root=self.hub, source_repo=src, registry=[], runner=runner,
            default_scope="program:crm",
        )
        self.assertEqual(harvested["newly_harvested"], 1)
        self.assertEqual(pending_envelopes(self.hub)[0]["proposed_lesson"]["scope"], "program:crm")


# --- (3) --siblings sweep: missing skipped, real harvested -------------------


class SiblingSweepTests(HubTestCase):
    def test_siblings_sweep_skips_missing_and_harvests_real(self) -> None:
        real = self.make_source("real")
        missing = self.tmp / "missing"
        write_registry(self.hub, [
            {"name": "missing", "path": str(missing), "default_scope": "project:missing"},
            {"name": "real", "path": str(real), "default_scope": "project:real"},
        ])
        runner = SiblingRunner({real: [("r1", "subj", UNSCOPED)]})
        stdout, stderr = io.StringIO(), io.StringIO()

        rc = gc.main(["--siblings"], repo_root=self.hub, stdout=stdout, stderr=stderr, runner=runner)

        self.assertEqual(rc, 0)
        self.assertIn("missing", stderr.getvalue())
        out = json.loads(stdout.getvalue())
        self.assertEqual(set(out["sources"]), {"real"})
        self.assertEqual(out["sources"]["real"]["newly_harvested"], 1)
        self.assertEqual(out["newly_harvested"], 1)
        self.assertEqual([s["name"] for s in out["skipped"]], ["missing"])
        self.assertEqual(runner.seen_paths, [real.resolve()])  # missing never reached git
        self.assertEqual(pending_envelopes(self.hub)[0]["proposed_lesson"]["scope"], "project:real")

    def test_siblings_sweep_skips_git_log_failure(self) -> None:
        notgit = self.make_source("notgit")  # exists, but the runner says not a repo
        real = self.make_source("real")
        reg = [
            self.sibling(notgit, "notgit", "project:notgit"),
            self.sibling(real, "real", "project:real"),
        ]
        runner = SiblingRunner({real: [("r1", "subj", SCOPED)]})
        stderr = io.StringIO()
        sources = gc.resolve_sources(hub_root=self.hub, siblings=True, registry=reg)
        out = gc.harvest_sources(
            repo_root=self.hub, sources=sources, registry=reg, runner=runner, stderr=stderr
        )
        self.assertEqual([s["name"] for s in out["skipped"]], ["notgit"])
        self.assertIn("not a git repository", out["skipped"][0]["reason"])
        self.assertIn("notgit", stderr.getvalue())
        self.assertEqual(out["sources"]["real"]["newly_harvested"], 1)

    def test_siblings_with_empty_registry_is_an_error(self) -> None:
        stderr = io.StringIO()
        rc = gc.main(["--siblings"], repo_root=self.hub, stdout=io.StringIO(), stderr=stderr,
                     runner=SiblingRunner({}))
        self.assertEqual(rc, 2)
        self.assertIn("registry", stderr.getvalue())

    def test_siblings_does_not_harvest_hub(self) -> None:
        sib = self.make_source("sib")
        reg = [self.sibling(sib)]
        runner = SiblingRunner({self.hub: [("h1", "hub subj", SCOPED)], sib: []})
        rc = gc.main(["--siblings"], repo_root=self.hub, stdout=io.StringIO(), runner=runner,
                     registry=reg)
        self.assertEqual(rc, 0)
        self.assertEqual(runner.seen_paths, [sib.resolve()])
        self.assertEqual(pending_envelopes(self.hub), [])


# --- (4) explicit --source-repo failures are hard ---------------------------


class ExplicitSourceTests(HubTestCase):
    def test_explicit_source_repo_missing_fails(self) -> None:
        missing = self.tmp / "missing"
        stderr = io.StringIO()
        rc = gc.main(["--source-repo", str(missing)], repo_root=self.hub, stdout=io.StringIO(),
                     stderr=stderr, runner=SiblingRunner({}))
        self.assertEqual(rc, 2)
        self.assertIn("missing", stderr.getvalue())

    def test_explicit_source_repo_git_failure_raises_even_if_registered(self) -> None:
        src = self.make_source("sib")
        reg = [self.sibling(src)]
        sources = gc.resolve_sources(
            hub_root=self.hub, siblings=False, source_repos=[str(src)], registry=reg
        )
        self.assertIs(sources[0].explicit, True)
        self.assertEqual(sources[0].name, "sib")  # registry name/scope still applied
        with self.assertRaises(gc.EnvelopeError):
            gc.harvest_sources(
                repo_root=self.hub, sources=sources, registry=reg, runner=SiblingRunner({})
            )

    def test_explicit_and_siblings_dedup_same_path(self) -> None:
        src = self.make_source("sib")
        reg = [self.sibling(src)]
        sources = gc.resolve_sources(
            hub_root=self.hub, siblings=True, source_repos=[str(src)], registry=reg
        )
        self.assertEqual(len(sources), 1)
        self.assertIs(sources[0].explicit, True)  # listed explicitly -> fail, not skip

    def test_relative_source_repo_resolves_against_hub(self) -> None:
        src = self.make_source("sib")
        sources = gc.resolve_sources(
            hub_root=self.hub, siblings=False, source_repos=["../sib"], registry=[]
        )
        self.assertEqual(sources[0].path, src.resolve())
        self.assertEqual(sources[0].name, "sib")
        self.assertIsNone(sources[0].default_scope)


# --- (5) qualified citations + provenance -----------------------------------


class CitationTests(HubTestCase):
    def test_non_hub_citations_qualified_and_provenance_stamped(self) -> None:
        src = self.make_source("sib")
        reg = [self.sibling(src, "another-repo", "project:another-repo")]
        runner = SiblingRunner({src: [
            ("aaaa1111bbbb", "fix the thing (#12)", SCOPED),
            ("cccc2222dddd", "branch work", "Lesson: another lesson.\nScope: program:crm\n"),
        ]})
        gc.harvest(repo_root=self.hub, source_repo=src, registry=reg, runner=runner)
        squash, branch = pending_envelopes(self.hub)
        if "pr_number" not in squash["source_context"]:
            squash, branch = branch, squash

        content = squash["proposed_edit"]["content"]
        self.assertIn("another-repo PR #12", content)
        self.assertIn("another-repo PR #12 (squash-merge commit `aaaa1111`)", content)
        self.assertIn('from another-repo commit "fix the thing (#12)"', content)
        self.assertIn("another-repo PR #12", squash["proposed_lesson"]["evidence"])
        self.assertEqual(squash["source_context"]["source_repo"], str(src.resolve()))
        self.assertEqual(squash["source_context"]["source_repo_name"], "another-repo")
        self.assertEqual(squash["source_context"]["pr_number"], 12)

        bcontent = branch["proposed_edit"]["content"]
        self.assertIn("another-repo branch commit `cccc2222`", bcontent)
        self.assertIn("another-repo commit cccc2222", bcontent)
        self.assertEqual(branch["source_context"]["source_repo_name"], "another-repo")

    def test_non_hub_pr_hint_qualified(self) -> None:
        src = self.make_source("sib")
        reg = [self.sibling(src)]
        runner = SiblingRunner({src: [("cccc2222dddd", "branch work", SCOPED)]})
        gc.harvest(repo_root=self.hub, source_repo=src, registry=reg, runner=runner, pr_hint=7)
        content = pending_envelopes(self.hub)[0]["proposed_edit"]["content"]
        self.assertIn(
            "sib branch commit `cccc2222`, superseded when sib PR #7 squash-merges", content
        )

    def test_hub_citations_stay_unqualified_and_omit_provenance(self) -> None:
        runner = SiblingRunner({self.hub: [
            ("aaaa1111bbbb", "fix the thing (#12)", SCOPED),
            ("cccc2222dddd", "branch work", "Lesson: another lesson.\nScope: program:crm\n"),
        ]})
        gc.harvest(repo_root=self.hub, runner=runner)
        for envelope in pending_envelopes(self.hub):
            self.assertNotIn("source_repo", envelope["source_context"])
            self.assertNotIn("source_repo_name", envelope["source_context"])
            content = envelope["proposed_edit"]["content"]
            self.assertIn('from commit "', content)
        contents = [e["proposed_edit"]["content"] for e in pending_envelopes(self.hub)]
        joined = "\n".join(contents)
        self.assertIn("PR #12 (squash-merge commit `aaaa1111`)", joined)
        self.assertNotIn("hub PR #12", joined)
        self.assertIn("branch commit `cccc2222`", joined)

    def test_commit_reference_qualification_shapes(self) -> None:
        squash = gc.Commit("aaaa1111bbbb", "fix (#12)", "")
        self.assertEqual(
            gc.commit_reference(squash, pr_hint=None),
            ("PR #12", "PR #12 (squash-merge commit `aaaa1111`).", 12),
        )
        self.assertEqual(
            gc.commit_reference(squash, pr_hint=None, source_name="sib"),
            ("sib PR #12", "sib PR #12 (squash-merge commit `aaaa1111`).", 12),
        )
        branch = gc.Commit("cccc2222dddd", "work", "")
        ref, line, pr = gc.commit_reference(branch, pr_hint=None, source_name="sib")
        self.assertEqual((ref, pr), ("sib commit cccc2222", None))
        self.assertTrue(line.startswith("sib branch commit `cccc2222`"))


# --- (6) cross-repo content-hash dedup ---------------------------------------


class CrossRepoDedupTests(HubTestCase):
    def test_same_lesson_from_hub_then_sibling_emits_once(self) -> None:
        src = self.make_source("sib")
        reg = [self.sibling(src)]
        runner = SiblingRunner({
            self.hub: [("h1", "hub subj", SCOPED)],
            src: [("s1", "sib subj (#3)", SCOPED)],
        })
        first = gc.harvest(repo_root=self.hub, runner=runner)
        self.assertEqual(first["newly_harvested"], 1)
        second = gc.harvest(repo_root=self.hub, source_repo=src, registry=reg, runner=runner)
        self.assertEqual(second["newly_harvested"], 0)
        self.assertEqual(len(pending_envelopes(self.hub)), 1)
        # Both cursor keys exist and each records the shared content hash.
        cursor = gc.harvest_cursor.load_cursor(self.hub)
        key = gc.lesson_content_hash(
            scope="program:crm", lesson_type="pattern", text="scoped lesson."
        )
        self.assertIn(key, cursor[f"git:{self.hub.resolve()}"])
        self.assertIn(key, cursor[f"git:{src.resolve()}"])
        self.assertIn("s1:0", cursor[f"git:{src.resolve()}"])
        self.assertNotIn("s1:0", cursor[f"git:{self.hub.resolve()}"])

    def test_same_lesson_from_two_siblings_emits_once_even_after_queue_purge(self) -> None:
        a = self.make_source("a")
        b = self.make_source("b")
        reg = [self.sibling(a, "a", "project:a"), self.sibling(b, "b", "project:b")]
        runner = SiblingRunner({a: [("a1", "sa", SCOPED)], b: [("b1", "sb", SCOPED)]})
        self.assertEqual(
            gc.harvest(repo_root=self.hub, source_repo=a, registry=reg, runner=runner)[
                "newly_harvested"
            ],
            1,
        )
        # Purge the queue: only the cursor's foreign lesson: hash can dedup now.
        for p in (self.hub / "system" / "proposed" / "pending").glob("*.json"):
            p.unlink()
        self.assertEqual(
            gc.harvest(repo_root=self.hub, source_repo=b, registry=reg, runner=runner)[
                "newly_harvested"
            ],
            0,
        )

    def test_content_hash_has_no_repo_component(self) -> None:
        key = gc.lesson_content_hash(scope="project:a", lesson_type="pattern", text="x y")
        self.assertEqual(
            key, gc.lesson_content_hash(scope="project:a", lesson_type="pattern", text="X  y")
        )
        self.assertTrue(key.startswith("lesson:"))
        self.assertEqual(len(key), len("lesson:") + 16)
        # No source-repo argument exists on the hash function at all.
        self.assertEqual(
            set(inspect.signature(gc.lesson_content_hash).parameters),
            {"scope", "lesson_type", "text"},
        )


# --- (7) CLI output shapes ---------------------------------------------------


class CliShapeTests(HubTestCase):
    def test_main_hub_only_json_is_flat(self) -> None:
        runner = SiblingRunner({self.hub: [("h1", "subj", SCOPED)]})
        stdout = io.StringIO()
        rc = gc.main([], repo_root=self.hub, stdout=stdout, runner=runner)
        self.assertEqual(rc, 0)
        out = json.loads(stdout.getvalue())
        self.assertNotIn("sources", out)
        self.assertEqual(
            set(out),
            {
                "commits_scanned", "commits_with_lessons", "skipped_no_scope",
                "skipped_prose", "newly_harvested", "written", "dry_run",
            },
        )
        self.assertEqual(out["newly_harvested"], 1)

    def test_main_source_repo_nested_shape_and_pr_single_source(self) -> None:
        src = self.make_source("sib")
        reg = [self.sibling(src)]
        runner = SiblingRunner({src: [("cccc2222dddd", "branch work", SCOPED)]})
        stdout = io.StringIO()
        rc = gc.main(["--source-repo", str(src), "--pr", "7"], repo_root=self.hub,
                     stdout=stdout, runner=runner, registry=reg)
        self.assertEqual(rc, 0)
        out = json.loads(stdout.getvalue())
        self.assertEqual(set(out), {"sources", "skipped", "newly_harvested", "written", "dry_run"})
        self.assertEqual(set(out["sources"]), {"sib"})
        self.assertEqual(out["sources"]["sib"]["source_repo_name"], "sib")
        self.assertEqual(pending_envelopes(self.hub)[0]["source_context"]["pr_number"], 7)

    def test_main_pr_ignored_on_multi_source_sweep(self) -> None:
        a = self.make_source("a")
        reg = [self.sibling(a, "a", "project:a")]
        runner = SiblingRunner({a: [("cccc2222dddd", "branch work", SCOPED)]})
        stderr = io.StringIO()
        rc = gc.main(["--siblings", "--pr", "7"], repo_root=self.hub, stdout=io.StringIO(),
                     stderr=stderr, runner=runner, registry=reg)
        self.assertEqual(rc, 0)
        self.assertIn("--pr ignored", stderr.getvalue())
        self.assertNotIn("pr_number", pending_envelopes(self.hub)[0]["source_context"])

    def test_main_dry_run_multi_source_writes_nothing(self) -> None:
        a = self.make_source("a")
        reg = [self.sibling(a, "a", "project:a")]
        runner = SiblingRunner({a: [("a1", "subj", SCOPED)]})
        stdout = io.StringIO()
        rc = gc.main(["--siblings", "--dry-run"], repo_root=self.hub, stdout=stdout,
                     runner=runner, registry=reg)
        self.assertEqual(rc, 0)
        out = json.loads(stdout.getvalue())
        self.assertIs(out["dry_run"], True)
        self.assertEqual(out["newly_harvested"], 1)
        self.assertEqual(pending_envelopes(self.hub), [])
        self.assertFalse(gc.harvest_cursor.cursor_path(self.hub).exists())


# --- (8) loop.py integration -------------------------------------------------


class LoopIntegrationTests(HubTestCase):
    def patch_runner(self, runner: SiblingRunner) -> None:
        """Route every harvest through ``runner`` (run_loop has no runner kwarg)."""
        real = gc.harvest

        def patched(*args, **kwargs):
            # harvest_sources forwards its own (default subprocess.run) runner
            # explicitly, so override rather than setdefault.
            kwargs["runner"] = runner
            return real(*args, **kwargs)

        patcher = mock.patch.object(gc, "harvest", patched)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_loop_since_ref_alone_does_not_touch_siblings(self) -> None:
        runner = SiblingRunner({self.hub: [("h1", "subj", SCOPED)]})
        self.patch_runner(runner)

        def boom(**_kwargs):  # must not run
            raise AssertionError("sibling sweep ran without --siblings")

        with mock.patch.object(gc, "harvest_sources", boom):
            summary = loop.run_loop(repo_root=self.hub, since_ref="origin/main")
        self.assertEqual(runner.seen_paths, [self.hub.resolve()])
        self.assertEqual(summary["collected"]["git_commits"]["newly_harvested"], 1)
        self.assertNotIn("git_commit_siblings", summary["collected"])

    def test_loop_siblings_only_harvests_siblings_not_hub(self) -> None:
        sib = self.make_source("sib")
        reg = [self.sibling(sib)]
        runner = SiblingRunner({self.hub: [("h1", "hub", SCOPED)], sib: [("s1", "sib", UNSCOPED)]})
        self.patch_runner(runner)
        summary = loop.run_loop(repo_root=self.hub, siblings=True, sibling_registry=reg)
        self.assertEqual(runner.seen_paths, [sib.resolve()])
        self.assertNotIn("git_commits", summary["collected"])
        sibs = summary["collected"]["git_commit_siblings"]
        self.assertEqual(set(sibs["sources"]), {"sib"})
        self.assertEqual(sibs["newly_harvested"], 1)
        self.assertEqual(all_envelopes(self.hub)[0]["proposed_lesson"]["scope"], "project:sib")

    def test_loop_since_ref_plus_siblings_runs_both(self) -> None:
        sib = self.make_source("sib")
        reg = [self.sibling(sib)]
        runner = SiblingRunner({
            self.hub: [("h1", "hub", SCOPED)],
            sib: [("s1", "sib (#4)", "Lesson: sibling only.\nScope: program:crm\n")],
        })
        self.patch_runner(runner)
        stderr = io.StringIO()
        summary = loop.run_loop(
            repo_root=self.hub, since_ref="origin/main", siblings=True, sibling_registry=reg,
            pr_hint=7, stderr=stderr,
        )
        self.assertEqual(runner.seen_paths, [self.hub.resolve(), sib.resolve()])
        hub_flat = summary["collected"]["git_commits"]
        self.assertEqual(hub_flat["newly_harvested"], 1)
        self.assertNotIn("sources", hub_flat)
        sibs = summary["collected"]["git_commit_siblings"]
        self.assertEqual(sibs["sources"]["sib"]["newly_harvested"], 1)
        # --pr applied to the hub harvest only, never to the sibling sweep.
        by_name = {
            e["source_context"].get("source_repo_name", "hub"): e for e in all_envelopes(self.hub)
        }
        self.assertEqual(set(by_name), {"hub", "sib"})
        self.assertEqual(by_name["hub"]["source_context"]["pr_number"], 7)
        self.assertEqual(by_name["sib"]["source_context"]["pr_number"], 4)  # from its own subject

    def test_loop_cli_accepts_siblings_flag(self) -> None:
        sib = self.make_source("sib")
        write_registry(self.hub, [{"name": "sib", "path": str(sib), "default_scope": "project:sib"}])
        runner = SiblingRunner({sib: [("s1", "sib", SCOPED)]})
        self.patch_runner(runner)
        stdout = io.StringIO()
        rc = loop.main(["--siblings"], repo_root=self.hub, stdout=stdout, stderr=io.StringIO())
        self.assertEqual(rc, 0)
        out = json.loads(stdout.getvalue())
        self.assertEqual(out["collected"]["git_commit_siblings"]["newly_harvested"], 1)
        self.assertEqual(runner.seen_paths, [sib.resolve()])


if __name__ == "__main__":
    unittest.main()

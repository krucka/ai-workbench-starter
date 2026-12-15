"""Tests for the opt-in session hook, :mod:`system.reflect.run_collectors`.

Most tests drive ``run`` with a fake ``git`` runner. The last class makes a
real throwaway repository with ``git init`` in a temporary folder (skipped
when git is not installed); it never reads or changes your git configuration.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from system import location  # noqa: E402
from system.reflect import from_agent_session  # noqa: E402
from system.reflect import from_git_commit as gc  # noqa: E402
from system.reflect import run_collectors as rc  # noqa: E402


@dataclass
class FakeCompleted:
    returncode: int
    stdout: str = ""
    stderr: str = ""


class FakeGit:
    """Fake ``subprocess.run`` for ``git merge-base`` and ``git log``.

    ``merge_bases`` maps a ref to what ``git merge-base HEAD <ref>`` prints;
    any other ref fails like a missing ref (exit 128). ``git log`` returns
    ``commits`` ``(sha, subject, body)`` in the collector's log format.
    """

    def __init__(self, merge_bases: dict[str, str] | None = None, commits=()) -> None:
        self.merge_bases = dict(merge_bases or {})
        self.commits = list(commits)
        self.calls: list[list[str]] = []

    def __call__(self, cmd, capture_output=True, text=True, encoding="utf-8"):  # noqa: ARG002
        self.calls.append(list(cmd))
        action = cmd[3]
        if action == "merge-base":
            ref = cmd[5]
            if ref in self.merge_bases:
                return FakeCompleted(0, self.merge_bases[ref] + "\n")
            return FakeCompleted(128, "", f"fatal: Not a valid object name {ref}")
        if action == "log":
            out = "\n".join(
                gc._FIELD_SEP.join(commit) + gc._RECORD_SEP for commit in self.commits
            )
            return FakeCompleted(0, out)
        raise AssertionError(f"unexpected git call: {cmd}")

    def merge_base_refs(self) -> list[str]:
        return [call[5] for call in self.calls if call[3] == "merge-base"]

    def log_calls(self) -> list[list[str]]:
        return [call for call in self.calls if call[3] == "log"]


def assistant_record(text: str) -> dict:
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def write_jsonl(path: Path, records: list) -> None:
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def pending_envelopes(root: Path) -> list[dict]:
    queue = root / "system" / "proposed" / "pending"
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(queue.glob("*.json"))]


class TempRepoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.err = io.StringIO()
        self.transcript = self.root / "session.jsonl"


# --- read_event ---------------------------------------------------------------


class ReadEventTests(unittest.TestCase):
    def test_read_event(self) -> None:
        cases = [
            ("", {}),
            ("   \n", {}),
            ("{not json", {}),
            ("[1, 2]", {}),
            ('"text"', {}),
            ("42", {}),
            ("null", {}),
            (
                '{"transcript_path": "t.jsonl", "session_id": "s1"}',
                {"transcript_path": "t.jsonl", "session_id": "s1"},
            ),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(rc.read_event(io.StringIO(raw)), expected)

    def test_read_event_tolerates_an_unreadable_stdin(self) -> None:
        closed = io.StringIO("{}")
        closed.close()  # reading raises ValueError

        class Broken:
            def read(self) -> str:
                raise OSError("stdin is gone")

        self.assertEqual(rc.read_event(closed), {})
        self.assertEqual(rc.read_event(Broken()), {})


# --- merge_base ---------------------------------------------------------------


class MergeBaseTests(TempRepoTestCase):
    def test_merge_base_prefers_origin_main(self) -> None:
        git = FakeGit({"origin/main": "aaa111", "main": "bbb222"})
        self.assertEqual(rc.merge_base(self.root, runner=git), "aaa111")
        self.assertEqual(
            git.calls, [["git", "-C", str(self.root), "merge-base", "HEAD", "origin/main"]]
        )

    def test_merge_base_falls_back_to_main(self) -> None:
        git = FakeGit({"main": "bbb222"})
        self.assertEqual(rc.merge_base(self.root, runner=git), "bbb222")
        self.assertEqual(git.merge_base_refs(), ["origin/main", "main"])

    def test_merge_base_is_none_when_no_ref_resolves(self) -> None:
        git = FakeGit({})
        self.assertIsNone(rc.merge_base(self.root, runner=git))
        self.assertEqual(git.merge_base_refs(), ["origin/main", "main"])

    def test_merge_base_treats_blank_output_as_no_answer(self) -> None:
        git = FakeGit({"origin/main": "   ", "main": "ccc333"})
        self.assertEqual(rc.merge_base(self.root, runner=git), "ccc333")

    def test_merge_base_is_none_when_git_is_missing(self) -> None:
        calls = []

        def missing(cmd, **_kwargs):
            calls.append(cmd)
            raise FileNotFoundError("git")

        self.assertIsNone(rc.merge_base(self.root, runner=missing))
        self.assertEqual(len(calls), 1)


# --- run ----------------------------------------------------------------------


class RunTests(TempRepoTestCase):
    def run_hook(self, event: dict, git: FakeGit, default_scope: str | None = None) -> dict:
        return rc.run(
            repo_root=self.root, event=event, default_scope=default_scope,
            stderr=self.err, runner=git,
        )

    def test_run_harvests_markers_from_the_transcript(self) -> None:
        write_jsonl(self.transcript, [
            assistant_record("[[lesson: Exports need a time zone | scope: program:crm | type: failure]]"),
        ])

        report = self.run_hook({"transcript_path": str(self.transcript)}, FakeGit({"origin/main": "base1"}))

        self.assertEqual(report["agent_session"]["markers_total"], 1)
        self.assertEqual(report["agent_session"]["newly_harvested"], 1)
        self.assertEqual(report["git_commits"]["commits_scanned"], 0)
        envelopes = pending_envelopes(self.root)
        self.assertEqual([e["source"] for e in envelopes], ["agent_session"])
        self.assertEqual(envelopes[0]["proposed_destination"], "knowledge/programs/crm/failures.md")
        self.assertEqual(self.err.getvalue(), "")

    def test_run_skips_the_session_harvest_without_a_transcript(self) -> None:
        missing = self.root / "missing.jsonl"
        for event in (
            {},
            {"transcript_path": ""},
            {"transcript_path": str(missing)},
            {"transcript_path": 42},
            {"transcript_path": None},
        ):
            with self.subTest(event=event):
                report = self.run_hook(event, FakeGit({}))
                self.assertEqual(report["agent_session"], "skipped: no transcript_path")
                self.assertIn("git_commits", report)  # the commit harvest still runs
        self.assertFalse((self.root / "system" / "proposed" / "pending").exists())
        self.assertEqual(self.err.getvalue(), "")

    def test_run_harvests_trailers_since_the_merge_base(self) -> None:
        git = FakeGit(
            {"origin/main": "base1"},
            commits=[("sha1", "crm: fix the export", "Lesson: Exports need a time zone.\nScope: program:crm\n")],
        )

        report = self.run_hook({}, git)

        self.assertEqual(report["git_commits"]["newly_harvested"], 1)
        self.assertEqual(git.merge_base_refs(), ["origin/main"])
        [log_cmd] = git.log_calls()
        self.assertEqual(log_cmd[-1], "base1..HEAD")
        self.assertFalse(any(arg.startswith("--max-count") for arg in log_cmd))
        self.assertEqual([e["source"] for e in pending_envelopes(self.root)], ["git_commit"])

    def test_run_falls_back_to_main_then_to_the_last_20_commits(self) -> None:
        with self.subTest("merge-base with main"):
            git = FakeGit({"main": "base2"})
            self.run_hook({}, git)
            self.assertEqual(git.merge_base_refs(), ["origin/main", "main"])
            [log_cmd] = git.log_calls()
            self.assertEqual(log_cmd[-1], "base2..HEAD")
        with self.subTest("no merge-base"):
            git = FakeGit({})
            self.run_hook({}, git)
            self.assertEqual(git.merge_base_refs(), ["origin/main", "main"])
            [log_cmd] = git.log_calls()
            self.assertEqual(log_cmd[-1], "--max-count=20")
            self.assertFalse(any(arg.endswith("..HEAD") for arg in log_cmd))

    def test_run_gives_the_default_scope_to_both_collectors(self) -> None:
        write_jsonl(self.transcript, [assistant_record("[[lesson: Keep kickoff notes short]]")])
        commits = [("sha1", "docs: kickoff notes", "Lesson: Book the kickoff after the order form is signed.\n")]
        event = {"transcript_path": str(self.transcript)}

        unscoped = self.run_hook(event, FakeGit({}, commits))
        self.assertEqual(unscoped["agent_session"]["skipped_no_scope"], 1)
        self.assertEqual(unscoped["git_commits"]["skipped_no_scope"], 1)
        self.assertFalse((self.root / "system" / "proposed" / "pending").exists())

        scoped = self.run_hook(event, FakeGit({}, commits), default_scope="project:onboarding")
        self.assertEqual(scoped["agent_session"]["newly_harvested"], 1)
        self.assertEqual(scoped["git_commits"]["newly_harvested"], 1)
        envelopes = pending_envelopes(self.root)
        self.assertEqual(
            sorted(e["source"] for e in envelopes), ["agent_session", "git_commit"]
        )
        self.assertEqual(
            {e["proposed_lesson"]["scope"] for e in envelopes}, {"project:onboarding"}
        )

    def test_run_warns_and_carries_on_when_a_collector_raises(self) -> None:
        write_jsonl(self.transcript, [assistant_record("[[lesson: x | scope: program:crm]]")])
        with mock.patch.object(
            from_agent_session, "harvest", side_effect=RuntimeError("session boom")
        ), mock.patch.object(gc, "harvest", side_effect=RuntimeError("commit boom")):
            report = self.run_hook({"transcript_path": str(self.transcript)}, FakeGit({}))

        self.assertEqual(report, {})
        self.assertIn("run_collectors.py: session-marker harvest failed: session boom", self.err.getvalue())
        self.assertIn("run_collectors.py: commit-trailer harvest failed: commit boom", self.err.getvalue())

    def test_run_reports_a_failing_git_log_as_a_warning(self) -> None:
        def not_a_repo(cmd, **_kwargs):
            return FakeCompleted(128, "", "fatal: not a git repository")

        report = rc.run(
            repo_root=self.root, event={}, default_scope=None, stderr=self.err, runner=not_a_repo
        )

        self.assertEqual(report, {"agent_session": "skipped: no transcript_path"})
        self.assertIn(
            "commit-trailer harvest failed: git log failed (exit 128): fatal: not a git repository",
            self.err.getvalue(),
        )


# --- main ---------------------------------------------------------------------


class MainTests(TempRepoTestCase):
    def setUp(self) -> None:
        super().setUp()
        env_patch = mock.patch.dict(os.environ)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        os.environ.pop("WORKBENCH_DEFAULT_SCOPE", None)
        self.out = io.StringIO()

    def call_main(self, argv: list[str], stdin: str = "") -> int:
        return rc.main(
            argv, repo_root=self.root, stdin=io.StringIO(stdin), stdout=self.out, stderr=self.err
        )

    def test_main_passes_the_stdin_event_and_prints_the_report(self) -> None:
        fake_run = mock.Mock(return_value={"agent_session": "skipped: no transcript_path"})
        with mock.patch.object(rc, "run", fake_run):
            code = self.call_main([], stdin='{"transcript_path": "t.jsonl"}')

        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.out.getvalue()), {"agent_session": "skipped: no transcript_path"})
        kwargs = fake_run.call_args.kwargs
        self.assertEqual(kwargs["repo_root"], self.root)
        self.assertEqual(kwargs["event"], {"transcript_path": "t.jsonl"})
        self.assertIsNone(kwargs["default_scope"])
        self.assertIs(kwargs["stderr"], self.err)

    def test_main_default_scope_comes_from_the_flag_then_the_environment(self) -> None:
        cases = [
            ([], {}, None),
            ([], {"WORKBENCH_DEFAULT_SCOPE": ""}, None),
            ([], {"WORKBENCH_DEFAULT_SCOPE": "project:onboarding"}, "project:onboarding"),
            (["--default-scope", "domain:writing"], {"WORKBENCH_DEFAULT_SCOPE": "project:onboarding"},
             "domain:writing"),
            (["--default-scope", "domain:writing"], {}, "domain:writing"),
        ]
        for argv, environ, expected in cases:
            with self.subTest(argv=argv, environ=environ):
                fake_run = mock.Mock(return_value={})
                with mock.patch.dict(os.environ, environ), mock.patch.object(rc, "run", fake_run):
                    self.assertEqual(self.call_main(argv), 0)
                self.assertEqual(fake_run.call_args.kwargs["default_scope"], expected)

    def test_main_returns_0_on_bad_arguments(self) -> None:
        fake_run = mock.Mock(return_value={})
        with contextlib.redirect_stderr(io.StringIO()) as usage, mock.patch.object(rc, "run", fake_run):
            code = self.call_main(["--bogus"])

        self.assertEqual(code, 0)
        self.assertIn("unrecognized arguments: --bogus", usage.getvalue())
        fake_run.assert_not_called()
        self.assertEqual(self.out.getvalue(), "")

    def test_main_returns_0_when_run_raises(self) -> None:
        with mock.patch.object(rc, "run", side_effect=RuntimeError("boom")):
            code = self.call_main([])

        self.assertEqual(code, 0)
        self.assertIn("run_collectors.py: unexpected error (ignored): boom", self.err.getvalue())
        self.assertEqual(self.out.getvalue(), "")

    def test_main_returns_0_when_both_collectors_raise(self) -> None:
        write_jsonl(self.transcript, [assistant_record("[[lesson: x | scope: program:crm]]")])
        with mock.patch.object(rc, "merge_base", return_value=None), mock.patch.object(
            from_agent_session, "harvest", side_effect=RuntimeError("session boom")
        ), mock.patch.object(gc, "harvest", side_effect=RuntimeError("commit boom")):
            code = self.call_main([], stdin=json.dumps({"transcript_path": str(self.transcript)}))

        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.out.getvalue()), {})
        self.assertIn("session-marker harvest failed: session boom", self.err.getvalue())
        self.assertIn("commit-trailer harvest failed: commit boom", self.err.getvalue())


# --- a real repository ------------------------------------------------------------


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class RealRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        empty_config = self.tmp / "empty.gitconfig"
        empty_config.write_text("", encoding="utf-8")
        # Keep the developer's own git configuration (hooks, signing, default
        # branch) out of the throwaway repository; nothing global is changed.
        env_patch = mock.patch.dict(
            os.environ, {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty_config)}
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        os.environ.pop("WORKBENCH_DEFAULT_SCOPE", None)
        # A git hook runs with variables that name the real repository: without this, the commits
        # below would land there.
        for name in location.git_overrides():
            os.environ.pop(name, None)
        self.repo = self.tmp / "repo"
        self.git("-c", "init.defaultBranch=main", "init", "-q", str(self.repo))
        self.commit(
            "crm: first notes\n\n"
            "Lesson: The base lesson sits on main and is not harvested.\nScope: program:crm\n"
        )
        self.git("-C", str(self.repo), "checkout", "-q", "-b", "feature")
        self.commit(
            "crm: fix the export\n\n"
            "Lesson: Exports need an explicit time zone.\nScope: program:crm\nLessonType: failure\n"
        )

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", *args], capture_output=True, text=True, encoding="utf-8"
        )
        if done.returncode != 0:
            self.fail(f"git {' '.join(args)} failed: {done.stderr.strip()}")
        return done.stdout

    def commit(self, message: str) -> None:
        message_file = self.tmp / "message.txt"
        message_file.write_text(message, encoding="utf-8")
        self.git(
            "-C", str(self.repo),
            "-c", "user.name=Kit Test", "-c", "user.email=kit-test@example.com",
            "commit", "-q", "--allow-empty", "-F", str(message_file),
        )

    def test_run_harvests_only_the_commits_since_the_merge_base(self) -> None:
        err = io.StringIO()

        report = rc.run(repo_root=self.repo, event={}, default_scope=None, stderr=err)

        self.assertEqual(err.getvalue(), "")
        self.assertEqual(report["git_commits"]["commits_scanned"], 1)
        self.assertEqual(report["git_commits"]["newly_harvested"], 1)
        [envelope] = pending_envelopes(self.repo)
        context = envelope["source_context"]
        self.assertEqual(context["lesson_text"], "Exports need an explicit time zone.")
        self.assertEqual(context["commit_subject"], "crm: fix the export")
        self.assertEqual(context["commit_sha"], self.git("-C", str(self.repo), "rev-parse", "HEAD").strip())
        self.assertEqual(envelope["proposed_destination"], "knowledge/programs/crm/failures.md")

        again = rc.run(repo_root=self.repo, event={}, default_scope=None, stderr=err)
        self.assertEqual(again["git_commits"]["newly_harvested"], 0)

    def test_main_runs_the_real_collectors_and_returns_0(self) -> None:
        transcript = self.tmp / "session.jsonl"
        write_jsonl(transcript, [assistant_record("[[lesson: Keep kickoff notes short]]")])
        out, err = io.StringIO(), io.StringIO()

        code = rc.main(
            ["--default-scope", "project:onboarding"],
            repo_root=self.repo,
            stdin=io.StringIO(json.dumps({"transcript_path": str(transcript)})),
            stdout=out,
            stderr=err,
        )

        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        report = json.loads(out.getvalue())
        self.assertEqual(report["agent_session"]["newly_harvested"], 1)
        self.assertEqual(report["git_commits"]["newly_harvested"], 1)
        scopes = sorted(e["proposed_lesson"]["scope"] for e in pending_envelopes(self.repo))
        # The marker takes the default scope; the trailer names its own.
        self.assertEqual(scopes, ["program:crm", "project:onboarding"])


if __name__ == "__main__":
    unittest.main()

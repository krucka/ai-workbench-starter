"""Tests for bootstrap/update.py: what an older workbench gets, and what it never loses.

Each test makes a small kit with two versions in its history and a workbench that came from the old
one. Run from the kit root:

    python -m unittest discover -s bootstrap/tests
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT_ROOT / "bootstrap"))

import personalize  # noqa: E402
import update  # noqa: E402

NUMBERED = "".join(f"line {i}\n" for i in range(1, 21))
CHANGES = """# What changed

## 0.2.0

### 0.2.0-1: First change

- **Why:** because of `not-a-file.md`.
- **Files:** `docs/guide.md`, `AGENTS.md`,
  `docs/new.md`
- **In your workbench:** run `something.py`.

### 0.2.0-2: Second change

- **Files:** `docs/gone.md`, `docs/workbench-starter-LICENSE.txt`
- **Files in the kit only:** `BOOTSTRAP.md`
- **In your workbench:** nothing.

## 0.1.0

### 0.1.0-1: Too old to show

- **Files:** `docs/guide.md`
"""
OLD = {
    "BOOTSTRAP.md": "old guide\n",
    "README.md": "the kit's own\n",
    "README.md.tmpl": "# {{workbench.name}}\n\nWelcome.\n",
    "AGENTS.md": "the kit's own\n",
    "AGENTS.md.tmpl": "# {{workbench.name}}\n\n" + NUMBERED + "\n{{block.release_gates}}\n\nEnd.\n",
    "LICENSE": "license one\n",
    "bootstrap/personalize.py": 'KIT_VERSION = "0.1.0"\n',  # 0.1.0 had no VERSION file
    "docs/guide.md": NUMBERED,
    "docs/gone.md": "dropped later\n",
    "docs/steady.md": "never changes\n",
}
NEW = {
    **OLD,
    "VERSION": "0.2.0\n",
    "CHANGES.md": CHANGES,
    "BOOTSTRAP.md": "new guide\n",
    "README.md": "the kit's own, new\n",
    "AGENTS.md.tmpl": OLD["AGENTS.md.tmpl"].replace("line 3\n", "line 3\na new rule\n"),
    "LICENSE": "license two\n",
    "bootstrap/personalize.py": "new setup\n",
    "docs/guide.md": NUMBERED.replace("line 10\n", "line 10, improved\n"),
    "docs/new.md": "brand new\n",
}
del NEW["docs/gone.md"]


def workbench_files() -> dict[str, str]:
    """What the setup makes of OLD: templates filled in, the kit's own files gone."""
    return {
        "README.md": "# ops\n\nWelcome.\n",
        "AGENTS.md": "# ops\n\n" + NUMBERED + "\n- Sending email.\n- Spending money.\n\nEnd.\n",
        "docs/workbench-starter-LICENSE.txt": "license one\n",
        "docs/guide.md": NUMBERED,
        "docs/gone.md": "dropped later\n",
        "docs/steady.md": "never changes\n",
        "docs/setup-record.md": "Set up from the AI Workbench Starter kit, version 0.1.0, by an agent.\n",
        ".gitignore": "scratch/\n",
        "projects/x/README.md": "mine\n",
    }


def publish(root: Path, files: dict[str, str]) -> None:
    """Write a kit the way it is published: with the list of its files."""
    listed = {rel: hashlib.sha256(text.encode("utf-8")).hexdigest() for rel, text in files.items()}
    write(root, {**files, update.FILE_LIST: json.dumps(listed)})


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout


def commit(folder: Path, message: str) -> None:
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", message)


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class UpdateCase(unittest.TestCase):
    """A kit with two versions and a workbench from the first, made once and copied for each test."""

    @classmethod
    def setUpClass(cls) -> None:
        made = tempfile.TemporaryDirectory()
        cls.addClassCleanup(made.cleanup)
        cls.made = Path(os.path.realpath(made.name))
        empty = cls.made / "empty-gitconfig"
        empty.write_text("", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": str(empty), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Pat", "GIT_AUTHOR_EMAIL": "pat@example.com",
            "GIT_COMMITTER_NAME": "Pat", "GIT_COMMITTER_EMAIL": "pat@example.com",
        })
        patch.start()
        cls.addClassCleanup(patch.stop)
        for name in update.location.git_overrides():  # in a git hook these would turn the tests on the real repository
            os.environ.pop(name, None)
        kit, workbench = cls.made / "kit", cls.made / "workbench"
        write(kit, OLD)
        git(kit, "init", "-q", "-b", "main")
        commit(kit, "0.1.0")
        git(kit, "tag", "v0.1.0")
        (kit / "docs" / "gone.md").unlink()
        publish(kit, NEW)
        commit(kit, "0.2.0")
        git(kit, "tag", "v0.2.0")
        write(workbench, workbench_files())
        git(workbench, "init", "-q", "-b", "main")
        commit(workbench, "set up")
        git(workbench, "switch", "-q", "-c", "claude/update")

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.kit, self.workbench = self.base / "kit", self.base / "workbench"
        shutil.copytree(self.made / "kit", self.kit)
        shutil.copytree(self.made / "workbench", self.workbench)
        patch = mock.patch.object(update.location, "check", lambda folder: update.location.Verdict(Path(folder), (), ()))
        patch.start()
        self.addCleanup(patch.stop)

    def change(self, rel: str, text: str) -> None:
        write(self.workbench, {rel: text})
        commit(self.workbench, f"the owner changed {rel}")

    def run_update(self, *args: str, kit: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = update.main(["--workbench", str(self.workbench), *args], kit=kit or self.kit, stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def tree(self) -> dict[str, bytes]:
        return {
            p.relative_to(self.workbench).as_posix(): p.read_bytes()
            for p in sorted(self.workbench.rglob("*"))
            if p.is_file() and ".git" not in p.parts
        }

    def read(self, rel: str) -> str:
        return (self.workbench / rel).read_bytes().decode("utf-8")

    def states(self, report: str) -> dict[str, str]:
        found = re.findall(r"^  (by hand|merge|replace|add|remove|left|same) +(\S+)  \(", report, re.M)
        return {path: state for state, path in found}


class ReportTests(UpdateCase):
    def test_an_untouched_workbench(self) -> None:
        before = self.tree()
        code, out, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            self.states(out),
            {
                "AGENTS.md": "merge",
                "docs/guide.md": "replace",
                "docs/workbench-starter-LICENSE.txt": "replace",
                "docs/new.md": "add",
                "docs/gone.md": "remove",
            },
            "the kit's own files and the unchanged ones are not listed",
        )
        self.assertIn("This workbench has kit version 0.1.0; this is version 0.2.0.", out)
        self.assertIn("  0.2.0-1  First change\n  0.2.0-2  Second change\n", out)
        self.assertNotIn("Too old to show", out)
        self.assertRegex(out, r"replace  docs/guide\.md  \(0\.2\.0-1\)")
        self.assertRegex(out, r"remove   docs/gone\.md  \(0\.2\.0-2\)")
        self.assertIn("Nothing was changed.", out)
        self.assertEqual(self.tree(), before)

    def test_a_change_in_the_same_place_is_left_to_the_agent(self) -> None:
        self.change("docs/guide.md", NUMBERED.replace("line 10\n", "line 10, the owner's way\n"))
        code, out, _ = self.run_update()
        self.assertEqual(code, 3)
        self.assertEqual(self.states(out)["docs/guide.md"], "by hand")
        self.assertIn("diff v0.1.0 HEAD -- docs/guide.md", out)

    def test_the_command_it_prints_shows_what_the_kit_changed(self) -> None:
        """With the kit's history, and without it, as for someone who could only download ZIPs."""
        self.change("docs/guide.md", NUMBERED.replace("line 10\n", "line 10, the owner's way\n"))
        self.change("docs/new.md", "the owner's own file of that name\n")
        old = self.base / "old-kit"
        write(old, OLD)
        for args in ((), ("--old-kit", str(old))):
            with self.subTest(args=args):
                _, out, _ = self.run_update(*args)
                commands = [line.strip() for line in out.splitlines() if line.startswith("  git ")]
                self.assertEqual(len(commands), 2, out)
                shown = [subprocess.run(shlex.split(c), capture_output=True, text=True).stdout for c in commands]
                self.assertIn("+line 10, improved", shown[0])
                self.assertIn("+brand new", shown[1])

    def test_a_synced_workbench_is_told_to_move_first(self) -> None:
        verdict = update.location.Verdict(self.workbench, ("X: OneDrive syncs this folder",), ())
        with mock.patch.object(update.location, "check", lambda folder: verdict):
            _, out, _ = self.run_update()
        self.assertLess(out.index("MOVE THE WORKBENCH FIRST"), out.index("What changed since"))
        self.assertIn("OneDrive syncs this folder", out)
        before = self.tree()
        with mock.patch.object(update.location, "check", lambda folder: verdict):
            code, out, err = self.run_update("--apply")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("nothing was written", err)
        self.assertIn("OneDrive syncs this folder", err)
        self.assertEqual(self.tree(), before, "found by Codex: it wrote the files and then said to move")
        with mock.patch.object(update.location, "check", lambda folder: verdict):
            code, _, _ = self.run_update("--apply", "--owner-says-not-synced")
        self.assertEqual((code, self.tree()), (2, before), "the owner's word does not outweigh what was found")

    def test_a_folder_that_could_not_be_checked_waits_for_the_owners_word(self) -> None:
        verdict = update.location.Verdict(self.workbench, (), ("OneDrive's list of folders (denied)",))
        before = self.tree()
        with mock.patch.object(update.location, "check", lambda folder: verdict):
            _, out, _ = self.run_update()
            self.assertLess(out.index("ASK THE OWNER FIRST"), out.index("What changed since"))
            self.assertIn("Could not read OneDrive's list of folders", out)
            code, out, err = self.run_update("--apply")
            self.assertEqual((code, out), (2, ""))
            self.assertIn("--owner-says-not-synced", err)
            self.assertEqual(self.tree(), before, "found by Codex: it wrote the files and then said to ask")
            code, out, err = self.run_update("--apply", "--owner-says-not-synced")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("ASK THE OWNER FIRST", out)
        self.assertEqual(self.read("docs/new.md"), "brand new\n")

    def test_a_file_in_another_encoding_stops_only_itself(self) -> None:
        (self.workbench / "docs" / "guide.md").write_bytes(NUMBERED.replace("line 10", "caf\xe9").encode("cp1252"))
        commit(self.workbench, "saved by an old editor")
        code, out, err = self.run_update()
        self.assertEqual((code, err), (3, ""))
        self.assertRegex(out, r"by hand  docs/guide\.md  .*not UTF-8 text")
        self.assertEqual(self.states(out)["docs/new.md"], "add")


class ApplyTests(UpdateCase):
    def test_the_owners_words_stay_and_the_new_text_arrives(self) -> None:
        self.change("AGENTS.md", self.read("AGENTS.md").replace("End.\n", "End.\n\nNever on a Friday.\n"))
        code, out, err = self.run_update("--apply")
        self.assertEqual((code, err), (0, ""))
        agents = self.read("AGENTS.md")
        self.assertIn("line 3\na new rule\nline 4\n", agents)
        for kept in ("# ops\n", "- Sending email.\n- Spending money.\n", "Never on a Friday.\n"):
            self.assertIn(kept, agents)
        self.assertNotIn("{{", agents)
        self.assertIn("line 10, improved\n", self.read("docs/guide.md"))
        self.assertEqual(self.read("docs/new.md"), "brand new\n")
        self.assertEqual(self.read("docs/workbench-starter-LICENSE.txt"), "license two\n")
        self.assertFalse((self.workbench / "docs" / "gone.md").exists())
        self.assertEqual(self.read("README.md"), "# ops\n\nWelcome.\n", "the kit's own README never lands here")
        self.assertFalse((self.workbench / "BOOTSTRAP.md").exists())
        self.assertFalse((self.workbench / "bootstrap").exists())
        self.assertEqual(self.read("projects/x/README.md"), "mine\n")

        _, out, _ = self.run_update()
        self.assertEqual(set(self.states(out).values()), {"same"}, "running it again finds nothing more to write")

    def test_what_it_cannot_settle_is_not_written(self) -> None:
        mine = NUMBERED.replace("line 10\n", "line 10, the owner's way\n")
        self.change("docs/guide.md", mine)
        self.change("docs/new.md", "the owner's own file of that name\n")
        self.change("docs/gone.md", "dropped later, and changed here\n")
        (self.workbench / "AGENTS.md").unlink()
        commit(self.workbench, "the owner deleted it")
        code, out, _ = self.run_update("--apply")
        self.assertEqual(code, 3)
        states = self.states(out)
        self.assertEqual([states[p] for p in ("docs/guide.md", "docs/new.md")], ["by hand", "by hand"])
        self.assertEqual([states[p] for p in ("docs/gone.md", "AGENTS.md")], ["left", "left"])
        self.assertEqual(self.read("docs/guide.md"), mine)
        self.assertEqual(self.read("docs/new.md"), "the owner's own file of that name\n")
        self.assertEqual(self.read("docs/gone.md"), "dropped later, and changed here\n")
        self.assertFalse((self.workbench / "AGENTS.md").exists())

    def test_a_new_question_in_a_template_is_not_pasted_in(self) -> None:
        publish(self.kit, {**NEW, "AGENTS.md.tmpl": NEW["AGENTS.md.tmpl"].replace("line 7\n", "line 7\n{{owner.name}}\n")})
        before = self.read("AGENTS.md")
        code, out, _ = self.run_update("--apply")
        self.assertEqual(code, 3)
        self.assertEqual(self.states(out)["AGENTS.md"], "by hand")
        self.assertIn("needs owner.name filled in", out)
        self.assertEqual(self.read("AGENTS.md"), before)

    def test_windows_line_endings_stay(self) -> None:
        git(self.workbench, "config", "core.autocrlf", "false")
        self.change("docs/guide.md", NUMBERED.replace("\n", "\r\n"))
        code, _, _ = self.run_update("--apply")
        self.assertEqual(code, 0)
        data = (self.workbench / "docs" / "guide.md").read_bytes()
        self.assertIn(b"line 10, improved\r\n", data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))

    def test_refused_where_it_could_not_be_undone(self) -> None:
        def refused(message: str) -> None:
            before = self.tree()
            code, out, err = self.run_update("--apply")
            self.assertEqual((code, out), (2, ""))
            self.assertIn(message, err)
            self.assertEqual(self.tree(), before)

        git(self.workbench, "switch", "-q", "main")
        refused("is on main")
        git(self.workbench, "switch", "-q", "claude/update")
        write(self.workbench, {"docs/steady.md": "half done\n"})
        refused("uncommitted changes")
        git(self.workbench, "restore", ".")
        real = update._git  # a git that cannot answer is not a clean workbench

        def broken(folder: Path, *args: str):
            if args[0] == "status":
                return subprocess.CompletedProcess(args, 128, b"", b"fatal: something broke")
            return real(folder, *args)

        with mock.patch.object(update, "_git", broken):
            refused("git status --porcelain --untracked-files=no failed: fatal: something broke")
        index = self.workbench / ".git" / "index"
        index.write_bytes(b"not an index")
        refused("git ls-files -v -z failed")
        index.unlink()
        shutil.move(str(self.workbench / ".git"), str(self.base / "kept.git"))
        refused("not the root folder of a git repository")

    def test_a_write_that_fails_says_what_was_written(self) -> None:
        real, done = Path.write_bytes, []

        def full_disk(path: Path, data: bytes) -> int:
            if self.workbench in path.parents and len(done) == 1:
                raise OSError("disk full")
            if self.workbench in path.parents:
                done.append(path)
            return real(path, data)

        with mock.patch.object(Path, "write_bytes", full_disk):
            code, out, err = self.run_update("--apply")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("disk full", err)
        self.assertIn(f"Already written: {done[0].relative_to(self.workbench).as_posix()}.", err)


class IncompleteTests(UpdateCase):
    """What cannot be read must never look like what is not there: that would delete the owner's files."""

    def refused(self, *messages: str) -> None:
        before = self.tree()
        for args in ((), ("--apply",)):
            with self.subTest(args=args):
                code, out, err = self.run_update(*args)
                self.assertEqual((code, out), (2, ""))
                for message in messages:
                    self.assertIn(message, err)
                self.assertEqual(self.tree(), before)

    def test_a_file_missing_from_this_copy_of_the_kit(self) -> None:
        """Found by Codex: one that CHANGES.md lists as changed looked dropped, and the owner's was deleted."""
        for rel in ("docs/guide.md", "docs/steady.md", "AGENTS.md.tmpl"):
            with self.subTest(file=rel):
                kept = self.kit / rel
                data = kept.read_bytes()
                kept.unlink()  # as when unzipping fails on one file
                self.refused("not a whole copy", f"{rel} is missing", "get it again")
                kept.write_bytes(data)
        self.assertEqual(self.run_update()[0], 0)

    def test_a_file_cut_short_in_this_copy_of_the_kit(self) -> None:
        guide = self.kit / "docs" / "guide.md"
        guide.write_bytes(guide.read_bytes()[:40])
        self.refused("docs/guide.md is not as published")

    def test_a_file_of_this_copy_nobody_may_read(self) -> None:
        (self.kit / "docs" / "guide.md").unlink()
        (self.kit / "docs" / "guide.md").mkdir()
        self.refused("docs/guide.md cannot be read")

    def test_a_copy_without_a_list_of_its_files(self) -> None:
        (self.kit / update.FILE_LIST).write_text("{}", encoding="utf-8")
        self.refused("its list is empty")
        (self.kit / update.FILE_LIST).write_text("[]", encoding="utf-8")
        self.refused("no readable bootstrap/files.json")
        (self.kit / update.FILE_LIST).unlink()
        self.refused("no readable bootstrap/files.json")

    def test_line_endings_and_leftovers_do_not_matter(self) -> None:
        guide = self.kit / "docs" / "guide.md"
        guide.write_bytes(guide.read_bytes().replace(b"\n", b"\r\n"))
        cache = self.kit / "bootstrap" / "__pycache__"
        cache.mkdir()
        (cache / "update.pyc").write_bytes(b"\x00\xff\xfe")
        write(self.kit, {"docs/stray.md": "not the kit's\n"})
        code, out, err = self.run_update("--apply")
        self.assertEqual((code, err), (0, ""))
        self.assertFalse((self.workbench / "docs" / "stray.md").exists())
        self.assertNotIn(b"\r", (self.workbench / "docs" / "guide.md").read_bytes())

    def test_an_old_copy_that_is_incomplete(self) -> None:
        old = self.base / "old-kit"
        write(old, {rel: text for rel, text in OLD.items() if rel != "docs/steady.md"})
        code, out, err = self.run_update("--old-kit", str(old))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not these, which differ here: docs/steady.md", err)

        listed = self.base / "old-kit-with-a-list"  # what 0.2.0 and later are
        publish(listed, OLD)
        self.assertEqual(self.run_update("--old-kit", str(listed))[0], 0)
        (listed / "docs" / "guide.md").unlink()
        code, out, err = self.run_update("--old-kit", str(listed))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("docs/guide.md is missing", err)

    def test_a_folder_of_an_old_copy_nobody_may_read(self) -> None:
        old = self.base / "old-kit"
        write(old, OLD)
        cache = old / "bootstrap" / "__pycache__"
        cache.mkdir()
        (cache / "personalize.pyc").write_bytes(b"\x00\xff\xfe")
        (old / "docs" / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1\xff")  # what a Mac leaves behind
        self.assertEqual(self.run_update("--old-kit", str(old))[0], 0)
        real = os.scandir

        def denied(path="."):
            if str(path) == str(old / "docs"):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)

        with mock.patch.object(os, "scandir", denied):
            code, out, err = self.run_update("--old-kit", str(old))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("cannot read all of", err)

    def test_a_workbench_file_that_cannot_be_read_is_not_a_missing_one(self) -> None:
        for rel in ("docs/guide.md", "docs/new.md"):
            (self.workbench / rel).unlink(missing_ok=True)
            (self.workbench / rel).mkdir()  # there, and not readable as a file
        code, out, _ = self.run_update()
        self.assertEqual(code, 3)
        for rel in ("docs/guide.md", "docs/new.md"):
            self.assertRegex(out, rf"by hand  {rel}  .*it is there and cannot be read")

    def test_a_git_that_fails_is_not_a_collision(self) -> None:
        self.change("docs/guide.md", NUMBERED.replace("line 2\n", "line 2, mine\n"))
        real = update._git

        def broken(folder: Path, *args: str):
            if args[0] == "merge-file":
                return subprocess.CompletedProcess(args, 255, b"", b"error: something broke")
            return real(folder, *args)

        with mock.patch.object(update, "_git", broken):
            self.refused("git merge-file failed: error: something broke")

    def test_a_git_that_cannot_say_what_is_ignored_stops_it(self) -> None:
        real = update._git

        def broken(folder: Path, *args: str):
            if args[0] == "check-ignore":
                return subprocess.CompletedProcess(args, 128, b"", b"fatal: something broke")
            return real(folder, *args)

        with mock.patch.object(update, "_git", broken):
            self.refused("git check-ignore failed: fatal: something broke")


class UndoTests(UpdateCase):
    """Everything it writes can be seen and undone with git. What could not be is left to the agent."""

    def test_git_undoes_all_of_it(self) -> None:
        before = self.tree()
        self.assertEqual(self.run_update("--apply")[0], 0)
        self.assertNotEqual(self.tree(), before)
        git(self.workbench, "restore", ".")
        git(self.workbench, "clean", "-q", "-f", "-d")
        self.assertEqual(self.tree(), before)

    def test_a_file_git_does_not_track_is_left_alone(self) -> None:
        for rel in ("docs/guide.md", "docs/gone.md"):
            git(self.workbench, "rm", "-q", "--cached", rel)
        git(self.workbench, "commit", "-q", "-m", "the owner keeps these out of git")
        code, out, _ = self.run_update("--apply")
        self.assertEqual(code, 3)
        for rel in ("docs/guide.md", "docs/gone.md"):
            self.assertRegex(out, rf"by hand  {rel}  .*git does not track its changes here")
        self.assertEqual(self.read("docs/guide.md"), NUMBERED)
        self.assertEqual(self.read("docs/gone.md"), "dropped later\n")
        self.assertEqual(self.read("docs/new.md"), "brand new\n", "a new file is not one git could have tracked")

    def test_a_file_git_was_told_to_overlook_is_left_alone(self) -> None:
        for flag, rel in (("--assume-unchanged", "docs/guide.md"), ("--skip-worktree", "docs/gone.md")):
            git(self.workbench, "update-index", flag, rel)
        mine = NUMBERED.replace("line 2\n", "line 2, mine and not in git\n")
        write(self.workbench, {"docs/guide.md": mine})  # git status stays clean
        code, out, _ = self.run_update("--apply")
        self.assertEqual(code, 3)
        for rel in ("docs/guide.md", "docs/gone.md"):
            self.assertRegex(out, rf"by hand  {rel}  .*git does not track its changes here")
        self.assertEqual(self.read("docs/guide.md"), mine)

    def test_one_it_overlooks_that_is_not_on_the_disk_is_left_alone(self) -> None:
        """Found by Codex: it counted as a new file, and git never showed what was written."""
        self.change("docs/new.md", "the owner's own file of that name\n")
        git(self.workbench, "update-index", "--assume-unchanged", "docs/new.md")
        (self.workbench / "docs" / "new.md").unlink()
        code, out, _ = self.run_update("--apply")
        self.assertEqual(code, 3)
        self.assertRegex(out, r"by hand  docs/new\.md  .*git does not track its changes here")
        self.assertFalse((self.workbench / "docs" / "new.md").exists())

    def test_a_new_file_the_ignore_rules_cover_is_left_to_the_agent(self) -> None:
        """Found by Codex: it was written, git status never listed it, and the update reported success."""
        self.change(".gitignore", "scratch/\ndocs/new.md\n")
        code, out, _ = self.run_update("--apply")
        self.assertEqual(code, 3)
        self.assertRegex(out, r"by hand  docs/new\.md  .*ignore rules leave it out of git")
        self.assertFalse((self.workbench / "docs" / "new.md").exists())
        self.assertIn("line 10, improved\n", self.read("docs/guide.md"), "a tracked file is not affected")

    def test_nothing_is_written_through_a_link(self) -> None:
        elsewhere = self.base / "shared-docs"
        shutil.copytree(self.workbench / "docs", elsewhere)
        shutil.rmtree(self.workbench / "docs")
        try:
            if sys.platform == "win32":
                import _winapi

                _winapi.CreateJunction(str(elsewhere), str(self.workbench / "docs"))
            else:
                (self.workbench / "docs").symlink_to(elsewhere, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"cannot make a link here: {exc}")
        before = {p.name: p.read_bytes() for p in elsewhere.iterdir()}
        _, out, _ = self.run_update()
        for rel in ("docs/guide.md", "docs/gone.md", "docs/new.md"):
            self.assertRegex(out, rf"by hand  {rel}  .*it is a link here, and leads to ")
        with mock.patch.object(update, "require_a_clean_branch", lambda workbench: None):
            self.run_update("--apply")
        self.assertEqual({p.name: p.read_bytes() for p in elsewhere.iterdir()}, before)


class EnvironmentTests(UpdateCase):
    """Git hooks and some tools set variables that make git answer for another repository."""

    def setUp(self) -> None:
        super().setUp()
        self.other = self.base / "other"
        write(self.other, {"a.txt": "a\n"})
        git(self.other, "init", "-q", "-b", "somewhere-else")
        commit(self.other, "x")

    def redirected(self):
        return mock.patch.dict(os.environ, {
            "GIT_DIR": str(self.other / ".git"), "GIT_WORK_TREE": str(self.other),
            "GIT_INDEX_FILE": str(self.other / ".git" / "index"),
        })

    def test_the_workbench_is_asked_and_not_the_other_repository(self) -> None:
        write(self.workbench, {"docs/steady.md": "half done\n"})
        with self.redirected():
            code, out, err = self.run_update("--apply")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("uncommitted changes", err)
        git(self.workbench, "restore", ".")
        with self.redirected():
            code, _, err = self.run_update("--apply")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("line 10, improved\n", self.read("docs/guide.md"))


class VersionTests(UpdateCase):
    def record(self, text: str) -> None:
        self.change("docs/setup-record.md", text)

    def test_the_newest_line_of_the_record_counts(self) -> None:
        self.record(
            "Set up from the AI Workbench Starter kit, version 0.1.0, by an agent.\n\n## Kit updates\n\n"
            "- 2026-12-15: updated to kit version 0.2.0. Left out: 0.2.0-1.\n"
        )
        self.assertEqual(update.workbench_version(self.workbench), (0, 2, 0))
        code, out, _ = self.run_update()
        self.assertEqual(code, 0)
        self.assertIn("already has kit version 0.2.0. Nothing to update.", out)

    def test_a_workbench_newer_than_this_copy_of_the_kit(self) -> None:
        self.record("- 2027-03-01: updated to kit version 0.10.0. Left out: nothing.\n")
        code, _, err = self.run_update()
        self.assertEqual(code, 2)
        self.assertIn("newer than this copy", err)

    def test_a_record_without_a_version_asks_for_it(self) -> None:
        self.record("Set up by hand.\n")
        code, _, err = self.run_update()
        self.assertEqual(code, 2)
        self.assertIn("--from", err)
        self.assertEqual(self.run_update("--from", "0.1.0")[0], 0)
        self.assertEqual(self.run_update("--from", "first")[0], 2)

    def test_not_a_workbench(self) -> None:
        (self.workbench / "docs" / "setup-record.md").unlink()
        self.assertIn("does not look like a workbench", self.run_update()[2])
        code, _, err = self.run_update("--workbench", str(self.kit))
        self.assertEqual(code, 2)
        self.assertIn("is the kit itself", err)

    def test_a_workbench_that_kept_the_setup_files_is_still_one(self) -> None:
        self.change("BOOTSTRAP.md", "kept with --keep-kit-files\n")
        self.assertEqual(self.run_update()[0], 0)


class KitCopyTests(UpdateCase):
    """The ways a person can have fetched the kit."""

    def test_a_shallow_clone_lacks_the_old_version(self) -> None:
        shallow = self.base / "shallow"
        git(self.base, "clone", "-q", "--depth", "1", self.kit.as_uri(), str(shallow))
        code, _, err = self.run_update(kit=shallow)
        self.assertEqual(code, 2)
        self.assertIn("does not hold v0.1.0", err)

    def test_an_unzipped_kit_does_not_take_the_workbenchs_history_for_its_own(self) -> None:
        unzipped = self.workbench / "scratch" / "workbench-kit"
        publish(unzipped, NEW)
        git(self.workbench, "tag", "v0.1.0")  # a tag of the owner's that happens to match
        code, _, err = self.run_update(kit=unzipped)
        self.assertEqual(code, 2)
        self.assertIn("no history of its own", err)

        old = self.workbench / "scratch" / "old-kit"
        write(old, OLD)
        code, out, err = self.run_update("--old-kit", str(old), kit=unzipped)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.states(out)["docs/guide.md"], "replace")

    def test_an_old_kit_that_is_not_the_workbenchs_version_is_refused(self) -> None:
        old = self.base / "unzipped"
        write(old / "ai-workbench-starter-0.1.0", OLD)  # a ZIP often unpacks into a folder of its own
        newer = self.base / "newer"
        write(newer, NEW)
        for folder, message in ((old, "is not a copy of the kit"), (newer, "is kit version 0.2.0, not the workbench's 0.1.0")):
            with self.subTest(folder=folder.name):
                code, out, err = self.run_update("--old-kit", str(folder))
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)
        self.assertEqual(self.run_update("--old-kit", str(old / "ai-workbench-starter-0.1.0"))[0], 0)


class ChangesFileTests(unittest.TestCase):
    """The kit's real CHANGES.md."""

    def setUp(self) -> None:
        self.text = (KIT_ROOT / "CHANGES.md").read_text(encoding="utf-8")
        self.entries = update.entries(self.text)

    def test_files_are_read_from_the_files_line_only(self) -> None:
        first, second, old = update.entries(CHANGES)
        self.assertEqual((first.id, first.version, first.title), ("0.2.0-1", (0, 2, 0), "First change"))
        self.assertEqual(first.files, ("docs/guide.md", "AGENTS.md", "docs/new.md"))
        self.assertEqual(second.files, ("docs/gone.md", "docs/workbench-starter-LICENSE.txt"))
        self.assertEqual(second.kit_only, ("BOOTSTRAP.md",))
        self.assertEqual(first.kit_only, ())
        self.assertEqual(old.id, "0.1.0-1")

    def test_it_covers_this_version_and_numbers_its_changes(self) -> None:
        version = personalize.KIT_VERSION
        self.assertEqual(update.show(max(e.version for e in self.entries)), version)
        self.assertEqual(
            [e.id for e in self.entries if update.show(e.version) == version],
            [f"{version}-{i}" for i in range(1, 1 + sum(update.show(e.version) == version for e in self.entries))],
        )

    def test_every_change_says_why_who_and_what_to_do(self) -> None:
        for part in re.split(r"^### ", self.text, flags=re.M)[1:]:
            with self.subTest(change=part.splitlines()[0]):
                for label in ("- **Why:**", "- **Who needs it:**", "- **Files", "- **In your workbench:**"):
                    self.assertIn(label, part)


if __name__ == "__main__":
    unittest.main()

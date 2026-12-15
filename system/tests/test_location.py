"""Tests for :mod:`system.location`: a synced folder is refused, however it is spelled.

Every computer here is made up (folders in a temporary directory, a registry in a dictionary), so the
answers do not depend on the machine the tests run on. One test reads the real one, to prove the
reading itself works there.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT_ROOT))

from system import location  # noqa: E402

ACCOUNTS = r"Software\Microsoft\OneDrive\Accounts"
ENGINES = r"Software\SyncEngines\Providers\OneDrive"
SHELL = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"


class LocationCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.home = self.base / "home"
        self.home.mkdir()

    def folder(self, *parts: str) -> Path:
        path = self.base.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def windows(self, *, env=None, registry=None, unreadable=()) -> location.Machine:
        """A made-up Windows computer. ``registry`` is {key path: {value name: text}}."""
        registry = registry or {}

        def values(path: str) -> dict[str, str]:
            if path in unreadable:
                raise PermissionError("Access is denied")
            return registry.get(path, {})

        def subkeys(path: str) -> list[str]:
            if path in unreadable:
                raise PermissionError("Access is denied")
            return sorted({key[len(path) + 1:].split("\\")[0] for key in registry if key.startswith(path + "\\")})

        return location.windows_roots(env or {}, self.home, values=values, subkeys=subkeys)

    def check(self, folder: Path, machine: location.Machine) -> location.Verdict:
        return location.check(folder, machine, network_drive=lambda place: False)


class WindowsTests(LocationCase):
    def test_a_plain_local_folder_is_fine(self) -> None:
        verdict = self.check(self.folder("dev", "ai-workbench"), self.windows())
        self.assertTrue(verdict.safe, verdict.reasons)
        self.assertEqual(verdict.exit_code, 0)

    def test_the_home_folder_itself_is_fine(self) -> None:
        self.assertTrue(self.check(self.home / "ai-workbench", self.windows()).safe)

    def test_onedrives_folder_from_the_environment(self) -> None:
        synced = self.folder("cloud-a")
        verdict = self.check(synced / "work" / "ai-workbench", self.windows(env={"OneDriveCommercial": str(synced)}))
        self.assertEqual(verdict.exit_code, 3)
        self.assertIn("OneDrive syncs this folder", verdict.reasons[0])

    def test_onedrives_folder_from_its_account(self) -> None:
        synced = self.folder("cloud-b")
        machine = self.windows(registry={ACCOUNTS + r"\Business1": {"UserFolder": str(synced)}})
        self.assertFalse(self.check(synced / "ai-workbench", machine).safe)

    def test_a_synced_sharepoint_library_has_no_onedrive_in_its_name(self) -> None:
        library = self.folder("home", "Example Co", "Operations - Documents")
        machine = self.windows(registry={ENGINES + r"\1a2b": {"MountPoint": str(library)}})
        self.assertFalse(self.check(library / "ai-workbench", machine).safe)
        self.assertTrue(self.check(self.home / "Example Co" / "ai-workbench", machine).safe)

    def test_documents_wherever_windows_has_put_it(self) -> None:
        moved = self.folder("elsewhere", "Docs")
        machine = self.windows(registry={SHELL: {"Personal": str(moved)}})
        for folder in (moved / "ai-workbench", self.home / "Documents" / "ai-workbench", self.home / "Desktop"):
            with self.subTest(folder=folder):
                verdict = self.check(folder, machine)
                self.assertFalse(verdict.safe)
                self.assertIn("can move into the cloud", verdict.reasons[0])

    def test_one_folder_is_named_once(self) -> None:
        synced = self.folder("cloud-c")
        machine = self.windows(
            env={"OneDrive": str(synced), "OneDriveConsumer": str(synced)},
            registry={ACCOUNTS + r"\Personal": {"UserFolder": str(synced)}},
        )
        self.assertEqual(len(self.check(synced / "x", machine).reasons), 1)

    def test_a_name_that_only_starts_the_same_is_fine(self) -> None:
        synced = self.folder("cloud")
        machine = self.windows(env={"OneDrive": str(synced)})
        self.assertTrue(self.check(self.folder("cloud-notes", "ai-workbench"), machine).safe)

    def test_a_registry_that_cannot_be_read_is_not_a_clean_answer(self) -> None:
        for key in (ACCOUNTS, ENGINES, SHELL):
            with self.subTest(key=key):
                machine = self.windows(unreadable=(key,))
                verdict = self.check(self.folder("dev"), machine)
                self.assertEqual(verdict.exit_code, 2)
                self.assertIn("this answer is incomplete", location.explain(verdict, None))
        machine = self.windows(env={"OneDrive": str(self.folder("cloud-d"))}, unreadable=(ACCOUNTS,))
        self.assertEqual(self.check(self.base / "cloud-d" / "x", machine).exit_code, 3, "a reason found still counts")

    def test_what_may_be_written_where(self) -> None:
        """The setup and the update ask this before their first write."""
        synced = self.check(self.folder("cloud-h") / "x", self.windows(env={"OneDrive": str(self.base / "cloud-h")}))
        unknown = self.check(self.folder("dev"), self.windows(unreadable=(ACCOUNTS,)))
        fine = self.check(self.folder("dev"), self.windows())
        self.assertEqual([v.safe for v in (synced, unknown, fine)], [False, False, True])
        for confirmed in (False, True):
            with self.subTest(confirmed=confirmed):
                self.assertIn("OneDrive syncs this folder", location.refusal(synced, confirmed=confirmed))
                self.assertIsNone(location.refusal(fine, confirmed=confirmed))
        said = location.refusal(unknown, confirmed=False)
        self.assertIn("ask the owner", said)
        self.assertIn(location.CONFIRM, said)
        self.assertIsNone(location.refusal(unknown, confirmed=True))

    def test_a_network_drive(self) -> None:
        verdict = location.check(self.folder("dev"), self.windows(), network_drive=lambda place: True)
        self.assertEqual(verdict.exit_code, 3)
        self.assertIn("network drive", verdict.reasons[0])
        verdict = location.check(self.folder("dev"), self.windows(), network_drive=lambda place: None)
        self.assertEqual((verdict.exit_code, verdict.safe), (2, False), "a drive Windows cannot place is not a local one")
        self.assertIn("what kind of drive", location.explain(verdict, None))


    @unittest.skipUnless(sys.platform == "win32", "asks Windows about its drives")
    def test_windows_is_asked_what_a_drive_is(self) -> None:
        self.assertIs(location._network_drive(self.base), False)
        self.assertIs(location._network_drive(Path("//server/share/folder")), True)
        unused = next(letter for letter in "QXYZWVUTSRPONMLKJIHGFEDB" if not os.path.exists(letter + ":" + os.sep))
        self.assertIsNone(location._network_drive(Path(unused + ":" + os.sep) / "folder"))


class NameTests(LocationCase):
    def test_a_folder_named_for_a_service_is_refused_and_says_why(self) -> None:
        for name in ("OneDrive", "OneDrive - Example Co", "onedrive", "Dropbox", "Dropbox (Example)", "Google Drive",
                     "My Drive", "iCloudDrive", "iCloud Drive"):
            with self.subTest(name=name):
                verdict = self.check(self.folder("d", name, "ai-workbench"), self.windows())
                self.assertFalse(verdict.safe)
                self.assertIn("counts as synced here", verdict.reasons[0])
                self.assertIsNotNone(location.refusal(verdict, confirmed=True))

    def test_a_folder_that_only_mentions_one_is_fine(self) -> None:
        for name in ("onedrive-migration", "OneDriveNotes", "my dropbox import", "Boxes"):
            with self.subTest(name=name):
                self.assertTrue(self.check(self.folder("d", name, "ai-workbench"), self.windows()).safe)


class LinkTests(LocationCase):
    def test_a_link_into_a_synced_folder_is_refused(self) -> None:
        synced = self.folder("cloud-e", "ai-workbench")
        link = self.base / "looks-local"
        try:
            if sys.platform == "win32":
                import _winapi

                _winapi.CreateJunction(str(synced), str(link))  # needs no special rights, unlike a symlink
            else:
                link.symlink_to(synced, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"cannot make a link here: {exc}")
        machine = self.windows(env={"OneDrive": str(self.base / "cloud-e")})
        self.assertFalse(self.check(link, machine).safe)
        self.assertFalse(self.check(link / "inner", machine).safe)


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class GitDataTests(LocationCase):
    """A folder can be fine while git keeps its data in a synced one. Real repositories, since git is asked."""

    def setUp(self) -> None:
        super().setUp()
        self.synced = self.folder("cloud")
        self.machine = self.windows(env={"OneDrive": str(self.synced)})

    def git(self, folder: Path, *args: str) -> None:
        # A clean environment: in a git hook, the variables it sets would turn these on the real repository.
        identity = ["-c", "user.name=Pat", "-c", "user.email=pat@example.com"]
        subprocess.run(["git", "-C", str(folder), *identity, *args], check=True, capture_output=True,
                       env=location.git_environment())

    def repo(self, *parts: str) -> Path:
        folder = self.folder(*parts)
        self.git(folder, "init", "-q")
        (folder / "a.txt").write_text("a\n", encoding="utf-8")
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "-m", "x")
        return folder

    def link(self, link: Path, target: Path) -> None:
        try:
            if sys.platform == "win32":
                import _winapi

                _winapi.CreateJunction(str(target), str(link))
            else:
                link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"cannot make a link here: {exc}")

    def rewrite(self, path: Path, text: str) -> None:
        path.unlink()  # git hides its .git file on Windows, where a hidden file cannot be opened to write
        path.write_text(text, encoding="utf-8")

    def refused(self, folder: Path) -> None:
        verdict = self.check(folder, self.machine)
        self.assertEqual(verdict.exit_code, 3, verdict)
        self.assertEqual(len(verdict.reasons), 1, verdict.reasons)
        self.assertIn("git keeps data of it in", verdict.reasons[0])
        self.assertIn("OneDrive syncs this folder", verdict.reasons[0])

    def test_a_worktree_copied_out_of_a_synced_folder_still_writes_there(self) -> None:
        tree = self.base / "local-tree"
        self.git(self.repo("cloud", "repo"), "worktree", "add", "-q", str(tree))
        self.refused(tree)
        self.refused(tree / "docs" / "not-there-yet")
        self.rewrite(tree / ".git", "gitdir: ../cloud/repo/.git/worktrees/local-tree\n")
        self.refused(tree)

    def test_repositories_whose_data_is_local_are_fine(self) -> None:
        repo, tree = self.repo("local", "repo"), self.base / "local" / "tree"
        self.git(repo, "worktree", "add", "-q", str(tree))
        self.git(self.base, "clone", "-q", "--shared", str(repo), str(self.base / "local" / "shared"))
        (self.folder("local", "no-repo") / ".git").mkdir()  # an empty one is no repository
        for name in ("repo", "tree", "shared", "no-repo"):
            with self.subTest(folder=name):
                verdict = self.check(self.base / "local" / name, self.machine)
                self.assertEqual((verdict.exit_code, verdict.reasons, verdict.unread), (0, (), ()))

    def test_a_repository_of_its_own_inside_such_a_worktree_is_fine(self) -> None:
        tree = self.base / "outer-tree"
        self.git(self.repo("cloud", "repo"), "worktree", "add", "-q", str(tree))
        self.assertEqual(self.check(self.repo("outer-tree", "scratch", "kit"), self.machine).exit_code, 0)

    def test_links_into_a_synced_folder_are_followed(self) -> None:
        """Found by Codex: the folder was local, its .git, or only the objects in it, a link into OneDrive."""
        for name in (".git", ".git/objects"):
            with self.subTest(link=name):
                repo = self.repo("local", "linked" + name.replace("/", "-"))
                moved = self.synced / name.replace("/", "-")
                shutil.move(str(repo / name), str(moved))
                self.link(repo / name, moved)
                self.refused(repo)

    def test_objects_borrowed_from_a_synced_repository(self) -> None:
        """Found by Codex: what `git clone --shared` makes."""
        shared = self.base / "shared"
        self.git(self.base, "clone", "-q", "--shared", str(self.repo("cloud", "repo")), str(shared))
        self.refused(shared)
        shutil.move(str(self.synced / "repo"), str(self.synced / "renamed"))
        verdict = self.check(shared, self.machine)
        self.assertEqual(verdict.exit_code, 2, "what it borrowed is gone, and git says so")

    def test_variables_that_point_git_elsewhere_change_nothing(self) -> None:
        """Found by Codex: with GIT_DIR naming a local repository, the synced one passed as fine."""
        tree, other = self.base / "local-tree", self.repo("local", "other")
        self.git(self.repo("cloud", "repo"), "worktree", "add", "-q", str(tree))
        for name, value in (("GIT_DIR", other / ".git"), ("GIT_COMMON_DIR", other / ".git"),
                            ("GIT_OBJECT_DIRECTORY", other / ".git" / "objects"), ("GIT_WORK_TREE", other)):
            with self.subTest(variable=name), mock.patch.dict(os.environ, {name: str(value)}):
                self.refused(tree)
                self.assertNotIn(name, location.git_environment())

    def test_a_git_that_will_not_list_those_variables_is_no_answer(self) -> None:
        location.git_overrides.cache_clear()
        self.addCleanup(location.git_overrides.cache_clear)
        silent = subprocess.CompletedProcess([], 0, b"", b"")
        with mock.patch.object(location.subprocess, "run", return_value=silent):
            verdict = self.check(self.base / "local-tree", self.machine)
            self.assertEqual(verdict.exit_code, 0, "no repository here, so nothing to ask")
            (self.folder("local-tree") / ".git").mkdir()
            self.assertEqual(self.check(self.base / "local-tree", self.machine).exit_code, 2)

    def test_what_git_cannot_say_is_not_a_clean_answer(self) -> None:
        def unclear(folder: Path, **options) -> None:
            verdict = location.check(folder, self.machine, **{"network_drive": lambda place: False, **options})
            self.assertEqual(verdict.exit_code, 2, verdict)

        tree = self.base / "orphan"
        repo = self.repo("local", "main")
        self.git(repo, "worktree", "add", "-q", str(tree))
        unclear(tree, network_drive=lambda place: None if "main" in Path(place).parts else False)
        with mock.patch.object(location.subprocess, "run", side_effect=FileNotFoundError("no git")):
            unclear(tree)
        real = os.lstat

        def denied(path, *args, **kwargs):
            if str(path) == str(tree / ".git"):
                raise PermissionError(13, "Permission denied")
            return real(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", denied):
            unclear(tree)
        shutil.move(str(repo), str(self.base / "local" / "renamed"))
        unclear(tree)
        self.rewrite(tree / ".git", "nonsense\n")
        unclear(tree)


class DropboxTests(LocationCase):
    def dropbox(self, text: str) -> location.Machine:
        info = self.folder("appdata", "Dropbox") / "info.json"
        info.write_text(text, encoding="utf-8")
        return self.windows(env={"LOCALAPPDATA": str(self.base / "appdata")})

    def test_its_own_settings_name_the_folder(self) -> None:
        synced = self.folder("team files")
        machine = self.dropbox(json.dumps({"business": {"path": str(synced), "host": 1}}))
        self.assertFalse(self.check(synced / "ai-workbench", machine).safe)

    def test_settings_that_cannot_be_read_are_not_a_clean_answer(self) -> None:
        for text in ("{broken", "[]", '{"personal": 1}'):
            with self.subTest(text=text):
                self.assertEqual(self.check(self.folder("dev"), self.dropbox(text)).exit_code, 2)

    def test_settings_nobody_may_open_are_not_missing_ones(self) -> None:
        """Found by Codex: is_file() answers no to both, so a folder Dropbox syncs passed as fine."""
        self.assertEqual(self.check(self.folder("dev"), self.windows()).exit_code, 0, "no settings file, no Dropbox")
        real = Path.read_text

        def denied(path: Path, *args, **kwargs) -> str:
            if path.name == "info.json":
                raise PermissionError(13, "Permission denied")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", denied):
            for machine in (self.windows(), location.macos_roots(self.home), location.linux_roots(self.home)):
                verdict = self.check(self.folder("dev"), machine)
                self.assertEqual(verdict.exit_code, 2)
                self.assertIn("Dropbox's settings", location.explain(verdict, None))

    def test_a_synced_folder_nobody_may_look_at_is_not_ruled_out(self) -> None:
        synced = self.folder("cloud-i")
        machine = self.windows(env={"OneDrive": str(synced)})
        real = os.path.samefile

        def denied(a, b) -> bool:
            if str(synced) in (str(a), str(b)):
                raise PermissionError(13, "Permission denied")
            return real(a, b)

        with mock.patch.object(os.path, "samefile", denied):
            verdict = self.check(self.folder("dev"), machine)
            self.assertEqual(verdict.exit_code, 2)
            self.assertIn(str(synced), verdict.unread[0])
            self.assertEqual(self.check(synced / "x", machine).exit_code, 3, "its own name is enough")

    def test_dropbox_is_looked_for_when_the_environment_is_bare(self) -> None:
        synced = self.folder("team files")
        info = self.folder("home", "AppData", "Local", "Dropbox") / "info.json"
        info.write_text(json.dumps({"personal": {"path": str(synced)}}), encoding="utf-8")
        self.assertEqual(self.check(synced / "x", self.windows(env={})).exit_code, 3)


class MacAndLinuxTests(LocationCase):
    def test_macos_folders(self) -> None:
        machine = location.macos_roots(self.home)
        for rel in ("Documents/ai-workbench", "Desktop/ai-workbench", "Library/CloudStorage/OneDrive-Example/x",
                    "Library/Mobile Documents/com~apple~CloudDocs/x"):
            with self.subTest(rel=rel):
                self.assertFalse(self.check(self.home / rel, machine).safe)
        self.assertTrue(self.check(self.home / "ai-workbench", machine).safe)

    def test_linux_reads_dropbox(self) -> None:
        synced = self.folder("home", "shared")
        info = self.folder("home", ".dropbox") / "info.json"
        info.write_text(json.dumps({"personal": {"path": str(synced)}}), encoding="utf-8")
        machine = location.linux_roots(self.home)
        self.assertFalse(self.check(synced / "x", machine).safe)
        self.assertTrue(self.check(self.home / "ai-workbench", machine).safe)


class SuggestionAndCommandTests(LocationCase):
    def test_the_suggested_place_passes_the_check(self) -> None:
        options = {"network_drive": lambda place: False}
        self.assertEqual(location.better_place(self.windows(), **options), self.home / "ai-workbench")
        everything = self.windows(env={"OneDrive": str(self.base)})
        self.assertIsNone(location.better_place(everything, **options), "nothing to suggest when home itself is synced")

    def test_the_command_says_what_it_found(self) -> None:
        synced = self.folder("cloud-f")
        machine = self.windows(env={"OneDrive": str(synced)})
        with mock.patch.object(location, "this_machine", lambda: machine):
            out = io.StringIO()
            self.assertEqual(location.main([str(synced / "ai-workbench")], stdout=out), 3)
            self.assertIn("Not a safe place for the workbench", out.getvalue())
            self.assertIn(str(synced), out.getvalue())
            self.assertIn("docs/where-it-lives.md", out.getvalue())
            out = io.StringIO()
            self.assertEqual(location.main([str(self.folder("dev"))], stdout=out), 0)
            self.assertIn("No synced folder found", out.getvalue())

    def test_without_a_folder_it_checks_the_one_you_are_in(self) -> None:
        """Not the one the script is in: an update runs the new kit's copy from inside the workbench."""
        here = self.folder("cloud-g", "ai-workbench")
        machine = self.windows(env={"OneDrive": str(self.base / "cloud-g")})
        before = os.getcwd()
        self.addCleanup(os.chdir, before)  # runs before the folder is removed
        os.chdir(here)
        with mock.patch.object(location, "this_machine", lambda: machine):
            out = io.StringIO()
            self.assertEqual(location.main([], stdout=out), 3)
        self.assertIn(str(here), out.getvalue())

    def test_the_guide_it_names_exists(self) -> None:
        self.assertTrue((KIT_ROOT / location.GUIDE).is_file())

    def test_this_computer_gives_an_answer(self) -> None:
        """Whatever it is: what a computer lets us read is not for a test to demand."""
        self.assertIn(location.check(self.base).exit_code, (0, 2, 3))


if __name__ == "__main__":
    unittest.main()

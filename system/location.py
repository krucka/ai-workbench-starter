"""Is this folder a safe home for the workbench? Not inside a synced folder.

Git keeps its data in many small files that must change together. A sync service (OneDrive, iCloud
Drive, Dropbox, Google Drive) copies them one at a time while git is writing, which can corrupt the
repository: git's own FAQ says not to sync any part of one this way. On many computers the service
takes over Desktop, Documents and Pictures by itself, so a workbench there can break although nobody
chose to sync it. A network drive is refused too: the workbench belongs on a local one.

    python system/location.py             # the folder you are in
    python system/location.py <folder>    # another one, such as one you are about to use

Exit codes: 0 fine as far as this check can see; 3 not a safe place, with the reason; 2 cannot tell
(something it needed could not be read). Anything else means the check itself broke, which is no
answer. It changes nothing.

What it looks at: the folders OneDrive itself says it syncs (the Windows registry and environment);
Dropbox's own settings file; the folders macOS keeps cloud files in; Desktop, Documents, Pictures,
Music and Videos, wherever Windows has put them; folder names a sync service uses; and, on Windows,
whether the drive is a network drive. Git can keep a repository's data in other folders (a linked
worktree, a link, a clone that borrows another one's objects), so git is asked where, and those are
checked too. It does not see every service: if you know that something else
copies the folder to a cloud, it is not a safe place either. ``docs/where-it-lives.md`` has the
reasons and how to move a workbench.

Whatever is there and cannot be read is reported as unread, never taken for something that is not
there. So nothing here asks ``Path.exists()`` or ``is_file()``, which answer no to both.

The setup and the update ask ``refusal`` before they write: a synced folder is refused whatever anyone
says, and an incomplete answer until the owner has said that nothing syncs the folder.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

GUIDE = "docs/where-it-lives.md"
CONFIRM = "--owner-says-not-synced"  # the setup's and the update's option that carries the owner's word

# Names the services give their own folders. A name is not proof that the folder syncs today, but it
# counts as if it were: the service takes such a folder up again, and another place is easily found.
SERVICE_FOLDER = re.compile(
    r"OneDrive(?: - .+)?|Dropbox(?: \(.+\))?|Google ?Drive|My Drive|iCloud ?Drive|Box Sync", re.IGNORECASE
)
# The registry's names for the folders Windows and OneDrive can move into the cloud.
WINDOWS_FOLDERS = {
    "Desktop": "Desktop",
    "Personal": "Documents",
    "My Pictures": "Pictures",
    "My Music": "Music",
    "My Video": "Videos",
}
ONEDRIVE_ENV = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
NOT_THERE = (FileNotFoundError, NotADirectoryError)  # every other OSError is something that cannot be read
DRIVE_REMOTE = 4  # GetDriveTypeW's answer for a network drive
DRIVE_NOT_KNOWN = (0, 1)  # its answers for a drive it cannot place, and for one that is not there


@dataclass
class Machine:
    """What this computer says about its folders: (folder, why it is not safe) pairs, and what could
    not be read."""

    home: Path
    roots: list[tuple[Path, str]] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Verdict:
    folder: Path
    reasons: tuple[str, ...]  # why it is not a safe place
    unread: tuple[str, ...]  # what the check could not read

    @property
    def safe(self) -> bool:
        """Nothing found, and nothing left unread: an incomplete answer is not a safe one."""
        return not self.reasons and not self.unread

    @property
    def exit_code(self) -> int:
        if self.reasons:
            return 3  # not 1, which is what a Python that crashed returns
        return 2 if self.unread else 0


# --- what the computer says ---------------------------------------------------------


def _registry_values(path: str) -> dict[str, str]:
    """The text values of one key under HKEY_CURRENT_USER, with %VARIABLES% filled in; {} if the key
    does not exist. Raises OSError when it exists and cannot be read."""
    import winreg  # noqa: PLC0415 - Windows only

    values: dict[str, str] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, value, kind = winreg.EnumValue(key, i)
                if isinstance(value, str) and kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                    values[name] = winreg.ExpandEnvironmentStrings(value)
    except FileNotFoundError:
        pass
    return values


def _registry_subkeys(path: str) -> list[str]:
    import winreg  # noqa: PLC0415 - Windows only

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except FileNotFoundError:
        return []


def windows_roots(env: Mapping[str, str], home: Path, *, values: Any = None, subkeys: Any = None) -> Machine:
    values = values or _registry_values
    subkeys = subkeys or _registry_subkeys
    machine = Machine(home)
    synced = "OneDrive syncs this folder"
    for name in ONEDRIVE_ENV:
        if env.get(name):
            machine.roots.append((Path(env[name]), synced))
    # OneDrive's own lists: each account's folder, then every folder it keeps in step, which is where
    # a synced SharePoint or Teams library shows up.
    for parent, value in (
        (r"Software\Microsoft\OneDrive\Accounts", "UserFolder"),
        (r"Software\SyncEngines\Providers\OneDrive", "MountPoint"),
    ):
        try:
            for sub in subkeys(parent):
                folder = values(f"{parent}\\{sub}").get(value)
                if folder:
                    machine.roots.append((Path(folder), synced))
        except OSError as exc:
            machine.unread.append(f"OneDrive's list of folders ({exc})")
    shell = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    try:
        moved = values(shell)
    except OSError as exc:
        moved = {}
        machine.unread.append(f"where Windows keeps Desktop and Documents ({exc})")
    for key, name in WINDOWS_FOLDERS.items():
        why = f"this is the {name} folder, which Windows and OneDrive can move into the cloud at any time"
        for folder in {moved.get(key) or "", str(home / name)} - {""}:
            machine.roots.append((Path(folder), why))
    machine.roots.append((home / "Box", "Box keeps its cloud files in a folder of this name"))
    for key, folder in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming")):
        _add_dropbox(machine, Path(env.get(key) or home / "AppData" / folder) / "Dropbox" / "info.json")
    return machine


def macos_roots(home: Path) -> Machine:
    machine = Machine(home)
    machine.roots.append((home / "Library" / "Mobile Documents", "iCloud Drive syncs this folder"))
    machine.roots.append(
        (home / "Library" / "CloudStorage", "macOS keeps the folders of OneDrive, Google Drive and other cloud services here")
    )
    for name in ("Desktop", "Documents"):
        machine.roots.append(
            (home / name, f"this is the {name} folder, which iCloud Drive and OneDrive can move into the cloud at any time")
        )
    _add_dropbox(machine, home / ".dropbox" / "info.json")
    return machine


def linux_roots(home: Path) -> Machine:
    machine = Machine(home)
    _add_dropbox(machine, home / ".dropbox" / "info.json")
    return machine


def _add_dropbox(machine: Machine, info: Path) -> None:
    """Dropbox's folders, from the settings file it writes. No such file: no Dropbox here."""
    try:
        accounts = json.loads(info.read_text(encoding="utf-8"))
        folders = [account["path"] for account in accounts.values() if account.get("path")]
    except NOT_THERE:
        return
    except (OSError, ValueError, AttributeError, TypeError, KeyError) as exc:
        machine.unread.append(f"Dropbox's settings ({info}: {exc})")
        return
    machine.roots.extend((Path(folder), "Dropbox syncs this folder") for folder in folders)


def this_machine() -> Machine:
    home = Path.home()
    if sys.platform == "win32":
        return windows_roots(os.environ, home)
    if sys.platform == "darwin":
        return macos_roots(home)
    return linux_roots(home)


# --- the check ----------------------------------------------------------------------


def _same_spelling(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _same_folder(a: Path, b: Path) -> bool:
    """Whether two paths are one folder, which can be spelled several ways. Raises OSError when one of
    them is there and cannot be looked at, because then nobody can tell."""
    if _same_spelling(a, b):
        return True
    try:
        return os.path.samefile(a, b)
    except NOT_THERE:
        return False


def _inside(folder: Path, root: Path) -> bool:
    parts = (folder, *folder.parents)
    # The names first: they settle it without looking at folders that may not let us.
    return any(_same_spelling(part, root) for part in parts) or any(_same_folder(part, root) for part in parts)


def _network_drive(folder: Path) -> bool | None:
    """Whether the folder is on a network drive; None when Windows cannot say what the drive is."""
    if sys.platform != "win32":
        return False
    import ctypes  # noqa: PLC0415 - Windows only

    anchor = folder.anchor
    if anchor.startswith("\\\\") and not anchor.startswith(("\\\\?\\", "\\\\.\\")):
        return True
    get_type = ctypes.windll.kernel32.GetDriveTypeW
    get_type.argtypes, get_type.restype = [ctypes.c_wchar_p], ctypes.c_uint
    kind = get_type(anchor)
    return None if kind in DRIVE_NOT_KNOWN else kind == DRIVE_REMOTE


@functools.lru_cache(maxsize=1)
def git_overrides() -> frozenset[str]:
    """The environment variables that make git answer for another repository than the folder it is asked
    about, in git's own list. A git hook is run with some of them set."""
    done = subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True)
    if done.returncode != 0 or not done.stdout.strip():
        raise OSError("git did not list the variables that redirect it")
    return frozenset(os.fsdecode(done.stdout).split())


def git_environment() -> dict[str, str]:
    """What to run git with: nothing that redirects it, and its own words, untranslated."""
    overrides = git_overrides()
    return {**{name: value for name, value in os.environ.items() if name not in overrides}, "LC_ALL": "C"}


def _ask_git(folder: Path, *args: str) -> list[str] | None:
    """git's answer, line by line; None when it says that there is no repository here. Raises OSError
    when it cannot say."""
    done = subprocess.run(["git", "-C", str(folder), "-c", "core.quotePath=false", *args],
                          capture_output=True, env=git_environment())
    said = os.fsdecode(done.stderr).strip()
    if done.returncode == 0 and "error:" not in said:
        return os.fsdecode(done.stdout).splitlines()
    if "not a git repository (or any" in said:
        return None
    raise OSError(said or f"git ended with {done.returncode}")


def _git_folders(folder: Path) -> list[Path]:
    """Every folder git keeps this one's data in: its own, the one a linked worktree shares, the
    objects, and those it borrows from other repositories. Git is asked, since it knows more ways to
    spread them than ``.git`` shows. A worktree copied out of a synced folder still names the one it left."""
    for start in (folder, *folder.parents):
        try:
            os.lstat(start / ".git")
        except NOT_THERE:
            continue
        named = _ask_git(start, "rev-parse", "--git-dir", "--git-common-dir", "--git-path", "objects")
        if named is None:
            return []
        for line in _ask_git(start, "count-objects", "-v") or []:
            if line.startswith("alternate: "):
                named.append(line.removeprefix("alternate: "))
        if any(name.startswith('"') for name in named):
            raise OSError(f"a path git had to quote: {named}")
        return [Path(os.path.abspath(start / name)) for name in dict.fromkeys(named)]
    return []


def check(folder: Path | str, machine: Machine | None = None, *, network_drive: Any = _network_drive) -> Verdict:
    """What is known against this folder, and against any other that git keeps its data in."""
    machine = machine or this_machine()
    written = Path(os.path.abspath(os.path.expanduser(str(folder))))
    reasons, unread = _look_at(written, machine, network_drive)
    known = set(reasons)
    try:
        git_folders = _git_folders(written)
    except OSError as exc:
        unread.append(f"where git keeps its data ({exc})")
    else:
        for data in git_folders:
            more, unseen = _look_at(data, machine, network_drive)
            reasons += [f"git keeps data of it in {data}. {reason}" for reason in more if reason not in known]
            known.update(more)
            unread += unseen
    return Verdict(written, tuple(reasons), tuple([*machine.unread, *dict.fromkeys(unread)]))


def _look_at(written: Path, machine: Machine, network_drive: Any) -> tuple[list[str], list[str]]:
    """(reasons, unread) for one folder, as it is written and with its links followed: a link can lead
    into a synced folder."""
    places = [written]
    resolved = Path(os.path.realpath(written))  # a link nobody can follow is one nobody can write through either
    if resolved != written:
        places.append(resolved)
    reasons: list[str] = []
    unread: list[str] = []
    found: list[Path] = []
    for root, why in machine.roots:
        try:
            if any(_same_folder(root, earlier) for earlier in found):
                continue
            if any(_inside(place, root) for place in places):
                found.append(root)
                reasons.append(f"{root}: {why}")
        except OSError as exc:
            unread.append(f"{root} ({exc.strerror or exc})")
    for place in places:
        for part in (place, *place.parents):
            if SERVICE_FOLDER.fullmatch(part.name) and not any(part == earlier for earlier in found):
                found.append(part)
                reasons.append(f"{part}: it has the name of a sync service's folder, which counts as synced here, "
                               "whether or not it syncs today")
    drives = [network_drive(place) for place in places]
    if any(drives):
        reasons.append(f"{written.anchor}: this is a network drive, and the workbench belongs on a local one")
    elif None in drives:
        unread.append(f"what kind of drive {written.anchor} is")
    return reasons, unread


def better_place(machine: Machine | None = None, name: str = "ai-workbench", **options: Any) -> Path | None:
    """A folder in the person's own home folder, if that passes the check itself."""
    machine = machine or this_machine()
    candidate = machine.home / name
    return candidate if check(candidate, machine, **options).safe else None


def explain(verdict: Verdict, better: Path | None) -> str:
    lines = []
    if verdict.reasons:
        lines.append(f"Not a safe place for the workbench: {verdict.folder}")
        lines += [f"  - {reason}" for reason in verdict.reasons]
        lines.append("Use a folder on a local drive that nothing syncs" + (f", such as {better}" if better else "")
                     + f". {GUIDE} says why, and how to move a workbench.")
    else:
        lines.append(f"No synced folder found at {verdict.folder}.")
    lines += [f"Could not read {item}, so this answer is incomplete: ask the owner." for item in verdict.unread]
    return "\n".join(lines)


def refusal(verdict: Verdict, *, confirmed: bool, better: Path | None = None) -> str | None:
    """Why nothing may be written at this place, or None. ``confirmed``: the owner has said that nothing
    syncs the folder, which settles what could not be read, and never what was found."""
    if verdict.reasons:
        return explain(verdict, better)
    if verdict.unread and not confirmed:
        return f"{explain(verdict, None)} If they are sure that nothing syncs it, run this again with {CONFIRM}."
    return None


def main(argv: Sequence[str] | None = None, *, stdout: Any = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description="Check that a folder is a safe home for the workbench.")
    parser.add_argument("folder", nargs="?", type=Path, default=Path("."),
                        help="Folder to check; it need not exist yet. Default: the one you are in.")
    args = parser.parse_args(argv)
    machine = this_machine()
    verdict = check(args.folder, machine)
    print(explain(verdict, better_place(machine) if verdict.reasons else None), file=stdout)
    return verdict.exit_code


if __name__ == "__main__":
    raise SystemExit(main())

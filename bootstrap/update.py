"""Compare a workbench with this version of the kit, and bring over what is safe to bring.

Run it in the workbench's root folder, from a copy of the kit in ``scratch/`` (``UPDATE.md`` is the
whole procedure):

    python scratch/workbench-kit/bootstrap/update.py            # report; changes nothing
    python scratch/workbench-kit/bootstrap/update.py --apply    # write what is safe to write

It reads the workbench's version from ``docs/setup-record.md``, takes that version's files from the
kit's history (its tag, ``v<version>``), and looks at every file the kit changed since:

    add       new in this version
    replace   the workbench still has the old version's exact text, so it takes the new one
    merge     the owner changed the file too, in another place: both changes fit together
    by hand   the owner changed the same lines, has another file there, or has the file in a place
              where a change could not be undone; the reason follows, and nothing is written
    remove    the kit dropped it, and the workbench still has the old version's exact text
    left      the workbench no longer has the file, or the kit dropped one the owner changed
    same      the workbench already has the change

First it proves that this copy of the kit is whole: every file in ``bootstrap/files.json``, unchanged.
A file that failed to unpack would otherwise look like one the kit had dropped, and be deleted here.

Files the setup filled in from the owner's answers (``AGENTS.md``, the doctrine, the README) are
compared with the templates they came from, so the owner's own words stay. ``--apply`` writes add,
replace, merge and remove, and only on a branch with nothing uncommitted, so ``git status`` and
``git diff`` show exactly what it did. It writes nothing while the workbench sits in a synced folder:
moving it out comes first (``docs/where-it-lives.md``). Where it cannot tell, it waits for the owner's
word (``--owner-says-not-synced``).

Exit codes: 0 no file is left to do by hand; 3 at least one is, and each is named; 2 refused, or could
not compare or finish (the message says what was written, if anything). Anything else is a crash, not
an answer. Files are only part of an update: ``CHANGES.md`` says what else each change asks for.
Standard library and git only.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import personalize

KIT = Path(__file__).resolve().parents[1]
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))

from system import location  # noqa: E402 - the kit's own copy, not the workbench's

RECORD = personalize.SETUP_RECORD
FILE_LIST = "bootstrap/files.json"  # every file of a published version with its SHA-256, written by the export
VERSION_IN_RECORD = re.compile(r"\bkit,? version (\d+)\.(\d+)\.(\d+)\b")
ENTRY = re.compile(r"^### ((\d+)\.(\d+)\.(\d+)-\d+): (.+)$")
WRITTEN = ("add", "replace", "merge", "remove")
ORDER = ("by hand", "merge", "replace", "add", "remove", "left", "same")

Version = tuple[int, int, int]


class UpdateError(RuntimeError):
    """The comparison cannot be made, or must not be applied here."""


@dataclass(frozen=True)
class Entry:
    """One numbered change in CHANGES.md."""

    id: str
    version: Version
    title: str
    files: tuple[str, ...]  # as a workbench has them
    kit_only: tuple[str, ...]  # the kit's own, which never reach a workbench


@dataclass
class Row:
    path: str  # in the workbench
    kit_path: str
    state: str
    why: str = ""
    text: str | None = None  # what --apply writes
    entries: list[str] = field(default_factory=list)


def parse_version(text: str) -> Version:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", text.strip())
    if not match:
        raise UpdateError(f"{text!r} is not a version like 0.1.0")
    return (int(match[1]), int(match[2]), int(match[3]))


def show(version: Version) -> str:
    return ".".join(str(part) for part in version)


def workbench_version(workbench: Path) -> Version:
    """The newest kit version the setup record names: the setup's own line, then one line per update."""
    record = workbench / RECORD
    try:
        text = record.read_text(encoding="utf-8")
    except location.NOT_THERE as exc:
        raise UpdateError(f"{record} is missing, so this does not look like a workbench made from the kit. "
                          "If it is one, pass its version: --from 0.1.0") from exc
    found = [(int(a), int(b), int(c)) for a, b, c in VERSION_IN_RECORD.findall(text)]
    if not found:
        raise UpdateError(f"{record} does not name a kit version; pass it: --from 0.1.0")
    return max(found)


def entries(text: str) -> list[Entry]:
    """The numbered changes of CHANGES.md, each with the files it names."""
    out: list[Entry] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        match = ENTRY.match(line)
        if not match:
            continue
        body = []
        for later in lines[i + 1:]:
            if later.startswith(("### ", "## ")):
                break
            body.append(later)
        named = {
            label: tuple(re.findall(r"`([^`]+)`", listed))
            for label, listed in re.findall(r"^- \*\*(Files[^*]*):\*\*(.*?)(?=^- \*\*|\Z)", "\n".join(body), re.S | re.M)
        }
        out.append(Entry(match[1], (int(match[2]), int(match[3]), int(match[4])), match[5].strip(),
                         named.get("Files", ()), named.get("Files in the kit only", ())))
    return out


# --- the two versions of the kit -----------------------------------------------------


def _lf(data: bytes) -> str:
    return data.decode("utf-8").replace("\r\n", "\n")


def files_on_disk(root: Path) -> dict[str, str]:
    """The files of a copy of 0.1.0, which was published without a list of them. A folder or file that
    cannot be read stops everything. One that is not UTF-8 text is not the kit's (a ``.DS_Store``, say),
    and left out; were it a damaged file of the kit, the owner's would go to "by hand", never be lost."""
    def stop(exc: OSError) -> None:
        raise UpdateError(f"cannot read all of {root}: {exc}") from exc

    files = {}
    for folder, dirs, names in os.walk(root, onerror=stop):
        dirs[:] = [name for name in dirs if name not in (".git", "__pycache__", personalize.SCRATCH)]
        for name in names:
            path = Path(folder) / name
            try:
                files[path.relative_to(root).as_posix()] = _lf(path.read_bytes())
            except UnicodeDecodeError:
                continue
    return files


def published_files(root: Path) -> dict[str, str]:
    """The files of a copy of the kit, each proved to be there and as published. Anything else in the
    folder is not the kit's and is left out."""
    try:
        listed = json.loads((root / FILE_LIST).read_text(encoding="utf-8"))
        wanted = {str(rel): str(digest) for rel, digest in listed.items()}
    except (OSError, ValueError, AttributeError) as exc:
        raise UpdateError(f"{root} has no readable {FILE_LIST}, so it is not a whole copy of a published kit "
                          f"({exc}). Get it again") from exc
    files, wrong = {}, []
    for rel, digest in wanted.items():
        try:
            files[rel] = _lf((root / rel).read_bytes())
        except location.NOT_THERE:
            wrong.append(f"{rel} is missing")
        except (OSError, UnicodeDecodeError) as exc:
            wrong.append(f"{rel} cannot be read ({exc})")
        else:
            if hashlib.sha256(files[rel].encode("utf-8")).hexdigest() != digest:
                wrong.append(f"{rel} is not as published")
    if wrong or not wanted:
        raise UpdateError(f"{root} is not a whole copy of the kit: {'; '.join(wrong) or 'its list is empty'}. "
                          "Delete it and get it again")
    return files


def file_in_workbench(path: Path) -> str | None:
    """Its text, or None when it is not there. Raises when it is there and cannot be read as text."""
    try:
        return _lf(path.read_bytes())
    except location.NOT_THERE:
        return None


def tracked_files(workbench: Path) -> dict[str, str] | None:
    """Every file git has in the workbench, with the letter it gives it, or None when the workbench is
    not a repository of its own. H is one whose changes git shows; a file it was told to overlook
    (assume-unchanged, skip-worktree) has another letter, and its changes appear nowhere."""
    if _git_root(workbench) != workbench.resolve():
        return None
    return {item[2:]: item[0] for item in _git_says(workbench, "ls-files", "-v", "-z").split("\0") if item}


def why_not_to_write(workbench: Path, path: str, *, there: bool, tracked: dict[str, str] | None) -> str | None:
    """Why git would not show a change to this file, undo it or pass it on, or None."""
    real = Path(os.path.realpath(workbench / path))
    if real != Path(os.path.realpath(workbench)) / path:
        return f"it is a link here, and leads to {real}"
    if tracked is None:  # not a repository of its own: there is nothing to ask, and --apply refuses
        return None
    if tracked.get(path) == "H":
        return None
    if there or path in tracked:  # git may be told to overlook a file that is not on the disk, too
        return "git does not track its changes here, so this one could not be undone: commit it first"
    asked = _git(workbench, "check-ignore", "-q", "--", path)
    if asked.returncode not in (0, 1):
        raise UpdateError(f"git check-ignore failed: {asked.stderr.decode('utf-8', 'replace').strip()}")
    if asked.returncode == 0:
        return "this workbench's ignore rules leave it out of git, so no other copy would get it"
    return None


def _git(folder: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, env=location.git_environment())
    except OSError as exc:
        raise UpdateError(f"could not run git: {exc}") from exc


def _git_says(folder: Path, *args: str) -> str:
    """What git printed. A git that failed has said nothing, which must not read as an empty answer."""
    done = _git(folder, *args)
    if done.returncode != 0:
        raise UpdateError(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8", "replace").strip()


def _git_root(folder: Path) -> Path | None:
    done = _git(folder, "rev-parse", "--show-toplevel")
    if done.returncode == 0:
        return Path(done.stdout.decode("utf-8").strip()).resolve()
    said = done.stderr.decode("utf-8", "replace").strip()
    if "not a git repository" in said:
        return None
    raise UpdateError(f"git cannot read {folder}: {said}")


def files_at_version(kit: Path, version: Version) -> dict[str, str]:
    tag = f"v{show(version)}"
    how = (f"Get the kit with `git clone <its address>`, which brings every version, or unzip version {show(version)} "
           "next to it and pass that folder: --old-kit <folder>")
    if _git_root(kit) != kit.resolve():  # an unzipped copy inside a repository would answer for that one
        raise UpdateError(f"{kit} has no history of its own, so it cannot show version {show(version)}. {how}")
    done = _git(kit, "archive", "--format=tar", tag)
    if done.returncode != 0:
        raise UpdateError(f"this copy of the kit does not hold {tag} ({done.stderr.decode('utf-8', 'replace').strip()}). {how}")
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
        for member in tar.getmembers():
            if member.isfile():
                files[member.name] = _lf(tar.extractfile(member).read())  # type: ignore[union-attr]
    return files


def require_kit(files: dict[str, str], version: Version, source: str) -> None:
    """The old version's files must be that version's: anything else would make every answer wrong."""
    setup = files.get("bootstrap/personalize.py")
    if setup is None:
        raise UpdateError(f"{source} is not a copy of the kit (no bootstrap/personalize.py at its top)")
    named = re.search(r'^KIT_VERSION = "([\d.]+)"', setup, re.M)  # how 0.1.0 said it, before the VERSION file
    said = files.get("VERSION", named[1] if named else "").strip()
    if said != show(version):
        raise UpdateError(f"{source} is kit version {said or 'unknown'}, not the workbench's {show(version)}")


def workbench_path(kit_path: str) -> str | None:
    """Where a kit file ends up in a workbench, or None for one the setup does not leave there."""
    if kit_path in personalize.KIT_ONLY or kit_path.startswith("bootstrap/"):
        return None
    if kit_path == "LICENSE":
        return personalize.LICENSE_TARGET
    return kit_path.removesuffix(personalize.TEMPLATE_SUFFIX)


# --- comparing -----------------------------------------------------------------------


def three_way(ours: str, old: str, new: str) -> str | None:
    """Both sides' changes in one text, or None when they touch the same lines. git answers with the
    number of collisions, up to 127; anything else is a failure, which is not a collision."""
    with tempfile.TemporaryDirectory() as tmp:
        names = []
        for name, text in (("workbench", ours), ("old", old), ("new", new)):
            path = Path(tmp) / name
            path.write_bytes(text.encode("utf-8"))
            names.append(str(path))
        done = _git(Path(tmp), "merge-file", "-p", "-q", *names)
    if not 0 <= done.returncode <= 127:
        raise UpdateError(f"git merge-file failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8") if done.returncode == 0 else None


def compare_one(ours: str | None, old: str | None, new: str | None) -> tuple[str, str, str | None]:
    """(state, why, text to write) for one file."""
    if old is None:
        if ours is None:
            return "add", "", new
        return ("same", "", None) if ours == new else ("by hand", "the workbench has another file of this name", None)
    if new is None:
        if ours is None:
            return "same", "", None
        return ("remove", "", None) if ours == old else ("left", "the kit dropped it, and yours is changed: keep it or delete it", None)
    if ours is None:
        return "left", "not in this workbench", None
    if ours == new:
        return "same", "", None
    if ours == old:
        return "replace", "", new
    merged = three_way(ours, old, new)
    if merged is None:
        return "by hand", "changed in the same place here and in the kit", None
    if merged == ours:
        return "same", "", None
    strays = set(personalize.PLACEHOLDER_RE.findall(merged)) - set(personalize.PLACEHOLDER_RE.findall(ours))
    if strays:  # the new template asks for an answer this workbench has not given
        return "by hand", f"the new text needs {', '.join(sorted(strays))} filled in", None
    return "merge", "", merged


def compare(workbench: Path, old: dict[str, str], new: dict[str, str], changes: list[Entry]) -> list[Row]:
    rows = []
    tracked = tracked_files(workbench)
    for kit_path in sorted(set(old) | set(new)):
        path = workbench_path(kit_path)
        if path is None or old.get(kit_path) == new.get(kit_path):
            continue
        try:
            ours = file_in_workbench(workbench / path)
        except UnicodeDecodeError:
            state, why, text = "by hand", "it is not UTF-8 text here, so it cannot be compared: save it as UTF-8 first", None
        except OSError as exc:
            state, why, text = "by hand", f"it is there and cannot be read ({exc.strerror or exc})", None
        else:
            state, why, text = compare_one(ours, old.get(kit_path), new.get(kit_path))
            refused = state in WRITTEN and why_not_to_write(workbench, path, there=ours is not None, tracked=tracked)
            if refused:
                state, why, text = "by hand", refused, None
        rows.append(Row(path, kit_path, state, why, text, [e.id for e in changes if path in e.files]))
    unlisted = [row.kit_path for row in rows if not row.entries]
    if unlisted:
        raise UpdateError("CHANGES.md names every file that changed between two versions, and not these, which differ "
                          f"here: {', '.join(unlisted)}. The copy of the old version is probably incomplete; delete "
                          "it and get it again")
    return sorted(rows, key=lambda row: (ORDER.index(row.state), row.path))


# --- applying ------------------------------------------------------------------------


def require_a_clean_branch(workbench: Path) -> None:
    if _git_root(workbench) != workbench.resolve():
        raise UpdateError(f"{workbench} is not the root folder of a git repository")
    if _git_says(workbench, "status", "--porcelain", "--untracked-files=no"):
        raise UpdateError("the workbench has uncommitted changes; commit them first, so this update can be seen and undone by itself")
    branch = _git_says(workbench, "branch", "--show-current")
    if branch in ("main", "master", ""):
        raise UpdateError(f"the workbench is on {branch or 'no branch'}; make a branch for the update first")


def apply(workbench: Path, rows: list[Row]) -> list[str]:
    written = []
    for row in rows:
        if row.state not in WRITTEN:
            continue
        target = workbench / row.path
        try:
            if row.state == "remove":
                target.unlink()
            else:
                assert row.text is not None
                windows = row.state != "add" and b"\r\n" in target.read_bytes()
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(row.text.replace("\n", "\r\n" if windows else "\n").encode("utf-8"))
        except OSError as exc:
            raise UpdateError(
                f"stopped at {row.path}: {exc}. Already written: {', '.join(written) or 'nothing'}. Fix the cause, "
                "undo what was written with git, and run it again"
            ) from exc
        written.append(row.path)
    return written


# --- the report ----------------------------------------------------------------------


def how_to_see(row: Row, *, have: Version, kit: Path, old_kit: Path | None) -> str:
    """The command that shows what the kit changed in a file, with the kit's history or without it."""
    if old_kit is None:
        return f'git -C "{kit}" diff v{show(have)} HEAD -- {row.kit_path}'
    before = old_kit / row.kit_path
    return f'git diff --no-index "{before if os.path.lexists(before) else "/dev/null"}" "{kit / row.kit_path}"'


def report(rows: list[Row], changes: list[Entry], *, have: Version, kit_version: Version, kit: Path,
           old_kit: Path | None, applied: bool, place: location.Verdict) -> str:
    out = [f"This workbench has kit version {show(have)}; this is version {show(kit_version)}.", ""]
    if place.reasons:
        out += ["MOVE THE WORKBENCH FIRST, before any other step of the update:", location.explain(place, None),
                f"(That guide is {kit / location.GUIDE}.)", ""]
    elif place.unread and not applied:
        out += ["ASK THE OWNER FIRST whether anything syncs this folder:", location.explain(place, None), ""]
    out.append(f"What changed since (read each one in {kit / 'CHANGES.md'}):")
    out += [f"  {entry.id}  {entry.title}" for entry in changes]
    out += ["", ("Files, with what was done and the changes they belong to:" if applied
                 else "Files, with what would be done and the changes they belong to:")]
    for row in rows:
        out.append(f"  {row.state:<8} {row.path}  ({', '.join(row.entries)})" + (f": {row.why}" if row.why else ""))
    by_hand = [row for row in rows if row.state == "by hand"]
    if by_hand:
        out += ["", "To do by hand. What the kit changed in each:"]
        out += [f"  {how_to_see(row, have=have, kit=kit, old_kit=old_kit)}" for row in by_hand]
    out.append("")
    if applied:
        out.append("Next: read `git diff`, then do what each change asks for beyond its files, and record the update "
                   f"in {RECORD} (UPDATE.md, steps 5 to 7).")
    else:
        out.append("Nothing was changed. --apply writes every row except \"by hand\", \"left\" and \"same\".")
    return "\n".join(out)


def main(argv: Sequence[str] | None = None, *, kit: Path = KIT, stdout: Any = sys.stdout, stderr: Any = sys.stderr) -> int:
    parser = argparse.ArgumentParser(description="Compare a workbench with this version of the kit.")
    parser.add_argument("--workbench", type=Path, default=Path("."), help="The workbench's root folder. Default: here.")
    parser.add_argument("--apply", action="store_true", help="Write what is safe to write.")
    parser.add_argument(location.CONFIRM, dest="confirmed", action="store_true",
                        help="With --apply, when the folder could not be checked: the owner is sure nothing syncs it.")
    parser.add_argument("--from", dest="have", help="The workbench's kit version, when its setup record does not say.")
    parser.add_argument("--old-kit", type=Path, help="A folder with the old version of the kit, when this copy has no history.")
    args = parser.parse_args(argv)
    workbench = args.workbench.resolve()
    reconfigure = getattr(stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8", errors="replace")  # a title can hold what an old Windows code page lacks
    try:
        if (workbench / "BOOTSTRAP.md").exists() and not (workbench / RECORD).exists():
            raise UpdateError(f"{workbench} is the kit itself, not a workbench; run this in the workbench's root folder")
        kit_version = parse_version((kit / "VERSION").read_text(encoding="utf-8"))
        have = parse_version(args.have) if args.have else workbench_version(workbench)
        if have == kit_version:
            print(f"This workbench already has kit version {show(have)}. Nothing to update.", file=stdout)
            return 0
        if have > kit_version:
            raise UpdateError(f"the workbench has kit version {show(have)}, newer than this copy ({show(kit_version)}); get the newest kit")
        old_kit = args.old_kit.resolve() if args.old_kit else None
        new = published_files(kit)
        if old_kit is None:
            old = files_at_version(kit, have)
        else:  # 0.1.0 was published without a list of its files
            old = published_files(old_kit) if os.path.lexists(old_kit / FILE_LIST) else files_on_disk(old_kit)
        require_kit(old, have, str(args.old_kit or f"v{show(have)}"))
        changes = [e for e in entries((kit / "CHANGES.md").read_text(encoding="utf-8")) if have < e.version <= kit_version]
        rows = compare(workbench, old, new, changes)
        place = location.check(workbench)
        if args.apply:
            refused = location.refusal(place, confirmed=args.confirmed)
            if refused:
                raise UpdateError(f"nothing was written. {refused} (The guide is {kit / location.GUIDE}.)")
            require_a_clean_branch(workbench)
            apply(workbench, rows)
    except (UpdateError, OSError, UnicodeDecodeError) as exc:
        print(f"update.py: {exc}", file=stderr)
        return 2
    print(report(rows, changes, have=have, kit_version=kit_version, kit=kit, old_kit=old_kit, applied=args.apply,
                 place=place), file=stdout)
    return 3 if any(row.state == "by hand" for row in rows) else 0  # not 1, which is what a crash returns


if __name__ == "__main__":
    raise SystemExit(main())

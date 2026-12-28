"""Marks collector: a lesson earns its standing from those who used it.

``system/ask.py lessons mark`` records one session's observation that a lesson held or
failed. That mark changes a knowledge file only when backed by proof outside the model:

- a pull request (``--pr``) that landed on ``main``, where the lesson was already on file
  before that merge and the pull request itself did not teach the lesson;
- a merged/landed commit on ``main`` (``--commit``, for local-only workbenches without PRs)
  meeting the same before/not-taught checks;
- the owner's own words (``--owner``), verified against what the owner typed in that
  session when a transcript is available.

The owner's word, or one confirming pull request/commit, promotes a lesson to
``validated-once``; two confirming pull requests/commits promote it to
``validated-repeatedly``. One failure outranks all holds, and any landed PR/commit can show
it: the lesson reads ``failed`` until a new lesson states what is true instead. A mark
naming only ``--test`` stays in the local log (shown by ``ask.py lessons find``).

Each promotion/failure flows as a standard envelope through the curator and absorber.
Original lesson text is preserved verbatim; ``failures.md`` receives a dated note rather
than an in-place rewrite.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from system import envelope as env
    from system import location
    from system.absorb import writer
    from system.brain import lessons as store
    from system.brain import log, said
    from system.reflect import from_manual
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system import envelope as env
    from system import location
    from system.absorb import writer
    from system.brain import lessons as store
    from system.brain import log, said
    from system.reflect import from_manual

COLLECTOR = "system/reflect/from_marks.py"
ONCE, REPEATEDLY = "validated-once", "validated-repeatedly"
OWNER_WORD = "Owner's word"
LONGEST = 300  # characters of a mark's note written into a lesson file

_PR = r"[\w.-]*#\d+"
_COMMIT = r"[0-9a-f]{7,40}"
_MERGED = re.compile(r"^Merge pull request #(\d+) |\(#(\d+)\)$")
_IN_HEADING = re.compile(rf"(, |\()(?:unverified|{ONCE}|{REPEATEDLY})\)$")
_NOT_YET = re.compile(
    r" ?\*\*Not yet validated\*\* — "
    r"(?:promote with a live-test/evidence citation once confirmed|do not treat as a reference until curated)\."
)
_OUTCOME = re.compile(
    r"^(\*\*Outcome:\*\* )unverified — (?:captured|auto-harvested) from [\w -]+; confirm (?:the root cause )?and promote "
    r"\(or supersede\) before relying on it\.$"
)
_CONFIDENCE = re.compile(r"^((?:- )?\*\*Confidence:\*\* )(.*)$")
_CITATION = rf"\b(Held|Failed) (?:in ({_PR}|commit {_COMMIT})|by ({re.escape(OWNER_WORD)})) \(20\d\d-\d\d-\d\d\): "
_CITED = re.compile(_CITATION)
_OURS = re.compile(rf"^(?:{ONCE}|{REPEATEDLY})\. (?={_CITATION})")
_BEFORE = " Filed as "
_CHANGE = re.compile(rf"_lesson-([0-9a-f]{{{store.ID_LENGTH}}})-is-")


class Waits(Exception):
    """This mark changes nothing yet; the message explains why."""


class NotOnMain(Waits):
    """Its pull request or commit is not on main yet."""


@dataclass(frozen=True)
class Proof:
    outcome: str
    source: str  # PR ref, "commit <short>", or OWNER_WORD
    day: str
    cited: str
    canonical: str = ""

    @property
    def identity(self) -> str:
        return (self.canonical or self.source).casefold()


def _git(folder: Path, *arguments: str) -> str | None:
    command = ["git", "-C", str(folder), *arguments]
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=location.git_environment(),
        )
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def _sibling_paths(repo_root: Path) -> dict[str, Path]:
    reg = repo_root / "system" / "reflect" / "sibling_repos.json"
    if not reg.is_file():
        return {}
    try:
        data = json.loads(reg.read_text(encoding="utf-8"))
        out: dict[str, Path] = {}
        for entry in (data.get("repos") or []) if isinstance(data, dict) else []:
            if isinstance(entry, dict) and entry.get("name") and entry.get("path"):
                p = Path(str(entry["path"]))
                out[str(entry["name"])] = p if p.is_absolute() else (repo_root / p).resolve()
        return out
    except (OSError, ValueError):
        return {}


class History:
    """What reached ``main`` and when, across this repository and configured sibling repos."""

    def __init__(self, repo_root: Path) -> None:
        common = _git(repo_root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        self.hub = Path(common.strip()).parent if common else repo_root.resolve()
        self.hub_name = store.hub_name(self.hub)
        self.siblings = _sibling_paths(self.hub)
        self.merges: dict[str, dict[str, tuple[str, str, str]] | None] = {}
        self.commits: dict[str, tuple[str, str, str] | None] = {}
        self.messages: dict[str, str] = {}
        self.on_file: dict[tuple[str, str], set[str]] = {}

    def _folder(self, repo: str) -> Path:
        if not repo:
            return self.hub
        return self.siblings.get(repo, self.hub.parent / repo)

    def _main_ref(self, folder: Path) -> str | None:
        for ref in ("origin/main", "main"):
            if _git(folder, "rev-parse", "--verify", "--quiet", ref) is not None:
                return ref
        return None

    def merge(self, pr: str) -> tuple[str, str, str]:
        repo, number = pr.split("#", 1)
        if repo not in self.merges:
            folder = self._folder(repo)
            ref = self._main_ref(folder)
            commits = _git(folder, "log", ref, "--format=%H %ct %cs %s") if ref else None
            self.merges[repo] = None if commits is None else self._merges(commits)
        merges = self.merges[repo]
        if merges is None:
            raise Waits(f"no main branch of {repo or self.hub_name} to check")
        if number not in merges:
            raise NotOnMain(f"{pr} is not on {repo or self.hub_name}'s main as last fetched")
        return merges[number]

    def commit_on_main(self, sha_prefix: str) -> tuple[str, str, str]:
        key = sha_prefix.lower()
        if key not in self.commits:
            ref = self._main_ref(self.hub)
            if not ref:
                self.commits[key] = None
            else:
                full = _git(self.hub, "rev-parse", "--verify", "--quiet", f"{key}^{{commit}}")
                if not full:
                    self.commits[key] = None
                else:
                    full_sha = full.strip()
                    anc = subprocess.run(
                        ["git", "-C", str(self.hub), "merge-base", "--is-ancestor", full_sha, ref],
                        capture_output=True,
                        env=location.git_environment(),
                    )
                    if anc.returncode != 0:
                        self.commits[key] = None
                    else:
                        info = _git(self.hub, "show", "-s", "--format=%H %ct %cs", full_sha)
                        parts = (info or "").strip().split()
                        self.commits[key] = (parts[0], parts[1], parts[2]) if len(parts) == 3 else None
        found = self.commits[key]
        if found is None:
            raise NotOnMain(f"commit {sha_prefix} is not on main")
        return found

    @staticmethod
    def _merges(commits: str) -> dict[str, tuple[str, str, str]]:
        found = {}
        for line in commits.splitlines():
            commit, time, day, subject = (line.split(" ", 3) + [""] * 3)[:4]
            merged = _MERGED.search(subject)
            if merged:
                found[merged.group(1) or merged.group(2)] = (commit, time, day)
        return found

    def taught(self, lesson: store.Lesson, source: str) -> bool:
        if source not in self.messages:
            if source.startswith("commit "):
                sha = self.commit_on_main(source.split(" ", 1)[1])[0]
                messages = _git(self.hub, "show", "-s", "--format=%B", sha)
            else:
                sha = self.merge(source)[0]
                messages = _git(self._folder(source.split("#", 1)[0]), "log", "--format=%B", f"{sha}^1..{sha}")
            self.messages[source] = said.plain(messages or "")
        return said.plain(lesson.text) in self.messages[source]

    def had(self, lesson: store.Lesson, source: str) -> bool:
        ref = self._main_ref(self.hub)
        if not ref:
            return False
        if source.startswith("commit "):
            sha, time, _ = self.commit_on_main(source.split(" ", 1)[1])
            is_local = True
        else:
            sha, time, _ = self.merge(source)
            is_local = source.startswith("#")
        own_line = _git(self.hub, "rev-list", "-1", "--first-parent", f"--before=@{time} +0000", ref)
        states = [(own_line or "").strip(), *([f"{sha}^"] if is_local else [])]
        return all(lesson.id in self._on_file(state, lesson.path) for state in states)

    def canonical(self, source: str) -> str:
        """Resolve a PR ref or commit prefix to a canonical evidence identity."""
        if source.casefold() == OWNER_WORD.casefold():
            return OWNER_WORD.casefold()
        if source.lower().startswith("commit "):
            raw_sha = source.split(" ", 1)[1]
            full_sha, _, _ = self.commit_on_main(raw_sha)
            return f"commit:{self.hub_name.casefold()}:{full_sha.lower()}"
        if "#" in source:
            repo = source.split("#", 1)[0] or self.hub_name
            full_sha, _, _ = self.merge(source)
            return f"commit:{repo.casefold()}:{full_sha.lower()}"
        return source.casefold()

    def try_canonical(self, source: str) -> str:
        try:
            return self.canonical(source)
        except Waits:
            return source.casefold()

    def _on_file(self, commit: str, path: str) -> set[str]:
        if (commit, path) not in self.on_file:
            text = _git(self.hub, "show", f"{commit}:{path}") if commit else None
            self.on_file[commit, path] = {
                one.id for one in store.read_file(path, text or "", {}, hub=self.hub_name)
            }
        return self.on_file[commit, path]


def _line(text: Any) -> str:
    words = " ".join(str(text or "").encode("utf-8", "replace").decode("utf-8").split())
    return re.sub(r"(\(20\d\d-\d\d-\d\d\)):", r"\1", words).replace(_BEFORE, _BEFORE.lower())


def too_long(text: Any) -> int:
    length = len(_line(text))
    return length if length > LONGEST else 0


def _sentence(text: Any) -> str:
    words = _line(text)
    if len(words) > LONGEST:
        words = words[:LONGEST].rsplit(" ", 1)[0].rstrip(" .,;:") + " ..."
    return words if not words or words[-1] in ".!?" else f"{words}."


def _outside_code(lines: Sequence[str]) -> list[int]:
    found, fenced = [], False
    for n, line in enumerate(lines):
        if store._FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            found.append(n)
    return found


def _rests_on(lesson: store.Lesson) -> tuple[set[tuple[str, str]], int]:
    cited, by_hand = set(), 0
    for text in (lesson.body, lesson.notes):
        lines = text.split("\n")
        for field in filter(None, (store._FIELD.match(lines[n]) for n in _outside_code(lines))):
            name, value = field.groups()
            if name not in ("Confidence", "Outcome"):
                continue
            if text is lesson.notes and name == "Confidence" and not store._standing({name: value}):
                cited, by_hand = set(), 0
            cited |= {(verb.lower(), (ref or owner).casefold()) for verb, ref, owner in _CITED.findall(value)}
            said_by_hand = store._CHECKED.match(value.partition(_BEFORE)[2] if _OURS.match(value) else value)
            if said_by_hand:
                by_hand = max(by_hand, 1 if said_by_hand.group(1).lower() == "once" else 2)
    return cited, by_hand


def sources(mark: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if mark.get("owner") and mark.get("heard"):
        out.append(OWNER_WORD)
    pr = str(mark.get("pr") or "")
    if re.fullmatch(_PR, pr):
        out.append(pr)
    commit = str(mark.get("commit") or "").lower()
    if re.fullmatch(_COMMIT, commit):
        out.append(f"commit {commit[:8]}")
    return out


def _parse_iso_timestamp(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp including trailing ``Z`` on Python 3.10+."""
    text = str(raw).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def weigh(mark: dict[str, Any], source: str, lesson: store.Lesson, history: History) -> Proof:
    outcome, note = mark["outcome"], _sentence(mark.get("note"))
    verb = outcome.capitalize()
    if not note:
        raise Waits("does not say what showed it")
    if source == OWNER_WORD:
        day = _parse_iso_timestamp(mark["at"]).astimezone().date().isoformat()
        return Proof(
            outcome,
            source,
            day,
            f'{verb} by {OWNER_WORD} ({day}): "{_line(mark["owner"])}" {note}',
            canonical=OWNER_WORD.casefold(),
        )
    if source.startswith("commit "):
        raw_sha = source.split(" ", 1)[1]
        full_sha, _, day = history.commit_on_main(raw_sha)
        ref_check = raw_sha
        canon = f"commit:{history.hub_name.casefold()}:{full_sha.lower()}"
    else:
        full_sha, _, day = history.merge(source)
        ref_check = source
        repo = source.split("#", 1)[0] or history.hub_name
        canon = f"commit:{repo.casefold()}:{full_sha.lower()}"
    if outcome == "held":
        if lesson.names(ref_check) or (lesson.pr and history.try_canonical(lesson.pr) == canon):
            raise Waits(f"the lesson already cites {source}, as what taught it or as its evidence")
        if history.taught(lesson, source):
            raise Waits(f"{source} taught the lesson")
        if not history.had(lesson, source):
            raise Waits(f"the lesson was not on file yet when {source} reached main")
    test = _sentence(mark.get("test"))
    return Proof(
        outcome,
        source,
        day,
        f"{verb} in {source} ({day}): {note}{f' Test: {test}' if test else ''}",
        canonical=canon,
    )


def standing_after(now: str | None, by_hand: int, cited: set[tuple[str, str]], proofs: Sequence[Proof]) -> str:
    if now == store.FAILED or any(proof.outcome == "failed" for proof in proofs):
        return store.FAILED
    held = {source for outcome, source in cited if outcome == "held"} | {proof.identity for proof in proofs}
    return REPEATEDLY if by_hand + len(held - {OWNER_WORD.casefold()}) > 1 else ONCE


def restated(section: str, standing: str, cited: str) -> str:
    heading, *lines = section.split("\n")
    prose = _outside_code(lines)
    at = [n for n in prose if _CONFIDENCE.match(lines[n])]
    if len(at) != 1:
        raise Waits("its entry has no Confidence line of its own to change")
    for n in prose:
        lines[n] = _OUTCOME.sub(r"\g<1>see Confidence.", _NOT_YET.sub("", lines[n]))
    name, was = _CONFIDENCE.match(lines[at[0]]).groups()
    before = f" {_OURS.sub('', was)}" if _OURS.match(was) else f"{_BEFORE}{was}"
    lines[at[0]] = f"{name}{standing}. {cited}{before}".rstrip()
    return "\n".join([_IN_HEADING.sub(rf"\g<1>{standing})", heading), *lines])


def edit(lesson: store.Lesson, standing: str, proofs: Sequence[Proof], text: str) -> tuple[str, str]:
    ordered = sorted(proofs, key=lambda proof: (proof.outcome != "failed", proof.day))
    cited = " ".join(proof.cited for proof in ordered)
    file = lesson.path.rsplit("/", 1)[-1]
    if file == "SKILL.md":
        raise Waits("a SKILL.md is changed by pull request")
    if file == "failures.md":
        day = max(proof.day for proof in proofs)
        verb = "Failed" if standing == store.FAILED else "Held"
        about = f"{lesson.id}, the entry of {lesson.filed}" if lesson.filed else lesson.id
        heading = f"### {day} — {verb}: {lesson.title}"
        return "append", f"{heading}\n\n**About:** {about}.\n**Confidence:** {standing}. {cited}"
    start = len("".join(text.splitlines(keepends=True)[: lesson.line - 1]))
    found = text.find(lesson.body, start)
    old = text[start : found + len(lesson.body)]
    new = restated(old, standing, cited)
    blocks = ["\n".join(f"    {line}" for line in part.split("\n")) for part in (old, new)]
    content = f"Replace:\n\n{blocks[0]}\n\nwith:\n\n{blocks[1]}"
    if found < 0 or writer._parse_replace_blocks(content) != [(old, new)]:
        raise Waits("the absorber could not make this edit word for word")
    return "supersede", content


def build_envelope(lesson: store.Lesson, standing: str, operation: str, content: str, evidence: str) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "source": from_manual.SOURCE,
        "source_context": {
            "collector": COLLECTOR,
            "captured_at": env.utc_now_iso(),
            "lesson": lesson.id,
            "standing": standing,
        },
        "proposed_lesson": {
            "claim": f"Lesson {lesson.id} is {standing}",
            "evidence": evidence,
            "scope": lesson.scope,
            "type": lesson.kind,
            "confidence": "medium" if standing == ONCE else "high",
        },
        "proposed_destination": lesson.path,
        "proposed_edit": {"operation": operation, "content": content},
    }


def _rewrites(file: Path, path: str) -> bool:
    try:
        envelope = json.loads(file.read_text(encoding="utf-8"))
        return envelope["proposed_destination"] == path and envelope["proposed_edit"]["operation"] != "append"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _goes_first(lesson: store.Lesson, repo_root: Path) -> str | None:
    for queue in ("pending", "accepted", "needs-review"):
        qdir = env.proposed_dir(repo_root, queue)
        if not qdir.is_dir():
            continue
        for file in qdir.glob("*.json"):
            change_to = _CHANGE.search(file.name)
            if change_to and change_to.group(1) == lesson.id:
                return f"an earlier change to the lesson waits in system/proposed/{queue}/"
            if not change_to and queue != "needs-review" and _rewrites(file, lesson.path):
                return f"another edit of {lesson.path} goes first: run the loop again after it"
    return None


def change(
    lesson: store.Lesson, marks: Sequence[dict[str, Any]], history: History, repo_root: Path
) -> tuple[dict[str, Any] | None, list[Waits]]:
    cited_raw, by_hand = _rests_on(lesson)
    cited = {(outcome, history.try_canonical(src)) for outcome, src in cited_raw}
    counted, proofs, waits = set(cited), [], []
    for mark in marks:
        if not sources(mark):
            waits.append(Waits("names no pull request or commit, and no verified owner words"))
        for source in sources(mark):
            if (mark["outcome"], source.casefold()) in counted:
                continue
            try:
                proof = weigh(mark, source, lesson, history)
            except Waits as exc:
                waits.append(exc)
                continue
            if (mark["outcome"], proof.identity) in counted:
                continue
            proofs.append(proof)
            counted.add((mark["outcome"], proof.identity))
    standing = standing_after(lesson.checked, by_hand, cited, proofs)
    if not proofs or standing == lesson.checked != ONCE:
        return None, waits
    try:
        text = (repo_root / lesson.path).read_text(encoding="utf-8")
        operation, content = edit(lesson, standing, proofs, text)
        first = _goes_first(lesson, repo_root)
        if first:
            raise Waits(first)
    except Waits as exc:
        return None, [*waits, exc]
    evidence = " ".join(proof.cited for proof in proofs)
    return env.validate_envelope(build_envelope(lesson, standing, operation, content, evidence), repo_root=repo_root), waits


def outlook(lesson: store.Lesson, mark: dict[str, Any], repo_root: Path) -> str:
    if lesson.checked == store.FAILED or (lesson.checked == REPEATEDLY and mark["outcome"] == "held"):
        return f"The lesson reads {lesson.checked} already, so this changes nothing in its file."
    envelope, waits = change(lesson, [mark], History(repo_root), repo_root)
    if envelope:
        return "The next harvest writes it into the lesson's file."
    until = [why for why in waits if isinstance(why, NotOnMain)]
    if until:
        try:
            edit(lesson, ONCE, [Proof("held", OWNER_WORD, "2000-01-01", "")], (repo_root / lesson.path).read_text(encoding="utf-8"))
        except Waits as exc:
            waits.append(exc)
    in_the_way = "; ".join(str(why) for why in waits if why not in until)
    if in_the_way:
        return f"It changes nothing in the lesson's file: {in_the_way}."
    if until:
        ref = mark.get("pr") or f"commit {mark.get('commit')}"
        return f"The first harvest after {ref} is on main writes it into the lesson's file."
    return "The lesson's file counts that already, so this changes nothing there."


def harvest(*, repo_root: Path, dry_run: bool = False) -> dict[str, Any]:
    if log.folder(repo_root) is None:
        return {"skipped": "no log of marks here"}
    branch = (_git(repo_root, "symbolic-ref", "--short", "HEAD") or "").strip()
    if branch and branch != "main" and not dry_run:
        return {"skipped": f"lessons change standing only on main, and this is {branch}"}
    marks, unread = log.marks(repo_root=repo_root)
    if not marks and not unread:
        return {"changed": [], "waiting": {}, "unreadable_marks": 0, "dry_run": dry_run}
    lessons = {lesson.id: lesson for lesson in store.load(repo_root)} if marks else {}
    history = History(repo_root)
    changed: list[dict[str, str]] = []
    waiting: dict[str, list[str]] = {}
    for lesson_id, given in marks.items():
        lesson, envelope, waits = lessons.get(lesson_id), None, [Waits("no lesson has this id now: its words changed")]
        if lesson:
            envelope, waits = change(lesson, given, history, repo_root)
        for why in dict.fromkeys(map(str, waits)):
            waiting.setdefault(why, []).append(lesson_id)
        if envelope:
            if not dry_run:
                filename = from_manual.envelope_filename(envelope)
                env.write_envelope_file(envelope, repo_root=repo_root, queue="pending", filename=filename)
            changed.append(
                {
                    "lesson": lesson.id,
                    "file": lesson.path,
                    "was": lesson.checked or "unverified",
                    "now": envelope["source_context"]["standing"],
                    "why": envelope["proposed_lesson"]["evidence"],
                    "says": lesson.text[:160],
                }
            )
    return {"changed": changed, "waiting": waiting, "unreadable_marks": unread, "dry_run": dry_run}


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="say what would change, on any branch, and write nothing")
    return parser


def main(argv: Sequence[str] | None = None, *, repo_root: Path | None = None, stdout: Any = None) -> int:
    stdout = stdout or sys.stdout
    env.utf8_output(stdout)
    args = make_parser().parse_args(argv)
    found = harvest(repo_root=repo_root or Path(__file__).resolve().parents[2], dry_run=args.dry_run)
    print(json.dumps(found, indent=2, ensure_ascii=False), file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

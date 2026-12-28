"""The work itself, read from Markdown documents outside ``knowledge/``.

Plans, statuses, decisions, failures, open points, and evidence have no rigid schema, so
each document is split at its headings into searchable passages keeping file, line range,
heading trail, date, and inferred section kind (``status``, ``open``, ``decision``,
``failure``). Works on both git checkouts and plain directories (degrading gracefully when
a fresh workbench has no commits yet). Nothing is written here.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import tarfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from system import location

LENGTH = 1200  # characters per passage; blocks are not split below 1.5x LENGTH
KINDS = ("decision", "failure", "open", "status")
_ELSEWHERE = ("knowledge/", "docs/templates/", "scratch/", ".worktrees/", ".git/")

_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ROW = re.compile(r"^\s*\|")
_RULE = re.compile(r"^\s*\|[\s:|-]+\|?\s*$")
_ITEM = re.compile(r"^\s{0,3}(?:[-*+]|\d+[.)])\s")
_SENTENCE = re.compile(r"(?<=[.;:!?])\s+(?=[A-Z`*(\"'])")
_DAY = re.compile(r"(?<!\d)(20\d\d)(-?)(\d\d)\2(\d\d)(?!\d)")

_OPEN = re.compile(
    r"\b(?:open (?:questions?|decisions?|items?|points?|tasks?|risks?|findings?|issues?)|still open|what is open|what'?s open"
    r"|next steps?|waiting (?:on|for)|waits (?:on|for)|what is left|what'?s left|remaining|owed|to ?do|backlog"
    r"|not (?:yet|done|started|built)|future considerations|(?:questions?|decisions?) for (?:the )?owner"
    r"|asked when reached)\b"
    r"|^(?:[\d.]+\s+)?(?:the next\b|(?:open|left|next|todo)(?:\s*[,:(]|$))",
    re.IGNORECASE,
)
_DECIDED = re.compile(
    r"\b(?:decisions?|decided (?:by|in|on|the)|(?:is|was) decided|resolved|ruled out|rejected|alternatives considered)\b|^decided\b",
    re.IGNORECASE,
)
STATUS = re.compile(
    r"\b(?:status|current (?:state|phase)|current live|where (?:it|this|each|we|things)\b.*\bstands?)\b",
    re.IGNORECASE,
)
_UNTICKED = re.compile(r"^\s*[-*] \[ \] ", re.MULTILINE)
STATUS_LINE = re.compile(
    r"^[\s>*_-]{0,6}(?:Status|STATUS|Current (?:status|state|phase)|Last updated)\b"
    r"(?:[\s*_]{0,3}[:.]|\*\*|[^\n|:\"]{0,30}?20\d\d-\d\d-\d\d[^\n|]{0,100}?(?::|\*\*|\.))",
    re.MULTILINE,
)
_RIGHT_AFTER = re.compile(r"[\s*_:(]*20\d\d-\d\d-\d\d")


@dataclass(frozen=True)
class Passage:
    area: str  # project, tool, or program name, else top-level folder or "root"
    path: str
    line: int
    last: int
    headings: tuple[str, ...]
    text: str
    kind: str | None  # one of KINDS, or None
    day: str | None
    part: int = 0

    @property
    def heading(self) -> str:
        return self.headings[-1] if self.headings else self.path.rsplit("/", 1)[-1]

    @property
    def place(self) -> str:
        return f"{self.path}:{self.line}"


def area_of(path: str) -> str:
    parts = path.split("/")
    if len(parts) > 2 and parts[0] in ("projects", "tools", "programs"):
        return parts[1]
    return parts[0] if len(parts) > 1 else "root"


def is_record(path: str) -> bool:
    return path.endswith(".md") and not path.startswith(_ELSEWHERE)


def _days(text: str) -> list[tuple[int, str]]:
    days = []
    for found in _DAY.finditer(text):
        year, _, month, day = found.groups()
        try:
            days.append((found.start(), date(int(year), int(month), int(day)).isoformat()))
        except ValueError:
            continue
    return days


def day_in(text: str) -> str | None:
    days = _days(text.lstrip("#*_ "))
    if not days:
        return None
    return days[0][1] if days[0][0] == 0 else days[-1][1]


def day_said(text: str) -> str | None:
    for said in STATUS_LINE.finditer(text):
        after = _RIGHT_AFTER.match(text, said.end())
        days = _days(said.group()) or _days(after.group() if after else "")
        if days:
            return days[0][1]
    return None


def kind_of(path: str, headings: tuple[str, ...], text: str) -> str | None:
    name, own = path.rsplit("/", 1)[-1], headings[-1] if headings else ""
    if name.startswith("failures"):
        return "failure"
    if "/decisions/" in path and name.lower() == "readme.md":
        return None
    if _OPEN.search(own) or _UNTICKED.search(text):
        return "open"
    if "/decisions/" in path or _DECIDED.search(own):
        return "decision"
    if STATUS.search(own) or STATUS_LINE.search(text):
        return "status"
    return "open" if any(_OPEN.search(above) for above in headings[1:-1]) else None


def _code(lines: Iterable[str]) -> Iterator[bool]:
    opened = ""
    for line in lines:
        fence = _FENCE.match(line)
        yield bool(opened or fence)
        if not opened:
            opened = fence.group(1) if fence else ""
        elif fence and fence.group(1).startswith(opened) and not fence.group(2).strip():
            opened = ""


def _blocks(lines: list[str]) -> Iterator[tuple[int, list[str]]]:
    block: list[str] = []
    start = 0
    for n, (line, code) in enumerate(zip(lines, _code(lines))):
        if block and not code and (not line.strip() or _ROW.match(line) or _ITEM.match(line)):
            yield start, block
            block = []
        if line.strip() or code:
            if not block:
                start = n
            block.append(line)
    if block:
        yield start, block


def _pieces(block: str) -> Iterator[str]:
    if len(block) <= LENGTH * 3 // 2:
        yield block
        return
    piece = ""
    for sentence in _SENTENCE.split(block):
        if piece and len(piece) + len(sentence) > LENGTH:
            yield piece
            piece = ""
        piece = f"{piece} {sentence}" if piece else sentence
    yield piece


def cut(lines: list[str]) -> Iterator[tuple[int, int, str]]:
    passage: list[str] = []
    size, start, end, header = 0, 0, 0, ""
    for n, block in _blocks(lines):
        row = bool(_ROW.match(block[0]))
        if row and _RULE.match(block[0]):
            continue
        if not row:
            header = ""
        elif not header:
            header = block[0].strip()
        for piece in _pieces("\n".join(block).strip()):
            if passage and size + len(piece) > LENGTH:
                yield start, end, "\n".join(passage)
                passage, size = [], 0
            if not passage:
                start = n
                if row and piece != header:
                    passage, size = [header], len(header)
            passage.append(piece)
            size, end = size + len(piece), n + len(block) - 1
    if passage:
        yield start, end, "\n".join(passage)


def read(path: str, text: str) -> list[Passage]:
    """Split one Markdown document into indexed passages."""
    text = _COMMENT.sub(lambda gone: "\n" * gone.group().count("\n"), text.replace("\r\n", "\n"))
    every = text.split("\n")
    sections: list[tuple[int, tuple[str, ...], list[str]]] = [(1, (), [])]
    trail: list[tuple[int, str]] = []
    for number, (line, code) in enumerate(zip(every, _code(every)), 1):
        heading = None if code else _HEADING.match(line)
        if heading:
            level = len(heading.group(1))
            trail = [above for above in trail if above[0] < level] + [(level, heading.group(2))]
            sections.append((number + 1, tuple(words for _, words in trail), []))
        else:
            sections[-1][2].append(line)
    area, found = area_of(path), []
    for first, headings, lines in sections:
        day = given = next((d for name in (*reversed(headings), path) if (d := day_in(name))), None)
        kind = kind_of(path, headings, "\n".join(lines))
        ahead = kind == "status" and not STATUS.search(headings[-1] if headings else "")
        for part, (start, end, passage) in enumerate(cut(lines)):
            if STATUS_LINE.search(passage):
                ahead, day = False, day_said(passage) or given
            named = None if ahead else kind
            found.append(Passage(area, path, first + start, first + end, headings, passage, named, day, part))
    return found


def git(root: Path, *arguments: str) -> str:
    command = ["git", "-C", str(root), "-c", "core.quotepath=off", *arguments]
    return subprocess.run(
        command,
        capture_output=True,
        check=True,
        env=location.git_environment(),
    ).stdout.decode("utf-8", errors="replace")


def _walk_markdown(root: Path) -> list[str]:
    skip = {".git", ".worktrees", "scratch", "__pycache__", "node_modules", ".venv", "venv"}
    found: list[str] = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for name in sorted(names):
            if name.endswith(".md"):
                rel = (Path(folder) / name).relative_to(root).as_posix()
                if is_record(rel):
                    found.append(rel)
    return sorted(found)


def documents(root: Path, commit: str | None = None) -> dict[str, str]:
    """Every record's repo-relative path and UTF-8 text: from disk or a git commit."""
    if commit is None:
        try:
            paths = [p for p in git(root, "ls-files", "-z", "--", "*.md").split("\0") if is_record(p)]
        except (OSError, subprocess.CalledProcessError):
            paths = _walk_markdown(root)
        files = {path: root / path for path in sorted(paths)}
        return {
            path: file.read_text(encoding="utf-8", errors="replace")
            for path, file in files.items()
            if file.is_file()
        }
    command = ["git", "-C", str(root), "archive", "--format=tar", commit, "--", ":(glob)**/*.md"]
    held = subprocess.run(
        command,
        capture_output=True,
        check=True,
        env=location.git_environment(),
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(held)) as tree:
        members = sorted(
            (member for member in tree if member.isfile() and is_record(member.name)),
            key=lambda one: one.name,
        )
        return {
            member.name: tree.extractfile(member).read().decode("utf-8", errors="replace")  # type: ignore[union-attr]
            for member in members
        }


def load(root: Path, commit: str | None = None) -> list[Passage]:
    """Every passage, in file order (skipping ``CLAUDE.md`` where ``AGENTS.md`` sits beside it)."""
    held = documents(root, commit)
    twins = {path for path in held if path.endswith("CLAUDE.md") and f"{path[:-9]}AGENTS.md" in held}
    return [passage for path, text in held.items() if path not in twins for passage in read(path, text)]


@dataclass(frozen=True)
class Change:
    day: str
    title: str
    paths: tuple[str, ...]

    @property
    def areas(self) -> set[str]:
        return {area_of(path) for path in self.paths}


def history(root: Path, commit: str = "HEAD") -> list[Change]:
    """Non-merge commit history, newest first; returns empty list when no commits exist."""
    try:
        log = git(root, "log", "--no-merges", "--no-renames", "--format=%x00%cs%x1f%s", "--name-only", commit)
    except (OSError, subprocess.CalledProcessError):
        return []
    found = []
    for entry in log.split("\0")[1:]:
        head, *paths = [line for line in entry.split("\n") if line]
        day, title = head.split("\x1f", 1)
        found.append(Change(day, title, tuple(paths)))
    return found


def last_changed(changes: Iterable[Change]) -> dict[str, str]:
    days: dict[str, str] = {}
    for change in changes:
        for path in change.paths:
            days.setdefault(path, change.day)
    return days

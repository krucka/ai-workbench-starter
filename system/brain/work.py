"""Asking the work documents: which passages answer a question, and where an area stands.

Ranking builds on ``search.Index`` (SQLite FTS5 BM25) with four adjustments:
document-level fit, a cap of two passages per document, section-kind hinting (questions
asking "next" or "why" prefer matching section kinds), and mild recency weighting.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from system import location
from system.brain.records import KINDS, STATUS_LINE, Change, Passage, area_of, day_in, git, last_changed
from system.brain.search import Index, words_of

PER_DOCUMENT = 2
_NEAR = 20
_DOCUMENT = 0.5
_NAMED = 1.5
_NEW, _AGED = 0.3, 180
_NOWHERE, _OLD = 999, "2026-01-01"
_ASKS_FOR = (
    (("open", "status"), r"next|left|open|remaining|status|state|stands?|waiting|still|pick up|where did"),
    (("decision",), r"why|decided?|decision|approved?|chose|chosen|should we|or|instead|better|best|conclude"),
    (("failure",), r"failed?|broke|went wrong|happened|crash\w*|problem"),
)
_HINTS = tuple((kinds, re.compile(rf"\b(?:{words})\b", re.IGNORECASE)) for kinds, words in _ASKS_FOR)

LISTED = 100
RECENT = 30
_ASIDE = re.compile(
    r"/(?:research|reviews?|results|raw|analysis|design-research|source-docs|proposals)/|^reviews/|^review-pack/"
)
_FRONT = re.compile(r"^[^/]+/[^/]+/(?:README|PLAN)\.md$")


class Finder:
    def __init__(self, passages: Sequence[Passage], history: Sequence[Change]):
        self.passages = passages
        changed = last_changed(history)
        today = date.fromisoformat(history[0].day if history else _OLD)
        days = (date.fromisoformat(passage.day or changed.get(passage.path, _OLD)) for passage in passages)
        self._fresh = [1 + _NEW * max(0.0, 1 - max(0, (today - day).days) / _AGED) for day in days]
        whole: dict[str, list[str]] = {}
        for passage in passages:
            whole.setdefault(passage.path, []).append(passage.text)
        self._paths = list(whole)
        self._texts = Index(f"{passage.heading} {passage.text}" for passage in passages)
        self._documents = Index(" ".join(texts) for texts in whole.values())

    def find(self, question: str, limit: int, area: str | None = None) -> list[Passage]:
        """Passages that best answer ``question``, across the whole repo or one area."""
        order = self._documents.find(question, len(self._paths))
        places = {self._paths[n]: place for place, n in enumerate(order, 1)}
        asked = {kind for kinds, hint in _HINTS if hint.search(question) for kind in kinds}
        ranked = []
        for place, n in enumerate(self._texts.find(question, len(self.passages)), 1):
            passage = self.passages[n]
            worth = 1 / (_NEAR + place) + _DOCUMENT / (_NEAR + places.get(passage.path, _NOWHERE))
            ranked.append((-worth * self._fresh[n] * (_NAMED if passage.kind in asked else 1), n))
        given: Counter[str] = Counter()
        found: list[Passage] = []
        for _, n in sorted(ranked):
            passage = self.passages[n]
            if given[passage.path] < PER_DOCUMENT and len(found) < limit and area in (None, passage.area):
                given[passage.path] += 1
                found.append(passage)
        return found


def window(text: str, question: str, length: int) -> str:
    """Excerpt of ``text`` capturing the densest cluster of query words within ``length`` chars."""
    words = text.split()
    if len(" ".join(words)) <= length:
        return " ".join(words)
    stems = {word[:5] for word in words_of(question)}
    hits = [n for n, word in enumerate(words) if any(part[:5] in stems for part in re.findall(r"\w{2,}", word.lower()))]

    def reach(start: int) -> int:
        end, size = start + 1, len(words[start])
        while end < len(words) and size + 1 + len(words[end]) <= length:
            end, size = end + 1, size + 1 + len(words[end])
        return end

    starts = [max(0, hit - 3) for hit in hits] or [0]
    start = max(starts, key=lambda one: sum(one <= hit < reach(one) for hit in hits))
    end = reach(start)
    while end == len(words) and start and len(" ".join(words[start - 1 :])) <= length:
        start -= 1
    return f"{'... ' if start else ''}{' '.join(words[start:end])}{' ...' if end < len(words) else ''}"


@dataclass(frozen=True)
class Line:
    day: str
    passage: Passage
    title: str
    words: str


@dataclass(frozen=True)
class Page:
    lines: dict[str, list[Line]]
    merged: list[Change]

    def since(self, day: str) -> int:
        return sum(change.day > day for change in self.merged)


def edited(root: Path, passage: Passage) -> str:
    try:
        blame = git(root, "blame", "--line-porcelain", "-L", f"{passage.line},{passage.last}", "--", passage.path)
    except (OSError, subprocess.CalledProcessError):
        return ""
    times = [int(t) for t in re.findall(r"^committer-time (\d+)$", blame, re.MULTILINE)]
    return date.fromtimestamp(max(times)).isoformat() if times else ""


def days_of(root: Path, passages: Sequence[Passage]) -> list[str]:
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(lambda passage: passage.day or edited(root, passage), passages))


def standing(root: Path, area: str, passages: Sequence[Passage], history: Sequence[Change]) -> Page:
    """Gather current status, open points, decisions, and failures for one area."""
    merged = [change for change in history if area in change.areas]
    last = date.fromisoformat(merged[0].day) if merged else date.today()
    since = (last - timedelta(RECENT)).isoformat()
    chosen: list[tuple[Passage, str, str]] = []
    seen_decisions: set[str] = set()
    for passage in passages:
        if passage.area != area or passage.kind is None or _ASIDE.search(passage.path):
            continue
        if passage.kind == "failure" and not passage.day:
            continue
        said = STATUS_LINE.search(passage.text) if passage.kind == "status" else None
        if passage.part and not said:
            continue
        if passage.kind in ("open", "status") and (day_in(passage.path) or since) < since:
            continue
        title, words = passage.heading, " ".join(passage.text[said.start() if said else 0 :].split())
        if passage.kind == "decision" and "/decisions/" in passage.path:
            if passage.path in seen_decisions:
                continue
            seen_decisions.add(passage.path)
            title, words = passage.headings[0] if passage.headings else passage.path.rsplit("/", 1)[-1], ""
        chosen.append((passage, title, words))
    lines = [Line(day, *one) for day, one in zip(days_of(root, [p for p, _, _ in chosen]), chosen)]
    lines.sort(key=lambda line: (line.day, line.passage.line if line.passage.kind == "failure" else 0), reverse=True)
    front = next((line for line in lines if line.passage.kind == "status" and _FRONT.search(line.passage.path)), None)
    if front:
        lines.remove(front)
        lines.insert(0, front)
    return Page({kind: [line for line in lines if line.passage.kind == kind] for kind in KINDS}, merged)


def waiting(root: Path, area: str) -> list[str] | None:
    """Open GitHub pull requests touching ``area``, or None when offline or no GitHub remote."""
    try:
        origin = git(root, "remote", "get-url", "origin").strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    if "github.com" not in origin.lower():
        return None
    command = ["gh", "pr", "list", "--state", "open", "--limit", "50", "--json", "number,title,isDraft,files"]
    found = []
    try:
        done = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            timeout=10,
            check=True,
            env={**location.git_environment(), "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
        )
        for pull in json.loads(done.stdout):
            here = area in {area_of(file["path"]) for file in pull["files"]}
            if here or len(pull["files"]) >= LISTED:
                note = " (draft)" if pull["isDraft"] else ""
                note += "" if here else f" (GitHub lists only {LISTED} of its files, none of them here)"
                found.append(f"#{pull['number']} {pull['title']}{note}")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None
    return found


def behind(root: Path) -> int:
    try:
        return int(git(root, "rev-list", "--count", "HEAD..refs/remotes/origin/main"))
    except (OSError, subprocess.CalledProcessError, ValueError):
        return 0


def named(areas: Sequence[str], words: Sequence[str]) -> list[str]:
    parts = [part for word in words for part in re.split(r"[-_\s]+", word.lower()) if part]
    exact = [area for area in areas if re.split(r"[-_]", area.lower()) == parts]
    return exact or [area for area in areas if parts and all(part in area.lower() for part in parts)]

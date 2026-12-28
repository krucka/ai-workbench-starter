"""Scorecard runner for measuring lesson search and document search quality.

A change to retrieval or ranking should be kept only when it beats the scorecard's
``best`` baseline on real past jobs or questions (see ``docs/project-brain.md``).
Owners place their own scorecards in ``system/brain/scorecards/lessons.json`` and
``system/brain/scorecards/work.json`` (or pass ``--file <path>``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from system.brain import records
from system.brain.lessons import Lesson
from system.brain.search import Index
from system.brain.work import Finder

DEFAULT_LESSONS_SCORECARD = Path("system") / "brain" / "scorecards" / "lessons.json"
DEFAULT_WORK_SCORECARD = Path("system") / "brain" / "scorecards" / "work.json"
TOP = 10
USEFUL = ("3", "2")


class Searcher(Protocol):
    def find(self, query: str, limit: int) -> list[int]: ...


@dataclass(frozen=True)
class Result:
    jobs: int
    useful: float
    any_useful: float
    ungraded: int
    gone: int
    best: dict[str, float]


def question(job: dict[str, Any]) -> str:
    folders = [folder.rsplit("/", 1)[-1].replace("-", " ") for folder in job.get("folders", ()) if folder != "(root)"]
    return " ".join([str(job.get("title", "")), *folders, str(job.get("search_terms", ""))]).strip()


def run(
    lessons: Sequence[Lesson],
    data: dict[str, Any],
    index: Callable[..., Searcher] = Index,
) -> Result:
    today = {lesson.id: lesson for lesson in lessons}
    order = [today.get(name) for name in str(data.get("lessons", "")).split()]
    useful_found, ungraded = [], 0
    for job in data.get("jobs", ()):
        on_file = [lesson for lesson in order[: int(job["on_file"])] if lesson]
        graded = {lesson: grade for grade, names in job["grades"].items() for lesson in str(names).split()}
        useful = {lesson for lesson, grade in graded.items() if grade in USEFUL}
        if not useful:
            continue
        shown = [on_file[n].id for n in index(lesson.searched for lesson in on_file).find(question(job), TOP)]
        ungraded += sum(lesson not in graded for lesson in shown)
        useful_found.append(sum(lesson in useful for lesson in shown))
    jobs = len(useful_found)
    if not jobs:
        raise ValueError("no job on the scorecard has a useful lesson")
    hits = sum(count > 0 for count in useful_found)
    return Result(jobs, sum(useful_found) / jobs, hits / jobs, ungraded, order.count(None), data.get("best", {}))


def report(result: Result) -> str:
    best = result.best.get("useful")
    lines = [
        f"{result.jobs} past jobs with a useful lesson on file",
        f"useful lessons in the first {TOP}: {result.useful:.2f}" + (f"  (to beat: {best:.2f})" if best else ""),
        f"jobs with at least one: {result.any_useful:.0%}",
        f"results nobody graded: {result.ungraded} of {result.jobs * TOP} (each counts as not useful)",
    ]
    if result.gone:
        lines.append(f"lessons reworded since, which no job sees: {result.gone}")
    return "\n".join(lines)


@dataclass(frozen=True)
class Answered:
    questions: int
    anywhere: list[int]
    inside: list[int]
    best: dict[str, int]


def _whole(passage: records.Passage) -> str:
    return f"{' > '.join(passage.headings)} | {' '.join(passage.text.split())}"


def run_work(root: Path, data: dict[str, Any]) -> Answered:
    commit = data.get("at")
    passages = records.load(root, commit)
    finder = Finder(passages, records.history(root, commit) if commit else records.history(root))
    sections: dict[tuple[str, tuple[str, ...]], list[records.Passage]] = {}
    for passage in passages:
        sections.setdefault((passage.path, passage.headings), []).append(passage)
    anywhere, inside = [], []
    for item in data.get("questions", ()):
        shows = re.compile("|".join(item["shows"]), re.IGNORECASE)

        def answers(one: records.Passage) -> bool:
            return any(shows.search(_whole(part)) for part in sections[one.path, one.headings])

        for places, area in ((anywhere, None), (inside, item.get("in"))):
            found = finder.find(item["ask"], TOP, area)
            places.append(next((n for n, one in enumerate(found, 1) if answers(one)), 0))
        if not anywhere[-1] and not any(shows.search(_whole(passage)) for passage in passages):
            label = str(commit)[:8] if commit else "working tree"
            raise ValueError(f"nothing in {label} answers {item['ask']!r}")
    return Answered(len(anywhere), anywhere, inside, data.get("best", {}))


def within(places: Sequence[int], first: int) -> int:
    return sum(0 < place <= first for place in places)


def report_work(result: Answered) -> str:
    lines = [f"{result.questions} past questions whose answer is written down; its section is among the first"]
    for name, places in (("anywhere", result.anywhere), ("inside", result.inside)):
        counts = ", ".join(f"{first}: {within(places, first)}" for first in (1, 3, 5, 8))
        beat = f"  (to beat among the first 5: {result.best[name]})" if name in result.best else ""
        lines.append(f"  asked {'everywhere' if name == 'anywhere' else 'inside its project'}: {counts}{beat}")
    return "\n".join(lines)


def load_scorecard(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))

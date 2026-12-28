#!/usr/bin/env python3
"""Ask what this workbench knows: the lessons under knowledge/, and the work itself in Markdown.

    python system/ask.py lessons find "what I am about to do: tools, file types, folders, likely pitfalls"
    python system/ask.py lessons show 3f9c21ab
    python system/ask.py lessons mark 3f9c21ab held --pr 12 --note "what showed it"
    python system/ask.py work now onboarding
    python system/ask.py work find "what is left before launch" --in onboarding
    python system/ask.py work missed "the question" --at projects/onboarding/README.md:42

THE LESSONS. ``find`` searches every scope at once with SQLite FTS5, returning the best
matching lessons followed by similar earlier jobs. Describe the job in 10 to 25 words of
your own: a vague prompt finds little. ``show`` prints one lesson in full.

``mark`` records that a lesson held or failed based on real evidence (``--pr``, ``--commit``,
``--test``, or ``--owner`` with the owner's own words). Following a lesson without incident
is neither proof nor refutation. ``mark`` reports what the next harvest will make of it.

THE WORK. ``now`` summarizes an area's status lines, open items, decisions, failures, and
recent commits, each dated. Without an area it lists every area by last change. ``find``
returns the passages that best answer a question; ``missed`` logs where the answer lived
when ``find`` missed it so future ranking changes can be scored against it.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

try:
    from system import envelope as env
    from system.brain import lessons as store
    from system.brain import log, records, said, scorecard, work
    from system.brain.search import Index, words_of
    from system.reflect import from_marks
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from system import envelope as env
    from system.brain import lessons as store
    from system.brain import log, records, said, scorecard, work
    from system.brain.search import Index, words_of
    from system.reflect import from_marks

LONGEST = 600
JOBS = 3
QUOTED = 450
PARTS = (
    ("status", "Status", 3, 600),
    ("open", "Open, waiting or next", 8, 180),
    ("decision", "Decided", 6, 140),
    ("failure", "Went wrong", 4, 0),
)
MERGED = 6


class CannotAnswer(Exception):
    """The question cannot be answered as asked; the message says why."""


def load(root: Path) -> list[store.Lesson]:
    found = store.load(root)
    if not found:
        raise CannotAnswer(f"there are no lessons under {root / 'knowledge'}")
    return found


def pick(lessons: Sequence[store.Lesson], prefix: str) -> store.Lesson:
    fits = [lesson for lesson in lessons if lesson.id.startswith(prefix.lower())]
    if len(prefix) < 4 or not fits:
        raise CannotAnswer(f"no lesson has the id {prefix!r}. An id changes when its lesson's words do: find it again.")
    if len(fits) > 1:
        raise CannotAnswer(f"{len(fits)} lessons start with {prefix!r}: {', '.join(lesson.id for lesson in fits)}")
    return fits[0]


def proof_of(mark: dict[str, Any]) -> str:
    parts = [
        str(mark[name]) if name == "pr" else f"{name}: {mark[name]}"
        for name in ("pr", "commit", "test", "owner")
        if mark.get(name)
    ]
    return " ".join(" ".join(parts).split())[:120]


def standing(lesson: store.Lesson, marks: Sequence[dict[str, Any]]) -> str:
    words = [lesson.checked.upper() if lesson.checked == store.FAILED else lesson.checked] if lesson.checked else []
    for outcome in log.OUTCOMES:
        proofs = [proof_of(mark) for mark in marks if mark["outcome"] == outcome]
        if proofs:
            words.append(f"{outcome.upper() if outcome == 'failed' else outcome} {len(proofs)}x ({'; '.join(proofs)})")
    return ", ".join(words)


def headline(lesson: store.Lesson, marks: Sequence[dict[str, Any]]) -> str:
    facts = [lesson.id[: store.SHOWN], lesson.filed or "no date", lesson.scope, lesson.pr, standing(lesson, marks)]
    return "  ".join(fact for fact in facts if fact)


def keep(kind: str, record: dict[str, Any], root: Path, stderr: Any) -> Path | None:
    try:
        return log.write(kind, record, repo_root=root)
    except OSError as exc:
        print(f"ask.py: not logged: {exc}", file=stderr)
        return None


def marks_of(root: Path, stderr: Any) -> dict[str, list[dict[str, Any]]]:
    found, unread = log.marks(repo_root=root)
    if unread:
        print(f"ask.py: {unread} mark(s) in {log.folder(root)} could not be read and are left out", file=stderr)
    return found


def pull_request(text: str) -> str:
    match = re.fullmatch(r"(?:(?:[\w.-]+/)?([\w.-]+)#|#)?(\d+)", text.strip())
    if not match:
        raise argparse.ArgumentTypeError(f"{text!r} is not a pull request: give its number, e.g. 42 or app#12")
    return f"{match.group(1) or ''}#{match.group(2)}"


def commit_sha(text: str) -> str:
    val = text.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{7,40}", val):
        raise argparse.ArgumentTypeError(f"{text!r} is not a commit SHA (give 7 to 40 lowercase hex digits)")
    return val


def jobs_like(lessons: Sequence[store.Lesson], question: str, limit: int) -> list[list[store.Lesson]]:
    taught: dict[tuple[str | None, str], list[store.Lesson]] = {}
    for lesson in lessons:
        if lesson.taught_by:
            taught.setdefault((lesson.pr, lesson.taught_by), []).append(lesson)
    jobs = list(taught)
    return [taught[jobs[n]] for n in Index(title for _, title in jobs).find(question, limit)]


def find(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any) -> int:
    question = " ".join(args.job)
    if not words_of(question):
        raise CannotAnswer("say what you are about to do, in words: tools, file types, folders, likely pitfalls")
    lessons = load(root)
    shown = [lessons[n] for n in Index(lesson.searched for lesson in lessons).find(question, args.limit)]
    marks = marks_of(root, stderr)
    for lesson in shown:
        text = lesson.text if len(lesson.text) <= LONGEST else f"{lesson.text[:LONGEST].rstrip()} ... (show the rest)"
        print(f"{headline(lesson, marks.get(lesson.id, ()))}\n  {text}", file=stdout)
    jobs = jobs_like(lessons, question, JOBS)
    if jobs:
        print("\nEarlier jobs like this one, and the lessons they taught:", file=stdout)
    for taught in jobs:
        ids = ", ".join(lesson.id[: store.SHOWN] for lesson in taught[:6]) + (", ..." if len(taught) > 6 else "")
        print(f"  {taught[0].pr or 'a commit'}  {taught[0].taught_by}  ({ids})", file=stdout)
    if shown:
        proven = sum(bool(standing(lesson, marks.get(lesson.id, ()))) for lesson in shown)
        print(f"\n{proven} of these {len(shown)} say they were checked. The rest is what one session saw.", file=stdout)
        print('Saw one hold or fail? ask.py lessons mark <id> held|failed --pr <number> --note "<what showed it>"', file=stdout)
    else:
        print(f"None of the {len(lessons)} lessons shares a word with that.", file=stdout)
    record = {"by": log.asker(args.by), **log.place(root), "subject": "lessons", "asked": question}
    jobs_shown = [taught[0].pr for taught in jobs]
    keep("asked", {**record, "shown": [lesson.id for lesson in shown], "jobs": jobs_shown}, root, stderr)
    return 0


def show(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any) -> int:
    lesson = pick(load(root), args.id)
    print(f"{headline(lesson, marks_of(root, stderr).get(lesson.id, ()))}\n{lesson.path}:{lesson.line}\n", file=stdout)
    print("\n\n".join(part for part in (lesson.title, lesson.body, lesson.notes) if part), file=stdout)
    return 0


def whose(pr: str, here: str | None, hub: str | None) -> str:
    repo, number = pr.split("#", 1)
    if not repo and here and hub and here.casefold() != hub.casefold():
        raise CannotAnswer(f"#{number} of which repository? Say {hub}#{number} or {here}#{number}")
    return f"#{number}" if repo.casefold() in ("", (hub or "").casefold()) else pr


def heard(words: str) -> str | None:
    if len(words.split()) < 3:
        raise CannotAnswer("give at least three of the owner's words in a row, as they typed them")
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    transcript = said.transcript(session)
    if transcript is None:
        return None
    if not said.heard(words, transcript):
        raise CannotAnswer("the owner did not type that in this session. Quote them word for word, or give the pull request/commit.")
    return session


def mark(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any, *, caller_dir: Path | None = None) -> int:
    proof = {"pr": args.pr, "commit": args.commit, "test": args.test, "owner": args.owner}
    proof = {name: value.strip() for name, value in proof.items() if value and value.strip()}
    if not proof:
        raise CannotAnswer("a mark needs proof from outside the model: --pr, --commit, --test, or --owner with their words")
    if not args.note.strip():
        raise CannotAnswer("say in --note what showed it: the next reader has only that to judge by")
    for name, words in (("--note", args.note), ("--test", proof.get("test"))):
        if length := from_marks.too_long(words):
            raise CannotAnswer(f"{name} is {length} characters, and a lesson's file keeps {from_marks.LONGEST}: use fewer")
    lesson = pick(load(root), args.id)
    cwd_place = log.place(caller_dir)
    hub_place = log.place(root)
    if "pr" in proof:
        proof["pr"] = whose(proof["pr"], cwd_place.get("repo"), hub_place.get("repo"))
        if args.outcome == "held" and lesson.names(proof["pr"]):
            raise CannotAnswer(f"the lesson already cites {proof['pr']}, so that shows nothing new. Give a later one.")
    if "commit" in proof and args.outcome == "held" and lesson.names(proof["commit"]):
        raise CannotAnswer(f"the lesson already cites commit {proof['commit']}, so that shows nothing new. Give a later one.")
    session = heard(proof["owner"]) if "owner" in proof else None
    if session:
        proof["heard"] = session
    record = {"by": log.asker(args.by), **hub_place, "lesson": lesson.id, "outcome": args.outcome, **proof, "note": args.note}
    try:
        kept = log.write("marks", {**record, "words": lesson.text[:200]}, repo_root=root)
    except OSError as exc:
        raise CannotAnswer(f"the mark was not kept: {exc}") from exc
    if kept is None:
        raise CannotAnswer(f"the mark was not kept: no log folder here (set {log.VARIABLE} to one)")
    print(f"Marked {lesson.id[: store.SHOWN]} {args.outcome}. {from_marks.outlook(lesson, {**record, 'at': env.utc_now_iso()}, root)}", file=stdout)
    print(f"A mark stands: if this one is a mistake, delete {kept} before the next harvest.", file=stdout)
    if args.outcome == store.FAILED:
        print("Now file what is true instead: a Lesson: trailer or docs/knowledge-loop.md.", file=stdout)
    return 0


def score(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any) -> int:
    path = args.file if args.file else (root / scorecard.DEFAULT_LESSONS_SCORECARD)
    if not path.is_file():
        raise CannotAnswer(f"no lessons scorecard at {path}. See docs/project-brain.md to build one from your past jobs.")
    print(scorecard.report(scorecard.run(load(root), scorecard.load_scorecard(path))), file=stdout)
    return 0


def documents(root: Path, stderr: Any) -> tuple[list[records.Passage], list[records.Change]]:
    with ThreadPoolExecutor(2) as pool:
        history_fut, missing_fut = pool.submit(records.history, root), pool.submit(work.behind, root)
        passages = records.load(root)
    if missing_fut.result():
        note = f"this checkout lacks {missing_fut.result()} commit(s) of main, so what follows may be out of date: git pull"
        print(f"ask.py: {note}", file=stderr)
    return passages, history_fut.result()


def area_called(passages: Sequence[records.Passage], words: Sequence[str]) -> str:
    areas = sorted({passage.area for passage in passages})
    meant = work.named(areas, words)
    if len(meant) != 1:
        wrong = f"{' '.join(words)!r} could be {', '.join(meant)}" if meant else f"nothing here is called {' '.join(words)!r}"
        raise CannotAnswer(f"{wrong}. The areas: {', '.join(areas)}")
    return meant[0]


def now(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any) -> int:
    passages, history = documents(root, stderr)
    if not args.area:
        areas = {passage.area for passage in passages}
        for change in history:
            for area in sorted(change.areas & areas):
                print(f"{change.day}  {area:<25}  {change.title}", file=stdout)
                areas.discard(area)
        for area in sorted(areas):
            print(f"not merged  {area}", file=stdout)
        print("\nEach area's last change. Where one stands: ask.py work now <area>", file=stdout)
        return 0
    area = area_called(passages, args.area)
    with ThreadPoolExecutor(1) as pool:
        asked = pool.submit(work.waiting, root, area)
        page, pulls = work.standing(root, area, passages, history), asked.result()
    last = f"last change {page.merged[0].day}" if page.merged else "never merged"
    print(f"{area}, {last}. Every line is as true as it was on its day.", file=stdout)
    shown = []
    for kind, title, most, length in PARTS:
        lines = page.lines[kind]
        suffix = f": {most} of {len(lines)}" if len(lines) > most else ("" if lines else ": nothing goes by such a name")
        print(f"\n{title}{suffix}", file=stdout)
        for line in lines[:most]:
            since = page.since(line.day) if kind == "status" and line.day else 0
            late = f"  ({since} change(s) merged since)" if since else ""
            print(f"- {line.day or 'no day'}  {line.passage.place}  {line.title}{late}", file=stdout)
            if length and line.words:
                print(f"    {line.words[:length].rstrip()}{' ...' if len(line.words) > length else ''}", file=stdout)
            shown.append(line.passage.place)
    print(f"\nMerged: {min(MERGED, len(page.merged))} of {len(page.merged)}", file=stdout)
    for change in page.merged[:MERGED]:
        print(f"- {change.day}  {change.title}", file=stdout)
    if pulls is not None:
        print("\nOpen pull requests" + ("" if pulls else ": none"), file=stdout)
        for pull in pulls:
            print(f"- {pull}", file=stdout)
    keep("asked", {"by": log.asker(args.by), **log.place(root), "subject": "now", "asked": area, "shown": shown}, root, stderr)
    return 0


def search(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any) -> int:
    question = " ".join(args.question)
    if not words_of(question):
        raise CannotAnswer("ask in words: the thing, where it is, and what you want to know about it")
    passages, history = documents(root, stderr)
    area = area_called(passages, [args.area]) if args.area else None
    found = work.Finder(passages, history).find(question, args.limit, area)
    for passage, day in zip(found, work.days_of(root, found)):
        facts = [passage.place, day, passage.kind]
        print("  ".join(fact for fact in facts if fact), file=stdout)
        print(f"  {' > '.join(passage.headings[-2:]) or passage.heading}\n    {work.window(passage.text, question, QUOTED)}", file=stdout)
    if not found:
        print(f"No document{f' of {area}' if area else ''} shares a word with that.", file=stdout)
    merged = [one for one in history if area in (None, *one.areas) and not one.title.startswith("knowledge")]
    alike = [merged[n] for n in Index(change.title for change in merged).find(question, JOBS)]
    if alike:
        print("\nMerged changes that sound like it:", file=stdout)
    for change in alike:
        print(f"  {change.day}  {change.title}", file=stdout)
    if found:
        print("\nRead on at the place itself. Was the answer somewhere else?", file=stdout)
        print('ask.py work missed "<the question>" --at <path>:<line>', file=stdout)
    record = {"by": log.asker(args.by), **log.place(root), "subject": "work", "asked": question, "in": area}
    keep("asked", {**record, "shown": [passage.place for passage in found]}, root, stderr)
    return 0


def missed(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any) -> int:
    path, _, line = args.at.replace("\\", "/").rpartition(":")
    if not line.isdigit() or not (root / path).is_file():
        raise CannotAnswer(f"{args.at!r} is not a place in this repository: give it as projects/<area>/README.md:42")
    record = {"by": log.asker(args.by), **log.place(root), "asked": args.question, "at": f"{path}:{line}"}
    if keep("missed", record, root, stderr) is None:
        raise CannotAnswer(f"that was not kept: no log folder here (set {log.VARIABLE} to one)")
    print("Kept. Whoever changes the search next tests it on this.", file=stdout)
    return 0


def work_score(args: argparse.Namespace, root: Path, stdout: Any, stderr: Any) -> int:
    path = args.file if args.file else (root / scorecard.DEFAULT_WORK_SCORECARD)
    if not path.is_file():
        raise CannotAnswer(f"no work scorecard at {path}. See docs/project-brain.md to build one from your past questions.")
    try:
        print(scorecard.report_work(scorecard.run_work(root, scorecard.load_scorecard(path))), file=stdout)
    except subprocess.CalledProcessError as exc:
        raise CannotAnswer("this clone does not hold the commit the scorecard names") from exc
    return 0


def at_least_one(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ask.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    subjects = parser.add_subparsers(dest="subject", required=True, metavar="subject")

    l_verbs = subjects.add_parser("lessons", help="what earlier work taught").add_subparsers(
        dest="verb", required=True, metavar="command"
    )
    ask = l_verbs.add_parser("find", help="the lessons that fit a job, best first")
    ask.add_argument("job", nargs="+", help="what you are about to do, in 10 to 25 words of your own")
    ask.add_argument("--limit", type=at_least_one, default=15, help="how many to print (default: 15)")
    ask.set_defaults(run=find)

    whole = l_verbs.add_parser("show", help="one lesson whole, with its file and its marks")
    whole.add_argument("id", help="its id, or the first characters of it (>=4)")
    whole.set_defaults(run=show)

    used = l_verbs.add_parser("mark", help="say that you saw a lesson hold or fail, with what shows it")
    used.add_argument("id")
    used.add_argument("outcome", choices=log.OUTCOMES)
    used.add_argument("--pr", type=pull_request, help="the pull request that shows it, e.g. 42 or app#12")
    used.add_argument("--commit", type=commit_sha, help="a commit SHA on main that shows it (for local workbenches)")
    used.add_argument("--test", help="the test or command that shows it")
    used.add_argument("--owner", help="the owner's own words on it, verbatim as typed in this session")
    limit = f"at most {from_marks.LONGEST} characters"
    used.add_argument("--note", required=True, help=f"what showed it, in {limit}: it goes into the lesson's file")
    used.set_defaults(run=mark)

    l_score = l_verbs.add_parser("score", help="grade lesson search against a scorecard JSON")
    l_score.add_argument("--file", type=Path, help="scorecard path (default: system/brain/scorecards/lessons.json)")
    l_score.set_defaults(run=score)

    w_verbs = subjects.add_parser("work", help="where each project stands, and where it is written").add_subparsers(
        dest="verb", required=True, metavar="command"
    )
    page = w_verbs.add_parser("now", help="where an area stands; without one, all areas by last change")
    page.add_argument("area", nargs="*", help="folder name, or enough words to identify it")
    page.set_defaults(run=now)

    seek = w_verbs.add_parser("find", help="the passages that answer a question, best first")
    seek.add_argument("question", nargs="+", help="what you want to know, in words of your own")
    seek.add_argument("--in", dest="area", metavar="AREA", help="only in this project, tool, or program")
    seek.add_argument("--limit", type=at_least_one, default=8, help="how many to print (default: 8)")
    seek.set_defaults(run=search)

    miss = w_verbs.add_parser("missed", help="say where the answer was when find did not show it")
    miss.add_argument("question", help="the question, as you asked it")
    miss.add_argument("--at", required=True, help="where the answer stands, as path:line")
    miss.set_defaults(run=missed)

    w_score = w_verbs.add_parser("score", help="grade work search against a scorecard JSON")
    w_score.add_argument("--file", type=Path, help="scorecard path (default: system/brain/scorecards/work.json)")
    w_score.set_defaults(run=work_score)

    for verb in (ask, used, page, seek, miss):
        verb.add_argument("--by", help="who asks: claude-code, codex, gemini (default: $ASK_BY, or a guess)")
    return parser


def main(
    argv: Sequence[str] | None = None, *, repo_root: Path | None = None, stdout: Any = None, stderr: Any = None
) -> int:
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    env.utf8_output(stdout)
    env.utf8_output(stderr)
    args = make_parser().parse_args(argv)
    resolved_root = (repo_root or Path(__file__).resolve().parents[1]).resolve()
    try:
        if args.run is mark:
            return mark(args, resolved_root, stdout, stderr, caller_dir=resolved_root if repo_root is not None else None)
        return args.run(args, resolved_root, stdout, stderr)
    except CannotAnswer as exc:
        print(f"ask.py: {exc}", file=stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Detect merged ``Lesson:`` commit trailers on ``main`` that no harvest has taken in.

A ``Lesson:`` trailer reaches ``knowledge/`` only when someone runs the loop. At the end
of a harvest on ``main``, this module scans history for any trailer not yet recorded in
``system/proposed/.harvested.json`` and not already present in ``knowledge/``, naming them
so nothing merged is silently forgotten. It never files them automatically: read each one
before harvesting in case a later commit superseded or withdrew it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from system import location
from system.brain import said
from system.reflect import cursor
from system.reflect import from_git_commit as trailers


def _git(folder: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = ["git", "-C", str(folder), *arguments]
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=location.git_environment(),
        )
    except OSError as exc:
        return subprocess.CompletedProcess(command, 1, "", str(exc))


def _on_file(repo_root: Path) -> str:
    knowledge = repo_root / "knowledge"
    if not knowledge.is_dir():
        return ""
    files = sorted(knowledge.rglob("*.md"))
    return said.plain(" ".join(file.read_text(encoding="utf-8", errors="replace") for file in files))


def _came_to_main(repo_root: Path) -> list[str]:
    log = _git(repo_root, "log", "-z", "--reverse", "--format=%H%x00%cs%x00%s%x00%b", "HEAD")
    if log.returncode:
        raise OSError(log.stderr.strip())
    return log.stdout.split("\0")


def find(repo_root: Path) -> dict[str, Any]:
    """Return unfiled merged lessons on ``main``, oldest first; skipped off ``main``."""
    branch = _git(repo_root, "symbolic-ref", "--short", "HEAD")
    if branch.returncode != 0 or branch.stdout.strip() != "main":
        return {"skipped": "only main says what was merged"}
    if _git(repo_root, "rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
        return {"commits": []}
    try:
        return _find(repo_root)
    except OSError as exc:
        return {"problem": f"could not check for unfiled merged lessons: {exc}"}


def _find(repo_root: Path) -> dict[str, Any]:
    parts = _came_to_main(repo_root)
    sources = cursor.load_cursor(repo_root).items()
    taken_in = {key for source, keys in sources if source.startswith("git:") for key in keys}
    on_file: str | None = None
    commits: list[dict[str, Any]] = []
    for sha, day, subject, body in zip(parts[::4], parts[1::4], parts[2::4], parts[3::4]):
        if not sha:
            continue
        commit = trailers.Commit(sha, subject, body)
        left: list[str] = []
        for index, group in enumerate(trailers.parse_lesson_groups(body)[0]):
            text = str(group["text"])
            scope = trailers.resolve_scope_for_group(group["scope"], commit, default_scope=None)
            kind = trailers.resolve_type_for_group(group["type"])
            keys = {f"{sha}:{index}"}
            if scope:
                keys.add(trailers.lesson_content_hash(scope=scope, lesson_type=kind, text=text))
            if keys & taken_in:
                continue
            on_file = _on_file(repo_root) if on_file is None else on_file
            if said.plain(text) not in on_file:
                left.append(text[:120] + ("" if scope else " (its trailer names no valid scope)"))
        if left:
            number = trailers.pr_number_from_subject(subject)
            where = f"#{number}" if number else sha[:8]
            commits.append({"pull_request": where, "commit": sha[:8], "merged": day, "lessons": left})
    return {"commits": commits}


def summary(found: dict[str, Any]) -> str | None:
    commits = found.get("commits")
    if not commits:
        return None
    each = ", ".join(f"{one['pull_request']} ({len(one['lessons'])}, merged {one['merged']})" for one in commits)
    count = sum(len(one["lessons"]) for one in commits)
    return f"{count} merged lesson(s) that no harvest has taken in: {each}. See docs/knowledge-loop.md."

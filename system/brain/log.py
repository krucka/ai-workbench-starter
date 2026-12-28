"""Local append-only event log for questions asked, lesson marks, and search misses.

Each event is written atomically as one small JSON file under ``scratch/project-brain/log/``
(gitignored by default; override with ``PROJECT_BRAIN_LOG``, or set it empty to disable).
Two concurrent sessions can never corrupt each other's log files.
"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from system import location

VARIABLE = "PROJECT_BRAIN_LOG"
DEFAULT_SUBDIR = Path("scratch") / "project-brain" / "log"
OUTCOMES = ("held", "failed")


def folder(repo_root: Path | None = None) -> Path | None:
    """Resolve the active log directory, or None when disabled or running under pytest."""
    named = os.environ.get(VARIABLE)
    if named is not None:
        return Path(named) if named.strip() else None
    if "PYTEST_CURRENT_TEST" in os.environ:
        return None
    if repo_root is not None:
        return Path(repo_root).resolve() / DEFAULT_SUBDIR
    return Path(__file__).resolve().parents[2] / DEFAULT_SUBDIR


def write(kind: str, record: dict[str, Any], *, repo_root: Path | None = None) -> Path | None:
    """Atomically write one event under ``kind``; returns its path or None if logging is off."""
    root = folder(repo_root)
    if root is None:
        return None
    now = datetime.now(timezone.utc)
    target = root / kind / f"{now:%Y-%m-%dT%H-%M-%S-%fZ}-{uuid.uuid4().hex[:6]}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"at": f"{now:%Y-%m-%dT%H:%M:%SZ}", **record}, ensure_ascii=False, indent=1)
    unfinished = target.with_suffix(".tmp")
    try:
        unfinished.write_bytes(f"{text}\n".encode("utf-8", errors="backslashreplace"))
        unfinished.replace(target)
    except OSError:
        unfinished.unlink(missing_ok=True)
        raise
    return target


def marks(*, repo_root: Path | None = None) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """Map lesson id -> marks oldest first, plus count of unreadable mark files."""
    found: dict[str, list[dict[str, Any]]] = {}
    unread = 0
    root = folder(repo_root)
    for file in sorted((root / "marks").glob("*.json")) if root and (root / "marks").is_dir() else []:
        try:
            record = json.loads(file.read_text(encoding="utf-8"))
            lesson, outcome, at = record["lesson"], record["outcome"], record["at"]
        except (OSError, ValueError, KeyError, TypeError):
            unread += 1
            continue
        if isinstance(lesson, str) and outcome in OUTCOMES and isinstance(at, str):
            found.setdefault(lesson, []).append(record)
        else:
            unread += 1
    return found, unread


def asker(named: str | None) -> str:
    return named or os.environ.get("ASK_BY") or ("claude-code" if os.environ.get("CLAUDECODE") else "unknown")


def place(directory: Path | None = None) -> dict[str, str]:
    """Repository name and current branch for ``directory`` (or cwd)."""
    command = ["git", "rev-parse", "--path-format=absolute", "--git-common-dir", "--abbrev-ref", "HEAD"]
    try:
        done = subprocess.run(
            command,
            cwd=directory,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
            env=location.git_environment(),
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    lines = done.stdout.split("\n")
    if done.returncode or len(lines) < 2:
        return {}
    return {"repo": Path(lines[0]).parent.name, "branch": lines[1]}

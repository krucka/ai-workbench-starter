"""Shared envelope helpers for the knowledge loop.

Every lesson, whatever produced it (a person, an agent session, a commit
trailer), travels as one JSON "envelope". This module defines and validates
that shape and owns the staging queues under ``system/proposed/``.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SOURCES = ("agent_session", "chat", "git_commit", "iteration_log", "manual")
LESSON_TYPES = ("api-reference", "pattern", "failure", "meta")
CONFIDENCE_LEVELS = ("low", "medium", "high")
EDIT_OPERATIONS = ("append", "modify", "supersede")
QUEUE_NAMES = ("pending", "accepted", "needs-review", "rejected", "absorbed")

SCOPE_RE = re.compile(r"^(program|project|domain):[A-Za-z0-9_.-]+$")


class EnvelopeError(ValueError):
    """Raised when an envelope is malformed or unsafe to process."""


def utf8_output(stream: Any) -> None:
    """Make a CLI's text stream write UTF-8.

    On Windows, a piped stdout uses the legacy code page (often cp1252), so
    printing a character it lacks, such as an arrow in a lesson, would crash the
    command. Streams without ``reconfigure`` (test buffers) are left alone.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is None:
        return
    try:
        reconfigure(encoding="utf-8", errors="replace")
    except (ValueError, OSError):
        pass


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def require_nonempty(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EnvelopeError(f"{name} must be a non-empty string")
    return value.strip()


def validate_scope(scope: Any) -> str:
    value = require_nonempty("scope", scope)
    if not SCOPE_RE.match(value):
        raise EnvelopeError(
            "scope must look like 'program:<name>', 'project:<name>', "
            "or 'domain:<name>'"
        )
    return value


def normalize_destination(destination: Any, *, repo_root: Path) -> str:
    value = require_nonempty("proposed_destination", destination)
    dest = Path(value)
    if dest.is_absolute():
        raise EnvelopeError("proposed_destination must be repo-relative")

    normalized = Path(value.replace("\\", "/"))
    if any(part == ".." for part in normalized.parts):
        raise EnvelopeError("proposed_destination must not contain '..'")
    if not normalized.parts or normalized.parts[0] != "knowledge":
        raise EnvelopeError("proposed_destination must be under knowledge/")

    full = (repo_root / normalized).resolve()
    try:
        full.relative_to(repo_root.resolve())
    except ValueError as exc:
        raise EnvelopeError(
            "proposed_destination must stay inside the repository"
        ) from exc

    return normalized.as_posix()


# The knowledge map describes every scope, so no single scope owns it: an
# envelope of any scope may target it. The curator still mediates the write and
# keeps the audit trail.
MAP_DESTINATIONS = frozenset({"knowledge/index.md"})


def scope_matches_destination(scope: str, destination: str) -> bool:
    kind, name = scope.split(":", 1)
    if destination.replace("\\", "/") in MAP_DESTINATIONS:
        return True
    parts = Path(destination).parts
    if len(parts) < 2 or parts[0] != "knowledge":
        return False
    if kind == "program":
        return len(parts) >= 3 and parts[1] == "programs" and parts[2] == name
    if kind == "project":
        return len(parts) >= 3 and parts[1] == "projects" and parts[2] == name
    if kind == "domain":
        return len(parts) >= 2 and parts[1] == "domains"
    return False


def destination_path(envelope: dict[str, Any], *, repo_root: Path) -> Path:
    return (repo_root / envelope["proposed_destination"]).resolve()


def validate_envelope(
    envelope: Any,
    *,
    repo_root: Path,
    require_destination_exists: bool = False,
) -> dict[str, Any]:
    if not isinstance(envelope, dict):
        raise EnvelopeError("envelope must be a JSON object")

    normalized = dict(envelope)
    try:
        normalized["id"] = str(uuid.UUID(require_nonempty("id", envelope.get("id"))))
    except ValueError as exc:
        raise EnvelopeError("id must be a UUID") from exc

    source = require_nonempty("source", envelope.get("source"))
    if source not in SOURCES:
        raise EnvelopeError(f"source must be one of {', '.join(SOURCES)}")
    normalized["source"] = source

    source_context = envelope.get("source_context")
    if not isinstance(source_context, dict):
        raise EnvelopeError("source_context must be an object")
    normalized["source_context"] = dict(source_context)

    lesson = envelope.get("proposed_lesson")
    if not isinstance(lesson, dict):
        raise EnvelopeError("proposed_lesson must be an object")
    lesson_norm = {
        "claim": require_nonempty("proposed_lesson.claim", lesson.get("claim")),
        "evidence": require_nonempty(
            "proposed_lesson.evidence", lesson.get("evidence")
        ),
        "scope": validate_scope(lesson.get("scope")),
        "type": require_nonempty("proposed_lesson.type", lesson.get("type")),
        "confidence": require_nonempty(
            "proposed_lesson.confidence", lesson.get("confidence")
        ),
    }
    if lesson_norm["type"] not in LESSON_TYPES:
        raise EnvelopeError(
            f"proposed_lesson.type must be one of {', '.join(LESSON_TYPES)}"
        )
    if lesson_norm["confidence"] not in CONFIDENCE_LEVELS:
        raise EnvelopeError(
            "proposed_lesson.confidence must be one of "
            f"{', '.join(CONFIDENCE_LEVELS)}"
        )
    normalized["proposed_lesson"] = lesson_norm

    destination = normalize_destination(
        envelope.get("proposed_destination"), repo_root=repo_root
    )
    if not scope_matches_destination(lesson_norm["scope"], destination):
        raise EnvelopeError("proposed_destination does not match proposed_lesson.scope")
    if destination.startswith("knowledge/meta/"):
        raise EnvelopeError("knowledge/meta is owner-protected")
    full_destination = (repo_root / destination).resolve()
    if require_destination_exists and not full_destination.exists():
        raise EnvelopeError(f"proposed_destination does not exist: {destination}")
    normalized["proposed_destination"] = destination

    edit = envelope.get("proposed_edit")
    if not isinstance(edit, dict):
        raise EnvelopeError("proposed_edit must be an object")
    operation = require_nonempty("proposed_edit.operation", edit.get("operation"))
    if operation not in EDIT_OPERATIONS:
        raise EnvelopeError(
            f"proposed_edit.operation must be one of {', '.join(EDIT_OPERATIONS)}"
        )
    normalized["proposed_edit"] = {
        "operation": operation,
        "content": require_nonempty("proposed_edit.content", edit.get("content")),
    }
    return normalized


def repo_root_from_file(path: Path) -> Path:
    return Path(path).resolve().parents[1]


def proposed_dir(repo_root: Path, queue: str) -> Path:
    if queue not in QUEUE_NAMES:
        raise ValueError(f"unknown queue {queue!r}")
    return repo_root / "system" / "proposed" / queue


def load_envelope(path: Path, *, repo_root: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return validate_envelope(data, repo_root=repo_root)


def write_envelope_file(
    envelope: dict[str, Any],
    *,
    repo_root: Path,
    queue: str,
    filename: str,
) -> Path:
    out_dir = proposed_dir(repo_root, queue)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = unique_path(out_dir / filename)
    out_path.write_text(
        json.dumps(envelope, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return out_path


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for idx in range(1, 1000):
        candidate = path.with_name(f"{stem}-{idx}{suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"could not allocate unique path for {path}")


def move_envelope_file(path: Path, *, repo_root: Path, queue: str) -> Path:
    out_dir = proposed_dir(repo_root, queue)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = unique_path(out_dir / path.name)
    shutil.move(str(path), str(target))
    return target


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")

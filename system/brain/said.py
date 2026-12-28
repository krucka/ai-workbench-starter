"""Verify whether the owner typed a quoted confirmation in the current agent session.

Reads Claude Code session transcripts when available (matching human-authored prompts and
free-text answers while stripping system wrappers and pasted blocks). Returns ``None`` for
agents whose transcripts are not stored locally in this format.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

TRANSCRIPTS = Path.home() / ".claude" / "projects"

_CUT = " \0 "
_PASSED_ON = re.compile(
    r"<pasted_content\b([^<>]*)>.*?(?:</pasted_content\1>|\Z)|<system-reminder\b[^<>]*>.*?(?:</system-reminder>|\Z)",
    re.DOTALL,
)
_BLOCK = re.compile(r"<([a-zA-Z][\w-]*)\b[^<>]*>.*?</\1\b[^<>]*>", re.DOTALL)
_STRAIGHT = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})


def plain(text: str) -> str:
    """Normalize whitespace, case, and smart quotes for substring matching."""
    return " ".join(text.translate(_STRAIGHT).split()).lower()


def transcript(session: str | None) -> Path | None:
    if not session or not re.fullmatch(r"[\w-]+", session):
        return None
    if not TRANSCRIPTS.is_dir():
        return None
    return next(TRANSCRIPTS.glob(f"*/{session}.jsonl"), None)


def _message(record: dict[str, Any]) -> Any:
    if record.get("type") == "user":
        origin, content = record.get("origin"), (record.get("message") or {}).get("content")
    else:
        queued = record.get("attachment") or {}
        origin, content = queued.get("origin"), queued.get("prompt")
    return content if isinstance(origin, dict) and origin.get("kind") == "human" else None


def _answers(record: dict[str, Any], boxes: set[str]) -> list[str]:
    content = (record.get("message") or {}).get("content")
    parts = [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []
    boxes.update(part["id"] for part in parts if part.get("name") == "AskUserQuestion" and part.get("type") == "tool_use")
    if not any(part.get("tool_use_id") in boxes for part in parts):
        return []
    box = record["toolUseResult"]
    offered = {option["label"] for question in box["questions"] for option in question["options"]}
    given = [one for answer in box["answers"].values() for one in (answer if isinstance(answer, list) else [answer])]
    return [one for one in given if one not in offered]


def messages(file: Path) -> Iterator[str]:
    boxes: set[str] = set()
    with file.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if not any(word in line for word in ('"human"', '"AskUserQuestion"', '"answers"')):
                continue
            try:
                record = json.loads(line)
                yield from _answers(record, boxes)
                content = _message(record)
            except (ValueError, AttributeError, KeyError, TypeError):
                continue
            if isinstance(content, list):
                content = _CUT.join(str(part.get("text", "")) for part in content if isinstance(part, dict))
            if isinstance(content, str):
                yield _BLOCK.sub(_CUT, _PASSED_ON.sub(_CUT, content))


def heard(words: str, file: Path) -> bool:
    return any(plain(words) in plain(message) for message in messages(file))

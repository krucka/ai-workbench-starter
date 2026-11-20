"""Shared dedup cursor for the collectors.

The cursor is a gitignored JSON file, ``system/proposed/.harvested.json``,
mapping a source key (``git:<repo-root>``, ``agent:<transcript-path>``, ...) to
the list of hashes that source has already emitted. Re-running a collector over
the same or a grown source therefore only emits what is new.
"""

from __future__ import annotations

import json
from pathlib import Path


def cursor_path(repo_root: Path) -> Path:
    """Gitignored dedup cursor under system/proposed/."""
    return repo_root / "system" / "proposed" / ".harvested.json"


def load_cursor(repo_root: Path) -> dict[str, list[str]]:
    path = cursor_path(repo_root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, value in data.items():
        if isinstance(key, str) and isinstance(value, list):
            out[key] = [str(item) for item in value]
    return out


def save_cursor(repo_root: Path, cursor: dict[str, list[str]]) -> None:
    path = cursor_path(repo_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(cursor, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def truncate(value: str, limit: int) -> str:
    """Shorten ``value`` to ``limit`` characters, ending in an ellipsis."""
    value = value.strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"

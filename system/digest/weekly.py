"""Summarize recent knowledge-loop activity.

This digest is the owner's audit surface: ``--since <ISO date>`` windows the
logs, and the markdown lists every absorption (destination + operation) and
every escalation reason in the window, plus what is currently waiting in
``needs-review/``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    from system import envelope as env
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system import envelope as env


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[2]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


def _in_window(timestamp: Any, since: str | None) -> bool:
    """Lexicographic ISO-8601 comparison; a bare date sorts before any
    datetime on that date, so ``--since 2026-07-01`` includes the whole day."""
    if since is None:
        return True
    return isinstance(timestamp, str) and timestamp >= since


def summarize(repo_root: Path, *, since: str | None = None) -> dict[str, Any]:
    curator = [
        r
        for r in read_jsonl(repo_root / "system" / "curator" / "log.jsonl")
        if _in_window(r.get("decided_at"), since)
    ]
    absorb = [
        r
        for r in read_jsonl(repo_root / "system" / "absorb" / "log.jsonl")
        if _in_window(r.get("absorbed_at"), since)
    ]
    actions = Counter(str(record.get("action")) for record in curator)
    changed = sum(1 for record in absorb if record.get("changed") is True)
    unchanged = sum(1 for record in absorb if record.get("changed") is False)
    needs_review = repo_root / "system" / "proposed" / "needs-review"
    return {
        "since": since,
        "curator_decisions": len(curator),
        "curator_actions": dict(sorted(actions.items())),
        "absorptions": len(absorb),
        "knowledge_files_changed": changed,
        "duplicate_absorptions_skipped": unchanged,
        "absorbed_entries": [
            {
                "absorbed_at": r.get("absorbed_at"),
                "destination": r.get("destination"),
                "operation": r.get("operation"),
                "envelope_id": r.get("envelope_id"),
            }
            for r in absorb
        ],
        "escalations": [
            {
                "decided_at": r.get("decided_at"),
                "envelope_id": r.get("envelope_id"),
                "reason": r.get("reason"),
            }
            for r in curator
            if r.get("action") == "escalate"
        ],
        "needs_review_pending": (
            len(sorted(needs_review.glob("*.json"))) if needs_review.exists() else 0
        ),
    }


def make_markdown(summary: dict[str, Any]) -> str:
    lines = ["# Knowledge Digest", ""]
    if summary.get("since"):
        lines.append(f"Window: since {summary['since']}")
        lines.append("")
    lines.append(f"- Curator decisions: {summary['curator_decisions']}")
    for action, count in summary["curator_actions"].items():
        lines.append(f"- {action}: {count}")
    lines.append(f"- Absorptions: {summary['absorptions']}")
    lines.append(f"- Knowledge files changed: {summary['knowledge_files_changed']}")
    lines.append(
        f"- Duplicate absorptions skipped: {summary['duplicate_absorptions_skipped']}"
    )
    lines.append(f"- Waiting in needs-review/: {summary['needs_review_pending']}")
    if summary["absorbed_entries"]:
        lines += ["", "## Absorbed"]
        for entry in summary["absorbed_entries"]:
            lines.append(
                # ASCII arrow: Windows consoles default to cp1252, and a
                # non-encodable char makes the whole digest CLI crash.
                f"- {entry['absorbed_at']} `{entry['operation']}` -> "
                f"{entry['destination']} ({entry['envelope_id']})"
            )
    if summary["escalations"]:
        lines += ["", "## Escalated (needs owner review)"]
        for entry in summary["escalations"]:
            lines.append(
                f"- {entry['decided_at']} {entry['envelope_id']}: {entry['reason']}"
            )
    return "\n".join(lines) + "\n"


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Summarize knowledge-loop activity.")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of markdown.")
    parser.add_argument(
        "--since",
        help="Only count log entries at/after this ISO date or datetime "
        "(e.g. 2026-07-01 or 2026-07-01T12:00:00Z).",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    repo_root: Path | None = None,
    stdout: Any = sys.stdout,
) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    root = repo_root or repo_root_from_file()
    env.utf8_output(stdout)  # escalation reasons can quote characters a legacy console lacks
    summary = summarize(root, since=args.since)
    if args.json:
        print(json.dumps(summary, indent=2), file=stdout)
    else:
        print(make_markdown(summary), end="", file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

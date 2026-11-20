"""Manual lesson collector for the knowledge loop.

Turns one explicit lesson (from a person or an agent) into the universal
envelope shape documented in ``system/README.md`` and writes it to
``system/proposed/pending/``. It never edits ``knowledge/`` directly: the
curator and absorber own that.

Example::

    python system/reflect/from_manual.py \\
      --claim "The CRM export caps at 10,000 rows; filter by quarter first." \\
      --evidence "Export of all 2025 deals stopped at row 10,000 (2026-03-04)." \\
      --scope program:crm --type failure --confidence medium \\
      --destination knowledge/programs/crm/failures.md \\
      --content-file lesson.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Sequence

try:
    from system import envelope as env
except ModuleNotFoundError:
    # Supports direct execution as `python system/reflect/from_manual.py`
    # from the repo root.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system import envelope as env


SOURCE = "manual"
COLLECTOR = "system/reflect/from_manual.py"
LESSON_TYPES = env.LESSON_TYPES
CONFIDENCE_LEVELS = env.CONFIDENCE_LEVELS
EDIT_OPERATIONS = env.EDIT_OPERATIONS


EnvelopeError = env.EnvelopeError


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[2]


def utc_now_iso() -> str:
    return env.utc_now_iso()


def slugify(value: str, *, max_len: int = 48) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip(".-_").lower()
    return slug[:max_len] or "lesson"


def require_nonempty(name: str, value: str) -> str:
    return env.require_nonempty(name, value)


def validate_scope(scope: str) -> str:
    return env.validate_scope(scope)


def validate_destination(destination: str, *, repo_root: Path) -> str:
    return env.normalize_destination(destination, repo_root=repo_root)


def read_text_value(
    *,
    label: str,
    inline: str | None,
    file_path: str | None,
    stdin: Any = sys.stdin,
) -> str:
    if inline is not None and file_path is not None:
        raise EnvelopeError(f"pass either --{label} or --{label}-file, not both")
    if file_path == "-":
        return require_nonempty(label, stdin.read())
    if file_path is not None:
        return require_nonempty(label, Path(file_path).read_text(encoding="utf-8"))
    if inline is not None:
        return require_nonempty(label, inline)
    raise EnvelopeError(f"{label} is required")


def build_envelope(
    *,
    claim: str,
    evidence: str,
    scope: str,
    lesson_type: str,
    confidence: str,
    destination: str,
    operation: str,
    content: str,
    repo_root: Path,
    reference: str | None = None,
    actor: str | None = None,
    envelope_id: str | None = None,
    captured_at: str | None = None,
) -> dict[str, Any]:
    if lesson_type not in LESSON_TYPES:
        raise EnvelopeError(f"type must be one of {', '.join(LESSON_TYPES)}")
    if confidence not in CONFIDENCE_LEVELS:
        raise EnvelopeError(
            f"confidence must be one of {', '.join(CONFIDENCE_LEVELS)}"
        )
    if operation not in EDIT_OPERATIONS:
        raise EnvelopeError(f"operation must be one of {', '.join(EDIT_OPERATIONS)}")

    captured = captured_at or utc_now_iso()
    context: dict[str, Any] = {
        "collector": COLLECTOR,
        "captured_at": captured,
    }
    if actor:
        context["actor"] = actor
    if reference:
        context["reference"] = reference

    envelope = {
        "id": envelope_id or str(uuid.uuid4()),
        "source": SOURCE,
        "source_context": context,
        "proposed_lesson": {
            "claim": require_nonempty("claim", claim),
            "evidence": require_nonempty("evidence", evidence),
            "scope": validate_scope(scope),
            "type": lesson_type,
            "confidence": confidence,
        },
        "proposed_destination": validate_destination(
            destination, repo_root=repo_root
        ),
        "proposed_edit": {
            "operation": operation,
            "content": require_nonempty("content", content),
        },
    }
    return env.validate_envelope(envelope, repo_root=repo_root)


def pending_dir(repo_root: Path) -> Path:
    return env.proposed_dir(repo_root, "pending")


def envelope_filename(envelope: dict[str, Any]) -> str:
    captured = str(envelope["source_context"]["captured_at"])
    timestamp = re.sub(r"[^0-9TZ]", "", captured)
    claim = str(envelope["proposed_lesson"]["claim"])
    short_id = str(envelope["id"]).split("-")[0]
    return f"{timestamp}_{slugify(claim)}_{short_id}.json"


def write_envelope(envelope: dict[str, Any], *, repo_root: Path) -> Path:
    return env.write_envelope_file(
        envelope,
        repo_root=repo_root,
        queue="pending",
        filename=envelope_filename(envelope),
    )


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Capture one manual lesson as a pending envelope."
    )
    parser.add_argument("--claim", required=True, help="Concrete lesson claim.")
    parser.add_argument("--evidence", help="Evidence backing the claim.")
    parser.add_argument(
        "--evidence-file",
        help="Read evidence text from a UTF-8 file, or '-' for stdin.",
    )
    parser.add_argument(
        "--scope",
        required=True,
        help="program:<name>, project:<name>, or domain:<name>.",
    )
    parser.add_argument("--type", required=True, choices=LESSON_TYPES)
    parser.add_argument("--confidence", required=True, choices=CONFIDENCE_LEVELS)
    parser.add_argument(
        "--destination",
        required=True,
        help="Repo-relative knowledge/ path the lesson proposes to edit.",
    )
    parser.add_argument(
        "--operation",
        default="append",
        choices=EDIT_OPERATIONS,
        help="Proposed edit operation. Defaults to append.",
    )
    parser.add_argument("--content", help="Markdown content for proposed_edit.")
    parser.add_argument(
        "--content-file",
        help="Read proposed_edit content from a UTF-8 file, or '-' for stdin.",
    )
    parser.add_argument(
        "--reference",
        help="Optional source pointer, e.g. PR URL, commit SHA, or test log path.",
    )
    parser.add_argument("--actor", help="Optional human/agent attribution.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the envelope JSON without writing to proposed/pending/.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    repo_root: Path | None = None,
    stdout: Any = sys.stdout,
    stderr: Any = sys.stderr,
) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    root = repo_root or repo_root_from_file()

    try:
        evidence = read_text_value(
            label="evidence",
            inline=args.evidence,
            file_path=args.evidence_file,
        )
        content = read_text_value(
            label="content",
            inline=args.content,
            file_path=args.content_file,
        )
        envelope = build_envelope(
            claim=args.claim,
            evidence=evidence,
            scope=args.scope,
            lesson_type=args.type,
            confidence=args.confidence,
            destination=args.destination,
            operation=args.operation,
            content=content,
            repo_root=root,
            reference=args.reference,
            actor=args.actor,
        )
        if args.dry_run:
            print(json.dumps(envelope, indent=2), file=stdout)
        else:
            path = write_envelope(envelope, repo_root=root)
            print(path, file=stdout)
    except (EnvelopeError, OSError) as exc:
        print(f"from_manual.py: {exc}", file=stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

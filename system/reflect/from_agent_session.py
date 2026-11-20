"""Collector: harvest inline ``[[lesson: ...]]`` markers from a transcript.

Convention (deterministic, no model call). While working, an agent writes a
marker in its OWN response text the moment it learns something worth keeping::

    [[lesson: The CRM API pages at 100 records; pass the cursor | scope: program:crm | type: api-reference]]

This collector reads an agent transcript (Claude Code's JSONL format, or any
JSON array of messages), extracts every such marker from the assistant's own
text, and emits one low-confidence ``append`` envelope per marker into
``system/proposed/pending/``. It NEVER writes ``knowledge/`` directly; the
curator and absorber own that.

Marker grammar (pipe-delimited ``key: value`` fields, in any order):

  - ``lesson:`` (required): the lesson text. The leading ``lesson:`` key may be
    omitted, in which case the first field is the lesson text.
  - ``scope:`` (optional): ``program:<name>`` / ``project:<name>`` /
    ``domain:<name>``. If absent, ``--default-scope`` is used; if neither is
    set the marker is SKIPPED (a lesson with no scope can't be routed safely).
  - ``type:`` (optional): ``api-reference`` | ``pattern`` | ``failure`` |
    ``meta`` (default ``pattern``).

Routing mirrors ``from_git_commit.py``: ``failure`` -> ``failures.md`` (dated
``### `` header), ``api-reference`` -> ``api-reference.md``, ``pattern``/``meta``
-> the scope's ``lessons-from-commits.md``.

Every envelope is ``operation='append'`` + ``confidence='low'``.

Dedup: the gitignored ``system/proposed/.harvested.json`` cursor (keyed
``agent:<transcript-path>``); each marker's hash is the content hash of the
normalized marker, so re-running over a growing transcript only emits new
markers.

CLI::

    python system/reflect/from_agent_session.py --file <transcript.jsonl>
    python system/reflect/from_agent_session.py --file <t.jsonl> --default-scope project:onboarding --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    from system import envelope as env
    from system.reflect import cursor as harvest_cursor
    from system.reflect import from_git_commit as gc
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system import envelope as env
    from system.reflect import cursor as harvest_cursor
    from system.reflect import from_git_commit as gc


SOURCE = "agent_session"
COLLECTOR = "system/reflect/from_agent_session.py"
DEFAULT_TYPE = "pattern"

# [[lesson: ... ]]: non-greedy, case-insensitive on the leading keyword,
# tolerant of whitespace. The body runs to the first ']]'.
_MARKER_RE = re.compile(r"\[\[\s*lesson\s*:(.*?)\]\]", re.IGNORECASE | re.DOTALL)

EnvelopeError = env.EnvelopeError


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[2]


class Marker:
    __slots__ = ("text", "scope", "type", "raw")

    def __init__(self, text: str, scope: str | None, lesson_type: str | None, raw: str) -> None:
        self.text = text
        self.scope = scope
        self.type = lesson_type
        self.raw = raw


def _parse_fields(body: str) -> dict[str, str]:
    """Parse pipe-delimited ``key: value`` fields from a marker body.

    The first field is the lesson text. If it carries no ``key:`` prefix it is
    stored under ``lesson``. Later fields without a recognized key are
    appended back onto the lesson text (so a stray pipe in prose doesn't drop
    content).
    """
    parts = [p.strip() for p in body.split("|")]
    fields: dict[str, str] = {}
    extra_text: list[str] = []
    for i, part in enumerate(parts):
        if not part:
            continue
        key_match = re.match(r"^([A-Za-z][A-Za-z0-9_-]*)\s*:\s*(.*)$", part, re.DOTALL)
        if key_match:
            key = key_match.group(1).strip().lower()
            value = key_match.group(2).strip()
            if key in ("lesson", "scope", "type") and key not in fields:
                fields[key] = value
                continue
        # No recognized key prefix.
        if i == 0 and "lesson" not in fields:
            fields["lesson"] = part
        else:
            extra_text.append(part)
    if extra_text:
        fields["lesson"] = (fields.get("lesson", "") + " | " + " | ".join(extra_text)).strip(" |")
    return fields


def parse_markers(text: str) -> list[Marker]:
    markers: list[Marker] = []
    for match in _MARKER_RE.finditer(text):
        body = match.group(1)
        fields = _parse_fields(body)
        lesson_text = (fields.get("lesson") or "").strip()
        if not lesson_text:
            continue
        markers.append(
            Marker(
                text=lesson_text,
                scope=fields.get("scope") or None,
                lesson_type=fields.get("type") or None,
                raw=match.group(0),
            )
        )
    return markers


def _iter_strings(value: Any) -> Iterable[str]:
    """Recursively yield every string leaf in a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _iter_strings(v)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)


def extract_text_from_record(record: Any) -> str:
    """Join all string leaves of one transcript record into one searchable blob."""
    return "\n".join(_iter_strings(record))


def _is_assistant_record(record: Any) -> bool:
    """True only for assistant-authored turns (type=="assistant" or
    message.role=="assistant")."""
    if not isinstance(record, dict):
        return False
    if record.get("type") == "assistant":
        return True
    msg = record.get("message")
    if isinstance(msg, dict) and msg.get("role") == "assistant":
        return True
    return record.get("role") == "assistant"


def extract_assistant_text(record: Any) -> str:
    """Return the assistant's own prose TEXT from a transcript record, or ""
    for non-assistant records.

    Only assistant-authored text blocks are harvested. Markers quoted in user
    prompts, tool results, documentation examples, or the assistant's own
    tool-call arguments are deliberately ignored, so a ``[[lesson: ...]]`` shown
    in docs or a prompt is never queued as a real lesson.
    """
    if not _is_assistant_record(record):
        return ""
    msg = record.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if content is None:
        content = record.get("content")
    parts: list[str] = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                t = block.get("text")
                if isinstance(t, str):
                    parts.append(t)
    return "\n".join(parts)


def iter_transcript_records(text: str) -> Iterable[Any]:
    """Yield parsed records from a transcript.

    Supports JSONL (one JSON value per line, the Claude Code format) and, as a
    fallback, a single JSON array or object. Malformed lines are skipped.
    """
    stripped = text.strip()
    if not stripped:
        return
    # Try whole-file JSON first (array or object).
    if stripped[0] in "[{":
        try:
            whole = json.loads(stripped)
        except json.JSONDecodeError:
            whole = None
        if isinstance(whole, list):
            yield from whole
            return
        if isinstance(whole, dict):
            yield whole
            return
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            yield json.loads(s)
        except json.JSONDecodeError:
            continue


def marker_hash(marker: Marker) -> str:
    """Content hash of a normalized marker (scope|type|text)."""
    norm = "|".join(
        [
            (marker.scope or "").strip().lower(),
            (marker.type or "").strip().lower(),
            re.sub(r"\s+", " ", marker.text).strip().lower(),
        ]
    )
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def resolve_scope(marker: Marker, *, default_scope: str | None) -> str | None:
    if marker.scope:
        try:
            return env.validate_scope(marker.scope)
        except EnvelopeError:
            pass
    if default_scope:
        return env.validate_scope(default_scope)
    return None


def resolve_type(marker: Marker) -> str:
    if marker.type:
        candidate = marker.type.strip().lower()
        if candidate in env.LESSON_TYPES:
            return candidate
    return DEFAULT_TYPE


def build_content(*, marker: Marker, lesson_type: str, date: str) -> str:
    if lesson_type == "failure":
        header = f"### {date} — {harvest_cursor.truncate(marker.text, 80)} (agent session)"
        return "\n".join(
            [
                header,
                "",
                f"**Context:** harvested by `{COLLECTOR}` from an inline "
                "`[[lesson: ...]]` marker in an agent transcript.",
                f"**Lesson:** {marker.text}",
                "**Outcome:** unverified; captured from an in-session marker. "
                "Confirm and promote (or supersede) before relying on it.",
                "**Confidence:** low (machine-harvested from a session marker).",
                "**Source:** agent transcript marker.",
            ]
        )
    return "\n".join(
        [
            f"## {harvest_cursor.truncate(marker.text, 70)} (agent session, unverified)",
            "",
            f"Harvested by `{COLLECTOR}` from an inline `[[lesson: ...]]` marker in "
            "an agent transcript. **Not yet validated**: promote with a test or "
            "evidence citation once confirmed.",
            "",
            f"- **Lesson:** {marker.text}",
            f"- **Type:** {lesson_type}",
            "- **Confidence:** low (harvested from a session marker).",
        ]
    )


def build_envelope_for_marker(
    marker: Marker,
    *,
    repo_root: Path,
    default_scope: str | None,
) -> dict[str, Any] | None:
    scope = resolve_scope(marker, default_scope=default_scope)
    if scope is None:
        return None
    lesson_type = resolve_type(marker)
    destination = gc.destination_for(scope, lesson_type)
    date = env.utc_now_iso()[:10]
    content = build_content(marker=marker, lesson_type=lesson_type, date=date)

    context: dict[str, Any] = {
        "collector": COLLECTOR,
        "captured_at": env.utc_now_iso(),
        "reference": "agent_session_marker",
        "marker_hash": marker_hash(marker),
    }
    envelope = {
        "id": str(uuid.uuid4()),
        "source": SOURCE,
        "source_context": context,
        "proposed_lesson": {
            "claim": env.require_nonempty(
                "claim", harvest_cursor.truncate(marker.text, 200)
            ),
            "evidence": env.require_nonempty(
                "evidence", f"Agent-session marker: {marker.raw}"
            ),
            "scope": scope,
            "type": lesson_type,
            "confidence": "low",  # machine-harvested: always low
        },
        "proposed_destination": destination,
        "proposed_edit": {
            "operation": "append",  # machine-harvested: always append
            "content": content,
        },
    }
    return env.validate_envelope(envelope, repo_root=repo_root)


def _slug(value: str, *, max_len: int = 40) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip(".-_").lower()
    return slug[:max_len] or "lesson"


def envelope_filename(envelope: dict[str, Any]) -> str:
    captured = str(envelope["source_context"]["captured_at"])
    timestamp = re.sub(r"[^0-9TZ]", "", captured)
    short_id = str(envelope["id"]).split("-")[0]
    claim_slug = _slug(str(envelope["proposed_lesson"]["claim"]))
    return f"{timestamp}_session-{claim_slug}_{short_id}.json"


def harvest(
    source_path: Path,
    *,
    repo_root: Path,
    default_scope: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not source_path.exists():
        raise EnvelopeError(f"transcript not found: {source_path}")

    text = source_path.read_text(encoding="utf-8")

    cursor = harvest_cursor.load_cursor(repo_root)
    key = f"agent:{source_path.resolve()}"
    seen = set(cursor.get(key, []))

    written: list[str] = []
    new_hashes: list[str] = []
    markers_total = 0
    skipped_no_scope = 0

    for record in iter_transcript_records(text):
        # Only the assistant's own prose: markers quoted in user prompts, tool
        # output, or docs must not become lessons.
        blob = extract_assistant_text(record)
        if "[[lesson" not in blob.lower():
            continue
        for marker in parse_markers(blob):
            markers_total += 1
            h = marker_hash(marker)
            if h in seen:
                continue
            envelope = build_envelope_for_marker(
                marker, repo_root=repo_root, default_scope=default_scope
            )
            if envelope is None:
                skipped_no_scope += 1
                continue
            if not dry_run:
                path = env.write_envelope_file(
                    envelope,
                    repo_root=repo_root,
                    queue="pending",
                    filename=envelope_filename(envelope),
                )
                written.append(str(path))
            else:
                written.append(f"(dry-run) {envelope['proposed_destination']}")
            new_hashes.append(h)
            seen.add(h)

    if not dry_run and new_hashes:
        cursor[key] = sorted(seen)
        harvest_cursor.save_cursor(repo_root, cursor)

    return {
        "source": str(source_path),
        "markers_total": markers_total,
        "skipped_no_scope": skipped_no_scope,
        "newly_harvested": len(new_hashes),
        "written": written,
        "dry_run": dry_run,
    }


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Harvest inline [[lesson: ...]] markers from an agent transcript "
            "into low-confidence append envelopes (pending queue)."
        )
    )
    parser.add_argument(
        "--file", required=True, type=Path, help="Path to a transcript JSONL file."
    )
    parser.add_argument(
        "--default-scope",
        help=(
            "Lesson scope for markers that omit 'scope:' (e.g. project:onboarding). "
            "Without it, scope-less markers are skipped."
        ),
    )
    parser.add_argument("--dry-run", action="store_true")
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
        summary = harvest(
            args.file,
            repo_root=root,
            default_scope=args.default_scope,
            dry_run=args.dry_run,
        )
    except EnvelopeError as exc:
        print(f"from_agent_session.py: {exc}", file=stderr)
        return 2
    print(json.dumps(summary, indent=2), file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

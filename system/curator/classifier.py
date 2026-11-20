"""Curator for lesson envelopes.

Two policy tiers, switched by the owner-held ``system/curator/rubric.md``:

**Bootstrap** (rubric absent, or its ``policy:`` line is not
``delegated-v1``):

- auto-accept concrete, well-formed appends to non-meta knowledge files
- escalate anything that needs judgment (every modify/supersede)
- reject malformed or duplicate envelopes

**Delegated** (rubric declares ``policy: delegated-v1``): modify/supersede
envelopes that pass the absorber's structural preflight (target exists, edits
parse, every match unique) auto-accept too, and the owner's review moves from
approving each envelope beforehand to auditing the digest afterwards.
Escalation remains for structural failures, ``knowledge/meta``, and edits to
failure logs (append-only by doctrine). Only the owner edits the rubric;
deleting it, or its ``policy:`` line, reverts to bootstrap at once.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

try:
    from system import envelope as env
    from system.absorb import writer as absorb_writer
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system import envelope as env
    from system.absorb import writer as absorb_writer


ACTION_ACCEPT = "auto_accept"
ACTION_ESCALATE = "escalate"
ACTION_REJECT = "auto_reject"

# Minimum normalized-claim length for the lesson-text duplicate check. Below
# this a short claim could collide with unrelated prose and false-reject.
_DUP_CLAIM_MIN_CHARS = 30


def _normalize_text(value: str) -> str:
    return " ".join(value.split()).lower()


def _claim_core(claim: str) -> str:
    """The claim with a collector's truncation ellipsis stripped.

    Machine-harvested claims are truncated to 200 characters with a trailing
    ``…`` that never appears in the destination markdown, so it is removed
    before substring matching.
    """
    return _normalize_text(claim.rstrip().rstrip("…").rstrip())


DELEGATED_POLICY = "delegated-v1"
_POLICY_RE = re.compile(r"^policy:\s*(\S+)", re.MULTILINE)


def rubric_policy(repo_root: Path) -> str | None:
    """Policy id declared in ``system/curator/rubric.md``, or None.

    The rubric belongs to the owner; agents never write it. Its presence on
    the checkout with ``policy: delegated-v1`` is the owner's standing
    authorization for delegated classification.
    """
    path = repo_root / "system" / "curator" / "rubric.md"
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = _POLICY_RE.search(text[:2000])
    return match.group(1) if match else None


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[2]


def classify(envelope: dict[str, Any], *, repo_root: Path) -> Decision:
    try:
        checked = env.validate_envelope(envelope, repo_root=repo_root)
    except env.EnvelopeError as exc:
        return Decision(ACTION_REJECT, f"malformed envelope: {exc}")

    # knowledge/meta is protected whether the file exists yet or not.
    if "knowledge/meta" in checked["proposed_destination"].replace("\\", "/"):
        return Decision(ACTION_ESCALATE, "knowledge/meta is protected")

    operation = checked["proposed_edit"]["operation"]
    if operation != "append":
        policy = rubric_policy(repo_root)
        if policy != DELEGATED_POLICY:
            return Decision(
                ACTION_ESCALATE,
                f"operation {operation!r} needs owner review in bootstrap curator",
            )
        # Delegated policy: auto-accept iff the absorber's structural
        # preflight proves the edit applies cleanly. Failure-log edits and
        # knowledge/meta raise inside the preflight and escalate here.
        try:
            would_change = absorb_writer.preflight_envelope(
                checked, repo_root=repo_root
            )
        except absorb_writer.AbsorbError as exc:
            return Decision(
                ACTION_ESCALATE, f"delegated preflight failed: {exc}"
            )
        if not would_change:
            return Decision(
                ACTION_REJECT, f"{operation} is already applied (no-op)"
            )
        return Decision(
            ACTION_ACCEPT,
            f"structurally-valid {operation} under {DELEGATED_POLICY} rubric",
        )

    destination = env.destination_path(checked, repo_root=repo_root)
    content = checked["proposed_edit"]["content"].strip()

    # New files auto-accept on `append`: the envelope already passed the
    # scope-vs-destination match in `validate_envelope`, so the path agrees
    # with the lesson's stated scope. The absorber creates the file and its
    # parent directories.
    if destination.exists():
        current = destination.read_text(encoding="utf-8")
        if content and content in current:
            return Decision(ACTION_REJECT, "proposed content already exists in destination")
        # Same LESSON, different wrapper: a re-harvest after a squash merge
        # cites the squash commit, so the generated content differs from the
        # first absorption even though the lesson text is identical. Match the
        # normalized claim text against the destination.
        claim_core = _claim_core(checked["proposed_lesson"]["claim"])
        if (
            len(claim_core) >= _DUP_CLAIM_MIN_CHARS
            and claim_core in _normalize_text(current)
        ):
            return Decision(
                ACTION_REJECT,
                "lesson text already present in destination (duplicate harvest)",
            )

    lesson_type = checked["proposed_lesson"]["type"]
    scope = str(checked["proposed_lesson"].get("scope") or "")
    scope_kind = scope.split(":", 1)[0]
    # Program and project scopes have a canonical failures.md inside
    # knowledge/ (the absorber creates a missing one on first append), so a
    # failure lesson aimed anywhere else is mis-filed. A domain is the single
    # knowledge/domains/<name>.md file, so domain failure lessons land there
    # by design and are exempt.
    if (
        lesson_type == "failure"
        and scope_kind in ("program", "project")
        and destination.name != "failures.md"
    ):
        return Decision(ACTION_ESCALATE, "failure lessons should land in failures.md")
    if destination.name == "failures.md" and not content.startswith("### "):
        return Decision(
            ACTION_ESCALATE,
            "failure-log appends should start with a dated markdown entry",
        )

    return Decision(ACTION_ACCEPT, "safe append to knowledge file")


def log_path(repo_root: Path) -> Path:
    return repo_root / "system" / "curator" / "log.jsonl"


def queue_for_action(action: str) -> str:
    if action == ACTION_ACCEPT:
        return "accepted"
    if action == ACTION_ESCALATE:
        return "needs-review"
    if action == ACTION_REJECT:
        return "rejected"
    raise ValueError(f"unknown action {action!r}")


def decision_record(
    *,
    envelope_path: Path,
    envelope: dict[str, Any] | None,
    decision: Decision,
    moved_to: Path | None,
    repo_root: Path,
) -> dict[str, Any]:
    return {
        "decided_at": env.utc_now_iso(),
        "source_path": display_path(envelope_path, repo_root=repo_root),
        "moved_to": display_path(moved_to, repo_root=repo_root) if moved_to else None,
        "envelope_id": envelope.get("id") if envelope else None,
        "action": decision.action,
        "reason": decision.reason,
    }


def display_path(path: Path, *, repo_root: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo_root.resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


def process_file(
    path: Path,
    *,
    repo_root: Path,
    dry_run: bool = False,
    write_log: bool = True,
) -> dict[str, Any]:
    envelope: dict[str, Any] | None = None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        envelope = env.validate_envelope(raw, repo_root=repo_root)
        decision = classify(envelope, repo_root=repo_root)
    except Exception as exc:
        decision = Decision(ACTION_REJECT, f"malformed envelope: {exc}")

    moved_to = None
    if not dry_run:
        moved_to = env.move_envelope_file(
            path, repo_root=repo_root, queue=queue_for_action(decision.action)
        )
        if write_log:
            env.append_jsonl(
                log_path(repo_root),
                decision_record(
                    envelope_path=path,
                    envelope=envelope,
                    decision=decision,
                    moved_to=moved_to,
                    repo_root=repo_root,
                ),
            )
    return {
        "path": str(path),
        "envelope_id": envelope.get("id") if envelope else None,
        "action": decision.action,
        "reason": decision.reason,
        "moved_to": display_path(moved_to, repo_root=repo_root) if moved_to else None,
    }


def pending_files(repo_root: Path) -> list[Path]:
    queue = env.proposed_dir(repo_root, "pending")
    if not queue.exists():
        return []
    return sorted(queue.glob("*.json"))


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Classify pending lesson envelopes.")
    parser.add_argument("--file", type=Path, help="Classify one envelope file.")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Classify all files in system/proposed/pending/.",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--no-log",
        action="store_true",
        help="Do not append to system/curator/log.jsonl.",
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

    if bool(args.file) == bool(args.all):
        print("classifier.py: pass exactly one of --file or --all", file=stderr)
        return 2

    paths = [args.file] if args.file else pending_files(root)
    results = [
        process_file(
            path,
            repo_root=root,
            dry_run=args.dry_run,
            write_log=not args.no_log,
        )
        for path in paths
    ]
    print(json.dumps(results, indent=2), file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

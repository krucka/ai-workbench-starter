"""One-call knowledge loop: collect -> classify -> absorb -> index -> digest.

Collectors only run when their source is given (a git revision selector, a
transcript); classification and absorption always run over whatever is
queued. The curator's rubric-gated policy decides what flows on its own and
what waits in ``system/proposed/needs-review/`` for the owner; this runner
adds no policy of its own.

CLI::

    python system/loop.py                                   # classify + absorb queued work
    python system/loop.py --since-ref origin/main --default-scope project:onboarding
    python system/loop.py --transcript <session.jsonl>
    python system/loop.py --siblings                        # other repos' Lesson: trailers -> this hub
    python system/loop.py --since-ref origin/main --siblings
    python system/loop.py --dry-run                         # report, touch nothing

``--siblings`` sweeps the checkouts listed in ``system/reflect/sibling_repos.json``
into THIS repo's pending queue (the same revision flags apply to each sibling
on its own; no revision flags means full history, which the dedup cursor
makes safe). It is never implied by a revision selector alone.

Exit code 0 even when envelopes escalate (that is the loop working); non-zero
only on hard errors (bad revision, unreadable file, ...).
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
import sys
from pathlib import Path
from typing import Any, Sequence

try:
    from system import envelope as env
    from system import scaffold, turn
    from system.absorb import writer
    from system.curator import classifier
    from system.digest import weekly
    from system.reflect import from_agent_session, from_git_commit, from_marks, unfiled
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from system import envelope as env
    from system import scaffold, turn
    from system.absorb import writer
    from system.curator import classifier
    from system.digest import weekly
    from system.reflect import from_agent_session, from_git_commit, from_marks, unfiled


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[1]


def run_loop(
    *,
    repo_root: Path,
    since_ref: str | None = None,
    rev_range: str | None = None,
    max_count: int | None = None,
    default_scope: str | None = None,
    pr_hint: int | None = None,
    transcript: Path | None = None,
    dry_run: bool = False,
    siblings: bool = False,
    sibling_registry: Sequence[from_git_commit.SiblingRepo] | None = None,
    mine: bool = False,
    offline: bool = False,
    stderr: Any = sys.stderr,
) -> dict[str, Any]:
    with nullcontext() if dry_run else turn.taken(repo_root, mine=mine, offline=offline):
        return _run_loop_locked(
            repo_root=repo_root,
            since_ref=since_ref,
            rev_range=rev_range,
            max_count=max_count,
            default_scope=default_scope,
            pr_hint=pr_hint,
            transcript=transcript,
            dry_run=dry_run,
            siblings=siblings,
            sibling_registry=sibling_registry,
            stderr=stderr,
        )


def _run_loop_locked(
    *,
    repo_root: Path,
    since_ref: str | None = None,
    rev_range: str | None = None,
    max_count: int | None = None,
    default_scope: str | None = None,
    pr_hint: int | None = None,
    transcript: Path | None = None,
    dry_run: bool = False,
    siblings: bool = False,
    sibling_registry: Sequence[from_git_commit.SiblingRepo] | None = None,
    stderr: Any = sys.stderr,
) -> dict[str, Any]:
    started_at = env.utc_now_iso()
    summary: dict[str, Any] = {
        "started_at": started_at,
        "policy": classifier.rubric_policy(repo_root) or "bootstrap",
        "dry_run": dry_run,
    }

    # 1. Collect: each collector only when its source was given.
    collected: dict[str, Any] = {}
    if rev_range or since_ref or max_count is not None:
        collected["git_commits"] = from_git_commit.harvest(
            repo_root=repo_root,
            rev_range=rev_range,
            since_ref=since_ref,
            max_count=max_count,
            default_scope=default_scope,
            pr_hint=pr_hint,
            dry_run=dry_run,
        )
    if siblings:
        # Registry sweep into this hub. Same revision selectors, applied to
        # each sibling on its own; --pr never applies (it is one repo's PR).
        sources = from_git_commit.resolve_sources(
            hub_root=repo_root, siblings=True, registry=sibling_registry
        )
        collected["git_commit_siblings"] = from_git_commit.harvest_sources(
            repo_root=repo_root,
            sources=sources,
            rev_range=rev_range,
            since_ref=since_ref,
            max_count=max_count,
            default_scope=default_scope,
            pr_hint=None,
            dry_run=dry_run,
            registry=sibling_registry,
            stderr=stderr,
        )
    if transcript is not None:
        collected["agent_session"] = from_agent_session.harvest(
            transcript,
            repo_root=repo_root,
            default_scope=default_scope,
            dry_run=dry_run,
        )
    collected["marks"] = from_marks.harvest(repo_root=repo_root, dry_run=dry_run)
    summary["collected"] = collected

    # 2. Classify everything pending.
    decisions = [
        classifier.process_file(path, repo_root=repo_root, dry_run=dry_run)
        for path in classifier.pending_files(repo_root)
    ]
    summary["classified"] = {
        "total": len(decisions),
        "auto_accept": sum(1 for d in decisions if d["action"] == "auto_accept"),
        "escalate": sum(1 for d in decisions if d["action"] == "escalate"),
        "auto_reject": sum(1 for d in decisions if d["action"] == "auto_reject"),
        "decisions": decisions,
    }

    # 3. Absorb everything accepted (dry_run: preflight only, files stay put).
    absorptions = [
        writer.absorb_file(path, repo_root=repo_root, dry_run=dry_run)
        for path in writer.accepted_files(repo_root)
    ]
    changed = sum(1 for a in absorptions if a.get("changed") is True)
    summary["absorbed"] = {
        "total": len(absorptions),
        "changed": changed,
        "results": absorptions,
    }

    # 4. Keep the knowledge map's lesson counts current.
    summary["index_changed"] = (
        scaffold.refresh_index(repo_root) if (changed and not dry_run) else False
    )

    # 5. Audit merged Lesson: trailers on main that no harvest has taken in.
    summary["unfiled"] = unfiled.find(repo_root)
    if note := unfiled.summary(summary["unfiled"]):
        print(f"loop.py: {note}", file=stderr)

    # 6. Digest of this run's window: the audit record.
    summary["digest"] = weekly.summarize(repo_root, since=started_at)
    return summary


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the knowledge loop: collect, classify, absorb, digest."
    )
    parser.add_argument("--since-ref", help="Harvest commits in <ref>..HEAD.")
    parser.add_argument("--rev-range", help="Explicit git revision range (A..B).")
    parser.add_argument("--max-count", type=int, help="Harvest the last N commits.")
    parser.add_argument(
        "--default-scope",
        help="Fallback lesson scope for the git/transcript collectors.",
    )
    parser.add_argument(
        "--pr", type=int, help="PR number hint for pre-merge branch harvests."
    )
    parser.add_argument(
        "--transcript", type=Path, help="Session transcript JSONL to harvest."
    )
    parser.add_argument(
        "--siblings",
        action="store_true",
        help=(
            "Also harvest Lesson: trailers from the sibling checkouts in "
            "system/reflect/sibling_repos.json into this hub (revision flags "
            "apply per sibling; --pr does not; missing siblings are skipped)."
        ),
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--mine",
        action="store_true",
        help="On main, allow running while uncommitted harvest changes from your own session wait.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip fetching origin/main before harvesting on main.",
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
        summary = run_loop(
            repo_root=root,
            since_ref=args.since_ref,
            rev_range=args.rev_range,
            max_count=args.max_count,
            default_scope=args.default_scope,
            pr_hint=args.pr,
            transcript=args.transcript,
            dry_run=args.dry_run,
            siblings=args.siblings,
            mine=args.mine,
            offline=args.offline,
            stderr=stderr,
        )
    except turn.NotNow as exc:
        print(f"loop.py: {exc}", file=stderr)
        return turn.EXIT
    except (env.EnvelopeError, writer.AbsorbError, OSError) as exc:
        print(f"loop.py: {exc}", file=stderr)
        return 2
    print(json.dumps(summary, indent=2), file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

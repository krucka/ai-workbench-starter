"""Opt-in session hook: harvest lessons when an agent session stops.

Claude Code hooks pass a JSON event on stdin that includes ``transcript_path``.
This driver:

  1. harvests inline ``[[lesson: ...]]`` markers from that transcript;
  2. harvests ``Lesson:`` commit trailers from the commits on this branch
     (since its merge-base with ``origin/main``, or ``main``; with no
     merge-base, the last 20 commits).

It only fills ``system/proposed/pending/``. It never classifies or absorbs:
``python system/loop.py`` lands the knowledge, under the curator's policy.

It is BEST-EFFORT: every step is wrapped, and it always exits 0, so it can
never block a session from ending. It is OPT-IN: nothing runs it until you add
it to ``.claude/settings.json`` (see ``docs/knowledge-loop.md``).

Scope for markers and trailers that name none: ``--default-scope`` or the
``WORKBENCH_DEFAULT_SCOPE`` environment variable. With neither, such lessons
are skipped rather than guessed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

try:
    from system.reflect import from_agent_session, from_git_commit
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system.reflect import from_agent_session, from_git_commit


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[2]


def _warn(stderr: Any, message: str) -> None:
    print(f"run_collectors.py: {message}", file=stderr)


def read_event(stdin: Any) -> dict[str, Any]:
    try:
        raw = stdin.read()
    except (OSError, ValueError):
        return {}
    if not raw or not raw.strip():
        return {}
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return event if isinstance(event, dict) else {}


def merge_base(repo_root: Path, runner: Any = subprocess.run) -> str | None:
    for ref in ("origin/main", "main"):
        try:
            done = runner(
                ["git", "-C", str(repo_root), "merge-base", "HEAD", ref],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
        except OSError:
            return None
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout.strip()
    return None


def run(
    *,
    repo_root: Path,
    event: dict[str, Any],
    default_scope: str | None,
    stderr: Any = sys.stderr,
    runner: Any = subprocess.run,
) -> dict[str, Any]:
    report: dict[str, Any] = {}

    transcript = event.get("transcript_path")
    if isinstance(transcript, str) and transcript and Path(transcript).exists():
        try:
            report["agent_session"] = from_agent_session.harvest(
                Path(transcript), repo_root=repo_root, default_scope=default_scope
            )
        except Exception as exc:  # best-effort: never block the session
            _warn(stderr, f"session-marker harvest failed: {exc}")
    else:
        report["agent_session"] = "skipped: no transcript_path"

    try:
        base = merge_base(repo_root, runner=runner)
        if base:
            report["git_commits"] = from_git_commit.harvest(
                repo_root=repo_root,
                rev_range=f"{base}..HEAD",
                default_scope=default_scope,
                runner=runner,
            )
        else:
            report["git_commits"] = from_git_commit.harvest(
                repo_root=repo_root,
                max_count=20,
                default_scope=default_scope,
                runner=runner,
            )
    except Exception as exc:  # best-effort: never block the session
        _warn(stderr, f"commit-trailer harvest failed: {exc}")
    return report


def main(
    argv: Sequence[str] | None = None,
    *,
    repo_root: Path | None = None,
    stdin: Any = sys.stdin,
    stdout: Any = sys.stdout,
    stderr: Any = sys.stderr,
) -> int:
    try:
        parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
        parser.add_argument("--default-scope", help="Fallback lesson scope.")
        args = parser.parse_args(argv)
        scope = args.default_scope or os.environ.get("WORKBENCH_DEFAULT_SCOPE") or None
        report = run(
            repo_root=repo_root or repo_root_from_file(),
            event=read_event(stdin),
            default_scope=scope,
            stderr=stderr,
        )
        print(json.dumps(report, indent=2, default=str), file=stdout)
    except SystemExit:
        pass  # argparse error: already printed; still never block the session
    except Exception as exc:
        _warn(stderr, f"unexpected error (ignored): {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

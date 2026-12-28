"""One harvest at a time, and none from a checkout of ``main`` that is behind origin.

A harvest spans more than the loop's few seconds: after ``loop.py`` writes under
``knowledge/``, its session reviews and commits those changes. ``taken`` serializes
harvests in a checkout so two concurrent sessions never overwrite each other's files:

- OS file lock on ``system/proposed/.loop.lock`` (auto-released on process exit);
- on ``main``, refuses (exit 3) while another session's harvest waits uncommitted, unless
  ``--mine`` is passed or the same session ran the last turn;
- on ``main``, when an ``origin`` remote is configured (and not ``offline``), fetches
  ``origin/main`` quietly and refuses while the checkout is behind. Local-only workbenches
  with no remote skip the remote check automatically.

On a task branch or in a separate worktree, only the OS file lock applies.
"""

from __future__ import annotations

import errno
import json
import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from io import FileIO
from pathlib import Path
from typing import Any

from system import location
from system.brain import log

EXIT = 3
LOCK = "system/proposed/.loop.lock"
_HARVEST = ("knowledge", "system/absorb/log.jsonl", "system/curator/log.jsonl")
_BYTE = 1 << 30
_SSH = re.compile(r"^(?:ssh://)?git@(?:ssh\.)?github\.com(?::\d+)?[:/](.+)$")


class NotNow(Exception):
    """This run did not start. The message says why, and what to do."""


if os.name == "nt":
    import msvcrt

    def _lock(file: FileIO, how: int = msvcrt.LK_NBLCK) -> None:
        file.seek(_BYTE)
        msvcrt.locking(file.fileno(), how, 1)

    def _unlock(file: FileIO) -> None:
        _lock(file, msvcrt.LK_UNLCK)

else:
    import fcntl

    def _lock(file: FileIO) -> None:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(file: FileIO) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)


def _git(folder: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    command = ["git", "-C", str(folder), *arguments]
    env = {
        **location.git_environment(),
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
        "GIT_OPTIONAL_LOCKS": "0",
        "LC_ALL": "C",
    }
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        return subprocess.CompletedProcess(command, 1, "", str(exc))


def _why(failed: subprocess.CompletedProcess[str]) -> str:
    lines = failed.stderr.strip().splitlines() or [f"git ended with {failed.returncode}"]
    return next((line for line in lines if line.startswith(("fatal:", "error:"))), lines[0])


@contextmanager
def alone(repo_root: Path) -> Iterator[FileIO]:
    """Keep every other loop/writer out of this checkout until the block ends."""
    path = repo_root / LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileIO(os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o644), "r+") as file:
        try:
            _lock(file)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            raise NotNow("another harvest is running in this checkout. Wait for it to finish.") from exc
        try:
            yield file
        finally:
            _unlock(file)


def _last(file: FileIO) -> dict[str, Any]:
    file.seek(0)
    try:
        last = json.loads(file.read())
    except ValueError:
        return {}
    return last if isinstance(last, dict) else {}


def _nobody_waits(repo_root: Path, last: dict[str, Any], me: dict[str, Any]) -> None:
    status = _git(repo_root, "status", "--porcelain", "--untracked-files=all", "--", *_HARVEST)
    if status.returncode:
        raise NotNow(f"git could not check whether another harvest waits here for its commit: {_why(status)}")
    waiting = status.stdout.splitlines()
    own = me["session"] and all(last.get(name) == value for name, value in me.items())
    if waiting and not own:
        who = " ".join(str(last[name]) for name in ("by", "session") if last.get(name) not in (None, "unknown"))
        ran = f" The loop ran here last at {last['at']}{who and f', for {who}'}." if "at" in last else ""
        raise NotNow(
            f"a harvest waits here for its commit: {len(waiting)} changed file(s), {waiting[0][3:]} among them.{ran}"
            " Commit or wait for that harvest first, and leave those files as they are."
            " If they are from your own harvest, add --mine."
        )


def _https(origin: str) -> str:
    ssh = _SSH.match(origin)
    return f"https://github.com/{ssh.group(1)}" if ssh else origin


def _not_behind(repo_root: Path) -> None:
    origin = _git(repo_root, "remote", "get-url", "origin").stdout.strip()
    if not origin:
        return  # local-only repository has no remote to fall behind
    asked = _git(
        repo_root,
        "-c",
        "http.lowSpeedLimit=1",
        "-c",
        "http.lowSpeedTime=20",
        "fetch",
        "--quiet",
        "--no-tags",
        "--no-auto-maintenance",
        "--no-write-fetch-head",
        _https(origin),
        "+refs/heads/main:refs/remotes/origin/main",
    )
    if asked.returncode:
        raise NotNow(f"origin did not answer where main is, and this checkout may be behind. Try again. ({_why(asked)})")
    apart = _git(repo_root, "rev-list", "--left-right", "--count", "HEAD...refs/remotes/origin/main")
    if apart.returncode:
        raise NotNow(f"git could not check whether this checkout is behind origin/main: {_why(apart)}")
    ahead, behind = map(int, apart.stdout.split())
    if behind:
        raise NotNow(
            f"this checkout is behind origin/main by {behind} commit(s)"
            + (
                f" and has {ahead} commit(s) origin lacks. Reconcile and push before harvesting."
                if ahead
                else ". Bring it up to date first: git merge --ff-only origin/main"
            )
        )


def _on_main(repo_root: Path) -> bool:
    branch = _git(repo_root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch.returncode not in (0, 1) and "not a git repository" not in branch.stderr:
        raise NotNow(f"git could not check whether this is main: {_why(branch)}")
    return branch.stdout.strip() == "main"


@contextmanager
def taken(repo_root: Path, *, mine: bool = False, offline: bool = False) -> Iterator[None]:
    """Serialize one harvest turn, or raise ``NotNow``."""
    with alone(repo_root) as file:
        if _on_main(repo_root):
            session = os.environ.get("CLAUDE_CODE_SESSION_ID")
            head = _git(repo_root, "rev-parse", "--verify", "--quiet", "HEAD").stdout.strip()
            if head:
                me = {"by": log.asker(None), "session": session, "head": head}
                if not mine:
                    _nobody_waits(repo_root, _last(file), me)
                if not offline:
                    _not_behind(repo_root)
                file.seek(0)
                file.truncate()
                file.write(json.dumps({**me, "at": f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}"}).encode())
        yield

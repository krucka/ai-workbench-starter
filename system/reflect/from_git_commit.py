"""Collector: turn ``Lesson:`` commit trailers into lesson envelopes.

Convention (deterministic, no model call). Add trailer lines to a commit
message footer to capture a lesson the moment you commit the work that taught
it::

    <subject>

    <body>

    Lesson: The CRM API pages at 100 records; pass the cursor, not an offset.
    Scope: program:crm
    LessonType: api-reference

    Agent: Claude
    Session: 2026-06-09
    Scope: <attribution scope>

Trailer keys (case-insensitive on the key):

  - ``Lesson:`` (required, repeatable): the lesson text. Each ``Lesson:``
    trailer produces one envelope. The text becomes both the envelope claim
    and (with a small wrapper) the markdown appended to ``knowledge/``.
  - ``Scope:`` (optional): ``program:<name>`` / ``project:<name>`` /
    ``domain:<name>``.
  - ``LessonType:`` (optional): ``api-reference`` | ``pattern`` | ``failure``
    | ``meta``. Defaults to ``pattern``.

Per-lesson grouping (squash-merge bodies): a squash merge concatenates every
branch commit's message, so one body can carry SEVERAL ``Lesson:`` blocks with
different scopes and types, interleaved with free-form attribution ``Scope:``
trailers (see ``docs/agent-attribution.md``). Trailers are therefore resolved
PER LESSON, not per commit:

  - A ``Scope:``/``LessonType:`` line attaches to the ``Lesson:`` above it
    within the same contiguous trailer block; trailer lines above the first
    ``Lesson:`` act as leading defaults, and a block carrying exactly one
    distinct ``Scope:``/``LessonType:`` value shares it with every lesson in
    the block (the ``Lesson; Lesson; Scope; LessonType`` shape).
  - A ``Scope:`` whose value is not a valid lesson scope (the free-form
    attribution spelling) is ignored for routing at every level.
  - Fallback chain per lesson: own/block scope -> first VALID ``Scope:``
    anywhere in the commit -> ``--default-scope`` -> skip that lesson.
  - Prose guard: a ``Lesson:`` line PRECEDED by prose is a mid-paragraph
    wrap that merely mentions the convention; it is skipped and counted in
    ``skipped_prose``. A real ``Lesson:`` (preceded by a blank line, a
    trailer, or the start of the body) absorbs immediately following
    non-trailer lines as its wrapped continuation.

Routing (destination derived from scope + type):
  - ``failure``       -> ``<scope-dir>/failures.md`` (content gets a ``### `` header)
  - ``api-reference`` -> ``<scope-dir>/api-reference.md``
  - ``pattern``/``meta`` -> ``<scope-dir>/patterns/lessons-from-commits.md``
    (program scope) / ``<scope-dir>/lessons-from-commits.md`` (project scope)
  - a domain is a single file (``knowledge/domains/<name>.md``), so every type
    lands there.

Machine-harvested envelopes are ALWAYS ``operation='append'`` +
``confidence='low'``: a harvested lesson is unverified until someone promotes
it with evidence.

Durable citations: a branch commit's SHA becomes unreachable once its PR is
squash-merged and the branch deleted, so a bare ``commit <sha>`` citation in
``knowledge/`` is a dead evidence trail. The emitted content leads with what
survives the squash (the commit SUBJECT and the lesson text) and adds the PR
number when it can:

  - subject ends in ``(#NN)`` -> it IS the squash-merge commit on main; cite
    ``PR #NN`` and treat the SHA as durable.
  - ``--pr NN`` given -> cite "branch commit ``<shortsha>``, superseded when
    PR #NN squash-merges" (use when harvesting a branch whose PR is open).
  - neither -> label the SHA a branch commit that may not survive a
    squash-merge and point at the subject as the locator.

Prefer harvesting AFTER the merge from ``origin/main``: the squash commit
carries the trailers and both its SHA and its ``(#NN)`` suffix are durable.
The content-hash dedup below makes that re-harvest safe even if the branch was
already harvested before the merge.

Dedup: the gitignored ``system/proposed/.harvested.json`` cursor (keyed
``git:<repo-root>``). Each lesson records TWO hashes: ``<commit_sha>:<idx>``
(so re-running ``git log`` never re-emits) and ``lesson:<scope|type|text>``
(so the same lesson re-appearing under a new SHA, for example inside a
squash-merge commit's concatenated message, is not emitted twice). If the
cursor is lost, the curator's lesson-text duplicate check still rejects a
re-harvested lesson that is already in its destination file.

Attribution: the OLDEST commit carrying a lesson is credited. A stacked PR
(branch B cut from branch A before A merged) can squash-merge with A's whole
message re-listed in B's body, so a newest-first walk would credit A's lessons
to B. Commits are therefore walked oldest-first: ``git log`` runs with
``--date-order`` (no parent listed before all of its children) and the parsed
list is reversed. A wrong credit that already reached ``knowledge/`` is
corrected forward (a supersede, or a dated ``failures.md`` note), never by
re-harvesting.

Cross-repo harvest (other checkouts -> this hub): ``harvest`` splits the
SOURCE checkout (where ``git log`` runs) from the HUB (where envelopes, the
cursor file and validation live). ``repo_root`` is always the hub;
``source_repo`` defaults to it. The cursor key stays ``git:<source-root>`` so
each source dedups its SHAs independently; the ``lesson:`` content hash has NO
repo component, so an identical lesson (text + scope + type) arriving from two
repos is emitted once.

  - Registry ``system/reflect/sibling_repos.json`` (committed) lists each
    sibling's ``name``, ``path`` (hub-relative or absolute) and
    ``default_scope``. A source that matches a registry entry gets that
    default scope (CLI ``--default-scope`` does not override it); an
    unregistered source follows CLI ``--default-scope`` or skips.
  - Non-hub citations are qualified with the registry name: ``<name> PR #NN``
    / ``<name> branch commit `<sha>` ``. Non-hub envelopes carry
    ``source_context.source_repo`` and ``source_context.source_repo_name``.
  - ``--siblings`` sweeps every registry repo (missing / not-git / failed
    ``git log`` -> warn on stderr, skip, continue). ``--source-repo PATH``
    (repeatable) harvests explicit paths (any failure -> exit 2). Neither
    flag -> hub only. ``--pr`` applies only to a single-source run.

CLI::

    python system/reflect/from_git_commit.py --since-ref origin/main
    python system/reflect/from_git_commit.py --max-count 50 --default-scope project:onboarding
    python system/reflect/from_git_commit.py --rev-range A..B --dry-run
    python system/reflect/from_git_commit.py --since-ref origin/main --pr 12
    python system/reflect/from_git_commit.py --siblings --since-ref origin/main
    python system/reflect/from_git_commit.py --source-repo ../another-repo --max-count 50
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

try:
    from system import envelope as env
    from system import location
    from system.reflect import cursor as harvest_cursor
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system import envelope as env
    from system import location
    from system.reflect import cursor as harvest_cursor


SOURCE = "git_commit"
COLLECTOR = "system/reflect/from_git_commit.py"
DEFAULT_TYPE = "pattern"

# Unit separators that never appear in commit text, used to delimit git log
# fields/records so multi-line bodies survive parsing.
_FIELD_SEP = "\x1f"
_RECORD_SEP = "\x1e"

EnvelopeError = env.EnvelopeError

# Committed registry of sibling checkouts (relative to the hub root).
REGISTRY_RELPATH = Path("system") / "reflect" / "sibling_repos.json"


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[2]


# --- sibling-repo registry -----------------------------------------------------


@dataclass(frozen=True)
class SiblingRepo:
    """One registry entry: a sibling checkout the hub may harvest from."""

    name: str
    path: Path  # resolved absolute path (may not exist on this machine)
    default_scope: str


def registry_path(hub_root: Path) -> Path:
    return hub_root / REGISTRY_RELPATH


def load_sibling_registry(
    hub_root: Path, *, path: Path | None = None
) -> list[SiblingRepo]:
    """Load ``sibling_repos.json``; ``path`` overrides the committed location.

    Relative ``path`` values resolve against ``hub_root``. A missing registry
    file yields ``[]``; a malformed one (bad JSON, bad shape, missing keys,
    invalid ``default_scope``, duplicate names) is a hard ``EnvelopeError``.
    """
    reg_path = path or registry_path(hub_root)
    if not reg_path.exists():
        return []
    try:
        data = json.loads(reg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EnvelopeError(f"sibling registry unreadable ({reg_path}): {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("repos"), list):
        raise EnvelopeError(
            f"sibling registry {reg_path} must be an object with a 'repos' list"
        )
    entries: list[SiblingRepo] = []
    seen_names: set[str] = set()
    for idx, raw in enumerate(data["repos"]):
        if not isinstance(raw, dict):
            raise EnvelopeError(f"sibling registry entry #{idx} must be an object")
        try:
            name = env.require_nonempty("name", raw.get("name"))
            rel = env.require_nonempty("path", raw.get("path"))
            scope = env.validate_scope(raw.get("default_scope"))
        except EnvelopeError as exc:
            raise EnvelopeError(f"sibling registry entry #{idx}: {exc}") from exc
        if name in seen_names:
            raise EnvelopeError(f"sibling registry: duplicate name {name!r}")
        seen_names.add(name)
        candidate = Path(rel)
        if not candidate.is_absolute():
            candidate = hub_root / candidate
        entries.append(SiblingRepo(name=name, path=candidate.resolve(), default_scope=scope))
    return entries


def _same_path(a: Path, b: Path) -> bool:
    return a.resolve() == b.resolve()


def find_registry_entry(
    source_repo: Path, registry: Sequence[SiblingRepo]
) -> SiblingRepo | None:
    for entry in registry:
        if _same_path(entry.path, source_repo):
            return entry
    return None


class Commit:
    __slots__ = ("sha", "subject", "body", "trailers")

    def __init__(self, sha: str, subject: str, body: str) -> None:
        self.sha = sha
        self.subject = subject
        self.body = body
        self.trailers = parse_trailers(body)

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"Commit({self.sha[:8]}, lessons={len(self.trailers.get('lesson', []))})"


_TRAILER_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 _-]*):[ \t](.*)$")


def parse_trailers(body: str) -> dict[str, list[str]]:
    """Parse ``Key: value`` trailer lines from a commit body.

    Returns a dict mapping the lowercased, space-stripped key to the list of
    values in document order. Non-trailer lines are ignored. A trailer value
    may not span lines.
    """
    out: dict[str, list[str]] = {}
    for line in body.splitlines():
        match = _TRAILER_RE.match(line)
        if not match:
            continue
        key = match.group(1).strip().lower().replace(" ", "")
        value = match.group(2).strip()
        if not value:
            continue
        out.setdefault(key, []).append(value)
    return out


def parse_lesson_groups(body: str) -> tuple[list[dict[str, str | None]], int]:
    """Group each ``Lesson:`` with its own ``Scope:``/``LessonType:`` lines.

    Squash-merge bodies concatenate several commits' trailers, so a
    commit-level "first Scope wins" rule mis-scopes and mis-types lessons.
    Rules:

      - Trailer lines are read in contiguous blocks (a blank or prose line
        closes the block).
      - Prose vs lesson: a ``Lesson:`` line PRECEDED by prose (non-blank,
        non-trailer) is a mid-paragraph wrap that merely mentions the
        convention; it is skipped and counted. A ``Lesson:`` preceded by a
        blank line, a trailer, or the start of the body is real, and any
        immediately following non-blank non-trailer lines are its WRAPPED
        CONTINUATION (commit editors wrap at ~72 columns; joined with spaces).
      - ``Scope:``/``LessonType:`` after a ``Lesson:`` in the same block
        attach to that lesson (first of each wins).
      - Remaining gaps fill from the block: trailers before the block's
        first ``Lesson:`` act as leading defaults; otherwise, if the block
        carries exactly ONE distinct value for the key, it is shared by
        every lesson in the block (the ``L; L; L; Scope; LessonType`` shape).
        Ambiguous blocks leave the gap for the commit-level/default
        fallbacks.

    Returns ``(groups, skipped_prose)`` where each group is
    ``{"text", "scope", "type"}`` (scope/type may be None).
    """
    lines = body.splitlines()
    blocks: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] | None = None
    skipped_prose = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        match = _TRAILER_RE.match(line)
        if not match:
            current = None
            i += 1
            continue
        key = match.group(1).strip().lower().replace(" ", "")
        value = match.group(2).strip()
        if not value:
            i += 1
            continue
        if key == "lesson":
            prev = lines[i - 1] if i > 0 else ""
            if prev.strip() and not _TRAILER_RE.match(prev):
                skipped_prose += 1
                current = None
                i += 1
                continue
            parts = [value]
            j = i + 1
            while (
                j < len(lines)
                and lines[j].strip()
                and not _TRAILER_RE.match(lines[j])
            ):
                parts.append(lines[j].strip())
                j += 1
            if current is None:
                current = []
                blocks.append(current)
            current.append(("lesson", " ".join(parts)))
            i = j
            continue
        if current is None:
            current = []
            blocks.append(current)
        current.append((key, value))
        i += 1

    groups: list[dict[str, str | None]] = []
    for block in blocks:
        block_groups: list[dict[str, str | None]] = []
        leading: dict[str, str] = {}
        open_group: dict[str, str | None] | None = None
        for key, value in block:
            if key == "lesson":
                open_group = {"text": value, "scope": None, "type": None}
                block_groups.append(open_group)
            elif key == "scope":
                if open_group is not None and open_group["scope"] is None:
                    open_group["scope"] = value
                elif open_group is None:
                    leading.setdefault("scope", value)
            elif key == "lessontype":
                if open_group is not None and open_group["type"] is None:
                    open_group["type"] = value
                elif open_group is None:
                    leading.setdefault("lessontype", value)
        scope_values = [v for k, v in block if k == "scope"]
        type_values = [v for k, v in block if k == "lessontype"]
        shared_scope = leading.get("scope") or (
            scope_values[0]
            if scope_values and len(set(scope_values)) == 1
            else None
        )
        shared_type = leading.get("lessontype") or (
            type_values[0]
            if type_values and len(set(type_values)) == 1
            else None
        )
        for group in block_groups:
            if group["scope"] is None:
                group["scope"] = shared_scope
            if group["type"] is None:
                group["type"] = shared_type
        groups.extend(block_groups)
    return groups, skipped_prose


def run_git_log(
    *,
    repo_root: Path,
    rev_range: str | None,
    since_ref: str | None,
    max_count: int | None,
    runner: Any = subprocess.run,
) -> str:
    """Return raw ``git log`` output using separator-delimited fields.

    Newest-first, as git emits it. ``--date-order`` pins the one property the
    oldest-first attribution walk in :func:`harvest` relies on: no parent is
    listed before all of its children, so reversing the list never credits a
    descendant ahead of an ancestor that carries the same lesson.
    """
    fmt = _FIELD_SEP.join(["%H", "%s", "%b"]) + _RECORD_SEP
    cmd = ["git", "-C", str(repo_root), "log", "--date-order", f"--format={fmt}"]
    if max_count is not None:
        cmd.append(f"--max-count={max_count}")
    if rev_range:
        cmd.append(rev_range)
    elif since_ref:
        cmd.append(f"{since_ref}..HEAD")
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
    }
    if runner is subprocess.run:
        kwargs["env"] = location.git_environment()
    completed = runner(cmd, **kwargs)
    if completed.returncode != 0:
        raise EnvelopeError(
            f"git log failed (exit {completed.returncode}): "
            f"{(completed.stderr or '').strip()}"
        )
    return completed.stdout


def parse_git_log(output: str) -> list[Commit]:
    commits: list[Commit] = []
    for record in output.split(_RECORD_SEP):
        record = record.strip("\n")
        if not record.strip():
            continue
        fields = record.split(_FIELD_SEP)
        if len(fields) < 2:
            continue
        sha = fields[0].strip()
        subject = fields[1] if len(fields) > 1 else ""
        body = fields[2] if len(fields) > 2 else ""
        if not sha:
            continue
        commits.append(Commit(sha=sha, subject=subject.strip(), body=body))
    return commits


def _valid_scope_or_none(candidate: str | None) -> str | None:
    if not candidate:
        return None
    try:
        return env.validate_scope(candidate)
    except EnvelopeError:
        # Free-form attribution Scope: is never a routing scope.
        return None


def resolve_scope_for_group(
    group_scope: str | None, commit: Commit, *, default_scope: str | None
) -> str | None:
    """Per-lesson scope: own/block -> first valid in commit -> default -> None."""
    own = _valid_scope_or_none(group_scope)
    if own:
        return own
    for candidate in commit.trailers.get("scope", []):
        commit_level = _valid_scope_or_none(candidate)
        if commit_level:
            return commit_level
    if default_scope:
        return env.validate_scope(default_scope)
    return None


def resolve_type_for_group(group_type: str | None) -> str:
    if group_type:
        candidate = group_type.strip().lower()
        if candidate in env.LESSON_TYPES:
            return candidate
    return DEFAULT_TYPE


def scope_dir(scope: str) -> str:
    kind, name = scope.split(":", 1)
    if kind == "program":
        return f"knowledge/programs/{name}"
    if kind == "project":
        return f"knowledge/projects/{name}"
    return "knowledge/domains"


def destination_for(scope: str, lesson_type: str) -> str:
    """Knowledge file a harvested lesson of this scope and type lands in.

    Program and project scopes route failure/api-reference lessons to their
    canonical files (the absorber creates a missing one on first append). A
    domain is a single ``knowledge/domains/<name>.md`` file, so every type
    lands there.
    """
    base = scope_dir(scope)
    kind = scope.split(":", 1)[0]
    if lesson_type == "failure":
        if kind in ("program", "project"):
            return f"{base}/failures.md"
        return _patterns_dest(scope, base, kind)
    if lesson_type == "api-reference":
        if kind in ("program", "project"):
            return f"{base}/api-reference.md"
        return _patterns_dest(scope, base, kind)
    # pattern / meta
    return _patterns_dest(scope, base, kind)


def _patterns_dest(scope: str, base: str, kind: str) -> str:
    if kind == "program":
        return f"{base}/patterns/lessons-from-commits.md"
    if kind == "project":
        return f"{base}/lessons-from-commits.md"
    # domain scope -> a single domains file matching the scope name
    name = scope.split(":", 1)[1]
    return f"knowledge/domains/{name}.md"


def _slug(value: str, *, max_len: int = 40) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip(".-_").lower()
    return slug[:max_len] or "lesson"


_PR_SUFFIX_RE = re.compile(r"\(#(\d+)\)\s*$")


def pr_number_from_subject(subject: str) -> int | None:
    """PR number from a squash-merge subject like ``fix the thing (#12)``."""
    match = _PR_SUFFIX_RE.search(subject)
    return int(match.group(1)) if match else None


def commit_reference(
    commit: Commit, *, pr_hint: int | None, source_name: str | None = None
) -> tuple[str, str, int | None]:
    """Return ``(short_ref, source_line, pr_number)`` durable citation parts.

    Branch SHAs die when a PR is squash-merged and the branch deleted, so a
    bare SHA is never the primary citation. The commit subject and lesson text
    always survive the squash; the PR number is added when derivable, from the
    subject's ``(#NN)`` squash suffix (which also marks the SHA itself as
    durable) or from an explicit ``--pr`` hint.

    ``source_name`` (non-hub sources only) qualifies every reference so a
    ``PR #NN`` from another repo is never mistaken for a hub PR.
    """
    short_sha = commit.sha[:8]
    q = f"{source_name} " if source_name else ""
    pr = pr_number_from_subject(commit.subject)
    if pr is not None:
        return (
            f"{q}PR #{pr}",
            f"{q}PR #{pr} (squash-merge commit `{short_sha}`).",
            pr,
        )
    if pr_hint is not None:
        return (
            f"{q}PR #{pr_hint}",
            f"{q}branch commit `{short_sha}`, superseded when {q}PR #{pr_hint} "
            "squash-merges; cite the PR and the commit subject above.",
            pr_hint,
        )
    return (
        f"{q}commit {short_sha}",
        f"{q}branch commit `{short_sha}`; the SHA may be unreachable after a "
        "squash-merge, so locate this lesson by the commit subject above or "
        "the merging PR.",
        None,
    )


def lesson_content_hash(*, scope: str, lesson_type: str, text: str) -> str:
    """Content-based dedup key, stable across SHAs.

    A lesson harvested from a branch commit reappears verbatim inside the
    squash-merge commit's concatenated message under a NEW sha, so the
    ``<sha>:<idx>`` key alone would re-emit it on a post-merge harvest.
    Keyed on scope + type + normalized text, so "the same lesson routed to the
    same place" is emitted once.
    """
    normalized = " ".join(text.split()).lower()
    digest = hashlib.sha256(
        f"{scope}|{lesson_type}|{normalized}".encode("utf-8")
    ).hexdigest()
    return f"lesson:{digest[:16]}"


def _commit_date(commit: Commit) -> str:
    # The harvest date, which is when the lesson entered the pipeline.
    return env.utc_now_iso()[:10]


def build_content(
    *,
    lesson_text: str,
    lesson_type: str,
    commit: Commit,
    date: str,
    pr_hint: int | None = None,
    source_name: str | None = None,
) -> str:
    short_ref, source_line, _ = commit_reference(
        commit, pr_hint=pr_hint, source_name=source_name
    )
    # Non-hub sources name the repo in the locator prose too.
    origin = f"{source_name} commit" if source_name else "commit"
    if lesson_type == "failure":
        header = f"### {date} — {harvest_cursor.truncate(lesson_text, 80)} ({short_ref})"
        return "\n".join(
            [
                header,
                "",
                f"**Context:** harvested by `{COLLECTOR}` from {origin} "
                f'"{commit.subject}".',
                f"**Lesson:** {lesson_text}",
                "**Outcome:** unverified; captured from a commit trailer. Confirm "
                "and promote (or supersede) before relying on it.",
                "**Confidence:** low (machine-harvested from a commit trailer).",
                f"**Source:** {source_line}",
            ]
        )
    # api-reference / pattern / meta share a section shape.
    return "\n".join(
        [
            f"## {harvest_cursor.truncate(lesson_text, 70)} ({short_ref}, unverified)",
            "",
            f"Harvested by `{COLLECTOR}` from {origin} "
            f'"{commit.subject}". **Not yet validated**: promote with a '
            "test or evidence citation once confirmed.",
            "",
            f"- **Lesson:** {lesson_text}",
            f"- **Type:** {lesson_type}",
            f"- **Source:** {source_line}",
            "- **Confidence:** low (harvested from a commit trailer).",
        ]
    )


def build_envelopes_for_commit(
    commit: Commit,
    *,
    repo_root: Path,
    default_scope: str | None,
    pr_hint: int | None = None,
    source_repo: Path | None = None,
    source_name: str | None = None,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Return (sha_hash, content_hash, envelope) tuples per ``Lesson:`` trailer.

    Scope/type resolve PER LESSON via :func:`parse_lesson_groups`. Lessons
    with no resolvable scope (and prose-suspect ``Lesson:`` lines) are skipped
    individually; a commit with no harvestable lesson returns [].

    ``repo_root`` is the HUB (validation target). ``source_repo`` /
    ``source_name`` are set only when the commit came from a non-hub checkout:
    they land on ``source_context`` and qualify the citations.
    """
    groups, _ = parse_lesson_groups(commit.body)
    if not groups:
        return []
    date = _commit_date(commit)
    short_ref, _, pr = commit_reference(
        commit, pr_hint=pr_hint, source_name=source_name
    )

    results: list[tuple[str, str, dict[str, Any]]] = []
    for idx, group in enumerate(groups):
        text = (group["text"] or "").strip()
        if not text:
            continue
        scope = resolve_scope_for_group(
            group["scope"], commit, default_scope=default_scope
        )
        if scope is None:
            continue
        lesson_type = resolve_type_for_group(group["type"])
        destination = destination_for(scope, lesson_type)
        content = build_content(
            lesson_text=text,
            lesson_type=lesson_type,
            commit=commit,
            date=date,
            pr_hint=pr_hint,
            source_name=source_name,
        )
        context: dict[str, Any] = {
            "collector": COLLECTOR,
            "captured_at": env.utc_now_iso(),
            "reference": commit.sha,
            "commit_sha": commit.sha,
            "commit_subject": commit.subject,
            "lesson_index": idx,
            "lesson_text": text,
        }
        if pr is not None:
            context["pr_number"] = pr
        if source_repo is not None:
            # Non-hub provenance. Hub envelopes omit both keys.
            context["source_repo"] = str(source_repo.resolve())
            context["source_repo_name"] = source_name or source_repo.resolve().name
        envelope = {
            "id": str(uuid.uuid4()),
            "source": SOURCE,
            "source_context": context,
            "proposed_lesson": {
                "claim": env.require_nonempty("claim", harvest_cursor.truncate(text, 200)),
                "evidence": env.require_nonempty(
                    "evidence",
                    f"Commit trailer 'Lesson:' on \"{commit.subject}\" "
                    f"({short_ref}): {text}",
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
        checked = env.validate_envelope(envelope, repo_root=repo_root)
        results.append(
            (
                f"{commit.sha}:{idx}",
                lesson_content_hash(scope=scope, lesson_type=lesson_type, text=text),
                checked,
            )
        )
    return results


def envelope_filename(envelope: dict[str, Any]) -> str:
    captured = str(envelope["source_context"]["captured_at"])
    timestamp = re.sub(r"[^0-9TZ]", "", captured)
    short_id = str(envelope["id"]).split("-")[0]
    claim_slug = _slug(str(envelope["proposed_lesson"]["claim"]))
    return f"{timestamp}_gitlesson-{claim_slug}_{short_id}.json"


def harvest(
    *,
    repo_root: Path,
    rev_range: str | None = None,
    since_ref: str | None = None,
    max_count: int | None = None,
    default_scope: str | None = None,
    pr_hint: int | None = None,
    dry_run: bool = False,
    runner: Any = subprocess.run,
    source_repo: Path | None = None,
    source_name: str | None = None,
    registry: Sequence[SiblingRepo] | None = None,
) -> dict[str, Any]:
    """Harvest ``Lesson:`` trailers from ``source_repo`` into hub ``repo_root``.

    ``repo_root`` is the HUB: envelopes are written under its
    ``system/proposed/pending/``, the cursor is its gitignored
    ``system/proposed/.harvested.json`` (keyed ``git:<source-root>``), and
    envelopes validate against it. ``source_repo`` is where ``git log`` runs;
    it defaults to the hub.

    Commits are walked oldest-first, so when several commits in the range
    carry the same lesson the earliest one is credited; later re-listings only
    add their SHA to the cursor.

    For a non-hub source, ``default_scope`` comes from the sibling registry
    when the source matches an entry (the caller's ``default_scope`` does NOT
    override it); otherwise the caller's value applies, and unscoped lessons
    are skipped when neither exists. ``registry`` is ``None`` to load the
    hub's committed file, or an explicit list (tests).
    """
    hub_root = repo_root
    if source_repo is None:
        source_repo = hub_root
    is_hub = _same_path(source_repo, hub_root)

    if not is_hub:
        if not source_repo.is_dir():
            raise EnvelopeError(f"source repo not found: {source_repo}")
        entry = find_registry_entry(
            source_repo,
            load_sibling_registry(hub_root) if registry is None else registry,
        )
        if entry is not None:
            default_scope = entry.default_scope
            if source_name is None:
                source_name = entry.name
        elif source_name is None:
            source_name = source_repo.resolve().name
    else:
        # Hub harvest: never qualify citations, never stamp source keys.
        source_name = None

    output = run_git_log(
        repo_root=source_repo,
        rev_range=rev_range,
        since_ref=since_ref,
        max_count=max_count,
        runner=runner,
    )
    commits = parse_git_log(output)

    cursor = harvest_cursor.load_cursor(hub_root)
    key = f"git:{source_repo.resolve()}"
    seen = set(cursor.get(key, []))
    # Content hashes already recorded for OTHER git sources: an identical
    # lesson (text + scope + type) arriving from a second repo is emitted once.
    # Consulted for dedup only, never copied into this source's cursor list, so
    # per-source SHA dedup stays independent.
    foreign_content = {
        h
        for k, hashes in cursor.items()
        if k.startswith("git:") and k != key
        for h in hashes
        if h.startswith("lesson:")
    }

    written: list[str] = []
    newly_harvested = 0
    cursor_grew = False
    commits_with_lessons = 0
    skipped_no_scope = 0
    skipped_prose = 0

    # Oldest-first: the first commit presenting a lesson wins the content-hash
    # dedup and is the one cited in knowledge/.
    for commit in reversed(commits):
        groups, prose = parse_lesson_groups(commit.body)
        skipped_prose += prose
        if not groups:
            continue
        triples = build_envelopes_for_commit(
            commit,
            repo_root=hub_root,
            default_scope=default_scope,
            pr_hint=pr_hint,
            source_repo=None if is_hub else source_repo,
            source_name=source_name,
        )
        if not triples:
            # Has Lesson: trailers but none with a resolvable scope.
            skipped_no_scope += 1
            continue
        commits_with_lessons += 1
        for sha_hash, content_hash, envelope in triples:
            if sha_hash in seen or content_hash in seen or content_hash in foreign_content:
                # content_hash catches the same lesson under a NEW sha (a
                # post-merge harvest of the squash commit) or the same lesson
                # already harvested from another repo. Record both keys so
                # future runs short-circuit on either.
                seen.add(sha_hash)
                seen.add(content_hash)
                cursor_grew = True
                continue
            if not dry_run:
                path = env.write_envelope_file(
                    envelope,
                    repo_root=hub_root,
                    queue="pending",
                    filename=envelope_filename(envelope),
                )
                written.append(str(path))
            else:
                written.append(f"(dry-run) {envelope['proposed_destination']}")
            newly_harvested += 1
            seen.add(sha_hash)
            seen.add(content_hash)
            cursor_grew = True

    if not dry_run and cursor_grew:
        cursor[key] = sorted(seen)
        harvest_cursor.save_cursor(hub_root, cursor)

    summary: dict[str, Any] = {
        "commits_scanned": len(commits),
        "commits_with_lessons": commits_with_lessons,
        "skipped_no_scope": skipped_no_scope,
        "skipped_prose": skipped_prose,
        "newly_harvested": newly_harvested,
        "written": written,
        "dry_run": dry_run,
    }
    if not is_hub:
        summary["source_repo"] = str(source_repo.resolve())
        summary["source_repo_name"] = source_name
        summary["default_scope"] = default_scope
    return summary


# --- multi-source sweep --------------------------------------------------------


@dataclass(frozen=True)
class SourceSpec:
    """One source to harvest in a sweep.

    ``explicit`` sources (``--source-repo``) fail the run on any error;
    registry-sweep sources (``--siblings``) are skipped with a warning.
    ``default_scope``/``name`` are pre-resolved from the registry when the
    path matches an entry (``harvest`` re-resolves defensively).
    """

    path: Path
    name: str
    default_scope: str | None
    explicit: bool


def resolve_sources(
    *,
    hub_root: Path,
    siblings: bool,
    source_repos: Sequence[str | Path] = (),
    registry: Sequence[SiblingRepo] | None = None,
) -> list[SourceSpec]:
    """Turn ``--siblings`` / ``--source-repo`` into a deduped, ordered source list.

    Relative ``--source-repo`` paths resolve against ``hub_root``. A path given
    explicitly is explicit even if the registry also lists it; a
    ``--siblings`` sweep with an empty or missing registry is an error.
    """
    reg = load_sibling_registry(hub_root) if registry is None else list(registry)
    by_path: dict[Path, SourceSpec] = {}
    if siblings:
        if not reg:
            raise EnvelopeError(
                f"--siblings requested but no sibling registry entries at "
                f"{registry_path(hub_root)}"
            )
        for entry in reg:
            by_path[entry.path] = SourceSpec(
                path=entry.path, name=entry.name,
                default_scope=entry.default_scope, explicit=False,
            )
    for raw in source_repos:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = hub_root / candidate
        resolved = candidate.resolve()
        entry = find_registry_entry(resolved, reg)
        by_path[resolved] = SourceSpec(
            path=resolved,
            name=entry.name if entry else resolved.name,
            default_scope=entry.default_scope if entry else None,
            explicit=True,
        )
    return list(by_path.values())


def harvest_sources(
    *,
    repo_root: Path,
    sources: Sequence[SourceSpec],
    rev_range: str | None = None,
    since_ref: str | None = None,
    max_count: int | None = None,
    default_scope: str | None = None,
    pr_hint: int | None = None,
    dry_run: bool = False,
    runner: Any = subprocess.run,
    registry: Sequence[SiblingRepo] | None = None,
    stderr: Any = sys.stderr,
) -> dict[str, Any]:
    """Harvest several sources into hub ``repo_root``; nested summary.

    Shape::

        {"sources": {<name>: <flat harvest summary>, ...},
         "skipped": [{"name", "path", "reason"}, ...],
         "newly_harvested": <sum>, "written": <concat>, "dry_run": bool}

    Registry-sweep sources that are missing, not a git repo, or fail ``git
    log`` are skipped with a warning on ``stderr``; explicit sources raise
    ``EnvelopeError``. ``pr_hint`` is honored only when exactly one source is
    swept (one PR number is never stamped onto every sibling).
    """
    if len(sources) != 1:
        pr_hint = None
    per_source: dict[str, dict[str, Any]] = {}
    skipped: list[dict[str, str]] = []
    for spec in sources:
        label = spec.name
        if label in per_source or label in {s["name"] for s in skipped}:
            label = f"{spec.name} ({spec.path})"
        # Registry-matched default scope wins; else the CLI/caller value.
        scope = spec.default_scope or default_scope
        try:
            per_source[label] = harvest(
                repo_root=repo_root,
                source_repo=spec.path,
                source_name=spec.name,
                registry=registry,
                rev_range=rev_range,
                since_ref=since_ref,
                max_count=max_count,
                default_scope=scope,
                pr_hint=pr_hint,
                dry_run=dry_run,
                runner=runner,
            )
        except EnvelopeError as exc:
            if spec.explicit:
                raise EnvelopeError(f"source repo {spec.name} ({spec.path}): {exc}") from exc
            print(
                f"from_git_commit.py: skipping sibling {spec.name} ({spec.path}): {exc}",
                file=stderr,
            )
            skipped.append({"name": label, "path": str(spec.path), "reason": str(exc)})
    return {
        "sources": per_source,
        "skipped": skipped,
        "newly_harvested": sum(s["newly_harvested"] for s in per_source.values()),
        "written": [w for s in per_source.values() for w in s["written"]],
        "dry_run": dry_run,
    }


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Harvest 'Lesson:' commit trailers into low-confidence append "
            "envelopes (pending queue)."
        )
    )
    parser.add_argument(
        "--rev-range",
        help="Explicit git revision range (e.g. A..B). Overrides --since-ref.",
    )
    parser.add_argument(
        "--since-ref",
        help="Harvest commits in <ref>..HEAD (e.g. origin/main).",
    )
    parser.add_argument(
        "--max-count",
        type=int,
        help="Limit to the most recent N commits.",
    )
    parser.add_argument(
        "--default-scope",
        help=(
            "Lesson scope to use when a commit has no valid 'Scope:' trailer "
            "(e.g. project:onboarding). Without it, commits lacking a scope are "
            "skipped."
        ),
    )
    parser.add_argument(
        "--pr",
        type=int,
        help=(
            "PR number to cite for commits whose subject lacks a '(#NN)' "
            "squash suffix; use when harvesting a branch whose PR is already "
            "open, so citations survive the squash-merge."
        ),
    )
    parser.add_argument(
        "--siblings",
        action="store_true",
        help=(
            "Harvest every sibling checkout listed in "
            "system/reflect/sibling_repos.json into this hub (missing or "
            "not-a-repo siblings are skipped with a warning). Does NOT "
            "harvest the hub itself."
        ),
    )
    parser.add_argument(
        "--source-repo",
        action="append",
        default=[],
        metavar="PATH",
        help=(
            "Harvest this checkout into the hub (repeatable; hub-relative or "
            "absolute). Unlike --siblings, a missing or non-git path is a hard "
            "error. A registry match supplies the citation name and default "
            "scope; otherwise unscoped lessons follow --default-scope or skip."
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
    runner: Any = subprocess.run,
    registry: Sequence[SiblingRepo] | None = None,
) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    root = repo_root or repo_root_from_file()
    multi_source = bool(args.siblings or args.source_repo)
    try:
        if not multi_source:
            summary = harvest(
                repo_root=root,
                rev_range=args.rev_range,
                since_ref=args.since_ref,
                max_count=args.max_count,
                default_scope=args.default_scope,
                pr_hint=args.pr,
                dry_run=args.dry_run,
                runner=runner,
            )
        else:
            sources = resolve_sources(
                hub_root=root,
                siblings=args.siblings,
                source_repos=args.source_repo,
                registry=registry,
            )
            # --pr only makes sense for ONE source: exactly one --source-repo
            # and no --siblings sweep. Otherwise drop it rather than stamping
            # the same PR onto every sibling.
            single = not args.siblings and len(args.source_repo) == 1
            if args.pr is not None and not single:
                print(
                    "from_git_commit.py: --pr ignored on a multi-source sweep",
                    file=stderr,
                )
            summary = harvest_sources(
                repo_root=root,
                sources=sources,
                rev_range=args.rev_range,
                since_ref=args.since_ref,
                max_count=args.max_count,
                default_scope=args.default_scope,
                pr_hint=args.pr if single else None,
                dry_run=args.dry_run,
                runner=runner,
                registry=registry,
                stderr=stderr,
            )
    except EnvelopeError as exc:
        print(f"from_git_commit.py: {exc}", file=stderr)
        return 2
    print(json.dumps(summary, indent=2), file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

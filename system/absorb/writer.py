"""Absorb accepted lesson envelopes into the knowledge markdown files.

The absorber is the only code that writes lesson content into ``knowledge/``.
It supports three operations: ``append`` (add a block, creating the file if
needed), ``modify`` (update the Source/Confidence cells of rows in an
``api-reference.md``-style table) and ``supersede`` (exact-text replacement).
Every write is recorded in ``system/absorb/log.jsonl``.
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
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from system import envelope as env
    from system import scaffold, turn


class AbsorbError(RuntimeError):
    """Raised when an accepted envelope cannot be safely applied."""


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[2]


def log_path(repo_root: Path) -> Path:
    return repo_root / "system" / "absorb" / "log.jsonl"


def display_path(path: Path, *, repo_root: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo_root.resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


def append_markdown(destination: Path, content: str) -> bool:
    clean_content = content.strip()
    if destination.exists():
        current = destination.read_text(encoding="utf-8")
        if clean_content in current:
            return False
        new_text = current.rstrip() + "\n\n" + clean_content + "\n"
    else:
        # New-file path: parent dirs may not exist yet. By the time the
        # absorber runs, the envelope is in accepted/: the curator already
        # checked that the path matches the lesson's scope.
        destination.parent.mkdir(parents=True, exist_ok=True)
        new_text = clean_content + "\n"
    destination.write_text(new_text, encoding="utf-8", newline="\n")
    return True


_PIPE_PLACEHOLDER = "\x00ESCAPED_PIPE\x00"


def _split_table_row(line: str) -> list[str] | None:
    """Split a `| cell | cell |`-shaped line into stripped cells.

    Honors markdown's escaped pipe convention: a literal ``\\|`` inside a
    cell is NOT a column separator. The escape is preserved verbatim in
    the returned cell strings so a round-trip through
    :func:`_format_table_row` reproduces the original markdown.

    Returns None for lines that don't look like markdown table rows.
    """
    stripped = line.strip()
    if not stripped.startswith("|") or not stripped.endswith("|"):
        return None
    inner = stripped[1:-1]
    inner = inner.replace(r"\|", _PIPE_PLACEHOLDER)
    cells = [cell.strip().replace(_PIPE_PLACEHOLDER, r"\|") for cell in inner.split("|")]
    return cells


def _is_separator_row(cells: list[str]) -> bool:
    """True for separator rows like `| --- | :--- | ---: |`."""
    if not cells:
        return False
    for cell in cells:
        compact = cell.replace(" ", "")
        if not compact:
            return False
        if set(compact) - set("-:"):
            return False
    return True


def _format_table_row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


_MODIFY_HEADER_3COL = ("interface", "new source", "new confidence")
_MODIFY_HEADER_4COL = ("interface", "new interface", "new source", "new confidence")


def _parse_modify_table(content: str) -> list[tuple[str, str | None, str, str]]:
    """Parse the markdown table inside a modify envelope's content.

    Supported shapes (the header row determines which format is used —
    the match is exact-after-strip-and-lowercase to catch malformed
    envelopes early instead of silently misaligning columns)::

        | Interface | New Source | New Confidence |
        |---|---|---|
        | `<key>` | <new source> | <new confidence> |

        | Interface | New Interface | New Source | New Confidence |
        |---|---|---|---|
        | `<key>` | `<new key>` | <new source> | <new confidence> |
        ...

    Prose lines around the table are ignored. Returns a list of
    ``(key, new_key, source, confidence)`` tuples in document order.
    Raises :class:`AbsorbError` on a missing header or a header that
    doesn't match either canonical shape.
    """
    rows: list[tuple[str, str | None, str, str]] = []
    header: tuple[str, ...] | None = None
    seen_separator = False
    for line in content.splitlines():
        cells = _split_table_row(line)
        if cells is None or len(cells) < 3:
            continue
        if _is_separator_row(cells):
            seen_separator = True
            continue
        if not seen_separator:
            # Header row above the separator. Normalize for matching
            # but reject anything that's not a canonical modify header.
            header = tuple(cell.strip().lower() for cell in cells)
            continue
        if header is None:
            raise AbsorbError(
                "modify envelope content has data rows but no header row "
                "above the `|---|` separator"
            )
        if header == _MODIFY_HEADER_3COL:
            rows.append((cells[0], None, cells[1], cells[2]))
        elif header == _MODIFY_HEADER_4COL:
            if len(cells) < 4:
                raise AbsorbError(
                    f"modify envelope row has fewer cells than the "
                    f"4-column header advertises: {cells!r}"
                )
            rows.append((cells[0], cells[1], cells[2], cells[3]))
        else:
            raise AbsorbError(
                f"modify envelope header is not a recognized shape. "
                f"Expected `{' | '.join(_MODIFY_HEADER_3COL)}` or "
                f"`{' | '.join(_MODIFY_HEADER_4COL)}` (case-insensitive); "
                f"got {header!r}"
            )
    return rows


def modify_markdown_table(
    destination: Path, content: str, *, dry_run: bool = False
) -> bool:
    """Apply a `modify` envelope to a markdown table at ``destination``.

    Each data row in the envelope's content (see :func:`_parse_modify_table`
    for the format) is looked up in the destination by its first-column
    key. The matching row's **last two cells** are replaced with the
    new Source + Confidence values from the envelope. If the envelope
    includes a ``New Interface`` column, the destination row's first
    cell is replaced too.

    This implementation targets `api-reference.md`-style 4-column
    tables (`Interface | Signature | Source | Confidence`). It accepts
    tables with more columns as long as the last two are still the
    update targets; the caller is responsible for the schema.

    Returns ``True`` if any row's contents actually changed (idempotent
    when every update was already applied). Raises :class:`AbsorbError`
    on malformed content, missing keys, ambiguous keys, or destination
    rows with fewer than four columns.
    """
    updates = _parse_modify_table(content)
    if not updates:
        raise AbsorbError(
            "modify envelope content has no data rows; expected a "
            "markdown table `| Interface | New Source | New Confidence |` "
            "or `| Interface | New Interface | New Source | New Confidence |`"
        )

    # Reject empty `new_interface` values up front — letting an empty
    # string through would silently wipe the destination row's Interface
    # column when the re-key step runs.
    blank_renames = [
        key for key, new_interface, _, _ in updates
        if new_interface is not None and not new_interface.strip()
    ]
    if blank_renames:
        raise AbsorbError(
            f"modify envelope has blank `New Interface` cells for keys: "
            f"{sorted(blank_renames)}"
        )

    # Catch in-envelope re-key collisions: two rows that both try to
    # rename to the same `new_interface` would silently produce two
    # rows sharing the same Interface key (the destination collision
    # check below only sees the destination's pre-loop state).
    rename_targets: dict[str, list[str]] = {}
    for key, new_interface, _, _ in updates:
        if new_interface is None:
            continue
        rename_targets.setdefault(new_interface, []).append(key)
    in_envelope_collisions = {
        target: keys
        for target, keys in rename_targets.items()
        if len(keys) > 1
    }
    if in_envelope_collisions:
        raise AbsorbError(
            f"modify envelope renames multiple keys to the same target: "
            f"{in_envelope_collisions}"
        )

    text = destination.read_text(encoding="utf-8")
    trailing_newline = text.endswith("\n")
    lines = text.splitlines()

    found_indices: dict[str, list[int]] = {key: [] for key, _, _, _ in updates}
    first_col_indices: dict[str, list[int]] = {}
    for idx, line in enumerate(lines):
        cells = _split_table_row(line)
        if cells is None or _is_separator_row(cells):
            continue
        if not cells:
            continue
        first_col = cells[0]
        first_col_indices.setdefault(first_col, []).append(idx)
        if first_col in found_indices:
            found_indices[first_col].append(idx)

    missing = sorted(key for key, idxs in found_indices.items() if not idxs)
    if missing:
        raise AbsorbError(
            f"modify keys not found in {destination}: {missing}"
        )
    duplicates = {key: idxs for key, idxs in found_indices.items() if len(idxs) > 1}
    if duplicates:
        raise AbsorbError(
            f"modify keys are ambiguous (multiple matches) in {destination}: "
            f"{duplicates}"
        )

    changed = False
    for key, new_interface, new_source, new_confidence in updates:
        line_idx = found_indices[key][0]
        cells = _split_table_row(lines[line_idx]) or []
        if len(cells) < 4:
            raise AbsorbError(
                f"row for {key!r} in {destination} has fewer than 4 columns; "
                f"modify expects `Interface | Signature | Source | Confidence`"
            )
        if new_interface is not None and new_interface != cells[0]:
            existing = [
                idx for idx in first_col_indices.get(new_interface, [])
                if idx != line_idx
            ]
            if existing:
                raise AbsorbError(
                    f"new modify key {new_interface!r} already exists in "
                    f"{destination}: rows {existing}"
                )
        if (
            (new_interface is None or cells[0] == new_interface)
            and cells[-2] == new_source
            and cells[-1] == new_confidence
        ):
            continue
        if new_interface is not None:
            cells[0] = new_interface
        cells[-2] = new_source
        cells[-1] = new_confidence
        lines[line_idx] = _format_table_row(cells)
        changed = True

    if changed and not dry_run:
        new_text = "\n".join(lines)
        if trailing_newline:
            new_text += "\n"
        destination.write_text(new_text, encoding="utf-8", newline="\n")
    return changed


_REPLACE_MARKER = "replace:"
_WITH_MARKER = "with:"


def _parse_replace_blocks(content: str) -> list[tuple[str, str]]:
    """Parse ``Replace:`` / ``with:`` block pairs from supersede content.

    Format (prose around the pairs is ignored — it documents the WHY)::

        Replace:

            <exact old text, each line indented 4 spaces>

        with:

            <exact new text, each line indented 4 spaces>

    Multiple pairs are allowed. Returns ``[(old, new), ...]`` dedented.
    Raises :class:`AbsorbError` on an unterminated pair or an empty side.
    """
    pairs: list[tuple[str, str]] = []
    old_lines: list[str] | None = None
    new_lines: list[str] | None = None

    def _flush() -> None:
        nonlocal old_lines, new_lines
        if old_lines is None and new_lines is None:
            return
        if old_lines is None or new_lines is None:
            raise AbsorbError(
                "supersede content has an unterminated Replace:/with: pair"
            )
        old = "\n".join(old_lines).strip("\n")
        new = "\n".join(new_lines).strip("\n")
        if not old.strip() or not new.strip():
            raise AbsorbError("supersede Replace:/with: blocks must be non-empty")
        if old == new:
            raise AbsorbError("supersede Replace:/with: blocks are identical")
        pairs.append((old, new))
        old_lines = None
        new_lines = None

    collecting: list[str] | None = None
    for line in content.splitlines():
        stripped = line.strip().lower()
        if stripped == _REPLACE_MARKER:
            _flush()
            old_lines = []
            collecting = old_lines
            continue
        if stripped == _WITH_MARKER and old_lines is not None and new_lines is None:
            new_lines = []
            collecting = new_lines
            continue
        if collecting is None:
            continue
        if line.startswith("    "):
            collecting.append(line[4:])
        elif not line.strip():
            # Blank lines inside a block are kept only between indented lines;
            # leading/trailing blanks are stripped by the join+strip above.
            if collecting:
                collecting.append("")
        else:
            # Non-indented prose ends the current block's collection.
            collecting = None
    _flush()
    return pairs


def supersede_markdown(
    destination: Path, content: str, *, dry_run: bool = False
) -> bool:
    """Apply a supersede envelope's Replace:/with: pairs to ``destination``.

    Each old block must match exactly once (0 matches with the new text
    already present = idempotent no-op for that pair; 0 matches otherwise or
    >1 matches raise). With ``dry_run`` the same validation runs but nothing
    is written — the curator uses this as the structural gate for
    auto-accepting supersede envelopes.

    Returns ``True`` if any pair would change the file.
    """
    pairs = _parse_replace_blocks(content)
    if not pairs:
        raise AbsorbError(
            "supersede envelope content has no Replace:/with: blocks; see "
            "docs/knowledge-loop.md for the format"
        )
    text = destination.read_text(encoding="utf-8")
    changed = False
    for old, new in pairs:
        count = text.count(old)
        if count == 0:
            if new in text:
                continue  # already applied
            raise AbsorbError(
                f"supersede target text not found in {destination}: {old[:80]!r}"
            )
        if count > 1:
            raise AbsorbError(
                f"supersede target text is ambiguous ({count} matches) in "
                f"{destination}: {old[:80]!r}"
            )
        text = text.replace(old, new)
        changed = True
    if changed and not dry_run:
        destination.write_text(text, encoding="utf-8", newline="\n")
    return changed


def _validate_operation_target(
    checked: dict[str, Any], *, repo_root: Path
) -> None:
    """Raise AbsorbError if the operation cannot safely target this destination.

    Called by both :func:`apply_envelope` (the real-mutation path) and the
    dry-run branch of :func:`absorb_file` so that ``--dry-run`` is a true
    preflight — it surfaces the same failures a real absorb would, not just
    the schema-level ones already covered by :func:`env.validate_envelope`.

    Covers:
      - knowledge/meta protection (applies to every operation)
      - failure logs are append-only (doctrine): `modify`/`supersede` refused
        for failures.md — supersede a failure entry by APPENDING a dated note
      - `modify`/`supersede` require the destination file to already exist
      - unknown operations are rejected at this layer instead of later
    `append` is intentionally tolerant of missing destinations: the absorber
    creates the file on a real run.
    """
    if "knowledge/meta" in checked["proposed_destination"].replace("\\", "/"):
        raise AbsorbError("knowledge/meta is protected")
    operation = checked["proposed_edit"]["operation"]
    if operation == "append":
        return
    if operation in ("modify", "supersede"):
        destination = env.destination_path(checked, repo_root=repo_root)
        if destination.name == "failures.md":
            raise AbsorbError(
                "failure logs are append-only; supersede a failures.md entry "
                "by appending a dated note instead"
            )
        if not destination.exists():
            raise AbsorbError(
                f"destination does not exist for {operation} operation: "
                f"{checked['proposed_destination']}"
            )
        if checked["proposed_destination"].replace("\\", "/") == "knowledge/index.md":
            _check_index_generated_guard(
                destination, checked["proposed_edit"]["content"], operation
            )
        return
    raise AbsorbError(
        f"operation {operation!r} is not supported by the absorber"
    )


def _check_index_generated_guard(destination: Path, content: str, operation: str) -> None:
    """Refuse envelopes that edit inside the generated marker block of ``knowledge/index.md``."""
    text = destination.read_text(encoding="utf-8")
    start = text.find(scaffold.INDEX_BEGIN)
    end = text.find(scaffold.INDEX_END)
    if start == -1 or end == -1 or end <= start:
        return
    block_end = end + len(scaffold.INDEX_END)
    if operation == "modify":
        raise AbsorbError(
            "the generated tables in knowledge/index.md are written by system/scaffold.py; "
            "edit the area's source files instead"
        )
    if operation == "supersede":
        for old, _new in _parse_replace_blocks(content):
            pos = text.find(old)
            if pos != -1 and pos < block_end and pos + len(old) > start:
                raise AbsorbError(
                    "the generated tables in knowledge/index.md are written by system/scaffold.py; "
                    "edit only prose outside the BEGIN/END GENERATED markers"
                )


def preflight_envelope(envelope: dict[str, Any], *, repo_root: Path) -> bool:
    """Structural dry-run for the curator's delegated policy.

    Validates the operation target and, for modify/supersede, parses the
    content and verifies every edit would land cleanly (unique matches,
    keys found) WITHOUT writing. Returns whether applying would change the
    destination (False = already applied). Raises :class:`AbsorbError` on
    any structural problem — the curator escalates those with the reason.
    """
    checked = env.validate_envelope(envelope, repo_root=repo_root)
    _validate_operation_target(checked, repo_root=repo_root)
    operation = checked["proposed_edit"]["operation"]
    if operation == "append":
        return True
    destination = env.destination_path(checked, repo_root=repo_root)
    content = checked["proposed_edit"]["content"]
    if operation == "modify":
        return modify_markdown_table(destination, content, dry_run=True)
    return supersede_markdown(destination, content, dry_run=True)


def apply_envelope(envelope: dict[str, Any], *, repo_root: Path) -> dict[str, Any]:
    # Destination existence is checked per operation in
    # _validate_operation_target rather than in validate_envelope: `append`
    # creates a missing file, while `modify` and `supersede` edit an existing
    # one and require it.
    checked = env.validate_envelope(envelope, repo_root=repo_root)
    _validate_operation_target(checked, repo_root=repo_root)
    operation = checked["proposed_edit"]["operation"]
    destination = env.destination_path(checked, repo_root=repo_root)
    content = checked["proposed_edit"]["content"]
    if operation == "append":
        changed = append_markdown(destination, content)
    elif operation == "modify":
        changed = modify_markdown_table(destination, content)
    else:  # operation == "supersede" — _validate_operation_target rejected anything else
        changed = supersede_markdown(destination, content)
    return {
        "envelope_id": checked["id"],
        "destination": checked["proposed_destination"],
        "operation": operation,
        "changed": changed,
    }


def absorb_file(
    path: Path,
    *,
    repo_root: Path,
    dry_run: bool = False,
    write_log: bool = True,
) -> dict[str, Any]:
    envelope = json.loads(path.read_text(encoding="utf-8"))
    # Destination existence is enforced per-operation by
    # _validate_operation_target, which both the real run (via
    # apply_envelope) and the dry-run branch call. That keeps --dry-run a
    # true preflight: a modify envelope targeting a missing file fails
    # the same way in dry-run as in a real absorb, instead of silently
    # reporting `changed: null`.
    checked = env.validate_envelope(envelope, repo_root=repo_root)

    if dry_run:
        _validate_operation_target(checked, repo_root=repo_root)
        result = {
            "envelope_id": checked["id"],
            "destination": checked["proposed_destination"],
            "operation": checked["proposed_edit"]["operation"],
            "changed": None,
        }
        moved_to = None
    else:
        result = apply_envelope(checked, repo_root=repo_root)
        moved_to = env.move_envelope_file(path, repo_root=repo_root, queue="absorbed")
        result["moved_to"] = display_path(moved_to, repo_root=repo_root)
        if write_log:
            env.append_jsonl(
                log_path(repo_root),
                {
                    "absorbed_at": env.utc_now_iso(),
                    "source_path": display_path(path, repo_root=repo_root),
                    **result,
                },
            )
    return result


def accepted_files(repo_root: Path) -> list[Path]:
    queue = env.proposed_dir(repo_root, "accepted")
    if not queue.exists():
        return []
    return sorted(queue.glob("*.json"))


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Absorb accepted lesson envelopes.")
    parser.add_argument("--file", type=Path, help="Absorb one accepted envelope file.")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Absorb all files in system/proposed/accepted/.",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--no-log",
        action="store_true",
        help="Do not append to system/absorb/log.jsonl.",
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
        print("writer.py: pass exactly one of --file or --all", file=stderr)
        return 2

    paths = [args.file] if args.file else accepted_files(root)
    results: list[dict[str, Any]] = []
    try:
        with nullcontext() if args.dry_run else turn.alone(root):
            for path in paths:
                results.append(
                    absorb_file(
                        path,
                        repo_root=root,
                        dry_run=args.dry_run,
                        write_log=not args.no_log,
                    )
                )
            if not args.dry_run and any(r.get("changed") is True for r in results):
                if (root / "knowledge" / "index.md").is_file():
                    scaffold.refresh_index(root)
    except turn.NotNow as exc:
        print(f"writer.py: {exc}", file=stderr)
        return turn.EXIT
    except (env.EnvelopeError, AbsorbError, OSError, json.JSONDecodeError) as exc:
        print(f"writer.py: {exc}", file=stderr)
        return 2

    print(json.dumps(results, indent=2), file=stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

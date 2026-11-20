"""Readback helper: list (and optionally print) the knowledge files for a scope.

Agents call this at the start of a task to load what the workbench already
knows about a program, project or domain::

    python system/recall.py project:onboarding --cat
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

try:
    from system import envelope as env
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from system import envelope as env


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[1]


def existing(paths: list[Path]) -> list[Path]:
    return [path for path in paths if path.exists()]


def recall_paths(scope: str, *, repo_root: Path) -> list[Path]:
    checked = env.validate_scope(scope)
    kind, name = checked.split(":", 1)
    knowledge = repo_root / "knowledge"
    if kind == "program":
        base = knowledge / "programs" / name
        canonical = [
            base / "SKILL.md",
            base / "api-reference.md",
            base / "failures.md",
            base / "CHANGELOG.md",
        ]
        # Canonical files first (stable order), then every other markdown
        # under the scope dir: patterns/, evidence notes, etc.
        rest = sorted(
            path for path in base.rglob("*.md") if path not in canonical
        ) if base.exists() else []
        return existing(canonical) + rest
    if kind == "project":
        base = knowledge / "projects" / name
        return existing(sorted(base.glob("*.md")) if base.exists() else [base / "README.md"])
    if kind == "domain":
        base = knowledge / "domains"
        candidates = [base / f"{name}.md", base / name / "README.md", base / "README.md"]
        return existing(candidates)
    raise AssertionError(f"unexpected scope kind: {kind}")


def make_manifest(scope: str, *, repo_root: Path) -> dict[str, Any]:
    paths = recall_paths(scope, repo_root=repo_root)
    return {
        "scope": scope,
        "files": [
            {
                "path": str(path.relative_to(repo_root)).replace("\\", "/"),
                "bytes": path.stat().st_size,
            }
            for path in paths
        ],
    }


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="List knowledge files for a scope.")
    parser.add_argument("scope", help="program:<name>, project:<name>, or domain:<name>.")
    parser.add_argument("--json", action="store_true", help="Emit JSON manifest.")
    parser.add_argument(
        "--cat",
        action="store_true",
        help="Print file contents after the manifest.",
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
    env.utf8_output(stdout)  # knowledge files may hold characters a legacy console lacks
    try:
        manifest = make_manifest(args.scope, repo_root=root)
    except env.EnvelopeError as exc:
        print(f"recall.py: {exc}", file=stderr)
        return 2

    if args.json:
        print(json.dumps(manifest, indent=2), file=stdout)
    else:
        print(f"# Recall {manifest['scope']}", file=stdout)
        for item in manifest["files"]:
            print(f"- {item['path']} ({item['bytes']} bytes)", file=stdout)

    if args.cat:
        for item in manifest["files"]:
            path = root / item["path"]
            print(f"\n--- {item['path']} ---\n", file=stdout)
            print(path.read_text(encoding="utf-8"), file=stdout)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

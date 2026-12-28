"""Read-only git-object revision diff for the 3D neural map.

Compares local ``HEAD`` against its most recent input-changing ancestor using ``git archive``
and ``git ls-tree`` into temporary directories — never touching the working tree and never
checking out or executing historical or unmerged Python compiler code. Emits strictly opaque
16-hex node hashes, edge tuples, counts, short commit hashes, and scope (``item`` or
``input-only``).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from .. import location, scaffold
from .engine import CompileError, compile_inputs, input_key, prove, read_json, settle
from .rows import Refused
from .workbench import _compile_workbench_rows, _load_project_compilers, open_prs_metadata

SHA40_RE = re.compile(r"[0-9a-f]{40}")
MAX_LOG_CANDIDATES = 20
WORKBENCH_TRACKED = ("projects", "programs", "knowledge", "docs/operating-doctrine.md", "system/absorb/log.jsonl")


def _git_raw(cwd: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        timeout=30,
        env=location.git_environment(),
    )


def _git_text(cwd: Path, *args: str) -> str | None:
    done = _git_raw(cwd, *args)
    if done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", errors="replace").strip()


def _valid_sha(sha: Any) -> bool:
    return isinstance(sha, str) and bool(SHA40_RE.fullmatch(sha))


def _digest(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _node_key(item_id: str) -> str:
    return hashlib.sha256(item_id.encode("utf-8")).hexdigest()[:16]


def _compiled_signature(compiled: list[Any]) -> tuple[dict[str, str], set[tuple[str, str, str, int]]]:
    item_to_key: dict[str, str] = {}
    nodes: dict[str, str] = {}
    for comp in compiled:
        r = comp.rows
        claims_by_item: dict[str, list[list[Any]]] = defaultdict(list)
        for (item, attr), (raw, said) in r.claim_rows.items():
            claims_by_item[item].append([attr, raw, said])
        cites_by_item: dict[str, list[list[Any]]] = defaultdict(list)
        for item, path, sid in r.citations:
            cites_by_item[item].append([path, sid])
        for item_id, row in r.items.items():
            nkey = _node_key(item_id)
            item_to_key[item_id] = nkey
            nodes[nkey] = _digest(
                [
                    comp.file,
                    row["kind"],
                    row["name"],
                    row["parent"],
                    row["props"],
                    sorted(claims_by_item.get(item_id, ())),
                    sorted(cites_by_item.get(item_id, ())),
                ]
            )
    edges: set[tuple[str, str, str, int]] = set()
    for comp in compiled:
        r = comp.rows
        for src, rel, dst in r.links:
            if src in item_to_key and dst in item_to_key:
                edges.add((item_to_key[src], item_to_key[dst], rel, 0))
        for item_id, row in r.items.items():
            parent = row["parent"]
            if parent is not None and item_id in item_to_key and parent in item_to_key:
                edges.add((item_to_key[item_id], item_to_key[parent], "part_of", 1))
    return nodes, edges


def _extract_paths(repo_root: Path, rev: str, paths: list[str], dest: Path) -> None:
    """Safely extract tracked files at ``rev`` for ``paths`` into ``dest``."""
    existing: list[str] = []
    for p in paths:
        check = _git_raw(repo_root, "ls-tree", "-r", "--name-only", rev, "--", p)
        if check.returncode == 0 and check.stdout.strip():
            existing.append(p)
    if not existing:
        return
    archived = _git_raw(repo_root, "archive", "--format=tar", rev, "--", *existing)
    if archived.returncode != 0:
        raise ValueError("could not archive revision paths")
    root_res = dest.resolve()
    with tarfile.open(fileobj=io.BytesIO(archived.stdout)) as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            target = (root_res / member.name).resolve()
            if not target.is_relative_to(root_res):
                raise ValueError("archive path escapes temporary folder")
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = tar.extractfile(member)
            if extracted is not None:
                target.write_bytes(extracted.read())


def _diff_signatures(
    base_nodes: dict[str, str],
    base_edges: set[tuple[str, str, str, int]],
    head_nodes: dict[str, str],
    head_edges: set[tuple[str, str, str, int]],
) -> dict[str, Any]:
    added_nodes = sorted(head_nodes.keys() - base_nodes.keys())
    changed_nodes = sorted(k for k in (head_nodes.keys() & base_nodes.keys()) if head_nodes[k] != base_nodes[k])
    removed_count = len(base_nodes.keys() - head_nodes.keys())
    added_edges = sorted([list(e) for e in (head_edges - base_edges)])
    removed_edges_count = len(base_edges - head_edges)
    return {
        "added_nodes": added_nodes,
        "changed_nodes": changed_nodes,
        "removed_count": removed_count,
        "added_edges": added_edges,
        "removed_edges_count": removed_edges_count,
    }


def _find_parent_for_paths(repo_root: Path, head_sha: str, tracked: list[str]) -> tuple[str | None, list[str]]:
    log_out = _git_text(repo_root, "log", f"-n{MAX_LOG_CANDIDATES}", "--format=%H", head_sha, "--", *tracked)
    if not log_out:
        return None, []
    for c_sha in log_out.splitlines():
        c_sha = c_sha.strip()
        if not _valid_sha(c_sha):
            continue
        parent = _git_text(repo_root, "rev-parse", "--verify", "--quiet", f"{c_sha}^")
        if not _valid_sha(parent):
            return None, []
        diff_names = _git_text(repo_root, "diff", "--name-only", parent, head_sha, "--", *tracked)
        if diff_names:
            return parent, [line.strip() for line in diff_names.splitlines() if line.strip()]
    return None, []


def latest_diff(repo_root: Path, target: str = "workbench") -> dict[str, Any]:
    """Compare verified local ``HEAD`` against its most recent input-changing ancestor."""
    root = Path(repo_root).resolve()
    head_sha = _git_text(root, "rev-parse", "--verify", "--quiet", "HEAD")
    if not _valid_sha(head_sha):
        return {
            "ok": True,
            "target": target,
            "base_rev": None,
            "head_rev": "local",
            "scope": "item",
            "changed_inputs": [],
            "added_nodes": [],
            "changed_nodes": [],
            "removed_count": 0,
            "added_edges": [],
            "removed_edges_count": 0,
        }

    if target == "workbench":
        return _workbench_diff(root, head_sha)
    return _project_diff(root, target, head_sha)


def _workbench_diff(root: Path, head_sha: str) -> dict[str, Any]:
    base_sha, changed_paths = _find_parent_for_paths(root, head_sha, list(WORKBENCH_TRACKED))
    if base_sha is None:
        return {
            "ok": True,
            "target": "workbench",
            "base_rev": None,
            "head_rev": head_sha[:10],
            "scope": "item",
            "changed_inputs": [],
            "added_nodes": [],
            "changed_nodes": [],
            "removed_count": 0,
            "added_edges": [],
            "removed_edges_count": 0,
        }

    changed_inputs: set[str] = set()
    for p in changed_paths:
        if p.startswith("knowledge/"):
            changed_inputs.update({"knowledge", "lessons"})
        elif p == "docs/operating-doctrine.md":
            changed_inputs.add("doctrine")
        elif "/decisions/" in p:
            changed_inputs.add("decisions")
        elif p.endswith("/failures.md"):
            changed_inputs.add("failures")
        elif "/neural/" in p:
            changed_inputs.add("neural_projects")
        else:
            changed_inputs.add("areas")

    with tempfile.TemporaryDirectory(prefix="wb-diff-head-") as head_tmp, tempfile.TemporaryDirectory(
        prefix="wb-diff-base-"
    ) as base_tmp:
        head_dir, base_dir = Path(head_tmp), Path(base_tmp)
        _extract_paths(root, head_sha, list(WORKBENCH_TRACKED), head_dir)
        _extract_paths(root, base_sha, list(WORKBENCH_TRACKED), base_dir)
        head_compiled, _ = _compile_workbench_rows(head_dir)
        base_compiled, _ = _compile_workbench_rows(base_dir)
        head_nodes, head_edges = _compiled_signature(head_compiled)
        base_nodes, base_edges = _compiled_signature(base_compiled)

    return {
        "ok": True,
        "target": "workbench",
        "base_rev": base_sha[:10],
        "head_rev": head_sha[:10],
        "scope": "item",
        "changed_inputs": sorted(changed_inputs),
        **_diff_signatures(base_nodes, base_edges, head_nodes, head_edges),
    }


def _project_diff(root: Path, slug: str, head_sha: str) -> dict[str, Any]:
    scaffold.validate_name(slug)
    project_dir = root / "projects" / slug
    neural_dir = project_dir / "neural"
    manifest, _, _ = read_json(neural_dir / "manifest.json")
    data_rel = str(manifest.get("data_root", "neural/data")).strip("/")
    files_reg, folders_reg = _load_project_compilers(neural_dir / "compilers")
    registry = {**files_reg, **folders_reg}

    tracked = [f"projects/{slug}/{data_rel}/{name}" for name in registry]
    base_sha, changed_paths = _find_parent_for_paths(root, head_sha, tracked)
    if base_sha is None:
        return {
            "ok": True,
            "target": slug,
            "base_rev": None,
            "head_rev": head_sha[:10],
            "scope": "item",
            "changed_inputs": [],
            "added_nodes": [],
            "changed_nodes": [],
            "removed_count": 0,
            "added_edges": [],
            "removed_edges_count": 0,
        }

    prefix = f"projects/{slug}/{data_rel}/"
    changed_inputs = sorted(
        {
            input_key(name)
            for name in registry
            if any(p == prefix + name or p.startswith(prefix + name + "/") for p in changed_paths)
        }
    )

    with tempfile.TemporaryDirectory(prefix="proj-diff-head-") as head_tmp:
        head_dir = Path(head_tmp)
        _extract_paths(root, head_sha, tracked, head_dir)
        head_data = head_dir / "projects" / slug / data_rel
        head_compiled, missing = compile_inputs(head_data, registry)
        if missing:
            return _input_only(slug, base_sha, head_sha, changed_inputs)
        settle(head_compiled)
        for comp in head_compiled:
            prove(comp)
        head_nodes, head_edges = _compiled_signature(head_compiled)

    try:
        with tempfile.TemporaryDirectory(prefix="proj-diff-base-") as base_tmp:
            base_dir = Path(base_tmp)
            _extract_paths(root, base_sha, tracked, base_dir)
            base_data = base_dir / "projects" / slug / data_rel
            base_compiled, _ = compile_inputs(base_data, registry)
            settle(base_compiled)
            for comp in base_compiled:
                prove(comp)
            base_nodes, base_edges = _compiled_signature(base_compiled)
    except (CompileError, Refused, ValueError):
        # Historical JSON incompatible with HEAD's verified compilers: degrade honestly without
        # executing historical compiler code.
        return _input_only(slug, base_sha, head_sha, changed_inputs)

    return {
        "ok": True,
        "target": slug,
        "base_rev": base_sha[:10],
        "head_rev": head_sha[:10],
        "scope": "item",
        "changed_inputs": changed_inputs,
        **_diff_signatures(base_nodes, base_edges, head_nodes, head_edges),
    }


def _input_only(target: str, base_sha: str | None, head_sha: str, changed_inputs: list[str]) -> dict[str, Any]:
    return {
        "ok": True,
        "target": target,
        "base_rev": base_sha[:10] if base_sha else None,
        "head_rev": head_sha[:10] if head_sha else "local",
        "scope": "input-only",
        "changed_inputs": changed_inputs,
        "added_nodes": [],
        "changed_nodes": [],
        "removed_count": 0,
        "added_edges": [],
        "removed_edges_count": 0,
    }


def pr_diff(repo_root: Path, target: str, pr_number: int) -> dict[str, Any]:
    """Safe input-only diff for an allowlisted open PR (never checks out or runs unmerged code)."""
    root = Path(repo_root).resolve()
    head_sha = _git_text(root, "rev-parse", "--verify", "--quiet", "HEAD") or "local"
    remote = _git_text(root, "remote", "get-url", "origin") or ""
    if target == "workbench":
        prs = open_prs_metadata(root, remote=remote)
    else:
        scaffold.validate_name(target)
        files_reg, folders_reg = _load_project_compilers(root / "projects" / target / "neural" / "compilers")
        prs = open_prs_metadata(
            root,
            remote=remote,
            path_prefix=f"projects/{target}/",
            registered_inputs=[*files_reg, *folders_reg],
        )
    match = next((p for p in prs.get("pulls") or [] if p.get("number") == pr_number), None)
    if match is None:
        raise Refused(f"PR #{pr_number} is not among open pull requests for {target!r}")
    return {
        **_input_only(target, head_sha, f"pr-{pr_number}", list(match.get("inputs") or ())),
        "head_rev": f"PR #{pr_number}",
        "pr": pr_number,
    }

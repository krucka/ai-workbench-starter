"""Build 2D Atlas snapshots and 3D Network projections for the workbench and any neural project.

Two target kinds share the same schema and viewer:

- ``workbench``: projects the repository's Knowledge & Harvest Graph — areas (projects,
  programs, domains), risk classes, knowledge files, individual lessons with trust standing
  and PR provenance, decision records, failure entries, adopted neural projects, harvest
  pipeline queue counts, and optional read-only Open PR metadata. Works out of the box.
- ``<project-slug>``: projects any project under ``projects/<slug>/neural/`` using
  its ``manifest.json``, ``plan.md``, ``briefs/``, and registered lossless compilers.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import location, scaffold
from ..brain import lessons as lesson_store
from ..curator import classifier
from ..reflect import unfiled as unfiled_mod
from .engine import (
    DEFAULT_PALETTE,
    Compiled,
    compile_inputs,
    input_key,
    project_network,
    prove,
    read_json,
    safe_detail_url_template,
    safe_label,
    settle,
    summarize,
    validate_network,
    validate_snapshot,
)
from .rows import CompileError, Refused, Rows

CHUNK_BUILT_RE = re.compile(r"^\s*Chunk\s+([A-Za-z0-9._-]+)\s+as\s+built\b", re.IGNORECASE | re.MULTILINE)
SCOPE_REF_RE = re.compile(r"\b(project|program|domain):([a-z0-9][a-z0-9-]{0,62})\b")
RISK_ROW_RE = re.compile(r"^\|\s*`([a-z0-9][a-z0-9-]{0,62})`\s*\|\s*([^|]+)\|\s*([^|]+)\|", re.MULTILINE)
SUPERSEDED_RE = re.compile(r"superseded\s+by\s+`([^`]+\.md)`", re.IGNORECASE)
FAILURE_HEADING_RE = re.compile(r"^###\s+(.+)$", re.MULTILINE)
PRIVACY_RESTRICTED_RE = re.compile(r"^\*\*Privacy:\*\*\s*restricted\b", re.IGNORECASE | re.MULTILINE)
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")

TRUST_KEYS = ("validated_repeatedly", "validated_once", "unverified", "failed")
_PR_CACHE_TTL_S = 60.0
_PR_CACHE_LOCK = threading.Lock()
_PR_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _strip_markdown_non_prose(text: str) -> str:
    """Drop HTML comments and fenced code blocks so example text is never parsed as live records."""
    out: list[str] = []
    in_comment = False
    fence_char = ""
    fence_len = 0
    for line in text.splitlines():
        if fence_char:
            after_spaces = line.lstrip(" ")
            stripped = after_spaces.rstrip(" \t")
            if (
                len(line) - len(after_spaces) <= 3
                and len(stripped) >= fence_len
                and set(stripped) == {fence_char}
            ):
                fence_char = ""
                fence_len = 0
            continue

        cur = line
        if in_comment:
            end = cur.find("-->")
            if end == -1:
                continue
            cur = cur[end + 3 :]
            in_comment = False

        fence_match = _FENCE_OPEN_RE.match(cur)
        if fence_match:
            marker, info = fence_match.group(1), fence_match.group(2)
            if marker[0] == "~" or "`" not in info:
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        pieces: list[str] = []
        pos = 0
        while True:
            start = cur.find("<!--", pos)
            if start == -1:
                pieces.append(cur[pos:])
                break
            pieces.append(cur[pos:start])
            end = cur.find("-->", start + 4)
            if end == -1:
                in_comment = True
                break
            pos = end + 3
        out.append("".join(pieces))
    return "\n".join(out)


WORKBENCH_DOMAINS: dict[str, dict[str, Any]] = {
    "areas": {
        "label": "Areas",
        "description": "Projects, programs, and domains registered in the workbench",
        "color": "#77baff",
        "layer": 0,
        "angle": 0.0,
    },
    "doctrine": {
        "label": "Doctrine & gates",
        "description": "Risk classes defined in docs/operating-doctrine.md",
        "color": "#a995ff",
        "layer": 1,
        "angle": 1.15,
    },
    "knowledge": {
        "label": "Knowledge & lessons",
        "description": "Curated knowledge files, individual lessons, trust standing, and PR provenance",
        "color": "#6fd6b4",
        "layer": 2,
        "angle": 2.35,
    },
    "records": {
        "label": "Decisions & failures",
        "description": "Project decision records and append-only failure logs",
        "color": "#e0a16b",
        "layer": 3,
        "angle": 3.55,
    },
    "neural": {
        "label": "Neural projects",
        "description": "Projects with their own compiled knowledge graph and 2D/3D map",
        "color": "#55cce8",
        "layer": 4,
        "angle": 4.75,
    },
    "waiting": {
        "label": "Waiting targets",
        "description": "References to risk classes or areas not yet registered",
        "color": "#f0b35e",
        "layer": 5,
        "angle": 0.55,
    },
    "other": {
        "label": "Other inputs",
        "description": "Additional compiled sources",
        "color": "#c6bfb4",
        "layer": 2,
        "angle": 3.0,
    },
}

WORKBENCH_INPUT_DOMAINS = {
    "areas": "areas",
    "doctrine": "doctrine",
    "knowledge": "knowledge",
    "lessons": "knowledge",
    "decisions": "records",
    "failures": "records",
    "neural_projects": "neural",
}

WORKBENCH_MODULES = {
    "areas": "Areas",
    "doctrine": "Risk classes",
    "knowledge": "Knowledge files",
    "lessons": "Lessons & PRs",
    "decisions": "Decisions",
    "failures": "Failure logs",
    "neural_projects": "Neural projects",
}

WORKBENCH_KINDS = {
    "file": "Source",
    "project": "Projects",
    "program": "Programs",
    "domain": "Domains",
    "risk_class": "Risk classes",
    "knowledge_file": "Knowledge files",
    "lesson": "Lessons",
    "pull_request": "Pull requests",
    "decision": "Decisions",
    "failure": "Failure entries",
    "neural_project": "Neural projects",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git_info(repo_root: Path) -> dict[str, Any]:
    env = location.git_environment()
    try:
        head = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--short=10", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            env=env,
        )
        if head.returncode != 0:
            return {"revision": "local", "dirty": False, "branch": "", "remote": ""}
        branch = subprocess.run(
            ["git", "-C", str(repo_root), "branch", "--show-current"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            env=env,
        )
        status = subprocess.run(
            ["git", "-C", str(repo_root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
            env=env,
        )
        remote = subprocess.run(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
            env=env,
        )
        return {
            "revision": head.stdout.strip() or "local",
            "dirty": bool(status.returncode == 0 and status.stdout.strip()),
            "branch": branch.stdout.strip() if branch.returncode == 0 else "",
            "remote": remote.stdout.strip() if remote.returncode == 0 else "",
        }
    except (OSError, subprocess.SubprocessError):
        return {"revision": "local", "dirty": False, "branch": "", "remote": ""}


def _clean_heading(text: str, fallback: str) -> str:
    cleaned = " ".join(text.strip().lstrip("#").strip().split())
    if len(cleaned) > 68:
        cleaned = cleaned[:65].rstrip() + "..."
    return cleaned if safe_label(cleaned) else fallback


def _workbench_title(repo_root: Path) -> str:
    for rel in ("README.md", "AGENTS.md"):
        path = repo_root / rel
        if path.is_file():
            prose = _strip_markdown_non_prose(path.read_text(encoding="utf-8", errors="replace"))
            for line in prose.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    if title.startswith("AGENTS.md:"):
                        title = title.split(":", 1)[1].strip()
                    if safe_label(title):
                        return title
    return repo_root.name if safe_label(repo_root.name) else "Workbench"


def restricted_areas(repo_root: Path) -> set[str]:
    """Areas whose prose/lessons stay hidden behind a privacy boundary (metadata counts only)."""
    found: set[str] = set()
    cfg = repo_root / "knowledge" / "privacy.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            for item in (data.get("restricted_areas") or []) if isinstance(data, dict) else []:
                if isinstance(item, str) and item.strip():
                    found.add(item.strip().lower())
        except (OSError, ValueError):
            pass
    projects_dir = repo_root / "projects"
    if projects_dir.is_dir():
        for child in projects_dir.iterdir():
            readme = child / "README.md"
            if child.is_dir() and readme.is_file():
                try:
                    if PRIVACY_RESTRICTED_RE.search(readme.read_text(encoding="utf-8", errors="replace")):
                        found.add(child.name.lower())
                except OSError:
                    pass
    return found


def trust_bucket(checked: str | None) -> str:
    if not checked:
        return "unverified"
    val = str(checked).strip().lower()
    if val == "failed":
        return "failed"
    if val in ("validated-repeatedly", "validated-twice"):
        return "validated_repeatedly"
    if val == "validated-once":
        return "validated_once"
    return "unverified"


def _parse_risk_classes(repo_root: Path) -> list[dict[str, str]]:
    doctrine = repo_root / "docs" / "operating-doctrine.md"
    if not doctrine.is_file():
        return []
    text = _strip_markdown_non_prose(doctrine.read_text(encoding="utf-8", errors="replace"))
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in RISK_ROW_RE.finditer(text):
        cid = match.group(1).strip()
        if cid in seen:
            continue
        seen.add(cid)
        found.append({"id": cid, "meaning": match.group(2).strip(), "gate": match.group(3).strip()})
    return found


def _absorbed_by_dest(repo_root: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    log_file = repo_root / "system" / "absorb" / "log.jsonl"
    if not log_file.is_file():
        return counts
    for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        dest = rec.get("destination")
        if rec.get("changed") is True and isinstance(dest, str):
            counts[dest] = counts.get(dest, 0) + 1
    return counts


def _queue_count(repo_root: Path, queue: str) -> int:
    qdir = repo_root / "system" / "proposed" / queue
    if not qdir.is_dir():
        return 0
    return sum(1 for p in qdir.glob("*.json") if p.is_file())


def _recent_absorptions(repo_root: Path, restricted: set[str], limit: int = 8) -> list[dict[str, Any]]:
    log_file = repo_root / "system" / "absorb" / "log.jsonl"
    if not log_file.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("changed") is not True:
            continue
        dest = str(rec.get("destination") or "")
        parts = dest.split("/")
        area = parts[2].lower() if len(parts) >= 3 and parts[1] in ("projects", "programs") else ""
        if area in restricted:
            dest = f"knowledge/projects/{area}/<restricted>"
        entries.append(
            {
                "at": str(rec.get("absorbed_at") or "")[:19],
                "destination": dest,
                "operation": str(rec.get("operation") or "append"),
            }
        )
    return list(reversed(entries[-limit:]))


def _list_neural_project_dirs(repo_root: Path) -> list[tuple[str, Path]]:
    projects_dir = repo_root / "projects"
    if not projects_dir.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for child in sorted(p for p in projects_dir.iterdir() if p.is_dir()):
        neural_dir = child / "neural"
        if neural_dir.is_dir():
            found.append((child.name, neural_dir))
    return found


def open_prs_metadata(
    repo_root: Path,
    *,
    remote: str = "",
    path_prefix: str = "",
    registered_inputs: list[str] | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Read-only, privacy-filtered open PR metadata via ``gh`` (numbers, draft state, matched inputs only).

    Never returns PR titles, bodies, author names, or code. Returns ``available: False``
    quietly on local-only workbenches, offline machines, or when ``gh`` is absent.
    """
    if not remote or "github.com" not in remote.lower():
        return {"available": False, "pulls": [], "partial": False}

    cache_key = f"{repo_root.resolve()}|{path_prefix}|{','.join(sorted(registered_inputs or ()))}"
    now = time.monotonic()
    if use_cache:
        with _PR_CACHE_LOCK:
            cached = _PR_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _PR_CACHE_TTL_S:
                return cached[1]

    cmd = ["gh", "pr", "list", "--state", "open", "--limit", "50", "--json", "number,isDraft,files"]
    try:
        done = subprocess.run(
            cmd,
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=8,
            check=True,
            env={**location.git_environment(), "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
        )
        raw = json.loads(done.stdout)
        if not isinstance(raw, list):
            raise ValueError("unexpected gh output")
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"available": False, "pulls": [], "partial": False}

    pulls_out: list[dict[str, Any]] = []
    partial = len(raw) >= 50
    reg_list = list(registered_inputs or ())
    for pr in raw:
        if not isinstance(pr, dict) or not isinstance(pr.get("number"), int):
            continue
        files = [str(f.get("path") or "") for f in (pr.get("files") or []) if isinstance(f, dict)]
        if len(files) >= 100:
            partial = True
        matched_inputs: list[str] = []
        if path_prefix:
            relevant = [p for p in files if p.startswith(path_prefix)]
            if not relevant:
                continue
            for inp in reg_list:
                if any(p.endswith("/" + inp) or p == path_prefix + inp or f"/{inp}/" in p for p in relevant):
                    matched_inputs.append(input_key(inp))
        else:
            for p in files:
                if p.startswith("knowledge/"):
                    matched_inputs.append("lessons")
                    matched_inputs.append("knowledge")
                elif p.startswith("projects/") or p.startswith("programs/"):
                    matched_inputs.append("areas")
                    if "/decisions/" in p:
                        matched_inputs.append("decisions")
                    if p.endswith("/failures.md"):
                        matched_inputs.append("failures")
                elif p == "docs/operating-doctrine.md":
                    matched_inputs.append("doctrine")
            if not matched_inputs:
                continue
        pulls_out.append(
            {
                "number": int(pr["number"]),
                "draft": bool(pr.get("isDraft")),
                "inputs": sorted(set(matched_inputs)),
            }
        )
    result = {"available": True, "pulls": pulls_out, "partial": partial}
    if use_cache:
        with _PR_CACHE_LOCK:
            _PR_CACHE[cache_key] = (now, result)
    return result


def discover_targets(repo_root: Path) -> list[dict[str, Any]]:
    """Return the built-in ``workbench`` target plus every project with ``projects/<slug>/neural/``."""
    root = Path(repo_root).resolve()
    targets: list[dict[str, Any]] = [
        {
            "id": "workbench",
            "title": f"{_workbench_title(root)} · Knowledge & Harvest Graph",
            "kind": "workbench",
            "path": ".",
        }
    ]
    for slug, neural_dir in _list_neural_project_dirs(root):
        manifest_path = neural_dir / "manifest.json"
        title = slug.replace("-", " ").capitalize()
        if manifest_path.is_file():
            try:
                manifest, _, _ = read_json(manifest_path)
                if isinstance(manifest, dict) and isinstance(manifest.get("title"), str) and safe_label(manifest["title"]):
                    title = manifest["title"].strip()
            except Refused:
                pass
        targets.append(
            {
                "id": slug,
                "title": title,
                "kind": "project",
                "path": f"projects/{slug}/neural",
            }
        )
    return targets


class _MemoryCompiler:
    @staticmethod
    def compile(doc: Any, out: Rows) -> None:
        raise NotImplementedError

    @staticmethod
    def export(rows: Any) -> Any:
        return rows.record(rows.file)


def _virtual_compiled(name: str, rows: Rows, doc: Any) -> Compiled:
    raw = json.dumps(doc, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return Compiled(name, _MemoryCompiler, doc, hashlib.sha256(raw).hexdigest(), len(raw), rows)


def _compile_workbench_rows(repo_root: Path) -> tuple[list[Compiled], dict[str, Any]]:
    """Compile the workbench's Knowledge & Harvest Graph into lossless in-memory rows."""
    root = Path(repo_root).resolve()
    areas = scaffold.list_areas(root)
    risk_classes = _parse_risk_classes(root)
    absorbed = _absorbed_by_dest(root)
    neural_dirs = _list_neural_project_dirs(root)
    restricted = restricted_areas(root)
    all_lessons = lesson_store.load(root)

    compiled: list[Compiled] = []

    # 1. Areas (projects, programs, domains)
    r_areas = Rows("areas.json")
    r_areas.item("areas.json", "file", "", name="Areas")
    for idx, area in enumerate(areas):
        kind = area["kind"]
        name = area["name"]
        item_id = f"areas.json/{kind}s/{name}"
        is_priv = kind == "project" and name.lower() in restricted
        label = name if is_priv else _clean_heading(area.get("title") or name, name)
        r_areas.item(item_id, kind, f"/{kind}s/{idx}", parent="areas.json", name=label)
        r_areas.claim(item_id, "name", name)
        r_areas.claim(item_id, "lessons", int(area.get("lessons", 0)))
        if is_priv:
            r_areas.claim(item_id, "privacy_restricted", True)
        r_areas.handle("area", f"{kind}:{name}", item_id)
        if kind == "project":
            r_areas.handle("project", name, item_id)
            risk_raw = (area.get("risk") or "").strip()
            if risk_raw and not risk_raw.startswith("TBD"):
                for part in [p.strip() for p in risk_raw.split(",") if p.strip()]:
                    r_areas.claim(item_id, f"risk.{part}", True)
                    r_areas.wait(item_id, "has_risk", "risk_class", part, attr=f"risk.{part}")
            elif risk_raw.startswith("TBD"):
                r_areas.wait(item_id, "needs_risk", "risk_class", "unassigned")
    compiled.append(_virtual_compiled("areas.json", r_areas, {"areas": len(areas)}))

    # 2. Doctrine risk classes
    r_doc = Rows("doctrine.json")
    r_doc.item("doctrine.json", "file", "", name="Risk classes")
    for idx, rc in enumerate(risk_classes):
        item_id = f"doctrine.json/risk_classes/{rc['id']}"
        r_doc.item(item_id, "risk_class", f"/risk_classes/{idx}", parent="doctrine.json", name=rc["id"])
        r_doc.claim(item_id, "id", rc["id"])
        r_doc.handle("risk_class", rc["id"], item_id)
    compiled.append(_virtual_compiled("doctrine.json", r_doc, {"risk_classes": len(risk_classes)}))

    # 3. Knowledge files
    r_know = Rows("knowledge.json")
    r_know.item("knowledge.json", "file", "", name="Knowledge files")
    knowledge_root = root / "knowledge"
    k_idx = 0
    if knowledge_root.is_dir():
        for kind_folder, area_kind in (("projects", "project"), ("programs", "program"), ("domains", "domain")):
            base = knowledge_root / kind_folder
            if not base.is_dir():
                continue
            for md in sorted(base.rglob("*.md")):
                rel_from_base = md.relative_to(base)
                if len(rel_from_base.parts) == 1 and md.name.lower() == "readme.md":
                    continue
                rel_repo = md.relative_to(root).as_posix()
                area_slug = md.stem if area_kind == "domain" else rel_from_base.parts[0]
                if not scaffold.NAME_RE.fullmatch(area_slug):
                    continue
                is_priv = area_kind == "project" and area_slug.lower() in restricted
                item_id = f"knowledge.json/files/{rel_repo}"
                title = f"{area_slug} (restricted)" if is_priv else (f"{area_slug} · {md.stem}" if area_kind != "domain" else md.stem)
                r_know.item(item_id, "knowledge_file", f"/files/{k_idx}", parent="knowledge.json", name=_clean_heading(title, f"Knowledge {k_idx + 1}"))
                r_know.claim(item_id, "path", rel_repo)
                r_know.claim(item_id, "absorbed_lessons", absorbed.get(rel_repo, 0))
                r_know.handle("knowledge_file", rel_repo, item_id)
                r_know.wait(item_id, "documents", "area", f"{area_kind}:{area_slug}", attr="path")
                if not is_priv:
                    text = _strip_markdown_non_prose(md.read_text(encoding="utf-8", errors="replace"))
                    seen_refs: set[str] = set()
                    for ref_kind, ref_slug in SCOPE_REF_RE.findall(text):
                        ref_scope = f"{ref_kind}:{ref_slug}"
                        if ref_scope == f"{area_kind}:{area_slug}" or ref_scope in seen_refs:
                            continue
                        seen_refs.add(ref_scope)
                        r_know.wait(item_id, "references", "area", ref_scope)
                k_idx += 1
    compiled.append(_virtual_compiled("knowledge.json", r_know, {"files": k_idx}))

    # 4. Individual lessons, trust standing, and PR provenance
    r_les = Rows("lessons.json")
    r_les.item("lessons.json", "file", "", name="Lessons & PRs")
    trust_counts = {k: 0 for k in TRUST_KEYS}
    seen_prs: dict[str, str] = {}
    visible_lessons = 0
    for idx, lesson in enumerate(all_lessons):
        bucket = trust_bucket(lesson.checked)
        trust_counts[bucket] += 1
        scope_kind, _, scope_slug = lesson.scope.partition(":")
        if scope_kind == "project" and scope_slug.lower() in restricted:
            continue
        item_id = f"lessons.json/lessons/{lesson.id}"
        tag = f" · {lesson.checked}" if lesson.checked else ""
        label = _clean_heading(f"{lesson.title}{tag}", f"Lesson {lesson.id[:8]}")
        r_les.item(item_id, "lesson", f"/lessons/{idx}", parent="lessons.json", name=label)
        r_les.claim(item_id, "id", lesson.id)
        r_les.claim(item_id, "scope", lesson.scope)
        r_les.claim(item_id, "kind", lesson.kind)
        r_les.claim(item_id, "trust", bucket)
        if lesson.filed:
            r_les.claim(item_id, "filed", lesson.filed)
        r_les.handle("lesson", lesson.id, item_id)
        r_les.wait(item_id, "in_area", "area", lesson.scope, attr="scope")
        r_les.wait(item_id, "in_file", "knowledge_file", lesson.path)
        if lesson.pr:
            pr_id = seen_prs.get(lesson.pr)
            if pr_id is None:
                pr_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", lesson.pr).strip("_") or f"pr_{len(seen_prs)}"
                pr_id = f"lessons.json/prs/{pr_slug}"
                r_les.item(pr_id, "pull_request", f"/prs/{len(seen_prs)}", parent="lessons.json", name=f"PR {lesson.pr}")
                r_les.claim(pr_id, "ref", lesson.pr)
                seen_prs[lesson.pr] = pr_id
            r_les.link(item_id, "taught_in", pr_id)
        visible_lessons += 1
    compiled.append(_virtual_compiled("lessons.json", r_les, {"lessons": visible_lessons, "prs": len(seen_prs)}))

    # 5. Decision records
    r_dec = Rows("decisions.json")
    r_dec.item("decisions.json", "file", "", name="Decisions")
    d_idx = 0
    projects_root = root / "projects"
    if projects_root.is_dir():
        for proj_dir in sorted(p for p in projects_root.iterdir() if p.is_dir()):
            if proj_dir.name.lower() in restricted:
                continue
            dec_dir = proj_dir / "decisions"
            if not dec_dir.is_dir():
                continue
            for md in sorted(dec_dir.glob("*.md")):
                if md.name.lower() == "readme.md":
                    continue
                text = _strip_markdown_non_prose(md.read_text(encoding="utf-8", errors="replace"))
                heading = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), md.stem)
                item_id = f"decisions.json/{proj_dir.name}/{md.name}"
                r_dec.item(item_id, "decision", f"/decisions/{d_idx}", parent="decisions.json", name=_clean_heading(heading, md.stem))
                r_dec.claim(item_id, "project", proj_dir.name)
                r_dec.claim(item_id, "file", md.name)
                r_dec.handle("decision", f"{proj_dir.name}/{md.name}", item_id)
                r_dec.wait(item_id, "about_project", "project", proj_dir.name, attr="project")
                for sup in SUPERSEDED_RE.findall(text):
                    sup_name = Path(sup).name
                    if sup_name != md.name:
                        r_dec.wait(item_id, "superseded_by", "decision", f"{proj_dir.name}/{sup_name}")
                d_idx += 1
    compiled.append(_virtual_compiled("decisions.json", r_dec, {"decisions": d_idx}))

    # 6. Failure log entries
    r_fail = Rows("failures.json")
    r_fail.item("failures.json", "file", "", name="Failure logs")
    f_idx = 0
    failure_sources: list[tuple[str, str, Path]] = []
    if projects_root.is_dir():
        for proj_dir in sorted(p for p in projects_root.iterdir() if p.is_dir()):
            if proj_dir.name.lower() in restricted:
                continue
            fp = proj_dir / "failures.md"
            if fp.is_file():
                failure_sources.append(("project", proj_dir.name, fp))
    if knowledge_root.is_dir():
        for area_kind, folder in (("project", "projects"), ("program", "programs")):
            base = knowledge_root / folder
            if base.is_dir():
                for child in sorted(p for p in base.iterdir() if p.is_dir()):
                    if area_kind == "project" and child.name.lower() in restricted:
                        continue
                    fp = child / "failures.md"
                    if fp.is_file():
                        failure_sources.append((area_kind, child.name, fp))
    for area_kind, slug, fp in failure_sources:
        text = _strip_markdown_non_prose(fp.read_text(encoding="utf-8", errors="replace"))
        for match in FAILURE_HEADING_RE.finditer(text):
            heading = match.group(1).strip()
            if "<" in heading and ">" in heading:
                continue
            item_id = f"failures.json/{area_kind}/{slug}/{f_idx}"
            r_fail.item(item_id, "failure", f"/failures/{f_idx}", parent="failures.json", name=_clean_heading(heading, f"Failure {f_idx + 1}"))
            r_fail.claim(item_id, "scope", f"{area_kind}:{slug}")
            r_fail.wait(item_id, "in_area", "area", f"{area_kind}:{slug}", attr="scope")
            f_idx += 1
    compiled.append(_virtual_compiled("failures.json", r_fail, {"failures": f_idx}))

    # 7. Neural projects
    r_np = Rows("neural_projects.json")
    r_np.item("neural_projects.json", "file", "", name="Neural projects")
    for idx, (slug, neural_dir) in enumerate(neural_dirs):
        manifest_path = neural_dir / "manifest.json"
        title = slug.replace("-", " ").capitalize()
        if manifest_path.is_file():
            try:
                manifest, _, _ = read_json(manifest_path)
                if isinstance(manifest, dict) and isinstance(manifest.get("title"), str) and safe_label(manifest["title"]):
                    title = manifest["title"].strip()
            except Refused:
                pass
        item_id = f"neural_projects.json/{slug}"
        r_np.item(item_id, "neural_project", f"/neural_projects/{idx}", parent="neural_projects.json", name=title)
        r_np.claim(item_id, "project", slug)
        r_np.wait(item_id, "models_project", "project", slug, attr="project")
    compiled.append(_virtual_compiled("neural_projects.json", r_np, {"neural_projects": len(neural_dirs)}))

    settle(compiled)
    meta = {
        "areas": areas,
        "risk_classes": risk_classes,
        "knowledge_files": k_idx,
        "neural_dirs": neural_dirs,
        "restricted": sorted(restricted),
        "total_lessons": len(all_lessons),
        "trust": trust_counts,
    }
    return compiled, meta


def build_workbench_target(
    repo_root: Path,
    *,
    include_open_prs: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compile the workbench's Knowledge & Harvest Graph into 2D/3D payloads."""
    root = Path(repo_root).resolve()
    git = _git_info(root)
    compiled, meta = _compile_workbench_rows(root)
    graph_summary = summarize(compiled)

    areas = meta["areas"]
    risk_classes = meta["risk_classes"]
    k_idx = meta["knowledge_files"]
    neural_dirs = meta["neural_dirs"]
    total_lessons = meta["total_lessons"]
    trust_counts = meta["trust"]
    restricted = set(meta["restricted"])

    unfiled_info = unfiled_mod.find(root)
    unfiled_checked = "commits" in unfiled_info
    unfiled_commits = [
        {"pull_request": c["pull_request"], "commit": c["commit"], "merged": c["merged"], "count": len(c["lessons"])}
        for c in (unfiled_info.get("commits") or [])
    ]
    unfiled_count = sum(c["count"] for c in unfiled_commits)

    harvest = {
        "label": "Knowledge & Harvest Graph",
        "policy": classifier.rubric_policy(root) or "bootstrap",
        "pending": _queue_count(root, "pending"),
        "needs_review": _queue_count(root, "needs-review"),
        "accepted": _queue_count(root, "accepted"),
        "absorbed": _queue_count(root, "absorbed"),
        "total_lessons": total_lessons,
        "trust": trust_counts,
        "unfiled_checked": unfiled_checked,
        "unfiled_note": unfiled_info.get("skipped") or unfiled_info.get("problem"),
        "unfiled_count": unfiled_count,
        "unfiled_commits": unfiled_commits[:20],
        "recent_absorptions": _recent_absorptions(root, restricted),
        "restricted_areas": meta["restricted"],
    }

    has_areas = len(areas) > 0
    has_doctrine = len(risk_classes) > 0
    has_validated = (trust_counts["validated_once"] + trust_counts["validated_repeatedly"]) > 0
    has_neural_projects = len(neural_dirs) > 0

    phases = [
        {
            "id": "workbench-core",
            "title": "Workbench structure & knowledge loop",
            "summary": "Core areas, operating doctrine, full-text Ask search, and trust-verified knowledge.",
            "steps": [
                {
                    "id": "areas",
                    "title": "Areas registered",
                    "detail": f"{len(areas)} areas in knowledge/index.md",
                    "status": "built" if has_areas else "next",
                },
                {
                    "id": "doctrine",
                    "title": "Risk classes & release gates",
                    "detail": f"{len(risk_classes)} classes in docs/operating-doctrine.md",
                    "status": "built" if has_doctrine else "next",
                },
                {
                    "id": "knowledge",
                    "title": "Lessons harvested & searchable",
                    "detail": f"{total_lessons} lesson(s) across {k_idx} files (ask.py FTS5 active)",
                    "status": "built" if total_lessons > 0 else "part",
                },
                {
                    "id": "trust",
                    "title": "Lessons verified by real use",
                    "detail": (
                        f"{trust_counts['validated_repeatedly']} repeatedly · "
                        f"{trust_counts['validated_once']} once · {trust_counts['unverified']} unverified"
                    ),
                    "status": "built" if has_validated else ("next" if total_lessons > 0 else "wait"),
                },
            ],
        },
        {
            "id": "project-graphs",
            "title": "Project neural graphs",
            "summary": "Apply the phased knowledge graph, meaning index, and Hybrid RAG to data-rich projects.",
            "steps": [
                {
                    "id": "scaffold",
                    "title": "Scaffold a project neural graph",
                    "detail": (
                        f"{len(neural_dirs)} project(s) configured"
                        if has_neural_projects
                        else "Run: python system/scaffold.py neural <project>"
                    ),
                    "status": "built" if has_neural_projects else "next",
                },
                {
                    "id": "index",
                    "title": "Local meaning index (Phase 2)",
                    "detail": "Per-project local catalog, benchmark, and embedding index",
                    "status": "wait",
                },
                {
                    "id": "ask",
                    "title": "Ask box / Hybrid Graph RAG",
                    "detail": "Glass-Box lexical + graph retrieval active for workbench; project RAG gated on Phase 2",
                    "status": "part" if total_lessons > 0 else "wait",
                },
            ],
        },
    ]

    open_prs = (
        open_prs_metadata(root, remote=git["remote"])
        if include_open_prs
        else {"available": False, "pulls": [], "partial": False}
    )

    wb_title = _workbench_title(root)
    snapshot: dict[str, Any] = {
        "version": 1,
        "target": "workbench",
        "kind": "workbench",
        "title": f"{wb_title} · Knowledge & Harvest Graph",
        "subtitle": "Live Knowledge & Harvest Graph of areas, doctrine, individual lessons, trust standing, records, and neural projects.",
        "generated_at": _utc_now(),
        "revision": git["revision"],
        "dirty": git["dirty"],
        "branch": git["branch"],
        "files": [input_key(c.file) for c in compiled],
        "folders": [],
        "domains": WORKBENCH_DOMAINS,
        "input_domains": WORKBENCH_INPUT_DOMAINS,
        "module_names": WORKBENCH_MODULES,
        "kind_labels": WORKBENCH_KINDS,
        "seed_kinds": [
            "areas/project",
            "areas/program",
            "areas/domain",
            "doctrine/risk_class",
            "neural_projects/neural_project",
        ],
        "context_kinds": [],
        "notice": None,
        "graph": graph_summary,
        "phases": phases,
        "harvest": harvest,
        "open_prs": open_prs,
    }

    named_kinds = {
        ("areas.json", "project"),
        ("areas.json", "program"),
        ("areas.json", "domain"),
        ("doctrine.json", "risk_class"),
        ("knowledge.json", "knowledge_file"),
        ("lessons.json", "lesson"),
        ("lessons.json", "pull_request"),
        ("decisions.json", "decision"),
        ("failures.json", "failure"),
        ("neural_projects.json", "neural_project"),
    }
    network = project_network(
        compiled,
        named_kinds=named_kinds,
        context_kinds=set(),
        notice=None,
        domains=WORKBENCH_DOMAINS,
        input_domains=WORKBENCH_INPUT_DOMAINS,
        module_names=WORKBENCH_MODULES,
        kind_labels=WORKBENCH_KINDS,
        seed_kinds=snapshot["seed_kinds"],
    )

    _assert_valid(snapshot, network)
    return snapshot, network


def _normalize_domains(raw_domains: Any, input_keys: list[str], input_domains: dict[str, str]) -> dict[str, dict[str, Any]]:
    domains: dict[str, dict[str, Any]] = {}
    if isinstance(raw_domains, dict):
        keys = list(raw_domains.keys())
        for idx, (dom_id, spec) in enumerate(raw_domains.items()):
            if not isinstance(spec, dict):
                raise CompileError(f"manifest domain {dom_id!r} must be an object")
            color = spec.get("color") or DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
            if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise CompileError(f"manifest domain {dom_id!r} color must be #rrggbb, got {color!r}")
            angle = spec.get("angle")
            if not isinstance(angle, (int, float)) or isinstance(angle, bool):
                angle = round((idx / max(len(keys), 1)) * math.tau, 3)
            layer = spec.get("layer")
            if not isinstance(layer, int) or isinstance(layer, bool):
                layer = min(idx, 4)
            domains[dom_id] = {
                "label": str(spec.get("label") or dom_id.replace("_", " ").capitalize()),
                "description": str(spec.get("description") or ""),
                "color": color,
                "layer": layer,
                "angle": float(angle),
            }
    used_domains = set(input_domains.values())
    for dom_id in sorted(used_domains):
        if dom_id not in domains:
            idx = len(domains)
            domains[dom_id] = {
                "label": dom_id.replace("_", " ").capitalize(),
                "description": "",
                "color": DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)],
                "layer": min(idx, 4),
                "angle": round((idx / max(len(used_domains), 1)) * math.tau, 3),
            }
    if "waiting" not in domains:
        domains["waiting"] = {
            "label": "Waiting targets",
            "description": "References with no matching compiled item yet",
            "color": "#f0b35e",
            "layer": 5,
            "angle": 0.5,
        }
    if "other" not in domains:
        domains["other"] = {
            "label": "Other inputs",
            "description": "Inputs without an assigned domain",
            "color": "#c6bfb4",
            "layer": 2,
            "angle": 3.0,
        }
    return domains


def _load_project_compilers(compilers_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    init_file = compilers_dir / "__init__.py"
    if not init_file.is_file():
        raise CompileError(f"missing compiler registry {init_file}")
    tag = hashlib.sha256(str(compilers_dir.resolve()).encode("utf-8")).hexdigest()[:12]
    pkg_name = f"_workbench_neural_compilers_{tag}"
    for mod_name in [k for k in sys.modules if k == pkg_name or k.startswith(pkg_name + ".")]:
        sys.modules.pop(mod_name, None)
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        init_file,
        submodule_search_locations=[str(compilers_dir)],
    )
    if spec is None or spec.loader is None:
        raise CompileError(f"cannot load compiler package from {init_file}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise CompileError(f"failed loading {init_file}: {type(exc).__name__}: {exc}") from exc

    files = getattr(module, "FILES", None)
    folders = getattr(module, "FOLDERS", {})
    if not isinstance(files, dict):
        raise CompileError(f"{init_file}: FILES must be a dict mapping '<file>.json' to a compiler module")
    if not isinstance(folders, dict):
        raise CompileError(f"{init_file}: FOLDERS must be a dict mapping '<folder>' to a compiler module")
    for k in files:
        if not isinstance(k, str) or not k.endswith(".json"):
            raise CompileError(f"{init_file}: FILES key {k!r} must end with '.json'")
    for k in folders:
        if not isinstance(k, str) or k.endswith(".json"):
            raise CompileError(f"{init_file}: FOLDERS key {k!r} must not end with '.json'")
    combined_keys = [input_key(k) for k in files] + [input_key(k) for k in folders]
    if len(combined_keys) != len(set(combined_keys)):
        raise CompileError(f"{init_file}: two registered inputs collapse to the same overview key")
    return files, folders


def _parse_plan_built(plan_path: Path) -> set[str]:
    if not plan_path.is_file():
        return set()
    text = _strip_markdown_non_prose(plan_path.read_text(encoding="utf-8", errors="replace"))
    return {m.group(1).lower() for m in CHUNK_BUILT_RE.finditer(text)}


def _list_briefs(briefs_dir: Path) -> set[str]:
    if not briefs_dir.is_dir():
        return set()
    return {p.name for p in briefs_dir.glob("*.md") if p.name.lower() != "readme.md"}


def _evaluate_phases(
    raw_phases: Any,
    compiled_keys: set[str],
    built_chunks: set[str],
    briefs: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(raw_phases, list):
        raise CompileError("manifest.phases must be a list")
    # Pass 1: determine which step IDs are already built so dependency gates evaluate accurately.
    built_step_ids: set[str] = set()
    for phase in raw_phases:
        if not isinstance(phase, dict):
            continue
        for step in phase.get("steps") or []:
            if not isinstance(step, dict) or not step.get("id"):
                continue
            step_id = str(step["id"])
            req_files = [input_key(f) for f in (step.get("files") or [])]
            is_built = all(f in compiled_keys for f in req_files) if req_files else (step_id.lower() in built_chunks)
            if is_built:
                built_step_ids.add(step_id.lower())

    out: list[dict[str, Any]] = []
    marked_next = False
    for phase in raw_phases:
        if not isinstance(phase, dict) or not phase.get("id") or not phase.get("title"):
            raise CompileError(f"invalid phase entry in manifest: {phase!r}")
        steps_out: list[dict[str, Any]] = []
        for step in phase.get("steps") or []:
            if not isinstance(step, dict) or not step.get("id") or not step.get("title"):
                raise CompileError(f"invalid step entry in manifest phase {phase['id']!r}: {step!r}")
            step_id = str(step["id"])
            req_files = [input_key(f) for f in (step.get("files") or [])]
            brief_name = step.get("brief")
            depends = [str(d) for d in (step.get("depends_on") or [])]
            unmet_deps = [d for d in depends if d.lower() not in built_step_ids]
            is_built = step_id.lower() in built_step_ids
            is_briefed = bool(brief_name and brief_name in briefs)
            if is_built:
                status = "built"
            elif unmet_deps:
                status = "wait"
            elif is_briefed:
                status = "part"
            elif not marked_next:
                status = "next"
                marked_next = True
            else:
                status = "wait"
            entry: dict[str, Any] = {
                "id": step_id,
                "title": str(step["title"]),
                "detail": str(step.get("detail") or ""),
                "status": status,
                "brief": str(brief_name) if brief_name else None,
                "files": req_files,
            }
            if depends:
                entry["depends_on"] = depends
            if unmet_deps and not is_built:
                entry["gated_on"] = unmet_deps
            steps_out.append(entry)
        out.append(
            {
                "id": str(phase["id"]),
                "title": str(phase["title"]),
                "summary": str(phase.get("summary") or ""),
                "steps": steps_out,
            }
        )
    return out


def build_project_target(
    repo_root: Path,
    slug: str,
    *,
    include_open_prs: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compile, prove, and project ``projects/<slug>/neural/`` into 2D/3D payloads."""
    scaffold.validate_name(slug)
    root = Path(repo_root).resolve()
    project_dir = root / "projects" / slug
    neural_dir = project_dir / "neural"
    manifest_path = neural_dir / "manifest.json"
    if not manifest_path.is_file():
        raise CompileError(f"project {slug!r} has no neural manifest at {manifest_path}")

    manifest, _, _ = read_json(manifest_path)
    if not isinstance(manifest, dict):
        raise CompileError(f"{manifest_path}: manifest must be a JSON object")
    if manifest.get("version") != 1:
        raise CompileError(f"{manifest_path}: manifest version must be 1")
    if manifest.get("project") != slug:
        raise CompileError(f"{manifest_path}: manifest.project {manifest.get('project')!r} does not match {slug!r}")

    data_rel = manifest.get("data_root", "neural/data")
    if not isinstance(data_rel, str) or "\\" in data_rel or data_rel.startswith("/"):
        raise CompileError(f"{manifest_path}: invalid data_root {data_rel!r}")
    data_root = (project_dir / data_rel).resolve()
    try:
        data_root.relative_to(project_dir.resolve())
    except ValueError as exc:
        raise CompileError(f"{manifest_path}: data_root {data_rel!r} escapes {project_dir}") from exc

    files_reg, folders_reg = _load_project_compilers(neural_dir / "compilers")
    registry = {**files_reg, **folders_reg}
    compiled, missing = compile_inputs(data_root, registry)
    if missing:
        raise CompileError(f"project {slug!r} is missing registered inputs: {', '.join(missing)}")
    settle(compiled)
    for comp in compiled:
        prove(comp)

    graph_summary = summarize(compiled)
    compiled_file_keys = [input_key(k) for k in files_reg]
    compiled_folder_keys = [input_key(k) for k in folders_reg]
    all_keys = compiled_file_keys + compiled_folder_keys

    input_domains = {str(k): str(v) for k, v in (manifest.get("input_domains") or {}).items()}
    domains = _normalize_domains(manifest.get("domains") or {}, all_keys, input_domains)
    module_names = {str(k): str(v) for k, v in (manifest.get("module_names") or {}).items()}
    kind_labels = {str(k): str(v) for k, v in (manifest.get("kind_labels") or {}).items()}
    seed_kinds = [str(x) for x in (manifest.get("seed_kinds") or [])]
    context_kinds = {str(x) for x in (manifest.get("context_kinds") or [])}
    notice = manifest.get("notice")
    if notice is not None and not isinstance(notice, str):
        raise CompileError(f"{manifest_path}: notice must be a string or null")

    named_kinds: set[tuple[str, str]] = set()
    for pair in manifest.get("named_kinds") or []:
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair):
            named_kinds.add((pair[0], pair[1]))
        else:
            raise CompileError(f"{manifest_path}: named_kinds entries must be [input, kind] pairs, got {pair!r}")

    scene_kinds: set[tuple[str, str]] = set()
    for pair in manifest.get("scene_kinds") or []:
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair):
            scene_kinds.add((pair[0], pair[1]))
        else:
            raise CompileError(f"{manifest_path}: scene_kinds entries must be [input, kind] pairs, got {pair!r}")

    detail_url_template = safe_detail_url_template(manifest.get("detail_url_template"))

    built_chunks = _parse_plan_built(neural_dir / "plan.md")
    briefs = _list_briefs(neural_dir / "briefs")
    phases = _evaluate_phases(manifest.get("phases") or [], set(all_keys), built_chunks, briefs)
    git = _git_info(root)
    open_prs = (
        open_prs_metadata(
            root,
            remote=git["remote"],
            path_prefix=f"projects/{slug}/",
            registered_inputs=list(registry.keys()),
        )
        if include_open_prs
        else {"available": False, "pulls": [], "partial": False}
    )

    title = str(manifest.get("title") or slug.replace("-", " ").capitalize())
    subtitle = str(manifest.get("subtitle") or "")
    snapshot: dict[str, Any] = {
        "version": 1,
        "target": slug,
        "kind": "project",
        "title": title,
        "subtitle": subtitle,
        "generated_at": _utc_now(),
        "revision": git["revision"],
        "dirty": git["dirty"],
        "branch": git["branch"],
        "files": compiled_file_keys,
        "folders": compiled_folder_keys,
        "domains": domains,
        "input_domains": input_domains,
        "module_names": module_names,
        "kind_labels": kind_labels,
        "seed_kinds": seed_kinds,
        "context_kinds": sorted(context_kinds),
        "notice": notice,
        "graph": graph_summary,
        "phases": phases,
        "open_prs": open_prs,
    }

    network = project_network(
        compiled,
        named_kinds=named_kinds,
        context_kinds=context_kinds,
        scene_kinds=scene_kinds,
        detail_url_template=detail_url_template,
        notice=notice,
        domains=domains,
        input_domains=input_domains,
        module_names=module_names,
        kind_labels=kind_labels,
        seed_kinds=seed_kinds,
    )

    _assert_valid(snapshot, network)
    return snapshot, network


def build_target(
    repo_root: Path,
    target: str,
    *,
    include_open_prs: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if target == "workbench":
        return build_workbench_target(repo_root, include_open_prs=include_open_prs)
    return build_project_target(repo_root, target, include_open_prs=include_open_prs)


def _assert_valid(snapshot: dict[str, Any], network: dict[str, Any]) -> None:
    snap_errors = validate_snapshot(snapshot)
    net_errors = validate_network(network)
    all_errors = snap_errors + net_errors
    if all_errors:
        raise CompileError("projection validation failed: " + "; ".join(all_errors[:6]))

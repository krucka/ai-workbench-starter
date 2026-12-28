"""Glass-Box Hybrid RAG query bridge for the 3D neural viewer (standard library only).

For the built-in ``workbench`` target, answers questions directly over curated lessons and
work records using SQLite FTS5 exact-word retrieval plus 1-hop / 2-hop graph traversal over
the compiled Knowledge & Harvest Graph — strictly read-only, respecting privacy-restricted
areas, and emitting an opaque 16-hex retrieval ``trace`` contract matching the 3D viewer's
Glass-Box overlay (``graph_hits``, ``lexical_hits``, ``vector_hits``, ``o1_applied``).

Returns explicit refusals ("Not in the graph") when no grounded evidence matches.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from ..brain import lessons as lesson_store
from ..brain import records as record_store
from ..brain.search import Index, words_of
from .workbench import build_workbench_target, restricted_areas

MAX_GRAPH_HITS = 64
MAX_LEXICAL_HITS = 60
MAX_CITATIONS = 6


def _node_key(item_id: str) -> str:
    return hashlib.sha256(item_id.encode("utf-8")).hexdigest()[:16]


def ask_available(repo_root: Path, target: str) -> bool:
    """True when Glass-Box Ask is ready for ``target`` without starting any external service."""
    return target == "workbench"


def answer_workbench(repo_root: Path, question: str) -> dict[str, Any]:
    """Run grounded lexical + graph-hop retrieval over the workbench knowledge graph."""
    root = Path(repo_root).resolve()
    clean_q = " ".join(str(question or "").split())
    if not words_of(clean_q):
        return {
            "ok": True,
            "refused": True,
            "answer": "Ask a concrete question using descriptive words (area, tool, rule, or symptom).",
            "citations": [],
            "channels": {"lexical": True, "graph": True, "vector": False},
            "trace": {"graph_hits": [], "lexical_hits": [], "vector_hits": [], "o1_applied": False},
            "notice": None,
        }

    restricted = restricted_areas(root)
    status, network = build_workbench_target(root, include_open_prs=False)
    nodes = network.get("nodes") or []
    edges = network.get("edges") or []
    rels = network.get("rels") or []
    node_idx_by_key = {row[0]: idx for idx, row in enumerate(nodes)}

    # 1. Exact-word FTS5 search over non-restricted lessons + work passages.
    all_lessons = [
        l
        for l in lesson_store.load(root)
        if not (l.scope.startswith("project:") and l.scope.split(":", 1)[1].lower() in restricted)
    ]
    lesson_hits: list[lesson_store.Lesson] = []
    if all_lessons:
        idx = Index(l.searched for l in all_lessons)
        try:
            lesson_hits = [all_lessons[i] for i in idx.find(clean_q, 6)]
        finally:
            idx.close()

    all_passages = [
        p
        for p in record_store.load(root)
        if p.area.lower() not in restricted
    ]
    passage_hits: list[record_store.Passage] = []
    if all_passages:
        p_idx = Index(f"{p.heading} {p.text}" for p in all_passages)
        try:
            passage_hits = [all_passages[i] for i in p_idx.find(clean_q, 4)]
        finally:
            p_idx.close()

    # Also match direct node labels (areas, risk classes, decisions, failures, neural projects).
    label_hits: list[int] = []
    if nodes:
        n_idx = Index(str(row[2]) for row in nodes)
        try:
            label_hits = n_idx.find(clean_q, 8)
        finally:
            n_idx.close()

    lexical_hits: list[dict[str, Any]] = []
    seed_indices: list[int] = []
    seen_lex: set[str] = set()

    def add_seed(nkey: str) -> None:
        if nkey in node_idx_by_key and nkey not in seen_lex and len(lexical_hits) < MAX_LEXICAL_HITS:
            seen_lex.add(nkey)
            lexical_hits.append({"key": nkey, "kind": "node", "rank": len(lexical_hits) + 1})
            seed_indices.append(node_idx_by_key[nkey])

    citations: list[dict[str, Any]] = []
    for lesson in lesson_hits:
        nkey = _node_key(f"lessons.json/lessons/{lesson.id}")
        add_seed(nkey)
        if len(citations) < MAX_CITATIONS:
            citations.append(
                {
                    "n": len(citations) + 1,
                    "label": lesson.title[:80],
                    "scope": lesson.scope,
                    "place": f"{lesson.path}:{lesson.line}",
                    "standing": lesson.checked or "unverified",
                    "excerpt": lesson.text[:220],
                    "node_key": nkey if nkey in node_idx_by_key else None,
                }
            )

    for passage in passage_hits:
        area_key = next(
            (
                cand
                for cand in (
                    _node_key(f"areas.json/projects/{passage.area}"),
                    _node_key(f"areas.json/programs/{passage.area}"),
                    _node_key(f"areas.json/domains/{passage.area}"),
                )
                if cand in node_idx_by_key
            ),
            None,
        )
        if area_key:
            add_seed(area_key)
        if len(citations) < MAX_CITATIONS:
            citations.append(
                {
                    "n": len(citations) + 1,
                    "label": passage.heading[:80],
                    "scope": passage.area,
                    "place": passage.place,
                    "standing": passage.kind or "document",
                    "excerpt": " ".join(passage.text.split())[:220],
                    "node_key": area_key,
                }
            )

    for ni in label_hits:
        add_seed(nodes[ni][0])

    if not citations and not seed_indices:
        return {
            "ok": True,
            "refused": True,
            "answer": "Not in the graph: no lesson, area, or tracked document matched those terms.",
            "citations": [],
            "channels": {"lexical": True, "graph": True, "vector": False},
            "trace": {"graph_hits": [], "lexical_hits": [], "vector_hits": [], "o1_applied": False},
            "notice": status.get("notice"),
        }

    # 2. Bounded 2-hop BFS over compiled graph edges from lexical seeds.
    adj: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for src, dst, r_idx, code in edges:
        if code == 1:
            continue  # skip generic file-root part_of fan-out so hops trace meaningful relations
        rname = rels[r_idx] if 0 <= r_idx < len(rels) else "link"
        adj[src].append((dst, rname))
        adj[dst].append((src, rname))

    graph_hits: list[dict[str, Any]] = []
    visited: set[int] = set()
    q: deque[tuple[int, int, str | None]] = deque()
    for si in seed_indices[:8]:
        if si not in visited:
            visited.add(si)
            q.append((si, 0, None))
    while q and len(graph_hits) < MAX_GRAPH_HITS:
        cur, hop, rel_name = q.popleft()
        graph_hits.append({"node_key": nodes[cur][0], "hop": hop, "rel": rel_name})
        if hop >= 2:
            continue
        for nxt, nxt_rel in adj.get(cur, ()):
            if nxt not in visited and len(visited) < MAX_GRAPH_HITS:
                visited.add(nxt)
                q.append((nxt, hop + 1, nxt_rel))

    # 3. Compose a concise grounded explanation referencing [1]..[N].
    lines: list[str] = []
    if citations:
        parts = [f"[{c['n']}] {c['label']} ({c['scope']}, {c['standing']})" for c in citations[:4]]
        lines.append("Found " + str(len(citations)) + " grounded match(es): " + "; ".join(parts) + ".")
        first = citations[0]
        lines.append(f"Top evidence [{first['n']}]: {first['excerpt']}")
    else:
        matched_names = [str(nodes[i][2]) for i in seed_indices[:4]]
        lines.append("Matched graph node(s): " + ", ".join(matched_names) + ".")
    lines.append(
        f"Trace: {len(lexical_hits)} exact-word seed(s), {len(graph_hits)} graph node(s) within 2 hops "
        "(semantic vector index not configured)."
    )

    return {
        "ok": True,
        "refused": False,
        "answer": " ".join(lines),
        "citations": citations,
        "channels": {"lexical": True, "graph": True, "vector": False},
        "trace": {
            "graph_hits": graph_hits,
            "lexical_hits": lexical_hits,
            "vector_hits": [],
            "o1_applied": False,
        },
        "notice": status.get("notice"),
    }

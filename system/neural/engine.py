"""Compile, settle, prove, summarize, and project a neural knowledge graph in memory.

No database or external library is required. Every registered input is parsed strictly,
compiled on a deep copy, settled across all compiled inputs, proved lossless via its
inverse ``export(rows)``, and projected into privacy-filtered 2D Atlas and 3D Network
JSON structures.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import paths
from .rows import CompileError, FileRows, Refused, Rows
from .same import diff_json, same_json

DEEPEST = 100
LABEL_RE = re.compile(r"[\w '’&().,:/#+–·-]{1,72}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
PHONE_RE = re.compile(r"\d(?:[ ()-]*\d){6}")
DRIVE_PATH_RE = re.compile(r"\b[A-Za-z]:[\\/]+[A-Za-z0-9_.-]")
HOME_PATH_RE = re.compile(r"(?:/Users/|/home/|\\Users\\)[A-Za-z0-9_.-]+")
TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z_0-9.-]{0,79}")
REL_RE = re.compile(r"[a-zA-Z_][a-zA-Z_0-9.: -]{0,79}")

FLAG_CONTEXT = 1
FLAG_DROPPED = 2
FLAG_SCENE = 4
POS_XY_MAX = 5000.0
POS_Z_MAX = 1000.0
DETAIL_URL_RE = re.compile(r"^(?:/(?!/)[A-Za-z0-9_./#?=&%-]*|https?://(?:127\.0\.0\.1|localhost)(?::\d{1,5})?/[A-Za-z0-9_./#?=&%-]*)(?:\{key\})[A-Za-z0-9_./#?=&%-]*$")

DEFAULT_PALETTE = (
    "#77baff",
    "#6fd6b4",
    "#a995ff",
    "#e0a16b",
    "#ec8d8d",
    "#55cce8",
    "#d9cf6a",
)


@dataclass
class Compiled:
    file: str
    mod: Any
    doc: Any
    sha256: str
    size: int
    rows: Rows
    met: int = 0


def _pairs(pairs_list: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs_list:
        if k in out:
            raise ValueError(f"duplicate key {k!r} in one JSON object")
        out[k] = v
    return out


def _constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def _float(text: str) -> float:
    val = float(text)
    if not math.isfinite(val):
        raise ValueError(f"number {text} is out of finite JSON range")
    return val


def _holdable(text: str, at: tuple[Any, ...], what: str) -> None:
    where = paths.pointer(*at) or "the top"
    if "\x00" in text:
        raise ValueError(f"{what} at {where} contains U+0000")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{what} at {where} contains a lone surrogate") from exc


def _storable(doc: Any) -> None:
    todo: list[tuple[Any, tuple[Any, ...], int]] = [(doc, (), 0)]
    while todo:
        value, at, depth = todo.pop()
        if depth > DEEPEST:
            raise ValueError(f"nested deeper than {DEEPEST} levels at {paths.pointer(*at[:8])}/...")
        if isinstance(value, dict):
            for k, v in value.items():
                _holdable(k, at + (k,), "key")
                todo.append((v, at + (k,), depth + 1))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                todo.append((v, at + (i,), depth + 1))
        elif isinstance(value, str):
            _holdable(value, at, "text")


def parse_json_bytes(label: str, data: bytes) -> Any:
    try:
        doc = json.loads(
            data.decode("utf-8-sig"),
            object_pairs_hook=_pairs,
            parse_constant=_constant,
            parse_float=_float,
        )
        _storable(doc)
    except RecursionError as exc:
        raise CompileError(f"{label}: nested too deep to parse") from exc
    except (UnicodeDecodeError, ValueError) as exc:
        raise CompileError(f"{label}: {exc}") from exc
    return doc


def read_json(path: Path) -> tuple[Any, str, int]:
    """Read one JSON file strictly, returning ``(doc, sha256, byte_size)``."""
    data = Path(path).read_bytes()
    return parse_json_bytes(Path(path).name, data), hashlib.sha256(data).hexdigest(), len(data)


def read_folder(path: Path) -> tuple[dict[str, Any], str, int]:
    """Read all direct ``.json`` records in ``path`` as one sorted object."""
    folder = Path(path)
    if not folder.is_dir():
        raise CompileError(f"{folder}: expected a folder of JSON records")
    doc: dict[str, Any] = {}
    lines: list[str] = []
    total = 0
    for child in sorted(p for p in folder.iterdir() if p.is_file() and p.suffix == ".json"):
        child_doc, sha, size = read_json(child)
        doc[child.name] = child_doc
        lines.append(f"{sha}  {child.name}\n")
        total += size
    digest = hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()
    return doc, digest, total


def _safe_relative_input(base: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or "\\" in name or name.startswith("/") or name.endswith("/"):
        raise CompileError(f"invalid registered input path: {name!r}")
    segs = name.split("/")
    if any(seg in ("", ".", "..") for seg in segs):
        raise CompileError(f"registered input path escapes project folder: {name!r}")
    root = base.resolve()
    target = (base / name).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise CompileError(f"registered input {name!r} resolves outside {root}") from exc
    return target


def compile_inputs(folder: Path, registry: Mapping[str, Any]) -> tuple[list[Compiled], list[str]]:
    """Compile all registered inputs under ``folder``, returning ``(compiled, missing)``."""
    base = Path(folder)
    done: list[Compiled] = []
    missing: list[str] = []
    for name, mod in registry.items():
        target = _safe_relative_input(base, name)
        is_file = name.endswith(".json")
        if is_file and not target.is_file():
            missing.append(name)
            continue
        if not is_file and not target.is_dir():
            missing.append(name)
            continue
        rows = Rows(name)
        try:
            doc, sha, size = read_json(target) if is_file else read_folder(target)
            mod.compile(copy.deepcopy(doc), rows)
        except Refused as exc:
            if str(exc).startswith(name + ":"):
                raise
            raise CompileError(f"{name}: {exc}") from exc
        except RecursionError as exc:
            raise CompileError(f"{name}: nested too deep to compile") from exc
        except Exception as exc:
            raise CompileError(f"{name}: compiler failed: {type(exc).__name__}: {exc}") from exc
        done.append(Compiled(name, mod, doc, sha, size, rows))
    return done, missing


def settle(done: Sequence[Compiled]) -> None:
    """Validate parents, citations, and explicit links; settle unambiguous waiting links."""
    items: dict[str, str] = {}
    sources: dict[str, str] = {}
    answers: dict[tuple[str, str], list[str]] = defaultdict(list)
    for comp in done:
        for item_id in comp.rows.items:
            items[item_id] = comp.file
        for src_id in comp.rows.sources:
            sources[src_id] = comp.file
        for wants, value, item_id in comp.rows.handles:
            answers[(wants, value)].append(item_id)

    for comp in done:
        r = comp.rows
        for item_id, info in r.items.items():
            if info["parent"] is not None and info["parent"] not in items:
                raise CompileError(
                    f"{comp.file}: item {item_id!r} has parent {info['parent']!r}, which no compiled input holds"
                )
        for item_id, path, source_id in r.citations:
            if source_id not in sources:
                raise CompileError(
                    f"{comp.file}: {item_id!r} cites source {source_id!r} at {path!r}, which no compiled input holds"
                )
        for src, rel, dst in r.links:
            if dst not in items:
                raise CompileError(
                    f"{comp.file}: link {src!r} {rel} {dst!r} ends at an item no compiled input holds "
                    "(use Rows.wait when the target lives in another uncompiled input)"
                )
        still: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for key, wait in r.waits.items():
            src, rel, wants, value = key
            found = answers.get((wants, value), [])
            if len(found) == 1:
                if (src, rel, found[0]) not in r.links:
                    r.links[(src, rel, found[0])] = {
                        "attr": wait["attr"],
                        "said": wait["said"],
                        "props": "{}",
                    }
                comp.met += 1
            else:
                wait["why"] = (
                    "no compiled input holds it yet" if not found else f"{len(found)} items answer to it"
                )
                still[key] = wait
        r.waits = still


def _show(value: Any) -> str:
    text = (
        json.dumps(value, ensure_ascii=False)
        if isinstance(value, (dict, list, str, int, float, bool, type(None)))
        else repr(value)
    )
    return text if len(text) <= 60 else text[:57] + "..."


def prove(comp: Compiled, rows: FileRows | None = None, where: str = "its rows") -> None:
    """Prove lossless round-trip export: ``export(rows)`` must equal ``comp.doc`` by ``same_json``."""
    file_rows = rows if rows is not None else FileRows.of(comp.rows)
    try:
        back = comp.mod.export(file_rows)
    except Exception as exc:
        raise CompileError(f"{comp.file}: inverse export failed: {type(exc).__name__}: {exc}") from exc
    try:
        same = same_json(back, comp.doc)
    except (TypeError, ValueError, RecursionError) as exc:
        raise CompileError(f"{comp.file}: inverse returned non-JSON data ({type(exc).__name__}: {exc})") from exc
    if same:
        return
    diffs = diff_json(comp.doc, back, limit=6)
    summary = "; ".join(
        f"{ptr or 'the top'} (input has {_show(a)}, rows give {_show(b)})" for ptr, a, b in diffs
    )
    raise CompileError(f"{comp.file}: written back out of {where} it differs from the input at {summary}")


def input_key(name: str) -> str:
    return name.removesuffix(".json").replace("/", "_")


def summarize(done: Sequence[Compiled]) -> dict[str, Any]:
    """Build count-only 2D Atlas summary per input. Never includes claim values or private text."""
    names = {c.file: input_key(c.file) for c in done}
    if len(set(names.values())) != len(names):
        raise CompileError("two registered inputs map to the same overview key")
    kinds = {
        item_id: (names[c.file], info["kind"])
        for c in done
        for item_id, info in c.rows.items.items()
    }
    result: dict[str, Any] = {}
    for c in done:
        r = c.rows
        counts = Counter(info["kind"] for info in r.items.values())
        claim_counts = Counter(kinds[item_id][1] for item_id, _ in r.claim_rows)
        cite_counts = Counter(kinds[item_id][1] for item_id, _, _ in r.citations)
        links_by_kind: dict[str, Counter[tuple[str, str, str]]] = defaultdict(Counter)
        waiting_by_kind: dict[str, Counter[str]] = defaultdict(Counter)
        for src, rel, dst in r.links:
            links_by_kind[kinds[src][1]][(rel, *kinds[dst])] += 1
        for src, _, wants, _ in r.waits:
            waiting_by_kind[kinds[src][1]][wants] += 1
        groups: dict[str, Any] = {}
        for kind, count in counts.items():
            groups[kind] = {
                "items": count,
                "claims": claim_counts[kind],
                "citations": cite_counts[kind],
                "links": [
                    [rel, dst_input, dst_kind, n]
                    for (rel, dst_input, dst_kind), n in sorted(links_by_kind[kind].items())
                ],
                "waiting": dict(sorted(waiting_by_kind[kind].items())),
            }
        result[names[c.file]] = {"groups": groups, "sources": len(r.sources)}
    return result


def safe_label(value: Any) -> bool:
    """Allow short human display labels while blocking contact/path leaks."""
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    if not stripped or not LABEL_RE.fullmatch(stripped):
        return False
    if EMAIL_RE.search(stripped) or PHONE_RE.search(ISO_DATE_RE.sub(" ", stripped)):
        return False
    if DRIVE_PATH_RE.search(stripped) or HOME_PATH_RE.search(stripped):
        return False
    return True


def _node_key(item_id: str) -> str:
    return hashlib.sha256(item_id.encode("utf-8")).hexdigest()[:16]


def _pretty_kind(kind: str, kind_labels: Mapping[str, str] | None = None) -> str:
    if kind_labels and kind in kind_labels:
        return kind_labels[kind]
    return kind.replace("_", " ").capitalize()


def _valid_pos(value: Any) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    coords: list[float] = []
    for idx, n in enumerate(value):
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(float(n)):
            return None
        val = float(n)
        limit = POS_Z_MAX if idx == 2 else POS_XY_MAX
        if abs(val) > limit:
            return None
        coords.append(round(val * 2.0) / 2.0)
    return coords


def safe_detail_url_template(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and DETAIL_URL_RE.fullmatch(value.strip()):
        return value.strip()
    raise CompileError(
        f"detail_url_template must be a relative or loopback URL containing '{{key}}', got {value!r}"
    )


def project_network(
    done: Sequence[Compiled],
    *,
    named_kinds: set[tuple[str, str]] | None = None,
    context_kinds: set[str] | None = None,
    scene_kinds: set[tuple[str, str]] | None = None,
    detail_url_template: str | None = None,
    notice: str | None = None,
    domains: Mapping[str, dict[str, Any]] | None = None,
    input_domains: Mapping[str, str] | None = None,
    module_names: Mapping[str, str] | None = None,
    kind_labels: Mapping[str, str] | None = None,
    seed_kinds: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Emit a compact, privacy-filtered 3D network projection of all compiled items and links.

    Emits ``version: 2`` with a parallel ``pos`` array when any item provides local spatial
    coordinates via ``props={"pos": [x, y, z]}``, and ``version: 1`` otherwise.
    """
    names = {c.file: input_key(c.file) for c in done}
    if len(set(names.values())) != len(names):
        raise CompileError("two registered inputs map to the same network key")
    allow_named = named_kinds or set()
    flagged_context = context_kinds or set()
    allow_scene = scene_kinds or set()
    clean_detail_url = safe_detail_url_template(detail_url_template)

    inputs = [names[c.file] for c in done]
    input_idx = {c.file: idx for idx, c in enumerate(done)}
    kinds: list[list[Any]] = []
    kind_idx: dict[tuple[int, str], int] = {}
    nodes: list[list[Any]] = []
    positions: list[list[float] | None] = []
    any_pos = False
    item_idx: dict[str, int] = {}
    seen_keys: set[str] = set()
    rels: list[str] = []
    rel_idx: dict[str, int] = {}
    edges: list[list[int]] = []
    waiting: list[list[Any]] = []

    def rel_id(rel_name: str) -> int:
        if not isinstance(rel_name, str) or not REL_RE.fullmatch(rel_name):
            raise CompileError(f"invalid relationship label: {rel_name!r}")
        idx = rel_idx.get(rel_name)
        if idx is None:
            idx = len(rels)
            rel_idx[rel_name] = idx
            rels.append(rel_name)
        return idx

    for c in done:
        r = c.rows
        claim_counts = Counter(item_id for item_id, _ in r.claim_rows)
        cite_counts = Counter(item_id for item_id, _, _ in r.citations)
        serials: Counter[str] = Counter()
        f_idx = input_idx[c.file]
        key_name = names[c.file]
        for item_id, row in r.items.items():
            kind = row["kind"]
            if not TOKEN_RE.fullmatch(kind):
                raise CompileError(f"{c.file}: invalid item kind {kind!r}")
            k_pair = (f_idx, kind)
            k_i = kind_idx.get(k_pair)
            if k_i is None:
                k_i = len(kinds)
                kind_idx[k_pair] = k_i
                kinds.append([f_idx, kind])
            serials[kind] += 1
            nkey = _node_key(item_id)
            if nkey in seen_keys:
                raise CompileError(f"duplicate opaque node key for {item_id!r}")
            seen_keys.add(nkey)

            if kind == "file":
                label = (module_names or {}).get(key_name) or key_name.replace("_", " ").capitalize()
            elif ((c.file, kind) in allow_named or (key_name, kind) in allow_named or ("*", kind) in allow_named) and safe_label(row.get("name")):
                label = str(row["name"]).strip()
            else:
                label = f"{_pretty_kind(kind, kind_labels)} {serials[kind]}"

            props_obj = json.loads(row.get("props") or "{}") if isinstance(row.get("props"), str) else {}
            flags = FLAG_CONTEXT if kind in flagged_context else 0
            if props_obj.get("dropped") is True:
                flags |= FLAG_DROPPED
            if (c.file, kind) in allow_scene or (key_name, kind) in allow_scene or ("*", kind) in allow_scene or props_obj.get("scene") is True:
                flags |= FLAG_SCENE
            pos = _valid_pos(props_obj.get("pos")) if isinstance(props_obj, dict) else None
            if pos is not None:
                any_pos = True

            item_idx[item_id] = len(nodes)
            nodes.append([nkey, k_i, label, claim_counts[item_id], cite_counts[item_id], flags])
            positions.append(pos)

    for c in done:
        r = c.rows
        for src, rel, dst in r.links:
            if src in item_idx and dst in item_idx:
                edges.append([item_idx[src], item_idx[dst], rel_id(rel), 0])
        for item_id, row in r.items.items():
            parent = row["parent"]
            if parent is not None and item_id in item_idx and parent in item_idx:
                edges.append([item_idx[item_id], item_idx[parent], rel_id("part_of"), 1])
        for (src, _rel, wants, _val), wait in r.waits.items():
            if src in item_idx:
                if not isinstance(wants, str) or not TOKEN_RE.fullmatch(wants):
                    raise CompileError(f"{c.file}: invalid waiting target kind {wants!r}")
                why = 0 if (wait.get("why") or "").startswith("no compiled") else 1
                waiting.append([item_idx[src], wants, why])

    payload: dict[str, Any] = {
        "version": 2 if any_pos else 1,
        "notice": notice,
        "domains": dict(domains) if domains else {},
        "input_domains": dict(input_domains) if input_domains else {},
        "module_names": dict(module_names) if module_names else {},
        "kind_labels": dict(kind_labels) if kind_labels else {},
        "seed_kinds": list(seed_kinds) if seed_kinds else [],
        "context_kinds": sorted(flagged_context),
        "detail_url_template": clean_detail_url,
        "inputs": inputs,
        "kinds": kinds,
        "rels": rels,
        "nodes": nodes,
        "edges": edges,
        "waiting": waiting,
    }
    if any_pos:
        payload["pos"] = positions
    return payload


def validate_snapshot(snapshot: Mapping[str, Any]) -> list[str]:
    """Validate a 2D Atlas / status snapshot; return list of error strings (empty = valid)."""
    errors: list[str] = []
    if not isinstance(snapshot, Mapping):
        return ["snapshot must be a JSON object"]
    for key in ("version", "target", "title", "files", "folders", "graph", "phases"):
        if key not in snapshot:
            errors.append(f"snapshot missing required key {key!r}")
    if snapshot.get("version") != 1:
        errors.append(f"snapshot version must be 1, got {snapshot.get('version')!r}")
    graph = snapshot.get("graph")
    if graph is not None:
        if not isinstance(graph, Mapping):
            errors.append("snapshot.graph must be an object or null")
        else:
            for inp, doc in graph.items():
                if not isinstance(doc, Mapping) or not isinstance(doc.get("groups"), Mapping):
                    errors.append(f"snapshot.graph[{inp!r}] missing 'groups'")
                    continue
                for kind, g in doc["groups"].items():
                    if not isinstance(g, Mapping):
                        errors.append(f"group {inp}/{kind} must be an object")
                        continue
                    for num in ("items", "claims", "citations"):
                        if not isinstance(g.get(num), int) or isinstance(g.get(num), bool) or g[num] < 0:
                            errors.append(f"group {inp}/{kind} has invalid {num}: {g.get(num)!r}")
                    if not isinstance(g.get("links"), list):
                        errors.append(f"group {inp}/{kind} missing links list")
                    if not isinstance(g.get("waiting"), Mapping):
                        errors.append(f"group {inp}/{kind} missing waiting map")
    phases = snapshot.get("phases")
    if not isinstance(phases, list):
        errors.append("snapshot.phases must be a list")
    else:
        for i, phase in enumerate(phases):
            if not isinstance(phase, Mapping) or not phase.get("id") or not phase.get("title"):
                errors.append(f"phases[{i}] must have 'id' and 'title'")
            if not isinstance(phase.get("steps"), list):
                errors.append(f"phases[{i}] must have a 'steps' list")
    return errors


def validate_network(network: Mapping[str, Any]) -> list[str]:
    """Validate a 3D Network projection (v1 or v2 with spatial ``pos``) and privacy invariants."""
    errors: list[str] = []
    if not isinstance(network, Mapping):
        return ["network must be a JSON object"]
    ver = network.get("version")
    if ver not in (1, 2):
        errors.append(f"network version must be 1 or 2, got {ver!r}")
    for key in ("inputs", "kinds", "rels", "nodes", "edges", "waiting"):
        if not isinstance(network.get(key), list):
            errors.append(f"network missing list {key!r}")
    if errors:
        return errors

    detail_url = network.get("detail_url_template")
    if detail_url is not None and (not isinstance(detail_url, str) or not DETAIL_URL_RE.fullmatch(detail_url)):
        errors.append(f"network has unsafe detail_url_template: {detail_url!r}")

    n_inputs = len(network["inputs"])
    n_kinds = len(network["kinds"])
    n_rels = len(network["rels"])
    n_nodes = len(network["nodes"])

    if ver == 2:
        pos_list = network.get("pos")
        if not isinstance(pos_list, list) or len(pos_list) != n_nodes:
            errors.append("network v2 must provide a 'pos' list matching len(nodes)")
        else:
            for i, p in enumerate(pos_list):
                if p is not None and _valid_pos(p) is None:
                    errors.append(f"pos[{i}] invalid or out of bounds: {p!r}")

    for i, entry in enumerate(network["kinds"]):
        if not isinstance(entry, list) or len(entry) != 2 or not (0 <= entry[0] < n_inputs):
            errors.append(f"kinds[{i}] invalid: {entry!r}")

    seen: set[str] = set()
    for i, row in enumerate(network["nodes"]):
        if not isinstance(row, list) or len(row) != 6:
            errors.append(f"nodes[{i}] must have 6 fields")
            continue
        key, ki, label, claims, cites, flags = row
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{16}", key):
            errors.append(f"nodes[{i}] key must be 16 lowercase hex chars, got {key!r}")
        elif key in seen:
            errors.append(f"nodes[{i}] duplicate key {key!r}")
        else:
            seen.add(key)
        if not isinstance(ki, int) or not (0 <= ki < n_kinds):
            errors.append(f"nodes[{i}] invalid kind index {ki!r}")
        if not safe_label(label):
            errors.append(f"nodes[{i}] label failed privacy/safety check: {label!r}")
        for num_name, num in (("claims", claims), ("cites", cites), ("flags", flags)):
            if not isinstance(num, int) or isinstance(num, bool) or num < 0:
                errors.append(f"nodes[{i}] invalid {num_name}: {num!r}")

    for i, edge in enumerate(network["edges"]):
        if not isinstance(edge, list) or len(edge) != 4:
            errors.append(f"edges[{i}] must have 4 fields")
            continue
        src, dst, ri, code = edge
        if not (isinstance(src, int) and 0 <= src < n_nodes and isinstance(dst, int) and 0 <= dst < n_nodes):
            errors.append(f"edges[{i}] out-of-range endpoints: {edge!r}")
        if not (isinstance(ri, int) and 0 <= ri < n_rels):
            errors.append(f"edges[{i}] out-of-range rel index: {ri!r}")
        if code not in (0, 1):
            errors.append(f"edges[{i}] code must be 0 or 1, got {code!r}")

    for i, w in enumerate(network["waiting"]):
        if not isinstance(w, list) or len(w) != 3:
            errors.append(f"waiting[{i}] must have 3 fields")
            continue
        src, target, why = w
        if not (isinstance(src, int) and 0 <= src < n_nodes):
            errors.append(f"waiting[{i}] out-of-range node index: {src!r}")
        if not isinstance(target, str) or not TOKEN_RE.fullmatch(target):
            errors.append(f"waiting[{i}] invalid target kind: {target!r}")
        if why not in (0, 1):
            errors.append(f"waiting[{i}] why code must be 0 or 1, got {why!r}")

    return errors

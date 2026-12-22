"""In-memory graph rows emitted by a compiler (``Rows``) and read back by its inverse (``FileRows``).

Compilers are plain Python functions ``compile(doc, out)`` and ``export(rows)`` with
no database connections or SQL. The engine checks invariants immediately on each call
and verifies cross-file links and lossless round-trip export afterward.
"""

from __future__ import annotations

import datetime
import json
import math
from collections import Counter, defaultdict, namedtuple
from typing import Any, Iterable

from . import paths

Item = namedtuple("Item", "id kind pointer parent")
Source = namedtuple("Source", "id kind pointer title body dated by ref")


class Refused(Exception):
    """Base error for a graph build, export, or validation refusal."""


class CompileError(Refused):
    """Raised when an input cannot be compiled cleanly; names the input, place, and reason."""


def exact(value: Any) -> str:
    """Serialize ``value`` as exact JSON text, refusing non-JSON types, NaN, and Infinity."""
    _native(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _native(value: Any) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CompileError(f"{value!r} is not a finite JSON number")
        return
    if isinstance(value, list):
        for entry in value:
            _native(entry)
        return
    if isinstance(value, dict):
        for k, entry in value.items():
            if not isinstance(k, str):
                raise CompileError(f"object keys must be text, not {k!r}")
            _native(entry)
        return
    raise CompileError(f"{value!r} ({type(value).__name__}) is not a JSON value")


def _text(value: Any, what: str, *, allow_none: bool = False) -> str | None:
    if (value is None and allow_none) or (isinstance(value, str) and value != ""):
        return value
    raise CompileError(f"{what} must be non-empty text, not {value!r}")


class Rows:
    """Rows emitted for one compiled input (single JSON file or folder of records)."""

    def __init__(self, file: str) -> None:
        self.file = file
        self.sources: dict[str, dict[str, Any]] = {}
        self.items: dict[str, dict[str, Any]] = {}
        self.claim_rows: dict[tuple[str, str], tuple[str, str | None]] = {}
        self.citations: dict[tuple[str, str, str], None] = {}
        self.links: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.waits: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        self.handles: dict[tuple[str, str, str], None] = {}

    def _own(self, item_id: Any, what: str) -> None:
        if not isinstance(item_id, str) or not (item_id == self.file or item_id.startswith(self.file + "/")):
            raise CompileError(
                f"{self.file}: {what} id {item_id!r} must be {self.file!r} or start with {self.file + '/'!r}"
            )

    def _made(self, item_id: Any, doing: str) -> None:
        if item_id not in self.items:
            raise CompileError(
                f"{self.file}: {doing} names item {item_id!r}, which this input has not created yet (create the item first)"
            )

    def _once(self, table: dict[Any, Any], key: Any, what: str) -> None:
        if key in table:
            raise CompileError(f"{self.file}: duplicate {what}: {key!r}")

    def item(
        self,
        item_id: str,
        kind: str,
        pointer: str,
        *,
        parent: str | None = None,
        name: str | None = None,
        props: dict[str, Any] | None = None,
    ) -> str:
        """Register an item. ``name`` and ``props`` aid lookup only; ``export`` never reads them."""
        self._own(item_id, "item")
        self._once(self.items, item_id, "item")
        if not isinstance(pointer, str):
            raise CompileError(f"{self.file}: item {item_id!r} needs a string pointer")
        self.items[item_id] = {
            "kind": _text(kind, "item kind"),
            "pointer": pointer,
            "parent": _text(parent, "item parent", allow_none=True),
            "name": _text(name, "item name", allow_none=True),
            "props": exact(props or {}),
        }
        return item_id

    def claim(self, item_id: str, attr: str, value: Any, *, said: str | None = None) -> None:
        """Record one exact value of an item with optional verbatim provenance/trust words (``said``)."""
        self._made(item_id, "claim")
        if not isinstance(attr, str) or attr == "":
            raise CompileError(f"{self.file}: claim on {item_id!r} needs a non-empty attr path")
        self._once(self.claim_rows, (item_id, attr), "claim")
        self.claim_rows[(item_id, attr)] = (exact(value), _text(said, "claim said", allow_none=True))

    def claims(
        self,
        item_id: str,
        record: dict[str, Any],
        *,
        skip: Iterable[str] = (),
        said: str | None = None,
    ) -> int:
        """Record every leaf value of ``record`` as a claim, skipping top-level keys in ``skip``."""
        if not isinstance(record, dict):
            raise CompileError(f"{self.file}: record of {item_id!r} must be a JSON object")
        pairs = paths.flatten(record, skip)
        for attr, value in pairs:
            self.claim(item_id, attr, value, said=said)
        return len(pairs)

    def source(
        self,
        source_id: str,
        kind: str,
        pointer: str,
        *,
        body: str | None = None,
        title: str | None = None,
        dated: str | datetime.date | None = None,
        by: str | None = None,
        ref: str | None = None,
    ) -> str:
        """Register a cited source defined by this input."""
        self._own(source_id, "source")
        self._once(self.sources, source_id, "source")
        parsed_date: datetime.date | None = None
        if isinstance(dated, str):
            try:
                parsed_date = datetime.date.fromisoformat(dated)
            except ValueError as exc:
                raise CompileError(f"{self.file}: source {source_id!r} has invalid ISO date {dated!r}") from exc
        elif isinstance(dated, datetime.date) and not isinstance(dated, datetime.datetime):
            parsed_date = dated
        elif dated is not None:
            raise CompileError(f"{self.file}: source {source_id!r} dated {dated!r} is not a date")
        if body is not None and not isinstance(body, str):
            raise CompileError(f"{self.file}: source {source_id!r} body must be text")
        if not isinstance(pointer, str):
            raise CompileError(f"{self.file}: source {source_id!r} needs a string pointer")
        self.sources[source_id] = {
            "kind": _text(kind, "source kind"),
            "pointer": pointer,
            "body": body,
            "title": _text(title, "source title", allow_none=True),
            "dated": parsed_date,
            "by": _text(by, "source by", allow_none=True),
            "ref": _text(ref, "source ref", allow_none=True),
        }
        return source_id

    def cite(self, item_id: str, path: str, source_id: str) -> None:
        """Record that ``path`` on ``item_id`` cites ``source_id`` (never copied down onto child claims)."""
        self._made(item_id, "citation")
        key = (
            item_id,
            _text(path, "citation path") or "",
            _text(source_id, "citation source") or "",
        )
        self._once(self.citations, key, "citation")
        self.citations[key] = None

    def link(
        self,
        src: str,
        rel: str,
        dst: str,
        *,
        attr: str | None = None,
        said: str | None = None,
        props: dict[str, Any] | None = None,
    ) -> None:
        """Create a directed typed link to an item whose id is known."""
        self._made(src, "link")
        key = (src, _text(rel, "link rel") or "", _text(dst, "link dst") or "")
        self._once(self.links, key, "link")
        self.links[key] = {
            "attr": _text(attr, "link attr", allow_none=True),
            "said": _text(said, "link said", allow_none=True),
            "props": exact(props or {}),
        }

    def wait(
        self,
        src: str,
        rel: str,
        wants: str,
        value: str,
        *,
        attr: str | None = None,
        said: str | None = None,
    ) -> None:
        """Record a link whose target may live in another input (resolved by handle or kept explicit)."""
        self._made(src, "waiting link")
        key = (
            src,
            _text(rel, "waiting link rel") or "",
            _text(wants, "waiting target kind") or "",
            _text(value, "waiting target name") or "",
        )
        self._once(self.waits, key, "waiting link")
        self.waits[key] = {
            "attr": _text(attr, "waiting link attr", allow_none=True),
            "said": _text(said, "waiting link said", allow_none=True),
            "why": None,
        }

    def handle(self, wants: str, value: str, item_id: str) -> None:
        """Advertise that ``item_id`` answers to ``(wants, value)`` for cross-input links."""
        self._made(item_id, "handle")
        key = (_text(wants, "handle kind") or "", _text(value, "handle value") or "", item_id)
        self._once(self.handles, key, "handle")
        self.handles[key] = None

    def counts(self) -> dict[str, Any]:
        return {
            "items": Counter(info["kind"] for info in self.items.values()),
            "sources": len(self.sources),
            "claims": len(self.claim_rows),
            "citations": len(self.citations),
            "links": Counter(k[1] for k in self.links),
            "waiting": Counter(k[2] for k in self.waits),
        }


class FileRows:
    """Restricted view handed to ``export(rows)``: identity, claims, citations, and sources only.

    Derived columns (``name``, ``props``, ``said``, links, waiting links, handles) are
    deliberately absent so round-trip export proves the claims alone are lossless.
    """

    def __init__(
        self,
        file: str,
        items: list[tuple[str, str, str, str | None]],
        claims: list[tuple[str, str, str]],
        citations: list[tuple[str, str, str]],
        sources: list[tuple[str, str, str, str | None, str | None, datetime.date | None, str | None, str | None]],
    ) -> None:
        self.file = file
        self.items = [Item(*row) for row in items]
        self.sources = [Source(*row) for row in sources]
        self._by_id = {it.id: it for it in self.items}
        self._kids: dict[str | None, list[Item]] = defaultdict(list)
        for it in self.items:
            self._kids[it.parent].append(it)
        self._claims: dict[str, list[tuple[str, Any]]] = defaultdict(list)
        self._citations: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for item_id, attr, raw in claims:
            self._claims[item_id].append((attr, json.loads(raw)))
        for item_id, path, source_id in citations:
            self._citations[item_id].append((path, source_id))

    @classmethod
    def of(cls, rows: Rows) -> FileRows:
        return cls(
            rows.file,
            [(item_id, info["kind"], info["pointer"], info["parent"]) for item_id, info in rows.items.items()],
            [(item_id, attr, raw) for (item_id, attr), (raw, _said) in rows.claim_rows.items()],
            list(rows.citations),
            [
                (
                    src_id,
                    s["kind"],
                    s["pointer"],
                    s["title"],
                    s["body"],
                    s["dated"],
                    s["by"],
                    s["ref"],
                )
                for src_id, s in rows.sources.items()
            ],
        )

    def item(self, item_id: str) -> Item:
        return self._by_id[item_id]

    def children(self, parent: str | None = None, kind: str | None = None) -> list[Item]:
        return [it for it in self._kids.get(parent, []) if kind is None or it.kind == kind]

    def of_kind(self, kind: str) -> list[Item]:
        return [it for it in self.items if it.kind == kind]

    def claims(self, item_id: str) -> list[tuple[str, Any]]:
        return list(self._claims.get(item_id, []))

    def record(self, item_id: str) -> dict[str, Any]:
        return paths.unflatten(self._claims.get(item_id, []))

    def citations(self, item_id: str) -> list[tuple[str, str]]:
        return list(self._citations.get(item_id, []))


def sources_of(file_rows: FileRows, item_id: str, attr: str) -> list[str]:
    """Resolve source IDs citing ``(item_id, attr)`` via nearest enclosing path and parent chain."""
    cur_id: str | None = item_id
    cur_attr = attr
    while cur_id is not None:
        item = file_rows.item(cur_id)
        cites_by_path: dict[str, list[str]] = defaultdict(list)
        for path, src_id in file_rows.citations(cur_id):
            cites_by_path[path].append(src_id)
        for candidate in paths.enclosing(cur_attr):
            plain = ".".join(paths.split(candidate))
            if candidate in cites_by_path:
                return list(cites_by_path[candidate])
            if plain in cites_by_path:
                return list(cites_by_path[plain])
        if item.parent is None or item.parent not in file_rows._by_id:
            break
        parent = file_rows.item(item.parent)
        rel_parts = paths.parts(item.pointer)[len(paths.parts(parent.pointer)):]
        if not rel_parts:
            break
        cur_attr = paths.join(rel_parts + paths.split(cur_attr))
        cur_id = item.parent
    return []

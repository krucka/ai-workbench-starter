"""Starter lossless compiler for ``sample.json``.

Demonstrates the exact contract every compiler in this project follows:
- ``compile(doc, out)`` emits items, exact claims, sources, citations, links,
  handles, and waiting links onto ``out`` (``system.neural.Rows``).
- ``export(rows)`` rebuilds the exact original JSON document from ``rows``
  (``system.neural.FileRows``) alone, verified by ``same_json``.
"""

from __future__ import annotations

from typing import Any

from system.neural import FileRows, Rows, pointer


def compile(doc: dict[str, Any], out: Rows) -> None:
    file_id = out.file
    out.item(file_id, "file", "", name="Starter sample")
    out.claims(file_id, doc, skip=("topics", "records", "sources"))

    source_ids: dict[str, str] = {}
    for idx, src in enumerate(doc.get("sources") or []):
        sid = f"{file_id}/sources/{src['id']}"
        source_ids[src["id"]] = sid
        out.source(
            sid,
            src.get("kind", "note"),
            pointer("sources", idx),
            title=src.get("title"),
            body=src.get("body"),
            dated=src.get("dated"),
            ref=src.get("ref"),
        )

    for idx, topic in enumerate(doc.get("topics") or []):
        tid = f"{file_id}/topics/{topic['id']}"
        out.item(tid, "topic", pointer("topics", idx), parent=file_id, name=topic.get("name"))
        out.claims(tid, topic, skip=("id",))
        out.handle("topic", topic["id"], tid)

    for idx, rec in enumerate(doc.get("records") or []):
        rid = f"{file_id}/records/{rec['id']}"
        out.item(rid, "record", pointer("records", idx), parent=file_id, name=rec.get("name"))
        out.claims(rid, rec, skip=("id", "source_id"))
        if rec.get("topic"):
            out.wait(rid, "belongs_to", "topic", rec["topic"], attr="topic")
        if rec.get("depends_on"):
            out.wait(rid, "depends_on", "external_spec", rec["depends_on"], attr="depends_on")
        if rec.get("source_id"):
            out.cite(rid, "status", source_ids[rec["source_id"]])


def export(rows: FileRows) -> dict[str, Any]:
    file_id = rows.file
    doc = rows.record(file_id)

    sources = []
    for src in rows.sources:
        entry: dict[str, Any] = {"id": src.id.rsplit("/", 1)[-1], "kind": src.kind}
        if src.title is not None:
            entry["title"] = src.title
        if src.body is not None:
            entry["body"] = src.body
        if src.dated is not None:
            entry["dated"] = src.dated.isoformat()
        if src.ref is not None:
            entry["ref"] = src.ref
        sources.append(entry)
    doc["sources"] = sources

    topics = []
    for item in rows.children(file_id, kind="topic"):
        rec = rows.record(item.id)
        rec["id"] = item.id.rsplit("/", 1)[-1]
        topics.append(rec)
    doc["topics"] = topics

    records = []
    for item in rows.children(file_id, kind="record"):
        rec = rows.record(item.id)
        rec["id"] = item.id.rsplit("/", 1)[-1]
        cites = rows.citations(item.id)
        if cites:
            rec["source_id"] = cites[0][1].rsplit("/", 1)[-1]
        records.append(rec)
    doc["records"] = records
    return doc

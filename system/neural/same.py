"""Exact JSON equality and structural diff for lossless round-trip proofs.

A value's type counts: ``1``, ``1.0``, and ``True`` are three different JSON values,
which Python's ``==`` conflates (``1 == 1.0 == True``). List order counts; object
key order does not.
"""

from __future__ import annotations

import json
from typing import Any

MISSING = type("Missing", (), {"__repr__": lambda self: "<nothing>"})()


def canon(doc: Any) -> str:
    """Canonical compact JSON text for exact value and type comparison."""
    return json.dumps(doc, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def same_json(a: Any, b: Any) -> bool:
    """True when two JSON documents hold identical values, types, and list orders."""
    return canon(a) == canon(b)


def _pointer(parts: list[Any]) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def diff_json(a: Any, b: Any, limit: int = 50) -> list[tuple[str, Any, Any]]:
    """Return up to ``limit`` differences as ``[(json_pointer, a_val, b_val)]``."""
    out: list[tuple[str, Any, Any]] = []

    def walk(x: Any, y: Any, at: list[Any]) -> None:
        if len(out) >= limit:
            return
        if isinstance(x, dict) and isinstance(y, dict):
            for key in sorted(set(x) | set(y)):
                walk(x.get(key, MISSING), y.get(key, MISSING), at + [key])
        elif isinstance(x, list) and isinstance(y, list):
            for idx in range(max(len(x), len(y))):
                walk(x[idx] if idx < len(x) else MISSING, y[idx] if idx < len(y) else MISSING, at + [idx])
        elif x is MISSING or y is MISSING or canon(x) != canon(y):
            out.append((_pointer(at), x, y))

    walk(a, b, [])
    return out

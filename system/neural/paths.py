"""JSON Pointers and dotted claim paths for decomposing records into claims.

An item's ``pointer`` records where it sits in its source file as a JSON Pointer
(RFC 6901), e.g. ``/items/0/tags``.

A claim's ``attr`` is the dotted key path from an item down to one leaf value, e.g.
``settings.timeout``. Literal dots and backslashes in keys are escaped with a
backslash so ``split(join(keys)) == keys`` for every string key.

Grain rule: every non-empty dict is opened into claims for its keys; strings,
numbers, booleans, null, lists, and empty dicts are each a single claim value.
Lists are never split automatically.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence


def join(keys: Sequence[str]) -> str:
    return ".".join(k.replace("\\", "\\\\").replace(".", "\\.") for k in keys)


def split(attr: str) -> list[str]:
    keys: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(attr):
        ch = attr[i]
        if ch == "\\" and i + 1 < len(attr):
            cur.append(attr[i + 1])
            i += 2
        elif ch == ".":
            keys.append("".join(cur))
            cur = []
            i += 1
        else:
            cur.append(ch)
            i += 1
    keys.append("".join(cur))
    return keys


def pointer(*parts_in: Any) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts_in)


def parts(pointer_str: str) -> list[str]:
    if pointer_str == "":
        return []
    if not pointer_str.startswith("/"):
        raise ValueError(f"not a JSON Pointer: {pointer_str!r}")
    return [p.replace("~1", "/").replace("~0", "~") for p in pointer_str[1:].split("/")]


def flatten(record: dict[str, Any], skip: Iterable[str] = ()) -> list[tuple[str, Any]]:
    """Decompose ``record`` into ``[(attr, value)]`` in key order, skipping top-level keys in ``skip``."""
    skipped = set(skip)
    out: list[tuple[str, Any]] = []

    def walk(value: Any, keys: list[str]) -> None:
        if isinstance(value, dict) and value:
            for k, v in value.items():
                walk(v, keys + [k])
        else:
            out.append((join(keys), value))

    for k, v in record.items():
        if k not in skipped:
            walk(v, [k])
    return out


def unflatten(pairs: Sequence[tuple[str, Any]]) -> dict[str, Any]:
    """Reconstruct the nested dict that :func:`flatten` took apart."""
    doc: dict[str, Any] = {}
    for attr, value in pairs:
        keys = split(attr)
        cur: Any = doc
        for k in keys[:-1]:
            cur = cur.setdefault(k, {})
            if not isinstance(cur, dict):
                raise ValueError(f"{attr!r} is both a value and a group of values")
        if keys[-1] in cur:
            raise ValueError(f"{attr!r} is present twice, or is both a value and a group of values")
        cur[keys[-1]] = value
    return doc


def enclosing(attr: str) -> list[str]:
    """Return ``attr`` and each enclosing path, nearest first (e.g. ``['a.b.c', 'a.b', 'a']``)."""
    keys = split(attr)
    return [join(keys[:n]) for n in range(len(keys), 0, -1)]

"""Word search over short texts, with SQLite's own ranked full-text index (FTS5, BM25).

The index is built in memory on every call, so it is never stale and there is nothing
to maintain on disk. Words match by their Porter stem ("sensors" finds "sensor"), and
camelCase identifiers are split into searchable tokens.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable

_WORD = re.compile(r"\w{2,}")
_HUMP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
COMMON = frozenset(
    "a an the and or of to in on at for with by from is are was were be been it its this that these those as not no "
    "but if then than so such into over under after before when while which who what where how can could should would "
    "may might must will just only also any all each every one two their there they them he she his her you your i we "
    "our us do does did done has have had having about against between through during without within because until "
    "again more most other some same own both few very s t".split()
)


def words_of(text: str) -> list[str]:
    """The words of a query that can tell texts apart, in order, each once."""
    return [word for word in dict.fromkeys(_WORD.findall(text.lower())) if word not in COMMON]


class Index:
    def __init__(self, texts: Iterable[str]):
        self._db = sqlite3.connect(":memory:")
        self._db.execute("create virtual table t using fts5(body, tokenize='porter unicode61')")
        rows = ((n, f"{_HUMP.sub(' ', text)} {text}") for n, text in enumerate(texts))
        self._db.executemany("insert into t(rowid, body) values (?, ?)", rows)

    def close(self) -> None:
        db = getattr(self, "_db", None)
        if db is not None:
            db.close()
            self._db = None

    def __del__(self) -> None:
        self.close()

    def find(self, query: str, limit: int) -> list[int]:
        """Positions of the texts that share a word with the query, best first."""
        words = words_of(query)
        if not words or limit < 1 or self._db is None:
            return []
        match = " OR ".join(f'"{word}"' for word in words)
        rows = self._db.execute(
            "select rowid from t where t match ? order by bm25(t), rowid limit ?",
            (match, limit),
        )
        return [row[0] for row in rows]

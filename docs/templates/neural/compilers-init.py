"""Compiler registry for {{title}}'s neural knowledge graph.

Add single JSON files to ``FILES`` and folders of JSON records to ``FOLDERS``.
Paths are relative to ``data_root`` in ``../manifest.json``.
"""

from __future__ import annotations

from . import sample

FILES = {
    "sample.json": sample,
}

FOLDERS = {}

ALL = {**FILES, **FOLDERS}

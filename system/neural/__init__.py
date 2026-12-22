"""Standard-library neural knowledge-graph core for an AI workbench.

Provides lossless JSON compilation, exact-type round-trip verification
(``same_json`` / ``diff_json``), unresolved waiting-link tracking, privacy-filtered
2D atlas and 3D network projections, and a loopback-only viewer server.

Zero external dependencies: Python 3.10+ standard library only.
"""

from __future__ import annotations

from .engine import (
    Compiled,
    compile_inputs,
    project_network,
    prove,
    read_folder,
    read_json,
    settle,
    summarize,
    validate_network,
    validate_snapshot,
)
from .paths import enclosing, flatten, join, parts, pointer, split, unflatten
from .rows import CompileError, FileRows, Item, Refused, Rows, Source, exact, sources_of
from .same import MISSING, canon, diff_json, same_json
from .workbench import (
    build_project_target,
    build_target,
    build_workbench_target,
    discover_targets,
)

__all__ = [
    "Compiled",
    "CompileError",
    "FileRows",
    "Item",
    "MISSING",
    "Refused",
    "Rows",
    "Source",
    "build_project_target",
    "build_target",
    "build_workbench_target",
    "canon",
    "compile_inputs",
    "diff_json",
    "discover_targets",
    "enclosing",
    "exact",
    "flatten",
    "join",
    "parts",
    "pointer",
    "project_network",
    "prove",
    "read_folder",
    "read_json",
    "same_json",
    "settle",
    "sources_of",
    "split",
    "summarize",
    "unflatten",
    "validate_network",
    "validate_snapshot",
]

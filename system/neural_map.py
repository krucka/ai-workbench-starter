#!/usr/bin/env python3
"""Command-line interface for the workbench's neural knowledge graphs and 2D/3D viewer.

Commands::

    python system/neural_map.py targets                     # list workbench + neural projects
    python system/neural_map.py check                       # compile, prove, and validate every target
    python system/neural_map.py check --target <project>    # verify one project's graph and map
    python system/neural_map.py build --out scratch/map     # write a static offline 2D/3D bundle
    python system/neural_map.py serve --port 8765           # open the live viewer on 127.0.0.1

Standard library only. Exits 0 on success, 1 when a target fails compilation, round-trip
proof, or privacy validation, and 2 on invalid arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from system.neural.rows import Refused  # noqa: E402
from system.neural.server import export_static_bundle, make_server  # noqa: E402
from system.neural.workbench import build_target, discover_targets  # noqa: E402


def _summary_counts(status: dict[str, Any], network: dict[str, Any]) -> dict[str, Any]:
    graph = status.get("graph") or {}
    items = 0
    claims = 0
    links = 0
    waiting = 0
    for doc in graph.values():
        for g in (doc.get("groups") or {}).values():
            items += g.get("items", 0)
            claims += g.get("claims", 0)
            links += sum(edge[3] for edge in (g.get("links") or []))
            waiting += sum((g.get("waiting") or {}).values())
    return {
        "target": status["target"],
        "title": status["title"],
        "inputs": len(status.get("files") or []) + len(status.get("folders") or []),
        "items": items,
        "claims": claims,
        "links": links,
        "waiting": waiting,
        "network_nodes": len(network.get("nodes") or []),
        "network_edges": len(network.get("edges") or []),
    }


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build, verify, and serve the workbench's neural knowledge-graph 2D atlas and 3D viewer."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("targets", help="List available neural map targets (workbench plus neural projects).")

    chk = sub.add_parser("check", help="Compile, prove round-trip export, and validate target(s).")
    chk.add_argument("--target", default="all", help="Target id ('all', 'workbench', or a project slug).")

    bld = sub.add_parser("build", help="Print a target summary or export a static offline viewer bundle.")
    bld.add_argument("--target", default="all", help="Target id ('all', 'workbench', or a project slug).")
    bld.add_argument("--out", type=Path, help="Output folder for a self-contained offline 2D/3D HTML bundle.")

    srv = sub.add_parser("serve", help="Serve the interactive 2D atlas and 3D viewer on 127.0.0.1.")
    srv.add_argument("--port", type=int, default=8765, help="Loopback port (default: 8765; 0 picks a free port).")
    srv.add_argument("--target", default="workbench", help="Initial target shown in the printed URL.")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    repo_root: Path | None = None,
    stdout: Any = sys.stdout,
    stderr: Any = sys.stderr,
) -> int:
    args = make_parser().parse_args(argv)
    root = (repo_root or REPO_ROOT).resolve()
    reconfigure = getattr(stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8", errors="replace")

    try:
        if args.command == "targets":
            print(json.dumps({"targets": discover_targets(root)}, indent=2, ensure_ascii=False), file=stdout)
            return 0

        if args.command == "check":
            targets = discover_targets(root)
            selected = targets if args.target == "all" else [t for t in targets if t["id"] == args.target]
            if not selected:
                print(f"neural_map.py: unknown target {args.target!r}", file=stderr)
                return 1
            results = []
            failures = []
            for entry in selected:
                tid = entry["id"]
                try:
                    status, network = build_target(root, tid)
                except Refused as exc:
                    failures.append({"target": tid, "error": str(exc)})
                else:
                    results.append(_summary_counts(status, network))
            report = {"ok": not failures, "checked": results, "failures": failures}
            print(json.dumps(report, indent=2, ensure_ascii=False), file=stdout)
            return 0 if not failures else 1

        if args.command == "build":
            if args.out is not None:
                info = export_static_bundle(root, args.out, target=args.target)
                print(json.dumps(info, indent=2, ensure_ascii=False), file=stdout)
                return 0
            tid = "workbench" if args.target == "all" else args.target
            status, network = build_target(root, tid)
            print(json.dumps(_summary_counts(status, network), indent=2, ensure_ascii=False), file=stdout)
            return 0

        if args.command == "serve":
            server = make_server(root, host="127.0.0.1", port=args.port)
            actual_port = server.server_address[1]
            suffix = f"?target={args.target}" if args.target and args.target != "workbench" else ""
            print(f"Serving neural map (read-only loopback) at http://127.0.0.1:{actual_port}/{suffix}", file=stdout, flush=True)
            print("Press Ctrl+C to stop.", file=stdout, flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0

    except (Refused, OSError, ValueError) as exc:
        print(f"neural_map.py: {exc}", file=stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

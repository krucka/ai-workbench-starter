"""Loopback-only HTTP server and static offline bundle exporter for the 2D/3D neural viewer.

Read-only: never writes into the repository, never binds a non-loopback address, and
serves only an allowlisted set of static viewer files plus the three JSON API endpoints.
"""

from __future__ import annotations

import json
import shutil
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .rows import Refused
from .workbench import build_target, discover_targets

VIEWER_DIR = Path(__file__).resolve().parent / "viewer"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
STATIC_FILES: dict[str, str] = {
    "index.html": "text/html; charset=utf-8",
    "map.css": "text/css; charset=utf-8",
    "art.js": "application/javascript; charset=utf-8",
    "atlas.js": "application/javascript; charset=utf-8",
    "network_3d_core.js": "application/javascript; charset=utf-8",
    "network_3d.js": "application/javascript; charset=utf-8",
}


def export_static_bundle(
    repo_root: Path,
    out_dir: Path,
    *,
    target: str | None = None,
) -> dict[str, Any]:
    """Export a self-contained static 2D Atlas + 3D Network bundle that opens offline."""
    root = Path(repo_root).resolve()
    dest = Path(out_dir).resolve()
    targets = discover_targets(root)
    if target and target != "all":
        targets = [t for t in targets if t["id"] == target]
        if not targets:
            raise Refused(f"unknown target {target!r}")

    bundle_targets: dict[str, dict[str, Any]] = {}
    for entry in targets:
        tid = entry["id"]
        status, graph = build_target(root, tid)
        bundle_targets[tid] = {"status": status, "graph": graph}

    dest.mkdir(parents=True, exist_ok=True)
    for filename in STATIC_FILES:
        src = VIEWER_DIR / filename
        if not src.is_file():
            raise Refused(f"missing viewer asset {src}")
        shutil.copyfile(src, dest / filename)

    data_dir = dest / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "targets.json").write_text(
        json.dumps({"targets": targets}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    for tid, payload in bundle_targets.items():
        tdir = data_dir / tid
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "status.json").write_text(
            json.dumps(payload["status"], ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        (tdir / "graph.json").write_text(
            json.dumps(payload["graph"], ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    inline_json = json.dumps(
        {"targets": targets, "data": bundle_targets},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")
    (data_dir / "bundle.js").write_text(
        f"window.__NEURAL_BUNDLE__ = {inline_json};\n",
        encoding="utf-8",
        newline="\n",
    )
    return {
        "out": str(dest),
        "targets": [t["id"] for t in targets],
        "index": str(dest / "index.html"),
    }


def make_server(repo_root: Path, *, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """Create a read-only loopback ``ThreadingHTTPServer`` for ``repo_root``."""
    if host not in LOOPBACK_HOSTS:
        raise Refused(f"refusing non-loopback host {host!r}; the neural map serves on loopback only")
    root = Path(repo_root).resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self._send(status, "application/json; charset=utf-8", body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            if path == "/api/targets":
                self._send_json(HTTPStatus.OK, {"targets": discover_targets(root)})
                return

            if path in ("/api/status", "/api/graph"):
                target = (query.get("target") or ["workbench"])[0]
                known = {t["id"] for t in discover_targets(root)}
                if target not in known:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown target {target!r}"})
                    return
                try:
                    status_doc, graph_doc = build_target(root, target)
                except Refused as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, status_doc if path == "/api/status" else graph_doc)
                return

            if path == "/data/bundle.js":
                # Live server mode: serve an empty bundle stub so index.html uses live /api/* routes.
                self._send(HTTPStatus.OK, "application/javascript; charset=utf-8", b"window.__NEURAL_BUNDLE__ = null;\n")
                return

            filename = "index.html" if path in ("", "/") else path.lstrip("/")
            if filename in STATIC_FILES:
                asset = VIEWER_DIR / filename
                if not asset.is_file():
                    self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Missing viewer asset\n")
                    return
                self._send(HTTPStatus.OK, STATIC_FILES[filename], asset.read_bytes())
                return

            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not found\n")

    class _LoopbackServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    return _LoopbackServer((host, port), Handler)

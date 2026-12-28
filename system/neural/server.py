"""Loopback-only HTTP server and static offline bundle exporter for the 2D/3D neural viewer.

Read-only with respect to git-tracked files: never writes into the repository, never binds
a non-loopback address, enforces loopback Host and same-origin POST checks, drains request
bodies before error responses (preventing Windows connection resets), and serves only an
allowlisted set of static viewer files plus the local JSON API endpoints.
"""

from __future__ import annotations

import json
import re
import shutil
import urllib.parse
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .ask_bridge import answer_workbench, ask_available
from .diff import latest_diff, pr_diff
from .rows import Refused
from .workbench import build_target, discover_targets

VIEWER_DIR = Path(__file__).resolve().parent / "viewer"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
HOST_HEADER_RE = re.compile(r"^(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?$", re.IGNORECASE)
HEX16_RE = re.compile(r"^[0-9a-f]{16}$")
HEX24_RE = re.compile(r"^[0-9a-f]{24}$")
MAX_POST_BYTES = 65_536

STATIC_FILES: dict[str, str] = {
    "index.html": "text/html; charset=utf-8",
    "map.css": "text/css; charset=utf-8",
    "art.js": "application/javascript; charset=utf-8",
    "atlas.js": "application/javascript; charset=utf-8",
    "network_3d_core.js": "application/javascript; charset=utf-8",
    "network_3d.js": "application/javascript; charset=utf-8",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _live_feed_path(repo_root: Path, target: str) -> Path | None:
    candidate = repo_root / "scratch" / "neural-live" / f"{target}.json"
    return candidate if candidate.is_file() else None


def _candidates_path(repo_root: Path, target: str) -> Path | None:
    if target != "workbench":
        proj_cand = repo_root / "projects" / target / "neural" / "candidates.json"
        if proj_cand.is_file():
            return proj_cand
    scratch_cand = repo_root / "scratch" / "neural-candidates" / f"{target}.json"
    return scratch_cand if scratch_cand.is_file() else None


def _read_sanitized_live(repo_root: Path, target: str) -> dict[str, Any]:
    path = _live_feed_path(repo_root, target)
    if path is None:
        return {"ok": False, "at": _utc_now(), "active": {}, "reason": "unconfigured"}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        active_in = raw.get("active") if isinstance(raw, dict) else None
        if not isinstance(active_in, dict):
            raise ValueError("missing active map")
        active_out: dict[str, dict[str, Any]] = {}
        for k, v in active_in.items():
            if not isinstance(k, str) or not HEX16_RE.fullmatch(k) or not isinstance(v, dict):
                continue
            level = float(v.get("level", 1.0)) if isinstance(v.get("level"), (int, float)) else 1.0
            active_out[k] = {
                "on": bool(v.get("on", True)),
                "level": max(0.0, min(1.0, level)),
                "kind": str(v.get("kind") or "signal")[:24],
            }
        return {"ok": True, "at": str(raw.get("at") or _utc_now()), "active": active_out}
    except (OSError, ValueError, TypeError):
        return {"ok": False, "at": _utc_now(), "active": {}, "reason": "unavailable"}


def _read_sanitized_candidates(repo_root: Path, target: str) -> dict[str, Any] | None:
    path = _candidates_path(repo_root, target)
    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = raw.get("candidates") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return None
    except (OSError, ValueError):
        return None

    # Overlay any locally queued decisions stored in gitignored scratch/neural-decisions/.
    queued: dict[str, str] = {}
    dec_file = repo_root / "scratch" / "neural-decisions" / f"{target}.jsonl"
    if dec_file.is_file():
        for line in dec_file.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
                cid, action = rec.get("candidate_id"), rec.get("decision")
                if isinstance(cid, str) and action in ("accept", "reject"):
                    queued[cid] = "queued_accept" if action == "accept" else "queued_reject"
            except (ValueError, TypeError):
                continue

    out: list[dict[str, Any]] = []
    for c in items:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("candidate_id") or "")
        src = str(c.get("src_key") or "")
        dst = str(c.get("dst_key") or "")
        if not (HEX24_RE.fullmatch(cid) and HEX16_RE.fullmatch(src) and HEX16_RE.fullmatch(dst)):
            continue
        caution_flag = c.get("caution_flag", c.get("buried_run_flag", False)) is not False
        status = queued.get(cid, str(c.get("status") or "pending"))
        if status not in ("pending", "queued_accept", "queued_reject", "routed_to_request"):
            status = "pending"
        out.append(
            {
                "candidate_id": cid,
                "src_key": src,
                "dst_key": dst,
                "rel": str(c.get("rel") or "related")[:40],
                "evidence_count": max(0, int(c.get("evidence_count") or 0)),
                "caution_flag": caution_flag,
                "status": status,
                "summary": str(c.get("summary") or "")[:180],
            }
        )
    return {
        "ok": True,
        "target": target,
        "revision": str(raw.get("revision") or "local")[:16],
        "notice": raw.get("notice") if isinstance(raw.get("notice"), str) else None,
        "can_decide": True,
        "candidates": out,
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
        status, graph = build_target(root, tid, include_open_prs=False)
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

        def _valid_host(self) -> bool:
            header = (self.headers.get("Host") or "").strip()
            return bool(header and HOST_HEADER_RE.fullmatch(header))

        def _drain_body(self) -> bytes | None:
            if (self.headers.get("Transfer-Encoding") or "").strip():
                return None
            raw_len = self.headers.get("Content-Length")
            if not raw_len:
                return b""
            try:
                length = int(raw_len)
            except ValueError:
                return None
            if length < 0:
                return None
            if length == 0:
                return b""
            to_read = min(length, MAX_POST_BYTES + 1)
            return self.rfile.read(to_read)

        def _send(self, status: int, content_type: str, body: bytes, *, close: bool = False) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, payload: Any, *, close: bool = False) -> None:
            body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self._send(status, "application/json; charset=utf-8", body, close=close)

        def _same_origin_post(self) -> bool:
            sec = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sec and sec not in ("same-origin", "none"):
                return False
            origin = (self.headers.get("Origin") or "").strip()
            if origin:
                parsed = urllib.parse.urlsplit(origin)
                if parsed.hostname not in LOOPBACK_HOSTS:
                    return False
                host_hdr = (self.headers.get("Host") or "").strip().lower()
                if host_hdr and parsed.netloc.lower() != host_hdr:
                    return False
            return True

        def _known_target(self, target: str) -> bool:
            return target in {t["id"] for t in discover_targets(root)}

        def do_GET(self) -> None:  # noqa: N802
            if not self._valid_host():
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid_host"}, close=True)
                return
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            if path == "/api/targets":
                self._send_json(HTTPStatus.OK, {"targets": discover_targets(root)})
                return

            if path in ("/api/status", "/api/graph"):
                target = (query.get("target") or ["workbench"])[0]
                if not self._known_target(target):
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"unknown target {target!r}"})
                    return
                try:
                    status_doc, graph_doc = build_target(root, target)
                except Refused as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, status_doc if path == "/api/status" else graph_doc)
                return

            if path == "/api/diff":
                target = (query.get("target") or ["workbench"])[0]
                if not self._known_target(target):
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"unknown target {target!r}"})
                    return
                mode = (query.get("mode") or ["latest"])[0]
                try:
                    if mode == "latest":
                        doc = latest_diff(root, target)
                    elif mode.startswith("pr=") and mode[3:].isdigit():
                        doc = pr_diff(root, target, int(mode[3:]))
                    else:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid diff mode"})
                        return
                except (Refused, ValueError, OSError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, doc)
                return

            if path == "/api/ask/state":
                target = (query.get("target") or ["workbench"])[0]
                if not self._known_target(target):
                    self._send_json(HTTPStatus.OK, {"ok": True, "available": False})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "available": ask_available(root, target)})
                return

            if path == "/api/live/state":
                target = (query.get("target") or ["workbench"])[0]
                avail = self._known_target(target) and _live_feed_path(root, target) is not None
                self._send_json(HTTPStatus.OK, {"ok": True, "available": avail})
                return

            if path == "/api/live":
                target = (query.get("target") or ["workbench"])[0]
                if not self._known_target(target):
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"unknown target {target!r}"})
                    return
                self._send_json(HTTPStatus.OK, _read_sanitized_live(root, target))
                return

            if path == "/api/candidates/state":
                target = (query.get("target") or ["workbench"])[0]
                data = _read_sanitized_candidates(root, target) if self._known_target(target) else None
                any_cands = bool(data and data.get("candidates"))
                self._send_json(HTTPStatus.OK, {"ok": True, "any": any_cands, "can_decide": any_cands})
                return

            if path == "/api/candidates":
                target = (query.get("target") or ["workbench"])[0]
                if not self._known_target(target):
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"unknown target {target!r}"})
                    return
                data = _read_sanitized_candidates(root, target)
                if data is None:
                    self._send_json(HTTPStatus.OK, {"ok": True, "target": target, "revision": "local", "notice": None, "can_decide": False, "candidates": []})
                    return
                self._send_json(HTTPStatus.OK, data)
                return

            if path == "/data/bundle.js":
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

        def do_POST(self) -> None:  # noqa: N802
            body = self._drain_body()
            if not self._valid_host() or not self._same_origin_post():
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "forbidden_origin"}, close=True)
                return
            if body is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_content_length"}, close=True)
                return
            if len(body) > MAX_POST_BYTES:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"ok": False, "error": "payload_too_large"}, close=True)
                return
            try:
                payload = json.loads(body.decode("utf-8")) if body else {}
                if not isinstance(payload, dict):
                    raise ValueError("JSON object required")
            except (UnicodeDecodeError, ValueError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_json"})
                return

            path = urllib.parse.urlsplit(self.path).path
            target = str(payload.get("target") or "workbench")
            if not self._known_target(target):
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"unknown target {target!r}"})
                return

            if path == "/api/ask":
                if not ask_available(root, target):
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": "ask_unavailable"})
                    return
                question = str(payload.get("question") or "")
                try:
                    result = answer_workbench(root, question)
                except (Refused, OSError, ValueError) as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, result)
                return

            if path == "/api/candidates/decision":
                data = _read_sanitized_candidates(root, target)
                cid = str(payload.get("candidate_id") or "")
                decision = str(payload.get("decision") or "")
                note = " ".join(str(payload.get("note") or "").split())[:240]
                if decision not in ("accept", "reject") or not HEX24_RE.fullmatch(cid):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid_decision", "message": "Nothing was saved."})
                    return
                match = next((c for c in (data or {}).get("candidates", ()) if c["candidate_id"] == cid), None)
                if match is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "unknown_candidate", "message": "Nothing was saved."})
                    return
                if match["caution_flag"]:
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {
                            "ok": False,
                            "error": "caution_read_only",
                            "message": "Caution-flagged proposals are read-only here. Nothing was saved.",
                        },
                    )
                    return
                dec_dir = root / "scratch" / "neural-decisions"
                dec_dir.mkdir(parents=True, exist_ok=True)
                rec = {
                    "at": _utc_now(),
                    "target": target,
                    "candidate_id": cid,
                    "decision": decision,
                    "note": note,
                }
                with (dec_dir / f"{target}.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "candidate_id": cid,
                        "status": "queued_accept" if decision == "accept" else "queued_reject",
                    },
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found"})

    class _LoopbackServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    return _LoopbackServer((host, port), Handler)

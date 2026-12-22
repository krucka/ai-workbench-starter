"""Tests for the standard-library neural knowledge-graph engine, viewer core, server, and CLI.

Run from the repository root:

    python -m unittest system.tests.test_neural
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from system import neural_map, scaffold  # noqa: E402
from system.neural import (  # noqa: E402
    CompileError,
    FileRows,
    Refused,
    Rows,
    build_project_target,
    build_workbench_target,
    compile_inputs,
    diff_json,
    discover_targets,
    enclosing,
    flatten,
    join,
    parts,
    pointer,
    project_network,
    prove,
    read_json,
    same_json,
    settle,
    sources_of,
    split,
    summarize,
    unflatten,
    validate_network,
    validate_snapshot,
)
from system.neural.server import STATIC_FILES, VIEWER_DIR, export_static_bundle, make_server  # noqa: E402

AREA_TEMPLATES = KIT_ROOT / "docs" / "templates" / "area"
NEURAL_TEMPLATES = KIT_ROOT / "docs" / "templates" / "neural"


class SameAndPathsTests(unittest.TestCase):
    def test_same_json_distinguishes_int_float_and_bool(self) -> None:
        self.assertTrue(same_json({"a": 1, "b": [2, 3]}, {"b": [2, 3], "a": 1}))
        self.assertFalse(same_json({"a": 1}, {"a": 1.0}))
        self.assertFalse(same_json({"a": 1}, {"a": True}))
        self.assertFalse(same_json([1, 2], [2, 1]))
        diffs = diff_json({"a": 1, "b": [1, 2]}, {"a": 1.0, "b": [1, 3]})
        self.assertEqual([d[0] for d in diffs], ["/a", "/b/1"])

    def test_paths_round_trip_dots_backslashes_and_pointers(self) -> None:
        keys = ["finish", "v1.2", r"a\b"]
        attr = join(keys)
        self.assertEqual(split(attr), keys)
        self.assertEqual(enclosing(attr), [attr, r"finish.v1\.2", "finish"])
        self.assertEqual(parts(pointer("items", 0, "a/b~c")), ["items", "0", "a/b~c"])
        self.assertEqual(parts(""), [])
        with self.assertRaises(ValueError):
            parts("no-leading-slash")

    def test_flatten_and_unflatten_preserve_empty_containers_and_types(self) -> None:
        record = {
            "id": "skip-me",
            "title": "Demo",
            "nested": {"v1.2": 1.0, "count": 1, "flag": True, "empty_obj": {}, "empty_list": []},
        }
        pairs = flatten(record, skip=("id",))
        rebuilt = unflatten(pairs)
        self.assertTrue(same_json(rebuilt, {k: v for k, v in record.items() if k != "id"}))


class RowsAndEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def test_rows_refuses_bad_ids_duplicates_and_non_json(self) -> None:
        r = Rows("items.json")
        with self.assertRaises(CompileError):
            r.item("other.json/x", "thing", "")
        r.item("items.json", "file", "")
        with self.assertRaises(CompileError):
            r.item("items.json", "file", "")
        with self.assertRaises(CompileError):
            r.claim("items.json/missing", "k", 1)
        with self.assertRaises(CompileError):
            r.claim("items.json", "bad", float("nan"))
        with self.assertRaises(CompileError):
            r.source("items.json/src/1", "note", "/sources/0", dated="not-a-date")

    def test_sources_of_resolves_enclosing_path_and_parent(self) -> None:
        r = Rows("doc.json")
        r.item("doc.json", "file", "")
        r.item("doc.json/parts/a", "part", "/parts/0", parent="doc.json")
        r.source("doc.json/s/file", "note", "/s/0", title="Root note")
        r.source("doc.json/s/spec", "spec", "/s/1", title="Spec")
        r.cite("doc.json", "parts", "doc.json/s/file")
        r.cite("doc.json/parts/a", "dims", "doc.json/s/spec")
        fr = FileRows.of(r)
        self.assertEqual(sources_of(fr, "doc.json/parts/a", "dims.width"), ["doc.json/s/spec"])
        self.assertEqual(sources_of(fr, "doc.json/parts/a", "color"), ["doc.json/s/file"])

    def test_strict_json_parser_refuses_malformed_inputs(self) -> None:
        for name, raw in (
            ("dup.json", b'{"a": 1, "a": 2}'),
            ("nan.json", b'{"a": NaN}'),
            ("nul.json", b'{"a": "hi\\u0000there"}'),
        ):
            p = self.root / name
            p.write_bytes(raw)
            with self.subTest(name=name), self.assertRaises(CompileError):
                read_json(p)

    def test_compile_settle_prove_and_mutation_detection(self) -> None:
        (self.root / "a.json").write_text(
            json.dumps({"items": [{"id": "x", "name": "Alpha", "ref": "t1", "missing": "ghost", "dup": "amb"}]}),
            encoding="utf-8",
        )
        (self.root / "b.json").write_text(
            json.dumps({"targets": [{"id": "t1", "name": "Target One"}, {"id": "d1", "alias": "amb"}, {"id": "d2", "alias": "amb"}]}),
            encoding="utf-8",
        )

        class CompA:
            @staticmethod
            def compile(doc, out: Rows) -> None:
                out.item(out.file, "file", "")
                for i, rec in enumerate(doc["items"]):
                    iid = f"{out.file}/items/{rec['id']}"
                    out.item(iid, "entry", pointer("items", i), parent=out.file, name=rec["name"])
                    out.claims(iid, rec, skip=("id",))
                    out.wait(iid, "points_to", "target", rec["ref"], attr="ref")
                    out.wait(iid, "points_to", "target", rec["missing"], attr="missing")
                    out.wait(iid, "points_to", "alias", rec["dup"], attr="dup")

            @staticmethod
            def export(rows: FileRows) -> dict:
                items = []
                for it in rows.children(rows.file, kind="entry"):
                    rec = rows.record(it.id)
                    rec["id"] = it.id.rsplit("/", 1)[-1]
                    items.append(rec)
                return {"items": items}

        class CompB:
            @staticmethod
            def compile(doc, out: Rows) -> None:
                out.item(out.file, "file", "")
                for i, rec in enumerate(doc["targets"]):
                    tid = f"{out.file}/targets/{rec['id']}"
                    out.item(tid, "target", pointer("targets", i), parent=out.file, name=rec.get("name"))
                    out.claims(tid, rec, skip=("id",))
                    out.handle("target", rec["id"], tid)
                    if "alias" in rec:
                        out.handle("alias", rec["alias"], tid)

            @staticmethod
            def export(rows: FileRows) -> dict:
                targets = []
                for it in rows.children(rows.file, kind="target"):
                    rec = rows.record(it.id)
                    rec["id"] = it.id.rsplit("/", 1)[-1]
                    targets.append(rec)
                return {"targets": targets}

        compiled, missing = compile_inputs(self.root, {"a.json": CompA, "b.json": CompB})
        self.assertEqual(missing, [])
        settle(compiled)
        for comp in compiled:
            prove(comp)

        comp_a = compiled[0]
        self.assertEqual(comp_a.met, 1)
        self.assertIn(("a.json/items/x", "points_to", "b.json/targets/t1"), comp_a.rows.links)
        waits_by_wants = {k[2]: v["why"] for k, v in comp_a.rows.waits.items()}
        self.assertEqual(waits_by_wants["target"], "no compiled input holds it yet")
        self.assertEqual(waits_by_wants["alias"], "2 items answer to it")

        # Mutate a single claim value behind the compiler's back: prove() must catch it!
        comp_a.rows.claim_rows[("a.json/items/x", "name")] = ('"Tampered"', None)
        with self.assertRaises(CompileError) as ctx:
            prove(comp_a)
        self.assertIn("/items/0/name", str(ctx.exception))

    def test_privacy_filter_strips_contact_and_path_labels(self) -> None:
        (self.root / "p.json").write_text(
            json.dumps({
                "items": [
                    {"id": "ok", "name": "2026-12-21: Clean · Title"},
                    {"id": "mail", "name": "owner@example.com"},
                    {"id": "phone", "name": "2026-12-21 Call 555-019-2834"},
                    {"id": "path", "name": "/Users/" + "alice/secret.txt"},
                ]
            }),
            encoding="utf-8",
        )

        class CompP:
            @staticmethod
            def compile(doc, out: Rows) -> None:
                out.item(out.file, "file", "")
                for i, rec in enumerate(doc["items"]):
                    iid = f"{out.file}/items/{rec['id']}"
                    out.item(iid, "entry", pointer("items", i), parent=out.file, name=rec["name"])
                    out.claims(iid, rec, skip=("id",))

            @staticmethod
            def export(rows: FileRows) -> dict:
                items = []
                for it in rows.children(rows.file, kind="entry"):
                    rec = rows.record(it.id)
                    rec["id"] = it.id.rsplit("/", 1)[-1]
                    items.append(rec)
                return {"items": items}

        compiled, _ = compile_inputs(self.root, {"p.json": CompP})
        settle(compiled)
        prove(compiled[0])
        net = project_network(compiled, named_kinds={("p.json", "entry")})
        self.assertEqual(validate_network(net), [])
        labels = [row[2] for row in net["nodes"]]
        self.assertIn("2026-12-21: Clean · Title", labels)
        joined = "\n".join(labels)
        self.assertNotIn("owner@example.com", joined)
        self.assertNotIn("555-019-2834", joined)
        self.assertNotIn("/Users/" + "alice", joined)

        # Validator rejects tampered labels containing an email.
        bad = json.loads(json.dumps(net))
        bad["nodes"][0][2] = "leak@example.com"
        self.assertTrue(validate_network(bad))

    def test_compile_inputs_refuses_path_traversal(self) -> None:
        class Dummy:
            @staticmethod
            def compile(doc, out):
                pass

            @staticmethod
            def export(rows):
                return {}

        for bad in ("../escape.json", "/abs.json", r"sub\file.json"):
            with self.subTest(bad=bad), self.assertRaises(CompileError):
                compile_inputs(self.root, {bad: Dummy})


class WorkbenchProjectServerAndCLITests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        shutil.copytree(AREA_TEMPLATES, self.root / "docs" / "templates" / "area")
        shutil.copytree(NEURAL_TEMPLATES, self.root / "docs" / "templates" / "neural")
        (self.root / "README.md").write_text("# Demo Workbench\n", encoding="utf-8")
        (self.root / "docs" / "operating-doctrine.md").write_text(
            "# Operating doctrine\n\n"
            "| Class | Meaning | Release gate |\n"
            "|---|---|---|\n"
            "| `read-only` | Reads only. | None. |\n"
            "| `confidential` | Sensitive data. | Ask first. |\n",
            encoding="utf-8",
        )
        scaffold.add_area(
            "project", "pricing", repo_root=self.root,
            title="Pricing Review", purpose="Model quarterly pricing.",
            risk="confidential, unlisted-risk", today="2026-01-02",
        )
        scaffold.add_area(
            "domain", "tooling", repo_root=self.root,
            title="Tooling", purpose="How tools behave.", today="2026-01-02",
        )
        (self.root / "projects" / "pricing" / "decisions" / "2026-01-03-tiers.md").write_text(
            "# 2026-01-03: Tier structure\n\n**Status:** accepted\n",
            encoding="utf-8",
        )
        (self.root / "projects" / "pricing" / "failures.md").write_text(
            "# Failures\n\n### 2026-01-04: Export dropped decimals\n\nRounded too early.\n",
            encoding="utf-8",
        )
        (self.root / "knowledge" / "projects" / "pricing" / "notes.md").write_text(
            "# Notes\n\nSee domain:tooling for setup.\n",
            encoding="utf-8",
        )

    def test_workbench_target_builds_links_and_keeps_unknown_risk_waiting(self) -> None:
        snap, net = build_workbench_target(self.root)
        self.assertEqual(validate_snapshot(snap), [])
        self.assertEqual(validate_network(net), [])
        self.assertEqual(snap["target"], "workbench")
        proj_group = snap["graph"]["areas"]["groups"]["project"]
        self.assertEqual(proj_group["items"], 1)
        # confidential resolved to doctrine/risk_class; unlisted-risk waits explicitly!
        self.assertTrue(any(l[0] == "has_risk" and l[1] == "doctrine" for l in proj_group["links"]))
        self.assertEqual(proj_group["waiting"].get("risk_class"), 1)
        # decision & failure linked to pricing
        dec_group = snap["graph"]["decisions"]["groups"]["decision"]
        self.assertEqual(dec_group["items"], 1)
        self.assertTrue(any(l[0] == "about_project" for l in dec_group["links"]))
        fail_group = snap["graph"]["failures"]["groups"]["failure"]
        self.assertEqual(fail_group["items"], 1)

    def test_scaffolded_neural_project_builds_and_tracks_brief_vs_built_status(self) -> None:
        res = scaffold.add_neural("pricing", repo_root=self.root, today="2026-01-05")
        self.assertEqual(res["target"], "pricing")
        targets = discover_targets(self.root)
        self.assertEqual([t["id"] for t in targets], ["workbench", "pricing"])

        snap, net = build_project_target(self.root, "pricing")
        self.assertEqual(validate_snapshot(snap), [])
        self.assertEqual(validate_network(net), [])
        steps = {s["id"]: s["status"] for p in snap["phases"] for s in p["steps"]}
        self.assertEqual(steps["0-frame"], "built")
        self.assertEqual(steps["1a"], "next")
        self.assertEqual(steps["1b"], "wait")
        # The commented example `Chunk 2a as built, ...` in plan.md must NEVER count as built!
        self.assertEqual(steps["2a"], "wait")
        self.assertEqual(steps["2b"], "wait")
        self.assertEqual(steps["2c"], "wait")
        self.assertEqual(steps["ask"], "wait")

        # Adding a brief alone marks step 1a 'part' (briefed), NEVER 'built'!
        (self.root / "projects" / "pricing" / "neural" / "briefs" / "1a-first-source.md").write_text(
            "# Chunk 1a\n", encoding="utf-8"
        )
        snap2, _ = build_project_target(self.root, "pricing")
        steps2 = {s["id"]: s["status"] for p in snap2["phases"] for s in p["steps"]}
        self.assertEqual(steps2["1a"], "part")
        self.assertEqual(steps2["2a"], "wait")

        # Commented or fenced completion examples must be ignored, while prose records mark built.
        plan = self.root / "projects" / "pricing" / "neural" / "plan.md"
        plan.write_text(
            plan.read_text(encoding="utf-8")
            + "\n<!-- Chunk 1b as built, 2026-01-06. -->\n"
            + "```markdown\nChunk 2b as built, 2026-01-06.\n```\n"
            + "~~~\nChunk 2c as built, 2026-01-06.\n~~~\n"
            + "Chunk 1a as built, 2026-01-06.\n",
            encoding="utf-8",
        )
        snap3, _ = build_project_target(self.root, "pricing")
        steps3 = {s["id"]: s["status"] for p in snap3["phases"] for s in p["steps"]}
        self.assertEqual(steps3["1a"], "built")
        self.assertEqual(steps3["1b"], "next")
        self.assertEqual(steps3["2a"], "wait")
        self.assertEqual(steps3["2b"], "wait")
        self.assertEqual(steps3["2c"], "wait")

    def test_workbench_markdown_scanners_ignore_comments_and_fences(self) -> None:
        doctrine = self.root / "docs" / "operating-doctrine.md"
        doctrine.write_text(
            doctrine.read_text(encoding="utf-8")
            + "\n<!--\n| `fake-comment-risk` | Not real. | Never. |\n-->\n"
            + "```markdown\n| `fake-fenced-risk` | Not real. | Never. |\n```\n",
            encoding="utf-8",
        )
        failures = self.root / "projects" / "pricing" / "failures.md"
        failures.write_text(
            failures.read_text(encoding="utf-8")
            + "\n<!--\n### 2026-01-05: Commented example failure\n-->\n"
            + "```\n### 2026-01-06: Fenced example failure\n```\n",
            encoding="utf-8",
        )
        notes = self.root / "knowledge" / "projects" / "pricing" / "notes.md"
        notes.write_text(
            notes.read_text(encoding="utf-8")
            + "\n<!-- project:ghost-comment -->\n"
            + "```\nproject:ghost-fenced\n```\n",
            encoding="utf-8",
        )
        snap, _ = build_workbench_target(self.root)
        self.assertEqual(snap["graph"]["doctrine"]["groups"]["risk_class"]["items"], 2)
        self.assertEqual(snap["graph"]["failures"]["groups"]["failure"]["items"], 1)
        self.assertEqual(snap["graph"]["knowledge"]["groups"]["knowledge_file"]["waiting"], {})

    def test_project_target_fails_on_missing_registered_input(self) -> None:
        scaffold.add_neural("pricing", repo_root=self.root, today="2026-01-05")
        (self.root / "projects" / "pricing" / "neural" / "data" / "sample.json").unlink()
        with self.assertRaises(CompileError) as ctx:
            build_project_target(self.root, "pricing")
        self.assertIn("missing registered inputs", str(ctx.exception))

    def test_cli_check_targets_and_static_export(self) -> None:
        scaffold.add_neural("pricing", repo_root=self.root, today="2026-01-05")
        out, err = io.StringIO(), io.StringIO()
        code = neural_map.main(["check"], repo_root=self.root, stdout=out, stderr=err)
        self.assertEqual((code, err.getvalue()), (0, ""))
        report = json.loads(out.getvalue())
        self.assertTrue(report["ok"])
        self.assertEqual([c["target"] for c in report["checked"]], ["workbench", "pricing"])

        # Unknown target exits 1
        out2, err2 = io.StringIO(), io.StringIO()
        self.assertEqual(neural_map.main(["check", "--target", "nope"], repo_root=self.root, stdout=out2, stderr=err2), 1)

        # Static bundle export
        bundle_dir = self.root / "scratch" / "bundle"
        out3, err3 = io.StringIO(), io.StringIO()
        code3 = neural_map.main(["build", "--out", str(bundle_dir)], repo_root=self.root, stdout=out3, stderr=err3)
        self.assertEqual((code3, err3.getvalue()), (0, ""))
        for asset in STATIC_FILES:
            self.assertTrue((bundle_dir / asset).is_file(), asset)
        self.assertTrue((bundle_dir / "data" / "bundle.js").is_file())
        self.assertTrue((bundle_dir / "data" / "targets.json").is_file())
        self.assertTrue((bundle_dir / "data" / "pricing" / "graph.json").is_file())

    def test_loopback_server_refuses_non_loopback_and_serves_api_safely(self) -> None:
        with self.assertRaises(Refused):
            make_server(self.root, host="0.0.0.0", port=0)

        scaffold.add_neural("pricing", repo_root=self.root, today="2026-01-05")
        server = make_server(self.root, host="127.0.0.1", port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(f"{base}/") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                self.assertIn("Neural Map", resp.read().decode("utf-8"))

            with urllib.request.urlopen(f"{base}/api/targets") as resp:
                tlist = json.loads(resp.read().decode("utf-8"))["targets"]
                self.assertEqual([t["id"] for t in tlist], ["workbench", "pricing"])

            for endpoint in ("/api/status?target=pricing", "/api/graph?target=pricing"):
                with urllib.request.urlopen(base + endpoint) as resp:
                    self.assertEqual(resp.status, 200)
                    payload = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(payload["version"], 1)

            for bad_path in ("/api/status?target=does-not-exist", "/../README.md", "/missing.js"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(base + bad_path)
                self.assertEqual(ctx.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    @unittest.skipIf(shutil.which("node") is None, "node is not installed")
    def test_viewer_3d_core_in_node(self) -> None:
        scaffold.add_neural("pricing", repo_root=self.root, today="2026-01-05")
        snap, net = build_project_target(self.root, "pricing")
        script = (
            "const core = require(process.argv[1]);\n"
            "const snap = JSON.parse(process.argv[2]);\n"
            "const net = JSON.parse(process.argv[3]);\n"
            "const g1 = core.buildView(snap, net, {level: 1, layout: 'force'});\n"
            "const g2 = core.buildView(snap, net, {level: 2, detail: true, layout: 'galaxy'});\n"
            "const g3 = core.buildView(snap, net, {level: 3, detail: true, layout: 'layers'});\n"
            "const hits = core.searchNodes(g3, net, 'Architecture', 10);\n"
            "const path = g2.nodes.length >= 2 ? core.shortestPath(g2, g2.nodes[0].id, g2.nodes[1].id) : null;\n"
            "const nb = g3.nodes.length ? core.neighborhood(g3, g3.nodes[0].id, 1) : {nodeDist: new Map()};\n"
            "console.log(JSON.stringify({\n"
            "  l1: g1.nodes.length, l2: g2.nodes.length, l3: g3.nodes.length,\n"
            "  l3Edges: g3.edges.length, hits: hits.length, nbSize: nb.nodeDist.size,\n"
            "  pathLen: path ? path.nodes.length : 0,\n"
            "  zoom: [core.levelForDistance(350, 2, true), core.levelForDistance(100, 2, true)]\n"
            "}));\n"
        )
        done = subprocess.run(
            ["node", "-e", script, str(VIEWER_DIR / "network_3d_core.js"), json.dumps(snap), json.dumps(net)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        res = json.loads(done.stdout)
        self.assertGreaterEqual(res["l1"], 2)  # sample + waiting hub
        self.assertGreaterEqual(res["l2"], 3)
        self.assertGreaterEqual(res["l3"], 6)
        self.assertGreater(res["l3Edges"], 0)
        self.assertGreater(res["hits"], 0)
        self.assertGreater(res["nbSize"], 0)
        self.assertEqual(res["zoom"], [1, 3])


if __name__ == "__main__":
    unittest.main()

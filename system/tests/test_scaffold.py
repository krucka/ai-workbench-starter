"""Tests for :mod:`system.scaffold`: adding areas and keeping knowledge/index.md current.

Each test copies this repository's real area templates
(``docs/templates/area/``) into a temporary repository, so the templates the
kit ships are the ones exercised.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT_ROOT))

from system import scaffold  # noqa: E402

TEMPLATES = KIT_ROOT / "docs" / "templates" / "area"
NEURAL_TEMPLATES = KIT_ROOT / "docs" / "templates" / "neural"

PROGRAM_PAIRS = [
    ("program-README.md", "programs/crm/README.md"),
    ("knowledge-program-SKILL.md", "knowledge/programs/crm/SKILL.md"),
    ("knowledge-program-api-reference.md", "knowledge/programs/crm/api-reference.md"),
    ("knowledge-program-failures.md", "knowledge/programs/crm/failures.md"),
    ("knowledge-program-CHANGELOG.md", "knowledge/programs/crm/CHANGELOG.md"),
]
PROJECT_PAIRS = [
    ("project-README.md", "projects/onboarding/README.md"),
    ("project-failures.md", "projects/onboarding/failures.md"),
    ("project-decisions-README.md", "projects/onboarding/decisions/README.md"),
    ("knowledge-project-README.md", "knowledge/projects/onboarding/README.md"),
]
LOCAL_RULE_PAIRS = [
    ("project-AGENTS.md", "projects/onboarding/AGENTS.md"),
    ("project-CLAUDE.md", "projects/onboarding/CLAUDE.md"),
    ("project-rule-pointer.md", ".agents/rules/project-onboarding.md"),
]
DOMAIN_PAIRS = [("knowledge-domain.md", "knowledge/domains/writing.md")]


def placeholder_values(
    kind: str,
    name: str,
    *,
    title: str,
    purpose: str,
    risk: str,
    today: str,
    details: dict[str, str] | None = None,
) -> dict[str, str]:
    """Every placeholder a template may use, in the order the scaffold fills them."""
    values = {
        "name": name,
        "title": title,
        "purpose": purpose,
        "risk": risk,
        "date": today,
        "scope": f"{kind}:{name}",
        "kind": kind,
        "pointer": scaffold.pointer_description(name, title, purpose),
    }
    for field in ("done", "who", "cadence"):
        values[field] = (details or {}).get(field) or "TBD"
    return values


def expected_render(template: str, values: dict[str, str]) -> str:
    text = (TEMPLATES / template).read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def write_absorb_log(root: Path, lines: list[str]) -> None:
    log = root / "system" / "absorb" / "log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")


class ScaffoldTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = self.make_root()

    def make_root(self) -> Path:
        """A fresh temporary repository holding a copy of the area templates."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        shutil.copytree(TEMPLATES, root / scaffold.TEMPLATE_DIR)
        shutil.copytree(NEURAL_TEMPLATES, root / scaffold.NEURAL_TEMPLATE_DIR)
        return root

    def files_outside_templates(self, root: Path | None = None) -> set[str]:
        root = root or self.root
        found = set()
        for path in root.rglob("*"):
            rel = path.relative_to(root).as_posix()
            if path.is_file() and not rel.startswith("docs/templates/"):
                found.add(rel)
        return found

    def read(self, rel: str, root: Path | None = None) -> str:
        return ((root or self.root) / rel).read_text(encoding="utf-8")

    def assert_rendered(self, pairs: list[tuple[str, str]], values: dict[str, str]) -> None:
        for template, dest in pairs:
            with self.subTest(file=dest):
                text = self.read(dest)
                self.assertNotIn("{{", text)
                self.assertEqual(text, expected_render(template, values))

    def areas_by_name(self) -> dict[str, dict]:
        return {area["name"]: area for area in scaffold.list_areas(self.root)}


# --- add_area -----------------------------------------------------------------------


class AddAreaTests(ScaffoldTestCase):
    def test_add_program_creates_exactly_its_files(self) -> None:
        result = scaffold.add_area(
            "program", "crm", repo_root=self.root, title="The CRM",
            purpose="Where deals live.", today="2026-01-02", refresh=False,
        )

        created = [dest for _, dest in PROGRAM_PAIRS]
        self.assertEqual(
            result,
            {
                "kind": "program",
                "name": "crm",
                "scope": "program:crm",
                "entry_point": "knowledge/programs/crm/SKILL.md",
                "created": created,
            },
        )
        self.assertEqual(self.files_outside_templates(), set(created))
        self.assert_rendered(
            PROGRAM_PAIRS,
            placeholder_values(
                "program", "crm", title="The CRM", purpose="Where deals live.",
                risk=scaffold.DEFAULT_RISK, today="2026-01-02",
            ),
        )
        skill = self.read("knowledge/programs/crm/SKILL.md").splitlines()
        self.assertIn("# The CRM", skill)
        self.assertIn("> Where deals live.", skill)
        self.assertIn("2026-01-02", self.read("knowledge/programs/crm/CHANGELOG.md"))

    def test_add_project_without_local_rules(self) -> None:
        result = scaffold.add_area(
            "project", "onboarding", repo_root=self.root, title="Customer onboarding",
            purpose="Cut setup from two weeks to three days.", risk="confidential",
            today="2026-01-02", refresh=False,
        )

        created = [dest for _, dest in PROJECT_PAIRS]
        self.assertEqual(result["created"], created)
        self.assertEqual(result["scope"], "project:onboarding")
        self.assertEqual(result["entry_point"], "knowledge/projects/onboarding/README.md")
        self.assertEqual(self.files_outside_templates(), set(created))
        self.assert_rendered(
            PROJECT_PAIRS,
            placeholder_values(
                "project", "onboarding", title="Customer onboarding",
                purpose="Cut setup from two weeks to three days.", risk="confidential",
                today="2026-01-02",
            ),
        )
        readme = self.read("projects/onboarding/README.md")
        self.assertIn("**Risk class:** confidential", readme)
        self.assertIn("`project:onboarding`", readme)

    def test_add_project_with_local_rules_adds_agent_files(self) -> None:
        result = scaffold.add_area(
            "project", "onboarding", repo_root=self.root, title="Customer onboarding",
            purpose="Cut setup from two weeks to three days.", risk="confidential",
            local_rules=True, today="2026-01-02", refresh=False,
        )

        pairs = PROJECT_PAIRS + LOCAL_RULE_PAIRS
        created = [dest for _, dest in pairs]
        self.assertEqual(result["created"], created)
        self.assertEqual(self.files_outside_templates(), set(created))
        self.assert_rendered(
            pairs,
            placeholder_values(
                "project", "onboarding", title="Customer onboarding",
                purpose="Cut setup from two weeks to three days.", risk="confidential",
                today="2026-01-02",
            ),
        )
        self.assertIn("confidential", self.read("projects/onboarding/AGENTS.md"))

    def test_add_domain_creates_a_single_file(self) -> None:
        result = scaffold.add_area(
            "domain", "writing", repo_root=self.root, title="Writing",
            purpose="Clear prose for customers.", today="2026-01-02", refresh=False,
        )

        self.assertEqual(
            result,
            {
                "kind": "domain",
                "name": "writing",
                "scope": "domain:writing",
                "entry_point": "knowledge/domains/writing.md",
                "created": ["knowledge/domains/writing.md"],
            },
        )
        self.assertEqual(self.files_outside_templates(), {"knowledge/domains/writing.md"})
        self.assert_rendered(
            DOMAIN_PAIRS,
            placeholder_values(
                "domain", "writing", title="Writing", purpose="Clear prose for customers.",
                risk=scaffold.DEFAULT_RISK, today="2026-01-02",
            ),
        )

    def test_omitted_or_blank_values_get_defaults(self) -> None:
        before = date.today().isoformat()
        scaffold.add_area(
            "project", "customer-onboarding", repo_root=self.root, purpose="   ", risk="  ",
            refresh=False,
        )
        after = date.today().isoformat()

        readme = self.read("projects/customer-onboarding/README.md")
        candidates = [
            expected_render(
                "project-README.md",
                placeholder_values(
                    "project", "customer-onboarding", title="Customer onboarding",
                    purpose="TBD: one sentence on what this is for.",
                    risk=scaffold.DEFAULT_RISK, today=today,
                ),
            )
            for today in {before, after}
        ]
        self.assertIn(readme, candidates)
        self.assertIn(f"**Risk class:** {scaffold.DEFAULT_RISK}", readme)

    def test_add_area_refreshes_the_index_by_default(self) -> None:
        first = scaffold.add_area(
            "program", "crm", repo_root=self.root, title="The CRM", purpose="Where deals live."
        )
        second = scaffold.add_area(
            "domain", "writing", repo_root=self.root, title="Writing", purpose="Clear prose."
        )

        self.assertIs(first["index_changed"], True)
        self.assertIs(second["index_changed"], True)
        index = self.read("knowledge/index.md")
        self.assertIn("| `crm` | The CRM: Where deals live. | `programs/crm/SKILL.md` | 0 |", index)
        self.assertIn("| `writing` | Writing: Clear prose. | `domains/writing.md` | 0 |", index)
        self.assertIs(scaffold.refresh_index(self.root), False)


class PointerTests(ScaffoldTestCase):
    """Antigravity finds a project's own rules only through a pointer in .agents/rules/."""

    def pointer(self, name: str = "onboarding") -> str:
        return self.read(f".agents/rules/project-{name}.md")

    def test_the_pointer_says_what_the_project_is(self) -> None:
        scaffold.add_area(
            "project", "onboarding", repo_root=self.root, title="Customer onboarding",
            purpose="Cut setup from two weeks to three days.", local_rules=True, refresh=False,
        )
        head, description, body = self.pointer().split("\n", 3)[1:]
        self.assertEqual(head, "trigger: model_decision")
        self.assertEqual(
            description,
            'description: "Read before any work in projects/onboarding/ (Customer onboarding: Cut setup from two '
            "weeks to three days), even only reading it or answering questions about it: that project's own rules.\"",
        )
        self.assertIn("Read `projects/onboarding/AGENTS.md` in full", body)

    def test_quotes_and_missing_purposes_stay_one_quoted_line(self) -> None:
        quoted = scaffold.pointer_description("x", 'The "big"\nCRM \\ old', "TBD: one sentence.")
        self.assertEqual(
            json.loads(quoted),
            'Read before any work in projects/x/ (The "big" CRM \\ old), even only reading it or answering questions '
            "about it: that project's own rules.",
        )
        self.assertNotIn("\n", quoted)

    def test_pointers_command_writes_only_the_missing_ones(self) -> None:
        for name, readme in (("alpha", "# Alpha work\n\n> Ship alpha.\n"), ("beta", None), ("gamma", "# Gamma\n")):
            folder = self.root / "projects" / name
            folder.mkdir(parents=True)
            (folder / "AGENTS.md").write_text("rules\n", encoding="utf-8")
            if readme:
                (folder / "README.md").write_text(readme, encoding="utf-8")
        (self.root / "projects" / "plain").mkdir()
        mine = self.root / ".agents" / "rules" / "project-gamma.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("mine\n", encoding="utf-8")

        self.assertEqual(scaffold.missing_pointers(self.root), ["alpha", "beta"])
        out = io.StringIO()
        self.assertEqual(scaffold.main(["pointers"], repo_root=self.root, stdout=out), 0)
        self.assertEqual(
            json.loads(out.getvalue()),
            {"created": [".agents/rules/project-alpha.md", ".agents/rules/project-beta.md"]},
        )
        self.assertIn("(Alpha work: Ship alpha)", self.pointer("alpha"))
        self.assertIn("projects/beta/ (beta)", self.pointer("beta"))
        self.assertEqual(self.pointer("gamma"), "mine\n")
        self.assertEqual(scaffold.missing_pointers(self.root), [])
        self.assertEqual(scaffold.write_pointers(self.root), [])


class AddAreaRefusalTests(ScaffoldTestCase):
    def test_refuses_when_any_target_file_exists_and_writes_nothing(self) -> None:
        cases = [
            ("program", "crm", "knowledge/programs/crm/failures.md", False),
            ("project", "onboarding", "projects/onboarding/decisions/README.md", False),
            ("project", "onboarding", "projects/onboarding/CLAUDE.md", True),
            ("domain", "writing", "knowledge/domains/writing.md", False),
        ]
        for kind, name, existing, local_rules in cases:
            with self.subTest(kind=kind, existing=existing):
                root = self.make_root()
                path = root / existing
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("hand-written\n", encoding="utf-8")

                with self.assertRaises(scaffold.ScaffoldError) as ctx:
                    scaffold.add_area(kind, name, repo_root=root, local_rules=local_rules)

                self.assertIn(existing, str(ctx.exception))
                self.assertIn("nothing written", str(ctx.exception))
                self.assertEqual(self.files_outside_templates(root), {existing})
                self.assertEqual(path.read_text(encoding="utf-8"), "hand-written\n")

    def test_existing_local_rule_file_only_blocks_local_rules(self) -> None:
        claude = self.root / "projects" / "onboarding" / "CLAUDE.md"
        claude.parent.mkdir(parents=True)
        claude.write_text("hand-written\n", encoding="utf-8")

        result = scaffold.add_area("project", "onboarding", repo_root=self.root, refresh=False)

        self.assertEqual(result["created"], [dest for _, dest in PROJECT_PAIRS])
        self.assertEqual(claude.read_text(encoding="utf-8"), "hand-written\n")

    def test_invalid_names_are_rejected(self) -> None:
        for name in (
            "", "Onboarding", "-lead", "has space", "under_score", "dots.dot",
            "../escape", "x/y", "a" * 64, "café", None,
        ):
            with self.subTest(name=name):
                with self.assertRaises(scaffold.ScaffoldError):
                    scaffold.add_area("project", name, repo_root=self.root)
        self.assertEqual(self.files_outside_templates(), set())
        for name in ("a", "0day", "customer-onboarding", "a" * 63):
            with self.subTest(valid=name):
                self.assertEqual(scaffold.validate_name(name), name)

    def test_local_rules_apply_to_projects_only(self) -> None:
        for kind, name in (("program", "crm"), ("domain", "writing")):
            with self.subTest(kind=kind):
                with self.assertRaises(scaffold.ScaffoldError) as ctx:
                    scaffold.add_area(kind, name, repo_root=self.root, local_rules=True)
                self.assertEqual(str(ctx.exception), "--local-rules applies to projects only")
        self.assertEqual(self.files_outside_templates(), set())

    def test_unknown_kind_is_an_error(self) -> None:
        with self.assertRaises(scaffold.ScaffoldError) as ctx:
            scaffold.add_area("tool", "notes", repo_root=self.root)
        self.assertEqual(str(ctx.exception), "kind must be one of program, project, domain")

    def test_missing_template_is_an_error_and_writes_nothing(self) -> None:
        (self.root / scaffold.TEMPLATE_DIR / "knowledge-program-failures.md").unlink()

        with self.assertRaises(scaffold.ScaffoldError) as ctx:
            scaffold.add_area("program", "crm", repo_root=self.root)

        self.assertIn("missing template", str(ctx.exception))
        self.assertIn("knowledge-program-failures.md", str(ctx.exception))
        # Templates are all rendered before any file is written.
        self.assertEqual(self.files_outside_templates(), set())


# --- refresh_index ------------------------------------------------------------------


class RefreshIndexTests(ScaffoldTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.index = self.root / "knowledge" / "index.md"

    def test_keeps_text_outside_the_markers(self) -> None:
        self.index.parent.mkdir(parents=True)
        head = "# Our map\n\nHand-written introduction.\n\n"
        tail = "\n\n## Meta\n\nOwner notes stay put.\n"
        self.index.write_text(
            head + scaffold.INDEX_BEGIN + "\nstale table\n" + scaffold.INDEX_END + tail,
            encoding="utf-8",
        )
        scaffold.add_area(
            "domain", "writing", repo_root=self.root, title="Writing", purpose="Clear prose.",
            refresh=False,
        )

        self.assertIs(scaffold.refresh_index(self.root), True)

        block = scaffold.render_index_block(scaffold.list_areas(self.root))
        self.assertEqual(self.read("knowledge/index.md"), head + block + tail)
        self.assertIn("| `writing` | Writing: Clear prose. | `domains/writing.md` | 0 |", block)

    def test_creates_a_missing_index(self) -> None:
        self.assertFalse((self.root / "knowledge").exists())

        self.assertIs(scaffold.refresh_index(self.root), True)

        self.assertEqual(
            self.read("knowledge/index.md"),
            "# Knowledge index\n\nThe map agents load at the start of every session.\n\n"
            + scaffold.render_index_block([])
            + "\n",
        )
        block = scaffold.render_index_block([])
        for kind in scaffold.KINDS:
            self.assertIn(
                f"_None yet. Add one with `python system/scaffold.py add {kind} <name>`._", block
            )

    def test_appends_the_block_when_markers_are_absent(self) -> None:
        self.index.parent.mkdir(parents=True)
        self.index.write_text("# My map\n\nSome notes.\n\n\n", encoding="utf-8")

        self.assertIs(scaffold.refresh_index(self.root), True)

        self.assertEqual(
            self.read("knowledge/index.md"),
            "# My map\n\nSome notes.\n\n" + scaffold.render_index_block([]) + "\n",
        )

    def test_returns_false_when_nothing_changed(self) -> None:
        scaffold.add_area("program", "crm", repo_root=self.root, title="The CRM", refresh=False)
        self.assertIs(scaffold.refresh_index(self.root), True)
        before = self.read("knowledge/index.md")

        self.assertIs(scaffold.refresh_index(self.root), False)

        self.assertEqual(self.read("knowledge/index.md"), before)

    def test_lessons_column_counts_changed_absorptions_under_each_area(self) -> None:
        for kind, name, title in (
            ("program", "crm", "The CRM"),
            ("program", "crm-two", "Second CRM"),
            ("project", "onboarding", "Customer onboarding"),
            ("domain", "writing", "Writing"),
            ("domain", "writing-style", "Writing style"),
        ):
            scaffold.add_area(
                kind, name, repo_root=self.root, title=title, purpose="Purpose.",
                risk="internal", refresh=False,
            )
        records = [
            {"destination": "knowledge/programs/crm/failures.md", "changed": True},
            {"destination": "knowledge/programs/crm/failures.md", "changed": True},
            {"destination": "knowledge/programs/crm/patterns/lessons-from-commits.md", "changed": True},
            {"destination": "knowledge/programs/crm/api-reference.md", "changed": False},
            {"destination": "knowledge/programs/crm/api-reference.md", "changed": None},
            {"destination": "knowledge/programs/crm/api-reference.md", "changed": "true"},
            {"destination": "knowledge/programs/crm-two/failures.md", "changed": True},
            {"destination": "knowledge/projects/onboarding/failures.md", "changed": True},
            {"destination": "knowledge/domains/writing.md", "changed": True},
            {"destination": "knowledge/domains/writing.md", "changed": True},
            {"destination": "knowledge/domains/writing-style.md", "changed": True},
            {"destination": "knowledge/index.md", "changed": True},
            {"changed": True},
            {"destination": 5, "changed": True},
        ]
        write_absorb_log(self.root, [json.dumps(r) for r in records] + ["", "not json at all"])

        lessons = {name: area["lessons"] for name, area in self.areas_by_name().items()}
        self.assertEqual(
            lessons,
            {"crm": 3, "crm-two": 1, "onboarding": 1, "writing": 2, "writing-style": 1},
        )
        scaffold.refresh_index(self.root)
        index = self.read("knowledge/index.md")
        self.assertIn("| `crm` | The CRM: Purpose. | `programs/crm/SKILL.md` | 3 |", index)
        self.assertIn("| `crm-two` | Second CRM: Purpose. | `programs/crm-two/SKILL.md` | 1 |", index)
        self.assertIn(
            "| `onboarding` | Customer onboarding: Purpose. | internal "
            "| `projects/onboarding/README.md` | 1 |",
            index,
        )
        self.assertIn("| `writing` | Writing: Purpose. | `domains/writing.md` | 2 |", index)
        self.assertIn(
            "| `writing-style` | Writing style: Purpose. | `domains/writing-style.md` | 1 |", index
        )

    def test_risk_class_column_comes_from_the_project_readme(self) -> None:
        scaffold.add_area(
            "project", "onboarding", repo_root=self.root, title="Customer onboarding",
            purpose="Cut setup time.", risk="confidential", refresh=False,
        )
        scaffold.add_area(
            "project", "pipes", repo_root=self.root, title="Pipes", purpose="Escaping check.",
            risk="internal | confidential", refresh=False,
        )
        scaffold.add_area(
            "project", "unrated", repo_root=self.root, title="Unrated", purpose="No risk given.",
            refresh=False,
        )
        # A knowledge folder whose project README is missing, and a README with no risk line.
        (self.root / "knowledge" / "projects" / "legacy").mkdir(parents=True)
        scaffold.add_area("project", "drafts", repo_root=self.root, title="Drafts", refresh=False)
        (self.root / "projects" / "drafts" / "README.md").write_text(
            "# Drafts\n\nNo risk line here.\n", encoding="utf-8"
        )

        areas = self.areas_by_name()
        self.assertEqual(areas["onboarding"]["risk"], "confidential")
        self.assertEqual(areas["pipes"]["risk"], "internal | confidential")
        self.assertEqual(areas["unrated"]["risk"], scaffold.DEFAULT_RISK)
        self.assertEqual(areas["legacy"]["risk"], "")
        self.assertEqual(areas["drafts"]["risk"], "")

        block = scaffold.render_index_block(scaffold.list_areas(self.root))
        self.assertIn(
            "| `onboarding` | Customer onboarding: Cut setup time. | confidential "
            "| `projects/onboarding/README.md` | 0 |",
            block,
        )
        self.assertIn(
            "| `pipes` | Pipes: Escaping check. | internal \\| confidential "
            "| `projects/pipes/README.md` | 0 |",
            block,
        )
        self.assertIn(f"| {scaffold.DEFAULT_RISK} |", block)
        self.assertIn("| `legacy` | legacy | not named yet | `projects/legacy/README.md` | 0 |", block)
        self.assertIn("| not named yet | `projects/drafts/README.md` | 0 |", block)
        self.assertIn("| Project | What it is | Risk class | Entry point | Lessons absorbed |", block)


class ListAreasTests(ScaffoldTestCase):
    def test_list_areas_reads_each_kind_in_order(self) -> None:
        knowledge = self.root / "knowledge"
        for folder in ("programs", "projects", "domains"):
            (knowledge / folder).mkdir(parents=True, exist_ok=True)
            (knowledge / folder / "README.md").write_text("# About this folder\n", encoding="utf-8")
        scaffold.add_area("program", "zeta", repo_root=self.root, title="Zeta",
                          purpose="Last program.", refresh=False)
        scaffold.add_area("program", "alpha", repo_root=self.root, title="Alpha",
                          purpose="First program.", refresh=False)
        (knowledge / "programs" / "bare").mkdir()  # hand-made folder without a SKILL.md
        scaffold.add_area("project", "onboarding", repo_root=self.root, title="Customer onboarding",
                          purpose="Cut setup time.", risk="confidential", refresh=False)
        scaffold.add_area("domain", "writing", repo_root=self.root, title="Writing",
                          purpose="Clear prose.", refresh=False)

        areas = scaffold.list_areas(self.root)

        self.assertEqual(
            [(a["kind"], a["name"]) for a in areas],
            [
                ("program", "alpha"),
                ("program", "bare"),
                ("program", "zeta"),
                ("project", "onboarding"),
                ("domain", "writing"),
            ],
        )
        self.assertEqual(
            areas[0],
            {
                "kind": "program", "name": "alpha", "title": "Alpha",
                "purpose": "First program.",
                "entry_point": "knowledge/programs/alpha/SKILL.md", "lessons": 0,
            },
        )
        self.assertEqual(
            areas[1],
            {
                "kind": "program", "name": "bare", "title": "bare", "purpose": "",
                "entry_point": "knowledge/programs/bare/SKILL.md", "lessons": 0,
            },
        )
        self.assertEqual(
            areas[3],
            {
                "kind": "project", "name": "onboarding", "title": "Customer onboarding",
                "purpose": "Cut setup time.",
                "entry_point": "knowledge/projects/onboarding/README.md", "lessons": 0,
                "risk": "confidential",
            },
        )
        self.assertEqual(
            areas[4],
            {
                "kind": "domain", "name": "writing", "title": "Writing",
                "purpose": "Clear prose.",
                "entry_point": "knowledge/domains/writing.md", "lessons": 0,
            },
        )

    def test_list_areas_of_an_empty_repository(self) -> None:
        self.assertEqual(scaffold.list_areas(self.root), [])


# --- CLI ----------------------------------------------------------------------------


class MainTests(ScaffoldTestCase):
    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        code = scaffold.main(argv, repo_root=self.root, stdout=stdout, stderr=stderr)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_main_add_index_and_list(self) -> None:
        code, out, err = self.run_main([
            "add", "project", "onboarding", "--title", "Customer onboarding",
            "--purpose", "Cut setup time.", "--risk", "confidential", "--local-rules",
        ])
        self.assertEqual((code, err), (0, ""))
        result = json.loads(out)
        self.assertEqual(result["created"], [dest for _, dest in PROJECT_PAIRS + LOCAL_RULE_PAIRS])
        self.assertIs(result["index_changed"], True)
        self.assertIn("**Risk class:** confidential", self.read("projects/onboarding/README.md"))

        code, out, err = self.run_main(["index"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"index_changed": False})

        (self.root / "knowledge" / "index.md").unlink()
        code, out, _ = self.run_main(["index"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"index_changed": True})

        code, out, err = self.run_main(["list"])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), scaffold.list_areas(self.root))
        self.assertEqual([a["name"] for a in json.loads(out)], ["onboarding"])

    def test_main_returns_2_on_scaffold_errors(self) -> None:
        self.assertEqual(self.run_main(["add", "domain", "writing"])[0], 0)
        cases = [
            (["add", "project", "Bad_Name"], "area name 'Bad_Name'"),
            (["add", "domain", "writing"], "already has files"),
            (["add", "domain", "notes", "--local-rules"], "--local-rules applies to projects only"),
        ]
        for argv, message in cases:
            with self.subTest(argv=argv):
                code, out, err = self.run_main(argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertTrue(err.startswith("scaffold.py: "))
                self.assertIn(message, err)

        (self.root / scaffold.TEMPLATE_DIR / "knowledge-program-SKILL.md").unlink()
        code, out, err = self.run_main(["add", "program", "crm"])
        self.assertEqual((code, out), (2, ""))
        self.assertIn("missing template", err)

    def test_main_usage_errors_exit_2(self) -> None:
        for argv in ([], ["add", "tool", "notes"], ["add", "project"]):
            with self.subTest(argv=argv):
                with contextlib.redirect_stderr(io.StringIO()) as usage, \
                        self.assertRaises(SystemExit) as ctx:
                    scaffold.main(argv, repo_root=self.root, stdout=io.StringIO(),
                                  stderr=io.StringIO())
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn("usage:", usage.getvalue())
        self.assertEqual(self.files_outside_templates(), set())


# --- edge cases -----------------------------------------------------------------------


class ScaffoldEdgeCaseTests(ScaffoldTestCase):
    """Input-handling edge cases that once slipped through scaffold.py."""

    def test_name_with_a_trailing_newline_is_rejected(self) -> None:
        # `$` also matches just before a trailing newline; validate_name uses fullmatch.
        with self.assertRaises(scaffold.ScaffoldError):
            scaffold.validate_name("crm\n")

    def test_blank_risk_line_does_not_borrow_the_next_line(self) -> None:
        # `\s*` after the label would cross the newline of an empty Risk class line
        # and read the next line as the class; _RISK_RE uses `[ \t]*`.
        readme = self.root / "projects" / "onboarding" / "README.md"
        readme.parent.mkdir(parents=True)
        readme.write_text(
            "# Onboarding\n\n**Risk class:**\n**Status:** active since 2026-01-02\n",
            encoding="utf-8",
        )
        (self.root / "knowledge" / "projects" / "onboarding").mkdir(parents=True)
        self.assertEqual(self.areas_by_name()["onboarding"]["risk"], "")

    def test_project_details_fill_the_goal_section(self) -> None:
        scaffold.add_area(
            "project",
            "onboarding",
            repo_root=self.root,
            details={"done": "Live in three days.", "who": "New customers.", "cadence": "  "},
            refresh=False,
        )
        readme = self.read("projects/onboarding/README.md")
        self.assertIn("- What done looks like: Live in three days.", readme)
        self.assertIn("- Who it is for: New customers.", readme)
        self.assertIn("- Deadline or cadence: TBD", readme)  # blank counts as missing

    def test_cli_passes_project_details(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        code = scaffold.main(
            ["add", "project", "ops-review", "--done", "A one-page summary.", "--cadence", "Fridays"],
            repo_root=self.root,
            stdout=out,
            stderr=err,
        )
        self.assertEqual(code, 0, err.getvalue())
        readme = self.read("projects/ops-review/README.md")
        self.assertIn("- What done looks like: A one-page summary.", readme)
        self.assertIn("- Who it is for: TBD", readme)
        self.assertIn("- Deadline or cadence: Fridays", readme)

    def test_blank_title_falls_back_to_the_default_title(self) -> None:
        # A whitespace-only title counts as missing, like a blank purpose or risk,
        # so no file gets an empty "# " heading.
        scaffold.add_area("program", "crm", repo_root=self.root, title="   ", refresh=False)
        self.assertEqual(self.areas_by_name()["crm"]["title"], "Crm")


class NeuralScaffoldTests(ScaffoldTestCase):
    def test_add_neural_creates_all_files_and_escapes_json_strings(self) -> None:
        scaffold.add_area(
            "project", "ops-hub", repo_root=self.root,
            title='The "Ops" Hub', purpose='Track "live" \\ core items.',
            risk="confidential", today="2026-01-02", refresh=False,
        )
        result = scaffold.add_neural("ops-hub", repo_root=self.root, today="2026-01-05")
        expected = [dest for _, dest in scaffold.neural_files("ops-hub")]
        self.assertEqual(result, {"project": "ops-hub", "target": "ops-hub", "created": expected})
        for dest in expected:
            with self.subTest(file=dest):
                text = self.read(dest)
                self.assertNotIn("{{", text)
        manifest = json.loads(self.read("projects/ops-hub/neural/manifest.json"))
        self.assertEqual(manifest["project"], "ops-hub")
        self.assertEqual(manifest["title"], 'The "Ops" Hub · Neural Graph')
        self.assertEqual(manifest["subtitle"], 'Track "live" \\ core items.')
        self.assertIn("confidential", self.read("projects/ops-hub/neural/plan.md"))

    def test_add_neural_refuses_missing_project_or_existing_files(self) -> None:
        with self.assertRaises(scaffold.ScaffoldError) as ctx:
            scaffold.add_neural("missing", repo_root=self.root)
        self.assertIn("does not exist", str(ctx.exception))

        scaffold.add_area("project", "alpha", repo_root=self.root, refresh=False)
        existing = self.root / "projects" / "alpha" / "neural" / "plan.md"
        existing.parent.mkdir(parents=True)
        existing.write_text("custom\n", encoding="utf-8")
        with self.assertRaises(scaffold.ScaffoldError) as ctx2:
            scaffold.add_neural("alpha", repo_root=self.root)
        self.assertIn("nothing written", str(ctx2.exception))
        self.assertEqual(existing.read_text(encoding="utf-8"), "custom\n")

    def test_cli_neural_command(self) -> None:
        scaffold.add_area("project", "alpha", repo_root=self.root, title="Alpha", refresh=False)
        out, err = io.StringIO(), io.StringIO()
        code = scaffold.main(["neural", "alpha"], repo_root=self.root, stdout=out, stderr=err)
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertEqual(json.loads(out.getvalue())["target"], "alpha")

        out2, err2 = io.StringIO(), io.StringIO()
        self.assertEqual(scaffold.main(["neural", "alpha"], repo_root=self.root, stdout=out2, stderr=err2), 2)
        self.assertIn("already has neural files", err2.getvalue())


if __name__ == "__main__":
    unittest.main()

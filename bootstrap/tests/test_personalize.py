"""Tests for bootstrap/personalize.py: answers validation, planning, and a full setup.

Every test works on a fresh copy of the kit in a temporary folder; the kit itself is never
modified. Run from the kit root:

    python -m unittest discover -s bootstrap/tests
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT_ROOT / "bootstrap"))

import personalize  # noqa: E402
import update  # noqa: E402

EXAMPLE = json.loads((KIT_ROOT / "bootstrap" / "answers.example.json").read_text(encoding="utf-8"))
CATALOG = personalize.load_catalog(KIT_ROOT)
IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "workbench-answers.json")


def answers(**changes):
    data = copy.deepcopy(EXAMPLE)
    for dotted, value in changes.items():
        target = data
        keys = dotted.split("__")
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = value
    return data


class KitCopy(unittest.TestCase):
    """A fresh copy of the kit per test."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "kit"
        shutil.copytree(KIT_ROOT, self.root, ignore=IGNORE)

    def write_answers(self, data) -> Path:
        path = self.root / "workbench-answers.json"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return path

    def run_cli(self, *args: str) -> tuple[int, dict | None, str]:
        out, err = io.StringIO(), io.StringIO()
        code = personalize.main(list(args), repo_root=self.root, stdout=out, stderr=err)
        text = out.getvalue()
        return code, (json.loads(text) if text.strip() else None), err.getvalue()

    def tree(self) -> dict[str, bytes]:
        return {
            p.relative_to(self.root).as_posix(): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts
        }


class NormalizeAnswersTests(unittest.TestCase):
    def test_example_answers_are_valid(self) -> None:
        clean = personalize.normalize_answers(EXAMPLE, catalog=CATALOG)
        self.assertEqual(clean["owner"]["short"], "Pat")
        self.assertEqual(clean["workbench"]["name"], "ai-workbench")
        self.assertEqual([a["name"] for a in clean["areas"]["projects"]], ["q3-pricing", "customer-onboarding"])
        self.assertTrue(clean["areas"]["projects"][1]["local_rules"])

    def test_defaults_fill_optional_answers(self) -> None:
        data = answers()
        del data["owner"]["short"]
        del data["workbench"]["name"]
        del data["python"]
        del data["agents"]
        data["workbench"]["purpose"] = "Help Pat with operations"
        clean = personalize.normalize_answers(data, catalog=CATALOG)
        self.assertEqual(clean["owner"]["short"], "Pat")
        self.assertEqual(clean["workbench"]["name"], "ai-workbench")
        self.assertEqual(clean["python"], "python")
        self.assertEqual(clean["agents"], ["claude"])
        self.assertTrue(clean["workbench"]["purpose"].endswith("."))

    def test_github_handle_drops_a_leading_at(self) -> None:
        clean = personalize.normalize_answers(answers(owner__github="@patexample"), catalog=CATALOG)
        self.assertEqual(clean["owner"]["github"], "patexample")

    def test_rejections(self) -> None:
        bad_cases = {
            "owner name missing": answers(owner__name=""),
            "bad github": answers(owner__github="not a handle!"),
            "bad repo name": answers(workbench__name="my workbench"),
            "purpose missing": answers(workbench__purpose=" "),
            "bad area slug": answers(areas__projects=[{"name": "Q3 Pricing"}]),
            "duplicate area": answers(areas__domains=[{"name": "pricing"}, {"name": "pricing"}]),
            "unknown risk class": answers(risk_classes=["read-only", "made-up"]),
            "no risk classes": answers(risk_classes=[]),
            "no gates": answers(release_gates=[]),
            "bad policy": answers(curator_policy="anything-goes"),
            "reviewer missing": answers(review_loop={"enabled": True, "reviewer": ""}),
            "custom collides": answers(
                custom_risk_classes=[{"id": "financial", "meaning": "m", "gate": "g"}]
            ),
            "custom incomplete": answers(custom_risk_classes=[{"id": "regulated", "meaning": "m"}]),
            "wrong version": answers(kit_answers_version=2),
            "areas not a list": answers(areas__programs={"name": "crm"}),
        }
        for label, data in bad_cases.items():
            with self.subTest(label):
                with self.assertRaises(personalize.AnswersError):
                    personalize.normalize_answers(data, catalog=CATALOG)
        with self.assertRaises(personalize.AnswersError):
            personalize.normalize_answers(["not", "an", "object"], catalog=CATALOG)

    def test_custom_class_is_used_and_may_be_listed(self) -> None:
        custom = [{"id": "regulated", "meaning": "Handles regulated records.", "gate": "Compliance sign-off."}]
        clean = personalize.normalize_answers(
            answers(
                custom_risk_classes=custom,
                risk_classes=["read-only", "regulated"],
                areas__projects=[{"name": "audit-prep", "risk": "regulated"}],
            ),
            catalog=CATALOG,
        )
        table = personalize.block_risk_classes(clean, CATALOG)
        self.assertIn("| `regulated` | Handles regulated records. | Compliance sign-off. |", table)
        self.assertIn("`read-only`", table)
        self.assertNotIn("`financial`", table)
        self.assertEqual(clean["areas"]["projects"][0]["risk"], "regulated")

    def test_project_risk_must_be_a_chosen_class(self) -> None:
        with self.assertRaises(personalize.AnswersError) as caught:
            personalize.normalize_answers(
                answers(areas__projects=[{"name": "ops", "risk": "read-only, top secret"}]),
                catalog=CATALOG,
            )
        self.assertIn("top secret", str(caught.exception))
        clean = personalize.normalize_answers(
            answers(areas__projects=[{"name": "ops", "risk": " confidential ,financial "}]), catalog=CATALOG
        )
        self.assertEqual(clean["areas"]["projects"][0]["risk"], "confidential, financial")

    def test_agent_names_are_normalized_and_deduplicated(self) -> None:
        clean = personalize.normalize_answers(
            answers(agents=["Claude Code", "GitHub  Copilot", "claude", "Some Tool"]), catalog=CATALOG
        )
        self.assertEqual(clean["agents"], ["claude", "copilot", "some tool"])
        clean = personalize.normalize_answers(answers(agents=["Antigravity", "Gemini CLI", "gemini"]), catalog=CATALOG)
        self.assertEqual(clean["agents"], ["gemini"])

    def test_hosting(self) -> None:
        self.assertEqual(personalize.normalize_answers(EXAMPLE, catalog=CATALOG)["hosting"], "github")
        data = answers()
        del data["hosting"]
        self.assertEqual(personalize.normalize_answers(data, catalog=CATALOG)["hosting"], "github")
        for bad in (
            answers(hosting="dropbox"),
            answers(hosting="local", review_loop={"enabled": True, "reviewer": "Some Reviewer"}),
        ):
            with self.subTest(hosting=bad["hosting"]):
                with self.assertRaises(personalize.AnswersError):
                    personalize.normalize_answers(bad, catalog=CATALOG)

    def test_private_folders(self) -> None:
        clean = personalize.normalize_answers(
            answers(private_folders=["projects\\hiring\\candidates\\", "/notes/private"]), catalog=CATALOG
        )
        self.assertEqual(clean["private_folders"], ["projects/hiring/candidates", "notes/private"])
        drive_path = "C" + ":/data"  # split so the publishing sweep's drive-path rule stays quiet
        for bad in (["../outside"], ["system/secrets"], ["knowledge"], [".agents/x"], [drive_path], ["a", "a"], "a"):
            with self.subTest(folders=bad):
                with self.assertRaises(personalize.AnswersError):
                    personalize.normalize_answers(answers(private_folders=bad), catalog=CATALOG)

    def test_private_folders_inside_each_other_or_differing_only_in_case(self) -> None:
        # The outer folder's ignore rule would hide the inner one's README; on Windows and macOS
        # two spellings are one folder.
        for bad in (["clients", "clients/acme"], ["clients/acme", "clients"], ["Clients", "clients"]):
            with self.subTest(folders=bad):
                with self.assertRaises(personalize.AnswersError):
                    personalize.normalize_answers(answers(private_folders=bad), catalog=CATALOG)
        clean = personalize.normalize_answers(answers(private_folders=["clients", "clients-old"]), catalog=CATALOG)
        self.assertEqual(clean["private_folders"], ["clients", "clients-old"])

    def test_project_details_are_kept(self) -> None:
        clean = personalize.normalize_answers(EXAMPLE, catalog=CATALOG)
        details = clean["areas"]["projects"][0]["details"]
        self.assertEqual(details["who"], "Pat and the leadership team.")
        self.assertEqual(clean["areas"]["projects"][1]["details"]["cadence"], "")


class BlockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clean = personalize.normalize_answers(EXAMPLE, catalog=CATALOG)

    def test_risk_table_follows_catalog_order(self) -> None:
        table = personalize.block_risk_classes(self.clean, CATALOG)
        ids = re.findall(r"^\| `([a-z-]+)` \|", table, flags=re.MULTILINE)
        order = list(CATALOG)
        self.assertEqual(ids, sorted(ids, key=order.index))

    def test_non_negotiables_include_defaults_and_extras(self) -> None:
        text = personalize.block_non_negotiables(self.clean)
        self.assertIn("Never merge a pull request or push to `main` without Pat's explicit approval", text)
        self.assertIn("Company work stays inside approved tools", text)
        local = personalize.normalize_answers(answers(hosting="local"), catalog=CATALOG)
        text = personalize.block_non_negotiables(local)
        self.assertIn("Never merge into `main` without Pat's explicit approval", text)
        self.assertIn("Never add a remote, push, or upload this workbench anywhere.", text)

    def test_data_rules_default_when_none_given(self) -> None:
        clean = personalize.normalize_answers(answers(data_rules=[], private_folders=[]), catalog=CATALOG)
        self.assertIn("No special data rules yet", personalize.block_data_rules(clean))

    def test_data_rules_name_the_private_folders(self) -> None:
        text = personalize.block_data_rules(self.clean)
        self.assertIn("`projects/customer-onboarding/customer-files/`", text)
        self.assertIn("never committed", text)

    def test_hosting_specific_blocks(self) -> None:
        github = self.clean
        local = personalize.normalize_answers(answers(hosting="local"), catalog=CATALOG)
        remote = personalize.normalize_answers(answers(hosting="remote"), catalog=CATALOG)
        self.assertTrue(personalize.block_sync_step(github).startswith("1. `git pull`."))
        self.assertIn("nothing to pull", personalize.block_sync_step(local))
        self.assertNotIn("git pull", personalize.block_sync_step(local))
        self.assertIn("--since-ref origin/main --pr", personalize.block_loop_command(github))
        self.assertIn("--since-ref main`", personalize.block_loop_command(local))
        self.assertIn("merge request", personalize.block_finish_work(remote))
        self.assertNotIn("merge request", personalize.block_finish_work(github))
        self.assertIn("`git merge --no-ff <branch>`", personalize.block_finish_work(local))
        self.assertIn("There is no AI reviewer", personalize.block_finish_work(local))
        self.assertIn("```text", personalize.block_signature_rule(github))
        self.assertIn("commit trailers carry the attribution", personalize.block_signature_rule(local))
        self.assertIn("this computer only", personalize.block_hosting_line(local))

    def test_agents_block_names_branch_prefixes(self) -> None:
        clean = personalize.normalize_answers(answers(agents=["claude", "codex", "Some Tool"]), catalog=CATALOG)
        text = personalize.block_agents(clean)
        self.assertIn("`claude/<task-name>`", text)
        self.assertIn("`codex/<task-name>`", text)
        self.assertIn("`some-tool/<task-name>`", text)
        clean = personalize.normalize_answers(answers(agents=["antigravity"]), catalog=CATALOG)
        text = personalize.block_agents(clean)
        self.assertIn("- Antigravity (Gemini): branches `gemini/<task-name>`, commit trailer `Agent: Gemini`;", text)
        self.assertIn("`.agents/rules/`", text)

    def test_review_loop_block_both_ways(self) -> None:
        self.assertIn("No AI reviewer", personalize.block_review_loop(self.clean))
        clean = personalize.normalize_answers(
            answers(review_loop={"enabled": True, "reviewer": "Cursor Bugbot"}), catalog=CATALOG
        )
        text = personalize.block_review_loop(clean)
        self.assertIn("An AI reviewer (Cursor Bugbot) looks at every pull request once", text)
        for block in (text, personalize.block_review_loop(self.clean),
                      personalize.block_review_loop(personalize.normalize_answers(answers(hosting="local"), catalog=CATALOG))):
            self.assertIn("`docs/review-loop.md`", block)


class PlanTests(KitCopy):
    def plan(self, data):
        clean = personalize.normalize_answers(data, catalog=CATALOG)
        return personalize.make_plan(self.root, clean, CATALOG, today="2026-01-02")

    def test_plan_renders_every_template(self) -> None:
        plan = self.plan(EXAMPLE)
        targets = {r["target"] for r in plan["renders"]}
        self.assertEqual(
            targets,
            {
                ".github/CODEOWNERS",
                "AGENTS.md",
                "CLAUDE.md",
                "README.md",
                "docs/operating-doctrine.md",
                "system/curator/rubric.md",
            },
        )
        for render in plan["renders"]:
            self.assertIsNone(personalize.PLACEHOLDER_RE.search(render["text"]), render["target"])

    def test_no_github_handle_drops_codeowners(self) -> None:
        plan = self.plan(answers(owner__github=""))
        self.assertIn(".github/CODEOWNERS.tmpl", plan["remove_templates"])
        self.assertNotIn(".github/CODEOWNERS", {r["target"] for r in plan["renders"]})

    def test_codeowners_only_for_github_hosting(self) -> None:
        for hosting in ("remote", "local"):
            with self.subTest(hosting=hosting):
                plan = self.plan(answers(hosting=hosting))
                self.assertIn(".github/CODEOWNERS.tmpl", plan["remove_templates"])

    def test_existing_private_folder_readme_is_refused(self) -> None:
        folder = self.root / "projects" / "customer-onboarding" / "customer-files"
        folder.mkdir(parents=True)
        (folder / "README.md").write_text("mine\n", encoding="utf-8")
        with self.assertRaises(personalize.AnswersError):
            self.plan(EXAMPLE)

    def test_private_folder_that_is_an_area_folder_is_refused(self) -> None:
        # Found by Bugbot: the area's README became the private stub and its other files untracked.
        for folder in ("projects/q3-pricing", "Projects/Q3-Pricing", "programs/spreadsheets", "projects/q3-pricing/decisions"):
            with self.subTest(folder=folder):
                with self.assertRaisesRegex(personalize.AnswersError, "out of git"):
                    self.plan(answers(private_folders=[folder]))

    def test_private_folder_above_an_area_is_refused(self) -> None:
        (self.root / "projects" / "README.md").unlink()  # leave only the planned files to catch it
        with self.assertRaisesRegex(personalize.AnswersError, "out of git"):
            self.plan(answers(private_folders=["projects"]))

    def test_private_folder_in_place_of_a_file_is_refused(self) -> None:
        for folder in ("README.md", "projects/q3-pricing/README.md", "projects/q3-pricing/README.md/notes", "LICENSE", "LICENSE/notes"):
            with self.subTest(folder=folder):
                with self.assertRaisesRegex(personalize.AnswersError, "collides with"):
                    self.plan(answers(private_folders=[folder]))

    def test_private_folder_refusal_writes_nothing(self) -> None:
        before = self.tree()
        path = self.write_answers(answers(private_folders=["projects/q3-pricing"]))
        code, _, err = self.run_cli("--answers", str(path))
        self.assertEqual(code, 2, err)
        self.assertIn("out of git", err)
        after = self.tree()
        after.pop("workbench-answers.json")
        self.assertEqual(after, before)

    def test_unknown_placeholder_in_a_template_is_refused(self) -> None:
        (self.root / "docs" / "extra.md.tmpl").write_text("Hi {{owner.nickname}}\n", encoding="utf-8")
        with self.assertRaises(personalize.AnswersError):
            self.plan(EXAMPLE)

    def test_area_that_would_overwrite_is_refused(self) -> None:
        (self.root / "projects" / "q3-pricing").mkdir(parents=True)
        (self.root / "projects" / "q3-pricing" / "README.md").write_text("mine\n", encoding="utf-8")
        with self.assertRaises(personalize.AnswersError):
            self.plan(EXAMPLE)


class CliTests(KitCopy):
    def test_dry_run_writes_nothing(self) -> None:
        self.write_answers(EXAMPLE)
        before = self.tree()
        code, plan, _ = self.run_cli("--dry-run", "--date", "2026-01-02")
        self.assertEqual(code, 0)
        self.assertEqual(len(plan["areas"]), 6)
        self.assertEqual(self.tree(), before)

    def test_full_setup(self) -> None:
        answers_path = self.write_answers(EXAMPLE)
        code, summary, err = self.run_cli("--date", "2026-01-02")
        self.assertEqual(code, 0, err)
        self.assertEqual(summary["problems"], [])
        self.assertEqual(
            summary["kit_files"]["removed"],
            ["bootstrap/", "UPDATE.md", "CHANGES.md", "VERSION", ".github/workflows/kit.yml"],
        )
        for rel in summary["kit_files"]["removed"]:
            self.assertFalse((self.root / rel).exists(), rel)
        self.assertEqual(
            summary["kit_files"]["moved_to_scratch"],
            ["scratch/BOOTSTRAP.md", "scratch/workbench-answers.json"],
        )
        self.assertFalse(answers_path.exists())
        self.assertFalse((self.root / "BOOTSTRAP.md").exists())
        self.assertFalse((self.root / "bootstrap").exists())
        self.assertTrue((self.root / "scratch" / "BOOTSTRAP.md").exists(), "the guide stays readable")
        self.assertTrue((self.root / "scratch" / "workbench-answers.json").exists())
        self.assertEqual(list(self.root.rglob("*.tmpl")), [])
        self.assertEqual(personalize.leftover_placeholders(self.root), [])

        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn('"the owner" below means Pat', agents)
        self.assertIn("On this machine Python runs as `python3`", agents)
        self.assertIn("Changing anything in the CRM other than reading it.", agents)
        self.assertIn("1. `git pull`.", agents)
        self.assertIn("--since-ref origin/main --pr <pull request number>", agents)
        headings = [line for line in agents.splitlines() if line.startswith("## ")]
        after = headings[headings.index("## Finishing work") + 1]
        self.assertEqual(after, "## The knowledge loop", "Finishing work calls it the next section")
        project_readme = (self.root / "projects" / "q3-pricing" / "README.md").read_text(encoding="utf-8")
        self.assertIn("- Who it is for: Pat and the leadership team.", project_readme)
        self.assertIn("- Deadline or cadence: Ready by the last Friday of the quarter.", project_readme)

        private = self.root / "projects" / "customer-onboarding" / "customer-files"
        self.assertTrue((private / "README.md").exists())
        gitignore = (self.root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("projects/customer-onboarding/customer-files/*\n", gitignore)
        self.assertIn("!projects/customer-onboarding/customer-files/README.md\n", gitignore)
        self.assertIn("\nscratch/\n", gitignore)  # where BOOTSTRAP.md and the answers went
        claude = (self.root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("@AGENTS.md", claude.splitlines())  # the import sits on its own line
        rubric = (self.root / "system" / "curator" / "rubric.md").read_text(encoding="utf-8")
        self.assertRegex(rubric, r"(?m)^policy: bootstrap$")
        self.assertIn("@patexample", (self.root / ".github" / "CODEOWNERS").read_text(encoding="utf-8"))
        self.assertTrue((self.root / "docs" / "workbench-starter-LICENSE.txt").exists())
        self.assertFalse((self.root / "LICENSE").exists())
        record = (self.root / "docs" / "setup-record.md").read_text(encoding="utf-8")
        self.assertIn("2026-01-02", record)
        self.assertTrue(record.rstrip().endswith("the next one starts from it."), "an update's line goes at the end")
        self.assertIn("\n## Kit updates\n", record)
        for text in (record, agents):
            self.assertIn(personalize.KIT_URL, text)
        self.assertEqual(update.show(update.workbench_version(self.root)), personalize.KIT_VERSION)

        for rel in (
            "projects/q3-pricing/README.md",
            "projects/q3-pricing/failures.md",
            "projects/customer-onboarding/AGENTS.md",
            "projects/customer-onboarding/CLAUDE.md",
            ".agents/rules/project-customer-onboarding.md",
            "knowledge/projects/q3-pricing/README.md",
            "knowledge/programs/crm/SKILL.md",
            "programs/spreadsheets/README.md",
            "knowledge/domains/pricing.md",
            "knowledge/domains/tooling.md",
        ):
            self.assertTrue((self.root / rel).exists(), rel)
        self.assertFalse((self.root / "projects" / "q3-pricing" / "AGENTS.md").exists())
        index = (self.root / "knowledge" / "index.md").read_text(encoding="utf-8")
        self.assertIn("| `q3-pricing` | Q3 pricing review: Recommend", index)
        self.assertIn("| confidential, financial |", index)

    def test_keep_kit_files(self) -> None:
        answers_path = self.write_answers(EXAMPLE)
        code, _, err = self.run_cli("--keep-kit-files")
        self.assertEqual(code, 0, err)
        self.assertTrue((self.root / "BOOTSTRAP.md").exists())
        self.assertTrue((self.root / "bootstrap" / "personalize.py").exists())
        self.assertTrue(answers_path.exists())

    def test_refusals(self) -> None:
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("answers file not found", err)

        (self.root / "workbench-answers.json").write_text("{not json", encoding="utf-8")
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", err)

        self.write_answers(answers(curator_policy="anything-goes"))
        before = self.tree()
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(self.tree(), before)

    def test_refuses_a_synced_folder_and_writes_nothing(self) -> None:
        self.write_answers(EXAMPLE)
        before = self.tree()
        location = personalize._engine(self.root)[0]
        machine = location.Machine(self.root / "home", [(self.root.parent, "OneDrive syncs this folder")])
        with mock.patch.object(location, "this_machine", lambda: machine):
            for args in ((), ("--dry-run",)):
                with self.subTest(args=args):
                    code, out, err = self.run_cli(*args)
                    self.assertEqual((code, out), (2, None))
                    self.assertIn("Not a safe place for the workbench", err)
                    self.assertIn("OneDrive syncs this folder", err)
                    self.assertEqual(self.tree(), before)
            self.assertEqual(self.run_cli("--owner-says-not-synced")[0], 2, "the owner's word does not outweigh it")
            self.assertEqual(self.tree(), before)

    def test_a_folder_that_could_not_be_checked_waits_for_the_owners_word(self) -> None:
        self.write_answers(EXAMPLE)
        before = self.tree()
        location = personalize._engine(self.root)[0]
        machine = location.Machine(self.root / "home", unread=["OneDrive's list of folders (denied)"])
        with mock.patch.object(location, "this_machine", lambda: machine):
            for args in ((), ("--dry-run",)):
                with self.subTest(args=args):
                    code, out, err = self.run_cli(*args)
                    self.assertEqual((code, out), (2, None))
                    self.assertIn("ask the owner", err)
                    self.assertIn("--owner-says-not-synced", err)
                    self.assertNotIn("Move this folder", err)
                    self.assertEqual(self.tree(), before)
            code, _, err = self.run_cli("--owner-says-not-synced", "--date", "2026-01-02")
        self.assertEqual(code, 0, err)
        self.assertTrue((self.root / "docs" / "setup-record.md").exists())

    def test_refuses_a_second_run_and_a_non_kit_folder(self) -> None:
        self.write_answers(EXAMPLE)
        (self.root / "docs" / "setup-record.md").write_text("done\n", encoding="utf-8")
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("already set up", err)

        (self.root / "docs" / "setup-record.md").unlink()
        (self.root / "BOOTSTRAP.md").unlink()
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("does not look like the starter kit", err)

    def test_failed_final_check_keeps_kit_files(self) -> None:
        self.write_answers(EXAMPLE)
        stray = self.root / "docs" / "getting-started.md"
        stray.write_text(stray.read_text(encoding="utf-8") + "\nHello {{owner.name}}\n", encoding="utf-8")
        code, summary, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertTrue(any("getting-started.md" in p for p in summary["problems"]))
        self.assertIn("final check failed", err)
        self.assertTrue((self.root / "BOOTSTRAP.md").exists())
        self.assertTrue((self.root / "workbench-answers.json").exists())

    def test_show_prints_a_rendered_file(self) -> None:
        self.write_answers(EXAMPLE)
        before = self.tree()
        out, err = io.StringIO(), io.StringIO()
        code = personalize.main(["--dry-run", "--show", "AGENTS.md"], repo_root=self.root, stdout=out, stderr=err)
        self.assertEqual(code, 0, err.getvalue())
        text = out.getvalue()
        self.assertTrue(text.startswith("===== AGENTS.md =====\n# AGENTS.md: ai-workbench"))
        self.assertIn('"the owner" below means Pat', text)
        self.assertEqual(self.tree(), before)

        code, _, err = self.run_cli("--dry-run", "--show", "NOPE.md")
        self.assertEqual(code, 2)
        self.assertIn("not a rendered file", err)
        code, _, err = self.run_cli("--show", "AGENTS.md")
        self.assertEqual(code, 2)
        self.assertIn("only with --dry-run", err)
        self.assertEqual(self.tree(), before)

    def test_local_hosting_setup(self) -> None:
        self.write_answers(
            answers(
                hosting="local",
                release_gates=["Merging anything into main.", "Sending any email on Pat's behalf."],
            )
        )
        code, summary, err = self.run_cli("--date", "2026-01-02")
        self.assertEqual(code, 0, err)
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertNotIn("git pull", agents)
        self.assertIn("nothing to pull", agents)
        self.assertNotIn("pull request", agents)
        self.assertIn("`python system/loop.py --since-ref main` (run it on the task branch)", agents)
        self.assertIn("`git merge --no-ff <branch>`", agents)
        self.assertIn("Never add a remote, push, or upload this workbench anywhere.", agents)
        self.assertFalse((self.root / ".github" / "CODEOWNERS").exists())
        self.assertFalse((self.root / ".github" / "CODEOWNERS.tmpl").exists())
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("this computer only (no remote)", readme)
        record = (self.root / "docs" / "setup-record.md").read_text(encoding="utf-8")
        self.assertIn("this computer only", record)

    def test_remote_hosting_setup(self) -> None:
        self.write_answers(answers(hosting="remote"))
        code, _, err = self.run_cli("--date", "2026-01-02")
        self.assertEqual(code, 0, err)
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("1. `git pull`.", agents)
        self.assertIn("(some git servers call it a merge request)", agents)
        self.assertFalse((self.root / ".github" / "CODEOWNERS").exists())

    @unittest.skipIf(shutil.which("git") is None, "git is not installed")
    def test_private_folder_files_are_ignored_by_git(self) -> None:
        self.write_answers(EXAMPLE)
        code, _, err = self.run_cli("--date", "2026-01-02")
        self.assertEqual(code, 0, err)
        empty_config = Path(self._tmp.name) / "empty-gitconfig"
        empty_config.write_text("", encoding="utf-8")
        env = {**update.location.git_environment(), "GIT_CONFIG_GLOBAL": str(empty_config), "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, env=env)
        folder = "projects/customer-onboarding/customer-files"
        (self.root / folder / "contract.txt").write_text("private\n", encoding="utf-8")

        def ignored(rel: str) -> bool:
            done = subprocess.run(["git", "check-ignore", "-q", rel], cwd=self.root, env=env)
            self.assertIn(done.returncode, (0, 1), f"git check-ignore failed for {rel}")
            return done.returncode == 0

        self.assertTrue(ignored(f"{folder}/contract.txt"))
        self.assertFalse(ignored(f"{folder}/README.md"))
        self.assertTrue(ignored("scratch/BOOTSTRAP.md"))
        self.assertTrue(ignored("scratch/workbench-answers.json"))
        self.assertFalse(ignored("AGENTS.md"))


class EndToEndTests(KitCopy):
    """The personalized repository works: its tests pass and a lesson goes round the loop."""

    def py(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_personalized_workbench_runs(self) -> None:
        self.write_answers(EXAMPLE)
        done = self.py("bootstrap/personalize.py", "--date", "2026-01-02")
        self.assertEqual(done.returncode, 0, done.stderr)

        tests = self.py("-m", "unittest", "discover", "-s", "system/tests")
        self.assertEqual(tests.returncode, 0, tests.stderr[-3000:])
        self.assertRegex(tests.stderr, r"Ran [1-9]\d* tests?")

        lesson = Path(self._tmp.name) / "lesson.md"
        lesson.write_text(
            "## Exports cap at 10,000 rows (validated-once)\n\n"
            "- **Lesson:** filter by quarter before exporting.\n",
            encoding="utf-8",
        )
        capture = self.py(
            "system/reflect/from_manual.py",
            "--claim", "CRM exports silently stop at 10,000 rows; filter by quarter first.",
            "--evidence", "An export of all 2025 deals stopped at row 10,000.",
            "--scope", "program:crm",
            "--type", "api-reference",
            "--confidence", "medium",
            "--destination", "knowledge/programs/crm/api-reference.md",
            "--content-file", str(lesson),
        )
        self.assertEqual(capture.returncode, 0, capture.stderr)
        loop = self.py("system/loop.py")
        self.assertEqual(loop.returncode, 0, loop.stderr)
        summary = json.loads(loop.stdout)
        self.assertEqual(summary["classified"]["auto_accept"], 1)
        self.assertEqual(summary["absorbed"]["changed"], 1)
        self.assertTrue(summary["index_changed"])
        recall = self.py("system/recall.py", "program:crm", "--cat")
        self.assertIn("Exports cap at 10,000 rows", recall.stdout)
        index = (self.root / "knowledge" / "index.md").read_text(encoding="utf-8")
        self.assertRegex(index, r"\| `crm` \|.*\| 1 \|")


if __name__ == "__main__":
    unittest.main()

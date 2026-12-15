"""Keep every rule file short enough to be read whole, and every project's rules within reach.

Agents cut a rule file that is too long and say nothing about it: the rules past the cut are simply
not there. ``docs/rule-files.md`` has each agent's limit and where it comes from. These tests hold
the repository's own files to the strictest ones, and fail when:

- an ``AGENTS.md`` is over 20,000 bytes (Antigravity reads the first 24,000 of a rule file; the rest
  is room to grow), counted with Windows line endings whatever this checkout's are;
- an ``AGENTS.md`` and the ones in the folders above it come to more than 32 KiB together, where
  Codex stops adding them;
- a file in ``.agents/rules/`` is over 20,000 bytes, or its opening lines lack what Antigravity needs
  to load it;
- a project has an ``AGENTS.md`` of its own and no pointer to it in ``.agents/rules/``;
- a rule file holds an ``@[label](path)`` include, which only Antigravity fills in.

Run them alone after changing a rule file: ``python -m unittest system.tests.test_rule_files``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT_ROOT))

from system import location, scaffold  # noqa: E402

RULE_FILE_MAX = 20_000
CODEX_TOGETHER_MAX = 32 * 1024
TRIGGERS = ("always_on", "model_decision", "glob", "manual")
INCLUDE = re.compile(r"@\[[^\]\n]*\]\([^)\n]*\)")
FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*$", re.S | re.M)
SKIP_DIRS = {".git", ".claude", ".worktrees", ".venv", "venv", "node_modules", "__pycache__", "scratch", "transcripts"}
HOW_TO_SHORTEN = "move long reference text into a doc the file names and keep the rules in it (docs/rule-files.md)"


def is_rule_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name in ("AGENTS.md", "CLAUDE.md") or re.fullmatch(r"\.agents/rules/[^/]+\.md", rel) is not None


def rule_files(root: Path) -> list[str]:
    """The rule files git tracks or would add, the ignored ones left out; without git, a walk. One that
    git names and is gone is left out; one that cannot be read stays in, and reading it fails."""
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True, timeout=120, env=location.git_environment(),
        ).stdout.decode("utf-8", "replace").split("\0")
    except (OSError, subprocess.SubprocessError):
        listed = []
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            listed += [(Path(folder) / name).relative_to(root).as_posix() for name in names]
    return sorted({rel for rel in listed if is_rule_file(rel) and os.path.lexists(root / rel)})


def read(root: Path, rel: str) -> str:
    return (root / rel).read_bytes().decode("utf-8", "replace").replace("\r\n", "\n")


def size(text: str) -> int:
    """Bytes on disk with Windows line endings: what an agent there has to read."""
    return len(text.encode("utf-8")) + text.count("\n")


def too_long(root: Path, files: list[str]) -> list[str]:
    found = []
    for rel in files:
        # CLAUDE.md is left out: Claude Code reads all of it, and here it only imports AGENTS.md.
        if not rel.endswith("CLAUDE.md") and size(read(root, rel)) > RULE_FILE_MAX:
            found.append(f"{rel}: {size(read(root, rel)):,} bytes, over {RULE_FILE_MAX:,}: {HOW_TO_SHORTEN}")
    return found


def too_long_together(root: Path, files: list[str]) -> list[str]:
    agents = [rel for rel in files if rel.rsplit("/", 1)[-1] == "AGENTS.md"]
    found = []
    for rel in agents:
        folder = rel.rpartition("/")[0]
        chain = [a for a in agents if not (above := a.rpartition("/")[0]) or folder == above or folder.startswith(above + "/")]
        total = sum(size(read(root, a)) for a in chain)
        if total > CODEX_TOGETHER_MAX:
            found.append(f"{' + '.join(chain)}: {total:,} bytes together, over the {CODEX_TOGETHER_MAX:,} Codex "
                         f"reads: {HOW_TO_SHORTEN}")
    return found


def not_loaded_by_antigravity(root: Path, files: list[str]) -> list[str]:
    found = []
    for rel in files:
        if not rel.startswith(".agents/rules/"):
            continue
        head = FRONTMATTER.match(read(root, rel))
        fields = dict(re.findall(r"^(\w+):[ \t]*(.*?)[ \t]*$", head.group(1), re.M)) if head else {}
        trigger = fields.get("trigger", "").strip("\"'")
        if trigger not in TRIGGERS:
            found.append(f"{rel}: it must open with ---, a trigger: line ({', '.join(TRIGGERS)}) and ---")
        elif trigger == "model_decision" and not fields.get("description", "").strip("\"' "):
            found.append(f"{rel}: a model_decision rule needs a description: it is all the model sees of the rule")
    return found


def includes(root: Path, files: list[str]) -> list[str]:
    return [
        f"{rel}: {match.group(0)}: name the doc in words instead; only Antigravity fills this in"
        for rel in files
        for match in INCLUDE.finditer(read(root, rel))
    ]


class ThisRepositoryTests(unittest.TestCase):
    """The repository's own rule files."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.files = rule_files(KIT_ROOT)

    def test_the_rule_files_are_found(self) -> None:
        """A check that finds nothing passes on anything."""
        self.assertIn("AGENTS.md", self.files)
        self.assertIn("CLAUDE.md", self.files)

    def test_each_is_short_enough_to_be_read_whole(self) -> None:
        self.assertEqual(too_long(KIT_ROOT, self.files), [])

    def test_each_folders_rules_are_short_enough_together(self) -> None:
        self.assertEqual(too_long_together(KIT_ROOT, self.files), [])

    def test_antigravity_loads_every_rule(self) -> None:
        self.assertEqual(not_loaded_by_antigravity(KIT_ROOT, self.files), [])

    def test_every_project_with_rules_has_its_pointer(self) -> None:
        self.assertEqual(
            scaffold.missing_pointers(KIT_ROOT), [], "run: python system/scaffold.py pointers"
        )

    def test_no_rule_file_holds_an_include(self) -> None:
        self.assertEqual(includes(KIT_ROOT, self.files), [])


class ChecksTests(unittest.TestCase):
    """The checks themselves, on trees made for them."""

    def tree(self, **contents: str) -> tuple[Path, list[str]]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, text in contents["files"].items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        return root, sorted(rel for rel in contents["files"] if is_rule_file(rel))

    def test_size_counts_windows_line_endings(self) -> None:
        self.assertEqual(size("ab\ncd\n"), 8)
        root, files = self.tree(files={"AGENTS.md": "ab\r\ncd\r\n"})
        self.assertEqual(size(read(root, "AGENTS.md")), 8)
        self.assertEqual(size("é"), 2)

    def test_a_long_agents_file_fails(self) -> None:
        line = "x" * 99 + "\n"  # 101 bytes as Windows stores it
        root, files = self.tree(files={
            "AGENTS.md": line * 198,  # 19,998
            "CLAUDE.md": line * 500,
            "projects/p/AGENTS.md": line * 199,  # 20,099; 19,900 without the Windows line endings
            ".agents/rules/r.md": line * 300,
        })
        found = too_long(root, files)
        self.assertEqual([message.split(":")[0] for message in found], [".agents/rules/r.md", "projects/p/AGENTS.md"])
        self.assertIn("20,099 bytes", found[1])

    def test_rules_too_long_together_fail_only_down_one_path(self) -> None:
        line = "x" * 99 + "\n"
        root, files = self.tree(files={
            "AGENTS.md": line * 170,  # 17,170
            "projects/p/AGENTS.md": line * 160,  # 33,330 with the root's
            "projects/q/AGENTS.md": line * 150,  # 32,320 with the root's: under 32,768
            "projects/pp/AGENTS.md": "short\n",  # not below projects/p
        })
        found = too_long_together(root, files)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("AGENTS.md + projects/p/AGENTS.md: 33,330 bytes together"), found[0])

    def test_rules_antigravity_would_drop_fail(self) -> None:
        root, files = self.tree(files={
            ".agents/rules/ok.md": '---\ntrigger: model_decision\ndescription: "Read before x."\n---\nx\n',
            ".agents/rules/ok-manual.md": "---\r\ntrigger: manual\r\n---\r\nx\r\n",
            ".agents/rules/no-frontmatter.md": "x\n",
            ".agents/rules/no-description.md": '---\ntrigger: model_decision\ndescription: ""\n---\nx\n',
            ".agents/rules/wrong-trigger.md": "---\ntrigger: alwaysOn\n---\nx\n",
        })
        self.assertEqual(
            [message.split(":")[0] for message in not_loaded_by_antigravity(root, files)],
            [".agents/rules/no-description.md", ".agents/rules/no-frontmatter.md", ".agents/rules/wrong-trigger.md"],
        )

    def test_an_include_fails_and_a_link_does_not(self) -> None:
        root, files = self.tree(files={
            "AGENTS.md": "See [the guide](docs/a.md), and @AGENTS.md.\n",
            "projects/p/CLAUDE.md": "@[guide](../../docs/a.md)\n",
        })
        self.assertEqual([message.split(":")[0] for message in includes(root, files)], ["projects/p/CLAUDE.md"])

    def test_a_rule_file_that_cannot_be_read_does_not_pass(self) -> None:
        root, _ = self.tree(files={"AGENTS.md": "a\n", "projects/p/CLAUDE.md": "b\n"})
        (root / "projects" / "q" / "AGENTS.md").mkdir(parents=True)  # there, and not readable as a file
        files = rule_files(root) + ["projects/q/AGENTS.md"]
        with self.assertRaises(OSError):
            too_long(root, files)

    @unittest.skipIf(shutil.which("git") is None, "git is not installed")
    def test_a_deleted_rule_file_git_still_lists_is_left_out(self) -> None:
        root, _ = self.tree(files={"AGENTS.md": "a\n", "projects/p/AGENTS.md": "b\n"})
        for args in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=location.git_environment())
        (root / "projects" / "p" / "AGENTS.md").unlink()
        self.assertEqual(rule_files(root), ["AGENTS.md"])

    def test_copies_in_scratch_and_worktrees_are_not_checked(self) -> None:
        root, _ = self.tree(files={
            "AGENTS.md": "a\n", "scratch/workbench-kit/AGENTS.md": "b\n", ".worktrees/claude/t/AGENTS.md": "c\n",
        })
        self.assertEqual(rule_files(root), ["AGENTS.md"])


if __name__ == "__main__":
    unittest.main()

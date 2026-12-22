"""Scaffold new areas of the workbench and keep the knowledge map current.

An *area* is one of:

  - a **program**: a piece of software or a service agents learn to drive
    (a CRM, a spreadsheet tool, a cloud console, a CAD package, an API);
  - a **project**: a body of work with a goal and an end state;
  - a **domain**: a cross-cutting topic whose lessons apply beyond one
    program or project (negotiation, statistics, writing, Python testing).

Commands::

    python system/scaffold.py add project onboarding --title "Customer onboarding" \\
        --purpose "Cut new-customer setup from two weeks to three days." --risk confidential
    python system/scaffold.py add program crm --title "The CRM" --purpose "Where deals live."
    python system/scaffold.py add domain negotiation --title "Negotiation"
    python system/scaffold.py index     # refresh the generated tables in knowledge/index.md
    python system/scaffold.py list      # print every area as JSON
    python system/scaffold.py pointers  # point Antigravity at each project's own rules
    python system/scaffold.py neural onboarding  # add a neural knowledge graph and 2D/3D map to a project

Scaffolding writes skeleton files (structure, not lessons) from the templates
in ``docs/templates/area/``. Lessons always go through the knowledge loop
(``system/loop.py``); nobody hand-edits ``knowledge/``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, Sequence

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
KINDS = ("program", "project", "domain")
INDEX_BEGIN = "<!-- BEGIN GENERATED: areas (python system/scaffold.py index) -->"
INDEX_END = "<!-- END GENERATED: areas -->"
TEMPLATE_DIR = Path("docs") / "templates" / "area"
NEURAL_TEMPLATE_DIR = Path("docs") / "templates" / "neural"

_NEURAL_FILES: list[tuple[str, str]] = [
    ("plan.md", "projects/{name}/neural/plan.md"),
    ("briefs-README.md", "projects/{name}/neural/briefs/README.md"),
    ("manifest.json", "projects/{name}/neural/manifest.json"),
    ("compilers-init.py", "projects/{name}/neural/compilers/__init__.py"),
    ("compilers-sample.py", "projects/{name}/neural/compilers/sample.py"),
    ("sample-data.json", "projects/{name}/neural/data/sample.json"),
]

# (template file, destination) pairs per kind; "{name}" is filled in.
_FILES: dict[str, list[tuple[str, str]]] = {
    "project": [
        ("project-README.md", "projects/{name}/README.md"),
        ("project-failures.md", "projects/{name}/failures.md"),
        ("project-decisions-README.md", "projects/{name}/decisions/README.md"),
        ("knowledge-project-README.md", "knowledge/projects/{name}/README.md"),
    ],
    "program": [
        ("program-README.md", "programs/{name}/README.md"),
        ("knowledge-program-SKILL.md", "knowledge/programs/{name}/SKILL.md"),
        ("knowledge-program-api-reference.md", "knowledge/programs/{name}/api-reference.md"),
        ("knowledge-program-failures.md", "knowledge/programs/{name}/failures.md"),
        ("knowledge-program-CHANGELOG.md", "knowledge/programs/{name}/CHANGELOG.md"),
    ],
    "domain": [
        ("knowledge-domain.md", "knowledge/domains/{name}.md"),
    ],
}
# Optional project-local agent rules (``--local-rules``). The last one is for Antigravity (Google's
# Gemini), which loads no rule file below the folder it was opened in: see docs/rule-files.md.
_POINTER = ("project-rule-pointer.md", ".agents/rules/project-{name}.md")
_LOCAL_RULES: list[tuple[str, str]] = [
    ("project-AGENTS.md", "projects/{name}/AGENTS.md"),
    ("project-CLAUDE.md", "projects/{name}/CLAUDE.md"),
    _POINTER,
]

DEFAULT_RISK = "TBD: name the applicable classes from docs/operating-doctrine.md"
DETAIL_FIELDS = ("done", "who", "cadence")


class ScaffoldError(ValueError):
    """Raised when an area cannot be scaffolded as asked."""


def repo_root_from_file() -> Path:
    return Path(__file__).resolve().parents[1]


def validate_name(name: str) -> str:
    # fullmatch, not match: `$` also matches just before a trailing newline.
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ScaffoldError(
            f"area name {name!r} must be lowercase letters, digits and hyphens "
            "(e.g. 'customer-onboarding'), starting with a letter or digit"
        )
    return name


def _render(template: str, values: dict[str, str]) -> str:
    out = template
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", value)
    return out


def area_files(kind: str, name: str, *, local_rules: bool = False) -> list[tuple[str, str]]:
    if kind not in KINDS:
        raise ScaffoldError(f"kind must be one of {', '.join(KINDS)}")
    pairs = list(_FILES[kind])
    if local_rules:
        if kind != "project":
            raise ScaffoldError("--local-rules applies to projects only")
        pairs += _LOCAL_RULES
    return [(tpl, dest.format(name=name)) for tpl, dest in pairs]


def neural_files(name: str) -> list[tuple[str, str]]:
    """Template/destination pairs for scaffolding a project's neural knowledge graph."""
    validate_name(name)
    return [(tpl, dest.format(name=name)) for tpl, dest in _NEURAL_FILES]


def _json_escape(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)[1:-1]


def add_neural(
    name: str,
    *,
    repo_root: Path,
    today: str | None = None,
) -> dict[str, Any]:
    """Scaffold ``projects/<name>/neural/`` for an existing project; refuse if missing or already set up."""
    validate_name(name)
    project_dir = repo_root / "projects" / name
    if not project_dir.is_dir():
        raise ScaffoldError(
            f"project {name!r} does not exist at projects/{name}/; create it first with "
            f"`python system/scaffold.py add project {name}`"
        )
    pairs = neural_files(name)
    existing = [dest for _, dest in pairs if (repo_root / dest).exists()]
    if existing:
        raise ScaffoldError(
            f"project {name!r} already has neural files: {', '.join(existing)}; nothing written"
        )
    readme = project_dir / "README.md"
    title, purpose = _describe(readme) if readme.is_file() else (name.replace("-", " ").capitalize(), "")
    clean_title = " ".join(title.split()) or name.replace("-", " ").capitalize()
    clean_purpose = " ".join(purpose.split()) or f"Structured knowledge graph for {clean_title}."
    clean_risk = _project_risk(repo_root, name) or DEFAULT_RISK
    values = {
        "name": name,
        "title": clean_title,
        "purpose": clean_purpose,
        "risk": clean_risk,
        "date": today or date.today().isoformat(),
        "scope": f"project:{name}",
    }
    json_values = {k: _json_escape(v) for k, v in values.items()}
    py_values = {k: v.replace('"""', "'''") for k, v in values.items()}
    templates = repo_root / NEURAL_TEMPLATE_DIR
    rendered: list[tuple[Path, str]] = []
    for tpl, dest in pairs:
        tpl_path = templates / tpl
        if not tpl_path.exists():
            raise ScaffoldError(f"missing neural template {tpl_path.relative_to(repo_root)}")
        raw = tpl_path.read_text(encoding="utf-8")
        chosen = json_values if dest.endswith(".json") else (py_values if dest.endswith(".py") else values)
        rendered.append((repo_root / dest, _render(raw, chosen)))
    created: list[str] = []
    for path, text in rendered:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        created.append(path.relative_to(repo_root).as_posix())
    return {
        "project": name,
        "target": name,
        "created": created,
    }


def pointer_description(name: str, title: str, purpose: str) -> str:
    """The line Antigravity shows its model in every prompt, so it says what the project is.

    Returned in double quotes with JSON's escapes, which YAML reads the same way.
    """
    about = title if not purpose or purpose.startswith("TBD") else f"{title}: {purpose.rstrip('.')}"
    text = (
        f"Read before any work in projects/{name}/ ({about}), even only reading it or answering "
        "questions about it: that project's own rules."
    )
    return json.dumps(" ".join(text.split()), ensure_ascii=False)


def missing_pointers(repo_root: Path) -> list[str]:
    """Projects that have an ``AGENTS.md`` of their own and no pointer to it."""
    return sorted(
        rules.parent.name
        for rules in (repo_root / "projects").glob("*/AGENTS.md")
        if not os.path.lexists(repo_root / _POINTER[1].format(name=rules.parent.name))
    )


def write_pointers(repo_root: Path) -> list[str]:
    """Write every missing pointer; existing ones are left as they are."""
    created = []
    template = repo_root / TEMPLATE_DIR / _POINTER[0]
    for name in missing_pointers(repo_root):
        readme = repo_root / "projects" / name / "README.md"
        title, purpose = _describe(readme) if readme.exists() else (name, "")
        values = {"name": name, "pointer": pointer_description(name, title, purpose)}
        dest = _POINTER[1].format(name=name)
        path = repo_root / dest
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_render(template.read_text(encoding="utf-8"), values), encoding="utf-8", newline="\n")
        created.append(dest)
    return created


def entry_point(kind: str, name: str) -> str:
    """The knowledge file an agent loads first for this area (repo-relative)."""
    if kind == "program":
        return f"knowledge/programs/{name}/SKILL.md"
    if kind == "project":
        return f"knowledge/projects/{name}/README.md"
    return f"knowledge/domains/{name}.md"


def add_area(
    kind: str,
    name: str,
    *,
    repo_root: Path,
    title: str | None = None,
    purpose: str | None = None,
    risk: str | None = None,
    local_rules: bool = False,
    details: dict[str, str] | None = None,
    today: str | None = None,
    refresh: bool = True,
) -> dict[str, Any]:
    """Create the skeleton files for one area; refuse if any already exists.

    ``details`` (projects) may carry ``done``, ``who`` and ``cadence``: what done
    looks like, who the work is for, and its deadline or rhythm. Missing ones
    stay ``TBD`` in the project README.
    """
    validate_name(name)
    pairs = area_files(kind, name, local_rules=local_rules)
    existing = [dest for _, dest in pairs if (repo_root / dest).exists()]
    if existing:
        raise ScaffoldError(
            f"{kind} {name!r} already has files: {', '.join(existing)}; nothing written"
        )
    clean_title = (title or "").strip() or name.replace("-", " ").capitalize()
    clean_purpose = (purpose or "").strip() or "TBD: one sentence on what this is for."
    details = details or {}
    values = {
        "name": name,
        "title": clean_title,
        "purpose": clean_purpose,
        "risk": (risk or "").strip() or DEFAULT_RISK,
        "date": today or date.today().isoformat(),
        "scope": f"{kind}:{name}",
        "kind": kind,
        "pointer": pointer_description(name, clean_title, clean_purpose),
    }
    for field in DETAIL_FIELDS:
        values[field] = " ".join(str(details.get(field) or "").split()) or "TBD"
    templates = repo_root / TEMPLATE_DIR
    rendered: list[tuple[Path, str]] = []
    for tpl, dest in pairs:
        tpl_path = templates / tpl
        if not tpl_path.exists():
            raise ScaffoldError(f"missing template {tpl_path.relative_to(repo_root)}")
        rendered.append((repo_root / dest, _render(tpl_path.read_text(encoding="utf-8"), values)))
    created: list[str] = []
    for path, text in rendered:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        created.append(path.relative_to(repo_root).as_posix())
    result: dict[str, Any] = {
        "kind": kind,
        "name": name,
        "scope": values["scope"],
        "entry_point": entry_point(kind, name),
        "created": created,
    }
    if refresh:
        result["index_changed"] = refresh_index(repo_root)
    return result


# --- reading areas back ---------------------------------------------------------


def _first_line(text: str, prefix: str) -> str | None:
    for line in text.splitlines():
        if line.startswith(prefix):
            value = line[len(prefix):].strip()
            if value:
                return value
    return None


# `[ \t]*`, not `\s*`: an empty Risk class line must not borrow the next line.
_RISK_RE = re.compile(r"^\*\*Risk class:\*\*[ \t]*(.+)$", re.MULTILINE)


def _describe(entry: Path) -> tuple[str, str]:
    """(title, purpose) from an entry file's first ``# `` and ``> `` lines."""
    try:
        text = entry.read_text(encoding="utf-8")
    except OSError:
        return entry.stem, ""
    return _first_line(text, "# ") or entry.stem, _first_line(text, "> ") or ""


def _project_risk(repo_root: Path, name: str) -> str:
    readme = repo_root / "projects" / name / "README.md"
    if not readme.exists():
        return ""
    match = _RISK_RE.search(readme.read_text(encoding="utf-8"))
    return match.group(1).strip() if match else ""


def _absorbed_counts(repo_root: Path) -> dict[str, int]:
    """Absorbed-and-changed count per knowledge destination path."""
    counts: dict[str, int] = {}
    log = repo_root / "system" / "absorb" / "log.jsonl"
    if not log.exists():
        return counts
    for line in log.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        dest = record.get("destination")
        if record.get("changed") is True and isinstance(dest, str):
            counts[dest] = counts.get(dest, 0) + 1
    return counts


def list_areas(repo_root: Path) -> list[dict[str, Any]]:
    knowledge = repo_root / "knowledge"
    counts = _absorbed_counts(repo_root)
    areas: list[dict[str, Any]] = []

    def lessons_under(prefix: str, exact: bool = False) -> int:
        if exact:
            return counts.get(prefix, 0)
        return sum(n for dest, n in counts.items() if dest.startswith(prefix + "/"))

    for kind, folder in (("program", "programs"), ("project", "projects")):
        base = knowledge / folder
        if not base.exists():
            continue
        for child in sorted(p for p in base.iterdir() if p.is_dir()):
            entry = repo_root / entry_point(kind, child.name)
            title, purpose = _describe(entry) if entry.exists() else (child.name, "")
            area = {
                "kind": kind,
                "name": child.name,
                "title": title,
                "purpose": purpose,
                "entry_point": entry_point(kind, child.name),
                "lessons": lessons_under(f"knowledge/{folder}/{child.name}"),
            }
            if kind == "project":
                area["risk"] = _project_risk(repo_root, child.name)
            areas.append(area)
    domains = knowledge / "domains"
    if domains.exists():
        for entry in sorted(domains.glob("*.md")):
            if entry.name.lower() == "readme.md":
                continue
            title, purpose = _describe(entry)
            areas.append(
                {
                    "kind": "domain",
                    "name": entry.stem,
                    "title": title,
                    "purpose": purpose,
                    "entry_point": f"knowledge/domains/{entry.name}",
                    "lessons": lessons_under(f"knowledge/domains/{entry.name}", exact=True),
                }
            )
    return areas


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").strip()


def render_index_block(areas: list[dict[str, Any]]) -> str:
    lines = [INDEX_BEGIN, ""]
    sections = (
        ("program", "Programs", "Program", ["What it is", "Entry point", "Lessons absorbed"]),
        ("project", "Projects", "Project", ["What it is", "Risk class", "Entry point", "Lessons absorbed"]),
        ("domain", "Domains", "Domain", ["What it is", "Entry point", "Lessons absorbed"]),
    )
    for kind, heading, label, columns in sections:
        lines += [f"## {heading}", ""]
        rows = [a for a in areas if a["kind"] == kind]
        if not rows:
            lines += [
                f"_None yet. Add one with `python system/scaffold.py add {kind} <name>`._",
                "",
            ]
            continue
        lines.append("| " + " | ".join([label] + columns) + " |")
        lines.append("|" + "---|" * (len(columns) + 1))
        for area in rows:
            what = area["purpose"] or area["title"]
            if area["purpose"] and area["title"] and area["title"] != area["name"]:
                what = f"{area['title']}: {area['purpose']}"
            # Entry points are shown relative to knowledge/, where this file lives.
            entry = area["entry_point"].removeprefix("knowledge/")
            cells = [f"`{area['name']}`", _cell(what)]
            if kind == "project":
                cells.append(_cell(area.get("risk") or "not named yet"))
            cells += [f"`{entry}`", str(area["lessons"])]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    lines.append(INDEX_END)
    return "\n".join(lines)


def refresh_index(repo_root: Path) -> bool:
    """Rewrite the generated block of ``knowledge/index.md``; True if it changed.

    Text outside the markers is kept as written. A missing file is created; a
    file without the markers gets the block appended.
    """
    index = repo_root / "knowledge" / "index.md"
    block = render_index_block(list_areas(repo_root))
    if index.exists():
        current = index.read_text(encoding="utf-8")
    else:
        current = "# Knowledge index\n\nThe map agents load at the start of every session.\n"
    start = current.find(INDEX_BEGIN)
    end = current.find(INDEX_END)
    if start != -1 and end != -1 and end > start:
        new = current[:start] + block + current[end + len(INDEX_END):]
    else:
        new = current.rstrip() + "\n\n" + block + "\n"
    if new == current:
        return False
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(new, encoding="utf-8", newline="\n")
    return True


# --- CLI --------------------------------------------------------------------------


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scaffold workbench areas and refresh the knowledge index."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="Create a new program, project or domain.")
    add.add_argument("kind", choices=KINDS)
    add.add_argument("name", help="Lowercase slug, e.g. customer-onboarding.")
    add.add_argument("--title", help="Human title, e.g. 'Customer onboarding'.")
    add.add_argument("--purpose", help="One sentence: what this area is for.")
    add.add_argument(
        "--risk",
        help="Projects: risk class(es) from docs/operating-doctrine.md, e.g. 'confidential'.",
    )
    add.add_argument(
        "--local-rules",
        action="store_true",
        help="Projects: also create projects/<name>/AGENTS.md and CLAUDE.md for local agent rules, "
        "and Antigravity's pointer to them.",
    )
    add.add_argument("--done", help="Projects: what done (or good) looks like.")
    add.add_argument("--who", help="Projects: who the work is for.")
    add.add_argument("--cadence", help="Projects: the deadline or rhythm, e.g. 'every Friday by 3 pm'.")
    sub.add_parser("index", help="Refresh the generated tables in knowledge/index.md.")
    sub.add_parser("list", help="Print every area as JSON.")
    sub.add_parser("pointers", help="Write the missing .agents/rules/ pointers to projects' own rules.")
    neu = sub.add_parser("neural", help="Add a neural knowledge-graph plan, briefs, compiler frame, and 2D/3D map to a project.")
    neu.add_argument("name", help="Existing project slug under projects/, e.g. customer-onboarding.")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    repo_root: Path | None = None,
    stdout: Any = sys.stdout,
    stderr: Any = sys.stderr,
) -> int:
    args = make_parser().parse_args(argv)
    root = repo_root or repo_root_from_file()
    try:
        if args.command == "add":
            result = add_area(
                args.kind,
                args.name,
                repo_root=root,
                title=args.title,
                purpose=args.purpose,
                risk=args.risk,
                local_rules=args.local_rules,
                details={"done": args.done, "who": args.who, "cadence": args.cadence},
            )
            print(json.dumps(result, indent=2), file=stdout)
        elif args.command == "index":
            changed = refresh_index(root)
            print(json.dumps({"index_changed": changed}, indent=2), file=stdout)
        elif args.command == "pointers":
            print(json.dumps({"created": write_pointers(root)}, indent=2), file=stdout)
        elif args.command == "neural":
            print(json.dumps(add_neural(args.name, repo_root=root), indent=2), file=stdout)
        else:
            print(json.dumps(list_areas(root), indent=2), file=stdout)
    except (ScaffoldError, OSError) as exc:
        print(f"scaffold.py: {exc}", file=stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

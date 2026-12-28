"""The lessons under ``knowledge/``, read from the Markdown as it stands.

Every section of a knowledge file is one lesson. Its id comes from its scope and its own
words, so it stays stable across checkouts and changes when the words do. A ``failures.md``
is append-only, so what came of an entry stands in a dated note further down with
``**About:**`` and the entry's id: a note is not a separate lesson, and the entry takes its
standing. Nothing is written here: the curator and absorber (``system/loop.py``) remain the
only path into ``knowledge/``.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

ID_LENGTH = 12  # hex digits kept of an id
SHOWN = 8  # hex digits printed; any unambiguous prefix (>=4) finds a lesson
FAILED = "failed"

_HEADING = re.compile(r"^(#{2,4})\s+(.*\S)\s*$")
_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_FIELD = re.compile(r"^(?:- )?\*\*([A-Z][A-Za-z ]{2,24})(?::\*\*|\*\*\s*[:—–])\s*(.*)$")
_STANDING = {"Confidence", "Outcome", "Source", "Status", "Type"}
_DATE = re.compile(r"^(20\d\d-\d\d-\d\d)\s*[—–-]+\s*")
_CHECKED = re.compile(r"`?validated[- ](once|twice|repeatedly)\b", re.IGNORECASE)
_ABOUT = re.compile(rf"[0-9a-f]{{{ID_LENGTH}}}\b")
_TAUGHT = re.compile(r'\bfrom (?:[\w.-]+ )?commit "(.+?)"(?=\. |\.$|$)')
_PR_LINK = re.compile(r"\[#(\d+)\]\(https?://[^/]+/[\w.-]+/([\w.-]+)/pull/\d+")
_PR_THERE = re.compile(r"(?:^|\()(?:[\w.-]+/)?([A-Za-z]\w*(?:-[\w.-]+)+|[a-z]+[A-Z]\w*) (?:PRs? )?#(\d+)")
_PR_HERE = re.compile(r"\bPRs? #(\d+)")
_COMMIT_REF = re.compile(r"\bcommit\s+`?([0-9a-f]{7,40})`?\b", re.IGNORECASE)


def sibling_names(repo_root: Path) -> tuple[str, ...]:
    """Repository names listed in ``system/reflect/sibling_repos.json``, if any."""
    reg = repo_root / "system" / "reflect" / "sibling_repos.json"
    if not reg.is_file():
        return ()
    try:
        data = json.loads(reg.read_text(encoding="utf-8"))
        repos = data.get("repos") if isinstance(data, dict) else None
        if not isinstance(repos, list):
            return ()
        return tuple(
            str(entry["name"]).strip()
            for entry in repos
            if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].strip()
        )
    except (OSError, ValueError):
        return ()


def hub_name(repo_root: Path) -> str:
    return repo_root.resolve().name or "workbench"


def _cites_regex(repos: Iterable[str]) -> re.Pattern[str]:
    names = [name for name in dict.fromkeys(repos) if name]
    prefix = rf"(?:(?<![\w-])({'|'.join(map(re.escape, names))}) ?(?:PRs? )?)?" if names else r"()?"
    return re.compile(prefix + r"#(\d+)\b(?:\]\(https?://[^/]+/[\w.-]+/([\w.-]+)/pull/)?")


@dataclass(frozen=True)
class Lesson:
    id: str
    scope: str  # program:<name>, project:<name>, or domain:<name>
    kind: str  # failure, api-reference, or pattern
    title: str
    text: str  # what it says, in its own words
    path: str
    line: int
    body: str = field(repr=False)
    pr: str | None = None  # "#123" here, or "<sibling>#12"
    filed: str | None = None
    checked: str | None = None  # "validated-once", "-twice", "-repeatedly", or "failed"
    taught_by: str = ""
    notes: str = field(default="", repr=False)
    hub: str = field(default="workbench", repr=False)
    siblings: tuple[str, ...] = field(default=(), repr=False)

    @property
    def searched(self) -> str:
        """What word search reads: the lesson text plus its area slug."""
        return f"{self.text} {self.scope.split(':', 1)[1].replace('-', ' ')}"

    def names(self, ref: str) -> bool:
        """Whether this entry already cites ``ref`` (a PR like ``#12`` / ``repo#12`` or a commit prefix)."""
        text = f"{self.title} {self.body} {self.notes}"
        if "#" in ref:
            own = (self.pr or "").split("#")[0]
            cited = _cites_regex((self.hub, *self.siblings)).findall(text)
            target = _identity(*ref.split("#", 1), hub=self.hub)
            return target in {
                _identity(linked or named or own, number, hub=self.hub)
                for named, number, linked in cited
            }
        short = ref.strip().lower()
        if len(short) >= 7:
            for found in _COMMIT_REF.findall(text):
                low = found.lower()
                if low.startswith(short) or short.startswith(low):
                    return True
        return False


def _identity(repo: str, number: str, *, hub: str) -> tuple[str, str]:
    return ("" if repo.casefold() in ("", hub.casefold()) else repo.casefold()), number


def scope_of(path: str) -> str | None:
    """The scope a knowledge file holds, or None for an index/README/meta file."""
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != "knowledge" or parts[-1].lower() == "readme.md":
        return None
    if parts[1] == "meta":
        return None
    if parts[1] == "domains":
        return "domain:" + (parts[2].removesuffix(".md") if len(parts) == 3 else parts[2])
    if parts[1] in ("programs", "projects") and len(parts) > 3:
        return f"{parts[1][:-1]}:{parts[2]}"
    return None


def lesson_id(scope: str, text: str) -> str:
    words = " ".join(text.split()).lower()
    return hashlib.sha256(f"{scope}|{words}".encode("utf-8")).hexdigest()[:ID_LENGTH]


def _sections(text: str):
    """Each heading of level 2 to 4: line number, heading text, and (line, is_code) list."""
    current, fenced = None, False
    for number, line in enumerate(text.splitlines(), 1):
        fence = _FENCE.match(line)
        match = None if fenced or fence else _HEADING.match(line)
        if match:
            if current:
                yield current
            current = (number, match.group(2), [])
        elif current:
            current[2].append((line, fenced or bool(fence)))
        if fence:
            fenced = not fenced
    if current:
        yield current


def _read(lines: list[tuple[str, bool]]) -> tuple[dict[str, str], str]:
    """Extract ``**Field:** value`` metadata and body text apart from standing fields."""
    fields: dict[str, list[str]] = {}
    says, name, prose = [], None, False
    for line, code in lines:
        match = None if code else _FIELD.match(line)
        if match:
            name = match.group(1)
            fields.setdefault(name, []).append(match.group(2))
        elif not code and not line.strip() and name in _STANDING:
            name = None
        elif name:
            fields[name].append(line)
        if name not in _STANDING:
            says.append(line)
        prose = prose or not (code or line.strip() in ("", "---"))
    joined = {k: " ".join(" ".join(v).split()) for k, v in fields.items()}
    text = " ".join(" ".join(says).split())
    if not prose:
        return joined, ""
    if "YYYY-MM-DD" in text or ("<" in text and ">" in text and "TBD" in text):
        return joined, ""
    return joined, text


def _standing(fields: dict[str, str]) -> str | None:
    confidence = fields.get("Confidence", "")
    if confidence.startswith(f"{FAILED}."):
        return FAILED
    checked = _CHECKED.match(confidence) or _CHECKED.match(fields.get("Outcome", ""))
    return f"validated-{checked.group(1).lower()}" if checked else None


def _pull_request(source: str, heading: str, *, hub: str) -> str | None:
    for text in (source, heading):
        link, there = _PR_LINK.search(text), _PR_THERE.search(text)
        if link or there:
            repo, number = (link.group(2), link.group(1)) if link else there.groups()
            return f"#{number}" if repo.casefold() == hub.casefold() else f"{repo}#{number}"
    here = _PR_HERE.search(source) or _PR_HERE.search(heading)
    return f"#{here.group(1)}" if here else None


def _spelled(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip()).strip(".-_").lower()


def filed_days(repo_root: Path) -> dict[str, dict[str, list[str]]]:
    """Map knowledge file -> envelope slug prefix -> absorbed date(s) from absorb/log.jsonl."""
    days: dict[str, dict[str, list[str]]] = {}
    log_file = repo_root / "system" / "absorb" / "log.jsonl"
    if not log_file.is_file():
        return days
    for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
            start = record["moved_to"].rsplit("/", 1)[-1].split("_", 1)[1].rsplit("_", 1)[0]
            day, destination = str(record["absorbed_at"])[:10], record["destination"]
        except (ValueError, KeyError, IndexError, AttributeError, TypeError):
            continue
        if record.get("changed") is not False:
            days.setdefault(destination, {}).setdefault(start.removeprefix("gitlesson-"), []).append(day)
    return days


def _filed(spelled: str, starts: dict[str, list[str]]) -> str | None:
    for length in sorted({len(start) for start in starts}, reverse=True):
        if length >= 12 and spelled[:length] in starts:
            dates = starts[spelled[:length]]
            return dates.pop(0) if len(dates) > 1 else dates[0]
    return None


def read_file(
    path: str,
    text: str,
    days: dict[str, dict[str, list[str]]],
    *,
    hub: str = "workbench",
    siblings: tuple[str, ...] = (),
) -> list[Lesson]:
    scope = scope_of(path)
    if scope is None:
        return []
    name = path.rsplit("/", 1)[-1]
    kind = "failure" if name.startswith("failures") else "api-reference" if name.startswith("api-ref") else "pattern"
    found: list[Lesson] = []
    notes: list[tuple[str, dict[str, str], str]] = []
    for line, heading, under in _sections(text):
        fields, says = _read(under)
        body = "\n".join(part for part, _ in under).strip()
        about = _ABOUT.match(fields.get("About", ""))
        if about:
            notes.append((about.group(), fields, f"{heading}\n\n{body}"))
            continue
        dated = _DATE.match(heading)
        title = _DATE.sub("", heading)
        if "<" in heading and ">" in heading:
            continue  # template placeholder heading
        words = fields.get("Lesson") or (f"{title}. {says}" if says else "")
        if not words:
            continue
        taught = _TAUGHT.search(" ".join(body.split("**Lesson", 1)[0].split()))
        filed = _filed(_spelled(words), days.get(path, {}))
        found.append(
            Lesson(
                id=lesson_id(scope, words),
                scope=scope,
                kind=kind,
                title=title,
                text=words,
                path=path,
                line=line,
                body=body,
                pr=_pull_request(fields.get("Source", ""), heading, hub=hub),
                filed=dated.group(1) if dated else filed,
                checked=_standing(fields),
                taught_by=re.sub(r"\s*\(#\d+\)$", "", taught.group(1)) if taught else "",
                hub=hub,
                siblings=siblings,
            )
        )
    for about, fields, note in notes:
        for n, lesson in enumerate(found):
            if lesson.id == about:
                checked = _standing(fields) if "Confidence" in fields else lesson.checked
                found[n] = replace(lesson, checked=checked, notes=f"{lesson.notes}\n\n{note}".strip())
    return found


def load(repo_root: Path) -> list[Lesson]:
    """Every lesson under ``knowledge/``, in file order. Exact duplicates in one scope count once."""
    knowledge = repo_root / "knowledge"
    if not knowledge.is_dir():
        return []
    days, seen, lessons = filed_days(repo_root), set(), []
    hub = hub_name(repo_root)
    siblings = sibling_names(repo_root)
    for file in sorted(knowledge.rglob("*.md")):
        path = file.relative_to(repo_root).as_posix()
        for lesson in read_file(
            path,
            file.read_text(encoding="utf-8", errors="replace"),
            days,
            hub=hub,
            siblings=siblings,
        ):
            if lesson.id not in seen:
                seen.add(lesson.id)
                lessons.append(lesson)
    return lessons

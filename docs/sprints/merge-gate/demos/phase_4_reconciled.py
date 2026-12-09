#!/usr/bin/env python
"""
Demo: every row of the vault plan's section 1 is reconciled in the report.

Reads the base-format-15 vault plan through the note CLI, extracts every row of
section 1's tables (markdown table rows, and the bulleted lists that serve as
tables under its bold group headings), and asserts each appears in
`docs/sprints/section1-reconciliation.md` in exactly one verdict row whose
verdict is exactly one of `confirmed`, `changed` or `missing`. A `changed` row
must cite, in its last cell, at least one backticked path that exists in the
tree and at least one backticked commit that resolves. A verdict row that names
no section 1 row is stale and fails too. Prints the counts per verdict.

Row matching normalizes markdown (backticks, emphasis, escapes, whitespace,
case, trailing punctuation) but is otherwise exact: a reworded or deleted row
fails.

Usage: uv run python docs/sprints/merge-gate/demos/phase_4_reconciled.py [REPORT]
(REPORT defaults to the committed report; pass a scratch copy to test it.)

Sprint: merge-gate
Phase: 4
"""

from __future__ import annotations

import re
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_REPORT = REPO_ROOT / "docs" / "sprints" / "section1-reconciliation.md"
NOTE_CLI = Path.home() / ".claude" / "skills" / "note" / "cli.py"
PLAN_SLUG = "forge-base-format-15-from-four-kinds-to-declared-record-types"
SECTION_HEADING = "## 1. "
VERDICTS = ("confirmed", "changed", "missing")

_SEPARATOR_ROW = re.compile(r"^\|\s*:?-{3,}")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_BOLD_LEAD = re.compile(r"^\*\*(.+?)\*\*")
_BACKTICKED = re.compile(r"`([^`]+)`")
_PATH_TOKEN = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)+$")
_COMMIT_TOKEN = re.compile(r"^[0-9a-f]{7,40}$")


def vault_plan_path() -> Path:
    """The vault plan's path, as the note CLI resolves it (read, never written)."""
    out = subprocess.run(
        ["python3", str(NOTE_CLI), "path", PLAN_SLUG],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(out.stdout.strip())


def section_one_lines(plan_text: str) -> list[str]:
    """The lines of section 1, from its heading to the next `## ` heading."""
    lines = plan_text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(SECTION_HEADING))
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return lines[start + 1 : end]


def table_cells(line: str) -> list[str]:
    """A markdown table row's cells, stripped, with the outer pipes dropped."""
    return [cell.strip() for cell in _CELL_SPLIT.split(line.strip())[1:-1]]


def bullet_key(text: str) -> str:
    """A bullet row's key: its bold lead, else its text before `: ` (or `. `)."""
    bold = _BOLD_LEAD.match(text)
    if bold:
        return bold.group(1)
    for stop in (": ", ". "):
        if stop in text:
            return text.split(stop, 1)[0]
    return text


def plan_row_keys(section: list[str]) -> list[str]:
    """Every row of section 1's tables: table body rows' first cell, and bullet keys.

    Checklist items (`- [x]`) are the plan's own progress marks, not rows.
    """
    keys: list[str] = []
    for i, line in enumerate(section):
        stripped = line.strip()
        if stripped.startswith("|"):
            is_header = i + 1 < len(section) and _SEPARATOR_ROW.match(
                section[i + 1].strip()
            )
            if not is_header and not _SEPARATOR_ROW.match(stripped):
                keys.append(table_cells(stripped)[0])
        elif stripped.startswith("- ") and not stripped.startswith("- ["):
            keys.append(bullet_key(stripped[2:]))
    return keys


def normalize(text: str) -> str:
    """Markdown-insensitive, case-insensitive comparison form of a row key."""
    text = unicodedata.normalize("NFKC", text).replace("’", "'")
    text = re.sub(r"[`*\\]", "", text)
    return " ".join(text.split()).lower().rstrip(".:;, ")


def report_verdict_rows(report_text: str) -> list[list[str]]:
    """Every report table row whose second cell is a verdict word."""
    rows: list[list[str]] = []
    for line in report_text.splitlines():
        if line.strip().startswith("|"):
            cells = table_cells(line)
            if len(cells) >= 2 and normalize(cells[1]) in VERDICTS:
                rows.append(cells)
    return rows


def commit_resolves(token: str) -> bool:
    """Whether `token` names a commit in this repository."""
    probe = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"{token}^{{commit}}"],
        capture_output=True,
    )
    return probe.returncode == 0


def citation_problems(key: str, where_cell: str) -> list[str]:
    """What a `changed` row's citation cell lacks: an existing path and a commit."""
    tokens = _BACKTICKED.findall(where_cell)
    paths = [t for t in tokens if _PATH_TOKEN.match(t)]
    commits = [t for t in tokens if _COMMIT_TOKEN.match(t)]
    problems = [
        f"changed row {key!r}: cited path {p!r} does not exist"
        for p in paths
        if not (REPO_ROOT / p).exists()
    ]
    problems += [
        f"changed row {key!r}: cited commit {c!r} does not resolve"
        for c in commits
        if not commit_resolves(c)
    ]
    if not paths:
        problems.append(f"changed row {key!r}: cites no path")
    if not commits:
        problems.append(f"changed row {key!r}: cites no commit")
    return problems


def reconcile(
    plan_keys: list[str], verdict_rows: list[list[str]]
) -> tuple[Counter[str], list[str]]:
    """Count verdicts per plan row and list every problem found."""
    by_key: dict[str, list[list[str]]] = {}
    for cells in verdict_rows:
        by_key.setdefault(normalize(cells[0]), []).append(cells)
    plan_norm = {normalize(k): k for k in plan_keys}
    problems = [
        f"report verdict row names no section 1 row: {cells[0]!r}"
        for cells in verdict_rows
        if normalize(cells[0]) not in plan_norm
    ]
    counts: Counter[str] = Counter()
    for norm, key in plan_norm.items():
        matches = by_key.get(norm, [])
        if len(matches) != 1:
            problems.append(
                f"section 1 row in {len(matches)} report verdict rows (need 1): {key!r}"
            )
            continue
        verdict = normalize(matches[0][1])
        counts[verdict] += 1
        if verdict == "changed":
            problems += citation_problems(key, matches[0][-1])
    if len(plan_norm) != len(plan_keys):
        problems.append(
            "section 1 has two rows with one key; the match would be ambiguous"
        )
    return counts, problems


def main() -> int:
    report = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_REPORT
    plan_path = vault_plan_path()
    plan_keys = plan_row_keys(section_one_lines(plan_path.read_text(encoding="utf-8")))
    counts, problems = reconcile(
        plan_keys, report_verdict_rows(report.read_text(encoding="utf-8"))
    )
    print(f"plan: {plan_path}")
    print(f"report: {report}")
    print(f"section 1 rows: {len(plan_keys)}")
    for verdict in VERDICTS:
        print(f"  {verdict}: {counts[verdict]}")
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    print(
        f"SUCCESS: all {len(plan_keys)} section 1 rows carry exactly one verdict;"
        " every changed row cites a path and a commit that exist"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

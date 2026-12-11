#!/usr/bin/env python3
"""README SQL check — DATA-ONLY (duckdb + stdlib only).

Runs every fenced ```sql block of a README on an exported DuckDB dataset, and
checks the README's prose names. A block whose first non-blank line is exactly
`-- expect: no rows` states an invariant as a query that returns nothing; any
row it returns is a finding. Every backticked `table.column` token of the
prose (outside fences) whose table is in the dataset must name one of its
columns; a token whose table is not in the dataset is not checked, since prose
may name sidecar columns.

Each block runs on a fresh cursor of a read-only connection, its time zone set
to UTC on the cursor (a cursor does not inherit its connection's zone), so a
TIMESTAMPTZ renders the same whatever the process zone.

This script imports ONLY `duckdb`, Python stdlib and its stdlib-only sibling
`qa_sql`. It must never import `fabulexa_forge` — it checks exporter
*output*, so trusting the exporter's own code would make the check circular.

Usage:
    readme_sql.py --dataset X.duckdb --readme FILE.md [--readme FILE.md ...]

Exit codes:
    0  every README is clean
    1  any finding exists
    2  a usage error
    3  the dataset or a README cannot be read -- NOT a data defect
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import duckdb

#: Exit code for "could not read the input" (the QA gates' ungated code).
UNREADABLE_EXIT = 3

#: The first line that makes a block an expectation.
EXPECT_NO_ROWS = "-- expect: no rows"

_FENCE_OPEN = re.compile(r"^\s*(`{3,})(.*)$")
_PROSE_TOKEN = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)`")


@dataclass(frozen=True)
class SqlBlock:
    """One fenced ```sql block of a README: its 1-based ordinal, the README line its
    fence opens on, its text, and whether its first non-blank line is exactly
    `-- expect: no rows`."""

    ordinal: int
    line: int
    text: str
    expect_no_rows: bool


@dataclass(frozen=True)
class ReadmeFinding:
    """One failure: the README path, the line, and a one-line cause (`error: <duckdb
    message>`, `expected no rows, got <n>: <first row>`, or `unknown column <t>.<c>`).
    """

    readme: Path
    line: int
    cause: str


@dataclass(frozen=True)
class _Fence:
    """One fenced block: its info string, opening line (1-based) and body text."""

    info: str
    line: int
    text: str


@dataclass(frozen=True)
class ReadmeReport:
    """One README's check: its findings in README order, and what was checked."""

    findings: tuple[ReadmeFinding, ...]
    blocks: int
    expectations: int
    tokens_checked: int


def _split_fences(markdown: str) -> tuple[list[_Fence], list[tuple[int, str]]]:
    """The README's fenced blocks and its prose lines (1-based line, text).

    A fence opens on a line of three or more backticks and closes on a line of
    at least as many backticks and nothing else; an unclosed fence runs to the
    end of the document.
    """
    fences: list[_Fence] = []
    prose: list[tuple[int, str]] = []
    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        opening = _FENCE_OPEN.match(lines[index])
        if opening is None:
            prose.append((index + 1, lines[index]))
            index += 1
            continue
        ticks, info = opening.group(1), opening.group(2).strip()
        opened_on = index + 1  # the opening line, 1-based; the body's first, 0-based
        close = opened_on
        while close < len(lines) and not _closes(lines[close], ticks):
            close += 1
        fences.append(_Fence(info, opened_on, "\n".join(lines[opened_on:close])))
        index = close + 1
    return fences, prose


def _closes(line: str, ticks: str) -> bool:
    """Whether `line` closes a fence opened by `ticks`."""
    stripped = line.strip()
    return len(stripped) >= len(ticks) and set(stripped) == {"`"}


def _first_non_blank(text: str) -> str | None:
    """The first non-blank line of `text`, stripped; None when all are blank."""
    return next((line.strip() for line in text.splitlines() if line.strip()), None)


def extract_sql_blocks(markdown: str) -> list[SqlBlock]:
    """
    Every fenced block whose info string is exactly `sql`, in document order. Other
    fences (```yaml, ```bash, a bare ```) are ignored.

    Args:
        markdown: The README's text.

    Returns:
        The blocks; [] when there are none.
    """
    fences, _ = _split_fences(markdown)
    sql = [fence for fence in fences if fence.info == "sql"]
    return [
        SqlBlock(
            ordinal=ordinal,
            line=fence.line,
            text=fence.text,
            expect_no_rows=_first_non_blank(fence.text) == EXPECT_NO_ROWS,
        )
        for ordinal, fence in enumerate(sql, start=1)
    ]


def dataset_columns(con: duckdb.DuckDBPyConnection) -> dict[str, frozenset[str]]:
    """table -> its column names, over the dataset's `main` schema."""
    rows = con.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = 'main'"
    ).fetchall()
    columns: dict[str, set[str]] = {}
    for table, column in rows:
        columns.setdefault(table, set()).add(column)
    return {table: frozenset(names) for table, names in columns.items()}


def _one_line(message: str) -> str:
    """A possibly multi-line message on one line."""
    return " ".join(message.split())


def run_block(con: duckdb.DuckDBPyConnection, block: SqlBlock) -> str | None:
    """Run one block on a fresh UTC cursor; its finding's cause, or None."""
    cursor = con.cursor()
    try:
        cursor.execute("SET TimeZone = 'UTC'")
        rows = cursor.execute(block.text).fetchall()
    except duckdb.Error as exc:
        return f"error: {_one_line(str(exc))}"
    finally:
        cursor.close()
    if block.expect_no_rows and rows:
        return f"expected no rows, got {len(rows)}: {rows[0]}"
    return None


def check_prose_tokens(
    prose: list[tuple[int, str]], columns: dict[str, frozenset[str]]
) -> tuple[list[tuple[int, str]], int]:
    """The (line, cause) of every prose token naming an unknown column of a
    dataset table, and the number of tokens checked (those naming a table)."""
    causes: list[tuple[int, str]] = []
    checked = 0
    for line, text in prose:
        for table, column in _PROSE_TOKEN.findall(text):
            if table not in columns:
                continue
            checked += 1
            if column not in columns[table]:
                causes.append((line, f"unknown column {table}.{column}"))
    return causes, checked


def check_readme_on(con: duckdb.DuckDBPyConnection, readme: Path) -> ReadmeReport:
    """One README checked on an open dataset connection.

    Raises:
        OSError: The README cannot be read.
    """
    markdown = readme.read_text(encoding="utf-8")
    blocks = extract_sql_blocks(markdown)
    found = [(block.line, run_block(con, block)) for block in blocks]
    causes = [(line, cause) for line, cause in found if cause is not None]
    token_causes, checked = check_prose_tokens(
        _split_fences(markdown)[1], dataset_columns(con)
    )
    findings = sorted(causes + token_causes, key=lambda cause: cause[0])
    return ReadmeReport(
        findings=tuple(ReadmeFinding(readme, line, cause) for line, cause in findings),
        blocks=len(blocks),
        expectations=sum(block.expect_no_rows for block in blocks),
        tokens_checked=checked,
    )


def check_readme(dataset: Path, readme: Path) -> list[ReadmeFinding]:
    """
    Run every SQL block of `readme` on `dataset`, opened read-only, one fresh cursor per
    block with its time zone set to UTC on the cursor. A block that raises is a finding;
    a `-- expect: no rows` block that returns any row is a finding. Then every
    backticked `a.b` token of the README's prose (outside fences) whose `a` names a
    table of the dataset must name a column of that table; a token whose `a` is not a
    table of the dataset is not checked (prose may name sidecar columns).

    Args:
        dataset: An exported DuckDB file.
        readme: A Markdown file (a world README, an overlay, or the companion README an
            export wrote).

    Returns:
        The findings in README order; [] when the README is clean.

    Raises:
        duckdb.Error: The dataset cannot be opened read-only.
        OSError: The README cannot be read.
    """
    with duckdb.connect(str(dataset), read_only=True) as con:
        return list(check_readme_on(con, readme).findings)


def main(argv: list[str]) -> int:
    """
    `readme_sql.py --dataset X.duckdb --readme FILE.md [--readme FILE.md ...]`. Prints
    each finding as `<readme>:<line>: <cause>` and a summary line (blocks run, blocks
    with an expectation, tokens checked).

    Returns:
        0 when every README is clean; 1 when any finding exists; 2 on a usage error;
        3 when the dataset or a README cannot be read (NOT a data defect).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path, help="A .duckdb export")
    parser.add_argument(
        "--readme", required=True, action="append", type=Path, help="A Markdown file"
    )
    args = parser.parse_args(argv)  # exits 2 on a usage error

    try:
        with duckdb.connect(str(args.dataset), read_only=True) as con:
            reports = [check_readme_on(con, readme) for readme in args.readme]
    except (duckdb.Error, OSError) as exc:
        print(f"unreadable input: {exc}")
        return UNREADABLE_EXIT
    findings = [finding for report in reports for finding in report.findings]
    for finding in findings:
        print(f"{finding.readme}:{finding.line}: {finding.cause}")
    print(
        f"{len(findings)} finding(s): "
        f"{sum(r.blocks for r in reports)} block(s) run, "
        f"{sum(r.expectations for r in reports)} with an expectation, "
        f"{sum(r.tokens_checked for r in reports)} token(s) checked"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""README SQL check — DATA-ONLY (duckdb + stdlib only).

Runs every fenced ```sql block of a README on the export it names, and checks
the README's prose names. A world README carries blocks for several exports
(dimensional and source), so each block names its own in a leading comment
line the reader sees, `-- on the <config> export` (`-- on the dimensional.yaml
export`, optionally followed by `:` and a note): it runs on the dataset given
for that config, and a block naming a config not given is skipped and counted.
A block naming none runs on the one export when exactly one is given (an
overlay, or an export's own companion README), and is a finding when several
are. A block with a leading comment line exactly `-- expect: no rows` states
an invariant as a query that returns nothing; any row it returns is a finding.
Every backticked `table.column` token of the prose (outside fences) whose
table is in a given dataset must name one of that table's columns (in any
dataset carrying the table); a token whose table is in none is not checked,
since prose may name sidecar columns.

Each block runs on a fresh cursor of a read-only connection, its time zone set
to UTC on the cursor (a cursor does not inherit its connection's zone), so a
TIMESTAMPTZ renders the same whatever the process zone.

This script imports ONLY `duckdb`, Python stdlib and its stdlib-only sibling
`qa_sql`. It must never import `fabulexa_forge` — it checks exporter
*output*, so trusting the exporter's own code would make the check circular.

Usage:
    readme_sql.py --export CONFIG=X.duckdb [--export CONFIG=Y.duckdb ...]
        --readme FILE.md [--readme FILE.md ...]

CONFIG is the config's file name as a block's header names it
(`dimensional.yaml`).

Exit codes:
    0  every README is clean
    1  any finding exists
    2  a usage error
    3  a dataset or a README cannot be read -- NOT a data defect
"""

from __future__ import annotations

import argparse
import contextlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

if TYPE_CHECKING:
    from collections.abc import Mapping

#: Exit code for "could not read the input" (the QA gates' ungated code).
UNREADABLE_EXIT = 3

#: The leading comment line that makes a block an expectation.
EXPECT_NO_ROWS = "-- expect: no rows"

#: The leading comment line naming the export a block runs on.
_EXPORT_HEADER = re.compile(r"^-- on the (\S+) export\b")

_FENCE_OPEN = re.compile(r"^\s*(`{3,})(.*)$")
_PROSE_TOKEN = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)`")


@dataclass(frozen=True)
class SqlBlock:
    """One fenced ```sql block of a README: its 1-based ordinal, the README line its
    fence opens on, its text, whether a leading comment line is exactly
    `-- expect: no rows`, and the config a leading `-- on the <config> export`
    line names (None when no line does)."""

    ordinal: int
    line: int
    text: str
    expect_no_rows: bool
    export: str | None


@dataclass(frozen=True)
class ReadmeFinding:
    """One failure: the README path, the line, and a one-line cause (`error: <duckdb
    message>`, `expected no rows, got <n>: <first row>`, `unknown column <t>.<c>`, or
    `names no export`).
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
    """One README's check: its findings in README order, and what was checked:
    the blocks run, those of them with an expectation, the prose tokens
    checked, and the blocks skipped because they name an export not given."""

    findings: tuple[ReadmeFinding, ...]
    blocks: int
    expectations: int
    tokens_checked: int
    skipped: int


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


def _leading_comments(text: str) -> list[str]:
    """The block's leading comment lines, stripped: every `--` line before the
    first other non-blank line."""
    comments: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("--"):
            break
        comments.append(stripped)
    return comments


def _named_export(comments: list[str]) -> str | None:
    """The config the first `-- on the <config> export` line names, or None."""
    for comment in comments:
        named = _EXPORT_HEADER.match(comment)
        if named is not None:
            return named.group(1)
    return None


def extract_sql_blocks(markdown: str) -> list[SqlBlock]:
    """
    Every fenced block whose info string is exactly `sql`, in document order. Other
    fences (```yaml, ```bash, a bare ```) are ignored. A block's leading comment
    lines (every `--` line before its first statement line) carry its expectation
    (a line exactly `-- expect: no rows`) and its export (`-- on the <config>
    export`), in either order.

    Args:
        markdown: The README's text.

    Returns:
        The blocks; [] when there are none.
    """
    fences, _ = _split_fences(markdown)
    sql = [fence for fence in fences if fence.info == "sql"]
    blocks = []
    for ordinal, fence in enumerate(sql, start=1):
        comments = _leading_comments(fence.text)
        blocks.append(
            SqlBlock(
                ordinal=ordinal,
                line=fence.line,
                text=fence.text,
                expect_no_rows=EXPECT_NO_ROWS in comments,
                export=_named_export(comments),
            )
        )
    return blocks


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


def prose_tokens(markdown: str) -> list[tuple[int, str, str]]:
    """Every backticked `table.column` token of the README's prose (outside
    fences): (1-based line, table, column), in document order."""
    _, prose = _split_fences(markdown)
    return [
        (line, table, column)
        for line, text in prose
        for table, column in _PROSE_TOKEN.findall(text)
    ]


def check_prose_tokens(
    tokens: list[tuple[int, str, str]], columns: Mapping[str, frozenset[str]]
) -> tuple[list[tuple[int, str]], int]:
    """The (line, cause) of every prose token naming an unknown column of a
    dataset table, and the number of tokens checked (those naming a table)."""
    causes: list[tuple[int, str]] = []
    checked = 0
    for line, table, column in tokens:
        if table not in columns:
            continue
        checked += 1
        if column not in columns[table]:
            causes.append((line, f"unknown column {table}.{column}"))
    return causes, checked


def _union_columns(
    connections: Mapping[str, duckdb.DuckDBPyConnection],
) -> dict[str, frozenset[str]]:
    """table -> the union of its columns over every dataset carrying it."""
    union: dict[str, frozenset[str]] = {}
    for con in connections.values():
        for table, names in dataset_columns(con).items():
            union[table] = union.get(table, frozenset()) | names
    return union


def _block_connection(
    block: SqlBlock, connections: Mapping[str, duckdb.DuckDBPyConnection]
) -> duckdb.DuckDBPyConnection | str | None:
    """The connection `block` runs on; the cause of its finding when it names
    no export and several are given; None when it names an export not given."""
    if block.export is not None:
        return connections.get(block.export)
    if len(connections) == 1:
        return next(iter(connections.values()))
    return (
        "names no export: add a leading `-- on the <config> export` line"
        f" (exports given: {', '.join(sorted(connections))})"
    )


def check_readme_on(
    connections: Mapping[str, duckdb.DuckDBPyConnection], readme: Path
) -> ReadmeReport:
    """One README checked on open dataset connections, keyed by config name.

    Raises:
        OSError: The README cannot be read.
    """
    markdown = readme.read_text(encoding="utf-8")
    causes: list[tuple[int, str]] = []
    run: list[SqlBlock] = []
    skipped = 0
    for block in extract_sql_blocks(markdown):
        target = _block_connection(block, connections)
        if target is None:
            skipped += 1
        elif isinstance(target, str):
            causes.append((block.line, target))
        else:
            run.append(block)
            cause = run_block(target, block)
            if cause is not None:
                causes.append((block.line, cause))
    token_causes, checked = check_prose_tokens(
        prose_tokens(markdown), _union_columns(connections)
    )
    findings = sorted(causes + token_causes, key=lambda cause: cause[0])
    return ReadmeReport(
        findings=tuple(ReadmeFinding(readme, line, cause) for line, cause in findings),
        blocks=len(run),
        expectations=sum(block.expect_no_rows for block in run),
        tokens_checked=checked,
        skipped=skipped,
    )


def _connect_all(
    stack: contextlib.ExitStack[bool | None], exports: Mapping[str, Path]
) -> dict[str, duckdb.DuckDBPyConnection]:
    """Each export's dataset opened read-only, closed with `stack`.

    Raises:
        duckdb.Error: A dataset cannot be opened read-only.
    """
    return {
        config: stack.enter_context(duckdb.connect(str(path), read_only=True))
        for config, path in exports.items()
    }


def check_readme(exports: Mapping[str, Path], readme: Path) -> list[ReadmeFinding]:
    """
    Run every SQL block of `readme` on the dataset of the export it names, each
    opened read-only, one fresh cursor per block with its time zone set to UTC on
    the cursor. A block naming an export not in `exports` is skipped; a block
    naming none runs on the one export when `exports` holds exactly one, and is a
    finding otherwise. A block that raises is a finding; a `-- expect: no rows`
    block that returns any row is a finding. Then every backticked `a.b` token of
    the README's prose (outside fences) whose `a` names a table of a dataset must
    name a column of that table in some dataset carrying it; a token whose `a` is
    a table of none is not checked (prose may name sidecar columns).

    Args:
        exports: Config file name (as a block header names it) -> its exported
            DuckDB file.
        readme: A Markdown file (a world README, an overlay, or the companion README an
            export wrote).

    Returns:
        The findings in README order; [] when the README is clean.

    Raises:
        duckdb.Error: A dataset cannot be opened read-only.
        OSError: The README cannot be read.
    """
    with contextlib.ExitStack() as stack:
        connections = _connect_all(stack, exports)
        return list(check_readme_on(connections, readme).findings)


def _export_argument(value: str) -> tuple[str, Path]:
    """`CONFIG=DATASET` as (config name, dataset path).

    Raises:
        argparse.ArgumentTypeError: The value has no `=`, or an empty side.
    """
    config, sep, dataset = value.partition("=")
    if not sep or not config or not dataset:
        raise argparse.ArgumentTypeError(f"expected CONFIG=DATASET, got {value!r}")
    return config, Path(dataset)


def main(argv: list[str]) -> int:
    """
    `readme_sql.py --export CONFIG=X.duckdb [--export ...] --readme FILE.md
    [--readme FILE.md ...]`. Prints each finding as `<readme>:<line>: <cause>` and a
    summary line (blocks run, blocks with an expectation, tokens checked, blocks
    skipped for naming an export not given).

    Returns:
        0 when every README is clean; 1 when any finding exists; 2 on a usage error
        (a repeated CONFIG included); 3 when a dataset or a README cannot be read
        (NOT a data defect).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export",
        required=True,
        action="append",
        type=_export_argument,
        metavar="CONFIG=DATASET",
        help="A config file name and its .duckdb export",
    )
    parser.add_argument(
        "--readme", required=True, action="append", type=Path, help="A Markdown file"
    )
    args = parser.parse_args(argv)  # exits 2 on a usage error
    exports = dict(args.export)
    if len(exports) != len(args.export):
        parser.error("each CONFIG is given once")  # exits 2

    try:
        with contextlib.ExitStack() as stack:
            connections = _connect_all(stack, exports)
            reports = [check_readme_on(connections, readme) for readme in args.readme]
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
        f"{sum(r.tokens_checked for r in reports)} token(s) checked, "
        f"{sum(r.skipped for r in reports)} skipped (another export)"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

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

A block's result is a Markdown table under a caption line, exactly `Result:` or
`Result on the corrupted extract:`, below the block; prose may stand between,
and a caption with no SQL block above it is a finding. A block in a list item
has its caption and table at the item's indent: indent is not read, for a
caption as for a fence or a table. The table is the whole
result: the query's column names and every row, in the query's order. A number
is right when the query's value rounds to it at the precision printed; every
other value matches exactly, NULL printed as `NULL`. A corrupted result is
compared on the block's dataset of the same config given by `--corrupted`.

Every backticked `table.column` token of the prose (outside fences) whose
table is in a given dataset must name one of that table's columns (in any
dataset carrying the table); a token whose table is in none is not checked,
since prose may name sidecar columns, and one ending in a file suffix names a
file (`custom_tier.csv`). A page on several exports that share a table name is
checked with all of them: `--names` gives a dataset that is read for its column
names only, and no block runs on it. The corrupted datasets are not read for
names: their columns may have drifted.

Each block runs on a fresh cursor of a read-only connection, its time zone set
to UTC on the cursor (a cursor does not inherit its connection's zone), so a
TIMESTAMPTZ renders the same whatever the process zone.

This script imports ONLY `duckdb`, Python stdlib and its stdlib-only sibling
`qa_sql`. It must never import `fabulexa_forge` — it checks exporter
*output*, so trusting the exporter's own code would make the check circular.

Usage:
    readme_sql.py [--export CONFIG=X.duckdb ...] [--corrupted CONFIG=Y.duckdb ...]
        [--names Z.duckdb ...] --readme FILE.md [--readme FILE.md ...]

CONFIG is the config's file name as a block's header names it
(`dimensional.yaml`). At least one `--export` or `--corrupted` is given.

Exit codes:
    0  every README is clean
    1  any finding exists
    2  a usage error
    3  a dataset or a README cannot be read -- NOT a data defect
"""

from __future__ import annotations

import argparse
import contextlib
import math
import re
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

#: Exit code for "could not read the input" (the QA gates' ungated code).
UNREADABLE_EXIT = 3

#: The leading comment line that makes a block an expectation.
EXPECT_NO_ROWS = "-- expect: no rows"

#: The leading comment line naming the export a block runs on.
_EXPORT_HEADER = re.compile(r"^-- on the (\S+) export\b")

#: The caption line of a result printed for the clean export.
RESULT_CAPTION = "Result:"

#: The caption line of a result printed for the export of the corrupted emit.
CORRUPTED_RESULT_CAPTION = "Result on the corrupted extract:"

_CELL_SEPARATOR = re.compile(r"(?<!\\)\|")
_DELIMITER_CELL = re.compile(r":?-+:?")
_PLAIN_DECIMAL = re.compile(r"-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")

_FENCE_OPEN = re.compile(r"^\s*(`{3,}(?=[^`]*$)|~{3,})(.*)$")
#: A dotted token whose second part is one of these names a file, not a column.
FILE_SUFFIXES = frozenset(
    {"csv", "duckdb", "json", "jsonl", "md", "parquet", "py", "sh", "yaml", "yml"}
)

_PROSE_TOKEN = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)`")


@dataclass(frozen=True)
class PrintedResult:
    """One result a page prints: its caption's 1-based line, whether the caption
    names the corrupted extract, the table's column names and its rows, every cell
    as the text printed. A caption with no table below it has no columns and no
    rows."""

    line: int
    corrupted: bool
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class SqlBlock:
    """One fenced ```sql block of a README: its 1-based ordinal, the README line its
    fence opens on, its text, whether a leading comment line is exactly
    `-- expect: no rows`, the config a leading `-- on the <config> export` line
    names (None when no line does), and the results printed for it."""

    ordinal: int
    line: int
    text: str
    expect_no_rows: bool
    export: str | None
    results: tuple[PrintedResult, ...]


@dataclass(frozen=True)
class ReadmeFinding:
    """One failure: the README path, the line, and a one-line cause (`error: <duckdb
    message>`, `expected no rows, got <n>: <first row>`, a printed result's first
    difference, `no SQL block above this result`, `unknown column <t>.<c>`, or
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
    """One README's check: its findings in README order, and what was checked: the
    blocks run, on either dataset; those that expect no rows and ran on their clean
    export; the printed results compared; the blocks run that neither expect no
    rows nor print a result; the prose tokens checked; and what was skipped because
    its dataset was not given (a block's clean run and its corrupted run count one
    each)."""

    findings: tuple[ReadmeFinding, ...]
    blocks: int
    expectations: int
    results: int
    neither: int
    tokens_checked: int
    skipped: int


@dataclass(frozen=True)
class _QueryResult:
    """What a query returned: its column names and its rows."""

    columns: tuple[str, ...]
    rows: list[tuple[object, ...]]


@dataclass(frozen=True)
class _BlockCheck:
    """One block's check: its (line, cause) findings, whether it ran on its clean
    and on its corrupted export, the printed results compared, and the runs
    skipped because their dataset was not given."""

    causes: tuple[tuple[int, str], ...]
    ran_clean: bool
    ran_corrupted: bool
    compared: int
    skipped: int


def _split_fences(markdown: str) -> tuple[list[_Fence], list[tuple[int, str]]]:
    """The README's fenced blocks and its prose lines (1-based line, text).

    A fence opens on a line of three or more backticks or tildes and closes on a
    line of at least as many of the same mark and nothing else; an unclosed fence
    runs to the end of the document. Text after backticks holds no backtick, else
    the line is inline code.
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
        marks, info = opening.group(1), opening.group(2).strip()
        opened_on = index + 1  # the opening line, 1-based; the body's first, 0-based
        close = opened_on
        while close < len(lines) and not _closes(lines[close], marks):
            close += 1
        fences.append(_Fence(info, opened_on, "\n".join(lines[opened_on:close])))
        index = close + 1
    return fences, prose


def _closes(line: str, marks: str) -> bool:
    """Whether `line` closes a fence opened by `marks`."""
    stripped = line.strip()
    return len(stripped) >= len(marks) and set(stripped) == {marks[0]}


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


def _table_cells(line: str) -> tuple[str, ...]:
    """The cells of one Markdown table line, trimmed, `\\|` read as `|`."""
    cells = _CELL_SEPARATOR.split(line.strip())[1:]
    if not cells[-1].strip():  # the line's closing pipe
        cells.pop()
    return tuple(cell.replace("\\|", "|").strip() for cell in cells)


def _table_below(
    prose: Mapping[int, str], caption: int
) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]]:
    """The column names and rows of the table below the caption on line `caption`,
    blank lines between them allowed; no columns and no rows when the next text is
    not a table (a header line, a delimiter line, then the rows). `prose` holds no
    fenced line, so a fence ends the search."""
    line = caption + 1
    while line in prose and not prose[line].strip():
        line += 1
    table: list[tuple[str, ...]] = []
    while line in prose and prose[line].strip().startswith("|"):
        table.append(_table_cells(prose[line]))
        line += 1
    if len(table) < 2 or not all(_DELIMITER_CELL.fullmatch(c) for c in table[1]):
        return (), ()
    return table[0], tuple(table[2:])


def _printed_results(prose: list[tuple[int, str]]) -> list[PrintedResult]:
    """Every captioned result of the prose lines, in document order."""
    by_line = dict(prose)
    results: list[PrintedResult] = []
    for line, text in prose:
        caption = text.strip()
        if caption in (RESULT_CAPTION, CORRUPTED_RESULT_CAPTION):
            columns, rows = _table_below(by_line, line)
            corrupted = caption == CORRUPTED_RESULT_CAPTION
            results.append(PrintedResult(line, corrupted, columns, rows))
    return results


def unprinted_prose(markdown: str) -> list[tuple[int, str]]:
    """The prose lines this check compares with nothing (1-based line, text): the
    lines outside every fence and outside every printed result's table."""
    _, prose = _split_fences(markdown)
    by_line = dict(prose)
    for result in _printed_results(prose):
        line = result.line + 1
        while line in by_line and not by_line[line].strip():
            line += 1
        while line in by_line and by_line[line].strip().startswith("|"):
            del by_line[line]
            line += 1
    return list(by_line.items())


def _query_above(result: PrintedResult, sql: Sequence[_Fence]) -> int | None:
    """The line of the nearest SQL fence above a result's caption, or None."""
    return max((f.line for f in sql if f.line < result.line), default=None)


def extract_sql_blocks(markdown: str) -> list[SqlBlock]:
    """
    Every fenced block whose info string is exactly `sql`, in document order. Other
    fences (```yaml, ```bash, a bare ```) are ignored. A block's leading comment
    lines (every `--` line before its first statement line) carry its expectation
    (a line exactly `-- expect: no rows`) and its export (`-- on the <config>
    export`), in either order. Its printed results are the captioned tables
    between it and the next block.

    Args:
        markdown: The README's text.

    Returns:
        The blocks; [] when there are none.
    """
    fences, prose = _split_fences(markdown)
    results = _printed_results(prose)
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
                results=tuple(r for r in results if _query_above(r, sql) == fence.line),
            )
        )
    return blocks


def results_without_a_query(markdown: str) -> list[PrintedResult]:
    """The printed results whose caption has no SQL block above it."""
    fences, prose = _split_fences(markdown)
    sql = [fence for fence in fences if fence.info == "sql"]
    return [r for r in _printed_results(prose) if _query_above(r, sql) is None]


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


def run_query(con: duckdb.DuckDBPyConnection, sql: str) -> _QueryResult | str:
    """Run one block's text on a fresh UTC cursor: what it returned, or the cause
    of its finding when it raises."""
    cursor = con.cursor()
    try:
        cursor.execute("SET TimeZone = 'UTC'")
        rows = cursor.execute(sql).fetchall()
        columns = cursor.description or []
        return _QueryResult(tuple(column[0] for column in columns), rows)
    except duckdb.Error as exc:
        return f"error: {_one_line(str(exc))}"
    finally:
        cursor.close()


def _value_text(value: object) -> str:
    """A query's value as a page prints it, numbers without commas or rounding."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def same_value(printed: str, value: object) -> bool:
    """
    Whether a printed cell states a query's value.

    Args:
        printed: The cell's text, trimmed, `\\|` already read as `|`.
        value: The value DuckDB returned.

    Returns:
        For a number and a cell that is a plain decimal, thousands commas allowed:
        whether the value lies within half a unit of the cell's last digit, both
        ends included. Otherwise whether the cell equals the value's text: `NULL`,
        `true`, `false`, else `str(value)`. A NaN or an infinity is compared as
        text. A cell with a unit or a percent sign never equals a number.
    """
    if (
        isinstance(value, int | float | Decimal)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and _PLAIN_DECIMAL.fullmatch(printed)
    ):
        _, _, decimals = printed.partition(".")
        half_unit = Decimal(5).scaleb(-len(decimals) - 1)
        # str: a float's shortest decimal, not its binary expansion.
        return abs(Decimal(str(value)) - Decimal(printed.replace(",", ""))) <= half_unit
    return printed == _value_text(value)


def result_difference(
    printed: PrintedResult, columns: Sequence[str], rows: Sequence[Sequence[object]]
) -> str | None:
    """
    The first difference between a printed table and a query's result.

    Args:
        printed: The table the page prints.
        columns: The query's column names.
        rows: The query's rows, in its order.

    Returns:
        None when they agree. Else one line: the column names printed and returned;
        or the two row counts; or the first cell that differs, as `row <n>,
        <column>: prints <cell>, the query returns <value>`. A row with a missing
        or extra cell is named by its number.
    """
    if printed.columns != tuple(columns):
        prints = (
            f"columns {' | '.join(printed.columns)}" if printed.columns else "no table"
        )
        return f"prints {prints}, the query returns columns {' | '.join(columns)}"
    if len(printed.rows) != len(rows):
        return f"prints {len(printed.rows)} row(s), the query returns {len(rows)}"
    for number, (cells, row) in enumerate(zip(printed.rows, rows, strict=True), 1):
        if len(cells) != len(row):
            return f"row {number}: prints {len(cells)} cell(s) for {len(row)} column(s)"
        for column, cell, value in zip(columns, cells, row, strict=True):
            if not same_value(cell, value):
                returned = _one_line(_value_text(value))
                return (
                    f"row {number}, {column}: prints {cell},"
                    f" the query returns {returned}"
                )
    return None


def prose_tokens(markdown: str) -> list[tuple[int, str, str]]:
    """Every backticked `table.column` token of the README's prose (outside
    fences), file names left out: (1-based line, table, column), in document
    order."""
    _, prose = _split_fences(markdown)
    return [
        (line, table, column)
        for line, text in prose
        for table, column in _PROSE_TOKEN.findall(text)
        if column not in FILE_SUFFIXES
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
    connections: Iterable[duckdb.DuckDBPyConnection],
) -> dict[str, frozenset[str]]:
    """table -> the union of its columns over every dataset carrying it."""
    union: dict[str, frozenset[str]] = {}
    for con in connections:
        for table, names in dataset_columns(con).items():
            union[table] = union.get(table, frozenset()) | names
    return union


def _block_config(block: SqlBlock, given: Mapping[str, object]) -> str | None:
    """The config `block` runs on: the one it names, else the only one given; None
    when it names none and several are given."""
    if block.export is not None:
        return block.export
    return next(iter(given)) if len(given) == 1 else None


def _compare_results(
    results: Sequence[PrintedResult], returned: _QueryResult
) -> list[tuple[int, str]]:
    """The (caption line, cause) of every printed result that differs from what
    its query returned."""
    differences = [
        (result.line, result_difference(result, returned.columns, returned.rows))
        for result in results
    ]
    return [(line, cause) for line, cause in differences if cause is not None]


def _check_run(
    con: duckdb.DuckDBPyConnection, block: SqlBlock, corrupted: bool
) -> tuple[list[tuple[int, str]], int]:
    """`block` run on its clean or its corrupted export: the (line, cause) findings,
    and the number of that export's printed results compared. The expectation is the
    clean export's. An error is on the block's line, or on the caption of the result
    that asked for the corrupted run."""
    results = [r for r in block.results if r.corrupted == corrupted]
    returned = run_query(con, block.text)
    if isinstance(returned, str):
        return [(results[0].line if corrupted else block.line, returned)], 0
    causes = _compare_results(results, returned)
    if block.expect_no_rows and not corrupted and returned.rows:
        rows = returned.rows
        causes.append((block.line, f"expected no rows, got {len(rows)}: {rows[0]}"))
    return causes, len(results)


def _check_block(
    block: SqlBlock,
    exports: Mapping[str, duckdb.DuckDBPyConnection],
    corrupted: Mapping[str, duckdb.DuckDBPyConnection],
) -> _BlockCheck:
    """One block run on its clean export and, when it prints a corrupted result,
    on the corrupted export of the same config."""
    prints_corrupted = any(result.corrupted for result in block.results)
    given = exports or (corrupted if prints_corrupted else {})
    config = _block_config(block, given)
    if config is None and given:
        cause = (
            "names no export: add a leading `-- on the <config> export` line"
            f" (exports given: {', '.join(sorted(given))})"
        )
        return _BlockCheck(((block.line, cause),), False, False, 0, 0)
    clean_con = None if config is None else exports.get(config)
    corrupted_con = None if config is None else corrupted.get(config)
    wanted = [(clean_con, False)]
    if prints_corrupted:
        wanted.append((corrupted_con, True))
    runs = [(con, kind) for con, kind in wanted if con is not None]
    checks = [_check_run(con, block, kind) for con, kind in runs]
    return _BlockCheck(
        causes=tuple(cause for causes, _ in checks for cause in causes),
        ran_clean=clean_con is not None,
        ran_corrupted=prints_corrupted and corrupted_con is not None,
        compared=sum(compared for _, compared in checks),
        skipped=len(wanted) - len(runs),
    )


def check_readme_on(
    exports: Mapping[str, duckdb.DuckDBPyConnection],
    corrupted: Mapping[str, duckdb.DuckDBPyConnection],
    names: Sequence[duckdb.DuckDBPyConnection],
    readme: Path,
) -> ReadmeReport:
    """
    One README checked on open datasets, each mapping keyed by config name.

    A block runs on its clean export, and each `Result:` table is compared. A block
    with a corrupted result also runs on the corrupted export of the same config. A
    dataset not given skips what needs it, counted. Prose names are checked on the
    clean exports and `names`, datasets no block runs on: a corrupted export may
    have drifted columns. A wrong result is a finding on its caption's line.

    Raises:
        OSError: The README cannot be read.
    """
    markdown = readme.read_text(encoding="utf-8")
    blocks = extract_sql_blocks(markdown)
    checks = [_check_block(block, exports, corrupted) for block in blocks]
    causes = [cause for check in checks for cause in check.causes]
    causes += [
        (result.line, "no SQL block above this result")
        for result in results_without_a_query(markdown)
    ]
    token_causes, tokens_checked = check_prose_tokens(
        prose_tokens(markdown), _union_columns([*exports.values(), *names])
    )
    findings = sorted(causes + token_causes, key=lambda cause: cause[0])
    clean_runs = [b for b, c in zip(blocks, checks, strict=True) if c.ran_clean]
    return ReadmeReport(
        findings=tuple(ReadmeFinding(readme, line, cause) for line, cause in findings),
        blocks=sum(check.ran_clean or check.ran_corrupted for check in checks),
        expectations=sum(block.expect_no_rows for block in clean_runs),
        results=sum(check.compared for check in checks),
        neither=sum(not b.expect_no_rows and not b.results for b in clean_runs),
        tokens_checked=tokens_checked,
        skipped=sum(check.skipped for check in checks),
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


def check_readme(
    exports: Mapping[str, Path], corrupted: Mapping[str, Path], readme: Path
) -> list[ReadmeFinding]:
    """
    Run every SQL block of `readme` on the dataset of the export it names, each
    opened read-only, one fresh cursor per block with its time zone set to UTC on
    the cursor. A block naming an export not in `exports` is skipped; a block
    naming none runs on the one export when `exports` holds exactly one, and is a
    finding otherwise. A block that raises is a finding; a `-- expect: no rows`
    block that returns any row is a finding. Each result printed below a block is
    compared with what the block returns, a corrupted one on the dataset of
    `corrupted` for the same config. Then every backticked `a.b` token of
    the README's prose (outside fences) whose `a` names a table of a dataset must
    name a column of that table in some dataset carrying it; a token whose `a` is
    a table of none is not checked (prose may name sidecar columns).

    Args:
        exports: Config file name (as a block header names it) -> its exported
            DuckDB file.
        corrupted: The same for the exports of the corrupted emit.
        readme: A Markdown file (a world README, an overlay, or the companion README an
            export wrote).

    Returns:
        The findings in README order; [] when the README is clean.

    Raises:
        duckdb.Error: A dataset cannot be opened read-only.
        OSError: The README cannot be read.
    """
    with contextlib.ExitStack() as stack:
        clean_cons = _connect_all(stack, exports)
        corrupted_cons = _connect_all(stack, corrupted)
        return list(check_readme_on(clean_cons, corrupted_cons, [], readme).findings)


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
    `readme_sql.py [--export CONFIG=X.duckdb ...] [--corrupted CONFIG=Y.duckdb ...]
    [--names Z.duckdb ...] --readme FILE.md [--readme FILE.md ...]`. Prints each
    finding as `<readme>:<line>: <cause>` and a summary line of `ReadmeReport`'s counts.

    Returns:
        0 when every README is clean; 1 when any finding exists; 2 on a usage error
        (no dataset, or a CONFIG repeated under one flag, included); 3 when a
        dataset or a README cannot be read (NOT a data defect).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export",
        default=[],
        action="append",
        type=_export_argument,
        metavar="CONFIG=DATASET",
        help="A config file name and its .duckdb export",
    )
    parser.add_argument(
        "--corrupted",
        default=[],
        action="append",
        type=_export_argument,
        metavar="CONFIG=DATASET",
        help="A config file name and its .duckdb export of the corrupted emit",
    )
    parser.add_argument(
        "--names",
        default=[],
        action="append",
        type=Path,
        metavar="DATASET",
        help="A .duckdb export read for its column names only",
    )
    parser.add_argument(
        "--readme", required=True, action="append", type=Path, help="A Markdown file"
    )
    args = parser.parse_args(argv)  # exits 2 on a usage error
    exports, corrupted = dict(args.export), dict(args.corrupted)
    if not exports and not corrupted:
        parser.error("give at least one --export or --corrupted")  # exits 2
    if len(exports) != len(args.export) or len(corrupted) != len(args.corrupted):
        parser.error("each CONFIG is given once per flag")  # exits 2

    try:
        with contextlib.ExitStack() as stack:
            clean_cons = _connect_all(stack, exports)
            corrupted_cons = _connect_all(stack, corrupted)
            names = [
                stack.enter_context(duckdb.connect(str(path), read_only=True))
                for path in args.names
            ]
            reports = [
                check_readme_on(clean_cons, corrupted_cons, names, readme)
                for readme in args.readme
            ]
    except (duckdb.Error, OSError) as exc:
        print(f"unreadable input: {exc}")
        return UNREADABLE_EXIT
    findings = [finding for report in reports for finding in report.findings]
    for finding in findings:
        print(f"{finding.readme}:{finding.line}: {finding.cause}")
    print(
        f"{len(findings)} finding(s): "
        f"{sum(r.blocks for r in reports)} block(s) run, "
        f"{sum(r.expectations for r in reports)} expecting no rows, "
        f"{sum(r.results for r in reports)} printed result(s) compared, "
        f"{sum(r.neither for r in reports)} block(s) with neither, "
        f"{sum(r.tokens_checked for r in reports)} token(s) checked, "
        f"{sum(r.skipped for r in reports)} skipped (dataset not given)"
    )
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

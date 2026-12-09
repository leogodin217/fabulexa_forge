#!/usr/bin/env python3
"""Profiler — DATA-ONLY (duckdb + stdlib only).

Profiles an exported DuckDB dataset or a JSONL stream directory into one
Markdown page: rows per table, NULL fractions per column, rows against the
distinct first column, events and ops per topic. It is the export-config
skill's semantic gate made a tool: each signature it lists is a thing to read
against the world's atlas, never a verdict (an open interval's end column is
legitimately NULL; a dimension's rows exceed its records by design).

This script imports ONLY `duckdb`, Python stdlib and its stdlib-only sibling
`qa_sql`. It must never import `fabulexa_forge` — it describes exporter
*output*, so trusting the exporter's own code would make the description
circular.

Usage:
    profile.py (--dataset <x.duckdb> | --stream-dir <dir>) --title T --out PAGE.md

Exit codes:
    0  the page is written
    3  the input could not be read -- the dataset cannot be opened read-only,
       the stream directory holds no `*.jsonl` file, or a line is not a JSON
       object. NOT a data defect.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
from qa_sql import quote_identifier

if TYPE_CHECKING:
    from collections.abc import Sequence

#: Exit code for "could not read the input" (the QA gates' ungated code).
UNREADABLE_EXIT = 3

#: A column NULL in more than this fraction of rows is flagged for reading.
_NULL_FLAG_FRACTION = 0.30


@dataclass(frozen=True)
class ColumnProfile:
    """One column of a profiled table."""

    name: str
    data_type: str
    null_fraction: float  # 0.0 on an empty table


@dataclass(frozen=True)
class TableProfile:
    """One table of a profiled dataset."""

    name: str
    rows: int
    distinct_first_column: int  # rows vs. records for a dimension
    columns: tuple[ColumnProfile, ...]


@dataclass(frozen=True)
class TopicProfile:
    """One topic file of a profiled stream."""

    topic: str  # the JSONL file stem
    events: int
    ops: dict[str, int]  # op letter -> count, as the events carry it


def _table_columns(con: duckdb.DuckDBPyConnection) -> dict[str, list[tuple[str, str]]]:
    """table -> its (column, data type) pairs in column order, tables in name
    order, over the dataset's `main` schema."""
    rows = con.execute(
        "SELECT table_name, column_name, data_type FROM duckdb_columns()"
        " WHERE schema_name = 'main' AND NOT internal"
        " ORDER BY table_name, column_index"
    ).fetchall()
    tables: dict[str, list[tuple[str, str]]] = {}
    for table, column, data_type in rows:
        tables.setdefault(str(table), []).append((str(column), str(data_type)))
    return tables


def profile_table(
    con: duckdb.DuckDBPyConnection, table: str, columns: Sequence[tuple[str, str]]
) -> TableProfile:
    """One table's profile, read in one scan: its rows, the distinct values of
    its first column, and each column's NULL fraction."""
    counts = ", ".join(f"count({quote_identifier(name)})" for name, _ in columns)
    first = quote_identifier(columns[0][0])
    row = con.execute(
        f"SELECT count(*), count(DISTINCT {first}), {counts}"
        f" FROM {quote_identifier(table)}"
    ).fetchone()
    assert row is not None
    rows, distinct, *non_null = (int(value) for value in row)
    return TableProfile(
        name=table,
        rows=rows,
        distinct_first_column=distinct,
        columns=tuple(
            ColumnProfile(
                name=name,
                data_type=data_type,
                null_fraction=0.0 if rows == 0 else 1.0 - present / rows,
            )
            for (name, data_type), present in zip(columns, non_null, strict=True)
        ),
    )


def profile_dataset(dataset: Path) -> tuple[TableProfile, ...]:
    """Every table of a DuckDB dataset, opened read-only, in name order.

    Raises:
        duckdb.Error: The dataset cannot be opened read-only (main: exit 3).
    """
    with duckdb.connect(str(dataset), read_only=True) as con:
        return tuple(
            profile_table(con, table, columns)
            for table, columns in _table_columns(con).items()
        )


def profile_topic(path: Path) -> TopicProfile:
    """One JSONL topic file's events and op counts.

    Raises:
        ValueError: A non-blank line is not a JSON object carrying a string `op`.
    """
    ops: Counter[str] = Counter()
    events = 0
    with path.open(encoding="utf-8") as f:
        for number, line in enumerate(f, start=1):
            if not line.strip():
                continue
            event = json.loads(line)
            if not isinstance(event, dict) or not isinstance(event.get("op"), str):
                raise ValueError(
                    f"{path}:{number}: not a JSON object carrying a string 'op'"
                )
            events += 1
            ops[event["op"]] += 1
    return TopicProfile(topic=path.stem, events=events, ops=dict(sorted(ops.items())))


def profile_stream(stream_dir: Path) -> tuple[TopicProfile, ...]:
    """Every `*.jsonl` topic file of a stream directory, in name order.

    Raises:
        FileNotFoundError: The directory holds no `*.jsonl` file (main: exit 3).
        ValueError: A non-blank line is not a JSON object carrying a string
            `op` (main: exit 3).
    """
    files = sorted(stream_dir.glob("*.jsonl"))
    if not files:
        raise FileNotFoundError(f"{stream_dir}: no *.jsonl topic file")
    return tuple(profile_topic(path) for path in files)


def _percent(fraction: float) -> str:
    """A fraction as a percentage with one decimal."""
    return f"{fraction * 100:.1f} %"


def signatures(tables: Sequence[TableProfile]) -> list[str]:
    """The skill's profile signatures, one line each: a table with 0 rows; a column
    100 % NULL; a column over 30 % NULL; a table whose rows exceed its distinct first
    column. Each is a thing to read, not a verdict: an open interval's end column is
    legitimately NULL."""
    lines: list[str] = []
    for table in tables:
        if table.rows == 0:
            lines.append(f"{table.name}: 0 rows")
            continue
        for column in table.columns:
            if column.null_fraction == 1.0:
                lines.append(f"{table.name}.{column.name}: 100 % NULL")
            elif column.null_fraction > _NULL_FLAG_FRACTION:
                lines.append(
                    f"{table.name}.{column.name}: {_percent(column.null_fraction)} NULL"
                )
        if table.rows > table.distinct_first_column:
            lines.append(
                f"{table.name}: {table.rows} rows over"
                f" {table.distinct_first_column} distinct {table.columns[0].name}"
            )
    return lines


def _tables_section(tables: Sequence[TableProfile]) -> list[str]:
    """The dataset half of a profile page."""
    lines = [
        "## Tables",
        "",
        "| table | rows | columns | distinct first column |",
        "|---|---:|---:|---:|",
        *(
            f"| {t.name} | {t.rows} | {len(t.columns)} | {t.distinct_first_column} |"
            for t in tables
        ),
        "",
        "## Signatures",
        "",
        *(f"- {line}" for line in signatures(tables) or ["none"]),
        "",
        "## Columns over 30 % NULL",
        "",
    ]
    for table in tables:
        flagged = [c for c in table.columns if c.null_fraction > _NULL_FLAG_FRACTION]
        if flagged:
            lines.append(f"### {table.name}")
            lines.append("")
            lines.extend(
                f"- {c.name} ({c.data_type}): {_percent(c.null_fraction)}"
                for c in flagged
            )
            lines.append("")
    return lines


def _topics_section(topics: Sequence[TopicProfile]) -> list[str]:
    """The stream half of a profile page."""
    return [
        "## Topics",
        "",
        "| topic | events | ops |",
        "|---|---:|---|",
        *(
            f"| {t.topic} | {t.events} |"
            f" {', '.join(f'{op}={n}' for op, n in t.ops.items()) or '-'} |"
            for t in topics
        ),
        "",
    ]


def render_markdown(
    title: str,
    tables: Sequence[TableProfile] | None,
    topics: Sequence[TopicProfile] | None,
) -> str:
    """One profile page: a table of tables (rows, columns, distinct first column),
    the signatures, then per table every column over 30 % NULL."""
    lines = [f"# {title}", ""]
    if tables is not None:
        lines.extend(_tables_section(tables))
    if topics is not None:
        lines.extend(_topics_section(topics))
    return "\n".join(lines).rstrip("\n") + "\n"


def main(argv: Sequence[str]) -> int:
    """`profile.py (--dataset X | --stream-dir D) --title T --out PAGE.md`.
    Exit 0 written, 3 unreadable input. Never a data verdict."""
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--dataset", type=Path, help="An exported .duckdb dataset")
    target.add_argument("--stream-dir", type=Path, help="A directory of JSONL topics")
    parser.add_argument("--title", required=True, help="The page's heading")
    parser.add_argument("--out", required=True, type=Path, help="The page to write")
    args = parser.parse_args(argv)

    try:
        if args.dataset is not None:
            page = render_markdown(args.title, profile_dataset(args.dataset), None)
        else:
            page = render_markdown(args.title, None, profile_stream(args.stream_dir))
    except (duckdb.Error, OSError, ValueError) as exc:
        print(f"unreadable input: {exc}")
        return UNREADABLE_EXIT
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

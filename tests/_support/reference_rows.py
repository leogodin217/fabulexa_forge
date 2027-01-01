"""Check a manifest's `columns[].references` against the rows it describes.

Reads the companion manifest and the DuckDB dataset beside it, and nothing
else: never the config, the plan or the resolvers, so a wrong resolver cannot
agree with itself here.

An entry holds when every non-NULL value of its column, in the rows its `when`
names, has a row in `table.column`. A query table's columns are compared by the rule
by which forge counts its links (`links_as_text`), and every text is read in the
anchor's zone, in which forge counted. A `partial` entry promises no such thing
and a `column: null` entry names nothing to join to: both are counted, not
checked. A table, target column or `when` column the dataset does not have is
a broken entry.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import duckdb

from fabulexa_forge.exporters.query_tables import links_as_text

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class ReferenceRows:
    """What one delivery's reference entries came to on its rows.

    Attributes:
        checked: Entries compared on at least one non-NULL value.
        empty: Entries whose rows hold no value to compare.
        partial: Entries skipped because they are `partial`.
        unkeyed: Entries skipped because the target delivers no key column.
        broken: One message per entry that does not hold, naming the column,
            the entry and its orphan count.
    """

    checked: int
    empty: int
    partial: int
    unkeyed: int
    broken: tuple[str, ...]


def _quoted(name: str) -> str:
    """`name` as a SQL identifier."""
    return '"' + name.replace('"', '""') + '"'


def _column_types(conn: duckdb.DuckDBPyConnection) -> dict[tuple[str, str], str]:
    """(table, column) -> DuckDB type, for every column of the dataset."""
    rows = conn.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns"
    ).fetchall()
    return {(str(table), str(column)): str(kind) for table, column, kind in rows}


def _count_values(
    conn: duckdb.DuckDBPyConnection,
    types: dict[tuple[str, str], str],
    source: tuple[str, str],
    entry: dict[str, Any],
    of_query: bool,
) -> tuple[int, int]:
    """(values, orphans) of one entry: the distinct non-NULL values of the
    `source` column in the rows it speaks of, and those with no target row.
    The two sides compare as text when their types differ, a query table's
    (`of_query`) when `links_as_text` says so."""
    target = (entry["table"], entry["column"])
    both = types[source], types[target]
    as_text = links_as_text(*both) if of_query else both[0] != both[1]
    cast = "::VARCHAR" if as_text else ""
    when = entry["when"]
    condition, parameters = "", []
    if when is not None:
        condition = f" AND {_quoted(when['column'])}::VARCHAR = ?"
        parameters = [when["value"]]
    row = conn.execute(
        f"WITH vals AS (SELECT DISTINCT {_quoted(source[1])}{cast} AS v"
        f" FROM {_quoted(source[0])}"
        f" WHERE {_quoted(source[1])} IS NOT NULL{condition}),"
        f" keys AS (SELECT DISTINCT {_quoted(target[1])}{cast} AS k"
        f" FROM {_quoted(target[0])})"
        " SELECT count(*), count(*) FILTER (k IS NULL)"
        " FROM vals LEFT JOIN keys ON v = k",
        parameters,
    ).fetchone()
    assert row is not None  # an aggregate without GROUP BY yields one row
    return int(row[0]), int(row[1])


def check_reference_rows(dataset: Path, manifest: Path) -> ReferenceRows:
    """Compare every reference entry of `manifest` with the rows of `dataset`.

    Args:
        dataset: A DuckDB export.
        manifest: The companion manifest of the same export.

    Returns:
        The counts, and one message per entry that does not hold.
    """
    document = json.loads(manifest.read_text(encoding="utf-8"))
    checked = empty = partial = unkeyed = 0
    broken: list[str] = []
    with duckdb.connect(str(dataset), read_only=True) as conn:
        zone = (document["anchor"] or {"timezone": "UTC"})["timezone"]
        conn.execute(f"SET TimeZone = '{zone}'")
        types = _column_types(conn)
        for table in document["tables"]:
            for column in table["columns"]:
                source = (table["name"], column["name"])
                for entry in column["references"] or ():
                    if entry["partial"]:
                        partial += 1
                        continue
                    if entry["column"] is None:
                        unkeyed += 1
                        continue
                    needed = [source, (entry["table"], entry["column"])]
                    if entry["when"] is not None:
                        needed.append((source[0], entry["when"]["column"]))
                    absent = [".".join(key) for key in needed if key not in types]
                    label = f"{'.'.join(source)} -> {entry}"
                    if absent:
                        broken.append(f"{label}: the dataset has no {absent}")
                        continue
                    values, orphans = _count_values(
                        conn, types, source, entry, "query" in table
                    )
                    if orphans:
                        broken.append(f"{label}: {orphans} of {values} have no row")
                    if values:
                        checked += 1
                    else:
                        empty += 1
    return ReferenceRows(
        checked=checked,
        empty=empty,
        partial=partial,
        unkeyed=unkeyed,
        broken=tuple(broken),
    )

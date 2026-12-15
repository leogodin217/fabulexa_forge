"""Rows with one column per type Arrow cannot carry, as a SELECT over
literals, for the tests of the reader, the writers and `compare`.

Each column holds four values by row version: versions 0, 1 and 2 are distinct
in every column, version 3 is NULL in every column. The texts are DuckDB's own
(`CAST(value AS VARCHAR)`), so a value read back compares with the text it was
written from.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import duckdb

from fabulexa_forge._sql import cast_to_declared_type, quote_identifier, sql_literal

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

_UUID_0 = "abcdef00-0000-4000-8000-000000000001"
_UUID_1 = "abcdef00-0000-4000-8000-000000000002"
_UUID_2 = "abcdef00-0000-4000-8000-000000000003"


@dataclass(frozen=True)
class TypedColumn:
    """One column of a type Arrow cannot carry."""

    name: str
    """The column's name."""
    sql_type: str
    """The type as DuckDB's DESCRIBE names it."""
    texts: tuple[str, str, str, None]
    """The DuckDB text of each row version's value."""


UUID_COLUMN = TypedColumn("a_uuid", "UUID", (_UUID_0, _UUID_1, _UUID_2, None))

HUGEINT_COLUMN = TypedColumn(
    "a_hugeint",
    "HUGEINT",
    (str(2**127 - 1), str(2**127 - 2), str(-(2**127)), None),
)
"""The type's maximum, its neighbour (the same DOUBLE) and its minimum."""

UHUGEINT_COLUMN = TypedColumn(
    "a_uhugeint", "UHUGEINT", (str(2**128 - 1), str(2**128 - 2), "0", None)
)
"""The type's maximum, its neighbour and its minimum."""

SCALAR_COLUMNS: tuple[TypedColumn, ...] = (
    UUID_COLUMN,
    HUGEINT_COLUMN,
    UHUGEINT_COLUMN,
    TypedColumn("a_bit", "BIT", ("0101", "101", "00000000101", None)),
    TypedColumn(
        "a_timetz",
        "TIME WITH TIME ZONE",
        ("12:00:00+05:30", "12:00:00-08", "23:59:59.25+00", None),
    ),
    TypedColumn("a_json", "JSON", ('{"a": [1, null]}', '"text"', "null", None)),
    TypedColumn(
        "an_enum",
        "ENUM('low', 'mid', 'it''s, high')",
        ("low", "it's, high", "mid", None),
    ),
)
"""The columns `compare` has a family for."""

NESTED_COLUMNS: tuple[TypedColumn, ...] = (
    TypedColumn("uuids", "UUID[]", (f"[{_UUID_0}, NULL]", f"[{_UUID_1}]", "[]", None)),
    TypedColumn("uhugeints", "UHUGEINT[]", (f"[{2**128 - 1}]", "[0, 1]", "[]", None)),
    TypedColumn(
        "a_struct",
        "STRUCT(u UUID, s VARCHAR)",
        (
            f"{{'u': {_UUID_0}, 's': 'a, b'}}",
            f"{{'u': {_UUID_1}, 's': NULL}}",
            "{'u': NULL, 's': 'NULL'}",
            None,
        ),
    ),
)
"""The columns outside every `compare` family."""

TYPED_COLUMNS = SCALAR_COLUMNS + NESTED_COLUMNS
"""Every column, SELECT order."""

ALL_VERSIONS: dict[int, int] = {0: 0, 1: 1, 2: 2, 3: 3}
"""Four rows, one per version."""


def typed_select(columns: Sequence[TypedColumn], versions: Mapping[int, int]) -> str:
    """A SELECT of a BIGINT `k` and `columns`, one row per key, ordered by `k`.

    Args:
        columns: The columns after `k`, in order.
        versions: Each row's `k` -> its version; empty selects no row.

    Returns:
        The SELECT; it reads no table.
    """
    heads = ["CAST(k AS BIGINT) AS k"]
    for column in columns:
        cases = " ".join(
            f"WHEN {version} THEN {sql_literal(text)}"
            for version, text in enumerate(column.texts)
            if text is not None
        )
        value = cast_to_declared_type(
            f"CASE version {cases} END", column.sql_type, try_cast=False
        )
        heads.append(f"{value} AS {quote_identifier(column.name)}")
    rows = ", ".join(f"({k}, {version})" for k, version in versions.items())
    source = f"(VALUES {rows})" if versions else "(SELECT 0 AS k, 0 AS version LIMIT 0)"
    return f"SELECT {', '.join(heads)} FROM {source} AS v(k, version) ORDER BY k"


def typed_texts(
    columns: Sequence[TypedColumn], versions: Mapping[int, int]
) -> list[tuple[str | None, ...]]:
    """`typed_select`'s rows, every value as its DuckDB text."""
    return [
        (str(k), *(column.texts[versions[k]] for column in columns))
        for k in sorted(versions)
    ]


def typed_schema(columns: Sequence[TypedColumn]) -> tuple[tuple[str, str], ...]:
    """`typed_select`'s (name, DuckDB type) pairs, SELECT order."""
    return (("k", "BIGINT"), *((column.name, column.sql_type) for column in columns))


def table_schema(database: Path, table: str) -> tuple[tuple[str, str], ...]:
    """A table's (name, DuckDB type) pairs as DuckDB describes it."""
    with duckdb.connect(str(database), read_only=True) as conn:
        rows = conn.execute(f"DESCRIBE {quote_identifier(table)}").fetchall()
    return tuple((str(row[0]), str(row[1])) for row in rows)


def table_texts(database: Path, table: str) -> list[tuple[str | None, ...]]:
    """A table's rows in stored order, every value as its DuckDB text."""
    with duckdb.connect(str(database), read_only=True) as conn:
        conn.execute("SET TimeZone = 'UTC'")
        return conn.execute(
            f"SELECT CAST(COLUMNS(*) AS VARCHAR) FROM {quote_identifier(table)}"
            " ORDER BY rowid"
        ).fetchall()

"""Typed carriage out of DuckDB: a query's result as Arrow, no column type lost.

Arrow returns some DuckDB types as another one (a `UUID` as text, a `HUGEINT`
as a decimal, a `BIT` as a blob), and some as bytes only DuckDB reads (a
`UHUGEINT`). A column of such a type is carried as its DuckDB text, its Arrow
field naming the type, and cast back where it is written; one holding a
`UNION` is refused, its text not saying which member a value is. Which types
those are is DuckDB's answer, never a list here.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Final, cast

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    import duckdb
    import pyarrow

from fabulexa_forge._sql import cast_to_declared_type, quote_identifier
from fabulexa_forge.reader.errors import SidecarStructureError

DUCKDB_TYPE_KEY: Final = "duckdb_type"
"""The Arrow field-metadata key naming the DuckDB type of a text-carried column."""


@lru_cache(maxsize=None)
def survives_arrow(sql_type: str) -> bool:
    """Whether a DuckDB type returns from Arrow as itself, its values readable.

    Asks DuckDB with a typed NULL, once per distinct type per process; forge
    holds no list of types. A type Arrow holds as bytes only DuckDB reads, at
    any depth, does not survive.

    Args:
        sql_type: A type name, as a sidecar or DuckDB's DESCRIBE states it.

    Returns:
        True when the type of a column read back from Arrow is the one it had
        and any Arrow reader can read its values.

    Raises:
        SidecarStructureError: `sql_type` is not a type name, or it does not
            survive and holds a UNION at any depth: its text does not say
            which member a value is, so it cannot be carried as text.
    """
    import duckdb
    import pyarrow as pa

    null = cast_to_declared_type("NULL", sql_type, try_cast=False)
    with duckdb.connect(":memory:") as conn:
        try:
            described = _describe(conn, f"SELECT {null} AS x", ())
        except duckdb.Error as exc:
            raise SidecarStructureError(
                f"declared column type {sql_type!r} is not a DuckDB type name: {exc}"
            ) from exc
        returned = conn.execute(f"SELECT {null} AS x").fetch_arrow_table()
        conn.register("_returned", returned)
        same_type = _describe(conn, "SELECT * FROM _returned", ()) == described
    held = list(_held_types(returned.schema.field(0).type))
    if same_type and not any(isinstance(each, pa.OpaqueType) for each in held):
        return True
    if any(pa.types.is_union(each) for each in held):
        raise SidecarStructureError(
            f"declared column type {sql_type!r} cannot be carried out of DuckDB:"
            " Arrow does not return it as itself, and it holds a UNION, whose"
            " text does not say which member a value is"
        )
    return False


def _held_types(arrow_type: "pyarrow.DataType") -> "Iterator[pyarrow.DataType]":
    """An Arrow type and every type nested in it, outermost first."""
    yield arrow_type
    for position in range(arrow_type.num_fields):
        yield from _held_types(arrow_type.field(position).type)


def is_text_carried(field: "pyarrow.Field") -> bool:
    """Whether an Arrow field holds the DuckDB text of a type Arrow cannot carry.

    Args:
        field: A field of a carried table.

    Returns:
        True when its metadata names the type under `DUCKDB_TYPE_KEY`.
    """
    return field.metadata is not None and DUCKDB_TYPE_KEY.encode() in field.metadata


@dataclass(frozen=True)
class CarriedTable:
    """A query's result that lost no column type on its way out of DuckDB."""

    data: "pyarrow.Table"
    """The rows in result order. A column Arrow cannot type holds its DuckDB
    text in a string field whose metadata entry `DUCKDB_TYPE_KEY` names the
    type; no other field has the entry."""
    types: tuple[tuple[str, str], ...]
    """Each column's (name, DuckDB type), in column order."""

    def restoring_select(self, relation: str) -> str:
        """The SELECT yielding every column in its original type.

        Args:
            relation: The name `data` is registered under, as SQL.

        Returns:
            `SELECT * FROM <relation>` when no column is text-carried, else
            the same columns in order with each text-carried one cast to its
            type.

        Raises:
            SidecarStructureError: A text-carried column's type is not a type
                name.
        """
        return _restoring_select(relation, self.data.schema)


def _restoring_select(relation: str, schema: "pyarrow.Schema") -> str:
    """`CarriedTable.restoring_select` over the schema of the rows `relation`
    names."""
    if not any(is_text_carried(field) for field in schema):
        return f"SELECT * FROM {relation}"
    return _casting_select(
        relation,
        [
            (
                field.name,
                field.metadata[DUCKDB_TYPE_KEY.encode()].decode()
                if is_text_carried(field)
                else None,
            )
            for field in schema
        ],
    )


@contextmanager
def typed_relation(
    conn: "duckdb.DuckDBPyConnection", name: str, table: "pyarrow.Table"
) -> "Iterator[None]":
    """`table` readable on `conn` as `name`, each column in its own DuckDB type;
    removed on exit.

    A table without a text-carried field is registered as it is. Otherwise
    `name` is a projection over the registered rows that casts each such field
    to the type its metadata names; the casts run as a statement reads them, so
    the rows are held once.

    Args:
        conn: The connection.
        name: The relation name, free on `conn`.
        table: The rows; a field with a DUCKDB_TYPE_KEY entry holds text of
            that type.

    Raises:
        SidecarStructureError: A named type is not written as a type name.
        duckdb.CatalogException: A named type is one DuckDB does not have
            (never so in a table `carry_query` returned).
    """
    if not any(is_text_carried(field) for field in table.schema):
        conn.register(name, table)
        try:
            yield
        finally:
            conn.unregister(name)
        return
    rows, view = f"{name}_text", quote_identifier(name)
    projection = _restoring_select(quote_identifier(rows), table.schema)
    conn.register(rows, table)
    try:
        conn.execute(f"CREATE TEMP VIEW {view} AS {projection}")
        try:
            yield
        finally:
            conn.execute(f"DROP VIEW {view}")
    finally:
        conn.unregister(rows)


def carry_query(
    conn: "duckdb.DuckDBPyConnection", sql: str, parameters: tuple[object, ...]
) -> CarriedTable:
    """Run a SELECT and carry its result with each column's DuckDB type.

    DESCRIBEs the statement, then runs it unchanged when every type survives
    Arrow; otherwise runs it under an outer SELECT that renders each lost
    column as VARCHAR, row order kept.

    Args:
        conn: The connection the statement runs on (an emit's, or the
            corrupter's working one).
        sql: A read-only SELECT.
        parameters: Positional bind parameters.

    Returns:
        The carried result.

    Raises:
        duckdb.Error: The statement fails, or DuckDB refuses to describe it.
        SidecarStructureError: A column's type cannot be carried
            (`survives_arrow`).
    """
    types = _describe(conn, sql, parameters)
    lost = [not survives_arrow(sql_type) for _, sql_type in types]
    if not any(lost):
        data = conn.execute(sql, list(parameters)).fetch_arrow_table()
        return CarriedTable(data=data, types=types)

    import pyarrow as pa

    # The newline ends a comment the statement may close with.
    carrying = _casting_select(
        f"({sql}\n)",
        [
            (name, "VARCHAR" if is_lost else None)
            for (name, _), is_lost in zip(types, lost, strict=True)
        ],
    )
    rendered = conn.execute(carrying, list(parameters)).fetch_arrow_table()
    schema = pa.schema(
        [
            field.with_metadata({DUCKDB_TYPE_KEY: sql_type}) if is_lost else field
            for field, (_, sql_type), is_lost in zip(
                rendered.schema, types, lost, strict=True
            )
        ]
    )
    return CarriedTable(
        data=pa.Table.from_arrays(rendered.columns, schema=schema), types=types
    )


def _describe(
    conn: "duckdb.DuckDBPyConnection", sql: str, parameters: tuple[object, ...]
) -> tuple[tuple[str, str], ...]:
    """Each output column's (name, DuckDB type) of a SELECT, in column order.

    Args:
        conn: The connection the statement would run on.
        sql: A read-only SELECT.
        parameters: Positional bind parameters.

    Returns:
        DuckDB's own DESCRIBE answer; the statement does not run.
    """
    rows = conn.execute(f"DESCRIBE {sql}", list(parameters)).fetchall()
    return tuple((cast(str, row[0]), cast(str, row[1])) for row in rows)


def _casting_select(source: str, columns: "Sequence[tuple[str, str | None]]") -> str:
    """A SELECT of every column of `source` by position, some of them cast.

    Positional aliases name the source's columns, so two columns whose names
    DuckDB holds equal stay distinct.

    Args:
        source: A relation name or parenthesized SELECT.
        columns: Each column's output name and the type to cast it to, None
            for a column taken as it is, in column order.

    Returns:
        The SELECT.

    Raises:
        SidecarStructureError: A type to cast to is not a type name.
    """
    aliases = [f'"c{position}"' for position in range(len(columns))]
    items: list[str] = []
    for alias, (name, sql_type) in zip(aliases, columns, strict=True):
        value = (
            alias
            if sql_type is None
            else cast_to_declared_type(alias, sql_type, try_cast=False)
        )
        items.append(f"{value} AS {quote_identifier(name)}")
    return (
        f'SELECT {", ".join(items)} FROM {source} AS "_carried"({", ".join(aliases)})'
    )

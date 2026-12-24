"""DuckDB writer for the dimensional exporter.

Materializes a QuerySpec's ordered parts to a DuckDB file via the Arrow path:
each part runs on its own and the first creates (or replaces, or upserts
into) the table, every later one is appended (or upserted) after it.
"""

from __future__ import annotations

from contextlib import ExitStack
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import duckdb as duckdb_mod

    from fabulexa_forge.exporters.query_spec import QuerySpec, TableKeys
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.reader.emit import Emit

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.reader.emit import configured_connection
from fabulexa_forge.writers.relation import WrittenRelation

# Bookkeeping schema version written to _export_meta.
_CURSOR_FORMAT_VERSION = 1


def enter_configured_file(
    stack: ExitStack, path: Path, label: str, error_type: type[Exception]
) -> "duckdb_mod.DuckDBPyConnection":
    """Open the DuckDB file `path` through `configured_connection`, held open
    (and its spill subdirectory kept) until `stack` closes.

    Args:
        stack: The exit stack that closes the connection.
        path: The DuckDB file to create or open read-write.
        label: What the file is to its writer or reader ("output",
            "warehouse"), named in the failure message.
        error_type: The exception raised when the file cannot be opened.

    Returns:
        The open connection.

    Raises:
        error_type: The file cannot be opened, reading `failed to open
            <label> DuckDB at <path>: <DuckDB's error>`, chained to DuckDB's
            error.
        RuntimeEnvironmentError: A FABULEXA_FORGE_DUCKDB_* variable carries a
            value the reader refuses.
    """
    try:
        return stack.enter_context(configured_connection(str(path)))
    except ExportRuntimeError as exc:
        cause = exc.__cause__
        raise error_type(f"failed to open {label} DuckDB at {path}: {cause}") from cause


def write_duckdb(
    emit: "Emit",
    queries: "Mapping[str, tuple[str, ...]]",
    output_path: Path,
    keys: "Mapping[str, TableKeys]",
) -> dict[str, WrittenRelation]:
    """Materialize each table's ordered parts into a new DuckDB file,
    declaring keys.

    The first part creates the table, each later part is appended after it.
    A table named in `keys` is created with explicit column DDL (names/types
    those of its first part's query) plus the declared PRIMARY KEY /
    UNIQUE constraints, then loaded by insert; a table absent from `keys`
    keeps the CREATE TABLE AS path.
    An empty mapping reproduces today's behavior exactly. The file is opened
    by `configured_connection`, under the reader's thread cap, memory limit and
    spill directory.

    Args:
        emit: The open (read-only) emit; queried via Emit.query_typed.
        queries: Mapping of output table name -> its ordered SELECTs
            (`QuerySpec.parts`).
        output_path: Output .duckdb file path to create.
        keys: Declared keys per table name; tables without declarations are
            simply absent. Names must be a subset of `queries`' names.

    Returns:
        Mapping of every table name -> its written relation (rows summed
        over its parts; 0 for an empty table).

    Raises:
        RuntimeEnvironmentError: A FABULEXA_FORGE_DUCKDB_* variable carries a
            value the reader refuses.
        ExportRuntimeError: DuckDB creation or table load fails — including
            a declared-constraint violation, reported naming the table.
        ValueError: `keys` names a table absent from `queries`.
    """
    unknown = set(keys) - set(queries)
    if unknown:
        raise ValueError(
            f"write_duckdb: keys names table(s) absent from queries: {sorted(unknown)}"
        )

    written: dict[str, WrittenRelation] = {}
    with ExitStack() as stack:
        out_conn = enter_configured_file(
            stack, output_path, "output", ExportRuntimeError
        )
        for table_name, parts in queries.items():
            try:
                written[table_name] = _create_from_parts(
                    out_conn, emit, table_name, parts, keys.get(table_name)
                )
            except Exception as exc:
                raise ExportRuntimeError(
                    f"failed to write table '{table_name}' to {output_path}: {exc}"
                ) from exc

    return written


def _ensure_bookkeeping_tables(conn: "duckdb_mod.DuckDBPyConnection") -> None:
    """Create _export_meta and _export_windows if they don't exist."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _export_meta (
            cursor_format_version INTEGER NOT NULL,
            fingerprint VARCHAR NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _export_windows (
            window_index INTEGER NOT NULL,
            label VARCHAR NOT NULL,
            start_ns BIGINT NOT NULL,
            end_ns BIGINT NOT NULL
        )
        """
    )


def _table_exists(conn: "duckdb_mod.DuckDBPyConnection", table_name: str) -> bool:
    """Return True if *table_name* exists in the warehouse catalog, whatever
    other database a caller's connection beside this one has attached."""
    rows = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables"
        " WHERE table_catalog = current_database() AND table_name = ?",
        [table_name],
    ).fetchone()
    return bool(rows and rows[0] > 0)


def _register_rows(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    sql: str,
) -> tuple[str, WrittenRelation]:
    """Run *sql* on *emit* and register its rows on *conn* as `_arrow_src`.

    Every statement that reads the rows reads the returned SELECT, never
    `_arrow_src` itself: it holds the text of a column Arrow cannot type.
    The caller unregisters `_arrow_src`.

    Returns:
        The SELECT yielding the rows in the query's own types, and the
        relation a write of every row materializes: the query's types under
        the names DuckDB gives a table made of them (it renames a column
        whose name differs from an earlier one's only in case).
    """
    carried = emit.query_typed(sql, ())
    conn.register("_arrow_src", carried.data)
    rows_select = carried.restoring_select("_arrow_src")
    described = conn.execute(f"DESCRIBE SELECT * FROM ({rows_select})").fetchall()
    columns = tuple(
        (str(row[0]), column_type)
        for row, (_, column_type) in zip(described, carried.types, strict=True)
    )
    return rows_select, WrittenRelation(
        row_count=int(carried.data.num_rows), columns=columns
    )


def _create_table_from_arrow(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    table_name: str,
    sql: str,
) -> WrittenRelation:
    """Create *table_name* from the carried result of *sql* on *emit*."""
    rows_select, written = _register_rows(conn, emit, sql)
    conn.execute(f"CREATE TABLE {quote_identifier(table_name)} AS {rows_select}")
    conn.unregister("_arrow_src")
    return written


def _quoted_column_list(columns: tuple[str, ...]) -> str:
    """Render a tuple of column names as a comma-separated quoted list."""
    return ", ".join(quote_identifier(column) for column in columns)


def _key_constraint_clauses(keys: "TableKeys") -> list[str]:
    """Render `TableKeys` as CREATE TABLE constraint clauses."""
    clauses = [f"PRIMARY KEY ({_quoted_column_list(keys.primary_key)})"]
    clauses.extend(f"UNIQUE ({_quoted_column_list(cols)})" for cols in keys.unique)
    return clauses


def _create_keyed_table_from_arrow(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    table_name: str,
    sql: str,
    keys: "TableKeys",
) -> WrittenRelation:
    """Create *table_name* with explicit column DDL plus declared constraints.

    Column names/types are the query's own; the row data is then loaded by
    insert.
    """
    rows_select, written = _register_rows(conn, emit, sql)
    try:
        column_defs = [
            f"{quote_identifier(name)} {column_type}"
            for name, column_type in written.columns
        ]
        ddl = ", ".join(column_defs + _key_constraint_clauses(keys))
        conn.execute(f"CREATE TABLE {quote_identifier(table_name)} ({ddl})")
        conn.execute(f"INSERT INTO {quote_identifier(table_name)} {rows_select}")
    finally:
        conn.unregister("_arrow_src")
    return written


def _append_rows_from_arrow(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    table_name: str,
    sql: str,
) -> WrittenRelation:
    """Append rows from the carried result of *sql* into existing *table_name*."""
    rows_select, written = _register_rows(conn, emit, sql)
    conn.execute(f"INSERT INTO {quote_identifier(table_name)} {rows_select}")
    conn.unregister("_arrow_src")
    return written


def _replace_table_from_arrow(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    table_name: str,
    sql: str,
) -> WrittenRelation:
    """Replace *table_name* contents with the carried result of *sql* on *emit*.

    The table must already exist (created on the first window).
    """
    rows_select, written = _register_rows(conn, emit, sql)
    conn.execute(f"DELETE FROM {quote_identifier(table_name)}")
    conn.execute(f"INSERT INTO {quote_identifier(table_name)} {rows_select}")
    conn.unregister("_arrow_src")
    return written


def _upsert_rows_from_arrow(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    table_name: str,
    sql: str,
    key: tuple[str, ...],
) -> WrittenRelation:
    """Reconcile existing *table_name* by *key* with the carried result of *sql*.

    Deletes every existing row whose key columns equal a relation row's —
    column-wise `IS NOT DISTINCT FROM`, so a NULL key component matches a
    NULL, the same identity the compile's multiset difference uses — then
    inserts the relation. The table must already exist (created on the
    first window). The returned row_count is the inserted relation's.
    """
    rows_select, written = _register_rows(conn, emit, sql)
    match = " AND ".join(
        f"t.{quote_identifier(c)} IS NOT DISTINCT FROM s.{quote_identifier(c)}"
        for c in key
    )
    conn.execute(
        f"DELETE FROM {quote_identifier(table_name)} AS t"
        f" USING ({rows_select}) AS s WHERE {match}"
    )
    conn.execute(f"INSERT INTO {quote_identifier(table_name)} {rows_select}")
    conn.unregister("_arrow_src")
    return written


def _write_parts(
    parts: tuple[str, ...],
    first: "Callable[[str], WrittenRelation]",
    rest: "Callable[[str], WrittenRelation]",
) -> WrittenRelation:
    """Write a table's ordered parts: `first` the first, `rest` each later one.

    Returns:
        The written relation: rows summed over the parts, the first part's
        columns.
    """
    written = first(parts[0])
    row_count = written.row_count + sum(rest(part).row_count for part in parts[1:])
    return WrittenRelation(row_count=row_count, columns=written.columns)


def _create_from_parts(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    table_name: str,
    parts: tuple[str, ...],
    keys: "TableKeys | None",
) -> WrittenRelation:
    """Create *table_name* from its first part (with *keys*' constraints
    when declared), then append every later part."""
    if keys is not None:
        first = partial(
            _create_keyed_table_from_arrow, conn, emit, table_name, keys=keys
        )
    else:
        first = partial(_create_table_from_arrow, conn, emit, table_name)
    return _write_parts(
        parts, first, partial(_append_rows_from_arrow, conn, emit, table_name)
    )


def _apply_spec(
    conn: "duckdb_mod.DuckDBPyConnection",
    emit: "Emit",
    spec: "QuerySpec",
) -> WrittenRelation:
    """Apply one QuerySpec to the warehouse connection within the active transaction.

    The spec's parts run one at a time, in order: 'create' and 'replace'
    write the first part as the whole table and append each later one;
    'append' appends each; 'upsert' reconciles each by key in turn (the
    compile admits an upsert only when the end-horizon key is unique across
    every part, so a later part never deletes an earlier part's rows). The
    written relation's row_count is rows written this window, summed over
    the parts (for 'replace', the full snapshot count; for 'upsert', the
    inserted delta — rows deleted by key are not reported).
    """
    exists = _table_exists(conn, spec.table_name)
    append = partial(_append_rows_from_arrow, conn, emit, spec.table_name)

    if not exists or spec.write_mode == "create":
        return _create_from_parts(conn, emit, spec.table_name, spec.parts, spec.keys)
    if spec.write_mode == "append":
        return _write_parts(spec.parts, append, append)
    if spec.write_mode == "upsert":
        assert spec.upsert_key is not None
        upsert = partial(
            _upsert_rows_from_arrow, conn, emit, spec.table_name, key=spec.upsert_key
        )
        return _write_parts(spec.parts, upsert, upsert)
    # write_mode == "replace"
    return _write_parts(
        spec.parts,
        partial(_replace_table_from_arrow, conn, emit, spec.table_name),
        append,
    )


def write_duckdb_window(
    emit: "Emit",
    specs: "list[QuerySpec]",
    output_path: Path,
    window: "Window",
    fingerprint: str | None,
) -> dict[str, WrittenRelation]:
    """Apply one window to the warehouse file in a single transaction.

    Create-if-missing: a fresh file gets each table created per its spec
    and _export_meta written (cursor_format_version, fingerprint). Every
    invocation, in one transaction: append / replace / upsert each spec per
    write_mode, insert the window's _export_windows row (window_index,
    label, start_ns, end_ns). Commit or roll back atomically — a failed
    window leaves the warehouse exactly as before.

    fingerprint=None is the explicit-range path: the file is a pure
    rendering — no _export_meta, no _export_windows row (the driver has
    already guaranteed a fresh output_path). _export_windows.window_index
    is therefore always non-NULL. The file is opened by `configured_connection`,
    under the reader's thread cap, memory limit and spill directory.

    Args:
        emit: The open (read-only) emit, queried via Emit.query_typed.
        specs: Windowed QuerySpecs from build_query_specs.
        output_path: The warehouse .duckdb file.
        window: The window being applied (logged with its label/bounds).
        fingerprint: Stored into _export_meta on creation; verified by the
            driver before this is called. None for an explicit range — no
            bookkeeping tables are written.

    Returns:
        Mapping of every spec's table_name -> its written relation (rows
        written this window, and its column types).

    Raises:
        RuntimeEnvironmentError: A FABULEXA_FORGE_DUCKDB_* variable carries a
            value the reader refuses.
        ExportRuntimeError: Connection, write, or commit failure (after
            rollback).
    """
    written_relations: dict[str, WrittenRelation] = {}
    with ExitStack() as stack:
        conn = enter_configured_file(
            stack, output_path, "warehouse", ExportRuntimeError
        )
        conn.begin()
        try:
            if fingerprint is not None:
                is_fresh = not _table_exists(conn, "_export_meta")
                _ensure_bookkeeping_tables(conn)
                if is_fresh:
                    conn.execute(
                        "INSERT INTO _export_meta VALUES (?, ?)",
                        [_CURSOR_FORMAT_VERSION, fingerprint],
                    )

            for spec in specs:
                written_relations[spec.table_name] = _apply_spec(conn, emit, spec)

            if fingerprint is not None:
                conn.execute(
                    "INSERT INTO _export_windows VALUES (?, ?, ?, ?)",
                    [window.index, window.label, window.start_ns, window.end_ns],
                )

        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            if isinstance(exc, ExportRuntimeError):
                raise
            raise ExportRuntimeError(
                f"write_duckdb_window failed for window '{window.label}': {exc}"
            ) from exc

        conn.commit()

    return written_relations

"""The base-emit writer: serializes a `CorruptState` to `run.duckdb` + a
regenerated `base.json`.

The one place in the package that *writes* base-format knowledge -- kept out
of the schema-agnostic `writers/` (the generic CSV/DuckDB serializers carry no
sidecar knowledge). Regenerating `base.json`'s `tables` array from the catalog
this module just wrote is what makes C2 hold by construction. See
`docs/architecture/corrupters.md` § The base-emit writer.
"""

from __future__ import annotations

import json
from contextlib import ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.touched import HISTORY_TABLE
from fabulexa_forge.corrupters.selection import build_canonical_order_clause
from fabulexa_forge.corrupters.state import corrupt_connection
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.reader.carriage import typed_relation

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    import duckdb

    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
    from fabulexa_forge.reader import CorruptionMark, OrphanKey

_SOURCE_RELATION = "_arrow_src"
"""The name a working table is readable under on the output connection while
`_write_table` writes it."""

_HistorySeriesCounts = dict[str, dict[str, dict[str, int]]]
"""A census `history_series` sub-block: {kind: {property: {"rows", "records"}}}."""


@dataclass(frozen=True)
class _WrittenTable:
    """One table's catalog + row count, read back from the just-written DuckDB."""

    columns: tuple[tuple[str, str], ...]
    """(column_name, duckdb_type) pairs, in the written catalog's own order."""
    rows: int
    """The row count actually written."""


def _count_history_series(conn: "duckdb.DuckDBPyConnection") -> _HistorySeriesCounts:
    """Count the written `history` table's rows and distinct `record_id`s per
    `(kind, property)` series, by the contract's `row_census` derivation.

    Only observed series appear (a series with zero rows is absent); `kind`,
    `record_id` and `property` are the contract's pinned `history` columns.

    Args:
        conn: The output connection, after every table is written.

    Returns:
        {kind: {property: {"records", "rows"}}}, keys in sorted order.
    """
    counted = conn.execute(
        "SELECT kind, property, count(*), count(DISTINCT record_id)"
        f" FROM {quote_identifier(HISTORY_TABLE)}"
        " GROUP BY kind, property ORDER BY kind, property"
    ).fetchall()
    series: _HistorySeriesCounts = {}
    for kind, prop, rows, records in counted:
        series.setdefault(kind, {})[prop] = {"records": records, "rows": rows}
    return series


def _build_row_census(
    census_branch: str,
    written: dict[str, _WrittenTable],
    history_series: _HistorySeriesCounts,
) -> dict[str, object]:
    """The output's `row_census` block, describing the rows just written.

    Args:
        census_branch: The sole branch's fork_path, the block's one key.
        written: Every written table's catalog + row count.
        history_series: The written history's series counts.

    Returns:
        {census_branch: {"history_series": ..., "table_rows": {table: rows}}},
        keys sorted at every level.
    """
    return {
        census_branch: {
            "history_series": history_series,
            "table_rows": {name: written[name].rows for name in sorted(written)},
        }
    }


def _write_table(
    conn: "duckdb.DuckDBPyConnection", table_name: str, working_table: "WorkingTable"
) -> None:
    """Create `table_name` on the output connection from a working table, its
    columns in `WorkingTable.spec` order and its rows in canonical content order.

    The working Arrow is read through `typed_relation` (each column in its own
    type) and sorted straight into the output table: no sorted copy is held
    outside DuckDB. The columns are the spec's (source order minus any dropped
    columns); the order is the selector's own canonical content order
    (`build_canonical_order_clause`), so the written row order is the
    identical pure function of content the selector imposes elsewhere (a
    `duplicate_rows` copy lands adjacent to its original).

    Args:
        conn: The output connection.
        table_name: The table to create, free on `conn`.
        working_table: The table's final in-flight state.
    """
    columns_sql = ", ".join(
        quote_identifier(col.name) for col in working_table.spec.columns
    )
    order_clause = build_canonical_order_clause(working_table)
    with typed_relation(conn, _SOURCE_RELATION, working_table.data):
        conn.execute(
            f"CREATE TABLE {quote_identifier(table_name)} AS SELECT {columns_sql}"
            f" FROM {quote_identifier(_SOURCE_RELATION)} {order_clause}"
        )


def _remove_partial_output(out_dir: "Path") -> None:
    """Best-effort removal of a failed write's partial emit files.

    A partially-written `run.duckdb` (or a dangling `base.json`) left behind
    by a failed write would trip the engine's refuses-to-overwrite guard on
    the next run with a misleading "existing emit" error; removing it keeps
    `out_dir` retryable. Removal errors are swallowed -- the original write
    failure is the error worth surfacing.

    Args:
        out_dir: The destination directory the failed write targeted.
    """
    for name in ("run.duckdb", "base.json"):
        try:
            (out_dir / name).unlink(missing_ok=True)
        except OSError:
            pass


def _write_run_duckdb(
    state: "CorruptState", out_dir: "Path", census_branch: str | None
) -> tuple[dict[str, _WrittenTable], dict[str, object] | None]:
    """Write every working table into a fresh `out_dir/run.duckdb`.

    Tables are written in `state.tables`' own order (the engine's
    materialization order, itself source-table order -- preserved by dict
    insertion order), each in working-schema column order and canonical
    content row order, each column in its own type (`_write_table`). The
    read-only source is never touched; this always opens a fresh output file,
    through `corrupt_connection` (the reader's thread cap, memory limit and spill
    directory, and corrupt's allocator flush thresholds).
    On any mid-write failure
    the partial `run.duckdb` is removed (best-effort) before the error
    propagates, so a retry into the same `out_dir` is not blocked by the
    engine's refuses-to-overwrite guard on a file no valid emit produced.
    When `census_branch` is set, the output's `row_census` is built from what
    was written, its history series counted on the same connection once every
    table is written.

    Args:
        state: The final working set after all operations.
        out_dir: Destination directory (already created by the caller).
        census_branch: The `row_census` key (the sole branch's fork_path), or
            None when the output carries no census.

    Returns:
        Per-table name, the catalog + row count read back from what was just
        written; and the output's `row_census` block (`_build_row_census`), or
        None when `census_branch` is None.

    Raises:
        ExportRuntimeError: Opening or writing the output DuckDB fails -- the
            writer failure domain, never the reader's `RunDatabaseError`.
        RuntimeEnvironmentError: A FABULEXA_FORGE_DUCKDB_* variable carries a
            value the reader refuses.
        duckdb.OutOfMemoryException: A statement runs out of memory; propagated
            unwrapped so `corrupt_emit` attaches the reader's sentence naming
            FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT.
    """
    import duckdb

    db_path = out_dir / "run.duckdb"
    stack = ExitStack()
    conn = stack.enter_context(corrupt_connection(str(db_path)))

    written: dict[str, _WrittenTable] = {}
    try:
        with stack:
            for table_name, working_table in state.tables.items():
                try:
                    _write_table(conn, table_name, working_table)
                    described = conn.execute(
                        f"DESCRIBE {quote_identifier(table_name)}"
                    ).fetchall()
                except duckdb.OutOfMemoryException:
                    raise
                except Exception as exc:
                    raise ExportRuntimeError(
                        f"failed to write table '{table_name}' to {db_path}: {exc}"
                    ) from exc
                written[table_name] = _WrittenTable(
                    columns=tuple((row[0], row[1]) for row in described),
                    rows=working_table.data.num_rows,
                )
            row_census: dict[str, object] | None = None
            if census_branch is not None:
                try:
                    row_census = _build_row_census(
                        census_branch, written, _count_history_series(conn)
                    )
                except duckdb.OutOfMemoryException:
                    raise
                except Exception as exc:
                    raise ExportRuntimeError(
                        "failed to count the written history series in"
                        f" {db_path}: {exc}"
                    ) from exc
    except BaseException:
        _remove_partial_output(out_dir)
        raise
    return written, row_census


_COLUMN_ATTRIBUTES: tuple[str, ...] = (
    "references",
    "history_tracked",
    "temporal_class",
    "description",
    "unit",
    "time",
    "min",
    "max",
    "immutable",
    "required",
    "may_be_emptied",
    "extra_data",
    "engine_written",
    "references_kind_column",
    "ids_of_kind_in",
)
"""The `ColumnSpec` attribute names `_build_table_entry` forwards verbatim,
in `base.json` `tables[].columns[]` field order. `references_kinds` is not
among them: it renders as its sorted list (`_build_table_entry`)."""

_TABLE_ATTRIBUTES: tuple[str, ...] = (
    "record_kind",
    "property",
    "description",
    "engine_owned",
    "engine_written",
)
"""The optional `TableSpec` attribute names `_build_table_entry` forwards
verbatim onto the `tables[]` entry."""


def _build_table_entry(
    table_name: str, working_table: "WorkingTable", written: _WrittenTable
) -> dict[str, object]:
    """Rebuild one table's `base.json` `tables[]` entry.

    `{name, type}` per column, and `rows`, come from `written` (the catalog
    and row count just written); `references` / `history_tracked` /
    `temporal_class` / `description` / `unit` / `time` / `min` / `max` /
    `immutable` / `required` / `may_be_emptied` / `extra_data` / `engine_written` /
    `references_kind_column` / `ids_of_kind_in` come from the matching
    `WorkingTable.spec` `ColumnSpec`, joined by post-drift name, and
    `references_kinds` as its sorted list -- so a renamed or retyped column
    carries them on its relabeled spec, and a dropped column drops them (it is
    simply absent from `written.columns`).
    Each attribute is declared verbatim when the spec carries it and left
    absent otherwise -- never emitted as `null`, never invented for a column
    that carries neither, never re-looked-up from the source sidecar.
    Table-level `category` / `record_kind` / `property` come from
    `working_table.spec` (C1/C3 require them); `description`, `engine_owned`
    and `engine_written` forward the same way when carried.

    Args:
        table_name: The table's (unchanged) name.
        working_table: The table's final in-flight state.
        written: The catalog + row count `_write_run_duckdb` read back for
            this table.

    Returns:
        One `base.json` `tables[]` entry.
    """
    spec = working_table.spec
    columns_by_name = {col.name: col for col in spec.columns}
    columns: list[dict[str, object]] = []
    for name, duckdb_type in written.columns:
        col_spec = columns_by_name[name]
        column_entry: dict[str, object] = {"name": name, "type": duckdb_type}
        for attribute in _COLUMN_ATTRIBUTES:
            value = getattr(col_spec, attribute)
            if value is not None:
                column_entry[attribute] = value
        if col_spec.references_kinds is not None:
            column_entry["references_kinds"] = sorted(col_spec.references_kinds)
        columns.append(column_entry)

    entry: dict[str, object] = {
        "name": table_name,
        "category": spec.category,
        "columns": columns,
        "rows": written.rows,
    }
    for attribute in _TABLE_ATTRIBUTES:
        value = getattr(spec, attribute)
        if value is not None:
            entry[attribute] = value
    return entry


def _render_orphan_key(key: "OrphanKey") -> dict[str, object]:
    """One orphan key as its `orphan_keys` object: kind, record_id and
    record_index, plus presentation_id when not None."""
    rendered: dict[str, object] = {
        "kind": key.kind,
        "record_id": key.record_id,
        "record_index": key.record_index,
    }
    if key.presentation_id is not None:
        rendered["presentation_id"] = key.presentation_id
    return rendered


def _render_mark(mark: "CorruptionMark") -> dict[str, object]:
    """One mark as its `forge_corruption` entry: code_version and
    config_fingerprint, plus `orphan_keys` (in tuple order) when the mark's
    keys are not None -- so a carried entry without the member stays without
    it, and `()` renders as `[]`."""
    entry: dict[str, object] = {
        "code_version": mark.code_version,
        "config_fingerprint": mark.config_fingerprint,
    }
    if mark.orphan_keys is not None:
        entry["orphan_keys"] = [_render_orphan_key(key) for key in mark.orphan_keys]
    return entry


def write_base_emit(
    state: "CorruptState",
    source_sidecar_raw: "Mapping[str, object]",
    out_dir: "Path",
    marks: "tuple[CorruptionMark, ...]",
    census_branch: str | None,
) -> None:
    """Serialize the working set to run.duckdb + a regenerated base.json.

    Writes each WorkingTable from its Arrow table into a fresh output DuckDB (the input
    emit stays read-only) in source table order, working-schema column order, and
    canonical content row order, then rebuilds base.json's `tables` array from the
    written catalog -- per-table `rows` and per-column `{name, type}` read back from
    what was just written; the table-level `category` / `record_kind` / `property` /
    `description` / `engine_owned` / `engine_written` carried from each
    `WorkingTable.spec` (C1/C3 require the first three; the rest forward when
    carried); per-column `references` / `history_tracked` / `temporal_class` /
    `description` / `unit` / `time` / `min` / `max` / `immutable` / `required` /
    `may_be_emptied` / `extra_data` / `engine_written` / `references_kinds`
    (sorted) / `references_kind_column` / `ids_of_kind_in` read from each column's
    `WorkingTable.spec` `ColumnSpec` (joined to the written catalog by post-drift
    name, so they follow a rename and drop with a drop) -- never re-looked-up from
    the source sidecar by name. Two further top-level members are not copied
    from the source: `forge_corruption`, `marks` rendered as a list of
    {code_version, config_fingerprint} objects in tuple order, each plus its
    `orphan_keys` list when the mark's keys are not None (`_render_mark`); and
    `row_census`, recomputed from the database just written when `census_branch` is
    not None ({census_branch: {"table_rows": {table: rows} for every written table,
    "history_series": {kind: {property: {"rows", "records"}}} over the written
    history's rows and distinct record_ids per (kind, property), series with zero
    rows absent}}, keys sorted at every level) and absent when it is None. Every
    other top-level sidecar field -- including `enum_domains` and the `types`
    registry -- is copied verbatim from `source_sidecar_raw`. Regenerating the
    sidecar from the written catalog makes C2 hold by construction; untouched
    structural columns make C3/C4/C5 hold; the copied `branches` makes C8 hold. On
    any failure after output files start being written, the partial `run.duckdb` /
    `base.json` are removed (best-effort) before the error propagates, so a retry
    into the same `out_dir` is not blocked by the engine's refuses-to-overwrite
    guard.

    Args:
        state: The final working set after all operations.
        source_sidecar_raw: The source sidecar's raw mapping (Sidecar.raw), for the
            verbatim top-level fields.
        out_dir: Destination directory (created if absent).
        marks: Every corrupt run that produced the output, oldest first; non-empty.
        census_branch: The sole branch's fork_path when the source carries a
            row_census; None when it carries none.

    Raises:
        ExportRuntimeError: Opening or writing the output run.duckdb / base.json fails
            (the writer failure domain, as with write_duckdb -- not the reader's
            RunDatabaseError).
        duckdb.OutOfMemoryException: Writing run.duckdb runs out of memory
            (`_write_run_duckdb`; `corrupt_emit` attaches the reader's sentence).
    """
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ExportRuntimeError(
            f"failed to create output directory {out_dir}: {exc}"
        ) from exc

    written, row_census = _write_run_duckdb(state, out_dir, census_branch)

    try:
        tables_entries = [
            _build_table_entry(table_name, working_table, written[table_name])
            for table_name, working_table in state.tables.items()
        ]
        sidecar = dict(source_sidecar_raw)
        sidecar["tables"] = tables_entries
        sidecar["forge_corruption"] = [_render_mark(mark) for mark in marks]
        sidecar.pop("row_census", None)
        if row_census is not None:
            sidecar["row_census"] = row_census

        base_json_path = out_dir / "base.json"
        try:
            base_json_path.write_text(
                json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            raise ExportRuntimeError(
                f"failed to write {base_json_path}: {exc}"
            ) from exc
    except BaseException:
        # The run.duckdb just written is only half an emit without its sidecar;
        # remove it so a retry into the same out_dir is not refused.
        _remove_partial_output(out_dir)
        raise

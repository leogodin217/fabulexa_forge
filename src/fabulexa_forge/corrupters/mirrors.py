"""Set-based mirrors of the impact predicates the corrupter operations evaluate.

Each mirror takes the keys of every subject one operation touched, as an Arrow
table, and answers for all of them with a fixed number of statements on the
run's working connection, whatever the key count: the C6 anchor of each series
(and its latest row, unbounded by `slice_at`), its round-trip verdict, its
presence in `history`, its genesis row (C13), and the converse C11 count of
each `(kind, property)` pair. The operations' rule tables consume the answers
per key. `c6_failures`, `c13_genesis_failures` and `pairs_present` are the
check-exact predicates the impact oracles (`corrupters/impact/`) build on:
each answers as `validate` does, skips and NULL handling included. See
`docs/architecture/pending/corrupters-over-declared-types.md` § Corrupt at scale
(Decision 3).

The key adapters at the end of the module convert between the operations'
Python keys (`SeriesKey`, `PairKey`, O(touched)) and the mirrors' Arrow tables.
"""

from __future__ import annotations

import itertools
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING

import numpy as np
import pyarrow as pa

from fabulexa_forge.corrupters.operations._impact import (
    is_round_trippable_type,
    require_history_columns,
    with_ordinal_column,
)
from fabulexa_forge.corrupters.selection import (
    build_canonical_order_clause,
    build_predicate_clause,
)
from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader.conformance import to_csv_text
from fabulexa_forge.reader.records_columns import REF_KIND_PREFIX

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence

    import duckdb

    from fabulexa_forge.corrupters.operations._impact import PairKey, SeriesKey
    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
    from fabulexa_forge.reader.sidecar import ColumnSpec

_SERIES_SCHEMA = pa.schema(
    [("kind", pa.string()), ("record_id", pa.string()), ("property", pa.string())]
)
"""A series key table's columns: one row per `(kind, record_id, property)`."""

_PAIR_SCHEMA = pa.schema([("kind", pa.string()), ("property", pa.string())])
"""A pair key table's columns: one row per `(kind, property)`."""

_SERIES_COLUMNS = '"kind", "record_id", "property"'

_ROW_COLUMN = "__row__"
"""The physical-index tag a registered table carries through a statement."""

UNIT_COLUMN = "__unit__"
"""Each input series' (or unit's) ordinal scratch column, ordering a
statement's result by input position (`series_timelines`, `freeze_series`)."""

_relation_numbers = itertools.count()
"""Numbers each mirror relation's run-unique `m<n>` name."""


@contextmanager
def _registered(conn: "duckdb.DuckDBPyConnection", table: pa.Table) -> "Iterator[str]":
    """Register `table` on `conn` under a fresh, process-unique `m<n>` name,
    yield the name, unregister on exit."""
    name = f"m{next(_relation_numbers)}"
    conn.register(name, table)
    try:
        yield name
    finally:
        conn.unregister(name)


def _series_join(left: str, right: str) -> str:
    """The equality of two aliases' series columns."""
    return " AND ".join(
        f'{left}."{column}" = {right}."{column}"' for column in _SERIES_SCHEMA.names
    )


def _latest_row_sql(history: str, series: str, up_to_slice: bool) -> str:
    """The latest row of each series of relation `series` over relation
    `history` on `fork_path = ?`: the greatest `sim_time` -- at or before
    `slice_at` when `up_to_slice` (C6's anchor) -- ties by `value DESC`.
    Parameters: fork_path, then slice_at when `up_to_slice`."""
    bound = ' AND h."sim_time" <= ?' if up_to_slice else ""
    return (
        f'SELECT {_SERIES_COLUMNS}, "sim_time", "value" FROM ('
        f' SELECT h."kind", h."record_id", h."property", h."sim_time", h."value",'
        ' row_number() OVER (PARTITION BY h."kind", h."record_id", h."property"'
        f' ORDER BY h."sim_time" DESC, h."value" DESC) AS rank_'
        f" FROM {history} AS h"
        f" JOIN (SELECT DISTINCT {_SERIES_COLUMNS} FROM {series}) AS s"
        f" ON {_series_join('h', 's')}"
        f' WHERE h."fork_path" = ?{bound}'
        ") WHERE rank_ = 1"
    )


def _anchor_sql(history: str, series: str) -> str:
    """The C6 anchor of each series of relation `series` over relation
    `history`. Parameters: fork_path, slice_at."""
    return _latest_row_sql(history, series, up_to_slice=True)


def series_anchors(
    conn: "duckdb.DuckDBPyConnection",
    history: pa.Table,
    fork_path: str,
    slice_at: int,
    series: pa.Table,
) -> pa.Table:
    """C6's anchor of each series: the row with the greatest sim_time <= slice_at,
    ties by value DESC -- `_check_c6`'s selection.

    Args:
        conn: The working connection.
        history: The `history` content to read (operation-start or current).
        fork_path: The sole branch.
        slice_at: The branch's slice instant.
        series: Columns kind, record_id, property; one row per series.

    Returns:
        Columns kind, record_id, property, sim_time, value; one row per input series
        that has a row at or before slice_at; a series with none is absent.

    Raises:
        CorruptError: `history` lacks any of the six contract-pinned history
            columns -- an engine-invariant breach, not a config error.
    """
    require_history_columns(history)
    with (
        _registered(conn, history) as history_relation,
        _registered(conn, series) as series_relation,
    ):
        sql = _anchor_sql(history_relation, series_relation)
        anchors: pa.Table = conn.execute(sql, [fork_path, slice_at]).fetch_arrow_table()
    return anchors


def series_latest(
    conn: "duckdb.DuckDBPyConnection",
    history: pa.Table,
    fork_path: str,
    series: pa.Table,
) -> pa.Table:
    """Each series' latest `history` row: the greatest sim_time, ties by value
    DESC, never bounded by `slice_at` (`schema_drift`'s retype comparison, a
    sound over-declaration).

    Args:
        conn: The working connection.
        history: The `history` content to read.
        fork_path: The sole branch.
        series: Columns kind, record_id, property; duplicates allowed.

    Returns:
        Columns kind, record_id, property, sim_time, value; one row per
        distinct input series with any row on `fork_path`.

    Raises:
        CorruptError: `history` lacks any of the six contract-pinned history
            columns -- an engine-invariant breach, not a config error.
    """
    require_history_columns(history)
    with (
        _registered(conn, history) as history_relation,
        _registered(conn, series) as series_relation,
    ):
        sql = _latest_row_sql(history_relation, series_relation, up_to_slice=False)
        latest: pa.Table = conn.execute(sql, [fork_path]).fetch_arrow_table()
    return latest


def _prop_spec(
    state: "CorruptState", kind: str, property_name: str
) -> "ColumnSpec | None":
    """The current spec of `records__<kind>`'s `prop__<property_name>` column,
    or None when the table or the column is absent from the working set."""
    records_working = state.tables.get(f"records__{kind}")
    if records_working is None:
        return None
    prop_column = f"prop__{property_name}"
    return next(
        (col for col in records_working.spec.columns if col.name == prop_column), None
    )


def _series_of_pairs(
    series: pa.Table, pairs: "Collection[tuple[str, str]]"
) -> pa.Table:
    """The rows of `series` whose `(kind, property)` is in `pairs`, in
    `series`' order."""
    return series.filter(
        pa.array(
            [
                (kind, property_name) in pairs
                for kind, _record_id, property_name in _series_rows(series)
            ],
            type=pa.bool_(),
        )
    )


def _series_rows(series: pa.Table) -> "Iterator[tuple[str, str, str]]":
    """`series`' rows as `(kind, record_id, property)` tuples."""
    return zip(
        series.column("kind").to_pylist(),
        series.column("record_id").to_pylist(),
        series.column("property").to_pylist(),
    )


def _anchored_records_rows(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    slice_at: int,
    checked: pa.Table,
) -> list[tuple[str, str, str, object, int | None]]:
    """Each checked series' C6 anchor joined to every `fork_path` row of
    `records__<kind>` carrying its record_id, in one statement.

    Args:
        conn: The working connection.
        state: The working set; carries `history` (its columns checked) and
            `records__<kind>` for every kind of `checked`.
        fork_path: The sole branch.
        slice_at: The branch's slice instant.
        checked: Columns kind, record_id, property; non-empty.

    Returns:
        `(kind, record_id, property, anchor value, records row)` per anchored
        series and matching records row; the row is the records table's
        physical index, None for a series no records row carries.
    """
    history_working = state.tables["history"]
    kinds = sorted(set(checked.column("kind").to_pylist()))
    with ExitStack() as stack:
        history_relation = stack.enter_context(_registered(conn, history_working.data))
        series_relation = stack.enter_context(_registered(conn, checked))
        branches: list[str] = []
        params: list[object] = [fork_path, slice_at]
        for kind in kinds:
            records_relation = stack.enter_context(
                _registered(
                    conn,
                    with_ordinal_column(
                        state.tables[f"records__{kind}"].data, _ROW_COLUMN
                    ),
                )
            )
            branches.append(
                f'SELECT a."kind", a."record_id", a."property", a."value",'
                f" r.{_ROW_COLUMN} FROM anchors AS a LEFT JOIN {records_relation} AS r"
                f' ON r."fork_path" = ? AND r."record_id" = a."record_id"'
                f' WHERE a."kind" = ?'
            )
            params.extend([fork_path, kind])
        sql = (
            f"WITH anchors AS ({_anchor_sql(history_relation, series_relation)}) "
            + " UNION ALL ".join(branches)
        )
        rows: list[tuple[str, str, str, object, int | None]] = conn.execute(
            sql, params
        ).fetchall()
    return rows


def round_trip_failures(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    slice_at: int,
    series: pa.Table,
) -> pa.Table:
    """The input series C6 fails on the current working state, mirroring
    `_check_c6` gate for gate: kind, record_id, property.

    A series can fail only when `records__<kind>` carries a round-trippable
    `prop__<property>` column (per the current spec) and the series has an
    anchor; it then fails when no records row carries its record_id, or when
    any such row's cell is NULL or does not re-encode to the anchor's value.
    One statement: each checked series' anchor joined to every matching
    records row's physical index; the cells are re-encoded with C6's codec.

    Args:
        conn: The working connection.
        state: The working set, as of after the calling operation.
        fork_path: The sole branch.
        slice_at: The branch's slice instant.
        series: Columns kind, record_id, property; one row per series.

    Returns:
        The failing series' kind, record_id, property.

    Raises:
        CorruptError: The working set carries no `history` table -- an
            engine-invariant breach, not a config error.
    """
    history_working = state.tables.get("history")
    if history_working is None:
        raise CorruptError(
            "round_trip_failures: working set carries no 'history' table"
        )
    require_history_columns(history_working.data)
    specs: dict[tuple[str, str], ColumnSpec] = {}
    for kind, _record_id, property_name in _series_rows(series):
        col_spec = _prop_spec(state, kind, property_name)
        if col_spec is not None and is_round_trippable_type(col_spec.type):
            specs[(kind, property_name)] = col_spec
    checked = _series_of_pairs(series, specs.keys())
    if checked.num_rows == 0:
        return _SERIES_SCHEMA.empty_table()
    failed: set[tuple[str, str, str]] = set()
    rows = _anchored_records_rows(conn, state, fork_path, slice_at, checked)
    for kind, record_id, property_name, anchor_value, records_row in rows:
        if records_row is None:
            failed.add((kind, record_id, property_name))
            continue
        col_spec = specs[(kind, property_name)]
        cell: object = (
            state.tables[f"records__{kind}"]
            .data.column(col_spec.name)[records_row]
            .as_py()
        )
        if cell is None or anchor_value != to_csv_text(cell, col_spec.type):
            failed.add((kind, record_id, property_name))
    return _series_table_of_rows(sorted(failed))


def _c6_cells(
    state: "CorruptState", kind: str, property_name: str
) -> tuple[tuple[str, ...], str] | None:
    """The records cells `_check_c6` compares a `(kind, property)` series
    against, and the codec type it encodes them with; None when `_check_c6`
    skips the series.

    The cell is `prop__<property>` at its column type, or, for an any-kind
    reference (its entry carries references_kind_column), `ref_kind__<p>`
    and `prop__<p>` joined as `<kind>:<id>` text. Skipped: no records table,
    no `prop__<property>` column, a type C6 does not round-trip, or an
    any-kind reference without its `ref_kind__<p>` column.
    """
    col_spec = _prop_spec(state, kind, property_name)
    if col_spec is None or not is_round_trippable_type(col_spec.type):
        return None
    if col_spec.references_kind_column is None:
        return (col_spec.name,), col_spec.type
    kind_column = REF_KIND_PREFIX + property_name
    names = {col.name for col in state.tables[f"records__{kind}"].spec.columns}
    if kind_column not in names:
        return None
    return (kind_column, col_spec.name), "VARCHAR"


def _c6_cell_value(data: pa.Table, columns: "Sequence[str]", row: int) -> object:
    """A records row's C6 cell: the one column's value, or the any-kind
    `<kind>:<id>` text (NULL when either part is NULL, as SQL's `||`)."""
    values = [data.column(name)[row].as_py() for name in columns]
    if len(values) == 1:
        return values[0]
    if any(value is None for value in values):
        return None
    return ":".join(str(value) for value in values)


def _c6_round_trips(anchor_value: object, cell: object, codec_type: str) -> bool:
    """`_check_c6`'s verdict for one anchor against one records cell: NULL
    against NULL passes, NULL against a value fails, else the cell's codec
    text must equal the anchor."""
    if anchor_value is None or cell is None:
        return anchor_value is None and cell is None
    return to_csv_text(cell, codec_type) == anchor_value


def c6_failures(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    slice_at: int,
    series: pa.Table,
) -> pa.Table:
    """The input series `_check_c6` fails on the current working state, gate
    for gate: kind, record_id, property.

    A series is checked when the working set carries `history` and
    `_c6_cells` names its cells; with an anchor (its latest row at or before
    `slice_at`, ties by value DESC) it fails when no `fork_path` records row
    carries its record_id, or when any such row's cell does not round-trip
    the anchor (NULL against NULL passes). One statement.

    Args:
        conn: The working connection.
        state: The working set, as of after the calling operation.
        fork_path: The sole branch.
        slice_at: The branch's slice instant.
        series: Columns kind, record_id, property; repeats allowed.

    Returns:
        The failing series' kind, record_id, property, sorted.
    """
    if "history" not in state.tables:
        return _SERIES_SCHEMA.empty_table()
    cells: dict[tuple[str, str], tuple[tuple[str, ...], str]] = {}
    for kind, property_name in pair_key_set(series):
        found = _c6_cells(state, kind, property_name)
        if found is not None:
            cells[(kind, property_name)] = found
    checked = _series_of_pairs(series, cells.keys())
    if checked.num_rows == 0:
        return _SERIES_SCHEMA.empty_table()
    require_history_columns(state.tables["history"].data)
    failed: set[tuple[str, str, str]] = set()
    rows = _anchored_records_rows(conn, state, fork_path, slice_at, checked)
    for kind, record_id, property_name, anchor_value, records_row in rows:
        columns, codec_type = cells[(kind, property_name)]
        if records_row is None or not _c6_round_trips(
            anchor_value,
            _c6_cell_value(state.tables[f"records__{kind}"].data, columns, records_row),
            codec_type,
        ):
            failed.add((kind, record_id, property_name))
    return _series_table_of_rows(sorted(failed))


def series_present(
    conn: "duckdb.DuckDBPyConnection",
    history: pa.Table | None,
    fork_path: str,
    series: pa.Table,
) -> pa.Table:
    """The input series with at least one `history` row; empty when history
    is None.

    Existence only, never bounded by `slice_at`.

    Args:
        conn: The working connection.
        history: The working `history` content, or None when the emit carries
            no `history` table.
        fork_path: The sole branch.
        series: Columns kind, record_id, property; one row per series.

    Returns:
        The present series' kind, record_id, property.
    """
    if history is None:
        return _SERIES_SCHEMA.empty_table()
    with (
        _registered(conn, history) as history_relation,
        _registered(conn, series) as series_relation,
    ):
        sql = (
            f"SELECT DISTINCT {_SERIES_COLUMNS} FROM {series_relation} AS s"
            f" WHERE EXISTS (SELECT 1 FROM {history_relation} AS h"
            f' WHERE h."fork_path" = ? AND {_series_join("h", "s")})'
            f" ORDER BY {_SERIES_COLUMNS}"
        )
        present: pa.Table = conn.execute(sql, [fork_path]).fetch_arrow_table()
    return present


def _carries_genesis_columns(records_data: pa.Table) -> bool:
    """Whether a records table carries `record_id` and `created_sim_time` --
    the columns `_check_c13_genesis` skips (not fails) a table without."""
    names = set(records_data.schema.names)
    return "record_id" in names and "created_sim_time" in names


def _genesis_row_absent_sql(history: str | None, outer: str, records: str) -> str:
    """The condition that `history` carries no row for `outer`'s kind and
    property and `records`' record_id at the record's `created_sim_time`; TRUE
    when there is no `history`. Parameter (when `history` is set): fork_path."""
    if history is None:
        return "TRUE"
    return (
        f"NOT EXISTS (SELECT 1 FROM {history} AS h"
        f' WHERE h."fork_path" = ? AND h."kind" = {outer}."kind"'
        f' AND h."property" = {outer}."property"'
        f' AND h."record_id" = {records}."record_id"'
        f' AND h."sim_time" = {records}."created_sim_time")'
    )


def genesis_missing(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    series: pa.Table,
) -> pa.Table:
    """The input series whose record lacks its genesis row, mirroring
    `_check_c13_genesis` per series: kind, record_id, property.

    A series is checked only when `records__<kind>` carries a
    `history_tracked: true`, round-trippable `prop__<property>` column (per the
    current spec) and the `record_id` / `created_sim_time` columns; its record's
    `created_sim_time` is its first records row's on `fork_path` in physical
    order, and a record that is absent or whose `created_sim_time` is NULL
    cannot fail. One statement.

    Args:
        conn: The working connection.
        state: The working set, as of after the calling operation.
        fork_path: The sole branch.
        series: Columns kind, record_id, property; one row per series.

    Returns:
        The series lacking their genesis history row.
    """
    eligible: set[tuple[str, str]] = set()
    for kind, _record_id, property_name in _series_rows(series):
        col_spec = _prop_spec(state, kind, property_name)
        if (
            col_spec is not None
            and col_spec.history_tracked is True
            and is_round_trippable_type(col_spec.type)
            and _carries_genesis_columns(state.tables[f"records__{kind}"].data)
        ):
            eligible.add((kind, property_name))
    checked = _series_of_pairs(series, eligible)
    if checked.num_rows == 0:
        return _SERIES_SCHEMA.empty_table()
    history_working = state.tables.get("history")
    with ExitStack() as stack:
        history_relation = (
            None
            if history_working is None
            else stack.enter_context(_registered(conn, history_working.data))
        )
        series_relation = stack.enter_context(_registered(conn, checked))
        branches: list[str] = []
        params: list[object] = []
        for kind in sorted({kind for kind, _property in eligible}):
            records_relation = stack.enter_context(
                _registered(
                    conn,
                    with_ordinal_column(
                        state.tables[f"records__{kind}"].data, _ROW_COLUMN
                    ),
                )
            )
            branches.append(
                f'SELECT s."kind", s."record_id", s."property"'
                f" FROM {series_relation} AS s"
                ' JOIN (SELECT "record_id", "created_sim_time" FROM'
                ' (SELECT "record_id", "created_sim_time", row_number() OVER'
                f' (PARTITION BY "record_id" ORDER BY {_ROW_COLUMN}) AS rank_'
                f' FROM {records_relation} WHERE "fork_path" = ?) WHERE rank_ = 1)'
                ' AS c ON c."record_id" = s."record_id"'
                ' WHERE s."kind" = ? AND c."created_sim_time" IS NOT NULL'
                f" AND {_genesis_row_absent_sql(history_relation, 's', 'c')}"
            )
            params.extend([fork_path, kind])
            if history_relation is not None:
                params.append(fork_path)
        sql = (
            f"SELECT DISTINCT * FROM ({' UNION ALL '.join(branches)})"
            f" ORDER BY {_SERIES_COLUMNS}"
        )
        missing: pa.Table = conn.execute(sql, params).fetch_arrow_table()
    return missing


def properties_missing_genesis(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    fork_path: str,
    pairs: pa.Table,
) -> pa.Table:
    """The input (kind, property) pairs with any record lacking its genesis
    row -- C13's genesis clause over a whole `(kind, property)`.

    Reads `records__<kind>` and `history` from `state`; applies no
    flagged-column gate (the caller does, as today). A pair whose records table
    lacks `record_id` / `created_sim_time` cannot fail. One statement.

    Args:
        conn: The working connection.
        state: The working set; carries `records__<kind>` for every input kind.
        fork_path: The sole branch.
        pairs: Columns kind, property; one row per pair.

    Returns:
        The pairs some `fork_path` record of whose kind has no `history` row for
        the property at its own `created_sim_time`: kind, property.
    """
    kinds = sorted(
        kind
        for kind in set(pairs.column("kind").to_pylist())
        if _carries_genesis_columns(state.tables[f"records__{kind}"].data)
    )
    if not kinds:
        return _PAIR_SCHEMA.empty_table()
    history_working = state.tables.get("history")
    with ExitStack() as stack:
        history_relation = (
            None
            if history_working is None
            else stack.enter_context(_registered(conn, history_working.data))
        )
        pairs_relation = stack.enter_context(_registered(conn, pairs))
        branches: list[str] = []
        params: list[object] = []
        for kind in kinds:
            records_relation = stack.enter_context(
                _registered(conn, state.tables[f"records__{kind}"].data)
            )
            branches.append(
                f'SELECT p."kind", p."property" FROM {pairs_relation} AS p'
                f' WHERE p."kind" = ? AND EXISTS (SELECT 1 FROM {records_relation}'
                ' AS r WHERE r."fork_path" = ?'
                f" AND {_genesis_row_absent_sql(history_relation, 'p', 'r')})"
            )
            params.extend([kind, fork_path])
            if history_relation is not None:
                params.append(fork_path)
        sql = (
            f"SELECT DISTINCT * FROM ({' UNION ALL '.join(branches)})"
            ' ORDER BY "kind", "property"'
        )
        missing: pa.Table = conn.execute(sql, params).fetch_arrow_table()
    return missing


_GENESIS_HISTORY_COLUMNS = ("kind", "property", "record_id", "sim_time")
"""The `history` columns `_check_c13`'s genesis clause reads; without any of
them the clause is skipped."""

_GENESIS_SCHEMA = pa.schema([*_SERIES_SCHEMA, pa.field("created_sim_time", pa.int64())])
"""`c13_genesis_failures`' columns: a series and its failing records row's
`created_sim_time`."""


def _c13_checks_pair(state: "CorruptState", kind: str, property_name: str) -> bool:
    """Whether `_check_c13`'s genesis clause checks `(kind, property)`: a
    records table of that kind (its spec naming the kind) carrying a
    `history_tracked: true`, round-trippable `prop__<property>` and the
    `record_id` / `created_sim_time` columns."""
    records_working = state.tables.get(f"records__{kind}")
    col_spec = _prop_spec(state, kind, property_name)
    return (
        records_working is not None
        and records_working.spec.record_kind is not None
        and col_spec is not None
        and col_spec.history_tracked is True
        and is_round_trippable_type(col_spec.type)
        and _carries_genesis_columns(records_working.data)
    )


def c13_genesis_failures(
    conn: "duckdb.DuckDBPyConnection", state: "CorruptState", series: pa.Table
) -> pa.Table:
    """The input series `_check_c13`'s genesis clause fails on the current
    working state, row for row.

    Skipped (no failure) when the working set has no `history` or its
    `history` lacks a column the clause reads; a series is checked when
    `_c13_checks_pair` holds. Each records row carrying the series' record_id
    (on any fork_path, as `_check_c13`) fails when `history` holds no row for
    its kind, property and record_id at the row's own `created_sim_time` --
    a NULL `created_sim_time` matches none. One statement.

    Args:
        conn: The working connection.
        state: The working set, as of after the calling operation.
        series: Columns kind, record_id, property; repeats allowed.

    Returns:
        Columns kind, record_id, property, created_sim_time: one row per
        failing series and distinct failing `created_sim_time`, sorted.
    """
    history_working = state.tables.get("history")
    if history_working is None or not set(_GENESIS_HISTORY_COLUMNS) <= set(
        history_working.data.schema.names
    ):
        return _GENESIS_SCHEMA.empty_table()
    pairs = {pair for pair in pair_key_set(series) if _c13_checks_pair(state, *pair)}
    checked = _series_of_pairs(series, pairs)
    if checked.num_rows == 0:
        return _GENESIS_SCHEMA.empty_table()
    with ExitStack() as stack:
        history_relation = stack.enter_context(_registered(conn, history_working.data))
        series_relation = stack.enter_context(_registered(conn, checked))
        branches: list[str] = []
        params: list[object] = []
        for kind in sorted({kind for kind, _property in pairs}):
            records_relation = stack.enter_context(
                _registered(conn, state.tables[f"records__{kind}"].data)
            )
            branches.append(
                f'SELECT s."kind", s."record_id", s."property",'
                f' CAST(r."created_sim_time" AS BIGINT) AS "created_sim_time"'
                f" FROM {series_relation} AS s JOIN {records_relation} AS r"
                ' ON r."record_id" = s."record_id" WHERE s."kind" = ?'
                f" AND NOT EXISTS (SELECT 1 FROM {history_relation} AS h"
                ' WHERE h."kind" = s."kind" AND h."property" = s."property"'
                ' AND h."record_id" = r."record_id"'
                ' AND h."sim_time" = r."created_sim_time")'
            )
            params.append(kind)
        sql = (
            f"SELECT DISTINCT * FROM ({' UNION ALL '.join(branches)})"
            f' ORDER BY {_SERIES_COLUMNS}, "created_sim_time"'
        )
        failing: pa.Table = conn.execute(sql, params).fetch_arrow_table()
    return failing


def pairs_present(
    conn: "duckdb.DuckDBPyConnection", history: pa.Table, pairs: pa.Table
) -> pa.Table:
    """The input `(kind, property)` pairs `history` carries a row for, on any
    fork_path -- the pairs `_check_c11` reads from `history`. One statement.

    Args:
        conn: The working connection.
        history: The `history` content to read.
        pairs: Columns kind, property; repeats allowed.

    Returns:
        The present pairs' kind, property, sorted.
    """
    with (
        _registered(conn, history) as history_relation,
        _registered(conn, pairs) as pairs_relation,
    ):
        sql = (
            f'SELECT DISTINCT p."kind", p."property" FROM {pairs_relation} AS p'
            f" WHERE EXISTS (SELECT 1 FROM {history_relation} AS h"
            ' WHERE h."kind" = p."kind" AND h."property" = p."property")'
            ' ORDER BY "kind", "property"'
        )
        present: pa.Table = conn.execute(sql).fetch_arrow_table()
    return present


def c11_converse_broken(
    conn: "duckdb.DuckDBPyConnection",
    state: "CorruptState",
    history: pa.Table,
    pairs: pa.Table,
) -> pa.Table:
    """The input (kind, property) pairs whose C11 converse the removal broke --
    `drop_events`' emptied-series clause, at C11's `(kind, property)` grain.

    A pair is broken when `records__<kind>` has at least one row while
    `history` carries none for `(kind, property)` on any fork_path. One
    statement.

    Args:
        conn: The working connection.
        state: The working set, for each kind's records table.
        history: The post-removal `history` content.
        pairs: Columns kind, property; one row per pair.

    Returns:
        The broken pairs' kind, property.
    """
    populated = sorted(
        kind
        for kind in set(pairs.column("kind").to_pylist())
        if f"records__{kind}" in state.tables
        and state.tables[f"records__{kind}"].data.num_rows > 0
    )
    if not populated:
        return _PAIR_SCHEMA.empty_table()
    with (
        _registered(conn, history) as history_relation,
        _registered(conn, pairs) as pairs_relation,
    ):
        sql = (
            f'SELECT DISTINCT p."kind", p."property" FROM {pairs_relation} AS p'
            ' WHERE list_contains(?, p."kind") AND NOT EXISTS'
            f" (SELECT 1 FROM {history_relation} AS h"
            ' WHERE h."kind" = p."kind" AND h."property" = p."property")'
            ' ORDER BY "kind", "property"'
        )
        broken: pa.Table = conn.execute(sql, [populated]).fetch_arrow_table()
    return broken


def series_timelines(
    conn: "duckdb.DuckDBPyConnection",
    history: "WorkingTable",
    fork_path: str,
    series: pa.Table,
) -> tuple[pa.Table, pa.Int64Array, pa.Int64Array]:
    """Every input series' timeline in one statement: content ordered by series (input
    order), then sim_time, then canonical content order, each row's physical index
    into history.data, and each series' start offset into the content
    (len(series) + 1 offsets).

    Narrowed to `fork_path` and the series triple only, never by a target's
    `where` (timeline locality is series-scoped). Rows identical in content
    keep physical order.

    Args:
        conn: The working connection.
        history: The working `history` table, as of the operation's start.
        fork_path: The sole branch.
        series: Columns kind, record_id, property; one row per series.

    Returns:
        The timelines' content (history's columns), each row's physical index
        into `history.data`, and the `len(series) + 1` offsets: series `i`'s
        timeline is rows `offsets[i]` to `offsets[i + 1]`.
    """
    tagged = with_ordinal_column(history.data, _ROW_COLUMN)
    units = with_ordinal_column(series, UNIT_COLUMN)
    predicate = build_predicate_clause(history, fork_path, None)
    canonical = build_canonical_order_clause(history).removeprefix("ORDER BY ")
    with (
        _registered(conn, tagged) as history_relation,
        _registered(conn, units) as units_relation,
    ):
        sql = (
            f"SELECT * FROM (SELECT h.*, u.{UNIT_COLUMN}"
            f" FROM (SELECT * FROM {history_relation} {predicate}) AS h"
            f" JOIN {units_relation} AS u ON {_series_join('h', 'u')})"
            f" ORDER BY {UNIT_COLUMN}, {canonical}, {_ROW_COLUMN}"
        )
        result = conn.execute(sql).fetch_arrow_table()
    unit_numbers = result.column(UNIT_COLUMN).to_numpy()
    offsets = np.searchsorted(unit_numbers, np.arange(series.num_rows + 1))
    indices = result.column(_ROW_COLUMN).combine_chunks()
    content = result.drop_columns([_ROW_COLUMN, UNIT_COLUMN])
    return content, indices, pa.array(offsets, type=pa.int64())


def _series_table_of_rows(rows: "Iterable[tuple[str, str, str]]") -> pa.Table:
    """A series key table from `(kind, record_id, property)` rows, in order."""
    kinds: list[str] = []
    record_ids: list[str] = []
    properties: list[str] = []
    for kind, record_id, property_name in rows:
        kinds.append(kind)
        record_ids.append(record_id)
        properties.append(property_name)
    return pa.table([kinds, record_ids, properties], schema=_SERIES_SCHEMA)


def series_table(keys: "Iterable[SeriesKey]") -> pa.Table:
    """The mirrors' series key table for `keys`, in the given order.

    Args:
        keys: `SeriesKey`s, `(kind, property, record_id)`.

    Returns:
        Columns kind, record_id, property; one row per key.
    """
    return _series_table_of_rows(
        (kind, record_id, property_name) for kind, property_name, record_id in keys
    )


def record_series(
    kind: str, property_name: str, record_ids: "pa.Array | pa.ChunkedArray"
) -> pa.Table:
    """The mirrors' series key table pairing each of `record_ids` with one
    `(kind, property)`, built in Arrow (a whole records column's series).

    Args:
        kind: The series' record kind.
        property_name: The series' property.
        record_ids: The records' ids, any order; repeats allowed.

    Returns:
        Columns kind, record_id, property; one row per entry of `record_ids`.
    """
    rows = len(record_ids)
    return pa.table(
        [
            pa.repeat(kind, rows).cast(pa.string()),
            record_ids.cast(pa.string()),
            pa.repeat(property_name, rows).cast(pa.string()),
        ],
        schema=_SERIES_SCHEMA,
    )


def latest_rows_by_record(
    answer: pa.Table,
    kind: str,
    property_name: str,
    record_ids: "pa.Array | pa.ChunkedArray",
) -> pa.Table:
    """A `series_anchors` / `series_latest` answer aligned to `record_ids`:
    each record's `(kind, property)` series' sim_time and value, NULL for a
    record whose series the answer lacks. Joined in Arrow.

    Args:
        answer: Columns kind, record_id, property, sim_time, value; at most
            one row per series.
        kind: The series' record kind.
        property_name: The series' property.
        record_ids: The records' ids, in the order to align to.

    Returns:
        Columns sim_time, value; row `i` is `record_ids[i]`'s.
    """
    rows = with_ordinal_column(
        record_series(kind, property_name, record_ids), _ROW_COLUMN
    )
    joined = rows.join(answer, list(_SERIES_SCHEMA.names), join_type="left outer")
    return joined.sort_by(_ROW_COLUMN).select(["sim_time", "value"])


def series_key_set(series: pa.Table) -> set["SeriesKey"]:
    """A mirror's series answer as `SeriesKey`s, `(kind, property, record_id)`."""
    return {
        (kind, property_name, record_id)
        for kind, record_id, property_name in _series_rows(series)
    }


def present_series_keys(
    state: "CorruptState", fork_path: str, keys: "Iterable[SeriesKey]"
) -> set["SeriesKey"]:
    """The `keys` whose series the working `history` carries -- one
    `series_present` call on the state's connection; empty when the working
    set has no `history` table.

    Args:
        state: The working set, whose `history` is read as it stands.
        fork_path: The sole branch.
        keys: `SeriesKey`s, `(kind, property, record_id)`; repeats allowed.

    Returns:
        The present keys.
    """
    history_working = state.tables.get("history")
    return series_key_set(
        series_present(
            state.connection,
            history_working.data if history_working is not None else None,
            fork_path,
            series_table(sorted(set(keys))),
        )
    )


def anchors_by_series(anchors: pa.Table) -> dict["SeriesKey", tuple[int, str]]:
    """`series_anchors`' answer as each series' `(sim_time, value)` anchor pair,
    by `SeriesKey`; a series with no anchor is absent."""
    return {
        (kind, property_name, record_id): (sim_time, value)
        for kind, record_id, property_name, sim_time, value in zip(
            *(anchors.column(name).to_pylist() for name in anchors.schema.names)
        )
    }


def pair_table(pairs: "Iterable[PairKey]") -> pa.Table:
    """The mirrors' pair key table for `pairs`, in the given order."""
    kinds: list[str] = []
    properties: list[str] = []
    for kind, property_name in pairs:
        kinds.append(kind)
        properties.append(property_name)
    return pa.table([kinds, properties], schema=_PAIR_SCHEMA)


def pair_key_set(pairs: pa.Table) -> set["PairKey"]:
    """A mirror's pair answer as `PairKey`s, `(kind, property)`."""
    return set(
        zip(pairs.column("kind").to_pylist(), pairs.column("property").to_pylist())
    )


def timelines_by_series(
    conn: "duckdb.DuckDBPyConnection",
    history: "WorkingTable",
    fork_path: str,
    keys: "Sequence[SeriesKey]",
) -> "Mapping[SeriesKey, tuple[pa.Table, pa.Int64Array]]":
    """`series_timelines` for `keys`, split per series: each key's timeline
    content and physical indices, zero-copy slices of the one result.

    Args:
        conn: The working connection.
        history: The working `history` table, as of the operation's start.
        fork_path: The sole branch.
        keys: Distinct `SeriesKey`s.

    Returns:
        Each key's `(timeline, physical indices)`: the series' rows on
        `fork_path` by sim_time, ties by canonical content order.
    """
    content, indices, offsets = series_timelines(
        conn, history, fork_path, series_table(keys)
    )
    bounds = offsets.to_pylist()
    return {
        key: (
            content.slice(start, stop - start),
            indices.slice(start, stop - start),
        )
        for key, start, stop in zip(keys, bounds, bounds[1:])
    }

"""Tests for the set-based impact mirrors (`corrupters/mirrors.py`).

Each mirror is decided on one hand-built working set whose keys cover both
verdicts: ties at the C6 anchor broken by `value DESC`, a row after `slice_at`,
a series with no row at or before `slice_at`, rows on another fork, records with
and without their genesis row, an emptied `(kind, property)` pair for C11, and
`history` absent. Every case asserts the mirror's answer against a verdict
written out by hand, then against the per-key predicate in
`operations/_impact.py` it replaces (the § Legacy oracles section, one helper
per mirror).

Claim 5: through a recording proxy around the working connection, each mirror
issues the same statements for 1 key as for 1,000 keys.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pyarrow as pa
import pytest

from fabulexa_forge.corrupters.mirrors import (
    c11_converse_broken,
    genesis_missing,
    pair_table,
    properties_missing_genesis,
    round_trip_failures,
    series_anchors,
    series_present,
    series_table,
    series_timelines,
)
from fabulexa_forge.corrupters.operations._impact import (
    c11_converse_broken as legacy_c11_converse_broken,
)
from fabulexa_forge.corrupters.operations._impact import (
    history_series_exists,
    records_missing_genesis_for_property,
    resolve_c6_anchor,
    series_missing_genesis_row,
    series_round_trip_fails,
    series_timeline,
)
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable

from ._helpers import column_spec, table_spec, working_table

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    import duckdb

    from fabulexa_forge.corrupters.operations._impact import PairKey, SeriesKey
    from fabulexa_forge.reader.sidecar import ColumnSpec, TableSpec

_FORK_PATH = "trunk"
_OTHER_FORK = "other"
_SLICE_AT = 100

SeriesRow = tuple[str, str, str]
"""A mirror's series answer row: `(kind, record_id, property)`."""


def _history_row(
    fork_path: str,
    kind: str,
    record_id: str,
    property_name: str,
    sim_time: int,
    value: str,
) -> dict[str, object]:
    """One `history` row dict."""
    return {
        "fork_path": fork_path,
        "kind": kind,
        "record_id": record_id,
        "property": property_name,
        "sim_time": sim_time,
        "value": value,
    }


_HISTORY_ROWS: tuple[dict[str, object], ...] = (
    _history_row(_FORK_PATH, "actor", "a001", "status", 30, "b"),  # 0
    _history_row(_FORK_PATH, "actor", "a001", "status", 10, "a"),  # 1
    _history_row(_FORK_PATH, "actor", "a001", "status", 150, "future"),  # 2
    _history_row(_FORK_PATH, "actor", "a001", "status", 30, "z"),  # 3
    _history_row(_FORK_PATH, "actor", "a002", "status", 150, "late"),  # 4
    _history_row(_FORK_PATH, "actor", "a003", "status", 20, "x"),  # 5
    _history_row(_OTHER_FORK, "actor", "a003", "status", 50, "other-fork"),  # 6
    _history_row(_FORK_PATH, "actor", "a004", "status", 10, "q"),  # 7
    _history_row(_FORK_PATH, "actor", "a005", "status", 10, "n"),  # 8
    _history_row(_FORK_PATH, "actor", "a006", "status", 40, "m"),  # 9
    _history_row(_FORK_PATH, "actor", "a001", "ghost", 10, "v"),  # 10
    _history_row(_FORK_PATH, "doctor", "d001", "grade", 5, "7"),  # 11
    _history_row(_FORK_PATH, "doctor", "d002", "grade", 8, "8"),  # 12
    _history_row(_FORK_PATH, "nurse", "n001", "status", 10, "k"),  # 13
    _history_row(_OTHER_FORK, "actor", "a007", "status", 10, "elsewhere"),  # 14
    _history_row(_FORK_PATH, "actor", "a001", "status", 30, "b"),  # 15, = row 0
    _history_row(_OTHER_FORK, "actor", "a001", "legacy", 10, "old"),  # 16
)
"""The decision fixture's `history`, physical order fixed (indices commented)."""

_SERIES: tuple[SeriesRow, ...] = (
    ("actor", "a001", "status"),
    ("actor", "a002", "status"),
    ("actor", "a003", "status"),
    ("actor", "a004", "status"),
    ("actor", "a005", "status"),
    ("actor", "a006", "status"),
    ("actor", "a007", "status"),
    ("actor", "a999", "status"),
    ("actor", "a001", "note"),
    ("actor", "a001", "ghost"),
    ("doctor", "d001", "grade"),
    ("doctor", "d002", "grade"),
    ("nurse", "n001", "status"),
    ("ward", "w001", "name"),
    ("clinic", "c001", "status"),
)
"""Every series the series-keyed mirrors are asked about."""


def _infra_columns(*, created: bool = True) -> tuple[ColumnSpec, ...]:
    """A records table's infrastructure columns."""
    columns = [column_spec("fork_path", "VARCHAR"), column_spec("record_id", "VARCHAR")]
    if created:
        columns.append(column_spec("created_sim_time", "BIGINT"))
    return tuple(columns)


def _tracked(name: str, duckdb_type: str) -> ColumnSpec:
    """A `history_tracked: true` prop column."""
    return column_spec(
        name, duckdb_type, history_tracked=True, temporal_class="tracked"
    )


def _history_spec() -> TableSpec:
    """The `history` table's descriptor."""
    return table_spec(
        "history",
        "fixed",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("kind", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("property", "VARCHAR"),
            column_spec("sim_time", "BIGINT"),
            column_spec("value", "VARCHAR"),
        ),
    )


def _records_spec(kind: str, columns: tuple[ColumnSpec, ...]) -> TableSpec:
    """A `records__<kind>` descriptor."""
    return table_spec(f"records__{kind}", "records", columns, record_kind=kind)


def _records_tables() -> dict[str, WorkingTable]:
    """The decision fixture's records tables.

    `actor`: a003's genesis tick (15) has no history row; a005's
    `created_sim_time` is NULL; a006 has two rows, the first (created 40) with
    its genesis row and a matching cell, the second (created 41) neither; a004
    lives only on the other fork. `doctor`: every trunk record has its genesis
    row; d003 lives only on the other fork, with none. `nurse` lacks
    `created_sim_time`; `ward` has no rows; `clinic` has no records table.
    """
    actor = working_table(
        _records_spec(
            "actor",
            (
                *_infra_columns(),
                _tracked("prop__status", "VARCHAR"),
                column_spec(
                    "prop__note",
                    "VARCHAR",
                    history_tracked=False,
                    temporal_class="slice_only",
                ),
            ),
        ),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "a001",
                "created_sim_time": 10,
                "prop__status": "z",
                "prop__note": "hi",
            },
            {"fork_path": _FORK_PATH, "record_id": "a002", "created_sim_time": 150},
            {
                "fork_path": _FORK_PATH,
                "record_id": "a003",
                "created_sim_time": 15,
                "prop__status": "y",
            },
            {"fork_path": _FORK_PATH, "record_id": "a005", "created_sim_time": None},
            {
                "fork_path": _FORK_PATH,
                "record_id": "a006",
                "created_sim_time": 40,
                "prop__status": "m",
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "a006",
                "created_sim_time": 41,
                "prop__status": "other",
            },
            {
                "fork_path": _OTHER_FORK,
                "record_id": "a004",
                "created_sim_time": 10,
                "prop__status": "q",
            },
        ],
    )
    doctor = working_table(
        _records_spec("doctor", (*_infra_columns(), _tracked("prop__grade", "BIGINT"))),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "d001",
                "created_sim_time": 5,
                "prop__grade": 7,
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "d002",
                "created_sim_time": 8,
                "prop__grade": 9,
            },
            {
                "fork_path": _OTHER_FORK,
                "record_id": "d003",
                "created_sim_time": 99,
                "prop__grade": 1,
            },
        ],
    )
    nurse = working_table(
        _records_spec(
            "nurse",
            (*_infra_columns(created=False), _tracked("prop__status", "VARCHAR")),
        ),
        [{"fork_path": _FORK_PATH, "record_id": "n001", "prop__status": "k"}],
    )
    ward = working_table(
        _records_spec("ward", (*_infra_columns(), _tracked("prop__name", "VARCHAR"))),
        [],
    )
    return {
        "records__actor": actor,
        "records__doctor": doctor,
        "records__nurse": nurse,
        "records__ward": ward,
    }


def _decision_state(*, with_history: bool) -> CorruptState:
    """The decision fixture's working set, with or without `history`."""
    tables = _records_tables()
    if with_history:
        tables["history"] = working_table(_history_spec(), _HISTORY_ROWS)
    return CorruptState(tables=tables)


@pytest.fixture
def state() -> Iterator[CorruptState]:
    """The decision working set, `history` present."""
    corrupt_state = _decision_state(with_history=True)
    yield corrupt_state
    corrupt_state.close()


@pytest.fixture
def historyless_state() -> Iterator[CorruptState]:
    """The decision working set without a `history` table."""
    corrupt_state = _decision_state(with_history=False)
    yield corrupt_state
    corrupt_state.close()


def _history_data(state: CorruptState) -> pa.Table:
    """The working `history` content."""
    return state.tables["history"].data


def _series_keys(rows: Sequence[SeriesRow]) -> list[SeriesKey]:
    """`(kind, record_id, property)` rows as `SeriesKey`s."""
    return [(kind, property_name, record_id) for kind, record_id, property_name in rows]


def _series_input(rows: Sequence[SeriesRow]) -> pa.Table:
    """The mirrors' series key table for `rows`."""
    return series_table(_series_keys(rows))


def _rows(table: pa.Table) -> list[tuple[object, ...]]:
    """A mirror's answer as sorted row tuples (duplicates kept)."""
    columns = [table.column(name).to_pylist() for name in table.schema.names]
    return sorted(zip(*columns))


# ---------------------------------------------------------------------------
# Legacy oracles: each mirror's answer recomputed key by key with the per-key
# predicate it replaces.
# ---------------------------------------------------------------------------


def _legacy_series_anchors(
    history: pa.Table, series: Sequence[SeriesRow]
) -> list[tuple[object, ...]]:
    """`resolve_c6_anchor` per series, as `series_anchors` rows."""
    rows: list[tuple[object, ...]] = []
    for kind, record_id, property_name in series:
        anchor = resolve_c6_anchor(
            history, _FORK_PATH, _SLICE_AT, kind, property_name, record_id
        )
        if anchor is not None:
            rows.append((kind, record_id, property_name, *anchor))
    return sorted(rows)


def _legacy_round_trip_failures(
    state: CorruptState, series: Sequence[SeriesRow]
) -> list[tuple[object, ...]]:
    """`series_round_trip_fails` per series."""
    return sorted(
        (kind, record_id, property_name)
        for kind, record_id, property_name in series
        if series_round_trip_fails(
            state, _FORK_PATH, _SLICE_AT, kind, property_name, record_id
        )
    )


def _legacy_series_present(
    history: pa.Table | None, series: Sequence[SeriesRow]
) -> list[tuple[object, ...]]:
    """`history_series_exists` per series."""
    return sorted(
        (kind, record_id, property_name)
        for kind, record_id, property_name in series
        if history_series_exists(history, _FORK_PATH, kind, record_id, property_name)
    )


def _legacy_genesis_missing(
    state: CorruptState, series: Sequence[SeriesRow]
) -> list[tuple[object, ...]]:
    """`series_missing_genesis_row` per series."""
    return sorted(
        (kind, record_id, property_name)
        for kind, record_id, property_name in series
        if series_missing_genesis_row(state, _FORK_PATH, kind, property_name, record_id)
    )


def _legacy_properties_missing_genesis(
    state: CorruptState, pairs: Sequence[PairKey]
) -> list[tuple[object, ...]]:
    """`records_missing_genesis_for_property` per pair."""
    history = state.tables.get("history")
    return sorted(
        (kind, property_name)
        for kind, property_name in pairs
        if records_missing_genesis_for_property(
            None if history is None else history.data,
            state.tables[f"records__{kind}"].data,
            _FORK_PATH,
            kind,
            property_name,
        )
    )


def _legacy_c11_converse_broken(
    state: CorruptState, history: pa.Table, pairs: Sequence[PairKey]
) -> list[tuple[object, ...]]:
    """`c11_converse_broken` per pair."""
    return sorted(
        (kind, property_name)
        for kind, property_name in pairs
        if legacy_c11_converse_broken(state, history, kind, property_name)
    )


def _assert_legacy_series_timelines(
    state: CorruptState,
    series: Sequence[SeriesRow],
    answer: tuple[pa.Table, pa.Int64Array, pa.Int64Array],
) -> None:
    """Each series' slice of `series_timelines`' answer equals its
    `series_timeline`."""
    content, indices, offsets = answer
    bounds = offsets.to_pylist()
    for (kind, record_id, property_name), start, stop in zip(
        series, bounds, bounds[1:]
    ):
        legacy_content, legacy_indices = series_timeline(
            state, state.tables["history"], _FORK_PATH, kind, record_id, property_name
        )
        assert content.slice(start, stop - start).equals(legacy_content)
        assert indices.slice(start, stop - start).equals(legacy_indices)


# ---------------------------------------------------------------------------
# series_anchors
# ---------------------------------------------------------------------------


def test_series_anchors_decides_each_series(state: CorruptState) -> None:
    """Ties at the anchor go to `value DESC`; rows after `slice_at` and on
    another fork are ignored; a series with no row at or before `slice_at`
    is absent."""
    history = _history_data(state)
    answer = _rows(
        series_anchors(
            state.connection, history, _FORK_PATH, _SLICE_AT, _series_input(_SERIES)
        )
    )
    assert answer == [
        ("actor", "a001", "ghost", 10, "v"),
        ("actor", "a001", "status", 30, "z"),
        ("actor", "a003", "status", 20, "x"),
        ("actor", "a004", "status", 10, "q"),
        ("actor", "a005", "status", 10, "n"),
        ("actor", "a006", "status", 40, "m"),
        ("doctor", "d001", "grade", 5, "7"),
        ("doctor", "d002", "grade", 8, "8"),
        ("nurse", "n001", "status", 10, "k"),
    ]
    assert answer == _legacy_series_anchors(history, _SERIES)


# ---------------------------------------------------------------------------
# round_trip_failures
# ---------------------------------------------------------------------------


def test_round_trip_failures_decides_each_series(state: CorruptState) -> None:
    """A mismatched cell, a missing trunk records row, a NULL cell and one
    mismatched duplicate fail; a matching cell (VARCHAR and BIGINT), no
    anchor, an absent prop column and an absent records table do not."""
    answer = _rows(
        round_trip_failures(
            state.connection, state, _FORK_PATH, _SLICE_AT, _series_input(_SERIES)
        )
    )
    assert answer == [
        ("actor", "a003", "status"),
        ("actor", "a004", "status"),
        ("actor", "a005", "status"),
        ("actor", "a006", "status"),
        ("doctor", "d002", "grade"),
    ]
    assert answer == _legacy_round_trip_failures(state, _SERIES)


# ---------------------------------------------------------------------------
# series_present
# ---------------------------------------------------------------------------


def test_series_present_decides_each_series(state: CorruptState) -> None:
    """Presence is unbounded by `slice_at` (a002) and narrowed to the fork
    (a007's only row is on another fork)."""
    history = _history_data(state)
    answer = _rows(
        series_present(state.connection, history, _FORK_PATH, _series_input(_SERIES))
    )
    assert answer == [
        ("actor", "a001", "ghost"),
        ("actor", "a001", "status"),
        ("actor", "a002", "status"),
        ("actor", "a003", "status"),
        ("actor", "a004", "status"),
        ("actor", "a005", "status"),
        ("actor", "a006", "status"),
        ("doctor", "d001", "grade"),
        ("doctor", "d002", "grade"),
        ("nurse", "n001", "status"),
    ]
    assert answer == _legacy_series_present(history, _SERIES)


def test_series_present_without_history_is_empty(state: CorruptState) -> None:
    """With `history` absent no series is present."""
    answer = _rows(
        series_present(state.connection, None, _FORK_PATH, _series_input(_SERIES))
    )
    assert answer == []
    assert answer == _legacy_series_present(None, _SERIES)


# ---------------------------------------------------------------------------
# genesis_missing
# ---------------------------------------------------------------------------


def test_genesis_missing_decides_each_series(state: CorruptState) -> None:
    """Only a003 lacks its genesis row: a006's created_sim_time is its first
    trunk row's; a NULL created_sim_time, an off-trunk record, an untracked
    property, a table without created_sim_time and an absent record cannot
    fail."""
    answer = _rows(
        genesis_missing(state.connection, state, _FORK_PATH, _series_input(_SERIES))
    )
    assert answer == [("actor", "a003", "status")]
    assert answer == _legacy_genesis_missing(state, _SERIES)


def test_genesis_missing_without_history(historyless_state: CorruptState) -> None:
    """With `history` absent every checked series whose trunk record has a
    created_sim_time lacks its genesis row."""
    state = historyless_state
    answer = _rows(
        genesis_missing(state.connection, state, _FORK_PATH, _series_input(_SERIES))
    )
    assert answer == [
        ("actor", "a001", "status"),
        ("actor", "a002", "status"),
        ("actor", "a003", "status"),
        ("actor", "a006", "status"),
        ("doctor", "d001", "grade"),
        ("doctor", "d002", "grade"),
    ]
    assert answer == _legacy_genesis_missing(state, _SERIES)


# ---------------------------------------------------------------------------
# properties_missing_genesis
# ---------------------------------------------------------------------------

_GENESIS_PAIRS: tuple[PairKey, ...] = (
    ("actor", "status"),
    ("actor", "note"),
    ("doctor", "grade"),
    ("doctor", "rank"),
    ("nurse", "status"),
    ("ward", "name"),
)
"""The pairs `properties_missing_genesis` is asked about (no flagged-column
gate: `note` is untracked, `rank` has no column)."""


@pytest.mark.parametrize(
    ("with_history", "expected"),
    [
        pytest.param(
            True,
            [("actor", "note"), ("actor", "status"), ("doctor", "rank")],
            id="history-present",
        ),
        pytest.param(
            False,
            [
                ("actor", "note"),
                ("actor", "status"),
                ("doctor", "grade"),
                ("doctor", "rank"),
            ],
            id="history-absent",
        ),
    ],
)
def test_properties_missing_genesis_decides_each_pair(
    with_history: bool, expected: list[tuple[object, ...]]
) -> None:
    """A pair fails when any trunk record lacks its genesis row (off-trunk
    d003 does not count); a table without created_sim_time or without rows
    cannot fail."""
    state = _decision_state(with_history=with_history)
    try:
        answer = _rows(
            properties_missing_genesis(
                state.connection, state, _FORK_PATH, pair_table(_GENESIS_PAIRS)
            )
        )
        assert answer == expected
        assert answer == _legacy_properties_missing_genesis(state, _GENESIS_PAIRS)
    finally:
        state.close()


# ---------------------------------------------------------------------------
# c11_converse_broken
# ---------------------------------------------------------------------------

_C11_PAIRS: tuple[PairKey, ...] = (
    ("actor", "status"),
    ("actor", "gone"),
    ("actor", "legacy"),
    ("doctor", "grade"),
    ("nurse", "gone"),
    ("ward", "name"),
    ("clinic", "status"),
)
"""The pairs `c11_converse_broken` is asked about."""


def _without_pair(history: pa.Table, kind: str, property_name: str) -> pa.Table:
    """`history` with every `(kind, property)` row removed."""
    keep = [
        not (row_kind == kind and row_property == property_name)
        for row_kind, row_property in zip(
            history.column("kind").to_pylist(), history.column("property").to_pylist()
        )
    ]
    return history.filter(pa.array(keep, type=pa.bool_()))


@pytest.mark.parametrize(
    ("emptied", "expected"),
    [
        pytest.param(
            None, [("actor", "gone"), ("nurse", "gone")], id="nothing-emptied"
        ),
        pytest.param(
            ("doctor", "grade"),
            [("actor", "gone"), ("doctor", "grade"), ("nurse", "gone")],
            id="doctor-grade-emptied",
        ),
    ],
)
def test_c11_converse_broken_decides_each_pair(
    state: CorruptState,
    emptied: PairKey | None,
    expected: list[tuple[object, ...]],
) -> None:
    """A pair breaks when its populated kind keeps no `history` row on any
    fork (actor/legacy survives on another fork); an empty records table and
    an absent one cannot break."""
    history = _history_data(state)
    if emptied is not None:
        history = _without_pair(history, *emptied)
    answer = _rows(
        c11_converse_broken(state.connection, state, history, pair_table(_C11_PAIRS))
    )
    assert answer == expected
    assert answer == _legacy_c11_converse_broken(state, history, _C11_PAIRS)


# ---------------------------------------------------------------------------
# series_timelines
# ---------------------------------------------------------------------------

_TIMELINE_SERIES: tuple[SeriesRow, ...] = (
    ("actor", "a003", "status"),
    ("actor", "a001", "status"),
    ("actor", "a999", "status"),
    ("doctor", "d001", "grade"),
    ("actor", "a007", "status"),
)
"""Timeline series in a non-sorted input order, two of them empty on trunk."""


def test_series_timelines_decides_each_series(state: CorruptState) -> None:
    """Series in input order, each by sim_time then content, identical rows in
    physical order; off-fork rows excluded; empty series take no rows."""
    answer = series_timelines(
        state.connection,
        state.tables["history"],
        _FORK_PATH,
        _series_input(_TIMELINE_SERIES),
    )
    content, indices, offsets = answer
    assert indices.to_pylist() == [5, 1, 0, 15, 3, 2, 11]
    assert offsets.to_pylist() == [0, 1, 6, 6, 7, 7]
    assert content.equals(_history_data(state).take(indices))
    _assert_legacy_series_timelines(state, _TIMELINE_SERIES, answer)


# ---------------------------------------------------------------------------
# Claim 5: a fixed statement set, whatever the key count
# ---------------------------------------------------------------------------

_SCALE_KEYS = 1000


class _RecordingConnection:
    """A connection proxy recording every executed statement's text and every
    registered relation's name, delegating each call to the real connection."""

    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection = connection
        self.statements: list[str] = []
        self.relations: list[str] = []

    def register(self, name: str, table: pa.Table) -> object:
        self.relations.append(name)
        return self._connection.register(name, table)

    def unregister(self, name: str) -> object:
        return self._connection.unregister(name)

    def execute(self, sql: str, parameters: object = None) -> duckdb.DuckDBPyConnection:
        self.statements.append(sql)
        return self._connection.execute(sql, parameters)


def _normalized_statements(recorder: _RecordingConnection) -> list[str]:
    """The recorded statements with each registered relation's name replaced
    by its registration ordinal."""
    statements = recorder.statements
    for ordinal, name in enumerate(recorder.relations):
        pattern = re.compile(rf"\b{re.escape(name)}\b")
        statements = [pattern.sub(f"<relation{ordinal}>", sql) for sql in statements]
    return statements


def _scale_record_id(index: int) -> str:
    return f"a{index:04d}"


def _scale_state() -> CorruptState:
    """A one-kind working set with `_SCALE_KEYS` records, each with one
    `history` row at its genesis tick."""
    records = working_table(
        _records_spec(
            "actor", (*_infra_columns(), _tracked("prop__status", "VARCHAR"))
        ),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": _scale_record_id(i),
                "created_sim_time": 10,
                "prop__status": "v",
            }
            for i in range(_SCALE_KEYS)
        ],
    )
    history = working_table(
        _history_spec(),
        [
            _history_row(_FORK_PATH, "actor", _scale_record_id(i), "status", 10, "v")
            for i in range(_SCALE_KEYS)
        ],
    )
    return CorruptState(tables={"records__actor": records, "history": history})


@pytest.fixture(scope="module")
def scale_state() -> Iterator[CorruptState]:
    """The claim-5 working set, shared across the module's claim-5 cases."""
    corrupt_state = _scale_state()
    yield corrupt_state
    corrupt_state.close()


def _scale_series(count: int) -> pa.Table:
    return _series_input(
        [("actor", _scale_record_id(i), "status") for i in range(count)]
    )


def _scale_pairs(count: int) -> pa.Table:
    return pair_table([("actor", f"p{i:04d}") for i in range(count)])


def _run_series_anchors(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return series_anchors(
        conn, _history_data(state), _FORK_PATH, _SLICE_AT, _scale_series(count)
    )


def _run_round_trip_failures(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return round_trip_failures(conn, state, _FORK_PATH, _SLICE_AT, _scale_series(count))


def _run_series_present(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return series_present(conn, _history_data(state), _FORK_PATH, _scale_series(count))


def _run_genesis_missing(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return genesis_missing(conn, state, _FORK_PATH, _scale_series(count))


def _run_properties_missing_genesis(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return properties_missing_genesis(conn, state, _FORK_PATH, _scale_pairs(count))


def _run_c11_converse_broken(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return c11_converse_broken(conn, state, _history_data(state), _scale_pairs(count))


def _run_series_timelines(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return series_timelines(
        conn, state.tables["history"], _FORK_PATH, _scale_series(count)
    )


_MIRROR_RUNS: Mapping[
    str, Callable[[duckdb.DuckDBPyConnection, CorruptState, int], object]
] = {
    "series_anchors": _run_series_anchors,
    "round_trip_failures": _run_round_trip_failures,
    "series_present": _run_series_present,
    "genesis_missing": _run_genesis_missing,
    "properties_missing_genesis": _run_properties_missing_genesis,
    "c11_converse_broken": _run_c11_converse_broken,
    "series_timelines": _run_series_timelines,
}
"""Each mirror's claim-5 invocation over the first `count` scale keys."""


def _recorded_statements(mirror: str, state: CorruptState, count: int) -> list[str]:
    """The normalized statements `mirror` issues for `count` keys."""
    recorder = _RecordingConnection(state.connection)
    _MIRROR_RUNS[mirror](cast("duckdb.DuckDBPyConnection", recorder), state, count)
    return _normalized_statements(recorder)


@pytest.mark.parametrize("mirror", sorted(_MIRROR_RUNS))
def test_mirror_issues_same_statements_for_one_and_many_keys(
    mirror: str, scale_state: CorruptState
) -> None:
    """Claim 5: 1 key and 1,000 keys issue the same statements (count and
    text, modulo registered relation names)."""
    one = _recorded_statements(mirror, scale_state, 1)
    many = _recorded_statements(mirror, scale_state, _SCALE_KEYS)
    assert one
    assert many == one

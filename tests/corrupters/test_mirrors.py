"""Tests for the set-based impact mirrors (`corrupters/mirrors.py`).

Each mirror is decided on one hand-built working set whose keys cover both
verdicts: ties at the C6 anchor broken by `value DESC`, a row after `slice_at`,
a series with no row at or before `slice_at`, rows on another fork, records with
and without their genesis row, an emptied `(kind, property)` pair for C11, and
`history` absent. Every case asserts the mirror's answer against a verdict
written out by hand. The single-series cases of `series_anchors` and
`round_trip_failures` each build their own small working set.

Claim 5: through a recording proxy around the working connection, each mirror
issues the same statements for 1 key as for 1,000 keys, and each cell and row
operation, run through `corrupt_emit` on the `history_series` fixture, issues
the same statements at `count: 1` as at `rate: 1.0`.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import TYPE_CHECKING, cast
from unittest import mock

import pyarrow as pa
import pytest
from reader._fixtures_build import build_history_series

from fabulexa_forge.config.loader import load_corrupt_config
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.corrupters.mirrors import (
    c6_failures,
    c11_converse_broken,
    c13_genesis_failures,
    genesis_missing,
    pair_table,
    pairs_present,
    properties_missing_genesis,
    round_trip_failures,
    series_anchors,
    series_latest,
    series_present,
    series_table,
    series_timelines,
)
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader.emit import connect_configured, open_emit

from ._helpers import column_spec, table_spec, working_table

if TYPE_CHECKING:
    import random
    from collections.abc import Callable, Iterator, Mapping, Sequence
    from pathlib import Path

    import duckdb

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.operations import Corrupter
    from fabulexa_forge.corrupters.operations._impact import PairKey, SeriesKey
    from fabulexa_forge.corrupters.state import OperationOutcome
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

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


_A001_STATUS: SeriesRow = ("actor", "a001", "status")
"""The series the single-series `series_anchors` cases ask about."""


def _series_row(
    sim_time: int,
    value: str,
    *,
    fork_path: str = _FORK_PATH,
    kind: str = "actor",
    record_id: str = "a001",
    property_name: str = "status",
) -> dict[str, object]:
    """One `history` row of `actor`/`a001`/`status` unless overridden."""
    return _history_row(fork_path, kind, record_id, property_name, sim_time, value)


def _a001_status_anchor(history: pa.Table) -> list[tuple[object, ...]]:
    """`series_anchors`' answer for `actor`/`a001`/`status` alone over
    `history`, on a working set of its own."""
    state = CorruptState(tables={})
    try:
        return _rows(
            series_anchors(
                state.connection,
                history,
                _FORK_PATH,
                _SLICE_AT,
                _series_input([_A001_STATUS]),
            )
        )
    finally:
        state.close()


def _history_of(rows: Sequence[Mapping[str, object]]) -> pa.Table:
    """A `history` content of `rows`."""
    return working_table(_history_spec(), rows).data


def test_series_anchors_rank_one_under_sim_time_desc_value_desc() -> None:
    history = _history_of(
        [_series_row(10, "a"), _series_row(30, "b"), _series_row(20, "c")]
    )
    assert _a001_status_anchor(history) == [(*_A001_STATUS, 30, "b")]


def test_series_anchors_differing_value_duplicate_tick_resolves_via_value_desc() -> (
    None
):
    history = _history_of([_series_row(30, "a"), _series_row(30, "z")])
    assert _a001_status_anchor(history) == [(*_A001_STATUS, 30, "z")]


def test_series_anchors_byte_identical_duplicates_resolve_to_one_pair() -> None:
    history = _history_of([_series_row(30, "b"), _series_row(30, "b")])
    assert _a001_status_anchor(history) == [(*_A001_STATUS, 30, "b")]


def test_series_anchors_rows_past_slice_at_excluded() -> None:
    history = _history_of([_series_row(30, "b"), _series_row(150, "future")])
    assert _a001_status_anchor(history) == [(*_A001_STATUS, 30, "b")]


def test_series_anchors_all_rows_past_slice_at_is_empty_view() -> None:
    history = _history_of([_series_row(150, "future")])
    assert _a001_status_anchor(history) == []


def test_series_anchors_no_series_rows_is_empty_view() -> None:
    assert _a001_status_anchor(_history_of([])) == []


def test_series_anchors_other_series_and_fork_path_ignored() -> None:
    history = _history_of(
        [
            _series_row(30, "b"),
            _series_row(90, "other-property", property_name="name"),
            _series_row(90, "other-record", record_id="a002"),
            _series_row(90, "other-kind", kind="doctor"),
            _series_row(90, "other-fork", fork_path=_OTHER_FORK),
        ]
    )
    assert _a001_status_anchor(history) == [(*_A001_STATUS, 30, "b")]


def test_series_anchors_missing_contract_pinned_column_raises() -> None:
    history = pa.table(
        {
            "fork_path": pa.array([_FORK_PATH], type=pa.string()),
            "kind": pa.array(["actor"], type=pa.string()),
            "record_id": pa.array(["a001"], type=pa.string()),
            "property": pa.array(["status"], type=pa.string()),
            "sim_time": pa.array([10], type=pa.int64()),
            # "value" column deliberately omitted
        }
    )
    with pytest.raises(CorruptError):
        _a001_status_anchor(history)


# ---------------------------------------------------------------------------
# series_latest
# ---------------------------------------------------------------------------

_LATEST_THROUGH_HISTORY = [
    ("actor", "a001", "ghost", 10, "v"),
    ("actor", "a003", "status", 20, "x"),
    ("actor", "a004", "status", 10, "q"),
    ("actor", "a005", "status", 10, "n"),
    ("actor", "a006", "status", 40, "m"),
    ("doctor", "d001", "grade", 5, "7"),
    ("doctor", "d002", "grade", 8, "8"),
    ("nurse", "n001", "status", 10, "k"),
]
"""The series whose latest row is at or before `slice_at` in the decision
fixture, whichever `history` content `series_latest` reads."""


@pytest.mark.parametrize(
    ("through_slice", "expected"),
    [
        pytest.param(
            False,
            sorted(
                [
                    *_LATEST_THROUGH_HISTORY,
                    ("actor", "a001", "status", 150, "future"),
                    ("actor", "a002", "status", 150, "late"),
                ]
            ),
            id="whole-history",
        ),
        pytest.param(
            True,
            sorted([*_LATEST_THROUGH_HISTORY, ("actor", "a001", "status", 30, "z")]),
            id="rows-after-slice-removed",
        ),
    ],
)
def test_series_latest_decides_each_series(
    state: CorruptState, through_slice: bool, expected: list[tuple[object, ...]]
) -> None:
    """The latest row is unbounded by `slice_at` (a001 at 150, a002 present);
    ties go to `value DESC` (a001's three rows at 30 once the later rows are
    gone); rows on another fork are ignored (a003, a007); a repeated input
    series answers once."""
    history = _history_data(state)
    if through_slice:
        through = [t <= _SLICE_AT for t in history.column("sim_time").to_pylist()]
        history = history.filter(pa.array(through, type=pa.bool_()))
    answer = _rows(
        series_latest(
            state.connection, history, _FORK_PATH, _series_input(_SERIES + _SERIES)
        )
    )
    assert answer == expected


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


def _records_actor_spec(
    *, prop_status_present: bool = True, prop_status_type: str = "VARCHAR"
) -> TableSpec:
    """A `records__actor` descriptor, with or without `prop__status`."""
    columns = [column_spec("fork_path", "VARCHAR"), column_spec("record_id", "VARCHAR")]
    if prop_status_present:
        columns.append(column_spec("prop__status", prop_status_type))
    return _records_spec("actor", tuple(columns))


def _actor_prop_spec(name: str, duckdb_type: str) -> TableSpec:
    """A `records__actor` descriptor whose one prop column is `name`."""
    return _records_spec(
        "actor",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec(name, duckdb_type),
        ),
    )


_RECORDS_ACTOR_SPEC = _records_actor_spec()


def _round_trip_state(
    history_rows: Sequence[Mapping[str, object]],
    *,
    records_spec: TableSpec | None = _RECORDS_ACTOR_SPEC,
    records_rows: Sequence[Mapping[str, object]] = (),
    include_history: bool = True,
) -> CorruptState:
    """A working set of `history` (unless excluded) and `records__actor`
    (unless `records_spec` is None)."""
    tables: dict[str, WorkingTable] = {}
    if include_history:
        tables["history"] = working_table(_history_spec(), history_rows)
    if records_spec is not None:
        tables["records__actor"] = working_table(records_spec, records_rows)
    return CorruptState(tables=tables)


def _a001_round_trip_failures(
    state: CorruptState, property_name: str = "status"
) -> list[tuple[object, ...]]:
    """`round_trip_failures`' answer for `actor`/`a001`/`property_name` alone;
    closes `state`."""
    try:
        return _rows(
            round_trip_failures(
                state.connection,
                state,
                _FORK_PATH,
                _SLICE_AT,
                _series_input([("actor", "a001", property_name)]),
            )
        )
    finally:
        state.close()


def _a001_cell(prop_status: object) -> dict[str, object]:
    """A trunk `records__actor` row for a001 with `prop__status`."""
    return {"fork_path": _FORK_PATH, "record_id": "a001", "prop__status": prop_status}


_A001_ROW = {"fork_path": _FORK_PATH, "record_id": "a001"}


def test_round_trip_failures_empty_c6_view_cannot_fail() -> None:
    state = _round_trip_state([], records_rows=[_A001_ROW])
    assert _a001_round_trip_failures(state) == []


def test_round_trip_failures_records_table_absent_cannot_fail() -> None:
    state = _round_trip_state([_series_row(10, "active")], records_spec=None)
    assert _a001_round_trip_failures(state) == []


def test_round_trip_failures_prop_column_absent_from_working_spec_cannot_fail() -> None:
    state = _round_trip_state(
        [_series_row(10, "active")],
        records_spec=_records_actor_spec(prop_status_present=False),
        records_rows=[_A001_ROW],
    )
    assert _a001_round_trip_failures(state) == []


def test_round_trip_failures_non_round_trippable_type_cannot_fail() -> None:
    state = _round_trip_state(
        [_series_row(10, "active")],
        records_spec=_records_actor_spec(prop_status_type="TIMESTAMP"),
        records_rows=[_a001_cell("active")],
    )
    assert _a001_round_trip_failures(state) == []


def test_round_trip_failures_missing_records_row_fails() -> None:
    state = _round_trip_state([_series_row(10, "active")], records_rows=[])
    assert _a001_round_trip_failures(state) == [_A001_STATUS]


def test_round_trip_failures_null_records_cell_fails() -> None:
    state = _round_trip_state(
        [_series_row(10, "active")], records_rows=[_a001_cell(None)]
    )
    assert _a001_round_trip_failures(state) == [_A001_STATUS]


def test_round_trip_failures_mismatched_value_fails() -> None:
    state = _round_trip_state(
        [_series_row(10, "active")], records_rows=[_a001_cell("pending")]
    )
    assert _a001_round_trip_failures(state) == [_A001_STATUS]


def test_round_trip_failures_matching_value_passes() -> None:
    state = _round_trip_state(
        [_series_row(10, "active")], records_rows=[_a001_cell("active")]
    )
    assert _a001_round_trip_failures(state) == []


def test_round_trip_failures_bigint_cell_encodes_through_same_codec() -> None:
    state = _round_trip_state(
        [_series_row(10, "42", property_name="count")],
        records_spec=_actor_prop_spec("prop__count", "BIGINT"),
        records_rows=[{**_A001_ROW, "prop__count": 42}],
    )
    assert _a001_round_trip_failures(state, "count") == []


def test_round_trip_failures_double_cell_encodes_via_repr_float() -> None:
    state = _round_trip_state(
        [_series_row(10, repr(3.14), property_name="score")],
        records_spec=_actor_prop_spec("prop__score", "DOUBLE"),
        records_rows=[{**_A001_ROW, "prop__score": 3.14}],
    )
    assert _a001_round_trip_failures(state, "score") == []


def test_round_trip_failures_boolean_cell_encodes_lowercase() -> None:
    state = _round_trip_state(
        [_series_row(10, "true", property_name="flag")],
        records_spec=_actor_prop_spec("prop__flag", "BOOLEAN"),
        records_rows=[{**_A001_ROW, "prop__flag": True}],
    )
    assert _a001_round_trip_failures(state, "flag") == []


def test_round_trip_failures_working_history_table_absent_raises() -> None:
    state = _round_trip_state([], include_history=False)
    with pytest.raises(CorruptError):
        _a001_round_trip_failures(state)


def test_round_trip_failures_conflicting_duplicate_after_matching_original_fails() -> (
    None
):
    """Every (fork_path, record_id) match is evaluated -- the real check's
    LEFT JOIN fans the anchor out over a `duplicate_rows` conflicting
    duplicate; the matching original must not mask it."""
    state = _round_trip_state(
        [_series_row(10, "active")],
        records_rows=[_a001_cell("active"), _a001_cell("pending")],
    )
    assert _a001_round_trip_failures(state) == [_A001_STATUS]


def test_round_trip_failures_conflicting_duplicate_before_matching_original_fails() -> (
    None
):
    state = _round_trip_state(
        [_series_row(10, "active")],
        records_rows=[_a001_cell("pending"), _a001_cell("active")],
    )
    assert _a001_round_trip_failures(state) == [_A001_STATUS]


def test_round_trip_failures_null_cell_duplicate_after_matching_original_fails() -> (
    None
):
    state = _round_trip_state(
        [_series_row(10, "active")],
        records_rows=[_a001_cell("active"), _a001_cell(None)],
    )
    assert _a001_round_trip_failures(state) == [_A001_STATUS]


def test_round_trip_failures_byte_identical_matching_duplicates_pass() -> None:
    state = _round_trip_state(
        [_series_row(10, "active")],
        records_rows=[_a001_cell("active"), _a001_cell("active")],
    )
    assert _a001_round_trip_failures(state) == []


def test_round_trip_failures_prop_type_with_incidental_whitespace_still_evaluated() -> (
    None
):
    """The round-trippable gate strips the type literal (a `schema_drift`
    retype stores it verbatim), matching the real `_check_c6`."""
    state = _round_trip_state(
        [_series_row(10, "active")],
        records_spec=_records_actor_spec(prop_status_type=" varchar "),
        records_rows=[_a001_cell("pending")],
    )
    assert _a001_round_trip_failures(state) == [_A001_STATUS]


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


def test_series_present_without_history_is_empty(state: CorruptState) -> None:
    """With `history` absent no series is present."""
    answer = _rows(
        series_present(state.connection, None, _FORK_PATH, _series_input(_SERIES))
    )
    assert answer == []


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


# ---------------------------------------------------------------------------
# Claim 5: a fixed statement set, whatever the key count
# ---------------------------------------------------------------------------

_SCALE_KEYS = 1000


class RecordingConnection:
    """A connection proxy recording every executed statement's text and every
    registered relation's name, delegating every call to the real connection."""

    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        self._connection = connection
        self.statements: list[str] = []
        self.relations: list[str] = []

    def register(self, name: str, table: pa.Table) -> object:
        self.relations.append(name)
        return self._connection.register(name, table)

    def execute(self, sql: str, parameters: object = None) -> duckdb.DuckDBPyConnection:
        self.statements.append(sql)
        return self._connection.execute(sql, parameters)

    def __getattr__(self, name: str) -> object:
        return getattr(self._connection, name)


def _normalized_statements(recorder: RecordingConnection) -> list[str]:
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


def _run_series_latest(
    conn: duckdb.DuckDBPyConnection, state: CorruptState, count: int
) -> object:
    return series_latest(conn, _history_data(state), _FORK_PATH, _scale_series(count))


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
    "series_latest": _run_series_latest,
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
    recorder = RecordingConnection(state.connection)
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


# ---------------------------------------------------------------------------
# Claim 5 at the operation grain: a fixed statement set, whatever the defect
# count
# ---------------------------------------------------------------------------

CELL_ROW_OPERATIONS_CONFIG = """
seed: 7
operations:
  - kind: null_cells
    target: {{table: records__doctor, columns: [prop__notes]}}
    amount: {amount}
  - kind: mutate_cells
    target: {{table: records__doctor, columns: [prop__name]}}
    amount: {amount}
    mutation: {{kind: typo}}
  - kind: duplicate_rows
    target: {{tables: [records__actor, records__doctor]}}
    amount: {amount}
  - kind: mispoint_reference
    target: {{table: records__actor, columns: [prop__doctor_id]}}
    amount: {amount}
    constraint: created_after_reference
  - kind: dangle_reference
    target: {{table: records__actor, columns: [prop__doctor_id]}}
    amount: {amount}
  - kind: insert_rows
    target: {{table: records__doctor}}
    amount: {amount}
  - kind: schema_drift
    target: {{table: records__actor}}
    rename_to: {rename_to}
    retype_to: {retype_to}
"""
"""Every cell and row operation over the `history_series` fixture, composed;
each arm fills `{amount}` and `schema_drift`'s `{rename_to}` / `{retype_to}`
(it takes no amount)."""

ARMS = {
    "count: 1": {
        "amount": "{count: 1}",
        "rename_to": "{prop__name: prop__full_name}",
        "retype_to": "{prop__wait_minutes: VARCHAR}",
    },
    "rate: 1.0": {
        "amount": "{rate: 1.0}",
        "rename_to": (
            "{prop__name: prop__full_name, prop__status: prop__state,"
            " prop__temperature_c: prop__temp_c}"
        ),
        "retype_to": "{prop__wait_minutes: VARCHAR}",
    },
}
"""Each arm's label and the fields `CELL_ROW_OPERATIONS_CONFIG` takes: the
`rate: 1.0` arm declares more defects of every operation than `count: 1` --
`schema_drift` by renaming more columns. Both arms retype one column: each
retype's cast is its own statement, sized by `retype_to`, not by a draw."""

_CELL_ROW_OPERATIONS = (
    "null_cells",
    "mutate_cells",
    "duplicate_rows",
    "mispoint_reference",
    "dangle_reference",
    "insert_rows",
    "schema_drift",
)


class StatementCountingCorrupter:
    """Wraps an operation handler, adding the statements each `apply` issues
    on the state's (recording) working connection to its kind's count."""

    def __init__(self, handler: Corrupter, statements: Counter[str]) -> None:
        self._handler = handler
        self._statements = statements

    def apply(
        self,
        state: CorruptState,
        operation: CorruptOperation,
        rule: str,
        rng: random.Random,
        fork_path: str,
        sidecar: Sidecar,
    ) -> OperationOutcome:
        recorder = cast("RecordingConnection", state.connection)
        before = len(recorder.statements)
        outcome = self._handler.apply(state, operation, rule, rng, fork_path, sidecar)
        self._statements[outcome.kind] += len(recorder.statements) - before
        return outcome


def operation_statements(
    emit_dir: Path, scratch: Path, arm: str
) -> dict[str, tuple[int, int]]:
    """Corrupt `emit_dir` with `CELL_ROW_OPERATIONS_CONFIG` filled with
    `ARMS[arm]` through `corrupt_emit`, returning each operation kind's
    `(statements, defects)`: the statements it issued on the working
    connection and the defects `defects.json` declares for it."""
    label = arm.replace(": ", "-")
    config_path = scratch / f"corrupt-{label}.yaml"
    config_path.write_text(
        CELL_ROW_OPERATIONS_CONFIG.format(**ARMS[arm]), encoding="utf-8"
    )
    out_dir = scratch / f"out-{label}"
    statements: Counter[str] = Counter()
    registry = {
        kind: StatementCountingCorrupter(handler, statements)
        for kind, handler in CORRUPTER_REGISTRY.items()
    }
    with (
        mock.patch(
            "fabulexa_forge.corrupters.state.connect_configured",
            lambda path: RecordingConnection(connect_configured(path)),
        ),
        mock.patch.dict(CORRUPTER_REGISTRY, registry),
        open_emit(emit_dir) as emit,
    ):
        corrupt_emit(emit, load_corrupt_config(config_path), out_dir)
    manifest = json.loads((out_dir / "defects.json").read_text(encoding="utf-8"))
    defects = Counter(defect["rule"].split("#")[0] for defect in manifest["defects"])
    return {kind: (count, defects[kind]) for kind, count in statements.items()}


@pytest.fixture(scope="module")
def arm_statements(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, dict[str, tuple[int, int]]]:
    """Each arm's per-operation `(statements, defects)` on `history_series`."""
    scratch = tmp_path_factory.mktemp("operation-statements")
    emit_dir = scratch / "emit"
    build_history_series(emit_dir)
    return {arm: operation_statements(emit_dir, scratch, arm) for arm in ARMS}


def test_arms_run_every_cell_and_row_operation(
    arm_statements: dict[str, dict[str, tuple[int, int]]],
) -> None:
    """Both arms run exactly the seven cell and row operations."""
    for counts in arm_statements.values():
        assert sorted(counts) == sorted(_CELL_ROW_OPERATIONS)


@pytest.mark.parametrize("operation", _CELL_ROW_OPERATIONS)
def test_operation_issues_same_statements_at_count_one_and_rate_one(
    operation: str, arm_statements: dict[str, dict[str, tuple[int, int]]]
) -> None:
    """Claim 5 at the operation grain: `count: 1` and `rate: 1.0` issue as many
    statements on the working connection (at least one), though the
    `rate: 1.0` arm declares strictly more defects -- a statement per defect
    would separate the arms."""
    one_statements, one_defects = arm_statements["count: 1"][operation]
    all_statements, all_defects = arm_statements["rate: 1.0"][operation]
    assert one_statements > 0
    assert all_defects > one_defects > 0
    assert all_statements == one_statements


# ---------------------------------------------------------------------------
# The impact oracles' check-exact predicates
# ---------------------------------------------------------------------------


def test_c6_failures_decides_each_series(state: CorruptState) -> None:
    """a003's cell `y` against its anchor `x` and a005's NULL cell against
    anchor `n` fail; a001's `z` (the tie broken by `value DESC`) and d001's
    BIGINT 7 against `7` pass."""
    series = _series_input(
        [
            ("actor", "a001", "status"),
            ("actor", "a003", "status"),
            ("actor", "a005", "status"),
            ("doctor", "d001", "grade"),
        ]
    )
    answer = _rows(c6_failures(state.connection, state, _FORK_PATH, _SLICE_AT, series))
    assert answer == [("actor", "a003", "status"), ("actor", "a005", "status")]


def test_c13_genesis_failures_decides_each_series(state: CorruptState) -> None:
    """a003 (created 15) has no history row at 15 and fails; a001 (created
    10) has its genesis row and passes."""
    series = _series_input([("actor", "a001", "status"), ("actor", "a003", "status")])
    answer = _rows(c13_genesis_failures(state.connection, state, series))
    assert answer == [("actor", "a003", "status", 15)]


def test_pairs_present_decides_each_pair(state: CorruptState) -> None:
    """`(actor, status)` and `(actor, legacy)` (on another fork) are in
    `history`; `(ward, name)` is not; a repeated pair answers once."""
    pairs = pair_table(
        [
            ("actor", "status"),
            ("ward", "name"),
            ("actor", "legacy"),
            ("actor", "status"),
        ]
    )
    answer = _rows(pairs_present(state.connection, _history_data(state), pairs))
    assert answer == [("actor", "legacy"), ("actor", "status")]

"""Tests for `member_timelines` / `interval_units`, the interval emit's
documented populations, and `DistortIntervalsCorrupter` (per-mode rewrites,
drafts, locators, impacts, placement, pooling, determinism, the engine
end-to-end, and claims 17, 29, 33 and 34 on the interval emits, 17 and 33
on the bed world)."""

from __future__ import annotations

import functools
import random
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pyarrow as pa
import pytest
from _support.emit_rows import member_columns
from _support.sidecar_builder import EngineKindDecl, OriginDecl, TypeDecl
from recipes._recipe_fixture import DAY, HOUR, build_recipe_emit

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.config.models import (
    Amount,
    ClusteredTemporal,
    Correlated,
    CorruptConfig,
    DeleteRows,
    DistortIntervals,
    DuplicateRows,
    EntityScoped,
    MutateCells,
    MutationSentinel,
    NullCells,
    SchemaDrift,
    Target,
)
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.corrupters.impact.drafts import CellAct, ResolutionScope
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.operations.delete_rows import DeleteRowsCorrupter
from fabulexa_forge.corrupters.operations.distort_intervals import (
    DistortIntervalsCorrupter,
    interval_units,
    member_timelines,
)
from fabulexa_forge.corrupters.operations.duplicate_rows import DuplicateRowsCorrupter
from fabulexa_forge.corrupters.operations.mutate_cells import MutateCellsCorrupter
from fabulexa_forge.corrupters.operations.null_cells import NullCellsCorrupter
from fabulexa_forge.corrupters.operations.schema_drift import SchemaDriftCorrupter
from fabulexa_forge.corrupters.state import CorruptState
from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader import conformance, open_emit
from fabulexa_forge.reader.sidecar import Sidecar

from .._claims import corrupt_and_validate
from .._helpers import (
    CallOrderRandom,
    FixedSampleRandom,
    column_spec,
    declared_sidecar,
    table_spec,
    working_table,
)
from .._intervals import (
    INTERVAL_TABLE,
    JOIN_ORDER_ROW_0,
    SLICE_AT,
    build_interval_timelines,
    build_join_order_pair,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from fabulexa_forge.corrupters.impact.drafts import AppliedOperation
    from fabulexa_forge.corrupters.manifest import DefectRecord
    from fabulexa_forge.reader.sidecar import TableSpec

_FORK_PATH = "trunk"
_SLICE_AT = 100
_HOLDERS = "membership__actor__capacity__holders"
_WARD = "membership__ward__capacity__holders"
_TEAM_HOLDERS = "membership__team__capacity__holders"

_HOLDER_ELEMENTS = (
    {"name": "elem__tag", "type": "VARCHAR"},
    *member_columns("subject", ("doctor",)),
)
_ACTOR = TypeDecl(
    name="actor",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={"capacity__holders": _HOLDER_ELEMENTS},
)
_WARD_TYPE = TypeDecl(
    name="ward",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={"capacity__holders": _HOLDER_ELEMENTS},
)
_DOCTOR = TypeDecl(
    name="doctor", role="dimension", origins=(OriginDecl("listed", "listed"),)
)
_QUEUE = EngineKindDecl(
    name="engine__queue", role="dimension", description="A wait line.", columns=()
)


@functools.cache
def _handler_sidecar(*, slice_at: int = _SLICE_AT) -> Sidecar:
    """The declaration-backed sidecar, its sole trunk branch sliced at
    `slice_at`: actor and ward (each a unit-capacity type whose
    `capacity__holders` collection carries an `elem__tag` and a doctor
    member), doctor, and the capacities' queue."""
    with tempfile.TemporaryDirectory() as dest:
        return declared_sidecar(
            Path(dest),
            types=(_ACTOR, _WARD_TYPE, _DOCTOR),
            lifecycles=(),
            engine_kinds=(_QUEUE,),
            extra=None,
            slice_at=slice_at,
        )


def _table_spec(name: str) -> TableSpec:
    return next(spec for spec in _handler_sidecar().tables() if spec.name == name)


def _membership_spec() -> TableSpec:
    return _table_spec(_HOLDERS)


def _row(
    record_id: str,
    joined: int,
    left: int | None,
    *,
    tag: str | None = "tag",
    doctor_id: str = "d1",
    fork_path: str = _FORK_PATH,
) -> dict[str, object]:
    return {
        "fork_path": fork_path,
        "record_id": record_id,
        "joined_sim_time": joined,
        "left_sim_time": left,
        "elem__tag": tag,
        "member__subject__kind": "doctor",
        "member__subject__id": doctor_id,
    }


def _with_join_index(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """`rows` with each row's contract `join_index`: dense from 0 per
    `(fork_path, record_id)`, by `joined_sim_time` then list position."""
    in_join_order = sorted(
        range(len(rows)), key=lambda i: cast("int", rows[i]["joined_sim_time"])
    )
    joins_so_far: dict[tuple[object, object], int] = {}
    join_index: dict[int, int] = {}
    for i in in_join_order:
        owner = (rows[i]["fork_path"], rows[i]["record_id"])
        join_index[i] = joins_so_far.get(owner, 0)
        joins_so_far[owner] = join_index[i] + 1
    return [{**row, "join_index": join_index[i]} for i, row in enumerate(rows)]


def _table(rows: list[dict[str, object]]) -> "pa.Table":
    return working_table(_membership_spec(), _with_join_index(rows)).data


def _grouped_timelines(data: "pa.Table", fork_path: str) -> tuple[tuple[int, ...], ...]:
    """`member_timelines`' result grouped into one tuple of physical row
    indices per timeline, in timeline order."""
    state = CorruptState(tables={})
    try:
        timelines = member_timelines(state, data, fork_path)
    finally:
        state.close()
    grouped: dict[int, list[int]] = {}
    for row, timeline in zip(
        timelines.column("row").to_pylist(), timelines.column("timeline").to_pylist()
    ):
        grouped.setdefault(timeline, []).append(row)
    return tuple(tuple(rows) for _timeline, rows in sorted(grouped.items()))


def _grouped_units(
    mode: str,
    timelines: tuple[tuple[int, ...], ...],
    data: "pa.Table",
    population: frozenset[int],
    slice_at: int,
) -> tuple[tuple[int, int | None], ...]:
    """`interval_units` over grouped `timelines`, its units as
    `(mutated, successor)` pairs."""
    successors = [
        timeline[position + 1] if position + 1 < len(timeline) else None
        for timeline in timelines
        for position in range(len(timeline))
    ]
    timeline_table = pa.table(
        {
            "row": pa.array(
                [row for timeline in timelines for row in timeline], type=pa.int64()
            ),
            "successor": pa.array(successors, type=pa.int64()),
        }
    )
    state = CorruptState(tables={})
    try:
        units = interval_units(
            state,
            mode,
            timeline_table,
            data,
            pa.array(sorted(population), type=pa.int64()),
            slice_at,
        )
    finally:
        state.close()
    return tuple(
        zip(units.column("mutated").to_pylist(), units.column("successor").to_pylist())
    )


# ---------------------------------------------------------------------------
# member_timelines: identity, NULL grouping, ordering, fork_path
# ---------------------------------------------------------------------------


def test_timeline_identity_groups_by_record_and_all_elements() -> None:
    """Rows sharing (record_id, every element value) group into one timeline."""
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 30, 40),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    assert timelines == ((0, 1),)


def test_differing_elem_value_yields_distinct_timelines() -> None:
    data = _table(
        [
            _row("a1", 10, 20, tag="x"),
            _row("a1", 30, 40, tag="y"),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    assert len(timelines) == 2
    assert {t for t in timelines} == {(0,), (1,)}


def test_differing_member_id_yields_distinct_timelines() -> None:
    data = _table(
        [
            _row("a1", 10, 20, doctor_id="d1"),
            _row("a1", 30, 40, doctor_id="d2"),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    assert len(timelines) == 2


def test_null_in_same_elem_column_groups_together() -> None:
    """Two rows of one record_id, both NULL in the same elem column, group
    into one timeline -- NULL groups with NULL."""
    data = _table(
        [
            _row("a1", 10, 20, tag=None),
            _row("a1", 30, 40, tag=None),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    assert timelines == ((0, 1),)


def test_null_vs_non_null_elem_value_yields_distinct_timelines() -> None:
    data = _table(
        [
            _row("a1", 10, 20, tag=None),
            _row("a1", 10, 20, tag="present"),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    assert len(timelines) == 2


def test_within_timeline_order_is_joined_ascending() -> None:
    data = _table(
        [
            _row("a1", 30, 40),
            _row("a1", 10, 20),
        ]
    )
    (timeline,) = _grouped_timelines(data, _FORK_PATH)
    assert timeline == (1, 0)


def test_joined_tie_breaks_by_canonical_content_order() -> None:
    """A joined_sim_time tie within one timeline orders by canonical content
    (here, left_sim_time ascending, since every other column ties)."""
    data = _table(
        [
            _row("a1", 10, 25),
            _row("a1", 10, 20),
        ]
    )
    (timeline,) = _grouped_timelines(data, _FORK_PATH)
    assert timeline == (1, 0)  # left=20 sorts before left=25


def test_byte_identical_rows_order_deterministically_across_calls() -> None:
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 10, 20),
        ]
    )
    first = _grouped_timelines(data, _FORK_PATH)
    second = _grouped_timelines(data, _FORK_PATH)
    assert first == second


def test_timeline_order_is_first_row_canonical_content_order() -> None:
    data = _table(
        [
            _row("b1", 10, 20),
            _row("a1", 10, 20),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    assert timelines == ((1,), (0,))


def test_fork_path_narrows_out_other_branches() -> None:
    data = _table(
        [
            _row("a1", 10, 20, fork_path="trunk"),
            _row("a1", 10, 20, fork_path="trunk@fork"),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    assert timelines == ((0,),)


def test_missing_structural_column_raises() -> None:
    spec = table_spec(
        _HOLDERS,
        "membership",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("left_sim_time", "BIGINT"),
        ),
        record_kind="actor",
        property_="capacity__holders",
    )
    data = working_table(spec, [{"fork_path": "trunk", "record_id": "a1"}]).data
    with pytest.raises(CorruptError):
        _grouped_timelines(data, _FORK_PATH)


def test_empty_table_yields_empty_timelines() -> None:
    assert _grouped_timelines(_table([]), _FORK_PATH) == ()


# ---------------------------------------------------------------------------
# interval_units: overlap
# ---------------------------------------------------------------------------


def test_overlap_pairs_adjacent_rows_keyed_on_a() -> None:
    """A is a pair's mutated row of at most one pair; the last row of a
    timeline is no pair's A."""
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 25, 35),
            _row("a1", 40, 50),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    units = _grouped_units("overlap", timelines, data, population, _SLICE_AT)
    assert units == ((0, 1), (1, 2))


def test_overlap_excludes_a_with_null_left() -> None:
    data = _table(
        [
            _row("a1", 10, None),
            _row("a1", 25, 35),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    units = _grouped_units("overlap", timelines, data, population, _SLICE_AT)
    assert units == ()


def test_overlap_excludes_b_with_span_under_2() -> None:
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 25, 26),  # span 1
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    units = _grouped_units("overlap", timelines, data, population, _SLICE_AT)
    assert units == ()


def test_overlap_open_b_uses_slice_at_as_boundary() -> None:
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 96, None),  # slice_at(100) - 96 = 4 >= 2
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    units = _grouped_units("overlap", timelines, data, population, _SLICE_AT)
    assert units == ((0, 1),)

    data_close = _table(
        [
            _row("a2", 10, 20),
            _row("a2", 99, None),  # slice_at(100) - 99 = 1 < 2
        ]
    )
    timelines_close = _grouped_timelines(data_close, _FORK_PATH)
    population_close = frozenset(range(data_close.num_rows))
    units_close = _grouped_units(
        "overlap", timelines_close, data_close, population_close, _SLICE_AT
    )
    assert units_close == ()


# ---------------------------------------------------------------------------
# interval_units: gap
# ---------------------------------------------------------------------------


def test_gap_requires_closed_span_at_least_2() -> None:
    data = _table(
        [
            _row("a1", 10, 12),  # span 2 -- qualifies
            _row("a2", 10, 11),  # span 1 -- excluded
            _row("a3", 10, 10),  # span 0 -- excluded
            _row("a4", 10, None),  # open -- excluded
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    units = _grouped_units("gap", timelines, data, population, _SLICE_AT)
    (row_index, successor) = units[0]
    assert len(units) == 1
    assert successor is None
    assert data.column("record_id")[row_index].as_py() == "a1"


# ---------------------------------------------------------------------------
# interval_units: left_before_join
# ---------------------------------------------------------------------------


def test_left_before_join_requires_strict_inversion_source() -> None:
    data = _table(
        [
            _row("a1", 10, 11),  # left > joined -- qualifies
            _row("a2", 10, 10),  # left == joined -- excluded
            _row("a3", 10, None),  # open -- excluded
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    units = _grouped_units("left_before_join", timelines, data, population, _SLICE_AT)
    (row_index, successor) = units[0]
    assert len(units) == 1
    assert successor is None
    assert data.column("record_id")[row_index].as_py() == "a1"


# ---------------------------------------------------------------------------
# where semantics: population_indices decides unit membership, not adjacency
# ---------------------------------------------------------------------------


def test_pair_qualifies_when_a_included_even_if_b_excluded() -> None:
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 25, 35),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset({0})
    units = _grouped_units("overlap", timelines, data, population, _SLICE_AT)
    assert units == ((0, 1),)


def test_pair_excluded_when_a_excluded_even_if_b_included() -> None:
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 25, 35),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset({1})
    units = _grouped_units("overlap", timelines, data, population, _SLICE_AT)
    assert units == ()


def test_single_row_unit_qualifies_iff_included() -> None:
    data = _table([_row("a1", 10, 15)])
    timelines = _grouped_timelines(data, _FORK_PATH)
    included = _grouped_units("gap", timelines, data, frozenset({0}), _SLICE_AT)
    excluded = _grouped_units("gap", timelines, data, frozenset(), _SLICE_AT)
    assert included == ((0, None),)
    assert excluded == ()


def test_adjacency_identical_with_and_without_narrowing() -> None:
    data = _table(
        [
            _row("a1", 10, 20),
            _row("a1", 25, 35),
        ]
    )
    timelines_full = _grouped_timelines(data, _FORK_PATH)
    narrow_population = frozenset({0})
    full_population = frozenset(range(data.num_rows))
    narrow_units = _grouped_units(
        "overlap", timelines_full, data, narrow_population, _SLICE_AT
    )
    full_units = _grouped_units(
        "overlap", timelines_full, data, full_population, _SLICE_AT
    )
    assert narrow_units == full_units == ((0, 1),)


# ---------------------------------------------------------------------------
# Unit order, unknown mode, empty population
# ---------------------------------------------------------------------------


def test_unit_order_is_timeline_major_position_minor() -> None:
    data = _table(
        [
            _row("b1", 10, 15),
            _row("a1", 10, 15),
        ]
    )
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    units = _grouped_units("gap", timelines, data, population, _SLICE_AT)
    # a1 (index 1) orders first (canonical order), then b1 (index 0)
    assert units == ((1, None), (0, None))


def test_unknown_mode_raises_corrupt_error() -> None:
    data = _table([_row("a1", 10, 20)])
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    with pytest.raises(CorruptError):
        _grouped_units("bogus", timelines, data, population, _SLICE_AT)


def test_no_qualifying_units_yields_empty_tuple() -> None:
    data = _table([_row("a1", 10, None)])  # lone open interval
    timelines = _grouped_timelines(data, _FORK_PATH)
    population = frozenset(range(data.num_rows))
    for mode in ("overlap", "gap", "left_before_join"):
        assert _grouped_units(mode, timelines, data, population, _SLICE_AT) == ()


# ---------------------------------------------------------------------------
# The interval emit: build_interval_timelines
# ---------------------------------------------------------------------------


def _interval_working(emit_dir: Path, table: str = INTERVAL_TABLE) -> "pa.Table":
    """The emit's working membership `table` (the interval emit's by
    default), read through the reader."""
    with open_emit(emit_dir) as emit:
        return emit.query_typed(f"SELECT * FROM {quote_identifier(table)}", ()).data


def _unit_owners(
    units: tuple[tuple[int, int | None], ...], working: "pa.Table"
) -> list[tuple[str, int]]:
    """Each unit's mutated row as its `(record_id, join_index)` identity."""
    record_ids = working.column("record_id").to_pylist()
    join_indices = working.column("join_index").to_pylist()
    return [(record_ids[a], join_indices[a]) for a, _b in units]


def test_interval_emit_is_conformant_and_yields_documented_populations(
    tmp_path: Path,
) -> None:
    """`validate` passes on the interval emit, which yields nine timelines
    (c005's co-joining siblings and c006's NULL/non-NULL pair split in two);
    `overlap` pairs c001 (claim 33), c002 (open B, read at slice_at) and c007;
    `gap` and `left_before_join` take every closed row; c004's lone open
    interval is in no population; and a `where` decides only A's membership."""
    build_interval_timelines(tmp_path)
    with open_emit(tmp_path) as emit:
        result = conformance.validate(emit)
        assert result.ok, [
            (check.check, check.messages)
            for check in result.results
            if not check.passed
        ]
        branch = emit.sidecar.branches()[0]
    working = _interval_working(tmp_path)

    timelines = _grouped_timelines(working, branch.fork_path)
    assert len(timelines) == 9

    population = frozenset(range(working.num_rows))
    overlap_units = _grouped_units(
        "overlap", timelines, working, population, branch.slice_at
    )
    assert _unit_owners(overlap_units, working) == [
        ("c001", 0),
        ("c002", 0),
        ("c007", 0),
    ]

    closed_rows = [
        ("c001", 0),
        ("c001", 1),
        ("c002", 0),
        ("c003", 0),
        ("c005", 0),
        ("c005", 1),
        ("c006", 0),
        ("c006", 1),
        ("c007", 0),
        ("c007", 1),
    ]
    for mode in ("gap", "left_before_join"):
        units = _grouped_units(mode, timelines, working, population, branch.slice_at)
        assert sorted(_unit_owners(units, working)) == closed_rows

    joined = working.column("joined_sim_time").to_pylist()
    record_ids = working.column("record_id").to_pylist()
    c007_rows = [i for i, record_id in enumerate(record_ids) if record_id == "c007"]
    early = frozenset(i for i in c007_rows if joined[i] < 50)
    late = frozenset(i for i in c007_rows if joined[i] >= 50)
    early_units = _grouped_units("overlap", timelines, working, early, branch.slice_at)
    assert _unit_owners(early_units, working) == [("c007", 0)]
    assert _grouped_units("overlap", timelines, working, late, branch.slice_at) == ()


# ---------------------------------------------------------------------------
# DistortIntervalsCorrupter: fixtures, sidecar, state, apply helper
# ---------------------------------------------------------------------------

_HANDLER = DistortIntervalsCorrupter()


def _ward_spec() -> TableSpec:
    """A second membership-category table (canonically sorts after
    `_HOLDERS`) -- for the pooling test."""
    return _table_spec(_WARD)


def _state(rows: list[dict[str, object]]) -> CorruptState:
    return CorruptState(
        tables={_HOLDERS: working_table(_membership_spec(), _with_join_index(rows))}
    )


def _apply(
    state: CorruptState,
    mode: str,
    *,
    count: int | None = None,
    rate: float | None = None,
    where: dict[str, str] | None = None,
    seed: int = 1,
    placement: object = None,
    rng: random.Random | None = None,
    slice_at: int = _SLICE_AT,
) -> "AppliedOperation":
    amount = Amount(count=count) if count is not None else Amount(rate=rate)
    op = DistortIntervals(
        kind="distort_intervals",
        target=Target(table=_HOLDERS, where=where),
        amount=amount,
        placement=placement,
        mode=mode,
    )
    return _HANDLER.apply(
        state,
        op,
        "rule#0",
        rng if rng is not None else random.Random(seed),
        _FORK_PATH,
        _handler_sidecar(slice_at=slice_at),
    )


def _resolve(
    state: CorruptState, applied: "AppliedOperation", *, slice_at: int = _SLICE_AT
) -> "tuple[DefectRecord, ...]":
    """The applied operation's drafts resolved into defect records, as the
    engine resolves them."""
    return resolve_impacts(
        ResolutionScope(
            before=applied.before,
            state=state,
            drafts=applied.drafts,
            sidecar=_handler_sidecar(slice_at=slice_at),
            fork_path=_FORK_PATH,
            slice_at=slice_at,
        )
    )


# ---------------------------------------------------------------------------
# overlap rewrite
# ---------------------------------------------------------------------------


def test_overlap_rewrite_computes_midpoint_and_stays_c10_green() -> None:
    """A.left' == B.joined + floor((B_end - B.joined) / 2); the post-state
    overlaps B.joined and A stays C10-green (A.left' >= A.joined)."""
    state = _state([_row("a1", 10, 20), _row("a1", 25, 35)])
    outcome = _apply(state, "overlap", count=1)
    assert outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts == [30, 35]  # 25 + floor((35 - 25) / 2) == 30
    assert lefts[0] > 25  # A.left' overlaps B.joined
    assert lefts[0] >= 10  # A stays C10-green
    (draft,) = outcome.drafts
    assert draft.defect_class == "overlapping_interval"
    (act,) = draft.acts
    assert isinstance(act, CellAct)
    assert (act.column, act.before, act.after) == ("left_sim_time", 20, 30)
    assert draft.location.kind == "cell"
    assert draft.location.column == "left_sim_time"
    (defect,) = _resolve(state, outcome)
    assert defect.impact == ("none",)


def test_overlap_open_b_uses_slice_at_as_rewrite_boundary() -> None:
    state = _state([_row("a1", 10, 20), _row("a1", 96, None)])
    outcome = _apply(state, "overlap", count=1, slice_at=_SLICE_AT)
    assert outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts[0] == 98  # 96 + floor((100 - 96) / 2) == 98


def test_overlap_one_defect_per_counted_unit() -> None:
    state = _state(
        [
            _row("a1", 10, 20),
            _row("a1", 25, 35),
            _row("b1", 40, 50),
            _row("b1", 55, 65),
        ]
    )
    outcome = _apply(state, "overlap", rate=1.0)
    assert outcome.units_selected == 2
    assert outcome.units_affected == 2
    assert len(outcome.drafts) == 2
    assert {d.defect_class for d in outcome.drafts} == {"overlapping_interval"}


def test_overlap_no_mutation_selected_but_not_counted() -> None:
    """A whose left_sim_time already equals the rewrite target is selected but
    not counted: no defect, units_affected excludes it, no rewrite."""
    state = _state([_row("a1", 10, 22), _row("a1", 20, 24)])
    outcome = _apply(state, "overlap", count=1)
    assert outcome.units_selected == 1
    assert outcome.units_affected == 0
    assert outcome.drafts == ()
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts == [22, 24]


def test_overlap_no_mutation_does_not_perturb_rng_consumption() -> None:
    """The no-mutation drop happens after the draw: the unit-selection draw's
    RNG calls depend only on population size and requested count, identical
    whether or not the drawn unit turns out to be no-mutation."""
    state_normal = _state(
        [_row("a1", 10, 20), _row("a1", 25, 35), _row("b1", 10, 20), _row("b1", 25, 35)]
    )
    rng_normal = CallOrderRandom(seed=5)
    _apply(state_normal, "overlap", count=1, rng=rng_normal)

    state_no_mutation = _state(
        [_row("a1", 10, 22), _row("a1", 20, 24), _row("b1", 10, 20), _row("b1", 25, 35)]
    )
    rng_no_mutation = CallOrderRandom(seed=5)
    _apply(state_no_mutation, "overlap", count=1, rng=rng_no_mutation)

    assert rng_normal.calls == rng_no_mutation.calls


# ---------------------------------------------------------------------------
# gap rewrite
# ---------------------------------------------------------------------------


def test_gap_rewrite_strict_shrink() -> None:
    state = _state([_row("a1", 10, 20)])
    outcome = _apply(state, "gap", count=1)
    assert outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts == [15]  # 10 + floor((20 - 10) / 2) == 15
    assert 10 <= lefts[0] < 20
    (draft,) = outcome.drafts
    assert draft.defect_class == "interval_gap"
    (act,) = draft.acts
    assert isinstance(act, CellAct)
    assert (act.column, act.before, act.after) == ("left_sim_time", 20, 15)
    assert draft.location.kind == "cell"
    assert draft.location.column == "left_sim_time"
    (defect,) = _resolve(state, outcome)
    assert defect.impact == ("none",)


# ---------------------------------------------------------------------------
# left_before_join rewrite
# ---------------------------------------------------------------------------


def test_left_before_join_swaps_values_and_declares_c10() -> None:
    state = _state([_row("a1", 10, 15)])
    outcome = _apply(state, "left_before_join", count=1)
    assert outcome.units_affected == 1
    data = state.tables[_HOLDERS].data
    assert data.column("joined_sim_time").to_pylist() == [15]
    assert data.column("left_sim_time").to_pylist() == [10]
    (draft,) = outcome.drafts
    assert draft.defect_class == "inverted_interval"
    assert {
        (act.column, act.before, act.after)
        for act in draft.acts
        if isinstance(act, CellAct)
    } == {("joined_sim_time", 10, 15), ("left_sim_time", 15, 10)}
    assert len(draft.acts) == 2
    assert draft.location.kind == "row"
    assert dict(draft.location.row.keys)["join_index"] == "0"
    (defect,) = _resolve(state, outcome)
    assert defect.impact == ("C10",)


def test_left_before_join_exactly_counted_rows_violate_ordering() -> None:
    state = _state([_row("a1", 10, 15), _row("b1", 20, 28)])
    outcome = _apply(state, "left_before_join", rate=1.0)
    assert outcome.units_affected == 2
    data = state.tables[_HOLDERS].data
    joined = data.column("joined_sim_time").to_pylist()
    left = data.column("left_sim_time").to_pylist()
    for j, left_value in zip(joined, left):
        assert left_value < j


# ---------------------------------------------------------------------------
# Simultaneous rewrite
# ---------------------------------------------------------------------------


def test_simultaneous_overlap_pair_rewrite_uses_operation_start_boundaries() -> None:
    """R1 is B of (R0, R1) and A of (R1, R2); R0's rewrite target is computed
    from R1's operation-start boundaries, not R1's rewritten one."""
    state = _state([_row("a1", 10, 20), _row("a1", 25, 35), _row("a1", 40, 50)])
    outcome = _apply(state, "overlap", rate=1.0)
    assert outcome.units_affected == 2
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts[0] == 30  # R1.joined(25) + floor((R1.left(35) - 25) / 2)
    assert lefts[1] == 45  # R2.joined(40) + floor((R2.left(50) - 40) / 2)


# ---------------------------------------------------------------------------
# Interval locality
# ---------------------------------------------------------------------------


def test_interval_locality_only_timing_cells_of_counted_rows_change() -> None:
    state = _state([_row("a1", 10, 20, tag="keep"), _row("a1", 25, 35, tag="keep")])
    original_spec = state.tables[_HOLDERS].spec
    outcome = _apply(state, "overlap", count=1)
    assert outcome.units_affected == 1
    table = state.tables[_HOLDERS]
    assert table.spec is original_spec
    assert table.data.num_rows == 2
    assert table.data.column("elem__tag").to_pylist() == ["keep", "keep"]
    assert table.data.column("member__subject__id").to_pylist() == ["d1", "d1"]
    assert table.data.column("joined_sim_time").to_pylist() == [10, 25]


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def test_placement_pair_weight_derives_from_earlier_row_a_not_b() -> None:
    """clustered_temporal's center/weight derivation reads each pair unit's
    earlier (A) row only: Q's A is far from the forced center even though its
    B sits right on it -- Q is excluded, not selected."""
    rows = [
        _row("p1", 500, 510),  # A of pair P: joined=500 -- inside the window
        _row("p1", 600, 610),  # B of pair P: joined=600 -- irrelevant
        _row("q1", 0, 10),  # A of pair Q: joined=0 -- outside the window
        _row("q1", 500, 505),  # B of pair Q: joined=500 -- would be "inside" if used
    ]
    state = _state(rows)
    placement = ClusteredTemporal(
        kind="clustered_temporal", column="joined_sim_time", clusters=1, width=3
    )
    outcome = _apply(
        state,
        "overlap",
        count=1,
        placement=placement,
        rng=FixedSampleRandom([500], seed=1),
    )
    assert outcome.units_selected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts[0] == 605  # P's A rewritten: 600 + floor((610 - 600) / 2)
    assert lefts[2] == 10  # Q's A untouched


def test_placement_correlated_weight_matches_a_condition() -> None:
    state = _state(
        [
            _row("x1", 10, 20, tag="MATCH"),
            _row("x1", 25, 35, tag="MATCH"),
            _row("y1", 10, 20, tag="OTHER"),
            _row("y1", 25, 35, tag="OTHER"),
        ]
    )
    placement = Correlated(
        kind="correlated", column="elem__tag", value="MATCH", weight=1e9
    )
    outcome = _apply(
        state, "overlap", count=1, placement=placement, rng=random.Random(1)
    )
    assert outcome.units_selected == 1
    data = state.tables[_HOLDERS].data
    assert data.column("record_id").to_pylist()[0] == "x1"


def test_placement_entity_scoped_universe_uses_pair_a_record_ids() -> None:
    state = _state(
        [
            _row("p1", 10, 20),
            _row("p1", 25, 35),
            _row("q1", 10, 20),
            _row("q1", 25, 35),
        ]
    )
    placement = EntityScoped(kind="entity_scoped", entities=Amount(count=1))
    outcome = _apply(
        state,
        "overlap",
        rate=1.0,
        placement=placement,
        rng=FixedSampleRandom(["p1"], seed=1),
    )
    assert outcome.units_selected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts[0] != 20  # p1's A rewritten
    assert lefts[2] == 20  # q1's A untouched


def test_placement_exact_amount_ceiling_caps_at_positive_weight_count() -> None:
    """amount.count above the positive-weight unit count draws only the
    positive-weight units, never a zero-weight one to fill the quota."""
    state = _state(
        [
            _row("p1", 10, 20),
            _row("p1", 25, 35),
            _row("q1", 10, 20),
            _row("q1", 25, 35),
            _row("r1", 10, 20),
            _row("r1", 25, 35),
        ]
    )
    placement = EntityScoped(kind="entity_scoped", entities=Amount(count=2))
    outcome = _apply(
        state,
        "overlap",
        count=10,
        placement=placement,
        rng=FixedSampleRandom(["p1", "q1"], seed=1),
    )
    assert outcome.units_selected == 2


# ---------------------------------------------------------------------------
# Pooling
# ---------------------------------------------------------------------------


def test_pooling_across_two_membership_tables_canonical_table_order() -> None:
    ward_spec = _ward_spec()
    state = CorruptState(
        tables={
            _HOLDERS: working_table(
                _membership_spec(), _with_join_index([_row("a1", 10, 20)])
            ),
            _WARD: working_table(ward_spec, _with_join_index([_row("b1", 10, 20)])),
        }
    )
    sc = _handler_sidecar()
    op = DistortIntervals(
        kind="distort_intervals",
        target=Target(category="membership"),
        amount=Amount(count=2),
        mode="gap",
    )
    outcome = _HANDLER.apply(state, op, "rule#0", random.Random(1), _FORK_PATH, sc)
    assert outcome.units_selected == 2
    assert outcome.units_affected == 2
    assert state.tables[_HOLDERS].data.column("left_sim_time").to_pylist() == [15]
    assert state.tables[_WARD].data.column("left_sim_time").to_pylist() == [15]


# ---------------------------------------------------------------------------
# Determinism / RNG order
# ---------------------------------------------------------------------------


def test_rng_order_placement_then_unit_draw_no_mode_draws() -> None:
    state = _state([_row("a1", 10, 20), _row("a1", 25, 35), _row("b1", 5, 15)])
    op = DistortIntervals(
        kind="distort_intervals",
        target=Target(table=_HOLDERS),
        amount=Amount(count=1),
        placement=EntityScoped(kind="entity_scoped", entities=Amount(count=1)),
        mode="overlap",
    )
    rng = CallOrderRandom(seed=3)
    _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, _handler_sidecar())
    assert rng.calls[0] == "sample"
    assert set(rng.calls[1:]) <= {"random"}


def test_no_mode_draws_for_any_mode() -> None:
    for mode, rows in (
        ("overlap", [_row("a1", 10, 20), _row("a1", 25, 35)]),
        ("gap", [_row("a1", 10, 20)]),
        ("left_before_join", [_row("a1", 10, 15)]),
    ):
        state = _state(rows)
        rng = CallOrderRandom(seed=3)
        _apply(state, mode, count=1, rng=rng)
        assert "uniform" not in rng.calls
        assert "gauss" not in rng.calls


def test_rerun_with_same_seed_is_identical() -> None:
    rows = [_row("a1", 10, 20), _row("a1", 25, 35), _row("b1", 5, 15)]
    state_a = _state(rows)
    state_b = _state(rows)
    outcome_a = _apply(state_a, "overlap", rate=1.0, seed=9)
    outcome_b = _apply(state_b, "overlap", rate=1.0, seed=9)
    assert outcome_a.drafts == outcome_b.drafts
    assert state_a.tables[_HOLDERS].data.equals(state_b.tables[_HOLDERS].data)


# ---------------------------------------------------------------------------
# Zero-unit population
# ---------------------------------------------------------------------------


def test_zero_unit_population_is_noop_not_error() -> None:
    """A single-interval timeline has no overlap pair -- units_selected == 0,
    no defects, no error."""
    state = _state([_row("a1", 10, 20)])
    outcome = _apply(state, "overlap", rate=1.0)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


# ---------------------------------------------------------------------------
# Engine end-to-end
# ---------------------------------------------------------------------------


def test_engine_end_to_end_preserves_rows_and_structural_conformance(
    tmp_path: Path,
) -> None:
    emit_dir = tmp_path / "interval_timelines"
    build_interval_timelines(emit_dir)
    out_dir = tmp_path / "out"
    config = CorruptConfig(
        seed=1,
        operations=[
            DistortIntervals(
                kind="distort_intervals",
                target=Target(category="membership"),
                amount=Amount(rate=1.0),
                mode="gap",
            )
        ],
    )

    with open_emit(emit_dir) as emit:
        source_rows = next(
            t.rows for t in emit.sidecar.tables() if t.name == INTERVAL_TABLE
        )
        corrupt_emit(emit, config, out_dir)

    with open_emit(out_dir) as corrupted:
        result = conformance.validate(corrupted)
        sidecar_rows = next(
            t.rows for t in corrupted.sidecar.tables() if t.name == INTERVAL_TABLE
        )
        actual_rows = (
            corrupted.query_typed(
                f"SELECT COUNT(*) AS n FROM {quote_identifier(INTERVAL_TABLE)}", ()
            )
            .data.column("n")[0]
            .as_py()
        )

    assert sidecar_rows == source_rows == actual_rows
    structural = {"C1", "C2", "C3", "C4", "C5", "C8"}
    for check in result.results:
        if check.check in structural:
            assert check.passed, f"{check.check} failed: {check.messages}"


# ---------------------------------------------------------------------------
# Claims 17, 29, 33, 34: member timelines on identity, never zero width
# ---------------------------------------------------------------------------

_RowKeys = tuple[tuple[str, str], ...]
"""A membership row's identity as a manifest locator renders it."""


def _distort_every(target: Target, mode: str) -> DistortIntervals:
    """`distort_intervals` of every unit of `target` in `mode`."""
    return DistortIntervals(
        kind="distort_intervals", target=target, amount=Amount(rate=1.0), mode=mode
    )


def _locator_keys(defect: dict[str, Any]) -> _RowKeys:
    """A membership defect's locator keys, in locator order."""
    return tuple((name, value) for name, value in defect["location"]["row"]["keys"])


def _timings(emit_dir: Path, table: str) -> dict[_RowKeys, tuple[int, int | None]]:
    """Each row of `table` in the emit at `emit_dir`, by its locator keys, as
    its `(joined_sim_time, left_sim_time)`."""
    with open_emit(emit_dir) as emit:
        rows = emit.query_typed(
            "SELECT fork_path, record_id, join_index, joined_sim_time, left_sim_time"
            f" FROM {quote_identifier(table)}",
            (),
        ).data.to_pylist()
    return {
        (
            ("fork_path", row["fork_path"]),
            ("record_id", row["record_id"]),
            ("join_index", str(row["join_index"])),
        ): (row["joined_sim_time"], row["left_sim_time"])
        for row in rows
    }


@pytest.mark.parametrize(
    ("build", "mode", "rewrites_only"),
    [
        (build_interval_timelines, "overlap", None),
        (build_interval_timelines, "gap", None),
        (build_interval_timelines, "left_before_join", None),
        # The bed world's one pair: t002 holds s001 twice (the team holders).
        (build_recipe_emit, "overlap", _TEAM_HOLDERS),
        (build_recipe_emit, "gap", None),
        (build_recipe_emit, "left_before_join", None),
    ],
    ids=lambda value: getattr(value, "__name__", None),
)
def test_claim_17_no_mode_writes_a_zero_width_interval(
    tmp_path: Path,
    build: "Callable[[Path], None]",
    mode: str,
    rewrites_only: str | None,
) -> None:
    """Claim 17: every row a mode rewrites -- at `rate: 1.0` over every
    membership table of the interval emit and of the bed world (its three) --
    keeps `left_sim_time` != `joined_sim_time`: `overlap` and `gap` leave
    `left_sim_time` > `joined_sim_time`; an inverted row's rewritten join
    exceeds its rewritten leave. A mode rewrites every membership table, or
    only `rewrites_only` where the others hold no unit."""
    corrupted = corrupt_and_validate(
        tmp_path, build, _distort_every(Target(category="membership"), mode)
    )
    rewritten_tables = {defect["location"]["table"] for defect in corrupted.defects}
    with open_emit(tmp_path / "source") as emit:
        memberships = {
            spec.name for spec in emit.sidecar.tables() if spec.category == "membership"
        }
    assert rewritten_tables == (
        memberships if rewrites_only is None else {rewrites_only}
    )
    for defect in corrupted.defects:
        joined, left = _timings(corrupted.out_dir, defect["location"]["table"])[
            _locator_keys(defect)
        ]
        assert left is not None
        if mode == "left_before_join":
            assert joined > left, defect
        else:
            assert left > joined, defect


def test_claim_29_left_before_join_locator_keys_equal_pre_operation_keys(
    tmp_path: Path,
) -> None:
    """Claim 29: a `left_before_join` locator's keys are `fork_path`,
    `record_id`, `join_index` -- one per closed row, equal to that row's
    pre-operation keys -- and name the row whose timings were swapped."""
    corrupted = corrupt_and_validate(
        tmp_path,
        build_interval_timelines,
        _distort_every(Target(table=INTERVAL_TABLE), "left_before_join"),
    )
    source = _timings(tmp_path / "source", INTERVAL_TABLE)
    rewritten = _timings(corrupted.out_dir, INTERVAL_TABLE)
    located = [_locator_keys(defect) for defect in corrupted.defects]

    assert sorted(located) == sorted(
        keys for keys, (_joined, left) in source.items() if left is not None
    )
    for keys in located:
        assert [name for name, _value in keys] == [
            "fork_path",
            "record_id",
            "join_index",
        ]
        joined, left = source[keys]
        assert rewritten[keys] == (left, joined)


def test_claim_33_member_held_twice_forms_one_timeline_and_one_overlap_pair(
    tmp_path: Path,
) -> None:
    """Claim 33: a member held twice under one owner with equal element values
    (`join_index` 0 and 1) forms one timeline -- `join_index` is identity,
    never an element value -- and one `overlap` pair."""
    build_interval_timelines(tmp_path)
    working = _interval_working(tmp_path)
    held_twice = tuple(
        i
        for i, record_id in enumerate(working.column("record_id").to_pylist())
        if record_id == "c001"
    )
    assert working.take(list(held_twice)).column("join_index").to_pylist() == [0, 1]

    timelines = _grouped_timelines(working, _FORK_PATH)
    assert held_twice in timelines
    units = _grouped_units(
        "overlap", timelines, working, frozenset(held_twice), SLICE_AT
    )
    assert units == (held_twice,)


def test_claim_33_bed_world_t002_held_twice_forms_one_timeline_and_one_overlap_pair(
    tmp_path: Path,
) -> None:
    """Claim 33, the bed world's half: t002 holds s001 twice with claim
    "float" (`join_index` 0 and 1), one timeline and the team holders' one
    `overlap` pair; `overlap` at `rate: 1.0` stretches hold 0's leave to
    2*DAY + 21h, one `overlapping_interval` of impact `none`."""
    corrupted = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        _distort_every(Target(table=_TEAM_HOLDERS), "overlap"),
    )
    working = _interval_working(tmp_path / "source", _TEAM_HOLDERS)
    held_twice = tuple(
        i
        for i, record_id in enumerate(working.column("record_id").to_pylist())
        if record_id == "t002"
    )
    assert working.take(list(held_twice)).column("join_index").to_pylist() == [0, 1]

    timelines = _grouped_timelines(working, _FORK_PATH)
    assert held_twice in timelines
    units = _grouped_units(
        "overlap",
        timelines,
        working,
        frozenset(range(working.num_rows)),
        3 * DAY,
    )
    assert units == (held_twice,)

    (defect,) = corrupted.defects
    assert defect["class"] == "overlapping_interval"
    assert defect["impact"] == ["none"]
    assert dict(_locator_keys(defect)) == {
        "fork_path": "trunk",
        "record_id": "t002",
        "join_index": "0",
    }
    assert _timings(corrupted.out_dir, _TEAM_HOLDERS)[_locator_keys(defect)] == (
        2 * DAY,
        2 * DAY + 21 * HOUR,
    )
    assert corrupted.failing == set()


@pytest.mark.parametrize(
    ("row_1_joined", "impact"),
    [(20, frozenset({"C10", "C20"})), (40, frozenset({"C10"}))],
    ids=["join_rises_past_successor", "successor_joins_after_old_leave"],
)
def test_claim_34_left_before_join_declares_c20_beside_c10_only_when_join_rises_past_successor(
    tmp_path: Path, row_1_joined: int, impact: frozenset[str]
) -> None:
    """Claim 34: `left_before_join` on row 0 of a two-row owner declares C20
    beside C10 exactly when its rewritten join (row 0's old leave) rises above
    row 1's join; with row 1 joining after row 0's old leave, C10 alone. The
    declaration agrees with `validate`."""
    _row_0_joined, row_0_left = JOIN_ORDER_ROW_0
    assert (row_1_joined < row_0_left) == ("C20" in impact)
    corrupted = corrupt_and_validate(
        tmp_path,
        functools.partial(build_join_order_pair, row_1_joined=row_1_joined),
        _distort_every(Target(table=INTERVAL_TABLE), "left_before_join"),
    )
    (defect,) = corrupted.defects
    assert dict(_locator_keys(defect))["join_index"] == "0"
    assert frozenset(defect["impact"]) == impact
    assert corrupted.failing == impact


# ---------------------------------------------------------------------------
# Composition -- other operations feeding distort_intervals, and
# distort_intervals feeding itself (DD § Composition)
# ---------------------------------------------------------------------------


def test_null_cells_then_overlap_reads_nulled_successor_at_slice_at() -> None:
    """An earlier null_cells nulling B's left_sim_time drops B from the gap /
    left_before_join populations, yet the pair still qualifies for `overlap`
    -- B's boundary now reads as slice_at."""
    state = _state([_row("a1", 10, 10), _row("a1", 15, 25)])
    null_op = NullCells(
        kind="null_cells",
        target=Target(
            table=_HOLDERS,
            where={"record_id": "a1", "joined_sim_time": "15"},
            columns=["left_sim_time"],
        ),
        amount=Amount(rate=1.0),
    )
    NullCellsCorrupter().apply(
        state, null_op, "null_b", random.Random(1), _FORK_PATH, _handler_sidecar()
    )
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts == [10, None]  # B is now open

    # B alone no longer qualifies for gap (left_sim_time non-NULL required).
    gap_outcome = _apply(state, "gap", rate=1.0, where={"joined_sim_time": "15"})
    assert gap_outcome.units_selected == 0

    # The (A, B) pair still qualifies for overlap -- B's boundary is slice_at.
    overlap_outcome = _apply(state, "overlap", rate=1.0)
    assert overlap_outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts[0] == 57  # 15 + floor((100 - 15) / 2), B read at slice_at
    assert lefts[1] is None  # B itself untouched


def test_mutate_cells_then_overlap_regroups_by_evolved_element_value() -> None:
    """An earlier mutate_cells rewriting a pair's B elem value regroups it
    into a distinct timeline from its former A -- the pair no longer exists."""
    state = _state([_row("a2", 10, 10, tag="day"), _row("a2", 15, 25, tag="day")])
    mutate_op = MutateCells(
        kind="mutate_cells",
        target=Target(
            table=_HOLDERS,
            where={"record_id": "a2", "joined_sim_time": "15"},
            columns=["elem__tag"],
        ),
        amount=Amount(rate=1.0),
        mutation=MutationSentinel(kind="sentinel", value="dusk"),
    )
    MutateCellsCorrupter().apply(
        state, mutate_op, "drift_tag", random.Random(1), _FORK_PATH, _handler_sidecar()
    )
    tags = state.tables[_HOLDERS].data.column("elem__tag").to_pylist()
    assert tags == ["day", "dusk"]  # working values now differ -- distinct timelines

    outcome = _apply(state, "overlap", rate=1.0)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_delete_rows_then_overlap_pairs_the_flanking_survivors() -> None:
    """An earlier delete_rows removing a timeline's middle interval re-derives
    adjacency over the survivors -- the flanking rows become a pair."""
    state = _state([_row("a3", 10, 20), _row("a3", 25, 35), _row("a3", 40, 50)])
    delete_op = DeleteRows(
        kind="delete_rows",
        target=Target(
            table=_HOLDERS,
            where={"record_id": "a3", "joined_sim_time": "25"},
        ),
        amount=Amount(count=1),
    )
    DeleteRowsCorrupter().apply(
        state,
        delete_op,
        "delete_middle",
        random.Random(1),
        _FORK_PATH,
        _handler_sidecar(),
    )
    data = state.tables[_HOLDERS].data
    assert data.num_rows == 2
    assert data.column("joined_sim_time").to_pylist() == [10, 40]

    outcome = _apply(state, "overlap", rate=1.0)
    assert outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts == [45, 50]  # 40 + floor((50 - 40) / 2), the flanking survivors


def test_duplicate_rows_then_overlap_pairs_with_twin_no_special_case() -> None:
    """An earlier duplicate_rows byte-identical copy joins its source row's
    timeline and forms an overlap pair with it -- no special-cased handling."""
    state = _state([_row("a4", 10, 15)])
    duplicate_op = DuplicateRows(
        kind="duplicate_rows",
        target=Target(table=_HOLDERS, where={"record_id": "a4"}),
        amount=Amount(count=1),
    )
    DuplicateRowsCorrupter().apply(
        state,
        duplicate_op,
        "duplicate_a4",
        random.Random(1),
        _FORK_PATH,
        _handler_sidecar(),
    )
    data = state.tables[_HOLDERS].data
    assert data.num_rows == 2
    assert data.column("left_sim_time").to_pylist() == [15, 15]

    outcome = _apply(state, "overlap", rate=1.0)
    assert outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts == [12, 15]  # 10 + floor((15 - 10) / 2); the twin B untouched


def test_left_before_join_then_overlap_heals_inversion_as_a() -> None:
    """A later `overlap` selecting a `left_before_join`-inverted row as its A
    rewrites A.left' to stay >= A.joined -- healing the inversion. The
    earlier `left_before_join` defect still declares C10, a sound
    over-declaration once the working state no longer violates it."""
    state = _state([_row("a5", 10, 15), _row("a5", 20, 30)])
    invert_outcome = _apply(
        state, "left_before_join", rate=1.0, where={"joined_sim_time": "10"}
    )
    assert invert_outcome.units_affected == 1
    (invert_draft,) = invert_outcome.drafts
    assert invert_draft.defect_class == "inverted_interval"
    (invert_defect,) = _resolve(state, invert_outcome)
    assert invert_defect.impact == ("C10",)
    joined = state.tables[_HOLDERS].data.column("joined_sim_time").to_pylist()
    left = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert (joined[0], left[0]) == (15, 10)  # inverted: left < joined

    overlap_outcome = _apply(state, "overlap", rate=1.0)
    assert overlap_outcome.units_affected == 1
    joined = state.tables[_HOLDERS].data.column("joined_sim_time").to_pylist()
    left = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert left[0] == 25  # 20 + floor((30 - 20) / 2)
    assert left[0] >= joined[0]  # A's inversion is healed -- the earlier C10
    # declaration now over-approximates the (healed) working state.


def test_left_before_join_then_gap_and_left_before_join_exclude_inverted_row() -> None:
    """A `left_before_join`-inverted row fails both the `gap` and
    `left_before_join` population filters -- their strict/duration thresholds
    read the working (post-inversion) values, not the operation-start ones."""
    for later_mode in ("gap", "left_before_join"):
        state = _state([_row("a6", 10, 15)])
        _apply(state, "left_before_join", rate=1.0)
        joined = state.tables[_HOLDERS].data.column("joined_sim_time").to_pylist()
        left = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
        assert (joined[0], left[0]) == (15, 10)

        outcome = _apply(state, later_mode, rate=1.0)
        assert outcome.units_selected == 0, later_mode


def test_two_distort_intervals_operations_compose_on_one_table() -> None:
    """A second `distort_intervals` operation over the same table resolves
    its population and rewrite against the first operation's output, not the
    operation-start state."""
    state = _state([_row("a7", 10, 20), _row("a7", 25, 35)])
    overlap_outcome = _apply(state, "overlap", rate=1.0)
    assert overlap_outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    assert lefts == [30, 35]  # A rewritten against B's boundaries

    gap_outcome = _apply(state, "gap", rate=1.0, where={"joined_sim_time": "10"})
    assert gap_outcome.units_affected == 1
    lefts = state.tables[_HOLDERS].data.column("left_sim_time").to_pylist()
    # 10 + floor((30 - 10) / 2) == 20, resolved against the first op's
    # output (30) -- not 15, which floor((20 - 10) / 2) would give against
    # the operation-start left_sim_time (20).
    assert lefts[0] == 20


def test_schema_drift_rename_then_timelines_group_on_evolved_schema() -> None:
    """An earlier schema_drift rename of an elem__ column does not disturb
    timeline identity -- element-field grouping reads whichever columns the
    evolved working schema currently carries, not a hard-coded name."""
    state = _state(
        [
            _row("a8", 10, 10, tag=None),
            _row("a8", 10, 10, tag="present"),
        ]
    )
    rename_op = SchemaDrift(
        kind="schema_drift",
        target=Target(table=_HOLDERS),
        rename_to={"elem__tag": "elem__renamed"},
    )
    SchemaDriftCorrupter().apply(
        state, rename_op, "rename_tag", random.Random(1), _FORK_PATH, _handler_sidecar()
    )
    working = state.tables[_HOLDERS]
    assert "elem__renamed" in working.data.schema.names
    assert "elem__tag" not in working.data.schema.names

    timelines = _grouped_timelines(working.data, _FORK_PATH)
    assert len(timelines) == 2  # NULL vs "present" still group distinctly
    assert all(len(timeline) == 1 for timeline in timelines)

"""Tests for the `mispoint_reference` corrupter handler (unconstrained mode,
Phase 1, plus the `created_after_reference` constraint, Phase 2), and the
constraint's selection on the spanning fixture end to end (sprint decision
12: `records__order` has no eligible target; three tables have one each)."""

from __future__ import annotations

import functools
import json
import random
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import run_corrupt, spanning_dir
from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    prop_column,
    reference_columns,
)

from fabulexa_forge.config.models import Amount, Correlated, MispointReference, Target
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    ResolutionScope,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.mirrors import c6_failures, series_table
from fabulexa_forge.corrupters.operations._units import (
    PooledCells,
    resolve_pooled_populations,
)
from fabulexa_forge.corrupters.operations.mispoint_reference import (
    DonorUniverse,
    MispointReferenceCorrupter,
    donor_at,
    donor_pool_size,
    is_tracked_reference,
    load_donor_universe,
    resolve_reference_write_anchor,
    tracked_reference_anchors,
)
from fabulexa_forge.corrupters.state import CorruptState
from fabulexa_forge.errors import CorruptError
from fabulexa_forge.reader.emit import open_emit

from .._helpers import CallOrderRandom, declared_sidecar, working_table

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

_FORK_PATH = "trunk"
_SLICE_AT = 100
_HANDLER = MispointReferenceCorrupter()
_MEMBERSHIP = "membership__patient__capacity__holders"

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        *reference_columns(
            "doctor_id", "doctor", history_tracked=True, temporal_class="tracked"
        ),
        *reference_columns(
            "untracked_doctor_id",
            "doctor",
            history_tracked=False,
            temporal_class="constant",
        ),
    ),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={"capacity__holders": member_columns("subject", ("doctor",))},
)

_DOCTOR = TypeDecl(
    name="doctor", role="dimension", origins=(OriginDecl("listed", "listed"),)
)

_QUEUE = EngineKindDecl(
    name="engine__queue", role="dimension", description="A wait line.", columns=()
)

_DECISIONS = "records__engine__decision"
_DECISION = EngineKindDecl(
    name="engine__decision",
    role="fact",
    description="A decision on a patient or a doctor.",
    columns=any_kind_reference_columns(
        "subject",
        ("patient", "doctor"),
        history_tracked=False,
        temporal_class="constant",
    ),
)


class _FixedRandomValues(random.Random):
    """A `random.Random` whose `.random()` returns a fixed sequence, cycling
    if exhausted -- pins `draw_weighted_sample`'s per-unit uniform draws so a
    placement-weighted test can target an exact winner (mirrors the
    `mutate_cells` test precedent; kept local since it is only needed here)."""

    def __init__(self, values: Sequence[float], seed: int = 0) -> None:
        super().__init__(seed)
        self._values = list(values)
        self._i = 0

    def random(self) -> float:
        value = self._values[self._i % len(self._values)]
        self._i += 1
        return value


# ---------------------------------------------------------------------------
# Fixture specs, state, sidecar
# ---------------------------------------------------------------------------


@functools.cache
def _sidecar() -> Sidecar:
    """The declared sidecar, its trunk sliced at `_SLICE_AT`: patient (a
    tracked and an untracked doctor reference, and a capacity__holders
    collection naming doctors), doctor, the patient's queue, and decision (an
    any-kind `subject` naming a patient or a doctor)."""
    with tempfile.TemporaryDirectory() as dest:
        return declared_sidecar(
            Path(dest),
            types=(_PATIENT, _DOCTOR),
            lifecycles=(),
            engine_kinds=(_QUEUE, _DECISION),
            extra=None,
            slice_at=_SLICE_AT,
        )


def _spec(name: str) -> TableSpec:
    return next(spec for spec in _sidecar().tables() if spec.name == name)


def _column(spec: TableSpec, name: str) -> ColumnSpec:
    return next(col for col in spec.columns if col.name == name)


def _patient_spec() -> TableSpec:
    return _spec("records__patient")


def _doctor_spec() -> TableSpec:
    return _spec("records__doctor")


def _membership_spec() -> TableSpec:
    return _spec(_MEMBERSHIP)


def _history_spec() -> TableSpec:
    return _spec("history")


def _doctors(ids: Sequence[str]) -> object:
    return working_table(
        _doctor_spec(),
        [
            {"fork_path": _FORK_PATH, "record_id": d, "record_index": i}
            for i, d in enumerate(ids)
        ],
    )


def _doctors_with_created(entries: Sequence[tuple[str, int]]) -> object:
    """A `records__doctor` working table with `created_sim_time` set per row --
    `entries` may repeat a `record_id` (duplicate rows), in which case the
    donor's creation time is the minimum among them."""
    return working_table(
        _doctor_spec(),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": d,
                "record_index": i,
                "created_sim_time": created,
            }
            for i, (d, created) in enumerate(entries)
        ],
    )


def _membership_row(
    record_id: str,
    *,
    kind: str | None = "doctor",
    id_: str | None,
    joined_sim_time: int = 5,
) -> dict[str, object]:
    return {
        "fork_path": _FORK_PATH,
        "record_id": record_id,
        "joined_sim_time": joined_sim_time,
        "join_index": 0,
        "member__subject__kind": kind,
        "member__subject__id": id_,
    }


def _apply(
    state: CorruptState, table: str, columns: list[str], count: int, seed: int = 1
) -> AppliedOperation:
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table=table, columns=columns),
        amount=Amount(count=count),
    )
    return _HANDLER.apply(
        state, op, "rule#0", random.Random(seed), _FORK_PATH, _sidecar()
    )


def _impacts(state: CorruptState, applied: AppliedOperation) -> list[tuple[str, ...]]:
    """Each draft's resolved impact, in draft order."""
    scope = ResolutionScope(
        before=applied.before,
        state=state,
        drafts=applied.drafts,
        sidecar=_sidecar(),
        fork_path=_FORK_PATH,
        slice_at=_SLICE_AT,
    )
    return [tuple(record.impact) for record in resolve_impacts(scope)]


def _pool(
    universe: DonorUniverse, current_id: str, bound: int | None
) -> tuple[str, ...]:
    """A cell's whole sorted donor pool, read through `donor_at`."""
    size = donor_pool_size(universe, current_id, bound)
    return tuple(donor_at(universe, current_id, bound, k) for k in range(size))


# ---------------------------------------------------------------------------
# Donor pool
# ---------------------------------------------------------------------------


def test_donor_pool_lexicographically_sorted() -> None:
    state = CorruptState(tables={"records__doctor": _doctors(["d3", "d1", "d2"])})
    pool = _pool(load_donor_universe(state, _FORK_PATH, "doctor", False), "d1", None)
    assert pool == ("d2", "d3")


def test_donor_pool_excludes_current_stored_id() -> None:
    state = CorruptState(tables={"records__doctor": _doctors(["d1", "d2"])})
    pool = _pool(load_donor_universe(state, _FORK_PATH, "doctor", False), "d1", None)
    assert pool == ("d2",)


def test_donor_pool_sentinel_id_trivially_excluded_when_current() -> None:
    """A previously-dangled sentinel id is eligible and its sentinel is
    trivially excluded from the pool -- only because it *is* current_id."""
    sentinel = "__dangling__0"
    state = CorruptState(tables={"records__doctor": _doctors(["d1", "d2", sentinel])})
    pool = _pool(
        load_donor_universe(state, _FORK_PATH, "doctor", False), sentinel, None
    )
    assert pool == ("d1", "d2")


def test_donor_pool_sentinel_id_is_a_legitimate_donor_otherwise() -> None:
    sentinel = "__dangling__0"
    state = CorruptState(tables={"records__doctor": _doctors(["d1", "d2", sentinel])})
    pool = _pool(load_donor_universe(state, _FORK_PATH, "doctor", False), "d1", None)
    assert sentinel in pool


def test_resolve_donor_pool_absent_target_table_raises_corrupt_error() -> None:
    state = CorruptState(tables={})
    with pytest.raises(CorruptError, match="records__doctor"):
        load_donor_universe(state, _FORK_PATH, "doctor", False)


# ---------------------------------------------------------------------------
# Constrained donor pool (`created_after_reference`)
# ---------------------------------------------------------------------------


def test_constrained_donor_pool_excludes_donor_created_at_or_before_anchor() -> None:
    """Boundary: a donor created exactly *at* the anchor is excluded --
    the constraint is a strict `>`."""
    state = CorruptState(
        tables={
            "records__doctor": _doctors_with_created(
                [("d1", 0), ("d2", 10), ("d3", 11)]
            )
        }
    )
    pool = _pool(load_donor_universe(state, _FORK_PATH, "doctor", True), "d1", 10)
    assert pool == ("d3",)


def test_constrained_donor_pool_creation_time_is_minimum_among_duplicate_rows() -> None:
    """A donor's creation time under exact duplicates is the minimum
    `created_sim_time` among its rows."""
    state = CorruptState(
        tables={
            "records__doctor": _doctors_with_created(
                [("d2", 20), ("d2", 5), ("d3", 12)]
            )
        }
    )
    pool = _pool(load_donor_universe(state, _FORK_PATH, "doctor", True), "d1", 10)
    assert pool == ("d3",)


def test_constrained_donor_pool_empty_when_no_donor_created_late_enough() -> None:
    state = CorruptState(
        tables={"records__doctor": _doctors_with_created([("d1", 0), ("d2", 5)])}
    )
    pool = _pool(load_donor_universe(state, _FORK_PATH, "doctor", True), "d1", 100)
    assert pool == ()


@pytest.mark.parametrize("current_id", ["d1", "d2", "d4", "absent"])
@pytest.mark.parametrize("bound", [None, -1, 0, 5, 10, 11, 12, 100])
def test_donor_pool_size_and_donors_equal_the_filtered_universe(
    current_id: str, bound: int | None
) -> None:
    """`donor_pool_size` and `donor_at` read the pool as the sorted universe
    ids, `current_id` excluded, created strictly after `bound` (each id's
    minimum `created_sim_time`), current id present or absent."""
    # Arrange
    entries = [("d3", 11), ("d1", 0), ("d2", 10), ("d2", 12), ("d4", 11)]
    state = CorruptState(tables={"records__doctor": _doctors_with_created(entries)})
    universe = load_donor_universe(state, _FORK_PATH, "doctor", bound is not None)
    created: dict[str, int] = {}
    for record_id, sim_time in entries:
        created[record_id] = min(sim_time, created.get(record_id, sim_time))
    expected = tuple(
        record_id
        for record_id in sorted(created)
        if record_id != current_id and (bound is None or created[record_id] > bound)
    )

    # Act
    pool = _pool(universe, current_id, bound)

    # Assert
    assert pool == expected


# ---------------------------------------------------------------------------
# Write anchor (`resolve_reference_write_anchor`)
# ---------------------------------------------------------------------------


def _write_anchor(
    state: CorruptState, table: object, column: object, row: dict[str, object]
) -> int:
    """`resolve_reference_write_anchor` for one cell of `records__patient`'s
    first population row, its tracked anchor read as the operation reads it
    (`tracked_reference_anchors` over the pooled column)."""
    tracked_anchor = None
    if is_tracked_reference(table, column):
        populations = resolve_pooled_populations(
            state, ["records__patient"], _FORK_PATH, None, _sidecar()
        )
        pool = PooledCells(tuple(populations), ((column.name,),))
        anchors = tracked_reference_anchors(state, pool, _FORK_PATH, _SLICE_AT)
        tracked_anchor = anchors[(0, column.name)][0].as_py()
    return resolve_reference_write_anchor(column, row, tracked_anchor)


def test_write_anchor_membership_id_uses_joined_sim_time() -> None:
    state = CorruptState(tables={})
    row = _membership_row("p1", id_="d1", joined_sim_time=42)
    anchor = _write_anchor(
        state,
        _membership_spec(),
        _column(_membership_spec(), "member__subject__id"),
        row,
    )
    assert anchor == 42


def test_write_anchor_tracked_reference_uses_c6_anchor_sim_time() -> None:
    """The C6 anchor's sim_time (10) wins over `last_mutation_sim_time` (25):
    it is the exact write time of the current value."""
    state = _patient_state(
        "d2",
        [
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "doctor_id",
                "sim_time": 10,
                "value": "d1",
            }
        ],
        last_mutation_sim_time=25,
    )
    columns_by_name = {col.name: col for col in _patient_spec().columns}
    row = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "last_mutation_sim_time": 25,
        "prop__name": "Alice",
        "prop__doctor_id": "d2",
        "prop__untracked_doctor_id": "d1",
    }
    anchor = _write_anchor(
        state, _patient_spec(), columns_by_name["prop__doctor_id"], row
    )
    assert anchor == 10


def test_write_anchor_untracked_reference_uses_last_mutation_sim_time() -> None:
    state = _patient_state("d2", history_rows=None, last_mutation_sim_time=33)
    columns_by_name = {col.name: col for col in _patient_spec().columns}
    row = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "last_mutation_sim_time": 33,
        "prop__name": "Alice",
        "prop__doctor_id": "d1",
        "prop__untracked_doctor_id": "d2",
    }
    anchor = _write_anchor(
        state, _patient_spec(), columns_by_name["prop__untracked_doctor_id"], row
    )
    assert anchor == 33


def test_write_anchor_tracked_reference_empty_c6_view_falls_back_to_last_mutation() -> (
    None
):
    state = _patient_state("d2", history_rows=[], last_mutation_sim_time=7)
    columns_by_name = {col.name: col for col in _patient_spec().columns}
    row = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "last_mutation_sim_time": 7,
        "prop__name": "Alice",
        "prop__doctor_id": "d2",
        "prop__untracked_doctor_id": "d1",
    }
    anchor = _write_anchor(
        state, _patient_spec(), columns_by_name["prop__doctor_id"], row
    )
    assert anchor == 7


def test_write_anchor_reads_the_latest_pre_slice_working_history_row() -> None:
    """An earlier family-C rewrite of the series' events moves the anchor:
    resolution reads the working `history` state as of the operation's
    start, not a fixed early row."""
    state = _patient_state(
        "d2",
        [
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "doctor_id",
                "sim_time": 10,
                "value": "d1",
            },
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "doctor_id",
                "sim_time": 25,
                "value": "d2",
            },
        ],
        last_mutation_sim_time=25,
    )
    columns_by_name = {col.name: col for col in _patient_spec().columns}
    row = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "last_mutation_sim_time": 25,
        "prop__name": "Alice",
        "prop__doctor_id": "d2",
        "prop__untracked_doctor_id": "d1",
    }
    anchor = _write_anchor(
        state, _patient_spec(), columns_by_name["prop__doctor_id"], row
    )
    assert anchor == 25


def test_write_anchor_tracked_reference_missing_history_raises_corrupt_error() -> None:
    """A constrained run over a tracked reference with no working `history`
    table raises while resolving the cell's write anchor."""
    state = _patient_state("d2", history_rows=None)
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table="records__patient", columns=["prop__doctor_id"]),
        amount=Amount(count=1),
        constraint="created_after_reference",
    )
    with pytest.raises(CorruptError, match="working set carries no 'history' table"):
        _HANDLER.apply(state, op, "rule#0", random.Random(1), _FORK_PATH, _sidecar())


def test_write_anchor_missing_lifecycle_column_raises_corrupt_error() -> None:
    columns_by_name = {col.name: col for col in _patient_spec().columns}
    row = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "prop__name": "Alice",
        "prop__doctor_id": "d1",
        "prop__untracked_doctor_id": "d2",
        # last_mutation_sim_time deliberately omitted.
    }
    with pytest.raises(CorruptError, match="last_mutation_sim_time"):
        resolve_reference_write_anchor(
            columns_by_name["prop__untracked_doctor_id"], row, None
        )


def test_write_anchor_membership_missing_joined_sim_time_raises_corrupt_error() -> None:
    row = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "member__subject__kind": "doctor",
        "member__subject__id": "d1",
        # joined_sim_time deliberately omitted.
    }
    with pytest.raises(CorruptError, match="joined_sim_time"):
        resolve_reference_write_anchor(
            _column(_membership_spec(), "member__subject__id"), row, None
        )


# ---------------------------------------------------------------------------
# Population filters
# ---------------------------------------------------------------------------


def test_null_id_row_excluded_from_population() -> None:
    membership = working_table(_membership_spec(), [_membership_row("p1", id_=None)])
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_null_partner_kind_excludes_row_from_population() -> None:
    membership = working_table(
        _membership_spec(), [_membership_row("p1", kind=None, id_="d1")]
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    assert outcome.units_selected == 0
    assert outcome.drafts == ()


def test_absent_target_records_table_excludes_row_all_excluded_is_noop() -> None:
    membership = working_table(_membership_spec(), [_membership_row("p1", id_="d1")])
    state = CorruptState(tables={_MEMBERSHIP: membership})
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_no_other_donor_excludes_row_new_filter() -> None:
    """Filter 4 (new): the target table holds no *other* id -- an empty
    donor pool population-filters the cell, never an error."""
    membership = working_table(_membership_spec(), [_membership_row("p1", id_="d1")])
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_all_units_filtered_out_across_all_four_filters_is_noop() -> None:
    membership = working_table(
        _membership_spec(),
        [
            _membership_row("p1", id_="d1"),  # filter 4: no other doctor donor
            _membership_row(
                "p2", kind="nurse", id_="n1"
            ),  # filter 3: no records__nurse
            _membership_row("p3", id_=None),  # filter 1: NULL id
            _membership_row("p4", kind=None, id_="d1"),  # filter 2: NULL kind partner
        ],
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=4)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


# ---------------------------------------------------------------------------
# Draw discipline: slot (3) -- one randrange per selected unit
# ---------------------------------------------------------------------------


def test_slot_three_one_randrange_per_selected_unit_after_unit_draw() -> None:
    membership = working_table(
        _membership_spec(),
        [_membership_row("p1", id_="d1"), _membership_row("p2", id_="d1")],
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2", "d3"]),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table=_MEMBERSHIP, columns=["member__subject__id"]),
        amount=Amount(count=2),
    )
    rng = CallOrderRandom(seed=3)
    outcome = _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, _sidecar())
    assert outcome.units_selected == 2
    # CallOrderRandom overrides .random() without overriding .getrandbits(),
    # so CPython's internal _randbelow_without_getrandbits fallback re-enters
    # .random() incidentally inside both .sample() and .randrange() -- filter
    # that noise to see the meaningful sequence: one placement-free unit
    # draw, then one randrange per selected unit.
    meaningful_calls = [call for call in rng.calls if call != "random"]
    assert meaningful_calls == ["sample", "randrange", "randrange"]


# ---------------------------------------------------------------------------
# Rewrite: id-only, resolution by construction, reads-before-writes
# ---------------------------------------------------------------------------


def test_only_id_cell_rewritten_kind_partner_untouched() -> None:
    membership = working_table(_membership_spec(), [_membership_row("p1", id_="d1")])
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    mutated = state.tables[_MEMBERSHIP].data
    assert mutated.column("member__subject__id").to_pylist() == ["d2"]
    assert mutated.column("member__subject__kind").to_pylist() == ["doctor"]


def test_rewritten_id_resolves_in_working_target_table() -> None:
    membership = working_table(_membership_spec(), [_membership_row("p1", id_="d1")])
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2", "d3"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    donor_ids = set(
        state.tables["records__doctor"].data.column("record_id").to_pylist()
    )
    rewritten = state.tables[_MEMBERSHIP].data.column("member__subject__id")[0].as_py()
    assert rewritten in donor_ids
    assert outcome.units_affected == 1


# ---------------------------------------------------------------------------
# Pair-scoped reference writes: a records reference prop__ cell's
# mispoint co-points its ref_index__ sibling to the donor's record_index
# ---------------------------------------------------------------------------


def test_records_reference_prop_cell_copoints_ref_index_sibling() -> None:
    """Pool excludes the current id ('d1'), leaving the sole donor 'd2' --
    a deterministic draw regardless of seed."""
    state = _patient_state("d1", history_rows=[], doctors=_doctors(["d1", "d2"]))
    outcome = _apply(state, "records__patient", ["prop__doctor_id"], count=1)
    assert outcome.units_affected == 1
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__doctor_id").to_pylist() == ["d2"]
    assert mutated.column("ref_index__doctor_id").to_pylist() == [1]


def test_constrained_records_reference_copoints_ref_index_sibling() -> None:
    patients = working_table(
        _patient_spec(),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "last_mutation_sim_time": 10,
                "prop__name": "Alice",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": "d1",
            }
        ],
    )
    state = CorruptState(
        tables={
            "records__patient": patients,
            "records__doctor": _doctors_with_created([("d1", 0), ("d2", 20)]),
            "history": working_table(_history_spec(), []),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table="records__patient", columns=["prop__doctor_id"]),
        amount=Amount(count=1),
        constraint="created_after_reference",
    )
    outcome = _HANDLER.apply(
        state, op, "rule#0", random.Random(1), _FORK_PATH, _sidecar()
    )
    assert outcome.units_affected == 1
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__doctor_id").to_pylist() == ["d2"]
    assert mutated.column("ref_index__doctor_id").to_pylist() == [1]


def test_membership_member_id_mispoint_has_no_sibling_write() -> None:
    """No `ref_index__` analog on membership reference pairs -- the write
    stays scoped to the id column, exactly as today."""
    membership = working_table(_membership_spec(), [_membership_row("p1", id_="d1")])
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    assert outcome.units_affected == 1
    mutated = state.tables[_MEMBERSHIP].data
    assert mutated.column("member__subject__id").to_pylist() == ["d2"]


def test_two_selected_cells_may_draw_the_same_donor_not_shrunk_by_sibling() -> None:
    """Both cells' donor pools are resolved before any write-back, so the
    sole donor is available to both -- neither observes the other's rewrite."""
    membership = working_table(
        _membership_spec(),
        [_membership_row("p1", id_="d1"), _membership_row("p2", id_="d1")],
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=2)
    assert outcome.units_selected == 2
    assert outcome.units_affected == 2
    assert len(outcome.drafts) == 2
    mutated = state.tables[_MEMBERSHIP].data
    assert mutated.column("member__subject__id").to_pylist() == ["d2", "d2"]


# ---------------------------------------------------------------------------
# Any-kind records reference: the donor pool is the row's own kind
# ---------------------------------------------------------------------------


def _decisions(subjects: Sequence[tuple[str | None, str, int]]) -> object:
    """A `records__engine__decision` working table, one row per (kind, id,
    index) `subject` edge."""
    return working_table(
        _spec(_DECISIONS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": f"e{i}",
                "record_index": i,
                "prop__subject": subject_id,
                "ref_kind__subject": kind,
                "ref_index__subject": subject_index,
            }
            for i, (kind, subject_id, subject_index) in enumerate(subjects)
        ],
    )


def _patients(ids: Sequence[str]) -> object:
    return working_table(
        _patient_spec(),
        [
            {"fork_path": _FORK_PATH, "record_id": p, "record_index": i}
            for i, p in enumerate(ids)
        ],
    )


def test_any_kind_donor_pool_is_the_rows_kind() -> None:
    """Each any-kind row draws from `records__<its ref_kind__>`: the doctor
    row's sole donor is d2, the patient row's p2 -- deterministic regardless
    of seed. The id and its `ref_index__` take the donor's; `ref_kind__` is
    unchanged."""
    state = CorruptState(
        tables={
            _DECISIONS: _decisions([("doctor", "d1", 0), ("patient", "p1", 0)]),
            "records__doctor": _doctors(["d1", "d2"]),
            "records__patient": _patients(["p1", "p2"]),
        }
    )
    outcome = _apply(state, _DECISIONS, ["prop__subject"], count=2)
    assert outcome.units_affected == 2
    mutated = state.tables[_DECISIONS].data
    assert mutated.column("prop__subject").to_pylist() == ["d2", "p2"]
    assert mutated.column("ref_index__subject").to_pylist() == [1, 1]
    assert mutated.column("ref_kind__subject").to_pylist() == ["doctor", "patient"]


@pytest.mark.parametrize(
    "subject",
    [
        pytest.param((None, "d1", 0), id="null_kind"),
        pytest.param(("patient", "p1", 0), id="kind_table_absent"),
    ],
)
def test_any_kind_row_with_unresolvable_kind_excluded_from_population(
    subject: tuple[str | None, str, int],
) -> None:
    """An any-kind row whose `ref_kind__` is NULL, or names a kind whose
    records table is absent from the working state (no `records__patient`),
    is population-filtered: nothing is mispointed."""
    state = CorruptState(
        tables={
            _DECISIONS: _decisions([subject]),
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    outcome = _apply(state, _DECISIONS, ["prop__subject"], count=1)
    assert outcome.units_selected == 0
    assert outcome.drafts == ()
    assert state.tables[_DECISIONS].data.column("prop__subject").to_pylist() == [
        subject[1]
    ]


# ---------------------------------------------------------------------------
# Impact
# ---------------------------------------------------------------------------


def _patient_state(
    prop_doctor_id: str,
    history_rows: list[dict[str, object]] | None = None,
    *,
    last_mutation_sim_time: int = 20,
    doctors: object | None = None,
) -> CorruptState:
    patients = working_table(
        _patient_spec(),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "last_mutation_sim_time": last_mutation_sim_time,
                "prop__name": "Alice",
                "prop__doctor_id": prop_doctor_id,
                "prop__untracked_doctor_id": "d1",
            }
        ],
    )
    tables: dict[str, object] = {
        "records__patient": patients,
        "records__doctor": doctors if doctors is not None else _doctors(["d1", "d2"]),
    }
    if history_rows is not None:
        tables["history"] = working_table(_history_spec(), history_rows)
    return CorruptState(tables=tables)


def _c6_fails(state: CorruptState) -> bool:
    """Whether `p1`'s `doctor_id` series fails C6 on the post-write state,
    read through the validate-exact mirror (`c6_failures`)."""
    key = ("patient", "doctor_id", "p1")
    failing = c6_failures(
        state.connection, state, _FORK_PATH, _SLICE_AT, series_table([key])
    )
    return failing.num_rows > 0


def test_tracked_prop_reference_post_write_round_trip_fails_declares_c6() -> None:
    """The post-write cell ("d2") diverges from the series' anchor value
    ("d1") -- C6."""
    state = _patient_state(
        "d2",
        [
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "doctor_id",
                "sim_time": 10,
                "value": "d1",
            }
        ],
    )
    assert _c6_fails(state)


def test_donor_equal_to_anchor_is_not_c6_heal_case() -> None:
    """The donor coincidentally equals the series' anchor value -- the
    post-write round trip succeeds (actual-divergence stance): not C6."""
    state = _patient_state(
        "d2",
        [
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "doctor_id",
                "sim_time": 10,
                "value": "d2",
            }
        ],
    )
    assert not _c6_fails(state)


# ---------------------------------------------------------------------------
# Mechanics
# ---------------------------------------------------------------------------


def test_units_affected_equals_units_selected_equals_len_defects() -> None:
    membership = working_table(_membership_spec(), [_membership_row("p1", id_="d1")])
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    assert outcome.units_selected == outcome.units_affected == len(outcome.drafts)


def test_rerun_with_same_seed_is_identical() -> None:
    def _state() -> CorruptState:
        membership = working_table(
            _membership_spec(),
            [_membership_row("p1", id_="d1"), _membership_row("p2", id_="d1")],
        )
        return CorruptState(
            tables={
                _MEMBERSHIP: membership,
                "records__doctor": _doctors(["d1", "d2", "d3"]),
            }
        )

    state_a, state_b = _state(), _state()
    outcome_a = _apply(state_a, _MEMBERSHIP, ["member__subject__id"], count=2, seed=9)
    outcome_b = _apply(state_b, _MEMBERSHIP, ["member__subject__id"], count=2, seed=9)
    assert outcome_a.drafts == outcome_b.drafts
    assert state_a.tables[_MEMBERSHIP].data.equals(state_b.tables[_MEMBERSHIP].data)


def test_correlated_placement_weights_the_draw() -> None:
    """p2's prop__name matches the correlated condition and carries a heavy
    weight; with u=0.5 for both units, its key beats p1's, so p2 is the sole
    draw regardless of row order."""
    patients = working_table(
        _patient_spec(),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "record_index": 0,
                "prop__name": "OTHER",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": "d1",
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "p2",
                "record_index": 1,
                "prop__name": "MATCH",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": "d1",
            },
        ],
    )
    state = CorruptState(
        tables={
            "records__patient": patients,
            "records__doctor": _doctors(["d1", "d2"]),
            "history": working_table(_history_spec(), []),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table="records__patient", columns=["prop__doctor_id"]),
        amount=Amount(count=1),
        placement=Correlated(
            kind="correlated", column="prop__name", value="MATCH", weight=100.0
        ),
    )
    outcome = _HANDLER.apply(
        state, op, "rule#0", _FixedRandomValues([0.5, 0.5]), _FORK_PATH, _sidecar()
    )
    assert outcome.units_selected == 1
    row_keys = dict(outcome.drafts[0].location.row.keys)
    assert row_keys["record_id"] == "p2"
    mutated = state.tables["records__patient"].data
    doctor_ids = dict(
        zip(
            mutated.column("record_id").to_pylist(),
            mutated.column("prop__doctor_id").to_pylist(),
        )
    )
    assert doctor_ids == {"p1": "d1", "p2": "d2"}


def test_where_narrows_the_population() -> None:
    membership = working_table(
        _membership_spec(),
        [_membership_row("p1", id_="d1"), _membership_row("p2", id_="d1")],
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(
            table=_MEMBERSHIP,
            columns=["member__subject__id"],
            where={"record_id": "p1"},
        ),
        amount=Amount(count=1),
    )
    outcome = _HANDLER.apply(
        state, op, "rule#0", random.Random(1), _FORK_PATH, _sidecar()
    )
    assert outcome.units_selected == 1
    row_keys = dict(outcome.drafts[0].location.row.keys)
    assert row_keys["record_id"] == "p1"
    mutated = state.tables[_MEMBERSHIP].data
    ids = dict(
        zip(
            mutated.column("record_id").to_pylist(),
            mutated.column("member__subject__id").to_pylist(),
        )
    )
    assert ids == {"p1": "d2", "p2": "d1"}


def test_membership_locator_is_cell_kind_row_ref_category_membership_excludes_member_column() -> (
    None
):
    membership = working_table(_membership_spec(), [_membership_row("p1", id_="d1")])
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors(["d1", "d2"]),
        }
    )
    outcome = _apply(state, _MEMBERSHIP, ["member__subject__id"], count=1)
    defect = outcome.drafts[0]
    assert defect.defect_class == "mispointed_reference"
    assert defect.location.kind == "cell"
    assert defect.location.table == _MEMBERSHIP
    assert defect.location.column == "member__subject__id"
    assert defect.location.row.category == "membership"
    key_names = {name for name, _ in defect.location.row.keys}
    assert key_names == {"fork_path", "record_id", "join_index"}


# ---------------------------------------------------------------------------
# Constraint (`created_after_reference`): class flip, filter 4, determinism
# ---------------------------------------------------------------------------


def test_constrained_empty_pool_filters_unit_noop() -> None:
    """Boundary: the sole other donor was created at the anchor, not after
    it -- filter 4, a data-dependent no-op."""
    membership = working_table(
        _membership_spec(), [_membership_row("p1", id_="d1", joined_sim_time=100)]
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors_with_created([("d1", 0), ("d2", 5)]),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table=_MEMBERSHIP, columns=["member__subject__id"]),
        amount=Amount(count=1),
        constraint="created_after_reference",
    )
    outcome = _HANDLER.apply(
        state, op, "rule#0", random.Random(1), _FORK_PATH, _sidecar()
    )
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_constrained_membership_mispoint_declares_point_in_time_class_and_none() -> (
    None
):
    """A constrained membership mis-point still resolves to `none`
    (impact unchanged by the constraint), but the defect class flips."""
    membership = working_table(
        _membership_spec(), [_membership_row("p1", id_="d1", joined_sim_time=5)]
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors_with_created([("d1", 0), ("d2", 10)]),
            "history": working_table(_history_spec(), []),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table=_MEMBERSHIP, columns=["member__subject__id"]),
        amount=Amount(count=1),
        constraint="created_after_reference",
    )
    outcome = _HANDLER.apply(
        state, op, "rule#0", random.Random(1), _FORK_PATH, _sidecar()
    )
    assert outcome.units_affected == 1
    defect = outcome.drafts[0]
    assert defect.defect_class == "point_in_time_dangling_reference"
    assert _impacts(state, outcome) == [("none",)]
    rewritten = state.tables[_MEMBERSHIP].data.column("member__subject__id")[0].as_py()
    assert rewritten == "d2"


def test_constrained_tracked_records_mispoint_declares_c6_on_actual_divergence() -> (
    None
):
    """A constrained tracked records mis-point still declares `C6` on actual
    divergence -- impact is unchanged by the constraint."""
    patients = working_table(
        _patient_spec(),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "last_mutation_sim_time": 10,
                "prop__name": "Alice",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": "d1",
            }
        ],
    )
    state = CorruptState(
        tables={
            "records__patient": patients,
            "records__doctor": _doctors_with_created([("d1", 0), ("d2", 20)]),
            "history": working_table(
                _history_spec(),
                [
                    {
                        "fork_path": _FORK_PATH,
                        "kind": "patient",
                        "record_id": "p1",
                        "property": "doctor_id",
                        "sim_time": 10,
                        "value": "d1",
                    }
                ],
            ),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table="records__patient", columns=["prop__doctor_id"]),
        amount=Amount(count=1),
        constraint="created_after_reference",
    )
    outcome = _HANDLER.apply(
        state, op, "rule#0", random.Random(1), _FORK_PATH, _sidecar()
    )
    assert outcome.units_affected == 1
    defect = outcome.drafts[0]
    assert defect.defect_class == "point_in_time_dangling_reference"
    assert _impacts(state, outcome) == [("C6",)]


def test_constraint_does_not_change_slot_three_rng_order() -> None:
    """Anchor resolution and constrained pool filtering read state only --
    no RNG calls -- so slot (3)'s order is unchanged by the constraint."""
    membership = working_table(
        _membership_spec(),
        [
            _membership_row("p1", id_="d1", joined_sim_time=1),
            _membership_row("p2", id_="d1", joined_sim_time=1),
        ],
    )
    state = CorruptState(
        tables={
            _MEMBERSHIP: membership,
            "records__doctor": _doctors_with_created([("d1", 0), ("d2", 5), ("d3", 5)]),
        }
    )
    op = MispointReference(
        kind="mispoint_reference",
        target=Target(table=_MEMBERSHIP, columns=["member__subject__id"]),
        amount=Amount(count=2),
        constraint="created_after_reference",
    )
    rng = CallOrderRandom(seed=3)
    outcome = _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, _sidecar())
    assert outcome.units_selected == 2
    meaningful_calls = [call for call in rng.calls if call != "random"]
    assert meaningful_calls == ["sample", "randrange", "randrange"]


def test_rerun_with_mixed_constrained_and_unconstrained_operations_is_identical() -> (
    None
):
    def _run() -> tuple[CorruptState, tuple[object, object]]:
        membership = working_table(
            _membership_spec(),
            [
                _membership_row("p1", id_="d1", joined_sim_time=1),
                _membership_row("p2", id_="d1", joined_sim_time=1),
            ],
        )
        state = CorruptState(
            tables={
                _MEMBERSHIP: membership,
                "records__doctor": _doctors_with_created(
                    [("d1", 0), ("d2", 5), ("d3", 8)]
                ),
            }
        )
        op_unconstrained = MispointReference(
            kind="mispoint_reference",
            target=Target(
                table=_MEMBERSHIP,
                columns=["member__subject__id"],
                where={"record_id": "p1"},
            ),
            amount=Amount(count=1),
        )
        op_constrained = MispointReference(
            kind="mispoint_reference",
            target=Target(
                table=_MEMBERSHIP,
                columns=["member__subject__id"],
                where={"record_id": "p2"},
            ),
            amount=Amount(count=1),
            constraint="created_after_reference",
        )
        outcome_a = _HANDLER.apply(
            state, op_unconstrained, "rule#0", random.Random(7), _FORK_PATH, _sidecar()
        )
        outcome_b = _HANDLER.apply(
            state, op_constrained, "rule#1", random.Random(7), _FORK_PATH, _sidecar()
        )
        return state, (outcome_a.drafts, outcome_b.drafts)

    state_a, defects_a = _run()
    state_b, defects_b = _run()
    assert defects_a == defects_b
    assert state_a.tables[_MEMBERSHIP].data.equals(state_b.tables[_MEMBERSHIP].data)


# ---------------------------------------------------------------------------
# `created_after_reference` on the spanning fixture (sprint decision 12)
# ---------------------------------------------------------------------------

_SPANNING_REFERENCES: dict[str, list[str]] = {
    "records__order": ["prop__customer", "prop__courier"],
    "records__courier": ["prop__capacity__queue"],
    "records__engine__queue": ["prop__courier"],
    "membership__engine__queue__waiters": ["member__subject__id"],
}
"""Each spanning table's reference columns, each mis-pointed at rate 1 under
`created_after_reference`."""

_ELIGIBLE: dict[str, tuple[str, tuple[tuple[str, str], ...], str, str]] = {
    "records__courier": (
        "prop__capacity__queue",
        (("fork_path", "trunk"), ("record_id", "r01")),
        "q01",
        "q02",
    ),
    "records__engine__queue": (
        "prop__courier",
        (("fork_path", "trunk"), ("record_id", "q01")),
        "r01",
        "r02",
    ),
    "membership__engine__queue__waiters": (
        "member__subject__id",
        (("fork_path", "trunk"), ("record_id", "q02"), ("join_index", "0")),
        "o03",
        "o02",
    ),
}
"""Per table with one eligible cell: (column, the row's defect keys, the
clean id, the one donor created after its write anchor). r01's queue is
written at 0 (q02 created at 10); q01's courier last mutates at 0 (r02
created at 10); o03 joins q02's waiters at 20 (o02 created at 25)."""

_SPANNING_SEEDS = (1, 2, 3)


@pytest.fixture(scope="module")
def constrained_spanning(tmp_path_factory: pytest.TempPathFactory) -> dict[int, Path]:
    """Seed -> the spanning fixture with every `_SPANNING_REFERENCES` table
    mis-pointed under `created_after_reference` (one operation per table)."""
    root = tmp_path_factory.mktemp("constrained_spanning")
    clean = spanning_dir(root / "clean")
    operations = [
        {
            "kind": "mispoint_reference",
            "target": {"table": table, "columns": columns},
            "amount": {"rate": 1.0},
            "constraint": "created_after_reference",
        }
        for table, columns in _SPANNING_REFERENCES.items()
    ]
    return {
        seed: run_corrupt(clean, operations, root / f"seed{seed}", seed)
        for seed in _SPANNING_SEEDS
    }


def _defect_sites(
    bundle: Path, table: str
) -> list[tuple[str, str, tuple[tuple[str, str], ...]]]:
    """`table`'s defects in `bundle`'s defects.json: (class, column, row
    keys) each, manifest order."""
    manifest = json.loads((bundle / "defects.json").read_text(encoding="utf-8"))
    return [
        (
            defect["class"],
            defect["location"]["column"],
            tuple((key, value) for key, value in defect["location"]["row"]["keys"]),
        )
        for defect in manifest["defects"]
        if defect["location"]["table"] == table
    ]


def _cell(
    bundle: Path, table: str, column: str, keys: tuple[tuple[str, str], ...]
) -> object:
    """The one `column` cell of `table` in `bundle` at the row `keys` name
    (each compared as text)."""
    where = " AND ".join(f'CAST("{key}" AS VARCHAR) = ?' for key, _ in keys)
    with open_emit(bundle) as emit:
        ((cell,),) = emit.query(
            f'SELECT "{column}" FROM "{table}" WHERE {where}',
            tuple(value for _, value in keys),
        )
    return cell


@pytest.mark.parametrize("seed", _SPANNING_SEEDS)
def test_constrained_spanning_order_references_select_nothing(
    seed: int, constrained_spanning: dict[int, Path]
) -> None:
    """Every customer and courier is created at 15 or earlier, before each
    order's write anchor (its last mutation, 30-60): no `records__order`
    reference cell has an eligible donor, so none is mis-pointed.

    Guards against: the write anchor read as the row's `created_sim_time`
    (`resolve_reference_write_anchor`) -- o01 (created 5) then gains k02 / r02
    and `records__order` draws defects."""
    assert _defect_sites(constrained_spanning[seed], "records__order") == []


@pytest.mark.parametrize("table", list(_ELIGIBLE))
@pytest.mark.parametrize("seed", _SPANNING_SEEDS)
def test_constrained_spanning_mispoints_each_eligible_cell_once(
    seed: int, table: str, constrained_spanning: dict[int, Path]
) -> None:
    """Each of the three tables with one eligible cell draws exactly one
    `point_in_time_dangling_reference` there, rewriting it to the one donor
    created after its write anchor."""
    column, keys, clean_id, donor = _ELIGIBLE[table]
    bundle = constrained_spanning[seed]

    assert _defect_sites(bundle, table) == [
        ("point_in_time_dangling_reference", column, keys)
    ]
    assert _cell(bundle.parent / "clean", table, column, keys) == clean_id
    assert _cell(bundle, table, column, keys) == donor

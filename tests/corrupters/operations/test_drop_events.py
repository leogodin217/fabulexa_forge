"""Tests for the `drop_events` corrupter handler."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column

from fabulexa_forge.config.models import (
    Amount,
    ClusteredTemporal,
    DropEvents,
    Target,
)
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    ResolutionScope,
    RowRemovedAct,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.manifest import RowLocator
from fabulexa_forge.corrupters.operations.drop_events import DropEventsCorrupter
from fabulexa_forge.corrupters.state import CorruptState

from .._helpers import CallOrderRandom, declared_sidecar, working_table

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.manifest import DefectRecord
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

_FORK_PATH = "trunk"
_SLICE_AT = 100
_HANDLER = DropEventsCorrupter()

_ACTOR = TypeDecl(
    name="actor",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)


@pytest.fixture(scope="module")
def sidecar(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The declared sidecar of the one `actor` type."""
    return declared_sidecar(
        tmp_path_factory.mktemp("emit"),
        types=(_ACTOR,),
        lifecycles=(),
        engine_kinds=(),
        extra=None,
        slice_at=_SLICE_AT,
    )


def _spec(sidecar: Sidecar, name: str) -> TableSpec:
    return next(spec for spec in sidecar.tables() if spec.name == name)


def _row(
    sim_time: int,
    value: str,
    *,
    kind: str = "actor",
    record_id: str = "a001",
    property_: str = "status",
) -> dict[str, object]:
    return {
        "fork_path": _FORK_PATH,
        "kind": kind,
        "record_id": record_id,
        "property": property_,
        "sim_time": sim_time,
        "value": value,
    }


def _records_row(status: str) -> dict[str, object]:
    return {
        "fork_path": _FORK_PATH,
        "record_id": "a001",
        "created_sim_time": 10,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": 40,
        "record_index": 1,
        "origin": "listed",
        "origin_number": 1,
        "prop__status": status,
    }


def _state(
    sidecar: Sidecar,
    history_rows: list[dict[str, object]],
    records_rows: list[dict[str, object]] | None = None,
) -> CorruptState:
    return CorruptState(
        tables={
            "history": working_table(_spec(sidecar, "history"), history_rows),
            "records__actor": working_table(
                _spec(sidecar, "records__actor"), records_rows or []
            ),
        }
    )


def _apply(
    state: CorruptState,
    sidecar: Sidecar,
    *,
    count: int | None = None,
    rate: float | None = None,
    where: dict[str, str] | None = None,
    seed: int = 1,
    placement: ClusteredTemporal | None = None,
) -> AppliedOperation:
    amount = Amount(count=count) if count is not None else Amount(rate=rate)
    op = DropEvents(
        kind="drop_events",
        target=Target(table="history", where=where),
        amount=amount,
        placement=placement,
    )
    return _HANDLER.apply(state, op, "rule#0", random.Random(seed), _FORK_PATH, sidecar)


def _resolve(
    state: CorruptState, applied: AppliedOperation, sidecar: Sidecar
) -> tuple[DefectRecord, ...]:
    """The operation's resolved defect records."""
    return resolve_impacts(
        ResolutionScope(
            before=applied.before,
            state=state,
            drafts=applied.drafts,
            sidecar=sidecar,
            fork_path=_FORK_PATH,
            slice_at=_SLICE_AT,
        )
    )


# ---------------------------------------------------------------------------
# Basic mutation: removed rows gone, kept rows byte-identical, locality
# ---------------------------------------------------------------------------


def test_selected_row_removed_kept_row_untouched(sidecar: Sidecar) -> None:
    state = _state(
        sidecar,
        [_row(10, "old"), _row(40, "active")],
        records_rows=[_records_row("active")],
    )
    outcome = _apply(state, sidecar, count=1, where={"sim_time": "10"})
    assert outcome.units_selected == 1
    assert outcome.units_affected == 1
    history = state.tables["history"].data
    assert history.num_rows == 1
    assert history.column("sim_time").to_pylist() == [40]
    assert history.column("value").to_pylist() == ["active"]
    (draft,) = outcome.drafts
    assert draft.acts == (RowRemovedAct("history", _row(10, "old")),)


def test_only_history_table_touched(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "old"), _row(40, "active")])
    other = state.tables["records__actor"]
    _apply(state, sidecar, count=1, where={"sim_time": "10"})
    assert state.tables["records__actor"] is other


def test_one_dropped_event_defect_per_removed_row(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b"), _row(30, "c")])
    outcome = _apply(state, sidecar, rate=1.0)
    assert outcome.units_selected == 3
    assert outcome.units_affected == 3
    assert len(outcome.drafts) == 3
    assert {d.defect_class for d in outcome.drafts} == {"dropped_event"}
    assert all(
        len(d.acts) == 1 and isinstance(d.acts[0], RowRemovedAct)
        for d in outcome.drafts
    )
    assert state.tables["history"].data.num_rows == 0


def test_source_coordinate_is_pre_removal_row(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "old"), _row(40, "active")])
    outcome = _apply(state, sidecar, count=1, where={"sim_time": "10"})
    (defect,) = outcome.drafts
    assert isinstance(defect.location, RowLocator)
    keys = dict(defect.location.row.keys)
    assert keys["sim_time"] == "10"


# ---------------------------------------------------------------------------
# Empty population: no-op, never an error
# ---------------------------------------------------------------------------


def test_empty_where_match_is_noop(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "old"), _row(40, "active")])
    outcome = _apply(state, sidecar, rate=1.0, where={"kind": "doctor"})
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()
    assert state.tables["history"].data.num_rows == 2


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_rerun_with_same_seed_is_identical(sidecar: Sidecar) -> None:
    rows = [_row(10, "a"), _row(20, "b"), _row(30, "c"), _row(40, "d")]
    state_a = _state(sidecar, rows)
    state_b = _state(sidecar, rows)
    outcome_a = _apply(state_a, sidecar, count=2, seed=9)
    outcome_b = _apply(state_b, sidecar, count=2, seed=9)
    assert outcome_a.drafts == outcome_b.drafts
    assert state_a.tables["history"].data.equals(state_b.tables["history"].data)


# ---------------------------------------------------------------------------
# Impact: the anchor-participant rule (§ The impact rule)
# ---------------------------------------------------------------------------


def test_drop_mid_series_non_anchor_declares_none(sidecar: Sidecar) -> None:
    """Anchor is (40, "active"); dropping the non-anchor, non-genesis row
    (20, "old") leaves the round-trip passing (the anchor survives untouched)
    and the genesis row (10, created_sim_time) in place."""
    state = _state(
        sidecar,
        [_row(10, "new"), _row(20, "old"), _row(40, "active")],
        records_rows=[_records_row("active")],
    )
    outcome = _apply(state, sidecar, count=1, where={"sim_time": "20"})
    (defect,) = _resolve(state, outcome, sidecar)
    assert defect.impact == ("none",)


def test_drop_anchor_differing_exposed_value_declares_c6(sidecar: Sidecar) -> None:
    """Dropping the anchor (40, "active") exposes (10, "old"), which no
    longer round-trips against the records cell "active"."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(40, "active")],
        records_rows=[_records_row("active")],
    )
    outcome = _apply(state, sidecar, count=1, where={"sim_time": "40"})
    (defect,) = _resolve(state, outcome, sidecar)
    assert defect.impact == ("C6",)


def test_drop_anchor_codec_equal_exposed_value_declares_none(
    sidecar: Sidecar,
) -> None:
    """Dropping the anchor (40, "active") exposes (10, "active") -- same
    codec text as the records cell, so the round-trip still passes: the
    actual-divergence stance declares none despite anchor participation."""
    state = _state(
        sidecar,
        [_row(10, "active"), _row(40, "active")],
        records_rows=[_records_row("active")],
    )
    outcome = _apply(state, sidecar, count=1, where={"sim_time": "40"})
    (defect,) = _resolve(state, outcome, sidecar)
    assert defect.impact == ("none",)


def test_drop_entire_series_with_records_row_declares_c11(sidecar: Sidecar) -> None:
    """Dropping every history row of a (kind, property) series while
    records__actor still has a row empties the series: every removed row
    declares C11, and the removed genesis row (sim_time 10 = created_sim_time)
    also declares C13."""
    state = _state(
        sidecar,
        [_row(10, "v1"), _row(40, "v2")],
        records_rows=[_records_row("v2")],
    )
    outcome = _apply(state, sidecar, rate=1.0)
    assert outcome.units_affected == 2
    records = _resolve(state, outcome, sidecar)
    assert all(isinstance(d.location, RowLocator) for d in records)
    impacts = {
        dict(d.location.row.keys)["sim_time"]: d.impact
        for d in records
        if isinstance(d.location, RowLocator)
    }
    assert impacts == {"10": ("C11", "C13"), "40": ("C11",)}


def test_drop_entire_c6_view_without_records_rows_declares_none(
    sidecar: Sidecar,
) -> None:
    """The emptied-series clause requires records__<kind> to have at least one
    row (C11's converse only applies then): with no records rows at all,
    emptying the series still leaves every removed row with impact none."""
    state = _state(sidecar, [_row(10, "v1"), _row(40, "v2")])
    outcome = _apply(state, sidecar, rate=1.0)
    assert outcome.units_affected == 2
    assert {d.impact for d in _resolve(state, outcome, sidecar)} == {("none",)}


# ---------------------------------------------------------------------------
# Placement: RNG order = placement setup -> unit draw (no mode draws)
# ---------------------------------------------------------------------------


def test_placement_rng_order_setup_before_unit_draw(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b"), _row(30, "c")])
    op = DropEvents(
        kind="drop_events",
        target=Target(table="history"),
        amount=Amount(count=1),
        placement=ClusteredTemporal(
            kind="clustered_temporal", column="sim_time", clusters=1, width=100
        ),
    )
    rng = CallOrderRandom(seed=3)
    _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, sidecar)
    assert rng.calls[0] == "sample"
    assert rng.calls[1:] == ["random"] * (len(rng.calls) - 1)

"""Tests for the `shift_sim_time` corrupter handler."""

from __future__ import annotations

import json
import random
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import run_corrupt, spanning_dir
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column

from fabulexa_forge.config.models import (
    Amount,
    ClusteredTemporal,
    Distribution,
    ShiftCollide,
    ShiftOffset,
    ShiftSimTime,
    ShiftSwap,
    Target,
)
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    ResolutionScope,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.operations.shift_sim_time import ShiftSimTimeCorrupter
from fabulexa_forge.corrupters.state import CorruptState

from .._helpers import CallOrderRandom, declared_sidecar, working_table

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

_FORK_PATH = "trunk"
_SLICE_AT = 100
_HANDLER = ShiftSimTimeCorrupter()


class _CallOrderRandomWithDelta(CallOrderRandom):
    """`CallOrderRandom` extended to also record `.uniform()` / `.gauss()`
    calls -- shift_sim_time's `offset` mode delta draws.

    Delegates to `random.Random`'s raw (unbound) implementation rather than
    `super().uniform()` / `super().gauss()`: those call `self.random()`
    internally, which -- being itself overridden here -- would log a second,
    misleading "random" entry for the same draw.
    """

    def uniform(self, a: float, b: float) -> float:
        self.calls.append("uniform")
        return a + (b - a) * random.Random.random(self)

    def gauss(self, mu: float = 0.0, sigma: float = 1.0) -> float:
        self.calls.append("gauss")
        return super().gauss(mu, sigma)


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


def _records_row(
    status: str, *, last_mutation_sim_time: int, record_id: str = "a001"
) -> dict[str, object]:
    """Actor `record_id`, created at tick 10 (its series' genesis) and last
    mutated at `last_mutation_sim_time` (its series' latest tick)."""
    return {
        "fork_path": _FORK_PATH,
        "record_id": record_id,
        "created_sim_time": 10,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": last_mutation_sim_time,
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
    shift: object,
    *,
    count: int | None = None,
    rate: float | None = None,
    where: dict[str, str] | None = None,
    seed: int = 1,
    placement: object = None,
    rng: random.Random | None = None,
) -> AppliedOperation:
    amount = Amount(count=count) if count is not None else Amount(rate=rate)
    op = ShiftSimTime(
        kind="shift_sim_time",
        target=Target(table="history", where=where),
        amount=amount,
        placement=placement,
        shift=shift,
    )
    return _HANDLER.apply(
        state,
        op,
        "rule#0",
        rng if rng is not None else random.Random(seed),
        _FORK_PATH,
        sidecar,
    )


def _impacts(
    state: CorruptState, applied: AppliedOperation, sidecar: Sidecar
) -> list[tuple[ImpactCode, ...]]:
    """Each of the operation's defects' resolved impact, in draft order."""
    records = resolve_impacts(
        ResolutionScope(
            before=applied.before,
            state=state,
            drafts=applied.drafts,
            sidecar=sidecar,
            fork_path=_FORK_PATH,
            slice_at=_SLICE_AT,
        )
    )
    return [record.impact for record in records]


def _offset(low: float, high: float) -> ShiftOffset:
    """A deterministic offset shift: `distribution` a degenerate uniform
    range so its one delta draw is always `low` (== `high`)."""
    return ShiftOffset(
        kind="offset", distribution=Distribution(shape="uniform", low=low, high=high)
    )


_COLLIDE = ShiftCollide(kind="collide")
_SWAP = ShiftSwap(kind="swap")


# ---------------------------------------------------------------------------
# Populations
# ---------------------------------------------------------------------------


def test_offset_pools_over_all_narrowed_rows(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b"), _row(30, "c")])
    outcome = _apply(state, sidecar, _offset(5.0, 5.0), rate=1.0)
    assert outcome.units_selected == 3


def test_collide_excludes_rows_with_no_predecessor(sidecar: Sidecar) -> None:
    """Two series, each contributing one min-tick row with no predecessor;
    only the two non-minimum rows are collide-eligible."""
    state = _state(
        sidecar,
        [
            _row(10, "a", record_id="r1"),
            _row(20, "b", record_id="r1"),
            _row(10, "c", record_id="r2"),
            _row(30, "d", record_id="r2"),
        ],
    )
    outcome = _apply(state, sidecar, _COLLIDE, rate=1.0)
    assert outcome.units_selected == 2


def test_all_first_in_series_population_is_noop_not_error(sidecar: Sidecar) -> None:
    state = _state(
        sidecar, [_row(10, "a", record_id="r1"), _row(10, "b", record_id="r2")]
    )
    outcome = _apply(state, sidecar, _COLLIDE, rate=1.0)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_swap_excludes_rows_with_no_predecessor(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b")])
    outcome = _apply(state, sidecar, _SWAP, rate=1.0)
    assert outcome.units_selected == 1


# ---------------------------------------------------------------------------
# offset
# ---------------------------------------------------------------------------


def test_offset_shifts_sim_time_by_rounded_delta(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a")])
    outcome = _apply(state, sidecar, _offset(5.4, 5.4), count=1)
    assert outcome.units_affected == 1
    history = state.tables["history"].data
    assert history.column("sim_time").to_pylist() == [15]
    (defect,) = outcome.drafts
    assert defect.defect_class == "shifted_event_time"


def test_offset_delta_rounds_half_to_even(sidecar: Sidecar) -> None:
    """2.5 rounds to 2 (banker's rounding): 10 + 2 = 12."""
    state = _state(sidecar, [_row(10, "a")])
    _apply(state, sidecar, _offset(2.5, 2.5), count=1)
    assert state.tables["history"].data.column("sim_time").to_pylist() == [12]


def test_offset_defect_locator_is_post_corruption_coordinate(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a")])
    outcome = _apply(state, sidecar, _offset(5.0, 5.0), count=1)
    (defect,) = outcome.drafts
    assert dict(defect.location.row.keys)["sim_time"] == "15"


def test_offset_zero_rounded_delta_leaves_row_unchanged_no_defect(
    sidecar: Sidecar,
) -> None:
    state = _state(sidecar, [_row(10, "a")])
    outcome = _apply(state, sidecar, _offset(0.0, 0.0), count=1)
    assert outcome.units_selected == 1
    assert outcome.units_affected == 0
    assert outcome.drafts == ()
    assert state.tables["history"].data.column("sim_time").to_pylist() == [10]


def test_offset_zero_delta_still_consumes_the_draw(sidecar: Sidecar) -> None:
    """A zero-delta run and a non-zero run of equal selected count consume
    the same number of RNG mode-draws (the delta draw happens either way)."""
    zero_rng = _CallOrderRandomWithDelta(seed=1)
    state_zero = _state(sidecar, [_row(10, "a"), _row(20, "b")])
    _apply(state_zero, sidecar, _offset(0.0, 0.0), rate=1.0, rng=zero_rng)

    nonzero_rng = _CallOrderRandomWithDelta(seed=1)
    state_nonzero = _state(sidecar, [_row(10, "a"), _row(20, "b")])
    _apply(state_nonzero, sidecar, _offset(5.0, 5.0), rate=1.0, rng=nonzero_rng)

    assert zero_rng.calls.count("uniform") == nonzero_rng.calls.count("uniform") == 2


def test_offset_shift_past_slice_at_removing_anchor_declares_c6(
    sidecar: Sidecar,
) -> None:
    """Anchor is (40, "active"); shifting it to 200 (past slice_at=100)
    exposes (10, "old"), which no longer round-trips."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(40, "active")],
        records_rows=[_records_row("active", last_mutation_sim_time=40)],
    )
    outcome = _apply(
        state, sidecar, _offset(160.0, 160.0), count=1, where={"sim_time": "40"}
    )
    assert _impacts(state, outcome, sidecar) == [("C6",)]


def test_offset_non_anchor_shifted_above_anchor_declares_c6_and_c13(
    sidecar: Sidecar,
) -> None:
    """Anchor is (40, "active"); shifting the non-anchor (10, "old") to 50
    makes it the new anchor, whose value differs from the records cell (C6).
    The shifted row is also the series' genesis row at created_sim_time 10,
    so the genesis goes missing (C13)."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(40, "active")],
        records_rows=[_records_row("active", last_mutation_sim_time=40)],
    )
    outcome = _apply(
        state, sidecar, _offset(40.0, 40.0), count=1, where={"sim_time": "10"}
    )
    assert _impacts(state, outcome, sidecar) == [("C6", "C13")]


def test_offset_small_non_anchor_non_genesis_shift_declares_none(
    sidecar: Sidecar,
) -> None:
    """Anchor stays (40, "active") and the genesis row (10, "old") stays put;
    shifting the middle row (20, "mid") to 25 changes neither which row is
    the anchor (no C6) nor the genesis tick (no C13) -- a harmless shift."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(20, "mid"), _row(40, "active")],
        records_rows=[_records_row("active", last_mutation_sim_time=40)],
    )
    outcome = _apply(
        state, sidecar, _offset(5.0, 5.0), count=1, where={"sim_time": "20"}
    )
    assert _impacts(state, outcome, sidecar) == [("none",)]


def test_offset_small_genesis_shift_declares_c13_only(sidecar: Sidecar) -> None:
    """Anchor stays (40, "active"); shifting the non-anchor (10, "old") to 15
    changes nothing about which row is the anchor (no C6). The shifted row is
    the series' genesis row at created_sim_time 10, so the genesis goes
    missing (C13)."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(40, "active")],
        records_rows=[_records_row("active", last_mutation_sim_time=40)],
    )
    outcome = _apply(
        state, sidecar, _offset(5.0, 5.0), count=1, where={"sim_time": "10"}
    )
    assert _impacts(state, outcome, sidecar) == [("C13",)]


def test_offset_normal_distribution_shifts_sim_time_by_rounded_delta(
    sidecar: Sidecar,
) -> None:
    """`draw_delta`'s `normal` branch (`rng.gauss`) -- every other offset test
    in this file uses `shape='uniform'`; stddev is negligibly small so the
    rounded delta is deterministically `round(mean)`."""
    state = _state(sidecar, [_row(10, "a")])
    shift = ShiftOffset(
        kind="offset",
        distribution=Distribution(shape="normal", mean=100.0, stddev=1e-9),
    )
    outcome = _apply(state, sidecar, shift, count=1)
    assert outcome.units_affected == 1
    assert state.tables["history"].data.column("sim_time").to_pylist() == [110]


def test_offset_bigint_overflow_fails_loudly(sidecar: Sidecar) -> None:
    """A sum outside BIGINT range raises (never a silent wrap) -- the shared
    Arrow/DuckDB integer domain, the same failure domain as the shipped
    BIGINT jitter store."""
    state = _state(sidecar, [_row(2**62, "a")])
    with pytest.raises(OverflowError):
        _apply(state, sidecar, _offset(float(2**62), float(2**62)), count=1)


# ---------------------------------------------------------------------------
# collide
# ---------------------------------------------------------------------------


def test_collide_moves_sim_time_to_predecessor_tick(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b")])
    outcome = _apply(state, sidecar, _COLLIDE, count=1, where={"sim_time": "20"})
    assert outcome.units_affected == 1
    history = state.tables["history"].data
    assert sorted(history.column("sim_time").to_pylist()) == [10, 10]
    (defect,) = outcome.drafts
    assert defect.defect_class == "tick_collision"
    assert dict(defect.location.row.keys)["sim_time"] == "10"


def _declared_ticks_hold_two_rows(
    state: CorruptState, outcome: AppliedOperation
) -> bool:
    """Whether every declared `tick_collision` tick holds two or more rows of
    the (one-series) history after the operation."""
    ticks = state.tables["history"].data.column("sim_time").to_pylist()
    return all(
        ticks.count(int(dict(draft.location.row.keys)["sim_time"])) >= 2
        for draft in outcome.drafts
    )


def test_collide_chained_pair_is_skipped_not_counted(sidecar: Sidecar) -> None:
    """Three-event series 10 < 20 < 30, both collides (20 -> 10, 30 -> 20)
    selected: 20 lands on 10; 30's predecessor row has moved, so 30 is
    skipped. The one declared tick_collision names a tick holding two rows
    (unchained, 30 would land alone on the tick 20 vacated). The physical
    order is reversed to show the units still resolve in time order."""
    state = _state(sidecar, [_row(30, "c"), _row(20, "b"), _row(10, "a")])
    outcome = _apply(state, sidecar, _COLLIDE, rate=1.0)
    assert outcome.units_selected == 2
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 1
    history = state.tables["history"].data
    assert sorted(history.column("sim_time").to_pylist()) == [10, 10, 30]
    assert _declared_ticks_hold_two_rows(state, outcome)


def test_collide_onto_a_tick_one_tied_row_still_holds_is_performed(
    sidecar: Sidecar,
) -> None:
    """A series already tied at 10 (as an earlier run leaves it): 5, 10 x,
    10 z, 15 x, with the two x events selected. 10 x lands on 5; 15's
    predecessor tick 10 still holds 10 z, so 15 collides onto it (not a
    chained skip): two defects, each on a tick holding two rows."""
    state = _state(sidecar, [_row(5, "p"), _row(10, "x"), _row(10, "z"), _row(15, "x")])
    outcome = _apply(state, sidecar, _COLLIDE, rate=1.0, where={"value": "x"})
    assert outcome.units_selected == 2
    assert outcome.units_affected == 2
    assert sorted(state.tables["history"].data.column("sim_time").to_pylist()) == [
        5,
        5,
        10,
        10,
    ]
    assert _declared_ticks_hold_two_rows(state, outcome)


def test_collide_chain_of_three_keeps_every_declared_tick_shared(
    sidecar: Sidecar,
) -> None:
    """Four-event series 10 < 20 < 30 < 40, every collide selected: 20 -> 10
    performs, 30 chains (its predecessor moved) and is skipped, 40 -> 30
    performs (30 stayed). Two defects, each on a tick holding two rows."""
    state = _state(
        sidecar, [_row(10, "a"), _row(20, "b"), _row(30, "c"), _row(40, "d")]
    )
    outcome = _apply(state, sidecar, _COLLIDE, rate=1.0)
    assert outcome.units_selected == 3
    assert outcome.units_affected == 2
    assert sorted(state.tables["history"].data.column("sim_time").to_pylist()) == [
        10,
        10,
        30,
        30,
    ]
    assert _declared_ticks_hold_two_rows(state, outcome)


def test_chained_collide_run_declares_tick_collision_only_on_shared_ticks(
    tmp_path: Path,
) -> None:
    """A real `corrupt` run on the spanning fixture: collide `count: 2` on order
    o01's `state__fulfilment` (placed@5, dispatched@30, delivered@60) selects
    both later events, which chain. defects.json declares one tick_collision,
    at 5, and the written history holds two rows there; delivered keeps its
    tick (unchained, it moved to 30 and the manifest declared 30, holding one
    row)."""
    series = {
        "kind": "order",
        "record_id": "o01",
        "property": "state__fulfilment",
    }
    out = run_corrupt(
        spanning_dir(tmp_path / "source"),
        [
            {
                "kind": "shift_sim_time",
                "target": {"table": "history", "where": series},
                "amount": {"count": 2},
                "shift": {"kind": "collide"},
            }
        ],
        tmp_path / "out",
        seed=7,
    )
    defects = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    declared = [
        int(dict(defect["location"]["row"]["keys"])["sim_time"])
        for defect in defects["defects"]
        if defect["class"] == "tick_collision"
    ]
    with duckdb.connect(str(out / "run.duckdb"), read_only=True) as connection:
        rows = connection.execute(
            "SELECT sim_time, value FROM history WHERE kind = ? AND record_id = ?"
            " AND property = ? ORDER BY sim_time, value",
            [series["kind"], series["record_id"], series["property"]],
        ).fetchall()
    ticks = [sim_time for sim_time, _value in rows]
    assert declared == [5]
    assert all(ticks.count(tick) >= 2 for tick in declared)
    assert rows == [(5, "dispatched"), (5, "placed"), (60, "delivered")]


def test_collide_non_anchor_declares_contract_only(sidecar: Sidecar) -> None:
    """Anchor is (40, "active"); colliding the non-anchor (20, "mid") onto
    its predecessor (10) leaves the anchor untouched -- the canonical tick
    collision, a broken contract rule but not C6."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(20, "mid"), _row(40, "active")],
        records_rows=[_records_row("active", last_mutation_sim_time=40)],
    )
    outcome = _apply(state, sidecar, _COLLIDE, count=1, where={"sim_time": "20"})
    assert _impacts(state, outcome, sidecar) == [("contract-only",)]


def test_collide_anchor_onto_differing_predecessor_declares_c6(
    sidecar: Sidecar,
) -> None:
    """Anchor (40, "active") collides onto predecessor tick 10; the tie
    resolves by value DESC -- "old" > "active" lexicographically, so the
    resolved value diverges from the records cell."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(40, "active")],
        records_rows=[_records_row("active", last_mutation_sim_time=40)],
    )
    outcome = _apply(state, sidecar, _COLLIDE, count=1, where={"sim_time": "40"})
    assert _impacts(state, outcome, sidecar) == [("C6",)]


def test_collide_anchor_onto_equal_resolved_value_declares_contract_only(
    sidecar: Sidecar,
) -> None:
    """Anchor (40, "same") collides onto predecessor tick 10, whose value is
    identical: the tie-break resolves to "same" either way, which still
    round-trips against the records cell -- the actual-divergence stance
    declares no check, only the tick collision's broken contract rule,
    despite anchor participation."""
    state = _state(
        sidecar,
        [_row(10, "same"), _row(40, "same")],
        records_rows=[_records_row("same", last_mutation_sim_time=40)],
    )
    outcome = _apply(state, sidecar, _COLLIDE, count=1, where={"sim_time": "40"})
    assert _impacts(state, outcome, sidecar) == [("contract-only",)]


# ---------------------------------------------------------------------------
# swap
# ---------------------------------------------------------------------------


def test_swap_exchanges_ticks_with_predecessor_partner(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "old"), _row(20, "mid")])
    outcome = _apply(state, sidecar, _SWAP, count=1, where={"sim_time": "20"})
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 2
    history = state.tables["history"].data
    by_value = dict(
        zip(history.column("value").to_pylist(), history.column("sim_time").to_pylist())
    )
    assert by_value["old"] == 20
    assert by_value["mid"] == 10
    assert {d.defect_class for d in outcome.drafts} == {"reordered_event"}


def test_swap_partner_excluded_by_where_is_still_rewritten(sidecar: Sidecar) -> None:
    """`where` narrows the selected-unit population, not the partner
    resolution: the predecessor row is rewritten even though `where` would
    exclude it."""
    state = _state(sidecar, [_row(10, "old"), _row(20, "mid")])
    outcome = _apply(state, sidecar, _SWAP, count=1, where={"sim_time": "20"})
    assert outcome.units_affected == 1
    history = state.tables["history"].data
    assert sorted(history.column("sim_time").to_pylist()) == [10, 20]


def test_swap_equal_value_pair_is_noop(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "same"), _row(20, "same")])
    outcome = _apply(state, sidecar, _SWAP, count=1, where={"sim_time": "20"})
    assert outcome.units_selected == 1
    assert outcome.units_affected == 0
    assert outcome.drafts == ()
    history = state.tables["history"].data
    assert sorted(history.column("sim_time").to_pylist()) == [10, 20]


def test_swap_chained_pair_is_skipped_not_counted_no_error(sidecar: Sidecar) -> None:
    """Three-event series 10 < 20 < 30, both (20 -> partner 10) and
    (30 -> partner 20) selected: whichever is processed second chains onto a
    row the first already rewrote, and is skipped."""
    state = _state(sidecar, [_row(10, "a"), _row(20, "b"), _row(30, "c")])
    outcome = _apply(state, sidecar, _SWAP, rate=1.0)
    assert outcome.units_selected == 2
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 2


def test_swap_units_affected_lower_than_defect_count(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "old"), _row(20, "mid")])
    outcome = _apply(state, sidecar, _SWAP, count=1, where={"sim_time": "20"})
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 2


def test_swap_not_involving_anchor_declares_none_on_both(
    sidecar: Sidecar,
) -> None:
    """Anchor is (90, "Alice"); swapping the two older, non-anchor rows
    leaves the anchor untouched, and both ticks stay occupied (the genesis
    tick included) -- no check fires and no contract rule breaks."""
    state = _state(
        sidecar,
        [_row(10, "v0"), _row(30, "v1"), _row(90, "Alice")],
        records_rows=[_records_row("Alice", last_mutation_sim_time=90)],
    )
    outcome = _apply(state, sidecar, _SWAP, count=1, where={"sim_time": "30"})
    assert set(_impacts(state, outcome, sidecar)) == {("none",)}


def test_swap_involving_anchor_failing_round_trip_declares_c6_on_both(
    sidecar: Sidecar,
) -> None:
    """Anchor (40, "active") swaps with predecessor (10, "old"): the anchor's
    tick now carries "old" (post-swap anchor), while the moved anchor row
    (now at tick 10) was the pre-op anchor -- both moved rows participate."""
    state = _state(
        sidecar,
        [_row(10, "old"), _row(40, "active")],
        records_rows=[_records_row("active", last_mutation_sim_time=40)],
    )
    outcome = _apply(state, sidecar, _SWAP, count=1, where={"sim_time": "40"})
    assert set(_impacts(state, outcome, sidecar)) == {("C6",)}


# ---------------------------------------------------------------------------
# Simultaneous rewrite
# ---------------------------------------------------------------------------


def test_two_selected_events_in_one_series_resolve_against_same_start_state(
    sidecar: Sidecar,
) -> None:
    """Both events in a 4-tick series are offset-shifted; each delta draw
    (and its resulting new sim_time) is computed from the pre-operation
    positions, never from a partially-mutated intermediate state."""
    state = _state(
        sidecar,
        [_row(10, "a"), _row(20, "b"), _row(30, "c"), _row(40, "d")],
    )
    outcome = _apply(state, sidecar, _offset(1.0, 1.0), rate=1.0)
    assert outcome.units_affected == 4
    assert sorted(state.tables["history"].data.column("sim_time").to_pylist()) == [
        11,
        21,
        31,
        41,
    ]


# ---------------------------------------------------------------------------
# RNG consumption order
# ---------------------------------------------------------------------------


def test_offset_rng_order_placement_then_unit_draw_then_mode_draws(
    sidecar: Sidecar,
) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b"), _row(30, "c")])
    op = ShiftSimTime(
        kind="shift_sim_time",
        target=Target(table="history"),
        amount=Amount(count=1),
        placement=ClusteredTemporal(
            kind="clustered_temporal", column="sim_time", clusters=1, width=100
        ),
        shift=_offset(1.0, 1.0),
    )
    rng = _CallOrderRandomWithDelta(seed=3)
    _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, sidecar)
    assert rng.calls[0] == "sample"
    assert rng.calls[-1] == "uniform"
    assert set(rng.calls[1:-1]) <= {"random"}


def test_collide_draws_no_mode_draws(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b")])
    rng = _CallOrderRandomWithDelta(seed=3)
    _apply(state, sidecar, _COLLIDE, count=1, rng=rng)
    assert "uniform" not in rng.calls
    assert "gauss" not in rng.calls


def test_swap_draws_no_mode_draws(sidecar: Sidecar) -> None:
    state = _state(sidecar, [_row(10, "a"), _row(20, "b")])
    rng = _CallOrderRandomWithDelta(seed=3)
    _apply(state, sidecar, _SWAP, count=1, rng=rng)
    assert "uniform" not in rng.calls
    assert "gauss" not in rng.calls


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_rerun_with_same_seed_is_identical(sidecar: Sidecar) -> None:
    rows = [_row(10, "a"), _row(20, "b"), _row(30, "c"), _row(40, "d")]
    state_a = _state(sidecar, rows)
    state_b = _state(sidecar, rows)
    outcome_a = _apply(state_a, sidecar, _offset(3.0, 3.0), rate=1.0, seed=9)
    outcome_b = _apply(state_b, sidecar, _offset(3.0, 3.0), rate=1.0, seed=9)
    assert outcome_a.drafts == outcome_b.drafts
    assert state_a.tables["history"].data.equals(state_b.tables["history"].data)

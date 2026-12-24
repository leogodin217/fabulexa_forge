"""Tests for tier-2 shaped playback state: ShapedPlayback.state()."""

from __future__ import annotations

from datetime import datetime
from functools import partialmethod
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.query_peak import measure_query_peak
from _support.spanning import CONFLICTING_K01_ROW, write_spanning
from derivations._fold_emits import write_wide_fold_emit
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import (
    CorruptConfig,
    ExportConfig,
    SchemaDrift,
    Target,
)
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.derivations.truncated_tape import (
    build_truncated_history_sql,
    build_truncated_membership_sql,
    build_truncated_records_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.base_relations import apply_base_relations
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import (
    ELECTED_KEY_DUPLICATE_CODE,
    resolve_election,
)
from fabulexa_forge.exporters.query_spec import register_spec_staging
from fabulexa_forge.exporters.source.engine import (
    build_source_horizon_specs,
    build_source_query_specs,
)
from fabulexa_forge.exporters.source.events import build_event_log_window_sql
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import ShapedTable, open_shaped_playback
from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import Emit, open_emit

from ._shaped_fixtures import (
    FORK_PATH,
    HOLDERS,
    build_fk_hop_test_emit,
    build_state_test_emit,
    fk_hop_shape_config,
    state_dimensional_shape_config,
    state_junction_shape_config,
    state_source_events_shape_config,
    state_source_shape_config,
    write_state_test_emit,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pyarrow as pa

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader import CarriedTable


def _tables_by_name(tables: tuple[ShapedTable, ...]) -> dict[str, ShapedTable]:
    return {t.name: t for t in tables}


def _open_dimensional(emit: "Emit", config: "ExportConfig"):
    return open_shaped_playback(emit, config, None, discard_notice_sink)


def _emit_anchor(emit: "Emit") -> "EffectiveAnchor":
    """The emit's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def _open_source(
    emit: "Emit",
    config: "ExportConfig",
    notice_sink: "NoticeSink" = discard_notice_sink,
):
    return open_shaped_playback(emit, config, _emit_anchor(emit), notice_sink)


def _direct_source_full_specs(emit: "Emit", config: "ExportConfig"):
    """Compile the same full export directly through the source engine's own
    plan-then-compile split (the reference), its staged relations registered
    on `emit`."""
    election = resolve_election(emit.sidecar, config.keys)
    plan = build_source_plan(
        emit, config, _emit_anchor(emit), election, notices=discard_notice_sink
    )
    specs = build_source_query_specs(plan)
    register_spec_staging(emit, specs)
    return specs


def _materialize_truncated_emit(
    tmp_path: "Path", source_emit_dir: "Path", at_sim_time: int
) -> "Path":
    """Write build_state_test_emit's truncated-at-T relations out physically
    into a second emit directory — the interior-T oracle. Row counts differ
    from the physical emit, and the one slice_only column
    (`prop__capacity__retiring`) is absent, as build_truncated_sidecar drops
    it.

    Args:
        tmp_path: Directory to build the materialized emit under.
        source_emit_dir: The physical emit's directory.
        at_sim_time: The inclusive truncation position T (ns).

    Returns:
        The materialized emit's directory, ready for open_emit.
    """
    with open_emit(source_emit_dir) as emit:
        sidecar = emit.sidecar
        materialized = {}
        for table in sidecar.tables():
            if table.category == "fixed":
                sql = build_truncated_history_sql(FORK_PATH, at_sim_time)
            elif table.category == "records":
                assert table.record_kind is not None
                sql = build_truncated_records_sql(
                    sidecar, FORK_PATH, table.record_kind, at_sim_time
                )
            else:
                assert table.record_kind is not None
                assert table.property is not None
                sql = build_truncated_membership_sql(
                    sidecar, FORK_PATH, table.record_kind, table.property, at_sim_time
                )
            materialized[table.name] = emit.query_typed(sql, ()).data

    dest = tmp_path / "materialized"
    dest.mkdir()
    write_state_test_emit(
        dest,
        {name: arrow_table.to_pylist() for name, arrow_table in materialized.items()},
        slice_at=at_sim_time,
        truncated=True,
    )
    return dest


# ---------------------------------------------------------------------------
# Bounds
# ---------------------------------------------------------------------------


def test_negative_at_sim_time_raises_playback_error(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        with pytest.raises(PlaybackError):
            head.state(-1)


# ---------------------------------------------------------------------------
# The bridging theorem: state(T_slice) == the shape's full export, every table.
# ---------------------------------------------------------------------------


def test_bridging_theorem_dimensional(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    config = state_dimensional_shape_config()
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, config)
        stated = _tables_by_name(head.state(100))
        assert config.dimensional is not None
        full_specs = build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        full_by_name = {
            spec.table_name: emit.query_typed(spec.sql, ()).data.to_pydict()
            for spec in full_specs
        }
    assert set(stated) == set(full_by_name)
    for name, table in stated.items():
        assert table.delivery == "snapshot"
        assert table.table.to_pydict() == full_by_name[name]


def test_bridging_theorem_source(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    config = state_source_shape_config()
    with open_emit(emit_dir) as emit:
        head = _open_source(emit, config)
        stated = _tables_by_name(head.state(100))
        full_specs = _direct_source_full_specs(emit, config)
        full_by_name = {
            spec.table_name: emit.query_typed(spec.sql, ()).data.to_pydict()
            for spec in full_specs
        }
    assert set(stated) == set(full_by_name)
    for name, table in stated.items():
        assert table.delivery == "snapshot"
        assert table.table.to_pydict() == full_by_name[name]


# ---------------------------------------------------------------------------
# Interior-T oracle: state(T) == the shape's full export over a materialized
# truncated emit.
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C12"}),
    reason="the truncated-tape oracle: the materialized emit drops the slice_only "
    "column prop__capacity__retiring, as build_truncated_sidecar does",
)
def test_interior_t_matches_materialized_truncated_emit_dimensional(
    tmp_path: "Path",
) -> None:
    physical_dir = tmp_path / "physical"
    physical_dir.mkdir()
    emit_dir = build_state_test_emit(physical_dir)
    config = state_dimensional_shape_config()
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, config)
        stated = _tables_by_name(head.state(12))

    materialized_dir = _materialize_truncated_emit(tmp_path, emit_dir, 12)
    with open_emit(materialized_dir) as mat_emit:
        assert config.dimensional is not None
        oracle_specs = build_query_specs(
            mat_emit,
            config.dimensional,
            None,
            None,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        oracle_by_name = {
            spec.table_name: mat_emit.query_typed(spec.sql, ()).data.to_pydict()
            for spec in oracle_specs
        }
    assert set(stated) == set(oracle_by_name)
    for name, table in stated.items():
        assert table.table.to_pydict() == oracle_by_name[name]


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C12"}),
    reason="the truncated-tape oracle: the materialized emit drops the slice_only "
    "column prop__capacity__retiring, as build_truncated_sidecar does",
)
def test_interior_t_matches_materialized_truncated_emit_source(
    tmp_path: "Path",
) -> None:
    physical_dir = tmp_path / "physical"
    physical_dir.mkdir()
    emit_dir = build_state_test_emit(physical_dir)
    config = state_source_shape_config()
    with open_emit(emit_dir) as emit:
        head = _open_source(emit, config)
        stated = _tables_by_name(head.state(12))

    materialized_dir = _materialize_truncated_emit(tmp_path, emit_dir, 12)
    with open_emit(materialized_dir) as mat_emit:
        oracle_specs = _direct_source_full_specs(mat_emit, config)
        oracle_by_name = {
            spec.table_name: mat_emit.query_typed(spec.sql, ()).data.to_pydict()
            for spec in oracle_specs
        }
    assert set(stated) == set(oracle_by_name)
    for name, table in stated.items():
        assert table.table.to_pydict() == oracle_by_name[name]


# ---------------------------------------------------------------------------
# The event log's `id` at an interior T: tape-anchored prefix, membership
# sources included. Records-source correctness leans on the before-image
# lag being backward-looking (truncation cannot change a value at or before
# its own event's sim_time); a membership source has no lag — a join/leave
# renders its payload from its own row — so this is a distinct claim.
# ---------------------------------------------------------------------------


def test_state_event_log_is_the_full_exports_exact_leading_prefix_id_included(
    tmp_path: "Path",
) -> None:
    """A shape whose `events` block mixes a records source (widget) and a
    membership source (widget.capacity__holders): the horizon relation at an interior T
    is exactly the full export's leading prefix — same row count as the
    full export's rows through T, every surviving row identical to its
    full-export counterpart on every column including `id` (row-for-row,
    not just "same ids present") — and `id` is dense 1..M within it.

    T=12 is chosen so membership events fall on both sides: bolt's join (5)
    and nut's join (2) are <= T; nut's leave (15) is > T (masked — the
    interval reads still-open at T=12, so no 'destroy' row for it survives).
    """
    emit_dir = build_state_test_emit(tmp_path)
    config = state_source_events_shape_config()
    at_sim_time = 12
    with open_emit(emit_dir) as emit:
        head = _open_source(emit, config)
        stated = _tables_by_name(head.state(at_sim_time))
        full_specs = _direct_source_full_specs(emit, config)
        full_tables = {
            spec.table_name: emit.query_typed(spec.sql, ()).data for spec in full_specs
        }

    assert config.source is not None
    assert config.source.events is not None
    log_name = config.source.events.name
    full_rows = full_tables[log_name].to_pylist()
    stated_rows = stated[log_name].table.to_pylist()

    # Fixture guard: membership events genuinely straddle T — else the
    # membership half of the claim is untested.
    assert any(
        r["item_type"] == f"widget.{HOLDERS}" and r["event"] == "create"
        for r in stated_rows
    )
    assert any(
        r["item_type"] == f"widget.{HOLDERS}" and r["event"] == "destroy"
        for r in full_rows
    )
    assert not any(
        r["item_type"] == f"widget.{HOLDERS}" and r["event"] == "destroy"
        for r in stated_rows
    )
    assert 0 < len(stated_rows) < len(full_rows)

    # The exact-leading-prefix claim: row-for-row, id included.
    assert stated_rows == full_rows[: len(stated_rows)]
    assert [r["id"] for r in stated_rows] == list(range(1, len(stated_rows) + 1))


# ---------------------------------------------------------------------------
# Claim 18: state(T) over a source shape equals the plain compile over the
# truncated tape. Claim 19: its notices are window(..., T + 1)'s.
# ---------------------------------------------------------------------------

#: The spanning source shape `tests/exporters/source/test_spanning_export.py`
#: exports: every table and an event log over every kind.
_SPANNING_SHAPE: dict[str, object] = {
    "title": "Test export",
    "mode": "source",
    "source": {
        "tables": [
            {"name": "customers", "kind": "customer"},
            {"name": "couriers", "kind": "courier"},
            {"name": "depots", "kind": "depot"},
            {"name": "orders", "kind": "order"},
            {"name": "parcels", "kind": "parcel"},
            {
                "name": "holders",
                "membership": {"kind": "courier", "property": "capacity__holders"},
            },
        ],
        "events": {
            "name": "log",
            "sources": [
                {"kind": "customer"},
                {"kind": "courier"},
                {"kind": "depot"},
                {"kind": "order"},
                {"kind": "parcel"},
                {"membership": {"kind": "courier", "property": "capacity__holders"}},
            ],
        },
    },
}
_CUSTOMER_INDEX = {"customer": "record_index"}
_BED_WORLD_RECIPE = (
    Path(__file__).parent.parent.parent
    / "examples"
    / "recipes"
    / "source"
    / "source-event-log"
    / "config.yaml"
)
#: The bed world's trunk `slice_at` (`recipes/_recipe_fixture.py`).
_BED_WORLD_SLICE_AT = 3 * DAY
_CLAIM_19_TS = (0, 5, 30, 50, 99, 100, 150)


def _spanning_shape(keys: dict[str, str] | None) -> ExportConfig:
    """The spanning source shape, `keys` elected."""
    return ExportConfig.model_validate({**_SPANNING_SHAPE, "keys": keys})


def _write_conformant_spanning(dest: Path) -> None:
    write_spanning(dest, None)


def _write_conflicting_spanning(dest: Path) -> None:
    write_spanning(dest, CONFLICTING_K01_ROW)


def _reference_state(
    emit: "Emit", config: "ExportConfig", at_sim_time: int
) -> list[tuple[str, "pa.Table"]]:
    """The previous `state(T)` path over a source shape: the tape at T, the
    plan over its sidecar view, the full-export compile, each table spec's SQL
    rewritten onto the tape's relations (`apply_base_relations`), the log's
    staged arms each bound to them (`build_event_log_window_sql` from 0)."""
    tape = open_truncated_tape(
        emit.sidecar, require_single_branch(emit.sidecar), at_sim_time
    )
    plan = build_source_plan(
        emit.with_sidecar(tape.sidecar),
        config,
        _emit_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        discard_notice_sink,
    )
    emit.register_staged(tape.staged)
    tables = [
        (
            spec.table_name,
            emit.query_typed(
                apply_base_relations(spec.sql, tape.base_relations), ()
            ).data,
        )
        for spec in build_source_query_specs(plan)
        if spec.shape.form != "change_log"
    ]
    if plan.events is None:
        return tables
    log = build_event_log_window_sql(
        plan.sidecar, plan.fork_path, plan.events, plan.anchor, 0, tape.base_relations
    )
    emit.register_staged((log.staged,))
    return [*tables, (plan.events.name, emit.query_typed(log.sql, ()).data)]


@pytest.mark.parametrize(
    ("write", "config", "at_sim_times", "empty_at"),
    [
        pytest.param(
            _write_conformant_spanning,
            _spanning_shape(None),
            (0, 5, 20, 30, 50, 60, 99, 100, 150),
            (),
            id="spanning-conformant",
        ),
        pytest.param(
            _write_conflicting_spanning,
            _spanning_shape(_CUSTOMER_INDEX),
            (0, 20, 50, 100),
            (),
            id="spanning-conflicting-copy",
            marks=pytest.mark.nonconformant_emit(
                checks=frozenset({"C2", "C17", "C23"}),
                reason="the conflicting-copy spanning emit: a repeated customer "
                "record_id",
            ),
        ),
        pytest.param(
            build_recipe_emit,
            load_export_config(_BED_WORLD_RECIPE),
            (0, 49, 50, _BED_WORLD_SLICE_AT),
            (0, 49, 50),
            id="bed-world-source-event-log",
        ),
        pytest.param(
            build_state_test_emit,
            state_source_shape_config(),
            (0, 5, 12, 15, 100),
            (),
            id="state-test-tables",
        ),
        pytest.param(
            build_state_test_emit,
            state_source_events_shape_config(),
            (0, 5, 12, 15, 100),
            (),
            id="state-test-events",
        ),
    ],
)
def test_source_state_equals_the_plain_compile_over_the_tape(
    tmp_path: "Path",
    write: "Callable[[Path], object]",
    config: "ExportConfig",
    at_sim_times: tuple[int, ...],
    empty_at: tuple[int, ...],
) -> None:
    """`state(T)` over a source shape equals the previous path (the plain
    full-export compile over the tape at T) table for table, row for row,
    schema included, at every listed T (claim 18). `empty_at` names the Ts
    before the emit's first event (the bed world's admissions are created at
    1 day), where every table is empty."""
    write(tmp_path)
    with open_emit(tmp_path) as emit:
        head = _open_source(emit, config)
        for at_sim_time in at_sim_times:
            stated = head.state(at_sim_time)
            reference = _reference_state(emit, config, at_sim_time)
            assert [t.name for t in stated] == [name for name, _ in reference]
            for table, (_, expected) in zip(stated, reference, strict=True):
                assert table.table.schema == expected.schema, (at_sim_time, table.name)
                assert table.table.to_pylist() == expected.to_pylist(), (
                    at_sim_time,
                    table.name,
                )
            assert all(t.table.num_rows == 0 for t in stated) == (
                at_sim_time in empty_at
            ), at_sim_time


def _code_and_message(sink: RecordingNoticeSink, start: int) -> list[tuple[str, str]]:
    """Each notice the sink received from `start` on, as (code, message)."""
    return [(notice.code, notice.message) for notice in sink.notices[start:]]


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C2", "C17", "C23"}),
    reason="the conflicting-copy spanning emit: a repeated customer record_id",
)
def test_source_state_notices_equal_the_window_ending_at_t_plus_1(
    tmp_path: "Path",
) -> None:
    """On the conflicting-copy spanning emit with `keys: {customer:
    record_index}`, each `state(T)` ask delivers exactly one
    `elected-key-duplicate`, and its notice list (code and message, in order)
    equals `window(max(0, T - 20), T + 1)`'s (claim 19).

    Guards against: the horizon compile without its `check_source_elected_keys`
    call (no `elected-key-duplicate` notice)."""
    write_spanning(tmp_path, CONFLICTING_K01_ROW)
    sink = RecordingNoticeSink()
    with open_emit(tmp_path) as emit:
        head = _open_source(emit, _spanning_shape(_CUSTOMER_INDEX), sink)
        for at_sim_time in _CLAIM_19_TS:
            mark = len(sink.notices)
            head.state(at_sim_time)
            stated = _code_and_message(sink, mark)
            mark = len(sink.notices)
            head.window(max(0, at_sim_time - 20), at_sim_time + 1)
            windowed = _code_and_message(sink, mark)
            codes = [code for code, _ in stated]
            assert codes.count(ELECTED_KEY_DUPLICATE_CODE) == 1, at_sim_time
            assert stated == windowed, at_sim_time


def test_source_state_on_the_conformant_emit_gives_no_elected_key_notice(
    tmp_path: "Path",
) -> None:
    """The conformant spanning emit under the same election: no `state(T)`
    ask delivers an `elected-key-duplicate` (claim 19)."""
    write_spanning(tmp_path, None)
    sink = RecordingNoticeSink()
    with open_emit(tmp_path) as emit:
        head = _open_source(emit, _spanning_shape(_CUSTOMER_INDEX), sink)
        for at_sim_time in _CLAIM_19_TS:
            head.state(at_sim_time)
    assert all(n.code != ELECTED_KEY_DUPLICATE_CODE for n in sink.notices)


# ---------------------------------------------------------------------------
# Per-class consequences (doc table)
# ---------------------------------------------------------------------------


def test_scd2_change_points_le_t_latest_open(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        table = _tables_by_name(head.state(12))["dim_widget_status"]
    rows = {r["status"]: r["valid_to"] for r in table.table.to_pylist()}
    # sim_time 20's change point is > T=12 — absent; the version starting at
    # sim_time 10 ("assembled") is the latest, still open (valid_to NULL).
    assert set(rows) == {"new", "assembled"}
    assert rows["assembled"] is None


def test_type1_dim_constant_current(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        early = _tables_by_name(head.state(0))["dim_gadget"]
        late = _tables_by_name(head.state(100))["dim_gadget"]
    assert early.table.to_pydict() == late.table.to_pydict()
    assert early.table.column("name").to_pylist() == ["Widget-A"]


def test_records_grain_values_as_of_t_not_end_of_run(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        early = _tables_by_name(head.state(5))["fact_widget_current"]
        mid = _tables_by_name(head.state(12))["fact_widget_current"]
        late = _tables_by_name(head.state(100))["fact_widget_current"]
    assert early.table.column("status").to_pylist() == ["new"]
    assert mid.table.column("status").to_pylist() == ["assembled"]
    assert late.table.column("status").to_pylist() == ["shipped"]
    assert late.table.column("mutated_at").to_pylist() == [20]


def test_changelog_genre_event_rows_key_le_t(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        table = _tables_by_name(head.state(12))["fact_widget_status"]
    assert sorted(table.table.column("sim_time").to_pylist()) == [0, 10]


def test_history_interval_lead_sim_time_null_past_t(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        table = _tables_by_name(head.state(12))["fact_widget_interval"]
    rows = {r["sim_time"]: r["lead_sim_time"] for r in table.table.to_pylist()}
    assert rows[0] == 10
    # The version starting at 10 physically leads to 20, but 20 > T=12 is
    # truncated away — lead_sim_time renders NULL, not the physical 20.
    assert rows[10] is None


def test_junction_left_at_null_when_leave_after_t(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_junction_shape_config())
        table = _tables_by_name(head.state(12))["mem_widget_parts"]
    rows = {r["part_name"]: r["left_at"] for r in table.table.to_pylist()}
    assert rows == {"bolt": None, "nut": None}  # nut's leave (15) is after T=12


def test_junction_left_at_present_when_leave_at_or_before_t(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_junction_shape_config())
        table = _tables_by_name(head.state(15))["mem_widget_parts"]
    rows = {r["part_name"]: r["left_at"] for r in table.table.to_pylist()}
    assert rows["nut"] == 15
    assert rows["bolt"] is None


def test_state_only_shape_never_runs_windowed_business_rules(tmp_path: "Path") -> None:
    """The membership grain — window() always refuses it with
    WindowKeyDuplicate (record_id is not unique on a membership grain, a
    data guard, not a static rule) — still answers state() cleanly."""
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_junction_shape_config())
        with pytest.raises(PlaybackRefused) as refused:
            head.window(0, 100)
        assert isinstance(refused.value.__cause__, ExportError)
        table = _tables_by_name(head.state(100))["mem_widget_parts"]
    assert table.table.num_rows == 2


def test_source_state_table_reconstructs_at_horizon_t_plus_1(
    tmp_path: "Path",
) -> None:
    emit_dir = build_state_test_emit(tmp_path)
    config = state_source_shape_config()
    with open_emit(emit_dir) as emit:
        head = _open_source(emit, config)
        early = _tables_by_name(head.state(0))["widget"]
        mid = _tables_by_name(head.state(12))["widget"]
    assert early.delivery == "snapshot"
    assert early.table.column("status").to_pylist() == ["new"]
    assert mid.table.column("status").to_pylist() == ["assembled"]


# ---------------------------------------------------------------------------
# The mapping: one entry per sidecar base table — a hop to a kind outside the
# shape's declared sources resolves truncated (no physical leak).
# ---------------------------------------------------------------------------


def test_fk_hop_outside_declared_sources_resolves_truncated(tmp_path: "Path") -> None:
    """The referrer names t2, created at 50. At T=0 the lookup of t2's name
    through the hop reads the truncated `records__target` and finds no row;
    the presenter's `ref_index__target_id` re-derives t2's own index at the
    emit's tape's end (design doc § The truncated presenter: a later
    record's own key; it was NULL before), the value it carries at T=100."""
    emit_dir = build_fk_hop_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, fk_hop_shape_config())
        # Physically ref_index__target_id=1 (target "t2", created_sim_time=50).
        before = _tables_by_name(head.state(0))["fact_referrer"]
        after = _tables_by_name(head.state(100))["fact_referrer"]
    assert before.table.column("target_name").to_pylist() == [None]
    assert after.table.column("target_name").to_pylist() == ["Target-B"]
    assert before.table.column("target_index").to_pylist() == [1]
    assert after.table.column("target_index").to_pylist() == [1]


# ---------------------------------------------------------------------------
# Delivery, ordering, declared-but-empty
# ---------------------------------------------------------------------------


def test_delivery_is_snapshot_on_every_table(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        tables = head.state(12)
    assert all(t.delivery == "snapshot" for t in tables)


def test_tables_in_tables_order(tmp_path: "Path") -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        decl_names = tuple(d.name for d in head.tables())
        state_names = tuple(t.name for t in head.state(12))
    assert decl_names == state_names


#: A dimensional shape over the bed world: `dim_bed` reads `bed`, whose
#: records are both created at 50, so it is declared but empty at T=49.
_BED_DIM_SHAPE = ExportConfig.model_validate(
    {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "dim_bed",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "bed"},
                    "key": ["id"],
                    "columns": [
                        {"name": "id", "from": "record_id"},
                        {"name": "ward", "from": "prop__ward"},
                    ],
                }
            ]
        },
    }
)


def test_declared_but_empty_at_t_49(tmp_path: "Path") -> None:
    """At T=49, before either bed exists, `state(T)` still answers the
    declared `dim_bed` as a typed zero-row table with the full export's
    columns. The state-test emit's dimensional shape has no table empty at
    any T >= 0 (its kinds are all created at 0), so this reads the bed
    world.

    Guards against: `state` dropping zero-row tables."""
    build_recipe_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        head = _open_dimensional(emit, _BED_DIM_SHAPE)
        (stated,) = head.state(49)
        assert _BED_DIM_SHAPE.dimensional is not None
        (full_spec,) = build_query_specs(
            emit,
            _BED_DIM_SHAPE.dimensional,
            None,
            None,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        full = emit.query_typed(full_spec.sql, ()).data
    assert stated.name == "dim_bed"
    assert stated.delivery == "snapshot"
    assert stated.table.num_rows == 0
    assert full.num_rows > 0
    assert stated.table.schema == full.schema


# ---------------------------------------------------------------------------
# The truncated emit view shares the caller's connection; never closed.
# ---------------------------------------------------------------------------


def test_truncated_emit_view_never_closes_the_callers_connection(
    tmp_path: "Path",
) -> None:
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_dimensional(emit, state_dimensional_shape_config())
        head.state(12)
        # The caller's own emit connection is still usable after state().
        again = head.state(100)
    assert again  # no RunDatabaseError raised — the connection stayed open


# ---------------------------------------------------------------------------
# Notices: state()'s compile notices reach the bound sink.
# ---------------------------------------------------------------------------


#: The spanning shape plus a table whose `where` names `prop__segment`, which
#: `_SEGMENT_DROP` removes from the marked bundle: a column-absent plan notice
#: on every plan build.
_NOTICING_SHAPE = ExportConfig.model_validate(
    {
        **_SPANNING_SHAPE,
        "source": {
            **_SPANNING_SHAPE["source"],  # type: ignore[dict-item]
            "tables": [
                *_SPANNING_SHAPE["source"]["tables"],  # type: ignore[index]
                {
                    "name": "segment_customers",
                    "kind": "customer",
                    "where": {"prop__segment": ["retail"]},
                },
            ],
        },
    }
)

#: The corrupt run that marks the spanning emit and drops
#: the column `_NOTICING_SHAPE`'s `where` names.
_SEGMENT_DROP = SchemaDrift(
    kind="schema_drift",
    target=Target(table="records__customer"),
    drop=["prop__segment"],
)


def test_state_re_emits_compile_notices_to_the_bound_sink(tmp_path: "Path") -> None:
    """Every ask re-emits its compile notices (the incremental drip rule):
    over the spanning emit, marked by a corrupt run dropping `prop__segment`,
    under `_NOTICING_SHAPE`, whose plan notice (the `where` naming the absent
    column) fires on every ask, the second ask delivers the first ask's
    notices again — non-empty, a plan notice among them.
    (The state-test emit's `slice-only-column-omitted` is an open-time
    notice only: the tape's sidecar view drops the slice_only column, so no
    state ask's plan sees it.)

    Guards against: `state` delivering its plan notices on the first ask only."""
    clean = tmp_path / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    marked = tmp_path / "marked"
    with open_emit(clean) as emit:
        corrupt_emit(emit, CorruptConfig(seed=1, operations=[_SEGMENT_DROP]), marked)
    sink = RecordingNoticeSink()
    with open_emit(marked) as emit:
        head = _open_source(emit, _NOTICING_SHAPE, sink)
        before = len(sink.notices)
        head.state(50)
        after_first = len(sink.notices)
        head.state(100)
        after_second = len(sink.notices)
    received = sink.notices
    first, second = received[before:after_first], received[after_first:after_second]
    assert first
    assert first == second
    assert [n.code for n in second] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]


# ---------------------------------------------------------------------------
# Memory: the SQL state(T) runs for a source shape's log stays near the
# one-shot log's peak.
# ---------------------------------------------------------------------------

#: The memory fixture: one wide kind (`write_wide_fold_emit`), every property
#: tracked and audited, so the log's records arm lags twelve after-images over
#: every change; `state` is asked at the tape's last change instant.
_WIDE_KIND = "host"
_WIDE_LOG = "host_log"
_WIDE_CONFIG = ExportConfig.model_validate(
    {
        "title": "Test export",
        "mode": "source",
        "source": {"events": {"name": _WIDE_LOG, "sources": [{"kind": _WIDE_KIND}]}},
    }
)
_WIDE_STATE_AT = 199
_WIDE_ANCHOR = resolve_effective_anchor(None, None, datetime(2026, 1, 1), "UTC")
#: The windowed log test's limit (`test_windowed_event_log.py`), 2.17x above
#: the shipped ratio (test docstring).
_PEAK_RATIO_LIMIT = 7.5


def _capturing_query_typed(
    self: "Emit",
    captured: list[str],
    original: "Callable[[Emit, str, tuple[object, ...]], CarriedTable]",
    sql: str,
    parameters: tuple[object, ...],
) -> "CarriedTable":
    """`Emit.query_typed`, recording each SQL it runs in `captured`."""
    captured.append(sql)
    return original(self, sql, parameters)


def _state_log_spec(emit_dir: "Path", monkeypatch: pytest.MonkeyPatch) -> QuerySpec:
    """The log spec of the horizon compile `state(_WIDE_STATE_AT)` runs, its
    SQL the one the head's `Emit.query_typed` executes for the log (captured)."""
    assert _WIDE_ANCHOR is not None
    captured: list[str] = []
    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(
            emit, _WIDE_CONFIG, _WIDE_ANCHOR, discard_notice_sink
        )
        with monkeypatch.context() as patch:
            patch.setattr(
                Emit,
                "query_typed",
                partialmethod(_capturing_query_typed, captured, Emit.query_typed),
            )
            (table,) = head.state(_WIDE_STATE_AT)
        (spec,) = build_source_horizon_specs(
            emit,
            _WIDE_CONFIG,
            _WIDE_ANCHOR,
            resolve_election(emit.sidecar, None),
            _WIDE_STATE_AT,
            0,
            discard_notice_sink,
            tables=None,
        )
    assert table.name == _WIDE_LOG
    assert captured == [spec.sql]
    return spec


def _one_shot_log_spec(emit_dir: "Path") -> QuerySpec:
    """The wide log's one-shot (full-export) compiled spec."""
    assert _WIDE_ANCHOR is not None
    with open_emit(emit_dir) as emit:
        plan = build_source_plan(
            emit,
            _WIDE_CONFIG,
            _WIDE_ANCHOR,
            resolve_election(emit.sidecar, None),
            discard_notice_sink,
        )
    (log_spec,) = [
        spec
        for spec in build_source_query_specs(plan)
        if spec.shape.form == "change_log"
    ]
    return log_spec


def test_state_log_peak_stays_near_its_one_shot(
    tmp_path: "Path", monkeypatch: pytest.MonkeyPatch
) -> None:
    """The SQL `state(199)` executes for a source shape's log peaks, on one
    thread, at most `_PEAK_RATIO_LIMIT` times the one-shot log spec's.

    40 records of one kind, 12 tracked properties, 20 changes each in
    (0, 200), seed 7 (the windowed log test's emit). The horizon compile's
    log reads its staged arms, each bound to the truncated tape's staged
    relations; every relation is built once before the log's numbering runs,
    and the build statements count in the peak. Shipped: 112,197,632 /
    32,509,952 bytes = 3.45, the windowed log test's figure.

    Guards against: the horizon compile's log peaking past the limit of its
    one-shot.
    """
    emit_dir = tmp_path / "wide_emit"
    emit_dir.mkdir()
    write_wide_fold_emit(
        emit_dir,
        kind=_WIDE_KIND,
        records=40,
        tracked_count=12,
        changes_per_property=20,
        seed=7,
    )
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
    tape = open_truncated_tape(sidecar, require_single_branch(sidecar), _WIDE_STATE_AT)
    state_spec = _state_log_spec(emit_dir, monkeypatch)
    state, delivered = measure_query_peak(
        emit_dir,
        state_spec.parts,
        (*tape.staged, *state_spec.staged),
        tmp_path / "s.json",
    )
    one_shot_spec = _one_shot_log_spec(emit_dir)
    one_shot, _ = measure_query_peak(
        emit_dir, one_shot_spec.parts, one_shot_spec.staged, tmp_path / "o.json"
    )
    assert delivered
    assert state / one_shot <= _PEAK_RATIO_LIMIT, (state, one_shot)


def test_validate_reports_the_same_after_a_state_ask(tmp_path: Path) -> None:
    """The horizon tables an ask leaves staged on the emit's connection are
    forge's, not the emit's: `validate` judges the bundle's own catalog."""
    emit_dir = build_state_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        before = validate(emit)
        assert before.ok, before
        playback = open_shaped_playback(
            emit,
            state_dimensional_shape_config(),
            None,
            notice_sink=discard_notice_sink,
        )
        playback.state(15, tables=None)
        staged = emit.query("SELECT count(*) FROM duckdb_tables() WHERE temporary", ())
        assert staged != [(0,)]

        assert validate(emit) == before

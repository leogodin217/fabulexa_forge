"""Tests for source-mode key election at render time: the `state` render's
self-identity value surface (`build_state_render_sql`), reference-annotated
edge rendering, the junction owner and member-kind edge columns
(`build_junction_render_sql`), and the event log's elected `item_id` column
(`build_event_log_sql`).

Renders are built directly via `build_source_plan` + the render builders
(bypassing the engine), since only the render SQL matters.
"""

from __future__ import annotations

from pathlib import Path

from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.events import build_event_log_sql
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    SourceStateTablePlan,
    build_source_plan,
)
from fabulexa_forge.exporters.source.renders import (
    build_junction_render_sql,
    build_state_render_sql,
)
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import MEMBERS_PROPERTY, build_source_election_emit

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _config(
    tables: "tuple[SourceTableDecl, ...]" = (),
    events: "SourceEventsDecl | None" = None,
) -> ExportConfig:
    """Build a `mode: source` ExportConfig from a declared table/events set."""
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(tables=tables, events=events),
    )


def _col_map(
    table: "SourceStateTablePlan | SourceJunctionTablePlan", row: "tuple[object, ...]"
) -> "dict[str, object]":
    """Zip a result row against a table unit's output column names."""
    return {out: value for (_, out), value in zip(table.columns, row)}


def _rows_for(emit_dir: Path, config: ExportConfig, keys: "dict[str, object] | None"):
    """Open `emit_dir`, build the plan, render its sole table, and return
    (plan, mapped rows)."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, keys)
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)
        table = plan.tables[0]
        builder = (
            build_junction_render_sql
            if isinstance(table, SourceJunctionTablePlan)
            else build_state_render_sql
        )
        sql = builder(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = [_col_map(table, row) for row in emit.query(sql, ())]
    return table, rows


# ---------------------------------------------------------------------------
# Self identity: state render
# ---------------------------------------------------------------------------


def test_state_self_identity_presentation_id_renders_elected_value(
    tmp_path: Path,
) -> None:
    """device's state render's 'id' column renders the elected
    presentation_id codes — including dev_night, deactivated but still
    present in the current-row-per-record read."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(tables=(SourceTableDecl(name="device", kind="device"),))
    _, rows = _rows_for(emit_dir, config, {"device": "presentation_id"})
    ids = {r["id"] for r in rows}
    assert ids == {"DAY_001", "NIGHT_001"}


def test_state_self_identity_record_index_bigint_keeps_standalone_presentation_id(
    tmp_path: Path,
) -> None:
    """record_index election renders the 'id' column BIGINT-typed; the
    standalone presentation_id payload column (not absorbed) still carries
    its own verbatim value."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(tables=(SourceTableDecl(name="device", kind="device"),))
    table, rows = _rows_for(emit_dir, config, {"device": "record_index"})
    assert dict(table.columns)["presentation_id"] == "presentation_id"
    by_id = {r["id"]: r for r in rows}
    assert set(by_id) == {0, 1}
    assert all(isinstance(k, int) for k in by_id)
    day_row = next(r for r in rows if r["presentation_id"] == "DAY_001")
    assert isinstance(day_row["id"], int)


# ---------------------------------------------------------------------------
# Edge rendering: reference-annotated prop__ column
# ---------------------------------------------------------------------------


def test_reference_edge_uniform_presentation_id_renders_target_codes(
    tmp_path: Path,
) -> None:
    """order.device_id renders device's elected presentation_id codes,
    resolved independent of order's own (default) identity election."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(tables=(SourceTableDecl(name="orders", kind="order"),))
    table, rows = _rows_for(emit_dir, config, {"device": "presentation_id"})
    assert isinstance(table, SourceStateTablePlan)
    edge = table.edge_surfaces[0]
    assert edge.rendered_type == "VARCHAR"
    assert {r["device_id"] for r in rows} == {"DAY_001", "NIGHT_001"}


def test_reference_edge_uniform_record_index_renders_bigint(tmp_path: Path) -> None:
    """order.device_id renders device's elected record_index, BIGINT-typed."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(tables=(SourceTableDecl(name="orders", kind="order"),))
    table, rows = _rows_for(emit_dir, config, {"device": "record_index"})
    assert isinstance(table, SourceStateTablePlan)
    edge = table.edge_surfaces[0]
    assert edge.rendered_type == "BIGINT"
    assert {r["device_id"] for r in rows} == {0, 1}
    assert all(isinstance(r["device_id"], int) for r in rows)


# ---------------------------------------------------------------------------
# Edge rendering: junction owner column, mixed-kind member column
# ---------------------------------------------------------------------------


def test_junction_owner_column_follows_owner_election(tmp_path: Path) -> None:
    """order's `MEMBERS_PROPERTY` junction's owner column (order_id)
    follows order's own election."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(
        tables=(
            SourceTableDecl(
                name="watchers",
                membership=MembershipRef(kind="order", property=MEMBERS_PROPERTY),
            ),
        )
    )
    _, rows = _rows_for(emit_dir, config, {"order": "presentation_id"})
    owner_ids = {r["order_id"] for r in rows}
    assert owner_ids == {"ORD_001", "ORD_002"}


def test_junction_member_mixed_kind_renders_per_row_varchar_with_kind_disambiguator(
    tmp_path: Path,
) -> None:
    """The member field admits both known kinds (device, order); electing
    device presentation_id and order record_index renders one shared VARCHAR
    column: a presentation code beside a digit-rendered record_index,
    disambiguated by the `<f>_kind` column."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(
        tables=(
            SourceTableDecl(
                name="watchers",
                membership=MembershipRef(kind="order", property=MEMBERS_PROPERTY),
            ),
        )
    )
    table, rows = _rows_for(
        emit_dir, config, {"device": "presentation_id", "order": "record_index"}
    )
    assert isinstance(table, SourceJunctionTablePlan)
    member_edge = next(e for e in table.edge_surfaces if e.source_column != "record_id")
    by_kind = {r["party_kind"]: r["party_id"] for r in rows}
    assert member_edge.rendered_type == "VARCHAR"
    assert by_kind["device"] == "DAY_001"
    assert by_kind["order"] == "0"


# ---------------------------------------------------------------------------
# Event log: elected item_id
# ---------------------------------------------------------------------------


def test_event_log_item_id_renders_elected_presentation_id(tmp_path: Path) -> None:
    """The event log's `item_id` column renders device's elected
    presentation_id codes, including on dev_night's 'destroy' row (its
    identity is read off the fold's own record_id, never the nulled
    after-image)."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(
        events=SourceEventsDecl(
            name="log", sources=(SourceEventSourceDecl(kind="device"),)
        )
    )
    with open_emit(emit_dir) as emit:
        fork_path = require_single_branch(emit.sidecar)
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, {"device": "presentation_id"})
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)
        assert plan.events is not None
        assert plan.events.item_id_type == "VARCHAR"
        log = build_event_log_sql(plan.sidecar, fork_path, plan.events, plan.anchor)
        emit.register_staged((log.staged,))
        rows = emit.query(log.sql, ())
    item_ids = {row[2] for row in rows}
    assert item_ids == {"DAY_001", "NIGHT_001"}


def test_event_log_item_id_renders_elected_record_index_cast(tmp_path: Path) -> None:
    """A record_index election casts the event log's `item_id` column to
    BIGINT — the log-wide type-rule verdict, resolved over the union of
    every source's item_surface."""
    emit_dir = build_source_election_emit(tmp_path)
    config = _config(
        events=SourceEventsDecl(
            name="log", sources=(SourceEventSourceDecl(kind="device"),)
        )
    )
    with open_emit(emit_dir) as emit:
        fork_path = require_single_branch(emit.sidecar)
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, {"device": "record_index"})
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)
        assert plan.events is not None
        assert plan.events.item_id_type == "BIGINT"
        log = build_event_log_sql(plan.sidecar, fork_path, plan.events, plan.anchor)
        emit.register_staged((log.staged,))
        rows = emit.query(log.sql, ())
    item_ids = {row[2] for row in rows}
    assert item_ids == {0, 1}
    assert all(isinstance(v, int) for v in item_ids)

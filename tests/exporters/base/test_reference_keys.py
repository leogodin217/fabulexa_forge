"""Tests for build_base_render_sql's key columns: the self key
(record_index -> <kind>_key, the row's own cell) and per-edge reference keys
(`<p>_key`, rendered by the shared edge render), over dedicated
reference-edge fixtures.

Runs the render's SQL directly against the DuckDB-backed `actor`/`target`
fixture (`_base_emits.build_reference_edge_emit`), asserting: the self key
is first and never NULL; a resolved edge key equals the target's
record_index; an unmarked dangling reference renders its `ref_index__` cell
at the tape's end and NULL with one `reference-unrenderable` notice at a
horizon; an absent property yields id-NULL/key-NULL; a target created
at-or-after the horizon renders its own index at every horizon; a target
deactivated before the horizon still resolves; two reference properties on
one kind yield two independently-named key columns; a row-duplicated target
(`_base_emits.build_duplicated_target_emit`) does not fan the spine's row
set out; and renamed key columns are projected under their renamed names.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from _support.base_export import export_base_table
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import BaseConfig, RenameEntry
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.exporters.base.plan import BaseTableSpec, build_base_plan
from fabulexa_forge.exporters.base.renders import build_base_render_sql
from fabulexa_forge.reader.emit import Emit, open_emit

from ._base_emits import (
    DAY_NS,
    build_duplicated_target_emit,
    build_reference_edge_emit,
)

#: The mid-tape horizon used throughout: strictly after t002's deactivation
#: (1*DAY), strictly before t003's creation (3*DAY).
_MID_TAPE_HORIZON = 2 * DAY_NS + 1

#: The `actor` fixture's state-at identity emission order (unrenamed).
_IDENTITY_ORDER = (
    "record_index",
    "record_id",
    "created_sim_time",
    "active",
    "deactivated_at",
    "origin",
    "origin_number",
    "prop__lead_id",
    "ref_index__lead_id",
    "prop__backup_id",
    "ref_index__backup_id",
)

#: The identity -> default output name map for `_IDENTITY_ORDER`'s renamed
#: entries; every other identity is projected under its own name.
_DEFAULT_RENAMES = {
    "record_index": "actor_key",
    "record_id": "id",
    "ref_index__lead_id": "lead_id_key",
    "ref_index__backup_id": "backup_id_key",
}


def _column_order(overrides: "dict[str, str] | None" = None) -> tuple[str, ...]:
    """The actor fixture's column emission order, with any rename overrides
    substituted in place of their default output name.

    Args:
        overrides: A `rename.columns`-shaped identity -> output name map, or
            None for the unrenamed defaults.

    Returns:
        One output name per `_IDENTITY_ORDER` entry, in that order.
    """
    renames = {**_DEFAULT_RENAMES, **(overrides or {})}
    return tuple(renames.get(identity, identity) for identity in _IDENTITY_ORDER)


def _rows_by_id(
    emit: Emit, sql: str, column_order: tuple[str, ...]
) -> dict[str, dict[str, object]]:
    """Execute sql, zip each row against column_order, and index by its id
    column value.

    Args:
        emit: The open emit to query.
        sql: The render SQL to execute.
        column_order: The column names to zip against each result row, in
            `_column_order`'s output-name space.

    Returns:
        {id -> row dict}, one entry per result row.
    """
    id_name = column_order[_IDENTITY_ORDER.index("record_id")]
    rows = [dict(zip(column_order, row)) for row in emit.query(sql, ())]
    return {row[id_name]: row for row in rows}


@contextmanager
def _actor_emit(
    tmp_path: Path, config: "BaseConfig | None" = None
) -> Iterator[tuple[Emit, BaseTableSpec, str]]:
    """Open the reference-edge fixture and resolve its `actor` spec and fork_path."""
    emit_dir = build_reference_edge_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        fork_path = require_single_branch(emit.sidecar)
        plan = build_base_plan(emit.sidecar, config, notice_sink=discard_notice_sink)
        spec = next(t for t in plan.tables if t.kind == "actor")
        yield emit, spec, fork_path


def _render(
    emit: Emit, spec: BaseTableSpec, fork_path: str, horizon_ns: "int | None"
) -> str:
    """Resolve the emit's runtime anchor and render `spec` at `horizon_ns`."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    return build_base_render_sql(emit.sidecar, fork_path, spec, anchor, horizon_ns)


# ---------------------------------------------------------------------------
# Self key: position and null-ness
# ---------------------------------------------------------------------------


def test_self_key_is_first_projected_column(tmp_path: Path) -> None:
    """The self key is the table's first projected column, ahead of id; it
    reads the row's own `record_index` cell off the state-at spine (spec
    decision 9: base composes the state-at entry point with the row's record
    identity, so a duplicated record's copies each keep their own key)."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, None)
    select_clause = sql.split(" FROM ", 1)[0]
    first_column = select_clause[len("SELECT ") :].split(",", 1)[0].strip()
    assert first_column == '"_base"."record_index" AS "actor_key"'


def test_self_key_never_null(tmp_path: Path) -> None:
    """The self key is projected verbatim and is never NULL."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, None)
        rows = _rows_by_id(emit, sql, _column_order())
    assert all(row["actor_key"] is not None for row in rows.values())


def test_edge_key_sits_immediately_after_its_prop_column(tmp_path: Path) -> None:
    """An edge key sits immediately after its own prop__<p> output column."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, None)
    select_clause = sql.split(" FROM ", 1)[0]
    projected = [p.strip() for p in select_clause[len("SELECT ") :].split(",")]
    lead_idx = next(
        i for i, p in enumerate(projected) if p.endswith('AS "prop__lead_id"')
    )
    assert projected[lead_idx + 1].endswith('AS "lead_id_key"')


# ---------------------------------------------------------------------------
# Edge key resolution scenarios
# ---------------------------------------------------------------------------


def test_resolved_edge_key_equals_target_record_index(tmp_path: Path) -> None:
    """A resolved edge's key equals the target's record_index."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, None)
        rows = _rows_by_id(emit, sql, _column_order())
    assert rows["a001"]["prop__lead_id"] == "t001"
    assert rows["a001"]["lead_id_key"] == 0


def test_dangling_reference_id_present_key_null(tmp_path: Path) -> None:
    """An unmarked dangling reference (t999 names no record, no corrupt run
    recorded it): id present, key NULL. At the tape's end the key is the
    row's `ref_index__lead_id` cell (NULL here), a cell site that draws no
    notice; at a horizon it takes the translated order, which reaches step 5
    in the BIGINT key, so it renders NULL with exactly one
    `reference-unrenderable` notice (design doc § Mechanism 1, The rendering
    and The `reference-unrenderable` notice)."""
    emit_dir = build_reference_edge_emit(tmp_path)
    end = export_base_table(emit_dir, {"title": "Test export", "mode": "base"}, "actor")
    sliced = export_base_table(
        emit_dir,
        {
            "title": "Test export",
            "mode": "base",
            "base": {"slice_at": _MID_TAPE_HORIZON - 1},
        },
        "actor",
    )

    for table in (end, sliced):
        assert table.column("prop__lead_id")["a002"] == "t999"
        assert table.column("lead_id_key")["a002"] is None
    assert end.unrenderable == []
    assert [n.message.split(";", 1)[0] for n in sliced.unrenderable] == [
        "table 'actor' column 'lead_id_key': 1 reference(s) name no target record"
        " and no corrupt run recorded a record_index key for them (or the row"
        " names no declared kind)"
    ]


def test_absent_property_id_null_key_null(tmp_path: Path) -> None:
    """An absent property: id NULL, key NULL."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, None)
        rows = _rows_by_id(emit, sql, _column_order())
    assert rows["a003"]["prop__lead_id"] is None
    assert rows["a003"]["lead_id_key"] is None


def test_target_created_at_or_after_horizon_renders_its_own_index(
    tmp_path: Path,
) -> None:
    """A target created at-or-after the horizon: id present, key the later
    record's own index 2 (translated-site step 2, a real key that joins no
    row at that horizon: design doc § Mechanism 1, The rendering)."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, _MID_TAPE_HORIZON)
        rows = _rows_by_id(emit, sql, _column_order())
    assert rows["a004"]["prop__lead_id"] == "t003"
    assert rows["a004"]["lead_id_key"] == 2


def test_target_deactivated_before_horizon_key_resolves(tmp_path: Path) -> None:
    """A target deactivated before the horizon still resolves (active is
    never a join predicate)."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, _MID_TAPE_HORIZON)
        rows = _rows_by_id(emit, sql, _column_order())
    assert rows["a001"]["backup_id_key"] == 1


def test_later_target_key_is_the_same_at_every_horizon(
    tmp_path: Path,
) -> None:
    """The same emit rendered at the tape's end (the `ref_index__` cell) and
    at a mid-tape horizon before t003's creation (translated-site step 2)
    renders a004's key as t003's own index 2 at both: a foreign key's value
    is horizon-invariant (design doc § Mechanism 1, The rendering)."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        sql_horizon = _render(emit, spec, fork_path, _MID_TAPE_HORIZON)
        sql_end = _render(emit, spec, fork_path, None)
        rows_horizon = _rows_by_id(emit, sql_horizon, _column_order())
        rows_end = _rows_by_id(emit, sql_end, _column_order())
    assert rows_horizon["a004"]["lead_id_key"] == 2
    assert rows_end["a004"]["lead_id_key"] == 2


def test_two_properties_on_one_kind_yield_two_named_key_columns(
    tmp_path: Path,
) -> None:
    """Two properties on one kind referencing the same target kind yield two
    key columns, each named per its own property."""
    with _actor_emit(tmp_path) as (emit, spec, fork_path):
        assert [rk.property_name for rk in spec.reference_keys] == [
            "lead_id",
            "backup_id",
        ]
        sql = _render(emit, spec, fork_path, None)
        rows = _rows_by_id(emit, sql, _column_order())
    assert rows["a001"]["lead_id_key"] == 0
    assert rows["a001"]["backup_id_key"] == 1


# ---------------------------------------------------------------------------
# Row-duplicated target: no fan-out
# ---------------------------------------------------------------------------


def test_duplicated_target_row_does_not_fan_out(tmp_path: Path) -> None:
    """A row-duplicated target (identical (record_id, record_index) pair)
    yields no more output rows than the spine — no fan-out."""
    emit_dir = build_duplicated_target_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        fork_path = require_single_branch(emit.sidecar)
        plan = build_base_plan(emit.sidecar, None, notice_sink=discard_notice_sink)
        spec = next(t for t in plan.tables if t.kind == "actor")
        sql = _render(emit, spec, fork_path, None)
        rows = emit.query(sql, ())
    assert len(rows) == 1


# ---------------------------------------------------------------------------
# Renamed key columns
# ---------------------------------------------------------------------------


def test_renamed_key_columns_appear_under_their_renamed_names(tmp_path: Path) -> None:
    """A rename.columns entry over record_index / ref_index__<p> is honored:
    the renamed key columns appear under their renamed names."""
    overrides = {"record_index": "actor_sk", "ref_index__lead_id": "lead_sk"}
    config = BaseConfig(rename=[RenameEntry(table="records__actor", columns=overrides)])
    with _actor_emit(tmp_path, config) as (emit, spec, fork_path):
        sql = _render(emit, spec, fork_path, None)
        rows = _rows_by_id(emit, sql, _column_order(overrides))
    assert rows["a001"]["actor_sk"] == 0
    assert rows["a001"]["lead_sk"] == 0
    assert '"actor_key"' not in sql

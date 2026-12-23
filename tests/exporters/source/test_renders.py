"""Tests for the two declared-table render SQL builders: `build_state_render_sql`
and `build_junction_render_sql` (`exporters/source/renders.py`, § 3b).

Runs each render's SQL directly against declared-type emits
(`_source_emits.build_source_test_emit` and its siblings), asserting the
faithful-read composition, wallclock rendering, default-election join-free
SQL, and total ordering the design doc specifies. `window=None` call sites
exercise the full-export contract (one row per record, `updated_at` included,
native types). The event-log render is its own suite
(`test_events_render.py`); key-election joins are
`test_election_renders.py`'s.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

import duckdb
import pytest
from _support.corrupt_runs import run_corrupt, spanning_dir
from _support.notices import discard_notice_sink
from _support.source_export import export_source_tables

from fabulexa_forge.anchor import render_anchor_temporal_expr, resolve_effective_anchor
from fabulexa_forge.config.models import (
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceTableDecl,
)
from fabulexa_forge.derivations.recorded_trail import build_recorded_trail_end_sql
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    SourcePlan,
    SourceStateTablePlan,
    build_source_plan,
)
from fabulexa_forge.exporters.source.renders import (
    build_junction_render_sql,
    build_junction_unrenderable_sites,
    build_state_render_sql,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

from ._source_emits import (
    MEMBERS_PROPERTY,
    build_degenerate_slice_only_source_emit,
    build_slice_only_source_emit,
    build_source_junction_selection_emit,
    build_source_test_emit,
    listed_row,
    listed_type,
    members_table,
    prop,
    write_source_emit,
)

if TYPE_CHECKING:
    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.reader.emit import Emit

# ---------------------------------------------------------------------------
# Plan-building + row-mapping helpers
# ---------------------------------------------------------------------------


@contextmanager
def _plan(
    emit_dir: Path,
    tables: "tuple[SourceTableDecl, ...]",
    keys: "dict[str, KeySurface] | None" = None,
) -> "Iterator[tuple[Emit, SourcePlan]]":
    """Open `emit_dir` and build a SourcePlan over `tables` with `keys`
    elected, resolving the anchor and election the way the engine does."""
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(tables=tables),
        keys=keys,
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)
        yield emit, plan


def _state(plan: SourcePlan, name: str) -> SourceStateTablePlan:
    """The sole `state` unit named `name`."""
    table = next(t for t in plan.tables if t.name == name)
    assert isinstance(table, SourceStateTablePlan)
    return table


def _junction(plan: SourcePlan, name: str) -> SourceJunctionTablePlan:
    """The sole `junction` unit named `name`."""
    table = next(t for t in plan.tables if t.name == name)
    assert isinstance(table, SourceJunctionTablePlan)
    return table


def _col_map(
    table: "SourceStateTablePlan | SourceJunctionTablePlan", row: tuple[object, ...]
) -> dict[str, object]:
    """Zip a result row against a table unit's output column names."""
    return {out: value for (_, out), value in zip(table.columns, row)}


def _mapped_rows(
    emit: "Emit", table: "SourceStateTablePlan | SourceJunctionTablePlan", sql: str
) -> list[dict[str, object]]:
    """Execute sql and zip every row against `table`'s output column names."""
    return [_col_map(table, row) for row in emit.query(sql, ())]


_SPANNING_TABLES: "tuple[SourceTableDecl, ...]" = (
    SourceTableDecl(name="visit", kind="visit"),
    SourceTableDecl(name="shift", kind="shift"),
    SourceTableDecl(name="location", kind="location"),
    SourceTableDecl(name="order", kind="order"),
    SourceTableDecl(name="actor", kind="actor"),
    SourceTableDecl(
        name="visit_team",
        membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
    ),
)

# ---------------------------------------------------------------------------
# `state` render: full export
# ---------------------------------------------------------------------------


def test_state_render_wallclock_created_at_and_raw_ordering(tmp_path: Path) -> None:
    """created_at renders wallclock through the shared anchor renderer; ORDER
    BY is raw sim-time, never the rendered column."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _state(plan, "visit")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
    expected = render_anchor_temporal_expr(
        plan.anchor, '"_rec"."created_sim_time"', "created_at", "timestamp"
    )
    assert expected in sql
    order_clause = sql.split("ORDER BY", 1)[1]
    assert '"_rec"."created_sim_time"' in order_clause
    assert "created_at" not in order_clause


def test_state_render_full_snapshot_active_deactivated_at(tmp_path: Path) -> None:
    """deactivated_at is NULL exactly for the active record; fork_path dropped."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _state(plan, "location")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = {r["id"]: r for r in _mapped_rows(emit, table, sql)}
    assert rows["loc001"]["active"] is True
    assert rows["loc001"]["deactivated_at"] is None
    assert rows["loc002"]["active"] is False
    assert "2024-01-01" in str(rows["loc002"]["deactivated_at"])
    assert "fork_path" not in rows["loc001"]


def test_state_render_reference_column_id_only_unjoined(tmp_path: Path) -> None:
    """A reference-annotated prop__ column lands verbatim, id-only, unjoined."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _state(plan, "order")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert rows[0]["location_id"] == "loc001"


def test_state_render_default_identity_composes_join_free_sql(tmp_path: Path) -> None:
    """A table whose identity/edge surfaces are all at their default
    (record_id) composes no per-edge or self-identity join — its one LEFT JOIN
    is the recorded trail's, for `updated_at`."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _state(plan, "order")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        trail_sql = build_recorded_trail_end_sql(plan.fork_path, "order")
    assert trail_sql in sql
    assert sql.replace(trail_sql, "").count("LEFT JOIN") == 1


def test_state_render_full_export_includes_updated_at(tmp_path: Path) -> None:
    """A full export renders `updated_at` (last_mutation_sim_time), wallclock."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _state(plan, "visit")
        assert any(out == "updated_at" for _, out in table.columns)
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = {r["id"]: r for r in _mapped_rows(emit, table, sql)}
    assert "2024-01-01" in str(rows["v001"]["updated_at"])


def test_state_render_determinism(tmp_path: Path) -> None:
    """Two renders of the same table compose byte-identical SQL."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _state(plan, "visit")
        sql_a = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        sql_b = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
    assert sql_a == sql_b


# ---------------------------------------------------------------------------
# `junction` render: full export
# ---------------------------------------------------------------------------


def test_junction_render_naming_and_open_interval(tmp_path: Path) -> None:
    """record_id-><K>_id; left_at NULL while open; elem__/member__ projected."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
        rows = _mapped_rows(emit, table, sql)
    assert len(rows) == 2
    for row in rows:
        assert row["visit_id"] == "v001"
    closed = next(r for r in rows if r["role_name"] == "lead")
    still_open = next(r for r in rows if r["role_name"] == "support")
    assert closed["left_at"] is not None
    assert still_open["left_at"] is None
    assert "2024-01-01" in str(closed["joined_at"])
    assert closed["actor_kind"] == "actor"
    assert closed["actor_id"] == "act001"
    assert still_open["actor_id"] == "act002"


def test_junction_render_wallclock_joined_at_and_raw_ordering(tmp_path: Path) -> None:
    """joined_at renders through the shared renderer; ORDER BY is raw sim-time."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
    expected = render_anchor_temporal_expr(
        plan.anchor, '"_mem"."joined_sim_time"', "joined_at", "timestamp"
    )
    assert expected in sql
    order_clause = sql.split("ORDER BY", 1)[1]
    assert '"_mem"."joined_sim_time"' in order_clause
    assert "joined_at" not in order_clause


def test_junction_render_default_identity_composes_join_free_sql(
    tmp_path: Path,
) -> None:
    """A junction whose owner/member edges are all at their default composes
    no join."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
    assert "LEFT JOIN" not in sql


def test_junction_render_determinism(tmp_path: Path) -> None:
    """Two renders of the same junction table compose byte-identical SQL."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        sql_a = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
        sql_b = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
    assert sql_a == sql_b


# ---------------------------------------------------------------------------
# `junction` render: owner selection (`where`, the parent lookup,
# source-row-selection sprint § Phase 2)
# ---------------------------------------------------------------------------


def test_junction_where_renders_only_satisfying_owner_intervals(
    tmp_path: Path,
) -> None:
    """A junction narrowed by owner `where` renders only the intervals of
    satisfying owners — no owner attribute (`region`) projects."""
    tables = (
        SourceTableDecl(
            name="east_ward",
            membership=MembershipRef(kind="worker", property=MEMBERS_PROPERTY),
            where={"prop__region": "west"},
        ),
    )
    with _plan(build_source_junction_selection_emit(tmp_path), tables) as (emit, plan):
        table = _junction(plan, "east_ward")
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
        rows = _mapped_rows(emit, table, sql)
    assert len(rows) == 1
    assert rows[0]["worker_id"] == "w2"
    assert "region" not in rows[0]


def test_junction_unrestricted_owner_selection_composes_no_semi_join(
    tmp_path: Path,
) -> None:
    """No `where`: the owner's full domain needs no
    restriction — no `record_id IN (...)` semi-join composed, byte-identical
    to a junction declared with no selection at all."""
    tables = (
        SourceTableDecl(
            name="all_ward",
            membership=MembershipRef(kind="worker", property=MEMBERS_PROPERTY),
        ),
    )
    with _plan(build_source_junction_selection_emit(tmp_path), tables) as (emit, plan):
        table = _junction(plan, "all_ward")
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
        rows = _mapped_rows(emit, table, sql)
    assert '"_mem"."record_id" IN' not in sql
    assert len(rows) == 2


_HOLDERS = MembershipRef(kind="courier", property="capacity__holders")
"""The spanning fixture's courier holders: r01 holds o02 and o01."""

_HOLDER_KEYS: "dict[str, KeySurface]" = {"order": "record_index"}
"""Orders keyed on `record_index` (BIGINT): an unrecorded holder id renders
NULL by step 5."""


def _unrenderable_holder_bundle(root: Path) -> Path:
    """The spanning fixture marked by a `schema_drift` dropping
    `records__courier.prop__name`, its o02 holder then hand-renamed to o99
    (no order, no recorded key)."""
    bundle = run_corrupt(
        spanning_dir(root / "clean"),
        [
            {
                "kind": "schema_drift",
                "target": {"table": "records__courier"},
                "drop": ["prop__name"],
            }
        ],
        root / "marked",
        1,
    )
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute(
            "UPDATE membership__courier__capacity__holders"
            " SET member__subject__id = 'o99' WHERE member__subject__id = 'o02'"
        )
    return bundle


def _holders_config(where: "dict[str, object] | None") -> dict[str, object]:
    """A source config of the holders junction (`where` when given), orders
    keyed per `_HOLDER_KEYS`."""
    table: dict[str, object] = {
        "name": "holders",
        "membership": {"kind": "courier", "property": "capacity__holders"},
    }
    if where is not None:
        table["where"] = where
    return {
        "title": "Test export",
        "mode": "source",
        "source": {"tables": [table]},
        "keys": _HOLDER_KEYS,
    }


def test_junction_where_matching_no_row_has_no_unrenderable_site(
    tmp_path: Path,
) -> None:
    """A junction whose `where` names the marked bundle's dropped
    `prop__name` matches no row: it has no unrenderable site and its export
    draws no `reference-unrenderable` notice, though the same junction
    without `where` draws one for the unrecorded holder.

    Guards against: the `where_matches_no_row` early return removed
    (`build_junction_unrenderable_sites`) -- the dropped key leaves no owner
    selection, so every holder row counts and the sites return."""
    bundle = _unrenderable_holder_bundle(tmp_path)
    tables = (
        SourceTableDecl(
            name="holders", membership=_HOLDERS, where={"prop__name": "Ada"}
        ),
    )

    with _plan(bundle, tables, _HOLDER_KEYS) as (_, plan):
        table = _junction(plan, "holders")
        assert table.where_matches_no_row
        sites = build_junction_unrenderable_sites(plan.sidecar, plan.fork_path, table)
    narrowed = export_source_tables(
        bundle, _holders_config({"prop__name": "Ada"}), tmp_path / "narrowed.duckdb"
    )
    whole = export_source_tables(
        bundle, _holders_config(None), tmp_path / "whole.duckdb"
    )

    assert sites == ()
    assert narrowed.rows["holders"] == []
    assert narrowed.unrenderable == []
    assert [n.message.split(": ", 1)[0] for n in whole.unrenderable] == [
        "table 'holders' column 'subject_id'"
    ]


# ---------------------------------------------------------------------------
# `junction` render: kind_labels
# ---------------------------------------------------------------------------


def test_junction_render_no_kind_labels_byte_identical_to_default(
    tmp_path: Path,
) -> None:
    """A junction unit with no `kind_labels` renders the member kind column
    verbatim — byte-identical to a plain passthrough column, the no-labels
    no-op guard."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        assert table.kind_labels == ()
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
    assert '"_mem"."member__actor__kind" AS "actor_kind"' in sql
    assert "CASE" not in sql


def test_junction_render_labeled_member_kind_renders_label(tmp_path: Path) -> None:
    """A labeled member kind renders the label; the owner column, ids, and
    timestamps are untouched."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        labeled = replace(table, kind_labels=(("actor", "clinician"),))
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, labeled, plan.anchor
        )
        rows = _mapped_rows(emit, labeled, sql)
    assert {r["actor_kind"] for r in rows} == {"clinician"}
    assert {r["actor_id"] for r in rows} == {"act001", "act002"}
    assert all(r["visit_id"] == "v001" for r in rows)


def test_junction_render_unlabeled_kind_renders_verbatim(tmp_path: Path) -> None:
    """A `kind_labels` map naming a different kind leaves an unlabeled
    member kind verbatim."""
    with _plan(build_source_test_emit(tmp_path), _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        labeled = replace(table, kind_labels=(("location", "site"),))
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, labeled, plan.anchor
        )
        rows = _mapped_rows(emit, labeled, sql)
    assert {r["actor_kind"] for r in rows} == {"actor"}


def test_junction_render_null_member_kind_cell_stays_null(tmp_path: Path) -> None:
    """A NULL member-kind cell (open-interval / non-reference row) stays
    NULL under a `kind_labels` map — the CASE's identity fall-through never
    turns NULL into a rendered string."""
    emit_dir = build_source_test_emit(tmp_path)
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute(
            f'UPDATE "{members_table("visit")}" SET "member__actor__kind" = NULL,'
            ' "member__actor__id" = NULL'
            " WHERE \"elem__role_name\" = 'support'"
        )
    with _plan(emit_dir, _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        labeled = replace(table, kind_labels=(("actor", "clinician"),))
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, labeled, plan.anchor
        )
        rows = _mapped_rows(emit, labeled, sql)
    still_open = next(r for r in rows if r["role_name"] == "support")
    assert still_open["actor_kind"] is None


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="a member kind no sidecar kind names is what the render must pass through",
)
def test_junction_render_corrupted_member_kind_value_renders_verbatim(
    tmp_path: Path,
) -> None:
    """A member-kind value naming no sidecar kind (a corrupted emit's
    mutated cell) renders verbatim — never masked, never an error."""
    emit_dir = build_source_test_emit(tmp_path)
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute(
            f'UPDATE "{members_table("visit")}" SET "member__actor__kind" = ?'
            " WHERE \"elem__role_name\" = 'lead'",
            ["unlisted_kind"],
        )
    with _plan(emit_dir, _SPANNING_TABLES) as (emit, plan):
        table = _junction(plan, "visit_team")
        labeled = replace(table, kind_labels=(("actor", "clinician"),))
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, labeled, plan.anchor
        )
        rows = _mapped_rows(emit, labeled, sql)
    closed = next(r for r in rows if r["role_name"] == "lead")
    assert closed["actor_kind"] == "unlisted_kind"


# ---------------------------------------------------------------------------
# `state` render: `where` predicate (source-row-selection sprint, Phase 1)
# ---------------------------------------------------------------------------


def test_state_render_where_scalar_compiles_equals_and_filters(tmp_path: Path) -> None:
    """A scalar `where` value compiles `=`; only the satisfying row renders."""
    tables = (
        SourceTableDecl(name="loc", kind="location", where={"prop__name": "Ward A"}),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "loc")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert "_rec.\"prop__name\" = 'Ward A'" in sql
    assert len(rows) == 1
    assert rows[0]["id"] == "loc001"


def test_state_render_where_list_compiles_in(tmp_path: Path) -> None:
    """A list `where` value compiles `IN`; every satisfying row renders."""
    tables = (
        SourceTableDecl(
            name="loc", kind="location", where={"prop__name": ["Ward A", "Ward B"]}
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "loc")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert '_rec."prop__name" IN' in sql
    assert {r["id"] for r in rows} == {"loc001", "loc002"}


def test_state_render_where_multiple_entries_and_composed(tmp_path: Path) -> None:
    """Two `where` entries AND-join; a row matching only one entry is
    excluded."""
    tables = (
        SourceTableDecl(
            name="loc",
            kind="location",
            where={"prop__name": "Ward A", "prop__region": "South"},
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "loc")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    where_clause = sql.split(" WHERE ", 1)[1]
    assert " AND " in where_clause
    assert rows == []  # loc001's name matches but region doesn't; loc002 neither


def test_state_render_where_zero_match_emits_empty_table(tmp_path: Path) -> None:
    """A `where` matching no row emits the table empty — declared intent
    drives existence, as for an empty population."""
    tables = (
        SourceTableDecl(name="loc", kind="location", where={"prop__name": "Nowhere"}),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "loc")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert rows == []


def test_state_render_where_null_valued_column_never_selected(tmp_path: Path) -> None:
    """A row whose predicated column is NULL is never selected, even under
    an `IN` list nominally covering every other row's value — `=`/`IN` is
    never satisfied by NULL."""
    emit_dir = build_source_test_emit(tmp_path)
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute(
            'UPDATE "records__location" SET "prop__region" = NULL'
            " WHERE \"record_id\" = 'loc002'"
        )
    tables = (
        SourceTableDecl(
            name="loc", kind="location", where={"prop__region": ["North", "South"]}
        ),
    )
    with _plan(emit_dir, tables) as (emit, plan):
        table = _state(plan, "loc")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert {r["id"] for r in rows} == {"loc001"}


def test_state_render_where_column_omitted_from_columns_still_selects(
    tmp_path: Path,
) -> None:
    """A predicated column absent from `columns` still selects — selection
    and projection are orthogonal; the predicate reads the subject relation,
    not the projected output."""
    tables = (
        SourceTableDecl(
            name="loc",
            kind="location",
            columns=("prop__region",),
            where={"prop__name": "Ward A"},
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "loc")
        assert all(src != "prop__name" for src, _ in table.columns)
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert len(rows) == 1
    assert rows[0]["id"] == "loc001"
    assert "name" not in rows[0]


def test_state_render_where_reference_valued_column_compares_record_ids(
    tmp_path: Path,
) -> None:
    """A `where` on a reference-valued constant property compares base-layer
    record ids, no special case."""
    tables = (
        SourceTableDecl(
            name="ord_match", kind="order", where={"prop__location_id": "loc001"}
        ),
        SourceTableDecl(
            name="ord_nomatch", kind="order", where={"prop__location_id": "loc002"}
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        match_table = _state(plan, "ord_match")
        nomatch_table = _state(plan, "ord_nomatch")
        match_sql = build_state_render_sql(
            plan.sidecar, plan.fork_path, match_table, plan.anchor
        )
        nomatch_sql = build_state_render_sql(
            plan.sidecar, plan.fork_path, nomatch_table, plan.anchor
        )
        match_rows = _mapped_rows(emit, match_table, match_sql)
        nomatch_rows = _mapped_rows(emit, nomatch_table, nomatch_sql)
    assert [r["id"] for r in match_rows] == ["ord001"]
    assert nomatch_rows == []


# ---------------------------------------------------------------------------
# slice_only column omission
# ---------------------------------------------------------------------------


def test_state_render_slice_only_omission_preserves_row_values(
    tmp_path: Path,
) -> None:
    """A non-exempt slice_only column is absent from a full-export state
    render; the row identities and tracked values are unaffected — the
    column-projection-only invariance the render's docstring documents (an
    untracked property never drives reconstruction)."""
    tables = (SourceTableDecl(name="patient", kind="patient"),)
    with _plan(build_slice_only_source_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "patient")
        assert all(src != "prop__loyalty_tier" for src, _ in table.columns)

        narrowed_sql = build_state_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
        narrowed_rows = _mapped_rows(emit, table, narrowed_sql)

        control_table = replace(
            table, columns=table.columns + (("prop__loyalty_tier", "loyalty_tier"),)
        )
        control_sql = build_state_render_sql(
            plan.sidecar, plan.fork_path, control_table, plan.anchor
        )
        control_rows = _mapped_rows(emit, control_table, control_sql)

    narrowed_shape = [(r["id"], r["status"]) for r in narrowed_rows]
    control_shape = [(r["id"], r["status"]) for r in control_rows]
    assert narrowed_shape == control_shape
    assert narrowed_shape == [("p001", "open"), ("p002", "closed")]


def test_state_render_degenerate_unit_still_renders_identity_and_lifecycle(
    tmp_path: Path,
) -> None:
    """A unit whose every property is non-exempt slice_only is never
    suppressed: it still renders its row, carrying identity and lifecycle
    columns with every prop__ column omitted."""
    tables = (SourceTableDecl(name="member", kind="member"),)
    with _plan(build_degenerate_slice_only_source_emit(tmp_path), tables) as (
        emit,
        plan,
    ):
        table = _state(plan, "member")
        assert all(not src.startswith("prop__") for src, _ in table.columns)
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)

    assert len(rows) == 1
    assert rows[0]["id"] == "mem001"
    assert rows[0]["active"] is True


# ---------------------------------------------------------------------------
# `render`: structural-instant rendering elections
# ---------------------------------------------------------------------------


def test_state_render_elects_date_on_created_sim_time(tmp_path: Path) -> None:
    """A `date`-elected `created_sim_time` renders a `datetime.date` value in
    place of the mode-definitional default timestamp."""
    tables = (
        SourceTableDecl(
            name="visit", kind="visit", render={"created_sim_time": "date"}
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "visit")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = {r["id"]: r for r in _mapped_rows(emit, table, sql)}
    assert rows["v001"]["created_at"] == date(2024, 1, 1)


def test_state_render_elects_date_on_deactivated_at(tmp_path: Path) -> None:
    """A `date`-elected `deactivated_at` renders a `datetime.date` for a
    deactivated record and stays NULL for an active one."""
    tables = (
        SourceTableDecl(
            name="location", kind="location", render={"deactivated_at": "date"}
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "location")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = {r["id"]: r for r in _mapped_rows(emit, table, sql)}
    assert rows["loc001"]["deactivated_at"] is None
    assert rows["loc002"]["deactivated_at"] == date(2024, 1, 1)


def test_state_render_elects_timestamptz_composes_absolute_instant_expr(
    tmp_path: Path,
) -> None:
    """A `timestamptz`-elected instant column composes the absolute-instant
    expression through the shared anchor renderer — checked as rendered SQL
    (never executed via the row-tuple path, which needs an optional pytz
    dependency this package never requires)."""
    tables = (
        SourceTableDecl(
            name="visit", kind="visit", render={"created_sim_time": "timestamptz"}
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _state(plan, "visit")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
    expected = render_anchor_temporal_expr(
        plan.anchor, '"_rec"."created_sim_time"', "created_at", "timestamptz"
    )
    assert expected in sql


def test_junction_render_elects_date_on_joined_and_left_at(tmp_path: Path) -> None:
    """A junction table's twin: `date`-elected `joined_sim_time` /
    `left_sim_time` render `datetime.date` values, NULL preserved for the
    still-open interval."""
    tables = (
        SourceTableDecl(
            name="visit_team",
            membership=MembershipRef(kind="visit", property=MEMBERS_PROPERTY),
            render={"joined_sim_time": "date", "left_sim_time": "date"},
        ),
    )
    with _plan(build_source_test_emit(tmp_path), tables) as (emit, plan):
        table = _junction(plan, "visit_team")
        sql = build_junction_render_sql(
            plan.sidecar, plan.fork_path, table, plan.anchor
        )
        rows = _mapped_rows(emit, table, sql)
    closed = next(r for r in rows if r["role_name"] == "lead")
    still_open = next(r for r in rows if r["role_name"] == "support")
    assert closed["joined_at"] == date(2024, 1, 1)
    assert closed["left_at"] == date(2024, 1, 1)
    assert still_open["left_at"] is None


# ---------------------------------------------------------------------------
# `render` map: `date_parse` elections
# ---------------------------------------------------------------------------


def _build_date_parse_patient_emit(tmp_path: Path, dob_value: str) -> Path:
    """A single flat untracked type (`patient`) with one row whose constant
    `prop__dob` payload column carries `dob_value` — the `date_parse`
    render's happy-path and mismatch-attribution fixtures."""
    patient = listed_type("patient", (prop("dob", "VARCHAR", "constant"),))
    rows = {"records__patient": [listed_row("p001", 0, 0, 0, {"prop__dob": dob_value})]}
    return write_source_emit(tmp_path, (patient,), rows, 100)


def test_state_render_date_parse_renders_date_in_place(tmp_path: Path) -> None:
    """`date_parse` on a payload VARCHAR renders DATE in place, output name
    still governed by defaults + `rename`."""
    tables = (
        SourceTableDecl(
            name="patients",
            kind="patient",
            rename={"prop__dob": "birth_date"},
            render={"prop__dob": {"date_parse": "%Y-%m-%d"}},
        ),
    )
    with _plan(_build_date_parse_patient_emit(tmp_path, "2024-06-01"), tables) as (
        emit,
        plan,
    ):
        table = _state(plan, "patients")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert rows[0]["birth_date"] == date(2024, 6, 1)


def test_state_render_date_parse_mismatch_fails_loudly_with_attribution(
    tmp_path: Path,
) -> None:
    """A non-matching value fails the export loudly at query time, naming
    the table, the column, and the offending value — never a silent NULL."""
    tables = (
        SourceTableDecl(
            name="patients",
            kind="patient",
            render={"prop__dob": {"date_parse": "%Y-%m-%d"}},
        ),
    )
    with _plan(_build_date_parse_patient_emit(tmp_path, "not-a-date"), tables) as (
        emit,
        plan,
    ):
        table = _state(plan, "patients")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        with pytest.raises(RunDatabaseError) as exc_info:
            _mapped_rows(emit, table, sql)
    message = str(exc_info.value)
    assert "patients.prop__dob" in message
    assert "not-a-date" in message
    assert "%Y-%m-%d" in message


def test_state_render_date_parse_datetime_format_renders_timestamp(
    tmp_path: Path,
) -> None:
    """A `date_parse` format carrying time directives (the widened family)
    renders naive TIMESTAMP through the declared-table map form, end-to-end."""
    tables = (
        SourceTableDecl(
            name="patients",
            kind="patient",
            rename={"prop__dob": "registered_at"},
            render={"prop__dob": {"date_parse": "%Y-%m-%d %H:%M:%S"}},
        ),
    )
    with _plan(
        _build_date_parse_patient_emit(tmp_path, "2024-06-01 14:30:05"), tables
    ) as (emit, plan):
        table = _state(plan, "patients")
        sql = build_state_render_sql(plan.sidecar, plan.fork_path, table, plan.anchor)
        rows = _mapped_rows(emit, table, sql)
    assert rows[0]["registered_at"] == datetime(2024, 6, 1, 14, 30, 5)

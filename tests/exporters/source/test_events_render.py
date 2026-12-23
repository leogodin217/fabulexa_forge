"""Tests for the event-log render (`exporters/source/events.py`).

`SourceEventSourcePlan` / `SourceEventLogPlan` are hand-constructed directly
(bypassing the plan builder) against the declared-type emits of
`_source_emits` — chiefly `build_events_test_emit` (a tracked `ticket` type
referencing a flat `agent` type, whose watchers are its `MEMBERS_PROPERTY`
membership table). Every hand-constructed source here leaves `SourceEventSourcePlan.render`
at its default `()` (uniformly silent), so every `changes` entry stays raw
codec text — the render-election dispatch at the codec seam (`ElectionKindConflict`,
elected `changes` text, the export-time guards) is `test_value_election_events.py`'s
charter, plan-builder-driven end to end.

The any-kind pair and null-entry scenarios (doc § Source: the event log) plan
through `build_source_plan` instead, over `build_kind_change_emit` and
`build_null_audited_emit`: `only` / `ignore` / `rename` resolve there. So do
the no-declared-target scenario (`build_declared_targets_emit`) and the one
records-arm elected-`changes` scenario (`build_elected_amount_emit`).
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import duckdb
import pytest

from fabulexa_forge.anchor import TemporalRender, resolve_effective_anchor
from fabulexa_forge.config.models import (
    DecimalElection,
    ExportConfig,
    KeySurface,
    MembershipRef,
    SourceConfig,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.errors import SourceColumnUnresolved
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.selection_spine import WhereEntry
from fabulexa_forge.exporters.source.events import (
    SourceEventLogPlan,
    SourceEventSourcePlan,
    build_changes_object_expr,
    build_event_log_sql,
)
from fabulexa_forge.exporters.source.plan import SourceEdgeSurface, build_source_plan
from fabulexa_forge.reader.emit import open_emit

from ._event_log_helpers import changes_of as _changes
from ._event_log_helpers import log_text
from ._event_log_helpers import row_for as _row_for
from ._event_log_helpers import staged_log_rows as _staged_rows
from ._source_emits import (
    GAUGE_KIND,
    MEMBERS_PROPERTY,
    OCCURRENCE_KIND,
    PAIRING_KIND,
    UNDECLARED_KIND_CELLS,
    build_declared_targets_emit,
    build_elected_amount_emit,
    build_event_log_suppressed_update_test_emit,
    build_event_tie_test_emit,
    build_events_test_emit,
    build_kind_change_emit,
    build_null_audited_emit,
    build_source_junction_selection_emit,
    members_table,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _agent_record_index_edge(
    source_column: str, kind_column: str | None = None
) -> SourceEdgeSurface:
    """A single-target-kind change edge translating `source_column` through
    `agent`'s record_index surface (digit-rendered). `kind_column` is the
    per-row kind column of a member id column; None for a fixed reference."""
    return SourceEdgeSurface(
        source_column=source_column,
        per_kind_surfaces=(("agent", "record_index"),),
        kind_column=kind_column,
        rendered_type="VARCHAR",
    )


def _identity_pairs(
    bare_names: tuple[str, ...], rename: dict[str, str] | None = None
) -> tuple[tuple[str, str], ...]:
    """(bare, output) pairs for `audited_properties`: the bare name, unless
    `rename` maps it to an output key."""
    mapping = rename or {}
    return tuple((bare, mapping.get(bare, bare)) for bare in bare_names)


def _ticket_source(
    audited_properties: tuple[str, ...],
    *,
    item_surface: KeySurface = "record_id",
    change_edges: tuple[SourceEdgeSurface, ...] = (),
    item_type: str = "ticket",
    rename: dict[str, str] | None = None,
    kind_labels: tuple[tuple[str, str], ...] = (),
    where: tuple[WhereEntry, ...] = (),
) -> SourceEventSourcePlan:
    """A records-source unit over `ticket`."""
    return SourceEventSourcePlan(
        item_type=item_type,
        kind="ticket",
        property=None,
        audited_properties=_identity_pairs(audited_properties, rename),
        kind_labels=kind_labels,
        item_surface=item_surface,
        change_edges=change_edges,
        where=where,
    )


def _watchers_source(
    *,
    audited_properties: tuple[str, ...] = ("note", "party"),
    rename: dict[str, str] | None = None,
    kind_labels: tuple[tuple[str, str], ...] = (),
    item_type: str = "ticket.watchers",
) -> SourceEventSourcePlan:
    """A membership-source unit over ticket's watchers (its
    `MEMBERS_PROPERTY`)."""
    return SourceEventSourcePlan(
        item_type=item_type,
        kind="ticket",
        property=MEMBERS_PROPERTY,
        audited_properties=_identity_pairs(audited_properties, rename),
        kind_labels=kind_labels,
        item_surface="record_id",
        change_edges=(
            _agent_record_index_edge("member__party__id", "member__party__kind"),
        ),
    )


def _worker_ward_source(*, where: tuple[WhereEntry, ...] = ()) -> SourceEventSourcePlan:
    """A membership-source unit over worker's ward (its `MEMBERS_PROPERTY`,
    `build_source_junction_selection_emit`): two owners, day/night,
    `prop__region` constant east/west, one interval each — the owner
    `where` narrowing fixture (doc § The parent lookup)."""
    return SourceEventSourcePlan(
        item_type="worker.ward",
        kind="worker",
        property=MEMBERS_PROPERTY,
        audited_properties=_identity_pairs(("desk",)),
        kind_labels=(),
        item_surface="record_id",
        change_edges=(),
        where=where,
    )


# ---------------------------------------------------------------------------
# build_changes_object_expr
# ---------------------------------------------------------------------------


def _eval_scalar(sql_expr: str) -> object:
    con = duckdb.connect()
    try:
        return con.execute(f"SELECT {sql_expr}").fetchone()[0]  # type: ignore[index]
    finally:
        con.close()


class TestBuildChangesObjectExpr:
    def test_empty_tuple_is_empty_object(self) -> None:
        assert _eval_scalar(build_changes_object_expr(())) == "{}"

    def test_sql_null_renders_json_null(self) -> None:
        expr = build_changes_object_expr((("a", "CAST(NULL AS VARCHAR)", "'x'"),))
        assert _eval_scalar(expr) == '{"a":[null,"x"]}'

    def test_escapes_quotes_backslashes_control_chars_in_values(self) -> None:
        expr = build_changes_object_expr(
            (("k", "CAST(NULL AS VARCHAR)", "'a\"b\\c' || chr(10)"),)
        )
        parsed = json.loads(_eval_scalar(expr))  # type: ignore[arg-type]
        assert parsed["k"] == [None, 'a"b\\c\n']

    def test_escapes_quotes_in_keys(self) -> None:
        expr = build_changes_object_expr((('k"1', "'x'", "'y'"),))
        parsed = json.loads(_eval_scalar(expr))  # type: ignore[arg-type]
        assert parsed == {'k"1': ["x", "y"]}

    def test_entry_order_preserved_byte_exactly(self) -> None:
        expr = build_changes_object_expr((("b", "'1'", "'2'"), ("a", "'3'", "'4'")))
        assert _eval_scalar(expr) == '{"b":["1","2"],"a":["3","4"]}'


# ---------------------------------------------------------------------------
# Records source: create / update / deactivation
# ---------------------------------------------------------------------------


class TestRecordsSourceCreateUpdateDeactivation:
    def _log(self) -> SourceEventLogPlan:
        source = _ticket_source(
            ("ticket_type", "status", "priority", "assignee_id"),
            change_edges=(_agent_record_index_edge("prop__assignee_id"),),
        )
        return SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )

    def test_create_every_audited_property_null_to_value(self, tmp_path: Path) -> None:
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
            rows = _staged_rows(emit, sql)

        t001_create = _row_for(rows, "t001", "create")
        assert t001_create["item_type"] == "ticket"
        assert _changes(t001_create) == {
            "ticket_type": [None, "bug"],
            "status": [None, "open"],
            "priority": [None, "1"],
            "assignee_id": [None, "0"],
        }

        # t003's assignee_id is NULL — a `[null, null]` entry records
        # nothing, so the create omits it (source.md § The event log).
        t003_create = _row_for(rows, "t003", "create")
        assert _changes(t003_create) == {
            "ticket_type": [None, "feature"],
            "status": [None, "pending"],
            "priority": [None, "9"],
        }

    def test_update_exactly_differing_entries_no_discriminator(
        self, tmp_path: Path
    ) -> None:
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
            rows = _staged_rows(emit, sql)

        updates = [r for r in rows if r["item_id"] == "t001" and r["event"] == "update"]
        assert len(updates) == 2
        by_changes = sorted((_changes(r) for r in updates), key=lambda c: list(c))
        assert by_changes[1] == {"status": ["open", "closed"]}
        assert by_changes[0] == {"priority": ["1", "5"]}
        # An unchanged audited property never appears in an update changeset.
        for changes in by_changes:
            assert "ticket_type" not in changes

    def test_deactivation_is_an_update_writing_the_soft_delete_pair(
        self, tmp_path: Path
    ) -> None:
        """A record's end-of-life is an `update` writing exactly the
        soft-delete pair — the state render's lifecycle story — never a
        `destroy` beside a persisting state row; payload properties carry
        no entry, and `item_id` still resolves through the identity join."""
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
            rows = _staged_rows(emit, sql)

        assert not [r for r in rows if r["event"] == "destroy"]
        t002_deactivation = _row_for(rows, "t002", "update")
        assert t002_deactivation["item_id"] is not None
        assert _changes(t002_deactivation) == {
            "active": ["true", "false"],
            "deactivated_at": [None, "2024-01-01 00:00:00.180000"],
        }


# ---------------------------------------------------------------------------
# `where` narrowing (source-row-selection sprint § Phase 3, doc § Row
# selection): the fold input narrows to the selection spine; every event of
# an excluded record/owner is excluded, create and deactivation (join/leave)
# alike.
# ---------------------------------------------------------------------------


class TestWhereNarrowedRecordsSource:
    def test_where_excludes_every_event_of_a_non_satisfying_record(
        self, tmp_path: Path
    ) -> None:
        """Only the satisfying record's events remain — its own create and
        deactivation update both included; the excluded records' events
        (including their own deactivation) are entirely absent."""
        where = (
            WhereEntry(
                key="assignee_id",
                side="owner",
                source_column="prop__assignee_id",
                sql_type="VARCHAR",
                value="agent_b",
            ),
        )
        source = _ticket_source(("status",), where=where)
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        assert {r["item_id"] for r in rows} == {"t002"}
        assert {r["event"] for r in rows} == {"create", "update"}

    def test_predicated_property_need_not_be_audited(self, tmp_path: Path) -> None:
        """`where` is orthogonal to the audited property set: a property may
        be predicated and never appear in `changes`."""
        where = (
            WhereEntry(
                key="assignee_id",
                side="owner",
                source_column="prop__assignee_id",
                sql_type="VARCHAR",
                value="agent_a",
            ),
        )
        source = _ticket_source(("status",), where=where)
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        assert {r["item_id"] for r in rows} == {"t001"}
        for row in rows:
            assert "assignee_id" not in _changes(row)

    def test_where_narrowed_id_stays_dense_and_one_based(self, tmp_path: Path) -> None:
        """`id` is dense and 1-based over the narrowed whole-tape set —
        excluded records reserve no numbers."""
        where = (
            WhereEntry(
                key="assignee_id",
                side="owner",
                source_column="prop__assignee_id",
                sql_type="VARCHAR",
                value="agent_b",
            ),
        )
        source = _ticket_source(("status",), where=where)
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        ids = [r["id"] for r in rows]
        assert ids == list(range(1, len(rows) + 1))


class TestWhereNarrowedMembershipSource:
    def test_owner_where_excludes_both_join_and_leave_of_excluded_owner(
        self, tmp_path: Path
    ) -> None:
        """The owner `where` narrows through the parent lookup: w1 (region
        east) satisfies and contributes both its join and leave; w2's
        (region west) collection is excluded wholesale — it never even
        contributes its own join-only row."""
        where = (
            WhereEntry(
                key="region",
                side="owner",
                source_column="prop__region",
                sql_type="VARCHAR",
                value="east",
            ),
        )
        log = SourceEventLogPlan(
            name="versions",
            sources=(_worker_ward_source(where=where),),
            item_id_type="VARCHAR",
            keys=None,
        )
        emit_dir = build_source_junction_selection_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        assert {r["item_id"] for r in rows} == {"w1"}
        assert {r["event"] for r in rows} == {"create", "destroy"}


class TestEmptyAuditedSet:
    def test_create_empty_object_deactivation_still_carries_the_pair(
        self, tmp_path: Path
    ) -> None:
        """With an empty audited set, a create emits `{}` (the lifecycle
        event is itself information) while the deactivation update still
        carries the soft-delete pair — it is the event's own content, not
        an audited-set projection."""
        source = _ticket_source(())
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)
        assert not [r for r in rows if r["event"] == "destroy"]
        t002_create = _row_for(rows, "t002", "create")
        t002_deactivation = _row_for(rows, "t002", "update")
        assert t002_create["changes"] == "{}"
        assert _changes(t002_deactivation) == {
            "active": ["true", "false"],
            "deactivated_at": [None, "2024-01-01 00:00:00.180000"],
        }


class TestItemIdTypeRule:
    def test_non_varchar_item_id_type_casts(self, tmp_path: Path) -> None:
        source = _ticket_source(("status",), item_surface="record_index")
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="BIGINT", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)
        t001_create = _row_for(rows, 0, "create")
        assert isinstance(t001_create["item_id"], int)


# ---------------------------------------------------------------------------
# Membership source
# ---------------------------------------------------------------------------


class TestMembershipSource:
    def _log(self) -> SourceEventLogPlan:
        return SourceEventLogPlan(
            name="versions",
            sources=(_watchers_source(),),
            item_id_type="VARCHAR",
            keys=None,
        )

    def test_join_creates_leave_destroys_field_expansion(self, tmp_path: Path) -> None:
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
            rows = _staged_rows(emit, sql)

        assert {r["item_type"] for r in rows} == {"ticket.watchers"}
        assert {r["item_id"] for r in rows} == {"t001"}

        creates = [r for r in rows if r["event"] == "create"]
        destroys = [r for r in rows if r["event"] == "destroy"]
        assert len(creates) == 2
        assert len(destroys) == 1

        urgent_create = next(
            r for r in creates if _changes(r).get("note") == [None, "urgent"]
        )
        assert _changes(urgent_create) == {
            "note": [None, "urgent"],
            "party_kind": [None, "agent"],
            "party_id": [None, "0"],
        }
        urgent_destroy = destroys[0]
        assert _changes(urgent_destroy) == {
            "note": ["urgent", None],
            "party_kind": ["agent", None],
            "party_id": ["0", None],
        }
        fyi_create = next(
            r for r in creates if _changes(r).get("note") == [None, "fyi"]
        )
        assert _changes(fyi_create) == {
            "note": [None, "fyi"],
            "party_kind": [None, "agent"],
            "party_id": [None, "1"],
        }


# ---------------------------------------------------------------------------
# Total order
# ---------------------------------------------------------------------------


class TestTotalOrderTieFree:
    def test_coincident_event_sim_time_broken_by_item_type(
        self, tmp_path: Path
    ) -> None:
        """t002's deactivation update and t001's watchers 'fyi' join both
        land at event_sim_time=180ms; `item_type` ('ticket' <
        'ticket.watchers') must break the tie deterministically."""
        ticket_source = _ticket_source(("status",))
        watchers_source = _watchers_source()
        log = SourceEventLogPlan(
            name="versions",
            sources=(ticket_source, watchers_source),
            item_id_type="VARCHAR",
            keys=None,
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        t002_deactivation_idx = next(
            i
            for i, r in enumerate(rows)
            if r["item_type"] == "ticket"
            and r["item_id"] == "t002"
            and r["event"] == "update"
        )
        fyi_create_idx = next(
            i
            for i, r in enumerate(rows)
            if r["item_type"] == "ticket.watchers"
            and r["event"] == "create"
            and _changes(r).get("note") == [None, "fyi"]
        )
        # Both events genuinely coincide on event_sim_time (180ms).
        assert (
            rows[t002_deactivation_idx]["occurred_at"]
            == rows[fyi_create_idx]["occurred_at"]
        )
        assert t002_deactivation_idx < fyi_create_idx


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


class TestDeterminism:
    def test_two_renders_produce_identical_sql(self, tmp_path: Path) -> None:
        source = _ticket_source(("status", "priority"))
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql_a = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            sql_b = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
        assert sql_a == sql_b


# ---------------------------------------------------------------------------
# `id`: dense ROW_NUMBER over every rendered row, tape-anchored under a window
# ---------------------------------------------------------------------------


class TestEventLogId:
    def test_full_export_id_runs_dense_and_monotone(self, tmp_path: Path) -> None:
        """A full export's `id` is 1..N with no gaps, ascending in emitted
        row order (rows already arrive `ORDER BY "id"`)."""
        ticket_source = _ticket_source(("status", "priority"))
        watchers_source = _watchers_source()
        log = SourceEventLogPlan(
            name="versions",
            sources=(ticket_source, watchers_source),
            item_id_type="VARCHAR",
            keys=None,
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        ids = [r["id"] for r in rows]
        assert ids == list(range(1, len(rows) + 1))

    @pytest.mark.nonconformant_emit(
        checks={"C22"},
        reason="t600's status is written again at its own value: the empty update is "
        "the subject",
    )
    def test_empty_update_takes_its_own_id_density_holds(self, tmp_path: Path) -> None:
        """A reasserted-at-its-current-value update renders with empty
        `changes` and its own `id`, and every row's `id` stays consecutive
        — each rendered fold row takes one number."""
        source = _ticket_source(("status",))
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_event_log_suppressed_update_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        # Doc Decision 13 (spec decision 7): the no-op update is no longer
        # suppressed; it renders as `changes = {}` between the payload update
        # and the deactivation, with its own id.
        updates = [r for r in rows if r["item_id"] == "t600" and r["event"] == "update"]
        assert [_changes(update) for update in updates] == [
            {"status": ["open", "closed"]},
            {},
            {
                "active": ["true", "false"],
                "deactivated_at": [None, "2024-01-01 00:00:00.250000"],
            },
        ]
        assert updates[1]["id"] == updates[0]["id"] + 1

        ids = [r["id"] for r in rows]
        assert ids == list(range(1, len(rows) + 1))


# ---------------------------------------------------------------------------
# Before-image ordering: coincident update and deactivation
# ---------------------------------------------------------------------------


class TestCoincidentUpdateAndDeactivation:
    """A record whose change and deactivation share one sim_time.

    The fold emits two events at that instant (event_class 1 and 2). The
    before-image LAG must break the tie on `event_class`; ordering on
    `event_sim_time` alone leaves the pair orderable either way, and the
    swap corrupts the payload update — it would read the `d` row's nulled
    after-image as its before-image.
    """

    @staticmethod
    def _log() -> SourceEventLogPlan:
        return SourceEventLogPlan(
            name="audit_log",
            sources=(_ticket_source(("status",)),),
            item_id_type="VARCHAR",
            keys=None,
        )

    def test_lag_window_breaks_the_tie_on_event_class(self, tmp_path: Path) -> None:
        """The compiled lag window orders by (event_sim_time, event_class).

        Asserted on the SQL rather than only on results: a tie resolved by
        chance would let a result-only test pass against the broken order.
        """
        emit_dir = build_event_tie_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
        assert (
            'ORDER BY "_valued"."event_sim_time", "_valued"."event_class"'
            in log_text(sql)
        ), "the before-image LAG must carry a total order within a record"

    @staticmethod
    def _t900_updates(rows: list[dict[str, object]]) -> list[dict[str, object]]:
        """t900's two coincident update rows, emitted order: the payload
        update first (event_class 1), the deactivation second (2)."""
        updates = [r for r in rows if r["item_id"] == "t900" and r["event"] == "update"]
        assert len(updates) == 2
        return updates

    def test_before_images_chain_through_the_tied_pair(self, tmp_path: Path) -> None:
        """create -> update -> deactivation: the payload update carries the
        prior committed value, never the `d` row's nulled after-image."""
        emit_dir = build_event_tie_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
            rows = _staged_rows(emit, sql)

        assert _changes(_row_for(rows, "t900", "create")) == {"status": [None, "open"]}
        payload_update, deactivation = self._t900_updates(rows)
        assert _changes(payload_update) == {"status": ["open", "closed"]}
        assert _changes(deactivation) == {
            "active": ["true", "false"],
            "deactivated_at": [None, "2024-01-01 00:00:00.150000"],
        }

    def test_the_update_and_deactivation_do_share_an_instant(
        self, tmp_path: Path
    ) -> None:
        """Guards the fixture itself: without the tie the test above is vacuous."""
        emit_dir = build_event_tie_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
            rows = _staged_rows(emit, sql)

        payload_update, deactivation = self._t900_updates(rows)
        assert payload_update["occurred_at"] == deactivation["occurred_at"]
        assert payload_update["id"] < deactivation["id"]


# ---------------------------------------------------------------------------
# `changes` key resolution: `rename`
# ---------------------------------------------------------------------------


class TestRenamedRecordsProperty:
    def test_renamed_property_changes_key_used_order_preserved(
        self, tmp_path: Path
    ) -> None:
        """A `rename`d bare property's `changes` entry uses the output key
        in create and update rows; key order stays the given
        `audited_properties` order — rename relabels, never reorders. The
        deactivation changeset's fixed keys are outside rename's reach."""
        source = _ticket_source(
            ("ticket_type", "status", "priority", "assignee_id"),
            rename={"priority": "level"},
            change_edges=(_agent_record_index_edge("prop__assignee_id"),),
        )
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        t001_create = _row_for(rows, "t001", "create")
        raw = t001_create["changes"]
        assert isinstance(raw, str)
        assert list(json.loads(raw).keys()) == [
            "ticket_type",
            "status",
            "level",
            "assignee_id",
        ]
        assert _changes(t001_create)["level"] == [None, "1"]
        assert "priority" not in _changes(t001_create)

        t001_updates = [
            r for r in rows if r["item_id"] == "t001" and r["event"] == "update"
        ]
        assert any(_changes(r).get("level") == ["1", "5"] for r in t001_updates)
        for r in t001_updates:
            assert "priority" not in _changes(r)

        t002_deactivation = _row_for(rows, "t002", "update")
        assert _changes(t002_deactivation) == {
            "active": ["true", "false"],
            "deactivated_at": [None, "2024-01-01 00:00:00.180000"],
        }


class TestRenamedMembershipField:
    def test_renamed_reference_field_expands_to_g_kind_g_id(
        self, tmp_path: Path
    ) -> None:
        """A membership reference field renamed `party -> handler` yields
        `handler_kind` / `handler_id` entries in place of `party_kind` /
        `party_id`."""
        log = SourceEventLogPlan(
            name="versions",
            sources=(_watchers_source(rename={"party": "handler"}),),
            item_id_type="VARCHAR",
            keys=None,
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        creates = [r for r in rows if r["event"] == "create"]
        urgent_create = next(
            r for r in creates if _changes(r).get("note") == [None, "urgent"]
        )
        assert _changes(urgent_create) == {
            "note": [None, "urgent"],
            "handler_kind": [None, "agent"],
            "handler_id": [None, "0"],
        }
        assert "party_kind" not in _changes(urgent_create)
        assert "party_id" not in _changes(urgent_create)


# ---------------------------------------------------------------------------
# `<f>_kind` labeling
# ---------------------------------------------------------------------------


class TestMembershipKindLabeling:
    def _urgent_rows(
        self, tmp_path: Path, kind_labels: "tuple[tuple[str, str], ...]"
    ) -> list[dict[str, object]]:
        log = SourceEventLogPlan(
            name="versions",
            sources=(_watchers_source(kind_labels=kind_labels),),
            item_id_type="VARCHAR",
            keys=None,
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            return _staged_rows(emit, sql)

    def test_labeled_kind_renders_label_in_old_and_new_halves(
        self, tmp_path: Path
    ) -> None:
        rows = self._urgent_rows(tmp_path, (("agent", "clinician"),))
        urgent_create = next(
            r
            for r in rows
            if r["event"] == "create" and _changes(r).get("note") == [None, "urgent"]
        )
        urgent_destroy = next(
            r
            for r in rows
            if r["event"] == "destroy" and _changes(r).get("note") == ["urgent", None]
        )
        assert _changes(urgent_create)["party_kind"] == [None, "clinician"]
        assert _changes(urgent_destroy)["party_kind"] == ["clinician", None]

    def test_unlabeled_kind_renders_verbatim(self, tmp_path: Path) -> None:
        rows = self._urgent_rows(tmp_path, (("resource", "consultant"),))
        fyi_create = next(
            r
            for r in rows
            if r["event"] == "create" and _changes(r).get("note") == [None, "fyi"]
        )
        assert _changes(fyi_create)["party_kind"] == [None, "agent"]

    @pytest.mark.nonconformant_emit(
        checks={"C17"},
        reason="a member kind names no kind of the sidecar: the mutated cell",
    )
    def test_corrupted_kind_value_renders_verbatim(self, tmp_path: Path) -> None:
        """A member-kind value naming no sidecar kind (a corrupted emit's
        mutated cell) renders verbatim — never masked, never an error."""
        emit_dir = build_events_test_emit(tmp_path)
        with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
            conn.execute(
                f'UPDATE "{members_table("ticket")}"'
                " SET \"member__party__kind\" = 'unlisted_kind'"
                " WHERE \"elem__note\" = 'urgent'"
            )
        log = SourceEventLogPlan(
            name="versions",
            sources=(_watchers_source(kind_labels=(("agent", "clinician"),)),),
            item_id_type="VARCHAR",
            keys=None,
        )
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        urgent_create = next(
            r
            for r in rows
            if r["event"] == "create" and _changes(r).get("note") == [None, "urgent"]
        )
        assert _changes(urgent_create)["party_kind"] == [None, "unlisted_kind"]


class TestNoLabelsByteIdenticalToday:
    def test_membership_kind_passthrough_composes_no_case(self, tmp_path: Path) -> None:
        """With `kind_labels=()`, the member-kind value expression is the
        raw column, unwrapped — no labeling CASE composes."""
        log = SourceEventLogPlan(
            name="versions",
            sources=(_watchers_source(),),
            item_id_type="VARCHAR",
            keys=None,
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
        assert 'WHEN "_fold"."member__party__kind" = ' not in log_text(sql)


# ---------------------------------------------------------------------------
# Resolved `item_type`: stamped value and order-key component
# ---------------------------------------------------------------------------


class TestResolvedItemTypeOrdering:
    def test_records_source_item_type_override_replaces_kind_name(
        self, tmp_path: Path
    ) -> None:
        """The stamped `item_type` is the plan's resolved value, not the
        kind name it was constructed from."""
        source = _ticket_source(("status",), item_type="issue")
        log = SourceEventLogPlan(
            name="versions", sources=(source,), item_id_type="VARCHAR", keys=None
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)
        assert {r["item_type"] for r in rows} == {"issue"}

    def test_aliased_split_orders_by_resolved_names_not_natural_kind(
        self, tmp_path: Path
    ) -> None:
        """A coincident-time tie between two sources breaks on the RESOLVED
        item_type, not the kind's natural name — overriding the ticket
        source's item_type to sort after 'ticket.watchers' flips the tie
        order relative to the natural-name case."""
        ticket_source = _ticket_source(("status",), item_type="zzz_ticket")
        log = SourceEventLogPlan(
            name="versions",
            sources=(ticket_source, _watchers_source()),
            item_id_type="VARCHAR",
            keys=None,
        )
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, log, anchor)
            rows = _staged_rows(emit, sql)

        t002_deactivation_idx = next(
            i
            for i, r in enumerate(rows)
            if r["item_type"] == "zzz_ticket"
            and r["item_id"] == "t002"
            and r["event"] == "update"
        )
        fyi_create_idx = next(
            i
            for i, r in enumerate(rows)
            if r["item_type"] == "ticket.watchers"
            and r["event"] == "create"
            and _changes(r).get("note") == [None, "fyi"]
        )
        # Both events genuinely coincide on event_sim_time (180ms).
        assert (
            rows[t002_deactivation_idx]["occurred_at"]
            == rows[fyi_create_idx]["occurred_at"]
        )
        # Flipped from the natural-name case (TestTotalOrderTieFree): 'ticket'
        # < 'ticket.watchers' but 'zzz_ticket' > 'ticket.watchers'.
        assert fyi_create_idx < t002_deactivation_idx


# ---------------------------------------------------------------------------
# `render`: the log's one instant column (`event_sim_time` -> `occurred_at`)
# ---------------------------------------------------------------------------


class TestEventLogRender:
    def _log(self, render: TemporalRender = "timestamp") -> SourceEventLogPlan:
        source = _ticket_source(("status",))
        return SourceEventLogPlan(
            name="versions",
            sources=(source,),
            item_id_type="VARCHAR",
            keys=None,
            render=render,
        )

    def test_default_render_is_naive_local_timestamp(self, tmp_path: Path) -> None:
        """Absent an election, `occurred_at` renders the mode-definitional
        default: a naive local `datetime.datetime`, not a `datetime.date`."""
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(emit.sidecar, fork_path, self._log(), anchor)
            rows = _staged_rows(emit, sql)
        t001_create = _row_for(rows, "t001", "create")
        assert type(t001_create["occurred_at"]) is datetime

    def test_render_date_elects_a_date_value_on_occurred_at(
        self, tmp_path: Path
    ) -> None:
        """`log.render == 'date'` renders `occurred_at` as a `datetime.date`
        through the shared anchor renderer — the same election every mode
        shares."""
        emit_dir = build_events_test_emit(tmp_path)
        with open_emit(emit_dir) as emit:
            fork_path = require_single_branch(emit.sidecar)
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            assert anchor is not None
            sql = build_event_log_sql(
                emit.sidecar, fork_path, self._log("date"), anchor
            )
            rows = _staged_rows(emit, sql)
        t001_create = _row_for(rows, "t001", "create")
        assert isinstance(t001_create["occurred_at"], date)


# ---------------------------------------------------------------------------
# Any-kind pairs and null-entry drops (doc § Source: the event log), planned
# through `build_source_plan`
# ---------------------------------------------------------------------------


def _discard(notice: object) -> None:
    """A notice sink that drops every notice — no scenario here asserts on
    notices."""


def _planned_log_rows(
    emit_dir: Path, *sources: SourceEventSourceDecl
) -> list[dict[str, object]]:
    """Plan a log-only source config auditing `sources` over `emit_dir` and
    render its event log's rows, `id` order."""
    return _planned_config_rows(
        emit_dir,
        ExportConfig(
            title="Test export",
            mode="source",
            source=SourceConfig(events=SourceEventsDecl(name="log", sources=sources)),
        ),
    )


def _planned_config_rows(
    emit_dir: Path, config: ExportConfig
) -> list[dict[str, object]]:
    """Plan `config` (which declares an events block) over `emit_dir` and
    render its event log's rows, `id` order."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, anchor, election, _discard)
        assert plan.events is not None
        sql = build_event_log_sql(
            emit.sidecar, plan.fork_path, plan.events, plan.anchor
        )
        return _staged_rows(emit, sql)


def _changes_keys(rows: list[dict[str, object]]) -> set[str]:
    """Every `changes` key any of `rows` carries."""
    return {key for row in rows for key in _changes(row)}


def _event_identity(rows: list[dict[str, object]]) -> list[tuple[object, ...]]:
    """Each row's event identity — every column but `changes` — row order."""
    return [
        (r["id"], r["item_type"], r["item_id"], r["event"], r["occurred_at"])
        for r in rows
    ]


class TestAnyKindPairAddressing:
    def test_rename_renames_both_entries_only_ignore_take_bare_name(
        self, tmp_path: Path
    ) -> None:
        """Claim 34: a source `rename` of an any-kind property renames both
        entries (`<r>`, `<r>_kind`); `only` / `ignore` address the bare
        name — `only: [at]` keeps the pair, `ignore: [at]` drops it, and
        `at_kind` is no audited property to address."""
        emit_dir = build_kind_change_emit(tmp_path)

        renamed = _planned_log_rows(
            emit_dir,
            SourceEventSourceDecl(kind=OCCURRENCE_KIND, rename={"at": "place"}),
        )
        assert _changes(_row_for(renamed, "h01", "create")) == {
            "place": [None, "x01"],
            "place_kind": [None, "alpha"],
            "note": [None, "a"],
        }
        assert _changes_keys(renamed) == {"place", "place_kind", "note"}

        only = _planned_log_rows(
            emit_dir, SourceEventSourceDecl(kind=OCCURRENCE_KIND, only=("at",))
        )
        assert _changes_keys(only) == {"at", "at_kind"}

        ignored = _planned_log_rows(
            emit_dir, SourceEventSourceDecl(kind=OCCURRENCE_KIND, ignore=("at",))
        )
        assert _changes_keys(ignored) == {"note"}

        with pytest.raises(SourceColumnUnresolved, match="at_kind"):
            _planned_log_rows(
                emit_dir, SourceEventSourceDecl(kind=OCCURRENCE_KIND, only=("at_kind",))
            )


class TestAnyKindPairChangeDetection:
    def test_kind_change_carries_both_halves_unchanged_pair_carries_neither(
        self, tmp_path: Path
    ) -> None:
        """Claim 35 (source.md § The event log, any-kind entries): h01's `at`
        moves `alpha:x01` -> `beta:x01` — the id text is unchanged, yet the
        update carries both
        `at` and `at_kind`; the later `note` update changes neither half and
        carries neither."""
        rows = _planned_log_rows(
            build_kind_change_emit(tmp_path),
            SourceEventSourceDecl(kind=OCCURRENCE_KIND),
        )

        updates = [r for r in rows if r["event"] == "update"]
        assert [_changes(r) for r in updates] == [
            {"at": ["x01", "x01"], "at_kind": ["alpha", "beta"]},
            {"note": ["a", "b"]},
        ]


class TestMembershipNullFieldsOmitted:
    def test_join_and_leave_omit_null_fields(self, tmp_path: Path) -> None:
        """Claim 37: with `join_index` ignored, g01's NULL-note member joins
        and leaves with `{}` — the join omits the `NULL` field, the leave
        omits the field whose old value is `NULL` — while the valued member's
        join carries its entry."""
        rows = _planned_log_rows(
            build_null_audited_emit(tmp_path),
            SourceEventSourceDecl(
                membership=MembershipRef(kind="guest", property=MEMBERS_PROPERTY),
                ignore=("join_index",),
            ),
        )

        creates = [r for r in rows if r["event"] == "create"]
        destroys = [r for r in rows if r["event"] == "destroy"]
        assert [_changes(r) for r in creates] == [{}, {"note": [None, "vip"]}]
        assert [_changes(r) for r in destroys] == [{}]

    def test_every_field_ignored_keeps_every_join_and_leave(
        self, tmp_path: Path
    ) -> None:
        """A membership source whose `ignore` lists `join_index` and every
        element field audits nothing: each join and leave still logs, with
        `changes = {}`, under the same ids and event set as the unfiltered
        source — the order key's field tail is then empty, `join_index`
        alone ordering the source's ties."""
        emit_dir = build_null_audited_emit(tmp_path)
        members = MembershipRef(kind="guest", property=MEMBERS_PROPERTY)

        audited = _planned_log_rows(emit_dir, SourceEventSourceDecl(membership=members))
        bare = _planned_log_rows(
            emit_dir,
            SourceEventSourceDecl(membership=members, ignore=("join_index", "note")),
        )

        assert {r["event"] for r in bare} == {"create", "destroy"}
        assert [_changes(r) for r in bare] == [{}] * len(bare)
        assert _event_identity(bare) == _event_identity(audited)


class TestNullEntryDropsKeepEventIdentity:
    def test_same_ids_and_event_set_with_and_without_null_valued_property(
        self, tmp_path: Path
    ) -> None:
        """Claim 39: auditing g01's NULL `nickname` (its create drops the
        entry) or ignoring it yields the same `id`s and event set — omission
        decides on raw values beneath the numbering."""
        emit_dir = build_null_audited_emit(tmp_path)

        with_null = _planned_log_rows(emit_dir, SourceEventSourceDecl(kind="guest"))
        without = _planned_log_rows(
            emit_dir, SourceEventSourceDecl(kind="guest", ignore=("nickname",))
        )

        # Guards the fixture: the property is audited, and g01's create
        # dropped its `[null, null]` entry.
        assert "nickname" in _changes(_row_for(with_null, "g02", "create"))
        assert "nickname" not in _changes(_row_for(with_null, "g01", "create"))
        assert _event_identity(with_null) == _event_identity(without)


class TestNoDeclaredTargetChanges:
    def test_no_target_property_renders_verbatim_varchar_as_the_state_table(
        self, tmp_path: Path
    ) -> None:
        """Claim 12's event-log half (with claim 11): an audited any-kind
        property with empty `references_kinds` has no surface to translate
        to, so its `changes` entry renders the raw id verbatim — l02's defect
        cell `alpha:a01` reads `a01` / `alpha`, the state table's own
        `none` / `none_kind` values for that cell — and the conformant rows'
        `NULL` pair is omitted from their creates."""
        emit_dir = build_declared_targets_emit(tmp_path, UNDECLARED_KIND_CELLS)

        rows = _planned_log_rows(
            emit_dir, SourceEventSourceDecl(kind=PAIRING_KIND, only=("none",))
        )

        assert [(r["item_id"], r["event"], _changes(r)) for r in rows] == [
            ("l01", "create", {}),
            ("l02", "create", {"none": [None, "a01"], "none_kind": [None, "alpha"]}),
            ("l03", "create", {}),
        ]


class TestRecordsElectedChanges:
    def test_elected_property_renders_elected_text_in_both_halves(
        self, tmp_path: Path
    ) -> None:
        """A records property whose declared table elects `decimal: [6, 3]`
        renders that elected text in both halves of its `changes` entries
        (doc § Event-log and after-image reach: the log's `changes` text is
        the declaring table's rendering), while the update set stays decided
        on raw values — the 45.6789 -> 45.6791 change still emits, though
        both halves render `45.679`."""
        config = ExportConfig(
            title="Test export",
            mode="source",
            source=SourceConfig(
                tables=(
                    SourceTableDecl(
                        name="gauges",
                        kind=GAUGE_KIND,
                        render={"prop__amount": DecimalElection(decimal=(6, 3))},
                    ),
                ),
                events=SourceEventsDecl(
                    name="log", sources=(SourceEventSourceDecl(kind=GAUGE_KIND),)
                ),
            ),
        )

        rows = _planned_config_rows(build_elected_amount_emit(tmp_path), config)

        assert [(r["item_id"], r["event"], _changes(r)) for r in rows] == [
            ("g01", "create", {"amount": [None, "12.346"]}),
            ("g01", "update", {"amount": ["12.346", "45.679"]}),
            ("g01", "update", {"amount": ["45.679", "45.679"]}),
        ]

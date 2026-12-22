"""Tests for derivations.row_state_events.build_row_state_events_sql.

Materialized through the reader against minimal emits built by `_fold_emits`
(one declared type, written through `write_emit` only). Tests cover the
create/update/delete events and their after-images, ordering and op recode,
presentation_id, column order, change_scope, and the error conditions.
"""

from __future__ import annotations

import random
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from _support.conformant import assert_conformant, failing_checks
from _support.emit_rows import history_row
from _support.sidecar_builder import Defect

from fabulexa_forge.derivations.row_state_events import (
    EVENT_CLASS_CREATE,
    EVENT_CLASS_DELETE,
    EVENT_CLASS_UPDATE,
    ROW_STATE_EVENT_COLUMNS,
    build_row_state_events_sql,
    fold_row_column_names,
    resolve_stream_columns,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError

from ._fold_emits import (
    INTERLEAVED,
    NAME,
    STATUS_SCORE,
    fold_type,
    measure_fold_peak,
    record_row,
    slice_only,
    tracked,
    write_fold_emit,
    write_wide_fold_emit,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from _support.sidecar_builder import TypeDecl

    from fabulexa_forge.reader.emit import Emit


def _write_checked_emit(
    dest: Path,
    decl: TypeDecl,
    records: Sequence[Mapping[str, object]],
    history: Sequence[Mapping[str, object]],
    *,
    failing: frozenset[str] = frozenset(),
) -> Path:
    """Write the emit through `write_fold_emit` and assert its conformance.

    A conformant emit (`failing` empty) passes `assert_conformant`; a
    deliberately non-conformant one fails exactly the checks in `failing`.
    """
    write_fold_emit(
        dest,
        decl,
        records,
        history,
        defect=Defect("the rows of `failing`") if failing else None,
    )
    if failing:
        assert failing_checks(dest) == failing
    else:
        assert_conformant(dest)
    return dest


def _run(
    emit_dir: Path,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str] | None = None,
) -> list[tuple[Any, ...]]:
    """Open the emit and materialize the row-state-events SQL.

    change_scope defaults to `properties` (the shipped single-scope
    invocation) when the caller doesn't split scopes.
    """
    with open_emit(emit_dir) as emit:
        sql = build_row_state_events_sql(
            emit.sidecar,
            "trunk",
            kind,
            properties,
            change_scope=properties if change_scope is None else change_scope,
            ordered=True,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        return emit.query(sql, ())


# ---------------------------------------------------------------------------
# Column index helpers
# ---------------------------------------------------------------------------

_REC_ID = ROW_STATE_EVENT_COLUMNS.index("record_id")
_EVT = ROW_STATE_EVENT_COLUMNS.index("event_sim_time")
_CLS = ROW_STATE_EVENT_COLUMNS.index("event_class")
_OP = ROW_STATE_EVENT_COLUMNS.index("op")
_N_PREFIX = len(ROW_STATE_EVENT_COLUMNS)  # 5


# ---------------------------------------------------------------------------
# Create event tests
# ---------------------------------------------------------------------------


class TestCreateEvents:
    """Genesis 'c' events are always emitted."""

    def test_every_record_gets_create_event(self, tmp_path: Path) -> None:
        """Every record emits exactly one 'c' event, whether or not it changes later."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=15,
                    record_index=0,
                    props={"status": "a2", "score": "5"},
                ),
                record_row(
                    "r2",
                    created=20,
                    last_mutation=20,
                    record_index=1,
                    props={"status": "b", "score": "3"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 15, "a2"),
                history_row("item", "r2", "status", 20, "b"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        create_rows = [r for r in rows if r[_OP] == "c"]
        record_ids = {r[_REC_ID] for r in create_rows}
        assert "r1" in record_ids
        assert "r2" in record_ids

    def test_create_event_at_created_sim_time(self, tmp_path: Path) -> None:
        """The 'c' event time equals the record's created_sim_time."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=42,
                    last_mutation=42,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 42, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        creates = [r for r in rows if r[_OP] == "c" and r[_REC_ID] == "r1"]
        assert len(creates) == 1
        assert creates[0][_EVT] == 42

    def test_record_with_no_tracked_props_still_gets_create(
        self, tmp_path: Path
    ) -> None:
        """A record whose only history is a NULL creation seed still gets a 'c' event."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": None, "score": "1"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, None),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        creates = [r for r in rows if r[_OP] == "c"]
        assert len(creates) == 1

    def test_create_after_image_uses_creation_seed_history(
        self, tmp_path: Path
    ) -> None:
        """The 'c' after-image for a type-2 prop uses history at or before created_sim_time."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=20,
                    record_index=0,
                    props={"status": "update_value", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "seed_value"),
                history_row("item", "r1", "status", 20, "update_value"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        creates = [r for r in rows if r[_OP] == "c" and r[_REC_ID] == "r1"]
        assert len(creates) == 1
        # prop__status is at index _N_PREFIX
        assert creates[0][_N_PREFIX] == "seed_value"

    def test_no_separate_update_at_created_sim_time(self, tmp_path: Path) -> None:
        """No 'u' event is spawned at created_sim_time; only 'c' appears there."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=20,
                    record_index=0,
                    props={"status": "update_value", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "seed_value"),
                history_row("item", "r1", "status", 20, "update_value"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        at_creation = [r for r in rows if r[_EVT] == 10 and r[_REC_ID] == "r1"]
        # Only one event at created_sim_time — the 'c'
        assert len(at_creation) == 1
        assert at_creation[0][_OP] == "c"


# ---------------------------------------------------------------------------
# Update event tests
# ---------------------------------------------------------------------------


class TestUpdateEvents:
    """Update events from later history change points."""

    def test_one_update_per_later_history_sim_time(self, tmp_path: Path) -> None:
        """Each distinct history sim_time after creation yields one 'u' event."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=30,
                    record_index=0,
                    props={"status": "c", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 20, "b"),
                history_row("item", "r1", "status", 30, "c"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        updates = [r for r in rows if r[_OP] == "u" and r[_REC_ID] == "r1"]
        assert len(updates) == 2
        times = {r[_EVT] for r in updates}
        assert times == {20, 30}

    def test_type2_prop_as_of_lookback(self, tmp_path: Path) -> None:
        """Type-2 prop value is the most-recent history row at or before event_sim_time."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=20,
                    record_index=0,
                    props={"status": "beta", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "alpha"),
                history_row("item", "r1", "status", 20, "beta"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        update_at_20 = [
            r for r in rows if r[_OP] == "u" and r[_REC_ID] == "r1" and r[_EVT] == 20
        ]
        assert len(update_at_20) == 1
        assert update_at_20[0][_N_PREFIX] == "beta"

    def test_type2_prop_null_before_first_history(self, tmp_path: Path) -> None:
        """Type-2 prop is NULL at the create event when no history row is at or before it."""
        # created_sim_time=5 seeds NULL; first value at 10 => create event has NULL prop__status
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=5,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "first", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 5, None),
                history_row("item", "r1", "status", 10, "first"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        creates = [r for r in rows if r[_OP] == "c" and r[_REC_ID] == "r1"]
        assert len(creates) == 1
        assert creates[0][_N_PREFIX] is None

    def test_type1_prop_constant_across_events(self, tmp_path: Path) -> None:
        """Type-1 (current-value) prop is carried at the record's current value on every event."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=20,
                    record_index=0,
                    props={"status": "b", "score": "42"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 20, "b"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"score"}))
        # score is type-1; find the prop index
        # No tracked props, so prop__score is at _N_PREFIX
        non_delete = [r for r in rows if r[_OP] != "d"]
        for row in non_delete:
            assert row[_N_PREFIX] == "42"

    def test_empty_properties_no_prop_columns(self, tmp_path: Path) -> None:
        """With properties=frozenset(), no prop__ columns are in the output."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        # All rows have exactly the prefix columns
        assert all(len(r) == _N_PREFIX for r in rows)


# ---------------------------------------------------------------------------
# Delete event tests
# ---------------------------------------------------------------------------


class TestDeleteEvents:
    """Deactivated records emit a 'd' event; active records do not."""

    def test_deactivated_record_emits_delete(self, tmp_path: Path) -> None:
        """A deactivated record emits a 'd' event at deactivated_at."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=50,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                    active=False,
                    deactivated_at=50,
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        deletes = [r for r in rows if r[_OP] == "d" and r[_REC_ID] == "r1"]
        assert len(deletes) == 1
        assert deletes[0][_EVT] == 50

    def test_active_record_no_delete(self, tmp_path: Path) -> None:
        """An active record (deactivated_at NULL) emits no 'd' event."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        deletes = [r for r in rows if r[_OP] == "d"]
        assert len(deletes) == 0

    def test_delete_after_image_all_null(self, tmp_path: Path) -> None:
        """The 'd' event's after-image columns are all NULL."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=50,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                    active=False,
                    deactivated_at=50,
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        deletes = [r for r in rows if r[_OP] == "d"]
        assert len(deletes) == 1
        # prop__status at index _N_PREFIX should be NULL
        assert deletes[0][_N_PREFIX] is None

    def test_coincident_update_and_delete_ordering(self, tmp_path: Path) -> None:
        """A 'u' at the same sim_time as 'd' orders before 'd' (event_class 1 < 2)."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=50,
                    record_index=0,
                    props={"status": "b", "score": "5"},
                    active=False,
                    deactivated_at=50,
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 50, "b"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        at_50 = [r for r in rows if r[_EVT] == 50 and r[_REC_ID] == "r1"]
        assert len(at_50) == 2
        # 'u' (event_class=1) before 'd' (event_class=2)
        assert at_50[0][_OP] == "u"
        assert at_50[1][_OP] == "d"


# ---------------------------------------------------------------------------
# Full lifecycle test
# ---------------------------------------------------------------------------


class TestFullLifecycle:
    """A record with c/u/d events across its full life."""

    def test_full_lifecycle_c_u_d(self, tmp_path: Path) -> None:
        """A record with history emits c, u*, d in correct order."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=40,
                    record_index=0,
                    props={"status": "c", "score": "5"},
                    active=False,
                    deactivated_at=40,
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 20, "b"),
                history_row("item", "r1", "status", 30, "c"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        ops = [r[_OP] for r in r1_rows]
        assert ops[0] == "c"
        assert ops[-1] == "d"
        assert ops.count("u") == 2
        assert ops == ["c", "u", "u", "d"]


# ---------------------------------------------------------------------------
# Ordering tests
# ---------------------------------------------------------------------------


class TestOrdering:
    """Output is ordered by (event_sim_time, event_class, record_id)."""

    def test_ordered_by_event_sim_time_then_event_class_then_record_id(
        self, tmp_path: Path
    ) -> None:
        """Rows are in (event_sim_time, event_class, record_id) order."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "1"},
                ),
                record_row(
                    "r2",
                    created=10,
                    last_mutation=10,
                    record_index=1,
                    props={"status": "b", "score": "2"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r2", "status", 10, "b"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        # Both creates at t=10; r1 before r2
        assert rows[0][_REC_ID] == "r1"
        assert rows[1][_REC_ID] == "r2"

    def test_event_class_ordering_constants(self) -> None:
        """EVENT_CLASS_CREATE < EVENT_CLASS_UPDATE < EVENT_CLASS_DELETE."""
        assert EVENT_CLASS_CREATE == 0
        assert EVENT_CLASS_UPDATE == 1
        assert EVENT_CLASS_DELETE == 2


# ---------------------------------------------------------------------------
# Op recode tests
# ---------------------------------------------------------------------------


class TestOpRecode:
    """event_class 0/1/2 recodes to 'c'/'u'/'d' in SQL."""

    def test_op_recode_create(self, tmp_path: Path) -> None:
        """event_class=0 recodes to op='c'."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        creates = [r for r in rows if r[_CLS] == EVENT_CLASS_CREATE]
        assert all(r[_OP] == "c" for r in creates)

    def test_op_recode_update(self, tmp_path: Path) -> None:
        """event_class=1 recodes to op='u'."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=20,
                    record_index=0,
                    props={"status": "b", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 20, "b"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        updates = [r for r in rows if r[_CLS] == EVENT_CLASS_UPDATE]
        assert all(r[_OP] == "u" for r in updates)

    def test_op_recode_delete(self, tmp_path: Path) -> None:
        """event_class=2 recodes to op='d'."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=50,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                    active=False,
                    deactivated_at=50,
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        deletes = [r for r in rows if r[_CLS] == EVENT_CLASS_DELETE]
        assert all(r[_OP] == "d" for r in deletes)


# ---------------------------------------------------------------------------
# presentation_id tests
# ---------------------------------------------------------------------------


class TestPresentationId:
    """presentation_id is appended when the kind carries it; absent otherwise."""

    def test_kind_with_presentation_id_appends_column(self, tmp_path: Path) -> None:
        """A kind carrying presentation_id has it in the output after record_id."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", NAME, presentation_id_type="BIGINT"),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"name": "a"},
                    presentation_id=99,
                ),
            ],
            [
                history_row("item", "r1", "name", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        assert len(rows) > 0
        # presentation_id is at _N_PREFIX for no-prop case
        row = rows[0]
        assert row[_N_PREFIX] == "99"

    def test_kind_without_presentation_id_has_no_column(self, tmp_path: Path) -> None:
        """A kind without presentation_id has no presentation_id column."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        # Only 4 columns (the prefix); no presentation_id
        assert all(len(r) == _N_PREFIX for r in rows)

    def test_presentation_id_cast_to_varchar(self, tmp_path: Path) -> None:
        """BIGINT presentation_id is cast to VARCHAR in the output."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", NAME, presentation_id_type="BIGINT"),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"name": "a"},
                    presentation_id=12345,
                ),
            ],
            [
                history_row("item", "r1", "name", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        row = rows[0]
        assert isinstance(row[_N_PREFIX], str)
        assert row[_N_PREFIX] == "12345"

    def test_presentation_id_null_on_delete(self, tmp_path: Path) -> None:
        """presentation_id is NULL on a 'd' event."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", NAME, presentation_id_type="BIGINT"),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=50,
                    record_index=0,
                    props={"name": "a"},
                    active=False,
                    deactivated_at=50,
                    presentation_id=99,
                ),
            ],
            [
                history_row("item", "r1", "name", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset())
        deletes = [r for r in rows if r[_OP] == "d"]
        assert len(deletes) == 1
        assert deletes[0][_N_PREFIX] is None


# ---------------------------------------------------------------------------
# Combined delete-nulling: presentation_id + tracked + current props on one row
# ---------------------------------------------------------------------------


class TestCombinedDeleteNulling:
    """A 'd' row NULLs presentation_id, tracked props, and current props together."""

    def test_delete_nulls_pid_tracked_and_current_props_simultaneously(
        self, tmp_path: Path
    ) -> None:
        """One deactivated record with a surrogate plus tracked (alpha, gamma)
        and current (beta) props: the single 'd' row NULLs all four after-image
        columns at once, while the 'c'/'u' rows carry them all populated."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("widget", INTERLEAVED, presentation_id_type="BIGINT"),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=30,
                    record_index=0,
                    props={"alpha": "a2", "beta": "b0", "gamma": "g1"},
                    active=False,
                    deactivated_at=50,
                    presentation_id=77,
                ),
            ],
            [
                history_row("widget", "r1", "alpha", 10, "a1"),
                history_row("widget", "r1", "alpha", 30, "a2"),
                history_row("widget", "r1", "gamma", 10, "g1"),
            ],
        )
        rows = _run(emit_dir, "widget", frozenset({"alpha", "beta", "gamma"}))

        # After-image layout: prefix + presentation_id, prop__alpha,
        # prop__beta, prop__gamma (sidecar declaration order)
        pid_idx, alpha_idx, beta_idx, gamma_idx = range(_N_PREFIX, _N_PREFIX + 4)
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert [r[_OP] for r in r1_rows] == ["c", "u", "d"]
        create, update, delete = r1_rows

        # 'c' at 10: all after-image columns populated
        assert create[_EVT] == 10
        assert (create[pid_idx], create[alpha_idx], create[beta_idx]) == (
            "77",
            "a1",
            "b0",
        )
        assert create[gamma_idx] == "g1"

        # 'u' at 30: still all populated, alpha advanced
        assert update[_EVT] == 30
        assert (update[pid_idx], update[alpha_idx], update[beta_idx]) == (
            "77",
            "a2",
            "b0",
        )
        assert update[gamma_idx] == "g1"

        # 'd' at 50: presentation_id, tracked props, and current prop all NULL
        # on the SAME row — record_id remains
        assert delete[_EVT] == 50
        assert delete[_REC_ID] == "r1"
        assert delete[pid_idx] is None
        assert delete[alpha_idx] is None
        assert delete[beta_idx] is None
        assert delete[gamma_idx] is None


# ---------------------------------------------------------------------------
# Column list tests
# ---------------------------------------------------------------------------


class TestColumnList:
    """Output column list matches spec."""

    def test_prefix_columns_are_canonical(self, tmp_path: Path) -> None:
        """ROW_STATE_EVENT_COLUMNS matches the fixed canonical prefix."""
        assert ROW_STATE_EVENT_COLUMNS == (
            "record_id",
            "event_sim_time",
            "event_class",
            "op",
            "tie_ordinal",
        )

    def test_prop_columns_in_sidecar_order(self, tmp_path: Path) -> None:
        """prop__ columns follow sidecar column-declaration order."""
        # STATUS_SCORE declares prop__status before prop__score
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        # Both props selected; status is tracked, score is not
        rows = _run(emit_dir, "item", frozenset({"status", "score"}))
        # Row has: prefix + prop__status + prop__score
        assert len(rows[0]) == _N_PREFIX + 2

    def test_history_tracked_false_treated_as_type1(self, tmp_path: Path) -> None:
        """A prop with history_tracked=False is treated as current-value (type-1)."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "99"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"score"}))
        non_delete = [r for r in rows if r[_OP] != "d"]
        # score is type-1 (history_tracked=False), value is "99"
        for row in non_delete:
            assert row[_N_PREFIX] == "99"


# ---------------------------------------------------------------------------
# Error tests
# ---------------------------------------------------------------------------


class TestErrors:
    """Errors for unknown kind and unknown property."""

    def test_unknown_kind_raises_table_not_found_error(self, tmp_path: Path) -> None:
        """records__<kind> not in sidecar raises TableNotFoundError."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(TableNotFoundError):
                build_row_state_events_sql(
                    emit.sidecar,
                    "trunk",
                    "nonexistent_kind",
                    frozenset(),
                    change_scope=frozenset(),
                    ordered=True,
                    with_row_ordinal=False,
                    record_identity=(),
                    reconcile=None,
                    selection=None,
                    kept_keys={},
                )

    def test_unknown_property_raises_export_error(self, tmp_path: Path) -> None:
        """A selected property missing from the kind raises ExportError."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="has no prop__bogus column"):
                build_row_state_events_sql(
                    emit.sidecar,
                    "trunk",
                    "item",
                    frozenset({"bogus"}),
                    change_scope=frozenset({"bogus"}),
                    ordered=True,
                    with_row_ordinal=False,
                    record_identity=(),
                    reconcile=None,
                    selection=None,
                    kept_keys={},
                )


# ---------------------------------------------------------------------------
# resolve_stream_columns tests
# ---------------------------------------------------------------------------


class TestResolveStreamColumns:
    """resolve_stream_columns returns sidecar-ordered after-image column names."""

    def test_no_surrogate_empty_properties_returns_record_id_only(
        self, tmp_path: Path
    ) -> None:
        """No surrogate + empty properties => ['record_id']."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        with open_emit(emit_dir) as emit:
            result = resolve_stream_columns(emit.sidecar, "item", frozenset(), ())
        assert result == ["record_id"]

    def test_with_surrogate_inserts_presentation_id_second(
        self, tmp_path: Path
    ) -> None:
        """presentation_id is second when the kind carries a surrogate."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", NAME, presentation_id_type="BIGINT"),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"name": "a"},
                    presentation_id=99,
                ),
            ],
            [
                history_row("item", "r1", "name", 10, "a"),
            ],
        )
        with open_emit(emit_dir) as emit:
            result = resolve_stream_columns(emit.sidecar, "item", frozenset(), ())
        assert result[0] == "record_id"
        assert result[1] == "presentation_id"

    def test_props_in_sidecar_declaration_order_not_tracked_then_current(
        self, tmp_path: Path
    ) -> None:
        """Props appear in sidecar order: alpha(tracked), beta(current), gamma(tracked)."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("widget", INTERLEAVED),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"alpha": "a1", "beta": "b1", "gamma": "g1"},
                ),
            ],
            [
                history_row("widget", "r1", "alpha", 10, "a1"),
                history_row("widget", "r1", "gamma", 10, "g1"),
            ],
        )
        with open_emit(emit_dir) as emit:
            result = resolve_stream_columns(
                emit.sidecar,
                "widget",
                frozenset({"alpha", "beta", "gamma"}),
                (),
            )
        assert result == [
            "record_id",
            "prop__alpha",
            "prop__beta",
            "prop__gamma",
        ]

    def test_unknown_kind_raises_table_not_found_error(self, tmp_path: Path) -> None:
        """resolve_stream_columns raises TableNotFoundError for unknown kind."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(TableNotFoundError):
                resolve_stream_columns(emit.sidecar, "ghost", frozenset(), ())

    def test_unknown_property_raises_export_error(self, tmp_path: Path) -> None:
        """resolve_stream_columns raises ExportError for unknown property."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="has no prop__bogus column"):
                resolve_stream_columns(emit.sidecar, "item", frozenset({"bogus"}), ())


# ---------------------------------------------------------------------------
# Interleaved-prop after-image order test (latent-bug fix)
# ---------------------------------------------------------------------------


class TestInterleavedPropAfterImageOrder:
    """build_row_state_events_sql emits after-image cols in resolve_stream_columns order."""

    def test_after_image_key_order_matches_resolve_stream_columns(
        self, tmp_path: Path
    ) -> None:
        """c/u after-image dict key order equals resolve_stream_columns(...) order."""
        # Interleaved: alpha(tracked), beta(current), gamma(tracked)
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("widget", INTERLEAVED),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"alpha": "a1", "beta": "b1", "gamma": "g1"},
                ),
            ],
            [
                history_row("widget", "r1", "alpha", 10, "a1"),
                history_row("widget", "r1", "gamma", 10, "g1"),
            ],
        )
        with open_emit(emit_dir) as emit:
            expected_order = resolve_stream_columns(
                emit.sidecar,
                "widget",
                frozenset({"alpha", "beta", "gamma"}),
                (),
            )
            sql = build_row_state_events_sql(
                emit.sidecar,
                "trunk",
                "widget",
                frozenset({"alpha", "beta", "gamma"}),
                change_scope=frozenset({"alpha", "beta", "gamma"}),
                ordered=True,
                with_row_ordinal=False,
                record_identity=(),
                reconcile=None,
                selection=None,
                kept_keys={},
            )
            rows = emit.query(sql, ())

        # Find the create event
        creates = [r for r in rows if r[_OP] == "c"]
        assert len(creates) == 1
        row = creates[0]

        # Build after-image dict from fold row (col_names = ROW_STATE_EVENT_COLUMNS + expected_order[1:])
        col_names = list(ROW_STATE_EVENT_COLUMNS) + expected_order[1:]
        after: dict[str, object] = {"record_id": row[_REC_ID]}
        for i in range(_N_PREFIX, len(col_names)):
            after[col_names[i]] = row[i]

        # Key order must match resolve_stream_columns order
        assert list(after.keys()) == expected_order


# ---------------------------------------------------------------------------
# Deep single-record history (quadratic-blowup regression)
# ---------------------------------------------------------------------------


class TestDeepSingleRecordHistory:
    """A single record with deep concentrated history reconstructs linearly.

    Regression for the correlated-as-of quadratic: one record concentrating many
    history rows for a tracked property formerly drove an O(events x history) scan
    per record (one resource changing ~9.7k times OOM'd at ~13 GB). The ASOF-join
    reconstruction is a single linear pass; this asserts the deep case still yields
    the correct as-of after-images.
    """

    def test_deep_history_after_images_are_correct(self, tmp_path: Path) -> None:
        """N changes on one record give N-1 updates with the right as-of value each."""
        n = 1000
        # Record created at sim_time 1; one history row per sim_time 1..n, value=str(t).
        history_rows = [
            history_row("item", "r1", "status", t, str(t)) for t in range(1, n + 1)
        ]
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=1,
                    last_mutation=n,
                    record_index=0,
                    props={"status": str(n), "score": "5"},
                )
            ],
            history_rows,
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]

        # One 'c' at t=1 plus one 'u' per later distinct history sim_time (2..n).
        creates = [r for r in r1_rows if r[_OP] == "c"]
        updates = [r for r in r1_rows if r[_OP] == "u"]
        assert len(creates) == 1
        assert len(updates) == n - 1

        # Every event's after-image is the value at its own sim_time (exact ASOF hit).
        for r in r1_rows:
            assert r[_N_PREFIX] == str(r[_EVT])

    def test_deep_history_asof_lookback_between_changes(self, tmp_path: Path) -> None:
        """An event between history points reads the most-recent prior value."""
        # History at even sim_times only; a delete at an odd time looks back one step.
        history_rows = [
            history_row("item", "r1", "status", t, str(t)) for t in range(2, 21, 2)
        ]
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            # Deactivated at t=21 (odd) — no history row there; as-of is value at 20.
            [
                record_row(
                    "r1",
                    created=2,
                    last_mutation=20,
                    record_index=0,
                    props={"status": "20", "score": "5"},
                    active=False,
                    deactivated_at=21,
                )
            ],
            history_rows,
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        deletes = [r for r in rows if r[_OP] == "d" and r[_REC_ID] == "r1"]
        assert len(deletes) == 1
        # 'd' after-image is NULL by contract regardless of lookback.
        assert deletes[0][_N_PREFIX] is None
        # The last 'u' at t=20 carries "20"; the one at t=18 carries "18".
        at_20 = [r for r in rows if r[_OP] == "u" and r[_EVT] == 20]
        at_18 = [r for r in rows if r[_OP] == "u" and r[_EVT] == 18]
        assert at_20[0][_N_PREFIX] == "20"
        assert at_18[0][_N_PREFIX] == "18"


# ---------------------------------------------------------------------------
# Two-scope contract: change_scope drives event membership, properties drives
# the after-image projection — independently.
# ---------------------------------------------------------------------------


class TestChangeScopeSplit:
    """change_scope (event membership) and properties (after-image) split."""

    def test_change_scope_equals_properties_is_byte_identical(
        self, tmp_path: Path
    ) -> None:
        """Equal scopes reproduce the shipped single-scope SQL and rows exactly."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=30,
                    record_index=0,
                    props={"status": "c", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 20, "b"),
                history_row("item", "r1", "status", 30, "c"),
            ],
        )
        properties = frozenset({"status"})
        with open_emit(emit_dir) as emit:
            single_scope_sql = build_row_state_events_sql(
                emit.sidecar,
                "trunk",
                "item",
                properties,
                change_scope=properties,
                ordered=True,
                with_row_ordinal=False,
                record_identity=(),
                reconcile=None,
                selection=None,
                kept_keys={},
            )
            split_call_sql = build_row_state_events_sql(
                emit.sidecar,
                "trunk",
                "item",
                properties,
                change_scope=frozenset({"status"}),
                ordered=True,
                with_row_ordinal=False,
                record_identity=(),
                reconcile=None,
                selection=None,
                kept_keys={},
            )
        assert single_scope_sql == split_call_sql
        assert _run(emit_dir, "item", properties) == _run(
            emit_dir, "item", properties, change_scope=frozenset({"status"})
        )

    def test_wider_change_scope_fires_u_at_untracked_after_image_columns(
        self, tmp_path: Path
    ) -> None:
        """A tracked column outside `properties` still drives 'u' membership; its
        value never appears — the after-image carries only `properties`."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("widget", INTERLEAVED),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=30,
                    record_index=0,
                    props={"alpha": "a2", "beta": "b0", "gamma": "g1"},
                ),
            ],
            [
                history_row("widget", "r1", "alpha", 10, None),
                history_row("widget", "r1", "alpha", 20, "a2"),
                history_row("widget", "r1", "gamma", 10, None),
                history_row("widget", "r1", "gamma", 30, "g1"),
            ],
        )
        rows = _run(
            emit_dir,
            "widget",
            properties=frozenset({"beta"}),
            change_scope=frozenset({"alpha", "beta", "gamma"}),
        )
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert [r[_EVT] for r in r1_rows] == [10, 20, 30]
        assert [r[_OP] for r in r1_rows] == ["c", "u", "u"]
        # Only prop__beta is carried (properties = {"beta"}); no alpha/gamma columns.
        assert all(len(r) == _N_PREFIX + 1 for r in r1_rows)
        assert all(r[_N_PREFIX] == "b0" for r in r1_rows)

    def test_empty_properties_with_nonempty_change_scope_identity_only(
        self, tmp_path: Path
    ) -> None:
        """properties=frozenset() yields the full c/u/d event set from change_scope,
        with an identity-only after-image (no prop__ columns)."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=30,
                    record_index=0,
                    props={"status": "b", "score": "5"},
                    active=False,
                    deactivated_at=30,
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 20, "b"),
            ],
        )
        rows = _run(
            emit_dir,
            "item",
            properties=frozenset(),
            change_scope=frozenset({"status"}),
        )
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert [r[_OP] for r in r1_rows] == ["c", "u", "d"]
        assert all(len(r) == _N_PREFIX for r in r1_rows)

    def test_current_value_name_in_change_scope_contributes_no_updates(
        self, tmp_path: Path
    ) -> None:
        """A current-value (non-tracked) name in change_scope has no history rows
        and so drives no 'u' events."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        rows = _run(
            emit_dir,
            "item",
            properties=frozenset(),
            change_scope=frozenset({"score"}),
        )
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert [r[_OP] for r in r1_rows] == ["c"]

    def test_disjoint_scopes_event_set_follows_change_scope_payload_follows_properties(
        self, tmp_path: Path
    ) -> None:
        """change_scope and properties disjoint: 'u' events follow change_scope's
        tracked changes; the after-image carries only properties' (constant)
        current-value column."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=30,
                    record_index=0,
                    props={"status": "b", "score": "42"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
                history_row("item", "r1", "status", 20, "a2"),
                history_row("item", "r1", "status", 30, "b"),
            ],
        )
        rows = _run(
            emit_dir,
            "item",
            properties=frozenset({"score"}),
            change_scope=frozenset({"status"}),
        )
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert [r[_EVT] for r in r1_rows] == [10, 20, 30]
        assert [r[_OP] for r in r1_rows] == ["c", "u", "u"]
        assert all(r[_N_PREFIX] == "42" for r in r1_rows)

    def test_bad_change_scope_name_raises_export_error(self, tmp_path: Path) -> None:
        """A change_scope name with no prop__<name> column raises ExportError
        naming the column."""
        emit_dir = _write_checked_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=10,
                    last_mutation=10,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 10, "a"),
            ],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="has no prop__bogus column"):
                build_row_state_events_sql(
                    emit.sidecar,
                    "trunk",
                    "item",
                    frozenset(),
                    change_scope=frozenset({"bogus"}),
                    ordered=True,
                    with_row_ordinal=False,
                    record_identity=(),
                    reconcile=None,
                    selection=None,
                    kept_keys={},
                )


# ---------------------------------------------------------------------------
# Window-pass equivalence (contract point-in-time oracle)
# ---------------------------------------------------------------------------

_ORACLE_KIND = "gadget"
_ORACLE_TRACKED = ("alpha", "gamma", "delta")
_ORACLE_PROPS = (
    tracked("alpha"),
    slice_only("beta"),
    tracked("gamma"),
    tracked("delta"),
)


def _write_oracle_emit(dest: Path) -> Path:
    """~20 records with colliding seeded-random change instants across properties.

    Some series seed a genesis NULL; every fourth record deactivates after its
    last change, and r03 deactivates at the instant of its last change (an
    update and a deactivation sharing an instant). `record_index` follows the
    creation order.
    """
    rng = random.Random(20261203)
    records: list[dict[str, object]] = []
    history: list[dict[str, object]] = []
    for index in range(20):
        record_id = f"r{index:02d}"
        created = rng.randint(0, 5)
        props: dict[str, object] = {"beta": f"b{index}"}
        last_mutation = created
        for prop in _ORACLE_TRACKED:
            value: str | None = None if rng.random() < 0.3 else f"{prop}0"
            history.append(history_row(_ORACLE_KIND, record_id, prop, created, value))
            instants = sorted(
                rng.sample(range(created + 1, created + 15), rng.randint(0, 4))
            )
            for change, instant in enumerate(instants, start=1):
                value = f"{prop}{change}"
                history.append(
                    history_row(_ORACLE_KIND, record_id, prop, instant, value)
                )
                last_mutation = max(last_mutation, instant)
            props[prop] = value
        deactivated_at: int | None = None
        if index == 3:
            deactivated_at = last_mutation
        elif index % 4 == 0:
            deactivated_at = last_mutation + rng.randint(1, 3)
        records.append(
            record_row(
                record_id,
                created=created,
                last_mutation=max(last_mutation, deactivated_at or 0),
                record_index=index,
                props=props,
                active=deactivated_at is None,
                deactivated_at=deactivated_at,
                presentation_id=1000 + index,
            )
        )
    for place, row in enumerate(sorted(records, key=itemgetter("created_sim_time"))):
        row["record_index"] = place
    return _write_checked_emit(
        dest,
        fold_type(_ORACLE_KIND, _ORACLE_PROPS, presentation_id_type="BIGINT"),
        records,
        history,
    )


def _oracle_value(emit: Emit, record_id: str, prop: str, at: int) -> str | None:
    """The contract's point-in-time lookup: the latest history value at or before."""
    rows = emit.query(
        'SELECT CAST("value" AS VARCHAR) FROM "history"'
        ' WHERE "fork_path" = \'trunk\' AND "kind" = ? AND "record_id" = ?'
        ' AND "property" = ? AND "sim_time" <= ?'
        ' ORDER BY "sim_time" DESC LIMIT 1',
        (_ORACLE_KIND, record_id, prop, at),
    )
    return rows[0][0] if rows else None


def _expected_event_keys(
    emit: Emit, change_tracked: frozenset[str]
) -> list[tuple[int, int, str]]:
    """(event_sim_time, event_class, record_id) per expected event, fold-ordered."""
    keys: set[tuple[int, int, str]] = set()
    spine = emit.query(
        'SELECT "record_id", "created_sim_time", "deactivated_at"'
        f' FROM "records__{_ORACLE_KIND}"',
        (),
    )
    for record_id, created, deactivated_at in spine:
        keys.add((created, EVENT_CLASS_CREATE, record_id))
        if deactivated_at is not None:
            keys.add((deactivated_at, EVENT_CLASS_DELETE, record_id))
    for record_id, sim_time, prop in emit.query(
        'SELECT "h"."record_id", "h"."sim_time", "h"."property" FROM "history" AS "h"'
        f' JOIN "records__{_ORACLE_KIND}" AS "r" USING ("record_id")'
        ' WHERE "h"."sim_time" > "r"."created_sim_time"',
        (),
    ):
        if prop in change_tracked:
            keys.add((sim_time, EVENT_CLASS_UPDATE, record_id))
    return sorted(keys)


class TestWindowPassEquivalence:
    """The fold's tracked after-images equal the contract's point-in-time lookup."""

    @pytest.mark.parametrize(
        ("properties", "change_scope"),
        [
            pytest.param(
                frozenset({"alpha", "beta", "gamma", "delta"}),
                frozenset({"alpha", "beta", "gamma", "delta"}),
                id="scope-equal",
            ),
            pytest.param(
                frozenset({"alpha", "beta"}),
                frozenset({"alpha", "beta", "gamma", "delta"}),
                id="scope-wider",
            ),
            pytest.param(
                frozenset({"alpha", "beta"}),
                frozenset({"gamma", "delta"}),
                id="scope-disjoint",
            ),
        ],
    )
    def test_after_images_match_point_in_time_oracle(
        self,
        tmp_path: Path,
        properties: frozenset[str],
        change_scope: frozenset[str],
    ) -> None:
        """Every row's every tracked after-image column equals the oracle; NULL
        on 'd' rows; row count and order follow the fold's ORDER BY."""
        emit_dir = _write_oracle_emit(tmp_path)
        rows = _run(emit_dir, _ORACLE_KIND, properties, change_scope)
        with open_emit(emit_dir) as emit:
            columns = fold_row_column_names(emit.sidecar, _ORACLE_KIND, properties, ())
            expected_keys = _expected_event_keys(
                emit, change_scope & frozenset(_ORACLE_TRACKED)
            )
            assert [(r[_EVT], r[_CLS], r[_REC_ID]) for r in rows] == expected_keys
            mismatches = [
                (row[_REC_ID], row[_EVT], prop, row[columns.index(f"prop__{prop}")])
                for row in rows
                for prop in sorted(properties & frozenset(_ORACLE_TRACKED))
                if row[columns.index(f"prop__{prop}")]
                != (
                    None
                    if row[_OP] == "d"
                    else _oracle_value(emit, row[_REC_ID], prop, row[_EVT])
                )
            ]
        assert mismatches == []


# ---------------------------------------------------------------------------
# Same-instant ties and NULL carry (non-conformant emits)
# ---------------------------------------------------------------------------


def _alpha_after_images(
    dest: Path,
    alpha_history: list[tuple[int, str | None]],
    *,
    failing: frozenset[str] = frozenset(),
) -> list[tuple[int, str | None]]:
    """(event_sim_time, prop__alpha) per r1 row of an INTERLEAVED emit.

    alpha's series is `alpha_history` written in the given order, and its
    records cell is the last value written; gamma changes at 6 (g0 at 0, g1 at
    6), so a 'u' lands at 6 whatever alpha does. The emit fails exactly the
    checks in `failing` (none: it conforms).
    """
    dest.mkdir(exist_ok=True)
    emit_dir = _write_checked_emit(
        dest,
        fold_type("widget", INTERLEAVED),
        [
            record_row(
                "r1",
                created=0,
                last_mutation=max(t for t, _ in alpha_history + [(6, None)]),
                record_index=0,
                props={"alpha": alpha_history[-1][1], "beta": "b0", "gamma": "g1"},
            ),
        ],
        [
            *(history_row("widget", "r1", "alpha", t, v) for t, v in alpha_history),
            history_row("widget", "r1", "gamma", 0, "g0"),
            history_row("widget", "r1", "gamma", 6, "g1"),
        ],
        failing=failing,
    )
    rows = _run(emit_dir, "widget", frozenset({"alpha", "gamma"}))
    with open_emit(emit_dir) as emit:
        alpha = fold_row_column_names(
            emit.sidecar, "widget", frozenset({"alpha", "gamma"}), ()
        ).index("prop__alpha")
    return [(r[_EVT], r[alpha]) for r in rows if r[_REC_ID] == "r1"]


class TestSameInstantTies:
    """Two history rows for one record, property and instant: two sub-events.

    The design doc's § Mechanism 2: a series' tied rows play as sub-events in
    the tie order (NULLs first, then values descending as VARCHAR), so the
    last carries the as-of winner (the least non-NULL value, NULL only when
    every tied row is NULL), whatever the write order. A tied series's records
    cell is the value written last; where that differs from the value C6's
    own tie-break reads as the series' latest, the emit breaks C6's
    round-trip beside the tie's C22, which each tie test pins per write order.
    """

    def test_tie_plays_in_tie_order_independent_of_write_order(
        self, tmp_path: Path
    ) -> None:
        """`b` and `a` at 5, written in both orders, read `b` then `a` at 5
        (§ Mechanism 2: values descending, the least last), `a` at 6."""
        for order, failing in (
            (("b", "a"), frozenset({"C6", "C22"})),
            (("a", "b"), frozenset({"C22"})),
        ):
            images = _alpha_after_images(
                tmp_path / "".join(order),
                [(0, "seed"), (5, order[0]), (5, order[1])],
                failing=failing,
            )
            assert images == [(0, "seed"), (5, "b"), (5, "a"), (6, "a")], order

    def test_null_plays_before_the_value(self, tmp_path: Path) -> None:
        """NULL and `x` at 5, written in both orders, read NULL then `x` at 5
        (§ Mechanism 2: NULLs first, the winner last), `x` at 6."""
        for name, tied, failing in (
            ("null-first", (None, "x"), frozenset({"C22"})),
            ("x-first", ("x", None), frozenset({"C6", "C22"})),
        ):
            images = _alpha_after_images(
                tmp_path / name,
                [(0, "seed"), (5, tied[0]), (5, tied[1])],
                failing=failing,
            )
            assert images == [(0, "seed"), (5, None), (5, "x"), (6, "x")], name

    def test_all_null_tie_reads_null_twice(self, tmp_path: Path) -> None:
        """Two NULLs at 5 are two sub-events reading NULL (§ Mechanism 2:
        byte-identical rows are interchangeable, each its own sub-event)."""
        images = _alpha_after_images(
            tmp_path,
            [(0, "seed"), (5, None), (5, None)],
            failing=frozenset({"C22"}),
        )
        assert images == [(0, "seed"), (5, None), (5, None), (6, None)]


class TestNullCarry:
    """A NULL history value carries as NULL, as the point-in-time lookup reads it."""

    def test_mid_series_null_reads_null_until_next_change(self, tmp_path: Path) -> None:
        """`x` at 0, NULL at 5, `y` at 7 read x, NULL, NULL, y at 0, 5, 6, 7."""
        images = _alpha_after_images(tmp_path, [(0, "x"), (5, None), (7, "y")])
        assert images == [(0, "x"), (5, None), (6, None), (7, "y")]


# ---------------------------------------------------------------------------
# Peak memory vs after-image width
# ---------------------------------------------------------------------------

_WIDE_KIND = "host"


@pytest.fixture(scope="module")
def wide_emit(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, frozenset[str]]:
    """12 records, 22 tracked properties, 10 changes each (2,904 history rows)."""
    dest = tmp_path_factory.mktemp("wide_fold_emit")
    names = write_wide_fold_emit(
        dest,
        kind=_WIDE_KIND,
        records=12,
        tracked_count=22,
        changes_per_property=10,
        seed=22,
    )
    return dest, names


class TestFoldMemory:
    """The fold's peak memory does not scale with the after-image width."""

    def test_peak_buffer_memory_bounded_across_after_image_width(
        self, wide_emit: tuple[Path, frozenset[str]], tmp_path: Path
    ) -> None:
        """At a fixed event set (change scope = all 22), 22 after-image columns
        peak at most 3x two columns."""
        emit_dir, names = wide_emit
        narrow_peak, narrow_rows = measure_fold_peak(
            emit_dir,
            tmp_path / "narrow.json",
            kind=_WIDE_KIND,
            properties=frozenset({"p00", "p01"}),
            change_scope=names,
            with_row_ordinal=False,
        )
        wide_peak, wide_rows = measure_fold_peak(
            emit_dir,
            tmp_path / "wide.json",
            kind=_WIDE_KIND,
            properties=names,
            change_scope=names,
            with_row_ordinal=False,
        )
        assert len(wide_rows) == len(narrow_rows)
        assert wide_peak <= 3 * narrow_peak, (
            f"peak at 22 columns {wide_peak} B > 3 x peak at 2 columns {narrow_peak} B"
        )

"""Tests for derivations.state_at.build_state_at_end_sql.

Materialized through the reader against minimal emits built by `_fold_emits`
(one declared type, written through `write_emit` only).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from _support.emit_rows import history_row
from _support.sidecar_builder import Defect
from _support.spanning import write_spanning, write_spanning_presentation

from fabulexa_forge.derivations.state_at import (
    STATE_AT_COLUMNS,
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError

from ._fold_emits import (
    NAME,
    STATUS_SCORE,
    creation_seeds,
    fold_type,
    record_row,
    write_fold_emit,
)

if TYPE_CHECKING:
    import duckdb

pytestmark = pytest.mark.conformant_emits

_REC_ID = STATE_AT_COLUMNS.index("record_id")
_ACTIVE = STATE_AT_COLUMNS.index("active")
_DEACT = STATE_AT_COLUMNS.index("deactivated_at")
_N_PREFIX = len(STATE_AT_COLUMNS)  # 4

#: An horizon strictly beyond every history and lifecycle instant these fixtures use.
_BEYOND_EVERYTHING = 10_000_000


def _run_end(
    emit_dir: Path,
    kind: str,
    properties: frozenset[str],
) -> list[tuple[Any, ...]]:
    """Open the emit and materialize the end-of-tape state SQL."""
    with open_emit(emit_dir) as emit:
        sql = build_state_at_end_sql(
            emit.sidecar,
            "trunk",
            kind,
            properties,
            record_identity=(),
            index_cells=False,
        )
        return emit.query(sql, ())


def _run_at(
    emit_dir: Path,
    kind: str,
    properties: frozenset[str],
    horizon_ns: int,
) -> list[tuple[Any, ...]]:
    """Open the emit and materialize the horizoned state-at SQL."""
    with open_emit(emit_dir) as emit:
        sql = build_state_at_sql(
            emit.sidecar,
            "trunk",
            kind,
            properties,
            horizon_ns,
            ordered=True,
            record_identity=(),
        )
        return emit.query(sql, ())


# ---------------------------------------------------------------------------
# Equivalence contract
# ---------------------------------------------------------------------------


class TestEquivalence:
    """Equal to build_state_at_sql at a horizon beyond every instant."""

    def test_equals_horizoned_builder_beyond_everything(self, tmp_path: Path) -> None:
        """End-of-tape state matches the horizoned state at a far-future horizon."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=40,
                    record_index=0,
                    props={"status": "c", "score": "5"},
                ),
                record_row(
                    "r2",
                    created=10,
                    last_mutation=30,
                    record_index=1,
                    props={"status": "z", "score": "9"},
                    active=False,
                    deactivated_at=30,
                ),
            ],
            [
                history_row("item", "r1", "status", 0, "a"),
                history_row("item", "r1", "status", 20, "b"),
                history_row("item", "r1", "status", 40, "c"),
                *creation_seeds("item", [("r2", 10)], {"status": "z"}),
            ],
        )
        end_rows = _run_end(emit_dir, "item", frozenset({"status", "score"}))
        at_rows = _run_at(
            emit_dir, "item", frozenset({"status", "score"}), _BEYOND_EVERYTHING
        )
        assert end_rows == at_rows


# ---------------------------------------------------------------------------
# Deactivated-after-last-history-event case
# ---------------------------------------------------------------------------


class TestSpineVerbatim:
    """active / deactivated_at come from the spine, not a history-derived bound."""

    def test_deactivated_after_last_history_event_is_inactive(
        self, tmp_path: Path
    ) -> None:
        """A record deactivated after its last history event is inactive at end."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=100,
                    record_index=0,
                    props={"status": "b", "score": "5"},
                    active=False,
                    deactivated_at=100,
                ),
            ],
            [
                history_row("item", "r1", "status", 0, "a"),
                history_row("item", "r1", "status", 20, "b"),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset())
        assert rows[0][_ACTIVE] is False
        assert rows[0][_DEACT] == 100

        # A history-only horizon (the last history instant) would get this wrong:
        # the record still reads active there, since deactivation is after it.
        wrong_rows = _run_at(emit_dir, "item", frozenset(), horizon_ns=21)
        assert wrong_rows[0][_ACTIVE] is True
        assert wrong_rows[0][_DEACT] is None

    def test_active_record_no_deactivated_at(self, tmp_path: Path) -> None:
        """An active record (deactivated_at NULL) reads active end-of-tape."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "a"}),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset())
        assert rows[0][_ACTIVE] is True
        assert rows[0][_DEACT] is None


# ---------------------------------------------------------------------------
# No horizon predicate: every record, regardless of created_sim_time
# ---------------------------------------------------------------------------


class TestNoHorizonPredicate:
    """No created-time filter: every record of the kind appears."""

    def test_every_record_present_regardless_of_created_time(
        self, tmp_path: Path
    ) -> None:
        """Records created at any sim_time all appear (no membership filter)."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
                record_row(
                    "r2",
                    created=1_000_000,
                    last_mutation=1_000_000,
                    record_index=1,
                    props={"status": "b", "score": "6"},
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "a"}),
                *creation_seeds("item", [("r2", 1_000_000)], {"status": "b"}),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset())
        assert sorted(r[_REC_ID] for r in rows) == ["r1", "r2"]


# ---------------------------------------------------------------------------
# Property reconstruction
# ---------------------------------------------------------------------------


class TestPropertyReconstruction:
    """Tracked / untracked property values at the tape's end."""

    @pytest.mark.nonconformant_emit(
        checks=frozenset({"C6"}),
        reason="the records cell diverges from the latest history value so the "
        "test separates a history-reading fold from a records-cell reader",
    )
    def test_tracked_prop_latest_recorded_value(self, tmp_path: Path) -> None:
        """Tracked prop carries the row's own records cell (`c`), not the
        latest history value (`gamma`): at the tape's end the cells are
        authoritative (design doc
        `docs/architecture/pending/defects-visible-in-every-mode.md`
        § Mechanism 3, Snapshots). The latest-of-several-rows as-of read stays
        pinned at a horizon by `test_state_at.py`'s
        `TestPropertyReconstruction::test_tracked_prop_most_recent_value_before_horizon`."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=30,
                    record_index=0,
                    props={"status": "c", "score": "5"},
                ),
            ],
            [
                history_row("item", "r1", "status", 0, "alpha"),
                history_row("item", "r1", "status", 10, "beta"),
                history_row("item", "r1", "status", 30, "gamma"),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset({"status"}))
        assert rows[0][_N_PREFIX] == "c"

    def test_untracked_prop_current_records_value(self, tmp_path: Path) -> None:
        """Untracked (current-value) prop is the record's current value."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=30,
                    record_index=0,
                    props={"status": "c", "score": "99"},
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "c"}),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset({"score"}))
        assert rows[0][_N_PREFIX] == "99"


# ---------------------------------------------------------------------------
# Columns and ordering — exactly as the horizoned builder
# ---------------------------------------------------------------------------


class TestColumnsAndOrdering:
    """Columns + ORDER BY match the horizoned builder exactly."""

    def test_presentation_id_appended_when_carried(self, tmp_path: Path) -> None:
        """presentation_id follows STATE_AT_COLUMNS when the kind carries it."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", NAME, presentation_id_type="BIGINT"),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"name": "a"},
                    presentation_id=99,
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"name": "a"}),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset())
        assert len(rows[0]) == _N_PREFIX + 1
        assert rows[0][_N_PREFIX] == "99"

    def test_ordered_by_created_sim_time_then_record_id(self, tmp_path: Path) -> None:
        """Rows are in (created_sim_time, record_id) order."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r2",
                    created=5,
                    last_mutation=5,
                    record_index=0,
                    props={"status": "b", "score": "2"},
                ),
                record_row(
                    "r1",
                    created=5,
                    last_mutation=5,
                    record_index=1,
                    props={"status": "a", "score": "1"},
                ),
                record_row(
                    "r0",
                    created=0,
                    last_mutation=0,
                    record_index=2,
                    props={"status": "z", "score": "0"},
                ),
            ],
            [
                *creation_seeds("item", [("r2", 5)], {"status": "b"}),
                *creation_seeds("item", [("r1", 5)], {"status": "a"}),
                *creation_seeds("item", [("r0", 0)], {"status": "z"}),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset())
        assert [r[_REC_ID] for r in rows] == ["r0", "r1", "r2"]

    def test_empty_properties_identity_and_lifecycle_only(self, tmp_path: Path) -> None:
        """Empty properties yields identity + lifecycle columns only."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "a"}),
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset())
        assert all(len(r) == _N_PREFIX for r in rows)


# ---------------------------------------------------------------------------
# No horizon predicate emitted in the SQL text
# ---------------------------------------------------------------------------


class TestNoHorizonInSql:
    """The emitted SQL carries no horizon literal / predicate at all."""

    def test_sql_has_no_created_sim_time_predicate(self, tmp_path: Path) -> None:
        """The compiled SELECT filters only on fork_path, never created_sim_time."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "a"}),
            ],
        )
        with open_emit(emit_dir) as emit:
            sql = build_state_at_end_sql(
                emit.sidecar,
                "trunk",
                "item",
                frozenset(),
                record_identity=(),
                index_cells=False,
            )
        assert (
            "created_sim_time" not in sql.split("WHERE", 1)[1].split("ORDER BY", 1)[0]
        )


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class TestErrors:
    """Errors for unknown kind and unknown property."""

    def test_unknown_kind_raises_table_not_found_error(self, tmp_path: Path) -> None:
        """records__<kind> not in sidecar raises TableNotFoundError."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            creation_seeds("item", [("r1", 0)], {"status": "a"}),
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(TableNotFoundError):
                build_state_at_end_sql(
                    emit.sidecar,
                    "trunk",
                    "nonexistent_kind",
                    frozenset(),
                    record_identity=(),
                    index_cells=False,
                )

    def test_unknown_property_raises_export_error(self, tmp_path: Path) -> None:
        """A selected property missing from the kind raises ExportError."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "a"}),
            ],
        )
        with open_emit(emit_dir) as emit:
            with pytest.raises(ExportError, match="has no prop__bogus column"):
                build_state_at_end_sql(
                    emit.sidecar,
                    "trunk",
                    "item",
                    frozenset({"bogus"}),
                    record_identity=(),
                    index_cells=False,
                )


# ---------------------------------------------------------------------------
# Determinism / branch filtering
# ---------------------------------------------------------------------------


class TestDeterminism:
    """Identical SQL across builds; filtered to the single fork_path."""

    def test_identical_sql_for_same_arguments(self, tmp_path: Path) -> None:
        """Two builds with identical arguments produce identical SQL."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "a"}),
            ],
        )
        with open_emit(emit_dir) as emit:
            sql1 = build_state_at_end_sql(
                emit.sidecar,
                "trunk",
                "item",
                frozenset({"status"}),
                record_identity=(),
                index_cells=False,
            )
            sql2 = build_state_at_end_sql(
                emit.sidecar,
                "trunk",
                "item",
                frozenset({"status"}),
                record_identity=(),
                index_cells=False,
            )
        assert sql1 == sql2

    @pytest.mark.nonconformant_emit(
        checks=frozenset({"C8"}),
        reason="a record on a fork_path the sidecar does not declare is the row "
        "the fork_path filter must exclude",
    )
    def test_filtered_to_fork_path(self, tmp_path: Path) -> None:
        """Records on another branch's fork_path are excluded."""
        emit_dir = write_fold_emit(
            tmp_path,
            fold_type("item", STATUS_SCORE),
            [
                record_row(
                    "r1",
                    created=0,
                    last_mutation=0,
                    record_index=0,
                    props={"status": "a", "score": "5"},
                ),
                record_row(
                    "r2",
                    created=0,
                    last_mutation=0,
                    record_index=1,
                    props={"status": "b", "score": "6"},
                    fork_path="other/branch",
                ),
            ],
            [
                *creation_seeds("item", [("r1", 0)], {"status": "a"}),
                {
                    **history_row("item", "r2", "status", 0, "b"),
                    "fork_path": "other/branch",
                },
            ],
        )
        rows = _run_end(emit_dir, "item", frozenset())
        assert [r[_REC_ID] for r in rows] == ["r1"]


# ---------------------------------------------------------------------------
# The row's own records cells (record_identity, index_cells)
# ---------------------------------------------------------------------------


def _dangle_o02_copy(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert a copy of order o02 whose `customer` names `__dangling__0` at
    index -1, as a dangle rewriting one copy of a duplicated record leaves it."""
    conn.execute(
        'INSERT INTO "records__order" SELECT * REPLACE'
        ' (\'__dangling__0\' AS "prop__customer", -1 AS "ref_index__customer")'
        ' FROM "records__order" WHERE "record_id" = \'o02\''
    )


_DANGLED_O02_COPY = Defect(name="dangled_o02_copy", database=_dangle_o02_copy)
"""A second o02 row whose `customer` cells differ from the first's."""


def _end_relation(
    emit_dir: Path,
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> tuple[list[str], list[tuple[Any, ...]]]:
    """The end-of-tape state of `kind` with `index_cells`: its column names
    and its rows."""
    with open_emit(emit_dir) as emit:
        sql = build_state_at_end_sql(
            emit.sidecar,
            "trunk",
            kind,
            properties,
            record_identity=record_identity,
            index_cells=True,
        )
        names = [str(row[0]) for row in emit.query(f"DESCRIBE {sql}", ())]
        return names, emit.query(sql, ())


def _spanning(tmp_path: Path, defect: Defect | None) -> Path:
    """The spanning fixture under `tmp_path`, with `defect`."""
    emit_dir = tmp_path / "spanning"
    emit_dir.mkdir()
    write_spanning(emit_dir, defect)
    return emit_dir


class TestRowCells:
    """`index_cells` places each reference's `ref_index__<p>` after its fold
    columns, read from the row's own records row; `record_identity` matches
    the horizoned builder."""

    def test_index_cell_follows_each_fixed_reference(self, tmp_path: Path) -> None:
        """Each fixed reference's `ref_index__<p>` follows its `prop__<p>`."""
        names, rows = _end_relation(
            _spanning(tmp_path, None),
            "order",
            frozenset({"customer", "courier"}),
            (),
        )

        assert names[_N_PREFIX:] == [
            "prop__customer",
            "ref_index__customer",
            "prop__courier",
            "ref_index__courier",
        ]
        assert {r[_REC_ID]: r[_N_PREFIX:] for r in rows}["o02"] == ("k02", 1, "r01", 0)

    def test_index_cell_follows_an_any_kind_pair(self, tmp_path: Path) -> None:
        """An any-kind pair's `ref_index__<p>` follows its `ref_kind__<p>`."""
        names, rows = _end_relation(
            _spanning(tmp_path, None), "engine__decision", frozenset({"subject"}), ()
        )

        assert names[_N_PREFIX:] == [
            "prop__subject",
            "ref_kind__subject",
            "ref_index__subject",
        ]
        assert {r[_REC_ID]: r[_N_PREFIX:] for r in rows}["x02"] == ("o03", "order", 1)

    @pytest.mark.nonconformant_emit(
        checks=frozenset({"C2", "C17", "C19"}),
        reason="a duplicated order whose copy names a dangle is the row whose own"
        " index cell the projection must read",
    )
    def test_each_copy_carries_its_own_index_cell(self, tmp_path: Path) -> None:
        """Both copies of a duplicated o02 carry their own `customer` cells:
        (k02, 1) and (`__dangling__0`, -1), not an index joined from the
        target."""
        _, rows = _end_relation(
            _spanning(tmp_path, _DANGLED_O02_COPY),
            "order",
            frozenset({"customer"}),
            (),
        )

        o02 = sorted(r[_N_PREFIX:] for r in rows if r[_REC_ID] == "o02")
        assert o02 == [("__dangling__0", -1), ("k02", 1)]

    def test_record_identity_matches_the_horizoned_builder(
        self, tmp_path: Path
    ) -> None:
        """`record_identity` projects the row's own identity cells after
        `presentation_id`, as `build_state_at_sql` does beyond every
        instant."""
        emit_dir = tmp_path / "presentation"
        emit_dir.mkdir()
        write_spanning_presentation(emit_dir, 1001, "CR-", 2, 1)
        identity = ("record_index", "origin", "origin_number")

        names, rows = _end_relation(
            emit_dir, "customer", frozenset({"segment"}), identity
        )
        with open_emit(emit_dir) as emit:
            at_sql = build_state_at_sql(
                emit.sidecar,
                "trunk",
                "customer",
                frozenset({"segment"}),
                _BEYOND_EVERYTHING,
                ordered=True,
                record_identity=identity,
            )
            at_names = [str(row[0]) for row in emit.query(f"DESCRIBE {at_sql}", ())]
            at_rows = emit.query(at_sql, ())

        assert names == at_names
        assert names[_N_PREFIX:] == ["presentation_id", *identity, "prop__segment"]
        assert rows == at_rows

    def test_unknown_record_identity_raises(self, tmp_path: Path) -> None:
        """A `record_identity` name outside the allowed subset raises."""
        with open_emit(_spanning(tmp_path, None)) as emit:
            with pytest.raises(ExportError):
                build_state_at_end_sql(
                    emit.sidecar,
                    "trunk",
                    "order",
                    frozenset(),
                    record_identity=("fork_path",),
                    index_cells=False,
                )

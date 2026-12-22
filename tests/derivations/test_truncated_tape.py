"""Tests for derivations.truncated_tape.

Covers build_truncated_history_sql, build_truncated_membership_sql (over the
membership scaffold's two real collections, `engine__queue.waiters` and the
unit-capacity `desk`'s `capacity__holders`, and its named distortion
variants), build_truncated_sidecar, and build_truncated_records_sql's carriage
of the origin columns.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from _support.conformant import assert_conformant, failing_checks
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    RoleDecl,
    StateDecl,
    TypeDecl,
    enum_options,
    identity_column,
    prop_column,
    write_emit,
)

from fabulexa_forge.derivations.truncated_tape import (
    build_truncated_history_sql,
    build_truncated_membership_sql,
    build_truncated_records_sql,
    build_truncated_sidecar,
)
from fabulexa_forge.reader.emit import Emit, open_emit
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.sidecar import RoleEntry

from ._fixtures import (
    DESK_KIND,
    HOLDERS,
    QUEUE_KIND,
    SCAFFOLD_HOLDERS,
    SCAFFOLD_WAITERS,
    VARIANT_JOINED,
    WAITERS,
    build_membership_emit,
    duplicate_variant,
    history_dicts,
    holder,
    inverted_variant,
    listed_rows,
    listed_type,
    waiter,
    zero_width_variant,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

FORK_PATH = "trunk"
OTHER_FORK_PATH = "trunk@branch_a"

# ---------------------------------------------------------------------------
# Column shapes
# ---------------------------------------------------------------------------

# A kind ("widget") with an enum-domain slice_only column, a tracked property,
# and a second slice_only property.
_WIDGET_COLS: list[dict[str, Any]] = [
    {"name": "fork_path", "type": "VARCHAR"},
    {"name": "record_id", "type": "VARCHAR"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__widget_type",
        "VARCHAR",
        history_tracked=False,
        temporal_class="slice_only",
    ),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__note", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
]

_W1_ROW = (FORK_PATH, "w1", 0, True, None, 0, 0, "alpha", "on", "n/a")
_W1_SEED = (FORK_PATH, "widget", "w1", "status", 0, "on")
"""The pinned widget w1, created at 0, and its tracked status's creation
seed."""


def _build_widget_emit(
    tmp_path: Path,
    *,
    history_rows: list[tuple[Any, ...]],
    widget_rows: list[tuple[Any, ...]],
) -> Path:
    """Build a minimal emit carrying history and one records kind, "widget",
    with slice_only columns.

    Where the base-format contract forces a difference from the old builder:
    `widget` is a listed-origin dimension type whose rows carry `origin`
    (`listed`) and `origin_number` (NULL); `widget_type` stays a plain
    slice_only column; the trunk entry carries `replication`. The callers'
    history rows are the scenario, creation seeds included.
    """
    write_emit(
        tmp_path,
        types=(listed_type("widget", _WIDGET_COLS),),
        rows={
            "history": history_dicts(history_rows),
            "records__widget": listed_rows(_WIDGET_COLS, widget_rows),
        },
        branches=[
            {
                "fork_path": FORK_PATH,
                "parent": None,
                "slice_at": 9999,
                "replication": "",
            },
        ],
        extra={
            "enum_domains": {"widget": {"widget_type": enum_options("alpha", "beta")}},
            "pinned_ids": {"widget": {"first": "w1"}},
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2020-01-01T00:00:00+00:00",
            },
        },
    )
    return tmp_path


def _build_registry_emit(dest: Path) -> None:
    """Build, through the fixture builder, an emit with non-empty registries:
    two types (one running a lifecycle, with a property that may be emptied),
    one lifecycle binding a role, one engine kind."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("arrives", "arrives", name="walk_in"),),
                properties=(
                    prop_column(
                        "prop__bed",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                        may_be_emptied=True,
                    ),
                ),
                lifecycles=("stay",),
                element_columns={
                    name: ({"name": "elem__value", "type": "VARCHAR"},)
                    for name in ("roles__bound", "roles__output")
                },
            ),
        ),
        lifecycles=(
            LifecycleDecl(
                name="stay",
                initial_state="waiting",
                states=(
                    StateDecl("waiting"),
                    StateDecl("discharged", terminal=True, deactivates_record=True),
                ),
                roles=(RoleDecl("companion", "patient", "roles__bound"),),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__queue",
                role="dimension",
                description="A wait line.",
                columns=(),
            ),
        ),
        rows={},
    )


# ---------------------------------------------------------------------------
# build_truncated_history_sql
# ---------------------------------------------------------------------------


def _w1_changed_at(last_mutation: int) -> tuple[Any, ...]:
    """The widget w1 of the history tests: created at 50 with status `on`, its
    status `on` again at `last_mutation`."""
    return (FORK_PATH, "w1", 50, True, None, last_mutation, 0, "alpha", "on", "n/a")


class TestBuildTruncatedHistorySql:
    """Tests for build_truncated_history_sql."""

    def test_rows_at_or_before_t_only(self, tmp_path: Path) -> None:
        """Only sim_time <= T rows are returned."""
        history_rows = [
            (FORK_PATH, "widget", "w1", "status", 50, "on"),
            (FORK_PATH, "widget", "w1", "status", 100, "off"),
            (FORK_PATH, "widget", "w1", "status", 150, "on"),
        ]
        emit_dir = _build_widget_emit(
            tmp_path,
            history_rows=history_rows,
            widget_rows=[_w1_changed_at(150)],
        )
        with open_emit(emit_dir) as emit:
            sql = build_truncated_history_sql(FORK_PATH, 100)
            rows = emit.query(sql, ())
        assert sorted(r[4] for r in rows) == [50, 100]

    @pytest.mark.nonconformant_emit(
        checks={"C8"},
        reason="a row on a fork_path the sidecar does not declare is the row the "
        "fork_path filter must exclude",
    )
    def test_fork_path_filtered(self, tmp_path: Path) -> None:
        """Only the specified fork_path's rows appear."""
        history_rows = [
            (FORK_PATH, "widget", "w1", "status", 50, "on"),
            (OTHER_FORK_PATH, "widget", "w2", "status", 50, "on"),
        ]
        emit_dir = _build_widget_emit(
            tmp_path,
            history_rows=history_rows,
            widget_rows=[_w1_changed_at(50)],
        )
        with open_emit(emit_dir) as emit:
            sql = build_truncated_history_sql(FORK_PATH, 1000)
            rows = emit.query(sql, ())
        assert [r[2] for r in rows] == ["w1"]

    def test_column_shape_verbatim(self, tmp_path: Path) -> None:
        """Every history column is present, in the physical table's order."""
        history_rows = [(FORK_PATH, "widget", "w1", "status", 50, "on")]
        emit_dir = _build_widget_emit(
            tmp_path,
            history_rows=history_rows,
            widget_rows=[_w1_changed_at(50)],
        )
        with open_emit(emit_dir) as emit:
            sql = build_truncated_history_sql(FORK_PATH, 1000)
            rows = emit.query(sql, ())
        assert rows == [(FORK_PATH, "widget", "w1", "status", 50, "on")]


# ---------------------------------------------------------------------------
# build_truncated_membership_sql
# ---------------------------------------------------------------------------


def _truncated_membership(
    emit_dir: Path, owner_kind: str, property_name: str, at_sim_time: int
) -> list[dict[str, Any]]:
    """Materialize the truncated membership at `at_sim_time`, one dict per
    row, ordered by (record_id, join_index)."""
    with open_emit(emit_dir) as emit:
        sql = build_truncated_membership_sql(
            emit.sidecar, FORK_PATH, owner_kind, property_name, at_sim_time
        )
        rows: list[dict[str, Any]] = emit.query_typed(sql, ()).data.to_pylist()
    return sorted(rows, key=lambda row: (row["record_id"], row["join_index"]))


def _waiters_at(emit_dir: Path, at_sim_time: int) -> list[dict[str, Any]]:
    """The truncated `engine__queue.waiters` at `at_sim_time`."""
    return _truncated_membership(emit_dir, QUEUE_KIND, WAITERS, at_sim_time)


def _holders_at(emit_dir: Path, at_sim_time: int) -> list[dict[str, Any]]:
    """The truncated `desk.capacity__holders` at `at_sim_time`."""
    return _truncated_membership(emit_dir, DESK_KIND, HOLDERS, at_sim_time)


def _assert_holders_variant(
    tmp_path: Path,
    holders: Sequence[dict[str, object]],
    checks: set[str],
    expected: dict[int, list[dict[str, object]]],
) -> None:
    """Build the holders variant twice: each build fails exactly `checks`,
    and each run returns `expected` (rows by T)."""
    runs = []
    for name in ("first", "second"):
        emit_dir = tmp_path / name
        emit_dir.mkdir()
        build_membership_emit(emit_dir, holders=holders)
        assert failing_checks(emit_dir) == checks
        runs.append({at: _holders_at(emit_dir, at) for at in expected})
    assert runs == [expected, expected]


_Q1_P1 = waiter("q1", 100, 200, 0, ("customer", "p1"), "high")
_Q1_E1 = waiter("q1", 200, None, 1, ("staff", "e1"), None)
_Q2_P3 = waiter("q2", 120, 260, 0, ("customer", "p3"), "high")
_D1_P1 = holder("d1", 100, 250, 0, ("customer", "p1"), "seat")
_D1_E1 = holder("d1", 250, None, 1, ("staff", "e1"), "seat")
_D2_P2 = holder("d2", 150, 400, 0, ("customer", "p2"), None)
"""The scaffold's intervals the truncation tests name, as physical rows."""


def _left_masked(row: dict[str, object]) -> dict[str, object]:
    """`row` as open: its left_sim_time NULL, every other column verbatim."""
    return {**row, "left_sim_time": None}


class TestBuildTruncatedMembershipSql:
    """Tests for build_truncated_membership_sql over the scaffold."""

    def test_joined_after_t_excluded(self, tmp_path: Path) -> None:
        """An interval whose joined_sim_time > T is excluded entirely: at 299
        q1's three joins at 300 are absent; q1's p1 (left 200) and q2's p3
        (left 260) are kept, e1 open."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        assert _waiters_at(emit_dir, 299) == [_Q1_P1, _Q1_E1, _Q2_P3]

    def test_joined_at_t_kept(self, tmp_path: Path) -> None:
        """An interval joined exactly at T is kept: at 300 q1's three joins
        at 300 are present."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        joined = [row["join_index"] for row in _waiters_at(emit_dir, 300)]
        assert joined == [0, 1, 2, 3, 4, 0]

    def test_left_after_t_masked_null(self, tmp_path: Path) -> None:
        """left_sim_time > T is masked NULL — the interval is still open at T,
        exactly as a slice-at-T emit renders it — while every other column,
        including the physical joined_sim_time, is verbatim: at 150 q1's p1
        (left 200) and q2's p3 (left 260) are open."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        assert _waiters_at(emit_dir, 150) == [
            _left_masked(_Q1_P1),
            _left_masked(_Q2_P3),
        ]

    def test_left_at_or_before_t_kept_verbatim(self, tmp_path: Path) -> None:
        """left_sim_time <= T is projected verbatim, unmasked: at 260 q1's p1
        keeps its 200 and q2's p3 its 260, left exactly at T."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        assert _waiters_at(emit_dir, 260) == [_Q1_P1, _Q1_E1, _Q2_P3]

    def test_open_interval_left_null_stays_null(self, tmp_path: Path) -> None:
        """A physically-open interval (left_sim_time NULL) is included and
        stays NULL: q1's e1 at every T from its join on."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        for at in (200, 9999):
            assert _Q1_E1 in _waiters_at(emit_dir, at)

    def test_holders_beside_waiters(self, tmp_path: Path) -> None:
        """The holders table beside the queue's waiters — two tables, two
        owners — each truncates by its own (owner, property) pair: at 200 the
        holders are d1's p1 and d2's p2, both open, and e1 (joining d1 at 250)
        absent, while the waiters at 200 are q1's p1 and e1 and q2's p3."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        assert _holders_at(emit_dir, 200) == [
            _left_masked(_D1_P1),
            _left_masked(_D2_P2),
        ]
        assert _waiters_at(emit_dir, 200) == [
            _Q1_P1,
            _Q1_E1,
            _left_masked(_Q2_P3),
        ]

    @pytest.mark.nonconformant_emit(
        checks={"C8", "C10"},
        reason="a row on a fork_path the sidecar does not declare is the row the "
        "fork_path filter must exclude",
    )
    def test_fork_path_filtered(self, tmp_path: Path) -> None:
        """Only the specified fork_path's rows appear.

        Deliberately non-conformant: one waiters row sits on
        `trunk@branch_a`, a fork_path the branches list does not name, which
        breaks C8 (branch enumeration matches table data) and C10 (its owner has
        no records row there).
        """
        stray = {
            **waiter("q2", 50, None, 0, None, "stray"),
            "fork_path": OTHER_FORK_PATH,
        }
        emit_dir = build_membership_emit(tmp_path, waiters=[*SCAFFOLD_WAITERS, stray])
        assert failing_checks(emit_dir) == {"C8", "C10"}
        assert _waiters_at(emit_dir, 150) == [
            _left_masked(_Q1_P1),
            _left_masked(_Q2_P3),
        ]

    def test_raises_table_not_found_when_absent(self, tmp_path: Path) -> None:
        """An (owner, property) pair with no membership entry raises the
        locator's TableNotFoundError, naming the pair."""
        emit_dir = build_membership_emit(tmp_path)
        pair = re.escape(f"({QUEUE_KIND}, no_such_property)")
        with pytest.raises(TableNotFoundError, match=pair):
            _truncated_membership(emit_dir, QUEUE_KIND, "no_such_property", 100)


class TestTruncatedMembershipDistortionVariants:
    """build_truncated_membership_sql on the scaffold's named distortion
    variants, each added to d2's holders."""

    @pytest.mark.nonconformant_emit(
        checks={"C10"},
        reason="an interval that leaves before it joins: the relation must be total "
        "on it",
    )
    def test_inverted_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: d2 gains p2 joined at 500, left at
        450, which breaks C10 (left_sim_time < joined_sim_time). Before its
        join it is absent; at its join its left (450, at or before T) is kept
        verbatim."""
        inverted = {
            **_D2_P2,
            "joined_sim_time": VARIANT_JOINED,
            "left_sim_time": VARIANT_JOINED - 50,
            "join_index": 1,
        }
        _assert_holders_variant(
            tmp_path,
            inverted_variant(SCAFFOLD_HOLDERS, "d2"),
            {"C10"},
            {
                VARIANT_JOINED - 1: [_D1_P1, _D1_E1, _D2_P2],
                VARIANT_JOINED: [_D1_P1, _D1_E1, _D2_P2, inverted],
            },
        )

    @pytest.mark.nonconformant_emit(
        checks={"C10"},
        reason="an interval that leaves as it joins: the relation must be total on it",
    )
    def test_zero_width_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: d2 gains p2 joined and left at 500,
        which breaks C10 (a member that joins and leaves within one instant
        has no row). Before the instant it is absent; at it, it is kept, left 500."""
        zero_width = {
            **_D2_P2,
            "joined_sim_time": VARIANT_JOINED,
            "left_sim_time": VARIANT_JOINED,
            "join_index": 1,
        }
        _assert_holders_variant(
            tmp_path,
            zero_width_variant(SCAFFOLD_HOLDERS, "d2"),
            {"C10"},
            {
                VARIANT_JOINED - 1: [_D1_P1, _D1_E1, _D2_P2],
                VARIANT_JOINED: [_D1_P1, _D1_E1, _D2_P2, zero_width],
            },
        )

    @pytest.mark.nonconformant_emit(
        checks={"C20"},
        reason="an interval written twice, under one join_index: the relation must "
        "be total on it",
    )
    def test_overlapping_duplicate_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: d2's p2 interval (150-400, join_index
        0) appears twice, which breaks C20 (a repeated join_index). At 200
        each copy yields one row, both masked open."""
        _assert_holders_variant(
            tmp_path,
            duplicate_variant(SCAFFOLD_HOLDERS, "d2"),
            {"C20"},
            {
                200: [
                    _left_masked(_D1_P1),
                    _left_masked(_D2_P2),
                    _left_masked(_D2_P2),
                ]
            },
        )


# ---------------------------------------------------------------------------
# build_truncated_sidecar
# ---------------------------------------------------------------------------


def _slice_only_names(emit: Emit, table_name: str) -> set[str]:
    """The columns of `table_name` the sidecar declares slice_only."""
    return {
        c.name
        for c in emit.sidecar.columns(table_name)
        if c.temporal_class == "slice_only"
    }


class TestBuildTruncatedSidecar:
    """Tests for build_truncated_sidecar."""

    def _open(self, tmp_path: Path) -> Path:
        return _build_widget_emit(tmp_path, history_rows=[], widget_rows=[])

    def test_drops_every_slice_only_column_enum_domain_included(
        self, tmp_path: Path
    ) -> None:
        """A records entry loses every slice_only column — prop__widget_type,
        which has an enum_domains entry, as well as prop__note — and keeps
        every other in order, last_mutation_sim_time and the tracked
        prop__status included."""
        emit_dir = _build_widget_emit(
            tmp_path, history_rows=[_W1_SEED], widget_rows=[_W1_ROW]
        )
        assert_conformant(emit_dir)
        with open_emit(emit_dir) as emit:
            truncated = build_truncated_sidecar(emit.sidecar)
            physical_names = [c.name for c in emit.sidecar.columns("records__widget")]
            truncated_names = [c.name for c in truncated.columns("records__widget")]
            assert "widget_type" in emit.sidecar.enum_domains()["widget"]
            slice_only = _slice_only_names(emit, "records__widget")

        assert slice_only == {"prop__widget_type", "prop__note"}
        assert truncated_names == [n for n in physical_names if n not in slice_only]
        assert {"last_mutation_sim_time", "prop__status"} <= set(truncated_names)

    def test_unit_capacity_type_drops_capacity_retiring(self, tmp_path: Path) -> None:
        """A unit-capacity type with the default block loses its slice_only
        prop__capacity__retiring and keeps the tracked
        prop__capacity__allocated."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        table_name = f"records__{DESK_KIND}"
        with open_emit(emit_dir) as emit:
            truncated = build_truncated_sidecar(emit.sidecar)
            physical_names = [c.name for c in emit.sidecar.columns(table_name)]
            truncated_names = [c.name for c in truncated.columns(table_name)]

        assert set(physical_names) - set(truncated_names) == {
            "prop__capacity__retiring"
        }
        assert "prop__capacity__allocated" in truncated_names

    def test_entries_without_slice_only_columns_unchanged(self, tmp_path: Path) -> None:
        """A records entry with no slice_only column and every non-records
        entry — history and both membership tables — pass through
        unchanged."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        with open_emit(emit_dir) as emit:
            truncated = build_truncated_sidecar(emit.sidecar)
            unchanged = [
                table.name
                for table in emit.sidecar.tables()
                if table.category != "records"
                or not _slice_only_names(emit, table.name)
            ]
            for name in unchanged:
                assert truncated.table(name) == emit.sidecar.table(name)

        assert {
            "history",
            f"membership__{QUEUE_KIND}__{WAITERS}",
            f"membership__{DESK_KIND}__{HOLDERS}",
            f"records__{QUEUE_KIND}",
            "records__customer",
        } <= set(unchanged)

    def test_other_sidecar_fields_unchanged(self, tmp_path: Path) -> None:
        """branches (slice bound included), runtime, pinned_ids and
        enum_domains are all carried through verbatim."""
        emit_dir = self._open(tmp_path)
        with open_emit(emit_dir) as emit:
            truncated = build_truncated_sidecar(emit.sidecar)
            assert truncated.branches() == emit.sidecar.branches()
            assert truncated.runtime() == emit.sidecar.runtime()
            assert truncated.pinned_ids() == emit.sidecar.pinned_ids()
            assert truncated.enum_domains() == emit.sidecar.enum_domains()

    def test_registries_passed_through_verbatim(self, tmp_path: Path) -> None:
        """The tape's Sidecar answers the source's types, lifecycles and
        engine_kinds registries verbatim."""
        _build_registry_emit(tmp_path)
        with open_emit(tmp_path) as emit:
            truncated = build_truncated_sidecar(emit.sidecar)
            source = emit.sidecar
            assert list(source.types()) == ["patient", "visit"]
            assert list(source.lifecycles()) == ["stay"]
            assert list(source.engine_kinds()) == ["engine__queue"]
            assert truncated.types() == source.types()
            assert truncated.lifecycles() == source.lifecycles()
            assert truncated.engine_kinds() == source.engine_kinds()
            assert truncated.role_of("visit") == source.role_of("visit")

    def test_roles_and_may_be_emptied_kept(self, tmp_path: Path) -> None:
        """The tape's Sidecar keeps a lifecycle's roles and a tracked column's
        `may_be_emptied`."""
        _build_registry_emit(tmp_path)
        with open_emit(tmp_path) as emit:
            truncated = build_truncated_sidecar(emit.sidecar)
        assert truncated.lifecycles()["stay"].roles == {
            "companion": RoleEntry("companion", "patient", "roles__bound")
        }
        assert truncated.column("records__visit", "prop__bed").may_be_emptied is True

    def test_pure_and_t_independent(self, tmp_path: Path) -> None:
        """Calling build_truncated_sidecar repeatedly yields the same dropped
        column set — the view takes no T parameter."""
        emit_dir = self._open(tmp_path)
        with open_emit(emit_dir) as emit:
            first = build_truncated_sidecar(emit.sidecar)
            second = build_truncated_sidecar(emit.sidecar)
        assert first.columns("records__widget") == second.columns("records__widget")

    def test_composes_with_public_emit_constructor(self, tmp_path: Path) -> None:
        """The returned Sidecar is a valid drop-in for the public Emit
        constructor over an open connection: its declared kept-column list is
        queryable against the physical table."""
        emit_dir = self._open(tmp_path)
        with open_emit(emit_dir) as emit:
            truncated = build_truncated_sidecar(emit.sidecar)

        conn = duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True)
        truncated_emit = Emit(sidecar=truncated, emit_dir=emit_dir, conn=conn)
        try:
            kept_cols = [
                c.name for c in truncated_emit.sidecar.columns("records__widget")
            ]
            col_list = ", ".join(f'"{c}"' for c in kept_cols)
            rows = truncated_emit.query(f'SELECT {col_list} FROM "records__widget"', ())
            assert rows == []  # no widget rows in this fixture; the query succeeds
        finally:
            truncated_emit.close()


# ---------------------------------------------------------------------------
# build_truncated_records_sql — origin carriage
# ---------------------------------------------------------------------------

_ORIGIN_T = 20


def _origin_row(
    record_id: str,
    created: int,
    record_index: int,
    origin: str,
    origin_number: int | None,
) -> dict[str, object]:
    """One `records__patient` row of the origin-carriage emit."""
    return {
        "fork_path": FORK_PATH,
        "record_id": record_id,
        "created_sim_time": created,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": created,
        "record_index": record_index,
        "origin": origin,
        "origin_number": origin_number,
        "prop__status": "new",
        "prop__note": "n/a",
    }


def _build_origin_emit(dest: Path) -> None:
    """Build, through the fixture builder, one type with listed and generated
    origins, a tracked and a slice_only property and no any-kind reference:
    one listed row, two generated rows by T and one generated row after T, at
    the slice."""
    rows = [
        _origin_row("p01", 0, 0, "listed", None),
        _origin_row("p02", 5, 1, "gen", 0),
        _origin_row("p03", 15, 2, "gen", 2),
        _origin_row("p04", 30, 3, "gen", 3),
    ]
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="fact",
                origins=(
                    OriginDecl("listed", "listed"),
                    OriginDecl("gen", "generated"),
                ),
                properties=(
                    prop_column(
                        "prop__status",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    prop_column(
                        "prop__note",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="slice_only",
                    ),
                ),
            ),
        ),
        rows={
            "records__patient": rows,
            "history": [
                {
                    "fork_path": FORK_PATH,
                    "kind": "patient",
                    "record_id": row["record_id"],
                    "property": "status",
                    "sim_time": row["created_sim_time"],
                    "value": "new",
                }
                for row in rows
            ],
        },
        branches=[
            {
                "fork_path": FORK_PATH,
                "parent": None,
                "slice_at": 30,
                "replication": "",
            },
        ],
    )


class TestBuildTruncatedRecordsSqlOrigin:
    """build_truncated_records_sql projects origin / origin_number verbatim."""

    def test_origin_columns_equal_physical_values_on_kept_rows(
        self, tmp_path: Path
    ) -> None:
        """Every row kept at T carries its physical origin and origin_number
        (listed NULL and generated numbers alike); a row created after T is
        not kept."""
        _build_origin_emit(tmp_path)
        with open_emit(tmp_path) as emit:
            truncated = emit.query_typed(
                build_truncated_records_sql(
                    emit.sidecar, FORK_PATH, "patient", _ORIGIN_T
                ),
                (),
            ).data
            physical = emit.query(
                'SELECT "record_id", "origin", "origin_number"'
                ' FROM "records__patient" WHERE "created_sim_time" <= ?',
                (_ORIGIN_T,),
            )
        kept = {
            row["record_id"]: (row["origin"], row["origin_number"])
            for row in truncated.to_pylist()
        }
        assert kept == {
            record_id: (origin, number) for record_id, origin, number in physical
        }
        assert set(kept) == {"p01", "p02", "p03"}

    def test_truncated_sidecar_columns_agree_with_relation(
        self, tmp_path: Path
    ) -> None:
        """The truncated sidecar's records column list, origin columns
        included, is exactly the relation's column list."""
        _build_origin_emit(tmp_path)
        with open_emit(tmp_path) as emit:
            truncated = emit.query_typed(
                build_truncated_records_sql(
                    emit.sidecar, FORK_PATH, "patient", _ORIGIN_T
                ),
                (),
            ).data
            declared = [
                c.name
                for c in build_truncated_sidecar(emit.sidecar).columns(
                    "records__patient"
                )
            ]
        assert truncated.column_names == declared
        assert {"origin", "origin_number"} <= set(declared)

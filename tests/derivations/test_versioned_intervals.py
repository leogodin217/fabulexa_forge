"""Tests for derivations.versioned_intervals.build_versioned_intervals_sql.

Each condition from the design doc's condition table gets a test. Every emit
`_build_emit` writes passes C1–C23 (it asserts so): each record's
`created_sim_time` is its first history instant, and each test's history
rows carry a creation seed per tracked property there (the property's value
then, NULL if absent). A test whose subject is a defect writes through
`_write_item_emit` or `write_emit` and names the check it breaks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from _support.conformant import assert_conformant
from _support.sidecar_builder import identity_column, prop_column, write_emit

from fabulexa_forge.derivations.versioned_intervals import (
    VERSIONED_INTERVAL_COLUMNS,
    build_versioned_intervals_sql,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError

from ._fixtures import history_dicts, listed_rows, listed_type

# ---------------------------------------------------------------------------
# Emit builders
# ---------------------------------------------------------------------------

_RECORD_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__score", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]


def _write_item_emit(
    tmp_path: Path,
    history_rows: list[tuple[Any, ...]],
    record_cols: list[dict[str, object]] | None = None,
    record_rows: list[tuple[Any, ...]] | None = None,
    kind: str = "item",
) -> Path:
    """Write a minimal emit for versioned-intervals tests, unchecked.

    Writes records__<kind> and history through `write_emit`: `kind` is a
    declared listed-origin dimension type whose properties are the
    `prop__` columns of `record_cols` (default `_RECORD_COLS`); a sub-type
    discriminator stays a plain constant `prop__` column. Every records row
    carries `origin` (`listed`) and `origin_number` (NULL). The callers'
    history rows are the scenario, creation seeds included.

    Each `record_rows` tuple is (fork_path, record_id, created_sim_time,
    active, deactivated_at, last_mutation_sim_time, *props) — `record_index`
    is injected here as the row's 0-based position, matching the contract's
    dense per-kind ordinal.
    """
    if record_cols is None:
        record_cols = _RECORD_COLS
    full_rows = [
        (*row[:6], record_index, *row[6:])
        for record_index, row in enumerate(record_rows or [])
    ]
    write_emit(
        tmp_path,
        types=[listed_type(kind, record_cols)],
        rows={
            f"records__{kind}": listed_rows(record_cols, full_rows),
            "history": history_dicts(history_rows),
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""}
        ],
    )
    return tmp_path


def _build_emit(
    tmp_path: Path,
    history_rows: list[tuple[Any, ...]],
    record_cols: list[dict[str, object]] | None = None,
    record_rows: list[tuple[Any, ...]] | None = None,
    kind: str = "item",
) -> Path:
    """`_write_item_emit`, then assert the emit passes C1–C23."""
    emit_dir = _write_item_emit(tmp_path, history_rows, record_cols, record_rows, kind)
    assert_conformant(emit_dir)
    return emit_dir


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_REC_ID = VERSIONED_INTERVAL_COLUMNS.index("record_id")
_VS = VERSIONED_INTERVAL_COLUMNS.index("version_start")
_VE = VERSIONED_INTERVAL_COLUMNS.index("version_end")
_TIE = VERSIONED_INTERVAL_COLUMNS.index("tie_ordinal")
_STATUS = len(VERSIONED_INTERVAL_COLUMNS)
"""prop__status's index: the first prop__ column (sidecar order, _RECORD_COLS)."""
_SCORE = _STATUS + 1
"""prop__score's index when both properties are tracked."""


def _run(
    emit_dir: Path,
    kind: str,
    tracked: frozenset[str],
    records_filter: dict[str, str | list[str]] | None = None,
) -> list[tuple[Any, ...]]:
    with open_emit(emit_dir) as emit:
        sql = build_versioned_intervals_sql(
            emit.sidecar,
            "trunk",
            kind,
            tracked,
            records_filter or {},
            reconcile_at=None,
        )
        return emit.query(sql, ())


# ---------------------------------------------------------------------------
# Single-property tests
# ---------------------------------------------------------------------------


class TestSingleProperty:
    """Single tracked property: one row per change point."""

    def test_single_property_one_row_per_change(self, tmp_path: Path) -> None:
        """One version row per history row when tracking a single property."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r1", "status", 20, "b"),
                ("trunk", "item", "r1", "status", 30, "c"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 30, "c", None)],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert len(r1_rows) == 3

    def test_single_property_version_start_is_sim_time(self, tmp_path: Path) -> None:
        """version_start equals the change-point sim_time."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r1", "status", 20, "b"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 20, "b", None)],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        r1_rows = sorted([r for r in rows if r[_REC_ID] == "r1"], key=lambda r: r[_VS])
        assert r1_rows[0][_VS] == 10
        assert r1_rows[1][_VS] == 20

    def test_single_property_version_end_is_lead_sim_time(self, tmp_path: Path) -> None:
        """version_end = next change sim_time; NULL on last version."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r1", "status", 20, "b"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 20, "b", None)],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        r1_rows = sorted([r for r in rows if r[_REC_ID] == "r1"], key=lambda r: r[_VS])
        assert r1_rows[0][_VE] == 20
        assert r1_rows[1][_VE] is None

    def test_single_property_value_is_boundary_own_value(self, tmp_path: Path) -> None:
        """prop__<p> = the boundary row's own history.value (as-of)."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "alpha"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r1", "status", 20, "beta"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 20, "beta", None)],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        r1_rows = sorted([r for r in rows if r[_REC_ID] == "r1"], key=lambda r: r[_VS])
        assert r1_rows[0][_STATUS] == "alpha"
        assert r1_rows[1][_STATUS] == "beta"

    def test_null_history_value_passthrough(self, tmp_path: Path) -> None:
        """A NULL history.value yields a NULL prop__<p> (codec passthrough)."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, None),
                ("trunk", "item", "r1", "score", 10, None),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 10, None, None)],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert len(r1_rows) == 1
        assert r1_rows[0][_STATUS] is None

    @pytest.mark.nonconformant_emit(
        checks={"C11", "C13"},
        reason="r1 has no history row for a tracked property: such a record's absence "
        "from the relation is the subject",
    )
    def test_no_history_record_absent(self, tmp_path: Path) -> None:
        """A record with no tracked history rows is absent from the relation.

        Deliberately non-conformant: a tracked property with no history row
        breaks C11 (the converse: a tracked column with rows needs history)
        and C13 (no genesis row at created_sim_time). The missing history is
        the test's subject.
        """
        emit_dir = _write_item_emit(
            tmp_path,
            history_rows=[],
            record_rows=[("trunk", "r1", 10, True, None, 10, "x", None)],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        assert all(r[_REC_ID] != "r1" for r in rows)


# ---------------------------------------------------------------------------
# Multi-property tests
# ---------------------------------------------------------------------------


class TestMultiProperty:
    """Multi-property fold: boundaries deduplicated on (record_id, sim_time)."""

    def test_same_sim_time_yields_one_boundary(self, tmp_path: Path) -> None:
        """Two properties changing at the same sim_time yield one boundary."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, "5"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 10, "a", "5")],
        )
        rows = _run(emit_dir, "item", frozenset({"status", "score"}))
        r1_rows = [r for r in rows if r[_REC_ID] == "r1"]
        assert len(r1_rows) == 1

    def test_different_sim_times_yield_separate_boundaries(
        self, tmp_path: Path
    ) -> None:
        """Two properties changing at different sim_times yield separate boundaries."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r1", "score", 20, "5"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 20, "a", "5")],
        )
        rows = _run(emit_dir, "item", frozenset({"status", "score"}))
        r1_rows = sorted([r for r in rows if r[_REC_ID] == "r1"], key=lambda r: r[_VS])
        assert len(r1_rows) == 2
        assert r1_rows[0][_VS] == 10
        assert r1_rows[1][_VS] == 20

    def test_prop_as_of_at_boundary_created_by_other_prop(self, tmp_path: Path) -> None:
        """prop__B at a boundary created by prop__A uses last-known B value."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, None),
                # score changes at 20 (after status)
                ("trunk", "item", "r1", "score", 20, "99"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 20, "a", "99")],
        )
        rows = _run(emit_dir, "item", frozenset({"status", "score"}))
        r1_rows = sorted([r for r in rows if r[_REC_ID] == "r1"], key=lambda r: r[_VS])
        # At version_start=10 (creation): score's creation seed is NULL
        # At version_start=20 (score change): status = 'a' (last known)
        assert len(r1_rows) == 2
        # At boundary 10 (creation): score's seed carries NULL
        assert r1_rows[0][_STATUS] == "a"
        assert r1_rows[0][_SCORE] is None
        # At boundary 20 (score changes): status last known = 'a'
        assert r1_rows[1][_STATUS] == "a"
        assert r1_rows[1][_SCORE] == "99"

    def test_prop_null_before_first_history_row(self, tmp_path: Path) -> None:
        """version_start predates a property's first row → prop__<p> is NULL."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "first_status"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r1", "score", 30, "first_score"),
            ],
            record_rows=[
                ("trunk", "r1", 10, True, None, 30, "first_status", "first_score")
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status", "score"}))
        r1_rows = sorted([r for r in rows if r[_REC_ID] == "r1"], key=lambda r: r[_VS])
        # At boundary 10 (status only): score's only row at or before 10 is
        # its NULL creation seed → NULL
        assert r1_rows[0][_SCORE] is None
        assert r1_rows[0][_STATUS] == "first_status"


# ---------------------------------------------------------------------------
# Ordering tests
# ---------------------------------------------------------------------------


class TestOrdering:
    """Row order: (record_id, version_start)."""

    def test_rows_ordered_by_record_id_then_version_start(self, tmp_path: Path) -> None:
        """Rows are ordered (record_id, version_start) — the tightened identity."""
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r2", "status", 5, "x"),
                ("trunk", "item", "r2", "score", 5, None),
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r2", "status", 15, "y"),
                ("trunk", "item", "r1", "status", 20, "b"),
            ],
            record_rows=[
                ("trunk", "r2", 5, True, None, 15, "y", None),
                ("trunk", "r1", 10, True, None, 20, "b", None),
            ],
        )
        rows = _run(emit_dir, "item", frozenset({"status"}))
        ids_and_starts = [(r[_REC_ID], r[_VS]) for r in rows]
        assert ids_and_starts == sorted(ids_and_starts)


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------


class TestErrors:
    """Error conditions."""

    def test_missing_records_table_raises_table_not_found(self, tmp_path: Path) -> None:
        """TableNotFoundError when records__<kind> is absent from the sidecar."""
        write_emit(
            tmp_path,
            types=[],  # records__item intentionally absent
            rows={},
            branches=[
                {
                    "fork_path": "trunk",
                    "parent": None,
                    "slice_at": 100,
                    "replication": "",
                }
            ],
        )

        with open_emit(tmp_path) as emit:
            with pytest.raises(TableNotFoundError):
                build_versioned_intervals_sql(
                    emit.sidecar,
                    "trunk",
                    "item",
                    frozenset({"status"}),
                    {},
                    reconcile_at=None,
                )

    def test_versioned_interval_columns_constant(self) -> None:
        """VERSIONED_INTERVAL_COLUMNS has the canonical four fixed columns."""
        assert VERSIONED_INTERVAL_COLUMNS == (
            "record_id",
            "version_start",
            "version_end",
            "tie_ordinal",
        )


# ---------------------------------------------------------------------------
# Carry shape (the as-of rule's one window, no ASOF JOIN)
# ---------------------------------------------------------------------------


def _sql_for(tmp_path: Path, tracked: frozenset[str]) -> str:
    emit_dir = _build_emit(
        tmp_path,
        history_rows=[
            ("trunk", "item", "r1", "status", 10, "a"),
            ("trunk", "item", "r1", "score", 10, None),
        ],
        record_rows=[("trunk", "r1", 10, True, None, 10, "a", None)],
    )
    with open_emit(emit_dir) as emit:
        return build_versioned_intervals_sql(
            emit.sidecar, "trunk", "item", tracked, {}, reconcile_at=None
        )


class TestAsofShape:
    """The as-of read is the shared window carry: no ASOF JOIN, one window."""

    @pytest.mark.parametrize(
        "tracked", [frozenset({"status"}), frozenset({"status", "score"})]
    )
    def test_sql_is_one_window_pass_without_asof(
        self, tmp_path: Path, tracked: frozenset[str]
    ) -> None:
        """No ASOF in the SQL; one window clause however many tracked properties.

        Each tracked property is carried under that one window — one sort, not
        a join per property (a per-property join or per-row lookback scaled
        O(versions x history) on one record's long history).
        """
        sql = _sql_for(tmp_path, tracked)
        assert "ASOF" not in sql
        assert sql.count("WINDOW ") == 1
        assert sql.count('OVER "_w"') == len(tracked)

    def test_tracked_carry_is_inclusive_and_null_before_first_value(
        self, tmp_path: Path
    ) -> None:
        """A carried value applies from its own timestamp on; NULL before it lands.

        A version at a property's change timestamp already shows the new value,
        and a property with no history row yet reads NULL in earlier versions.
        """
        emit_dir = _build_emit(
            tmp_path,
            history_rows=[
                ("trunk", "item", "r1", "status", 10, "a"),
                ("trunk", "item", "r1", "score", 10, None),
                ("trunk", "item", "r1", "score", 20, "7"),
                ("trunk", "item", "r1", "status", 30, "b"),
            ],
            record_rows=[("trunk", "r1", 10, True, None, 30, "b", "7")],
        )
        rows = _run(emit_dir, "item", frozenset({"status", "score"}))
        rows = sorted(rows, key=lambda r: r[_VS])
        assert [(r[_VS], r[_STATUS], r[_SCORE]) for r in rows] == [
            (10, "a", None),
            (20, "a", "7"),
            (30, "b", "7"),
        ]


# ---------------------------------------------------------------------------
# Records filter (regression: SCD-2 dropped source.where)
# ---------------------------------------------------------------------------

_TYPED_RECORD_COLS: list[dict[str, object]] = _RECORD_COLS + [
    prop_column(
        "prop__item_type", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
]


def _build_typed_emit(tmp_path: Path) -> Path:
    """Emit with two sub-types (widget r1, gadget r2) and history for both."""
    return _build_emit(
        tmp_path,
        history_rows=[
            ("trunk", "item", "r1", "status", 10, "a"),
            ("trunk", "item", "r1", "score", 10, None),
            ("trunk", "item", "r1", "status", 20, "b"),
            ("trunk", "item", "r2", "status", 15, "x"),
            ("trunk", "item", "r2", "score", 15, None),
        ],
        record_cols=_TYPED_RECORD_COLS,
        record_rows=[
            ("trunk", "r1", 10, True, None, 20, "b", None, "widget"),
            ("trunk", "r2", 15, True, None, 15, "x", None, "gadget"),
        ],
    )


class TestRecordsFilter:
    """records_filter restricts intervals to the matching records."""

    def test_filter_selects_only_matching_subtype(self, tmp_path: Path) -> None:
        """Only the filtered sub-type's records contribute interval rows."""
        emit_dir = _build_typed_emit(tmp_path)
        rows = _run(
            emit_dir,
            "item",
            frozenset({"status"}),
            {"prop__item_type": "widget"},
        )
        assert {r[_REC_ID] for r in rows} == {"r1"}
        assert len(rows) == 2

    def test_empty_filter_selects_all_records(self, tmp_path: Path) -> None:
        """An empty filter selects the whole kind (no restriction)."""
        emit_dir = _build_typed_emit(tmp_path)
        rows = _run(emit_dir, "item", frozenset({"status"}), {})
        assert {r[_REC_ID] for r in rows} == {"r1", "r2"}

    def test_filter_no_match_yields_no_rows(self, tmp_path: Path) -> None:
        """A filter value matching no record yields an empty relation."""
        emit_dir = _build_typed_emit(tmp_path)
        rows = _run(
            emit_dir,
            "item",
            frozenset({"status"}),
            {"prop__item_type": "gizmo"},
        )
        assert rows == []


# ---------------------------------------------------------------------------
# Duplicated rows add no version row
# ---------------------------------------------------------------------------

_DUP_HISTORY: list[tuple[Any, ...]] = [
    ("trunk", "item", "r1", "status", 10, "a"),
    ("trunk", "item", "r1", "score", 10, None),
    ("trunk", "item", "r1", "status", 20, "b"),
    ("trunk", "item", "r2", "status", 15, "x"),
    ("trunk", "item", "r2", "score", 15, None),
]
_DUP_RECORDS: list[tuple[Any, ...]] = [
    ("trunk", "r1", 10, True, None, 20, "b", None),
    ("trunk", "r2", 15, True, None, 15, "x", None),
]


def _version_keys(rows: list[tuple[Any, ...]]) -> list[tuple[Any, Any, Any]]:
    return [(r[_REC_ID], r[_VS], r[_TIE]) for r in rows]


def _subdir(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.mkdir()
    return path


class TestDuplicateRows:
    """An exact duplicate history row is a k = 2 tie (one zero-length version
    more); an exact duplicate records row adds no version row."""

    @pytest.mark.parametrize(
        "records_filter", [{}, {"prop__status": ["b", "x"]}], ids=["all", "filtered"]
    )
    @pytest.mark.nonconformant_emit(
        checks={"C22"},
        reason="a history row is doubled: the version it splits is the subject",
    )
    def test_duplicate_history_row_adds_a_zero_length_version(
        self, tmp_path: Path, records_filter: dict[str, str | list[str]]
    ) -> None:
        """A doubled history row gives the twin's rows with the doubled
        instant's version split in two: a zero-length version 1 and version 2
        to the next boundary, both carrying the doubled value (the design
        doc's § Mechanism 2, Versions: versions 1..k-1 at t run from t to t).

        The doubled row is a write defect (C22), so the emit is written
        unchecked through `_write_item_emit`.
        """
        twin = _run(
            _build_emit(
                _subdir(tmp_path, "twin"), _DUP_HISTORY, record_rows=_DUP_RECORDS
            ),
            "item",
            frozenset({"status", "score"}),
            records_filter,
        )
        dup = _write_item_emit(
            _subdir(tmp_path, "dup"),
            [*_DUP_HISTORY, _DUP_HISTORY[2]],
            record_rows=_DUP_RECORDS,
        )
        rows = _run(dup, "item", frozenset({"status", "score"}), records_filter)
        doubled = ("r1", 20)
        expected: list[tuple[Any, ...]] = []
        for row in twin:
            if (row[_REC_ID], row[_VS]) == doubled:
                assert row[_TIE] == 1
                props = row[_TIE + 1 :]
                expected += [(*doubled, 20, 1, *props), (*doubled, row[_VE], 2, *props)]
            else:
                expected.append(row)
        assert rows == expected
        assert len(set(_version_keys(rows))) == len(rows)

    @pytest.mark.parametrize(
        "records_filter", [{}, {"prop__status": ["b", "x"]}], ids=["all", "filtered"]
    )
    @pytest.mark.nonconformant_emit(
        checks={"C23"},
        reason="a records row is doubled: that it adds no version is the subject",
    )
    def test_duplicate_records_row_adds_no_version(
        self, tmp_path: Path, records_filter: dict[str, str | list[str]]
    ) -> None:
        """A doubled records row gives the twin's rows, one per version key.

        The doubled row (record_index included) is a write defect (C23), so
        the emit is written unchecked through `write_emit`.
        """
        twin = _run(
            _build_emit(
                _subdir(tmp_path, "twin"), _DUP_HISTORY, record_rows=_DUP_RECORDS
            ),
            "item",
            frozenset({"status", "score"}),
            records_filter,
        )
        indexed = [
            (*row[:6], record_index, *row[6:])
            for record_index, row in enumerate(_DUP_RECORDS)
        ]
        dup = _subdir(tmp_path, "dup")
        write_emit(
            dup,
            types=[listed_type("item", _RECORD_COLS)],
            rows={
                "records__item": listed_rows(_RECORD_COLS, [*indexed, indexed[0]]),
                "history": history_dicts(_DUP_HISTORY),
            },
            branches=[
                {
                    "fork_path": "trunk",
                    "parent": None,
                    "slice_at": 1000,
                    "replication": "",
                }
            ],
        )
        rows = _run(dup, "item", frozenset({"status", "score"}), records_filter)
        assert rows == twin
        assert len(set(_version_keys(rows))) == len(rows)

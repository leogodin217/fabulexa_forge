"""Tests for the conformance fixtures: the history-series emit and the old
negative variants (sprint 3 rebuilds both over the fixture builder).

Dogfoods the reader (open_emit, conformance) against the built fixtures.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fabulexa_forge.reader import conformance, open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader import Emit


def _records_table(emit: "Emit"):
    """Return the first records-category table from the emit's sidecar."""
    return next(t for t in emit.sidecar.tables() if t.category == "records")


class TestHistorySeries:
    """history_series carries multi-event series and is C1-C12 conformant."""

    def test_passes_all_conformance_checks(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """conformance.validate reports every check passing."""
        with open_emit(base_fixtures["history_series"]) as emit:
            report = conformance.validate(emit)
        assert report.ok, [r for r in report.results if not r.passed]

    def test_at_least_two_series_with_at_least_two_events(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """At least two distinct (kind, record_id, property) series each carry
        >= 2 history rows."""
        with open_emit(base_fixtures["history_series"]) as emit:
            rows = emit.query(
                "SELECT kind, record_id, property, COUNT(*) FROM history "
                "GROUP BY kind, record_id, property",
                (),
            )
        multi_event_series = [r for r in rows if r[3] >= 2]
        assert len(multi_event_series) >= 2

    def test_one_series_has_at_least_four_events(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """At least one series carries >= 4 history rows (a real freeze-cut range)."""
        with open_emit(base_fixtures["history_series"]) as emit:
            rows = emit.query(
                "SELECT kind, record_id, property, COUNT(*) FROM history "
                "GROUP BY kind, record_id, property",
                (),
            )
        assert any(r[3] >= 4 for r in rows)

    def test_at_least_one_event_past_slice_at(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """At least one history row's sim_time exceeds the branch's slice_at."""
        with open_emit(base_fixtures["history_series"]) as emit:
            slice_at = emit.sidecar.branches()[0].slice_at
            rows = emit.query(
                "SELECT sim_time FROM history WHERE sim_time > ?", (slice_at,)
            )
        assert len(rows) >= 1

    def test_sidecar_rows_match_table_contents(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """Every sidecar `rows` count matches the table's actual row count."""
        with open_emit(base_fixtures["history_series"]) as emit:
            for table in emit.sidecar.tables():
                actual = emit.query(f'SELECT COUNT(*) FROM "{table.name}"', ())[0][0]
                assert actual == table.rows, table.name


class TestNegativeFixturesOpen:
    """All non-version fixtures open without raising (structural floor is met)."""

    _NEGATIVE_NAMES = [
        "c4_wrong_history_type",
        "c5_prop_missing",
        "c5_missing_record_index",
        "c5_misplaced_record_index",
        "c5_prop_without_ref_index",
        "c5_ref_index_without_reference",
        "c5_ref_index_wrong_type",
        "c7_half_null_member",
        "c12_missing_kind",
        "c12_missing_subtype",
        "c12_subtype_domain_mismatch",
        "c13_broken_pairing",
        "c13_out_of_enum_class",
        "c13_missing_genesis",
        "c11_emptied_series",
        "wrong_version",
        "schema_mismatch",
        "history_duplicate_tick",
        "refs_dangling",
    ]

    @pytest.mark.parametrize(
        "name",
        [n for n in _NEGATIVE_NAMES if n != "wrong_version"],
    )
    def test_fixture_opens(self, name: str, base_fixtures: dict[str, Path]) -> None:
        """Each defective fixture opens successfully; validate (not open_emit) catches it."""
        with open_emit(base_fixtures[name]) as emit:
            assert emit.sidecar is not None

    def test_schema_mismatch_sidecar_declares_phantom_column(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """schema_mismatch: sidecar declares prop__phantom_column absent in DuckDB."""
        with open_emit(base_fixtures["schema_mismatch"]) as emit:
            records_table = _records_table(emit)
            col_names = [c.name for c in records_table.columns]
        assert "prop__phantom_column" in col_names

    def test_c5_prop_missing_sidecar_declares_prop_absent_in_db(
        self, base_fixtures: dict[str, Path]
    ) -> None:
        """c5_prop_missing: sidecar declares prop__name absent in DuckDB."""
        with open_emit(base_fixtures["c5_prop_missing"]) as emit:
            records_table = _records_table(emit)
            sidecar_cols = [c.name for c in records_table.columns]
            db_rows = emit.query(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'records__actor'",
                (),
            )
        db_col_names = [r[0] for r in db_rows]
        assert "prop__name" in sidecar_cols
        assert "prop__name" not in db_col_names

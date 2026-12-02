"""Tests for the history_series fixture the corrupter and recipe tests consume.

The fixture carries multi-event series for the freeze/cut operations; its
format-15 design belongs to the corrupters port, so these tests are ledgered
under `corrupters` until that port rebuilds it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from reader._fixtures_build import build_history_series

from fabulexa_forge.reader import conformance, open_emit

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def history_series(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The history_series emit, built once per module."""
    dest = tmp_path_factory.mktemp("history_series")
    build_history_series(dest)
    return dest


def _series_counts(emit_dir: Path) -> list[int]:
    """The history row count of every (kind, record_id, property) series."""
    with open_emit(emit_dir) as emit:
        rows = emit.query(
            "SELECT COUNT(*) FROM history GROUP BY kind, record_id, property", ()
        )
    return [r[0] for r in rows]


class TestHistorySeries:
    """history_series carries multi-event series and is conformant."""

    def test_passes_all_conformance_checks(self, history_series: Path) -> None:
        """conformance.validate reports every check passing."""
        with open_emit(history_series) as emit:
            report = conformance.validate(emit)
        assert report.ok, [r for r in report.results if not r.passed]

    def test_at_least_two_series_with_at_least_two_events(
        self, history_series: Path
    ) -> None:
        """At least two distinct (kind, record_id, property) series each carry
        >= 2 history rows."""
        assert len([n for n in _series_counts(history_series) if n >= 2]) >= 2

    def test_one_series_has_at_least_four_events(self, history_series: Path) -> None:
        """At least one series carries >= 4 history rows (a real freeze-cut range)."""
        assert any(n >= 4 for n in _series_counts(history_series))

    def test_at_least_one_event_past_slice_at(self, history_series: Path) -> None:
        """At least one history row's sim_time exceeds the branch's slice_at."""
        with open_emit(history_series) as emit:
            slice_at = emit.sidecar.branches()[0].slice_at
            rows = emit.query(
                "SELECT sim_time FROM history WHERE sim_time > ?", (slice_at,)
            )
        assert len(rows) >= 1

    def test_sidecar_rows_match_table_contents(self, history_series: Path) -> None:
        """Every sidecar `rows` count matches the table's actual row count."""
        with open_emit(history_series) as emit:
            for table in emit.sidecar.tables():
                actual = emit.query(f'SELECT COUNT(*) FROM "{table.name}"', ())[0][0]
                assert actual == table.rows, table.name

"""Tests for the `_fold_emits` scaffold's `creation_seeds`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.conformant import failing_checks
from _support.emit_rows import history_row

from ._fold_emits import (
    INTERLEAVED,
    creation_seeds,
    fold_type,
    record_row,
    write_fold_emit,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_one_seed_per_record_per_property_at_its_own_creation() -> None:
    """Each record gets one row per named property at its created_sim_time,
    carrying the caller's value, record by record in `values` order."""
    # Arrange
    records = [("rec-a", 0), ("rec-b", 40)]
    values = {"alpha": "open", "gamma": None}

    # Act
    seeds = creation_seeds("ticket", records, values)

    # Assert
    assert seeds == [
        history_row("ticket", "rec-a", "alpha", 0, "open"),
        history_row("ticket", "rec-a", "gamma", 0, None),
        history_row("ticket", "rec-b", "alpha", 40, "open"),
        history_row("ticket", "rec-b", "gamma", 40, None),
    ]


def test_seeded_fold_emit_is_conformant(tmp_path: Path) -> None:
    """Records created at distinct instants, their tracked cells backed only by
    their creation seeds, make an emit that fails no conformance check."""
    # Arrange
    records = [("rec-a", 0), ("rec-b", 40)]
    record_rows = [
        record_row(
            record_id,
            created=created,
            last_mutation=created,
            record_index=index,
            props={"alpha": "open", "beta": "low", "gamma": "red"},
        )
        for index, (record_id, created) in enumerate(records)
    ]
    seeds = creation_seeds("ticket", records, {"alpha": "open", "gamma": "red"})

    # Act
    emit_dir = write_fold_emit(
        tmp_path, fold_type("ticket", INTERLEAVED), record_rows, seeds
    )

    # Assert
    assert failing_checks(emit_dir) == set()

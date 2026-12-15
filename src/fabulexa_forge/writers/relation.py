"""Shared writer fact: what one relation write materialized.

Both writers (`writers/csv.py`, `writers/duckdb.py`) report it, its column
types the ones the written query gives (`CarriedTable.types`).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WrittenRelation:
    """What one relation write materialized: rows written and the
    (name, type-text) column pairs of the written relation.

    `row_count` is the invocation's written rows even on windowed paths
    (None-for-windowed is a report-assembly decision, not a writer fact).
    """

    row_count: int
    columns: tuple[tuple[str, str], ...]

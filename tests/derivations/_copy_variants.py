"""Spanning variants that repeat customer `k01`, shared by the copy-order tests.

`test_copy_rank.py` ranks these copies through `build_copy_rank_sql`;
`playback/test_copy_order.py` plays the same variants through tier 1. Each
Defect is applied through the spanning builder's Defect hook: a copy whose
`prop__segment` (LEADING_SEGMENT) sorts before the original's
(ORIGINAL_SEGMENT), physically after the original or before it, and three
copies, two identical. `write_variants` writes one spanning emit per variant.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.sidecar_builder import Defect
from _support.spanning import write_spanning

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

REPEATED = "k01"
"""The record_id every variant repeats."""

ORIGINAL_SEGMENT = "retail"
"""k01's `prop__segment` in the spanning fixture."""

LEADING_SEGMENT = "business"
"""A copy's `prop__segment` that sorts before ORIGINAL_SEGMENT."""

RECORDS = '"records__customer"'
"""The repeated kind's records table, quoted."""

K01 = "\"record_id\" = 'k01'"
"""The predicate selecting REPEATED's rows."""


def _insert_segment_copy(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert one copy of k01's row whose prop__segment is LEADING_SEGMENT."""
    conn.execute(
        f"INSERT INTO {RECORDS} SELECT * REPLACE"
        f" ('{LEADING_SEGMENT}' AS \"prop__segment\") FROM {RECORDS} WHERE {K01}"
    )


def _segment_copy_before(conn: duckdb.DuckDBPyConnection) -> None:
    """Rewrite k01's rows so the LEADING_SEGMENT copy is physically first."""
    conn.execute(f"CREATE TEMP TABLE _k01 AS SELECT * FROM {RECORDS} WHERE {K01}")
    conn.execute(f"DELETE FROM {RECORDS} WHERE {K01}")
    conn.execute(
        f"INSERT INTO {RECORDS} SELECT * REPLACE"
        f" ('{LEADING_SEGMENT}' AS \"prop__segment\") FROM _k01"
    )
    conn.execute(f"INSERT INTO {RECORDS} SELECT * FROM _k01")
    conn.execute("DROP TABLE _k01")


def _three_copies(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert an exact copy of k01's row, then a LEADING_SEGMENT copy."""
    conn.execute(f"INSERT INTO {RECORDS} SELECT * FROM {RECORDS} WHERE {K01}")
    conn.execute(
        f"INSERT INTO {RECORDS} SELECT * REPLACE"
        f" ('{LEADING_SEGMENT}' AS \"prop__segment\") FROM {RECORDS}"
        f" WHERE {K01} AND \"prop__segment\" = '{ORIGINAL_SEGMENT}' LIMIT 1"
    )


SEGMENT_COPY_AFTER = Defect(name="segment_copy_after", database=_insert_segment_copy)
"""A copy of k01 whose segment sorts first, physically after the original."""

SEGMENT_COPY_BEFORE = Defect(name="segment_copy_before", database=_segment_copy_before)
"""A copy of k01 whose segment sorts first, physically before the original."""

THREE_K01_COPIES = Defect(name="three_k01_copies", database=_three_copies)
"""Three k01 rows: the original, an exact copy, and a LEADING_SEGMENT copy."""


def write_variants(root: Path, variants: dict[str, Defect | None]) -> dict[str, Path]:
    """Write one spanning emit per named variant under root."""
    emits: dict[str, Path] = {}
    for name, defect in variants.items():
        dest = root / name
        dest.mkdir()
        write_spanning(dest, defect)
        emits[name] = dest
    return emits

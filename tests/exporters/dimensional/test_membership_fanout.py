"""The membership edge: one row per (owner, member), in first-join order.

A `via: membership` FK on a records grain LEFT JOINs the membership edge
(`build_membership_edge_sql`); an owner holding one member in several
membership rows (a rejoin) yields that member once, carrying its least
`join_index`, while distinct members still fan the grain row out (dimensional.md,
Decision 16; Claim 26). The fixture and config: `_support/fanout_emit.py`.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.dimensional_export import export_dimensional_tables
from _support.fanout_emit import (
    FANOUT_CONFIG,
    PRODUCT_MEMBERS,
    PRODUCT_TEAMS,
    write_fanout_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    from _support.dimensional_export import DimensionalTables

#: fact_lead's rows when the edge was one row per (owner, join_index).
_ONE_PER_ROW_LEAD = [
    ("t01", "p001"),
    ("t01", "p001"),
    ("t02", "p001"),
    ("t02", "p002"),
    ("t03", "p003"),
    ("t03", "p001"),
    ("t03", "p003"),
    ("t04", None),
]

#: fact_lead_coach's rows when the edge was one row per (owner, join_index):
#: the product of each owner's lead rows and coach rows.
_ONE_PER_ROW_LEAD_COACH = [
    *[("t01", "p001", "p002")] * 4,
    ("t02", "p001", None),
    ("t02", "p002", None),
    ("t03", "p003", "p001"),
    ("t03", "p001", "p001"),
    ("t03", "p003", "p001"),
    ("t04", None, None),
]


@pytest.fixture(scope="module")
def tables(tmp_path_factory: pytest.TempPathFactory) -> DimensionalTables:
    """The fixture's dimensional export, compiled once per module."""
    dest = tmp_path_factory.mktemp("fanout")
    write_fanout_emit(dest)
    return export_dimensional_tables(dest, yaml.safe_load(FANOUT_CONFIG))


def _values(tables: DimensionalTables, table: str) -> list[tuple[object, ...]]:
    """`table`'s rows as value tuples, in delivery order."""
    return [tuple(row.values()) for row in tables.rows[table]]


def test_one_row_per_owner_member(tables: DimensionalTables) -> None:
    """One edge: 8 -> 6 (t01 2 -> 1, t03 3 -> 2); two edges: 10 -> 6, the
    product shrinking (t01 4 -> 1, t03 3 -> 2).

    Guards against: one row per owner (4 and 4 rows); no collapse per member (8
    and 10)."""
    counts = (len(tables.rows["fact_lead"]), len(tables.rows["fact_lead_coach"]))
    assert (len(_ONE_PER_ROW_LEAD), len(_ONE_PER_ROW_LEAD_COACH)) == (8, 10)
    assert counts == (6, 6)


@pytest.mark.parametrize(
    ("table", "one_per_row"),
    [
        pytest.param("fact_lead", _ONE_PER_ROW_LEAD, id="one_edge"),
        pytest.param("fact_lead_coach", _ONE_PER_ROW_LEAD_COACH, id="two_edges"),
    ],
)
def test_kept_rows_are_the_distinct_rows(
    tables: DimensionalTables,
    table: str,
    one_per_row: list[tuple[object, ...]],
) -> None:
    """The collapse changes no FK value: the kept rows are the distinct rows
    of the one-row-per-join_index edge, each once (both set differences
    empty)."""
    kept = _values(tables, table)
    assert set(one_per_row) - set(kept) == set()
    assert set(kept) - set(one_per_row) == set()
    assert len(kept) == len(set(kept))


def test_distinct_members_in_first_join_order(tables: DimensionalTables) -> None:
    """t03 delivers p003 (first joined at join_index 0) before p001 (1); its
    second p003 row (2) adds nothing."""
    assert _values(tables, "fact_lead") == [
        ("t01", "p001"),
        ("t02", "p001"),
        ("t02", "p002"),
        ("t03", "p003"),
        ("t03", "p001"),
        ("t04", None),
    ]


def test_fanned_dimension_key_is_unique(tables: DimensionalTables) -> None:
    """A records-grain dimension whose edge holds one coach per team in
    several rows (t01's p002 twice) no longer repeats its key."""
    assert _values(tables, "dim_team") == [
        ("t01", "p002"),
        ("t02", None),
        ("t03", "p001"),
        ("t04", None),
    ]


def test_point_in_time_fk_at_most_one_row_per_grain_row(
    tables: DimensionalTables,
) -> None:
    """At T=1 p001 is held by t01 (its second hold, after [0, 1)) and by t03;
    the point-in-time FK yields one row per person, the least owner among
    the latest joins."""
    assert _values(tables, "fact_person_team") == [
        ("p001", "t01"),
        ("p002", "t02"),
        ("p003", None),
    ]


def test_two_repeating_edges_yield_the_distinct_product(tmp_path: Path) -> None:
    """t05's lead edge holds 3 rows naming 2 members, its coach edge 3 rows
    naming 2: the one-row-per-join_index edges multiplied to 3 x 3 = 9 rows,
    the distinct members multiply to 2 x 2 = 4, each lead in first-join order
    crossed with each coach in first-join order.

    Guards against: no collapse per member (the 9 rows of the product)."""
    write_fanout_emit(tmp_path, PRODUCT_MEMBERS, PRODUCT_TEAMS)
    tables = export_dimensional_tables(tmp_path, yaml.safe_load(FANOUT_CONFIG))
    rows = _values(tables, "fact_lead_coach")
    k = Counter(role for _team, _member, role in PRODUCT_MEMBERS)
    m = Counter(role for _member, role in {row[1:] for row in PRODUCT_MEMBERS})

    assert (k["lead"] * k["coach"], m["lead"] * m["coach"]) == (9, 4)
    assert len(rows) == 4
    assert rows == [
        ("t05", "p001", "p003"),
        ("t05", "p001", "p001"),
        ("t05", "p002", "p003"),
        ("t05", "p002", "p001"),
    ]

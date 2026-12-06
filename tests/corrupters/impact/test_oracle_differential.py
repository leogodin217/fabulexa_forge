"""Claim 6: each oracle's verdict equals `validate`'s.

Every emit is driven with its whole-emit draft set (one probe draft per cell,
before equal to after), so every subject is reached; the set of checks the
oracles declare must then equal the set of the seven checks `validate` fails.
The cases are the passing spanning fixture, every spanning variant failing one
of the seven checks, two row defects for the checks no spanning variant breaks
directly (C10, C16), and tied `history` series carrying a NULL value (C6's
`value DESC` tie-break against a NULL anchor or records cell).

A variant whose defect edits `base.json` alone writes no row an act can
reach: it is out of every oracle's domain and listed in `SIDECAR_ONLY`, never
skipped silently.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    Defect,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)
from reader._fixtures_build import build_spanning, build_spanning_variant
from reader._spanning_variants import SPANNING_VARIANTS, SpanningVariant

from ._working import CODES, verdicts

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    import duckdb

SIDECAR_ONLY = frozenset(
    {
        "c9_pinned_type_without_table",
        "c13_attribute_on_origin",
        "c13_attribute_on_origin_number",
        "c13_attribute_on_ref_kind",
        "c13_attribute_on_ref_index",
        "c13_attribute_on_join_index",
    }
)
"""Variants failing one of the seven checks through the sidecar alone: no act
reaches them (out of scope)."""

_RELEVANT = tuple(v for v in SPANNING_VARIANTS if v.fails & CODES)
_REACHABLE = tuple(v for v in _RELEVANT if v.defect.name not in SIDECAR_ONLY)


def _execute(conn: duckdb.DuckDBPyConnection, statements: Sequence[str]) -> None:
    for statement in statements:
        conn.execute(statement)


def _row_variant(name: str, statement: str, fails: str) -> SpanningVariant:
    """A spanning variant breaking one check by one UPDATE of its rows."""
    return SpanningVariant(
        defect=Defect(name=name, database=partial(_execute, statements=(statement,))),
        clause=name,
        fails=frozenset({fails}),
    )


_ROW_VARIANTS = (
    _row_variant(
        "c10_holder_interval_backwards",
        "UPDATE membership__ward__capacity__holders SET left_sim_time = 10"
        " WHERE join_index = 1",
        "C10",
    ),
    _row_variant(
        "c10_holder_names_no_record",
        "UPDATE membership__ward__capacity__holders SET member__holder__id = 'a99'"
        " WHERE join_index = 0",
        "C10",
    ),
    _row_variant(
        "c16_queue_serves_outside_domain",
        "UPDATE records__engine__queue SET prop__serves = 'x' WHERE record_id = 'c01'",
        "C16",
    ),
)


def _item_type() -> TypeDecl:
    return TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )


def build_tied_series(
    dest: Path, *, values: Sequence[str | None], records: str | None
) -> None:
    """One `item` record whose `status` series holds `values` all at its
    genesis tick 0, its records cell `records`."""
    write_emit(
        dest,
        types=(_item_type(),),
        rows={
            "records__item": [
                {
                    **structural_row("i0", 0, 0, 0, "listed", None),
                    "prop__status": records,
                }
            ],
            "history": [history_row("item", "i0", "status", 0, v) for v in values],
        },
    )


_TIED_SERIES: tuple[tuple[str, Sequence[str | None], str | None], ...] = (
    ("tie_null_records_value", ("x", None), "x"),
    ("tie_null_records_null", ("x", None), None),
    ("tie_null_records_other", ("x", None), "y"),
    ("null_only_records_null", (None,), None),
    ("null_only_records_value", (None,), "x"),
)
"""(name, the tied values at tick 0, the records cell)."""


def _cases() -> list[object]:
    """(builder, the seven checks `validate` must fail, or None where the
    case's own test pins it)."""
    cases: list[object] = [
        pytest.param(build_spanning, frozenset(), id="spanning_passing")
    ]
    cases.extend(
        pytest.param(
            partial(build_spanning_variant, variant=v),
            v.fails & CODES,
            id=v.defect.name,
        )
        for v in (*_REACHABLE, *_ROW_VARIANTS)
    )
    cases.extend(
        pytest.param(
            partial(build_tied_series, values=values, records=records), None, id=name
        )
        for name, values, records in _TIED_SERIES
    )
    return cases


@pytest.mark.parametrize(("build", "expected"), _cases())
def test_oracle_verdict_equals_validate(
    tmp_path: Path,
    build: Callable[[Path], None],
    expected: frozenset[str] | None,
) -> None:
    """The checks the oracles declare are exactly the seven `validate` fails;
    a variant fails its named checks, so failing verdicts are decided too."""
    build(tmp_path)

    failing, declared = verdicts(tmp_path)

    assert declared == failing
    if expected is not None:
        assert failing == expected


def test_tied_series_cover_both_c6_verdicts(tmp_path: Path) -> None:
    """The tied-NULL series include a C6 pass and a C6 fail under validate."""
    c6_verdicts = set()
    for name, values, records in _TIED_SERIES:
        dest = tmp_path / name
        dest.mkdir()
        build_tied_series(dest, values=values, records=records)
        failing, _declared = verdicts(dest)
        c6_verdicts.add("C6" in failing)

    assert c6_verdicts == {True, False}


def test_sidecar_only_variants_are_exactly_those_no_act_reaches() -> None:
    """The out-of-scope list names exactly the variants failing one of the
    seven checks whose defect writes no row: a new variant must be placed."""
    sidecar_only = {v.defect.name for v in _RELEVANT if v.defect.database is None}

    assert sidecar_only == SIDECAR_ONLY

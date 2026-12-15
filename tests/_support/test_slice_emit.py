"""`slice_emit` rolls a tracked reference's identity columns back with its value.

Judged by the conformance checks that bind the three: C6 (value against
history), C7 (NULL together) and C17 (the index is the named record's).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from recipes._pathway_fixture import build_pathway_emit
from recipes._recipe_fixture import DAY, HOUR

from _support.slice_emit import slice_emit
from _support.spanning import write_spanning
from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_REFERENCE_CHECKS = frozenset({"C6", "C7", "C17"})


def _sliced_rows(
    src: Path, dest: Path, at_sim_time: int, query: str
) -> list[dict[str, object]]:
    """`query`'s rows over `src` sliced at `at_sim_time`, whose references must
    pass `_REFERENCE_CHECKS` with nothing skipped."""
    with open_emit(slice_emit(src, dest, at_sim_time)) as emit:
        results = [r for r in validate(emit).results if r.check in _REFERENCE_CHECKS]
        rows: list[dict[str, object]] = emit.query_typed(query, ()).data.to_pylist()
    assert {r.check for r in results} == _REFERENCE_CHECKS
    assert [(r.check, r.messages, r.skips) for r in results] == [
        (r.check, (), ()) for r in results
    ]
    return rows


@pytest.mark.parametrize(
    ("at_sim_time", "wards"),
    [
        (DAY, {"p001": (None, None), "p003": (None, None)}),
        (
            2 * DAY - 1,
            {"p001": ("w001", 0), "p002": (None, None), "p003": ("w001", 0)},
        ),
        (
            2 * DAY + 12 * HOUR,
            {"p001": ("w002", 1), "p002": (None, None), "p003": ("w001", 0)},
        ),
        (
            3 * DAY,
            {"p001": ("w002", 1), "p002": (None, None), "p003": (None, None)},
        ),
    ],
)
def test_tracked_reference_index_follows_its_value(
    at_sim_time: int, wards: dict[str, tuple[str | None, int | None]], tmp_path: Path
) -> None:
    """Each pathway patient's `ref_index__ward` is the index of the ward it was
    on at the cutoff, not at the tape's end."""
    build_pathway_emit(tmp_path / "emit")

    rows = _sliced_rows(
        tmp_path / "emit",
        tmp_path / "sliced",
        at_sim_time,
        "SELECT record_id, prop__ward, ref_index__ward FROM records__patient",
    )

    assert {
        row["record_id"]: (row["prop__ward"], row["ref_index__ward"]) for row in rows
    } == wards


@pytest.mark.parametrize(
    ("at_sim_time", "head"),
    [
        (15, (None, None, None)),
        (50, ("order", "o03", 1)),
        (60, ("customer", "k02", 1)),
    ],
)
def test_tracked_any_kind_reference_follows_its_value(
    at_sim_time: int, head: tuple[str | None, str | None, int | None], tmp_path: Path
) -> None:
    """The spanning queue q02's `head` names, at the cutoff, the kind, id and
    index its history gives, never the `<kind>:<id>` text."""
    (tmp_path / "emit").mkdir()
    write_spanning(tmp_path / "emit", None)

    (row,) = _sliced_rows(
        tmp_path / "emit",
        tmp_path / "sliced",
        at_sim_time,
        "SELECT ref_kind__head, prop__head, ref_index__head"
        " FROM records__engine__queue WHERE record_id = 'q02'",
    )

    assert tuple(row.values()) == head

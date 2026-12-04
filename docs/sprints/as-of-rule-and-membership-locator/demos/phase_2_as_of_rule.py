#!/usr/bin/env python
"""
Demo: one as-of rule — on a tied emit built in both insertion orders, the
truncated presenter, state-at (horizon + 1), row-state-events and the SCD-2
version give the same answer for r1 and r2 at t1, m and t2: a tied property
reads the least tied value, a non-NULL value beats NULL, and a NULL history
row is carried as NULL.
Sprint: as-of-rule-and-membership-locator
Phase: 2

The tied emit is deliberately non-conformant: r1 carries two history rows on
`a` and two on `b` at t1 (one per record, property and instant is the
contract's shape) and a NULL row on `a` at t2 after creation. The demo prints
the failing C1–C20 checks; none of them covers a same-instant tie, so the
validator passes it.

Run from the repo root:
    uv run python \
        docs/sprints/as-of-rule-and-membership-locator/demos/phase_2_as_of_rule.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.derivations.row_state_events import (  # noqa: E402
    build_row_state_events_sql,
)
from fabulexa_forge.derivations.state_at import build_state_at_sql  # noqa: E402
from fabulexa_forge.derivations.truncated_tape import (  # noqa: E402
    build_truncated_records_sql,
)
from fabulexa_forge.derivations.versioned_intervals import (  # noqa: E402
    build_versioned_intervals_sql,
)
from fabulexa_forge.reader.conformance import validate  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.reader.emit import Emit

# The emit's scenario: no export config is involved, so the "sample config" is
# the tied emit itself — kind `item`, tracked `a` and `b`.
SAMPLE_CONFIG = """
kind: item
tracked: [a, b]
instants: {created: 10, t1: 20, m: 25, t2: 30}
r1: seeded a=p, b=NULL at 10; a tied {y, x} and b tied {NULL, q} at 20; a=NULL at 30
r2: conformant; seeded a=m, b=n at 10; a=k at 25
"""

_KIND = "item"
_PROPS = frozenset({"a", "b"})
_CREATED, _T1, _M, _T2 = 10, 20, 25, 30
_INSTANTS = {"t1": _T1, "m": _M, "t2": _T2}

_ITEM = TypeDecl(
    name=_KIND,
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__a", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__b", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)

_SEEDS = [
    history_row(_KIND, "r1", "a", _CREATED, "p"),
    history_row(_KIND, "r1", "b", _CREATED, None),
    history_row(_KIND, "r2", "a", _CREATED, "m"),
    history_row(_KIND, "r2", "b", _CREATED, "n"),
]
_TIED = [
    history_row(_KIND, "r1", "a", _T1, "y"),
    history_row(_KIND, "r1", "a", _T1, "x"),
    history_row(_KIND, "r1", "b", _T1, None),
    history_row(_KIND, "r1", "b", _T1, "q"),
]
_LATER = [
    history_row(_KIND, "r2", "a", _M, "k"),
    history_row(_KIND, "r1", "a", _T2, None),
]

#: (record_id, instant) -> (a, b), per the doc's as-of rule.
_EXPECTED = {
    ("r1", "t1"): ("x", "q"),
    ("r1", "m"): ("x", "q"),
    ("r1", "t2"): (None, "q"),
    ("r2", "t1"): ("m", "n"),
    ("r2", "m"): ("k", "n"),
    ("r2", "t2"): ("k", "n"),
}

Answers = dict[tuple[str, str], tuple[object, object]]


def _write_tied_emit(emit_dir: Path, tied: list[dict[str, object]]) -> Path:
    """The tied emit, its tied rows written in the given insertion order."""
    write_emit(
        emit_dir,
        types=[_ITEM],
        rows={
            "records__item": [
                {
                    **structural_row("r1", 0, _CREATED, _T2, "listed", None),
                    "prop__a": None,
                    "prop__b": "q",
                },
                {
                    **structural_row("r2", 1, _CREATED, _M, "listed", None),
                    "prop__a": "k",
                    "prop__b": "n",
                },
            ],
            "history": [*_SEEDS, *tied, *_LATER],
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""}
        ],
    )
    return emit_dir


def _ab(emit: Emit, sql: str) -> dict[str, tuple[object, object]]:
    """record_id -> (prop__a, prop__b) of a one-row-per-record SELECT."""
    rows = emit.query(f'SELECT "record_id", "prop__a", "prop__b" FROM ({sql})', ())
    return {str(row[0]): (row[1], row[2]) for row in rows}


def _ab_as_of(
    emit: Emit, sql: str, time_column: str, at: int
) -> dict[str, tuple[object, object]]:
    """record_id -> (prop__a, prop__b) of each record's latest row at or before at."""
    rows = emit.query(
        f'SELECT "record_id", "prop__a", "prop__b" FROM ({sql})'
        f' WHERE "{time_column}" <= {at}'
        f' QUALIFY ROW_NUMBER() OVER (PARTITION BY "record_id"'
        f' ORDER BY "{time_column}" DESC) = 1',
        (),
    )
    return {str(row[0]): (row[1], row[2]) for row in rows}


def _readers(emit_dir: Path) -> dict[str, Answers]:
    """Each reader's (record_id, instant) -> (a, b) answers on one emit."""
    answers: dict[str, Answers] = {
        "truncated": {},
        "state_at": {},
        "row_state": {},
        "scd2": {},
    }
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        failing = [r.check for r in validate(emit).results if not r.passed]
        print(f"  failing conformance checks: {failing or 'none'}")
        events_sql = build_row_state_events_sql(sidecar, "trunk", _KIND, _PROPS, _PROPS)
        events_sql = f"SELECT * FROM ({events_sql}) WHERE \"op\" <> 'd'"
        versions_sql = build_versioned_intervals_sql(
            sidecar, "trunk", _KIND, _PROPS, {}
        )
        for label, at in _INSTANTS.items():
            per_reader = {
                "truncated": _ab(
                    emit, build_truncated_records_sql(sidecar, "trunk", _KIND, at)
                ),
                "state_at": _ab(
                    emit, build_state_at_sql(sidecar, "trunk", _KIND, _PROPS, at + 1)
                ),
                "row_state": _ab_as_of(emit, events_sql, "event_sim_time", at),
                "scd2": _ab_as_of(emit, versions_sql, "version_start", at),
            }
            for reader, by_record in per_reader.items():
                for record_id, value in by_record.items():
                    answers[reader][(record_id, label)] = value
    return answers


def _print_side_by_side(answers: dict[str, Answers]) -> None:
    print(f"\n  {'record@t':<10}" + "".join(f"{r:<16}" for r in answers))
    for key in _EXPECTED:
        cells = "".join(f"{answers[r].get(key)!s:<16}" for r in answers)
        print(f"  {key[0] + '@' + key[1]:<10}{cells}")


def main() -> int:
    """Build the tied emit both ways round and check the four readers agree."""
    orders = {"tied rows as written": _TIED, "tied rows reversed": _TIED[::-1]}
    results: dict[str, dict[str, Answers]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for index, (order, tied) in enumerate(orders.items()):
            emit_dir = Path(tmp) / f"emit{index}"
            emit_dir.mkdir()
            print(f"== {order}")
            results[order] = _readers(_write_tied_emit(emit_dir, tied))
            _print_side_by_side(results[order])

    for order, answers in results.items():
        for reader, got in answers.items():
            if got != _EXPECTED:
                print(f"FAIL: {reader} ({order}) {got} != {_EXPECTED}")
                return 1
    print(
        "\nSUCCESS: in both insertion orders the truncated presenter, state-at,"
        " row-state-events and the SCD-2 version agree: r1 a = 'x' (least tied)"
        " at t1, b = 'q' (non-NULL beats NULL), a = NULL at t2"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

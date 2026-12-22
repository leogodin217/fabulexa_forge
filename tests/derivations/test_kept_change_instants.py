"""The instants at which a property published by key changes
(`build_tie_counts_sql` under `kept_keys`), and the tape's-end comparison of
its cell (`build_tape_end_disagreement_sql`).

Each record of the emit is one case: its `payload` series, compared by the key
`n` alone, and the instants that are left with their row counts. Rows tied at
one instant break the contract's one row per series instant; a tie's winner is
its least non-NULL text.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import history_row
from _support.sidecar_builder import Defect

from fabulexa_forge.derivations.properties import build_tie_counts_sql
from fabulexa_forge.derivations.tape_end import build_tape_end_disagreement_sql
from fabulexa_forge.reader.emit import open_emit

from ._fold_emits import fold_type, record_row, tracked, write_fold_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

KIND = "widget"
KEEP = {"payload": ("n",)}

Series = list[tuple[int, str | None]]
"""(instant, text) per history row."""

A1, B1 = '{"s":"a","n":1}', '{"s":"b","n":1}'
A2, B2 = '{"s":"a","n":2}', '{"s":"b","n":2}'
EMPTY, OTHER_EMPTY = '{"s":"a"}', '{"s":"b"}'

_CASES: dict[str, tuple[Series, list[tuple[int, int]]]] = {
    "hidden": ([(0, A1), (5, B1)], [(0, 1)]),
    "visible": ([(0, A1), (5, B2)], [(0, 1), (5, 1)]),
    "back-to-an-earlier-value": (
        [(0, A1), (5, A2), (9, B1)],
        [(0, 1), (5, 1), (9, 1)],
    ),
    "hidden-after-hidden": ([(0, A1), (5, B1), (9, A1)], [(0, 1)]),
    "visible-after-hidden": ([(0, A1), (5, B1), (9, B2)], [(0, 1), (9, 1)]),
    "tie-all-hidden": ([(0, A1), (5, B1), (5, A1)], [(0, 1)]),
    "tie-one-visible": ([(0, A1), (5, B1), (5, B2), (5, A1)], [(0, 1), (5, 3)]),
    "tie-all-visible": ([(0, A1), (5, A2), (5, B2)], [(0, 1), (5, 2)]),
    "tie-on-the-first": ([(0, A1), (0, B1), (5, A1)], [(0, 2)]),
    "tie-winner-stands": (
        # A2 is the least text at 5, so 2 stands before 9 and not 1.
        [(0, A1), (5, A2), (5, B1), (9, B2)],
        [(0, 1), (5, 2)],
    ),
    "tie-loser-does-not-stand": (
        [(0, A1), (5, A2), (5, B1), (9, B1)],
        [(0, 1), (5, 2), (9, 1)],
    ),
    "null-to-object": ([(0, None), (5, EMPTY)], [(0, 1), (5, 1)]),
    "object-to-null": ([(0, EMPTY), (5, None)], [(0, 1), (5, 1)]),
    "null-to-null": ([(0, None), (5, None)], [(0, 1)]),
    "tie-of-nulls-after-null": ([(0, None), (5, None), (5, None)], [(0, 1)]),
    "tie-of-null-and-the-standing-text": (
        [(0, A1), (5, None), (5, B1)],
        [(0, 1), (5, 2)],
    ),
    "tie-of-null-and-object-after-null": (
        [(0, None), (5, None), (5, EMPTY)],
        [(0, 1), (5, 2)],
    ),
    "no-kept-key-either-side": ([(0, EMPTY), (5, OTHER_EMPTY)], [(0, 1)]),
    "not-an-object": (
        [(0, "s=a"), (5, "s=b"), (9, "s=b"), (12, "[1]"), (15, EMPTY)],
        [(0, 1), (5, 1), (12, 1), (15, 1)],
    ),
}
"""Case, its record's id -> (its series, its change instants)."""


def _last_text(series: Series) -> str | None:
    """The cell that agrees with `series`: its text at the last instant, of tied
    ones the greatest, as C6 reads it."""
    last = max(instant for instant, _ in series)
    tied = [text for instant, text in series if instant == last and text is not None]
    return max(tied, default=None)


def _write_records(
    dest: Path, records: Mapping[str, Mapping[str, Series]], properties: Sequence[str]
) -> Path:
    """One widget per entry, with each property's series and the cell it ends on;
    written as a defect, for tied and repeated texts are the subject (C22)."""
    return write_fold_emit(
        dest,
        fold_type(KIND, [tracked(prop) for prop in properties]),
        [
            record_row(
                record,
                created=0,
                last_mutation=max(t for rows in series.values() for t, _ in rows),
                record_index=index,
                props={prop: _last_text(series[prop]) for prop in properties},
            )
            for index, (record, series) in enumerate(records.items())
        ],
        [
            history_row(KIND, record, prop, instant, text)
            for record, series in records.items()
            for prop, rows in series.items()
            for instant, text in rows
        ],
        defect=Defect("tied or repeated texts"),
    )


def _instants(
    emit_dir: Path,
    properties: Sequence[str],
    kept_keys: Mapping[str, tuple[str, ...]],
) -> dict[str, list[tuple[int, int]]]:
    """Record -> its (instant, tie count) pairs, by instant."""
    sql = build_tie_counts_sql("trunk", KIND, properties, kept_keys=kept_keys)
    found: dict[str, list[tuple[int, int]]] = {}
    with open_emit(emit_dir) as emit:
        for record, instant, count in sorted(emit.query(sql, ())):
            found.setdefault(str(record), []).append(
                (int(str(instant)), int(str(count)))
            )
    return found


@pytest.fixture(scope="module")
def cases_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The emit holding every case as a record."""
    records = {case: {"payload": series} for case, (series, _) in _CASES.items()}
    return _write_records(tmp_path_factory.mktemp("cases"), records, ["payload"])


@pytest.mark.parametrize("case", _CASES)
def test_kept_change_instants(cases_emit: Path, case: str) -> None:
    """An instant counts when some row tied there differs in kept text from
    the value standing before it, and then every tied row counts. The first
    one always does."""
    _, expected = _CASES[case]

    assert _instants(cases_emit, ["payload"], KEEP)[case] == expected


def test_every_instant_counts_without_kept_keys(cases_emit: Path) -> None:
    """An empty mapping counts every instant of every case, and each of its
    rows."""
    expected = {
        case: [
            (instant, sum(at == instant for at, _ in series))
            for instant in dict.fromkeys(at for at, _ in series)
        ]
        for case, (series, _) in _CASES.items()
    }

    assert _instants(cases_emit, ["payload"], {}) == expected


def test_two_kept_properties_beside_a_raw_one(tmp_path: Path) -> None:
    """Each kept property is compared by its own keys and the raw one by its
    text; an instant's count is the largest of the properties that change
    there."""
    records: dict[str, dict[str, Series]] = {
        "r1": {
            # by `n`: 0, 20 and 30; the tie at 10 is hidden
            "payload": [(0, A1), (10, A1), (10, B1), (20, B2), (30, A1), (30, B1)],
            # by `s`: 0 and 10
            "extra": [(0, A1), (10, B1), (20, B2)],
            # raw: 0, 30 and 40
            "status": [(0, "x"), (30, "y"), (40, "y")],
        }
    }
    emit_dir = _write_records(tmp_path, records, ["payload", "extra", "status"])
    kept_keys = {"payload": ("n",), "extra": ("s",)}

    everything = _instants(emit_dir, ["payload", "extra", "status"], kept_keys)
    raw_alone = _instants(emit_dir, ["status"], kept_keys)

    assert everything == {"r1": [(0, 1), (10, 1), (20, 1), (30, 2), (40, 1)]}
    assert raw_alone == {"r1": [(0, 1), (30, 1), (40, 1)]}


_CELLS: dict[str, tuple[str | None, str | None, bool]] = {
    "equal": (A1, A1, False),
    "left-out-key": (A1, B1, False),
    "kept-key": (A1, A2, True),
    "null-and-object": (None, EMPTY, True),
    "object-and-null": (EMPTY, None, True),
    "both-null": (None, None, False),
    "same-other-text": ("s=a", "s=a", False),
    "differing-other-text": ("s=a", "s=b", True),
    "other-text-and-object": ("s=a", EMPTY, True),
}
"""Case, its record's id -> (its one history value, its cell, whether they
disagree)."""


@pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="cells that disagree with their history are the subject",
)
def test_tape_end_compares_kept_text(tmp_path: Path) -> None:
    """A cell disagrees with its history when their kept texts differ; text
    that is not an object is compared as it is."""
    write_fold_emit(
        tmp_path,
        fold_type(KIND, [tracked("payload")]),
        [
            record_row(
                case,
                created=0,
                last_mutation=0,
                record_index=index,
                props={"payload": cell},
            )
            for index, (case, (_, cell, _)) in enumerate(_CELLS.items())
        ],
        [
            history_row(KIND, case, "payload", 0, text)
            for case, (text, _, _) in _CELLS.items()
        ],
    )
    with open_emit(tmp_path) as emit:
        sql = build_tape_end_disagreement_sql(
            emit.sidecar, "trunk", KIND, ["payload"], 9999, kept_keys=KEEP
        )
        found = {str(record) for record, _ in emit.query(sql, ())}

    assert found == {case for case, (_, _, differs) in _CELLS.items() if differs}

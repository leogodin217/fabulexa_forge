"""The dimensional history-point and membership grains render a total row order.

Rows that tie on `record_id` (history at several instants, a hand-built
same-instant tie, a repeated membership `(record_id, join_index)` whose
copies differ) are written out of order, so a row order that is not total
would carry the insertion order into the output. Every export runs on a
multi-threaded emit connection (FABULEXA_FORGE_DUCKDB_THREADS, the reader's
thread cap), where DuckDB's parallel scan does not preserve insertion order
for unordered ties.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

_THREADS = 4
"""The emit connection's DuckDB thread count for every export here (> 1)."""


@pytest.fixture(autouse=True)
def _multi_threaded_emit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Open every emit with `_THREADS` DuckDB threads via the reader's cap."""
    monkeypatch.setenv("FABULEXA_FORGE_DUCKDB_THREADS", str(_THREADS))


_STATUS_DESCENDING = [
    ("u01", 50, "e"),
    ("u01", 40, "d"),
    ("u01", 30, "c"),
    ("u01", 20, "b"),
    ("u01", 10, "a"),
]
"""Five history rows of one record, written in descending `sim_time` order."""

_STATUS_TIED = [
    ("u01", 10, "a"),
    ("u01", 10, "b"),
    ("u01", 10, None),
    ("u01", 10, "c"),
    ("u01", 10, "b"),
]
"""A hand-built same-instant tie: five rows of one record at one instant."""

_SLOT = [("c01", 1)]
"""Roster w01's one slot, at join_index 0."""

_SLOTS_REPEATED = [("c02", 2), ("c01", 1)]
"""Two copies of roster w01's slot at join_index 0, differing on the member."""


def _write_order_emit(
    dest: Path,
    history: Sequence[tuple[str, int, str | None]],
    slots: Sequence[tuple[str, int]],
) -> None:
    """An emit with a tracked `unit.status` and a roster's `slots` membership.

    `history` rows are (record_id, sim_time, value) and `slots` rows are
    (member crew id, elem__priority), each written in the order given; every
    slot is w01's join_index 0, joined at 5. Unit u01 is created at its first
    history row's instant and holds its last one's value, the greatest of a tie.
    """
    created = min(sim_time for _, sim_time, _ in history)
    last = max(sim_time for _, sim_time, _ in history)
    status = max(
        value
        for _, sim_time, value in history
        if sim_time == last and value is not None
    )
    dest.mkdir()
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="unit",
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
            ),
            TypeDecl(
                name="crew",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__timetable_version",
                role="dimension",
                description="A shift roster",
                columns=(),
                element_columns={
                    "slots": (
                        *member_columns("crew", ("crew",)),
                        {"name": "elem__priority", "type": "BIGINT"},
                    )
                },
            ),
        ),
        rows={
            "records__unit": [
                {
                    **structural_row("u01", 0, created, last, "listed", None),
                    "prop__status": status,
                }
            ],
            "records__crew": [
                structural_row("c01", 0, 0, 0, "listed", None),
                structural_row("c02", 1, 0, 0, "listed", None),
            ],
            "records__engine__timetable_version": [
                structural_row("w01", 0, 0, 0, "engine", None)
            ],
            "history": [
                history_row("unit", record_id, "status", sim_time, value)
                for record_id, sim_time, value in history
            ],
            "membership__engine__timetable_version__slots": [
                membership_row(
                    "w01",
                    5,
                    None,
                    0,
                    {
                        "member__crew__kind": "crew",
                        "member__crew__id": crew_id,
                        "elem__priority": priority,
                    },
                )
                for crew_id, priority in slots
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )


_CONFIG = ExportConfig.model_validate(
    {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "fact_status",
                    "role": "fact",
                    "source": {
                        "grain": "history_point",
                        "kind": "unit",
                        "property": "status",
                    },
                    "key": ["unit_id", "changed_at"],
                    "columns": [
                        {"name": "unit_id", "from": "record_id"},
                        {"name": "changed_at", "from": "sim_time"},
                        {"name": "status", "from": "value"},
                    ],
                },
                {
                    "name": "fact_slot",
                    "role": "fact",
                    "source": {
                        "grain": "membership",
                        "kind": "engine__timetable_version",
                        "property": "slots",
                    },
                    "key": ["roster_id", "join_index"],
                    "columns": [
                        {"name": "roster_id", "from": "record_id"},
                        {"name": "join_index", "from": "join_index"},
                        {"name": "crew_id", "from": "member__crew__id"},
                        {"name": "priority", "from": "elem__priority"},
                    ],
                },
            ]
        },
    }
)


def _export_csv(emit_dir: Path, out: Path) -> dict[str, str]:
    """Export `_CONFIG` to CSV on a `_THREADS`-thread emit connection; return
    each table's CSV text by table name."""
    out.mkdir()
    with open_emit(emit_dir) as emit:
        assert emit.query("SELECT current_setting('threads')", ()) == [(_THREADS,)]
        export_dimensional(
            emit,
            _CONFIG,
            out,
            "csv",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    return {
        name: (out / f"{name}.csv").read_text() for name in ("fact_status", "fact_slot")
    }


def _csv_rows(text: str) -> list[list[str]]:
    """A CSV's data rows (header dropped), split on commas."""
    return [line.split(",") for line in text.splitlines()[1:]]


def test_history_point_renders_rows_ascending_by_sim_time(tmp_path: Path) -> None:
    """Five history rows of one record written in descending `sim_time` order
    render ascending."""
    _write_order_emit(tmp_path / "emit", _STATUS_DESCENDING, _SLOT)

    csv = _export_csv(tmp_path / "emit", tmp_path / "out")

    assert _csv_rows(csv["fact_status"]) == [
        ["u01", "10", "a"],
        ["u01", "20", "b"],
        ["u01", "30", "c"],
        ["u01", "40", "d"],
        ["u01", "50", "e"],
    ]


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C22"}),
    reason="u01's five statuses share one instant: the tie's order is the subject",
)
def test_history_point_tie_renders_null_first_then_values_descending(
    tmp_path: Path,
) -> None:
    """Rows tied on (record_id, sim_time) render NULL first, then values
    descending; the two equal rows are adjacent."""
    _write_order_emit(tmp_path / "emit", _STATUS_TIED, _SLOT)

    csv = _export_csv(tmp_path / "emit", tmp_path / "out")

    assert [row[2] for row in _csv_rows(csv["fact_status"])] == [
        "",
        "c",
        "b",
        "b",
        "a",
    ]


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C20"}),
    reason="w01's two slots share join_index 0: the repeated key is the subject",
)
def test_membership_repeated_key_renders_copies_in_member_order(
    tmp_path: Path,
) -> None:
    """Copies of one (record_id, join_index) that differ on the member id
    render in member-id order, not insertion order."""
    _write_order_emit(tmp_path / "emit", _STATUS_DESCENDING, _SLOTS_REPEATED)

    csv = _export_csv(tmp_path / "emit", tmp_path / "out")

    assert _csv_rows(csv["fact_slot"]) == [
        ["w01", "0", "c01", "1"],
        ["w01", "0", "c02", "2"],
    ]


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C20", "C22"}),
    reason="w01's two slots share join_index 0 and u01's statuses tie: the repeated "
    "keys are the subject",
)
def test_exports_byte_identical_across_runs_and_insertion_orders(
    tmp_path: Path,
) -> None:
    """Two exports of one emit, and an export of the same rows written in the
    reverse order, are byte-identical CSV."""
    _write_order_emit(tmp_path / "forward", _STATUS_TIED, _SLOTS_REPEATED)
    _write_order_emit(tmp_path / "reversed", _STATUS_TIED[::-1], _SLOTS_REPEATED[::-1])

    first = _export_csv(tmp_path / "forward", tmp_path / "out1")
    second = _export_csv(tmp_path / "forward", tmp_path / "out2")
    permuted = _export_csv(tmp_path / "reversed", tmp_path / "out3")

    assert first == second
    assert first == permuted

"""The dimensional history-point and membership grains render a total row order.

Rows that tie on `record_id` (history at several instants, a hand-built
same-instant tie, history rows differing only on a `written_by_*` column, a
repeated membership `(record_id, join_index)` whose copies differ) are written out of order, so a row order that is not total would carry
the insertion order into the output. Every export runs on a multi-threaded emit
connection (FABULEXA_FORGE_DUCKDB_THREADS, the reader's thread cap), where
DuckDB's parallel scan does not preserve insertion order for unordered ties.
"""

from __future__ import annotations

from functools import partial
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
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.relations import is_history_relation_column

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import duckdb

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

_SLOTS_REPEATED = [("c02", 2), ("c01", 1)]
"""Two copies of roster w01's slot at join_index 0, differing on the member."""


def _write_order_emit(
    dest: Path,
    history: Sequence[tuple[str, int, str | None]],
    slots: Sequence[tuple[str, int]],
    defect: Defect | None = None,
) -> None:
    """An emit with a tracked `unit.status` and a roster's `slots` membership.

    `history` rows are (record_id, sim_time, value) and `slots` rows are
    (member crew id, elem__priority), each written in the order given; every
    slot is w01's join_index 0, joined at 5. `defect`, when given, is applied
    to the written emit.
    """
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
                name="engine__roster",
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
                    **structural_row("u01", 0, 0, 50, "listed", None),
                    "prop__status": "e",
                }
            ],
            "records__crew": [
                structural_row("c01", 0, 0, 0, "listed", None),
                structural_row("c02", 1, 0, 0, "listed", None),
            ],
            "records__engine__roster": [structural_row("w01", 0, 0, 0, "engine", None)],
            "history": [
                history_row("unit", record_id, "status", sim_time, value)
                for record_id, sim_time, value in history
            ],
            "membership__engine__roster__slots": [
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
        defect=defect,
    )


_CONFIG = ExportConfig.model_validate(
    {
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
                        "kind": "engine__roster",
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
    _write_order_emit(tmp_path / "emit", _STATUS_DESCENDING, _SLOTS_REPEATED)

    csv = _export_csv(tmp_path / "emit", tmp_path / "out")

    assert _csv_rows(csv["fact_status"]) == [
        ["u01", "10", "a"],
        ["u01", "20", "b"],
        ["u01", "30", "c"],
        ["u01", "40", "d"],
        ["u01", "50", "e"],
    ]


def test_history_point_tie_renders_null_first_then_values_descending(
    tmp_path: Path,
) -> None:
    """Rows tied on (record_id, sim_time) render NULL first, then values
    descending; the two equal rows are adjacent."""
    _write_order_emit(tmp_path / "emit", _STATUS_TIED, _SLOTS_REPEATED)

    csv = _export_csv(tmp_path / "emit", tmp_path / "out")

    assert [row[2] for row in _csv_rows(csv["fact_status"])] == [
        "",
        "c",
        "b",
        "b",
        "a",
    ]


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


_ACTOR_COLUMN = "written_by_actor"
"""A `written_by_*` history column: C4 refuses it, the reader projects it."""

_ACTOR_CONFIG = ExportConfig.model_validate(
    {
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
                    "key": ["unit_id", "changed_at", "actor"],
                    "columns": [
                        {"name": "unit_id", "from": "record_id"},
                        {"name": "changed_at", "from": "sim_time"},
                        {"name": "status", "from": "value"},
                        {"name": "actor", "from": _ACTOR_COLUMN},
                    ],
                }
            ]
        },
    }
)
"""The history-point fact projecting `written_by_actor`."""


def _list_actor_column(sidecar: dict[str, object]) -> dict[str, object]:
    """List `written_by_actor` after `value` in the sidecar's `history`."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    (history,) = (table for table in tables if table["name"] == "history")
    history["columns"].append({"name": _ACTOR_COLUMN, "type": "VARCHAR"})
    history["rows"] += 2
    return sidecar


def _write_tied_actor_rows(
    actors: Sequence[str], conn: duckdb.DuckDBPyConnection
) -> None:
    """Add `written_by_actor` to `history` and write one u01 `b@10` row per
    actor, in `actors` order."""
    conn.execute(f'ALTER TABLE history ADD COLUMN "{_ACTOR_COLUMN}" VARCHAR')
    for actor in actors:
        conn.execute(
            "INSERT INTO history BY NAME SELECT 'trunk' AS fork_path,"
            " 'unit' AS kind, 'u01' AS record_id, 'status' AS property,"
            f" 10 AS sim_time, 'b' AS value, ? AS \"{_ACTOR_COLUMN}\"",
            [actor],
        )


def _actor_defect(actors: Sequence[str]) -> Defect:
    """The sidecar lists `written_by_actor`, and u01 gains one `b@10`
    history row per actor, written in `actors` order: rows equal on record,
    instant and value, differing only on the actor."""
    return Defect(
        name="history lists written_by_actor; two u01 b@10 rows differ on it",
        sidecar=_list_actor_column,
        database=partial(_write_tied_actor_rows, actors),
    )


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C4"}),
    reason="the sidecar lists a written_by_* history column, which C4 refuses:"
    " the column the history-point order must still order by is the subject",
)
@pytest.mark.parametrize("actors", [("z", "a"), ("a", "z")], ids=["za", "az"])
def test_history_point_orders_rows_equal_but_for_written_by(
    tmp_path: Path, actors: tuple[str, str]
) -> None:
    """Two history rows equal on record, instant and value, differing on a
    sidecar-listed `written_by_actor` (which the reader projects), export in
    `written_by_actor` order whatever the insertion order.

    Mutant: the constant order without trailing columns."""
    assert is_history_relation_column(_ACTOR_COLUMN)
    emit_dir = tmp_path / "emit"
    _write_order_emit(
        emit_dir, [("u01", 20, "e")], _SLOTS_REPEATED, _actor_defect(actors)
    )
    out = tmp_path / "out"
    out.mkdir()

    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit, _ACTOR_CONFIG, out, "csv", None, discard_notice_sink, None, ()
        )

    assert _csv_rows((out / "fact_status.csv").read_text()) == [
        ["u01", "10", "b", "a"],
        ["u01", "10", "b", "z"],
        ["u01", "20", "e", ""],
    ]

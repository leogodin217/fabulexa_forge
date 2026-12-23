"""Tests for derivations.recorded_trail (claims 7 and 42's entry-point half).

Every emit is the spanning fixture (`_support.spanning`), written through
`write_emit` only; its module docstring names every record cited here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.spanning import DUPLICATED_K01_ROW, write_spanning

from fabulexa_forge.derivations import (
    RECORDED_TRAIL_COLUMNS,
    build_recorded_trail_at_sql,
    build_recorded_trail_end_sql,
    open_truncated_tape,
)
from fabulexa_forge.exporters.base_relations import shadow_base_relations
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader.emit import Emit

FORK_PATH = "trunk"


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


@pytest.fixture(scope="module")
def duplicated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture with customer k01's records row duplicated."""
    dest = tmp_path_factory.mktemp("duplicated")
    write_spanning(dest, DUPLICATED_K01_ROW)
    return dest


def _rows(emit: Emit, sql: str) -> list[tuple[object, ...]]:
    """`sql`'s rows, sorted."""
    return sorted(emit.query(sql, ()), key=repr)


def _records_kinds(emit: Emit) -> list[str]:
    """Every records kind the sidecar declares."""
    kinds = [t.record_kind for t in emit.sidecar.tables() if t.category == "records"]
    return [kind for kind in kinds if kind is not None]


def _end_over_truncated(
    emit: Emit, kind: str, at_sim_time: int
) -> list[tuple[object, ...]]:
    """The end entry point composed over the truncated tape at T, sorted."""
    tape = open_truncated_tape(emit.sidecar, FORK_PATH, at_sim_time)
    emit.register_staged(tape.staged)
    sql = shadow_base_relations(
        build_recorded_trail_end_sql(FORK_PATH, kind), tape.base_relations
    )
    return _rows(emit, sql)


def _truncated_last_mutation(
    emit: Emit, kind: str, at_sim_time: int
) -> list[tuple[object, ...]]:
    """(record_id, last_mutation_sim_time) of the truncated records__<kind> at T."""
    tape = open_truncated_tape(emit.sidecar, FORK_PATH, at_sim_time)
    emit.register_staged(tape.staged)
    sql = shadow_base_relations(
        f'SELECT "record_id", "last_mutation_sim_time" FROM "records__{kind}"',
        tape.base_relations,
    )
    return _rows(emit, sql)


def test_end_trail_is_greatest_recorded_component(spanning: Path) -> None:
    """Claim 7: the end trail is greatest(created_sim_time, last history
    instant, deactivated_at) — k02 is 15 though its physical
    last_mutation_sim_time is 70."""
    with open_emit(spanning) as emit:
        trail: dict[object, object] = {}
        for kind in ("customer", "order", "engine__queue", "depot"):
            trail.update(_rows(emit, build_recorded_trail_end_sql(FORK_PATH, kind)))
        physical = emit.query(
            'SELECT "last_mutation_sim_time" FROM "records__customer"'
            " WHERE \"record_id\" = 'k02'",
            (),
        )
    assert {key: trail[key] for key in ("k01", "k02", "o01", "q02", "d01")} == {
        "k01": 40,
        "k02": 15,
        "o01": 60,
        "q02": 60,
        "d01": 50,
    }
    assert physical == [(70,)]


@pytest.mark.parametrize("at_sim_time", [0, 20, 45, 100])
def test_end_over_truncated_tape_equals_at_entry_point(
    spanning: Path, at_sim_time: int
) -> None:
    """Claim 7: for every kind, the end entry point over the truncated tape at
    T equals the horizoned entry point at T and the truncated records
    relation's last_mutation_sim_time."""
    with open_emit(spanning) as emit:
        for kind in _records_kinds(emit):
            at = _rows(emit, build_recorded_trail_at_sql(FORK_PATH, kind, at_sim_time))
            assert _end_over_truncated(emit, kind, at_sim_time) == at, kind
            assert _truncated_last_mutation(emit, kind, at_sim_time) == at, kind


def test_at_entry_point_bounds_records_and_history(spanning: Path) -> None:
    """Claim 7: the horizoned entry point excludes records created after T
    (o02, created at 25, is absent at 20) and ignores history after T (k01 is
    0 at 39, before its 40 change)."""
    with open_emit(spanning) as emit:
        orders = dict(_rows(emit, build_recorded_trail_at_sql(FORK_PATH, "order", 20)))
        customers = dict(
            _rows(emit, build_recorded_trail_at_sql(FORK_PATH, "customer", 39))
        )
    assert "o02" not in orders
    assert set(orders) == {"o01", "o03"}
    assert customers["k01"] == 0


def test_entry_points_one_row_per_record_on_duplicated_emit(duplicated: Path) -> None:
    """Claim 42 (entry points): over three customer records rows, both entry
    points return one row per record_id, k01's trail unchanged."""
    with open_emit(duplicated) as emit:
        physical = emit.query('SELECT count(*) FROM "records__customer"', ())
        end = _rows(emit, build_recorded_trail_end_sql(FORK_PATH, "customer"))
        at = _rows(emit, build_recorded_trail_at_sql(FORK_PATH, "customer", 100))
    assert physical == [(3,)]
    assert end == [("k01", 40), ("k02", 15)]
    assert at == end


def test_trail_columns_are_never_null(spanning: Path) -> None:
    """Every non-record_id column of RECORDED_TRAIL_COLUMNS is non-NULL for
    every record, at the end and at every horizon (created_sim_time is a
    floor)."""
    value_columns = ", ".join(f'"{c}"' for c in RECORDED_TRAIL_COLUMNS[1:])
    with open_emit(spanning) as emit:
        for kind in _records_kinds(emit):
            for sql in (
                build_recorded_trail_end_sql(FORK_PATH, kind),
                build_recorded_trail_at_sql(FORK_PATH, kind, 45),
            ):
                for row in emit.query(f"SELECT {value_columns} FROM ({sql})", ()):
                    assert None not in row, kind

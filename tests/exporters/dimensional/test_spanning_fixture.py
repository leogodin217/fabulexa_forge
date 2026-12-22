"""Gate tests for the spanning fixture (`_support/spanning.py`).

The positive fixture passes every check `validate` returns; it builds
deterministically; each input its docstring lists has witness rows; and the
C12 booking clause (claim 68) holds on it and fails on its booking variants.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from _support.sidecar_builder import Defect
from _support.spanning import write_spanning

from fabulexa_forge.reader import open_emit, validate

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader.emit import Emit

_ALL_CHECKS = frozenset(
    {f"C{n}" for n in range(1, 14)} | {f"C{n}" for n in range(15, 27)}
)
_BOOKING_TABLES = frozenset(
    {
        "membership__depot__booking__free_list",
        "membership__depot__booking__supply_modulations",
    }
)
_FREE_LIST = "membership__depot__booking__free_list"


def _failed_checks(emit_dir: Path) -> set[str]:
    """Validate the emit at `emit_dir`; return the failing check ids."""
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    return {result.check for result in report.results if not result.passed}


def _column_values(emit_dir: Path, sql: str) -> list[object]:
    """The first column of every row `sql` returns from the emit."""
    with open_emit(emit_dir) as emit:
        return [row[0] for row in emit.query(sql, ())]


def _row_sets(emit: Emit) -> dict[str, list[tuple[object, ...]]]:
    """Every sidecar table's rows, sorted, keyed by table name."""
    return {
        table.name: sorted(emit.query(f'SELECT * FROM "{table.name}"', ()), key=repr)
        for table in emit.sidecar.tables()
    }


def _set_free_list_engine_written(
    sidecar: dict[str, object], value: str | None
) -> dict[str, object]:
    """Set the free-list entry's `engine_written` to `value`, or drop it on None."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == _FREE_LIST:
            if value is None:
                del table["engine_written"]
            else:
                table["engine_written"] = value
    return sidecar


# ---------------------------------------------------------------------------
# Conformance and determinism
# ---------------------------------------------------------------------------


def test_spanning_fixture_passes_all_twenty_five_checks(spanning_dir: Path) -> None:
    """validate returns the twenty-five checks C1-C13, C15-C26, every one green."""
    with open_emit(spanning_dir) as emit:
        report = validate(emit)
    assert {result.check for result in report.results} == _ALL_CHECKS
    assert [r.check for r in report.results if not r.passed] == []


def test_spanning_fixture_builds_deterministically(tmp_path: Path) -> None:
    """Building twice writes byte-identical base.json and identical row sets."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    write_spanning(first, None)
    write_spanning(second, None)
    assert (first / "base.json").read_bytes() == (second / "base.json").read_bytes()
    with open_emit(first) as one, open_emit(second) as two:
        assert _row_sets(one) == _row_sets(two)


# ---------------------------------------------------------------------------
# Witness rows, one assertion per input
# ---------------------------------------------------------------------------


def test_customer_records_come_from_both_origins(spanning_dir: Path) -> None:
    """customer has a `listed` and an `arrives:signup` record."""
    origins = _column_values(spanning_dir, 'SELECT origin FROM "records__customer"')
    assert set(origins) == {"arrives:signup", "listed"}


def test_courier_records_come_from_both_origins(spanning_dir: Path) -> None:
    """courier has a `listed` and an `arrives:agency` record."""
    origins = _column_values(spanning_dir, 'SELECT origin FROM "records__courier"')
    assert set(origins) == {"arrives:agency", "listed"}


def test_depot_carries_both_booking_collections(spanning_dir: Path) -> None:
    """depot's two booking membership tables are present, engine_written
    `booking_supply` as the contract gives them."""
    with open_emit(spanning_dir) as emit:
        booking = {
            table.name: table.engine_written
            for table in emit.sidecar.tables()
            if table.name in _BOOKING_TABLES
        }
    assert booking == dict.fromkeys(_BOOKING_TABLES, "booking_supply")


def test_holders_pair_joins_at_one_instant(spanning_dir: Path) -> None:
    """r01's two holders join at 30 with distinct join_index, and their
    `elem__claim` order disagrees with their `join_index` order."""
    with open_emit(spanning_dir) as emit:
        rows = emit.query(
            "SELECT joined_sim_time, join_index, elem__claim"
            ' FROM "membership__courier__capacity__holders"'
            " WHERE record_id = 'r01' ORDER BY join_index",
            (),
        )
    assert rows == [(30, 0, "route:west"), (30, 1, "route:east")]


def test_order_lifecycle_starts_after_creation(spanning_dir: Path) -> None:
    """o03's first state__fulfilment row, at its creation, is NULL."""
    values = _column_values(
        spanning_dir,
        "SELECT value FROM history WHERE kind = 'order' AND record_id = 'o03'"
        " AND property = 'state__fulfilment' ORDER BY sim_time",
    )
    assert values == [None, "placed"]


def test_decision_rows_name_both_kinds(spanning_dir: Path) -> None:
    """engine__decision's any-kind `subject` names a customer and an order."""
    kinds = _column_values(
        spanning_dir, 'SELECT ref_kind__subject FROM "records__engine__decision"'
    )
    assert set(kinds) == {"customer", "order"}


def test_tracked_any_kind_history_names_two_kinds(spanning_dir: Path) -> None:
    """engine__queue's tracked `head` history names an order then a customer."""
    values = _column_values(
        spanning_dir,
        "SELECT value FROM history WHERE kind = 'engine__queue'"
        " AND property = 'head' AND value IS NOT NULL ORDER BY sim_time",
    )
    assert values == ["order:o03", "customer:k02"]


def test_zero_row_engine_kind_and_collection(spanning_dir: Path) -> None:
    """engine__pairing and its `pairs` collection are declared with zero rows."""
    tables = ("records__engine__pairing", "membership__engine__pairing__pairs")
    with open_emit(spanning_dir) as emit:
        declared = {table.name for table in emit.sidecar.tables()}
        counts = [emit.query(f'SELECT count(*) FROM "{t}"', ()) for t in tables]
    assert declared.issuperset(tables)
    assert counts == [[(0,)], [(0,)]]


def test_k02_last_mutation_exceeds_its_last_history_instant(
    spanning_dir: Path,
) -> None:
    """k02's slice_only re-entry advances last_mutation_sim_time (70) past
    its last history instant (15)."""
    last_mutation = _column_values(
        spanning_dir,
        'SELECT last_mutation_sim_time FROM "records__customer"'
        " WHERE record_id = 'k02'",
    )
    last_history = _column_values(
        spanning_dir,
        "SELECT max(sim_time) FROM history WHERE kind = 'customer'"
        " AND record_id = 'k02'",
    )
    assert (last_mutation, last_history) == ([70], [15])


# ---------------------------------------------------------------------------
# Claim 68: C12's booking clause
# ---------------------------------------------------------------------------


def test_booking_engine_written_changed_fails_only_c12(tmp_path: Path) -> None:
    """Changing a booking membership entry's engine_written fails C12 alone."""
    write_spanning(
        tmp_path,
        Defect(
            name="c12_booking_engine_written_changed",
            sidecar=partial(_set_free_list_engine_written, value="capacity"),
        ),
    )
    assert _failed_checks(tmp_path) == {"C12"}


def test_booking_engine_written_removed_fails_c12(tmp_path: Path) -> None:
    """Removing a booking membership entry's engine_written fails C12; C1 is
    the only other failure because the contract's schema requires the field
    on a booking membership entry."""
    write_spanning(
        tmp_path,
        Defect(
            name="c12_booking_engine_written_removed",
            sidecar=partial(_set_free_list_engine_written, value=None),
            schema_valid=False,
        ),
    )
    assert _failed_checks(tmp_path) == {"C1", "C12"}

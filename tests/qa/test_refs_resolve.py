"""Tests for the referential-integrity gate, `tools/qa/refs_resolve.py`, on a
DuckDB export of the spanning fixture with `spanning_dimensional_config_text()`.

Covers:
- a filtered-dimension FK (`fact_order.staff_courier_key` ->
  `dim_staff_courier`) is checked and resolves -> exit 0
- the same FK made dangling in the dataset -> exit 1 naming the column
- the elected surface comes from the `keys` entry alone: `record_index` for
  `customer` (elected), `record_id` for `order` (no entry)
- a config declaring no `fk:` (a base export) -> exit 4, nothing declared
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from exporters.dimensional._spanning import spanning_dimensional_config_text
from qa._gate_runs import (
    export_to_duckdb,
    run_gate,
    set_one_cell,
    write_spanning_bundle,
)

if TYPE_CHECKING:
    from pathlib import Path

#: A `dim_staff_courier.courier_key` no row holds (the fixture has two couriers).
_DANGLING_KEY = 99


@pytest.fixture
def spanning_export(tmp_path: Path) -> tuple[Path, Path]:
    """(config, dataset) of the spanning config's DuckDB export."""
    bundle = write_spanning_bundle(tmp_path / "bundle")
    return export_to_duckdb(bundle, spanning_dimensional_config_text(), tmp_path)


def _result(report: dict[str, object], table: str, column: str) -> dict[str, object]:
    """The report's result entry for one declared FK column."""
    results = report["results"]
    assert isinstance(results, list)
    (entry,) = [r for r in results if (r["table"], r["column"]) == (table, column)]
    assert isinstance(entry, dict)
    return entry


def test_filtered_dimension_fk_resolves(spanning_export: tuple[Path, Path]) -> None:
    """The FK into the origin-filtered `dim_staff_courier` is gated and passes."""
    code, report = run_gate("refs_resolve.py", *spanning_export)

    assert code == 0
    assert report["pass"] is True
    assert report["fks_ungated"] == 0
    entry = _result(report, "fact_order", "staff_courier_key")
    assert entry["target"] == "dim_staff_courier"
    assert entry["gated"] is True
    assert entry["fail"] is False


def test_dangling_filtered_dimension_fk_fails_naming_column(
    spanning_export: tuple[Path, Path],
) -> None:
    """A `staff_courier_key` no `dim_staff_courier` row holds exits 1, named."""
    config, dataset = spanning_export
    set_one_cell(dataset, "fact_order", "staff_courier_key", _DANGLING_KEY)

    code, report = run_gate("refs_resolve.py", config, dataset)

    assert code == 1
    assert report["pass"] is False
    entry = _result(report, "fact_order", "staff_courier_key")
    assert entry["fail"] is True
    assert entry["orphan_sample"] == [_DANGLING_KEY]


def test_config_without_fks_exits_nothing_declared(tmp_path: Path) -> None:
    """A base config declares no `fk:`: exit 4, nothing declared, never 0 (a
    pass with nothing behind it)."""
    bundle = write_spanning_bundle(tmp_path / "bundle")
    config, dataset = export_to_duckdb(
        bundle, "title: Test export\nmode: base\n", tmp_path
    )

    code, report = run_gate("refs_resolve.py", config, dataset)

    assert code == 4, report
    assert report["declared_fks"] == 0
    assert report["pass"] is True


@pytest.mark.parametrize(
    ("table", "column", "target", "target_key", "surface"),
    [
        ("fact_order", "customer_key", "dim_customer", "customer_key", "record_index"),
        ("fact_parcel", "order_id", "dim_order", "order_id", "record_id"),
    ],
)
def test_elected_surface_read_from_keys_entry(
    spanning_export: tuple[Path, Path],
    table: str,
    column: str,
    target: str,
    target_key: str,
    surface: str,
) -> None:
    """The target's key surface is its kind's `keys` entry, else `record_id`."""
    code, report = run_gate("refs_resolve.py", *spanning_export)

    assert code == 0
    entry = _result(report, table, column)
    assert (entry["target"], entry["target_key"], entry["surface"]) == (
        target,
        target_key,
        surface,
    )
    assert entry["fail"] is False

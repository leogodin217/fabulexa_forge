"""Tests for the no-fabrication gate, `tools/qa/trace_domain.py`, on DuckDB
exports of the spanning fixture.

Covers:
- a type-2 dimension over `engine__queue` versioning the tracked any-kind
  `head`: its version rows carry `o03`, which `history.value` holds only as
  `order:o03`, and the gate passes (the id portion is traced)
- one version row's `head` set to a fabricated id -> exit 1, sampled
- the boundary: a `history_point` table over `head` projecting `value`
  carries `order:o03` / `customer:k02` verbatim and passes
- under `keys: {customer: record_index}` a `from: record_index` column is
  traced against `record_index` and passes
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest

from qa._gate_runs import (
    export_to_duckdb,
    run_gate,
    set_one_cell,
    write_spanning_bundle,
)

if TYPE_CHECKING:
    from pathlib import Path

_QUEUE_HEAD_CONFIG = """
mode: dimensional
keys: {customer: record_index}
dimensional:
  tables:
    - name: dim_queue
      role: dim
      scd: type2
      source: {grain: records, kind: engine__queue}
      key: [id, valid_from]
      columns:
        - {name: id, from: record_index}
        - {name: head, from: prop__head}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: fact_queue_head
      role: fact
      source: {grain: history_point, kind: engine__queue, property: head}
      key: [queue_id, sim_time]
      columns:
        - {name: queue_id, from: record_id}
        - {name: head, from: value}
        - {name: sim_time, from: sim_time}
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer}
      key: [customer_key]
      columns:
        - {name: customer_key, from: record_index}
"""

#: An id no `engine__queue.head` value (records or history) ever held.
_FABRICATED_HEAD = "zz9"


@pytest.fixture
def queue_export(tmp_path: Path) -> tuple[Path, Path, Path]:
    """(config, dataset, bundle run.duckdb) of `_QUEUE_HEAD_CONFIG`'s export."""
    bundle = write_spanning_bundle(tmp_path / "bundle")
    config, dataset = export_to_duckdb(bundle, _QUEUE_HEAD_CONFIG, tmp_path)
    return config, dataset, bundle / "run.duckdb"


def _result(report: dict[str, object], table: str, column: str) -> dict[str, object]:
    """The report's result entry for one traced output column."""
    results = report["results"]
    assert isinstance(results, list)
    (entry,) = [r for r in results if (r["table"], r["column"]) == (table, column)]
    assert isinstance(entry, dict)
    return entry


def _distinct(dataset: Path, table: str, column: str) -> set[object]:
    """The distinct non-NULL values of one dataset column."""
    with duckdb.connect(str(dataset), read_only=True) as con:
        rows = con.execute(
            f'SELECT DISTINCT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL'
        ).fetchall()
    return {row[0] for row in rows}


def test_tracked_any_kind_version_rows_trace_by_id_portion(
    queue_export: tuple[Path, Path, Path],
) -> None:
    """`o03` on a version row traces through `history.value` `order:o03`."""
    config, dataset, run_duckdb = queue_export
    assert "o03" in _distinct(dataset, "dim_queue", "head")

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    entry = _result(report, "dim_queue", "head")
    assert entry["source_column"] == "prop__head"
    assert entry["fail"] is False


def test_fabricated_version_row_id_fails(
    queue_export: tuple[Path, Path, Path],
) -> None:
    """A version row's `head` set to an id no source holds exits 1, sampled."""
    config, dataset, run_duckdb = queue_export
    set_one_cell(dataset, "dim_queue", "head", _FABRICATED_HEAD)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 1
    entry = _result(report, "dim_queue", "head")
    assert entry["fail"] is True
    assert entry["fabricated_sample"] == [_FABRICATED_HEAD]


def test_history_grain_value_traces_verbatim(
    queue_export: tuple[Path, Path, Path],
) -> None:
    """A `history_point` grain's `value` keeps the `<kind>:<id>` form and passes."""
    config, dataset, run_duckdb = queue_export
    assert {"order:o03", "customer:k02"} <= _distinct(
        dataset, "fact_queue_head", "head"
    )

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    entry = _result(report, "fact_queue_head", "head")
    assert (entry["source_table"], entry["source_column"]) == ("history", "value")
    assert entry["fail"] is False


def test_elected_record_index_traced_against_record_index(
    queue_export: tuple[Path, Path, Path],
) -> None:
    """Under `keys: {customer: record_index}` the key column traces its surface."""
    config, dataset, run_duckdb = queue_export

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    entry = _result(report, "dim_customer", "customer_key")
    assert (entry["source_table"], entry["source_column"]) == (
        "records__customer",
        "record_index",
    )
    assert entry["fail"] is False

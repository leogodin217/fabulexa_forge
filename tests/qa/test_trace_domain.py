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

Base mode (claim 78):
- `exclude: [engine__pairing]` passes and traces no `engine__pairing` table;
  `origin`, `origin_number`, `ref_kind__subject` and `ref_kind__head` are
  traced against their same-named records columns and pass
- at `slice_at: 40` q02's `ref_kind__head` is `order`, which the records
  column (`customer`) does not hold; history's kind portion does, and it passes
- one fabricated `ref_kind__subject` cell -> exit 1, sampled
- under `keys: {customer: record_index}` the any-kind `prop__subject` is
  skipped (a declared target elects a non-`record_id` surface); with no
  election it is traced against its records column and passes

Journey grain:
- a `journey` fact over `order`'s `fulfilment` traces `lifecycle`, `state`,
  `run` and `sim_time` to the lifecycle's tracked properties and `record_id`
  to its records column, and passes
- one cell of each set to a value outside its domain (`lifecycle` to a
  lifecycle the table does not list) -> exit 1, sampled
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
title: Test export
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

_BASE_EXCLUDE_CONFIG = """
title: Test export
mode: base
base:
  exclude: [engine__pairing]
"""

_BASE_SLICED_CONFIG = """
title: Test export
mode: base
base:
  slice_at: 40
"""

_BASE_ELECTED_CONFIG = """
title: Test export
mode: base
keys: {customer: record_index}
"""

#: A kind name no `engine__decision.subject` (records or history) ever named.
_FABRICATED_KIND = "warehouse"

_JOURNEY_CONFIG = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: fact_order_journey
      role: fact
      source: {grain: journey, kind: order, lifecycles: [fulfilment]}
      key: [order_id, lifecycle, run, entered_sim_time]
      columns:
        - {name: order_id, from: record_id}
        - {name: lifecycle, from: lifecycle}
        - {name: run, from: run}
        - {name: state, from: state}
        - {name: entered_sim_time, from: sim_time}
        - {name: left_sim_time, from: lead_sim_time}
"""

#: (column, source table, a value outside its domain) of each traced journey
#: column; `loyalty` is a lifecycle, but not one the table lists.
_JOURNEY_TRACES = (
    ("order_id", "records__order", "o99"),
    ("lifecycle", "history", "loyalty"),
    ("run", "history", 7),
    ("state", "history", "returned"),
    ("entered_sim_time", "history", 999),
)


@pytest.fixture
def queue_export(tmp_path: Path) -> tuple[Path, Path, Path]:
    """(config, dataset, bundle run.duckdb) of `_QUEUE_HEAD_CONFIG`'s export."""
    bundle = write_spanning_bundle(tmp_path / "bundle")
    config, dataset = export_to_duckdb(bundle, _QUEUE_HEAD_CONFIG, tmp_path)
    return config, dataset, bundle / "run.duckdb"


def _base_export(root: Path, config_text: str) -> tuple[Path, Path, Path]:
    """(config, dataset, bundle run.duckdb) of a base export of the spanning
    fixture under `config_text`."""
    bundle = write_spanning_bundle(root / "bundle")
    config, dataset = export_to_duckdb(bundle, config_text, root)
    return config, dataset, bundle / "run.duckdb"


def _traced_columns(report: dict[str, object]) -> set[tuple[str, str]]:
    """(table, column) of every result entry in the report."""
    results = report["results"]
    assert isinstance(results, list)
    return {(r["table"], r["column"]) for r in results}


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


def test_base_exclude_and_verbatim_columns_pass(tmp_path: Path) -> None:
    """An excluded kind is not traced; origin and kind columns trace and pass."""
    config, dataset, run_duckdb = _base_export(tmp_path, _BASE_EXCLUDE_CONFIG)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    assert not {t for t, _ in _traced_columns(report) if t == "engine__pairing"}
    for table, column in (
        ("order", "origin"),
        ("order", "origin_number"),
        ("engine__decision", "ref_kind__subject"),
        ("engine__queue", "ref_kind__head"),
    ):
        entry = _result(report, table, column)
        assert entry["source_column"] == column
        assert entry["fail"] is False


def test_base_sliced_ref_kind_traces_history_kind(tmp_path: Path) -> None:
    """q02's sliced `ref_kind__head` `order` traces through history's kind."""
    config, dataset, run_duckdb = _base_export(tmp_path, _BASE_SLICED_CONFIG)
    assert "order" in _distinct(dataset, "engine__queue", "ref_kind__head")
    with duckdb.connect(str(run_duckdb), read_only=True) as con:
        records_kinds = con.execute(
            "SELECT DISTINCT ref_kind__head FROM records__engine__queue"
            " WHERE ref_kind__head IS NOT NULL"
        ).fetchall()
    assert ("order",) not in records_kinds

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    assert _result(report, "engine__queue", "ref_kind__head")["fail"] is False


def test_base_fabricated_ref_kind_fails(tmp_path: Path) -> None:
    """One `ref_kind__subject` cell set to a kind no source holds exits 1."""
    config, dataset, run_duckdb = _base_export(tmp_path, _BASE_EXCLUDE_CONFIG)
    set_one_cell(dataset, "engine__decision", "ref_kind__subject", _FABRICATED_KIND)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 1
    entry = _result(report, "engine__decision", "ref_kind__subject")
    assert entry["fail"] is True
    assert entry["fabricated_sample"] == [_FABRICATED_KIND]


def test_base_any_kind_value_skipped_under_target_election(tmp_path: Path) -> None:
    """`prop__subject` is not traced when its target `customer` elects a key."""
    config, dataset, run_duckdb = _base_export(tmp_path, _BASE_ELECTED_CONFIG)
    assert _distinct(dataset, "engine__decision", "prop__subject")

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    assert ("engine__decision", "prop__subject") not in _traced_columns(report)


def test_base_any_kind_value_traced_without_election(tmp_path: Path) -> None:
    """With no election `prop__subject` traces against its records column."""
    config, dataset, run_duckdb = _base_export(tmp_path, _BASE_EXCLUDE_CONFIG)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    entry = _result(report, "engine__decision", "prop__subject")
    assert (entry["source_table"], entry["source_column"]) == (
        "records__engine__decision",
        "prop__subject",
    )
    assert entry["fail"] is False


def _journey_export(root: Path) -> tuple[Path, Path, Path]:
    """(config, dataset, bundle run.duckdb) of `_JOURNEY_CONFIG`'s export."""
    bundle = write_spanning_bundle(root / "bundle")
    config, dataset = export_to_duckdb(bundle, _JOURNEY_CONFIG, root)
    return config, dataset, bundle / "run.duckdb"


def test_journey_columns_trace_to_lifecycle_properties(tmp_path: Path) -> None:
    """Each journey column traces to its lifecycle-property domain and passes."""
    config, dataset, run_duckdb = _journey_export(tmp_path)
    assert _distinct(dataset, "fact_order_journey", "lifecycle") == {"fulfilment"}

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    assert _traced_columns(report) == {
        ("fact_order_journey", column) for column, _, _ in _JOURNEY_TRACES
    }
    for column, source_table, _ in _JOURNEY_TRACES:
        entry = _result(report, "fact_order_journey", column)
        assert entry["source_table"] == source_table
        assert entry["fail"] is False


@pytest.mark.parametrize(
    ("column", "fabricated"), [(c, v) for c, _, v in _JOURNEY_TRACES]
)
def test_journey_fabricated_cell_fails(
    tmp_path: Path, column: str, fabricated: object
) -> None:
    """One journey cell outside its column's domain exits 1, sampled."""
    config, dataset, run_duckdb = _journey_export(tmp_path)
    set_one_cell(dataset, "fact_order_journey", column, fabricated)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 1
    entry = _result(report, "fact_order_journey", column)
    assert entry["fail"] is True
    assert entry["fabricated_sample"] == [str(fabricated)]

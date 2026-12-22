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

A corrupted bundle:
- a misspelt `order.courier` renders its recorded orphan key under a
  `record_index` and a `presentation_id` election, and passes; a key recorded
  for `customer`, or by no run, in that column -> exit 1, sampled
- q02's `head` history value at 20 without its colon (`o03`) is the id of a
  type-2 version row and of a base slice, and passes; an id neither place
  holds -> exit 1, sampled
- at that slice `ref_kind__head` is `customer` when the column declares that
  kind alone, and passes; when it declares two it is NULL, and a declared kind
  written there -> exit 1, sampled

Journey grain:
- a `journey` fact over `order`'s `fulfilment` traces `lifecycle`, `state`,
  `run` and `sim_time` to the lifecycle's tracked properties and `record_id`
  to its records column, and passes
- one cell of each set to a value outside its domain (`lifecycle` to a
  lifecycle the table does not list) -> exit 1, sampled
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import add_orphan_keys, run_corrupt
from _support.sidecar_builder import Defect
from _support.spanning import (
    declare_customer_heads,
    write_spanning,
    write_spanning_presentation,
)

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
  include_origin: true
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


_ORPHAN_CONFIG = """
title: Test export
mode: source
keys: {{courier: {surface}, order: record_index}}
source:
  tables:
    - {{name: order, kind: order}}
"""

#: A key recorded for `customer` beside the run's own courier orphan, one value
#: per surface that no courier and no courier orphan holds.
_CUSTOMER_ORPHAN = {
    "kind": "customer",
    "record_id": "k99",
    "record_index": 99,
    "presentation_id": 4242,
}


def _orphan_export(root: Path, surface: str) -> tuple[Path, Path, Path, str]:
    """(config, dataset, bundle run.duckdb, orphan key) of `order` exported with
    `courier` keyed by `surface`, one order's courier misspelt by a real run and
    `_CUSTOMER_ORPHAN` recorded beside its orphan."""
    clean = root / "clean"
    clean.mkdir()
    write_spanning_presentation(clean, 1001, "CR-", 2, 1)
    mistype = {
        "kind": "mistype_reference",
        "target": {"table": "records__order", "columns": ["prop__courier"]},
        "amount": {"count": 1},
        "mutation": {"kind": "typo"},
    }
    bundle = run_corrupt(clean, [mistype], root / "bundle", 1)
    sidecar = json.loads((bundle / "base.json").read_text(encoding="utf-8"))
    (own,) = sidecar["forge_corruption"][0]["orphan_keys"]
    add_orphan_keys(bundle, 0, [own, _CUSTOMER_ORPHAN])
    config, dataset = export_to_duckdb(
        bundle, _ORPHAN_CONFIG.format(surface=surface), root
    )
    return config, dataset, bundle / "run.duckdb", str(own[surface])


@pytest.mark.parametrize("surface", ["record_index", "presentation_id"])
def test_recorded_orphan_key_traces(tmp_path: Path, surface: str) -> None:
    """A misspelt courier's recorded key, which no courier holds, passes."""
    config, dataset, run_duckdb, key = _orphan_export(tmp_path, surface)
    assert key in {str(v) for v in _distinct(dataset, "order", "courier")}
    with duckdb.connect(str(run_duckdb), read_only=True) as con:
        held = con.execute(f"SELECT {surface} FROM records__courier").fetchall()
    assert key not in {str(v) for (v,) in held}

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    entry = _result(report, "order", "courier")
    assert (entry["source_table"], entry["source_column"]) == (
        "records__courier",
        surface,
    )


@pytest.mark.parametrize(
    ("surface", "value"),
    [
        pytest.param("record_index", 99, id="index_of_another_kind"),
        pytest.param("record_index", 98, id="index_of_nobody"),
        pytest.param("presentation_id", "4242", id="presentation_of_another_kind"),
        pytest.param("presentation_id", "CR-98", id="presentation_of_nobody"),
    ],
)
def test_key_not_recorded_for_the_target_kind_fails(
    tmp_path: Path, surface: str, value: object
) -> None:
    """A courier key recorded for `customer`, or by no run, exits 1, sampled."""
    config, dataset, run_duckdb, _ = _orphan_export(tmp_path, surface)
    set_one_cell(dataset, "order", "courier", value)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 1
    entry = _result(report, "order", "courier")
    assert entry["fabricated_sample"] == [str(value)]


def _drop_head_colons(conn: duckdb.DuckDBPyConnection) -> None:
    """Leave only the id of each `head` history value, and no head on any
    records row: `o03` and every kind are then in no other source cell."""
    conn.execute(
        "UPDATE history SET value = substr(value, strpos(value, ':') + 1)"
        " WHERE kind = 'engine__queue' AND property = 'head'"
    )
    conn.execute(
        "UPDATE records__engine__queue SET prop__head = NULL,"
        " ref_kind__head = NULL, ref_index__head = NULL"
    )


_COLONLESS_HEADS = Defect("colonless-heads", database=_drop_head_colons)
_COLONLESS_SOLE_KIND_HEADS = Defect(
    "colonless-sole-kind-heads",
    sidecar=declare_customer_heads,
    database=_drop_head_colons,
)


def _colonless_export(
    root: Path, config_text: str, defect: Defect
) -> tuple[Path, Path, Path]:
    """(config, dataset, bundle run.duckdb) of the spanning fixture under
    `defect`, exported with `config_text`."""
    bundle = root / "bundle"
    bundle.mkdir()
    write_spanning(bundle, defect)
    config, dataset = export_to_duckdb(bundle, config_text, root)
    return config, dataset, bundle / "run.duckdb"


_COLONLESS_PLACES = [
    pytest.param(_QUEUE_HEAD_CONFIG, "dim_queue", "head", id="type2"),
    pytest.param(_BASE_SLICED_CONFIG, "engine__queue", "prop__head", id="base_slice"),
]


@pytest.mark.parametrize(("config_text", "table", "column"), _COLONLESS_PLACES)
def test_colonless_history_value_traces_as_an_id(
    tmp_path: Path, config_text: str, table: str, column: str
) -> None:
    """`o03`, held only as a history value with no colon, passes."""
    config, dataset, run_duckdb = _colonless_export(
        tmp_path, config_text, _COLONLESS_HEADS
    )
    assert "o03" in _distinct(dataset, table, column)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    assert _result(report, table, column)["source_column"] == "prop__head"


@pytest.mark.parametrize(("config_text", "table", "column"), _COLONLESS_PLACES)
def test_fabricated_id_beside_colonless_values_fails(
    tmp_path: Path, config_text: str, table: str, column: str
) -> None:
    """An id in neither the records nor the colonless history exits 1, sampled."""
    config, dataset, run_duckdb = _colonless_export(
        tmp_path, config_text, _COLONLESS_HEADS
    )
    set_one_cell(dataset, table, column, _FABRICATED_HEAD)

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 1
    assert _result(report, table, column)["fabricated_sample"] == [_FABRICATED_HEAD]


def test_colonless_value_names_the_sole_declared_kind(tmp_path: Path) -> None:
    """Over `customer` alone, a sliced colonless head's kind is `customer`,
    which no source cell holds, and it passes."""
    config, dataset, run_duckdb = _colonless_export(
        tmp_path, _BASE_SLICED_CONFIG, _COLONLESS_SOLE_KIND_HEADS
    )
    assert _distinct(dataset, "engine__queue", "ref_kind__head") == {"customer"}

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 0, report["failures"]
    assert _result(report, "engine__queue", "ref_kind__head")["fail"] is False


def test_colonless_value_of_several_declared_kinds_names_none(tmp_path: Path) -> None:
    """Over `customer` and `order`, a sliced colonless head has no kind: a
    declared one written there exits 1, sampled."""
    config, dataset, run_duckdb = _colonless_export(
        tmp_path, _BASE_SLICED_CONFIG, _COLONLESS_HEADS
    )
    assert _distinct(dataset, "engine__queue", "ref_kind__head") == set()
    with duckdb.connect(str(dataset)) as con:
        con.execute("UPDATE engine__queue SET ref_kind__head = 'customer'")

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)

    assert code == 1
    entry = _result(report, "engine__queue", "ref_kind__head")
    assert entry["fabricated_sample"] == ["customer"]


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

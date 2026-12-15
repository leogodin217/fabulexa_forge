"""Tests for the referential-integrity gate, `tools/qa/refs_resolve.py`, on a
DuckDB export of the spanning fixture with `spanning_dimensional_config_text()`.

Covers:
- a filtered-dimension FK (`fact_order.staff_courier_key` ->
  `dim_staff_courier`) is checked and resolves -> exit 0
- the same FK made dangling in the dataset -> exit 1 naming the column
- the elected surface comes from the `keys` entry alone: `record_index` for
  `customer` (elected), `record_id` for `order` (no entry)
- a config declaring no `fk:` (a base export) -> exit 4, nothing declared
- `--manifest`: every reference the companion manifest states is checked on
  the rows of a source, base or dimensional export; a wrong one fails, a
  `partial` or keyless one is counted, an unreadable manifest is ungated
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from exporters.dimensional._spanning import spanning_dimensional_config_text
from qa._gate_runs import (
    export_to_duckdb,
    load_tool,
    run_gate,
    set_one_cell,
    write_spanning_bundle,
)

if TYPE_CHECKING:
    from collections.abc import Callable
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


# ---------------------------------------------------------------------------
# --manifest
# ---------------------------------------------------------------------------

#: `customer` ids are numbers: `decisions.subject` and `log.item_id`, which
#: also hold order ids, are text columns pointing at an integer one.
#: `agency_couriers` selects rows, so `orders.courier` is `partial`.
_SOURCE_CONFIG = """
title: Test export
mode: source
keys: {customer: record_index}
source:
  tables:
    - {name: customers, kind: customer}
    - {name: agency_couriers, kind: courier, where: {origin: "arrives:agency"}}
    - {name: orders, kind: order}
    - {name: decisions, kind: engine__decision}
  events:
    name: log
    sources: [{kind: customer}, {kind: order}]
"""

_BASE_CONFIG = "title: Test export\nmode: base\n"

#: One table that references nothing.
_NO_EDGE_CONFIG = """
title: Test export
mode: source
source:
  tables: [{name: customers, kind: customer}]
"""


def _export(tmp_path: Path, config_text: str) -> tuple[Path, Path, Path]:
    """(config, dataset, manifest) of one config's DuckDB export of the
    spanning fixture."""
    bundle = write_spanning_bundle(tmp_path / "bundle")
    config, dataset = export_to_duckdb(bundle, config_text, tmp_path)
    return (
        config,
        dataset,
        dataset.with_name(f"{dataset.stem}-{config.stem}-manifest.json"),
    )


@pytest.fixture
def source_export(tmp_path: Path) -> tuple[Path, Path, Path]:
    """(config, dataset, manifest) of `_SOURCE_CONFIG`'s export."""
    return _export(tmp_path, _SOURCE_CONFIG)


def _gate(export: tuple[Path, Path, Path]) -> tuple[int, dict[str, Any]]:
    """The gate's (exit code, report) on an export, its manifest passed."""
    config, dataset, manifest = export
    return run_gate("refs_resolve.py", config, dataset, "--manifest", manifest)


def _edit_references(
    manifest: Path, table: str, column: str, change: dict[str, object]
) -> None:
    """Set `change`'s keys on every reference entry of one manifest column."""
    document = json.loads(manifest.read_text(encoding="utf-8"))
    (entries,) = [
        c["references"]
        for t in document["tables"]
        for c in t["columns"]
        if (t["name"], c["name"]) == (table, column)
    ]
    assert entries
    for entry in entries:
        entry.update(change)
    manifest.write_text(json.dumps(document), encoding="utf-8")


def _edges(report: dict[str, Any], table: str, column: str) -> list[dict[str, Any]]:
    """The manifest results of one referencing column, entry order."""
    return [
        r
        for r in report["manifest"]["results"]
        if (r["table"], r["column"]) == (table, column)
    ]


def _failing(report: dict[str, Any]) -> list[str]:
    """`table.column` of every failing manifest result."""
    return [
        f"{r['table']}.{r['column']}"
        for r in report["manifest"]["results"]
        if r["fail"]
    ]


@pytest.mark.parametrize("config_text", [_SOURCE_CONFIG, _BASE_CONFIG])
def test_clean_export_passes_on_its_manifest(tmp_path: Path, config_text: str) -> None:
    """A clean source or base export exits 0 with its edges checked on its
    values, though its config declares no `fk:`."""
    code, report = _gate(_export(tmp_path, config_text))

    assert code == 0, report
    assert report["declared_fks"] == 0
    assert "note" not in report
    checked = [r for r in report["manifest"]["results"] if r["status"] == "checked"]
    assert report["manifest"]["edges_checked"] == len(checked) > 0
    assert any(r["value_count"] > 0 for r in checked), checked


def test_wrong_target_fails_naming_the_column(
    source_export: tuple[Path, Path, Path],
) -> None:
    """A manifest pointing `orders.customer` at the orders exits 1, naming
    that column alone with its orphans."""
    _edit_references(source_export[2], "orders", "customer", {"table": "orders"})

    code, report = _gate(source_export)

    assert code == 1
    assert report["pass"] is False
    assert _failing(report) == ["orders.customer"]
    (edge,) = _edges(report, "orders", "customer")
    assert edge["orphan_value_count"] == edge["value_count"] == 2
    assert edge["orphan_sample"] == ["0", "1"]


@pytest.mark.parametrize(
    ("change", "absent"),
    [
        ({"column": 'no"column'}, 'customers.no"column'),
        ({"table": "no_table"}, "no_table.id"),
        ({"when": {"column": "no_kind", "value": "x"}}, "orders.no_kind"),
    ],
    ids=["target_column", "target_table", "when_column"],
)
def test_reference_to_what_the_dataset_lacks_fails(
    source_export: tuple[Path, Path, Path], change: dict[str, object], absent: str
) -> None:
    """An entry naming a column or table the dataset lacks exits 1, naming
    the referencing column and what is absent."""
    _edit_references(source_export[2], "orders", "customer", change)

    code, report = _gate(source_export)

    assert code == 1
    assert _failing(report) == ["orders.customer"]
    (edge,) = _edges(report, "orders", "customer")
    assert edge["status"] == "absent"
    assert edge["reason"] == f"the dataset has no {absent}"


@pytest.mark.parametrize("kind", [{"partial": True}, {"column": None}])
@pytest.mark.parametrize(
    ("change", "absent"),
    [
        ({"table": "no_table"}, "no_table"),
        ({"when": {"column": "no_kind", "value": "x"}}, "orders.no_kind"),
    ],
    ids=["target_table", "when_column"],
)
def test_uncounted_values_do_not_excuse_an_absent_name(
    source_export: tuple[Path, Path, Path],
    kind: dict[str, object],
    change: dict[str, object],
    absent: str,
) -> None:
    """A `partial` or keyless entry still fails on a table or `when` column
    the dataset lacks."""
    _edit_references(source_export[2], "orders", "customer", kind | change)

    code, report = _gate(source_export)

    assert code == 1
    assert _failing(report) == ["orders.customer"]
    (edge,) = _edges(report, "orders", "customer")
    assert edge["status"] == "absent"
    assert absent in edge["reason"]


def test_partial_entry_fails_on_an_absent_target_column(
    source_export: tuple[Path, Path, Path],
) -> None:
    """`partial` does not excuse a named target column the dataset lacks."""
    _edit_references(source_export[2], "orders", "courier", {"column": "no_column"})

    code, report = _gate(source_export)

    assert code == 1
    (edge,) = _edges(report, "orders", "courier")
    assert edge["reason"] == "the dataset has no agency_couriers.no_column"


@pytest.mark.parametrize("kind", [{"partial": True}, {"column": None}])
@pytest.mark.parametrize("renamed", ["table", "column"])
def test_uncounted_values_do_not_excuse_an_absent_referencing_column(
    source_export: tuple[Path, Path, Path], kind: dict[str, object], renamed: str
) -> None:
    """A `partial` or keyless entry fails when the manifest states it on a
    table or column the dataset lacks."""
    manifest = source_export[2]
    _edit_references(manifest, "orders", "customer", kind)
    document = json.loads(manifest.read_text(encoding="utf-8"))
    (table,) = [t for t in document["tables"] if t["name"] == "orders"]
    (column,) = [c for c in table["columns"] if c["name"] == "customer"]
    (table if renamed == "table" else column)["name"] = "no_such"
    manifest.write_text(json.dumps(document), encoding="utf-8")

    code, report = _gate(source_export)

    named = "no_such.customer" if renamed == "table" else "orders.no_such"
    assert code == 1
    assert named in _failing(report)
    (edge,) = _edges(report, *named.split("."))
    assert edge["reason"] == f"the dataset has no {named}"


def test_when_limits_the_rows_and_types_compare_as_text(
    source_export: tuple[Path, Path, Path],
) -> None:
    """`decisions.subject` (text) names one customer (an integer id) and one
    order: each entry judges only its own row. An orphan planted on the
    customer row fails that entry and not the other."""
    config, dataset, _ = source_export
    code, report = _gate(source_export)
    assert code == 0, report
    edges = _edges(report, "decisions", "subject")
    assert [(e["target"], e["value_count"]) for e in edges] == [
        ("customers", 1),
        ("orders", 1),
    ]

    set_one_cell(dataset, "decisions", "subject", "99")
    code, report = _gate(source_export)

    assert code == 1
    failed = {e["target"]: e["fail"] for e in _edges(report, "decisions", "subject")}
    assert failed == {"customers": True, "orders": False}


def test_partial_entry_is_counted_and_never_fails(
    source_export: tuple[Path, Path, Path],
) -> None:
    """`orders.courier` points at a table that selects rows: an orphan planted
    there exits 0, the entry counted as `partial`."""
    set_one_cell(source_export[1], "orders", "courier", "no-such-courier")

    code, report = _gate(source_export)

    assert code == 0, report
    assert report["manifest"]["edges_partial"] == 1
    (edge,) = _edges(report, "orders", "courier")
    assert (edge["status"], edge["fail"]) == ("partial", False)


def test_entry_without_a_key_column_is_counted_and_never_fails(
    source_export: tuple[Path, Path, Path],
) -> None:
    """An entry whose target delivers no key column is counted: an orphan
    planted under it exits 0."""
    _edit_references(source_export[2], "orders", "customer", {"column": None})
    set_one_cell(source_export[1], "orders", "customer", 99)

    code, report = _gate(source_export)

    assert code == 0, report
    assert report["manifest"]["edges_without_key_column"] == 1
    (edge,) = _edges(report, "orders", "customer")
    assert (edge["status"], edge["fail"]) == ("no_key_column", False)


def _remove(manifest: Path) -> None:
    """Delete the manifest."""
    manifest.unlink()


def _truncate(manifest: Path) -> None:
    """Cut the manifest in half."""
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text[: len(text) // 2], encoding="utf-8")


def _bump_version(manifest: Path) -> None:
    """Give the manifest the format version after its own."""
    document = json.loads(manifest.read_text(encoding="utf-8"))
    document["manifest_format_version"] += 1
    manifest.write_text(json.dumps(document), encoding="utf-8")


def _replace_with_a_list(manifest: Path) -> None:
    """JSON that is no manifest document."""
    manifest.write_text("[]", encoding="utf-8")


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (_remove, "could not be opened"),
        (_truncate, "is not JSON"),
        (_bump_version, "manifest_format_version is"),
        (_replace_with_a_list, "manifest_format_version is None"),
    ],
)
def test_unreadable_manifest_is_ungated(
    source_export: tuple[Path, Path, Path],
    damage: Callable[[Path], None],
    reason: str,
) -> None:
    """A manifest that is missing, not JSON, or of an unknown version exits 3
    saying why: never a pass, nor nothing declared."""
    damage(source_export[2])

    code, report = _gate(source_export)

    assert code == 3
    assert report["manifest"]["gated"] is False
    assert reason in report["manifest"]["reason"]
    assert "note" not in report


@pytest.mark.parametrize(
    ("tables", "reason"),
    [
        (None, "no 'tables'"),
        ({}, "'tables' is a dict"),
        ([{"name": "orders"}], "no 'columns'"),
        ([{"name": "orders", "columns": [{"name": "customer"}]}], "no 'references'"),
        (
            [
                {
                    "name": "orders",
                    "columns": [{"name": "customer", "references": ["customers"]}],
                }
            ],
            "no 'table'",
        ),
    ],
    ids=["no_tables", "tables_type", "no_columns", "no_references", "entry_type"],
)
def test_manifest_without_the_shape_the_gate_reads_is_ungated(
    source_export: tuple[Path, Path, Path], tables: object, reason: str
) -> None:
    """A manifest of the known version without the keys the gate reads exits
    3 with a message (None: no `tables` at all), never a traceback."""
    manifest = source_export[2]
    document = json.loads(manifest.read_text(encoding="utf-8"))
    del document["tables"]
    if tables is not None:
        document["tables"] = tables
    manifest.write_text(json.dumps(document), encoding="utf-8")

    code, report = _gate(source_export)

    assert code == 3
    assert report["manifest"]["gated"] is False
    assert "lacks the shape this gate reads" in report["manifest"]["reason"]
    assert reason in report["manifest"]["reason"]


def test_dangling_fk_outranks_an_unreadable_manifest(
    spanning_export: tuple[Path, Path],
) -> None:
    """The config check still runs beside a missing manifest: a dangling `fk`
    exits 1, not 3."""
    config, dataset = spanning_export
    set_one_cell(dataset, "fact_order", "staff_courier_key", _DANGLING_KEY)

    code, report = _gate((config, dataset, dataset.with_name("absent.json")))

    assert code == 1
    assert report["manifest"]["gated"] is False


def test_no_edge_in_either_input_exits_nothing_declared(tmp_path: Path) -> None:
    """Neither the config nor the manifest declares an edge: exit 4."""
    code, report = _gate(_export(tmp_path, _NO_EDGE_CONFIG))

    assert code == 4, report
    assert report["manifest"]["declared_edges"] == 0
    assert "the manifest no reference" in report["note"]


def test_dangling_fk_is_reported_by_both_checks(tmp_path: Path) -> None:
    """A dimensional export's dangling `fk` fails in the config check and in
    the manifest check."""
    export = _export(tmp_path, spanning_dimensional_config_text())
    code, report = _gate(export)
    assert code == 0, report
    set_one_cell(export[1], "fact_order", "staff_courier_key", _DANGLING_KEY)

    code, report = _gate(export)

    assert code == 1
    assert _result(report, "fact_order", "staff_courier_key")["fail"] is True
    assert _failing(report) == ["fact_order.staff_courier_key"]


def test_gate_knows_the_exporters_manifest_version(
    source_export: tuple[Path, Path, Path],
) -> None:
    """The gate's own copy of the version is the one the exporter writes."""
    gate = load_tool("tools/qa/refs_resolve.py", "qa_gate_refs_resolve")
    written = json.loads(source_export[2].read_text(encoding="utf-8"))

    assert gate.KNOWN_MANIFEST_VERSION == written["manifest_format_version"]

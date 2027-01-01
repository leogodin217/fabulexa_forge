"""The reference gate, `tools/qa/refs_resolve.py`, on a query table's links.

Forge refuses a clean export whose link has a value without a row, and counts by
`exporters.query_tables.links_as_text`: a link between two numbers, or between a day
and an instant, by DuckDB's `=`. The gate has that rule in its own words, so it passes
what forge let through, and still fails a value that lost its row.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from itertools import product
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
import yaml
from _support.corrupt_runs import delete_record, run_corrupt
from _support.reference_rows import check_reference_rows
from _support.shop_world import build_shop_emit, export_shop, shop_config

from fabulexa_forge.exporters.companion.reading_guide import COMPARE_AS_TEXT
from fabulexa_forge.exporters.companion.readme import _reference_texts
from fabulexa_forge.exporters.query_tables import links_as_text
from qa._gate_runs import export_to_duckdb, load_tool, run_gate

if TYPE_CHECKING:
    from pathlib import Path

_SAME_TYPE = ("SELECT cents AS id FROM fact_order", "fact_order.cents")
_DECIMAL = ("SELECT cents * 1.0 AS id FROM fact_order", "fact_order.cents")
_DAY = ("SELECT ordered_at::DATE AS id FROM fact_order", "fact_order.ordered_at")


def _linked(query: str, target: str) -> dict[str, object]:
    """The query table `q`, whose `id` links to `target`."""
    return {"name": "q", "key": ["id"], "query": query, "references": {"id": target}}


def _export(
    bundle: Path, *tables: dict[str, object], zone: str = "UTC"
) -> tuple[Path, Path, Path]:
    """(config, dataset, manifest) of a shop's export with these query tables, as the
    command line makes it in `zone`."""
    shape = shop_config(tables)
    document = shape.model_dump(mode="json", by_alias=True, exclude_none=True)
    root = bundle.parent
    config, dataset = export_to_duckdb(
        bundle, yaml.safe_dump(document), root, datetime(2024, 1, 1), zone
    )
    (manifest,) = root.glob("*manifest.json")
    return config, dataset, manifest


def _link(export: tuple[Path, Path, Path]) -> tuple[int, dict[str, Any], list[str]]:
    """The gate's exit code, its result for `q.id`, and every column it fails."""
    config, dataset, manifest = export
    code, report = run_gate(
        "refs_resolve.py", config, dataset, "--manifest", str(manifest)
    )
    edges: list[dict[str, Any]] = report["manifest"]["results"]  # type: ignore[index]
    (link,) = [edge for edge in edges if edge["table"] == "q"]
    return code, link, [f"{e['table']}.{e['column']}" for e in edges if e["fail"]]


@pytest.mark.parametrize(
    ("query", "target"),
    [_SAME_TYPE, _DECIMAL, _DAY],
    ids=["same_type", "decimal_to_integer", "day_to_instant"],
)
def test_a_link_that_forge_counted_passes(
    tmp_path: Path, query: str, target: str
) -> None:
    """All four values are judged and none is lost; the tests' own check of a
    manifest's entries agrees."""
    export = _export(build_shop_emit(tmp_path / "emit"), _linked(query, target))

    code, link, failing = _link(export)

    assert failing == []
    assert code == 0
    assert (link["status"], link["value_count"]) == ("checked", 4)
    assert check_reference_rows(*export[1:]).broken == ()


@pytest.mark.parametrize(
    ("link", "damage", "lost"),
    [
        (_SAME_TYPE, "UPDATE q SET id = 1001 WHERE id = 1000", "1001"),
        (_DECIMAL, "UPDATE q SET id = 1000.4 WHERE id = 1000", "1000.4"),
        (
            _DAY,
            "UPDATE fact_order SET ordered_at = ordered_at + INTERVAL 6 HOUR"
            " WHERE ordered_at::DATE = DATE '2024-01-06'",
            "2024-01-06",
        ),
    ],
    ids=["same_type", "decimal_to_integer", "day_to_instant"],
)
def test_a_lost_value_fails(
    tmp_path: Path, link: tuple[str, str], damage: str, lost: str
) -> None:
    """One value without a row fails the gate, and is the one it shows. `1000.4` is not
    the whole number it rounds to, nor a day an instant later on that day."""
    export = _export(build_shop_emit(tmp_path / "emit"), _linked(*link))
    with duckdb.connect(str(export[1])) as con:
        con.execute(damage)

    code, edge, failing = _link(export)

    assert code == 1
    assert failing == ["q.id"]
    assert (edge["orphan_value_count"], edge["orphan_sample"]) == (1, [lost])
    assert len(check_reference_rows(*export[1:]).broken) == 1


def test_a_link_lost_on_a_corrupted_bundle_fails(tmp_path: Path) -> None:
    """Forge writes the table there and only gives notice: the return's 1000.0 has no
    order any more, and the gate says so."""
    shop = build_shop_emit(tmp_path / "emit")
    deleted = delete_record("records__order", "o001")
    bundle = run_corrupt(shop, [deleted], tmp_path / "dirty", seed=1)
    query = "SELECT cents * 1.0 AS id FROM fact_return"

    code, edge, failing = _link(_export(bundle, _linked(query, "fact_order.cents")))

    assert code == 1
    assert failing == ["q.id"]
    assert edge["orphan_sample"] == ["1000.0"]


@pytest.mark.parametrize("zone", ["UTC", "America/New_York"])
def test_an_instants_text_is_the_exports(tmp_path: Path, zone: str) -> None:
    """An instant with a zone against a text is compared as text, in the zone forge
    counted in. Read in the computer's own zone, at least one of these two exports would
    lose every value, whatever that zone is."""
    instant = "SELECT ordered_at::TIMESTAMPTZ AS id FROM fact_order"
    texts = {
        "name": "t",
        "key": ["k"],
        "query": "SELECT ordered_at::TIMESTAMPTZ::VARCHAR AS k FROM fact_order",
    }
    shop = build_shop_emit(tmp_path / "emit")
    export = _export(shop, texts, _linked(instant, "t.k"), zone=zone)

    code, edge, failing = _link(export)

    assert check_reference_rows(*export[1:]).broken == ()
    assert failing == []
    assert (code, edge["value_count"]) == (0, 4)


@pytest.mark.parametrize(
    ("anchor", "reason"),
    [
        ({"timezone": "No/Where"}, "time zone cannot be set"),
        ({}, "no 'timezone'"),
    ],
    ids=["unknown", "missing"],
)
def test_a_manifest_without_a_usable_zone_is_ungated(
    tmp_path: Path, anchor: dict[str, str], reason: str
) -> None:
    """The gate cannot compare as forge did: exit 3, neither a pass nor a defect."""
    shop = build_shop_emit(tmp_path / "emit")
    config, dataset, manifest = _export(shop, _linked(*_SAME_TYPE))
    document = json.loads(manifest.read_text(encoding="utf-8"))
    document["anchor"] = anchor
    manifest.write_text(json.dumps(document), encoding="utf-8")

    code, report = run_gate("refs_resolve.py", config, dataset, "--manifest", manifest)

    assert code == 3
    assert reason in report["manifest"]["reason"]  # type: ignore[index]


def test_the_gate_compares_by_forges_rule(tmp_path: Path) -> None:
    """The gate's copy of the rule gives forge's answer for every two types DuckDB
    has: for a query table the one it counts by, and for it and any other table the one by
    which the README says "compare as text"."""
    gate = load_tool("tools/qa/refs_resolve.py", "qa_gate_refs_resolve")
    with duckdb.connect() as con:
        named = con.execute("SELECT DISTINCT logical_type FROM duckdb_types()")
        types = sorted({name for (name,) in named.fetchall()})
    assert {"HUGEINT", "TIMESTAMP_NS", "TIMESTAMP WITH TIME ZONE"} <= set(types)
    types += ["DECIMAL(18,3)", "DECIMAL(5,0)", "DECIMAL(18,3)[]", "DATE[]"]

    pairs = list(product(types, repeat=2))

    of_query = {pair: gate.compares_as_text(*pair, of_query=True) for pair in pairs}
    assert of_query == {pair: links_as_text(*pair) for pair in pairs}

    shop = build_shop_emit(tmp_path / "emit")
    config = shop_config([_linked(*_SAME_TYPE)])
    report = export_shop(shop, config, tmp_path / "shop.duckdb", "duckdb")
    tables = {table.name: table for table in report.tables}
    for name, column, target, key in (
        ("q", "id", "fact_order", "cents"),
        ("fact_order", "customer_id", "dim_customer", "customer_id"),
    ):
        for one, other in pairs:
            typed = {target: replace(tables[target], columns=((key, other),))}
            text, _ = _reference_texts(tables[name], column, one, typed)
            assert text is not None
            by_gate = gate.compares_as_text(one, other, of_query=name == "q")
            assert (COMPARE_AS_TEXT in text) == by_gate, (name, one, other)

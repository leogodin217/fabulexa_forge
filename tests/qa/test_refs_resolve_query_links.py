"""The reference gate, `tools/qa/refs_resolve.py`, on a query table's links.

Forge refuses a clean export whose link has a value without a row, and counts by
`exporters.query_tables.links_as_text`: a link between two numbers, or between a day
and an instant, by DuckDB's `=`. The gate has that rule in its own words, so it passes
what forge let through, and still fails a value that lost its row.
"""

from __future__ import annotations

from itertools import product
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
import yaml
from _support.reference_rows import check_reference_rows
from _support.shop_world import build_shop_emit, export_shop, shop_config

from fabulexa_forge.exporters.query_tables import links_as_text
from qa._gate_runs import load_tool, run_gate

if TYPE_CHECKING:
    from pathlib import Path

_SAME_TYPE = ("SELECT cents AS id FROM fact_order", "fact_order.cents")
_DECIMAL = ("SELECT cents * 1.0 AS id FROM fact_order", "fact_order.cents")
_DAY = ("SELECT ordered_at::DATE AS id FROM fact_order", "fact_order.ordered_at")


def _export(tmp_path: Path, query: str, target: str) -> tuple[Path, Path, Path]:
    """(config, dataset, manifest) of the shop with the query table `q`, whose `id`
    links to `target`."""
    bundle = build_shop_emit(tmp_path / "emit")
    table = {"name": "q", "key": ["id"], "query": query, "references": {"id": target}}
    shape = shop_config([table])
    dataset = tmp_path / "shop.duckdb"
    export_shop(bundle, shape, dataset, "duckdb")
    (manifest,) = tmp_path.glob("*manifest.json")
    config = tmp_path / "config.yaml"
    document = shape.model_dump(mode="json", by_alias=True, exclude_none=True)
    config.write_text(yaml.safe_dump(document), encoding="utf-8")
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
    export = _export(tmp_path, query, target)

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
    export = _export(tmp_path, *link)
    with duckdb.connect(str(export[1])) as con:
        con.execute(damage)

    code, edge, failing = _link(export)

    assert code == 1
    assert failing == ["q.id"]
    assert (edge["orphan_value_count"], edge["orphan_sample"]) == (1, [lost])
    assert len(check_reference_rows(*export[1:]).broken) == 1


def test_the_gate_compares_by_forges_rule() -> None:
    """The gate's copy of the rule gives forge's answer for every two types DuckDB
    has. Any other table's entry is text as soon as the types differ, which is what the
    README says of it."""
    gate = load_tool("tools/qa/refs_resolve.py", "qa_gate_refs_resolve")
    with duckdb.connect() as con:
        named = con.execute("SELECT DISTINCT logical_type FROM duckdb_types()")
        types = sorted({name for (name,) in named.fetchall()})
    assert {"HUGEINT", "TIMESTAMP_NS", "TIMESTAMP WITH TIME ZONE"} <= set(types)
    types += ["DECIMAL(18,3)", "DECIMAL(5,0)", "DECIMAL(18,3)[]", "DATE[]"]

    pairs = list(product(types, repeat=2))

    of_query = {pair: gate.compares_as_text(*pair, of_query=True) for pair in pairs}
    assert of_query == {pair: links_as_text(*pair) for pair in pairs}
    of_others = {pair: gate.compares_as_text(*pair, of_query=False) for pair in pairs}
    assert of_others == {(one, other): one != other for one, other in pairs}

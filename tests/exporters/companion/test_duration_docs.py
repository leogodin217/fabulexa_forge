"""What the README and the manifest say of a column under a `duration` election.

The emit documents its nanoseconds: their unit is `ns` and its declared values
count them. The column holds whole days, so both files give it the elected unit
and none of those values; its description is the emit's.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.computed_columns import exported_column_docs
from _support.sidecar_builder import enum_options
from _support.typed_places import execute, write_bundle
from _support.typed_world import CHANGED_AT, DAY_NS, GADGET_IDS

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_DESCRIPTION = "How long the gadget is lent for."


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    """The typed world, every `qty` a documented length: nine days, then ten."""
    first, last = str(9 * DAY_NS), str(10 * DAY_NS)
    texts = {
        (gadget, "qty", instant): length
        for gadget in GADGET_IDS
        for instant, length in ((0, first), (CHANGED_AT, last))
    }
    emit_dir = write_bundle(tmp_path, texts)
    execute(emit_dir, f'UPDATE "records__gadget" SET "prop__qty" = {last}')
    sidecar_path = emit_dir / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    (column,) = (
        column
        for table in sidecar["tables"]
        for column in table["columns"]
        if (table["name"], column["name"]) == ("records__gadget", "prop__qty")
    )
    column.update(description=_DESCRIPTION, unit="ns")
    sidecar["enum_domains"]["gadget"]["qty"] = enum_options(first, last)
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")
    return emit_dir


def _source(elected: bool) -> dict[str, object]:
    """A state table `gadgets` publishing `qty`."""
    table: dict[str, object] = {"name": "gadgets", "kind": "gadget"}
    if elected:
        table["render"] = {"prop__qty": {"duration": "days"}}
    return {"title": "T", "mode": "source", "source": {"tables": [table]}}


def _dimensional(elected: bool) -> dict[str, object]:
    """A type-1 dimension `gadgets` publishing `qty`."""
    read = (
        {"derived": {"duration": {"from": "prop__qty", "unit": "days"}}}
        if elected
        else {"from": "prop__qty"}
    )
    table = {
        "name": "gadgets",
        "role": "dim",
        "source": {"grain": "records", "kind": "gadget"},
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}, {"name": "qty", **read}],
    }
    return {"title": "T", "mode": "dimensional", "dimensional": {"tables": [table]}}


@pytest.mark.parametrize("config", [_source, _dimensional])
@pytest.mark.parametrize(("elected", "unit"), [(True, "days"), (False, "ns")])
def test_unit_and_values_follow_the_election(
    bundle: Path,
    tmp_path: Path,
    config: Callable[[bool], dict[str, object]],
    elected: bool,
    unit: str,
) -> None:
    """An elected column has the unit it is published in and no declared values;
    an unelected one keeps the emit's `ns` and its values."""
    written = config(elected)
    out = tmp_path / "out"

    docs = exported_column_docs(bundle, written, out)

    assert docs["gadgets", "qty"] == (_DESCRIPTION, unit)
    manifest = json.loads((out / f"{written['mode']}-manifest.json").read_text())
    (entry,) = (
        column for column in manifest["tables"][0]["columns"] if column["name"] == "qty"
    )
    assert entry["type"] == "BIGINT"
    assert (entry["enum_options"] is None) is elected

"""What an export's README and manifest say of each column, read back, and a
dimensional config over the spanning fixture (`write_spanning`) holding every
computed column mode, with the documentation each one carries."""

from __future__ import annotations

import copy
import json
from typing import TYPE_CHECKING

import yaml

from fabulexa_forge.cli import main
from fabulexa_forge.config.models import ExportConfig

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

ColumnKey = tuple[str, str]
"""(output table, output column)."""

_CONFIG = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: dim_order
      role: dim
      scd: type1
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
    - name: fact_order_state
      role: fact
      source: {grain: history_point, kind: order, property: state__fulfilment}
      key: [order_id, changed]
      columns:
        - {name: order_id, fk: {to: dim_order, via: reference}}
        - {name: changed, from: sim_time}
        - {name: state, from: value}
        - {name: step, derived: {ordinal: {partition_by: order_id, order_by: changed}}}
        - name: since_placed
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {property: state__fulfilment, value: placed}
              start_source: sim_time
              end_source: sim_time
              unit: seconds
        - name: since_placed_interval
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {property: state__fulfilment, value: placed}
              start_source: sim_time
              end_source: sim_time
              as: interval
        - {name: note, "null": true}
"""

COMPUTED_DOCS: dict[ColumnKey, tuple[str, str | None]] = {
    ("dim_customer", "valid_from"): ("When this version took effect.", "ns"),
    ("dim_customer", "valid_to"): (
        "When this version stopped being current; NULL while it is.",
        "ns",
    ),
    ("fact_order_state", "order_id"): (
        "Which `dim_order` this row belongs to; NULL when there is none in that table.",
        None,
    ),
    ("fact_order_state", "step"): (
        "Position of the row within its `order_id`, from 1, in `changed` order.",
        None,
    ),
    ("fact_order_state", "since_placed"): (
        "Time from the matching event to this one.",
        "seconds",
    ),
    ("fact_order_state", "since_placed_interval"): (
        "Time from the matching event to this one.",
        None,
    ),
}
"""Each computed column's (description, unit) with no anchor, the window
bounds rendering as raw integers."""


def computed_columns_config(
    *,
    descriptions: "Mapping[ColumnKey, str] | None" = None,
    sim_period_ns: int | None = None,
) -> ExportConfig:
    """The shared config, parsed.

    Args:
        descriptions: Author descriptions to add, by column.
        sim_period_ns: The drip's period; None for a config with no
            `incremental` block.

    Returns:
        The parsed config.
    """
    data = copy.deepcopy(yaml.safe_load(_CONFIG))
    for table in data["dimensional"]["tables"]:
        for column in table["columns"]:
            text = (descriptions or {}).get((table["name"], column["name"]))
            if text is not None:
                column["description"] = text
    if sim_period_ns is not None:
        data["incremental"] = {"sim_period_ns": sim_period_ns}
    return ExportConfig.model_validate(data)


def manifest_column_docs(
    manifest_path: "Path",
) -> dict[ColumnKey, tuple[str | None, str | None]]:
    """Every column's (description, unit) as a manifest file states it."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return {
        (table["name"], column["name"]): (column["description"], column["unit"])
        for table in manifest["tables"]
        for column in table["columns"]
    }


def readme_column_docs(readme_path: "Path") -> dict[ColumnKey, str]:
    """Every column's text as a README file states it, `[unit]` included and
    listed values left out; empty for a column with none."""
    docs: dict[ColumnKey, str] = {}
    table = ""
    for line in readme_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("### "):
            table = line.removeprefix("### ")
        elif line.startswith("- `") and "` (" in line:
            head, _, text = line.partition("): ")
            docs[(table, head.split("`")[1])] = text.partition("Values: `")[0].rstrip()
    return docs


def readme_text(description: str | None, unit: str | None) -> str:
    """A column's README text for its manifest (description, unit)."""
    return " ".join(
        part for part in (description, None if unit is None else f"[{unit}]") if part
    )


def agreed_column_docs(
    out_dir: "Path", mode: str
) -> dict[ColumnKey, tuple[str | None, str | None]]:
    """Every column's (description, unit) in a CSV export's manifest, having
    checked that its README states the same text for every column."""
    docs = manifest_column_docs(out_dir / f"{mode}-manifest.json")
    assert readme_column_docs(out_dir / f"{mode}-readme.md") == {
        key: readme_text(*doc) for key, doc in docs.items()
    }
    return docs


def exported_column_docs(
    emit_dir: "Path", config: "Mapping[str, object]", out_dir: "Path"
) -> dict[ColumnKey, tuple[str | None, str | None]]:
    """Export `emit_dir` through the CLI as CSV; `agreed_column_docs` of it.

    Args:
        emit_dir: The emit to export.
        config: The export config, as an author writes it.
        out_dir: The output directory (must not exist); the config is written
            beside it.

    Returns:
        Every column's (description, unit).
    """
    config_path = out_dir.with_suffix(".yaml")
    config_path.write_text(yaml.safe_dump(dict(config)), encoding="utf-8")
    argv = ["export", str(emit_dir), str(config_path), str(out_dir), "--fmt", "csv"]
    assert main(argv) == 0
    return agreed_column_docs(out_dir, str(config["mode"]))

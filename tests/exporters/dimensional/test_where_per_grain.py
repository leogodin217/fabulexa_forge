"""Dimensional `source.where` on every grain; `filter` / `value` retired.

- `filter:` and `value:` are refused at parse, naming the new spelling.
- A records `where` loads; a history grain's `where` takes exactly the key
  `value`, refused at the table's `source` path otherwise.
- `history_point` `where: {value: [a, b]}` exports the bytes the pre-rename
  `value: [a, b]` exported (Claim 32).
- `history_interval` `where: {value: v}` narrows the intervals AFTER they are
  formed over the whole series: each kept interval ends at the series' next
  change, whatever that value is (Claim 31).
"""

from __future__ import annotations

import csv
import hashlib
import io
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from pydantic import ValidationError

from fabulexa_forge import cli
from fabulexa_forge.config.models import ExportConfig

if TYPE_CHECKING:
    from pathlib import Path

# sha256 of `fact_status_point.csv` exported with the pre-rename `value: [a, b]`
# on `write_status_emit`'s fixture, captured at commit ade16a9 (the unedited tree).
CLAIM_32_DIGEST = "211e36a8ff2670917ce8c7f031077113b7c45c306b7fbc315c4dc6361725dbee"

_WIDGET = TypeDecl(
    name="widget",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)

_HISTORY_POINT_CONFIG = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: fact_status_point
      role: fact
      source:
        grain: history_point
        kind: widget
        property: status
        where: {value: [a, b]}
      key: [widget_id, recorded_at]
      columns:
        - {name: widget_id, from: record_id}
        - {name: status, from: value}
        - {name: recorded_at, from: sim_time}
"""

_HISTORY_INTERVAL_CONFIG = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: fact_status_interval
      role: fact
      source:
        grain: history_interval
        kind: widget
        property: status
        where: {value: v}
      key: [widget_id, entered_at]
      columns:
        - {name: widget_id, from: record_id}
        - {name: status, from: value}
        - {name: entered_at, from: sim_time}
        - {name: exited_at, from: lead_sim_time}
"""


def write_status_emit(emit_dir: Path) -> None:
    """Write the fixture emit: w1's status a@0 -> v@10 -> b@20 -> v@30, w2's
    v@5 -> a@15.

    Args:
        emit_dir: The (existing) emit directory to write into.
    """
    write_emit(
        emit_dir,
        types=(_WIDGET,),
        rows={
            "records__widget": [
                {**structural_row("w1", 0, 0, 30, "listed", None), "prop__status": "v"},
                {**structural_row("w2", 1, 5, 15, "listed", None), "prop__status": "a"},
            ],
            "history": [
                history_row("widget", "w1", "status", 0, "a"),
                history_row("widget", "w1", "status", 10, "v"),
                history_row("widget", "w1", "status", 20, "b"),
                history_row("widget", "w1", "status", 30, "v"),
                history_row("widget", "w2", "status", 5, "v"),
                history_row("widget", "w2", "status", 15, "a"),
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 30, "replication": ""},
        ),
    )


def export_csv(tmp_path: Path, table: str, config_text: str) -> bytes:
    """Export the fixture emit with `config_text` as CSV; return `table`'s bytes.

    Args:
        tmp_path: A scratch directory for the emit, config and output.
        table: The output table whose CSV is read back.
        config_text: The export config YAML.

    Returns:
        The table's CSV bytes.
    """
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_status_emit(emit_dir)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(config_text)
    out = tmp_path / "out"
    out.mkdir()
    code = cli.main(
        ["export", str(emit_dir), str(config_path), str(out), "--fmt", "csv"]
    )
    assert code == 0
    return (out / f"{table}.csv").read_bytes()


def config_with_source(source: str) -> dict[str, object]:
    """A one-table dimensional config whose `source` is the flow-YAML `source`.

    Args:
        source: The table's `source` mapping, written as YAML flow text.

    Returns:
        The parsed (not yet validated) config mapping.
    """
    loaded: dict[str, object] = yaml.safe_load(
        "title: Test export\nmode: dimensional\ndimensional:\n  tables:\n"
        "    - {name: t, role: fact, key: [i],"
        " columns: [{name: i, from: record_id}],"
        f" source: {source}}}\n"
    )
    return loaded


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "{grain: records, kind: widget, filter: {prop__status: v}}",
            "`filter` is renamed: write `where: {…}`",
        ),
        (
            "{grain: history_point, kind: widget, property: status, value: v}",
            "`value` is renamed: write `where: {value: …}`",
        ),
    ],
)
def test_retired_field_refused_naming_new_spelling(source: str, message: str) -> None:
    """`filter` and `value` are refused at parse; the error names `where`."""
    with pytest.raises(ValidationError, match=message.replace("{", r"\{")):
        ExportConfig.model_validate(config_with_source(source))


def test_records_where_loads() -> None:
    """A records grain's `where` over a records column parses."""
    config = ExportConfig.model_validate(
        config_with_source("{grain: records, kind: widget, where: {prop__status: v}}")
    )

    assert config.dimensional is not None
    assert config.dimensional.tables[0].source.where == {"prop__status": "v"}


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_history_where_key_other_than_value_refused(grain: str) -> None:
    """A history grain's `where` naming a key other than `value` is refused at
    the table's `source` path."""
    with pytest.raises(ValidationError) as excinfo:
        ExportConfig.model_validate(
            config_with_source(
                f"{{grain: {grain}, kind: widget, property: status,"
                " where: {prop__status: v}}"
            )
        )

    (error,) = excinfo.value.errors()
    assert error["loc"] == ("dimensional", "tables", 0, "source")
    assert "takes exactly the key 'value'" in error["msg"]


def test_history_point_where_value_bytes_match_pre_rename(tmp_path: Path) -> None:
    """`where: {value: [a, b]}` exports the pre-rename `value: [a, b]` bytes."""
    data = export_csv(tmp_path, "fact_status_point", _HISTORY_POINT_CONFIG)

    assert hashlib.sha256(data).hexdigest() == CLAIM_32_DIGEST


def test_history_interval_where_value_keeps_full_spans(tmp_path: Path) -> None:
    """`where: {value: v}` keeps w1's two `v` intervals, ending at the change
    to `b` (20) and at the series' end (open), and w2's ending at `a` (15)."""
    data = export_csv(tmp_path, "fact_status_interval", _HISTORY_INTERVAL_CONFIG)
    rows = list(csv.reader(io.StringIO(data.decode())))

    assert rows == [
        ["widget_id", "status", "entered_at", "exited_at"],
        ["w1", "v", "10", "20"],
        ["w1", "v", "30", ""],
        ["w2", "v", "5", "15"],
    ]

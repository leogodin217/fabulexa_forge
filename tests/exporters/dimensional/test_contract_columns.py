"""The contract-added columns' presentation on the spanning fixture (claims 47-51).

Each test exports one dimensional table over the spanning dimensional fixture
(`conftest.py`'s `spanning_dir`; `_spanning.py` names the witness records) to
DuckDB and reads it back.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.notices import discard_notice_sink

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path


def _export(emit_dir: Path, out_path: Path, table: dict[str, object]) -> None:
    """Export the one declared `table` over the emit to DuckDB at `out_path`."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [table]},
        }
    )
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            config,
            out_path,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )


def _export_rows(
    emit_dir: Path, out_path: Path, table: dict[str, object]
) -> list[tuple[object, ...]]:
    """Export `table` and return its rows ordered by every column."""
    _export(emit_dir, out_path, table)
    with duckdb.connect(str(out_path), read_only=True) as conn:
        return conn.execute(f'SELECT * FROM "{table["name"]}" ORDER BY ALL').fetchall()


def _records_table(
    name: str, kind: str, columns: list[dict[str, object]]
) -> dict[str, object]:
    """A type-1 records dim keyed on `id`, which projects `record_id`."""
    return {
        "name": name,
        "role": "dim",
        "scd": "type1",
        "source": {"grain": "records", "kind": kind},
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}, *columns],
    }


def _history_table(grain: str, kind: str, prop: str) -> dict[str, object]:
    """A history fact over `kind.prop`: id, sim_time, value (and lead_sim_time
    on the interval grain)."""
    columns: list[dict[str, object]] = [
        {"name": "id", "from": "record_id"},
        {"name": "at", "from": "sim_time"},
        {"name": "value", "from": "value"},
    ]
    if grain == "history_interval":
        columns.append({"name": "until", "from": "lead_sim_time"})
    return {
        "name": "fact_history",
        "role": "fact",
        "source": {"grain": grain, "kind": kind, "property": prop},
        "key": ["id", "at"],
        "columns": columns,
    }


def test_origin_and_origin_number_project_contract_values(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Claim 47: `from: origin` and `from: origin_number` project each
    customer's contract values row for row."""
    rows = _export_rows(
        spanning_dir,
        tmp_path / "out.duckdb",
        _records_table(
            "dim_customer",
            "customer",
            [
                {"name": "origin", "from": "origin"},
                {"name": "origin_number", "from": "origin_number"},
            ],
        ),
    )
    assert rows == [("k01", "listed", None), ("k02", "arrives:signup", 0)]


def test_ref_kind_sibling_projects_contract_values(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Claim 47: `from: ref_kind__subject`, the decision kind's constant
    sibling, projects each decision's subject kind row for row."""
    rows = _export_rows(
        spanning_dir,
        tmp_path / "out.duckdb",
        _records_table(
            "dim_decision",
            "engine__decision",
            [
                {"name": "subject_kind", "from": "ref_kind__subject"},
                {"name": "subject", "from": "prop__subject"},
            ],
        ),
    )
    assert rows == [("x01", "customer", "k01"), ("x02", "order", "o03")]


def test_value_map_relabels_origin_and_unmapped_renders_null(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Claim 48: `derived: value_map` over `origin` relabels each mapped
    origin id; the unmapped `arrives:phone` renders NULL."""
    rows = _export_rows(
        spanning_dir,
        tmp_path / "out.duckdb",
        _records_table(
            "dim_order",
            "order",
            [
                {
                    "name": "channel",
                    "derived": {
                        "value_map": {
                            "from": "origin",
                            "map": {"arrives:web": "Web order"},
                        }
                    },
                }
            ],
        ),
    )
    assert rows == [("o01", "Web order"), ("o02", None), ("o03", "Web order")]


def test_history_interval_over_lifecycle_state(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Claim 49: a `history_interval` fact over `state__fulfilment` yields one
    row per state interval, NULL before o03's delayed lifecycle start and
    `lead_sim_time` NULL on each record's last interval."""
    rows = _export_rows(
        spanning_dir,
        tmp_path / "out.duckdb",
        _history_table("history_interval", "order", "state__fulfilment"),
    )
    assert rows == [
        ("o01", 5, "placed", 30),
        ("o01", 30, "dispatched", 60),
        ("o01", 60, "delivered", None),
        ("o02", 25, "placed", 30),
        ("o02", 30, "dispatched", None),
        ("o03", 20, None, 50),
        ("o03", 50, "placed", None),
    ]


def test_slice_only_entered_column_refused(spanning_dir: Path, tmp_path: Path) -> None:
    """Claim 50: reading `prop__entered__fulfilment` (slice_only by default)
    is refused by SliceOnlyColumnRefused."""
    table = _records_table(
        "dim_order", "order", [{"name": "entered", "from": "prop__entered__fulfilment"}]
    )
    with pytest.raises(ExportError, match="temporal_class: slice_only"):
        _export(spanning_dir, tmp_path / "out.duckdb", table)


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_tracked_any_kind_value_projects_verbatim(
    spanning_dir: Path, tmp_path: Path, grain: str
) -> None:
    """Claim 51: a history table over the tracked any-kind `head` projects
    `value` as `<kind>:<id>` verbatim."""
    rows = _export_rows(
        spanning_dir,
        tmp_path / "out.duckdb",
        _history_table(grain, "engine__queue", "head"),
    )
    assert [row[:3] for row in rows] == [
        ("q01", 0, None),
        ("q02", 10, None),
        ("q02", 20, "order:o03"),
        ("q02", 60, "customer:k02"),
    ]

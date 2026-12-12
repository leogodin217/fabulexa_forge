#!/usr/bin/env python
"""
Demo: the dimensional history-point grain renders a total row order.

1. Writes a synthetic emit whose five `unit.status` history rows for one record
   are inserted in reverse `sim_time` order.
2. Exports the embedded dimensional config to CSV twice.
3. Prints the history-point table, asserts it is ordered by `sim_time`, and
   asserts the two exports are byte-identical.

Sprint: defects-visible-1
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/defects-visible-1/demos/phase_1_grain_order.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

SAMPLE_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: fact_status
      role: fact
      source:
        grain: history_point
        kind: unit
        property: status
      key: [unit_id, changed_at]
      columns:
        - {name: unit_id, from: record_id}
        - {name: changed_at, from: sim_time}
        - {name: status, from: value}
"""

_HISTORY_REVERSED = [(50, "e"), (40, "d"), (30, "c"), (20, "b"), (10, "a")]


def _write_emit(dest: Path) -> None:
    """One `unit` record whose status history is inserted newest first."""
    dest.mkdir()
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="unit",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__status",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                ),
            ),
        ),
        rows={
            "records__unit": [
                {
                    **structural_row("u01", 0, 0, 50, "listed", None),
                    "prop__status": "e",
                }
            ],
            "history": [
                history_row("unit", "u01", "status", sim_time, value)
                for sim_time, value in _HISTORY_REVERSED
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )


def _export(emit_dir: Path, out: Path, config: ExportConfig) -> bytes:
    """Export `config` to CSV under `out`; return fact_status.csv's bytes."""
    out.mkdir()
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit, config, out, "csv", None, discard_notice_sink, None, supplements=()
        )
    return (out / "fact_status.csv").read_bytes()


def main() -> int:
    config = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        _write_emit(root / "emit")
        print("history rows inserted (sim_time, value):", _HISTORY_REVERSED)

        first = _export(root / "emit", root / "run1", config)
        second = _export(root / "emit", root / "run2", config)

    print("fact_status.csv:")
    print(first.decode(), end="")
    times = [int(line.split(",")[1]) for line in first.decode().splitlines()[1:]]
    assert times == sorted(times), f"not ordered by sim_time: {times}"
    assert first == second, "two exports differ"
    print("SUCCESS: two exports byte-identical and ordered by sim_time")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

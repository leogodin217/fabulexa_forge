#!/usr/bin/env python
"""
Demo: the Decision 21 diagnosis of the security-logs windowed source peak, and
the landed fix's identical output on a day drip of the recipe emit.

1. Prints `REPORT.md`'s outcome line and `peaks.json`'s stage table for window
   13 (the real-emit kit's diagnosis, measured under `gate --exclusive`), and
   asserts that one stage is named with a share in (0, 1].
2. Builds the recipe emit, drips a source config whose event log audits a
   records source (`patient`) and a membership source
   (`team.capacity__holders`) by day, and prints each window's delivered
   event-log rows beside the one-shot log of the emit sliced at the window's
   end cutoff minus the one sliced at its start cutoff, asserting equality.
   The config is embedded: the `source-log-only` recipe audits
   `queue.waiters`, which the recipe world names only after Phase 2.

Sprint: recipe-world-and-windowed-check
Phase: 1

Run from the worktree root:
    uv run python \
        docs/sprints/recipe-world-and-windowed-check/demos/phase_1_window_peak.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.slice_emit import slice_emit  # noqa: E402
from recipes._recipe_fixture import DAY, build_recipe_emit  # noqa: E402

from fabulexa_forge.anchor import (  # noqa: E402
    EffectiveAnchor,
    resolve_effective_anchor,
)
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.source.engine import export_source  # noqa: E402
from fabulexa_forge.exporters.source.events import EVENT_LOG_COLUMNS  # noqa: E402
from fabulexa_forge.incremental.driver import export_incremental_next  # noqa: E402
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

DIAGNOSIS = (
    Path.home()
    / ".claude/handoffs/shared-surfaces-and-windowed-export/real-emit/diagnosis"
)

SAMPLE_CONFIG = """
mode: source
source:
  events:
    name: audit_log
    sources:
      - kind: patient
      - membership: {kind: team, property: capacity__holders}
incremental: {period: day}
"""

#: The recipe emit's data spans days 1..3; sliced at the end of day 4 the drip
#: drains after four day-windows.
TAPE_END = 4 * DAY - 1
WINDOWS = 4


def show_diagnosis() -> None:
    """Print the outcome line and window 13's stage table; check the named stage."""
    report = (DIAGNOSIS / "REPORT.md").read_text()
    outcome = next(line for line in report.splitlines() if line.startswith("Outcome:"))
    print(outcome)
    peaks = json.loads((DIAGNOSIS / "peaks.json").read_text())
    print(f"\nwindow 13 ({peaks['threads']} threads): peak {peaks['peak_gib']} GiB")
    for stage in peaks["stages"]:
        print(
            f"  {stage['stage']:<40} peak {stage['peak_gib']:>7} GiB"
            f"  share {stage['share']}"
        )
    named = peaks["named_stage"]
    print(f"\nnamed stage: {named['stage']} (share {named['share']})")
    print(f"construct:   {named['construct']}")
    assert named["stage"], "no stage named"
    assert 0 < named["share"] <= 1, named["share"]


def anchor_of(emit: Emit) -> EffectiveAnchor:
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def log_rows(db: Path) -> list[tuple[object, ...]]:
    cols = ", ".join(f'"{c}"' for c in EVENT_LOG_COLUMNS)
    with duckdb.connect(str(db), read_only=True) as conn:
        return conn.execute(f"SELECT {cols} FROM audit_log ORDER BY rowid").fetchall()


def one_shot_log_at(
    config: ExportConfig, emit_dir: Path, cutoff: int, work: Path
) -> list[tuple[object, ...]]:
    if cutoff < 0:
        return []
    out = work / f"one_shot_{cutoff}.duckdb"
    if out.exists():
        return log_rows(out)
    sliced = slice_emit(emit_dir, work / f"sliced_{cutoff}", cutoff)
    with open_emit(sliced) as emit:
        anchor = anchor_of(emit)
        export_source(emit, config, out, "duckdb", anchor, lambda _: None, None)
    return log_rows(out)


def show_recipe_drip(work: Path) -> None:
    """Drip by day; each window's rows equal the one-shot difference at its cutoffs."""
    config = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
    build_recipe_emit(work / "recipe")
    emit_dir = slice_emit(work / "recipe", work / "bounded", TAPE_END)
    warehouse = work / "warehouse.duckdb"
    delivered_so_far = 0
    for _ in range(WINDOWS):
        with open_emit(emit_dir) as emit:
            outcome = export_incremental_next(
                emit,
                config,
                warehouse,
                "duckdb",
                anchor_of(emit),
                lambda _: None,
                None,
                supplements=(),
            )
        assert outcome.status == "emitted", outcome.status
        rows = log_rows(warehouse)
        delivered = rows[delivered_so_far:]
        delivered_so_far = len(rows)
        with duckdb.connect(str(warehouse), read_only=True) as conn:
            bounds = conn.execute(
                "SELECT label, start_ns, end_ns FROM _export_windows"
                " ORDER BY window_index DESC LIMIT 1"
            ).fetchone()
        assert bounds is not None
        label, start_ns, end_ns = bounds
        at_end = one_shot_log_at(config, emit_dir, end_ns - 1, work)
        at_start = one_shot_log_at(config, emit_dir, start_ns - 1, work)
        expected = at_end[len(at_start) :]
        print(
            f"\n{label}: delivered {len(delivered)}"
            f" | one-shot difference {len(expected)}"
        )
        for got, want in zip(delivered, expected, strict=True):
            print(f"  {got[:4]}  |  {want[:4]}")
        assert at_end[: len(at_start)] == at_start
        assert delivered == expected


def main() -> int:
    show_diagnosis()
    with tempfile.TemporaryDirectory() as tmp:
        show_recipe_drip(Path(tmp))
    print(
        "\nSUCCESS: one stage named with its share;"
        " every window equals its one-shot difference"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

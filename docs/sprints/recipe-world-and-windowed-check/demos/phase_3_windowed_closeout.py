#!/usr/bin/env python
"""
Demo: the windowed closeout -- the horizon suite without `base.slice_at`
cases, the corrected `where`-narrowed source drip, and the ledger after it.

1. Collects `tests/incremental/test_horizon_acceptance.py` and prints its
   case ids, asserting no case names the `base-slice-at` recipe.
2. Exports the windowed source fixture's `where`-narrowed event log
   (`where` keyed on the source column `prop__amount`) once over the whole
   tape and once per window, and prints the windowed vs full `id` per item
   (they must agree: `id` is tape-anchored, not renumbered per window).
3. Prints the remaining port-ledger areas and their sizes, asserting the
   `incremental`, `exporters` and `writers` areas are gone.

Sprint: recipe-world-and-windowed-check
Phase: 3

Run from the worktree root:
    uv run python \
        docs/sprints/recipe-world-and-windowed-check/demos/phase_3_windowed_closeout.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402

from exporters.source._source_emits import (  # noqa: E402
    build_windowed_source_test_emit,
    windowed_test_windows,
)
from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.incremental.driver import export_window  # noqa: E402
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

HORIZON_SUITE = "tests/incremental/test_horizon_acceptance.py"
LEDGER = Path.cwd() / "tests" / "port_ledger.yaml"
CLOSED_AREAS = ("incremental", "exporters", "writers")

NARROWED_CONFIG = ExportConfig.model_validate(
    {
        "mode": "source",
        "source": {
            "events": {
                "name": "audit_log",
                "sources": [
                    {"kind": "order", "where": {"prop__amount": ["100.0", "300.0"]}}
                ],
            }
        },
    }
)


def horizon_case_ids() -> list[str]:
    """The horizon suite's collected node ids."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", HORIZON_SUITE],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in result.stdout.splitlines() if "::" in line]


def export_ids(emit_dir: Path, window: Window, out: Path) -> dict[str, int]:
    """The narrowed log's `item_id -> id` for one explicit-range export."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_window(
            emit,
            NARROWED_CONFIG,
            out,
            "duckdb",
            anchor,
            window,
            None,
            notice_sink=discard_notice_sink,
            overlay=None,
            supplements=(),
        )
    with duckdb.connect(str(out), read_only=True) as conn:
        rows = conn.execute('SELECT "id", "item_id" FROM "audit_log"').fetchall()
    return {str(item_id): int(row_id) for row_id, item_id in rows}


def main() -> int:
    print("== 1. Horizon suite case ids ==")
    cases = horizon_case_ids()
    for case in cases:
        print(f"  {case}")
    assert cases, "the horizon suite collected no case"
    slice_cases = [c for c in cases if "[base-slice-at" in c]
    assert not slice_cases, f"base-slice-at cases still generated: {slice_cases}"
    print(f"  {len(cases)} cases, none for base-slice-at")

    print("\n== 2. where-narrowed source drip: windowed vs full ids ==")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "emit").mkdir()
        emit_dir = build_windowed_source_test_emit(root / "emit")
        windows = windowed_test_windows()
        full = export_ids(
            emit_dir,
            Window(index=None, start_ns=0, end_ns=windows[-1].end_ns, label="full"),
            root / "full.duckdb",
        )
        windowed: dict[str, int] = {}
        for index, window in enumerate(windows):
            ranged = Window(
                index=None,
                start_ns=window.start_ns,
                end_ns=window.end_ns,
                label=f"r{index}",
            )
            windowed.update(export_ids(emit_dir, ranged, root / f"w{index}.duckdb"))
    print(f"  {'item':<8} {'windowed':>8} {'full':>6}")
    for item in sorted(full):
        print(f"  {item:<8} {windowed.get(item)!s:>8} {full[item]:>6}")
    assert full, "the narrowed selection retained nothing"
    assert windowed == full, f"windowed ids {windowed} != full ids {full}"

    print("\n== 3. Remaining port-ledger areas ==")
    ledger = yaml.safe_load(LEDGER.read_text())
    for area, ids in ledger.items():
        print(f"  {area:<12} {len(ids)}")
    still_open = [area for area in CLOSED_AREAS if area in ledger]
    assert not still_open, f"areas still ledgered: {still_open}"

    print("\nSUCCESS: horizon suite has no base-slice-at case, narrowed ids match,")
    print(f"         and {', '.join(CLOSED_AREAS)} are out of the ledger")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

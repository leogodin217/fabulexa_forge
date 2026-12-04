#!/usr/bin/env python
"""
Demo: the row-state-events fold reconstructs every tracked after-image column in
one window pass, so its DuckDB peak barely moves from 2 to 22 columns; then the
local-only peak RSS of the fold alone vs a source events-log export over all 22.
Sprint: fold-window-pass
Phase: 1

Run from the repo root (building the emit takes about a minute):
    uv run python docs/sprints/fold-window-pass/demos/phase_1_fold_window_pass.py
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from derivations._fold_emits import (  # noqa: E402
    measure_fold_peak,
    write_wide_fold_emit,
)

KIND = "host"

SAMPLE_CONFIG = f"""
mode: source
rebase:
  base_date: 2030-06-15T00:00:00
  timezone: UTC
source:
  events:
    name: versions
    sources:
      - kind: {KIND}
"""

# Each child prints its own peak RSS (KiB) as its last stdout line, so every
# measurement is a fresh process's, never the max over earlier children.
_FOLD_CHILD = """
import resource, sys
from pathlib import Path
from fabulexa_forge.derivations.row_state_events import build_row_state_events_sql
from fabulexa_forge.reader.emit import open_emit
emit_dir, kind, names = Path(sys.argv[1]), sys.argv[2], frozenset(sys.argv[3:])
with open_emit(emit_dir) as emit:
    sql = build_row_state_events_sql(emit.sidecar, "trunk", kind, names, names)
    rows = emit.query(sql, ())
print(len(rows))
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
"""

_EXPORT_CHILD = """
import resource, sys
from fabulexa_forge.cli import main
code = main(["export", sys.argv[1], sys.argv[2], sys.argv[3], "--fmt", "csv"])
if code != 0:
    raise SystemExit(code)
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
"""


def _child_peak_kib(code: str, *args: str) -> int:
    """Run `code` in a fresh interpreter and return the peak RSS it reports."""
    result = subprocess.run(
        [sys.executable, "-c", code, *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"FAIL: child exited {result.returncode}:\n{result.stderr}")
    return int(result.stdout.split()[-1])


def main() -> int:
    """Build a demo-scale wide emit, report fold peaks by width and the source arm."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        print("Building emit: 121 records x 22 tracked properties x 11 rows ...")
        names = write_wide_fold_emit(
            emit_dir,
            kind=KIND,
            records=121,
            tracked_count=22,
            changes_per_property=10,
            seed=22,
        )
        ordered = sorted(names)

        print("\n== Fold alone, threads=1, change scope = all 22 (DuckDB peak)")
        peaks: dict[int, int] = {}
        for width in (2, 11, 22):
            peak, rows = measure_fold_peak(
                emit_dir,
                root / f"profile_{width}.json",
                kind=KIND,
                properties=frozenset(ordered[:width]),
                change_scope=names,
            )
            peaks[width] = peak
            digest = hashlib.sha256(repr(rows).encode()).hexdigest()[:16]
            print(
                f"  width {width:>2}: peak {peak / 2**20:7.1f} MB"
                f"  rows {len(rows):>6}  digest {digest}"
            )
        ratio = peaks[22] / peaks[2]
        print(f"  ratio 22/2: {ratio:.2f}x (test bound: 3x)")

        print("\n== Local-only peak RSS, fresh subprocesses, default threads")
        fold_kib = _child_peak_kib(_FOLD_CHILD, str(emit_dir), KIND, *ordered)
        config_path = root / "source.yaml"
        config_path.write_text(SAMPLE_CONFIG)
        out = root / "out"
        out.mkdir()
        export_kib = _child_peak_kib(
            _EXPORT_CHILD, str(emit_dir), str(config_path), str(out)
        )
        arm_kib = export_kib - fold_kib
        print(f"  fold alone (22 cols):           {fold_kib / 1024:7.1f} MB")
        print(f"  source events-log export (22):  {export_kib / 1024:7.1f} MB")
        print(
            f"  source arm beyond the fold:     {arm_kib / 1024:7.1f} MB"
            f" ({arm_kib / export_kib:.0%} of the export's peak)"
        )

        if ratio > 3:
            print(f"FAIL: 22-column peak is {ratio:.2f}x the 2-column peak")
            return 1
    print("\nSUCCESS: one window pass; fold peak sub-linear in after-image width")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

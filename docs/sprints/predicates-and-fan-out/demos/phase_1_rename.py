#!/usr/bin/env python
"""
Demo: dimensional `source.where` on every grain; `filter` / `value` retired.

1. On a fixture emit, a `history_point` `where: {value: [a, b]}` export is
   byte-identical to the pre-rename `value: [a, b]` export (Claim 32): its CSV's
   sha256 equals the digest captured at ade16a9, before any edit.
2. A `history_interval` `where: {value: v}` keeps widget w1's two `v`
   intervals with their full spans — [10, 20) ending at the change to `b`,
   and [30, open) — and w2's [5, 15) (Claim 31): the intervals are formed over
   the whole series first, then narrowed.
3. A config spelling `filter:` or `value:` is refused at load, naming the
   new spelling.

Exits non-zero on any step that does not hold.

Sprint: predicates-and-fan-out
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/predicates-and-fan-out/demos/phase_1_rename.py
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import sys
import tempfile
from pathlib import Path

import yaml
from pydantic import ValidationError

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402

CLAIM_32_DIGEST = "211e36a8ff2670917ce8c7f031077113b7c45c306b7fbc315c4dc6361725dbee"
"""sha256 of `fact_status_point.csv` exported with `value: [a, b]` on this
fixture, captured at commit ade16a9 (the unedited tree, sprint decision 4)."""

WIDGET = TypeDecl(
    name="widget",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)

HISTORY_POINT_CONFIG = """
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

HISTORY_INTERVAL_CONFIG = """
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

EXPECTED_INTERVALS = [
    ["w1", "v", "10", "20"],
    ["w1", "v", "30", ""],
    ["w2", "v", "5", "15"],
]
"""The `v` intervals, each ending at its series' next change (w1: b at 20;
the open tail at 30; w2: a at 15)."""

RETIRED = [
    (
        "{grain: records, kind: widget, filter: {prop__status: v}}",
        "`filter` is renamed: write `where: {…}`",
    ),
    (
        "{grain: history_point, kind: widget, property: status, value: v}",
        "`value` is renamed: write `where: {value: …}`",
    ),
]
"""(retired source spelling, the load error's text naming the new one)."""


def write_fixture(emit_dir: Path) -> None:
    """The fixture emit: w1's status series a@0 -> v@10 -> b@20 -> v@30,
    w2's v@5 -> a@15."""
    write_emit(
        emit_dir,
        types=(WIDGET,),
        rows={
            "records__widget": [
                {**structural_row("w1", 0, 0, 30, "listed", None), "prop__status": "v"},
                {**structural_row("w2", 1, 0, 15, "listed", None), "prop__status": "a"},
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
    )


def export(emit_dir: Path, work: Path, name: str, config_text: str) -> bytes:
    """Run `export --fmt csv` and return the table's CSV bytes."""
    config_path = work / f"{name}.yaml"
    config_path.write_text(config_text)
    out = work / name
    out.mkdir()
    with contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(
            ["export", str(emit_dir), str(config_path), str(out), "--fmt", "csv"]
        )
    if code != 0:
        raise SystemExit(f"FAIL: export {name} exited {code}")
    return (out / f"{name}.csv").read_bytes()


def check_history_point(emit_dir: Path, work: Path) -> None:
    """Step 1: the `where: {value}` bytes equal the pre-rename digest."""
    data = export(emit_dir, work, "fact_status_point", HISTORY_POINT_CONFIG)
    digest = hashlib.sha256(data).hexdigest()
    if digest != CLAIM_32_DIGEST:
        raise SystemExit(f"FAIL: history_point digest {digest} != {CLAIM_32_DIGEST}")
    print(f"OK 1: history_point where: {{value: [a, b]}} digest {digest[:16]}…")


def check_history_interval(emit_dir: Path, work: Path) -> None:
    """Step 2: the `v` intervals keep their full spans."""
    data = export(emit_dir, work, "fact_status_interval", HISTORY_INTERVAL_CONFIG)
    rows = list(csv.reader(io.StringIO(data.decode())))[1:]
    if rows != EXPECTED_INTERVALS:
        raise SystemExit(f"FAIL: history_interval rows {rows} != {EXPECTED_INTERVALS}")
    print(f"OK 2: history_interval where: {{value: v}} -> {rows}")


def check_retired_refused() -> None:
    """Step 3: `filter` and `value` are refused naming the new spelling."""
    for source, message in RETIRED:
        config = yaml.safe_load(
            "mode: dimensional\ndimensional:\n  tables:\n"
            "    - {name: t, role: fact, key: [i],"
            " columns: [{name: i, from: record_id}],"
            f" source: {source}}}\n"
        )
        try:
            ExportConfig.model_validate(config)
        except ValidationError as exc:
            if message not in str(exc):
                raise SystemExit(f"FAIL: {source} refused without {message!r}") from exc
            print(f"OK 3: {source} refused: {message}")
        else:
            raise SystemExit(f"FAIL: {source} loaded")


def main() -> int:
    """Run the three steps."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        emit_dir = work / "emit"
        emit_dir.mkdir()
        write_fixture(emit_dir)
        check_history_point(emit_dir, work)
        check_history_interval(emit_dir, work)
    check_retired_refused()
    print("SUCCESS: where on every grain; filter / value retired")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

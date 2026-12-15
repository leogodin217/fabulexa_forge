#!/usr/bin/env python
"""
Demo: the two rules the corrected recipe text states, run through the CLI.

Both use the recipes' bed world:

1. A `where` on a membership stream can name a field of the interval itself.
   The teams' holders make five events; `where: {elem__claim: lead}` keeps one.
2. A key taken `via: membership` gives one row per owner and distinct member.
   Stays are added to the beds: b001 is held by one patient who leaves and
   returns, b002 by two patients in turn. The `fact-fk-via-membership` recipe,
   unedited, gives b001 one row and b002 two.

Exits non-zero when either does not hold.

Sprint: s1-teaching
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/s1-teaching/demos/phase_3_corrected_text.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main as forge_main  # noqa: E402

_FK_RECIPE = (
    _REPO_ROOT / "examples" / "recipes" / "fact-fk-via-membership" / "config.yaml"
)

ALL_HOLDERS_CONFIG = """
content: membership-events
streams:
  - name: team_holders
    membership: {kind: team, property: capacity__holders}
    fields: [subject, claim]
"""

LEAD_HOLDERS_CONFIG = ALL_HOLDERS_CONFIG + "    where: {elem__claim: lead}\n"

_HOUR = 3_600_000_000_000
_DAY = 24 * _HOUR

# (bed, patient, joined, left, join_index); replaces the bed world's one stay.
BED_STAYS = (
    ("b001", "p001", 2 * _DAY, 2 * _DAY + 6 * _HOUR, 0),
    ("b001", "p001", 2 * _DAY + 12 * _HOUR, 3 * _DAY, 1),
    ("b002", "p002", 2 * _DAY + 1 * _HOUR, 2 * _DAY + 3 * _HOUR, 0),
    ("b002", "p001", 2 * _DAY + 7 * _HOUR, 2 * _DAY + 9 * _HOUR, 1),
)


def _run_cli(*args: str) -> None:
    """Run one forge command, refusing any exit but 0."""
    code = forge_main(list(args))
    if code != 0:
        raise AssertionError(f"`fabulexa-forge {args[0]}` exited {code}")


def _expect(label: str, actual: object, expected: object) -> None:
    """Print what came out and refuse anything but the expected value."""
    print(f"{label}: {actual}")
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected}, got {actual}")


def _stream_events(
    emit_dir: Path, config: str, out_dir: Path
) -> list[tuple[str, str, str, str]]:
    """Stream one config; each event as (op, team, staff member, claim)."""
    out_dir.mkdir()
    config_path = out_dir / "config.yaml"
    config_path.write_text(config, encoding="utf-8")
    sink = ("--fmt", "jsonl", "--sink", "file", "--out", str(out_dir))
    _run_cli("stream", str(emit_dir), str(config_path), *sink)
    lines = (out_dir / "team_holders.jsonl").read_text(encoding="utf-8").splitlines()
    return [
        (
            event["op"],
            event["key"]["record_id"],
            event["after"]["subject_id"],
            event["after"]["claim"],
        )
        for event in map(json.loads, lines)
    ]


def _replace_bed_stays(emit_dir: Path) -> None:
    """Give the beds the stays of BED_STAYS in place of the one they have, and
    keep the sidecar's row count true."""
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute("DELETE FROM membership__bed__capacity__holders")
        conn.executemany(
            "INSERT INTO membership__bed__capacity__holders BY NAME "
            "SELECT 'trunk' AS fork_path, ? AS record_id, "
            "'patient' AS member__subject__kind, ? AS member__subject__id, "
            "'inpatient' AS elem__claim, ? AS joined_sim_time, "
            "? AS left_sim_time, ? AS join_index",
            BED_STAYS,
        )
    sidecar_path = emit_dir / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    for table in sidecar["tables"]:
        if table["name"] == "membership__bed__capacity__holders":
            table["rows"] = len(BED_STAYS)
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")


def show_element_where(emit_dir: Path, root: Path) -> None:
    """An interval's own field selects intervals on a membership stream."""
    print("\n== a membership stream's `where` on elem__claim ==")
    every = _stream_events(emit_dir, ALL_HOLDERS_CONFIG, root / "all")
    _expect("events without a where", len(every), 5)
    kept = _stream_events(emit_dir, LEAD_HOLDERS_CONFIG, root / "lead")
    _expect("events kept", kept, [("join", "t001", "s002", "lead")])


def show_returning_member(emit_dir: Path, root: Path) -> None:
    """A member who returns keeps the owner at one row; two members give two."""
    print("\n== `via: membership` over a returning patient ==")
    _replace_bed_stays(emit_dir)
    _run_cli("validate", str(emit_dir))
    warehouse = root / "warehouse.duckdb"
    _run_cli(
        "export", str(emit_dir), str(_FK_RECIPE), str(warehouse), "--fmt", "duckdb"
    )
    with duckdb.connect(str(warehouse), read_only=True) as conn:
        rows = conn.execute(
            "SELECT bed_id, stay_patient_fk FROM dim_bed ORDER BY ALL"
        ).fetchall()
    _expect(
        "b001, one patient twice",
        [row for row in rows if row[0] == "b001"],
        [("b001", "p001")],
    )
    _expect(
        "b002, two patients",
        [row for row in rows if row[0] == "b002"],
        [("b002", "p001"), ("b002", "p002")],
    )


def main() -> int:
    """Run both steps; 0 when each holds."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        build_recipe_emit(emit_dir)
        try:
            show_element_where(emit_dir, root)
            show_returning_member(emit_dir, root)
        except AssertionError as failure:
            print(f"FAIL: {failure}")
            return 1
    print("\nSUCCESS: both rules hold as the corrected text states them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

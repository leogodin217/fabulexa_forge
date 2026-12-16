#!/usr/bin/env python
"""
Demo: a mistyped reference and a broken history value show their keys everywhere.

Writes the typed world (gadgets naming an owner, tracked: `own01` from day 0,
`own02` from day 10; slice at day 20) with integer owner keys, and one corrupt
run over it: gadget g0's `owner` cell is mistyped, and the day-10 `history`
value of g1's `owner` gets a typo. Each makes an owner id that names no owner,
and each has a recorded key. Prints and asserts where the two keys stand in a
source drip of three 10-day windows, a type-2 table, base at day 12 and at the
tape's end, a stream, and a tier-1 play (which carries the raw id).

Sprint: typoed-references
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/typoed-references/demos/phase_3_every_mode.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb
import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.corrupt_runs import run_corrupt  # noqa: E402
from _support.drip import drip_windows  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from _support.typed_world import DAY_NS, write_typed_emit  # noqa: E402

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.playback import (  # noqa: E402
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

CORRUPT_OPERATIONS = """
- kind: mistype_reference
  target: {table: records__gadget, columns: [prop__owner], where: {record_id: g0}}
  amount: {count: 1}
  mutation: {kind: typo}
- kind: mutate_cells
  target:
    table: history
    columns: [value]
    where: {kind: gadget, record_id: g1, property: owner, value: own02}
  amount: {count: 1}
  mutation: {kind: typo}
"""

KEYS = "keys: {owner: presentation_id}\n"

SOURCE_CONFIG = f"""
title: Demo export
mode: source
{KEYS}
source:
  tables:
    - {{name: gadgets, kind: gadget, columns: [prop__owner]}}
"""

TYPE2_CONFIG = f"""
title: Demo export
mode: dimensional
{KEYS}
dimensional:
  tables:
    - name: dim_owner
      role: dim
      scd: type1
      source: {{grain: records, kind: owner}}
      key: [owner_key]
      columns:
        - {{name: owner_key, from: presentation_id}}
    - name: dim_gadget
      role: dim
      scd: type2
      source: {{grain: records, kind: gadget}}
      key: [gadget_id, valid_from]
      columns:
        - {{name: gadget_id, from: record_id}}
        - {{name: owner_id, from: prop__owner}}
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
    - name: fact_owner
      role: fact
      source: {{grain: history_point, kind: gadget, property: owner}}
      key: [gadget_id, at_ns]
      columns:
        - {{name: gadget_id, from: record_id}}
        - {{name: at_ns, from: sim_time}}
        - {{name: owner_key, fk: {{to: dim_owner, via: value}}}}
"""

BASE_CONFIG = f"title: Demo export\nmode: base\n{KEYS}"

STREAM_CONFIG = f"""
content: state-changes
{KEYS}
streams:
  - {{name: gadgets, kind: gadget, properties: [owner]}}
"""

GADGETS = ("g0", "g1", "g2")
"""The mistyped gadget, the one whose trail is broken, and an untouched one."""

OLD, NEW = 1001, 1002
"""The keys of `own01` and `own02`."""


def export(work: Path, bundle: Path, name: str, config: str) -> Path:
    """`fabulexa-forge export` of a config into a DuckDB file."""
    config_path = work / f"{name}.yaml"
    config_path.write_text(config, encoding="utf-8")
    out = work / f"{name}.duckdb"
    code = cli.main(
        ["export", str(bundle), str(config_path), str(out), "--fmt", "duckdb"]
    )
    assert code == 0, f"{name} exited {code}"
    return out


def rows(database: Path, sql: str) -> list[tuple[Any, ...]]:
    """One query's rows over a DuckDB file."""
    with duckdb.connect(str(database), read_only=True) as conn:
        return conn.execute(sql).fetchall()


def orphan_keys(bundle: Path) -> dict[str, dict[str, Any]]:
    """Each defect's recorded key, by defect class."""
    manifest = json.loads((bundle / "defects.json").read_text(encoding="utf-8"))
    sidecar = json.loads((bundle / "base.json").read_text(encoding="utf-8"))
    recorded = sidecar["forge_corruption"][-1]["orphan_keys"]
    keys = {defect["class"]: defect["orphan_key"] for defect in manifest["defects"]}
    assert all(key in recorded for key in keys.values())
    return keys


def drip(work: Path, bundle: Path) -> list[dict[str, Any]]:
    """Each source window's gadget -> owner key."""
    delivered = drip_windows(
        bundle,
        ExportConfig.model_validate(yaml.safe_load(SOURCE_CONFIG)),
        work / "drip.duckdb",
        10 * DAY_NS,
        discard_notice_sink,
    )
    windows = []
    for tables in delivered:
        columns, table_rows = tables["gadgets"]
        records = [dict(zip(columns, row, strict=True)) for row in table_rows]
        windows.append({r["id"]: r["owner"] for r in records})
    return windows


def stream(work: Path, bundle: Path) -> list[dict[str, Any]]:
    """Every event of the gadget stream."""
    config_path = work / "stream.yaml"
    config_path.write_text(STREAM_CONFIG, encoding="utf-8")
    out = work / "stream"
    out.mkdir()
    flags = ["--fmt", "jsonl", "--sink", "file", "--fast", "--out", str(out)]
    assert cli.main(["stream", str(bundle), str(config_path), *flags]) == 0
    (path,) = out.rglob("*.jsonl")
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def play(bundle: Path) -> tuple[list[tuple[str, str, object]], dict[str, object]]:
    """A tier-1 play's (gadget, op, owner) events and its closing snapshot."""
    atom = RecordAtomSelection(kind="gadget", properties=("owner",), record_ids=GADGETS)
    selection = PlaybackSelection(records=(atom,), memberships=())
    with open_emit(bundle) as emit:
        playback = open_playback(emit, selection, None, discard_notice_sink)
        events = [
            (event.record_id, event.op, (event.after or {}).get("prop__owner"))
            for event in playback.events(None, None)
        ]
        state = playback.snapshot(20 * DAY_NS).record_state("gadget").to_pylist()
    return events, {row["record_id"]: row["prop__owner"] for row in state}


def check(label: str, shown: object, expected: object) -> None:
    """Print one output and assert what it must be."""
    print(f"  {label:<24} {shown}")
    assert shown == expected, f"{label}: expected {expected}"


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        source = work / "emit"
        source.mkdir()
        write_typed_emit(source, presentation_id_type="BIGINT", history_texts={})
        bundle = run_corrupt(
            source, yaml.safe_load(CORRUPT_OPERATIONS), work / "corrupted", 11
        )
        keys = orphan_keys(bundle)
        cell, trail = keys["mistyped_reference"], keys["typo_value"]
        print(f"g0's cell names {cell}\ng1's day-10 history value names {trail}\n")
        owners = {OLD, NEW, 1003}
        assert not owners & {cell["presentation_id"], trail["presentation_id"]}
        assert cell["record_id"] != "own02" != trail["record_id"]
        mistyped, broken = cell["presentation_id"], trail["presentation_id"]

        print("gadget -> owner key")
        windows = drip(work, bundle)
        for number, expected in enumerate(
            (
                {"g0": OLD, "g1": OLD, "g2": OLD},
                {"g0": NEW, "g1": broken, "g2": NEW},
                {"g0": mistyped, "g1": NEW, "g2": NEW},
            )
        ):
            shown = {gadget: windows[number][gadget] for gadget in GADGETS}
            check(f"source window {number}", shown, expected)

        for name, slice_at in (("day 12", 12 * DAY_NS), ("the tape's end", None)):
            config = BASE_CONFIG
            if slice_at is not None:
                config += f"base: {{slice_at: {slice_at}}}\n"
            table = export(work, bundle, f"base_{slice_at}", config)
            shown = {
                row[0]: row[1:]
                for row in rows(
                    table, "SELECT id, prop__owner, owner_key FROM gadget ORDER BY id"
                )
                if row[0] in GADGETS
            }
            at_end = slice_at is None
            check(
                f"base at {name}",
                shown,
                {
                    "g0": (mistyped, cell["record_index"]) if at_end else (NEW, 1),
                    "g1": (NEW, 1) if at_end else (broken, trail["record_index"]),
                    "g2": (NEW, 1),
                },
            )

        warehouse = export(work, bundle, "type2", TYPE2_CONFIG)
        wanted_versions = {
            "g0": ["own01", "own02", cell["record_id"]],
            "g1": ["own01", trail["record_id"], "own02"],
            "g2": ["own01", "own02"],
        }
        wanted_keys = {"g0": [OLD, NEW], "g1": [OLD, broken], "g2": [OLD, NEW]}
        for gadget in GADGETS:
            versions = rows(
                warehouse,
                f"SELECT owner_id FROM dim_gadget WHERE gadget_id = '{gadget}'"
                " ORDER BY valid_from",
            )
            check(
                f"type-2 {gadget}",
                [row[0] for row in versions],
                wanted_versions[gadget],
            )
            facts = rows(
                warehouse,
                f"SELECT owner_key FROM fact_owner WHERE gadget_id = '{gadget}'"
                " ORDER BY at_ns",
            )
            check(f"history fact {gadget}", [r[0] for r in facts], wanted_keys[gadget])

        events = stream(work, bundle)
        streamed = {
            gadget: [
                (event["op"], event["after"]["owner"])
                for event in events
                if event["key"]["record_id"] == gadget
            ]
            for gadget in GADGETS
        }
        for gadget, expected_events in {
            "g0": [("c", OLD), ("u", NEW), ("r", mistyped)],
            "g1": [("c", OLD), ("u", broken), ("r", NEW)],
            "g2": [("c", OLD), ("u", NEW)],
        }.items():
            check(
                f"stream {gadget}",
                streamed[gadget],
                [(op, str(key)) for op, key in expected_events],
            )

        played, snapshot = play(bundle)
        for gadget, last in {
            "g0": [("u", "own02"), ("r", cell["record_id"])],
            "g1": [("u", trail["record_id"]), ("r", "own02")],
            "g2": [("u", "own02")],
        }.items():
            shown_events = [event[1:] for event in played if event[0] == gadget]
            check(f"tier-1 {gadget}", shown_events, [("c", "own01"), *last])
        check(
            "tier-1 snapshot",
            snapshot,
            {"g0": cell["record_id"], "g1": "own02", "g2": "own02"},
        )

    print("\nSUCCESS: every orphan shows its key, in every mode")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

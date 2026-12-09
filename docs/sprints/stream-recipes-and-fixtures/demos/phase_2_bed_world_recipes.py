#!/usr/bin/env python
"""
Demo: the seven stream recipes over the bed world.

Builds the recipe world (the bed world), streams each of the seven rewritten
recipes from `examples/recipes/streaming/` to a file sink, and prints, per
topic, its events: `seq`, `op`, envelope `kind`, key and after-image (for the
Debezium recipe, the payload's `op`, `source.table`, `ts_ms` and after-image).
Then it runs the Claim 36 guard over every streaming recipe and prints its
findings (none).

Sprint: stream-recipes-and-fixtures
Phase: 2

Run from the worktree root (the demos/ directory of this sprint):
    uv run python <sprint>/demos/phase_2_bed_world_recipes.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402
from recipes.test_stream_recipes import stream_name_findings  # noqa: E402

from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.config.loader import load_stream_config  # noqa: E402
from fabulexa_forge.exporters.streaming.driver import stream_export  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.reader.emit import Emit

RECIPES_ROOT = Path("examples/recipes/streaming")

# Recipe -> the format its expect file declares.
SEVEN_RECIPES = {
    "custom-stream-name": "jsonl",
    "membership-events": "jsonl",
    "debezium-membership-events": "debezium",
    "kind-vocabulary": "jsonl",
    "membership-identity-only": "jsonl",
    "membership-owner-where": "jsonl",
    "multi-membership-streams": "jsonl",
}


def format_event(line: str) -> str:
    """One rendered event line, reduced to the fields that carry the lesson."""
    event = json.loads(line)
    if "payload" in event:
        payload = event["payload"]
        return (
            f"lsn {payload['source']['lsn']}  op {payload['op']}"
            f"  table {payload['source']['table']}  ts_ms {payload['ts_ms']}"
            f"  after {json.dumps(payload['after'])}"
        )
    return (
        f"seq {event['seq']}  {event['op']:<5}  kind {event['kind']}"
        f"  key {event['key']['record_id']}  after {json.dumps(event['after'])}"
    )


def stream_recipe(emit: Emit, name: str, fmt: str, out_dir: Path) -> int:
    """Stream one recipe to `out_dir`, print its topics; return its event count."""
    config = load_stream_config(RECIPES_ROOT / name / "config.yaml")
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    stream_export(
        emit, config, fmt, "file", out_dir, anchor, notice_sink=discard_notice_sink
    )
    print(f"== {name} ({fmt})")
    total = 0
    for topic in sorted(out_dir.iterdir()):
        lines = topic.read_text().splitlines()
        total += len(lines)
        print(f"   {topic.stem}: {len(lines)} event(s)")
        for line in lines:
            print(f"     {format_event(line)}")
    return total


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "emit"
        emit_dir.mkdir()
        build_recipe_emit(emit_dir)
        with open_emit(emit_dir) as emit:
            for name, fmt in SEVEN_RECIPES.items():
                out_dir = Path(tmp) / name
                out_dir.mkdir()
                if stream_recipe(emit, name, fmt, out_dir) == 0:
                    print(f"FAIL: {name} streamed no event")
                    return 1
            print("== Claim 36 guard over every streaming recipe")
            findings = [
                finding
                for config_path in sorted(RECIPES_ROOT.glob("*/config.yaml"))
                for finding in stream_name_findings(
                    load_stream_config(config_path), emit.sidecar
                )
            ]
    for finding in findings:
        print(f"   {finding}")
    if findings:
        print("FAIL: the guard found breaches")
        return 1
    print("   findings: none")
    print("SUCCESS: seven recipes streamed over the bed world; guard clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

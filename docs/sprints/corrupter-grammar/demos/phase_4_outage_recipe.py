#!/usr/bin/env python
"""
Demo: the `outage-across-series` recipe, one feed outage over three properties.

Runs the recipe's own config on the bed world through the CLI and prints its
defects by property: one operation, one draw over the union of three tracked
properties, each defect naming the property it lost and its impact.

Exits non-zero when the run fails or a claim does not hold.

Sprint: corrupter-grammar
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/corrupter-grammar/demos/phase_4_outage_recipe.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402

RECIPE = _REPO_ROOT / "examples/recipes/corrupt/outage-across-series/config.yaml"


def check(holds: bool, claim: str) -> None:
    """Print a claim's verdict; raise SystemExit(1) when it does not hold."""
    print(f"  [{'ok' if holds else 'FAILED'}] {claim}")
    if not holds:
        raise SystemExit(1)


def lost_by_property(out: Path) -> dict[str, list[str]]:
    """Each property's lost events, as `<kind> <record_id>: <impact>`."""
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    lost: defaultdict[str, list[str]] = defaultdict(list)
    for defect in manifest["defects"]:
        row = dict(defect["location"]["row"]["keys"])
        impact = ", ".join(defect["impact"])
        lost[row["property"]].append(f"{row['kind']} {row['record_id']}: {impact}")
    return dict(lost)


def main() -> int:
    """Run the recipe on the bed world and print its defects by property."""
    with tempfile.TemporaryDirectory() as tmp:
        clean, out = Path(tmp) / "clean", Path(tmp) / "corrupted"
        build_recipe_emit(clean)
        rc = forge(["corrupt", str(clean), "--config", str(RECIPE), "--out", str(out)])
        check(rc == 0, "corrupt exits 0")
        lost = lost_by_property(out)

    for name, events in sorted(lost.items()):
        print(f"\n  {name}: {len(events)} lost")
        for event in events:
            print(f"    {event}")
    print()
    check(
        lost.keys() == {"status", "headcount", "shift"},
        "every listed property lost events, and no other did",
    )
    check(
        sum(map(len, lost.values())) == 7,
        "7 events in all: what the window holds, under one cap of 10",
    )
    print("\nSUCCESS: one operation, one outage, three series")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""
Demo: every published export opens with an authored overview, and none of its
prose says how the data was made.

Runs the committed rule over every example world, then over a copy of one with
"horizon" planted in a column's description, and prints the violation.

Sprint: consumer-readme
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/consumer-readme/demos/phase_3_worlds.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd() / "tests"))

from recipes.test_example_configs import (  # noqa: E402
    check_readme_prose,
    copy_world,
    edit_yaml,
    example_worlds,
    export_configs,
)

EXAMPLES = Path.cwd() / "docs" / "examples"

PLANTED = "ride-sharing/base.yaml: holds 'horizon': 'The trip status at the horizon.'"
"""The one violation of the copy."""


def plant_horizon(document: dict[str, Any]) -> None:
    """Say "horizon" in the trip status's description."""
    trips = document["base"]["rename"][0]
    trips["descriptions"]["prop__status"] = "The trip status at the horizon."


def main() -> int:
    """Check the committed worlds, then the planted copy."""
    checked = 0
    for world in example_worlds(EXAMPLES):
        assert check_readme_prose(world) == []
        configs = export_configs(world)
        checked += len(configs)
        for path, config in configs:
            print(f"{world.name}/{path.name}: opens with {config.readme_overlay}")
    assert checked == 17
    with tempfile.TemporaryDirectory() as scratch:
        world = copy_world("ride-sharing", Path(scratch))
        edit_yaml(world / "base.yaml", plant_horizon)
        violations = check_readme_prose(world)
    assert violations == [PLANTED]
    print(f"\nplanted copy refused: {violations[0]}")
    print(f"SUCCESS: {checked} published exports, no word of how the data was made")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

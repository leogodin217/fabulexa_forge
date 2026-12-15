#!/usr/bin/env python
"""
Demo: ride-sharing-marketplace's published `fact_driver_zone`, unedited.

The declaration is read from docs/examples/ride-sharing-marketplace/dimensional.yaml
and exported through the CLI, under the config's own `keys`, on the driver-zone
world (driver 501 stays in zone 102 from hour 0, 103 from 10, 102 again from 30;
driver 502 has no zone at 5 and 101 from 20):

1. its rows, one per stay, each with the key of the zone the stay was in;
2. its key, which repeats no value, where (driver_id, zone_id) does;
3. each zone's stays by home and visiting drivers. This world records no base
   zone, so a driver's home here is the first zone it was in (on the
   marketplace that is its base zone).

The README's own query also needs the driver journey, which this world does not
run.

Exits non-zero on any step that does not hold.

Sprint: history-value-fk
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/history-value-fk/demos/phase_2_driver_zone_fact.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.dimensional_export import records_dim  # noqa: E402
from _support.driver_zone_world import write_driver_zone_world  # noqa: E402

from fabulexa_forge.cli import main as forge_main  # noqa: E402

PUBLISHED = (
    _REPO_ROOT / "docs" / "examples" / "ride-sharing-marketplace" / "dimensional.yaml"
)

STAYS = """
SELECT driver_id, zone_id,
       date_diff('hour', TIMESTAMP '2024-01-01', entered_at) AS entered,
       date_diff('hour', TIMESTAMP '2024-01-01', exited_at) AS exited,
       entered_date_key
FROM fact_driver_zone ORDER BY driver_id, entered_sim_time
"""

REPEATS = """
SELECT {key}, count(*) AS stays
FROM fact_driver_zone GROUP BY ALL HAVING count(*) > 1 ORDER BY ALL
"""

HOME_AND_VISITING = """
SELECT zone_id,
       count(*) FILTER (WHERE zone_id = home) AS home_stays,
       count(*) FILTER (WHERE zone_id <> home) AS visiting_stays
FROM fact_driver_zone
JOIN (SELECT driver_id, arg_min(zone_id, entered_sim_time) AS home
      FROM fact_driver_zone WHERE zone_id IS NOT NULL GROUP BY driver_id)
  USING (driver_id)
WHERE zone_id IS NOT NULL
GROUP BY zone_id ORDER BY zone_id
"""

EXPECTED_STAYS = [
    (501, 102, 0, 10, 20240101),
    (501, 103, 10, 30, 20240101),
    (501, 102, 30, None, 20240102),
    (502, None, 5, 20, 20240101),
    (502, 101, 20, None, 20240101),
]


def _config() -> tuple[dict[str, object], list[str]]:
    """The export config around the published declaration, and the
    declaration's key."""
    published = yaml.safe_load(PUBLISHED.read_text(encoding="utf-8"))
    declared = next(
        t for t in published["dimensional"]["tables"] if t["name"] == "fact_driver_zone"
    )
    keys = {kind: published["keys"][kind] for kind in ("driver", "zone_market")}
    config: dict[str, object] = {
        "mode": "dimensional",
        "keys": keys,
        "date_dimension": {"from": "2024-01-01", "to": "2024-01-31"},
        "dimensional": {
            "tables": [
                records_dim("dim_driver", "driver", keys["driver"]),
                records_dim("dim_zone", "zone_market", keys["zone_market"]),
                declared,
            ]
        },
    }
    return config, declared["key"]


def _step(
    title: str, warehouse: Path, sql: str, expected: list[tuple[int | None, ...]]
) -> bool:
    """Print one query's rows over the exported file; whether they are
    `expected`."""
    print(f"== {title} ==")
    with duckdb.connect(str(warehouse), read_only=True) as conn:
        rows = conn.execute(sql).fetchall()
    for row in rows:
        print("  ", row)
    if not rows:
        print("   (no rows)")
    return rows == expected


def main() -> int:
    """Run the steps; 0 when every one holds."""
    config, key = _config()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_driver_zone_world(emit_dir)
        config_path = root / "dimensional.yaml"
        config_path.write_text(
            yaml.safe_dump(config, sort_keys=False), encoding="utf-8"
        )
        warehouse = root / "marketplace.duckdb"
        args = [str(emit_dir), str(config_path), str(warehouse), "--fmt", "duckdb"]
        if forge_main(["export", *args]) != 0:
            print("FAIL: the export was refused")
            return 1

        ok = _step(
            "1. one row per stay: driver, zone, entered hour, exited hour, date key",
            warehouse,
            STAYS,
            EXPECTED_STAYS,
        )
        ok &= _step(
            f"2a. repeats of the declared key ({', '.join(key)})",
            warehouse,
            REPEATS.format(key=", ".join(key)),
            [],
        )
        ok &= _step(
            "2b. repeats of (driver_id, zone_id): driver 501 comes back",
            warehouse,
            REPEATS.format(key="driver_id, zone_id"),
            [(501, 102, 2)],
        )
        ok &= _step(
            "3. each zone's stays by home and by visiting drivers",
            warehouse,
            HOME_AND_VISITING,
            [(101, 1, 0), (102, 2, 0), (103, 0, 1)],
        )

    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: the published fact says which zone each driver was in, and when")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

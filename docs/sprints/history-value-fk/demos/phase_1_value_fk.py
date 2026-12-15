#!/usr/bin/env python
"""
Demo: `fk: {via: value}`, a tracked reference's past value as a foreign key.

On the driver-zone world (driver d1 stays in z1 from hour 0, z2 from 10, z1
again from 30; d2 has no zone at 5 and z3 from 20), through the CLI:

1. `fact_driver_stay` (`history_interval` over `driver.zone`) carries each
   stay's own zone key, NULL where the zone was unset, and, one hop further,
   the key of the zone's region.
2. `dim_zone` is type-2 on `surge` (z1 goes `low` to `high` at hour 20); the
   fk is its durable key, and joined on the stay's start each stay meets
   exactly one version.
3. `via: value` on a records grain, and over a property that is not a
   reference, is refused as FkValueNotReference.

Exits non-zero on any step that does not hold.

Sprint: history-value-fk
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/history-value-fk/demos/phase_1_value_fk.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.dimensional_export import export_dimensional_tables  # noqa: E402
from _support.driver_zone_world import write_driver_zone_world  # noqa: E402

from fabulexa_forge.cli import main as forge_main  # noqa: E402
from fabulexa_forge.errors import FkValueNotReference  # noqa: E402

CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_region
      role: dim
      scd: type1
      source: {grain: records, kind: region}
      key: [region_id]
      columns:
        - {name: region_id, from: record_id}
    - name: dim_zone
      role: dim
      scd: type2
      source: {grain: records, kind: zone_market}
      key: [zone_id, valid_from]
      columns:
        - {name: zone_id, from: record_id}
        - {name: surge, from: prop__surge}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: fact_driver_stay
      role: fact
      source: {grain: history_interval, kind: driver, property: zone}
      key: [driver_id, entered_at]
      columns:
        - {name: driver_id, from: record_id}
        - {name: entered_at, derived: {timestamp: {source: sim_time}}}
        - {name: left_at, derived: {timestamp: {source: lead_sim_time}}}
        - {name: zone_id, fk: {to: dim_zone, via: value}}
        - {name: region_id, fk: {to: dim_region, via: value}}
"""

REFUSED = """
mode: dimensional
dimensional:
  tables:
    - name: dim_zone
      role: dim
      scd: type1
      source: {grain: records, kind: zone_market}
      key: [zone_id]
      columns:
        - {name: zone_id, from: record_id}
    - name: fact_refused
      role: fact
      source: SOURCE
      key: [id]
      columns:
        - {name: id, from: record_id}
        - {name: zone_id, fk: {to: dim_zone, via: value}}
"""

REFUSED_SOURCES = {
    "grain 'records'": "{grain: records, kind: driver}",
    "'surge' of kind 'zone_market'": (
        "{grain: history_point, kind: zone_market, property: surge}"
    ),
}
"""What each refusal names -> the source it refuses."""

STAY_KEYS = """
SELECT driver_id, date_diff('hour', TIMESTAMP '2024-01-01', entered_at) AS entered,
       zone_id, region_id
FROM fact_driver_stay ORDER BY driver_id, entered
"""

STAY_VERSIONS = """
SELECT s.driver_id,
       date_diff('hour', TIMESTAMP '2024-01-01', s.entered_at) AS entered,
       s.zone_id, z.surge
FROM fact_driver_stay AS s
JOIN dim_zone AS z
  ON z.zone_id = s.zone_id
 AND z.valid_from <= s.entered_at
 AND (s.entered_at < z.valid_to OR z.valid_to IS NULL)
ORDER BY s.driver_id, entered
"""

EXPECTED_KEYS = [
    ("d1", 0, "z1", "r1"),
    ("d1", 10, "z2", "r2"),
    ("d1", 30, "z1", "r1"),
    ("d2", 5, None, None),
    ("d2", 20, "z3", "r2"),
]

EXPECTED_VERSIONS = [
    ("d1", 0, "z1", "low"),
    ("d1", 10, "z2", "low"),
    ("d1", 30, "z1", "high"),
    ("d2", 20, "z3", "low"),
]


def _step(
    title: str,
    warehouse: Path,
    sql: str,
    expected: list[tuple[str, int, str | None, str | None]],
) -> bool:
    """Print one query's rows over the exported file; whether they are
    `expected`."""
    print(f"== {title} ==")
    with duckdb.connect(str(warehouse), read_only=True) as conn:
        rows = conn.execute(sql).fetchall()
    for row in rows:
        print("  ", row)
    return rows == expected


def _refusal(emit_dir: Path, source: str) -> str | None:
    """The FkValueNotReference message `source` draws, or None."""
    config = yaml.safe_load(REFUSED.replace("SOURCE", source))
    try:
        export_dimensional_tables(emit_dir, config)
    except FkValueNotReference as exc:
        return str(exc)
    return None


def main() -> int:
    """Run the steps; 0 when every one holds."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_driver_zone_world(emit_dir)
        config_path = root / "dimensional.yaml"
        config_path.write_text(CONFIG, encoding="utf-8")
        warehouse = root / "drivers.duckdb"
        args = [str(emit_dir), str(config_path), str(warehouse), "--fmt", "duckdb"]
        if forge_main(["export", *args]) != 0:
            print("FAIL: the export was refused")
            return 1

        ok = _step(
            "1. each stay's zone, and its region one hop further",
            warehouse,
            STAY_KEYS,
            EXPECTED_KEYS,
        )
        ok &= _step(
            "2. the type-2 zone version at each stay's start",
            warehouse,
            STAY_VERSIONS,
            EXPECTED_VERSIONS,
        )

        print("== 3. refusals ==")
        for named, source in REFUSED_SOURCES.items():
            message = _refusal(emit_dir, source)
            print(f"  FkValueNotReference: {message}")
            ok &= (
                message is not None
                and named in message
                and "fact_refused.zone_id" in message
            )

    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: a history row's past reference joins its dimension")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

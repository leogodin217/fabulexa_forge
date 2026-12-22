"""ride-sharing-marketplace's `fact_driver_zone`: the table
`docs/examples/ride-sharing-marketplace/dimensional.yaml` declares, exported
unedited on the driver-zone world (`_support.driver_zone_world`), gives one row
per stay of a driver in a zone, each with the key of the zone the stay was in,
and a unique key (driver_id, entered_sim_time).

Kept here rather than under tests/recipes: the example-config guard there reads
committed configs only, with no bundle, and this test exports one table on a
fixture.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from _support.dimensional_export import records_dim
from _support.driver_zone_world import HOUR_NS, write_driver_zone_world

from fabulexa_forge.cli import main as forge_main

if TYPE_CHECKING:
    from typing import Any

_MARKETPLACE_DIMENSIONAL = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "examples"
    / "ride-sharing-marketplace"
    / "dimensional.yaml"
)
_TABLE = "fact_driver_zone"
_WORLD_KINDS = ("driver", "zone_market")
"""The kinds of the published `keys` the driver-zone world has (it has no
`rider`)."""


@pytest.fixture(scope="module")
def published() -> dict[str, Any]:
    """The marketplace's dimensional config, as committed."""
    raw: dict[str, Any] = yaml.safe_load(
        _MARKETPLACE_DIMENSIONAL.read_text(encoding="utf-8")
    )
    return raw


@pytest.fixture(scope="module")
def declared(published: dict[str, Any]) -> dict[str, Any]:
    """`fact_driver_zone` as the published config declares it."""
    table: dict[str, Any] = next(
        t for t in published["dimensional"]["tables"] if t["name"] == _TABLE
    )
    return table


@pytest.fixture(scope="module")
def stay_rows(
    published: dict[str, Any],
    declared: dict[str, Any],
    tmp_path_factory: pytest.TempPathFactory,
) -> list[dict[str, object]]:
    """`fact_driver_zone`'s rows, exported to DuckDB through the CLI: the
    declaration unedited, under the published elections, beside thin
    `dim_driver` and `dim_zone` (its fks' destinations) and a calendar over the
    world's days (its date key)."""
    root = tmp_path_factory.mktemp("marketplace_driver_zone")
    emit_dir = root / "emit"
    emit_dir.mkdir()
    write_driver_zone_world(emit_dir)
    keys = {kind: published["keys"][kind] for kind in _WORLD_KINDS}
    config = {
        "title": "Test export",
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
    config_path = root / "dimensional.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    out = root / "marketplace.duckdb"
    args = ["export", str(emit_dir), str(config_path), str(out), "--fmt", "duckdb"]
    assert forge_main(args) == 0
    with duckdb.connect(str(out), read_only=True) as conn:
        cursor = conn.execute(f'SELECT * FROM "{_TABLE}"')
        columns = [str(d[0]) for d in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def test_each_stay_carries_the_zone_it_was_in(
    stay_rows: list[dict[str, object]],
) -> None:
    """Five stays, in the grain's order: driver 501 in zone 102, then 103, then
    102 again; driver 502 with no zone, then in 101. Zones and drivers are
    their presentation ids; each driver's last stay is open.

    Guards against: `via: value` read as the driver's records cell (501's
    second stay then renders 102, the zone it ends the run in)."""
    assert stay_rows == [
        {
            "driver_id": 501,
            "zone_id": 102,
            "entered_sim_time": 0,
            "entered_at": datetime(2024, 1, 1, 0),
            "entered_date_key": 20240101,
            "exited_at": datetime(2024, 1, 1, 10),
        },
        {
            "driver_id": 501,
            "zone_id": 103,
            "entered_sim_time": 10 * HOUR_NS,
            "entered_at": datetime(2024, 1, 1, 10),
            "entered_date_key": 20240101,
            "exited_at": datetime(2024, 1, 2, 6),
        },
        {
            "driver_id": 501,
            "zone_id": 102,
            "entered_sim_time": 30 * HOUR_NS,
            "entered_at": datetime(2024, 1, 2, 6),
            "entered_date_key": 20240102,
            "exited_at": None,
        },
        {
            "driver_id": 502,
            "zone_id": None,
            "entered_sim_time": 5 * HOUR_NS,
            "entered_at": datetime(2024, 1, 1, 5),
            "entered_date_key": 20240101,
            "exited_at": datetime(2024, 1, 1, 20),
        },
        {
            "driver_id": 502,
            "zone_id": 101,
            "entered_sim_time": 20 * HOUR_NS,
            "entered_at": datetime(2024, 1, 1, 20),
            "entered_date_key": 20240101,
            "exited_at": None,
        },
    ]


def test_declared_key_is_unique(
    declared: dict[str, Any], stay_rows: list[dict[str, object]]
) -> None:
    """The declared key repeats no value over the five stays.

    Guards against: the published key on (driver_id, zone_id), which repeats
    when driver 501 comes back to zone 102."""
    keys = Counter(tuple(row[c] for c in declared["key"]) for row in stay_rows)

    assert len(stay_rows) == 5
    assert [key for key, count in keys.items() if count > 1] == []

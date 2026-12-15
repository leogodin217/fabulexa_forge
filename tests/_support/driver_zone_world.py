"""The driver-zone world (`write_driver_zone_world`, written through
`write_emit`): drivers whose home record is constant but whose `zone`, a
tracked fixed reference, moves. Times are hours of `HOUR_NS` from the runtime
anchor, 2024-01-01T00:00:00+00:00; the trunk is sliced at hour 40.

- `region` (dimension type, no property): r1, r2 (record_index 0, 1), created
  0; mints no presentation_id.
- `zone_market` (dimension type), in record_index order 0, 1, 2: z3, z1, z2,
  so index order and id order disagree; created 0, presentation_id 101, 102,
  103 in the same order (z3 101, z1 102, z2 103). `region` is an untracked,
  constant reference (z1 r1; z2 and z3 r2). `surge` is a tracked VARCHAR: z1
  `low` at 0 and `high` at 20; z2 and z3 `low` at 0.
- `driver` (fact type): d1 (record_index 0, created 0, presentation_id 501)
  and d2 (record_index 1, created 5, presentation_id 502). Two tracked fixed
  references, each with a history row at creation:
  - `zone` to `zone_market`: d1 z1 at 0, z2 at 10, z1 again at 30; d2 NULL at
    5, z3 at 20. So five stays (`STAYS`).
  - `mentor` to `driver` itself: d1 NULL at 0, d2 at 10; d2 NULL at 5.

No type runs a lifecycle and the world has no any-kind reference (the any-kind
cases read the spanning fixture's `engine__queue.head`). A chain whose second
hop is tracked is `mentor` then `zone`; one whose second hop is slice_only is
`zone` then `region` under `region_class="slice_only"`.

`history_fact` builds the one fact declaration those cases share: a history
grain with fk columns. `records_dim` and `dimensional_config` of
`_support.dimensional_export` build the destinations and the config around it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

#: One hour of simulated time, in nanoseconds.
HOUR_NS = 3_600_000_000_000

#: The hour the trunk is sliced at.
SLICE_HOUR = 40

#: (driver, entered hour, left hour or None while open, zone record_id or
#: None) per `history_interval` row of `driver.zone`, ordered by driver then
#: entry.
STAYS: tuple[tuple[str, int, int | None, str | None], ...] = (
    ("d1", 0, 10, "z1"),
    ("d1", 10, 30, "z2"),
    ("d1", 30, None, "z1"),
    ("d2", 5, 20, None),
    ("d2", 20, None, "z3"),
)

#: Zone record_id -> (record_index, presentation_id, region).
ZONES: dict[str, tuple[int, int, str]] = {
    "z3": (0, 101, "r2"),
    "z1": (1, 102, "r1"),
    "z2": (2, 103, "r2"),
}

_REGIONS = ("r1", "r2")

#: (kind, record_id, property, hour, value): every tracked series except
#: `driver.zone`'s, whose rows are `STAYS`' entries.
_OTHER_HISTORY: tuple[tuple[str, str, str, int, str | None], ...] = (
    ("zone_market", "z3", "surge", 0, "low"),
    ("zone_market", "z1", "surge", 0, "low"),
    ("zone_market", "z1", "surge", 20, "high"),
    ("zone_market", "z2", "surge", 0, "low"),
    ("driver", "d1", "mentor", 0, None),
    ("driver", "d1", "mentor", 10, "d2"),
    ("driver", "d2", "mentor", 5, None),
)


def _types(region_class: Literal["constant", "slice_only"]) -> tuple[TypeDecl, ...]:
    """The world's three types; `region_class` is `zone_market.region`'s."""
    listed = (OriginDecl("listed", "listed"),)
    return (
        TypeDecl(name="region", role="dimension", origins=listed),
        TypeDecl(
            name="zone_market",
            role="dimension",
            origins=listed,
            presentation_id_type="BIGINT",
            properties=(
                *reference_columns(
                    "region",
                    "region",
                    history_tracked=False,
                    temporal_class=region_class,
                ),
                prop_column(
                    "prop__surge",
                    "VARCHAR",
                    history_tracked=True,
                    temporal_class="tracked",
                ),
            ),
        ),
        TypeDecl(
            name="driver",
            role="fact",
            origins=listed,
            presentation_id_type="BIGINT",
            properties=(
                *reference_columns(
                    "zone",
                    "zone_market",
                    history_tracked=True,
                    temporal_class="tracked",
                ),
                *reference_columns(
                    "mentor", "driver", history_tracked=True, temporal_class="tracked"
                ),
            ),
        ),
    )


def _records() -> dict[str, list[dict[str, object]]]:
    """Every records table's rows at the tape's end."""
    zones = [
        {
            **structural_row(
                zone, index, 0, 20 * HOUR_NS if zone == "z1" else 0, "listed", None
            ),
            "presentation_id": presentation_id,
            "prop__region": region,
            "ref_index__region": _REGIONS.index(region),
            "prop__surge": "high" if zone == "z1" else "low",
        }
        for zone, (index, presentation_id, region) in ZONES.items()
    ]
    drivers = [
        {
            **structural_row(
                driver, index, created * HOUR_NS, last * HOUR_NS, "listed", None
            ),
            "presentation_id": presentation_id,
            "prop__zone": zone,
            "ref_index__zone": ZONES[zone][0],
            "prop__mentor": mentor,
            "ref_index__mentor": None if mentor is None else 1,
        }
        for driver, index, created, last, presentation_id, zone, mentor in (
            ("d1", 0, 0, 30, 501, "z1", "d2"),
            ("d2", 1, 5, 20, 502, "z3", None),
        )
    ]
    return {
        "records__region": [
            structural_row(region, index, 0, 0, "listed", None)
            for index, region in enumerate(_REGIONS)
        ],
        "records__zone_market": zones,
        "records__driver": drivers,
    }


def _history() -> list[dict[str, object]]:
    """Every tracked series, creation seeds included."""
    moves = [("driver", driver, "zone", hour, zone) for driver, hour, _, zone in STAYS]
    return [
        history_row(kind, record_id, prop, hour * HOUR_NS, value)
        for kind, record_id, prop, hour, value in (*moves, *_OTHER_HISTORY)
    ]


def _counter_claim(start: int) -> dict[str, object]:
    """A `presentation_keys` entry: a plain counter from `start`."""
    return {"key": partition_key(key_space("counter", prefix="", width=0, start=start))}


def write_driver_zone_world(
    dest: Path, region_class: Literal["constant", "slice_only"] = "constant"
) -> Path:
    """Write the driver-zone world (module docstring) into `dest`, an existing
    empty directory.

    Args:
        dest: The emit directory.
        region_class: The temporal class `zone_market.region` declares;
            `slice_only` gives the slice-only second hop. The rows are the
            same either way.

    Returns:
        `dest`.
    """
    write_emit(
        dest,
        types=_types(region_class),
        rows={**_records(), "history": _history()},
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": SLICE_HOUR * HOUR_NS,
                "replication": "",
            },
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "presentation_keys": {
                "zone_market": _counter_claim(101),
                "driver": _counter_claim(501),
            },
        },
    )
    return dest


def history_fact(
    name: str,
    kind: str,
    prop: str,
    fks: Mapping[str, Mapping[str, object]],
    grain: Literal["history_point", "history_interval"] = "history_interval",
    where: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """A fact over the history of `kind`'s `prop`, as an author writes it.

    Args:
        name: The output table name.
        kind: The record kind; any emit's.
        prop: The tracked property, bare.
        fks: Column name -> its `fk` clause.
        grain: The history grain.
        where: The source's `where`, or None for every row.

    Returns:
        The table mapping, keyed by `[id, entered]`: `id` (`from: record_id`),
        `entered` (`from: sim_time`), on `history_interval` also `left`
        (`from: lead_sim_time`, NULL while open), then one column per `fks`
        entry. Times are raw sim-time nanoseconds.
    """
    source: dict[str, object] = {"grain": grain, "kind": kind, "property": prop}
    if where is not None:
        source["where"] = dict(where)
    left = (
        [{"name": "left", "from": "lead_sim_time"}]
        if grain == "history_interval"
        else []
    )
    return {
        "name": name,
        "role": "fact",
        "source": source,
        "key": ["id", "entered"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "entered", "from": "sim_time"},
            *left,
            *({"name": column, "fk": dict(fk)} for column, fk in fks.items()),
        ],
    }

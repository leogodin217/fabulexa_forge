"""A daily drip of the devices' twin (`_support.json_keys_twin`) under
`json_keys.keep`.

The tape ends at hour 90, so a drip has four windows. Every write of the third
day (hours 48 to 72) changes left-out keys alone: that window moves no row of
the log, the state table or the type-2 dimension. The same drip without `keep`
moves the log and the dimension there.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from _support.duckdb_introspect import canonical_tables
from _support.json_keys_twin import (
    DEVICE_CONFIGS,
    KEEP,
    ROUND_ALONE,
    write_devices,
    write_marked,
)
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from _support.json_keys_twin import Election

    Tables = dict[str, tuple[list[str], list[tuple[object, ...]]]]

_DAYS = 4
"""The windows of a whole drip."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Both halves of the twin, and the first one's marked copies whose cells
    disagree with `history` and whose rows tie."""
    root = tmp_path_factory.mktemp("devices")
    with_keys = write_devices(root / "with", hidden=True)
    return {
        "with": with_keys,
        "without": write_devices(root / "without", hidden=False),
        **{
            name: write_marked(with_keys, name, root / name, hidden=True)
            for name in ("cells", "ties")
        },
    }


def daily_config(output: str, election: Election) -> ExportConfig:
    """`DEVICE_CONFIGS[output]` under `election`, dripped by day."""
    mapping = {**DEVICE_CONFIGS[output](election), "incremental": {"period": "day"}}
    return ExportConfig.model_validate(mapping)


def drip(bundle: Path, config: ExportConfig, warehouse: Path) -> list[Tables]:
    """`--next` until drained; the warehouse's tables after each window."""
    delivered = []
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        for _ in range(_DAYS + 1):
            outcome = export_incremental_next(
                emit,
                config,
                warehouse,
                "duckdb",
                anchor,
                discard_notice_sink,
                None,
                supplements=(),
            )
            if outcome.status == "drained":
                return delivered
            delivered.append(canonical_tables(warehouse))
    pytest.fail(f"the drip did not drain within {_DAYS} windows")


def one_shot(bundle: Path, config: ExportConfig, out: Path) -> Tables:
    """The full export's tables."""
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        if config.mode == "source":
            export_source(
                emit, config, out, "duckdb", anchor, discard_notice_sink, None
            )
        else:
            export_dimensional(
                emit, config, out, "duckdb", anchor, discard_notice_sink, None, ()
            )
    return canonical_tables(out)


def cells(tables: Tables, table: str, *columns: str) -> list[tuple[object, ...]]:
    """`table`'s rows, `columns` alone, a timestamp as its hour on the tape."""
    names, rows = tables[table]
    at = [names.index(column) for column in columns]
    return [tuple(_hour(row[index]) for index in at) for row in rows]


def _hour(cell: object) -> object:
    """A timestamp in hours from the tape's start; any other cell as it is."""
    if not isinstance(cell, datetime):
        return cell
    start = datetime(2024, 1, 1, tzinfo=UTC if cell.tzinfo else None)
    return (cell - start) // timedelta(hours=1)


_LOGGED = [
    *((n + 1, f"d{n + 1}", 0) for n in range(5)),
    (6, "d1", 12),
    (7, "d1", 30),
    (8, "d5", 40),
    (9, "d3", 75),
    (10, "d1", 78),
]
"""The full log's (id, device, hour)."""

_VERSIONS_BY_DAY: list[dict[str, list[tuple[int, int | None]]]] = [
    {
        "d1": [(0, 12), (12, None)],
        "d2": [(0, None)],
        "d3": [(0, None)],
        "d4": [(0, None)],
        "d5": [(0, None)],
    },
    {"d1": [(0, 12), (12, 30), (30, None)], "d5": [(0, 40), (40, None)]},
    {},
    {"d1": [(0, 12), (12, 30), (30, 78), (78, None)], "d3": [(0, 75), (75, None)]},
]
"""Per day, the (valid_from, valid_to) of each device whose versions move."""


@pytest.mark.parametrize("half", ["with", "without"])
def test_each_window_numbers_the_log_as_the_full_export(
    bundles: dict[str, Path], tmp_path: Path, half: str
) -> None:
    """Each day's log holds the full log's first rows with its ids, and the
    third day leaves the log and the state table as they were."""
    config = daily_config("source", KEEP)

    days = drip(bundles[half], config, tmp_path / "drip.duckdb")

    logs = [cells(day, "versions", "id", "item_id", "occurred_at") for day in days]
    assert logs == [_LOGGED[:6], _LOGGED[:8], _LOGGED[:8], _LOGGED]
    assert days[2] == days[1]
    # Each other day moves the state table too.
    assert days[0]["devices"] != days[1]["devices"]
    assert days[2]["devices"] != days[3]["devices"]


@pytest.mark.parametrize("half", ["with", "without"])
def test_each_window_versions_as_the_full_export(
    bundles: dict[str, Path], tmp_path: Path, half: str
) -> None:
    """Each day's dimension holds the versions begun by its end; the third
    day leaves it as it was."""
    config = daily_config("type2", KEEP)

    days = drip(bundles[half], config, tmp_path / "drip.duckdb")

    expected: dict[str, list[tuple[int, int | None]]] = {}
    assert len(days) == len(_VERSIONS_BY_DAY)
    for day, moved in zip(days, _VERSIONS_BY_DAY, strict=True):
        expected |= moved
        assert sorted(
            cells(day, "dim_device", "device", "valid_from", "valid_to"),
            key=lambda row: (row[0], row[1]),
        ) == [
            (device, *version)
            for device, versions in sorted(expected.items())
            for version in versions
        ]
    assert days[2] == days[1]


@pytest.mark.parametrize("output", ["source", "type2"])
def test_hidden_writes_move_the_third_window_without_keep(
    bundles: dict[str, Path], tmp_path: Path, output: str
) -> None:
    """With `round` alone, the writes d2 gets at 50 and d1 at 54 are rows of
    the third day."""
    config = daily_config(output, ROUND_ALONE)
    table, device, at = {
        "source": ("versions", "item_id", "occurred_at"),
        "type2": ("dim_device", "device", "valid_from"),
    }[output]

    days = drip(bundles["with"], config, tmp_path / "drip.duckdb")

    before, after = (set(cells(day, table, device, at)) for day in days[1:3])
    assert after - before == {("d2", 50), ("d1", 54)}


@pytest.mark.parametrize("output", ["source", "type2", "source-online"])
@pytest.mark.parametrize("bundle", ["with", "without", "cells", "ties"])
def test_drained_drip_equals_the_full_export(
    bundles: dict[str, Path], tmp_path: Path, bundle: str, output: str
) -> None:
    """After the last window every table equals the full export's, ids and
    versions included, on the clean halves and the marked copies."""
    config = daily_config(output, KEEP)

    days = drip(bundles[bundle], config, tmp_path / "drip.duckdb")

    assert len(days) == _DAYS
    assert days[-1] == one_shot(bundles[bundle], config, tmp_path / "full.duckdb")

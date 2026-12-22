"""One emit, three ways out: a whole export, a range and a drip write the same
cells, for source, dimensional and base, on the clock-change world
(`_support.clock_change_world`).

Loom's Cascade board found a range whose `versions.changes` wrote `issued_at`
as nanoseconds where its whole export wrote a wall clock. Its range used a
config without `invoices`, the table whose `render` elects that instant, so
both paths of that config write nanoseconds; with one config the paths agree,
which `test_a_range_across_november_writes_the_whole_exports_rows_of_it`
holds, `changes` included.

Rows are compared as multisets: a range or a drip orders a delivered table by
its columns in declared order, a whole export orders a type-2 dimension by
record and version, and the two disagree where a later version holds a
smaller value (i5's amount falls from 100 to 90).
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from typing import TYPE_CHECKING

import pytest
from _support.clock_change_world import (
    BASE_CONFIG,
    DIMENSIONAL_CONFIG,
    SOURCE_CONFIG,
    ZONE,
    write_clock_change_world,
)
from _support.duckdb_introspect import canonical_tables
from _support.notices import discard_notice_sink

from fabulexa_forge import cli
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

CONFIGS: dict[str, dict[str, object]] = {
    "source": SOURCE_CONFIG,
    "dimensional": DIMENSIONAL_CONFIG,
    "base": BASE_CONFIG,
}

APPENDED: dict[str, tuple[str, str]] = {
    "source": ("versions", "occurred_at"),
    "dimensional": ("fact_amount_change", "changed_at"),
}
"""Per mode, the table a window appends to, and the instant that places a row
in a window. Base appends to none."""

Rows = list[list[str]]


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clock-change world."""
    return write_clock_change_world(tmp_path_factory.mktemp("clock") / "emit")


def _export(
    world: Path, config: dict[str, object], out: Path, fmt: str, *window: str
) -> None:
    """`fabulexa-forge export` of `config`, whole or over `--from/--to`."""
    path = out.parent / f"{out.name}.yaml"
    path.write_text(json.dumps(config), encoding="utf-8")
    if not window and fmt == "csv":
        out.mkdir()
    argv = ["export", str(world), str(path), str(out), "--fmt", fmt]
    assert cli.main([*argv, *window]) == 0


def _csv_tables(out: Path) -> dict[str, tuple[list[str], Rows]]:
    """Each data CSV under `out` by table: its header and its rows as written."""
    tables = {}
    for path in out.rglob("*.csv"):
        with path.open(encoding="utf-8", newline="") as handle:
            header, *rows = csv.reader(handle)
        tables[path.stem] = (header, rows)
    return tables


def _as_multisets(
    tables: dict[str, tuple[list[str], Rows]],
) -> dict[str, tuple[list[str], Rows]]:
    """`tables` with each table's rows sorted (the paths' orders differ)."""
    return {name: (header, sorted(rows)) for name, (header, rows) in tables.items()}


@pytest.mark.parametrize("mode", CONFIGS)
def test_a_drained_drip_holds_the_whole_exports_cells(
    world: Path, tmp_path: Path, mode: str
) -> None:
    """A monthly drip across both clock changes, drained, holds every cell of
    the whole export, in every table."""
    config = ExportConfig.model_validate(
        {**CONFIGS[mode], "incremental": {"period": "month"}}
    )
    warehouse = tmp_path / "drip.duckdb"
    with open_emit(world) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        windows = 0
        while (
            export_incremental_next(
                emit, config, warehouse, "duckdb", anchor, discard_notice_sink, None, ()
            ).status
            == "emitted"
        ):
            windows += 1
    _export(world, CONFIGS[mode], tmp_path / "whole.duckdb", "duckdb")

    assert windows == 6
    assert canonical_tables(warehouse) == canonical_tables(tmp_path / "whole.duckdb")


@pytest.mark.parametrize("mode", CONFIGS)
def test_a_range_over_the_whole_tape_writes_the_whole_exports_text(
    world: Path, tmp_path: Path, mode: str
) -> None:
    """A range from the tape's first day past its end writes, as CSV text,
    every row of the whole export, cell for cell."""
    _export(world, CONFIGS[mode], tmp_path / "whole", "csv")
    _export(
        world,
        CONFIGS[mode],
        tmp_path / "range",
        "csv",
        "--from",
        "2025-10-30",
        "--to",
        "2026-03-13",
    )

    assert _as_multisets(_csv_tables(tmp_path / "range")) == _as_multisets(
        _csv_tables(tmp_path / "whole")
    )


def _instant(text: str) -> datetime:
    """A written instant: with its offset as it stands, else Portland's wall
    clock (neither row in an hour Portland repeats lies near a bound here)."""
    instant = datetime.fromisoformat(text)
    return instant if instant.tzinfo else instant.replace(tzinfo=ZONE)


@pytest.mark.parametrize("mode", APPENDED)
def test_a_range_across_november_writes_the_whole_exports_rows_of_it(
    world: Path, tmp_path: Path, mode: str
) -> None:
    """A range from 1 November to 8 December appends exactly the whole
    export's rows of those weeks, as written: both 01:30s of the 2nd, the
    23:30 rows of 30 November and 6 December, and the log's `changes` with
    `issued_at` as the wall clock `invoices` elects."""
    table, at = APPENDED[mode]
    _export(world, CONFIGS[mode], tmp_path / "whole", "csv")
    _export(
        world,
        CONFIGS[mode],
        tmp_path / "range",
        "csv",
        "--from",
        "2025-11-01",
        "--to",
        "2025-12-08",
    )
    header, whole = _csv_tables(tmp_path / "whole")[table]
    start = datetime(2025, 11, 1, tzinfo=ZONE)
    end = datetime(2025, 12, 8, tzinfo=ZONE)
    expected = [row for row in whole if start <= _instant(row[header.index(at)]) < end]

    ranged = _csv_tables(tmp_path / "range")[table]

    assert ranged == (header, expected)
    assert len(expected) == 5

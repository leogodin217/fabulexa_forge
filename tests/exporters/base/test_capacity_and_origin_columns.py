"""Base mode over the gated-capacity, `rate_per` origin and shared-queue worlds.

Base renders each records kind as one flat state-at table and emits no
membership table (docs/architecture/base.md § Boundaries), so these tests
assert what base writes: the gated server's `prop__capacity__open` at three
horizons (its history reaching the output), `engine__queue`'s two `shared__`
columns, and `trip`'s `prop__rider` link with its per-rider `origin_number`
under `include_origin`.
Each world is `_support.capacity_origin_worlds`'; every export runs through
the `export` CLI verb into a DuckDB file.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.capacity_origin_worlds import (
    MINUTE,
    write_gated_world,
    write_rate_per_world,
    write_shared_queue_world,
)

from fabulexa_forge.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _world(dest: Path, writer: Callable[[Path], None]) -> Path:
    """`dest`, created, holding the world `writer` writes."""
    dest.mkdir()
    writer(dest)
    return dest


@pytest.fixture(scope="module")
def gated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The gated-capacity world, written once for the module."""
    dest = tmp_path_factory.mktemp("gated")
    write_gated_world(dest)
    return dest


def _export(emit_dir: Path, workdir: Path, name: str, config: str) -> Path:
    """Export `emit_dir` under the base `config` text into
    `workdir/<name>.duckdb`; that path."""
    config_path = workdir / f"{name}.yaml"
    config_path.write_text(config, encoding="utf-8")
    out = workdir / f"{name}.duckdb"
    argv = ["export", str(emit_dir), str(config_path), str(out), "--fmt", "duckdb"]
    assert main(argv) == 0
    return out


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    """Every row of one query over an exported DuckDB file."""
    conn = duckdb.connect(str(db), read_only=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _open_at(
    gated: Path, workdir: Path, name: str, slice_at: int | None
) -> list[tuple[object, ...]]:
    """(id, prop__capacity__open) of every server, as of `slice_at` or at
    the tape's end when None."""
    config = "title: Test export\nmode: base\n"
    if slice_at is not None:
        config += f"base:\n  slice_at: {slice_at}\n"
    db = _export(gated, workdir, name, config)
    return _rows(db, "SELECT id, prop__capacity__open FROM server ORDER BY id")


def test_gated_open_reaches_output_at_every_horizon(
    gated: Path, tmp_path: Path
) -> None:
    """s01's open column reads its history at each horizon — closed at
    minute 10, open at 30 (between t1 and t2), closed at the tape's end —
    and s02, never opened, reads closed throughout."""
    series = [
        _open_at(gated, tmp_path, name, at)
        for name, at in (("m10", 10 * MINUTE), ("m30", 30 * MINUTE), ("end", None))
    ]

    assert series == [
        [("s01", False), ("s02", False)],
        [("s01", True), ("s02", False)],
        [("s01", False), ("s02", False)],
    ]


def test_gated_open_column_is_boolean(gated: Path, tmp_path: Path) -> None:
    """The open column keeps its sidecar BOOLEAN type in the output."""
    db = _export(gated, tmp_path, "base", "title: Test export\nmode: base\n")

    assert _rows(
        db,
        "SELECT data_type FROM information_schema.columns"
        " WHERE table_name = 'server' AND column_name = 'prop__capacity__open'",
    ) == [("BOOLEAN",)]


def test_engine_queue_keeps_both_shared_columns(tmp_path: Path) -> None:
    """`engine__queue` carries `prop__shared__zone` and `prop__shared__skill`
    with q01's values."""
    shared = _world(tmp_path / "shared", write_shared_queue_world)
    db = _export(shared, tmp_path, "base", "title: Test export\nmode: base\n")

    assert _rows(
        db, 'SELECT id, prop__shared__zone, prop__shared__skill FROM "engine__queue"'
    ) == [("q01", "north", "triage")]


def test_trip_carries_rider_link_and_origin_number(tmp_path: Path) -> None:
    """Under `include_origin` every trip keeps its `rate_per` origin, its
    `prop__rider` link and its `origin_number`, which restarts per rider."""
    rate_per = _world(tmp_path / "rate_per", write_rate_per_world)
    db = _export(
        rate_per,
        tmp_path,
        "base",
        "title: Test export\nmode: base\nbase:\n  include_origin: true\n",
    )

    assert _rows(
        db, "SELECT id, origin, prop__rider, origin_number FROM trip ORDER BY id"
    ) == [
        ("t01", "rate_per:trip_requests", "ra", 0),
        ("t02", "rate_per:trip_requests", "rb", 0),
        ("t03", "rate_per:trip_requests", "ra", 1),
        ("t04", "rate_per:trip_requests", "rb", 1),
        ("t05", "rate_per:trip_requests", "ra", 2),
    ]

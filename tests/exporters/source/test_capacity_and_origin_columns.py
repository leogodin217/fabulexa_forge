"""Source mode over the gated-capacity and shared-queue worlds.

The gated server's `capacity__open` series renders as `versions` event-log
rows; `engine__queue`'s two `shared__` columns reach its `state` table; its
`waiters` junction carries every element column, `acquired_delay` included.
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
    write_shared_queue_world,
)

from fabulexa_forge.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_VERSIONS_CONFIG = """
title: Test export
mode: source
source:
  events:
    name: versions
    sources:
      - kind: server
"""

_SHARED_CONFIG = """
title: Test export
mode: source
source:
  tables:
    - name: queues
      kind: engine__queue
    - name: waits
      membership: {kind: engine__queue, property: waiters}
"""


def _export(workdir: Path, writer: Callable[[Path], None], config: str) -> Path:
    """Write a world with `writer` under `workdir/emit` and export it under
    the `config` text into `workdir/out.duckdb`; that path."""
    emit_dir = workdir / "emit"
    emit_dir.mkdir()
    writer(emit_dir)
    config_path = workdir / "config.yaml"
    config_path.write_text(config, encoding="utf-8")
    out = workdir / "out.duckdb"
    argv = ["export", str(emit_dir), str(config_path), str(out), "--fmt", "duckdb"]
    assert main(argv) == 0
    return out


@pytest.fixture(scope="module")
def versions_export(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The gated world exported under `_VERSIONS_CONFIG`, once."""
    return _export(
        tmp_path_factory.mktemp("gated"), write_gated_world, _VERSIONS_CONFIG
    )


@pytest.fixture(scope="module")
def shared_export(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The shared-queue world exported under `_SHARED_CONFIG`, once."""
    return _export(
        tmp_path_factory.mktemp("shared"), write_shared_queue_world, _SHARED_CONFIG
    )


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    """Every row of one query over an exported DuckDB file."""
    conn = duckdb.connect(str(db), read_only=True)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_open_series_renders_as_versions_rows(versions_export: Path) -> None:
    """s01's `capacity__open` changes false -> true -> false (create at 0,
    updates at t1 and t2); s02, never opened, logs only its create."""
    rows = _rows(
        versions_export,
        "SELECT item_id, event, json_extract_string(changes, '$.capacity__open')"
        " FROM versions ORDER BY id",
    )

    assert [row for row in rows if row[0] == "s01"] == [
        ("s01", "create", '[null,"false"]'),
        ("s01", "update", '["false","true"]'),
        ("s01", "update", '["true","false"]'),
    ]
    assert [row for row in rows if row[0] == "s02"] == [
        ("s02", "create", '[null,"false"]'),
    ]


def test_shared_columns_reach_the_state_table(shared_export: Path) -> None:
    """`queues` carries both `shared__` columns with q01's values."""
    assert _rows(
        shared_export, "SELECT id, shared__zone, shared__skill FROM queues"
    ) == [("q01", "north", "triage")]


def test_waiters_junction_carries_every_element_column(shared_export: Path) -> None:
    """`waits` keeps the subject reference, `priority`, `acquired_delay`
    and `on_acquired_rule`, in element-schema order."""
    columns = _rows(
        shared_export,
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'waits' ORDER BY ordinal_position",
    )

    assert [c[0] for c in columns][-5:] == [
        "subject_kind",
        "subject_id",
        "priority",
        "acquired_delay",
        "on_acquired_rule",
    ]


def test_waiters_junction_carries_both_acquired_delays(shared_export: Path) -> None:
    """p01 waited with a 5-minute acquired delay, p02 with 0."""
    assert _rows(
        shared_export,
        "SELECT subject_id, priority, acquired_delay FROM waits ORDER BY join_index",
    ) == [("p01", 0, 5 * MINUTE), ("p02", 0, 0)]

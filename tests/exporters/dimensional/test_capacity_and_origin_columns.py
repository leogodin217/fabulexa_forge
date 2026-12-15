"""Dimensional mode over the gated-capacity and `rate_per` origin worlds.

An SCD-2 dimension over the gated `server` carrying `capacity__open` versions
each change of the open series; `init` over the `rate_per` world proposes the
child's link `trip.rider` as an active FK to the rider dimension. Each world
is `_support.capacity_origin_worlds`'; the export and the proposal run
through the `export` and `init` CLI verbs.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import duckdb
import yaml
from _support.capacity_origin_worlds import write_gated_world, write_rate_per_world

from fabulexa_forge.cli import main

if TYPE_CHECKING:
    from pathlib import Path

_SCD2_CONFIG = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_server
      role: dim
      scd: type2
      source: {grain: records, kind: server}
      key: [server_id, valid_from]
      columns:
        - {name: server_id, from: record_id}
        - {name: open, from: prop__capacity__open}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

_START = datetime(2024, 1, 1)
"""The worlds' UTC anchor start, as the SCD-2 window renders it."""


def test_scd2_server_versions_the_open_series(tmp_path: Path) -> None:
    """s01 has three versions — closed from 0, open from t1, closed from t2
    — and s02, never opened, one."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_gated_world(emit_dir)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(_SCD2_CONFIG, encoding="utf-8")
    out = tmp_path / "out.duckdb"
    argv = ["export", str(emit_dir), str(config_path), str(out), "--fmt", "duckdb"]
    assert main(argv) == 0

    conn = duckdb.connect(str(out), read_only=True)
    try:
        rows = conn.execute(
            "SELECT server_id, open, valid_from FROM dim_server"
            " ORDER BY server_id, valid_from"
        ).fetchall()
    finally:
        conn.close()

    assert rows == [
        ("s01", False, _START),
        ("s01", True, _START + timedelta(minutes=20)),
        ("s01", False, _START + timedelta(minutes=60)),
        ("s02", False, _START),
    ]


def test_init_proposes_rate_per_link_as_active_fk(tmp_path: Path) -> None:
    """`init --mode dimensional` proposes `trip.rider` (a `rate_per` link)
    as an active FK to `dim_rider` via the reference."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_rate_per_world(emit_dir)
    out = tmp_path / "proposal.yaml"
    assert main(["init", "--mode", "dimensional", str(emit_dir), str(out)]) == 0

    proposal = yaml.safe_load(out.read_text(encoding="utf-8"))
    (fact_trip,) = [
        table
        for table in proposal["dimensional"]["tables"]
        if table["source"]["kind"] == "trip"
    ]

    assert {
        "name": "rider_id",
        "fk": {"to": "dim_rider", "via": "reference", "path": ["prop__rider"]},
    } in fact_trip["columns"]

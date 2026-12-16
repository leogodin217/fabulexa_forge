"""Edit the rows of an emit the fixture builder has written."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb

if TYPE_CHECKING:
    from pathlib import Path


def execute_recounted(emit_dir: Path, *statements: str) -> None:
    """
    Run statements on an emit's database, then set the sidecar's row counts to the rows they leave.

    A corrupter writes its output's counts the same way, so a copied or deleted row breaks
    only the checks that are about the row.

    Args:
        emit_dir: The emit directory, holding `run.duckdb` and `base.json`.
        statements: The SQL statements, run in order.
    """
    sidecar_path = emit_dir / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        for statement in statements:
            conn.execute(statement)
        for table in sidecar["tables"]:
            counted = conn.execute(f'SELECT count(*) FROM "{table["name"]}"').fetchone()
            assert counted is not None
            (table["rows"],) = counted
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")

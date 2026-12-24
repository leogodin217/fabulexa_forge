"""nhs's `fact_pathway_state` (lifecycle-selection Claim 23): the table
`docs/examples/nhs/dimensional.yaml` declares, exported unedited on the nhs
pathway world (`_support.nhs_pathway_world`), whose p1 restarts
ed_attendance (run 2, `arrived` again), has every row's run >= 1 and a unique
key (patient_id, pathway_type, pathway_number, entered_at).

Kept beside the other journey-grain tests rather than under tests/recipes:
the example-config guard there reads committed configs only, with no bundle,
and this test exports one table on a fixture.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from _support.nhs_pathway_world import (
    EXPECTED_PATHWAY_ROWS,
    write_nhs_pathway_world,
)

from fabulexa_forge.cli import main as forge_main

_NHS_DIMENSIONAL = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "examples"
    / "nhs"
    / "dimensional.yaml"
)
_TABLE = "fact_pathway_state"
_WORLD_START = datetime(2024, 1, 1)
_KEY = ("patient_id", "pathway_type", "pathway_number", "entered_at")


def _declared_table() -> dict[str, object]:
    """`fact_pathway_state` as nhs's dimensional config declares it."""
    raw = yaml.safe_load(_NHS_DIMENSIONAL.read_text(encoding="utf-8"))
    return next(t for t in raw["dimensional"]["tables"] if t["name"] == _TABLE)


@pytest.fixture(scope="module")
def pathway_rows(tmp_path_factory: pytest.TempPathFactory) -> list[dict[str, Any]]:
    """`fact_pathway_state`'s rows, exported to DuckDB through the CLI, the
    declaration unedited beside a thin `dim_patient` (its fk's destination)
    and a calendar (its date keys)."""
    root = tmp_path_factory.mktemp("nhs_pathway")
    emit_dir = root / "emit"
    emit_dir.mkdir()
    write_nhs_pathway_world(emit_dir)
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "date_dimension": {"from": "2024-01-01", "to": "2024-01-31"},
        "dimensional": {
            "tables": [
                {
                    "name": "dim_patient",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "patient"},
                    "key": ["patient_id"],
                    "columns": [{"name": "patient_id", "from": "record_id"}],
                },
                _declared_table(),
            ]
        },
    }
    config_path = root / "dimensional.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    out = root / "nhs.duckdb"
    args = ["export", str(emit_dir), str(config_path), str(out), "--fmt", "duckdb"]
    assert forge_main(args) == 0
    with duckdb.connect(str(out), read_only=True) as conn:
        cursor = conn.execute(f'SELECT * FROM "{_TABLE}"')
        columns = [str(d[0]) for d in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def test_pathway_state_rows_have_run_at_least_one(
    pathway_rows: list[dict[str, Any]],
) -> None:
    """Every row is an interval of a started run (pathway_number >= 1): no
    row for a lifecycle never started, the restart a second run.

    The rows come in the grain's exact order: lifecycle-major (every
    patient's `patient_intake` rows before any `ed_attendance` row), then
    patient, run, entered.

    Guards against: `build_journey_sql`'s arm without its `run >= 1` narrowing
    (derivations/journey.py), which adds the run-0 spans; a record-major order
    (`record_id` before the lifecycle), which puts p1's `ed_attendance` rows
    before p2's `patient_intake` rows."""
    rows = [
        (
            row["patient_id"],
            row["pathway_type"],
            row["pathway_number"],
            row["state"],
            (row["entered_at"] - _WORLD_START) // timedelta(hours=1),
        )
        for row in pathway_rows
    ]

    assert all(int(str(row["pathway_number"])) >= 1 for row in pathway_rows)
    assert rows == [expected[:5] for expected in EXPECTED_PATHWAY_ROWS]


def test_pathway_state_key_is_unique(pathway_rows: list[dict[str, Any]]) -> None:
    """The declared key repeats no value; (patient_id, pathway_type, state)
    does, on p1's ed_attendance restart (`arrived` in runs 1 and 2), so the
    check would see a key that dropped `pathway_number`."""
    key_counts = Counter(tuple(row[c] for c in _KEY) for row in pathway_rows)
    no_number = Counter(
        (row["patient_id"], row["pathway_type"], row["state"]) for row in pathway_rows
    )

    assert max(key_counts.values()) == 1
    assert no_number[("p1", "ed_attendance", "arrived")] == 2

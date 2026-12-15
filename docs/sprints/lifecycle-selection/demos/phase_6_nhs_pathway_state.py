#!/usr/bin/env python
"""
Demo: nhs's `fact_pathway_state`, one journey table in place of nine.

1. `docs/examples/nhs/dimensional.yaml` loads; none of the nine
   `fact_<lifecycle>_state` tables is declared, and `fact_pathway_state` is a
   `journey` table over the patient's nine lifecycles in registry order, keyed
   `[patient_id, pathway_type, episode_number, entered_sim_time]`.
2. That table's declaration, verbatim, exported on a fixture emit whose
   patient declares the nine lifecycles and runs three (patient_intake,
   ed_attendance, inpatient_spell): one row per (patient, lifecycle, state,
   run) interval with run >= 1, no row for a lifecycle never started, the
   ed_attendance restart (p1, run 2) a new episode.
3. The key is unique. Mutant checks of the uniqueness query: the key without
   `entered_sim_time` repeats within an episode, and (patient, pathway, state)
   repeats on the run restart (`arrived` in runs 1 and 2) -- `episode_number`
   is what tells the restart apart.
4. The overlay's `fact_pathway_state` SQL blocks run on the fixture export:
   the 4-hour clock (2 of 3 attendances within four hours) and the key's
   `-- expect: no rows` invariant.

Exits non-zero on any step that does not hold.

Sprint: lifecycle-selection
Phase: 6

Run from the worktree root:
    uv run python docs/sprints/lifecycle-selection/demos/phase_6_nhs_pathway_state.py
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.nhs_pathway_world import (  # noqa: E402
    EXPECTED_PATHWAY_ROWS,
    HOUR_NS,
    NHS_LIFECYCLES,
    RUN_STATES,
    write_nhs_pathway_world,
)

from fabulexa_forge.cli import main as forge_main  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402

_NHS = _REPO_ROOT / "docs" / "examples" / "nhs"
_TABLE = "fact_pathway_state"
_KEY = ["patient_id", "pathway_type", "episode_number", "entered_sim_time"]


def _fixture_config(table: dict[str, object]) -> str:
    """nhs's journey table, verbatim, beside a thin dim_patient and a calendar."""
    return yaml.safe_dump(
        {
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
                    table,
                ]
            },
        },
        sort_keys=False,
    )


def _duplicates(conn: duckdb.DuckDBPyConnection, key: list[str]) -> int:
    """How many key values `fact_pathway_state` repeats."""
    columns = ", ".join(f'"{c}"' for c in key)
    query = f"SELECT {columns} FROM {_TABLE} GROUP BY ALL HAVING count(*) > 1"
    return len(conn.execute(query).fetchall())


def _overlay_blocks() -> list[str]:
    """The overlay's SQL blocks that read `fact_pathway_state`."""
    spec = importlib.util.spec_from_file_location(
        "qa_readme_sql", _REPO_ROOT / "tools" / "qa" / "readme_sql.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    markdown = (_NHS / "README-overlay.md").read_text(encoding="utf-8")
    return [b.text for b in module.extract_sql_blocks(markdown) if _TABLE in b.text]


def main() -> int:
    """Run the four steps; 0 when every one holds."""
    print("== 1. the nhs config ==")
    config = load_export_config(_NHS / "dimensional.yaml")
    assert config.dimensional is not None
    tables = {t.name: t for t in config.dimensional.tables}
    retired = [f"fact_{name}_state" for name in NHS_LIFECYCLES]
    journey = tables[_TABLE]
    print(f"  retired tables declared: {[n for n in retired if n in tables]}")
    print(f"  {_TABLE}: grain={journey.source.grain} key={journey.key}")
    print(f"  lifecycles: {journey.source.lifecycles}")
    ok = not any(name in tables for name in retired)
    ok &= journey.source.grain == "journey"
    ok &= journey.source.lifecycles == list(NHS_LIFECYCLES)
    ok &= journey.key == _KEY

    raw = yaml.safe_load((_NHS / "dimensional.yaml").read_text(encoding="utf-8"))
    declared = next(t for t in raw["dimensional"]["tables"] if t["name"] == _TABLE)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_nhs_pathway_world(emit_dir)
        config_path = root / "dimensional.yaml"
        config_path.write_text(_fixture_config(declared), encoding="utf-8")
        out = root / "nhs.duckdb"
        exported = forge_main(
            ["export", str(emit_dir), str(config_path), str(out), "--fmt", "duckdb"]
        )
        print(f"  fixture export: exit {exported}")
        ok &= exported == 0

        with duckdb.connect(str(out), read_only=True) as conn:
            conn.execute("SET TimeZone = 'UTC'")
            print("== 2. the journey rows on the fixture ==")
            rows = conn.execute(
                "SELECT patient_id, pathway_type, episode_number, state,"
                f" entered_sim_time // {HOUR_NS},"
                " (epoch_ns(exited_at) - epoch_ns(TIMESTAMPTZ '2024-01-01'))"
                f" // {HOUR_NS}"
                f" FROM {_TABLE}"
            ).fetchall()
            for row in rows:
                print(f"  {row}")
            ok &= rows == EXPECTED_PATHWAY_ROWS
            ok &= all(isinstance(r[2], int) and r[2] >= 1 for r in rows)
            ok &= {r[1] for r in rows} == set(RUN_STATES)

            print("== 3. the key is unique; the mutants repeat ==")
            clean = _duplicates(conn, _KEY)
            no_instant = _duplicates(conn, _KEY[:3])
            no_episode = _duplicates(conn, ["patient_id", "pathway_type", "state"])
            print(f"  {_KEY}: {clean} repeated")
            print(f"  without entered_sim_time: {no_instant} repeated")
            print(f"  (patient_id, pathway_type, state): {no_episode} repeated")
            ok &= clean == 0 and no_instant > 0 and no_episode > 0
            episode_state = ["patient_id", "pathway_type", "episode_number", "state"]
            ok &= _duplicates(conn, episode_state) == 0

            print("== 4. the overlay's fact_pathway_state SQL ==")
            blocks = _overlay_blocks()
            results = [conn.cursor().execute(text).fetchall() for text in blocks]
            for result in results:
                print(f"  {result}")
            ok &= len(blocks) == 2
            ok &= results[0] == [(3, 3, 66.7)]
            ok &= results[1] == []

    if not ok:
        print("FAILURE: a step did not hold")
        return 1
    print("SUCCESS: fact_pathway_state is one journey table with a unique key")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

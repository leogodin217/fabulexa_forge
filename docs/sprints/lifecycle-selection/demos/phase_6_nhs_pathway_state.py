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

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.cli import main as forge_main  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402

_NHS = _REPO_ROOT / "docs" / "examples" / "nhs"
_TABLE = "fact_pathway_state"
_KEY = ["patient_id", "pathway_type", "episode_number", "entered_sim_time"]

#: nhs's nine lifecycles, in the registry order the config lists them.
_LIFECYCLES: tuple[str, ...] = (
    "patient_intake",
    "ed_attendance",
    "inpatient_spell",
    "outpatient_pathway",
    "diagnostic_request",
    "cancer_pathway",
    "surgical_pathway",
    "post_discharge_followup",
    "fft_survey",
)

#: (initial, other non-terminal..., terminal...) per lifecycle the fixture runs;
#: the six it never runs declare `waiting` and a terminal `closed`.
_STATES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "patient_intake": (("routed",), ("complete",)),
    "ed_attendance": (("arrived", "triaged"), ("admitted", "discharged_home")),
    "inpatient_spell": (
        ("admitted_to_ward", "medically_fit"),
        ("inpatient_discharged",),
    ),
}

#: One hour of simulated time, in nanoseconds.
_H = 3_600_000_000_000

#: (patient, lifecycle, hour, state, run) per lifecycle change; a run's start
#: writes its state and its run. Every lifecycle starts at run 0 (state NULL)
#: at the patient's creation, written separately below.
_CHANGES: tuple[tuple[str, str, int, str, int | None], ...] = (
    ("p1", "patient_intake", 0, "routed", 1),
    ("p1", "patient_intake", 1, "complete", None),
    ("p1", "ed_attendance", 1, "arrived", 1),
    ("p1", "ed_attendance", 2, "triaged", None),
    ("p1", "ed_attendance", 6, "admitted", None),
    ("p1", "inpatient_spell", 6, "admitted_to_ward", 1),
    ("p1", "inpatient_spell", 30, "medically_fit", None),
    ("p1", "inpatient_spell", 50, "inpatient_discharged", None),
    ("p1", "ed_attendance", 100, "arrived", 2),
    ("p1", "ed_attendance", 101, "triaged", None),
    ("p1", "ed_attendance", 103, "discharged_home", None),
    ("p2", "patient_intake", 10, "routed", 1),
    ("p2", "patient_intake", 11, "complete", None),
    ("p2", "ed_attendance", 11, "arrived", 1),
    ("p2", "ed_attendance", 13, "discharged_home", None),
)

#: Each patient's (record_index, created hour).
_PATIENTS: dict[str, tuple[int, int]] = {"p1": (0, 0), "p2": (1, 10)}

_Row = tuple[object, ...]

#: (patient_id, pathway_type, episode_number, state, entered hour, exited hour).
EXPECTED: list[_Row] = [
    ("p1", "patient_intake", 1, "routed", 0, 1),
    ("p1", "patient_intake", 1, "complete", 1, None),
    ("p1", "ed_attendance", 1, "arrived", 1, 2),
    ("p1", "ed_attendance", 1, "triaged", 2, 6),
    ("p1", "ed_attendance", 1, "admitted", 6, 100),
    ("p1", "ed_attendance", 2, "arrived", 100, 101),
    ("p1", "ed_attendance", 2, "triaged", 101, 103),
    ("p1", "ed_attendance", 2, "discharged_home", 103, None),
    ("p1", "inpatient_spell", 1, "admitted_to_ward", 6, 30),
    ("p1", "inpatient_spell", 1, "medically_fit", 30, 50),
    ("p1", "inpatient_spell", 1, "inpatient_discharged", 50, None),
    ("p2", "patient_intake", 1, "routed", 10, 11),
    ("p2", "patient_intake", 1, "complete", 11, None),
    ("p2", "ed_attendance", 1, "arrived", 11, 13),
    ("p2", "ed_attendance", 1, "discharged_home", 13, None),
]


def _lifecycle_decl(name: str) -> LifecycleDecl:
    """One lifecycle: its fixture states, the last group terminal."""
    running, terminal = _STATES.get(name, (("waiting",), ("closed",)))
    return LifecycleDecl(
        name=name,
        initial_state=running[0],
        description=f"The {name} pathway.",
        states=(
            *(StateDecl(state) for state in running),
            *(
                StateDecl(state, terminal=True, deactivates_record=False)
                for state in terminal
            ),
        ),
    )


def _final(patient: str, lifecycle: str) -> tuple[str | None, int, int | None]:
    """A lifecycle's (state, run, entered) on the patient's records row."""
    changes = [c for c in _CHANGES if c[0] == patient and c[1] == lifecycle]
    if not changes:
        return None, 0, None
    started = [c for c in changes if c[4] is not None]
    return changes[-1][3], started[-1][4] or 0, started[-1][2] * _H


def _patient_row(patient: str) -> dict[str, object]:
    """A patient's records row at the horizon."""
    index, created = _PATIENTS[patient]
    last = max(c[2] for c in _CHANGES if c[0] == patient)
    row = structural_row(patient, index, created * _H, last * _H, "listed", None)
    for lifecycle in _LIFECYCLES:
        state, run, entered = _final(patient, lifecycle)
        row[f"prop__state__{lifecycle}"] = state
        row[f"prop__run__{lifecycle}"] = run
        row[f"prop__entered__{lifecycle}"] = entered
    return row


def _history() -> list[dict[str, object]]:
    """Every patient's run-0 creation rows, then each lifecycle change."""
    rows = []
    for patient, (_, created) in _PATIENTS.items():
        for lifecycle in _LIFECYCLES:
            at = created * _H
            rows.append(
                history_row("patient", patient, f"state__{lifecycle}", at, None)
            )
            rows.append(history_row("patient", patient, f"run__{lifecycle}", at, "0"))
    for patient, lifecycle, hour, state, run in _CHANGES:
        at = hour * _H
        rows.append(history_row("patient", patient, f"state__{lifecycle}", at, state))
        if run is not None:
            rows.append(
                history_row("patient", patient, f"run__{lifecycle}", at, str(run))
            )
    # One net value per (record, property, instant): a run-1 start at creation
    # replaces the run-0 row written at the same instant.
    net: dict[tuple[object, ...], dict[str, object]] = {}
    for row in rows:
        net[(row["record_id"], row["property"], row["sim_time"])] = row
    return list(net.values())


def write_fixture(dest: Path) -> None:
    """A patient type declaring nhs's nine lifecycles and running three."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                lifecycles=_LIFECYCLES,
                element_columns={
                    name: ({"name": "elem__value", "type": "VARCHAR"},)
                    for name in ("roles__bound", "roles__output")
                },
            ),
        ),
        lifecycles=tuple(_lifecycle_decl(name) for name in _LIFECYCLES),
        rows={
            "records__patient": [_patient_row(p) for p in _PATIENTS],
            "history": _history(),
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 200 * _H,
                "replication": "",
            },
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )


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
    retired = [f"fact_{name}_state" for name in _LIFECYCLES]
    journey = tables[_TABLE]
    print(f"  retired tables declared: {[n for n in retired if n in tables]}")
    print(f"  {_TABLE}: grain={journey.source.grain} key={journey.key}")
    print(f"  lifecycles: {journey.source.lifecycles}")
    ok = not any(name in tables for name in retired)
    ok &= journey.source.grain == "journey"
    ok &= journey.source.lifecycles == list(_LIFECYCLES)
    ok &= journey.key == _KEY

    raw = yaml.safe_load((_NHS / "dimensional.yaml").read_text(encoding="utf-8"))
    declared = next(t for t in raw["dimensional"]["tables"] if t["name"] == _TABLE)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_fixture(emit_dir)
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
                f" entered_sim_time // {_H},"
                f" (epoch_ns(exited_at) - epoch_ns(TIMESTAMPTZ '2024-01-01')) // {_H}"
                f" FROM {_TABLE}"
            ).fetchall()
            for row in rows:
                print(f"  {row}")
            ok &= rows == EXPECTED
            ok &= all(isinstance(r[2], int) and r[2] >= 1 for r in rows)
            ok &= {r[1] for r in rows} == set(_STATES)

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

#!/usr/bin/env python
"""
Demo: the dimensional `journey` grain and `init`'s journey fact.

On a fixture type running two lifecycles (`patient` runs `ed`, then `ward`;
both declare `waiting` with one gloss and `discharged` with two):

- p1 starts `ed` at its creation (waiting 0, triaged 10, re-enters triaged at
  15 with no `history` row, discharged 20) and starts it again at 50 (run 2,
  waiting); it never starts `ward`.
- p2 starts `ed` at 5 (waiting, triaged 8) and `ward` at 30 (waiting,
  admitted 35, discharged 60), starting `ward` again at 80 (run 2, waiting).
- `engine__decision` rows name each episode: x1 (p1, ed, run 1), x2 (p1, ed,
  run 2), x3 (p2, ward, run 1).

1. A journey fact over `lifecycles: [ward, ed]` (config order reversed): one
   row per (record, lifecycle, state, run) interval with run >= 1, ordered by
   the registry (`ed` before `ward`); the re-entry makes no row, the restart
   opens a run-2 row, p1 has no `ward` row.
2. `where: {state: {not_in: [discharged]}}` narrows after the intervals are
   formed: the kept rows end where the series next changed.
3. Every decision joins the journey rows of its episode on (record,
   lifecycle, run).
4. The manifest's declared values: `lifecycle` in registry order with the
   lifecycles' descriptions; `state` once per name, first-occurrence order,
   glossed only where the declaring lifecycles agree (`waiting` yes,
   `discharged` no).
5. `init --mode dimensional` proposes `fact_patient_journey` over both
   lifecycles, keyed `[patient_id, lifecycle, run, entered_sim_time]`, and the
   unedited proposal exports with exit 0.

Exits non-zero on any step that does not hold.

Sprint: lifecycle-selection
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/lifecycle-selection/demos/phase_5_journey_grain.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.cli import main as forge_main  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

JOURNEY_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: fact_patient_journey
      role: fact
      source: {grain: journey, kind: patient, lifecycles: [ward, ed]}
      key: [patient_id, lifecycle, run, entered_sim_time]
      columns:
        - {name: patient_id, from: record_id}
        - {name: lifecycle, from: lifecycle}
        - {name: run, from: run}
        - {name: state, from: state}
        - {name: entered_sim_time, from: sim_time}
        - {name: left_sim_time, from: lead_sim_time}
    - name: fact_open_episode
      role: fact
      source:
        grain: journey
        kind: patient
        lifecycles: [ed, ward]
        where: {state: {not_in: [discharged]}}
      key: [patient_id, lifecycle, run, entered_sim_time]
      columns:
        - {name: patient_id, from: record_id}
        - {name: lifecycle, from: lifecycle}
        - {name: run, from: run}
        - {name: state, from: state}
        - {name: entered_sim_time, from: sim_time}
        - {name: left_sim_time, from: lead_sim_time}
    - name: fact_decision
      role: fact
      source: {grain: records, kind: engine__decision}
      key: [decision_id]
      columns:
        - {name: decision_id, from: record_id}
        - {name: patient_id, correlation: prop__subject}
        - {name: lifecycle, from: prop__lifecycle}
        - {name: run, from: prop__run}
"""

_Row = tuple[object, ...]

EXPECTED_JOURNEY: list[_Row] = [
    ("p1", "ed", 1, "waiting", 0, 10),
    ("p1", "ed", 1, "triaged", 10, 20),
    ("p1", "ed", 1, "discharged", 20, 50),
    ("p1", "ed", 2, "waiting", 50, None),
    ("p2", "ed", 1, "waiting", 5, 8),
    ("p2", "ed", 1, "triaged", 8, None),
    ("p2", "ward", 1, "waiting", 30, 35),
    ("p2", "ward", 1, "admitted", 35, 60),
    ("p2", "ward", 1, "discharged", 60, 80),
    ("p2", "ward", 2, "waiting", 80, None),
]


def _constant(name: str, duckdb_type: str) -> dict[str, object]:
    """An untracked, constant-class property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=False, temporal_class="constant"
    )


def _patient_row(
    structural: dict[str, object],
    ed: tuple[str | None, int, int | None],
    ward: tuple[str | None, int, int | None],
) -> dict[str, object]:
    """A patient's records row; `ed` / `ward` are (state, run, entered)."""
    return {
        **structural,
        "prop__state__ed": ed[0],
        "prop__run__ed": ed[1],
        "prop__entered__ed": ed[2],
        "prop__state__ward": ward[0],
        "prop__run__ward": ward[1],
        "prop__entered__ward": ward[2],
    }


def _decision_row(
    record_id: str, record_index: int, at: int, subject: str, lifecycle: str, run: int
) -> dict[str, object]:
    """One engine__decision on `subject`'s lifecycle run."""
    return {
        **structural_row(record_id, record_index, at, at, "engine", None),
        "prop__lifecycle": lifecycle,
        "prop__run": run,
        "prop__subject": subject,
        "ref_index__subject": 0 if subject == "p1" else 1,
    }


#: (record, property, sim_time, value) per `history` row. p1's re-entry of
#: `triaged` at 15 writes none; a run's start writes its state and its run.
_HISTORY: tuple[tuple[str, str, int, str | None], ...] = (
    ("p1", "state__ed", 0, "waiting"),
    ("p1", "run__ed", 0, "1"),
    ("p1", "state__ward", 0, None),
    ("p1", "run__ward", 0, "0"),
    ("p1", "state__ed", 10, "triaged"),
    ("p1", "state__ed", 20, "discharged"),
    ("p1", "state__ed", 50, "waiting"),
    ("p1", "run__ed", 50, "2"),
    ("p2", "state__ed", 5, "waiting"),
    ("p2", "run__ed", 5, "1"),
    ("p2", "state__ward", 5, None),
    ("p2", "run__ward", 5, "0"),
    ("p2", "state__ed", 8, "triaged"),
    ("p2", "state__ward", 30, "waiting"),
    ("p2", "run__ward", 30, "1"),
    ("p2", "state__ward", 35, "admitted"),
    ("p2", "state__ward", 60, "discharged"),
    ("p2", "state__ward", 80, "waiting"),
    ("p2", "run__ward", 80, "2"),
)


def write_fixture(dest: Path) -> None:
    """The two-lifecycle patient world (see the module docstring)."""
    waiting = StateDecl("waiting", description="Waiting to be seen.")
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                lifecycles=("ed", "ward"),
                element_columns={
                    name: ({"name": "elem__value", "type": "VARCHAR"},)
                    for name in ("roles__bound", "roles__output")
                },
            ),
        ),
        lifecycles=(
            LifecycleDecl(
                name="ed",
                initial_state="waiting",
                description="An emergency-department attendance.",
                states=(
                    waiting,
                    StateDecl("triaged"),
                    StateDecl(
                        "discharged",
                        terminal=True,
                        deactivates_record=False,
                        description="Left the ED.",
                    ),
                ),
            ),
            LifecycleDecl(
                name="ward",
                initial_state="waiting",
                description="An inpatient ward stay.",
                states=(
                    waiting,
                    StateDecl("admitted"),
                    StateDecl(
                        "discharged",
                        terminal=True,
                        deactivates_record=False,
                        description="Left the ward.",
                    ),
                ),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="A decision made on a record's lifecycle run",
                columns=(
                    _constant("lifecycle", "VARCHAR"),
                    _constant("run", "BIGINT"),
                    *reference_columns(
                        "subject",
                        "patient",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
        ),
        rows={
            "records__patient": [
                _patient_row(
                    structural_row("p1", 0, 0, 50, "listed", None),
                    ("waiting", 2, 50),
                    (None, 0, None),
                ),
                _patient_row(
                    structural_row("p2", 1, 5, 80, "listed", None),
                    ("triaged", 1, 8),
                    ("waiting", 2, 80),
                ),
            ],
            "records__engine__decision": [
                _decision_row("x1", 0, 10, "p1", "ed", 1),
                _decision_row("x2", 1, 55, "p1", "ed", 2),
                _decision_row("x3", 2, 35, "p2", "ward", 1),
            ],
            "history": [history_row("patient", *row) for row in _HISTORY],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )


def _export(emit_dir: Path, out: Path) -> None:
    """The one-shot export of JOURNEY_CONFIG to a DuckDB file."""
    config = ExportConfig.model_validate(yaml.safe_load(JOURNEY_CONFIG))
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            config,
            out,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )


def _rows(conn: duckdb.DuckDBPyConnection, table: str) -> list[_Row]:
    """A table's rows in its written order."""
    return conn.execute(f'SELECT * FROM "{table}"').fetchall()


def _manifest_options(manifest: Path, table: str) -> dict[str, list]:
    """The manifest's `enum_options` of `table`'s `lifecycle` and `state`."""
    document = json.loads(manifest.read_text())
    entry = next(t for t in document["tables"] if t["name"] == table)
    return {
        c["name"]: [(o["value"], o["description"]) for o in c["enum_options"]]
        for c in entry["columns"]
        if c["name"] in ("lifecycle", "state")
    }


def main() -> int:
    """Run the five steps; 0 when every one holds."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_fixture(emit_dir)
        out = root / "journey.duckdb"
        _export(emit_dir, out)

        with duckdb.connect(str(out), read_only=True) as conn:
            print("== 1. the journey rows (registry order, run restarts) ==")
            journey = _rows(conn, "fact_patient_journey")
            for row in journey:
                print(f"  {row}")
            ok = journey == EXPECTED_JOURNEY
            ok &= not any(r[0] == "p1" and r[1] == "ward" for r in journey)

            print("== 2. where: {state: {not_in: [discharged]}} ==")
            open_rows = _rows(conn, "fact_open_episode")
            for row in open_rows:
                print(f"  {row}")
            ok &= open_rows == [r for r in EXPECTED_JOURNEY if r[3] != "discharged"]

            print("== 3. decisions join their episode on (record, lifecycle, run) ==")
            joined = conn.execute(
                'SELECT d."decision_id", d."patient_id", d."lifecycle", d."run",'
                ' count(j."state") FROM "fact_decision" AS d'
                ' LEFT JOIN "fact_patient_journey" AS j'
                ' USING ("patient_id", "lifecycle", "run")'
                " GROUP BY ALL ORDER BY 1"
            ).fetchall()
            for row in joined:
                print(f"  {row[:4]} -> {row[4]} journey rows")
            ok &= [row[4] for row in joined] == [3, 1, 3]

        print("== 4. declared values (manifest enum_options) ==")
        options = _manifest_options(
            root / "journey-dimensional-manifest.json", "fact_patient_journey"
        )
        for name, values in options.items():
            print(f"  {name}: {values}")
        ok &= options["lifecycle"] == [
            ("ed", "An emergency-department attendance."),
            ("ward", "An inpatient ward stay."),
        ]
        ok &= options["state"] == [
            ("waiting", "Waiting to be seen."),
            ("triaged", None),
            ("discharged", None),
            ("admitted", None),
        ]

        print("== 5. init's proposal, exported unedited ==")
        proposal = root / "dimensional.yaml"
        init_args = ["init", "--mode", "dimensional", str(emit_dir), str(proposal)]
        ok &= forge_main(init_args) == 0
        tables = yaml.safe_load(proposal.read_text())["dimensional"]["tables"]
        stub = next(t for t in tables if t["name"] == "fact_patient_journey")
        print(f"  source: {stub['source']}")
        print(f"  key: {stub['key']}")
        print(f"  columns: {[c['name'] for c in stub['columns']]}")
        ok &= stub["source"] == {
            "grain": "journey",
            "kind": "patient",
            "lifecycles": ["ed", "ward"],
        }
        ok &= stub["key"] == ["patient_id", "lifecycle", "run", "entered_sim_time"]
        ok &= not any(t["name"].startswith("fact_patient_e") for t in tables)
        (root / "init").mkdir()
        exported = forge_main(
            ["export", str(emit_dir), str(proposal), str(root / "init"), "--fmt", "csv"]
        )
        print(f"  export of the unedited proposal: exit {exported}")
        ok &= exported == 0

    if not ok:
        print("FAILURE: a step did not hold")
        return 1
    print("SUCCESS: the journey grain and init's journey fact hold")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

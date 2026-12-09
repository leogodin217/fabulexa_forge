#!/usr/bin/env python
"""
Demo: the QA surface — the config-driven SCD-2 gate, and `init` facts that join.

On the recipe fixture (the bed world, written to a temp dir):
  (a) exports the `dim-scd2-from-records` and `dim-scd2-date-window` recipes to
      DuckDB; runs the baseline gate (`git show c814e2e:tools/qa/scd2_windows.py`
      into a temp copy, which takes the dataset alone) and the new gate (config,
      dataset) on the first: baseline `scd2_tables_checked: []`, new
      `["dim_patient"]`, exit 0; the date-window dataset passes too;
  (b) plants an overlap in a copy of the first dataset: exit 1, the overlap
      sample names `p001`;
  (c) a config declaring a Type-2 table the dataset lacks: exit 3.
On the spanning fixture:
  (d) runs `init --mode dimensional`, exports the proposal unedited, prints the
      `fact_order` / `fact_parcel` columns and the orphan count per active edge
      (all 0), and runs `refs_resolve.py`, which lists the two `fact_order` fks.

Every subprocess runs under `timeout 300`. Exit 0 only when every claim holds.

Sprint: security-logs-and-saas-billing
Phase: 1

Run from the worktree root:
    uv run python \
        docs/sprints/security-logs-and-saas-billing/demos/phase_1_qa_surface.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb
import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.spanning import write_spanning  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.reader.emit import open_emit  # noqa: E402
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX  # noqa: E402

FORGE = Path(sys.executable).parent / "fabulexa-forge"
QA = REPO / "tools" / "qa"
RECIPES = REPO / "examples" / "recipes"
BASELINE_REV = "c814e2e"
SUBPROCESS_LIMIT_S = "300"

GHOST_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_ward_history
      role: dim
      scd: type2
      source: {grain: records, kind: patient}
      key: [ward_patient_id, valid_from]
      columns:
        - {name: ward_patient_id, from: record_id}
        - {name: status, from: prop__status}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

PLANT_OVERLAP = (
    "UPDATE dim_patient SET valid_to = valid_to + INTERVAL 12 HOUR"
    " WHERE patient_id = 'p001'"
    " AND valid_from = (SELECT min(valid_from) FROM dim_patient"
    " WHERE patient_id = 'p001')"
)


def run(*argv: str | Path) -> subprocess.CompletedProcess[str]:
    """Run one command under `timeout 300`."""
    return subprocess.run(
        ["timeout", SUBPROCESS_LIMIT_S, *map(str, argv)],
        capture_output=True,
        text=True,
        check=False,
    )


def forge(*args: str | Path) -> None:
    """Run one fabulexa-forge CLI command; raise on failure."""
    done = run(FORGE, *args)
    if done.returncode != 0:
        print(done.stdout, done.stderr, sep="\n")
        raise SystemExit(f"fabulexa-forge {args[0]} failed (rc {done.returncode})")


def gate(script: Path, *args: str | Path) -> tuple[int, dict[str, Any]]:
    """Run a QA gate script; return (exit code, JSON report)."""
    done = run(sys.executable, script, *args)
    return done.returncode, json.loads(done.stdout)


def export(bundle: Path, config: Path, out: Path) -> Path:
    """Export `config` from `bundle` to the DuckDB file `out`."""
    forge("export", bundle, config, out, "--fmt", "duckdb")
    return out


def check(claim: str, holds: bool) -> bool:
    """Print one claim's verdict; return whether it holds."""
    print(f"  [{'ok' if holds else 'FAIL'}] {claim}")
    return holds


def scd2_part(work: Path, baseline: Path) -> list[bool]:
    """Claims (a)-(c) on the recipe fixture."""
    gate_script = QA / "scd2_windows.py"
    bundle = work / "recipe_emit"
    bundle.mkdir()
    build_recipe_emit(bundle)
    records_cfg = RECIPES / "dim-scd2-from-records" / "config.yaml"
    date_cfg = RECIPES / "dim-scd2-date-window" / "config.yaml"
    records_ds = export(bundle, records_cfg, work / "scd2_records.duckdb")
    date_ds = export(bundle, date_cfg, work / "scd2_date.duckdb")

    print("(a) dim-scd2-from-records: dim_patient keyed patient_id")
    base_code, base_report = gate(baseline, records_ds)
    print(
        f"    baseline: exit {base_code}, checked {base_report['scd2_tables_checked']}"
    )
    code, report = gate(gate_script, records_cfg, records_ds)
    print(f"    new:      exit {code}, checked {report['scd2_tables_checked']}")
    date_code, date_report = gate(gate_script, date_cfg, date_ds)
    (date_result,) = date_report["results"]
    print(f"    date window: exit {date_code}, date_grain {date_result['date_grain']}")
    verdicts = [
        check("baseline checks nothing", base_report["scd2_tables_checked"] == []),
        check(
            "new gate checks dim_patient, exit 0",
            code == 0 and report["scd2_tables_checked"] == ["dim_patient"],
        ),
        check(
            "date-elected window passes",
            date_code == 0 and date_result["date_grain"] is True,
        ),
    ]

    print("(b) planted overlap in a copy")
    planted = work / "scd2_overlap.duckdb"
    shutil.copyfile(records_ds, planted)
    with duckdb.connect(str(planted)) as con:
        con.execute(PLANT_OVERLAP)
    code, report = gate(gate_script, records_cfg, planted)
    (result,) = report["results"]
    sample = result["overlaps"]["sample"]
    print(
        f"    exit {code}, overlaps {result['overlaps']['count']}, sample {sample[0]}"
    )
    verdicts.append(
        check(
            "exit 1 and the sample names p001",
            code == 1 and sample[0]["key"] == {"patient_id": "p001"},
        )
    )

    print("(c) a declared Type-2 table the dataset lacks")
    ghost = work / "ghost.yaml"
    ghost.write_text(GHOST_CONFIG, encoding="utf-8")
    code, report = gate(gate_script, ghost, records_ds)
    print(f"    exit {code}, unchecked {report['unchecked']}")
    verdicts.append(
        check(
            "exit 3 (UNGATED), naming dim_ward_history",
            code == 3 and "dim_ward_history" in report["unchecked"],
        )
    )
    return verdicts


def active_edges(
    bundle: Path, tables: list[dict[str, Any]]
) -> list[tuple[str, str, str]]:
    """(table, column, target table) of every active fk and correlation."""
    by_kind = {
        t["source"]["kind"]: t["name"]
        for t in tables
        if t["source"]["grain"] == "records"
    }
    edges: list[tuple[str, str, str]] = []
    with open_emit(bundle) as emit:
        for table in tables:
            kind = table["source"]["kind"]
            for column in table["columns"]:
                if "fk" in column:
                    edges.append((table["name"], column["name"], column["fk"]["to"]))
                elif "correlation" in column:
                    target = emit.sidecar.column(
                        f"{RECORDS_TABLE_PREFIX}{kind}", column["correlation"]
                    ).references
                    edges.append((table["name"], column["name"], by_kind[target]))
    return edges


def init_part(work: Path) -> list[bool]:
    """Claim (d) on the spanning fixture."""
    print("(d) init --mode dimensional on the spanning fixture, exported unedited")
    bundle = work / "spanning_emit"
    bundle.mkdir()
    write_spanning(bundle, None)
    proposal = work / "init.yaml"
    forge("init", bundle, proposal, "--mode", "dimensional")
    dataset = export(bundle, proposal, work / "init.duckdb")
    tables = yaml.safe_load(proposal.read_text(encoding="utf-8"))["dimensional"][
        "tables"
    ]
    edges = active_edges(bundle, tables)
    orphans: dict[tuple[str, str, str], int] = {}
    with duckdb.connect(str(dataset), read_only=True) as con:
        for name in ("fact_order", "fact_parcel"):
            cols = [r[0] for r in con.execute(f'DESCRIBE "{name}"').fetchall()]
            print(f"    {name}: {cols}")
        for edge in edges:
            table, column, target = edge
            row = con.execute(
                f'SELECT count(*) FROM "{table}" WHERE "{column}" IS NOT NULL'
                f' AND "{column}" NOT IN (SELECT id FROM "{target}")'
            ).fetchone()
            orphans[edge] = row[0] if row is not None else -1
            print(f"    {table}.{column} -> {target}: {orphans[edge]} orphans")
    code, refs = gate(QA / "refs_resolve.py", proposal, dataset)
    print(f"    refs_resolve: exit {code}")
    for r in refs["results"]:
        print(
            f"      {r['table']}.{r['column']} -> {r['target']}: orphans"
            f" {r['orphan_row_count']}"
        )
    checked = {(r["table"], r["column"]) for r in refs["results"]}
    return [
        check(
            "fact_order carries customer_id and courier_id; fact_parcel shipment_id",
            {
                ("fact_order", "customer_id", "dim_customer"),
                ("fact_order", "courier_id", "dim_courier"),
                ("fact_parcel", "shipment_id", "fact_order"),
            }
            <= set(edges),
        ),
        check("0 orphans on every active edge", set(orphans.values()) == {0}),
        check(
            "refs_resolve exits 0 and lists both fact_order fks",
            code == 0
            and {("fact_order", "customer_id"), ("fact_order", "courier_id")}
            <= checked,
        ),
    ]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        baseline = work / "baseline_scd2_windows.py"
        shown = run(
            "git", "-C", REPO, "show", f"{BASELINE_REV}:tools/qa/scd2_windows.py"
        )
        if shown.returncode != 0:
            print(shown.stderr)
            return 1
        baseline.write_text(shown.stdout, encoding="utf-8")
        verdicts = scd2_part(work, baseline) + init_part(work)
    if all(verdicts):
        print(
            "SUCCESS: the SCD-2 gate checks declared Type-2 tables by config;"
            " init's unedited facts join their dims"
        )
        return 0
    print("FAILURE: at least one claim did not hold")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

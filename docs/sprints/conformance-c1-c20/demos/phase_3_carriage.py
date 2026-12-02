#!/usr/bin/env python
"""
Demo: attribute carriage. Builds the spanning positive fixture in a temp dir,
materializes it through the corrupter engine's own `_materialize_state`,
writes it back with `write_base_emit` (no operation applied), prints C1, C3
and C12 on the output plus every carried table/column attribute (and whether
the output's `tables` equal the source's), then prints the truncated records
relation's origin columns for `records__patient` at T=20 beside the physical
values.
Sprint: conformance-c1-c20
Phase: 3

The emit is built by `tests/reader/_fixtures_build.build_spanning`, written
through the test tree's one fixture-emit authority
(`tests/_support/sidecar_builder.write_emit`).
Run from the repo root:
    uv run python docs/sprints/conformance-c1-c20/demos/phase_3_carriage.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "tests"))

from reader._fixtures_build import build_spanning  # noqa: E402

from fabulexa_forge.corrupters.base_writer import write_base_emit  # noqa: E402
from fabulexa_forge.corrupters.engine import _materialize_state  # noqa: E402
from fabulexa_forge.derivations.truncated_tape import (  # noqa: E402
    build_truncated_records_sql,
)
from fabulexa_forge.reader import open_emit  # noqa: E402
from fabulexa_forge.reader.conformance import validate  # noqa: E402

CARRIED_TABLE_ATTRIBUTES = ("engine_owned", "engine_written")
CARRIED_COLUMN_ATTRIBUTES = (
    "engine_written",
    "references_kinds",
    "references_kind_column",
    "ids_of_kind_in",
)
TRUNCATE_AT = 20


def _write_back(source: Path, out: Path) -> bool:
    """Write the spanning working set back; print C1/C3/C12 and the carried
    attributes; return whether the three checks pass and `tables` match."""
    with open_emit(source) as emit:
        write_base_emit(_materialize_state(emit), emit.sidecar.raw, out)
    with open_emit(out) as emit:
        by_id = {result.check: result for result in validate(emit).results}
    print("Written emit, unchanged names and types:")
    checks_ok = True
    for check_id in ("C1", "C3", "C12"):
        result = by_id[check_id]
        checks_ok = checks_ok and result.passed
        print(f"  {check_id}: {'PASS' if result.passed else 'FAIL'} {result.messages}")

    written = json.loads((out / "base.json").read_text(encoding="utf-8"))
    print("Carried attributes:")
    for table in written["tables"]:
        table_attrs = {a: table[a] for a in CARRIED_TABLE_ATTRIBUTES if a in table}
        print(f"  {table['name']} {table_attrs}")
        for column in table["columns"]:
            column_attrs = {
                a: column[a] for a in CARRIED_COLUMN_ATTRIBUTES if a in column
            }
            if column_attrs:
                print(f"      {column['name']} {column_attrs}")

    original = json.loads((source / "base.json").read_text(encoding="utf-8"))
    same = written["tables"] == original["tables"]
    print(f"Output tables[] equal the source's: {same}")
    return checks_ok and same


def _truncated_origins(source: Path) -> bool:
    """Print the truncated relation's origin columns for records__patient at
    T beside the physical values; return whether they agree."""
    with open_emit(source) as emit:
        truncated = emit.query_arrow(
            build_truncated_records_sql(emit.sidecar, "trunk", "patient", TRUNCATE_AT),
            (),
        ).to_pylist()
        physical = {
            record_id: (origin, number)
            for record_id, origin, number in emit.query(
                'SELECT "record_id", "origin", "origin_number"'
                ' FROM "records__patient" WHERE "created_sim_time" <= ?',
                (TRUNCATE_AT,),
            )
        }
    print(f"Truncated records__patient at T={TRUNCATE_AT} (record_id, origin, n):")
    kept = {}
    for row in sorted(truncated, key=lambda r: r["record_id"]):
        kept[row["record_id"]] = (row["origin"], row["origin_number"])
        print(f"  {row['record_id']}  {row['origin']}  {row['origin_number']}")
    agree = kept == physical
    print(f"Origin columns equal the physical values: {agree}")
    return agree


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "spanning"
        source.mkdir()
        build_spanning(source)
        written_ok = _write_back(source, root / "written")
        print()
        origins_ok = _truncated_origins(source)
    if written_ok and origins_ok:
        print("SUCCESS: attributes carried through the writer; origins carried at T")
        return 0
    print("FAILURE: see above")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

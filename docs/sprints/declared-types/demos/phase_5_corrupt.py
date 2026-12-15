#!/usr/bin/env python
"""
Demo: a corrupted bundle keeps the types the producer declared.

The typed world (`tag` and `batch` UUID, `big` HUGEINT, an owner's UUID
`presentation_id`, a membership table with UUID and HUGEINT elements, beside
BIGINT, DOUBLE, DATE and BOOLEAN columns), through `fabulexa-forge corrupt`:

1. Each of the twelve operation kinds in a run of its own. Every column of the
   output has the source's type, in `base.json` and in `run.duckdb`, and every
   row the operation did not touch is in the output as it was.
2. Sentinels: a HUGEINT past 38 digits and a UUID are written exactly; `n/a`
   over the UUID column is refused, naming the table, the column and the type.
3. `schema_drift`: BIGINT retyped to HUGEINT is written as HUGEINT, UUID
   retyped to VARCHAR as text.

Exits non-zero on any step that does not hold.

Sprint: declared-types
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/declared-types/demos/phase_5_corrupt.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.typed_world import (  # noqa: E402
    PAIRS_TABLE,
    typed_uuid,
    write_typed_pairs_emit,
)

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402


@dataclass(frozen=True)
class OperationStep:
    """One operation kind's run over the typed world."""

    operation: str
    """The operation, as a YAML flow mapping without its `kind`."""
    changed: tuple[str, int]
    """The one table it changes and how many of its source rows it changes or
    removes."""


GADGET = "records__gadget"

OPERATIONS: dict[str, OperationStep] = {
    "null_cells": OperationStep(
        f"target: {{table: {GADGET}, columns: [prop__tag]}}, amount: {{count: 2}}",
        (GADGET, 2),
    ),
    "mutate_cells": OperationStep(
        f"target: {{table: {GADGET}, columns: [prop__big]}}, amount: {{count: 2}},"
        " mutation: {kind: resample}",
        (GADGET, 2),
    ),
    "duplicate_rows": OperationStep(
        f"target: {{table: {GADGET}}}, amount: {{count: 2}}", (GADGET, 0)
    ),
    "dangle_reference": OperationStep(
        f"target: {{table: {GADGET}, columns: [prop__owner]}}, amount: {{count: 1}}",
        (GADGET, 1),
    ),
    "mispoint_reference": OperationStep(
        f"target: {{table: {GADGET}, columns: [prop__owner]}}, amount: {{count: 1}}",
        (GADGET, 1),
    ),
    "insert_rows": OperationStep(
        f"target: {{table: {GADGET}, columns: [prop__tag, prop__big]}},"
        " amount: {count: 2}",
        (GADGET, 0),
    ),
    "delete_rows": OperationStep(
        "target: {table: records__owner}, amount: {count: 1}", ("records__owner", 1)
    ),
    "distort_intervals": OperationStep(
        f"target: {{table: {PAIRS_TABLE}}}, amount: {{count: 1}}, mode: gap",
        (PAIRS_TABLE, 1),
    ),
    "schema_drift": OperationStep(
        f"target: {{table: {GADGET}}}, rename_to: {{prop__tag: prop__label}}",
        (GADGET, 0),
    ),
    "freeze_series": OperationStep(
        "target: {table: history, where: {property: big}}, amount: {count: 1},"
        " cut: after_first",
        ("history", 1),
    ),
    "drop_events": OperationStep(
        "target: {table: history}, amount: {count: 2}", ("history", 2)
    ),
    "shift_sim_time": OperationStep(
        "target: {table: history}, amount: {count: 1},"
        " shift: {kind: offset, distribution: {shape: uniform, low: 5, high: 9}}",
        ("history", 1),
    ),
}
"""Each operation kind with the rows it is expected to change."""

RENAMED = {"prop__tag": "prop__label"}
"""The `schema_drift` step's rename."""

LOST_TYPES = ("UUID", "HUGEINT")
"""The world's types Arrow cannot return."""

BIG_SENTINEL = 10**38 + 5
"""Past `DECIMAL(38,0)`, and no DOUBLE."""

Types = dict[tuple[str, str], str]
"""(table, column) -> DuckDB type."""


@dataclass(frozen=True)
class Bundle:
    """What one emit holds."""

    declared: Types
    """The types `base.json` states."""
    physical: Types
    """The types DuckDB describes."""
    rows: dict[str, tuple[tuple[str, ...], list[tuple[object, ...]]]]
    """Each table's column names and rows."""


def _check(held: bool, label: str) -> bool:
    """Print one step's outcome; return whether it held."""
    print(f"  [{'ok' if held else 'FAIL'}] {label}")
    return held


def _read(emit_dir: Path) -> Bundle:
    """Read a whole bundle through the reader, typed."""
    declared: Types = {}
    physical: Types = {}
    rows: dict[str, tuple[tuple[str, ...], list[tuple[object, ...]]]] = {}
    with open_emit(emit_dir) as emit:
        for spec in emit.sidecar.tables():
            declared.update({(spec.name, c.name): c.type for c in spec.columns})
            table = emit.query_typed(f'SELECT * FROM "{spec.name}"', ())
            physical.update({(spec.name, n): t for n, t in table.types})
            rows[spec.name] = (
                tuple(table.data.schema.names),
                list(zip(*(c.to_pylist() for c in table.data.columns), strict=True)),
            )
    return Bundle(declared, physical, rows)


def _corrupt(work: Path, name: str, operation: str) -> tuple[int, Path, str]:
    """Run `corrupt` with one operation; return its exit code, the output
    directory and what it wrote to standard error."""
    config = work / f"{name}.yaml"
    config.write_text(f"seed: 11\noperations:\n  - {{{operation}}}\n", encoding="utf-8")
    out = work / name
    stderr = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
        code = cli.main(
            ["corrupt", str(work / "emit"), "--config", str(config), "--out", str(out)]
        )
    return code, out, stderr.getvalue().strip()


def _renamed(types: Types) -> Types:
    """`types` after the `schema_drift` step's rename."""
    return {(t, RENAMED.get(c, c)): sql_type for (t, c), sql_type in types.items()}


def _changed_rows(before: Bundle, after: Bundle) -> dict[str, int]:
    """Per table, how many source rows the output does not hold as they were."""
    return {
        table: (Counter(rows) - Counter(after.rows[table][1])).total()
        for table, (_names, rows) in before.rows.items()
    }


def operations_step(work: Path, source: Bundle) -> bool:
    """Step 1: every operation kind keeps every type and untouched row."""
    print("1. Every operation kind keeps the declared types")
    ok = _check(
        OPERATIONS.keys() == CORRUPTER_REGISTRY.keys(),
        f"{len(OPERATIONS)} operation kinds, the whole registry",
    )
    for kind, step in OPERATIONS.items():
        code, out, stderr = _corrupt(work, kind, f"kind: {kind}, {step.operation}")
        if not _check(code == 0, f"{kind}: exit {code} {stderr}"):
            ok = False
            continue
        result = _read(out)
        wanted = source
        if kind == "schema_drift":
            wanted = Bundle(
                _renamed(source.declared), _renamed(source.physical), source.rows
            )
        table, count = step.changed
        changed = {name: n for name, n in _changed_rows(source, result).items() if n}
        defects = json.loads((out / "defects.json").read_text(encoding="utf-8"))
        ok &= _check(
            result.declared == wanted.declared and result.physical == wanted.physical,
            f"{kind}: {len(wanted.physical)} columns, types as in the source",
        )
        ok &= _check(
            changed == ({table: count} if count else {}),
            f"{kind}: {len(defects['defects'])} defect(s), source rows changed:"
            f" {changed or 'none'}",
        )
    print("     declared and physical types, before -> after null_cells:")
    nulled = _read(work / "null_cells")
    for key, sql_type in source.physical.items():
        if sql_type in LOST_TYPES:
            print(
                f"       {'.'.join(key):32} {source.declared[key]} / {sql_type}"
                f" -> {nulled.declared[key]} / {nulled.physical[key]}"
            )
    return ok


def _written(bundle: Bundle, column: str) -> list[object]:
    """One gadget column's values."""
    names, rows = bundle.rows[GADGET]
    return [row[names.index(column)] for row in rows]


def sentinel_step(work: Path) -> bool:
    """Step 2: sentinels into the types Arrow cannot return."""
    print("2. Sentinels")
    ok = True
    for name, column, value in (
        ("sentinel_big", "prop__big", BIG_SENTINEL),
        ("sentinel_tag", "prop__tag", typed_uuid(999)),
    ):
        code, out, stderr = _corrupt(work, name, _sentinel(column, value))
        ok &= _check(code == 0, f"{column} <- {value}: exit {code} {stderr}")
        if code == 0:
            written = _written(_read(out), column).count(str(value))
            ok &= _check(written == 1, f"{column} holds it, exactly, {written} time(s)")
    code, out, stderr = _corrupt(work, "refused", _sentinel("prop__tag", "n/a"))
    named = all(part in stderr for part in (f"{GADGET}.prop__tag", "(UUID)", "'n/a'"))
    ok &= _check(code == 1 and named, f"n/a over prop__tag: exit {code}")
    print(f"       {stderr.splitlines()[0] if stderr else '(no message)'}")
    return ok & _check(not (out / "run.duckdb").exists(), "nothing written")


def _sentinel(column: str, value: object) -> str:
    """A `mutate_cells` sentinel over one cell of a gadget column."""
    return (
        f"kind: mutate_cells, target: {{table: {GADGET}, columns: [{column}]}},"
        f" amount: {{count: 1}}, mutation: {{kind: sentinel, value: {value}}}"
    )


def retype_step(work: Path, source: Bundle) -> bool:
    """Step 3: retypes into and out of a type Arrow cannot return."""
    print("3. Retypes")
    code, out, stderr = _corrupt(
        work,
        "retype",
        f"kind: schema_drift, target: {{table: {GADGET}}},"
        " retype_to: {prop__qty: HUGEINT, prop__tag: VARCHAR}",
    )
    if not _check(code == 0, f"exit {code} {stderr}"):
        return False
    result = _read(out)
    ok = True
    for column, wanted in (("prop__qty", "HUGEINT"), ("prop__tag", "VARCHAR")):
        key = (GADGET, column)
        types = (result.declared[key], result.physical[key])
        ok &= _check(types == (wanted, wanted), f"{column}: {types[0]} / {types[1]}")
        ok &= _check(
            Counter(map(str, _written(result, column)))
            == Counter(map(str, _written(source, column))),
            f"{column}: the same values",
        )
    return ok


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        (work / "emit").mkdir()
        write_typed_pairs_emit(work / "emit")
        source = _read(work / "emit")
        ok = operations_step(work, source)
        ok &= sentinel_step(work)
        ok &= retype_step(work, source)
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: every declared type survives every corrupter")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""
Demo: an any-kind reference is one edge with three encodings (Decision 11).

On the conformance spanning fixture, runs `null_cells`, `dangle_reference` and
`mispoint_reference` on `records__engine__decision.prop__subject` and prints the
three encodings (`prop__subject`, `ref_kind__subject`, `ref_index__subject`) of
each touched row before and after, each defect's impact and `validate`'s verdict
on C7, C17 and C18. Shows `mutate_cells` on the same column refused with its
class's error. Then classifies the golden diff between the phase's start and
end commits, so it holds on any later tree:

(a) only `cspan-null-engine-any-kind` differs, and no golden file is new;
(b) its `base.json` is identical;
(c) its `run.jsonl` differs exactly in `ref_kind__subject` and
    `ref_index__subject` of the nulled row, now NULL;
(d) its `defects.json` differs exactly in that defect's impact
    (`["C7", "C18"]` -> `["C18"]`), its `defect_id` and `counts.by_impact`.

Exits non-zero on anything else.

Sprint: references-timelines-intervals
Phase: 3

Run from the worktree root:
    uv run python \
        docs/sprints/references-timelines-intervals/demos/phase_3_any_kind_edge.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from reader._fixtures_build import build_spanning  # noqa: E402
from recipes._harness import failing_and_declared  # noqa: E402

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.corrupters.validate import validate_corrupt_config  # noqa: E402
from fabulexa_forge.errors import CorruptValidationError  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

START = "d6c490e"
"""The phase's start commit."""

END = "f7c11b0"
"""Phase 3's own commit; the classification's "after" side."""

GOLDEN_PREFIX = "tests/corrupters/golden/"
CASE = "cspan-null-engine-any-kind"
TABLE = "records__engine__decision"
EDGE = ("prop__subject", "ref_kind__subject", "ref_index__subject")
"""The any-kind edge's three encodings: the id, the target kind, the index."""

CO_NULLED = frozenset(EDGE[1:])
"""The encodings `null_cells` now nulls beside the id."""

VERDICT_CHECKS = ("C7", "C17", "C18")

OPERATION = """
seed: 7
operations:
  - kind: {kind}
    target:
      table: records__engine__decision
      columns: [prop__subject]
    amount: {{ rate: 1.0 }}
"""
"""One reference operation on every `prop__subject` cell."""

MUTATE = """
seed: 7
operations:
  - kind: mutate_cells
    target:
      table: records__engine__decision
      columns: [prop__subject]
    amount: { rate: 1.0 }
    mutation: { kind: typo }
"""
"""A value mutation on the any-kind reference id: refused at validate time."""


class DemoFailure(Exception):
    """An operation that did not write the edge as stated, or an unclassified
    golden difference."""


def _git(*args: str) -> str:
    """One git command's stdout."""
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def _edge_rows(emit_dir: Path) -> dict[str, tuple[object, ...]]:
    """Each `records__engine__decision` row's edge encodings, by record_id."""
    columns = ", ".join(f'"{name}"' for name in EDGE)
    with open_emit(emit_dir) as emit:
        table = emit.query_arrow(f'SELECT "record_id", {columns} FROM "{TABLE}"', ())
    return {
        row["record_id"]: tuple(row[name] for name in EDGE) for row in table.to_pylist()
    }


def _check_edge(
    kind: str, before: tuple[object, ...], after: tuple[object, ...]
) -> None:
    """The edge write each operation states (Decision 11).

    Raises:
        DemoFailure: The write differs from the operation's statement.
    """
    old_id, old_kind, _old_index = before
    new_id, new_kind, new_index = after
    if kind == "null_cells":
        ok = after == (None, None, None)
    elif kind == "dangle_reference":
        ok = (
            isinstance(new_id, str)
            and new_id.startswith("__dangling__")
            and new_index == -(int(new_id.removeprefix("__dangling__")) + 1)
            and new_kind == old_kind
        )
    else:
        ok = new_id != old_id and new_kind == old_kind and isinstance(new_index, int)
    if not ok:
        raise DemoFailure(f"{kind}: edge {before} -> {after} breaks its statement")


def _run_operation(kind: str) -> None:
    """Run one reference operation on a fresh spanning emit and print it.

    Raises:
        DemoFailure: No row touched, or an edge written against its statement.
    """
    config = CorruptConfig.model_validate(yaml.safe_load(OPERATION.format(kind=kind)))
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source"
        source.mkdir()
        build_spanning(source)
        out = Path(tmp) / "out"
        with open_emit(source) as emit:
            corrupt_emit(emit, config, out)
        before_rows, after_rows = _edge_rows(source), _edge_rows(out)
        manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
        failing, _declared = failing_and_declared(out)
    if not manifest["defects"]:
        raise DemoFailure(f"{kind}: no defect")
    print(f"{kind} on {TABLE}.prop__subject {EDGE}:")
    for defect in manifest["defects"]:
        record_id = dict(defect["location"]["row"]["keys"])["record_id"]
        before, after = before_rows[record_id], after_rows[record_id]
        _check_edge(kind, before, after)
        print(f"  {record_id}: {before} -> {after}  impact {defect['impact']}")
    verdicts = {
        check: "fails" if check in failing else "passes" for check in VERDICT_CHECKS
    }
    print(f"  validate: {verdicts}")


def _mutate_refusal() -> str:
    """`validate_corrupt_config`'s refusal of a typo on the reference id.

    Raises:
        DemoFailure: The config validated.
    """
    config = CorruptConfig.model_validate(yaml.safe_load(MUTATE))
    with tempfile.TemporaryDirectory() as tmp:
        build_spanning(Path(tmp))
        with open_emit(Path(tmp)) as emit:
            try:
                validate_corrupt_config(config, emit.sidecar)
            except CorruptValidationError as error:
                return str(error)
    raise DemoFailure("mutate_cells on prop__subject validated")


def _table_rows(run_jsonl: str) -> dict[str, tuple[list[str], list[str]]]:
    """`run.jsonl`'s tables: name -> (column names, row lines)."""
    tables: dict[str, tuple[list[str], list[str]]] = {}
    rows: list[str] = []
    for line in run_jsonl.splitlines():
        if line.startswith("{"):
            header = json.loads(line)
            rows = []
            tables[header["table"]] = ([name for name, _t in header["columns"]], rows)
        else:
            rows.append(line)
    return tables


def _classify_run(old: str, new: str) -> None:
    """(c): exactly the nulled row's two co-nulled encodings changed to NULL.

    Raises:
        DemoFailure: Any other difference.
    """
    old_tables, new_tables = _table_rows(old), _table_rows(new)
    if old_tables.keys() != new_tables.keys():
        raise DemoFailure("(c) run.jsonl's table set changed")
    for name, (old_columns, old_rows) in old_tables.items():
        new_columns, new_rows = new_tables[name]
        if old_columns != new_columns:
            raise DemoFailure(f"(c) {name}'s header changed")
        if name != TABLE:
            if old_rows != new_rows:
                raise DemoFailure(f"(c) {name}'s rows changed")
            continue
        removed = sorted(set(old_rows) - set(new_rows))
        added = sorted(set(new_rows) - set(old_rows))
        if len(removed) != 1 or len(added) != 1:
            raise DemoFailure(f"(c) {name}: {len(removed)} rows out, {len(added)} in")
        old_row = dict(zip(old_columns, json.loads(removed[0])))
        new_row = dict(zip(new_columns, json.loads(added[0])))
        changed = {key for key in old_row if old_row[key] != new_row[key]}
        if changed != CO_NULLED or any(new_row[key] is not None for key in changed):
            raise DemoFailure(f"(c) {name}: {sorted(changed)} changed, not NULLed")


def _classify_defects(old: str, new: str) -> None:
    """(d): exactly the defect's impact, its id and `counts.by_impact` changed.

    Raises:
        DemoFailure: Any other difference.
    """
    old_manifest, new_manifest = json.loads(old), json.loads(new)
    old_defects, new_defects = old_manifest["defects"], new_manifest["defects"]
    if len(old_defects) != 1 or len(new_defects) != 1:
        raise DemoFailure("(d) the case no longer declares exactly one defect")
    old_defect, new_defect = old_defects[0], new_defects[0]
    if old_defect["impact"] != ["C7", "C18"] or new_defect["impact"] != ["C18"]:
        raise DemoFailure(
            f"(d) impact {old_defect['impact']} -> {new_defect['impact']}"
        )
    old_defect["impact"] = new_defect["impact"]
    old_defect["defect_id"] = new_defect["defect_id"]
    old_manifest["counts"]["by_impact"] = new_manifest["counts"]["by_impact"]
    if new_manifest["counts"]["by_impact"] != {"C18": 1}:
        raise DemoFailure(f"(d) by_impact {new_manifest['counts']['by_impact']}")
    if old_manifest != new_manifest:
        raise DemoFailure("(d) defects.json differs beyond impact, id and by_impact")


def _classify_goldens() -> list[str]:
    """Classify every golden difference between the phase's start and end.

    Returns:
        The changed golden paths, each classified.

    Raises:
        DemoFailure: A difference no category explains.
    """
    new = _git(
        "diff", "--name-only", "--diff-filter=A", START, END, "--", GOLDEN_PREFIX
    )
    if new.strip():
        raise DemoFailure(f"(a) new golden files: {new.split()}")
    changed = _git("diff", "--name-only", START, END, "--", GOLDEN_PREFIX).split()
    classifiers: Mapping[str, Callable[[str, str], None]] = {
        "run.jsonl": _classify_run,
        "defects.json": _classify_defects,
    }
    for path in changed:
        case_name, file_name = path.removeprefix(GOLDEN_PREFIX).split("/")
        if case_name != CASE:
            raise DemoFailure(f"(a) another golden differs: {path}")
        if file_name == "base.json":
            raise DemoFailure(f"(b) {path} differs")
        classifiers[file_name](
            _git("show", f"{START}:{path}"),
            _git("show", f"{END}:{path}"),
        )
    if sorted(changed) != sorted(
        f"{GOLDEN_PREFIX}{CASE}/{name}" for name in classifiers
    ):
        raise DemoFailure(f"(c)/(d) expected run.jsonl and defects.json, got {changed}")
    return changed


def main() -> int:
    try:
        for kind in ("null_cells", "dangle_reference", "mispoint_reference"):
            _run_operation(kind)
        print(f"mutate_cells on prop__subject refused: {_mutate_refusal()}")
        changed = _classify_goldens()
        print(f"golden differences {START}..{END}, each classified:")
        for path in changed:
            print(f"  {path}")
    except DemoFailure as failure:
        print(f"FAIL: {failure}")
        return 1
    print("SUCCESS: the any-kind edge is written whole; only the stated golden moved")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

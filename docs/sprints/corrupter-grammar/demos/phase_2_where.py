#!/usr/bin/env python
"""
Demo: a corrupt operation's `where` takes the predicate grammar of an export.

The bed world through the CLI:

1. One `drop_events` over a list of three properties: one population, one draw,
   each defect naming its own property.
2. A misspelt property is refused at load with its closest match, and nothing
   is written.
3. A value an earlier operation of the config wrote is selected, outside the
   column's declared values; alone, the same entry is refused.
4. A `history` value of one property is compared in its declared type: '06'
   selects the BIGINT headcount 6. Without one property the text is compared,
   and '06' selects nothing.

Exits non-zero on any step that does not hold.

Sprint: corrupter-grammar
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/corrupter-grammar/demos/phase_2_where.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402
from fabulexa_forge.corrupters.manifest import DefectRecord, RowLocator  # noqa: E402

THREE_PROPERTIES = """
seed: 7
operations:
  - kind: drop_events
    name: outage
    target:
      table: history
      where: {kind: team, property: [status, shift, headcount]}
    amount: {count: 5}
"""

MISSPELT = """
seed: 7
operations:
  - kind: drop_events
    target:
      table: history
      where: {kind: team, property: [status, headcuont]}
    amount: {rate: 1.0}
"""

SELECT_WRITTEN = """
  - kind: delete_rows
    name: lost_marked
    target: {table: records__patient, where: {prop__status: "N/A"}}
    amount: {rate: 1.0}
"""

WRITTEN_THEN_SELECTED = (
    """
seed: 7
operations:
  - kind: mutate_cells
    name: marked
    target:
      table: records__patient
      columns: [prop__status]
      where: {prop__status: {not_in: [pending]}}
    amount: {rate: 1.0}
    mutation: {kind: sentinel, value: "N/A"}
"""
    + SELECT_WRITTEN
)

NEVER_WRITTEN = "seed: 7\noperations:" + SELECT_WRITTEN

TYPED_VALUE = """
seed: 7
operations:
  - kind: drop_events
    target:
      table: history
      where: {kind: team, property: headcount, value: "06"}
    amount: {rate: 1.0}
"""

TEXT_VALUE = """
seed: 7
operations:
  - kind: drop_events
    target:
      table: history
      where: {kind: team, value: "06"}
    amount: {rate: 1.0}
"""


def check(holds: bool, claim: str) -> None:
    """Print a claim's verdict; raise SystemExit(1) when it does not hold."""
    print(f"  [{'ok' if holds else 'FAILED'}] {claim}")
    if not holds:
        raise SystemExit(1)


def corrupt(root: Path, clean: Path, name: str, config: str) -> tuple[int, str, Path]:
    """Run `corrupt` with `config`; its exit code, stderr and output directory."""
    path, out = root / f"{name}.yaml", root / name
    path.write_text(config, encoding="utf-8")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        rc = forge(["corrupt", str(clean), "--config", str(path), "--out", str(out)])
    return rc, stderr.getvalue(), out


def defects(out: Path) -> list[DefectRecord]:
    """The defects a run declared."""
    declared = json.loads((out / "defects.json").read_text(encoding="utf-8"))["defects"]
    fields = DefectRecord.model_fields.keys() - {"defect_class"} | {"class"}
    return [
        DefectRecord.model_validate({k: v for k, v in d.items() if k in fields})
        for d in declared
    ]


def list_of_properties(root: Path, clean: Path) -> None:
    """Section 1: one draw over the union of three properties."""
    print("\n1. property: [status, shift, headcount], count: 5")
    rc, _, out = corrupt(root, clean, "outage", THREE_PROPERTIES)
    check(rc == 0, "corrupt exits 0")
    dropped = defects(out)
    named = Counter(
        dict(defect.location.row.keys)["property"]
        for defect in dropped
        if isinstance(defect.location, RowLocator)
    )
    check(len(dropped) == 5, "5 events in all, not 5 per property")
    check(
        set(named) <= {"status", "shift", "headcount"} and len(named) > 1,
        f"each defect names its own property: {dict(named)}",
    )


def misspelt_property(root: Path, clean: Path) -> None:
    """Section 2: the refusal at load."""
    print("\n2. property: [status, headcuont]")
    rc, stderr, out = corrupt(root, clean, "misspelt", MISSPELT)
    print("    " + stderr.strip().replace("\n", "\n    "))
    check(rc == 1 and not out.exists(), "corrupt exits 1 and writes nothing")
    check("Did you mean 'headcount'?" in stderr, "the closest match is offered")


def written_value(root: Path, clean: Path) -> None:
    """Section 3: a value outside the domain, written and never written."""
    print('\n3. prop__status: "N/A", after a mutate_cells that writes it')
    rc, _, out = corrupt(root, clean, "written", WRITTEN_THEN_SELECTED)
    check(rc == 0, "corrupt exits 0")
    rules = Counter(defect.rule for defect in defects(out))
    check(
        rules["marked"] == rules["lost_marked"] == 1,
        "the one patient marked N/A is the one deleted",
    )
    rc, stderr, _ = corrupt(root, clean, "never_written", NEVER_WRITTEN)
    check(
        rc == 1 and "'N/A' is not a declared value of patient.status" in stderr,
        "alone, the same entry is refused",
    )


def typed_value(root: Path, clean: Path) -> None:
    """Section 4: `history.value` in its property's type, and as text."""
    print('\n4. value: "06" over history')
    rc, _, out = corrupt(root, clean, "typed", TYPED_VALUE)
    check(
        rc == 0 and len(defects(out)) == 1,
        "with property: headcount (BIGINT) it selects the stored text 6",
    )
    rc, _, out = corrupt(root, clean, "text", TEXT_VALUE)
    check(
        rc == 0 and defects(out) == [],
        "with no property the text is compared: no row, no defect",
    )


def main() -> int:
    """Run the four sections over one temporary directory."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = root / "clean"
        build_recipe_emit(clean)
        list_of_properties(root, clean)
        misspelt_property(root, clean)
        written_value(root, clean)
        typed_value(root, clean)
    print("\nSUCCESS: `where` selects, types and refuses values as an export's does")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

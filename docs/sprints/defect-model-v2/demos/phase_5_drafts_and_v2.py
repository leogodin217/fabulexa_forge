#!/usr/bin/env python
"""
Demo: every operation reports drafts, the resolver declares their impact, and
the manifest moves to version 2.

First applies claim 15's two exact `duplicate_rows` copies (admission `a001`; a
`membership__bed__capacity__holders` row) and claim 58's `null_cells` of
`records__bed.prop__capacity__retiring` to the bed world, operation by
operation, and prints each defect's acts and the impact `resolve_impacts`
declares for it: `contract-only`, `C20`, `contract-only`.

Then classifies every golden difference against the phase's start commit
(eb72da7). `run.jsonl` and `base.json` must be byte-identical. Every
`defects.json` difference must be one of:

  - version: `defect_manifest_version` 1 -> 2;
  - sentinel split: `beyond-c1-c12` -> `contract-only` or `none`;
  - C3 or C17 to C20 now declared (C18 on an engine-written column, C19 on a
    phantom included);
  - C9 no longer declared on a deletion (`deleted_row`);
  - C13 on a phantom (`phantom_row`) now declared or no longer declared;
  - C13 no longer declared on a `drop_events` or `shift_sim_time` act on a
    non-genesis `history` row (Decision 4's C13 read set; the
    `event-outage-window` recipe line);
  - C6 no longer declared on a `shift_sim_time` offset whose series C6 passes
    (Decision 4: a check is declared only on a failing subject);
  - `C6` -> `contract-only` on a `tick_collision` (claim 13, Decision 8 R1);
  - `beyond-c1-c12` -> C7 and C18 on a `missing_value` (an any-kind
    reference nulled on its value column alone, § Problem 2);
  - `counts.by_impact` following the impacts (the model re-aggregates it);
  - impact-sequence order: within one (class, rule, locator) group, defects
    whose ordinals, and so `defect_id`s, swapped because impacts now compare
    as sequences in check-number order.

"Follows" is checked by rebuilding each `defects.json` from its own records with
`build_defect_manifest` and comparing; a defect alone in its group keeps its
old `defect_id`. Anything else is unclassified and the demo exits non-zero.

Sprint: defect-model-v2
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_5_drafts_and_v2.py \
        [GOLDEN_ROOT]

GOLDEN_ROOT defaults to tests/corrupters/golden; pass another tree of case
directories to classify a capture made elsewhere.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters._golden_cases import (  # noqa: E402
    BED_WORLD,
    GOLDEN_CASES,
    build_fixture_emits,
)
from corrupters.impact._working import materialise, scope_of  # noqa: E402

from fabulexa_forge.config.models import (  # noqa: E402
    Amount,
    DuplicateRows,
    NullCells,
    Target,
)
from fabulexa_forge.corrupters._shapes import (  # noqa: E402
    row_category_for_table,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts  # noqa: E402
from fabulexa_forge.corrupters.manifest import (  # noqa: E402
    DefectManifest,
    DefectRecord,
    DefectSource,
)
from fabulexa_forge.corrupters.manifest_build import (  # noqa: E402
    build_defect_manifest,
)
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import CorruptOperation
    from fabulexa_forge.corrupters.manifest import RowCategory

_START = "eb72da7"
_OLD_ROOT = "tests/corrupters/golden"
_FILES = frozenset({"run.jsonl", "base.json", "defects.json"})

_OLD_SENTINEL = "beyond-c1-c12"
_SENTINELS = frozenset({"contract-only", "none"})
_NEWLY_DECLARED = frozenset({"C3", "C17", "C18", "C19", "C20"})

_SENTINEL_SPLIT = "sentinel split from beyond-c1-c12"
_NOW_DECLARED = "C3 or C17 to C20 now declared"
_C9_ON_DELETION = "C9 no longer declared on a deletion"
_C13_ON_PHANTOM = "C13 on a phantom"
_C13_OFF_GENESIS = "C13 no longer declared on a non-genesis history act"
_C6_ON_PASSING_SHIFT = "C6 no longer declared on a shift C6 passes"
_COLLIDE_CONTRACT_ONLY = "C6 -> contract-only on a tick collision (claim 13)"
_C7_ON_ANY_KIND_NULL = "C7 on a half-nulled any-kind reference"
_HISTORY_ACT_CLASSES = frozenset({"dropped_event", "shifted_event_time"})
_ID_SWAP = "impact-sequence order: defect_id swap in a group"
_VERSION = "version field"
_UNCHANGED = "defects unchanged"

_Defect = dict[str, Any]

_EXPECTED_IMPACTS: tuple[tuple[str, CorruptOperation, list[str]], ...] = (
    (
        "claim 15: exact copy of admission a001",
        DuplicateRows(
            kind="duplicate_rows",
            target=Target(table="records__admission", where={"record_id": "a001"}),
            amount=Amount(count=1),
        ),
        ["contract-only"],
    ),
    (
        "claim 15: exact copy of a holders row",
        DuplicateRows(
            kind="duplicate_rows",
            target=Target(table="membership__bed__capacity__holders"),
            amount=Amount(count=1),
        ),
        ["C20"],
    ),
    (
        "claim 58: null of bed.prop__capacity__retiring",
        NullCells(
            kind="null_cells",
            target=Target(table="records__bed", columns=["prop__capacity__retiring"]),
            amount=Amount(rate=1.0),
        ),
        ["contract-only"],
    ),
)


# ---------------------------------------------------------------------------
# Drafts and their resolved impacts
# ---------------------------------------------------------------------------


def _show_operation(
    bed_world: Path, label: str, operation: CorruptOperation, expected: list[str]
) -> list[str]:
    """Apply one operation to a fresh bed-world working set, print each draft's
    acts and resolved impact, and return one problem line per mismatch."""
    print(f"  {label}")
    problems: list[str] = []
    with open_emit(bed_world) as emit:
        (branch,) = emit.sidecar.branches()
        state = materialise(emit)
        try:
            applied = CORRUPTER_REGISTRY[operation.kind].apply(
                state,
                operation,
                "demo",
                random.Random("7:0"),
                branch.fork_path,
                emit.sidecar,
            )
            records = resolve_impacts(
                scope_of(emit, state, applied.drafts, applied.before)
            )
        finally:
            state.close()
    if not records:
        problems.append(f"{label}: no defect")
    for draft, record in zip(applied.drafts, records, strict=True):
        for act in draft.acts:
            print(f"    act: {type(act).__name__} on {act.table}")
        print(f"    impact: {list(record.impact)}")
        if list(record.impact) != expected:
            problems.append(f"{label}: declared {list(record.impact)}, not {expected}")
    return problems


def _show_drafts(bed_world: Path) -> list[str]:
    """Every expected operation's drafts and impacts; the mismatches."""
    print("== Drafts and their resolved impacts (bed world)")
    return [
        problem
        for label, operation, expected in _EXPECTED_IMPACTS
        for problem in _show_operation(bed_world, label, operation, expected)
    ]


# ---------------------------------------------------------------------------
# Golden inputs
# ---------------------------------------------------------------------------


def _old_golden_files() -> dict[str, dict[str, bytes]]:
    """Every golden file at the start commit, by case then file name."""
    listing = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", _START, "--", _OLD_ROOT],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    files: dict[str, dict[str, bytes]] = {}
    for path in listing:
        case, name = Path(path).relative_to(_OLD_ROOT).parts
        files.setdefault(case, {})[name] = subprocess.run(
            ["git", "show", f"{_START}:{path}"], check=True, capture_output=True
        ).stdout
    return files


def _new_golden_files(root: Path) -> dict[str, dict[str, bytes]]:
    """Every golden file under `root`, by case then file name."""
    return {
        case_dir.name: {path.name: path.read_bytes() for path in case_dir.iterdir()}
        for case_dir in sorted(root.iterdir())
        if case_dir.is_dir()
    }


def _registry(emit_dir: Path) -> dict[str, RowCategory]:
    """A fixture's table registry, as the engine builds it."""
    with open_emit(emit_dir) as emit:
        return {
            spec.name: row_category_for_table(spec) for spec in emit.sidecar.tables()
        }


# ---------------------------------------------------------------------------
# Defect pairing and impact changes
# ---------------------------------------------------------------------------


def _group_key(defect: Mapping[str, Any]) -> str:
    """The defect's (class, rule, locator) group, as text."""
    return json.dumps(
        [defect["class"], defect["rule"], defect["location"]], sort_keys=True
    )


def _impact_change(
    defect_class: str, old: Sequence[str], new: Sequence[str]
) -> tuple[list[str], list[str]]:
    """The named categories one defect's impact change falls in, and the
    problem lines for any part of it no category names."""
    old_codes = set(old) - {_OLD_SENTINEL}
    new_codes = set(new) - _SENTINELS
    added = new_codes - old_codes
    removed = old_codes - new_codes
    labels: list[str] = []
    problems: list[str] = []
    if list(old) == [_OLD_SENTINEL] and not new_codes:
        labels.append(_SENTINEL_SPLIT)
    if added & _NEWLY_DECLARED:
        labels.append(_NOW_DECLARED)
    if "C9" in removed and defect_class == "deleted_row":
        labels.append(_C9_ON_DELETION)
    if "C13" in added | removed and defect_class == "phantom_row":
        labels.append(_C13_ON_PHANTOM)
    off_genesis = "C13" in removed and defect_class in _HISTORY_ACT_CLASSES
    if off_genesis:
        labels.append(_C13_OFF_GENESIS)
    shifted_c6 = "C6" in removed and defect_class == "shifted_event_time"
    if shifted_c6:
        labels.append(_C6_ON_PASSING_SHIFT)
    collide = defect_class == "tick_collision" and (list(old), list(new)) == (
        ["C6"],
        ["contract-only"],
    )
    if collide:
        labels.append(_COLLIDE_CONTRACT_ONLY)
    any_kind_null = defect_class == "missing_value" and (list(old), list(new)) == (
        [_OLD_SENTINEL],
        ["C7", "C18"],
    )
    if any_kind_null:
        labels.append(_C7_ON_ANY_KIND_NULL)
    explained = (
        _NEWLY_DECLARED
        | ({"C9"} if defect_class == "deleted_row" else set())
        | ({"C13"} if defect_class == "phantom_row" or off_genesis else set())
        | ({"C6"} if shifted_c6 or collide else set())
        | ({"C7"} if any_kind_null else set())
    )
    unexplained = (added | removed) - explained
    if unexplained:
        problems.append(
            f"{defect_class}: {list(old)} -> {list(new)} moves {sorted(unexplained)}"
        )
    return labels, problems


def _pair_group(
    old: list[_Defect], new: list[_Defect], tally: Counter[str]
) -> list[str]:
    """Pair one group's old and new defects, equal impacts first, then in
    order; tally each change and return the unclassified ones."""
    problems: list[str] = []
    old_left = list(old)
    pairs: list[tuple[_Defect, _Defect]] = []
    new_left: list[_Defect] = []
    for defect in new:
        match = next((o for o in old_left if o["impact"] == defect["impact"]), None)
        if match is None:
            new_left.append(defect)
        else:
            old_left.remove(match)
            pairs.append((match, defect))
    pairs.extend(zip(old_left, new_left, strict=True))
    for old_defect, new_defect in pairs:
        labels, change_problems = _impact_change(
            new_defect["class"], old_defect["impact"], new_defect["impact"]
        )
        tally.update(labels)
        problems += change_problems
    if any(o["defect_id"] != n["defect_id"] for o, n in pairs):
        if len(pairs) == 1:
            problems.append(f"lone defect's defect_id moved: {_group_key(new[0])}")
        else:
            tally[_ID_SWAP] += 1
    return problems


def _defect_problems(
    old_bytes: bytes, new_bytes: bytes, tally: Counter[str]
) -> list[str]:
    """Every old defect paired with a new one in its group; the problems."""
    old_groups: dict[str, list[_Defect]] = {}
    new_groups: dict[str, list[_Defect]] = {}
    for content, groups in ((old_bytes, old_groups), (new_bytes, new_groups)):
        for defect in json.loads(content)["defects"]:
            groups.setdefault(_group_key(defect), []).append(defect)
    problems: list[str] = []
    for key in sorted(set(old_groups) | set(new_groups)):
        old = old_groups.get(key, [])
        new = new_groups.get(key, [])
        if len(old) != len(new):
            problems.append(f"group size {len(old)} -> {len(new)}: {key}")
            continue
        problems += _pair_group(old, new, tally)
    return problems


def _envelope_problems(old_bytes: bytes, new_bytes: bytes) -> list[str]:
    """The top-level fields: only the version may move, besides by_impact."""
    old = json.loads(old_bytes)
    new = json.loads(new_bytes)
    problems: list[str] = []
    if (old["defect_manifest_version"], new["defect_manifest_version"]) != (1, 2):
        problems.append("defect_manifest_version is not 1 -> 2")
    for field in ("source", "config_fingerprint", "code_version"):
        if old[field] != new[field]:
            problems.append(f"{field} differs")
    if old["counts"]["by_class"] != new["counts"]["by_class"]:
        problems.append("counts.by_class differs")
    return problems


def _rebuild_problems(
    manifest_bytes: bytes, registry: Mapping[str, RowCategory]
) -> list[str]:
    """Whether `defects.json`'s counts, ids and order are the ones its records
    derive (the model re-aggregates counts on parse)."""
    manifest = DefectManifest.model_validate_json(manifest_bytes)
    rebuilt = build_defect_manifest(
        source=DefectSource.model_validate(manifest.source.model_dump()),
        config_fingerprint=manifest.config_fingerprint,
        code_version=manifest.code_version,
        records=[
            DefectRecord.model_validate(
                defect.model_dump(by_alias=True, exclude={"defect_id"})
            )
            for defect in manifest.defects
        ],
        tables=registry,
    )
    if rebuilt != manifest:
        return ["defects.json ids or order are not the ones its records derive"]
    return []


# ---------------------------------------------------------------------------
# Case classification
# ---------------------------------------------------------------------------


def _classify(
    old: Mapping[str, bytes] | None,
    new: Mapping[str, bytes] | None,
    registry: Mapping[str, RowCategory],
    tally: Counter[str],
) -> list[str]:
    """Tally one case's differences; the ones no category names."""
    if old is None or new is None:
        return ["case exists at only one commit"]
    if set(old) != _FILES or set(new) != _FILES:
        return [f"not a run-level capture: {sorted(old)} -> {sorted(new)}"]
    problems = [
        f"{name} differs"
        for name in ("run.jsonl", "base.json")
        if old[name] != new[name]
    ]
    if old["defects.json"] == new["defects.json"]:
        return problems + ["defects.json unchanged (the version must move)"]
    tally[_VERSION] += 1
    changes: Counter[str] = Counter()
    problems += _envelope_problems(old["defects.json"], new["defects.json"])
    problems += _defect_problems(old["defects.json"], new["defects.json"], changes)
    problems += _rebuild_problems(new["defects.json"], registry)
    if not changes:
        tally[_UNCHANGED] += 1
    tally.update(changes)
    return problems


def _classify_all(golden_root: Path, emits: Mapping[str, Path]) -> int:
    """Classify every case and print the tally; the number unclassified."""
    print(f"\n== Golden diff against {_START}: {golden_root}")
    old_files = _old_golden_files()
    new_files = _new_golden_files(golden_root)
    fixture_of = {case.name: case.fixture for case in GOLDEN_CASES}
    registries = {name: _registry(path) for name, path in emits.items()}
    tally: Counter[str] = Counter()
    unclassified = 0
    for case in sorted(set(old_files) | set(new_files)):
        fixture = fixture_of.get(case)
        problems = _classify(
            old_files.get(case),
            new_files.get(case),
            registries.get(fixture, {}) if fixture else {},
            tally,
        )
        if problems:
            unclassified += 1
            print(f"  UNCLASSIFIED {case}:")
            for problem in problems:
                print(f"    {problem}")
    for category, count in sorted(tally.items()):
        print(f"  {category}: {count}")
    print(f"  unclassified cases: {unclassified}")
    return unclassified


def main() -> int:
    """Show the drafts and their impacts, then classify the golden diff."""
    golden_root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(_OLD_ROOT)
    with tempfile.TemporaryDirectory() as scratch:
        emits = build_fixture_emits(Path(scratch))
        mismatches = _show_drafts(emits[BED_WORLD])
        unclassified = _classify_all(golden_root, emits)
    for mismatch in mismatches:
        print(f"MISMATCH: {mismatch}")
    if mismatches or unclassified:
        print(
            f"FAIL: {len(mismatches)} impact mismatch(es),"
            f" {unclassified} golden case(s) fit no named category"
        )
        return 1
    print("SUCCESS: the drafts resolve as claimed; every golden difference is named")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

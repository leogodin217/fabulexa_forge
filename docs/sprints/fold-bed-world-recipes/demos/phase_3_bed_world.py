#!/usr/bin/env python
"""
Demo: the bed world's extensions (Decision 21) and every output they move.

1. The extended world. Builds the bed world, prints its `validate` report
   (C1-C20, all pass), its 21 `history` rows (headcount's three among them)
   and its 3 team holders (t002 holds s001 twice, `join_index` 0 and 1).
2. The identity harness. Runs every harness case on the phase-2 bed world
   (it must equal the baseline but for a later phase's named cause: phase 4's
   `exclude-kinds-tables` config change, in its manifest's echoed config
   alone) and on the extended one, then `compare`s the
   extended run with the baseline. The cases that differ must be exactly the
   baseline's `expected_differences`, and each differing file is sorted into
   its cause: a CSV that equals its phase-2 self once `prop__headcount` is
   dropped (the new column; only the base recipes over `records__team`, the
   drip of `base-current-state` among them, carry one), or a provenance file
   that equals its phase-2 self once the bed world's base.json SHA-256 is put
   back and the `prop__headcount` entry of its column list is removed, or a
   drip cursor whose fingerprint (a digest over the base.json SHA-256) alone
   moved. Every bed-world case's manifest and readme carry that SHA-256, so
   every bed-world case differs; only the base recipes' data moves.
3. The corrupter goldens. Every regenerated `bed-*` golden is diffed against
   the phase-2 commit and classified by cause: the new column, the three
   `history` rows and the split hold (each carried through `run.jsonl` and
   `base.json`, and named when a defect sits on it), or a draw over a
   population they changed (the case's resolved targets include a changed
   table, and every other difference stays within those targets). A diff
   that fits none fails; so does any moved golden that is not `bed-*`.
4. The fold-text goldens. Since the phase-2 commit exactly the recipe world's
   `row_state_events__team.sql` and `state_at__team.sql` moved under
   `tests/derivations/golden/`; the fold-identity goldens did not.

Exits non-zero on any step that does not hold.

Sprint: fold-bed-world-recipes
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/fold-bed-world-recipes/demos/phase_3_bed_world.py
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEMOS = Path(__file__).resolve().parent
sys.path.insert(0, str(_REPO_ROOT / "tests"))
sys.path.insert(0, str(_DEMOS))

import identity_harness  # noqa: E402
from corrupters._golden_cases import (  # noqa: E402
    GOLDEN_CASES,
    GOLDEN_ROOT,
    GoldenCase,
)
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge._sql import quote_identifier  # noqa: E402
from fabulexa_forge.corrupters.selection import resolve_target_tables  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402
from fabulexa_forge.reader.conformance import validate  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable

_PHASE_2_COMMIT = "1f41378"
"""The phase-2 commit: the bed world before its extensions."""
_FIXTURE_PATH = Path("tests") / "recipes" / "_recipe_fixture.py"
_FOLD_GOLDEN_ROOT = Path("tests") / "derivations" / "golden"
_EXPECTED_FOLD_MOVES = frozenset(
    {
        "tests/derivations/golden/fold_sql/recipe/row_state_events__team.sql",
        "tests/derivations/golden/fold_sql/recipe/state_at__team.sql",
    }
)

_HEADCOUNT = "prop__headcount"
_TEAM_HOLDERS = "membership__team__capacity__holders"
_CHANGED_TABLES = frozenset({"history", "records__team", _TEAM_HOLDERS})
"""The tables the extensions change."""

NEW_COLUMN = "the new column"
HISTORY_ROWS = "the three history rows"
SPLIT_HOLD = "the split hold"
DRAW = "a draw over a population they changed"
CARRIED = "the new column, the three history rows and the split hold, carried"

_LATER_CAUSES: dict[str, tuple[str, str, str]] = {
    "recipe/exclude-kinds-tables": (
        "recipes/exclude-kinds-tables/dimensional-manifest.json",
        '"membership__bed__capacity__holders"',
        '"membership__patient__visits"',
    ),
}
"""The harness cases a later phase moved on the phase-2 bed world, each as
(its one moved file, the string now in it, the string the baseline held).
Phase 4 (control's ruling): `exclude-kinds-tables`' `exclude.tables` names
the bed holders instead of the visits membership, so the manifest's echoed
config moves; swapping the entry back must restore the baseline's hash."""

_CURSOR = ".fabulexa-forge-cursor.json"
_CURSOR_CAUSE = "the drip fingerprint (it hashes the base.json SHA-256)"
"""A drip cursor's one moved field: its fingerprint, a digest over the config,
the format, the package version and the base.json SHA-256, of which only the
last differs between the two runs."""

Table = tuple[list[list[str]], list[list[Any]]]
"""A `run.jsonl` table: its header columns and its rows."""


def _git_show(commit: str, path: str) -> bytes:
    """`path`'s bytes at `commit`."""
    return subprocess.run(
        ["git", "show", f"{commit}:{path}"],
        cwd=_REPO_ROOT,
        capture_output=True,
        check=True,
    ).stdout


def _git_moved(path: Path) -> set[str]:
    """Every file under `path` that differs from the phase-2 commit."""
    out = subprocess.run(
        ["git", "diff", "--name-only", _PHASE_2_COMMIT, "--", str(path)],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return set(out.split())


def phase_2_fixture(scratch: Path) -> ModuleType:
    """The phase-2 commit's bed-world builder, loaded from a scratch copy."""
    copy = scratch / "phase_2_recipe_fixture.py"
    copy.write_bytes(_git_show(_PHASE_2_COMMIT, str(_FIXTURE_PATH)))
    spec = importlib.util.spec_from_file_location("phase_2_recipe_fixture", copy)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# 1. The extended world
# ---------------------------------------------------------------------------


def show_world(scratch: Path) -> list[str]:
    """Print the extended world's validate report, history and team holders;
    the failures."""
    emit_dir = scratch / "world"
    build_recipe_emit(emit_dir)
    with open_emit(emit_dir) as emit:
        report = validate(emit)
        history = emit.query_arrow(
            "SELECT kind, record_id, property, sim_time, value FROM history"
            " ORDER BY kind, record_id, property, sim_time",
            (),
        ).to_pylist()
        holders = emit.query_arrow(
            "SELECT record_id, join_index, member__subject__id, elem__claim,"
            " joined_sim_time, left_sim_time"
            f" FROM {quote_identifier(_TEAM_HOLDERS)} ORDER BY record_id, join_index",
            (),
        ).to_pylist()
    print("1. validate on the extended bed world")
    for result in report.results:
        print(f"   {result.check}: {'PASS' if result.passed else 'FAIL'}")
    print(f"   history: {len(history)} rows")
    for row in history:
        print(
            f"     {row['kind']} {row['record_id']} {row['property']}"
            f" @{row['sim_time']} = {row['value']}"
        )
    print(f"   {_TEAM_HOLDERS}: {len(holders)} rows")
    for row in holders:
        print(
            f"     {row['record_id']} join_index {row['join_index']}"
            f" {row['member__subject__id']} ({row['elem__claim']})"
            f" [{row['joined_sim_time']}, {row['left_sim_time']})"
        )
    failures = [f"{r.check} fails" for r in report.results if not r.passed]
    if len(history) != 21:
        failures.append(f"history has {len(history)} rows, not 21")
    if len(holders) != 3:
        failures.append(f"team holders has {len(holders)} rows, not 3")
    return failures


# ---------------------------------------------------------------------------
# 2. The identity harness
# ---------------------------------------------------------------------------


def run_harness(
    work: Path, build: Callable[[Path], None]
) -> dict[str, identity_harness.Record]:
    """Every harness case on the bed world `build` writes."""
    with mock.patch.object(identity_harness, "build_recipe_emit", build):
        return identity_harness.run_cases(work)


def _sidecar_sha(work: Path) -> str:
    """The SHA-256 of the bed world's base.json under `work`."""
    return hashlib.sha256(
        (work / "emits" / "bed" / "base.json").read_bytes()
    ).hexdigest()


def _without_headcount(value: Any) -> Any:
    """`value` with every JSON object naming `prop__headcount` removed."""
    if isinstance(value, dict):
        return {key: _without_headcount(item) for key, item in value.items()}
    if isinstance(value, list):
        return [
            _without_headcount(item)
            for item in value
            if not (isinstance(item, dict) and item.get("name") == _HEADCOUNT)
        ]
    return value


def _csv_without_headcount(text: str) -> list[dict[str, str]]:
    """A CSV's rows with the `prop__headcount` column dropped."""
    return [
        {key: cell for key, cell in row.items() if key != _HEADCOUNT}
        for row in csv.DictReader(io.StringIO(text))
    ]


def file_cause(path: str, old: str, new: str, old_sha: str, new_sha: str) -> str | None:
    """Why the harness file `path` moved, or None when no cause explains it."""
    if path.endswith(".csv"):
        if _HEADCOUNT in new and _csv_without_headcount(new) == _csv_without_headcount(
            old
        ):
            return NEW_COLUMN
        return None
    restored = new.replace(new_sha, old_sha)
    if restored == old:
        return "the base.json SHA-256"
    if Path(path).name == _CURSOR:
        old_cursor, new_cursor = json.loads(old), json.loads(new)
        old_cursor.pop("fingerprint")
        new_cursor.pop("fingerprint")
        return _CURSOR_CAUSE if old_cursor == new_cursor else None
    if path.endswith(".json"):
        if _without_headcount(json.loads(restored)) == json.loads(old):
            return "the base.json SHA-256 and the column list"
        return None
    kept = [line for line in restored.splitlines() if f"`{_HEADCOUNT}`" not in line]
    if kept == old.splitlines():
        return "the base.json SHA-256 and the column list"
    return None


def _without_files(record: identity_harness.Record) -> identity_harness.Record:
    """A harness record without its file hashes."""
    return {key: value for key, value in record.items() if key != "files"}


def _files(record: identity_harness.Record) -> dict[str, str]:
    """A harness record's file hashes."""
    files: dict[str, str] = record.get("files", {})
    return files


def classify_case(
    name: str,
    old: identity_harness.Record,
    new: identity_harness.Record,
    work: tuple[Path, Path],
) -> tuple[set[str], list[str]]:
    """The causes of one differing harness case's moved files, and the
    failures."""
    old_work, new_work = work
    old_sha, new_sha = _sidecar_sha(old_work), _sidecar_sha(new_work)
    if _without_files(old) != _without_files(new):
        return set(), [f"{name}: its exit, stdout or stderr moved"]
    old_files, new_files = _files(old), _files(new)
    if old_files.keys() != new_files.keys():
        return set(), [f"{name}: its file set moved"]
    causes: set[str] = set()
    failures: list[str] = []
    for path in sorted(p for p in new_files if new_files[p] != old_files[p]):
        old_text = (old_work / path).read_text(encoding="utf-8")
        new_text = (new_work / path).read_text(encoding="utf-8")
        cause = file_cause(path, old_text, new_text, old_sha, new_sha)
        if cause is None:
            failures.append(f"{name}: {path} moved for no named cause")
            continue
        if cause == NEW_COLUMN and Path(path).name != "team.csv":
            failures.append(f"{name}: {path} carries prop__headcount")
        causes.add(cause)
    return causes, failures


def later_phase_failures(
    baseline: dict[str, identity_harness.Record],
    cases: dict[str, identity_harness.Record],
    work: Path,
) -> list[str]:
    """Why the phase-2 bed world's cases fail to reproduce the baseline, once
    each `_LATER_CAUSES` case is shown to move by its named cause alone."""
    differing = identity_harness.differing_cases(baseline, cases)
    failures = [
        f"the phase-2 bed world no longer reproduces the baseline: {name}"
        for name in differing
        if name not in _LATER_CAUSES
    ]
    for name, (path, now, then) in _LATER_CAUSES.items():
        old, new = baseline[name], cases[name]
        moved = sorted(p for p in _files(new) if _files(new)[p] != _files(old).get(p))
        restored = (work / path).read_text(encoding="utf-8").replace(now, then)
        explained = (
            _without_files(old) == _without_files(new)
            and _files(old).keys() == _files(new).keys()
            and moved == [path]
            and hashlib.sha256(restored.encode()).hexdigest() == _files(old)[path]
        )
        print(
            f"   phase-2 world, {name}: {path} moved by a later phase"
            f" ({now} for {then}): {'explained' if explained else 'NOT explained'}"
        )
        if not explained:
            failures.append(f"{name} moved beyond its later-phase cause")
    return failures


def check_harness(scratch: Path) -> list[str]:
    """Step 2: the harness on the phase-2 and the extended bed world."""
    print("\n2. the identity harness")
    baseline = json.loads(identity_harness.BASELINE_PATH.read_text(encoding="utf-8"))
    expected: dict[str, str] = baseline["expected_differences"]
    old_work, new_work = scratch / "harness_phase_2", scratch / "harness_phase_3"
    old_cases = run_harness(old_work, phase_2_fixture(scratch).build_recipe_emit)
    new_cases = run_harness(new_work, build_recipe_emit)
    failures = later_phase_failures(baseline["cases"], old_cases, old_work)
    differing = identity_harness.differing_cases(baseline["cases"], new_cases)
    if set(differing) != set(expected):
        failures.append(
            "compare's differing cases are not the expected ones:"
            f" unexpected {sorted(set(differing) - set(expected))},"
            f" absent {sorted(set(expected) - set(differing))}"
        )
    data_cases: list[str] = []
    for name in differing:
        causes, case_failures = classify_case(
            name, old_cases[name], new_cases[name], (old_work, new_work)
        )
        failures.extend(case_failures)
        if NEW_COLUMN in causes:
            data_cases.append(name)
        print(f"   {name}: {', '.join(sorted(causes))}")
    print(f"   {len(differing)} of {len(new_cases)} cases differ, all expected")
    print(f"   cases whose data moved (the prop__headcount column): {data_cases}")
    base_over_team = sorted(
        name
        for name in new_cases
        if name.startswith("recipe/base/") or name == "drip/base"
    )
    if data_cases != base_over_team:
        failures.append(f"data moved in {data_cases}, not {base_over_team}")
    return failures


# ---------------------------------------------------------------------------
# 3. The corrupter goldens
# ---------------------------------------------------------------------------


def parse_run(text: str) -> dict[str, Table]:
    """`run.jsonl`'s tables by name."""
    tables: dict[str, Table] = {}
    current: list[list[Any]] = []
    for line in text.splitlines():
        item = json.loads(line)
        if isinstance(item, dict):
            current = []
            tables[item["table"]] = (item["columns"], current)
        else:
            current.append(item)
    return tables


def _names(table: Table) -> list[str]:
    """`table`'s column names, in header order."""
    return [column for column, _type in table[0]]


def project_run(tables: dict[str, Table]) -> dict[str, Table]:
    """`tables` without the extensions: `records__team` less `prop__headcount`,
    `history` less headcount's rows, the team holders less t002's holds."""
    projected = dict(tables)
    if "records__team" in tables:
        header, rows = tables["records__team"]
        names = _names(tables["records__team"])
        if _HEADCOUNT in names:
            at = names.index(_HEADCOUNT)
            projected["records__team"] = (
                header[:at] + header[at + 1 :],
                [row[:at] + row[at + 1 :] for row in rows],
            )
    if "history" in tables:
        kind = _names(tables["history"]).index("kind")
        prop = _names(tables["history"]).index("property")
        header, rows = tables["history"]
        projected["history"] = (
            header,
            [r for r in rows if (r[kind], r[prop]) != ("team", "headcount")],
        )
    if _TEAM_HOLDERS in tables:
        record_id = _names(tables[_TEAM_HOLDERS]).index("record_id")
        header, rows = tables[_TEAM_HOLDERS]
        projected[_TEAM_HOLDERS] = (header, [r for r in rows if r[record_id] != "t002"])
    return projected


def fixture_item(defect: dict[str, Any]) -> str | None:
    """The extension a defect sits on, None when it sits on none."""
    location = defect["location"]
    keys = dict(location.get("row", {}).get("keys", []))
    if location.get("column") == _HEADCOUNT:
        return NEW_COLUMN
    if location["table"] == "history" and keys.get("property") == "headcount":
        return HISTORY_ROWS
    if location["table"] == _TEAM_HOLDERS and keys.get("record_id") == "t002":
        return SPLIT_HOLD
    return None


def _split_defects(
    manifest: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """A manifest's frame (less its counts, defects and sidecar hash), its
    defects on no extension, and its defects on one."""
    frame = {k: v for k, v in manifest.items() if k not in {"counts", "defects"}}
    frame["source"] = {
        k: v for k, v in manifest["source"].items() if k != "sidecar_sha256"
    }
    defects = manifest["defects"]
    off = [d for d in defects if fixture_item(d) is None]
    on = [d for d in defects if fixture_item(d) is not None]
    return frame, off, on


def project_sidecar(sidecar: dict[str, Any], tables: frozenset[str]) -> Any:
    """base.json without `prop__headcount` and without the row counts of
    `tables`."""
    projected = _without_headcount(sidecar)
    for table in projected["tables"]:
        if table["name"] in tables:
            table.pop("rows", None)
    return projected


def case_targets(case: GoldenCase, emit_dir: Path) -> set[str]:
    """Every table a case's operations resolve to on the extended world."""
    with open_emit(emit_dir) as emit:
        return {
            table
            for operation in case.config().operations
            for table in resolve_target_tables(operation.target, emit.sidecar)
        }


def classify_golden(
    case: GoldenCase, old: dict[str, str], new: dict[str, str], emit_dir: Path
) -> tuple[str, str | None]:
    """A regenerated golden's cause and its detail, or the failure."""
    old_run, new_run = (
        project_run(parse_run(old["run"])),
        project_run(parse_run(new["run"])),
    )
    moved_tables = {
        t for t in old_run.keys() | new_run.keys() if old_run.get(t) != new_run.get(t)
    }
    old_frame, old_off, old_on = _split_defects(json.loads(old["defects"]))
    new_frame, new_off, new_on = _split_defects(json.loads(new["defects"]))
    if old_frame != new_frame:
        return "", "its manifest frame moved"
    old_sidecar, new_sidecar = json.loads(old["base"]), json.loads(new["base"])
    if not moved_tables and old_off == new_off:
        if project_sidecar(old_sidecar, _CHANGED_TABLES) != project_sidecar(
            new_sidecar, _CHANGED_TABLES
        ):
            return "", "its base.json moved beyond the extensions"
        if old_on == new_on:
            return CARRIED, None
        items = sorted({fixture_item(d) or "" for d in old_on + new_on})
        return " + ".join(items), f"defects {len(old_on)} -> {len(new_on)} on it"
    targets = case_targets(case, emit_dir)
    defect_tables = {
        d["location"]["table"]
        for d in old_off + new_off
        if (d in old_off) != (d in new_off)
    }
    if not targets & _CHANGED_TABLES:
        return "", f"moved over targets {sorted(targets)} the extensions left alone"
    if not (moved_tables | defect_tables) <= targets:
        return "", f"moved outside its targets: {sorted(moved_tables - targets)}"
    rows_free = _CHANGED_TABLES | targets
    if project_sidecar(old_sidecar, rows_free) != project_sidecar(
        new_sidecar, rows_free
    ):
        return "", "its base.json moved beyond the extensions and its targets"
    return DRAW, (
        f"targets {sorted(targets)}; defects {len(old_off) + len(old_on)}"
        f" -> {len(new_off) + len(new_on)}"
    )


def check_goldens(scratch: Path) -> list[str]:
    """Step 3: classify every regenerated bed-* golden against phase 2."""
    print(f"\n3. the corrupter goldens against {_PHASE_2_COMMIT}")
    emit_dir = scratch / "golden_world"
    build_recipe_emit(emit_dir)
    moved = {Path(p).parts[3] for p in _git_moved(GOLDEN_ROOT.relative_to(_REPO_ROOT))}
    bed_cases = [case for case in GOLDEN_CASES if case.name.startswith("bed-")]
    bed_names = {case.name for case in bed_cases}
    failures: list[str] = []
    if moved != bed_names:
        failures.append(f"moved goldens not bed-*: {sorted(moved ^ bed_names)}")
    counts: Counter[str] = Counter()
    for case in bed_cases:
        rel = case.golden_dir.relative_to(_REPO_ROOT)
        files = {"run": "run.jsonl", "base": "base.json", "defects": "defects.json"}
        old = {
            k: _git_show(_PHASE_2_COMMIT, str(rel / f)).decode()
            for k, f in files.items()
        }
        new = {
            k: (case.golden_dir / f).read_text(encoding="utf-8")
            for k, f in files.items()
        }
        cause, detail = classify_golden(case, old, new, emit_dir)
        if not cause:
            failures.append(f"{case.name}: {detail}")
            print(f"   {case.name}: UNCLASSIFIED ({detail})")
            continue
        counts[cause] += 1
        suffix = f" ({detail})" if detail else ""
        print(f"   {case.name}: {cause}{suffix}")
    print(f"   {len(bed_cases)} bed-* goldens; by cause:")
    for cause, count in sorted(counts.items()):
        print(f"     {count:2d}  {cause}")
    return failures


# ---------------------------------------------------------------------------
# 4. The fold-text goldens
# ---------------------------------------------------------------------------


def check_fold_goldens() -> list[str]:
    """Step 4: exactly the two named fold-text goldens moved."""
    print(f"\n4. fold goldens moved since {_PHASE_2_COMMIT}")
    moved = _git_moved(_FOLD_GOLDEN_ROOT)
    for path in sorted(moved):
        print(f"   {path}")
    identity = sorted(p for p in moved if "/fold_identity/" in p)
    print(f"   fold-identity goldens moved: {len(identity)}")
    if moved != _EXPECTED_FOLD_MOVES:
        return [f"fold goldens moved: {sorted(moved)}, not the two named"]
    return []


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        failures += show_world(scratch)
        failures += check_harness(scratch)
        failures += check_goldens(scratch)
    failures += check_fold_goldens()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "\nSUCCESS: the extended bed world passes C1-C20 with 21 history rows and"
        " 3 team holders; only the base recipes over records__team moved data;"
        " every bed-* golden moved for a named cause; two fold-text goldens moved."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""
Demo: defect locators read from the source sidecar, and the golden diff they cause.

First corrupts `membership__bed__capacity__holders` (the bed world) and
`records__engine__decision` (the conformance spanning fixture) end to end with
`corrupt_emit` and prints each defect's locator: before this phase both runs
raised `CorruptError` ("malformed locator table") and wrote no `defects.json`. The
membership locator is keyed `(fork_path, record_id, join_index)`.

Then classifies every golden difference the phase made: its start commit
(57c61af) against its own commit (b8b7a49), both read with `git show`, so later
phases' golden changes do not reach it. Each case must fall in exactly one
named category:

  - identical: every file byte-identical;
  - membership key: `run.jsonl` and `base.json` identical, and every
    `defects.json` difference is a membership key `joined_sim_time` turned
    `join_index` (the new index naming the row the old instant named), the
    `defect_id` derived from it, or the canonical position that follows;
  - apply to run: a former apply-level case now captured at run level, its
    replaced tables equal to the old `tables.jsonl` and its defects equal to the
    old `outcomes.json`'s up to the membership key change.

"Derived" and "follows" are checked by rebuilding each `defects.json` from its own
records with `build_defect_manifest` and comparing; a defect on a non-membership
locator must keep its old `defect_id`. Anything else is unclassified and the demo
exits non-zero.

Sprint: defect-model-v2
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_2_locators.py [GOLDEN_ROOT]

GOLDEN_ROOT defaults to the goldens at the phase's commit (b8b7a49); pass a
tree of case directories to classify a capture made elsewhere instead.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters._golden_cases import (  # noqa: E402
    BED_WORLD,
    CONFORMANCE_SPANNING,
    GOLDEN_CASES,
    build_fixture_emits,
)

from fabulexa_forge._sql import quote_identifier  # noqa: E402
from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters._shapes import (  # noqa: E402
    row_category_for_table,
)
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.corrupters.manifest import (  # noqa: E402
    DefectManifest,
)
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.corrupters.manifest import RowCategory

_START = "57c61af"
_END = "b8b7a49"
_OLD_ROOT = "tests/corrupters/golden"
_OLD_KEY = "joined_sim_time"
_NEW_KEY = "join_index"

_RUN_FILES = frozenset({"run.jsonl", "base.json", "defects.json"})
_APPLY_FILES = frozenset({"tables.jsonl", "outcomes.json"})

_Rows = dict[str, list[dict[str, Any]]]
"""Table name -> rows, each a {column: value} dict."""

_END_TO_END: tuple[tuple[str, str, str], ...] = (
    (BED_WORLD, "membership__bed__capacity__holders", "elem__claim"),
    (CONFORMANCE_SPANNING, "records__engine__decision", "prop__subject"),
)


# ---------------------------------------------------------------------------
# End to end
# ---------------------------------------------------------------------------


def _null_one_cell_config(table: str, column: str) -> CorruptConfig:
    """A one-operation config nulling one cell of `table`.`column`."""
    return CorruptConfig.model_validate(
        {
            "seed": 7,
            "operations": [
                {
                    "kind": "null_cells",
                    "target": {"table": table, "columns": [column]},
                    "amount": {"count": 1},
                }
            ],
        }
    )


def _run_end_to_end(emits: Mapping[str, Path], root: Path) -> None:
    """Corrupt each end-to-end table and print its defects' locators."""
    print("== End to end: corrupt_emit writes defects.json")
    for fixture, table, column in _END_TO_END:
        out_dir = root / table
        with open_emit(emits[fixture]) as emit:
            corrupt_emit(emit, _null_one_cell_config(table, column), out_dir)
        manifest = DefectManifest.model_validate_json(
            (out_dir / "defects.json").read_text(encoding="utf-8")
        )
        for defect in manifest.defects:
            location = defect.location.model_dump(mode="json", by_alias=True)
            print(f"  {table}: {json.dumps(location, sort_keys=True)}")


# ---------------------------------------------------------------------------
# Golden inputs
# ---------------------------------------------------------------------------


def _committed_golden_files(commit: str) -> dict[str, dict[str, bytes]]:
    """Every golden file at `commit`, by case then file name."""
    listing = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", commit, "--", _OLD_ROOT],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    files: dict[str, dict[str, bytes]] = {}
    for path in listing:
        case, name = Path(path).relative_to(_OLD_ROOT).parts
        files.setdefault(case, {})[name] = subprocess.run(
            ["git", "show", f"{commit}:{path}"], check=True, capture_output=True
        ).stdout
    return files


def _tree_golden_files(root: Path) -> dict[str, dict[str, bytes]]:
    """Every golden file under `root`, by case then file name."""
    return {
        case_dir.name: {path.name: path.read_bytes() for path in case_dir.iterdir()}
        for case_dir in sorted(root.iterdir())
        if case_dir.is_dir()
    }


def _table_blocks(content: bytes) -> dict[str, list[str]]:
    """A canonical `*.jsonl` capture split into its tables' lines (header first)."""
    blocks: dict[str, list[str]] = {}
    current: list[str] = []
    for line in content.decode("utf-8").splitlines():
        parsed = json.loads(line)
        if isinstance(parsed, dict):
            current = blocks.setdefault(str(parsed["table"]), [])
        current.append(line)
    return blocks


def _rows_of(content: bytes) -> _Rows:
    """A canonical `*.jsonl` capture as rows by table."""
    rows: _Rows = {}
    for table, lines in _table_blocks(content).items():
        header = json.loads(lines[0])
        names = [name for name, _ in header["columns"]]
        rows[table] = [
            dict(zip(names, json.loads(line), strict=True)) for line in lines[1:]
        ]
    return rows


def _source_rows(emit_dir: Path) -> _Rows:
    """Every membership table of a fixture, as rows."""
    with open_emit(emit_dir) as emit:
        return {
            spec.name: emit.query_arrow(
                f"SELECT * FROM {quote_identifier(spec.name)}", ()
            ).to_pylist()
            for spec in emit.sidecar.tables()
            if spec.category == "membership"
        }


def _registry(emit_dir: Path) -> dict[str, RowCategory]:
    """A fixture's table registry, as the engine builds it."""
    with open_emit(emit_dir) as emit:
        return {
            spec.name: row_category_for_table(spec) for spec in emit.sidecar.tables()
        }


# ---------------------------------------------------------------------------
# Defect pairing
# ---------------------------------------------------------------------------


def _membership_row(defect: Mapping[str, Any]) -> dict[str, Any] | None:
    """The defect's membership RowRef as a dict, or None for any other locator."""
    row = defect["location"].get("row")
    if not isinstance(row, dict) or row["category"] != "membership":
        return None
    return row


def _shape(defect: Mapping[str, Any]) -> str:
    """The defect minus its id, with a membership row's third key blanked, as text."""
    stripped = {key: value for key, value in defect.items() if key != "defect_id"}
    row = _membership_row(defect)
    if row is not None:
        keys = [list(pair) for pair in row["keys"]]
        keys[2] = [_NEW_KEY, "*"]
        location = dict(stripped["location"])
        location["row"] = {**row, "keys": keys}
        stripped["location"] = location
    return json.dumps(stripped, sort_keys=True)


def _join_indexes(
    defect: Mapping[str, Any], table_rows: Sequence[_Rows]
) -> frozenset[str] | None:
    """The `join_index` values an old membership locator's instant names.

    Every row of the locator's table, in the source and in the corrupted output,
    whose `record_id` and `joined_sim_time` the old keys carry. None for any other
    locator, or when the old key is not `joined_sim_time`.
    """
    row = _membership_row(defect)
    if row is None:
        return None
    _, (_, record_id), (name, joined) = row["keys"]
    if name != _OLD_KEY:
        return frozenset()
    table = defect["location"]["table"]
    return frozenset(
        str(candidate[_NEW_KEY])
        for rows in table_rows
        for candidate in rows.get(table, [])
        if str(candidate["record_id"]) == record_id
        and str(candidate[_OLD_KEY]) == joined
    )


def _pair_defects(
    old: Sequence[Mapping[str, Any]],
    new: Sequence[Mapping[str, Any]],
    table_rows: Sequence[_Rows],
) -> list[str]:
    """Pair every new defect with an old one equal up to the membership key.

    Returns:
        One problem line per unpaired defect, old or new.
    """
    pending: dict[str, list[tuple[Mapping[str, Any], frozenset[str] | None]]] = {}
    for defect in old:
        pending.setdefault(_shape(defect), []).append(
            (defect, _join_indexes(defect, table_rows))
        )
    problems: list[str] = []
    for defect in new:
        row = _membership_row(defect)
        candidates = pending.get(_shape(defect), [])
        match = next(
            (
                index
                for index, (_, allowed) in enumerate(candidates)
                if allowed is None or (row is not None and row["keys"][2][1] in allowed)
            ),
            None,
        )
        if match is None:
            problems.append(f"new defect with no old counterpart: {_shape(defect)}")
            continue
        old_defect, allowed = candidates.pop(match)
        if allowed is None and "defect_id" in old_defect:
            if old_defect["defect_id"] != defect["defect_id"]:
                problems.append(f"non-membership defect_id moved: {_shape(defect)}")
    problems.extend(
        f"old defect with no new counterpart: {shape}"
        for shape, left in pending.items()
        for _ in left
    )
    return problems


_REBUILD = """
import json, sys
from pathlib import Path

import fabulexa_forge
from fabulexa_forge.corrupters.manifest import (
    DefectManifest,
    DefectRecord,
    DefectSource,
)
from fabulexa_forge.corrupters.manifest_build import build_defect_manifest

code_file = fabulexa_forge.__file__
assert Path(code_file).is_relative_to(sys.argv[1]), code_file
failing = []
for case, manifest_text, registry in json.load(sys.stdin):
    manifest = DefectManifest.model_validate_json(manifest_text)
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
        failing.append(case)
json.dump(failing, sys.stdout)
"""
"""Rebuilds each job's `defects.json` from its own records with the phase's
`build_defect_manifest` and prints the cases whose ids or order differ."""


def _rebuild_failures(
    jobs: Sequence[tuple[str, bytes, Mapping[str, RowCategory]]], root: Path
) -> list[str]:
    """The cases whose `defects.json` ids or order are not the ones its records
    derive, rebuilt by the code at the phase's commit (later phases changed the
    manifest, so today's code cannot read the phase's captures)."""
    archive = subprocess.run(
        ["git", "archive", _END, "src"], check=True, capture_output=True
    ).stdout
    code_root = root / f"code-{_END}"
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(code_root, filter="data")
    src = code_root / "src"
    completed = subprocess.run(
        [sys.executable, "-c", _REBUILD, str(src)],
        input=json.dumps(
            [
                [case, manifest.decode("utf-8"), dict(registry)]
                for case, manifest, registry in jobs
            ]
        ),
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(src)},
    )
    failing = json.loads(completed.stdout)
    assert isinstance(failing, list)
    return [str(case) for case in failing]


# ---------------------------------------------------------------------------
# Case classification
# ---------------------------------------------------------------------------


def _defects_of(manifest_bytes: bytes) -> list[dict[str, Any]]:
    """A `defects.json`'s defects, as JSON objects."""
    defects = json.loads(manifest_bytes)["defects"]
    assert isinstance(defects, list)
    return defects


def _envelope(manifest_bytes: bytes) -> dict[str, object]:
    """A `defects.json` without its defects."""
    parsed = json.loads(manifest_bytes)
    assert isinstance(parsed, dict)
    return {key: value for key, value in parsed.items() if key != "defects"}


def _membership_key_problems(
    old: Mapping[str, bytes],
    new: Mapping[str, bytes],
    source: _Rows,
) -> list[str]:
    """A run-level case that stayed run level: only membership keys may move."""
    problems = [
        f"{name} differs"
        for name in ("run.jsonl", "base.json")
        if old[name] != new[name]
    ]
    if _envelope(old["defects.json"]) != _envelope(new["defects.json"]):
        problems.append("defects.json envelope differs")
    problems += _pair_defects(
        _defects_of(old["defects.json"]),
        _defects_of(new["defects.json"]),
        (source, _rows_of(new["run.jsonl"])),
    )
    return problems


def _apply_to_run_problems(
    old: Mapping[str, bytes],
    new: Mapping[str, bytes],
    source: _Rows,
) -> list[str]:
    """A former apply-level case: its replaced tables and defects carried over."""
    new_blocks = _table_blocks(new["run.jsonl"])
    problems = [
        f"replaced table {table} differs from the old tables.jsonl"
        for table, lines in _table_blocks(old["tables.jsonl"]).items()
        if new_blocks.get(table) != lines
    ]
    old_defects = [
        defect
        for outcome in json.loads(old["outcomes.json"])
        for defect in outcome["defects"]
    ]
    problems += _pair_defects(
        old_defects,
        _defects_of(new["defects.json"]),
        (source, _rows_of(new["run.jsonl"])),
    )
    return problems


def _classify(
    old: Mapping[str, bytes] | None,
    new: Mapping[str, bytes] | None,
    source: _Rows,
) -> tuple[str, list[str]]:
    """The case's category and, when it fits none, why."""
    if old is None or new is None:
        return "unclassified", ["case exists at only one commit"]
    if set(new) != _RUN_FILES:
        return "unclassified", [f"not a run-level capture: {sorted(new)}"]
    if old == new:
        return "identical", []
    if set(old) == _RUN_FILES:
        return "membership key", _membership_key_problems(old, new, source)
    if set(old) == _APPLY_FILES:
        return "apply to run", _apply_to_run_problems(old, new, source)
    return "unclassified", [f"unknown old capture: {sorted(old)}"]


def _classify_all(
    golden_root: Path | None, emits: Mapping[str, Path], root: Path
) -> int:
    """Classify every case and print the tally; the number unclassified."""
    new_side = _END if golden_root is None else str(golden_root)
    print(f"\n== Golden diff {_START} -> {new_side}")
    old_files = _committed_golden_files(_START)
    new_files = (
        _committed_golden_files(_END)
        if golden_root is None
        else _tree_golden_files(golden_root)
    )
    fixture_of = {case.name: case.fixture for case in GOLDEN_CASES}
    sources = {name: _source_rows(path) for name, path in emits.items()}
    registries = {name: _registry(path) for name, path in emits.items()}
    categories: dict[str, str] = {}
    problems_of: dict[str, list[str]] = {}
    jobs: list[tuple[str, bytes, Mapping[str, RowCategory]]] = []
    for case in sorted(set(old_files) | set(new_files)):
        fixture = fixture_of.get(case)
        new = new_files.get(case)
        categories[case], problems_of[case] = _classify(
            old_files.get(case),
            new,
            sources.get(fixture, {}) if fixture else {},
        )
        if categories[case] in {"membership key", "apply to run"}:
            assert new is not None
            registry = registries.get(fixture, {}) if fixture else {}
            jobs.append((case, new["defects.json"], registry))
    for case in _rebuild_failures(jobs, root):
        problems_of[case].append(
            "defects.json ids or order are not the ones its records derive"
        )
    tally: Counter[str] = Counter()
    unclassified = 0
    for case, problems in problems_of.items():
        category = categories[case]
        if problems:
            unclassified += 1
            print(f"  UNCLASSIFIED {case} ({category}):")
            for problem in problems:
                print(f"    {problem}")
            continue
        tally[category] += 1
    for category, count in sorted(tally.items()):
        print(f"  {category}: {count}")
    print(f"  unclassified: {unclassified}")
    return unclassified


def main() -> int:
    """Run the end-to-end corruptions, then classify the golden diff."""
    golden_root = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        fixtures = root / "fixtures"
        fixtures.mkdir()
        emits = build_fixture_emits(fixtures)
        _run_end_to_end(emits, root)
        unclassified = _classify_all(golden_root, emits, root)
    if unclassified:
        print(f"FAIL: {unclassified} golden case(s) fit no named category")
        return 1
    print("SUCCESS: every golden difference is a named category")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

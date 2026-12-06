#!/usr/bin/env python
"""
Demo: member timelines on identity -- the interval emit, the three modes, claim
34's join order, the `join_index` mutant, the golden move and claim 40.

1. Builds `build_interval_timelines` and prints its member timelines.
2. Runs `overlap`, `gap` and `left_before_join` at `rate: 1.0` and prints, per
   mode, each defect's locator and impact and `validate`'s failing set;
   asserts no rewritten row has `left_sim_time == joined_sim_time` (an
   inverted row compares its rewritten values) and that `overlap` and `gap`
   leave C10 and C20 passing.
3. Runs claim 34's two `build_join_order_pair` emits under `left_before_join`
   and prints C10 alone versus C10 with C20.
4. The mutant: an edited copy of `distort_intervals` with `join_index` put back
   into the element fields, loaded under another name -- on claim 33's emit the
   real module finds the `overlap` pair and the mutant finds none.
5. Classifies the golden diff between the phase's start and end commits, so
   it holds on any later tree: every existing golden byte-identical;
   `ivl-distort-overlap` the only new case, declaring at least one
   `overlapping_interval`.
6. Claim 40's search: no `membership_intervals`, `oncall` or format-13
   collection name under `tests`.

Exits non-zero on any failed check.

Sprint: references-timelines-intervals
Phase: 2

Run from the worktree root:
    uv run python \
        docs/sprints/references-timelines-intervals/demos/phase_2_identity_timelines.py
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pyarrow as pa
import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters._intervals import (  # noqa: E402
    INTERVAL_TABLE,
    JOIN_ORDER_ROW_0,
    SLICE_AT,
    build_interval_timelines,
    build_join_order_pair,
)
from recipes._harness import failing_and_declared  # noqa: E402

from fabulexa_forge._sql import quote_identifier  # noqa: E402
from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.corrupters.operations import distort_intervals  # noqa: E402
from fabulexa_forge.corrupters.state import CorruptState  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from types import ModuleType

START = "99f6a0b"
"""The phase's start commit."""

END = "d6c490e"
"""Phase 2's own commit; the classification's "after" side."""

GOLDEN_PREFIX = "tests/corrupters/golden/"
NEW_CASE = "ivl-distort-overlap"
"""The one golden case this phase adds."""

MODULE_PATH = Path("src/fabulexa_forge/corrupters/operations/distort_intervals.py")

STRUCTURAL_JOIN_INDEX = '    "left_sim_time",\n    "join_index",\n)'
"""`_STRUCTURAL_COLUMNS`' tail; the mutant drops `join_index` from it."""

CLAIM_40_PATTERN = re.compile(
    r"build_membership_intervals|\bmembership_intervals\b|oncall|membership__patient__visits|membership__actor__appointments"
)
"""The retired fixture, the retired `oncall` type and format-13 collection
(`membership__actor__oncall`), and `test_plan.py`'s format-13 collection."""

MODE_CONFIG = """
seed: 3
operations:
  - kind: distort_intervals
    target: {{ category: membership }}
    amount: {{ rate: 1.0 }}
    mode: {mode}
"""

JOIN_ORDER_CONFIG = f"""
seed: 3
operations:
  - kind: distort_intervals
    target: {{ table: {INTERVAL_TABLE} }}
    amount: {{ rate: 1.0 }}
    mode: left_before_join
"""

MODES = ("overlap", "gap", "left_before_join")
JOIN_ORDER_EXPECTED = {20: {"C10", "C20"}, 40: {"C10"}}
"""Claim 34: row 1 joining before row 0's leave (30) declares C20 beside C10;
joining after it, C10 alone."""


class DemoFailure(Exception):
    """A failed check."""


def _git(*args: str) -> str:
    """One git command's stdout."""
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def _interval_table(emit_dir: Path) -> pa.Table:
    """The emit's holder intervals, read through the reader."""
    with open_emit(emit_dir) as emit:
        return emit.query_arrow(f"SELECT * FROM {quote_identifier(INTERVAL_TABLE)}", ())


def _timelines(module: ModuleType, data: pa.Table) -> list[list[int]]:
    """`module.member_timelines` over `data`, as physical row lists."""
    state = CorruptState(tables={})
    try:
        timelines = module.member_timelines(state, data, "trunk")
    finally:
        state.close()
    grouped: dict[int, list[int]] = {}
    for row, timeline in zip(
        timelines.column("row").to_pylist(),
        timelines.column("timeline").to_pylist(),
        strict=True,
    ):
        grouped.setdefault(timeline, []).append(row)
    return [grouped[timeline] for timeline in sorted(grouped)]


def _overlap_pairs(module: ModuleType, data: pa.Table) -> list[tuple[int, int]]:
    """`module`'s `overlap` units over every row of `data`."""
    state = CorruptState(tables={})
    try:
        units = module.interval_units(
            state,
            "overlap",
            module.member_timelines(state, data, "trunk"),
            data,
            pa.array(range(data.num_rows), type=pa.int64()),
            SLICE_AT,
        )
    finally:
        state.close()
    return list(
        zip(
            units.column("mutated").to_pylist(),
            units.column("successor").to_pylist(),
            strict=True,
        )
    )


def _row_text(row: dict[str, object]) -> str:
    """One interval as `owner#join_index member claim [joined, left)`."""
    return (
        f"{row['record_id']}#{row['join_index']} {row['member__worker__id']}"
        f" {row['elem__claim']!r} [{row['joined_sim_time']}, {row['left_sim_time']})"
    )


def _print_timelines(data: pa.Table) -> None:
    """Print the emit's member timelines."""
    rows = data.to_pylist()
    print("member timelines (build_interval_timelines):")
    for ordinal, timeline in enumerate(_timelines(distort_intervals, data)):
        print(f"  {ordinal}: " + " -> ".join(_row_text(rows[row]) for row in timeline))


def _corrupt(source: Path, out: Path, config_text: str) -> list[dict[str, object]]:
    """Run one config over `source` into `out`; return its defects."""
    config = CorruptConfig.model_validate(yaml.safe_load(config_text))
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out)
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    defects: list[dict[str, object]] = manifest["defects"]
    return defects


def _locator_keys(defect: dict[str, object]) -> tuple[str, int]:
    """A defect's (record_id, join_index) from its locator's keys."""
    location = defect["location"]
    assert isinstance(location, dict)
    keys = dict(location["row"]["keys"])
    return str(keys["record_id"]), int(keys["join_index"])


def _check_rewritten(
    mode: str, defects: list[dict[str, object]], data: pa.Table
) -> None:
    """Claim 17: no rewritten row is zero-width; an inverted row compares its
    rewritten values.

    Raises:
        DemoFailure: A rewritten row has `left_sim_time == joined_sim_time`.
    """
    by_keys = {(row["record_id"], row["join_index"]): row for row in data.to_pylist()}
    for defect in defects:
        row = by_keys[_locator_keys(defect)]
        joined, left = row["joined_sim_time"], row["left_sim_time"]
        assert isinstance(joined, int) and isinstance(left, int)
        if mode == "left_before_join" and not joined > left:
            raise DemoFailure(f"{mode}: inverted row not inverted: {_row_text(row)}")
        if mode != "left_before_join" and not left > joined:
            raise DemoFailure(f"{mode}: zero-width or inverted: {_row_text(row)}")


def _run_modes(source: Path, scratch: Path) -> None:
    """Run each mode at rate 1.0 and check claims 17 and 56.

    Raises:
        DemoFailure: A claim 17 or 56 check fails, or a mode draws nothing.
    """
    for mode in MODES:
        out = scratch / f"out-{mode}"
        defects = _corrupt(source, out, MODE_CONFIG.format(mode=mode))
        failing, declared = failing_and_declared(out)
        print(f"mode {mode}: {len(defects)} defect(s)")
        for defect in defects:
            record_id, join_index = _locator_keys(defect)
            location = defect["location"]
            assert isinstance(location, dict)
            print(
                f"  {defect['class']} {location['kind']} {record_id}#{join_index}"
                f" impact={defect['impact']}"
            )
        print(f"  validate failing: {sorted(failing)}; declared: {sorted(declared)}")
        if not defects:
            raise DemoFailure(f"{mode}: no defect at rate 1.0")
        _check_rewritten(mode, defects, _interval_table(out))
        if mode != "left_before_join" and failing & {"C10", "C20"}:
            raise DemoFailure(f"claim 56: {mode} fails {sorted(failing)}")


def _run_join_order(scratch: Path) -> None:
    """Claim 34: C20 beside C10 exactly when row 0's join rises past row 1's.

    Raises:
        DemoFailure: A failing or declared set differs from the expectation.
    """
    print(f"claim 34 (row 0 = {JOIN_ORDER_ROW_0}, row 1 open):")
    for row_1_joined, expected in JOIN_ORDER_EXPECTED.items():
        source = scratch / f"pair-{row_1_joined}"
        out = scratch / f"pair-{row_1_joined}-out"
        build_join_order_pair(source, row_1_joined)
        _corrupt(source, out, JOIN_ORDER_CONFIG)
        failing, declared = failing_and_declared(out)
        print(
            f"  row 1 joins at {row_1_joined}: failing {sorted(failing)},"
            f" declared {sorted(declared)}"
        )
        if failing != expected or declared != expected:
            raise DemoFailure(f"claim 34: expected {sorted(expected)}")


def _load_mutant(scratch: Path) -> ModuleType:
    """An edited copy of `distort_intervals` with `join_index` among the
    element fields, loaded as `distort_intervals_mutant`.

    Raises:
        DemoFailure: The structural-column tuple is not where the edit expects.
    """
    text = MODULE_PATH.read_text(encoding="utf-8")
    if text.count(STRUCTURAL_JOIN_INDEX) != 1:
        raise DemoFailure("mutant: _STRUCTURAL_COLUMNS' join_index not found")
    mutant_path = scratch / "distort_intervals_mutant.py"
    mutant_path.write_text(
        text.replace(STRUCTURAL_JOIN_INDEX, '    "left_sim_time",\n)'),
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location(
        "distort_intervals_mutant", mutant_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_mutant(data: pa.Table, scratch: Path) -> None:
    """Claim 33's mutant: `join_index` as an element field splits the pair.

    Raises:
        DemoFailure: The real module misses claim 33's pair, or the mutant
            still finds an `overlap` pair.
    """
    rows = data.to_pylist()
    owners = [str(row["record_id"]) for row in rows]
    real = _overlap_pairs(distort_intervals, data)
    mutant = _overlap_pairs(_load_mutant(scratch), data)
    print("mutant (join_index an element field) on claim 33's emit (c001):")
    print(f"  real overlap pairs: {[(owners[a], owners[b]) for a, b in real]}")
    print(f"  mutant overlap pairs: {[(owners[a], owners[b]) for a, b in mutant]}")
    if not any(owners[a] == "c001" for a, _ in real):
        raise DemoFailure("claim 33: the real module finds no c001 overlap pair")
    if mutant:
        raise DemoFailure("mutant survived: it still finds an overlap pair")


def _classify_goldens() -> int:
    """Every existing golden byte-identical from the phase's start to its end;
    the new case's three files the only addition, declaring an `overlapping_interval`.

    Returns:
        The new case's `overlapping_interval` defect count.

    Raises:
        DemoFailure: An unclassified golden difference.
    """
    added: set[str] = set()
    diff = _git("diff", "--name-status", START, END, "--", GOLDEN_PREFIX)
    for line in diff.splitlines():
        status, path = line.split("\t", 1)
        if status != "A":
            raise DemoFailure(f"existing golden differs ({status}): {path}")
        added.add(path)
    expected = {
        f"{GOLDEN_PREFIX}{NEW_CASE}/{name}"
        for name in ("base.json", "defects.json", "run.jsonl")
    }
    if added != expected:
        raise DemoFailure(f"golden additions {sorted(added ^ expected)} unclassified")
    start_cases, end_cases = (
        {
            path.removeprefix(GOLDEN_PREFIX).split("/")[0]
            for path in _git(
                "ls-tree", "-r", "--name-only", commit, GOLDEN_PREFIX
            ).split()
        }
        for commit in (START, END)
    )
    new_cases = end_cases - start_cases
    if new_cases != {NEW_CASE}:
        raise DemoFailure(f"new cases {sorted(new_cases)}, not only {NEW_CASE}")
    manifest = json.loads(_git("show", f"{END}:{GOLDEN_PREFIX}{NEW_CASE}/defects.json"))
    overlaps = sum(
        defect["class"] == "overlapping_interval" for defect in manifest["defects"]
    )
    if overlaps < 1:
        raise DemoFailure(f"{NEW_CASE} declares no overlapping_interval")
    print(
        f"goldens: {len(start_cases)} existing cases byte-identical {START}..{END};"
        f" {NEW_CASE} new with {overlaps} overlapping_interval defect(s)"
    )
    return overlaps


def _claim_40_hits() -> list[str]:
    """Every `path:line` under `tests` naming a retired fixture, type or
    format-13 collection."""
    hits: list[str] = []
    for path in sorted(Path("tests").rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        hits.extend(
            f"{path}:{number}"
            for number, line in enumerate(text.splitlines(), start=1)
            if CLAIM_40_PATTERN.search(line)
        )
    return hits


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        source = scratch / "intervals"
        build_interval_timelines(source)
        data = _interval_table(source)
        _print_timelines(data)
        for check in (
            lambda: _run_modes(source, scratch),
            lambda: _run_join_order(scratch),
            lambda: _run_mutant(data, scratch),
            _classify_goldens,
        ):
            try:
                check()
            except DemoFailure as failure:
                print(f"FAIL: {failure}")
                failures.append(str(failure))
    hits = _claim_40_hits()
    print(f"claim 40: {len(hits)} line(s) under tests name a retired name")
    for hit in hits:
        print(f"  {hit}")
    if hits:
        failures.append("claim 40: retired names under tests")
    if failures:
        print(f"FAIL: {len(failures)} check(s) failed")
        return 1
    print(
        "SUCCESS: timelines on identity; claims 17, 33, 34, 56, 40; goldens classified"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

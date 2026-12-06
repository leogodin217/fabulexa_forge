#!/usr/bin/env python
"""
Demo: `history_series` without its post-slice row -- the golden move classified.

Asserts `git diff <start> <end> -- src` is empty (the phase changes no source),
then classifies every golden difference between the phase's start and end
commits, so the classification holds on any later tree:

(a) only `hs-*` cases differ;
(b) each `hs-*` `base.json` differs only in `history`'s `rows` (one fewer);
(c) each `hs-*` `defects.json` differs in `source.sidecar_sha256`;
(d) each `hs-*` `run.jsonl` lacks the Alice-future row and nothing else;
(e) any further difference (a defect, its impact or id, a `counts` entry,
    another `run.jsonl` row) only in a case whose config has an operation
    targeting `history` or `records__actor` (directly, or through the
    `history` / `records` category); in such a case `base.json` and
    `run.jsonl` may also be unchanged, when the operation already removed
    the Alice-future row from its output.

Prints the count per category and exits non-zero on anything unclassified.
Then runs the shift-past-`slice_at` config on a fresh `history_series` emit and
prints its declared impact beside `validate`'s failing set.

Sprint: references-timelines-intervals
Phase: 1

Run from the worktree root:
    uv run python \
        docs/sprints/references-timelines-intervals/demos/phase_1_history_series.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters._golden_cases import GOLDEN_CASES  # noqa: E402
from reader._fixtures_build import build_history_series  # noqa: E402
from recipes._harness import IMPACT_SENTINELS, failing_and_declared  # noqa: E402

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Mapping

START = "c9840d1"
"""The phase's start commit."""

END = "99f6a0b"
"""Phase 1's own commit; the classification's "after" side."""

GOLDEN_PREFIX = "tests/corrupters/golden/"
ALICE_FUTURE = '["trunk", "actor", "a001", "name", 150, "Alice-future"]'
"""The removed fixture row, as `run.jsonl` encodes it."""

SERIES_TABLES = frozenset({"history", "records__actor"})
"""The tables whose draws or C6/C11/C13 reads include a001's `name` series."""

SERIES_CATEGORIES = frozenset({"history", "records"})
"""The target categories that pool one of `SERIES_TABLES`."""

SHIFT_PAST_SLICE_AT = """
seed: 10
operations:
  - kind: shift_sim_time
    name: shift_anchor_past_slice_at
    target:
      table: history
      where: { property: name, sim_time: "90" }
    amount: { count: 1 }
    shift:
      kind: offset
      distribution: { shape: uniform, low: 20, high: 20 }
"""
"""a001's `name` anchor (90) moved to 110, past slice_at=100."""


class DemoFailure(Exception):
    """A golden difference no category explains, or a source change."""


def _git(*args: str) -> str:
    """One git command's stdout."""
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def _text_at(commit: str, path: str) -> str:
    """`path`'s content at `commit`."""
    return _git("show", f"{commit}:{path}")


def _targets_series(operations: tuple[Mapping[str, object], ...]) -> bool:
    """Whether any operation targets `history` or `records__actor`."""
    for operation in operations:
        target = operation["target"]
        assert isinstance(target, dict)
        if target.get("table") in SERIES_TABLES:
            return True
        if target.get("category") in SERIES_CATEGORIES:
            return True
    return False


def _history_rows(sidecar: dict[str, object]) -> int:
    """The sidecar's `history` row count."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == "history":
            return int(table["rows"])
    raise DemoFailure("sidecar has no history table")


def _with_history_rows(sidecar: dict[str, object], rows: int) -> dict[str, object]:
    """`sidecar` with its `history` row count replaced by `rows`."""
    copy: dict[str, object] = json.loads(json.dumps(sidecar))
    tables = copy["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == "history":
            table["rows"] = rows
    return copy


def _classify_base(old: str, new: str) -> str:
    """(b) when only `history.rows` dropped by one, else (e)."""
    old_sidecar, new_sidecar = json.loads(old), json.loads(new)
    new_rows = _history_rows(new_sidecar)
    if (
        _history_rows(old_sidecar) - new_rows == 1
        and _with_history_rows(old_sidecar, new_rows) == new_sidecar
    ):
        return "b"
    return "e"


def _classify_defects(old: str, new: str) -> str:
    """(c) when only `source.sidecar_sha256` changed, else (e).

    Raises:
        DemoFailure: The sidecar digest did not change.
    """
    old_manifest, new_manifest = json.loads(old), json.loads(new)
    old_source, new_source = old_manifest["source"], new_manifest["source"]
    if old_source["sidecar_sha256"] == new_source["sidecar_sha256"]:
        raise DemoFailure("defects.json changed but its sidecar_sha256 did not")
    old_source["sidecar_sha256"] = new_source["sidecar_sha256"]
    return "c" if old_manifest == new_manifest else "e"


def _classify_run(old: str, new: str) -> str:
    """(d) when `new` is `old` minus the Alice-future row, else (e)."""
    old_lines = old.splitlines()
    if ALICE_FUTURE in old_lines:
        old_lines.remove(ALICE_FUTURE)
        if old_lines == new.splitlines():
            return "d"
    return "e"


_CLASSIFIERS = {
    "base.json": _classify_base,
    "defects.json": _classify_defects,
    "run.jsonl": _classify_run,
}


def _classify_goldens() -> Counter[str]:
    """Classify every golden difference between the phase's start and end.

    Raises:
        DemoFailure: A difference no category explains.
    """
    new = _git(
        "diff", "--name-only", "--diff-filter=A", START, END, "--", GOLDEN_PREFIX
    )
    if new.strip():
        raise DemoFailure(f"new golden files: {new.split()}")
    changed = _git("diff", "--name-only", START, END, "--", GOLDEN_PREFIX).split()
    cases = {case.name: case for case in GOLDEN_CASES}
    counts: Counter[str] = Counter()
    by_case: dict[str, set[str]] = {}
    for path in changed:
        case_name, file_name = path.removeprefix(GOLDEN_PREFIX).split("/")
        if not case_name.startswith("hs-"):
            raise DemoFailure(f"(a) a non-hs golden differs: {path}")
        by_case.setdefault(case_name, set()).add(file_name)
        category = _CLASSIFIERS[file_name](_text_at(START, path), _text_at(END, path))
        if category == "e" and not _targets_series(cases[case_name].operations):
            raise DemoFailure(f"(e) without a series-targeting operation: {path}")
        counts[category] += 1
    for case in GOLDEN_CASES:
        if not case.name.startswith("hs-"):
            continue
        files = by_case.get(case.name, set())
        if "defects.json" not in files:
            raise DemoFailure(f"(c) {case.name}: defects.json unchanged")
        unchanged = set(_CLASSIFIERS) - files
        if unchanged and not _targets_series(case.operations):
            raise DemoFailure(f"(e) {case.name}: {sorted(unchanged)} unchanged")
        counts["e: unchanged, the operation already removed the row"] += len(unchanged)
    counts["a"] = len(by_case)
    return counts


def _shift_past_slice_at() -> tuple[set[str], set[str]]:
    """Run the shift-past-slice_at config; return (failing, declared)."""
    config = CorruptConfig.model_validate(yaml.safe_load(SHIFT_PAST_SLICE_AT))
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source"
        source.mkdir()
        build_history_series(source)
        out = Path(tmp) / "out"
        with open_emit(source) as emit:
            corrupt_emit(emit, config, out)
        return failing_and_declared(out)


def main() -> int:
    try:
        source_diff = _git("diff", START, END, "--", "src")
        if source_diff:
            raise DemoFailure("git diff against the phase start touches src")
        print(f"src unchanged from {START} to {END}")
        counts = _classify_goldens()
        print("golden differences by category:")
        for category, count in sorted(counts.items()):
            print(f"  ({category}) {count}")
        failing, declared = _shift_past_slice_at()
        print("shift past slice_at:")
        print(f"  declared impact: {sorted(declared)}")
        print(f"  validate failing: {sorted(failing)}")
        if "C6" not in failing or failing != declared - IMPACT_SENTINELS:
            raise DemoFailure("the shift did not trip exactly its declared C6")
    except DemoFailure as failure:
        print(f"FAIL: {failure}")
        return 1
    print("SUCCESS: every golden difference classified; the shift trips C6")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

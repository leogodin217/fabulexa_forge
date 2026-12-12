#!/usr/bin/env python
"""
Demo: clean identity — every mode's clean output matches its committed golden.

1. For each input (the spanning fixture and its rejoin variant) runs every
   clean-identity case of `tests/integration/test_clean_identity.py` and prints,
   per case, its exit code, notice count and whether it matches the golden.
2. Prints the published-world kit's baseline summary from disk (worlds,
   configs, peaks, THP) and whether the two captures' records are identical.
   No real emit is re-exported.

Sprint: defects-visible-1
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/defects-visible-1/demos/phase_2_clean_identity.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from integration.test_clean_identity import (  # noqa: E402
    GOLDEN_DIR,
    INPUTS,
    clean_identity_record,
    write_input,
)

KIT = Path.home() / ".claude/handoffs/s5-design/clean-identity"
"""The out-of-repo published-world kit (machine-local)."""


def show_input(name: str, work: Path) -> bool:
    """Run every case of the input; print each against its golden. Whether all
    match."""
    golden = json.loads((GOLDEN_DIR / f"{name}.json").read_text(encoding="utf-8"))
    records = clean_identity_record(write_input(name, work), work)
    print(f"\n== {name} ({len(records)} cases) ==")
    all_match = bool(records.keys() == golden.keys())
    for case, record in sorted(records.items()):
        matches = bool(record == golden.get(case))
        all_match = all_match and matches
        notices = record["notices"]
        assert isinstance(notices, list)
        print(
            f"  {case:28} exit={record['exit']} notices={len(notices):3}"
            f" golden={'match' if matches else 'DIFFERS'}"
        )
    return all_match


def baseline_records(directory: Path) -> dict[str, str]:
    """Each baseline record file's name -> its text."""
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(directory.glob("*.json"))
    }


def show_kit() -> None:
    """Print the kit's two captures: their per-run lines and whether every
    record is identical."""
    print("\n== published-world kit baseline ==")
    first, second = KIT / "baseline", KIT / "baseline-2"
    if not second.is_dir():
        print(f"  no second capture at {second} (machine-local; see COMMANDS.md)")
        return
    for log in (KIT / "logs/capture-baseline.txt", KIT / "logs/capture-baseline-2.txt"):
        print(f"  -- {log.name}")
        for line in log.read_text(encoding="utf-8").splitlines():
            print(f"  {line}")
    records, records_2 = baseline_records(first), baseline_records(second)
    worlds = sorted({json.loads(text)["world"] for text in records.values()})
    print(f"  worlds with published configs: {len(worlds)} ({', '.join(worlds)})")
    print(f"  records: {len(records)} in baseline, {len(records_2)} in baseline-2")
    print(f"  two captures identical: {records == records_2}")


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        results = [show_input(name, Path(scratch) / name) for name in INPUTS]
    show_kit()
    if not all(results):
        print("FAILURE: a clean-identity case differs from its golden")
        return 1
    print("\nSUCCESS: every clean-identity case of both inputs matches its golden")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""
Demo: the cleanup's visible results.

1. `ColumnDecl.derived`'s docstring counts the derivation kinds `DerivedSpec` has.
2. `stream --out` naming a regular file is refused before the stream's head opens,
   and the file is unchanged.

Exits non-zero on any step that does not hold.

Sprint: author-cli-findings
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/author-cli-findings/demos/phase_4_cleanup.py
"""

from __future__ import annotations

import inspect
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from fabulexa_forge.config.models import ColumnDecl, DerivedSpec

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.spanning import write_spanning  # noqa: E402

FORGE = Path(sys.executable).parent / "fabulexa-forge"

COUNT_WORDS = {"five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

STREAM_CONFIG = """
content: state-changes
streams:
  - name: couriers
    kind: courier
    properties: [name]
"""


def check(label: str, holds: bool) -> None:
    """Print one step's result; exit 1 when it does not hold."""
    print(f"  {'ok  ' if holds else 'FAIL'} {label}")
    if not holds:
        raise SystemExit(1)


def documented_kind_count() -> int:
    """The count `ColumnDecl.derived`'s docstring states."""
    stated = re.search(
        r"one of the (\w+) derivation kinds", inspect.getsource(ColumnDecl)
    )
    assert stated is not None, "the docstring states no count"
    return COUNT_WORDS[stated[1]]


def show_derivation_kinds() -> None:
    """Compare the documented count with the fields."""
    kinds = list(DerivedSpec.model_fields)
    print(f"1. derivation kinds: {', '.join(kinds)}")
    documented = documented_kind_count()
    check(f"documented {documented}, declared {len(kinds)}", documented == len(kinds))


def show_blocked_stream_target(work: Path) -> None:
    """Stream to an `--out` that is a regular file."""
    print("2. stream --out onto a regular file")
    emit_dir = work / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)
    config = work / "stream.yaml"
    config.write_text(STREAM_CONFIG, encoding="utf-8")
    out = work / "notes"
    out.write_text("mine", encoding="utf-8")
    argv = [FORGE, "stream", emit_dir, config, "--fmt", "jsonl", "--sink", "file"]
    result = subprocess.run(
        [*map(str, argv), "--fast", "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    print(f"  {result.stderr.strip()}")
    check(
        "exit 1, naming the path", result.returncode == 1 and str(out) in result.stderr
    )
    check("the file is unchanged", out.read_text(encoding="utf-8") == "mine")


def main() -> int:
    """Run every step."""
    show_derivation_kinds()
    with tempfile.TemporaryDirectory() as tmp:
        show_blocked_stream_target(Path(tmp))
    print("SUCCESS: the docstring matches the model, and a blocked target is refused")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

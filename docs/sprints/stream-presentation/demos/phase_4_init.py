#!/usr/bin/env python
"""
Demo: `init --mode streaming` per Decisions 17-19 and the Debezium skeleton.

Over the recipe world and the spanning fixture: runs `init --mode streaming`
through the CLI and prints each proposal; streams each unedited in JSONL
(exit 0); shows `--fmt debezium` refusing the unedited proposal with the
`source` keys named; shows the commented `debezium:` skeleton, uncommented
but empty, refused at load naming `connector`; fills its five keys and
streams Debezium (exit 0).

Sprint: stream-presentation
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/stream-presentation/demos/phase_4_init.py
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main  # noqa: E402

#: The `source` keys the skeleton leaves empty, with the demo's fill values.
SOURCE_FILL = {
    "connector": "postgresql",
    "name": "demo",
    "db": "shop",
    "schema": "public",
    "version": '"1.0"',
}
SKELETON_HEAD = "# debezium:"
SKELETON_LENGTH = 7


def _run(argv: list[str]) -> tuple[int, str, str]:
    """Run the CLI, capturing stdout and stderr."""
    out_bytes, err = io.BytesIO(), io.StringIO()
    out = io.TextIOWrapper(out_bytes, encoding="utf-8")
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = main(argv)
    out.flush()
    return rc, out_bytes.getvalue().decode("utf-8"), err.getvalue()


def _stream(emit_dir: Path, config: Path, fmt: str) -> tuple[int, str, str]:
    """`stream` one config to stdout in one format."""
    return _run(
        ["stream", str(emit_dir), str(config), "--fmt", fmt, "--sink", "stdout"]
    )


def _uncomment_skeleton(proposal: str) -> list[str]:
    """The proposal with the `debezium:` skeleton's seven lines uncommented."""
    lines = proposal.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(SKELETON_HEAD))
    for i in range(start, start + SKELETON_LENGTH):
        lines[i] = lines[i][2:]
    return lines


def _fill_skeleton(lines: list[str]) -> list[str]:
    """Uncommented skeleton lines with each empty `source` key given a value."""
    filled = []
    for line in lines:
        key = line.strip().rstrip(":")
        if line.startswith("    ") and line.endswith(":") and key in SOURCE_FILL:
            line = f"{line} {SOURCE_FILL[key]}"
        filled.append(line)
    return filled


def _check(label: str, ok: bool) -> bool:
    """Print one PASS / FAIL line."""
    print(f"  {'PASS' if ok else 'FAIL'}: {label}")
    return ok


def _demo_world(title: str, build: Callable[[Path], None], tmp: Path) -> bool:
    """Run the whole sequence over one world."""
    print(f"\n=== {title} ===")
    emit_dir, proposal_path = tmp / "emit", tmp / "stream.yaml"
    build(emit_dir)

    rc, _, err = _run(
        ["init", str(emit_dir), str(proposal_path), "--mode", "streaming"]
    )
    proposal = proposal_path.read_text()
    print(proposal)
    ok = _check("init --mode streaming exits 0", rc == 0)

    rc, out, err = _stream(emit_dir, proposal_path, "jsonl")
    ok &= _check(
        f"unedited proposal streams JSONL (exit {rc}, {len(out.splitlines())} events)",
        rc == 0,
    )

    rc, _, err = _stream(emit_dir, proposal_path, "debezium")
    print(f"  --fmt debezium on the unedited proposal (exit {rc}): {err.strip()}")
    ok &= _check(
        "unedited --fmt debezium refused naming `source` and its five keys",
        rc != 0 and "source" in err and all(key in err for key in SOURCE_FILL),
    )

    uncommented = _uncomment_skeleton(proposal)
    empty_path = tmp / "stream_empty_skeleton.yaml"
    empty_path.write_text("\n".join(uncommented) + "\n")
    rc, _, err = _stream(emit_dir, empty_path, "debezium")
    print(f"  uncommented, empty skeleton (exit {rc}): {err.strip()}")
    ok &= _check(
        "uncommented empty skeleton refused at load naming `connector`",
        rc != 0 and "connector" in err,
    )

    filled_path = tmp / "stream_filled_skeleton.yaml"
    filled_path.write_text("\n".join(_fill_skeleton(uncommented)) + "\n")
    rc, out, err = _stream(emit_dir, filled_path, "debezium")
    ok &= _check(
        f"filled skeleton streams Debezium (exit {rc}, {len(out.splitlines())} events)",
        rc == 0,
    )
    if rc != 0:
        print(err)
    return ok


def _build_spanning(dest: Path) -> None:
    """Write the conformant spanning fixture into a fresh `dest`."""
    dest.mkdir()
    write_spanning(dest, None)


def main_demo() -> int:
    """Run the sequence over the recipe world and the spanning fixture."""
    worlds: list[tuple[str, Callable[[Path], None]]] = [
        ("recipe world", build_recipe_emit),
        ("spanning fixture", _build_spanning),
    ]
    ok = True
    for title, build in worlds:
        with tempfile.TemporaryDirectory() as tmp_name:
            ok &= _demo_world(title, build, Path(tmp_name))
    if not ok:
        print("\nFAILURE: a check above failed")
        return 1
    print("\nSUCCESS: both proposals stream unedited in JSONL; the Debezium skeleton")
    print("refuses until filled, then streams")
    return 0


if __name__ == "__main__":
    raise SystemExit(main_demo())

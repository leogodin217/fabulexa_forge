#!/usr/bin/env python
"""
Demo: an unedited `init --mode source` proposal ships no reference into a kind
it comments out — the closure check, and its stripped-`ignore` mutant.

Writes the spanning fixture to a temp dir (or reads `--emit DIR`, read-only),
runs `fabulexa-forge init <emit> <yaml> --mode source` and `export ... --fmt
duckdb` through the CLI, then checks closure: for each active state table of the
proposal (kind `T`, unrenamed), every `prop__<p>` of `T` whose every target kind
has no active table must have no output column `<p>` (nor `<p>_kind`); for each
`versions` row whose `item_type` is `T`, `changes` must carry no such key. The
same proposal with every `ignore:` line removed is exported and checked too; it
must show at least one violation. Reads only the export, `base.json` (through
`open_emit`) and the proposal YAML. Every subprocess runs under `timeout 300`.

Exit 0 only when the proposal has 0 violations and the mutant >= 1.

Sprint: authoring-surface
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/authoring-surface/demos/phase_1_ignore_closure.py
    uv run python docs/sprints/authoring-surface/demos/phase_1_ignore_closure.py \
        --emit ~/.cache/forge-control/emits/5f64ab82/nhs/bundle
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.reader.emit import open_emit  # noqa: E402
from fabulexa_forge.reader.records_columns import (  # noqa: E402
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
)

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

FORGE = Path(sys.executable).parent / "fabulexa-forge"
SUBPROCESS_LIMIT_S = "300"
EVENTS_NAME = "versions"


def run_forge(*args: str) -> None:
    """Run one fabulexa-forge CLI command under `timeout 300`; raise on failure."""
    done = subprocess.run(
        ["timeout", SUBPROCESS_LIMIT_S, str(FORGE), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        print(done.stdout, done.stderr, sep="\n")
        raise SystemExit(f"fabulexa-forge {args[0]} failed (rc {done.returncode})")


def active_kinds(proposal: dict[str, object]) -> tuple[set[str], set[str]]:
    """The proposal's active unrenamed state-table kinds and `versions` kinds."""
    source = proposal["source"]
    assert isinstance(source, dict)
    tables = {
        decl["kind"]
        for decl in source.get("tables", ())
        if "kind" in decl and decl["name"] == decl["kind"]
    }
    events = source.get("events")
    sources = (
        {src["kind"] for src in events["sources"] if "kind" in src}
        if events is not None
        else set()
    )
    return tables, sources


def unshipped_properties(sidecar: Sidecar, kind: str, shipped: set[str]) -> list[str]:
    """Bare names of `kind`'s reference properties whose every target is unshipped."""
    props = []
    for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}"):
        if not col.name.startswith(PROP_PREFIX):
            continue
        if col.references is not None:
            targets: tuple[str, ...] = (col.references,)
        elif col.references_kinds:
            targets = col.references_kinds
        else:
            continue
        if shipped.isdisjoint(targets):
            props.append(col.name[len(PROP_PREFIX) :])
    return props


def closure_violations(emit_dir: Path, proposal_path: Path, export: Path) -> list[str]:
    """Every output column or `changes` key referencing an unshipped kind."""
    proposal = yaml.safe_load(proposal_path.read_text())
    tables, sources = active_kinds(proposal)
    violations = []
    with (
        open_emit(emit_dir) as emit,
        duckdb.connect(str(export), read_only=True) as con,
    ):
        for kind in sorted(tables):
            props = unshipped_properties(emit.sidecar, kind, tables)
            out_cols = {
                row[0]
                for row in con.execute(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_name = ?",
                    [kind],
                ).fetchall()
            }
            for prop in props:
                for name in (prop, f"{prop}_kind"):
                    if name in out_cols:
                        violations.append(f"table {kind}: column {name}")
            if kind not in sources:
                continue
            keys: set[str] = set()
            for (changes,) in con.execute(
                f"SELECT changes FROM {EVENTS_NAME} WHERE item_type = ?", [kind]
            ).fetchall():
                keys.update(json.loads(changes))
            for prop in props:
                for name in (prop, f"{prop}_kind"):
                    if name in keys:
                        violations.append(f"{EVENTS_NAME} {kind}: changes key {name}")
    return violations


def export_and_check(emit_dir: Path, proposal_path: Path, out: Path) -> list[str]:
    """Export one proposal through the CLI and return its closure violations."""
    run_forge("export", str(emit_dir), str(proposal_path), str(out), "--fmt", "duckdb")
    return closure_violations(emit_dir, proposal_path, out)


def report(label: str, violations: list[str]) -> None:
    """Print one direction's violation count and each violation."""
    print(f"{label}: {len(violations)} violation(s)")
    for line in violations:
        print(f"  {line}")


def run(emit_dir: Path, work: Path) -> int:
    """Init, export, check the proposal and its stripped-`ignore` mutant."""
    proposal_path = work / "proposal.yaml"
    run_forge("init", str(emit_dir), str(proposal_path), "--mode", "source")
    text = proposal_path.read_text()
    ignore_lines = [ln for ln in text.splitlines() if ln.strip().startswith("ignore:")]
    print("proposal ignore: lines:")
    for line in ignore_lines:
        print(f"  {line.strip()}")

    proposal = export_and_check(emit_dir, proposal_path, work / "proposal.duckdb")
    report("proposal", proposal)

    mutant_path = work / "mutant.yaml"
    mutant_path.write_text(
        "".join(
            ln
            for ln in text.splitlines(keepends=True)
            if not ln.strip().startswith("ignore:")
        )
    )
    mutant = export_and_check(emit_dir, mutant_path, work / "mutant.duckdb")
    report("mutant (ignore stripped)", mutant)

    print(f"violations proposal {len(proposal)} / mutant {len(mutant)}")
    if proposal or not mutant:
        print("FAIL: the proposal must have 0 violations and the mutant >= 1")
        return 1
    print("SUCCESS: the unedited proposal ships no edge into an unshipped kind")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--emit", type=Path, help="a real emit dir (read-only)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        if args.emit is None:
            emit_dir = work / "spanning"
            emit_dir.mkdir()
            write_spanning(emit_dir, None)
            print("emit: the spanning fixture")
        else:
            emit_dir = args.emit.expanduser()
            print(f"emit: {emit_dir}")
        return run(emit_dir, work)


if __name__ == "__main__":
    raise SystemExit(main())

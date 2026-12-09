#!/usr/bin/env python
"""
Demo: the committed merge-gate matrix holds every claim of section 6.

Reads `<report>/matrix.tsv` (written by `tools/merge_gate.py`) and
`<report>/domain-reading.md`, and asserts:

  (a) the worlds are the examples root's worlds (`merge_gate.worlds`); on the
      committed report, the seven named worlds;
  (b) each world carries every matrix row, in order (validate, dimensional,
      source, base, stream, `corrupt` when the world commits `corrupt.yaml`,
      corrupt-every-op, corrupted-source), each mode row `curated` when the
      world commits its config, else `init` (`bare` for base);
  (c) every exit is 0 and every row is marked clean;
  (d) every peak, the run's and the gates', is under the 4 GiB bound, with a
      THP cell;
  (e) every export row carries all five gates and every counted gate (not
      `info:`) is PASS, or `PASS(none-declared)` (scd2 and refs off the
      dimensional row, which declare nothing they check);
  (f) every config a world's `labels.yaml` lists under `unlabeled:` has label
      PASS, and no other row was label-checked; on the committed report,
      security-logs' source and stream are among them;
  (g) every export and stream row has a profile page on disk;
  (h) `domain-reading.md` has an entry per profile, a heading
      `## <world> / <row>` (any level from 2 down), and a heading naming what
      remains for a human;
  (i) every `corrupt-every-op` row states its coverage, well formed:
      `coverage: <injected>/<operations> injected (<targeted> targeted)`
      with injected <= targeted <= operations (a real world need not inject
      from every operation).

Then prints the table. Exit 0 only when every claim holds.

Sprint: merge-gate
Phase: 3

Run from the worktree root (the arguments default to the committed report and
`docs/examples`):
  uv run python docs/sprints/merge-gate/demos/phase_3_matrix_committed.py \\
      [REPORT_DIR [EXAMPLES_DIR]]
"""

from __future__ import annotations

import csv
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[4]
TOOL = ROOT / "tools" / "merge_gate.py"
DEFAULT_REPORT = ROOT / "docs" / "qa" / "merge-gate"
DEFAULT_EXAMPLES = ROOT / "docs" / "examples"

#: The worlds of the committed run.
NAMED_WORLDS = {
    "nhs",
    "retail",
    "ride-sharing",
    "ride-sharing-marketplace",
    "saas-billing",
    "security-logs",
    "parent-child",
}
#: The unlabeled tier the committed run must show label-free.
SECURITY_LOGS_UNLABELED = {"source", "stream"}
THP_SETTINGS = {"always", "madvise", "never"}

_READING_HEADING = re.compile(r"^#{2,}\s+`?(\S+) / (\S+?)`?\s*$", re.MULTILINE)
_HUMAN_HEADING = re.compile(r"^#{2,}\s+.*for a human", re.MULTILINE | re.IGNORECASE)
_COVERAGE = re.compile(r"coverage: (\d+)/(\d+) injected \((\d+) targeted\)")

#: The columns printed, in order.
SHOWN = ("world", "row", "config_kind", "exit", "peak_GiB", "gates_peak_GiB", "THP")


def load_runner() -> ModuleType:
    """`tools/merge_gate.py` as a module (tools/ is not a package)."""
    spec = importlib.util.spec_from_file_location("merge_gate", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["merge_gate"] = module
    spec.loader.exec_module(module)
    return module


def read_matrix(report: Path) -> list[dict[str, str]]:
    """`matrix.tsv`'s rows, keyed by its header."""
    with (report / "matrix.tsv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def expected_rows(mg: ModuleType, world_dir: Path) -> list[tuple[str, str]]:
    """The world's (row, config kind) pairs in matrix order."""
    fallback = {row: "init" if row in mg.INIT_MODES else "bare" for row in mg.MODE_ROWS}
    modes = [
        (row, "curated" if (world_dir / f"{row}.yaml").is_file() else fallback[row])
        for row in mg.MODE_ROWS
    ]
    source_kind = dict(modes)["source"]
    corrupt = [("corrupt", "curated")] if (world_dir / "corrupt.yaml").is_file() else []
    return [
        ("validate", "none"),
        *modes,
        *corrupt,
        ("corrupt-every-op", "generated"),
        ("corrupted-source", source_kind),
    ]


def gate_cells(row: dict[str, str]) -> dict[str, str]:
    """The row's `gate=cell` pairs."""
    if row["gates"] == "-":
        return {}
    return dict(cell.split("=", 1) for cell in row["gates"].split())


def peak_problems(mg: ModuleType, row: dict[str, str]) -> list[str]:
    """Peaks not under the bound (an unmeasured or missing peak included), and a
    THP cell that is not a kernel setting."""
    found: list[str] = []
    peaks = [("run", row["peak_GiB"])]
    if row["row"] in mg.EXPORT_ROWS:
        peaks.append(("gates", row["gates_peak_GiB"]))
    for name, cell in peaks:
        try:
            value = float(cell)
        except ValueError:
            found.append(f"{name} peak {cell!r} is not a figure")
            continue
        if not value < mg.PEAK_BOUND_GIB:
            found.append(f"{name} peak {value} GiB not under {mg.PEAK_BOUND_GIB}")
    if row["THP"] not in THP_SETTINGS:
        found.append(f"THP cell {row['THP']!r}")
    return found


def gate_problems(mg: ModuleType, row: dict[str, str]) -> list[str]:
    """A missing gate on an export row, or a counted gate that is not PASS."""
    cells = gate_cells(row)
    found = [
        f"gate {gate} missing"
        for gate in mg.GATE_NAMES
        if row["row"] in mg.EXPORT_ROWS and gate not in cells
    ]
    found += [
        f"gate {gate}={cell}"
        for gate, cell in cells.items()
        if not cell.startswith("info:") and cell not in ("PASS", mg.NOTHING_DECLARED)
    ]
    return found


def row_problems(
    mg: ModuleType, row: dict[str, str], unlabeled: list[str], report: Path
) -> list[str]:
    """Everything wrong with one matrix row."""
    found = [] if row["exit"] == "0" else [f"exit {row['exit']}"]
    if row["clean"] != "yes":
        found.append("not marked clean")
    found += peak_problems(mg, row)
    found += gate_problems(mg, row)
    want_label = "PASS" if f"{row['row']}.yaml" in unlabeled else "-"
    if row["label"] != want_label:
        found.append(f"label {row['label']!r}, expected {want_label!r}")
    if row["row"] in mg.EXPORT_ROWS or row["row"] == "stream":
        if row["profile"] == "-" or not (report / row["profile"]).is_file():
            found.append(f"no profile page ({row['profile']})")
    if row["row"] == "corrupt-every-op":
        coverage = _COVERAGE.search(row["notes"])
        counts = [int(n) for n in coverage.groups()] if coverage else []
        # counts: injected, operations, targeted.
        if not counts or not counts[0] <= counts[2] <= counts[1]:
            found.append(f"no well-formed coverage ({row['notes']})")
    return found


def reading_problems(text: str, profiled: set[tuple[str, str]]) -> list[str]:
    """Profiles without a domain-reading entry, and a missing for-a-human
    heading."""
    entries = set(_READING_HEADING.findall(text))
    found = [
        f"no domain-reading entry for {world} / {row}"
        for world, row in sorted(profiled - entries)
    ]
    if not _HUMAN_HEADING.search(text):
        found.append("no heading naming what remains for a human")
    return found


def matrix_problems(
    mg: ModuleType, rows: list[dict[str, str]], report: Path, examples: Path
) -> list[str]:
    """Every failed claim of the report, one line each."""
    found: list[str] = []
    seen = list(dict.fromkeys(r["world"] for r in rows))
    if seen != mg.worlds(examples):
        found.append(f"worlds {seen} are not {mg.worlds(examples)}")
    if examples == DEFAULT_EXAMPLES and set(seen) != NAMED_WORLDS:
        found.append(f"worlds {sorted(seen)} are not the seven named worlds")
    for world in seen:
        mine = [r for r in rows if r["world"] == world]
        planned = expected_rows(mg, examples / world)
        got = [(r["row"], r["config_kind"]) for r in mine]
        if got != planned:
            found.append(f"{world}: rows {got} are not {planned}")
        unlabeled = mg.unlabeled_rows(examples / world / "labels.yaml")
        if examples == DEFAULT_EXAMPLES and world == "security-logs":
            if {Path(u).stem for u in unlabeled} != SECURITY_LOGS_UNLABELED:
                found.append(f"security-logs unlabeled {unlabeled}")
        for row in mine:
            found += [
                f"{world}/{row['row']}: {problem}"
                for problem in row_problems(mg, row, unlabeled, report)
            ]
    profiled = {(r["world"], r["row"]) for r in rows if r["profile"] != "-"}
    reading = report / "domain-reading.md"
    if reading.is_file():
        found += reading_problems(reading.read_text(encoding="utf-8"), profiled)
    else:
        found.append(f"no {reading}")
    return found


def print_table(rows: list[dict[str, str]]) -> None:
    """The matrix's main columns, then each row's gates and label."""
    widths = {c: max(len(c), *(len(r[c]) for r in rows)) for c in SHOWN}
    print("  ".join(c.ljust(widths[c]) for c in SHOWN) + "  gates / label")
    for r in rows:
        cells = "  ".join(r[c].ljust(widths[c]) for c in SHOWN)
        print(f"{cells}  {r['gates']} / {r['label']}")


def main(argv: list[str]) -> int:
    report = Path(argv[0]).resolve() if argv else DEFAULT_REPORT
    examples = Path(argv[1]).resolve() if len(argv) > 1 else DEFAULT_EXAMPLES
    mg = load_runner()
    rows = read_matrix(report)
    print_table(rows)
    problems = matrix_problems(mg, rows, report, examples)
    if problems:
        print(f"\nFAIL: {len(problems)} claim(s) do not hold:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    worlds = len({r["world"] for r in rows})
    print(
        f"\nSUCCESS: {len(rows)} rows over {worlds} world(s): every row present,"
        f" exit 0, under {mg.PEAK_BOUND_GIB} GiB with a THP cell, every counted"
        " gate PASS, every declared-unlabeled row label-free, a profile and a"
        " domain-reading entry per export and stream, every-op coverage stated."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

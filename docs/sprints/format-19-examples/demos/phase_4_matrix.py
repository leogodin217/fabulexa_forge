#!/usr/bin/env python
"""
Demo: the committed merge-gate matrix covers the seven worlds clean, and the
shipping and saas evidence page records the format's new surfaces.

  (a) `docs/qa/merge-gate/matrix.tsv` names exactly the seven example worlds,
      each with its rows: validate, dimensional, source, base, stream,
      corrupt (where the world ships a curated `corrupt.yaml`),
      corrupt-every-op and corrupted-source.
  (b) Every row exits 0 and is clean; every run and gate peak is under
      4 GiB; every row carries a THP cell.
  (c) Every counted gate cell is PASS (`info:` cells are recorded, not
      counted); security-logs' label cells on its source and stream rows
      are PASS.
  (d) Every export and stream row names a profile, and the profile page is
      committed beside the matrix.
  (e) `domain-reading.md` is the 4a284c048 page (it names that emit and no
      5f64ab82) and has an entry (`## <world> / <row>`) per profile.
  (f) `evidence/shipping-saas.md` records a gated type with a populated
      `prop__capacity__open` history, two `shared__` columns on the queue, a
      `rate_per` origin, and every peak in its copied table under 4 GiB.

Needs no emit. Exit 0 only when every claim holds. Prints the matrix summary.

Sprint: format-19-examples
Phase: 4

Run from the worktree root:
  uv run python docs/sprints/format-19-examples/demos/phase_4_matrix.py
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "docs" / "examples"
MERGE_GATE = ROOT / "docs" / "qa" / "merge-gate"
MATRIX_TSV = MERGE_GATE / "matrix.tsv"
DOMAIN_READING = MERGE_GATE / "domain-reading.md"
EVIDENCE = (
    ROOT / "docs" / "sprints" / "format-19-examples" / "evidence" / "shipping-saas.md"
)

#: The seven example worlds the matrix covers.
WORLDS = frozenset(
    {
        "nhs",
        "parent-child",
        "retail",
        "ride-sharing",
        "ride-sharing-marketplace",
        "saas-billing",
        "security-logs",
    }
)

#: The rows every world carries; `corrupt` joins them where curated.
BASE_ROWS = frozenset(
    {
        "validate",
        "dimensional",
        "source",
        "base",
        "stream",
        "corrupt-every-op",
        "corrupted-source",
    }
)

#: The rows that write a dataset or a stream, and so a profile.
PROFILED_ROWS = frozenset(
    {"dimensional", "source", "base", "stream", "corrupted-source"}
)

#: The peak bound every run and gate step stays under.
PEAK_BOUND_GIB = 4.0

#: security-logs' rows that carry a label cell.
LABELLED_ROWS = ("source", "stream")


def require(condition: bool, message: str) -> None:
    """Fail the demo with `message` unless `condition` holds."""
    if not condition:
        raise SystemExit(f"FAIL: {message}")


def read_matrix() -> list[dict[str, str]]:
    """The matrix rows, keyed by the TSV header."""
    with MATRIX_TSV.open(newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def check_rows(rows: list[dict[str, str]]) -> None:
    """(a) The seven worlds, each with its expected rows."""
    worlds = {row["world"] for row in rows}
    require(worlds == WORLDS, f"matrix worlds {sorted(worlds)} != {sorted(WORLDS)}")
    for world in sorted(WORLDS):
        expected = set(BASE_ROWS)
        if (EXAMPLES / world / "corrupt.yaml").exists():
            expected.add("corrupt")
        got = [row["row"] for row in rows if row["world"] == world]
        require(
            len(got) == len(set(got)) and set(got) == expected,
            f"{world}: rows {sorted(got)} != {sorted(expected)}",
        )


def check_peak(cell: str, where: str) -> float | None:
    """A peak cell is `-` or a number under the bound; returns the number."""
    if cell == "-":
        return None
    peak = float(cell)
    require(peak < PEAK_BOUND_GIB, f"{where}: peak {peak} GiB >= {PEAK_BOUND_GIB}")
    return peak


def check_clean(rows: list[dict[str, str]]) -> None:
    """(b) Exit 0, clean, peaks under the bound, a THP cell."""
    for row in rows:
        where = f"{row['world']}/{row['row']}"
        require(row["exit"] == "0", f"{where}: exit {row['exit']}")
        require(row["clean"] == "yes", f"{where}: not clean ({row['causes']})")
        require(row["THP"] not in ("", "-"), f"{where}: no THP cell")
        require(check_peak(row["peak_GiB"], where) is not None, f"{where}: no peak")
        check_peak(row["gates_peak_GiB"], f"{where} gates")


def check_gates(rows: list[dict[str, str]]) -> None:
    """(c) Every counted gate PASS; security-logs' label cells PASS."""
    for row in rows:
        if row["gates"] == "-":
            continue
        for cell in row["gates"].split():
            name, _, value = cell.partition("=")
            if value.startswith("info:"):
                continue
            require(
                value.startswith("PASS"),
                f"{row['world']}/{row['row']}: gate {name}={value}",
            )
    for row in rows:
        if row["world"] == "security-logs" and row["row"] in LABELLED_ROWS:
            require(
                row["label"] == "PASS",
                f"security-logs/{row['row']}: label {row['label']}",
            )


def check_profiles(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """(d) A committed profile per export and stream row; returns those rows."""
    profiled = [row for row in rows if row["row"] in PROFILED_ROWS]
    for row in profiled:
        where = f"{row['world']}/{row['row']}"
        require(row["profile"] != "-", f"{where}: no profile")
        require((MERGE_GATE / row["profile"]).is_file(), f"{where}: no page")
    return profiled


def check_domain_reading(profiled: list[dict[str, str]]) -> None:
    """(e) A `## <world> / <row>` domain-reading entry per profile, on the
    page written for the 4a284c048 run (it names that emit, never 5f64ab82)."""
    text = DOMAIN_READING.read_text()
    require("4a284c048" in text, "domain-reading.md does not name 4a284c048")
    require("5f64ab82" not in text, "domain-reading.md still names 5f64ab82")
    headings = set(re.findall(r"^## (\S+ / \S+)$", text, re.MULTILINE))
    missing = sorted(
        f"{row['world']} / {row['row']}"
        for row in profiled
        if f"{row['world']} / {row['row']}" not in headings
    )
    require(not missing, f"domain-reading.md has no entry for {missing}")


def check_evidence() -> None:
    """(f) The D7 page's gated type, shared columns, origin and peaks."""
    text = EVIDENCE.read_text()
    history = re.search(r"`prop__capacity__open` history rows: ([\d,]+)", text)
    require(history is not None, "evidence names no prop__capacity__open history")
    require(
        int(history.group(1).replace(",", "")) > 0,
        "prop__capacity__open history is empty",
    )
    require("gated: yes" in text, "evidence names no gated type")
    shared = set(re.findall(r"`prop__shared__\w+`", text))
    require(len(shared) == 2, f"evidence names shared columns {sorted(shared)}")
    require(
        re.search(r"`rate_per:\w+`", text) is not None,
        "evidence names no rate_per origin",
    )
    header: list[str] | None = None
    peaks = 0
    for line in text.splitlines():
        if not line.startswith("| "):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if "peak GiB" in cells:
            header = cells
            continue
        if header is None or cells[0] not in ("shipping", "saas"):
            continue
        row = dict(zip(header, cells, strict=True))
        where = f"evidence {row['world']}/{row['row']}"
        require(row["THP"] not in ("", "-"), f"{where}: no THP cell")
        require(check_peak(row["peak GiB"], where) is not None, f"{where}: no peak")
        check_peak(row["gates peak GiB"], f"{where} gates")
        peaks += 1
    require(peaks > 0, "evidence copies no report table")


def main() -> int:
    rows = read_matrix()
    check_rows(rows)
    check_clean(rows)
    check_gates(rows)
    profiled = check_profiles(rows)
    check_domain_reading(profiled)
    check_evidence()

    print(f"matrix: {len(rows)} rows, {len(WORLDS)} worlds, every row clean")
    for world in sorted(WORLDS):
        world_rows = [row for row in rows if row["world"] == world]
        top = max(world_rows, key=lambda row: float(row["peak_GiB"]))
        print(
            f"  {world}: {len(world_rows)} rows, highest peak "
            f"{top['peak_GiB']} GiB ({top['row']}, THP {top['THP']})"
        )
    print(
        "SUCCESS: the seven worlds pass the merge gate clean under 4 GiB with "
        "a profile and a domain reading each; the shipping and saas evidence "
        "records the gated type, the shared queue columns and the rate_per "
        "origin"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

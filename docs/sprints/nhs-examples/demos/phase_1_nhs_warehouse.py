#!/usr/bin/env python
"""
Demo: the nhs warehouse for base format 15.

  (a) On a synthetic builder emit (`write_edges_emit`, built with `write_emit`),
      prints `init`'s commented `correlation` candidate for `follows`, a
      tracked reference from the fact type `visit` to `visit` itself: the
      `init.py` branch that sprint 2's review found uncovered.
  (b) Loads docs/examples/nhs/dimensional.yaml with `load_export_config` and
      prints its output tables beside complex_queries' 31 vendored nhs names,
      each marked kept, renamed or dropped. A name the config outputs must be
      `kept` in the header's mapping table; one it does not output must be
      `renamed` or `dropped` there.
  (c) Every `dim_*`, `fact_*` or `bridge_*` token in README-overlay.md is a
      declared table or `dim_date`, and every `table.column` token on one of
      them is one of its columns.
  (d) No declared table is named after the base layer's kind vocabulary or
      starts with `engine__`.

Needs no bundle. Exit 0 only when every claim holds.

Sprint: nhs-examples
Phase: 1

Run from the worktree root:
    timeout 300 uv run python docs/sprints/nhs-examples/demos/phase_1_nhs_warehouse.py
"""

from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from exporters.dimensional.test_init import propose, write_edges_emit  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.date_dimension import (  # noqa: E402
    DATE_DIMENSION_COLUMNS,
    DATE_DIMENSION_TABLE_NAME,
)

NHS = REPO / "docs" / "examples" / "nhs"

#: complex_queries' vendored nhs warehouse (format 12): its 31 table names.
KNOWN_NAMES = (
    "dim_appointment_book",
    "dim_consultant",
    "dim_date",
    "dim_diagnostic_test",
    "dim_medication",
    "dim_patient",
    "dim_procedure",
    "dim_theatre",
    "dim_ward",
    "fact_admitted_care",
    "fact_booking",
    "fact_cancer_pathway",
    "fact_consultant_allocation",
    "fact_consultant_caseload",
    "fact_diagnostic_test",
    "fact_diagnostics",
    "fact_emergency_care",
    "fact_fft",
    "fact_fft_response",
    "fact_hai_status",
    "fact_medication_administration",
    "fact_outpatient",
    "fact_pathway_state",
    "fact_patient_intake",
    "fact_patient_status",
    "fact_post_discharge",
    "fact_procedure",
    "fact_surgical_pathway",
    "fact_theatre_session",
    "fact_waiting_list_deterioration",
    "fact_ward_stay",
)

#: The base layer's kind vocabulary no nhs table may be named after.
KIND_VOCABULARY = ("actor", "entity", "journey_instance", "tick_decision", "id")

#: A mapping-table row of the config header: `# | <name> | <verdict> | ...`.
_MAPPING_ROW = re.compile(
    r"^#\s*\|\s*([a-z_][a-z0-9_]*)\s*\|\s*(kept|renamed|dropped)\s*\|"
)

_TABLE_TOKEN = re.compile(r"\b(?:dim|fact|bridge)_[a-z0-9_]+")
_COLUMN_TOKEN = re.compile(r"\b([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)\b")


def check_init_candidate() -> list[str]:
    """Part (a): `init` proposes `follows` as a commented correlation."""
    with tempfile.TemporaryDirectory() as tmp:
        write_edges_emit(Path(tmp))
        text = propose(Path(tmp))
    expected = "{name: follows_id, correlation: prop__follows}"
    lines = [line.strip() for line in text.splitlines() if expected in line]
    print("(a) init's candidate for visit.follows (a tracked reference to a fact):")
    for line in lines:
        print(f"    {line}")
    if len(lines) != 1 or not lines[0].startswith("# "):
        return [f"expected one commented candidate {expected!r}, got {lines}"]
    return []


def _header_verdicts(path: Path) -> dict[str, str]:
    """Name -> verdict from the config's leading comment block."""
    verdicts: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            break
        match = _MAPPING_ROW.match(line)
        if match:
            verdicts[match.group(1)] = match.group(2)
    return verdicts


def declared_columns(config: ExportConfig) -> dict[str, list[str]]:
    """Output table -> its columns: the declared tables, then `dim_date`."""
    assert config.dimensional is not None
    tables = {t.name: [c.name for c in t.columns] for t in config.dimensional.tables}
    if config.date_dimension is not None:
        tables[DATE_DIMENSION_TABLE_NAME] = [n for n, _ in DATE_DIMENSION_COLUMNS]
    return tables


def check_names(tables: dict[str, list[str]]) -> list[str]:
    """Part (b): the 31 known names against the outputs and the header."""
    print(f"(b) nhs dimensional outputs ({len(tables)}): {', '.join(tables)}")
    verdicts = _header_verdicts(NHS / "dimensional.yaml")
    failures: list[str] = []
    print(f"    {'complex_queries name':32} {'in config':10} header")
    for name in KNOWN_NAMES:
        present = name in tables
        said = verdicts.get(name, "-")
        print(f"    {name:32} {'kept' if present else 'absent':10} {said}")
        if present and said != "kept":
            failures.append(f"{name} is output but the header marks it {said!r}")
        if not present and said not in ("renamed", "dropped"):
            failures.append(
                f"{name} is not output and the header names no rename or drop"
            )
    counts = {
        v: sum(1 for n in KNOWN_NAMES if verdicts.get(n) == v)
        for v in ("kept", "renamed", "dropped")
    }
    print(f"    verdicts: {counts}")
    new = [n for n in tables if n not in KNOWN_NAMES]
    print(f"    new names ({len(new)}): {', '.join(new)}")
    return failures


def check_overlay(tables: dict[str, list[str]]) -> list[str]:
    """Part (c): every table and table.column token in the overlay is declared."""
    text = (NHS / "README-overlay.md").read_text(encoding="utf-8")
    table_tokens = sorted(set(_TABLE_TOKEN.findall(text)))
    column_tokens = sorted(
        {(t, c) for t, c in _COLUMN_TOKEN.findall(text) if t in tables}
    )
    print(
        f"(c) overlay names {len(table_tokens)} tables and"
        f" {len(column_tokens)} table.column tokens on declared tables"
    )
    failures = [
        f"overlay names undeclared table {t}" for t in table_tokens if t not in tables
    ]
    failures += [
        f"overlay names {t}.{c}, not a column of {t}"
        for t, c in column_tokens
        if c not in tables[t]
    ]
    return failures


def check_vocabulary(tables: dict[str, list[str]]) -> list[str]:
    """Part (d): no table named after kind vocabulary or an engine kind."""
    failures: list[str] = []
    for name in tables:
        padded = f"_{name}_"
        hits = [w for w in KIND_VOCABULARY if f"_{w}_" in padded]
        if hits or "engine__" in name:
            failures.append(
                f"{name} is named after kind vocabulary {hits or ['engine__']}"
            )
    print(
        f"(d) {len(tables)} table names checked against {KIND_VOCABULARY} and engine__"
    )
    return failures


def main() -> int:
    tables = declared_columns(load_export_config(NHS / "dimensional.yaml"))
    failures = (
        check_init_candidate()
        + check_names(tables)
        + check_overlay(tables)
        + check_vocabulary(tables)
    )
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: init proposes the tracked fact reference as a correlation"
        " candidate; every complex_queries name is kept or mapped in the header;"
        " the overlay names only declared tables and columns; no table carries"
        " kind vocabulary"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

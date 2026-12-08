#!/usr/bin/env python
"""
Demo: the saas-billing warehouse keeps complex_queries' names, and the
parent-child base hides no empty kind.

  (a) Loads docs/examples/saas-billing/dimensional.yaml through
      `load_export_config` and prints its output tables (declared tables, the
      generated calendar, the supplements) beside complex_queries' twelve
      known warehouse names and `custom_tier`, each marked kept / renamed /
      dropped. A known name is kept when the config still outputs it; one the
      config no longer outputs must be named in the config header's mapping
      table as renamed or dropped, and a kept one must not be marked otherwise
      there. Any disagreement fails the demo.
  (b) Checks custom_tier.csv's header row equals the `custom_tier`
      supplement's declared columns, in order.
  (c) Loads docs/examples/parent-child/base.yaml through `load_export_config`,
      asserts it declares no `exclude`, and checks that every kind the
      5f64ab82 parent-child census counts 0 records for is allowlisted, under
      its output name, in parent-child's expected-empty.yaml.

Exit 0 only when every claim holds.

Sprint: security-logs-and-saas-billing
Phase: 3

Run from the worktree root:
    timeout 300 uv run python \
        docs/sprints/security-logs-and-saas-billing/demos/phase_3_saas_billing_parent_child.py
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import yaml

from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.reader import open_emit

REPO = Path(__file__).resolve().parents[4]
SAAS = REPO / "docs" / "examples" / "saas-billing"
PARENT_CHILD = REPO / "docs" / "examples" / "parent-child"
PARENT_CHILD_EMIT = (
    Path.home()
    / ".cache"
    / "forge-control"
    / "emits"
    / "5f64ab82"
    / "parent-child"
    / "bundle"
)

#: The warehouse names complex_queries' saas-billing exercises query.
KNOWN_NAMES = (
    "dim_company",
    "dim_account",
    "dim_account_terms",
    "dim_plan_terms",
    "dim_sku",
    "dim_rate_tier",
    "dim_promotion",
    "dim_user",
    "dim_user_status",
    "fact_credit",
    "fact_usage_event",
    "fact_lifecycle_interval",
    "custom_tier",
)

#: A mapping-table row of the config header: `#   <name>  <verdict> ...`.
_MAPPING_ROW = re.compile(r"^#\s+([a-z_][a-z0-9_]*)\s+(kept|renamed|dropped)\b")


def _header(path: Path) -> list[str]:
    """The config's leading comment block, one entry per line."""
    lines: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            break
        lines.append(line)
    return lines


def _header_verdicts(header: list[str]) -> dict[str, str]:
    """Known name -> the verdict the header's mapping table gives it."""
    verdicts: dict[str, str] = {}
    for line in header:
        match = _MAPPING_ROW.match(line)
        if match:
            verdicts[match.group(1)] = match.group(2)
    return verdicts


def check_saas_names(config: ExportConfig) -> list[str]:
    """Part (a): the known names against the config's outputs and header."""
    assert config.dimensional is not None
    outputs = [t.name for t in config.dimensional.tables]
    if config.date_dimension is not None:
        outputs.append("dim_date")
    outputs += [s.name for s in config.supplements or ()]
    print(f"(a) saas-billing outputs ({len(outputs)}): {', '.join(outputs)}")

    verdicts = _header_verdicts(_header(SAAS / "dimensional.yaml"))
    failures: list[str] = []
    print(f"    {'known name':26} {'in config':10} header")
    for name in KNOWN_NAMES:
        present = name in outputs
        said = verdicts.get(name, "-")
        print(f"    {name:26} {'kept' if present else 'absent':10} {said}")
        if present and said != "kept":
            failures.append(f"{name} is output but the header marks it {said!r}")
        if not present and said not in ("renamed", "dropped"):
            failures.append(
                f"{name} is not output and the header names no rename or drop"
            )
    new = [n for n in outputs if n not in KNOWN_NAMES]
    print(f"    new names: {', '.join(new)}")
    return failures


def check_custom_tier_header(config: ExportConfig) -> list[str]:
    """Part (b): custom_tier.csv's header equals the declared columns."""
    (supplement,) = [s for s in config.supplements or () if s.name == "custom_tier"]
    declared = list(supplement.columns)
    assert supplement.file is not None
    with (SAAS / supplement.file).open(encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    print(f"(b) custom_tier declared: {declared}")
    print(f"    custom_tier.csv header: {header}")
    return (
        []
        if header == declared
        else ["custom_tier.csv header differs from its declaration"]
    )


def check_parent_child() -> list[str]:
    """Part (c): no exclude, and every empty kind allowlisted."""
    config = load_export_config(PARENT_CHILD / "base.yaml")
    exclude = config.base.exclude if config.base is not None else None
    print(f"(c) parent-child base exclude: {exclude!r}")
    failures = [f"base.yaml excludes {exclude}"] if exclude else []

    with open_emit(PARENT_CHILD_EMIT) as emit:
        census = emit.sidecar.row_census
    assert census is not None, "the 5f64ab82 parent-child emit carries a row_census"
    empty_kinds = sorted(
        t.removeprefix("records__")
        for t, n in census.table_rows.items()
        if t.startswith("records__") and n == 0
    )
    renames = {
        r.table.removeprefix("records__"): r.name
        for r in (config.base.rename if config.base is not None else None) or ()
        if r.name is not None
    }
    shipped_empty = [renames.get(k, k) for k in empty_kinds]
    print(f"    kinds with 0 records on the census: {empty_kinds}")
    print(f"    shipped by base as: {shipped_empty}")

    allowlist = yaml.safe_load(
        (PARENT_CHILD / "expected-empty.yaml").read_text(encoding="utf-8")
    )
    allowlisted = allowlist["base"]
    missing = [t for t in shipped_empty if t not in allowlisted]
    print(f"    expected-empty base entries: {sorted(allowlisted)}")
    failures += [f"{t} ships empty but is not in expected-empty.yaml" for t in missing]
    return failures


def main() -> int:
    saas = load_export_config(SAAS / "dimensional.yaml")
    failures = (
        check_saas_names(saas) + check_custom_tier_header(saas) + check_parent_child()
    )
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(
        "SUCCESS: saas-billing keeps every known name; custom_tier matches its"
        " columns; parent-child's base excludes nothing and allowlists every"
        " empty kind"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python
"""
Demo: the membership locator and the shared domain and type rules.
Sprint: source-columns-and-selection
Phase: 2

Writes the spanning fixture (tests/_support/spanning.py) and, over its
sidecar, prints: the reader's membership locator
(`Sidecar.membership_table("courier", "capacity__holders")`, a property
containing `__`; `Sidecar.membership_tables("customer")`;
`membership_reference_fields` of the holders table); the shared
`declared_domain` for `customer.origin`, `engine__decision.ref_kind__subject`
and `customer.prop__segment`; and the shared rendered-type rule
`rendered_reference_type` for `(customer, record_index)` alone and beside
`(order, record_id)`. Then plans a source junction declared over
`(courier, capacity__holders)` — the source plan resolving its table through
the same locator. Exits non-zero when any value differs from the fixture's
declarations.

Run from the repo root: uv run python
docs/sprints/source-columns-and-selection/demos/phase_2_locator_and_shared_rules.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

import yaml
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.election import rendered_reference_type, resolve_election
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.exporters.selection_spine import declared_domain
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    build_source_plan,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import membership_reference_fields

JUNCTION_CONFIG = """
mode: source
source:
  tables:
    - name: holders
      membership:
        kind: courier
        property: capacity__holders
"""

HOLDERS_TABLE = "membership__courier__capacity__holders"


def _ignore_notice(notice: Notice) -> None:
    """The demo plans for the table it resolves; notices are not its subject."""


def _expect(failures: list[str], label: str, got: object, want: object) -> None:
    """Print one observed value; record a failure when it differs from want."""
    print(f"{label}: {got!r}")
    if got != want:
        failures.append(f"{label}: got {got!r}, expected {want!r}")


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "spanning"
        emit_dir.mkdir()
        write_spanning(emit_dir, None)
        config = ExportConfig.model_validate(yaml.safe_load(JUNCTION_CONFIG))

        with open_emit(emit_dir) as emit:
            sidecar = emit.sidecar

            print("== The membership locator ==")
            holders = sidecar.membership_table("courier", "capacity__holders")
            _expect(
                failures,
                'membership_table("courier", "capacity__holders").name',
                holders.name,
                HOLDERS_TABLE,
            )
            _expect(
                failures,
                'membership_tables("customer")',
                tuple(t.name for t in sidecar.membership_tables("customer")),
                (
                    "membership__customer__roles__bound",
                    "membership__customer__roles__output",
                ),
            )
            _expect(
                failures,
                "membership_reference_fields(holders)",
                membership_reference_fields(holders),
                ("holder",),
            )

            print("\n== declared_domain (shared exporter layer) ==")
            _expect(
                failures,
                "customer.origin",
                declared_domain(sidecar, "customer", "origin"),
                ("listed", "arrives:signup"),
            )
            _expect(
                failures,
                "engine__decision.ref_kind__subject",
                declared_domain(sidecar, "engine__decision", "ref_kind__subject"),
                ("customer", "order"),
            )
            _expect(
                failures,
                "customer.prop__segment",
                declared_domain(sidecar, "customer", "prop__segment"),
                ("retail", "business"),
            )

            print("\n== rendered_reference_type (the shared rendered-type rule) ==")
            _expect(
                failures,
                "(customer, record_index)",
                rendered_reference_type(sidecar, (("customer", "record_index"),)),
                "BIGINT",
            )
            _expect(
                failures,
                "(customer, record_index) + (order, record_id)",
                rendered_reference_type(
                    sidecar,
                    (("customer", "record_index"), ("order", "record_id")),
                ),
                "VARCHAR",
            )

            print("\n== Source junction over the locator ==")
            anchor = resolve_effective_anchor(
                sidecar.runtime(), config.rebase, None, None
            )
            assert anchor is not None, "the spanning fixture declares a runtime block"
            election = resolve_election(sidecar, config.keys)
            plan = build_source_plan(emit, config, anchor, election, _ignore_notice)
            unit = plan.tables[0]
            assert isinstance(unit, SourceJunctionTablePlan)
            _expect(
                failures,
                "junction 'holders' source_table",
                unit.source_table,
                HOLDERS_TABLE,
            )

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("\nSUCCESS: locator, declared_domain and rendered-type rule agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

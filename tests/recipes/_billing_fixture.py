"""Shared fixture builder for recipe integration tests: the billing world.

Builds a tiny deterministic emit (run.duckdb + base.json) into a caller-supplied
directory, through `_support.sidecar_builder.write_emit` only. All values are
fixed; no randomness, no clock calls. One listed-origin type, no lifecycle, no
collection, no pins.

The world is two invoices, the one thing the other worlds do not carry: an
author's instant property, a BIGINT of nanoseconds from the start of the data
(the sidecar declares it `unit: ns` and nothing more), beside a length of time
declared the same way.

  - records__invoice : i001 and i002, each with a constant ``prop__currency``
                       (USD, a closed domain), a constant ``prop__issued_on``
                       (an instant), a constant ``prop__terms`` (a length of
                       time: 14 days), a tracked ``prop__due_on`` (an instant)
                       and a tracked ``prop__amount`` (cents).
  - history          : 6 rows, each invoice's creation seeds of the two tracked
                       properties, and i001's due date moved and amount lowered
                       on day 2.
  - enum_domains     : {invoice: {currency: [USD]}}
  - runtime          : timezone=UTC, start_datetime=2024-01-01T00:00:00+00:00

  instant  i001                                   i002
  day 1    raised, due day 15, 12000 cents
  day 2    due date moved to day 22, 9000 cents   raised, due day 16, 5000 cents

The calendar is the bed world's: day 1 is 2024-01-02 and the trunk is sliced at
3*DAY.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)

from ._recipe_fixture import DAY

if TYPE_CHECKING:
    from pathlib import Path

_TERMS = 14 * DAY
"""Both invoices' payment terms: a length of time, in nanoseconds."""

_INVOICES = {
    "i001": (
        DAY,
        ((DAY, 15 * DAY), (2 * DAY, 22 * DAY)),
        ((DAY, 12000), (2 * DAY, 9000)),
    ),
    "i002": (2 * DAY, ((2 * DAY, 16 * DAY),), ((2 * DAY, 5000),)),
}
"""Per invoice: its creation instant, its due-date series and its amount series,
each (instant, value)."""


def _invoice_type() -> TypeDecl:
    """The invoice type: two instants, a length of time and an amount."""
    return TypeDecl(
        name="invoice",
        role="fact",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__currency",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
                description="The currency it is billed in.",
            ),
            prop_column(
                "prop__issued_on",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
                unit="ns",
                description="When it was raised, counted from the start of the data.",
            ),
            prop_column(
                "prop__terms",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
                unit="ns",
                description="How long the customer has to pay it.",
            ),
            prop_column(
                "prop__due_on",
                "BIGINT",
                history_tracked=True,
                temporal_class="tracked",
                unit="ns",
                description="When it is due, counted from the start of the data.",
            ),
            prop_column(
                "prop__amount",
                "BIGINT",
                history_tracked=True,
                temporal_class="tracked",
                unit="cents",
                description="What it comes to.",
            ),
        ),
    )


def build_billing_emit(dest: Path) -> None:
    """Build the billing world into dest: two invoices, their due dates instants.

    Deterministic: every value is fixed, no randomness, no clock. Passes every
    conformance check with nothing skipped.

    Args:
        dest: Directory to write run.duckdb and base.json into (created if absent).
    """
    dest.mkdir(parents=True, exist_ok=True)
    records = []
    history = []
    for index, (record_id, (created, dues, amounts)) in enumerate(_INVOICES.items()):
        last_mutation = max(dues[-1][0], amounts[-1][0])
        records.append(
            {
                **structural_row(
                    record_id, index, created, last_mutation, "listed", None
                ),
                "prop__currency": "USD",
                "prop__issued_on": created,
                "prop__terms": _TERMS,
                "prop__due_on": dues[-1][1],
                "prop__amount": amounts[-1][1],
            }
        )
        history.extend(
            history_row("invoice", record_id, "due_on", instant, str(value))
            for instant, value in dues
        )
        history.extend(
            history_row("invoice", record_id, "amount", instant, str(value))
            for instant, value in amounts
        )
    write_emit(
        dest,
        types=(_invoice_type(),),
        rows={"records__invoice": records, "history": history},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 3 * DAY,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "enum_domains": {"invoice": {"currency": enum_options("USD")}},
        },
    )

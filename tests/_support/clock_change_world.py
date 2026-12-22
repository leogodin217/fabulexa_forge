"""The clock-change world (`write_clock_change_world`, written through
`write_emit`): invoices raised and changed around Portland's two clock changes.

The runtime anchor is 2025-10-30T00:00:00-07:00 in America/Los_Angeles (PDT);
the trunk is sliced at 2026-03-12 00:00 PDT. Portland falls back on
2025-11-02 (01:00-01:59 happens twice) and springs forward on 2026-03-08
(02:00-02:59 never happens). Between the two, a wall clock is an hour behind
the same count of hours from a PDT start, so a bound counted on wall clocks
lands an hour early there.

`invoice` (fact type, listed): `amount` a tracked BIGINT, `issued_on` a
constant BIGINT, in ns from the tape's start, of the invoice's creation (as a
producer writes an instant it keeps as a number). Each row's instants are
`INVOICES` below; each sits where an hour-early bound misplaces it:

- i1, raised 2025-10-31 10:00 PDT; its amount changes at 01:30 on 2025-11-02,
  first in PDT, then again an hour later at the second 01:30, in PST.
- i2, raised 2025-11-30 23:30 PST: the last hour before December.
- i3, raised 2025-12-06 23:30 PST (the 23:00 hour of the 6th), changed
  2025-12-07 00:30 PST.
- i4, raised 2026-02-28 23:30 PST: the last hour before March.
- i5, raised 2026-03-08 01:59:59 PST, changed 03:00:00 PDT: either side of the
  skipped hour.
- i6, raised 2026-03-09 00:30 PDT.

Instants are computed here in UTC from `zoneinfo`, a reading independent of
forge's window arithmetic.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

if TYPE_CHECKING:
    from pathlib import Path

ZONE = ZoneInfo("America/Los_Angeles")
START = datetime(2025, 10, 30, tzinfo=ZONE)
"""The tape's start, PDT."""


def at(
    year: int,
    month: int,
    day: int,
    hour: int = 0,
    minute: int = 0,
    second: int = 0,
    *,
    fold: int = 0,
) -> int:
    """A Portland wall clock as ns from the tape's start; `fold=1` the second
    of an hour that happens twice."""
    local = datetime(year, month, day, hour, minute, second, tzinfo=ZONE, fold=fold)
    elapsed = local.astimezone(UTC) - START.astimezone(UTC)
    return elapsed.days * 86_400 * 10**9 + elapsed.seconds * 10**9


SLICE_AT = at(2026, 3, 12)

INVOICES: dict[str, tuple[int, tuple[tuple[int, int], ...]]] = {
    "i1": (
        at(2025, 10, 31, 10),
        ((at(2025, 11, 2, 1, 30), 150), (at(2025, 11, 2, 1, 30, fold=1), 175)),
    ),
    "i2": (at(2025, 11, 30, 23, 30), ()),
    "i3": (at(2025, 12, 6, 23, 30), ((at(2025, 12, 7, 0, 30), 120),)),
    "i4": (at(2026, 2, 28, 23, 30), ()),
    "i5": (at(2026, 3, 8, 1, 59, 59), ((at(2026, 3, 8, 3), 90),)),
    "i6": (at(2026, 3, 9, 0, 30), ()),
}
"""Per invoice: its creation instant, then each (instant, new amount) after
its first amount of 100."""

FIRST_AMOUNT = 100


def write_clock_change_world(dest: Path) -> Path:
    """Write the clock-change world into `dest` (created); returns `dest`."""
    rows: list[dict[str, object]] = []
    history: list[dict[str, object]] = []
    for index, (invoice, (raised, changes)) in enumerate(INVOICES.items()):
        last_at, amount = raised, FIRST_AMOUNT
        history.append(history_row("invoice", invoice, "amount", raised, "100"))
        for changed_at, changed_to in changes:
            history.append(
                history_row("invoice", invoice, "amount", changed_at, str(changed_to))
            )
            last_at, amount = changed_at, changed_to
        rows.append(
            {
                **structural_row(invoice, index, raised, last_at, "listed", None),
                "prop__amount": amount,
                "prop__issued_on": raised,
            }
        )
    dest.mkdir(parents=True)
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="invoice",
                role="fact",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__amount",
                        "BIGINT",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    prop_column(
                        "prop__issued_on",
                        "BIGINT",
                        history_tracked=False,
                        temporal_class="constant",
                        unit="ns",
                    ),
                ),
            ),
        ),
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": SLICE_AT,
                "replication": "",
            }
        ],
        rows={"records__invoice": rows, "history": history},
        extra={
            "runtime": {
                "timezone": "America/Los_Angeles",
                "start_datetime": "2025-10-30T00:00:00-07:00",
            }
        },
    )
    return dest


SOURCE_CONFIG: dict[str, object] = {
    "title": "Test export",
    "mode": "source",
    "source": {
        "tables": [
            {
                "name": "invoices",
                "kind": "invoice",
                "rename": {"prop__issued_on": "issued_at"},
                "render": {"prop__issued_on": {"instant": "timestamp"}},
            }
        ],
        "events": {
            "name": "versions",
            "sources": [{"kind": "invoice", "rename": {"issued_on": "issued_at"}}],
        },
    },
}
"""The invoices as they stand, and their audit log, whose `changes` carry
`issued_at` as the `invoices` table elects it."""

_OFFSET_BOUND = {"as": "timestamptz"}

DIMENSIONAL_CONFIG: dict[str, object] = {
    "title": "Test export",
    "mode": "dimensional",
    "dimensional": {
        "tables": [
            {
                "name": "dim_invoice",
                "role": "dim",
                "scd": "type2",
                "source": {"grain": "records", "kind": "invoice"},
                "key": ["invoice_id", "valid_from"],
                "columns": [
                    {"name": "invoice_id", "from": "record_id"},
                    {"name": "amount", "from": "prop__amount"},
                    {
                        "name": "raised_at",
                        "derived": {"timestamp": {"source": "created_sim_time"}},
                    },
                    {
                        "name": "valid_from",
                        "derived": {
                            "scd_window": {"bound": "valid_from", **_OFFSET_BOUND}
                        },
                    },
                    {
                        "name": "valid_to",
                        "derived": {
                            "scd_window": {"bound": "valid_to", **_OFFSET_BOUND}
                        },
                    },
                ],
            },
            {
                "name": "fact_amount_change",
                "role": "fact",
                "source": {
                    "grain": "history_point",
                    "kind": "invoice",
                    "property": "amount",
                },
                "key": ["invoice_id", "changed_at"],
                "columns": [
                    {"name": "invoice_id", "from": "record_id"},
                    {"name": "amount", "from": "value"},
                    {
                        "name": "changed_at",
                        "derived": {
                            "timestamp": {"source": "sim_time", **_OFFSET_BOUND}
                        },
                    },
                ],
            },
        ]
    },
}
"""A type-2 dimension of the invoices' amounts and a fact of each change,
keyed on instants with their offsets: the two 01:30s of 2 November are two
keys, where a wall clock alone would make them one."""

BASE_CONFIG: dict[str, object] = {
    "title": "Test export",
    "mode": "base",
    "base": {
        "render": [
            {
                "table": "records__invoice",
                "render": {"prop__issued_on": {"instant": "timestamp"}},
            }
        ]
    },
}
"""The base layer, `issued_on` shown as a wall clock."""

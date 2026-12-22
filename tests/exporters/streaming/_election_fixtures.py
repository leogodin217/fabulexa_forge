"""Emit construction helper for streaming message-key election tests.

Builds one combined DuckDB-backed emit spanning every kind shape the
election render sites (key map, after-image identity, reference/member-field
translation, the presentation-claim gate) need to be exercised against:

  - widget: carries `presentation_id` (registry-eligible). w1 is
      created then updated (a 'u' event); w2 is created then deactivated
      (a 'd' event) — the streamed 'u'/'d' pair the election demo and tests
      key off of.
  - gadget: `prop__target_id` references widget — the reference-edge
      translation target.
  - person: carries `presentation_id` — a membership stream's owner.
  - pet: carries `presentation_id` — a membership member-field
      reference target.
  - membership__person__capacity__holders: person's collection, one
      closed interval (join + leave), with a scalar `elem__priority` field
      and a reference `member__subject__kind`/`__id` field pointing at pet.

`presentation_keys` is caller-supplied (test-owned, mirroring
`tests/exporters/base/_base_fixtures.py`) so each test declares exactly the
registry entries its scenario needs. Without it no kind mints a
`presentation_id` (C25: the block names exactly the kinds that carry one).
"""

from __future__ import annotations

from pathlib import Path

from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    identity_column,
    key_space,
    partition_key,
    prop_column,
)

from ._helpers import HOLDERS, UNIT_QUEUE, write_positional_emit

DAY_NS = 86_400 * 1_000_000_000  # one civil day, in sim-time nanoseconds

_WIDGET_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "presentation_id", "type": "VARCHAR"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]

_GADGET_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__target_id",
        "VARCHAR",
        history_tracked=False,
        temporal_class="constant",
        references="widget",
    ),
    identity_column("ref_index__target_id", "BIGINT"),
]

_PERSON_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "presentation_id", "type": "VARCHAR"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]

_PET_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "presentation_id", "type": "VARCHAR"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]

_HOLDERS_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__priority", "type": "VARCHAR"},
    *member_columns("subject", ("pet",)),
]


def _presentation_key(prefix: str) -> dict[str, object]:
    """One kind's presentation_keys claim over a counter key space."""
    return {"key": partition_key(key_space("counter", prefix=prefix, width=3, start=1))}


#: The full registry the election tests use: widget/person/pet claims.
#: `gadget` is deliberately absent — it carries no presentation_id claim of
#: its own (the ElectionPresentationUndeclared resolution-error test targets
#: `gadget` on this exact registry).
FULL_REGISTRY: dict[str, object] = {
    "widget": _presentation_key("W_"),
    "person": _presentation_key("P_"),
    "pet": _presentation_key("PET_"),
}


def _without_presentation_id(
    columns: list[dict[str, object]], rows: list[tuple[object, ...]]
) -> tuple[list[dict[str, object]], list[tuple[object, ...]]]:
    """A records layout and its rows with the `presentation_id` column left out."""
    names = [column["name"] for column in columns]
    if "presentation_id" not in names:
        return columns, rows
    at = names.index("presentation_id")
    return (
        [*columns[:at], *columns[at + 1 :]],
        [(*row[:at], *row[at + 1 :]) for row in rows],
    )


def build_election_emit(
    tmp_path: Path,
    *,
    presentation_keys: dict[str, object] | None = None,
    duplicate_widget_presentation_id: bool = False,
) -> Path:
    """Build the combined widget/gadget/person/pet emit.

    Args:
        tmp_path: Directory to write the emit artifacts into.
        presentation_keys: The sidecar `presentation_keys` block; omitted
            (the default) leaves every population registry-undeclared, and
            then no kind carries a `presentation_id` column.
        duplicate_widget_presentation_id: When True, adds a third widget
            record ("w1b") sharing w1's "W_001" presentation_id — the
            elected-key uniqueness guard's target
            (`ElectedKeyDuplicate`).

    Returns:
        tmp_path (the emit directory).
    """
    widget_rows: list[tuple[object, ...]] = [
        ("trunk", "w1", "W_001", 0, True, None, 100, 0, "active"),
        ("trunk", "w2", "W_002", 0, False, 200, 200, 1, "waiting"),
    ]
    if duplicate_widget_presentation_id:
        widget_rows.append(("trunk", "w1b", "W_001", 0, True, None, 0, 2, "new"))

    history: list[tuple[object, ...]] = [
        ("trunk", "widget", "w1", "status", 0, "new"),
        ("trunk", "widget", "w1", "status", 100, "active"),
        ("trunk", "widget", "w2", "status", 0, "waiting"),
        ("trunk", "person", "p1", "capacity__units", 0, "1"),
        ("trunk", "person", "p1", "capacity__allocated", 0, "1"),
        ("trunk", "person", "p1", "capacity__allocated", 300, "0"),
        ("trunk", "person", "p1", "capacity__queue", 0, UNIT_QUEUE),
    ]
    if duplicate_widget_presentation_id:
        history.append(("trunk", "widget", "w1b", "status", 0, "new"))

    extra: dict[str, object] = {
        "runtime": {
            "timezone": "UTC",
            "start_datetime": "2024-01-01T00:00:00+00:00",
        },
    }
    records: dict[str, tuple[list[dict[str, object]], list[tuple[object, ...]]]] = {
        "widget": (_WIDGET_COLS, widget_rows),
        "gadget": (
            _GADGET_COLS,
            [
                ("trunk", "g1", 0, True, None, 0, 0, "w1", 0),
                ("trunk", "g2", 0, True, None, 0, 1, "w2", 1),
            ],
        ),
        "person": (_PERSON_COLS, [("trunk", "p1", "P_001", 0, True, None, 300, 0)]),
        "pet": (_PET_COLS, [("trunk", "q1", "PET_001", 0, True, None, 0, 0)]),
    }
    if presentation_keys is not None:
        extra["presentation_keys"] = presentation_keys
    else:
        records = {
            kind: _without_presentation_id(columns, rows)
            for kind, (columns, rows) in records.items()
        }

    return write_positional_emit(
        tmp_path,
        records=records,
        memberships={
            ("person", HOLDERS): (
                _HOLDERS_COLS,
                [("trunk", "p1", 0, 300, "high", "pet", "q1")],
            )
        },
        history=history,
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 5 * DAY_NS}],
        extra=extra,
    )

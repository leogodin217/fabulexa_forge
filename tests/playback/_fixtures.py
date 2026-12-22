"""Shared type declarations for playback package tests.

resolve_selection is sidecar-only (no data reads); these declarations are the
scenario its tests write through the one fixture-emit authority
(`_support.sidecar_builder.write_emit`).

Scenario:
  - patient: prop__name (constant), prop__status (tracked),
      prop__notes (slice_only).
  - widget: prop__label (constant), prop__count (tracked),
      prop__internal (slice_only).
  - device: mints presentation_id; prop__serial (constant).
  - patient's collection: elem__role (scalar), member__subject (reference).
  - widget's collection: elem__tag (scalar).

A pre-format-15 scenario, rewritten onto declarations with the Doc 4-6 triage
mapping rules (docs/sprints/doc4-triage.md decision 1,
docs/sprints/doc6-triage.md decision 1). Every name and class is the old
scenario's; what the contract forced is:

- Each kind is a declared type (role dimension, one `listed` origin).
- Authors can no longer declare collections. The author collections
  `patient.team` and `widget.tags` become their owners' `capacity__holders`
  on unit-capacity types (a fifo queue the schema requires); their element
  columns carry over verbatim. Each type therefore also carries the
  engine-written capacity block (`prop__capacity__units` / `allocated` /
  `retiring` / `queue`). `capacity__queue` references `engine__queue`, so a
  zero-row `engine__queue` is declared.
- The old scenario's reference field `lead` is the contract's holder field
  `subject`. Its `member__subject__kind` must declare its kinds; the old
  scenario named none, so it declares `patient` (the owner kind) as the one
  kind a holder may be.
"""

from __future__ import annotations

from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
)

FORK_PATH = "trunk"

HOLDERS = "capacity__holders"
"""The collection `patient.team` and `widget.tags` map to."""

_LISTED = (OriginDecl("listed", "listed"),)

_FIFO = {"discipline": "fifo", "on_full": "queue"}

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=_LISTED,
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__notes",
            "VARCHAR",
            history_tracked=False,
            temporal_class="slice_only",
        ),
    ),
    capacity="units",
    queue=_FIFO,
    element_columns={
        HOLDERS: (
            {"name": "elem__role", "type": "VARCHAR"},
            *member_columns("subject", ("patient",)),
        )
    },
)

_WIDGET = TypeDecl(
    name="widget",
    role="dimension",
    origins=_LISTED,
    properties=(
        prop_column(
            "prop__label", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__count", "BIGINT", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__internal",
            "VARCHAR",
            history_tracked=False,
            temporal_class="slice_only",
        ),
    ),
    capacity="units",
    queue=_FIFO,
    element_columns={HOLDERS: ({"name": "elem__tag", "type": "VARCHAR"},)},
)

_DEVICE = TypeDecl(
    name="device",
    role="dimension",
    origins=_LISTED,
    presentation_id_type="VARCHAR",
    properties=(
        prop_column(
            "prop__serial", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line; declared because capacity__queue references it.",
    columns=(),
    element_columns={"waiters": ()},
)

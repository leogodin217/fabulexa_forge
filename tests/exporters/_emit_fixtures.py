"""Emit construction helper for exporter and writer tests: declared-type emits.

`build_test_emit` writes one emit through `_support.sidecar_builder.write_emit`
and returns the emit directory. It keeps its format-13 scenario's record
ids, sim times, values, `slice_at` (100), UTC `runtime` anchor from
2024-01-01 and `entity_type` enum domain.

Where the base-format contract forces a difference from the format-13 shape:

- The `entity` kind is a listed-origin dimension type. Its former
  sub-type discriminator stays a constant `prop__entity_type` column;
  there is no sub-type axis, so a config selecting by sub-type fails.
- The `journey_instance` `state` series had no records table. It is now a
  listed-origin fact type running the lifecycle `journey`: one records
  row for j001 whose `prop__state__journey` series carries the old three
  states, plus the creation-seed `run__journey` history row the tracked
  column needs, so `history` holds more rows than the old three.
- The author-declared `team_members` collection no longer exists:
  `journey_instance` is a unit-capacity owner type whose
  `capacity__holders` carries the old binding (holder e001, `elem__claim`
  "surgeon"). The capacity block's tracked columns gain creation-seed
  history rows, and its never-NULL `capacity__queue` names the
  `engine__queue` row q001 that serves j001 (origin `engine`, no waiters).
- A lifecycle type carries the empty `roles__bound` / `roles__output`
  collections the contract derives.
- Every records row carries `origin` and `origin_number`; `record_index` and
  `ref_index__<p>` hold the derived ordinals.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    enum_options,
    prop_column,
    reference_columns,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

_LISTED = OriginDecl("listed", "listed")


def _constant(name: str) -> dict[str, object]:
    """An untracked, constant-class VARCHAR property column."""
    return prop_column(
        f"prop__{name}", "VARCHAR", history_tracked=False, temporal_class="constant"
    )


_JOURNEY = LifecycleDecl(
    name="journey",
    initial_state="waiting",
    states=(
        StateDecl("waiting"),
        StateDecl("in_progress"),
        StateDecl("completed", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_ENTITY = TypeDecl(
    name="entity",
    role="dimension",
    origins=(_LISTED,),
    properties=(_constant("entity_type"), _constant("name"), _constant("department")),
)

_JOURNEY_INSTANCE = TypeDecl(
    name="journey_instance",
    role="fact",
    origins=(_LISTED,),
    lifecycles=("journey",),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        "roles__bound": role_elements(),
        "roles__output": role_elements(),
        "capacity__holders": (
            *member_columns("subject", ("entity",)),
            {"name": "elem__claim", "type": "VARCHAR"},
        ),
    },
)

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A journey instance's request queue",
    columns=reference_columns(
        "journey_instance",
        "journey_instance",
        history_tracked=False,
        temporal_class="constant",
    ),
    element_columns={"waiters": member_columns("subject", ("entity",))},
)


def build_test_emit(tmp_path: Path) -> Path:
    """Build a test emit with entity, journey and capacity-holder tables.

    Creates:
      - records__entity: consultant e001 (created 10) and nurse e002 (20).
      - records__journey_instance: j001, created 5, `journey` state waiting
        (5) -> in_progress (15) -> completed (25); one unit of capacity.
      - records__engine__queue: q001, j001's queue, created 5.
      - membership__journey_instance__capacity__holders: e001 holds j001
        from 5 as "surgeon".
      - history: j001's state series and its creation-seed `run__journey`
        and capacity rows.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    entities = [
        {
            **structural_row("e001", 0, 10, 10, _LISTED.origin_id, None),
            "prop__entity_type": "consultant",
            "prop__name": "Dr. Smith",
            "prop__department": "surgery",
        },
        {
            **structural_row("e002", 1, 20, 20, _LISTED.origin_id, None),
            "prop__entity_type": "nurse",
            "prop__name": "Nurse Joy",
            "prop__department": "pediatrics",
        },
    ]
    journeys = [
        {
            **structural_row("j001", 0, 5, 25, _LISTED.origin_id, None),
            "prop__state__journey": "completed",
            "prop__run__journey": 1,
            "prop__entered__journey": 25,
            "prop__capacity__units": 1,
            "prop__capacity__allocated": 1,
            "prop__capacity__retiring": False,
            "prop__capacity__queue": "q001",
            "ref_index__capacity__queue": 0,
        }
    ]
    queues = [
        {
            **structural_row("q001", 0, 5, 5, "engine", None),
            "prop__journey_instance": "j001",
            "ref_index__journey_instance": 0,
        }
    ]
    holders = [
        membership_row(
            "j001",
            5,
            None,
            0,
            {
                "member__subject__kind": "entity",
                "member__subject__id": "e001",
                "elem__claim": "surgeon",
            },
        )
    ]
    history = [
        history_row("journey_instance", "j001", "state__journey", 5, "waiting"),
        history_row("journey_instance", "j001", "run__journey", 5, "1"),
        history_row("journey_instance", "j001", "capacity__units", 5, "1"),
        history_row("journey_instance", "j001", "capacity__allocated", 5, "1"),
        history_row("journey_instance", "j001", "capacity__queue", 5, "q001"),
        history_row("journey_instance", "j001", "state__journey", 15, "in_progress"),
        history_row("journey_instance", "j001", "state__journey", 25, "completed"),
    ]
    write_emit(
        tmp_path,
        types=(_ENTITY, _JOURNEY_INSTANCE),
        lifecycles=(_JOURNEY,),
        engine_kinds=(_QUEUE,),
        rows={
            "records__entity": entities,
            "records__journey_instance": journeys,
            "records__engine__queue": queues,
            "membership__journey_instance__capacity__holders": holders,
            "history": history,
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "enum_domains": {
                "entity": {"entity_type": enum_options("consultant", "nurse", "admin")},
            },
        },
    )
    return tmp_path

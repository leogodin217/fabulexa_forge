"""The role-split fixture emit: one pairing-binding collection whose rows carry
a role (`elem__role_name` driver / rider) and a member (`member__party`, over
`person`), the membership-unit keys of row-predicates.md in every mode.

Shared by the cross-mode role split (`tests/exporters/test_role_split.py`,
Claim 12) and each mode's membership-key tests
(`source/test_membership_where.py`, `streaming/test_membership_where.py`,
`dimensional/test_membership_grain_where.py`); written through `write_emit`.

- `person` (dimension, `listed`): `PEOPLE`, a constant `prop__name`.
- `engine__pairing` (fact engine kind, created at 10 s): `PAIRINGS`, a constant
  `prop__city` and a tracked `prop__fare` (one history row at creation).
- `membership__engine__pairing__binding`: `BINDINGS`, seven rows over three
  pairings; two have left (t1's driver d1, t2's rider r3).

The config builders write the mappings an author writes in YAML.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import NoticeSink

PAIRING = "engine__pairing"
BINDING = "binding"
BINDING_TABLE = f"membership__{PAIRING}__{BINDING}"
ROLES = ("driver", "rider")
MS = 1_000_000

PEOPLE = ("d1", "d2", "r1", "r2", "r3")
PAIRINGS: dict[str, tuple[str, int]] = {
    "t1": ("north", 10),
    "t2": ("south", 20),
    "t3": ("north", 30),
}
"""Pairing -> (`prop__city`, `prop__fare`)."""

BINDINGS: tuple[tuple[str, int, int | None, int, str, str], ...] = (
    # (pairing, joined s, left s, join_index, role, person)
    ("t1", 20, 60, 0, "driver", "d1"),
    ("t1", 20, None, 1, "rider", "r1"),
    ("t1", 25, None, 2, "rider", "r2"),
    ("t2", 30, None, 0, "driver", "d2"),
    ("t2", 30, 70, 1, "rider", "r3"),
    ("t3", 40, None, 0, "driver", "d1"),
    ("t3", 45, None, 1, "rider", "r3"),
)

_PERSON = TypeDecl(
    name="person",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_PAIRING_KIND = EngineKindDecl(
    name=PAIRING,
    role="fact",
    description="A pairing binding a driver and riders",
    columns=(
        prop_column(
            "prop__city", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__fare", "BIGINT", history_tracked=True, temporal_class="tracked"
        ),
    ),
    element_columns={
        BINDING: (
            {"name": "elem__role_name", "type": "VARCHAR"},
            *member_columns("party", ("person",)),
        )
    },
)


def write_role_split_emit(emit_dir: Path) -> None:
    """Write the fixture emit (see the module docstring) into `emit_dir`."""
    people = [
        {**structural_row(pid, i, 0, 0, "listed", None), "prop__name": pid.upper()}
        for i, pid in enumerate(PEOPLE)
    ]
    pairings = [
        {
            **structural_row(tid, i, 10 * MS, 10 * MS, "engine", None),
            "prop__city": city,
            "prop__fare": fare,
        }
        for i, (tid, (city, fare)) in enumerate(PAIRINGS.items())
    ]
    bindings = [
        membership_row(
            pairing,
            joined * MS,
            None if left is None else left * MS,
            join_index,
            {
                "elem__role_name": role,
                "member__party__kind": "person",
                "member__party__id": person,
            },
        )
        for pairing, joined, left, join_index, role, person in BINDINGS
    ]
    write_emit(
        emit_dir,
        types=(_PERSON,),
        engine_kinds=(_PAIRING_KIND,),
        rows={
            "records__person": people,
            f"records__{PAIRING}": pairings,
            BINDING_TABLE: bindings,
            "history": [
                history_row(PAIRING, tid, "fare", 10 * MS, str(fare))
                for tid, (_city, fare) in PAIRINGS.items()
            ],
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "forked_at": None,
                "slice_at": 100 * MS,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )


def binding_ref() -> dict[str, str]:
    """The `membership:` reference to the binding collection."""
    return {"kind": PAIRING, "property": BINDING}


def source_junction(name: str, where: dict[str, object] | None) -> dict[str, object]:
    """One source junction over the binding collection, narrowed by `where`
    when given."""
    decl: dict[str, object] = {"name": name, "membership": binding_ref()}
    if where is not None:
        decl["where"] = where
    return decl


def source_config(
    tables: list[dict[str, object]], events: dict[str, object] | None = None
) -> dict[str, object]:
    """A `mode: source` export config of `tables` (and `events` when given)."""
    source: dict[str, object] = {"tables": tables}
    if events is not None:
        source["events"] = events
    return {"title": "Test export", "mode": "source", "source": source}


def membership_stream_config(where: dict[str, object] | None) -> StreamConfig:
    """One membership-events stream `binding` over the binding collection
    carrying both fields, narrowed by `where` when given."""
    stream: dict[str, object] = {
        "name": BINDING,
        "membership": binding_ref(),
        "fields": ["role_name", "party"],
    }
    if where is not None:
        stream["where"] = where
    return StreamConfig.model_validate(
        {"content": "membership-events", "streams": [stream]}
    )


def membership_stream_events(
    emit_dir: Path, where: dict[str, object] | None, notice_sink: NoticeSink
) -> list[StreamEvent]:
    """Every event of `membership_stream_config(where)`, materialized at the
    tape's end (whole run, no window)."""
    with open_emit(emit_dir) as emit:
        return list(
            iter_stream_events(emit, membership_stream_config(where), None, notice_sink)
        )


def membership_table(name: str, where: dict[str, object] | None) -> dict[str, object]:
    """One dimensional membership-grain fact over the binding collection,
    keyed by (`trip_id`, `join_index`), narrowed by `where` when given."""
    source: dict[str, object] = {"grain": "membership", **binding_ref()}
    if where is not None:
        source["where"] = where
    return {
        "name": name,
        "role": "fact",
        "source": source,
        "key": ["trip_id", "join_index"],
        "columns": [
            {"name": "trip_id", "from": "record_id"},
            {"name": "join_index", "from": "join_index"},
            {"name": "role_name", "from": "elem__role_name"},
            {"name": "party_id", "from": "member__party__id"},
        ],
    }


def dimensional_config(tables: list[dict[str, object]]) -> dict[str, object]:
    """A `mode: dimensional` export config of `tables`."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": tables},
    }

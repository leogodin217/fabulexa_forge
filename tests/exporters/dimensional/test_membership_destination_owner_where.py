"""An fk into a membership-grain dim whose `where` carries an owner key
(row-predicates.md): the destination population (`fk_destination_population_sql`)
applies the owner entries the way the grain's own compile does — semi-joined
through the selection spine over the owner kind — and its element entries on
the membership row, so the fk keys exactly the dim's own owners.

The fixture: `engine__pairing` (constant `prop__city`) owns a `binding`
collection with an `elem__role_name`; `ticket` references a trip.

| trip | city  | binding roles  | ticket |
|------|-------|----------------|--------|
| t1   | north | driver         | k1     |
| t2   | south | driver         | k2     |
| t3   | north | rider          | k3     |

The dim's `where: {prop__city: north, elem__role_name: driver}` holds t1 only.
"""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

from _support.corrupted_marker import mark_bundle
from _support.emit_rows import membership_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue

_PAIRING = "engine__pairing"
_TRIPS = {
    "t1": ("north", "driver"),
    "t2": ("south", "driver"),
    "t3": ("north", "rider"),
}
"""Trip -> (`prop__city`, its one binding's `elem__role_name`)."""
_TICKETS = {"k1": "t1", "k2": "t2", "k3": "t3"}
"""Ticket -> the trip it references."""


def _write_emit(emit_dir: Path) -> None:
    """Write the fixture emit (module docstring) into a new `emit_dir`."""
    emit_dir.mkdir()
    pairing_kind = EngineKindDecl(
        name=_PAIRING,
        role="fact",
        description="A pairing binding a role",
        columns=(
            prop_column(
                "prop__city",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
        element_columns={"binding": ({"name": "elem__role_name", "type": "VARCHAR"},)},
    )
    ticket = TypeDecl(
        name="ticket",
        role="fact",
        origins=(OriginDecl("listed", "listed"),),
        properties=reference_columns(
            "trip", _PAIRING, history_tracked=False, temporal_class="constant"
        ),
    )
    write_emit(
        emit_dir,
        types=(ticket,),
        engine_kinds=(pairing_kind,),
        rows={
            f"records__{_PAIRING}": [
                {**structural_row(tid, i, 10, 10, "engine", None), "prop__city": city}
                for i, (tid, (city, _role)) in enumerate(_TRIPS.items())
            ],
            f"membership__{_PAIRING}__binding": [
                membership_row(tid, 20, None, 0, {"elem__role_name": role})
                for tid, (_city, role) in _TRIPS.items()
            ],
            "records__ticket": [
                {
                    **structural_row(kid, i, 30, 30, "listed", None),
                    "prop__trip": tid,
                    "ref_index__trip": int(tid[1:]) - 1,
                }
                for i, (kid, tid) in enumerate(_TICKETS.items())
            ],
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "forked_at": None,
                "slice_at": 100,
                "replication": "",
            }
        ],
    )


def _export(
    emit_dir: Path, out_dir: Path, where: dict[str, PredicateValue]
) -> dict[str, list[dict[str, str]]]:
    """Export the membership dim narrowed by `where` and the ticket fact
    whose `trip_key` is an fk into it, as CSV; each table's rows."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_trip_role",
                        "role": "dim",
                        "scd": "type1",
                        "source": {
                            "grain": "membership",
                            "kind": _PAIRING,
                            "property": "binding",
                            "where": where,
                        },
                        "key": ["trip_id", "join_index"],
                        "columns": [
                            {"name": "trip_id", "from": "record_id"},
                            {"name": "join_index", "from": "join_index"},
                        ],
                    },
                    {
                        "name": "fact_ticket",
                        "role": "fact",
                        "source": {"grain": "records", "kind": "ticket"},
                        "key": ["ticket_id"],
                        "columns": [
                            {"name": "ticket_id", "from": "record_id"},
                            {
                                "name": "trip_key",
                                "fk": {"to": "dim_trip_role", "via": "reference"},
                            },
                        ],
                    },
                ]
            },
        }
    )
    out_dir.mkdir()
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            config,
            out_dir,
            "csv",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    return {
        name: list(csv.DictReader((out_dir / f"{name}.csv").open(encoding="utf-8")))
        for name in ("dim_trip_role", "fact_ticket")
    }


def test_owner_and_element_keys_close_fk_over_the_dims_owners(tmp_path: Path) -> None:
    """The dim holds t1's binding only (north AND driver); the fk keys k1 ->
    t1 and is NULL for k2 (south driver) and k3 (north rider)."""
    emit_dir = tmp_path / "emit"
    _write_emit(emit_dir)

    tables = _export(
        emit_dir,
        tmp_path / "out",
        {"prop__city": "north", "elem__role_name": "driver"},
    )

    assert tables["dim_trip_role"] == [{"trip_id": "t1", "join_index": "0"}]
    assert tables["fact_ticket"] == [
        {"ticket_id": "k1", "trip_key": "t1"},
        {"ticket_id": "k2", "trip_key": ""},
        {"ticket_id": "k3", "trip_key": ""},
    ]


def test_owner_key_alone_closes_fk_over_its_owners(tmp_path: Path) -> None:
    """An owner key alone narrows the population to the north trips t1, t3."""
    emit_dir = tmp_path / "emit"
    _write_emit(emit_dir)

    tables = _export(emit_dir, tmp_path / "out", {"prop__city": "north"})

    assert {row["trip_id"] for row in tables["dim_trip_role"]} == {"t1", "t3"}
    assert tables["fact_ticket"] == [
        {"ticket_id": "k1", "trip_key": "t1"},
        {"ticket_id": "k2", "trip_key": ""},
        {"ticket_id": "k3", "trip_key": "t3"},
    ]


def test_marked_bundle_present_owner_key_closes_fk_as_unmarked(
    tmp_path: Path,
) -> None:
    """On a corrupt-marked bundle an owner key the owner's records table
    carries narrows the population exactly as on an unmarked one."""
    emit_dir = tmp_path / "emit"
    _write_emit(emit_dir)
    mark_bundle(emit_dir)

    tables = _export(
        emit_dir,
        tmp_path / "out",
        {"prop__city": "north", "elem__role_name": "driver"},
    )

    assert tables["fact_ticket"] == [
        {"ticket_id": "k1", "trip_key": "t1"},
        {"ticket_id": "k2", "trip_key": ""},
        {"ticket_id": "k3", "trip_key": ""},
    ]


def test_marked_bundle_absent_owner_key_empties_the_population(
    tmp_path: Path,
) -> None:
    """On a corrupt-marked bundle an owner key the owner's records table
    lacks makes the dim and its population match no row: every fk is NULL."""
    emit_dir = tmp_path / "emit"
    _write_emit(emit_dir)
    mark_bundle(emit_dir)

    tables = _export(
        emit_dir,
        tmp_path / "out",
        {"prop__absent": "x", "elem__role_name": "driver"},
    )

    assert tables["dim_trip_role"] == []
    assert tables["fact_ticket"] == [
        {"ticket_id": "k1", "trip_key": ""},
        {"ticket_id": "k2", "trip_key": ""},
        {"ticket_id": "k3", "trip_key": ""},
    ]

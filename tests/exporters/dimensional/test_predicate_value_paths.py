"""Load-time predicate paths of the dimensional rules (`validation.py`):

- a history grain's `where: {value}` casts against its property's own
  records column type (Claim 32's castability half), on both history grains;
- a membership grain's `origin` owner key is ungated (no temporal class);
- a `via: membership` fk `where` whose edge does not resolve is left to
  MembershipEdgeResolvable;
- a membership grain's predicate absences never raise when the owner kind's
  records table is missing from the sidecar.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.dimensional_export import export_dimensional_tables
from _support.notices import discard_notice_sink
from _support.role_split import (
    BINDING_TABLE,
    PAIRING,
    dimensional_config,
    membership_table,
    write_role_split_emit,
)
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge.config.models import DimensionalConfig
from fabulexa_forge.errors import ExportError, PredicateValueUncastable
from fabulexa_forge.exporters.dimensional.validation import (
    _predicate_absences,
    resolve_table,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def gauge_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An emit with a type `gauge` carrying a tracked BIGINT `level` and a
    tracked DOUBLE `ratio`."""
    dest = tmp_path_factory.mktemp("gauge")
    gauge = TypeDecl(
        name="gauge",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__level", "BIGINT", history_tracked=True, temporal_class="tracked"
            ),
            prop_column(
                "prop__ratio", "DOUBLE", history_tracked=True, temporal_class="tracked"
            ),
        ),
    )
    write_emit(dest, types=(gauge,), rows={})
    return dest


@pytest.fixture(scope="module")
def role_split_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The role-split emit (`_support/role_split.py`), built once per module."""
    dest = tmp_path_factory.mktemp("role_split")
    write_role_split_emit(dest)
    return dest


def _resolve(emit_dir: Path, tables: list[dict[str, object]]) -> None:
    """Run `resolve_table` (every load-time rule) over the last of `tables`."""
    config = DimensionalConfig.model_validate({"tables": tables})
    with open_emit(emit_dir) as emit:
        resolve_table(
            config.tables[-1],
            config,
            emit.sidecar,
            discard_notice_sink,
            anchor=None,
            election=None,
        )


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
@pytest.mark.parametrize(
    ("prop", "sql_type"), [("level", "BIGINT"), ("ratio", "DOUBLE")]
)
def test_history_where_value_uncastable_to_property_type_refused(
    gauge_dir: Path, grain: str, prop: str, sql_type: str
) -> None:
    """Claim 32: a history grain's `where: {value}` that does not cast to its
    property's records column type is refused at load, naming the location
    and the type (the condition itself renders against VARCHAR)."""
    table = {
        "name": "t",
        "role": "dim",
        "scd": "type1",
        "source": {
            "grain": grain,
            "kind": "gauge",
            "property": prop,
            "where": {"value": "abc"},
        },
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}],
    }
    with pytest.raises(
        PredicateValueUncastable,
        match=rf"dimensional\.tables\[t\]\.source\.where\.value: 'abc' does not"
        rf" cast to {sql_type}",
    ):
        _resolve(gauge_dir, [table])


def test_membership_grain_origin_owner_key_is_ungated(role_split_dir: Path) -> None:
    """An `origin` owner key has no gating column: it is accepted without a
    temporal-class read and selects every trip (all `engine`-origin), AND-
    joined with the element key to the three drivers."""
    rows = export_dimensional_tables(
        role_split_dir,
        dimensional_config(
            [
                membership_table(
                    "fact_binding", {"origin": "engine", "elem__role_name": "driver"}
                )
            ]
        ),
    ).rows["fact_binding"]

    assert {(row["trip_id"], row["join_index"]) for row in rows} == {
        ("t1", 0),
        ("t2", 0),
        ("t3", 0),
    }


def test_fk_where_on_unresolved_edge_left_to_membership_edge_resolvable(
    role_split_dir: Path,
) -> None:
    """A `via: membership` fk `where` over a property naming no collection
    is not value-checked; the edge is refused by MembershipEdgeResolvable."""
    dim_person = {
        "name": "dim_person",
        "role": "dim",
        "scd": "type1",
        "source": {"grain": "records", "kind": "person"},
        "key": ["person_id"],
        "columns": [{"name": "person_id", "from": "record_id"}],
    }
    fact_trip = {
        "name": "fact_trip",
        "role": "fact",
        "source": {"grain": "records", "kind": PAIRING},
        "key": ["trip_id"],
        "columns": [
            {"name": "trip_id", "from": "record_id"},
            {
                "name": "party_key",
                "fk": {
                    "to": "dim_person",
                    "via": "membership",
                    "property": "nope",
                    "member_field": "party",
                    "where": {"elem__role_name": "driver"},
                },
            },
        ],
    }
    with pytest.raises(
        ExportError,
        match=rf"membership 'fact_trip\.party_key' is unresolvable: kind '{PAIRING}'"
        " owns no collection 'nope' in emit",
    ):
        _resolve(role_split_dir, [dim_person, fact_trip])


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C2", "C3", "C11"}),
    reason="the sidecar's records__engine__pairing entry is removed: an owner kind "
    "without its records table is the subject",
)
def test_membership_predicate_absences_without_owner_records_table(
    tmp_path: Path,
) -> None:
    """A sidecar lacking the owner kind's records table: the membership
    grain's predicate absences are its element / member keys' only — the
    owner side reads nothing, and nothing raises."""
    write_role_split_emit(tmp_path)
    sidecar_path = tmp_path / "base.json"
    raw = json.loads(sidecar_path.read_text())
    raw["tables"] = [t for t in raw["tables"] if t["name"] != f"records__{PAIRING}"]
    sidecar_path.write_text(json.dumps(raw))
    config = DimensionalConfig.model_validate(
        dimensional_config(
            [
                membership_table(
                    "fact_binding", {"elem__nope": "x", "prop__city": "north"}
                )
            ]
        )["dimensional"]
    )
    table_decl = config.tables[0]
    with open_emit(tmp_path) as emit:
        absences = _predicate_absences(
            table_decl, emit.sidecar.table(BINDING_TABLE), emit.sidecar
        )

    assert [(a.table, a.column) for a in absences] == [(BINDING_TABLE, "elem__nope")]

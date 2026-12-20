"""Dimensional `where` keys on the membership grain and `fk.where` (row-predicates.md,
Claim 12): the grain's `elem__<f>` / `member__<f>__kind` / `member__<f>__id`
keys read the membership row; its owner keys read the owner's records row
through the selection spine and must be creation-constant
(`MembershipOwnerWhereNotConstant`); a structural membership column is
refused. A `via: membership` FK's `where` takes `member__` keys beside
`elem__` ones and still refuses an owner column.

The fixture is `_support/role_split.py`'s emit (seven trip bindings, roles
driver / rider, member `party` over `person`; trips carry a constant
`prop__city` and a tracked `prop__fare`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.corrupted_marker import mark_bundle
from _support.dimensional_export import export_dimensional_tables
from _support.notices import RecordingNoticeSink
from _support.role_split import (
    BINDING,
    BINDING_TABLE,
    PAIRING,
    dimensional_config,
    membership_table,
    write_role_split_emit,
)

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ExportError, MembershipOwnerWhereNotConstant
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The role-split emit, built once per module."""
    dest = tmp_path_factory.mktemp("role_split")
    write_role_split_emit(dest)
    return dest


def _grain_rows(
    emit_dir: Path, where: dict[str, PredicateValue]
) -> set[tuple[object, ...]]:
    """(trip, join_index, party) of every row of one membership-grain table
    narrowed by `where`."""
    rows = export_dimensional_tables(
        emit_dir, dimensional_config([membership_table("fact_binding", dict(where))])
    ).rows["fact_binding"]
    return {(row["trip_id"], row["join_index"], row["party_id"]) for row in rows}


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        (
            {"elem__role_name": "driver"},
            {("t1", 0, "d1"), ("t2", 0, "d2"), ("t3", 0, "d1")},
        ),
        ({"member__party__id": "r3"}, {("t2", 1, "r3"), ("t3", 1, "r3")}),
        (
            {"member__party__kind": "person", "member__party__id": ["r1", "r2"]},
            {("t1", 1, "r1"), ("t1", 2, "r2")},
        ),
    ],
    ids=["elem", "member-id", "member-kind-and-id"],
)
def test_membership_grain_element_and_member_keys(
    emit_dir: Path,
    where: dict[str, PredicateValue],
    expected: set[tuple[object, ...]],
) -> None:
    """Each element / member key selects exactly the membership rows whose
    own value satisfies it."""
    assert _grain_rows(emit_dir, where) == expected


def test_membership_grain_owner_constant_key_semi_joined(emit_dir: Path) -> None:
    """An owner creation-constant key is accepted and semi-joined through
    the spine: north trips' (t1, t3) bindings, AND-joined with an element
    key to their riders."""
    assert {trip for trip, *_ in _grain_rows(emit_dir, {"prop__city": "north"})} == {
        "t1",
        "t3",
    }
    assert _grain_rows(
        emit_dir, {"prop__city": "north", "elem__role_name": "rider"}
    ) == {
        ("t1", 1, "r1"),
        ("t1", 2, "r2"),
        ("t3", 1, "r3"),
    }


def test_membership_grain_owner_tracked_key_refused(emit_dir: Path) -> None:
    """An owner key whose column is tracked is refused with
    MembershipOwnerWhereNotConstant, naming the table, key and class."""
    with pytest.raises(
        MembershipOwnerWhereNotConstant,
        match="output table 'fact_binding': membership where key 'prop__fare'"
        f" reads owner column 'prop__fare' of kind '{PAIRING}', which is"
        " temporal_class: tracked",
    ):
        _grain_rows(emit_dir, {"prop__fare": "10"})


@pytest.mark.parametrize(
    "key",
    ["fork_path", "record_id", "join_index", "joined_sim_time", "left_sim_time"],
)
def test_membership_grain_structural_column_refused(emit_dir: Path, key: str) -> None:
    """A structural membership column is neither an element / member key nor
    an owner records column row selection can read."""
    with pytest.raises(
        ExportError,
        match=f"output table 'fact_binding': membership where key '{key}' is"
        " neither an element or member column",
    ):
        _grain_rows(emit_dir, {key: "0"})


@pytest.mark.parametrize(
    ("key", "table"),
    [
        ("elem__nope", BINDING_TABLE),
        ("member__other__id", BINDING_TABLE),
        ("prop__absent", f"records__{PAIRING}"),
    ],
    ids=["elem", "member-id", "owner"],
)
def test_membership_grain_key_absent_from_marked_bundle_matches_no_row(
    tmp_path: Path, key: str, table: str
) -> None:
    """On a corrupt-marked bundle an element / member key the membership
    table lacks, or an owner key the owner's records table lacks, draws one
    notice naming the table it reads, and the grain matches no row
    (Decision 25)."""
    write_role_split_emit(tmp_path)
    mark_bundle(tmp_path)
    config = ExportConfig.model_validate(
        dimensional_config(
            [membership_table("fact_binding", {"elem__role_name": "driver", key: "x"})]
        )
    )
    assert config.dimensional is not None
    sink = RecordingNoticeSink()
    with open_emit(tmp_path) as emit:
        (spec,) = build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            sink,
            None,
            election=resolve_election(emit.sidecar, config.keys),
            tables=None,
        )
        rows = emit.query(spec.sql, ())
    assert [n.code for n in sink.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]
    assert f"table '{table}': column '{key}' is named by" in sink.notices[0].message
    assert rows == []


def _trip_driver_fact(fk_where: dict[str, PredicateValue]) -> dict[str, object]:
    """A records fact over the trips whose `party_key` is a `via: membership`
    FK into `dim_person` over the binding collection, narrowed by
    `fk_where`."""
    return {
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
                    "property": BINDING,
                    "member_field": "party",
                    "where": fk_where,
                },
            },
        ],
    }


_DIM_PERSON = {
    "name": "dim_person",
    "role": "dim",
    "scd": "type1",
    "source": {"grain": "records", "kind": "person"},
    "key": ["person_id"],
    "columns": [{"name": "person_id", "from": "record_id"}],
}


def _fk_values(
    emit_dir: Path, fk_where: dict[str, PredicateValue]
) -> dict[object, object]:
    """trip -> its `party_key` under `fk_where`."""
    return export_dimensional_tables(
        emit_dir, dimensional_config([_DIM_PERSON, _trip_driver_fact(fk_where)])
    ).column("fact_trip", "trip_id", "party_key")


def test_fk_where_member_keys_accepted(emit_dir: Path) -> None:
    """`fk.where` takes `member__<f>__kind` / `__id` keys beside `elem__`:
    each trip's driver, and only d1's trips under `member__party__id: d1`."""
    drivers = {"elem__role_name": "driver", "member__party__kind": "person"}
    assert _fk_values(emit_dir, drivers) == {"t1": "d1", "t2": "d2", "t3": "d1"}
    assert _fk_values(emit_dir, {**drivers, "member__party__id": "d1"}) == {
        "t1": "d1",
        "t2": None,
        "t3": "d1",
    }


def test_fk_where_owner_column_refused(emit_dir: Path) -> None:
    """An owner records column in `fk.where` is still refused: the edge's
    predicate reads the membership row only."""
    with pytest.raises(
        ExportError,
        match="where column 'prop__city' is not an elem__ column or a"
        " member__<f>__kind / __id column",
    ):
        _fk_values(emit_dir, {"elem__role_name": "driver", "prop__city": "north"})

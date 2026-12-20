"""Source `where` keys on membership units (row-predicates.md, Claim 12): a junction's
or a membership events source's `elem__<f>`, `member__<f>__kind` and
`member__<f>__id` keys read the membership row itself, ungated; owner keys
keep the creation-constant gate and AND-join with them; a structural
membership column stays `SourceWhereColumnUnresolved`.

The fixture is `_support/role_split.py`'s emit (seven trip bindings, roles
driver / rider, member `party` over `person`).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupted_marker import mark_bundle
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.role_split import (
    BINDING_TABLE,
    BINDINGS,
    binding_ref,
    source_config,
    source_junction,
    write_role_split_emit,
)
from _support.source_export import export_source_tables

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import (
    PredicateValueOutsideDomain,
    SourceWhereColumnUnresolved,
    SourceWhereNotConstant,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    build_source_plan,
)
from fabulexa_forge.notices import MATCHES_NO_ROW, column_absent_notice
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


def _junction_rows(
    emit_dir: Path, out: Path, where: dict[str, PredicateValue]
) -> list[tuple[object, ...]]:
    """The (trip, join_index) of every row of one junction narrowed by
    `where`, delivery order."""
    config = source_config([source_junction("j", dict(where))])
    rows = export_source_tables(emit_dir, config, out).rows["j"]
    return [(row["engine__pairing_id"], row["join_index"]) for row in rows]


def _bindings(**match: object) -> list[tuple[object, ...]]:
    """The fixture's (trip, join_index) of every binding whose role / person
    equal `match`'s, fixture order."""
    return [
        (trip, join_index)
        for trip, _joined, _left, join_index, role, person in BINDINGS
        if {"role": role, "person": person}.items() >= match.items()
    ]


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        ({"elem__role_name": "driver"}, _bindings(role="driver")),
        ({"member__party__id": "r3"}, _bindings(person="r3")),
        ({"member__party__kind": "person"}, _bindings()),
        (
            {"member__party__id": {"not_in": ["d1"]}},
            [b for b in _bindings() if b not in _bindings(person="d1")],
        ),
    ],
    ids=["elem", "member-id", "member-kind", "member-id-not-in"],
)
def test_junction_element_and_member_keys_select_rows(
    emit_dir: Path,
    tmp_path: Path,
    where: dict[str, PredicateValue],
    expected: list[tuple[object, ...]],
) -> None:
    """Each element / member key selects exactly the membership rows whose
    own value satisfies it."""
    assert _junction_rows(emit_dir, tmp_path / "o.duckdb", where) == expected


def test_junction_membership_key_resolves_on_the_membership_side(
    emit_dir: Path,
) -> None:
    """An element key resolves against the membership table with
    `side="membership"`; an owner key beside it with `side="owner"`."""
    config = ExportConfig.model_validate(
        source_config(
            [source_junction("j", {"elem__role_name": "rider", "prop__city": "north"})]
        )
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        plan = build_source_plan(
            emit,
            config,
            anchor,
            resolve_election(emit.sidecar, None),
            discard_notice_sink,
        )
    (junction,) = plan.tables
    assert isinstance(junction, SourceJunctionTablePlan)
    assert [(e.key, e.side, e.sql_type) for e in junction.where] == [
        ("elem__role_name", "membership", "VARCHAR"),
        ("prop__city", "owner", "VARCHAR"),
    ]


def test_junction_element_and_owner_keys_and_join(
    emit_dir: Path, tmp_path: Path
) -> None:
    """An element key and an owner constant key AND-join: north trips' (t1,
    t3) riders only."""
    rows = _junction_rows(
        emit_dir,
        tmp_path / "o.duckdb",
        {"elem__role_name": "rider", "prop__city": "north"},
    )
    assert rows == [("t1", 1), ("t1", 2), ("t3", 1)]


def test_junction_member_kind_outside_references_kinds_refused(
    emit_dir: Path, tmp_path: Path
) -> None:
    """A `member__<f>__kind` value outside the field's `references_kinds` is
    refused with the shared domain check, at the junction's location."""
    with pytest.raises(
        PredicateValueOutsideDomain,
        match=r"source\.tables\[j\]\.where\.member__party__kind:\n  'vehicle'",
    ):
        _junction_rows(
            emit_dir, tmp_path / "o.duckdb", {"member__party__kind": "vehicle"}
        )


@pytest.mark.parametrize(
    "key",
    ["fork_path", "record_id", "join_index", "joined_sim_time", "left_sim_time"],
)
def test_junction_structural_membership_column_unresolved(
    emit_dir: Path, tmp_path: Path, key: str
) -> None:
    """A structural membership column is not a row-selection key: the mode's
    unresolved-key error."""
    with pytest.raises(
        SourceWhereColumnUnresolved,
        match=f"table 'j': where key '{key}' is not a records column of kind"
        " 'engine__pairing' that row selection can read",
    ):
        _junction_rows(emit_dir, tmp_path / "o.duckdb", {key: "0"})


@pytest.mark.parametrize("key", ["elem__nope", "member__other__id"])
def test_junction_membership_key_the_table_lacks_unresolved(
    emit_dir: Path, tmp_path: Path, key: str
) -> None:
    """An element / member key the membership table lacks is unresolved on
    an unmarked bundle, naming the membership table."""
    with pytest.raises(
        SourceWhereColumnUnresolved,
        match=f"table 'j': where key '{key}' is not a column of membership"
        f" table '{BINDING_TABLE}' that row selection can read",
    ):
        _junction_rows(emit_dir, tmp_path / "o.duckdb", {key: "x"})


@pytest.mark.parametrize("key", ["elem__nope", "member__other__id"])
def test_junction_membership_key_absent_from_marked_bundle_matches_no_row(
    tmp_path: Path, key: str
) -> None:
    """On a corrupt-marked bundle an element / member key the membership
    table lacks draws one notice naming the membership table, and the
    junction's predicate matches no row (Decision 25)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_role_split_emit(emit_dir)
    mark_bundle(emit_dir)
    sink = RecordingNoticeSink()
    config = source_config(
        [source_junction("j", {"elem__role_name": "driver", key: "x"})]
    )
    out = tmp_path / "o.duckdb"
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        export_source(
            emit, ExportConfig.model_validate(config), out, "duckdb", anchor, sink, None
        )
    assert sink.notices == [
        column_absent_notice(BINDING_TABLE, key, "table 'j' (where)", MATCHES_NO_ROW)
    ]
    with duckdb.connect(str(out), read_only=True) as conn:
        assert conn.execute('SELECT count(*) FROM "j"').fetchall() == [(0,)]


def test_junction_owner_tracked_key_refused(emit_dir: Path, tmp_path: Path) -> None:
    """An owner tracked key beside an element key is still refused
    not-constant."""
    with pytest.raises(SourceWhereNotConstant, match="temporal_class: tracked"):
        _junction_rows(
            emit_dir,
            tmp_path / "o.duckdb",
            {"elem__role_name": "driver", "prop__fare": "10"},
        )


def test_membership_events_source_narrows_its_join_and_leave_events(
    emit_dir: Path, tmp_path: Path
) -> None:
    """A membership events source's element key keeps the drivers' join
    (`create`) and leave (`destroy`) events only: three joins and d1's
    leave from t1."""
    events = {
        "name": "log",
        "sources": [
            {
                "membership": binding_ref(),
                "item_type": "binding",
                "where": {"elem__role_name": "driver"},
            }
        ],
    }
    rows = export_source_tables(
        emit_dir, source_config([], events), tmp_path / "o.duckdb"
    ).rows["log"]
    assert [
        (row["item_id"], row["event"], json.loads(str(row["changes"]))["party_id"])
        for row in rows
    ] == [
        ("t1", "create", [None, "d1"]),
        ("t2", "create", [None, "d2"]),
        ("t3", "create", [None, "d1"]),
        ("t1", "destroy", ["d1", None]),
    ]

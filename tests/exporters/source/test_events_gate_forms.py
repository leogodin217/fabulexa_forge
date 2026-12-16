"""The events-source disjointness gate's form rule (Claim 36, selection-spine.md).

Two events sources over one item space must not both audit one record at one
instant; their entries on a common `where` column are disjoint exactly when
two positives share no typed element (NULL included), a positive's every
element is in a `not_in`'s, and never for two `not_in`s. The doc's four pairs
and the pre-grammar pairs (scalars and lists without null, whose verdicts the
rule must not change) build a source plan over the predicate fixture emit
(`_support.predicate_emit`): a disjoint pair loads, an overlapping one raises
`SourceEventSourceOverlap`.

Two records sources of one kind are also disjoint through a common `state`
lifecycle whose two entries are disjoint by the same rule (Claim 20), over
the ward world (`_support.ward_world.write_ward_emit`:
`patient` runs `visit`, arrived / treated / discharged).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import structural_row
from _support.notices import discard_notice_sink
from _support.predicate_emit import PATIENT, write_predicate_emit
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from _support.ward_world import WARD_KIND, write_ward_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import SourceEventSourceOverlap
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean predicate fixture emit."""
    return write_predicate_emit(tmp_path_factory.mktemp("gate_forms"))


def plan_events(emit_dir: Path, column: str, a: object, b: object) -> None:
    """Build the source plan of one event log over two patient sources whose
    `where` on `column` is `a` and `b`.

    Args:
        emit_dir: The fixture emit.
        column: The common `where` column.
        a: The first source's value.
        b: The second source's value.
    """
    plan_sources(
        emit_dir,
        {"kind": PATIENT, "item_type": "a", "where": {column: a}},
        {"kind": PATIENT, "item_type": "b", "where": {column: b}},
    )


def plan_sources(emit_dir: Path, *sources: object) -> None:
    """Build the source plan of one event log over `sources`, as an author
    writes them.

    Args:
        emit_dir: The fixture emit.
        sources: The sources' declarations, in declaration order.
    """
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "source",
            "source": {"events": {"name": "log", "sources": list(sources)}},
        }
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None, "the fixture declares a runtime block"
        build_source_plan(
            emit,
            config,
            anchor,
            resolve_election(emit.sidecar, None),
            discard_notice_sink,
        )


_DOC_PAIRS = [
    pytest.param(
        ["north", None], ["south", None], False, id="lists-sharing-null-overlap"
    ),
    pytest.param({"not_in": ["north"]}, ["south"], False, id="not_in-admits-it"),
    pytest.param(["north"], {"not_in": ["north", None]}, True, id="own-complement"),
    pytest.param({"not_in": "north"}, {"not_in": "south"}, False, id="two-not_ins"),
]
"""The doc's four pairs on `prop__ward`: (a, b, disjoint)."""

_FORM_PAIRS = [
    pytest.param("north", {"not_in": "north"}, True, id="scalar-own-complement"),
    pytest.param({"not_in": ["south"]}, ["south", None], False, id="not_in-null"),
    pytest.param({"not_in": [None]}, [None], True, id="null-complement"),
    pytest.param(["north", "south"], {"not_in": ["north"]}, False, id="partly-in"),
]
"""Further pairs the form rule decides on `prop__ward`."""


@pytest.mark.parametrize(("a", "b", "disjoint"), [*_DOC_PAIRS, *_FORM_PAIRS])
def test_form_rule_decides_the_gate(
    emit_dir: Path, a: object, b: object, disjoint: bool
) -> None:
    """A disjoint pair loads, an overlapping one is refused — in either
    order."""
    for first, second in ((a, b), (b, a)):
        if disjoint:
            plan_events(emit_dir, "prop__ward", first, second)
        else:
            with pytest.raises(
                SourceEventSourceOverlap,
                match="selections do not establish disjointness",
            ):
                plan_events(emit_dir, "prop__ward", first, second)


_PRE_GRAMMAR_PAIRS = [
    pytest.param("prop__ward", "north", "south", True, id="scalars-differ"),
    pytest.param("prop__ward", "north", "north", False, id="scalars-equal"),
    pytest.param("prop__ward", ["north"], ["south"], True, id="lists-differ"),
    pytest.param(
        "prop__ward", ["north", "south"], ["south"], False, id="lists-intersect"
    ),
    pytest.param("prop__ward", "north", ["south", "east"], True, id="scalar-list"),
    pytest.param("prop__score", "5", "9", True, id="bigint-differ"),
    pytest.param("prop__score", "5", "05", False, id="bigint-one-typed-value"),
]
"""Scalars and lists without null, the only forms before the grammar grew:
(column, a, b, disjoint) — today's typed-set verdicts, carried over from
`test_where_plan.py`'s disjointness cases."""


@pytest.mark.parametrize(("column", "a", "b", "disjoint"), _PRE_GRAMMAR_PAIRS)
def test_pre_grammar_pairs_keep_their_verdict(
    emit_dir: Path, column: str, a: object, b: object, disjoint: bool
) -> None:
    """Scalars and lists without null: the gate's verdict is the typed-set
    comparison's."""
    if disjoint:
        plan_events(emit_dir, column, a, b)
    else:
        with pytest.raises(SourceEventSourceOverlap):
            plan_events(emit_dir, column, a, b)


# ---------------------------------------------------------------------------
# `state` entries on a common lifecycle (Claim 20)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ward_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ward world, written once per module."""
    return write_ward_emit(tmp_path_factory.mktemp("ward"))


_ORIGIN = "arrives:walk_in"
"""The ward world's one origin id: every patient's `origin`."""


def _ward_source(item_type: str, **selection: object) -> dict[str, object]:
    """A records events source over the ward kind with `selection` (`state`
    / `where`) as an author writes it."""
    return {"kind": WARD_KIND, "item_type": item_type, **selection}


_STATE_PAIRS = [
    pytest.param(
        {"state": {"visit": ["arrived"]}},
        {"state": {"visit": {"not_in": ["arrived"]}}},
        True,
        id="value-and-its-complement",
    ),
    pytest.param(
        {"state": {"visit": ["arrived"]}},
        {"state": {"visit": ["treated", "discharged"]}},
        True,
        id="positives-sharing-none",
    ),
    pytest.param(
        {"state": {"visit": {"not_in": ["arrived"]}}},
        {"state": {"visit": {"not_in": ["treated"]}}},
        False,
        id="two-not_ins",
    ),
    pytest.param(
        {"state": {"visit": ["arrived", None]}},
        {"state": {"visit": ["treated", None]}},
        False,
        id="lists-sharing-null",
    ),
    pytest.param(
        {"state": {"visit": ["arrived"]}},
        {"state": {"billing": ["open"]}},
        False,
        id="no-common-lifecycle",
    ),
    pytest.param(
        {"state": {"visit": ["arrived"], "billing": ["open"]}},
        {"state": {"visit": {"not_in": ["arrived"]}, "billing": ["open"]}},
        True,
        id="one-common-lifecycle-disjoint",
    ),
    pytest.param(
        {"where": {"origin": _ORIGIN}, "state": {"visit": ["arrived"]}},
        {"where": {"origin": {"not_in": [_ORIGIN]}}, "state": {"visit": ["arrived"]}},
        True,
        id="disjoint-where-overlapping-state",
    ),
]
"""(a's selection, b's selection, disjoint) over the ward kind."""


@pytest.mark.parametrize(("a", "b", "disjoint"), _STATE_PAIRS)
def test_state_entries_decide_the_gate(
    ward_emit: Path,
    a: dict[str, object],
    b: dict[str, object],
    disjoint: bool,
) -> None:
    """Two records sources of one kind pass when a common `where` column or
    a common `state` lifecycle carries disjoint entries, and are refused,
    naming both sources and both readings, otherwise — in either order."""
    for first, second in ((a, b), (b, a)):
        sources = (_ward_source("a", **first), _ward_source("b", **second))
        if disjoint:
            plan_sources(ward_emit, *sources)
        else:
            with pytest.raises(SourceEventSourceOverlap) as excinfo:
                plan_sources(ward_emit, *sources)
            assert str(excinfo.value) == (
                "events: sources #1 and #2 overlap on population"
                f" '{WARD_KIND}'; selections"
                " do not establish disjointness: no common `where` column and no"
                " common `state` lifecycle carries disjoint entries"
            )


def test_overlap_refusal_names_the_overlapping_pair(ward_emit: Path) -> None:
    """Of three sources where only #1 and #3 overlap, the refusal names
    those two by declaration number."""
    sources = (
        _ward_source("a", state={"visit": ["arrived"]}),
        _ward_source("b", state={"visit": ["treated"]}),
        _ward_source("c", state={"visit": ["arrived", "discharged"]}),
    )

    with pytest.raises(SourceEventSourceOverlap, match=r"^events: sources #1 and #3 "):
        plan_sources(ward_emit, *sources)


@pytest.fixture(scope="module")
def zoned_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One `item` with a constant `seen` TIMESTAMPTZ, on a Berlin clock."""
    dest = tmp_path_factory.mktemp("zoned")
    row = structural_row("i0", 0, 0, 0, "listed", None)
    row["prop__seen"] = "2024-01-04 23:00:00+00"
    seen = prop_column(
        "prop__seen",
        "TIMESTAMP WITH TIME ZONE",
        history_tracked=False,
        temporal_class="constant",
    )
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(seen,),
    )
    write_emit(
        dest,
        types=(item,),
        lifecycles=(),
        engine_kinds=(),
        rows={"records__item": [row], "history": []},
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 1, "replication": ""}
        ],
        extra={
            "runtime": {
                "timezone": "Europe/Berlin",
                "start_datetime": "2024-01-01T00:00:00+01:00",
            }
        },
    )
    return dest


@pytest.mark.parametrize(
    ("with_offset", "disjoint"),
    [
        pytest.param("2024-01-04 23:00:00+00", False, id="one-instant"),
        pytest.param("2024-01-05 00:00:00+00", True, id="two-instants"),
    ],
)
def test_gate_reads_a_zoned_element_in_the_anchors_zone(
    zoned_emit: Path, with_offset: str, disjoint: bool
) -> None:
    """Midnight without an offset is Berlin's, as the selection reads it: the
    same instant as 23:00 UTC the day before, another than midnight UTC."""
    sources = [
        {"kind": "item", "where": {"prop__seen": element}}
        for element in ("2024-01-05 00:00:00", with_offset)
    ]
    if disjoint:
        plan_sources(zoned_emit, *sources)
    else:
        with pytest.raises(SourceEventSourceOverlap):
            plan_sources(zoned_emit, *sources)

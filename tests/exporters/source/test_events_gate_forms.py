"""The events-source disjointness gate's form rule (Claim 36, design doc § 6).

Two events sources over one item space must not both audit one record at one
instant; their entries on a common `where` column are disjoint exactly when
two positives share no typed element (NULL included), a positive's every
element is in a `not_in`'s, and never for two `not_in`s. The doc's four pairs
and the pre-grammar pairs (scalars and lists without null, whose verdicts the
rule must not change) build a source plan over the predicate fixture emit
(`_support.predicate_emit`): a disjoint pair loads, an overlapping one raises
`SourceEventSourceOverlap`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.predicate_emit import PATIENT, write_predicate_emit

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
    config = ExportConfig.model_validate(
        {
            "mode": "source",
            "source": {
                "events": {
                    "name": "log",
                    "sources": [
                        {"kind": PATIENT, "item_type": "a", "where": {column: a}},
                        {"kind": PATIENT, "item_type": "b", "where": {column: b}},
                    ],
                }
            },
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

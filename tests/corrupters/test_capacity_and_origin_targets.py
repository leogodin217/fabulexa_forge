"""Corrupt acts on the gated-capacity and `rate_per` origin surfaces.

`prop__capacity__open` is a never-NULL BOOLEAN capacity column like
`prop__capacity__retiring`, but tracked like `prop__capacity__allocated`:
nulling it breaks the same contract rule as nulling `retiring`, and its
whole declaration is `allocated`'s, compared declaration to declaration. A
`rate_per` child's origin group is keyed by its link, so moving a trip onto a
sibling's rider and number declares C19. Each world is
`_support.capacity_origin_worlds`'.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from _support.capacity_origin_worlds import write_gated_world, write_rate_per_world

from fabulexa_forge.config.models import Amount, MispointReference, Target
from fabulexa_forge.corrupters.impact.contract_rules import contract_rules_broken
from fabulexa_forge.corrupters.impact.drafts import ContractRule
from fabulexa_forge.reader.emit import open_emit

from ._claims import corrupt_and_validate, null_every
from .impact._working import Working, draft

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_SERVER = "records__server"


def _rules_broken_by_null(
    emit_dir: Path, column: str
) -> Mapping[int, tuple[ContractRule, ...]]:
    """`contract_rules_broken` for one draft nulling s01's `column`."""
    with open_emit(emit_dir) as emit:
        working = Working(emit)
        try:
            act = working.write(_SERVER, {"record_id": "s01"}, column, None)
            return contract_rules_broken(working.scope(draft(act)))
        finally:
            working.close()


def _declaration(defect: dict[str, Any]) -> dict[str, Any]:
    """A defect's declaration apart from the column it names: its class,
    rule, impact, contract rules and row (the defect id hashes the column, so it goes too)."""
    location = {k: v for k, v in defect["location"].items() if k != "column"}
    return {
        "class": defect["class"],
        "rule": defect["rule"],
        "impact": defect["impact"],
        "contract_rules": defect.get("contract_rules"),
        "location": location,
    }


def _null_declarations(tmp_path: Path, column: str) -> list[dict[str, Any]]:
    """The declarations of `null_cells` on every server's `column`."""
    corrupted = corrupt_and_validate(
        tmp_path / column, write_gated_world, null_every(_SERVER, column)
    )
    return [_declaration(defect) for defect in corrupted.defects]


def test_null_open_breaks_the_contract_rules_null_retiring_breaks(
    tmp_path: Path,
) -> None:
    """Nulling s01's open cell breaks the never-NULL engine column rule and,
    the column being `required`, the declared-value rule, exactly as nulling its retiring cell does."""
    write_gated_world(tmp_path)

    broken = {
        0: (
            ContractRule.DECLARED_VALUE_HOLDS,
            ContractRule.ENGINE_COLUMN_HOLDS_TYPE,
        )
    }
    assert _rules_broken_by_null(tmp_path, "prop__capacity__open") == broken
    assert _rules_broken_by_null(tmp_path, "prop__capacity__retiring") == broken


def test_null_open_declares_as_null_allocated(tmp_path: Path) -> None:
    """`null_cells` on every server's open cell declares what the same act
    on `prop__capacity__allocated` (tracked, never-NULL) declares."""
    (tmp_path / "prop__capacity__open").mkdir()
    (tmp_path / "prop__capacity__allocated").mkdir()

    assert _null_declarations(tmp_path, "prop__capacity__open") == (
        _null_declarations(tmp_path, "prop__capacity__allocated")
    )


def test_trip_moved_onto_a_siblings_rider_declares_c19(tmp_path: Path) -> None:
    """t02 (rider B's trip 0) mispointed to rider A repeats t01's origin
    group (`rate_per:trip_requests`, 0, ra): the act declares C19 and the
    output fails C19 alone."""
    mispoint = MispointReference(
        kind="mispoint_reference",
        target=Target(
            table="records__trip", columns=["prop__rider"], where={"record_id": "t02"}
        ),
        amount=Amount(rate=1.0),
    )

    corrupted = corrupt_and_validate(tmp_path, write_rate_per_world, mispoint)

    assert corrupted.impacts == [["C19"]]
    assert corrupted.failing == {"C19"}

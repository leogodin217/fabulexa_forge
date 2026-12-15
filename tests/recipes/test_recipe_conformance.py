"""Conformance gate for the recipe worlds.

Asserts that each world's emit opens through `open_emit` and passes every
conformance check C1–C20 (C14 is vacant) with nothing skipped, so that recipe
tests always run against a base layer that meets the contract.

Exporters are specified to receive conformant emits; only corrupters are
permitted to break conformance (C6/C7). A failing conformance gate here means
the world's fixture itself has drifted out of contract and must be fixed before any
recipe result can be trusted.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

from ._harness import WORLD_BUILDERS, RecipeWorld
from ._recipe_fixture import DAY, HOUR


@pytest.mark.parametrize("world", WORLD_BUILDERS)
def test_recipe_world_passes_all_conformance_checks(
    world: RecipeWorld, recipe_emit_dirs: dict[RecipeWorld, Path]
) -> None:
    """Each recipe world's emit passes C1–C20 with no failures and no skips."""
    with open_emit(recipe_emit_dirs[world]) as emit:
        report = validate(emit)

    failures = [r for r in report.results if not r.passed]
    assert not failures, (
        f"The {world} world failed conformance checks — it is out of contract.\n"
        + "\n".join(f"  {r.check}: {'; '.join(r.messages)}" for r in failures)
    )
    skipped = [r for r in report.results if r.skips]
    assert not skipped, (
        f"A conformance check left part of the {world} world unexamined.\n"
        + "\n".join(f"  {r.check}: {'; '.join(r.skips)}" for r in skipped)
    )


def test_claim_41_extended_bed_world_has_21_history_rows_and_3_team_holders(
    recipe_emit_dir: Path,
) -> None:
    """Claim 41: the bed world with `team.prop__headcount` and t002's split
    hold passes C1–C20 and carries 21 `history` rows -- headcount's three
    among them -- and 3 team holders, s001 held twice by t002 at `join_index`
    0 and 1."""
    with open_emit(recipe_emit_dir) as emit:
        report = validate(emit)
        headcount = emit.query_typed(
            "SELECT record_id, sim_time, value FROM history"
            " WHERE kind = 'team' AND property = 'headcount'"
            " ORDER BY record_id, sim_time",
            (),
        ).data.to_pylist()
        history_rows = emit.query_typed("SELECT COUNT(*) AS n FROM history", ()).data
        holders = emit.query_typed(
            "SELECT record_id, join_index, joined_sim_time, left_sim_time,"
            " member__subject__id"
            f" FROM {quote_identifier('membership__team__capacity__holders')}"
            " ORDER BY record_id, join_index",
            (),
        ).data.to_pylist()

    assert report.ok
    assert history_rows.column("n")[0].as_py() == 21
    assert headcount == [
        {"record_id": "t001", "sim_time": DAY, "value": "4"},
        {"record_id": "t001", "sim_time": 2 * DAY, "value": "6"},
        {"record_id": "t002", "sim_time": 2 * DAY, "value": "3"},
    ]
    assert [
        (row["record_id"], row["join_index"], row["member__subject__id"])
        for row in holders
    ] == [("t001", 0, "s002"), ("t002", 0, "s001"), ("t002", 1, "s001")]
    assert [(row["joined_sim_time"], row["left_sim_time"]) for row in holders[1:]] == [
        (2 * DAY, 2 * DAY + 12 * HOUR),
        (2 * DAY + 18 * HOUR, 3 * DAY),
    ]


def test_pathway_world_history_holds_its_timeline_and_creation_rows(
    recipe_emit_dirs: dict[RecipeWorld, Path],
) -> None:
    """The pathway world's `history` holds 32 rows, and a lifecycle a patient
    has not started opens at the patient's creation as state NULL, run 0."""
    with open_emit(recipe_emit_dirs["pathway"]) as emit:
        history_rows = emit.query_typed("SELECT COUNT(*) AS n FROM history", ()).data
        bobs_stay = emit.query_typed(
            "SELECT property, sim_time, value FROM history"
            " WHERE record_id = 'p002' AND property LIKE '%inpatient_stay'"
            " ORDER BY property",
            (),
        ).data.to_pylist()

    assert history_rows.column("n")[0].as_py() == 32
    arrival = DAY + 12 * HOUR
    assert bobs_stay == [
        {"property": "run__inpatient_stay", "sim_time": arrival, "value": "0"},
        {"property": "state__inpatient_stay", "sim_time": arrival, "value": None},
    ]

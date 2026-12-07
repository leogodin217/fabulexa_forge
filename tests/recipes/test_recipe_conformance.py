"""Conformance gate for the shared recipe fixture.

Asserts that the fixture emit opens through `open_emit` and passes every
conformance check C1–C20 (C14 is vacant) with nothing skipped, so that recipe
tests always run against a base layer that meets the contract.

Exporters are specified to receive conformant emits; only corrupters are
permitted to break conformance (C6/C7). A failing conformance gate here means
the fixture itself has drifted out of contract and must be fixed before any
recipe result can be trusted.
"""

from __future__ import annotations

from pathlib import Path

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

from ._recipe_fixture import DAY, HOUR


def test_recipe_fixture_passes_all_conformance_checks(
    recipe_emit_dir: Path,
) -> None:
    """The shared recipe fixture emit passes C1–C20 with no failures and no skips."""
    with open_emit(recipe_emit_dir) as emit:
        report = validate(emit)

    failures = [r for r in report.results if not r.passed]
    assert not failures, (
        "Recipe fixture failed conformance checks — the fixture is out of contract.\n"
        + "\n".join(f"  {r.check}: {'; '.join(r.messages)}" for r in failures)
    )
    skipped = [r for r in report.results if r.skips]
    assert not skipped, (
        "A conformance check left part of the recipe fixture unexamined.\n"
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
        headcount = emit.query_arrow(
            "SELECT record_id, sim_time, value FROM history"
            " WHERE kind = 'team' AND property = 'headcount'"
            " ORDER BY record_id, sim_time",
            (),
        ).to_pylist()
        history_rows = emit.query_arrow("SELECT COUNT(*) AS n FROM history", ())
        holders = emit.query_arrow(
            "SELECT record_id, join_index, joined_sim_time, left_sim_time,"
            " member__subject__id"
            f" FROM {quote_identifier('membership__team__capacity__holders')}"
            " ORDER BY record_id, join_index",
            (),
        ).to_pylist()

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

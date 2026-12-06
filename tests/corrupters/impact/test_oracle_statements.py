"""Claim 5: each oracle issues a fixed statement set, whatever the draft count.

Through a counting proxy around the working connection, every oracle issues
as many statements resolving 1 draft as 1,000 drafts, and none when no act
reaches its read set. The synthetic emit has one tracked, enum-domained,
pinned kind (`item`, 1,000 records with their genesis rows) beside `tag`,
whose one untracked cell no oracle reads. C10 reads membership rows, which
the synthetic emit lacks: it is counted on the spanning fixture's holders.
C9 reads in Arrow and issues no statement at all.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)

from fabulexa_forge.corrupters.impact.oracles_rows import C10Oracle
from fabulexa_forge.reader.emit import open_emit

from ._working import ORACLES, StatementCounter, Working, draft, probe

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import duckdb

    from fabulexa_forge.corrupters.impact.drafts import CheckOracle, DefectDraft

_SCALE = 1000
_ARROW_ONLY = frozenset({"C9"})
"""Oracles reading in Arrow, with no statement."""
_NO_MEMBERSHIP = frozenset({"C10"})
"""Oracles whose read set the synthetic emit does not carry."""


def _scale_types() -> tuple[TypeDecl, TypeDecl]:
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )
    tag = TypeDecl(
        name="tag",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__label",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    return item, tag


def build_scale_emit(dest: Path) -> None:
    """`_SCALE` tracked `item` records, `i0000` pinned, `status` enum-domained;
    one `tag` record with an untracked `label`."""
    ids = [f"i{n:04d}" for n in range(_SCALE)]
    write_emit(
        dest,
        types=_scale_types(),
        rows={
            "records__item": [
                {**structural_row(rid, n, 0, 0, "listed", None), "prop__status": "open"}
                for n, rid in enumerate(ids)
            ],
            "records__tag": [
                {**structural_row("t0", 0, 0, 0, "listed", None), "prop__label": "x"}
            ],
            "history": [history_row("item", rid, "status", 0, "open") for rid in ids],
        },
        extra={
            "pinned_ids": {"item": {"first": ids[0]}},
            "enum_domains": {"item": {"status": enum_options("open", "closed")}},
        },
    )


def _counted(opened: Working) -> StatementCounter:
    """Swap a counting proxy in for the working connection."""
    counter = StatementCounter(opened.state.connection)
    opened.state.connection = cast("duckdb.DuckDBPyConnection", counter)
    return counter


@pytest.fixture(scope="module")
def scale_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("impact_scale")
    build_scale_emit(dest)
    return dest


@pytest.fixture
def scale(scale_dir: Path) -> Iterator[tuple[Working, StatementCounter]]:
    """The synthetic emit's working set, its connection counted."""
    with open_emit(scale_dir) as emit:
        opened = Working(emit)
        counter = _counted(opened)
        try:
            yield opened, counter
        finally:
            opened.close()


def _scale_drafts(opened: Working) -> tuple[DefectDraft, ...]:
    """Draft `n` writes record `n`'s status, active and record_id cells and
    its genesis row's value, each back unchanged."""
    records: list[dict[str, object]] = opened.state.tables[
        "records__item"
    ].data.to_pylist()
    history: list[dict[str, object]] = opened.state.tables["history"].data.to_pylist()
    return tuple(
        draft(
            *(
                act
                for column in ("prop__status", "active", "record_id")
                for act in probe("records__item", record, column).acts
            ),
            *probe("history", genesis, "value").acts,
        )
        for record, genesis in zip(records, history, strict=True)
    )


def _statements(
    oracle: CheckOracle,
    opened: Working,
    counter: StatementCounter,
    drafts: tuple[DefectDraft, ...],
) -> int:
    counter.count = 0
    oracle.declaring_drafts(opened.scope(*drafts))
    return counter.count


@pytest.mark.parametrize("oracle", ORACLES, ids=lambda o: o.code)
def test_statements_equal_for_one_and_many_drafts(
    scale: tuple[Working, StatementCounter], oracle: CheckOracle
) -> None:
    """1 draft and 1,000 drafts issue the same number of statements; a
    statement-reading oracle whose read set the emit carries issues some."""
    opened, counter = scale
    drafts = _scale_drafts(opened)

    at_one = _statements(oracle, opened, counter, drafts[:1])
    at_many = _statements(oracle, opened, counter, drafts)

    assert at_one == at_many
    assert (at_one > 0) == (oracle.code not in _ARROW_ONLY | _NO_MEMBERSHIP)


@pytest.mark.parametrize("oracle", ORACLES, ids=lambda o: o.code)
def test_no_statement_when_no_act_reaches_the_read_set(
    scale: tuple[Working, StatementCounter], oracle: CheckOracle
) -> None:
    """A draft writing only `tag`'s untracked label issues no statement."""
    opened, counter = scale
    tag = opened.row("records__tag", {"record_id": "t0"})

    assert (
        _statements(
            oracle, opened, counter, (probe("records__tag", tag, "prop__label"),)
        )
        == 0
    )


def test_c10_statements_equal_for_one_and_many_drafts(working: Working) -> None:
    """On the spanning holders, 1 draft and 1,000 drafts (cycling over the
    rows' timing cells) issue the same, non-zero number of statements."""
    counter = _counted(working)
    rows: list[dict[str, object]] = working.state.tables[
        "membership__ward__capacity__holders"
    ].data.to_pylist()
    drafts = tuple(
        probe(
            "membership__ward__capacity__holders", rows[n % len(rows)], "left_sim_time"
        )
        for n in range(_SCALE)
    )

    at_one = _statements(C10Oracle(), working, counter, drafts[:1])
    at_many = _statements(C10Oracle(), working, counter, drafts)

    assert at_one == at_many > 0

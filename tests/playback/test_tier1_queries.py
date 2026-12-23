"""What tier 1's event statements read (playback.md § Canonical total order).

A spy on `Emit.query_batches` and `Emit.query` records every statement a play
runs; each answer statement's columns are read back through
`Emit.query_typed` at `LIMIT 0`.

- On a conformant emit no batch statement joins `copy_rank`: the no-repeat
  path reads the plain fold (playback.md: the copy order is computed only
  where a `record_id` repeats). On `CONFLICTING_K01_ROW` exactly the repeated
  kind's (`customer`) statement does. Guards against: every statement reading
  the copy-ranked fold.
- The record answer carries `record_index` / `origin` / `origin_number` as
  VARCHAR payload, never as outermost sort keys; the membership answer carries
  `join_index` as one BIGINT payload column and as its sort component right
  after `record_id`, before the field tail.
- The record `seq` count statement carries no `prop__` and no identity column
  (playback.md § Canonical total order). Guards against: the count read over
  the answer's fold.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partialmethod
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.spanning import CONFLICTING_K01_ROW, write_spanning

from exporters.streaming._helpers import HOLDERS
from fabulexa_forge.derivations import (
    COPY_RANK_COLUMN,
    JOIN_INDEX_COLUMN,
    RECORD_IDENTITY_COLUMNS,
)
from fabulexa_forge.playback import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
)
from fabulexa_forge.reader.emit import Emit
from fabulexa_forge.reader.records_columns import PROP_PREFIX

from ._golden_cases import EVERY_ATOM, FIXTURES, GoldenCase, case_selection

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from ._golden_cases import GoldenFixture

_Statement = tuple[str, tuple[object, ...]]

_COUNT_HEAD = "SELECT count(*) FROM ("
_COUNT_TAIL = ') AS "_atom"'
"""The seq count's wrapper around its fold."""

_OUTERMOST_ORDER = " ORDER BY "
"""Tier 1 states each answer's order last, at its outermost SELECT."""


@dataclass
class StatementSpy:
    """Every statement `Emit.query_batches` and `Emit.query` ran."""

    batches: list[_Statement] = field(default_factory=list)
    queries: list[_Statement] = field(default_factory=list)


def spied_query(
    self: Emit,
    spy: StatementSpy,
    query: Callable[[Emit, str, tuple[object, ...]], list[tuple[object, ...]]],
    sql: str,
    parameters: tuple[object, ...],
) -> list[tuple[object, ...]]:
    """`Emit.query`, recording the statement."""
    spy.queries.append((sql, parameters))
    return query(self, sql, parameters)


def spied_query_batches(
    self: Emit,
    spy: StatementSpy,
    query_batches: Callable[
        [Emit, str, tuple[object, ...], int], Iterator[list[tuple[object, ...]]]
    ],
    sql: str,
    parameters: tuple[object, ...],
    batch_rows: int,
) -> Iterator[list[tuple[object, ...]]]:
    """`Emit.query_batches`, recording the statement and its parameters."""
    spy.batches.append((sql, parameters))
    return query_batches(self, sql, parameters, batch_rows)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> StatementSpy:
    """Spy on Emit.query and Emit.query_batches, passing every answer through."""
    recorded = StatementSpy()
    monkeypatch.setattr(Emit, "query", partialmethod(spied_query, recorded, Emit.query))
    monkeypatch.setattr(
        Emit,
        "query_batches",
        partialmethod(spied_query_batches, recorded, Emit.query_batches),
    )
    return recorded


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean spanning fixture (conformant)."""
    emit_dir = tmp_path_factory.mktemp("spanning")
    write_spanning(emit_dir, None)
    return emit_dir


def _record_atom(kind: str) -> PlaybackSelection:
    """One full-property record atom over `kind`."""
    return PlaybackSelection(
        records=(RecordAtomSelection(kind=kind, properties=None, record_ids=None),),
        memberships=(),
    )


def play(
    emit_dir: Path,
    selection: PlaybackSelection,
    start_sim_time: int | None = None,
) -> None:
    """Play events(start, None) to its end."""
    with open_emit(emit_dir) as emit:
        playback = open_playback(emit, selection, None, discard_notice_sink)
        for _event in playback.events(start_sim_time, None):
            pass


def relation_columns(
    emit_dir: Path, sql: str, parameters: tuple[object, ...]
) -> dict[str, str]:
    """A relation's columns, name -> Arrow type, read at LIMIT 0."""
    with open_emit(emit_dir) as emit:
        schema = emit.query_typed(
            f'SELECT * FROM ({sql}) AS "_q" LIMIT 0', parameters
        ).data.schema
    return {name: str(schema.field(name).type) for name in schema.names}


def _order_terms(sql: str) -> str:
    """The text of the statement's outermost ORDER BY."""
    head, separator, order = sql.rpartition(_OUTERMOST_ORDER)
    assert separator, sql
    assert head
    return order


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f.name)
def test_conformant_emit_joins_no_copy_rank(
    spy: StatementSpy, tmp_path: Path, fixture: GoldenFixture
) -> None:
    """Every atom of a conformant emit reads its plain fold."""
    emit_dir = fixture.build(tmp_path / fixture.name)
    with open_emit(emit_dir) as emit:
        playback = open_playback(
            emit,
            case_selection(GoldenCase(fixture, EVERY_ATOM), emit.sidecar),
            None,
            discard_notice_sink,
        )
        assert sum(1 for _event in playback.events(None, None))
    assert spy.batches
    for sql, _params in spy.batches:
        assert COPY_RANK_COLUMN not in sql


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C2", "C17", "C23"}),
    reason="CONFLICTING_K01_ROW repeats customer record_id k01: the copy-rank path "
    "under test exists only where a record_id repeats",
)
@pytest.mark.parametrize(
    "kind", ["customer", "courier", "order", "engine__queue", "parcel"]
)
def test_only_the_repeated_kind_joins_copy_rank(
    spy: StatementSpy, tmp_path: Path, kind: str
) -> None:
    """On CONFLICTING_K01_ROW customer repeats k01: its statement orders by
    copy_rank; every other kind's reads its plain fold. The emit is built per
    test so each case's sweep sees its own defective emit."""
    write_spanning(tmp_path, CONFLICTING_K01_ROW)
    play(tmp_path, _record_atom(kind))
    ((sql, _params),) = spy.batches
    assert (COPY_RANK_COLUMN in _order_terms(sql)) == (kind == "customer")
    assert (COPY_RANK_COLUMN in sql) == (kind == "customer")


def test_record_answer_carries_identity_as_varchar_payload(
    spy: StatementSpy, spanning_dir: Path
) -> None:
    """The order answer reads the three identity columns as VARCHAR and sorts
    by none of them."""
    play(spanning_dir, _record_atom("order"))
    ((sql, params),) = spy.batches
    columns = relation_columns(spanning_dir, sql, params)
    assert {name: columns[name] for name in RECORD_IDENTITY_COLUMNS} == dict.fromkeys(
        RECORD_IDENTITY_COLUMNS, "string"
    )
    order = _order_terms(sql)
    for name in RECORD_IDENTITY_COLUMNS:
        assert f'"{name}"' not in order


def test_membership_answer_orders_by_join_index_after_record_id(
    spy: StatementSpy, spanning_dir: Path
) -> None:
    """courier.capacity__holders' answer reads one BIGINT join_index and
    orders by it right after record_id, before the field tail."""
    selection = PlaybackSelection(
        records=(),
        memberships=(
            MembershipAtomSelection(
                owner_kind="courier",
                property_name=HOLDERS,
                fields=None,
                owner_record_ids=None,
            ),
        ),
    )
    play(spanning_dir, selection)
    ((sql, params),) = spy.batches
    columns = relation_columns(spanning_dir, sql, params)
    assert columns[JOIN_INDEX_COLUMN] == "int64"
    order = _order_terms(sql)
    terms = order.split(", ")
    assert terms[terms.index('"record_id"') + 1] == f'"{JOIN_INDEX_COLUMN}"'
    assert terms[-1].startswith("CAST(")
    assert order.count(JOIN_INDEX_COLUMN) == 1


def test_seq_count_statement_carries_no_property_or_identity(
    spy: StatementSpy, spanning_dir: Path
) -> None:
    """events(30, None) on order counts its events before 30 over a fold with
    no after-image — no prop__ column, no identity column — while the answer's
    fold carries both."""
    play(spanning_dir, _record_atom("order"), start_sim_time=30)
    counts = [sql for sql, _params in spy.queries if sql.startswith(_COUNT_HEAD)]
    assert len(counts) == 1
    count_fold = counts[0][len(_COUNT_HEAD) : counts[0].rindex(_COUNT_TAIL)]
    counted = relation_columns(spanning_dir, count_fold, ())
    ((sql, params),) = spy.batches
    answered = relation_columns(spanning_dir, sql, params)
    for columns, carries in ((counted, False), (answered, True)):
        assert any(name.startswith(PROP_PREFIX) for name in columns) is carries
        assert (set(RECORD_IDENTITY_COLUMNS) <= set(columns)) is carries
        assert any(name in columns for name in RECORD_IDENTITY_COLUMNS) is carries

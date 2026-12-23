"""The source event log staged arm by arm (`exporters/source/events.py`).

`build_event_log_sql` and `build_event_log_window_sql` stage the log's arms
one at a time into one single-read relation (`EventLogSql.staged`: created
from the first arm, each later arm inserted, in declaration order) and number
over it. Each test compares the staged path with the one statement the arms
make UNION ALL'd in place of the staged read (`_one_statement_sql`), row for
row and in order, `id` included, with the same column types: on the spanning
fixture (records and membership arms), on a marked bundle whose `order`
history ties at one instant, and under a window over the truncated tape.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import write_spanning_tie_bundles
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.config.models import (
    MembershipRef,
    SourceEventsDecl,
    SourceEventSourceDecl,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.engine import build_windowed_source_query_specs
from fabulexa_forge.exporters.source.events import build_event_log_sql
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.staging import staged_reference

from ._spanning_helpers import resolved_anchor, source_config, window_from_zero

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.source.events import EventLogSql
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.staging import StagedRelation

_LOG = "log"
_ORDER = SourceEventSourceDecl(kind="order")
_CUSTOMER = SourceEventSourceDecl(kind="customer")
_HOLDERS = SourceEventSourceDecl(
    membership=MembershipRef(kind="courier", property="capacity__holders")
)


def _log_config(*sources: SourceEventSourceDecl) -> ExportConfig:
    """A log-only source config auditing `sources`, in order."""
    return source_config(events=SourceEventsDecl(name=_LOG, sources=sources))


def _arm_selects(staged: StagedRelation) -> list[str]:
    """Each staged arm's SELECT, its CREATE or INSERT head removed."""
    table = f'"{staged.name}"'
    create, *inserts = staged.statements
    create_head = f"CREATE TEMP TABLE {table} AS "
    insert_head = f"INSERT INTO {table} "
    assert create.startswith(create_head)
    assert all(insert.startswith(insert_head) for insert in inserts)
    return [
        create.removeprefix(create_head),
        *(insert.removeprefix(insert_head) for insert in inserts),
    ]


def _one_statement_sql(sql: str, staged: StagedRelation) -> str:
    """`sql` reading its arms as one UNION ALL in place of the staged read
    (each arm a subquery: a horizon-bound arm opens with its own WITH)."""
    reference = staged_reference(staged)
    assert sql.count(reference) == 1
    union = " UNION ALL ".join(
        f'SELECT * FROM ({arm}) AS "_arm"' for arm in _arm_selects(staged)
    )
    return sql.replace(reference, union)


def _typed_rows(emit: Emit, sql: str) -> tuple[list[tuple[object, ...]], list[str]]:
    """`sql`'s rows in order and its column types (DESCRIBE)."""
    types = [f"{row[0]} {row[1]}" for row in emit.query(f"DESCRIBE {sql}", ())]
    return emit.query(sql, ()), types


def _is_built(emit: Emit, staged: StagedRelation) -> bool:
    """Whether the staged relation's temp table exists on the connection."""
    ((count,),) = emit.query(
        "SELECT count(*) FROM duckdb_tables() WHERE temporary AND table_name = ?",
        (staged.name,),
    )
    return count == 1


def _one_shot_log(emit: Emit, config: ExportConfig) -> EventLogSql:
    """The one-shot log render of `config` over the open emit."""
    plan = build_source_plan(
        emit,
        config,
        resolved_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        discard_notice_sink,
    )
    assert plan.events is not None
    return build_event_log_sql(plan.sidecar, plan.fork_path, plan.events, plan.anchor)


def _assert_staged_equals_one_statement(
    emit: Emit, sql: str, staged: StagedRelation
) -> list[tuple[object, ...]]:
    """The staged path's rows, types and order equal the one statement's; the
    staged relation is built for the read and dropped after it."""
    emit.register_staged((staged,))
    staged_rows, staged_types = _typed_rows(emit, sql)
    assert not _is_built(emit, staged)
    one_rows, one_types = _typed_rows(emit, _one_statement_sql(sql, staged))
    assert staged_types == one_types
    assert staged_rows == one_rows
    return staged_rows


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture's emit directory."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


@pytest.fixture(scope="module")
def tie_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The marked spanning bundles whose `order` history ties at one instant."""
    return write_spanning_tie_bundles(
        tmp_path_factory.mktemp("staged_ties"), ("collide_o01", "duplicate_o02"), 1
    )


def test_each_arm_is_one_statement_in_declaration_order(spanning: Path) -> None:
    """Three sources stage as three statements, a CREATE then two INSERTs, in
    declaration order, into one single-read relation with no horizon; the
    render reads it once."""
    with open_emit(spanning) as emit:
        log = _one_shot_log(emit, _log_config(_ORDER, _HOLDERS, _CUSTOMER))
    assert len(log.staged.statements) == 3
    assert log.staged.single_read
    assert log.staged.horizon is None
    item_types = ["'order'", "'courier.capacity__holders'", "'customer'"]
    for statement, item_type in zip(_arm_selects(log.staged), item_types, strict=True):
        assert f'{item_type} AS "item_type"' in statement
    assert log.sql.count(staged_reference(log.staged)) == 1


@pytest.mark.parametrize(
    "sources",
    [
        pytest.param((_ORDER, _HOLDERS, _CUSTOMER), id="records-and-membership"),
        pytest.param((_HOLDERS,), id="membership-only"),
        pytest.param((_CUSTOMER, _ORDER), id="records-only"),
    ],
)
def test_staged_log_equals_the_one_statement_log(
    spanning: Path, sources: tuple[SourceEventSourceDecl, ...]
) -> None:
    """On the spanning fixture the staged log's rows, ids and types equal the
    one statement's, in order, and its ids are dense from 1."""
    with open_emit(spanning) as emit:
        log = _one_shot_log(emit, _log_config(*sources))
        rows = _assert_staged_equals_one_statement(emit, log.sql, log.staged)
    assert rows
    assert [row[0] for row in rows] == list(range(1, len(rows) + 1))


@pytest.mark.parametrize("bundle", ["collide_o01", "duplicate_o02"])
def test_same_instant_ties_on_a_marked_bundle(
    tie_bundles: dict[str, Path], bundle: str
) -> None:
    """On a marked bundle whose `order` history ties at one instant, the
    staged log's rows and ids equal the one statement's, in order."""
    with open_emit(tie_bundles[bundle]) as emit:
        assert emit.sidecar.forge_corruption
        log = _one_shot_log(emit, _log_config(_ORDER, _HOLDERS))
        rows = _assert_staged_equals_one_statement(emit, log.sql, log.staged)
    assert [row[0] for row in rows] == list(range(1, len(rows) + 1))


@pytest.mark.parametrize("end_ns", [31, 61, 101])
def test_windowed_log_equals_the_one_statement_log(spanning: Path, end_ns: int) -> None:
    """The windowed compile's log over the truncated tape: its staged arms,
    each bound to the tape's relations, give the one statement's rows, ids
    and types, in order."""
    config = _log_config(_ORDER, _HOLDERS, _CUSTOMER)
    with open_emit(spanning) as emit:
        (spec,) = build_windowed_source_query_specs(
            emit,
            config,
            resolved_anchor(emit),
            resolve_election(emit.sidecar, config.keys),
            window_from_zero(end_ns),
            discard_notice_sink,
            tables=[_LOG],
        )
        (staged,) = [r for r in spec.staged if r.single_read]
        rows = _assert_staged_equals_one_statement(emit, spec.sql, staged)
    assert [row[0] for row in rows] == list(range(1, len(rows) + 1))

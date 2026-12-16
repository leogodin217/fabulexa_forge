"""Tests for the any-kind pair in both folds (claims 1-6).

State-at (both entry points) and row-state-events carry `ref_kind__<p>`
immediately after every selected any-kind `prop__<p>`: the records pair
verbatim beside a constant sibling, the as-of `<kind>:<id>` history value
split at its first colon beside a tracked one, one without a colon read as an
id. Every emit is the spanning
fixture (`_support.spanning`), or the fixture with one named `Defect`, written
through `write_emit` only; its module docstring names every record cited here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import Defect
from _support.spanning import declare_customer_heads, write_spanning

from fabulexa_forge.derivations.row_state_events import (
    build_row_state_events_sql,
    fold_row_column_names,
    resolve_stream_columns,
)
from fabulexa_forge.derivations.state_at import (
    STATE_AT_COLUMNS,
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

    from fabulexa_forge.reader.emit import Emit

FORK_PATH = "trunk"
QUEUE = "engine__queue"
DECISION = "engine__decision"
QUEUE_PROPS = frozenset({"head", "courier"})


def _colon_less_q02_head(conn: duckdb.DuckDBPyConnection) -> None:
    """Rewrite q02's head history value at 20 from `order:o03` to `o03`."""
    conn.execute(
        'UPDATE "history" SET "value" = \'o03\''
        " WHERE \"kind\" = 'engine__queue' AND \"record_id\" = 'q02'"
        ' AND "property" = \'head\' AND "sim_time" = 20'
    )


def _deactivate_q02(conn: duckdb.DuckDBPyConnection) -> None:
    """Deactivate q02 at 70."""
    conn.execute(
        'UPDATE "records__engine__queue" SET "active" = FALSE,'
        ' "deactivated_at" = 70, "last_mutation_sim_time" = 70'
        " WHERE \"record_id\" = 'q02'"
    )


COLON_LESS_Q02_HEAD = Defect(name="colon_less_q02_head", database=_colon_less_q02_head)
COLON_LESS_SOLE_KIND_HEAD = Defect(
    name="colon_less_sole_kind_head",
    sidecar=declare_customer_heads,
    database=_colon_less_q02_head,
)
DEACTIVATED_Q02 = Defect(name="deactivated_q02", database=_deactivate_q02)


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def _write_defective(tmp_path: Path, defect: Defect) -> Path:
    """The spanning fixture with `defect` applied, in tmp_path."""
    write_spanning(tmp_path, defect)
    return tmp_path


def _describe_names(emit: Emit, sql: str) -> list[str]:
    """The column names of `sql`'s relation, in SELECT order."""
    return [str(row[0]) for row in emit.query(f"DESCRIBE {sql}", ())]


def _state_at_sql(
    emit: Emit, kind: str, props: frozenset[str], horizon_ns: int | None
) -> str:
    """State-at at horizon_ns, or the end-of-tape entry point when None."""
    if horizon_ns is None:
        return build_state_at_end_sql(
            emit.sidecar, FORK_PATH, kind, props, record_identity=(), index_cells=False
        )
    return build_state_at_sql(
        emit.sidecar,
        FORK_PATH,
        kind,
        props,
        horizon_ns,
        ordered=True,
        record_identity=(),
    )


def _state_at_pairs(
    emit: Emit, kind: str, prop: str, horizon_ns: int | None
) -> dict[str, tuple[object, object]]:
    """record_id -> (prop__<p>, ref_kind__<p>) from state-at with {prop}; the
    tape's end when horizon_ns is None."""
    sql = _state_at_sql(emit, kind, frozenset({prop}), horizon_ns)
    rows = emit.query(
        f'SELECT "record_id", "prop__{prop}", "ref_kind__{prop}" FROM ({sql})', ()
    )
    return {str(rid): (value, ref_kind) for rid, value, ref_kind in rows}


def _queue_head_events(emit: Emit) -> list[tuple[object, ...]]:
    """(record_id, event_sim_time, op, prop__head, ref_kind__head) per
    row-state-events row over engine__queue with {head}, in fold order."""
    props = frozenset({"head"})
    sql = build_row_state_events_sql(
        emit.sidecar,
        FORK_PATH,
        QUEUE,
        props,
        props,
        ordered=True,
        with_row_ordinal=False,
        record_identity=(),
        reconcile=None,
        selection=None,
        kept_keys={},
    )
    return emit.query(
        'SELECT "record_id", "event_sim_time", "op", "prop__head",'
        f' "ref_kind__head" FROM ({sql})',
        (),
    )


@pytest.mark.parametrize("horizon_ns", [40, None])
def test_state_at_kind_column_follows_its_id(
    spanning: Path, horizon_ns: int | None
) -> None:
    """Claim 1: both entry points place ref_kind__<p> right after its any-kind
    prop__<p> in sidecar order; a fixed reference gets no kind column."""
    subject, customer = frozenset({"subject"}), frozenset({"customer"})
    with open_emit(spanning) as emit:
        queue = _describe_names(
            emit, _state_at_sql(emit, QUEUE, QUEUE_PROPS, horizon_ns)
        )
        decision = _describe_names(
            emit, _state_at_sql(emit, DECISION, subject, horizon_ns)
        )
        order = _describe_names(
            emit, _state_at_sql(emit, "order", customer, horizon_ns)
        )
    assert queue == [*STATE_AT_COLUMNS, "prop__courier", "prop__head", "ref_kind__head"]
    assert decision == [*STATE_AT_COLUMNS, "prop__subject", "ref_kind__subject"]
    assert order == [*STATE_AT_COLUMNS, "prop__customer"]


def test_state_at_splits_tracked_head(spanning: Path) -> None:
    """Claim 2: q02 reads (o03, order) at horizon 40 and (k02, customer) at the
    tape's end — the id, never `<kind>:<id>` text."""
    with open_emit(spanning) as emit:
        at_40 = _state_at_pairs(emit, QUEUE, "head", 40)
        at_end = _state_at_pairs(emit, QUEUE, "head", None)
    assert at_40["q02"] == ("o03", "order")
    assert at_end["q02"] == ("k02", "customer")


@pytest.mark.parametrize("horizon_ns", [5, 20, 40, 65, None])
def test_state_at_null_head_reads_null_pair(
    spanning: Path, horizon_ns: int | None
) -> None:
    """Claim 3: q01's head is NULL throughout, so it reads (NULL, NULL) at
    every horizon and at the tape's end."""
    with open_emit(spanning) as emit:
        pairs = _state_at_pairs(emit, QUEUE, "head", horizon_ns)
    assert pairs["q01"] == (None, None)


@pytest.mark.parametrize(
    ("defect", "kind"),
    [
        pytest.param(COLON_LESS_Q02_HEAD, None, id="several-kinds"),
        pytest.param(COLON_LESS_SOLE_KIND_HEAD, "customer", id="sole-kind"),
    ],
)
def test_colon_less_head_reads_as_an_id(
    tmp_path: Path, defect: Defect, kind: str | None
) -> None:
    """A history value with no colon (q02's 20 value rewritten to `o03`) is the
    id in both folds, of the column's sole declared kind, or of none when it
    declares several."""
    emit_dir = _write_defective(tmp_path, defect)
    with open_emit(emit_dir) as emit:
        pairs = _state_at_pairs(emit, QUEUE, "head", 40)
        events = _queue_head_events(emit)
    assert pairs["q02"] == ("o03", kind)
    assert [row[2:] for row in events if row[:2] == ("q02", 20)][-1] == (
        "u",
        "o03",
        kind,
    )


@pytest.mark.parametrize("horizon_ns", [45, 55, None])
def test_state_at_constant_subject_reads_records_pair(
    spanning: Path, horizon_ns: int | None
) -> None:
    """Claim 4: the constant any-kind `subject` reads the records pair verbatim
    — x01 (k01, customer) at 45, 55 and the end; x02, created at 50, (o03,
    order) at 55 and the end and absent at 45."""
    with open_emit(spanning) as emit:
        pairs = _state_at_pairs(emit, DECISION, "subject", horizon_ns)
    assert pairs["x01"] == ("k01", "customer")
    if horizon_ns == 45:
        assert "x02" not in pairs
    else:
        assert pairs["x02"] == ("o03", "order")


def test_row_state_events_splits_tracked_head(spanning: Path) -> None:
    """Claim 5: q02's `u` at 20 carries (o03, order) and its `u` at 60 (k02,
    customer); no row's prop__head holds `:` text."""
    with open_emit(spanning) as emit:
        events = _queue_head_events(emit)
    q02_updates = [
        (sim_time, value, ref_kind)
        for rid, sim_time, op, value, ref_kind in events
        if rid == "q02" and op == "u"
    ]
    assert q02_updates == [(20, "o03", "order"), (60, "k02", "customer")]
    assert not [row for row in events if row[3] is not None and ":" in str(row[3])]


def test_row_state_events_delete_row_nulls_pair(tmp_path: Path) -> None:
    """Claim 5: a `d` row (q02 deactivated at 70) carries NULL in both columns
    of the pair."""
    emit_dir = _write_defective(tmp_path, DEACTIVATED_Q02)
    with open_emit(emit_dir) as emit:
        events = _queue_head_events(emit)
    deletes = [row for row in events if row[2] == "d"]
    assert deletes == [("q02", 70, "d", None, None)]


def test_resolve_stream_columns_lists_kind_column(spanning: Path) -> None:
    """Claim 6: the after-image column producer lists ref_kind__head right after
    prop__head, in sidecar order."""
    with open_emit(spanning) as emit:
        columns = resolve_stream_columns(emit.sidecar, QUEUE, QUEUE_PROPS, ())
    assert columns == ["record_id", "prop__courier", "prop__head", "ref_kind__head"]


@pytest.mark.parametrize(
    ("kind", "props"),
    [
        (QUEUE, QUEUE_PROPS),
        (DECISION, frozenset({"subject"})),
        ("customer", frozenset({"segment", "state__loyalty"})),
    ],
)
def test_fold_select_matches_fold_row_column_names(
    spanning: Path, kind: str, props: frozenset[str]
) -> None:
    """Claim 6: the row-state-events fold's SELECT column names equal
    fold_row_column_names for the same arguments."""
    with open_emit(spanning) as emit:
        sql = build_row_state_events_sql(
            emit.sidecar,
            FORK_PATH,
            kind,
            props,
            props,
            ordered=True,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        described = _describe_names(emit, sql)
        expected = fold_row_column_names(emit.sidecar, kind, props, ())
    assert described == expected

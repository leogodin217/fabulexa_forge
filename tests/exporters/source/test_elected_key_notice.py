"""The source elected-key check (`exporters/source/elected_keys.py`) and the
identity it guards (doc § Source: the elected-key uniqueness notice;
Decisions 13, 26, 28, 29, 31, 32, 33): claims 43-47, 49-51 (51 as sprint
shaped-state-and-fixtures's claim 19 revises it), 52 (table and event halves)
and 53.

Full exports run `export_source` to a DuckDB file and read the written
tables back; windowed compiles run `build_windowed_source_query_specs`;
shaped playback runs `open_shaped_playback`. Most tests read the spanning
fixture with `keys: {customer: record_index}` over its two named k01
defects — `DUPLICATED_K01_ROW` (an exact extra copy of k01's records row)
and `CONFLICTING_K01_ROW` (a copy carrying record_index 7); the
`presentation_id` cases read the election emit with a shared or NULL order
presentation_id.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import Defect
from _support.spanning import (
    CONFLICTING_K01_ROW,
    DUPLICATED_K01_ROW,
    write_spanning,
)

from fabulexa_forge.config.models import (
    MembershipRef,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.errors import ElectedKeyDuplicate, ReadmeOverlayUnknownTable
from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
from fabulexa_forge.exporters.election import (
    ELECTED_KEY_DUPLICATE_CODE,
    _record_index_sql,
    check_elected_key_unique,
    elected_key_counts,
    resolve_election,
)
from fabulexa_forge.exporters.source.engine import (
    build_source_query_specs,
    build_windowed_source_query_specs,
    export_source,
)
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.notices import Notice
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import (
    NULL_ORDER_PRESENTATION_ID,
    SHARED_ORDER_PRESENTATION_ID,
    build_source_election_emit,
)
from ._spanning_helpers import (
    duckdb_content,
    final_window,
    resolved_anchor,
    source_config,
)

if TYPE_CHECKING:
    from collections.abc import Collection
    from pathlib import Path

    import duckdb

    from fabulexa_forge.config.models import ExportConfig, KeySurface
    from fabulexa_forge.notices import NoticeSink

# ---------------------------------------------------------------------------
# Configs, defects and helpers
# ---------------------------------------------------------------------------

_CUSTOMERS = SourceTableDecl(name="customers", kind="customer")
_ORDERS = SourceTableDecl(name="orders", kind="order")
_COURIERS = SourceTableDecl(name="couriers", kind="courier")
_CUSTOMER_INDEX: "dict[str, KeySurface]" = {"customer": "record_index"}
_CUSTOMER_AND_COURIER_INDEX: "dict[str, KeySurface]" = {
    "customer": "record_index",
    "courier": "record_index",
}
_ORDER_PRESENTATION: "dict[str, KeySurface]" = {"order": "presentation_id"}
_LOG_NAME = "log"

_CONFLICTING_K01_NOTICE = (
    "elected key 'record_index' of kind 'customer' is not one-to-one with"
    " record_id (rows=3, distinct record_id=2, distinct record_index=3, NULL"
    " record_index=0); rendered by customers.id, orders.customer; the export"
    " proceeds with the emit's rows as they are; a reference to a record with"
    " more than one record_index renders its least record_index"
)
"""Claim 53's notice: the spanning fixture's `customers` + `orders` export
under `CONFLICTING_K01_ROW` (the doc's § Notice text verbatim)."""


def _conflict_r01_row(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert one extra copy of courier r01's records row whose record_index is 9."""
    conn.execute(
        'INSERT INTO "records__courier"'
        ' SELECT * REPLACE (9 AS "record_index") FROM "records__courier"'
        " WHERE \"record_id\" = 'r01'"
    )


def _conflict_k01_and_r01_rows(conn: duckdb.DuckDBPyConnection) -> None:
    """Apply `CONFLICTING_K01_ROW`, then conflict courier r01 the same way."""
    assert CONFLICTING_K01_ROW.database is not None
    CONFLICTING_K01_ROW.database(conn)
    _conflict_r01_row(conn)


_CONFLICTING_K01_AND_R01_ROWS = Defect(
    name="conflicting_k01_and_r01_rows", database=_conflict_k01_and_r01_rows
)
"""Two failing relations: customer k01's copies carry 0 and 7, courier r01's
0 and 9."""


def _spanning(tmp_path: Path, defect: Defect | None) -> Path:
    """The spanning fixture (under `defect`) in its own emit directory."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, defect)
    return emit_dir


def _election_emit(tmp_path: Path, defect: Defect) -> Path:
    """The election emit under `defect`, in its own emit directory."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    return build_source_election_emit(emit_dir, defect)


def _elected_key_notices(sink: RecordingNoticeSink) -> list[Notice]:
    """The `elected-key-duplicate` notices a sink received, in order."""
    return [n for n in sink.notices if n.code == ELECTED_KEY_DUPLICATE_CODE]


def _rendered_by(notice: Notice) -> list[str]:
    """The `<table>.<column>` rendering list a notice names."""
    listed = notice.message.split("; rendered by ", 1)[1].split(";", 1)[0]
    return listed.split(", ")


def _export(
    emit_dir: Path, config: ExportConfig, out: Path, notice_sink: NoticeSink
) -> None:
    """Run `export_source` over the emit to the DuckDB file `out`."""
    with open_emit(emit_dir) as emit:
        export_source(
            emit, config, out, "duckdb", resolved_anchor(emit), notice_sink, None
        )


def _export_notices(emit_dir: Path, config: ExportConfig) -> list[Notice]:
    """The `elected-key-duplicate` notices of a full export of `config`."""
    sink = RecordingNoticeSink()
    _export(emit_dir, config, emit_dir.parent / "out.duckdb", sink)
    return _elected_key_notices(sink)


def _export_rows(
    emit_dir: Path, config: ExportConfig, notice_sink: NoticeSink
) -> dict[str, list[dict[str, object]]]:
    """Every table a full export of `config` writes, rows keyed by column."""
    out = emit_dir.parent / "out.duckdb"
    _export(emit_dir, config, out, notice_sink)
    return {
        name: [dict(zip([column for column, _ in columns], row)) for row in rows]
        for name, columns, rows in duckdb_content(out)
    }


def _windowed(
    emit_dir: Path,
    config: ExportConfig,
    notice_sink: NoticeSink,
    tables: Collection[str] | None,
) -> None:
    """Run the windowed compile of `config` over the final window."""
    with open_emit(emit_dir) as emit:
        build_windowed_source_query_specs(
            emit,
            config,
            resolved_anchor(emit),
            resolve_election(emit.sidecar, config.keys),
            final_window(emit),
            notice_sink,
            tables=tables,
        )


def _log(*kinds: str) -> SourceEventsDecl:
    """The event log auditing one source per kind."""
    return SourceEventsDecl(
        name=_LOG_NAME,
        sources=tuple(SourceEventSourceDecl(kind=kind) for kind in kinds),
    )


# ---------------------------------------------------------------------------
# Claim 43: a shared presentation_id
# ---------------------------------------------------------------------------


def test_shared_presentation_id_draws_one_notice_and_writes_both_rows(
    tmp_path: Path,
) -> None:
    """With `presentation_id` elected and `ORD_001` shared by ord_a and
    ord_b, `export_source` emits one notice naming the kind, the surface,
    `orders.id` and the four counts, returns normally and writes both rows
    (claim 43)."""
    emit_dir = _election_emit(tmp_path, SHARED_ORDER_PRESENTATION_ID)
    sink = RecordingNoticeSink()
    config = source_config(_ORDERS, keys=_ORDER_PRESENTATION)
    orders = _export_rows(emit_dir, config, sink)["orders"]
    assert [notice.message for notice in _elected_key_notices(sink)] == [
        "elected key 'presentation_id' of kind 'order' is not one-to-one with"
        " record_id (rows=2, distinct record_id=2, distinct presentation_id=1,"
        " NULL presentation_id=0); rendered by orders.id; the export proceeds"
        " with the emit's rows as they are"
    ]
    assert [row["id"] for row in orders] == ["ORD_001", "ORD_001"]


# ---------------------------------------------------------------------------
# Claim 44: differing copies and NULL values draw it; a clean emit never does
# ---------------------------------------------------------------------------


def test_duplicated_row_with_differing_values_draws_the_notice(
    tmp_path: Path,
) -> None:
    """k01's two rows carrying record_index 0 and 7 draw the notice
    (claim 44)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    notices = _export_notices(emit_dir, source_config(_ORDERS, keys=_CUSTOMER_INDEX))
    assert len(notices) == 1
    assert "of kind 'customer'" in notices[0].message


def test_null_elected_value_draws_the_notice(tmp_path: Path) -> None:
    """ord_b's NULL presentation_id draws the notice, counting one NULL
    (claim 44)."""
    emit_dir = _election_emit(tmp_path, NULL_ORDER_PRESENTATION_ID)
    notices = _export_notices(
        emit_dir, source_config(_ORDERS, keys=_ORDER_PRESENTATION)
    )
    assert len(notices) == 1
    assert "NULL presentation_id=1" in notices[0].message


def test_clean_spanning_with_elections_draws_no_notice(tmp_path: Path) -> None:
    """Every elected kind rendered as identity, reference, junction member
    and log item on the clean fixture draws no notice (claim 44)."""
    emit_dir = _spanning(tmp_path, None)
    config = source_config(
        _CUSTOMERS,
        _ORDERS,
        _COURIERS,
        SourceTableDecl(
            name="holders",
            membership=MembershipRef(kind="courier", property="capacity__holders"),
        ),
        keys={
            "customer": "record_index",
            "courier": "record_index",
            "order": "record_index",
        },
        events=_log("customer", "order", "engine__decision"),
    )
    assert _export_notices(emit_dir, config) == []


# ---------------------------------------------------------------------------
# Claim 45: what the check covers
# ---------------------------------------------------------------------------


def test_kind_reached_only_as_a_reference_target_is_checked(tmp_path: Path) -> None:
    """`customer`, rendered only through `orders.customer`, is checked
    (claim 45)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    notices = _export_notices(emit_dir, source_config(_ORDERS, keys=_CUSTOMER_INDEX))
    assert [_rendered_by(notice) for notice in notices] == [["orders.customer"]]


def test_event_log_item_id_kind_is_checked(tmp_path: Path) -> None:
    """`customer`, rendered only as the log's `item_id`, is checked
    (claim 45)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    notices = _export_notices(
        emit_dir, source_config(keys=_CUSTOMER_INDEX, events=_log("customer"))
    )
    assert [_rendered_by(notice) for notice in notices] == [["log.item_id"]]


def test_record_id_kind_with_a_duplicated_row_draws_nothing(tmp_path: Path) -> None:
    """Under `record_id`, k01's conflicting copy draws no notice (claim 45)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    config = source_config(_CUSTOMERS, _ORDERS, events=_log("customer"))
    assert _export_notices(emit_dir, config) == []


def test_connection_free_compile_runs_no_check(tmp_path: Path) -> None:
    """Planning and `build_source_query_specs` over a failing relation emit
    no `elected-key-duplicate` notice (claim 45)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    sink = RecordingNoticeSink()
    config = source_config(
        _CUSTOMERS, _ORDERS, keys=_CUSTOMER_INDEX, events=_log("customer")
    )
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, resolved_anchor(emit), election, sink)
        assert build_source_query_specs(plan)
    assert sink.notices, "the plan's own notices reach the sink"
    assert _elected_key_notices(sink) == []


# ---------------------------------------------------------------------------
# Claim 46: once per invocation, after the plan notices, before any data
# ---------------------------------------------------------------------------


def test_windowed_compile_notices_once_after_both_horizons_plan_notices(
    tmp_path: Path,
) -> None:
    """A windowed compile selecting the log opens two horizons yet emits the
    failing relation's notice once, after every plan notice; a second
    invocation emits it once more (claim 46)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    config = source_config(
        _CUSTOMERS, _ORDERS, keys=_CUSTOMER_INDEX, events=_log("customer")
    )
    first = RecordingNoticeSink()
    _windowed(emit_dir, config, first, None)
    codes = [notice.code for notice in first.notices]
    assert codes.count(ELECTED_KEY_DUPLICATE_CODE) == 1
    assert codes[-1] == ELECTED_KEY_DUPLICATE_CODE
    full_plan = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        build_source_plan(
            emit,
            config,
            resolved_anchor(emit),
            resolve_election(emit.sidecar, config.keys),
            full_plan,
        )
    plan_codes = {notice.code for notice in full_plan.notices}
    assert plan_codes and ELECTED_KEY_DUPLICATE_CODE not in plan_codes
    second = RecordingNoticeSink()
    _windowed(emit_dir, config, second, None)
    assert second.notices == first.notices


def test_several_failing_relations_notice_in_kind_surface_order(
    tmp_path: Path,
) -> None:
    """`customers` is declared before `couriers`, yet the notices come
    courier then customer — `(kind, surface)` order — in the windowed
    compile and in `export_source` (claim 46)."""
    emit_dir = _spanning(tmp_path, _CONFLICTING_K01_AND_R01_ROWS)
    config = source_config(_CUSTOMERS, _COURIERS, keys=_CUSTOMER_AND_COURIER_INDEX)
    windowed = RecordingNoticeSink()
    _windowed(emit_dir, config, windowed, None)
    expected = [["couriers.id"], ["customers.id"]]
    assert [_rendered_by(n) for n in _elected_key_notices(windowed)] == expected
    exported = _export_notices(emit_dir, config)
    assert [_rendered_by(notice) for notice in exported] == expected


class _OutputWatchingSink(RecordingNoticeSink):
    """Records, beside each notice, whether the export's output exists yet."""

    def __init__(self, out: Path) -> None:
        super().__init__()
        self.out = out
        self.output_existed: list[bool] = []

    def __call__(self, notice: Notice) -> None:
        super().__call__(notice)
        self.output_existed.append(self.out.exists())


def test_export_notices_before_any_output_file_exists(tmp_path: Path) -> None:
    """`export_source` emits every elected-key notice before its output file
    exists (claim 46)."""
    emit_dir = _spanning(tmp_path, _CONFLICTING_K01_AND_R01_ROWS)
    out = tmp_path / "out.duckdb"
    sink = _OutputWatchingSink(out)
    config = source_config(_CUSTOMERS, _COURIERS, keys=_CUSTOMER_AND_COURIER_INDEX)
    _export(emit_dir, config, out, sink)
    assert len(_elected_key_notices(sink)) == 2
    assert out.exists()
    assert not any(sink.output_existed)


def test_refused_overlay_runs_no_elected_key_check(tmp_path: Path) -> None:
    """An overlay naming a table the plan does not produce is refused before
    the elected-key check runs: a failing relation draws no notice and no
    output is written (claim 46; Decision 4 — a refused overlay runs no
    check)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    out = tmp_path / "out.duckdb"
    sink = RecordingNoticeSink()
    config = source_config(_CUSTOMERS, _ORDERS, keys=_CUSTOMER_INDEX)
    overlay = ReadmeOverlay(overview=None, table_notes={"nowhere": "A note."})
    with open_emit(emit_dir) as emit, pytest.raises(ReadmeOverlayUnknownTable):
        export_source(emit, config, out, "duckdb", resolved_anchor(emit), sink, overlay)
    assert _elected_key_notices(sink) == []
    assert not out.exists()


# ---------------------------------------------------------------------------
# Claim 47: a `tables` selection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tables", "expected"),
    [
        (None, [["customers.id", "orders.customer"]]),
        ({"orders"}, [["orders.customer"]]),
        ({"couriers"}, []),
    ],
    ids=["every-unit", "orders", "couriers"],
)
def test_tables_selection_checks_and_names_only_selected_units(
    tmp_path: Path, tables: set[str] | None, expected: list[list[str]]
) -> None:
    """Under a `tables` selection the windowed compile checks only the
    relations the selected units render and names only selected tables
    (claim 47)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    config = source_config(_CUSTOMERS, _ORDERS, _COURIERS, keys=_CUSTOMER_INDEX)
    sink = RecordingNoticeSink()
    _windowed(emit_dir, config, sink, tables)
    assert [_rendered_by(n) for n in _elected_key_notices(sink)] == expected


# ---------------------------------------------------------------------------
# Claim 49: one notice per relation, counted as the guard counts it
# ---------------------------------------------------------------------------


def test_identity_and_reference_draw_one_notice_with_the_guard_counts(
    tmp_path: Path,
) -> None:
    """`customer` rendered as `customers.id` and `orders.customer` draws one
    notice whose counts are `elected_key_counts`' over the end-of-tape
    record-index relation — the counts `check_elected_key_unique` reports
    (claim 49)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    notices = _export_notices(
        emit_dir, source_config(_CUSTOMERS, _ORDERS, keys=_CUSTOMER_INDEX)
    )
    with open_emit(emit_dir) as emit:
        relation_sql = _record_index_sql(emit.sidecar, "trunk", "customer", None)
        counts = elected_key_counts(emit, relation_sql, "record_index")
        with pytest.raises(ElectedKeyDuplicate) as excinfo:
            check_elected_key_unique(
                emit,
                relation_sql,
                "customer",
                "record_index",
                "customers",
                discard_notice_sink,
            )
    [notice] = notices
    reported = (
        f"rows={counts.rows}, distinct record_id={counts.distinct_record_ids},"
        f" distinct record_index={counts.distinct_values},"
        f" NULL record_index={counts.null_values}"
    )
    assert f"({reported})" in notice.message
    assert reported in str(excinfo.value)


# ---------------------------------------------------------------------------
# Claim 50: the event log is named by its two columns
# ---------------------------------------------------------------------------


def test_log_renderings_end_item_id_then_changes_once(tmp_path: Path) -> None:
    """With `customer` the log's item kind and a `changes` reference of two
    sources (order's `customer`, the decision's `subject`), the list ends
    `log.item_id`, `log.changes`, `changes` named once (claim 50)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    config = source_config(
        _ORDERS,
        keys=_CUSTOMER_INDEX,
        events=_log("customer", "order", "engine__decision"),
    )
    [notice] = _export_notices(emit_dir, config)
    assert _rendered_by(notice) == ["orders.customer", "log.item_id", "log.changes"]


# ---------------------------------------------------------------------------
# Claim 51, as sprint shaped-state-and-fixtures's claim 19 revises it: shaped
# playback
# ---------------------------------------------------------------------------


def test_shaped_playback_state_notices_as_the_window_ending_at_t_plus_1(
    tmp_path: Path,
) -> None:
    """Shaped playback's `window()` over a source shape emits the notice once,
    and its `state(T)` emits the same notice once, as the window ending at
    T + 1 does (claim 51, reversed by shaped-state-and-fixtures's claim 19:
    `state` runs the windowed compile's horizon compile)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    config = source_config(_CUSTOMERS, _ORDERS, keys=_CUSTOMER_INDEX)
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(
            emit, config, resolved_anchor(emit), sink, supplements=()
        )
        window = final_window(emit)
        head.state(window.end_ns - 1)
        stated = _elected_key_notices(sink)
        head.window(window.start_ns, window.end_ns)
    windowed = _elected_key_notices(sink)[len(stated) :]
    assert len(stated) == 1
    assert len(windowed) == 1
    assert windowed == stated


# ---------------------------------------------------------------------------
# Claims 52 and 53: identity one row per record
# ---------------------------------------------------------------------------


def test_duplicated_row_multiplies_no_reference_or_event(tmp_path: Path) -> None:
    """Over `DUPLICATED_K01_ROW` with `customer` on `record_index`, `orders`
    keeps the emit's 3 rows, the `order` events source the clean emit's
    event count, and `customers` carries k01 (0) twice, as the emit does
    (claim 52, table and event halves)."""
    config = source_config(
        _CUSTOMERS, _ORDERS, keys=_CUSTOMER_INDEX, events=_log("order")
    )
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    clean = _export_rows(_spanning(clean_dir, None), config, RecordingNoticeSink())
    duplicated_dir = tmp_path / "duplicated"
    duplicated_dir.mkdir()
    sink = RecordingNoticeSink()
    duplicated = _export_rows(
        _spanning(duplicated_dir, DUPLICATED_K01_ROW), config, sink
    )
    assert _elected_key_notices(sink) == []
    assert len(duplicated["orders"]) == 3
    assert len(duplicated[_LOG_NAME]) == len(clean[_LOG_NAME])
    assert sorted(cast("int", row["id"]) for row in duplicated["customers"]) == [
        0,
        0,
        1,
    ]


def test_conflicting_key_renders_each_row_and_references_the_least(
    tmp_path: Path,
) -> None:
    """Over `CONFLICTING_K01_ROW` the notice carries the exact counts and the
    least-key sentence; `customers` keeps the emit's 3 rows, k01's showing 0
    and 7; every order of k01 shows 0 (claim 53)."""
    emit_dir = _spanning(tmp_path, CONFLICTING_K01_ROW)
    sink = RecordingNoticeSink()
    tables = _export_rows(
        emit_dir, source_config(_CUSTOMERS, _ORDERS, keys=_CUSTOMER_INDEX), sink
    )
    assert [n.message for n in _elected_key_notices(sink)] == [_CONFLICTING_K01_NOTICE]
    assert sorted(cast("int", row["id"]) for row in tables["customers"]) == [0, 1, 7]
    assert len(tables["orders"]) == 3
    assert {row["id"]: row["customer"] for row in tables["orders"]} == {
        "o01": 0,
        "o03": 0,
        "o02": 1,
    }

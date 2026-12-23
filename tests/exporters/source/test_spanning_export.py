"""Source state tables, junctions and the event log over the spanning
fixture (`_support/spanning.py`): the contract-added columns, engine-written
columns, `join_index` and the junction order, `updated_at` as the recorded
trail, a row-duplicated emit, a never-started lifecycle, `where` on source
column names, the log's any-kind pairs and null-entry drops, a zero-row engine kind, and
source determinism through the CLI.

Each test plans a source config the way the engine does, compiles it
(`build_source_query_specs`, or `build_windowed_source_query_specs` for a
window) and runs every compiled SELECT against the emit, reading each output
table's column types through DuckDB's `DESCRIBE`.

The fixture's sim times are nanoseconds, so every instant renders as the same
wallclock microsecond; the `updated_at` tests therefore read the raw sim time
the render composes (`_raw_updated_at`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import (
    CONFLICTING_K01_ROW,
    DUPLICATED_K01_ROW,
    write_spanning,
)

from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.cli import cmd_export
from fabulexa_forge.config.models import (
    MembershipRef,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import register_spec_staging
from fabulexa_forge.exporters.source.engine import (
    build_source_query_specs,
    build_windowed_source_query_specs,
)
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit

from ._event_log_helpers import changes_of
from ._source_emits import (
    REBOOKING_KIND,
    build_events_test_emit,
    build_slice_only_kind_column_emit,
)
from ._spanning_helpers import (
    DuckDBTable,
    duckdb_content,
    final_window,
    resolved_anchor,
    source_config,
    window_from_zero,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from _support.sidecar_builder import Defect

    from fabulexa_forge.config.models import ExportConfig, KeySurface
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit

# ---------------------------------------------------------------------------
# Fixtures and compile helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def spanning(tmp_path: Path) -> Path:
    """The positive spanning fixture's emit directory."""
    write_spanning(tmp_path, None)
    return tmp_path


@dataclass(frozen=True)
class RenderedTable:
    """One compiled output table run against the emit."""

    types: dict[str, str]
    """Output column name -> DuckDB type, in output order."""
    rows: list[dict[str, object]]
    """Every row, keyed by output column name, in the render's order."""


def log_rows(
    emit_dir: Path, *sources: SourceEventSourceDecl
) -> list[dict[str, object]]:
    """The rows of a log-only export auditing `sources`, in `id` order."""
    config = source_config(events=SourceEventsDecl(name="log", sources=sources))
    rows = export_tables(emit_dir, config)["log"].rows
    return sorted(rows, key=lambda row: cast("int", row["id"]))


def event_content(row: dict[str, object]) -> tuple[object, ...]:
    """One log row's event, its `id` and `item_type` aside."""
    return (row["item_id"], row["event"], row["occurred_at"], row["changes"])


def item_rows(
    rows: list[dict[str, object]], item_id: str, event: str
) -> list[dict[str, object]]:
    """The `event` rows of `item_id`, in `id` order."""
    return [row for row in rows if row["item_id"] == item_id and row["event"] == event]


def run_table(emit: Emit, sql: str) -> RenderedTable:
    """Run one compiled SELECT, reading its column types through DESCRIBE."""
    types = {str(row[0]): str(row[1]) for row in emit.query(f"DESCRIBE {sql}", ())}
    rows = [dict(zip(types, row)) for row in emit.query(sql, ())]
    return RenderedTable(types=types, rows=rows)


def full_specs(
    emit: Emit, config: ExportConfig, notice_sink: NoticeSink
) -> tuple[QuerySpec, ...]:
    """The full-export compile of `config` over the open emit, its staged
    relations registered on it."""
    election = resolve_election(emit.sidecar, config.keys)
    plan = build_source_plan(emit, config, resolved_anchor(emit), election, notice_sink)
    specs = build_source_query_specs(plan)
    register_spec_staging(emit, specs)
    return specs


def windowed_specs(emit: Emit, config: ExportConfig, window: Window) -> list[QuerySpec]:
    """The windowed compile of `config` over the open emit, every unit."""
    election = resolve_election(emit.sidecar, config.keys)
    return build_windowed_source_query_specs(
        emit,
        config,
        resolved_anchor(emit),
        election,
        window,
        discard_notice_sink,
        tables=None,
    )


def rendered_tables(
    emit: Emit, specs: "Iterable[QuerySpec]"
) -> dict[str, RenderedTable]:
    """Every compiled output table run against the emit, by name."""
    return {spec.table_name: run_table(emit, spec.sql) for spec in specs}


def export_tables(
    emit_dir: Path,
    config: ExportConfig,
    notice_sink: NoticeSink = discard_notice_sink,
) -> dict[str, RenderedTable]:
    """Every output table of the full export of `config`, by name."""
    with open_emit(emit_dir) as emit:
        return rendered_tables(emit, full_specs(emit, config, notice_sink))


def window_tables(
    emit_dir: Path, config: ExportConfig, window: Window
) -> dict[str, RenderedTable]:
    """Every output table of the windowed compile of `config`, by name."""
    with open_emit(emit_dir) as emit:
        return rendered_tables(emit, windowed_specs(emit, config, window))


def raw_updated_at(emit: Emit, sql: str) -> dict[object, object]:
    """Each row's `id` -> the raw sim time the render's `updated_at` reads.

    The render's `updated_at` is the anchor renderer over one source
    expression; this swaps it for the renderer's no-anchor form over the same
    expression (the raw sim time, aliased through) and runs the result.
    """
    anchor = resolved_anchor(emit)
    sentinel = "\x00"
    head, tail = render_anchor_temporal_expr(
        anchor, sentinel, "updated_at", "timestamp"
    ).split(sentinel)
    match = re.search(f"{re.escape(head)}([^,()]+){re.escape(tail)}", sql)
    assert match is not None, "the render projects a wallclock `updated_at`"
    source = match.group(1)
    raw_sql = sql.replace(
        match.group(0),
        render_anchor_temporal_expr(None, source, "updated_at", "timestamp"),
    )
    rendered = run_table(emit, raw_sql)
    return {row["id"]: row["updated_at"] for row in rendered.rows}


def spec_sql(specs: "Iterable[QuerySpec]", name: str) -> str:
    """The compiled SELECT of the output table `name`."""
    return next(spec.sql for spec in specs if spec.table_name == name)


def by_id(table: RenderedTable) -> dict[object, dict[str, object]]:
    """A state table's rows keyed by their `id`."""
    return {row["id"]: row for row in table.rows}


_CUSTOMERS = SourceTableDecl(name="customers", kind="customer")
_DECISIONS = SourceTableDecl(name="decisions", kind="engine__decision")
_HOLDERS_REF = MembershipRef(kind="courier", property="capacity__holders")
_RECORD_INDEX_CUSTOMERS: "dict[str, KeySurface]" = {"customer": "record_index"}


# ---------------------------------------------------------------------------
# `origin` / `origin_number` (claim 14)
# ---------------------------------------------------------------------------


def test_absent_columns_projects_no_origin(spanning: Path) -> None:
    """Absent `columns`, the state table projects no `origin` or
    `origin_number` (claim 14)."""
    customers = export_tables(spanning, source_config(_CUSTOMERS))["customers"]
    assert "origin" not in customers.types
    assert "origin_number" not in customers.types


def test_columns_naming_origin_projects_both_verbatim_in_records_order(
    spanning: Path,
) -> None:
    """`columns` naming `origin_number` then `origin` projects both verbatim,
    in records order (claim 14)."""
    config = source_config(
        SourceTableDecl(
            name="customers", kind="customer", columns=("origin_number", "origin")
        )
    )
    customers = export_tables(spanning, config)["customers"]
    assert list(customers.types) == ["id", "origin", "origin_number"]
    assert [(r["id"], r["origin"], r["origin_number"]) for r in customers.rows] == [
        ("k01", "listed", None),
        ("k02", "arrives:signup", 0),
    ]


# ---------------------------------------------------------------------------
# Any-kind references: `<p>` and `<p>_kind` (claims 15, 16, 17)
# ---------------------------------------------------------------------------


def test_any_kind_reference_projects_per_row_surface_then_kind(
    spanning: Path,
) -> None:
    """`decisions` projects `subject` then `subject_kind` by default; under
    `keys: {customer: record_index}` `subject` renders each row's elected
    surface — x01's customer index `0`, x02's order id `o03` — in one
    `VARCHAR` column (claim 15)."""
    config = source_config(_DECISIONS, keys=_RECORD_INDEX_CUSTOMERS)
    decisions = export_tables(spanning, config)["decisions"]
    columns = list(decisions.types)
    assert columns.index("subject_kind") == columns.index("subject") + 1
    assert decisions.types["subject"] == "VARCHAR"
    assert [(r["id"], r["subject"], r["subject_kind"]) for r in decisions.rows] == [
        ("x01", "0", "customer"),
        ("x02", "o03", "order"),
    ]


def test_kind_column_renders_through_kind_labels(spanning: Path) -> None:
    """`subject_kind` renders through `kind_labels` (claim 15)."""
    config = source_config(_DECISIONS, kind_labels={"customer": "Client"})
    decisions = export_tables(spanning, config)["decisions"]
    assert [r["subject_kind"] for r in decisions.rows] == ["Client", "order"]


def test_tracked_any_kind_reference_projects_current_pair(spanning: Path) -> None:
    """`queues` over `engine__queue` omits nothing tracked and projects
    `head` / `head_kind` as q02's current `k02` / `customer` (claim 15)."""
    sink = RecordingNoticeSink()
    config = source_config(SourceTableDecl(name="queues", kind="engine__queue"))
    queues = export_tables(spanning, config, sink)["queues"]
    assert sink.notices == []
    rows = by_id(queues)
    assert (rows["q02"]["head"], rows["q02"]["head_kind"]) == ("k02", "customer")
    assert (rows["q01"]["head"], rows["q01"]["head_kind"]) == (None, None)


@pytest.mark.parametrize(
    ("columns", "expected"),
    [
        (("prop__subject",), ["id", "subject"]),
        (("ref_kind__subject",), ["id", "subject_kind"]),
    ],
)
def test_reference_and_kind_column_select_independently(
    spanning: Path, columns: tuple[str, ...], expected: list[str]
) -> None:
    """`prop__subject` and `ref_kind__subject` select independently; omitting
    `subject_kind` is legal (claim 16)."""
    config = source_config(
        SourceTableDecl(name="decisions", kind="engine__decision", columns=columns)
    )
    assert list(export_tables(spanning, config)["decisions"].types) == expected


def test_reference_and_kind_column_rename_independently(spanning: Path) -> None:
    """A `rename` of `ref_kind__subject` alone renames the kind column and
    leaves `subject` (claim 16)."""
    config = source_config(
        SourceTableDecl(
            name="decisions",
            kind="engine__decision",
            rename={"ref_kind__subject": "subject_type"},
        )
    )
    decisions = export_tables(spanning, config)["decisions"]
    assert "subject" in decisions.types
    assert "subject_kind" not in decisions.types
    assert [r["subject_type"] for r in decisions.rows] == ["customer", "order"]


def test_slice_only_any_kind_reference_omitted_with_its_kind_column(
    tmp_path: Path,
) -> None:
    """A slice_only any-kind property is omitted with its kind column under
    one notice (claim 17, omission half; the spanning fixture carries no
    slice_only any-kind reference, so this reads the builder emit)."""
    sink = RecordingNoticeSink()
    config = source_config(SourceTableDecl(name="bookings", kind=REBOOKING_KIND))
    bookings = export_tables(build_slice_only_kind_column_emit(tmp_path), config, sink)
    columns = bookings["bookings"].types
    assert "rebooked_to" not in columns
    assert "rebooked_to_kind" not in columns
    assert len(sink.notices) == 1
    assert "'prop__rebooked_to'" in sink.notices[0].message


# ---------------------------------------------------------------------------
# Engine-written columns (claim 19)
# ---------------------------------------------------------------------------


def test_engine_written_columns_project_typed_as_declared(spanning: Path) -> None:
    """`state__<L>`, `run__<L>` and `capacity__units` project under their
    property names, typed as the sidecar declares them (claim 19)."""
    config = source_config(_CUSTOMERS, SourceTableDecl(name="couriers", kind="courier"))
    tables = export_tables(spanning, config)
    projected = (
        ("customers", "customer", "state__loyalty"),
        ("customers", "customer", "run__loyalty"),
        ("couriers", "courier", "capacity__units"),
    )
    with open_emit(spanning) as emit:
        for table, kind, column in projected:
            declared = emit.sidecar.column(f"records__{kind}", f"prop__{column}")
            assert tables[table].types[column] == declared.type
    assert [r["capacity__units"] for r in tables["couriers"].rows] == [2, 1]


def test_slice_only_engine_written_columns_omitted_with_a_notice(
    spanning: Path,
) -> None:
    """`couriers` omits `capacity__retiring` and `customers` omits
    `entered__loyalty`, each with a notice (claim 19)."""
    sink = RecordingNoticeSink()
    config = source_config(_CUSTOMERS, SourceTableDecl(name="couriers", kind="courier"))
    tables = export_tables(spanning, config, sink)
    assert "capacity__retiring" not in tables["couriers"].types
    assert "entered__loyalty" not in tables["customers"].types
    messages = [notice.message for notice in sink.notices]
    assert len(messages) == 2
    assert any("'customers'" in m and "'prop__entered__loyalty'" in m for m in messages)
    assert any(
        "'couriers'" in m and "'prop__capacity__retiring'" in m for m in messages
    )


# ---------------------------------------------------------------------------
# Junction: `join_index` and order (claims 20, 21)
# ---------------------------------------------------------------------------


def test_junction_projects_join_index_bigint_in_member_order(spanning: Path) -> None:
    """`holders` carries `join_index` as `BIGINT` (claim 20) and orders r01's
    o02 (join_index 0) before o01 (join_index 1), against element order
    (claim 21)."""
    config = source_config(SourceTableDecl(name="holders", membership=_HOLDERS_REF))
    holders = export_tables(spanning, config)["holders"]
    assert holders.types["join_index"] == "BIGINT"
    assert [(r["join_index"], r["subject_id"]) for r in holders.rows] == [
        (0, "o02"),
        (1, "o01"),
    ]


@pytest.mark.parametrize(
    ("columns", "rename", "expected"),
    [
        (("join_index", "member__subject__id"), None, "join_index"),
        (("member__subject__id",), None, None),
        (None, {"join_index": "position"}, "position"),
    ],
    ids=["selected", "omitted", "renamed"],
)
def test_junction_join_index_selectable_omittable_renameable(
    spanning: Path,
    columns: tuple[str, ...] | None,
    rename: dict[str, str] | None,
    expected: str | None,
) -> None:
    """`join_index` is selectable, omittable and renameable (claim 20)."""
    config = source_config(
        SourceTableDecl(
            name="holders", membership=_HOLDERS_REF, columns=columns, rename=rename
        )
    )
    types = export_tables(spanning, config)["holders"].types
    assert ("join_index" in types) == (expected == "join_index")
    if expected is not None:
        assert types[expected] == "BIGINT"


# ---------------------------------------------------------------------------
# `updated_at` is the recorded trail (claims 40, 41)
# ---------------------------------------------------------------------------


def test_updated_at_renders_the_recorded_trail(spanning: Path) -> None:
    """k02's `updated_at` renders sim time 15 (its recorded trail), not its
    physical `last_mutation_sim_time` 70 (claim 40)."""
    config = source_config(_CUSTOMERS)
    with open_emit(spanning) as emit:
        physical = emit.query(
            'SELECT "last_mutation_sim_time" FROM "records__customer"'
            ' WHERE "record_id" = ?',
            ("k02",),
        )
        raw = raw_updated_at(
            emit, spec_sql(full_specs(emit, config, discard_notice_sink), "customers")
        )
    assert physical == [(70,)]
    assert raw["k02"] == 15


def test_final_window_updated_at_equals_the_full_export(spanning: Path) -> None:
    """The windowed compile's final-window `updated_at` equals the full
    export's on every customer, raw sim time and rendered (claim 41)."""
    config = source_config(_CUSTOMERS)
    with open_emit(spanning) as emit:
        full_sql = spec_sql(full_specs(emit, config, discard_notice_sink), "customers")
        window_sql = spec_sql(
            windowed_specs(emit, config, final_window(emit)), "customers"
        )
        full_raw = raw_updated_at(emit, full_sql)
        window_raw = raw_updated_at(emit, window_sql)
        full_rendered = run_table(emit, full_sql)
        window_rendered = run_table(emit, window_sql)
    assert set(full_raw) == {"k01", "k02"}
    assert window_raw == full_raw
    assert {r["id"]: r["updated_at"] for r in window_rendered.rows} == {
        r["id"]: r["updated_at"] for r in full_rendered.rows
    }


# ---------------------------------------------------------------------------
# Row-duplicated emit (claim 42, state-table half)
# ---------------------------------------------------------------------------


def test_duplicated_records_row_carried_as_many_times(tmp_path: Path) -> None:
    """Over `DUPLICATED_K01_ROW`, `customers` has 3 rows, k01 twice
    (claim 42, state-table half)."""
    write_spanning(tmp_path, DUPLICATED_K01_ROW)
    customers = export_tables(tmp_path, source_config(_CUSTOMERS))["customers"]
    assert sorted(str(r["id"]) for r in customers.rows) == ["k01", "k01", "k02"]


@pytest.mark.parametrize(
    "defect",
    [DUPLICATED_K01_ROW, CONFLICTING_K01_ROW],
    ids=["duplicated", "conflicting"],
)
def test_windowed_export_repeats_no_row_over_a_duplicated_target(
    tmp_path: Path, defect: Defect
) -> None:
    """Over a duplicated or conflicting-key customer k01, the final-window
    compile of `orders` and an `order` log gives the full export's row counts
    (orders 3, log 7) — the spine read is one row per record, so a referencing
    row never fans out — and two windowed runs are identical."""
    write_spanning(tmp_path, defect)
    config = source_config(
        SourceTableDecl(name="orders", kind="order"),
        keys=_RECORD_INDEX_CUSTOMERS,
        events=SourceEventsDecl(
            name="log", sources=(SourceEventSourceDecl(kind="order"),)
        ),
    )
    full = export_tables(tmp_path, config)
    with open_emit(tmp_path) as emit:
        window = final_window(emit)
    first, second = (window_tables(tmp_path, config, window) for _ in range(2))
    counts = {name: len(table.rows) for name, table in first.items()}
    assert counts == {name: len(table.rows) for name, table in full.items()}
    assert counts == {"orders": 3, "log": 7}
    assert first == second


# ---------------------------------------------------------------------------
# Never-started lifecycle (claim 55, source state table)
# ---------------------------------------------------------------------------


def test_never_started_lifecycle_state_and_run(spanning: Path) -> None:
    """o03 shows `state__fulfilment` `placed` at a `slice_at`-free export and,
    before its lifecycle starts — a windowed compile ending at 30 —
    `state__fulfilment` NULL with `run__fulfilment` 0 (claim 55, source
    state table)."""
    config = source_config(SourceTableDecl(name="orders", kind="order"))
    full = by_id(export_tables(spanning, config)["orders"])
    early = by_id(window_tables(spanning, config, window_from_zero(30))["orders"])
    assert (full["o03"]["state__fulfilment"], full["o03"]["run__fulfilment"]) == (
        "placed",
        1,
    )
    assert (early["o03"]["state__fulfilment"], early["o03"]["run__fulfilment"]) == (
        None,
        0,
    )


# ---------------------------------------------------------------------------
# Row selection on source column names (claims 23, 27)
# ---------------------------------------------------------------------------


def test_origin_where_selects_the_same_records_on_every_unit(spanning: Path) -> None:
    """`where: {origin: listed}` over `courier` selects r01 alone in a state
    table, an events source and the `capacity__holders` junction (owner r01's
    rows only), where `arrives:agency` selects none of r01's (claim 23)."""
    listed = {"origin": "listed"}
    config = source_config(
        SourceTableDecl(name="couriers", kind="courier", where=listed),
        SourceTableDecl(name="holders", membership=_HOLDERS_REF, where=listed),
        SourceTableDecl(
            name="agency_holders",
            membership=_HOLDERS_REF,
            where={"origin": "arrives:agency"},
        ),
        events=SourceEventsDecl(
            name="log", sources=(SourceEventSourceDecl(kind="courier", where=listed),)
        ),
    )
    tables = export_tables(spanning, config)
    assert [r["id"] for r in tables["couriers"].rows] == ["r01"]
    assert [r["courier_id"] for r in tables["holders"].rows] == ["r01", "r01"]
    assert tables["agency_holders"].rows == []
    assert {r["item_id"] for r in tables["log"].rows} == {"r01"}
    unselected = log_rows(spanning, SourceEventSourceDecl(kind="courier"))
    assert {r["item_id"] for r in unselected} == {"r01", "r02"}


def test_origin_split_events_sources_partition_customer_events(
    spanning: Path,
) -> None:
    """Two customer events sources split by `origin: listed` /
    `origin: [arrives:signup]` each carry exactly their origin's records,
    and together the customer events of one unsplit source (claim 27)."""
    split = log_rows(
        spanning,
        SourceEventSourceDecl(
            kind="customer", item_type="listed", where={"origin": "listed"}
        ),
        SourceEventSourceDecl(
            kind="customer",
            item_type="signup",
            where={"origin": ["arrives:signup"]},
        ),
    )
    whole = log_rows(spanning, SourceEventSourceDecl(kind="customer"))
    assert {(r["item_type"], r["item_id"]) for r in split} == {
        ("listed", "k01"),
        ("signup", "k02"),
    }
    assert sorted(map(event_content, split)) == sorted(map(event_content, whole))


# ---------------------------------------------------------------------------
# The event log: membership audit, any-kind pairs, null entries (claims 22,
# 33, 36, 38)
# ---------------------------------------------------------------------------


def test_membership_events_source_audits_join_index_first(spanning: Path) -> None:
    """A membership events source over `capacity__holders` audits
    `join_index` by default, first in `changes`: `[null, "<n>"]` on a join,
    `["<n>", null]` on a leave (claim 22)."""
    rows = log_rows(spanning, SourceEventSourceDecl(membership=_HOLDERS_REF))
    assert [r["event"] for r in rows] == ["create", "create", "destroy"]
    for row in rows:
        changes = changes_of(row)
        assert next(iter(changes)) == "join_index"
        old, new = changes["join_index"]
        value = new if row["event"] == "create" else old
        assert (old if row["event"] == "create" else new) is None
        assert isinstance(value, str)
        assert value.isdigit()


def test_tracked_any_kind_updates_carry_split_id_and_kind(spanning: Path) -> None:
    """q02's updates carry `head` / `head_kind` as (`o03`, `order`) then
    (`k02`, `customer`), never `<kind>:<id>` text (claim 33)."""
    rows = log_rows(spanning, SourceEventSourceDecl(kind="engine__queue"))
    updates = [changes_of(r) for r in item_rows(rows, "q02", "update")]
    assert [(c["head"], c["head_kind"]) for c in updates] == [
        ([None, "o03"], [None, "order"]),
        (["o03", "k02"], ["order", "customer"]),
    ]


def test_never_started_lifecycle_absent_at_create_entered_at_start(
    spanning: Path,
) -> None:
    """o03's `create` carries no `state__fulfilment` entry and `run__fulfilment`
    `[null, "0"]`; its start update carries `state__fulfilment`
    `[null, "placed"]` (claim 36)."""
    rows = log_rows(spanning, SourceEventSourceDecl(kind="order"))
    [create] = item_rows(rows, "o03", "create")
    assert "state__fulfilment" not in changes_of(create)
    assert changes_of(create)["run__fulfilment"] == [None, "0"]
    starts = [
        changes_of(r)
        for r in item_rows(rows, "o03", "update")
        if "state__fulfilment" in changes_of(r)
    ]
    assert starts[0]["state__fulfilment"] == [None, "placed"]


def test_create_with_every_audited_value_null_emits_empty_changes(
    spanning: Path,
) -> None:
    """q01's `create` auditing only its NULL `head` still emits, with
    `changes = {}` (claim 38)."""
    rows = log_rows(
        spanning, SourceEventSourceDecl(kind="engine__queue", only=("head",))
    )
    [create] = item_rows(rows, "q01", "create")
    assert changes_of(create) == {}


def test_deactivation_changeset_is_the_fixed_pair(tmp_path: Path) -> None:
    """t002's deactivation `update` is the fixed soft-delete pair, unchanged
    by null-entry drops (claim 38; the spanning fixture deactivates no
    record, so this reads the events builder emit)."""
    rows = log_rows(
        build_events_test_emit(tmp_path), SourceEventSourceDecl(kind="ticket")
    )
    [deactivation] = item_rows(rows, "t002", "update")
    assert changes_of(deactivation) == {
        "active": ["true", "false"],
        "deactivated_at": [None, "2024-01-01 00:00:00.180000"],
    }


# ---------------------------------------------------------------------------
# A zero-row engine kind (claim 54, source half)
# ---------------------------------------------------------------------------


def test_zero_row_engine_kind_emits_empty_tables_and_no_events(
    spanning: Path,
) -> None:
    """A state table, a junction and events sources over `engine__pairing`
    emit empty tables and no events (claim 54, source half)."""
    pairs = MembershipRef(kind="engine__pairing", property="pairs")
    config = source_config(
        SourceTableDecl(name="pairings", kind="engine__pairing"),
        SourceTableDecl(name="pairs", membership=pairs),
        events=SourceEventsDecl(
            name="log",
            sources=(
                SourceEventSourceDecl(kind="engine__pairing"),
                SourceEventSourceDecl(membership=pairs),
            ),
        ),
    )
    tables = export_tables(spanning, config)
    assert set(tables) == {"pairings", "pairs", "log"}
    assert all(table.rows == [] for table in tables.values())


# ---------------------------------------------------------------------------
# Determinism (claim 75, source half)
# ---------------------------------------------------------------------------

_DETERMINISM_CONFIG = """\
title: Test export
mode: source
keys:
  customer: record_index
  courier: record_index
source:
  tables:
    - name: customers
      kind: customer
    - name: orders
      kind: order
    - name: holders
      membership: {kind: courier, property: capacity__holders}
  events:
    name: log
    sources:
      - kind: customer
      - kind: order
"""
"""State tables, a junction, the event log and two elections."""

_WHOLE_RUN_RANGE = ("2024-01-01", "2024-01-02")
"""A `--from` / `--to` range covering the spanning run (every sim time falls
on 2024-01-01 under its `runtime` anchor)."""


def cli_export(
    emit_dir: Path,
    config_path: Path,
    out: Path,
    fmt: str,
    windowed: bool,
    capsys: pytest.CaptureFixture[str],
) -> str:
    """Export through the CLI, full or over `_WHOLE_RUN_RANGE`; return stderr.

    The CLI renders every notice to stderr, so its stderr is the
    invocation's notice sequence.
    """
    capsys.readouterr()
    if windowed:
        code = cmd_export(
            emit_dir,
            config_path,
            out,
            fmt,
            range_from=_WHOLE_RUN_RANGE[0],
            range_to=_WHOLE_RUN_RANGE[1],
        )
    else:
        if fmt == "csv":
            out.mkdir()
        code = cmd_export(emit_dir, config_path, out, fmt)
    assert code == 0
    return capsys.readouterr().err


def csv_files(out: Path) -> dict[str, bytes]:
    """Every file a CSV export wrote, by name, as bytes."""
    return {path.name: path.read_bytes() for path in sorted(out.iterdir())}


@pytest.mark.parametrize("windowed", [False, True], ids=["full", "windowed"])
@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_two_source_exports_are_identical(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fmt: str, windowed: bool
) -> None:
    """Two exports of one source config are byte-identical as CSV and
    content-identical as DuckDB (tables, column names and types, rows in
    order), full and windowed, with identical notice sequences (claim 75,
    source half)."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, None)
    config_path = tmp_path / "source.yaml"
    config_path.write_text(_DETERMINISM_CONFIG, encoding="utf-8")
    target = "out" if fmt == "csv" else "out.duckdb"
    runs: list[tuple[str, dict[str, bytes] | list[DuckDBTable]]] = []
    for run in ("first", "second"):
        (tmp_path / run).mkdir()
        out = tmp_path / run / target
        notices = cli_export(emit_dir, config_path, out, fmt, windowed, capsys)
        content = csv_files(out) if fmt == "csv" else duckdb_content(out)
        runs.append((notices, content))
    (first_notices, first_content), (second_notices, second_content) = runs
    assert first_content
    assert second_notices == first_notices
    assert second_content == first_content

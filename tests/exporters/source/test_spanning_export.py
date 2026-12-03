"""Source state and junction tables over the spanning fixture
(`_support/spanning.py`): the contract-added columns, engine-written columns,
`join_index` and the junction order, `updated_at` as the recorded trail, a
row-duplicated emit, and a never-started lifecycle.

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
from typing import TYPE_CHECKING

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import DUPLICATED_K01_ROW, write_spanning

from fabulexa_forge.anchor import render_anchor_temporal_expr, resolve_effective_anchor
from fabulexa_forge.config.models import (
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceTableDecl,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.engine import (
    build_source_query_specs,
    build_windowed_source_query_specs,
)
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import REBOOKING_KIND, build_slice_only_kind_column_emit

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.exporters.query_spec import QuerySpec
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


def source_config(
    *tables: SourceTableDecl,
    keys: "dict[str, KeySurface] | None" = None,
    kind_labels: "dict[str, str] | None" = None,
) -> ExportConfig:
    """A `mode: source` config over `tables`."""
    return ExportConfig(
        mode="source",
        source=SourceConfig(tables=tables, kind_labels=kind_labels),
        keys=keys,
    )


def resolved_anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor, resolved the way the engine does."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the spanning fixture declares a runtime block"
    return anchor


def run_table(emit: Emit, sql: str) -> RenderedTable:
    """Run one compiled SELECT, reading its column types through DESCRIBE."""
    types = {str(row[0]): str(row[1]) for row in emit.query(f"DESCRIBE {sql}", ())}
    rows = [dict(zip(types, row)) for row in emit.query(sql, ())]
    return RenderedTable(types=types, rows=rows)


def full_specs(
    emit: Emit, config: ExportConfig, notice_sink: NoticeSink
) -> tuple[QuerySpec, ...]:
    """The full-export compile of `config` over the open emit."""
    election = resolve_election(emit.sidecar, config.keys)
    plan = build_source_plan(emit, config, resolved_anchor(emit), election, notice_sink)
    return build_source_query_specs(plan)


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


def window_from_zero(end_ns: int) -> Window:
    """The half-open window [0, end_ns)."""
    return Window(index=None, start_ns=0, end_ns=end_ns, label="")


def final_window(emit: Emit) -> Window:
    """The final window: from 0 to just past the trunk's `slice_at`."""
    slice_at = emit.sidecar.branches()[0].slice_at
    assert slice_at is not None, "the spanning trunk is sliced"
    return window_from_zero(slice_at + 1)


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
    assert [(r["join_index"], r["holder_id"]) for r in holders.rows] == [
        (0, "o02"),
        (1, "o01"),
    ]


@pytest.mark.parametrize(
    ("columns", "rename", "expected"),
    [
        (("join_index", "member__holder__id"), None, "join_index"),
        (("member__holder__id",), None, None),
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

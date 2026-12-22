"""Emit + config scaffold for tier-2 shaped-playback tests (Phase 10+).

One emit exercises every class `tables()` must classify, for both a
dimensional shape and a declared source shape:
  - records__gadget: untracked, role 'dimension' -> a `state` table in a
      source shape (always `snapshot`-delivered); a records-grain type-1
      dim in a dimensional shape.
  - records__shipment: untracked, role 'fact', s1 deactivated at 1 -> a
      `state` table in a source shape; a records-grain fact in a
      dimensional shape.
  - records__widget: tracked (prop__status), 2 history points (sim_time 0,
      10) -> a `state` table plus an event-log source in a source shape
      (the log `append`-delivered); also a history_point fact and an SCD-2
      dim in a dimensional shape.
  - membership__widget__parts: 2 rows — one still-open interval
      (joined_sim_time=5, no leave) and one closed interval
      (joined_sim_time=2, left_sim_time=8) exercising extract-on-change
      left_at horizon-masking -> a `junction` table in a source shape (always
      `append`-delivered); a membership-grain table in a dimensional shape
      (the windowed-grain rule's rejection case).

A pre-format-15 scenario, rewritten onto declarations with the Doc 4-6 triage
mapping rules (docs/sprints/doc4-triage.md decision 1,
docs/sprints/doc6-triage.md decisions 1-2). Every id, time and value is the
old scenario's; what the contract forced is:

- Each kind is a declared type with one `listed` origin; each row carries
  `origin` `listed`, `origin_number` NULL. `gadget`, `widget`, `target` and
  `referrer` are role dimension, `shipment` role fact.
- `record_index` is dense per kind from 0 (§ Dense record index), so every
  one-row kind's row is 0 and `t2` is 1 (the old fixtures wrote 0/1/2 and
  1/1/1 across kinds, and `t2` at 2).
- Authors can no longer declare collections. The author collection
  `widget.parts` becomes `widget`'s `capacity__holders` on a unit-capacity
  `widget` (one unit, none allocated, not retiring, a declared fifo queue the
  schema requires); its element column `elem__name` carries over verbatim.
  `capacity__queue` is never NULL (C24), so one `engine__queue` row `q0`,
  created with w1 at 0, is the queue it names.
- The capacity block's three tracked columns get a creation-seed history row
  on w1 at its `created_sim_time` (0), so both emits pass conformance.
  `prop__capacity__retiring` is slice_only: the truncated tape drops it,
  which `write_state_test_emit`'s `truncated` flag mirrors for the
  interior-T oracle.
- `join_index` is dense per owner by `joined_sim_time`: nut (joined 2) is 0,
  bolt (joined 5) is 1.
- s1 is created at 0 and deactivated at 1, its one content change, so its
  `last_mutation_sim_time` (1) is distinct from its `created_sim_time`: a
  records fact windowed on the former lands in a different window from one
  windowed on the latter.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    reference_columns,
    write_emit,
)

from exporters.dimensional import test_selection as dimensional_selection
from fabulexa_forge.config.models import (
    ColumnDecl,
    DerivedSpec,
    DimensionalConfig,
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceDecl,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
    TableDecl,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    import duckdb

FORK_PATH = "trunk"

HOLDERS = "capacity__holders"
"""The collection the old author collection `widget.parts` maps to."""

_LISTED = (OriginDecl("listed", "listed"),)

_RUNTIME = {
    "runtime": {
        "timezone": "UTC",
        "start_datetime": "2024-01-01T00:00:00+00:00",
    },
}

_GADGET = TypeDecl(
    name="gadget",
    role="dimension",
    origins=_LISTED,
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_SHIPMENT = TypeDecl(
    name="shipment",
    role="fact",
    origins=_LISTED,
    properties=(
        prop_column(
            "prop__amount", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_WIDGET = TypeDecl(
    name="widget",
    role="dimension",
    origins=_LISTED,
    properties=(
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        HOLDERS: (
            {"name": "elem__name", "type": "VARCHAR"},
            {"name": "elem__claim", "type": "VARCHAR"},
            *member_columns("subject", ()),
        )
    },
)

_NO_SUBJECT: dict[str, object] = {
    "elem__claim": None,
    "member__subject__kind": None,
    "member__subject__id": None,
}
"""The contract's columns of a hold that names no record and no claim."""

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line; declared because capacity__queue references it.",
    columns=(),
    element_columns={"waiters": ()},
)

_UNIT: dict[str, object] = {
    "prop__capacity__units": 1,
    "prop__capacity__allocated": 0,
    "prop__capacity__retiring": False,
    "prop__capacity__queue": "q0",
    "ref_index__capacity__queue": 0,
}
"""w1's capacity block: one unit, none allocated, waiting on `q0`."""

_QUEUE_ROWS = [structural_row("q0", 0, 0, 0, "engine", None)]
"""The one queue w1's capacity block names."""

_SLICE_ONLY_COLUMN = "prop__capacity__retiring"
"""The emit's one slice_only column, which the truncated tape drops."""


def _from_col(name: str, src: str) -> ColumnDecl:
    """Build a ColumnDecl projecting `src` verbatim into output column `name`."""
    return ColumnDecl(name=name, **{"from": src})


def _listed(
    record_id: str, created: int, last_mutation: int, **values: object
) -> dict[str, object]:
    """One active listed records row at record_index 0, plus its values."""
    return {
        **structural_row(record_id, 0, created, last_mutation, "listed", None),
        **values,
    }


def _capacity_seeds() -> list[dict[str, object]]:
    """w1's creation seeds for the capacity block's tracked columns."""
    return [
        history_row("widget", "w1", "capacity__units", 0, "1"),
        history_row("widget", "w1", "capacity__allocated", 0, "0"),
        history_row("widget", "w1", "capacity__queue", 0, "q0"),
    ]


def build_shaped_test_emit(tmp_path: "Path") -> "Path":
    """Build the shared shaped-playback test emit: gadget, shipment, widget,
    and widget's holders.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory), ready for open_emit.
    """
    write_emit(
        tmp_path,
        types=(_GADGET, _SHIPMENT, _WIDGET),
        engine_kinds=(_QUEUE,),
        rows={
            "records__gadget": [_listed("g1", 0, 0, prop__name="Widget-A")],
            "records__shipment": [
                _listed("s1", 0, 1, prop__amount="100", active=False, deactivated_at=1)
            ],
            "records__widget": [
                _listed("w1", 0, 10, prop__status="assembled", **_UNIT)
            ],
            "records__engine__queue": _QUEUE_ROWS,
            "history": [
                history_row("widget", "w1", "status", 0, "new"),
                history_row("widget", "w1", "status", 10, "assembled"),
                *_capacity_seeds(),
            ],
            f"membership__widget__{HOLDERS}": [
                membership_row("w1", 5, None, 1, {"elem__name": "bolt", **_NO_SUBJECT}),
                membership_row("w1", 2, 8, 0, {"elem__name": "nut", **_NO_SUBJECT}),
            ],
        },
        branches=[
            {"fork_path": FORK_PATH, "parent": None, "slice_at": 100, "replication": ""}
        ],
        extra=_RUNTIME,
    )
    return tmp_path


_TARGET = TypeDecl(
    name="target",
    role="dimension",
    origins=_LISTED,
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_REFERRER = TypeDecl(
    name="referrer",
    role="dimension",
    origins=_LISTED,
    properties=reference_columns(
        "target_id", "target", history_tracked=False, temporal_class="constant"
    ),
)


def build_fk_hop_test_emit(tmp_path: "Path") -> "Path":
    """A dedicated (non-shared) emit exercising an fk hop to a kind outside
    the shape's declared sources: records__referrer holds ref_index__target_id
    pointing at records__target, but no shape declared in this fixture module
    exports a target table of its own.

    records__target: t1 (created_sim_time=0), t2 (created_sim_time=50).
    records__referrer: r1 (created_sim_time=0), referencing t2 — physically
    ref_index__target_id=1 (t2's record_index). At T=0 t2 does not yet
    exist: the truncated presenter re-derives t2's own index (a later
    record's own key), while a lookup of t2's `name` through the hop reads
    the truncated `records__target` and finds no row, so a non-NULL name
    there would be a leak of the physical table.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory), ready for open_emit.
    """
    write_emit(
        tmp_path,
        types=(_TARGET, _REFERRER),
        rows={
            "records__target": [
                _listed("t1", 0, 0, prop__name="Target-A"),
                {
                    **structural_row("t2", 1, 50, 50, "listed", None),
                    "prop__name": "Target-B",
                },
            ],
            "records__referrer": [
                _listed("r1", 0, 0, prop__target_id="t2", ref_index__target_id=1)
            ],
        },
        branches=[
            {"fork_path": FORK_PATH, "parent": None, "slice_at": 100, "replication": ""}
        ],
    )
    return tmp_path


def fk_hop_shape_config() -> ExportConfig:
    """A dimensional shape declaring only `referrer` as a source — `target`
    is a kind the shape never declares, reached solely through referrer's
    ref_index__target_id column and a lookup of `target.name` through
    `prop__target_id`."""
    return ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="fact_referrer",
                    role="fact",
                    source=SourceDecl(grain="records", kind="referrer"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("target_index", "ref_index__target_id"),
                        ColumnDecl.model_validate(
                            {
                                "name": "target_name",
                                "lookup": {
                                    "to": "target",
                                    "property": "name",
                                    "path": ["prop__target_id"],
                                },
                            }
                        ),
                    ],
                ),
            ]
        ),
    )


def dimensional_shape_config() -> ExportConfig:
    """The dimensional shape: type-1 dim, records fact, membership fact.

    dim_gadget -> snapshot (type-1); fact_shipment -> upsert (reads the
    recorded trail, which advances); mem_widget_parts -> append (every
    channel invariant on a membership grain).
    """
    return ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="dim_gadget",
                    role="dim",
                    scd="type1",
                    source=SourceDecl(grain="records", kind="gadget"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("name", "prop__name"),
                    ],
                ),
                TableDecl(
                    name="fact_shipment",
                    role="fact",
                    source=SourceDecl(grain="records", kind="shipment"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("amount", "prop__amount"),
                        _from_col("mutated_at", "last_mutation_sim_time"),
                    ],
                ),
                TableDecl(
                    name="mem_widget_parts",
                    role="fact",
                    source=SourceDecl(
                        grain="membership", kind="widget", property=HOLDERS
                    ),
                    key=["record_id"],
                    columns=[
                        _from_col("record_id", "record_id"),
                        _from_col("part_name", "elem__name"),
                    ],
                ),
            ]
        ),
    )


def source_shape_config() -> ExportConfig:
    """The declared source shape over the fixture emit: three `state`
    tables (gadget, shipment, widget), one `junction` table
    (widget_parts), and an event log over widget's tracked history.

    Deterministic enumeration order (`tables` declaration order, the event
    log last): gadget, shipment, widget, widget_parts, widget_versions.
    Deliveries: every `state` table snapshots; the junction and the event
    log append.
    """
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(
                SourceTableDecl(name="gadget", kind="gadget"),
                SourceTableDecl(name="shipment", kind="shipment"),
                SourceTableDecl(name="widget", kind="widget"),
                SourceTableDecl(
                    name="widget_parts",
                    membership=MembershipRef(kind="widget", property=HOLDERS),
                ),
            ),
            events=SourceEventsDecl(
                name="widget_versions",
                sources=(SourceEventSourceDecl(kind="widget"),),
            ),
        ),
    )


def source_last_mutation_named_shape_config() -> ExportConfig:
    """A `state` table naming `last_mutation_sim_time` explicitly in
    `columns` — the source mode's one windowed refusal: opens (the full-export shape
    validates, `updated_at` is reconstructible for a full export), but the
    first `window()` ask raises `SourceColumnUnresolved` from the windowed
    plan build (`last_mutation_sim_time` is not reconstructible at a past
    horizon)."""
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(
                SourceTableDecl(
                    name="widget",
                    kind="widget",
                    columns=("last_mutation_sim_time",),
                ),
            )
        ),
    )


def windowable_dimensional_shape_config() -> ExportConfig:
    """A dimensional shape carrying every windowable class, no windowed-grain
    rejection: dim_gadget (type-1, snapshot), fact_shipment (records fact,
    append), fact_widget_status (history_point fact, append), and
    dim_widget_status (SCD-2, append)."""
    return ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="dim_gadget",
                    role="dim",
                    scd="type1",
                    source=SourceDecl(grain="records", kind="gadget"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("name", "prop__name"),
                    ],
                ),
                TableDecl(
                    name="fact_shipment",
                    role="fact",
                    source=SourceDecl(grain="records", kind="shipment"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("amount", "prop__amount"),
                        _from_col("mutated_at", "last_mutation_sim_time"),
                    ],
                ),
                TableDecl(
                    name="fact_widget_status",
                    role="fact",
                    source=SourceDecl(
                        grain="history_point", kind="widget", property="status"
                    ),
                    key=["record_id", "sim_time"],
                    columns=[
                        _from_col("record_id", "record_id"),
                        _from_col("sim_time", "sim_time"),
                        _from_col("status", "value"),
                    ],
                ),
                TableDecl(
                    name="dim_widget_status",
                    role="dim",
                    scd="type2",
                    source=SourceDecl(grain="records", kind="widget"),
                    key=["id", "valid_from"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("status", "prop__status"),
                        ColumnDecl(
                            name="valid_from",
                            derived=DerivedSpec(scd_window="valid_from"),
                        ),
                        ColumnDecl(
                            name="valid_to",
                            derived=DerivedSpec(scd_window="valid_to"),
                        ),
                    ],
                ),
            ]
        ),
    )


# ---------------------------------------------------------------------------
# Phase 12 (state): a dedicated emit whose every physical last_mutation_sim_time
# is self-consistent with its recorded trail (the bridging theorem's declared
# precondition — § Shaped state, The recorded trail) so state(T_slice) is
# value-identical to the full export on every lmst-sourced column too, not just
# the ones that avoid it.
# ---------------------------------------------------------------------------


def _drop_slice_only_sidecar(sidecar: dict[str, object]) -> dict[str, object]:
    """Drop the slice_only column from widget's records entry, as the
    truncated sidecar does."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == "records__widget":
            table["columns"] = [
                c for c in table["columns"] if c["name"] != _SLICE_ONLY_COLUMN
            ]
    return sidecar


def _drop_slice_only_database(conn: "duckdb.DuckDBPyConnection") -> None:
    """Drop the slice_only column from records__widget, as the truncated
    records relation does."""
    conn.execute(f'ALTER TABLE "records__widget" DROP COLUMN "{_SLICE_ONLY_COLUMN}"')


_TRUNCATED = Defect(
    "truncated tape: slice_only columns absent",
    sidecar=_drop_slice_only_sidecar,
    database=_drop_slice_only_database,
)
"""The truncated tape's one column deviation from a conformant emit
(derivations/truncated_tape.py: slice_only columns are absent)."""


def write_state_test_emit(
    dest: "Path",
    rows: "Mapping[str, Sequence[Mapping[str, object]]]",
    *,
    slice_at: int,
    truncated: bool,
) -> None:
    """Write an emit with build_state_test_emit's declarations.

    Shared with the interior-T materialized-truncated-emit test oracle, whose
    rows are the truncated relations at T: fewer rows survive, and
    `prop__capacity__retiring` (slice_only) is absent.

    Args:
        dest: The emit directory.
        rows: Table name -> rows. With `truncated`, records__widget rows carry
            no `prop__capacity__retiring`.
        slice_at: The trunk's `slice_at`.
        truncated: Write the truncated tape's shape (slice_only column absent).
    """
    if truncated:
        rows = {
            name: [{_SLICE_ONLY_COLUMN: None, **row} for row in table_rows]
            if name == "records__widget"
            else table_rows
            for name, table_rows in rows.items()
        }
    write_emit(
        dest,
        types=(_GADGET, _SHIPMENT, _WIDGET),
        engine_kinds=(_QUEUE,),
        rows=rows,
        branches=[
            {
                "fork_path": FORK_PATH,
                "parent": None,
                "slice_at": slice_at,
                "replication": "",
            }
        ],
        extra=_RUNTIME,
        defect=_TRUNCATED if truncated else None,
    )


def build_state_test_emit(tmp_path: "Path") -> "Path":
    """A dedicated emit for Phase 12 state() tests: gadget (type-1, self-
    consistent lmst), shipment (records fact, self-consistent lmst), widget
    (tracked prop__status, 3 history points at sim_time 0/10/20 -> "new" /
    "assembled" / "shipped", lmst=20 = its latest tracked history instant),
    widget's holders (bolt: joined=5 still open; nut: joined=2, left=15).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory), ready for open_emit.
    """
    write_state_test_emit(
        tmp_path,
        {
            "records__gadget": [_listed("g1", 0, 0, prop__name="Widget-A")],
            "records__shipment": [_listed("s1", 0, 0, prop__amount="100")],
            "records__widget": [_listed("w1", 0, 20, prop__status="shipped", **_UNIT)],
            "records__engine__queue": _QUEUE_ROWS,
            "history": [
                history_row("widget", "w1", "status", 0, "new"),
                history_row("widget", "w1", "status", 10, "assembled"),
                history_row("widget", "w1", "status", 20, "shipped"),
                *_capacity_seeds(),
            ],
            f"membership__widget__{HOLDERS}": [
                membership_row("w1", 5, None, 1, {"elem__name": "bolt", **_NO_SUBJECT}),
                membership_row("w1", 2, 15, 0, {"elem__name": "nut", **_NO_SUBJECT}),
            ],
        },
        slice_at=100,
        truncated=False,
    )
    return tmp_path


def state_dimensional_shape_config() -> ExportConfig:
    """The non-membership classes over build_state_test_emit: type-1 dim,
    SCD-2 dim, history_point fact, history_interval fact, and a records-grain
    fact projecting the tracked status current-as-of-T plus the (now
    self-consistent) recorded trail."""
    return ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="dim_gadget",
                    role="dim",
                    scd="type1",
                    source=SourceDecl(grain="records", kind="gadget"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("name", "prop__name"),
                    ],
                ),
                TableDecl(
                    name="fact_shipment",
                    role="fact",
                    source=SourceDecl(grain="records", kind="shipment"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("amount", "prop__amount"),
                        _from_col("mutated_at", "last_mutation_sim_time"),
                    ],
                ),
                TableDecl(
                    name="fact_widget_current",
                    role="fact",
                    source=SourceDecl(grain="records", kind="widget"),
                    key=["id"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("status", "prop__status"),
                        _from_col("mutated_at", "last_mutation_sim_time"),
                    ],
                ),
                TableDecl(
                    name="fact_widget_status",
                    role="fact",
                    source=SourceDecl(
                        grain="history_point", kind="widget", property="status"
                    ),
                    key=["record_id", "sim_time"],
                    columns=[
                        _from_col("record_id", "record_id"),
                        _from_col("sim_time", "sim_time"),
                        _from_col("status", "value"),
                    ],
                ),
                TableDecl(
                    name="fact_widget_interval",
                    role="fact",
                    source=SourceDecl(
                        grain="history_interval", kind="widget", property="status"
                    ),
                    key=["record_id", "sim_time"],
                    columns=[
                        _from_col("record_id", "record_id"),
                        _from_col("sim_time", "sim_time"),
                        _from_col("lead_sim_time", "lead_sim_time"),
                        _from_col("status", "value"),
                    ],
                ),
                TableDecl(
                    name="dim_widget_status",
                    role="dim",
                    scd="type2",
                    source=SourceDecl(grain="records", kind="widget"),
                    key=["id", "valid_from"],
                    columns=[
                        _from_col("id", "record_id"),
                        _from_col("status", "prop__status"),
                        ColumnDecl(
                            name="valid_from",
                            derived=DerivedSpec(scd_window="valid_from"),
                        ),
                        ColumnDecl(
                            name="valid_to",
                            derived=DerivedSpec(scd_window="valid_to"),
                        ),
                    ],
                ),
            ]
        ),
    )


def state_junction_shape_config() -> ExportConfig:
    """The membership-grain class over build_state_test_emit, isolated in its
    own shape (window() would refuse it wholesale with WindowKeyDuplicate —
    record_id is not unique on a membership grain, a data guard — so it is
    never mixed into state_dimensional_shape_config()); projects left_at for
    the leave-after-T masking assertion."""
    return ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                TableDecl(
                    name="mem_widget_parts",
                    role="fact",
                    source=SourceDecl(
                        grain="membership", kind="widget", property=HOLDERS
                    ),
                    key=["record_id"],
                    columns=[
                        _from_col("record_id", "record_id"),
                        _from_col("part_name", "elem__name"),
                        _from_col("left_at", "left_sim_time"),
                    ],
                ),
            ]
        ),
    )


def state_source_shape_config() -> ExportConfig:
    """The declared source shape over build_state_test_emit: three `state`
    tables (gadget, shipment, widget) and one `junction` table
    (widget_parts). Every `state` table's `state()` and windowed
    reconstruction are `snapshot`-delivered by construction."""
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(
                SourceTableDecl(name="gadget", kind="gadget"),
                SourceTableDecl(name="shipment", kind="shipment"),
                SourceTableDecl(name="widget", kind="widget"),
                SourceTableDecl(
                    name="widget_parts",
                    membership=MembershipRef(kind="widget", property=HOLDERS),
                ),
            )
        ),
    )


def state_source_events_shape_config() -> ExportConfig:
    """A log-only source shape over build_state_test_emit whose `events`
    block mixes a records source (widget) and a membership source
    (widget.parts) — the prefix-property test's fixture: membership
    reasons from its own row (no lag), unlike a records source's backward
    lag, so the tape-prefix property is exercised for both kinds in one
    log."""
    return ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            events=SourceEventsDecl(
                name="widget_versions",
                sources=(
                    SourceEventSourceDecl(kind="widget"),
                    SourceEventSourceDecl(
                        membership=MembershipRef(kind="widget", property=HOLDERS)
                    ),
                ),
            )
        ),
    )


def build_seeded_selection_emit(tmp_path: "Path") -> "Path":
    """`exporters.dimensional.test_selection`'s selection emit (one gadget;
    widgets w1/w2 and parts p1/p2 with statuses 'new'/'used'; `category`'s
    declared domain {A, B}), each tracked `status` seeded with its records
    value at its row's created_sim_time (each row's last mutation), so
    C6/C11/C13 hold.

    Args:
        tmp_path: Directory for the emit artifacts.

    Returns:
        tmp_path (the emit directory).
    """
    row = dimensional_selection._row
    # kind -> (record_id, record_index, created_sim_time, status) per row.
    tracked = {
        "widget": (("w1", 0, 10, "new"), ("w2", 1, 60, "used")),
        "part": (("p1", 0, 20, "new"), ("p2", 1, 70, "used")),
    }
    references = {"widget": dimensional_selection._REFERENCES_G1, "part": {}}
    rows: dict[str, list[dict[str, object]]] = {
        f"records__{kind}": [
            row(rid, index, created, {**references[kind], "prop__status": status})
            for rid, index, created, status in specs
        ]
        for kind, specs in tracked.items()
    }
    rows["records__gadget"] = [row("g1", 0, 0, {})]
    rows["history"] = [
        history_row(kind, rid, "status", created, status)
        for kind, specs in tracked.items()
        for rid, _, created, status in specs
    ]
    write_emit(
        tmp_path,
        types=[
            dimensional_selection._GADGET,
            dimensional_selection._WIDGET,
            dimensional_selection._PART,
        ],
        rows=rows,
        branches=[
            {"fork_path": FORK_PATH, "parent": None, "slice_at": 200, "replication": ""}
        ],
        extra={
            "enum_domains": {
                "gadget": {"category": enum_options("A", "B")},
                "widget": {"category": enum_options("A", "B")},
            }
        },
    )
    return tmp_path

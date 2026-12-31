"""Tier-2 shaped playback: a target export shape's tables per window or as of T.

`open_shaped_playback` binds a target shape (an `ExportConfig`) to an open emit, running
the mode's own full config validation sidecar-only at open — the same validation a full
export runs, reused rather than re-derived, so an invalid shape's `ExportError` passes
through unchanged and a valid shape opens having read no emit data.
`ShapedPlayback.tables()` reports the shape's declared output tables and their static
per-class/per-genre window-delivery class. `ShapedPlayback.window()` promotes the
incremental driver's own windowed compile verbatim — the same `Warehouse.window` /
`build_windowed_source_query_specs` call the driver's `export_window` makes, executed
against the head's emit connection instead of written to a file, optionally narrowed to
a `tables` selection (`_resolve_selection`) — so window content is the shipped
compile's, never reimplemented. `ShapedPlayback.state()` over a dimensional shape runs
the mode's full-export compile (window=None) against the truncated tape: the compile
indirection's `base_relations` mapping (one entry per sidecar base table, built from the
derivations-owned truncated-tape builders) plus the truncated sidecar view (a second
`Emit` composed over the head's own open connection), so every faithful builder
enumerates exactly the columns the truncated relations carry and the mode never sees a
horizon — the bridging theorem's realization. Over a source shape it runs the source
mode's horizon compile (`build_source_horizon_specs`) at T with the event log kept from
instant 0 — the same compile `window()` runs at a window's end — so its plan notices and
`elected-key-duplicate` notices are `window()`'s.

Layer-direction invariant: unlike the rest of `fabulexa_forge.playback`, this
module is the seam's one crossing into `exporters.*` / `config` — tier 2 wraps
the exporters' own compile surfaces rather than reimplementing their business
rules. Imports the reader, `derivations.guard`, `config.models`, `notices`, the
dimensional warehouse module, the source plan/engine modules,
`exporters.query_spec`, `exporters.supplements`, `incremental.windows`,
`fabulexa_forge.errors`, `fabulexa_forge.playback.errors`, and stdlib.

A dimensional shape is a warehouse (`exporters.dimensional.warehouse`): open
lists its tables (`Warehouse.delivery_classes` — the declared ones, then the
generated calendar, then the supplements, then the query tables, these checked by
their columns without reading data), and `window()` / `state()` ask it for
a resolved selection (`_resolve_selection`). Its supplements' files are read
(`load_supplements`, against the config's own `config_dir`) and gated exactly as
a full export gates them — reserved names, the TIMESTAMPTZ anchor rule, the
before-any-write cell probe — once, at open, so a bad supplement never opens a
head and no later ask reads a file. The calendar and the supplements are the same
whichever ask ranges over them; a selection naming only those opens no horizon
(`window()`) or truncated tape (`state()`) and emits no notice.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Literal

from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.exporters.dimensional.warehouse import Warehouse
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.horizon import WindowDelivery
from fabulexa_forge.exporters.query_spec import query_spec_arrow
from fabulexa_forge.exporters.source.engine import (
    build_source_horizon_specs,
    build_windowed_source_query_specs,
    require_source_anchor,
    source_window_delivery,
)
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.refusal import refuses
from fabulexa_forge.reader.emit import Emit, pin_session_timezone

if TYPE_CHECKING:
    from collections.abc import Collection

    import pyarrow as pa

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.notices import NoticeSink

_SOURCE_ANCHOR_REQUIRED_MSG = (
    "a source shape requires a resolved effective anchor: source renders"
    " wallclock timestamps for every structural sim-time column;"
    " supply rebase.base_date/timezone or rely on the sidecar runtime anchor"
)

_WINDOW_BOUNDS_INVALID_MSG = (
    "invalid window bounds: start_sim_time={start} must be >= 0 and"
    " end_sim_time={end} must be >= start_sim_time"
)

_STATE_TIME_INVALID_MSG = (
    "invalid state position: at_sim_time={at_sim_time} must be >= 0"
)

_SELECTION_IS_STR_MSG = (
    "tables must be a collection of table names, not a str: {value!r}"
)
_SELECTION_EMPTY_MSG = "tables must name at least one declared table"
_SELECTION_UNKNOWN_MSG = (
    "tables names no declared output table: {unknown}; declared: {names}"
)


@dataclass(frozen=True)
class ShapedTable:
    """One output table of a shaped answer.

    name: the shape's output table name, exactly as its full export names it
        (author-declared for a dimensional shape; genre-derived and
        `rename`-mapped for a source shape).
    delivery: how a caller lands this relation — its ShapedTableDecl's
        window_delivery for window(); 'snapshot' for every table of state().
    table: the relation, typed at zero rows, under the full export's column
        list; a dimensional window() delta is ordered by every projected
        column in declared order.
    """

    name: str
    delivery: WindowDelivery
    table: "pa.Table"


@dataclass(frozen=True)
class ShapedTableDecl:
    """One declared output table of the shape — knowable at open, no data read.

    name: the shape's output table name, exactly as its full export names it.
    window_delivery: the table's delivery class under window() — a pure
        function of the declaration and the sidecar, never a refusal. For a
        dimensional shape (`windowing.window_delivery_class`): 'snapshot'
        replaces the table with state(T2 - 1); 'upsert' delivers the rows
        of state(T2 - 1) absent from state(T1 - 1), reconciled by the
        table's declared key; 'append' is an upsert whose delta never
        revises an earlier window's row. A source shape
        (`source.engine.source_window_delivery`): state and junction tables
        'snapshot', the event log 'append'. This is the only delivery fact
        a caller needs before its first ask (sink provisioning, DDL, topic
        setup).
    """

    name: str
    window_delivery: WindowDelivery


def _delivery_for_write_mode(
    write_mode: Literal["create", "append", "replace", "upsert"],
) -> WindowDelivery:
    """Map a windowed QuerySpec's write_mode to a ShapedTable delivery class.

    A windowed compile never tags a spec 'create'.

    Args:
        write_mode: The compiled spec's write_mode.

    Returns:
        'append' / 'upsert' for the same-named write modes; 'snapshot' for
        'replace'.
    """
    if write_mode == "append" or write_mode == "upsert":
        return write_mode
    if write_mode == "replace":
        return "snapshot"
    raise AssertionError(
        f"unreachable: a windowed compile tagged write_mode={write_mode!r}"
    )


def _resolve_selection(
    tables: "Collection[str] | None",
    table_decls: tuple[ShapedTableDecl, ...],
) -> frozenset[str] | None:
    """Run the three selection gates; return the selected name set.

    Gate order: a bare `str` (refused before any name is read — a str is a
    Collection of its characters), empty, unknown name. Set semantics: a
    repeated name selects its table once.

    Args:
        tables: The caller's selection, or None for the whole shape.
        table_decls: The head's `tables()`.

    Returns:
        The selected names as a frozenset, or None when `tables` is None.

    Raises:
        PlaybackError: `_SELECTION_IS_STR_MSG` with the value;
            `_SELECTION_EMPTY_MSG`; `_SELECTION_UNKNOWN_MSG` with `unknown`
            the unknown names sorted and comma-joined and `names` the
            declared names in tables() order, comma-joined.
    """
    if tables is None:
        return None
    if isinstance(tables, str):
        raise PlaybackError(_SELECTION_IS_STR_MSG.format(value=tables))
    selected = frozenset(tables)
    if not selected:
        raise PlaybackError(_SELECTION_EMPTY_MSG)
    declared_names = tuple(table_decl.name for table_decl in table_decls)
    unknown = selected - frozenset(declared_names)
    if unknown:
        raise PlaybackError(
            _SELECTION_UNKNOWN_MSG.format(
                unknown=", ".join(sorted(unknown)),
                names=", ".join(declared_names),
            )
        )
    return selected


def _open_source(
    config: "ExportConfig",
    emit: "Emit",
    anchor: "EffectiveAnchor",
    notice_sink: "NoticeSink",
    election: "Election",
) -> tuple[ShapedTableDecl, ...]:
    """Run the source mode's full config validation and derive `tables()`.

    Calls `build_source_plan(emit, config, anchor, election, windowed=False,
    notice_sink)` exactly once — the mode's complete validation surface,
    plan-time uniqueness guards included, notices emitted exactly once —
    and maps units to `ShapedTableDecl(name, source_window_delivery(unit))`,
    `tables` declaration order, event log last.

    Open validates the FULL-export shape. A config whose `columns` /
    `rename` names `last_mutation_sim_time` therefore opens and serves
    `state()`; its first `window()` ask refuses with `PlaybackRefused`,
    chained from the windowed plan build's `SourceColumnUnresolved` — the
    source mode's one windowed refusal, surfaced as a plan-time error
    rather than a decl field (the refusal is
    per-column, not per-table-class; a dimensional decl's class is never a
    refusal).

    Args:
        config: The export config (mode='source').
        emit: The open emit.
        anchor: The resolved effective anchor.
        notice_sink: Receiver for plan notices.
        election: The resolved key-election view.

    Returns:
        One ShapedTableDecl per output table.

    Raises:
        ExportError: A source business rule fails (the full plan-time
            surface, § build_source_plan).
        TemporalClassUnavailableError: Propagated.
    """
    plan = build_source_plan(emit, config, anchor, election, notice_sink)
    decls = [
        ShapedTableDecl(name=unit.name, window_delivery=source_window_delivery(unit))
        for unit in plan.tables
    ]
    if plan.events is not None:
        decls.append(
            ShapedTableDecl(
                name=plan.events.name,
                window_delivery=source_window_delivery(plan.events),
            )
        )
    return tuple(decls)


class ShapedPlayback:
    """A shaped tape head: the target shape's tables per window or as of T."""

    def __init__(
        self,
        emit: "Emit",
        config: "ExportConfig",
        anchor: "EffectiveAnchor | None",
        notice_sink: "NoticeSink",
        table_decls: tuple[ShapedTableDecl, ...],
        election: "Election",
        warehouse: "Warehouse | None",
    ) -> None:
        """Bind a shaped head to its table decls and, dimensional, its warehouse.

        Args:
            emit: The open emit.
            config: The target shape.
            anchor: The resolved effective anchor, or None.
            notice_sink: Receiver for every compile's plan notices.
            table_decls: The shape's tables, `tables()`.
            election: The resolved election.
            warehouse: The dimensional shape's warehouse, its calendar and
                supplements compiled at open; None for a source shape.
        """
        self._emit = emit
        self._config = config
        self._anchor = anchor
        self._notice_sink = notice_sink
        self._election = election
        self._warehouse = warehouse
        self._table_decls = table_decls

    def tables(self) -> tuple[ShapedTableDecl, ...]:
        """The shape's declared output tables, in the shape's canonical
        order: config declaration order for a dimensional shape (the source
        mode's deterministic full-export enumeration order for a source
        shape), followed by `ShapedTableDecl(DATE_DIMENSION_TABLE_NAME,
        'snapshot')` when the shape declares `date_dimension`, then one
        `ShapedTableDecl(name, 'snapshot')` per supplement, then one per query
        table, each in declaration order — the union the per-ask selection
        gates range over.

        Returns:
            One ShapedTableDecl per table window() and state() will deliver,
            independent of data (the declared-but-empty rule) — name and
            static window delivery class, so a caller can provision sinks
            before any ask.
        """
        return self._table_decls

    @refuses
    def window(
        self,
        start_sim_time: int,
        end_sim_time: int,
        tables: "Collection[str] | None" = None,
    ) -> tuple[ShapedTable, ...]:
        """The selected tables for the half-open window [start, end).

        Stateless: the caller owns the frontier and the grouping. The
        horizon compile runs for the selected tables only — per-table
        compile, data guards, and materialization — while every declaration
        still resolves against the full config. The start horizon is opened
        only when the selection is delta-bearing (some selected table's
        class is 'upsert' or 'append'; the source event log). The answer for
        a table is identical whichever selection it is asked in (projection
        invariance). The selection resolves over the union (declared tables,
        the calendar, the supplements, and the query tables), which the warehouse
        answers (`Warehouse.window`): the declared tables compiled as above and, with
        `date_dimension`, checked against the declared range before any relation
        materializes (a violation refuses the whole ask atomically), then the
        calendar and the supplements as 'snapshot' with their whole relation,
        identical for every window, then the query tables as 'snapshot', each its
        query over the whole tables as the window's end leaves them. A selection of
        only the calendar and supplements opens no horizon, runs no mode compile,
        and emits no plan notice.

        Args:
            start_sim_time: Inclusive lower bound (ns); >= 0.
            end_sim_time: Exclusive upper bound (ns); >= start_sim_time.
            tables: The declared names to answer, set semantics, or None
                for every declared table. Answered in tables() order.

        Returns:
            One ShapedTable per selected table, tables() order, zero-row
            typed relations included.

        Raises:
            PlaybackError: Negative bounds or start > end; `tables` a bare
                str, or empty; a name tables() does not report. All before
                any compile.
            PlaybackRefused: Forge cannot answer the ask, chained from
                the reader's or exporters' error: WindowKeyDuplicate for a
                selected 'upsert' table at the end horizon, on an unmarked
                bundle (on a marked bundle the table is delivered
                'snapshot' with one `window-key-duplicate` notice);
                ElectedKeyDuplicate on a selected table's guarded edge or a
                dim it reaches (dimensional); a source business rule for a
                plan at an opened horizon (source); a consulted column's
                temporal pair absent or out of enum
                (TemporalClassUnavailableError, non-conformant emit); a
                selected table's `date_ref` value outside the declared
                `date_dimension` range (DateRefOutOfRange); what the rows of
                a selected query table show, or of one it reads or links to
                (QueryTableRefused); a statement that failed
                (RunDatabaseError). The ask is atomic: any of these refuses
                every selected table.
        """
        if start_sim_time < 0 or end_sim_time < start_sim_time:
            raise PlaybackError(
                _WINDOW_BOUNDS_INVALID_MSG.format(
                    start=start_sim_time, end=end_sim_time
                )
            )
        selection = _resolve_selection(tables, self._table_decls)
        window = Window(
            index=None, start_ns=start_sim_time, end_ns=end_sim_time, label=""
        )
        if self._warehouse is not None:
            specs = self._warehouse.window(window, selection, None)
        else:
            specs = build_windowed_source_query_specs(
                self._emit,
                self._config,
                require_source_anchor(self._anchor),
                self._election,
                window,
                self._notice_sink,
                tables=selection,
            )
        return tuple(
            ShapedTable(
                name=spec.table_name,
                delivery=_delivery_for_write_mode(spec.write_mode),
                table=query_spec_arrow(self._emit, spec),
            )
            for spec in specs
        )

    @refuses
    def state(
        self,
        at_sim_time: int,
        tables: "Collection[str] | None" = None,
    ) -> tuple[ShapedTable, ...]:
        """The selected tables as if the emit's slice ended at T (inclusive).

        Over a dimensional shape, the mode's full-export compile over the
        truncated tape, for the selected tables only. Over a source shape,
        the source mode's horizon compile at T with the log kept from
        instant 0 (`build_source_horizon_specs(..., at_sim_time, 0, ...)`,
        over the selected declared names): each table equals the plain
        full-export compile over the truncated tape, row for row, and the ask
        delivers the plan notices, then one `elected-key-duplicate` per
        affected unit and key, exactly as `window(..., T + 1)` over the same
        selection does; a source shape's `state` never refuses for data.
        Delivery is 'snapshot' on every table.
        state(T_slice, tables=S) equals the full export restricted to S (the
        bridging theorem under projection). The warehouse answers a dimensional
        ask (`Warehouse.state`): with `date_dimension`, the declared tables are
        checked against the declared range before any relation materializes (a
        violation refuses the whole ask atomically); the calendar and the
        supplements follow them, 'snapshot', identical at every T, then the query
        tables, each its query over the whole tables at T. A selection of only the
        calendar and supplements opens no truncated tape and emits no notice.

        Args:
            at_sim_time: The inclusive position T (ns); >= 0.
            tables: The declared names to answer, set semantics, or None
                for every declared table. Answered in tables() order.

        Returns:
            One ShapedTable per selected table, tables() order.

        Raises:
            PlaybackError: at_sim_time < 0; `tables` a bare str, or empty;
                a name tables() does not report. No slice_only gate exists
                here: a plan projecting or value-reading a slice_only
                column cannot open (the modes' always-on refusal at
                open_shaped_playback — the slice_only precondition), so
                every openable plan binds against the truncated tape.
                last_mutation_sim_time reads bind against the recorded
                trail the view presents, honest at T.
            PlaybackRefused: Forge cannot answer the ask, chained from
                the reader's or exporters' error: ElectedKeyDuplicate on a
                selected table's guarded edge or a dim it reaches
                (dimensional); a source business rule for the plan at T
                (source); a consulted column's temporal pair absent or out
                of enum (TemporalClassUnavailableError, non-conformant
                emit); a selected table's `date_ref` value outside the
                declared `date_dimension` range (DateRefOutOfRange); what
                the rows of a selected query table show, or of one it reads
                or links to (QueryTableRefused); a statement that failed
                (RunDatabaseError). The ask is atomic: any of these refuses
                every selected table.
        """
        if at_sim_time < 0:
            raise PlaybackError(_STATE_TIME_INVALID_MSG.format(at_sim_time=at_sim_time))
        selection = _resolve_selection(tables, self._table_decls)
        if self._warehouse is not None:
            specs = self._warehouse.state(at_sim_time, selection)
        else:
            specs = build_source_horizon_specs(
                self._emit,
                self._config,
                require_source_anchor(self._anchor),
                self._election,
                at_sim_time,
                0,
                self._notice_sink,
                tables=selection,
            )
        return tuple(
            ShapedTable(
                name=spec.table_name,
                delivery="snapshot",
                table=query_spec_arrow(self._emit, spec),
            )
            for spec in specs
        )


def open_shaped_playback(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> ShapedPlayback:
    """Bind a shaped head to an open emit and a declared target shape.

    When an anchor resolves, pins the emit's materialization session to the
    anchor zone (`pin_session_timezone`) before any relation materializes —
    the same session-zone pin the export driver applies — so every
    zone-bearing value this head's window()/state() compiles serializes in
    the anchor zone regardless of the host machine's zone.

    Runs the mode's full config validation at open (sidecar-only, no data
    reads) — a shape whose plan projects or value-reads a slice_only column
    is refused here by the mode's own always-on rules (the export-wide
    policy, inherited as a precondition), and an output column named
    last_mutation_sim_time by the mode's reserved output-name check (the
    presentation-name posture). After open, the only ask-time refusals are
    the data guards (WindowKeyDuplicate on an unmarked bundle,
    ElectedKeyDuplicate, a source business rule, what a query table's rows
    show), each as `PlaybackRefused`,
    and the selection gates (`PlaybackError`). The shape is the config's mode + mode
    section + shared exporter features; the config's rebase block is not
    read (the caller resolves the anchor) and its incremental block is not
    read (cadence-boundary sequences are the caller's job — the seam speaks
    raw-ns bounds only).

    The head binds notice_sink for its lifetime and threads it to every
    mode compile it runs — the open validation and each window() / state()
    compile — so each ask's compile delivers its plan notices to the sink
    as emitted (an ask re-emits its compile's notices, the incremental
    drip rule). Tier 1 runs no mode compile and emits no notices.

    A dimensional shape's tables come from its warehouse
    (`Warehouse.delivery_classes`): after the mode's own validation, the
    generated calendar compiles (a pure function of the block, no emit read),
    then the config's supplements resolve (`load_supplements(config,
    config.config_dir)`): each declared file is read here, once, and never again
    by the head. Then every supplement gate runs (`compile_supplement_specs`:
    the reserved-name rule, the TIMESTAMPTZ anchor rule, and the before-any-write
    cell probe), each a pure function of the declaration, the resolved rows, and
    the anchor, so open still reads no base-table data and no supplement ask ever
    refuses for a reason the compile itself doesn't name. The head keeps both. Last
    come the query tables: DuckDB describes what each reads, and each query over
    empty tables of those types, and runs none of it. On a marked bundle one whose
    columns show a mistake is left out of `tables()` with a notice, not refused.

    Args:
        emit: An open emit (version-gated by open_emit).
        config: The target shape — a validated ExportConfig (mode:
            dimensional or source; base extends the Literal when it lands).
        anchor: The resolved effective anchor, or None. The source mode's
            mandatory-anchor rule applies at open.
        notice_sink: Receiver for plan notices from every compile the head
            runs (required — the notice-channel contract; a caller that
            wants silence passes a discarding sink).

    Returns:
        A ShapedPlayback head bound to (emit, config, anchor, notice_sink,
        table_decls, election, warehouse). Resolves `config.keys` once
        (`resolve_election`) for either mode and threads it to the open
        validation and every window() / state() compile: a source shape's
        identity/edge gates need the same election view a dimensional
        shape's do.

    Raises:
        PlaybackError: A seam-level open gate fails (source shape with
            anchor=None).
        ExportError: The mode's own config validation fails, the
            single-branch guard trips, a supplement's or query table's name
            collides with a reserved bookkeeping table name, or, on an unmarked
            bundle, a query table's columns show a mistake (QueryTableRefused)
            (all passed through unchanged).
        SupplementFileMissing / SupplementFileInvalid /
            SupplementHeaderMismatch: per load_supplements.
        TemporalRenderRequiresAnchor: A supplement TIMESTAMPTZ column with
            no resolved anchor.
        SupplementValueInvalid: A supplement cell does not cast to its
            declared type.
    """
    if config.mode == "source" and anchor is None:
        raise PlaybackError(_SOURCE_ANCHOR_REQUIRED_MSG)

    if anchor is not None:
        pin_session_timezone(emit, anchor)

    require_single_branch(emit.sidecar)

    election = resolve_election(emit.sidecar, config.keys)
    warehouse: Warehouse | None = None
    if config.mode == "source":
        assert anchor is not None, "the source anchor-required check above narrows this"
        table_decls = _open_source(config, emit, anchor, notice_sink, election)
    else:
        warehouse = Warehouse(
            emit,
            config,
            anchor,
            election,
            notice_sink,
            partial(load_supplements, config, config.config_dir),
        )
        table_decls = tuple(
            ShapedTableDecl(name=name, window_delivery=delivery)
            for name, delivery in warehouse.delivery_classes().items()
        )
    return ShapedPlayback(
        emit, config, anchor, notice_sink, table_decls, election, warehouse
    )

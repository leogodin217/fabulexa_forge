"""Tests for the `base_relations` compile indirection (`exporters/base_relations.py`)
and its threading through both pure compile surfaces.

Covers: dimensional's `base_relations=None` byte-identical to the
unparameterized compile, and (source) the plan/engine's compiled SQL
matching the render function called directly; `shadow_base_relations`'s CTE
wrap, including a compiled query that already opens with its own `WITH`;
the every-base-read-binds-physical binding rule (self-read and cross-read,
the latter so a kind-reference cycle cannot become a circular CTE graph);
total shadowing across a
dimensional FK's intermediate hop (via `build_query_specs`'s own `base_relations`
parameter) and a source change-log read (history + records spine, each
compiled spec wrapped by `shadow_base_relations` — the source engine itself
carries no `base_relations` parameter, per § 2 of the source-declared-tables
design doc), with an unmapped name falling back physical; and a dimensional
FK's `record_id` terminal, which reads no target row; and the wrap's
detection precondition: every compile over the spanning fixture (dimensional
over every grain and both SCD types, and source; unwrapped and under a
truncated tape) names each base table it reads by its quoted identifier only,
never bare — every compiled part and staged statement, every SQL text
handed to `shadow_base_relations` (the elected-key relation included), and
every notice count each engine's `wrap_site_counts` call returns (source and
dimensional, unrenderable and uncastable, each asserted reached).
"""

from __future__ import annotations

import re
import sys
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

import duckdb
import pytest
from _support.dimensional_export import order_customer_config
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning, write_spanning_presentation_typed

from exporters._emit_fixtures import build_test_emit
from exporters.dimensional._spanning import spanning_dimensional_config
from exporters.dimensional.test_fk import (
    _dim,
    _fact,
    _fk_col,
    _from_col,
    build_reference_chain_emit,
)
from exporters.dimensional.test_same_instant_ties import (
    _DIM_CUSTOMER,
    _DIM_ORDER,
    _FACT_FULFILMENT,
)
from exporters.source._source_emits import build_source_test_emit
from exporters.source._spanning_helpers import (
    final_window,
    resolved_anchor,
    source_config,
    window_from_zero,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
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
from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.exporters import base_relations as base_relations_module
from fabulexa_forge.exporters.base_relations import (
    apply_base_relations,
    shadow_base_relations,
    wrap_site_counts,
)
from fabulexa_forge.exporters.dimensional import engine as dimensional_engine_module
from fabulexa_forge.exporters.dimensional import fk as fk_module
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.grains import build_grain_sql
from fabulexa_forge.exporters.dimensional.validation import resolve_table
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source import elected_keys as elected_keys_module
from fabulexa_forge.exporters.source import engine as source_engine_module
from fabulexa_forge.exporters.source.engine import (
    build_source_query_specs,
    build_windowed_source_query_specs,
)
from fabulexa_forge.exporters.source.events import build_event_log_window_sql
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.exporters.source.renders import build_state_render_sql
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from fabulexa_forge.exporters.edge_render import UnrenderableSite
    from fabulexa_forge.exporters.history_notice import UncastableSite

_MS = 1_000_000

# ---------------------------------------------------------------------------
# base_relations=None / no base_relations: byte-identical to the
# unparameterized compile
# ---------------------------------------------------------------------------


def test_dimensional_none_byte_identical(tmp_path: Path) -> None:
    """base_relations=None compiles the same SQL as calling build_grain_sql directly."""
    emit_dir = build_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                TableDecl(
                    name="fact_state_changes",
                    role="fact",
                    source=SourceDecl(
                        grain="history_point",
                        kind="journey_instance",
                        property="state",
                    ),
                    key=["record_id"],
                    columns=[
                        _from_col("record_id", "record_id"),
                        _from_col("new_state", "value"),
                    ],
                )
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

        sidecar = emit.sidecar
        fork_path = require_single_branch(sidecar)
        table_decl = config.tables[0]
        source_table_name = resolve_table(
            table_decl, config, sidecar, discard_notice_sink, anchor=None, election=None
        ).source_table_name
        parts_direct, _ = build_grain_sql(
            table_decl,
            source_table_name,
            sidecar,
            None,
            fork_path,
            config,
            reconcile_at=None,
        )

    assert specs[0].parts == parts_direct


def test_source_query_specs_matches_render_function_directly(tmp_path: Path) -> None:
    """The source engine's compiled spec matches calling build_state_render_sql
    directly — the source engine carries no `base_relations` parameter at all
    (§ 2); its compile is a pure function of (plan, window)."""
    emit_dir = build_source_test_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=(SourceTableDecl(name="location", kind="location"),)
        ),
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)
        specs = build_source_query_specs(plan)

        location_unit = next(t for t in plan.tables if t.name == "location")
        sql_direct = build_state_render_sql(
            plan.sidecar, plan.fork_path, location_unit, plan.anchor
        )

    location = next(s for s in specs if s.table_name == "location")
    assert location.sql == sql_direct


# ---------------------------------------------------------------------------
# shadow_base_relations: the CTE wrap
# ---------------------------------------------------------------------------


def test_shadow_wraps_one_cte_per_mapped_name() -> None:
    """One CTE per mapped name the query reads (none for an unread name); a
    plain (non-WITH) query is wrapped, not prefixed."""
    con = duckdb.connect(":memory:")
    wrapped = shadow_base_relations(
        'SELECT * FROM "history"',
        {"history": "SELECT 1 AS sim_time", "records__widget": "SELECT 2 AS x"},
    )
    assert wrapped.startswith(
        'WITH "history" AS (SELECT 1 AS sim_time) SELECT * FROM (\n'
    )
    assert '"records__widget"' not in wrapped
    rows = con.execute(wrapped).fetchall()
    assert rows == [(1,)]


def test_shadow_wraps_a_query_that_already_opens_with_with() -> None:
    """A compiled query that already opens with its own WITH still wraps correctly
    (never a textual prefix that would produce two consecutive WITH keywords)."""
    con = duckdb.connect(":memory:")
    inner = 'WITH "t" AS (SELECT x FROM "history") SELECT x FROM "t"'
    wrapped = shadow_base_relations(inner, {"history": "SELECT 1 AS x"})
    rows = con.execute(wrapped).fetchall()
    assert rows == [(1,)]


def test_shadow_declares_no_cte_materialized() -> None:
    """No replacing relation is declared AS MATERIALIZED (staging derives it
    once per horizon); a name read twice still resolves through its one CTE."""
    con = duckdb.connect(":memory:")
    sql = 'SELECT h.sim_time FROM "history" AS h, "history" AS g ORDER BY 1'
    mapping = {"history": "SELECT * FROM range(3) AS r(sim_time)"}
    wrapped = shadow_base_relations(sql, mapping)
    assert wrapped.startswith(
        'WITH "history" AS (SELECT * FROM range(3) AS r(sim_time))'
    )
    assert "MATERIALIZED" not in wrapped
    assert con.execute(wrapped).fetchall() == [(i,) for i in range(3) for _ in range(3)]


def test_apply_base_relations_none_is_identity() -> None:
    """apply_base_relations(sql, None) returns sql unchanged."""
    sql = 'SELECT * FROM "history"'
    assert apply_base_relations(sql, None) == sql


def test_apply_base_relations_wraps_when_given() -> None:
    """apply_base_relations(sql, mapping) delegates to shadow_base_relations."""
    sql = 'SELECT * FROM "history"'
    mapping = {"history": "SELECT 1 AS sim_time"}
    assert apply_base_relations(sql, mapping) == shadow_base_relations(sql, mapping)


# ---------------------------------------------------------------------------
# Binding rule: a replacing relation's every base-table read binds physical
# ---------------------------------------------------------------------------


def test_replacing_relations_self_read_binds_physical(tmp_path: Path) -> None:
    """A replacing SELECT reading the base table it presents binds physical
    (standard non-recursive WITH scoping) — not a fixed point / not itself.

    DuckDB's binder treats a same-named *unqualified* self-read as a circular
    CTE reference (an error, per its own message: "please explicitly add
    SCHEMA before table name") rather than resolving it outward — so a
    replacing relation's self-read schema-qualifies (`main.<table>`) to reach
    the physical table; this pins that the qualified read does resolve
    physical, not to the enclosing CTE itself."""
    db_path = tmp_path / "run.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute('CREATE TABLE "history" (sim_time BIGINT, value VARCHAR)')
    con.execute("INSERT INTO \"history\" VALUES (5, 'a'), (15, 'b'), (25, 'c')")

    base_relations = {"history": 'SELECT * FROM main."history" WHERE sim_time <= 15'}
    wrapped = shadow_base_relations(
        'SELECT * FROM "history" ORDER BY sim_time', base_relations
    )

    rows = con.execute(wrapped).fetchall()
    # If the self-read had bound to the replacing CTE instead of the physical
    # table, this would either error (no base case) or return an empty/wrong
    # result; binding physical yields exactly the two rows <= 15.
    assert rows == [(5, "a"), (15, "b")]


def test_replacing_relations_cross_read_binds_physical(tmp_path: Path) -> None:
    """A replacing SELECT reading a *different* mapped base table
    schema-qualifies that read too (`main.<table>`), binding physical.

    An unqualified cross-read binds the sibling CTE, so two replacing
    relations reading each other — a legal kind-reference cycle in the
    emit — would form a circular CTE graph DuckDB refuses. This pins both
    halves so an engine upgrade cannot silently rebind either: the
    qualified cyclic mapping executes and reads physical (truncated-value)
    rows; the unqualified one is a binder error."""
    db_path = tmp_path / "run.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute('CREATE TABLE "records__actor" (record_id VARCHAR, t BIGINT)')
    con.execute('CREATE TABLE "records__entity" (record_id VARCHAR, t BIGINT)')
    con.execute("INSERT INTO \"records__actor\" VALUES ('a1', 5), ('a2', 25)")
    con.execute("INSERT INTO \"records__entity\" VALUES ('e1', 10), ('e2', 30)")

    def mapping(qualify: str) -> dict[str, str]:
        # Each replacing relation cross-reads the other base table, its
        # truncation predicate inlined (t <= 15) — the builders' shape.
        return {
            "records__actor": (
                f'SELECT * FROM main."records__actor" WHERE t <= 15 AND EXISTS'
                f' (SELECT 1 FROM {qualify}"records__entity" WHERE t <= 15)'
            ),
            "records__entity": (
                f'SELECT * FROM main."records__entity" WHERE t <= 15 AND EXISTS'
                f' (SELECT 1 FROM {qualify}"records__actor" WHERE t <= 15)'
            ),
        }

    both = (
        'SELECT record_id FROM "records__actor"'
        ' UNION ALL SELECT record_id FROM "records__entity" ORDER BY record_id'
    )
    wrapped = shadow_base_relations(both, mapping(qualify="main."))
    rows = con.execute(wrapped).fetchall()
    assert rows == [("a1",), ("e1",)]

    unqualified = shadow_base_relations(both, mapping(qualify=""))
    with pytest.raises(duckdb.BinderException, match="Circular reference to CTE"):
        con.execute(unqualified)


# ---------------------------------------------------------------------------
# Shadowing is total: dimensional FK hop
# ---------------------------------------------------------------------------


def test_dimensional_fk_hop_shadowed_total(tmp_path: Path) -> None:
    """A two-hop reference FK's join read of the intermediate kind's spine
    resolves through the mapping; the anchor's own (unmapped) source table
    falls back physical."""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_decision",
                    "records",
                    "engine__decision",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "dim_customer", "reference"),
                    ],
                ),
            ]
        )
        # records__order mapped (excludes o002); records__engine__decision
        # left unmapped — its own rows (d001-d003) must still surface
        # physically. The replacing relation schema-qualifies its self-read
        # (main.<table>) to reach the physical table under DuckDB's binder
        # (see test_replacing_relations_self_read_binds_physical).
        base_relations = {
            "records__order": (
                "SELECT * FROM main.records__order WHERE record_id <> 'o002'"
            )
        }
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=base_relations,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_decision")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    customer_by_decision = dict(zip(rows["record_id"], rows["customer_id"]))
    # Every decision still present (records__engine__decision unmapped, physical).
    assert set(customer_by_decision) == {"d001", "d002", "d003"}
    # d001 -> o001 -> c001 still resolves (o001 survives the replacing relation).
    assert customer_by_decision["d001"] == "c001"
    # d002 -> o002 resolves NULL: the FK's join read of the intermediate
    # records__order went through the mapping, which excludes o002 — no
    # physical leak (physically, d002 -> o002 -> c002).
    assert customer_by_decision["d002"] is None


def test_dimensional_fk_record_id_terminal_reads_no_target(tmp_path: Path) -> None:
    """A `record_id` terminal is the id the last reference column names on the
    row that holds it, whether or not a target row exists: a mapping that
    excludes the target kind's row leaves the cell rendered. (Under a real
    mapping — the truncated tape at a horizon — the holding row is presented
    as of the same horizon, so on a conformant emit, which carries no forward
    reference, its target is never excluded.)"""
    emit_dir = build_reference_chain_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _dim("dim_customer", "customer", [_from_col("record_id", "record_id")]),
                _fact(
                    "fact_order",
                    "records",
                    "order",
                    [
                        _from_col("record_id", "record_id"),
                        _fk_col("customer_id", "dim_customer", "reference"),
                    ],
                ),
            ]
        )
        base_relations = {
            "records__customer": (
                "SELECT * FROM main.records__customer WHERE record_id <> 'c002'"
            )
        }
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=base_relations,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_order")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    customer_by_order = dict(zip(rows["record_id"], rows["customer_id"]))
    assert customer_by_order == {"o001": "c001", "o002": "c002"}


# ---------------------------------------------------------------------------
# Shadowing is total: source change-log read (history + records spine)
# ---------------------------------------------------------------------------


def test_source_changelog_read_shadowed_total(tmp_path: Path) -> None:
    """The event log's history read resolves through the mapping (each of
    the log's staged arms wrapped by `shadow_base_relations`, the
    `base_relations` of `build_event_log_window_sql`); the unmapped records
    spine (identity/lifecycle) falls back physical."""
    emit_dir = build_source_test_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            events=SourceEventsDecl(
                name="visit_events",
                sources=(SourceEventSourceDecl(kind="visit"),),
            )
        ),
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(emit, config, anchor, election, discard_notice_sink)

        assert plan.events is not None
        physical = build_event_log_window_sql(
            plan.sidecar, plan.fork_path, plan.events, plan.anchor, 0, None
        )
        emit.register_staged((physical.staged,))
        rows_physical = emit.query_typed(physical.sql, ()).data.to_pydict()

        # v002's coincident status+priority change at 150ms coalesces into one
        # 'update' event; excluding those two history rows removes that event.
        # The replacing relation schema-qualifies its self-read (main."history")
        # to reach the physical table under DuckDB's binder.
        base_relations = {
            "history": (
                'SELECT * FROM main."history" WHERE NOT'
                " (record_id = 'v002' AND sim_time = "
                f"{150 * _MS})"
            )
        }
        shadowed = build_event_log_window_sql(
            plan.sidecar, plan.fork_path, plan.events, plan.anchor, 0, base_relations
        )
        emit.register_staged((shadowed.staged,))
        rows_shadowed = emit.query_typed(shadowed.sql, ()).data.to_pydict()

    # Physical: v001 create; v002 create, update; v003 create, delete -> 5 rows.
    assert len(rows_physical["item_id"]) == 5
    # Shadowed: v002's 'update' event disappears -> 4 rows. The history read
    # went through the mapping — no physical leak.
    assert len(rows_shadowed["item_id"]) == 4
    # The (unmapped) records spine is unaffected: every record's identity
    # still surfaces, physical.
    assert set(rows_shadowed["item_id"]) == {"v001", "v002", "v003"}


# ---------------------------------------------------------------------------
# Detection precondition: every base-table read is quoted
# ---------------------------------------------------------------------------

_QUOTED_OR_LITERAL = re.compile(r'"(?:[^"]|"")*"|\'(?:[^\']|\'\')*\'')
"""A double-quoted identifier or a single-quoted string literal."""

_HOLDERS = MembershipRef(kind="courier", property="capacity__holders")
_SPANNING_SOURCE = source_config(
    *(
        SourceTableDecl(name=kind, kind=kind)
        for kind in (
            "customer",
            "courier",
            "order",
            "engine__decision",
            "engine__queue",
        )
    ),
    SourceTableDecl(name="holders", membership=_HOLDERS),
    keys={"customer": "record_index", "courier": "record_index"},
    events=SourceEventsDecl(
        name="log",
        sources=(
            SourceEventSourceDecl(kind="customer"),
            SourceEventSourceDecl(kind="order"),
            SourceEventSourceDecl(kind="engine__queue"),
            SourceEventSourceDecl(membership=_HOLDERS),
        ),
    ),
)
"""A source config over the spanning fixture: records state tables, a
membership junction, and an event log with records and membership arms;
`customer` and `courier` elect `record_index` (so the windowed compile checks
an elected-key relation)."""

_GRAINS_DIMENSIONAL = ExportConfig.model_validate(
    {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                _DIM_CUSTOMER,
                _DIM_ORDER,
                _FACT_FULFILMENT,
                {
                    "name": "fact_loyalty_change",
                    "role": "fact",
                    "source": {
                        "grain": "history_point",
                        "kind": "customer",
                        "property": "state__loyalty",
                    },
                    "key": ["id", "at"],
                    "columns": [
                        {"name": "id", "from": "record_id"},
                        {"name": "at", "from": "sim_time"},
                        {"name": "loyalty", "from": "value"},
                    ],
                },
                {
                    "name": "fact_fulfilment_journey",
                    "role": "fact",
                    "source": {
                        "grain": "journey",
                        "kind": "order",
                        "lifecycles": ["fulfilment"],
                    },
                    "key": ["id", "at"],
                    "columns": [
                        {"name": "id", "from": "record_id"},
                        {"name": "at", "from": "sim_time"},
                    ],
                },
                {
                    "name": "fact_holders",
                    "role": "fact",
                    "source": {
                        "grain": "membership",
                        "kind": "courier",
                        "property": "capacity__holders",
                    },
                    "key": ["id", "join_index"],
                    "columns": [
                        {"name": "id", "from": "record_id"},
                        {"name": "join_index", "from": "join_index"},
                    ],
                },
            ]
        },
    }
).dimensional
"""A dimensional config over the spanning fixture covering the grains and SCD
type the spanning dimensional config (all `records`, type1) does not:
`scd: type2` dims, and `history_interval`, `history_point`, `journey` and
`membership` facts."""

_WRAP_SITES = (
    base_relations_module,
    source_engine_module,
    elected_keys_module,
    fk_module,
)
"""Every module that calls `shadow_base_relations` (`apply_base_relations`
calls it through `base_relations_module`)."""

_SiteT = TypeVar("_SiteT", "UnrenderableSite", "UncastableSite")

_NOTICE_SITES = {
    (source_engine_module.__name__, "build_source_horizon_specs", "UnrenderableSite"),
    (source_engine_module.__name__, "build_source_horizon_specs", "UncastableSite"),
    (dimensional_engine_module.__name__, "_compile_tables", "UnrenderableSite"),
    (dimensional_engine_module.__name__, "_compile_tables", "UncastableSite"),
}
"""Every `wrap_site_counts` call site, as (module, calling function, site
type): the source horizon compile's and the dimensional compile's, each over
`reference-unrenderable` and `history-value-uncastable` sites."""

_COURIER_ALLOCATION = {
    "name": "dim_courier_allocation",
    "role": "dim",
    "scd": "type2",
    "source": {"grain": "records", "kind": "courier"},
    "key": ["courier_id", "valid_from"],
    "columns": [
        {"name": "courier_id", "from": "record_id"},
        {"name": "allocated", "from": "prop__capacity__allocated"},
        {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
        {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
    ],
}
"""An SCD-2 courier dimension carrying the typed tracked
`capacity__allocated` (BIGINT): one `history-value-uncastable` site."""


def test_every_compile_reads_base_tables_quoted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`shadow_base_relations` binds a mapped name only by its quoted identifier,
    so a bare (unquoted) base-table read would silently read the physical,
    untruncated table. Pins that no compiled statement carries one: with every
    quoted identifier and string literal masked, no sidecar base-table name is
    left as a bare word in any dimensional (every grain, both SCD types) or
    source part, staged event-log statement or truncated-tape build statement,
    unwrapped or compiled under a truncated tape, nor in any SQL text handed
    to `shadow_base_relations` — a spy at each of its call sites records the
    `sql` argument, so notice counts (unrenderable and uncastable sites) and
    the source elected-key relation are scanned too. A second spy at each
    engine's `wrap_site_counts` call records the caller and the returned
    counts, so each notice-count site — source (a horizon below the tape's
    end) and dimensional (a `presentation_id` fk and a typed SCD-2 column,
    unwrapped and truncated), unrenderable and uncastable — is asserted
    reached and its counts scanned, wrapped or not."""
    wrapped: dict[str, list[str]] = {}
    reached: set[tuple[str, str, str]] = set()
    counts: list[str] = []

    def spy(module_name: str, sql: str, base_relations: dict[str, str]) -> str:
        wrapped.setdefault(module_name, []).append(sql)
        return shadow_base_relations(sql, base_relations)

    def site_spy(
        sites: Iterable[_SiteT], wrap: Callable[[str], str]
    ) -> tuple[_SiteT, ...]:
        caller = sys._getframe(1)
        result = wrap_site_counts(sites, wrap)
        reached.update(
            (caller.f_globals["__name__"], caller.f_code.co_name, type(s).__name__)
            for s in result
        )
        counts.extend(part for site in result for part in site.count_parts)
        return result

    for module in _WRAP_SITES:
        monkeypatch.setattr(
            module, "shadow_base_relations", partial(spy, module.__name__)
        )
    for module in (source_engine_module, dimensional_engine_module):
        monkeypatch.setattr(module, "wrap_site_counts", site_spy)

    write_spanning(tmp_path, None)
    presentation_dir = tmp_path / "presentation"
    presentation_dir.mkdir()
    write_spanning_presentation_typed(presentation_dir, "UBIGINT")
    notice_config = order_customer_config("presentation_id")
    notice_tables = notice_config["dimensional"]
    assert isinstance(notice_tables, dict)
    notice_tables["tables"].append(_COURIER_ALLOCATION)
    notice_dimensional = ExportConfig.model_validate(notice_config)
    assert notice_dimensional.dimensional is not None
    with open_emit(presentation_dir) as presentation:
        presentation_tape = open_truncated_tape(
            presentation.sidecar, require_single_branch(presentation.sidecar), 50
        )
        presentation.register_staged(presentation_tape.staged)
        notice_specs = [
            spec
            for compile_emit, base_relations in (
                (presentation, None),
                (
                    presentation.with_sidecar(presentation_tape.sidecar),
                    presentation_tape.base_relations,
                ),
            )
            for spec in build_query_specs(
                compile_emit,
                notice_dimensional.dimensional,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=base_relations,
                election=resolve_election(
                    presentation.sidecar, notice_dimensional.keys
                ),
                tables=None,
            )
        ]
    with open_emit(tmp_path) as emit:
        sidecar = emit.sidecar
        spanning = spanning_dimensional_config().dimensional
        assert spanning is not None
        assert _GRAINS_DIMENSIONAL is not None
        election = resolve_election(sidecar, _SPANNING_SOURCE.keys)
        plan = build_source_plan(
            emit, _SPANNING_SOURCE, resolved_anchor(emit), election, discard_notice_sink
        )
        tape = open_truncated_tape(sidecar, require_single_branch(sidecar), 50)
        specs = [
            *(
                spec
                for dimensional in (spanning, _GRAINS_DIMENSIONAL)
                for compile_emit, base_relations in (
                    (emit, None),
                    (emit.with_sidecar(tape.sidecar), tape.base_relations),
                )
                for spec in build_query_specs(
                    compile_emit,
                    dimensional,
                    None,
                    None,
                    notice_sink=discard_notice_sink,
                    base_relations=base_relations,
                    tables=None,
                )
            ),
            *build_source_query_specs(plan),
            *(
                spec
                for window in (window_from_zero(45), final_window(emit))
                for spec in build_windowed_source_query_specs(
                    emit,
                    _SPANNING_SOURCE,
                    resolved_anchor(emit),
                    election,
                    window,
                    discard_notice_sink,
                    tables=None,
                )
            ),
            *notice_specs,
        ]
        names = [table.name for table in sidecar.tables()]
    assert set(wrapped) == {module.__name__ for module in _WRAP_SITES}
    assert reached == _NOTICE_SITES
    statements = [
        *(part for spec in specs for part in spec.parts),
        *(st for spec in specs for rel in spec.staged for st in rel.statements),
        *(
            st
            for t in (tape, presentation_tape)
            for rel in t.staged
            for st in rel.statements
        ),
        *(sql for sqls in wrapped.values() for sql in sqls),
        *counts,
    ]
    bare = re.compile(
        r"(?<!\w)(" + "|".join(map(re.escape, names)) + r")(?!\w)", re.IGNORECASE
    )
    assert any(f'"{name}"' in st for st in statements for name in names)
    assert {
        found
        for statement in statements
        for found in bare.findall(_QUOTED_OR_LITERAL.sub(" ", statement))
    } == set()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))

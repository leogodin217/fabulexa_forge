"""The one place that puts a warehouse together.

A warehouse is a dimensional config's declared tables, then its generated
calendar, then its supplements, then its query tables, in that order, no
`date_ref` key outside the calendar's range. `Warehouse` answers for it at every
moment forge exports: the tape's end (`full`, the full export), a window
(`window`, the incremental driver and shaped playback) and the tape as of T
(`state`, shaped playback), and lists its tables with their delivery classes
without reading data (`delivery_classes`, a playback's open). What a query table
reads or links to is stored whole, as it stands at that moment (`WholeTables`), and
what is delivered of such a table comes out of the same rows.
"""

from __future__ import annotations

from dataclasses import replace
from functools import cached_property, partial
from typing import TYPE_CHECKING, Literal

from fabulexa_forge.exporters.date_dimension import (
    DATE_DIMENSION_TABLE_NAME,
    check_date_refs_in_range,
    compile_date_dimension_spec,
    stage_guarded_specs,
)
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
    build_state_query_specs,
    table_select,
)
from fabulexa_forge.exporters.dimensional.validation import (
    check_instant_formats,
    resolve_table,
)
from fabulexa_forge.exporters.dimensional.whole_tables import WholeTables
from fabulexa_forge.exporters.dimensional.windowing import window_delivery_class
from fabulexa_forge.exporters.query_spec import one_select
from fabulexa_forge.exporters.query_tables import (
    compile_query_tables,
    plan_query_tables,
    read_beside,
    read_query_tables,
    table_columns,
    with_needed,
)
from fabulexa_forge.exporters.supplements import compile_supplement_specs

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import DimensionalConfig, ExportConfig
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.horizon import WindowDelivery
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.exporters.query_tables import QueryPlan, QueryTable
    from fabulexa_forge.exporters.supplements import ResolvedSupplement
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit


class Warehouse:
    """A dimensional config bound to an open emit.

    The calendar and the supplements are the same at every moment: they are
    compiled, and a supplement's cells checked, once per instance, by the first
    call and after the declared tables it asks for, whose refusals therefore come
    first.
    """

    def __init__(
        self,
        emit: "Emit",
        config: "ExportConfig",
        anchor: "EffectiveAnchor | None",
        election: "Election",
        notice_sink: "NoticeSink",
        supplements: "Callable[[], Sequence[ResolvedSupplement]]",
    ) -> None:
        """Bind the config; nothing is compiled or read yet.

        Args:
            emit: The open emit.
            config: The validated export config (mode='dimensional').
            anchor: The resolved EffectiveAnchor, or None.
            election: The resolved election.
            notice_sink: Receiver for every compile's plan notices.
            supplements: Gives the resolved supplements; called once, so a
                playback's files are read after its config is validated.
        """
        assert config.dimensional is not None
        self._emit = emit
        self._config = config
        self._dimensional: DimensionalConfig = config.dimensional
        self._anchor = anchor
        self._election = election
        self._notice_sink = notice_sink
        self._supplements = supplements

    @cached_property
    def _static_specs(self) -> "tuple[QuerySpec, ...]":
        """The calendar (when declared), then the supplements, declaration order.

        Raises:
            SupplementFileMissing / SupplementFileInvalid /
                SupplementHeaderMismatch: Where `supplements` reads files.
            ExportError / TemporalRenderRequiresAnchor / SupplementValueInvalid:
                Per `compile_supplement_specs`.
        """
        block = self._config.date_dimension
        calendar = (
            [] if block is None else [compile_date_dimension_spec(block, "create")]
        )
        return (
            *calendar,
            *compile_supplement_specs(
                self._emit, self._supplements(), self._anchor, "create"
            ),
        )

    @cached_property
    def _queries(self) -> "tuple[QueryTable, ...]":
        """The query tables, each after those it reads.

        Raises:
            ExportError: As `read_query_tables`.
        """
        return read_query_tables(self._config)

    def delivery_classes(self) -> "dict[str, WindowDelivery]":
        """Every table of the warehouse and how a window delivers it.

        Runs the mode's full config validation, reading no emit data: refuses the
        marked instants the config ships without a format, all at once
        (`check_instant_formats`), then resolves every declaration as the
        full export does (`resolve_table`), then compiles the calendar and the
        supplements, then checks the query tables by their columns
        (`plan_query_tables`), which are the same at every moment. A table a marked
        bundle omits (its `key` loses a column), or a query table it leaves out, is
        not listed, as no moment delivers it.

        Returns:
            Table name -> delivery class, in the warehouse's order: a declared
            table's is `window_delivery_class` of its resolved declaration, the
            calendar's, a supplement's and a query table's 'snapshot'.

        Raises:
            ExportError: A business rule fails, or a query table is refused
                (`read_query_tables` before anything is resolved, `plan_query_tables`
                after everything else).
            TemporalClassUnavailableError: A consulted column's temporal pair is
                unavailable (non-conformant emit).
            SidecarStructureError: A name is absent and the bundle's
                forge_corruption member is malformed.
            SupplementFileMissing / SupplementFileInvalid /
                SupplementHeaderMismatch / TemporalRenderRequiresAnchor /
                SupplementValueInvalid: A supplement is refused.
        """
        config, sidecar = self._dimensional, self._emit.sidecar
        check_instant_formats(config.tables, sidecar, self._anchor)
        needed = frozenset().union(*(query.needs for query in self._queries))
        classes: dict[str, WindowDelivery] = {}
        selects: dict[str, str] = {}
        for table_decl in config.tables:
            resolution = resolve_table(
                table_decl,
                config,
                sidecar,
                self._notice_sink,
                anchor=self._anchor,
                election=self._election,
            )
            if not resolution.omitted:
                classes[table_decl.name] = window_delivery_class(
                    resolution.table_decl, config, sidecar
                )
                if table_decl.name in needed:
                    selects[table_decl.name] = table_select(
                        resolution, sidecar, self._anchor, config, self._election
                    )
        for spec in self._static_specs:
            classes[spec.table_name] = "snapshot"
            if spec.table_name in needed:
                selects[spec.table_name] = spec.sql
        # These have to be the columns that `_answer` finds from an ask's compiled
        # tables, or a head opens and its asks fail; held by
        # `test_the_types_found_at_open_are_those_of_every_ask`.
        columns = {
            name: table_columns(self._emit, select, ())
            for name, select in selects.items()
        }
        plan = plan_query_tables(
            self._emit, self._queries, columns, "create", self._notice_sink
        )
        return classes | dict.fromkeys(self._in_config_order(plan, None), "snapshot")

    def full(
        self,
        check_names: "Callable[[Sequence[str]], None]",
    ) -> "list[QuerySpec]":
        """Every table at the tape's end, as the full export writes it.

        Args:
            check_names: As `_answer`.

        Returns:
            As `_answer`, write_mode 'create'.

        Raises:
            ExportError: As `build_query_specs` and `_answer`.
        """
        return self._answer(
            partial(self._compile_tape, None), None, "create", check_names
        )

    def window(
        self,
        window: "Window",
        tables: frozenset[str] | None,
        check_names: "Callable[[Sequence[str]], None] | None",
    ) -> "list[QuerySpec]":
        """The selected tables as the window delivers them.

        Args:
            window: The half-open window.
            tables: The selected names, or None for every table.
            check_names: As `_answer`.

        Returns:
            As `_answer`; a declared table's write_mode is its delivery's
            (`build_query_specs` under a window), the calendar's, a
            supplement's and a query table's 'replace'.

        Raises:
            ExportError: As `build_query_specs` (WindowKeyDuplicate included)
                and `_answer`.
        """
        return self._answer(
            partial(self._compile_tape, window), tables, "replace", check_names
        )

    def state(
        self,
        at_sim_time: int,
        tables: frozenset[str] | None,
    ) -> "list[QuerySpec]":
        """The selected tables as if the emit's slice ended at T.

        The declared tables' full-export compile over the tape cut at T
        (`build_state_query_specs`). No windowed rule runs.

        Args:
            at_sim_time: The inclusive position T (ns).
            tables: The selected names, or None for every table.

        Returns:
            As `_answer`, write_mode 'create'.

        Raises:
            ExportError: As `build_state_query_specs` and `_answer`.
        """
        return self._answer(
            partial(self._compile_state, at_sim_time), tables, "create", None
        )

    def _compile_tape(
        self,
        window: "Window | None",
        tables: frozenset[str] | None,
        whole: WholeTables,
    ) -> "list[QuerySpec]":
        """The named declared tables (None: every one) over the emit's own tape,
        whole or as the window delivers them."""
        return build_query_specs(
            self._emit,
            self._dimensional,
            self._anchor,
            window,
            self._notice_sink,
            base_relations=None,
            election=self._election,
            tables=tables,
            whole=whole,
        )

    def _compile_state(
        self, at_sim_time: int, tables: frozenset[str] | None, whole: WholeTables
    ) -> "list[QuerySpec]":
        """The named declared tables (None: every one) over the tape cut at T."""
        return build_state_query_specs(
            self._emit,
            self._dimensional,
            self._anchor,
            at_sim_time,
            self._notice_sink,
            election=self._election,
            tables=tables,
            whole=whole,
        )

    def _answer(
        self,
        compile_declared: (
            "Callable[[frozenset[str] | None, WholeTables], list[QuerySpec]]"
        ),
        tables: frozenset[str] | None,
        static_write_mode: Literal["create", "replace"],
        check_names: "Callable[[Sequence[str]], None] | None",
    ) -> "list[QuerySpec]":
        """The selected tables of one moment, the query tables last, in config order.

        The query tables are checked by their columns as soon as the declared tables
        are compiled, before any is built: on a marked bundle that settles which of
        them there are, and one that is left out holds no table to the calendar.

        Args:
            compile_declared: Compiles the named declared tables (None: every
                one) at the moment, storing those wanted whole.
            tables: The selected names, or None for every table.
            static_write_mode: The calendar's, the supplements' and the query
                tables' write_mode.
            check_names: The caller's refusals over the names of the answer's
                tables, or None. Runs before the range guard and before any query,
                so what the names show is refused before a fact is built.

        Returns:
            One QuerySpec per selected table; with a calendar, every table the
            range guard reads staged (`_in_calendar`), so whoever writes it reads
            the rows the guard read. A table that a query reads or links to is read
            from its stored rows, and is not returned unless it is selected.

        Raises:
            ExportError: A supplement is refused, or DateRefOutOfRange; a query table
                is refused (`read_query_tables` before anything is compiled,
                `plan_query_tables` after the supplements, `compile_query_tables`
                after everything else).
        """
        queries = (
            self._queries if tables is None else with_needed(self._queries, tables)
        )
        whole = WholeTables(frozenset().union(*(query.needs for query in queries)))
        declared, static = self._compiled(
            compile_declared, tables, static_write_mode, whole
        )
        # These have to be the columns that `delivery_classes` finds from each table's
        # SELECT over the bundle, or a head opens and its asks fail; held by
        # `test_the_types_found_at_open_are_those_of_every_ask`.
        columns = {
            name: table_columns(self._emit, one_select(spec.parts), spec.staged)
            for name, spec in whole.compiled.items()
        }
        plan = plan_query_tables(
            self._emit, queries, columns, static_write_mode, self._notice_sink
        )
        selected = self._in_config_order(plan, tables)
        if check_names is not None:
            check_names([*(s.table_name for s in (*declared, *static)), *selected])
        declared = self._in_calendar(
            declared, whole, read_beside(plan.queries, DATE_DIMENSION_TABLE_NAME)
        )
        made = compile_query_tables(self._emit, plan, whole.specs, self._notice_sink)
        return [*declared, *static, *(made[name] for name in selected)]

    def _in_config_order(
        self, plan: "QueryPlan", tables: frozenset[str] | None
    ) -> list[str]:
        """The selected query tables of a plan (None: every one), in the config's
        order."""
        planned = {query.decl.name for query in plan.queries}
        return [
            decl.name
            for decl in self._config.query_tables or []
            if decl.name in planned and (tables is None or decl.name in tables)
        ]

    def _compiled(
        self,
        compile_declared: (
            "Callable[[frozenset[str] | None, WholeTables], list[QuerySpec]]"
        ),
        tables: frozenset[str] | None,
        static_write_mode: Literal["create", "replace"],
        whole: WholeTables,
    ) -> "tuple[list[QuerySpec], list[QuerySpec]]":
        """The selected declared tables of one moment, and the selected ones of the
        calendar and the supplements.

        A selection of the calendar and supplements alone compiles no declared
        table: no horizon or tape is opened and no notice given.

        Args:
            compile_declared: As `_answer`.
            tables: The selected names, or None for every table.
            static_write_mode: The calendar's and the supplements' write_mode.
            whole: The tables wanted whole at the moment, selected or not; filled
                here. What only is wanted whole is not returned.

        Returns:
            Both, each in the warehouse's order.

        Raises:
            ExportError: As `build_query_specs`, or a supplement is refused.
        """
        declarations = {decl.name for decl in self._dimensional.tables}
        if tables is None:
            declared = compile_declared(None, whole)
        else:
            names = tables & declarations
            declared = (
                compile_declared(names, whole)
                if names or whole.names & declarations
                else []
            )
        static = [
            spec
            for spec in (
                whole.store(replace(static_spec, write_mode=static_write_mode), None)
                for static_spec in self._static_specs
            )
            if tables is None or spec.table_name in tables
        ]
        return declared, static

    def _in_calendar(
        self,
        declared: "list[QuerySpec]",
        whole: WholeTables,
        read_by: "Mapping[str, str]",
    ) -> "list[QuerySpec]":
        """The range guard over the delivered tables and those a query reads beside
        the calendar, each once: a join of the two would drop a row outside the range
        without a word. Such a table is guarded whole, in its stored rows, of which
        what is delivered is all or a part; any other as it is delivered.

        Args:
            declared: The delivered declared tables.
            whole: The tables stored whole at the moment.
            read_by: Each table that a query reads beside the calendar -> such a
                query table (`read_beside`). All its rows have to lie in the
                calendar, delivered or not.

        Returns:
            `declared`, those guarded as delivered staged (`stage_guarded_specs`);
            unchanged without a calendar.

        Raises:
            DateRefOutOfRange: The first table in the config's order with a date key
                outside the calendar.
        """
        calendar = self._config.date_dimension
        if calendar is None:
            return declared
        read = {name: s for name, s in whole.specs.items() if name in read_by}
        delivered = {
            spec.table_name: spec
            for spec in stage_guarded_specs(
                [spec for spec in declared if spec.table_name not in read]
            )
        }
        guarded = read | delivered
        check_date_refs_in_range(
            self._emit,
            [guarded[t.name] for t in self._dimensional.tables if t.name in guarded],
            calendar,
            read_by,
        )
        return [delivered.get(spec.table_name, spec) for spec in declared]

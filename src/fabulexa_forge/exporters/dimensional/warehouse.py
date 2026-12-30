"""The one place that puts a warehouse together.

A warehouse is a dimensional config's declared tables, then its generated
calendar, then its supplements, in that order, no `date_ref` key outside the
calendar's range. `Warehouse` answers for it at every moment forge exports: the
tape's end (`full`, the full export), a window (`window`, the incremental driver
and shaped playback) and the tape as of T (`state`, shaped playback), and lists
its tables with their delivery classes without reading data (`delivery_classes`,
a playback's open).
"""

from __future__ import annotations

from dataclasses import replace
from functools import cached_property, partial
from typing import TYPE_CHECKING, Literal

from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.exporters.date_dimension import (
    check_date_refs_in_range,
    compile_date_dimension_spec,
    stage_guarded_specs,
)
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
    build_tape_query_specs,
)
from fabulexa_forge.exporters.dimensional.validation import (
    check_instant_formats,
    resolve_table,
)
from fabulexa_forge.exporters.dimensional.windowing import window_delivery_class
from fabulexa_forge.exporters.supplements import compile_supplement_specs

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import DimensionalConfig, ExportConfig
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.horizon import WindowDelivery
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.exporters.supplements import ResolvedSupplement
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit


class Warehouse:
    """A dimensional config bound to an open emit.

    The calendar and the supplements are the same at every moment: they are
    compiled, and a supplement's cells checked, once per instance, after the
    first compile or listing of the declared tables, whose refusals therefore
    come first.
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

    def delivery_classes(self) -> "dict[str, WindowDelivery]":
        """Every table of the warehouse and how a window delivers it.

        Runs the mode's full config validation, reading no emit data: refuses the
        marked instants the config ships without a format, all at once
        (`check_instant_formats`), then resolves every declaration as the
        full export does (`resolve_table`), then compiles the calendar and the
        supplements. A table a marked bundle omits (its `key` loses a column)
        is left out, as no moment delivers it.

        Returns:
            Table name -> delivery class, in the warehouse's order: a declared
            table's is `window_delivery_class` of its resolved declaration, the
            calendar's and a supplement's 'snapshot'.

        Raises:
            ExportError: A business rule fails.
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
        classes: dict[str, WindowDelivery] = {}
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
        return classes | {spec.table_name: "snapshot" for spec in self._static_specs}

    def full(self, check_names: "Callable[[Sequence[str]], None]") -> "list[QuerySpec]":
        """Every table at the tape's end, as the full export writes it.

        Args:
            check_names: As `_assemble`.

        Returns:
            As `_assemble`, write_mode 'create'.

        Raises:
            ExportError: As `build_query_specs` and `_assemble`.
        """
        return self._assemble(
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
            check_names: As `_assemble`.

        Returns:
            As `_assemble`; a declared table's write_mode is its delivery's
            (`build_query_specs` under a window), the calendar's and a
            supplement's 'replace'.

        Raises:
            ExportError: As `build_query_specs` (WindowKeyDuplicate included)
                and `_assemble`.
        """
        return self._assemble(
            partial(self._compile_tape, window), tables, "replace", check_names
        )

    def state(
        self, at_sim_time: int, tables: frozenset[str] | None
    ) -> "list[QuerySpec]":
        """The selected tables as if the emit's slice ended at T.

        The declared tables' full-export compile over the truncated tape
        (`build_tape_query_specs`), its staged relations registered on the emit.
        No windowed rule runs.

        Args:
            at_sim_time: The inclusive position T (ns).
            tables: The selected names, or None for every table.

        Returns:
            As `_assemble`, write_mode 'create'.

        Raises:
            ExportError: As `build_tape_query_specs` and `_assemble`.
        """
        return self._assemble(
            partial(self._compile_state, at_sim_time), tables, "create", None
        )

    def _compile_tape(
        self, window: "Window | None", tables: frozenset[str] | None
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
        )

    def _compile_state(
        self, at_sim_time: int, tables: frozenset[str] | None
    ) -> "list[QuerySpec]":
        """The named declared tables (None: every one) over the tape cut at T."""
        sidecar = self._emit.sidecar
        tape = open_truncated_tape(sidecar, require_single_branch(sidecar), at_sim_time)
        self._emit.register_staged(tape.staged)
        return build_tape_query_specs(
            self._emit,
            self._dimensional,
            self._anchor,
            tape,
            self._notice_sink,
            election=self._election,
            tables=tables,
        )

    def _assemble(
        self,
        compile_declared: "Callable[[frozenset[str] | None], list[QuerySpec]]",
        tables: frozenset[str] | None,
        static_write_mode: Literal["create", "replace"],
        check_names: "Callable[[Sequence[str]], None] | None",
    ) -> "list[QuerySpec]":
        """The selected tables of one moment, in the warehouse's order, guarded.

        A selection of the calendar and supplements alone compiles no declared
        table: no horizon or tape is opened and no notice given.

        Args:
            compile_declared: Compiles the named declared tables (None: every
                one) at the moment.
            tables: The selected names, or None for every table.
            static_write_mode: The calendar's and the supplements' write_mode.
            check_names: The caller's refusals over the names of the assembled
                tables, or None. Runs before the range guard, so what the names
                show is refused before a fact is built.

        Returns:
            One QuerySpec per selected table; with a calendar, every table the
            range guard reads staged (`stage_guarded_specs`), so whoever writes
            it reads the rows the guard read.

        Raises:
            ExportError: A supplement is refused, or DateRefOutOfRange.
        """
        if tables is None:
            declared = compile_declared(None)
        else:
            names = tables - {spec.table_name for spec in self._static_specs}
            declared = compile_declared(names) if names else []
        static = [
            replace(spec, write_mode=static_write_mode)
            for spec in self._static_specs
            if tables is None or spec.table_name in tables
        ]
        if check_names is not None:
            check_names([spec.table_name for spec in (*declared, *static)])
        if self._config.date_dimension is not None:
            declared = stage_guarded_specs(declared)
            check_date_refs_in_range(self._emit, declared, self._config.date_dimension)
        return [*declared, *static]

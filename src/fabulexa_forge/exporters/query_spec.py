"""Mode-neutral compiled-table representation shared by every exporter engine.

`QuerySpec` used to live in the dimensional engine; it is relocated here so a
second mode (source) can compile to the same writer-ready shape without
importing across mode boundaries (exporters.source must never import
exporters.dimensional, or vice versa). `write_query_specs` is the shared
full-export write dispatch every mode's `export_*` entry point calls.
`keys_not_declarable_csv_notice` is the shared notice the base and source
full-export entry paths, and the incremental driver, all emit identically
when `declare_keys` meets a CSV target.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from fabulexa_forge.errors import MultiPartQuery
from fabulexa_forge.notices import Notice
from fabulexa_forge.reader.staging import relations_read

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    import pyarrow as pa

    from fabulexa_forge.anchor import TemporalRender
    from fabulexa_forge.config.models import ExportConfig, PartialElection
    from fabulexa_forge.exporters.date_dimension import CalendarSource
    from fabulexa_forge.exporters.supplements import SupplementSource
    from fabulexa_forge.reader.documentation import ColumnDoc, EnumOption
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.staging import StagedRelation


@dataclass(frozen=True)
class TableKeys:
    """Declared key metadata for one compiled output table.

    Column names are post-`rename` output names. Carried by `QuerySpec`;
    materialized as constraints by the DuckDB writer, reported as
    undeliverable by the CSV dispatch.

    A table with nothing to declare carries `QuerySpec.keys = None`, never
    an empty `TableKeys`: every constructed instance has a non-empty
    `primary_key` (the resolution table always yields one), while `unique`
    may be empty (no block claim → identity keys only).
    """

    primary_key: tuple[str, ...]
    unique: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class GrainChannelDoc:
    """A grain channel's forge-resolved documentation: a column a grain
    builds from several source series, which no one sidecar column documents
    (the journey grain's `lifecycle`, `state` and `run`, dimensional.md).

    `description` is the channel's structural description in the consumer's
    voice; `enum_options` its declared values, empty when it declares none.
    """

    description: str
    enum_options: "tuple[EnumOption, ...]"


@dataclass(frozen=True)
class ColumnProvenance:
    """The one source column that faithfully fed an output column.

    Stamped at plan compile for columns whose value is the faithful carry
    of exactly one source (table, column). Computed and multi-source
    columns get no entry — absence is the "inherits nothing" answer.

    `value_map` is set only for a `derived: value_map` column: the applied
    substitution as (source value, rendered output text) pairs in the map's
    declaration order. The dictionary resolvers translate the source
    property's declared enum values through it so the documented domain is
    the values the column actually renders; None means the carry is
    value-identical.

    `channel` is set only for a carry of a grain channel
    (`GrainChannelDoc`): the dictionary resolvers read its description and
    declared values in place of the source column's; None everywhere else.

    `kept_keys` is set only for a JSON column published under
    `json_keys.keep`: the published keys, in `keep` order. The dictionary
    resolvers describe the column by them and give it neither the source
    column's declared values nor its unit, since each speaks of the whole
    payload and may name a key the export leaves out; None everywhere else.

    `partial` is set only for a column under a `duration` or `bool_parse`
    election: the election. The dictionary resolvers give the column none of the
    source column's declared values, which are nanoseconds or the raw texts, and
    a `duration` its unit in place of the source column's; None everywhere else.

    `history_of` is set only for a carry of a history grain's `value`: the
    property whose changes it holds, as (records table, column). `value` itself
    says nothing of what they measure; None everywhere else.
    """

    source_table: str
    source_column: str
    value_map: tuple[tuple[str, str], ...] | None = None
    channel: GrainChannelDoc | None = None
    kept_keys: tuple[str, ...] | None = None
    partial: "PartialElection | None" = None
    history_of: tuple[str, str] | None = None


@dataclass(frozen=True)
class KindValueEntry:
    """One rendered label of a kind-name-as-value output column.

    label is the post-`kind_labels` rendered value; source_kind names the
    kind whose rows render under it; author_description is the author's
    gloss for the label (an event source's `description`), None when the
    author gave none. List order is the plan's event-source compile order.
    """

    label: str
    source_kind: str
    author_description: str | None


@dataclass(frozen=True)
class ReferenceCondition:
    """The rows one reference speaks of: those whose `column` holds `value`.

    `column` is a delivered column of the referencing table; `value` the text
    it prints.
    """

    column: str
    value: str


@dataclass(frozen=True)
class ColumnReference:
    """One place a reference column's value may point.

    `table` is an output table of the same export. `column` is the column of
    it the value equals, or None when the table delivers none. `when` limits
    the entry to some rows, or None for all. `partial` is True when a value
    may have no row there in a clean export: the target table selects rows,
    or a `--from` / `--to` range delivers only part of it.
    """

    table: str
    column: str | None
    when: ReferenceCondition | None
    partial: bool


TableForm = Literal[
    "fact",
    "fact_span",
    "dimension",
    "dimension_other",
    "dimension_history",
    "current_records",
    "link_span",
    "link",
    "change_log",
    "every_record",
    "calendar",
    "side_table",
]


@dataclass(frozen=True)
class TableShape:
    """What a reader is looking at: one output table's form.

    `start` and `end` are the delivered names of the columns bounding a
    `dimension_history` or `link_span` row, each None when not delivered and
    on every other form. `selected` is True when the config selects the
    table's rows (`where` / `state`).
    """

    form: TableForm
    start: str | None
    end: str | None
    selected: bool


def build_carried_provenance(
    source_table: str,
    columns: "Iterable[tuple[str, str]]",
    kept_keys: "Mapping[str, tuple[str, ...]]",
    partials: "Mapping[str, PartialElection]",
) -> "dict[str, ColumnProvenance]":
    """Stamp provenance for a set of straight (source, output) column carries.

    Shared by the source and base plan builders: every output column of a
    `state` / `junction` table or a base flat table is a faithful, single-
    source carry — projection, rename, or cast-back — of one source column
    on one source table (no `lookup` / `derived` mode, unlike dimensional),
    so one uniform map suffices for all three.

    Args:
        source_table: The one source table every entry is keyed against.
        columns: (source column, output column) pairs — the caller's final,
            post-selection/rename column set. A caller excludes any column
            whose value is not a faithful single-source carry (e.g. a base
            table's re-derived `<kind>_key` / `<p>_key` edge keys) before
            calling this.
        kept_keys: Source column -> the keys it is published by
            (`json_keys.keep`), stamped on that column's entry; no entry for
            a column published whole.
        partials: Source column -> the `duration` or `bool_parse` election it
            is published under, stamped likewise.

    Returns:
        Output column name -> ColumnProvenance, one entry per pair.
    """
    return {
        out: ColumnProvenance(
            source_table=source_table,
            source_column=src,
            kept_keys=kept_keys.get(src),
            partial=partials.get(src),
        )
        for src, out in columns
    }


@dataclass(frozen=True)
class CountedChange:
    """One date the event log's `changes` carry as a whole number by election.

    `name` is its key in `changes`, on rows of `item_type`; `render` an epoch
    format, or the raw count.
    """

    item_type: str
    name: str
    render: "TemporalRender"


@dataclass(frozen=True)
class TableReport:
    """One output table as written.

    `columns` are (output name, type-text) pairs in output order, transcribed
    from the written relation (`WrittenRelation.columns`).
    `row_count` is None on windowed invocations. `keys` is the table's
    declared `TableKeys`, or None when nothing was declared or the
    declaration was CSV-dropped. `shape`, `write_mode`, `upsert_key`,
    `provenance`, `kind_values`, `author_descriptions`,
    `author_table_description`, `supplement`, `calendar`, `references`,
    `window_bounds`, `computed_docs`, `counted_instants` and
    `counted_changes` are forwarded
    verbatim from the compiled `QuerySpec` that produced this table — no default, so
    every report-assembly call site states them explicitly.
    `supplement` is set iff this table is a supplement, None for a mode
    table. `calendar` is set iff this table is the generated `dim_date`.
    `references` maps each output column that points at another output
    table to the places its value may point; empty when the table references
    nothing. `window_bounds` maps each bound-shape `date_ref` output column to
    the bound it addresses; every key is also a `references` key pointing at
    `dim_date`. `computed_docs` maps each described computed column to
    forge's description of it; disjoint from `provenance`.
    `counted_instants` maps each column that carries a moment as a whole number
    by election to its format: an epoch one, or the raw count.
    `counted_changes` lists the same of an event log's `changes` entries, empty
    on every other table.
    """

    name: str
    columns: tuple[tuple[str, str], ...]
    row_count: int | None
    keys: TableKeys | None
    shape: TableShape
    """What a reader is looking at (no default: every compiler states it).
    `shape.form == "change_log"` is the one mark of the source event log."""
    write_mode: Literal["create", "append", "replace", "upsert"]
    upsert_key: tuple[str, ...] | None
    """The spec's `upsert_key`, forwarded: set iff `write_mode` is 'upsert'."""
    provenance: "Mapping[str, ColumnProvenance]"
    kind_values: "Mapping[str, tuple[KindValueEntry, ...]]"
    author_descriptions: "Mapping[str, str]"
    author_table_description: str | None
    supplement: "SupplementSource | None"
    calendar: "CalendarSource | None"
    references: "Mapping[str, tuple[ColumnReference, ...]]"
    window_bounds: "Mapping[str, Literal['valid_from', 'valid_to']]"
    computed_docs: "Mapping[str, ColumnDoc]"
    counted_instants: "Mapping[str, TemporalRender]"
    counted_changes: "tuple[CountedChange, ...]"


@dataclass(frozen=True)
class ExportReport:
    """Per-table reports for one export invocation, in plan iteration order.

    Returned by every file-writing export entry point in place of the bare
    table -> row-count mapping.
    """

    tables: tuple[TableReport, ...]


@dataclass(frozen=True)
class QuerySpec:
    """A compiled output table: its author-facing name, ordered parts, and
    write mode.

    `parts` is the table's rows as one or more SELECTs, each with its own
    total ORDER BY: the table is their concatenation in tuple order. Every
    mode's table is one part except the dimensional journey grain's, one
    per lifecycle in registry order — run one at a time, so no query holds
    every lifecycle's interval operators at once. An executor runs the
    parts in order and appends; `sql` is the one-part view, refusing a
    multi-part table with `MultiPartQuery`.

    Full export compiles every table with write_mode='create'. A windowed
    compile tags each table by its delivery class: 'append' (insert the
    relation), 'replace' (replace the table with the relation), or 'upsert'
    (delete every target row whose `upsert_key` columns equal a relation
    row's — NULL equal to NULL — then insert the relation). `upsert_key` is
    the reconciling key, in declared key order, present iff write_mode is
    'upsert'. `table_name` is always the author-facing output name.

    `provenance`, `kind_values`, and `author_descriptions` are keyed by
    output column name (post-rename). Empty means nothing stamped; every
    mode engine stamps at plan compile (tests pin per-mode stamping).

    `author_table_description` is the mode's table-level override translated
    at plan compile; None means no override. `shape` is stamped at plan
    compile by every mode and by the calendar and supplement compilers, and
    forwarded to `TableReport`; the `change_log` form is the one table whose
    documentation the companion dictionary answers from the forge-pinned
    event-log set. `supplement` is set iff this spec is a supplement table;
    forwarded to `TableReport` by both report-assembly sites
    (`write_query_specs`, the driver's `_build_windowed_report`). `references`
    maps an output column to the places its value may point, with no entry for
    a column that references nothing. Stamped at plan compile by every mode
    (its `references` module), left empty by the calendar / supplement
    compilers, and forwarded to `TableReport` the same way. `calendar` is set
    iff this spec is the generated `dim_date`; forwarded to `TableReport` by
    both report-assembly sites. `window_bounds` maps each bound-shape `date_ref`
    output column to the bound it addresses. Stamped at dimensional plan
    compile beside `references`, in declaration order
    (`_table_window_bounds`); every other mode and the calendar / supplement
    compilers leave it empty. Forwarded to `TableReport` by both
    report-assembly sites. `computed_docs` maps an output column the plan
    computes, which no source column documents, to forge's description of
    it; disjoint from `provenance`. Stamped at dimensional plan compile
    (`_table_computed_docs`) and base plan build (`_number_docs`), empty for
    every other mode, and forwarded to `TableReport` the same way.
    `counted_instants` maps an output column to the epoch format or the raw
    count its election names (`instant_formats.counted_instants`), stamped by
    every mode and forwarded likewise; `counted_changes` the event log's
    `changes` entries that do, stamped by the source compile.
    `staged` is every staged relation (`reader.staging`) the parts read: the
    truncated tape's relations a horizon compile's parts (or the log's arms)
    read, stamped by every horizon compile (`with_staged_reads`; a window's
    delta carries both horizons'), and the source event log's arms, set by the
    source compile; empty for a spec reading no staged relation. Every site
    that runs a spec's parts registers `staged` on its emit immediately before
    (`register_spec_staging`, `query_spec_arrow`; idempotent), so a spec held
    while any number of other asks evict its horizon answers when run: its
    relations are registered again and rebuilt.
    """

    table_name: str
    parts: tuple[str, ...]
    write_mode: Literal["create", "append", "replace", "upsert"]
    shape: TableShape
    """What a reader is looking at (no default: every compiler states it).
    `shape.form == "change_log"` is the one mark of the source event log."""
    keys: TableKeys | None = None
    upsert_key: tuple[str, ...] | None = None
    provenance: "Mapping[str, ColumnProvenance]" = field(default_factory=dict)
    kind_values: "Mapping[str, tuple[KindValueEntry, ...]]" = field(
        default_factory=dict
    )
    author_descriptions: "Mapping[str, str]" = field(default_factory=dict)
    author_table_description: str | None = None
    supplement: "SupplementSource | None" = None
    references: "Mapping[str, tuple[ColumnReference, ...]]" = field(
        default_factory=dict
    )
    calendar: "CalendarSource | None" = None
    window_bounds: "Mapping[str, Literal['valid_from', 'valid_to']]" = field(
        default_factory=dict
    )
    computed_docs: "Mapping[str, ColumnDoc]" = field(default_factory=dict)
    counted_instants: "Mapping[str, TemporalRender]" = field(default_factory=dict)
    counted_changes: "tuple[CountedChange, ...]" = ()
    staged: "tuple[StagedRelation, ...]" = ()

    @property
    def sql(self) -> str:
        """The table's one SELECT.

        Raises:
            MultiPartQuery: The table compiles to more than one part; its
                consumer must run `parts` in order instead.
        """
        if len(self.parts) != 1:
            raise MultiPartQuery(
                f"table '{self.table_name}' compiles to {len(self.parts)} ordered"
                " parts; this consumer runs one query and cannot deliver it"
            )
        return self.parts[0]


def with_staged_reads(
    spec: QuerySpec, relations: "tuple[StagedRelation, ...]"
) -> QuerySpec:
    """`spec`, its `staged` led by every relation of `relations` (a truncated
    tape's) that its parts or its own staged relations' statements read.

    Args:
        spec: A spec compiled against the relations.
        relations: The candidate relations (`TruncatedTape.staged`).

    Returns:
        The spec with `staged` = the relations read, `relations` order, then
        its own.
    """
    sqls = (*spec.parts, *(s for own in spec.staged for s in own.statements))
    return replace(spec, staged=relations_read(relations, sqls) + spec.staged)


def query_spec_arrow(emit: "Emit", spec: QuerySpec) -> "pa.Table":
    """Run one spec's parts as one Arrow table, its staged relations registered
    first (`register_spec_staging`, then `query_parts_arrow`).

    Args:
        emit: The open emit.
        spec: The compiled spec.

    Returns:
        As `query_parts_arrow` over `spec.parts`.
    """
    register_spec_staging(emit, (spec,))
    return query_parts_arrow(emit, spec.parts)


def query_parts_arrow(emit: "Emit", parts: tuple[str, ...]) -> "pa.Table":
    """Materialize a table's ordered parts as one Arrow table.

    Runs each part on its own (`emit.query_typed`) and concatenates the
    results in part order, so DuckDB never plans two parts in one query.

    Args:
        emit: The open emit.
        parts: A compiled table's `QuerySpec.parts`.

    Returns:
        The parts' rows, concatenated in order; a column of a type Arrow
        cannot carry holds its DuckDB text, its field naming the type
        (`CarriedTable.data`).
    """
    import pyarrow as pa

    return pa.concat_tables([emit.query_typed(part, ()).data for part in parts])


NOTICE_KEYS_NOT_DECLARABLE_CSV = "keys-not-declarable-csv"
"""The notice code 'keys-not-declarable-csv'."""


def keys_not_declarable_csv_notice() -> Notice:
    """The one notice a declare_keys-under-CSV invocation emits.

    Shared by the base and source full-export entry paths and the incremental
    driver so all three emit an identical, deterministic message: CSV carries
    no constraint surface, the data is unchanged, and the declaration is
    dropped for this invocation.

    Returns:
        A Notice with code NOTICE_KEYS_NOT_DECLARABLE_CSV and a fully
        rendered, self-contained message.
    """
    return Notice(
        code=NOTICE_KEYS_NOT_DECLARABLE_CSV,
        message=(
            "declare_keys is on, but CSV carries no constraint surface: the"
            " data is unchanged, and the key declaration is dropped for this"
            " invocation"
        ),
    )


def declare_keys_active(config: "ExportConfig") -> bool:
    """Whether the config's mode section has `declare_keys` on.

    Dispatches on `config.mode` to the matching section — dimensional carries
    no `declare_keys` field, so it is always off. Absent section or absent/
    False `declare_keys` is off: `declare_keys` is never invented, only read
    from config. Shared by the base engine, source engine, and incremental
    driver so all three read the same semantic-default posture.

    Args:
        config: The validated export config.

    Returns:
        True iff the mode-matching section is present and declare_keys is True.
    """
    if config.mode == "base":
        return config.base is not None and config.base.declare_keys is True
    if config.mode == "source":
        return config.source is not None and config.source.declare_keys is True
    return False


def register_spec_staging(emit: "Emit", specs: "Iterable[QuerySpec]") -> None:
    """Register every spec's staged relations (`QuerySpec.staged`) on the emit
    that will run them (`Emit.register_staged`), in one registration (so every
    horizon they read is held).

    Called immediately before running the specs' parts by every site that runs
    them; idempotent.

    Args:
        emit: The emit the specs' parts run on.
        specs: The compiled specs.
    """
    emit.register_staged(relation for spec in specs for relation in spec.staged)


def write_query_specs(
    emit: "Emit",
    specs: list[QuerySpec],
    out: "Path",
    fmt: Literal["csv", "duckdb"],
) -> ExportReport:
    """Dispatch a full-export QuerySpec list to the writer selected by fmt.

    Every mode's full-export path (dimensional, source, base) compiles to
    this one shape and shares this dispatch: flattens to name -> parts and
    hands off to `writers.duckdb.write_duckdb`, or one `writers.csv.write_csv`
    call per table, each running the spec's ordered parts one at a time
    and appending, every spec's staged relations registered first
    (`register_spec_staging`). Every full-export spec is `write_mode='create'`.

    Args:
        emit: The open emit.
        specs: The compiled QuerySpecs (each write_mode='create').
        out: The output target — a directory receiving one `<table>.csv` per
            table (fmt='csv'), or the `.duckdb` file path to create
            (fmt='duckdb').
        fmt: Output format.

    Returns:
        One `TableReport` per spec, in plan iteration order — row count (the
        sum over the spec's parts) and columns from the writer's
        `WrittenRelation`, `keys` the spec's declared keys under
        `fmt='duckdb'`, always None under `fmt='csv'` (CSV carries no
        constraint surface). A table whose query resolved to
        no rows is still reported — empty typed DuckDB table or header-only
        CSV — never dropped.

    Raises:
        ExportRuntimeError: A writer fails.
    """
    register_spec_staging(emit, specs)
    queries = {spec.table_name: spec.parts for spec in specs}

    if fmt == "duckdb":
        from fabulexa_forge.writers.duckdb import write_duckdb

        keys = {spec.table_name: spec.keys for spec in specs if spec.keys is not None}
        written = write_duckdb(emit, queries, out, keys)
        return ExportReport(
            tables=tuple(
                TableReport(
                    name=spec.table_name,
                    columns=written[spec.table_name].columns,
                    row_count=written[spec.table_name].row_count,
                    keys=spec.keys,
                    shape=spec.shape,
                    write_mode=spec.write_mode,
                    upsert_key=spec.upsert_key,
                    provenance=spec.provenance,
                    kind_values=spec.kind_values,
                    author_descriptions=spec.author_descriptions,
                    author_table_description=spec.author_table_description,
                    supplement=spec.supplement,
                    calendar=spec.calendar,
                    references=spec.references,
                    window_bounds=spec.window_bounds,
                    computed_docs=spec.computed_docs,
                    counted_instants=spec.counted_instants,
                    counted_changes=spec.counted_changes,
                )
                for spec in specs
            )
        )

    from fabulexa_forge.writers.csv import write_csv

    tables: list[TableReport] = []
    for spec in specs:
        relation = write_csv(emit, spec.table_name, spec.parts, out)
        tables.append(
            TableReport(
                name=spec.table_name,
                columns=relation.columns,
                row_count=relation.row_count,
                keys=None,
                shape=spec.shape,
                write_mode=spec.write_mode,
                upsert_key=spec.upsert_key,
                provenance=spec.provenance,
                kind_values=spec.kind_values,
                author_descriptions=spec.author_descriptions,
                author_table_description=spec.author_table_description,
                supplement=spec.supplement,
                calendar=spec.calendar,
                references=spec.references,
                window_bounds=spec.window_bounds,
                computed_docs=spec.computed_docs,
                counted_instants=spec.counted_instants,
                counted_changes=spec.counted_changes,
            )
        )
    return ExportReport(tables=tuple(tables))

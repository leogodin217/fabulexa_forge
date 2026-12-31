"""The generated calendar: `dim_date` compile + the `date_ref` range guard.

Beside `exporters/supplements.py` — the mode-neutral position the supplement
compile and cell probe occupy, importable by `query_spec.py` and
`companion/dictionary.py` without reaching into `exporters/dimensional/`.
`compile_date_dimension_spec` is a pure function of the declared range: no
emit, no anchor, no session, so every caller compiles it before any horizon
opens. `check_date_refs_in_range` is the range guard: the last pre-write gate
every `date_ref`-bearing invocation runs before the first byte lands.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Final, Literal, cast

from fabulexa_forge._sql import date_key_expr
from fabulexa_forge.errors import DateRefOutOfRange
from fabulexa_forge.exporters.query_spec import (
    QuerySpec,
    TableShape,
    register_spec_staging,
)
from fabulexa_forge.reader.staging import (
    create_temp_table_from,
    staged_reference,
    staged_relation,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import date

    from fabulexa_forge.config.models import DateDimensionConfig
    from fabulexa_forge.exporters.query_spec import ColumnReference
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.staging import StagedRelation

DATE_DIMENSION_TABLE_NAME: Final = "dim_date"
"""The generated calendar's published output-table name — mode-definitional."""

DATE_DIMENSION_KEY_COLUMN: Final = "date_key"
"""The calendar's key, the column every `date_ref` points at."""

DATE_DIMENSION_COLUMNS: Final[tuple[tuple[str, str], ...]] = (
    (DATE_DIMENSION_KEY_COLUMN, "INTEGER"),
    ("date", "DATE"),
    ("year", "INTEGER"),
    ("quarter", "INTEGER"),
    ("month", "INTEGER"),
    ("day", "INTEGER"),
    ("day_of_week", "INTEGER"),
    ("day_of_year", "INTEGER"),
    ("iso_year", "INTEGER"),
    ("iso_week", "INTEGER"),
    ("month_name", "VARCHAR"),
    ("day_name", "VARCHAR"),
    ("is_weekend", "BOOLEAN"),
)
"""The pinned (name, type-text) pairs of `dim_date`, in output order — the
one authority the relation, the documentation dictionary, and the tests read."""


@dataclass(frozen=True)
class CalendarSource:
    """Manifest-facing provenance of the generated calendar: the declared
    inclusive range."""

    from_: "date"
    to: "date"


def _dim_date_relation_sql(from_: "date", to: "date") -> str:
    """The `dim_date` SELECT: one calendar day per row, pinned columns, ordered.

    Args:
        from_: First calendar day, inclusive.
        to: Last calendar day, inclusive.

    Returns:
        The full SELECT — a `generate_series` day spine projected to
        `DATE_DIMENSION_COLUMNS` in order, ordered by `date_key`.
    """
    day = '"_days"."day"'
    return (
        'WITH "_days" AS ('
        f'SELECT CAST(generate_series AS DATE) AS "day" FROM'
        f" generate_series(DATE '{from_.isoformat()}', DATE '{to.isoformat()}',"
        " INTERVAL 1 DAY)"
        ") SELECT"
        f' {date_key_expr(day)} AS "date_key",'
        f' {day} AS "date",'
        f' CAST(year({day}) AS INTEGER) AS "year",'
        f' CAST(quarter({day}) AS INTEGER) AS "quarter",'
        f' CAST(month({day}) AS INTEGER) AS "month",'
        f' CAST(day({day}) AS INTEGER) AS "day",'
        f' CAST(isodow({day}) AS INTEGER) AS "day_of_week",'
        f' CAST(dayofyear({day}) AS INTEGER) AS "day_of_year",'
        f' CAST(isoyear({day}) AS INTEGER) AS "iso_year",'
        f' CAST(week({day}) AS INTEGER) AS "iso_week",'
        f' monthname({day}) AS "month_name",'
        f' dayname({day}) AS "day_name",'
        f' (isodow({day}) >= 6) AS "is_weekend"'
        ' FROM "_days" ORDER BY "date_key"'
    )


def compile_date_dimension_spec(
    config: "DateDimensionConfig",
    write_mode: Literal["create", "replace"],
) -> QuerySpec:
    """Compile the generated calendar into a QuerySpec.

    The SQL is one `generate_series(DATE from, DATE to, INTERVAL 1 DAY)`
    relation, each element cast to DATE, projected to the pinned
    `DATE_DIMENSION_COLUMNS` in order (every integer part cast to INTEGER,
    `date_key` through `date_key_expr`, `day_of_week` ISO 1 = Monday,
    `is_weekend` = `day_of_week >= 6`, English month / day names), ordered
    by `date_key`. Carries `table_name=DATE_DIMENSION_TABLE_NAME`, no keys,
    empty provenance / kind_values / author_descriptions / references, no
    table description, the `calendar` shape, `supplement=None`, and
    `CalendarSource(from, to)`. A pure function of the config block — no
    emit, no anchor, no session — so every caller compiles it before any
    horizon opens.

    Args:
        config: The validated `date_dimension` block.
        write_mode: 'create' for a full export, 'replace' for a windowed
            compile — the caller's delivery regime, never inferred.

    Returns:
        The `dim_date` QuerySpec.
    """
    return QuerySpec(
        table_name=DATE_DIMENSION_TABLE_NAME,
        parts=(_dim_date_relation_sql(config.from_, config.to),),
        write_mode=write_mode,
        shape=TableShape(form="calendar", start=None, end=None, selected=False),
        calendar=CalendarSource(from_=config.from_, to=config.to),
    )


def is_calendar_key(references: "Sequence[ColumnReference]") -> bool:
    """Whether one of a column's references is the generated calendar's key.

    Both halves are read: without a `date_dimension` block, `dim_date` is a
    name an author may give a table of their own.

    Args:
        references: One output column's references, empty when it has none.

    Returns:
        True iff one names `dim_date.date_key`.
    """
    return any(
        reference.table == DATE_DIMENSION_TABLE_NAME
        and reference.column == DATE_DIMENSION_KEY_COLUMN
        for reference in references
    )


def _date_ref_columns(spec: QuerySpec) -> list[str]:
    """The spec's output columns that reference `dim_date`, output order.

    Args:
        spec: A compiled QuerySpec.

    Returns:
        Every output column name with a calendar-key reference
        (`is_calendar_key`), in `references`' insertion order.
    """
    return [
        column
        for column, references in spec.references.items()
        if is_calendar_key(references)
    ]


def _guarded_part_relation(table_name: str, index: int, part: str) -> "StagedRelation":
    """One guarded part as a single-read staged relation.

    Args:
        table_name: The spec's output table name.
        index: The part's position in the spec's parts.
        part: The part's compiled SELECT.

    Returns:
        A single-read relation without a horizon (`staged_relation`) whose one
        statement is `CREATE TEMP TABLE <name> AS <part>`, led by a comment
        naming the table (hex of its UTF-8) and the part index, so two tables
        of identical SQL stage as two relations, each read by its own write.
    """
    label = f"/* range-guarded table {table_name.encode().hex()} part {index} */"
    return staged_relation(
        partial(create_temp_table_from, f"{label} {part}"),
        horizon=None,
        single_read=True,
    )


def _stage_guarded(spec: QuerySpec) -> QuerySpec:
    """`spec` with every part replaced by the staged reference of its guarded
    relation (`_guarded_part_relation`), those relations appended to `staged`
    after the ones the parts read."""
    relations = tuple(
        _guarded_part_relation(spec.table_name, index, part)
        for index, part in enumerate(spec.parts)
    )
    return replace(
        spec,
        parts=tuple(staged_reference(relation) for relation in relations),
        staged=spec.staged + relations,
    )


def _reads_stored_rows(spec: QuerySpec) -> bool:
    """Whether every part only reads a relation the spec carries that outlives one
    read: a table stored whole, which the guard and the write read as it is."""
    stored = {staged_reference(r) for r in spec.staged if not r.single_read}
    return stored.issuperset(spec.parts)


def stage_guarded_specs(specs: "Sequence[QuerySpec]") -> list[QuerySpec]:
    """Stage each part of every spec the range guard probes.

    A spec with a `dim_date` column (`_date_ref_columns`) has every part
    replaced by `staged_reference(...)` of a single-read relation built from
    it (`_stage_guarded`), carried in its `staged` after the relations the part
    reads; every other spec is returned unchanged, one whose rows are stored
    already (`_reads_stored_rows`) among them. Pure: the sites register the
    returned specs' relations as every spec's (`register_spec_staging`).
    `check_date_refs_in_range` then probes the staged rows without consuming
    them (`Emit.probe`) and the writers or the asks read them, each relation
    dropped after that one read: the fact query runs once, the guard still
    refuses before any write, and the rows delivered are the staged rows in
    their staged order. A relation a refusal leaves unread is forgotten with
    the horizon its part reads (`StagingStore`), or, reading none, is the same
    relation again at the next stage of the same spec: none accumulates over
    asks or windows.

    Args:
        specs: The compiled specs of the invocation / window / ask.

    Returns:
        The specs in order, every guarded one staged.
    """
    return [
        _stage_guarded(spec)
        if _date_ref_columns(spec) and not _reads_stored_rows(spec)
        else spec
        for spec in specs
    ]


def _range_guard_sql(
    columns: "Sequence[str]", relation_sql: str, from_: "date", to: "date"
) -> str:
    """The one aggregate query probing every named column against the bounds.

    Args:
        columns: The spec's `date_ref` output columns, in output order.
        relation_sql: The spec's compiled relation.
        from_: The declared range's lower bound.
        to: The declared range's upper bound.

    Returns:
        A single-row SELECT: MIN/MAX per column (in order), then the lower
        and upper bound keys.
    """
    aggs = ", ".join(
        f'MIN("{column}") AS "_min{index}", MAX("{column}") AS "_max{index}"'
        for index, column in enumerate(columns)
    )
    lower = date_key_expr(f"DATE '{from_.isoformat()}'")
    upper = date_key_expr(f"DATE '{to.isoformat()}'")
    return (
        f'SELECT {aggs}, {lower} AS "_lower", {upper} AS "_upper"'
        f' FROM ({relation_sql}) AS "_rel"'
    )


def check_date_refs_in_range(
    emit: "Emit",
    specs: "Sequence[QuerySpec]",
    config: "DateDimensionConfig",
    read_by: "Mapping[str, str] | None" = None,
) -> None:
    """The range guard: every non-NULL `date_ref` value lies in the calendar.

    For each spec with at least one column whose references name the
    calendar's key, evaluates one aggregate query over each of
    the spec's parts via `emit.probe` — `MIN` and `MAX` of each such column,
    plus `date_key_expr` over `DATE '<from>'` and `DATE '<to>'` as the two
    bound keys, in the same statement — and compares each column's minimum
    over every part against the lower bound and maximum against the upper.
    Runs before the first write of an invocation (full export), before each
    window's write (incremental), and before each ask returns (shaped
    playback). Columns
    are checked in the spec's output order (`references` insertion order —
    stamped by the plan compile in declaration order); the first violating
    column refuses, its minimum reported when that is below the lower
    bound, else its maximum. NULL aggregates (an empty relation, or an
    all-NULL column) never violate. A spec whose `references` names no
    `dim_date` column is not probed. Reads only `spec.parts`,
    `spec.references`, and the block — never a sidecar, never a tape of
    its own: the compiled SQL is self-contained (the truncated-tape CTEs
    are inlined), so it runs on the entry point's own `emit`, each probed
    spec's staged relations registered first (`register_spec_staging`). Over
    the specs `stage_guarded_specs` returns, each part is its staged relation,
    built here once and kept for the read that delivers it.

    Args:
        emit: The open emit whose session evaluates each relation.
        specs: The compiled specs of the invocation / window / ask.
        config: The validated `date_dimension` block.
        read_by: Table -> a query table that reads all its rows and the calendar,
            whatever part of them is delivered; None for none.

    Raises:
        DateRefOutOfRange: A non-NULL value lies outside `[from, to]`; names
            the table, the column, the offending key as it appears in the
            column, the declared range as ISO dates, and the query table that
            reads the row, if one does.
    """
    for spec in specs:
        columns = _date_ref_columns(spec)
        if not columns:
            continue
        register_spec_staging(emit, (spec,))
        rows = [
            emit.probe(_range_guard_sql(columns, part, config.from_, config.to), ())[0]
            for part in spec.parts
        ]
        lower = cast(int, rows[0][-2])
        upper = cast(int, rows[0][-1])
        for index, column in enumerate(columns):
            minima = [
                cast(int, row[2 * index]) for row in rows if row[2 * index] is not None
            ]
            if not minima:
                continue
            minimum = min(minima)
            maximum = max(
                cast(int, row[2 * index + 1])
                for row in rows
                if row[2 * index + 1] is not None
            )
            reader = (read_by or {}).get(spec.table_name)
            if minimum < lower:
                _raise_out_of_range(spec.table_name, column, minimum, config, reader)
            if maximum > upper:
                _raise_out_of_range(spec.table_name, column, maximum, config, reader)


def _raise_out_of_range(
    table_name: str,
    column: str,
    key: int,
    config: "DateDimensionConfig",
    reader: str | None,
) -> None:
    """Raise `DateRefOutOfRange` for one violating column.

    Args:
        table_name: The spec's output table name.
        column: The violating output column name.
        key: The offending date key.
        config: The validated `date_dimension` block, for the range in the
            message.
        reader: The query table that reads all the table's rows and the calendar, or
            None.

    Raises:
        DateRefOutOfRange: Always.
    """
    why = (
        ""
        if reader is None
        else f"; query table '{reader}' reads all its rows and the calendar, so the"
        " range has to cover them"
    )
    raise DateRefOutOfRange(
        f"table '{table_name}' column '{column}': date key {key} lies"
        f" outside date_dimension {config.from_.isoformat()}..{config.to.isoformat()}"
        f"{why}"
    )

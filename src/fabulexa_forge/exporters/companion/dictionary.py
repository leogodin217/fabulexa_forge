"""Shared data-dictionary resolution for the README and manifest companions.

Both companions render the same resolved dictionary -- README prose and the
manifest's machine-readable mirror must never disagree -- so the resolution
lives here once and each companion builder renders it its own way (design
doc § The data dictionary in companion artifacts).

**Column resolution.** Author-first: the export config's `author_descriptions`
(dimensional `columns[].description`, source `descriptions`, base
`rename[].descriptions` — stamped onto `TableReport.author_descriptions` at
plan compile, keyed by output column name) is consulted first, on any
report; an entry re-voices a carried column's description while its unit
still inherits under the rules below, re-voices a described computed
column's the same way, or gives any other column with no carried provenance a
description-only doc where one otherwise wouldn't exist. Absent
an author entry, a report marked as the source event log resolves its
forge-pinned per-column descriptions next (mode-definitional, no config
surface — see `_EVENT_LOG_COLUMN_DESCRIPTIONS`). Absent both, resolution
falls to the carried-column rule that follows.

A column with no carried provenance entry (computed,
or fed by more than one source) inherits nothing; it resolves to the doc the
plan stamped for it (`TableReport.computed_docs`), or to none. A carried
column's documentation is its source column's resolved `ColumnDoc` — except the
pinned structural strings whose prose points at base-layer structure a
shaped export does not contain, which render here with that pointer clause
rewritten out (`_EXPORT_STRUCTURAL_REWRITES`; the contract's § Structural
column descriptions makes verbatim embedding a MAY, and a renamed export
has left the naming domain those clauses point into). Unit inheritance
stops where a rendering election left the source's raw-nanosecond ("ns")
form for something else -- a temporal/instant rendering turns a raw ns
integer into a DATE/TIMESTAMPTZ value the unit no longer describes; every
other declared unit rides its rendering (decimal, json_precision,
cast-back) unchanged, since none of those change *what* the value counts.

**Table resolution.** Author-first: the report's `author_table_description`
(stamped from the export config) is consulted first. Absent that, a report
marked as the source event log resolves to the forge-pinned event-log table
description (mode-definitional, no config surface). Absent both, a table's
description forwards iff every one of its carried columns agrees on a single
source table -- the "one authority" resolution generalised to table
granularity. A table spanning several source tables (a dimensional lookup,
the source event log's multi-kind union) forwards nothing; there is no
single subject to attribute it to.

**Closed-domain columns.** A carried column whose source is a
`records__<kind>` table's `prop__<name>` (or bare-named) property renders
its declared value list when the sidecar carries an `enum_domains` entry
for `(kind, property)`; every other carried column has none. A
value-mapped carry declares the *post-map* domain — the source options
translated through the stamped `ColumnProvenance.value_map`, glosses kept,
unmapped options dropped (they render NULL) — never the source property's
raw values, which the column does not contain. A grain channel's carry
(`ColumnProvenance.channel`, the journey grain's `lifecycle`, `state` and
`run`) resolves its description and declared values from the channel the
dimensional plan stamped, never from a sidecar column.

**Kind-name-as-value columns.** Resolved straight from `TableReport.kind_values`
-- author-first: a label's entry carrying an author description (an event
source's `description`) glosses with it; otherwise the label is glossed by
its source kind's table description.

**Scenario narrative.** The emit's `scenario_description`, unless the
author's overlay carries a `scenario` slot: its text then stands in the
emit's place, an empty slot withholding it.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from fabulexa_forge.exporters.date_dimension import (
    DATE_DIMENSION_TABLE_NAME,
)
from fabulexa_forge.reader.documentation import ColumnDoc, EnumOption
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX

if TYPE_CHECKING:
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import ColumnProvenance, TableReport
    from fabulexa_forge.reader.documentation import Documentation

_PROP_COLUMN_PREFIX = "prop__"

#: history_interval's virtual next-sim_time column (dimensional/validation.py's
#: `_LEAD_SIM_TIME`) -- not a declared sidecar column, so it carries no sidecar
#: entry of its own. It is `LEAD(sim_time)` (grains.py's history-interval
#: builder): the *value* is the next row's `sim_time`, but its *meaning* on
#: the interval row is the end of the value's validity — so it resolves
#: through `sim_time`'s entry for unit/origin and carries the forge-authored
#: end-of-interval description below, never `sim_time`'s took-effect prose.
_LEAD_SIM_TIME_COLUMN = "lead_sim_time"
_HISTORY_TABLE = "history"

#: The interval-end description authored here: the contract documents only
#: the one `sim_time` axis; the [start, end) reading is a consumer
#: derivation, so its end column's prose is forge's to own.
_LEAD_SIM_TIME_DESCRIPTION = (
    "Simulation time the value stopped holding — the instant the series'"
    " next change took effect; NULL while the value is still current at the"
    " slice boundary."
)

#: The source event log's forge-pinned documentation (design doc § The
#: pinned event-log documentation) — mode-definitional, like the log's fixed
#: column set and first id; no config surface exists. Applied only to a
#: `TableReport` marked `event_log=True`.
_EVENT_LOG_TABLE_DESCRIPTION = (
    "The change log: one row per change to an audited item — a creation, an"
    " update (a record's deactivation included), or a membership's removal"
    " — in event order."
)

_EVENT_LOG_COLUMN_DESCRIPTIONS: "dict[str, str]" = {
    "id": (
        "Sequence number of this log row: dense, ascending in event order,"
        " starting at 1."
    ),
    "item_type": (
        "The type of the changed item. The values listed below name each"
        " audited item type."
    ),
    "item_id": (
        "Identifier of the changed item, scoped by item_type: one item"
        " keeps one identifier across its rows."
    ),
    "event": (
        "What happened to the item: 'create', 'update', or 'destroy'. A"
        " record's deactivation is an 'update' writing the soft-delete pair"
        " (active, deactivated_at); 'destroy' marks a membership leaving its"
        " collection."
    ),
    "occurred_at": (
        "When the change took effect. Changes are logged in order, so this"
        " never decreases as id ascends."
    ),
    "changes": (
        "JSON object of the fields this change touched, each mapped to an"
        " [old, new] value pair — old is null on a creation, new is null on"
        " a membership leave."
    ),
}

#: The generated calendar's forge-pinned documentation (design doc §
#: Documentation) — mode-definitional, like the event log's. Applied only to
#: a `TableReport` marked `calendar is not None`; `author_descriptions`
#: cannot exist there.
_DATE_DIMENSION_TABLE_DESCRIPTION = (
    "A forge-generated calendar over the declared range, one row per day,"
    " keyed by `yyyymmdd`."
)

_DATE_DIMENSION_COLUMN_DESCRIPTIONS: "dict[str, str]" = {
    "date_key": (
        "`year * 10000 + month * 100 + day` — the `yyyymmdd` smart key; the"
        " table's row identity and sort order"
    ),
    "date": "The calendar date",
    "year": "Calendar year",
    "quarter": "1–4",
    "month": "1–12",
    "day": "Day of month, 1–31",
    "day_of_week": "ISO weekday, 1 = Monday … 7 = Sunday",
    "day_of_year": "1–366",
    "iso_year": (
        "ISO-8601 week-numbering year (differs from `year` around the new year)"
    ),
    "iso_week": "ISO-8601 week number, 1–53, within `iso_year`",
    "month_name": "English month name (`January` … `December`)",
    "day_name": "English weekday name (`Monday` … `Sunday`)",
    "is_weekend": "`day_of_week >= 6`",
}
"""Pinned per column — the Value column of the design doc's calendar table;
key set equals the names in `DATE_DIMENSION_COLUMNS` (a test pins the
equality)."""

_DATE_REF_DESCRIPTION_TEMPLATE = (
    "Calendar key (`yyyymmdd`) into `dim_date`, derived from `{source}`"
)
"""A `date_ref` column's pinned description, absent an author override —
`{source}` the report's provenance `source_column` for the column, the same
for both the instant and parse shapes."""

_DATE_REF_WINDOW_BOUND_DESCRIPTION_TEMPLATE = (
    "Calendar key (`yyyymmdd`) into `dim_date`, derived from this version's"
    " `{bound}` bound"
)
"""A bound-shape `date_ref` column's pinned description, absent an author
override — `{bound}` the report's `window_bounds` entry for the column."""

#: Export-facing rewrites of the pinned structural strings whose prose
#: points at base-layer structure a shaped export does not contain — a
#: `records__<kind>` table to equality-join, the `membership__<K>__<p>`
#: table-name shape ("the table name's <K> segment"), the `record_index`
#: column most shaped exports render under another name or not at all, and
#: the sidecar ("present only when the sidecar declares it" beside a column
#: that visibly is present). The contract *permits* verbatim embedding
#: ("MAY embed the strings below verbatim", contract § Structural column
#: descriptions) — permission, not obligation; an export has left the base
#: layer's naming domain, so each rewrite keeps the string's factual core
#: and drops only the dangling pointer clause. Keyed by (pinned family,
#: source column); applied only to a contract-answered doc, never to
#: sidecar prose; units are untouched.
_EXPORT_STRUCTURAL_REWRITES: "dict[tuple[str, str], str]" = {
    ("history", "record_id"): "Id of the record whose property changed. Opaque.",
    ("records", "record_id"): (
        "Opaque identifier of the record within its branch and kind. Not"
        " ordered by creation."
    ),
    ("records", "presentation_id"): (
        "Presentation surrogate identity minted for this kind."
    ),
    ("membership", "record_id"): "Id of the record that owns the collection.",
}


def _structural_family(doc: "Documentation", source_table: str) -> str | None:
    """The pinned-block family a provenance source table answers under.

    Read from the table's sidecar entry `category`, never from its name: a
    records or membership entry answers under its category; the fixed
    `history` table under "history"; any other fixed table under none.

    Args:
        doc: The emit's documentation view.
        source_table: A `ColumnProvenance.source_table` value.

    Returns:
        "history" / "records" / "membership", or None for a source table
        outside the three pinned families.

    Raises:
        TableNotFoundError: source_table is not declared by the sidecar.
    """
    entry = doc.table_entry(source_table)
    if entry.category in ("records", "membership"):
        return entry.category
    if entry.name == _HISTORY_TABLE:
        return "history"
    return None


#: DuckDB's integer type literals -- the forms a raw-nanosecond ("ns") value
#: still counts as itself under. Any other rendered type is a
#: temporal/instant rendering that has left the "ns" claim behind.
_INTEGER_DUCKDB_TYPES = frozenset(
    {
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "BIGINT",
        "HUGEINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
        "UHUGEINT",
    }
)


def resolve_table_description(doc: "Documentation", table: "TableReport") -> str | None:
    """One table's resolved description, author-first.

    Args:
        doc: The emit's documentation view.
        table: The output table report.

    Returns:
        The report's author table description when present; else the pinned
        event-log table description when the report is marked as the event
        log; else the pinned calendar table description when the report is
        the generated `dim_date`; else the single source table's
        `tables[].description` when every carried column agrees on one
        source table; else None.
    """
    if table.author_table_description is not None:
        return table.author_table_description
    if table.event_log:
        return _EVENT_LOG_TABLE_DESCRIPTION
    if table.calendar is not None:
        return _DATE_DIMENSION_TABLE_DESCRIPTION
    sources = {entry.source_table for entry in table.provenance.values()}
    if len(sources) != 1:
        return None
    return doc.table_description(next(iter(sources)))


def _resolve_source_doc(
    doc: "Documentation", provenance: "ColumnProvenance"
) -> "ColumnDoc | None":
    """A carried column's source-resolved doc, pre-rewrite, pre-unit-stop.

    Args:
        doc: The emit's documentation view.
        provenance: The carried column's provenance entry.

    Returns:
        A grain channel's carry (`provenance.channel`) resolves to the
        channel's forge-resolved description, no unit, origin "forge";
        history_interval's virtual `lead_sim_time` resolves through
        `sim_time`'s entry for unit/origin but carries the forge-authored
        end-of-interval description — the start column's took-effect prose
        would be wrong on the end bound; every other carried column resolves
        straight through `Documentation.column_doc`. None when the source
        carries neither description nor unit.
    """
    if provenance.channel is not None:
        return ColumnDoc(
            description=provenance.channel.description, unit=None, origin="forge"
        )
    if (
        provenance.source_table == _HISTORY_TABLE
        and provenance.source_column == _LEAD_SIM_TIME_COLUMN
    ):
        sim_time_doc = doc.column_doc(_HISTORY_TABLE, "sim_time")
        return (
            None
            if sim_time_doc is None
            else replace(sim_time_doc, description=_LEAD_SIM_TIME_DESCRIPTION)
        )
    return doc.column_doc(provenance.source_table, provenance.source_column)


def _ns_unit_survives(unit: str | None, output_type: str) -> bool:
    """Whether a carried "ns" unit still describes `output_type`'s rendering.

    A rendering election that turned a raw-nanosecond integer into a
    DATE/TIMESTAMPTZ value has left the "ns" claim behind; every other
    declared unit rides its rendering unchanged.

    Args:
        unit: The source doc's resolved unit, or None.
        output_type: The column's materialized DuckDB type text.

    Returns:
        False only when `unit == "ns"` and `output_type` is not one of
        DuckDB's integer type literals; True otherwise (including unit=None).
    """
    return not (unit == "ns" and output_type.upper() not in _INTEGER_DUCKDB_TYPES)


def resolve_column_doc(
    doc: "Documentation", table: "TableReport", column_name: str, output_type: str
) -> "ColumnDoc | None":
    """One output column's resolved documentation.

    Args:
        doc: The emit's documentation view.
        table: The output table report.
        column_name: The output column name (post-rename).
        output_type: The column's materialized DuckDB type text.

    Returns:
        On a report marked as the event log, a column named in the pinned
        event-log set resolves to a description-only `ColumnDoc` with origin
        "forge" (author entries cannot exist there; nothing inherits there
        today). On the generated calendar (`table.calendar is not None`), a
        column named in the pinned calendar set resolves the same way. On a
        column whose `references` entry is `dim_date`: with an
        `author_descriptions` entry, the author's description at origin
        "author"; without one, at origin "forge", the pinned bound-shape
        prose naming `table.window_bounds[column_name]` when the column has
        a `window_bounds` entry, else the pinned `date_ref` prose naming the
        column's provenance source column — either way `unit` is None (a
        key carries no unit) and the source column's own doc is never
        inherited; the branch reads whichever of `window_bounds` /
        `provenance` is present and never both. Otherwise, with an
        `author_descriptions` entry for
        the column: the resolved doc with the author's description and
        origin "author" — on a carried column the inherited unit, on a
        computed column its `computed_docs` unit, rides along under the unit
        rules below; on any other column the doc is description-only (unit
        None). Without an entry: a computed column's `computed_docs` entry,
        under the same raw-nanosecond unit rule; else the source column's
        resolved `ColumnDoc` (history_interval's virtual `lead_sim_time` case above),
        a contract-answered description rewritten per
        `_EXPORT_STRUCTURAL_REWRITES` where the pinned string points at
        base-layer structure the export does not contain, unit dropped
        where `output_type` shows the rendering left the source's
        raw-nanosecond form behind; None for a column with neither carried
        provenance nor a `computed_docs` entry, or whose source carries
        neither description nor unit.
    """
    if table.event_log:
        pinned = _EVENT_LOG_COLUMN_DESCRIPTIONS.get(column_name)
        if pinned is not None:
            return ColumnDoc(description=pinned, unit=None, origin="forge")
    if table.calendar is not None:
        pinned_calendar = _DATE_DIMENSION_COLUMN_DESCRIPTIONS.get(column_name)
        if pinned_calendar is not None:
            return ColumnDoc(description=pinned_calendar, unit=None, origin="forge")
    if table.references.get(column_name) == DATE_DIMENSION_TABLE_NAME:
        date_ref_override = table.author_descriptions.get(column_name)
        if date_ref_override is not None:
            return ColumnDoc(description=date_ref_override, unit=None, origin="author")
        bound = table.window_bounds.get(column_name)
        if bound is not None:
            return ColumnDoc(
                description=_DATE_REF_WINDOW_BOUND_DESCRIPTION_TEMPLATE.format(
                    bound=bound
                ),
                unit=None,
                origin="forge",
            )
        source_column = table.provenance[column_name].source_column
        return ColumnDoc(
            description=_DATE_REF_DESCRIPTION_TEMPLATE.format(source=source_column),
            unit=None,
            origin="forge",
        )
    provenance = table.provenance.get(column_name)
    column_doc = (
        table.computed_docs.get(column_name)
        if provenance is None
        else _resolve_source_doc(doc, provenance)
    )
    override = table.author_descriptions.get(column_name)
    if override is not None:
        unit = (
            column_doc.unit
            if column_doc is not None
            and _ns_unit_survives(column_doc.unit, output_type)
            else None
        )
        return ColumnDoc(description=override, unit=unit, origin="author")
    if column_doc is None:
        return None
    if provenance is not None and column_doc.origin == "contract":
        family = _structural_family(doc, provenance.source_table)
        rewrite = (
            None
            if family is None
            else _EXPORT_STRUCTURAL_REWRITES.get((family, provenance.source_column))
        )
        if rewrite is not None:
            column_doc = replace(column_doc, description=rewrite)
    if not _ns_unit_survives(column_doc.unit, output_type):
        return replace(column_doc, unit=None)
    return column_doc


def resolve_column_enum_options(
    doc: "Documentation", table: "TableReport", column_name: str
) -> "tuple[EnumOption, ...]":
    """One output column's declared value list.

    Args:
        doc: The emit's documentation view.
        table: The output table report.
        column_name: The output column name (post-rename).

    Returns:
        The source property's declared options, in sidecar order (a grain
        channel's carry: the channel's declared values,
        `provenance.channel.enum_options`); empty when the column carries no
        provenance, its source table's sidecar entry is not records-category
        (the kind is the entry's `record_kind`), or the source
        `(kind, property)` declares no closed domain. A value-mapped carry
        (`provenance.value_map` set) declares the values the column actually
        renders: each source option is translated through the map, keeping
        its gloss; a source option the map omits is dropped — it renders
        NULL, outside the declared domain.
    """
    provenance = table.provenance.get(column_name)
    if provenance is None:
        return ()
    if provenance.channel is not None:
        options = provenance.channel.enum_options
    else:
        entry = doc.table_entry(provenance.source_table)
        if entry.category != "records":
            return ()
        kind = entry.record_kind
        assert kind is not None, "records table must declare record_kind"
        prop = provenance.source_column.removeprefix(_PROP_COLUMN_PREFIX)
        try:
            options = doc.enum_options(kind, prop)
        except KeyError:
            return ()
    if provenance.value_map is None:
        return options
    mapped = dict(provenance.value_map)
    return tuple(
        EnumOption(value=mapped[option.value], description=option.description)
        for option in options
        if option.value in mapped
    )


def resolve_kind_value_glosses(
    doc: "Documentation", table: "TableReport", column_name: str
) -> tuple[tuple[str, str | None], ...]:
    """One kind-name-as-value column's per-label gloss list.

    Args:
        doc: The emit's documentation view.
        table: The output table report.
        column_name: The output column name (post-rename).

    Returns:
        `(label, gloss)` pairs in the column's `kind_values` order -- the
        gloss is the entry's author description when present, else the
        label's source kind's table description, or None when that kind's
        table carries no description. Empty when the column has no
        `kind_values` entry.
    """
    entries = table.kind_values.get(column_name, ())
    return tuple(
        (
            entry.label,
            entry.author_description
            or doc.table_description(f"{RECORDS_TABLE_PREFIX}{entry.source_kind}"),
        )
        for entry in entries
    )


def resolve_scenario_description(
    doc: "Documentation", overlay: "ReadmeOverlay | None"
) -> tuple[str | None, bool]:
    """The export's scenario narrative and whether the author's overlay set it.

    Args:
        doc: The emit's documentation view.
        overlay: The parsed overlay, or None.

    Returns:
        `(text, authored)`. With no overlay `scenario` slot: the emit's
        `scenario_description` (None when it declares none) and False. With
        the slot: its body (None when empty -- withheld) and True. The
        emit's text is never returned beside an authored result.
    """
    if overlay is None or overlay.scenario is None:
        return doc.scenario_description(), False
    return overlay.scenario or None, True

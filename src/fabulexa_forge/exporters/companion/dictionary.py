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
column's documentation is its source column's resolved `ColumnDoc`; a
structural column takes its description from `STRUCTURAL_DESCRIPTIONS` and
keeps the contract's unit. Unit inheritance
stops where a rendering election left the source's raw-nanosecond ("ns")
form for something else -- a temporal/instant rendering turns a raw ns
integer into a DATE/TIMESTAMPTZ value the unit no longer describes; every
other declared unit rides its rendering (decimal, json_keys' `round`,
cast-back) unchanged, since none of those change *what* the value counts. The
sidecar's `time` mark says what those nanoseconds measure, so it goes where the
unit "ns" goes and stops where it stops. A column that carries a moment as a
whole number by election (`TableReport.counted_instants`) has the unit the
number counts, whatever its source says. A
column under a `duration` election (`ColumnProvenance.partial`) has the
elected unit in place of the source's. Neither it nor a column under a
`bool_parse` election has declared values: the source's are nanoseconds, or the
texts the column publishes as TRUE and FALSE.

**Query tables.** A table made by an author's query, and each of its columns,
has the author's description or none: nothing is taken over from the tables the
query reads.

**Kept-key columns.** A JSON column published under `json_keys.keep`
(`ColumnProvenance.kept_keys`) inherits nothing: the source column's
description, unit and declared values speak of the whole payload, so each may
name a key the export leaves out. An author entry still wins; without one the
column is described by its published keys. It has no unit and no declared
values, whoever described it.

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
from typing import TYPE_CHECKING, Literal

from fabulexa_forge.anchor import EPOCH_UNITS, is_epoch
from fabulexa_forge.config.models import DurationElection
from fabulexa_forge.exporters.date_dimension import is_calendar_key
from fabulexa_forge.reader.documentation import (
    ColumnDoc,
    EnumOption,
    structural_lookup_key,
)
from fabulexa_forge.reader.records_columns import (
    RECORDS_TABLE_PREFIX,
    structural_instant_columns,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import ColumnProvenance, TableReport
    from fabulexa_forge.reader.documentation import Documentation

_PROP_COLUMN_PREFIX = "prop__"

#: history_interval's virtual next-sim_time column (dimensional/validation.py's
#: `_LEAD_SIM_TIME`) -- not a declared sidecar column, so it carries no sidecar
#: entry of its own. It is `LEAD(sim_time)` (grains.py's history-interval
#: builder): the *value* is the next row's `sim_time`, but its *meaning* on
#: the interval row is the end of the value's validity — so it takes
#: `sim_time`'s unit and the description below, never `sim_time`'s.
_LEAD_SIM_TIME_COLUMN = "lead_sim_time"
_HISTORY_TABLE = "history"

_LEAD_SIM_TIME_DESCRIPTION = (
    "When the value stopped holding: the moment of the next change; NULL while"
    " it still holds."
)

#: The source event log's forge-pinned documentation (design doc § The
#: pinned event-log documentation) — mode-definitional, like the log's fixed
#: column set and first id; no config surface exists. Applied only to a
#: `TableReport` of the `change_log` form.
_EVENT_LOG_TABLE_DESCRIPTION = "One row per change, in the order the changes happened."

_EVENT_LOG_COLUMN_DESCRIPTIONS: "dict[str, str]" = {
    "id": "Numbers the changes from 1, in the order they happened.",
    "item_type": "What type of thing changed.",
    "item_id": (
        "Which one changed; for a link, the record it belongs to. An id is"
        " unique only within its item_type."
    ),
    "event": (
        "`create` when it began or joined, `update` when a value changed,"
        " `destroy` when it left. A record that ends is an `update` of"
        " `active` and `deactivated_at`."
    ),
    "occurred_at": (
        "When the change took effect. It never goes backwards as `id` rises."
    ),
    "changes": (
        "The fields that changed, as JSON: each name with its `[old, new]` values."
    ),
}

#: The generated calendar's forge-pinned documentation (design doc §
#: Documentation) — mode-definitional, like the event log's. Applied only to
#: a `TableReport` marked `calendar is not None`; `author_descriptions`
#: cannot exist there.
_DATE_DIMENSION_TABLE_DESCRIPTION = "A calendar, one row per day, keyed by `yyyymmdd`."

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

_DATE_REF_DESCRIPTION_TEMPLATE = "The day of `{column}`, as `yyyymmdd`."
"""A `date_ref` column's description, of an instant or a date text — `{column}`
the table's own column that delivers the same source."""

_DATE_REF_DESCRIPTION_NO_COLUMN = "A day, as `yyyymmdd`."
"""The same, in a table that delivers the source in no other column."""

_DATE_REF_BOUND_DESCRIPTIONS: "dict[Literal['valid_from', 'valid_to'], str]" = {
    "valid_from": "The day this version began, as `yyyymmdd`.",
    "valid_to": "The day this version ended, as `yyyymmdd`; NULL on the latest.",
}
"""A bound-shape `date_ref` column's description, by the bound it addresses."""

_KEPT_KEYS_DESCRIPTION_TEMPLATE = (
    "A JSON object holding {keys}. A row has only the keys recorded for it."
)
"""The description of a JSON column published by key — `{keys}` the published
keys, in the order the config lists them."""

_FORK_PATH_DESCRIPTION = "The same on every row: this dataset holds one run."

STRUCTURAL_DESCRIPTIONS: "Mapping[tuple[str, str], str]" = {
    ("records", "fork_path"): _FORK_PATH_DESCRIPTION,
    ("records", "record_id"): (
        "Identifies the record. It carries no other meaning, and its order says"
        " nothing."
    ),
    ("records", "presentation_id"): "The record's own reference code.",
    ("records", "created_sim_time"): "When the record began. It never changes.",
    ("records", "active"): (
        "True until the record ends, then false. It says whether the record is"
        " still kept, not what state it is in."
    ),
    ("records", "deactivated_at"): "When the record ended; NULL while it is active.",
    ("records", "last_mutation_sim_time"): (
        "When the record last changed: its start, a new value, or its end."
    ),
    ("records", "record_index"): (
        "Numbers the records from 0, in the order they began."
    ),
    ("records", "origin"): "What brought the record into the data.",
    ("records", "origin_number"): (
        "Numbers the records with the same origin from 0, possibly with gaps;"
        " NULL when the record has none. Where one record made others, the"
        " numbers start at 0 again for each record that did."
    ),
    ("records", "ref_kind__<name>"): (
        "The type of record the matching id belongs to; NULL when there is none."
    ),
    ("records", "ref_index__<name>"): (
        "The number of the record it points to; NULL when there is none."
    ),
    ("history", "fork_path"): _FORK_PATH_DESCRIPTION,
    ("history", "record_id"): "The record that changed.",
    ("history", "kind"): "The type of the record that changed.",
    ("history", "property"): "The name of the value that changed.",
    ("history", "sim_time"): (
        "When the value took effect. It holds until the next change."
    ),
    ("history", "value"): "The value that took effect.",
    ("membership", "fork_path"): _FORK_PATH_DESCRIPTION,
    ("membership", "record_id"): "The record the link belongs to.",
    ("membership", "joined_sim_time"): "When the link began.",
    ("membership", "left_sim_time"): (
        "When the link ended; NULL while it still holds."
    ),
    ("membership", "join_index"): (
        "The link's place in the order its owner's links began, from 0."
    ),
}
"""A structural column's description in an export, by (family, column);
`ref_kind__<name>` and `ref_index__<name>` are template keys, as in the
contract's pinned block, whose key set this equals. Units stay the
contract's."""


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
    if table.shape.form == "change_log":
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
    """A carried column's source-resolved doc, pre-unit-stop.

    Args:
        doc: The emit's documentation view.
        provenance: The carried column's provenance entry.

    Returns:
        A grain channel's carry (`provenance.channel`) resolves to the
        channel's forge-resolved description, no unit, origin "forge";
        history_interval's virtual `lead_sim_time` resolves through
        `sim_time`'s entry for unit/origin but carries its own description —
        the start column's took-effect prose would be wrong on the end
        bound; every other carried column resolves through
        `Documentation.column_doc`, a structural one described by
        `STRUCTURAL_DESCRIPTIONS`, and a history grain's `value` with the unit
        and the mark of its property where the sidecar marks that a time. None
        when the source carries neither description nor unit.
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
    column_doc = doc.column_doc(provenance.source_table, provenance.source_column)
    if column_doc is None or column_doc.origin != "contract":
        return column_doc
    family = _structural_family(doc, provenance.source_table)
    if family is None:
        return column_doc
    lookup_key, _name = structural_lookup_key(family, provenance.source_column)
    column_doc = replace(
        column_doc, description=STRUCTURAL_DESCRIPTIONS[family, lookup_key]
    )
    marked = _marked_history_property(doc, provenance)
    if marked is None:
        return column_doc
    return replace(column_doc, unit=marked.unit, time=marked.time)


def _marked_history_property(
    doc: "Documentation", provenance: "ColumnProvenance"
) -> "ColumnDoc | None":
    """The doc of the property a history grain's `value` holds, when the
    sidecar marks it a time.

    Args:
        doc: The emit's documentation view.
        provenance: The carried column's provenance entry.

    Returns:
        Its ColumnDoc; None on any other carry, for a property without a mark,
        and for one a corrupt run dropped from its records table.
    """
    if provenance.history_of is None:
        return None
    table, column = provenance.history_of
    if column not in {spec.name for spec in doc.table_entry(table).columns}:
        return None
    property_doc = doc.column_doc(table, column)
    if property_doc is None or property_doc.time is None:
        return None
    return property_doc


def _date_ref_description(table: "TableReport", column_name: str) -> str:
    """Forge's description of one calendar-key column.

    Args:
        table: The output table report.
        column_name: A column one of whose references is `dim_date`'s key.

    Returns:
        A version bound's own text; else the text naming the first column of
        the table, output order, that carries the same source column and is
        not itself a calendar key; else the text naming none.
    """
    bound = table.window_bounds.get(column_name)
    if bound is not None:
        return _DATE_REF_BOUND_DESCRIPTIONS[bound]
    source = table.provenance[column_name]
    for name, _type_text in table.columns:
        carried = table.provenance.get(name)
        if (
            carried is not None
            and carried.source_table == source.source_table
            and carried.source_column == source.source_column
            and not is_calendar_key(table.references.get(name, ()))
        ):
            return _DATE_REF_DESCRIPTION_TEMPLATE.format(column=name)
    return _DATE_REF_DESCRIPTION_NO_COLUMN


def _kept_keys_description(kept_keys: "tuple[str, ...]") -> str:
    """Forge's description of a JSON column published by key.

    Args:
        kept_keys: The published keys (`ColumnProvenance.kept_keys`).

    Returns:
        The text naming each key in backticks, in the order given.
    """
    keys = ", ".join(f"`{key}`" for key in kept_keys)
    return _KEPT_KEYS_DESCRIPTION_TEMPLATE.format(keys=keys)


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
    """One output column's resolved documentation, a counted instant's included.

    Args:
        doc: The emit's documentation view.
        table: The output table report.
        column_name: The output column name (post-rename).
        output_type: The column's materialized DuckDB type text.

    Returns:
        `_resolve_value_doc`'s answer; on a column that carries a moment as a
        whole number by election (`TableReport.counted_instants`), its
        description beside the unit the number counts and `time: instant`,
        whatever the source says: `ns` for the raw count, the epoch unit's
        name for epoch time.
    """
    column_doc = _resolve_value_doc(doc, table, column_name, output_type)
    render = table.counted_instants.get(column_name)
    if render is None:
        return column_doc
    return replace(
        column_doc or ColumnDoc(description=None, unit=None, origin="forge"),
        unit=EPOCH_UNITS.get(render, "ns"),
        time="instant",
    )


def _resolve_value_doc(
    doc: "Documentation", table: "TableReport", column_name: str, output_type: str
) -> "ColumnDoc | None":
    """One output column's documentation, before a counted instant's unit.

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
        declared column one of whose references is `dim_date`'s key: with an
        `author_descriptions` entry, the author's description at origin
        "author"; without one, at origin "forge", `_date_ref_description`
        — either way `unit` is None (a key carries no unit) and the source
        column's own doc is never inherited. On a column published by key
        (`ColumnProvenance.kept_keys`): the author's description at origin
        "author", else `_kept_keys_description` at origin "forge", either way
        with no unit. A column under a `duration` election has the elected unit
        in place of its source's in every rule below. Otherwise, with an
        `author_descriptions` entry for the column: the resolved doc with the author's
        description and origin "author" — on a carried column the inherited unit, on a
        computed column its `computed_docs` unit, rides along under the unit
        rules below; on any other column the doc is description-only (unit
        None). Without an entry: a computed column's `computed_docs` entry,
        under the same raw-nanosecond unit rule; else the source column's
        resolved `ColumnDoc` (`_resolve_source_doc`), unit and `time` dropped
        where `output_type` shows the rendering left the source's
        raw-nanosecond form behind; None for a column with neither carried
        provenance nor a `computed_docs` entry (every column of a query
        table, a link to the calendar too), or whose source carries
        neither description nor unit.
    """
    if table.shape.form == "change_log":
        pinned = _EVENT_LOG_COLUMN_DESCRIPTIONS.get(column_name)
        if pinned is not None:
            return ColumnDoc(description=pinned, unit=None, origin="forge")
    if table.calendar is not None:
        pinned_calendar = _DATE_DIMENSION_COLUMN_DESCRIPTIONS.get(column_name)
        if pinned_calendar is not None:
            return ColumnDoc(description=pinned_calendar, unit=None, origin="forge")
    if table.query is None and is_calendar_key(table.references.get(column_name, ())):
        date_ref_override = table.author_descriptions.get(column_name)
        if date_ref_override is not None:
            return ColumnDoc(description=date_ref_override, unit=None, origin="author")
        return ColumnDoc(
            description=_date_ref_description(table, column_name),
            unit=None,
            origin="forge",
        )
    provenance = table.provenance.get(column_name)
    override = table.author_descriptions.get(column_name)
    if provenance is not None and provenance.kept_keys is not None:
        if override is not None:
            return ColumnDoc(description=override, unit=None, origin="author")
        return ColumnDoc(
            description=_kept_keys_description(provenance.kept_keys),
            unit=None,
            origin="forge",
        )
    column_doc = (
        table.computed_docs.get(column_name)
        if provenance is None
        else _resolve_source_doc(doc, provenance)
    )
    if provenance is not None and isinstance(provenance.partial, DurationElection):
        column_doc = replace(
            column_doc or ColumnDoc(description=None, unit=None, origin="forge"),
            unit=provenance.partial.duration,
            time=None,
        )
    if column_doc is not None and not _ns_unit_survives(column_doc.unit, output_type):
        column_doc = replace(column_doc, unit=None, time=None)
    if override is None:
        return column_doc
    if column_doc is None:
        return ColumnDoc(description=override, unit=None, origin="author")
    return replace(column_doc, description=override, origin="author")


def is_epoch_doc(column_doc: "ColumnDoc") -> bool:
    """Whether a resolved doc is that of a column in epoch time."""
    return column_doc.time == "instant" and column_doc.unit != "ns"


def is_raw_time(
    doc: "Documentation", table: "TableReport", column_name: str, output_type: str
) -> bool:
    """Whether one output column gives a moment as a whole number.

    Read from what the column carries and the sidecar's `time` mark, never from
    its unit: a duration may count nanoseconds too.

    Args:
        doc: The emit's documentation view.
        table: The output table report.
        column_name: The output column name (post-rename).
        output_type: The column's materialized DuckDB type text.

    Returns:
        False for epoch time, which counts from 1970, and True for the raw
        count, both by election; else True for an integer column that bounds the table's
        rows, carries a structural instant (an interval's end included) or carries a
        property marked an instant as its nanoseconds; False for every
        other column, a calendar key (`yyyymmdd`) among them.
    """
    if column_name in table.counted_instants:
        return not is_epoch(table.counted_instants[column_name])
    if output_type.upper() not in _INTEGER_DUCKDB_TYPES:
        return False
    if column_name in (table.shape.start, table.shape.end):
        return True
    provenance = table.provenance.get(column_name)
    if provenance is None or is_calendar_key(table.references.get(column_name, ())):
        return False
    if (
        provenance.source_table == _HISTORY_TABLE
        and provenance.source_column == _LEAD_SIM_TIME_COLUMN
    ):
        return True
    category = doc.table_entry(provenance.source_table).category
    if provenance.source_column in structural_instant_columns(category):
        return True
    column_doc = resolve_column_doc(doc, table, column_name, output_type)
    return column_doc is not None and column_doc.time == "instant"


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
        provenance, is published by key (`provenance.kept_keys`: the declared
        options are whole payloads) or under a `duration` or `bool_parse`
        election (`provenance.partial`: they are nanoseconds, or the raw
        texts), its source table's sidecar entry is not
        records-category (the kind is the entry's `record_kind`), or the
        source `(kind, property)` declares no closed domain. A value-mapped carry
        (`provenance.value_map` set) declares the values the column actually
        renders: each source option is translated through the map, keeping
        its gloss; a source option the map omits is dropped — it renders
        NULL, outside the declared domain.
    """
    provenance = table.provenance.get(column_name)
    if (
        provenance is None
        or provenance.kept_keys is not None
        or provenance.partial is not None
    ):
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

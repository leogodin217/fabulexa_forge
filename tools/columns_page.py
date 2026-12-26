"""The page of a dataset pack that explains the columns every raw table has.

`render_columns_page` writes `COLUMNS.md`, which `build_dataset_pack.py` puts
beside `run.duckdb`. Its reader opened that file, met `record_index` or
`ref_index__customer`, and knows neither forge nor the format's contract.

Each column has two texts, and both are read from where forge keeps them: the
plain sentence an export's README gives (`STRUCTURAL_DESCRIPTIONS`) and the
contract's own definition (`Documentation.structural_columns`). This module
adds what neither says: how the raw tables fit together (`_NOTES`, the prose),
what `history` leaves out, and the meaning of the definitions' own words
(`_WORDS`).

The page is a function of which shared columns the bundle has, whether its times
say what they hold, its calendar and the name of its branch. It names no table,
type or property of the dataset, so a world published without an atlas gives
nothing away here.
"""

from __future__ import annotations

import re
from datetime import timedelta, timezone
from typing import TYPE_CHECKING

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.exporters.companion.dictionary import STRUCTURAL_DESCRIPTIONS

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.reader.documentation import StructuralColumn
    from fabulexa_forge.reader.sidecar import Sidecar

_INTRO = """\
# The columns every table has

`run.duckdb` holds the raw data of this dataset. Its tables share a set of columns,
such as `record_id` and `record_index`, and this page explains them. For the other
columns, and for what each table holds, look in `base.json`, the file beside it: find
the table by its name under `tables`, then the column under `columns`."""

_TABLES_HEADER = """\
## The tables

| Table | What a row is |
|---|---|"""

_TABLE_ROWS: Mapping[str, str] = {
    "history": (
        "| `history` | One change of one value: which record, which property,"
        " when, and the new value. |"
    ),
    "records": (
        "| `records__` and a type | One record of that type, as it was when the"
        " data ends. In a dataset with customers, `records__customer` has one row"
        " for each customer. Tables whose names start with `records__engine__`"
        " hold bookkeeping, such as queues, bookings and decisions. |"
    ),
    "membership": (
        "| `membership__`, a type and a list | One link between a record and"
        " something on a list it keeps, for as long as it lasted, such as a patient"
        " waiting in a queue. |"
    ),
}
"""The kinds of table, by family, in the order the page tells them."""

_PROPERTIES = """\
A column that starts with `prop__` holds a property of the record itself."""

_JOINS = """\
## Joining tables

`record_id` is unique in its `records__` table. On this page `<name>` stands for the
name of a property. Where a record points to another, `prop__<name>` holds the other's
`record_id` and `ref_index__<name>` holds its `record_index`; join on either. Which
table that is stands in `base.json`: the entry of `prop__<name>` has the type under
`references`. If it has none, the row itself says the type, in `ref_kind__<name>`.
Do not guess the table from the property's name: a `prop__customer` may point to
`records__account`.

The tables in this example stand for yours: orders whose `prop__customer` has
`"references": "customer"`.

```sql
SELECT o.record_id AS order_id, c.record_id AS customer_id
FROM records__order o
JOIN records__customer c ON c.record_index = o.ref_index__customer;
```"""

_TIMES = """\
## Times

Every time in the columns below is a whole number of nanoseconds since the start of
the data. A `prop__` column with `"unit": "ns"` in `base.json` is in nanoseconds too,
but may hold a length of time instead of a moment."""
"""The text for a bundle whose `base.json` has no `"time"` anywhere."""

_TIMES_MARKED = """\
## Times

Every time in the columns below is a whole number of nanoseconds since the start of
the data. A `prop__` or `elem__` column that holds a time is in nanoseconds too, and
`base.json` says which kind with `"time"`: `"instant"` is a moment, counted from the
same start; `"duration"` is a length of time."""

_TIMES_SOME_UNMARKED = """\
Where a column with `"unit": "ns"` has no `"time"`, the data does not say, and only
its description can tell."""
"""Follows `_TIMES_MARKED` where the bundle has such a column."""

_TIMES_DATED = """\
Here 0 is {start}, and the data ends at {end} ({zone}).
This turns the times of `history` into dates, and works for the other moments in the
same way:

```sql
SELECT kind, record_id, property, value,
       (TIMESTAMPTZ '{literal}' + to_microseconds(sim_time // 1000))
         AT TIME ZONE '{zone}' AS changed_at
FROM history
ORDER BY sim_time
LIMIT 10;
```"""

_TIMES_UNDATED = """\
This dataset does not say on which date it starts. It ends at {end}."""

_COLUMNS_INTRO = """\
## The columns

The last column has the exact definition, from the specification that the makers of
such datasets follow. [Words in the definitions](#words-in-the-definitions) explains
its terms."""

_FAMILY_HEADINGS: Mapping[str, str] = {
    "history": "### In `history`",
    "records": "### In every `records__` table",
    "membership": "### In every `membership__` table",
}

_COLUMN_HEADER = "| Column | What it says | Definition |\n|---|---|---|"

_NOTES: Mapping[tuple[str, str], str] = {
    ("history", "kind"): "Its table is `records__` and this type.",
    ("history", "property"): (
        "The property's column in the record's table is `prop__` and this name."
    ),
    ("history", "value"): (
        "Always text, so cast it to calculate with it. NULL is a value too: from"
        " then on the property is empty. A property that points to a record has its"
        " `record_id` here; one that can point to several types has the type and a"
        " colon before it."
    ),
    ("records", "origin"): (
        "`base.json` lists what the values stand for: under `types`, the type,"
        " then `origins`. In a `records__engine__` table it is always `engine`."
    ),
    ("records", "origin_number"): (
        "Where one record made others, the numbers start at 0 again for each"
        " record that did, so two rows can have the same origin and number."
    ),
    ("records", "ref_kind__<name>"): "The matching id is in `prop__<name>`.",
    ("records", "ref_index__<name>"): (
        "It is the `record_index` in that record's table; its `record_id` is in"
        " `prop__<name>`."
    ),
    ("membership", "record_id"): (
        "That record keeps the list; what was on it is in the columns that start"
        " with `member__` and `elem__`. A column `member__<name>__id` holds a"
        " `record_id`, and `member__<name>__kind` beside it the type of that record."
    ),
}
"""What a reader of the raw tables needs beyond the plain sentence, by (family,
column)."""

_IN_NANOSECONDS = "In nanoseconds, see [Times](#times)."

_HISTORY_GAPS = """\
## What `history` leaves out

`history` keeps what a value was after each moment at which it changed, not every
step on the way. Four things leave no row:

- **A state passed through in no time.** When a record enters a state and leaves it
  at the same moment, `history` has the state it ended up in and not the one between.
  If you know of a state and never find it in `history`, this may be why.
- **A change taken back at the same moment.** The value is what it was before.
- **The same value written again,** such as a state entered anew from itself.
- **A property that is not followed.** `history` has the properties marked
  `"history_tracked": true` in `base.json`, each from the moment its record began. Of
  the other `prop__` columns you have the last value only, in the `records__` table.

So what a followed property was at any moment is exact: it is in the last row at or
before that moment. But counting rows does not count events."""

_HISTORY_GAPS_MEMBERSHIP = """\
The lists that records keep are not in `history` at all; they are the `membership__`
tables. To see how often something waited or was taken, those are the better source,
but no exact count either: something that came and went at the same moment has no row,
and a link whose details changed has one row for each version of it."""

_WORDS_HEADER = "## Words in the definitions"

_WORDS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        "branch",
        ("branch",),
        "The data was made by a simulation. One can be continued in several versions"
        " from some moment on, and each version is a branch, with its name in"
        " `fork_path`; the name of a version of a version joins both with `@`. This"
        " dataset has one branch, `{branch}`.",
    ),
    (
        "cause",
        ("cause",),
        "What `origin_number` counts within: the rows with the same origin or, where"
        " these came from other records, those of them that came from one record.",
    ),
    (
        "collection, element",
        ("collection", "element"),
        "A list that a record keeps, and one thing on it.",
    ),
    (
        "creation-seed row",
        ("creation-seed",),
        "The first row of a property in `history`, from the moment its record began.",
    ),
    (
        "deactivated",
        ("deactivated", "deactivation"),
        "Ended. The record's row stays in its table.",
    ),
    (
        "dense, 0-based, ordinal",
        ("dense", "0-based", "ordinal"),
        "Numbered 0, 1, 2 and so on, with no number left out. *Not dense*: numbers"
        " may be left out.",
    ),
    (
        "domain",
        ("domain",),
        "What the data is about. Whether an account is open, say, is the domain's"
        " on/off state.",
    ),
    (
        "emit",
        ("emits",),
        "One published copy of a simulation's data, such as this one.",
    ),
    (
        "engine",
        ("engine",),
        "The program that ran the simulation. Its own records are in the"
        " `records__engine__` tables.",
    ),
    ("kind", ("kind",), "The type of a record: `customer` in `records__customer`."),
    (
        "lifecycle",
        ("lifecycle",),
        "Here only whether the record has ended. If its type goes through states, the"
        " state is in a column that starts with `prop__state__`.",
    ),
    (
        "listed row, declared by name",
        ("listed row", "declared by name"),
        "A record that was there by name in the simulation's own description, not"
        " made while it ran.",
    ),
    (
        "opaque",
        ("opaque",),
        "Good for comparing and for nothing else: do not read a meaning into it.",
    ),
    (
        "origin entry",
        ("origin entry",),
        "One of the ways in which records of a type come about, as `base.json` lists"
        " them under `types`, the type, `origins`.",
    ),
    (
        "positional key",
        ("positional key",),
        "A number that is the row's place in an order, so that you can look the row"
        " up by it.",
    ),
    (
        "presentation surrogate identity, minted",
        ("presentation surrogate", "minted"),
        "A code made for people to read, beside the `record_id`.",
    ),
    (
        "property write",
        ("property write", "later writes"),
        "A property getting a value.",
    ),
    (
        "references_kinds",
        ("references_kinds",),
        "The types a column can point to, in its entry in `base.json`.",
    ),
    (
        "sibling",
        ("sibling",),
        "The column of the same row with the same ending: `prop__customer` and"
        " `ref_index__customer` are siblings.",
    ),
    (
        "sidecar, table entry",
        ("sidecar", "table entry"),
        "`base.json`, and what it says about one table, under `tables`.",
    ),
    (
        "simulation time, instant",
        ("simulation time", "instant"),
        "The clock of the data, which starts at 0; see [Times](#times).",
    ),
    ("slice, slice boundary", ("slice",), "The moment the data ends: {end}."),
    (
        "text-encoded",
        ("text-encoded",),
        "Written as text, whatever the property's type is.",
    ),
)
"""The definitions' words that only the format's makers know: the entry's head,
what a definition holds when it uses the word, and the meaning. An entry stands on
the page when one of its definitions uses the word."""

_PLACEHOLDER_NAME = re.compile(r"[\w\[\].]*<\w+>(?:[\w\[\].]*\w)?")


def _code_names(text: str) -> str:
    """Put each name with a placeholder (`records__<kind>.record_id`) in
    backticks: Markdown would take the `<kind>` for a tag and drop it."""
    return _PLACEHOLDER_NAME.sub(lambda match: f"`{match.group()}`", text)


def _column_row(column: StructuralColumn) -> str:
    """One column's table row: its name, what it says, its definition."""
    key = (column.family, column.name)
    name = f"`{column.name}`"
    if not column.in_every_table:
        name += " (some tables)"
    says = [STRUCTURAL_DESCRIPTIONS[key]]
    if key in _NOTES:
        says.append(_NOTES[key])
    if column.doc.unit == "ns":
        says.append(_IN_NANOSECONDS)
    definition = _code_names(str(column.doc.description))
    return f"| {name} | {' '.join(says)} | {definition} |"


def _end_of_data(slice_at: int, anchor: EffectiveAnchor | None) -> str:
    """The moment the data ends: on its calendar, to the second, or as a count."""
    if anchor is None:
        return f"{slice_at} nanoseconds after its start"
    start = anchor.start_instant.astimezone(timezone.utc)
    end = start + timedelta(microseconds=slice_at // 1000)
    return f"{end.astimezone(anchor.timezone):%Y-%m-%d %H:%M:%S}"


def _times_intro(sidecar: Sidecar) -> str:
    """What a time is, by how many of the bundle's times say what they hold."""
    times = [
        column.time
        for table in sidecar.tables()
        for column in table.columns
        if column.name.startswith(("prop__", "elem__")) and column.unit == "ns"
    ]
    if not any(times):
        return _TIMES
    if all(times):
        return _TIMES_MARKED
    return f"{_TIMES_MARKED} {_TIMES_SOME_UNMARKED}"


def _times_section(intro: str, end: str, anchor: EffectiveAnchor | None) -> str:
    """How to read a time, with the dataset's own start when it has a calendar."""
    if anchor is None:
        return f"{intro}\n\n{_TIMES_UNDATED.format(end=end)}"
    dated = _TIMES_DATED.format(
        start=f"{anchor.start_instant:%Y-%m-%d %H:%M:%S}",
        end=end,
        zone=anchor.timezone.key,
        literal=anchor.start_instant.isoformat(sep=" "),
    )
    return f"{intro}\n\n{dated}"


def render_columns_page(sidecar: Sidecar) -> str:
    """Render the page for one bundle.

    Args:
        sidecar: The opened bundle's sidecar.

    Returns:
        The Markdown text, ending in a newline. The same sidecar gives the same
        text.
    """
    columns = sidecar.documentation().structural_columns()
    families = {column.family for column in columns}
    (branch,) = sidecar.branches()
    anchor = resolve_effective_anchor(sidecar.runtime(), None, None, None)
    end = _end_of_data(branch.slice_at, anchor)

    table_rows = [row for family, row in _TABLE_ROWS.items() if family in families]
    blocks = [
        _INTRO,
        "\n".join([_TABLES_HEADER, *table_rows]),
        _PROPERTIES,
        _JOINS,
        _times_section(_times_intro(sidecar), end, anchor),
        _COLUMNS_INTRO,
    ]
    for family, heading in _FAMILY_HEADINGS.items():
        rows = [_column_row(column) for column in columns if column.family == family]
        if rows:
            blocks += [heading, "\n".join([_COLUMN_HEADER, *rows])]
    blocks.append(_HISTORY_GAPS)
    if "membership" in families:
        blocks.append(_HISTORY_GAPS_MEMBERSHIP)

    definitions = " ".join(str(column.doc.description) for column in columns).lower()
    blocks += [
        _WORDS_HEADER,
        "\n".join(
            f"- **{head}**: {meaning.format(branch=branch.fork_path, end=end)}"
            for head, uses, meaning in _WORDS
            if any(use in definitions for use in uses)
        ),
    ]
    return "\n\n".join(blocks) + "\n"

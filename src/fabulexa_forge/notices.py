"""The mode-neutral notice channel, at the package root beside `errors` and
`anchor`: it imports nothing from any mode, so every mode and tier-1 playback
share it.

`Notice` is one informational, non-fatal fact about an export plan; `NoticeSink`
is the caller-supplied receiver every policing surface calls synchronously as a
notice is discovered; `render_notice_stderr` is the CLI's sink. A notice never
alters the exit code, and notices in general never alter output data or table
sets — see docs/architecture/notices.md § Semantics. The exceptions are
`QUERY_TABLE_LEFT_OUT`, a query table that a bundle `corrupt` marked cannot give,
and `column_absent_notice`: on a bundle `corrupt` marked, a column the config names
but the bundle lacks is reported by it and resolved by the mode (omitted, a
predicate matching no row, an omitted table), so that notice names a change
to the output the corruption forced. `BundleTableSites` is that rule at the
sites that drop a name (source and base column lists, maps and predicates),
and the result-phrasing constants are the spec's exact `<result>` texts.
`WINDOW_KEY_DUPLICATE` names a change to one drip window's delivery on a
marked bundle (a snapshot in place of an upsert), never to the drained output.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, TypeVar

if TYPE_CHECKING:
    from collections.abc import Container, Iterable, Mapping, Sequence

    from fabulexa_forge.reader.sidecar import Sidecar

__all__ = [
    "BOOL_TEXT_UNMATCHED",
    "COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE",
    "CONTRIBUTES_NO_UPDATE",
    "DURATION_NOT_WHOLE",
    "ENTRY_DROPPED",
    "HISTORY_VALUE_UNCASTABLE",
    "JSON_KEY_UNSEEN",
    "MATCHES_NO_ROW",
    "OMITTED_FROM_OUTPUT",
    "QUERY_TABLE_ENTRY_DROPPED",
    "QUERY_TABLE_KEY_DUPLICATE",
    "QUERY_TABLE_LEFT_OUT",
    "QUERY_TABLE_LINK_BROKEN",
    "REFERENCE_UNRENDERABLE",
    "STREAM_VALUE_SENT_AS_TEXT",
    "WINDOW_KEY_DUPLICATE",
    "BundleTableSites",
    "Notice",
    "NoticeSink",
    "column_absent_notice",
    "record_notice",
    "render_notice_stderr",
    "text_place",
]

COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE: Final = "column-absent-from-corrupted-bundle"
"""The notice code for a column a marked bundle lacks (Decision 25)."""

WINDOW_KEY_DUPLICATE: Final = "window-key-duplicate"
"""The notice code for a drip window of a marked bundle whose state repeats an
'upsert' table's key: the window delivers the table as a snapshot (doc
Decision 20)."""

REFERENCE_UNRENDERABLE: Final = "reference-unrenderable"
"""The notice code for an output reference column rendering NULL because no
key is knowable for an unresolved id and the column's type cannot hold the id
(doc § Mechanism 1, The `reference-unrenderable` notice)."""

HISTORY_VALUE_UNCASTABLE: Final = "history-value-uncastable"
"""The notice code for an output column rendering NULL where a reconstructed
`history` value is no value of the property's declared type, or, where a corrupt
run dropped the property's column, none the column's election takes."""

DURATION_NOT_WHOLE: Final = "duration-not-whole"
"""The notice code for an output column of a marked bundle rendering NULL where a
length of time is not a whole number of the elected unit."""

BOOL_TEXT_UNMATCHED: Final = "bool-text-unmatched"
"""The notice code for an output column of a marked bundle rendering NULL where a
text is neither of the two a `bool_parse` election names."""

QUERY_TABLE_LEFT_OUT: Final = "query-table-left-out"
"""The notice code for a query table a marked bundle's export does not have: the
columns its query reads, or a table, are gone or of a type it cannot take."""

QUERY_TABLE_ENTRY_DROPPED: Final = "query-table-entry-dropped"
"""The notice code for a `descriptions` or `references` entry of a query table that
names a column or table a marked bundle's export does not have."""

QUERY_TABLE_KEY_DUPLICATE: Final = "query-table-key-duplicate"
"""The notice code for a query table of a marked bundle whose key repeats."""

QUERY_TABLE_LINK_BROKEN: Final = "query-table-link-broken"
"""The notice code for a query table of a marked bundle with a link that has values
without a row in its target, or that DuckDB cannot compare."""

STREAM_VALUE_SENT_AS_TEXT: Final = "stream-value-sent-as-text"
"""The notice code for a stream field some of whose events carry a value as the
text it is, because the field's type cannot carry it."""

JSON_KEY_UNSEEN: Final = "json-key-unseen"
"""The notice code for a key a `json_keys` election names and no value of its
column in the emit has: usually a misspelling."""

OMITTED_FROM_OUTPUT: Final = "omitted from the output"
"""The result phrasing of an output column list's absent column."""

MATCHES_NO_ROW: Final = "the predicate matches no row"
"""The result phrasing of a row predicate's absent column."""

CONTRIBUTES_NO_UPDATE: Final = "it contributes no update"
"""The result phrasing of a change scope's absent column."""

ENTRY_DROPPED: Final = "the entry is dropped; the rest of the map applies"
"""The result phrasing of a per-column map entry's absent column."""

_V = TypeVar("_V")


@dataclass(frozen=True)
class Notice:
    """One informational, non-fatal fact about an export plan.

    Deterministic: the same emit, config, and code version produce the same
    notice sequence. A notice never alters output data or the exit code.
    """

    code: str
    """Stable machine-readable identifier (kebab-case, e.g.
    'slice-only-column-omitted'). Test assertions key on it."""

    message: str
    """Fully rendered human-readable text naming the concrete subject
    (table, column, unit) — self-contained, no interpolation left."""


NoticeSink = Callable[[Notice], None]
"""Receiver for notices, called synchronously as each notice is discovered.

The CLI passes a stderr renderer; tests pass a list-appender; a library
caller passes whatever it likes. Never None — a caller that wants silence
passes a discarding sink."""


def render_notice_stderr(notice: Notice) -> None:
    """Write one notice line to stderr: ``notice: {message}``.

    The CLI's NoticeSink for every verb that compiles an export plan.

    Args:
        notice: The notice to render.

    Returns:
        None.

    Raises:
        Nothing.
    """
    print(f"notice: {notice.message}", file=sys.stderr)


def record_notice(
    recorded: "list[Notice]", notice_sink: NoticeSink, notice: Notice
) -> None:
    """Deliver one notice to `notice_sink`, keeping it in `recorded`.

    Bound with `functools.partial`, the sink of an eager pass a caller runs
    twice: the first pass delivers and records, the repeat records only, and
    the caller asserts the repeat's notices are the first's before dropping
    them, so each notice is delivered once.

    Args:
        recorded: The notices delivered so far, appended in place.
        notice_sink: The receiver to deliver to.
        notice: The notice.
    """
    recorded.append(notice)
    notice_sink(notice)


def text_place(column_dropped: bool, shown: str) -> str:
    """Where the source of a value a table renders NULL can still be read.

    Args:
        column_dropped: A corrupt run dropped the property's records column, so
            no log or stream shows the property.
        shown: What is read there ("text", "nanoseconds").

    Returns:
        A NULL notice's closing sentence, without its full stop.
    """
    if column_dropped:
        return f"The bundle's history holds the {shown}"
    return f"The event log and a stream carry the {shown}"


def column_absent_notice(table: str, column: str, site: str, result: str) -> Notice:
    """The notice for one (bundle table, column, config site) a marked bundle lacks.

    message: "table '<table>': column '<column>' is named by <site> but is absent
    from this corrupted bundle (base.json carries forge_corruption: a corrupt run
    dropped or renamed it, or the config misspells it); <result>". The CLI's sink
    prefixes "notice: " as for every notice.

    Args:
        table: The bundle table the config site resolves against
            (records__<kind>, membership__...; history never: history sites
            are not column sites).
        column: The name the config gives, as the config spells it.
        site: The mode's label for the config site.
        result: One of the spec's result phrasings, exactly.

    Returns:
        The Notice, code COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE.
    """
    return Notice(
        code=COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
        message=(
            f"table '{table}': column '{column}' is named by {site} but is absent"
            " from this corrupted bundle (base.json carries forge_corruption: a"
            " corrupt run dropped or renamed it, or the config misspells it);"
            f" {result}"
        ),
    )


@dataclass(frozen=True)
class BundleTableSites:
    """The bundle table one unit's config sites resolve against (Decision 25).

    Each method takes the names one site gives. When every name is present,
    or the bundle is unmarked, nothing is dropped and the site's own check
    raises for an absent name exactly as before; `Sidecar.forge_corruption`
    is read only when some name is absent. On a marked bundle each absent
    name is dropped with one `column_absent_notice`, `names` order, its site
    labelled `<owner> (<field>)`.
    """

    sidecar: "Sidecar"
    """The open emit's sidecar."""
    notice_sink: NoticeSink
    """Receiver for the notices."""
    owner: str
    """The mode's label for the declaring unit (source `table '<t>'` /
    `events source #<n>`, base `base rename for table '<t>'`)."""
    table: str
    """The bundle table's name."""
    present: "Container[str]"
    """The names the table carries, in the sites' spelling."""

    def drop(self, names: "Iterable[str]", field: str, result: str) -> frozenset[str]:
        """The names of one site that this table lacks, on a marked bundle.

        Args:
            names: The names the site gives, as the config spells them.
            field: The config key, as the author wrote it.
            result: One of the spec's result phrasings, exactly.

        Returns:
            The absent names on a marked bundle; empty otherwise.

        Raises:
            SidecarStructureError: Some name is absent and the bundle's
                forge_corruption member is malformed.
        """
        absent = [name for name in names if name not in self.present]
        if not absent or not self.sidecar.forge_corruption:
            return frozenset()
        for name in absent:
            self.notice_sink(
                column_absent_notice(
                    self.table, name, f"{self.owner} ({field})", result
                )
            )
        return frozenset(absent)

    def drop_names(
        self, names: "Sequence[str] | None", field: str, result: str
    ) -> "tuple[str, ...] | None":
        """A name-list site (`columns`, `only`, `ignore`) less its dropped names.

        Args:
            names: The site's names, or None when the field is absent.
            field: The config key, as the author wrote it.
            result: One of the spec's result phrasings, exactly.

        Returns:
            `names` less the dropped ones, order kept; None when `names` is.
        """
        if names is None:
            return None
        dropped = self.drop(names, field, result)
        return tuple(name for name in names if name not in dropped)

    def drop_keys(
        self, entries: "Mapping[str, _V] | None", field: str
    ) -> "dict[str, _V] | None":
        """A per-column map site (`rename`, `descriptions`, `render`) less its
        dropped entries, with `ENTRY_DROPPED`.

        Args:
            entries: The site's map, or None when the field is absent.
            field: The config key, as the author wrote it.

        Returns:
            `entries` less the dropped keys, order kept; None when `entries`
            is.
        """
        if entries is None:
            return None
        dropped = self.drop(entries, field, ENTRY_DROPPED)
        return {key: value for key, value in entries.items() if key not in dropped}

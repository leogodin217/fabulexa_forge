"""The partial elections' shared parts. `duration` and `bool_parse` are partial:
their source type can hold a value they cannot publish, a length that is not a
whole number of the unit or a text that is neither of the two.

Per election this module holds the source gate, the predicate for a value that
cannot be published, its rendering and its wording; the rules around them are one
for both. `fabulexa_forge._sql.render_duration_expr` and `render_bool_parse_expr`
are the renderings. An unmarked bundle refuses such a value from that SQL
(`DurationNotWhole`, `BoolTextUnmatched`). On a bundle `corrupt` marked a typed
column renders it NULL: every table mode builds one `UnpublishableSite` per such
column, beside its `history-value-uncastable` sites, and reports them through
`report_unpublishable_values`. The event log and a stream show the value's own
text, so neither is a site.

`election_gate_types` is the same reference rule for `json_keys` and
`date_parse`, whose source gates each mode words itself.

Layer-direction invariant: mode-neutral; imports the reader (TYPE_CHECKING
only), derivations.reference_resolution, fabulexa_forge._sql, config, errors and
notices. Never imports exporters.dimensional.*, exporters.source.* or
exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from fabulexa_forge.config.models import SourceRenderElection
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import (
    bool_text_unmatched_sql,
    duration_inexact_sql,
    is_integer_type,
    is_varchar_type,
    render_bool_parse_expr,
    render_duration_expr,
)
from fabulexa_forge.config.models import (
    DateParseElection,
    DurationElection,
    JsonKeysElection,
    PartialElection,
)
from fabulexa_forge.derivations.reference_resolution import column_target_kinds
from fabulexa_forge.errors import BoolParseSourceIsVarchar, DurationSourceIsInteger
from fabulexa_forge.notices import (
    BOOL_TEXT_UNMATCHED,
    DURATION_NOT_WHOLE,
    Notice,
    text_place,
)


def _source_requirement(
    election: "PartialElection",
) -> "tuple[type[DurationSourceIsInteger | BoolParseSourceIsVarchar], str, str]":
    """What a partial election requires of its source.

    Args:
        election: The election.

    Returns:
        The error a source that fails it raises, what the source's values are to
        the election, and the requirement in words.
    """
    if isinstance(election, DurationElection):
        return (
            DurationSourceIsInteger,
            "a length of time",
            "duration rendering requires an integer payload column of nanoseconds",
        )
    return (
        BoolParseSourceIsVarchar,
        "a truth value",
        "bool_parse rendering requires a VARCHAR payload column of two texts",
    )


def partial_source_type(election: "PartialElection") -> str:
    """The type a partial election reads a text without a declared one as.

    Args:
        election: The election.

    Returns:
        BIGINT under `duration`, VARCHAR under `bool_parse`.
    """
    return "BIGINT" if isinstance(election, DurationElection) else "VARCHAR"


def partial_source_error(
    subject: str, election: "PartialElection", column: str, role: str
) -> DurationSourceIsInteger | BoolParseSourceIsVarchar:
    """The refusal of a source whose role in its table rules it out, whatever its
    type.

    Args:
        subject: The election's place, leading the message.
        election: The election.
        column: The source column.
        role: What the column is, after "is".

    Returns:
        The error to raise.
    """
    error_cls, meaning, requirement = _source_requirement(election)
    return error_cls(f"{subject}: '{column}' is {role}, not {meaning}; {requirement}")


def check_partial_source_type(
    subject: str, election: "PartialElection", sql_type: str | None
) -> None:
    """Enforce a partial election's source type on one elected payload column.

    Args:
        subject: The election's place, leading the message.
        election: The election.
        sql_type: The column's declared type, or None when it has none.

    Raises:
        DurationSourceIsInteger: A `duration` over no integer type.
        BoolParseSourceIsVarchar: A `bool_parse` over any type but VARCHAR.
    """
    admits = (
        is_integer_type if isinstance(election, DurationElection) else is_varchar_type
    )
    if sql_type is None or not admits(sql_type):
        error_cls, _, requirement = _source_requirement(election)
        got = sql_type if sql_type is not None else "no declared type"
        raise error_cls(f"{subject}: {requirement} (got {got})")


def check_partial_source_not_reference(
    subject: str,
    election: "PartialElection",
    sidecar: "Sidecar",
    table_name: str,
    column: str,
) -> None:
    """Refuse a partial election on a reference, fixed or any-kind: its values are
    ids, which a source table and a stream render in the target's elected key.

    Args:
        subject: The election's place, leading the message.
        election: The election.
        sidecar: The compile's sidecar.
        table_name: The records table the election reads.
        column: The elected column of it.

    Raises:
        DurationSourceIsInteger: A `duration` over a reference.
        BoolParseSourceIsVarchar: A `bool_parse` over a reference.
    """
    if column_target_kinds(sidecar, table_name, column) is not None:
        raise partial_source_error(subject, election, column, "a reference")


def election_gate_types(
    sidecar: "Sidecar",
    table_name: str,
    column: str,
    election: "SourceRenderElection",
    col_types: "Mapping[str, str]",
) -> "Mapping[str, str]":
    """The column types a total election's source-type gate reads.

    A reference is VARCHAR like the text `json_keys` and `date_parse` take, but a
    source table and a stream render its target's elected key: those two gates
    see "a reference" for its type, and refuse it as they do any other.

    Args:
        sidecar: The compile's sidecar.
        table_name: The records table the election reads.
        column: The elected column of it.
        election: The election.
        col_types: The table's columns, name -> declared DuckDB type.

    Returns:
        `col_types`, `column` retyped where it is a reference one of the two
        elects.
    """
    if (
        isinstance(election, JsonKeysElection | DateParseElection)
        and column_target_kinds(sidecar, table_name, column) is not None
    ):
        return {**col_types, column: "a reference"}
    return col_types


def on_unpublishable(sidecar: "Sidecar") -> Literal["error", "null"]:
    """What a table's value that a partial election cannot publish does on this
    bundle.

    Args:
        sidecar: The compile's sidecar.

    Returns:
        "null" on a bundle `corrupt` marked, else "error"
        (`render_partial_expr`'s `on_refused`).

    Raises:
        SidecarStructureError: The bundle's forge_corruption member is
            malformed.
    """
    return "null" if sidecar.forge_corruption else "error"


def unpublishable_sql(value_expr: str, election: "PartialElection") -> str:
    """The predicate that a value is one the election cannot publish.

    Args:
        value_expr: SQL of the source value, in its declared type.
        election: The election.

    Returns:
        A boolean SQL expression, never NULL: FALSE for NULL.
    """
    if isinstance(election, DurationElection):
        return duration_inexact_sql(value_expr, election.duration)
    return bool_text_unmatched_sql(value_expr, election.bool_parse)


def render_partial_expr(
    value_expr: str,
    election: "PartialElection",
    on_refused: Literal["error", "null"],
    table: str,
    column: str,
) -> str:
    """A value under a partial election, through the election's one authority.

    Args:
        value_expr: SQL of the source value, in its declared type (an unreadable
            history text already NULL).
        election: The election.
        on_refused: What a value the election cannot publish does: "error"
            raises from SQL, "null" yields NULL.
        table: As `render_duration_expr`.
        column: As `render_duration_expr`.

    Returns:
        A bare SQL expression: BIGINT under `duration`, BOOLEAN under
        `bool_parse`. NULL gives NULL.
    """
    if isinstance(election, DurationElection):
        return render_duration_expr(
            value_expr, election.duration, on_refused, table, column
        )
    return render_bool_parse_expr(
        value_expr, election.bool_parse, on_refused, table, column
    )


def unpublishable_reason(election: "PartialElection") -> str:
    """What a value the election cannot publish is, after "is" or "are".

    Args:
        election: The election.

    Returns:
        The words.
    """
    if isinstance(election, DurationElection):
        return f"not a whole number of {election.duration}"
    texts = election.bool_parse
    return f"neither '{texts.true}' nor '{texts.false}'"


def partial_elections(
    elections: "Iterable[tuple[str, SourceRenderElection]]",
) -> "dict[str, PartialElection]":
    """The partial elections of a resolved `render` map.

    Args:
        elections: (source column, election) pairs.

    Returns:
        Source column -> its election, in the order given.
    """
    return {
        column: election
        for column, election in elections
        if isinstance(election, PartialElection)
    }


@dataclass(frozen=True)
class UnpublishableSite:
    """One output column under a partial election, on a marked bundle.

    Attributes:
        table: The output table name (after `rename`).
        column: The output column name (after `rename`).
        source: The payload column, `<kind>.<property>`, a membership field
            `<kind>.<property>.<field>`.
        election: The election.
        column_dropped: As `UncastableSite`'s: the source is a history fact's
            `value` whose property's records column a corrupt run dropped.
        count_parts: One SELECT returning one BIGINT per part of the table
            (`QuerySpec.parts`), over the part's own FROM, joins and row
            selection: its output rows whose value the election cannot publish.
            The site's count is their sum.
    """

    table: str
    column: str
    source: str
    election: "PartialElection"
    column_dropped: bool
    count_parts: tuple[str, ...]


def report_unpublishable_values(
    emit: "Emit", sites: "Sequence[UnpublishableSite]", notice_sink: "NoticeSink"
) -> None:
    """Deliver one `duration-not-whole` or `bool-text-unmatched` notice, by the
    site's election, per site rendering at least one value NULL because the
    election cannot publish it.

    Args:
        emit: The open emit (the handle the compile's SQL binds to).
        sites: The compile's sites; none on an unmarked bundle.
        notice_sink: The caller's notice sink.

    Raises:
        RunDatabaseError: A count fails in DuckDB.
    """
    for site in sites:
        count = sum(cast(int, emit.query(part, ())[0][0]) for part in site.count_parts)
        if not count:
            continue
        is_duration = isinstance(site.election, DurationElection)
        shown = "nanoseconds" if is_duration else "text"
        notice_sink(
            Notice(
                code=DURATION_NOT_WHOLE if is_duration else BOOL_TEXT_UNMATCHED,
                message=(
                    f"table '{site.table}' column '{site.column}': {count}"
                    f" value(s) of {site.source} are"
                    f" {unpublishable_reason(site.election)}, so they render NULL."
                    f" {text_place(site.column_dropped, shown)}"
                ),
            )
        )

"""The `duration` election's shared parts: its source gate, what a value that is
not a whole number of the unit does, and the `duration-not-whole` notice.

`fabulexa_forge._sql.render_duration_expr` is the one rendering. An unmarked
bundle refuses an inexact value from that SQL (`DurationNotWhole`). On a bundle
`corrupt` marked a typed column renders it NULL: every table mode builds one
`InexactDurationSite` per such column, beside its `history-value-uncastable`
sites, and reports them through `report_inexact_durations`. The event log and a
stream show the nanoseconds' own text, so neither is a site.

Layer-direction invariant: mode-neutral; imports the reader (TYPE_CHECKING
only), fabulexa_forge._sql, config, errors and notices. Never imports
exporters.dimensional.*, exporters.source.* or exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fabulexa_forge._sql import DurationUnit
    from fabulexa_forge.config.models import SourceRenderElection
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import is_integer_type
from fabulexa_forge.config.models import DurationElection
from fabulexa_forge.errors import DurationSourceIsInteger
from fabulexa_forge.notices import DURATION_NOT_WHOLE, Notice


def check_duration_source_type(subject: str, sql_type: str | None) -> None:
    """Enforce DurationSourceIsInteger on one elected payload column's type.

    Args:
        subject: The election's place, leading the message.
        sql_type: The column's declared type, or None when it has none.

    Raises:
        DurationSourceIsInteger: `sql_type` is no integer type.
    """
    if sql_type is None or not is_integer_type(sql_type):
        got = sql_type if sql_type is not None else "no declared type"
        raise DurationSourceIsInteger(
            f"{subject}: duration rendering requires an integer payload column of"
            f" nanoseconds (got {got})"
        )


def on_inexact_duration(sidecar: "Sidecar") -> Literal["error", "null"]:
    """What a table's length that is not whole does on this bundle.

    Args:
        sidecar: The compile's sidecar.

    Returns:
        "null" on a bundle `corrupt` marked, else "error"
        (`render_duration_expr`'s `on_inexact`).

    Raises:
        SidecarStructureError: The bundle's forge_corruption member is
            malformed.
    """
    return "null" if sidecar.forge_corruption else "error"


def duration_units(
    elections: "Iterable[tuple[str, SourceRenderElection]]",
) -> "dict[str, DurationUnit]":
    """The unit of every `duration` entry of a resolved `render` map.

    Args:
        elections: (source column, election) pairs.

    Returns:
        Source column -> its unit, in the order given.
    """
    return {
        column: election.duration
        for column, election in elections
        if isinstance(election, DurationElection)
    }


@dataclass(frozen=True)
class InexactDurationSite:
    """One output column that renders a length of time on a marked bundle.

    Attributes:
        table: The output table name (after `rename`).
        column: The output column name (after `rename`).
        source: The payload column, `<kind>.<property>`, a membership field
            `<kind>.<property>.<field>`.
        unit: The elected unit.
        count_parts: One SELECT returning one BIGINT per part of the table
            (`QuerySpec.parts`), over the part's own FROM, joins and row
            selection: its output rows whose length is not whole. The site's
            count is their sum.
    """

    table: str
    column: str
    source: str
    unit: "DurationUnit"
    count_parts: tuple[str, ...]


def report_inexact_durations(
    emit: "Emit", sites: "Sequence[InexactDurationSite]", notice_sink: "NoticeSink"
) -> None:
    """Deliver one `duration-not-whole` notice per site rendering at least one
    length NULL because it is not whole.

    Args:
        emit: The open emit (the handle the compile's SQL binds to).
        sites: The compile's sites; none on an unmarked bundle.
        notice_sink: The caller's notice sink.

    Raises:
        RunDatabaseError: A count fails in DuckDB.
    """
    for site in sites:
        count = sum(cast(int, emit.query(part, ())[0][0]) for part in site.count_parts)
        if count:
            notice_sink(
                Notice(
                    code=DURATION_NOT_WHOLE,
                    message=(
                        f"table '{site.table}' column '{site.column}': {count}"
                        f" value(s) of {site.source} are not a whole number of"
                        f" {site.unit}, so they render NULL. The event log and a"
                        " stream carry the nanoseconds"
                    ),
                )
            )

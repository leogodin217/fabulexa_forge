"""Every date an export ships has a named format (docs/architecture/date-formats.md).

A column the sidecar marks `time: instant` is a moment. Each mode's plan finds
the marked columns its config ships with nothing electing how, and refuses them
together through `refuse_missing_formats`. `counted_instants` says which output
columns carry a moment as a whole number, for the README and the manifest.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, cast, get_args

from fabulexa_forge.anchor import RAW_COUNT, REBASE_STEP, TemporalRender, is_counted
from fabulexa_forge.config.models import InstantElection
from fabulexa_forge.errors import InstantFormatMissing

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fabulexa_forge.reader.sidecar import ColumnSpec

SOURCE_FORMAT: Final[TemporalRender] = "epoch_seconds"
"""The format a source proposal and refusal name for a marked date: whole
seconds are what a database's own functions read a bare epoch number as."""

RAW_NANOSECOND_INSTANT: Final = "instant-written-as-nanoseconds"
"""The notice code for an instant an unmarked emit declares and a log writes as
raw nanoseconds."""

_FORMATS: Final = ", ".join(get_args(TemporalRender))
"""Every format's name, for the refusal."""


def is_marked_instant(column: "ColumnSpec") -> bool:
    """Whether the sidecar marks a column a moment an `instant` rendering takes.

    A marked column a corrupt run retyped keeps its mark and takes no rendering.
    """
    return column.time == "instant" and column.type == "BIGINT"


def elected_instant(election: object) -> TemporalRender | None:
    """The format a `render` entry names: a bare one, or a payload `instant`'s.

    Args:
        election: Any `render`-map value, or None.

    Returns:
        The format; None for every other election, and for None.
    """
    if isinstance(election, InstantElection):
        return election.instant
    return cast(TemporalRender, election) if isinstance(election, str) else None


def counted_instants(
    renders: "Iterable[tuple[str, object]]",
) -> "dict[str, TemporalRender]":
    """The output columns that carry a moment as a whole number.

    Args:
        renders: (output column, its election or format) pairs.

    Returns:
        Output column -> its epoch format or the raw count; no entry for any
        other column.
    """
    return {
        out: render
        for out, election in renders
        if (render := elected_instant(election)) is not None and is_counted(render)
    }


def missing_format_line(
    places: "Sequence[tuple[str, str]]", remedy: str, also: str = ""
) -> str:
    """One line of the refusal: where the date ships and what to add.

    Args:
        places: The (table, output column) pairs it ships in.
        remedy: The setting to add.
        also: A further place, as a clause with its own comma.

    Returns:
        The line.
    """
    named = " and ".join(
        f"table '{table}' column '{column}'" for table, column in places
    )
    return f"{named}{also}: {remedy}"


def refuse_missing_formats(lines: "Sequence[str]", *, dated: bool) -> None:
    """Refuse a config that ships marked dates without a format, all at once.

    Args:
        lines: One line per date (`missing_format_line`, or a mode's own).
        dated: Whether an anchor resolved. Without one the refusal names
            `rebase` too, which every format but the raw count needs.

    Raises:
        InstantFormatMissing: `lines` is not empty.
    """
    if not lines:
        return
    subject = (
        "1 date has no format, and would ship as a bare count of nanoseconds"
        if len(lines) == 1
        else f"{len(lines)} dates have no format, and would ship as bare counts"
        " of nanoseconds"
    )
    undated = (
        ""
        if dated
        else f" This data names no start date, which every format but {RAW_COUNT}"
        f" needs: {REBASE_STEP} too."
    )
    raise InstantFormatMissing(
        f"{subject}. Name one of {_FORMATS} ({RAW_COUNT} is that count, from the"
        f" start of the data).{undated}\n" + "\n".join(f"  {line}" for line in lines)
    )


def suggested_format(
    elections: "Iterable[object]", default: TemporalRender
) -> TemporalRender:
    """The format the refusal's line proposes.

    Args:
        elections: The elections other places give the same property: one
            rendering per property is what an event log takes.
        default: The mode's own proposal.

    Returns:
        The first format among `elections`, else `default`.
    """
    return next(filter(None, map(elected_instant, elections)), default)


def render_step(key: str, form: TemporalRender, owner: str) -> str:
    """The entry to add to `owner`'s `render` map, which it may already have."""
    return f"add {key}: {{instant: {form}}} to the render of {owner}"

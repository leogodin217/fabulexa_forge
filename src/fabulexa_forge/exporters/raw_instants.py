"""The `instant-written-as-nanoseconds` notice, shared by the modes that send it.

A column the sidecar marks `time: instant` is a moment. Where an export carries it
with no rendering, a reader meets a date as `2881500000000000`, so the source,
dimensional and streaming plans each say so once per column and name the setting
that shows it as a time. Base sends none: it ships the raw layer on purpose
(docs/architecture/notices.md § Rationale).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from fabulexa_forge.notices import Notice

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import ColumnSpec

RAW_NANOSECOND_INSTANT: Final = "instant-written-as-nanoseconds"
"""The notice code for an instant an export writes as raw nanoseconds."""

_REBASE_STEP: Final = "add rebase: {base_date: <YYYY-MM-DD>, timezone: <zone>}"
"""What gives an export over data without a start date one to render from."""


def is_marked_instant(column: "ColumnSpec") -> bool:
    """Whether the sidecar marks a column a moment an `instant` rendering takes.

    A marked column a corrupt run retyped keeps its mark and takes no rendering.
    """
    return column.time == "instant" and column.type == "BIGINT"


def raw_instant_notice(
    place: str,
    subject: str,
    unelected: str | None,
    remedy: str | None,
    *,
    dated: bool,
    also: str = "",
) -> Notice:
    """The notice for one marked instant that ships as its nanoseconds.

    Args:
        place: Where it ships, by the names the author wrote.
        subject: The property or column that is an instant.
        unelected: The clause saying that nothing renders it; None when the
            config does and only the start date is missing.
        remedy: The setting to add, or None when `unelected` is.
        dated: Whether an anchor resolved. Without one the notice names
            `rebase` too: it is the author's to set.
        also: A further place it ships raw, as a clause with its own comma.

    Returns:
        The Notice, code RAW_NANOSECOND_INSTANT.
    """
    undated = None if dated else "this data names no start date"
    reasons = " and ".join(filter(None, (unelected, undated)))
    steps = " and ".join(filter(None, (None if dated else _REBASE_STEP, remedy)))
    return Notice(
        code=RAW_NANOSECOND_INSTANT,
        message=(
            f"{place}: {subject} is an instant and {reasons}, so it ships as raw"
            f" nanoseconds since the tape began{also}; {steps}"
        ),
    )

"""The mode-neutral notice channel.

`Notice` is one informational, non-fatal fact about an export plan; `NoticeSink`
is the caller-supplied receiver every policing surface calls synchronously as a
notice is discovered; `render_notice_stderr` is the CLI's sink. A notice never
alters the exit code, and notices in general never alter output data or table
sets — see docs/architecture/notices.md § Semantics. The one exception is
`column_absent_notice`: on a bundle `corrupt` marked, a column the config names
but the bundle lacks is reported by it and resolved by the mode (omitted, a
predicate matching no row, an omitted table), so that notice names a change
to the output the corruption forced.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

__all__ = [
    "COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE",
    "Notice",
    "NoticeSink",
    "column_absent_notice",
    "render_notice_stderr",
]

COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE: Final = "column-absent-from-corrupted-bundle"
"""The notice code for a column a marked bundle lacks (Decision 25)."""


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

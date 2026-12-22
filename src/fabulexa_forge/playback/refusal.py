"""An ask forge cannot answer becomes the seam's `PlaybackRefused`.

Every ask — tier 1's `events`, `snapshot` tables and `seek` halves, tier 2's
`window` / `state`, a stream head's `events` / `seek` — answers under
`refusing`: a reader or exporter error raised while answering (a statement
that failed, a data guard that refuses the ask whole) leaves the seam as
`PlaybackRefused`, chained from it. A caller-contract violation stays
`PlaybackError`; any other exception passes untouched. Opening a head is not
an ask: its errors pass as they are.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import wraps
from typing import TYPE_CHECKING, ParamSpec, TypeVar

from fabulexa_forge.errors import ExporterError
from fabulexa_forge.reader.errors import ReaderError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


class PlaybackRefused(ExporterError):
    """An ask forge cannot answer: a statement failed while answering it
    (DuckDB's memory limit, an unreadable `run.duckdb`), or a data guard
    refuses it whole (a key the shape declares unique is not, a calendar key
    outside the declared range). Raised from the reader's or the exporters'
    own error, chained as `__cause__`, with its message and notes. Never a
    caller's contract violation (`PlaybackError`). An `ExporterError`, so a
    forge command that plays a head reports it as any export failure."""


_P = ParamSpec("_P")
_R = TypeVar("_R")
_T = TypeVar("_T")


@contextmanager
def refusing() -> Iterator[None]:
    """Raise a reader or exporter error from the block as `PlaybackRefused`.

    Raises:
        PlaybackRefused: The block raised a `ReaderError` or `ExporterError`.
    """
    try:
        yield
    except PlaybackRefused:
        raise
    except (ReaderError, ExporterError) as exc:
        refused = PlaybackRefused(str(exc))
        for note in getattr(exc, "__notes__", ()):
            refused.add_note(note)
        raise refused from exc


def refusing_iter(answer: Iterator[_T]) -> Iterator[_T]:
    """`answer`, pulled under `refusing`; as lazy as `answer`."""
    with refusing():
        yield from answer


def refuses(ask: Callable[_P, _R]) -> Callable[_P, _R]:
    """An eager ask, run under `refusing`."""

    @wraps(ask)
    def answered(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with refusing():
            return ask(*args, **kwargs)

    return answered

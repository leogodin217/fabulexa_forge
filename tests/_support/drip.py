"""Deliver consecutive drip windows of one length over a bundle whose tape is
too short for the calendar windows `--next` takes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.duckdb_introspect import canonical_tables
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.notices import NoticeSink

DRIP_WINDOWS = 3
"""How many windows `drip_windows` delivers."""

_FINGERPRINT = "f" * 64
"""The drip fingerprint the warehouse stores; no cursor is read here."""


def drip_windows(
    bundle: Path,
    config: ExportConfig,
    warehouse: Path,
    window_ns: int,
    notice_sink: NoticeSink,
) -> list[dict[str, tuple[list[str], list[tuple[object, ...]]]]]:
    """Export `DRIP_WINDOWS` consecutive windows from instant 0 into one
    warehouse, each as `--next` delivers one.

    Only source, which requires an anchor, gets one: on a tape of a few
    nanoseconds the instants of two versions of a row render as one wallclock
    timestamp, and a `valid_from` in a key no longer tells them apart.

    Args:
        bundle: The emit or bundle directory.
        config: The export config.
        warehouse: The DuckDB file to deliver into; must not exist.
        window_ns: Each window's length.
        notice_sink: Receiver for every window's notices.

    Returns:
        The warehouse's author tables (`canonical_tables`) after each window.
    """
    delivered = []
    with open_emit(bundle) as emit:
        anchor = (
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            if config.mode == "source"
            else None
        )
        for index in range(DRIP_WINDOWS):
            export_window(
                emit,
                config,
                warehouse,
                "duckdb",
                anchor,
                Window(
                    index=index,
                    start_ns=index * window_ns,
                    end_ns=(index + 1) * window_ns,
                    label=f"w{index}",
                ),
                _FINGERPRINT,
                notice_sink,
                None,
                supplements=(),
            )
            delivered.append(canonical_tables(warehouse))
    return delivered

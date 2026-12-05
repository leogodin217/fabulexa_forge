"""Shared population check (config population address -> its kind).

A population is a kind. `check_kind_declared` is the kind-existence check
source mode's `tables` entries and `events` sources share; election
resolution keeps its own gate (`ElectionKindUnknown`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.errors import SourceTableKindUnknown

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar


def check_kind_declared(sidecar: "Sidecar", owner: str, kind: str) -> None:
    """Refuse a config population address naming no kind of the emit (a key of
    `types` or `engine_kinds`).

    Args:
        sidecar: The open emit's typed sidecar.
        owner: The declaring unit's message label, used verbatim as the
            error-message prefix — "table '<name>'" for a tables entry,
            "events source #<n>" (1-based, declaration order) for an
            events source.
        kind: The addressed kind.

    Returns:
        None.

    Raises:
        SourceTableKindUnknown: `kind` is in neither registry.
    """
    if kind not in sidecar.types() and kind not in sidecar.engine_kinds():
        raise SourceTableKindUnknown(f"{owner}: kind '{kind}' not in this emit")

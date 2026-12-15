"""The JSON properties an export publishes by key.

A property published under `json_keys.keep` is compared by its kept text: a
write to a key the export leaves out is no change of it. The event log and the
streams both take that mapping from the render map they render by, so what
they compare cannot drift from what they show.

Layer-direction invariant: mode-neutral; imports config.models. Never imports
exporters.base.*, exporters.dimensional.*, exporters.source.* or
exporters.streaming.*.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fabulexa_forge.config.models import RenderElection

from fabulexa_forge.config.models import JsonKeysElection


def kept_keys_by_property(
    elections: "Iterable[tuple[str, RenderElection]]",
) -> dict[str, tuple[str, ...]]:
    """The properties a resolved render map publishes under `keep`.

    Args:
        elections: (bare property, election) pairs of one log source or stream.

    Returns:
        Property -> its `keep`, in author order; no entry for an election
        without `keep` or of another form.
    """
    return {
        prop: tuple(election.json_keys.keep)
        for prop, election in elections
        if isinstance(election, JsonKeysElection)
        and election.json_keys.keep is not None
    }

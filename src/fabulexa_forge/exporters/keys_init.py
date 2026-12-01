"""Shared `keys:` election-menu primitives for the cross-mode `init` engines.

The key-election `init` contract (docs/architecture/key-election.md §
`init` proposals) is one natural rule shared verbatim by every mode's
proposal engine: the active election is uniformly `record_index` for every
kind — always present, one shared space per kind, so no mode-specific gate
can ever reject it. Alongside the active line, `init` offers each kind's
resolvable alternatives as comments: `record_id` always, `presentation_id`
only where the presentation-key registry claims that kind. Because the
active election never varies by kind, `propose_key_election` needs nothing
from a specific mode — one proposal, consulted only against the sidecar,
served identically to dimensional, source, and streaming's `init` engines
through `render_keys_block`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Mapping, Sequence

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.reader.sidecar import Sidecar


@dataclass(frozen=True)
class KeyElectionProposal:
    """An `init` keys proposal: the active election plus its alternatives."""

    active: "Mapping[str, KeySurface]"
    """Per kind, the active election. Uniformly record_index."""

    alternatives: "Mapping[str, Sequence[KeySurface]]"
    """Per kind, the surfaces offered as commented alternatives, in surface
    order."""


def propose_key_election(sidecar: "Sidecar") -> KeyElectionProposal:
    """The cross-mode keys proposal: uniform record_index plus per-kind
    alternatives.

    Alternatives by resolvability alone: record_id always; presentation_id
    only where the presentation-key registry claims the kind. Consults the
    strict registry accessor and shares its refusal behavior.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The proposal, one active entry and one alternatives entry per known
        kind.

    Raises:
        PresentationKeysInvalidError: The emit carries an incoherent
            presentation-key block (propagated from `sidecar.presentation_keys()`).
    """
    presentation_keys = sidecar.presentation_keys()
    claimed = (
        frozenset(presentation_keys.kinds())
        if presentation_keys is not None
        else frozenset()
    )
    active: "dict[str, KeySurface]" = {}
    alternatives: "dict[str, list[KeySurface]]" = {}
    for kind in sidecar.record_kinds():
        surfaces: "list[KeySurface]" = ["record_id"]
        if kind in claimed:
            surfaces.append("presentation_id")
        alternatives[kind] = surfaces
        active[kind] = "record_index"
    return KeyElectionProposal(active=active, alternatives=alternatives)


def _render_kind(
    kind: str, active_surface: "KeySurface", alternatives: Sequence["KeySurface"]
) -> list[str]:
    """Render one kind's alternative comments, then its active line.

    Args:
        kind: The kind name — the YAML mapping key of its active line.
        active_surface: The active election (always `record_index`).
        alternatives: The kind's offered alternatives, surface order.

    Returns:
        Comment lines (swap-not-join header, then one commented `kind:
        surface` line per alternative) followed by the uncommented active line.
    """
    lines = [
        "  # NOTE: an uncommented alternative below SWAPS the active"
        " line for this population -- delete the active line, don't just"
        " uncomment"
    ]
    lines.extend(f"  # {kind}: {surface}" for surface in alternatives)
    lines.append(f"  {kind}: {active_surface}")
    return lines


def render_keys_block(proposal: KeyElectionProposal) -> list[str]:
    """Render the keys block: active lines and commented alternatives.

    The single renderer, spliced verbatim by the dimensional, source, and
    streaming init engines. Each kind's alternatives precede its active
    line as comments, headed by one line stating an alternative replaces the
    active line rather than joining it.

    Args:
        proposal: The proposal to render.

    Returns:
        YAML lines, `keys:` first, ready to splice into a candidate config.
    """
    lines: list[str] = ["keys:"]
    for kind, surface in proposal.active.items():
        lines.extend(_render_kind(kind, surface, proposal.alternatives[kind]))
    lines.append("")
    return lines

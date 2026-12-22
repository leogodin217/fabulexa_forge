"""The playback-seam exception surface.

Two exception types. `PlaybackError`: the caller broke the seam's contract.
Never raised for a data condition — corrupted, drifted, or otherwise defective
tape data flows through untouched (permissive playback); only a business rule
over the sidecar or an ask argument can fail. Forge's refusal of an ask it
cannot answer, `PlaybackRefused`, lives in `fabulexa_forge.playback.refusal`.

Layer-direction invariant: imports nothing but stdlib. Never imports
exporters.*, config, or the reader.
"""

from __future__ import annotations


class PlaybackError(Exception):
    """A playback-seam contract violation: an unresolvable selection, an
    invalid ask argument, or a seam-level shape gate (the source-shape
    anchor requirement). Never raised for a data condition — semantic
    defects flow through (permissive playback)."""

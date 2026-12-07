"""The playback package: base-layer emit -> shaped read-only replay surface.

A downstream reader-first surface over an open emit — event streams, point-
in-time snapshots, and seeks, resolved from one caller atom selection.
Public exports grow per phase; Phase 5 exposes the atom-selection types and
the playback-seam exception. Phase 6 adds the event stream: `PlaybackEvent`,
`open_playback`, and the `Playback` head. Phase 7 adds `PlaybackSnapshot` /
`PlaybackPosition` (`Playback.snapshot` / `Playback.seek`). The internal
resolved-selection seam (`fabulexa_forge.playback.selection`) is not
re-exported here — later phases within the package import it directly.
Phase 10 adds tier-2 shaped playback: `ShapedTable`, `ShapedTableDecl`,
`open_shaped_playback`, and the `ShapedPlayback` head. The stream-playback
sprint adds tier-2 stream playback: `StreamPlayback`, `open_stream_playback`,
and the render surface: `StreamRender`, `resolve_stream_render`. The package
also re-exports what a downstream needs to reach a head from two files and a
config — `open_emit` / `Emit`, `load_export_config` / `load_stream_config`,
`load_supplements` / `ResolvedSupplement` (what `open_shaped_playback`'s
`supplements` parameter takes), `resolve_effective_anchor` /
`EffectiveAnchor`, `StreamEvent` (the element type of `StreamPlayback`'s
streams), and the notice channel's `Notice` / `NoticeSink` — so
`fabulexa_forge.playback` is one import surface; the names are the owning
modules' own, not copies.

Layer-direction invariant: tier 1 (`types`, `errors`, `selection`, `events`,
`head`, `snapshot`) imports no `exporters.*` / `config` name. Tier 2
(`shaped`, `stream`, `stream_render`) is the seam's one deliberate crossing
into `exporters.*` / `config` — it wraps the exporters' own compile/engine
surfaces rather than reimplementing their business rules; see `shaped.py`'s,
`stream.py`'s, and `stream_render.py`'s own docstrings.
"""

from __future__ import annotations

from fabulexa_forge.anchor import EffectiveAnchor, resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config, load_stream_config
from fabulexa_forge.exporters.streaming.types import StreamEvent
from fabulexa_forge.exporters.supplements import ResolvedSupplement, load_supplements
from fabulexa_forge.notices import Notice, NoticeSink
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.events import PlaybackEvent
from fabulexa_forge.playback.head import Playback, open_playback
from fabulexa_forge.playback.shaped import (
    ShapedPlayback,
    ShapedTable,
    ShapedTableDecl,
    open_shaped_playback,
)
from fabulexa_forge.playback.snapshot import PlaybackPosition, PlaybackSnapshot
from fabulexa_forge.playback.stream import StreamPlayback, open_stream_playback
from fabulexa_forge.playback.stream_render import StreamRender, resolve_stream_render
from fabulexa_forge.playback.types import (
    MembershipAtom,
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtom,
    RecordAtomSelection,
)
from fabulexa_forge.reader.emit import Emit, open_emit

__all__ = [
    "EffectiveAnchor",
    "Emit",
    "MembershipAtom",
    "MembershipAtomSelection",
    "Notice",
    "NoticeSink",
    "Playback",
    "PlaybackError",
    "PlaybackEvent",
    "PlaybackPosition",
    "PlaybackSelection",
    "PlaybackSnapshot",
    "RecordAtom",
    "RecordAtomSelection",
    "ResolvedSupplement",
    "ShapedPlayback",
    "ShapedTable",
    "ShapedTableDecl",
    "StreamEvent",
    "StreamPlayback",
    "StreamRender",
    "load_export_config",
    "load_stream_config",
    "load_supplements",
    "open_emit",
    "open_playback",
    "open_shaped_playback",
    "open_stream_playback",
    "resolve_effective_anchor",
    "resolve_stream_render",
]

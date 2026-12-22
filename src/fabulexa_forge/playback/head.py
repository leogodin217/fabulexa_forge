"""The playback head: `open_playback` and the `Playback` class.

Binds an open emit and a validated atom selection into a pull-only,
deterministic tape head. `events` (Phase 6) and `snapshot` / `seek` (Phase 7)
compose the same (emit, resolved selection, anchor, fork_path) binding.

Layer-direction invariant: imports the reader, the derivations single-branch
guard, the mode-neutral notice channel (type-only), `fabulexa_forge.playback.*`,
and stdlib. Never imports exporters.* or
config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterator

from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.events import PlaybackEvent, iter_playback_events
from fabulexa_forge.playback.refusal import refusing_iter
from fabulexa_forge.playback.selection import resolve_selection
from fabulexa_forge.playback.snapshot import PlaybackPosition, PlaybackSnapshot
from fabulexa_forge.reader.emit import pin_session_timezone

if TYPE_CHECKING:
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.playback.selection import ResolvedSelection
    from fabulexa_forge.playback.types import PlaybackSelection
    from fabulexa_forge.reader.emit import Emit


def _validate_event_bounds(
    start_sim_time: int | None,
    end_sim_time: int | None,
) -> None:
    """AskBoundsValid: reject a negative bound or an inverted range.

    Args:
        start_sim_time: The caller's inclusive lower bound, or None.
        end_sim_time: The caller's exclusive upper bound, or None.

    Raises:
        PlaybackError: Either bound is negative, or both are given with
            start_sim_time > end_sim_time.
    """
    if start_sim_time is not None and start_sim_time < 0:
        raise PlaybackError(f"start_sim_time must be >= 0, got {start_sim_time}")
    if end_sim_time is not None and end_sim_time < 0:
        raise PlaybackError(f"end_sim_time must be >= 0, got {end_sim_time}")
    if (
        start_sim_time is not None
        and end_sim_time is not None
        and start_sim_time > end_sim_time
    ):
        raise PlaybackError(
            f"start_sim_time ({start_sim_time}) must be <= end_sim_time"
            f" ({end_sim_time})"
        )


def _validate_at_sim_time(at_sim_time: int) -> None:
    """AskBoundsValid: reject a negative snapshot/seek position.

    Args:
        at_sim_time: The caller's inclusive position T.

    Raises:
        PlaybackError: at_sim_time < 0.
    """
    if at_sim_time < 0:
        raise PlaybackError(f"at_sim_time must be >= 0, got {at_sim_time}")


class Playback:
    """A tape head: pull-only, deterministic answers over one emit + selection."""

    def __init__(
        self,
        emit: "Emit",
        resolved: "ResolvedSelection",
        anchor: "EffectiveAnchor | None",
        fork_path: str,
    ) -> None:
        self._emit = emit
        self._resolved = resolved
        self._anchor = anchor
        self._fork_path = fork_path

    def events(
        self,
        start_sim_time: int | None,
        end_sim_time: int | None,
    ) -> Iterator[PlaybackEvent]:
        """Iterate in-scope events in canonical total order, lazily.

        Half-open bounds on event_sim_time: yields events with
        start_sim_time <= event_sim_time < end_sim_time. None means unbounded
        on that side. seq is entry-point-invariant: numbering continues the
        whole-stream order regardless of start_sim_time.

        Args:
            start_sim_time: Inclusive lower bound (ns), or None for tape start.
            end_sim_time: Exclusive upper bound (ns), or None for tape end.

        Returns:
            A lazy iterator; no work happens until pulled.

        Raises:
            PlaybackError: start_sim_time > end_sim_time, or a negative bound.
            PlaybackRefused: From a pull forge cannot answer.
        """
        _validate_event_bounds(start_sim_time, end_sim_time)
        return refusing_iter(
            iter_playback_events(
                self._emit,
                self._resolved,
                self._anchor,
                self._fork_path,
                start_sim_time,
                end_sim_time,
            )
        )

    def snapshot(self, at_sim_time: int) -> PlaybackSnapshot:
        """Point-in-time state at inclusive position T.

        Reflects every in-scope event with event_sim_time <= at_sim_time and
        nothing after: record state per selected kind (state-at fold, horizon
        at_sim_time + 1) and membership containment per selected membership
        table (membership-state-at fold, same horizon), each restricted to
        the selection's populations and instances.

        Args:
            at_sim_time: The inclusive position T (ns); >= 0.

        Returns:
            A lazy PlaybackSnapshot; tables materialize on first access.

        Raises:
            PlaybackError: at_sim_time < 0.
        """
        _validate_at_sim_time(at_sim_time)
        return PlaybackSnapshot(
            self._emit, self._resolved, self._anchor, self._fork_path, at_sim_time
        )

    def seek(self, at_sim_time: int) -> PlaybackPosition:
        """Position the head at T: state as of T plus the stream after T.

        Pure composition, contract-guaranteed consistent: the position's
        snapshot is snapshot(at_sim_time) and its events are
        events(at_sim_time + 1, None), so replaying the events over the
        snapshot reproduces any later snapshot (the consistency algebra).

        Args:
            at_sim_time: The inclusive position T (ns); >= 0.

        Returns:
            A PlaybackPosition; both halves are lazy.

        Raises:
            PlaybackError: at_sim_time < 0.
        """
        _validate_at_sim_time(at_sim_time)
        return PlaybackPosition(
            self._emit, self._resolved, self._anchor, self._fork_path, at_sim_time
        )


def open_playback(
    emit: "Emit",
    selection: "PlaybackSelection",
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> Playback:
    """Bind a playback head to an open emit and a validated atom selection.

    Validates every selection element against the sidecar (fail-fast, before
    any data read) and enforces the trunk-only single-branch guard. Performs
    no table reads. The caller owns emit's lifetime and resolves the anchor
    (resolve_effective_anchor or None for raw sim-time rendering). With an
    anchor the emit's session zone is pinned to the anchor's, so events and
    snapshots print a zoned value in it; with None the session keeps the zone
    it has (UTC on a freshly opened emit).

    On a bundle `corrupt` marked, a named property or field the bundle's
    table lacks is omitted with a column-absent-from-corrupted-bundle notice
    (the marked-bundle rule) instead of raising. Notices go to notice_sink
    synchronously during resolution, before this returns: atoms in selection
    order (records, then memberships), names in the order the selection
    gives them. The head keeps no reference to the sink, and no later ask
    emits a notice.

    Args:
        emit: An open emit (version-gated by open_emit).
        selection: The atom selection; validated per Validation Rules.
        anchor: The resolved effective anchor, or None to render raw sim-time
            integers everywhere and pin no zone.
        notice_sink: Receives each notice; a caller that wants silence
            passes a discarding sink (`lambda _notice: None`).

    Returns:
        A Playback head bound to (emit, selection, anchor).

    Raises:
        PlaybackError: The selection fails a validation rule (empty selection,
            duplicate atom, unknown kind / property / membership table /
            field, a duplicate property / field name, a slice_only property,
            a property named like an identity surface the kind does not
            declare, an empty record_ids / owner_record_ids set); never for
            an absent name on a marked bundle.
        SidecarStructureError: An absent name on a bundle whose
            forge_corruption member is malformed (passed through).
        ExportError: The sidecar enumerates zero or more than one branch
            (single-branch guard, passed through).
    """
    fork_path = require_single_branch(emit.sidecar)
    resolved = resolve_selection(emit.sidecar, selection, notice_sink)
    if anchor is not None:
        pin_session_timezone(emit, anchor)
    return Playback(emit, resolved, anchor, fork_path)

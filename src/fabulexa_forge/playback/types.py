"""The atom-selection surface: identity types and the caller-facing selection.

Named apart from streaming's config-level `MembershipSelection`: the playback
pair carries the `Atom` infix deliberately — one name never means two shapes.

Layer-direction invariant: imports nothing but stdlib. Never imports
exporters.*, config, or the reader.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RecordAtom:
    """One record population: a kind."""

    kind: str


@dataclass(frozen=True)
class MembershipAtom:
    """One membership population: an owner kind's collection property."""

    owner_kind: str
    property_name: str


@dataclass(frozen=True, kw_only=True)
class RecordAtomSelection:
    """Select one kind's records, with properties and instances.

    properties: bare property names riding after-images and snapshot rows, of
        temporal class tracked or constant — a slice_only property fails at
        open (the shipped export-wide predicate); the empty tuple means
        identity + lifecycle only; None means the full selectable set —
        every tracked + constant property, resolved at open (never a
        slice_only column). Projection only — never changes the event row
        set or seq. On a marked bundle a name the bundle's table lacks is
        omitted with a notice.
    record_ids: the instance axis — restrict to these record ids; None means
        no instance restriction. Must be non-empty when given. Unknown ids
        select nothing (never an error).
    identity: the identity surfaces the event `after` map and the
        `record_state` table carry; must contain 'record_id'. None means the
        full available set — the seam's established convention. Admissible:
        'record_id', 'presentation_id' ('record_index' is outside the tier-1
        domain). Projection only — never the typed PlaybackEvent fields,
        never the fold invocation, never the event row set or seq.
    """

    kind: str
    properties: tuple[str, ...] | None
    record_ids: frozenset[str] | None
    identity: tuple[str, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class MembershipAtomSelection:
    """Select one membership table, with fields and owner instances.

    property_name: the collection as the sidecar names it (the membership
        entry's `property`): an author collection, or an engine-written one
        such as `capacity__holders`. The table is found through
        Sidecar.membership_table, never by a composed name.
    fields: bare element-schema field names riding payloads and containment
        rows; empty tuple = owner identity only; None = the full
        field set (every field whose columns the table carries), resolved at
        open. Projection only — never changes the event row set or seq. On a
        marked bundle a name the table lacks is omitted with a notice.
    owner_record_ids: restrict to these owner ids; None = no restriction.
        Must be non-empty when given. Unknown ids select nothing.
    """

    owner_kind: str
    property_name: str
    fields: tuple[str, ...] | None
    owner_record_ids: frozenset[str] | None


@dataclass(frozen=True, kw_only=True)
class PlaybackSelection:
    """The head's full atom selection.

    At most one RecordAtomSelection per kind and one MembershipAtomSelection per
    (owner_kind, property_name); at least one selection overall.
    """

    records: tuple[RecordAtomSelection, ...]
    memberships: tuple[MembershipAtomSelection, ...]

"""The resolved-selection seam: validate a PlaybackSelection, resolve its sets.

`resolve_selection` is the sole entry point — every later playback surface
("selected" anything) reads through its output, `ResolvedSelection`, an
internal runtime type built once at open. Sidecar-only: no data reads, so
every rule here is a schema question, never a data question.

Layer-direction invariant: imports only the reader, the derivations shared
property helpers, fabulexa_forge.playback.*, and stdlib. Never imports
exporters.* or config.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

from fabulexa_forge.derivations.properties import has_presentation_id
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.types import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
)
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.slice_only import is_slice_only


@dataclass(frozen=True)
class ResolvedRecordSelection:
    """One RecordAtomSelection resolved against the sidecar.

    properties is the effective ordered property tuple (the projection);
    full_properties is the kind's full fold-invocation property set — always
    the full tracked + constant set, independent of what the caller selected.
    """

    kind: str
    properties: tuple[str, ...]
    full_properties: tuple[str, ...]
    record_ids: frozenset[str] | None
    has_presentation_id: bool
    identity: tuple[str, ...]
    """The published identity surfaces, in sidecar column order — the
    resolution of the selection's `identity` (None resolving to the full
    available set: 'record_id', plus 'presentation_id' when the kind mints
    one). Governs the event after-image map and the record_state table;
    never the typed PlaybackEvent fields, and never the fold invocation."""


@dataclass(frozen=True)
class ResolvedMembershipSelection:
    """One MembershipAtomSelection resolved against the sidecar.

    fields is the effective ordered field tuple (the projection);
    full_fields is the table's full element-schema field set — always the
    full set, independent of what the caller selected.
    """

    owner_kind: str
    property_name: str
    fields: tuple[str, ...]
    full_fields: tuple[str, ...]
    owner_record_ids: frozenset[str] | None


@dataclass(frozen=True)
class ResolvedSelection:
    """A PlaybackSelection resolved against one sidecar at open.

    Carries, per record selection: the effective ordered property tuple (full-set
    None resolved to tracked + constant, sidecar declaration order), the kind's
    full fold-invocation property set, instance ids, and presentation-id
    presence; per membership selection: the effective ordered field tuple, the
    table's full element-schema field set, and owner instance ids. Built by
    resolve_selection; every later "selected" means these resolved sets.
    """

    records: tuple[ResolvedRecordSelection, ...]
    memberships: tuple[ResolvedMembershipSelection, ...]


def _check_selection_non_empty(selection: PlaybackSelection) -> None:
    """SelectionNonEmpty: records + memberships name at least one selection."""
    if not selection.records and not selection.memberships:
        raise PlaybackError("playback selection is empty")


def _check_atoms_unique(selection: PlaybackSelection) -> None:
    """AtomsUnique: at most one RecordAtomSelection per kind, one
    MembershipAtomSelection per (owner_kind, property_name)."""
    seen_kinds: set[str] = set()
    for record_sel in selection.records:
        if record_sel.kind in seen_kinds:
            raise PlaybackError(f"duplicate selection for {record_sel.kind!r}")
        seen_kinds.add(record_sel.kind)

    seen_memberships: set[tuple[str, str]] = set()
    for membership_sel in selection.memberships:
        identity = (membership_sel.owner_kind, membership_sel.property_name)
        if identity in seen_memberships:
            raise PlaybackError(f"duplicate selection for {identity!r}")
        seen_memberships.add(identity)


def _check_instance_ids_non_empty(ids: frozenset[str] | None, field_name: str) -> None:
    """InstanceSetNonEmpty: record_ids / owner_record_ids is None or non-empty."""
    if ids is not None and not ids:
        raise PlaybackError(f"empty {field_name} — pass None for no restriction")


def _require_record_kind_columns(
    sidecar: "Sidecar", kind: str
) -> "tuple[ColumnSpec, ...]":
    """RecordKindResolvable: records__<kind> must be in the sidecar."""
    try:
        return sidecar.columns(f"records__{kind}")
    except TableNotFoundError as exc:
        raise PlaybackError(f"unknown kind {kind!r}") from exc


def _require_membership_table_columns(
    sidecar: "Sidecar", owner_kind: str, property_name: str
) -> "tuple[ColumnSpec, ...]":
    """MembershipResolvable: membership__<owner_kind>__<property_name> must
    be in the sidecar."""
    table_name = f"membership__{owner_kind}__{property_name}"
    try:
        return sidecar.columns(table_name)
    except TableNotFoundError as exc:
        raise PlaybackError(
            f"no membership table for {owner_kind!r}.{property_name!r}"
        ) from exc


def _full_record_properties(
    sidecar: "Sidecar", cols: "tuple[ColumnSpec, ...]", table_name: str
) -> tuple[str, ...]:
    """The kind's full fold-invocation property set, sidecar declaration order:
    every tracked + constant property."""
    return tuple(
        col.name[len("prop__") :]
        for col in cols
        if col.name.startswith("prop__")
        and sidecar.temporal_class(table_name, col.name) in ("tracked", "constant")
    )


def _validate_named_properties(
    sidecar: "Sidecar",
    kind: str,
    cols: "tuple[ColumnSpec, ...]",
    properties: tuple[str, ...],
) -> None:
    """PropertiesResolvable + PropertiesNotSliceOnly over a named tuple."""
    prop_col_names = {col.name for col in cols if col.name.startswith("prop__")}
    seen: set[str] = set()
    for name in properties:
        if name in seen:
            raise PlaybackError(f"duplicate property {name!r}")
        seen.add(name)
        col_name = f"prop__{name}"
        if col_name not in prop_col_names:
            raise PlaybackError(f"kind {kind!r} has no property {name!r}")
        if is_slice_only(sidecar, kind, col_name):
            raise PlaybackError(
                f"property {name!r} on kind {kind!r} is slice_only — "
                "its value at T is unknowable"
            )


def _resolve_record_properties(
    sidecar: "Sidecar",
    kind: str,
    cols: "tuple[ColumnSpec, ...]",
    table_name: str,
    properties: tuple[str, ...] | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve a RecordAtomSelection.properties axis.

    Returns (effective_properties, full_properties): full_properties is
    always the kind's full fold-invocation set; effective_properties is the
    caller's projection over it (None -> full set; () -> identity only; a
    named tuple -> validated and reordered to sidecar declaration order).
    """
    full = _full_record_properties(sidecar, cols, table_name)
    if properties is None:
        return full, full
    if not properties:
        return (), full
    _validate_named_properties(sidecar, kind, cols, properties)
    named = frozenset(properties)
    effective = tuple(prop for prop in full if prop in named)
    return effective, full


def _full_membership_field_names(cols: "tuple[ColumnSpec, ...]") -> tuple[str, ...]:
    """The membership table's full element-schema field set: bare field
    names, sidecar declaration order — a reference field counted once, keyed
    off its member__<f>__kind column."""
    result: list[str] = []
    seen: set[str] = set()
    for col in cols:
        name = col.name
        if name.startswith("member__") and name.endswith("__kind"):
            field = name[len("member__") : -len("__kind")]
        elif name.startswith("elem__"):
            field = name[len("elem__") :]
        else:
            continue
        if field not in seen:
            result.append(field)
            seen.add(field)
    return tuple(result)


def _validate_named_fields(
    owner_kind: str,
    property_name: str,
    cols: "tuple[ColumnSpec, ...]",
    fields: tuple[str, ...],
) -> None:
    """MembershipFieldsResolvable over a named tuple."""
    scalar_names = {
        col.name[len("elem__") :] for col in cols if col.name.startswith("elem__")
    }
    ref_names = {
        col.name[len("member__") : -len("__kind")]
        for col in cols
        if col.name.startswith("member__") and col.name.endswith("__kind")
    }
    valid_names = scalar_names | ref_names
    seen: set[str] = set()
    for name in fields:
        if name in seen:
            raise PlaybackError(f"duplicate field {name!r}")
        seen.add(name)
        if name not in valid_names:
            raise PlaybackError(
                f"membership {owner_kind!r}.{property_name!r} has no field {name!r}"
            )


def _resolve_membership_fields(
    owner_kind: str,
    property_name: str,
    cols: "tuple[ColumnSpec, ...]",
    fields: tuple[str, ...] | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve a MembershipAtomSelection.fields axis.

    Returns (effective_fields, full_fields): full_fields is always the
    table's full element-schema field set; effective_fields is the caller's
    projection over it.
    """
    full = _full_membership_field_names(cols)
    if fields is None:
        return full, full
    if not fields:
        return (), full
    _validate_named_fields(owner_kind, property_name, cols, fields)
    named = frozenset(fields)
    effective = tuple(field for field in full if field in named)
    return effective, full


#: The seam's own identity surface vocabulary, declared as string literals
#: rather than importing config.KeySurface (the layer-direction invariant) —
#: in sidecar column order: record_id then presentation_id. 'record_index' is
#: outside the tier-1 domain (tier 1 sources no election relation).
_TIER1_IDENTITY_DOMAIN: tuple[str, ...] = ("record_id", "presentation_id")


def _resolve_identity(
    kind: str, identity: tuple[str, ...] | None, kind_has_presentation_id: bool
) -> tuple[str, ...]:
    """Resolve a RecordAtomSelection.identity axis (design doc § Playback rules).

    None resolves to the full available set: record_id alone, or record_id +
    presentation_id when the kind mints one. A named tuple is checked for
    shape (non-empty, duplicate-free), domain (record_id / presentation_id
    only), spine (record_id required), and availability (presentation_id
    published only on a minting kind), then reordered to sidecar column
    order.

    Raises:
        PlaybackError: Any of the four checks fails.
    """
    if identity is None:
        return (
            _TIER1_IDENTITY_DOMAIN
            if kind_has_presentation_id
            else (_TIER1_IDENTITY_DOMAIN[0],)
        )
    if not identity or len(set(identity)) != len(identity):
        raise PlaybackError(
            f"record atom {kind!r}: identity must be non-empty and duplicate-free"
        )
    for surface in identity:
        if surface not in _TIER1_IDENTITY_DOMAIN:
            raise PlaybackError(
                f"record atom {kind!r}: {surface!r} is not a tier-1 identity surface"
            )
    if "record_id" not in identity:
        raise PlaybackError(
            f"record atom {kind!r}: identity must contain record_id — "
            "it is the event key"
        )
    if "presentation_id" in identity and not kind_has_presentation_id:
        raise PlaybackError(f"record atom {kind!r}: the kind mints no presentation_id")
    return tuple(surface for surface in _TIER1_IDENTITY_DOMAIN if surface in identity)


def _check_properties_disjoint_from_identity(
    kind: str, properties: tuple[str, ...] | None
) -> None:
    """Properties disjoint from identity: no selected property names an
    identity surface — a distinct authoring mistake from an unresolvable
    property, with a distinct remedy.

    Raises:
        PlaybackError: A named property is 'record_id' or 'presentation_id'.
    """
    if not properties:
        return
    for prop in properties:
        if prop in _TIER1_IDENTITY_DOMAIN:
            raise PlaybackError(
                f"record atom {kind!r}: {prop!r} is an identity surface — "
                "declare it in identity, not properties"
            )


def _resolve_record_atom_selection(
    sidecar: "Sidecar", selection: RecordAtomSelection
) -> ResolvedRecordSelection:
    """Apply every record-atom business rule and resolve its effective sets."""
    cols = _require_record_kind_columns(sidecar, selection.kind)
    table_name = f"records__{selection.kind}"
    _check_instance_ids_non_empty(selection.record_ids, "record_ids")
    kind_has_presentation_id = has_presentation_id(sidecar, selection.kind)
    identity = _resolve_identity(
        selection.kind, selection.identity, kind_has_presentation_id
    )
    _check_properties_disjoint_from_identity(selection.kind, selection.properties)
    properties, full_properties = _resolve_record_properties(
        sidecar, selection.kind, cols, table_name, selection.properties
    )
    return ResolvedRecordSelection(
        kind=selection.kind,
        properties=properties,
        full_properties=full_properties,
        record_ids=selection.record_ids,
        has_presentation_id=kind_has_presentation_id,
        identity=identity,
    )


def _resolve_membership_atom_selection(
    sidecar: "Sidecar", selection: MembershipAtomSelection
) -> ResolvedMembershipSelection:
    """Apply every membership-atom business rule and resolve its effective sets."""
    cols = _require_membership_table_columns(
        sidecar, selection.owner_kind, selection.property_name
    )
    _check_instance_ids_non_empty(selection.owner_record_ids, "owner_record_ids")
    fields, full_fields = _resolve_membership_fields(
        selection.owner_kind, selection.property_name, cols, selection.fields
    )
    return ResolvedMembershipSelection(
        owner_kind=selection.owner_kind,
        property_name=selection.property_name,
        fields=fields,
        full_fields=full_fields,
        owner_record_ids=selection.owner_record_ids,
    )


def resolve_selection(
    sidecar: "Sidecar",
    selection: PlaybackSelection,
) -> ResolvedSelection:
    """Validate a selection against the sidecar and resolve its effective sets.

    Applies every selection business rule (design doc § Validation Rules:
    SelectionNonEmpty, RecordKindResolvable, PropertiesResolvable,
    PropertiesNotSliceOnly, MembershipResolvable, MembershipFieldsResolvable,
    AtomsUnique,
    InstanceSetNonEmpty; plus § Playback rules: identity shape, identity
    domain, identity spine, identity available, properties disjoint from
    identity) — sidecar-only, no data reads.

    Args:
        sidecar: The open emit's sidecar.
        selection: The caller's atom selection.

    Returns:
        The resolved selection.

    Raises:
        PlaybackError: Any rule fails; messages per the doc's rule table.
    """
    _check_selection_non_empty(selection)
    _check_atoms_unique(selection)
    records = tuple(
        _resolve_record_atom_selection(sidecar, record_sel)
        for record_sel in selection.records
    )
    memberships = tuple(
        _resolve_membership_atom_selection(sidecar, membership_sel)
        for membership_sel in selection.memberships
    )
    return ResolvedSelection(records=records, memberships=memberships)

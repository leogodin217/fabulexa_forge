"""Tests for fabulexa_forge.playback.selection.resolve_selection.

One positive + one negative case per business rule (playback.md §
Validation Rules), plus the effective-set resolution behaviours the Phase 5 spec calls
out: properties=None / fields=None full-set resolution, the empty-tuple
identity-only form, named-tuple order independence, unknown record_ids
passing resolution, and the package's layer-direction invariant.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    write_emit,
)
from _support.spanning import write_spanning
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.head import open_playback
from fabulexa_forge.playback.selection import resolve_selection
from fabulexa_forge.playback.types import (
    MembershipAtom,
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
)
from fabulexa_forge.reader.emit import open_emit

from ._data_fixtures import CAPACITY_SEEDS
from ._fixtures import _DEVICE, _PATIENT, _QUEUE, _WIDGET, FORK_PATH, HOLDERS

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar


_CAPACITY_BLOCK: dict[str, object] = {
    "prop__capacity__units": 1,
    "prop__capacity__allocated": 0,
    "prop__capacity__retiring": False,
    "prop__capacity__queue": "q1",
    "ref_index__capacity__queue": 0,
}
"""A unit-capacity owner's block at creation: one unit, none allocated, waiting
on the one queue `q1` (C24: the queue is never NULL)."""

_DEVICE_KEYS: dict[str, object] = {
    "presentation_keys": {
        "device": {
            "key": partition_key(key_space("counter", prefix="DEV-", width=1, start=1))
        }
    }
}
"""`device`'s `presentation_keys` entry: the `DEV-1`-shaped counter (C25)."""


def _fixture_rows() -> dict[str, list[dict[str, object]]]:
    """One record per declared kind, created at 0, each tracked property
    seeded at creation with the value its records cell carries (C6, C8)."""
    return {
        "records__patient": [
            {
                **structural_row("p1", 0, 0, 0, "listed", None),
                **_CAPACITY_BLOCK,
                "prop__name": "Ada",
                "prop__status": "admitted",
                "prop__notes": None,
            }
        ],
        "records__widget": [
            {
                **structural_row("w1", 0, 0, 0, "listed", None),
                **_CAPACITY_BLOCK,
                "prop__label": "gear",
                "prop__count": 3,
                "prop__internal": None,
            }
        ],
        "records__device": [
            {
                **structural_row("d1", 0, 0, 0, "listed", None),
                "presentation_id": "DEV-1",
                "prop__serial": "S-1",
            }
        ],
        "records__engine__queue": [structural_row("q1", 0, 0, 0, "engine", None)],
        "history": [
            history_row("patient", "p1", "status", 0, "admitted"),
            history_row("widget", "w1", "count", 0, "3"),
            *(
                history_row(kind, record_id, prop, 0, value)
                for kind, record_id in (("patient", "p1"), ("widget", "w1"))
                for prop, value in (*CAPACITY_SEEDS, ("capacity__queue", "q1"))
            ),
        ],
    }


@pytest.fixture
def sidecar(tmp_path: Path) -> "Sidecar":
    """The selection scenario (`._fixtures`' module docstring) over a
    conformant emit: one record per declared kind, its seeds included."""
    write_emit(
        tmp_path,
        types=(_PATIENT, _WIDGET, _DEVICE),
        engine_kinds=(_QUEUE,),
        rows=_fixture_rows(),
        branches=[
            {
                "fork_path": FORK_PATH,
                "parent": None,
                "slice_at": 9999,
                "replication": "",
            }
        ],
        extra=_DEVICE_KEYS,
    )
    with open_emit(tmp_path) as emit:
        return emit.sidecar


def _record(
    kind: str = "patient",
    properties: tuple[str, ...] | None = (),
    record_ids: frozenset[str] | None = None,
    identity: tuple[str, ...] | None = None,
) -> RecordAtomSelection:
    return RecordAtomSelection(
        kind=kind,
        properties=properties,
        record_ids=record_ids,
        identity=identity,
    )


def _membership(
    owner_kind: str = "patient",
    property_name: str = HOLDERS,
    fields: tuple[str, ...] | None = (),
    owner_record_ids: frozenset[str] | None = None,
) -> MembershipAtomSelection:
    return MembershipAtomSelection(
        owner_kind=owner_kind,
        property_name=property_name,
        fields=fields,
        owner_record_ids=owner_record_ids,
    )


# ---------------------------------------------------------------------------
# SelectionNonEmpty
# ---------------------------------------------------------------------------


def test_selection_non_empty_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(records=(_record(),), memberships=()),
        discard_notice_sink,
    )


def test_selection_non_empty_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="playback selection is empty"):
        resolve_selection(
            sidecar, PlaybackSelection(records=(), memberships=()), discard_notice_sink
        )


# ---------------------------------------------------------------------------
# RecordKindResolvable
# ---------------------------------------------------------------------------


def test_record_kind_resolvable_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(records=(_record("widget"),), memberships=()),
        discard_notice_sink,
    )


def test_record_kind_resolvable_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="unknown kind 'ghost'"):
        resolve_selection(
            sidecar,
            PlaybackSelection(records=(_record("ghost"),), memberships=()),
            discard_notice_sink,
        )


# ---------------------------------------------------------------------------
# PropertiesResolvable
# ---------------------------------------------------------------------------


def test_properties_resolvable_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient", properties=("status",)),), memberships=()
        ),
        discard_notice_sink,
    )


def test_properties_resolvable_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="kind 'patient' has no property 'ghost'"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", properties=("ghost",)),), memberships=()
            ),
            discard_notice_sink,
        )


# ---------------------------------------------------------------------------
# PropertiesNotSliceOnly
# ---------------------------------------------------------------------------


def test_properties_not_slice_only_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="'notes' on kind 'patient' is slice_only"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", properties=("notes",)),), memberships=()
            ),
            discard_notice_sink,
        )


# ---------------------------------------------------------------------------
# MembershipResolvable
# ---------------------------------------------------------------------------


def test_membership_resolvable_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(records=(), memberships=(_membership(),)),
        discard_notice_sink,
    )


def test_membership_resolvable_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(
        PlaybackError, match="no membership table for 'patient'.'ghost'"
    ):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(), memberships=(_membership(property_name="ghost"),)
            ),
            discard_notice_sink,
        )


# ---------------------------------------------------------------------------
# MembershipFieldsResolvable
# ---------------------------------------------------------------------------


def test_membership_fields_resolvable_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(records=(), memberships=(_membership(fields=("role",)),)),
        discard_notice_sink,
    )


def test_membership_fields_resolvable_unknown_field(sidecar: "Sidecar") -> None:
    with pytest.raises(
        PlaybackError, match=f"'patient'.'{HOLDERS}' has no field 'ghost'"
    ):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(), memberships=(_membership(fields=("ghost",)),)
            ),
            discard_notice_sink,
        )


def test_membership_fields_resolvable_duplicate_field(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="duplicate field 'role'"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(), memberships=(_membership(fields=("role", "role")),)
            ),
            discard_notice_sink,
        )


def test_properties_unique_duplicate_property(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="duplicate property 'status'"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", properties=("status", "status")),),
                memberships=(),
            ),
            discard_notice_sink,
        )


# ---------------------------------------------------------------------------
# AtomsUnique
# ---------------------------------------------------------------------------


def test_atoms_unique_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient"), _record("widget")), memberships=()
        ),
        discard_notice_sink,
    )


def test_atoms_unique_duplicate_record_kind(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="duplicate selection for 'patient'"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient"), _record("patient")), memberships=()
            ),
            discard_notice_sink,
        )


def test_atoms_unique_duplicate_membership(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="duplicate selection for"):
        resolve_selection(
            sidecar,
            PlaybackSelection(records=(), memberships=(_membership(), _membership())),
            discard_notice_sink,
        )


# ---------------------------------------------------------------------------
# InstanceSetNonEmpty
# ---------------------------------------------------------------------------


def test_instance_set_non_empty_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient", record_ids=frozenset({"r1"})),), memberships=()
        ),
        discard_notice_sink,
    )


def test_instance_set_non_empty_negative_record_ids(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="empty record_ids"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", record_ids=frozenset()),), memberships=()
            ),
            discard_notice_sink,
        )


def test_instance_set_non_empty_negative_owner_record_ids(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="empty owner_record_ids"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(),
                memberships=(_membership(owner_record_ids=frozenset()),),
            ),
            discard_notice_sink,
        )


# ---------------------------------------------------------------------------
# Playback rules — identity shape, domain, spine, availability, properties
# disjoint
# ---------------------------------------------------------------------------


def test_identity_shape_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient", identity=("record_id",)),), memberships=()
        ),
        discard_notice_sink,
    )


def test_identity_shape_negative_empty(sidecar: "Sidecar") -> None:
    with pytest.raises(
        PlaybackError,
        match="identity must be non-empty and duplicate-free",
    ):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", identity=()),), memberships=()
            ),
            discard_notice_sink,
        )


def test_identity_shape_negative_duplicate(sidecar: "Sidecar") -> None:
    with pytest.raises(
        PlaybackError,
        match="identity must be non-empty and duplicate-free",
    ):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", identity=("record_id", "record_id")),),
                memberships=(),
            ),
            discard_notice_sink,
        )


@pytest.mark.parametrize(
    ("kind", "surface"),
    [
        ("device", "presentation_id"),
        ("patient", "record_index"),
        ("patient", "origin"),
        ("patient", "origin_number"),
    ],
)
def test_identity_domain_positive(sidecar: "Sidecar", kind: str, surface: str) -> None:
    """Every contract identity surface is in the tier-1 domain."""
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record(kind, identity=("record_id", surface)),), memberships=()
        ),
        discard_notice_sink,
    )
    assert resolved.records[0].identity == ("record_id", surface)


@pytest.mark.parametrize("surface", ["fork_path", "join_index", "ref_kind__lead"])
def test_identity_domain_negative(sidecar: "Sidecar", surface: str) -> None:
    """An identity-class column outside the record identity surfaces refuses."""
    with pytest.raises(PlaybackError) as excinfo:
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", identity=("record_id", surface)),),
                memberships=(),
            ),
            discard_notice_sink,
        )
    assert str(excinfo.value) == (
        f"record atom 'patient': {surface!r} is not a tier-1 identity surface"
    )


def test_identity_spine_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("device", identity=("presentation_id", "record_id")),),
            memberships=(),
        ),
        discard_notice_sink,
    )


def test_identity_spine_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="identity must contain record_id"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("device", identity=("presentation_id",)),),
                memberships=(),
            ),
            discard_notice_sink,
        )


def test_identity_available_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("device", identity=("record_id", "presentation_id")),),
            memberships=(),
        ),
        discard_notice_sink,
    )


def test_identity_available_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(PlaybackError, match="the kind mints no presentation_id"):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(
                    _record("patient", identity=("record_id", "presentation_id")),
                ),
                memberships=(),
            ),
            discard_notice_sink,
        )


def test_properties_disjoint_from_identity_positive(sidecar: "Sidecar") -> None:
    resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient", properties=("status",)),), memberships=()
        ),
        discard_notice_sink,
    )


def test_properties_disjoint_from_identity_negative(sidecar: "Sidecar") -> None:
    with pytest.raises(
        PlaybackError,
        match="'record_id' is an identity surface — declare it in identity",
    ):
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(_record("patient", properties=("record_id",)),), memberships=()
            ),
            discard_notice_sink,
        )


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("patient", ("record_id", "record_index", "origin", "origin_number")),
        (
            "device",
            ("record_id", "presentation_id", "record_index", "origin", "origin_number"),
        ),
    ],
)
def test_identity_none_resolves_every_available_surface_in_contract_order(
    sidecar: "Sidecar", kind: str, expected: tuple[str, ...]
) -> None:
    """None publishes record_id, presentation_id on a minting kind, then every
    declared RECORD_IDENTITY_COLUMNS member."""
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(records=(_record(kind),), memberships=()),
        discard_notice_sink,
    )
    assert resolved.records[0].identity == expected


def test_identity_named_tuple_reorders_to_contract_column_order(
    sidecar: "Sidecar",
) -> None:
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(
                _record(
                    "device",
                    identity=("origin_number", "presentation_id", "record_id"),
                ),
            ),
            memberships=(),
        ),
        discard_notice_sink,
    )
    assert resolved.records[0].identity == (
        "record_id",
        "presentation_id",
        "origin_number",
    )


# ---------------------------------------------------------------------------
# Effective-set resolution
# ---------------------------------------------------------------------------


def test_properties_none_resolves_full_selectable_set_in_declaration_order(
    sidecar: "Sidecar",
) -> None:
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient", properties=None),), memberships=()
        ),
        discard_notice_sink,
    )
    assert resolved.records[0].properties == (
        "capacity__units",
        "capacity__allocated",
        "capacity__queue",
        "name",
        "status",
    )
    assert "notes" not in resolved.records[0].properties


def _non_slice_only_properties(sidecar: "Sidecar", kind: str) -> tuple[str, ...]:
    """Every property of `kind` whose sidecar temporal class is not
    slice_only, prefix stripped, in sidecar column order."""
    return tuple(
        col.name[len("prop__") :]
        for col in sidecar.columns(f"records__{kind}")
        if col.name.startswith("prop__") and col.temporal_class != "slice_only"
    )


def _resolve_full_properties(
    emit_dir: Path, kinds: tuple[str, ...]
) -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    """Per kind: (the properties=None resolution, the sidecar's non-slice_only
    properties), over the emit at `emit_dir`."""
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(
            records=tuple(
                RecordAtomSelection(kind=kind, properties=None, record_ids=None)
                for kind in kinds
            ),
            memberships=(),
        ),
        discard_notice_sink,
    )
    return {
        record.kind: (record.properties, _non_slice_only_properties(sidecar, kind))
        for record, kind in zip(resolved.records, kinds, strict=True)
    }


def test_properties_none_keeps_engine_written_properties_on_spanning_fixture(
    tmp_path: Path,
) -> None:
    """properties=None resolves to every non-slice_only property, engine-written
    ones included: courier's capacity block and the lifecycle kinds'
    state/run, never entered__<L> or capacity__retiring (slice_only)."""
    write_spanning(tmp_path, None)
    by_kind = _resolve_full_properties(tmp_path, ("courier", "customer", "order"))
    for resolved, expected in by_kind.values():
        assert resolved == expected
    courier = by_kind["courier"][0]
    assert {"capacity__units", "capacity__allocated", "capacity__queue"} <= set(courier)
    assert "capacity__retiring" not in courier
    for kind, lifecycle in (("customer", "loyalty"), ("order", "fulfilment")):
        properties = by_kind[kind][0]
        assert {f"state__{lifecycle}", f"run__{lifecycle}"} <= set(properties)
        assert f"entered__{lifecycle}" not in properties


def test_properties_none_omits_slice_only_capacity_allocated_on_bed_world(
    tmp_path: Path,
) -> None:
    """On the bed world capacity__allocated is slice_only, so properties=None
    omits it while keeping the block's tracked columns."""
    build_recipe_emit(tmp_path)
    by_kind = _resolve_full_properties(tmp_path, ("bed",))
    resolved, expected = by_kind["bed"]
    assert resolved == expected
    assert "capacity__allocated" not in resolved
    assert {"capacity__units", "capacity__queue"} <= set(resolved)


def test_properties_empty_tuple_is_identity_only(sidecar: "Sidecar") -> None:
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(records=(_record("patient", properties=()),), memberships=()),
        discard_notice_sink,
    )
    assert resolved.records[0].properties == ()


def test_named_property_order_does_not_affect_resolved_order(
    sidecar: "Sidecar",
) -> None:
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient", properties=("status", "name")),), memberships=()
        ),
        discard_notice_sink,
    )
    assert resolved.records[0].properties == ("name", "status")


def test_fields_none_resolves_full_element_schema_field_set(sidecar: "Sidecar") -> None:
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(records=(), memberships=(_membership(fields=None),)),
        discard_notice_sink,
    )
    assert resolved.memberships[0].fields == ("role", "subject")
    assert resolved.memberships[0].full_fields == ("role", "subject")


def test_unknown_record_ids_pass_resolution(sidecar: "Sidecar") -> None:
    resolved = resolve_selection(
        sidecar,
        PlaybackSelection(
            records=(_record("patient", record_ids=frozenset({"nonexistent"})),),
            memberships=(),
        ),
        discard_notice_sink,
    )
    assert resolved.records[0].record_ids == frozenset({"nonexistent"})


# ---------------------------------------------------------------------------
# PropertiesDisjointFromIdentity refuses only an undeclared name
# ---------------------------------------------------------------------------

_BADGE = TypeDecl(
    name="badge",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__origin", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)
"""A kind with an author property named like the `origin` identity surface."""


def _drop_badge_origin_number(raw: dict[str, object]) -> dict[str, object]:
    """The sidecar with origin_number dropped from records__badge's columns."""
    for entry in cast("list[dict[str, Any]]", raw["tables"]):
        if entry["name"] == "records__badge":
            entry["columns"] = [
                c for c in entry["columns"] if c["name"] != "origin_number"
            ]
    return raw


_UNDECLARED_ORIGIN_NUMBER = Defect(
    name="undeclared_origin_number",
    sidecar=_drop_badge_origin_number,
    schema_valid=False,
)
"""records__badge's sidecar entry no longer declares origin_number."""


_UNDECLARED_ORIGIN_NUMBER_MARK = pytest.mark.nonconformant_emit(
    checks=frozenset({"C2", "C5", "C19"}),
    reason=(
        "the subject is records__badge's sidecar entry not declaring the "
        "origin_number its table carries"
    ),
)
"""The checks `_UNDECLARED_ORIGIN_NUMBER` breaks: the catalog's surplus column
(C2), the shifted column order (C5), and the origin_number C19 reads on a
table with rows (C19)."""


def _badge_sidecar(tmp_path: Path, defect: Defect | None = None) -> "Sidecar":
    """The sidecar of an emit declaring `_BADGE` alone with one record,
    `defect` applied."""
    write_emit(
        tmp_path,
        types=(_BADGE,),
        rows={
            "records__badge": [
                {
                    **structural_row("b1", 0, 0, 0, "listed", None),
                    "prop__origin": "gate",
                }
            ]
        },
        defect=defect,
    )
    with open_emit(tmp_path) as emit:
        return emit.sidecar


def test_property_named_like_identity_selects_declared_prop(tmp_path: Path) -> None:
    """A name the kind declares as prop__<name> is selected even though it is
    an identity surface name: the disjointness rule refuses only an
    undeclared one."""
    resolved = resolve_selection(
        _badge_sidecar(tmp_path),
        PlaybackSelection(
            records=(_record("badge", properties=("origin",)),), memberships=()
        ),
        discard_notice_sink,
    )
    assert resolved.records[0].properties == ("origin",)


def test_undeclared_identity_name_refuses_beside_declared_one(tmp_path: Path) -> None:
    """On the same kind, `origin_number` (no prop__origin_number) refuses with
    PropertiesDisjointFromIdentity's remedy."""
    with pytest.raises(PlaybackError) as excinfo:
        resolve_selection(
            _badge_sidecar(tmp_path),
            PlaybackSelection(
                records=(_record("badge", properties=("origin_number",)),),
                memberships=(),
            ),
            discard_notice_sink,
        )
    assert str(excinfo.value) == (
        "record atom 'badge': 'origin_number' is an identity surface — "
        "declare it in identity, not properties"
    )


@_UNDECLARED_ORIGIN_NUMBER_MARK
def test_identity_available_by_declaration_negative(tmp_path: Path) -> None:
    """A named surface records__<kind> does not declare raises the
    IdentityAvailable message naming the table (playback.md § Validation Rules)."""
    with pytest.raises(PlaybackError) as excinfo:
        resolve_selection(
            _badge_sidecar(tmp_path, _UNDECLARED_ORIGIN_NUMBER),
            PlaybackSelection(
                records=(_record("badge", identity=("record_id", "origin_number")),),
                memberships=(),
            ),
            discard_notice_sink,
        )
    assert str(excinfo.value) == (
        "record atom 'badge': records__badge declares no 'origin_number'"
    )


@_UNDECLARED_ORIGIN_NUMBER_MARK
def test_identity_none_publishes_only_declared_surfaces(tmp_path: Path) -> None:
    """None publishes the declared surfaces: no origin_number where the
    records table does not declare it."""
    resolved = resolve_selection(
        _badge_sidecar(tmp_path, _UNDECLARED_ORIGIN_NUMBER),
        PlaybackSelection(records=(_record("badge"),), memberships=()),
        discard_notice_sink,
    )
    assert resolved.records[0].identity == ("record_id", "record_index", "origin")


# ---------------------------------------------------------------------------
# The locator (claim 14): engine-named collections and engine kinds open; a
# pair resolves through Sidecar.membership_table, never a composed name
# ---------------------------------------------------------------------------

_ENGINE_NAMED_COLLECTIONS = (
    ("courier", "capacity__holders"),
    ("engine__queue", "waiters"),
    ("customer", "roles__bound"),
    ("customer", "roles__output"),
    ("depot", "booking__free_list"),
    ("depot", "booking__supply_modulations"),
    ("engine__pairing", "pairs"),
)


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean spanning fixture, written once per module."""
    path = tmp_path_factory.mktemp("spanning")
    write_spanning(path, None)
    return path


@pytest.mark.parametrize(("owner_kind", "property_name"), _ENGINE_NAMED_COLLECTIONS)
def test_engine_named_collection_opens_and_plays_its_joins(
    spanning_dir: Path, owner_kind: str, property_name: str
) -> None:
    """Each engine-named collection opens as a membership atom and plays one
    `join` per row of its table, every event on its own atom."""
    selection = PlaybackSelection(
        records=(), memberships=(_membership(owner_kind, property_name, None),)
    )
    with open_emit(spanning_dir) as emit:
        rows = emit.sidecar.membership_table(owner_kind, property_name).rows
        playback = open_playback(emit, selection, None, discard_notice_sink)
        events = list(playback.events(None, None))
    assert [event.op for event in events].count("join") == rows
    assert {event.atom for event in events} <= {
        MembershipAtom(owner_kind=owner_kind, property_name=property_name)
    }


@pytest.mark.parametrize(
    "kind", ["engine__queue", "engine__decision", "engine__pairing"]
)
def test_engine_kind_opens_as_record_atom(spanning_dir: Path, kind: str) -> None:
    """Each engine kind opens as a record atom and plays one `c` per record."""
    selection = PlaybackSelection(records=(_record(kind, None),), memberships=())
    with open_emit(spanning_dir) as emit:
        rows = emit.sidecar.table(f"records__{kind}").rows
        playback = open_playback(emit, selection, None, discard_notice_sink)
        events = list(playback.events(None, None))
    assert [event.op for event in events].count("c") == rows


def test_composed_name_of_a_real_table_does_not_resolve(spanning_dir: Path) -> None:
    """`courier__capacity` / `holders` composes
    `membership__courier__capacity__holders`, a real table, yet no membership
    entry carries that pair: the locator refuses it naming the pair."""
    selection = PlaybackSelection(
        records=(), memberships=(_membership("courier__capacity", "holders"),)
    )
    with open_emit(spanning_dir) as emit:
        composed = emit.sidecar.table("membership__courier__capacity__holders")
        with pytest.raises(PlaybackError) as excinfo:
            open_playback(emit, selection, None, discard_notice_sink)
    assert composed.category == "membership"
    assert str(excinfo.value) == (
        "no membership table for 'courier__capacity'.'holders'"
    )


@pytest.mark.parametrize(
    ("owner_kind", "property_name"), [("patient", "team"), ("widget", "tags")]
)
def test_format_13_collection_names_raise_naming_the_pair(
    sidecar: "Sidecar", owner_kind: str, property_name: str
) -> None:
    """The pre-format-15 author collections `team` / `tags` no longer exist:
    each raises naming its pair."""
    with pytest.raises(PlaybackError) as excinfo:
        resolve_selection(
            sidecar,
            PlaybackSelection(
                records=(), memberships=(_membership(owner_kind, property_name),)
            ),
            discard_notice_sink,
        )
    assert str(excinfo.value) == (
        f"no membership table for {owner_kind!r}.{property_name!r}"
    )


# ---------------------------------------------------------------------------
# Layer direction
# ---------------------------------------------------------------------------


def _imported_module_names(file_path: Path) -> set[str]:
    """Every module name a file imports, via ast — text-level, never runtime."""
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
    return names


def test_playback_package_imports_no_exporters_or_config() -> None:
    """Tier 1 (every module but `shaped.py` / `stream.py` / `stream_render.py`
    and the package `__init__`) imports no `exporters.*` / `config` name.
    `shaped.py`, `stream.py`, and `stream_render.py` (tier 2) are the seam's
    deliberate crossings — they wrap the exporters' own compile / engine
    surfaces rather than reimplementing their business rules (design doc
    § Shaped playback (tier 2); `docs/architecture/stream-playback.md`
    § Boundary). `__init__.py` is the package's public surface, not a tier:
    it assembles both tiers and re-exports the downstream entry names
    (`open_emit`, the config loaders, the anchor surface, `StreamEvent`)."""
    package_dir = (
        Path(__file__).resolve().parents[2] / "src" / "fabulexa_forge" / "playback"
    )
    not_tier1 = {"__init__.py", "shaped.py", "stream.py", "stream_render.py"}
    for py_file in package_dir.glob("*.py"):
        if py_file.name in not_tier1:
            continue
        for module_name in _imported_module_names(py_file):
            assert "exporters" not in module_name, f"{py_file}: imports {module_name}"
            assert not module_name.endswith(".config") and module_name != "config", (
                f"{py_file}: imports {module_name}"
            )


def test_stream_playback_imports_only_pure_streaming_surfaces() -> None:
    """`stream.py` imports streaming's pure surfaces only — never `driver`,
    `kafka_sink`, or `pacer` (the sink-lifecycle / format-render layers stay
    driver-owned; `docs/architecture/stream-playback.md` § Boundary)."""
    stream_file = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "fabulexa_forge"
        / "playback"
        / "stream.py"
    )
    forbidden = {
        "fabulexa_forge.exporters.streaming.driver",
        "fabulexa_forge.exporters.streaming.kafka_sink",
        "fabulexa_forge.exporters.streaming.pacer",
    }
    imported = _imported_module_names(stream_file)
    assert not imported & forbidden, f"stream.py imports {imported & forbidden}"


def test_stream_render_imports_only_pure_streaming_surfaces() -> None:
    """`stream_render.py` imports streaming's pure surfaces only — never
    `driver`, `kafka_sink`, or `pacer` (the sink-lifecycle / format-render
    layers stay driver-owned; `docs/architecture/stream-playback.md`
    § Boundary)."""
    stream_render_file = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "fabulexa_forge"
        / "playback"
        / "stream_render.py"
    )
    forbidden = {
        "fabulexa_forge.exporters.streaming.driver",
        "fabulexa_forge.exporters.streaming.kafka_sink",
        "fabulexa_forge.exporters.streaming.pacer",
    }
    imported = _imported_module_names(stream_render_file)
    assert not imported & forbidden, f"stream_render.py imports {imported & forbidden}"

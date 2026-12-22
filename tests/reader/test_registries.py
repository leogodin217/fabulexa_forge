"""Tests for the reader over the base-format registries (design doc § Version gate
and structural floor, § Registries, § Interface Contracts → Reader).

Covers the version gate's ordering before the floor, the registries' structural
floor, verbatim carriage of optional and enum-valued members, the `types()` /
`lifecycles()` / `engine_kinds()` accessors, `role_of`, `OriginEntry`, and the
new `ColumnSpec` / `TableSpec` / `BranchEntry` attributes.

Every emit is built through `_support.sidecar_builder.write_emit`; a below-floor
or mis-typed sidecar is the builder's `base.json` with one member changed, then
parsed through `Sidecar.from_raw`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from _support.capacity_origin_worlds import write_rate_per_world
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    RoleDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    decision_columns,
    prop_column,
    write_emit,
)

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.reader import open_emit
from fabulexa_forge.reader.errors import (
    RegistryValueError,
    SidecarStructureError,
    UnsupportedBaseFormatVersionError,
)
from fabulexa_forge.reader.sidecar import OriginEntry, RoleEntry, Sidecar

_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "contract" / "base-format.schema.json"
)

_DELETE = object()
"""Sentinel: `_mutated` removes the member at the path instead of setting it."""

_Path = tuple[str | int, ...]

# ---------------------------------------------------------------------------
# The registry emit
# ---------------------------------------------------------------------------

_ELEMENT = ({"name": "elem__value", "type": "VARCHAR"},)

_PATIENT_ROW: dict[str, object] = {
    "fork_path": "trunk",
    "record_id": "patient:p1",
    "created_sim_time": 0,
    "active": True,
    "deactivated_at": None,
    "last_mutation_sim_time": 0,
    "record_index": 0,
    "origin": "listed",
    "origin_number": None,
}


def _build_registry_emit(dest: Path) -> None:
    """Write the emit every registry test reads.

    Three types (a unit-capacity dimension `bay` running `upkeep`, a dimension
    `patient` with one row, a fact `visit` running `stay` with an `arrives`
    and a `made_by` origin whose ids sort against their positions) and two
    engine kinds (`engine__queue`, and a fact `engine__waiter` carrying the
    lifecycle, run and subject the contract requires of it, an any-kind reference
    and an `ids_of_kind_in` element column).
    """
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="bay",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                lifecycles=("upkeep",),
                capacity="units",
                queue={"discipline": "fifo", "on_full": "queue"},
                element_columns={
                    name: _ELEMENT
                    for name in ("roles__bound", "roles__output", "capacity__holders")
                },
            ),
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                description="A person receiving care.",
            ),
            TypeDecl(
                name="visit",
                role="fact",
                origins=(
                    OriginDecl("zz_walk_in", "arrives", name="walk_in"),
                    OriginDecl(
                        "aa_referral",
                        "made_by",
                        parent="patient",
                        link="referred_by",
                        step="stay.waiting.refer",
                        copies={"ward": "parent.ward"},
                    ),
                ),
                lifecycles=("stay",),
                element_columns={
                    name: _ELEMENT
                    for name in ("roles__bound", "roles__output", "presence__claims")
                },
            ),
        ),
        lifecycles=(
            LifecycleDecl(
                name="stay",
                initial_state="waiting",
                states=(
                    StateDecl("waiting"),
                    StateDecl("in_bay", occupies=True),
                    StateDecl(
                        "discharged",
                        terminal=True,
                        deactivates_record=True,
                        description="Left the department.",
                    ),
                ),
                roles=(
                    RoleDecl("referrer", "patient", "roles__bound"),
                    RoleDecl("wait", "engine__waiter", "roles__output"),
                ),
                description="One visit's path through the department.",
            ),
            LifecycleDecl(
                name="upkeep",
                initial_state="open",
                states=(
                    StateDecl("open"),
                    StateDecl("closed", terminal=True, deactivates_record=False),
                ),
                roles=(),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__queue",
                role="dimension",
                description="A wait line in front of a capacity row.",
                columns=(),
            ),
            EngineKindDecl(
                name="engine__waiter",
                role="fact",
                description="One wait in a queue.",
                columns=(
                    *decision_columns(("visit",)),
                    *any_kind_reference_columns(
                        "holder",
                        ("visit", "bay"),
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    prop_column(
                        "prop__subject_kind",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
                element_columns={
                    "members": (
                        {
                            "name": "elem__ids",
                            "type": "VARCHAR",
                            "ids_of_kind_in": "prop__subject_kind",
                            "references_kinds": ["bay", "visit"],
                        },
                    )
                },
            ),
        ),
        rows={"records__patient": [_PATIENT_ROW]},
    )


@pytest.fixture(scope="module")
def registry_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The registry emit, built once per module; its directory."""
    dest = tmp_path_factory.mktemp("registry_emit")
    _build_registry_emit(dest)
    return dest


def _raw(emit_dir: Path) -> dict[str, Any]:
    """A fresh parse of the emit's base.json, safe to mutate."""
    raw: dict[str, Any] = json.loads(
        (emit_dir / "base.json").read_text(encoding="utf-8")
    )
    return raw


def _mutated(emit_dir: Path, path: _Path, value: object) -> dict[str, Any]:
    """The emit's raw sidecar with the member at `path` set to `value`, or
    removed when `value` is `_DELETE`."""
    raw = _raw(emit_dir)
    parent: Any = raw
    for step in path[:-1]:
        parent = parent[step]
    if value is _DELETE:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value
    return raw


def _descend(sidecar: Sidecar, accessor: _Path) -> object:
    """Walk from a registry accessor (`accessor[0]`, a Sidecar method name)
    through mapping keys, tuple indices and attribute names."""
    current: Any = getattr(sidecar, str(accessor[0]))()
    for step in accessor[1:]:
        if isinstance(step, int) or isinstance(current, dict):
            current = current[step]
        else:
            current = getattr(current, step)
    return current


def _parse(emit_dir: Path) -> Sidecar:
    """The emit's sidecar, parsed from raw."""
    return Sidecar.from_raw(_raw(emit_dir))


# ---------------------------------------------------------------------------
# Version gate before the floor (claim 23)
# ---------------------------------------------------------------------------


def test_gate_admits_exactly_the_vendored_version(registry_emit: Path) -> None:
    """The supported version is the vendored contract's, and a sidecar at that
    version parses."""
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    vendored = schema["properties"]["base_format_version"]["const"]
    assert vendored == SUPPORTED_BASE_FORMAT_VERSION
    assert _parse(registry_emit).base_format_version == SUPPORTED_BASE_FORMAT_VERSION


@pytest.mark.parametrize("offset", [-1, 1])
def test_gate_refuses_neighbour_before_the_floor(
    registry_emit: Path, offset: int
) -> None:
    """A sidecar one version below or above the supported one, with no
    registries, raises the version error, not a structure error: the gate runs
    before the floor."""
    version = SUPPORTED_BASE_FORMAT_VERSION + offset
    raw = _raw(registry_emit)
    raw["base_format_version"] = version
    for registry in ("types", "lifecycles", "engine_kinds"):
        del raw[registry]
    with pytest.raises(UnsupportedBaseFormatVersionError, match=str(version)):
        Sidecar.from_raw(raw)


@pytest.mark.parametrize(
    "version",
    [
        str(SUPPORTED_BASE_FORMAT_VERSION),
        float(SUPPORTED_BASE_FORMAT_VERSION),
        True,
        None,
    ],
)
def test_malformed_version_is_a_structure_error(
    registry_emit: Path, version: object
) -> None:
    """A base_format_version that is not a strict int is a structure error."""
    raw = _raw(registry_emit)
    raw["base_format_version"] = version
    with pytest.raises(SidecarStructureError):
        Sidecar.from_raw(raw)


# ---------------------------------------------------------------------------
# The registries' structural floor (claim 24)
# ---------------------------------------------------------------------------

_T = ("types",)
_VISIT = ("types", "visit")
_WALK_IN = ("types", "visit", "origins", "zz_walk_in")
_CAPACITY = ("types", "bay", "capacity")
_QUEUE = ("types", "bay", "capacity", "queue")
_STAY = ("lifecycles", "stay")
_STATE = ("lifecycles", "stay", "states", 0)
_REFERRER = ("lifecycles", "stay", "roles", "referrer")
_QUEUE_KIND = ("engine_kinds", "engine__queue")

_FLOOR_CASES: list[tuple[_Path, object, tuple[str, ...]]] = [
    # A registry absent or not an object.
    (("types",), _DELETE, ("'types'",)),
    (("lifecycles",), _DELETE, ("'lifecycles'",)),
    (("engine_kinds",), _DELETE, ("'engine_kinds'",)),
    (("types",), [], ("'types'",)),
    (("lifecycles",), "stay", ("'lifecycles'",)),
    (("engine_kinds",), None, ("'engine_kinds'",)),
    # An entry not an object.
    (_VISIT, "visit", ("types", "'visit'")),
    (_STAY, [], ("lifecycles", "'stay'")),
    (_QUEUE_KIND, 3, ("engine_kinds", "'engine__queue'")),
    # A types entry's floor members.
    ((*_VISIT, "role"), _DELETE, ("types", "'visit'", "'role'")),
    ((*_VISIT, "role"), 1, ("types", "'visit'", "'role'")),
    ((*_VISIT, "lifecycles"), _DELETE, ("types", "'visit'", "'lifecycles'")),
    ((*_VISIT, "lifecycles"), "stay", ("types", "'visit'", "'lifecycles'")),
    ((*_VISIT, "lifecycles"), [1], ("types", "'visit'", "'lifecycles'")),
    ((*_VISIT, "collections"), _DELETE, ("types", "'visit'", "'collections'")),
    ((*_VISIT, "collections"), [None], ("types", "'visit'", "'collections'")),
    ((*_VISIT, "origins"), _DELETE, ("types", "'visit'", "'origins'")),
    ((*_VISIT, "origins"), [], ("types", "'visit'", "'origins'")),
    (_WALK_IN, 1, ("types", "'visit'", "'zz_walk_in'")),
    ((*_VISIT, "capacity"), _DELETE, ("types", "'visit'", "'capacity'")),
    ((*_VISIT, "capacity"), "units", ("types", "'visit'", "'capacity'")),
    # An origin entry's floor members.
    ((*_WALK_IN, "form"), _DELETE, ("types", "'visit'", "'zz_walk_in'", "'form'")),
    ((*_WALK_IN, "form"), 1, ("types", "'visit'", "'zz_walk_in'", "'form'")),
    ((*_WALK_IN, "position"), _DELETE, ("'visit'", "'zz_walk_in'", "'position'")),
    ((*_WALK_IN, "position"), "0", ("'visit'", "'zz_walk_in'", "'position'")),
    ((*_WALK_IN, "position"), True, ("'visit'", "'zz_walk_in'", "'position'")),
    # A capacity object's floor members.
    ((*_CAPACITY, "form"), _DELETE, ("types", "'bay'", "capacity", "'form'")),
    ((*_CAPACITY, "form"), 1, ("types", "'bay'", "capacity", "'form'")),
    (_QUEUE, [], ("types", "'bay'", "capacity", "'queue'")),
    ((*_QUEUE, "discipline"), _DELETE, ("types", "'bay'", "queue", "'discipline'")),
    ((*_QUEUE, "discipline"), 1, ("types", "'bay'", "queue", "'discipline'")),
    ((*_QUEUE, "on_full"), _DELETE, ("types", "'bay'", "queue", "'on_full'")),
    ((*_QUEUE, "on_full"), 1, ("types", "'bay'", "queue", "'on_full'")),
    # A lifecycles entry's floor members.
    ((*_STAY, "subject"), _DELETE, ("lifecycles", "'stay'", "'subject'")),
    ((*_STAY, "subject"), 1, ("lifecycles", "'stay'", "'subject'")),
    ((*_STAY, "initial_state"), _DELETE, ("lifecycles", "'stay'", "'initial_state'")),
    ((*_STAY, "initial_state"), 1, ("lifecycles", "'stay'", "'initial_state'")),
    ((*_STAY, "states"), _DELETE, ("lifecycles", "'stay'", "'states'")),
    ((*_STAY, "states"), {}, ("lifecycles", "'stay'", "'states'")),
    (_STATE, "waiting", ("lifecycles", "'stay'", "states[0]")),
    ((*_STAY, "roles"), _DELETE, ("lifecycles", "'stay'", "'roles'")),
    ((*_STAY, "roles"), [], ("lifecycles", "'stay'", "'roles'")),
    (_REFERRER, "patient", ("lifecycles", "'stay'", "role", "'referrer'")),
    # A role's floor members.
    ((*_REFERRER, "kind"), _DELETE, ("'stay'", "role 'referrer'", "'kind'")),
    ((*_REFERRER, "kind"), 1, ("'stay'", "role 'referrer'", "'kind'")),
    (
        (*_REFERRER, "collection"),
        _DELETE,
        ("'stay'", "role 'referrer'", "'collection'"),
    ),
    ((*_REFERRER, "collection"), 1, ("'stay'", "role 'referrer'", "'collection'")),
    # A state's floor members.
    ((*_STATE, "name"), _DELETE, ("lifecycles", "'stay'", "states[0]", "'name'")),
    ((*_STATE, "name"), 1, ("lifecycles", "'stay'", "states[0]", "'name'")),
    ((*_STATE, "terminal"), _DELETE, ("'stay'", "states[0]", "'terminal'")),
    ((*_STATE, "terminal"), "no", ("'stay'", "states[0]", "'terminal'")),
    ((*_STATE, "occupies"), _DELETE, ("'stay'", "states[0]", "'occupies'")),
    ((*_STATE, "occupies"), 0, ("'stay'", "states[0]", "'occupies'")),
    # An engine_kinds entry's floor members.
    ((*_QUEUE_KIND, "role"), _DELETE, ("engine_kinds", "'engine__queue'", "'role'")),
    ((*_QUEUE_KIND, "role"), 1, ("engine_kinds", "'engine__queue'", "'role'")),
    ((*_QUEUE_KIND, "description"), _DELETE, ("'engine__queue'", "'description'")),
    ((*_QUEUE_KIND, "description"), 1, ("'engine__queue'", "'description'")),
    ((*_QUEUE_KIND, "machinery"), _DELETE, ("'engine__queue'", "'machinery'")),
    ((*_QUEUE_KIND, "machinery"), "false", ("'engine__queue'", "'machinery'")),
    ((*_QUEUE_KIND, "collections"), _DELETE, ("'engine__queue'", "'collections'")),
    ((*_QUEUE_KIND, "collections"), "x", ("'engine__queue'", "'collections'")),
]


@pytest.mark.parametrize(("path", "value", "named"), _FLOOR_CASES)
def test_below_the_floor_raises_naming_registry_entry_and_member(
    registry_emit: Path, path: _Path, value: object, named: tuple[str, ...]
) -> None:
    """Each floor clause: a sidecar below it raises SidecarStructureError whose
    message names the registry, the entry and the member."""
    raw = _mutated(registry_emit, path, value)
    with pytest.raises(SidecarStructureError) as excinfo:
        Sidecar.from_raw(raw)
    message = str(excinfo.value)
    for fragment in named:
        assert fragment in message, (fragment, message)


# ---------------------------------------------------------------------------
# Optional members parse as absent; enum values carried verbatim (claim 25)
# ---------------------------------------------------------------------------

_REFERRAL = ("types", "visit", "origins", "aa_referral")
_DISCHARGED = ("lifecycles", "stay", "states", 2)

_OPTIONAL_CASES: list[tuple[_Path, object, _Path, object]] = [
    ((*_WALK_IN, "name"), 1, ("types", "visit", "origins", "zz_walk_in", "name"), None),
    (
        (*_REFERRAL, "parent"),
        1,
        ("types", "visit", "origins", "aa_referral", "parent"),
        None,
    ),
    (
        (*_REFERRAL, "link"),
        [],
        ("types", "visit", "origins", "aa_referral", "link"),
        None,
    ),
    (
        (*_REFERRAL, "step"),
        2,
        ("types", "visit", "origins", "aa_referral", "step"),
        None,
    ),
    (
        (*_REFERRAL, "copies"),
        "x",
        ("types", "visit", "origins", "aa_referral", "copies"),
        {},
    ),
    (
        (*_REFERRAL, "copies"),
        {"ward": 1},
        ("types", "visit", "origins", "aa_referral", "copies"),
        {},
    ),
    (
        (*_QUEUE, "shared_by"),
        5,
        ("types", "bay", "capacity", "queue", "shared_by"),
        None,
    ),
    (
        (*_DISCHARGED, "deactivates_record"),
        "yes",
        ("lifecycles", "stay", "states", 2, "deactivates_record"),
        None,
    ),
    (("types", "patient", "description"), 1, ("types", "patient", "description"), None),
    (
        ("lifecycles", "stay", "description"),
        [],
        ("lifecycles", "stay", "description"),
        None,
    ),
    (
        (*_DISCHARGED, "description"),
        0,
        ("lifecycles", "stay", "states", 2, "description"),
        None,
    ),
]


@pytest.mark.parametrize(("path", "value", "accessor", "expected"), _OPTIONAL_CASES)
def test_mis_typed_optional_member_parses_as_absent(
    registry_emit: Path,
    path: _Path,
    value: object,
    accessor: _Path,
    expected: object,
) -> None:
    """A present but mis-typed optional registry member parses as absent (None,
    or an empty copies map); the sidecar is not refused."""
    sidecar = Sidecar.from_raw(_mutated(registry_emit, path, value))
    assert _descend(sidecar, accessor) == expected


_ENUM_CASES: list[tuple[_Path, _Path]] = [
    (("types", "visit", "role"), ("types", "visit", "role")),
    (
        ("engine_kinds", "engine__queue", "role"),
        ("engine_kinds", "engine__queue", "role"),
    ),
    ((*_WALK_IN, "form"), ("types", "visit", "origins", "zz_walk_in", "form")),
    ((*_CAPACITY, "form"), ("types", "bay", "capacity", "form")),
    ((*_QUEUE, "discipline"), ("types", "bay", "capacity", "queue", "discipline")),
    ((*_QUEUE, "on_full"), ("types", "bay", "capacity", "queue", "on_full")),
    (
        (*_REFERRER, "collection"),
        ("lifecycles", "stay", "roles", "referrer", "collection"),
    ),
]


@pytest.mark.parametrize(("path", "accessor"), _ENUM_CASES)
def test_out_of_enum_registry_value_carried_verbatim(
    registry_emit: Path, path: _Path, accessor: _Path
) -> None:
    """An out-of-enum role, form, capacity form, discipline, on_full or role
    collection parses and is carried verbatim — C1 must be able to see it."""
    sidecar = Sidecar.from_raw(_mutated(registry_emit, path, "not_in_enum"))
    assert _descend(sidecar, accessor) == "not_in_enum"


def test_out_of_enum_engine_written_carried_verbatim(registry_emit: Path) -> None:
    """An out-of-enum engine_written on a column and on a table parses and is
    carried verbatim."""
    raw = _raw(registry_emit)
    tables = {table["name"]: table for table in raw["tables"]}
    for column in tables["records__visit"]["columns"]:
        if column["name"] == "prop__state__stay":
            column["engine_written"] = "not_in_enum"
    tables["membership__visit__roles__bound"]["engine_written"] = "not_in_enum"
    sidecar = Sidecar.from_raw(raw)
    assert sidecar.column("records__visit", "prop__state__stay").engine_written == (
        "not_in_enum"
    )
    assert sidecar.table("membership__visit__roles__bound").engine_written == (
        "not_in_enum"
    )


# ---------------------------------------------------------------------------
# types() / lifecycles() / engine_kinds() (claim 26)
# ---------------------------------------------------------------------------


def test_registries_answer_in_name_order(registry_emit: Path) -> None:
    """Each registry accessor answers every entry, keyed and ordered by name."""
    with open_emit(registry_emit) as emit:
        sidecar = emit.sidecar
        assert list(sidecar.types()) == ["bay", "patient", "visit"]
        assert list(sidecar.lifecycles()) == ["stay", "upkeep"]
        assert list(sidecar.engine_kinds()) == ["engine__queue", "engine__waiter"]
        assert [entry.name for entry in sidecar.types().values()] == list(
            sidecar.types()
        )


def test_types_include_a_type_with_no_rows(registry_emit: Path) -> None:
    """A type whose records table carries zero rows still has its entry."""
    with open_emit(registry_emit) as emit:
        sidecar = emit.sidecar
        assert sidecar.table("records__bay").rows == 0
        assert sidecar.table("records__patient").rows == 1
        assert "bay" in sidecar.types()
        assert sidecar.types()["bay"].capacity is not None


def test_registry_entries_carry_floor_members_verbatim(registry_emit: Path) -> None:
    """The parsed entries carry the sidecar's members verbatim."""
    sidecar = _parse(registry_emit)
    visit = sidecar.types()["visit"]
    assert (visit.role, visit.lifecycles) == ("fact", ("stay",))
    assert visit.collections == ("roles__bound", "roles__output", "presence__claims")
    assert visit.capacity is None
    assert sidecar.types()["patient"].description == "A person receiving care."
    bay = sidecar.types()["bay"]
    assert bay.capacity is not None and bay.capacity.form == "units"
    assert bay.capacity.queue is not None
    assert (bay.capacity.queue.discipline, bay.capacity.queue.on_full) == (
        "fifo",
        "queue",
    )
    assert bay.capacity.queue.shared_by is None
    stay = sidecar.lifecycles()["stay"]
    assert (stay.subject, stay.initial_state) == ("visit", "waiting")
    assert [
        (s.name, s.terminal, s.occupies, s.deactivates_record) for s in stay.states
    ] == [
        ("waiting", False, False, None),
        ("in_bay", False, True, None),
        ("discharged", True, False, True),
    ]
    assert stay.states[2].description == "Left the department."
    waiter = sidecar.engine_kinds()["engine__waiter"]
    assert (waiter.role, waiter.machinery, waiter.collections) == (
        "fact",
        False,
        ("members",),
    )
    assert waiter.description == "One wait in a queue."


def test_lifecycle_roles_parse(registry_emit: Path) -> None:
    """Each role parses under its name with its kind, a type's or an engine
    kind's, and its collection; a lifecycle that binds none answers `{}`."""
    lifecycles = _parse(registry_emit).lifecycles()
    assert lifecycles["stay"].roles == {
        "referrer": RoleEntry("referrer", "patient", "roles__bound"),
        "wait": RoleEntry("wait", "engine__waiter", "roles__output"),
    }
    assert lifecycles["upkeep"].roles == {}


def test_empty_registries_answer_empty(tmp_path: Path) -> None:
    """A scenario with no lifecycles and no engine kinds answers `{}` for both."""
    write_emit(
        tmp_path,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
        ),
        rows={},
    )
    with open_emit(tmp_path) as emit:
        assert emit.sidecar.lifecycles() == {}
        assert emit.sidecar.engine_kinds() == {}
        assert list(emit.sidecar.types()) == ["patient"]


# ---------------------------------------------------------------------------
# role_of (claim 27)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "role"),
    [
        ("bay", "dimension"),
        ("visit", "fact"),
        ("engine__queue", "dimension"),
        ("engine__waiter", "fact"),
    ],
)
def test_role_of_reads_the_declaring_registry(
    registry_emit: Path, kind: str, role: str
) -> None:
    """role_of answers a type's and an engine kind's declared role."""
    assert _parse(registry_emit).role_of(kind) == role


def test_role_of_a_name_in_both_registries_answers_the_types_role(
    registry_emit: Path,
) -> None:
    """A name keyed in both registries answers the `types` role."""
    raw = _raw(registry_emit)
    types = raw["types"]
    types["engine__queue"] = {**types["patient"], "role": "fact"}
    assert Sidecar.from_raw(raw).role_of("engine__queue") == "fact"


def test_role_of_a_name_in_neither_registry_raises_key_error(
    registry_emit: Path,
) -> None:
    """A name in neither registry raises KeyError naming it."""
    with pytest.raises(KeyError, match="ghost"):
        _parse(registry_emit).role_of("ghost")


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        (("types", "visit", "role"), "visit"),
        (("engine_kinds", "engine__waiter", "role"), "engine__waiter"),
    ],
)
def test_role_of_out_of_enum_raises_registry_value_error(
    registry_emit: Path, path: _Path, kind: str
) -> None:
    """An out-of-enum declared role raises RegistryValueError naming the kind
    and the value and pointing at `fabulexa-forge validate`."""
    sidecar = Sidecar.from_raw(_mutated(registry_emit, path, "warehouse"))
    with pytest.raises(RegistryValueError) as excinfo:
        sidecar.role_of(kind)
    message = str(excinfo.value)
    assert f"'{kind}'" in message
    assert "warehouse" in message
    assert "fabulexa-forge validate" in message


# ---------------------------------------------------------------------------
# Capacity: queue.shared_by and the open_when gate
# ---------------------------------------------------------------------------


def _with_members(
    emit_dir: Path, path: _Path, members: dict[str, object]
) -> dict[str, Any]:
    """The emit's raw sidecar with `members` merged into the object at `path`."""
    raw = _raw(emit_dir)
    target: Any = raw
    for step in path:
        target = target[step]
    target.update(members)
    return raw


@pytest.mark.parametrize(
    ("members", "expected"),
    [
        pytest.param({"shared_by": ["zone"]}, ("zone",), id="one"),
        pytest.param(
            {"shared_by": ["zone", "skill"]}, ("zone", "skill"), id="two_in_order"
        ),
        pytest.param({}, None, id="absent"),
        pytest.param({"shared_by": "zone"}, None, id="string"),
    ],
)
def test_queue_shared_by_parses_a_list_of_strings_to_a_tuple(
    registry_emit: Path, members: dict[str, object], expected: object
) -> None:
    """`queue.shared_by` parses to a tuple in declared order when it is a list
    of strings; absent, or the pre-list string shape, parses as None."""
    sidecar = Sidecar.from_raw(_with_members(registry_emit, _QUEUE, members))
    capacity = sidecar.types()["bay"].capacity
    assert capacity is not None and capacity.queue is not None
    assert capacity.queue.shared_by == expected


@pytest.mark.parametrize(
    ("members", "expected"),
    [
        pytest.param(
            {
                "open_when": {"lifecycle": "upkeep", "states": ["open"]},
                "on_close": {"in_hand": "finish", "waiting": "stay"},
            },
            True,
            id="object",
        ),
        pytest.param({}, False, id="absent"),
        pytest.param({"open_when": "upkeep"}, False, id="string"),
    ],
)
def test_capacity_gated_exactly_when_open_when_is_an_object(
    registry_emit: Path, members: dict[str, object], expected: bool
) -> None:
    """`CapacitySpec.gated` is True exactly when `open_when` is an object; an
    absent or mis-typed `open_when` parses as ungated."""
    sidecar = Sidecar.from_raw(_with_members(registry_emit, _CAPACITY, members))
    capacity = sidecar.types()["bay"].capacity
    assert capacity is not None
    assert capacity.gated is expected


# ---------------------------------------------------------------------------
# OriginEntry (claim 28)
# ---------------------------------------------------------------------------


def test_origin_entries_carry_every_member_verbatim(registry_emit: Path) -> None:
    """Each origin entry carries id, form, position, name, parent, link, step
    and copies verbatim."""
    origins = _parse(registry_emit).types()["visit"].origins
    assert origins["aa_referral"] == OriginEntry(
        origin_id="aa_referral",
        form="made_by",
        position=1,
        name=None,
        parent="patient",
        link="referred_by",
        step="stay.waiting.refer",
        copies={"ward": "parent.ward"},
    )
    assert origins["zz_walk_in"] == OriginEntry(
        origin_id="zz_walk_in",
        form="arrives",
        position=0,
        name="walk_in",
        parent=None,
        link=None,
        step=None,
        copies={},
    )


def test_rate_per_origin_carries_name_parent_and_link(tmp_path: Path) -> None:
    """A `rate_per` entry parses with its form, stream name, parent and link;
    `step` and `copies` stay absent (made_by only)."""
    write_rate_per_world(tmp_path)
    origins = _parse(tmp_path).types()["trip"].origins
    assert origins["rate_per:trip_requests"] == OriginEntry(
        origin_id="rate_per:trip_requests",
        form="rate_per",
        position=0,
        name="trip_requests",
        parent="rider",
        link="rider",
        step=None,
        copies={},
    )


def test_origins_iterate_in_key_order_while_position_gives_declared_order(
    registry_emit: Path,
) -> None:
    """`origins` iterates in origin-id key order; `position` alone carries the
    declared order."""
    origins = _parse(registry_emit).types()["visit"].origins
    assert list(origins) == ["aa_referral", "zz_walk_in"]
    by_position = sorted(origins.values(), key=lambda entry: entry.position)
    assert [entry.origin_id for entry in by_position] == ["zz_walk_in", "aa_referral"]


# ---------------------------------------------------------------------------
# Descriptor attributes (claim 29, descriptor half)
# ---------------------------------------------------------------------------


def test_column_attributes_carried_verbatim(registry_emit: Path) -> None:
    """engine_written, references_kind_column, references_kinds and
    ids_of_kind_in carry the sidecar's values verbatim."""
    sidecar = _parse(registry_emit)
    assert sidecar.column("records__visit", "prop__state__stay").engine_written == (
        "lifecycle_state"
    )
    assert sidecar.column(
        "records__visit", "ref_index__referred_by"
    ).engine_written == ("parent_link")
    holder = sidecar.column("records__engine__waiter", "prop__holder")
    assert holder.references_kind_column == "ref_kind__holder"
    assert holder.references_kinds == ("bay", "visit")
    ids = sidecar.column("membership__engine__waiter__members", "elem__ids")
    assert ids.ids_of_kind_in == "prop__subject_kind"
    assert ids.references_kinds == ("bay", "visit")


def test_column_attributes_none_when_absent(registry_emit: Path) -> None:
    """A column without the new attributes answers None for each."""
    column = _parse(registry_emit).column(
        "records__engine__waiter", "prop__subject_kind"
    )
    assert column.engine_written is None
    assert column.references_kind_column is None
    assert column.references_kinds is None
    assert column.ids_of_kind_in is None


def test_table_attributes_carried_verbatim_and_none_when_absent(
    registry_emit: Path,
) -> None:
    """engine_owned and engine_written carry verbatim; None where absent."""
    sidecar = _parse(registry_emit)
    assert sidecar.table("records__engine__waiter").engine_owned is True
    assert sidecar.table("records__visit").engine_owned is False
    assert sidecar.table("membership__visit__roles__bound").engine_written == "roles"
    assert sidecar.table("records__visit").engine_written is None
    history = sidecar.table("history")
    assert (history.engine_owned, history.engine_written) == (None, None)


def test_branch_replication_verbatim_and_none_when_absent(registry_emit: Path) -> None:
    """BranchEntry.replication carries the label verbatim (the trunk's empty
    label included) and is None when the member is absent."""
    assert _parse(registry_emit).branches()[0].replication == ""
    raw = _mutated(registry_emit, ("branches", 0, "replication"), _DELETE)
    assert Sidecar.from_raw(raw).branches()[0].replication is None

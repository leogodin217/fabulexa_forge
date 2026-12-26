"""Typed sidecar parse layer for base-layer emits.

Provides Sidecar.from_raw: version-gate + structural floor over a parsed base.json
mapping. Pure Python — no files, no DuckDB.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Mapping, cast, get_args

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge._sql import is_integer_type
from fabulexa_forge.reader._enum_domains import parse_enum_domains_glossed
from fabulexa_forge.reader.documentation import Documentation
from fabulexa_forge.reader.errors import (
    ColumnNotFoundError,
    PresentationKeysInvalidError,
    RegistryValueError,
    SidecarStructureError,
    TableNotFoundError,
    TemporalClassUnavailableError,
    UnsupportedBaseFormatVersionError,
)
from fabulexa_forge.reader.records_columns import presentation_id_type

TemporalClass = Literal["constant", "tracked", "slice_only"]
"""The point-in-time contract for one value-carrying column, read from the sidecar.

Never inferred: a column that declares no class has no class, and a surface that
needs one refuses rather than deriving it from history_tracked.
"""

_TEMPORAL_CLASSES: frozenset[str] = frozenset({"constant", "tracked", "slice_only"})

Role = Literal["dimension", "fact"]
"""The warehouse role of a kind's rows, narrowed only through Sidecar.role_of."""

_ROLES: frozenset[str] = frozenset(get_args(Role))

#: The contract's closed table-category enum. Restates the vendored schema's
#: `category` enum — contract-pinned, the same hardcoding class as the pinned
#: column lists. An out-of-set value refuses at parse (design doc § The
#: structural-temporal surface).
_TABLE_CATEGORIES: frozenset[str] = frozenset({"fixed", "records", "membership"})


@dataclass(frozen=True)
class ColumnSpec:
    """One column of a base-layer table, as declared in base.json.

    The thirteen optional per-column attributes below are carried verbatim
    (absent or mis-typed -> None), never validated or coerced at parse — C1
    owns schema conformance. The None defaults are absence detection on an
    internal runtime type, not invented values.
    """

    name: str
    type: str  # DuckDB type literal, e.g. "BIGINT", "VARCHAR"
    references: str | None  # FK target record kind, or None when not a reference column
    # C11 flag: True/False when carried; None when the emit predates it
    # (all-or-none per emit)
    history_tracked: bool | None
    # Declared verbatim, never validated/coerced at parse (C13's enum clause needs to
    # see an out-of-enum value); absent -> None. Narrows to TemporalClass only through
    # Sidecar.temporal_class.
    temporal_class: str | None
    description: str | None = None
    unit: str | None = None
    # What the nanoseconds of a `prop__` / `elem__` column measure: "instant" or
    # "duration". None says neither, never "the other one".
    time: str | None = None
    min: float | int | None = None
    max: float | int | None = None
    immutable: bool | None = None
    required: bool | None = None
    # True when a `history` row of the property after a series' first may hold NULL.
    may_be_emptied: bool | None = None
    extra_data: bool | None = None
    # The engine-written enum, verbatim (an out-of-enum value is C1's to see).
    engine_written: str | None = None
    # The per-row kind column (`ref_kind__<name>`) of an any-kind reference.
    references_kind_column: str | None = None
    # Every kind the column's values can name, sorted; possibly empty.
    references_kinds: tuple[str, ...] | None = None
    # The owning records table's `prop__` column naming the ids' kind.
    ids_of_kind_in: str | None = None


@dataclass(frozen=True)
class TableSpec:
    """One table present in run.duckdb, as declared in base.json."""

    name: str
    category: str  # "fixed" | "records" | "membership"
    record_kind: str | None  # the kind for records/membership; None when absent.
    # Schema-required for records/membership (conditional-required) — C1 enforces.
    property: str | None  # the membership property name; None when absent.
    # Schema-required for membership — C1 enforces.
    columns: tuple[ColumnSpec, ...]
    rows: int
    # tables[].description carried verbatim (absent -> None); always None for the
    # fixed history table, per the contract.
    description: str | None = None
    # True iff record_kind is an engine kind; verbatim, None when absent.
    engine_owned: bool | None = None
    # The engine-written enum of a membership entry, verbatim; None when absent.
    engine_written: str | None = None


@dataclass(frozen=True)
class BranchEntry:
    """One branch present in the emit.

    Attributes:
        fork_path: The @-joined fork path.
        parent: The @-joined parent path, or None for the root branch.
        forked_at: The sim_time this branch forked from its parent, the instant
            it starts at; None exactly on a root branch (C8 holds the pairing
            and forked_at <= slice_at). A floor field: the key must be present.
        slice_at: The sim_time this branch was sliced at.
        replication: The effective replication label, populated by presence
            (C1 requires it); None when absent or mis-typed.
    """

    fork_path: str
    parent: str | None
    forked_at: int | None
    slice_at: int
    replication: str | None = None


@dataclass(frozen=True)
class RuntimeAnchor:
    """Run-level wallclock anchor for sim_time = 0."""

    timezone: str  # IANA timezone string
    start_datetime: str  # ISO-8601 tz-aware datetime, raw from the sidecar


@dataclass(frozen=True)
class OriginEntry:
    """One origin entry of a type, keyed in `TypeEntry.origins` by its origin id.

    Attributes:
        origin_id: The entry's id — the value of the `origin` column on its rows.
            Opaque: never parsed.
        form: Declared form, verbatim ("listed", "generated", "arrives",
            "made_by", "rate_per").
        position: The entry's index in the type's origin list; parent-link columns
            follow ascending `position`.
        name: The stream's or named generated entry's name; None otherwise.
        parent: The parent type name on a made_by or rate_per entry; None
            otherwise.
        link: The link property a made_by or rate_per entry fills; None
            otherwise.
        step: The creating step (`<lifecycle>.<state>.<step>`) on a made_by
            entry; None otherwise.
        copies: Property name -> source as the author wrote it, a path or `now`
            or `sibling_number`; on an entry of any form but "listed". Empty when
            the entry copies nothing.
    """

    origin_id: str
    form: str
    position: int
    name: str | None
    parent: str | None
    link: str | None
    step: str | None
    copies: Mapping[str, str]


@dataclass(frozen=True)
class QueueSpec:
    """The queue of a unit-capacity type, verbatim.

    Attributes:
        discipline: Declared discipline ("fifo", "priority", "preempt").
        on_full: Declared full-queue behaviour ("queue", "reject", "reroute", "retry").
        shared_by: The properties whose values the rows sharing one queue have
            alike, in declared order; None when the queue is not shared, or when
            the member is present but not a list of strings (parses as absent,
            C1 diagnoses it).
    """

    discipline: str
    on_full: str
    shared_by: tuple[str, ...] | None


@dataclass(frozen=True)
class CapacitySpec:
    """A type's declared capacity.

    Attributes:
        form: "units" or "booking", verbatim.
        queue: The queue for form "units"; None for "booking".
        gated: True exactly when the entry carries `open_when` as an object: the
            type takes work only while a listed state of its gating lifecycle is
            under way, and its records table carries prop__capacity__open.
            A present but mis-typed `open_when` parses as absent (False).
            `open_when`'s members and `on_close` are not parsed.
    """

    form: str
    queue: QueueSpec | None
    gated: bool


@dataclass(frozen=True)
class TypeEntry:
    """One declared type, as `types[<name>]` carries it.

    Attributes:
        name: The type name — the `record_kind` of its tables.
        role: Declared role, verbatim; narrowed by `Sidecar.role_of`.
        description: The author's description, or None.
        lifecycles: Lifecycle names in listed order; () for none.
        collections: Collection property names in schema order; () for none.
        origins: Origin id -> entry, in the sidecar's (origin-id) key order.
        capacity: The declared capacity, or None.
    """

    name: str
    role: str
    description: str | None
    lifecycles: tuple[str, ...]
    collections: tuple[str, ...]
    origins: Mapping[str, OriginEntry]
    capacity: CapacitySpec | None


@dataclass(frozen=True)
class StateEntry:
    """One state of a lifecycle.

    Attributes:
        name: The state name — the value its state column holds.
        terminal: Whether the state is terminal.
        occupies: Whether the state declares occupies.
        deactivates_record: On a terminal state, whether entering it deactivates
            the record; None on a non-terminal state.
        description: The author's description, or None.
    """

    name: str
    terminal: bool
    occupies: bool
    deactivates_record: bool | None
    description: str | None


@dataclass(frozen=True)
class RoleEntry:
    """One role a lifecycle's steps bind, as `lifecycles[<L>].roles[<name>]` carries it.

    Attributes:
        name: The role name, the `elem__role_name` value of its bindings.
        kind: The kind of the record it holds: a type's or an engine kind's name.
        collection: `roles__bound` or `roles__output`, the subject's collection
            that holds the bindings. Verbatim: a value outside the two is C1's.
    """

    name: str
    kind: str
    collection: str


@dataclass(frozen=True)
class LifecycleEntry:
    """One declared lifecycle, as `lifecycles[<name>]` carries it.

    Attributes:
        name: The lifecycle name — the `<L>` of its subject's state columns.
        subject: The type that runs it.
        initial_state: The state a run starts in.
        states: Every state, in declared order.
        roles: Role name -> entry, in the sidecar's key order; empty for a
            lifecycle that binds none. A floor member: it must be present.
        description: The author's description, or None.
    """

    name: str
    subject: str
    initial_state: str
    states: tuple[StateEntry, ...]
    roles: Mapping[str, RoleEntry]
    description: str | None


@dataclass(frozen=True)
class EngineKindEntry:
    """One engine kind with a records table in this emit.

    Attributes:
        name: The kind name (`engine__<name>`).
        role: Declared role, verbatim; narrowed by `Sidecar.role_of`.
        machinery: Declared verbatim; C15 holds it to False.
        collections: Collection property names; () for none.
        description: The kind's table description.
    """

    name: str
    role: str
    machinery: bool
    collections: tuple[str, ...]
    description: str


def _optional_str(value: object) -> str | None:
    """An optional string member, verbatim; None when absent or mis-typed."""
    return value if isinstance(value, str) else None


def _optional_bool(value: object) -> bool | None:
    """An optional boolean member, verbatim; None when absent or mis-typed."""
    return value if isinstance(value, bool) else None


def _optional_str_tuple(value: object) -> tuple[str, ...] | None:
    """An optional array-of-strings member; None when absent or mis-typed."""
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    return None


def _optional_str_map(value: object) -> Mapping[str, str]:
    """An optional object-of-strings member; empty when absent or mis-typed."""
    if isinstance(value, dict) and all(
        isinstance(item, str) for item in value.values()
    ):
        return dict(value)
    return {}


def _floor_str(obj: Mapping[str, object], member: str, where: str) -> str:
    """A floor string member of a registry object.

    Args:
        obj: The registry object.
        member: The member name.
        where: The registry and entry the object sits at, for the message.

    Returns:
        The member's value.

    Raises:
        SidecarStructureError: The member is absent or not a string.
    """
    value = obj.get(member)
    if not isinstance(value, str):
        raise SidecarStructureError(
            f"{where} member '{member}' missing or not a string"
        )
    return value


def _floor_bool(obj: Mapping[str, object], member: str, where: str) -> bool:
    """A floor boolean member of a registry object.

    Raises:
        SidecarStructureError: The member is absent or not a boolean.
    """
    value = obj.get(member)
    if not isinstance(value, bool):
        raise SidecarStructureError(
            f"{where} member '{member}' missing or not a boolean"
        )
    return value


def _floor_int(obj: Mapping[str, object], member: str, where: str) -> int:
    """A floor integer member of a registry object (a boolean is not an integer).

    Raises:
        SidecarStructureError: The member is absent or not an integer.
    """
    value = obj.get(member)
    if not isinstance(value, int) or isinstance(value, bool):
        raise SidecarStructureError(
            f"{where} member '{member}' missing or not an integer"
        )
    return value


def _floor_str_array(
    obj: Mapping[str, object], member: str, where: str
) -> tuple[str, ...]:
    """A floor array-of-strings member of a registry object.

    Raises:
        SidecarStructureError: The member is absent, not an array, or holds a
            non-string item.
    """
    value = _optional_str_tuple(obj.get(member))
    if value is None:
        raise SidecarStructureError(
            f"{where} member '{member}' missing or not an array of strings"
        )
    return value


def _floor_objects(
    value: object, absent_message: str, entry_label: str
) -> dict[str, Mapping[str, object]]:
    """A floor object whose every entry is itself an object.

    Args:
        value: The raw value.
        absent_message: The message when `value` is absent or not an object.
        entry_label: Prefix naming an entry, for the entry-not-an-object message.

    Returns:
        Entry name -> entry, in the sidecar's key order.

    Raises:
        SidecarStructureError: `value` is not an object, or an entry is not one.
    """
    if not isinstance(value, dict):
        raise SidecarStructureError(absent_message)
    entries: dict[str, Mapping[str, object]] = {}
    for name, entry in value.items():
        if not isinstance(entry, dict):
            raise SidecarStructureError(f"{entry_label} '{name}' is not an object")
        entries[name] = entry
    return entries


def _floor_registry(
    raw: Mapping[str, object], registry: str
) -> dict[str, Mapping[str, object]]:
    """One top-level registry, present and an object of objects.

    Raises:
        SidecarStructureError: The registry is absent or not an object, or an
            entry is not an object.
    """
    return _floor_objects(
        raw.get(registry),
        f"registry '{registry}' absent or not an object",
        f"{registry} entry",
    )


def _parse_origin(origin_id: str, raw: Mapping[str, object], where: str) -> OriginEntry:
    """Parse one origin entry of a type to the floor (`form`, `position`)."""
    return OriginEntry(
        origin_id=origin_id,
        form=_floor_str(raw, "form", where),
        position=_floor_int(raw, "position", where),
        name=_optional_str(raw.get("name")),
        parent=_optional_str(raw.get("parent")),
        link=_optional_str(raw.get("link")),
        step=_optional_str(raw.get("step")),
        copies=_optional_str_map(raw.get("copies")),
    )


def _parse_capacity(raw: Mapping[str, object], where: str) -> CapacitySpec | None:
    """Parse a type entry's `capacity` member: null, or an object at the floor.

    `queue.shared_by` parses to a tuple when it is a list of strings; `gated` is
    read from the presence of an `open_when` object. Neither is a floor member:
    neither raises.

    Args:
        raw: The type entry.
        where: The registry and entry, for the message.

    Returns:
        None for a null capacity; the parsed CapacitySpec otherwise.

    Raises:
        SidecarStructureError: `capacity` is absent or neither null nor an
            object; its `form` is not a string; or a present `queue` is not an
            object with `discipline` and `on_full` strings.
    """
    if "capacity" not in raw:
        raise SidecarStructureError(f"{where} member 'capacity' missing")
    raw_capacity = raw["capacity"]
    if raw_capacity is None:
        return None
    if not isinstance(raw_capacity, dict):
        raise SidecarStructureError(
            f"{where} member 'capacity' is neither null nor an object"
        )
    capacity_where = f"{where} capacity"
    queue: QueueSpec | None = None
    if "queue" in raw_capacity:
        raw_queue = raw_capacity["queue"]
        if not isinstance(raw_queue, dict):
            raise SidecarStructureError(
                f"{capacity_where} member 'queue' is not an object"
            )
        queue_where = f"{capacity_where} queue"
        queue = QueueSpec(
            discipline=_floor_str(raw_queue, "discipline", queue_where),
            on_full=_floor_str(raw_queue, "on_full", queue_where),
            shared_by=_optional_str_tuple(raw_queue.get("shared_by")),
        )
    return CapacitySpec(
        form=_floor_str(raw_capacity, "form", capacity_where),
        queue=queue,
        gated=isinstance(raw_capacity.get("open_when"), dict),
    )


def _parse_type(name: str, raw: Mapping[str, object]) -> TypeEntry:
    """Parse one `types` entry to the floor.

    Raises:
        SidecarStructureError: A floor member is absent or mis-typed; the
            message names `types`, the entry and the member.
    """
    where = f"types entry '{name}'"
    raw_origins = _floor_objects(
        raw.get("origins"),
        f"{where} member 'origins' missing or not an object",
        f"{where} origin",
    )
    return TypeEntry(
        name=name,
        role=_floor_str(raw, "role", where),
        description=_optional_str(raw.get("description")),
        lifecycles=_floor_str_array(raw, "lifecycles", where),
        collections=_floor_str_array(raw, "collections", where),
        origins={
            origin_id: _parse_origin(
                origin_id, raw_origin, f"{where} origin '{origin_id}'"
            )
            for origin_id, raw_origin in raw_origins.items()
        },
        capacity=_parse_capacity(raw, where),
    )


def _parse_state(raw: object, where: str) -> StateEntry:
    """Parse one lifecycle state to the floor (`name`, `terminal`, `occupies`).

    Raises:
        SidecarStructureError: The state is not an object or a floor member is
            absent or mis-typed.
    """
    if not isinstance(raw, dict):
        raise SidecarStructureError(f"{where} is not an object")
    return StateEntry(
        name=_floor_str(raw, "name", where),
        terminal=_floor_bool(raw, "terminal", where),
        occupies=_floor_bool(raw, "occupies", where),
        deactivates_record=_optional_bool(raw.get("deactivates_record")),
        description=_optional_str(raw.get("description")),
    )


def _parse_role(name: str, raw: Mapping[str, object], where: str) -> RoleEntry:
    """Parse one role of a lifecycle to the floor (`kind`, `collection`).

    Raises:
        SidecarStructureError: A floor member is absent or not a string.
    """
    return RoleEntry(
        name=name,
        kind=_floor_str(raw, "kind", where),
        collection=_floor_str(raw, "collection", where),
    )


def _parse_lifecycle(name: str, raw: Mapping[str, object]) -> LifecycleEntry:
    """Parse one `lifecycles` entry to the floor.

    Raises:
        SidecarStructureError: A floor member is absent or mis-typed; the
            message names `lifecycles`, the entry, the role where one is at
            fault, and the member.
    """
    where = f"lifecycles entry '{name}'"
    raw_states = raw.get("states")
    if not isinstance(raw_states, list):
        raise SidecarStructureError(f"{where} member 'states' missing or not an array")
    raw_roles = _floor_objects(
        raw.get("roles"),
        f"{where} member 'roles' missing or not an object",
        f"{where} role",
    )
    return LifecycleEntry(
        name=name,
        subject=_floor_str(raw, "subject", where),
        initial_state=_floor_str(raw, "initial_state", where),
        states=tuple(
            _parse_state(state, f"{where} states[{idx}]")
            for idx, state in enumerate(raw_states)
        ),
        roles={
            role: _parse_role(role, raw_role, f"{where} role '{role}'")
            for role, raw_role in raw_roles.items()
        },
        description=_optional_str(raw.get("description")),
    )


def _parse_engine_kind(name: str, raw: Mapping[str, object]) -> EngineKindEntry:
    """Parse one `engine_kinds` entry to the floor.

    Raises:
        SidecarStructureError: A floor member is absent or mis-typed; the
            message names `engine_kinds`, the entry and the member.
    """
    where = f"engine_kinds entry '{name}'"
    return EngineKindEntry(
        name=name,
        role=_floor_str(raw, "role", where),
        machinery=_floor_bool(raw, "machinery", where),
        collections=_floor_str_array(raw, "collections", where),
        description=_floor_str(raw, "description", where),
    )


def _parse_column(raw_col: object, table_name: str, col_idx: int) -> ColumnSpec:
    """Parse a single column entry from a table's columns list.

    Args:
        raw_col: The raw column object from the sidecar.
        table_name: The table name, for error messages.
        col_idx: The column index, for error messages.

    Returns:
        A ColumnSpec.

    Raises:
        SidecarStructureError: The column is not a mapping or is missing name/type.
    """
    if not isinstance(raw_col, dict):
        raise SidecarStructureError(
            f"table '{table_name}' column[{col_idx}] is not an object"
        )
    col_name = raw_col.get("name")
    if not isinstance(col_name, str):
        raise SidecarStructureError(
            f"table '{table_name}' column[{col_idx}] missing or non-string 'name'"
        )
    col_type = raw_col.get("type")
    if not isinstance(col_type, str):
        raise SidecarStructureError(
            f"table '{table_name}' column[{col_idx}] missing or non-string 'type'"
        )
    min_raw = raw_col.get("min")
    min_val: float | int | None = (
        min_raw
        if isinstance(min_raw, (int, float)) and not isinstance(min_raw, bool)
        else None
    )
    max_raw = raw_col.get("max")
    max_val: float | int | None = (
        max_raw
        if isinstance(max_raw, (int, float)) and not isinstance(max_raw, bool)
        else None
    )
    return ColumnSpec(
        name=col_name,
        type=col_type,
        references=_optional_str(raw_col.get("references")),
        history_tracked=_optional_bool(raw_col.get("history_tracked")),
        temporal_class=_optional_str(raw_col.get("temporal_class")),
        description=_optional_str(raw_col.get("description")),
        unit=_optional_str(raw_col.get("unit")),
        time=_optional_str(raw_col.get("time")),
        min=min_val,
        max=max_val,
        immutable=_optional_bool(raw_col.get("immutable")),
        required=_optional_bool(raw_col.get("required")),
        may_be_emptied=_optional_bool(raw_col.get("may_be_emptied")),
        extra_data=_optional_bool(raw_col.get("extra_data")),
        engine_written=_optional_str(raw_col.get("engine_written")),
        references_kind_column=_optional_str(raw_col.get("references_kind_column")),
        references_kinds=_optional_str_tuple(raw_col.get("references_kinds")),
        ids_of_kind_in=_optional_str(raw_col.get("ids_of_kind_in")),
    )


def _parse_table(raw_table: object, table_idx: int) -> TableSpec:
    """Parse a single table entry from the sidecar tables list.

    Args:
        raw_table: The raw table object from the sidecar.
        table_idx: The table index, for error messages.

    Returns:
        A TableSpec.

    Raises:
        SidecarStructureError: The table is not a mapping or is missing required fields.
    """
    if not isinstance(raw_table, dict):
        raise SidecarStructureError(f"tables[{table_idx}] is not an object")

    name_raw = raw_table.get("name")
    if not isinstance(name_raw, str):
        raise SidecarStructureError(f"tables[{table_idx}] missing or non-string 'name'")
    name: str = name_raw

    category_raw = raw_table.get("category")
    if not isinstance(category_raw, str):
        raise SidecarStructureError(f"table '{name}' missing or non-string 'category'")
    if category_raw not in _TABLE_CATEGORIES:
        raise SidecarStructureError(
            f"table '{name}' unrecognised category '{category_raw}'"
        )

    columns_raw = raw_table.get("columns")
    if not isinstance(columns_raw, list):
        raise SidecarStructureError(f"table '{name}' missing or non-list 'columns'")

    rows_raw = raw_table.get("rows")
    if not isinstance(rows_raw, int) or isinstance(rows_raw, bool):
        raise SidecarStructureError(f"table '{name}' missing or non-integer 'rows'")

    columns = tuple(
        _parse_column(col, name, idx) for idx, col in enumerate(columns_raw)
    )

    return TableSpec(
        name=name,
        category=category_raw,
        record_kind=_optional_str(raw_table.get("record_kind")),
        property=_optional_str(raw_table.get("property")),
        columns=columns,
        rows=rows_raw,
        description=_optional_str(raw_table.get("description")),
        engine_owned=_optional_bool(raw_table.get("engine_owned")),
        engine_written=_optional_str(raw_table.get("engine_written")),
    )


def _parse_branch(raw_branch: object, branch_idx: int) -> BranchEntry:
    """Parse a single branch entry from the sidecar branches list.

    `forked_at` is a floor field like `parent`: the key must be present and its
    value an integer (not a boolean) or null. Whether null pairs with a null
    `parent`, and whether it exceeds `slice_at`, is C8's, not the floor's.

    Args:
        raw_branch: The raw branch object from the sidecar.
        branch_idx: The branch index, for error messages.

    Returns:
        A BranchEntry.

    Raises:
        SidecarStructureError: The branch is not a mapping; `fork_path` is
            missing or not a string; `parent` is missing or neither a string nor
            null; `forked_at` is missing or neither an integer nor null;
            `slice_at` is missing or not an integer.
    """
    if not isinstance(raw_branch, dict):
        raise SidecarStructureError(f"branches[{branch_idx}] is not an object")

    fork_path_raw = raw_branch.get("fork_path")
    if not isinstance(fork_path_raw, str):
        raise SidecarStructureError(
            f"branches[{branch_idx}] missing or non-string 'fork_path'"
        )

    if "parent" not in raw_branch:
        raise SidecarStructureError(
            f"branches[{branch_idx}] '{fork_path_raw}' is missing 'parent' key"
        )
    parent_raw = raw_branch["parent"]
    if parent_raw is not None and not isinstance(parent_raw, str):
        raise SidecarStructureError(
            f"branches[{branch_idx}] 'parent' must be a string or null"
        )
    parent: str | None = parent_raw

    if "forked_at" not in raw_branch:
        raise SidecarStructureError(
            f"branches[{branch_idx}] '{fork_path_raw}' is missing 'forked_at' key"
        )
    forked_at_raw = raw_branch["forked_at"]
    if forked_at_raw is not None and (
        not isinstance(forked_at_raw, int) or isinstance(forked_at_raw, bool)
    ):
        raise SidecarStructureError(
            f"branches[{branch_idx}] 'forked_at' must be an integer or null"
        )
    forked_at: int | None = forked_at_raw

    slice_at_raw = raw_branch.get("slice_at")
    if not isinstance(slice_at_raw, int) or isinstance(slice_at_raw, bool):
        raise SidecarStructureError(
            f"branches[{branch_idx}] missing or non-integer 'slice_at'"
        )

    return BranchEntry(
        fork_path=fork_path_raw,
        parent=parent,
        forked_at=forked_at,
        slice_at=slice_at_raw,
        replication=_optional_str(raw_branch.get("replication")),
    )


def _parse_runtime(raw_runtime: object) -> RuntimeAnchor | None:
    """Parse the optional runtime block from the sidecar.

    Args:
        raw_runtime: The raw runtime value from the sidecar (may be absent/None).

    Returns:
        A RuntimeAnchor if present and parseable, None otherwise.
    """
    if raw_runtime is None:
        return None
    if not isinstance(raw_runtime, dict):
        return None
    timezone = raw_runtime.get("timezone")
    start_datetime = raw_runtime.get("start_datetime")
    if not isinstance(timezone, str) or not isinstance(start_datetime, str):
        return None
    return RuntimeAnchor(timezone=timezone, start_datetime=start_datetime)


def _parse_pinned_ids(
    raw: object,
) -> Mapping[str, Mapping[str, str]]:
    """Parse the optional pinned_ids block into a nested mapping.

    Args:
        raw: The raw pinned_ids value from the sidecar.

    Returns:
        A nested {kind: {label: id}} mapping, empty when absent or invalid.
    """
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict[str, str]] = {}
    for kind, labels in raw.items():
        if isinstance(labels, dict):
            inner: dict[str, str] = {}
            for label, id_val in labels.items():
                if isinstance(id_val, str):
                    inner[label] = id_val
            result[kind] = inner
    return result


def _parse_enum_domains(
    raw: object,
) -> Mapping[str, Mapping[str, tuple[str, ...]]]:
    """Parse the optional enum_domains block into a nested mapping.

    Each option is a value object (`{"value": ..., "description"?: ...}`,
    contract § Closed-domain registry); this view extracts the allowed value
    strings in declaration order, sharing its parse floor with
    `parse_enum_domains_glossed` (`Documentation.enum_options`'s source) so
    the two views can never disagree on the declared value set. The optional
    per-value gloss is not surfaced here — a consumer that needs it reads
    `Sidecar.documentation().enum_options`.

    Args:
        raw: The raw enum_domains value from the sidecar.

    Returns:
        A nested {kind: {property: (option, ...)}} mapping, empty when absent.
    """
    glossed = parse_enum_domains_glossed(raw)
    return {
        kind: {
            prop: tuple(value for value, _ in pairs) for prop, pairs in props.items()
        }
        for kind, props in glossed.items()
    }


@dataclass(frozen=True)
class SeriesCensus:
    """Row and distinct-record counts for one (kind, property) history series."""

    rows: int
    records: int


@dataclass(frozen=True)
class BranchCensus:
    """One branch's row counts, from the sidecar's optional `row_census` block.

    Counts of emitted rows and of distinct record identities — never an aggregate
    over values. Advisory: no conformance check ranges over the block, so every
    consumer reads it as evidence and must carry a path for its absence.
    """

    table_rows: Mapping[str, int]
    history_series: Mapping[str, Mapping[str, SeriesCensus]]


def _parse_count_map(raw: object) -> dict[str, int]:
    """Parse a {name: row_count} census object, dropping non-count entries.

    Args:
        raw: The raw count-map value from the sidecar.

    Returns:
        A {name: count} mapping, empty when absent or malformed.
    """
    if not isinstance(raw, dict):
        return {}
    return {
        name: count
        for name, count in raw.items()
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0
    }


def _parse_history_series(raw: object) -> dict[str, dict[str, SeriesCensus]]:
    """Parse the census's history_series sub-block.

    Args:
        raw: The raw history_series value from the sidecar.

    Returns:
        A nested {kind: {property: SeriesCensus}} mapping, empty when absent. A
        series is enumerated only when observed, so absence means zero rows.
    """
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict[str, SeriesCensus]] = {}
    for kind, props in raw.items():
        if not isinstance(props, dict):
            continue
        inner: dict[str, SeriesCensus] = {}
        for prop, counts in props.items():
            if not isinstance(counts, dict):
                continue
            rows = counts.get("rows")
            records = counts.get("records")
            if (
                isinstance(rows, int)
                and not isinstance(rows, bool)
                and isinstance(records, int)
                and not isinstance(records, bool)
            ):
                inner[prop] = SeriesCensus(rows=rows, records=records)
        result[kind] = inner
    return result


def _parse_row_census(raw: object, fork_path: str) -> BranchCensus | None:
    """Parse the optional row_census block for one branch.

    Args:
        raw: The raw row_census value from the sidecar.
        fork_path: The branch whose census to read — the emit's single branch
            (a sanitised emit carries exactly one; C8 asserts it).

    Returns:
        The BranchCensus for fork_path, or None when the block is absent or
        carries no entry for this branch. Absence is the block's declared
        optional posture, never an error.
    """
    if not isinstance(raw, dict):
        return None
    branch = raw.get(fork_path)
    if not isinstance(branch, dict):
        return None
    return BranchCensus(
        table_rows=_parse_count_map(branch.get("table_rows")),
        history_series=_parse_history_series(branch.get("history_series")),
    )


@dataclass(frozen=True)
class OrphanKey:
    """The keys a corrupt run recorded for one id it orphaned (design doc
    `docs/architecture/corrupters.md` § Orphan keys).

    Attributes:
        kind: The target kind (`record_kind` of its records table).
        record_id: The orphaned id: a deleted record's id, a dangle sentinel, a
            misspelt id, or the id a rewritten history value names.
        record_index: The deleted record's own index (least over removed
            copies), the dangle's `-(n+1)`, or a slip of the index of the
            record the changed id named before (the kind's next free index when
            it named none).
        presentation_id: The deleted record's own `presentation_id` (least
            non-NULL over removed copies), the dangle's minted key, or a slip
            of the key of the record the changed id named before; an int
            when the kind's `presentation_id` type is an integer type, else a
            str (verbatim for VARCHAR, DuckDB's `CAST(... AS VARCHAR)` text for
            any other scalar type); None when the kind carries no
            `presentation_id`, the record's own was NULL, or no key could be
            made.
    """

    kind: str
    record_id: str
    record_index: int
    presentation_id: str | int | None


@dataclass(frozen=True)
class CorruptionMark:
    """One corrupt run that produced this bundle, as base.json's forge_corruption
    records it."""

    code_version: str
    """The forge package version of that run; equal to its defects.json code_version."""
    config_fingerprint: str
    """Equal to that run's defects.json config_fingerprint."""
    orphan_keys: tuple[OrphanKey, ...] | None
    """The keys that run recorded, in the entry's list order. None when the
    entry carries no `orphan_keys` member (a run by a forge that recorded
    none); () when the run orphaned nothing. The distinction is kept so a
    chained run carries an older entry unchanged."""


_ORPHAN_KEY_MEMBERS: frozenset[str] = frozenset(
    {"kind", "record_id", "record_index", "presentation_id"}
)
"""The members an orphan-key object may carry; any other refuses."""


def _parse_orphan_key(
    raw: object, presentation_types: Mapping[str, str | None], where: str
) -> OrphanKey:
    """Parse one object of an entry's `orphan_keys` list, strictly.

    Args:
        raw: The list element.
        presentation_types: Every records kind mapped to its `presentation_id`
            column type, or None when its records table carries none.
        where: The entry and list position, for the message.

    Returns:
        The parsed key.

    Raises:
        SidecarStructureError: The element is not an object, carries an
            unknown member, lacks a string kind / record_id or an int
            record_index, names an undeclared kind, or carries a
            presentation_id the kind's type does not admit.
    """
    if not isinstance(raw, dict):
        raise SidecarStructureError(f"{where} is not an object")
    unknown = sorted(set(raw) - _ORPHAN_KEY_MEMBERS)
    if unknown:
        raise SidecarStructureError(f"{where} carries unknown members {unknown}")
    kind = _floor_str(raw, "kind", where)
    record_id = _floor_str(raw, "record_id", where)
    record_index = _floor_int(raw, "record_index", where)
    if kind not in presentation_types:
        raise SidecarStructureError(
            f"{where} names kind '{kind}', which has no records table"
        )
    if "presentation_id" not in raw:
        return OrphanKey(kind, record_id, record_index, None)
    presentation_type = presentation_types[kind]
    if presentation_type is None:
        raise SidecarStructureError(
            f"{where} carries presentation_id, but records__{kind} has no"
            " presentation_id column"
        )
    presentation_id = raw["presentation_id"]
    if is_integer_type(presentation_type):
        if not _is_plain_int(presentation_id):
            raise SidecarStructureError(
                f"{where} presentation_id is not an integer"
                f" (records__{kind}.presentation_id is {presentation_type})"
            )
    elif not isinstance(presentation_id, str):
        raise SidecarStructureError(
            f"{where} presentation_id is not a string"
            f" (records__{kind}.presentation_id is {presentation_type})"
        )
    return OrphanKey(kind, record_id, record_index, cast("str | int", presentation_id))


def _parse_orphan_keys(
    entry: Mapping[str, object],
    presentation_types: Mapping[str, str | None],
    where: str,
) -> tuple[OrphanKey, ...] | None:
    """Parse one forge_corruption entry's optional `orphan_keys` member.

    Args:
        entry: The entry object.
        presentation_types: As `_parse_orphan_key`.
        where: The entry, for the message.

    Returns:
        The keys in list order; None when the entry carries no member.

    Raises:
        SidecarStructureError: The member is not a list, or an element
            refuses (`_parse_orphan_key`).
    """
    if "orphan_keys" not in entry:
        return None
    raw = entry["orphan_keys"]
    if not isinstance(raw, list):
        raise SidecarStructureError(f"{where} member 'orphan_keys' is not a list")
    return tuple(
        _parse_orphan_key(item, presentation_types, f"{where} orphan_keys[{position}]")
        for position, item in enumerate(raw)
    )


def _check_orphan_conflicts(marks: tuple[CorruptionMark, ...]) -> None:
    """Refuse two orphan keys, in one entry or in two, recording one
    (kind, record_id) with different keys; an identical repeat is accepted.

    Args:
        marks: The parsed marks, oldest first.

    Raises:
        SidecarStructureError: Naming the entry index of the later key.
    """
    seen: dict[tuple[str, str], OrphanKey] = {}
    for index, mark in enumerate(marks):
        for key in mark.orphan_keys or ():
            earlier = seen.setdefault((key.kind, key.record_id), key)
            if earlier != key:
                raise SidecarStructureError(
                    f"forge_corruption entry {index} orphan_keys records kind"
                    f" '{key.kind}' id '{key.record_id}' with keys"
                    f" (record_index {key.record_index}, presentation_id"
                    f" {key.presentation_id!r}), conflicting with an earlier"
                    f" record of (record_index {earlier.record_index},"
                    f" presentation_id {earlier.presentation_id!r})"
                )


def _parse_forge_corruption(
    sidecar_raw: Mapping[str, object],
    presentation_types: Mapping[str, str | None],
) -> tuple[CorruptionMark, ...]:
    """Parse the forge_corruption member, `orphan_keys` included.

    Args:
        sidecar_raw: The whole parsed base.json mapping.
        presentation_types: Every records kind the sidecar declares, mapped to
            its records table's `presentation_id` column type, or None when the
            table carries no `presentation_id`.

    Returns:
        The marks in list order (oldest first); empty when the member is
        absent. An entry's members other than code_version, config_fingerprint
        and orphan_keys are ignored.

    Raises:
        SidecarStructureError: The member is not a list; an entry is not an
            object or lacks a string code_version / config_fingerprint; an
            entry's orphan_keys is present but not a list; an orphan key is not
            an object, carries a member other than kind, record_id,
            record_index and presentation_id, lacks kind / record_id (strings)
            or record_index (an int, never a bool), names a kind not in
            `presentation_types`, carries presentation_id for a kind whose type
            is None, or carries a presentation_id that is not an int (never a
            bool) for an integer type or not a str otherwise; or two orphan
            keys, in one entry or in two, record one (kind, record_id) with
            different keys (identical repeats are accepted). Each message
            names the entry index.
    """
    if "forge_corruption" not in sidecar_raw:
        return ()
    raw = sidecar_raw["forge_corruption"]
    if not isinstance(raw, list):
        raise SidecarStructureError("forge_corruption is not a list")
    marks: list[CorruptionMark] = []
    for index, entry in enumerate(raw):
        where = f"forge_corruption entry {index}"
        if not isinstance(entry, dict):
            raise SidecarStructureError(f"{where} is not an object")
        marks.append(
            CorruptionMark(
                code_version=_floor_str(entry, "code_version", where),
                config_fingerprint=_floor_str(entry, "config_fingerprint", where),
                orphan_keys=_parse_orphan_keys(entry, presentation_types, where),
            )
        )
    parsed = tuple(marks)
    _check_orphan_conflicts(parsed)
    return parsed


@dataclass(frozen=True)
class Gaps:
    """A digit-rendered minting declaration's seeded-gap policy, verbatim from
    the sidecar.

    Present on a KeySpace iff the declaration declared a gap policy (contract
    § The presentation_keys block); digit-rendered classes only. `rate` is the
    per-step probability that a gap precedes the next value; `max` the largest
    gap size. The parameters are declarations from one producer configuration,
    not measurements.
    """

    rate: float
    max: int


@dataclass(frozen=True)
class KeySpace:
    """A minting declaration's key-space identity, verbatim from the sidecar.

    `space_class` carries the sidecar field `class` (a Python keyword).
    `prefix`, `width`, and `start` are present iff the class is digit-rendered
    ('counter' / 'record_index'); `gaps` additionally requires the declaration
    to have declared a gap policy — the contract's presence rules, mirrored as
    None-ness rather than sentinel values. `start` is the base of the minted
    series (the contract writes 1 when the declaration declared none).
    """

    space_class: Literal["counter", "record_index", "uuid", "record_id"]
    prefix: str | None
    width: int | None
    start: int | None
    gaps: Gaps | None


@dataclass(frozen=True)
class KeyClaim:
    """The `key` claim of one kind's `presentation_keys` entry.

    All claims range over the kind's `presentation_id` cells, which the
    contract declares total non-NULL.

    Attributes:
        unique_within: "emit" or "branch", verbatim.
        branch_stable: The declared branch-stability claim.
        slice_stable: The declared slice-stability claim.
        key_space: The declaration's key-space identity.
    """

    unique_within: str
    branch_stable: bool
    slice_stable: bool
    key_space: KeySpace


@dataclass(frozen=True)
class PresentationKeys:
    """Typed view of the sidecar `presentation_keys` block.

    Verbatim carry of the flat per-kind key-claim block: one `KeyClaim` per
    kind whose records table carries `presentation_id`. Constructed only from
    a coherent block — `Sidecar.presentation_keys()` raises rather than yield
    an incoherent view. Built from the sidecar; never re-exported from a
    producer type.
    """

    _claims: Mapping[str, KeyClaim]

    def kinds(self) -> tuple[str, ...]:
        """Kinds carrying a presentation_id claim.

        Returns:
            Kind names in the block's (lexicographic) order.
        """
        return tuple(self._claims.keys())

    def key(self, kind: str) -> KeyClaim:
        """The claim of one kind's minting declaration.

        Args:
            kind: A kind in `kinds()`.

        Returns:
            The kind's claim, verbatim.

        Raises:
            KeyError: `kind` carries no presentation_id claim.
        """
        return self._claims[kind]


_KEY_SPACE_CLASSES: frozenset[str] = frozenset(
    {"counter", "record_index", "uuid", "record_id"}
)
_DIGIT_RENDERED_CLASSES: frozenset[str] = frozenset({"counter", "record_index"})

#: Scalars `key_space.class` determines: (unique_within, branch_stable,
#: slice_stable) — the contract's scalar–key-space coupling.
_EXPECTED_SCALARS: Mapping[str, tuple[str, bool, bool]] = {
    "counter": ("emit", False, False),
    "record_index": ("branch", False, True),
    "uuid": ("branch", True, True),
    "record_id": ("branch", True, True),
}

#: The members every `key` claim carries (clause: entry shape).
_KEY_CLAIM_MEMBERS: tuple[str, ...] = (
    "unique_within",
    "branch_stable",
    "slice_stable",
    "key_space",
)


def _is_plain_int(value: object) -> bool:
    """Whether `value` is an int that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_gaps(raw: object, context: str) -> Gaps:
    """Parse and validate one `key_space.gaps` object.

    Args:
        raw: The raw `gaps` value.
        context: A description of the enclosing entry, for error messages.

    Returns:
        The parsed Gaps, `rate` always a float.

    Raises:
        PresentationKeysInvalidError: `raw` is not an object carrying exactly
            `rate` (a non-bool number) and `max` (a non-bool integer).
    """
    if not isinstance(raw, Mapping) or set(raw) != {"rate", "max"}:
        raise PresentationKeysInvalidError(
            f"{context}: key_space.gaps must be an object carrying exactly "
            "rate and max (clause: key-space shape)"
        )
    rate_raw = raw["rate"]
    max_raw = raw["max"]
    if (
        not isinstance(rate_raw, (int, float))
        or isinstance(rate_raw, bool)
        or not _is_plain_int(max_raw)
    ):
        raise PresentationKeysInvalidError(
            f"{context}: key_space.gaps.rate/max must be a number/integer "
            "(clause: key-space shape)"
        )
    return Gaps(rate=float(rate_raw), max=cast(int, max_raw))


def _parse_key_space(raw: object, context: str) -> KeySpace:
    """Parse and validate one `key_space` object (clause: key-space shape).

    Args:
        raw: The raw `key_space` value.
        context: A description of the enclosing entry, for error messages.

    Returns:
        The parsed KeySpace.

    Raises:
        PresentationKeysInvalidError: `raw` is not an object, `class` is
            outside the four-member enum, `prefix`/`width`/`start` presence
            disagrees with whether `class` is digit-rendered, `start` is not a
            non-negative integer, or `gaps` is present on a non-digit-rendered
            class or malformed.
    """
    if not isinstance(raw, Mapping):
        raise PresentationKeysInvalidError(
            f"{context}: key_space is not an object (clause: key-space shape)"
        )
    space_class_raw = raw.get("class")
    if space_class_raw not in _KEY_SPACE_CLASSES:
        raise PresentationKeysInvalidError(
            f"{context}: key_space.class {space_class_raw!r} is not one of "
            f"{sorted(_KEY_SPACE_CLASSES)} (clause: key-space shape)"
        )
    space_class = cast(
        Literal["counter", "record_index", "uuid", "record_id"], space_class_raw
    )
    digit_rendered = space_class in _DIGIT_RENDERED_CLASSES
    if any(
        digit_rendered != (member in raw) for member in ("prefix", "width", "start")
    ):
        raise PresentationKeysInvalidError(
            f"{context}: key_space.class {space_class!r} prefix/width/start "
            f"presence must match digit-rendered={digit_rendered} "
            "(clause: key-space shape)"
        )
    if not digit_rendered:
        if "gaps" in raw:
            raise PresentationKeysInvalidError(
                f"{context}: key_space.class {space_class!r} must not carry "
                "gaps (clause: key-space shape)"
            )
        return KeySpace(
            space_class=space_class, prefix=None, width=None, start=None, gaps=None
        )
    prefix_raw = raw.get("prefix")
    width_raw = raw.get("width")
    start_raw = raw.get("start")
    if not isinstance(prefix_raw, str) or not _is_plain_int(width_raw):
        raise PresentationKeysInvalidError(
            f"{context}: key_space.prefix/width must be a string/integer "
            "(clause: key-space shape)"
        )
    if not _is_plain_int(start_raw) or cast(int, start_raw) < 0:
        raise PresentationKeysInvalidError(
            f"{context}: key_space.start must be a non-negative integer "
            "(clause: key-space shape)"
        )
    gaps = _parse_gaps(raw["gaps"], context) if "gaps" in raw else None
    return KeySpace(
        space_class=space_class,
        prefix=prefix_raw,
        width=cast(int, width_raw),
        start=cast(int, start_raw),
        gaps=gaps,
    )


def _parse_key_claim(kind: str, raw_entry: object) -> KeyClaim:
    """Parse and validate one kind's presentation_keys entry.

    Args:
        kind: The kind name, for error messages.
        raw_entry: The raw block entry for `kind`.

    Returns:
        The kind's parsed, coherent claim.

    Raises:
        PresentationKeysInvalidError: The entry is not exactly `{"key": …}`,
            the claim is not an object or misses (or mis-types) a scalar or
            `key_space` (clause: entry shape), the key space is malformed
            (clause: key-space shape), or the scalars disagree with
            `key_space.class` (clause: scalar–key-space coupling).
    """
    context = f"kind '{kind}'"
    if not isinstance(raw_entry, Mapping) or set(raw_entry) != {"key"}:
        raise PresentationKeysInvalidError(
            f'{context}: entry must be exactly {{"key": ...}} (clause: entry shape)'
        )
    raw_claim = raw_entry["key"]
    if not isinstance(raw_claim, Mapping):
        raise PresentationKeysInvalidError(
            f"{context}: key claim is not an object (clause: entry shape)"
        )
    missing = [member for member in _KEY_CLAIM_MEMBERS if member not in raw_claim]
    if missing:
        raise PresentationKeysInvalidError(
            f"{context}: key claim is missing {missing} (clause: entry shape)"
        )
    unique_within_raw = raw_claim["unique_within"]
    branch_stable_raw = raw_claim["branch_stable"]
    slice_stable_raw = raw_claim["slice_stable"]
    if (
        unique_within_raw not in ("emit", "branch")
        or not isinstance(branch_stable_raw, bool)
        or not isinstance(slice_stable_raw, bool)
    ):
        raise PresentationKeysInvalidError(
            f"{context}: unique_within/branch_stable/slice_stable mistyped "
            "(clause: entry shape)"
        )
    key_space = _parse_key_space(raw_claim["key_space"], context)
    actual = (unique_within_raw, branch_stable_raw, slice_stable_raw)
    expected = _EXPECTED_SCALARS[key_space.space_class]
    if actual != expected:
        raise PresentationKeysInvalidError(
            f"{context}: scalars {actual} inconsistent with key_space.class "
            f"{key_space.space_class!r} (expected {expected}) "
            "(clause: scalar-key-space coupling)"
        )
    return KeyClaim(
        unique_within=cast(str, unique_within_raw),
        branch_stable=branch_stable_raw,
        slice_stable=slice_stable_raw,
        key_space=key_space,
    )


def _presentation_types(tables: tuple[TableSpec, ...]) -> dict[str, str | None]:
    """Every records kind mapped to its records table's `presentation_id`
    column type, or None when the table carries no `presentation_id`."""
    types: dict[str, str | None] = {}
    for table in tables:
        if table.category != "records" or table.record_kind is None:
            continue
        types[table.record_kind] = presentation_id_type(table)
    return types


def _presentation_id_kinds(tables: tuple[TableSpec, ...]) -> frozenset[str]:
    """The kinds whose `records__<kind>` table carries a `presentation_id` column."""
    return frozenset(
        kind
        for kind, presentation_type in _presentation_types(tables).items()
        if presentation_type is not None
    )


def _build_presentation_keys(
    raw_block: Mapping[str, object],
    tables: tuple[TableSpec, ...],
) -> PresentationKeys:
    """Strict-parse the sidecar `presentation_keys` block into a typed view.

    Args:
        raw_block: The raw `presentation_keys` mapping.
        tables: The sidecar's parsed tables, for the membership clause.

    Returns:
        The coherent typed view.

    Raises:
        PresentationKeysInvalidError: Any coherence clause is violated, naming
            the kind and the clause.
    """
    presentation_id_kinds = _presentation_id_kinds(tables)
    block_kinds = frozenset(raw_block.keys())

    extra_in_block = sorted(block_kinds - presentation_id_kinds)
    if extra_in_block:
        kind = extra_in_block[0]
        raise PresentationKeysInvalidError(
            f"kind '{kind}': presentation_keys entry present but "
            f"records__{kind} carries no presentation_id column "
            "(clause: kind membership)"
        )
    missing_from_block = sorted(presentation_id_kinds - block_kinds)
    if missing_from_block:
        kind = missing_from_block[0]
        raise PresentationKeysInvalidError(
            f"kind '{kind}': records__{kind} carries a presentation_id column "
            "but no presentation_keys entry (clause: kind membership)"
        )

    return PresentationKeys(
        _claims={
            kind: _parse_key_claim(kind, raw_entry)
            for kind, raw_entry in raw_block.items()
        }
    )


class Sidecar:
    """Typed, read-only view of a base-layer emit's base.json.

    Every table/column/branch question is answered from here, never from the spec.
    """

    def __init__(
        self,
        raw: Mapping[str, object],
        base_format_version: int,
        branches: tuple[BranchEntry, ...],
        tables: tuple[TableSpec, ...],
        runtime: RuntimeAnchor | None,
        pinned_ids: Mapping[str, Mapping[str, str]],
        enum_domains: Mapping[str, Mapping[str, tuple[str, ...]]],
        types: Mapping[str, TypeEntry],
        lifecycles: Mapping[str, LifecycleEntry],
        engine_kinds: Mapping[str, EngineKindEntry],
        presentation_keys_raw: Mapping[str, object] | None,
        row_census: BranchCensus | None,
    ) -> None:
        """Construct from parsed parts.

        Args:
            types: Type name -> entry, in name order.
            lifecycles: Lifecycle name -> entry, in name order.
            engine_kinds: Engine kind name -> entry, in name order.
        """
        self._raw = raw
        self._base_format_version = base_format_version
        self._branches = branches
        self._tables = tables
        self._runtime = runtime
        self._pinned_ids = pinned_ids
        self._enum_domains = enum_domains
        self._types = types
        self._lifecycles = lifecycles
        self._engine_kinds = engine_kinds
        self._presentation_keys_raw = presentation_keys_raw
        self._row_census = row_census
        self._documentation: Documentation | None = None

    @classmethod
    def from_raw(cls, raw: Mapping[str, object]) -> "Sidecar":
        """Version-gate and structurally parse a parsed base.json mapping.

        Performs, in order: first, the version gate — base_format_version must be a
        present int (strict: isinstance(v, int) and not isinstance(v, bool)) equal to
        the imported SUPPORTED_BASE_FORMAT_VERSION. Second, the structural floor — the
        required, non-defaulted descriptor fields
        (TableSpec.{name,category,columns,rows}, ColumnSpec.{name,type},
        BranchEntry.{fork_path,parent,slice_at}) must be present and correctly typed,
        and so must the three registries (`types`, `lifecycles`, `engine_kinds`)
        to the design doc's floor table: each present and an object of objects,
        each entry carrying its floor members. An optional registry member that
        is present but mis-typed parses as absent; an enum-valued member is
        carried verbatim, never rejected or coerced (C1 sees an out-of-enum value).
        Gating precedes structural parse so a future unsupported-version sidecar
        fails with a clear version error, never an opaque structural one.

        Does NOT enforce schema patterns / enums / const / minItems /
        conditional-required — those are C1's job. record_kind and property are
        populated by presence alone (absent -> None); the
        category<->record_kind/property correspondence is left to C1/C3.
        A present-but-schema-invalid sidecar (empty columns array, a phantom
        column) parses successfully here and is diagnosed later by validate —
        this is the room the negative fixtures need. A table `category`
        outside the contract's closed set ("fixed", "records", "membership")
        is the one exception: it refuses at this floor with
        SidecarStructureError, not deferred to validate — see Raises.

        Args:
            raw: The parsed base.json object exactly as loaded from disk.

        Returns:
            A Sidecar exposing typed branches / tables / columns / runtime /
            pinned_ids / enum_domains and the raw mapping (Sidecar.raw, authoritative
            input for C1).

        Raises:
            UnsupportedBaseFormatVersionError: base_format_version is a present int
                other than SUPPORTED_BASE_FORMAT_VERSION; carries it as found_version.
                No auto-upgrade.
            SidecarStructureError: base_format_version absent or not a strict int (a
                JSON float like 3.0, a bool, a string, or null all route here), OR a
                required top-level / structural-floor field is absent or mis-typed
                (branches not a non-empty list, tables not a list, a table missing
                name/category/columns/rows, a columns element that is not an object or
                missing name/type, a branch missing fork_path/parent/slice_at), OR a
                table's `category` is a string outside the contract's closed set
                ("fixed", "records", "membership") — the same failure class as a
                missing or non-string category, OR a registry is absent or not
                an object, an entry is not an object, or an entry misses (or
                mis-types) a floor member — the message names registry, entry
                and member.
                `parent` must be PRESENT with a value that may be null (-> None); an
                absent parent key is below the floor.
        """
        version_raw = raw.get("base_format_version")

        if (
            version_raw is None
            or not isinstance(version_raw, int)
            or isinstance(version_raw, bool)
        ):
            raise SidecarStructureError(
                f"base_format_version must be a non-null integer; got {version_raw!r}"
            )

        if version_raw != SUPPORTED_BASE_FORMAT_VERSION:
            raise UnsupportedBaseFormatVersionError(found_version=version_raw)

        branches_raw = raw.get("branches")
        if not isinstance(branches_raw, list) or len(branches_raw) == 0:
            raise SidecarStructureError("branches must be a non-empty list")

        tables_raw = raw.get("tables")
        if not isinstance(tables_raw, list):
            raise SidecarStructureError("tables must be a list")

        branches = tuple(_parse_branch(b, idx) for idx, b in enumerate(branches_raw))
        tables = tuple(_parse_table(t, idx) for idx, t in enumerate(tables_raw))
        types = {
            name: _parse_type(name, entry)
            for name, entry in _floor_registry(raw, "types").items()
        }
        lifecycles = {
            name: _parse_lifecycle(name, entry)
            for name, entry in _floor_registry(raw, "lifecycles").items()
        }
        engine_kinds = {
            name: _parse_engine_kind(name, entry)
            for name, entry in _floor_registry(raw, "engine_kinds").items()
        }

        runtime = _parse_runtime(raw.get("runtime"))
        pinned_ids = _parse_pinned_ids(raw.get("pinned_ids"))
        enum_domains = _parse_enum_domains(raw.get("enum_domains"))
        presentation_keys_raw_untyped = raw.get("presentation_keys")
        presentation_keys_raw: Mapping[str, object] | None = (
            presentation_keys_raw_untyped
            if isinstance(presentation_keys_raw_untyped, dict)
            else None
        )

        return cls(
            raw=raw,
            base_format_version=version_raw,
            branches=branches,
            tables=tables,
            runtime=runtime,
            pinned_ids=pinned_ids,
            enum_domains=enum_domains,
            types=types,
            lifecycles=lifecycles,
            engine_kinds=engine_kinds,
            presentation_keys_raw=presentation_keys_raw,
            row_census=_parse_row_census(raw.get("row_census"), branches[0].fork_path),
        )

    @property
    def base_format_version(self) -> int:
        """The gated format version (always SUPPORTED_BASE_FORMAT_VERSION once open)."""
        return self._base_format_version

    @property
    def row_census(self) -> BranchCensus | None:
        """Row counts for the emit's single branch, or None when the emit carries none.

        The block is optional and advisory — no conformance check ranges over it —
        so a consumer reads it as evidence and must have a defined path for None.
        """
        return self._row_census

    @property
    def forge_corruption(self) -> tuple[CorruptionMark, ...]:
        """The bundle's forge_corruption entries, oldest first; empty when the
        member is absent. A bundle is marked when this is non-empty.

        Parsed from `raw` on each access, never at `from_raw`: `validate`,
        `corrupt`'s source gate and every export whose config names only present
        columns never parse it, as the contract asks of a reader meeting an
        unknown top-level member. The truncated tape's sidecar shares `raw`, so a
        windowed compile sees the same marks. An entry's members other than
        code_version, config_fingerprint and orphan_keys are ignored.

        Raises:
            SidecarStructureError: as `_parse_forge_corruption` (a malformed
                entry or orphan key, or a conflicting orphan key).
        """
        return _parse_forge_corruption(self._raw, _presentation_types(self._tables))

    @property
    def orphan_keys(self) -> Mapping[tuple[str, str], OrphanKey]:
        """Every orphan key the bundle's corrupt runs recorded, by
        (kind, record_id): the union over every forge_corruption entry's
        orphan_keys. Empty on an unmarked bundle, on a marked bundle whose runs
        orphaned nothing, and for entries without the member. Parsed on each
        access, as forge_corruption.

        Raises:
            SidecarStructureError: as `_parse_forge_corruption`.
        """
        return {
            (key.kind, key.record_id): key
            for mark in self.forge_corruption
            for key in mark.orphan_keys or ()
        }

    @property
    def raw(self) -> Mapping[str, object]:
        """The parsed base.json exactly as on disk. Authoritative input for C1."""
        return self._raw

    def branches(self) -> tuple[BranchEntry, ...]:
        """All branches, in the order the sidecar lists them.

        The producer writes them in branch tuple-lexicographic order; the reader
        preserves that order and does not re-sort.
        """
        return self._branches

    def runtime(self) -> RuntimeAnchor | None:
        """The wallclock anchor, or None when the scenario declared no runtime block."""
        return self._runtime

    def tables(self) -> tuple[TableSpec, ...]:
        """All tables, in DuckDB-catalog order."""
        return self._tables

    def table(self, name: str) -> TableSpec:
        """The table named `name`.

        Args:
            name: DuckDB table name.

        Returns:
            The matching TableSpec.

        Raises:
            TableNotFoundError: No table named `name` is declared in the sidecar.

        Note:
            A conformant sidecar never declares two tables with the same name
            (DuckDB cannot hold duplicates). If a non-conformant one does, the first
            match in sidecar order is returned, keeping the accessor deterministic;
            `columns(name)` resolves to that same first match.
        """
        for t in self._tables:
            if t.name == name:
                return t
        raise TableNotFoundError(f"no table named '{name}' in sidecar")

    def record_kinds(self) -> tuple[str, ...]:
        """Every kind with a declared `records__<kind>` table, sidecar table order.

        The shared sidecar-scan every exporter layer (dimensional, source,
        streaming) consults for the closed universe of record kinds — reads
        the structured `TableSpec.category` / `record_kind` fields, never the
        table name.

        Returns:
            Record kinds, in sidecar table-declaration order.
        """
        kinds: list[str] = []
        for table in self._tables:
            if table.category == "records":
                kind = table.record_kind
                assert kind is not None, "records table must declare record_kind"
                kinds.append(kind)
        return tuple(kinds)

    def membership_tables(self, owner_kind: str) -> tuple[TableSpec, ...]:
        """Every membership table entry whose `record_kind` is `owner_kind`, in
        sidecar order, selected by entry fields, never by name.

        Args:
            owner_kind: A kind name (a type or an engine kind).

        Returns:
            The entries; empty when the kind owns no collection or is unknown.
        """
        return tuple(
            table
            for table in self._tables
            if table.category == "membership" and table.record_kind == owner_kind
        )

    def membership_table(self, owner_kind: str, property_name: str) -> TableSpec:
        """The membership table entry for `(owner_kind, property_name)`.

        Args:
            owner_kind: The owning kind.
            property_name: The collection property (may contain `__`).

        Returns:
            The entry whose `category` is membership, `record_kind` is
            `owner_kind` and `property` is `property_name`.

        Raises:
            TableNotFoundError: No such entry.
        """
        for table in self.membership_tables(owner_kind):
            if table.property == property_name:
                return table
        raise TableNotFoundError(
            f"no membership table for ({owner_kind}, {property_name}) in sidecar"
        )

    def columns(self, table_name: str) -> tuple[ColumnSpec, ...]:
        """Columns of `table_name` in catalog order.

        Args:
            table_name: DuckDB table name.

        Returns:
            The table's columns in declared order.

        Raises:
            TableNotFoundError: No table named `table_name` is declared.
        """
        return self.table(table_name).columns

    def column(self, table_name: str, column_name: str) -> ColumnSpec:
        """The ColumnSpec named `column_name` on `table_name`.

        Args:
            table_name: DuckDB table name.
            column_name: Column name, including its prop__ prefix.

        Returns:
            The matching ColumnSpec.

        Raises:
            TableNotFoundError: No table named `table_name` is declared.
            ColumnNotFoundError: The table declares no column named `column_name`.
        """
        for col in self.columns(table_name):
            if col.name == column_name:
                return col
        raise ColumnNotFoundError(
            f"no column named '{column_name}' on table '{table_name}'"
        )

    def temporal_class(self, table_name: str, column_name: str) -> TemporalClass:
        """The declared point-in-time class of one value-carrying column.

        The single point where the sidecar's verbatim declared value narrows to a
        TemporalClass; every surface that needs a class (the genre predicate) resolves
        through it.

        Args:
            table_name: DuckDB table name.
            column_name: Column name, including its prop__ prefix.

        Returns:
            The column's declared TemporalClass.

        Raises:
            TableNotFoundError: No table named `table_name` is declared.
            ColumnNotFoundError: The table declares no column named `column_name`.
            TemporalClassUnavailableError: The column has no usable class. Three cases,
                distinguished in the message: the column carries neither temporal
                attribute (a structural, identity, or membership column — conformant;
                it has no temporal semantics to ask about); it declares
                history_tracked but no temporal_class (non-conformant, C13); or it
                declares a value outside the three-class enum (non-conformant — C13's
                enum clause, and C1, since the vendored schema enum-constrains the
                value). The non-conformant messages direct the caller to
                `fabulexa-forge validate`. No class is ever inferred.
        """
        col = self.column(table_name, column_name)
        qualified = f"{table_name}.{column_name}"
        if col.history_tracked is None and col.temporal_class is None:
            raise TemporalClassUnavailableError(
                f"{qualified} carries no temporal attributes; it has no "
                "point-in-time class to ask about"
            )
        if col.temporal_class is None:
            raise TemporalClassUnavailableError(
                f"{qualified} declares history_tracked but no temporal_class; "
                "the emit is non-conformant (C13). Run `fabulexa-forge validate`."
            )
        if col.temporal_class not in _TEMPORAL_CLASSES:
            raise TemporalClassUnavailableError(
                f"{qualified} declares temporal_class {col.temporal_class!r}, "
                "outside the constant/tracked/slice_only enum; the emit is "
                "non-conformant (C13). Run `fabulexa-forge validate`."
            )
        return cast(TemporalClass, col.temporal_class)

    def history_tracked_available(self) -> bool:
        """Whether this emit carries the per-column history_tracked flag.

        Returns:
            True iff at least one column declares history_tracked (the flag is
            all-or-none per emit, so presence on any column implies presence on
            all). False for an emit that predates the flag; consumers then fall
            back to history-table inference.
        """
        return any(
            col.history_tracked is not None
            for table in self._tables
            for col in table.columns
        )

    def pinned_ids(self) -> Mapping[str, Mapping[str, str]]:
        """The pin surface {kind: {label: id}}; an empty mapping when absent."""
        return self._pinned_ids

    def enum_domains(self) -> Mapping[str, Mapping[str, tuple[str, ...]]]:
        """Closed-domain registry {kind: {property: (option, ...)}}; empty if absent."""
        return self._enum_domains

    def types(self) -> Mapping[str, TypeEntry]:
        """
        Every declared type, by name.

        Returns:
            Type name -> entry, in name order. Includes types whose records
            table has no rows.
        """
        return self._types

    def lifecycles(self) -> Mapping[str, LifecycleEntry]:
        """
        Every declared lifecycle, by name.

        Returns:
            Lifecycle name -> entry, in name order; empty when the scenario
            declares none.
        """
        return self._lifecycles

    def engine_kinds(self) -> Mapping[str, EngineKindEntry]:
        """
        Every engine kind with a records table in this emit.

        Returns:
            Kind name -> entry, in name order; empty when the emit carries none.
        """
        return self._engine_kinds

    def role_of(self, kind: str) -> Role:
        """
        The warehouse role of a kind's rows.

        Reads `types[kind].role` for a type and `engine_kinds[kind].role` for an
        engine kind — the one narrowing point for a declared role. A name in
        both registries answers the `types` role (C3 fails such an emit).

        Args:
            kind: A type name or engine kind name.

        Returns:
            "dimension" or "fact".

        Raises:
            KeyError: `kind` is in neither registry.
            RegistryValueError: The declared role is outside the enum; the
                message names the kind and value and points at
                `fabulexa-forge validate`.
        """
        if kind in self._types:
            role = self._types[kind].role
        elif kind in self._engine_kinds:
            role = self._engine_kinds[kind].role
        else:
            raise KeyError(f"kind '{kind}' is in neither types nor engine_kinds")
        if role not in _ROLES:
            raise RegistryValueError(
                f"kind '{kind}' declares role {role!r}, outside the "
                "dimension/fact enum; the emit is non-conformant. "
                "Run `fabulexa-forge validate`."
            )
        return cast(Role, role)

    def presentation_keys(self) -> PresentationKeys | None:
        """The sidecar `presentation_keys` block as a typed view.

        Verbatim carry; nothing inferred. The parse is strict: no conformance
        check owns this block's coherence rules, and a mended block would feed
        wrong keys to consumers, so an incoherent present block refuses rather
        than degrades.

        Returns:
            The typed view, or None when the sidecar carries no
            `presentation_keys` key ("no claims").

        Raises:
            PresentationKeysInvalidError: The block is present and violates a
                coherence clause (kind membership, entry shape, scalar–key-space
                coupling, key-space shape) — the message names the kind and
                the clause.
        """
        if self._presentation_keys_raw is None:
            return None
        return _build_presentation_keys(self._presentation_keys_raw, self._tables)

    def documentation(self) -> Documentation:
        """The emit's documentation view.

        Lazy: constructed on first call and cached. Never raises on
        construction — documentation has no consistency rules; identifier
        errors surface per query.

        Returns:
            The Documentation view over this sidecar.
        """
        if self._documentation is None:
            self._documentation = Documentation(self)
        return self._documentation


def membership_reference_fields(table: TableSpec) -> tuple[str, ...]:
    """The reference fields of a membership table, in column order.

    A field `<f>` is a `member__<f>__kind` column carrying `references_kinds`
    whose `member__<f>__id` sibling is present.

    Args:
        table: A membership table entry.

    Returns:
        The field names `<f>`.
    """
    names = {col.name for col in table.columns}
    fields: list[str] = []
    for col in table.columns:
        if col.references_kinds is None:
            continue
        if not (col.name.startswith("member__") and col.name.endswith("__kind")):
            continue
        field = col.name.removeprefix("member__").removesuffix("__kind")
        if f"member__{field}__id" in names:
            fields.append(field)
    return tuple(fields)

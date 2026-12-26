"""The one fixture-emit authority for test code.

Every fixture emit in the test tree — `base.json` and `run.duckdb` together —
is written through `write_emit`, from type, lifecycle and engine-kind
declarations plus rows named by column. The builder derives shape, never
values: column lists in the contract's schema order, the `types` /
`lifecycles` / `engine_kinds` registries, each lifecycle's state domain, DDL,
table order and row counts are derived; every row value is the caller's.

The module is independent of the package under test: it imports only
`SUPPORTED_BASE_FORMAT_VERSION` from `fabulexa_forge`, loads the vendored
schema from `contract/` itself, and derives schema order from its own reading
of `contract/base-format.md`, so a positive fixture passing conformance is two
independent readings of the contract agreeing. A negative fixture is a
consistent declaration plus one named `Defect`.
"""

from __future__ import annotations

import copy
import functools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import duckdb
import jsonschema

from _support.conformance_sweep import record_written_emit
from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

UNSUPPORTED_VERSION_SENTINEL = 99
"""The never-valid stand-in every version-gate negative fixture uses.

Never a neighbouring real version — a value the vendored contract has never
defined and never will, so a version-gate test can never be confused with a
future-version compatibility test.
"""

TemporalClass = Literal["constant", "tracked", "slice_only"]
"""The contract's point-in-time classes — the builder's own, never the reader's."""

_CONTRACT_DIR = Path(__file__).resolve().parents[2] / "contract"
_SCHEMA_PATH = _CONTRACT_DIR / "base-format.schema.json"
_SPEC_PATH = _CONTRACT_DIR / "base-format.md"

_ENGINE_KINDS_SENTENCE = re.compile(r"The engine kinds an emit can carry are ([^;.]+)")
"""The contract's closed engine-kind list (§ Engine kinds), up to its `;`."""

_AUTHOR_NAME = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)*")
"""The contract's author-name pattern (§ Engine-written columns)."""

_IDENTITY_NAMES = frozenset(
    {"fork_path", "record_id", "record_index", "origin", "origin_number", "join_index"}
)
_IDENTITY_PREFIXES = ("ref_kind__", "ref_index__")

_RESERVED_EXTRA = frozenset(
    {
        "base_format_version",
        "surface",
        "branches",
        "tables",
        "types",
        "lifecycles",
        "engine_kinds",
    }
)
"""Top-level members the builder derives or takes as its own argument."""

_ROLE_COLLECTIONS = ("roles__bound", "roles__output")
"""The collections holding a type's role bindings, in schema order."""

_ROLE_ELEMENTS: tuple[tuple[str, str], ...] = (
    ("elem__lifecycle", "VARCHAR"),
    ("elem__run", "BIGINT"),
    ("elem__role_name", "VARCHAR"),
    ("member__bound__kind", "VARCHAR"),
    ("member__bound__id", "VARCHAR"),
)
"""The element columns C12 and C18 read on every role collection."""

_DECISION_BINDINGS = "membership__engine__decision__bindings"
"""The table holding the bindings a decision fixed."""

_INSERT_BATCH_ROWS = 256
"""Rows per multi-row `INSERT ... VALUES` statement in `_write_database`."""

_DEFAULT_BRANCHES: tuple[dict[str, object], ...] = (
    {
        "fork_path": "trunk",
        "parent": None,
        "forked_at": None,
        "slice_at": 0,
        "replication": "",
    },
)

_HISTORY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("fork_path", "VARCHAR"),
    ("kind", "VARCHAR"),
    ("record_id", "VARCHAR"),
    ("property", "VARCHAR"),
    ("sim_time", "BIGINT"),
    ("value", "VARCHAR"),
)

_RECORDS_LEAD: tuple[tuple[str, str], ...] = (
    ("fork_path", "VARCHAR"),
    ("record_id", "VARCHAR"),
)
_RECORDS_TAIL: tuple[tuple[str, str], ...] = (
    ("created_sim_time", "BIGINT"),
    ("active", "BOOLEAN"),
    ("deactivated_at", "BIGINT"),
    ("last_mutation_sim_time", "BIGINT"),
    ("record_index", "BIGINT"),
    ("origin", "VARCHAR"),
    ("origin_number", "BIGINT"),
)
"""The records prefix around the optional `presentation_id` slot."""

_MEMBERSHIP_PREFIX: tuple[tuple[str, str], ...] = (
    ("fork_path", "VARCHAR"),
    ("record_id", "VARCHAR"),
    ("joined_sim_time", "BIGINT"),
    ("left_sim_time", "BIGINT"),
    ("join_index", "BIGINT"),
)


def _check_temporal_pair(
    label: str, history_tracked: bool, temporal_class: TemporalClass
) -> None:
    """Refuse a temporal pair breaking the contract's implications.

    Args:
        label: The column or property named in the message.
        history_tracked: The SCD flag.
        temporal_class: The point-in-time class.

    Raises:
        ValueError: 'tracked' with history_tracked False, or 'slice_only' with
            history_tracked True.
    """
    if temporal_class == "tracked" and not history_tracked:
        raise ValueError(
            f"{label}: temporal_class 'tracked' requires history_tracked=True"
        )
    if temporal_class == "slice_only" and history_tracked:
        raise ValueError(
            f"{label}: temporal_class 'slice_only' requires history_tracked=False"
        )


def prop_column(
    name: str,
    type: str,
    *,
    history_tracked: bool,
    temporal_class: TemporalClass,
    references: str | None = None,
    description: str | None = None,
    unit: str | None = None,
    time: Literal["instant", "duration"] | None = None,
    min: float | int | None = None,
    max: float | int | None = None,
    immutable: Literal[True] | None = None,
    required: Literal[True] | None = None,
    may_be_emptied: Literal[True] | None = None,
    extra_data: Literal[True] | None = None,
) -> dict[str, object]:
    """Build one value-carrying sidecar column.

    The sole constructor for a prop__ column across every fixture builder. Both
    temporal attributes are required and passed together, because the contract
    pairs them: a column carries history_tracked iff it carries temporal_class.

    The constructor builds only conformant columns — temporal_class is typed to
    the enum, and the contract's implication clauses are validated: 'tracked'
    requires history_tracked True, 'slice_only' requires history_tracked False,
    and may_be_emptied requires class 'tracked' and no required. A negative
    variant that breaks the pairing, the enum, or an implication mutates the
    returned dict; a defect is never expressible through the constructor. The
    optional attributes are emitted into the column dict iff not None; the four
    flags are typed Literal[True] — the schema never renders them false.

    Args:
        name: Column name, including its prop__ prefix.
        type: DuckDB type literal.
        history_tracked: The column's SCD class (True = type-2, False = type-1).
        temporal_class: The column's point-in-time contract.
        references: The record kind this column's value equality-joins against,
            when the column is a foreign-key projection. Omitted when None.
        description: The property's business meaning. Omitted when None.
        unit: The property's unit of measure. Omitted when None.
        time: What a time's nanoseconds measure; the contract wants `unit="ns"`
            beside it. Omitted when None.
        min: The property's inclusive numeric floor. Omitted when None.
        max: The property's inclusive numeric ceiling. Omitted when None.
        immutable: True iff the schema declares the property immutable.
            Omitted when None.
        required: True iff the schema declares the property required.
            Omitted when None.
        may_be_emptied: True iff the run may empty the property after it was
            filled. Omitted when None.
        extra_data: True iff the schema declares the property extra_data.
            Omitted when None.

    Returns:
        A column dict suitable for a table's `columns` list.

    Raises:
        ValueError: temporal_class 'tracked' with history_tracked False,
            'slice_only' with history_tracked True, or may_be_emptied with
            required or on a column whose class is not 'tracked'.
    """
    _check_temporal_pair(f"prop_column {name!r}", history_tracked, temporal_class)
    if may_be_emptied and (required or temporal_class != "tracked"):
        raise ValueError(
            f"prop_column {name!r}: may_be_emptied stands only on a tracked "
            "column that is not required"
        )
    column: dict[str, object] = {
        "name": name,
        "type": type,
        "history_tracked": history_tracked,
        "temporal_class": temporal_class,
    }
    optional: dict[str, object | None] = {
        "references": references,
        "description": description,
        "unit": unit,
        "time": time,
        "min": min,
        "max": max,
        "immutable": immutable,
        "required": required,
        "may_be_emptied": may_be_emptied,
        "extra_data": extra_data,
    }
    column.update({key: value for key, value in optional.items() if value is not None})
    return column


def identity_column(name: str, duckdb_type: str) -> dict[str, object]:
    """Build one identity-column sidecar entry.

    Sibling of `prop_column`: the sole constructor for identity fixture
    entries. The identity names are the builder's own reading of the contract:
    `fork_path`, `record_id`, `record_index`, `origin`, `origin_number`,
    membership `join_index`, `ref_kind__<name>` and `ref_index__<name>`. Emits
    a bare `{"name", "type"}` entry — a temporal attribute or `references`
    annotation on an identity column is inexpressible through it; negative
    variants mutate the returned dict.

    Args:
        name: The column name; must be one of the identity names.
        duckdb_type: The DuckDB type literal.

    Returns:
        The sidecar column entry dict.

    Raises:
        ValueError: `name` is not an identity name.
    """
    if name not in _IDENTITY_NAMES and not name.startswith(_IDENTITY_PREFIXES):
        raise ValueError(f"identity_column {name!r}: not an identity column name")
    return {"name": name, "type": duckdb_type}


def enum_options(*values: str) -> list[dict[str, object]]:
    """Build one enum_domains option list from its allowed value strings.

    The sole constructor for an `enum_domains` option array across every
    fixture builder — the contract shapes each option as a value object
    (`{"value": ...}`, optional `description`), and this helper is the one
    place the test tree knows that shape. A fixture needing a per-value gloss
    appends `"description"` to the returned entries; a shape-defective
    negative fixture mutates the result.

    Args:
        values: The allowed option strings, in declaration order.

    Returns:
        The option list for one `enum_domains[<kind>][<property>]` entry.
    """
    return [{"value": value} for value in values]


KeySpaceClass = Literal["counter", "record_index", "uuid", "record_id"]
"""The contract's key-space identity classes."""

_DIGIT_RENDERED_CLASSES = frozenset({"counter", "record_index"})
"""The key-space classes that render digits (prefix/width/start participate)."""


def key_space(
    space_class: KeySpaceClass,
    *,
    prefix: str | None = None,
    width: int | None = None,
    start: int | None = None,
    gaps: tuple[float, int] | None = None,
) -> dict[str, object]:
    """Build one conformant key_space object for a fixture sidecar.

    The sole constructor for a key-space entry across every fixture builder —
    the one place the test tree knows the contract's presence rules. A
    digit-rendered class ('counter' / 'record_index') requires prefix, width,
    AND start together (the contract's uniform-participation rule, required
    explicitly like prop_column's temporal pair — no silent default start);
    gaps is optional and digit-rendered-only, rendered as
    {"rate": gaps[0], "max": gaps[1]}. A non-digit-rendered class requires all
    four absent. A shape-defective negative fixture mutates the returned dict;
    a defect is never expressible through the constructor.

    Args:
        space_class: The key-space identity class.
        prefix: Rendering prefix; required iff digit-rendered.
        width: Zero-pad width; required iff digit-rendered.
        start: Base of the minted series; required iff digit-rendered.
        gaps: The declared (rate, max) gap policy; optional, digit-rendered only.

    Returns:
        The key_space dict for a partition_key entry.

    Raises:
        ValueError: A digit-rendered class missing any of prefix/width/start,
            a non-digit-rendered class given any of them, or gaps on a
            non-digit-rendered class.
    """
    texture = {"prefix": prefix, "width": width, "start": start}
    result: dict[str, object] = {"class": space_class}
    if space_class in _DIGIT_RENDERED_CLASSES:
        missing = [name for name, value in texture.items() if value is None]
        if missing:
            raise ValueError(
                f"key_space {space_class!r}: digit-rendered class requires "
                f"{', '.join(missing)}"
            )
        result.update(texture)
        if gaps is not None:
            result["gaps"] = {"rate": gaps[0], "max": gaps[1]}
        return result
    given = [name for name, value in texture.items() if value is not None]
    if gaps is not None:
        given.append("gaps")
    if given:
        raise ValueError(
            f"key_space {space_class!r}: non-digit-rendered class must not "
            f"carry {', '.join(given)}"
        )
    return result


#: The contract's scalar–key-space coupling (§ The `presentation_keys` block):
#: class -> (unique_within, branch_stable, slice_stable). A `record_index`
#: value is a per-branch ordinal, so its claim is branch-unstable but
#: slice-stable.
_KEY_CLAIM_SCALARS: dict[str, tuple[str, bool, bool]] = {
    "counter": ("emit", False, False),
    "record_index": ("branch", False, True),
    "uuid": ("branch", True, True),
    "record_id": ("branch", True, True),
}


def partition_key(key_space: dict[str, object]) -> dict[str, object]:
    """Build one conformant `key` claim from its key space.

    Derives the three key-claim scalars from key_space["class"] through the
    contract's coupling (`_KEY_CLAIM_SCALARS`), so a fixture can never state
    the scalar-key-space coupling wrong (negative variants mutate the returned
    dict).

    Args:
        key_space: A key_space dict, from the `key_space` constructor.

    Returns:
        {"unique_within": ..., "branch_stable": ..., "slice_stable": ...,
         "key_space": key_space}.

    Raises:
        ValueError: key_space carries no recognized "class".
    """
    space_class = key_space.get("class")
    if not isinstance(space_class, str) or space_class not in _KEY_CLAIM_SCALARS:
        raise ValueError(f"partition_key: unrecognized key_space class {space_class!r}")
    unique_within, branch_stable, slice_stable = _KEY_CLAIM_SCALARS[space_class]
    return {
        "unique_within": unique_within,
        "branch_stable": branch_stable,
        "slice_stable": slice_stable,
        "key_space": key_space,
    }


def reference_columns(
    name: str,
    target: str,
    *,
    history_tracked: bool,
    temporal_class: TemporalClass,
    may_be_emptied: Literal[True] | None = None,
    description: str | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    """The `prop__<name>` and `ref_index__<name>` entries of a fixed reference.

    Args:
        name: The property name.
        target: The referenced kind.
        history_tracked: The SCD flag.
        temporal_class: The declared class; validated against the flag.
        may_be_emptied: As `prop_column`'s, on `prop__<name>`.
        description: Optional column prose.

    Returns:
        The two column entries, in contract order.

    Raises:
        ValueError: As `prop_column`'s.
    """
    return (
        prop_column(
            f"prop__{name}",
            "VARCHAR",
            history_tracked=history_tracked,
            temporal_class=temporal_class,
            references=target,
            may_be_emptied=may_be_emptied,
            description=description,
        ),
        identity_column(f"ref_index__{name}", "BIGINT"),
    )


def any_kind_reference_columns(
    name: str,
    kinds: Sequence[str],
    *,
    history_tracked: bool,
    temporal_class: TemporalClass,
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    """The `prop__<name>`, `ref_kind__<name>` and `ref_index__<name>` entries of
    an any-kind reference (engine kinds only).

    Args:
        name: The property name.
        kinds: Every kind the column can name; written sorted.
        history_tracked: The SCD flag.
        temporal_class: The declared class.

    Returns:
        The three column entries, in contract order.

    Raises:
        ValueError: The temporal pair violates the contract's implications.
    """
    value = prop_column(
        f"prop__{name}",
        "VARCHAR",
        history_tracked=history_tracked,
        temporal_class=temporal_class,
    )
    value["references_kind_column"] = f"ref_kind__{name}"
    value["references_kinds"] = sorted(kinds)
    return (
        value,
        identity_column(f"ref_kind__{name}", "VARCHAR"),
        identity_column(f"ref_index__{name}", "BIGINT"),
    )


def decision_columns(kinds: Sequence[str]) -> tuple[dict[str, object], ...]:
    """The value columns the contract requires of `engine__decision`: the
    lifecycle, its run, and the any-kind subject with its identity siblings.

    Args:
        kinds: The kinds the subject may name.

    Returns:
        The column entries, constant and untracked, in the contract's order.
    """
    return (
        prop_column(
            "prop__lifecycle",
            "VARCHAR",
            history_tracked=False,
            temporal_class="constant",
        ),
        prop_column(
            "prop__run", "BIGINT", history_tracked=False, temporal_class="constant"
        ),
        *any_kind_reference_columns(
            "subject", kinds, history_tracked=False, temporal_class="constant"
        ),
    )


def decision_cells(
    *,
    lifecycle: str | None = None,
    run: int | None = None,
    subject: tuple[str, str, int] | None = None,
) -> dict[str, object]:
    """One `engine__decision` row's cells under `decision_columns`.

    Args:
        lifecycle: The lifecycle decided on, or None for a NULL cell.
        run: The subject's run of it, or None for a NULL cell.
        subject: The subject's (kind, record_id, record_index), or None for three
            NULL cells.

    Returns:
        Column name -> value, for every column `decision_columns` declares.
    """
    kind, record_id, record_index = subject if subject is not None else (None,) * 3
    return {
        "prop__lifecycle": lifecycle,
        "prop__run": run,
        "prop__subject": record_id,
        "ref_kind__subject": kind,
        "ref_index__subject": record_index,
    }


@dataclass(frozen=True)
class StateDecl:
    """A lifecycle state to declare."""

    name: str
    terminal: bool = False
    occupies: bool = False
    deactivates_record: bool | None = None
    description: str | None = None


@dataclass(frozen=True)
class RoleDecl:
    """A role a lifecycle's steps bind: its `kind` and the collection holding it."""

    name: str
    kind: str
    collection: Literal["roles__bound", "roles__output"]


@dataclass(frozen=True)
class LifecycleDecl:
    """A lifecycle to declare; its subject is the one type that lists it.

    `roles` is every role its steps bind, () for none. The test states them: the
    builder refuses a binding row naming another, and never collects one.
    """

    name: str
    initial_state: str
    states: tuple[StateDecl, ...]
    roles: tuple[RoleDecl, ...]
    description: str | None = None


def one_state_lifecycle(name: str, roles: tuple[RoleDecl, ...]) -> LifecycleDecl:
    """A lifecycle of one state, `open`, binding `roles`."""
    return LifecycleDecl(
        name=name, initial_state="open", states=(StateDecl("open"),), roles=roles
    )


@dataclass(frozen=True)
class OriginDecl:
    """An origin entry. `origin_id` is a value the test writes, as it writes each
    row's `origin`. `rate_while` and `scale_by` are written as the entry's
    `while` and `scale_by` on a rate_per entry (always both; `while` null when
    rate_while is None) and refused on any other form."""

    origin_id: str
    form: Literal["listed", "generated", "arrives", "made_by", "rate_per"]
    name: str | None = None
    parent: str | None = None
    link: str | None = None
    step: str | None = None
    copies: Mapping[str, str] | None = None
    rate_while: tuple[str, ...] | None = None
    scale_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class TypeDecl:
    """A declared type; the builder derives its records columns, registry entry and collections."""

    name: str
    role: Literal["dimension", "fact"]
    origins: tuple[OriginDecl, ...]  # in position order
    properties: tuple[
        dict[str, object], ...
    ] = ()  # prop_column / reference_columns entries
    lifecycles: tuple[str, ...] = ()  # same relative order as write_emit's `lifecycles`
    capacity: Literal["units", "booking"] | None = None
    queue: Mapping[str, object] | None = None  # shared_by is a list of property names
    open_when: Mapping[str, object] | None = None  # {"lifecycle", "states"}; units only
    on_close: Mapping[str, str] | None = None  # {"in_hand", "waiting"}; with open_when
    presentation_id_type: str | None = None
    # collection name -> element columns; keys equal the derived collections
    element_columns: Mapping[str, tuple[dict[str, object], ...]] = field(
        default_factory=dict
    )
    # engine-written property name (e.g. "entered__case_handling") ->
    # (history_tracked, temporal_class); replaces the default pair
    temporal_overrides: Mapping[str, tuple[bool, TemporalClass]] = field(
        default_factory=dict
    )
    description: str | None = None


@functools.cache
def contract_engine_kinds() -> tuple[str, ...]:
    """The engine kinds an emit can carry, read from the vendored
    `contract/base-format.md` sentence that closes the list, in its order.

    Raises:
        RuntimeError: The sentence, or any kind name in it, is not found — the
            vendored contract no longer reads as this builder expects.
    """
    match = _ENGINE_KINDS_SENTENCE.search(_SPEC_PATH.read_text(encoding="utf-8"))
    kinds = tuple(re.findall(r"`(engine__[a-z_]+)`", match.group(1))) if match else ()
    if not kinds:
        raise RuntimeError(
            f"{_SPEC_PATH}: no engine-kind list found after "
            f"{_ENGINE_KINDS_SENTENCE.pattern!r}"
        )
    return kinds


@dataclass(frozen=True)
class EngineKindDecl:
    """An engine kind; value columns are declared directly in its own schema order.

    Raises:
        ValueError: `name` is not one of the contract's engine kinds
            (`contract_engine_kinds`).
    """

    name: str
    role: Literal["dimension", "fact"]
    description: str
    columns: tuple[dict[str, object], ...]
    # collection name -> element columns; the keys, in the order written, are the kind's collections
    element_columns: Mapping[str, tuple[dict[str, object], ...]] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        listed = contract_engine_kinds()
        if self.name not in listed:
            raise ValueError(
                f"engine kind {self.name!r}: not one the contract lists "
                f"({', '.join(listed)})"
            )


@dataclass(frozen=True)
class Defect:
    """One named defect a negative fixture applies to an otherwise consistent emit."""

    name: str
    sidecar: Callable[[dict[str, object]], dict[str, object]] | None = None
    database: Callable[[duckdb.DuckDBPyConnection], None] | None = None
    schema_valid: bool = True


_OverrideRule = Literal["fixed", "free", "constant"]
"""How far a scenario may change an engine-written column's default pair."""


@dataclass(frozen=True)
class _EngineProp:
    """One engine-written property of a type: its columns and override rule."""

    property: str
    columns: tuple[dict[str, object], ...]
    rule: _OverrideRule


def _engine_prop(
    property: str,
    duckdb_type: str,
    engine_written: str,
    pair: tuple[bool, TemporalClass],
    rule: _OverrideRule,
    *,
    references: str | None = None,
    immutable: Literal[True] | None = None,
    required: Literal[True] | None = None,
) -> _EngineProp:
    """Build one engine-written property with its default temporal pair.

    A reference also gets its `ref_index__` sibling, carrying the same
    `engine_written`.
    """
    value = prop_column(
        f"prop__{property}",
        duckdb_type,
        history_tracked=pair[0],
        temporal_class=pair[1],
        references=references,
        immutable=immutable,
        required=required,
    )
    value["engine_written"] = engine_written
    columns = [value]
    if references is not None:
        sibling = identity_column(f"ref_index__{property}", "BIGINT")
        sibling["engine_written"] = engine_written
        columns.append(sibling)
    return _EngineProp(property, tuple(columns), rule)


_LINKED_FORMS = frozenset({"made_by", "rate_per"})
"""The origin forms whose entry fills a parent link."""

_TRACKED: tuple[bool, TemporalClass] = (True, "tracked")
_SLICE_ONLY: tuple[bool, TemporalClass] = (False, "slice_only")


def _lifecycle_props(lifecycle: str) -> list[_EngineProp]:
    """The `state` / `run` / `entered` block of one lifecycle."""
    return [
        _engine_prop(
            f"state__{lifecycle}", "VARCHAR", "lifecycle_state", _TRACKED, "fixed"
        ),
        _engine_prop(
            f"run__{lifecycle}",
            "BIGINT",
            "lifecycle_run",
            _TRACKED,
            "fixed",
            required=True,
        ),
        _engine_prop(
            f"entered__{lifecycle}", "BIGINT", "lifecycle_entered", _SLICE_ONLY, "free"
        ),
    ]


def _units_props(gated: bool) -> list[_EngineProp]:
    """The unit-capacity block, in contract order, never NULL throughout; a gated
    type's carries `capacity__open` after `capacity__retiring`."""
    block: list[tuple[str, str, tuple[bool, TemporalClass], _OverrideRule]] = [
        ("capacity__units", "BIGINT", _TRACKED, "fixed"),
        ("capacity__allocated", "BIGINT", _TRACKED, "free"),
        ("capacity__retiring", "BOOLEAN", _SLICE_ONLY, "free"),
    ]
    if gated:
        block.append(("capacity__open", "BOOLEAN", _TRACKED, "free"))
    return [
        *(
            _engine_prop(name, duckdb_type, "capacity", pair, rule, required=True)
            for name, duckdb_type, pair, rule in block
        ),
        _engine_prop(
            "capacity__queue",
            "VARCHAR",
            "capacity",
            _TRACKED,
            "fixed",
            references="engine__queue",
            required=True,
        ),
    ]


_BOOKING_BLOCK: tuple[
    tuple[str, str, tuple[bool, TemporalClass], Literal[True] | None], ...
] = (
    ("booking__slot_interval", "BIGINT", _SLICE_ONLY, True),
    ("booking__horizon", "BIGINT", _SLICE_ONLY, True),
    ("booking__min_lead", "BIGINT", _SLICE_ONLY, None),
    ("booking__discipline", "VARCHAR", _SLICE_ONLY, True),
    ("booking__window", "VARCHAR", _SLICE_ONLY, None),
    ("booking__next_opening", "BIGINT", _TRACKED, True),
    ("booking__retiring", "BOOLEAN", _SLICE_ONLY, True),
)
"""The booking block, in contract order: each column's default pair, and its
`required`, set where the contract marks the column never NULL."""


def _booking_props() -> list[_EngineProp]:
    """The booking-capacity block, in contract order."""
    return [
        _engine_prop(
            name, duckdb_type, "booking_supply", pair, "free", required=required
        )
        for name, duckdb_type, pair, required in _BOOKING_BLOCK
    ]


def _parent_link_props(decl: TypeDecl) -> list[_EngineProp]:
    """The parent links of a type's `made_by` and `rate_per` entries, by
    position, each once; `required` when every origin entry declares the link."""
    props: dict[str, _EngineProp] = {}
    for origin in decl.origins:
        if (
            origin.form not in _LINKED_FORMS
            or origin.link is None
            or origin.link in props
        ):
            continue
        props[origin.link] = _engine_prop(
            origin.link,
            "VARCHAR",
            "parent_link",
            (False, "constant"),
            "constant",
            references=origin.parent,
            immutable=True,
            required=(
                True if all(o.link == origin.link for o in decl.origins) else None
            ),
        )
    return list(props.values())


def _apply_overrides(decl: TypeDecl, props: list[_EngineProp]) -> None:
    """Replace the default pair of each property `temporal_overrides` names.

    Raises:
        ValueError: The key is not an engine-written property of the type, the
            column is not overridable, a parent link is given a class other
            than 'constant', or the pair breaks an implication.
    """
    by_property = {prop.property: prop for prop in props}
    for property, (history_tracked, temporal_class) in decl.temporal_overrides.items():
        label = f"type {decl.name!r} temporal_overrides[{property!r}]"
        prop = by_property.get(property)
        if prop is None:
            raise ValueError(f"{label}: not an engine-written property of the type")
        if prop.rule == "fixed":
            raise ValueError(f"{label}: the contract fixes this column's tracking")
        if prop.rule == "constant" and temporal_class != "constant":
            raise ValueError(f"{label}: a parent link's class is always 'constant'")
        _check_temporal_pair(label, history_tracked, temporal_class)
        prop.columns[0].update(
            history_tracked=history_tracked, temporal_class=temporal_class
        )


def _plain_columns(spec: Sequence[tuple[str, str]]) -> list[dict[str, object]]:
    """Bare `{"name", "type"}` entries for a fixed column list."""
    return [{"name": name, "type": duckdb_type} for name, duckdb_type in spec]


def _records_prefix(presentation_id_type: str | None) -> list[dict[str, object]]:
    """The records structural prefix, with `presentation_id` in its slot when minted."""
    presentation = (
        [("presentation_id", presentation_id_type)]
        if presentation_id_type is not None
        else []
    )
    return _plain_columns([*_RECORDS_LEAD, *presentation, *_RECORDS_TAIL])


def _type_records_columns(
    decl: TypeDecl, lifecycle_order: Sequence[str]
) -> list[dict[str, object]]:
    """A type's records columns in the contract's schema order."""
    props = [
        prop
        for lifecycle in lifecycle_order
        if lifecycle in decl.lifecycles
        for prop in _lifecycle_props(lifecycle)
    ]
    if decl.capacity == "units":
        props += _units_props(gated=decl.open_when is not None)
    elif decl.capacity == "booking":
        props += _booking_props()
    props += _parent_link_props(decl)
    _apply_overrides(decl, props)
    return [
        *_records_prefix(decl.presentation_id_type),
        *(column for prop in props for column in prop.columns),
        *decl.properties,
    ]


def _type_collections(
    decl: TypeDecl, lifecycles: Mapping[str, LifecycleDecl]
) -> list[tuple[str, str]]:
    """A type's engine-written collections, in schema order, with each one's
    `engine_written` block."""
    collections: list[tuple[str, str]] = []
    if decl.lifecycles:
        collections += [(name, "roles") for name in _ROLE_COLLECTIONS]
    if decl.capacity == "units":
        collections.append(("capacity__holders", "capacity"))
    elif decl.capacity == "booking":
        collections += [
            ("booking__free_list", "booking_supply"),
            ("booking__supply_modulations", "booking_supply"),
        ]
    if any(
        state.occupies for name in decl.lifecycles for state in lifecycles[name].states
    ):
        collections.append(("presence__claims", "presence"))
    return collections


def _origin_entry(origin: OriginDecl, position: int) -> dict[str, object]:
    """One `types[T].origins` entry; members present only where given."""
    optional: dict[str, object | None] = {
        "name": origin.name,
        "parent": origin.parent,
        "link": origin.link,
        "step": origin.step,
        "copies": dict(origin.copies) if origin.copies is not None else None,
    }
    entry: dict[str, object] = {"form": origin.form, "position": position}
    entry.update({key: value for key, value in optional.items() if value is not None})
    if origin.form == "rate_per":
        entry["while"] = (
            list(origin.rate_while) if origin.rate_while is not None else None
        )
        entry["scale_by"] = list(origin.scale_by)
    return entry


def _type_entry(decl: TypeDecl, collections: Sequence[str]) -> dict[str, object]:
    """One `types` registry entry."""
    capacity: dict[str, object] | None = None
    if decl.capacity is not None:
        capacity = {"form": decl.capacity}
        if decl.queue is not None:
            capacity["queue"] = dict(decl.queue)
        if decl.open_when is not None:
            capacity["open_when"] = dict(decl.open_when)
        if decl.on_close is not None:
            capacity["on_close"] = dict(decl.on_close)
    entry: dict[str, object] = {
        "role": decl.role,
        "lifecycles": list(decl.lifecycles),
        "collections": list(collections),
        "origins": {
            origin.origin_id: _origin_entry(origin, position)
            for position, origin in enumerate(decl.origins)
        },
        "capacity": capacity,
    }
    if decl.description is not None:
        entry["description"] = decl.description
    return entry


def _state_entry(state: StateDecl) -> dict[str, object]:
    """One lifecycle state entry; `deactivates_record` only where given."""
    entry: dict[str, object] = {
        "name": state.name,
        "terminal": state.terminal,
        "occupies": state.occupies,
    }
    if state.deactivates_record is not None:
        entry["deactivates_record"] = state.deactivates_record
    if state.description is not None:
        entry["description"] = state.description
    return entry


def _lifecycle_entry(decl: LifecycleDecl, subject: str) -> dict[str, object]:
    """One `lifecycles` registry entry."""
    entry: dict[str, object] = {
        "subject": subject,
        "initial_state": decl.initial_state,
        "states": [_state_entry(state) for state in decl.states],
        "roles": {
            role.name: {"kind": role.kind, "collection": role.collection}
            for role in decl.roles
        },
    }
    if decl.description is not None:
        entry["description"] = decl.description
    return entry


def _state_domain(decl: LifecycleDecl) -> list[dict[str, object]]:
    """A lifecycle's `enum_domains` option list: its states, in order."""
    options = enum_options(*(state.name for state in decl.states))
    for option, state in zip(options, decl.states, strict=True):
        if state.description is not None:
            option["description"] = state.description
    return options


def _records_table(
    kind: str,
    columns: list[dict[str, object]],
    *,
    engine_owned: bool,
    description: str | None,
) -> dict[str, object]:
    """One records-category table entry (`rows` filled at assembly)."""
    table: dict[str, object] = {
        "name": f"records__{kind}",
        "category": "records",
        "record_kind": kind,
        "engine_owned": engine_owned,
        "columns": columns,
    }
    if description is not None:
        table["description"] = description
    return table


def _role_kinds(
    decl: TypeDecl, collection: str, lifecycles: Mapping[str, LifecycleDecl]
) -> list[str]:
    """The kinds, sorted, of the roles a type's lifecycles hold in one collection."""
    return sorted(
        {
            role.kind
            for name in decl.lifecycles
            for role in lifecycles[name].roles
            if role.collection == collection
        }
    )


def _collection_columns(
    decl: TypeDecl, collection: str, lifecycles: Mapping[str, LifecycleDecl]
) -> list[dict[str, object]]:
    """A type's element columns of one collection as written: a role collection
    gets every column of `_ROLE_ELEMENTS` the declaration leaves out, at the end,
    and its `member__bound__kind` takes its `references_kinds` from the roles."""
    columns = decl.element_columns[collection]
    if collection not in _ROLE_COLLECTIONS:
        return list(columns)
    declared = {column["name"] for column in columns}
    left_out = [element for element in _ROLE_ELEMENTS if element[0] not in declared]
    return [
        {**column, "references_kinds": _role_kinds(decl, collection, lifecycles)}
        if column["name"] == "member__bound__kind"
        else column
        for column in (*columns, *_plain_columns(left_out))
    ]


def _membership_table(
    kind: str,
    property: str,
    element_columns: Sequence[dict[str, object]],
    *,
    engine_written: str | None,
) -> dict[str, object]:
    """One membership-category table entry (`rows` filled at assembly).

    A type's collection carries `engine_written` and `engine_owned: false`; an
    engine kind's (`engine_written` None) carries `engine_owned: true`.
    """
    table: dict[str, object] = {
        "name": f"membership__{kind}__{property}",
        "category": "membership",
        "record_kind": kind,
        "property": property,
        "engine_owned": engine_written is None,
        "columns": [*_plain_columns(_MEMBERSHIP_PREFIX), *element_columns],
    }
    if engine_written is not None:
        table["engine_written"] = engine_written
    return table


def _check_author_name(what: str, name: str) -> None:
    """Refuse a type or lifecycle name outside the author pattern."""
    if not _AUTHOR_NAME.fullmatch(name):
        raise ValueError(f"{what} {name!r}: name is outside the author pattern")


def _lifecycle_subjects(
    types: Sequence[TypeDecl], lifecycles: Sequence[LifecycleDecl]
) -> dict[str, str]:
    """Map each lifecycle to the one type that lists it.

    Raises:
        ValueError: A lifecycle listed by no type or by two, a type listing an
            undeclared lifecycle, or a type's lifecycles out of the
            `lifecycles` argument's relative order.
    """
    order = {decl.name: index for index, decl in enumerate(lifecycles)}
    subjects: dict[str, str] = {}
    for decl in types:
        for name in decl.lifecycles:
            if name not in order:
                raise ValueError(
                    f"type {decl.name!r}: lifecycle {name!r} is not declared"
                )
            if name in subjects:
                raise ValueError(
                    f"lifecycle {name!r}: listed by two types, "
                    f"{subjects[name]!r} and {decl.name!r}"
                )
            subjects[name] = decl.name
        positions = [order[name] for name in decl.lifecycles]
        if positions != sorted(positions):
            raise ValueError(
                f"type {decl.name!r}: lifecycles {list(decl.lifecycles)} are out of "
                "the lifecycles argument's order"
            )
    for lifecycle in lifecycles:
        if lifecycle.name not in subjects:
            raise ValueError(f"lifecycle {lifecycle.name!r}: listed by no type")
    return subjects


def _check_capacity_gate(decl: TypeDecl) -> None:
    """Refuse `open_when` without `on_close` or the reverse, or either on a type
    whose capacity is not "units".

    Raises:
        ValueError: Naming the type at fault.
    """
    if (decl.open_when is None) != (decl.on_close is None):
        raise ValueError(
            f"type {decl.name!r}: open_when and on_close are declared together"
        )
    if decl.open_when is not None and decl.capacity != "units":
        raise ValueError(
            f"type {decl.name!r}: open_when / on_close need capacity 'units', "
            f"not {decl.capacity!r}"
        )


def _check_origin(type_name: str, origin: OriginDecl, type_names: set[str]) -> None:
    """Refuse a linked origin whose parent is undeclared, or a rate member
    (`rate_while`, `scale_by`) on an origin whose form is not rate_per.

    Raises:
        ValueError: Naming the type and origin at fault.
    """
    where = f"type {type_name!r} origin {origin.origin_id!r}"
    if origin.form in _LINKED_FORMS and origin.parent not in type_names:
        raise ValueError(f"{where}: parent {origin.parent!r} is not a declared type")
    if origin.form != "rate_per" and (origin.rate_while is not None or origin.scale_by):
        raise ValueError(
            f"{where}: rate_while / scale_by are rate_per members, not {origin.form!r}"
        )


def _check_roles(lifecycle: LifecycleDecl, kinds: set[str]) -> None:
    """Refuse a role declared twice by one lifecycle, or whose kind is undeclared.

    Raises:
        ValueError: Naming the lifecycle and role at fault.
    """
    seen: set[str] = set()
    for role in lifecycle.roles:
        where = f"lifecycle {lifecycle.name!r} role {role.name!r}"
        if role.name in seen:
            raise ValueError(f"{where}: declared twice")
        if role.kind not in kinds:
            raise ValueError(f"{where}: kind {role.kind!r} is not a declared kind")
        seen.add(role.name)


def _check_declarations(
    types: Sequence[TypeDecl],
    lifecycles: Sequence[LifecycleDecl],
    engine_kinds: Sequence[EngineKindDecl],
    collections: Mapping[str, Sequence[str]],
) -> None:
    """The declaration nets: names, each lifecycle's roles, `made_by` /
    `rate_per` parents and their rate members, the capacity gate, `element_columns` keys.

    Raises:
        ValueError: Naming the type, lifecycle or origin at fault.
    """
    type_names = {decl.name for decl in types}
    kinds = type_names | {decl.name for decl in engine_kinds}
    for lifecycle in lifecycles:
        _check_author_name("lifecycle", lifecycle.name)
        _check_roles(lifecycle, kinds)
    for decl in types:
        _check_author_name("type", decl.name)
        _check_capacity_gate(decl)
        for origin in decl.origins:
            _check_origin(decl.name, origin, type_names)
        if set(decl.element_columns) != set(collections[decl.name]):
            raise ValueError(
                f"type {decl.name!r}: element_columns keys "
                f"{sorted(decl.element_columns)} differ from its collections "
                f"{list(collections[decl.name])}"
            )


def _check_references(tables: Sequence[dict[str, object]], kinds: set[str]) -> None:
    """Refuse a `references` or `references_kinds` naming an undeclared kind."""
    for table in tables:
        for column in _columns_of(table):
            targets = column.get("references_kinds", [])
            if "references" in column:
                targets = [column["references"]]
            assert isinstance(targets, list)
            for target in targets:
                if target not in kinds:
                    raise ValueError(
                        f"table {table['name']!r} column {column['name']!r}: "
                        f"reference target {target!r} is not a declared kind"
                    )


def _columns_of(table: Mapping[str, object]) -> list[dict[str, object]]:
    """A table entry's column list."""
    columns = table["columns"]
    assert isinstance(columns, list)
    return columns


def _check_rows(
    tables: Sequence[dict[str, object]],
    rows: Mapping[str, Sequence[Mapping[str, object]]],
) -> None:
    """Refuse a row for an undeclared table, or one omitting or adding a column.

    Raises:
        ValueError: Naming the table, the row's position and the column.
    """
    columns_by_table = {
        str(table["name"]): [str(c["name"]) for c in _columns_of(table)]
        for table in tables
    }
    for table_name, table_rows in rows.items():
        if table_name not in columns_by_table:
            raise ValueError(f"rows for undeclared table {table_name!r}")
        expected = columns_by_table[table_name]
        for index, row in enumerate(table_rows):
            missing = [name for name in expected if name not in row]
            if missing:
                raise ValueError(
                    f"table {table_name!r} row {index}: missing column {missing[0]!r}"
                )
            unknown = [name for name in row if name not in expected]
            if unknown:
                raise ValueError(
                    f"table {table_name!r} row {index}: unknown column {unknown[0]!r}"
                )


def _check_binding(
    where: str,
    row: Mapping[str, object],
    lifecycles: Sequence[LifecycleDecl],
    collection: str | None,
) -> None:
    """Refuse a binding row whose `elem__role_name` none of `lifecycles` declares.

    A row without the column, or with a NULL there, names no role and passes.

    Args:
        where: The table and row, for the message.
        row: The binding row.
        lifecycles: The lifecycles the binding can belong to.
        collection: The collection the role must be declared in; None for any.

    Raises:
        ValueError: Naming the table, the row's position and the role.
    """
    name = row.get("elem__role_name")
    if name is None:
        return
    if not any(
        role.name == name and collection in (None, role.collection)
        for lifecycle in lifecycles
        for role in lifecycle.roles
    ):
        raise ValueError(
            f"{where}: role {name!r} is declared by none of the lifecycles "
            f"{[lifecycle.name for lifecycle in lifecycles]}"
            + (f" in {collection}" if collection is not None else "")
        )


def _named_lifecycles(
    name: object, candidates: Sequence[LifecycleDecl]
) -> list[LifecycleDecl]:
    """The candidate `name` names, or every candidate when `name` is None (the
    fixture's rows do not say which lifecycle a binding belongs to)."""
    return [decl for decl in candidates if name is None or decl.name == name]


def _check_role_bindings(
    types: Sequence[TypeDecl],
    lifecycles: Sequence[LifecycleDecl],
    rows: Mapping[str, Sequence[Mapping[str, object]]],
) -> None:
    """Refuse a binding row, of a type's role collections or of a decision's
    bindings, that names an undeclared role.

    Raises:
        ValueError: Naming the table, the row's position and the role.
    """
    for decl in types:
        own = [
            lifecycle for lifecycle in lifecycles if lifecycle.name in decl.lifecycles
        ]
        for collection in _ROLE_COLLECTIONS:
            table = f"membership__{decl.name}__{collection}"
            for index, row in enumerate(rows.get(table, ())):
                _check_binding(
                    f"table {table!r} row {index}",
                    row,
                    _named_lifecycles(row.get("elem__lifecycle"), own),
                    collection,
                )
    decided = {
        (row["fork_path"], row["record_id"]): row.get("prop__lifecycle")
        for row in rows.get("records__engine__decision", ())
    }
    for index, row in enumerate(rows.get(_DECISION_BINDINGS, ())):
        _check_binding(
            f"table {_DECISION_BINDINGS!r} row {index}",
            row,
            _named_lifecycles(
                decided.get((row["fork_path"], row["record_id"])), lifecycles
            ),
            None,
        )


def _check_presentation_keys(
    types: Sequence[TypeDecl], extra: Mapping[str, object]
) -> None:
    """Refuse a type minting a `presentation_id` that `extra`'s
    `presentation_keys` gives no entry (C25: the block names exactly the
    minting kinds, and no fixture's key is guessed)."""
    block = extra.get("presentation_keys", {})
    assert isinstance(block, dict)
    for decl in types:
        if decl.presentation_id_type is not None and decl.name not in block:
            raise ValueError(
                f"type {decl.name!r}: a presentation_id without its "
                "presentation_keys entry"
            )


def _enum_domains(
    lifecycles: Sequence[LifecycleDecl],
    subjects: Mapping[str, str],
    supplied: Mapping[str, Mapping[str, object]],
) -> dict[str, dict[str, object]]:
    """The derived state domains merged per kind with the supplied entries.

    Raises:
        ValueError: A supplied entry names a `(type, property)` pair the
            builder derives.
    """
    domains: dict[str, dict[str, object]] = {}
    for lifecycle in lifecycles:
        domains.setdefault(subjects[lifecycle.name], {})[f"state__{lifecycle.name}"] = (
            _state_domain(lifecycle)
        )
    for kind, entries in supplied.items():
        merged = domains.setdefault(kind, {})
        for property, options in entries.items():
            if property in merged:
                raise ValueError(
                    f"extra enum_domains[{kind!r}][{property!r}]: the builder "
                    "derives this entry"
                )
            merged[property] = options
    return domains


@functools.cache
def _vendored_validator() -> jsonschema.protocols.Validator:
    """A validator over the vendored `contract/base-format.schema.json`, built
    once: `jsonschema.validate` re-checks the schema itself on every call."""
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    cls = jsonschema.validators.validator_for(schema)
    cls.check_schema(schema)
    return cls(schema)


def _validate_sidecar(sidecar: Mapping[str, Any]) -> None:
    """Raise what `jsonschema.validate` would: the best-matching error."""
    error = jsonschema.exceptions.best_match(_vendored_validator().iter_errors(sidecar))
    if error is not None:
        raise error


def _write_database(
    path: Path,
    tables: Sequence[dict[str, object]],
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    defect: Defect | None,
) -> None:
    """Create one DuckDB table per sidecar table, insert its rows by column name
    in the order given, then apply the defect's database transform.

    Tables and rows are written in one transaction, rows in multi-row
    `INSERT ... VALUES` batches: a file database commits every autocommitted
    statement, so per-statement writes dominated the suite's fixture time.
    """
    conn = duckdb.connect(str(path))
    try:
        conn.begin()
        for table in tables:
            name = str(table["name"])
            spec = _columns_of(table)
            columns = [str(c["name"]) for c in spec]
            ddl = ", ".join(f'"{c["name"]}" {c["type"]}' for c in spec)
            conn.execute(f'CREATE TABLE "{name}" ({ddl})')
            table_rows = rows.get(name, ())
            quoted = ", ".join(f'"{column}"' for column in columns)
            row_marks = "(" + ", ".join("?" for _ in columns) + ")"
            for start in range(0, len(table_rows), _INSERT_BATCH_ROWS):
                batch = table_rows[start : start + _INSERT_BATCH_ROWS]
                conn.execute(
                    f'INSERT INTO "{name}" ({quoted}) '
                    f"VALUES {', '.join([row_marks] * len(batch))}",
                    [row[column] for row in batch for column in columns],
                )
        conn.commit()
        if defect is not None and defect.database is not None:
            defect.database(conn)
    finally:
        conn.close()


def _derive_tables(
    types: Sequence[TypeDecl],
    engine_kinds: Sequence[EngineKindDecl],
    lifecycles: Mapping[str, LifecycleDecl],
    type_collections: Mapping[str, Sequence[tuple[str, str]]],
) -> list[dict[str, object]]:
    """Every table entry in the contract's order (`rows` filled at assembly):
    `history`, the records tables by kind name, then the membership tables by
    kind name and, within one kind, in collection order."""
    records: dict[str, dict[str, object]] = {}
    memberships: dict[str, list[dict[str, object]]] = {}
    for decl in types:
        records[decl.name] = _records_table(
            decl.name,
            _type_records_columns(decl, list(lifecycles)),
            engine_owned=False,
            description=decl.description,
        )
        memberships[decl.name] = [
            _membership_table(
                decl.name,
                collection,
                _collection_columns(decl, collection, lifecycles),
                engine_written=block,
            )
            for collection, block in type_collections[decl.name]
        ]
    for kind in engine_kinds:
        records[kind.name] = _records_table(
            kind.name,
            [*_records_prefix(None), *kind.columns],
            engine_owned=True,
            description=kind.description,
        )
        memberships[kind.name] = [
            _membership_table(kind.name, collection, elements, engine_written=None)
            for collection, elements in kind.element_columns.items()
        ]

    history: dict[str, object] = {
        "name": "history",
        "category": "fixed",
        "columns": _plain_columns(_HISTORY_COLUMNS),
    }
    return [
        history,
        *(records[kind] for kind in sorted(records)),
        *(table for kind in sorted(memberships) for table in memberships[kind]),
    ]


def _branch_entry(branch: Mapping[str, object]) -> dict[str, object]:
    """One `branches[]` entry as written: a root entry (parent None) that
    omits `forked_at` gets `forked_at: None`, the one value the contract
    allows it.

    Raises:
        ValueError: A non-root entry omits forked_at.
    """
    entry = dict(branch)
    if "forked_at" not in entry:
        if entry.get("parent") is not None:
            raise ValueError(
                f"branch {entry.get('fork_path')!r} has parent "
                f"{entry['parent']!r} but no forked_at; a non-root branch "
                "must state it"
            )
        entry["forked_at"] = None
    return entry


def write_emit(
    dest: Path,
    *,
    types: Sequence[TypeDecl],
    lifecycles: Sequence[LifecycleDecl] = (),
    engine_kinds: Sequence[EngineKindDecl] = (),
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    branches: Sequence[Mapping[str, object]] | None = None,
    extra: Mapping[str, object] | None = None,
    defect: Defect | None = None,
    base_format_version: int | None = None,
) -> None:
    """Write one fixture emit — base.json and run.duckdb — from declarations.

    The sole writer of a fixture emit. Shape (column lists, registries,
    lifecycle state domains, DDL, table order, row counts) is derived; every
    value is the caller's. Its last act notes the emit for the conformance
    sweep (`_support.conformance_sweep.record_written_emit`).

    Args:
        dest: The emit directory.
        types: The declared types.
        lifecycles: The scenario's lifecycles block, in its order; each listed
            by exactly one type. The order fixes each type's lifecycle columns.
        engine_kinds: The engine kinds the emit carries.
        rows: Table name -> rows; each row maps every column of its table to a
            value. "history" carries the history rows. Absent tables are empty.
        branches: The branches list; defaults to the single trunk entry
            `{"fork_path": "trunk", "parent": None, "forked_at": None,
            "slice_at": 0, "replication": ""}` (the schema requires
            `replication`). A root entry (parent None) that omits `forked_at`
            is written with `forked_at: None` (the contract fixes it); a
            non-root entry must state it.
        extra: Further top-level blocks (runtime, pinned_ids, author
            enum_domains, presentation_keys, scenario prose), verbatim.
        defect: The one named defect of a negative fixture, applied after the
            consistent emit is derived.
        base_format_version: The version to stamp; None stamps the supported
            version. Only the version-gate fixture passes
            UNSUPPORTED_VERSION_SENTINEL, with a defect declaring schema_valid=False.

    Raises:
        ValueError: A declaration or row fails a construction net; the message
            names the type, table, row or column. A binding row names a role its
            lifecycle does not declare; a non-root branch omits
            forked_at; open_when without on_close or the reverse, or either on
            a type whose capacity is not "units"; rate_while or scale_by on an
            origin whose form is not rate_per; a type mints a presentation_id
            that `extra` gives no presentation_keys entry.
        jsonschema.ValidationError: The written sidecar fails the vendored
            schema and the defect did not declare schema_valid=False.
    """
    extra = extra if extra is not None else {}
    reserved = sorted(_RESERVED_EXTRA.intersection(extra))
    if reserved:
        raise ValueError(f"extra member {reserved[0]!r}: the builder writes it")
    subjects = _lifecycle_subjects(types, lifecycles)
    lifecycles_by_name = {decl.name: decl for decl in lifecycles}
    type_collections = {
        decl.name: _type_collections(decl, lifecycles_by_name) for decl in types
    }
    _check_declarations(
        types,
        lifecycles,
        engine_kinds,
        {name: [c for c, _ in pairs] for name, pairs in type_collections.items()},
    )

    tables = _derive_tables(types, engine_kinds, lifecycles_by_name, type_collections)
    _check_references(
        tables,
        {decl.name for decl in types} | {decl.name for decl in engine_kinds},
    )
    _check_rows(tables, rows)
    _check_role_bindings(types, lifecycles, rows)
    _check_presentation_keys(types, extra)
    for table in tables:
        table["rows"] = len(rows.get(str(table["name"]), ()))

    supplied_domains = extra.get("enum_domains", {})
    assert isinstance(supplied_domains, dict)
    sidecar: dict[str, object] = {
        **extra,
        "base_format_version": (
            SUPPORTED_BASE_FORMAT_VERSION
            if base_format_version is None
            else base_format_version
        ),
        "surface": "published",
        "branches": [
            _branch_entry(branch)
            for branch in (_DEFAULT_BRANCHES if branches is None else branches)
        ],
        "types": {
            decl.name: _type_entry(decl, [c for c, _ in type_collections[decl.name]])
            for decl in types
        },
        "lifecycles": {
            decl.name: _lifecycle_entry(decl, subjects[decl.name])
            for decl in lifecycles
        },
        "engine_kinds": {
            kind.name: {
                "role": kind.role,
                "machinery": False,
                "collections": list(kind.element_columns),
                "description": kind.description,
            }
            for kind in engine_kinds
        },
        "tables": tables,
    }
    domains = _enum_domains(lifecycles, subjects, supplied_domains)
    if domains:
        sidecar["enum_domains"] = domains

    if defect is not None and defect.sidecar is not None:
        sidecar = defect.sidecar(copy.deepcopy(sidecar))
    if defect is None or defect.schema_valid:
        _validate_sidecar(sidecar)

    (dest / "base.json").write_text(
        json.dumps(sidecar, sort_keys=True), encoding="utf-8"
    )
    _write_database(dest / "run.duckdb", tables, rows, defect)
    record_written_emit(dest, rows=rows, defect=defect)

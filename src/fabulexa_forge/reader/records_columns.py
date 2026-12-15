"""The records-column taxonomy: the one classifier every records-column
consumer reads through.

Pure name classification over a records-category column name — no sidecar, no
DuckDB, no context. `records_column_role` is total over the four contract
column families (`design doc § Semantics — the records-column taxonomy`);
every other name is a no-role condition every caller must treat as loud
(conformance records a C5 failure; the source exporter raises
`SourceUnclassifiedColumn`) — never a silent fall-through.

Also owns the structural-temporal surface (`structural_instant_columns`,
`records_structural_column_is_mutable`): which structural columns of a table
category carry a sim-time instant, and which records structural columns may
change after creation. Both are pure and emit-independent — contract facts,
not presentation — and loud on anything outside their closed domains (design
doc § The structural-temporal surface).

Also owns the `records__<kind>` table-name prefix (`RECORDS_TABLE_PREFIX`) a
records-category table name carries, and the presentation-key type surface:
the one `presentation_id` type lookup (`presentation_id_type`) and the one cast
rule for a sidecar-declared type (`cast_to_declared_type`, gated by
`is_declared_type_name`).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, Literal, Mapping

from fabulexa_forge.reader.errors import SidecarStructureError

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import TableSpec

RecordsColumnRole = Literal["identity", "presentation", "lifecycle", "payload"]

#: The `records__<kind>` table-name prefix.
RECORDS_TABLE_PREFIX: Final[str] = "records__"

#: Prefix marking a records-table reference-identity sibling column.
REF_INDEX_PREFIX: Final[str] = "ref_index__"

#: Prefix marking a records-table any-kind reference's per-row kind column.
REF_KIND_PREFIX: Final[str] = "ref_kind__"

#: The sibling-identity prefixes: each `<prefix><name>` column follows its
#: `prop__<name>` and classes as identity.
_REF_SIBLING_PREFIXES: Final[tuple[str, ...]] = (REF_INDEX_PREFIX, REF_KIND_PREFIX)

#: Prefix marking a records-table scalar-property (payload) column.
PROP_PREFIX: Final[str] = "prop__"

#: Prefix of a lifecycle's state property: lifecycle `L`'s state is the
#: property `state__<L>`, its records column `prop__state__<L>`.
_LIFECYCLE_STATE_PREFIX: Final[str] = "state__"

#: Prefix of a lifecycle's run property: lifecycle `L`'s run is the property
#: `run__<L>`.
_LIFECYCLE_RUN_PREFIX: Final[str] = "run__"

#: The type a lifecycle state is compared as (state-selection.md): a `state` value's
#: elements are checked against it and its condition renders over the state
#: cast to it.
STATE_SQL_TYPE: Final[str] = "VARCHAR"


def lifecycle_state_property(lifecycle: str) -> str:
    """The property naming lifecycle `L`'s state: `state__<L>` (its `history`
    property and `enum_domains` key).

    Args:
        lifecycle: The lifecycle name.

    Returns:
        `state__<L>`.
    """
    return _LIFECYCLE_STATE_PREFIX + lifecycle


def lifecycle_run_property(lifecycle: str) -> str:
    """The property naming lifecycle `L`'s run: `run__<L>` (its `history`
    property; its records column is `prop__run__<L>`).

    Args:
        lifecycle: The lifecycle name.

    Returns:
        `run__<L>`.
    """
    return _LIFECYCLE_RUN_PREFIX + lifecycle


def lifecycle_state_column(lifecycle: str) -> str:
    """The records column holding lifecycle `L`'s state: `prop__state__<L>`.

    Args:
        lifecycle: The lifecycle name.

    Returns:
        `prop__state__<L>`.
    """
    return PROP_PREFIX + lifecycle_state_property(lifecycle)


#: Bare identity column names (`ref_index__<name>` and `ref_kind__<name>` are
#: matched by prefix, not enumerated here).
_IDENTITY_NAMES: Final[frozenset[str]] = frozenset(
    {"fork_path", "record_id", "record_index", "origin", "origin_number"}
)

#: The sole presentation column name.
_PRESENTATION_NAMES: Final[frozenset[str]] = frozenset({"presentation_id"})

#: Lifecycle column names.
_LIFECYCLE_NAMES: Final[frozenset[str]] = frozenset(
    {"created_sim_time", "active", "deactivated_at", "last_mutation_sim_time"}
)


def records_column_role(name: str) -> RecordsColumnRole | None:
    """
    Classify a records-category column name into its contract role.

    Pure and context-free: classification is by name family alone (design doc
    § Semantics — the records-column taxonomy). `None` means the name matches no
    records-category column family and is a loud condition at every call
    site — conformance records a C5 failure; an exporter raises. Callers MUST
    NOT treat `None` as "skip".

    Args:
        name: The column name as declared in the sidecar (or observed in the
            catalog) for a records-category table.

    Returns:
        The column's role, or None when the name matches no records-category
        column family.
    """
    if name in _IDENTITY_NAMES:
        return "identity"
    if name in _PRESENTATION_NAMES:
        return "presentation"
    if name in _LIFECYCLE_NAMES:
        return "lifecycle"
    if any(
        name.startswith(prefix) and len(name) > len(prefix)
        for prefix in _REF_SIBLING_PREFIXES
    ):
        return "identity"
    if name.startswith(PROP_PREFIX) and len(name) > len(PROP_PREFIX):
        return "payload"
    return None


def ref_index_sibling(prop_column_name: str) -> str:
    """
    The `ref_index__<name>` column name paired with `prop__<name>`.

    The pairing is a pure name rule; whether the sibling is *required* on a
    given table is determined by the `prop__` column's sidecar `references`
    field, not by this function.

    Args:
        prop_column_name: A `prop__`-prefixed records payload column name.

    Returns:
        The sibling identity column name (`ref_index__` + the property name).

    Raises:
        ValueError: `prop_column_name` is not `prop__`-prefixed.
    """
    if not prop_column_name.startswith(PROP_PREFIX):
        raise ValueError(
            f"'{prop_column_name}' is not prop__-prefixed; ref_index_sibling"
            " requires a records payload column name"
        )
    return REF_INDEX_PREFIX + prop_column_name[len(PROP_PREFIX) :]


def ref_sibling_property(column_name: str) -> str | None:
    """
    The `prop__<name>` an identity sibling column follows.

    Pure name rule, the inverse of `ref_index_sibling` for both sibling
    prefixes.

    Args:
        column_name: A records-category column name.

    Returns:
        `prop__<name>` for `ref_index__<name>` or `ref_kind__<name>`; None for
        any other name.
    """
    for prefix in _REF_SIBLING_PREFIXES:
        if column_name.startswith(prefix) and len(column_name) > len(prefix):
            return PROP_PREFIX + column_name[len(prefix) :]
    return None


StructuralInstant = Literal[
    "created", "closed", "last_touched", "changed", "joined", "left"
]
"""The closed six-member instant vocabulary a structural column may name.

Presentation-free: no output name appears in it. The vocabulary derives from
the contract's column definitions (design doc § The structural-temporal
surface), not from any particular emit.
"""

#: The structural columns of each table category that carry a sim-time
#: instant, and the instant each names (design doc § The structural-temporal
#: surface). Contract-pinned, the same hardcoding class as the pinned
#: column lists — restates the vendored schema, never derived from an emit.
_STRUCTURAL_INSTANT_COLUMNS_BY_CATEGORY: Final[
    Mapping[str, Mapping[str, StructuralInstant]]
] = {
    "records": {
        "created_sim_time": "created",
        "deactivated_at": "closed",
        "last_mutation_sim_time": "last_touched",
    },
    "fixed": {
        "sim_time": "changed",
    },
    "membership": {
        "joined_sim_time": "joined",
        "left_sim_time": "left",
    },
}

#: Records structural columns whose value the producer may change after
#: creation (design doc § The structural-temporal surface).
_MUTABLE_RECORDS_STRUCTURAL_NAMES: Final[frozenset[str]] = frozenset(
    {"active", "deactivated_at", "last_mutation_sim_time"}
)

#: Records structural columns the contract pins as set once at creation.
_SET_ONCE_RECORDS_STRUCTURAL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "created_sim_time",
        "fork_path",
        "record_id",
        "record_index",
        "presentation_id",
        "origin",
        "origin_number",
    }
)


def structural_instant_columns(category: str) -> Mapping[str, StructuralInstant]:
    """
    The structural columns of a table category that carry a sim-time instant.

    Pure and emit-independent: the mapping is a property of the contract's
    pinned column layout for the category, not of any particular emit. A
    category's mapping is the same for every emit at the supported format
    version. Columns absent from the returned mapping carry no instant.

    Args:
        category: The sidecar table category — "fixed", "records", or
            "membership".

    Returns:
        Column name to the instant it names, for every instant-carrying
        structural column of the category. Empty for a category that pins
        none.

    Raises:
        ValueError: `category` is not a recognised table category. The
            category set is closed and validated when the sidecar is read, so
            an unrecognised value is a caller error, never emit data.
    """
    try:
        return _STRUCTURAL_INSTANT_COLUMNS_BY_CATEGORY[category]
    except KeyError:
        raise ValueError(f"'{category}' is not a recognised table category") from None


def records_structural_column_is_mutable(name: str) -> bool:
    """
    Whether a records-table structural column's value may change after the
    record is created.

    Answers the structural half of temporal mutability only, over a closed
    domain: the contract's pinned records structural columns. A
    `prop__<name>` column's mutability is declared per-emit by its sidecar
    temporal pair and is not answered here; a `ref_index__<name>` or
    `ref_kind__<name>` column tracks its sibling `prop__<name>` and follows
    the sibling's answer. A caller needing both halves classifies through
    the records-column taxonomy first — routing by family plus the
    taxonomy's sibling-prefix rule, since both sibling columns classify as
    `identity` — and asks each half in turn.

    Args:
        name: A records structural column name — one the records-column
            taxonomy classifies as `identity` (excluding the `ref_index__`
            and `ref_kind__` prefixes), `presentation`, or `lifecycle`.

    Returns:
        True when the column is one whose value the producer may change
        after creation; False when the contract pins it as set once.

    Raises:
        ValueError: `name` is not a records structural column — a
            `prop__<name>`, a `ref_index__<name>`, a `ref_kind__<name>`, or a
            name the contract does not pin. The structural set is closed;
            mutability of the open remainder is either the sidecar's question
            (`prop__`, `ref_index__`, `ref_kind__`) or nowhere guaranteed
            (a producer-added column), so a silent False would state a fact
            the contract does not hold.
    """
    if name in _MUTABLE_RECORDS_STRUCTURAL_NAMES:
        return True
    if name in _SET_ONCE_RECORDS_STRUCTURAL_NAMES:
        return False
    raise ValueError(f"'{name}' is not a records structural column")


def presentation_id_type(table: "TableSpec") -> str | None:
    """The declared type of a records table's `presentation_id` column.

    The one presentation-type lookup (vault O2.1): the reader's
    `_presentation_types` and every corrupter (over its working TableSpec,
    which `schema_drift` may have evolved) call it.

    Args:
        table: A records-category TableSpec.

    Returns:
        The column's declared type string, or None when the table carries no
        `presentation_id` column.
    """
    return next(
        (col.type for col in table.columns if col.name in _PRESENTATION_NAMES), None
    )


#: A DuckDB type name by shape: space-separated words, then at most one
#: parenthesized list of one or two unsigned integers; anchored at both ends.
_DECLARED_TYPE_NAME_RE: Final[re.Pattern[str]] = re.compile(
    r"\w+(?: \w+)*(?:\(\s*\d+\s*(?:,\s*\d+\s*)?\))?", re.ASCII
)


def is_declared_type_name(sql_type: str) -> bool:
    """Whether a sidecar-declared column type is a DuckDB type name by shape.

    An anchored grammar: one or more words of letters, digits and underscores
    separated by single spaces, optionally followed by one parenthesized list
    of one or two unsigned integers (e.g. 'BIGINT', 'UBIGINT', 'UUID', 'DATE',
    'TIMESTAMP WITH TIME ZONE', 'VARCHAR(12)', 'DECIMAL(18, 3)'), nothing
    after it. Not an allow-list: the contract lets a producer declare any
    DuckDB type (C2), so the gate keeps only what cannot be a type name.

    Args:
        sql_type: The declared type string.

    Returns:
        True when the string has the shape, False otherwise.
    """
    return _DECLARED_TYPE_NAME_RE.fullmatch(sql_type) is not None


def cast_to_declared_type(expr: str, sql_type: str, *, try_cast: bool) -> str:
    """`CAST(expr AS sql_type)` (or `TRY_CAST`) for a sidecar-declared type.

    The one cast rule for presentation keys (vault O2.3, sprint decision 4):
    every SQL that casts to a `presentation_id` type — `delete_rows`' least
    keys, `dangle_reference`'s mint, the orphan-key relation — splices the
    type through this function.

    Args:
        expr: A SQL expression or literal, already rendered.
        sql_type: The column's declared type.
        try_cast: True renders TRY_CAST, False CAST.

    Returns:
        The cast expression.

    Raises:
        SidecarStructureError: `sql_type` fails `is_declared_type_name`.
    """
    if not is_declared_type_name(sql_type):
        raise SidecarStructureError(
            f"declared column type {sql_type!r} is not a DuckDB type name;"
            " it cannot be spliced into a cast"
        )
    function = "TRY_CAST" if try_cast else "CAST"
    return f"{function}({expr} AS {sql_type})"

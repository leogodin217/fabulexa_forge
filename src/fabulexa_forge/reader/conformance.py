"""Conformance checks C1–C13 and C15–C26 for base-layer emits.

Independent reimplementation of the vendored base-format conformance procedure
(`contract/base-format.md` § Conformance procedure). Zero imports outside the
vendored contract. Reads the vendored JSON Schema and DuckDB catalog/data via
Emit.query; never raises on a conformance failure.
"""

from __future__ import annotations

import math
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, cast, get_args

import jsonschema
from jsonschema.exceptions import best_match

from fabulexa_forge._sql import quote_identifier as _quote_identifier
from fabulexa_forge._sql import sql_literal
from fabulexa_forge.reader._schema import _vendored_validator
from fabulexa_forge.reader.records_columns import (
    LIFECYCLE_RUN_PREFIX,
    LIFECYCLE_STATE_PREFIX,
    PROP_PREFIX,
    REF_INDEX_PREFIX,
    REF_KIND_PREFIX,
    lifecycle_state_property,
    records_column_role,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import (
        BranchEntry,
        EngineKindEntry,
        LifecycleEntry,
        OriginEntry,
        TableSpec,
        TypeEntry,
    )

from fabulexa_forge.reader.sidecar import ColumnSpec, Role, TemporalClass

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one conformance check (C1–C13, C15–C26).

    `passed` is the authoritative verdict; `messages` and `skips` are diagnostics
    and never decide pass/fail.
    """

    check: str  # one of _RECOGNIZED_IDS
    passed: bool
    messages: tuple[str, ...]  # failure detail; empty when passed
    skips: tuple[str, ...]  # parts deliberately not examined. Informational.


@dataclass(frozen=True)
class ConformanceReport:
    """Aggregate outcome of running every recognized check over one emit."""

    results: tuple[CheckResult, ...]  # one per check, in _RECOGNIZED_IDS order

    @property
    def ok(self) -> bool:
        """True iff every check passed."""
        return all(r.passed for r in self.results)


# ---------------------------------------------------------------------------
# Pinned spec (PS) — C4 and C5 fixed column lists
# The single sanctioned restatement; used only to check, never to discover.
# ---------------------------------------------------------------------------

# history: 6 required base columns
_PS_HISTORY_BASE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("fork_path", "VARCHAR"),
    ("kind", "VARCHAR"),
    ("record_id", "VARCHAR"),
    ("property", "VARCHAR"),
    ("sim_time", "BIGINT"),
    ("value", "VARCHAR"),
)

# records__K: 6 fixed prefix columns
_PS_RECORDS_PREFIX_COLUMNS: tuple[tuple[str, str], ...] = (
    ("fork_path", "VARCHAR"),
    ("record_id", "VARCHAR"),
    ("created_sim_time", "BIGINT"),
    ("active", "BOOLEAN"),
    ("deactivated_at", "BIGINT"),
    ("last_mutation_sim_time", "BIGINT"),
)

# records__K: the identity columns immediately following the (possibly
# shifted) lifecycle prefix (§ Records-category tables, positions 7-9).
# Nullability is not compared (existing C2/C5 stance).
_PS_RECORDS_IDENTITY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("record_index", "BIGINT"),
    ("origin", "VARCHAR"),
    ("origin_number", "BIGINT"),
)

# records__K: the types pinned for a reference's identity columns.
_PS_REF_KIND_TYPE: str = "VARCHAR"
_PS_REF_INDEX_TYPE: str = "BIGINT"

# records__K: column-name prefixes no records table may carry (C5).
_FORBIDDEN_RECORDS_PREFIXES: tuple[str, ...] = ("created_by_", "deactivated_by_")

# membership__K__p: the 5 fixed prefix columns (C4).
_PS_MEMBERSHIP_PREFIX_COLUMNS: tuple[tuple[str, str], ...] = (
    ("fork_path", "VARCHAR"),
    ("record_id", "VARCHAR"),
    ("joined_sim_time", "BIGINT"),
    ("left_sim_time", "BIGINT"),
    ("join_index", "BIGINT"),
)

# The three declared temporal_class values for C13's enum clause — sourced from
# the sidecar's own TemporalClass alias so the enum is stated once.
_TEMPORAL_CLASS_VALUES: frozenset[str] = frozenset(get_args(TemporalClass))

# The declared role values for C12's role clause, from the sidecar's Role alias.
_ROLE_VALUES: frozenset[str] = frozenset(get_args(Role))

# ---------------------------------------------------------------------------
# Pinned spec (PS) — the engine-written surface C12 holds a type to
# (§ Engine-written columns; § Membership-category tables → Which collections)
# ---------------------------------------------------------------------------

# The prefix of a lifecycle L's run column, prop__run__<L>.
PS_RUN_PREFIX: str = "prop__run__"

# A lifecycle L's column block: (column-name prefix before <L>, engine_written).
PS_LIFECYCLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("prop__state__", "lifecycle_state"),
    (PS_RUN_PREFIX, "lifecycle_run"),
    ("prop__entered__", "lifecycle_entered"),
)

# The engine_written value of a parent link's prop__<link> / ref_index__<link>.
PS_PARENT_LINK: str = "parent_link"

# capacity.form -> (its column block, the block's engine_written, its collections).
_PS_CAPACITY_FORMS: dict[str, tuple[tuple[str, ...], str, tuple[str, ...]]] = {
    "units": (
        (
            "prop__capacity__units",
            "prop__capacity__allocated",
            "prop__capacity__retiring",
            "prop__capacity__queue",
            "ref_index__capacity__queue",
        ),
        "capacity",
        ("capacity__holders",),
    ),
    "booking": (
        (
            "prop__booking__slot_interval",
            "prop__booking__horizon",
            "prop__booking__min_lead",
            "prop__booking__discipline",
            "prop__booking__window",
            "prop__booking__next_opening",
            "prop__booking__retiring",
        ),
        "booking_supply",
        ("booking__free_list", "booking__supply_modulations"),
    ),
}

# The type of each lifecycle column and whether it is never NULL, by its
# engine_written tag (its name carries the lifecycle).
_PS_LIFECYCLE_COLUMN_CONTRACT: dict[str, tuple[str, bool]] = {
    "lifecycle_state": ("VARCHAR", False),
    "lifecycle_run": ("BIGINT", True),
    "lifecycle_entered": ("BIGINT", False),
}

# The type of each capacity and booking-supply column and whether it is never
# NULL, by name.
_PS_SUPPLY_COLUMN_CONTRACT: dict[str, tuple[str, bool]] = {
    "prop__capacity__units": ("BIGINT", True),
    "prop__capacity__allocated": ("BIGINT", True),
    "prop__capacity__retiring": ("BOOLEAN", True),
    "prop__capacity__open": ("BOOLEAN", True),
    "prop__capacity__queue": ("VARCHAR", True),
    "ref_index__capacity__queue": ("BIGINT", True),
    "prop__booking__slot_interval": ("BIGINT", True),
    "prop__booking__horizon": ("BIGINT", True),
    "prop__booking__min_lead": ("BIGINT", False),
    "prop__booking__discipline": ("VARCHAR", True),
    "prop__booking__window": ("VARCHAR", False),
    "prop__booking__next_opening": ("BIGINT", True),
    "prop__booking__retiring": ("BOOLEAN", True),
}

# A gated unit-capacity type's open column, and the units-block column it
# follows in schema order. The anchor sits only in the units block, so a gated
# booking type expects no open column.
_PS_CAPACITY_OPEN: str = "prop__capacity__open"
_PS_CAPACITY_OPEN_AFTER: str = "prop__capacity__retiring"

# The role collections of a type with lifecycles, in order (C12, C18).
PS_ROLE_COLLECTIONS: tuple[str, ...] = ("roles__bound", "roles__output")

# The presence collection of a type with an occupying state.
_PS_PRESENCE_COLLECTION: str = "presence__claims"

# Each engine-written collection's membership-entry engine_written.
_PS_COLLECTION_ENGINE_WRITTEN: dict[str, str] = {
    "roles__bound": "roles",
    "roles__output": "roles",
    "capacity__holders": "capacity",
    "booking__free_list": "booking_supply",
    "booking__supply_modulations": "booking_supply",
    "presence__claims": "presence",
}

# A property name containing this is engine-written (no author name does).
_PS_ENGINE_NAME_MARK: str = "__"

# ---------------------------------------------------------------------------
# Pinned spec (PS) — the lifecycle and origin columns C18 and C19 read
# ---------------------------------------------------------------------------

# A role binding's element columns (§ Lifecycle columns).
PS_ROLE_LIFECYCLE_COLUMN: str = "elem__lifecycle"
PS_ROLE_RUN_COLUMN: str = "elem__run"

# The role a binding names and the kind of the record it holds, on a role
# collection and on a decision's bindings (C12, C18).
PS_ROLE_NAME_COLUMN: str = "elem__role_name"
PS_ROLE_KIND_COLUMN: str = "member__bound__kind"

# The (record kind, collection) of a decision's bindings (C18).
PS_DECISION_BINDINGS: tuple[str, str] = ("engine__decision", "bindings")

# The engine kinds whose rows name a lifecycle run of a subject, each with
# whether only rows carrying a lifecycle are held (C18).
PS_LIFECYCLE_ENGINE_KINDS: tuple[tuple[str, bool], ...] = (
    ("engine__decision", False),
    ("engine__waiter", True),
)

# The columns C18 reads on those engine kinds' tables.
PS_ENGINE_LIFECYCLE_COLUMN: str = "prop__lifecycle"
PS_ENGINE_RUN_COLUMN: str = "prop__run"
PS_ENGINE_SUBJECT_COLUMN: str = "prop__subject"
PS_ENGINE_SUBJECT_KIND_COLUMN: str = "ref_kind__subject"

# The origin form whose rows carry no origin_number, and every engine row's origin.
PS_LISTED_FORM: str = "listed"
PS_ENGINE_ORIGIN: str = "engine"

# ---------------------------------------------------------------------------
# Pinned spec (PS) — the instants C21 holds to the slice
# ---------------------------------------------------------------------------

# The contract's one fixed-category table.
_PS_HISTORY_TABLE: str = "history"

# The columns that record an instant already reached, by table category; a
# records table's lifecycle_entered columns are such columns too.
_PS_REACHED_INSTANTS: dict[str, tuple[str, ...]] = {
    "records": ("created_sim_time", "last_mutation_sim_time", "deactivated_at"),
    "membership": ("joined_sim_time", "left_sim_time"),
}
_PS_HISTORY_INSTANTS: tuple[str, ...] = ("sim_time",)

# ---------------------------------------------------------------------------
# Pinned spec (PS) — the cells C24 and C25 hold
# ---------------------------------------------------------------------------

# The structural columns the contract lists as never NULL (C24).
_PS_HISTORY_NEVER_NULL: tuple[str, ...] = (
    "fork_path",
    "kind",
    "record_id",
    "property",
    "sim_time",
)
_PS_NEVER_NULL: dict[str, tuple[str, ...]] = {
    "records": (
        "fork_path",
        "record_id",
        "created_sim_time",
        "active",
        "last_mutation_sim_time",
        "record_index",
        "origin",
    ),
    "membership": ("fork_path", "record_id", "joined_sim_time", "join_index"),
}

# A history row's value, and the cells a failing one is named by (C24).
_PS_HISTORY_VALUE: str = "value"
_PS_HISTORY_CONTEXT: tuple[str, ...] = ("kind", "property", "sim_time")

# The types a `min` or `max` may stand on, and the span of a BIGINT a bound
# is clamped to (C24).
_PS_BOUNDED_TYPES: frozenset[str] = frozenset({"BIGINT", "DOUBLE"})
_PS_BIGINT_SPAN: int = 2**63

# The presentation column, the cells C25 reads, and the columns each
# `unique_within` keeps a value unique within.
_PS_PRESENTATION_ID: str = "presentation_id"
_PS_PRESENTATION_READ: tuple[str, ...] = ("fork_path", "record_id", "presentation_id")
_PS_PRESENTATION_SCOPES: dict[str, tuple[str, ...]] = {
    "emit": ("presentation_id",),
    "branch": ("fork_path", "presentation_id"),
}

# ---------------------------------------------------------------------------
# Pinned spec (PS) — the holds and waits C26 reads
# ---------------------------------------------------------------------------

# A unit-capacity type's holders collection, and the queue's waiters.
_PS_HOLDERS_PROPERTY: str = "capacity__holders"
_PS_WAITERS: tuple[str, str] = ("engine__queue", "waiters")

# The engine kind whose rows are waits for a booking.
_PS_ENGINE_WAITER: str = "engine__waiter"

# The member pair naming a hold's or a wait's record.
_PS_SUBJECT_KIND: str = "member__subject__kind"
_PS_SUBJECT_ID: str = "member__subject__id"

# A membership row's instants.
_PS_JOINED: str = "joined_sim_time"
_PS_LEFT: str = "left_sim_time"

# The engine__waiter columns C26 reads, its status series and the status of a
# wait still going on.
_PS_REQUESTED_AT: str = "prop__requested_at"
_PS_BOOK_RULE: str = "prop__book_rule"
PS_WAITER_STATUS: str = "status"
_PS_WAITING: str = "waiting"

# A records row's end, as C26 reads the record a hold or a wait names.
_PS_HOLDER_READ: tuple[str, ...] = ("fork_path", "record_id", "deactivated_at")

# A records row's identity, as C10 and C18 join a row of another table to it.
_IDENTITY_READ: tuple[str, ...] = ("fork_path", "record_id")

# ---------------------------------------------------------------------------
# Catalog-probe helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _CatalogSnapshot:
    """The catalog of one emit, read once for a `validate` or `run_check`.

    The emit's connection is read-only and no check writes to it, so the
    catalog cannot change while the checks run.
    """

    emit: "Emit"
    tables: frozenset[str]
    columns: "Mapping[str, tuple[tuple[str, str], ...]]"
    """Table name -> its (column_name, data_type) pairs, ordered by ordinal."""


# The snapshot in place while a `validate` or `run_check` runs; None outside
# one. It holds one emit's catalog and is released when the run ends, so it
# never grows with the number of emits validated or checks run.
_CATALOG: ContextVar[_CatalogSnapshot | None] = ContextVar("_CATALOG", default=None)


def _read_catalog(emit: "Emit") -> _CatalogSnapshot:
    """Read the emit's table names and every table's columns, one query each.

    The `run.duckdb` catalog alone: a relation staged on the emit's connection
    (`Emit.register_staged`) is a table of the temporary catalog, whose schema
    is named `main` too.

    Args:
        emit: An open emit.

    Returns:
        The snapshot the catalog probes serve from.
    """
    tables = emit.query(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = 'main'",
        (),
    )
    columns: dict[str, list[tuple[str, str]]] = {}
    for table_name, column_name, data_type in emit.query(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_catalog = current_database() AND table_schema = 'main' "
        "ORDER BY table_name, ordinal_position",
        (),
    ):
        columns.setdefault(str(table_name), []).append(
            (str(column_name), str(data_type))
        )
    return _CatalogSnapshot(
        emit=emit,
        tables=frozenset(str(row[0]) for row in tables),
        columns={name: tuple(pairs) for name, pairs in columns.items()},
    )


@contextmanager
def _catalog_snapshot(emit: "Emit") -> "Iterator[None]":
    """Read the catalog once and serve every catalog probe of the body from it.

    A snapshot already in place for the same emit (a `run_check` inside
    `validate`) is kept; a snapshot this call reads is released on exit, on an
    error too.

    Args:
        emit: An open emit.

    Yields:
        None, with the emit's snapshot in place.
    """
    snapshot = _CATALOG.get()
    if snapshot is not None and snapshot.emit is emit:
        yield
        return
    token = _CATALOG.set(_read_catalog(emit))
    try:
        yield
    finally:
        _CATALOG.reset(token)


def _catalog(emit: "Emit") -> _CatalogSnapshot:
    """The snapshot of `emit`'s catalog `run_check` put in place."""
    snapshot = _CATALOG.get()
    assert snapshot is not None and snapshot.emit is emit
    return snapshot


def _catalog_tables(emit: "Emit") -> set[str]:
    """Return the set of table names present in the DuckDB catalog.

    Args:
        emit: An open emit, its catalog snapshot in place.

    Returns:
        The set of table names in the catalog.
    """
    return set(_catalog(emit).tables)


def _catalog_columns(emit: "Emit", table_name: str) -> list[tuple[str, str]]:
    """Return the (column_name, data_type) list for a table, ordered by ordinal.

    Args:
        emit: An open emit, its catalog snapshot in place.
        table_name: The DuckDB table name to introspect.

    Returns:
        Ordered list of (name, data_type) pairs; empty for a table the catalog
        lacks.
    """
    return list(_catalog(emit).columns.get(table_name, ()))


def _catalog_row_count(emit: "Emit", table_name: str) -> int:
    """Return the row count for a table.

    Args:
        emit: An open emit.
        table_name: The DuckDB table name.

    Returns:
        Row count as integer.
    """
    quoted = _quote_identifier(table_name)
    rows = emit.query(f"SELECT count(*) FROM {quoted}", ())
    val = rows[0][0]
    assert isinstance(val, (int, str))
    return int(val)


def _catalog_ready(
    emit: "Emit",
    catalog_tables: set[str],
    table_name: str,
    columns: tuple[str, ...],
    check: str,
    skips: list[str],
) -> bool:
    """Whether the catalog carries `table_name` with every one of `columns`.

    A sidecar-named table or column the catalog lacks is C2's failure; the
    calling data check records a skip and does not query.

    Args:
        emit: An open emit.
        catalog_tables: Pre-fetched set of table names in the catalog.
        table_name: The table the caller is about to query.
        columns: The columns the caller's query reads.
        check: The calling check's id, for the skip note.
        skips: Accumulator; a skip note is appended when the table or a column
            is absent.

    Returns:
        True iff the query can run.
    """
    if table_name not in catalog_tables:
        skips.append(f"{check}: table {table_name!r} absent from catalog — skipped")
        return False
    present = {name for name, _ in _catalog_columns(emit, table_name)}
    missing = [column for column in columns if column not in present]
    if missing:
        skips.append(
            f"{check}: table {table_name!r} lacks columns {missing!r} in the "
            f"catalog — skipped"
        )
        return False
    return True


def _columns_declared(
    table_spec: "TableSpec", columns: tuple[str, ...], check: str, messages: list[str]
) -> bool:
    """Whether the sidecar declares every one of `columns` on the table. An
    undeclared one fails the check on a table with rows; on an empty table no
    row breaks anything.

    Args:
        table_spec: The table the caller is about to read.
        columns: The columns the caller's query reads.
        check: The calling check's id, for the message.
        messages: Accumulator for failure messages.

    Returns:
        True iff every column is declared.
    """
    declared = {c.name for c in table_spec.columns}
    missing = [column for column in columns if column not in declared]
    if table_spec.rows > 0:
        messages.extend(
            f"{check}: table {table_spec.name!r} lacks column {column!r}"
            for column in missing
        )
    return not missing


def records_by_kind(tables: tuple["TableSpec", ...]) -> dict[str, "TableSpec"]:
    """Each kind's records table entry, the first in sidecar order.

    Args:
        tables: The sidecar's table entries.

    Returns:
        record_kind -> its records-category table entry.
    """
    by_kind: dict[str, TableSpec] = {}
    for table_spec in tables:
        if table_spec.category == "records" and table_spec.record_kind is not None:
            by_kind.setdefault(table_spec.record_kind, table_spec)
    return by_kind


# ---------------------------------------------------------------------------
# Type normalization for C2
# ---------------------------------------------------------------------------


def normalize_type(type_str: str) -> str:
    """Normalize a DuckDB type literal for comparison.

    Uppercases and collapses internal whitespace.

    Args:
        type_str: A DuckDB type literal string.

    Returns:
        Normalized type string.
    """
    return re.sub(r"\s+", " ", type_str.upper().strip())


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------


def _check_c1(emit: "Emit") -> CheckResult:
    """C1: base.json validates against the unmodified vendored JSON Schema.

    The schema's top level and column object are open, so an unknown top-level
    member or column attribute validates and records nothing; a registry entry
    or table entry is closed, so an unknown member there fails C1.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C1.
    """
    messages: list[str] = []
    try:
        instance = cast("Mapping[str, Any]", emit.sidecar.raw)
        error = best_match(_vendored_validator().iter_errors(instance))
    except jsonschema.SchemaError as exc:
        messages.append(f"schema error: {exc.message}")
    else:
        if error is not None:
            messages.append(str(error.message))

    return CheckResult(
        check="C1",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


def _check_c2(emit: "Emit") -> CheckResult:
    """C2: DuckDB catalog (table set, column order+types, row counts) matches sidecar.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C2.
    """
    messages: list[str] = []

    catalog_table_set = _catalog_tables(emit)
    sidecar_tables = emit.sidecar.tables()
    sidecar_table_names = {t.name for t in sidecar_tables}

    # Tables in catalog but not in sidecar
    for name in sorted(catalog_table_set - sidecar_table_names):
        messages.append(f"catalog table '{name}' not declared in sidecar")

    # Tables in sidecar but not in catalog
    for name in sorted(sidecar_table_names - catalog_table_set):
        messages.append(f"sidecar table '{name}' absent from catalog")

    # For each table present in both: compare columns and row count
    for table_spec in sidecar_tables:
        tname = table_spec.name
        if tname not in catalog_table_set:
            continue  # already reported as missing

        cat_cols = _catalog_columns(emit, tname)
        sc_cols: list[ColumnSpec] = list(table_spec.columns)

        if len(cat_cols) != len(sc_cols):
            # Identify the surplus/missing column
            cat_names = [c[0] for c in cat_cols]
            sc_names = [c.name for c in sc_cols]
            cat_set = set(cat_names)
            sc_set = set(sc_names)
            for surplus in sorted(cat_set - sc_set):
                messages.append(
                    f"table '{tname}': catalog has surplus column '{surplus}'"
                )
            for missing in sorted(sc_set - cat_set):
                messages.append(
                    f"table '{tname}': sidecar column '{missing}' absent from catalog"
                )
            if cat_set == sc_set:
                # Same columns but different cardinality (duplicates) — report count
                messages.append(
                    f"table '{tname}': column count mismatch "
                    f"(catalog={len(cat_cols)}, sidecar={len(sc_cols)})"
                )
        else:
            # Same cardinality — compare element-wise by ordinal position
            for idx, (cat_col, sc_col) in enumerate(zip(cat_cols, sc_cols)):
                cat_name, cat_type = cat_col
                if cat_name != sc_col.name:
                    messages.append(
                        f"table '{tname}' col[{idx}]: name mismatch "
                        f"(catalog={cat_name!r}, sidecar={sc_col.name!r})"
                    )
                elif normalize_type(cat_type) != normalize_type(sc_col.type):
                    messages.append(
                        f"table '{tname}' col[{idx}] '{sc_col.name}': type mismatch "
                        f"(catalog={cat_type!r}, sidecar={sc_col.type!r})"
                    )

        # Row count check. The table's catalog presence is probed above (the only
        # thing COUNT(*) needs), so a failure here is operational and propagates
        # as RunDatabaseError per validate()'s contract — never re-labelled as a
        # conformance message.
        actual_rows = _catalog_row_count(emit, tname)
        if actual_rows != table_spec.rows:
            messages.append(
                f"table '{tname}': row count mismatch "
                f"(catalog={actual_rows}, sidecar={table_spec.rows})"
            )

    return CheckResult(
        check="C2",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


def _check_c3_registry_tables(
    tables: tuple["TableSpec", ...],
    types: frozenset[str],
    engine_kinds: frozenset[str],
    messages: list[str],
) -> None:
    """C3's registry clauses over the table set.

    No name keys both registries; every records/membership entry's record_kind
    is a kind and its engine_owned equals membership of engine_kinds; name
    composition; every kind has records__<kind>.

    Args:
        tables: The sidecar's table entries.
        types: The `types` registry's names.
        engine_kinds: The `engine_kinds` registry's names.
        messages: Accumulator; failures are appended here.
    """
    kinds = types | engine_kinds
    for name in sorted(types & engine_kinds):
        messages.append(f"C3: {name!r} is a key of both types and engine_kinds")

    for table_spec in tables:
        if table_spec.category not in ("records", "membership"):
            continue
        tname = table_spec.name
        rk = table_spec.record_kind
        if rk not in kinds:
            messages.append(
                f"C3: table {tname!r}: record_kind {rk!r} is not a kind "
                f"(a key of types or engine_kinds)"
            )
            continue
        expected_owned = rk in engine_kinds
        if table_spec.engine_owned is not expected_owned:
            messages.append(
                f"C3: table {tname!r}: engine_owned is {table_spec.engine_owned!r}, "
                f"expected {expected_owned!r} (record_kind {rk!r} "
                f"{'is' if expected_owned else 'is not'} an engine kind)"
            )
        if table_spec.category == "records":
            expected = f"records__{rk}"
        else:
            expected = f"membership__{rk}__{table_spec.property}"
        if tname != expected:
            messages.append(
                f"C3: table {tname!r}: name does not compose from its "
                f"{table_spec.category} entry (expected {expected!r})"
            )


def _check_c3_kind_tables(
    tables: tuple["TableSpec", ...],
    collections: dict[str, tuple[str, ...]],
    messages: list[str],
) -> None:
    """C3's per-kind clauses: records__<kind> exists, and the kind's membership
    tables' properties equal its registry `collections`.

    Args:
        tables: The sidecar's table entries.
        collections: Kind name -> its registry `collections`.
        messages: Accumulator; failures are appended here.
    """
    records_kinds = {t.record_kind for t in tables if t.category == "records"}
    for kind in sorted(collections):
        if kind not in records_kinds:
            messages.append(f"C3: kind {kind!r} has no table 'records__{kind}'")
        table_properties = sorted(
            str(t.property)
            for t in tables
            if t.category == "membership" and t.record_kind == kind
        )
        if table_properties != sorted(collections[kind]):
            messages.append(
                f"C3: kind {kind!r}: membership table properties "
                f"{table_properties!r} != its collections "
                f"{sorted(collections[kind])!r}"
            )


def check_c3_column(
    table_spec: "TableSpec",
    idx: int,
    kinds: frozenset[str],
    owner_columns: frozenset[str] | None,
    messages: list[str],
) -> None:
    """C3's column-entry clauses for one column of one table.

    Args:
        table_spec: The owning table entry.
        idx: The column's position in the table's column list.
        kinds: Every kind name (types and engine kinds).
        owner_columns: The column names of the owning kind's records table, or
            None when the sidecar declares none.
        messages: Accumulator; failures are appended here.
    """
    tname = table_spec.name
    columns = table_spec.columns
    col = columns[idx]
    where = f"C3: table {tname!r} column {col.name!r}"
    if col.references is not None and col.references not in kinds:
        messages.append(f"{where}: references {col.references!r} is not a kind")
    for listed in col.references_kinds or ():
        if listed not in kinds:
            messages.append(f"{where}: references_kinds entry {listed!r} is not a kind")
    if col.references_kind_column is not None:
        if not col.name.startswith(PROP_PREFIX):
            messages.append(
                f"{where}: carries references_kind_column but is not a prop__ column"
            )
        else:
            expected = REF_KIND_PREFIX + col.name[len(PROP_PREFIX) :]
            following = columns[idx + 1].name if idx + 1 < len(columns) else None
            if col.references_kind_column != expected or following != expected:
                messages.append(
                    f"{where}: references_kind_column "
                    f"{col.references_kind_column!r} must be {expected!r}, the "
                    f"name of the column after it (got {following!r})"
                )
    if col.ids_of_kind_in is not None and (
        owner_columns is None or col.ids_of_kind_in not in owner_columns
    ):
        messages.append(
            f"{where}: ids_of_kind_in {col.ids_of_kind_in!r} names no column of "
            f"'records__{table_spec.record_kind}'"
        )


def _check_c3(emit: "Emit") -> CheckResult:
    """C3: required tables, registry names and reference targets (sidecar only).

    the fixed-category tables are exactly history; no name keys both `types` and
    `engine_kinds`; every records/membership entry's record_kind is a kind and
    its engine_owned equals membership of engine_kinds; name composition;
    every kind has records__<kind> and exactly its registry `collections` as
    membership tables; every `references` / `references_kinds` entry is a
    kind; a `references_kind_column` names `ref_kind__<n>`, the next column;
    an `ids_of_kind_in` names a column of the owning kind's records table. One
    message per violation, naming table, column and clause.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C3.
    """
    messages: list[str] = []
    sidecar = emit.sidecar
    tables = sidecar.tables()
    fixed = sorted(t.name for t in tables if t.category == "fixed")
    if fixed != ["history"]:
        messages.append(f"C3: the fixed tables are {fixed!r}, expected ['history']")

    types = frozenset(sidecar.types())
    engine_kinds = frozenset(sidecar.engine_kinds())
    _check_c3_registry_tables(tables, types, engine_kinds, messages)

    collections = {name: entry.collections for name, entry in sidecar.types().items()}
    for name, engine_entry in sidecar.engine_kinds().items():
        collections.setdefault(name, engine_entry.collections)
    _check_c3_kind_tables(tables, collections, messages)

    records_columns = {
        t.record_kind: frozenset(c.name for c in t.columns)
        for t in tables
        if t.category == "records"
    }
    for table_spec in tables:
        owner_columns = records_columns.get(table_spec.record_kind)
        for idx in range(len(table_spec.columns)):
            check_c3_column(
                table_spec, idx, types | engine_kinds, owner_columns, messages
            )

    return CheckResult(
        check="C3",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


def _check_pinned_columns(
    tname: str,
    cols: list[ColumnSpec],
    pinned: tuple[tuple[str, str], ...],
    start: int,
    messages: list[str],
) -> None:
    """Compare `cols[start:]` position by position against a pinned column list.

    Args:
        tname: Table name (for error messages).
        cols: The table's ordered sidecar columns.
        pinned: The (name, type) pairs the positions from `start` must carry.
        start: The position of `pinned[0]`.
        messages: Accumulator; failures are appended here.
    """
    for offset, (ps_name, ps_type) in enumerate(pinned):
        idx = start + offset
        if idx >= len(cols):
            messages.append(
                f"table '{tname}' col[{idx}]: missing (spec={ps_name!r} {ps_type})"
            )
            continue
        sc_col = cols[idx]
        if sc_col.name != ps_name:
            messages.append(
                f"table '{tname}' col[{idx}]: name mismatch "
                f"(got={sc_col.name!r}, spec={ps_name!r})"
            )
        elif normalize_type(sc_col.type) != normalize_type(ps_type):
            messages.append(
                f"table '{tname}' col[{idx}] '{ps_name}': type mismatch "
                f"(got={sc_col.type!r}, spec={ps_type!r})"
            )


def _check_c4(emit: "Emit") -> CheckResult:
    """C4: history columns 1-6 exactly; every membership table begins
    (fork_path VARCHAR, record_id VARCHAR, joined_sim_time BIGINT,
    left_sim_time BIGINT, join_index BIGINT).

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C4.
    """
    messages: list[str] = []
    for table_spec in emit.sidecar.tables():
        cols = list(table_spec.columns)
        if table_spec.name == "history":
            _check_pinned_columns(
                "history", cols, _PS_HISTORY_BASE_COLUMNS, 0, messages
            )
            surplus = cols[len(_PS_HISTORY_BASE_COLUMNS) :]
            for offset, col in enumerate(surplus, start=len(_PS_HISTORY_BASE_COLUMNS)):
                messages.append(
                    f"table 'history' col[{offset}] '{col.name}': history carries "
                    f"columns 1..6 and no others"
                )
        elif table_spec.category == "membership":
            _check_pinned_columns(
                table_spec.name, cols, _PS_MEMBERSHIP_PREFIX_COLUMNS, 0, messages
            )

    return CheckResult(
        check="C4",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


def _consume_identity_columns(
    tname: str,
    cols: list[ColumnSpec],
    pos: int,
    siblings: tuple[tuple[str, str], ...],
    messages: list[str],
) -> int:
    """Consume a reference's required identity columns starting at `pos`.

    Each sibling must sit at the next position with its pinned type; the first
    one absent there is reported and ends consumption, so the column found in
    its place is judged as the next property-block column.

    Args:
        tname: Table name (for error messages).
        cols: The table's ordered sidecar columns.
        pos: The position the first sibling must occupy.
        siblings: The (name, type) pairs required, in order.
        messages: Accumulator; failures are appended here.

    Returns:
        The position after the last consumed sibling.
    """
    for name, ps_type in siblings:
        if pos >= len(cols) or cols[pos].name != name:
            got = cols[pos].name if pos < len(cols) else None
            messages.append(
                f"table '{tname}' col[{pos}]: expected reference identity column "
                f"{name!r} (got={got!r})"
            )
            return pos
        if normalize_type(cols[pos].type) != normalize_type(ps_type):
            messages.append(
                f"table '{tname}' col[{pos}] '{name}': type mismatch "
                f"(got={cols[pos].type!r}, spec={ps_type!r})"
            )
        pos += 1
    return pos


def _check_c5_property_block(
    tname: str,
    cols: list[ColumnSpec],
    start: int,
    messages: list[str],
) -> None:
    """Check the property block from `start`: prop__<name> columns, each
    followed by its reference identity columns.

    An entry carrying `references_kind_column` is followed by ref_kind__<name>
    VARCHAR then ref_index__<name> BIGINT; an entry carrying `references` by an
    optional ref_index__<name> BIGINT; any other entry by nothing. The sibling
    names derive from the prop__ column's own name. Every column is classified
    through `records_column_role`: a no-role name fails loudly; a column that
    classifies but is not a prop__ column at this position (a duplicated
    identity/lifecycle name, a ref_index__ with no reference before it, …)
    fails the block-shape clause. A created_by_* / deactivated_by_* name is
    left to `_check_c5_table`'s own clause.

    Args:
        tname: Table name (for error messages).
        cols: The table's ordered sidecar columns.
        start: The position of the block's first column.
        messages: Accumulator; failures are appended here.
    """
    pos = start
    while pos < len(cols):
        col = cols[pos]
        pos += 1
        if col.name.startswith(_FORBIDDEN_RECORDS_PREFIXES):
            continue
        role = records_column_role(col.name)
        if role is None:
            messages.append(
                f"table '{tname}' col[{pos - 1}] '{col.name}': column matches no "
                f"records-column taxonomy role"
            )
            continue
        if role != "payload":
            messages.append(
                f"table '{tname}' col[{pos - 1}] '{col.name}': expected a prop__ "
                f"column in the property block (classifies as {role!r})"
            )
            continue
        suffix = col.name[len(PROP_PREFIX) :]
        ref_index = (REF_INDEX_PREFIX + suffix, _PS_REF_INDEX_TYPE)
        if col.references_kind_column is not None:
            ref_kind = (REF_KIND_PREFIX + suffix, _PS_REF_KIND_TYPE)
            pos = _consume_identity_columns(
                tname, cols, pos, (ref_kind, ref_index), messages
            )
        elif (
            col.references is not None
            and pos < len(cols)
            and cols[pos].name == ref_index[0]
        ):
            pos = _consume_identity_columns(tname, cols, pos, (ref_index,), messages)


def _check_c5_table(
    tname: str,
    cols: list[ColumnSpec],
    messages: list[str],
) -> None:
    """Check C5 shape for a single records table column list.

    Columns 1-2 are (fork_path, record_id); an optional presentation_id at
    column 3 (scalar; its type is the sidecar's, not pinned — C2 guarantees
    sidecar/catalog agreement) shifts the rest by one; then the lifecycle
    prefix (created_sim_time, active, deactivated_at, last_mutation_sim_time);
    then record_index BIGINT, origin VARCHAR, origin_number BIGINT; then the
    property block (`_check_c5_property_block`). No column is named
    created_by_* or deactivated_by_*. A presentation_id anywhere but column 3
    displaces a pinned column or lands in the property block, and fails.

    Args:
        tname: Table name (for error messages).
        cols: Ordered column list (from the sidecar).
        messages: Accumulator; failures are appended here.
    """
    head_ps = _PS_RECORDS_PREFIX_COLUMNS[:2]  # fork_path, record_id
    # tail = created_sim_time, active, deactivated_at, last_mutation_sim_time
    tail_ps = _PS_RECORDS_PREFIX_COLUMNS[2:]

    has_pid = len(cols) > len(head_ps) and cols[len(head_ps)].name == "presentation_id"
    tail_start = len(head_ps) + (1 if has_pid else 0)
    identity_start = tail_start + len(tail_ps)

    _check_pinned_columns(tname, cols, head_ps, 0, messages)
    _check_pinned_columns(tname, cols, tail_ps, tail_start, messages)
    _check_pinned_columns(
        tname, cols, _PS_RECORDS_IDENTITY_COLUMNS, identity_start, messages
    )
    _check_c5_property_block(
        tname, cols, identity_start + len(_PS_RECORDS_IDENTITY_COLUMNS), messages
    )

    for idx, col in enumerate(cols):
        if col.name.startswith(_FORBIDDEN_RECORDS_PREFIXES):
            messages.append(
                f"table '{tname}' col[{idx}] '{col.name}': no records column is "
                f"named created_by_* or deactivated_by_*"
            )


def _check_c5(emit: "Emit") -> CheckResult:
    """C5: records__K shape, read from the sidecar's column lists.

    Per records table: (fork_path, record_id), optional presentation_id at
    column 3, the lifecycle prefix, then record_index BIGINT, origin VARCHAR,
    origin_number BIGINT; then prop__<n> columns, each followed by
    ref_kind__<n> VARCHAR then ref_index__<n> BIGINT when its entry carries
    references_kind_column, an optional ref_index__<n> BIGINT otherwise; no
    created_by_* / deactivated_by_* column. Messages name table, position and
    column. C2's element-wise catalog/sidecar agreement is the sole catalog
    carrier.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C5.
    """
    messages: list[str] = []
    for table_spec in emit.sidecar.tables():
        if table_spec.category == "records":
            _check_c5_table(table_spec.name, list(table_spec.columns), messages)

    return CheckResult(
        check="C5",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


# ---------------------------------------------------------------------------
# CSV codec (C6)
# ---------------------------------------------------------------------------

ROUND_TRIPPABLE_TYPES: frozenset[str] = frozenset(
    {"BIGINT", "DOUBLE", "BOOLEAN", "VARCHAR"}
)


def to_csv_text(value: object, duckdb_type: str) -> str:
    """Re-encode a DuckDB-native Python value to its base-layer CSV-text form.

    Reimplemented independently of the producer's codec; agreement is a conformance
    requirement, not a code dependency. Maps by DuckDB type literal:

    - BIGINT  → str(int)
    - DOUBLE  → repr(float)
    - BOOLEAN → "true" / "false" (lowercase)
    - VARCHAR → identity (value is already text)

    Args:
        value: A value as returned by Emit.query for the column (DuckDB-native type).
        duckdb_type: The column's DuckDB type literal from ColumnSpec.type.

    Returns:
        The text encoding of value for the given type.

    Raises:
        ValueError: duckdb_type is outside {BIGINT, DOUBLE, BOOLEAN, VARCHAR}.
    """
    norm = duckdb_type.upper().strip()
    if norm == "BIGINT":
        assert isinstance(value, (int, str))
        return str(int(value))
    if norm == "DOUBLE":
        assert isinstance(value, (int, float, str))
        return repr(float(value))
    if norm == "BOOLEAN":
        return "true" if value else "false"
    if norm == "VARCHAR":
        return str(value)
    raise ValueError(
        f"type {duckdb_type!r} is not text-round-trippable; "
        f"supported: BIGINT, DOUBLE, BOOLEAN, VARCHAR"
    )


def _sql_csv_text(cell_expr: str, duckdb_type: str) -> str | None:
    """The SQL expression rendering a non-NULL cell as `to_csv_text` does, for
    the types SQL renders exactly.

    Args:
        cell_expr: The SQL expression of the cell.
        duckdb_type: The cell's DuckDB type literal.

    Returns:
        The VARCHAR expression; None for DOUBLE, whose text only the codec's
        `repr` gives, and for a type `to_csv_text` does not encode.
    """
    norm = duckdb_type.upper().strip()
    if norm == "BIGINT":
        return f"CAST({cell_expr} AS VARCHAR)"
    if norm == "BOOLEAN":
        return f"CASE WHEN {cell_expr} THEN 'true' ELSE 'false' END"
    if norm == "VARCHAR":
        return cell_expr
    return None


def _c6_may_fail(cell_expr: str, cell_type: str, history_value_type: str) -> str:
    """The C6 filter keeping only the rows whose verdict the codec may fail.

    A row may fail when it has no records row, when exactly one of its
    history value and cell is NULL, or when SQL's text of the cell differs from
    the history value. The texts are compared as bytes, as the codec compares
    them: a VARCHAR comparison would honour a column's collation, which the
    catalog's `data_type` does not show. Where SQL cannot render the cell as
    the codec does (a DOUBLE), or history.value is not VARCHAR (so SQL would
    cast where the codec compares text to a value of another type), every row
    is left to the codec.

    Its NULL tests read the outer join of `latest` to the records table and
    sit in the filter above that join; DuckDB pushes none of them into a scan,
    so 1.3.2's wrong answer to a pushed-down NULL test cannot reach them.

    Args:
        cell_expr: The SQL expression of the records cell.
        cell_type: The cell's DuckDB type literal, as the codec reads it.
        history_value_type: The catalog type of history.value.

    Returns:
        A predicate over `l` (the latest history row) and `r` (its records row).
    """
    encoded = _sql_csv_text(cell_expr, cell_type)
    if encoded is None or normalize_type(history_value_type) != "VARCHAR":
        return "TRUE"
    return (
        f'r."record_id" IS NULL OR (l.val IS NULL) <> ({cell_expr} IS NULL) '
        f"OR encode(l.val) <> encode({encoded})"
    )


# ---------------------------------------------------------------------------
# Data checks (C6–C10)
# ---------------------------------------------------------------------------


def _check_c6(emit: "Emit") -> CheckResult:
    """C6: history-tracked property round-trip.

    For every (fork_path, kind, record_id, property) series in history, the latest
    pre-slice history.value decodes to the same Python value as
    records__<kind>.prop__<property> at the same (fork_path, record_id); a tracked
    any-kind reference (its sidecar entry carries references_kind_column) compares
    history.value against ref_kind__<property> || ':' || prop__<property> as text.
    A series whose kind has no records table in the catalog is a recorded skip
    (C11 fails it). "Latest
    pre-slice" is bounded by BranchEntry.slice_at, not MAX(sim_time). NULL is a
    legal history-entry value (a never-supplied tracked property reads NULL in its
    genesis row and its records cell alike), so NULL history.value against a NULL
    records cell is conformant; NULL against a non-NULL cell, or vice versa, is a
    round-trip mismatch.

    Resolved set-based: one window+join query per distinct (kind, property)
    series-class (not two queries per series), with the codec applied in Python so
    the encoding is identical to the per-series form. Where SQL renders the cell
    as the codec does (every round-trippable type but DOUBLE), the rows it finds
    agreeing never leave DuckDB; the codec judges the rest, so every message is
    the codec's. The "latest" row per
    (fork_path, record_id) is selected by ROW_NUMBER ordered by sim_time DESC with a
    deterministic value tie-break, so a series with two rows sharing the maximum
    sim_time resolves to one fixed value (Determinism invariant). The contract marks
    C6 sample-based with exhaustive checking "the consumer's choice"; this runs the
    exhaustive choice, now cheap enough to be the default.

    History rows whose fork_path is not a declared branch are dropped (a C8 failure
    surfaced there), as are series with no history row at or before slice_at.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C6.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)

    if "history" not in catalog_tables:
        skips.append("history table absent from catalog — C6 skipped")
        return CheckResult(check="C6", passed=True, messages=(), skips=tuple(skips))

    # Probe every history column the queries below reference (a C4 failure when
    # missing) — validate() never raises on a malformed catalog.
    history_cat_cols = dict(_catalog_columns(emit, "history"))
    missing_history_cols = [
        c
        for c in ("fork_path", "kind", "record_id", "property", "sim_time", "value")
        if c not in history_cat_cols
    ]
    if missing_history_cols:
        skips.append(
            f"history table missing columns {missing_history_cols!r} "
            f"(C4 failure) — C6 skipped"
        )
        return CheckResult(check="C6", passed=True, messages=(), skips=tuple(skips))

    branches = list(emit.sidecar.branches())
    if not branches:
        skips.append("no sidecar branches — C6 skipped")
        return CheckResult(check="C6", passed=True, messages=(), skips=tuple(skips))

    # Per-fork slice_at bounds as an inline, parameterized relation. The INNER JOIN
    # of history to bounds drops any history row whose fork_path is not a declared
    # branch (a C8 concern); the bound enforces "latest pre-slice".
    bounds_select = " UNION ALL ".join(
        ["SELECT ? AS fork_path, ? AS slice_at"] * len(branches)
    )
    bounds_params: list[object] = []
    for b in branches:
        bounds_params.append(b.fork_path)
        bounds_params.append(b.slice_at)

    any_kind_columns = {
        (table_spec.name, col.name)
        for table_spec in emit.sidecar.tables()
        for col in table_spec.columns
        if col.references_kind_column is not None
    }

    # Distinct (kind, property) series-classes drive one set query each.
    pair_rows = emit.query("SELECT DISTINCT kind, property FROM history", ())
    pairs = sorted((str(r[0]), str(r[1])) for r in pair_rows)

    for kind, prop in pairs:
        records_table = f"records__{kind}"
        prop_col = f"prop__{prop}"

        if records_table not in catalog_tables:
            skips.append(
                f"table {records_table!r} absent from catalog — "
                f"C6 series (kind={kind!r}, property={prop!r}) skipped"
            )
            continue

        # One catalog probe covers every records-table column the join references:
        # record_id / fork_path (a C5 failure when missing) and the prop__ column.
        records_col_types = dict(_catalog_columns(emit, records_table))
        if "record_id" not in records_col_types or "fork_path" not in records_col_types:
            skips.append(
                f"table {records_table!r} missing record_id/fork_path columns — "
                f"C6 series (kind={kind!r}, property={prop!r}) skipped"
            )
            continue

        prop_col_type = records_col_types.get(prop_col)
        if prop_col_type is None:
            skips.append(
                f"column {prop_col!r} absent from {records_table!r} catalog — "
                f"C6 series (kind={kind!r}, property={prop!r}) skipped"
            )
            continue

        if prop_col_type.upper().strip() not in ROUND_TRIPPABLE_TYPES:
            skips.append(
                f"column {prop_col!r} in {records_table!r} has non-round-trippable "
                f"type {prop_col_type!r} — C6 series (kind={kind!r}, "
                f"property={prop!r}) skipped"
            )
            continue

        cell_expr = f"r.{_quote_identifier(prop_col)}"
        if (records_table, prop_col) in any_kind_columns:
            # An any-kind reference's history.value is <kind>:<id>: compare it
            # against ref_kind__<n> || ':' || prop__<n> as text.
            kind_col = REF_KIND_PREFIX + prop
            if kind_col not in records_col_types:
                skips.append(
                    f"column {kind_col!r} absent from {records_table!r} catalog — "
                    f"C6 series (kind={kind!r}, property={prop!r}) skipped"
                )
                continue
            cell_expr = f"(r.{_quote_identifier(kind_col)} || ':' || {cell_expr})"
            prop_col_type = "VARCHAR"

        # Only the rows that may fail leave DuckDB; the codec below judges
        # each of them, so every message is the codec's.
        may_fail = _c6_may_fail(cell_expr, prop_col_type, history_cat_cols["value"])
        tq = _quote_identifier(records_table)
        rows = emit.query(
            f"WITH bounds AS ({bounds_select}), "
            f"latest AS ("
            f"  SELECT h.fork_path AS fp, h.record_id AS rid, h.value AS val, "
            f"         ROW_NUMBER() OVER ("
            f"           PARTITION BY h.fork_path, h.record_id "
            # DuckDB's default null ordering for DESC is NULLS LAST, so among rows
            # tied on sim_time a non-NULL value always outranks a NULL one — the
            # tie-break stays deterministic even when one of the tied values is NULL.
            f"           ORDER BY h.sim_time DESC, h.value DESC"
            f"         ) AS rn "
            f"  FROM history h "
            f"  JOIN bounds b ON h.fork_path = b.fork_path "
            f"  WHERE h.kind = ? AND h.property = ? AND h.sim_time <= b.slice_at"
            f") "
            f'SELECT l.fp, l.rid, l.val, r."record_id", {cell_expr} '
            f"FROM latest l "
            f'LEFT JOIN {tq} r ON r."fork_path" = l.fp AND r."record_id" = l.rid '
            f"WHERE l.rn = 1 AND ({may_fail})",
            tuple(bounds_params) + (kind, prop),
        )

        for row in rows:
            fork_path = str(row[0])
            record_id = str(row[1])
            history_value = row[2]
            rec_record_id = row[3]
            cell_value = row[4]

            if rec_record_id is None:
                messages.append(
                    f"C6: no records__{kind} row for "
                    f"(fork_path={fork_path!r}, record_id={record_id!r}) — "
                    f"series ({prop!r}) unresolved"
                )
                continue

            if history_value is None and cell_value is None:
                # Decoded-value equality: NULL history against a NULL records cell
                # is the NULL-against-NULL case the contract's Cross-table
                # round-trip section calls out — a never-supplied tracked property
                # reads NULL in its genesis row and its records cell alike. Pass.
                continue

            if history_value is None:
                # NULL latest history.value against a non-NULL records cell: the
                # decoded values differ (NULL != cell_value).
                encoded_cell = to_csv_text(cell_value, prop_col_type)
                messages.append(
                    f"C6: round-trip mismatch for "
                    f"(fork_path={fork_path!r}, kind={kind!r}, "
                    f"record_id={record_id!r}, property={prop!r}): "
                    f"history.value is NULL != encoded={encoded_cell!r}"
                )
                continue

            if cell_value is None:
                # A tracked property backed by a non-NULL history series but whose
                # current records cell is NULL cannot round-trip: it is a C6
                # failure, not a codec error. Report it directly rather than
                # encode NULL — to_csv_text has no NULL form for BIGINT/DOUBLE
                # and would raise.
                messages.append(
                    f"C6: round-trip mismatch for "
                    f"(fork_path={fork_path!r}, kind={kind!r}, "
                    f"record_id={record_id!r}, property={prop!r}): "
                    f"history.value={history_value!r} != records cell is NULL"
                )
                continue

            encoded = to_csv_text(cell_value, prop_col_type)
            if encoded != history_value:
                messages.append(
                    f"C6: round-trip mismatch for "
                    f"(fork_path={fork_path!r}, kind={kind!r}, "
                    f"record_id={record_id!r}, property={prop!r}): "
                    f"history.value={history_value!r} != encoded={encoded!r}"
                )

    return CheckResult(
        check="C6",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _check_null_group(
    emit: "Emit",
    table_name: str,
    group_cols: tuple[str, ...],
    messages: list[str],
    skips: list[str],
    catalog_tables: set[str],
) -> None:
    """Check NULL all-or-none for a group of columns in a table.

    All columns in the group must be simultaneously NULL or simultaneously non-NULL
    within each row. Appends failures to messages; appends skips for absent columns.

    Args:
        emit: An open emit.
        table_name: The table to check.
        group_cols: Column names forming the NULL all-or-none group.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
        catalog_tables: Pre-fetched set of table names in the catalog.
    """
    if table_name not in catalog_tables:
        skips.append(f"table {table_name!r} absent — NULL all-or-none group skipped")
        return

    cat_col_names = {name for name, _ in _catalog_columns(emit, table_name)}
    present = [c for c in group_cols if c in cat_col_names]
    missing = [c for c in group_cols if c not in cat_col_names]

    if missing:
        skips.append(
            f"table {table_name!r}: columns {missing!r} absent from catalog — "
            f"NULL all-or-none group partially skipped"
        )
    if len(present) < 2:
        return

    tq = _quote_identifier(table_name)
    # Build NULL all-or-none predicate: NOT ((all null) OR (all not null))
    all_null = " AND ".join(f"{_quote_identifier(c)} IS NULL" for c in present)
    all_not_null = " AND ".join(f"{_quote_identifier(c)} IS NOT NULL" for c in present)
    bad_rows = emit.query(
        f"SELECT count(*) FROM {tq} WHERE NOT (({all_null}) OR ({all_not_null}))",
        (),
    )
    _bad_val = bad_rows[0][0]
    assert isinstance(_bad_val, (int, str))
    bad_count = int(_bad_val)
    if bad_count > 0:
        messages.append(
            f"C7: table {table_name!r} has {bad_count} row(s) with partial "
            f"NULL in group {list(group_cols)!r}"
        )


def _check_c7_deactivated_at(
    emit: "Emit",
    tname: str,
    catalog_tables: set[str],
    messages: list[str],
) -> None:
    """Check deactivated_at NULL iff active for a single records table.

    Args:
        emit: An open emit.
        tname: Records table name.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
    """
    if tname not in catalog_tables:
        return
    cat_col_names = {name for name, _ in _catalog_columns(emit, tname)}
    if "active" not in cat_col_names or "deactivated_at" not in cat_col_names:
        return
    tq = _quote_identifier(tname)
    bad_rows = emit.query(
        f"SELECT count(*) FROM {tq} WHERE NOT ("
        f'("active" IS TRUE AND "deactivated_at" IS NULL) OR '
        f'("active" IS FALSE AND "deactivated_at" IS NOT NULL)'
        f")",
        (),
    )
    _bad_val = bad_rows[0][0]
    assert isinstance(_bad_val, (int, str))
    bad_count = int(_bad_val)
    if bad_count > 0:
        messages.append(
            f"C7: table {tname!r} has {bad_count} row(s) where "
            f"deactivated_at NULL-iff-active is violated"
        )


def _check_c7_membership_ref_pairs(
    emit: "Emit",
    tname: str,
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """Check NULL all-or-none for member__<f>__kind / member__<f>__id pairs.

    Args:
        emit: An open emit.
        tname: Membership table name.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    if tname not in catalog_tables:
        return
    cat_cols = {name for name, _ in _catalog_columns(emit, tname)}
    # sorted: set iteration order is hash-seed-dependent; message order must be
    # deterministic (Determinism invariant).
    member_kind_cols = sorted(
        c for c in cat_cols if c.startswith("member__") and c.endswith("__kind")
    )
    for kind_col in member_kind_cols:
        prefix = kind_col[: -len("__kind")]
        id_col = f"{prefix}__id"
        if id_col in cat_cols:
            _check_null_group(
                emit,
                tname,
                (kind_col, id_col),
                messages,
                skips,
                catalog_tables,
            )


def reference_groups(table_spec: "TableSpec") -> list[tuple[str, ...]]:
    """The NULL all-or-none reference groups of one records table.

    (prop__<n>, ref_kind__<n>, ref_index__<n>) per any-kind reference (its
    entry carries references_kind_column); (prop__<n>, ref_index__<n>) per
    fixed reference with a ref_index__<n> column. Sibling names derive from the
    prop__ column's own name.

    Args:
        table_spec: A records-category table entry.

    Returns:
        The groups, in column order.
    """
    names = {col.name for col in table_spec.columns}
    groups: list[tuple[str, ...]] = []
    for col in table_spec.columns:
        if not col.name.startswith(PROP_PREFIX):
            continue
        suffix = col.name[len(PROP_PREFIX) :]
        ref_index = REF_INDEX_PREFIX + suffix
        if col.references_kind_column is not None:
            groups.append((col.name, REF_KIND_PREFIX + suffix, ref_index))
        elif col.references is not None and ref_index in names:
            groups.append((col.name, ref_index))
    return groups


def _check_c7(emit: "Emit") -> CheckResult:
    """C7: NULL all-or-none on column groups.

    Groups checked:
    - records__K.deactivated_at NULL iff active
    - records__K.(prop__<n>, ref_index__<n>) per fixed reference with a sibling
    - records__K.(prop__<n>, ref_kind__<n>, ref_index__<n>) per any-kind reference
    - membership member__f__kind/id pairs

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C7.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)

    for table_spec in emit.sidecar.tables():
        if table_spec.category == "records":
            _check_c7_deactivated_at(emit, table_spec.name, catalog_tables, messages)
            for group in reference_groups(table_spec):
                _check_null_group(
                    emit, table_spec.name, group, messages, skips, catalog_tables
                )
        elif table_spec.category == "membership":
            _check_c7_membership_ref_pairs(
                emit, table_spec.name, catalog_tables, messages, skips
            )

    return CheckResult(
        check="C7",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _c8_branch_start_messages(branches: list["BranchEntry"]) -> list[str]:
    """C8's two branch-start clauses, read from the sidecar alone.

    For every entry: `forked_at` is None exactly when `parent` is None; and
    `forked_at` is None or `forked_at <= slice_at` (equality conforms: an emit
    sliced at its fork instant).

    Args:
        branches: The sidecar's branch entries.

    Returns:
        One message per violated clause per entry; empty when all hold.
    """
    messages: list[str] = []
    for branch in branches:
        if (branch.forked_at is None) != (branch.parent is None):
            messages.append(
                f"C8: branch {branch.fork_path!r} has parent {branch.parent!r} "
                f"but forked_at {branch.forked_at!r}; forked_at must be null "
                "exactly on a root branch"
            )
        if branch.forked_at is not None and branch.forked_at > branch.slice_at:
            messages.append(
                f"C8: branch {branch.fork_path!r} forked_at {branch.forked_at} "
                f"exceeds slice_at {branch.slice_at}"
            )
    return messages


def _check_c8(emit: "Emit") -> CheckResult:
    """C8: exactly one branch; each branch's start is consistent; every
    fork_path in the data is a sidecar branch's.

    Clauses, each reported on its own message:
      - `branches` has exactly one entry;
      - for every entry: `forked_at` is None exactly when `parent` is None;
      - for every entry: `forked_at` is None or `forked_at <= slice_at`
        (equality conforms: an emit sliced at its fork instant);
      - every fork_path in the data is a sidecar branch's (a branch with no
        row in any table conforms).
    The two forked_at clauses read only the sidecar and run whatever the
    cardinality.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C8.
    """
    messages: list[str] = []
    catalog_tables = _catalog_tables(emit)

    # Assert exactly one branch
    branches = list(emit.sidecar.branches())
    if len(branches) != 1:
        messages.append(f"C8: branches must have exactly 1 entry, got {len(branches)}")
    messages.extend(_c8_branch_start_messages(branches))

    # Collect distinct fork_path values from all tables that have a fork_path column
    data_fork_paths: set[str] = set()
    for table_spec in emit.sidecar.tables():
        tname = table_spec.name
        if tname not in catalog_tables:
            continue
        cat_col_names = {name for name, _ in _catalog_columns(emit, tname)}
        if "fork_path" not in cat_col_names:
            continue
        tq = _quote_identifier(tname)
        rows = emit.query(
            f'SELECT DISTINCT "fork_path" FROM {tq} WHERE "fork_path" IS NOT NULL',
            (),
        )
        for row in rows:
            data_fork_paths.add(str(row[0]))

    sidecar_fork_paths = {b.fork_path for b in branches}
    for fp in sorted(data_fork_paths - sidecar_fork_paths):
        messages.append(
            f"C8: fork_path {fp!r} found in data but not in sidecar branches"
        )

    return CheckResult(
        check="C8",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


def _check_c9(emit: "Emit") -> CheckResult:
    """C9: pin surface consistency.

    Per pinned (type, label, id): records__<type> exists in the catalog (its
    absence fails C9, not a skip); per branch, at most one row carries the id
    on the branch's fork_path; a row that does has created_sim_time <= the
    branch's slice_at. Zero rows conforms — a listed id whose record is not
    created yet at the slice has no row. A no-op when pinned_ids is absent.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C9.
    """
    messages: list[str] = []
    skips: list[str] = []
    pinned_ids = emit.sidecar.pinned_ids()

    if not pinned_ids:
        return CheckResult(check="C9", passed=True, messages=(), skips=())

    catalog_tables = _catalog_tables(emit)
    branches = emit.sidecar.branches()

    for kind, labels in pinned_ids.items():
        records_table = f"records__{kind}"
        if records_table not in catalog_tables:
            messages.append(
                f"C9: records__{kind!r} absent from catalog — "
                f"pinned type {kind!r} cannot resolve"
            )
            continue

        cat_col_names = {name for name, _ in _catalog_columns(emit, records_table)}
        needed = ("fork_path", "record_id", "created_sim_time")
        if any(c not in cat_col_names for c in needed):
            skips.append(
                f"C9: table {records_table!r} missing one of {list(needed)!r} — "
                f"pin resolution skipped"
            )
            continue

        tq = _quote_identifier(records_table)
        for label, record_id in labels.items():
            for branch in branches:
                rows = emit.query(
                    f'SELECT "created_sim_time" FROM {tq} '
                    f'WHERE "fork_path" = ? AND "record_id" = ?',
                    (branch.fork_path, record_id),
                )
                where = (
                    f"C9: pinned id type={kind!r} label={label!r} id={record_id!r} "
                    f"fork_path={branch.fork_path!r}"
                )
                if len(rows) > 1:
                    messages.append(f"{where}: {len(rows)} rows carry it, at most 1")
                    continue
                created = rows[0][0] if rows else None
                if rows and (not isinstance(created, int) or created > branch.slice_at):
                    messages.append(
                        f"{where}: created_sim_time {created!r} is not <= "
                        f"slice_at {branch.slice_at}"
                    )

    return CheckResult(
        check="C9",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _check_c10_rows(
    emit: "Emit",
    table_spec: "TableSpec",
    owner: "TableSpec | None",
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C10's owner and interval clauses over one membership table, one message
    per owning record and clause.

    Args:
        emit: An open emit.
        table_spec: The membership table.
        owner: The owning kind's records table; None (C3's failure) skips the
            owner clause, as does an entry lacking `fork_path` or `record_id`,
            which fails C10 on a table with rows.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    tname = table_spec.name
    columns = ("fork_path", "record_id", "joined_sim_time", "left_sim_time")
    if not _columns_declared(
        table_spec, columns, "C10", messages
    ) or not _catalog_ready(emit, catalog_tables, tname, columns, "C10", skips):
        return
    ownerless = "FALSE"
    if owner is None:
        skips.append(
            f"C10: kind {table_spec.record_kind!r} has no records table (C3 "
            f"failure) — owners of {tname!r} skipped"
        )
    elif _columns_declared(owner, _IDENTITY_READ, "C10", messages) and _catalog_ready(
        emit, catalog_tables, owner.name, _IDENTITY_READ, "C10", skips
    ):
        ownerless = (
            f"NOT EXISTS (SELECT 1 FROM {_quote_identifier(owner.name)} o "
            f'WHERE o."fork_path" = m."fork_path" AND o."record_id" = m."record_id")'
        )
    left, joined = run_sql('m."left_sim_time"'), run_sql('m."joined_sim_time"')
    rows = emit.query(
        f"SELECT record_id, fork_path, bool_or(ownerless), "
        f"  count(*) FILTER (WHERE backwards) "
        f'FROM (SELECT m."record_id" AS record_id, m."fork_path" AS fork_path, '
        f"    {ownerless} AS ownerless, {left} <= {joined} AS backwards "
        f"  FROM {_quote_identifier(tname)} m) "
        f"GROUP BY record_id, fork_path "
        f"HAVING bool_or(ownerless) OR bool_or(backwards) "
        f"ORDER BY record_id, fork_path",
        (),
    )
    for record_id, fork_path, no_owner, backwards in rows:
        reasons = []
        if no_owner:
            reasons.append(
                f"owner has no row in 'records__{table_spec.record_kind}' on "
                f"fork_path {fork_path!r}"
            )
        if backwards:
            reasons.append(
                f"{backwards} row(s) on fork_path {fork_path!r} where "
                f"left_sim_time <= joined_sim_time"
            )
        messages.extend(
            _row_message("C10", tname, None, record_id, reason) for reason in reasons
        )


def _check_c10_member(
    emit: "Emit",
    table_spec: "TableSpec",
    field: str,
    records: dict[str, "TableSpec"],
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C10's reference clause over one reference field of a membership table.

    One anti-join per distinct member kind surfaces the (fork_path, id) pairs
    that resolve to no records row. Resolution is against record identity: any
    row for that (fork_path, record_id) satisfies it, whatever its `active`.
    A member kind whose records table entry lacks `fork_path` or `record_id`
    fails C10 on a table with rows and resolves nothing.

    Args:
        emit: An open emit.
        table_spec: The membership table.
        field: The reference field, `<f>` of its member__<f>__kind / __id pair.
        records: record_kind -> records table entry.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    tname = table_spec.name
    pair = (f"member__{field}__kind", f"member__{field}__id")
    read = ("fork_path", *pair)
    if not _columns_declared(table_spec, read, "C10", messages) or not _catalog_ready(
        emit, catalog_tables, tname, read, "C10", skips
    ):
        return
    tq = _quote_identifier(tname)
    kq, iq = (_quote_identifier(column) for column in pair)
    kind_rows = emit.query(
        f"SELECT DISTINCT {kq} FROM {tq} WHERE {kq} IS NOT NULL AND {iq} IS NOT NULL",
        (),
    )
    # sorted: message and skip order must be deterministic (Determinism invariant).
    for member_kind in sorted(str(row[0]) for row in kind_rows):
        member_table = f"records__{member_kind}"
        member_spec = records.get(member_kind)
        if (
            member_spec is not None
            and not _columns_declared(member_spec, _IDENTITY_READ, "C10", messages)
        ) or not _catalog_ready(
            emit, catalog_tables, member_table, _IDENTITY_READ, "C10", skips
        ):
            continue
        dangling_rows = emit.query(
            f"SELECT ref.fp, ref.rid FROM ("
            f'  SELECT DISTINCT "fork_path" AS fp, {iq} AS rid FROM {tq} '
            f"  WHERE {kq} = ? AND {iq} IS NOT NULL"
            f") ref "
            f"LEFT JOIN {_quote_identifier(member_table)} r "
            f'  ON r."fork_path" = ref.fp AND r."record_id" = ref.rid '
            f'WHERE r."record_id" IS NULL '
            f"ORDER BY ref.fp, ref.rid",
            (member_kind,),
        )
        for fork_path, member_id in dangling_rows:
            messages.append(
                f"C10: table {tname!r} member reference "
                f"(fork_path={str(fork_path)!r}, kind={member_kind!r}, "
                f"id={str(member_id)!r}) resolves to no row in {member_table!r}"
            )


def _member_fields(table_spec: "TableSpec") -> list[str]:
    """The reference fields a membership table declares, by either column of
    their member__<f>__kind / member__<f>__id pair, sorted.

    Args:
        table_spec: The membership table.

    Returns:
        Each field `<f>`, once.
    """
    return sorted(
        {
            col.name[len("member__") : -len(suffix)]
            for col in table_spec.columns
            for suffix in ("__kind", "__id")
            if col.name.startswith("member__") and col.name.endswith(suffix)
        }
    )


def _check_c10(emit: "Emit") -> CheckResult:
    """C10: Membership integrity.

    - The owner has a records row on the row's fork_path, whatever its `active`.
    - left_sim_time IS NULL OR left_sim_time > joined_sim_time.
    - Each non-NULL member reference resolves to some row in records__<member_kind>
      on the same fork_path (regardless of active).

    A column these read that the sidecar does not declare fails on a table
    with rows.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C10.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    tables = emit.sidecar.tables()
    records = records_by_kind(tables)

    for table_spec in tables:
        if table_spec.category != "membership":
            continue
        _check_c10_rows(
            emit,
            table_spec,
            records.get(str(table_spec.record_kind)),
            catalog_tables,
            messages,
            skips,
        )
        for field in _member_fields(table_spec):
            _check_c10_member(
                emit, table_spec, field, records, catalog_tables, messages, skips
            )

    return CheckResult(
        check="C10",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _check_c11(emit: "Emit") -> CheckResult:
    """C11: Column SCD class consistency, bidirectional. No skip guard.

    Forward clause (verbatim rule, contract base-format.md §C11): for each distinct
    (kind, property) in history (columns 2, 4), the sidecar declares a
    records__<kind> table carrying prop__<property> flagged history_tracked true —
    a history kind with no records table fails.

    Converse clause: for each records__<kind> with at least one row, each
    prop__<property> column flagged history_tracked true has at least one history
    row for (kind, property). Zero rows is a violation — the unconditional creation
    seed removed the "created NULL, never changed" carve-out that made it legal at
    a prior contract version (v4). Gated by the same round-trippable-type set C6
    uses (BIGINT, DOUBLE, BOOLEAN, VARCHAR): a collection-struct property emits
    membership tables, never history rows, and stays outside this clause's input
    set.

    C11 skips when the history table is absent from the catalog.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C11.
    """
    messages: list[str] = []
    skips: list[str] = []
    sidecar = emit.sidecar

    # --- Light guard: history table absent → skip ---
    catalog_tables = _catalog_tables(emit)
    if "history" not in catalog_tables:
        skips.append("history table absent from catalog — C11 skipped")
        return CheckResult(check="C11", passed=True, messages=(), skips=tuple(skips))

    # --- Check kind/property columns exist in history catalog ---
    history_cat_cols = {name for name, _ in _catalog_columns(emit, "history")}
    if "kind" not in history_cat_cols or "property" not in history_cat_cols:
        skips.append(
            "history table missing kind/property columns (C4 failure) — C11 skipped"
        )
        return CheckResult(check="C11", passed=True, messages=(), skips=tuple(skips))

    # --- Build prop-map: records__<kind> → {prop_name → history_tracked flag} ---
    # key: kind str; value: dict of prop_name (without prop__ prefix) → history_tracked
    prop_map: dict[str, dict[str, bool | None]] = {}
    for table_spec in sidecar.tables():
        if table_spec.category != "records":
            continue
        kind = table_spec.record_kind
        if kind is None:
            # C3 owns this; skip to avoid double-reporting
            continue
        props: dict[str, bool | None] = {}
        for col in table_spec.columns:
            if col.name.startswith(PROP_PREFIX):
                prop_name = col.name[len(PROP_PREFIX) :]
                props[prop_name] = col.history_tracked
        prop_map[kind] = props

    # --- Query distinct (kind, property) pairs from history ---
    history_pairs_rows = emit.query(
        "SELECT DISTINCT kind, property FROM history",
        (),
    )

    # Collect pairs and iterate in SORTED order for deterministic messages
    seen_pairs: set[tuple[str, str]] = {
        (str(row[0]), str(row[1])) for row in history_pairs_rows
    }

    for kind, prop in sorted(seen_pairs):
        kind_props = prop_map.get(kind)

        if kind_props is None:
            messages.append(
                f"C11: history (kind={kind!r}, property={prop!r}) maps to no "
                f"records table — records__{kind} is not declared in the sidecar"
            )
            continue

        if prop not in kind_props:
            messages.append(
                f"C11: prop__{prop} absent from sidecar for records__{kind} — "
                f"history (kind={kind!r}, property={prop!r}) "
                f"has no matching prop__ column"
            )
            continue

        tracked = kind_props[prop]
        if tracked is not True:
            messages.append(
                f"C11: prop__{prop} on records__{kind} "
                f"has history_tracked={tracked!r}, "
                f"expected True — history row (kind={kind!r}, property={prop!r}) "
                f"requires history_tracked == true"
            )

    # --- Converse clause: a flagged column + records rows requires >=1 history row ---
    for table_spec in sidecar.tables():
        if table_spec.category != "records":
            continue
        _check_c11_converse(
            emit, table_spec, seen_pairs, catalog_tables, messages, skips
        )

    return CheckResult(
        check="C11",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _check_c11_converse(
    emit: "Emit",
    table_spec: "TableSpec",
    seen_pairs: set[tuple[str, str]],
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """Check C11's converse clause for one records-category table.

    A records__<kind> with at least one row requires every prop__<property> column
    flagged history_tracked true (and round-trippable-typed) to have at least one
    history row for (kind, property); zero is a violation.

    Args:
        emit: An open emit.
        table_spec: A records-category TableSpec.
        seen_pairs: The distinct (kind, property) pairs history carries at least
            one row for.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    kind = table_spec.record_kind
    if kind is None:
        return  # C3 owns this; avoid double-reporting

    table_name = table_spec.name
    if table_name not in catalog_tables:
        skips.append(
            f"C11: table {table_name!r} absent from catalog — "
            f"converse clause for kind={kind!r} skipped"
        )
        return

    if _catalog_row_count(emit, table_name) == 0:
        return  # converse clause only applies when records__<kind> has rows

    for col in table_spec.columns:
        if not col.name.startswith(PROP_PREFIX):
            continue
        if col.history_tracked is not True:
            continue
        if col.type.upper().strip() not in ROUND_TRIPPABLE_TYPES:
            continue
        prop = col.name[len(PROP_PREFIX) :]
        if (kind, prop) not in seen_pairs:
            messages.append(
                f"C11: prop__{prop} on records__{kind} is flagged history_tracked "
                f"true and records__{kind} has rows, but history has no row for "
                f"(kind={kind!r}, property={prop!r}) — converse violated"
            )


def _property_name(column_name: str) -> str | None:
    """The property a records column renders: the name after its prop__,
    ref_kind__ or ref_index__ prefix; None for a structural column.

    Args:
        column_name: A records-category column name.

    Returns:
        The property name, or None.
    """
    for prefix in (PROP_PREFIX, REF_KIND_PREFIX, REF_INDEX_PREFIX):
        if column_name.startswith(prefix):
            return column_name[len(prefix) :]
    return None


def _occupies(
    type_entry: "TypeEntry", lifecycles: "Mapping[str, LifecycleEntry]"
) -> bool:
    """Whether a state of a declared lifecycle of the type occupies.

    Args:
        type_entry: The type.
        lifecycles: The `lifecycles` registry.

    Returns:
        True iff some state of some lifecycle the type lists (and the registry
        declares) occupies.
    """
    return any(
        state.occupies
        for name in type_entry.lifecycles
        if name in lifecycles
        for state in lifecycles[name].states
    )


def _capacity_form(
    type_entry: "TypeEntry",
) -> tuple[tuple[str, ...], str, tuple[str, ...]] | None:
    """The pinned (column block, engine_written, collections) of the type's
    capacity form; None for no capacity or a form outside the enum (C1's).

    Args:
        type_entry: The type.

    Returns:
        The form's pinned surface, or None.
    """
    if type_entry.capacity is None:
        return None
    return _PS_CAPACITY_FORMS.get(type_entry.capacity.form)


def _c12_expected_collections(
    type_entry: "TypeEntry", lifecycles: "Mapping[str, LifecycleEntry]"
) -> tuple[str, ...]:
    """The collections a type must list, in order.

    roles__bound, roles__output when it has lifecycles; its capacity form's
    collections; presence__claims when a state of a lifecycle occupies.

    Args:
        type_entry: The type.
        lifecycles: The `lifecycles` registry.

    Returns:
        The expected `collections`, in order.
    """
    expected: list[str] = []
    if type_entry.lifecycles:
        expected.extend(PS_ROLE_COLLECTIONS)
    capacity = _capacity_form(type_entry)
    if capacity is not None:
        expected.extend(capacity[2])
    if _occupies(type_entry, lifecycles):
        expected.append(_PS_PRESENCE_COLLECTION)
    return tuple(expected)


def _c12_expected_engine_columns(
    type_entry: "TypeEntry", origins: list["OriginEntry"]
) -> dict[str, str]:
    """The engine-written columns a type's records table must carry.

    Each lifecycle's state/run/entered columns; its capacity form's block, plus
    prop__capacity__open (engine_written "capacity") when the capacity is units
    and gated; each linked origin's prop__<link> and ref_index__<link>,
    whatever the origin's form (made_by or rate_per).

    Args:
        type_entry: The type.
        origins: The type's origin entries, in position order.

    Returns:
        Column name -> the engine_written value it must carry, in schema order.
        C12 checks presence and value, not position.
    """
    expected: dict[str, str] = {}
    for lifecycle in type_entry.lifecycles:
        for prefix, written in PS_LIFECYCLE_COLUMNS:
            expected[prefix + lifecycle] = written
    capacity = _capacity_form(type_entry)
    if capacity is not None:
        block, written, _ = capacity
        gated = type_entry.capacity is not None and type_entry.capacity.gated
        for column in block:
            expected[column] = written
            if gated and column == _PS_CAPACITY_OPEN_AFTER:
                expected[_PS_CAPACITY_OPEN] = written
    for origin in origins:
        if origin.link is not None:
            expected[PROP_PREFIX + origin.link] = PS_PARENT_LINK
            expected[REF_INDEX_PREFIX + origin.link] = PS_PARENT_LINK
    return expected


def engine_column_contract(column: ColumnSpec) -> tuple[str, bool] | None:
    """The contract type of an engine-written column and whether it is never
    NULL (§ Engine-written columns). A parent link reads nullable: whether it
    is `required` depends on its type's origins (C12).

    Args:
        column: A column entry of a type's records table.

    Returns:
        `(type, never NULL)`, or None for a column carrying no
        `engine_written`, or carrying one under a name the contract does not
        list.
    """
    tag = column.engine_written
    if tag is None:
        return None
    if tag == PS_PARENT_LINK:
        is_index = column.name.startswith(REF_INDEX_PREFIX)
        return "BIGINT" if is_index else "VARCHAR", False
    if tag in _PS_LIFECYCLE_COLUMN_CONTRACT:
        return _PS_LIFECYCLE_COLUMN_CONTRACT[tag]
    return _PS_SUPPLY_COLUMN_CONTRACT.get(column.name)


def _check_c12_column_contract(
    type_name: str,
    table_spec: "TableSpec",
    origins: list["OriginEntry"],
    messages: list[str],
) -> None:
    """C12's type and `required` clauses for one type's records table.

    Every engine-written column has its contract type; an engine-written
    prop__ column carries `required` exactly when it is never NULL, a parent
    link exactly when every origin entry declares it.

    Args:
        type_name: The type, for messages.
        table_spec: The type's records table entry.
        origins: The type's origin entries.
        messages: Accumulator; failures are appended here.
    """
    for col in table_spec.columns:
        contract = engine_column_contract(col)
        if contract is None:
            continue
        where = f"C12: type {type_name!r} table {table_spec.name!r} column {col.name!r}"
        contract_type, required = contract
        if normalize_type(col.type) != contract_type:
            messages.append(f"{where}: type is {col.type!r}, expected {contract_type}")
        if not col.name.startswith(PROP_PREFIX):
            continue
        if col.engine_written == PS_PARENT_LINK:
            link = col.name[len(PROP_PREFIX) :]
            required = all(origin.link == link for origin in origins)
        if (col.required is True) != required:
            messages.append(
                f"{where}: {'lacks' if required else 'carries'} required — an "
                f"engine-written column carries it exactly when it is never NULL"
            )


def _check_c12_role_kinds(
    type_entry: "TypeEntry",
    lifecycles: "Mapping[str, LifecycleEntry]",
    tables: tuple["TableSpec", ...],
    messages: list[str],
) -> None:
    """C12's member__bound__kind clause: on each role collection of a type
    with lifecycles its references_kinds are exactly the kinds, sorted, of the
    roles its lifecycles declare in that collection. An absent table is C3's
    failure.

    Args:
        type_entry: The type.
        lifecycles: The `lifecycles` registry.
        tables: The sidecar's table entries.
        messages: Accumulator; failures are appended here.
    """
    if not type_entry.lifecycles:
        return
    for table_spec in tables:
        if (
            table_spec.category != "membership"
            or table_spec.record_kind != type_entry.name
            or table_spec.property not in PS_ROLE_COLLECTIONS
        ):
            continue
        kinds = tuple(
            sorted(
                {
                    role.kind
                    for name in type_entry.lifecycles
                    if name in lifecycles
                    for role in lifecycles[name].roles.values()
                    if role.collection == table_spec.property
                }
            )
        )
        by_name = {col.name: col for col in table_spec.columns}
        column = by_name.get(PS_ROLE_KIND_COLUMN)
        listed = column.references_kinds if column is not None else None
        if listed != kinds:
            messages.append(
                f"C12: type {type_entry.name!r}: table {table_spec.name!r} column "
                f"{PS_ROLE_KIND_COLUMN!r} references_kinds is "
                f"{list(listed) if listed is not None else None!r}, expected the "
                f"kinds {list(kinds)!r} of the collection's roles"
            )


def _check_c12_emptied(
    table_spec: "TableSpec", types: "Mapping[str, TypeEntry]", messages: list[str]
) -> None:
    """C12's may_be_emptied clause for one records table: the mark stands only
    on a tracked column of a type that carries neither `required` nor
    `engine_written`.

    Args:
        table_spec: A records table entry.
        types: The `types` registry.
        messages: Accumulator; failures are appended here.
    """
    for col in table_spec.columns:
        if col.may_be_emptied is None:
            continue
        reasons = []
        if table_spec.record_kind not in types:
            reasons.append(f"record_kind {table_spec.record_kind!r} is not a type")
        if col.temporal_class != "tracked":
            reasons.append(f"temporal_class is {col.temporal_class!r}, not 'tracked'")
        if col.required is not None:
            reasons.append("it carries required")
        if col.engine_written is not None:
            reasons.append(f"it carries engine_written {col.engine_written!r}")
        if reasons:
            messages.append(
                f"C12: table {table_spec.name!r} column {col.name!r}: carries "
                f"may_be_emptied but {'; '.join(reasons)}"
            )


def _check_c12_type_columns(
    type_name: str,
    table_spec: "TableSpec",
    expected: dict[str, str],
    messages: list[str],
) -> None:
    """C12's column clauses for one type's records table.

    Every expected engine-written column is present carrying its value; no
    other column carries engine_written; every column whose property name
    contains "__" is an expected one.

    Args:
        type_name: The type, for messages.
        table_spec: The type's records table entry.
        expected: Column name -> the engine_written value it must carry.
        messages: Accumulator; failures are appended here.
    """
    where = f"C12: type {type_name!r} table {table_spec.name!r}"
    by_name = {col.name: col for col in table_spec.columns}
    for column, written in expected.items():
        col = by_name.get(column)
        if col is None:
            messages.append(
                f"{where}: lacks column {column!r} (engine_written {written!r})"
            )
        elif col.engine_written != written:
            messages.append(
                f"{where} column {column!r}: engine_written is "
                f"{col.engine_written!r}, expected {written!r}"
            )
    for col in table_spec.columns:
        if col.name in expected:
            continue
        if col.engine_written is not None:
            messages.append(
                f"{where} column {col.name!r}: carries engine_written "
                f"{col.engine_written!r} but is no engine-written column of the type"
            )
        prop = _property_name(col.name)
        if prop is not None and _PS_ENGINE_NAME_MARK in prop:
            messages.append(
                f"{where} column {col.name!r}: property name {prop!r} contains "
                f"'__' but is no engine-written column of the type"
            )


def check_c12_type(
    type_entry: "TypeEntry",
    types: "Mapping[str, TypeEntry]",
    lifecycles: "Mapping[str, LifecycleEntry]",
    tables: tuple["TableSpec", ...],
    records: dict[str, "TableSpec"],
    messages: list[str],
) -> None:
    """C12's per-type clauses.

    Role in the enum; records__<T> exists; each listed lifecycle names T as
    its subject; origin positions 0..n-1 each once; each linked origin's
    parent is a type and its link column references the parent; the
    engine-written column block (`_check_c12_type_columns`); `collections`
    equals the expected list in order, each membership entry carrying its
    engine_written (an absent entry is C3's failure); the role collections'
    member kinds (`_check_c12_role_kinds`); each engine-written column's type
    and `required` (`_check_c12_column_contract`).

    Args:
        type_entry: The type.
        types: The `types` registry.
        lifecycles: The `lifecycles` registry.
        tables: The sidecar's table entries.
        records: record_kind -> records table entry.
        messages: Accumulator; failures are appended here.
    """
    name = type_entry.name
    where = f"C12: type {name!r}"
    if type_entry.role not in _ROLE_VALUES:
        messages.append(
            f"{where}: role {type_entry.role!r} is outside {sorted(_ROLE_VALUES)!r}"
        )
    for lifecycle in type_entry.lifecycles:
        entry = lifecycles.get(lifecycle)
        if entry is None or entry.subject != name:
            messages.append(
                f"{where}: lists lifecycle {lifecycle!r}, which is not a lifecycle "
                f"whose subject is {name!r}"
            )

    origins = sorted(type_entry.origins.values(), key=lambda o: o.position)
    positions = [origin.position for origin in origins]
    if positions != list(range(len(origins))):
        messages.append(
            f"{where}: origin positions {positions!r} are not 0..{len(origins) - 1} "
            f"each once"
        )
    for origin in origins:
        if origin.link is not None and origin.parent not in types:
            messages.append(
                f"{where}: origin {origin.origin_id!r}'s parent {origin.parent!r} "
                f"is not a type"
            )

    expected_collections = _c12_expected_collections(type_entry, lifecycles)
    if type_entry.collections != expected_collections:
        messages.append(
            f"{where}: collections {list(type_entry.collections)!r} != "
            f"{list(expected_collections)!r}, in order"
        )
    for table_spec in tables:
        if (
            table_spec.category == "membership"
            and table_spec.record_kind == name
            and table_spec.property in expected_collections
        ):
            written = _PS_COLLECTION_ENGINE_WRITTEN[str(table_spec.property)]
            if table_spec.engine_written != written:
                messages.append(
                    f"{where}: membership table {table_spec.name!r} engine_written "
                    f"is {table_spec.engine_written!r}, expected {written!r}"
                )

    _check_c12_role_kinds(type_entry, lifecycles, tables, messages)

    records_table = records.get(name)
    if records_table is None:
        messages.append(f"{where}: has no table 'records__{name}'")
        return
    by_name = {col.name: col for col in records_table.columns}
    for origin in origins:
        link = by_name.get(PROP_PREFIX + origin.link) if origin.link else None
        if link is not None and link.references != origin.parent:
            messages.append(
                f"{where}: link column {link.name!r} references "
                f"{link.references!r}, not origin {origin.origin_id!r}'s parent "
                f"{origin.parent!r}"
            )
    _check_c12_type_columns(
        name,
        records_table,
        _c12_expected_engine_columns(type_entry, origins),
        messages,
    )
    _check_c12_column_contract(name, records_table, origins, messages)


def _check_c12_lifecycle(
    lifecycle: "LifecycleEntry",
    types: "Mapping[str, TypeEntry]",
    kinds: frozenset[str],
    enum_domains: "Mapping[str, Mapping[str, tuple[str, ...]]]",
    messages: list[str],
) -> None:
    """C12's per-lifecycle clauses.

    Its subject is a type listing it; initial_state is a state; state names
    are distinct; deactivates_record is present exactly on terminal states;
    enum_domains[subject]["state__<L>"] lists exactly the state names, in
    order; every role's kind is a kind.

    Args:
        lifecycle: The lifecycle.
        types: The `types` registry.
        kinds: Every key of `types` and `engine_kinds`.
        enum_domains: The parsed `enum_domains` registry.
        messages: Accumulator; failures are appended here.
    """
    where = f"C12: lifecycle {lifecycle.name!r}"
    subject = types.get(lifecycle.subject)
    if subject is None or lifecycle.name not in subject.lifecycles:
        messages.append(
            f"{where}: subject {lifecycle.subject!r} is not a type whose "
            f"lifecycles name it"
        )
    names = tuple(state.name for state in lifecycle.states)
    if lifecycle.initial_state not in names:
        messages.append(
            f"{where}: initial_state {lifecycle.initial_state!r} is not one of its "
            f"states {list(names)!r}"
        )
    repeated = sorted({state for state in names if names.count(state) > 1})
    if repeated:
        messages.append(f"{where}: state names {repeated!r} are not distinct")
    for state in lifecycle.states:
        if (state.deactivates_record is not None) != state.terminal:
            messages.append(
                f"{where}: state {state.name!r} (terminal {state.terminal!r}) "
                f"{'carries' if state.deactivates_record is not None else 'lacks'} "
                f"deactivates_record — present exactly on terminal states"
            )
    for role in lifecycle.roles.values():
        if role.kind not in kinds:
            messages.append(
                f"{where}: role {role.name!r}'s kind {role.kind!r} is not a kind "
                f"(a key of types or engine_kinds)"
            )
    domain_property = lifecycle_state_property(lifecycle.name)
    domain = enum_domains.get(lifecycle.subject, {}).get(domain_property)
    if domain != names:
        messages.append(
            f"{where}: enum_domains[{lifecycle.subject!r}][{domain_property!r}] "
            f"is {list(domain) if domain is not None else None!r}, expected the "
            f"states {list(names)!r} in order"
        )


def _check_c12_engine_kind(
    entry: "EngineKindEntry", tables: tuple["TableSpec", ...], messages: list[str]
) -> None:
    """C12's per-engine-kind clauses: its role is null exactly when it is
    machinery, and no table of the kind and no column of those tables carries
    engine_written. The reader parses `role` as a floor string, so the first
    clause fails exactly on a kind declaring machinery true.

    Args:
        entry: The engine kind.
        tables: The sidecar's table entries.
        messages: Accumulator; failures are appended here.
    """
    where = f"C12: engine kind {entry.name!r}"
    if entry.machinery:
        messages.append(
            f"{where}: carries role {entry.role!r} but machinery is true — the "
            f"role is null exactly when the kind is machinery"
        )
    for table_spec in tables:
        if table_spec.record_kind != entry.name:
            continue
        if table_spec.engine_written is not None:
            messages.append(
                f"{where}: table {table_spec.name!r} carries engine_written "
                f"{table_spec.engine_written!r}"
            )
        for col in table_spec.columns:
            if col.engine_written is not None:
                messages.append(
                    f"{where}: table {table_spec.name!r} column {col.name!r} "
                    f"carries engine_written {col.engine_written!r}"
                )


def _check_c12(emit: "Emit") -> CheckResult:
    """C12: Registry consistency, from the sidecar alone.

    Per type — role in {dimension, fact}; records__<T> exists; per lifecycle
    L, lifecycles[L].subject == T and the state/run/entered columns exist
    with engine_written lifecycle_state / lifecycle_run / lifecycle_entered;
    origin positions are 0..n-1 each once; each linked origin's parent is a
    type, its link column references the parent, and prop__/ref_index__<link>
    carry engine_written parent_link; the capacity__ (units) or booking__
    (booking) block with its engine_written; `collections` equals, in order,
    roles__bound, roles__output (lifecycles), capacity__holders (units),
    booking__free_list, booking__supply_modulations (booking),
    presence__claims (an occupying state), each membership entry carrying its
    engine_written; no other column carries engine_written and every `__`
    property is one of those; an engine-written column has its contract type,
    and its prop__ column carries `required` exactly when it is never NULL (a
    parent link: when every origin entry declares it); member__bound__kind of
    a role collection lists exactly the kinds of the collection's roles. Per
    records table — may_be_emptied stands only on a tracked column of a type
    that carries neither `required` nor engine_written. Per lifecycle —
    subject is a type listing it; initial_state is a state; state names
    distinct; deactivates_record present exactly on terminal states;
    enum_domains[subject]["state__<L>"] lists exactly the states in order; a
    role's kind is a kind. Per engine kind — its role is null exactly when it
    is machinery; no table or column carries engine_written.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C12.
    """
    messages: list[str] = []
    sidecar = emit.sidecar
    tables = sidecar.tables()
    types = sidecar.types()
    lifecycles = sidecar.lifecycles()

    records = records_by_kind(tables)
    for type_entry in types.values():
        check_c12_type(type_entry, types, lifecycles, tables, records, messages)
    for table_spec in tables:
        if table_spec.category == "records":
            _check_c12_emptied(table_spec, types, messages)
    kinds = frozenset(types) | frozenset(sidecar.engine_kinds())
    for lifecycle in lifecycles.values():
        _check_c12_lifecycle(lifecycle, types, kinds, sidecar.enum_domains(), messages)
    for engine_kind in sidecar.engine_kinds().values():
        _check_c12_engine_kind(engine_kind, tables, messages)

    return CheckResult(
        check="C12",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


def _check_c13_structural(
    table_name: str, col: ColumnSpec, messages: list[str]
) -> None:
    """Check C13's pairing, enum and implication clauses for one records prop__ column.

    Verbatim rule (contract base-format.md §C13): history_tracked and
    temporal_class are both present; temporal_class is one of the three
    declared values; temporal_class == "tracked" implies history_tracked ==
    true; temporal_class == "slice_only" implies history_tracked == false. The
    requires are independent — none is conditioned on another passing.

    Args:
        table_name: The owning records table, for error messages.
        col: The prop__ column under test.
        messages: Accumulator; failures are appended here.
    """
    history_tracked_present = col.history_tracked is not None
    temporal_class_present = col.temporal_class is not None
    if not (history_tracked_present and temporal_class_present):
        messages.append(
            f"C13: {table_name}.{col.name}: history_tracked present "
            f"({history_tracked_present}) and temporal_class present "
            f"({temporal_class_present}) must both hold"
        )

    if not temporal_class_present:
        return

    if col.temporal_class not in _TEMPORAL_CLASS_VALUES:
        messages.append(
            f"C13: {table_name}.{col.name}: temporal_class {col.temporal_class!r} "
            f"is outside {sorted(_TEMPORAL_CLASS_VALUES)!r}"
        )

    if col.temporal_class == "tracked" and col.history_tracked is not True:
        messages.append(
            f"C13: {table_name}.{col.name}: temporal_class='tracked' requires "
            f"history_tracked=True, got {col.history_tracked!r}"
        )

    if col.temporal_class == "slice_only" and col.history_tracked is not False:
        messages.append(
            f"C13: {table_name}.{col.name}: temporal_class='slice_only' requires "
            f"history_tracked=False, got {col.history_tracked!r}"
        )


def _is_identity_attribute_free_column(category: str, name: str) -> bool:
    """Whether C13 holds this column to carry neither temporal attribute.

    The records origin, origin_number, ref_kind__<n> and ref_index__<n> columns
    and the membership join_index column.

    Args:
        category: The owning table's category.
        name: The column name.

    Returns:
        True for a column C13's attribute-absence clause covers.
    """
    if category == "records":
        return name in ("origin", "origin_number") or name.startswith(
            (REF_KIND_PREFIX, REF_INDEX_PREFIX)
        )
    return category == "membership" and name == "join_index"


def _check_c13_attribute_absence(
    table_name: str, col: ColumnSpec, messages: list[str]
) -> None:
    """Check that an identity column carries neither temporal attribute.

    Args:
        table_name: The owning table, for error messages.
        col: A column `_is_identity_attribute_free_column` covers.
        messages: Accumulator; failures are appended here.
    """
    carried = [
        attribute
        for attribute, value in (
            ("history_tracked", col.history_tracked),
            ("temporal_class", col.temporal_class),
        )
        if value is not None
    ]
    if carried:
        messages.append(
            f"C13: {table_name}.{col.name}: carries {carried!r}; it must carry "
            f"neither history_tracked nor temporal_class"
        )


def _c13_history_ready(
    emit: "Emit", catalog_tables: set[str], skips: list[str]
) -> bool:
    """Whether the history catalog carries every column C13's genesis clause needs.

    Args:
        emit: An open emit.
        catalog_tables: Pre-fetched set of table names in the catalog.
        skips: Accumulator; a skip note is appended when the clause cannot run.

    Returns:
        True iff the semantic clause can safely query history.
    """
    if "history" not in catalog_tables:
        skips.append("history table absent from catalog — C13 semantic clause skipped")
        return False

    history_cat_cols = {name for name, _ in _catalog_columns(emit, "history")}
    missing = [
        c
        for c in ("kind", "property", "record_id", "sim_time")
        if c not in history_cat_cols
    ]
    if missing:
        skips.append(
            f"history table missing columns {missing!r} (C4 failure) — "
            f"C13 semantic clause skipped"
        )
        return False
    return True


def _check_c13_genesis(
    emit: "Emit",
    table_name: str,
    kind: str,
    prop: str,
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """Check C13's genesis-row semantic clause for one flagged prop__ column.

    Every record in records__<kind> must have a history row for (kind, property,
    record_id) at its own created_sim_time. record_id is part of the match: a
    rowless record does not pass vicariously because a sibling of the same kind
    shares its created_sim_time.

    Args:
        emit: An open emit.
        table_name: The owning records__<kind> table name.
        kind: The record kind.
        prop: The property name, without its prop__ prefix.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    if table_name not in catalog_tables:
        skips.append(
            f"C13: table {table_name!r} absent from catalog — genesis check for "
            f"(kind={kind!r}, property={prop!r}) skipped"
        )
        return

    cat_col_names = {name for name, _ in _catalog_columns(emit, table_name)}
    if "record_id" not in cat_col_names or "created_sim_time" not in cat_col_names:
        skips.append(
            f"C13: table {table_name!r} missing record_id/created_sim_time — "
            f"genesis check for (kind={kind!r}, property={prop!r}) skipped"
        )
        return

    tq = _quote_identifier(table_name)
    rows = emit.query(
        f'SELECT r."record_id" FROM {tq} r '
        f"LEFT JOIN history h ON h.kind = ? AND h.property = ? "
        f'  AND h.record_id = r."record_id" AND h.sim_time = r."created_sim_time" '
        f"WHERE h.record_id IS NULL "
        f'ORDER BY r."record_id"',
        (kind, prop),
    )
    for row in rows:
        record_id = str(row[0])
        messages.append(
            f"C13: records__{kind}.record_id={record_id!r} has no genesis history "
            f"row for (kind={kind!r}, property={prop!r}) at its own created_sim_time"
        )


def _check_c13(emit: "Emit") -> CheckResult:
    """C13: Temporal-class consistency. No skip guard.

    Structural clauses, from the sidecar: every records-category prop__ column
    carries both history_tracked and temporal_class; temporal_class is one of
    the three declared values; 'tracked' implies history_tracked true;
    'slice_only' implies history_tracked false. Every records origin,
    origin_number, ref_kind__<n> and ref_index__<n> column and every membership
    join_index column carries neither attribute.

    Semantic clause, over every prop__ column flagged history_tracked true (any
    class), for every record of that kind: history carries a row for (kind,
    record_id, property) at that record's own created_sim_time — the genesis row.
    Runs exhaustively (every record) rather than the published procedure's
    sample of up to ten records.

    Collection-struct properties stay outside the semantic clause's input set —
    excluded by the same round-trippable-type gate C6 uses (BIGINT, DOUBLE,
    BOOLEAN, VARCHAR); their changes emit membership tables, not history rows.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for check id "C13".
    """
    messages: list[str] = []
    skips: list[str] = []
    sidecar = emit.sidecar

    for table_spec in sidecar.tables():
        for col in table_spec.columns:
            if table_spec.category == "records" and col.name.startswith(PROP_PREFIX):
                _check_c13_structural(table_spec.name, col, messages)
            elif _is_identity_attribute_free_column(table_spec.category, col.name):
                _check_c13_attribute_absence(table_spec.name, col, messages)

    catalog_tables = _catalog_tables(emit)
    if _c13_history_ready(emit, catalog_tables, skips):
        for table_spec in sidecar.tables():
            if table_spec.category != "records":
                continue
            kind = table_spec.record_kind
            if kind is None:
                continue  # C3 owns this; avoid double-reporting
            for col in table_spec.columns:
                if not col.name.startswith(PROP_PREFIX):
                    continue
                if col.history_tracked is not True:
                    continue
                if col.type.upper().strip() not in ROUND_TRIPPABLE_TYPES:
                    continue
                prop = col.name[len(PROP_PREFIX) :]
                _check_c13_genesis(
                    emit, table_spec.name, kind, prop, catalog_tables, messages, skips
                )

    return CheckResult(
        check="C13",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _hidden_columns(raw: "Mapping[str, object]") -> list[str]:
    """The `<table>.<column>` names of every column entry carrying `hidden`.

    Read from the raw sidecar: `hidden` is a member the published surface
    refuses, so the parsed column model does not carry it.

    Args:
        raw: The raw base.json mapping.

    Returns:
        The offending column names, in sidecar order.
    """
    tables = raw.get("tables")
    found: list[str] = []
    for table in tables if isinstance(tables, list) else ():
        columns = table.get("columns") if isinstance(table, dict) else None
        for column in columns if isinstance(columns, list) else ():
            if isinstance(column, dict) and "hidden" in column:
                found.append(f"{table.get('name')}.{column.get('name')}")
    return found


def _check_c15(emit: "Emit") -> CheckResult:
    """C15: Surface consistency.

    surface == "published"; no `projection` block; no top-level `rule_docs`
    block; every engine_kinds entry's machinery is false; no column entry
    carries `hidden`. The other invariants of a published emit (no `firings`
    table, no provenance column group) are owned by C3 and C5.

    Reads only the sidecar; runs no data query.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for check id "C15".
    """
    messages: list[str] = []
    raw = emit.sidecar.raw

    surface = raw.get("surface")
    if surface != "published":
        messages.append(
            f"C15: sidecar surface must be 'published'; got {surface!r}"
            + (" (field absent)" if "surface" not in raw else "")
        )
    if "projection" in raw:
        messages.append(
            "C15: sidecar carries a 'projection' block — a published emit must not"
        )
    if "rule_docs" in raw:
        messages.append(
            "C15: sidecar carries a 'rule_docs' block — a published emit must not"
        )
    for name, entry in emit.sidecar.engine_kinds().items():
        if entry.machinery is not False:
            messages.append(
                f"C15: engine_kinds entry {name!r} is machinery — a published "
                f"emit's engine kinds are all machinery false"
            )
    for column in _hidden_columns(raw):
        messages.append(
            f"C15: column {column!r} carries 'hidden' — a published emit's do not"
        )

    return CheckResult(
        check="C15",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=(),
    )


def _check_c16_pair(
    emit: "Emit",
    kind: str,
    prop: str,
    options: tuple[str, ...],
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """Check C16's domain closure for one registry (kind, property) pair.

    Args:
        emit: An open emit.
        kind: The registry kind.
        prop: The registry property (without its `prop__` prefix).
        options: The entry's declared option strings.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    table_name = f"records__{kind}"
    if table_name not in catalog_tables:
        skips.append(
            f"C16: table {table_name!r} absent from catalog — "
            f"({kind!r}, {prop!r}) skipped"
        )
        return
    column = f"prop__{prop}"
    if column not in {name for name, _ in _catalog_columns(emit, table_name)}:
        skips.append(
            f"C16: column {column!r} absent from {table_name!r} — "
            f"({kind!r}, {prop!r}) skipped"
        )
        return
    quoted_column = _quote_identifier(column)
    rows = emit.query(
        f"SELECT DISTINCT CAST({quoted_column} AS VARCHAR) "
        f"FROM {_quote_identifier(table_name)} WHERE {quoted_column} IS NOT NULL",
        (),
    )
    offending = sorted({str(row[0]) for row in rows} - set(options))
    if offending:
        messages.append(
            f"C16: records__{kind} prop__{prop} carries value(s) {offending!r} "
            f"outside its declared enum_domains options {list(options)!r}"
        )


def _check_c16(emit: "Emit") -> CheckResult:
    """C16: Domain closure.

    For each (kind, property) in the sidecar's enum_domains registry whose
    records__<kind> table exists in the catalog and carries prop__<property>:
    every non-NULL value in that column, cast to VARCHAR, is one of the
    entry's declared option strings. The inverse of the registry's
    intent-not-observation stance: a declared option with no live row is
    conformant; a live value outside the declared list is the violation.
    Failure messages name the kind, property, and the sorted distinct
    offending values.

    Skips (recorded, not failures): enum_domains absent entirely; a registry
    kind with no records table in the emit (the registry is run-wide; an
    emit's table set may be narrower); a registry property whose column the
    table does not carry. Reads the registry through the sidecar's parsed
    enum_domains view, never the raw block.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for check id "C16".
    """
    messages: list[str] = []
    skips: list[str] = []

    enum_domains = emit.sidecar.enum_domains()
    if not enum_domains:
        skips.append("enum_domains absent from sidecar — C16 skipped")
        return CheckResult(check="C16", passed=True, messages=(), skips=tuple(skips))

    catalog_tables = _catalog_tables(emit)
    for kind, properties in enum_domains.items():
        for prop, options in properties.items():
            _check_c16_pair(emit, kind, prop, options, catalog_tables, messages, skips)

    return CheckResult(
        check="C16",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


# ---------------------------------------------------------------------------
# Exhaustive semantic checks (C17–C26)
# ---------------------------------------------------------------------------


def _row_message(
    check: str, table: str, column: str | None, record_id: object, reason: str
) -> str:
    """One row-level failure message, naming table, column, record_id and reason.

    Args:
        check: The check id.
        table: The table holding the row.
        column: The column judged, or None for a row-level clause.
        record_id: The row's record_id.
        reason: Why it fails.

    Returns:
        The message.
    """
    at = f"table {table!r}" + (f" column {column!r}" if column is not None else "")
    return f"{check}: {at} record_id {record_id!r}: {reason}"


def _c17_target_relation(
    emit: "Emit",
    target: "TableSpec",
    read: tuple[str, ...],
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> str | None:
    """The relation C17 resolves ids against in `target`, or None when it
    cannot: the table itself; an empty relation of `read` when the table is
    empty and its entry lacks one of `read` (no row to resolve to, and no
    row of its own breaks anything); None when its entry lacks one on a
    table with rows (a C17 failure) or the catalog lacks one (a skip).

    Args:
        emit: An open emit.
        target: The records table ids name.
        read: Its columns the resolution reads.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.

    Returns:
        A SQL relation, or None.
    """
    if not _columns_declared(target, read, "C17", messages):
        if target.rows > 0:
            return None
        columns = ", ".join(f"NULL AS {_quote_identifier(column)}" for column in read)
        return f"(SELECT {columns} WHERE FALSE)"
    if not _catalog_ready(emit, catalog_tables, target.name, read, "C17", skips):
        return None
    return _quote_identifier(target.name)


def _c17_may_fail(emit: "Emit", target_name: str, ref_index: str | None) -> str:
    """The C17 HAVING filter keeping only the reference rows that may fail.

    A row may fail when it resolves to other than one target row, or, with a
    ref_index__<n> sibling, when the target's record_index differs from it.
    SQL's comparison of the two indexes is the codec's only where the target's
    record_index is BIGINT; with any other type (or no such catalog column)
    every row is left to the comparison in Python.

    Args:
        emit: An open emit, its catalog snapshot in place.
        target_name: The target kind's records table.
        ref_index: The reference's ref_index__<n> sibling, or None.

    Returns:
        A predicate over the grouped join of `r` (the source) to `t` (the
        target).
    """
    may_fail = 'count(t."record_id") <> 1'
    if ref_index is None:
        return may_fail
    index_type = dict(_catalog_columns(emit, target_name)).get("record_index")
    if index_type is None or normalize_type(index_type) != "BIGINT":
        return "TRUE"
    return (
        f'{may_fail} OR min(t."record_index") IS DISTINCT FROM '
        f"TRY_CAST(r.{_quote_identifier(ref_index)} AS BIGINT)"
    )


def _c17_resolve(
    emit: "Emit",
    source: "TableSpec",
    column: str,
    ref_index: str | None,
    kind: str,
    kind_column: str | None,
    target: "TableSpec | None",
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """Resolve one reference column's rows naming `kind` against its target.

    Each non-NULL value resolves to exactly one row of the target on the same
    fork_path, whatever its `active`; with a ref_index__<n> sibling, that row's
    record_index equals it.

    Args:
        emit: An open emit.
        source: The records table holding the reference.
        column: The reference's prop__<n> column.
        ref_index: Its ref_index__<n> sibling, or None when it has none.
        kind: The target kind.
        kind_column: The any-kind reference's ref_kind__<n> (rows are those
            naming `kind`), or None for a fixed reference.
        target: The target kind's records table entry, or None when there is
            none.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    sq = _quote_identifier(source.name)
    cq = _quote_identifier(column)
    kind_filter = (
        f" AND r.{_quote_identifier(kind_column)} = ?"
        if kind_column is not None
        else ""
    )
    kind_params: tuple[object, ...] = (kind,) if kind_column is not None else ()
    if target is None:
        rows = emit.query(
            f'SELECT r."record_id" FROM {sq} r WHERE r.{cq} IS NOT NULL{kind_filter} '
            f'ORDER BY r."record_id"',
            kind_params,
        )
        for row in rows:
            messages.append(
                _row_message(
                    "C17",
                    source.name,
                    column,
                    row[0],
                    f"names kind {kind!r}, which has no records table",
                )
            )
        return

    target_columns = ("fork_path", "record_id") + (
        ("record_index",) if ref_index is not None else ()
    )
    target_relation = _c17_target_relation(
        emit, target, target_columns, catalog_tables, messages, skips
    )
    if target_relation is None:
        return
    index_select = (
        f', min(t."record_index"), TRY_CAST(r.{_quote_identifier(ref_index)} AS BIGINT)'
        if ref_index is not None
        else ", NULL, NULL"
    )
    index_group = f", r.{_quote_identifier(ref_index)}" if ref_index is not None else ""
    rows = emit.query(
        f'SELECT r."record_id", r.{cq}, count(t."record_id"){index_select} '
        f"FROM {sq} r LEFT JOIN {target_relation} t "
        f'ON t."fork_path" = r."fork_path" AND t."record_id" = r.{cq} '
        f"WHERE r.{cq} IS NOT NULL{kind_filter} "
        f'GROUP BY r.rowid, r."record_id", r.{cq}{index_group} '
        f"HAVING {_c17_may_fail(emit, target.name, ref_index)} "
        f'ORDER BY r."record_id"',
        kind_params,
    )
    for record_id, value, matches, target_index, own_index in rows:
        if matches != 1:
            reason = (
                f"{kind}:{value} resolves to {matches} rows of {target.name!r} "
                f"on its fork_path, not exactly one"
            )
        elif ref_index is not None and target_index != own_index:
            reason = (
                f"{ref_index} is {own_index!r}, but {kind}:{value}'s record_index "
                f"is {target_index!r}"
            )
        else:
            continue
        messages.append(_row_message("C17", source.name, column, record_id, reason))


def _check_c17_reference(
    emit: "Emit",
    source: "TableSpec",
    col: ColumnSpec,
    records: dict[str, "TableSpec"],
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C17 over one fixed or any-kind reference column of a records table.

    Args:
        emit: An open emit.
        source: The records table holding the reference.
        col: Its prop__<n> column, carrying references or references_kind_column.
        records: record_kind -> records table entry.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    suffix = col.name[len(PROP_PREFIX) :]
    declared = {c.name for c in source.columns}
    ref_index = REF_INDEX_PREFIX + suffix
    sibling = ref_index if ref_index in declared else None
    needed = ("fork_path", "record_id", col.name) + (
        (sibling,) if sibling is not None else ()
    )
    if col.references_kind_column is None:
        assert col.references is not None
        if _columns_declared(source, needed, "C17", messages) and _catalog_ready(
            emit, catalog_tables, source.name, needed, "C17", skips
        ):
            _c17_resolve(
                emit,
                source,
                col.name,
                sibling,
                col.references,
                None,
                records.get(col.references),
                catalog_tables,
                messages,
                skips,
            )
        return

    kind_column = REF_KIND_PREFIX + suffix
    if not _columns_declared(
        source, needed + (kind_column,), "C17", messages
    ) or not _catalog_ready(
        emit, catalog_tables, source.name, needed + (kind_column,), "C17", skips
    ):
        return
    sq = _quote_identifier(source.name)
    cq = _quote_identifier(col.name)
    kq = _quote_identifier(kind_column)
    allowed = list(col.references_kinds or ())
    outside = emit.query(
        f'SELECT "record_id", {kq} FROM {sq} WHERE {cq} IS NOT NULL '
        f"AND ({kq} IS NULL OR NOT list_contains(?::VARCHAR[], {kq})) "
        f'ORDER BY "record_id"',
        (allowed,),
    )
    for record_id, kind in outside:
        messages.append(
            _row_message(
                "C17",
                source.name,
                col.name,
                record_id,
                f"{kind_column} {kind!r} is not in references_kinds {allowed!r}",
            )
        )
    kinds = emit.query(
        f"SELECT DISTINCT {kq} FROM {sq} WHERE {cq} IS NOT NULL "
        f"AND list_contains(?::VARCHAR[], {kq}) ORDER BY {kq}",
        (allowed,),
    )
    for (kind,) in kinds:
        _c17_resolve(
            emit,
            source,
            col.name,
            sibling,
            str(kind),
            kind_column,
            records.get(str(kind)),
            catalog_tables,
            messages,
            skips,
        )


def _check_c17_ids_of_kind_in(
    emit: "Emit",
    membership: "TableSpec",
    col: ColumnSpec,
    records: dict[str, "TableSpec"],
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C17 over one membership element column carrying ids_of_kind_in.

    The kind is the owning row's value of the named column; it is in the
    column's references_kinds, has a records table, and each comma-separated
    id is a record_id of that table on the row's fork_path.

    Args:
        emit: An open emit.
        membership: The membership table.
        col: The element column.
        records: record_kind -> records table entry.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    owner = records.get(str(membership.record_kind))
    kind_column = str(col.ids_of_kind_in)
    if owner is None or kind_column not in {c.name for c in owner.columns}:
        skips.append(
            f"C17: {membership.name}.{col.name}: ids_of_kind_in {kind_column!r} "
            f"names no column of the owning records table (C3 failure) — skipped"
        )
        return
    member_read = ("fork_path", "record_id", col.name)
    owner_read = ("fork_path", "record_id", kind_column)
    if (
        not _columns_declared(membership, member_read, "C17", messages)
        or not _columns_declared(owner, owner_read, "C17", messages)
        or not _catalog_ready(
            emit, catalog_tables, membership.name, member_read, "C17", skips
        )
        or not _catalog_ready(
            emit, catalog_tables, owner.name, owner_read, "C17", skips
        )
    ):
        return
    eq = _quote_identifier(col.name)
    kq = f"o.{_quote_identifier(kind_column)}"
    joined = (
        f"FROM {_quote_identifier(membership.name)} m "
        f"LEFT JOIN {_quote_identifier(owner.name)} o "
        f'ON o."fork_path" = m."fork_path" AND o."record_id" = m."record_id" '
        f"WHERE m.{eq} IS NOT NULL"
    )
    allowed = list(col.references_kinds or ())
    outside = emit.query(
        f'SELECT m."record_id", {kq} {joined} '
        f"AND ({kq} IS NULL OR NOT list_contains(?::VARCHAR[], {kq})) "
        f'ORDER BY m."record_id"',
        (allowed,),
    )
    for record_id, kind in outside:
        messages.append(
            _row_message(
                "C17",
                membership.name,
                col.name,
                record_id,
                f"the owning row's {kind_column} {kind!r} is not in "
                f"references_kinds {allowed!r}",
            )
        )
    kinds = emit.query(
        f"SELECT DISTINCT {kq} {joined} AND list_contains(?::VARCHAR[], {kq}) "
        f"ORDER BY {kq}",
        (allowed,),
    )
    for (kind,) in kinds:
        target = records.get(str(kind))
        if target is None:
            messages.append(
                f"C17: table {membership.name!r} column {col.name!r}: owning rows "
                f"name kind {kind!r}, which has no records table"
            )
            continue
        target_relation = _c17_target_relation(
            emit, target, ("fork_path", "record_id"), catalog_tables, messages, skips
        )
        if target_relation is None:
            continue
        unresolved = emit.query(
            f"SELECT x.record_id, x.id FROM ("
            f'  SELECT m."fork_path" AS fork_path, m."record_id" AS record_id, '
            f"    unnest(string_split(m.{eq}, ',')) AS id {joined} AND {kq} = ?"
            f") x LEFT JOIN {target_relation} t "
            f'ON t."fork_path" = x.fork_path AND t."record_id" = x.id '
            f'WHERE t."record_id" IS NULL ORDER BY x.record_id, x.id',
            (kind,),
        )
        for record_id, member_id in unresolved:
            messages.append(
                _row_message(
                    "C17",
                    membership.name,
                    col.name,
                    record_id,
                    f"id {member_id!r} is no record_id of {target.name!r} on its "
                    f"fork_path",
                )
            )


def _check_c17_member_kind(
    emit: "Emit",
    membership: "TableSpec",
    col: ColumnSpec,
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C17 over one member__<f>__kind column: every non-NULL value is in its
    references_kinds.

    Args:
        emit: An open emit.
        membership: The membership table.
        col: The member__<f>__kind column.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    read = ("record_id", col.name)
    if not _columns_declared(membership, read, "C17", messages) or not _catalog_ready(
        emit, catalog_tables, membership.name, read, "C17", skips
    ):
        return
    kq = _quote_identifier(col.name)
    allowed = list(col.references_kinds or ())
    rows = emit.query(
        f'SELECT "record_id", {kq} FROM {_quote_identifier(membership.name)} '
        f"WHERE {kq} IS NOT NULL AND NOT list_contains(?::VARCHAR[], {kq}) "
        f'ORDER BY "record_id", {kq}',
        (allowed,),
    )
    for record_id, kind in rows:
        messages.append(
            _row_message(
                "C17",
                membership.name,
                col.name,
                record_id,
                f"member kind {kind!r} is not in references_kinds {allowed!r}",
            )
        )


def _check_c17(emit: "Emit") -> CheckResult:
    """C17: Reference resolution, exhaustive.

    Every non-NULL fixed or any-kind reference resolves to exactly one row of
    its target records table on the same fork_path, whatever `active`; where
    the column has a ref_index__<n> sibling, that row's record_index equals
    it; an any-kind row's ref_kind__<n> is in references_kinds; every id of an
    ids_of_kind_in element resolves in the table its owning row names; every
    member__<f>__kind value is in its references_kinds. Messages name table,
    column, record_id and reason. An identity column a clause reads that a
    table's entry does not declare fails C17 on a table with rows.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C17.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    tables = emit.sidecar.tables()
    records = records_by_kind(tables)

    for table_spec in tables:
        for col in table_spec.columns:
            if table_spec.category == "records":
                if col.name.startswith(PROP_PREFIX) and (
                    col.references is not None or col.references_kind_column is not None
                ):
                    _check_c17_reference(
                        emit, table_spec, col, records, catalog_tables, messages, skips
                    )
            elif table_spec.category == "membership":
                if col.ids_of_kind_in is not None:
                    _check_c17_ids_of_kind_in(
                        emit, table_spec, col, records, catalog_tables, messages, skips
                    )
                if col.name.startswith("member__") and col.name.endswith("__kind"):
                    _check_c17_member_kind(
                        emit, table_spec, col, catalog_tables, messages, skips
                    )

    return CheckResult(
        check="C17",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def run_sql(column_expr: str) -> str:
    """A run value read as BIGINT: `column_expr` through TRY_CAST, so a run
    column of any type compares numerically and a value that does not cast
    reads NULL.

    Args:
        column_expr: The SQL expression of the run column.

    Returns:
        The cast expression.
    """
    return f"TRY_CAST({column_expr} AS BIGINT)"


def declared_roles(
    lifecycles: "Mapping[str, LifecycleEntry]", collection: str | None
) -> list[tuple[str, str, str]]:
    """Every role the lifecycles declare.

    Args:
        lifecycles: The `lifecycles` registry.
        collection: The role collection to keep; None for both.

    Returns:
        `(lifecycle, role name, kind)` per role, in registry order.
    """
    return [
        (lifecycle.name, role.name, role.kind)
        for lifecycle in lifecycles.values()
        for role in lifecycle.roles.values()
        if collection is None or role.collection == collection
    ]


def undeclared_role_sql(
    lifecycle_expr: str,
    role_expr: str,
    kind_expr: str,
    roles: "Sequence[tuple[str, str, str]]",
) -> tuple[str, tuple[object, ...]]:
    """Whether a binding is none of the declared `roles` (C18); never NULL.

    Args:
        lifecycle_expr: The SQL expression of the binding's lifecycle.
        role_expr: The SQL expression of its role name.
        kind_expr: The SQL expression of its bound record's kind.
        roles: `declared_roles`' result.

    Returns:
        The boolean expression and its bind parameters, in order.
    """
    if not roles:
        return "TRUE", ()
    declared = " OR ".join(
        f"(CAST({lifecycle_expr} AS VARCHAR) = ? AND CAST({role_expr} AS VARCHAR) = ? "
        f"AND CAST({kind_expr} AS VARCHAR) = ?)"
        for _ in roles
    )
    return (
        f"NOT COALESCE({declared}, FALSE)",
        tuple(value for role in roles for value in role),
    )


def _c18_role_reason(
    lifecycles: "Mapping[str, LifecycleEntry]",
    lifecycle: object,
    role_name: object,
    kind: object,
    collection: str | None,
) -> str:
    """Why a binding is no declared role.

    Args:
        lifecycles: The `lifecycles` registry.
        lifecycle: The binding's lifecycle.
        role_name: Its role name.
        kind: Its bound record's kind.
        collection: The role collection holding it; None for a decision's
            bindings.

    Returns:
        The reason.
    """
    entry = lifecycles.get(str(lifecycle))
    role = entry.roles.get(str(role_name)) if entry is not None else None
    if role is None:
        return f"role {role_name!r} is not declared by lifecycle {lifecycle!r}"
    if collection is not None and role.collection != collection:
        return (
            f"role {role_name!r} of lifecycle {lifecycle!r} is declared in "
            f"{role.collection!r}, not {collection!r}"
        )
    return (
        f"role {role_name!r} of lifecycle {lifecycle!r} holds {role.kind!r}, "
        f"not {kind!r}"
    )


def _uncast_reason(column: str, raw: object) -> str:
    """Why a non-NULL run value that does not cast to BIGINT fails C18.

    Args:
        column: The run column.
        raw: The value as stored.

    Returns:
        The reason.
    """
    return f"{column} {raw!r} does not cast to BIGINT"


def _run_bound_sql(
    emit: "Emit",
    catalog_tables: set[str],
    holder: "TableSpec",
    type_entry: "TypeEntry",
    alias: str,
    lifecycle_expr: str,
    messages: list[str],
    skips: list[str],
) -> tuple[str, tuple[object, ...]] | None:
    """A SQL expression for the prop__run__<L> of `alias`'s row of `holder`,
    where L is the value of `lifecycle_expr`, read as BIGINT; NULL for a
    lifecycle the type does not run or whose run column the table does not
    declare (C12's failure), or for a run value that does not cast (the
    holder's own row fails C18 for it). A `holder` entry lacking `fork_path`
    or `record_id` fails C18 on a table with rows.

    Args:
        emit: An open emit.
        catalog_tables: Pre-fetched set of table names in the catalog.
        holder: The type's records table, carrying the run columns.
        type_entry: The type.
        alias: The SQL alias of `holder`.
        lifecycle_expr: The SQL expression naming the lifecycle per row.
        messages: Accumulator for failure messages.
        skips: Accumulator; a skip note is appended when the catalog lacks
            the table or a column it reads.

    Returns:
        The expression and its bind parameters, in order; None when the
        sidecar or the catalog cannot serve it.
    """
    declared = {c.name for c in holder.columns}
    lifecycles = tuple(
        name for name in type_entry.lifecycles if PS_RUN_PREFIX + name in declared
    )
    if not _columns_declared(
        holder, _IDENTITY_READ, "C18", messages
    ) or not _catalog_ready(
        emit,
        catalog_tables,
        holder.name,
        _IDENTITY_READ + tuple(PS_RUN_PREFIX + n for n in lifecycles),
        "C18",
        skips,
    ):
        return None
    if not lifecycles:
        return "NULL", ()
    whens = " ".join(
        f"WHEN ? THEN {run_sql(f'{alias}.{_quote_identifier(PS_RUN_PREFIX + name)}')}"
        for name in lifecycles
    )
    return f"CASE {lifecycle_expr} {whens} END", lifecycles


def _c18_run_reason(
    lifecycle: object,
    raw: object,
    run: object,
    bound: object,
    lifecycles: tuple[str, ...],
    holder: str,
    run_column: str,
) -> str:
    """Why a (lifecycle, run) pair fails its holder's run bound.

    Args:
        lifecycle: The row's lifecycle value.
        raw: The row's run value as stored.
        run: The row's run value read as BIGINT (None when it does not cast).
        bound: The holder's prop__run__<lifecycle> value, read as BIGINT.
        lifecycles: The holder type's lifecycles.
        holder: Who must run the lifecycle ("owner", "subject"), for the reason.
        run_column: The row's run column, for the reason.

    Returns:
        The reason.
    """
    if lifecycle not in lifecycles:
        return (
            f"lifecycle not run by {holder} ({lifecycle!r} not in {list(lifecycles)!r})"
        )
    if raw is not None and run is None:
        return _uncast_reason(run_column, raw)
    return f"run {raw!r} outside 1..{bound!r} ({holder}'s run__{lifecycle})"


def _check_c18_lifecycle_rows(
    emit: "Emit",
    table_spec: "TableSpec",
    lifecycle: "LifecycleEntry",
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C18's per-row clauses for one type's lifecycle block.

    run >= 0; state and entered NULL exactly when run == 0; a non-NULL state is
    a state of L.

    Args:
        emit: An open emit.
        table_spec: The type's records table.
        lifecycle: The lifecycle.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    state_col, run_col, entered_col = (
        prefix + lifecycle.name for prefix, _ in PS_LIFECYCLE_COLUMNS
    )
    columns = ("record_id", state_col, run_col, entered_col)
    if not _columns_declared(
        table_spec, columns, "C18", messages
    ) or not _catalog_ready(
        emit, catalog_tables, table_spec.name, columns, "C18", skips
    ):
        return
    sq, rq, eq = (_quote_identifier(c) for c in (state_col, run_col, entered_col))
    states = [state.name for state in lifecycle.states]
    rows = emit.query(
        f"SELECT * FROM ("
        f'  SELECT "record_id" AS record_id, {rq} AS raw, {run_sql(rq)} AS run, '
        f"    {sq} AS state, {eq} AS entered "
        f"  FROM {_quote_identifier(table_spec.name)}"
        f") WHERE run IS NULL OR run < 0 OR (state IS NULL) <> (run = 0) "
        f"OR (entered IS NULL) <> (run = 0) "
        f"OR (state IS NOT NULL AND NOT list_contains(?::VARCHAR[], state)) "
        f"ORDER BY record_id",
        (states,),
    )
    for record_id, raw, run, state, entered in rows:
        reasons: list[str] = []
        if raw is not None and run is None:
            reasons.append(_uncast_reason(run_col, raw))
        else:
            if not isinstance(run, int) or run < 0:
                reasons.append(f"{run_col} {raw!r} is not >= 0")
            if (state is None) != (run == 0):
                reasons.append(
                    f"{state_col} {state!r} is not NULL exactly when run is 0"
                )
            if (entered is None) != (run == 0):
                reasons.append(
                    f"{entered_col} {entered!r} is not NULL exactly when run is 0"
                )
        if state is not None and state not in states:
            reasons.append(
                f"{state_col} {state!r} is not a state of {lifecycle.name!r}"
            )
        messages.append(
            _row_message("C18", table_spec.name, None, record_id, "; ".join(reasons))
        )


def _check_c18_history_states(
    emit: "Emit",
    kind: str,
    lifecycle: "LifecycleEntry",
    history: "TableSpec | None",
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C18's history clause: every non-NULL state__<L> value of the kind is a
    state of L.

    Args:
        emit: An open emit.
        kind: The type running the lifecycle.
        lifecycle: The lifecycle.
        history: The history table entry; None when the sidecar lists none
            (C3's failure).
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    read = ("kind", "record_id", "property", "sim_time", "value")
    if (
        history is not None and not _columns_declared(history, read, "C18", messages)
    ) or not _catalog_ready(
        emit, catalog_tables, _PS_HISTORY_TABLE, read, "C18", skips
    ):
        return
    prop = lifecycle_state_property(lifecycle.name)
    rows = emit.query(
        "SELECT record_id, sim_time, value FROM history "
        "WHERE kind = ? AND property = ? AND value IS NOT NULL "
        "AND NOT list_contains(?::VARCHAR[], value) ORDER BY record_id, sim_time",
        (kind, prop, [state.name for state in lifecycle.states]),
    )
    for record_id, sim_time, value in rows:
        messages.append(
            f"C18: history (kind={kind!r}, record_id={record_id!r}, "
            f"property={prop!r}, sim_time={sim_time!r}): value {value!r} is not a "
            f"state of {lifecycle.name!r}"
        )


def _check_c18_roles(
    emit: "Emit",
    membership: "TableSpec",
    owner: "TableSpec",
    type_entry: "TypeEntry",
    lifecycles: "Mapping[str, LifecycleEntry]",
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C18's role clauses for one roles__bound / roles__output table.

    elem__lifecycle is in the owner type's lifecycles and 1 <= elem__run <=
    the owning row's run__<elem__lifecycle>; elem__role_name is a role that
    lifecycle declares, in this collection and of the kind
    member__bound__kind.

    Args:
        emit: An open emit.
        membership: The roles membership table.
        owner: The owning type's records table.
        type_entry: The owning type.
        lifecycles: The `lifecycles` registry.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    columns = (
        PS_ROLE_LIFECYCLE_COLUMN,
        PS_ROLE_RUN_COLUMN,
        PS_ROLE_NAME_COLUMN,
        PS_ROLE_KIND_COLUMN,
    )
    read = ("fork_path", "record_id", *columns)
    if not _columns_declared(membership, read, "C18", messages) or not _catalog_ready(
        emit, catalog_tables, membership.name, read, "C18", skips
    ):
        return
    lq, run_q, role_q, kind_q = (f"m.{_quote_identifier(c)}" for c in columns)
    bound_expr = _run_bound_sql(
        emit, catalog_tables, owner, type_entry, "o", lq, messages, skips
    )
    if bound_expr is None:
        return
    bound_sql, bound_params = bound_expr
    undeclared_sql, role_params = undeclared_role_sql(
        "lifecycle",
        "role_name",
        "kind",
        declared_roles(lifecycles, membership.property),
    )
    rows = emit.query(
        f"SELECT * FROM (SELECT *, lifecycle IS NULL "
        f"    OR NOT list_contains(?::VARCHAR[], lifecycle) OR run IS NULL "
        f"    OR bound IS NULL OR run < 1 OR run > bound AS run_fails, "
        f"    {undeclared_sql} AS role_fails "
        f'  FROM (SELECT m."record_id" AS record_id, {lq} AS lifecycle, '
        f"      {run_q} AS raw, {run_sql(run_q)} AS run, {bound_sql} AS bound, "
        f"      {role_q} AS role_name, {kind_q} AS kind "
        f"    FROM {_quote_identifier(membership.name)} m "
        f"    LEFT JOIN {_quote_identifier(owner.name)} o "
        f'    ON o."fork_path" = m."fork_path" AND o."record_id" = m."record_id")'
        f") WHERE run_fails OR role_fails ORDER BY ALL",
        ([*type_entry.lifecycles], *role_params, *bound_params),
    )
    for (
        record_id,
        lifecycle,
        raw,
        run,
        bound,
        role,
        kind,
        run_fails,
        role_fails,
    ) in rows:
        reasons = []
        if run_fails:
            reasons.append(
                _c18_run_reason(
                    lifecycle,
                    raw,
                    run,
                    bound,
                    type_entry.lifecycles,
                    "owner",
                    PS_ROLE_RUN_COLUMN,
                )
            )
        if role_fails:
            reasons.append(
                _c18_role_reason(lifecycles, lifecycle, role, kind, membership.property)
            )
        messages.append(
            _row_message("C18", membership.name, None, record_id, "; ".join(reasons))
        )


def _check_c18_bindings(
    emit: "Emit",
    bindings: "TableSpec",
    decisions: "TableSpec",
    lifecycles: "Mapping[str, LifecycleEntry]",
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C18's clause over the decisions' bindings: elem__role_name is a role
    the decision's lifecycle declares, of the kind member__bound__kind.

    Args:
        emit: An open emit.
        bindings: The bindings membership table.
        decisions: The engine__decision records table; when its entry lacks
            a column read here, `_check_c18_engine_rows` names it.
        lifecycles: The `lifecycles` registry.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    read = (*_IDENTITY_READ, PS_ROLE_NAME_COLUMN, PS_ROLE_KIND_COLUMN)
    held = (*_IDENTITY_READ, PS_ENGINE_LIFECYCLE_COLUMN)
    if (
        not _columns_declared(bindings, read, "C18", messages)
        or not set(held) <= {c.name for c in decisions.columns}
        or not _catalog_ready(emit, catalog_tables, bindings.name, read, "C18", skips)
        or not _catalog_ready(emit, catalog_tables, decisions.name, held, "C18", skips)
    ):
        return
    undeclared_sql, role_params = undeclared_role_sql(
        "lifecycle", "role_name", "kind", declared_roles(lifecycles, None)
    )
    rows = emit.query(
        f"SELECT * FROM ("
        f'  SELECT b."record_id" AS record_id, '
        f"    d.{_quote_identifier(PS_ENGINE_LIFECYCLE_COLUMN)} AS lifecycle, "
        f"    b.{_quote_identifier(PS_ROLE_NAME_COLUMN)} AS role_name, "
        f"    b.{_quote_identifier(PS_ROLE_KIND_COLUMN)} AS kind "
        f"  FROM {_quote_identifier(bindings.name)} b "
        f"  LEFT JOIN {_quote_identifier(decisions.name)} d "
        f'  ON d."fork_path" = b."fork_path" AND d."record_id" = b."record_id"'
        f") WHERE {undeclared_sql} ORDER BY ALL",
        role_params,
    )
    for record_id, lifecycle, role_name, kind in rows:
        messages.append(
            _row_message(
                "C18",
                bindings.name,
                None,
                record_id,
                _c18_role_reason(lifecycles, lifecycle, role_name, kind, None),
            )
        )


def _check_c18_engine_rows(
    emit: "Emit",
    table_spec: "TableSpec",
    lifecycle_rows_only: bool,
    types: "Mapping[str, TypeEntry]",
    records: dict[str, "TableSpec"],
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C18's clause over an engine__decision or engine__waiter table.

    Per row (with a non-NULL prop__lifecycle when `lifecycle_rows_only`): its
    subject kind is a type; the subject row exists on the row's fork_path; the
    lifecycle is run by the subject's type; 1 <= prop__run <= the subject's
    prop__run__<lifecycle>. A table entry with rows that lacks one of the
    four columns fails naming the table and column.

    Args:
        emit: An open emit.
        table_spec: The engine kind's records table.
        lifecycle_rows_only: Whether only rows carrying a lifecycle are held.
        types: The `types` registry.
        records: record_kind -> records table entry.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    columns = (
        PS_ENGINE_LIFECYCLE_COLUMN,
        PS_ENGINE_RUN_COLUMN,
        PS_ENGINE_SUBJECT_COLUMN,
        PS_ENGINE_SUBJECT_KIND_COLUMN,
    )
    read = ("fork_path", "record_id", *columns)
    if not _columns_declared(table_spec, read, "C18", messages) or not _catalog_ready(
        emit, catalog_tables, table_spec.name, read, "C18", skips
    ):
        return
    lq, rq, sq, kq = (f"w.{_quote_identifier(c)}" for c in columns)
    wq = _quote_identifier(table_spec.name)
    row_filter = f" AND {lq} IS NOT NULL" if lifecycle_rows_only else ""
    type_names = sorted(types)
    not_types = emit.query(
        f'SELECT w."record_id", {kq} FROM {wq} w '
        f"WHERE ({kq} IS NULL OR NOT list_contains(?::VARCHAR[], {kq})){row_filter} "
        f'ORDER BY w."record_id"',
        (type_names,),
    )
    for record_id, kind in not_types:
        messages.append(
            _row_message(
                "C18",
                table_spec.name,
                None,
                record_id,
                f"subject is not a type ({kind!r})",
            )
        )
    kinds = emit.query(
        f"SELECT DISTINCT {kq} FROM {wq} w "
        f"WHERE list_contains(?::VARCHAR[], {kq}){row_filter} ORDER BY {kq}",
        (type_names,),
    )
    for (kind,) in kinds:
        subject = types[str(kind)]
        subject_table = records.get(subject.name)
        if subject_table is None:
            skips.append(
                f"C18: kind {subject.name!r} has no records table (C3 failure) — "
                f"{table_spec.name!r} rows naming it skipped"
            )
            continue
        bound_expr = _run_bound_sql(
            emit, catalog_tables, subject_table, subject, "s", lq, messages, skips
        )
        if bound_expr is None:
            continue
        bound_sql, bound_params = bound_expr
        rows = emit.query(
            f"SELECT * FROM ("
            f'  SELECT w."record_id" AS record_id, s."record_id" AS subject_id, '
            f"    {lq} AS lifecycle, {rq} AS raw, {run_sql(rq)} AS run, "
            f"    {bound_sql} AS bound "
            f"  FROM {wq} w LEFT JOIN {_quote_identifier(subject_table.name)} s "
            f'  ON s."fork_path" = w."fork_path" AND s."record_id" = {sq} '
            f"  WHERE {kq} = ?{row_filter}"
            f") WHERE subject_id IS NULL OR lifecycle IS NULL "
            f"OR NOT list_contains(?::VARCHAR[], lifecycle) "
            f"OR run IS NULL OR bound IS NULL OR run < 1 OR run > bound "
            f"ORDER BY record_id",
            bound_params + (kind, list(subject.lifecycles)),
        )
        for record_id, subject_id, lifecycle, raw, run, bound in rows:
            reason = (
                "subject row absent"
                if subject_id is None
                else _c18_run_reason(
                    lifecycle,
                    raw,
                    run,
                    bound,
                    subject.lifecycles,
                    "subject",
                    PS_ENGINE_RUN_COLUMN,
                )
            )
            messages.append(
                _row_message("C18", table_spec.name, None, record_id, reason)
            )


def _check_c18(emit: "Emit") -> CheckResult:
    """C18: Lifecycle state, exhaustive.

    Per type and lifecycle — run >= 0, state and entered NULL exactly when
    run == 0, a non-NULL state is a state of L; every non-NULL history
    state__<L> value is a state of L; roles__bound / roles__output rows:
    elem__lifecycle in the owner type's lifecycles and 1 <= elem__run <= the
    owner row's run__<elem__lifecycle>, and elem__role_name a role that
    lifecycle declares, in this collection and of the kind
    member__bound__kind; every engine__decision row and every
    engine__waiter row with non-NULL prop__lifecycle: its subject is a type,
    the subject row exists, the subject's type runs the lifecycle, and the
    run is within 1..the subject's run; every engine__decision bindings row:
    elem__role_name is a role its decision's lifecycle declares, of the kind
    member__bound__kind. A column these read that the sidecar does not declare
    on a table with rows fails naming table and column; an empty table passes.
    Absent engine tables pass with no skip. A lifecycle the registry does not
    declare is C12's failure and is skipped here. Every run value (prop__run__<L>, a
    roles elem__run, an engine row's prop__run) is read through TRY_CAST AS BIGINT,
    whatever the column's type: a value that casts is judged as above; a non-NULL
    value that does not cast fails at its row, naming the column.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C18.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    sidecar = emit.sidecar
    tables = sidecar.tables()
    types = sidecar.types()
    lifecycles = sidecar.lifecycles()
    records = records_by_kind(tables)
    history = next((spec for spec in tables if spec.name == _PS_HISTORY_TABLE), None)

    for kind, table_spec in records.items():
        type_entry = types.get(kind)
        if type_entry is None:
            continue
        for name in type_entry.lifecycles:
            lifecycle = lifecycles.get(name)
            if lifecycle is None:
                skips.append(
                    f"C18: type {kind!r} lists lifecycle {name!r}, which the "
                    f"registry does not declare (C12 failure) — skipped"
                )
                continue
            _check_c18_lifecycle_rows(
                emit, table_spec, lifecycle, catalog_tables, messages, skips
            )
            _check_c18_history_states(
                emit, kind, lifecycle, history, catalog_tables, messages, skips
            )

    for table_spec in tables:
        owner = records.get(str(table_spec.record_kind))
        if (
            table_spec.category == "membership"
            and table_spec.property in PS_ROLE_COLLECTIONS
            and table_spec.record_kind in types
            and owner is not None
        ):
            _check_c18_roles(
                emit,
                table_spec,
                owner,
                types[str(table_spec.record_kind)],
                lifecycles,
                catalog_tables,
                messages,
                skips,
            )
        elif (
            table_spec.category == "membership"
            and (table_spec.record_kind, table_spec.property) == PS_DECISION_BINDINGS
            and owner is not None
        ):
            _check_c18_bindings(
                emit, table_spec, owner, lifecycles, catalog_tables, messages, skips
            )

    for kind, lifecycle_rows_only in PS_LIFECYCLE_ENGINE_KINDS:
        engine_table = records.get(kind)
        if engine_table is not None:
            _check_c18_engine_rows(
                emit,
                engine_table,
                lifecycle_rows_only,
                types,
                records,
                catalog_tables,
                messages,
                skips,
            )

    return CheckResult(
        check="C18",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _c19_entry_reasons(
    origin: "OriginEntry",
    number: object,
    link_values: dict[str, object],
) -> list[str]:
    """Why a row of one origin entry fails C19's per-row clauses.

    Args:
        origin: The row's origin entry.
        number: The row's origin_number.
        link_values: Each link column of the type -> the row's value.

    Returns:
        The reasons; empty when the row conforms.
    """
    reasons: list[str] = []
    listed = origin.form == PS_LISTED_FORM
    if (number is None) != listed:
        reasons.append(
            f"origin_number {number!r} is not NULL exactly on a listed row "
            f"(origin {origin.origin_id!r} is {origin.form!r})"
        )
    own_link = PROP_PREFIX + origin.link if origin.link is not None else None
    for column, value in link_values.items():
        if (value is not None) != (column == own_link):
            reasons.append(
                f"{column} {value!r} is not non-NULL exactly on the rows of the "
                f"origin entry that declares it"
            )
    return reasons


def _check_c19_type(
    emit: "Emit",
    table_spec: "TableSpec",
    type_entry: "TypeEntry",
    catalog_tables: set[str],
    messages: list[str],
    skips: list[str],
) -> None:
    """C19 over one type's records table.

    origin is a key of the type's origins; each link column non-NULL exactly on
    its declaring entry's rows; origin_number NULL exactly on listed rows;
    (origin, origin_number[, link]) unique per entry and fork_path among rows
    with an origin_number. A link column the table does not declare is C12's
    failure and is not read.

    Args:
        emit: An open emit.
        table_spec: The type's records table.
        type_entry: The type.
        catalog_tables: Pre-fetched set of table names in the catalog.
        messages: Accumulator for failure messages.
        skips: Accumulator for skip messages.
    """
    declared = {c.name for c in table_spec.columns}
    origins = sorted(type_entry.origins.values(), key=lambda o: o.position)
    links = tuple(
        dict.fromkeys(
            PROP_PREFIX + origin.link
            for origin in origins
            if origin.link is not None and PROP_PREFIX + origin.link in declared
        )
    )
    read = ("fork_path", "record_id", "origin", "origin_number") + links
    if not _columns_declared(table_spec, read, "C19", messages) or not _catalog_ready(
        emit, catalog_tables, table_spec.name, read, "C19", skips
    ):
        return
    tq = _quote_identifier(table_spec.name)
    unknown = emit.query(
        f'SELECT "record_id", "origin" FROM {tq} '
        f'WHERE "origin" IS NULL OR NOT list_contains(?::VARCHAR[], "origin") '
        f'ORDER BY "record_id"',
        (list(type_entry.origins),),
    )
    for record_id, origin_value in unknown:
        messages.append(
            _row_message(
                "C19",
                table_spec.name,
                "origin",
                record_id,
                f"origin {origin_value!r} is not a key of type "
                f"{type_entry.name!r}'s origins",
            )
        )
    link_select = "".join(f", {_quote_identifier(link)}" for link in links)
    for origin in origins:
        rows = emit.query(
            f'SELECT "record_id", "origin_number"{link_select} FROM {tq} '
            f'WHERE "origin" = ? ORDER BY "record_id"',
            (origin.origin_id,),
        )
        for record_id, number, *values in rows:
            reasons = _c19_entry_reasons(origin, number, dict(zip(links, values)))
            if reasons:
                messages.append(
                    _row_message(
                        "C19", table_spec.name, None, record_id, "; ".join(reasons)
                    )
                )
        key = ("fork_path", "origin_number") + (
            (PROP_PREFIX + origin.link,)
            if origin.link is not None and PROP_PREFIX + origin.link in links
            else ()
        )
        key_sql = ", ".join(_quote_identifier(column) for column in key)
        duplicates = emit.query(
            f"SELECT {key_sql}, count(*) FROM {tq} "
            f'WHERE "origin" = ? AND "origin_number" IS NOT NULL '
            f"GROUP BY {key_sql} HAVING count(*) > 1 ORDER BY {key_sql}",
            (origin.origin_id,),
        )
        for *values, count in duplicates:
            messages.append(
                f"C19: table {table_spec.name!r}: {count} rows of origin "
                f"{origin.origin_id!r} share {dict(zip(key, values))!r}"
            )


def _check_c19(emit: "Emit") -> CheckResult:
    """C19: Origin and links, exhaustive.

    Per type row: origin is a key of the type's origins; each link column
    non-NULL exactly on its declaring entry's rows; origin_number NULL exactly
    on listed rows; (origin, origin_number[, link]) unique per entry on the
    branch. Every engine-owned row (its record_kind an engine kind) carries
    origin == "engine"; its origin_number is not constrained. A column it
    reads that the table's entry does not declare fails C19 on a table with
    rows.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C19.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    sidecar = emit.sidecar
    types = sidecar.types()
    engine_kinds = sidecar.engine_kinds()

    for kind, table_spec in records_by_kind(sidecar.tables()).items():
        if kind in types:
            _check_c19_type(
                emit, table_spec, types[kind], catalog_tables, messages, skips
            )
        elif (
            kind in engine_kinds
            and _columns_declared(table_spec, ("record_id", "origin"), "C19", messages)
            and _catalog_ready(
                emit,
                catalog_tables,
                table_spec.name,
                ("record_id", "origin"),
                "C19",
                skips,
            )
        ):
            rows = emit.query(
                f'SELECT "record_id", "origin" '
                f"FROM {_quote_identifier(table_spec.name)} "
                f'WHERE "origin" IS DISTINCT FROM ? ORDER BY "record_id"',
                (PS_ENGINE_ORIGIN,),
            )
            for record_id, origin_value in rows:
                messages.append(
                    _row_message(
                        "C19",
                        table_spec.name,
                        "origin",
                        record_id,
                        f"an engine row's origin is {origin_value!r}, not "
                        f"{PS_ENGINE_ORIGIN!r}",
                    )
                )

    return CheckResult(
        check="C19",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _order_break_reasons(
    emit: "Emit",
    table_name: str,
    group: tuple[str, ...],
    ordinal_column: str,
    instant_column: str,
    repeated_sql: str,
) -> "Iterator[tuple[object, str]]":
    """The rows of a table that break its order (C20, C23): within each
    `group`, `ordinal_column` runs 0..n-1 with no gap or repeat and
    `instant_column` does not decrease as it rises; and the rows
    `repeated_sql` holds of. One statement.

    Args:
        emit: An open emit.
        table_name: The table to read.
        group: The columns one sequence shares.
        ordinal_column: The ordinal; one that does not cast to BIGINT is out
            of place.
        instant_column: The instant the ordinal follows.
        repeated_sql: A boolean SQL expression over the table's rows: the row
            shares its record_id with another.

    Yields:
        `(record_id, reason)` per failing row and clause.
    """
    keys = ", ".join(_quote_identifier(column) for column in group)
    ordinal_cell = f"TRY_CAST({_quote_identifier(ordinal_column)} AS BIGINT)"
    instant_cell = _quote_identifier(instant_column)
    rows = emit.query(
        f"SELECT record_id, fork_path, ordinal, position, instant, previous, "
        f"  repeated, ordinal IS DISTINCT FROM position AS misplaced, "
        f"  instant < previous AS decreasing FROM ("
        f'  SELECT "fork_path" AS fork_path, "record_id" AS record_id, '
        f"    {ordinal_cell} AS ordinal, ROW_NUMBER() OVER w - 1 AS position, "
        f"    {instant_cell} AS instant, LAG({instant_cell}) OVER w AS previous, "
        f"    {repeated_sql} AS repeated "
        f"  FROM {_quote_identifier(table_name)} "
        f"  WINDOW w AS (PARTITION BY {keys} ORDER BY {ordinal_cell}, {instant_cell})"
        f") WHERE misplaced OR decreasing OR repeated "
        f"ORDER BY fork_path, record_id, position",
        (),
    )
    for record_id, fork_path, ordinal, position, instant, previous, *flags in rows:
        repeated, misplaced, decreasing = flags
        if repeated:
            yield record_id, f"more than one row carries it on fork_path {fork_path!r}"
        if misplaced:
            yield (
                record_id,
                f"{ordinal_column} {ordinal!r} at position {position} on "
                f"fork_path {fork_path!r}: {ordinal_column} runs 0..n-1 with no "
                f"gap or repeat",
            )
        elif decreasing:
            yield (
                record_id,
                f"{instant_column} {instant!r} at {ordinal_column} {ordinal!r} on "
                f"fork_path {fork_path!r} decreases from {previous!r}",
            )


def _check_c20(emit: "Emit") -> CheckResult:
    """C20: Join order, exhaustive.

    Per membership table, fork_path and owning record_id: join_index is
    0..n-1 with no gap or repeat, and joined_sim_time does not decrease as
    join_index rises. A column it reads that the table's entry does not
    declare fails C20 on a table with rows.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C20.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)

    read = ("fork_path", "record_id", "joined_sim_time", "join_index")
    for table_spec in emit.sidecar.tables():
        if (
            table_spec.category != "membership"
            or not _columns_declared(table_spec, read, "C20", messages)
            or not _catalog_ready(
                emit, catalog_tables, table_spec.name, read, "C20", skips
            )
        ):
            continue
        messages.extend(
            _row_message("C20", table_spec.name, None, record_id, reason)
            for record_id, reason in _order_break_reasons(
                emit,
                table_spec.name,
                ("fork_path", "record_id"),
                "join_index",
                "joined_sim_time",
                "FALSE",
            )
        )

    return CheckResult(
        check="C20",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def reached_instants(table_spec: "TableSpec") -> tuple[str, ...]:
    """The columns of a table that record an instant already reached (C21).

    Args:
        table_spec: A table entry.

    Returns:
        `sim_time` for `history`; a records or membership table's fixed
        instants, then its `lifecycle_entered` columns, whatever their name.
    """
    if table_spec.name == _PS_HISTORY_TABLE:
        return _PS_HISTORY_INSTANTS
    return _PS_REACHED_INSTANTS.get(table_spec.category, ()) + tuple(
        column.name
        for column in table_spec.columns
        if column.engine_written == "lifecycle_entered"
    )


def past_slice_sql(instant_expr: str, slice_expr: str) -> str:
    """Whether an instant is after the slice (C21); NULL for a NULL instant
    and for one that does not cast to BIGINT, whose type other checks hold.

    Args:
        instant_expr: The SQL expression of the instant.
        slice_expr: The SQL expression of the branch's slice_at.

    Returns:
        The boolean expression.
    """
    return f"TRY_CAST({instant_expr} AS BIGINT) > {slice_expr}"


def _check_c21(emit: "Emit") -> CheckResult:
    """C21: Slice bound, exhaustive.

    No column that records an instant already reached is after its branch's
    `slice_at`: `history.sim_time`; a records table's `created_sim_time`,
    `last_mutation_sim_time`, `deactivated_at` and `lifecycle_entered`
    columns; a membership table's `joined_sim_time` and `left_sim_time`. NULL
    passes.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C21.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    branches = emit.sidecar.branches()
    slices = ", ".join("(?, ?)" for _ in branches)

    for table_spec in emit.sidecar.tables():
        instants = reached_instants(table_spec)
        read = ("fork_path", "record_id", *instants)
        if (
            not branches
            or not instants
            or not _columns_declared(table_spec, read, "C21", messages)
            or not _catalog_ready(
                emit, catalog_tables, table_spec.name, read, "C21", skips
            )
        ):
            continue
        cells = [f"t.{_quote_identifier(column)}" for column in instants]
        flags = [f"({past_slice_sql(cell, 's.slice_at')})" for cell in cells]
        rows = emit.query(
            f'SELECT t."record_id", t."fork_path", s.slice_at, '
            f"{', '.join(cells + flags)} "
            f"FROM {_quote_identifier(table_spec.name)} AS t "
            f"JOIN (VALUES {slices}) AS s(fork_path, slice_at) "
            f'ON s.fork_path = t."fork_path" '
            f"WHERE {' OR '.join(flags)} "
            f'ORDER BY t."fork_path", t."record_id", {", ".join(cells)}',
            tuple(v for b in branches for v in (b.fork_path, b.slice_at)),
        )
        for record_id, fork_path, slice_at, *values in rows:
            past = values[len(instants) :]
            messages.extend(
                _row_message(
                    "C21",
                    table_spec.name,
                    column,
                    record_id,
                    f"{value!r} is after slice_at {slice_at} of fork_path "
                    f"{fork_path!r}",
                )
                for column, value, is_past in zip(instants, values, past)
                if is_past
            )

    return CheckResult(
        check="C21",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def emptied_properties(tables: "Sequence[TableSpec]") -> list[list[str]]:
    """The properties a later `history` row may hold NULL for (C22).

    Args:
        tables: The table entries.

    Returns:
        `[kind, property]` per records `prop__` column carrying
        `may_be_emptied`.
    """
    return [
        [table_spec.record_kind, column.name[len(PROP_PREFIX) :]]
        for table_spec in tables
        if table_spec.category == "records" and table_spec.record_kind is not None
        for column in table_spec.columns
        if column.may_be_emptied is True and column.name.startswith(PROP_PREFIX)
    ]


def series_breaks_sql(history: str) -> str:
    """The rows that break their `history` series (C22), each with the three
    clauses as flags: `tied` (it shares its `sim_time` with the row before
    it), `repeated` (it holds that row's value), `emptied` (it is NULL, is not
    the first and its property is not marked).

    Args:
        history: The SQL relation holding whole series: `fork_path`, `kind`,
            `record_id`, `property`, `sim_time`, `value`, and any column the
            caller carries through.

    Returns:
        A SELECT of every column of `history` and the three flags. Its one
        bind parameter is `emptied_properties`' result.
    """
    return (
        "SELECT * FROM ("
        "  SELECT * EXCLUDE (position, previous_time, previous_value), "
        '    position > 1 AND "sim_time" = previous_time AS tied, '
        '    position > 1 AND "value" IS NOT DISTINCT FROM previous_value AS repeated, '
        '    position > 1 AND "value" IS NULL '
        '      AND NOT list_contains(?::VARCHAR[][], ["kind", "property"]) AS emptied '
        "  FROM (SELECT *, ROW_NUMBER() OVER w AS position, "
        '      LAG("sim_time") OVER w AS previous_time, '
        '      LAG("value") OVER w AS previous_value '
        f"    FROM {history} WINDOW w AS ("
        '      PARTITION BY "fork_path", "kind", "record_id", "property" '
        '      ORDER BY "sim_time", "value"))'
        ") WHERE tied OR repeated OR emptied"
    )


# About the most `history` rows one C22 window holds. DuckDB holds a window's
# whole input in memory, so C22 cuts the series into passes by `record_id`.
_C22_ROWS_PER_PASS: int = 150_000


def _series_breaks(
    emit: "Emit", table_name: str, columns: str, properties: list[list[str]]
) -> list[tuple[object, ...]]:
    """The rows of `table` that break their series (C22), ordered by series,
    `sim_time` and `value` (the window's order), then flags.

    The window runs once per pass, over the series whose `record_id` falls in
    one hash bucket, and keeps each break's rowid and flags; one statement
    then reads the breaks' rows back in order.

    Args:
        emit: An open emit.
        table_name: The `history` table name.
        columns: The quoted, comma-separated columns `series_breaks_sql` reads.
        properties: `emptied_properties`' result.

    Returns:
        Each break's `columns`, then its three flags.
    """
    table = _quote_identifier(table_name)
    rows = _catalog_row_count(emit, table_name)
    passes = max(1, math.ceil(rows / _C22_ROWS_PER_PASS))
    breaks: list[tuple[object, ...]] = []
    for bucket in range(passes):
        series = (
            f'(SELECT rowid AS "history_rowid", {columns} FROM {table} '
            f'WHERE hash("record_id") % {passes} = {bucket})'
        )
        breaks.extend(
            emit.query(
                'SELECT "history_rowid", tied, repeated, emptied '
                f"FROM ({series_breaks_sql(series)})",
                (properties,),
            )
        )
    if not breaks:
        return []
    return emit.query(
        f"SELECT {columns}, b.tied, b.repeated, b.emptied FROM {table} "
        'JOIN (SELECT unnest(?::BIGINT[]) AS "history_rowid", '
        "unnest(?::BOOLEAN[]) AS tied, unnest(?::BOOLEAN[]) AS repeated, "
        "unnest(?::BOOLEAN[]) AS emptied) AS b "
        f'ON {table}.rowid = b."history_rowid" '
        'ORDER BY "fork_path", "kind", "record_id", "property", "sim_time", '
        '"value", b.tied, b.repeated, b.emptied',
        tuple(list(column) for column in zip(*breaks)),
    )


def _check_c22(emit: "Emit") -> CheckResult:
    """C22: History series, exhaustive.

    Within each history series, no two rows share a `sim_time`, each value
    differs from the one before it, and no row but the first is NULL unless
    the property's records column carries `may_be_emptied`.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C22.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    tables = emit.sidecar.tables()
    read = tuple(name for name, _ in _PS_HISTORY_BASE_COLUMNS)

    for table_spec in tables:
        if (
            table_spec.name != _PS_HISTORY_TABLE
            or not _columns_declared(table_spec, read, "C22", messages)
            or not _catalog_ready(
                emit, catalog_tables, table_spec.name, read, "C22", skips
            )
        ):
            continue
        rows = _series_breaks(
            emit,
            table_spec.name,
            ", ".join(_quote_identifier(column) for column in read),
            emptied_properties(tables),
        )
        for fork_path, kind, record_id, name, sim_time, value, *flags in rows:
            clauses = (
                "another row of the series is at that sim_time",
                f"it repeats the value {value!r} of the row before it",
                f"it is NULL after the first row and records__{kind}."
                f"{PROP_PREFIX}{name} carries no may_be_emptied",
            )
            reasons = [clause for clause, broken in zip(clauses, flags) if broken]
            messages.append(
                _row_message(
                    "C22",
                    table_spec.name,
                    None,
                    record_id,
                    f"{kind}.{name} at sim_time {sim_time!r} on fork_path "
                    f"{fork_path!r}: {'; '.join(reasons)}",
                )
            )

    return CheckResult(
        check="C22",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _check_c23(emit: "Emit") -> CheckResult:
    """C23: Record order, exhaustive.

    Per records table and fork_path, no two rows share a `record_id`,
    `record_index` runs 0..n-1, and `created_sim_time` does not decrease as it
    rises.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C23.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    read = ("fork_path", "record_id", "record_index", "created_sim_time")

    for table_spec in emit.sidecar.tables():
        if (
            table_spec.category != "records"
            or not _columns_declared(table_spec, read, "C23", messages)
            or not _catalog_ready(
                emit, catalog_tables, table_spec.name, read, "C23", skips
            )
        ):
            continue
        messages.extend(
            _row_message("C23", table_spec.name, None, record_id, reason)
            for record_id, reason in _order_break_reasons(
                emit,
                table_spec.name,
                ("fork_path",),
                "record_index",
                "created_sim_time",
                'count(*) OVER (PARTITION BY "fork_path", "record_id") > 1',
            )
        )

    return CheckResult(
        check="C23",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def _structural_never_null(table_spec: "TableSpec") -> tuple[str, ...]:
    """The structural columns of a table the contract lists as never NULL
    (C24); none for a table of no listed category."""
    if table_spec.name == _PS_HISTORY_TABLE:
        return _PS_HISTORY_NEVER_NULL
    return _PS_NEVER_NULL.get(table_spec.category, ())


def never_null_columns(table_spec: "TableSpec") -> tuple[str, ...]:
    """The columns of a table no cell of which may be NULL (C24).

    Args:
        table_spec: A table entry.

    Returns:
        The table's structural never-NULL columns the contract lists, then,
        on a records table, each further column that carries `required` or
        that § Engine-written columns marks never NULL.
    """
    structural = _structural_never_null(table_spec)
    if table_spec.category != "records":
        return structural
    return structural + tuple(
        column.name
        for column in table_spec.columns
        if column.name not in structural and column_never_null(column)
    )


def column_never_null(column: ColumnSpec) -> bool:
    """Whether a records column's entry says no value of it is NULL (C24): it
    carries `required`, or § Engine-written columns marks it never NULL.

    Args:
        column: A column entry of a records table.

    Returns:
        True iff no value of the column, nor of its history, may be NULL.
    """
    contract = engine_column_contract(column)
    return column.required is True or (contract is not None and contract[1])


def _is_bounded(column: ColumnSpec) -> bool:
    """Whether a column's entry carries `min` or `max`."""
    return column.min is not None or column.max is not None


def bound_misplaced(column: ColumnSpec) -> bool:
    """Whether a column carries `min` or `max` on a type that is neither
    BIGINT nor DOUBLE, which fails C24 whatever its values.

    Args:
        column: A column entry.

    Returns:
        True iff the column's bound cannot stand.
    """
    return _is_bounded(column) and normalize_type(column.type) not in _PS_BOUNDED_TYPES


def _double_literal(value: float) -> str:
    """A DOUBLE as an exact SQL literal."""
    return f"CAST({sql_literal(repr(value))} AS DOUBLE)"


def _bound_literal(bound: float, duckdb_type: str, lower: bool) -> str:
    """A bound as a SQL literal that a value of `duckdb_type` compares with
    exactly as with the bound itself: for BIGINT the least integer at or
    above a lower bound, the greatest at or below an upper one, held to one
    past the BIGINT range so a bound beyond it keeps every BIGINT on its far
    side; for DOUBLE the nearest double on the same side of an integer no
    double holds.

    Args:
        bound: The entry's `min` (lower) or `max`.
        duckdb_type: BIGINT or DOUBLE.
        lower: Whether `bound` is a `min`.

    Returns:
        The SQL literal.
    """
    if isinstance(bound, float) and not math.isfinite(bound):
        return _double_literal(bound)
    if duckdb_type == "BIGINT":
        whole = math.ceil(bound) if lower else math.floor(bound)
        return str(min(max(whole, -_PS_BIGINT_SPAN - 1), _PS_BIGINT_SPAN))
    if isinstance(bound, float):
        return _double_literal(bound)
    try:
        nearest = float(bound)
    except OverflowError:
        nearest = math.inf if bound > 0 else -math.inf
    if lower and nearest < bound:
        nearest = math.nextafter(nearest, math.inf)
    elif not lower and nearest > bound:
        nearest = math.nextafter(nearest, -math.inf)
    return _double_literal(nearest)


def value_breaks_sql(
    value_expr: str, column: ColumnSpec, *, never_null: bool, encoded: bool
) -> str | None:
    """C24's clauses on one value of a column: it is NULL where none may be,
    or, under a `min` or `max` on a BIGINT or DOUBLE column, it does not
    decode as the type, is NaN, or lies outside the bounds.

    Args:
        value_expr: The SQL expression of the value.
        column: The column entry the value belongs to.
        never_null: Whether the value may not be NULL.
        encoded: Whether the value is `history.value` text, decoded by the
            codec's form: a BIGINT is an optional minus and digits.

    Returns:
        A boolean SQL expression, TRUE when the value fails; None when no
        clause applies.
    """
    terms = [f"{value_expr} IS NULL"] if never_null else []
    duckdb_type = normalize_type(column.type)
    if _is_bounded(column) and duckdb_type in _PS_BOUNDED_TYPES:
        decoded = f"TRY_CAST({value_expr} AS {duckdb_type})"
        if encoded and duckdb_type == "BIGINT":
            decoded = (
                f"CASE WHEN regexp_full_match({value_expr}, '-?[0-9]+') "
                f"THEN {decoded} END"
            )
        failing = [f"{decoded} IS NULL"]
        if duckdb_type == "DOUBLE":
            failing.append(f"isnan({decoded})")
        for bound, operator, lower in (
            (column.min, "<", True),
            (column.max, ">", False),
        ):
            if bound is not None:
                failing.append(
                    f"{decoded} {operator} {_bound_literal(bound, duckdb_type, lower)}"
                )
        terms.append(f"({value_expr} IS NOT NULL AND ({' OR '.join(failing)}))")
    return f"({' OR '.join(terms)})" if terms else None


HistoryRule = tuple[str, str, ColumnSpec]
"""`(kind, property, column)`: a records column whose history C24 holds."""


def history_value_rules(tables: "Sequence[TableSpec]") -> list[HistoryRule]:
    """The history-tracked records columns whose `history` values C24 holds:
    one that is never NULL, or bounded on BIGINT or DOUBLE.

    Args:
        tables: The table entries.

    Returns:
        `(kind, property, column)` per such `prop__` column.
    """
    return [
        (table_spec.record_kind, column.name[len(PROP_PREFIX) :], column)
        for table_spec in tables
        if table_spec.category == "records" and table_spec.record_kind is not None
        for column in table_spec.columns
        if column.history_tracked is True
        and column.name.startswith(PROP_PREFIX)
        and (
            column_never_null(column)
            or (_is_bounded(column) and not bound_misplaced(column))
        )
    ]


def history_rule_sql(
    kind_expr: str,
    property_expr: str,
    value_expr: str,
    rule: HistoryRule,
) -> str:
    """C24 on one `history` row of a rule's property (`history_value_rules`).

    Args:
        kind_expr: The SQL expression of the row's kind.
        property_expr: The SQL expression of the row's property.
        value_expr: The SQL expression of the row's value.
        rule: The rule.

    Returns:
        A boolean SQL expression, TRUE when the row is of the rule's property
        and its value fails.
    """
    kind, name, column = rule
    breaks = value_breaks_sql(
        value_expr, column, never_null=column_never_null(column), encoded=True
    )
    return (
        f"({kind_expr} = {sql_literal(kind)} AND {property_expr} = "
        f"{sql_literal(name)} AND {breaks})"
    )


def _c24_reason(column: ColumnSpec, value: object) -> str:
    """Why one value fails C24."""
    if value is None:
        return "NULL in a column no value of which may be NULL"
    bounds = " and ".join(
        f"{name} {bound!r}"
        for name, bound in (("min", column.min), ("max", column.max))
        if bound is not None
    )
    return (
        f"{value!r} is no {normalize_type(column.type)} within {bounds} (NaN is "
        f"within no bound)"
    )


def _c24_failures(
    emit: "Emit",
    table_name: str,
    clauses: dict[str, str],
    context: tuple[str, ...],
) -> list[tuple[object, tuple[object, ...], str, object]]:
    """The cells of one table that fail C24, in one statement.

    Args:
        emit: An open emit.
        table_name: The table.
        clauses: Column -> its failing expression (`value_breaks_sql`).
        context: Further columns each failing row is named by.

    Returns:
        `(record_id, context values, column, value)` per failing cell, in
        order.
    """
    columns = list(clauses)
    selected = [
        '"record_id" AS r',
        *(f"{_quote_identifier(name)} AS c{i}" for i, name in enumerate(context)),
        *(f"{_quote_identifier(name)} AS v{i}" for i, name in enumerate(columns)),
        *(
            f"COALESCE({clauses[name]}, FALSE) AS f{i}"
            for i, name in enumerate(columns)
        ),
    ]
    rows = emit.query(
        f"SELECT * FROM (SELECT {', '.join(selected)} "
        f"FROM {_quote_identifier(table_name)}) "
        f"WHERE {' OR '.join(f'f{i}' for i in range(len(columns)))} ORDER BY ALL",
        (),
    )
    width, named = len(columns), len(context) + 1
    return [
        (row[0], tuple(row[1:named]), column, value)
        for row in rows
        for column, value, fails in zip(
            columns, row[named : named + width], row[named + width :]
        )
        if fails
    ]


def _check_c24(emit: "Emit") -> CheckResult:
    """C24: Column values, exhaustive.

    No NULL in a structural column the contract lists, in a `required` or
    never-NULL engine-written column, or in the history of such a column.
    Every value of a column with `min` or `max`, and every history value of
    it, decodes as its type and is within them. NaN is within none. A bound on
    a column that is neither BIGINT nor DOUBLE fails.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C24.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    tables = emit.sidecar.tables()
    rules = {(kind, name): column for kind, name, column in history_value_rules(tables)}

    for table_spec in tables:
        messages.extend(
            f"C24: table {table_spec.name!r} column {column.name!r} carries min or "
            f"max on type {column.type!r}; a bound stands only on BIGINT or DOUBLE"
            for column in table_spec.columns
            if bound_misplaced(column)
        )
        never_null = never_null_columns(table_spec)
        history_rules = table_spec.name == _PS_HISTORY_TABLE and bool(rules)
        read = _structural_never_null(table_spec)
        if history_rules:
            read = (*read, _PS_HISTORY_VALUE)
        if not _columns_declared(table_spec, read, "C24", messages):
            continue
        clauses = {
            column.name: sql
            for column in table_spec.columns
            if (
                sql := value_breaks_sql(
                    _quote_identifier(column.name),
                    column,
                    never_null=column.name in never_null,
                    encoded=False,
                )
            )
            is not None
        }
        context: tuple[str, ...] = ()
        if history_rules:
            context = _PS_HISTORY_CONTEXT
            clauses[_PS_HISTORY_VALUE] = " OR ".join(
                history_rule_sql('"kind"', '"property"', '"value"', (*key, column))
                for key, column in rules.items()
            )
        if not clauses or not _catalog_ready(
            emit,
            catalog_tables,
            table_spec.name,
            (*context, *clauses, "record_id"),
            "C24",
            skips,
        ):
            continue
        by_name = {column.name: column for column in table_spec.columns}
        for record_id, named, column_name, value in _c24_failures(
            emit, table_spec.name, clauses, context
        ):
            if context and column_name == _PS_HISTORY_VALUE:
                kind, name, sim_time = named
                column = rules[(str(kind), str(name))]
                reason = (
                    f"{kind}.{name} at sim_time {sim_time!r}: "
                    f"{_c24_reason(column, value)}"
                )
            else:
                reason = _c24_reason(by_name[column_name], value)
            messages.append(
                _row_message("C24", table_spec.name, column_name, record_id, reason)
            )

    return CheckResult(
        check="C24",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


def presentation_key_entries(raw: "Mapping[str, object]") -> dict[str, object]:
    """The sidecar's `presentation_keys` kinds, each with its `unique_within`
    as written (C25); none when the block is absent. A malformed block or
    entry is C1's: its kinds count, an unreadable `unique_within` is None.

    Args:
        raw: The raw sidecar.

    Returns:
        Kind -> its entry's `unique_within`, verbatim.
    """
    block = raw.get("presentation_keys")
    if not isinstance(block, dict):
        return {}
    entries: dict[str, object] = {}
    for kind, entry in block.items():
        key = entry.get("key") if isinstance(entry, dict) else None
        entries[str(kind)] = key.get("unique_within") if isinstance(key, dict) else None
    return entries


def presentation_key_scope(unique_within: object) -> tuple[str, ...]:
    """The columns within which no two `presentation_id`s may repeat (C25).

    Args:
        unique_within: A `presentation_keys` entry's `unique_within`.

    Returns:
        `presentation_id` alone for "emit", with `fork_path` for "branch";
        empty for any other value, which C1 holds.
    """
    return _PS_PRESENTATION_SCOPES.get(str(unique_within), ())


def presentation_breaks_sql(relation: str, scope: "Sequence[str]") -> str:
    """The rows of a records table that break C25: a NULL `presentation_id`
    (`missing`), or one another row of `scope` shares (`repeated`).

    Args:
        relation: The SQL relation of the table's rows.
        scope: `presentation_key_scope`'s columns; empty for none.

    Returns:
        A SELECT of `fork_path`, `record_id`, `presentation_id` and the two
        flags.
    """
    repeated = (
        f'"presentation_id" IS NOT NULL AND count(*) OVER (PARTITION BY '
        f"{', '.join(_quote_identifier(column) for column in scope)}) > 1"
        if scope
        else "FALSE"
    )
    return (
        'SELECT * FROM (SELECT "fork_path", "record_id", "presentation_id", '
        f'"presentation_id" IS NULL AS missing, {repeated} AS repeated '
        f"FROM {relation}) WHERE missing OR repeated"
    )


def _check_c25(emit: "Emit") -> CheckResult:
    """C25: Presentation keys, exhaustive.

    The `presentation_keys` kinds are exactly those whose records table has a
    `presentation_id`; none is NULL; none repeats within `unique_within`.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C25.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    entries = presentation_key_entries(emit.sidecar.raw)
    minting = {
        kind: table_spec
        for kind, table_spec in records_by_kind(emit.sidecar.tables()).items()
        if any(column.name == _PS_PRESENTATION_ID for column in table_spec.columns)
    }
    messages.extend(
        f"C25: presentation_keys names kind {kind!r}, whose records table has no "
        f"presentation_id column"
        for kind in sorted(entries.keys() - minting.keys())
    )
    messages.extend(
        f"C25: table {minting[kind].name!r} has a presentation_id column and "
        f"presentation_keys no entry for kind {kind!r}"
        for kind in sorted(minting.keys() - entries.keys())
    )
    for kind in sorted(entries.keys() & minting.keys()):
        table_spec = minting[kind]
        if not _columns_declared(
            table_spec, _PS_PRESENTATION_READ, "C25", messages
        ) or not _catalog_ready(
            emit, catalog_tables, table_spec.name, _PS_PRESENTATION_READ, "C25", skips
        ):
            continue
        unique_within = entries[kind]
        breaks = presentation_breaks_sql(
            _quote_identifier(table_spec.name), presentation_key_scope(unique_within)
        )
        rows = emit.query(f"{breaks} ORDER BY ALL", ())
        for fork_path, record_id, presentation_id, missing, _repeated in rows:
            reason = (
                "presentation_id is NULL"
                if missing
                else f"presentation_id {presentation_id!r} repeats within "
                f"{unique_within!r} on fork_path {fork_path!r}"
            )
            messages.append(
                _row_message(
                    "C25", table_spec.name, _PS_PRESENTATION_ID, record_id, reason
                )
            )

    return CheckResult(
        check="C25",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


@dataclass(frozen=True)
class HoldTable:
    """How C26 reads one table of holds or waits.

    Attributes:
        kind: The column naming the kind of the record held or waiting.
        subject: The column naming its record_id.
        claim: The column naming the transition `<L>:<S>:<T>` whose seize
            took the hold or queued the wait, or the waiter's `book_rule`.
        joined: The column of the instant the hold or wait began.
        left: The column of the instant it ended; None on `engine__waiter`,
            whose wait ends at its first status that is not `waiting`, which
            no run holds, and which outlives only a deactivation at or after
            its request.
        waits: Whether the wait ends when its record leaves the claimed state.
    """

    kind: str
    subject: str
    claim: str
    joined: str
    left: str | None
    waits: bool

    @property
    def read(self) -> tuple[str, ...]:
        """The table's columns C26 reads."""
        instants = (self.joined,) if self.left is None else (self.joined, self.left)
        return (
            "fork_path",
            "record_id",
            self.kind,
            self.subject,
            self.claim,
            *instants,
        )


_HOLDERS_READ = HoldTable(
    _PS_SUBJECT_KIND, _PS_SUBJECT_ID, "elem__claim", _PS_JOINED, _PS_LEFT, False
)
_WAITERS_READ = HoldTable(
    _PS_SUBJECT_KIND,
    _PS_SUBJECT_ID,
    "elem__on_acquired_rule",
    _PS_JOINED,
    _PS_LEFT,
    True,
)
_ENGINE_WAITER_READ = HoldTable(
    PS_ENGINE_SUBJECT_KIND_COLUMN,
    PS_ENGINE_SUBJECT_COLUMN,
    _PS_BOOK_RULE,
    _PS_REQUESTED_AT,
    None,
    True,
)


def hold_table(table_spec: "TableSpec") -> HoldTable | None:
    """How C26 reads a table: a `capacity__holders` collection, the queue's
    `waiters`, or the `engine__waiter` records table.

    Args:
        table_spec: A table entry.

    Returns:
        Its reading; None for a table C26 does not read.
    """
    if table_spec.category == "membership":
        if table_spec.property == _PS_HOLDERS_PROPERTY:
            return _HOLDERS_READ
        if (table_spec.record_kind, table_spec.property) == _PS_WAITERS:
            return _WAITERS_READ
    if table_spec.category == "records" and table_spec.record_kind == _PS_ENGINE_WAITER:
        return _ENGINE_WAITER_READ
    return None


def hold_rows_sql(
    relation: str, hold: HoldTable, record_kind: str, history: str
) -> str:
    """A table's rows as C26 reads them: each row's own columns, then
    `hold_kind`, `hold_subject`, `hold_claim`, `hold_joined`, `hold_left`
    (NULL while it goes on), `hold_request` (an `engine__waiter` row) and
    `hold_waits`.

    Args:
        relation: The SQL relation of the table's rows.
        hold: `hold_table`'s reading of it.
        record_kind: The table's record_kind, whose `history` rows hold an
            `engine__waiter` row's status.
        history: The SQL relation of `history`.

    Returns:
        A parenthesised SELECT, with no bind parameter.
    """
    if hold.left is None:
        left = (
            "(SELECT min(TRY_CAST(s.sim_time AS BIGINT)) "
            f"FROM {history} AS s WHERE s.fork_path = t.fork_path "
            f"AND s.kind = {sql_literal(record_kind)} AND s.record_id = t.record_id "
            f"AND s.property = {sql_literal(PS_WAITER_STATUS)} "
            f"AND s.value IS DISTINCT FROM {sql_literal(_PS_WAITING)})"
        )
    else:
        left = f"TRY_CAST(t.{_quote_identifier(hold.left)} AS BIGINT)"
    return (
        f"(SELECT t.*, CAST(t.{_quote_identifier(hold.kind)} AS VARCHAR) AS hold_kind, "
        f"CAST(t.{_quote_identifier(hold.subject)} AS VARCHAR) AS hold_subject, "
        f"CAST(t.{_quote_identifier(hold.claim)} AS VARCHAR) AS hold_claim, "
        f"TRY_CAST(t.{_quote_identifier(hold.joined)} AS BIGINT) AS hold_joined, "
        f"{left} AS hold_left, {hold.left is None} AS hold_request, "
        f"{hold.waits} AS hold_waits FROM {relation} AS t)"
    )


def holder_records_sql(tables: "Sequence[tuple[str, str]]") -> str:
    """The records rows a hold or a wait may name, with their kind (C26).

    Args:
        tables: Each kind with the SQL relation of its records rows; non-empty.

    Returns:
        A parenthesised UNION of `fork_path`, `kind`, `record_id` and
        `deactivated_at` as BIGINT.
    """
    selects = " UNION ALL ".join(
        f"SELECT fork_path, {sql_literal(kind)} AS kind, record_id, "
        f"TRY_CAST(deactivated_at AS BIGINT) AS deactivated_at FROM {relation}"
        for kind, relation in tables
    )
    return f"({selects})"


def hold_lifecycles(
    types: "Mapping[str, TypeEntry]",
    lifecycles: "Mapping[str, LifecycleEntry]",
    kinds: "Iterable[str]",
) -> list[dict[str, object]]:
    """Each lifecycle the types among `kinds` run, with its terminal states:
    the bind parameter of `hold_breaks_sql`.

    Args:
        types: The sidecar's types.
        lifecycles: The sidecar's lifecycles.
        kinds: The kinds the holds and waits name.

    Returns:
        One `{kind, lifecycle, terminal}` per lifecycle the registry holds.
    """
    return [
        {
            "kind": kind,
            "lifecycle": name,
            "terminal": [s.name for s in lifecycles[name].states if s.terminal],
        }
        for kind in kinds
        if kind in types
        for name in types[kind].lifecycles
        if name in lifecycles
    ]


def _run_number_sql(value: str) -> str:
    """A run series value as an integer; NULL for one that is not (the cast
    alone would round a decimal)."""
    return (
        f"CASE WHEN regexp_full_match({value}, '\\s*[+-]?[0-9]+\\s*') "
        f"THEN {run_sql(value)} END"
    )


def _outlives_sql(end: str) -> str:
    """Whether the hold or wait of alias `m` ends after `end` (C26)."""
    return f"({end} IS NOT NULL AND (m.hold_left IS NULL OR m.hold_left > {end}))"


def hold_breaks_sql(rows: str, holders: str, history: str) -> str:
    """The holds and waits that break C26, each with the instant it outlives
    per clause: `record_end` (its record's `deactivated_at`), `run_end` (the
    end of the lifecycle run it began in) and `state_end` (its record leaving
    the claimed state); NULL where it does not.

    The run is the record's latest `run__<L>` row at or before the join (the
    greatest number of a tie), when it is at least 1; it ends at the first
    terminal `state__<L>` row at or after that row, or the first later
    `run__<L>` row of a greater number. The state is left at the first
    `state__<L>` row of another value, or any `run__<L>` row, after the join.
    A hold or wait whose record has no row is not judged: `claimed` keeps
    only the holds `held` found, so all three instants are NULL for the rest.

    C26 runs with filter pushdown off, and DuckDB 1.3 then plans an inner
    join beneath an outer join as a cross product filtered after it; the
    joins to `held` are a SEMI and a LEFT join, which it plans by key.

    Args:
        rows: `hold_rows_sql`'s relation.
        holders: `holder_records_sql`'s relation.
        history: The SQL relation of `history`.

    Returns:
        A SELECT of `rows`' columns and the three instants. Its one bind
        parameter is `hold_lifecycles`' result.
    """
    same = "s.fork_path = c.fork_path AND s.kind = c.kind AND s.record_id = c.record_id"
    number = _run_number_sql("s.value")
    return f"""
        WITH m AS MATERIALIZED (
            SELECT *, ROW_NUMBER() OVER () AS hold_i,
                split_part(hold_claim, ':', 1) AS hold_lifecycle,
                CASE WHEN regexp_matches(hold_claim, '^[^:]*:[^:]*:')
                    THEN split_part(hold_claim, ':', 2) END AS hold_state
            FROM {rows}
        ), held AS MATERIALIZED (
            SELECT m.hold_i, min(h.deactivated_at) FILTER (
                WHERE NOT m.hold_request OR h.deactivated_at >= m.hold_joined
            ) AS ended
            FROM m JOIN {holders} AS h ON h.fork_path = m.fork_path
                AND h.kind = m.hold_kind AND h.record_id = m.hold_subject
            GROUP BY m.hold_i
        ), lifecycles AS (
            SELECT l.kind, l.lifecycle, l.terminal FROM (SELECT unnest(
                ?::STRUCT(kind VARCHAR, lifecycle VARCHAR, terminal VARCHAR[])[]
            ) AS l)
        ), claimed AS MATERIALIZED (
            SELECT m.hold_i, m.fork_path, m.hold_kind AS kind,
                m.hold_subject AS record_id, m.hold_joined AS joined,
                m.hold_state, l.terminal,
                NOT m.hold_request AND l.lifecycle IS NOT NULL AS by_run,
                m.hold_waits AND m.hold_state IS NOT NULL AS by_state,
                '{LIFECYCLE_STATE_PREFIX}' || m.hold_lifecycle AS state_series,
                '{LIFECYCLE_RUN_PREFIX}' || m.hold_lifecycle AS run_series
            FROM m SEMI JOIN held USING (hold_i)
            LEFT JOIN lifecycles AS l
                ON l.kind = m.hold_kind AND l.lifecycle = m.hold_lifecycle
        ), series AS MATERIALIZED (
            SELECT fork_path, kind, record_id, property,
                TRY_CAST(sim_time AS BIGINT) AS sim_time, value
            FROM {history} SEMI JOIN (
                SELECT fork_path, kind, record_id,
                    unnest([state_series, run_series]) AS property
                FROM claimed WHERE by_run OR by_state
            ) USING (fork_path, kind, record_id, property)
        ), runs AS (
            SELECT c.hold_i, max({{'began': s.sim_time,
                'number': COALESCE({number}, 0)}}) AS run
            FROM claimed AS c JOIN series AS s ON {same}
                AND s.property = c.run_series AND s.sim_time <= c.joined
            WHERE c.by_run
            GROUP BY c.hold_i
        ), run_ends AS (
            SELECT c.hold_i, min(s.sim_time) AS ended
            FROM claimed AS c JOIN runs USING (hold_i) JOIN series AS s ON {same}
            WHERE runs.run.number >= 1 AND (
                (s.property = c.state_series AND s.sim_time >= runs.run.began
                    AND list_contains(c.terminal, s.value))
                OR (s.property = c.run_series AND s.sim_time > runs.run.began
                    AND {number} > runs.run.number))
            GROUP BY c.hold_i
        ), state_ends AS (
            SELECT c.hold_i, min(s.sim_time) AS ended
            FROM claimed AS c JOIN series AS s ON {same}
            WHERE c.by_state AND s.sim_time > c.joined AND (
                (s.property = c.state_series
                    AND s.value IS DISTINCT FROM c.hold_state)
                OR s.property = c.run_series)
            GROUP BY c.hold_i
        )
        SELECT m.* EXCLUDE (hold_i, hold_lifecycle, hold_state),
            CASE WHEN {_outlives_sql("held.ended")} THEN held.ended END
                AS record_end,
            CASE WHEN {_outlives_sql("r.ended")} THEN r.ended END AS run_end,
            CASE WHEN {_outlives_sql("st.ended")} THEN st.ended END AS state_end
        FROM m LEFT JOIN held USING (hold_i)
        LEFT JOIN run_ends AS r USING (hold_i)
        LEFT JOIN state_ends AS st USING (hold_i)
        WHERE {_outlives_sql("held.ended")} OR {_outlives_sql("r.ended")}
            OR {_outlives_sql("st.ended")}"""


def _c26_reason(
    subject: object, joined: object, left: object, ends: "Sequence[object]"
) -> str:
    """Why one hold or wait fails C26: what it outlives, and when."""
    clauses = (
        "its record's deactivated_at",
        "the end of the lifecycle run it began in",
        "its record leaving the state its claim names",
    )
    outlived = "; ".join(
        f"{clause} at {end!r}"
        for clause, end in zip(clauses, ends, strict=True)
        if end is not None
    )
    ending = "goes on" if left is None else f"ends at {left!r}"
    return f"the hold or wait of {subject!r} from {joined!r} {ending}, after {outlived}"


def _holder_tables(
    emit: "Emit",
    catalog_tables: set[str],
    kinds: "Iterable[str]",
    messages: list[str],
    skips: list[str],
) -> list[tuple[str, str]]:
    """The records tables a hold or a wait may name a row of, among `kinds`
    (C26), each with its SQL relation."""
    records = records_by_kind(emit.sidecar.tables())
    return [
        (kind, _quote_identifier(records[kind].name))
        for kind in sorted(kinds)
        if kind in records
        and _columns_declared(records[kind], _PS_HOLDER_READ, "C26", messages)
        and _catalog_ready(
            emit, catalog_tables, records[kind].name, _PS_HOLDER_READ, "C26", skips
        )
    ]


def _check_c26(emit: "Emit") -> CheckResult:
    """C26: Holder intervals, exhaustive.

    No holders or waiters interval outlives its record or the lifecycle run
    that took it. No waiters interval outlives its record's stay in the state
    its claim names. No `engine__waiter` row waits past its subject's end or,
    with a `prop__book_rule`, past its subject's stay in that rule's state.

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C26.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)
    tables = emit.sidecar.tables()
    read = [(spec, hold) for spec in tables if (hold := hold_table(spec)) is not None]
    history_read = tuple(name for name, _ in _PS_HISTORY_BASE_COLUMNS)
    history = [spec for spec in tables if spec.name == _PS_HISTORY_TABLE]
    history_ready = bool(
        read
        and history
        and _columns_declared(history[0], history_read, "C26", messages)
        and _catalog_ready(
            emit, catalog_tables, _PS_HISTORY_TABLE, history_read, "C26", skips
        )
    )
    history_relation = _quote_identifier(_PS_HISTORY_TABLE)

    for table_spec, hold in read if history_ready else []:
        if not _columns_declared(
            table_spec, hold.read, "C26", messages
        ) or not _catalog_ready(
            emit, catalog_tables, table_spec.name, hold.read, "C26", skips
        ):
            continue
        relation = _quote_identifier(table_spec.name)
        kinds = {
            str(kind)
            for (kind,) in emit.query(
                f"SELECT DISTINCT {_quote_identifier(hold.kind)} FROM {relation}", ()
            )
            if kind is not None
        }
        holders = _holder_tables(emit, catalog_tables, kinds, messages, skips)
        if not holders:
            continue
        rows = hold_rows_sql(
            relation, hold, str(table_spec.record_kind), history_relation
        )
        breaks = hold_breaks_sql(rows, holder_records_sql(holders), history_relation)
        found = emit.query(
            "SELECT record_id, hold_subject, hold_joined, hold_left, record_end, "
            f"run_end, state_end FROM ({breaks}) ORDER BY ALL",
            (
                hold_lifecycles(
                    emit.sidecar.types(), emit.sidecar.lifecycles(), sorted(kinds)
                ),
            ),
        )
        messages.extend(
            _row_message(
                "C26",
                table_spec.name,
                None,
                record_id,
                _c26_reason(subject, joined, left, ends),
            )
            for record_id, subject, joined, left, *ends in found
        )

    return CheckResult(
        check="C26",
        passed=len(messages) == 0,
        messages=tuple(messages),
        skips=tuple(skips),
    )


# ---------------------------------------------------------------------------
# Check registry
# ---------------------------------------------------------------------------

_CHECKS: dict[str, Callable[["Emit"], CheckResult]] = {
    "C1": _check_c1,
    "C2": _check_c2,
    "C3": _check_c3,
    "C4": _check_c4,
    "C5": _check_c5,
    "C6": _check_c6,
    "C7": _check_c7,
    "C8": _check_c8,
    "C9": _check_c9,
    "C10": _check_c10,
    "C11": _check_c11,
    "C12": _check_c12,
    "C13": _check_c13,
    "C15": _check_c15,
    "C16": _check_c16,
    "C17": _check_c17,
    "C18": _check_c18,
    "C19": _check_c19,
    "C20": _check_c20,
    "C21": _check_c21,
    "C22": _check_c22,
    "C23": _check_c23,
    "C24": _check_c24,
    "C25": _check_c25,
    "C26": _check_c26,
}

_RECOGNIZED_IDS: tuple[str, ...] = (
    "C1",
    "C2",
    "C3",
    "C4",
    "C5",
    "C6",
    "C7",
    "C8",
    "C9",
    "C10",
    "C11",
    "C12",
    "C13",
    "C15",
    "C16",
    "C17",
    "C18",
    "C19",
    "C20",
    "C21",
    "C22",
    "C23",
    "C24",
    "C25",
    "C26",
)


# ---------------------------------------------------------------------------
# DuckDB's filter pushdown
# ---------------------------------------------------------------------------

_DISABLED_OPTIMIZERS: str = "disabled_optimizers"
_FILTER_PUSHDOWN: str = "filter_pushdown"

# The checks that filter `history` once per property and put no NULL test
# DuckDB can push into a scan of a stored column (C6's sit above its outer
# join): they keep the filter pushdown.
_PUSHDOWN_CHECKS: frozenset[str] = frozenset({"C6", "C13"})


def _set_disabled_optimizers(emit: "Emit", names: str) -> None:
    """Set the connection's disabled optimizers.

    Args:
        emit: An open emit.
        names: The comma-separated optimizer names; "" for none.
    """
    emit.query(f"SET {_DISABLED_OPTIMIZERS} = {sql_literal(names)}", ())


@contextmanager
def _without_filter_pushdown(emit: "Emit") -> "Iterator[None]":
    """Run the body with DuckDB's filter pushdown off, then restore the
    setting found, on an error too.

    DuckDB 1.3.2 can answer a NULL test on a stored column wrongly when it
    pushes the test into the scan of a column emptied by UPDATE.

    Args:
        emit: An open emit.

    Yields:
        None, with the pushdown off.
    """
    rows = emit.query(f"SELECT current_setting('{_DISABLED_OPTIMIZERS}')", ())
    found = str(rows[0][0])
    names = {name for name in found.split(",") if name}
    _set_disabled_optimizers(emit, ",".join(sorted(names | {_FILTER_PUSHDOWN})))
    try:
        yield
    finally:
        _set_disabled_optimizers(emit, found)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def validate(emit: "Emit") -> ConformanceReport:
    """Run the vendored conformance procedure against an opened emit.

    Reimplements the base-format conformance procedure independently of the
    producer's emitters.conformance: twenty-five checks, C1 to C13 then C15
    to C26 (C14 is vacant). C1 validates base.json against the vendored JSON
    Schema; C2–C5, C8, C12 and C15 are structural (catalog/sidecar agreement,
    required tables, column shapes, registry consistency, the published
    surface); C6, C7, C9–C11, C13 and C16–C26 read the rows (round-trip, NULL
    groups, pins, membership, SCD class, genesis rows, domain closure,
    reference resolution, lifecycle state, origins and links, join order,
    slice bound, history series, record order, column values, presentation
    keys, holds and waits).
    Every check that tests a stored column for NULL runs with DuckDB's filter
    pushdown off, because 1.3.2 can answer such a test wrongly when it pushes
    the test into a scan; C6 and C13 keep it, because they filter `history`
    once per property: C13 tests no stored column for NULL, and C6 tests them
    only above an outer join, where none is pushed into a scan.
    The setting found is restored, on an error too. The catalog is read once,
    and every check's catalog probe is served from that one snapshot, released
    when the run returns.

    A conformance failure is reported as a failing CheckResult, never raised:
    callers inspect the report and choose an exit code. Operational failures
    (unreadable DuckDB) raise.

    Args:
        emit: An emit already opened — and therefore version-gated — by open_emit.

    Returns:
        A report of twenty-five CheckResults, C1 to C13 then C15 to C26.

    Raises:
        RunDatabaseError: An operational failure reading run.duckdb mid-check.
            A sidecar-declared table or column absent from the catalog is a C2
            failure (and a skip on any other check that needed it), not a raised
            error — data-reading checks probe the catalog before querying.
    """
    with _catalog_snapshot(emit):
        results = tuple(run_check(emit, cid) for cid in _RECOGNIZED_IDS)
    return ConformanceReport(results=results)


def run_check(emit: "Emit", check_id: str) -> CheckResult:
    """Run a single named conformance check against an emit.

    Enables targeted negative-fixture tests that assert a specific check fails.
    The check runs with DuckDB's filter pushdown as `validate` runs it.

    Args:
        emit: An opened emit.
        check_id: One of "C1".."C13", "C15".."C26".

    Returns:
        The CheckResult for that check.

    Raises:
        ValueError: check_id is not a defined check ("C14" included).
        RunDatabaseError: An operational failure reading run.duckdb mid-check.
    """
    if check_id not in _CHECKS:
        raise ValueError(
            f"unrecognized check id {check_id!r}; recognized: {_RECOGNIZED_IDS}"
        )
    check = _CHECKS[check_id]
    with _catalog_snapshot(emit):
        if check_id in _PUSHDOWN_CHECKS:
            return check(emit)
        with _without_filter_pushdown(emit):
            return check(emit)

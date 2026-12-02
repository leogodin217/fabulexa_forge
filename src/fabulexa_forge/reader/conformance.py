"""Conformance checks C1–C11, C13, C15 and C16 for base-layer emits.

Independent reimplementation of the vendored base-format conformance procedure
(`contract/base-format.md` § Conformance procedure). Zero imports outside the
vendored contract. Reads the vendored JSON Schema and DuckDB catalog/data via
Emit.query; never raises on a conformance failure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, get_args

import jsonschema

from fabulexa_forge._sql import quote_identifier as _quote_identifier
from fabulexa_forge.reader._schema import _load_vendored_schema
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    REF_INDEX_PREFIX,
    REF_KIND_PREFIX,
    records_column_role,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import TableSpec

from fabulexa_forge.reader.sidecar import ColumnSpec, TemporalClass

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one conformance check (C1–C11, C13, C15, C16).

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

# ---------------------------------------------------------------------------
# Catalog-probe helpers
# ---------------------------------------------------------------------------


def _catalog_tables(emit: "Emit") -> set[str]:
    """Return the set of table names present in the DuckDB catalog.

    Args:
        emit: An open emit.

    Returns:
        The set of table names in the catalog.
    """
    rows = emit.query(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'",
        (),
    )
    return {str(row[0]) for row in rows}


def _catalog_columns(emit: "Emit", table_name: str) -> list[tuple[str, str]]:
    """Return the (column_name, data_type) list for a table, ordered by ordinal.

    Args:
        emit: An open emit.
        table_name: The DuckDB table name to introspect.

    Returns:
        Ordered list of (name, data_type) pairs.
    """
    rows = emit.query(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'main' AND table_name = ? "
        "ORDER BY ordinal_position",
        (table_name,),
    )
    return [(str(row[0]), str(row[1])) for row in rows]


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


# ---------------------------------------------------------------------------
# Type normalization for C2
# ---------------------------------------------------------------------------


def _normalize_type(type_str: str) -> str:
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
        jsonschema.validate(instance=emit.sidecar.raw, schema=_load_vendored_schema())
    except jsonschema.ValidationError as exc:
        messages.append(str(exc.message))
    except jsonschema.SchemaError as exc:
        messages.append(f"schema error: {exc.message}")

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
                elif _normalize_type(cat_type) != _normalize_type(sc_col.type):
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


def _check_c3_column(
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

    history exists; no firings table; no name keys both `types` and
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
    table_names = {t.name for t in tables}

    if "history" not in table_names:
        messages.append("C3: required table 'history' not declared in sidecar")
    if "firings" in table_names:
        messages.append("C3: table 'firings' must not exist")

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
            _check_c3_column(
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
        elif _normalize_type(sc_col.type) != _normalize_type(ps_type):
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
        if _normalize_type(cols[pos].type) != _normalize_type(ps_type):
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

_ROUND_TRIPPABLE_TYPES: frozenset[str] = frozenset(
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
    the encoding is identical to the per-series form. The "latest" row per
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
    history_cat_cols = {name for name, _ in _catalog_columns(emit, "history")}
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

        if prop_col_type.upper().strip() not in _ROUND_TRIPPABLE_TYPES:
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
            f"WHERE l.rn = 1",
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


def _reference_groups(table_spec: "TableSpec") -> list[tuple[str, ...]]:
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
            for group in _reference_groups(table_spec):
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


def _check_c8(emit: "Emit") -> CheckResult:
    """C8: Exactly one branch; distinct fork_path across all tables equals that branch.

    The sanitised subset mandates exactly one branch in `branches`. This check
    first asserts cardinality, then verifies the set-equality of fork_paths across
    catalog tables and the sidecar.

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

    extra_in_data = sorted(data_fork_paths - sidecar_fork_paths)
    missing_in_data = sorted(sidecar_fork_paths - data_fork_paths)

    for fp in extra_in_data:
        messages.append(
            f"C8: fork_path {fp!r} found in data but not in sidecar branches"
        )
    for fp in missing_in_data:
        messages.append(
            f"C8: fork_path {fp!r} declared in sidecar branches but absent from data"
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


def _check_c10(emit: "Emit") -> CheckResult:
    """C10: Membership integrity.

    - left_sim_time IS NULL OR left_sim_time >= joined_sim_time
    - Each non-NULL member reference resolves to some row in records__<member_kind>
      on the same fork_path (regardless of active).

    Args:
        emit: An open emit.

    Returns:
        A CheckResult for C10.
    """
    messages: list[str] = []
    skips: list[str] = []
    catalog_tables = _catalog_tables(emit)

    for table_spec in emit.sidecar.tables():
        if table_spec.category != "membership":
            continue

        tname = table_spec.name
        if tname not in catalog_tables:
            skips.append(
                f"membership table {tname!r} absent from catalog — C10 skipped"
            )
            continue

        cat_col_names = {name for name, _ in _catalog_columns(emit, tname)}
        tq = _quote_identifier(tname)

        # Check left_sim_time >= joined_sim_time
        if "left_sim_time" in cat_col_names and "joined_sim_time" in cat_col_names:
            bad_rows = emit.query(
                f'SELECT count(*) FROM {tq} WHERE "left_sim_time" IS NOT NULL '
                f'AND "left_sim_time" < "joined_sim_time"',
                (),
            )
            _bad_val2 = bad_rows[0][0]
            assert isinstance(_bad_val2, (int, str))
            bad_count = int(_bad_val2)
            if bad_count > 0:
                messages.append(
                    f"C10: table {tname!r} has {bad_count} row(s) where "
                    f"left_sim_time < joined_sim_time"
                )

        # Check member reference integrity. Resolved set-based: for each member
        # reference column, one anti-join per distinct referenced kind surfaces the
        # (fork_path, id) pairs that resolve to no records row — replacing one count
        # query per distinct reference. Resolution is against record *identity*: any
        # row for that (fork_path, record_id) satisfies it regardless of `active`.
        # sorted: set iteration order is hash-seed-dependent; message/skip order
        # must be deterministic (Determinism invariant).
        member_kind_cols = sorted(
            c
            for c in cat_col_names
            if c.startswith("member__") and c.endswith("__kind")
        )
        for kind_col in member_kind_cols:
            prefix = kind_col[: -len("__kind")]
            id_col = f"{prefix}__id"

            if id_col not in cat_col_names:
                skips.append(
                    f"C10: table {tname!r} has {kind_col!r} but no {id_col!r} — "
                    f"member reference check skipped"
                )
                continue

            kq = _quote_identifier(kind_col)
            iq = _quote_identifier(id_col)

            # Distinct member kinds referenced by this column.
            kind_rows = emit.query(
                f"SELECT DISTINCT {kq} FROM {tq} "
                f"WHERE {kq} IS NOT NULL AND {iq} IS NOT NULL",
                (),
            )

            for kind_row in sorted(str(r[0]) for r in kind_rows):
                member_kind = kind_row
                member_table = f"records__{member_kind}"

                if member_table not in catalog_tables:
                    skips.append(
                        f"C10: table {tname!r} references {member_table!r} "
                        f"(kind={member_kind!r}) but that table is absent from the "
                        f"catalog — skipped"
                    )
                    continue

                member_cat_cols = {
                    name for name, _ in _catalog_columns(emit, member_table)
                }
                if (
                    "record_id" not in member_cat_cols
                    or "fork_path" not in member_cat_cols
                ):
                    skips.append(
                        f"C10: table {member_table!r} missing record_id/fork_path — "
                        f"reference resolution skipped"
                    )
                    continue

                mtq = _quote_identifier(member_table)
                dangling_rows = emit.query(
                    f"SELECT ref.fp, ref.rid FROM ("
                    f'  SELECT DISTINCT "fork_path" AS fp, {iq} AS rid FROM {tq} '
                    f"  WHERE {kq} = ? AND {iq} IS NOT NULL"
                    f") ref "
                    f'LEFT JOIN {mtq} r ON r."fork_path" = ref.fp '
                    f'  AND r."record_id" = ref.rid '
                    f'WHERE r."record_id" IS NULL '
                    f"ORDER BY ref.fp, ref.rid",
                    (member_kind,),
                )
                for dangling_row in dangling_rows:
                    member_fork_path = str(dangling_row[0])
                    member_id = str(dangling_row[1])
                    messages.append(
                        f"C10: table {tname!r} member reference "
                        f"(fork_path={member_fork_path!r}, kind={member_kind!r}, "
                        f"id={member_id!r}) resolves to no row in {member_table!r}"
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
        if col.type.upper().strip() not in _ROUND_TRIPPABLE_TYPES:
            continue
        prop = col.name[len(PROP_PREFIX) :]
        if (kind, prop) not in seen_pairs:
            messages.append(
                f"C11: prop__{prop} on records__{kind} is flagged history_tracked "
                f"true and records__{kind} has rows, but history has no row for "
                f"(kind={kind!r}, property={prop!r}) — converse violated"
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
                if col.type.upper().strip() not in _ROUND_TRIPPABLE_TYPES:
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
    "C13": _check_c13,
    "C15": _check_c15,
    "C16": _check_c16,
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
    "C13",
    "C15",
    "C16",
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def validate(emit: "Emit") -> ConformanceReport:
    """Run conformance checks C1–C11, C13, C15 and C16 against an opened emit.

    Reimplements the base-format conformance procedure independently of the
    producer's emitters.conformance. C1 validates base.json against the vendored
    JSON Schema; C2–C5 check catalog/sidecar agreement, required tables,
    and column shapes; C6–C11 and C13 check data-level integrity; C15 checks
    the sidecar's `surface` discriminator; C16 checks that every live value of
    an enum-domained records property lies inside its declared domain.

    A conformance failure is reported as a failing CheckResult, never raised:
    callers inspect the report and choose an exit code. Operational failures
    (unreadable DuckDB) raise.

    Args:
        emit: An emit already opened — and therefore version-gated — by open_emit.

    Returns:
        A ConformanceReport with one CheckResult per check, in _RECOGNIZED_IDS
        order.

    Raises:
        RunDatabaseError: An operational failure reading run.duckdb mid-check.
            A sidecar-declared table or column absent from the catalog is a C2
            failure (and a skip on any other check that needed it), not a raised
            error — data-reading checks probe the catalog before querying.
    """
    results = tuple(_CHECKS[cid](emit) for cid in _RECOGNIZED_IDS)
    return ConformanceReport(results=results)


def run_check(emit: "Emit", check_id: str) -> CheckResult:
    """Run a single named conformance check against an emit.

    Enables targeted negative-fixture tests that assert a specific check fails.

    Args:
        emit: An opened emit.
        check_id: One of _RECOGNIZED_IDS.

    Returns:
        The CheckResult for that check.

    Raises:
        ValueError: check_id is not a recognized check name.
        RunDatabaseError: An operational failure reading run.duckdb mid-check.
    """
    if check_id not in _CHECKS:
        raise ValueError(
            f"unrecognized check id {check_id!r}; recognized: {_RECOGNIZED_IDS}"
        )
    fn = _CHECKS[check_id]
    return fn(emit)

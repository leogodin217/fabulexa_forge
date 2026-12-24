"""The negative variants of the spanning fixture, held as data.

Each `SpanningVariant` is one named `Defect` applied to the spanning fixture
(`_fixtures_build.build_spanning_variant`), the contract clause it breaks and
exactly the checks `validate` fails on it. Every transform is a module-level
function bound to its arguments with `functools.partial`, so each defect's
edit is a plain, independently testable function of the sidecar dict or the
open DuckDB connection.

Table and row names below are the spanning fixture's: types `ward` (b01, b02)
and `patient` (a01-a04, running lifecycle `care`), engine kinds
`engine__queue` (c01, c02) and `engine__decision` (d01). `care` declares the
roles `placement` (a ward, `roles__bound`) and `newborn` (a patient,
`roles__output`).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from _support.sidecar_builder import Defect, enum_options

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    import duckdb


@dataclass(frozen=True)
class SpanningVariant:
    """One negative variant of the spanning fixture.

    Attributes:
        defect: The named Defect (its `name` is the variant's name, `c<N>_<clause>`).
        clause: The contract clause it breaks, in words (for messages).
        fails: Exactly the check ids `validate` fails on it — the broken check,
            plus a second only where the contract couples them (the variant's
            clause says which and why; a schema-breaking defect includes "C1").
    """

    defect: Defect
    clause: str
    fails: frozenset[str]


_CARE_ROLES: tuple[str, ...] = ("lifecycles", "care", "roles")
"""The path of the lifecycle `care`'s roles in the sidecar."""


# ---------------------------------------------------------------------------
# Sidecar edits — each takes the sidecar dict and returns it
# ---------------------------------------------------------------------------


def _table(sidecar: dict[str, object], table: str) -> dict[str, object]:
    """The sidecar's entry for `table`."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    entry: dict[str, object] = next(t for t in tables if t["name"] == table)
    return entry


def _columns(sidecar: dict[str, object], table: str) -> list[dict[str, object]]:
    """The column list of `table`'s sidecar entry."""
    columns = _table(sidecar, table)["columns"]
    assert isinstance(columns, list)
    return columns


def _column(sidecar: dict[str, object], table: str, column: str) -> dict[str, object]:
    """The sidecar entry of `table`.`column`."""
    entry: dict[str, object] = next(
        c for c in _columns(sidecar, table) if c["name"] == column
    )
    return entry


def _set_path(
    sidecar: dict[str, object], *, path: Sequence[str], value: object
) -> dict[str, object]:
    """Set the member at `path` (a top-level or nested object member)."""
    container = sidecar
    for key in path[:-1]:
        nested = container[key]
        assert isinstance(nested, dict)
        container = nested
    container[path[-1]] = value
    return sidecar


def _set_table(
    sidecar: dict[str, object], *, table: str, members: Mapping[str, object]
) -> dict[str, object]:
    """Set members of `table`'s entry."""
    _table(sidecar, table).update(members)
    return sidecar


def _shift_rows(
    sidecar: dict[str, object], *, table: str, delta: int
) -> dict[str, object]:
    """Move `table`'s declared row count by `delta`, matching a database edit."""
    entry = _table(sidecar, table)
    rows = entry["rows"]
    assert isinstance(rows, int)
    entry["rows"] = rows + delta
    return sidecar


def _unset_path(
    sidecar: dict[str, object], *, path: Sequence[str]
) -> dict[str, object]:
    """Remove the member at `path` (a top-level or nested object member)."""
    container = sidecar
    for key in path[:-1]:
        nested = container[key]
        assert isinstance(nested, dict)
        container = nested
    del container[path[-1]]
    return sidecar


def _unset_table(
    sidecar: dict[str, object], *, table: str, member: str
) -> dict[str, object]:
    """Remove one member of `table`'s entry."""
    del _table(sidecar, table)[member]
    return sidecar


def _states(sidecar: dict[str, object], lifecycle: str) -> list[dict[str, object]]:
    """The `states` list of `lifecycle`'s registry entry."""
    lifecycles = sidecar["lifecycles"]
    assert isinstance(lifecycles, dict)
    states = lifecycles[lifecycle]["states"]
    assert isinstance(states, list)
    return states


def _set_state(
    sidecar: dict[str, object],
    *,
    lifecycle: str,
    state: str,
    members: Mapping[str, object],
) -> dict[str, object]:
    """Set members of `lifecycle`'s state `state`."""
    next(s for s in _states(sidecar, lifecycle) if s["name"] == state).update(members)
    return sidecar


def _append_state(
    sidecar: dict[str, object], *, lifecycle: str, entry: Mapping[str, object]
) -> dict[str, object]:
    """Append a state entry to `lifecycle`."""
    _states(sidecar, lifecycle).append(dict(entry))
    return sidecar


def _drop_table(sidecar: dict[str, object], *, table: str) -> dict[str, object]:
    """Remove `table`'s entry."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    tables.remove(_table(sidecar, table))
    return sidecar


def _set_column(
    sidecar: dict[str, object],
    *,
    table: str,
    column: str,
    members: Mapping[str, object],
) -> dict[str, object]:
    """Set members of `table`.`column`'s entry."""
    _column(sidecar, table, column).update(members)
    return sidecar


def _unset_column(
    sidecar: dict[str, object], *, table: str, column: str, member: str
) -> dict[str, object]:
    """Remove one member of `table`.`column`'s entry."""
    del _column(sidecar, table, column)[member]
    return sidecar


def _append_column(
    sidecar: dict[str, object], *, table: str, entry: Mapping[str, object]
) -> dict[str, object]:
    """Append a column entry to `table`."""
    _columns(sidecar, table).append(dict(entry))
    return sidecar


def _drop_column(
    sidecar: dict[str, object], *, table: str, column: str
) -> dict[str, object]:
    """Remove `table`.`column`'s entry."""
    _columns(sidecar, table).remove(_column(sidecar, table, column))
    return sidecar


def _moved(names: Sequence[str], column: str, after: str) -> list[str]:
    """`names` with `column` moved to directly after `after`."""
    order = [name for name in names if name != column]
    order.insert(order.index(after) + 1, column)
    return order


def _move_column(
    sidecar: dict[str, object], *, table: str, column: str, after: str
) -> dict[str, object]:
    """Move `table`.`column`'s entry to directly after `after`."""
    columns = _columns(sidecar, table)
    by_name = {str(c["name"]): c for c in columns}
    columns[:] = [by_name[name] for name in _moved(list(by_name), column, after)]
    return sidecar


def _declare_role(
    sidecar: dict[str, object], *, role: str, kind: str, collection: str
) -> dict[str, object]:
    """Declare one more role of `care`, and list its kind on the
    member__bound__kind column of its collection."""
    _set_path(
        sidecar,
        path=(*_CARE_ROLES, role),
        value={"kind": kind, "collection": collection},
    )
    column = _column(
        sidecar, f"membership__patient__{collection}", "member__bound__kind"
    )
    listed = column["references_kinds"]
    assert isinstance(listed, list)
    column["references_kinds"] = sorted({*listed, kind})
    return sidecar


def _chain(
    sidecar: dict[str, object],
    *,
    edits: Sequence[Callable[[dict[str, object]], dict[str, object]]],
) -> dict[str, object]:
    """Apply `edits` in order."""
    for edit in edits:
        sidecar = edit(sidecar)
    return sidecar


# ---------------------------------------------------------------------------
# Database edits — each runs against the written run.duckdb
# ---------------------------------------------------------------------------


def _execute(conn: duckdb.DuckDBPyConnection, *, statements: Sequence[str]) -> None:
    """Run `statements` in order."""
    for statement in statements:
        conn.execute(statement)


def _move_db_column(
    conn: duckdb.DuckDBPyConnection, *, table: str, column: str, after: str
) -> None:
    """Rebuild `table` with `column` directly after `after` (DuckDB cannot
    reorder in place)."""
    names = [
        str(row[0])
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = ? ORDER BY ordinal_position",
            [table],
        ).fetchall()
    ]
    projection = ", ".join(f'"{name}"' for name in _moved(names, column, after))
    conn.execute(f'CREATE TABLE "{table}__moved" AS SELECT {projection} FROM "{table}"')
    conn.execute(f'DROP TABLE "{table}"')
    conn.execute(f'ALTER TABLE "{table}__moved" RENAME TO "{table}"')


# ---------------------------------------------------------------------------
# Defect constructors
# ---------------------------------------------------------------------------


def _sidecar_defect(
    name: str,
    *edits: Callable[[dict[str, object]], dict[str, object]],
    schema_valid: bool = True,
) -> Defect:
    """A defect of the sidecar alone, its edits applied in order."""
    return Defect(
        name=name, sidecar=partial(_chain, edits=edits), schema_valid=schema_valid
    )


def _database_defect(
    name: str,
    statements: Sequence[str],
    *edits: Callable[[dict[str, object]], dict[str, object]],
) -> Defect:
    """A defect of the rows, with the sidecar edits (row counts, column
    entries) that keep the catalog and the sidecar agreeing."""
    return Defect(
        name=name,
        sidecar=partial(_chain, edits=edits),
        database=partial(_execute, statements=statements),
    )


def _move_defect(name: str, table: str, column: str, after: str) -> Defect:
    """Move one column of `table` in both the sidecar and the catalog."""
    return Defect(
        name=name,
        sidecar=partial(_move_column, table=table, column=column, after=after),
        database=partial(_move_db_column, table=table, column=column, after=after),
    )


def _drop_column_defect(name: str, table: str, column: str) -> Defect:
    """Drop one column of `table` from both the sidecar and the catalog."""
    return _database_defect(
        name,
        (f'ALTER TABLE "{table}" DROP COLUMN "{column}"',),
        partial(_drop_column, table=table, column=column),
    )


def _retype_defect(name: str, table: str, column: str, duckdb_type: str) -> Defect:
    """Retype one column of `table` in both the sidecar and the catalog."""
    return _database_defect(
        name,
        (f'ALTER TABLE "{table}" ALTER COLUMN "{column}" SET DATA TYPE {duckdb_type}',),
        partial(_set_column, table=table, column=column, members={"type": duckdb_type}),
    )


def _role_name_defect(
    name: str,
    collection: str,
    role: str,
    *edits: Callable[[dict[str, object]], dict[str, object]],
) -> Defect:
    """Name `role` on every row of membership__<collection>."""
    return _database_defect(
        name,
        (f"UPDATE membership__{collection} SET elem__role_name = '{role}'",),
        *edits,
    )


def _add_column_defect(
    name: str,
    table: str,
    column: str,
    duckdb_type: str,
    attributes: Mapping[str, object] | None = None,
) -> Defect:
    """Append one column to `table` in both the sidecar and the catalog, its
    sidecar entry carrying `attributes` (bare when None)."""
    return _database_defect(
        name,
        (f'ALTER TABLE "{table}" ADD COLUMN "{column}" {duckdb_type}',),
        partial(
            _append_column,
            table=table,
            entry={"name": column, "type": duckdb_type, **(attributes or {})},
        ),
    )


def _temporal_attributes_defect(
    name: str, table: str, column: str, *, schema_valid: bool = True
) -> Defect:
    """Give an identity column the (otherwise well-paired) temporal attributes."""
    return _sidecar_defect(
        name,
        partial(
            _set_column,
            table=table,
            column=column,
            members={"history_tracked": False, "temporal_class": "constant"},
        ),
        schema_valid=schema_valid,
    )


def _variant(defect: Defect, clause: str, *fails: str) -> SpanningVariant:
    """One SpanningVariant."""
    return SpanningVariant(defect=defect, clause=clause, fails=frozenset(fails))


_NURSE_TYPE: dict[str, object] = {
    "role": "dimension",
    "lifecycles": [],
    "collections": [],
    "origins": {"listed": {"form": "listed", "position": 0}},
    "capacity": None,
}
"""A declared type the spanning fixture carries no table for."""

_ENGINE_QUEUE_AS_TYPE: dict[str, object] = {
    **_NURSE_TYPE,
    "collections": ["waiters"],
    "origins": {"engine": {"form": "listed", "position": 0}},
}
"""A `types` entry for the engine kind's own name, collections matching and its
rows' origin `engine` a listed entry (so C19 holds over them as a type's)."""


SPANNING_VARIANTS: tuple[SpanningVariant, ...] = (
    # C1 -- schema validation
    _variant(
        _sidecar_defect(
            "c1_registry_entry_unknown_member",
            partial(_set_path, path=("types", "ward", "colour"), value="blue"),
            schema_valid=False,
        ),
        "a registry entry is closed: types.ward carries an unknown member",
        "C1",
    ),
    # C2 -- catalog matches the sidecar
    _variant(
        _sidecar_defect(
            "c2_phantom_column",
            partial(
                _append_column,
                table="records__ward",
                entry={
                    "name": "prop__phantom",
                    "type": "VARCHAR",
                    "history_tracked": False,
                    "temporal_class": "constant",
                },
            ),
        ),
        "the sidecar declares records__ward.prop__phantom; the catalog lacks it",
        "C2",
    ),
    _variant(
        _sidecar_defect(
            "c2_row_count", partial(_shift_rows, table="records__ward", delta=1)
        ),
        "records__ward's declared rows exceeds its count by one",
        "C2",
    ),
    # C3 -- required tables and registry names
    _variant(
        _sidecar_defect(
            "c3_name_in_both_registries",
            partial(
                _set_path, path=("types", "engine__queue"), value=_ENGINE_QUEUE_AS_TYPE
            ),
            schema_valid=False,
        ),
        "engine__queue is a key of both types and engine_kinds (the schema's "
        "type-name pattern refuses it too, so C1 fails with C3; as a type its "
        "collection waiters is no engine-written collection, so C12 fails too)",
        "C1",
        "C3",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c3_record_kind_not_a_kind",
            partial(
                _set_table,
                table="membership__patient__presence__claims",
                members={"record_kind": "nurse"},
            ),
        ),
        "membership__patient__presence__claims.record_kind names no kind",
        "C3",
    ),
    _variant(
        _sidecar_defect(
            "c3_engine_owned_mismatch",
            partial(
                _set_table,
                table="records__engine__decision",
                members={"engine_owned": False},
            ),
            schema_valid=False,
        ),
        "records__engine__decision is not engine_owned on an engine kind (the "
        "schema ties engine_owned to the record_kind, so C1 fails with C3)",
        "C1",
        "C3",
    ),
    _variant(
        _sidecar_defect(
            "c3_kind_without_records_table",
            partial(_set_path, path=("types", "nurse"), value=_NURSE_TYPE),
        ),
        "the declared type nurse has no records__nurse table (C12 requires "
        "records__T of every type too)",
        "C3",
        "C12",
    ),
    _variant(
        _database_defect(
            "c3_membership_not_collections",
            ('DROP TABLE "membership__patient__presence__claims"',),
            partial(_drop_table, table="membership__patient__presence__claims"),
        ),
        "patient's collection presence__claims has no membership table",
        "C3",
    ),
    _variant(
        _sidecar_defect(
            "c3_references_not_a_kind",
            partial(
                _set_column,
                table="records__engine__queue",
                column="prop__ward",
                members={"references": "nurse"},
            ),
        ),
        "records__engine__queue.prop__ward references nurse, not a kind (C17 "
        "requires a records table of the referenced kind for each non-NULL "
        "value, so C17 fails too)",
        "C3",
        "C17",
    ),
    _variant(
        _sidecar_defect(
            "c3_references_kinds_not_a_kind",
            partial(
                _set_column,
                table="membership__ward__capacity__holders",
                column="member__subject__kind",
                members={"references_kinds": ["nurse", "patient"]},
            ),
        ),
        "membership__ward__capacity__holders.member__subject__kind's "
        "references_kinds lists nurse, not a kind",
        "C3",
    ),
    _variant(
        _sidecar_defect(
            "c3_references_kind_column_not_next",
            partial(
                _set_column,
                table="records__engine__queue",
                column="prop__head",
                members={"references_kind_column": "ref_kind__heads"},
            ),
        ),
        "records__engine__queue.prop__head's references_kind_column is not "
        "ref_kind__head, the next column",
        "C3",
    ),
    _variant(
        _sidecar_defect(
            "c3_ids_of_kind_in_unknown_column",
            partial(
                _set_column,
                table="membership__engine__queue__waiters",
                column="elem__eligible",
                members={"ids_of_kind_in": "prop__serving"},
            ),
        ),
        "membership__engine__queue__waiters.elem__eligible's ids_of_kind_in "
        "names no column of records__engine__queue",
        "C3",
    ),
    # C4 -- fixed and membership column lists
    _variant(
        _retype_defect("c4_history_column_type", "history", "sim_time", "INTEGER"),
        "history.sim_time is INTEGER, not BIGINT",
        "C4",
    ),
    _variant(
        _drop_column_defect(
            "c4_membership_without_join_index",
            "membership__patient__presence__claims",
            "join_index",
        ),
        "membership__patient__presence__claims lacks join_index at column 5 "
        "(C20 and C24 read it)",
        "C4",
        "C20",
        "C24",
    ),
    # C5 -- records prefix and reference identity columns
    _variant(
        _drop_column_defect("c5_missing_origin", "records__ward", "origin"),
        "records__ward lacks origin after record_index (C19 and C24 read it)",
        "C5",
        "C19",
        "C24",
    ),
    _variant(
        _move_defect("c5_origin_misplaced", "records__ward", "origin", "origin_number"),
        "records__ward's origin follows origin_number",
        "C5",
    ),
    _variant(
        _drop_column_defect(
            "c5_missing_record_index", "records__engine__decision", "record_index"
        ),
        "records__engine__decision lacks record_index",
        "C5",
        "C23",
        "C24",
    ),
    _variant(
        _move_defect(
            "c5_any_kind_identity_out_of_order",
            "records__engine__queue",
            "ref_index__head",
            "prop__serves",
        ),
        "records__engine__queue's ref_index__head does not follow ref_kind__head",
        "C5",
    ),
    _variant(
        _add_column_defect(
            "c5_ref_index_without_reference",
            "records__ward",
            "ref_index__name",
            "BIGINT",
        ),
        "records__ward.ref_index__name follows prop__name, which is no reference",
        "C5",
    ),
    _variant(
        _retype_defect(
            "c5_ref_index_wrong_type", "records__patient", "ref_index__ward", "VARCHAR"
        ),
        "records__patient.ref_index__ward is VARCHAR, not BIGINT",
        "C5",
    ),
    _variant(
        _add_column_defect(
            "c5_created_by_column", "records__ward", "created_by_firing", "BIGINT"
        ),
        "records__ward carries a created_by_* column",
        "C5",
    ),
    # C6 -- history round-trip
    _variant(
        _database_defect(
            "c6_any_kind_history_mismatch",
            (
                "UPDATE history SET value = 'patient:a02' WHERE kind = "
                "'engine__queue' AND record_id = 'c01' AND sim_time = 30",
            ),
        ),
        "engine__queue c01's latest head is patient:a02 in history, "
        "patient:a03 in its records row",
        "C6",
    ),
    _variant(
        _database_defect(
            "c6_fixed_history_mismatch",
            (
                "UPDATE history SET value = 'c01' WHERE kind = 'ward' "
                "AND record_id = 'b02' AND property = 'capacity__queue'",
            ),
        ),
        "ward b02's capacity__queue is c01 in history, c02 in its records row",
        "C6",
    ),
    # C7 -- NULL all-or-none
    _variant(
        _database_defect(
            "c7_any_kind_triple_partial",
            (
                "UPDATE records__engine__queue SET ref_kind__head = 'patient' "
                "WHERE record_id = 'c02'",
            ),
        ),
        "engine__queue c02's head triple has ref_kind__head alone non-NULL",
        "C7",
    ),
    _variant(
        _database_defect(
            "c7_fixed_pair_partial",
            (
                "UPDATE records__patient SET ref_index__mother = 0 "
                "WHERE record_id = 'a01'",
            ),
        ),
        "patient a01's mother pair has ref_index__mother alone non-NULL",
        "C7",
    ),
    _variant(
        _database_defect(
            "c7_deactivated_at_while_active",
            ("UPDATE records__ward SET deactivated_at = 0 WHERE record_id = 'b02'",),
        ),
        "ward b02 carries deactivated_at while active",
        "C7",
    ),
    # C8 -- branch enumeration
    _variant(
        _database_defect(
            "c8_foreign_fork_path",
            (
                "UPDATE membership__patient__presence__claims SET fork_path = "
                "'elsewhere' WHERE record_id = 'a03'",
            ),
        ),
        "a membership row carries a fork_path other than the sole branch's, "
        "where its owner has no records row",
        "C8",
        "C10",
    ),
    # C9 -- pin surface
    _variant(
        _database_defect(
            "c9_two_rows_for_pinned_id",
            (
                "INSERT INTO records__patient SELECT * REPLACE (4 AS record_index) "
                "FROM records__patient WHERE record_id = 'a01'",
            ),
            partial(_shift_rows, table="records__patient", delta=1),
        ),
        "the pinned id a01 has two records__patient rows",
        "C9",
        "C23",
    ),
    _variant(
        _database_defect(
            "c9_pinned_row_after_slice",
            (
                "UPDATE records__patient SET created_sim_time = 150, "
                "last_mutation_sim_time = 150 WHERE record_id = 'a01'",
                "UPDATE history SET sim_time = 150 "
                "WHERE kind = 'patient' AND record_id = 'a01'",
            ),
        ),
        "the pinned id a01's row is created after slice_at and after the rows "
        "numbered above it (its genesis rows move with it, so C13 holds and C6 has "
        "no pre-slice series to compare)",
        "C9",
        "C21",
        "C23",
    ),
    _variant(
        _sidecar_defect(
            "c9_pinned_type_without_table",
            partial(_set_path, path=("pinned_ids", "nurse"), value={"head": "n01"}),
        ),
        "pinned_ids names nurse, which has no records__nurse table",
        "C9",
    ),
    # C10 -- membership integrity
    _variant(
        _database_defect(
            "c10_owner_without_records_row",
            (
                "UPDATE membership__patient__presence__claims SET record_id = 'a99' "
                "WHERE record_id = 'a02'",
            ),
        ),
        "a claim's owner a99 has no records__patient row",
        "C10",
    ),
    _variant(
        _database_defect(
            "c10_zero_length_interval",
            (
                "UPDATE membership__ward__capacity__holders SET left_sim_time = 15 "
                "WHERE join_index = 1",
            ),
        ),
        "a holders interval leaves at 15, the instant it joins",
        "C10",
    ),
    # C11 -- SCD class consistency
    _variant(
        _database_defect(
            "c11_history_kind_without_records_table",
            ("INSERT INTO history VALUES ('trunk', 'nurse', 'n01', 'name', 0, 'Ann')",),
            partial(_shift_rows, table="history", delta=1),
        ),
        "history carries kind nurse, which has no records table",
        "C11",
    ),
    _variant(
        _database_defect(
            "c11_tracked_series_emptied",
            (
                "DELETE FROM history WHERE kind = 'ward' "
                "AND property = 'capacity__units'",
            ),
            partial(_shift_rows, table="history", delta=-2),
        ),
        "ward's tracked prop__capacity__units has no history rows (the "
        "creation seed couples C11's converse to C13's genesis clause)",
        "C11",
        "C13",
    ),
    # C12 -- registry consistency
    _variant(
        _sidecar_defect(
            "c12_role_out_of_enum",
            partial(_set_path, path=("types", "ward", "role"), value="bridge"),
            schema_valid=False,
        ),
        "types.ward.role is outside {dimension, fact} (the schema's role enum "
        "refuses it too, so C1 fails with C12)",
        "C1",
        "C12",
    ),
    _variant(
        _drop_column_defect(
            "c12_lifecycle_column_missing", "records__patient", "prop__entered__care"
        ),
        "records__patient lacks prop__entered__care of its lifecycle care (C18 "
        "reads the column, so its absence fails C18 too)",
        "C12",
        "C18",
    ),
    _variant(
        _sidecar_defect(
            "c12_lifecycle_subject_mismatch",
            partial(_set_path, path=("lifecycles", "care", "subject"), value="ward"),
        ),
        "lifecycles.care.subject is ward, but patient lists care",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_origin_positions_not_dense",
            partial(
                _set_path,
                path=("types", "patient", "origins", "arrives:walkins", "position"),
                value=5,
            ),
        ),
        "patient's origin positions are 0, 1, 3, 5, not 0..3",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_origin_parent_not_a_type",
            partial(
                _set_path,
                path=(
                    "types",
                    "patient",
                    "origins",
                    "made_by:patient.deliver",
                    "parent",
                ),
                value="nurse",
            ),
        ),
        "patient's made_by origin names parent nurse, not a type",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_link_references_wrong_kind",
            partial(
                _set_path,
                path=(
                    "types",
                    "patient",
                    "origins",
                    "made_by:patient.deliver",
                    "parent",
                ),
                value="ward",
            ),
        ),
        "patient's made_by origin names parent ward, but its link column "
        "prop__mother references patient",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_link_not_engine_written",
            partial(
                _unset_column,
                table="records__patient",
                column="prop__mother",
                member="engine_written",
            ),
        ),
        "records__patient.prop__mother, a parent link, lacks engine_written",
        "C12",
    ),
    _variant(
        _drop_column_defect(
            "c12_capacity_block_missing", "records__ward", "prop__capacity__retiring"
        ),
        "records__ward, a unit-capacity type, lacks prop__capacity__retiring",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_booking_block_missing",
            partial(
                _set_path, path=("types", "ward", "capacity"), value={"form": "booking"}
            ),
        ),
        "types.ward.capacity declares form booking, but records__ward lacks the "
        "booking__ column block and ward's collections are not booking__free_list, "
        "booking__supply_modulations",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_collections_out_of_order",
            partial(
                _set_path,
                path=("types", "patient", "collections"),
                value=["roles__output", "roles__bound", "presence__claims"],
            ),
        ),
        "patient's collections list roles__output before roles__bound",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_collection_missing_engine_written",
            partial(
                _unset_table,
                table="membership__patient__roles__bound",
                member="engine_written",
            ),
            schema_valid=False,
        ),
        "membership__patient__roles__bound lacks engine_written roles (the "
        "schema requires it on a type's membership entry, so C1 fails with C12)",
        "C1",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_stray_engine_written",
            partial(
                _set_column,
                table="records__ward",
                column="prop__name",
                members={"engine_written": "capacity"},
            ),
        ),
        "records__ward.prop__name, an author property, carries engine_written",
        "C12",
    ),
    _variant(
        _add_column_defect(
            "c12_author_property_with_double_underscore",
            "records__ward",
            "prop__bed__count",
            "BIGINT",
            {"history_tracked": False, "temporal_class": "constant"},
        ),
        "records__ward.prop__bed__count's property contains '__' but is no "
        "engine-written column",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_initial_state_not_a_state",
            partial(
                _set_path, path=("lifecycles", "care", "initial_state"), value="triage"
            ),
        ),
        "lifecycles.care.initial_state triage is not one of its states",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_duplicate_state_names",
            partial(
                _append_state,
                lifecycle="care",
                entry={
                    "name": "discharged",
                    "terminal": True,
                    "occupies": False,
                    "deactivates_record": False,
                },
            ),
        ),
        "lifecycles.care lists the state discharged twice",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_deactivates_record_on_non_terminal",
            partial(
                _set_state,
                lifecycle="care",
                state="waiting",
                members={"deactivates_record": False},
            ),
            schema_valid=False,
        ),
        "lifecycles.care's non-terminal state waiting carries deactivates_record "
        "(the schema refuses it there, so C1 fails with C12)",
        "C1",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_state_domain_out_of_order",
            partial(
                _set_path,
                path=("enum_domains", "patient", "state__care"),
                value=enum_options("discharged", "admitted", "waiting"),
            ),
        ),
        "enum_domains.patient.state__care lists care's states out of order",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_engine_kind_engine_written",
            partial(
                _set_column,
                table="records__engine__queue",
                column="prop__serves",
                members={"engine_written": "capacity"},
            ),
        ),
        "records__engine__queue.prop__serves, an engine kind's column, carries "
        "engine_written",
        "C12",
    ),
    _variant(
        _retype_defect(
            "c12_lifecycle_column_wrong_type",
            "records__patient",
            "prop__entered__care",
            "DOUBLE",
        ),
        "records__patient.prop__entered__care is DOUBLE, not BIGINT",
        "C12",
    ),
    _variant(
        _retype_defect(
            "c12_capacity_column_wrong_type",
            "records__ward",
            "prop__capacity__retiring",
            "VARCHAR",
        ),
        "records__ward.prop__capacity__retiring is VARCHAR, not BOOLEAN",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_never_null_column_not_required",
            partial(
                _unset_column,
                table="records__ward",
                column="prop__capacity__units",
                member="required",
            ),
        ),
        "records__ward.prop__capacity__units is never NULL but lacks required",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_nullable_column_required",
            partial(
                _set_column,
                table="records__patient",
                column="prop__state__care",
                members={"required": True},
            ),
        ),
        "records__patient.prop__state__care may be NULL but carries required, "
        "and a01's is NULL (C24)",
        "C12",
        "C24",
    ),
    _variant(
        _sidecar_defect(
            "c12_optional_link_required",
            partial(
                _set_column,
                table="records__patient",
                column="prop__mother",
                members={"required": True},
            ),
        ),
        "records__patient.prop__mother is declared by one of patient's four "
        "origins but carries required, and the others' rows hold NULL (C24)",
        "C12",
        "C24",
    ),
    _variant(
        _sidecar_defect(
            "c12_emptied_on_untracked",
            partial(
                _set_column,
                table="records__ward",
                column="prop__name",
                members={"may_be_emptied": True},
            ),
        ),
        "records__ward.prop__name is constant but carries may_be_emptied",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_emptied_on_engine_written",
            partial(
                _set_column,
                table="records__patient",
                column="prop__state__care",
                members={"may_be_emptied": True},
            ),
        ),
        "records__patient.prop__state__care, tracked and engine-written, carries "
        "may_be_emptied",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_emptied_on_engine_kind",
            partial(
                _set_column,
                table="records__engine__queue",
                column="prop__head",
                members={"may_be_emptied": True},
            ),
        ),
        "records__engine__queue.prop__head, tracked on an engine kind's table, "
        "carries may_be_emptied",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_role_kind_not_a_kind",
            partial(
                _set_path,
                path=(*_CARE_ROLES, "midwife"),
                value={"kind": "nurse", "collection": "roles__output"},
            ),
        ),
        "care's role midwife holds nurse, not a kind (listing nurse in "
        "member__bound__kind would fail C3, so the listing lacks it)",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_bound_kinds_too_few",
            partial(
                _set_path,
                path=(*_CARE_ROLES, "escort"),
                value={"kind": "patient", "collection": "roles__bound"},
            ),
        ),
        "care's role escort, in roles__bound, holds patient, which the "
        "collection's member__bound__kind does not list",
        "C12",
    ),
    _variant(
        _sidecar_defect(
            "c12_bound_kinds_too_many",
            partial(
                _set_column,
                table="membership__patient__roles__bound",
                column="member__bound__kind",
                members={"references_kinds": ["patient", "ward"]},
            ),
        ),
        "roles__bound's member__bound__kind lists patient, which no role of the "
        "collection holds",
        "C12",
    ),
    # C13 -- temporal-class consistency
    _variant(
        _temporal_attributes_defect(
            "c13_attribute_on_origin", "records__ward", "origin"
        ),
        "records__ward.origin carries temporal attributes",
        "C13",
    ),
    _variant(
        _temporal_attributes_defect(
            "c13_attribute_on_origin_number", "records__ward", "origin_number"
        ),
        "records__ward.origin_number carries temporal attributes",
        "C13",
    ),
    _variant(
        _temporal_attributes_defect(
            "c13_attribute_on_ref_kind",
            "records__engine__queue",
            "ref_kind__head",
            schema_valid=False,
        ),
        "records__engine__queue.ref_kind__head carries temporal attributes (the "
        "schema refuses them on a ref_kind__ column, so C1 fails with C13)",
        "C1",
        "C13",
    ),
    _variant(
        _temporal_attributes_defect(
            "c13_attribute_on_ref_index",
            "records__patient",
            "ref_index__ward",
            schema_valid=False,
        ),
        "records__patient.ref_index__ward carries temporal attributes (the "
        "schema refuses them on a ref_index__ column, so C1 fails with C13)",
        "C1",
        "C13",
    ),
    _variant(
        _temporal_attributes_defect(
            "c13_attribute_on_join_index",
            "membership__ward__capacity__holders",
            "join_index",
        ),
        "membership__ward__capacity__holders.join_index carries temporal attributes",
        "C13",
    ),
    _variant(
        _database_defect(
            "c13_missing_genesis_row",
            (
                "DELETE FROM history WHERE kind = 'patient' AND record_id = 'a02' "
                "AND property = 'state__care' AND sim_time = 5",
            ),
            partial(_shift_rows, table="history", delta=-1),
        ),
        "patient a02's tracked state__care has no history row at its created_sim_time",
        "C13",
    ),
    # C15 -- surface consistency (the schema refuses each, so C1 fails too)
    _variant(
        _sidecar_defect(
            "c15_machinery_true",
            partial(
                _set_path,
                path=("engine_kinds", "engine__queue", "machinery"),
                value=True,
            ),
            schema_valid=False,
        ),
        "engine_kinds.engine__queue is machinery while it carries a role "
        "(C12's role-null-iff-machinery clause fails too)",
        "C1",
        "C12",
        "C15",
    ),
    _variant(
        _sidecar_defect(
            "c15_hidden_column",
            partial(
                _set_column,
                table="records__ward",
                column="prop__name",
                members={"hidden": True},
            ),
            schema_valid=False,
        ),
        "records__ward.prop__name carries hidden",
        "C1",
        "C15",
    ),
    _variant(
        _sidecar_defect(
            "c15_surface_not_published",
            partial(_set_path, path=("surface",), value="authoring"),
            schema_valid=False,
        ),
        "surface is not published",
        "C1",
        "C15",
    ),
    _variant(
        _sidecar_defect(
            "c15_projection_block",
            partial(_set_path, path=("projection",), value={}),
            schema_valid=False,
        ),
        "the sidecar carries a projection block",
        "C1",
        "C15",
    ),
    _variant(
        _sidecar_defect(
            "c15_rule_docs_block",
            partial(_set_path, path=("rule_docs",), value={}),
            schema_valid=False,
        ),
        "the sidecar carries a rule_docs block",
        "C1",
        "C15",
    ),
    # C17 -- reference resolution
    _variant(
        _database_defect(
            "c17_fixed_reference_unresolved",
            ("UPDATE records__patient SET prop__ward = 'b09' WHERE record_id = 'a02'",),
        ),
        "patient a02's ward b09 resolves to no records__ward row",
        "C17",
    ),
    _variant(
        _database_defect(
            "c17_ref_index_mismatch",
            (
                "UPDATE records__patient SET ref_index__ward = 1 WHERE record_id = 'a02'",
            ),
        ),
        "patient a02's ref_index__ward is 1, but ward b01's record_index is 0",
        "C17",
    ),
    _variant(
        _database_defect(
            "c17_any_kind_kind_outside_set",
            (
                "UPDATE records__engine__queue SET prop__head = 'd01', "
                "ref_kind__head = 'engine__decision', ref_index__head = 0 "
                "WHERE record_id = 'c01'",
                "UPDATE history SET value = 'engine__decision:d01' WHERE kind = "
                "'engine__queue' AND record_id = 'c01' AND sim_time = 30",
            ),
        ),
        "engine__queue c01's head names engine__decision d01 (it resolves; its "
        "history moves with it), outside references_kinds [patient, ward]",
        "C17",
    ),
    _variant(
        _database_defect(
            "c17_ids_of_kind_in_unresolved",
            (
                "UPDATE membership__engine__queue__waiters "
                "SET elem__eligible = 'b01,b09'",
            ),
        ),
        "a waiter's elem__eligible names ward b09, which has no row",
        "C17",
    ),
    _variant(
        _database_defect(
            "c17_member_kind_outside_set",
            (
                "UPDATE membership__engine__queue__waiters "
                "SET member__subject__kind = 'ward', member__subject__id = 'b01'",
            ),
        ),
        "a waiter's member kind is ward (ward b01 resolves, so C10 holds), "
        "outside references_kinds [patient]",
        "C17",
    ),
    # C18 -- lifecycle state
    _variant(
        _database_defect(
            "c18_run_negative",
            (
                "UPDATE records__patient SET prop__run__care = -1 "
                "WHERE record_id = 'a01'",
                "UPDATE history SET value = '-1' WHERE kind = 'patient' "
                "AND record_id = 'a01' AND property = 'run__care'",
            ),
        ),
        "patient a01's run__care is -1 (its history moves with it)",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_state_set_with_run_zero",
            (
                "UPDATE records__patient SET prop__state__care = 'waiting' "
                "WHERE record_id = 'a01'",
                "UPDATE history SET value = 'waiting' WHERE kind = 'patient' "
                "AND record_id = 'a01' AND property = 'state__care'",
            ),
        ),
        "patient a01 holds state waiting on run 0 (its history moves with it)",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_entered_set_with_run_zero",
            (
                "UPDATE records__patient SET prop__entered__care = 0 "
                "WHERE record_id = 'a01'",
            ),
        ),
        "patient a01 holds entered__care on run 0",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_state_not_a_state",
            (
                "UPDATE records__patient SET prop__state__care = 'triage' "
                "WHERE record_id = 'a02'",
                "UPDATE history SET value = 'triage' WHERE kind = 'patient' "
                "AND record_id = 'a02' AND property = 'state__care' AND sim_time = 15",
            ),
        ),
        "patient a02's state triage is no state of care (its history moves with "
        "it; the state column is enum-domained, so C16 fails too, by the "
        "contract's C16 note)",
        "C16",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_history_state_not_a_state",
            (
                "UPDATE history SET value = 'triage' WHERE kind = 'patient' "
                "AND record_id = 'a03' AND property = 'state__care' AND sim_time = 22",
            ),
        ),
        "patient a03's history holds state triage at 22, no state of care",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_role_lifecycle_not_run",
            ("UPDATE membership__patient__roles__bound SET elem__lifecycle = 'stay'",),
        ),
        "a03's role binding names lifecycle stay, which patient does not run",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_role_run_out_of_bounds",
            ("UPDATE membership__patient__roles__output SET elem__run = 2",),
        ),
        "a02's role output names care run 2, past its run__care 1",
        "C18",
    ),
    _variant(
        Defect(
            name="c18_decision_subject_not_a_type",
            sidecar=partial(
                _set_column,
                table="records__engine__decision",
                column="prop__subject",
                members={"references_kinds": ["engine__queue", "patient", "ward"]},
            ),
            database=partial(
                _execute,
                statements=(
                    "UPDATE records__engine__decision SET prop__subject = 'c01', "
                    "ref_kind__subject = 'engine__queue', ref_index__subject = 0",
                ),
            ),
        ),
        "decision d01's subject is engine__queue c01, not a type (the column's "
        "references_kinds admits it, so C17 holds)",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_decision_subject_row_absent",
            ("UPDATE records__engine__decision SET prop__subject = 'a0f'",),
        ),
        "decision d01's subject patient a0f has no row (C17 resolves the same "
        "reference, so C17 fails too, by intent)",
        "C17",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_decision_lifecycle_not_run",
            ("UPDATE records__engine__decision SET prop__lifecycle = 'stay'",),
        ),
        "decision d01 names lifecycle stay, which patient does not run "
        "(engine__decision.lifecycle has a domain, so C16 fails too)",
        "C16",
        "C18",
    ),
    _variant(
        _database_defect(
            "c18_decision_run_out_of_bounds",
            ("UPDATE records__engine__decision SET prop__run = 3",),
        ),
        "decision d01 names care run 3, past a03's run__care 2",
        "C18",
    ),
    _variant(
        _drop_column_defect(
            "c18_decision_column_missing", "records__engine__decision", "prop__run"
        ),
        "records__engine__decision lacks prop__run",
        "C18",
    ),
    _variant(
        _role_name_defect(
            "c18_role_undeclared_bound", "patient__roles__bound", "visitor"
        ),
        "a03's roles__bound row names role visitor, which care does not declare",
        "C18",
    ),
    _variant(
        _role_name_defect(
            "c18_role_undeclared_output", "patient__roles__output", "visitor"
        ),
        "a02's roles__output row names role visitor, which care does not declare",
        "C18",
    ),
    _variant(
        _role_name_defect(
            "c18_role_other_collection_bound",
            "patient__roles__bound",
            "transfer",
            partial(
                _declare_role,
                role="transfer",
                kind="ward",
                collection="roles__output",
            ),
        ),
        "a03's roles__bound row names role transfer, of its kind but declared in "
        "roles__output",
        "C18",
    ),
    _variant(
        _role_name_defect(
            "c18_role_other_collection_output",
            "patient__roles__output",
            "escort",
            partial(
                _declare_role,
                role="escort",
                kind="patient",
                collection="roles__bound",
            ),
        ),
        "a02's roles__output row names role escort, of its kind but declared in "
        "roles__bound",
        "C18",
    ),
    _variant(
        _role_name_defect(
            "c18_role_other_kind_bound",
            "patient__roles__bound",
            "escort",
            partial(
                _declare_role,
                role="escort",
                kind="patient",
                collection="roles__bound",
            ),
        ),
        "a03's roles__bound row holds a ward as escort, a role of kind patient",
        "C18",
    ),
    _variant(
        _role_name_defect(
            "c18_role_other_kind_output",
            "patient__roles__output",
            "transfer",
            partial(
                _declare_role,
                role="transfer",
                kind="ward",
                collection="roles__output",
            ),
        ),
        "a02's roles__output row holds a patient as transfer, a role of kind ward",
        "C18",
    ),
    # C19 -- origin and links
    _variant(
        _database_defect(
            "c19_unknown_origin",
            (
                "UPDATE records__patient SET origin = 'generated:triage' "
                "WHERE record_id = 'a02'",
            ),
        ),
        "patient a02's origin generated:triage is no key of patient's origins",
        "C19",
    ),
    _variant(
        _database_defect(
            "c19_link_null_on_declaring_entry",
            (
                "UPDATE records__patient SET prop__mother = NULL, "
                "ref_index__mother = NULL WHERE record_id = 'a04'",
            ),
        ),
        "patient a04, made by a02, has no mother link",
        "C19",
    ),
    _variant(
        _database_defect(
            "c19_link_set_elsewhere",
            (
                "UPDATE records__patient SET prop__mother = 'a02', "
                "ref_index__mother = 1 WHERE record_id = 'a03'",
            ),
        ),
        "patient a03, an arrival, carries a mother link",
        "C19",
    ),
    _variant(
        _database_defect(
            "c19_origin_number_null_off_listed",
            (
                "UPDATE records__patient SET origin_number = NULL "
                "WHERE record_id = 'a02'",
            ),
        ),
        "patient a02, a generated row, has no origin_number",
        "C19",
    ),
    _variant(
        _database_defect(
            "c19_origin_number_set_on_listed",
            ("UPDATE records__patient SET origin_number = 0 WHERE record_id = 'a01'",),
        ),
        "patient a01, a listed row, carries an origin_number",
        "C19",
    ),
    _variant(
        _database_defect(
            "c19_duplicate_origin_number",
            (
                "UPDATE records__patient SET origin = 'generated:intake' "
                "WHERE record_id = 'a03'",
            ),
        ),
        "patients a02 and a03 are both generated:intake number 0",
        "C19",
    ),
    _variant(
        _database_defect(
            "c19_engine_row_origin_not_engine",
            ("UPDATE records__engine__decision SET origin = 'listed'",),
        ),
        "decision d01's origin is listed, not engine",
        "C19",
    ),
    # C20 -- join order
    _variant(
        _database_defect(
            "c20_join_index_gap",
            (
                "UPDATE membership__ward__capacity__holders SET join_index = 2 "
                "WHERE member__subject__id = 'a03'",
            ),
        ),
        "ward b01's holders are numbered 0, 2",
        "C20",
    ),
    _variant(
        _database_defect(
            "c20_join_index_repeat",
            (
                "UPDATE membership__ward__capacity__holders SET join_index = 0 "
                "WHERE member__subject__id = 'a03'",
            ),
        ),
        "ward b01's holders are numbered 0, 0",
        "C20",
    ),
    _variant(
        _database_defect(
            "c20_joined_time_decreases",
            (
                "UPDATE membership__ward__capacity__holders SET joined_sim_time = 10 "
                "WHERE member__subject__id = 'a03'",
            ),
        ),
        "ward b01's holder 1 joined at 10, before holder 0 at 15",
        "C20",
    ),
    # C21 -- slice bound
    _variant(
        _database_defect(
            "c21_created_after_slice",
            ("UPDATE records__engine__decision SET created_sim_time = 150",),
        ),
        "decision d01 is created at 150, after slice_at 100",
        "C21",
    ),
    _variant(
        _database_defect(
            "c21_last_mutation_after_slice",
            ("UPDATE records__engine__decision SET last_mutation_sim_time = 150",),
        ),
        "decision d01 last changes at 150, after slice_at 100",
        "C21",
    ),
    _variant(
        _database_defect(
            "c21_deactivated_after_slice",
            (
                "UPDATE records__engine__decision SET active = false, "
                "deactivated_at = 150",
            ),
        ),
        "decision d01 is deactivated at 150, after slice_at 100",
        "C21",
    ),
    _variant(
        _database_defect(
            "c21_entered_after_slice",
            (
                "UPDATE records__patient SET prop__entered__care = 150 "
                "WHERE record_id = 'a02'",
            ),
        ),
        "patient a02 entered its state at 150, after slice_at 100",
        "C21",
    ),
    _variant(
        _database_defect(
            "c21_joined_after_slice",
            ("UPDATE membership__patient__roles__output SET joined_sim_time = 150",),
        ),
        "patient a02's role output is joined at 150, after slice_at 100",
        "C21",
    ),
    _variant(
        _database_defect(
            "c21_left_after_slice",
            (
                "UPDATE membership__ward__capacity__holders SET left_sim_time = 150 "
                "WHERE member__subject__id = 'a02'",
            ),
        ),
        "ward b01's holder a02 leaves at 150, after slice_at 100",
        "C21",
    ),
    # C22 -- history series
    _variant(
        _database_defect(
            "c22_tied_sim_time",
            (
                "UPDATE history SET sim_time = 8 WHERE kind = 'patient' "
                "AND record_id = 'a03' AND property = 'state__care' AND sim_time = 15",
            ),
        ),
        "patient a03's state series has two rows at 8",
        "C22",
    ),
    _variant(
        _database_defect(
            "c22_repeated_value",
            (
                "UPDATE history SET value = 'waiting' WHERE kind = 'patient' "
                "AND record_id = 'a03' AND property = 'state__care' AND sim_time = 15",
            ),
        ),
        "patient a03's state series holds waiting at 8 and again at 15",
        "C22",
    ),
    _variant(
        _database_defect(
            "c22_late_null_unmarked",
            (
                "INSERT INTO history VALUES "
                "('trunk', 'engine__queue', 'c01', 'head', 40, NULL)",
                "UPDATE records__engine__queue SET prop__head = NULL, "
                "ref_kind__head = NULL, ref_index__head = NULL "
                "WHERE record_id = 'c01'",
            ),
            partial(_shift_rows, table="history", delta=1),
        ),
        "queue c01's head is emptied at 40 (its cell with it), and the column "
        "carries no may_be_emptied",
        "C22",
    ),
    # C23 -- record order
    _variant(
        _database_defect(
            "c23_repeated_record_id",
            (
                "INSERT INTO records__engine__decision SELECT * REPLACE "
                "(1 AS record_index) FROM records__engine__decision",
            ),
            partial(_shift_rows, table="records__engine__decision", delta=1),
        ),
        "two decisions carry record_id d01, numbered 0, 1",
        "C23",
    ),
    _variant(
        _database_defect(
            "c23_record_index_gap",
            (
                "INSERT INTO records__engine__decision SELECT * REPLACE "
                "('d02' AS record_id, 2 AS record_index) "
                "FROM records__engine__decision",
            ),
            partial(_shift_rows, table="records__engine__decision", delta=1),
        ),
        "decisions d01 and d02 are numbered 0, 2",
        "C23",
    ),
    _variant(
        _database_defect(
            "c23_record_index_repeat",
            (
                "INSERT INTO records__engine__decision SELECT * REPLACE "
                "('d02' AS record_id) FROM records__engine__decision",
            ),
            partial(_shift_rows, table="records__engine__decision", delta=1),
        ),
        "decisions d01 and d02 are both numbered 0",
        "C23",
    ),
    _variant(
        _database_defect(
            "c23_created_time_decreases",
            (
                "INSERT INTO records__engine__decision SELECT * REPLACE "
                "('d02' AS record_id, 1 AS record_index, 10 AS created_sim_time) "
                "FROM records__engine__decision",
            ),
            partial(_shift_rows, table="records__engine__decision", delta=1),
        ),
        "decision 1 is created at 10, before decision 0 at 30",
        "C23",
    ),
    # C26 -- holds and waits
    _variant(
        _database_defect(
            "c26_hold_outlives_record",
            (
                "UPDATE records__patient SET active = FALSE, deactivated_at = 20 "
                "WHERE record_id = 'a02'",
            ),
        ),
        "a02 is deactivated at 20 and still holds ward b01",
        "C26",
    ),
    _variant(
        _database_defect(
            "c26_hold_outlives_run",
            (
                "UPDATE membership__ward__capacity__holders SET left_sim_time = 23 "
                "WHERE member__subject__id = 'a03'",
            ),
        ),
        "a03 holds ward b01 to 23, after its care run 1 ended at 22",
        "C26",
    ),
    _variant(
        _database_defect(
            "c26_wait_outlives_state",
            (
                "UPDATE membership__engine__queue__waiters "
                "SET member__subject__id = 'a02', joined_sim_time = 10",
            ),
        ),
        "a02 waits on c01 from 10 for `care:waiting`, admitted at 15, and still waits",
        "C26",
    ),
)
"""Every negative variant, in check order."""

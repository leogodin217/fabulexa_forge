"""The negative variants of the spanning fixture, held as data.

Each `SpanningVariant` is one named `Defect` applied to the spanning fixture
(`_fixtures_build.build_spanning_variant`), the contract clause it breaks and
exactly the checks `validate` fails on it. Every transform is a module-level
function bound to its arguments with `functools.partial`, so each defect's
edit is a plain, independently testable function of the sidecar dict or the
open DuckDB connection.

Table and row names below are the spanning fixture's: types `ward` (b01, b02)
and `patient` (a01-a04), engine kinds `engine__queue` (c01, c02) and
`engine__decision` (d01).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from _support.sidecar_builder import Defect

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


def _add_column_defect(name: str, table: str, column: str, duckdb_type: str) -> Defect:
    """Append one bare column to `table` in both the sidecar and the catalog."""
    return _database_defect(
        name,
        (f'ALTER TABLE "{table}" ADD COLUMN "{column}" {duckdb_type}',),
        partial(
            _append_column, table=table, entry={"name": column, "type": duckdb_type}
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
    "key": "nurse",
    "role": "dimension",
    "lifecycles": [],
    "collections": [],
    "origins": {"listed": {"form": "listed", "position": 0}},
    "capacity": None,
}
"""A declared type the spanning fixture carries no table for."""

_ENGINE_QUEUE_AS_TYPE: dict[str, object] = {
    **_NURSE_TYPE,
    "key": "engine__queue",
    "collections": ["waiters"],
}
"""A `types` entry for the engine kind's own name, collections matching."""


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
        "type-name pattern refuses it too, so C1 fails with C3)",
        "C1",
        "C3",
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
        "the declared type nurse has no records__nurse table",
        "C3",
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
        "records__engine__queue.prop__ward references nurse, not a kind",
        "C3",
    ),
    _variant(
        _sidecar_defect(
            "c3_references_kinds_not_a_kind",
            partial(
                _set_column,
                table="membership__ward__capacity__holders",
                column="member__holder__kind",
                members={"references_kinds": ["nurse", "patient"]},
            ),
        ),
        "membership__ward__capacity__holders.member__holder__kind's "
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
        "membership__patient__presence__claims lacks join_index at column 5",
        "C4",
    ),
    # C5 -- records prefix and reference identity columns
    _variant(
        _drop_column_defect("c5_missing_origin", "records__ward", "origin"),
        "records__ward lacks origin after record_index",
        "C5",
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
        "a membership row carries a fork_path other than the sole branch's",
        "C8",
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
        "the pinned id a01's row is created after slice_at (its genesis rows "
        "move with it, so C13 holds and C6 has no pre-slice series to compare)",
        "C9",
    ),
    _variant(
        _sidecar_defect(
            "c9_pinned_type_without_table",
            partial(_set_path, path=("pinned_ids", "nurse"), value={"head": "n01"}),
        ),
        "pinned_ids names nurse, which has no records__nurse table",
        "C9",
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
        "engine_kinds.engine__queue is machinery",
        "C1",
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
)
"""Every negative variant, in check order."""

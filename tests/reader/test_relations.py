"""Tests for reader/relations.py: faithful-read SQL builders.

Verifies that each builder produces correct SQL — scalar and list-valued
predicates alike, the latter rendering `IN` via the shared
`render_predicate_condition` authority — and that the orphan-key relation
reads back the keys a corrupt run recorded, typed as the bundle declares them.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import add_orphan_keys, run_corrupt
from _support.sidecar_builder import identity_column
from _support.spanning import (
    write_spanning_presentation,
    write_spanning_presentation_typed,
)
from derivations._fixtures import (
    DESK_KIND,
    HOLDERS,
    QUEUE_KIND,
    SCAFFOLD_HOLDERS,
    SCAFFOLD_WAITERS,
    WAITERS,
    build_membership_emit,
)

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.relations import (
    build_history_relation_sql,
    build_membership_relation_sql,
    build_orphan_key_relation_sql,
    build_records_relation_sql,
)
from fabulexa_forge.reader.sidecar import Sidecar

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path
    from typing import Literal

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_sidecar_raw(
    extra_tables: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Build a minimal sidecar dict for testing."""
    tables: list[dict[str, object]] = [
        {
            "name": "firings",
            "category": "fixed",
            "columns": [
                {"name": "fork_path", "type": "VARCHAR"},
                {"name": "sim_time", "type": "BIGINT"},
            ],
            "rows": 0,
        },
        {
            "name": "history",
            "category": "fixed",
            "columns": [
                {"name": "fork_path", "type": "VARCHAR"},
                {"name": "kind", "type": "VARCHAR"},
                {"name": "record_id", "type": "VARCHAR"},
                {"name": "property", "type": "VARCHAR"},
                {"name": "sim_time", "type": "BIGINT"},
                {"name": "value", "type": "VARCHAR"},
            ],
            "rows": 0,
        },
    ]
    if extra_tables:
        tables.extend(extra_tables)
    return {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0}
        ],
        "tables": tables,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }


def _make_sidecar(extra_tables: list[dict[str, object]] | None = None) -> Sidecar:
    """Build a minimal Sidecar for unit tests."""
    return Sidecar.from_raw(_make_sidecar_raw(extra_tables))


# ---------------------------------------------------------------------------
# build_records_relation_sql
# ---------------------------------------------------------------------------


def test_records_relation_full_column_list() -> None:
    """build_records_relation_sql includes all sidecar columns for the kind."""
    entity_cols: list[dict[str, object]] = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "active", "type": "BOOLEAN"},
        identity_column("record_index", "BIGINT"),
        {"name": "prop__name", "type": "VARCHAR"},
    ]
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": entity_cols,
                "rows": 0,
            }
        ]
    )
    sql = build_records_relation_sql(sidecar, "trunk", "entity", {})
    assert '"fork_path"' in sql
    assert '"record_id"' in sql
    assert '"active"' in sql
    assert '"prop__name"' in sql
    assert 'FROM "records__entity"' in sql


def test_records_relation_filtered_to_fork_path() -> None:
    """build_records_relation_sql includes fork_path predicate."""
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                ],
                "rows": 0,
            }
        ]
    )
    sql = build_records_relation_sql(sidecar, "trunk", "entity", {})
    assert "\"fork_path\" = 'trunk'" in sql


def test_records_relation_records_filter_varchar() -> None:
    """A records_filter for VARCHAR column renders as a quoted literal."""
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                    {"name": "prop__entity_type", "type": "VARCHAR"},
                ],
                "rows": 0,
            }
        ]
    )
    sql = build_records_relation_sql(
        sidecar, "trunk", "entity", {"prop__entity_type": "consultant"}
    )
    assert "\"prop__entity_type\" = 'consultant'" in sql


def test_records_relation_records_filter_integer() -> None:
    """A records_filter for BIGINT column renders as a CAST literal."""
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                    {"name": "prop__priority", "type": "BIGINT"},
                ],
                "rows": 0,
            }
        ]
    )
    sql = build_records_relation_sql(
        sidecar, "trunk", "entity", {"prop__priority": "42"}
    )
    assert "\"prop__priority\" = CAST('42' AS BIGINT)" in sql


def test_records_relation_records_filter_list_renders_in() -> None:
    """A list-valued records_filter renders `IN`, typed per sidecar column."""
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                    {"name": "prop__entity_type", "type": "VARCHAR"},
                ],
                "rows": 0,
            }
        ]
    )
    sql = build_records_relation_sql(
        sidecar,
        "trunk",
        "entity",
        {"prop__entity_type": ["consultant", "nurse"]},
    )
    assert "\"prop__entity_type\" IN ('consultant', 'nurse')" in sql


def test_records_relation_unrecognized_column_type_raises() -> None:
    """A predicate column whose sidecar type is unrecognized raises ExportError
    — no silent VARCHAR fallback."""
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                    {"name": "prop__blob", "type": "BLOB"},
                ],
                "rows": 0,
            }
        ]
    )
    with pytest.raises(ExportError, match="unrecognized SQL type"):
        build_records_relation_sql(sidecar, "trunk", "entity", {"prop__blob": "x"})


def test_records_relation_empty_filter_selects_all() -> None:
    """Empty records_filter produces no extra predicates beyond fork_path."""
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                ],
                "rows": 0,
            }
        ]
    )
    sql = build_records_relation_sql(sidecar, "trunk", "entity", {})
    # Only the fork_path predicate; no extra AND
    assert sql.count("AND") == 0


def test_records_relation_no_order_by() -> None:
    """build_records_relation_sql carries no ORDER BY."""
    sidecar = _make_sidecar(
        [
            {
                "name": "records__entity",
                "category": "records",
                "record_kind": "entity",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    identity_column("record_index", "BIGINT"),
                ],
                "rows": 0,
            }
        ]
    )
    sql = build_records_relation_sql(sidecar, "trunk", "entity", {})
    assert "ORDER BY" not in sql


def test_records_relation_missing_table_raises() -> None:
    """build_records_relation_sql raises TableNotFoundError for unknown kind."""
    sidecar = _make_sidecar()  # no records tables
    with pytest.raises(TableNotFoundError, match="records__missing"):
        build_records_relation_sql(sidecar, "trunk", "missing", {})


# ---------------------------------------------------------------------------
# build_history_relation_sql
# ---------------------------------------------------------------------------


def test_history_relation_fixed_six_columns() -> None:
    """build_history_relation_sql includes the six fixed history columns."""
    sidecar = _make_sidecar()
    sql = build_history_relation_sql(sidecar, "trunk", "entity", "state", None)
    for col in ("fork_path", "kind", "record_id", "property", "sim_time", "value"):
        assert f'"{col}"' in sql


def test_history_relation_projects_only_the_six_fixed_columns() -> None:
    """A (non-conformant) sidecar listing a written_by_* history column gets
    the six fixed columns only: C4 fixes history at six, so no format-15
    provenance column is projected."""
    # Build a sidecar with a history table that includes a written_by_agent column.
    # We include firings but replace the default history table (no extra_tables that
    # duplicate it) by building the sidecar dict directly.
    sidecar_raw: dict[str, object] = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0}
        ],
        "tables": [
            {
                "name": "firings",
                "category": "fixed",
                "columns": [
                    {"name": "fork_path", "type": "VARCHAR"},
                    {"name": "sim_time", "type": "BIGINT"},
                ],
                "rows": 0,
            },
            {
                "name": "history",
                "category": "fixed",
                "columns": [
                    {"name": "fork_path", "type": "VARCHAR"},
                    {"name": "kind", "type": "VARCHAR"},
                    {"name": "record_id", "type": "VARCHAR"},
                    {"name": "property", "type": "VARCHAR"},
                    {"name": "sim_time", "type": "BIGINT"},
                    {"name": "value", "type": "VARCHAR"},
                    {"name": "written_by_agent", "type": "VARCHAR"},
                ],
                "rows": 0,
            },
        ],
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }
    sidecar = Sidecar.from_raw(sidecar_raw)
    sql = build_history_relation_sql(sidecar, "trunk", "entity", "state", None)
    assert '"written_by_agent"' not in sql
    for col in ("fork_path", "kind", "record_id", "property", "sim_time", "value"):
        assert f'"{col}"' in sql


def test_history_relation_absent_history_table_falls_back_to_fixed_six() -> None:
    """When the sidecar has no history table, only the six fixed columns are emitted.

    history is a contract-guaranteed fixed-category table; its absence is a
    conformance failure, but the builder still emits a well-formed SELECT over
    exactly the six fixed columns (TableNotFoundError fallback branch).
    """
    sidecar_raw: dict[str, object] = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0}
        ],
        "tables": [
            {
                "name": "firings",
                "category": "fixed",
                "columns": [
                    {"name": "fork_path", "type": "VARCHAR"},
                    {"name": "sim_time", "type": "BIGINT"},
                ],
                "rows": 0,
            },
        ],
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }
    sidecar = Sidecar.from_raw(sidecar_raw)
    sql = build_history_relation_sql(sidecar, "trunk", "entity", "state", None)
    expected_cols = '"fork_path", "kind", "record_id", "property", "sim_time", "value"'
    assert sql.startswith(f"SELECT {expected_cols} ")
    assert 'FROM "history"' in sql
    assert "\"fork_path\" = 'trunk'" in sql


def test_history_relation_filtered_to_kind_and_property() -> None:
    """build_history_relation_sql filters by kind and property."""
    sidecar = _make_sidecar()
    sql = build_history_relation_sql(sidecar, "trunk", "journey", "state", None)
    assert "\"kind\" = 'journey'" in sql
    assert "\"property\" = 'state'" in sql


def test_history_relation_value_filter_varchar_literal() -> None:
    """value_filter is rendered as a raw VARCHAR literal, never type-coerced."""
    sidecar = _make_sidecar()
    sql = build_history_relation_sql(sidecar, "trunk", "entity", "state", "completed")
    assert "\"value\" = 'completed'" in sql


def test_history_relation_list_value_filter_renders_in_over_raw_literals() -> None:
    """A list-valued value_filter renders `IN` over raw (untyped) literals."""
    sidecar = _make_sidecar()
    sql = build_history_relation_sql(
        sidecar, "trunk", "entity", "state", ["completed", "cancelled"]
    )
    assert "\"value\" IN ('completed', 'cancelled')" in sql


def test_history_relation_no_value_filter_omits_predicate() -> None:
    """When value_filter is None, no value predicate is emitted."""
    sidecar = _make_sidecar()
    sql = build_history_relation_sql(sidecar, "trunk", "entity", "state", None)
    assert '"value" =' not in sql


def test_history_relation_no_order_by() -> None:
    """build_history_relation_sql carries no ORDER BY."""
    sidecar = _make_sidecar()
    sql = build_history_relation_sql(sidecar, "trunk", "entity", "state", None)
    assert "ORDER BY" not in sql


# ---------------------------------------------------------------------------
# build_membership_relation_sql
# ---------------------------------------------------------------------------


def _sidecar_with_membership() -> Sidecar:
    """Return a sidecar with a membership table."""
    return _make_sidecar(
        [
            {
                "name": "membership__journey__team_members",
                "category": "membership",
                "record_kind": "journey",
                "property": "team_members",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    {"name": "joined_sim_time", "type": "BIGINT"},
                    {"name": "left_sim_time", "type": "BIGINT"},
                    {"name": "elem__role_name", "type": "VARCHAR"},
                    {"name": "member__entity__kind", "type": "VARCHAR"},
                    {"name": "member__entity__id", "type": "VARCHAR"},
                ],
                "rows": 0,
            }
        ]
    )


def test_membership_relation_full_column_list() -> None:
    """build_membership_relation_sql includes all membership table columns."""
    sidecar = _sidecar_with_membership()
    sql = build_membership_relation_sql(sidecar, "trunk", "journey", "team_members", {})
    for col in (
        "fork_path",
        "record_id",
        "joined_sim_time",
        "elem__role_name",
        "member__entity__id",
    ):
        assert f'"{col}"' in sql


def test_membership_relation_filtered_to_fork_path() -> None:
    """build_membership_relation_sql includes fork_path predicate."""
    sidecar = _sidecar_with_membership()
    sql = build_membership_relation_sql(sidecar, "trunk", "journey", "team_members", {})
    assert "\"fork_path\" = 'trunk'" in sql


def test_membership_relation_where_predicate() -> None:
    """where_predicate adds elem__ column predicates typed by sidecar type."""
    sidecar = _sidecar_with_membership()
    sql = build_membership_relation_sql(
        sidecar, "trunk", "journey", "team_members", {"elem__role_name": "surgeon"}
    )
    assert "\"elem__role_name\" = 'surgeon'" in sql


def test_membership_relation_list_where_predicate_renders_in() -> None:
    """A list-valued where_predicate entry renders `IN`, typed per sidecar type."""
    sidecar = _sidecar_with_membership()
    sql = build_membership_relation_sql(
        sidecar,
        "trunk",
        "journey",
        "team_members",
        {"elem__role_name": ["surgeon", "anesthetist"]},
    )
    assert "\"elem__role_name\" IN ('surgeon', 'anesthetist')" in sql


def test_membership_relation_unrecognized_column_type_raises() -> None:
    """A where_predicate column whose sidecar type is unrecognized raises
    ExportError — no silent VARCHAR fallback."""
    sidecar = _make_sidecar(
        [
            {
                "name": "membership__journey__team_members",
                "category": "membership",
                "record_kind": "journey",
                "property": "team_members",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    {"name": "elem__weight", "type": "BLOB"},
                ],
                "rows": 0,
            }
        ]
    )
    with pytest.raises(ExportError, match="unrecognized SQL type"):
        build_membership_relation_sql(
            sidecar, "trunk", "journey", "team_members", {"elem__weight": "x"}
        )


def test_membership_relation_no_order_by() -> None:
    """build_membership_relation_sql carries no ORDER BY."""
    sidecar = _sidecar_with_membership()
    sql = build_membership_relation_sql(sidecar, "trunk", "journey", "team_members", {})
    assert "ORDER BY" not in sql


def test_membership_relation_missing_table_raises() -> None:
    """build_membership_relation_sql raises the locator's TableNotFoundError,
    naming the absent (owner, property) pair."""
    sidecar = _make_sidecar()
    with pytest.raises(TableNotFoundError, match=r"\(missing, prop\)"):
        build_membership_relation_sql(sidecar, "trunk", "missing", "prop", {})


def _relation_rows(
    emit_dir: Path, owner_kind: str, property_name: str
) -> list[dict[str, object]]:
    """Materialize the unfiltered membership relation, each row named by the
    located entry's columns, in (record_id, join_index) order."""
    with open_emit(emit_dir) as emit:
        columns = emit.sidecar.membership_table(owner_kind, property_name).columns
        sql = build_membership_relation_sql(
            emit.sidecar, "trunk", owner_kind, property_name, {}
        )
        rows = emit.query(sql, ())
    named = [dict(zip((c.name for c in columns), row, strict=True)) for row in rows]
    return sorted(named, key=lambda r: (str(r["record_id"]), str(r["join_index"])))


@pytest.mark.parametrize(
    ("owner_kind", "property_name", "expected"),
    [
        (QUEUE_KIND, WAITERS, SCAFFOLD_WAITERS),
        (DESK_KIND, HOLDERS, SCAFFOLD_HOLDERS),
    ],
    ids=["engine_kind_owner", "property_containing_double_underscore"],
)
def test_membership_relation_returns_the_located_tables_rows(
    tmp_path: Path,
    owner_kind: str,
    property_name: str,
    expected: Sequence[dict[str, object]],
) -> None:
    """The relation over `engine__queue.waiters` (an engine-kind owner) and
    `desk.capacity__holders` (a property containing `__`) returns each
    table's rows, the table located from its sidecar entry."""
    emit_dir = build_membership_emit(tmp_path)
    assert _relation_rows(emit_dir, owner_kind, property_name) == list(expected)


# ---------------------------------------------------------------------------
# build_orphan_key_relation_sql
# ---------------------------------------------------------------------------


def _delete(table: str, record_id: str) -> dict[str, object]:
    """A delete_rows of `table`'s `record_id` row, as an author writes it."""
    return {
        "kind": "delete_rows",
        "target": {"table": table, "where": {"record_id": record_id}},
        "amount": {"count": 1},
    }


def _dangle(column: str) -> dict[str, object]:
    """A dangle_reference of one `records__order.<column>` cell."""
    return {
        "kind": "dangle_reference",
        "target": {"table": "records__order", "columns": [column]},
        "amount": {"count": 1},
    }


def _orphan_relation(
    emit_dir: Path, kind: str, surface: Literal["record_index", "presentation_id"]
) -> tuple[str, set[tuple[object, object]]] | None:
    """The orphan-key relation of `kind` on `surface` over `emit_dir`: the key
    column's type and the `(record_id, key)` rows (UUIDs as text), or None
    when the builder composes no relation."""
    with open_emit(emit_dir) as emit:
        sql = build_orphan_key_relation_sql(emit.sidecar, kind, surface)
        if sql is None:
            return None
        described = emit.query_arrow(f"DESCRIBE {sql}", ()).to_pylist()
        rows = emit.query_arrow(sql, ()).to_pylist()
    assert [column["column_name"] for column in described] == ["record_id", surface]
    assert described[0]["column_type"] == "VARCHAR"
    key_type = described[1]["column_type"]
    assert isinstance(key_type, str)
    return key_type, {
        (row["record_id"], row[surface] if key_type != "UUID" else str(row[surface]))
        for row in rows
    }


def test_orphan_key_relation_reads_back_a_runs_keys(tmp_path: Path) -> None:
    """On the presentation variant after deleting k02 and courier r02 and
    dangling `order.customer` and `order.courier`: the record_index surface
    holds each kind's deleted record and dangle sentinel as BIGINT, the
    presentation surface their keys typed BIGINT (1002, -1) and VARCHAR
    (`CR-02`, `__dangling__0`); a kind without orphans (order) and the clean
    source compose no relation."""
    source = tmp_path / "src"
    source.mkdir()
    write_spanning_presentation(source, 1001, "CR-", 2, 1)
    out = run_corrupt(
        source,
        [
            _delete("records__customer", "k02"),
            _delete("records__courier", "r02"),
            _dangle("prop__customer"),
            _dangle("prop__courier"),
        ],
        tmp_path / "out",
        7,
    )

    assert _orphan_relation(out, "customer", "record_index") == (
        "BIGINT",
        {("k02", 1), ("__dangling__0", -1)},
    )
    assert _orphan_relation(out, "courier", "record_index") == (
        "BIGINT",
        {("r02", 1), ("__dangling__0", -1)},
    )
    assert _orphan_relation(out, "customer", "presentation_id") == (
        "BIGINT",
        {("k02", 1002), ("__dangling__0", -1)},
    )
    assert _orphan_relation(out, "courier", "presentation_id") == (
        "VARCHAR",
        {("r02", "CR-02"), ("__dangling__0", "__dangling__0")},
    )
    assert _orphan_relation(out, "order", "record_index") is None
    assert _orphan_relation(out, "order", "presentation_id") is None
    assert _orphan_relation(source, "customer", "record_index") is None
    assert _orphan_relation(source, "customer", "presentation_id") is None


def test_orphan_key_relation_types_a_uuid_key_and_omits_a_keyless_dangle(
    tmp_path: Path,
) -> None:
    """A run over the UUID variant deletes k02 and dangles `order.customer`;
    its recorded keys hand-marked on a fresh UUID source (the corrupt output
    itself declares the column VARCHAR, a pre-existing finding filed for
    control, so the cast rule's UUID branch is decided over the source): the
    presentation surface holds k02's key typed UUID and no row for the dangle,
    which recorded none; the record_index surface holds both."""
    source = tmp_path / "src"
    source.mkdir()
    write_spanning_presentation_typed(source, "UUID")
    out = run_corrupt(
        source,
        [_delete("records__customer", "k02"), _dangle("prop__customer")],
        tmp_path / "out",
        7,
    )
    recorded = json.loads((out / "base.json").read_text(encoding="utf-8"))[
        "forge_corruption"
    ][-1]["orphan_keys"]
    marked = tmp_path / "marked"
    marked.mkdir()
    write_spanning_presentation_typed(marked, "UUID")
    add_orphan_keys(marked, 0, recorded)

    assert _orphan_relation(marked, "customer", "presentation_id") == (
        "UUID",
        {("k02", "00000000-0000-4000-8000-000000000002")},
    )
    assert _orphan_relation(marked, "customer", "record_index") == (
        "BIGINT",
        {("k02", 1), ("__dangling__0", -1)},
    )

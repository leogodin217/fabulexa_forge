"""Tests for derivations.reference_resolution.

Covers:
  - build_reference_path_sql: zero-hop, single-hop, multi-hop; terminal_projection
    'record_id' and 'prop__<p>'; fan-out-free; unresolvable → NULL; invalid terminal.
  - build_membership_edge_sql over a located membership TableSpec (an emit
    written through the sidecar builder): member_kind narrowing; scalar,
    list-valued (renders IN) and BIGINT-cast where predicate; not fan-out-free;
    absent member field → ExportError; a where_predicate column whose sidecar
    type passes a naive prefix test but fails the shared anchored grammar →
    ExportError. A missing membership table is `find_membership_table`'s case.
  - Shared helpers (_collect_reference_columns, _find_all_reference_paths,
    _path_hint_to_cols): BFS, zero-hop, ambiguous path, path-hint validation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest
from _support.emit_rows import member_columns, membership_row, structural_row
from _support.sidecar_builder import EngineKindDecl, OriginDecl, TypeDecl, write_emit
from _support.sidecar_builder import identity_column as _identity_column
from _support.sidecar_builder import write_emit as _write_sidecar

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.derivations.reference_resolution import (
    REFERENCE_RESOLUTION_COLUMNS,
    _collect_reference_columns,
    _find_all_reference_paths,
    _path_hint_to_cols,
    build_membership_edge_sql,
    build_reference_path_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar

# ---------------------------------------------------------------------------
# Emit / sidecar builders
# ---------------------------------------------------------------------------


def _ddl(table: str, cols: list[dict[str, object]]) -> str:
    parts = ", ".join(f'"{c["name"]}" {c["type"]}' for c in cols)
    return f'CREATE TABLE "{table}" ({parts})'


def _table_spec(
    name: str,
    category: str,
    cols: list[dict[str, object]],
    rows: int,
    record_kind: str | None = None,
    property_name: str | None = None,
) -> dict[str, object]:
    spec: dict[str, object] = {
        "name": name,
        "category": category,
        "columns": cols,
        "rows": rows,
    }
    if record_kind is not None:
        spec["record_kind"] = record_kind
    if property_name is not None:
        spec["property"] = property_name
    return spec


def _records_prefix() -> list[dict[str, object]]:
    """The fixed 7-column records-table prefix: identity head, lifecycle
    tail, record_index (records-column taxonomy) -- shared by every
    records-category table this module builds.
    """
    return [
        _identity_column("fork_path", "VARCHAR"),
        _identity_column("record_id", "VARCHAR"),
        {"name": "created_sim_time", "type": "BIGINT"},
        {"name": "active", "type": "BOOLEAN"},
        {"name": "deactivated_at", "type": "BIGINT"},
        {"name": "last_mutation_sim_time", "type": "BIGINT"},
        _identity_column("record_index", "BIGINT"),
    ]


def _prefix_values(record_id: str, record_index: int) -> tuple[object, ...]:
    """Row values for `_records_prefix()` (fixed lifecycle constants,
    fork_path='trunk')."""
    return ("trunk", record_id, 10, True, None, 10, record_index)


def _build_emit(
    tmp_path: Path,
    tables: list[dict[str, object]],
    table_rows: dict[str, list[tuple[Any, ...]]],
    col_specs: dict[str, list[dict[str, object]]],
    schema_valid: bool = True,
) -> Path:
    """Build a minimal emit with the given tables, rows, and sidecar."""
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    for tspec in tables:
        tname = str(tspec["name"])
        cols = col_specs[tname]
        conn.execute(_ddl(tname, cols))
        for row in table_rows.get(tname, []):
            placeholders = ", ".join("?" for _ in row)
            conn.execute(f'INSERT INTO "{tname}" VALUES ({placeholders})', list(row))
    conn.close()

    _write_sidecar(
        tmp_path,
        tables=tables,
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
        schema_valid=schema_valid,
    )
    return tmp_path


# ---------------------------------------------------------------------------
# REFERENCE_RESOLUTION_COLUMNS constant
# ---------------------------------------------------------------------------


def test_reference_resolution_columns_constant() -> None:
    """REFERENCE_RESOLUTION_COLUMNS is the canonical two-element tuple."""
    assert REFERENCE_RESOLUTION_COLUMNS == ("record_id", "resolved")


# ---------------------------------------------------------------------------
# _collect_reference_columns
# ---------------------------------------------------------------------------


def test_collect_reference_columns_empty(tmp_path: Path) -> None:
    """Returns empty dict when no prop__ columns have references."""
    cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__name", "type": "VARCHAR"},
    ]
    tables = [_table_spec("records__item", "records", cols, 0, "item")]
    emit_dir = _build_emit(tmp_path, tables, {}, {"records__item": cols})
    with open_emit(emit_dir) as emit:
        result = _collect_reference_columns(emit.sidecar)
    assert result == {}


def test_collect_reference_columns_finds_ref_col(tmp_path: Path) -> None:
    """Finds prop__ column annotated with references."""
    cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__owner_id", "type": "VARCHAR", "references": "owner"},
        _identity_column("ref_index__owner_id", "BIGINT"),
    ]
    tables = [_table_spec("records__item", "records", cols, 0, "item")]
    emit_dir = _build_emit(tmp_path, tables, {}, {"records__item": cols})
    with open_emit(emit_dir) as emit:
        result = _collect_reference_columns(emit.sidecar)
    assert "item" in result
    assert result["item"][0].name == "prop__owner_id"
    assert result["item"][0].references == "owner"


# ---------------------------------------------------------------------------
# _find_all_reference_paths
# ---------------------------------------------------------------------------


def test_find_paths_zero_hop_same_kind() -> None:
    """Same from_kind and to_kind returns a single empty-list path."""
    paths = _find_all_reference_paths("item", "item", {})
    assert paths == [[]]


def test_find_paths_no_path_returns_empty() -> None:
    """No path from_kind to to_kind returns empty list."""
    paths = _find_all_reference_paths("item", "owner", {})
    assert paths == []


def test_find_paths_single_hop(tmp_path: Path) -> None:
    """Single hop from item to owner via prop__owner_id."""
    cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__owner_id", "type": "VARCHAR", "references": "owner"},
        _identity_column("ref_index__owner_id", "BIGINT"),
    ]
    tables = [_table_spec("records__item", "records", cols, 0, "item")]
    emit_dir = _build_emit(tmp_path, tables, {}, {"records__item": cols})
    with open_emit(emit_dir) as emit:
        ref_map = _collect_reference_columns(emit.sidecar)
    paths = _find_all_reference_paths("item", "owner", ref_map)
    assert len(paths) == 1
    assert len(paths[0]) == 1
    assert paths[0][0].name == "prop__owner_id"


def test_find_paths_multi_hop(tmp_path: Path) -> None:
    """Multi-hop: item → dept → org."""
    item_cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__dept_id", "type": "VARCHAR", "references": "dept"},
        _identity_column("ref_index__dept_id", "BIGINT"),
    ]
    dept_cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__org_id", "type": "VARCHAR", "references": "org"},
        _identity_column("ref_index__org_id", "BIGINT"),
    ]
    tables = [
        _table_spec("records__item", "records", item_cols, 0, "item"),
        _table_spec("records__dept", "records", dept_cols, 0, "dept"),
    ]
    col_specs = {"records__item": item_cols, "records__dept": dept_cols}
    emit_dir = _build_emit(tmp_path, tables, {}, col_specs)
    with open_emit(emit_dir) as emit:
        ref_map = _collect_reference_columns(emit.sidecar)
    paths = _find_all_reference_paths("item", "org", ref_map)
    assert len(paths) == 1
    assert [c.name for c in paths[0]] == ["prop__dept_id", "prop__org_id"]


# ---------------------------------------------------------------------------
# _path_hint_to_cols
# ---------------------------------------------------------------------------


def test_path_hint_to_cols_valid(tmp_path: Path) -> None:
    """Valid path hint resolves to ordered ColumnSpec list."""
    cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__owner_id", "type": "VARCHAR", "references": "owner"},
        _identity_column("ref_index__owner_id", "BIGINT"),
    ]
    tables = [_table_spec("records__item", "records", cols, 0, "item")]
    emit_dir = _build_emit(tmp_path, tables, {}, {"records__item": cols})
    with open_emit(emit_dir) as emit:
        hops = _path_hint_to_cols(
            ["prop__owner_id"], "item", emit.sidecar, "test_table.test_col"
        )
    assert len(hops) == 1
    assert hops[0].name == "prop__owner_id"
    assert hops[0].references == "owner"


def test_path_hint_to_cols_invalid_col_raises(tmp_path: Path) -> None:
    """Non-references column in hint raises ExportError."""
    cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__name", "type": "VARCHAR"},
    ]
    tables = [_table_spec("records__item", "records", cols, 0, "item")]
    emit_dir = _build_emit(tmp_path, tables, {}, {"records__item": cols})
    with open_emit(emit_dir) as emit:
        with pytest.raises(ExportError, match="not a references column"):
            _path_hint_to_cols(["prop__name"], "item", emit.sidecar, "dim_foo.col_bar")


# ---------------------------------------------------------------------------
# build_reference_path_sql — zero-hop
# ---------------------------------------------------------------------------


def test_build_reference_path_sql_zero_hop_record_id(tmp_path: Path) -> None:
    """Zero-hop (empty hops) with terminal_projection='record_id' returns anchor record_ids."""
    cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__name", "type": "VARCHAR"},
    ]
    tables = [_table_spec("records__item", "records", cols, 1, "item")]
    rows = [(*_prefix_values("i001", 0), "Alpha")]
    emit_dir = _build_emit(
        tmp_path, tables, {"records__item": rows}, {"records__item": cols}
    )
    with open_emit(emit_dir) as emit:
        sql = build_reference_path_sql(
            sidecar=emit.sidecar,
            fork_path="trunk",
            anchor_kind="item",
            hop_columns=[],
            terminal_projection="record_id",
        )
        result = emit.query(sql, ())
    assert result == [("i001", "i001")]


def test_build_reference_path_sql_zero_hop_prop(tmp_path: Path) -> None:
    """Zero-hop with terminal_projection='prop__name' returns prop value as resolved."""
    cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__name", "type": "VARCHAR"},
    ]
    tables = [_table_spec("records__item", "records", cols, 1, "item")]
    rows = [(*_prefix_values("i001", 0), "Alpha")]
    emit_dir = _build_emit(
        tmp_path, tables, {"records__item": rows}, {"records__item": cols}
    )
    with open_emit(emit_dir) as emit:
        sql = build_reference_path_sql(
            sidecar=emit.sidecar,
            fork_path="trunk",
            anchor_kind="item",
            hop_columns=[],
            terminal_projection="prop__name",
        )
        result = emit.query(sql, ())
    assert result == [("i001", "Alpha")]


# ---------------------------------------------------------------------------
# build_reference_path_sql — single-hop
# ---------------------------------------------------------------------------


def test_build_reference_path_sql_single_hop_fan_out_free(tmp_path: Path) -> None:
    """Single-hop resolves to the target record_id; each anchor has at most one resolved."""
    item_cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__owner_id", "type": "VARCHAR", "references": "owner"},
        _identity_column("ref_index__owner_id", "BIGINT"),
    ]
    owner_cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__name", "type": "VARCHAR"},
    ]
    tables = [
        _table_spec("records__item", "records", item_cols, 2, "item"),
        _table_spec("records__owner", "records", owner_cols, 2, "owner"),
    ]
    item_rows = [
        (
            *_prefix_values("i001", 0),
            "o001",
            0,
        ),  # ref_index__owner_id = o001's record_index
        (*_prefix_values("i002", 1), None, None),  # unresolvable → NULL-together
    ]
    owner_rows = [
        (*_prefix_values("o001", 0), "Alice"),
    ]
    emit_dir = _build_emit(
        tmp_path,
        tables,
        {"records__item": item_rows, "records__owner": owner_rows},
        {"records__item": item_cols, "records__owner": owner_cols},
    )
    with open_emit(emit_dir) as emit:
        ref_map = _collect_reference_columns(emit.sidecar)
        hops = _find_all_reference_paths("item", "owner", ref_map)[0]
        sql = build_reference_path_sql(
            sidecar=emit.sidecar,
            fork_path="trunk",
            anchor_kind="item",
            hop_columns=hops,
            terminal_projection="record_id",
        )
        result = dict(emit.query(sql, ()))
    # i001 → o001; i002 → NULL (unresolvable)
    assert result["i001"] == "o001"
    assert result["i002"] is None


# ---------------------------------------------------------------------------
# build_reference_path_sql — multi-hop
# ---------------------------------------------------------------------------


def test_build_reference_path_sql_multi_hop(tmp_path: Path) -> None:
    """Multi-hop chain resolves through intermediate records."""
    item_cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__dept_id", "type": "VARCHAR", "references": "dept"},
        _identity_column("ref_index__dept_id", "BIGINT"),
    ]
    dept_cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__org_id", "type": "VARCHAR", "references": "org"},
        _identity_column("ref_index__org_id", "BIGINT"),
    ]
    org_cols: list[dict[str, object]] = [
        *_records_prefix(),
        {"name": "prop__name", "type": "VARCHAR"},
    ]
    tables = [
        _table_spec("records__item", "records", item_cols, 1, "item"),
        _table_spec("records__dept", "records", dept_cols, 1, "dept"),
        _table_spec("records__org", "records", org_cols, 1, "org"),
    ]
    emit_dir = _build_emit(
        tmp_path,
        tables,
        {
            # d001's record_index is 0; org001's record_index is 0
            "records__item": [(*_prefix_values("i001", 0), "d001", 0)],
            "records__dept": [(*_prefix_values("d001", 0), "org001", 0)],
            "records__org": [(*_prefix_values("org001", 0), "Acme")],
        },
        {
            "records__item": item_cols,
            "records__dept": dept_cols,
            "records__org": org_cols,
        },
    )
    with open_emit(emit_dir) as emit:
        ref_map = _collect_reference_columns(emit.sidecar)
        hops = _find_all_reference_paths("item", "org", ref_map)[0]
        sql = build_reference_path_sql(
            sidecar=emit.sidecar,
            fork_path="trunk",
            anchor_kind="item",
            hop_columns=hops,
            terminal_projection="record_id",
        )
        result = emit.query(sql, ())
    assert result == [("i001", "org001")]


def test_build_reference_path_sql_invalid_terminal_raises() -> None:
    """Invalid terminal_projection raises ExportError at build time."""
    # We don't need a full sidecar — the error fires before any sidecar access
    with pytest.raises(ExportError, match="terminal_projection"):
        build_reference_path_sql(
            sidecar=None,  # type: ignore[arg-type]
            fork_path="trunk",
            anchor_kind="item",
            hop_columns=[],
            terminal_projection="bad_column",
        )


# ---------------------------------------------------------------------------
# build_membership_edge_sql
# ---------------------------------------------------------------------------

_TEAM_MEMBERS = "membership__engine__team__members"


def _write_team_emit(dest: Path, members: list[dict[str, object]]) -> None:
    """An emit whose engine kind `engine__team` owns the collection `members`
    (reference field `player` over `person` and `other`; element columns
    `elem__role` VARCHAR and `elem__rank` BIGINT), holding `members` for team
    t01 — each a (join_index-ordered) mapping of the element columns."""
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=(
            TypeDecl(name="person", role="dimension", origins=listed),
            TypeDecl(name="other", role="dimension", origins=listed),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__team",
                role="dimension",
                description="A team of players",
                columns=(),
                element_columns={
                    "members": (
                        *member_columns("player", ("other", "person")),
                        {"name": "elem__role", "type": "VARCHAR"},
                        {"name": "elem__rank", "type": "BIGINT"},
                    )
                },
            ),
        ),
        rows={
            "records__person": [
                structural_row(f"p00{n}", n - 1, 0, 0, "listed", None)
                for n in (1, 2, 3)
            ],
            "records__other": [structural_row("z001", 0, 0, 0, "listed", None)],
            "records__engine__team": [structural_row("t01", 0, 0, 0, "engine", None)],
            _TEAM_MEMBERS: [
                membership_row("t01", 0, None, join_index, elements)
                for join_index, elements in enumerate(members)
            ],
        },
    )


def _member(kind: str, record_id: str, role: str, rank: int) -> dict[str, object]:
    """One `members` element: the player reference, role and rank."""
    return {
        "member__player__kind": kind,
        "member__player__id": record_id,
        "elem__role": role,
        "elem__rank": rank,
    }


def _team_edge(
    tmp_path: Path,
    members: list[dict[str, object]],
    where_predicate: dict[str, str | list[str]],
) -> tuple[str, list[tuple[Any, ...]]]:
    """Build the `player` edge to `person` over the team emit under
    `where_predicate`; return its SQL and its rows."""
    _write_team_emit(tmp_path, members)
    with open_emit(tmp_path) as emit:
        sql = build_membership_edge_sql(
            fork_path="trunk",
            membership=emit.sidecar.table(_TEAM_MEMBERS),
            member_field="player",
            member_kind="person",
            where_predicate=where_predicate,
        )
        return sql, emit.query(sql, ())


def test_build_membership_edge_sql_narrows_by_kind(tmp_path: Path) -> None:
    """Narrows to member__player__kind = member_kind; excludes other kinds."""
    _, result = _team_edge(
        tmp_path,
        [_member("person", "p001", "lead", 1), _member("other", "z001", "member", 2)],
        {},
    )
    assert result == [("t01", "p001")]


def test_build_membership_edge_sql_with_where_predicate(tmp_path: Path) -> None:
    """A scalar where_predicate filters elem__ columns further."""
    _, result = _team_edge(
        tmp_path,
        [_member("person", "p001", "lead", 1), _member("person", "p002", "member", 2)],
        {"elem__role": "lead"},
    )
    assert result == [("t01", "p001")]


def test_build_membership_edge_sql_list_where_predicate_renders_in(
    tmp_path: Path,
) -> None:
    """A list-valued where_predicate entry renders `IN` and admits every listed
    alternative — while excluding a role not in the list."""
    sql, result = _team_edge(
        tmp_path,
        [
            _member("person", "p001", "lead", 1),
            _member("person", "p002", "member", 2),
            _member("person", "p003", "observer", 3),
        ],
        {"elem__role": ["lead", "member"]},
    )
    assert "\"elem__role\" IN ('lead', 'member')" in sql
    assert set(result) == {("t01", "p001"), ("t01", "p002")}


def test_build_membership_edge_sql_prefix_passing_type_refused() -> None:
    """A where_predicate column whose sidecar type passes a naive `DECIMAL(`
    prefix test but fails the shared anchored grammar is refused — the
    consolidation onto the authority closes the prefix-match hole the deleted
    fork carried. Building the SQL raises before any query executes, so this
    is a bare Sidecar (no emit/DuckDB DDL, which the malicious type string
    would break anyway)."""
    mem_cols: list[dict[str, object]] = [
        _identity_column("fork_path", "VARCHAR"),
        _identity_column("record_id", "VARCHAR"),
        {
            "name": "elem__weird",
            "type": "DECIMAL(10,2)) FROM read_csv('/etc/passwd') --",
        },
        {"name": "member__person__id", "type": "VARCHAR"},
        {"name": "member__person__kind", "type": "VARCHAR"},
    ]
    sidecar = Sidecar.from_raw(
        {
            "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
            "branches": [{"fork_path": "trunk", "parent": None, "slice_at": 0}],
            "tables": [
                _table_spec(
                    "membership__team__members",
                    "membership",
                    mem_cols,
                    0,
                    property_name="members",
                ),
            ],
            "types": {},
            "lifecycles": {},
            "engine_kinds": {},
        }
    )
    with pytest.raises(ExportError, match="unrecognized SQL type"):
        build_membership_edge_sql(
            fork_path="trunk",
            membership=sidecar.table("membership__team__members"),
            member_field="person",
            member_kind="person",
            where_predicate={"elem__weird": "1"},
        )


def test_build_membership_edge_sql_bigint_where_predicate_cast(tmp_path: Path) -> None:
    """A BIGINT elem__ where_predicate value renders as a CAST and filters rows."""
    sql, result = _team_edge(
        tmp_path,
        [_member("person", "p001", "lead", 1), _member("person", "p002", "lead", 2)],
        {"elem__rank": "1"},
    )
    assert "CAST('1' AS BIGINT)" in sql
    assert result == [("t01", "p001")]


def test_build_membership_edge_sql_not_fan_out_free(tmp_path: Path) -> None:
    """Without a narrowing where, multiple members per owner fan out the result."""
    _, result = _team_edge(
        tmp_path,
        [_member("person", "p001", "lead", 1), _member("person", "p002", "member", 2)],
        {},
    )
    assert sorted(result) == [("t01", "p001"), ("t01", "p002")]


def test_build_membership_edge_sql_bad_member_field(tmp_path: Path) -> None:
    """A member_field with no member__<f>__id on the entry raises ExportError."""
    _write_team_emit(tmp_path, [_member("person", "p001", "lead", 1)])
    with open_emit(tmp_path) as emit:
        membership = emit.sidecar.table(_TEAM_MEMBERS)
    with pytest.raises(
        ExportError, match=f"'member__nonexistent__id' not found on '{_TEAM_MEMBERS}'"
    ):
        build_membership_edge_sql(
            fork_path="trunk",
            membership=membership,
            member_field="nonexistent",
            member_kind="person",
            where_predicate={},
        )

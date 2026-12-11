"""Tests for derivations.reference_resolution.

Covers:
  - build_reference_graph: one hop per fixed reference column, one per declared
    target kind of an any-kind column (none for an empty `references_kinds`),
    built from the sidecar alone (no `run.duckdb`).
  - find_reference_paths: zero-hop for equal kinds; every non-cyclic path in
    breadth-first order, paths differing by column or by target kind.
  - resolve_path_hint: the accepted and refused entry forms (bare fixed and
    any-kind names, `{column, kind}` hops, the destination check).
  - build_reference_path_sql: zero-hop ('record_id' and 'prop__<p>'
    terminals); an any-kind hop resolving only where `ref_kind__` matches;
    one row per anchor over a multi-hop any-kind path; invalid terminal.
  - build_membership_edge_sql over a located membership TableSpec (an emit
    written through the sidecar builder): member_kind narrowing; scalar,
    list-valued (renders IN) and BIGINT-cast where predicate; not fan-out-free;
    absent member field → ExportError; a where_predicate column whose sidecar
    type passes a naive prefix test but fails the shared anchored grammar →
    ExportError. A missing membership table is `find_membership_table`'s case.
  - column_target_kinds: a fixed reference's one kind, an any-kind
    reference's `references_kinds` (empty included), a member id column's
    `member__<f>__kind` list, None for any other column, from the sidecar
    alone; an absent table raises TableNotFoundError.

The graph emit (`_write_graph_emit`) declares `customer` (dimension type:
`name`, and a fixed reference `favourite` to `order`), `order` (fact type:
fixed references `customer` and `billed`, both to `customer`) and the engine
kind `engine__decision` (any-kind `subject` over `customer` / `order`, and
any-kind `idle` whose `references_kinds` is empty). Record ids are unique only
within a kind, and the emit uses that: customer r01 and order r01 share an id.
Rows: customer r01 (Alice), r02 (Bob); order r01 (customer r02, billed r01);
decision x01 (subject customer r01), x02 (subject order r01), x03 (no subject).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from _support.emit_rows import member_columns, membership_row, structural_row
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.sidecar_builder import identity_column as _identity_column

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.config.models import PathHop
from fabulexa_forge.derivations.reference_resolution import (
    REFERENCE_RESOLUTION_COLUMNS,
    build_membership_edge_sql,
    build_reference_graph,
    build_reference_path_sql,
    column_target_kinds,
    find_reference_paths,
    resolve_path_hint,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.sidecar import Sidecar

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from fabulexa_forge.derivations.reference_resolution import (
        HopHint,
        ReferenceHop,
    )

# ---------------------------------------------------------------------------
# The graph emit
# ---------------------------------------------------------------------------

_LISTED = (OriginDecl("listed", "listed"),)
_DECISION = "engine__decision"
_LABEL = "fact_decision.customer_key"


def _fixed(name: str, target: str) -> tuple[dict[str, object], dict[str, object]]:
    """A constant, untracked fixed reference's `prop__` / `ref_index__` pair."""
    return reference_columns(
        name, target, history_tracked=False, temporal_class="constant"
    )


def _any_kind(
    name: str, kinds: tuple[str, ...]
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    """A constant, untracked any-kind reference's three columns."""
    return any_kind_reference_columns(
        name, kinds, history_tracked=False, temporal_class="constant"
    )


def _row(
    record_id: str, record_index: int, origin: str, **values: object
) -> dict[str, object]:
    """One active row created and last mutated at 0."""
    return {**structural_row(record_id, record_index, 0, 0, origin, None), **values}


def _fixed_value(name: str, target: tuple[str, int] | None) -> dict[str, object]:
    """A fixed reference's values; `target` is (record_id, record_index)."""
    record_id, index = target if target is not None else (None, None)
    return {f"prop__{name}": record_id, f"ref_index__{name}": index}


def _any_kind_value(
    name: str, target: tuple[str, str, int] | None
) -> dict[str, object]:
    """An any-kind reference's values; `target` is (kind, record_id, record_index)."""
    kind, record_id, index = target if target is not None else (None, None, None)
    return {
        f"prop__{name}": record_id,
        f"ref_kind__{name}": kind,
        f"ref_index__{name}": index,
    }


def _write_graph_emit(dest: Path) -> None:
    """Write the graph emit (see the module docstring) to `dest`."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="customer",
                role="dimension",
                origins=_LISTED,
                properties=(
                    prop_column(
                        "prop__name",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                    *_fixed("favourite", "order"),
                ),
            ),
            TypeDecl(
                name="order",
                role="fact",
                origins=_LISTED,
                properties=(
                    *_fixed("customer", "customer"),
                    *_fixed("billed", "customer"),
                ),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name=_DECISION,
                role="fact",
                description="A decision about a customer or an order",
                columns=(
                    *_any_kind("subject", ("customer", "order")),
                    *_any_kind("idle", ()),
                ),
            ),
        ),
        rows={
            "records__customer": [
                _row(
                    record_id,
                    index,
                    "listed",
                    prop__name=name,
                    **_fixed_value("favourite", None),
                )
                for index, (record_id, name) in enumerate(
                    (("r01", "Alice"), ("r02", "Bob"))
                )
            ],
            "records__order": [
                _row(
                    "r01",
                    0,
                    "listed",
                    **_fixed_value("customer", ("r02", 1)),
                    **_fixed_value("billed", ("r01", 0)),
                ),
            ],
            f"records__{_DECISION}": [
                _row(
                    record_id,
                    index,
                    "engine",
                    **_any_kind_value("subject", subject),
                    **_any_kind_value("idle", None),
                )
                for record_id, index, subject in (
                    ("x01", 0, ("customer", "r01", 0)),
                    ("x02", 1, ("order", "r01", 0)),
                    ("x03", 2, None),
                )
            ],
        },
    )


def _shape(hops: Sequence[ReferenceHop]) -> list[tuple[str, str, str, str | None]]:
    """Each hop as (source_kind, column name, target_kind, kind_column)."""
    return [
        (hop.source_kind, hop.column.name, hop.target_kind, hop.kind_column)
        for hop in hops
    ]


_SUBJECT_TO_CUSTOMER = (_DECISION, "prop__subject", "customer", "ref_kind__subject")
_SUBJECT_TO_ORDER = (_DECISION, "prop__subject", "order", "ref_kind__subject")
_ORDER_CUSTOMER = ("order", "prop__customer", "customer", None)
_ORDER_BILLED = ("order", "prop__billed", "customer", None)
_CUSTOMER_FAVOURITE = ("customer", "prop__favourite", "order", None)


@pytest.fixture
def graph_emit(tmp_path: Path) -> Path:
    """The graph emit's directory."""
    _write_graph_emit(tmp_path)
    return tmp_path


@pytest.fixture
def graph_sidecar(graph_emit: Path) -> Sidecar:
    """The graph emit's sidecar."""
    with open_emit(graph_emit) as emit:
        return emit.sidecar


# ---------------------------------------------------------------------------
# REFERENCE_RESOLUTION_COLUMNS constant
# ---------------------------------------------------------------------------


def test_reference_resolution_columns_constant() -> None:
    """REFERENCE_RESOLUTION_COLUMNS is the canonical two-element tuple."""
    assert REFERENCE_RESOLUTION_COLUMNS == ("record_id", "resolved")


# ---------------------------------------------------------------------------
# build_reference_graph
# ---------------------------------------------------------------------------


def test_build_reference_graph_hops_from_declarations_alone(graph_emit: Path) -> None:
    """One hop per fixed reference column; one per listed kind of an any-kind
    column, in `references_kinds` order; none for the empty `idle`. Built from
    a sidecar whose `run.duckdb` is gone — the graph never reads data."""
    (graph_emit / "run.duckdb").unlink()
    sidecar = Sidecar.from_raw(
        json.loads((graph_emit / "base.json").read_text(encoding="utf-8"))
    )

    graph = build_reference_graph(sidecar)

    assert {kind: _shape(hops) for kind, hops in graph.items()} == {
        "customer": [_CUSTOMER_FAVOURITE],
        "order": [_ORDER_CUSTOMER, _ORDER_BILLED],
        _DECISION: [_SUBJECT_TO_CUSTOMER, _SUBJECT_TO_ORDER],
    }


# ---------------------------------------------------------------------------
# find_reference_paths
# ---------------------------------------------------------------------------


def test_find_reference_paths_zero_hop_for_equal_kinds(graph_sidecar: Sidecar) -> None:
    """Equal kinds give the one empty path."""
    graph = build_reference_graph(graph_sidecar)
    assert find_reference_paths("order", "order", graph) == [()]


def test_find_reference_paths_every_path_breadth_first(graph_sidecar: Sidecar) -> None:
    """Every path to `customer`, shortest first: the same any-kind column
    differing by target kind, then two paths through `order` differing by
    column. The `customer` -> `order` -> `customer` cycle is never walked."""
    graph = build_reference_graph(graph_sidecar)

    paths = find_reference_paths(_DECISION, "customer", graph)

    assert [_shape(path) for path in paths] == [
        [_SUBJECT_TO_CUSTOMER],
        [_SUBJECT_TO_ORDER, _ORDER_CUSTOMER],
        [_SUBJECT_TO_ORDER, _ORDER_BILLED],
    ]


def test_find_reference_paths_none_over_a_cycle(graph_sidecar: Sidecar) -> None:
    """An unreachable kind gives no path; the `customer` <-> `order` cycle
    terminates because a kind is visited at most once per path."""
    graph = build_reference_graph(graph_sidecar)
    assert find_reference_paths("customer", _DECISION, graph) == []


# ---------------------------------------------------------------------------
# resolve_path_hint
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "from_kind,hint,destination,expected",
    [
        pytest.param(
            "order", ["prop__customer"], "customer", [_ORDER_CUSTOMER], id="fixed"
        ),
        pytest.param(
            _DECISION,
            ["prop__subject"],
            "customer",
            [_SUBJECT_TO_CUSTOMER],
            id="any_kind_last_takes_destination",
        ),
        pytest.param(
            _DECISION,
            [PathHop(column="prop__subject", kind="order"), "prop__customer"],
            "customer",
            [_SUBJECT_TO_ORDER, _ORDER_CUSTOMER],
            id="path_hop_then_fixed",
        ),
        pytest.param(
            _DECISION,
            [PathHop(column="prop__subject", kind="customer")],
            None,
            [_SUBJECT_TO_CUSTOMER],
            id="path_hop_member_path",
        ),
    ],
)
def test_resolve_path_hint_accepts(
    graph_sidecar: Sidecar,
    from_kind: str,
    hint: list[str | HopHint],
    destination: str | None,
    expected: list[tuple[str, str, str, str | None]],
) -> None:
    """A bare fixed name hops to its `references`; a bare any-kind name as the
    last entry hops to the destination; a `{column, kind}` hop names its
    target, with or without a destination."""
    hops = resolve_path_hint(hint, from_kind, destination, graph_sidecar, _LABEL)
    assert _shape(hops) == expected


@pytest.mark.parametrize(
    "from_kind,hint,destination,reason",
    [
        pytest.param(
            "customer",
            ["prop__name"],
            "order",
            "'prop__name' is not a reference column on kind 'customer'",
            id="not_a_reference",
        ),
        pytest.param(
            "ghost",
            ["prop__customer"],
            "customer",
            "kind 'ghost' has no records table",
            id="kind_without_records_table",
        ),
        pytest.param(
            _DECISION,
            ["prop__subject"],
            _DECISION,
            "destination kind 'engine__decision' is not in 'prop__subject'"
            " references_kinds",
            id="any_kind_destination_not_declared",
        ),
        pytest.param(
            _DECISION,
            ["prop__subject", "prop__customer"],
            "customer",
            "any-kind reference 'prop__subject' given as a bare name",
            id="any_kind_bare_not_last",
        ),
        pytest.param(
            _DECISION,
            ["prop__subject"],
            None,
            "any-kind reference 'prop__subject' given as a bare name",
            id="any_kind_bare_member_path",
        ),
        pytest.param(
            "order",
            [PathHop(column="prop__customer", kind="customer")],
            "customer",
            "'prop__customer' is a fixed reference to 'customer'",
            id="path_hop_on_fixed",
        ),
        pytest.param(
            _DECISION,
            [PathHop(column="prop__subject", kind=_DECISION)],
            None,
            "hop kind 'engine__decision' is not in 'prop__subject' references_kinds",
            id="path_hop_kind_not_declared",
        ),
        pytest.param(
            "order",
            ["prop__customer"],
            "order",
            "the path ends on kind 'customer', not the destination kind 'order'",
            id="wrong_terminal_kind",
        ),
    ],
)
def test_resolve_path_hint_refuses(
    graph_sidecar: Sidecar,
    from_kind: str,
    hint: list[str | HopHint],
    destination: str | None,
    reason: str,
) -> None:
    """Each refusal takes the `no reference path for '<label>': <reason>` form."""
    with pytest.raises(ExportError) as excinfo:
        resolve_path_hint(hint, from_kind, destination, graph_sidecar, _LABEL)
    assert str(excinfo.value).startswith(f"no reference path for '{_LABEL}': {reason}")


# ---------------------------------------------------------------------------
# build_reference_path_sql
# ---------------------------------------------------------------------------


def _resolved(
    emit_dir: Path,
    anchor_kind: str,
    hint: Sequence[str | HopHint],
    destination: str,
    terminal: str,
) -> list[tuple[Any, ...]]:
    """The reference-path relation's rows over `hint`'s hops, by record_id."""
    with open_emit(emit_dir) as emit:
        hops = resolve_path_hint(hint, anchor_kind, destination, emit.sidecar, _LABEL)
        sql = build_reference_path_sql("trunk", anchor_kind, hops, terminal)
        return sorted(emit.query(sql, ()))


@pytest.mark.parametrize(
    "terminal,expected",
    [
        pytest.param("record_id", [("r01", "r01"), ("r02", "r02")], id="record_id"),
        pytest.param("prop__name", [("r01", "Alice"), ("r02", "Bob")], id="prop"),
    ],
)
def test_build_reference_path_sql_zero_hop(
    graph_emit: Path, terminal: str, expected: list[tuple[str, str]]
) -> None:
    """Zero hops project the terminal off the anchor's own row."""
    assert _resolved(graph_emit, "customer", [], "customer", terminal) == expected


def test_build_reference_path_sql_any_kind_hop_matches_kind(graph_emit: Path) -> None:
    """The `subject` -> `customer` hop resolves only where `ref_kind__subject`
    is `customer`: x02 names order r01, whose id customer r01 shares, and
    resolves NULL, as does x03 with no subject."""
    assert _resolved(
        graph_emit, _DECISION, ["prop__subject"], "customer", "record_id"
    ) == [
        ("x01", "r01"),
        ("x02", None),
        ("x03", None),
    ]


def test_build_reference_path_sql_multi_hop_one_row_per_anchor(
    graph_emit: Path,
) -> None:
    """Over `subject` -> `order`, `customer`, each decision gives exactly one
    row: x02 reaches Bob through order r01; x01 names customer r01, whose id
    order r01 shares, and resolves NULL, as does x03."""
    hint: list[str | HopHint] = [
        PathHop(column="prop__subject", kind="order"),
        "prop__customer",
    ]
    assert _resolved(graph_emit, _DECISION, hint, "customer", "prop__name") == [
        ("x01", None),
        ("x02", "Bob"),
        ("x03", None),
    ]


def test_build_reference_path_sql_invalid_terminal_raises() -> None:
    """An invalid terminal_projection raises before any SQL is built."""
    with pytest.raises(ExportError, match="terminal_projection"):
        build_reference_path_sql("trunk", "customer", (), "bad_column")


# ---------------------------------------------------------------------------
# build_membership_edge_sql
# ---------------------------------------------------------------------------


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
            "branches": [
                {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0}
            ],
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


# ---------------------------------------------------------------------------
# column_target_kinds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("table_name", "column_name", "expected"),
    [
        ("records__customer", "prop__favourite", ("order",)),
        (f"records__{_DECISION}", "prop__subject", ("customer", "order")),
        (f"records__{_DECISION}", "prop__idle", ()),
        ("records__customer", "record_id", None),
        ("records__customer", "prop__name", None),
    ],
)
def test_column_target_kinds_records_columns(
    graph_sidecar: Sidecar,
    table_name: str,
    column_name: str,
    expected: tuple[str, ...] | None,
) -> None:
    """A fixed reference's one kind; an any-kind reference's `references_kinds`
    in order, the empty list included; None for a non-referencing column."""
    assert column_target_kinds(graph_sidecar, table_name, column_name) == expected


def test_column_target_kinds_absent_column_is_none(graph_sidecar: Sidecar) -> None:
    """Claim 9: a column the table does not carry is not a referencing column."""
    assert (
        column_target_kinds(graph_sidecar, "records__customer", "prop__nowhere") is None
    )


def test_column_target_kinds_reads_no_data(graph_emit: Path) -> None:
    """Answered from a sidecar whose `run.duckdb` is gone."""
    (graph_emit / "run.duckdb").unlink()
    sidecar = Sidecar.from_raw(
        json.loads((graph_emit / "base.json").read_text(encoding="utf-8"))
    )

    assert column_target_kinds(sidecar, f"records__{_DECISION}", "prop__subject") == (
        "customer",
        "order",
    )


def test_column_target_kinds_member_id_column(tmp_path: Path) -> None:
    """A membership `member__<f>__id` takes its `member__<f>__kind` sibling's
    `references_kinds`; an element column is not a referencing column."""
    _write_team_emit(tmp_path, [_member("person", "p001", "lead", 1)])
    with open_emit(tmp_path) as emit:
        sidecar = emit.sidecar

    assert column_target_kinds(sidecar, _TEAM_MEMBERS, "member__player__id") == (
        "other",
        "person",
    )
    assert column_target_kinds(sidecar, _TEAM_MEMBERS, "elem__role") is None


def test_column_target_kinds_absent_table_raises(graph_sidecar: Sidecar) -> None:
    """An absent table raises TableNotFoundError."""
    with pytest.raises(TableNotFoundError, match="records__nowhere"):
        column_target_kinds(graph_sidecar, "records__nowhere", "prop__subject")

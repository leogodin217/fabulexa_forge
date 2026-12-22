"""Tests for derivations.reference_resolution.

Covers:
  - build_reference_graph: one hop per fixed reference column, one per declared
    target kind of an any-kind column (none for an empty `references_kinds`),
    built from the sidecar alone (no `run.duckdb`).
  - find_reference_paths: zero-hop for equal kinds; every non-cyclic path in
    breadth-first order, paths differing by column or by target kind.
  - resolve_path_hint: the accepted and refused entry forms (bare fixed and
    any-kind names, `{column, kind}` hops, the destination check).
  - resolve_value_path: the property's own hop first, then the search from the
    kind it lands on (a self-reference is one hop, over the driver-zone
    world's `mentor`); an any-kind property lands on a listed destination; a
    hint resolves the whole chain and starts at the property's column; each
    refusal.
  - build_reference_path_sql: zero-hop ('record_id' and 'prop__<p>'
    terminals); an any-kind hop resolving only where `ref_kind__` matches;
    one row per anchor over a multi-hop any-kind path; invalid terminal. Over
    repeated record_ids (copies inserted after the emit is written): per
    anchor row, each copy's own first hop; per record_id, the least next-hop
    id; a duplicated hop target adds no row; a lookup terminal reads the least
    of conflicting copies (NULL last); zero hops per row and per record_id.
    A record_id terminal's `resolved_index` is the cell beside the last
    reference on the row holding it (the anchor's for one hop, each copy its
    own per anchor row, the last hop row's for two hops), and
    `resolved_exists` is TRUE on a live target, FALSE on a dangle, a deleted
    target and an any-kind cell naming another kind.
  - build_membership_edge_sql over a located membership TableSpec (an emit
    written through the sidecar builder): member_kind narrowing; scalar,
    list-valued (renders IN) and BIGINT-cast where predicate; not fan-out-free;
    one row per repeated (owner, join_index), the least member id among the
    copies passing `where`; one member in two rows is still two rows;
    absent member field → ExportError; a where_predicate column whose sidecar
    type starts like a DECIMAL but is not a type name →
    SidecarStructureError. A missing membership table is `find_membership_table`'s case.
  - column_target_kinds: a fixed reference's one kind, an any-kind
    reference's `references_kinds` (empty included), a member id column's
    `member__<f>__kind` list, None for any other column, from the sidecar
    alone; an absent table raises TableNotFoundError.

The graph emit (`_write_graph_emit`) declares `customer` (dimension type:
`name`, and a fixed reference `favourite` to `order`), `order` (fact type:
fixed references `customer` and `billed`, both to `customer`) and the engine
kind `engine__booking` (any-kind `subject` over `customer` / `order`, and
any-kind `idle` whose `references_kinds` is empty). Record ids are unique only
within a kind, and the emit uses that: customer r01 and order r01 share an id.
Rows: customer r01 (Alice), r02 (Bob); order r01 (customer r02, billed r01);
booking x01 (subject customer r01), x02 (subject order r01), x03 (no subject).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from _support.driver_zone_world import write_driver_zone_world
from _support.edited_emit import execute_recounted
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
    resolve_value_path,
)
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    build_records_row_ordinal_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import SidecarStructureError, TableNotFoundError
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
_BOOKING = "engine__booking"
_LABEL = "fact_booking.customer_key"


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
                name=_BOOKING,
                role="fact",
                description="A booking made for a customer or an order",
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
            f"records__{_BOOKING}": [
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


_SUBJECT_TO_CUSTOMER = (_BOOKING, "prop__subject", "customer", "ref_kind__subject")
_SUBJECT_TO_ORDER = (_BOOKING, "prop__subject", "order", "ref_kind__subject")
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
        _BOOKING: [_SUBJECT_TO_CUSTOMER, _SUBJECT_TO_ORDER],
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

    paths = find_reference_paths(_BOOKING, "customer", graph)

    assert [_shape(path) for path in paths] == [
        [_SUBJECT_TO_CUSTOMER],
        [_SUBJECT_TO_ORDER, _ORDER_CUSTOMER],
        [_SUBJECT_TO_ORDER, _ORDER_BILLED],
    ]


def test_find_reference_paths_none_over_a_cycle(graph_sidecar: Sidecar) -> None:
    """An unreachable kind gives no path; the `customer` <-> `order` cycle
    terminates because a kind is visited at most once per path."""
    graph = build_reference_graph(graph_sidecar)
    assert find_reference_paths("customer", _BOOKING, graph) == []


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
            _BOOKING,
            ["prop__subject"],
            "customer",
            [_SUBJECT_TO_CUSTOMER],
            id="any_kind_last_takes_destination",
        ),
        pytest.param(
            _BOOKING,
            [PathHop(column="prop__subject", kind="order"), "prop__customer"],
            "customer",
            [_SUBJECT_TO_ORDER, _ORDER_CUSTOMER],
            id="path_hop_then_fixed",
        ),
        pytest.param(
            _BOOKING,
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
            _BOOKING,
            ["prop__subject"],
            _BOOKING,
            "destination kind 'engine__booking' is not in 'prop__subject'"
            " references_kinds",
            id="any_kind_destination_not_declared",
        ),
        pytest.param(
            _BOOKING,
            ["prop__subject", "prop__customer"],
            "customer",
            "any-kind reference 'prop__subject' given as a bare name",
            id="any_kind_bare_not_last",
        ),
        pytest.param(
            _BOOKING,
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
            _BOOKING,
            [PathHop(column="prop__subject", kind=_BOOKING)],
            None,
            "hop kind 'engine__booking' is not in 'prop__subject' references_kinds",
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
# resolve_value_path
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,property_name,to_kind,hint,expected",
    [
        pytest.param(
            "order", "customer", "customer", None, [_ORDER_CUSTOMER], id="fixed"
        ),
        pytest.param(
            "order",
            "customer",
            "order",
            None,
            [_ORDER_CUSTOMER, _CUSTOMER_FAVOURITE],
            id="fixed_then_further_hop",
        ),
        pytest.param(
            _BOOKING,
            "subject",
            "customer",
            None,
            [_SUBJECT_TO_CUSTOMER],
            id="any_kind_listed",
        ),
        pytest.param(
            "order",
            "customer",
            "customer",
            ["prop__customer"],
            [_ORDER_CUSTOMER],
            id="hint_bare_column",
        ),
        pytest.param(
            _BOOKING,
            "subject",
            "customer",
            [PathHop(column="prop__subject", kind="order"), "prop__billed"],
            [_SUBJECT_TO_ORDER, _ORDER_BILLED],
            id="hint_path_hop",
        ),
    ],
)
def test_resolve_value_path_accepts(
    graph_sidecar: Sidecar,
    kind: str,
    property_name: str,
    to_kind: str,
    hint: list[str | HopHint] | None,
    expected: list[tuple[str, str, str, str | None]],
) -> None:
    """The first hop is the property's own, whatever the grain kind's other
    reference columns reach; without a hint the rest is searched from the
    kind it lands on, with one the whole chain is the hint's."""
    hops = resolve_value_path(kind, property_name, to_kind, hint, graph_sidecar, _LABEL)
    assert _shape(hops) == expected


def test_resolve_value_path_self_reference_is_one_hop(tmp_path: Path) -> None:
    """A reference to the grain's own kind is its one hop, not the zero-hop
    path a search from that kind finds."""
    with open_emit(write_driver_zone_world(tmp_path)) as emit:
        hops = resolve_value_path(
            "driver", "mentor", "driver", None, emit.sidecar, _LABEL
        )
    assert _shape(hops) == [("driver", "prop__mentor", "driver", None)]


@pytest.mark.parametrize(
    "kind,property_name,to_kind,hint,reason",
    [
        pytest.param(
            "customer",
            "favourite",
            "customer",
            None,
            "ambiguous, 2 paths from kind 'order' to kind 'customer'"
            " ([prop__customer]; [prop__billed]); supply `path` to choose one",
            id="several_further_paths",
        ),
        pytest.param(
            "order",
            "customer",
            _BOOKING,
            None,
            "no path from kind 'customer' to kind 'engine__booking'",
            id="no_further_path",
        ),
        pytest.param(
            _BOOKING,
            "subject",
            _BOOKING,
            None,
            "destination kind 'engine__booking' is not in 'prop__subject'"
            " references_kinds ['customer', 'order']; supply `path`, starting"
            " with {column: prop__subject, kind: <kind>}, to reach it through"
            " one of them",
            id="any_kind_unlisted",
        ),
        pytest.param(
            "order",
            "customer",
            "customer",
            [],
            "`path` is empty; under via: value it starts with the grain's"
            " property, 'prop__customer'",
            id="hint_empty",
        ),
        pytest.param(
            "order",
            "customer",
            "customer",
            ["prop__billed"],
            "`path` starts at 'prop__billed'; under via: value it starts with"
            " the grain's property, 'prop__customer'",
            id="hint_starts_elsewhere_bare",
        ),
        pytest.param(
            _BOOKING,
            "idle",
            "customer",
            [PathHop(column="prop__subject", kind="customer")],
            "`path` starts at 'prop__subject'; under via: value it starts with"
            " the grain's property, 'prop__idle'",
            id="hint_starts_elsewhere_path_hop",
        ),
    ],
)
def test_resolve_value_path_refuses(
    graph_sidecar: Sidecar,
    kind: str,
    property_name: str,
    to_kind: str,
    hint: list[str | HopHint] | None,
    reason: str,
) -> None:
    """Each refusal is the whole `no reference path for '<label>': <reason>`
    message. Both hints starting elsewhere would resolve as reference paths."""
    with pytest.raises(ExportError) as excinfo:
        resolve_value_path(kind, property_name, to_kind, hint, graph_sidecar, _LABEL)
    assert str(excinfo.value) == f"no reference path for '{_LABEL}': {reason}"


# ---------------------------------------------------------------------------
# build_reference_path_sql
# ---------------------------------------------------------------------------


def _path_relation(
    emit_dir: Path,
    anchor_kind: str,
    hint: Sequence[str | HopHint],
    destination: str,
    terminal: str,
    *,
    per_anchor_row: bool,
) -> list[tuple[Any, ...]]:
    """The reference-path relation's rows over `hint`'s hops, sorted."""
    with open_emit(emit_dir) as emit:
        hops = resolve_path_hint(hint, anchor_kind, destination, emit.sidecar, _LABEL)
        sql = build_reference_path_sql(
            emit.sidecar,
            "trunk",
            anchor_kind,
            hops,
            terminal,
            per_anchor_row=per_anchor_row,
        )
        return sorted(emit.query(sql, ()))


def _resolved(
    emit_dir: Path,
    anchor_kind: str,
    hint: Sequence[str | HopHint],
    destination: str,
    terminal: str,
) -> list[tuple[Any, ...]]:
    """The reference-path relation's rows over `hint`'s hops, by record_id."""
    return _path_relation(
        emit_dir, anchor_kind, hint, destination, terminal, per_anchor_row=False
    )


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
    resolves NULL with a NULL index and no target, as does x03 with no
    subject. x01's `resolved_index` is its own cell, its target live."""
    assert _resolved(
        graph_emit, _BOOKING, ["prop__subject"], "customer", "record_id"
    ) == [
        ("x01", "r01", 0, True),
        ("x02", None, None, False),
        ("x03", None, None, False),
    ]


def test_build_reference_path_sql_multi_hop_one_row_per_anchor(
    graph_emit: Path,
) -> None:
    """Over `subject` -> `order`, `customer`, each booking gives exactly one
    row: x02 reaches Bob through order r01; x01 names customer r01, whose id
    order r01 shares, and resolves NULL, as does x03."""
    hint: list[str | HopHint] = [
        PathHop(column="prop__subject", kind="order"),
        "prop__customer",
    ]
    assert _resolved(graph_emit, _BOOKING, hint, "customer", "prop__name") == [
        ("x01", None),
        ("x02", "Bob"),
        ("x03", None),
    ]


def test_build_reference_path_sql_invalid_terminal_raises(
    graph_sidecar: Sidecar,
) -> None:
    """An invalid terminal_projection raises before any SQL is built."""
    with pytest.raises(ExportError, match="terminal_projection"):
        build_reference_path_sql(
            graph_sidecar, "trunk", "customer", (), "bad_column", per_anchor_row=False
        )


# ---------------------------------------------------------------------------
# build_reference_path_sql over repeated record_ids
# ---------------------------------------------------------------------------


def _copy_row(table: str, record_id: str, replace: str | None) -> str:
    """An INSERT of one more copy of `record_id`'s row of `table`; `replace` is
    a `SELECT * REPLACE` list rewriting the copy's cells, or None for an exact
    copy."""
    star = f"* REPLACE ({replace})" if replace is not None else "*"
    return (
        f'INSERT INTO "{table}" SELECT {star} FROM "{table}"'
        f" WHERE \"record_id\" = '{record_id}'"
    )


def _graph_with(dest: Path, *statements: str) -> Path:
    """The graph emit written to `dest`, then `statements` run on it."""
    _write_graph_emit(dest)
    execute_recounted(dest, *statements)
    return dest


def _ordinal_cells(emit_dir: Path, kind: str, column: str) -> list[tuple[Any, ...]]:
    """(record_id, row_ordinal, `column`) of every records row of `kind`, sorted:
    each copy's own cell beside the row ordinal the fold spine numbers."""
    with open_emit(emit_dir) as emit:
        relation = build_records_row_ordinal_sql(emit.sidecar, "trunk", kind, {})
        return sorted(
            emit.query(
                f'SELECT "record_id", "{ROW_ORDINAL_COLUMN}", "{column}"'
                f" FROM ({relation})",
                (),
            )
        )


_ORDER_R01_TO_CUSTOMER_R01 = _copy_row(
    "records__order", "r01", '\'r01\' AS "prop__customer", 0 AS "ref_index__customer"'
)
"""A conflicting copy of order r01 naming customer r01 (the original names r02)."""


@pytest.mark.nonconformant_emit(
    checks={"C17", "C23"},
    reason="a second, disagreeing copy of order r01: each copy is its own row",
)
def test_per_anchor_row_reads_each_copys_own_first_hop(tmp_path: Path) -> None:
    """Per anchor row, order r01's two copies are two rows, each resolving the
    customer its own `prop__customer` names (with its own `ref_index__`
    cell), keyed by its row ordinal.

    Guards against: the anchor read one row per record_id (the least copy,
    ordinal 1), which loses the second copy's own first hop."""
    emit_dir = _graph_with(tmp_path, _ORDER_R01_TO_CUSTOMER_R01)

    relation = _path_relation(
        emit_dir,
        "order",
        ["prop__customer"],
        "customer",
        "record_id",
        per_anchor_row=True,
    )

    assert [row[:3] for row in relation] == _ordinal_cells(
        emit_dir, "order", "prop__customer"
    )
    assert sorted(row[2:] for row in relation) == [("r01", 0, True), ("r02", 1, True)]


@pytest.mark.nonconformant_emit(
    checks={"C17", "C23"},
    reason="a second, disagreeing copy of order r01: the least one is read",
)
def test_per_record_id_reads_the_least_next_hop_id(tmp_path: Path) -> None:
    """Per record_id, order r01's disagreeing copies are one row: the copy whose
    `prop__customer` is least, r01, with that copy's `ref_index__` cell.

    Guards against: every anchor copy read (no least-copy QUALIFY), which
    resolves r01 to one row per copy."""
    emit_dir = _graph_with(tmp_path, _ORDER_R01_TO_CUSTOMER_R01)

    assert _resolved(
        emit_dir, "order", ["prop__customer"], "customer", "record_id"
    ) == [("r01", "r01", 0, True)]


@pytest.mark.nonconformant_emit(
    checks={"C17", "C23"},
    reason="a second copy of the hop target order r01: it must add no row",
)
def test_duplicated_hop_target_adds_no_row(tmp_path: Path) -> None:
    """Over `subject` -> `order`, `customer`, an exact second copy of order r01
    (x02's hop target) leaves one row per booking.

    Guards against: every hop-target copy read (no least-copy QUALIFY), which
    adds a row for the copied order."""
    emit_dir = _graph_with(tmp_path, _copy_row("records__order", "r01", None))
    hint: list[str | HopHint] = [
        PathHop(column="prop__subject", kind="order"),
        "prop__customer",
    ]

    assert _resolved(emit_dir, _BOOKING, hint, "customer", "record_id") == [
        ("x01", None, None, False),
        ("x02", "r02", 1, True),
        ("x03", None, None, False),
    ]


# ---------------------------------------------------------------------------
# build_reference_path_sql: resolved_index and resolved_exists
# ---------------------------------------------------------------------------

_ORDER_R01_CELL_7 = (
    'UPDATE "records__order" SET "ref_index__customer" = 7 WHERE "record_id" = \'r01\''
)
"""Order r01's `ref_index__customer` cell hand-set to 7, where its target
customer r02's own record_index is 1: the cell and the target row disagree."""


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="the index cell disagrees with the target's, to tell the two apart",
)
def test_resolved_index_one_hop_is_the_anchor_rows_cell(tmp_path: Path) -> None:
    """One hop: order r01's `resolved_index` is its own `ref_index__customer`
    cell (7), not its target customer r02's record_index (1).

    Guards against: the index read from the target row (its record_index)
    instead of the referring row's cell."""
    emit_dir = _graph_with(tmp_path, _ORDER_R01_CELL_7)

    assert _resolved(
        emit_dir, "order", ["prop__customer"], "customer", "record_id"
    ) == [("r01", "r02", 7, True)]


@pytest.mark.nonconformant_emit(
    checks={"C17", "C23"},
    reason="two copies of order r01 whose index cells differ: each keeps its own",
)
def test_resolved_index_per_anchor_row_is_each_copys_own_cell(tmp_path: Path) -> None:
    """Per anchor row, order r01's two copies each carry their own cell: the
    original 7, the copy 5, though both name customer r02 (record_index 1).

    Guards against: the index read from the target row (its record_index)
    instead of each copy's own cell."""
    emit_dir = _graph_with(
        tmp_path,
        _ORDER_R01_CELL_7,
        _copy_row("records__order", "r01", '5 AS "ref_index__customer"'),
    )

    relation = _path_relation(
        emit_dir,
        "order",
        ["prop__customer"],
        "customer",
        "record_id",
        per_anchor_row=True,
    )

    assert sorted(row[2:] for row in relation) == [("r02", 5, True), ("r02", 7, True)]


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="the index cell disagrees with the target's, to tell the two apart",
)
def test_resolved_index_two_hops_is_the_last_hop_rows_cell(tmp_path: Path) -> None:
    """Over `subject` -> `order`, `customer`, x02's `resolved_index` is the
    cell on the row holding the last reference (order r01's 7), not the
    anchor's `ref_index__subject` (0) nor customer r02's record_index (1).

    Guards against: the index read from the target row (its record_index)
    instead of the cell on the row holding the last reference."""
    emit_dir = _graph_with(tmp_path, _ORDER_R01_CELL_7)
    hint: list[str | HopHint] = [
        PathHop(column="prop__subject", kind="order"),
        "prop__customer",
    ]

    assert _resolved(emit_dir, _BOOKING, hint, "customer", "record_id")[1] == (
        "x02",
        "r02",
        7,
        True,
    )


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        pytest.param(None, ("r01", "r02", 1, True), id="live"),
        pytest.param(
            'UPDATE "records__order" SET "prop__customer" = \'__dangling__0\','
            ' "ref_index__customer" = -1',
            ("r01", "__dangling__0", -1, False),
            id="dangle",
            marks=pytest.mark.nonconformant_emit(
                checks={"C17"}, reason="the reference names no record"
            ),
        ),
        pytest.param(
            'DELETE FROM "records__customer" WHERE "record_id" = \'r02\'',
            ("r01", "r02", 1, False),
            id="deleted",
            marks=pytest.mark.nonconformant_emit(
                checks={"C17"}, reason="the referenced record is deleted"
            ),
        ),
    ],
)
def test_resolved_exists_whether_the_target_is_a_record(
    tmp_path: Path, statement: str | None, expected: tuple[object, ...]
) -> None:
    """`resolved_exists` is TRUE on a live target and FALSE on a dangled id
    and on a deleted target; `resolved` and `resolved_index` are the cells
    either way.

    Guards against: `resolved_exists` computed as `resolved IS NOT NULL`, TRUE
    on a dangled or deleted target."""
    emit_dir = _graph_with(tmp_path, *(() if statement is None else (statement,)))

    assert _resolved(
        emit_dir, "order", ["prop__customer"], "customer", "record_id"
    ) == [expected]


def test_resolved_exists_false_when_the_kind_cell_names_another_kind(
    graph_emit: Path,
) -> None:
    """x02's `subject` names order r01, whose id customer r01 shares: over the
    `subject` -> `customer` hop, `resolved_exists` is FALSE although a
    customer r01 exists.

    Guards against: the existence join on the raw id cell, the kind condition
    dropped (customer r01 then counts as the target)."""
    rows = _resolved(graph_emit, _BOOKING, ["prop__subject"], "customer", "record_id")

    assert rows[1] == ("x02", None, None, False)


@pytest.mark.nonconformant_emit(
    checks={"C17", "C23"},
    reason="a second, disagreeing copy of the lookup target customer r02",
)
@pytest.mark.parametrize("per_anchor_row", [True, False], ids=["per_row", "per_id"])
@pytest.mark.parametrize(
    ("copy_name", "expected"),
    [
        pytest.param("'Abe'", "Abe", id="least_of_conflicting"),
        pytest.param("NULL", "Bob", id="null_copy_read_last"),
    ],
)
def test_lookup_terminal_least_over_conflicting_copies(
    tmp_path: Path, per_anchor_row: bool, copy_name: str, expected: str
) -> None:
    """Customer r02 (Bob) with a second copy whose name disagrees: order r01's
    `prop__customer` -> `prop__name` lookup is one row carrying the least
    name, a NULL copy read only when every copy is NULL.

    Guards against: every hop-target copy read (no least-copy QUALIFY), one row
    per copy of r02."""
    emit_dir = _graph_with(
        tmp_path, _copy_row("records__customer", "r02", f'{copy_name} AS "prop__name"')
    )

    relation = _path_relation(
        emit_dir,
        "order",
        ["prop__customer"],
        "customer",
        "prop__name",
        per_anchor_row=per_anchor_row,
    )

    assert [row[-1] for row in relation] == [expected]


_CUSTOMER_R01_AARON = _copy_row("records__customer", "r01", "'Aaron' AS \"prop__name\"")
"""A conflicting copy of customer r01 (Alice) named Aaron."""


@pytest.mark.nonconformant_emit(
    checks={"C17", "C23"},
    reason="a second, disagreeing copy of customer r01: each copy is its own row",
)
def test_zero_hop_per_anchor_row_projects_each_copys_own_terminal(
    tmp_path: Path,
) -> None:
    """Zero hops per anchor row: customer r01's two copies are two rows, each
    projecting its own name.

    Guards against: the anchor read one row per record_id (the least copy,
    ordinal 1), one row for r01's two copies."""
    emit_dir = _graph_with(tmp_path, _CUSTOMER_R01_AARON)

    relation = _path_relation(
        emit_dir, "customer", [], "customer", "prop__name", per_anchor_row=True
    )

    assert relation == _ordinal_cells(emit_dir, "customer", "prop__name")
    assert len(relation) == 3


@pytest.mark.nonconformant_emit(
    checks={"C17", "C23"},
    reason="a second, disagreeing copy of customer r01: the least one is read",
)
def test_zero_hop_per_record_id_projects_the_least_terminal(tmp_path: Path) -> None:
    """Zero hops per record_id: customer r01's copies are one row, the least
    name.

    Guards against: every anchor copy read (no least-copy QUALIFY), one row per
    copy."""
    emit_dir = _graph_with(tmp_path, _CUSTOMER_R01_AARON)

    assert _resolved(emit_dir, "customer", [], "customer", "prop__name") == [
        ("r01", "Aaron"),
        ("r02", "Bob"),
    ]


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


_TEAM_MEMBERS = "membership__engine__enrollment__members"


def _write_team_emit(dest: Path, members: list[dict[str, object]]) -> None:
    """An emit whose engine kind `engine__enrollment` owns the collection `members`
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
                name="engine__enrollment",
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
            "records__engine__enrollment": [
                structural_row("t01", 0, 0, 0, "engine", None)
            ],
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
        return sql, emit.query(f'SELECT "record_id", "resolved" FROM ({sql})', ())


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
    """A where_predicate column whose sidecar type starts with `DECIMAL(` but
    closes its bracket and appends SQL is not a type name and is refused.
    Building the SQL raises before any query executes, so this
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
    with pytest.raises(SidecarStructureError, match="read_csv.* is not a DuckDB type"):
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


def _copy_member_row(join_index: int, member_id: str, role: str) -> str:
    """An INSERT of one more copy of team t01's `members` row at `join_index`,
    naming `member_id` in `role`."""
    return (
        f'INSERT INTO "{_TEAM_MEMBERS}" SELECT * REPLACE'
        f" ('{member_id}' AS \"member__player__id\", '{role}' AS \"elem__role\")"
        f' FROM "{_TEAM_MEMBERS}" WHERE "join_index" = {join_index}'
    )


def _repeated_team_edge(
    tmp_path: Path,
    members: list[dict[str, object]],
    copies: Sequence[str],
    where_predicate: dict[str, str | list[str]],
) -> list[tuple[Any, ...]]:
    """The edge's (record_id, join_index, resolved) rows, sorted, after
    `copies` repeat membership row keys."""
    _write_team_emit(tmp_path, members)
    execute_recounted(tmp_path, *copies)
    with open_emit(tmp_path) as emit:
        sql = build_membership_edge_sql(
            fork_path="trunk",
            membership=emit.sidecar.table(_TEAM_MEMBERS),
            member_field="player",
            member_kind="person",
            where_predicate=where_predicate,
        )
        return sorted(
            emit.query(f'SELECT "record_id", "join_index", "resolved" FROM ({sql})', ())
        )


@pytest.mark.nonconformant_emit(
    checks={"C20"},
    reason="a second copy of a membership row: it must add no row",
)
def test_build_membership_edge_sql_one_row_per_row_key(tmp_path: Path) -> None:
    """An exact second copy of the row at join_index 0 adds no row: one row per
    (owner, join_index).

    Guards against: the edge reading every membership row (a plain SELECT, no
    least-copy collapse), so the exact copy adds a row."""
    result = _repeated_team_edge(
        tmp_path,
        [_member("person", "p001", "lead", 1), _member("person", "p002", "member", 2)],
        [_copy_member_row(0, "p001", "lead")],
        {},
    )
    assert result == [("t01", 0, "p001"), ("t01", 1, "p002")]


@pytest.mark.nonconformant_emit(
    checks={"C20"},
    reason="copies of one membership row naming other members: the least is read",
)
@pytest.mark.parametrize(
    ("where_predicate", "expected"),
    [
        pytest.param({}, [("t01", 0, "p001")], id="no_where"),
        pytest.param({"elem__role": "lead"}, [("t01", 0, "p002")], id="where_lead"),
    ],
)
def test_build_membership_edge_sql_least_member_among_passing_copies(
    tmp_path: Path,
    where_predicate: dict[str, str | list[str]],
    expected: list[tuple[str, int, str]],
) -> None:
    """join_index 0 holds p003 (lead) with copies naming p001 (observer) and
    p002 (lead); join_index 1 holds p001 (member). Unnarrowed, key 0 reads the
    least member p001, and key 1's p001 then collapses into it (one row per
    member, its least join_index); under `elem__role: lead` key 0 reads p002,
    the least among the copies that pass, and key 1 passes no row.

    Guards against: the edge reading every membership row (a plain SELECT, no
    least-copy collapse)."""
    result = _repeated_team_edge(
        tmp_path,
        [_member("person", "p003", "lead", 1), _member("person", "p001", "member", 2)],
        [_copy_member_row(0, "p001", "observer"), _copy_member_row(0, "p002", "lead")],
        where_predicate,
    )
    assert result == expected


def test_build_membership_edge_sql_one_member_in_two_rows_is_one_row(
    tmp_path: Path,
) -> None:
    """t01 holding p002 at join_index 0 and p001 at 1 and again at 2 (a clean
    rejoin) is one row per member: p001 once, carrying its least join_index 1.

    Guards against: no collapse per member (one row per (owner, join_index)):
    three rows."""
    result = _repeated_team_edge(
        tmp_path,
        [
            _member("person", "p002", "lead", 1),
            _member("person", "p001", "lead", 2),
            _member("person", "p001", "lead", 3),
        ],
        [],
        {},
    )
    assert result == [("t01", 0, "p002"), ("t01", 1, "p001")]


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
        (f"records__{_BOOKING}", "prop__subject", ("customer", "order")),
        (f"records__{_BOOKING}", "prop__idle", ()),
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

    assert column_target_kinds(sidecar, f"records__{_BOOKING}", "prop__subject") == (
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

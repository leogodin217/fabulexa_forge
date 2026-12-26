"""Tests for the lookup SQL builder + column dispatch.

Covers build_lookup_expr (SQL-string), the lookup arm of build_column_expr,
temporal-safety checks via check_lookup_temporal_safety and resolve_table,
plus end-to-end execution tests through build_query_specs.

build_lookup_expr composes build_reference_path_sql, emitting a single LEFT
JOIN of a derivation subquery aliased _lookup_<col>_rp.  The SELECT
expression projects <alias>."resolved".

Every emit is a test-local `write_emit` emit over declared types:

- `customer` (dimension): constant `name` (class varied per test), constant
  `tier`, tracked `status` (the history_interval grains' property).
- `product` (dimension): fixed reference `owner_id` -> `customer` (class
  varied per test), constant `category`.
- `order` (fact): fixed reference `product_id` -> `product` — order ->
  product -> customer is two hops.
- `widget` (dimension): constant `label`; references nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.emit_rows import history_row, role_elements, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TemporalClass,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.config.models import (
    ColumnDecl,
    DimensionalConfig,
    FkClause,
    LookupClause,
    SourceDecl,
    TableDecl,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.columns import build_column_expr
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.lookup import (
    build_lookup_expr,
    check_lookup_temporal_safety,
)
from fabulexa_forge.exporters.dimensional.validation import resolve_table
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TemporalClassUnavailableError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.reader.sidecar import Sidecar

# ---------------------------------------------------------------------------
# Declared-type helpers
# ---------------------------------------------------------------------------

_LISTED = (OriginDecl("listed", "listed"),)

_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""},
)


def _prop(name: str, temporal_class: TemporalClass = "constant") -> dict[str, object]:
    """A VARCHAR `prop__<name>` column of the given class."""
    return prop_column(
        f"prop__{name}",
        "VARCHAR",
        history_tracked=temporal_class == "tracked",
        temporal_class=temporal_class,
    )


def _customer(name_class: TemporalClass = "constant") -> TypeDecl:
    """The `customer` type; `prop__name` carries `name_class`."""
    return TypeDecl(
        name="customer",
        role="dimension",
        origins=_LISTED,
        properties=(
            _prop("name", name_class),
            _prop("tier"),
            _prop("status", "tracked"),
        ),
    )


def _product(owner_class: TemporalClass = "constant") -> TypeDecl:
    """The `product` type; its `owner_id` reference carries `owner_class`."""
    return TypeDecl(
        name="product",
        role="dimension",
        origins=_LISTED,
        properties=(
            *reference_columns(
                "owner_id",
                "customer",
                history_tracked=owner_class == "tracked",
                temporal_class=owner_class,
            ),
            _prop("category"),
        ),
    )


def _order() -> TypeDecl:
    """The `order` type, referencing `product`."""
    return TypeDecl(
        name="order",
        role="fact",
        origins=_LISTED,
        properties=reference_columns(
            "product_id", "product", history_tracked=False, temporal_class="constant"
        ),
    )


def _widget() -> TypeDecl:
    """The `widget` type, which references nothing."""
    return TypeDecl(
        name="widget", role="dimension", origins=_LISTED, properties=(_prop("label"),)
    )


def _write(
    dest: Path,
    types: Sequence[TypeDecl],
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    *,
    lifecycles: Sequence[LifecycleDecl] = (),
    defect: Defect | None = None,
) -> Path:
    """Write a trunk emit of `types` and `rows` into `dest`."""
    write_emit(
        dest,
        types=types,
        lifecycles=lifecycles,
        rows=rows,
        branches=_TRUNK,
        defect=defect,
    )
    return dest


def _make_sidecar(
    dest: Path,
    *types: TypeDecl,
    lifecycles: Sequence[LifecycleDecl] = (),
    defect: Defect | None = None,
) -> Sidecar:
    """The sidecar of a row-less emit of `types`, written into `dest`."""
    with open_emit(
        _write(dest, types, {}, lifecycles=lifecycles, defect=defect)
    ) as emit:
        return emit.sidecar


def _customer_row(
    record_id: str, record_index: int, created: int, name: str, tier: str | None
) -> dict[str, object]:
    """One `records__customer` row, `status` 'active'."""
    return {
        **structural_row(record_id, record_index, created, created, "listed", None),
        "prop__name": name,
        "prop__tier": tier,
        "prop__status": "active",
    }


def _lookup_col(
    name: str,
    property: str,
    to: str | None = None,
    path: list[str] | None = None,
) -> ColumnDecl:
    """Build a lookup ColumnDecl."""
    kwargs: dict[str, object] = {"property": property}
    if to is not None:
        kwargs["to"] = to
    if path is not None:
        kwargs["path"] = path
    return ColumnDecl(name=name, lookup=LookupClause(**kwargs))


def _from_col(name: str, src: str) -> ColumnDecl:
    """Build a from ColumnDecl."""
    return ColumnDecl(name=name, **{"from": src})


def _fact(
    name: str,
    grain: str,
    kind: str,
    cols: list[ColumnDecl],
    property: str | None = None,
) -> TableDecl:
    """Build a fact TableDecl."""
    src_kwargs: dict[str, object] = {"grain": grain, "kind": kind}
    if property is not None:
        src_kwargs["property"] = property
    return TableDecl(
        name=name,
        role="fact",
        key=["record_id"],
        source=SourceDecl(**src_kwargs),  # type: ignore[arg-type]
        columns=cols,
    )


def _table_decl(
    name: str, grain: str, kind: str, property: str | None = None
) -> TableDecl:
    """Build a minimal fact TableDecl (no columns — for error-message use)."""
    src_kwargs: dict[str, object] = {"grain": grain, "kind": kind}
    if property is not None:
        src_kwargs["property"] = property
    return TableDecl(
        name=name,
        role="fact",
        key=["record_id"],
        source=SourceDecl(**src_kwargs),  # type: ignore[arg-type]
        columns=[_from_col("record_id", "record_id")],
    )


def _deriv_alias(col_name: str) -> str:
    """Return the derivation subquery alias for a lookup column."""
    return f"_lookup_{col_name}_rp"


# ---------------------------------------------------------------------------
# Zero-hop self lookup on history_interval grain
# ---------------------------------------------------------------------------


def test_zero_hop_self_lookup_history_interval_emits_reference_path_subquery(
    tmp_path: Path,
) -> None:
    """Zero-hop self lookup: one LEFT JOIN of the reference-path derivation subquery."""
    sidecar = _make_sidecar(tmp_path, _customer())
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    expr, joins = build_lookup_expr(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind="customer",
        anchor_alias="_grain",
        source_grain="history_interval",
        sidecar=sidecar,
        anchor=None,
    )

    alias = _deriv_alias("customer_name")
    # One JOIN: the derivation subquery
    assert len(joins) == 1
    assert "LEFT JOIN" in joins[0]
    assert f'AS "{alias}"' in joins[0]
    assert f'"{alias}"."record_id"' in joins[0]
    assert '"_grain"."record_id"' in joins[0]
    # Subquery embeds the preamble records__customer reference-path SQL
    assert '"records__customer"' in joins[0]
    assert '"prop__name"' in joins[0]
    # SELECT projects resolved column aliased to the output column name
    assert f'"{alias}"."resolved"' in expr
    assert '"customer_name"' in expr


# ---------------------------------------------------------------------------
# Zero-hop self lookup on membership grain enriches from owner
# ---------------------------------------------------------------------------


def test_zero_hop_self_lookup_membership_grain_enriches_owner(tmp_path: Path) -> None:
    """Zero-hop self lookup on membership grain: reference-path subquery to owner's records."""
    loyalty = LifecycleDecl(
        name="loyalty",
        initial_state="member",
        states=(
            StateDecl("member"),
            StateDecl("lapsed", terminal=True, deactivates_record=False),
        ),
        roles=(),
    )
    customer = TypeDecl(
        name="customer",
        role="dimension",
        origins=_LISTED,
        properties=(_prop("name"), _prop("tier")),
        lifecycles=("loyalty",),
        element_columns={
            "roles__bound": role_elements(),
            "roles__output": role_elements(),
        },
    )
    sidecar = _make_sidecar(tmp_path, customer, lifecycles=(loyalty,))
    col_decl = _lookup_col("owner_tier", "tier")
    table_decl = _table_decl(
        "fact_memberships", "membership", "customer", "roles__bound"
    )

    expr, joins = build_lookup_expr(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind="customer",
        anchor_alias="_grain",
        source_grain="membership",
        sidecar=sidecar,
        anchor=None,
    )

    alias = _deriv_alias("owner_tier")
    assert len(joins) == 1
    assert "LEFT JOIN" in joins[0]
    assert f'AS "{alias}"' in joins[0]
    # Subquery references customer's records table and target property
    assert '"records__customer"' in joins[0]
    assert '"prop__tier"' in joins[0]
    # SELECT projects resolved aliased to output column
    assert f'"{alias}"."resolved"' in expr
    assert '"owner_tier"' in expr


# ---------------------------------------------------------------------------
# Cross-kind single-hop lookup on records grain
# ---------------------------------------------------------------------------


def test_cross_kind_single_hop_lookup_records_grain_composed_subquery(
    tmp_path: Path,
) -> None:
    """Single-hop lookup on records grain: one subquery JOIN with the full hop chain."""
    sidecar = _make_sidecar(tmp_path, _product(), _customer())
    col_decl = _lookup_col("owner_name", "name", to="customer")
    table_decl = _table_decl("fact_products", "records", "product")

    expr, joins = build_lookup_expr(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind="product",
        anchor_alias="_grain",
        source_grain="records",
        sidecar=sidecar,
        anchor=None,
    )

    alias = _deriv_alias("owner_name")
    # One JOIN: the derivation subquery encapsulates the hop chain
    assert len(joins) == 1
    assert "LEFT JOIN" in joins[0]
    assert f'AS "{alias}"' in joins[0]
    assert f'"{alias}"."record_id"' in joins[0]
    assert '"_grain"."record_id"' in joins[0]
    # Subquery traverses product → customer via prop__owner_id
    assert '"records__product"' in joins[0]
    assert '"records__customer"' in joins[0]
    assert '"prop__owner_id"' in joins[0]
    # Terminal property projected inside subquery
    assert '"prop__name"' in joins[0]
    # SELECT projects resolved aliased to output column
    assert f'"{alias}"."resolved"' in expr
    assert '"owner_name"' in expr


# ---------------------------------------------------------------------------
# Cross-kind multi-hop lookup on non-records grain: full chain in subquery
# ---------------------------------------------------------------------------


def test_cross_kind_multi_hop_lookup_non_records_grain_full_chain_in_subquery(
    tmp_path: Path,
) -> None:
    """Multi-hop lookup on history_interval grain: all hops inside the derivation subquery."""
    sidecar = _make_sidecar(tmp_path, _order(), _product(), _customer())
    col_decl = _lookup_col("owner_name", "name", to="customer")
    table_decl = _table_decl("fact_order_state", "history_interval", "order", "state")

    expr, joins = build_lookup_expr(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind="order",
        anchor_alias="_grain",
        source_grain="history_interval",
        sidecar=sidecar,
        anchor=None,
    )

    alias = _deriv_alias("owner_name")
    # One JOIN: the entire hop chain is inside the derivation subquery
    assert len(joins) == 1
    assert "LEFT JOIN" in joins[0]
    assert f'AS "{alias}"' in joins[0]
    assert f'"{alias}"."record_id"' in joins[0]
    assert '"_grain"."record_id"' in joins[0]
    # Subquery contains the full 3-table chain: order → product → customer
    assert '"records__order"' in joins[0]
    assert '"records__product"' in joins[0]
    assert '"records__customer"' in joins[0]
    assert '"prop__product_id"' in joins[0]
    assert '"prop__owner_id"' in joins[0]
    # Terminal property
    assert '"prop__name"' in joins[0]
    # SELECT projects resolved
    assert f'"{alias}"."resolved"' in expr
    assert '"owner_name"' in expr


# ---------------------------------------------------------------------------
# Multi-hop with path hint resolves hop-by-hop
# ---------------------------------------------------------------------------


def test_multi_hop_with_path_hint_matches_autopathfind(tmp_path: Path) -> None:
    """Multi-hop lookup with path hint produces same result as auto-pathfind."""
    sidecar = _make_sidecar(tmp_path, _product(), _customer())
    col_auto = _lookup_col("owner_name", "name", to="customer")
    col_hint = _lookup_col("owner_name", "name", to="customer", path=["prop__owner_id"])
    table_decl = _table_decl("fact_products", "records", "product")

    expr_auto, joins_auto = build_lookup_expr(
        col_decl=col_auto,
        table_decl=table_decl,
        anchor_kind="product",
        anchor_alias="_grain",
        source_grain="records",
        sidecar=sidecar,
        anchor=None,
    )
    expr_hint, joins_hint = build_lookup_expr(
        col_decl=col_hint,
        table_decl=table_decl,
        anchor_kind="product",
        anchor_alias="_grain",
        source_grain="records",
        sidecar=sidecar,
        anchor=None,
    )

    assert expr_auto == expr_hint
    assert joins_auto == joins_hint


# ---------------------------------------------------------------------------
# Two lookup columns on one table emit non-colliding aliases
# ---------------------------------------------------------------------------


def test_two_lookup_columns_non_colliding_aliases(tmp_path: Path) -> None:
    """Two lookup columns produce distinct alias namespaces."""
    sidecar = _make_sidecar(tmp_path, _customer())
    col_name = _lookup_col("customer_name", "name")
    col_tier = _lookup_col("customer_tier", "tier")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    _, joins_name = build_lookup_expr(
        col_decl=col_name,
        table_decl=table_decl,
        anchor_kind="customer",
        anchor_alias="_grain",
        source_grain="history_interval",
        sidecar=sidecar,
        anchor=None,
    )
    _, joins_tier = build_lookup_expr(
        col_decl=col_tier,
        table_decl=table_decl,
        anchor_kind="customer",
        anchor_alias="_grain",
        source_grain="history_interval",
        sidecar=sidecar,
        anchor=None,
    )

    alias_name = _deriv_alias("customer_name")
    alias_tier = _deriv_alias("customer_tier")
    # The alias strings must not overlap
    assert set(joins_name).isdisjoint(set(joins_tier))
    assert f'AS "{alias_name}"' in joins_name[0]
    assert f'AS "{alias_tier}"' in joins_tier[0]


# ---------------------------------------------------------------------------
# build_column_expr dispatches lookup and leaves other modes intact
# ---------------------------------------------------------------------------


def test_build_column_expr_dispatches_lookup(tmp_path: Path) -> None:
    """build_column_expr dispatches a lookup column to build_lookup_expr."""
    sidecar = _make_sidecar(tmp_path, _customer())
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    expr, joins = build_column_expr(
        col_decl=col_decl,
        anchor=None,
        table_decl=table_decl,
        source_grain="history_interval",
        anchor_kind="customer",
        sidecar=sidecar,
    )

    alias = _deriv_alias("customer_name")
    assert f'"{alias}"."resolved"' in expr
    assert len(joins) == 1
    assert "LEFT JOIN" in joins[0]
    assert f'AS "{alias}"' in joins[0]


def test_build_column_expr_from_mode_unaffected() -> None:
    """build_column_expr still handles from columns correctly (regression)."""
    col_decl = _from_col("record_id", "record_id")
    expr, joins = build_column_expr(col_decl=col_decl, anchor=None)
    assert '"_grain"."record_id"' in expr
    assert joins == []


def test_build_column_expr_null_mode_unaffected() -> None:
    """build_column_expr still handles null columns correctly (regression)."""
    col_decl = ColumnDecl(name="dummy", **{"null": True})
    expr, joins = build_column_expr(col_decl=col_decl, anchor=None)
    assert "NULL" in expr
    assert joins == []


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------


def test_build_lookup_expr_raises_on_unresolvable_path(tmp_path: Path) -> None:
    """build_lookup_expr raises ExportError when no path from anchor to terminal."""
    sidecar = _make_sidecar(tmp_path, _widget(), _customer())
    col_decl = _lookup_col("customer_name", "name", to="customer")
    table_decl = _table_decl("fact_widgets", "records", "widget")

    with pytest.raises(
        ExportError, match="no reference path for 'fact_widgets.customer_name': "
    ):
        build_lookup_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="widget",
            anchor_alias="_grain",
            source_grain="records",
            sidecar=sidecar,
            anchor=None,
        )


def _ambiguous_product() -> TypeDecl:
    """A `product` with two references to `customer` — two paths, no hint."""
    return TypeDecl(
        name="product",
        role="dimension",
        origins=_LISTED,
        properties=(
            *reference_columns(
                "owner_id", "customer", history_tracked=False, temporal_class="constant"
            ),
            *reference_columns(
                "alt_owner_id",
                "customer",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )


def test_build_lookup_expr_raises_on_ambiguous_path(tmp_path: Path) -> None:
    """build_lookup_expr raises ExportError when path is ambiguous and no hint given."""
    sidecar = _make_sidecar(tmp_path, _ambiguous_product(), _customer())
    col_decl = _lookup_col("owner_name", "name", to="customer")
    table_decl = _table_decl("fact_products", "records", "product")

    with pytest.raises(
        ExportError, match="no reference path for 'fact_products.owner_name': ambiguous"
    ):
        build_lookup_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="product",
            anchor_alias="_grain",
            source_grain="records",
            sidecar=sidecar,
            anchor=None,
        )


# ---------------------------------------------------------------------------
# Execution test: history_interval fact with zero-hop self lookup
# ---------------------------------------------------------------------------


def _build_lookup_emit(tmp_path: Path) -> Path:
    """Build a test emit for lookup execution tests.

    Contains:
      - records__customer: a001 Alice, a002 Bob
      - history: customer.status changes — a001 and a002 have rows; a003 has
        no records row

    The a003 record_id appears in history but has no records row, so the lookup
    should yield NULL for that row.
    """
    return _write(
        tmp_path,
        [_customer()],
        {
            # customer rows: a001 and a002 exist; a003 intentionally absent
            "records__customer": [
                {
                    **_customer_row("a001", 0, 5, "Alice", None),
                    "last_mutation_sim_time": 15,
                    "prop__status": "inactive",
                },
                _customer_row("a002", 1, 10, "Bob", None),
            ],
            # history: customer.status — a001 has two state changes, a002 has
            # one, a003 unmatched
            "history": [
                history_row("customer", "a001", "status", 5, "active"),
                history_row("customer", "a001", "status", 15, "inactive"),
                history_row("customer", "a002", "status", 10, "active"),
                history_row("customer", "a003", "status", 12, "active"),
            ],
        },
    )


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C6"}),
    reason="a003 has a status row and no records row: the lookup's unmatched "
    "record is the subject",
)
def test_history_interval_zero_hop_lookup_execution(tmp_path: Path) -> None:
    """history_interval fact with zero-hop self lookup executes correctly.

    Verifies:
    - matched rows project the record's prop__name value
    - unmatched record_id (a003 has no records row) yields NULL
    - output row count equals the no-lookup baseline (fan-out-free)
    """
    emit_dir = _build_lookup_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _fact(
                    "fact_customer_status",
                    "history_interval",
                    "customer",
                    [
                        _from_col("record_id", "record_id"),
                        _from_col("sim_time", "sim_time"),
                        _from_col("value", "value"),
                        _lookup_col("customer_name", "name"),
                    ],
                    property="status",
                )
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        spec = next(s for s in specs if s.table_name == "fact_customer_status")

    # Execute generated SQL after emit is closed
    conn = duckdb.connect(str(tmp_path / "run.duckdb"))
    rows = conn.execute(spec.sql).fetchall()
    col_names = [d[0] for d in conn.description]  # type: ignore[union-attr]
    conn.close()

    row_dicts = [dict(zip(col_names, r)) for r in rows]
    row_count = len(row_dicts)

    # Row count baseline: 4 history rows (a001×2, a002×1, a003×1)
    assert row_count == 4

    # a001 rows should have customer_name = "Alice"
    a001_rows = [r for r in row_dicts if r["record_id"] == "a001"]
    assert len(a001_rows) == 2
    assert all(r["customer_name"] == "Alice" for r in a001_rows)

    # a002 row should have customer_name = "Bob"
    a002_rows = [r for r in row_dicts if r["record_id"] == "a002"]
    assert len(a002_rows) == 1
    assert a002_rows[0]["customer_name"] == "Bob"

    # a003 has no records row → NULL
    a003_rows = [r for r in row_dicts if r["record_id"] == "a003"]
    assert len(a003_rows) == 1
    assert a003_rows[0]["customer_name"] is None


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C6"}),
    reason="a003 has a status row and no records row: the lookup's unmatched "
    "record is the subject",
)
def test_history_interval_zero_hop_lookup_row_count_matches_baseline(
    tmp_path: Path,
) -> None:
    """Lookup projection does not fan out: row count equals the no-lookup baseline."""
    emit_dir = _build_lookup_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        config_lookup = DimensionalConfig(
            tables=[
                _fact(
                    "fact_customer_status",
                    "history_interval",
                    "customer",
                    [
                        _from_col("record_id", "record_id"),
                        _from_col("value", "value"),
                        _lookup_col("customer_name", "name"),
                    ],
                    property="status",
                )
            ]
        )
        config_baseline = DimensionalConfig(
            tables=[
                _fact(
                    "fact_customer_status",
                    "history_interval",
                    "customer",
                    [
                        _from_col("record_id", "record_id"),
                        _from_col("value", "value"),
                    ],
                    property="status",
                )
            ]
        )
        specs_lookup = build_query_specs(
            emit,
            config_lookup,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        specs_baseline = build_query_specs(
            emit,
            config_baseline,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

        spec_l = next(s for s in specs_lookup if s.table_name == "fact_customer_status")
        spec_b = next(
            s for s in specs_baseline if s.table_name == "fact_customer_status"
        )

    conn = duckdb.connect(str(tmp_path / "run.duckdb"))
    count_lookup = conn.execute(f"SELECT COUNT(*) FROM ({spec_l.sql})").fetchone()[0]  # type: ignore[index]
    count_baseline = conn.execute(f"SELECT COUNT(*) FROM ({spec_b.sql})").fetchone()[0]  # type: ignore[index]
    conn.close()

    assert count_lookup == count_baseline


# ---------------------------------------------------------------------------
# Temporal-safety: check_lookup_temporal_safety
# ---------------------------------------------------------------------------


def test_temporal_safety_tracked_terminal_property_rejected(tmp_path: Path) -> None:
    """A temporal_class: tracked terminal property is refused, naming the class."""
    sidecar = _make_sidecar(tmp_path, _customer(name_class="tracked"))
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    with pytest.raises(ExportError, match="temporal_class: tracked"):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="customer",
            source_grain="history_interval",
            sidecar=sidecar,
        )


def test_temporal_safety_slice_only_terminal_property_rejected(tmp_path: Path) -> None:
    """A temporal_class: slice_only terminal property is refused, naming the class."""
    sidecar = _make_sidecar(tmp_path, _customer(name_class="slice_only"))
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    with pytest.raises(ExportError, match="temporal_class: slice_only"):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="customer",
            source_grain="history_interval",
            sidecar=sidecar,
        )


def test_temporal_safety_constant_terminal_property_passes(tmp_path: Path) -> None:
    """A temporal_class: constant terminal property passes the safety check."""
    sidecar = _make_sidecar(tmp_path, _customer(name_class="constant"))
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    check_lookup_temporal_safety(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind="customer",
        source_grain="history_interval",
        sidecar=sidecar,
    )


def test_temporal_safety_non_constant_hop_column_rejected(tmp_path: Path) -> None:
    """A traversed hop column that is not temporal_class: constant is refused."""
    sidecar = _make_sidecar(tmp_path, _product(owner_class="tracked"), _customer())
    col_decl = _lookup_col("owner_name", "name", to="customer")
    table_decl = _table_decl("fact_prod_state", "history_interval", "product", "state")

    with pytest.raises(ExportError, match="temporal_class: tracked"):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="product",
            source_grain="history_interval",
            sidecar=sidecar,
        )


def test_temporal_safety_all_constant_path_passes(tmp_path: Path) -> None:
    """A hop and terminal that are both temporal_class: constant pass safety."""
    sidecar = _make_sidecar(tmp_path, _product(owner_class="constant"), _customer())
    col_decl = _lookup_col("owner_name", "name", to="customer")
    table_decl = _table_decl("fact_prod_state", "history_interval", "product", "state")

    check_lookup_temporal_safety(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind="product",
        source_grain="history_interval",
        sidecar=sidecar,
    )


def _strip_name_temporal_pair(sidecar: dict[str, object]) -> dict[str, object]:
    """Remove both temporal attributes from `records__customer.prop__name`."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == "records__customer":
            for column in table["columns"]:
                if column["name"] == "prop__name":
                    del column["history_tracked"]
                    del column["temporal_class"]
    return sidecar


def test_temporal_safety_missing_pair_raises_temporal_class_unavailable(
    tmp_path: Path,
) -> None:
    """A consulted column with no temporal attributes at all raises
    TemporalClassUnavailableError — never inferred, never a fallback."""
    # prop__name carries neither history_tracked nor temporal_class.
    sidecar = _make_sidecar(
        tmp_path,
        _customer(),
        defect=Defect(
            name="name-temporal-pair-absent", sidecar=_strip_name_temporal_pair
        ),
    )
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    with pytest.raises(TemporalClassUnavailableError):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="customer",
            source_grain="history_interval",
            sidecar=sidecar,
        )


def test_temporal_safety_zero_hop_on_records_grain_rejected(tmp_path: Path) -> None:
    """Zero-hop self lookup on a records grain is rejected (use from instead)."""
    sidecar = _make_sidecar(tmp_path, _customer())
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl("fact_customers", "records", "customer")

    with pytest.raises(ExportError, match="records grain"):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="customer",
            source_grain="records",
            sidecar=sidecar,
        )


def test_temporal_safety_zero_hop_on_history_interval_grain_passes(
    tmp_path: Path,
) -> None:
    """Zero-hop self lookup on a history_interval grain passes."""
    sidecar = _make_sidecar(tmp_path, _customer())
    col_decl = _lookup_col("customer_name", "name")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    check_lookup_temporal_safety(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind="customer",
        source_grain="history_interval",
        sidecar=sidecar,
    )


def test_temporal_safety_missing_terminal_property_rejected(tmp_path: Path) -> None:
    """A missing terminal prop__<property> is rejected (LookupPropertyExists)."""
    sidecar = _make_sidecar(tmp_path, _customer())
    col_decl = _lookup_col("customer_email", "email")
    table_decl = _table_decl(
        "fact_customer_state", "history_interval", "customer", "status"
    )

    with pytest.raises(ExportError, match="prop__email"):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="customer",
            source_grain="history_interval",
            sidecar=sidecar,
        )


def test_temporal_safety_unresolvable_path_rejected(tmp_path: Path) -> None:
    """An unresolvable reference path is rejected (ReferencePathResolvable)."""
    sidecar = _make_sidecar(tmp_path, _widget(), _customer())
    col_decl = _lookup_col("customer_name", "name", to="customer")
    table_decl = _table_decl("fact_widgets", "records", "widget")

    with pytest.raises(
        ExportError, match="no reference path for 'fact_widgets.customer_name': "
    ):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="widget",
            source_grain="history_interval",
            sidecar=sidecar,
        )


def test_temporal_safety_ambiguous_path_rejected(tmp_path: Path) -> None:
    """An ambiguous reference path with no hint is rejected."""
    sidecar = _make_sidecar(tmp_path, _ambiguous_product(), _customer())
    col_decl = _lookup_col("owner_name", "name", to="customer")
    table_decl = _table_decl("fact_products", "records", "product")

    with pytest.raises(
        ExportError, match="no reference path for 'fact_products.owner_name': ambiguous"
    ):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="product",
            source_grain="history_interval",
            sidecar=sidecar,
        )


def test_temporal_safety_scd2_table_rejected(tmp_path: Path) -> None:
    """A lookup column on an scd: type2 table is rejected with the SCD-2 message."""
    sidecar = _make_sidecar(tmp_path, _customer())
    col_decl = _lookup_col("customer_name", "name")
    table_decl = TableDecl(
        name="dim_customer_scd2",
        role="dim",
        key=["record_id"],
        source=SourceDecl(grain="history_interval", kind="customer", property="status"),  # type: ignore[call-arg]
        columns=[_from_col("record_id", "record_id"), col_decl],
        scd="type2",
    )

    with pytest.raises(ExportError, match="scd: type2"):
        check_lookup_temporal_safety(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind="customer",
            source_grain="history_interval",
            sidecar=sidecar,
        )


# ---------------------------------------------------------------------------
# Temporal-safety wired into resolve_table
# ---------------------------------------------------------------------------


def _build_temporal_emit(tmp_path: Path, name_class: TemporalClass) -> Path:
    """Build a minimal emit for resolve_table temporal-safety tests.

    Produces:
      - records__customer a001 with prop__name (temporal_class as given)
      - history: a001's customer.status row, and its name's when tracked

    Args:
        tmp_path: Directory to write emit artifacts into.
        name_class: temporal_class for prop__name ("constant" or "tracked").
    """
    history = [history_row("customer", "a001", "status", 5, "active")]
    if name_class == "tracked":
        history.append(history_row("customer", "a001", "name", 5, "Alice"))
    return _write(
        tmp_path,
        [_customer(name_class=name_class)],
        {
            "records__customer": [_customer_row("a001", 0, 5, "Alice", None)],
            "history": history,
        },
    )


def test_resolve_table_rejects_tracked_lookup_fact(tmp_path: Path) -> None:
    """resolve_table raises ExportError for a history_interval fact with a
    tracked lookup target."""
    emit_dir = _build_temporal_emit(tmp_path, name_class="tracked")
    with open_emit(emit_dir) as emit:
        table_decl = _fact(
            "fact_customer_status",
            "history_interval",
            "customer",
            [
                _from_col("record_id", "record_id"),
                _from_col("sim_time", "sim_time"),
                _lookup_col("customer_name", "name"),
            ],
            property="status",
        )
        config = DimensionalConfig(tables=[table_decl])
        with pytest.raises(ExportError, match="temporal_class: tracked"):
            resolve_table(
                table_decl,
                config,
                emit.sidecar,
                notice_sink=discard_notice_sink,
                anchor=None,
                election=None,
            )


def test_resolve_table_passes_constant_lookup_fact(tmp_path: Path) -> None:
    """resolve_table passes for a history_interval fact with a constant
    lookup target."""
    emit_dir = _build_temporal_emit(tmp_path, name_class="constant")
    with open_emit(emit_dir) as emit:
        table_decl = _fact(
            "fact_customer_status",
            "history_interval",
            "customer",
            [
                _from_col("record_id", "record_id"),
                _from_col("sim_time", "sim_time"),
                _lookup_col("customer_name", "name"),
            ],
            property="status",
        )
        config = DimensionalConfig(tables=[table_decl])
        src_name = resolve_table(
            table_decl,
            config,
            emit.sidecar,
            notice_sink=discard_notice_sink,
            anchor=None,
            election=None,
        ).source_table_name
    assert src_name == "history"


# ---------------------------------------------------------------------------
# Integration: build_query_specs raises ExportError for tracked lookup fact
# ---------------------------------------------------------------------------


def test_build_query_specs_raises_for_tracked_lookup_fact(tmp_path: Path) -> None:
    """build_query_specs raises ExportError for a tracked lookup target before
    any SQL runs."""
    emit_dir = _build_temporal_emit(tmp_path, name_class="tracked")
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _fact(
                    "fact_customer_status",
                    "history_interval",
                    "customer",
                    [
                        _from_col("record_id", "record_id"),
                        _lookup_col("customer_name", "name"),
                    ],
                    property="status",
                )
            ]
        )
        with pytest.raises(ExportError):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


def _build_mixed_fk_lookup_emit(tmp_path: Path) -> Path:
    """Build an emit where an fk and two lookups share the same hop chain.

    Contains:
      - records__customer: a001 (Alice, gold), a002 (Bob, silver)
      - records__order: j001 → a001, j002 → a002 via prop__customer_id
      - history: each customer's status row at its creation

    All consulted prop__ columns carry temporal_class: constant so lookup
    temporal safety and fk slice-only checks both pass. prop__customer_id's
    ref_index__customer_id sibling resolves to the referenced customer's
    record_index (a001 -> 0, a002 -> 1).
    """
    order = TypeDecl(
        name="order",
        role="fact",
        origins=_LISTED,
        properties=reference_columns(
            "customer_id", "customer", history_tracked=False, temporal_class="constant"
        ),
    )
    return _write(
        tmp_path,
        [_customer(), order],
        {
            "records__customer": [
                _customer_row("a001", 0, 10, "Alice", "gold"),
                _customer_row("a002", 1, 20, "Bob", "silver"),
            ],
            "records__order": [
                {
                    **structural_row("j001", 0, 10, 10, "listed", None),
                    "prop__customer_id": "a001",
                    "ref_index__customer_id": 0,
                },
                {
                    **structural_row("j002", 1, 20, 20, "listed", None),
                    "prop__customer_id": "a002",
                    "ref_index__customer_id": 1,
                },
            ],
            "history": [
                history_row("customer", "a001", "status", 10, "active"),
                history_row("customer", "a002", "status", 20, "active"),
            ],
        },
    )


def test_mixed_fk_and_two_lookups_share_hop_chain_no_collision(
    tmp_path: Path,
) -> None:
    """An fk and two lookups on one table share a hop chain without colliding.

    The per-column alias namespacing is proven separately for two FKs
    (test_fk.py) and two lookups (above); this pins that the two column
    *kinds* mixed on one table — all traversing the same prop__customer_id
    hop — still emit distinct aliases and resolve correct, fan-out-free values.
    """
    emit_dir = _build_mixed_fk_lookup_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        dim_customer = TableDecl(
            name="dim_customer",
            role="dim",
            scd="type1",
            key=["record_id"],
            source=SourceDecl(grain="records", kind="customer"),
            columns=[_from_col("record_id", "record_id")],
        )
        config = DimensionalConfig(
            tables=[
                dim_customer,
                _fact(
                    "fact_order",
                    "records",
                    "order",
                    [
                        _from_col("record_id", "record_id"),
                        ColumnDecl(
                            name="customer_id",
                            fk=FkClause(to="dim_customer", via="reference"),
                        ),
                        _lookup_col("customer_name", "name", to="customer"),
                        _lookup_col("customer_tier", "tier", to="customer"),
                    ],
                ),
            ]
        )
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_order")

        # Each column kind keeps its own alias namespace
        assert '"_fk_customer_id_rp"' in fact_spec.sql
        assert f'"{_deriv_alias("customer_name")}"' in fact_spec.sql
        assert f'"{_deriv_alias("customer_tier")}"' in fact_spec.sql

        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    # Fan-out-free: one output row per order
    assert rows["record_id"] == ["j001", "j002"]
    assert rows["customer_id"] == ["a001", "a002"]
    assert rows["customer_name"] == ["Alice", "Bob"]
    assert rows["customer_tier"] == ["gold", "silver"]


def test_build_query_specs_deterministic_sql_lookup(tmp_path: Path) -> None:
    """Two build_query_specs calls on the same emit+config yield byte-identical SQL."""
    emit_dir = _build_temporal_emit(tmp_path, name_class="constant")
    with open_emit(emit_dir) as emit:
        config = DimensionalConfig(
            tables=[
                _fact(
                    "fact_customer_status",
                    "history_interval",
                    "customer",
                    [
                        _from_col("record_id", "record_id"),
                        _lookup_col("customer_name", "name"),
                    ],
                    property="status",
                )
            ]
        )
        specs1 = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        specs2 = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

    sql1 = next(s.sql for s in specs1 if s.table_name == "fact_customer_status")
    sql2 = next(s.sql for s in specs2 if s.table_name == "fact_customer_status")
    assert sql1 == sql2

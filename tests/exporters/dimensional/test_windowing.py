"""Unit tests for exporters/dimensional/windowing.py.

The delivery classifier per column form, KeyColumnsStable, WindowKeyDuplicate,
and the delta composer — each against the spanning fixture's sidecar
(`_spanning.py`; witness rows in its module docstring), the driver-zone world's,
a test-local `write_emit` emit, or a literal relation. On the spanning fixture: `order`
carries the tracked `prop__state__fulfilment` and the constant fixed
references `customer` / `courier`; `customer` the constant `prop__segment` and
the tracked `prop__state__loyalty`; `engine__decision` the constant any-kind
`subject`; `engine__queue` the tracked any-kind `head`; courier
`capacity__holders` is a membership whose members are orders. The order ->
customer path is ambiguous (also via courier -> queue -> head), so FKs into a
customer dim from the order grain name `path: [prop__customer]`. The
end-to-end properties (drip ≡ one-shot, honesty at a cutoff) are
tests/incremental/test_horizon_acceptance.py.
"""

from __future__ import annotations

import copy
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest
from _support.dimensional_export import records_dim
from _support.driver_zone_world import write_driver_zone_world
from _support.emit_rows import history_row, structural_row
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    OriginDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.table_shapes import bare_shape

from exporters.dimensional._spanning import spanning_dimensional_config
from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.config.models import (
    ColumnDecl,
    DateRefSpec,
    DerivedSpec,
    DimensionalConfig,
    ElapsedSpec,
    FkClause,
    OrdinalSpec,
    PathHop,
    SourceDecl,
    TableDecl,
    TimestampSpec,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.windowing import (
    check_key_columns_stable,
    resolve_upsert_delivery,
    window_delivery_class,
)
from fabulexa_forge.exporters.horizon import compose_window_delta_sql
from fabulexa_forge.exporters.query_spec import ColumnReference, QuerySpec
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import duckdb
    from _support.sidecar_builder import TemporalClass

    from fabulexa_forge.reader.emit import Emit


@pytest.fixture(scope="module")
def emit(spanning_dir: Path) -> Iterator[Emit]:
    with open_emit(spanning_dir) as opened:
        yield opened


@pytest.fixture(scope="module")
def sidecar(emit: Emit) -> Sidecar:
    return emit.sidecar


def _from(name: str, src: str) -> ColumnDecl:
    return ColumnDecl(name=name, **{"from": src})


def _derived(name: str, **spec: object) -> ColumnDecl:
    return ColumnDecl(name=name, derived=DerivedSpec(**spec))


def _spanning_dims() -> list[TableDecl]:
    """The spanning config's dims: `dim_customer`, `dim_gold_customer`
    (`state: {loyalty: gold}`), `dim_staff_courier` (`origin: listed`),
    `dim_agency_courier` and `dim_order`."""
    dimensional = spanning_dimensional_config().dimensional
    assert dimensional is not None
    return [table for table in dimensional.tables if table.role == "dim"]


_SPANNING_DIMS = _spanning_dims()


def _dim_named(name: str) -> TableDecl:
    return next(table for table in _SPANNING_DIMS if table.name == name)


def _config(*tables: TableDecl) -> DimensionalConfig:
    """The spanning dims (but those `tables` names) and `tables`."""
    names = {table.name for table in tables}
    spanning = [table for table in _SPANNING_DIMS if table.name not in names]
    return DimensionalConfig(tables=[*spanning, *tables])


_ANCHOR = EffectiveAnchor(
    start_instant=datetime.fromisoformat("2024-01-01T00:00:00+00:00"),
    timezone=ZoneInfo("UTC"),
)


def _records_fact(
    *columns: ColumnDecl,
    kind: str = "order",
    key: list[str] | None = None,
    **source: object,
) -> TableDecl:
    """A records fact over `kind` keyed on `id` (`from: record_id`) unless
    `key` is given."""
    return TableDecl(
        name="fact",
        role="fact",
        source=SourceDecl(grain="records", kind=kind, **source),
        key=key or ["id"],
        columns=[_from("id", "record_id"), *columns],
    )


def _dim_customer(**source: object) -> TableDecl:
    """A type-1 customer dim keyed on `id`; `source` adds to the records grain
    (or replaces it, under `grain`)."""
    return TableDecl(
        name="dim_test_customer",
        role="dim",
        scd="type1",
        source=SourceDecl(**{"grain": "records", "kind": "customer", **source}),
        key=["id"],
        columns=[_from("id", "record_id")],
    )


def _classify(table: TableDecl, sidecar: Sidecar) -> str:
    return window_delivery_class(table, _config(table), sidecar)


# ---------------------------------------------------------------------------
# window_delivery_class — the snapshot conditions
# ---------------------------------------------------------------------------


def test_type1_dim_is_snapshot(sidecar: Sidecar) -> None:
    assert (
        window_delivery_class(_dim_named("dim_customer"), _config(), sidecar)
        == "snapshot"
    )


def test_mutable_where_is_snapshot(sidecar: Sidecar) -> None:
    """A records `state` selector on a tracked lifecycle can shrink the row set."""
    table = _records_fact(state={"fulfilment": "delivered"})
    assert _classify(table, sidecar) == "snapshot"


def test_constant_where_is_not_snapshot(sidecar: Sidecar) -> None:
    """A `where` on a constant property is fixed at creation: prefix-monotone."""
    table = _records_fact(
        _from("segment", "prop__segment"),
        kind="customer",
        where={"prop__segment": "retail"},
    )
    assert _classify(table, sidecar) == "append"


# ---------------------------------------------------------------------------
# window_delivery_class — the horizon-invariance reading per column form
# ---------------------------------------------------------------------------


def _channel_case(kind: str, column: ColumnDecl, expected: str) -> object:
    """One records-grain channel case over `kind`, id'd by column and class."""
    return pytest.param(kind, column, expected, id=f"{column.name}-{expected}")


@pytest.mark.parametrize(
    ("kind", "column", "expected"),
    [
        _channel_case("customer", _from("segment", "prop__segment"), "append"),
        _channel_case("order", _from("created", "created_sim_time"), "append"),
        _channel_case("order", _from("customer_ref", "prop__customer"), "append"),
        _channel_case("order", _from("customer_idx", "ref_index__customer"), "append"),
        _channel_case("order", _from("state", "prop__state__fulfilment"), "upsert"),
        _channel_case("order", _from("active", "active"), "upsert"),
        _channel_case("order", _from("deactivated_at", "deactivated_at"), "upsert"),
        _channel_case("order", _from("mutated_at", "last_mutation_sim_time"), "upsert"),
        _channel_case(
            "order",
            _derived("created_at", timestamp=TimestampSpec(source="created_sim_time")),
            "append",
        ),
        _channel_case(
            "order",
            _derived(
                "mutated_ts", timestamp=TimestampSpec(source="last_mutation_sim_time")
            ),
            "upsert",
        ),
        _channel_case("order", ColumnDecl(name="placeholder", null=True), "append"),
        _channel_case(
            "engine__decision", _from("subject_kind", "ref_kind__subject"), "append"
        ),
        _channel_case(
            "engine__decision", _from("subject_idx", "ref_index__subject"), "append"
        ),
        _channel_case("engine__queue", _from("head_kind", "ref_kind__head"), "upsert"),
        _channel_case("engine__queue", _from("head_idx", "ref_index__head"), "upsert"),
    ],
)
def test_records_grain_channels(
    sidecar: Sidecar, kind: str, column: ColumnDecl, expected: str
) -> None:
    assert _classify(_records_fact(column, kind=kind), sidecar) == expected


def test_ordinal_by_grain_time_key_is_invariant(sidecar: Sidecar) -> None:
    table = _records_fact(
        _from("created", "created_sim_time"),
        _derived("seq", ordinal=OrdinalSpec(partition_by="id", order_by="created")),
    )
    assert _classify(table, sidecar) == "append"


def test_ordinal_by_mutable_column_varies(sidecar: Sidecar) -> None:
    table = _records_fact(
        _from("mutated", "last_mutation_sim_time"),
        _derived("seq", ordinal=OrdinalSpec(partition_by="id", order_by="mutated")),
    )
    assert _classify(table, sidecar) == "upsert"


def test_ordinal_partitioned_by_mutable_column_varies(sidecar: Sidecar) -> None:
    table = _records_fact(
        _from("created", "created_sim_time"),
        _from("state", "prop__state__fulfilment"),
        _derived("seq", ordinal=OrdinalSpec(partition_by="state", order_by="created")),
    )
    assert _classify(table, sidecar) == "upsert"


# ---------------------------------------------------------------------------
# window_delivery_class — date_ref: channel is its source's, both shapes
# ---------------------------------------------------------------------------


def test_date_ref_instant_over_created_sim_time_is_append(sidecar: Sidecar) -> None:
    """A `date_ref` instant shape over the grain's raw time key is invariant."""
    table = _records_fact(
        ColumnDecl(name="created_key", date_ref=DateRefSpec(source="created_sim_time"))
    )
    assert _classify(table, sidecar) == "append"


def test_date_ref_instant_over_deactivated_at_is_upsert(sidecar: Sidecar) -> None:
    """A `date_ref` instant shape over a mutable structural source varies."""
    table = _records_fact(
        ColumnDecl(
            name="deactivated_key", date_ref=DateRefSpec(source="deactivated_at")
        )
    )
    assert _classify(table, sidecar) == "upsert"


def test_date_ref_parse_over_tracked_property_on_dim_is_upsert(
    sidecar: Sidecar,
) -> None:
    """A `date_ref` parse shape over a tracked property on an unversioned dim
    varies -- the same reading a tracked `from` carries."""
    table = TableDecl(
        name="dim_order_state",
        role="dim",
        source=SourceDecl(grain="records", kind="order"),
        key=["order_id"],
        columns=[
            _from("order_id", "record_id"),
            ColumnDecl(
                name="state_date_key",
                date_ref=DateRefSpec(
                    **{"from": "prop__state__fulfilment"}, format="%Y-%m-%d"
                ),
            ),
        ],
    )
    assert window_delivery_class(table, _config(table), sidecar) == "upsert"


def test_elapsed_varies(sidecar: Sidecar) -> None:
    table = TableDecl(
        name="fact",
        role="fact",
        source=SourceDecl(
            grain="history_point",
            kind="order",
            property="state__fulfilment",
            where={"value": "delivered"},
        ),
        key=["order_id"],
        columns=[
            _from("order_id", "record_id"),
            _derived(
                "lead_hours",
                elapsed=ElapsedSpec(
                    correlate_on="record_id",
                    other_where={"value": "placed"},
                    start_source="sim_time",
                    end_source="sim_time",
                    unit="hours",
                ),
            ),
        ],
    )
    assert _classify(table, sidecar) == "upsert"


def test_history_point_is_append(sidecar: Sidecar) -> None:
    table = TableDecl(
        name="fact",
        role="fact",
        source=SourceDecl(
            grain="history_point", kind="order", property="state__fulfilment"
        ),
        key=["order_id", "at"],
        columns=[
            _from("order_id", "record_id"),
            _from("at", "sim_time"),
            _from("state", "value"),
        ],
    )
    assert _classify(table, sidecar) == "append"


def test_history_interval_end_varies(sidecar: Sidecar) -> None:
    table = TableDecl(
        name="fact",
        role="fact",
        source=SourceDecl(
            grain="history_interval", kind="order", property="state__fulfilment"
        ),
        key=["order_id", "start"],
        columns=[
            _from("order_id", "record_id"),
            _from("start", "sim_time"),
            _from("end", "lead_sim_time"),
        ],
    )
    assert _classify(table, sidecar) == "upsert"


def _membership_fact(*columns: ColumnDecl, key: list[str] | None = None) -> TableDecl:
    """A fact over courier `capacity__holders`, keyed on owner and join time
    unless `key` is given."""
    return TableDecl(
        name="fact",
        role="fact",
        source=SourceDecl(
            grain="membership", kind="courier", property="capacity__holders"
        ),
        key=key or ["courier_id", "joined"],
        columns=[
            _from("courier_id", "record_id"),
            _from("joined", "joined_sim_time"),
            *columns,
        ],
    )


def test_membership_grain_open_end_varies(sidecar: Sidecar) -> None:
    assert (
        _classify(_membership_fact(_from("left", "left_sim_time")), sidecar) == "upsert"
    )
    assert (
        _classify(_membership_fact(_from("claim", "elem__claim")), sidecar) == "append"
    )


def test_membership_fk_on_membership_grain_is_invariant(sidecar: Sidecar) -> None:
    table = _membership_fact(
        ColumnDecl(
            name="order_id",
            fk=FkClause(to="dim_order", via="membership", member_field="subject"),
        )
    )
    assert _classify(table, sidecar) == "append"


def test_membership_fk_on_records_grain_varies(sidecar: Sidecar) -> None:
    table = _records_fact(
        ColumnDecl(
            name="order_id",
            fk=FkClause(
                to="dim_order",
                via="membership",
                property="capacity__holders",
                member_field="subject",
            ),
        ),
        kind="courier",
    )
    assert _classify(table, sidecar) == "upsert"


def test_reference_fk_over_constant_hop_is_invariant(sidecar: Sidecar) -> None:
    table = _records_fact(
        ColumnDecl(
            name="customer_id",
            fk=FkClause(to="dim_customer", via="reference", path=["prop__customer"]),
        )
    )
    assert _classify(table, sidecar) == "append"


def test_scd2_dim_tracked_read_is_invariant_valid_to_is_not(sidecar: Sidecar) -> None:
    base = [
        _from("customer_id", "record_id"),
        _from("loyalty", "prop__state__loyalty"),
        _derived("valid_from", scd_window="valid_from"),
    ]
    without_valid_to = TableDecl(
        name="dim_customer_loyalty",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="customer"),
        key=["customer_id", "valid_from"],
        columns=base,
    )
    with_valid_to = without_valid_to.model_copy(
        update={"columns": [*base, _derived("valid_to", scd_window="valid_to")]}
    )
    assert _classify(without_valid_to, sidecar) == "append"
    assert _classify(with_valid_to, sidecar) == "upsert"


def _scd2_customer_dim(key: list[str], *bound_keys: str) -> TableDecl:
    """A type-2 customer dim with its `valid_from` window and one bound-shape
    `date_ref` `<bound>_key` column per name in `bound_keys`."""
    return TableDecl(
        name="dim_customer_loyalty",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="customer"),
        key=key,
        columns=[
            _from("customer_id", "record_id"),
            _derived("valid_from", scd_window="valid_from"),
            *(
                ColumnDecl(name=f"{bound}_key", date_ref=DateRefSpec(scd_window=bound))
                for bound in bound_keys
            ),
        ],
    )


def test_date_ref_bound_valid_from_key_is_append(sidecar: Sidecar) -> None:
    """A bound-shape `date_ref` `valid_from` key classifies like its
    `derived: scd_window` sibling: invariant."""
    table = _scd2_customer_dim(["customer_id", "valid_from"], "valid_from")
    assert _classify(table, sidecar) == "append"


def test_date_ref_bound_valid_to_key_is_upsert(sidecar: Sidecar) -> None:
    """Adding a bound-shape `date_ref` `valid_to` key varies -- upsert."""
    table = _scd2_customer_dim(["customer_id", "valid_from"], "valid_from", "valid_to")
    assert _classify(table, sidecar) == "upsert"


# ---------------------------------------------------------------------------
# KeyColumnsStable
# ---------------------------------------------------------------------------


def test_key_on_interval_end_refused(sidecar: Sidecar) -> None:
    table = _membership_fact(_from("left", "left_sim_time"), key=["courier_id", "left"])
    with pytest.raises(
        ExportError, match=r"key column 'left'.*interval end left_sim_time"
    ):
        check_key_columns_stable(table, _config(table), sidecar)


def test_key_on_tracked_property_refused(sidecar: Sidecar) -> None:
    table = _records_fact(
        _from("state", "prop__state__fulfilment"), key=["id", "state"]
    )
    with pytest.raises(
        ExportError, match=r"key column 'state'.*tracked property 'state__fulfilment'"
    ):
        check_key_columns_stable(table, _config(table), sidecar)


def test_key_on_date_ref_deactivated_at_refused(sidecar: Sidecar) -> None:
    """A `date_ref` over a mutable structural source in `key` is refused,
    naming the varying source -- KeyColumnsStable reads `_channel_variance`
    exactly as any other column mode."""
    table = _records_fact(
        ColumnDecl(
            name="deactivated_key", date_ref=DateRefSpec(source="deactivated_at")
        ),
        key=["id", "deactivated_key"],
    )
    with pytest.raises(
        ExportError, match=r"key column 'deactivated_key'.*deactivated_at"
    ):
        check_key_columns_stable(table, _config(table), sidecar)


def test_key_on_date_ref_created_sim_time_accepted(sidecar: Sidecar) -> None:
    """A `date_ref` over the grain's raw time key in `key` is accepted --
    invariant like any other carry of `created_sim_time`."""
    table = _records_fact(
        ColumnDecl(name="created_key", date_ref=DateRefSpec(source="created_sim_time")),
        key=["id", "created_key"],
    )
    check_key_columns_stable(table, _config(table), sidecar)  # must not raise


def test_key_on_date_ref_bound_valid_from_accepted(sidecar: Sidecar) -> None:
    """A bound-shape `date_ref` `valid_from` key beside the `scd_window`
    column is accepted -- both invariant."""
    table = _scd2_customer_dim(["customer_id", "valid_from_key"], "valid_from")
    check_key_columns_stable(table, _config(table), sidecar)  # must not raise


def test_key_on_date_ref_bound_valid_to_refused(sidecar: Sidecar) -> None:
    """A bound-shape `date_ref` `valid_to` key is refused -- it closes on
    the next version, so it cannot identify a row for the whole run."""
    table = _scd2_customer_dim(["customer_id", "valid_to_key"], "valid_to")
    with pytest.raises(
        ExportError,
        match="is the SCD-2 valid_to bound, closed by the next version",
    ):
        check_key_columns_stable(table, _config(table), sidecar)


def test_stable_key_passes(sidecar: Sidecar) -> None:
    table = _membership_fact(_from("left", "left_sim_time"))
    check_key_columns_stable(table, _config(table), sidecar)


def test_snapshot_table_unstable_key_refused(sidecar: Sidecar) -> None:
    """KeyColumnsStable is always-on: a snapshot table keyed on a mutable
    column refuses too — the delivery class no longer gates the rule."""
    table = _records_fact(
        _from("state", "prop__state__fulfilment"),
        key=["state"],
        state={"fulfilment": "delivered"},
    )
    with pytest.raises(
        ExportError, match=r"key column 'state'.*tracked property 'state__fulfilment'"
    ):
        check_key_columns_stable(table, _config(table), sidecar)


# ---------------------------------------------------------------------------
# Identity siblings and identity columns in a key (claims 43, 45)
# ---------------------------------------------------------------------------


def test_key_on_constant_any_kind_siblings_accepted(sidecar: Sidecar) -> None:
    """`ref_kind__subject` / `ref_index__subject` follow the constant
    `subject`: admitted in a key beside it (claim 43)."""
    table = _records_fact(
        _from("subject", "prop__subject"),
        _from("subject_kind", "ref_kind__subject"),
        _from("subject_idx", "ref_index__subject"),
        kind="engine__decision",
        key=["id", "subject_kind", "subject_idx"],
    )
    check_key_columns_stable(table, _config(table), sidecar)  # must not raise


def test_key_on_tracked_any_kind_sibling_refused(sidecar: Sidecar) -> None:
    """`ref_index__head` follows the tracked `head`: refused in a key beside
    it, naming the sibling (claim 43)."""
    table = _records_fact(
        _from("head", "prop__head"),
        _from("head_idx", "ref_index__head"),
        kind="engine__queue",
        key=["id", "head_idx"],
    )
    with pytest.raises(
        ExportError,
        match=r"key column 'head_idx'.*reads identity sibling of 'head',"
        r" which is not constant",
    ):
        check_key_columns_stable(table, _config(table), sidecar)


def test_key_on_records_identity_columns_accepted(sidecar: Sidecar) -> None:
    """`origin`, `origin_number` and `record_index` are set once at creation:
    admitted in a records key (claim 45)."""
    table = _records_fact(
        _from("origin", "origin"),
        _from("origin_number", "origin_number"),
        _from("record_index", "record_index"),
        key=["origin", "origin_number", "record_index"],
    )
    check_key_columns_stable(table, _config(table), sidecar)  # must not raise


def test_key_on_membership_join_index_accepted(sidecar: Sidecar) -> None:
    """`join_index` is verbatim under truncation: admitted in a membership key
    (claim 45)."""
    table = _membership_fact(
        _from("join_index", "join_index"), key=["courier_id", "joined", "join_index"]
    )
    check_key_columns_stable(table, _config(table), sidecar)  # must not raise


# ---------------------------------------------------------------------------
# An fk's destination population (claim 46)
# ---------------------------------------------------------------------------


def _order_fact_into(destination: TableDecl, *, keyed: bool) -> TableDecl:
    """An order fact with a reference fk `dest_key` into `destination` (a
    customer dim through `prop__customer`, else a courier dim), in its key
    iff `keyed`."""
    path = ["prop__customer"] if destination.source.kind == "customer" else None
    return _records_fact(
        ColumnDecl(
            name="dest_key",
            fk=FkClause(to=destination.name, via="reference", path=path),
        ),
        key=["id", "dest_key"] if keyed else None,
    )


_INVARIANT_DESTINATIONS = [
    pytest.param(_dim_named("dim_staff_courier"), id="origin_where"),
    pytest.param(_dim_customer(where={"prop__segment": "retail"}), id="constant_where"),
]

_VARYING_DESTINATIONS = [
    pytest.param(_dim_named("dim_gold_customer"), id="tracked_where"),
    pytest.param(_dim_customer(where={"active": "true"}), id="active_where"),
    pytest.param(
        _dim_customer(grain="history_interval", property="state__loyalty"),
        id="history_interval",
    ),
]


@pytest.mark.parametrize("destination", _INVARIANT_DESTINATIONS)
def test_fk_into_invariant_population_is_append(
    sidecar: Sidecar, destination: TableDecl
) -> None:
    """A destination filtered only on columns fixed at creation admits a
    target at its creation: the fk is invariant, a key and 'append'."""
    keyed = _order_fact_into(destination, keyed=True)
    config = _config(destination, keyed)
    check_key_columns_stable(keyed, config, sidecar)  # must not raise
    assert window_delivery_class(keyed, config, sidecar) == "append"


@pytest.mark.parametrize("destination", _VARYING_DESTINATIONS)
def test_fk_into_varying_population_refused_as_key_and_upsert(
    sidecar: Sidecar, destination: TableDecl
) -> None:
    """A destination whose population may admit the target later (a `where`
    on a changing column, a history grain): refused in a key by
    KeyColumnsStable, the table delivered 'upsert'."""
    keyed = _order_fact_into(destination, keyed=True)
    unkeyed = _order_fact_into(destination, keyed=False)
    with pytest.raises(
        ExportError,
        match=r"key column 'dest_key'.*the target may enter the destination's"
        r" population later",
    ):
        check_key_columns_stable(keyed, _config(destination, keyed), sidecar)
    config = _config(destination, unkeyed)
    assert window_delivery_class(unkeyed, config, sidecar) == "upsert"


# ---------------------------------------------------------------------------
# A value fk: the row's own value never changes, its further hops may
# ---------------------------------------------------------------------------


def _value_fact(
    kind: str, prop: str, to: str, path: list[str | PathHop] | None = None
) -> TableDecl:
    """A `history_point` fact over `kind`'s `prop`, its value fk `dest_key`
    into `to` in its key; every other column is invariant."""
    return TableDecl(
        name="fact",
        role="fact",
        source=SourceDecl(grain="history_point", kind=kind, property=prop),
        key=["id", "at", "dest_key"],
        columns=[
            _from("id", "record_id"),
            _from("at", "sim_time"),
            ColumnDecl(name="dest_key", fk=FkClause(to=to, via="value", path=path)),
        ],
    )


_NO_FURTHER_HOP = _value_fact("engine__queue", "head", "dim_customer")
_CONSTANT_FURTHER_HOP = _value_fact(
    "engine__queue",
    "head",
    "dim_customer",
    [PathHop(column="prop__head", kind="order"), "prop__customer"],
)

_INVARIANT_VALUE_FACTS = [
    pytest.param(_NO_FURTHER_HOP, id="no_further_hop"),
    pytest.param(_CONSTANT_FURTHER_HOP, id="constant_further_hop"),
]


@pytest.mark.parametrize("table", _INVARIANT_VALUE_FACTS)
def test_value_fk_into_unfiltered_destination_is_append(
    sidecar: Sidecar, table: TableDecl
) -> None:
    """A value fk over the tracked `head` is invariant when no further hop is
    tracked: the row's value is history, not the record's cell."""
    assert _classify(table, sidecar) == "append"


@pytest.mark.parametrize("table", _INVARIANT_VALUE_FACTS)
def test_value_fk_into_unfiltered_destination_accepted_in_key(
    sidecar: Sidecar, table: TableDecl
) -> None:
    """The same value fks are admitted in `key`."""
    check_key_columns_stable(table, _config(table), sidecar)  # must not raise


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        pytest.param(_CONSTANT_FURTHER_HOP, "upsert", id="further_hop"),
        pytest.param(_NO_FURTHER_HOP, "append", id="no_further_hop"),
    ],
)
def test_value_fk_over_emit_not_declaring_history_tracked(
    sidecar: Sidecar, table: TableDecl, expected: str
) -> None:
    """Where no column declares `history_tracked`, even a constant further hop
    varies; a value fk with none reads no records cell and stays invariant."""
    raw = copy.deepcopy(dict(sidecar.raw))
    tables = raw["tables"]
    assert isinstance(tables, list)
    for entry in tables:
        for column in entry["columns"]:
            column.pop("history_tracked", None)
    assert _classify(table, Sidecar.from_raw(raw)) == expected


def test_value_fk_into_tracked_where_destination_is_upsert(sidecar: Sidecar) -> None:
    """A destination filtered on a tracked column may admit the value's target
    later."""
    table = _value_fact("engine__queue", "head", "dim_gold_customer")
    assert _classify(table, sidecar) == "upsert"


def _mentor_zone_case(dest: Path) -> tuple[TableDecl, DimensionalConfig, Sidecar]:
    """The driver-zone world's `mentor` value fk into a zone dim, whose
    further hop is the mentor's tracked `zone`."""
    fact = _value_fact("driver", "mentor", "dim_zone")
    dim_zone = TableDecl.model_validate(
        records_dim("dim_zone", "zone_market", "record_id")
    )
    with open_emit(write_driver_zone_world(dest)) as opened:
        return fact, DimensionalConfig(tables=[dim_zone, fact]), opened.sidecar


def test_value_fk_over_tracked_further_hop_is_upsert(tmp_path: Path) -> None:
    """The mentor's zone is read from its records cell, which can move."""
    assert window_delivery_class(*_mentor_zone_case(tmp_path)) == "upsert"


def test_value_fk_over_tracked_further_hop_refused_in_key(tmp_path: Path) -> None:
    """The same value fk is refused in `key`, naming the further hop."""
    with pytest.raises(
        ExportError,
        match=r"key column 'dest_key'.*fk hop 'prop__zone' is a tracked reference",
    ):
        check_key_columns_stable(*_mentor_zone_case(tmp_path))


# ---------------------------------------------------------------------------
# temporal_class: constant — the constancy admission (key, channel, fk hop)
#
# A projection-minted presentation column is temporal_class: constant WITH
# history_tracked: true (its history holds only its genesis row); the gates
# key constancy on temporal_class, not the SCD class. Test-local emits — the
# spanning fixture carries no constant+tracked column.
# ---------------------------------------------------------------------------


def _strip_tail_number_temporal_pair(sidecar: dict[str, object]) -> dict[str, object]:
    """Drop both temporal attributes from aircraft's `prop__tail_number`, and
    its seed from the `history` row count (`_drop_tail_number_history`)."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == "records__aircraft":
            for column in table["columns"]:
                if column["name"] == "prop__tail_number":
                    del column["history_tracked"], column["temporal_class"]
        if table["name"] == "history":
            table["rows"] -= 1
    return sidecar


def _drop_tail_number_history(conn: duckdb.DuckDBPyConnection) -> None:
    """Drop `prop__tail_number`'s seed: a property declaring no
    `history_tracked` carries no `history` series."""
    conn.execute(
        "DELETE FROM history WHERE kind = 'aircraft' AND property = 'tail_number'"
    )


_BARE_TAIL_NUMBER = Defect(
    name="prop__tail_number declares neither temporal attribute",
    sidecar=_strip_tail_number_temporal_pair,
    database=_drop_tail_number_history,
)


def _aircraft_sidecar(
    dest: Path, *, hop_class: TemporalClass = "constant", defect: Defect | None = None
) -> Sidecar:
    """aircraft (constant+tracked tail_number, tracked status) <- flight
    (reference hop prop__aircraft_id, constant+tracked or plain tracked); one
    record of each kind at 0, each tracked property seeded at its creation."""
    listed = (OriginDecl("listed", "listed"),)
    aircraft = TypeDecl(
        name="aircraft",
        role="dimension",
        origins=listed,
        properties=(
            prop_column(
                "prop__tail_number",
                "VARCHAR",
                history_tracked=True,
                temporal_class="constant",
            ),
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )
    flight = TypeDecl(
        name="flight",
        role="fact",
        origins=listed,
        properties=reference_columns(
            "aircraft_id", "aircraft", history_tracked=True, temporal_class=hop_class
        ),
    )
    rows = {
        "records__aircraft": [
            {
                **structural_row("aircraft-1", 0, 0, 0, "listed", None),
                "prop__tail_number": "N101",
                "prop__status": "in_service",
            }
        ],
        "records__flight": [
            {
                **structural_row("flight-1", 0, 0, 0, "listed", None),
                "prop__aircraft_id": "aircraft-1",
                "ref_index__aircraft_id": 0,
            }
        ],
        "history": [
            history_row("aircraft", "aircraft-1", "tail_number", 0, "N101"),
            history_row("aircraft", "aircraft-1", "status", 0, "in_service"),
            history_row("flight", "flight-1", "aircraft_id", 0, "aircraft-1"),
        ],
    }
    write_emit(dest, types=(aircraft, flight), rows=rows, defect=defect)
    with open_emit(dest) as opened:
        return opened.sidecar


_DIM_AIRCRAFT = TableDecl(
    name="dim_aircraft",
    role="dim",
    scd="type1",
    source=SourceDecl(grain="records", kind="aircraft"),
    key=["tail_number"],
    columns=[
        _from("tail_number", "prop__tail_number"),
        _from("status", "prop__status"),
    ],
)


def _flight_fact() -> TableDecl:
    return TableDecl(
        name="fact_flight",
        role="fact",
        source=SourceDecl(grain="records", kind="flight"),
        key=["flight_id", "aircraft_key"],
        columns=[
            _from("flight_id", "record_id"),
            ColumnDecl(
                name="aircraft_key", fk=FkClause(to="dim_aircraft", via="reference")
            ),
        ],
    )


def test_key_on_constant_tracked_property_accepted(tmp_path: Path) -> None:
    """A temporal_class: constant key passes whatever its history_tracked flag."""
    sidecar = _aircraft_sidecar(tmp_path)
    check_key_columns_stable(
        _DIM_AIRCRAFT, DimensionalConfig(tables=[_DIM_AIRCRAFT]), sidecar
    )  # must not raise


def test_constant_tracked_property_channel_is_invariant(tmp_path: Path) -> None:
    """The delivery classifier shares the reading: a constant+tracked carry
    never demotes a table from 'append'."""
    sidecar = _aircraft_sidecar(tmp_path)
    table = TableDecl(
        name="fact_aircraft",
        role="fact",
        source=SourceDecl(grain="records", kind="aircraft"),
        key=["aircraft_id"],
        columns=[
            _from("aircraft_id", "record_id"),
            _from("tail_number", "prop__tail_number"),
        ],
    )
    assert (
        window_delivery_class(table, DimensionalConfig(tables=[table]), sidecar)
        == "append"
    )


def test_constant_tracked_fk_hop_is_invariant(tmp_path: Path) -> None:
    """A reference fk over a constant+tracked hop is horizon-invariant, as a
    key and for the classifier."""
    sidecar = _aircraft_sidecar(tmp_path)
    fact = _flight_fact()
    config = DimensionalConfig(tables=[_DIM_AIRCRAFT, fact])
    check_key_columns_stable(fact, config, sidecar)  # must not raise
    assert window_delivery_class(fact, config, sidecar) == "append"


def test_tracked_non_constant_fk_hop_still_refused(tmp_path: Path) -> None:
    """A tracked, non-constant hop still varies — refused as key, 'upsert'."""
    sidecar = _aircraft_sidecar(tmp_path, hop_class="tracked")
    fact = _flight_fact()
    config = DimensionalConfig(tables=[_DIM_AIRCRAFT, fact])
    with pytest.raises(
        ExportError, match=r"fk hop 'prop__aircraft_id' is a tracked reference"
    ):
        check_key_columns_stable(fact, config, sidecar)
    assert window_delivery_class(fact, config, sidecar) == "upsert"


def test_key_on_tracked_non_constant_property_still_refused(tmp_path: Path) -> None:
    """A tracked, non-constant property stays refused as a key."""
    sidecar = _aircraft_sidecar(tmp_path)
    table = _DIM_AIRCRAFT.model_copy(update={"key": ["status"]})
    with pytest.raises(
        ExportError, match=r"key column 'status'.*tracked property 'status'"
    ):
        check_key_columns_stable(table, DimensionalConfig(tables=[table]), sidecar)


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C13"}),
    reason="prop__tail_number declares neither temporal attribute: the "
    "unknown-constancy key is the test's subject",
)
def test_key_on_property_without_temporal_attributes_refused(tmp_path: Path) -> None:
    """A property declaring neither temporal attribute is of unknown
    constancy — refused, never admitted."""
    sidecar = _aircraft_sidecar(tmp_path, defect=_BARE_TAIL_NUMBER)
    table = _DIM_AIRCRAFT.model_copy(
        update={"columns": [_from("tail_number", "prop__tail_number")]}
    )
    with pytest.raises(
        ExportError, match=r"property 'tail_number' of unknown constancy"
    ):
        check_key_columns_stable(table, DimensionalConfig(tables=[table]), sidecar)


# ---------------------------------------------------------------------------
# WindowKeyDuplicate, the delta composer
# ---------------------------------------------------------------------------


def _literal(rows: str, cols: str) -> str:
    return f"SELECT * FROM (VALUES {rows}) AS t({cols})"


def _end_spec(rows: str, cols: str) -> QuerySpec:
    """A one-part end-horizon spec over literal rows, reading no staged relation."""
    return QuerySpec(
        table_name="fact",
        parts=(_literal(rows, cols),),
        write_mode="upsert",
        shape=bare_shape("fact"),
    )


_KEY_WINDOW = Window(index=0, start_ns=0, end_ns=60, label="w0")


def test_duplicate_key_at_horizon_refused(emit: Emit) -> None:
    """The spanning fixture is unmarked: a repeated key refuses."""
    table = _records_fact()
    with pytest.raises(
        ExportError,
        match=r"key \['id'\] is not unique.*\(1 duplicated key values\)",
    ):
        resolve_upsert_delivery(
            emit,
            table,
            _end_spec("('a'), ('a'), ('b')", "id"),
            _KEY_WINDOW,
            discard_notice_sink,
        )


def test_null_keys_count_as_equal(emit: Emit) -> None:
    table = _records_fact()
    with pytest.raises(ExportError, match="not unique"):
        resolve_upsert_delivery(
            emit,
            table,
            _end_spec("(NULL), (NULL)", "id"),
            _KEY_WINDOW,
            discard_notice_sink,
        )


def test_unique_key_passes(emit: Emit) -> None:
    """A unique key keeps 'upsert' delivery and draws no notice."""
    sink = RecordingNoticeSink()
    delivery = resolve_upsert_delivery(
        emit, _records_fact(), _end_spec("('a'), ('b')", "id"), _KEY_WINDOW, sink
    )
    assert delivery == "upsert"
    assert sink.notices == []


def test_delta_is_ordered_multiset_difference(emit: Emit) -> None:
    end = _literal("(2, 'y'), (1, 'x'), (2, 'y'), (3, NULL)", "k, v")
    start = _literal("(2, 'y'), (3, NULL)", "k, v")
    sql = compose_window_delta_sql(end, start, ["k", "v"])
    assert emit.query(sql, ()) == [(1, "x"), (2, "y")]


# ---------------------------------------------------------------------------
# A windowed compile carries `references` through dataclasses.replace
# ---------------------------------------------------------------------------


def test_windowed_date_ref_references_carried_through_replace(emit: Emit) -> None:
    """A windowed `date_ref`-bearing fact's `QuerySpec.references` survives
    the windowed-compile update site: `_build_windowed_query_specs` derives
    every windowed spec via `dataclasses.replace(end_spec, ...)`, which
    replaces only `sql`/`write_mode`/`upsert_key` and leaves `references`
    (stamped at the underlying full-export compile) untouched."""
    table = _records_fact(
        ColumnDecl(name="created_key", date_ref=DateRefSpec(source="created_sim_time"))
    )
    window = Window(index=0, start_ns=0, end_ns=60, label="w0")
    specs = build_query_specs(
        emit,
        _config(table),
        _ANCHOR,
        window,
        discard_notice_sink,
        base_relations=None,
        tables=None,
    )
    fact_spec = next(s for s in specs if s.table_name == "fact")
    assert dict(fact_spec.references) == {
        "created_key": (ColumnReference("dim_date", "date_key", None, False),)
    }

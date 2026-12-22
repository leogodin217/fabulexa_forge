"""`fk: {via: value}`: a history row's own past reference as a foreign key.

Most tests run on the driver-zone world (`_support.driver_zone_world`, whose
module docstring names every record and its hours): driver d1 stays in z1 from
0, z2 from 10 and z1 again from 30, d2 has no zone from 5 and z3 from 20. The
any-kind ones run on the spanning fixture's `engine__queue.head`: q01's is NULL
throughout; q02's is NULL at 10, `order:o03` at 20 and `customer:k02` at 60.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import delete_record, hand_edited, run_corrupt
from _support.dimensional_export import (
    dimensional_config,
    export_dimensional_tables,
    records_dim,
)
from _support.driver_zone_world import HOUR_NS, history_fact, write_driver_zone_world
from _support.duckdb_introspect import canonical_tables
from _support.notices import discard_notice_sink

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ExportError, FkValueNotReference
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path
    from typing import Literal

    from _support.dimensional_export import DimensionalTables

_ZONE_FK = {"to": "dim_zone", "via": "value"}
_REGION_FK = {"to": "dim_region", "via": "value"}

_PERIOD_HOURS = 15
"""The drip's period: windows [0,15), [15,30) and [30,45) over the tape."""

_MAX_WINDOWS = 10
"""A bound on the drip; reaching it fails the test."""


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The driver-zone world, built once per module."""
    return write_driver_zone_world(tmp_path_factory.mktemp("driver_zone"))


@pytest.fixture(scope="module")
def zone_deleted(world: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The world after a corrupt run deleted z2, which d1's stay at 10 names."""
    return run_corrupt(
        world,
        [delete_record("records__zone_market", "z2")],
        tmp_path_factory.mktemp("zone_deleted") / "out",
        1,
    )


@pytest.fixture(scope="module")
def zone_unrecorded(world: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The world with d1's history row at 10 hand-edited to name z9, which no
    zone record and no orphan key holds."""
    return hand_edited(
        world,
        tmp_path_factory.mktemp("zone_unrecorded") / "out",
        [
            "UPDATE history SET value = 'z9' WHERE kind = 'driver'"
            " AND property = 'zone' AND value = 'z2'"
        ],
    )


def _zone_config(
    surface: str,
    where: Mapping[str, object] | None = None,
    grain: Literal["history_point", "history_interval"] = "history_interval",
    target_key: str | None = None,
) -> dict[str, object]:
    """`dim_zone` keyed by `surface` (narrowed by `where` when given) and
    `fact_stay` over `driver.zone` with its `zone_key` fk into it, which names
    `target_key` when given."""
    zone_fk = _ZONE_FK if target_key is None else {**_ZONE_FK, "target_key": target_key}
    return dimensional_config(
        {"zone_market": surface},
        [
            records_dim("dim_zone", "zone_market", surface, where),
            history_fact(
                "fact_stay", "driver", "zone", {"zone_key": zone_fk}, grain=grain
            ),
        ],
    )


def _region_config() -> dict[str, object]:
    """`dim_region` and `fact_stay` over `driver.zone` with its `region_key` fk
    into it, one hop past the zone."""
    return dimensional_config(
        {"region": "record_id"},
        [
            records_dim("dim_region", "region", "record_id"),
            history_fact("fact_stay", "driver", "zone", {"region_key": _REGION_FK}),
        ],
    )


def _head_keys(
    emit_dir: Path, to_kind: str, path: list[object] | None
) -> dict[tuple[object, object], object]:
    """(queue, sim_time) -> the key a `via: value` fk over
    `engine__queue.head` renders into a dimension over `to_kind`."""
    fk: dict[str, object] = {"to": "dim_target", "via": "value"}
    if path is not None:
        fk["path"] = path
    config = dimensional_config(
        {to_kind: "record_id"},
        [
            records_dim("dim_target", to_kind, "record_id"),
            history_fact("fact_head", "engine__queue", "head", {"target_key": fk}),
        ],
    )
    rows = export_dimensional_tables(emit_dir, config).rows["fact_head"]
    return {(row["id"], row["entered"]): row["target_key"] for row in rows}


def _next_window(emit_dir: Path, config: Mapping[str, object], warehouse: Path) -> str:
    """Drip the next `_PERIOD_HOURS` window of `config` into `warehouse`; its
    status."""
    dripping = ExportConfig.model_validate(
        {**config, "incremental": {"sim_period_ns": _PERIOD_HOURS * HOUR_NS}}
    )
    with open_emit(emit_dir) as emit:
        return export_incremental_next(
            emit,
            dripping,
            warehouse,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        ).status


def _assert_drip_equals_one_shot(
    emit_dir: Path,
    config: Mapping[str, object],
    warehouse: Path,
    expected: set[tuple[object, ...]],
) -> None:
    """`config`'s `fact_stay` holds exactly `expected`, both one-shot and after
    three windows, drained, into `warehouse`."""
    one_shot = export_dimensional_tables(emit_dir, config).rows["fact_stay"]
    assert len(one_shot) == len(expected)
    assert {tuple(row.values()) for row in one_shot} == expected

    statuses: list[str] = []
    while "drained" not in statuses and len(statuses) < _MAX_WINDOWS:
        statuses.append(_next_window(emit_dir, config, warehouse))

    assert statuses == ["emitted", "emitted", "emitted", "drained"]
    dripped = canonical_tables(warehouse)["fact_stay"][1]
    assert len(dripped) == len(expected)
    assert set(dripped) == expected


def _by_hour(
    tables: DimensionalTables, column: str, table: str = "fact_stay"
) -> dict[tuple[object, float], object]:
    """(record, hour entered) -> `column`, one entry per row of `table`."""
    rows = tables.rows[table]
    keyed = {(row["id"], _hour(row["entered"])): row[column] for row in rows}
    assert len(keyed) == len(rows)
    return keyed


def _hour(sim_time: object) -> float:
    """A raw sim-time as hours from the anchor."""
    assert isinstance(sim_time, int)
    return sim_time / HOUR_NS


# ---------------------------------------------------------------------------
# The value is the edge's only reference
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
@pytest.mark.parametrize(
    ("surface", "target_key", "z1", "z2", "z3"),
    [
        pytest.param("record_id", None, "z1", "z2", "z3", id="record_id"),
        pytest.param("record_index", None, 1, 2, 0, id="record_index"),
        pytest.param("presentation_id", None, 102, 103, 101, id="presentation_id"),
        pytest.param(
            "record_id", "presentation_id", 102, 103, 101, id="target_key_over_elected"
        ),
    ],
)
def test_each_stay_renders_its_own_zone(
    world: Path,
    grain: Literal["history_point", "history_interval"],
    surface: str,
    target_key: str | None,
    z1: object,
    z2: object,
    z3: object,
) -> None:
    """Each row carries the key of the zone its own value names, not of the
    zone the driver ends the tape in; an fk's own `target_key` wins over the
    elected surface.

    Guards against: the hop reading the driver's records cell (d1 at 10 renders
    z1); `target_key` ignored on a value edge (record ids render)."""
    config = _zone_config(surface, grain=grain, target_key=target_key)

    tables = export_dimensional_tables(world, config)

    assert _by_hour(tables, "zone_key") == {
        ("d1", 0): z1,
        ("d1", 10): z2,
        ("d1", 30): z1,
        ("d2", 5): None,
        ("d2", 20): z3,
    }


def test_null_value_draws_no_notice(world: Path) -> None:
    """d2's unset zone renders NULL and is not an unresolved reference, under a
    surface whose type could not hold an unresolved id.

    Guards against: a NULL value read as the empty id."""
    tables = export_dimensional_tables(world, _zone_config("record_index"))

    assert _by_hour(tables, "zone_key")["d2", 5] is None
    assert tables.unrenderable == []


def test_zone_outside_the_population_renders_null(world: Path) -> None:
    """A `dim_zone` without z3 leaves d2's stay there NULL and keeps d1's keys.

    Guards against: the population narrowing skipped (d2 at 20 renders z3)."""
    config = _zone_config("record_id", {"record_id": ["z1", "z2"]})

    tables = export_dimensional_tables(world, config)

    assert _by_hour(tables, "zone_key") == {
        ("d1", 0): "z1",
        ("d1", 10): "z2",
        ("d1", 30): "z1",
        ("d2", 5): None,
        ("d2", 20): None,
    }


def test_self_reference_renders_the_other_record(world: Path) -> None:
    """`mentor` references `driver`, the grain's own kind: d1's interval at 10
    carries d2's key, and an unset mentor NULL.

    Guards against: the pathfind starting at the grain's kind, whose zero-hop
    path answers with the record itself."""
    config = dimensional_config(
        {"driver": "record_id"},
        [
            records_dim("dim_driver", "driver", "record_id"),
            history_fact(
                "fact_mentoring",
                "driver",
                "mentor",
                {"mentor_key": {"to": "dim_driver", "via": "value"}},
            ),
        ],
    )

    tables = export_dimensional_tables(world, config)

    assert _by_hour(tables, "mentor_key", "fact_mentoring") == {
        ("d1", 0): None,
        ("d1", 10): "d2",
        ("d2", 5): None,
    }


@pytest.mark.parametrize(
    ("to_kind", "at_20", "at_60"),
    [
        pytest.param("customer", None, "k02", id="customer"),
        pytest.param("order", "o03", None, id="order"),
    ],
)
def test_any_kind_value_keys_only_rows_naming_the_kind(
    spanning_dir: Path, to_kind: str, at_20: str | None, at_60: str | None
) -> None:
    """q02's head keys the destination only on the row naming its kind.

    Guards against: the kind match dropped (o03 renders in the customer key)."""
    assert _head_keys(spanning_dir, to_kind, None) == {
        ("q01", 0): None,
        ("q02", 10): None,
        ("q02", 20): at_20,
        ("q02", 60): at_60,
    }


def test_where_on_value_keeps_each_stays_key_and_end(world: Path) -> None:
    """`where: {value: z1}` keeps d1's two z1 stays, the first still ending at
    10, when d1 left for the z2 stay the filter drops.

    Guards against: the filter applied before the interval ends are read (the
    first stay then ends at 30)."""
    config = dimensional_config(
        {"zone_market": "record_id"},
        [
            records_dim("dim_zone", "zone_market", "record_id"),
            history_fact(
                "fact_stay",
                "driver",
                "zone",
                {"zone_key": _ZONE_FK},
                where={"value": "z1"},
            ),
        ],
    )

    rows = export_dimensional_tables(world, config).rows["fact_stay"]

    assert [tuple(row.values()) for row in rows] == [
        ("d1", 0, 10 * HOUR_NS, "z1"),
        ("d1", 30 * HOUR_NS, None, "z1"),
    ]


def test_type2_zone_joins_one_version_per_stay(world: Path) -> None:
    """The fk into a type-2 `dim_zone` is its durable key: joined on
    `valid_from <= entered < valid_to`, each stay with a zone meets one
    version, d1's at 0 z1's `low` one and at 30 its `high` one.

    Guards against: the hop reading the driver's records cell (d1 at 10 meets
    z1)."""
    dim_zone = {
        "name": "dim_zone",
        "role": "dim",
        "scd": "type2",
        "source": {"grain": "records", "kind": "zone_market"},
        "key": ["zone_id", "valid_from"],
        "columns": [
            {"name": "zone_id", "from": "record_id"},
            {"name": "surge", "from": "prop__surge"},
            {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
            {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
        ],
    }
    config = dimensional_config(
        {"zone_market": "record_id"},
        [dim_zone, history_fact("fact_stay", "driver", "zone", {"zone_key": _ZONE_FK})],
    )

    tables = export_dimensional_tables(world, config)

    joined = [
        (stay["id"], _hour(stay["entered"]), version["zone_id"], version["surge"])
        for stay in tables.rows["fact_stay"]
        for version in tables.rows["dim_zone"]
        if version["zone_id"] == stay["zone_key"]
        and _hour(version["valid_from"]) <= _hour(stay["entered"])
        and (
            version["valid_to"] is None
            or _hour(stay["entered"]) < _hour(version["valid_to"])
        )
    ]
    assert sorted(joined) == [
        ("d1", 0, "z1", "low"),
        ("d1", 10, "z2", "low"),
        ("d1", 30, "z1", "high"),
        ("d2", 20, "z3", "low"),
    ]


# ---------------------------------------------------------------------------
# Further hops past the value
# ---------------------------------------------------------------------------


def test_further_hop_renders_the_stays_region(world: Path) -> None:
    """Without a `path`, `zone` into `dim_region` reads each stay's own zone's
    region.

    Guards against: the relation past the value joined on the driver's records
    cell (d1 at 10 renders r1)."""
    tables = export_dimensional_tables(world, _region_config())

    assert _by_hour(tables, "region_key") == {
        ("d1", 0): "r1",
        ("d1", 10): "r2",
        ("d1", 30): "r1",
        ("d2", 5): None,
        ("d2", 20): "r2",
    }


def test_path_continues_past_an_any_kind_value(spanning_dir: Path) -> None:
    """`head` as an order, then its customer: o03 at 20 gives k01; k02 at 60 is
    no order and gives NULL.

    Guards against: the hops after the value dropped (o03 renders at 20)."""
    path: list[object] = [{"column": "prop__head", "kind": "order"}, "prop__customer"]

    assert _head_keys(spanning_dir, "customer", path) == {
        ("q01", 0): None,
        ("q02", 10): None,
        ("q02", 20): "k01",
        ("q02", 60): None,
    }


# ---------------------------------------------------------------------------
# Unresolved references
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("surface", "expected"),
    [
        pytest.param("record_id", "z2", id="record_id"),
        pytest.param("record_index", 2, id="record_index"),
        pytest.param("presentation_id", 103, id="presentation_id"),
    ],
)
def test_deleted_zone_renders_its_recorded_key(
    zone_deleted: Path, surface: str, expected: object
) -> None:
    """d1's stay at 10 in the deleted z2 renders z2's id, or the key the
    corrupt run recorded for it.

    Guards against: an unresolved value rendered NULL."""
    tables = export_dimensional_tables(zone_deleted, _zone_config(surface))

    assert _by_hour(tables, "zone_key")["d1", 10] == expected
    assert tables.unrenderable == []


def test_deleted_zone_has_no_region(zone_deleted: Path) -> None:
    """Past the deleted z2 there is no records cell to read: d1's stay at 10
    has no region, and its other stays keep theirs.

    Guards against: the relation past the value inner-joined (the stay is
    lost)."""
    tables = export_dimensional_tables(zone_deleted, _region_config())

    assert _by_hour(tables, "region_key") == {
        ("d1", 0): "r1",
        ("d1", 10): None,
        ("d1", 30): "r1",
        ("d2", 5): None,
        ("d2", 20): "r2",
    }


def test_unrecorded_zone_renders_its_id(zone_unrecorded: Path) -> None:
    """An id no record and no orphan key holds renders verbatim under
    `record_id`, with no notice.

    Guards against: an unresolved value rendered NULL."""
    tables = export_dimensional_tables(zone_unrecorded, _zone_config("record_id"))

    assert _by_hour(tables, "zone_key")["d1", 10] == "z9"
    assert tables.unrenderable == []


def test_unrecorded_zone_draws_one_notice_under_an_index(
    zone_unrecorded: Path,
) -> None:
    """Under `record_index` the same id renders NULL and draws one notice
    counting that one row, not d2's unset zone.

    Guards against: the value edge's unrenderable predicate dropped (no
    notice)."""
    tables = export_dimensional_tables(zone_unrecorded, _zone_config("record_index"))

    assert _by_hour(tables, "zone_key")["d1", 10] is None
    assert len(tables.unrenderable) == 1
    assert tables.unrenderable[0].message.startswith(
        "table 'fact_stay' column 'zone_key': 1 reference(s) "
    )


# ---------------------------------------------------------------------------
# The incremental drip
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("grain", "where", "expected"),
    [
        pytest.param(
            "history_interval",
            None,
            [
                ("d1", 0, 10, 1),
                ("d1", 10, 30, 2),
                ("d1", 30, None, 1),
                ("d2", 5, 20, None),
                ("d2", 20, None, 0),
            ],
            id="unfiltered",
        ),
        pytest.param(
            "history_interval",
            {"prop__surge": "low"},
            [
                ("d1", 0, 10, None),
                ("d1", 10, 30, 2),
                ("d1", 30, None, None),
                ("d2", 5, 20, None),
                ("d2", 20, None, 0),
            ],
            id="where",
        ),
        pytest.param(
            "history_point",
            {"prop__surge": "low"},
            [
                ("d1", 0, None),
                ("d1", 10, 2),
                ("d1", 30, None),
                ("d2", 5, None),
                ("d2", 20, 0),
            ],
            id="where_point",
        ),
    ],
)
def test_drained_drip_equals_the_one_shot(
    world: Path,
    tmp_path: Path,
    grain: Literal["history_point", "history_interval"],
    where: dict[str, object] | None,
    expected: list[tuple[object, ...]],
) -> None:
    """Three windows, drained, leave the one-shot's rows. Under the `where`
    (z1 is `low` until 20) the first window delivers d1's stay at 0 with z1's
    key, which a later one must take back; on `history_point` only the fk's
    own variance makes it do so.

    Guards against: a value fk's filtered destination read as invariant (the
    point fact appends the NULL row beside the one with z1's key)."""
    in_ns = {
        (row[0], *(None if t is None else t * HOUR_NS for t in row[1:-1]), row[-1])
        for row in expected
    }
    _assert_drip_equals_one_shot(
        world,
        _zone_config("record_index", where, grain),
        tmp_path / "drip.duckdb",
        in_ns,
    )


def test_two_value_fks_on_one_table(world: Path, tmp_path: Path) -> None:
    """One value keys both `dim_zone` (its fk in the table's `key`) and, one
    hop further, `dim_region`, each column by its own dimension's index.

    Guards against: the two edges of one table sharing a hop chain
    (`region_key` stops at the zone and renders NULL)."""
    stay = history_fact(
        "fact_stay", "driver", "zone", {"zone_key": _ZONE_FK, "region_key": _REGION_FK}
    )
    config = dimensional_config(
        {"zone_market": "record_index", "region": "record_index"},
        [
            records_dim("dim_zone", "zone_market", "record_index"),
            records_dim("dim_region", "region", "record_index"),
            {**stay, "key": ["id", "entered", "zone_key"]},
        ],
    )

    _assert_drip_equals_one_shot(
        world,
        config,
        tmp_path / "drip.duckdb",
        {
            ("d1", 0, 10 * HOUR_NS, 1, 0),
            ("d1", 10 * HOUR_NS, 30 * HOUR_NS, 2, 1),
            ("d1", 30 * HOUR_NS, None, 1, 0),
            ("d2", 5 * HOUR_NS, 20 * HOUR_NS, None, None),
            ("d2", 20 * HOUR_NS, None, 0, 1),
        },
    )


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def _refused_config(source: Mapping[str, object]) -> dict[str, object]:
    """`dim_customer` and a fact over `source` with a `via: value` fk,
    `fact_refused.customer_key`, into it."""
    return dimensional_config(
        {"customer": "record_id"},
        [
            records_dim("dim_customer", "customer", "record_id"),
            {
                "name": "fact_refused",
                "role": "fact",
                "source": dict(source),
                "key": ["id"],
                "columns": [
                    {"name": "id", "from": "record_id"},
                    {
                        "name": "customer_key",
                        "fk": {"to": "dim_customer", "via": "value"},
                    },
                ],
            },
        ],
    )


def _refusal(
    emit_dir: Path, source: Mapping[str, object], warehouse: Path | None
) -> FkValueNotReference:
    """The `FkValueNotReference` `_refused_config(source)` raises: from the
    one-shot export, or from the incremental driver's first window into
    `warehouse` when given."""
    config = _refused_config(source)
    with pytest.raises(FkValueNotReference) as excinfo:
        if warehouse is None:
            export_dimensional_tables(emit_dir, config)
        else:
            _next_window(emit_dir, config, warehouse)
    return excinfo.value


_ROUTES = pytest.mark.parametrize("drip", [False, True], ids=["one_shot", "drip"])
"""A refusal through the one-shot export and through the incremental driver."""


@_ROUTES
@pytest.mark.parametrize(
    "source",
    [
        pytest.param({"grain": "records", "kind": "engine__queue"}, id="records"),
        pytest.param(
            {"grain": "membership", "kind": "engine__queue", "property": "waiters"},
            id="membership",
        ),
        pytest.param(
            {"grain": "journey", "kind": "customer", "lifecycles": ["loyalty"]},
            id="journey",
        ),
    ],
)
def test_grain_without_a_value_refused(
    spanning_dir: Path, tmp_path: Path, source: dict[str, object], drip: bool
) -> None:
    """A grain whose rows carry no history value is refused, naming the column,
    the grain and the two grains that do.

    Guards against: the check run only by the table builder, after the drip
    route reads its window."""
    error = _refusal(spanning_dir, source, tmp_path / "w.duckdb" if drip else None)

    message = str(error)
    assert "'fact_refused.customer_key'" in message
    assert f"grain '{source['grain']}'" in message
    assert "history_point and history_interval" in message


@_ROUTES
def test_property_that_is_no_reference_refused(
    spanning_dir: Path, tmp_path: Path, drip: bool
) -> None:
    """A history grain over `state__loyalty` is refused, naming the column, the
    property and its kind.

    Guards against: the check run only by the table builder, after the drip
    route reads its window."""
    source = {
        "grain": "history_point",
        "kind": "customer",
        "property": "state__loyalty",
    }

    error = _refusal(spanning_dir, source, tmp_path / "w.duckdb" if drip else None)

    message = str(error)
    assert "'fact_refused.customer_key'" in message
    assert "'state__loyalty' of kind 'customer'" in message


def test_slice_only_further_hop_refused(tmp_path: Path) -> None:
    """A hop past the value over a `slice_only` column is refused, naming the
    fk column and the hop's.

    Guards against: the slice-only check returning early on a value edge."""
    write_driver_zone_world(tmp_path, region_class="slice_only")

    with pytest.raises(
        ExportError,
        match=r"'region_key' reads 'records__zone_market\.prop__region' which is"
        r" temporal_class: slice_only",
    ):
        export_dimensional_tables(tmp_path, _region_config())

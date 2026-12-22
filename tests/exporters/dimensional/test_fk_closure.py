"""FK closure over the destination population in the dimensional exporter.

An `fk` into a dim resolves only to a record of the dim's own population: the
distinct `record_id`s of its grain relation (`fk_destination_population_sql`).
A target outside it is `NULL`, on every FK form (`via: reference`,
`via: membership` on a records or a membership grain, the point-in-time
`as_of` form) and every surface. Every test but the surface and duplicate-key
ones runs on the spanning fixture (`_spanning.py`; witness rows in its module
docstring): courier r01 is `listed`, r02 `arrives:agency`; customer k01 is
`gold`, k02 `member`; orders o01/o02 name r01, o03 names r02; o01/o03 name
k01, o02 names k02. The order -> customer path is ambiguous on the spanning
fixture (also via courier -> queue -> head), so FKs into a customer dim from
the order grain name `path: [prop__customer]`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

from fabulexa_forge.config.models import DimensionalConfig
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.errors import ElectedKeyDuplicate
from fabulexa_forge.exporters.dimensional import fk as fk_module
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.populations import (
    fk_destination_population_sql,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_STAFF = {"origin": "listed"}
"""The `where` admitting courier r01 only."""

_AGENCY = {"origin": "arrives:agency"}
"""The `where` admitting courier r02 only."""

_GOLD = {"loyalty": "gold"}
"""The `state` admitting customer k01 only."""

_VIA_CUSTOMER = ["prop__customer"]
"""The order -> customer path hint (the unhinted path is ambiguous)."""


# ---------------------------------------------------------------------------
# Config and compile helpers
# ---------------------------------------------------------------------------


_COURIER_TRACKED = "prop__capacity__allocated"
"""A courier property the spanning emit declares history-tracked; a type-2
courier dim projects it so it has versions to keep."""


def _dim(
    name: str,
    kind: str,
    *,
    scd: str = "type1",
    tracked: tuple[str, ...] = (),
    **source: object,
) -> dict[str, object]:
    """A dim over `kind` keyed on `id` (`from: record_id`), and on its
    `valid_from` window under `scd: type2`, projecting each `tracked` column
    under its own name; `source` adds to the records grain (or replaces it,
    under `grain`)."""
    bounds = ("valid_from", "valid_to") if scd == "type2" else ()
    return {
        "name": name,
        "role": "dim",
        "scd": scd,
        "source": {"grain": "records", "kind": kind, **source},
        "key": ["id", *bounds[:1]],
        "columns": [
            {"name": "id", "from": "record_id"},
            *({"name": column, "from": column} for column in tracked),
            *({"name": bound, "derived": {"scd_window": bound}} for bound in bounds),
        ],
    }


def _fact(kind: str, *columns: dict[str, object]) -> dict[str, object]:
    """`fact` over `kind`'s records keyed on `id` (`from: record_id`), plus
    `columns`."""
    return {
        "name": "fact",
        "role": "fact",
        "source": {"grain": "records", "kind": kind},
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}, *columns],
    }


def _waiters_fact(*columns: dict[str, object]) -> dict[str, object]:
    """`fact` over the `engine__queue` `waiters` membership grain, keyed on
    (`id`, `join_index`), plus `columns`."""
    return {
        "name": "fact",
        "role": "fact",
        "source": {
            "grain": "membership",
            "kind": "engine__queue",
            "property": "waiters",
        },
        "key": ["id", "join_index"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "join_index", "from": "join_index"},
            *columns,
        ],
    }


def _fk(
    name: str, to: str, via: str = "reference", **clause: object
) -> dict[str, object]:
    """An `fk` column `name` into `to`."""
    return {"name": name, "fk": {"to": to, "via": via, **clause}}


def _config(*tables: dict[str, object]) -> DimensionalConfig:
    """A dimensional config of `tables`."""
    return DimensionalConfig.model_validate({"tables": list(tables)})


def _compile_sql(
    emit_dir: Path, config: DimensionalConfig, keys: dict[str, str] | None
) -> dict[str, str]:
    """Compile `config` over the emit (election from `keys`); each table's SQL
    by name."""
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            election=resolve_election(emit.sidecar, keys),
            tables=None,
        )
    return {spec.table_name: spec.sql for spec in specs}


def _fact_rows(
    emit_dir: Path, *tables: dict[str, object], keys: dict[str, str] | None = None
) -> dict[str, list[object]]:
    """Compile `tables` and run `fact`; its rows by column."""
    sql = _compile_sql(emit_dir, _config(*tables), keys)["fact"]
    with open_emit(emit_dir) as emit:
        return emit.query_typed(sql, ()).data.to_pydict()


def _by_id(rows: dict[str, list[object]], column: str) -> dict[object, object]:
    """`column` by the fact's `id`."""
    return dict(zip(rows["id"], rows[column], strict=True))


def _population(emit_dir: Path, destination: dict[str, object]) -> set[object]:
    """The record ids `fk_destination_population_sql` admits for `destination`."""
    table = _config(destination).tables[0]
    with open_emit(emit_dir) as emit:
        sql = fk_destination_population_sql(
            emit.sidecar, require_single_branch(emit.sidecar), table
        )
        assert sql is not None
        return {row[0] for row in emit.query(sql, ())}


def _dim_record_ids(emit_dir: Path, destination: dict[str, object]) -> set[object]:
    """The distinct `id`s (record ids) of `destination`'s own compiled rows."""
    sql = _compile_sql(emit_dir, _config(destination), None)[str(destination["name"])]
    with open_emit(emit_dir) as emit:
        return set(emit.query_typed(sql, ()).data.to_pydict()["id"])


# ---------------------------------------------------------------------------
# Records destinations: where, scd (claims 14-16)
# ---------------------------------------------------------------------------


def test_origin_where_closes_fk_over_its_population(spanning_dir: Path) -> None:
    """Claim 14: an FK into a dim filtered on `origin` is `NULL` for a target
    outside the `where` and the key inside — o01/o02 -> r01 staff, agency NULL;
    o03 -> staff NULL, r02 agency."""
    rows = _fact_rows(
        spanning_dir,
        _dim("dim_staff", "courier", where=_STAFF),
        _dim("dim_agency", "courier", where=_AGENCY),
        _fact("order", _fk("staff", "dim_staff"), _fk("agency", "dim_agency")),
    )

    assert _by_id(rows, "staff") == {"o01": "r01", "o02": "r01", "o03": None}
    assert _by_id(rows, "agency") == {"o01": None, "o02": None, "o03": "r02"}


def test_state_selection_closes_fk_over_its_population(spanning_dir: Path) -> None:
    """Claim 15: an FK into a dim selected by `state: {loyalty: gold}` keys
    k01 (gold) and is NULL for k02 (member)."""
    rows = _fact_rows(
        spanning_dir,
        _dim("dim_gold", "customer", state=_GOLD),
        _fact("order", _fk("gold", "dim_gold", path=_VIA_CUSTOMER)),
    )

    assert _by_id(rows, "gold") == {"o01": "k01", "o02": None, "o03": "k01"}


def test_type2_narrowed_dim_closes_over_narrowed_records(spanning_dir: Path) -> None:
    """Claim 16: an FK into a `scd: type2` dim with a `where` closes over the
    narrowed records — r01 is in, r02 (agency) is NULL."""
    rows = _fact_rows(
        spanning_dir,
        _dim(
            "dim_staff",
            "courier",
            scd="type2",
            tracked=(_COURIER_TRACKED,),
            where=_STAFF,
        ),
        _fact("order", _fk("staff", "dim_staff")),
    )

    assert _by_id(rows, "staff") == {"o01": "r01", "o02": "r01", "o03": None}


# ---------------------------------------------------------------------------
# History and membership grain destinations (claim 17)
# ---------------------------------------------------------------------------

_GRAIN_DESTINATIONS = [
    pytest.param(
        _dim(
            "dim_dest",
            "customer",
            grain="history_point",
            property="state__loyalty",
            where={"value": "gold"},
        ),
        _fk("ref", "dim_dest", path=_VIA_CUSTOMER),
        {"o01": "k01", "o02": None, "o03": "k01"},
        id="history_point",
    ),
    pytest.param(
        _dim(
            "dim_dest",
            "courier",
            grain="history_interval",
            property="capacity__allocated",
        ),
        _fk("ref", "dim_dest"),
        {"o01": "r01", "o02": "r01", "o03": "r02"},
        id="history_interval",
    ),
    pytest.param(
        _dim("dim_dest", "courier", grain="membership", property="capacity__holders"),
        _fk("ref", "dim_dest"),
        {"o01": "r01", "o02": "r01", "o03": None},
        id="membership",
    ),
]
"""(destination, the order fact's FK into it, the FK's values by order)."""


@pytest.mark.parametrize(("destination", "fk", "expected"), _GRAIN_DESTINATIONS)
def test_grain_destination_closes_over_its_distinct_record_ids(
    spanning_dir: Path,
    destination: dict[str, object],
    fk: dict[str, object],
    expected: dict[str, object],
) -> None:
    """Claim 17: a history_point (k01 the only gold point), history_interval
    (both couriers carry the series) or membership (only r01 holds)
    destination's population is the distinct record ids of its own grain
    relation, and an FK into it resolves inside them, NULL outside."""
    population = _population(spanning_dir, destination)
    rows = _fact_rows(spanning_dir, destination, _fact("order", fk))

    assert population == _dim_record_ids(spanning_dir, destination)
    assert _by_id(rows, "ref") == expected


_GAUGE = TypeDecl(
    name="gauge",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__level", "BIGINT", history_tracked=True, temporal_class="tracked"
        ),
    ),
)

_READING = TypeDecl(
    name="reading",
    role="fact",
    origins=(OriginDecl("listed", "listed"),),
    properties=reference_columns(
        "gauge", "gauge", history_tracked=False, temporal_class="constant"
    ),
)


@pytest.mark.nonconformant_emit(
    checks=frozenset({"C13"}),
    reason="g2 has no history row: a target outside the history_interval "
    "destination's population is the subject",
)
def test_history_interval_destination_nulls_a_target_outside_it(
    tmp_path: Path,
) -> None:
    """Claim 17: gauge g1 carries a `level` series, g2 has no row in it — the
    history_interval destination's population is {g1}, so reading x1 -> g1
    keys it and x2 -> g2 is NULL."""
    write_emit(
        tmp_path,
        types=(_GAUGE, _READING),
        rows={
            "records__gauge": [
                {**structural_row("g1", 0, 0, 0, "listed", None), "prop__level": 1},
                {**structural_row("g2", 1, 0, 0, "listed", None), "prop__level": None},
            ],
            "records__reading": [
                {
                    **structural_row(f"x{n}", n - 1, 0, 0, "listed", None),
                    "prop__gauge": f"g{n}",
                    "ref_index__gauge": n - 1,
                }
                for n in (1, 2)
            ],
            "history": [history_row("gauge", "g1", "level", 0, "1")],
        },
    )
    destination = _dim("dim_level", "gauge", grain="history_interval", property="level")

    population = _population(tmp_path, destination)
    rows = _fact_rows(tmp_path, destination, _fact("reading", _fk("ref", "dim_level")))

    assert population == _dim_record_ids(tmp_path, destination) == {"g1"}
    assert _by_id(rows, "ref") == {"x1": "g1", "x2": None}


# ---------------------------------------------------------------------------
# No narrowing into a records dim without `where` (claim 18)
# ---------------------------------------------------------------------------


def _order_courier_sql(spanning_dir: Path, destination: dict[str, object]) -> str:
    """fact_order's compiled SQL with an FK `ref` into `destination`."""
    config = _config(destination, _fact("order", _fk("ref", str(destination["name"]))))
    return _compile_sql(spanning_dir, config, None)["fact"]


def _no_population(*_args: object) -> None:
    """A population helper that never narrows (the unnarrowed edge)."""


@pytest.mark.parametrize("scd", ["type1", "type2"])
def test_records_dim_without_where_compiles_unnarrowed_sql(
    spanning_dir: Path, monkeypatch: pytest.MonkeyPatch, scd: str
) -> None:
    """Claim 18: into a records dim without `where` (any `scd`) the population
    helper returns None and the FK's SQL is byte-identical to the SQL compiled
    with no narrowing at all."""
    tracked = (_COURIER_TRACKED,) if scd == "type2" else ()
    unnarrowed = _dim("dim_courier", "courier", scd=scd, tracked=tracked)
    narrowed = _dim("dim_courier", "courier", scd=scd, tracked=tracked, where=_STAFF)
    table = _config(unnarrowed).tables[0]
    with open_emit(spanning_dir) as emit:
        population = fk_destination_population_sql(
            emit.sidecar, require_single_branch(emit.sidecar), table
        )
    closed = _order_courier_sql(spanning_dir, unnarrowed)
    closed_narrowed = _order_courier_sql(spanning_dir, narrowed)

    monkeypatch.setattr(fk_module, "fk_destination_population_sql", _no_population)

    assert population is None
    assert closed == _order_courier_sql(spanning_dir, unnarrowed)
    assert closed_narrowed != _order_courier_sql(spanning_dir, narrowed)


# ---------------------------------------------------------------------------
# Membership FK forms (claim 19)
# ---------------------------------------------------------------------------


def test_membership_fk_on_records_grain_closes(spanning_dir: Path) -> None:
    """Claim 19: `via: membership` on a records grain — q02's waiter k02 keys
    the unnarrowed customer dim and is NULL into the gold-only dim."""
    rows = _fact_rows(
        spanning_dir,
        _dim("dim_customer", "customer"),
        _dim("dim_gold", "customer", state=_GOLD),
        _fact(
            "engine__queue",
            _fk("all", "dim_customer", "membership", property="waiters"),
            _fk("gold", "dim_gold", "membership", property="waiters"),
        ),
    )

    assert _by_id(rows, "all") == {"q01": None, "q02": "k02"}
    assert _by_id(rows, "gold") == {"q01": None, "q02": None}


def test_membership_fk_on_membership_grain_closes(spanning_dir: Path) -> None:
    """Claim 19: `via: membership` on the `waiters` membership grain — the k02
    row keys the unnarrowed customer dim and is NULL into the gold-only dim."""
    rows = _fact_rows(
        spanning_dir,
        _dim("dim_customer", "customer"),
        _dim("dim_gold", "customer", state=_GOLD),
        _waiters_fact(
            _fk("all", "dim_customer", "membership", member_field="subject"),
            _fk("gold", "dim_gold", "membership", member_field="subject"),
        ),
    )

    assert rows["join_index"] == [0, 1]
    assert rows["all"] == [None, "k02"]
    assert rows["gold"] == [None, None]


def _as_of_fk(name: str, to: str) -> dict[str, object]:
    """A point-in-time membership FK: the courier holding the order (the
    member, `member_path: []`) as of its `last_mutation_sim_time`."""
    return _fk(
        name,
        to,
        "membership",
        property="capacity__holders",
        member_field="subject",
        as_of="last_mutation_sim_time",
        member_path=[],
    )


def test_point_in_time_membership_fk_closes(spanning_dir: Path) -> None:
    """Claim 19: the point-in-time `as_of` form — o02 (held by r01 at 30) keys
    the staff dim and is NULL into the agency dim; o01 (released at 60) and
    o03 (never held) are NULL in both."""
    rows = _fact_rows(
        spanning_dir,
        _dim("dim_staff", "courier", where=_STAFF),
        _dim("dim_agency", "courier", where=_AGENCY),
        _fact(
            "order", _as_of_fk("staff", "dim_staff"), _as_of_fk("agency", "dim_agency")
        ),
    )

    assert _by_id(rows, "staff") == {"o01": None, "o02": "r01", "o03": None}
    assert _by_id(rows, "agency") == {"o01": None, "o02": None, "o03": None}


# ---------------------------------------------------------------------------
# Surfaces and the elected-key guard (claims 20, 23; test-local emit)
# ---------------------------------------------------------------------------

_ENTITY = TypeDecl(
    name="entity",
    role="dimension",
    origins=(
        OriginDecl("listed", "listed"),
        OriginDecl("arrives:walkin", "arrives", name="walkin"),
    ),
    presentation_id_type="VARCHAR",
)

_BOOKING = TypeDecl(
    name="booking",
    role="fact",
    origins=(OriginDecl("listed", "listed"),),
    properties=reference_columns(
        "entity", "entity", history_tracked=False, temporal_class="constant"
    ),
)

_LISTED = {"origin": "listed"}
"""The `where` admitting entity e1 only."""


def _write_entity_emit(dest: Path, presentation_ids: tuple[str, str, str]) -> None:
    """entity e1 (`listed`), e2 and e3 (`arrives:walkin`) carrying
    `presentation_ids` in order; booking b1 -> e1, b2 -> e2, b3 -> e3."""
    entities = [
        {
            **structural_row("e1", 0, 0, 0, "listed", None),
            "presentation_id": presentation_ids[0],
        },
        {
            **structural_row("e2", 1, 5, 5, "arrives:walkin", 0),
            "presentation_id": presentation_ids[1],
        },
        {
            **structural_row("e3", 2, 6, 6, "arrives:walkin", 1),
            "presentation_id": presentation_ids[2],
        },
    ]
    bookings = [
        {
            **structural_row(f"b{n}", n - 1, 10, 10, "listed", None),
            "prop__entity": f"e{n}",
            "ref_index__entity": n - 1,
        }
        for n in (1, 2, 3)
    ]
    write_emit(
        dest,
        types=(_ENTITY, _BOOKING),
        rows={"records__entity": entities, "records__booking": bookings},
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
        extra={
            "presentation_keys": {
                "entity": {
                    "key": partition_key(
                        key_space("counter", prefix="ENT_", width=3, start=1)
                    )
                }
            }
        },
    )


def test_every_surface_is_null_where_record_id_is(tmp_path: Path) -> None:
    """Claim 20: `record_index` and `presentation_id` FKs into the listed-only
    dim are NULL exactly where the `record_id` FK is (b2, b3)."""
    _write_entity_emit(tmp_path, ("ENT_001", "ENT_002", "ENT_003"))
    rows = _fact_rows(
        tmp_path,
        _dim("dim_listed", "entity", where=_LISTED),
        _fact(
            "booking",
            _fk("by_id", "dim_listed", target_key="record_id"),
            _fk("by_index", "dim_listed", target_key="record_index"),
            _fk("by_pid", "dim_listed", target_key="presentation_id"),
        ),
    )

    assert _by_id(rows, "by_id") == {"b1": "e1", "b2": None, "b3": None}
    assert _by_id(rows, "by_index") == {"b1": 0, "b2": None, "b3": None}
    assert _by_id(rows, "by_pid") == {"b1": "ENT_001", "b2": None, "b3": None}


@pytest.mark.nonconformant_emit(
    checks={"C25"},
    reason="e2 and e3 sharing ENT_002 is the guard's subject",
)
def test_elected_key_duplicate_outside_where_still_raises(tmp_path: Path) -> None:
    """Claim 23: an elected `presentation_id` duplicated only on e2/e3, both
    outside the destination's `where`, still raises ElectedKeyDuplicate on
    the FK — the guard covers the whole kind, not the population."""
    _write_entity_emit(tmp_path, ("ENT_001", "ENT_002", "ENT_002"))
    dim = {
        **_dim("dim_listed", "entity", where=_LISTED),
        "columns": [{"name": "id", "from": "presentation_id"}],
    }

    with pytest.raises(ElectedKeyDuplicate, match=r"fact\.ref"):
        _fact_rows(
            tmp_path,
            dim,
            _fact("booking", _fk("ref", "dim_listed")),
            keys={"entity": "presentation_id"},
        )

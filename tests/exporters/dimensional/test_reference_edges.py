"""Reference edges over `(column, kind)` hops in the dimensional exporter.

`fk via: reference`, the point-in-time `member_path`, `lookup` and the
slice-only hop check over any-kind references. Every test but the slice-only
one runs on the spanning fixture (`_spanning.py`; witness rows in its module
docstring): `engine__decision` x01 names customer k01 and x02 names order o03
through the constant any-kind `subject`; `engine__queue` carries the tracked
any-kind `head`; `parcel` names its parent order through `shipment`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    reference_columns,
    write_emit,
)

from fabulexa_forge.config.models import DimensionalConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.fk import check_fk_slice_only
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_DIMS: tuple[tuple[str, str], ...] = (
    ("dim_customer", "customer"),
    ("dim_order", "order"),
    ("dim_courier", "courier"),
    ("dim_queue", "engine__queue"),
)
"""Every dimension a test may name: (table name, source kind)."""

_SUBJECT_ORDER = {"column": "prop__subject", "kind": "order"}
"""The `PathHop` following `subject` to its `order` target."""


def _table(
    name: str, role: str, kind: str, *columns: dict[str, object]
) -> dict[str, object]:
    """A records-grain table keyed on `record_id`, plus `columns`."""
    table: dict[str, object] = {
        "name": name,
        "role": role,
        "source": {"grain": "records", "kind": kind},
        "key": ["record_id"],
        "columns": [{"name": "record_id", "from": "record_id"}, *columns],
    }
    if role == "dim":
        table["scd"] = "type1"
    return table


def _fact_column(
    emit_dir: Path, kind: str, column: dict[str, object]
) -> dict[str, object]:
    """Compile every `_DIMS` dimension and `fact_<kind>` carrying `column`; return
    the fact's `column` values by record_id."""
    fact = _table("fact", "fact", kind, column)
    config = DimensionalConfig.model_validate(
        {
            "tables": [
                *(_table(name, "dim", source) for name, source in _DIMS),
                fact,
            ]
        }
    )
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()
    return dict(zip(rows["record_id"], rows[str(column["name"])], strict=True))


def _fk(to: str, **clause: object) -> dict[str, object]:
    """An `fk via: reference` column `key` to `to`."""
    return {"name": "key", "fk": {"to": to, "via": "reference", **clause}}


def _member_path_fk(member_path: list[object]) -> dict[str, object]:
    """A point-in-time membership FK `key` to `dim_queue` through its `waiters`
    collection, the member reached along `member_path` as of the grain's
    `last_mutation_sim_time`."""
    return {
        "name": "key",
        "fk": {
            "to": "dim_queue",
            "via": "membership",
            "property": "waiters",
            "member_field": "waiter",
            "as_of": "last_mutation_sim_time",
            "member_path": member_path,
        },
    }


def _lookup(prop: str, to: str, **clause: object) -> dict[str, object]:
    """A `lookup` column `value` of `prop` on `to`."""
    return {"name": "value", "lookup": {"property": prop, "to": to, **clause}}


# ---------------------------------------------------------------------------
# fk via: reference over an any-kind hop (claims 5-9, wrong terminal kind)
# ---------------------------------------------------------------------------


def test_any_kind_fk_resolves_where_kind_matches(spanning_dir: Path) -> None:
    """Claim 5: `path: [prop__subject]` to dim_customer resolves x01 -> k01 and
    x02 -> NULL (x02's subject is an order)."""
    keys = _fact_column(
        spanning_dir, "engine__decision", _fk("dim_customer", path=["prop__subject"])
    )

    assert keys == {"x01": "k01", "x02": None}


def test_any_kind_fk_without_hint_names_every_candidate(spanning_dir: Path) -> None:
    """Claim 6: no hint to dim_customer is refused as ambiguous, naming the
    direct any-kind path and the path through the order's fixed customer."""
    with pytest.raises(
        ExportError, match=r"no reference path for 'fact\.key': ambiguous"
    ) as excinfo:
        _fact_column(spanning_dir, "engine__decision", _fk("dim_customer"))

    message = str(excinfo.value)
    assert "[prop__subject→customer]" in message
    assert "[prop__subject→order, prop__customer]" in message


def test_bare_any_kind_last_entry_takes_destination_kind(spanning_dir: Path) -> None:
    """Claim 7 (accepted): a bare `prop__subject` last entry hops to the
    destination's kind — to dim_order it resolves x02 -> o03, x01 -> NULL."""
    keys = _fact_column(
        spanning_dir, "engine__decision", _fk("dim_order", path=["prop__subject"])
    )

    assert keys == {"x01": None, "x02": "o03"}


def test_bare_any_kind_to_undeclared_destination_refused(spanning_dir: Path) -> None:
    """Claim 7 (refused): a bare `prop__subject` to dim_courier is refused —
    `courier` is not in its `references_kinds`."""
    with pytest.raises(
        ExportError,
        match=r"no reference path for 'fact\.key': destination kind 'courier'"
        r" is not in 'prop__subject' references_kinds",
    ):
        _fact_column(
            spanning_dir, "engine__decision", _fk("dim_courier", path=["prop__subject"])
        )


def test_bare_any_kind_entry_not_last_refused(spanning_dir: Path) -> None:
    """Claim 8: a bare any-kind entry before the last is refused."""
    with pytest.raises(
        ExportError,
        match=r"no reference path for 'fact\.key': any-kind reference"
        r" 'prop__subject' given as a bare name",
    ):
        _fact_column(
            spanning_dir,
            "engine__decision",
            _fk("dim_customer", path=["prop__subject", "prop__customer"]),
        )


def test_path_hop_entry_before_fixed_hop_accepted(spanning_dir: Path) -> None:
    """Claim 8: the `PathHop` form of the same path resolves x02 -> o03 -> k01;
    x01's subject is not an order, so it resolves NULL."""
    keys = _fact_column(
        spanning_dir,
        "engine__decision",
        _fk("dim_customer", path=[_SUBJECT_ORDER, "prop__customer"]),
    )

    assert keys == {"x01": None, "x02": "k01"}


def test_bare_any_kind_member_path_refused(spanning_dir: Path) -> None:
    """Claim 8: a bare any-kind entry in a `member_path` is refused — a member
    path has no destination kind to take."""
    with pytest.raises(
        ExportError,
        match=r"no reference path for 'fact\.key': any-kind reference"
        r" 'prop__subject' given as a bare name",
    ):
        _fact_column(
            spanning_dir, "engine__decision", _member_path_fk(["prop__subject"])
        )


def test_path_hop_member_path_accepted(spanning_dir: Path) -> None:
    """Claim 8: a `PathHop` `member_path` resolves x02 (at 50) -> o03, which
    waits on q02 from 20 to 60; x01's subject is not an order -> NULL."""
    keys = _fact_column(
        spanning_dir, "engine__decision", _member_path_fk([_SUBJECT_ORDER])
    )

    assert keys == {"x01": None, "x02": "q02"}


@pytest.mark.parametrize(
    ("kind", "to", "path", "reason"),
    [
        pytest.param(
            "order",
            "dim_customer",
            [{"column": "prop__customer", "kind": "customer"}],
            "'prop__customer' is a fixed reference to 'customer'",
            id="path_hop_on_fixed_reference",
        ),
        pytest.param(
            "engine__decision",
            "dim_customer",
            [{"column": "prop__subject", "kind": "courier"}],
            "hop kind 'courier' is not in 'prop__subject' references_kinds",
            id="path_hop_kind_undeclared",
        ),
        pytest.param(
            "engine__decision",
            "dim_customer",
            [_SUBJECT_ORDER],
            "the path ends on kind 'order', not the destination kind 'customer'",
            id="hint_ends_on_wrong_kind",
        ),
    ],
)
def test_path_hop_hint_refused(
    spanning_dir: Path, kind: str, to: str, path: list[object], reason: str
) -> None:
    """Claim 9: a `PathHop` on the fixed `prop__customer`, or naming a kind
    outside `references_kinds`, is refused; a hint ending on a kind other than
    the destination's is refused."""
    with pytest.raises(ExportError) as excinfo:
        _fact_column(spanning_dir, kind, _fk(to, path=path))

    assert str(excinfo.value).startswith(f"no reference path for 'fact.key': {reason}")


# ---------------------------------------------------------------------------
# lookup over an any-kind hop (claim 11)
# ---------------------------------------------------------------------------


def test_lookup_across_constant_any_kind_hop_resolves(spanning_dir: Path) -> None:
    """Claim 11: `segment` across the constant `subject` hop resolves x01 to
    k01's `retail`; x02's subject is an order -> NULL."""
    values = _fact_column(
        spanning_dir,
        "engine__decision",
        _lookup("segment", "customer", path=["prop__subject"]),
    )

    assert values == {"x01": "retail", "x02": None}


def test_lookup_across_tracked_any_kind_hop_refused(spanning_dir: Path) -> None:
    """Claim 11: `segment` across the tracked `engine__queue.head` hop is refused
    by the constancy gate, naming `prop__head`."""
    with pytest.raises(
        ExportError,
        match=r"traversed hop column 'prop__head' on kind 'engine__queue'"
        r" is temporal_class: tracked",
    ):
        _fact_column(
            spanning_dir,
            "engine__queue",
            _lookup("segment", "customer", path=["prop__head"]),
        )


# ---------------------------------------------------------------------------
# The slice-only hop check through an any-kind hop (claim 12, test-local emit)
# ---------------------------------------------------------------------------


def test_slice_only_hop_beyond_any_kind_hop_refused(tmp_path: Path) -> None:
    """Claim 12: `order.prop__customer` is slice_only; an fk reaching it through
    the any-kind `subject` hop is refused by the slice-only hop check, naming
    the column."""
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        tmp_path,
        types=(
            TypeDecl(name="customer", role="dimension", origins=listed),
            TypeDecl(
                name="order",
                role="fact",
                origins=listed,
                properties=reference_columns(
                    "customer",
                    "customer",
                    history_tracked=False,
                    temporal_class="slice_only",
                ),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="A decision about a customer or an order",
                columns=any_kind_reference_columns(
                    "subject",
                    ("customer", "order"),
                    history_tracked=False,
                    temporal_class="constant",
                ),
            ),
        ),
        rows={},
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 10, "replication": ""},
        ),
    )
    config = DimensionalConfig.model_validate(
        {
            "tables": [
                _table(
                    "fact",
                    "fact",
                    "engine__decision",
                    _fk("dim_customer", path=[_SUBJECT_ORDER, "prop__customer"]),
                )
            ]
        }
    )
    table = config.tables[0]

    with (
        open_emit(tmp_path) as emit,
        pytest.raises(
            ExportError,
            match=r"reads 'records__order\.prop__customer' which is"
            r" temporal_class: slice_only",
        ),
    ):
        check_fk_slice_only(
            col_decl=table.columns[1],
            table_decl=table,
            source_grain="records",
            anchor_kind="engine__decision",
            target_kind="customer",
            sidecar=emit.sidecar,
        )


# ---------------------------------------------------------------------------
# The `made_by` parent link (claim 13)
# ---------------------------------------------------------------------------


def test_parent_link_fk_resolves_parent_order(spanning_dir: Path) -> None:
    """Claim 13: fact_parcel's FK to dim_order follows `prop__shipment`."""
    keys = _fact_column(spanning_dir, "parcel", _fk("dim_order"))

    assert keys == {"p01": "o01", "p02": "o02", "p03": "o01"}


def test_lookup_across_parent_link_resolves_constant(spanning_dir: Path) -> None:
    """Claim 13: a lookup of the constant `customer` across the parent link
    resolves each parcel's order's customer (o01 -> k01, o02 -> k02)."""
    values = _fact_column(spanning_dir, "parcel", _lookup("customer", "order"))

    assert values == {"p01": "k01", "p02": "k02", "p03": "k01"}

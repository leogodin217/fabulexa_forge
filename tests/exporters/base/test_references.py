"""Where each id and number column of a base export points (claim 11).

Each test compiles a base config the way the engine does and reads the
references stamped on its specs. The emit is the spanning fixture with
presentation ids (`_support/spanning.py`), but for the any-kind reference that
declares no target (`_base_emits.build_any_kind_reference_emit`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning_presentation

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.base.engine import build_base_query_specs
from fabulexa_forge.exporters.query_spec import ColumnReference, ReferenceCondition
from fabulexa_forge.reader.emit import open_emit

from ._base_emits import QUEUE_KIND, build_any_kind_reference_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_References = dict[str, dict[str, tuple[ColumnReference, ...]]]
"""Output table -> output column -> where it points."""


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit, presentation ids on customers and couriers."""
    emit_dir = tmp_path_factory.mktemp("spanning")
    write_spanning_presentation(emit_dir, 1001, "CR-", 2, 1)
    return emit_dir


def _references(
    emit_dir: Path,
    base: Mapping[str, object] | None = None,
    keys: Mapping[str, str] | None = None,
) -> _References:
    """The references every table of one base config is stamped with."""
    config = ExportConfig.model_validate(
        {"title": "Test export", "mode": "base", "base": base, "keys": keys}
    )
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(emit, config, None, None, discard_notice_sink)
    return {spec.table_name: dict(spec.references) for spec in specs}


def _to(table: str, column: str) -> tuple[ColumnReference, ...]:
    """The one unconditional entry of a fixed reference."""
    return (ColumnReference(table, column, None, False),)


def _either(
    kind_column: str, customer_column: str, order_column: str
) -> tuple[ColumnReference, ...]:
    """The entries of an any-kind reference over `customer` and `order`."""
    return (
        ColumnReference(
            "customer",
            customer_column,
            ReferenceCondition(kind_column, "customer"),
            False,
        ),
        ColumnReference(
            "order", order_column, ReferenceCondition(kind_column, "order"), False
        ),
    )


def test_id_and_number_columns_name_their_targets_own(spanning: Path) -> None:
    """Every id column points at its target's id and every number column at
    its number, an any-kind reference's under the kind column's value; a
    table that references nothing is empty."""
    assert _references(spanning) == {
        "courier": {
            "prop__capacity__queue": _to("engine__queue", "id"),
            "capacity__queue_key": _to("engine__queue", "engine__queue_key"),
        },
        "customer": {},
        "depot": {},
        "engine__decision": {
            "prop__subject": _either("ref_kind__subject", "id", "id"),
            "subject_key": _either("ref_kind__subject", "customer_key", "order_key"),
        },
        "engine__pairing": {},
        "engine__queue": {
            "prop__courier": _to("courier", "id"),
            "courier_key": _to("courier", "courier_key"),
            "prop__head": _either("ref_kind__head", "id", "id"),
            "head_key": _either("ref_kind__head", "customer_key", "order_key"),
        },
        "order": {
            "prop__customer": _to("customer", "id"),
            "customer_key": _to("customer", "customer_key"),
            "prop__courier": _to("courier", "id"),
            "courier_key": _to("courier", "courier_key"),
        },
        "parcel": {
            "prop__shipment": _to("order", "id"),
            "shipment_key": _to("order", "order_key"),
        },
    }


_SUBJECT_KEY = _either("ref_kind__subject", "customer_key", "order_key")


@pytest.mark.parametrize(
    ("keys", "customer_columns", "decision_columns"),
    [
        (
            {"customer": "presentation_id"},
            {
                "prop__customer": _to("customer", "id"),
                "customer_key": _to("customer", "customer_key"),
            },
            {
                "prop__subject": _either("ref_kind__subject", "id", "id"),
                "subject_key": _SUBJECT_KEY,
            },
        ),
        (
            {"customer": "record_index"},
            {"customer_key": _to("customer", "customer_key")},
            {
                "prop__subject": _either("ref_kind__subject", "customer_key", "id"),
                "subject_key": _SUBJECT_KEY,
            },
        ),
        (
            {"customer": "record_index", "order": "record_index"},
            {"customer_key": _to("customer", "customer_key")},
            {"subject_key": _SUBJECT_KEY},
        ),
    ],
    ids=["presentation_id", "customer_number", "every_target_number"],
)
def test_target_electing_its_number_is_pointed_at_by_number(
    spanning: Path,
    keys: dict[str, str],
    customer_columns: dict[str, tuple[ColumnReference, ...]],
    decision_columns: dict[str, tuple[ColumnReference, ...]],
) -> None:
    """A target that drops its id for its number is named by that number,
    from an any-kind id column too; one keeping an id is named by `id`."""
    references = _references(spanning, keys=keys)

    assert references["order"] == {
        **customer_columns,
        "prop__courier": _to("courier", "id"),
        "courier_key": _to("courier", "courier_key"),
    }
    assert references["engine__decision"] == decision_columns


@pytest.mark.parametrize("surface", ["record_id", "presentation_id"])
def test_renamed_tables_and_columns_are_named_as_delivered(
    spanning: Path, surface: str
) -> None:
    """Both ends and the condition's column carry their output names; the
    condition's value stays the kind."""
    rename = [
        {
            "table": "records__customer",
            "name": "shopper",
            "columns": {surface: "shopper_id", "record_index": "shopper_no"},
        },
        {
            "table": "records__order",
            "columns": {"prop__customer": "buyer", "ref_index__customer": "buyer_no"},
        },
        {
            "table": "records__engine__decision",
            "columns": {"ref_kind__subject": "subject_type"},
        },
    ]

    references = _references(spanning, {"rename": rename}, {"customer": surface})

    assert references["order"]["buyer"] == _to("shopper", "shopper_id")
    assert references["order"]["buyer_no"] == _to("shopper", "shopper_no")
    is_customer = ReferenceCondition("subject_type", "customer")
    is_order = ReferenceCondition("subject_type", "order")
    assert references["engine__decision"] == {
        "prop__subject": (
            ColumnReference("shopper", "shopper_id", is_customer, False),
            ColumnReference("order", "id", is_order, False),
        ),
        "subject_key": (
            ColumnReference("shopper", "shopper_no", is_customer, False),
            ColumnReference("order", "order_key", is_order, False),
        ),
    }


def test_excluded_kind_has_no_entry(spanning: Path) -> None:
    """A reference to an excluded kind states nothing; an any-kind one keeps
    its other target."""
    references = _references(spanning, {"exclude": ["customer"]})

    assert references["order"] == {
        "prop__courier": _to("courier", "id"),
        "courier_key": _to("courier", "courier_key"),
    }
    is_order = ReferenceCondition("ref_kind__subject", "order")
    assert references["engine__decision"] == {
        "prop__subject": (ColumnReference("order", "id", is_order, False),),
        "subject_key": (ColumnReference("order", "order_key", is_order, False),),
    }


def test_any_kind_without_declared_target_states_nothing(tmp_path: Path) -> None:
    """`idle`, which declares no target, has no entry on either column."""
    references = _references(build_any_kind_reference_emit(tmp_path))

    assert references[QUEUE_KIND] == {
        "prop__head": _either("ref_kind__head", "id", "id"),
        "head_key": _either("ref_kind__head", "customer_key", "order_key"),
    }

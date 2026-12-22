"""Where each reference column of a source export points (claims 6-10).

Each test compiles a source config the way the engine does and reads the
references stamped on its specs. The emit is the spanning fixture with
presentation ids (`_support/spanning.py`): `order` names a customer and a
courier, `engine__decision` carries the any-kind `subject` over `customer` and
`order`, `engine__queue`'s `waiters` hold either kind, and courier
`capacity__holders` hold orders only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning_presentation

from exporters._corrupted_bundles import SPANNING_DRIFTS, write_drifted_bundle
from exporters.base._base_emits import build_any_kind_reference_emit
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import ColumnReference, ReferenceCondition
from fabulexa_forge.exporters.source.engine import build_source_query_specs
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit

from ._spanning_helpers import resolved_anchor

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_References = dict[str, dict[str, tuple[ColumnReference, ...]]]
"""Output table -> output column -> where it points."""

_CUSTOMERS = {"name": "customers", "kind": "customer"}
_RETAIL = {
    "name": "retail",
    "kind": "customer",
    "where": {"prop__segment": "retail"},
}
_BUSINESS = {
    "name": "business",
    "kind": "customer",
    "where": {"prop__segment": "business"},
}
_LISTED_SEGMENTS = {
    "name": "listed_segments",
    "kind": "customer",
    "where": {"prop__segment": ["retail", "business"]},
}
_GOLD = {"name": "gold", "kind": "customer", "state": {"loyalty": "gold"}}
_RETAIL_GOLD = {**_RETAIL, "name": "retail_gold", "state": {"loyalty": "gold"}}
_COURIERS = {"name": "couriers", "kind": "courier"}
_ORDERS = {"name": "orders", "kind": "order"}
_DECISIONS = {"name": "decisions", "kind": "engine__decision"}
_QUEUES = {"name": "queues", "kind": "engine__queue"}
_WAITS = {
    "name": "waits",
    "membership": {"kind": "engine__queue", "property": "waiters"},
}
_HOLDERS = {
    "name": "holders",
    "membership": {"kind": "courier", "property": "capacity__holders"},
}


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit, presentation ids on customers and couriers."""
    emit_dir = tmp_path_factory.mktemp("spanning")
    write_spanning_presentation(emit_dir, 1001, "CR-", 2, 1)
    return emit_dir


def _references(
    emit_dir: Path,
    tables: list[dict[str, object]],
    log_sources: list[dict[str, object]] | None = None,
    *,
    keys: Mapping[str, str] | None = None,
    kind_labels: Mapping[str, str] | None = None,
) -> _References:
    """The references every table of one source config is stamped with; the
    event log `log` is declared when `log_sources` is given."""
    source: dict[str, object] = {"tables": tables, "kind_labels": kind_labels}
    if log_sources is not None:
        source["events"] = {"name": "log", "sources": log_sources}
    config = ExportConfig.model_validate(
        {"title": "Test export", "mode": "source", "source": source, "keys": keys}
    )
    with open_emit(emit_dir) as emit:
        plan = build_source_plan(
            emit,
            config,
            resolved_anchor(emit),
            resolve_election(emit.sidecar, config.keys),
            discard_notice_sink,
        )
        specs = build_source_query_specs(plan)
    return {spec.table_name: dict(spec.references) for spec in specs}


def _when(
    table: str, column: str, value: str, *, partial: bool = False
) -> ColumnReference:
    """An entry at `table.id` for the rows whose `column` prints `value`."""
    return ColumnReference(table, "id", ReferenceCondition(column, value), partial)


# ---------------------------------------------------------------------------
# Claim 6: every kind of reference column, renames, key styles, kind labels
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("surface", ["record_id", "record_index", "presentation_id"])
def test_every_reference_names_table_and_identity_column(
    spanning: Path, surface: str
) -> None:
    """A fixed reference, a junction's owner and member, an any-kind
    reference and the log's `item_id` name the renamed identity column of
    their target, whatever key style the targets elect."""
    customers = {
        "name": "shoppers",
        "kind": "customer",
        "rename": {surface: "shopper_no"},
    }
    couriers = {**_COURIERS, "rename": {surface: "courier_no"}}
    orders = {**_ORDERS, "rename": {"prop__customer": "buyer"}}
    decisions = {**_DECISIONS, "rename": {"ref_kind__subject": "subject_type"}}

    references = _references(
        spanning,
        [customers, couriers, orders, decisions, _WAITS, _HOLDERS],
        [{"kind": "customer"}, {"kind": "order"}],
        keys={"customer": surface, "courier": surface},
    )

    assert references == {
        "shoppers": {},
        "couriers": {},
        "orders": {
            "buyer": (ColumnReference("shoppers", "shopper_no", None, False),),
            "courier": (ColumnReference("couriers", "courier_no", None, False),),
        },
        "decisions": {
            "subject": (
                ColumnReference(
                    "shoppers",
                    "shopper_no",
                    ReferenceCondition("subject_type", "customer"),
                    False,
                ),
                _when("orders", "subject_type", "order"),
            )
        },
        "waits": {
            "subject_id": (
                ColumnReference(
                    "shoppers",
                    "shopper_no",
                    ReferenceCondition("subject_kind", "customer"),
                    False,
                ),
                _when("orders", "subject_kind", "order"),
            )
        },
        "holders": {
            "courier_id": (ColumnReference("couriers", "courier_no", None, False),),
            "subject_id": (_when("orders", "subject_kind", "order"),),
        },
        "log": {
            "item_id": (
                ColumnReference(
                    "shoppers",
                    "shopper_no",
                    ReferenceCondition("item_type", "customer"),
                    False,
                ),
                _when("orders", "item_type", "order"),
            )
        },
    }


def test_conditions_hold_the_printed_kind_label(spanning: Path) -> None:
    """Under `kind_labels` a condition's value is the label the kind column
    prints; a kind without a label keeps its name."""
    references = _references(
        spanning,
        [_CUSTOMERS, _ORDERS, _DECISIONS, _WAITS],
        [{"kind": "customer"}, {"kind": "order"}],
        kind_labels={"customer": "Client"},
    )

    for table, column, kind_column in (
        ("decisions", "subject", "subject_kind"),
        ("waits", "subject_id", "subject_kind"),
        ("log", "item_id", "item_type"),
    ):
        assert references[table][column] == (
            _when("customers", kind_column, "Client"),
            _when("orders", kind_column, "order"),
        )


# ---------------------------------------------------------------------------
# Claim 7: a type split over two tables
# ---------------------------------------------------------------------------


def test_split_type_names_both_tables_partial(spanning: Path) -> None:
    """A reference to a split type names both tables in output order, each
    `partial`; an any-kind one keeps declared target order first."""
    references = _references(spanning, [_ORDERS, _BUSINESS, _DECISIONS, _RETAIL])

    assert references["orders"]["customer"] == (
        ColumnReference("business", "id", None, True),
        ColumnReference("retail", "id", None, True),
    )
    assert references["decisions"]["subject"] == (
        _when("business", "subject_kind", "customer", partial=True),
        _when("retail", "subject_kind", "customer", partial=True),
        _when("orders", "subject_kind", "order"),
    )


def test_state_selection_is_partial(spanning: Path) -> None:
    """A target table narrowed by `state` alone is `partial`."""
    references = _references(spanning, [_GOLD, _ORDERS])

    assert references["orders"]["customer"] == (
        ColumnReference("gold", "id", None, True),
    )


# ---------------------------------------------------------------------------
# Claim 8: the change log's targets
# ---------------------------------------------------------------------------


_LOG_CASES: dict[
    str,
    tuple[
        list[dict[str, object]], list[dict[str, object]], tuple[ColumnReference, ...]
    ],
] = {
    "no_selection": (
        [_RETAIL, _CUSTOMERS],
        [{"kind": "customer"}],
        (_when("customers", "item_type", "customer"),),
    ),
    "same_where_source_order": (
        [_RETAIL, _BUSINESS],
        [
            {
                "kind": "customer",
                "item_type": "business_customer",
                "where": {"prop__segment": "business"},
            },
            {
                "kind": "customer",
                "item_type": "retail_customer",
                "where": {"prop__segment": "retail"},
            },
        ],
        (
            _when("business", "item_type", "business_customer"),
            _when("retail", "item_type", "retail_customer"),
        ),
    ),
    "same_where_other_entry_order": (
        [
            _CUSTOMERS,
            {
                "name": "listed_retail",
                "kind": "customer",
                "where": {"prop__segment": "retail", "origin": "listed"},
            },
        ],
        [
            {
                "kind": "customer",
                "where": {"origin": "listed", "prop__segment": "retail"},
            }
        ],
        (_when("listed_retail", "item_type", "customer"),),
    ),
    "same_where_list": (
        [_CUSTOMERS, _LISTED_SEGMENTS],
        [{"kind": "customer", "where": {"prop__segment": ["retail", "business"]}}],
        (_when("listed_segments", "item_type", "customer"),),
    ),
    "same_where_list_with_null": (
        [_CUSTOMERS, {**_RETAIL, "where": {"prop__segment": ["retail", None]}}],
        [{"kind": "customer", "where": {"prop__segment": ["retail", None]}}],
        (_when("retail", "item_type", "customer"),),
    ),
    "same_where_not_in_with_null": (
        [
            _CUSTOMERS,
            {**_RETAIL, "where": {"prop__segment": {"not_in": ["business", None]}}},
        ],
        [
            {
                "kind": "customer",
                "where": {"prop__segment": {"not_in": ["business", None]}},
            }
        ],
        (_when("retail", "item_type", "customer"),),
    ),
    "same_where_list_other_order": (
        [_RETAIL, _LISTED_SEGMENTS],
        [{"kind": "customer", "where": {"prop__segment": ["business", "retail"]}}],
        (
            _when("retail", "item_type", "customer", partial=True),
            _when("listed_segments", "item_type", "customer", partial=True),
        ),
    ),
    "two_tables_alike": (
        [_RETAIL, _CUSTOMERS, {**_RETAIL, "name": "retail_again"}],
        [{"kind": "customer", "where": {"prop__segment": "retail"}}],
        (
            _when("retail", "item_type", "customer"),
            _when("retail_again", "item_type", "customer"),
        ),
    ),
    "same_state": (
        [_CUSTOMERS, _GOLD],
        [{"kind": "customer", "state": {"loyalty": "gold"}}],
        (_when("gold", "item_type", "customer", partial=True),),
    ),
    "same_where_other_state": (
        [_RETAIL_GOLD, _CUSTOMERS],
        [{"kind": "customer", "where": {"prop__segment": "retail"}}],
        (
            _when("retail_gold", "item_type", "customer", partial=True),
            _when("customers", "item_type", "customer"),
        ),
    ),
    "no_table_alike": (
        [_RETAIL, _BUSINESS],
        [{"kind": "customer"}],
        (
            _when("retail", "item_type", "customer", partial=True),
            _when("business", "item_type", "customer", partial=True),
        ),
    ),
    "two_sources_one_item_type": (
        [_RETAIL, _CUSTOMERS],
        [
            {
                "kind": "customer",
                "item_type": "customer",
                "where": {"prop__segment": segment},
            }
            for segment in ("retail", "business")
        ],
        (
            _when("retail", "item_type", "customer", partial=True),
            _when("customers", "item_type", "customer"),
        ),
    ),
    "membership_source": (
        [
            {"name": "staff", "kind": "courier", "where": {"origin": "listed"}},
            _ORDERS,
            _COURIERS,
        ],
        [{"membership": _HOLDERS["membership"], "where": {"origin": "listed"}}],
        (
            _when("staff", "item_type", "courier.capacity__holders", partial=True),
            _when("couriers", "item_type", "courier.capacity__holders"),
        ),
    ),
}
"""Case -> (tables, log sources, the `item_id` entries)."""


@pytest.mark.parametrize("case", list(_LOG_CASES))
def test_log_item_type_names_the_tables_that_hold_its_items(
    case: str, spanning: Path
) -> None:
    """An item type one records source logs names only the tables that select
    alike, `partial` under `state` only; a `where` list in another order is
    not alike. Any other names every table of the kind (a membership source's
    owner), each once."""
    tables, log_sources, expected = _LOG_CASES[case]

    assert _references(spanning, tables, log_sources)["log"] == {"item_id": expected}


@pytest.mark.parametrize(
    ("logged_where", "log_partial"),
    [(None, True), ({"prop__name": "Ana"}, False)],
    ids=["log_unselected", "log_same_where"],
)
def test_where_dropped_on_corrupted_bundle_is_partial(
    spanning: Path,
    tmp_path: Path,
    logged_where: dict[str, object] | None,
    log_partial: bool,
) -> None:
    """A table whose `where` key a marked bundle lacks matches no row, so a
    reference to it is `partial`; a log source selects alike only when its
    own `where` was dropped too."""
    bundle = write_drifted_bundle(
        spanning, SPANNING_DRIFTS["courier_name_renamed"], tmp_path / "bundle"
    )

    references = _references(
        bundle,
        [{**_COURIERS, "where": {"prop__name": "Ana"}}, _ORDERS],
        [{"kind": "courier", "where": logged_where}],
    )

    assert references["orders"] == {
        "courier": (ColumnReference("couriers", "id", None, True),)
    }
    assert references["log"] == {
        "item_id": (_when("couriers", "item_type", "courier", partial=log_partial),)
    }


@pytest.mark.parametrize(
    ("logged_state", "log_partial"),
    [(None, True), ({"loyalty": "gold"}, False)],
    ids=["log_unselected", "log_same_state"],
)
def test_state_dropped_on_corrupted_bundle_is_partial(
    spanning: Path,
    tmp_path: Path,
    logged_state: dict[str, object] | None,
    log_partial: bool,
) -> None:
    """A table whose `state` lifecycle a marked bundle lacks matches no row,
    so a reference to it is `partial`. A log source that dropped the same
    `state` selects alike and, with no `state` left on the table, its entry
    is not `partial`."""
    bundle = write_drifted_bundle(
        spanning, SPANNING_DRIFTS["customer_loyalty_renamed"], tmp_path / "bundle"
    )

    references = _references(
        bundle,
        [_GOLD, _ORDERS],
        [{"kind": "customer", "state": logged_state}],
    )

    assert references["orders"] == {
        "customer": (ColumnReference("gold", "id", None, True),)
    }
    assert references["log"] == {
        "item_id": (_when("gold", "item_type", "customer", partial=log_partial),)
    }


# ---------------------------------------------------------------------------
# Claims 9-10: what states nothing
# ---------------------------------------------------------------------------


def test_any_kind_without_kind_column_states_only_a_single_target(
    spanning: Path,
) -> None:
    """Without its kind column an any-kind reference over two targets states
    nothing, and one over a single target an unconditional entry."""
    references = _references(
        spanning,
        [
            _CUSTOMERS,
            _ORDERS,
            _COURIERS,
            {**_DECISIONS, "columns": ["prop__subject"]},
            {**_WAITS, "columns": ["member__subject__id"]},
            {**_HOLDERS, "columns": ["member__subject__id"]},
        ],
    )

    assert references["decisions"] == {}
    assert references["waits"] == {}
    assert references["holders"] == {
        "courier_id": (ColumnReference("couriers", "id", None, False),),
        "subject_id": (ColumnReference("orders", "id", None, False),),
    }


def test_any_kind_without_declared_target_states_nothing(tmp_path: Path) -> None:
    """`idle`, which declares no target, has no entry beside `head`, which
    declares two."""
    emit_dir = build_any_kind_reference_emit(tmp_path)

    references = _references(emit_dir, [_CUSTOMERS, _ORDERS, _QUEUES])

    assert references["queues"] == {
        "head": (
            _when("customers", "head_kind", "customer"),
            _when("orders", "head_kind", "order"),
        )
    }


def test_target_without_a_table_has_no_entry(spanning: Path) -> None:
    """A type with no table here gets no entry, a junction over it being no
    table of it; the column's other targets stay, and a column or log left
    with none is absent."""
    references = _references(
        spanning, [_ORDERS, _DECISIONS, _HOLDERS], [{"kind": "customer"}]
    )

    assert references == {
        "orders": {},
        "decisions": {"subject": (_when("orders", "subject_kind", "order"),)},
        "holders": {"subject_id": (_when("orders", "subject_kind", "order"),)},
        "log": {},
    }

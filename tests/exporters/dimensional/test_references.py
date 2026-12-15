"""Where each `fk` and `date_ref` column of a dimensional export points
(claim 12).

Each test compiles a dimensional config the way the engine does and reads the
references stamped on its specs. The emit is the spanning fixture with
presentation ids (`_support/spanning.py`); the configs are `fact_order`, whose
`customer_key` is an fk into `dim_customer`, and that dimension in the shape
the test is about.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.dimensional_export import (
    ORDER_CUSTOMER_FK,
    dimensional_config,
    records_fact,
)
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning_presentation

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import ColumnReference
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path

_References = dict[str, dict[str, tuple[ColumnReference, ...]]]
"""Output table -> output column -> where it points."""

_CALENDAR = (ColumnReference("dim_date", "date_key", None, False),)


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit, presentation ids on customers and couriers."""
    emit_dir = tmp_path_factory.mktemp("spanning")
    write_spanning_presentation(emit_dir, 1001, "CR-", 2, 1)
    return emit_dir


def _references(
    emit_dir: Path,
    tables: Sequence[Mapping[str, object]],
    *,
    elected: str = "record_id",
    selected: Collection[str] | None = None,
) -> _References:
    """The references every compiled table is stamped with: all of `tables`,
    or the `selected` ones, under a customer election of `elected`."""
    config = ExportConfig.model_validate(
        {
            **dimensional_config({"customer": elected}, tables),
            "date_dimension": {"from": "2024-01-01", "to": "2024-12-31"},
        }
    )
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            config.dimensional,
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
            None,
            discard_notice_sink,
            None,
            election=resolve_election(emit.sidecar, config.keys),
            tables=selected,
        )
    return {spec.table_name: dict(spec.references) for spec in specs}


def _dim_customer(
    key: list[str], *columns: dict[str, object], scd: str = "type1"
) -> dict[str, object]:
    """`dim_customer` keyed by `key`, projecting `columns`."""
    return {
        "name": "dim_customer",
        "role": "dim",
        "scd": scd,
        "source": {"grain": "records", "kind": "customer"},
        "key": key,
        "columns": list(columns),
    }


def _fact_order(
    *columns: dict[str, object], target_key: str | None = None
) -> dict[str, object]:
    """`fact_order` with its `customer_key` fk, under `target_key` when given,
    then `columns`."""
    fk = {**ORDER_CUSTOMER_FK, "target_key": target_key}
    return records_fact("fact_order", "order", {"customer_key": fk}, columns)


_IDENTITIES = {
    "record_id": "customer_id",
    "record_index": "customer_no",
    "presentation_id": "customer_code",
}


def _every_identity(elected: str = "record_id") -> dict[str, object]:
    """`dim_customer` projecting each key style once, under a name of its own
    (`_IDENTITIES`), keyed by the `elected` one."""
    return _dim_customer(
        [_IDENTITIES[elected]],
        *({"name": name, "from": surface} for surface, name in _IDENTITIES.items()),
    )


@pytest.mark.parametrize(
    ("elected", "target_key", "column"),
    [
        ("record_id", None, "customer_id"),
        ("record_index", None, "customer_no"),
        ("presentation_id", None, "customer_code"),
        ("record_id", "record_index", "customer_no"),
        ("record_index", "record_id", "customer_id"),
    ],
)
def test_fk_names_the_column_of_its_key_style(
    spanning: Path, elected: str, target_key: str | None, column: str
) -> None:
    """An fk names the dimension's renamed column that carries the key style
    it resolves to: its `target_key`, else the kind's election."""
    references = _references(
        spanning,
        [_every_identity(elected), _fact_order(target_key=target_key)],
        elected=elected,
    )

    assert references == {
        "dim_customer": {},
        "fact_order": {
            "customer_key": (ColumnReference("dim_customer", column, None, False),)
        },
    }


@pytest.mark.parametrize(
    ("dimension", "target_key", "column"),
    [
        (
            _dim_customer(
                ["customer_id"],
                {"name": "source_id", "from": "record_id"},
                {"name": "customer_id", "from": "record_id"},
            ),
            None,
            "customer_id",
        ),
        (
            _dim_customer(
                ["customer_id"],
                {"name": "customer_id", "from": "record_id"},
                {"name": "first_no", "from": "record_index"},
                {"name": "second_no", "from": "record_index"},
            ),
            "record_index",
            "first_no",
        ),
        (
            _dim_customer(
                ["customer_id"], {"name": "customer_id", "from": "record_id"}
            ),
            "record_index",
            None,
        ),
    ],
    ids=["in_key_preferred", "none_in_key_first_declared", "not_projected"],
)
def test_fk_column_among_several_or_none(
    spanning: Path,
    dimension: dict[str, object],
    target_key: str | None,
    column: str | None,
) -> None:
    """Of two columns of the fk's key style the one in the dimension's `key`
    is named, else the first declared; a style the dimension does not project
    gives no column, and the entry stays."""
    references = _references(spanning, [dimension, _fact_order(target_key=target_key)])

    assert references["fact_order"] == {
        "customer_key": (ColumnReference("dim_customer", column, None, False),)
    }


_WITH_HISTORY = _dim_customer(
    ["customer_id", "valid_from"],
    {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
    {"name": "customer_id", "from": "record_id"},
    {"name": "loyalty", "from": "prop__state__loyalty"},
    {"name": "valid_from_key", "date_ref": {"scd_window": "valid_from"}},
    scd="type2",
)
"""`dim_customer` with history, its version start also a calendar key."""

_CREATED_KEY = {"name": "created_key", "date_ref": {"source": "created_sim_time"}}


def test_dimension_declared_after_its_fact_and_date_refs(spanning: Path) -> None:
    """A fact declared before its dimension names it all the same, and a
    `date_ref` names `dim_date.date_key` from an instant and from a version
    bound."""
    references = _references(spanning, [_fact_order(_CREATED_KEY), _WITH_HISTORY])

    assert references == {
        "fact_order": {
            "customer_key": (
                ColumnReference("dim_customer", "customer_id", None, False),
            ),
            "created_key": _CALENDAR,
        },
        "dim_customer": {"valid_from_key": _CALENDAR},
    }


def test_fact_compiled_without_its_dimension_states_no_fk(spanning: Path) -> None:
    """A selection that leaves the dimension out gives the fk no entry; the
    calendar key keeps its own."""
    references = _references(
        spanning,
        [_every_identity(), _fact_order(_CREATED_KEY)],
        selected={"fact_order"},
    )

    assert references == {"fact_order": {"created_key": _CALENDAR}}


def test_correlation_column_states_nothing(spanning: Path) -> None:
    """A `correlation` column is a degenerate key: no entry, with the
    dimension it could join right there."""
    degenerate = {"name": "customer_ref", "correlation": "prop__customer"}

    references = _references(spanning, [_every_identity(), _fact_order(degenerate)])

    assert set(references["fact_order"]) == {"customer_key"}

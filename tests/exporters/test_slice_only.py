"""Tests for the shared `slice_only` predicate (`is_slice_only`) every
policing surface consults, and its refusal-message renderer.
"""

from __future__ import annotations

import pytest
from _support.sidecar_builder import identity_column

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.exporters.slice_only import (
    is_slice_only,
    slice_only_refusal_message,
)
from fabulexa_forge.reader.errors import TemporalClassUnavailableError
from fabulexa_forge.reader.sidecar import Sidecar

_TRUNK_BRANCH: dict[str, object] = {
    "fork_path": "trunk",
    "parent": None,
    "forked_at": None,
    "slice_at": 0,
}


def _slice_only_column(name: str, column_type: str) -> dict[str, object]:
    """A records column entry declaring the slice_only class.

    Args:
        name: The column name.
        column_type: The column's DuckDB type.

    Returns:
        The column entry.
    """
    return {
        "name": name,
        "type": column_type,
        "history_tracked": False,
        "temporal_class": "slice_only",
    }


def _sidecar(columns: list[dict[str, object]]) -> Sidecar:
    """Build a minimal Sidecar with one records__actor table.

    Args:
        columns: The table's column entries.

    Returns:
        The parsed Sidecar.
    """
    raw: dict[str, object] = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [_TRUNK_BRANCH],
        "tables": [
            {
                "name": "records__actor",
                "category": "records",
                "record_kind": "actor",
                "columns": columns,
                "rows": 1,
            }
        ],
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }
    return Sidecar.from_raw(raw)


# ---------------------------------------------------------------------------
# is_slice_only
# ---------------------------------------------------------------------------


def test_non_prop_name_returns_false_with_no_class_read() -> None:
    """A non-prop__ name is outside the population; no class read (the table
    doesn't even declare the column, so a class read would raise)."""
    sidecar = _sidecar([identity_column("record_id", "VARCHAR")])
    assert is_slice_only(sidecar, "actor", "record_id") is False


def test_slice_only_prop_column_is_true() -> None:
    """A prop__ column declaring slice_only is in the population."""
    sidecar = _sidecar([_slice_only_column("prop__loyalty_tier", "VARCHAR")])
    assert is_slice_only(sidecar, "actor", "prop__loyalty_tier") is True


@pytest.mark.parametrize("temporal_class", ["constant", "tracked"])
def test_constant_and_tracked_are_false(temporal_class: str) -> None:
    """Only slice_only columns are in the population."""
    sidecar = _sidecar(
        [
            {
                "name": "prop__status",
                "type": "VARCHAR",
                "history_tracked": temporal_class == "tracked",
                "temporal_class": temporal_class,
            }
        ]
    )
    assert is_slice_only(sidecar, "actor", "prop__status") is False


def test_prop_type_type_column_slice_only_is_refused() -> None:
    """A `prop__<type>_type` column declaring slice_only is an ordinary author
    column: it is refused like any other slice_only column (no carve-out)."""
    sidecar = _sidecar([_slice_only_column("prop__actor_type", "VARCHAR")])
    assert is_slice_only(sidecar, "actor", "prop__actor_type") is True


def test_lifecycle_entered_column_is_refused() -> None:
    """A lifecycle's engine-written `prop__entered__<L>` column carries the
    slice_only class and is refused."""
    sidecar = _sidecar([_slice_only_column("prop__entered__fulfilment", "BIGINT")])
    assert is_slice_only(sidecar, "actor", "prop__entered__fulfilment") is True


def test_missing_pair_propagates_temporal_class_unavailable() -> None:
    """A prop__ column carrying no temporal attributes at all raises rather than
    being inferred as any class."""
    sidecar = _sidecar([{"name": "prop__loyalty_tier", "type": "VARCHAR"}])
    with pytest.raises(TemporalClassUnavailableError):
        is_slice_only(sidecar, "actor", "prop__loyalty_tier")


# ---------------------------------------------------------------------------
# slice_only_refusal_message
# ---------------------------------------------------------------------------


def test_refusal_message_names_table_column_class_and_contract_fact() -> None:
    """The rendered message names the output table.column, the base
    table.column, the class, and the slice-fact contract clause."""
    message = slice_only_refusal_message(
        "dim_actor", "tier", "column", "actor", "prop__loyalty_tier"
    )
    assert "dim_actor" in message
    assert "tier" in message
    assert "records__actor.prop__loyalty_tier" in message
    assert "temporal_class: slice_only" in message
    assert "known only at the emit's slice" in message

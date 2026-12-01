"""Tests for exporters.populations: check_kind_declared.

Sidecars are built directly via `Sidecar.from_raw` (the check is
sidecar-only, no DuckDB needed), mirroring test_election.py's fixture style.
"""

from __future__ import annotations

import pytest

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.errors import SourceTableKindUnknown
from fabulexa_forge.exporters.populations import check_kind_declared
from fabulexa_forge.reader.sidecar import Sidecar


def _trip_sidecar() -> Sidecar:
    """A sidecar declaring one records__trip table."""
    return Sidecar.from_raw(
        {
            "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
            "branches": [{"fork_path": "trunk", "parent": None, "slice_at": 1000}],
            "tables": [
                {
                    "name": "records__trip",
                    "category": "records",
                    "record_kind": "trip",
                    "columns": [
                        {"name": "fork_path", "type": "VARCHAR"},
                        {"name": "record_id", "type": "VARCHAR"},
                    ],
                    "rows": 1,
                }
            ],
            "types": {},
            "lifecycles": {},
            "engine_kinds": {},
        }
    )


def test_declared_kind_passes() -> None:
    """A kind with a records__<kind> table is a population; the check passes."""
    check_kind_declared(_trip_sidecar(), "table 'trips'", "trip")


def test_unknown_kind_raises_source_table_kind_unknown() -> None:
    """A declared kind with no records__<kind> table -> SourceTableKindUnknown,
    message prefixed with the verbatim owner label."""
    with pytest.raises(SourceTableKindUnknown, match=r"table 'trips': kind 'ghost'"):
        check_kind_declared(_trip_sidecar(), "table 'trips'", "ghost")


def test_unknown_kind_names_events_source_owner() -> None:
    """The 'events source #<n>' owner form appears verbatim."""
    with pytest.raises(SourceTableKindUnknown, match=r"events source #2: kind 'ghost'"):
        check_kind_declared(_trip_sidecar(), "events source #2", "ghost")

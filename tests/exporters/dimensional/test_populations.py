"""Tests for the dimensional FK surface resolution
(`exporters/dimensional/populations.py`): `resolve_fk_surface` (one FK edge's
resolved surface — explicit override or inheritance of the target kind's
elected surface).

Sidecar-only (no DuckDB): the function under test is a pure function of
(election, arguments), so every test builds a sidecar directly via
`Sidecar.from_raw`, mirroring `tests/exporters/test_election.py`'s style.
"""

from __future__ import annotations

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.exporters.dimensional.populations import resolve_fk_surface
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.reader.sidecar import Sidecar

# ---------------------------------------------------------------------------
# Sidecar-building helpers
# ---------------------------------------------------------------------------


def _col(name: str, type_: str = "VARCHAR") -> dict[str, object]:
    return {"name": name, "type": type_}


def _records_table(kind: str) -> dict[str, object]:
    """Build a raw records__<kind> table entry."""
    return {
        "name": f"records__{kind}",
        "category": "records",
        "record_kind": kind,
        "columns": [
            _col("fork_path"),
            _col("record_id"),
            _col("presentation_id"),
            _col("created_sim_time", "BIGINT"),
            _col("active", "BOOLEAN"),
            _col("deactivated_at", "BIGINT"),
            _col("last_mutation_sim_time", "BIGINT"),
        ],
        "rows": 1,
    }


def _entity_sidecar() -> Sidecar:
    """Two kinds, `entity` and `widget`, with no presentation_keys claim."""
    return Sidecar.from_raw(
        {
            "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
            "types": {},
            "lifecycles": {},
            "engine_kinds": {},
            "branches": [
                {
                    "fork_path": "trunk",
                    "parent": None,
                    "forked_at": None,
                    "slice_at": 1000,
                }
            ],
            "tables": [_records_table("entity"), _records_table("widget")],
        }
    )


# ---------------------------------------------------------------------------
# resolve_fk_surface
# ---------------------------------------------------------------------------


class TestResolveFkSurface:
    def test_explicit_override_wins_over_any_election(self) -> None:
        election = resolve_election(_entity_sidecar(), {"entity": "record_index"})
        assert resolve_fk_surface(election, "entity", "record_id") == "record_id"

    def test_inherits_the_target_kinds_elected_surface(self) -> None:
        election = resolve_election(_entity_sidecar(), {"entity": "record_index"})
        assert resolve_fk_surface(election, "entity", None) == "record_index"

    def test_no_election_and_no_override_defaults_record_id(self) -> None:
        election = resolve_election(_entity_sidecar(), None)
        assert resolve_fk_surface(election, "widget", None) == "record_id"

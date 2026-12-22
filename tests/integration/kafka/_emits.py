"""The emits the Kafka rig's tests build.

Shared by `test_kafka_cli.py`, which streams them to a live broker, and
`test_kafka_emits.py`, which holds each to `validate` without a broker, so
`make check` sees an emit the rig would build that no longer conforms.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.sidecar_builder import identity_column, prop_column
from _support.spanning import write_spanning

from exporters._corrupted_bundles import SPANNING_DRIFTS, write_drifted_bundle
from exporters.streaming._helpers import write_positional_emit

if TYPE_CHECKING:
    from pathlib import Path

_DAY = 86_400_000_000_000

_RECORD_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]


def build_emit(tmp_path: Path, kind: str) -> Path:
    """Build a minimal emit with two records and multiple history rows, sliced
    at its last row."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    return write_positional_emit(
        tmp_path,
        records={
            kind: (
                _RECORD_COLS,
                [
                    ("trunk", "r001", 1 * _DAY, True, None, 2 * _DAY, 0, "active"),
                    ("trunk", "r002", 2 * _DAY, True, None, 2 * _DAY, 1, "pending"),
                ],
            )
        },
        history=[
            ("trunk", kind, "r001", "status", 1 * _DAY, "initial"),
            ("trunk", kind, "r001", "status", 2 * _DAY, "active"),
            ("trunk", kind, "r002", "status", 2 * _DAY, "pending"),
        ],
        slice_at=2 * _DAY,
    )


def build_units_dropped_bundle(root: Path) -> Path:
    """The spanning fixture with `records__courier.prop__capacity__units`
    dropped by a real `corrupt` run (a marked bundle), under `root`; the clean
    fixture it was corrupted from is `root/clean`."""
    clean = root / "clean"
    clean.mkdir(parents=True)
    write_spanning(clean, None)
    return write_drifted_bundle(
        clean,
        SPANNING_DRIFTS["courier_capacity_units_dropped"],
        root / "courier_capacity_units_dropped",
    )

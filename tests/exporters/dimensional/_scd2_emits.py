"""The SCD-2 version-boundary claim emits, written through `write_emit` only.

Test-local builder emits beside the spanning fixture (which cannot witness the
boundary rule): the security-logs-shaped emit, a dimension type whose lifecycle
changes between changes of its tracked author property. Sim times are whole
seconds in nanoseconds under a `runtime` anchor (UTC, 2024-01-01); the trunk is
sliced one flip interval after the last flip.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

SECOND_NS = 1_000_000_000
"""One second of sim time (sim times are nanoseconds)."""

FLIP_INTERVAL_NS = 10 * SECOND_NS
"""The lifecycle emit's flip spacing: flip `k` (1-based) is at `k * 10 s`."""

CHANGE_OFFSET_NS = 5 * SECOND_NS
"""How long after its flip an `os_version` change lands (never on a flip)."""

_POSTURE = LifecycleDecl(
    name="posture",
    initial_state="clean",
    states=(
        StateDecl("clean"),
        StateDecl("flagged"),
        StateDecl("retired", terminal=True, deactivates_record=False),
    ),
)

_RUNTIME = {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00+00:00"}


def flip_instants(flips: int) -> list[int]:
    """The sim times of a record's posture flips: 10 s, 20 s, ... `flips` times."""
    return [k * FLIP_INTERVAL_NS for k in range(1, flips + 1)]


def change_instants(flips: int, changes: int) -> list[int]:
    """The sim times of `os_version`'s changes `build-1`..`build-<changes>`.

    Change `j` lands 5 s after flip `j * flips // (changes + 1)`, so the
    changes are spaced evenly through the flips and never on a flip instant.
    """
    return [
        (j * flips // (changes + 1)) * FLIP_INTERVAL_NS + CHANGE_OFFSET_NS
        for j in range(1, changes + 1)
    ]


def _posture_after(flip_count: int) -> str:
    """The posture after `flip_count` flips: `clean` and `flagged` alternate."""
    return "flagged" if flip_count % 2 == 1 else "clean"


def _host_history(
    record_id: str, flips: list[int], changes: list[int]
) -> list[dict[str, object]]:
    """One host's tracked series, creation-seed rows at 0 included."""
    rows = [
        history_row("host", record_id, "state__posture", 0, "clean"),
        history_row("host", record_id, "run__posture", 0, "1"),
        history_row("host", record_id, "os_version", 0, "build-0"),
    ]
    rows.extend(
        history_row("host", record_id, "state__posture", at, _posture_after(k))
        for k, at in enumerate(flips, start=1)
    )
    rows.extend(
        history_row("host", record_id, "os_version", at, f"build-{j}")
        for j, at in enumerate(changes, start=1)
    )
    return rows


def _host_record(
    record_id: str, record_index: int, flips: list[int], changes: list[int]
) -> dict[str, object]:
    """One host's records row, carrying its slice values."""
    last_flip = flips[-1] if flips else 0
    return {
        **structural_row(
            record_id,
            record_index,
            0,
            max([0, *flips, *changes]),
            "listed",
            None,
        ),
        "prop__state__posture": _posture_after(len(flips)),
        "prop__run__posture": 1,
        "prop__entered__posture": last_flip,
        "prop__os_version": f"build-{len(changes)}",
    }


def write_lifecycle_dimension_emit(
    dest: Path,
    records: int,
    flips: int,
    changes: int,
) -> None:
    """Write the security-logs-shaped emit (the doc, Decision 31) into `dest`.

    One dimension type `host` (origin `listed`; lifecycle `posture`: `clean`
    initial, `flagged`, `retired` terminal; tracked author property
    `prop__os_version` VARCHAR) with `records` records `h000`..., all created at 0
    under a `runtime` anchor (UTC, 2024-01-01), sim times whole seconds in ns. Each
    record's `state__posture` flips `clean`/`flagged` at 10 s, 20 s, ... `flips`
    times; `os_version` goes `build-0` at 0 then `build-1`..`build-<changes>` at
    instants 5 s after evenly spaced flips, never on a flip instant. The kind's tracked set is
    `os_version`, `state__posture`, `run__posture`; a table projecting only
    `os_version` has `1 + changes` versions per record, the whole set
    `1 + flips + changes`. Through `write_emit` only; the records rows carry each
    record's slice values.
    """
    flip_at = flip_instants(flips)
    change_at = change_instants(flips, changes)
    record_ids = [f"h{index:03d}" for index in range(records)]
    host = TypeDecl(
        name="host",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__os_version",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
        lifecycles=("posture",),
        element_columns={
            "roles__bound": role_elements(),
            "roles__output": role_elements(),
        },
    )
    write_emit(
        dest,
        types=(host,),
        lifecycles=(_POSTURE,),
        rows={
            "history": [
                row
                for record_id in record_ids
                for row in _host_history(record_id, flip_at, change_at)
            ],
            "records__host": [
                _host_record(record_id, index, flip_at, change_at)
                for index, record_id in enumerate(record_ids)
            ],
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": (flips + 1) * FLIP_INTERVAL_NS,
                "replication": "",
            },
        ),
        extra={"runtime": _RUNTIME},
    )

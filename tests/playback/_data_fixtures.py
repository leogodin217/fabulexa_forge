"""Data-bearing emit scaffold for playback event-stream tests.

`_fixtures.py` is sidecar-only (resolve_selection needs no data); the event
stream reads real rows, so this module builds an in-process emit with actual
records, membership and `history` tables -- generic over an arbitrary set of
record kinds and membership tables so one builder serves the whole Phase 6
test matrix.

Every emit is written through `exporters.streaming._helpers.write_positional_emit`,
whose docstring lists what the base-format contract forces: each kind a
listed-origin declared type, a `queue`-owned collection the engine kind
`engine__queue`'s `waiters`, any other collection its owner's
`capacity__holders`, and `join_index` derived from the rows.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from exporters.streaming._helpers import write_positional_emit

if TYPE_CHECKING:
    from pathlib import Path

FORK_PATH = "trunk"


class RecordSpec:
    """One records__<kind> table's columns and rows."""

    def __init__(
        self, kind: str, cols: list[dict[str, object]], rows: list[tuple[Any, ...]]
    ) -> None:
        self.kind = kind
        self.cols = cols
        self.rows = rows


class MembershipSpec:
    """One membership__<owner_kind>__<property> table's columns and rows."""

    def __init__(
        self,
        owner_kind: str,
        property_name: str,
        cols: list[dict[str, object]],
        rows: list[tuple[Any, ...]],
    ) -> None:
        self.owner_kind = owner_kind
        self.property_name = property_name
        self.cols = cols
        self.rows = rows


def build_data_emit(
    tmp_path: Path,
    records: list[RecordSpec],
    memberships: list[MembershipSpec] | None = None,
    history_rows: list[tuple[Any, ...]] | None = None,
    branches: list[dict[str, object]] | None = None,
    extra: dict[str, object] | None = None,
) -> Path:
    """Build a multi-table emit: N record kinds, N membership tables, history.

    Args:
        tmp_path: pytest tmp_path — both run.duckdb and base.json land here.
        records: One entry per records__<kind> table.
        memberships: One entry per membership__<owner>__<property> table.
        history_rows: Rows for the shared 'history' table (always created,
            possibly empty).
        branches: Sidecar branches list; defaults to a single trunk branch.
        extra: Extra top-level sidecar fields (e.g. enum_domains).

    Returns:
        tmp_path, ready for open_emit.
    """
    return write_positional_emit(
        tmp_path,
        records={record.kind: (record.cols, record.rows) for record in records},
        memberships={
            (membership.owner_kind, membership.property_name): (
                membership.cols,
                membership.rows,
            )
            for membership in memberships or []
        },
        history=history_rows or [],
        branches=branches,
        extra=extra,
    )

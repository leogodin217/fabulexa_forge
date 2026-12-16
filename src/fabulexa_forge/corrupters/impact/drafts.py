"""The impact model's runtime types: acts, drafts, the resolution scope, and
the check-oracle protocol.

An operation reports each defect it injects as a `DefectDraft` carrying its
acts (what it did to the working set); impact is then resolved check by check
from those acts by one `CheckOracle` per breakable check. See
`docs/architecture/corrupters.md` § The impact
model and § Surface.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping

    import pyarrow

    from fabulexa_forge.corrupters.manifest import Locator
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import Sidecar

CheckCode = Literal[
    "C3", "C6", "C7", "C9", "C10", "C11", "C12", "C13", "C16", "C17", "C18", "C19",
    "C20",
]  # fmt: skip
"""A conformance check a corrupter can break: the codes an oracle declares."""

Sentinel = Literal["contract-only", "none"]
"""A defect's impact when no check fires: a broken contract rule, or none."""


class ContractRule(StrEnum):
    """Forge's names for the contract rules no conformance check reads, each
    stated as the rule that should hold, in table order
    (`docs/architecture/corrupters.md` § The impact vocabulary)."""

    HISTORY_TIME_INCREASES = "history-time-increases"
    """A series' `sim_time` strictly increases."""
    HISTORY_VALUE_CHANGES = "history-value-changes"
    """Consecutive rows of a series differ in value."""
    HISTORY_WITHIN_SLICE = "history-within-slice"
    """`history` ends at `slice_at`."""
    ONE_ROW_PER_RECORD = "one-row-per-record"
    """One records row per `(fork_path, record_id)`."""
    RECORD_INDEX_DENSE = "record-index-dense"
    """`record_index` runs 0..n-1 in creation order."""
    DECLARED_VALUE_HOLDS = "declared-value-holds"
    """A value satisfies its column's `required`, `min` and `max`."""
    MEMBERSHIP_OWNER_EXISTS = "membership-owner-exists"
    """A membership row's owner has a records row."""
    ENGINE_COLUMN_HOLDS_TYPE = "engine-column-holds-type"
    """An engine-written column keeps its contract type and is never NULL
    where the contract says so."""
    INTERVAL_WITHIN_HOLDER = "interval-within-holder"
    """A holders or waiters interval ends no later than its holder and its
    run."""


@dataclass(frozen=True)
class CellAct:
    """A value written into an existing row's cell (an edge's co-writes are
    separate acts)."""

    table: str
    row: "Mapping[str, object]"
    """The row's full content after the write."""
    column: str
    before: object
    after: object


@dataclass(frozen=True)
class RowAddedAct:
    """A row added by copying (duplicate_rows) or cloning (insert_rows)."""

    table: str
    row: "Mapping[str, object]"
    transformed: tuple[str, ...]
    """The columns this act transformed in the new row (jitter, mutation,
    resample, a phantom's fresh record_id and record_index); empty for an exact
    copy."""


@dataclass(frozen=True)
class RowRemovedAct:
    """A row removed (delete_rows, drop_events, freeze_series)."""

    table: str
    row: "Mapping[str, object]"
    """The removed row's content in the operation-start state."""


@dataclass(frozen=True)
class ColumnAct:
    """A column renamed, retyped or dropped (schema_drift)."""

    table: str
    change: Literal["rename", "retype", "drop"]
    column_before: str
    column_after: str | None
    """The column's name after the change; None for a drop."""


DefectAct = CellAct | RowAddedAct | RowRemovedAct | ColumnAct
"""Anything one defect did to the working set."""


@dataclass(frozen=True)
class DefectDraft:
    """One defect as an operation reports it, before its impact is resolved."""

    defect_class: str
    rule: str
    location: "Locator"
    acts: tuple[DefectAct, ...]
    """Non-empty: every act this one defect performed."""
    orphaned: tuple[str, str] | None = None
    """(kind, record_id) this defect may orphan: set by delete_rows on a
    records row (its kind and id), by dangle_reference (the target kind and the
    sentinel), by mistype_reference (the target kind and the misspelt id) and
    by mutate_cells on a reference's `history.value` (the kind and id the new
    text names); None for every other draft. An internal runtime field with a
    benign default, so the other operations construct drafts unchanged. The
    engine attaches the pair's orphan key, if this run or an earlier one
    recorded one, after the last operation."""


@dataclass(frozen=True)
class AppliedOperation:
    """What one operation's apply returns to the engine."""

    kind: str
    tables: tuple[str, ...]
    units_selected: int
    units_affected: int
    drafts: tuple[DefectDraft, ...]
    before: "Mapping[str, pyarrow.Table]"
    """The operation-start content of every table the operation replaced:
    references to the replaced Arrow tables (immutable; the state replaces
    entries, so no copy is made)."""


@dataclass(frozen=True)
class ResolutionScope:
    """Everything one operation's impact resolution reads."""

    before: "Mapping[str, pyarrow.Table]"
    """The operation-start content of every table the operation replaced."""
    state: "CorruptState"
    """The working set, as of after the operation."""
    drafts: tuple[DefectDraft, ...]
    sidecar: "Sidecar"
    """The source sidecar."""
    fork_path: str
    slice_at: int

    def start_data(self, table: str) -> "pyarrow.Table":
        """`table`'s operation-start content: its replaced content when the
        operation replaced it, else its current content.

        Args:
            table: A working-set table name.

        Returns:
            The table's Arrow content at operation start.
        """
        replaced = self.before.get(table)
        return replaced if replaced is not None else self.state.tables[table].data


class CheckOracle(Protocol):
    """One breakable check's oracle: which drafts declare it."""

    code: CheckCode
    """The check this oracle declares."""

    def declaring_drafts(self, scope: ResolutionScope) -> frozenset[int]:
        """The drafts that declare this check.

        Finds every subject of the check that the drafts' acts can reach and
        that fails on the post-operation state, then returns the index of each
        draft that participates in one (§ The impact model). Mirrors forge's
        validate for this check: the same predicate, gates, skips and
        duplicate handling. An oracle whose read set no act of scope.drafts
        reaches issues no statement and returns the empty set. Otherwise it
        issues a fixed number of statements on scope.state.connection, which
        may grow with the number of tables the acts touch and never with
        len(scope.drafts).

        Args:
            scope: The operation's resolution scope.

        Returns:
            Indices into scope.drafts.
        """
        ...

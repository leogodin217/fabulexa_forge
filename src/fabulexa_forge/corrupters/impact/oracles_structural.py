"""The oracles for the structural checks a column act can break: C3 and C12.

Both read the post-operation `WorkingTable` specs, which are what the writer
will write (`write_base_emit` rebuilds each table entry from its spec and
copies every registry verbatim), and issue no statement. A subject is a table
entry; its read set is the entry's column list, so only a column act
participates (Decision 10). Each evaluates the reader's own clause functions
on the post-operation entries, so its predicate is `validate`'s. See
`docs/architecture/pending/corrupters-over-declared-types.md` § The impact
model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.corrupters.impact.drafts import ColumnAct
from fabulexa_forge.corrupters.impact.touched import (
    column_act_drafts,
    draft_acts,
    written_specs,
)
from fabulexa_forge.reader.conformance import (
    _check_c3_column,
    _check_c12_type,
    _records_by_kind,
)

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.impact.drafts import CheckCode, ResolutionScope


def _drifted_tables(scope: "ResolutionScope") -> set[str]:
    """Every table a column act of scope.drafts names."""
    return {act.table for _draft, act in draft_acts(scope, ColumnAct)}


def c3_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C3: a column act on a table whose column entry
    fails C3's column clauses (`_check_c3_column`) after the operation, or on
    the owning kind's records table of an `ids_of_kind_in` entry that fails
    (the named column renamed or dropped).

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    drifted = _drifted_tables(scope)
    if not drifted:
        return frozenset()
    sidecar = scope.sidecar
    kinds = frozenset(sidecar.types()) | frozenset(sidecar.engine_kinds())
    tables = written_specs(scope)
    records = {spec.record_kind: spec for spec in tables if spec.category == "records"}
    declaring: set[int] = set()
    for spec in tables:
        owner = records.get(spec.record_kind)
        owner_columns = (
            frozenset(c.name for c in owner.columns) if owner is not None else None
        )
        for idx, column in enumerate(spec.columns):
            reaching = {spec.name} if spec.name in drifted else set()
            if column.ids_of_kind_in is not None and owner is not None:
                reaching |= {owner.name} & drifted
            if not reaching:
                continue
            messages: list[str] = []
            _check_c3_column(spec, idx, kinds, owner_columns, messages)
            if messages:
                for table in reaching:
                    declaring |= column_act_drafts(scope, table, None)
    return frozenset(declaring)


def c12_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C12: a column act on a type's records table whose
    per-type clauses (`_check_c12_type`) fail after the operation.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    drifted = _drifted_tables(scope)
    if not drifted:
        return frozenset()
    sidecar = scope.sidecar
    types = sidecar.types()
    lifecycles = sidecar.lifecycles()
    tables = written_specs(scope)
    records = _records_by_kind(tables)
    declaring: set[int] = set()
    for name, type_entry in types.items():
        spec = records.get(name)
        if spec is None or spec.name not in drifted:
            continue
        messages: list[str] = []
        _check_c12_type(type_entry, types, lifecycles, tables, records, messages)
        if messages:
            declaring |= column_act_drafts(scope, spec.name, None)
    return frozenset(declaring)


class C3Oracle:
    """C3: required tables and reference targets, per column entry."""

    code: "CheckCode" = "C3"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c3_declaring_drafts`."""
        return c3_declaring_drafts(scope)


class C12Oracle:
    """C12: registry consistency, per type's records-table entry."""

    code: "CheckCode" = "C12"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c12_declaring_drafts`."""
        return c12_declaring_drafts(scope)

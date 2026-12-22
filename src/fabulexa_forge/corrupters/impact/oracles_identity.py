"""The oracles for the identity checks: C19 (origin and links), C20 (join
order), C23 (record order) and C25 (presentation keys).

C19 has two subject shapes: a type row's origin clauses (row-local, a row
clause over its `origin`, `origin_number` and link cells, a copy counting
only the cells it transformed) and an origin group `(origin, fork_path,
origin_number[, link])` (cross-row: every row of the group, so an exact copy
of a numbered row breaks it). C20's subject is one owner's rows in one
membership table. C23 has two: a records identity (a repeated `record_id`)
and a fork_path's index sequence in one records table. C25's is a key group:
the rows sharing a `presentation_id` within its `unique_within`. Each group subject is
evaluated with `validate`'s statement restricted to the touched groups
(`groups.group_drafts`, `groups.failing_groups`). See
`docs/architecture/corrupters.md` § The impact
model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters.impact.groups import (
    GROUP_ROWS,
    dense_order_sql,
    failing_groups,
    group_drafts,
)
from fabulexa_forge.corrupters.impact.oracles_rows import (
    IDENTITY_COLUMNS,
    RowClause,
    carries,
    quoted,
    row_clause_drafts,
)
from fabulexa_forge.corrupters.impact.touched import (
    act_images,
    undeclared_column_drafts,
    written_specs,
)
from fabulexa_forge.reader.carriage import is_text_carried
from fabulexa_forge.reader.conformance import (
    PS_ENGINE_ORIGIN,
    PS_LISTED_FORM,
    presentation_breaks_sql,
    presentation_key_entries,
    presentation_key_scope,
    records_by_kind,
)
from fabulexa_forge.reader.records_columns import PROP_PREFIX

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.corrupters.impact.drafts import CheckCode, ResolutionScope
    from fabulexa_forge.reader.sidecar import OriginEntry, TableSpec, TypeEntry

_ORIGIN_GROUP_KEYS = ("origin", "fork_path", "origin_number", "link")
"""An origin group's key: its entry, branch, number, and its own link's value
(NULL for an entry without a declared link)."""

_OWNER_KEYS = ("fork_path", "record_id")
"""A membership owner's key (C20's group)."""

_JOIN_ORDER_COLUMNS = frozenset({*_OWNER_KEYS, "join_index", "joined_sim_time"})
"""The membership cells C20 reads."""

_INDEX_COLUMNS = frozenset({"fork_path", "record_index", "created_sim_time"})
"""The records cells C23's index sequence reads."""

_PRESENTATION_ID = "presentation_id"
_PRESENTATION_COLUMNS = frozenset({"fork_path", "record_id", _PRESENTATION_ID})
"""The records cells C25 reads; a write to `fork_path` or `presentation_id`
moves a row between key groups."""


def _origins(type_entry: "TypeEntry") -> list["OriginEntry"]:
    """A type's origin entries, in position order."""
    return sorted(type_entry.origins.values(), key=lambda o: o.position)


def _links(spec: "TableSpec", origins: "Sequence[OriginEntry]") -> tuple[str, ...]:
    """The link columns `_check_c19_type` reads: each origin's
    `prop__<link>` the table declares, once, in origin order."""
    declared = {c.name for c in spec.columns}
    return tuple(
        dict.fromkeys(
            PROP_PREFIX + origin.link
            for origin in origins
            if origin.link is not None and PROP_PREFIX + origin.link in declared
        )
    )


def _own_link(origin: "OriginEntry", links: "Sequence[str]") -> str | None:
    """The origin's own link column, when the table declares it."""
    if origin.link is None or PROP_PREFIX + origin.link not in links:
        return None
    return PROP_PREFIX + origin.link


def origin_clause(type_entry: "TypeEntry", links: "Sequence[str]") -> RowClause:
    """C19's per-row clauses on one type row (`_check_c19_type`,
    `_c19_entry_reasons`): its origin is not a key of the type's origins, or
    under its entry its origin_number is not NULL exactly on a listed row or
    a link column is not non-NULL exactly on the entry that declares it.

    Args:
        type_entry: The type.
        links: The link columns the table declares.

    Returns:
        The row's clause.
    """
    origin = quoted("origin")
    number = quoted("origin_number")
    terms = [f"{origin} IS NULL OR NOT list_contains(?::VARCHAR[], {origin})"]
    params: list[object] = [list(type_entry.origins)]
    for entry in _origins(type_entry):
        numbered = "NOT NULL" if entry.form == PS_LISTED_FORM else "NULL"
        own = PROP_PREFIX + entry.link if entry.link is not None else None
        reasons = [f"{number} IS {numbered}"] + [
            f"{quoted(link)} IS {'NULL' if link == own else 'NOT NULL'}"
            for link in links
        ]
        terms.append(f"{origin} = ? AND ({' OR '.join(reasons)})")
        params.append(entry.origin_id)
    return RowClause(
        columns=("origin", "origin_number", *links),
        failing_sql=" OR ".join(f"({term})" for term in terms),
        params=tuple(params),
        reads=(),
    )


def _engine_origin_clause() -> RowClause:
    """C19 on one engine row: its origin is not `engine`."""
    return RowClause(
        columns=("origin",),
        failing_sql=f"{quoted('origin')} IS DISTINCT FROM ?",
        params=(PS_ENGINE_ORIGIN,),
        reads=(),
    )


def _origin_group(
    image: "Mapping[str, object]",
    entries: "Mapping[str, OriginEntry]",
    links: "Sequence[str]",
) -> tuple[object, ...] | None:
    """The origin group a type row image belongs to; None for a row of no
    entry or without an origin_number (C19 groups only numbered rows)."""
    origin = image["origin"]
    entry = entries.get(origin) if isinstance(origin, str) else None
    if entry is None or image["origin_number"] is None:
        return None
    own = _own_link(entry, links)
    return (
        origin,
        image["fork_path"],
        image["origin_number"],
        image[own] if own is not None else None,
    )


def _origin_projection(
    type_entry: "TypeEntry", links: "Sequence[str]"
) -> tuple[str, tuple[object, ...]]:
    """Every numbered row of the type as its origin group key, per entry."""
    selects: list[str] = []
    params: list[object] = []
    for entry in _origins(type_entry):
        own = _own_link(entry, links)
        link = quote_identifier(own) if own is not None else "NULL::VARCHAR"
        selects.append(
            f'SELECT "origin", "fork_path", "origin_number", {link} AS "link"'
            ' FROM {data} WHERE "origin" = ? AND "origin_number" IS NOT NULL'
        )
        params.append(entry.origin_id)
    return " UNION ALL ".join(selects), tuple(params)


def _origin_group_drafts(
    scope: "ResolutionScope", spec: "TableSpec", type_entry: "TypeEntry"
) -> frozenset[int]:
    """The drafts touching an origin group of the type that more than one
    row shares after the operation: an added or removed numbered row, or a
    write to its origin, origin_number or a link cell (before and after)."""
    if not type_entry.origins:
        return frozenset()
    links = _links(spec, _origins(type_entry))
    entries = type_entry.origins
    touches = [
        (draft, key)
        for draft, image in act_images(
            scope,
            spec.name,
            added=True,
            removed=True,
            columns={"origin", "origin_number", "fork_path", *links},
        )
        if (key := _origin_group(image, entries, links)) is not None
    ]
    projection, params = _origin_projection(type_entry, links)
    keys = ", ".join(quote_identifier(key) for key in _ORIGIN_GROUP_KEYS)
    return group_drafts(
        scope.state,
        scope.state.tables[spec.name].data,
        _ORIGIN_GROUP_KEYS,
        touches,
        f"SELECT {keys} FROM {GROUP_ROWS} GROUP BY {keys} HAVING count(*) > 1",
        params,
        projection,
    )


def c19_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C19 (`_check_c19`): those reaching a type row
    whose origin clauses fail, an origin group more than one row shares, or
    an engine row whose origin is not `engine`, after the operation; on an
    entry lacking a column C19 reads, those reaching the entry
    (`undeclared_column_drafts`).

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    types = scope.sidecar.types()
    engine_kinds = scope.sidecar.engine_kinds()
    declaring: set[int] = set()
    for kind, spec in records_by_kind(written_specs(scope)).items():
        if kind in types:
            type_entry = types[kind]
            links = _links(spec, _origins(type_entry))
            undeclared = undeclared_column_drafts(
                scope,
                spec,
                ("fork_path", "record_id", "origin", "origin_number", *links),
            )
            if undeclared is not None:
                declaring |= undeclared
                continue
            clause = origin_clause(type_entry, links)
            declaring |= row_clause_drafts(scope, spec.name, (clause,), {})
            declaring |= _origin_group_drafts(scope, spec, type_entry)
        elif kind in engine_kinds:
            undeclared = undeclared_column_drafts(scope, spec, ("record_id", "origin"))
            if undeclared is not None:
                declaring |= undeclared
                continue
            clause = _engine_origin_clause()
            declaring |= row_clause_drafts(scope, spec.name, (clause,), {})
    return frozenset(declaring)


def c20_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C20 (`_check_c20`): those touching an owner's
    rows in a membership table (an added or removed row, or a write to its
    owner, join_index or joined_sim_time) whose join_index does not run
    0..n-1 or whose joined_sim_time decreases as it rises, after the
    operation; on an entry lacking a column C20 reads, those reaching the
    entry (`undeclared_column_drafts`).

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    declaring: set[int] = set()
    for spec in written_specs(scope):
        if spec.category != "membership":
            continue
        undeclared = undeclared_column_drafts(scope, spec, _JOIN_ORDER_COLUMNS)
        if undeclared is not None:
            declaring |= undeclared
            continue
        touches = [
            (draft, (image["fork_path"], image["record_id"]))
            for draft, image in act_images(
                scope,
                spec.name,
                added=True,
                removed=True,
                columns=_JOIN_ORDER_COLUMNS,
            )
        ]
        declaring |= group_drafts(
            scope.state,
            scope.state.tables[spec.name].data,
            _OWNER_KEYS,
            touches,
            dense_order_sql(_OWNER_KEYS, "join_index", "joined_sim_time"),
        )
    return frozenset(declaring)


def _record_order_drafts(scope: "ResolutionScope", table: str) -> frozenset[int]:
    """The drafts declaring C23 on one records table, in one statement: those
    touching a `record_id` more than one row carries, or a fork_path's index
    sequence that is broken."""
    identities, sequences = (
        act_images(scope, table, added=True, removed=True, columns=columns)
        for columns in (IDENTITY_COLUMNS, _INDEX_COLUMNS)
    )
    failing = set(
        failing_groups(
            scope.state,
            scope.state.tables[table].data,
            ("fork_path",),
            [
                (draft, (image["fork_path"],))
                for draft, image in (*identities, *sequences)
            ],
            f'SELECT "fork_path", "record_id" FROM {GROUP_ROWS}'
            ' GROUP BY "fork_path", "record_id" HAVING count(*) > 1'
            ' UNION ALL SELECT "fork_path", NULL FROM ('
            f"{dense_order_sql(('fork_path',), 'record_index', 'created_sim_time')})",
            (),
            "SELECT * FROM {data}",
        )
    )
    return frozenset(
        [
            draft
            for draft, image in identities
            if (image["fork_path"], image["record_id"]) in failing
        ]
        + [draft for draft, image in sequences if (image["fork_path"], None) in failing]
    )


def c23_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C23 (`_check_c23`): those touching a records
    identity (a row added or removed, or its record_id or fork_path written)
    that more than one row carries, or an index sequence (a row added or
    removed, or its index, creation time or fork_path written) that does not
    run 0..n-1 in creation order, after the operation.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    declaring: set[int] = set()
    for spec in written_specs(scope):
        if spec.category == "records" and carries(
            scope.state.tables[spec.name], IDENTITY_COLUMNS | _INDEX_COLUMNS
        ):
            declaring |= _record_order_drafts(scope, spec.name)
    return frozenset(declaring)


def c25_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C25 (`_check_c25`): those touching a key group of
    a kind in `presentation_keys` (a row added, or its `presentation_id` or
    fork_path written) in which, after the operation, a `presentation_id` is
    NULL or repeats within its entry's `unique_within`. A text-carried key
    (a UUID) is read back as the text its row image holds.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    records = records_by_kind(written_specs(scope))
    declaring: set[int] = set()
    for kind, unique_within in presentation_key_entries(scope.sidecar.raw).items():
        spec = records.get(kind)
        if spec is None or not carries(
            scope.state.tables[spec.name], _PRESENTATION_COLUMNS
        ):
            continue
        data = scope.state.tables[spec.name].data
        within = presentation_key_scope(unique_within)
        keys = within or (_PRESENTATION_ID,)
        touches = [
            (draft, tuple(image[key] for key in keys))
            for draft, image in act_images(
                scope,
                spec.name,
                added=True,
                removed=False,
                columns=_PRESENTATION_COLUMNS - {"record_id"},
            )
        ]
        listed = ", ".join(
            f"CAST({quote_identifier(key)} AS VARCHAR)"
            if is_text_carried(data.schema.field(key))
            else quote_identifier(key)
            for key in keys
        )
        breaks = presentation_breaks_sql(GROUP_ROWS, within)
        declaring |= group_drafts(
            scope.state,
            data,
            keys,
            touches,
            f"SELECT DISTINCT {listed} FROM ({breaks})",
        )
    return frozenset(declaring)


class C19Oracle:
    """C19: origin and links, per type row and origin group."""

    code: "CheckCode" = "C19"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c19_declaring_drafts`."""
        return c19_declaring_drafts(scope)


class C20Oracle:
    """C20: join order, per owner of a membership table."""

    code: "CheckCode" = "C20"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c20_declaring_drafts`."""
        return c20_declaring_drafts(scope)


class C23Oracle:
    """C23: record order, per records identity and index sequence."""

    code: "CheckCode" = "C23"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c23_declaring_drafts`."""
        return c23_declaring_drafts(scope)


class C25Oracle:
    """C25: presentation keys, per key group."""

    code: "CheckCode" = "C25"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c25_declaring_drafts`."""
        return c25_declaring_drafts(scope)

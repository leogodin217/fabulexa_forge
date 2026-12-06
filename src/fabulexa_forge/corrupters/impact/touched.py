"""The subjects an operation's acts touch, one builder per key shape.

`series_reach` is the one series-key builder of the corrupter: every history
series an act touches, with how the act reaches it; `act_series` is its
`(draft, series)` projection. `act_cells` keys the cells an act touches by
row identity (the row-local checks' read sets, a copy counting only the cells
it transformed), and `act_identities` keys the records identities an act
touches. `act_images` lists the row images an act touches on one table
(the group subjects key them), `column_act_drafts` the drafts whose column
act reaches a table entry's column list, and `edge_table` / `naming_rows`
the rows whose reference names a touched identity. See
`docs/architecture/pending/corrupters-over-declared-types.md` § The impact
model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

import numpy as np
import pyarrow as pa

from fabulexa_forge.corrupters.impact.drafts import (
    CellAct,
    ColumnAct,
    RowAddedAct,
    RowRemovedAct,
)
from fabulexa_forge.corrupters.manifest import ROW_REF_KEYS
from fabulexa_forge.corrupters.mirrors import record_series
from fabulexa_forge.corrupters.operations._impact import row_category_for_table
from fabulexa_forge.reader.records_columns import PROP_PREFIX, REF_KIND_PREFIX

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator, Mapping, Sequence

    import numpy.typing as npt

    from fabulexa_forge.corrupters.impact.drafts import DefectAct, ResolutionScope
    from fabulexa_forge.corrupters.state import WorkingTable
    from fabulexa_forge.reader.sidecar import TableSpec

_Act = TypeVar("_Act", CellAct, RowAddedAct, RowRemovedAct, ColumnAct)

HISTORY_TABLE = "history"
"""The contract's one fixed-category table."""

REACH_CELL = "cell"
"""The act wrote one of the series' own records cells, or added or removed a
row of its record."""

REACH_ROW = "row"
"""The act wrote another cell of a records row of the series' record."""

REACH_COLUMN = "column"
"""The act renamed, retyped or dropped the series' records column."""

REACH_HISTORY = "history"
"""The act touched a `history` row of the series; `phase`, `sim_time` and
`value` carry that row's image."""

PHASE_START = "start"
"""A history row image as of operation start."""

PHASE_END = "end"
"""A history row image as of after the operation."""

SERIES_KEYS: tuple[str, ...] = ("kind", "record_id", "property")
"""A series' key columns, in the mirrors' order."""

SERIES_REACH_SCHEMA = pa.schema(
    [
        ("draft", pa.int64()),
        ("kind", pa.string()),
        ("record_id", pa.string()),
        ("property", pa.string()),
        ("reach", pa.string()),
        ("phase", pa.string()),
        ("sim_time", pa.int64()),
        ("value", pa.string()),
    ]
)
"""`series_reach`'s columns: the draft, the series, how the act reaches it,
and (for a `history` act) the touched row's image."""

IDENTITY_SCHEMA = pa.schema(
    [
        ("draft", pa.int64()),
        ("kind", pa.string()),
        ("fork_path", pa.string()),
        ("record_id", pa.string()),
    ]
)
"""`act_identities`' columns: the draft and the records identity it touches."""


def column_is(table: pa.Table, column: str, value: object) -> "npt.NDArray[np.bool_]":
    """Whether each row of `table` holds `value` in `column` (a NULL never
    does), as a numpy mask.

    Args:
        table: An Arrow table.
        column: One of its columns.
        value: The value to compare with.

    Returns:
        One boolean per row.
    """
    values = table.column(column).to_numpy(zero_copy_only=False)
    return np.asarray(values == value, dtype=np.bool_)


def draft_acts(
    scope: "ResolutionScope", act_type: type[_Act]
) -> "Iterator[tuple[int, _Act]]":
    """Every act of `act_type` in scope.drafts, with its draft's index.

    Args:
        scope: The operation's resolution scope.
        act_type: The act class to select.

    Yields:
        `(draft index, act)`, in draft then act order.
    """
    for index, draft in enumerate(scope.drafts):
        for act in draft.acts:
            if isinstance(act, act_type):
                yield index, act


def tracked_series_cells(spec: "TableSpec") -> dict[str, tuple[str, ...]]:
    """Each `history_tracked` property of a records table, with the cells C6
    reads for it: `prop__<p>`, plus `ref_kind__<p>` for an any-kind reference.

    Args:
        spec: A records-category table's current spec.

    Returns:
        Property name -> the series' cells, in column order.
    """
    cells: dict[str, tuple[str, ...]] = {}
    for col in spec.columns:
        if not col.name.startswith(PROP_PREFIX) or col.history_tracked is not True:
            continue
        property_name = col.name[len(PROP_PREFIX) :]
        if col.references_kind_column is not None:
            cells[property_name] = (col.name, REF_KIND_PREFIX + property_name)
        else:
            cells[property_name] = (col.name,)
    return cells


def identity_keys(working: "WorkingTable") -> tuple[str, ...]:
    """A table's RowRef identity columns."""
    return ROW_REF_KEYS[row_category_for_table(working.spec)]


def constant_column(value: str, rows: int) -> pa.Array:
    """`value` repeated once per row, as a string array: the kind of an edge
    whose kind is fixed (a fixed reference, an owner)."""
    return pa.repeat(pa.scalar(value, pa.string()), rows)


def written_specs(scope: "ResolutionScope") -> tuple["TableSpec", ...]:
    """The table entries the writer will write, in its order: each
    working-set table's post-operation spec (`write_base_emit` rebuilds each
    entry from its spec and copies every registry verbatim).

    Args:
        scope: The operation's resolution scope.

    Returns:
        The post-operation specs, in working-set order.
    """
    return tuple(working.spec for working in scope.state.tables.values())


def _records_kind(spec: "TableSpec") -> str | None:
    """The record kind of a records-category table; None for any other."""
    return spec.record_kind if spec.category == "records" else None


def _history_image(
    draft: int, row: "Mapping[str, object]", phase: str
) -> dict[str, object]:
    """One `series_reach` row for a `history` row image."""
    return {
        "draft": draft,
        "kind": row["kind"],
        "record_id": row["record_id"],
        "property": row["property"],
        "reach": REACH_HISTORY,
        "phase": phase,
        "sim_time": row["sim_time"],
        "value": row["value"],
    }


def _history_images(draft: int, act: "DefectAct") -> "Iterator[dict[str, object]]":
    """The `history` row images one row or cell act on `history` touches: a
    removed row's start image, an added row's end image, a written row's
    start and end images."""
    if isinstance(act, RowRemovedAct):
        yield _history_image(draft, act.row, PHASE_START)
    elif isinstance(act, RowAddedAct):
        yield _history_image(draft, act.row, PHASE_END)
    elif isinstance(act, CellAct):
        yield _history_image(draft, {**act.row, act.column: act.before}, PHASE_START)
        yield _history_image(draft, act.row, PHASE_END)


def _records_reach(
    draft: int, act: "DefectAct", kind: str, tracked: "Mapping[str, Collection[str]]"
) -> "Iterator[dict[str, object]]":
    """The tracked series one row or cell act on a records row of `kind`
    touches: every tracked series of the row, reached as a cell when the act
    added or removed the row or wrote the series' own cell, else as a row."""
    assert isinstance(act, CellAct | RowAddedAct | RowRemovedAct)
    for property_name, cells in tracked.items():
        reach = (
            REACH_ROW
            if isinstance(act, CellAct) and act.column not in cells
            else REACH_CELL
        )
        yield {
            "draft": draft,
            "kind": kind,
            "record_id": act.row["record_id"],
            "property": property_name,
            "reach": reach,
            "phase": None,
            "sim_time": None,
            "value": None,
        }


def _column_is_tracked(scope: "ResolutionScope", act: ColumnAct) -> bool:
    """Whether a column act changed a `history_tracked` column: a renamed or
    retyped column's current entry, a dropped column's source-sidecar entry
    (the working set no longer carries it)."""
    if act.column_after is not None:
        spec = scope.state.tables[act.table].spec
        name = act.column_after
    else:
        spec = next(s for s in scope.sidecar.tables() if s.name == act.table)
        name = act.column_before
    return any(c.name == name and c.history_tracked is True for c in spec.columns)


def _history_series_of_pair(
    history: pa.Table, kind: str, property_name: str
) -> pa.Table:
    """The series keys of every `history` row of `(kind, property)`, in Arrow."""
    mask = column_is(history, "kind", kind) & column_is(
        history, "property", property_name
    )
    return (
        history.filter(mask)
        .select(list(SERIES_KEYS))
        .cast(pa.schema([(name, pa.string()) for name in SERIES_KEYS]))
    )


def _column_reach(scope: "ResolutionScope", draft: int, act: ColumnAct) -> pa.Table:
    """Every series of the `(kind, property)` pairs a column act on a tracked
    `prop__` column names (its property before and after), built in Arrow:
    each record of the table at operation start or after, and each `history`
    series of the pair at operation start or after."""
    kind = _records_kind(scope.state.tables[act.table].spec)
    if kind is None or not _column_is_tracked(scope, act):
        return SERIES_REACH_SCHEMA.empty_table()
    properties = sorted(
        {
            name[len(PROP_PREFIX) :]
            for name in (act.column_before, act.column_after)
            if name is not None and name.startswith(PROP_PREFIX)
        }
    )
    records = (scope.start_data(act.table), scope.state.tables[act.table].data)
    histories = (
        (scope.start_data(HISTORY_TABLE), scope.state.tables[HISTORY_TABLE].data)
        if HISTORY_TABLE in scope.state.tables
        else ()
    )
    series = pa.concat_tables(
        [
            record_series(kind, property_name, data.column("record_id"))
            for data in records
            for property_name in properties
        ]
        + [
            _history_series_of_pair(history, kind, property_name)
            for history in histories
            for property_name in properties
        ]
    )
    rows = series.num_rows
    return pa.table(
        {
            "draft": pa.repeat(pa.scalar(draft, pa.int64()), rows),
            **{name: series.column(name) for name in SERIES_KEYS},
            "reach": pa.repeat(pa.scalar(REACH_COLUMN), rows),
            "phase": pa.nulls(rows, pa.string()),
            "sim_time": pa.nulls(rows, pa.int64()),
            "value": pa.nulls(rows, pa.string()),
        },
        schema=SERIES_REACH_SCHEMA,
    )


def series_reach(scope: "ResolutionScope") -> pa.Table:
    """Every history series an act of scope.drafts touches, with how it
    reaches the series.

    A CellAct, RowAddedAct or RowRemovedAct on a records table of kind K
    touches series (K, record_id, <property>) for each prop__<property> column
    of the act's row that the table's spec marks history_tracked: as a `cell`
    when it adds or removes the row or writes that series' cell (`prop__<p>`,
    or `ref_kind__<p>` of an any-kind reference), else as a `row`. An act on
    `history` touches the row's own series, carrying each row image it
    touched (`start` for a removed or written row, `end` for an added or
    written one). A ColumnAct on a tracked prop__ column touches every series
    of that (kind, property), before and after a rename, as a `column`.

    Args:
        scope: The operation's resolution scope.

    Returns:
        `SERIES_REACH_SCHEMA` rows, one per (draft, series, reach, image);
        a column act's population-sized rows are built in Arrow.
    """
    rows: list[dict[str, object]] = []
    column_parts: list[pa.Table] = []
    for draft, draft_value in enumerate(scope.drafts):
        for act in draft_value.acts:
            if isinstance(act, ColumnAct):
                column_parts.append(_column_reach(scope, draft, act))
            elif act.table == HISTORY_TABLE:
                rows.extend(_history_images(draft, act))
            else:
                spec = scope.state.tables[act.table].spec
                kind = _records_kind(spec)
                if kind is not None:
                    rows.extend(
                        _records_reach(draft, act, kind, tracked_series_cells(spec))
                    )
    act_rows = pa.Table.from_pylist(rows, schema=SERIES_REACH_SCHEMA)
    return pa.concat_tables([act_rows, *column_parts])


def act_series(scope: "ResolutionScope") -> pa.Table:
    """Every history series an act of scope.drafts touches, with the index of
    each draft that touches it: the one series-key builder of the corrupter.

    A CellAct, RowAddedAct or RowRemovedAct on a records table of kind K
    touches series (K, <property>, record_id) for each prop__<property> column
    of the act's row that the table's spec marks history_tracked; on history
    it touches the row's own (kind, record_id, property). A ColumnAct on a
    tracked prop__ column touches every series of that (kind, property).
    Which of these the C6, C11 and C13 checks then read is each oracle's
    predicate, mirrored from validate; this function applies no other gate.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Columns (draft, kind, record_id, property), one row per (draft,
        series), sorted; built in Arrow, never a Python object per population
        row.
    """
    keys = ["draft", *SERIES_KEYS]
    distinct = series_reach(scope).select(keys).group_by(keys).aggregate([])
    return distinct.select(keys).sort_by([(name, "ascending") for name in keys])


def act_cells(scope: "ResolutionScope", table: str) -> pa.Table:
    """Every cell of `table` an act writes, keyed by the row's identity.

    A CellAct touches its column; a RowAddedAct only the columns it
    transformed (a copy inherits its source's row-local verdicts, so an exact
    copy touches none). A removed row is gone from the post-operation state
    and touches no row-local subject.

    Args:
        scope: The operation's resolution scope.
        table: A working-set table name.

    Returns:
        Columns draft, the table's RowRef identity columns, column; one row
        per (draft, row, column).
    """
    keys = identity_keys(scope.state.tables[table])
    rows: list[dict[str, object]] = []
    for draft, draft_value in enumerate(scope.drafts):
        for act in draft_value.acts:
            if act.table != table:
                continue
            if isinstance(act, CellAct):
                columns: tuple[str, ...] = (act.column,)
            elif isinstance(act, RowAddedAct):
                columns = act.transformed
            else:
                continue
            identity = {key: act.row[key] for key in keys}
            rows.extend(
                {"draft": draft, **identity, "column": column} for column in columns
            )
    if not rows:
        return pa.table({name: pa.nulls(0) for name in ("draft", *keys, "column")})
    return pa.Table.from_pylist(rows)


def _act_images(
    act: "DefectAct", *, added: bool, removed: bool, columns: "Collection[str]"
) -> "tuple[Mapping[str, object], ...]":
    """The row images one act touches: an added row when `added`, a removed
    row when `removed`, a written row before and after when the CellAct's
    column is in `columns`; none for a column act."""
    if isinstance(act, CellAct) and act.column in columns:
        return ({**act.row, act.column: act.before}, act.row)
    if (isinstance(act, RowAddedAct) and added) or (
        isinstance(act, RowRemovedAct) and removed
    ):
        return (act.row,)
    return ()


def act_images(
    scope: "ResolutionScope",
    table: str,
    *,
    added: bool,
    removed: bool,
    columns: "Collection[str]",
) -> "list[tuple[int, Mapping[str, object]]]":
    """Every row image of `table` an act touches, with its draft's index: a
    RowAddedAct's row when `added`, a RowRemovedAct's when `removed`, a
    CellAct's row before and after the write when its column is in
    `columns`. The group subjects (an origin group, an owner's join order, a
    series' or a table's sequence) key these images.

    Args:
        scope: The operation's resolution scope.
        table: A working-set table name.
        added: Whether an added row touches.
        removed: Whether a removed row touches.
        columns: The columns whose write touches the row.

    Returns:
        `(draft, row image)` pairs, in draft then act order.
    """
    return [
        (draft, image)
        for draft, draft_value in enumerate(scope.drafts)
        for act in draft_value.acts
        if act.table == table
        for image in _act_images(act, added=added, removed=removed, columns=columns)
    ]


def act_identities(
    scope: "ResolutionScope",
    *,
    added: bool,
    removed: bool,
    columns: "Collection[str]",
) -> pa.Table:
    """Every records identity `(kind, fork_path, record_id)` an act touches.

    A RowAddedAct touches its row's identity when `added`, a RowRemovedAct
    when `removed`; a CellAct touches its row's identity when its column is
    in `columns`, at the identity both before and after the write.

    Args:
        scope: The operation's resolution scope.
        added: Whether an added row touches its identity.
        removed: Whether a removed row touches its identity.
        columns: The records columns whose write touches the row's identity.

    Returns:
        `IDENTITY_SCHEMA` rows, one per (draft, identity) touch.
    """
    rows: list[dict[str, object]] = []
    for draft, draft_value in enumerate(scope.drafts):
        for act in draft_value.acts:
            if isinstance(act, ColumnAct):
                continue
            kind = _records_kind(scope.state.tables[act.table].spec)
            if kind is None:
                continue
            rows.extend(
                {
                    "draft": draft,
                    "kind": kind,
                    "fork_path": image["fork_path"],
                    "record_id": image["record_id"],
                }
                for image in _act_images(
                    act, added=added, removed=removed, columns=columns
                )
            )
    return pa.Table.from_pylist(rows, schema=IDENTITY_SCHEMA)


def column_act_drafts(
    scope: "ResolutionScope", table: str, columns: "Collection[str] | None"
) -> frozenset[int]:
    """The drafts with a column act on `table` that changes one of `columns`
    (its name before or after), or any column when `columns` is None: the
    participants in a subject whose read set is a table entry's column list.

    Args:
        scope: The operation's resolution scope.
        table: A working-set table name.
        columns: The column names the subject reads, or None for every one.

    Returns:
        Indices into scope.drafts.
    """
    return frozenset(
        draft
        for draft, act in draft_acts(scope, ColumnAct)
        if act.table == table
        and (
            columns is None
            or act.column_before in columns
            or act.column_after in columns
        )
    )


def edge_table(
    rows: pa.Table,
    keys: "Sequence[str]",
    kind: "pa.Array | pa.ChunkedArray",
    record_id: "pa.Array | pa.ChunkedArray",
) -> pa.Table:
    """One edge per row of `rows`: the row's identity (`keys`, as `row_<key>`)
    and the records identity `(kind, the row's fork_path, record_id)` it
    names, for `naming_rows`.

    Args:
        rows: Rows carrying `keys` and `fork_path`.
        keys: The rows' RowRef identity columns.
        kind: The named kind, one value per row.
        record_id: The named record id, one value per row.

    Returns:
        Columns `row_<key>`..., kind, fork_path, record_id (named ones as
        strings).
    """
    return pa.table(
        {
            **{f"row_{key}": rows.column(key) for key in keys},
            "kind": kind.cast(pa.string()),
            "fork_path": rows.column("fork_path").cast(pa.string()),
            "record_id": record_id.cast(pa.string()),
        }
    )


def naming_rows(
    edges: "Sequence[pa.Table]", keys: "Sequence[str]", identities: pa.Table
) -> dict[tuple[object, ...], set[int]]:
    """The rows whose edge names a records identity of `identities`, with
    the drafts touching it; joined in Arrow, one Python entry per naming row.

    Args:
        edges: `edge_table` results over one table's rows.
        keys: That table's RowRef identity columns.
        identities: `act_identities` rows.

    Returns:
        Each naming row's RowRef identity -> the drafts whose identity it
        names; empty when there are no edges or identities.
    """
    if not edges or identities.num_rows == 0:
        return {}
    joined = pa.concat_tables(edges).join(
        identities, keys=["kind", "fork_path", "record_id"], join_type="inner"
    )
    naming: dict[tuple[object, ...], set[int]] = {}
    rows = zip(
        zip(*(joined.column(f"row_{key}").to_pylist() for key in keys)),
        joined.column("draft").to_pylist(),
    )
    for identity, draft in rows:
        naming.setdefault(identity, set()).add(draft)
    return naming


def holder_naming(
    scope: "ResolutionScope",
    working: "WorkingTable",
    kinds: "pa.Array | pa.ChunkedArray",
    ids: "pa.Array | pa.ChunkedArray",
    columns: "Collection[str]",
) -> dict[tuple[object, ...], set[int]]:
    """The rows of `working` whose record (`kinds`, `ids`, on the row's
    fork_path: an owner, a subject, a target) an act touches: added,
    removed, or a write to one of `columns` (its identity columns included).

    Args:
        scope: The operation's resolution scope.
        working: A working-set table.
        kinds: The kind each row names.
        ids: The record id each row names.
        columns: The records cells whose write touches the named record.

    Returns:
        Each naming row's RowRef identity -> the drafts touching its record.
    """
    keys = identity_keys(working)
    return naming_rows(
        [edge_table(working.data, keys, kinds, ids)],
        keys,
        act_identities(scope, added=True, removed=True, columns=columns),
    )

"""Dimensional key election and FK closure: an FK edge's surface and population.

`resolve_fk_surface` / `dim_identity_relation_at_end_sql` are the doc's
Dimensional-rendering rule (§ Rendering per mode) as pure functions: an `fk` edge
targets a declared dim *table*, and the identity relation it joins is its source kind's.
A population is a kind, so the edge's surface is the kind's one elected surface unless
the edge overrides it. One resolution, three consumers: FK rendering (`columns.py` /
`fk.py`), the dimensional edge gates (`validation.py`), and the guard (`engine.py`).
`fk_destination_population_sql` is the set an FK into a dim closes over: the
distinct `record_id`s of the destination's own grain relation, narrowed by its
`state` selector at the compile's horizon (`state_selected_sql`, which the
records grain's own compile narrows through too).

On a bundle `corrupt` marked, a predicate key the bundle table lacks — a
`where` key, or a `state` entry's `prop__state__<L>` column — makes the
predicate match no row (`absent_columns`, `matching_no_row_sql`): validation,
the population and the fk `where` share the reading.

Layer-direction invariant: imports `config.models` (`KeySurface`,
`TableDecl`), the reader (`reader.relations`, `reader.records_columns`),
`derivations.record_index` / `derivations.presentation_key` /
`derivations.state_selection`, and `exporters.election`. Importable by
`fk.py`, `validation.py`, and `engine.py` with no cycle.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from fabulexa_forge.config.models import (
        KeySurface,
        PredicateValue,
        StateSelection,
        TableDecl,
    )
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

from fabulexa_forge.derivations.presentation_key import (
    build_presentation_key_at_end_sql,
)
from fabulexa_forge.derivations.record_index import build_record_index_at_end_sql
from fabulexa_forge.derivations.state_selection import build_state_selected_at_sql
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.journey import (
    journey_lifecycles,
    journey_relation_sql,
)
from fabulexa_forge.exporters.selection_spine import (
    build_selection_spine_sql,
    matching_no_row_sql,
    resolve_where_entry,
    split_membership_where,
)
from fabulexa_forge.reader.records_columns import lifecycle_state_column
from fabulexa_forge.reader.relations import (
    build_history_relation_sql,
    build_membership_relation_sql,
    build_records_relation_sql,
)


def absent_columns(
    names: "Iterable[str]", columns: "Iterable[ColumnSpec]"
) -> list[str]:
    """The names, in order, that no column of a bundle table carries.

    Reads the sidecar's column list only, never the marker: a site calls it
    first and reads `Sidecar.forge_corruption` only when the result is
    non-empty.

    Args:
        names: Column names as a config site gives them.
        columns: The bundle table's sidecar columns.

    Returns:
        Each name absent from `columns`, in `names` order.
    """
    present = {column.name for column in columns}
    return [name for name in names if name not in present]


def absent_predicate_key_message(site: str, column: str, table: str) -> str:
    """The error an unmarked bundle raises for a grain predicate key (a
    records or membership `where` key, a records `state` entry's column) its
    table lacks.

    Args:
        site: The table site label (`output table '<t>' (<field>)`).
        column: The key as the config spells it.
        table: The bundle table the predicate reads.

    Returns:
        The message.
    """
    return f"{site}: column '{column}' not found on '{table}'"


def _population_predicate(
    sidecar: "Sidecar",
    destination: "TableDecl",
    predicate: "Mapping[str, PredicateValue]",
    table: "TableSpec",
    field: str,
) -> "tuple[dict[str, PredicateValue], bool]":
    """A destination predicate as the population renders it.

    A key the bundle table lacks is refused on an unmarked bundle (the
    destination dim's own resolution refuses it too, but an fk may compile
    without its destination); on a marked bundle it is dropped and the
    predicate matches no row. The marker is read only when a key is absent.

    Args:
        sidecar: The open emit's sidecar.
        destination: The fk's destination dim declaration.
        predicate: Column -> value: the destination's `where`, or its `state`
            keyed by each entry's column.
        table: The bundle table the predicate reads.
        field: The config field the predicate is (`where` / `state`).

    Returns:
        (the predicate to render, whether it matches no row).

    Raises:
        ExportError: A key is absent and the bundle is unmarked.
    """
    absent = absent_columns(predicate, table.columns)
    if not absent:
        return dict(predicate), False
    if not sidecar.forge_corruption:
        raise ExportError(
            absent_predicate_key_message(
                f"output table '{destination.name}' ({field})", absent[0], table.name
            )
        )
    return {k: v for k, v in predicate.items() if k not in absent}, True


def _population_state(
    sidecar: "Sidecar",
    destination: "TableDecl",
    state: "StateSelection",
    table: "TableSpec",
) -> "tuple[dict[str, PredicateValue], bool]":
    """A destination's `state` as the population renders it: each entry read
    through its `prop__state__<L>` column by `_population_predicate`, so an
    absent column follows the one absent-key rule (doc § 11).

    Args:
        sidecar: The open emit's sidecar.
        destination: The fk's destination dim declaration (records grain).
        state: The destination's `state`.
        table: The destination kind's records table.

    Returns:
        (the entries over present columns, lifecycle-keyed; whether the
        selector matches no row).

    Raises:
        ExportError: A state column is absent and the bundle is unmarked.
    """
    lifecycles = {lifecycle_state_column(lifecycle): lifecycle for lifecycle in state}
    kept, matches_no_row = _population_predicate(
        sidecar,
        destination,
        {column: state[lifecycle] for column, lifecycle in lifecycles.items()},
        table,
        "state",
    )
    return {lifecycles[column]: value for column, value in kept.items()}, matches_no_row


def state_selected_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    state: "Mapping[str, PredicateValue]",
    relation_sql: str,
) -> str:
    """A records-keyed relation narrowed to the records `state` selects at
    the compile's horizon: its `record_id` semi-joined against
    `build_state_selected_at_sql` over the records cells (doc § 5). The
    cells are the tape's end at a one-shot export and the as-of values under
    a truncated-tape compile's shadow, so one compile serves every horizon.
    Selects records, never rows or versions: every row of a selected record
    is kept. Never multiplies a row. The records grain's compile (type 1 and
    type 2) and its fk destination population both narrow through it.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch fork_path.
        kind: The records kind.
        state: Lifecycle -> checked `state` value, every column present.
        relation_sql: A SELECT carrying `record_id`.

    Returns:
        The narrowed SELECT, the relation's columns.
    """
    selected_sql = build_state_selected_at_sql(
        sidecar, fork_path, kind, state, horizon=None
    )
    return (
        f'SELECT * FROM ({relation_sql}) AS "_state_selected"'
        f' WHERE "_state_selected"."record_id" IN ({selected_sql})'
    )


def resolve_fk_surface(
    election: "Election",
    target_kind: str,
    target_key: "KeySurface | None",
) -> "KeySurface":
    """Resolve one FK edge's single rendered surface.

    The doc's inheritance rule as one pure function so `resolve_table`
    (gating) and the render path (`build_fk_expr` callers) consume the
    identical answer: an explicit `target_key` wins per edge; absent, the
    edge inherits the destination dim's source kind's elected surface.
    Resolution-time only — the author's config value is never rewritten.
    Gating of the resolved surface (the presentation claim) is NOT here:
    callers pass the result to `check_surface_declared`.

    Args:
        election: The resolved election.
        target_kind: The destination dim's `source.kind`.
        target_key: The edge's explicit override, verbatim from FkClause;
            None to inherit.

    Returns:
        The edge's one resolved surface ('record_id' when the kind carries
        no election and no override is given).

    Raises:
        KeyError: `target_kind` has no records table in the emit
            (propagated from `Election.surface_for`).
    """
    if target_key is not None:
        return target_key
    return election.surface_for(target_kind)


def dim_identity_relation_at_end_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    surface: "Literal['record_index', 'presentation_id']",
) -> str:
    """The dimensional mode's identity-relation entry point for one surface.

    Dimensional is horizonless — the shipped FK resolution is slice-state —
    so every identity relation it composes, the FK render's join
    (`fk.py`) and the guard's checked relation (`engine.py`) alike, uses the
    end-of-tape entry point, never a horizon. One dispatch, reused by both,
    so the two agree by construction.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        kind: The records kind whose identity relation to build.
        surface: The non-`record_id` surface to build the relation for.

    Returns:
        A complete SELECT producing (record_id, `surface`).

    Raises:
        TableNotFoundError: `records__<kind>` is absent from the sidecar.
        ExportError: `surface` is presentation_id and the kind's table
            declares no presentation_id column.
    """
    if surface == "record_index":
        return build_record_index_at_end_sql(sidecar, fork_path, kind)
    return build_presentation_key_at_end_sql(sidecar, fork_path, kind)


def owner_selected_sql(
    table_decl: "TableDecl",
    sidecar: "Sidecar",
    fork_path: str,
    owner_where: "Mapping[str, PredicateValue]",
    membership_sql: str,
) -> str:
    """A membership grain's rows narrowed to the owners its owner `where`
    entries select: the rows' `record_id` semi-joined against the selection
    spine over the owner kind (the parent lookup, doc § 2). Never multiplies
    a row. The membership grain's compile and its fk destination
    population (`fk_destination_population_sql`) both narrow through it.

    Args:
        table_decl: The output table declaration (membership grain).
        sidecar: The open emit's sidecar.
        fork_path: The sole branch fork_path.
        owner_where: The owner-side entries, each a column of the owner
            kind's records table.
        membership_sql: The membership relation SELECT.

    Returns:
        The narrowed SELECT, the relation's columns.
    """
    kind = table_decl.source.kind
    records_table = sidecar.table(f"records__{kind}")
    where_path = f"dimensional.tables[{table_decl.name}].source.where"
    entries = tuple(
        resolve_where_entry(
            sidecar, records_table, key, value, "owner", f"{where_path}.{key}"
        )
        for key, value in owner_where.items()
    )
    spine_sql = build_selection_spine_sql(sidecar, fork_path, kind, entries)
    return (
        f'SELECT * FROM ({membership_sql}) AS "_owner_selected"'
        f' WHERE "_owner_selected"."record_id" IN ({spine_sql})'
    )


def fk_destination_population_sql(
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
) -> str | None:
    """The population an FK into `destination` closes over.

    The distinct `record_id`s of the destination's grain relation, composed
    through the reader relations the destination's own compile uses
    (`build_records_relation_sql` with its `where`, narrowed by its `state`
    through `state_selected_sql`, so a target the selector does not select
    at the horizon has no FK; `build_history_relation_sql`
    with `property` and `where: {value}` on either history grain — an interval
    holds a value iff a history row of the record does;
    `build_membership_relation_sql` with `property` and its element / member
    `where` entries, its owner entries through `owner_selected_sql` as the
    grain's own compile applies them; `journey_relation_sql` on the journey
    grain — a record with an interval its `where` keeps), reading base
    tables by name so a truncated-tape compile's shadow wrap substitutes into
    it. A history or membership destination's `property`
    is parse-required (asserted, as the grain builders do). On a marked bundle,
    a `where` key or a `state` entry's column the bundle table lacks makes
    the population empty (its predicate matches no row), so every fk into the
    dim is NULL;
    the dim's own resolution reports the key. On an unmarked bundle that key
    is refused.

    Args:
        sidecar: The open emit's sidecar (the tape's view under a truncated
            compile).
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.

    Returns:
        `SELECT DISTINCT "record_id" FROM (...)` (narrowed by
        `matching_no_row_sql` when its predicate matches no row), or None for
        a records grain with neither `where` nor `state` (any `scd`), whose
        population is the whole kind.

    Raises:
        ExportError: A predicate column's type is not one the typed-literal
            renderer recognizes (propagated), or a predicate key is absent on
            an unmarked bundle.
        TableNotFoundError: A relation's table is absent (propagated).
        SidecarStructureError: A predicate key is absent and the bundle's
            forge_corruption member is malformed (propagated).
    """
    source = destination.source
    matches_no_row = False
    if source.grain == "records":
        if not source.where and not source.state:
            return None
        records_table = sidecar.table(f"records__{source.kind}")
        records_filter, where_absent = _population_predicate(
            sidecar, destination, source.where or {}, records_table, "where"
        )
        state, state_absent = _population_state(
            sidecar, destination, source.state or {}, records_table
        )
        matches_no_row = where_absent or state_absent
        relation_sql = build_records_relation_sql(
            sidecar=sidecar,
            fork_path=fork_path,
            kind=source.kind,
            records_filter=records_filter,
        )
        if state:
            relation_sql = state_selected_sql(
                sidecar, fork_path, source.kind, state, relation_sql
            )
    elif source.grain == "journey":
        relation_sql = journey_relation_sql(
            sidecar, fork_path, destination, journey_lifecycles(sidecar, destination)
        )
    else:
        property_name = source.property
        assert property_name is not None, (
            f"{source.grain} grain: parse requires 'property'"
        )
        if source.grain == "membership":
            membership_where, owner_where = split_membership_where(source.where or {})
            where_predicate, membership_absent = _population_predicate(
                sidecar,
                destination,
                membership_where,
                sidecar.membership_table(source.kind, property_name),
                "where",
            )
            owner_predicate, owner_absent = _population_predicate(
                sidecar,
                destination,
                owner_where,
                sidecar.table(f"records__{source.kind}"),
                "where",
            )
            matches_no_row = membership_absent or owner_absent
            relation_sql = build_membership_relation_sql(
                sidecar=sidecar,
                fork_path=fork_path,
                owner_kind=source.kind,
                property_name=property_name,
                where_predicate=where_predicate,
            )
            if owner_predicate:
                relation_sql = owner_selected_sql(
                    destination, sidecar, fork_path, owner_predicate, relation_sql
                )
        else:
            relation_sql = build_history_relation_sql(
                fork_path=fork_path,
                kind=source.kind,
                property_name=property_name,
                value_filter=source.history_value(),
            )
    population_sql = (
        f'SELECT DISTINCT "record_id" FROM ({relation_sql}) AS "_population"'
    )
    return matching_no_row_sql(population_sql) if matches_no_row else population_sql

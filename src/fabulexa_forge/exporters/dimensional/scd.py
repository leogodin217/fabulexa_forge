"""SCD-2 type2 wide reconstruction for the dimensional exporter.

Composes the versioned-intervals derivation (build_versioned_intervals_sql) for
version boundaries and tracked prop__<p> values, per records row, and the
records rows numbered by the fold spine (build_records_row_ordinal_sql) for
static columns. The format authors no base-table SQL — base-table reads live in
the derivation and reader layers.

Tracked/static split rules:
- Read ColumnSpec.history_tracked per column (flag-authoritative).
- A projection-introduced column (no upstream property) is never tracked.
- Emits with history_tracked absent are refused by check_scd2_needs_history.
- Version boundaries are the projected tracked properties
  (projected_tracked_props): a tracked column of the kind that no output
  column carries sets no boundary.
- A table left with no projected tracked property (only on a bundle `corrupt`
  marked, whose versioning column the corruption took) keeps one version per
  record, from its creation, open-ended (build_one_version_sql).
- A `state` selector picks which records version (state_selected_sql over the
  versions): every version of a selected record renders.
- Versions are per records row, keyed (record_id, row_ordinal): each copy of
  a duplicated record carries its own versions and its own static columns;
  under the tape's end (`reconcile_at`) a row whose cells disagree with its
  history gets a closing version (Decision 23).
- A version whose presented source values (the id portion of an any-kind
  reference, the history value otherwise) repeat the previous version's of
  the same records row is merged into it (build_scd2_merge_sql), so a
  zero-length version is a version like any other: a collision's survives,
  an exact duplicate tick's merges away. A property every reader publishes
  under `json_keys.keep` is compared by its kept text (scd2_kept_keys).
- Versions order (record_id, version_start, tie_ordinal, row_ordinal);
  tie_ordinal and row_ordinal are never output columns.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fabulexa_forge._sql import (
    cast_to_declared_type,
    kept_json_text_expr,
)
from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.config.models import scd_window_bound, scd_window_render
from fabulexa_forge.derivations.properties import (
    HistoryValue,
    read_history_value,
    sole_declared_kind,
    split_any_kind_history_value,
)
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    TIE_ORDINAL_COLUMN,
    build_records_row_ordinal_sql,
)
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
    build_versions_per_row_sql,
)
from fabulexa_forge.exporters.dimensional.columns import (
    build_date_parse_expr,
    build_decimal_expr,
    build_json_keys_expr,
    build_partial_expr,
    build_timestamp_expr,
    build_value_map_expr,
    partial_derivation,
    render_date_ref_expr,
    resolve_carried_source_column,
    resolve_source_column_type,
)
from fabulexa_forge.exporters.dimensional.populations import state_selected_sql
from fabulexa_forge.exporters.partial_elections import unpublishable_sql

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import (
        ColumnDecl,
        PartialElection,
        PredicateValue,
        TableDecl,
    )
    from fabulexa_forge.reader.sidecar import Sidecar

# Alias for the versioned-intervals derivation subquery.
_VERSIONS_ALIAS = "_versions"
# Alias for the numbered records-rows subquery (static columns).
_RECORDS_ALIAS = "_records"
# The CTE binding the numbered records rows once, however many sites read them.
_ROWS_CTE = "_scd_rows"
# Alias for the unmerged versioned-intervals subquery inside the merge.
_UNMERGED_ALIAS = "_unmerged"
# Alias for the merge's flagged-version subquery.
_FLAGGED_ALIAS = "_flagged"
# The merge's per-version flag: the version repeats the previous one.
_REPEATS_COLUMN = "_repeats"
# A records row's version order: instant, then the same-instant tie order.
_VERSION_ORDER = f'"version_start", "{TIE_ORDINAL_COLUMN}"'
# A records row's key: the record, then the copy (build_records_row_ordinal_sql).
_ROW_KEY = f'"record_id", "{ROW_ORDINAL_COLUMN}"'


def _version_bound_column(bound: Literal["valid_from", "valid_to"] | None) -> str:
    """The versioned-intervals column backing an SCD-2 bound.

    Shared by the `derived: scd_window` and bound-shape `date_ref` branches
    of `build_scd2_column_expr_flag`, which both read version boundaries
    off the same versioned-intervals subquery.
    """
    return "version_start" if bound == "valid_from" else "version_end"


def presented_tracked_value_expr(
    sidecar: "Sidecar", source_table_name: str, src: str, versioned_expr: str
) -> str:
    """The presented source value of a tracked column's versioned value.

    A tracked any-kind reference (its sidecar column carries
    `references_kind_column`) presents the id part of
    split_any_kind_history_value over the versioned `<kind>:<id>` value, the
    records column's form; every other tracked column presents the history
    value itself (codec VARCHAR). Shared by the per-version column read and
    the any-kind merge, so what a version shows and what the merge compares
    cannot drift.

    Args:
        sidecar: The emit's typed sidecar.
        source_table_name: The dim's source records table.
        src: The tracked source column name (`prop__<p>`).
        versioned_expr: A VARCHAR SQL expression holding the versioned value.

    Returns:
        A VARCHAR SQL expression.
    """
    col = sidecar.column(source_table_name, src)
    if col.references_kind_column is None:
        return versioned_expr
    _, id_expr = split_any_kind_history_value(versioned_expr, sole_declared_kind(col))
    return id_expr


def _version_history_value(
    sidecar: "Sidecar",
    source_table_name: str,
    src: str,
    sql_type: str,
    version_alias: str,
) -> HistoryValue:
    """A tracked column's versioned value read as its declared type.

    Shared by the per-version column read and the count of the versions it
    cannot read, so the two cannot drift.

    Args:
        sidecar: The emit's typed sidecar.
        source_table_name: The dim's source records table.
        src: The tracked source column name (`prop__<p>`).
        sql_type: The column's declared type.
        version_alias: Alias of the versioned-intervals derivation subquery.

    Returns:
        The typed expression and its unreadable predicate.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    return read_history_value(
        presented_tracked_value_expr(
            sidecar, source_table_name, src, f'"{version_alias}"."{src}"'
        ),
        sql_type,
    )


def _compared_tracked_value_expr(
    sidecar: "Sidecar",
    source_table_name: str,
    prop: str,
    kept_keys: "Mapping[str, tuple[str, ...]]",
) -> str:
    """What the merge compares of one tracked property's versioned value.

    Args:
        sidecar: The emit's typed sidecar.
        source_table_name: The dim's source records table.
        prop: The tracked property (without `prop__`).
        kept_keys: Bare property -> the keys its readers publish.

    Returns:
        The presented source value (presented_tracked_value_expr), or its kept
        text for a property in `kept_keys`; a VARCHAR SQL expression.
    """
    src = f"prop__{prop}"
    presented = presented_tracked_value_expr(
        sidecar, source_table_name, src, f'"{src}"'
    )
    if prop in kept_keys:
        return kept_json_text_expr(presented, kept_keys[prop])
    return presented


def build_scd2_merge_sql(
    derivation_sql: str,
    tracked_props: frozenset[str],
    sidecar: "Sidecar",
    source_table_name: str,
    kept_keys: "Mapping[str, tuple[str, ...]]",
) -> str:
    """Merge the versions whose presented tracked values repeat the previous one.

    Over the per-row versioned-intervals relation `derivation_sql`, a version
    row whose presented source value (presented_tracked_value_expr) of every
    property in `tracked_props` equals the previous version row's of the same
    `(record_id, row_ordinal)` (`IS NOT DISTINCT FROM`, ordered by
    `(version_start, tie_ordinal)`) is dropped; each remaining row's
    `version_end` is the next remaining row's `version_start` of the same
    records row (`NULL` on the last). A records row's first version is never
    dropped, and no merge crosses copies of a duplicated record. The compared
    values are source values, never a rendering; a property in `kept_keys`
    presents its kept text (kept_json_text_expr), unrounded, so a version that
    changes only left-out keys merges away. A zero-length version is a
    version like any other: a collision's (its values differ from both
    neighbours) survives; an exact duplicate tick's second version repeats the
    first and merges away.
    `tie_ordinal` and `row_ordinal` pass through.

    Args:
        derivation_sql: The per-row versioned-intervals SELECT over
            `tracked_props` (it carries `row_ordinal`).
        tracked_props: The projected tracked properties (without `prop__`).
        sidecar: The emit's typed sidecar.
        source_table_name: The dim's source records table.
        kept_keys: Bare property -> the keys its readers publish
            (scd2_kept_keys). An empty mapping compares every property raw.

    Returns:
        A SELECT of `record_id`, `version_start`, `version_end`, `tie_ordinal`,
        `row_ordinal` and one `prop__<p>` per tracked property.
    """
    window = f"PARTITION BY {_ROW_KEY} ORDER BY {_VERSION_ORDER}"
    props = sorted(tracked_props)
    prop_columns = [f'"prop__{prop}"' for prop in props]
    compared_values = [
        _compared_tracked_value_expr(sidecar, source_table_name, prop, kept_keys)
        for prop in props
    ]
    repeats = " AND ".join(
        f"{compared} IS NOT DISTINCT FROM LAG({compared}) OVER ({window})"
        for compared in compared_values
    )
    flagged_sql = (
        f'SELECT "record_id", "version_start", "{TIE_ORDINAL_COLUMN}",'
        f' "{ROW_ORDINAL_COLUMN}", {", ".join(prop_columns)},'
        f" (ROW_NUMBER() OVER ({window}) > 1 AND {repeats})"
        f' AS "{_REPEATS_COLUMN}"'
        f' FROM ({derivation_sql}) AS "{_UNMERGED_ALIAS}"'
    )
    return (
        f'SELECT "record_id", "version_start",'
        f' LEAD("version_start") OVER ({window}) AS "version_end",'
        f' "{TIE_ORDINAL_COLUMN}", "{ROW_ORDINAL_COLUMN}", {", ".join(prop_columns)}'
        f' FROM ({flagged_sql}) AS "{_FLAGGED_ALIAS}"'
        f' WHERE NOT "{_REPEATS_COLUMN}"'
    )


def build_one_version_sql(
    rows_sql: str, sidecar: "Sidecar", source_table_name: str
) -> str:
    """One version per records row, from its record's creation, open-ended.

    The versioned relation of a type-2 table with no versioning column left
    (a marked bundle took it; validation reports it): what the versioned
    intervals yield for a record whose versioning columns never change, its
    one boundary the genesis row at creation (C13). `version_start` is the
    record's `created_sim_time`; `version_end` is NULL, typed as it;
    `tie_ordinal` is 1, so the SCD-2 relation's ORDER BY binds on either
    branch; `row_ordinal` is the row's own, so the static join keys on it.

    Args:
        rows_sql: The table's numbered records rows
            (build_records_row_ordinal_sql).
        sidecar: The open emit's sidecar.
        source_table_name: The table's resolved `records__<kind>` name.

    Returns:
        A SELECT of `record_id`, `version_start`, `version_end`,
        `tie_ordinal` and `row_ordinal`.

    Raises:
        SidecarStructureError: `created_sim_time`'s declared type is not a type
            name.
    """
    created_type = sidecar.column(source_table_name, "created_sim_time").type
    open_end = cast_to_declared_type("NULL", created_type, try_cast=False)
    return (
        f'SELECT "record_id", "created_sim_time" AS "version_start",'
        f' {open_end} AS "version_end",'
        f' CAST(1 AS BIGINT) AS "{TIE_ORDINAL_COLUMN}", "{ROW_ORDINAL_COLUMN}"'
        f' FROM ({rows_sql}) AS "_genesis"'
    )


def _scd2_source_expr(
    sidecar: "Sidecar",
    source_table_name: str,
    src: str,
    tracked_props: frozenset[str],
    version_alias: str,
    records_alias: str,
) -> str:
    """A type-2 column's source value: per version for a tracked source, read as
    its declared type (`_version_history_value`), per record otherwise.

    Args:
        sidecar: The emit's typed sidecar.
        source_table_name: The dim's source records table.
        src: The source column name.
        tracked_props: The projected tracked properties, bare names.
        version_alias: Alias of the versioned-intervals derivation subquery.
        records_alias: Alias of the records-relation subquery.

    Returns:
        The typed SQL expression.

    Raises:
        ExportError: source_table_name is not found in the sidecar.
        SidecarStructureError: The column's declared type is not a type name.
    """
    if not (src.startswith("prop__") and src[len("prop__") :] in tracked_props):
        return f'"{records_alias}"."{src}"'
    source_col_type = resolve_source_column_type(
        sidecar, source_table_name, src, f"tracked column '{src}'"
    )
    return _version_history_value(
        sidecar, source_table_name, src, source_col_type, version_alias
    ).expr


def build_scd2_column_expr_flag(
    col_decl: "ColumnDecl",
    version_alias: str,
    records_alias: str,
    tracked_props: frozenset[str],
    anchor: "EffectiveAnchor | None",
    sidecar: "Sidecar",
    source_table_name: str,
    table_label: str,
) -> str:
    """Build a SQL expression for one SCD-2 column.

    Resolves the column's source column (resolve_carried_source_column) and
    its class:
    a source named `prop__<p>` with `<p>` in tracked_props is tracked and
    reads per version from version_alias; every other source (constant
    prop__, structural, projection-introduced) reads
    per record from records_alias. Structural sources are never tracked —
    they never carry the prop__ prefix.

    Compilation per mode:
    - `derived: scd_window` renders the version bounds
      (version_start / version_end) through render_anchor_temporal_expr.
    - `null` emits a typed NULL.
    - A bound-shape `date_ref` renders through render_date_ref_expr handed
      `"<version_alias>"."version_start"` (`valid_from`) / `"version_end"`
      (`valid_to`) — the same input `derived: scd_window` reads — before
      any source-column resolution, beside the `derived: scd_window` and
      `null` branches.
    - An instant- or parse-shape `date_ref` renders through
      render_date_ref_expr, handed the same tracked/untracked source_expr
      as every other mode — tracked sources read per version through the
      declared-type cast, untracked per record, the source-class-blind
      posture the other value renderings have.
    - A pure per-row value rendering (`derived: timestamp` / `date_parse` /
      `value_map` / `decimal` / `duration` / `bool_parse` / `json_keys`) compiles
      through the same per-column builder every records-grain column uses
      (build_timestamp_expr / build_date_parse_expr / build_value_map_expr /
      build_decimal_expr / build_partial_expr / build_json_keys_expr),
      handed a source
      expression per the source class: tracked ->
      `"<version_alias>"."prop__<p>"` read as the sidecar declared type
      (read_history_value; a text the type cannot hold is NULL) — the
      derivation serves tracked values as codec VARCHAR; the read is the
      same representation step the tracked `from` path performs; a tracked
      any-kind reference (one carrying `references_kind_column`) first takes
      the id part of split_any_kind_history_value over the versioned
      `<kind>:<id>` value, so a version row carries the records column's
      form — untracked
      -> "<records_alias>"."<src>". The rendered SQL for an untracked
      source is byte-identical to the records grain's modulo alias; for the
      same source value the rendered output is byte-identical across source
      classes (source-class-blind rendering). value_map's WHEN-predicate
      literal typing uses the source's sidecar declared type for both
      classes — matching the tracked cast.
    - `from` projects the tracked cast or the records-relation column.

    No election reads or renumbers version rows: version bounds come from
    version_alias regardless of any value election on the table. Only
    `json_keys.keep` shapes the versions themselves, in that derivation: a
    write that changes none but left-out keys opens no version.

    Args:
        col_decl: The output column declaration (a type2-admitted mode).
        version_alias: Alias of the versioned-intervals derivation subquery.
        records_alias: Alias of the records-relation subquery.
        tracked_props: History-tracked property names (without the prop__
            prefix), from projected_tracked_props.
        anchor: The resolved EffectiveAnchor, or None.
        sidecar: The emit's typed sidecar, for source-column declared-type
            reads (tracked-path casts, value_map literal typing).
        source_table_name: The dim's source records table, for sidecar
            column reads.
        table_label: The output table name for renderer error messages.

    Returns:
        A SQL expression fragment: `<expr> AS "<col_name>"`.

    Raises:
        ExportError: source_table_name is not found in the sidecar
            (resolve_source_column_type, on paths that read a declared
            type).
        SidecarStructureError: A declared type a path reads is not a type name.
    """
    if col_decl.derived is not None and col_decl.derived.scd_window is not None:
        bound = scd_window_bound(col_decl.derived.scd_window)
        render = scd_window_render(col_decl.derived.scd_window)
        col_name = _version_bound_column(bound)
        qualified_source = f'"{version_alias}"."{col_name}"'
        return render_anchor_temporal_expr(
            anchor, qualified_source, col_decl.name, render
        )

    if col_decl.null is not None:
        return f'CAST(NULL AS VARCHAR) AS "{col_decl.name}"'

    if col_decl.date_ref is not None and col_decl.date_ref.scd_window is not None:
        bound = col_decl.date_ref.scd_window
        col_name = _version_bound_column(bound)
        qualified_source = f'"{version_alias}"."{col_name}"'
        return render_date_ref_expr(
            col_decl.date_ref, qualified_source, col_decl.name, table_label, anchor
        )

    src = resolve_carried_source_column(col_decl)
    assert src is not None, f"column '{col_decl.name}': no source column resolved"

    source_expr = _scd2_source_expr(
        sidecar, source_table_name, src, tracked_props, version_alias, records_alias
    )

    if col_decl.date_ref is not None:
        return render_date_ref_expr(
            col_decl.date_ref, source_expr, col_decl.name, table_label, anchor
        )

    if col_decl.derived is not None and col_decl.derived.timestamp is not None:
        return build_timestamp_expr(col_decl, anchor, source_expr)

    if col_decl.derived is not None and col_decl.derived.date_parse is not None:
        return build_date_parse_expr(col_decl, source_expr, table_label)

    if col_decl.derived is not None and col_decl.derived.value_map is not None:
        source_col_type = resolve_source_column_type(
            sidecar, source_table_name, src, f"value_map column '{col_decl.name}'"
        )
        return build_value_map_expr(col_decl, source_expr, source_col_type)

    if col_decl.derived is not None and col_decl.derived.decimal is not None:
        return build_decimal_expr(col_decl, source_expr, table_label)

    if partial_derivation(col_decl) is not None:
        return build_partial_expr(col_decl, source_expr, table_label, sidecar)

    if col_decl.derived is not None and col_decl.derived.json_keys is not None:
        return build_json_keys_expr(col_decl, source_expr, table_label)

    # `from`: the tracked cast or the records-relation column.
    return f'{source_expr} AS "{col_decl.name}"'


def projected_tracked_props(
    table_decl: "TableDecl",
    sidecar: "Sidecar",
    source_table_name: str,
) -> frozenset[str]:
    """The history-tracked properties a type2 table projects: its version boundaries.

    `<p>` is in the set when some column of `table_decl` carries `prop__<p>` as its
    single source (`resolve_carried_source_column`: `from`, a `derived` value
    rendering, an instant- or parse-shape `date_ref`) and the sidecar marks
    `prop__<p>` of `source_table_name` `history_tracked: true`. A `where` key, a
    bound-shape `date_ref`, `derived: scd_window` and `null` project nothing. A
    tracked column of the kind that no column carries is not in the set, so it sets
    no version boundary. Reads the sidecar only; never reads data.

    Args:
        table_decl: The `scd: type2` records-grain table.
        sidecar: The open emit's sidecar.
        source_table_name: The table's resolved `records__<kind>` name.

    Returns:
        Property names without the `prop__` prefix; empty when the table projects no
        tracked column (refused earlier by `check_scd2_needs_history`, except on a
        marked bundle that took the table's versioning column).

    Raises:
        TableNotFoundError: `source_table_name` is not in the sidecar.
    """
    tracked_columns = {
        col_spec.name
        for col_spec in sidecar.columns(source_table_name)
        if col_spec.history_tracked is True and col_spec.name.startswith("prop__")
    }
    carried = {
        resolve_carried_source_column(col_decl) for col_decl in table_decl.columns
    }
    return frozenset(src[len("prop__") :] for src in carried if src in tracked_columns)


def scd2_kept_keys(table_decl: "TableDecl") -> dict[str, tuple[str, ...]]:
    """The properties a type-2 table reads only under `keep`.

    Args:
        table_decl: The resolved `scd: type2` table.

    Returns:
        Bare property -> the union of its readers' keys, first reader first.
        A property some column reads without `keep` (a `from`, a `round`
        alone, any other rendering) has no entry: it compares raw.
    """
    keeps_by_source: dict[str, list[list[str] | None]] = {}
    for col_decl in table_decl.columns:
        src = resolve_carried_source_column(col_decl)
        if src is None or not src.startswith("prop__"):
            continue
        json_keys = col_decl.derived.json_keys if col_decl.derived is not None else None
        keeps_by_source.setdefault(src, []).append(
            json_keys.keep if json_keys is not None else None
        )
    kept_keys: dict[str, tuple[str, ...]] = {}
    for src, keeps in keeps_by_source.items():
        declared = [keep for keep in keeps if keep is not None]
        if len(declared) == len(keeps):
            union = dict.fromkeys(key for keep in declared for key in keep)
            kept_keys[src.removeprefix("prop__")] = tuple(union)
    return kept_keys


def _scd2_relation_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    fork_path: str,
    tracked_props: frozenset[str],
    reconcile_at: int | None,
) -> tuple[str, str]:
    """The type-2 table's rows: what its SELECT and its counts read.

    The versioned relation (merged, its `state` selection applied) LEFT JOIN
    the numbered records rows, `source.where` narrowing both
    (§ `build_scd2_sql`).

    Args:
        table_decl: The output table declaration (scd: type2, grain: records).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch fork_path.
        tracked_props: The projected tracked properties.
        reconcile_at: As `build_scd2_sql`.

    Returns:
        (the leading WITH clause, the FROM clause with its join).
    """
    source = table_decl.source
    kind = source.kind

    # records_filter from source.where — a narrowed scd: type2 dim must
    # contain only the selected records' rows.
    records_filter: dict[str, PredicateValue] = (
        dict(source.where) if source.where else {}
    )

    rows_sql = build_records_row_ordinal_sql(sidecar, fork_path, kind, records_filter)
    rows_read = f'SELECT * FROM "{_ROWS_CTE}"'

    # Compose the per-row versioned-intervals derivation, merged.
    if tracked_props:
        versions_sql = build_versioned_intervals_sql(
            sidecar=sidecar,
            fork_path=fork_path,
            kind=kind,
            tracked_properties=tracked_props,
            records_filter=records_filter,
            reconcile_at=reconcile_at,
        )
        if reconcile_at is None:
            versions_sql = build_versions_per_row_sql(
                versions_sql,
                rows_read,
                [f"prop__{prop}" for prop in sorted(tracked_props)],
            )
        derivation_sql = build_scd2_merge_sql(
            versions_sql,
            tracked_props,
            sidecar,
            source_table_name,
            kept_keys=scd2_kept_keys(table_decl),
        )
    else:
        derivation_sql = build_one_version_sql(rows_read, sidecar, source_table_name)
    if source.state:
        derivation_sql = state_selected_sql(
            sidecar, fork_path, kind, source.state, derivation_sql
        )
    from_sql = (
        f'FROM ({derivation_sql}) AS "{_VERSIONS_ALIAS}"'
        f' LEFT JOIN "{_ROWS_CTE}" AS "{_RECORDS_ALIAS}"'
        f' ON "{_RECORDS_ALIAS}"."record_id" = "{_VERSIONS_ALIAS}"."record_id"'
        f' AND "{_RECORDS_ALIAS}"."{ROW_ORDINAL_COLUMN}"'
        f' = "{_VERSIONS_ALIAS}"."{ROW_ORDINAL_COLUMN}"'
    )
    return f'WITH "{_ROWS_CTE}" AS ({rows_sql})', from_sql


def build_scd2_unreadable_count_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    fork_path: str,
    src: str,
    sql_type: str,
    *,
    reconcile_at: int | None,
) -> str:
    """Count a type-2 table's version rows whose own value of one tracked
    column cannot be read as its declared type.

    Args:
        table_decl: The output table declaration (scd: type2, grain: records).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch fork_path.
        src: A tracked source column the table projects (`prop__<p>`).
        sql_type: The column's declared type.
        reconcile_at: As `build_scd2_sql`.

    Returns:
        A SELECT returning one BIGINT, over the rows `build_scd2_sql` renders.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    with_sql, from_sql = _scd2_relation_sql(
        table_decl,
        source_table_name,
        sidecar,
        fork_path,
        projected_tracked_props(table_decl, sidecar, source_table_name),
        reconcile_at,
    )
    unreadable = _version_history_value(
        sidecar, source_table_name, src, sql_type, _VERSIONS_ALIAS
    ).unreadable
    return f"{with_sql} SELECT COUNT(*) {from_sql} WHERE {unreadable}"


def build_scd2_unpublishable_count_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    fork_path: str,
    source_column: str,
    election: "PartialElection",
    *,
    reconcile_at: int | None,
) -> str:
    """Count a type-2 table's version rows whose own value a `derived: duration`
    or `bool_parse` column cannot publish.

    Args:
        table_decl: The output table declaration (scd: type2, grain: records).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch fork_path.
        source_column: The column's source.
        election: Its election.
        reconcile_at: As `build_scd2_sql`.

    Returns:
        A SELECT returning one BIGINT, over the rows `build_scd2_sql` renders.

    Raises:
        SidecarStructureError: The source's declared type is not a type name.
    """
    tracked_props = projected_tracked_props(table_decl, sidecar, source_table_name)
    with_sql, from_sql = _scd2_relation_sql(
        table_decl, source_table_name, sidecar, fork_path, tracked_props, reconcile_at
    )
    source_expr = _scd2_source_expr(
        sidecar,
        source_table_name,
        source_column,
        tracked_props,
        _VERSIONS_ALIAS,
        _RECORDS_ALIAS,
    )
    unpublishable = unpublishable_sql(source_expr, election)
    return f"{with_sql} SELECT COUNT(*) {from_sql} WHERE {unpublishable}"


def build_scd2_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    *,
    reconcile_at: int | None,
) -> str:
    """Build the SELECT SQL for an scd: type2 records grain.

    Composes the versioned-intervals derivation
    (build_versioned_intervals_sql(..., reconcile_at=reconcile_at)) over
    projected_tracked_props — the tracked properties the table projects, its
    version boundaries — for version bounds and tracked prop__<p> values, per
    records row (under None, build_versions_per_row_sql repeats each record's
    versions on its rows), and the numbered records rows
    (build_records_row_ordinal_sql) for static columns. The format authors no
    base-table SQL. An empty projected set (admitted by validation only when
    a marked bundle took the table's versioning column) versions each records
    row once, from its record's creation (build_one_version_sql).

    Under `reconcile_at` each records row whose cells disagree with its
    history as-of values there, on the projected tracked properties, gets a
    closing version from `reconcile_at` carrying its cells (Decision 23).
    `reconcile_at` is the one-shot's physical slice_at, or a drip window's /
    tier-2 state's `TruncatedTape.tape_end` (None below slice_at: no closing
    version in an earlier window).

    The numbered records rows are bound once (a leading CTE) for every site
    that reads them. Tracked columns read per version from the derivation's
    pre-computed prop__<p> columns; static columns LEFT JOIN the numbered
    records rows on
    (record_id, row_ordinal) — the same rows today's record_id join gave on
    every bundle, since it repeated every version per copy — so each copy of
    a duplicated record shows its own untracked columns. Column expressions —
    including the pure per-row value renderings, evaluated per version over
    tracked sources and per record otherwise — compile through
    build_scd2_column_expr_flag, which resolves each column's source class
    from the projected tracked set (a column's own source is in the set
    exactly when it is tracked).

    The versioned relation passes through build_scd2_merge_sql before the
    columns are projected: a version whose presented source values repeat the
    previous version's of the same records row (an any-kind reference naming
    the same id, a write to keys every reader's `json_keys.keep` leaves out,
    or an exact duplicate history tick) is merged into it. On a conformant
    emit only the first two can repeat; elsewhere the merge drops nothing.

    Rows order (record_id, version_start, tie_ordinal, row_ordinal): the
    copies of one version stay adjacent. tie_ordinal and row_ordinal are
    never output columns (the select list is the declared columns only).

    Honors table_decl.source.where: a narrowed source restricts both the
    derivation's version rows and the records rows to the filtered records.
    Honors table_decl.source.state: the versions are narrowed to the records
    the selector selects at the compile's horizon (`state_selected_sql`), so
    every version of a selected record renders (state-selection.md).

    Args:
        table_decl: The output table declaration (scd: type2, grain: records).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch fork_path; passed to the derivation and records
            relation builders.
        reconcile_at: The tape's end the closing versions reconcile at, or
            None for none. Passed explicitly; no default.

    Returns:
        A complete, deterministic SELECT statement composing the derivation
        (merged where above) and the numbered records rows.

    Raises:
        ExportError: A column's declared-type read finds source_table_name
            missing from the sidecar (build_scd2_column_expr_flag).
    """
    tracked_props = projected_tracked_props(table_decl, sidecar, source_table_name)
    with_sql, from_sql = _scd2_relation_sql(
        table_decl, source_table_name, sidecar, fork_path, tracked_props, reconcile_at
    )

    col_exprs: list[str] = []
    for col_decl in table_decl.columns:
        expr = build_scd2_column_expr_flag(
            col_decl,
            _VERSIONS_ALIAS,
            _RECORDS_ALIAS,
            tracked_props,
            anchor,
            sidecar,
            source_table_name,
            table_decl.name,
        )
        col_exprs.append(expr)

    select_list = ", ".join(col_exprs)

    return (
        f"{with_sql} SELECT {select_list} {from_sql}"
        f' ORDER BY "{_VERSIONS_ALIAS}"."record_id",'
        f' "{_VERSIONS_ALIAS}"."version_start",'
        f' "{_VERSIONS_ALIAS}"."{TIE_ORDINAL_COLUMN}",'
        f' "{_VERSIONS_ALIAS}"."{ROW_ORDINAL_COLUMN}"'
    )

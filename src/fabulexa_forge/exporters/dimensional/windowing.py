"""Horizon windowing for the dimensional exporter.

A window's content is the mode's unchanged full-export compile over the tape
truncated at the window's horizons; this module owns everything that turns
two horizon compiles into one delivered window:

- `window_delivery_class` — the static per-table delivery class: 'snapshot'
  (replace the table with the end-horizon state), 'upsert' (deliver the rows
  of the end-horizon state absent from the start-horizon state, reconciled
  by the declared key), or 'append' (an upsert whose delta never revises an
  earlier window's row — every value channel horizon-invariant).
- `resolve_upsert_delivery` — WindowKeyDuplicate: an 'upsert' table's key
  must be unique in the end-horizon state, or delete-by-key removes a
  sibling row the delta does not restore; on a bundle `corrupt` marked, a
  window whose state repeats the key delivers the table as a snapshot
  instead, with a `window-key-duplicate` notice.

A value channel is *horizon-invariant* when its value on a row cannot differ
between two horizons at both of which the row exists. The reading per column
form is `_channel_variance`; the classifier and the key gate read the same
function so the two cannot drift. A records grain's selection — its `where`
keys and each `state` entry's `prop__state__<L>` column
(`_selection_columns`) — reads through `_source_variance` too, so a `state`
selector is horizon-variant exactly as a tracked `where` key is (state-selection.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.config.models import (
        ColumnDecl,
        DimensionalConfig,
        SourceDecl,
        TableDecl,
    )
    from fabulexa_forge.derivations.reference_resolution import ReferenceHop
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.config.models import (
    scd_window_bound,
    timestamp_render,
)
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.derivations.reference_resolution import resolve_reference_path
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.columns import resolve_date_ref_source
from fabulexa_forge.exporters.dimensional.fk import (
    check_fk_target_is_dim,
    value_fk_hops,
)
from fabulexa_forge.exporters.dimensional.populations import (
    fk_destination_population_sql,
)
from fabulexa_forge.exporters.dimensional.validation import check_source_table_exists
from fabulexa_forge.exporters.horizon import WindowDelivery
from fabulexa_forge.exporters.query_spec import (
    query_parts_arrow,
    register_spec_staging,
)
from fabulexa_forge.notices import WINDOW_KEY_DUPLICATE, Notice
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    lifecycle_state_column,
    records_structural_column_is_mutable,
    ref_sibling_property,
)

#: Each grain's raw event-time key: the column a row's existence is
#: prefix-monotone in under truncation, so an ordinal ordered by it never
#: renumbers an earlier row.
_GRAIN_TIME_KEY: dict[str, str] = {
    "records": "created_sim_time",
    "history_point": "sim_time",
    "history_interval": "sim_time",
    "membership": "joined_sim_time",
    "journey": "sim_time",
}

#: Grain-surface columns whose value the truncated tape may change between
#: horizons (an interval end that closes later; a trail that advances).
_VARYING_SURFACE_COLUMNS: frozenset[str] = frozenset({"lead_sim_time", "left_sim_time"})

#: Variance reading shared by the `derived: scd_window` and bound-shape
#: `date_ref` `valid_to` branches of `_channel_variance` — both name the
#: same SCD-2 mechanism.
_SCD_WINDOW_VALID_TO_VARIANCE = (
    "is the SCD-2 valid_to bound, closed by the next version"
)


def _source_variance(
    name: str,
    grain: str,
    sidecar: "Sidecar",
    source_table_name: str,
    versioned: bool = False,
) -> str | None:
    """Why a grain-surface column may vary between horizons, or None if invariant.

    Structural records columns answer through the reader's structural-temporal
    surface; `prop__` columns through the sidecar's temporal pair:
    `temporal_class: constant` is invariant whatever its SCD class — the
    contract's guarantee that the value never changes after creation; a
    genesis-tracked constant's history holds only its mint row (contract
    § Column temporal semantics) — as is a `history_tracked: false` property
    (no trail to replay; the slice value is carried verbatim under
    truncation), and a tracked read on a versioned (SCD-2) table, where a
    version row carries its version's value. A property declaring neither
    answer is of unknown constancy and refused. A `ref_index__` /
    `ref_kind__` identity sibling changes only with its `prop__` sibling and
    is invariant iff that sibling is `temporal_class: constant` — a type-2
    read does not excuse it, since history carries no per-version identity.
    Interval ends vary; everything else on a history, journey or membership
    surface (`join_index`, a journey row's `lifecycle`, `state` and `run`
    included) is verbatim under truncation, so a journey `key` over any of
    its columns but `lead_sim_time` is stable and the grain delivers as
    `history_interval` does (dimensional.md).
    """
    if name in _VARYING_SURFACE_COLUMNS:
        return f"is the interval end {name}"
    if grain == "records":
        sibling = ref_sibling_property(name)
        if sibling is not None:
            if sidecar.column(source_table_name, sibling).temporal_class == "constant":
                return None
            return (
                f"reads identity sibling of '{sibling[len(PROP_PREFIX) :]}',"
                " which is not constant"
            )
        if name.startswith(PROP_PREFIX):
            prop = name[len(PROP_PREFIX) :]
            try:
                for col in sidecar.columns(source_table_name):
                    if col.name == name:
                        if col.temporal_class == "constant":
                            return None
                        if col.history_tracked is False or versioned:
                            return None
                        if col.history_tracked is True:
                            return f"reads tracked property '{prop}'"
                        break
            except TableNotFoundError:
                pass
            return f"reads property '{prop}' of unknown constancy"
        try:
            if records_structural_column_is_mutable(name):
                return f"reads {name}, which advances after creation"
        except ValueError:
            return f"reads producer column '{name}' of unknown constancy"
    return None


def _selection_columns(source: "SourceDecl") -> list[str]:
    """The records columns a records grain's row selection reads: its `where`
    keys, then each `state` entry's `prop__state__<L>` column, declaration
    order.

    Args:
        source: A records grain source binding.

    Returns:
        The column names; empty when the grain has neither.
    """
    return [
        *(source.where or {}),
        *(lifecycle_state_column(lifecycle) for lifecycle in source.state or {}),
    ]


def _channel_variance(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
    source_table_name: str,
) -> str | None:
    """Why a column's value channel may vary between horizons, or None if invariant.

    A `date_ref` column's channel is its source's — `date_ref.source` or
    `date_ref.from_` — classified through `_source_variance` exactly as
    `derived: timestamp` `source` / `date_parse.from` are. A bound-shape
    `date_ref` answers from its own branch, evaluated before any
    source-column lookup and mirroring the `derived: scd_window` branch:
    `valid_from` -> None (invariant); `valid_to` -> "is the SCD-2 valid_to
    bound, closed by the next version". The branch is load-bearing: the
    reading's fall-through for a column with no source is "invariant",
    which would misclassify `valid_to`. This is the ONE per-column
    variance reading; `window_delivery_class` and
    `check_key_columns_stable` change behaviour through it with no edit of
    their own.
    """
    grain = table_decl.source.grain
    source = col_decl.from_ if col_decl.from_ is not None else col_decl.correlation
    derived = col_decl.derived
    if derived is not None:
        if derived.value_map is not None:
            source = derived.value_map.from_
        elif derived.decimal is not None:
            source = derived.decimal.from_
        elif derived.duration is not None:
            source = derived.duration.from_
        elif derived.bool_parse is not None:
            source = derived.bool_parse.from_
        elif derived.date_parse is not None:
            source = derived.date_parse.from_
        elif derived.json_keys is not None:
            source = derived.json_keys.from_
        elif derived.timestamp is not None:
            source = derived.timestamp.source
        elif derived.scd_window is not None:
            if scd_window_bound(derived.scd_window) == "valid_to":
                return _SCD_WINDOW_VALID_TO_VARIANCE
            return None
        elif derived.elapsed is not None:
            return "derived: elapsed — the counterpart row may land later"
        elif derived.ordinal is not None:
            return _ordinal_variance(
                derived.ordinal.partition_by,
                derived.ordinal.order_by,
                table_decl,
                config,
                sidecar,
                source_table_name,
            )
    if col_decl.date_ref is not None:
        if col_decl.date_ref.scd_window is not None:
            if col_decl.date_ref.scd_window == "valid_to":
                return _SCD_WINDOW_VALID_TO_VARIANCE
            return None
        source = resolve_date_ref_source(col_decl.date_ref)
    if source is not None:
        return _source_variance(
            source, grain, sidecar, source_table_name, table_decl.scd == "type2"
        )
    if col_decl.fk is not None:
        population_variance = _fk_population_variance(
            col_decl, table_decl, config, sidecar
        )
        if population_variance is not None:
            return population_variance
        if col_decl.fk.via == "membership":
            if grain == "membership" and col_decl.fk.as_of is None:
                return None
            return "fk via: membership — the binding may join or resolve later"
        if col_decl.fk.via == "value":
            return _value_fk_variance(col_decl, table_decl, config, sidecar)
        return _reference_fk_variance(col_decl, table_decl, config, sidecar)
    # lookup (constant reads by LookupColumnSafety) and null
    return None


def _ordinal_variance(
    partition_by: str,
    order_by: str,
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
    source_table_name: str,
) -> str | None:
    """An ordinal is invariant iff ordered by the grain's raw time key under a
    window-monotone rendering and partitioned by an invariant sibling."""
    siblings = {c.name: c for c in table_decl.columns}
    order_col = siblings[order_by]
    raw_key = _GRAIN_TIME_KEY[table_decl.source.grain]
    if table_decl.scd == "type2":
        return "derived: ordinal on an SCD-2 dim"
    ordered_by_key = order_col.from_ == raw_key or (
        order_col.derived is not None
        and order_col.derived.timestamp is not None
        and order_col.derived.timestamp.source == raw_key
        and timestamp_render(order_col.derived.timestamp) != "time"
    )
    if not ordered_by_key:
        return f"derived: ordinal ordered by '{order_by}', not the grain's {raw_key}"
    partition_variance = _channel_variance(
        siblings[partition_by], table_decl, config, sidecar, source_table_name
    )
    if partition_variance is not None:
        return (
            f"derived: ordinal partitioned by '{partition_by}',"
            f" which {partition_variance}"
        )
    return None


def _fk_population_variance(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
) -> str | None:
    """Why an fk's destination population may admit its target later, or None.

    An fk closes over its destination's population
    (`fk_destination_population_sql`). The whole kind (None) never changes a
    resolved target's admission; nor does a records selection every one of
    whose columns (`_selection_columns`) is horizon-invariant by
    `_source_variance` (membership fixed at creation). Any other narrowed
    population — a `where` on a changing column, a `state` selector, a
    history or membership grain — may admit the target at a later horizon.
    """
    destination = check_fk_target_is_dim(col_decl, table_decl, config)
    population_sql = fk_destination_population_sql(
        sidecar, require_single_branch(sidecar), destination
    )
    if population_sql is None:
        return None
    source = destination.source
    if source.grain == "records":
        destination_table_name = check_source_table_exists(destination, sidecar)
        if all(
            _source_variance(name, "records", sidecar, destination_table_name) is None
            for name in _selection_columns(source)
        ):
            return None
    return "the target may enter the destination's population later"


def _reference_fk_variance(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
) -> str | None:
    """A reference fk is invariant iff every hop is (`_hop_chain_variance`)."""
    assert col_decl.fk is not None
    hops = resolve_reference_path(
        table_decl.source.kind,
        check_fk_target_is_dim(col_decl, table_decl, config).source.kind,
        col_decl.fk.path,
        sidecar,
        f"{table_decl.name}.{col_decl.name}",
    )
    return _hop_chain_variance("reference", hops, sidecar)


def _value_fk_variance(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
) -> str | None:
    """A value fk is invariant iff every hop after the first is
    (`_hop_chain_variance`): the first reads the history row's own value, which
    never changes on a row."""
    further = value_fk_hops(
        col_decl,
        table_decl,
        check_fk_target_is_dim(col_decl, table_decl, config).source.kind,
        sidecar,
    )[1:]
    return _hop_chain_variance("value", further, sidecar) if further else None


def _hop_chain_variance(
    via: Literal["reference", "value"],
    hops: "Sequence[ReferenceHop]",
    sidecar: "Sidecar",
) -> str | None:
    """Why a chain of records-cell hops may resolve otherwise later, or None:
    it is invariant iff every hop's column is temporal_class: constant or
    history_tracked: false, on an emit declaring history_tracked.

    `constant` is the contract's constancy guarantee and admits a
    genesis-tracked hop whatever its SCD class; `history_tracked: false`
    (a hop with no trail to replay) is carried verbatim under truncation.
    A tracked, non-constant hop varies. An any-kind hop's `ref_kind__` column
    changes only with its sibling, so the hop's `prop__` column decides.
    """
    if not sidecar.history_tracked_available():
        return f"fk via: {via} over an emit that does not declare history_tracked"
    for hop in hops:
        if hop.column.temporal_class == "constant":
            continue
        if hop.column.history_tracked is not False:
            return f"fk hop '{hop.column.name}' is a tracked reference"
    return None


def _selection_reads_mutable_column(
    table_decl: "TableDecl", sidecar: "Sidecar", source_table_name: str
) -> bool:
    """Whether the table's records selection (`where` keys, `state` columns)
    reads a column that can change."""
    if table_decl.source.grain != "records":
        return False
    return any(
        _source_variance(name, "records", sidecar, source_table_name) is not None
        for name in _selection_columns(table_decl.source)
    )


def window_delivery_class(
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
) -> WindowDelivery:
    """The table's static delivery class — a pure function of declaration + sidecar.

    Type-1 dims and tables whose records selection reads a mutable column —
    a tracked `where` key, a `state` selector — are 'snapshot' (their row set
    can shrink); a table every one of whose value
    channels is horizon-invariant is 'append'; everything else is 'upsert'.
    Never raises on a declaration the always-on rules admit.

    Args:
        table_decl: The output table declaration.
        config: The dimensional config (fk resolution).
        sidecar: The open emit's sidecar.

    Returns:
        'snapshot', 'upsert', or 'append'.
    """
    source_table_name = check_source_table_exists(table_decl, sidecar)
    if table_decl.role == "dim" and table_decl.scd == "type1":
        return "snapshot"
    if _selection_reads_mutable_column(table_decl, sidecar, source_table_name):
        return "snapshot"
    if all(
        _channel_variance(col, table_decl, config, sidecar, source_table_name) is None
        for col in table_decl.columns
    ):
        return "append"
    return "upsert"


def check_key_columns_stable(
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
) -> None:
    """Enforce KeyColumnsStable: every `key` column is a stable row identity.

    An always-on business rule of the dimensional mode, run by
    `resolve_table` on every table regardless of delivery class — the
    one-shot export, the incremental driver, and the shaped head alike —
    and run last among the per-table rules, after every rule the reading
    presumes (declared key columns, resolvable projections, ordinal
    sibling refs, fk targets and paths, membership edges, lookup safety),
    so those refuse under their own identities first. A pure function of
    declaration and sidecar; never reads data. Each key column's value
    channel is classified by `_channel_variance` — conservative: a channel
    of unknown constancy (a producer column outside the structural set, a
    reference fk on an emit without `history_tracked` flags, a property
    declaring neither temporal attribute) is refused, not admitted.
    Constancy keys on `temporal_class`, aligned with `LookupColumnSafety`:
    a `temporal_class: constant` property is admitted whatever its
    `history_tracked` flag — `history_tracked` answers the SCD-class
    question, not "does this value change" (contract § Column temporal
    semantics) — and the sidecar `immutable` flag is never consulted. The
    first varying channel in `key` order refuses.

    Args:
        table_decl: The output table declaration (its key and columns).
        config: The dimensional config (fk resolution).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: A key column's value can change over the run. Message:
            "table '{name}' key column '{key_col}': its value can change
            over the run ({variance}); a key identifies the row for the
            whole run".
    """
    source_table_name = check_source_table_exists(table_decl, sidecar)
    columns = {c.name: c for c in table_decl.columns}
    for key_col in table_decl.key:
        variance = _channel_variance(
            columns[key_col], table_decl, config, sidecar, source_table_name
        )
        if variance is not None:
            raise ExportError(
                f"table '{table_decl.name}' key column '{key_col}': its value can"
                f" change over the run ({variance}); a key identifies the row for"
                " the whole run"
            )


def _duplicate_key_count(
    emit: "Emit", key: tuple[str, ...], parts: tuple[str, ...]
) -> int:
    """The key values occurring more than once over a relation's parts,
    NULL equal to NULL.

    One part: one SQL count. Several: each part's per-key row counts run on
    their own and are summed per key in Arrow (whose grouping puts NULL with
    NULL), so a key repeated across two parts counts as a repeat while no
    query plans two parts at once.

    Args:
        emit: The open emit.
        key: The key columns.
        parts: The relation's parts.

    Returns:
        The number of repeated key values.
    """
    key_sql = ", ".join(quote_identifier(c) for c in key)
    if len(parts) == 1:
        (row,) = emit.query(
            f"SELECT count(*) FROM (SELECT {key_sql} FROM ({parts[0]}) AS _end"
            f" GROUP BY {key_sql} HAVING count(*) > 1) AS _dups",
            (),
        )
        return cast(int, row[0])
    names = [f"k{index}" for index in range(len(key))]
    counts = query_parts_arrow(
        emit,
        tuple(
            f"SELECT {key_sql}, count(*) FROM ({part}) AS _end GROUP BY {key_sql}"
            for part in parts
        ),
    ).rename_columns([*names, "n"])
    totals = counts.group_by(names).aggregate([("n", "sum")])
    return sum(1 for count in totals.column("n_sum").to_pylist() if count > 1)


def resolve_upsert_delivery(
    emit: "Emit",
    table_decl: "TableDecl",
    end_spec: "QuerySpec",
    window: "Window",
    notice_sink: "NoticeSink",
) -> Literal["upsert", "snapshot"]:
    """WindowKeyDuplicate, with the marked-bundle fallback (doc Decision 20).

    Registers the end-horizon spec's staged relations
    (`register_spec_staging`), then counts the key values occurring more than
    once in its relation — across all its parts, each run on its own
    (`_duplicate_key_count`) — under distinct semantics (NULL equals NULL),
    agreeing with the writer's IS NOT DISTINCT FROM delete. Executed at
    compile, before any write. None: 'upsert'. Some, on an unmarked bundle
    (`emit.sidecar.forge_corruption` empty): raises the refusal — a repeated
    key on a clean emit is a config error. Some, on a marked bundle: delivers
    one `window-key-duplicate` notice naming the window (its half-open
    sim-time bounds), the table and the count, and returns 'snapshot' so this
    window replaces the table with state(h), which reconciles whatever the
    keys; the next window classifies afresh.

    Args:
        emit: The open physical emit.
        table_decl: The output table declaration (its key).
        end_spec: The end-horizon compiled spec (its wrapped parts and
            `staged`).
        window: The window being compiled.
        notice_sink: The compile's notice sink.

    Returns:
        The delivery this window uses for the table.

    Raises:
        ExportError: The key repeats and the bundle is unmarked.
    """
    register_spec_staging(emit, (end_spec,))
    duplicates = _duplicate_key_count(emit, tuple(table_decl.key), end_spec.parts)
    if duplicates == 0:
        return "upsert"
    if not emit.sidecar.forge_corruption:
        raise ExportError(
            f"table '{table_decl.name}': key {list(table_decl.key)} is not unique at"
            f" the window horizon ({duplicates} duplicated key values); an"
            " upsert-delivered table reconciles by key, so declare a key that"
            " identifies one row"
        )
    notice_sink(
        Notice(
            code=WINDOW_KEY_DUPLICATE,
            message=(
                f"window [{window.start_ns}, {window.end_ns}): table"
                f" '{table_decl.name}': {duplicates} key value(s) repeat in the"
                " window's state; the window delivers the table as a snapshot"
                " (replace) instead of an upsert"
            ),
        )
    )
    return "snapshot"

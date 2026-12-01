"""Sidecar-driven candidate config generator for `fabulexa-forge init`.

Reads the sidecar and emits a commented candidate config the author edits.
Honest about being a starting point (~70-80%); classification stays
author-authoritative.

One stub per declared type and engine kind; role is read exclusively from
`Sidecar.role_of`; reference topology is not consulted.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Callable

from fabulexa_forge.exporters.init_annotations import (
    column_doc_text,
    scenario_comment_lines,
    table_description,
)
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.exporters.slice_only import is_slice_only
from fabulexa_forge.reader.records_columns import records_column_role
from fabulexa_forge.reader.sidecar import TableSpec

if TYPE_CHECKING:
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import PresentationKeys, Sidecar


# Registry role token -> config role token
_ROLE_MAP: dict[str, str] = {
    "dimension": "dim",
    "fact": "fact",
}

#: The proposed dim key's `from:` source — the uniform active election
#: (docs/architecture/key-election.md § `init` proposals): every proposed dim
#: key column aligns with the kind's active `record_index` election.
_DIM_ID_SURFACE = "record_index"


def _versions_per_record(sidecar: Sidecar, kind: str, prop: str) -> str:
    """Render the versions-per-record evidence for one tracked property.

    A tracked column whose series carries many versions per record is a timeline,
    not a slowly-changing attribute: proposing it as an SCD-2 column materializes
    a dimension that many times its entity count. The ratio is the author's cue to
    move it to its own fact grain, so the candidate states it rather than leaving
    the author to measure it after exporting.

    Reads the sidecar's advisory `row_census`; when the emit carries none, says so
    rather than staying silent, so an unmeasured proposal is never mistaken for a
    measured-and-fine one.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        prop: The bare property name (no `prop__` prefix), as `history_series` keys it.

    Returns:
        A comment fragment — the ratio, the absent-series case, or the no-census case.
    """
    census = sidecar.row_census
    if census is None:
        return "versions/record unknown (no row_census in this emit)"
    series = census.history_series.get(kind, {}).get(prop)
    if series is None or series.records == 0:
        return "versions/record unknown (no rows in this series)"
    return f"{series.rows / series.records:.1f} versions/record"


def _columns_have_history_tracked(kind: str, all_tables: tuple[TableSpec, ...]) -> bool:
    """Return True when any column on the kind's records table is history_tracked.

    Args:
        kind: The record kind name.
        all_tables: All sidecar TableSpec objects.

    Returns:
        True when history_tracked=True on any column.
    """
    records_table_name = f"records__{kind}"
    for table in all_tables:
        if not isinstance(table, TableSpec):
            continue
        if table.name == records_table_name:
            for col in table.columns:
                if col.history_tracked is True:
                    return True
    return False


def _get_tracked_columns(kind: str, all_tables: tuple[TableSpec, ...]) -> list[str]:
    """Return column names flagged history_tracked=True for a kind's records table.

    Args:
        kind: The record kind name.
        all_tables: All sidecar TableSpec objects.

    Returns:
        List of column names with history_tracked=True.
    """
    records_table_name = f"records__{kind}"
    tracked = []
    for table in all_tables:
        if not isinstance(table, TableSpec):
            continue
        if table.name == records_table_name:
            for col in table.columns:
                if col.history_tracked is True:
                    tracked.append(col.name)
    return tracked


def _get_records_columns(kind: str, all_tables: tuple[TableSpec, ...]) -> list[str]:
    """Return all column names from the kind's records table.

    Args:
        kind: The record kind name.
        all_tables: All sidecar TableSpec objects.

    Returns:
        List of column names.
    """
    records_table_name = f"records__{kind}"
    for table in all_tables:
        if not isinstance(table, TableSpec):
            continue
        if table.name == records_table_name:
            return [col.name for col in table.columns]
    return []


def _membership_kinds_and_props(
    all_tables: tuple[TableSpec, ...],
) -> list[tuple[str, str, list[str]]]:
    """Return (kind, property, elem_columns) for each membership table.

    Args:
        all_tables: All sidecar TableSpec objects.

    Returns:
        List of (record_kind, property_name, elem_col_names) tuples.
    """
    result = []
    for table in all_tables:
        if not isinstance(table, TableSpec):
            continue
        if table.category == "membership" and table.record_kind and table.property:
            elem_cols = [
                col.name for col in table.columns if col.name.startswith("elem__")
            ]
            result.append((table.record_kind, table.property, elem_cols))
    return result


def _write_table_description(
    w: Callable[[str], None], sidecar: "Sidecar", records_table_name: str
) -> None:
    """Write a stub's source-table description comment, when declared.

    Args:
        w: Line-writing callable.
        sidecar: The open emit's sidecar.
        records_table_name: The stub's source records table.
    """
    description = table_description(sidecar, records_table_name)
    if description is not None:
        w(f"      # {description}")


def _column_entry_suffix(fragments: list[str | None]) -> str:
    """Join a column entry's trailing-comment fragments into one suffix.

    Args:
        fragments: Comment fragments in display order; None entries are
            dropped (an absent fragment, e.g. no column documentation).

    Returns:
        `"  # frag1; frag2"`, or `""` when every fragment is None.
    """
    present = [f for f in fragments if f is not None]
    if not present:
        return ""
    return "  # " + "; ".join(present)


def _write_dim_scd2_stub(
    w: Callable[[str], None],
    kind: str,
    name: str,
    all_tables: tuple[TableSpec, ...],
    sidecar: "Sidecar",
    notice_sink: "NoticeSink",
    advisory_comment: str | None,
) -> None:
    """Write a SCD-2 dim table stub block.

    Skips temporal_class: slice_only columns from the column proposal loop
    (via is_slice_only), emitting one 'slice-only-column-omitted' notice per
    skip naming kind and column, in sidecar column order.

    Args:
        w: Line-writing callable.
        kind: The record kind name.
        name: The proposed output table name.
        all_tables: All sidecar TableSpec objects.
        sidecar: The open emit's sidecar.
        notice_sink: Receiver for skip notices.
        advisory_comment: The `presentation_id` natural-key advisory comment
            line for this kind, or None when the block carries no claim.
    """
    tracked_cols = _get_tracked_columns(kind, all_tables)
    all_cols = _get_records_columns(kind, all_tables)
    records_table_name = f"records__{kind}"
    _write_table_description(w, sidecar, records_table_name)
    w(f"    - name: {name}")
    w("      role: dim  # proposal: dimension kind")
    w("      scd: type2  # proposal: history_tracked columns present")
    w("      source:")
    w("        grain: records")
    w(f"        kind: {kind}")
    w("      key: [id, valid_from]")
    if advisory_comment is not None:
        w(advisory_comment)
    w("      columns:")
    id_suffix = _column_entry_suffix(
        [column_doc_text(sidecar, records_table_name, _DIM_ID_SURFACE)]
    )
    w(f"        - {{name: id, from: {_DIM_ID_SURFACE}}}{id_suffix}")
    for col in all_cols:
        if records_column_role(col) not in ("payload", "presentation"):
            continue
        if is_slice_only(sidecar, kind, col):
            notice_sink(
                Notice(
                    code="slice-only-column-omitted",
                    message=(
                        f"kind '{kind}': column '{col}' is temporal_class:"
                        " slice_only; omitted from the SCD-2 stub's column proposal"
                    ),
                )
            )
            continue
        short = col.replace("prop__", "")
        tracked_fragment = (
            f"tracked -> per-version; {_versions_per_record(sidecar, kind, short)}"
            if col in tracked_cols
            else None
        )
        doc_fragment = column_doc_text(sidecar, records_table_name, col)
        suffix = _column_entry_suffix([tracked_fragment, doc_fragment])
        w(f"        - {{name: {short}, from: {col}}}{suffix}")
    w("        - {name: valid_from, derived: {scd_window: valid_from}}")
    w("        - {name: valid_to, derived: {scd_window: valid_to}}")
    w("")


def _write_dim_type1_stub(
    w: Callable[[str], None],
    kind: str,
    name: str,
    sidecar: "Sidecar",
    advisory_comment: str | None,
) -> None:
    """Write a SCD-1 dim table stub block.

    Args:
        w: Line-writing callable.
        kind: The record kind name.
        name: The proposed output table name.
        sidecar: The open emit's sidecar.
        advisory_comment: The `presentation_id` natural-key advisory comment
            line for this kind, or None when the block carries no claim.
    """
    records_table_name = f"records__{kind}"
    _write_table_description(w, sidecar, records_table_name)
    w(f"    - name: {name}")
    w("      role: dim  # proposal: dimension kind")
    w("      scd: type1  # proposal: no tracked columns detected")
    w("      source:")
    w("        grain: records")
    w(f"        kind: {kind}")
    w("      key: [id]")
    if advisory_comment is not None:
        w(advisory_comment)
    w("      columns:")
    id_suffix = _column_entry_suffix(
        [column_doc_text(sidecar, records_table_name, _DIM_ID_SURFACE)]
    )
    w(f"        - {{name: id, from: {_DIM_ID_SURFACE}}}{id_suffix}")
    w(
        "        # Add more columns from prop__* here;"
        " e.g. {name: name, from: prop__name}"
    )
    w("")


def _write_fact_stub(
    w: Callable[[str], None],
    kind: str,
    name: str,
    all_tables: tuple[TableSpec, ...],
    sidecar: "Sidecar",
    advisory_comment: str | None,
) -> None:
    """Write a fact table stub block with FK-candidate comments.

    Args:
        w: Line-writing callable.
        kind: The record kind name.
        name: The proposed output table name.
        all_tables: All sidecar TableSpec objects.
        sidecar: The open emit's sidecar.
        advisory_comment: The `presentation_id` natural-key advisory comment
            line for this kind, or None when the block carries no claim.
    """
    records_table_name = f"records__{kind}"
    _write_table_description(w, sidecar, records_table_name)
    w(f"    - name: {name}")
    w("      role: fact  # proposal: fact kind")
    w("      source:")
    w("        grain: records")
    w(f"        kind: {kind}")
    w("      key: [id]")
    if advisory_comment is not None:
        w(advisory_comment)
    w("      columns:")
    id_suffix = _column_entry_suffix(
        [column_doc_text(sidecar, records_table_name, "record_id")]
    )
    w(f"        - {{name: id, from: record_id}}{id_suffix}")
    for tbl in all_tables:
        if tbl.name == f"records__{kind}":
            for tbl_col in tbl.columns:
                if tbl_col.references:
                    ref = tbl_col.references
                    w(
                        f"        # FK candidate:"
                        f" {{name: {ref}_id,"
                        f" fk: {{to: dim_{ref},"
                        " via: reference}}"
                        "}"
                    )
    w("        # Add more columns from prop__* here")
    w("")


def _presentation_id_advisory_comment(
    presentation_keys: "PresentationKeys | None", kind: str
) -> str | None:
    """The advisory comment naming `presentation_id` as a kind's natural key.

    Consulted once per proposed kind: the kind's claim
    (`PresentationKeys.key`) declares a uniqueness claim over
    `presentation_id`. An absent block or a kind absent from the block yield
    no comment.

    Args:
        presentation_keys: The open emit's `presentation_keys` view (from
            `Sidecar.presentation_keys()`, fetched once by the caller), or
            None when the emit carries no block.
        kind: The record kind under proposal.

    Returns:
        A single advisory comment line, or None when the kind has no claim.
    """
    if presentation_keys is None or kind not in presentation_keys.kinds():
        return None
    claim = presentation_keys.key(kind)
    return (
        "      # NOTE: the emit's presentation_keys block declares"
        f" `presentation_id` a natural key for '{kind}',"
        f" unique within {claim.unique_within}"
    )


def _build_candidate_yaml(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Build a commented candidate YAML config from the sidecar.

    Reads `Sidecar.role_of` for role (authoritative), the sidecar tables for
    grain/column shape and history_tracked for SCD class.

    Args:
        emit: The open emit.
        notice_sink: Receiver for slice-only-column-omitted skip notices
            (threaded to the SCD-2 stub writer).

    Returns:
        A YAML string with candidate config and inline comments.
    """
    sidecar = emit.sidecar
    all_tables = sidecar.tables()
    presentation_keys = sidecar.presentation_keys()
    proposal = propose_key_election(sidecar)

    membership_info = _membership_kinds_and_props(all_tables)

    buf = io.StringIO()

    def w(line: str = "") -> None:
        buf.write(line + "\n")

    scenario_lines = scenario_comment_lines(sidecar)
    if scenario_lines:
        for line in scenario_lines:
            w(line)
        w("")
    w("# Candidate dimensional export config — generated by `fabulexa-forge init`")
    w("# This is a ~70-80% starting point. Review all role/scd proposals.")
    w("# Classification (role, scd) is AUTHOR-AUTHORITATIVE — confirm or flip each.")
    w("")
    w("mode: dimensional")
    w("")
    for line in render_keys_block(proposal):
        w(line)
    w("dimensional:")
    w("  tables:")

    for kind in sorted({*sidecar.types(), *sidecar.engine_kinds()}):
        advisory_comment = _presentation_id_advisory_comment(presentation_keys, kind)
        config_role = _ROLE_MAP[sidecar.role_of(kind)]
        if config_role == "dim":
            if _columns_have_history_tracked(kind, all_tables):
                w(f"    # --- SCD-2 dim: {kind} (history_tracked columns detected) ---")
                _write_dim_scd2_stub(
                    w,
                    kind,
                    f"dim_{kind}",
                    all_tables,
                    sidecar,
                    notice_sink,
                    advisory_comment,
                )
            else:
                w(f"    # --- Type-1 dim: {kind} ---")
                _write_dim_type1_stub(w, kind, f"dim_{kind}", sidecar, advisory_comment)
        else:
            w(f"    # --- fact: {kind} ---")
            _write_fact_stub(
                w, kind, f"fact_{kind}", all_tables, sidecar, advisory_comment
            )

        # Membership FK candidates for this kind
        for mem_kind, mem_prop, elem_cols in membership_info:
            if mem_kind == kind and elem_cols:
                w(f"    # Membership FK: {kind}.{mem_prop} -> membership table")
                for elem_col in elem_cols:
                    field = elem_col.replace("elem__", "")
                    w(
                        f"    # {{name: {field}_id, fk: {{to: dim_<target>,"
                        f" via: membership, where: {{{elem_col}: <value>}}}}}}"
                    )
                w("")

    return buf.getvalue()


def generate_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Generate a commented candidate dimensional export config from an emit.

    Proposes one table per key of `Sidecar.types()` and
    `Sidecar.engine_kinds()`, in name order across both, its role from
    `Sidecar.role_of(kind)` — the registry tokens `"dimension"` / `"fact"`
    map to config `role` tokens `dim` / `fact`. Reads the sidecar tables for
    grain/column shape and `history_tracked` for SCD class (per kind). Role
    is never inferred from reference topology.

    slice_only columns are skipped from column proposals (joining identity
    and lifecycle columns as never-proposed), one
    'slice-only-column-omitted' Notice per skip.

    No topology traversal, RNG, or clock participates — output is a pure
    function of (emit, code version).

    When the sidecar's `presentation_keys` block carries a claim for a
    proposed kind, the kind's stub gains one advisory comment naming
    `presentation_id` as the contract-declared natural key and its scope. A
    kind absent from the block, or an absent block, adds no comment. The block
    is consulted via `Sidecar.presentation_keys()` and shares its
    strict-on-read behavior.

    Also proposes a `keys:` block through `exporters.keys_init.propose_key_election`
    / `render_keys_block` — the cross-mode election menu: uniform `record_index`
    active for every kind, with each kind's resolvable alternatives
    (`record_id` always, `presentation_id` where the registry claims the
    kind) offered as swap-not-join comments. Every proposed dim's id
    column sources `from:` the active election (`record_index`), keeping the
    shipped `id` name; the `presentation_id` natural-key advisory comment is
    retained on every stub whose kind carries a claim. FK
    candidates stay comments, `target_key`-free.

    Also annotates the output through the emit's documentation view
    (`Sidecar.documentation()`, shared with the other two `init` engines via
    `exporters.init_annotations`): a scenario comment block at the top when
    `scenario_description` is declared, each dim/fact stub's source records
    table's `tables[].description`, and each proposed column entry's
    `description` (unit appended) when the sidecar declares it. Comments
    only — undocumented items get no comment, and no comment ever changes
    the emitted grammar.

    Args:
        emit: The open emit.
        notice_sink: Receiver for proposal notices.

    Returns:
        A YAML string: a commented candidate `mode: dimensional` config, with
        a proposed `keys:` block. One table stub per declared type and
        engine kind, with SCD-2 window
        columns where `history_tracked` applies, FK-candidate comments per
        reference column, membership-FK candidate comments for kinds that own
        a membership table, and the `presentation_id` natural-key advisory
        comment where the block claims it. No `exclude` block is proposed.

    Raises:
        RegistryValueError: A kind's declared role is outside the enum
            (propagated from `Sidecar.role_of`).
        PresentationKeysInvalidError: The sidecar's `presentation_keys` block
            is present and incoherent.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
    return _build_candidate_yaml(emit, notice_sink)

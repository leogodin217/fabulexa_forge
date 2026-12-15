"""The column classes corrupter operations may target.

Which columns of a resolved table each operation's `target.columns` entries
are matched against. The load-time rules (`validate.py`), the record of what
earlier operations may have written (`where_checks.py`) and the operations
themselves read these, so a column is eligible at load exactly when it is at
apply. See `docs/architecture/corrupters.md` § Column entries: exact names and
patterns.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.config.models import MutationSpec
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

# NullableColumns: value-column name patterns eligible for null_cells.
_NULLABLE_EXPLICIT: frozenset[str] = frozenset(
    {"presentation_id", "deactivated_at", "left_sim_time"}
)
_NULLABLE_PREFIXES: tuple[str, ...] = ("prop__", "elem__", "member__")

# JitterColumnsNumeric: numeric-payload types eligible for near-duplicate jitter.
_JITTER_NUMERIC_TYPES: frozenset[str] = frozenset({"BIGINT", "DOUBLE"})

# MutableColumns per-kind type gate: the declared types a mutation kind may
# target, or None for "any".
_MUTATION_TYPE_GATES: dict[str, frozenset[str] | None] = {
    "sentinel": None,
    "typo": frozenset({"VARCHAR", "BIGINT"}),
    "case": frozenset({"VARCHAR"}),
    "whitespace": frozenset({"VARCHAR"}),
    "truncate": frozenset({"VARCHAR"}),
    "precision_drop": frozenset({"DOUBLE"}),
    "scale": frozenset({"BIGINT", "DOUBLE"}),
    "mojibake": frozenset({"VARCHAR"}),
    "format_dirt": frozenset({"VARCHAR"}),
    "resample": None,
    "out_of_domain": frozenset({"VARCHAR"}),
}


def is_nullable_column(name: str) -> bool:
    """NullableColumns: whether `name` is a value column null_cells may target.

    Args:
        name: The column name.

    Returns:
        True iff `name` is a `prop__*` / `elem__*` / `member__*` column, or one
        of the explicit nullable structural-shaped names (presentation_id,
        deactivated_at, left_sim_time).
    """
    return name in _NULLABLE_EXPLICIT or name.startswith(_NULLABLE_PREFIXES)


def is_records_reference(col: "ColumnSpec") -> bool:
    """Whether `col` is a records reference edge's id column.

    A records `prop__<name>` column whose sidecar entry carries `references` (a
    fixed reference) or `references_kind_column` (an any-kind reference). The one
    test every column class uses to tell an edge from payload.

    Args:
        col: The column's current (evolved) ColumnSpec.

    Returns:
        True iff `col.name` starts with `prop__` and `col.references` or
        `col.references_kind_column` is set.
    """
    return col.name.startswith("prop__") and (
        col.references is not None or col.references_kind_column is not None
    )


def is_reference_column(col: "ColumnSpec") -> bool:
    """ReferenceColumns: whether `col` is a reference column dangle_reference
    may target.

    Args:
        col: The column's current (evolved) ColumnSpec.

    Returns:
        True iff `col` is a `member__<f>__id` membership column, or
        `is_records_reference(col)` (a fixed or any-kind records reference).
    """
    if col.name.startswith("member__") and col.name.endswith("__id"):
        return True
    return is_records_reference(col)


def is_jitter_eligible(col: "ColumnSpec") -> bool:
    """JitterColumnsNumeric: whether `col` is a numeric payload column
    near-duplicate jitter may perturb.

    Args:
        col: The column's current (evolved) ColumnSpec.

    Returns:
        True iff `col` is a `prop__*` / `elem__*` column, is not a `*_sim_time`
        lifecycle column, is not a records reference `prop__` column, fixed or
        any-kind (declared ineligible regardless of its DuckDB type -- never a
        numeric-type coincidence), and its DuckDB type is BIGINT or DOUBLE.
    """
    if col.name.endswith("_sim_time"):
        return False
    if is_records_reference(col):
        return False
    if not (col.name.startswith("prop__") or col.name.startswith("elem__")):
        return False
    return col.type.upper() in _JITTER_NUMERIC_TYPES


def jitter_eligible_columns(spec: "TableSpec") -> list[str]:
    """The columns of one resolved table `duplicate_rows.jitter` may perturb.

    Args:
        spec: The resolved table's current (evolved) TableSpec.

    Returns:
        The `is_jitter_eligible` column names in `spec` column order.
    """
    return [col.name for col in spec.columns if is_jitter_eligible(col)]


def is_mutable_column(col: "ColumnSpec", category: str) -> bool:
    """MutableColumns name class: whether a column is family-A-eligible by name.

    Args:
        col: The column's current (evolved) ColumnSpec.
        category: The table's category ("records" / "membership" / "fixed").

    Returns:
        True iff the column is a records `prop__*` that is not
        `is_records_reference` (fixed or any-kind), a records
        `presentation_id`, a membership `elem__*`, or the `value` column of a
        fixed-category table -- that is exactly `history.value`, since
        `history` is the contract's sole fixed-category table.
    """
    if category == "records":
        if col.name == "presentation_id":
            return True
        return col.name.startswith("prop__") and not is_records_reference(col)
    if category == "membership":
        return col.name.startswith("elem__")
    return col.name == "value"


def _is_out_of_domain_eligible(
    col_name: str, spec: "TableSpec", sidecar: "Sidecar"
) -> bool:
    """OutOfDomainEligible: whether `col_name` is a records `prop__<p>`
    column whose (kind, p) pair the sidecar declares in `enum_domains`.

    Args:
        col_name: The column name (as of this operation's position).
        spec: The table's current (evolved) TableSpec.
        sidecar: The source sidecar, for the enum_domains lookup.

    Returns:
        True iff `col_name` is `prop__<p>` and `enum_domains[spec.record_kind]`
        declares `p`.
    """
    if not col_name.startswith("prop__"):
        return False
    kind = spec.record_kind
    if kind is None:
        return False
    property_name = col_name[len("prop__") :]
    return property_name in sidecar.enum_domains().get(kind, {})


def mutation_eligible_columns(
    mutation: "MutationSpec", spec: "TableSpec", sidecar: "Sidecar"
) -> list[str]:
    """The columns of one resolved table this mutation kind may target.

    Intersects the MutableColumns name class with the mutation kind's type
    gate (per the eligibility matrix) against `spec`'s current column types;
    for `out_of_domain`, additionally requires a records `prop__<p>` column
    whose kind/property pair is declared in `sidecar.enum_domains()`.

    Args:
        mutation: The operation's mutation spec.
        spec: The resolved table's current (evolved) TableSpec.
        sidecar: The source sidecar (enum_domains is copied verbatim by the
            writer, so its declared shape never drifts).

    Returns:
        Eligible column names in `spec` column order (the match domain for
        `target.columns` entries).
    """
    gate = _MUTATION_TYPE_GATES[mutation.kind]
    eligible = [
        col.name
        for col in spec.columns
        if is_mutable_column(col, spec.category)
        and (gate is None or col.type.upper() in gate)
    ]
    if mutation.kind != "out_of_domain":
        return eligible
    return [
        name for name in eligible if _is_out_of_domain_eligible(name, spec, sidecar)
    ]


def conflict_eligible_columns(
    mutation: "MutationSpec", spec: "TableSpec", sidecar: "Sidecar"
) -> list[str]:
    """The columns of one resolved table `duplicate_rows.mutation` may transform.

    A fixed-category table has no conflict-eligible columns (`history.value`
    is deliberately excluded -- design doc § Semantics, the mutation mode);
    otherwise delegates to `mutation_eligible_columns` (the records/membership
    members of the MutableColumns name class, narrowed by the mutation kind's
    type gate and, for `out_of_domain`, the `enum_domains` gate).

    Args:
        mutation: The operation's mutation spec.
        spec: The resolved table's current (evolved) TableSpec.
        sidecar: The source sidecar, for the out_of_domain enum-domain gate.

    Returns:
        Eligible column names in `spec` column order.
    """
    if spec.category == "fixed":
        return []
    return mutation_eligible_columns(mutation, spec, sidecar)


def insert_eligible_columns(spec: "TableSpec") -> list[str]:
    """The columns of one resolved records table `insert_rows` may resample.

    Args:
        spec: The resolved table's current (evolved) TableSpec.

    Returns:
        The insert-eligible column names in `spec` column order: records
        `prop__*` columns that are not references (fixed or any-kind), plus
        `presentation_id` --
        the match domain for `insert_rows.target.columns` entries.
    """
    return [col.name for col in spec.columns if is_mutable_column(col, spec.category)]

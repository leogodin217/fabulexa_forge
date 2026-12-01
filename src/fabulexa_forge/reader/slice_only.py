"""The mode-neutral `slice_only` sidecar predicate.

`is_slice_only` reads a records column's declared class from the sidecar
alone; no column is exempt. Reader-layer home so both the exporters' policing
surfaces (dimensional refusal, source omission, streaming refusal, `init`'s
proposal skip — re-exported from `fabulexa_forge.exporters.slice_only`) and
the derivations truncated-tape surface (which cannot import exporters.* under
the layer-direction invariant) share one implementation. See
docs/architecture/pending/reader-over-declared-types.md § Slice-only policy.

Layer-direction invariant: imports only reader submodules and stdlib. Never
imports exporters.*, derivations.*, or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

#: Prefix marking a records-category column as belonging to the policy
#: population (identity/membership/history columns are outside it).
_PROP_PREFIX = "prop__"


def is_slice_only(sidecar: "Sidecar", kind: str, column_name: str) -> bool:
    """Whether a records column's declared class is slice_only.

    Returns False without a class read when column_name lacks the prop__
    prefix (outside the policy population). Otherwise reads
    sidecar.temporal_class(f"records__{kind}", column_name); no column is
    exempt.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records-category kind owning the column.
        column_name: Column name as declared.

    Returns:
        True iff the column is a prop__ column whose temporal_class is
        'slice_only'.

    Raises:
        TemporalClassUnavailableError: Propagated from the reader —
            unverifiable is refused, never inferred.
        TableNotFoundError, ColumnNotFoundError: records__<kind> or the
            column is absent (callers establish existence first).
    """
    if not column_name.startswith(_PROP_PREFIX):
        return False
    return sidecar.temporal_class(f"records__{kind}", column_name) == "slice_only"

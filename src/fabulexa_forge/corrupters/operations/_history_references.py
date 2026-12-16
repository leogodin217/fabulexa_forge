"""The orphans a rewritten `history.value` makes.

A reference property's history text names a record, as its records cell does, so
rewriting it can leave it naming none. Which (kind, id) a text names, and the
recorded key of each id it orphans, live here. See
`docs/architecture/corrupters.md` § Orphan keys.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fabulexa_forge.corrupters.operations._units import column_values_among
from fabulexa_forge.corrupters.orphan_slips import MistypedId, slip_orphan_key
from fabulexa_forge.derivations.properties import sole_declared_kind

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import MutationSpec
    from fabulexa_forge.corrupters.state import CorruptState
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar


def read_reference_text(text: str, col: "ColumnSpec") -> tuple[str | None, str]:
    """The (kind, id) a reference property's history text names, as the exports
    read it (`split_any_kind_history_value`).

    Args:
        text: The stored text.
        col: The property's `prop__<p>` column in the source's sidecar; it is a
            reference.

    Returns:
        The target kind and the id. The kind is None when the column cannot
        name the kind the text gives, or when an any-kind text has no colon and
        the column declares several kinds.
    """
    if col.references_kind_column is None:
        return col.references, text
    kind, colon, record_id = text.partition(":")
    if not colon:
        return sole_declared_kind(col), text
    return (kind if kind in (col.references_kinds or ()) else None), record_id


@dataclass(frozen=True)
class HistoryRewrite:
    """One `history.value` cell of a reference property an operation rewrote."""

    draft: int
    """Index into the operation's drafts."""
    column: "ColumnSpec"
    """The property's `prop__<p>` column in the source's sidecar."""
    old_text: str
    new_text: str
    seed: float
    """The unit's draw in [0, 1); 0.0 for a mutation kind that spends none."""


def record_history_orphans(
    state: "CorruptState",
    rewrites: "Sequence[HistoryRewrite]",
    mutation: "MutationSpec",
    sidecar: "Sidecar",
) -> "Mapping[int, tuple[str, str]]":
    """Record the orphans one `mutate_cells` on `history.value` made.

    A new orphan's key is slipped from the key of the id the old text named
    when that text named the same kind. An id that already has a key (this
    run's or an earlier one's orphan, or a record this run deleted) keeps it.

    Args:
        state: The working set after the operation's writes; new keys go to
            `minted_orphans` under the route `history`.
        rewrites: The operation's rewritten reference values, in canonical unit
            order.
        mutation: The operation's mutation.
        sidecar: The source's sidecar.

    Returns:
        Draft index -> the (kind, id) it orphans, for each rewrite whose new
        text names a kind and no live record of it. A fixed number of
        statements per target kind, but for the key slips' candidate rounds.

    Raises:
        SidecarStructureError: A kind's `presentation_id` type is not a type
            name.
    """
    made_by_kind: dict[str, list[tuple[int, MistypedId]]] = {}
    for rewrite in rewrites:
        kind, record_id = read_reference_text(rewrite.new_text, rewrite.column)
        if kind is None:
            continue
        old_kind, old_id = read_reference_text(rewrite.old_text, rewrite.column)
        replaced = old_id if old_kind == kind else None
        made_by_kind.setdefault(kind, []).append(
            (rewrite.draft, MistypedId(record_id, replaced, mutation, rewrite.seed))
        )

    orphaned: dict[int, tuple[str, str]] = {}
    earlier = sidecar.orphan_keys
    for kind, made in sorted(made_by_kind.items()):
        live = column_values_among(
            state,
            state.tables[f"records__{kind}"],
            "record_id",
            {named.record_id for _draft, named in made},
        )
        orphans = [entry for entry in made if entry[1].record_id not in live]
        slip_orphan_key(state, kind, [orphan for _draft, orphan in orphans], earlier)
        for draft, orphan in orphans:
            pair = (kind, orphan.record_id)
            if pair in state.minted_orphans:
                state.orphan_routes.setdefault(pair, "history")
            orphaned[draft] = pair
    return orphaned

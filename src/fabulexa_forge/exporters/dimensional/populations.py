"""Dimensional key election: an FK edge's resolved surface.

`resolve_fk_surface` / `dim_identity_relation_at_end_sql` are the doc's
Dimensional-rendering rule (§ Rendering per mode) as pure functions: an `fk` edge
targets a declared dim *table*, and the identity relation it joins is its source kind's.
A population is a kind, so the edge's surface is the kind's one elected surface unless
the edge overrides it. One resolution, three consumers: FK rendering (`columns.py` /
`fk.py`), the dimensional edge gates (`validation.py`), and the guard (`engine.py`).

Layer-direction invariant: imports `config.models` (`KeySurface`),
the reader, `derivations.record_index` / `derivations.presentation_key`, and
`exporters.election`. Importable by `fk.py`, `validation.py`, and `engine.py`
with no cycle.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.derivations.presentation_key import (
    build_presentation_key_at_end_sql,
)
from fabulexa_forge.derivations.record_index import build_record_index_at_end_sql


def resolve_fk_surface(
    election: "Election",
    target_kind: str,
    target_key: "KeySurface | None",
) -> "KeySurface":
    """Resolve one FK edge's single rendered surface.

    The doc's inheritance rule as one pure function so `validate_table`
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

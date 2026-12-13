"""Key election: shared exporter layer.

Resolves the config `keys` block against an emit's sidecar into a typed,
gate-checked `Election` view — one elected surface per kind — and carries the
per-kind presentation-claim gate (`check_surface_declared`), the identity
translation relation (`build_identity_translation_sql`), the least-key
wrapping every translated site joins (`least_key_relation_sql`), the elected-key
counts (`elected_key_counts`), the `elected-key-duplicate` notice text every
mode shares (`elected_key_duplicate_notice`) and the render-time uniqueness
guard built on them (`check_elected_key_unique`). Every mode engine imports this
module; it never imports any mode's own package (`exporters.dimensional.*` /
`exporters.source.*` / `exporters.base.*`), mirroring `exporters/query_spec.py`'s
layering (`docs/sprints/key-election/contracts.md` § module placement).

Layer-direction invariant: imports the reader (`Emit`, `Sidecar`,
`reader.relations`), `config.models` (`KeySurface`), `fabulexa_forge.errors`,
the notice channel,
and the derivations layer's record-index / presentation-key entry points (for
the shared horizon-dispatch helpers `_record_index_sql` /
`_presentation_key_sql`, below). Never imports a mode package.

Also owns the rendered-type rule base and source share: `surface_type` (one
kind's elected surface type) and `rendered_reference_type` (the one type a
referencing column, or the event log's `item_id`, renders in).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Mapping, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.derivations.presentation_key import (
    build_presentation_key_at_end_sql,
    build_presentation_key_at_sql,
)
from fabulexa_forge.derivations.record_index import (
    build_record_index_at_end_sql,
    build_record_index_at_sql,
)
from fabulexa_forge.errors import (
    ElectedKeyDuplicate,
    ElectionKindUnknown,
    ElectionPresentationUndeclared,
)
from fabulexa_forge.notices import Notice
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX
from fabulexa_forge.reader.relations import build_records_relation_sql


@dataclass(frozen=True)
class Election:
    """The resolved, gate-checked election for one export invocation.

    Constructed by `resolve_election` only; construction implies the
    resolution gates have passed (kind existence, presentation_id claim).
    A population is a kind: each kind carries exactly one elected surface.
    Kinds absent from the config resolve to record_id — the view is total
    over the emit's kinds.
    """

    _by_kind: Mapping[str, "KeySurface"]

    def surface_for(self, kind: str) -> "KeySurface":
        """The kind's one elected surface.

        Args:
            kind: A kind with a declared records table in the emit.

        Returns:
            The elected surface; 'record_id' for a kind the config does not
            address.

        Raises:
            KeyError: `kind` has no records table in the emit.
        """
        try:
            return self._by_kind[kind]
        except KeyError:
            raise KeyError(
                f"election: no records table for kind '{kind}' in the emit"
            ) from None

    def is_default(self, kind: str) -> bool:
        """Whether a kind resolves to record_id.

        A kind-local fact — it covers the kind's own identity columns
        only. A table's referencing columns follow their *target* kinds'
        elections, so the election-free render fast-path test is
        `is_default` over the kind AND every kind the table's referencing
        columns target (junction owner and member kinds included), never
        this call alone.

        Args:
            kind: A kind with a declared records table in the emit.

        Returns:
            True iff `kind` elects record_id.

        Raises:
            KeyError: `kind` has no records table in the emit.
        """
        return self.surface_for(kind) == "record_id"


def check_surface_declared(
    sidecar: "Sidecar", kind: str, surface: "KeySurface", context_label: str
) -> None:
    """Refuse presentation_id on a kind with no presentation_keys claim.

    The `ElectionPresentationUndeclared` gate, run on every kind target: the
    table identity election (`resolve_election`), a dimensional FK's
    resolved `target_key`, and a stream publishing a non-elected surface.
    The built-in surfaces (record_id, record_index) always resolve and pass.
    The claim is read through the flat `PresentationKeys` view (`kinds()`).

    Args:
        sidecar: The open emit's sidecar.
        kind: The target kind.
        surface: The surface elected or published on `kind`.
        context_label: The electing site, rendered by the caller (e.g.
            "keys.patient", "fact_visit.patient_id", "stream 'patients':
            identity surface 'presentation_id'"). Free text.

    Returns:
        None.

    Raises:
        ElectionPresentationUndeclared: `surface` is presentation_id and the
            kind carries no claim; the message names `context_label`, the
            kind, and whether the presentation_keys block is absent entirely.
        PresentationKeysInvalidError: The block is present and incoherent
            (propagated from the strict accessor).
    """
    if surface != "presentation_id":
        return
    presentation_keys = sidecar.presentation_keys()
    if presentation_keys is None:
        raise ElectionPresentationUndeclared(
            f"{context_label} elects presentation_id, but the emit carries no "
            "presentation_keys claims"
        )
    if kind not in presentation_keys.kinds():
        raise ElectionPresentationUndeclared(
            f"{context_label} elects presentation_id, but kind '{kind}' has no "
            "presentation_keys claim"
        )


def resolve_election(
    sidecar: "Sidecar", keys: "dict[str, KeySurface] | None"
) -> Election:
    """Resolve and gate the config's key election against an emit.

    Pure function of (sidecar, config); consults
    `sidecar.presentation_keys()` — and therefore shares its
    strict-on-read refusal — exactly when some kind elects presentation_id.
    `keys=None` resolves to the all-default election.

    Args:
        sidecar: The emit's sidecar view.
        keys: The config `keys` block, verbatim.

    Returns:
        The resolved election, total over the emit's kinds.

    Raises:
        ElectionKindUnknown: A config key names no declared records kind.
        ElectionPresentationUndeclared: A kind elects presentation_id
            without a presentation_keys claim; the message names the kind
            and whether the block is absent entirely.
        PresentationKeysInvalidError: The registry block is present and
            incoherent (propagated from the strict accessor).
    """
    by_kind: dict[str, "KeySurface"] = dict.fromkeys(
        sidecar.record_kinds(), "record_id"
    )
    for kind, surface in (keys or {}).items():
        if kind not in by_kind:
            raise ElectionKindUnknown(
                f"keys.{kind}: kind '{kind}' has no declared records table in the emit"
            )
        check_surface_declared(sidecar, kind, surface, f"keys.{kind}")
        by_kind[kind] = surface
    return Election(_by_kind=by_kind)


def _record_index_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, horizon_ns: int | None
) -> str:
    """Compose the record-index resident for one kind at a render's horizon
    selection. Shared by every mode's render module and recomputed by each
    mode's engine to guard the exact relation the render embeds — the two
    computations cannot disagree, being pure functions of their arguments
    (`docs/sprints/key-election/contracts.md` § module placement).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        kind: The record kind whose index relation to build.
        horizon_ns: The exclusive horizon, or None for the tape's end.

    Returns:
        A complete SELECT producing `RECORD_INDEX_COLUMNS` for `kind`.

    Raises:
        TableNotFoundError: `records__<kind>` is absent (propagated).
    """
    return (
        build_record_index_at_sql(sidecar, fork_path, kind, horizon_ns)
        if horizon_ns is not None
        else build_record_index_at_end_sql(sidecar, fork_path, kind)
    )


def _presentation_key_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, horizon_ns: int | None
) -> str:
    """Compose the presentation-key resident for one kind at a render's
    horizon selection — `_record_index_sql`'s exact sibling.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        kind: The record kind whose presentation-key relation to build.
        horizon_ns: The exclusive horizon, or None for the tape's end.

    Returns:
        A complete SELECT producing `PRESENTATION_KEY_COLUMNS` for `kind`.

    Raises:
        TableNotFoundError: `records__<kind>` is absent (propagated).
        ExportError: `records__<kind>` declares no `presentation_id` column
            — a caller gating error (the election gates make it unreachable
            from a gated plan).
    """
    return (
        build_presentation_key_at_sql(sidecar, fork_path, kind, horizon_ns)
        if horizon_ns is not None
        else build_presentation_key_at_end_sql(sidecar, fork_path, kind)
    )


def _identity_relation_end_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
) -> str:
    """One kind's end-of-tape identity relation for a non-record_id surface.

    The record-index or presentation-key relation projecting
    `(record_id, <surface>)` — the relation the source translation groups
    and the source elected-key check counts.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The record kind.
        surface: The elected surface.

    Returns:
        `_record_index_sql` / `_presentation_key_sql` with horizon None.

    Raises:
        TableNotFoundError: `records__<kind>` is absent (propagated).
    """
    if surface == "record_index":
        return _record_index_sql(sidecar, fork_path, kind, None)
    return _presentation_key_sql(sidecar, fork_path, kind, None)


def build_identity_translation_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, surface: "KeySurface"
) -> str:
    """One kind's record_id -> elected-surface translation relation.

    A two-column relation `(record_id, elected_value)`, one row per
    `record_id` of `kind` on any emit (key-election.md § The identity join
    relations), so no join onto it
    multiplies a row. `record_index` / `presentation_id`: the end-of-tape
    record-index / presentation-key relation grouped by record_id, the value
    its least key (MIN over the typed surface, NULLs ignored, then CAST;
    NULL only when the record carries no non-NULL key). `record_id`: the
    distinct record ids of the kind's records spine, the value the id.
    `elected_value` is always VARCHAR — the common carrier; a caller needing
    a typed column (an item_id) CASTs the joined value to its resolved
    rendered type. Horizon-free: elected surfaces are creation-constant, so
    no as-of position exists to pass. Never joins the records spine row by
    row.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The target kind (must carry a `records__<kind>` table).
        surface: The kind's gated elected surface.

    Returns:
        The relation SELECT (composable as a subquery / CTE body).

    Raises:
        TableNotFoundError: `records__<kind>` is absent (propagated).
    """
    if surface == "record_id":
        records_sql = build_records_relation_sql(sidecar, fork_path, kind, {})
        return (
            'SELECT DISTINCT "_rec"."record_id" AS "record_id",'
            ' CAST("_rec"."record_id" AS VARCHAR) AS "elected_value"'
            f' FROM ({records_sql}) AS "_rec"'
        )
    least_sql = least_key_relation_sql(
        _identity_relation_end_sql(sidecar, fork_path, kind, surface), surface
    )
    return (
        'SELECT "_ident"."record_id" AS "record_id",'
        f' CAST("_ident"."{surface}" AS VARCHAR) AS "elected_value"'
        f' FROM ({least_sql}) AS "_ident"'
    )


def least_key_relation_sql(
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
) -> str:
    """One row per record_id over an identity relation, carrying its least key.

    `SELECT record_id, MIN(<surface>) AS <surface> ... GROUP BY record_id`
    over a record-index or presentation-key relation (typed MIN, NULLs
    ignored; NULL only when the record carries no non-NULL key). Every
    translated site joins this, never the DISTINCT relation itself; the
    elected-key guard keeps counting the DISTINCT relation, so a record with
    two keys stays visible to it (sprint decision 8).

    Args:
        relation_sql: A SELECT projecting (record_id, <surface>).
        surface: The key column's name.

    Returns:
        The SELECT, same columns, typed as the input.
    """
    return (
        f'SELECT "_least"."record_id" AS "record_id",'
        f' MIN("_least"."{surface}") AS "{surface}"'
        f' FROM ({relation_sql}) AS "_least" GROUP BY "_least"."record_id"'
    )


@dataclass(frozen=True)
class ElectedKeyCounts:
    """The four counts of one composed identity relation (key-election.md § The
    elected-key uniqueness guard)."""

    rows: int
    distinct_record_ids: int
    distinct_values: int
    null_values: int

    @property
    def is_bijection(self) -> bool:
        """rows == distinct_record_ids == distinct_values and null_values == 0."""
        return (
            self.rows == self.distinct_record_ids == self.distinct_values
            and self.null_values == 0
        )


def elected_key_counts(
    emit: "Emit",
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
) -> ElectedKeyCounts:
    """The one aggregate query of the elected-key check.

    Runs over a composed identity relation verbatim: a record-index or
    presentation-key relation projecting `(record_id, <surface>)`, never the
    `(record_id, elected_value)` translation relation (key-election.md § The
    elected-key uniqueness guard). One
    query, one row. Deterministic: no sampling, no thresholds.

    Args:
        emit: The open emit.
        relation_sql: The identity relation, already composed for the
            invocation's horizon (shadow-wrapped over the truncated tape under
            a windowed compile).
        surface: The elected surface; also the counted column's name.

    Returns:
        The four counts.

    Raises:
        RunDatabaseError: The aggregate fails to execute (propagated from
            `emit.query`).
    """
    sql = (
        "SELECT COUNT(*), "
        'COUNT(DISTINCT "record_id"), '
        f'COUNT(DISTINCT "{surface}"), '
        f'COUNT(*) FILTER (WHERE "{surface}" IS NULL) '
        f'FROM ({relation_sql}) AS "_rel"'
    )
    row = emit.query(sql, ())[0]
    return ElectedKeyCounts(
        rows=cast(int, row[0]),
        distinct_record_ids=cast(int, row[1]),
        distinct_values=cast(int, row[2]),
        null_values=cast(int, row[3]),
    )


ELECTED_KEY_DUPLICATE_CODE = "elected-key-duplicate"
"""The notice code (doc § Source: the elected-key uniqueness notice)."""


def elected_key_duplicate_notice(
    kind: str,
    surface: Literal["record_index", "presentation_id"],
    counts: ElectedKeyCounts,
    renderings: "Sequence[str]",
) -> Notice:
    """The notice for one failing identity relation (doc § Notice text).

    Every mode's text: source names its rendering columns; base, dimensional
    and streaming the guarded table, edge or stream.

    Args:
        kind: The checked kind.
        surface: Its elected surface.
        counts: The relation's four counts.
        renderings: Where the pair is rendered, in naming order.

    Returns:
        The `elected-key-duplicate` notice; the least-key sentence is
        appended when rows exceed distinct record_id.
    """
    message = (
        f"elected key '{surface}' of kind '{kind}' is not one-to-one with"
        f" record_id (rows={counts.rows}, distinct"
        f" record_id={counts.distinct_record_ids}, distinct"
        f" {surface}={counts.distinct_values}, NULL {surface}={counts.null_values});"
        f" rendered by {', '.join(renderings)}; the export proceeds with the"
        " emit's rows as they are"
    )
    if counts.rows > counts.distinct_record_ids:
        message += (
            f"; a reference to a record with more than one {surface} renders"
            f" its least {surface}"
        )
    return Notice(code=ELECTED_KEY_DUPLICATE_CODE, message=message)


def check_elected_key_unique(
    emit: "Emit",
    relation_sql: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
    context_label: str,
    notice_sink: "NoticeSink",
) -> None:
    """Guard one composed identity relation as a bijection on record_id.

    The render-time uniqueness guard (doc § The elected-key uniqueness guard;
    business rule ElectedKeyUnique), counted by `elected_key_counts` over the
    DISTINCT relation, never the least-key relation — the one aggregate
    source's notice shares. A bijection: nothing. Otherwise, on a marked
    bundle (`emit.sidecar.forge_corruption` non-empty) delivers
    `elected_key_duplicate_notice(kind, surface, counts, [context_label])`
    and returns, so the export proceeds (doc § Notices); on an unmarked
    bundle raises. The check ranges over the join relation, never output
    rows.

    `record_id` needs no guard call (verbatim structural identity; the doc
    scopes the guard to non-record_id elections), hence the two-member
    Literal, not KeySurface.

    Args:
        emit: The open emit (the engine's own handle).
        relation_sql: The composed identity relation, verbatim — the
            DISTINCT record-index or presentation-key relation the render
            composes (at the table's horizon, or its end-of-tape entry point
            for horizonless tables). The guard never re-derives a relation.
        kind: The guarded kind; the notice names it.
        surface: The elected surface — names the counted column on the
            relation and appears in the error and the notice.
        context_label: The table, edge or stream identity, rendered by the
            caller (e.g. "orders.id", "fact_ride.driver_id",
            "dim_driver (dim-side leg)", suffixed with the window label under
            an incremental invocation). Free text; the guard never parses it.
        notice_sink: Receiver for the `elected-key-duplicate` notice.

    Returns:
        None.

    Raises:
        ElectedKeyDuplicate: The relation is not a bijection and the bundle
            is unmarked; the message names `context_label`, `surface`, and
            the four counts (rows, distinct record_id, distinct elected
            value, NULL count) so a corrupted emit is diagnosable without
            re-running.
        RunDatabaseError: The aggregate fails to execute (propagated).
    """
    counts = elected_key_counts(emit, relation_sql, surface)
    if counts.is_bijection:
        return
    if emit.sidecar.forge_corruption:
        notice_sink(
            elected_key_duplicate_notice(kind, surface, counts, [context_label])
        )
        return
    raise ElectedKeyDuplicate(
        f"{context_label}: elected {surface} key is not a bijection on "
        f"record_id — rows={counts.rows}, distinct record_id="
        f"{counts.distinct_record_ids}, distinct {surface}="
        f"{counts.distinct_values}, NULL {surface}={counts.null_values}"
    )


def surface_type(sidecar: "Sidecar", kind: str, surface: "KeySurface") -> str:
    """The DuckDB type one kind's elected surface renders in.

    Args:
        sidecar: The open emit's sidecar.
        kind: A records kind.
        surface: The kind's elected surface.

    Returns:
        'VARCHAR' for record_id, 'BIGINT' for record_index, the kind's declared
        presentation_id type for presentation_id.

    Raises:
        ColumnNotFoundError: presentation_id elected on a kind whose table
            declares none (unreachable from a gated plan; propagated).
    """
    if surface == "record_id":
        return "VARCHAR"
    if surface == "record_index":
        return "BIGINT"
    return sidecar.column(f"{RECORDS_TABLE_PREFIX}{kind}", "presentation_id").type


def rendered_reference_type(
    sidecar: "Sidecar", per_kind_surfaces: "tuple[tuple[str, KeySurface], ...]"
) -> str:
    """The rendered-type rule (doc § Referencing columns resolve over declared
    targets) over one referencing column's declared targets, or over the
    event log's item kinds.

    Args:
        sidecar: The open emit's sidecar.
        per_kind_surfaces: Each declared target with its elected surface.

    Returns:
        The one surface type when every target's surface shares it (a single
        target included); 'VARCHAR' when they differ or there is no target.
    """
    types = {surface_type(sidecar, k, surface) for k, surface in per_kind_surfaces}
    if len(types) == 1:
        return types.pop()
    return "VARCHAR"

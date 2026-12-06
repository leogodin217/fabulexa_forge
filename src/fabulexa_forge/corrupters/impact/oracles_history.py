"""The oracles for the `history`-series checks: C6, C11 and C13.

Each oracle takes the series the drafts' acts reach (`touched.series_reach`),
asks the check-exact mirror (`corrupters/mirrors.py`) which of them fail on the
post-operation state, and returns the drafts that participate in a failing
subject, per the check's read set. See
`docs/architecture/pending/corrupters-over-declared-types.md` § The impact
model.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pyarrow as pa

from fabulexa_forge.corrupters._shapes import is_round_trippable_type
from fabulexa_forge.corrupters.impact.touched import (
    HISTORY_TABLE,
    PHASE_END,
    PHASE_START,
    REACH_CELL,
    REACH_HISTORY,
    REACH_ROW,
    SERIES_KEYS,
    act_identities,
    column_is,
    series_reach,
)
from fabulexa_forge.corrupters.mirrors import (
    c6_failures,
    c13_genesis_failures,
    pair_key_set,
    pair_table,
    pairs_present,
    series_anchors,
)
from fabulexa_forge.reader.records_columns import PROP_PREFIX

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.impact.drafts import CheckCode, ResolutionScope
    from fabulexa_forge.corrupters.state import CorruptState, WorkingTable

_PAIR_KEYS = ["kind", "property"]

_C13_RECORDS_CELLS = ("record_id", "created_sim_time")
"""The records cells `_check_c13`'s genesis clause reads."""

_IMAGE_KEYS = [*SERIES_KEYS, "phase", "sim_time", "value", "value_is_null"]
"""A history row image's join keys: NULL-safe on `value` (an Arrow join
never matches NULL keys, and a NULL value is a legal anchor)."""


def _declaring(rows: pa.Table) -> frozenset[int]:
    """The distinct draft indices of `rows`."""
    drafts: list[int] = rows.column("draft").unique().to_pylist()
    return frozenset(drafts)


def _distinct_series(reach: pa.Table) -> pa.Table:
    """The distinct series of `reach`: columns kind, record_id, property."""
    keys = list(SERIES_KEYS)
    return reach.select(keys).group_by(keys).aggregate([]).select(keys)


def _image_keys(images: pa.Table) -> pa.Table:
    """History row images as `_IMAGE_KEYS` columns: the series, the phase,
    `sim_time`, and `value` split into its text (NULL as empty) and whether
    it is NULL."""
    value = images.column("value").cast(pa.string())
    return pa.table(
        {
            **{name: images.column(name) for name in SERIES_KEYS},
            "phase": images.column("phase"),
            "sim_time": images.column("sim_time").cast(pa.int64()),
            "value": value.fill_null(""),
            "value_is_null": value.is_null(),
        }
    )


def _anchor_phase(anchors: pa.Table, phase: str) -> pa.Table:
    """`series_anchors`' answer with each anchor's image `phase`."""
    return anchors.append_column("phase", pa.repeat(pa.scalar(phase), anchors.num_rows))


def anchor_images(scope: "ResolutionScope", series: pa.Table) -> pa.Table:
    """The C6 anchor of each series at operation start (phase `start`) and
    after the operation (phase `end`): two `series_anchors` statements, or
    one when the operation left `history` unreplaced.

    Args:
        scope: The operation's resolution scope.
        series: Columns kind, record_id, property.

    Returns:
        `_IMAGE_KEYS` columns; a series with no anchor in a phase is absent
        from it.
    """
    conn = scope.state.connection
    after = scope.state.tables[HISTORY_TABLE].data
    end = series_anchors(conn, after, scope.fork_path, scope.slice_at, series)
    start_data = scope.start_data(HISTORY_TABLE)
    start = (
        end
        if start_data is after
        else series_anchors(conn, start_data, scope.fork_path, scope.slice_at, series)
    )
    return pa.concat_tables(
        [
            _image_keys(_anchor_phase(start, PHASE_START)),
            _image_keys(_anchor_phase(end, PHASE_END)),
        ]
    )


def c6_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C6: those reaching a series `_check_c6` fails on
    the post-operation state.

    A draft participates through the series' records cells (`cell`), its
    column (`column`), or one of its `history` rows that was the series'
    anchor at operation start or is its anchor after (the anchor-participant
    refinement: a removed or rewritten non-anchor row does not participate);
    writing another cell of the record's row (`row`) is outside C6's read set.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    reach = series_reach(scope)
    reach = reach.filter(pa.array(~column_is(reach, "reach", REACH_ROW)))
    if reach.num_rows == 0 or HISTORY_TABLE not in scope.state.tables:
        return frozenset()
    state = scope.state
    failing = c6_failures(
        state.connection,
        state,
        scope.fork_path,
        scope.slice_at,
        _distinct_series(reach),
    )
    participants = reach.join(failing, keys=list(SERIES_KEYS), join_type="left semi")
    is_image = column_is(participants, "reach", REACH_HISTORY)
    others = participants.filter(pa.array(~is_image))
    if not column_is(reach, "reach", REACH_HISTORY).any():
        return _declaring(others)
    images = participants.filter(pa.array(is_image))
    anchors = anchor_images(scope, _distinct_series(images))
    anchor_participants = (
        _image_keys(images)
        .append_column("draft", images.column("draft"))
        .join(anchors, keys=_IMAGE_KEYS, join_type="left semi")
    )
    return _declaring(others) | _declaring(anchor_participants)


def _records_by_kind(state: "CorruptState") -> dict[str, "WorkingTable"]:
    """Each records table of the working set by its spec's record kind --
    the tables `_check_c11` maps history kinds to."""
    return {
        working.spec.record_kind: working
        for working in state.tables.values()
        if working.spec.category == "records" and working.spec.record_kind is not None
    }


def _c11_pair_fails(
    records: "WorkingTable | None", property_name: str, present: bool
) -> bool:
    """`_check_c11`'s verdict on one `(kind, property)` pair.

    Forward clause (the pair is in `history`): fails unless the kind has a
    records table carrying `prop__<property>` flagged `history_tracked: true`.
    Converse clause (it is not): fails when that table has rows and the
    column is flagged and round-trippable.

    Args:
        records: The kind's records table, or None when the kind has none.
        property_name: The pair's property.
        present: Whether `history` carries a row for the pair.

    Returns:
        True iff C11 fails the pair.
    """
    column = PROP_PREFIX + property_name
    col_spec = (
        None
        if records is None
        else next((c for c in records.spec.columns if c.name == column), None)
    )
    tracked = col_spec is not None and col_spec.history_tracked is True
    if present:
        return not tracked
    return (
        records is not None
        and records.data.num_rows > 0
        and col_spec is not None
        and tracked
        and is_round_trippable_type(col_spec.type)
    )


def c11_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C11: those reaching a `(kind, property)` pair
    `_check_c11` fails on the post-operation state, through a `history` row
    of the pair, a records row or cell of its column, or the column itself;
    writing another cell of a record's row (`row`) is outside C11's read set.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    reach = series_reach(scope)
    reach = reach.filter(pa.array(~column_is(reach, "reach", REACH_ROW)))
    if reach.num_rows == 0 or HISTORY_TABLE not in scope.state.tables:
        return frozenset()
    state = scope.state
    touched = pair_key_set(reach.select(_PAIR_KEYS))
    present = pair_key_set(
        pairs_present(
            state.connection,
            state.tables[HISTORY_TABLE].data,
            pair_table(sorted(touched)),
        )
    )
    records = _records_by_kind(state)
    failing = sorted(
        (kind, property_name)
        for kind, property_name in touched
        if _c11_pair_fails(
            records.get(kind), property_name, (kind, property_name) in present
        )
    )
    return _declaring(
        reach.join(pair_table(failing), keys=_PAIR_KEYS, join_type="left semi")
    )


def _c13_reach(scope: "ResolutionScope") -> pa.Table:
    """`series_reach` narrowed to C13's read set: a records-row reach
    (`cell` or `row`) only where the draft added or removed the record's row
    or wrote one of `_C13_RECORDS_CELLS`; column and `history` reach whole."""
    reach = series_reach(scope)
    on_row = column_is(reach, "reach", REACH_CELL) | column_is(
        reach, "reach", REACH_ROW
    )
    if not on_row.any():
        return reach
    keys = ["draft", "kind", "record_id"]
    touched = act_identities(
        scope, added=True, removed=True, columns=_C13_RECORDS_CELLS
    ).select(keys)
    read = reach.filter(pa.array(on_row)).join(
        touched, keys=keys, join_type="left semi"
    )
    return pa.concat_tables(
        [reach.filter(pa.array(~on_row)), read.select(reach.schema.names)]
    )


def c13_declaring_drafts(scope: "ResolutionScope") -> frozenset[int]:
    """The drafts declaring C13: those reaching a record's genesis row that
    `_check_c13`'s genesis clause finds missing on the post-operation state.

    A draft participates through the record's records row when it added or
    removed the row or wrote its `record_id` or `created_sim_time` (writing
    another cell of the row is outside C13's read set), through the
    property's column (`column`), or through a `history` row of the series
    at the failing records row's `created_sim_time` (start or end image).

    Args:
        scope: The operation's resolution scope.

    Returns:
        Indices into scope.drafts.
    """
    reach = _c13_reach(scope)
    if reach.num_rows == 0:
        return frozenset()
    state = scope.state
    failing = c13_genesis_failures(state.connection, state, _distinct_series(reach))
    joined = reach.join(failing, keys=list(SERIES_KEYS), join_type="inner")
    sim_time = joined.column("sim_time").to_numpy(zero_copy_only=False)
    created = joined.column("created_sim_time").to_numpy(zero_copy_only=False)
    at_genesis = ~column_is(joined, "reach", REACH_HISTORY) | np.asarray(
        sim_time == created, dtype=np.bool_
    )
    return _declaring(joined.filter(pa.array(at_genesis)))


class C6Oracle:
    """C6: the history round-trip, per series, with the anchor refinement."""

    code: "CheckCode" = "C6"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c6_declaring_drafts`."""
        return c6_declaring_drafts(scope)


class C11Oracle:
    """C11: SCD class consistency, per `(kind, property)` pair."""

    code: "CheckCode" = "C11"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c11_declaring_drafts`."""
        return c11_declaring_drafts(scope)


class C13Oracle:
    """C13: the genesis-row clause, per record and tracked property."""

    code: "CheckCode" = "C13"

    def declaring_drafts(self, scope: "ResolutionScope") -> frozenset[int]:
        """See `c13_declaring_drafts`."""
        return c13_declaring_drafts(scope)

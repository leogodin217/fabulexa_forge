"""Adversarial row-state-events folds and versioned intervals for the
same-instant tie tests.

On a bundle as small as the spanning fixture every stage hands its rows on
already in tie order, so a consumer whose order omits `tie_ordinal` passes by
chance. Patched over a consumer's `build_row_state_events_sql`,
`ties_reversed_fold` hands the fold's rows on in reverse tie order; patched
over its `build_versioned_intervals_sql`, `ties_reversed_versions` does the
same for the versions. Only a consumer that orders by `tie_ordinal` itself
then plays an instant's sub-events (or versions) in tie order.
"""

from __future__ import annotations

from typing import Any

from fabulexa_forge.derivations.row_state_events import (
    TIE_ORDINAL_COLUMN,
    build_row_state_events_sql,
)
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
)


def _ties_reversed(sql: str, alias: str) -> str:
    """`sql`'s rows handed on in reverse tie order."""
    return f'SELECT * FROM ({sql}) AS "{alias}" ORDER BY "{TIE_ORDINAL_COLUMN}" DESC'


def ties_reversed_fold(*args: Any, **kwargs: Any) -> str:
    """`build_row_state_events_sql(*args, **kwargs)`, its rows handed on in
    reverse tie order."""
    return _ties_reversed(build_row_state_events_sql(*args, **kwargs), "_fold")


def ties_reversed_versions(*args: Any, **kwargs: Any) -> str:
    """`build_versioned_intervals_sql(*args, **kwargs)`, its rows handed on in
    reverse tie order."""
    return _ties_reversed(build_versioned_intervals_sql(*args, **kwargs), "_tied")

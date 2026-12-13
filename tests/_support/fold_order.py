"""An adversarial row-state-events fold for the same-instant tie tests.

On a bundle as small as the spanning fixture every stage hands its rows on
already in tie order, so a consumer whose order omits `tie_ordinal` passes by
chance. Patched over a consumer's `build_row_state_events_sql`,
`ties_reversed_fold` hands the fold's rows on in reverse tie order, so only a
consumer that orders by `tie_ordinal` itself plays an instant's sub-events in
tie order.
"""

from __future__ import annotations

from typing import Any

from fabulexa_forge.derivations.row_state_events import (
    TIE_ORDINAL_COLUMN,
    build_row_state_events_sql,
)


def ties_reversed_fold(*args: Any, **kwargs: Any) -> str:
    """`build_row_state_events_sql(*args, **kwargs)`, its rows handed on in
    reverse tie order."""
    fold = build_row_state_events_sql(*args, **kwargs)
    return f'SELECT * FROM ({fold}) AS "_fold" ORDER BY "{TIE_ORDINAL_COLUMN}" DESC'

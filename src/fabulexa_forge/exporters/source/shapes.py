"""What a reader is looking at in each source state or junction table: its
shape.

A pure reading of one resolved plan unit; no emit, no SQL. The engine stamps
the answer onto the unit's `QuerySpec`.

Layer-direction invariant: imports the sibling plan and references modules and
the mode-neutral query_spec module only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.exporters.query_spec import TableShape
from fabulexa_forge.exporters.source.plan import SourceStateTablePlan
from fabulexa_forge.exporters.source.references import selects_rows

if TYPE_CHECKING:
    from fabulexa_forge.exporters.source.plan import SourceJunctionTablePlan


def source_shape(
    unit: "SourceStateTablePlan | SourceJunctionTablePlan",
) -> TableShape:
    """One state or junction table's shape.

    Args:
        unit: The resolved unit.

    Returns:
        `current_records` for a state table. For a junction `link_span`, its
        `start` and `end` the output names of the interval's two columns,
        when it delivers at least one of them; else `link`. `selected` is
        True under `where`, `state` or `where_matches_no_row`.
    """
    if isinstance(unit, SourceStateTablePlan):
        return TableShape(
            form="current_records", start=None, end=None, selected=selects_rows(unit)
        )
    columns = dict(unit.columns)
    start = columns.get("joined_sim_time")
    end = columns.get("left_sim_time")
    return TableShape(
        form="link" if start is None and end is None else "link_span",
        start=start,
        end=end,
        selected=bool(unit.where or unit.where_matches_no_row),
    )

"""Tables made by an author's query over the finished tables of the same export."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QuerySource:
    """What a query table is made of: the author's `sql` as written, and the
    `tables` of the export it reads, by their output names; empty for a query
    that reads none."""

    sql: str
    tables: tuple[str, ...]

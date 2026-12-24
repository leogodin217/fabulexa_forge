"""The statements an export runs beside its own rows' (`record_statements`)."""

from __future__ import annotations

from functools import partialmethod
from typing import TYPE_CHECKING

from fabulexa_forge.reader.emit import Emit

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest


def _spied_query(
    self: Emit,
    statements: list[str],
    query: Callable[[Emit, str, tuple[object, ...]], list[tuple[object, ...]]],
    sql: str,
    parameters: tuple[object, ...],
) -> list[tuple[object, ...]]:
    """`Emit.query`, recording the statement."""
    statements.append(sql)
    return query(self, sql, parameters)


def record_statements(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every statement `Emit.query` runs from now to the test's end, in order."""
    recorded: list[str] = []
    monkeypatch.setattr(
        Emit, "query", partialmethod(_spied_query, recorded, Emit.query)
    )
    return recorded

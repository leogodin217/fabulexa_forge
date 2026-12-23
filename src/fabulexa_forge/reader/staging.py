"""Staged relations: relations forge materializes on the emit's own connection.

A staged relation is a temporary table on the emit's connection, built from its
recipe the first time a statement reads it, so every later statement reads the
table instead of re-deriving the recipe inline. `StagedRelation` names one;
`StagingStore` is the per-connection lifecycle `Emit` runs every `query` and
`query_typed` statement under (`Emit.register_staged`): build on first read (a
relation's own staged reads first), the two most recently used horizons held, a
single-read relation dropped once the statement that read it has completed. A
batched cursor is its own connection and cannot see these tables
(`Emit.query_batches` refuses).
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fabulexa_forge._sql import quote_identifier

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable

    import duckdb as _duckdb

_STAGED_NAME_PREFIX = "_forge_staged_"
_NAME_HEX_DIGITS = 16
_HELD_HORIZONS = 2
_PLACEHOLDER_NAME = _STAGED_NAME_PREFIX + "0" * _NAME_HEX_DIGITS

STAGED_SCHEMA_PREFIX = f'temp."{_STAGED_NAME_PREFIX}'
"""`temp."_forge_staged_` — the reserved name prefix of a staged relation. No compiled
query, sidecar name or author name can begin with it (forge's internal CTE aliases begin
with `_` and are never schema-qualified; base tables are never `temp`)."""

_STAGED_READ_RE = re.compile(
    re.escape(STAGED_SCHEMA_PREFIX) + f'([0-9a-f]{{{_NAME_HEX_DIGITS}}})"'
)
_DESCRIBE_RE = re.compile(r"\s*DESCRIBE\b", re.IGNORECASE)


@dataclass(frozen=True)
class StagedRelation:
    """A relation forge materializes on the emit's own connection before a
    statement reads it.

    name: `_forge_staged_<sha256 of statements, first 16 hex>`; a pure function of the
        statements, so the same recipe is staged once however many compiles name it.
    statements: The ordered statements that build it: the first creates the temp table
        (`CREATE TEMP TABLE "<name>" AS <select>`), any later one inserts into it
        (`INSERT INTO "<name>" <select>`) — the event log's arms, one at a time.
    horizon: The truncation position T the relation presents, for a truncated-tape
        relation; None for a relation with no horizon (the event log).
    single_read: True when the relation is dropped after the first statement that reads
        it completes (the event log: read once, then its memory returned); False
        for a horizon relation, kept until evicted.
    """

    name: str
    statements: tuple[str, ...]
    horizon: int | None
    single_read: bool


def staged_relation(
    statements_of: "Callable[[str], tuple[str, ...]]",
    horizon: int | None,
    single_read: bool,
) -> StagedRelation:
    """Build a StagedRelation whose statements name it.

    Args:
        statements_of: Given the relation's quoted temp-table name, its build
            statements.
        horizon: As StagedRelation.horizon.
        single_read: As StagedRelation.single_read.

    Returns:
        The relation, its name derived from the statements built for a placeholder name
        and then substituted (so the name does not depend on itself).
    """
    recipe = "\x00".join(statements_of(quote_identifier(_PLACEHOLDER_NAME)))
    digest = hashlib.sha256(recipe.encode("utf-8")).hexdigest()
    name = _STAGED_NAME_PREFIX + digest[:_NAME_HEX_DIGITS]
    return StagedRelation(
        name=name,
        statements=statements_of(quote_identifier(name)),
        horizon=horizon,
        single_read=single_read,
    )


def staged_reference(relation: StagedRelation) -> str:
    """`SELECT * FROM temp."<name>"` — the replacing SELECT a compile uses in
    place of the relation's recipe."""
    return f"SELECT * FROM temp.{quote_identifier(relation.name)}"


def _read_names(sql: str) -> tuple[str, ...]:
    """The staged names `sql` reads, first occurrence order, each once."""
    return tuple(
        dict.fromkeys(
            _STAGED_NAME_PREFIX + digits for digits in _STAGED_READ_RE.findall(sql)
        )
    )


def _drop(conn: "_duckdb.DuckDBPyConnection", name: str) -> None:
    """Drop one staged table from the connection, if it exists."""
    conn.execute(f"DROP TABLE IF EXISTS temp.{quote_identifier(name)}")


def _build(conn: "_duckdb.DuckDBPyConnection", relation: StagedRelation) -> None:
    """Run a relation's build statements in order; on failure or interrupt
    (KeyboardInterrupt included) leave no table, so the next read rebuilds it."""
    try:
        for statement in relation.statements:
            conn.execute(statement)
    except BaseException:
        _drop(conn, relation.name)
        raise


@dataclass
class StagingStore:
    """One connection's staged relations: those registered, and those built.

    registered: name -> relation, every relation registered on the connection.
    built: name -> relation, the relations whose temp table exists now.
    recency: horizons in least-to-most recently used order.

    Shared by every `Emit.with_sidecar` view of one emit; never closed by itself
    (its tables go with the connection).
    """

    registered: dict[str, StagedRelation] = field(default_factory=dict)
    built: dict[str, StagedRelation] = field(default_factory=dict)
    recency: list[int] = field(default_factory=list)

    def register(self, relations: "Iterable[StagedRelation]") -> None:
        """Make relations stageable; a name already registered is left as it is."""
        for relation in relations:
            self.registered.setdefault(relation.name, relation)

    @contextmanager
    def reading(
        self, conn: "_duckdb.DuckDBPyConnection", sql: str
    ) -> "Generator[None, None, None]":
        """Run the body with every registered relation `sql` reads built.

        Builds what is not built yet (evicting first, `_evict_for`), a relation's
        own reads before it (`_reads_of`), then runs the body; once the body has
        completed, drops each single-read relation `sql` read, unless `sql` is a
        DESCRIBE.

        Args:
            conn: The emit's connection.
            sql: The statement the body runs.

        Raises:
            duckdb.Error: A build statement fails (propagated; no partial table
                is left behind).
        """
        reads = self._reads_of(sql)
        try:
            self._prepare(conn, reads)
            yield
        finally:
            if _DESCRIBE_RE.match(sql) is None:
                for relation in reads:
                    if relation.single_read and relation.name in self.built:
                        _drop(conn, relation.name)
                        del self.built[relation.name]

    def _reads_of(self, sql: str) -> "list[StagedRelation]":
        """The registered relations `sql` reads, each once, each after every
        registered relation its own statements read (an event log's arms over a
        horizon's relations), so a build finds every table it reads."""
        ordered: dict[str, StagedRelation] = {}
        for name in _read_names(sql):
            if name in ordered or name not in self.registered:
                continue
            relation = self.registered[name]
            for read in self._reads_of("\n".join(relation.statements)):
                ordered.setdefault(read.name, read)
            ordered[name] = relation
        return list(ordered.values())

    def _prepare(
        self, conn: "_duckdb.DuckDBPyConnection", reads: "list[StagedRelation]"
    ) -> None:
        """Mark the read horizons most recently used, then build each unbuilt read."""
        reading = {r.horizon for r in reads if r.horizon is not None}
        self.recency = [h for h in self.recency if h not in reading] + [
            h for h in dict.fromkeys(r.horizon for r in reads) if h is not None
        ]
        for relation in reads:
            if relation.name in self.built:
                continue
            if relation.horizon is not None:
                self._evict_for(conn, relation.horizon, reading)
            _build(conn, relation)
            self.built[relation.name] = relation

    def _evict_for(
        self, conn: "_duckdb.DuckDBPyConnection", horizon: int, reading: "set[int]"
    ) -> None:
        """Drop least recently used horizons until `horizon` fits among those held.

        Never drops a horizon in `reading` (the running statement reads it), so a
        statement reading more horizons than are held keeps them all.
        """
        held = {r.horizon for r in self.built.values() if r.horizon is not None}
        evictable = [h for h in self.recency if h in held and h not in reading]
        while len(held | {horizon}) > _HELD_HORIZONS and evictable:
            oldest = evictable.pop(0)
            for name in [n for n, r in self.built.items() if r.horizon == oldest]:
                _drop(conn, name)
                del self.built[name]
            held.discard(oldest)
            self.recency.remove(oldest)

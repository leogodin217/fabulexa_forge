"""Staged relations: relations forge materializes on the emit's own connection.

A staged relation is a temporary table on the emit's connection, built from its
recipe the first time a statement reads it, so every later statement reads the table
instead of re-deriving the recipe inline. `StagedRelation` names one; `StagingStore`
is the per-connection lifecycle `Emit` runs every `query` and `query_typed`
statement under (`Emit.register_staged`): build on first read (a relation's own
staged reads first; an author's query under `author_setting`), the two most recently
used horizons held (registering or reading a horizon's relations uses it; a
registration evicts beyond them), a horizon's registrations forgotten with its
tables when it is evicted, a single-read relation dropped and forgotten once the
statement that read it has completed (a probe or a DESCRIBE reads without
consuming), a relation with neither horizon nor single read kept as long as the
connection (it is the same at every moment), so what is registered and built is
bounded by the held horizons, never by the number of asks. A statement naming a
relation that is not registered is refused before it runs: whoever holds compiled
SQL past its registration registers its relations again first (a compiled spec
carries them, `QuerySpec.staged`). A batched cursor is its own connection and cannot
see these tables (`Emit.query_batches` refuses).
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.reader.errors import RunDatabaseError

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
    horizon: The moment the relation is built for: the truncation position T of a
        truncated-tape relation, or of a table stored whole at it; None for a
        relation with no horizon (the event log, a calendar stored whole).
    single_read: True when the relation is dropped after the first statement that reads
        it completes (the event log: read once, then its memory returned); False
        for a relation kept until its horizon is evicted or, without one, until the
        connection closes.
    author_query: True when its statements hold an author's query: they run under
        `author_setting`, on one thread and with the bundle's tables out of reach.
        What they read is built before, under the connection's own setting.
    """

    name: str
    statements: tuple[str, ...]
    horizon: int | None
    single_read: bool
    author_query: bool


def staged_relation(
    statements_of: "Callable[[str], tuple[str, ...]]",
    horizon: int | None,
    single_read: bool,
    author_query: bool = False,
) -> StagedRelation:
    """Build a StagedRelation whose statements name it.

    Args:
        statements_of: Given the relation's quoted temp-table name, its build
            statements.
        horizon: As StagedRelation.horizon.
        single_read: As StagedRelation.single_read.
        author_query: As StagedRelation.author_query.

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
        author_query=author_query,
    )


def create_temp_table_from(select: str, quoted_name: str) -> tuple[str, ...]:
    """The one statement staging `select` as the temp table `quoted_name`
    (`CREATE TEMP TABLE <quoted_name> AS <select>`): `staged_relation`'s
    `statements_of`, given `select` (`functools.partial`)."""
    return (f"CREATE TEMP TABLE {quoted_name} AS {select}",)


def staged_reference(relation: StagedRelation) -> str:
    """`SELECT * FROM temp."<name>"` — the replacing SELECT a compile uses in
    place of the relation's recipe."""
    return f"SELECT * FROM temp.{quote_identifier(relation.name)}"


def relations_read(
    relations: "Iterable[StagedRelation]", sqls: "Iterable[str]"
) -> tuple[StagedRelation, ...]:
    """The relations of `relations` some statement of `sqls` names, in `relations`
    order."""
    names = {name for sql in sqls for name in _read_names(sql)}
    return tuple(relation for relation in relations if relation.name in names)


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


_OWN_PATH = ""
"""DuckDB's own search path, the database that was opened. Forge sets no other, so it is
not read from the connection: an author's query puts it back even where an interrupt has
left `temp`."""


@contextmanager
def _set(
    conn: "_duckdb.DuckDBPyConnection", name: str, value: object, before: object
) -> "Generator[None, None, None]":
    """Run the body with one setting of the connection at `value`, then at `before`
    again, also after a failure or an interrupt. An interrupt may hit the putting back
    itself, so that is tried twice."""
    put_back = f"SET {name} = '{before}'"
    try:
        conn.execute(f"SET {name} = '{value}'")
        yield
    finally:
        try:
            conn.execute(put_back)
        except BaseException:
            conn.execute(put_back)
            raise


@contextmanager
def author_setting(
    conn: "_duckdb.DuckDBPyConnection",
) -> "Generator[None, None, None]":
    """Run the body, a statement that holds an author's query, as every such one runs:

    - on one thread, since a sum of floating-point values depends on the order of
      adding, which several threads leave open;
    - with `temp` as the search path, so that a bundle's table named in it, plainly or
      as `main.<name>`, does not exist, whatever forge made of the text. A name with
      the database in front, and DuckDB's own lists, are still found.

    Each of the two is put back by itself (`_set`): what goes wrong with one does not
    leave the other. What the statement reads has to be there already, since a recipe
    over the bundle finds nothing in here.
    """
    row = conn.execute("SELECT current_setting('threads')").fetchone()
    (threads,) = cast(tuple[int], row)
    with (
        _set(conn, "threads", 1, threads),
        _set(conn, "search_path", "temp", _OWN_PATH),
    ):
        yield


def _build(conn: "_duckdb.DuckDBPyConnection", relation: StagedRelation) -> None:
    """Run a relation's build statements in order (an author's query under
    `author_setting`); on failure or interrupt (KeyboardInterrupt included) leave no
    table, so the next read rebuilds it."""
    try:
        with author_setting(conn) if relation.author_query else nullcontext():
            for statement in relation.statements:
                conn.execute(statement)
    except BaseException:
        _drop(conn, relation.name)
        raise


@dataclass
class StagingStore:
    """One connection's staged relations: those registered, and those built.

    registered: name -> relation, every relation stageable on the connection now.
    built: name -> relation, the relations whose temp table exists now; every one
        registered.
    recency: the held horizons (those with a registered relation), least to most
        recently used.

    A horizon is used when one of its relations is registered or read. A
    registration holds at most `_HELD_HORIZONS` horizons besides every one it
    names, evicting the least recently used others; a read evicts nothing (it reads
    registered relations only), so no statement loses a horizon it reads. Evicting
    a horizon drops its built tables and forgets its registrations, and every
    registered relation whose statements read a forgotten one. A single-read
    relation is dropped and forgotten once the statement that read it completes (a
    probe or a DESCRIBE keeps it, `reading`). So `registered`, `built` and
    `recency` stay bounded by the held horizons (and what one registration names),
    whatever the number of asks. A statement naming a staged relation not
    registered is refused before it runs (`reading`): SQL held past its horizon's
    eviction, or past its single-read relation's read, has its relations
    registered again first (a held spec: by running it, `QuerySpec.staged`).

    Shared by every `Emit.with_sidecar` view of one emit; never closed by itself
    (its tables go with the connection).
    """

    registered: dict[str, StagedRelation] = field(default_factory=dict)
    built: dict[str, StagedRelation] = field(default_factory=dict)
    recency: list[int] = field(default_factory=list)

    def register(
        self,
        conn: "_duckdb.DuckDBPyConnection",
        relations: "Iterable[StagedRelation]",
    ) -> None:
        """Make relations stageable, their horizons the most recently used.

        A name already registered is left as it is. Then evicts the least
        recently used other horizons beyond `_HELD_HORIZONS` (`_hold`): every
        horizon `relations` names is kept, however many.

        Args:
            conn: The emit's connection (an evicted horizon's tables are dropped).
            relations: The relations to register.
        """
        batch = list(relations)
        for relation in batch:
            self.registered.setdefault(relation.name, relation)
        self._hold(conn, [r.horizon for r in batch if r.horizon is not None])

    @contextmanager
    def reading(
        self, conn: "_duckdb.DuckDBPyConnection", sql: str, consumes: bool
    ) -> "Generator[None, None, None]":
        """Run the body with every relation `sql` reads built.

        Refuses `sql` when it, or a registered relation it reads, names a staged
        relation not registered. Otherwise marks the read horizons most recently
        used (evicting nothing), builds what is not built yet, a relation's own
        reads before it (`_reads_of`), then runs the body; once the body has
        completed, drops and forgets each single-read relation `sql` read, when
        `sql` consumes what it reads: `consumes` and not a DESCRIBE.

        Args:
            conn: The emit's connection.
            sql: The statement the body runs.
            consumes: False for a probe (`Emit.probe`): its single-read
                relations are built and kept for the statement that reads them.

        Raises:
            RunDatabaseError: `sql` reads a staged relation not registered, before
                anything is built or run.
            duckdb.Error: A build statement fails (propagated; no partial table
                is left behind).
        """
        reads = self._reads_of(sql)
        self._use([r.horizon for r in reads if r.horizon is not None])
        try:
            for relation in reads:
                if relation.name not in self.built:
                    _build(conn, relation)
                    self.built[relation.name] = relation
            yield
        finally:
            if consumes and _DESCRIBE_RE.match(sql) is None:
                for relation in reads:
                    if relation.single_read and relation.name in self.built:
                        _drop(conn, relation.name)
                        del self.built[relation.name]
                        del self.registered[relation.name]

    def drop_built(self, conn: "_duckdb.DuckDBPyConnection") -> None:
        """Drop every built table, keeping what is registered: the next read of a
        relation builds it again.

        Args:
            conn: The emit's connection.
        """
        for name in self.built:
            _drop(conn, name)
        self.built.clear()

    def _reads_of(self, sql: str) -> "list[StagedRelation]":
        """The registered relations `sql` reads, each once, each after every
        registered relation its own statements read (an event log's arms over a
        horizon's relations), so a build finds every table it reads.

        Raises:
            RunDatabaseError: `sql`, or a relation it reads, names a staged
                relation not registered.
        """
        ordered: dict[str, StagedRelation] = {}
        for name in _read_names(sql):
            if name in ordered:
                continue
            if name not in self.registered:
                raise RunDatabaseError(
                    f"reads staged relation {name}, which is not registered on this"
                    " emit: its horizon was evicted or it was read once already; run"
                    " the spec it came from again (which registers it) or register it"
                    " first"
                )
            relation = self.registered[name]
            for read in self._reads_of("\n".join(relation.statements)):
                ordered.setdefault(read.name, read)
            ordered[name] = relation
        return list(ordered.values())

    def _use(self, using: "list[int]") -> None:
        """Make the `using` horizons the most recently used, in `using` order."""
        kept = set(using)
        self.recency = [h for h in self.recency if h not in kept] + list(
            dict.fromkeys(using)
        )

    def _hold(self, conn: "_duckdb.DuckDBPyConnection", using: "list[int]") -> None:
        """Use the `using` horizons (`_use`), then evict the least recently used
        others until at most `_HELD_HORIZONS` are held.

        Never evicts a horizon in `using`, so a registration naming more
        horizons than are held keeps them all.
        """
        self._use(using)
        kept = set(using)
        while len(self.recency) > _HELD_HORIZONS and self.recency[0] not in kept:
            self._forget(conn, self.recency.pop(0))

    def _forget(self, conn: "_duckdb.DuckDBPyConnection", horizon: int) -> None:
        """Drop and unregister every relation of `horizon`, then every registered
        relation whose statements read a relation so forgotten."""
        gone = {n for n, r in self.registered.items() if r.horizon == horizon}
        while gone:
            for name in gone:
                if name in self.built:
                    _drop(conn, name)
                    del self.built[name]
                del self.registered[name]
            gone = {
                n
                for n, r in self.registered.items()
                if not gone.isdisjoint(_read_names("\n".join(r.statements)))
            }

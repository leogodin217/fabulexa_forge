"""Tables made by an author's query over the finished tables of the same export.

`read_query_tables` takes what the config says of them, in the order in which they
can be made; `compile_query_tables` turns them into compiled tables like any other,
beside the calendar and the supplements. It knows compiled tables by name and
nothing of grains, windows or tapes: whoever calls it hands it each table a query
reads or links to, whole at the moment exported. `plan_query_tables` is its first
half, all that shows without a row, from the columns of those tables
(`table_columns`): a playback runs it when it is opened, and an export before any of
them is built.

A query sees the finished tables under their published names only while it runs, as
a `WITH` in front of it, so none of them ever hides a table of the bundle. Its
answer is a staged relation of that moment, which the checks, later queries and the
writer read; the query runs once. While DuckDB describes or runs an author's text, it is
on one thread and the bundle is out of its reach (`reader.staging.author_setting`).
What the columns show is refused before any query runs, what the rows show before
anything is written. On a bundle `corrupt` marked most of it is a notice instead
(`_noticed`); see query-tables.md § On a corrupted bundle.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Literal, NoReturn

from fabulexa_forge._sql import (
    case_note,
    catalog_key,
    empty_relation_sql,
    first_alike,
    is_numeric_type,
    quote_identifier,
)
from fabulexa_forge.config.models import SQL_IDENTIFIER_RE
from fabulexa_forge.errors import ExportError, QueryTableRefused
from fabulexa_forge.exporters.query_spec import (
    ColumnReference,
    QuerySpec,
    TableShape,
    register_spec_staging,
)
from fabulexa_forge.exporters.reserved_names import (
    is_reserved_column_name,
    is_reserved_table_name,
)
from fabulexa_forge.notices import (
    QUERY_TABLE_ENTRY_DROPPED,
    QUERY_TABLE_KEY_DUPLICATE,
    QUERY_TABLE_LEFT_OUT,
    QUERY_TABLE_LINK_BROKEN,
    Notice,
)
from fabulexa_forge.reader.carriage import survives_arrow
from fabulexa_forge.reader.errors import RunDatabaseError, SidecarStructureError
from fabulexa_forge.reader.staging import (
    create_temp_table_from,
    staged_reference,
    staged_relation,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Iterable, Mapping, Sequence

    from fabulexa_forge.config.models import ExportConfig, QueryTableDecl
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.query_text import QueryText
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.staging import StagedRelation

_MOMENT_TYPE_RE = re.compile(r"DATE|TIMESTAMP(_S|_MS|_NS)?")
"""The types that name a day or a time of a day without a zone, as DuckDB reports
them. A `TIMESTAMP WITH TIME ZONE` equals such a value in one reader's zone and not
in another's."""

_WRITTEN = "the table is written all the same, since the bundle is corrupted"
"""What a notice says becomes of a table whose rows are not what it declares."""

_TRY_HINT = (
    "\nThis bundle is corrupted: TRY(…) directly around the cast or function that fails"
    " on a damaged value makes it a missing one, as in sum(TRY(CAST(x AS BIGINT)))"
)
"""What a refusal for a value adds on a marked bundle. Around the sum it fails again."""

_SEVERAL_ROWS = "More than one row returned by a subquery"
"""How DuckDB's message begins where a subquery that stands for a value finds several
rows. DuckDB takes no TRY around a subquery, and the setting that it advises would
give any of the rows."""

_JOIN_HINT = (
    "\nRead them with a JOIN instead of the subquery: it takes every row it finds"
)
"""What the refusal for such a subquery says in place of DuckDB's advice."""

_EXTENSION_RE = re.compile(
    r'Catalog Error: (Type|\w+ Function) with name "(.+?)" is not in the catalog,'
    r" but it exists in the (\w+) extension"
)
"""How DuckDB's message begins for a type or function of an extension. It goes on to
advise its installation, which forge does not allow (`_sql.NO_EXTENSIONS`)."""

_QUOTED_LINE_RE = re.compile(r"^LINE (\d+): (.*\n)( *\^)", re.MULTILINE)
"""The line DuckDB quotes at the end of a message, and the mark under it."""


@dataclass(frozen=True)
class QuerySource:
    """What a query table is made of: the author's `sql` as written, and the
    `tables` of the export it reads, by their output names; empty for a query
    that reads none."""

    sql: str
    tables: tuple[str, ...]


@dataclass(frozen=True)
class QueryTable:
    """One declared query table, its text read and its links' tables found."""

    decl: "QueryTableDecl"
    text: "QueryText"
    links: "Mapping[str, tuple[str, str]]"
    """The declaration's `references`: result column -> (table, column), the table
    spelled as the export spells it, the columns as the author wrote them."""

    @property
    def needs(self) -> set[str]:
        """The tables it reads or links to."""
        return {*self.text.reads, *(table for table, _ in self.links.values())}


def read_query_tables(config: "ExportConfig") -> tuple[QueryTable, ...]:
    """The config's query tables in the order in which they can be made, each after
    those it reads.

    Args:
        config: The validated export config (mode='dimensional').

    Returns:
        One entry per query table; empty when the config declares none.

    Raises:
        ExportError: A name is a bookkeeping table's.
        QueryTableRefused: A link names a table the export does not have.
    """
    declarations = {decl.name: decl for decl in config.query_tables or []}
    for name in declarations:
        if is_reserved_table_name(name):
            raise ExportError(
                f"query table '{name}' collides with a reserved bookkeeping table name"
            )
    finished = config.table_names()
    return tuple(
        QueryTable(declarations[name], text, _links(declarations[name], finished))
        for name, text in config.query_texts().items()
    )


def links_as_text(sql_type: str, target_type: str) -> bool:
    """Whether a query table's link between columns of these types is compared as
    text, by forge when it counts and by the README's reader when they join.

    Two numbers, or two of a day and a time without a zone, are compared as DuckDB's
    own `=` does. Between other types it can fail on a value, or, where only one side
    has a zone, find other rows in another reader's zone.

    Args:
        sql_type: The linking column's DuckDB type.
        target_type: The target column's.

    Returns:
        True if both sides have to be cast to text first.
    """
    both = (sql_type, target_type)
    return not (
        sql_type == target_type
        or all(map(is_numeric_type, both))
        or all(map(_MOMENT_TYPE_RE.fullmatch, both))
    )


def with_needed(
    queries: "Sequence[QueryTable]", names: "Collection[str]"
) -> list[QueryTable]:
    """The query tables among `names` and every other one those read or link to.

    Args:
        queries: All of them, in the order in which they can be made.
        names: Output names; those of other tables are passed over.

    Returns:
        The needed ones, in the same order.
    """
    by_name = {query.decl.name: query for query in queries}
    needed: set[str] = set()
    waiting = [name for name in names if name in by_name]
    while waiting:
        name = waiting.pop()
        if name not in needed:
            needed.add(name)
            waiting += [n for n in by_name[name].needs if n in by_name]
    return [query for query in queries if query.decl.name in needed]


def read_beside(queries: "Sequence[QueryTable]", table: str) -> dict[str, str]:
    """What is read by a query that reads `table` as well, each of the two directly or
    by way of other query tables: there a join of the two may lose rows.

    Args:
        queries: The query tables to make, each after those it reads.
        table: An output name.

    Returns:
        Each such name, `table` and query tables among them -> the first query table
        in `queries` that reads both.
    """
    behind: dict[str, set[str]] = {}
    found: dict[str, str] = {}
    for query in queries:
        reads = query.text.reads
        names = {*reads}.union(*(behind.get(name, ()) for name in reads))
        behind[query.decl.name] = names
        if table in names:
            for name in names:
                found.setdefault(name, query.decl.name)
    return found


@dataclass(frozen=True)
class QueryPlan:
    """The query tables an export will have, before a query has run."""

    tables: tuple[tuple[QueryTable, QuerySpec], ...]
    """Each with its compiled table but for the rows, in the order in which they can
    be made. On a marked bundle those left out are not here."""
    columns: "Mapping[str, Sequence[tuple[str, str]]]"
    """These tables' and every other described one's columns and types, by name."""

    @property
    def queries(self) -> tuple[QueryTable, ...]:
        """The query tables alone."""
        return tuple(query for query, _ in self.tables)


def table_columns(
    emit: "Emit", select: str, staged: "Iterable[StagedRelation]"
) -> list[tuple[str, str]]:
    """A compiled table's columns, as `plan_query_tables` wants them. DuckDB describes
    the SELECT without running it, but the staged relations it reads have to be there:
    they are registered immediately before, whatever was asked in between, and built
    if they are not yet.

    Args:
        emit: The open emit whose session describes it.
        select: The table as one SELECT (`one_select` of its parts).
        staged: What that reads (`QuerySpec.staged`); empty for one that reads the
            bundle itself.

    Returns:
        Each column's name and DuckDB type, in order.

    Raises:
        RunDatabaseError: DuckDB cannot describe the SELECT, or build what it reads.
    """
    emit.register_staged(staged)
    return _described(emit.probe(f"DESCRIBE {select}", ()))


def plan_query_tables(
    emit: "Emit",
    queries: "Sequence[QueryTable]",
    finished: "Mapping[str, Sequence[tuple[str, str]]]",
    write_mode: Literal["create", "replace"],
    notice_sink: "NoticeSink",
) -> QueryPlan:
    """Everything about the query tables but their rows: each query is checked by its
    columns alone, over empty tables of the right types. No query runs, and no table
    is read or built.

    On a bundle `corrupt` marked, a query whose columns show a mistake is left out
    with a notice, and so is every one that reads it; an entry of `descriptions` or
    `references` that points nowhere is dropped with one. None of it depends on a row,
    so it is the same at every moment.

    Args:
        emit: The open emit whose session describes them.
        queries: The query tables to make, each after those it reads, with every one
            that another reads or links to.
        finished: The columns and types of every other table they read or link to
            (`table_columns`); without those that a marked bundle omits.
        write_mode: 'create' for a full export, 'replace' for a windowed one: a row
            of a query's answer can go, so a day's changes are never enough.
        notice_sink: Receiver for the notices.

    Returns:
        The plan.

    Raises:
        QueryTableRefused: On an unmarked bundle, DuckDB refuses a query, or its
            columns show a mistake.
    """
    columns = dict(finished)
    kept: list[QueryTable] = []
    for query in queries:
        with _noticed(
            emit,
            notice_sink,
            QUERY_TABLE_LEFT_OUT,
            "the table is left out of this corrupted bundle's export",
        ):
            columns[query.decl.name] = _result_columns(emit, query, columns)
            kept.append(query)
    return QueryPlan(
        tuple(
            (query, _documented(emit, query, columns, write_mode, notice_sink))
            for query in kept
        ),
        columns,
    )


def compile_query_tables(
    emit: "Emit",
    plan: QueryPlan,
    finished: "Mapping[str, QuerySpec]",
    notice_sink: "NoticeSink",
) -> dict[str, QuerySpec]:
    """Make the query tables of one moment: each query runs, in order, and its key is
    counted; then the links.

    On a bundle `corrupt` marked, a key that repeats and a link that leads nowhere are
    notices, and the table is written: nothing is reconciled by its key, so it is right
    all the same. A value that a query cannot take is refused there too; to leave the
    table out would leave yesterday's standing in a drip.

    Args:
        emit: The open emit whose session runs the queries.
        plan: The query tables, checked by their columns (`plan_query_tables`).
        finished: Every other table they read or link to, whole at the moment.
        notice_sink: Receiver for the notices.

    Returns:
        Output name -> compiled table, in the plan's order.

    Raises:
        QueryTableRefused: A query fails on a value; or, on an unmarked bundle, a key
            repeats or a link has values without a row.
        RunDatabaseError: A table of `finished` that one of them reads or links to
            cannot be built, for a damaged date say: that table's failure, by its
            name, whoever needs it. Or DuckDB runs out of memory or disk.
    """
    register_spec_staging(emit, finished.values())
    needed = {
        name
        for query, spec in plan.tables
        for name in (*query.text.reads, *(r.table for (r,) in spec.references.values()))
    }
    for name, spec in finished.items():
        if name in needed:
            _build(emit, spec)
    tables = dict(finished)
    for query, spec in plan.tables:
        tables[spec.table_name] = _made(
            emit, query, spec, tables, plan.columns[spec.table_name], notice_sink
        )
    made = {spec.table_name: tables[spec.table_name] for _, spec in plan.tables}
    for spec in made.values():
        for column, (reference,) in spec.references.items():
            with _noticed(emit, notice_sink, QUERY_TABLE_LINK_BROKEN, _WRITTEN):
                _check_link(
                    emit, spec, column, reference, tables[reference.table], plan.columns
                )
    return made


def _refuse(name: str, reason: str) -> NoReturn:
    """Refuse the query table `name`.

    Raises:
        QueryTableRefused: Always.
    """
    raise QueryTableRefused(f"query table '{name}': {reason}")


@contextmanager
def _noticed(
    emit: "Emit", notice_sink: "NoticeSink", code: str, result: str
) -> "Generator[None, None, None]":
    """On a bundle `corrupt` marked, make a refusal of the body one notice, the first
    line of its message and `result`; the body ends there. On any other bundle the
    refusal stands.

    Raises:
        QueryTableRefused: The body's, on an unmarked bundle.
    """
    try:
        yield
    except QueryTableRefused as refused:
        if not emit.sidecar.forge_corruption:
            raise
        first_line, _, _ = str(refused).partition("\n")
        notice_sink(Notice(code, f"{first_line.rstrip('.!')}; {result}"))


def _found(written: str, names: "Iterable[str]") -> str | None:
    """`written` as `names`, no two of them alike, spell it: upper and lower case are
    the same, as to DuckDB. None if there is none."""
    key = catalog_key(written)
    return next((name for name in names if catalog_key(name) == key), None)


def _links(
    decl: "QueryTableDecl", finished: "Sequence[str]"
) -> dict[str, tuple[str, str]]:
    """The declaration's links, their tables found (`QueryTable.links`).

    Raises:
        QueryTableRefused: A link names a table the export does not have.
    """
    links: dict[str, tuple[str, str]] = {}
    for column, target in (decl.references or {}).items():
        written, target_column = target.split(".")
        table = _found(written, finished)
        if table is None:
            _refuse(
                decl.name,
                f"references: '{column}' links to '{target}', and this export has no"
                f" table '{written}'; it has {', '.join(finished)}",
            )
        links[column] = (table, target_column)
    return links


def _described(answer: "Iterable[tuple[object, ...]]") -> list[tuple[str, str]]:
    """The (name, DuckDB type) of each column in a DESCRIBE's answer."""
    return [(str(row[0]), str(row[1])) for row in answer]


def _over(names: "Iterable[str]", relation_of: "Mapping[str, str]") -> str:
    """The `WITH` that gives a query its tables under their published names, on one
    line, so that the author's first line is always the second; empty for none."""
    tables = ", ".join(
        f"{quote_identifier(name)} AS ({relation_of[name]})" for name in names
    )
    return f"WITH {tables} " if tables else ""


def _build(emit: "Emit", spec: QuerySpec) -> None:
    """Store a finished table's rows now, before a query or a count of links reads
    them: what fails here is the table's own, and no query's.

    Raises:
        RunDatabaseError: The table cannot be built; it names the table.
    """
    try:
        emit.probe(f"SELECT 1 FROM ({spec.sql}) LIMIT 0", ())
    except RunDatabaseError as exc:
        raise RunDatabaseError(f"table '{spec.table_name}': {exc}") from exc.__cause__


@contextmanager
def _author_mistakes(
    name: str, link: str | None = None, hint: str = ""
) -> "Generator[None, None, None]":
    """Refuse the query table `name` for whatever DuckDB finds wrong in the body,
    which runs nothing but its query, or the count of `link`, over tables that are
    there already (`_build`). `hint` ends the refusal of a query, unless a subquery
    found several rows, which has its own, or the query needs an extension.

    Raises:
        QueryTableRefused: DuckDB refuses the query or fails on a value; its message,
            on the lines of the author's text, or for a link without the line, which
            is forge's. For what needs an extension the message is forge's own.
        RunDatabaseError: Memory or disk ran out, which may not be the query's
            mistake; it names the table all the same.
    """
    import duckdb

    try:
        yield
    except RunDatabaseError as exc:
        cause = exc.__cause__
        if not isinstance(cause, duckdb.Error):
            raise
        if isinstance(cause, (duckdb.OutOfMemoryException, duckdb.IOException)):
            raise RunDatabaseError(f"query table '{name}': {exc}") from cause
        if link is None:
            message = _QUOTED_LINE_RE.sub(_on_author_line, str(cause))
            if needed := _EXTENSION_RE.match(message):
                message, hint = _needs_extension(*needed.groups()), ""
            elif _SEVERAL_ROWS in message:
                message, hint = message.partition("\n")[0], _JOIN_HINT
            message += hint
        else:
            message = f"{link} cannot be compared: {str(cause).partition(chr(10))[0]}"
        raise QueryTableRefused(f"query table '{name}': {message}") from exc


def _needs_extension(kind: str, name: str, extension: str) -> str:
    """The refusal of a query for a type or function of a DuckDB extension, on one
    line. The advice is for a type alone: there is no text in a function's place."""
    what, instead = (
        (f"the type {name}", "; keep the value as text")
        if kind == "Type"
        else (f"the function {name}()", "")
    )
    return (
        f"{what} belongs to DuckDB's extension '{extension}', and a query can use only"
        f" what DuckDB has built in{instead}"
    )


def _on_author_line(quoted: "re.Match[str]") -> str:
    """The quoted line with its number in the author's text, one less than in the
    statement (`_over`), and the mark still under the same character."""
    number, line, mark = quoted.groups()
    own = str(int(number) - 1)
    return f"LINE {own}: {line}{mark[len(number) - len(own) :]}"


def _result_columns(
    emit: "Emit",
    query: QueryTable,
    columns: "Mapping[str, Sequence[tuple[str, str]]]",
) -> list[tuple[str, str]]:
    """A query's result columns, found without running it, the key among them.

    The query stands in a `UNION ALL` with itself: there its columns keep their
    names, where a subquery would number two of the same name.

    Raises:
        QueryTableRefused: A marked bundle's export lacks a table the query reads
            (DuckDB is not asked: it would find a table of the bundle under that
            name); DuckDB refuses the query; a column's name or type cannot be
            exported; or `key` names a column that does not exist, or one twice.
    """
    name, select = query.decl.name, query.text.select
    for read in query.text.reads:
        if read not in columns:
            _refuse(name, f"it reads '{read}', which this export does not have")
    empty = {read: empty_relation_sql(columns[read]) for read in query.text.reads}
    with _author_mistakes(name):
        found = _described(
            emit.probe_author_query(
                f"DESCRIBE {_over(empty, empty)}(\n{select})"
                f" UNION ALL SELECT * FROM (\n{select})"
            )
        )
    for column, sql_type in found:
        if not SQL_IDENTIFIER_RE.fullmatch(column):
            _refuse(
                name,
                f"result column '{column}' has no usable name; name it with AS"
                " (letters, digits and underscores, not starting with a digit)",
            )
        if is_reserved_column_name(column):
            _refuse(
                name,
                f"result column '{column}' has a reserved name; give it another one"
                " with AS",
            )
        try:
            survives_arrow(sql_type)
        except SidecarStructureError:
            _refuse(
                name,
                f"result column '{column}' is a {sql_type}, which cannot be exported;"
                " cast it to another type",
            )
    alike = first_alike(column for column, _ in found)
    if alike is not None:
        first, second = alike
        both = f"'{first}'" if first == second else f"'{first}' and '{second}'"
        _refuse(
            name,
            f"two result columns are named {both}{case_note(first, second)}; rename one"
            " with AS, or leave it out: SELECT a.*, b.* EXCLUDE (…)",
        )
    named: list[str] = []
    for column in query.decl.key:
        named.append(_spelled(query.decl, "key", column, found, named))
    return found


def _spelled(
    decl: "QueryTableDecl",
    entry: str,
    written: str,
    columns: "Sequence[tuple[str, str]]",
    named: "Collection[str]",
) -> str:
    """The result column that a setting names as `written`, as the query spells it.

    Args:
        decl: The query table's declaration.
        entry: The setting: `key`, `descriptions` or `references`.
        written: The name in it.
        columns: The result's columns and types.
        named: The columns that `entry` has named so far.

    Raises:
        QueryTableRefused: The result has no such column, or `entry` named it before.
    """
    own = [column for column, _ in columns]
    column = _found(written, own)
    if column is None:
        _refuse(
            decl.name,
            f"{entry}: the query's result has no column '{written}'; it has"
            f" {', '.join(own)}",
        )
    if column in named:
        _refuse(decl.name, f"{entry}: names column '{column}' twice")
    return column


def _documented(
    emit: "Emit",
    query: QueryTable,
    columns: "Mapping[str, Sequence[tuple[str, str]]]",
    write_mode: Literal["create", "replace"],
    notice_sink: "NoticeSink",
) -> QuerySpec:
    """The compiled table but for its rows: what the author says of its columns, each
    name spelled as the export spells it. An entry that points nowhere is dropped with
    a notice on a marked bundle.

    Raises:
        QueryTableRefused: On an unmarked bundle, `descriptions` or `references` names
            a column that does not exist, or one column twice.
    """
    decl = query.decl
    own = columns[decl.name]
    dropping = partial(
        _noticed,
        emit,
        notice_sink,
        QUERY_TABLE_ENTRY_DROPPED,
        "the entry is dropped, since the bundle is corrupted",
    )
    descriptions: dict[str, str] = {}
    for written, text in (decl.descriptions or {}).items():
        with dropping():
            column = _spelled(decl, "descriptions", written, own, descriptions)
            descriptions[column] = text
    references: dict[str, tuple[ColumnReference, ...]] = {}
    for written, (table, target) in query.links.items():
        with dropping():
            column = _spelled(decl, "references", written, own, references)
            references[column] = (_target(decl, written, table, target, columns),)
    return QuerySpec(
        table_name=decl.name,
        parts=(),
        write_mode=write_mode,
        shape=TableShape(form="query_table", start=None, end=None, selected=False),
        author_descriptions=descriptions,
        author_table_description=decl.description,
        references=references,
        query=QuerySource(sql=decl.query, tables=query.text.reads),
    )


def _target(
    decl: "QueryTableDecl",
    written: str,
    table: str,
    target: str,
    columns: "Mapping[str, Sequence[tuple[str, str]]]",
) -> ColumnReference:
    """Where the link of the column `written` leads.

    Raises:
        QueryTableRefused: The export lacks the table, which only a marked bundle's
            can, or the table has no such column.
    """
    link = f"references: '{written}' links to '{table}.{target}'"
    if table not in columns:
        _refuse(decl.name, f"{link}, and this export does not have '{table}'")
    there = [column for column, _ in columns[table]]
    column = _found(target, there)
    if column is None:
        _refuse(
            decl.name,
            f"{link}, and '{table}' has no column '{target}'; it has"
            f" {', '.join(there)}",
        )
    return ColumnReference(table=table, column=column, when=None, partial=False)


def _made(
    emit: "Emit",
    query: QueryTable,
    unmade: QuerySpec,
    tables: "Mapping[str, QuerySpec]",
    columns: "Sequence[tuple[str, str]]",
    notice_sink: "NoticeSink",
) -> QuerySpec:
    """Run a query and keep its answer.

    The rows stand as the query orders them, or by the key where it ends in no
    order; on a marked bundle, where a key may repeat, then by all other columns. The
    answer belongs to the moment of the tables it reads; over tables that are the same
    at every moment it does too.

    Args:
        emit: The open emit.
        query: The query table.
        unmade: Its compiled table but for the rows.
        tables: Every table it reads, stored, the query tables before it included.
        columns: Its result's columns and types.
        notice_sink: Receiver for the notice of a key that repeats.

    Returns:
        `unmade` over the stored answer.

    Raises:
        QueryTableRefused: The query fails on a value, or on an unmarked bundle its
            key repeats.
    """
    name, text = query.decl.name, query.text
    key = ", ".join(map(quote_identifier, query.decl.key))
    marked = bool(emit.sidecar.forge_corruption)
    order = "" if text.ordered else f" ORDER BY {key}"
    if order and marked:
        order += "".join(f", {quote_identifier(column)}" for column, _ in columns)
    read = tuple(
        dict.fromkeys(relation for n in text.reads for relation in tables[n].staged)
    )
    prefix = _over(text.reads, {n: tables[n].sql for n in text.reads})
    answer = staged_relation(
        partial(
            create_temp_table_from,
            f"{prefix}SELECT * FROM (\n{text.select}){order}",
        ),
        # There is one horizon at most: all it reads was stored at one moment
        # (`WholeTables`), or is the same at every moment and has none.
        next((r.horizon for r in read if r.horizon is not None), None),
        single_read=False,
        author_query=True,
    )
    made = replace(unmade, parts=(staged_reference(answer),), staged=(*read, answer))
    register_spec_staging(emit, (made,))
    values = ", ".join(
        f"CAST({quote_identifier(column)} AS VARCHAR)" for column in query.decl.key
    )
    with _author_mistakes(name, hint=_TRY_HINT if marked else ""):
        repeated = emit.probe(
            f"SELECT count(*) OVER (), {values} FROM ({made.sql})"
            f" GROUP BY {key} HAVING count(*) > 1 ORDER BY ALL LIMIT 1",
            (),
        )
    with _noticed(emit, notice_sink, QUERY_TABLE_KEY_DUPLICATE, _WRITTEN):
        if repeated:
            count, *example = repeated[0]
            shown = ", ".join("NULL" if v is None else repr(v) for v in example)
            _refuse(
                name,
                f"key ({', '.join(query.decl.key)}) does not name one row: {count}"
                f" value(s) repeat, such as ({shown})",
            )
    return made


def _check_link(
    emit: "Emit",
    spec: QuerySpec,
    column: str,
    reference: ColumnReference,
    target: QuerySpec,
    columns: "Mapping[str, Sequence[tuple[str, str]]]",
) -> None:
    """Refuse a link with values that have no row in its target, a missing value
    aside. Whether they are compared as text is `links_as_text`'s to say, as it is in
    the README. How many rows a value finds is not looked at.

    Args:
        emit: The open emit.
        spec: The query table, made.
        column: Its linking column.
        reference: Where the link leads.
        target: That table, whole at the moment.
        columns: Every table's columns and types.

    Raises:
        QueryTableRefused: Such a value; the message counts them, and where they were
            compared as text names both types. Or DuckDB cannot compare the two
            columns.
    """
    assert reference.column is not None
    register_spec_staging(emit, (spec, target))
    value, there = quote_identifier(column), quote_identifier(reference.column)
    types = (
        dict(columns[spec.table_name])[column],
        dict(columns[reference.table])[reference.column],
    )
    as_text = links_as_text(*types)
    if as_text:
        value, there = f"CAST({value} AS VARCHAR)", f"CAST({there} AS VARCHAR)"
    link = f"references: '{column}' links to '{reference.table}.{reference.column}'"
    with _author_mistakes(spec.table_name, f"{link}, but they"):
        lost = emit.probe(
            "SELECT count(*) OVER (), CAST(v AS VARCHAR) FROM"
            f" (SELECT DISTINCT {value} AS v FROM ({spec.sql})) AS own"
            f" ANTI JOIN (SELECT {there} AS t FROM ({target.sql})) AS target"
            " ON own.v = target.t WHERE v IS NOT NULL ORDER BY ALL LIMIT 1",
            (),
        )
    if lost:
        count, example = lost[0]
        _refuse(
            spec.table_name,
            f"{link}, but {count} value(s) have no row there, such as {example!r}"
            + (
                f"; the link leads from {types[0]} to {types[1]}, which are"
                f" compared as text: cast '{column}' to {types[1]} in the query"
                if as_text
                else ""
            ),
        )

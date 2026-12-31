"""What the text of a query table's query says, before anything is read.

`read_query` is the one reading of a query: the finished tables it reads, whether
it puts its own rows in order, and its text ready to stand inside brackets, or the
refusal. `evaluation_order` puts several queries in the order in which they can run.
Both answer from DuckDB's own syntax tree of the text (`json_serialize_sql`); no
bundle and no table is opened, so the config asks them when it loads.
See query-tables.md.

A query is refused for what would let it read something other than the finished
tables, or give another answer another time: the clock, chance, the session, and
rows taken by position where nothing orders them. What may stand in `FROM` is a
list, since DuckDB's tree calls `DESCRIBE t` and `FROM 'file.csv'` a `SELECT` too.

Layer-direction invariant: imports nothing of forge. The config and `exporters`
import this module.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

#: Words that DuckDB reads as a column if there is one, else as one of its own
#: functions, and what those answer from. `current_user` and its like are the same
#: text in every session and are left alone.
_BARE_WORDS = {
    "current_date": "the clock",
    "current_time": "the clock",
    "current_timestamp": "the clock",
    "localtime": "the clock",
    "localtimestamp": "the clock",
    "current_catalog": "the open database",
    "current_schema": "the open database",
}
#: Functions that read the clock or the machine though DuckDB marks them as always
#: giving the same. `age(x)`, of one argument, is one more (`_check_function`).
_UNMARKED_CHANGING = frozenset(
    {"current_localtime", "current_localtimestamp", "current_setting"}
)
#: Aggregates whose answer is decided by which row comes first, unless they are
#: told an order.
_POSITIONAL_AGGREGATES = frozenset(
    {
        "first",
        "last",
        "any_value",
        "arbitrary",
        "list",
        "array_agg",
        "string_agg",
        "group_concat",
        "listagg",
    }
)
#: Functions that put a list in order. DuckDB's parser turns `list(x ORDER BY x)`
#: into `list_sort(list(x))`, so the order stands only there.
_LIST_SORTS = frozenset(
    {"list_sort", "array_sort", "list_reverse_sort", "array_reverse_sort"}
)
#: Window functions that count or look by position.
_POSITIONAL_WINDOWS = frozenset(
    {"row_number", "ntile", "lag", "lead", "first_value", "last_value", "nth_value"}
)
#: Estimates that depend on which rows come first, and what to write instead.
_ESTIMATES = {
    "approx_quantile": "quantile_cont or quantile_disc",
    "reservoir_quantile": "quantile_cont or quantile_disc",
    "approx_top_k": "a count per value, ordered and limited",
}
#: Functions in `FROM` that make rows from their arguments alone.
_ROW_FUNCTIONS = frozenset(
    {
        "range",
        "generate_series",
        "unnest",
        "repeat",
        "repeat_row",
        "json_each",
        "json_tree",
    }
)
#: Each `UNION ALL` or `||` in a row lies one level deeper in the tree.
_TOO_DEEP = (
    "the query is nested too deeply to be read, as by several hundred UNION ALL or ||"
    " in a row; write fixed rows as VALUES, or split it into several query tables"
)
_QUERY_NODES = frozenset(
    {"SELECT_NODE", "SET_OPERATION_NODE", "RECURSIVE_CTE_NODE", "CTE_NODE"}
)


@dataclass(frozen=True)
class QueryText:
    """What one query's text says."""

    reads: tuple[str, ...]
    """The finished tables it reads, spelled as they are named in the config, each
    once. Empty for a query over fixed rows."""
    ordered: bool
    """Whether it ends in an `ORDER BY` of its own. One inside a `WITH` or a
    subquery orders nothing outside of it."""
    select: str
    """The author's text on the author's lines, its semicolons blanked and a
    newline behind it, so that it can stand inside brackets even where it ends in
    a comment."""


def read_query(text: str, finished: Iterable[str]) -> QueryText:
    """Read one query's text.

    Args:
        text: The query as the author wrote it.
        finished: The names of the tables it may read. As in DuckDB, upper and
            lower case are the same.

    Returns:
        What the text says.

    Raises:
        ValueError: The text is not one `SELECT`, reads something else than the
            finished tables, would give another answer another time, or could not be
            run again on the published tables. The message is
            worded to follow "query table '<name>': ".
    """
    spellings: dict[str, list[str]] = {}
    for name in finished:
        spellings.setdefault(name.lower(), []).append(name)
    reading = _Reading(spellings)
    try:
        tree = _syntax_tree(text)
        reading.visit(tree, frozenset())
        reading.check_with_names()
        ordered = _is_ordered(_without_materialized(tree))
    except RecursionError:
        raise ValueError(_TOO_DEEP) from None
    return QueryText(
        reads=tuple(reading.reads), ordered=ordered, select=_bracketable(text)
    )


def evaluation_order(reads: Mapping[str, Collection[str]]) -> tuple[str, ...]:
    """The order in which query tables can be made, each after those it reads.

    Args:
        reads: By query table, in config order, the finished tables it reads.
            A table that is no key here is there already.

    Returns:
        The query tables' names; where nothing else decides, in config order.

    Raises:
        ValueError: Some read each other in a circle; the message names it.
    """
    placed: dict[str, None] = {}
    path: list[str] = []

    def place(name: str) -> None:
        if name in placed or name not in reads:
            return
        if name in path:
            circle = [*path[path.index(name) :], name]
            steps = ", ".join(
                f"'{reader}' reads '{read}'"
                for reader, read in zip(circle, circle[1:], strict=False)
            )
            raise ValueError(f"query_tables read each other in a circle: {steps}")
        path.append(name)
        for read in reads[name]:
            place(read)
        path.pop()
        placed[name] = None

    for name in reads:
        place(name)
    return tuple(placed)


def _syntax_tree(text: str) -> dict[str, Any]:
    """The text's one `SELECT` as DuckDB's syntax tree.

    Args:
        text: The query.

    Returns:
        The outermost query node.

    Raises:
        ValueError: It does not parse, or is not one `SELECT`.
    """
    import duckdb

    with duckdb.connect(":memory:") as conn:
        row = conn.execute("SELECT json_serialize_sql(?::VARCHAR)", [text]).fetchone()
        assert row is not None
        answer: dict[str, Any] = json.loads(row[0])
        if answer["error"]:
            if answer["error_type"] == "parser":
                raise ValueError(_parse_error(text, answer))
            # A PIVOT without its values is two statements to DuckDB, a type made
            # from the data and the SELECT, neither with a text of its own.
            if any(
                statement.type == duckdb.StatementType.CREATE and not statement.query
                for statement in conn.extract_statements(text)
            ):
                raise ValueError(
                    "PIVOT does not list its values, so its columns would depend on"
                    " the data; write ON column IN ('a', 'b')"
                )
            raise ValueError("the query is not a SELECT")
    statements = answer["statements"]
    if len(statements) != 1:
        raise ValueError(
            "the query is empty"
            if not statements
            else f"the query holds {len(statements)} statements; it must be one SELECT"
        )
    node: dict[str, Any] = statements[0]["node"]
    return node


def _parse_error(text: str, answer: Mapping[str, Any]) -> str:
    """DuckDB's message for a text that does not parse, with the author's line."""
    message = str(answer["error_message"])
    if message.startswith("Max expression depth"):
        return _TOO_DEEP
    if "position" not in answer:
        return message
    line = text.count("\n", 0, int(answer["position"])) + 1
    return f"line {line}: {message}"


def _bracketable(text: str) -> str:
    """The text of one statement, ready to stand inside brackets."""
    import duckdb

    raw = bytearray(text.encode("utf-8"))
    for offset, _ in duckdb.tokenize(text):
        if raw[offset : offset + 1] == b";":
            raw[offset : offset + 1] = b" "
    return raw.decode("utf-8").rstrip() + "\n"


def _without_materialized(node: dict[str, Any]) -> dict[str, Any]:
    """The query itself: `WITH x AS MATERIALIZED` wraps it in a node for each such
    name, and it carries the whole `WITH` list all the same."""
    while node["type"] == "CTE_NODE":
        node = node["child"]
    return node


def _is_ordered(node: Mapping[str, Any]) -> bool:
    """Whether a query node has an `ORDER BY` of its own that orders its rows. Here,
    and nowhere else, a whole number is a column by its place."""
    orders = [
        order
        for modifier in node["modifiers"]
        if modifier["type"] == "ORDER_MODIFIER"
        for order in modifier["orders"]
    ]
    return _order_rows(orders) or any(
        order["expression"]["class"] == "CONSTANT"
        and order["expression"]["value"]["type"]["id"] in ("INTEGER", "BIGINT")
        for order in orders
    )


def _order_rows(orders: list[Any]) -> bool:
    """Whether an `ORDER BY` orders rows: one by fixed values alone does not."""
    return not all(_is_fixed(order["expression"]) for order in orders)


def _is_fixed(part: Any) -> bool:
    """Whether a part of the tree is certainly the same for every row: made of fixed
    values, whatever is calculated from them. A column, an aggregate, a window
    function or any call that is not surely a plain function may differ."""
    if isinstance(part, list):
        return all(map(_is_fixed, part))
    if not isinstance(part, dict):
        return True
    match part.get("class"):
        case "COLUMN_REF" | "POSITIONAL_REFERENCE" | "STAR" | "WINDOW":
            return False
        case "FUNCTION" if (
            _is_dotted(part)
            or part["function_name"].lower() not in _duckdb_functions().scalars
        ):
            return False
    return all(map(_is_fixed, part.values()))


def _constant_order_hint(orders: list[Any]) -> str:
    """For the end of a refusal: why the `ORDER BY` that is there does not count."""
    if not orders:
        return ""
    return (
        ". The ORDER BY there is the same for every row: only at the end of a query"
        " does ORDER BY 1 mean the first column, here it is the number 1"
    )


@dataclass(frozen=True)
class _DuckDBFunctions:
    """What DuckDB says of its own functions."""

    changing: frozenset[str]
    """Those it marks as giving another answer for the same arguments."""
    scalars: frozenset[str]
    """Those that answer from their arguments, row by row: no aggregate, no macro."""
    macros: Mapping[str, tuple[str, ...]]
    """What each macro stands for, one text for each form it has. DuckDB marks none
    of them."""


@lru_cache(maxsize=1)
def _duckdb_functions() -> _DuckDBFunctions:
    """The running DuckDB's functions, read once."""
    import duckdb

    with duckdb.connect(":memory:") as conn:
        rows = conn.execute(
            "SELECT function_name, function_type, stability, macro_definition"
            " FROM duckdb_functions()"
        ).fetchall()
    macros: dict[str, tuple[str, ...]] = {}
    for name, kind, _, definition in rows:
        if kind == "macro":
            macros[name] = (*macros.get(name, ()), definition)
    return _DuckDBFunctions(
        changing=frozenset(
            name
            for name, _, stability, _ in rows
            if stability in ("VOLATILE", "CONSISTENT_WITHIN_QUERY")
        ),
        scalars=frozenset(name for name, kind, _, _ in rows if kind == "scalar"),
        macros=macros,
    )


@lru_cache(maxsize=None)
def _macro_refusal(name: str) -> str | None:
    """Why what a macro stands for would be refused, or None if it would not."""
    for definition in _duckdb_functions().macros[name]:
        try:
            _Reading({}).visit(_syntax_tree(f"SELECT {definition}"), frozenset())
        except ValueError as exc:
            return str(exc)
    return None


class _Reading:
    """One walk over a syntax tree: collects what it reads, refuses what it may not.

    `scope` is everywhere the set of `WITH` names, in lower case, that hide a
    finished table at that place.
    """

    def __init__(self, finished: Mapping[str, list[str]]) -> None:
        self._finished = finished
        self.reads: dict[str, None] = {}
        self._defining: list[str] = []
        self._with_reads: set[str] = set()
        self._circular: dict[str, None] = {}

    def check_with_names(self) -> None:
        """Refuse a `WITH` that reads the finished table whose name it takes. Forge
        could run it; on the published tables DuckDB calls it a circle, and nobody
        could run the query again. One that nothing reads DuckDB leaves alone.

        Raises:
            ValueError: There is one.
        """
        for name in self._circular:
            if name.lower() in self._with_reads:
                raise ValueError(
                    f"WITH {name} reads the finished table '{name}', which DuckDB"
                    " takes for a circle on the published tables; give the WITH"
                    " another name"
                )

    def visit(self, part: Any, scope: frozenset[str]) -> None:
        """Walk any part of the tree but a `FROM`.

        Raises:
            ValueError: Something in it is refused.
        """
        if isinstance(part, list):
            for item in part:
                self.visit(item, scope)
            return
        if not isinstance(part, dict):
            return
        kind = part.get("type")
        if isinstance(kind, str) and kind in _QUERY_NODES:
            self._query(part, scope)
            return
        match part.get("class"):
            case "CONSTANT":
                return
            case "PARAMETER":
                raise ValueError(
                    f"the query has a parameter ({part['identifier']}), and nothing"
                    " gives it a value"
                )
            case "COLUMN_REF":
                _check_column(part["column_names"])
            case "FUNCTION":
                _check_function(part)
                collected = _list_sorted_at_once(part)
                if collected is not None:
                    self._visit_all_but(collected, (), scope)
                    self.visit(part["children"][1:], scope)
                    return
            case "WINDOW":
                _check_window(part)
            case "SUBQUERY" if part["subquery_type"] == "EXISTS":
                # Whether there is a row does not depend on which one it is.
                self._query(part["subquery"]["node"], scope, any_row_will_do=True)
                return
        self._visit_all_but(part, (), scope)

    def _visit_all_but(
        self, part: Mapping[str, Any], done: Collection[str], scope: frozenset[str]
    ) -> None:
        """Walk the entries of `part` that are not `done` already."""
        for key, value in part.items():
            if key not in done:
                self.visit(value, scope)

    def _query(
        self,
        node: dict[str, Any],
        scope: frozenset[str],
        any_row_will_do: bool = False,
    ) -> None:
        """One query: its `WITH` list, its order, its `FROM`, and the rest.

        In a `WITH` list each query sees all the other names, later ones too. Its
        own name means what it means outside of the list: a finished table, or the
        name of an outer `WITH`. Only the repeated part of a `WITH RECURSIVE`
        reads itself; its first part does not.
        """
        node = _without_materialized(node)
        entries = node["cte_map"]["map"]
        inner = scope | {entry["key"].lower() for entry in entries}
        for entry in entries:
            hidden = inner - ({entry["key"].lower()} - scope)
            self._defining.append(entry["key"].lower())
            self.visit(entry["value"]["query"]["node"], hidden)
            self._defining.pop()

        self._check_rows_by_position(node, any_row_will_do)
        done = {"cte_map"}
        if node["type"] == "SELECT_NODE":
            self._from(node["from_table"], inner)
            done.add("from_table")
        elif node["type"] == "RECURSIVE_CTE_NODE":
            self.visit(node["left"], inner)
            self.visit(node["right"], inner | {node["cte_name"].lower()})
            done |= {"left", "right"}
        self._visit_all_but(node, done, inner)

    @staticmethod
    def _check_rows_by_position(node: Mapping[str, Any], any_row_will_do: bool) -> None:
        """Refuse a query node that picks rows with nothing to order them.

        Raises:
            ValueError: It samples, limits or picks one row for each value without
                an `ORDER BY` of its own, or keeps the latest row for each key.
        """
        if node.get("sample"):
            _refuse_sample()
        if node.get("key_targets"):
            raise ValueError(
                "WITH RECURSIVE … USING KEY keeps whichever row of a key comes last;"
                " leave USING KEY out and pick the row afterwards"
            )
        if any_row_will_do or _is_ordered(node):
            return
        for modifier in node["modifiers"]:
            if modifier["type"] in ("LIMIT_MODIFIER", "LIMIT_PERCENT_MODIFIER"):
                raise ValueError(
                    "LIMIT or OFFSET takes whichever rows come first where no ORDER BY"
                    " beside it tells them apart; order them by a unique column"
                )
            if modifier.get("distinct_on_targets"):
                raise ValueError(
                    "DISTINCT ON keeps whichever row comes first where no ORDER BY"
                    " beside it tells them apart; order the rows by a unique column"
                )

    def _from(self, source: Mapping[str, Any], scope: frozenset[str]) -> None:
        """What stands in `FROM`: a list of what may, all else is refused.

        Raises:
            ValueError: It may not stand there.
        """
        if source.get("sample"):
            _refuse_sample()
        parts: tuple[str, ...] = ()
        match source["type"]:
            case "BASE_TABLE":
                self._table(source, scope)
            case "JOIN":
                if source["ref_type"] == "POSITIONAL":
                    raise ValueError(
                        "POSITIONAL JOIN joins rows by position, and nothing orders"
                        " them; join them ON a column"
                    )
                parts = ("left", "right")
            case "PIVOT":
                for pivot in source["pivots"]:
                    if pivot.get("pivot_enum"):
                        raise ValueError(
                            f"PIVOT takes its values from the type"
                            f" '{pivot['pivot_enum']}'; list them: ON column IN"
                            " ('a', 'b')"
                        )
                parts = ("source",)
            case "TABLE_FUNCTION":
                name = source["function"].get("function_name", "")
                if name.lower() not in _ROW_FUNCTIONS:
                    raise ValueError(f"reads from {name}(); {self._may_read()}")
            case "SUBQUERY" | "EXPRESSION_LIST" | "EMPTY":
                pass
            case "SHOW_REF":
                raise ValueError(
                    "DESCRIBE, SHOW and SUMMARIZE tell about tables; the query must"
                    " be a SELECT"
                )
            case other:
                raise ValueError(f"reads from {other}; {self._may_read()}")
        for part in parts:
            self._from(source[part], scope)
        self._visit_all_but(source, parts, scope)

    def _table(self, source: Mapping[str, Any], scope: frozenset[str]) -> None:
        """A name in `FROM`: a `WITH` name in scope, or a finished table.

        Raises:
            ValueError: It is neither, or has a schema in front, or is the name of
                several finished tables that differ in case.
        """
        name = source["table_name"]
        path = [source.get("catalog_name"), source.get("schema_name"), name]
        written = ".".join(part for part in path if part)
        if written == name:
            if name.lower() in scope:
                self._with_reads.add(name.lower())
                return
            spellings = self._finished.get(name.lower(), [])
            if len(spellings) > 1:
                raise ValueError(
                    f"reads '{name}', which could be any of"
                    f" {', '.join(map(repr, spellings))}: to DuckDB, upper and lower"
                    " case are the same; give the tables different names"
                )
            if spellings:
                self.reads[spellings[0]] = None
                if name.lower() in self._defining:
                    self._circular[spellings[0]] = None
                return
        raise ValueError(f"reads '{written}'; {self._may_read()}")

    def _may_read(self) -> str:
        """What a query may read, for the end of a refusal."""
        names = ", ".join(name for same in self._finished.values() for name in same)
        return f"a query reads the finished tables of this export by name: {names}"


def _refuse_sample() -> NoReturn:
    """Refuse sampling.

    Raises:
        ValueError: Always.
    """
    raise ValueError("a sample takes other rows each time; select them by a column")


def _check_column(names: list[str]) -> None:
    """Refuse a column name that is, or may be, none.

    Args:
        names: The name's parts, the column last.

    Raises:
        ValueError: It is a bare word that DuckDB would answer from the clock or the
            session where no such column exists, or `rowid`.
    """
    word = names[0].lower()
    if len(names) == 1 and word in _BARE_WORDS:
        raise ValueError(
            f"{word} answers from {_BARE_WORDS[word]} where there is no such column;"
            f" if the column is meant, write table.{word}"
        )
    if names[-1].lower() == "rowid":
        raise ValueError(
            "rowid is a row's position in the file, not a value of the table; use a key"
        )


def _check_function(call: Mapping[str, Any]) -> None:
    """Refuse a function or aggregate that would not always answer the same.

    Args:
        call: The call.

    Raises:
        ValueError: It would not, or is a macro that stands for one that would not.
    """
    name = call["function_name"].lower()
    _check_unchanging(name)
    if name == "age" and len(call["children"]) + _is_dotted(call) == 1:
        raise ValueError("age(x) counts from today; write age(later, x)")
    orders = call["order_bys"]["orders"]
    if name in _POSITIONAL_AGGREGATES and not _order_rows(orders):
        _refuse_positional_aggregate(name, orders)
    if name in _duckdb_functions().macros:
        reason = _macro_refusal(name)
        if reason is not None:
            hint = (
                "; build it with to_json from list(x ORDER BY y)"
                if name.startswith("json_group_")
                else ""
            )
            raise ValueError(
                f"{name}() stands for a longer expression, and in that"
                f" {reason.split('; ')[0]}{hint}"
            )


def _is_dotted(call: Mapping[str, Any]) -> bool:
    """Whether a call is written `x.f()` or `t.x.f()`, which DuckDB runs as `f(x)`:
    its tree has them as the function's schema and catalog. The functions themselves
    are all in `system.main`."""
    return call["schema"].lower() not in ("", "main") or (
        call["catalog"].lower() not in ("", "system")
    )


def _list_sorted_at_once(call: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The `list(x)` that a call sorts, whose rows may then come in any order.

    Args:
        call: Any call.

    Returns:
        The aggregate's call, or None if `call` does not sort one.
    """
    if call["function_name"].lower() not in _LIST_SORTS or not call["children"]:
        return None
    first: Mapping[str, Any] = call["children"][0]
    if first["class"] == "FUNCTION" and first["function_name"] in ("list", "array_agg"):
        return first
    return None


def _check_unchanging(name: str) -> None:
    """Refuse the clock, chance, the session and estimates.

    Args:
        name: The function's name in lower case.

    Raises:
        ValueError: It is one of them.
    """
    if name in _duckdb_functions().changing or name in _UNMARKED_CHANGING:
        raise ValueError(
            f"{name}() gives another answer another time or on another machine"
        )
    if name in _ESTIMATES:
        raise ValueError(
            f"{name}() is an estimate that depends on which rows come first; use"
            f" {_ESTIMATES[name]}"
        )


def _refuse_positional_aggregate(name: str, orders: list[Any]) -> NoReturn:
    """Refuse an aggregate that nothing orders.

    Args:
        name: The aggregate's name in lower case.
        orders: The `ORDER BY` inside it, if there is one that orders nothing.

    Raises:
        ValueError: Always.
    """
    hint = f"write {name}(x ORDER BY y)"
    if name in ("any_value", "arbitrary"):
        hint = "write min(x), or " + hint.removeprefix("write ")
    if name == "array_agg":
        hint += ", or ARRAY(SELECT x … ORDER BY y)"
    raise ValueError(
        f"{name}() without an ORDER BY inside depends on which rows come first; {hint}"
        + _constant_order_hint(orders)
    )


def _check_window(call: Mapping[str, Any]) -> None:
    """Refuse a window function that goes by position where nothing orders the rows.

    Args:
        call: The window call; a named window is written out in it.

    Raises:
        ValueError: It goes by position, or its frame counts rows, without an
            `ORDER BY`; or the function would not always answer the same.
    """
    name = call["function_name"].lower()
    _check_unchanging(name)
    if _order_rows(call["orders"]):
        return
    if name in _POSITIONAL_AGGREGATES | _POSITIONAL_WINDOWS and not _order_rows(
        call["arg_orders"]
    ):
        raise ValueError(
            f"{name}() OVER a window without ORDER BY depends on which rows come"
            " first; write OVER (ORDER BY y)"
            + _constant_order_hint([*call["orders"], *call["arg_orders"]])
        )
    if call["start"].endswith("_ROWS") or call["end"].endswith("_ROWS"):
        raise ValueError(
            f"{name}() OVER a frame counted in ROWS, without ORDER BY, depends on"
            " which rows come first; write OVER (ORDER BY y ROWS …)"
            + _constant_order_hint(call["orders"])
        )

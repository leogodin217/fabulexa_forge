"""The one cast of a producer-declared type, decided structurally.

An AST scan of the package finds every SQL cast whose type is computed
(`CAST(... AS {expr})`, `TRY_CAST`, `...::{expr}`). Only
`_sql.cast_to_declared_type` may splice a type the producer declared; every
other computed cast is listed here with who fixes its type instead.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import fabulexa_forge

#: A computed cast: module, enclosing function, the type expression's source.
Splice = tuple[str, str, str]

_THE_ONE_CAST: Splice = ("_sql.py", "cast_to_declared_type", "sql_type")

#: Every other computed cast, with why its type is not the producer's.
_NOT_PRODUCER_TYPED: dict[Splice, str] = {
    (
        "_sql.py",
        "date_parse_expr",
        "denoted_type",
    ): "DATE, TIME or TIMESTAMP, denoted by the author's `date_parse` format",
    (
        "_sql.py",
        "render_decimal_expr",
        "decimal_type",
    ): "built from the author's `decimal` precision and scale",
    (
        "compare/inputs.py",
        "_select_fragment",
        "ref_type",
    ): "`compare`'s fixed reference type of a column family",
    (
        "corrupters/operations/schema_drift.py",
        "_cast_column",
        "target_type",
    ): "the author's `retype_to`, gated by the allow-list",
    (
        "derivations/row_state_events.py",
        "_selection_states_sql",
        "STATE_SQL_TYPE",
    ): "the selection state's fixed type",
    (
        "derivations/state_selection.py",
        "_state_expr_and_join",
        "STATE_SQL_TYPE",
    ): "the selection state's fixed type",
    (
        "exporters/dimensional/columns.py",
        "build_value_map_expr",
        "duckdb_type",
    ): "inferred from the author's `value_map` outputs",
    (
        "exporters/source/events.py",
        "_render_elected_changes_value_sql",
        "_ELECTION_SOURCE_TYPE[type(election)]",
    ): "the source type an author's election requires",
    (
        "exporters/supplements.py",
        "_supplement_relation_sql",
        "ctype",
    ): "a supplement column's author-declared type",
    (
        "exporters/supplements.py",
        "_supplement_probe_sql",
        "ctype",
    ): "a supplement column's author-declared type",
}

_HOLE = "\x00"
#: A cast's opening: the keyword, or a computed function name.
_CAST_OPEN_RE = re.compile(r"(?:CAST|\x00)\s*\(", re.IGNORECASE)
_AS_HOLE_RE = re.compile(r"\bAS\s*\x00", re.IGNORECASE)
_SHORTHAND_HOLE_RE = re.compile(r"::\s*\x00")
#: A `%s` or `{name}` slot of a plain string, filled by `%` or `.format`.
_TEMPLATE_SLOT_RE = re.compile(r"%s|\{(\w*)\}")


def _flatten(node: ast.expr) -> tuple[str, list[str]]:
    """A string expression as its text, each computed part one `_HOLE`, and
    the source of each hole in order."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        slots = [m.group() for m in _TEMPLATE_SLOT_RE.finditer(node.value)]
        return _TEMPLATE_SLOT_RE.sub(_HOLE, node.value), slots
    if isinstance(node, ast.JoinedStr):
        text, holes = "", []
        for part in node.values:
            if isinstance(part, ast.Constant):
                text += str(part.value)
            elif isinstance(part, ast.FormattedValue):
                text += _HOLE
                holes.append(ast.unparse(part.value))
        return text, holes
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, left_holes = _flatten(node.left)
        right, right_holes = _flatten(node.right)
        return left + right, left_holes + right_holes
    return _HOLE, [ast.unparse(node)]


def _cast_body_end(text: str, start: int) -> int:
    """Where the bracket opened just before `start` closes (the text's end when
    the string leaves it open)."""
    depth = 1
    for position in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[position], 0)
        if depth == 0:
            return position
    return len(text)


def _spliced_types(node: ast.expr) -> set[str]:
    """The source of each type expression `node` splices into a cast."""
    text, holes = _flatten(node)
    positions = {m.end() - 1 for m in _SHORTHAND_HOLE_RE.finditer(text)}
    for opening in _CAST_OPEN_RE.finditer(text):
        end = _cast_body_end(text, opening.end())
        for match in _AS_HOLE_RE.finditer(text, opening.end(), end):
            between = text[opening.end() : match.start()]
            if between.count("(") == between.count(")"):
                positions.add(match.end() - 1)
    return {holes[text.count(_HOLE, 0, position)] for position in positions}


def computed_casts(root: Path) -> set[Splice]:
    """Every cast under `root` whose type is computed.

    Read from f-strings, `+` concatenations and `%` / `.format` templates;
    docstrings are prose and are skipped.

    Args:
        root: A package directory.

    Returns:
        The splices, each naming its module relative to `root`, its innermost
        enclosing function ("" at module level) and its type expression.
    """
    found: set[Splice] = set()

    def visit(node: ast.AST, module: str, function: str) -> None:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)):
            found.update((module, function, t) for t in _spliced_types(node))
        for child in ast.iter_child_nodes(node):
            visit(child, module, function)

    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        visit(tree, path.relative_to(root).as_posix(), "")
    return found


def test_only_the_one_cast_splices_a_declared_type() -> None:
    """Every computed cast in the package is the one cast or a listed splice of
    a type the producer does not declare, and every listed splice exists."""
    found = computed_casts(Path(fabulexa_forge.__file__).parent)
    assert found == {_THE_ONE_CAST} | _NOT_PRODUCER_TYPED.keys()


@pytest.mark.parametrize(
    ("statement", "type_expr"),
    [
        pytest.param('f"CAST({cell} AS {col.type})"', "col.type", id="cast"),
        pytest.param('f"TRY_CAST({cell} AS {col.type})"', "col.type", id="try-cast"),
        pytest.param(
            "f'CAST(lower({cell}) AS {col.type}) AS \"{out}\"'",
            "col.type",
            id="nested-call-and-alias",
        ),
        pytest.param(
            'f"CAST({cell}" f" AS {col.type})"', "col.type", id="split-literal"
        ),
        pytest.param('"CAST(x AS " + col.type + ")"', "col.type", id="concatenated"),
        pytest.param('f"{cell}::{col.type}"', "col.type", id="shorthand"),
        pytest.param('f"{function}({cell} AS {col.type})"', "col.type", id="function"),
        pytest.param('"CAST(x AS {})".format(col.type)', "{}", id="format"),
        pytest.param('"CAST(x AS %s)" % col.type', "%s", id="percent"),
    ],
)
def test_scan_finds_a_planted_splice(
    tmp_path: Path, statement: str, type_expr: str
) -> None:
    """Each way of writing a computed cast, planted in a module, is found."""
    (tmp_path / "rogue.py").write_text(
        f"def render(cell, col, out, function):\n    return {statement}\n",
        encoding="utf-8",
    )
    assert computed_casts(tmp_path) == {("rogue.py", "render", type_expr)}


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param('f"CAST({cell} AS VARCHAR) AS {out}"', id="fixed-type-and-alias"),
        pytest.param('f"CAST((SELECT x AS {out}) AS BIGINT)"', id="inner-alias"),
        pytest.param('f"{cell} AS {out}"', id="alias"),
    ],
)
def test_scan_passes_over_an_alias(tmp_path: Path, statement: str) -> None:
    """A computed alias beside or inside a fixed-type cast is no splice."""
    (tmp_path / "plain.py").write_text(
        f'def render(cell, out):\n    """CAST(cell AS {{out}})."""\n'
        f"    return {statement}\n",
        encoding="utf-8",
    )
    assert computed_casts(tmp_path) == set()

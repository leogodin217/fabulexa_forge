#!/usr/bin/env python3
"""Give every export config without a `title` one.

usage: add_export_title.py [--check] [PATH ...]

With no PATH: every tracked `.py`, `.yaml` and `.md` file under tests/, tools/,
examples/recipes/, docs/examples/, docs/qa/merge-gate/configs/ and
.claude/skills/. docs/sprints/ is never touched. Covers a YAML document or YAML
text in a string or code fence holding a `mode: dimensional|source|base` line, a
mapping literal with such a `mode`, and an `ExportConfig(...)` call without
`title=`. A manifest document (`manifest_format_version`) is not a config,
nor is a docstring or the text a comparison looks for.

The title depends on where the file is: a published world's name and mode, the
recipes' hospital, what `init` proposes for a merge-gate world, or `Test export`.
Run `ruff format` on the changed Python files afterwards.

Exit: 0 when nothing is left to do; with --check, 1 when a file would change,
naming each, writing nothing.
"""

from __future__ import annotations

import argparse
import ast
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
ROOTS: Final[tuple[str, ...]] = (
    "tests/",
    "tools/",
    "examples/recipes/",
    "docs/examples/",
    "docs/qa/merge-gate/configs/",
    ".claude/skills/",
)
NEVER_TOUCHED: Final[str] = "docs/sprints/"
SUFFIXES: Final[tuple[str, ...]] = (".py", ".yaml", ".md")
MODES: Final[tuple[str, ...]] = ("dimensional", "source", "base")

TEST_TITLE: Final[str] = "Test export"
#: The recipes' and the skill's world, by mode.
HOSPITAL_TITLES: Final[dict[str, str]] = {
    "dimensional": "Riverside Hospital: data warehouse",
    "source": "Riverside Hospital: app database",
    "base": "Riverside Hospital: every record",
}
#: The published worlds' titles, by directory of docs/examples/ and mode.
WORLD_TITLES: Final[dict[str, dict[str, str]]] = {
    "nhs": {
        "dimensional": "Acute hospital trust: performance warehouse",
        "source": "Acute hospital trust: app database",
        "base": "Acute hospital trust: every record",
    },
    "retail": {
        "dimensional": "TechMart Electronics: data warehouse",
        "source": "TechMart Electronics: app database",
        "base": "TechMart Electronics: every record",
    },
    "ride-sharing": {
        "dimensional": "City ride-hailing, one week: data warehouse",
        "source": "City ride-hailing, one week: app database",
        "base": "City ride-hailing, one week: every record",
    },
    "ride-sharing-marketplace": {
        "dimensional": "Three-zone ride-hailing marketplace: data warehouse",
        "source": "Three-zone ride-hailing marketplace: app database",
        "base": "Three-zone ride-hailing marketplace: every record",
    },
    "saas-billing": {"dimensional": "B2B software vendor: billing warehouse"},
    "security-logs": {
        "dimensional": "Corporate network logs: labelled warehouse",
        "source": "Corporate network logs: security event store",
        "base": "Corporate network logs: answer key",
    },
    "parent-child": {"base": "Groups and members"},
}
#: What `init` calls each mode's export; base, which has no proposal, has no
#: entry.
INIT_NOUNS: Final[dict[str, str]] = {
    "dimensional": "data warehouse",
    "source": "application database",
}
BARE_BASE_TITLE: Final[str] = "Every record"

#: A whole `mode:` line: its indent, then its mode.
MODE_LINE = re.compile(
    r"^([ \t]*)mode: (dimensional|source|base)[ \t]*(?:#.*)?$", re.MULTILINE
)
#: The same line in a one-line string literal, its line breaks escaped.
ESCAPED_MODE_LINE = re.compile(
    r"(?:^|(?<=\\n))([ ]*)mode: (dimensional|source|base)(?=\\n|$)"
)
ESCAPED_TITLE_LINE = re.compile(r"(?:^|\\n)[ ]*title:")
#: A line that ends one YAML document and starts another.
DOCUMENT_EDGE = re.compile(r"^[ \t]*(?:```.*|---[ \t]*)$", re.MULTILINE)
SCENARIO_HEADER = re.compile(r"^# Scenario: (.+)$", re.MULTILINE)
STRING_LITERAL = re.compile(
    r"(?P<open>[A-Za-z]*(?P<quote>'''|\"\"\"|'|\"))(?P<body>.*)(?P=quote)", re.DOTALL
)


def title_for(path: str, mode: str, text: str) -> str:
    """The title of a config of `mode` in the file at `path`.

    Args:
        path: The file's path relative to the repo root, POSIX form.
        mode: The config's mode.
        text: The file's text; a merge-gate config's header names its scenario.

    Returns:
        The title.

    Raises:
        KeyError: A published world or mode with no title written for it.
    """
    if path.startswith(("examples/recipes/", ".claude/skills/")):
        return HOSPITAL_TITLES[mode]
    if path.startswith("docs/examples/"):
        return WORLD_TITLES[path.split("/")[2]][mode]
    if path.startswith("docs/qa/merge-gate/configs/"):
        if mode == "base":
            return BARE_BASE_TITLE
        scenario = SCENARIO_HEADER.search(text)
        noun = INIT_NOUNS[mode]
        return f"{scenario[1]}: {noun}" if scenario else noun.capitalize()
    return TEST_TITLE


def yaml_scalar(title: str) -> str:
    """`title` as a YAML value, quoted and escaped when it holds a colon."""
    if ":" not in title:
        return title
    escaped = title.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def document_around(text: str, position: int) -> str:
    """The YAML document of `text` that holds `position`: what lies between
    the code-fence or `---` lines on either side."""
    start, end = 0, len(text)
    for edge in DOCUMENT_EDGE.finditer(text):
        if edge.end() <= position:
            start = edge.end()
        elif edge.start() > position:
            end = edge.start()
            break
    return text[start:end]


def title_yaml_text(text: str, path: str, file_text: str) -> str:
    """`text` with a title above each `mode:` line whose document has none at
    that line's indent."""

    def titled(match: re.Match[str]) -> str:
        indent, mode = match.groups()
        document = document_around(text, match.start())
        if re.search(rf"^{indent}title:", document, re.MULTILINE):
            return match[0]
        title = yaml_scalar(title_for(path, mode, file_text))
        return f"{indent}title: {title}\n{match[0]}"

    return MODE_LINE.sub(titled, text)


def title_escaped_text(text: str, path: str, file_text: str) -> str:
    """As `title_yaml_text`, for the source of a string literal that writes its
    line breaks as `\\n`."""
    if ESCAPED_TITLE_LINE.search(text):
        return text

    def titled(match: re.Match[str]) -> str:
        indent, mode = match.groups()
        title = yaml_scalar(title_for(path, mode, file_text))
        return f"{indent}title: {title}\\n{match[0]}"

    return ESCAPED_MODE_LINE.sub(titled, text)


def title_string_body(body: str, path: str, file_text: str) -> str:
    """A string literal's body with its configs titled."""
    if "\n" not in body:
        return title_escaped_text(body, path, file_text)
    return title_yaml_text(body, path, file_text)


class SourcePositions:
    """Offsets into a Python source text from its line and column numbers."""

    def __init__(self, text: str) -> None:
        """Index the line starts of `text`."""
        self._lines = text.splitlines(keepends=True)
        self._starts = [0]
        for line in self._lines:
            self._starts.append(self._starts[-1] + len(line))

    def of_token(self, position: tuple[int, int]) -> int:
        """The offset of a token's (line, character) position."""
        line, column = position
        return self._starts[line - 1] + column

    def of_node(self, line: int, byte_column: int) -> int:
        """The offset of an AST node's (line, UTF-8 byte column) position."""
        prefix = self._lines[line - 1].encode()[:byte_column].decode()
        return self._starts[line - 1] + len(prefix)


def non_config_spans(
    tree: ast.Module, positions: SourcePositions
) -> list[tuple[int, int]]:
    """The (start, end) of every string in `tree` that is never a config: the
    docstrings, and the text a comparison looks for (`"mode: base" in output`)."""
    nodes: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            nodes += [node.left, *node.comparators]
        elif isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr):
                nodes.append(first.value)
    spans: list[tuple[int, int]] = []
    for node in nodes:
        if isinstance(node, ast.Constant | ast.JoinedStr):
            assert node.end_lineno is not None and node.end_col_offset is not None
            start = positions.of_node(node.lineno, node.col_offset)
            spans.append(
                (start, positions.of_node(node.end_lineno, node.end_col_offset))
            )
    return spans


def literal_mode(node: ast.Dict) -> str | None:
    """The export mode of a config mapping literal without a title, else None."""
    values = {
        key.value: value
        for key, value in zip(node.keys, node.values, strict=True)
        if isinstance(key, ast.Constant)
    }
    mode = values.get("mode")
    if not isinstance(mode, ast.Constant) or mode.value not in MODES:
        return None
    if "title" in values or "manifest_format_version" in values:
        return None
    return str(mode.value)


def is_untitled_call(node: ast.Call) -> bool:
    """Whether `node` is an `ExportConfig(...)` call that passes no `title`."""
    name = getattr(node.func, "id", getattr(node.func, "attr", None))
    keywords = {keyword.arg for keyword in node.keywords}
    return name == "ExportConfig" and not keywords & {"title", None}


def node_insertions(
    tree: ast.Module, text: str, path: str, positions: SourcePositions
) -> list[tuple[int, int, str]]:
    """The edits that title `tree`'s mapping literals and constructor calls."""
    edits: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and is_untitled_call(node):
            end_line, end_column = node.func.end_lineno, node.func.end_col_offset
            assert end_line is not None and end_column is not None
            at = text.index("(", positions.of_node(end_line, end_column)) + 1
            edits.append((at, at, f'title="{TEST_TITLE}", '))
        elif isinstance(node, ast.Dict) and (mode := literal_mode(node)):
            at = positions.of_node(node.lineno, node.col_offset) + 1
            edits.append((at, at, f'"title": "{title_for(path, mode, text)}", '))
    return edits


def string_edits(
    text: str, path: str, positions: SourcePositions, skipped: list[tuple[int, int]]
) -> list[tuple[int, int, str]]:
    """The edits that title the configs in `text`'s string literals, those in
    the `skipped` spans apart."""
    edits: list[tuple[int, int, str]] = []
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        kind = tokenize.tok_name[token.type]
        if kind not in ("STRING", "FSTRING_MIDDLE"):
            continue
        start, end = positions.of_token(token.start), positions.of_token(token.end)
        if any(low <= start < high for low, high in skipped):
            continue
        if kind == "STRING":
            literal = STRING_LITERAL.fullmatch(text, start, end)
            assert literal is not None
            start, end = literal.span("body")
        body = text[start:end]
        titled = title_string_body(body, path, text)
        if titled != body:
            edits.append((start, end, titled))
    return edits


def title_python_text(text: str, path: str) -> str:
    """Python source with every export config in it titled."""
    tree = ast.parse(text)
    positions = SourcePositions(text)
    edits = [
        *node_insertions(tree, text, path, positions),
        *string_edits(text, path, positions, non_config_spans(tree, positions)),
    ]
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


def titled_text(text: str, path: str) -> str:
    """A file's text with every export config in it titled.

    Args:
        text: The file's text.
        path: Its path relative to the repo root, POSIX form.

    Returns:
        The text, unchanged when every config has a title.
    """
    if path.endswith(".py"):
        return title_python_text(text, path)
    return title_yaml_text(text, path, text)


def tracked_files() -> list[Path]:
    """Every tracked file the codemod covers."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *ROOTS],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [REPO_ROOT / name for name in listed.split("\0") if name.endswith(SUFFIXES)]


def repo_path(path: Path) -> str:
    """`path` relative to the repo root in POSIX form; as given when outside."""
    resolved = path.resolve()
    if resolved.is_relative_to(REPO_ROOT):
        return resolved.relative_to(REPO_ROOT).as_posix()
    return path.as_posix()


def main(argv: Sequence[str]) -> int:
    """Title the files, or with --check name those that would change."""
    parser = argparse.ArgumentParser(
        description="Give every export config without a title one."
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("paths", nargs="*", type=Path, metavar="PATH")
    args = parser.parse_args(argv)
    changed = 0
    for file in args.paths or tracked_files():
        path = repo_path(file)
        if path.startswith(NEVER_TOUCHED) or not file.is_file():
            continue
        text = file.read_text(encoding="utf-8")
        titled = titled_text(text, path)
        if titled == text:
            continue
        changed += 1
        print(path)
        if not args.check:
            file.write_text(titled, encoding="utf-8")
    print(f"{changed} file(s) {'to change' if args.check else 'changed'}")
    return 1 if args.check and changed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

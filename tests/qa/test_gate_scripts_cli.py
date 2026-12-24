"""The data-only QA scripts under `tools/qa` as the harness starts them.

The other QA tests call each script's `main(argv)` in-process
(`qa._gate_runs.run_gate`), so coverage measures them. This file keeps what
only a separate process proves: each script starts as `python <script>` with
its own directory first on `sys.path` (so `qa_sql` resolves as a sibling)
and parses its arguments (`--help` exits 0). And it keeps the scripts honest
about the one rule in-process runs cannot catch: a data-only script imports
only the standard library, `duckdb`, `yaml` and its siblings, never
`fabulexa_forge` (checking exporter output with the exporter's code would be
circular).
"""

from __future__ import annotations

import ast
import subprocess
import sys

import pytest

from qa._gate_runs import QA_TOOLS

#: The scripts whose docstring declares them data-only.
_DATA_ONLY = tuple(
    sorted(
        path.name
        for path in QA_TOOLS.glob("*.py")
        if "DATA-ONLY" in (ast.get_docstring(ast.parse(path.read_text("utf-8"))) or "")
    )
)

#: The modules a data-only script may import besides the standard library.
_ALLOWED = frozenset({"duckdb", "yaml", "qa_sql", "readme_sql"})


def test_the_data_only_scripts_are_the_known_ones() -> None:
    """The docstring scan finds the nine data-only scripts (an empty scan
    would make the tests below vacuous)."""
    assert _DATA_ONLY == (
        "label_free.py",
        "naming_review.py",
        "page_numbers.py",
        "profile.py",
        "readme_sql.py",
        "refs_resolve.py",
        "scd2_windows.py",
        "trace_domain.py",
        "zero_rows.py",
    )


@pytest.mark.parametrize("script", _DATA_ONLY)
def test_imports_only_data_only_modules(script: str) -> None:
    """Every import's top-level module is the standard library's, duckdb's,
    yaml's or a data-only sibling's."""
    tree = ast.parse((QA_TOOLS / script).read_text("utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0
    }
    foreign = imported - _ALLOWED - sys.stdlib_module_names
    assert foreign == set()


@pytest.mark.parametrize("script", _DATA_ONLY)
def test_starts_as_a_script(script: str) -> None:
    """`python tools/qa/<script> --help` exits 0 with a usage line: the script
    imports (its sibling included) and parses its arguments as a process."""
    proc = subprocess.run(
        [sys.executable, str(QA_TOOLS / script), "--help"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("usage:"), proc.stdout

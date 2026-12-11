"""The corrupter reads the conformance rules only through their public surface.

The impact oracles evaluate each check exactly as `validate` does, from the
one copy of each rule in `fabulexa_forge.reader.conformance`
(conformance.md § The rule surface the corrupter shares). That coupling is
by design and is public: no corrupter module imports a private (`_`) name
from the conformance module, so a rule the corrupter depends on cannot be
renamed as an internal detail.
"""

from __future__ import annotations

import ast
from pathlib import Path

import fabulexa_forge.corrupters

_CORRUPTERS = Path(fabulexa_forge.corrupters.__file__).parent
_CONFORMANCE = "fabulexa_forge.reader.conformance"


def conformance_imports() -> list[tuple[str, str]]:
    """Every (module file, name) a corrupter module imports from conformance."""
    found: list[tuple[str, str]] = []
    for path in sorted(_CORRUPTERS.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == _CONFORMANCE:
                rel = path.relative_to(_CORRUPTERS).as_posix()
                found += [(rel, alias.name) for alias in node.names]
    return found


def test_the_corrupter_imports_conformance_rules() -> None:
    """The scan finds the oracles' imports (an empty scan proves nothing)."""
    names = {name for _, name in conformance_imports()}
    assert {"check_c3_column", "check_c12_type", "records_by_kind"} <= names


def test_no_private_conformance_name_is_imported() -> None:
    """No corrupter module imports a `_` name from the conformance module."""
    private = [
        (rel, name) for rel, name in conformance_imports() if name.startswith("_")
    ]
    assert private == []

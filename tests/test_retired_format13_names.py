"""The format-13 names retired by the references-timelines-intervals sprint
stay retired under `src`, `tests` and `examples`.

`build_membership_intervals`, the `membership_intervals` derivation, the
`oncall` collection and the format-13 author collections
`membership__actor__appointments` and `membership__patient__visits` name
nothing that exists any more. `records__actor` is not retired: it is the live
`actor` type of the `history_series` fixture. The corrupt recipes run on the
bed world since fold-bed-world-recipes, so `examples/` is scanned too: an
author copying a recipe never meets a retired name.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCANNED_TREES = ("src", "tests", "examples")
_THIS_FILE = Path(__file__).resolve()
"""The guard names every retired token, so it is excluded from its own scan."""

RETIRED_TOKENS = (
    "build_membership_intervals",
    "membership_intervals",
    "oncall",
    "membership__actor__appointments",
    "membership__patient__visits",
)
RETIRED_PATTERN = re.compile(
    r"build_membership_intervals"
    r"|\bmembership_intervals\b"
    r"|oncall"
    r"|membership__actor__appointments"
    r"|membership__patient__visits"
)


def _scanned_files() -> list[Path]:
    """Every file under the scanned trees, bytecode caches and this guard
    excepted, in path order."""
    return sorted(
        path
        for tree in _SCANNED_TREES
        for path in (_REPO_ROOT / tree).rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and path.resolve() != _THIS_FILE
    )


def retired_name_hits(files: list[Path], root: Path) -> list[str]:
    """Every line of `files` matching the retired pattern, as
    `<path relative to root>:<line>: <matched token>`."""
    hits: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            hits.extend(
                f"{path.relative_to(root)}:{number}: {match.group(0)}"
                for match in RETIRED_PATTERN.finditer(line)
            )
    return hits


def test_no_retired_format13_name_under_src_tests_or_examples() -> None:
    """No file under `src`, `tests` or `examples` names a retired format-13
    token; each hit is reported by file and line."""
    hits = retired_name_hits(_scanned_files(), _REPO_ROOT)
    assert not hits, "retired format-13 names found:\n" + "\n".join(hits)


@pytest.mark.parametrize("token", RETIRED_TOKENS)
def test_pattern_matches_each_retired_token(token: str) -> None:
    """The pattern matches every retired token on its own."""
    assert RETIRED_PATTERN.search(f"x = {token}") is not None


@pytest.mark.parametrize(
    "text",
    [
        "a membership interval",
        "membership intervals",
        "membership__team__capacity__holders",
        "records__actor",
        "test_duplicate_membership_intervals_tie_deterministically",
    ],
)
def test_pattern_spares_live_terms(text: str) -> None:
    """The playback contract term "membership interval(s)", a live
    collection, the live `records__actor` and a test name embedding
    `membership_intervals` inside a longer identifier do not match."""
    assert RETIRED_PATTERN.search(text) is None


def test_hit_names_file_and_line(tmp_path: Path) -> None:
    """A planted retired token is reported with its file and line."""
    planted = tmp_path / "tests" / "test_planted.py"
    planted.parent.mkdir()
    planted.write_text("ok = 1\nname = 'oncall'\n", encoding="utf-8")
    assert retired_name_hits([planted], tmp_path) == ["tests/test_planted.py:2: oncall"]

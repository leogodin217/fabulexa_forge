"""The fold-builder goldens: `build_row_state_events_sql`, `build_state_at_sql`
and `build_membership_events_sql` for every kind and collection of the recipe
world and the spanning fixture equal their captured texts
(`golden/fold_sql/<world>/`), one `.sql` file each. The membership-events texts
were re-captured when the fold began always carrying `join_index`.

Each kind's builders take every one of its properties (as both scopes of the
row-state fold); `state_at` takes the sole branch's `slice_at` as its horizon;
each collection's builder takes every element field in column order. A golden
file holds the text followed by one newline. Under `ordered=True` each text equals
its golden; under `ordered=False` it equals the golden minus its trailing
`ORDER BY` clause (Claim 50, text half).

Regenerating a golden is explicit and never passes: see `_support.golden`.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.golden import assert_matches_golden_dir
from _support.spanning import write_spanning
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.derivations.membership_events import build_membership_events_sql
from fabulexa_forge.derivations.row_state_events import build_row_state_events_sql
from fabulexa_forge.derivations.state_at import build_state_at_sql
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable

    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

FOLD_SQL_GOLDEN_DIR = Path(__file__).parent / "golden" / "fold_sql"
"""Where the fold-text goldens live, one directory per world."""


def _write_spanning(dest: Path) -> None:
    """The positive spanning fixture."""
    write_spanning(dest, None)


WORLDS: dict[str, Callable[[Path], None]] = {
    "recipe": build_recipe_emit,
    "spanning": _write_spanning,
}
"""World name -> its emit writer."""


def kind_properties(sidecar: Sidecar, kind: str) -> frozenset[str]:
    """Every bare property name of `kind` (its `prop__` columns)."""
    return frozenset(
        column.name.removeprefix("prop__")
        for column in sidecar.columns(f"records__{kind}")
        if column.name.startswith("prop__")
    )


def element_fields(table: TableSpec) -> list[str]:
    """A membership table's element field names, in column order: `elem__<f>`
    and the `member__<f>__kind` / `__id` pair each name `f` once."""
    fields: dict[str, None] = {}
    for column in table.columns:
        if column.name.startswith("elem__"):
            fields[column.name.removeprefix("elem__")] = None
        elif column.name.startswith("member__"):
            fields[column.name.split("__")[1]] = None
    return list(fields)


def fold_texts(sidecar: Sidecar, *, ordered: bool) -> dict[str, str]:
    """Every fold-builder text of an emit, by golden file name.

    Args:
        sidecar: The emit's sidecar (single branch).
        ordered: Passed to every builder.

    Returns:
        `row_state_events__<kind>.sql` and `state_at__<kind>.sql` per kind,
        `membership_events__<owner>__<property>.sql` per collection.
    """
    (branch,) = sidecar.branches()
    texts: dict[str, str] = {}
    for kind in sidecar.record_kinds():
        properties = kind_properties(sidecar, kind)
        texts[f"row_state_events__{kind}.sql"] = build_row_state_events_sql(
            sidecar,
            branch.fork_path,
            kind,
            properties,
            properties,
            ordered=ordered,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        texts[f"state_at__{kind}.sql"] = build_state_at_sql(
            sidecar,
            branch.fork_path,
            kind,
            properties,
            branch.slice_at,
            ordered=ordered,
            record_identity=(),
        )
        for table in sidecar.membership_tables(kind):
            assert table.property is not None
            texts[f"membership_events__{kind}__{table.property}.sql"] = (
                build_membership_events_sql(
                    sidecar,
                    branch.fork_path,
                    kind,
                    table.property,
                    element_fields(table),
                    ordered=ordered,
                )
            )
    return texts


@pytest.mark.parametrize("world", WORLDS)
def test_fold_texts_match_golden(world: str, tmp_path: Path) -> None:
    """Each fold-builder text under `ordered=True` equals its golden `.sql` file."""
    WORLDS[world](tmp_path)
    with open_emit(tmp_path) as emit:
        texts = fold_texts(emit.sidecar, ordered=True)
    assert_matches_golden_dir(
        FOLD_SQL_GOLDEN_DIR / world,
        {name: f"{text}\n".encode() for name, text in texts.items()},
    )


def without_trailing_order_by(text: str) -> str:
    """`text` minus its trailing `ORDER BY` clause, which must close the
    statement at its outermost level (its parentheses balance)."""
    statement, separator, order_by = text.rpartition(" ORDER BY ")
    assert separator, "golden text has no ORDER BY"
    assert order_by.count("(") == order_by.count(")"), "ORDER BY is not trailing"
    return statement


@pytest.mark.parametrize("world", WORLDS)
def test_unordered_fold_texts_drop_the_golden_order_by(
    world: str, tmp_path: Path
) -> None:
    """Each fold-builder text under `ordered=False` equals its golden `.sql`
    text minus the trailing `ORDER BY` clause."""
    WORLDS[world](tmp_path)
    with open_emit(tmp_path) as emit:
        texts = fold_texts(emit.sidecar, ordered=False)
    golden_dir = FOLD_SQL_GOLDEN_DIR / world
    assert sorted(texts) == sorted(path.name for path in golden_dir.iterdir())
    for name, text in texts.items():
        golden = (golden_dir / name).read_text().removesuffix("\n")
        assert text == without_trailing_order_by(golden), name

"""The `history` values a property's declared type cannot read
(`derivations.unreadable_history`), over the typed world
(`_support.typed_world`), the spanning fixture and the bed world.

- `unreadable_properties` names exactly the pairs holding such a text at any
  instant, never a NULL, a leniently read text or a VARCHAR property, and
  reads nothing when no tracked property has another type.
- `text_carried_properties` names the same pairs and, on a marked bundle, those
  holding a text that is not the type's own.
- `build_unreadable_ids_sql` gives the records whose value in force at an
  instant is one.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from _support.corrupted_marker import mark_bundle
from _support.edited_emit import execute_recounted
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from _support.spanning import write_spanning
from _support.typed_places import (
    execute,
    write_world,
)
from _support.typed_world import CHANGED_AT, DAY_NS, TYPED_SLICE_AT
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.derivations import (
    require_single_branch,
    text_carried_properties,
    unreadable_properties,
)
from fabulexa_forge.derivations.unreadable_history import build_unreadable_ids_sql
from fabulexa_forge.reader.emit import Emit, open_emit
from fabulexa_forge.reader.errors import SidecarStructureError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def write_clean_world(dest: Path) -> None:
    """The conformant typed world."""
    write_world(dest, {})


def write_clean_spanning(dest: Path) -> None:
    """The conformant spanning fixture."""
    write_spanning(dest, None)


def unreadable_in(bundle: Path) -> frozenset[tuple[str, str]]:
    """`unreadable_properties` of a bundle."""
    with open_emit(bundle) as emit:
        return unreadable_properties(emit, require_single_branch(emit.sidecar))


def ids_at(bundle: Path, prop: str, at_sim_time: int) -> list[str]:
    """The gadgets `build_unreadable_ids_sql` selects, sorted."""
    with open_emit(bundle) as emit:
        sql = build_unreadable_ids_sql(
            emit.sidecar,
            require_single_branch(emit.sidecar),
            "gadget",
            prop,
            at_sim_time,
        )
        return sorted(str(record_id) for (record_id,) in emit.query(sql, ()))


def write_text_only(dest: Path) -> None:
    """An emit whose one tracked property is a VARCHAR."""
    row = structural_row("n0", 0, 0, 0, "listed", None)
    row["prop__body"] = "twelve"
    body = prop_column(
        "prop__body", "VARCHAR", history_tracked=True, temporal_class="tracked"
    )
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="note",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(body,),
            ),
        ),
        rows={
            "records__note": [row],
            "history": [history_row("note", "n0", "body", 0, "twelve")],
        },
    )


# ---------------------------------------------------------------------------
# unreadable_properties
# ---------------------------------------------------------------------------


def test_pairs_are_the_properties_holding_an_unreadable_text(tmp_path: Path) -> None:
    """One text anywhere on the tape is enough: `qty`'s is superseded, `due`'s
    in force at the end; `ok` is untouched."""
    bundle = write_world(
        tmp_path, {("g0", "qty", 0): "twelve", ("g2", "due", CHANGED_AT): "soon"}
    )

    assert unreadable_in(bundle) == {("gadget", "qty"), ("gadget", "due")}


@pytest.mark.nonconformant_emit(
    checks={"C6", "C18"},
    reason="a padded number, and a text no number reads as a lifecycle's state",
)
def test_readable_null_and_text_values_are_no_pair(tmp_path: Path) -> None:
    """A padded number DuckDB reads, a NULL, and a VARCHAR property's own text
    are not unreadable."""
    bundle = write_world(
        tmp_path,
        {
            ("g0", "qty", CHANGED_AT): " 7",
            ("g0", "state__sale", CHANGED_AT): "twelve",
        },
    )
    execute(
        bundle,
        "UPDATE history SET value = NULL WHERE property = 'price'"
        f" AND record_id = 'g1' AND sim_time = {CHANGED_AT}",
    )

    assert unreadable_in(bundle) == frozenset()


@pytest.mark.parametrize(
    "write",
    [
        pytest.param(write_clean_world, id="typed-world"),
        pytest.param(write_clean_spanning, id="spanning"),
        pytest.param(build_recipe_emit, id="bed-world"),
    ],
)
def test_conformant_emit_has_no_pair(
    tmp_path: Path, write: Callable[[Path], None]
) -> None:
    """No value of a conformant emit is unreadable."""
    write(tmp_path)

    assert unreadable_in(tmp_path) == frozenset()


@pytest.mark.parametrize(
    ("write", "scans"),
    [
        pytest.param(write_text_only, 0, id="text-only"),
        pytest.param(write_clean_world, 1, id="typed"),
    ],
)
def test_one_scan_only_for_a_typed_tracked_property(
    tmp_path: Path, write: Callable[[Path], None], scans: int
) -> None:
    """Six typed properties take one query; an emit tracking only text takes
    none."""
    write(tmp_path)

    with patch.object(Emit, "query", autospec=True, return_value=[]) as query:
        assert unreadable_in(tmp_path) == frozenset()

    assert query.call_count == scans


@pytest.mark.nonconformant_emit(
    checks={"C2"},
    reason="the sidecar declares a type that is no type name",
)
def test_type_that_is_no_type_name_is_refused(tmp_path: Path) -> None:
    """A tracked column whose declared type would leave its cast is refused by
    both functions, naming the type."""
    bad_type = "BIGINT) FROM x --"
    sidecar_path = write_world(tmp_path, {}) / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    (column,) = (
        column
        for table in sidecar["tables"]
        for column in table["columns"]
        if column["name"] == "prop__qty"
    )
    column["type"] = bad_type
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")

    with pytest.raises(SidecarStructureError) as scanned:
        unreadable_in(tmp_path)
    with pytest.raises(SidecarStructureError) as selected:
        ids_at(tmp_path, "qty", CHANGED_AT)

    assert bad_type in str(scanned.value)
    assert bad_type in str(selected.value)


@pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="numbers and booleans spelled as their types do not write them",
)
def test_untidy_text_is_carried_as_text_on_a_marked_bundle_only(tmp_path: Path) -> None:
    """A padded number and an upper-case boolean read as their type, so only a
    marked bundle, held to the type's own text, names them; a text no BIGINT
    reads is named on both."""
    bundle = write_world(
        tmp_path,
        {
            ("g0", "qty", CHANGED_AT): "twelve",
            ("g1", "price", CHANGED_AT): " 7",
            ("g2", "ok", CHANGED_AT): "TRUE",
        },
    )
    with open_emit(bundle) as emit:
        unmarked = text_carried_properties(emit, "trunk")
    with open_emit(mark_bundle(bundle)) as emit:
        marked = text_carried_properties(emit, "trunk")

    assert unmarked == {("gadget", "qty")}
    assert marked == {("gadget", "qty"), ("gadget", "price"), ("gadget", "ok")}


# ---------------------------------------------------------------------------
# build_unreadable_ids_sql
# ---------------------------------------------------------------------------


@pytest.fixture
def damaged(tmp_path: Path) -> Path:
    """`qty` unreadable on g0 from the change to day 15, on g1 until the
    change and on g2 from it; NULL on g3 from it."""
    bundle = write_world(
        tmp_path,
        {
            ("g0", "qty", CHANGED_AT): "twelve",
            ("g0", "qty", 15 * DAY_NS): "20",
            ("g1", "qty", 0): "few",
            ("g2", "qty", CHANGED_AT): "lots",
        },
    )
    execute(
        bundle,
        "UPDATE history SET value = NULL WHERE property = 'qty'"
        f" AND record_id = 'g3' AND sim_time = {CHANGED_AT}",
    )
    return bundle


@pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="last values that are unreadable, or that the records cell does not hold",
)
@pytest.mark.parametrize(
    ("at_sim_time", "ids"),
    [
        pytest.param(CHANGED_AT - 1, ["g1"], id="before-the-change"),
        pytest.param(CHANGED_AT, ["g0", "g2"], id="at-the-change"),
        pytest.param(15 * DAY_NS, ["g2"], id="after-a-readable-value"),
        pytest.param(TYPED_SLICE_AT, ["g2"], id="tape-end"),
    ],
)
def test_ids_are_the_records_whose_value_in_force_is_unreadable(
    damaged: Path, at_sim_time: int, ids: list[str]
) -> None:
    """The value in force at the instant, inclusive, decides: not an earlier
    nor a later one, and never a NULL."""
    assert ids_at(damaged, "qty", at_sim_time) == ids


@pytest.mark.nonconformant_emit(
    checks={"C6", "C23"},
    reason="a second copy of a record whose last value is unreadable",
)
def test_duplicated_record_is_one_id(tmp_path: Path) -> None:
    """Two records rows of one record select its id once."""
    bundle = write_world(tmp_path, {("g0", "qty", CHANGED_AT): "twelve"})
    execute_recounted(
        bundle,
        "INSERT INTO records__gadget"
        " SELECT * FROM records__gadget WHERE record_id = 'g0'",
    )

    assert ids_at(bundle, "qty", CHANGED_AT) == ["g0"]

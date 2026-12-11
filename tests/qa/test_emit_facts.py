"""Tests for the emit facts page, `tools/qa/emit_facts.py`.

Every emit is a builder emit: the three capacity/origin worlds
(`_support.capacity_origin_worlds`) and a one-type emit written here, on the
trunk or on the non-root surge branch (`_support.branches.SURGE_BRANCH`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from _support.branches import SURGE_BRANCH
from _support.capacity_origin_worlds import (
    MINUTE,
    write_gated_world,
    write_rate_per_world,
    write_shared_queue_world,
)
from _support.sidecar_builder import OriginDecl, TypeDecl, write_emit

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from qa._matrix_worlds import load_tool

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

emit_facts = load_tool("tools/qa/emit_facts.py", "qa_emit_facts")

#: The trunk entry the builder writes when given no branches, stated here.
_TRUNK: dict[str, object] = {
    "fork_path": "trunk",
    "parent": None,
    "slice_at": 100 * MINUTE,
    "replication": "",
}


def _world(tmp_path: Path, write: Callable[[Path], None]) -> Path:
    """`write`'s world in a fresh emit directory."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write(emit_dir)
    return emit_dir


def _item_emit(tmp_path: Path, branches: Sequence[Mapping[str, object]]) -> Path:
    """One listed type `item` with no rows, on `branches`."""
    item = TypeDecl(
        name="item", role="dimension", origins=(OriginDecl("listed", "listed"),)
    )
    return _world(
        tmp_path,
        lambda dest: write_emit(dest, types=(item,), rows={}, branches=branches),
    )


def _type(facts: Any, name: str) -> Any:
    """The type named `name` of the collected facts."""
    return next(t for t in facts.types if t.name == name)


def test_gated_world_reports_gated_server_and_ungated_desk(tmp_path: Path) -> None:
    """`server` is gated, unit capacity, with `prop__capacity__open` tracked;
    `desk` is not gated."""
    facts = emit_facts.collect_emit_facts(_world(tmp_path, write_gated_world))

    server = _type(facts, "server")
    desk = _type(facts, "desk")

    assert server.gated is True
    assert server.capacity_form == "units"
    assert "prop__capacity__open" in server.tracked_columns
    assert desk.gated is False
    assert desk.capacity_form == "units"
    assert _type(facts, "job").capacity_form is None


def test_rate_per_world_reports_origin_form_and_link(tmp_path: Path) -> None:
    """`trip`'s one origin reads form `rate_per` and link column `prop__rider`;
    the listed `rider` origin has no link."""
    facts = emit_facts.collect_emit_facts(_world(tmp_path, write_rate_per_world))

    assert _type(facts, "trip").origins == (
        ("rate_per:trip_requests", "rate_per", "prop__rider"),
    )
    assert _type(facts, "rider").origins == (("listed", "listed", None),)


def test_shared_queue_world_reports_shared_by_and_waiters(tmp_path: Path) -> None:
    """`nurse` and `doctor` share by ("zone", "skill"); the waiters membership
    table is listed with its 2 rows."""
    facts = emit_facts.collect_emit_facts(_world(tmp_path, write_shared_queue_world))

    assert _type(facts, "nurse").shared_by == ("zone", "skill")
    assert _type(facts, "doctor").shared_by == ("zone", "skill")
    assert _type(facts, "patient").shared_by is None
    assert [(t.name, t.rows) for t in facts.membership_tables] == [
        ("membership__doctor__capacity__holders", 0),
        ("membership__engine__queue__waiters", 2),
        ("membership__nurse__capacity__holders", 0),
    ]


def test_trunk_emit_reports_root_branch(tmp_path: Path) -> None:
    """A trunk emit: one branch, parent None, forked_at None, its slice_at;
    the supported version and the runtime start the world declares."""
    facts = emit_facts.collect_emit_facts(_world(tmp_path, write_gated_world))

    assert [
        (b.fork_path, b.parent, b.forked_at, b.slice_at) for b in facts.branches
    ] == [("trunk", None, None, 100 * MINUTE)]
    assert facts.base_format_version == SUPPORTED_BASE_FORMAT_VERSION
    assert facts.runtime_start == "2024-01-01T00:00:00+00:00"


def test_non_root_emit_reports_forked_at(tmp_path: Path) -> None:
    """A non-root branch emit reports its parent and forked_at, apart from its
    slice_at; an emit with no runtime anchor reports none."""
    facts = emit_facts.collect_emit_facts(_item_emit(tmp_path, [SURGE_BRANCH]))

    assert [
        (b.fork_path, b.parent, b.forked_at, b.slice_at) for b in facts.branches
    ] == [("trunk@surge", "trunk", 500, 1000)]
    assert facts.runtime_start is None


def test_empty_table_listed_apart(tmp_path: Path) -> None:
    """An emit whose tables are empty lists them under the empty tables."""
    facts = emit_facts.collect_emit_facts(_item_emit(tmp_path, [_TRUNK]))

    page = emit_facts.render_emit_facts(facts, "item")

    assert ("records__item", "records", 0) in [
        (t.name, t.category, t.rows) for t in facts.tables
    ]
    assert "Empty tables: `history`, `records__item`\n" in page


def test_render_page_names_every_fact(tmp_path: Path) -> None:
    """The page carries the identity lines, a census row per table, the type
    sections and the membership rows."""
    facts = emit_facts.collect_emit_facts(_world(tmp_path, write_shared_queue_world))

    page = emit_facts.render_emit_facts(facts, "shared")

    assert page.startswith("# shared\n")
    assert f"- base format {SUPPORTED_BASE_FORMAT_VERSION}\n" in page
    assert (
        f"- branch `trunk`: parent null, forked_at null, slice_at {100 * MINUTE}\n"
        in page
    )
    assert "| `membership__engine__queue__waiters` | membership | 2 |\n" in page
    assert "- shared_by: `zone`, `skill`\n" in page
    assert "  - `arrives:patients`: arrives\n" in page
    membership_section = page.split("## Membership tables\n", 1)[1]
    assert "| `membership__engine__queue__waiters` | 2 |\n" in membership_section


def test_render_is_byte_identical(tmp_path: Path) -> None:
    """Two renders of the same facts give the same bytes."""
    facts = emit_facts.collect_emit_facts(_world(tmp_path, write_rate_per_world))

    assert emit_facts.render_emit_facts(facts, "t") == emit_facts.render_emit_facts(
        facts, "t"
    )


def test_main_writes_page(tmp_path: Path) -> None:
    """`main` writes the rendered page and exits 0."""
    emit_dir = _world(tmp_path, write_gated_world)
    out = tmp_path / "facts" / "gated.md"

    code = emit_facts.main([str(emit_dir), "--title", "gated", "--out", str(out)])

    assert code == 0
    assert out.read_text(encoding="utf-8") == emit_facts.render_emit_facts(
        emit_facts.collect_emit_facts(emit_dir), "gated"
    )


def test_main_missing_sidecar_exits_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An emit with no `base.json` exits 3 with the reader's message on stderr."""
    emit_dir = _world(tmp_path, write_gated_world)
    (emit_dir / "base.json").unlink()

    code = emit_facts.main(
        [str(emit_dir), "--title", "t", "--out", str(tmp_path / "page.md")]
    )

    assert code == 3
    assert "base.json" in capsys.readouterr().err
    assert not (tmp_path / "page.md").exists()


def test_main_no_argument_exits_2() -> None:
    """No argument is a usage error: exit 2."""
    with pytest.raises(SystemExit) as exited:
        emit_facts.main([])

    assert exited.value.code == 2

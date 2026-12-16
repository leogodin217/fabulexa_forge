"""Tests for the orphans a rewritten `history.value` of a reference makes: which
id the new text names, the key its defect carries, and what the exports render
for it (`docs/architecture/corrupters.md` § Orphan keys).

Runs on the ticket world (`_write_tickets`): an engine kind whose tickets carry
three tracked references, `owner` (fixed), `buyer` (any-kind, declaring `owner`
alone) and `about` (any-kind, declaring `owner` and `site`), and a tracked text
`note`. Each series names owner 1 from day 0, the target from day 10 (day 12 on
t02) and owner 2 from day 15, the records cell's. Most tests rewrite the middle
text, so the bundle still conforms and can be corrupted again.

The target is the owner at index 17, whose key is the eighteenth: each integer
has one exchange of two digits, 71 and 81, whatever the draw. Expected keys are
stated, never computed with the source's own slip functions; bundles are read
straight from their files.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.base_export import export_base_table
from _support.corrupt_runs import dangle_record_reference, delete_record, run_corrupt
from _support.dimensional_export import (
    dimensional_config,
    export_dimensional_tables,
    records_dim,
)
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.source_export import compile_source_window

from fabulexa_forge.cli import main
from fabulexa_forge.corrupters.operations._history_references import (
    read_reference_text,
)
from fabulexa_forge.derivations.properties import fold_property_exprs
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import ColumnSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

pytestmark = pytest.mark.conformant_emits

_DAY_NS = 86_400 * 10**9
_MIDDLE_AT = {"t01": 10 * _DAY_NS, "t02": 12 * _DAY_NS}
"""When each ticket's references start naming the target."""
_LAST_AT = 15 * _DAY_NS
_SLICE_AT = 20 * _DAY_NS

_TICKET = "engine__ticket"
_OWNERS = 20
_SITES = 3
_TARGET = 17
"""The `record_index` of the owner the middle texts name."""

_PREFIX = {"owner": "", "note": "", "buyer": "owner:", "about": "owner:"}
"""What each tracked property's text writes before the id."""

_KEY_SPACES: dict[str, dict[str, object]] = {
    "BIGINT": key_space("counter", prefix="", width=0, start=1),
    "VARCHAR": key_space("counter", prefix="PAT_", width=6, start=1),
    "UUID": key_space("uuid"),
}

_FIRST_SLIP: dict[str, object] = {
    "BIGINT": 81,
    "VARCHAR": "APT_000018",
    "UUID": "00000108-0000-4000-8000-000000000018",
}
"""The target's key after its first exchange of two unequal neighbours: the slip
of a mutation that draws no position."""


def _key_text(key_type: str, index: int) -> str:
    """The `presentation_id` of the record at `index`, as DuckDB text."""
    number = index + 1
    return {
        "BIGINT": str(number),
        "VARCHAR": f"PAT_{number:06d}",
        "UUID": f"{number:08d}-0000-4000-8000-{number:012d}",
    }[key_type]


def _records(
    prefix: str, count: int, key_type: str, renamed: Mapping[int, str]
) -> list[dict[str, object]]:
    """`count` keyed records `<prefix>00`.., created at 0; `renamed` gives the
    ids at some indexes."""
    return [
        {
            **structural_row(
                renamed.get(index, f"{prefix}{index:02d}"), index, 0, 0, "listed", None
            ),
            "presentation_id": _key_text(key_type, index),
        }
        for index in range(count)
    ]


def _ticket_kind() -> EngineKindDecl:
    """The ticket kind (module docstring)."""
    return EngineKindDecl(
        name=_TICKET,
        role="fact",
        description="A ticket about an owner or a site",
        columns=(
            *reference_columns(
                "owner", "owner", history_tracked=True, temporal_class="tracked"
            ),
            *any_kind_reference_columns(
                "buyer", ("owner",), history_tracked=True, temporal_class="tracked"
            ),
            *any_kind_reference_columns(
                "about",
                ("owner", "site"),
                history_tracked=True,
                temporal_class="tracked",
            ),
            prop_column(
                "prop__note", "VARCHAR", history_tracked=True, temporal_class="tracked"
            ),
        ),
    )


def _write_tickets(dest: Path, key_type: str, renamed: Mapping[int, str]) -> Path:
    """Write the ticket world into `dest` (created).

    Args:
        dest: The emit directory.
        key_type: The owners' and sites' `presentation_id` type, a key of
            `_KEY_SPACES`.
        renamed: Owner `record_index` -> its id, where not `own<index>`.

    Returns:
        `dest`.
    """
    dest.mkdir()
    owners = _records("own", _OWNERS, key_type, renamed)
    target = str(owners[_TARGET]["record_id"])
    tickets = [
        {
            **structural_row(ticket, index, 0, _LAST_AT, "engine", None),
            "prop__owner": "own02",
            "ref_index__owner": 2,
            "prop__buyer": "own02",
            "ref_kind__buyer": "owner",
            "ref_index__buyer": 2,
            "prop__about": "own02",
            "ref_kind__about": "owner",
            "ref_index__about": 2,
            "prop__note": "own02",
        }
        for index, ticket in enumerate(_MIDDLE_AT)
    ]
    history = [
        history_row(_TICKET, ticket, name, at, prefix + record_id)
        for ticket, middle_at in _MIDDLE_AT.items()
        for name, prefix in _PREFIX.items()
        for at, record_id in ((0, "own01"), (middle_at, target), (_LAST_AT, "own02"))
    ]
    claim = {"key": partition_key(_KEY_SPACES[key_type])}
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=tuple(
            TypeDecl(
                name=name,
                role="dimension",
                origins=listed,
                presentation_id_type=key_type,
            )
            for name in ("owner", "site")
        ),
        engine_kinds=(_ticket_kind(),),
        rows={
            "records__owner": owners,
            "records__site": _records("sit", _SITES, key_type, {}),
            f"records__{_TICKET}": tickets,
            "history": history,
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": _SLICE_AT,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "presentation_keys": {"owner": claim, "site": claim},
        },
    )
    return dest


def _mutate(
    where: Mapping[str, object], mutation: Mapping[str, object]
) -> dict[str, object]:
    """A mutate_cells over every `history.value` `where` selects."""
    return {
        "kind": "mutate_cells",
        "target": {"table": "history", "columns": ["value"], "where": dict(where)},
        "amount": {"rate": 1.0},
        "mutation": dict(mutation),
    }


def _rewrite(ticket: str, name: str, text: str, new_text: str) -> dict[str, object]:
    """A sentinel writing `new_text` over the one value `text` of a series."""
    return _mutate(
        {"record_id": ticket, "property": name, "value": text},
        {"kind": "sentinel", "value": new_text},
    )


def _mistype_owner(ticket: str) -> dict[str, object]:
    """A mistype_reference upper-casing `ticket`'s `prop__owner` id."""
    return {
        "kind": "mistype_reference",
        "target": {
            "table": f"records__{_TICKET}",
            "where": {"record_id": ticket},
            "columns": ["prop__owner"],
        },
        "amount": {"count": 1},
        "mutation": {"kind": "case", "form": "upper"},
    }


def _dangle_owner(ticket: str) -> dict[str, object]:
    """A dangle_reference of `ticket`'s `prop__owner` id."""
    return dangle_record_reference(f"records__{_TICKET}", ticket, "prop__owner")


def _defects(bundle: Path) -> list[dict[str, object]]:
    """The defects of `bundle`'s defects.json."""
    manifest = json.loads((bundle / "defects.json").read_text(encoding="utf-8"))
    defects: list[dict[str, object]] = manifest["defects"]
    return defects


def _recorded(bundle: Path) -> list[dict[str, object]]:
    """The orphan keys the last run recorded in base.json."""
    sidecar = json.loads((bundle / "base.json").read_text(encoding="utf-8"))
    keys: list[dict[str, object]] = sidecar["forge_corruption"][-1].get(
        "orphan_keys", []
    )
    return keys


def _history_rows(bundle: Path, sql: str) -> list[tuple[object, ...]]:
    """One query's rows over `bundle`'s run.duckdb."""
    with duckdb.connect(str(bundle / "run.duckdb"), read_only=True) as conn:
        return conn.execute(sql).fetchall()


def _orphan(
    kind: str, record_id: str, index: int, presentation_id: object
) -> dict[str, object]:
    """An orphan key as base.json and defects.json write it."""
    key: dict[str, object] = {
        "kind": kind,
        "record_id": record_id,
        "record_index": index,
    }
    if presentation_id is not None:
        key["presentation_id"] = presentation_id
    return key


def _exchanged(text: str) -> set[object]:
    """Every text one exchange of two unequal neighbours makes of `text`, none
    moving a hyphen."""
    return {
        text[:at] + text[at + 1] + text[at] + text[at + 2 :]
        for at in range(len(text) - 1)
        if text[at] != text[at + 1] and "-" not in text[at : at + 2]
    }


# ---------------------------------------------------------------------------
# Which record a text names
# ---------------------------------------------------------------------------


def _reference_spec(
    references: str | None, references_kinds: tuple[str, ...] | None
) -> ColumnSpec:
    """A tracked reference `prop__ref`: fixed to `references`, or any-kind over
    `references_kinds`."""
    return ColumnSpec(
        name="prop__ref",
        type="VARCHAR",
        references=references,
        history_tracked=True,
        temporal_class="tracked",
        references_kind_column=None if references_kinds is None else "ref_kind__ref",
        references_kinds=references_kinds,
    )


@pytest.mark.parametrize(
    "col",
    [
        pytest.param(_reference_spec("owner", None), id="fixed"),
        pytest.param(_reference_spec(None, ("owner",)), id="one-kind"),
        pytest.param(_reference_spec(None, ("owner", "site")), id="two-kinds"),
    ],
)
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("owner:own01", id="colon"),
        pytest.param("owner:own:01", id="two-colons"),
        pytest.param("lorry:own01", id="undeclared-kind"),
        pytest.param(":own01", id="empty-kind"),
        pytest.param("owner:", id="empty-id"),
        pytest.param("", id="empty"),
        pytest.param("own01", id="no-colon"),
    ],
)
def test_the_corrupter_reads_a_text_as_the_exports_do(
    col: ColumnSpec, text: str
) -> None:
    """The corrupter's read of a reference's text and the exports' SQL one name
    the same kind and id; a kind the column does not declare is None to the
    corrupter alone, and a fixed reference's kind is the column's own."""
    exprs = fold_property_exprs(col, '"v"')
    selected = ", ".join(f'{expr} AS "{name}"' for expr, name in exprs)
    with duckdb.connect() as conn:
        row = conn.execute(
            f"SELECT {selected} FROM (SELECT CAST(? AS VARCHAR) AS v)", [text]
        ).fetchone()
    assert row is not None
    exported = dict(zip((name for _expr, name in exprs), row, strict=True))

    if col.references_kinds is None:
        kind = col.references
    else:
        kind = exported["ref_kind__ref"]
        if kind not in col.references_kinds:
            kind = None
    assert read_reference_text(text, col) == (kind, exported["prop__ref"])


# ---------------------------------------------------------------------------
# Which texts orphan an id
# ---------------------------------------------------------------------------

_SLIPPED = (71, 81)
"""The target's index and key, each with its two digits exchanged."""

_NEXT_FREE_SITE = (_SITES, None)
"""The first index above the live sites', and no key."""


@pytest.mark.parametrize(
    ("name", "new_text", "orphan"),
    [
        pytest.param("owner", "own03", None, id="fixed-live"),
        pytest.param("owner", "ghost", ("owner", "ghost", *_SLIPPED), id="fixed-none"),
        pytest.param("owner", "", ("owner", "", *_SLIPPED), id="fixed-empty"),
        pytest.param(
            "owner",
            "owner:own03",
            ("owner", "owner:own03", *_SLIPPED),
            id="fixed-colon-is-text",
        ),
        pytest.param("about", "site:sit01", None, id="any-live"),
        pytest.param(
            "about", "owner:ghost", ("owner", "ghost", *_SLIPPED), id="any-same-kind"
        ),
        pytest.param(
            "about",
            "site:ghost",
            ("site", "ghost", *_NEXT_FREE_SITE),
            id="any-other-kind",
        ),
        pytest.param(
            "about", "owner:a:b", ("owner", "a:b", *_SLIPPED), id="any-first-colon"
        ),
        pytest.param("about", "owner:", ("owner", "", *_SLIPPED), id="any-empty-id"),
        pytest.param("about", "oredr:own17", None, id="any-unknown-kind"),
        pytest.param("about", f"{_TICKET}:ghost", None, id="any-undeclared-kind"),
        pytest.param("buyer", "site:ghost", None, id="sole-undeclared-kind"),
        pytest.param("buyer", "n/a", ("owner", "n/a", *_SLIPPED), id="sole-no-colon"),
        pytest.param("buyer", "", ("owner", "", *_SLIPPED), id="sole-empty"),
        pytest.param("buyer", "own03", None, id="sole-no-colon-live"),
        pytest.param("about", "n/a", None, id="several-no-colon"),
        pytest.param("about", "own03", None, id="several-no-colon-live-id"),
        pytest.param("note", "ghost", None, id="not-a-reference"),
    ],
)
def test_a_rewritten_text_orphans_the_id_it_names(
    tmp_path: Path,
    name: str,
    new_text: str,
    orphan: tuple[str, str, int, object] | None,
) -> None:
    """The defect carries the key of the id the new text names when no record of
    that kind holds it, and base.json records that key alone; a text naming a
    live record or no kind the column can name, and a text that is no
    reference, carry none. The bundle opens either way."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [_rewrite("t01", name, _PREFIX[name] + "own17", new_text)],
        tmp_path / "out",
        3,
    )

    expected = [] if orphan is None else [_orphan(*orphan)]
    (defect,) = _defects(out)
    assert defect["class"] == "sentinel_value"
    assert [defect[member] for member in defect if member == "orphan_key"] == expected
    assert _recorded(out) == expected
    with open_emit(out) as emit:
        assert len(emit.sidecar.orphan_keys) == len(expected)


# ---------------------------------------------------------------------------
# Every mutation kind a history value takes
# ---------------------------------------------------------------------------

_EVERY_MUTATION: dict[str, tuple[dict[str, object], str, str]] = {
    "sentinel": ({"kind": "sentinel", "value": "ghost"}, "own17", "ghost"),
    "typo": ({"kind": "typo"}, "zq", "qz"),
    "case": ({"kind": "case", "form": "lower"}, "OWN17", "own17"),
    "whitespace": ({"kind": "whitespace", "where": "trailing"}, "own17", "own17 "),
    "truncate": ({"kind": "truncate", "max_length": 2}, "own17", "ow"),
    "mojibake": ({"kind": "mojibake"}, "Zoé", "ZoÃ©"),
    "format_dirt": ({"kind": "format_dirt"}, "1718", "1,718"),
}
"""Each kind that can make a new id: its mutation, the target's id and the id it
makes of it."""


@pytest.mark.parametrize("key_type", list(_KEY_SPACES))
@pytest.mark.parametrize("mutation_kind", list(_EVERY_MUTATION))
def test_each_mutation_slips_the_key_of_the_id_it_replaced(
    tmp_path: Path, mutation_kind: str, key_type: str
) -> None:
    """The orphan's index is the target's with its digits exchanged. A text key
    takes `case` and `whitespace` as the id does; every other mutation, and
    every other type, exchanges two neighbours, at the first position for a
    mutation that draws none."""
    mutation, target, new_id = _EVERY_MUTATION[mutation_kind]
    source = _write_tickets(tmp_path / "src", key_type, {_TARGET: target})
    where = {"record_id": "t01", "property": "owner", "value": target}
    out = run_corrupt(source, [_mutate(where, mutation)], tmp_path / "out", 3)

    presentation_ids = {_FIRST_SLIP[key_type]}
    if key_type == "VARCHAR" and mutation_kind == "case":
        presentation_ids = {"pat_000018"}
    elif key_type == "VARCHAR" and mutation_kind == "whitespace":
        presentation_ids = {"PAT_000018 "}
    elif key_type != "BIGINT" and mutation_kind == "typo":
        presentation_ids = _exchanged(_key_text(key_type, _TARGET))

    (defect,) = _defects(out)
    key = defect["orphan_key"]
    assert isinstance(key, dict)
    assert key["presentation_id"] in presentation_ids
    assert key == _orphan("owner", new_id, 71, key["presentation_id"])
    assert _recorded(out) == [key]


@pytest.mark.parametrize(
    ("mutation", "renamed", "drawn"),
    [
        pytest.param({"kind": "typo"}, {_TARGET: "zq", 16: "qz"}, {"qz"}, id="typo"),
        pytest.param({"kind": "resample"}, {}, {"own01", "own02"}, id="resample"),
    ],
)
def test_a_mutation_that_lands_on_a_live_record_makes_no_orphan(
    tmp_path: Path,
    mutation: dict[str, object],
    renamed: dict[int, str],
    drawn: set[str],
) -> None:
    """A typo that spells another owner's id, and a value resampled from the
    series, name live records: no key is carried and none recorded."""
    source = _write_tickets(tmp_path / "src", "BIGINT", renamed)
    target = renamed.get(_TARGET, "own17")
    where = {"record_id": "t01", "property": "owner", "value": target}
    out = run_corrupt(source, [_mutate(where, mutation)], tmp_path / "out", 3)

    ((value,),) = _history_rows(
        out,
        "SELECT value FROM history WHERE record_id = 't01' AND property = 'owner'"
        f" AND sim_time = {_MIDDLE_AT['t01']}",
    )
    assert value in drawn
    (defect,) = _defects(out)
    assert "orphan_key" not in defect
    assert _recorded(out) == []


@pytest.mark.parametrize(
    ("name", "text", "orphan"),
    [
        pytest.param("buyer", "ow", ("owner", "ow", *_SLIPPED), id="sole-kind"),
        pytest.param("about", "ow", None, id="several-kinds"),
    ],
)
def test_a_truncated_any_kind_text_loses_its_colon(
    tmp_path: Path,
    name: str,
    text: str,
    orphan: tuple[str, str, int, object] | None,
) -> None:
    """`owner:own17` cut to two characters is an id of the one declared kind,
    or of no kind where the column declares two."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    where = {"record_id": "t01", "property": name, "value": "owner:own17"}
    out = run_corrupt(
        source,
        [_mutate(where, {"kind": "truncate", "max_length": len(text)})],
        tmp_path / "out",
        3,
    )

    (defect,) = _defects(out)
    assert defect.get("orphan_key") == (None if orphan is None else _orphan(*orphan))


def _named_owner(name: str, text: str) -> tuple[str, str] | None:
    """The (kind, id) a ticket property's text names, None for none."""
    if name == "note":
        return None
    if name == "owner":
        return "owner", text
    kind, colon, record_id = text.partition(":")
    if not colon:
        return ("owner", text) if name == "buyer" else None
    declared = ("owner",) if name == "buyer" else ("owner", "site")
    return (kind, record_id) if kind in declared else None


@pytest.mark.parametrize(
    "mutation",
    [
        *(
            pytest.param(mutation, id=kind)
            for kind, (mutation, _target, _new_id) in _EVERY_MUTATION.items()
        ),
        pytest.param({"kind": "resample"}, id="resample"),
        pytest.param({"kind": "truncate", "max_length": 6}, id="truncate-to-kind"),
        pytest.param({"kind": "case", "form": "upper"}, id="case-upper"),
        pytest.param({"kind": "whitespace", "where": "leading"}, id="leading-space"),
    ],
)
def test_every_mutation_over_the_whole_history_exits_0(
    tmp_path: Path, mutation: dict[str, object], capsys: pytest.CaptureFixture[str]
) -> None:
    """`corrupt` rewrites every `history` value, the last ones included, and
    exits 0. Over the written values, exactly the (kind, id) pairs that name no
    record are recorded, each once, no index or key held by a live record or
    shared; the defects carry every recorded key and no other."""
    target = _EVERY_MUTATION.get(str(mutation["kind"]), ({}, "own17", ""))[1]
    source = _write_tickets(tmp_path / "src", "VARCHAR", {_TARGET: target})
    out = tmp_path / "out"
    config = tmp_path / "corrupt.yaml"
    operation = _mutate({"kind": _TICKET}, mutation)
    config.write_text(json.dumps({"seed": 5, "operations": [operation]}))
    code = main(["corrupt", str(source), "--config", str(config), "--out", str(out)])
    assert code == 0, capsys.readouterr().err

    live = {
        kind: _history_rows(
            out, f"SELECT record_id, record_index, presentation_id FROM records__{kind}"
        )
        for kind in ("owner", "site")
    }
    named = {
        _named_owner(str(name), str(value))
        for name, value in _history_rows(out, "SELECT property, value FROM history")
    } - {None}
    orphans = {
        pair for pair in named if pair and pair[1] not in {r[0] for r in live[pair[0]]}
    }
    recorded = _recorded(out)
    assert len(recorded) == len(orphans)
    assert {(key["kind"], key["record_id"]) for key in recorded} == orphans
    for position, column in ((1, "record_index"), (2, "presentation_id")):
        for kind, rows in live.items():
            keys = [key[column] for key in recorded if key["kind"] == kind]
            assert len(set(keys)) == len(keys)
            assert not {row[position] for row in rows}.intersection(keys)
    carried = [d["orphan_key"] for d in _defects(out) if "orphan_key" in d]
    assert all(key in recorded for key in carried)
    assert all(key in carried for key in recorded)


# ---------------------------------------------------------------------------
# Which key an orphan takes
# ---------------------------------------------------------------------------


def _history_defect(bundle: Path) -> dict[str, object]:
    """The one `sentinel_value` defect's orphan key."""
    (key,) = (
        defect["orphan_key"]
        for defect in _defects(bundle)
        if defect["class"] == "sentinel_value"
    )
    assert isinstance(key, dict)
    return key


@pytest.mark.parametrize(
    ("first", "orphan"),
    [
        pytest.param(
            delete_record("records__owner", "own05"),
            ("owner", "own05", 5, 6),
            id="deleted",
        ),
        pytest.param(
            _dangle_owner("t02"),
            ("owner", "__dangling__0", -1, -1),
            id="dangled",
        ),
        pytest.param(
            _mistype_owner("t02"),
            # Index 2 and key 3 have no digits to exchange: the last is struck
            # again.
            ("owner", "OWN02", 22, 33),
            id="mistyped",
        ),
    ],
)
def test_an_id_this_run_recorded_keeps_its_key(
    tmp_path: Path, first: dict[str, object], orphan: tuple[str, str, int, object]
) -> None:
    """A history value set to an id an earlier operation of the run deleted,
    dangled or mistyped carries that id's key, the only one recorded."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [first, _rewrite("t01", "owner", "own17", orphan[1])],
        tmp_path / "out",
        3,
    )

    assert _history_defect(out) == _orphan(*orphan)
    assert _recorded(out) == [_orphan(*orphan)]
    with open_emit(out) as emit:
        assert len(emit.sidecar.orphan_keys) == 1


def test_values_that_name_one_orphan_share_its_key(tmp_path: Path) -> None:
    """Every middle reference text of both tickets set to one id, across the
    three references: one key, carried by all six defects."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [
            _mutate(
                {"property": name, "value": _PREFIX[name] + "own17"},
                {"kind": "sentinel", "value": _PREFIX[name] + "ghost"},
            )
            for name in ("owner", "buyer", "about")
        ],
        tmp_path / "out",
        3,
    )

    key = _orphan("owner", "ghost", *_SLIPPED)
    assert [defect["orphan_key"] for defect in _defects(out)] == [key] * 6
    assert _recorded(out) == [key]


def test_a_resampled_value_lands_on_a_deleted_record(tmp_path: Path) -> None:
    """With owners 1 and 17 deleted, resampling the last value (2) draws one of
    them: the defect carries the deleted record's own key."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    where = {"record_id": "t01", "property": "owner", "value": "own02"}
    out = run_corrupt(
        source,
        [
            delete_record("records__owner", "own01"),
            delete_record("records__owner", "own17"),
            _mutate(where, {"kind": "resample"}),
        ],
        tmp_path / "out",
        3,
    )

    deleted = [_orphan("owner", "own01", 1, 2), _orphan("owner", "own17", 17, 18)]
    (defect,) = (d for d in _defects(out) if d["class"] == "resampled_value")
    assert defect["orphan_key"] in deleted
    assert sorted(_recorded(out), key=lambda key: str(key["record_id"])) == deleted


def test_an_earlier_runs_orphan_keeps_its_key(tmp_path: Path) -> None:
    """A second run whose history value lands on the first run's orphan carries
    the first run's key and records none; the bundle opens with that one key."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    first = run_corrupt(
        source, [_rewrite("t01", "owner", "own17", "ghost")], tmp_path / "first", 3
    )
    second = run_corrupt(
        first,
        [_rewrite("t02", "buyer", "owner:own17", "ghost")],
        tmp_path / "second",
        3,
    )

    key = _orphan("owner", "ghost", *_SLIPPED)
    assert _recorded(first) == [key]
    assert _history_defect(second) == key
    assert _recorded(second) == []
    with open_emit(second) as emit:
        (recorded,) = emit.sidecar.orphan_keys.values()
    assert (recorded.record_index, recorded.presentation_id) == _SLIPPED


@pytest.mark.parametrize("chained", [False, True], ids=["one-run", "two-runs"])
def test_a_key_is_slipped_from_an_orphans_key(tmp_path: Path, chained: bool) -> None:
    """A value that named an orphan and is rewritten again takes a slip of the
    orphan's key: 71 gives back the live 17, so its last digit is struck again,
    and 81 likewise."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    ghost = _rewrite("t01", "owner", "own17", "ghost")
    spook = _rewrite("t01", "owner", "ghost", "spook")
    if chained:
        first = run_corrupt(source, [ghost], tmp_path / "first", 3)
        out = run_corrupt(first, [spook], tmp_path / "out", 3)
    else:
        out = run_corrupt(source, [ghost, spook], tmp_path / "out", 3)

    key = _orphan("owner", "spook", 711, 811)
    assert key in [defect.get("orphan_key") for defect in _defects(out)]
    assert key in _recorded(out)


def test_an_old_value_that_named_nothing_gives_the_next_free_index(
    tmp_path: Path,
) -> None:
    """Two texts whose kind part an earlier operation broke, then set to two new
    ids: each takes the next index above the live owners', and no key."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [
            _rewrite("t01", "about", "owner:own17", "oredr:own17"),
            _rewrite("t01", "about", "oredr:own17", "owner:ghost"),
            _rewrite("t02", "about", "owner:own17", "n/a"),
            _rewrite("t02", "about", "n/a", "owner:spook"),
        ],
        tmp_path / "out",
        3,
    )

    assert sorted(_recorded(out), key=lambda key: str(key["record_id"])) == [
        _orphan("owner", "ghost", _OWNERS, None),
        _orphan("owner", "spook", _OWNERS + 1, None),
    ]


@pytest.mark.parametrize(
    ("break_owner", "orphan"),
    [
        pytest.param(_mistype_owner, ("owner", "OWN02", 22, 33), id="mistyped"),
        pytest.param(_dangle_owner, ("owner", "__dangling__0", -1, -1), id="dangled"),
    ],
)
def test_a_history_value_leaves_an_orphan_to_its_operation(
    tmp_path: Path,
    break_owner: Callable[[str], dict[str, object]],
    orphan: tuple[str, str, int, object],
) -> None:
    """A history value set to an orphan `mistype_reference` or
    `dangle_reference` made does not keep a later operation of that kind from
    reaching the same id: both tickets' cells name it, under one key."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [
            break_owner("t01"),
            _rewrite("t01", "owner", "own17", orphan[1]),
            break_owner("t02"),
        ],
        tmp_path / "out",
        3,
    )

    assert _history_rows(
        out, f"SELECT record_id, prop__owner FROM records__{_TICKET} ORDER BY 1"
    ) == [("t01", orphan[1]), ("t02", orphan[1])]
    assert [defect["orphan_key"] for defect in _defects(out)] == [_orphan(*orphan)] * 3
    assert _recorded(out) == [_orphan(*orphan)]


def test_a_later_dangle_avoids_a_history_values_orphan(tmp_path: Path) -> None:
    """A history value set to a dangle's first sentinel keeps its slipped key;
    the run's dangle takes the next sentinel."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [
            _rewrite("t01", "owner", "own17", "__dangling__0"),
            _dangle_owner("t02"),
        ],
        tmp_path / "out",
        3,
    )

    assert _history_defect(out) == _orphan("owner", "__dangling__0", *_SLIPPED)
    assert {key["record_id"] for key in _recorded(out)} == {
        "__dangling__0",
        "__dangling__1",
    }


# ---------------------------------------------------------------------------
# What the exports render
# ---------------------------------------------------------------------------

_PRESENTATION = {"owner": "presentation_id", "site": "presentation_id"}
_INDEX = {"owner": "record_index", "site": "record_index"}


def _rendered_key(key_type: str, value: object) -> object:
    """A rendered key as base.json writes it: a UUID as its text."""
    return str(value) if key_type == "UUID" and value is not None else value


def _broken(tmp_path: Path, key_type: str, rewrites: Sequence[tuple[str, str]]) -> Path:
    """The ticket world with t01's middle text of each (property, new text)
    rewritten."""
    return run_corrupt(
        _write_tickets(tmp_path / "src", key_type, {}),
        [_rewrite("t01", n, _PREFIX[n] + "own17", text) for n, text in rewrites],
        tmp_path / "out",
        3,
    )


_NAMED_TEXTS = (("owner", "ghost"), ("buyer", "ghost"), ("about", "owner:ghost"))
"""One text per reference, each naming the one orphan `ghost`."""


@pytest.mark.parametrize("key_type", list(_KEY_SPACES))
def test_base_renders_the_recorded_key_at_every_instant(
    tmp_path: Path, key_type: str
) -> None:
    """At each distinct history instant t01's references show owner 1, then the
    orphan's recorded index and key, then owner 2, as at the tape's end; t02
    shows its own trail. No compile draws a notice."""
    out = _broken(tmp_path, key_type, _NAMED_TEXTS)
    instants = [
        row[0]
        for row in _history_rows(
            out, "SELECT DISTINCT sim_time FROM history ORDER BY 1"
        )
    ]
    assert instants == [0, 10 * _DAY_NS, 12 * _DAY_NS, 15 * _DAY_NS]

    def live(index: int) -> tuple[object, object]:
        text = _key_text(key_type, index)
        return index, int(text) if key_type == "BIGINT" else text

    orphan = (71, _FIRST_SLIP[key_type])
    t01 = [live(1), orphan, orphan, live(2), live(2)]
    t02 = [live(1), live(1), live(_TARGET), live(2), live(2)]
    for position, slice_at in enumerate([*instants, None]):
        config: dict[str, object] = {
            "title": "Test export",
            "mode": "base",
            "keys": _PRESENTATION,
        }
        if slice_at is not None:
            config["base"] = {"slice_at": slice_at}
        table = export_base_table(out, config, _TICKET)
        assert table.unrenderable == []
        for name in ("owner", "buyer", "about"):
            assert table.types[f"prop__{name}"] == key_type
            indexes = table.column(f"{name}_key")
            keys = table.column(f"prop__{name}")
            for ticket, trail in (("t01", t01), ("t02", t02)):
                shown = indexes[ticket], _rendered_key(key_type, keys[ticket])
                assert shown == trail[position], (name, ticket, slice_at)


_WINDOW = Window(index=1, start_ns=9 * _DAY_NS, end_ns=13 * _DAY_NS, label="w1")
"""A source window that holds both middle changes and ends before the last."""


def _source_config(keys: Mapping[str, str]) -> dict[str, object]:
    """A source export of the tickets' references under `keys`."""
    return {
        "title": "Test export",
        "mode": "source",
        "keys": dict(keys),
        "source": {"tables": [{"name": "tickets", "kind": _TICKET}]},
    }


@pytest.mark.parametrize("key_type", list(_KEY_SPACES))
@pytest.mark.parametrize("keys", [_PRESENTATION, _INDEX], ids=["key", "index"])
def test_a_source_window_renders_the_recorded_key(
    tmp_path: Path, keys: dict[str, str], key_type: str
) -> None:
    """In a drip window after the rewritten change, each of t01's references
    shows the orphan's key in the elected surface, without a notice."""
    out = _broken(tmp_path, key_type, _NAMED_TEXTS)
    tables = compile_source_window(out, _source_config(keys), _WINDOW)

    surface = "BIGINT" if keys is _INDEX else key_type
    expected = 71 if keys is _INDEX else _FIRST_SLIP[key_type]
    (row,) = (row for row in tables.rows["tickets"] if row["id"] == "t01")
    for name in ("owner", "buyer", "about"):
        assert tables.types["tickets"][name] == surface
        assert _rendered_key(surface, row[name]) == expected
    assert tables.unrenderable == []


_UNNAMED_TEXTS = [
    pytest.param("oredr:own17", "own17", id="unknown-kind"),
    pytest.param("n/a", "n/a", id="no-colon"),
]
"""An `about` text that names no kind, and the id part a text column shows."""


@pytest.mark.parametrize("key_type", list(_KEY_SPACES))
@pytest.mark.parametrize(("text", "shown"), _UNNAMED_TEXTS)
def test_a_text_that_names_no_kind_shows_only_in_a_text_column(
    tmp_path: Path, text: str, shown: str, key_type: str
) -> None:
    """Base and a source window show the id part in a `VARCHAR` column, and NULL
    with a `reference-unrenderable` notice of one reference in any other, base's
    integer key included, while the text is current; not before or after."""
    out = _broken(tmp_path, key_type, [("about", text)])
    value = shown if key_type == "VARCHAR" else None
    base_sites = [] if key_type == "VARCHAR" else ["prop__about"]
    base_sites.append("about_key")

    for slice_at, current in (
        (0, False),
        (10 * _DAY_NS, True),
        (12 * _DAY_NS, True),
        (15 * _DAY_NS, False),
    ):
        config = {
            "title": "Test export",
            "mode": "base",
            "keys": _PRESENTATION,
            "base": {"slice_at": slice_at},
        }
        table = export_base_table(out, config, _TICKET)
        cells = table.column("prop__about")["t01"], table.column("about_key")["t01"]
        if current:
            assert cells == (value, None)
        else:
            assert None not in cells
        assert [notice.message.split(":", 1)[0] for notice in table.unrenderable] == [
            f"table '{_TICKET}' column '{name}'" for name in base_sites if current
        ]
        assert all(" 1 reference(s) " in n.message for n in table.unrenderable)

    tables = compile_source_window(out, _source_config(_PRESENTATION), _WINDOW)
    (row,) = (row for row in tables.rows["tickets"] if row["id"] == "t01")
    assert row["about"] == value
    assert [notice.message.split(":", 1)[0] for notice in tables.unrenderable] == (
        [] if key_type == "VARCHAR" else ["table 'tickets' column 'about'"]
    )


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        pytest.param("owner", "ghost", 81, id="fixed"),
        pytest.param("about", "owner:ghost", 81, id="any-own-kind"),
        pytest.param("buyer", "ghost", 81, id="sole-no-colon"),
        pytest.param("buyer", "own03", 4, id="sole-no-colon-live"),
        pytest.param("about", "site:ghost", None, id="any-other-kind"),
        pytest.param("about", "oredr:own17", None, id="any-unknown-kind"),
        pytest.param("about", "n/a", None, id="several-no-colon"),
        pytest.param("about", "own03", None, id="several-no-colon-live-id"),
    ],
)
def test_a_value_key_reads_only_its_own_dimensions_kind(
    tmp_path: Path, name: str, text: str, expected: int | None
) -> None:
    """A `via: value` key into the owners carries a live owner's key or the
    recorded key of an owner's orphan, and is NULL without a notice for a text
    naming another kind or none. A text without a colon names an owner only
    where the column declares that kind alone."""
    out = _broken(tmp_path, "BIGINT", [(name, text)])
    fact = {
        "name": "fact_change",
        "role": "fact",
        "source": {"grain": "history_point", "kind": _TICKET, "property": name},
        "key": ["ticket", "at_ns"],
        "columns": [
            {"name": "ticket", "from": "record_id"},
            {"name": "at_ns", "from": "sim_time"},
            {"name": "owner_key", "fk": {"to": "dim_owner", "via": "value"}},
        ],
    }
    config = dimensional_config(
        {"owner": "presentation_id"},
        [records_dim("dim_owner", "owner", "presentation_id"), fact],
    )
    tables = export_dimensional_tables(out, config)

    keys = {
        row["at_ns"]: row["owner_key"]
        for row in tables.rows["fact_change"]
        if row["ticket"] == "t01"
    }
    assert keys == {0: 2, 10 * _DAY_NS: expected, 15 * _DAY_NS: 3}
    assert tables.unrenderable == []


# ---------------------------------------------------------------------------
# A text without a colon beside its cell
# ---------------------------------------------------------------------------


def _streamed(tmp_path: Path, bundle: Path, name: str) -> list[tuple[str, object]]:
    """t01's (op, `name`) events in a state-changes stream of `name`."""
    config = tmp_path / "stream.yaml"
    stream = {"name": "tickets", "kind": _TICKET, "properties": [name]}
    config.write_text(json.dumps({"content": "state-changes", "streams": [stream]}))
    out = tmp_path / "stream"
    out.mkdir()
    flags = ["--fmt", "jsonl", "--sink", "file", "--fast", "--out", str(out)]
    assert main(["stream", str(bundle), str(config), *flags]) == 0
    (path,) = out.rglob("*.jsonl")
    events = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    return [
        (event["op"], event["after"][name])
        for event in events
        if event["key"]["record_id"] == "t01"
    ]


def _versions(bundle: Path, name: str) -> list[object]:
    """t01's `name` per version of a type-2 table, oldest first."""
    table = {
        "name": "dim_ticket",
        "role": "dim",
        "scd": "type2",
        "source": {"grain": "records", "kind": _TICKET},
        "key": ["ticket", "valid_from"],
        "columns": [
            {"name": "ticket", "from": "record_id"},
            {"name": "named", "from": f"prop__{name}"},
            {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
        ],
    }
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [table]},
    }
    named_from = {
        row["valid_from"]: row["named"]
        for row in export_dimensional_tables(bundle, config).rows["dim_ticket"]
        if row["ticket"] == "t01"
    }
    # With no anchor a `valid_from` is raw sim time.
    return [named_from[at] for at in sorted(named_from, key=lambda at: int(str(at)))]


_TRAIL = [("c", "own01"), ("u", "own17")]


@pytest.mark.parametrize(
    ("text", "closes"),
    [pytest.param("own02", False, id="same"), pytest.param("ghost", True, id="other")],
)
def test_a_last_text_without_a_colon_closes_only_when_it_disagrees(
    tmp_path: Path, text: str, closes: bool
) -> None:
    """`buyer` declares one kind, so a last text `own02` names its cell's own
    owner: no closing `r` in a stream and no closing version in a type-2 table.
    A last text naming another id closes with the cell's in both."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [_rewrite("t01", "buyer", "owner:own02", text)],
        tmp_path / "out",
        3,
    )

    closing = [("r", "own02")] if closes else []
    assert _streamed(tmp_path, out, "buyer") == [*_TRAIL, ("u", text), *closing]
    assert _versions(out, "buyer") == [
        "own01",
        "own17",
        text,
        *(["own02"] if closes else []),
    ]


def test_a_last_text_without_a_colon_over_two_kinds_closes(tmp_path: Path) -> None:
    """`about` declares two kinds, so the same text names no kind and differs
    from its cell: the stream closes with an `r`."""
    source = _write_tickets(tmp_path / "src", "BIGINT", {})
    out = run_corrupt(
        source,
        [_rewrite("t01", "about", "owner:own02", "own02")],
        tmp_path / "out",
        3,
    )

    assert _streamed(tmp_path, out, "about") == [
        *_TRAIL,
        ("u", "own02"),
        ("r", "own02"),
    ]

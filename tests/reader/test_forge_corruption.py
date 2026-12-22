"""Tests for `Sidecar.forge_corruption`, `CorruptionMark` and
`Sidecar.orphan_keys`: the lazy parse of the marker a corrupt run writes into
`base.json`, its orphan keys included."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    write_emit,
)
from _support.spanning import write_spanning

from fabulexa_forge.config.models import Amount, CorruptConfig, DeleteRows, Target
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.derivations.truncated_tape import build_truncated_sidecar
from fabulexa_forge.reader import (
    CorruptionMark,
    OrphanKey,
    Sidecar,
    SidecarStructureError,
)
from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

from ._emit_helpers import MINIMAL_TYPES

if TYPE_CHECKING:
    from pathlib import Path

_FIRST = {"code_version": "0.1.0", "config_fingerprint": "a" * 64}
_SECOND = {"code_version": "0.2.0", "config_fingerprint": "b" * 64}


def _write_marked(dest: Path, member: object) -> Path:
    """Write the minimal emit with `forge_corruption` set to `member`."""
    dest.mkdir()
    write_emit(dest, types=MINIMAL_TYPES, rows={}, extra={"forge_corruption": member})
    return dest


def _sidecar_with(tmp_path: Path, member: object) -> Sidecar:
    """The parsed sidecar of a minimal emit carrying `member`."""
    with open_emit(_write_marked(tmp_path / "emit", member)) as emit:
        return emit.sidecar


def test_absent_member_reads_empty(tmp_path: Path) -> None:
    """An emit carrying no forge_corruption member is unmarked: `()`."""
    dest = tmp_path / "emit"
    dest.mkdir()
    write_emit(dest, types=MINIMAL_TYPES, rows={})
    with open_emit(dest) as emit:
        assert emit.sidecar.forge_corruption == ()


def test_one_entry_reads_one_mark(tmp_path: Path) -> None:
    """One entry parses to one mark carrying both members."""
    sidecar = _sidecar_with(tmp_path, [_FIRST])
    assert sidecar.forge_corruption == (CorruptionMark("0.1.0", "a" * 64, None),)


def test_two_entries_read_in_list_order(tmp_path: Path) -> None:
    """Two entries parse oldest first, in the list's own order."""
    sidecar = _sidecar_with(tmp_path, [_FIRST, _SECOND])
    assert sidecar.forge_corruption == (
        CorruptionMark("0.1.0", "a" * 64, None),
        CorruptionMark("0.2.0", "b" * 64, None),
    )


def test_entry_with_extra_member_parses(tmp_path: Path) -> None:
    """An entry's members other than the two are ignored."""
    sidecar = _sidecar_with(tmp_path, [{**_FIRST, "note": "later field"}])
    assert sidecar.forge_corruption == (CorruptionMark("0.1.0", "a" * 64, None),)


@pytest.mark.parametrize(
    ("member", "message"),
    [
        ({"code_version": "0.1.0"}, "forge_corruption is not a list"),
        (None, "forge_corruption is not a list"),
        (["0.1.0"], "forge_corruption entry 0 is not an object"),
        (
            [_FIRST, {"config_fingerprint": "b" * 64}],
            "forge_corruption entry 1 member 'code_version' missing or not a string",
        ),
        (
            [{"code_version": 1, "config_fingerprint": "a" * 64}],
            "forge_corruption entry 0 member 'code_version' missing or not a string",
        ),
        (
            [{"code_version": "0.1.0"}],
            "forge_corruption entry 0 member 'config_fingerprint' missing or not"
            " a string",
        ),
        (
            [{"code_version": "0.1.0", "config_fingerprint": None}],
            "forge_corruption entry 0 member 'config_fingerprint' missing or not"
            " a string",
        ),
    ],
)
def test_malformed_member_raises_naming_it(
    tmp_path: Path, member: object, message: str
) -> None:
    """A present member that is not a list of objects each carrying a string
    code_version and config_fingerprint refuses on access, naming the member."""
    sidecar = _sidecar_with(tmp_path, member)
    with pytest.raises(SidecarStructureError) as excinfo:
        _ = sidecar.forge_corruption
    assert str(excinfo.value) == message


def test_from_raw_succeeds_on_malformed_member(tmp_path: Path) -> None:
    """The parse is lazy: `from_raw` (and so `open_emit`) succeeds on a
    malformed member; only the accessor refuses."""
    dest = _write_marked(tmp_path / "emit", "not a list")
    raw = json.loads((dest / "base.json").read_text(encoding="utf-8"))
    sidecar = Sidecar.from_raw(raw)
    with pytest.raises(SidecarStructureError):
        _ = sidecar.forge_corruption


def test_truncated_sidecar_reads_the_same_marks(tmp_path: Path) -> None:
    """The truncated tape's sidecar shares `raw`, so it reads the same marks."""
    sidecar = _sidecar_with(tmp_path, [_FIRST, _SECOND])
    assert build_truncated_sidecar(sidecar).forge_corruption == (
        sidecar.forge_corruption
    )
    assert len(sidecar.forge_corruption) == 2


@pytest.mark.parametrize("member", [[_FIRST], "not a list"])
def test_validate_ignores_the_member(tmp_path: Path, member: object) -> None:
    """`validate`'s report on a marked bundle (well-formed or malformed) equals
    its report on the same bundle with the member removed."""
    marked = _write_marked(tmp_path / "marked", member)
    unmarked = tmp_path / "unmarked"
    unmarked.mkdir()
    write_emit(unmarked, types=MINIMAL_TYPES, rows={})
    with open_emit(marked) as emit:
        marked_report = validate(emit)
    with open_emit(unmarked) as emit:
        unmarked_report = validate(emit)
    assert marked_report == unmarked_report


# ---------------------------------------------------------------------------
# orphan_keys: CorruptionMark.orphan_keys and Sidecar.orphan_keys
# ---------------------------------------------------------------------------

_ORPHAN_TYPES = (
    TypeDecl(
        name="bed",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        presentation_id_type="BIGINT",
    ),
    TypeDecl(
        name="ward",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        presentation_id_type="VARCHAR",
    ),
    TypeDecl(name="thing", role="dimension", origins=(OriginDecl("listed", "listed"),)),
)
"""`bed` carries a BIGINT presentation_id, `ward` a VARCHAR one, `thing` none."""

_ORPHAN_PRESENTATION_KEYS = {
    "bed": {"key": partition_key(key_space("counter", prefix="", width=0, start=1))},
    "ward": {"key": partition_key(key_space("counter", prefix="W", width=3, start=1))},
}
"""The two minting kinds' presentation_keys entries (C25)."""

_BED_KEY = {"kind": "bed", "record_id": "b9", "record_index": 4, "presentation_id": 17}
_WARD_KEY = {
    "kind": "ward",
    "record_id": "__dangling__0",
    "record_index": -1,
    "presentation_id": "__dangling__0",
}
_THING_KEY = {"kind": "thing", "record_id": "t3", "record_index": 2}


def _orphan_sidecar(tmp_path: Path, member: object) -> Sidecar:
    """The parsed sidecar of an emit declaring `bed`, `ward` and `thing`,
    whose forge_corruption is `member`."""
    dest = tmp_path / "orphan_emit"
    dest.mkdir()
    write_emit(
        dest,
        types=_ORPHAN_TYPES,
        rows={},
        extra={
            "forge_corruption": member,
            "presentation_keys": _ORPHAN_PRESENTATION_KEYS,
        },
    )
    with open_emit(dest) as emit:
        return emit.sidecar


def _entry(*keys: object) -> dict[str, object]:
    """A forge_corruption entry whose orphan_keys lists `keys`."""
    return {**_FIRST, "orphan_keys": list(keys)}


def test_orphan_keys_parse_with_typed_presentation(tmp_path: Path) -> None:
    """An entry's orphan_keys parse in list order: presentation_id an int for
    the BIGINT kind, a str for the VARCHAR kind, None when absent."""
    sidecar = _orphan_sidecar(tmp_path, [_entry(_BED_KEY, _WARD_KEY, _THING_KEY)])

    (mark,) = sidecar.forge_corruption
    assert mark.orphan_keys == (
        OrphanKey("bed", "b9", 4, 17),
        OrphanKey("ward", "__dangling__0", -1, "__dangling__0"),
        OrphanKey("thing", "t3", 2, None),
    )


def test_sidecar_orphan_keys_is_the_union_over_entries(tmp_path: Path) -> None:
    """`Sidecar.orphan_keys` holds every entry's keys, by (kind, record_id)."""
    sidecar = _orphan_sidecar(
        tmp_path, [_entry(_BED_KEY), {**_SECOND, "orphan_keys": [_THING_KEY]}]
    )

    assert sidecar.orphan_keys == {
        ("bed", "b9"): OrphanKey("bed", "b9", 4, 17),
        ("thing", "t3"): OrphanKey("thing", "t3", 2, None),
    }


def test_entry_without_member_reads_none_and_empty_list_reads_empty(
    tmp_path: Path,
) -> None:
    """An entry without orphan_keys reads None (it recorded none); `[]` reads
    `()`; neither contributes to the union."""
    sidecar = _orphan_sidecar(tmp_path, [_FIRST, {**_SECOND, "orphan_keys": []}])

    assert [mark.orphan_keys for mark in sidecar.forge_corruption] == [None, ()]
    assert sidecar.orphan_keys == {}


def test_identical_repeat_reads(tmp_path: Path) -> None:
    """One (kind, record_id) recorded twice with identical keys, across two
    entries, reads as one orphan."""
    sidecar = _orphan_sidecar(
        tmp_path, [_entry(_BED_KEY), {**_SECOND, "orphan_keys": [_BED_KEY]}]
    )

    assert sidecar.orphan_keys == {("bed", "b9"): OrphanKey("bed", "b9", 4, 17)}


_BED_KEY_AT_5 = {**_BED_KEY, "record_index": 5}


@pytest.mark.parametrize(
    "member",
    [
        [_entry(_BED_KEY), {**_SECOND, "orphan_keys": [_BED_KEY_AT_5]}],
        [_FIRST, _entry(_BED_KEY, _BED_KEY_AT_5)],
    ],
    ids=["two-entries", "one-entry"],
)
@pytest.mark.parametrize("accessor", ["forge_corruption", "orphan_keys"])
def test_conflicting_keys_refuse(tmp_path: Path, member: object, accessor: str) -> None:
    """One (kind, record_id) recorded with two record_index values, across
    two entries or within one, refuses at both accessors, naming entry 1."""
    sidecar = _orphan_sidecar(tmp_path, member)

    with pytest.raises(SidecarStructureError) as excinfo:
        getattr(sidecar, accessor)
    message = str(excinfo.value)
    assert message.startswith("forge_corruption entry 1 orphan_keys records kind")
    assert "'bed' id 'b9'" in message
    assert "record_index 5" in message
    assert "record_index 4" in message


@pytest.mark.parametrize(
    ("orphan_keys", "fragment"),
    [
        ({"kind": "bed"}, "member 'orphan_keys' is not a list"),
        (["b9"], "orphan_keys[0] is not an object"),
        (
            [_BED_KEY, {**_THING_KEY, "presentaton_id": "x"}],
            "orphan_keys[1] carries unknown members ['presentaton_id']",
        ),
        (
            [{"record_id": "t3", "record_index": 2}],
            "orphan_keys[0] member 'kind' missing or not a string",
        ),
        (
            [{**_THING_KEY, "record_id": 3}],
            "orphan_keys[0] member 'record_id' missing or not a string",
        ),
        (
            [{**_THING_KEY, "record_index": True}],
            "orphan_keys[0] member 'record_index' missing or not an integer",
        ),
        (
            [{**_THING_KEY, "record_index": "2"}],
            "orphan_keys[0] member 'record_index' missing or not an integer",
        ),
        (
            [{**_THING_KEY, "kind": "ghost"}],
            "orphan_keys[0] names kind 'ghost', which has no records table",
        ),
        (
            [{**_THING_KEY, "presentation_id": "T-3"}],
            "orphan_keys[0] carries presentation_id, but records__thing has no"
            " presentation_id column",
        ),
        (
            [{**_BED_KEY, "presentation_id": True}],
            "orphan_keys[0] presentation_id is not an integer"
            " (records__bed.presentation_id is BIGINT)",
        ),
        (
            [{**_BED_KEY, "presentation_id": "17"}],
            "orphan_keys[0] presentation_id is not an integer"
            " (records__bed.presentation_id is BIGINT)",
        ),
        (
            [{**_WARD_KEY, "presentation_id": 17}],
            "orphan_keys[0] presentation_id is not a string"
            " (records__ward.presentation_id is VARCHAR)",
        ),
        (
            [{**_BED_KEY, "presentation_id": None}],
            "orphan_keys[0] presentation_id is not an integer"
            " (records__bed.presentation_id is BIGINT)",
        ),
    ],
    ids=[
        "not-a-list",
        "not-an-object",
        "unknown-member",
        "missing-kind",
        "record-id-not-str",
        "record-index-bool",
        "record-index-str",
        "undeclared-kind",
        "presentation-without-column",
        "presentation-bool-for-integer",
        "presentation-str-for-integer",
        "presentation-int-for-varchar",
        "presentation-null",
    ],
)
def test_malformed_orphan_keys_refuse_naming_the_entry(
    tmp_path: Path, orphan_keys: object, fragment: str
) -> None:
    """Each malformed orphan_keys shape refuses on access with a message
    naming the entry index (entry 1, after a well-formed entry 0)."""
    sidecar = _orphan_sidecar(
        tmp_path, [_FIRST, {**_SECOND, "orphan_keys": orphan_keys}]
    )

    with pytest.raises(SidecarStructureError) as excinfo:
        _ = sidecar.forge_corruption
    assert str(excinfo.value) == f"forge_corruption entry 1 {fragment}"


def test_corrupt_over_conflicting_source_refuses_before_writing(
    tmp_path: Path,
) -> None:
    """`corrupt_emit` over an otherwise conformant source whose marker records
    conflicting orphan keys refuses with SidecarStructureError, and out_dir is
    never created."""
    source = tmp_path / "source"
    source.mkdir()
    write_spanning(source, None)
    parcel_at_2 = {"kind": "parcel", "record_id": "p09", "record_index": 2}
    sidecar = json.loads((source / "base.json").read_text(encoding="utf-8"))
    sidecar["forge_corruption"] = [
        _entry(parcel_at_2),
        _entry({**parcel_at_2, "record_index": 5}),
    ]
    (source / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
    config = CorruptConfig(
        seed=1,
        operations=[
            DeleteRows(
                kind="delete_rows",
                target=Target(table="records__parcel"),
                amount=Amount(count=1),
            )
        ],
    )
    out_dir = tmp_path / "out"

    with (
        open_emit(source) as emit,
        pytest.raises(
            SidecarStructureError, match="forge_corruption entry 1 orphan_keys"
        ),
    ):
        corrupt_emit(emit, config, out_dir)
    assert not out_dir.exists()

"""Tests for `Sidecar.forge_corruption` and `CorruptionMark`: the lazy parse of
the marker a corrupt run writes into `base.json`."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import write_emit

from fabulexa_forge.derivations.truncated_tape import build_truncated_sidecar
from fabulexa_forge.reader import CorruptionMark, Sidecar, SidecarStructureError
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
    assert sidecar.forge_corruption == (CorruptionMark("0.1.0", "a" * 64),)


def test_two_entries_read_in_list_order(tmp_path: Path) -> None:
    """Two entries parse oldest first, in the list's own order."""
    sidecar = _sidecar_with(tmp_path, [_FIRST, _SECOND])
    assert sidecar.forge_corruption == (
        CorruptionMark("0.1.0", "a" * 64),
        CorruptionMark("0.2.0", "b" * 64),
    )


def test_entry_with_extra_member_parses(tmp_path: Path) -> None:
    """An entry's members other than the two are ignored."""
    sidecar = _sidecar_with(tmp_path, [{**_FIRST, "note": "later field"}])
    assert sidecar.forge_corruption == (CorruptionMark("0.1.0", "a" * 64),)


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

"""`json_keys` and `date_parse` over a reference, fixed or any-kind.

A source table and a kind stream render a reference in its target's elected key,
so neither election can read it, though its column is VARCHAR. Each is refused
before any output with the error it raises for a source of another type, on a
marked bundle too; the same config without the election runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from _support.corrupted_marker import mark_bundle
from _support.partial_places import compile_config, files_in
from _support.sidecar_builder import Defect
from _support.spanning import declare_customer_heads, write_spanning
from _support.typed_places import write_bundle

from fabulexa_forge.errors import DateParseSourceColumn, JsonKeysSourceIsVarchar

if TYPE_CHECKING:
    from pathlib import Path

    from _support.typed_places import Config

JSON_KEYS: Config = {"json_keys": {"round": {"a": 1}}}
DATE_PARSE: Config = {"date_parse": "%Y-%m-%d"}


@dataclass(frozen=True)
class Reference:
    """A reference property of a world."""

    kind: str
    prop: str


FIXED = Reference("gadget", "owner")
ANY_KIND = Reference("engine__queue", "head")


def write_reference_world(root: Path, reference: Reference) -> Path:
    """The bundle holding the reference, in a new directory of `root`."""
    if reference is FIXED:
        return write_bundle(root, {})
    bundle = root / "bundle"
    bundle.mkdir()
    write_spanning(bundle, Defect(name="heads", sidecar=declare_customer_heads))
    return bundle


def table_config(reference: Reference, render: dict[str, Config]) -> Config:
    """A source export of the reference's kind."""
    table = {
        "name": "t",
        "kind": reference.kind,
        "render": {f"prop__{prop}": election for prop, election in render.items()}
        or None,
    }
    return {"title": "T", "mode": "source", "source": {"tables": [table]}}


def stream_config(reference: Reference, render: dict[str, Config]) -> Config:
    """A state-change stream of the reference."""
    stream = {
        "name": "s",
        "kind": reference.kind,
        "properties": [reference.prop],
        "render": render or None,
    }
    return {"content": "state-changes", "streams": [stream]}


@pytest.mark.parametrize("marked", [False, True])
@pytest.mark.parametrize("reference", [FIXED, ANY_KIND], ids=["fixed", "any-kind"])
def test_text_election_on_a_reference_is_refused(
    tmp_path: Path, reference: Reference, marked: bool
) -> None:
    """Each refusal says what the election takes and that it got a reference."""
    bundle = write_reference_world(tmp_path, reference)
    if marked:
        mark_bundle(bundle)
    prop, column = reference.prop, f"prop__{reference.prop}"
    takes = "json_keys requires a VARCHAR JSON column (got a reference)"
    refusals = [
        (
            table_config(reference, {prop: JSON_KEYS}),
            JsonKeysSourceIsVarchar,
            f"render key '{column}' on 't': {takes}",
        ),
        (
            stream_config(reference, {prop: JSON_KEYS}),
            JsonKeysSourceIsVarchar,
            f"render key '{prop}' on stream 's': {takes}",
        ),
        (
            table_config(reference, {prop: DATE_PARSE}),
            DateParseSourceColumn,
            f"date_parse column '{column}' on table 't': source must be an existing"
            " VARCHAR column (got a reference)",
        ),
    ]

    for config, refusal, message in refusals:
        with pytest.raises(refusal, match=re.escape(message)):
            compile_config(bundle, config, tmp_path / "refused")

    assert files_in(tmp_path / "refused") == []
    compile_config(bundle, table_config(reference, {}), tmp_path / "out")
    compile_config(bundle, stream_config(reference, {}), tmp_path / "out")

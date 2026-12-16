"""What the README and the manifest say of a JSON column published by key.

The emit describes its payloads whole: their description, their unit and their
declared values each name a key the config leaves out. Under `keep` forge
describes the column by the keys it publishes and neither file repeats any of
the three; with `round` alone the column inherits them all.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from _support.computed_columns import agreed_column_docs
from _support.conformant import assert_conformant
from _support.json_keys_twin import (
    HIDDEN_MARKER,
    KEEP,
    MODE_CONFIGS,
    ROUND_ALONE,
    SESSION,
    run_forge,
    write_sessions,
)
from _support.sidecar_builder import enum_options

if TYPE_CHECKING:
    from pathlib import Path

    from _support.json_keys_twin import Config, Election, Written

_DESCRIPTION = f"The payload: its {HIDDEN_MARKER} stage, then its volume"
_UNIT = "bytes per stage"
_GLOSS = "The stage before the last"
_PAYLOADS = (
    f'{{"stage":"{HIDDEN_MARKER}","bytes":856146.9}}',
    '{"host":"web-1","stage":"idle"}',
)
HIDDEN_TEXTS = (HIDDEN_MARKER, "stage", "idle")
"""What only the emit's account of the whole payload, and the left-out members,
hold."""

COLUMNS: dict[str, dict[tuple[str, str], str]] = {
    "source": {
        ("sessions", "context"): "prop__context",
        ("sessions", "detail"): "prop__detail",
        ("waits", "payload"): "elem__payload",
    },
    "base": {
        ("session", "prop__context"): "prop__context",
        ("session", "prop__detail"): "prop__detail",
    },
    "dimensional": {
        ("dim_session", "details"): "prop__context",
        ("dim_session_version", "details"): "prop__detail",
        ("fact_wait", "details"): "elem__payload",
    },
}
"""Each mode's electing (output table, output column) -> its source column."""

_AUTHORED = "What the session sent."


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An emit whose every JSON column is described, and whose session
    properties declare their payloads as a closed list, one with a gloss."""
    dest = write_sessions(
        tmp_path_factory.mktemp("told") / "emit",
        {"s1": _PAYLOADS[0], "s2": _PAYLOADS[1]},
    )
    path = dest / "base.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    for table in sidecar["tables"]:
        for column in table["columns"]:
            if column["name"] in {"prop__context", "prop__detail", "elem__payload"}:
                column |= {"description": _DESCRIPTION, "unit": _UNIT}
    options = enum_options(*_PAYLOADS)
    options[1]["description"] = _GLOSS
    sidecar["enum_domains"] = {SESSION: {"context": options, "detail": options}}
    path.write_text(json.dumps(sidecar), encoding="utf-8")
    assert_conformant(dest)
    return dest


def column_entries(written: Written, mode: str) -> dict[tuple[str, str], Any]:
    """Each electing column's manifest entry."""
    manifest = json.loads(written.files[f"{mode}-manifest.json"])
    return {
        (table["name"], column["name"]): column
        for table in manifest["tables"]
        for column in table["columns"]
        if (table["name"], column["name"]) in COLUMNS[mode]
    }


def found_hidden(text: str) -> list[str]:
    """The `HIDDEN_TEXTS` a text holds."""
    return [hidden for hidden in HIDDEN_TEXTS if hidden in text]


def described_by_author(mode: str, election: Election) -> Config:
    """`mode`'s config with `_AUTHORED` on every electing column."""
    config: Any = MODE_CONFIGS[mode](election)
    if mode == "dimensional":
        for table in config["dimensional"]["tables"]:
            table["columns"][-1]["description"] = _AUTHORED
    elif mode == "source":
        for table in config["source"]["tables"]:
            table["descriptions"] = dict.fromkeys(table["render"], _AUTHORED)
    else:
        (entry,) = config["base"]["render"]
        descriptions = dict.fromkeys(entry["render"], _AUTHORED)
        config["base"]["rename"] = [
            {"table": entry["table"], "descriptions": descriptions}
        ]
    return config


@pytest.mark.parametrize(
    ("keep", "holding"),
    [
        (["bytes"], "`bytes`"),
        (["bytes", "host"], "`bytes`, `host`"),
        (["host", "bytes"], "`host`, `bytes`"),
    ],
    ids=["one-key", "two-keys", "the-other-order"],
)
@pytest.mark.parametrize("mode", COLUMNS)
def test_column_is_described_by_its_published_keys(
    bundle: Path, tmp_path: Path, mode: str, keep: list[str], holding: str
) -> None:
    """Both files give forge's sentence, its keys in the config's order, with
    no unit and no declared values; nothing the run writes holds any of the
    emit's account of the payload."""
    out = tmp_path / "out"

    written = run_forge(bundle, MODE_CONFIGS[mode]({"keep": keep}), out)

    assert written.exit_code == 0, written.printed
    sentence = (
        f"A JSON object holding {holding}. A row has only the keys recorded for it."
    )
    docs = agreed_column_docs(out, mode)
    assert {key: docs[key] for key in COLUMNS[mode]} == dict.fromkeys(
        COLUMNS[mode], (sentence, None)
    )
    entries = column_entries(written, mode)
    assert [entry["enum_options"] for entry in entries.values()] == [None] * len(
        COLUMNS[mode]
    )
    assert found_hidden(written.text()) == []


@pytest.mark.parametrize("mode", COLUMNS)
def test_author_description_wins_and_brings_nothing_back(
    bundle: Path, tmp_path: Path, mode: str
) -> None:
    """The author's text replaces forge's sentence; the column still has no
    unit and no declared values."""
    out = tmp_path / "out"

    written = run_forge(bundle, described_by_author(mode, KEEP), out)

    assert written.exit_code == 0, written.printed
    docs = agreed_column_docs(out, mode)
    assert {key: docs[key] for key in COLUMNS[mode]} == dict.fromkeys(
        COLUMNS[mode], (_AUTHORED, None)
    )
    for entry in column_entries(written, mode).values():
        assert entry["enum_options"] is None
    assert found_hidden(written.text()) == []


@pytest.mark.parametrize("mode", COLUMNS)
def test_round_alone_inherits_the_whole_account(
    bundle: Path, tmp_path: Path, mode: str
) -> None:
    """Without `keep` both files carry the emit's description and unit, and a
    session property's declared values."""
    out = tmp_path / "out"

    written = run_forge(bundle, MODE_CONFIGS[mode](ROUND_ALONE), out)

    assert written.exit_code == 0, written.printed
    docs = agreed_column_docs(out, mode)
    assert {key: docs[key] for key in COLUMNS[mode]} == dict.fromkeys(
        COLUMNS[mode], (_DESCRIPTION, _UNIT)
    )
    declared = [
        {"value": _PAYLOADS[0], "description": None},
        {"value": _PAYLOADS[1], "description": _GLOSS},
    ]
    entries = column_entries(written, mode)
    for key, source_column in COLUMNS[mode].items():
        expected = declared if source_column.startswith("prop__") else None
        assert entries[key]["enum_options"] == expected
    readme = written.files[f"{mode}-readme.md"].decode("utf-8")
    assert all(text in readme for text in (*_PAYLOADS, _GLOSS))
    for file in (f"{mode}-readme.md", f"{mode}-manifest.json"):
        assert found_hidden(written.files[file].decode("utf-8")) == list(HIDDEN_TEXTS)

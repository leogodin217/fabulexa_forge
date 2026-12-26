"""Tests for the words forge describes columns in: each structural, journey,
change-log and calendar text reaches the README and the manifest alike, and no
forge-written text holds a word a reader of the export would not know."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING

import pytest
from _support.computed_columns import (
    COMPUTED_DOCS,
    computed_columns_config,
    exported_column_docs,
)
from _support.spanning import write_spanning_presentation
from _support.word_guard import GUARDED_WORDS, guarded_words

from exporters.companion._fixtures import (
    EVENT_LOG_COLUMN_DESCRIPTIONS,
    EVENT_LOG_TABLE_DESCRIPTION,
)
from fabulexa_forge.exporters.companion import dictionary, reading_guide
from fabulexa_forge.exporters.dimensional import journey
from fabulexa_forge.reader import documentation

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType


def _texts_in(value: object) -> list[str]:
    """The strings `value` is or holds: a mapping's values, a tuple's items."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [text for item in value.values() for text in _texts_in(item)]
    if isinstance(value, tuple):
        return [text for item in value for text in _texts_in(item)]
    return []


def _module_texts(module: ModuleType) -> dict[str, list[str]]:
    """The strings each module-level name of `module` holds, dunders aside."""
    return {
        name: texts
        for name, value in vars(module).items()
        if not name.startswith("__") and (texts := _texts_in(value))
    }


_ONE_RUN = "The same on every row: this dataset holds one run."

STRUCTURAL_TEXT: dict[tuple[str, str], str] = {
    ("records", "fork_path"): _ONE_RUN,
    ("records", "record_id"): (
        "Identifies the record. It carries no other meaning, and its order says"
        " nothing."
    ),
    ("records", "presentation_id"): "The record's own reference code.",
    ("records", "created_sim_time"): "When the record began. It never changes.",
    ("records", "active"): (
        "True until the record ends, then false. It says whether the record is still"
        " kept, not what state it is in."
    ),
    ("records", "deactivated_at"): "When the record ended; NULL while it is active.",
    ("records", "last_mutation_sim_time"): (
        "When the record last changed: its start, a new value, or its end."
    ),
    ("records", "record_index"): "Numbers the records from 0, in the order they began.",
    ("records", "origin"): "What brought the record into the data.",
    ("records", "origin_number"): (
        "Numbers the records with the same origin from 0, possibly with gaps. Where"
        " one record made others, the numbers start at 0 again for each record that"
        " did. NULL when the record has none."
    ),
    ("records", "ref_kind__<name>"): (
        "The type of record the matching id belongs to; NULL when there is none."
    ),
    ("records", "ref_index__<name>"): (
        "The number of the record it points to; NULL when there is none."
    ),
    ("history", "fork_path"): _ONE_RUN,
    ("history", "record_id"): "The record that changed.",
    ("history", "kind"): "The type of the record that changed.",
    ("history", "property"): "The name of the value that changed.",
    ("history", "sim_time"): (
        "When the value took effect. It holds until the next change."
    ),
    ("history", "value"): "The value that took effect.",
    ("membership", "fork_path"): _ONE_RUN,
    ("membership", "record_id"): "The record the link belongs to.",
    ("membership", "joined_sim_time"): "When the link began.",
    ("membership", "left_sim_time"): "When the link ended; NULL while it still holds.",
    ("membership", "join_index"): (
        "The link's place in the order its owner's links began, from 0."
    ),
}
"""Each structural column's text, by (family, column)."""

_DELIVERED: dict[tuple[str, str], tuple[str, str]] = {
    **{
        ("dim_customer", column): ("records", column)
        for family, column in STRUCTURAL_TEXT
        if family == "records" and not column.startswith("ref_")
    },
    ("dim_queue", "ref_kind__head"): ("records", "ref_kind__<name>"),
    ("dim_queue", "ref_index__courier"): ("records", "ref_index__<name>"),
    **{
        ("fact_state", column): ("history", column)
        for family, column in STRUCTURAL_TEXT
        if family == "history"
    },
    **{
        ("fact_holder", column): ("membership", column)
        for family, column in STRUCTURAL_TEXT
        if family == "membership"
    },
}
"""(output table, source column) -> the structural column it delivers. Every
output column is named `my_<source column>`."""

_INTERVAL_END = (
    "When the value stopped holding: the moment of the next change; NULL while it"
    " still holds."
)
_JOURNEY_TEXT = {
    "lifecycle": "Which of the record's processes this row is about.",
    "state": "The state the record was in for this stretch of time.",
    "run": (
        "Which time through the process: 1 for the first, one more each time it"
        " starts again."
    ),
}


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning emit whose customers and couriers have a reference code."""
    path = tmp_path_factory.mktemp("wording") / "emit"
    path.mkdir()
    write_spanning_presentation(path, 1001, "CR-", 2, 1)
    return path


def _table(
    name: str,
    role: str,
    source: dict[str, object],
    columns: list[str],
    overrides: Mapping[tuple[str, str], str],
) -> dict[str, object]:
    """One table keyed by its record, each of `columns` delivered as
    `my_<column>`, with `overrides`' author texts by (table, source column)."""
    table: dict[str, object] = {
        "name": name,
        "role": role,
        "source": source,
        "key": ["my_record_id"],
        "columns": [
            {
                "name": f"my_{column}",
                "from": column,
                **(
                    {"description": overrides[name, column]}
                    if (name, column) in overrides
                    else {}
                ),
            }
            for column in columns
        ],
    }
    if role == "dim":
        table["scd"] = "type1"
    return table


def _config(overrides: Mapping[tuple[str, str], str]) -> dict[str, object]:
    """A dimensional config delivering every structural column, an interval's
    end, the journey columns and the calendar."""
    delivered: dict[str, list[str]] = {}
    for table, column in _DELIVERED:
        delivered.setdefault(table, []).append(column)
    state = {"kind": "order", "property": "state__fulfilment"}
    tables = [
        _table(
            "dim_customer",
            "dim",
            {"grain": "records", "kind": "customer"},
            delivered["dim_customer"],
            overrides,
        ),
        _table(
            "dim_queue",
            "dim",
            {"grain": "records", "kind": "engine__queue"},
            ["record_id", *delivered["dim_queue"]],
            overrides,
        ),
        _table(
            "fact_state",
            "fact",
            {"grain": "history_interval", **state},
            [*delivered["fact_state"], "lead_sim_time"],
            overrides,
        ),
        _table(
            "fact_holder",
            "fact",
            {
                "grain": "membership",
                "kind": "courier",
                "property": "capacity__holders",
            },
            delivered["fact_holder"],
            overrides,
        ),
        _table(
            "fact_journey",
            "fact",
            {"grain": "journey", "kind": "order", "lifecycles": ["fulfilment"]},
            ["record_id", *_JOURNEY_TEXT],
            overrides,
        ),
    ]
    return {
        "title": "Test export",
        "mode": "dimensional",
        "date_dimension": {"from": "2024-01-01", "to": "2024-01-02"},
        "dimensional": {"tables": tables},
    }


def _assert_table_text(out_dir: Path, mode: str, table: str, text: str) -> None:
    """`table`'s description is `text` in the manifest and under its README
    heading."""
    manifest = json.loads((out_dir / f"{mode}-manifest.json").read_text("utf-8"))
    entry = next(t for t in manifest["tables"] if t["name"] == table)
    assert entry["description"] == text
    readme = (out_dir / f"{mode}-readme.md").read_text("utf-8")
    section = readme.split(f"### {table}\n", 1)[1].split("\n### ", 1)[0]
    assert text in section.splitlines()


# ---------------------------------------------------------------------------
# Each text reaches both files
# ---------------------------------------------------------------------------


def test_every_structural_column_of_the_contract_is_worded() -> None:
    """The reworded columns are the reader's pinned ones, family by family: a
    structural column the contract adds fails here until it has its words."""
    pinned = {
        (family, column)
        for family, columns in documentation._STRUCTURAL_COLUMN_DOCS.items()
        for column in columns
    }

    assert set(dictionary.STRUCTURAL_DESCRIPTIONS) == pinned
    assert set(STRUCTURAL_TEXT) == pinned


def test_structural_columns_read_the_same_in_readme_and_manifest(
    emit_dir: Path, tmp_path: Path
) -> None:
    """Every structural text reaches a renamed column of an export, in both
    files."""
    docs = exported_column_docs(emit_dir, _config({}), tmp_path / "out")

    assert set(_DELIVERED.values()) == set(STRUCTURAL_TEXT)
    assert {key: docs[key[0], f"my_{key[1]}"][0] for key in _DELIVERED} == {
        key: STRUCTURAL_TEXT[source] for key, source in _DELIVERED.items()
    }


def test_interval_end_journey_and_calendar_read_the_same_in_both_files(
    emit_dir: Path, tmp_path: Path
) -> None:
    """An interval's end and the journey columns have their own text, and the
    calendar's table is described."""
    out_dir = tmp_path / "out"

    docs = exported_column_docs(emit_dir, _config({}), out_dir)

    assert docs["fact_state", "my_lead_sim_time"][0] == _INTERVAL_END
    assert {
        column: docs["fact_journey", f"my_{column}"][0] for column in _JOURNEY_TEXT
    } == _JOURNEY_TEXT
    _assert_table_text(
        out_dir,
        "dimensional",
        "dim_date",
        "A calendar, one row per day, keyed by `yyyymmdd`.",
    )


def test_change_log_reads_the_same_in_both_files(
    emit_dir: Path, tmp_path: Path
) -> None:
    """The change log's table and its six columns are described."""
    out_dir = tmp_path / "out"
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [{"name": "customers", "kind": "customer"}],
            "events": {"name": "changes", "sources": [{"kind": "customer"}]},
        },
    }

    docs = exported_column_docs(emit_dir, config, out_dir)

    assert {
        column: text
        for (table, column), (text, _) in docs.items()
        if table == "changes"
    } == EVENT_LOG_COLUMN_DESCRIPTIONS
    _assert_table_text(out_dir, "source", "changes", EVENT_LOG_TABLE_DESCRIPTION)


def test_author_description_wins_on_one_column_of_each_family(
    emit_dir: Path, tmp_path: Path
) -> None:
    """The author's text replaces forge's on a structural column of each
    family, an interval's end and a journey column; their neighbours keep
    forge's."""
    overrides = {
        ("dim_customer", "record_id"): "The customer's number.",
        ("fact_state", "value"): "The order's new state.",
        ("fact_holder", "joined_sim_time"): "When the courier took the order.",
        ("fact_state", "lead_sim_time"): "When the order moved on.",
        ("fact_journey", "run"): "First try, second try.",
    }

    docs = exported_column_docs(emit_dir, _config(overrides), tmp_path / "out")

    assert {key: docs[key[0], f"my_{key[1]}"][0] for key in overrides} == overrides
    assert docs["dim_customer", "my_origin"][0] == STRUCTURAL_TEXT["records", "origin"]
    assert docs["fact_journey", "my_state"][0] == _JOURNEY_TEXT["state"]


# ---------------------------------------------------------------------------
# The word guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("word", GUARDED_WORDS)
def test_a_planted_guarded_word_is_found(word: str) -> None:
    """Each word is found whatever its case, and is free inside backticks or
    inside a longer word."""
    assert guarded_words(f"The {word.upper()}, as text.") == [word]
    assert guarded_words(f"The `{word}` column, un{word}like and {word}_x.") == []


def test_dictionary_and_journey_texts_hold_no_guarded_word() -> None:
    """No string of the dictionary module, read whole so that a new one is
    covered, no journey text and no sentence naming the published keys of a
    JSON column, one or several, holds a guarded word."""
    published_keys = [
        dictionary._kept_keys_description(keys)
        for keys in (("bytes",), ("bytes", "host", "port"))
    ]
    assert published_keys == [
        "A JSON object holding `bytes`. A row has only the keys recorded for it.",
        "A JSON object holding `bytes`, `host`, `port`. A row has only the keys"
        " recorded for it.",
    ]
    texts: list[str] = [*journey._CHANNEL_DESCRIPTIONS.values(), *published_keys]
    for held in _module_texts(dictionary).values():
        texts.extend(held)

    assert set(STRUCTURAL_TEXT.values()) <= set(texts)
    assert {text: guarded_words(text) for text in texts if guarded_words(text)} == {}


def test_reading_guide_texts_hold_no_guarded_word() -> None:
    """No block, label or line the README is built from holds a guarded word:
    the module's strings are read whole, so that a new one is covered."""
    held = _module_texts(reading_guide)

    assert {"LAST_LINE", "FORM_LABELS", "_FORM_PARAGRAPHS", "_SPAN_LINES"} <= set(held)
    assert {
        name: words
        for name, texts in held.items()
        if (words := [word for text in texts for word in guarded_words(text)])
    } == {}


def test_exported_computed_texts_hold_no_guarded_word(
    emit_dir: Path, tmp_path: Path
) -> None:
    """Nor does any column text of an export holding every computed mode, over
    an emit that describes none of these columns itself."""
    config = computed_columns_config().model_dump(
        mode="json", by_alias=True, exclude_none=True
    )

    docs = exported_column_docs(emit_dir, config, tmp_path / "out")

    texts = [text for text, _unit in docs.values() if text is not None]
    assert {text for text, _unit in COMPUTED_DOCS.values()} <= set(texts)
    assert {text: guarded_words(text) for text in texts if guarded_words(text)} == {}

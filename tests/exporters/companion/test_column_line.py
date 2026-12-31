"""Tests for a column's line in the README: where its values join, which key it
is, and the values it may hold, on the line or under it."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from _support.table_reports import plain_table_report

from exporters.companion._fixtures import (
    built_manifest,
    column_lines,
    documented_actor_table_report,
    event_log_table_report,
    rendered_readme,
    write_documented_emit,
)
from fabulexa_forge.exporters.query_spec import (
    ColumnProvenance,
    ColumnReference,
    GrainChannelDoc,
    KindValueEntry,
    ReferenceCondition,
    TableKeys,
)
from fabulexa_forge.reader.documentation import EnumOption

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.query_spec import TableReport

_TARGETS = (
    plain_table_report("managed", (("id", "VARCHAR"),), "dimension"),
    plain_table_report("fleet", (("id", "VARCHAR"),), "dimension"),
    plain_table_report("spare", (("id", "VARCHAR"),), "dimension"),
    plain_table_report("numbered", (("number", "BIGINT"),), "dimension"),
    plain_table_report("versions", (("id", "VARCHAR"),), "dimension_history"),
)
"""The tables a column may point at."""


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The documented emit."""
    path = tmp_path_factory.mktemp("column_line")
    write_documented_emit(path)
    return path


def _to(
    table: str,
    column: str | None = "id",
    *,
    when: str | None = None,
    partial: bool = False,
) -> ColumnReference:
    """A place the column may point, for the rows whose `host_type` is `when`."""
    condition = None if when is None else ReferenceCondition("host_type", when)
    return ColumnReference(table, column, condition, partial)


def _lines(emit_dir: Path, report: TableReport, column: str) -> list[str]:
    """What the README says of one column, the targets exported beside it."""
    text = rendered_readme(emit_dir, report, *_TARGETS)
    return column_lines(text, report.name, column)


def _pointing(*references: ColumnReference) -> TableReport:
    """A table whose VARCHAR column `host` points at `references`."""
    return replace(
        plain_table_report(
            "alerts", (("host", "VARCHAR"), ("host_type", "VARCHAR")), "fact"
        ),
        references={"host": references},
    )


@pytest.mark.parametrize(
    ("references", "joins"),
    [
        pytest.param((_to("managed"),), "joins `managed.id`", id="one-target"),
        pytest.param(
            (_to("versions"),),
            "joins `versions.id` (one row per version)",
            id="target-with-history",
        ),
        pytest.param(
            (_to("managed", partial=True),),
            "joins `managed.id` (not every value has a row there)",
            id="partial-alone",
        ),
        pytest.param(
            (_to("managed"), _to("fleet")),
            "joins `managed.id` or `fleet.id`",
            id="split-over-two",
        ),
        pytest.param(
            (_to("managed"), _to("fleet"), _to("spare")),
            "joins `managed.id`, `fleet.id` or `spare.id`",
            id="split-over-three",
        ),
        pytest.param(
            (_to("managed", partial=True), _to("fleet", partial=True)),
            "joins `managed.id` or `fleet.id`",
            id="all-partial",
        ),
        pytest.param(
            (_to("managed", partial=True), _to("fleet")),
            "joins `managed.id` (not every value has a row there) or `fleet.id`",
            id="partial-beside-complete",
        ),
        pytest.param(
            (
                _to("managed", partial=True),
                _to("fleet"),
                _to("spare", partial=True),
            ),
            "joins `managed.id` (not every value has a row there), `fleet.id` or"
            " `spare.id` (not every value has a row there)",
            id="two-partial-beside-complete",
        ),
        pytest.param(
            (_to("numbered", "number"),),
            "joins `numbered.number` (compare as text)",
            id="types-differ",
        ),
        pytest.param(
            (_to("managed", when="own"),),
            "joins `managed.id` when `host_type` is `own`",
            id="one-condition",
        ),
        pytest.param(
            (_to("managed", when="own"), _to("fleet", when="own")),
            "joins `managed.id` or `fleet.id` when `host_type` is `own`",
            id="one-condition-split-over-two",
        ),
        pytest.param(
            (_to("managed", None),), "points at `managed`", id="no-matching-column"
        ),
        pytest.param(
            (_to("versions", None, partial=True),),
            "points at `versions` (one row per version) (not every value has a row"
            " there)",
            id="no-matching-column-with-remarks",
        ),
        pytest.param(
            (_to("managed", None), _to("fleet")),
            "joins `fleet.id` or points at `managed`",
            id="joins-before-points-at",
        ),
        pytest.param(
            (
                _to("managed", None),
                _to("fleet", partial=True),
                _to("spare", None, partial=True),
                _to("versions"),
            ),
            "joins `fleet.id` (not every value has a row there) or `versions.id` (one"
            " row per version) or points at `managed` or `spare` (not every value has"
            " a row there)",
            id="two-of-each",
        ),
    ],
)
def test_one_condition_s_targets_stand_on_the_line(
    emit_dir: Path, references: tuple[ColumnReference, ...], joins: str
) -> None:
    """A column whose targets share one condition, or have none, names them on
    its line, each with what to know before joining."""
    assert _lines(emit_dir, _pointing(*references), "host") == [
        f"- `host` (VARCHAR, {joins})"
    ]


def test_several_conditions_go_under_the_line(emit_dir: Path) -> None:
    """One line per condition, in the order they come; whether a target's
    missing values are marked is settled within its own condition."""
    report = _pointing(
        _to("managed", when="own", partial=True),
        _to("numbered", "number", when="rented"),
        _to("fleet", when="own", partial=True),
        _to("spare", when="lent", partial=True),
        _to("versions", None, when="sold"),
    )

    assert _lines(emit_dir, report, "host") == [
        "- `host` (VARCHAR)",
        "  - when `host_type` is `own`: joins `managed.id` or `fleet.id`",
        "  - when `host_type` is `rented`: joins `numbered.number` (compare as text)",
        "  - when `host_type` is `lent`: joins `spare.id` (not every value has a row"
        " there)",
        "  - when `host_type` is `sold`: points at `versions` (one row per version)",
    ]


@pytest.mark.parametrize(
    ("keys", "mark"),
    [
        (TableKeys(primary_key=("host",), unique=()), ", primary key"),
        (TableKeys(primary_key=("host_type",), unique=(("host",),)), ", unique"),
        (TableKeys(primary_key=("host",), unique=(("host",),)), ", primary key"),
        (TableKeys(primary_key=("host_type",), unique=()), ""),
    ],
    ids=["primary-key", "unique", "both", "neither"],
)
def test_key_mark_follows_the_join(emit_dir: Path, keys: TableKeys, mark: str) -> None:
    """A key column is marked after its join, once."""
    report = replace(_pointing(_to("managed")), keys=keys)

    assert _lines(emit_dir, report, "host") == [
        f"- `host` (VARCHAR, joins `managed.id`{mark})"
    ]


def test_a_join_a_description_and_values_share_the_line(emit_dir: Path) -> None:
    """The line reads: type, join, key, description, unit, values."""
    channel = GrainChannelDoc(
        "Which host.", (EnumOption("h1", None), EnumOption("h2", None))
    )
    report = replace(
        _pointing(_to("managed")),
        keys=TableKeys(primary_key=("host",), unique=()),
        provenance={"host": ColumnProvenance("history", "value", channel=channel)},
    )

    assert _lines(emit_dir, report, "host") == [
        "- `host` (VARCHAR, joins `managed.id`, primary key): Which host."
        " Values: `h1`, `h2`."
    ]


def test_glossed_values_go_under_the_line(emit_dir: Path) -> None:
    """Values that each have a gloss are listed one a line."""
    assert _lines(emit_dir, documented_actor_table_report(), "status") == [
        "- `status` (VARCHAR): Current duty status.",
        "  - `A`: Active and on duty.",
        "  - `I`: Inactive; off duty.",
    ]


def test_one_gloss_puts_every_value_under_the_line(emit_dir: Path) -> None:
    """In a list with any gloss, a value without one stands bare."""
    assert _lines(emit_dir, documented_actor_table_report(), "kind") == [
        "- `kind` (VARCHAR)",
        "  - `Actor`: Hospital staff members.",
        "  - `Team`",
    ]


@pytest.mark.parametrize(
    ("description", "shown"),
    [
        ("Which host.\n\n  The one on duty.\n", "Which host. The one on duty."),
        ("Which host.\n", "Which host."),
        ("Which  host. ", "Which  host. "),
    ],
    ids=["blank-line", "final-newline", "one-line-as-written"],
)
def test_a_description_stays_on_the_line(
    emit_dir: Path, description: str, shown: str
) -> None:
    """A description of several lines is joined into one, its values after it;
    one of a single line is untouched, and the manifest keeps either as
    written."""
    channel = GrainChannelDoc("", (EnumOption("h1", None), EnumOption("h2", None)))
    report = replace(
        _pointing(_to("managed")),
        provenance={"host": ColumnProvenance("history", "value", channel=channel)},
        author_descriptions={"host": description},
    )

    assert _lines(emit_dir, report, "host") == [
        f"- `host` (VARCHAR, joins `managed.id`): {shown} Values: `h1`, `h2`."
    ]
    assert json.dumps(description) in json.dumps(built_manifest(emit_dir, report))


def test_a_declared_value_s_gloss_stays_on_its_line(emit_dir: Path) -> None:
    """A value's gloss of several lines is joined into its one sub-bullet, and
    the manifest keeps it as written."""
    gloss = "The first.\n\nOn duty.\n"
    channel = GrainChannelDoc(
        "Which host.", (EnumOption("h1", gloss), EnumOption("h2", None))
    )
    report = replace(
        _pointing(_to("managed")),
        provenance={"host": ColumnProvenance("history", "value", channel=channel)},
    )

    assert _lines(emit_dir, report, "host") == [
        "- `host` (VARCHAR, joins `managed.id`): Which host.",
        "  - `h1`: The first. On duty.",
        "  - `h2`",
    ]
    assert json.dumps(gloss) in json.dumps(built_manifest(emit_dir, report))


def test_an_event_source_s_description_stays_on_its_line(emit_dir: Path) -> None:
    """A type name's gloss, the author's text for its event source, is joined
    the same way."""
    report = replace(
        event_log_table_report(),
        kind_values={
            "item_type": (
                KindValueEntry("Actor", "actor", "A staffer.\nOn duty."),
                KindValueEntry("Team", "team", None),
            )
        },
    )

    assert _lines(emit_dir, report, "item_type") == [
        "- `item_type` (VARCHAR): What type of thing changed.",
        "  - `Actor`: A staffer. On duty.",
        "  - `Team`",
    ]


def test_conditions_come_before_values_under_the_line(emit_dir: Path) -> None:
    """A column with both gives where it joins first."""
    report = replace(
        event_log_table_report(),
        references={
            "item_type": (_to("managed", when="own"), _to("fleet", when="rented"))
        },
    )

    assert _lines(emit_dir, report, "item_type") == [
        "- `item_type` (VARCHAR): What type of thing changed.",
        "  - when `host_type` is `own`: joins `managed.id`",
        "  - when `host_type` is `rented`: joins `fleet.id`",
        "  - `Actor`: Hospital staff members.",
        "  - `Team`",
    ]

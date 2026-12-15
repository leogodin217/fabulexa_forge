"""Parse rules of a source table's `state` (Claim 11, parse): the lifecycle
selector loads on the `kind` form, is refused on the `membership` form at its
own path, and carries `PredicateValue`'s well-formedness per entry.

Each case is the YAML text an author writes for one source table, parsed
through `ExportConfig`.
"""

from __future__ import annotations

import pytest
import yaml
from pydantic import ValidationError

from fabulexa_forge.config.models import ExportConfig, NotIn

_STATE_PATH = ("source", "tables", 0, "state")
"""The config path of the one table's `state`."""

_MEMBERSHIP_REFUSAL = (
    "`state` selects records; on a membership unit select with `where` over"
    " element fields"
)


def _parse(population: str, state_text: str) -> ExportConfig:
    """Parse a source config with one table whose population line is
    `population` and whose `state` is `state_text`.

    Args:
        population: The table's population line (`kind: …` or
            `membership: …`).
        state_text: The YAML text after `state:`.

    Returns:
        The parsed config.
    """
    text = (
        "title: Test export\nmode: source\n"
        "source:\n"
        "  tables:\n"
        "    - name: wards\n"
        f"      {population}\n"
        f"      state: {state_text}\n"
    )
    return ExportConfig.model_validate(yaml.safe_load(text))


def _refusal(
    population: str, state_text: str
) -> list[tuple[tuple[int | str, ...], str]]:
    """The (location, message) of every error parsing the table raises.

    Args:
        population: The table's population line.
        state_text: The YAML text after `state:`.

    Returns:
        Each error's `loc` and `msg`.
    """
    with pytest.raises(ValidationError) as excinfo:
        _parse(population, state_text)
    return [(tuple(error["loc"]), error["msg"]) for error in excinfo.value.errors()]


@pytest.mark.parametrize(
    ("state_text", "expected"),
    [
        pytest.param("{visit: [arrived]}", {"visit": ["arrived"]}, id="list"),
        pytest.param("{visit: arrived}", {"visit": "arrived"}, id="scalar"),
        pytest.param(
            "{visit: {not_in: [arrived, null]}}",
            {"visit": NotIn(not_in=["arrived", None])},
            id="not-in",
        ),
        pytest.param(
            "{visit: [arrived], billing: [null]}",
            {"visit": ["arrived"], "billing": [None]},
            id="two-lifecycles",
        ),
    ],
)
def test_state_on_kind_table_loads(state_text: str, expected: object) -> None:
    """`state` on a `kind` table parses to the mapping written, entries in
    order."""
    config = _parse("kind: patient", state_text)

    assert config.source is not None
    assert config.source.tables[0].state == expected


def test_state_absent_is_none() -> None:
    """A table without `state` parses with `state` None."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "source",
            "source": {"tables": [{"name": "t", "kind": "patient"}]},
        }
    )

    assert config.source is not None
    assert config.source.tables[0].state is None


def test_state_on_membership_table_refused_at_its_path() -> None:
    """`state` on a `membership` table is refused at the field's path with
    the doc's message."""
    errors = _refusal(
        "membership: {kind: patient, property: roles__bound}", "{visit: [arrived]}"
    )

    assert len(errors) == 1
    location, message = errors[0]
    assert location == _STATE_PATH
    assert _MEMBERSHIP_REFUSAL in message


@pytest.mark.parametrize(
    "state_text",
    [
        pytest.param("{visit: null}", id="bare-null"),
        pytest.param("{visit: }", id="key-with-no-value"),
        pytest.param("{visit: {not_in: null}}", id="not-in-bare-null"),
    ],
)
def test_bare_null_entry_refused_with_hint(state_text: str) -> None:
    """A bare null entry value — inside `not_in` too — is refused at the
    entry's path, telling the author to write `[null]`."""
    errors = _refusal("kind: patient", state_text)

    assert len(errors) == 1
    location, message = errors[0]
    assert location[: len(_STATE_PATH) + 1] == (*_STATE_PATH, "visit")
    assert "write `[null]` to select NULL" in message


@pytest.mark.parametrize(
    ("state_text", "message_part"),
    [
        pytest.param("{visit: []}", "must not be an empty list", id="empty-list"),
        pytest.param(
            "{visit: [arrived, arrived]}",
            "duplicate element(s): ['arrived']",
            id="repeated-element",
        ),
    ],
)
def test_malformed_entry_refused_at_entry_path(
    state_text: str, message_part: str
) -> None:
    """An empty list or a repeated element is refused at the entry's path."""
    errors = _refusal("kind: patient", state_text)

    assert len(errors) == 1
    location, message = errors[0]
    assert location[: len(_STATE_PATH) + 1] == (*_STATE_PATH, "visit")
    assert message_part in message


def test_empty_state_refused_at_its_path() -> None:
    """A present-but-empty `state` mapping is refused at the field's path."""
    errors = _refusal("kind: patient", "{}")

    assert [location for location, _ in errors] == [_STATE_PATH]

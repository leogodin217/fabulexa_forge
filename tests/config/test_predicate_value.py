"""Parse rules of `PredicateValue` (Claim 4): the forms every predicate surface
accepts and the malformed values refused at the offending entry's path.

Each case is the YAML text an author writes for one source table's `where`
entry, parsed through `ExportConfig` — so a key written with no value and a
commented-out value reach the model exactly as YAML delivers them.
"""

from __future__ import annotations

import pytest
import yaml
from pydantic import ValidationError

from fabulexa_forge.config.models import ExportConfig, NotIn

_ENTRY_PATH = ("source", "tables", 0, "where", "prop__ward")
"""The config path of the one `where` entry every case writes."""

_BARE_NULL_HINT = "write `[null]` to select NULL"


def _parse(entry_text: str) -> ExportConfig:
    """Parse a source config whose one table's `where` holds `prop__ward:`
    followed by `entry_text` on the same line.

    Args:
        entry_text: The YAML text after `prop__ward:`.

    Returns:
        The parsed config.
    """
    text = (
        "title: Test export\nmode: source\n"
        "source:\n"
        "  tables:\n"
        "    - name: wards\n"
        "      kind: patient\n"
        "      where:\n"
        f"        prop__ward: {entry_text}\n"
    )
    return ExportConfig.model_validate(yaml.safe_load(text))


def _refusal(entry_text: str) -> list[tuple[tuple[int | str, ...], str]]:
    """The (location, message) of every error parsing `entry_text` raises.

    Args:
        entry_text: The YAML text after `prop__ward:`.

    Returns:
        Each error's `loc` and `msg`.
    """
    with pytest.raises(ValidationError) as excinfo:
        _parse(entry_text)
    return [(tuple(error["loc"]), error["msg"]) for error in excinfo.value.errors()]


def _where_value(config: ExportConfig) -> object:
    """The parsed `prop__ward` value of the one table."""
    assert config.source is not None
    where = config.source.tables[0].where
    assert where is not None
    return where["prop__ward"]


@pytest.mark.parametrize(
    ("entry_text", "expected"),
    [
        ("[null]", [None]),
        ("[north, null]", ["north", None]),
        ("{not_in: north}", NotIn(not_in="north")),
        ("{not_in: [north, null]}", NotIn(not_in=["north", None])),
        ("{not_in: [null]}", NotIn(not_in=[None])),
    ],
)
def test_new_forms_accepted(entry_text: str, expected: object) -> None:
    """`[null]`, `[a, null]` and `{not_in: …}` over a scalar or a list parse
    to the value written."""
    assert _where_value(_parse(entry_text)) == expected


@pytest.mark.parametrize(
    "entry_text",
    [
        pytest.param("null", id="bare-null"),
        pytest.param("", id="key-with-no-value"),
        pytest.param("# north", id="commented-out-value"),
        pytest.param("{not_in: null}", id="not-in-bare-null"),
        pytest.param("{not_in: }", id="not-in-key-with-no-value"),
    ],
)
def test_bare_null_refused_at_entry_path_with_hint(entry_text: str) -> None:
    """A bare null — written, a key with no value, a commented-out value, or
    inside `not_in` — is refused at the entry's path, telling the author to
    write `[null]`."""
    errors = _refusal(entry_text)

    assert len(errors) == 1
    location, message = errors[0]
    assert location[: len(_ENTRY_PATH)] == _ENTRY_PATH
    assert _BARE_NULL_HINT in message


@pytest.mark.parametrize(
    ("entry_text", "message_part"),
    [
        pytest.param("[]", "must not be an empty list", id="empty-list"),
        pytest.param("[north, north]", "duplicate element(s): ['north']", id="dup"),
        pytest.param("[null, null]", "duplicate element(s): [None]", id="two-nulls"),
        pytest.param("{not_in: []}", "must not be an empty list", id="not-in-empty"),
        pytest.param(
            "{not_in: {not_in: north}}", "Input should be a valid", id="nested-not-in"
        ),
        pytest.param(
            "{not_in: north, x: south}",
            "Extra inputs are not permitted",
            id="not-in-extra-key",
        ),
    ],
)
def test_malformed_values_refused_at_entry_path(
    entry_text: str, message_part: str
) -> None:
    """An empty list, a repeated element (two nulls included), an empty
    `not_in`, a nested `not_in` and a `not_in` beside another key are refused,
    every error located under the entry's path and naming what is wrong."""
    errors = _refusal(entry_text)

    assert errors
    assert all(location[: len(_ENTRY_PATH)] == _ENTRY_PATH for location, _ in errors)
    assert any(message_part in message for _, message in errors)

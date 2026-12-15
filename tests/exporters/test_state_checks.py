"""The one `state` check of every mode (`check_state_selection` over
`lifecycle_state_domain`; Claims 9 and 11): a `state` key must be a
lifecycle of the subject kind, and its value is checked against that
lifecycle's states as any predicate value is against a declared domain —
elements inside `not_in` included, null never refused, a `not_in` excluding
every state and null refused.

The cross-mode cases run each condition through each mode's load path — a
source state table, a source records events source, a dimensional records
table and a kind stream over the same kind — so every mode raises one error
per condition, at its own config path, and a lifecycle's state column as a
`where` key is refused with StateColumnAsWhereKey in each (Claim 10).

Every case reads the spanning fixture's sidecar (`_support.spanning`):
`customer` runs `loyalty` (member, gold, lapsed), `order` runs `fulfilment`
(placed, dispatched, delivered), `engine__decision` is an engine kind.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.dimensional_export import export_dimensional_tables
from _support.notices import discard_notice_sink
from _support.source_export import export_source_tables
from _support.spanning import write_spanning
from pydantic import TypeAdapter

from exporters.streaming._helpers import collect_events
from fabulexa_forge.config.models import StateSelection, StreamConfig
from fabulexa_forge.errors import (
    PredicateSelectsNothing,
    PredicateValueOutsideDomain,
    StateColumnAsWhereKey,
    StateLifecycleUnknown,
)
from fabulexa_forge.exporters.selection_spine import (
    TypedPredicate,
    check_state_selection,
    lifecycle_state_domain,
)
from fabulexa_forge.predicate_values import DeclaredDomain
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_LOCATION = "source.tables[t]"
"""The unit location every check names."""

_FULFILMENT_STATES = ("placed", "dispatched", "delivered")


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean spanning fixture, written once per module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def check(emit_dir: Path, kind: str, selection: object) -> Mapping[str, TypedPredicate]:
    """Run `check_state_selection` over `kind` at `_LOCATION`, `selection`
    parsed as the config parses a `state` mapping.

    Args:
        emit_dir: The spanning fixture.
        kind: The unit's subject kind.
        selection: The `state` mapping as an author writes it.

    Returns:
        Lifecycle -> the entry's typed form.
    """
    parsed = TypeAdapter(StateSelection).validate_python(selection)
    with open_emit(emit_dir) as emit:
        return check_state_selection(emit.sidecar, kind, parsed, _LOCATION)


def test_lifecycle_state_domain_is_the_registry_states(emit_dir: Path) -> None:
    """A lifecycle's domain is its declared states in order, described by
    lifecycle and type, with no numeric bounds."""
    with open_emit(emit_dir) as emit:
        domain = lifecycle_state_domain(emit.sidecar, "order", "fulfilment", "loc")

    assert domain == DeclaredDomain(
        _FULFILMENT_STATES,
        None,
        None,
        "a state of lifecycle 'fulfilment' (type order)",
    )


@pytest.mark.parametrize(
    ("kind", "lifecycle", "expected"),
    [
        pytest.param(
            "order",
            "fulfilmant",
            "source.tables[t].state.fulfilmant:\n"
            "  'fulfilmant' is not a lifecycle of type order.\n"
            "  Its lifecycles: fulfilment.\n"
            "  Did you mean 'fulfilment'?",
            id="unknown-close-match",
        ),
        pytest.param(
            "customer",
            "fulfilment",
            "source.tables[t].state.fulfilment:\n"
            "  'fulfilment' is not a lifecycle of type customer.\n"
            "  Its lifecycles: loyalty.",
            id="another-types-lifecycle",
        ),
        pytest.param(
            "engine__decision",
            "fulfilment",
            "source.tables[t].state.fulfilment:\n"
            "  'fulfilment' is not a lifecycle of engine kind engine__decision,"
            " which runs no lifecycle.",
            id="engine-kind",
        ),
    ],
)
def test_lifecycle_not_of_the_kind_refused(
    kind: str, lifecycle: str, expected: str, emit_dir: Path
) -> None:
    """A key that is not a lifecycle of the subject kind — a typo, another
    type's lifecycle, any lifecycle on an engine kind — is refused at the
    entry's path, naming the kind's lifecycles and the close match."""
    with pytest.raises(StateLifecycleUnknown) as excinfo:
        check(emit_dir, kind, {lifecycle: ["placed"]})

    assert str(excinfo.value) == expected


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(["dispached"], id="positive"),
        pytest.param({"not_in": ["placed", "dispached"]}, id="inside-not-in"),
    ],
)
def test_element_outside_the_states_refused(value: object, emit_dir: Path) -> None:
    """An element that is not a state of the lifecycle is refused — inside
    `not_in` too — naming the lifecycle's states and the close match."""
    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        check(emit_dir, "order", {"fulfilment": value})

    assert str(excinfo.value) == (
        "source.tables[t].state.fulfilment:\n"
        "  'dispached' is not a state of lifecycle 'fulfilment' (type order).\n"
        "  Declared values: placed, dispatched, delivered.\n"
        "  Did you mean 'dispatched'?"
    )


def test_not_in_every_state_and_null_selects_nothing(emit_dir: Path) -> None:
    """`{not_in: [every state, null]}` excludes every record: refused with
    PredicateSelectsNothing at the entry's path (Claim 9)."""
    with pytest.raises(PredicateSelectsNothing, match=r"^source\.tables\[t\]\.state"):
        check(
            emit_dir, "order", {"fulfilment": {"not_in": [*_FULFILMENT_STATES, None]}}
        )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param([None], TypedPredicate(frozenset({None}), False), id="null"),
        pytest.param(
            {"not_in": list(_FULFILMENT_STATES)},
            TypedPredicate(frozenset(_FULFILMENT_STATES), True),
            id="not-in-every-state-keeps-null",
        ),
        pytest.param(
            ["placed", None],
            TypedPredicate(frozenset({"placed", None}), False),
            id="state-or-null",
        ),
    ],
)
def test_accepted_values_typed(
    value: object, expected: TypedPredicate, emit_dir: Path
) -> None:
    """`[null]` is never refused; a `not_in` of every state without null
    still selects the never-started records; each entry returns its typed
    form."""
    assert check(emit_dir, "order", {"fulfilment": value}) == {"fulfilment": expected}


def test_entry_refusal_names_its_own_lifecycle(emit_dir: Path) -> None:
    """Entries are checked in order, each at `<location>.state.<lifecycle>`:
    a valid first entry passes and the second's refusal names its own
    path."""
    with pytest.raises(
        StateLifecycleUnknown, match=r"^source\.tables\[t\]\.state\.loyalty:"
    ):
        check(emit_dir, "order", {"fulfilment": ["placed"], "loyalty": ["gold"]})


# ---------------------------------------------------------------------------
# One error per condition in source, dimensional and streaming (the load paths)
# ---------------------------------------------------------------------------

_TABLE_PATHS = {
    "source": "source.tables[t]",
    "events": "source.events.sources[0]",
    "dimensional": "dimensional.tables[t].source",
    "streaming": "streams[t]",
}
"""Each mode's config path of its one unit `t`."""


def _export_one_unit(
    mode: str, selection: dict[str, object], tmp_path: Path, emit_dir: Path
) -> None:
    """Export one unit `t` over `order` in `mode`, its source keys extended
    by `selection` (`state` / `where`) — a source state table, a source
    records events source, a type-1 dimensional records dim, or a kind
    stream.

    Args:
        mode: `source`, `events`, `dimensional` or `streaming`.
        selection: The unit's `state` / `where` as an author writes them.
        tmp_path: A scratch directory for the source export's output.
        emit_dir: The spanning fixture.
    """
    if mode == "source":
        config = {
            "title": "Test export",
            "mode": "source",
            "source": {"tables": [{"name": "t", "kind": "order", **selection}]},
        }
        export_source_tables(emit_dir, config, tmp_path / "o.duckdb")
        return
    if mode == "events":
        config = {
            "title": "Test export",
            "mode": "source",
            "source": {
                "events": {"name": "t", "sources": [{"kind": "order", **selection}]}
            },
        }
        export_source_tables(emit_dir, config, tmp_path / "o.duckdb")
        return
    if mode == "streaming":
        stream = {"name": "t", "kind": "order", "properties": ["customer"]}
        stream_config = StreamConfig.model_validate(
            {"content": "state-changes", "streams": [{**stream, **selection}]}
        )
        collect_events(emit_dir, stream_config, discard_notice_sink)
        return
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "t",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "order", **selection},
                    "key": ["id"],
                    "columns": [{"name": "id", "from": "record_id"}],
                }
            ]
        },
    }
    export_dimensional_tables(emit_dir, config)


@pytest.mark.parametrize("mode", ["source", "events", "dimensional", "streaming"])
@pytest.mark.parametrize(
    ("selection", "error", "suffix"),
    [
        pytest.param(
            {"state": {"fulfilmant": ["placed"]}},
            StateLifecycleUnknown,
            ".state.fulfilmant:\n  'fulfilmant' is not a lifecycle of type order.",
            id="unknown-lifecycle",
        ),
        pytest.param(
            {"state": {"fulfilment": {"not_in": ["dispached"]}}},
            PredicateValueOutsideDomain,
            ".state.fulfilment:\n  'dispached' is not a state of lifecycle"
            " 'fulfilment' (type order).",
            id="outside-the-states",
        ),
        pytest.param(
            {"state": {"fulfilment": {"not_in": [*_FULFILMENT_STATES, None]}}},
            PredicateSelectsNothing,
            ".state.fulfilment",
            id="selects-nothing",
        ),
        pytest.param(
            {"where": {"prop__state__fulfilment": "placed"}},
            StateColumnAsWhereKey,
            ".where.prop__state__fulfilment: select the state of lifecycle"
            " 'fulfilment' with `state: {fulfilment: …}`",
            id="state-column-where-key",
        ),
    ],
)
def test_each_mode_refuses_each_condition_at_load(
    mode: str,
    selection: dict[str, object],
    error: type[Exception],
    suffix: str,
    tmp_path: Path,
    emit_dir: Path,
) -> None:
    """Each condition raises its one error in source (state table and
    events source), dimensional and streaming, at load, naming the mode's
    own path to the unit."""
    with pytest.raises(error) as excinfo:
        _export_one_unit(mode, selection, tmp_path, emit_dir)

    assert str(excinfo.value).startswith(f"{_TABLE_PATHS[mode]}{suffix}")

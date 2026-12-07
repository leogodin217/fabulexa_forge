"""Tier-1 playback on a bundle `corrupt` marked: the marked-bundle rule for atom
selections (design doc § The marked-bundle rule for atom selections; claims
15-17, doc decisions 22-23).

The marked bundle is the spanning fixture after one `corrupt` run dropping
`courier.prop__name` and the holders table's `elem__claim`; the Defect bundle
is the spanning fixture, hand-marked, whose holders table lacks
`member__holder__id` (`corrupt` cannot drop a reference column).
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import Defect
from _support.spanning import write_spanning
from reader._spanning_variants import _chain, _drop_column, _execute

from exporters._corrupted_bundles import unmarked_copy
from fabulexa_forge.config.models import CorruptConfig, SchemaDrift, Target
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.notices import OMITTED_FROM_OUTPUT, Notice, column_absent_notice
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.head import open_playback
from fabulexa_forge.playback.types import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.playback.events import PlaybackEvent
    from fabulexa_forge.reader.emit import Emit

_HOLDERS_TABLE = "membership__courier__capacity__holders"

_RECORD_SITE = "record atom 'courier' (properties)"

_MEMBERSHIP_SITE = "membership atom 'courier.capacity__holders' (fields)"

_T = 30
"""A position inside the run: both holders have joined."""

_DROPS = (
    SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__courier"),
        drop=["prop__name"],
    ),
    SchemaDrift(
        kind="schema_drift", target=Target(table=_HOLDERS_TABLE), drop=["elem__claim"]
    ),
)
"""One operation per table: an author constant, and an engine-written
table's element field."""


def _mark(sidecar: dict[str, object]) -> dict[str, object]:
    """Add the `forge_corruption` marker a corrupt run writes."""
    sidecar["forge_corruption"] = [
        {"code_version": "0.1.0", "config_fingerprint": "a" * 64}
    ]
    return sidecar


_HOLDER_ID_DROPPED = Defect(
    name="holder_id_dropped_marked",
    sidecar=partial(
        _chain,
        edits=(
            partial(_drop_column, table=_HOLDERS_TABLE, column="member__holder__id"),
            _mark,
        ),
    ),
    database=partial(
        _execute,
        statements=(
            f'ALTER TABLE "{_HOLDERS_TABLE}" DROP COLUMN "member__holder__id"',
        ),
    ),
)
"""Decision 23's hand-made bundle: the holders table keeps
`member__holder__kind` alone; marked."""


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture after one corrupt run applying `_DROPS`."""
    root = tmp_path_factory.mktemp("marked")
    clean = root / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    with open_emit(clean) as emit:
        corrupt_emit(emit, CorruptConfig(seed=1, operations=list(_DROPS)), root / "b")
    return root / "b"


@pytest.fixture(scope="module")
def unmarked(marked: Path) -> Path:
    """The marked bundle with its marker removed."""
    return unmarked_copy(marked)


@pytest.fixture(scope="module")
def holder_id_dropped(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Decision 23's Defect bundle."""
    path = tmp_path_factory.mktemp("holder_id_dropped")
    write_spanning(path, _HOLDER_ID_DROPPED)
    return path


def _courier(properties: tuple[str, ...] | None) -> RecordAtomSelection:
    return RecordAtomSelection(kind="courier", properties=properties, record_ids=None)


def _holders(fields: tuple[str, ...] | None) -> MembershipAtomSelection:
    return MembershipAtomSelection(
        owner_kind="courier",
        property_name="capacity__holders",
        fields=fields,
        owner_record_ids=None,
    )


def _selection(
    properties: tuple[str, ...] | None, fields: tuple[str, ...] | None
) -> PlaybackSelection:
    return PlaybackSelection(
        records=(_courier(properties),), memberships=(_holders(fields),)
    )


_NAMING_ABSENT = _selection(("name", "capacity__units"), ("claim", "holder"))

_WITHOUT_ABSENT = _selection(("capacity__units",), ("holder",))


def _answers(
    emit: Emit, selection: PlaybackSelection
) -> tuple[list[PlaybackEvent], list[list[str]], list[dict[str, list[object]]]]:
    """The selection's events and its snapshot at `_T`: column names and
    contents of the courier and holders tables."""
    playback = open_playback(emit, selection, None, discard_notice_sink)
    snapshot = playback.snapshot(_T)
    tables = (
        snapshot.record_state("courier"),
        snapshot.membership_state("courier", "capacity__holders"),
    )
    return (
        list(playback.events(None, None)),
        [table.column_names for table in tables],
        [table.to_pydict() for table in tables],
    )


def _open_recording(bundle: Path, selection: PlaybackSelection) -> list[Notice]:
    """The notices `open_playback` delivers for `selection` on `bundle`."""
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        open_playback(emit, selection, None, sink)
    return sink.notices


# ---------------------------------------------------------------------------
# Claim 15: absent names are omitted with one notice each
# ---------------------------------------------------------------------------


def test_absent_names_give_one_notice_each_in_selection_order(marked: Path) -> None:
    assert _open_recording(marked, _NAMING_ABSENT) == [
        column_absent_notice(
            "records__courier", "name", _RECORD_SITE, OMITTED_FROM_OUTPUT
        ),
        column_absent_notice(
            _HOLDERS_TABLE, "claim", _MEMBERSHIP_SITE, OMITTED_FROM_OUTPUT
        ),
    ]


def test_answers_omit_absent_columns_and_equal_the_selection_without_them(
    marked: Path,
) -> None:
    """events and snapshot omit prop__name / elem__claim, keep the rest, and
    equal (event set and seq included) the selection naming neither."""
    with open_emit(marked) as emit:
        events, columns, contents = _answers(emit, _NAMING_ABSENT)
        assert (events, columns, contents) == _answers(emit, _WITHOUT_ABSENT)

    courier_columns, holders_columns = columns
    assert "prop__name" not in courier_columns
    assert "prop__capacity__units" in courier_columns
    assert holders_columns == [
        "record_id",
        "joined_sim_time",
        "join_index",
        "member__holder__kind",
        "member__holder__id",
    ]
    afters = [event.after for event in events if event.after is not None]
    assert [event.op for event in events].count("join") == 2
    assert all(
        "prop__name" not in after and "elem__claim" not in after for after in afters
    )
    assert any("prop__capacity__units" in after for after in afters)
    assert any("member__holder__id" in after for after in afters)


def test_unmarked_copy_raises_todays_error(unmarked: Path) -> None:
    with open_emit(unmarked) as emit, pytest.raises(PlaybackError) as excinfo:
        open_playback(emit, _NAMING_ABSENT, None, discard_notice_sink)
    assert str(excinfo.value) == "kind 'courier' has no property 'name'"


def test_identity_named_property_gives_the_notice_when_marked(marked: Path) -> None:
    """Decision 22: `origin` (no prop__origin) is a notice on the marked
    bundle, not PropertiesDisjointFromIdentity."""
    selection = PlaybackSelection(records=(_courier(("origin",)),), memberships=())
    assert _open_recording(marked, selection) == [
        column_absent_notice(
            "records__courier", "origin", _RECORD_SITE, OMITTED_FROM_OUTPUT
        )
    ]


def test_identity_named_property_refuses_when_unmarked(unmarked: Path) -> None:
    selection = PlaybackSelection(records=(_courier(("origin",)),), memberships=())
    with open_emit(unmarked) as emit, pytest.raises(PlaybackError) as excinfo:
        open_playback(emit, selection, None, discard_notice_sink)
    assert str(excinfo.value) == (
        "record atom 'courier': 'origin' is an identity surface — "
        "declare it in identity, not properties"
    )


def test_full_sets_are_the_bundles_own_without_notice(marked: Path) -> None:
    """properties=None / fields=None: the full sets the marked bundle
    declares, no notice."""
    sink = RecordingNoticeSink()
    with open_emit(marked) as emit:
        snapshot = open_playback(emit, _selection(None, None), None, sink).snapshot(_T)
        courier = snapshot.record_state("courier").column_names
        holders = snapshot.membership_state("courier", "capacity__holders").column_names
    assert sink.notices == []
    assert [name for name in courier if name.startswith("prop__")] == [
        "prop__capacity__units",
        "prop__capacity__allocated",
        "prop__capacity__queue",
    ]
    assert holders == [
        "record_id",
        "joined_sim_time",
        "join_index",
        "member__holder__kind",
        "member__holder__id",
    ]


# ---------------------------------------------------------------------------
# Decision 23: a reference field missing one column is absent whole
# ---------------------------------------------------------------------------


def test_half_reference_named_gives_the_notice(holder_id_dropped: Path) -> None:
    selection = PlaybackSelection(records=(), memberships=(_holders(("holder",)),))
    assert _open_recording(holder_id_dropped, selection) == [
        column_absent_notice(
            _HOLDERS_TABLE, "holder", _MEMBERSHIP_SITE, OMITTED_FROM_OUTPUT
        )
    ]


def test_half_reference_absent_from_full_set_and_plays(holder_id_dropped: Path) -> None:
    """fields=None omits `holder` whole; events(None, None) plays to the end."""
    selection = PlaybackSelection(records=(), memberships=(_holders(None),))
    with open_emit(holder_id_dropped) as emit:
        playback = open_playback(emit, selection, None, discard_notice_sink)
        events = list(playback.events(None, None))
        holders = playback.snapshot(_T).membership_state("courier", "capacity__holders")
    assert holders.column_names == [
        "record_id",
        "joined_sim_time",
        "join_index",
        "elem__claim",
    ]
    joins = [event.after for event in events if event.op == "join"]
    assert len(joins) == 2
    assert all(
        after is not None and not any(key.startswith("member__holder") for key in after)
        for after in joins
    )


# ---------------------------------------------------------------------------
# Claim 16: identity, kinds, pairs and slice_only stay strict
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("selection", "message"),
    [
        (
            PlaybackSelection(
                records=(
                    RecordAtomSelection(
                        kind="courier",
                        properties=(),
                        record_ids=None,
                        identity=("record_id", "presentation_id"),
                    ),
                ),
                memberships=(),
            ),
            "record atom 'courier': the kind mints no presentation_id",
        ),
        (
            PlaybackSelection(
                records=(
                    RecordAtomSelection(kind="ghost", properties=(), record_ids=None),
                ),
                memberships=(),
            ),
            "unknown kind 'ghost'",
        ),
        (
            PlaybackSelection(
                records=(),
                memberships=(
                    MembershipAtomSelection(
                        owner_kind="courier",
                        property_name="ghost",
                        fields=(),
                        owner_record_ids=None,
                    ),
                ),
            ),
            "no membership table for 'courier'.'ghost'",
        ),
        (
            PlaybackSelection(
                records=(_courier(("capacity__retiring",)),), memberships=()
            ),
            "property 'capacity__retiring' on kind 'courier' is slice_only — "
            "its value at T is unknowable",
        ),
    ],
    ids=["identity", "kind", "pair", "slice_only"],
)
def test_strict_sites_raise_on_marked_bundle(
    marked: Path, selection: PlaybackSelection, message: str
) -> None:
    sink = RecordingNoticeSink()
    with open_emit(marked) as emit, pytest.raises(PlaybackError) as excinfo:
        open_playback(emit, selection, None, sink)
    assert str(excinfo.value) == message
    assert sink.notices == []


# ---------------------------------------------------------------------------
# Claim 17: the sink is required; asks deliver no notice
# ---------------------------------------------------------------------------


def test_open_without_sink_is_a_type_error(marked: Path) -> None:
    with open_emit(marked) as emit, pytest.raises(TypeError):
        open_playback(emit, _NAMING_ABSENT, None)  # type: ignore[call-arg]


def test_asks_after_open_deliver_no_notice(marked: Path) -> None:
    sink = RecordingNoticeSink()
    with open_emit(marked) as emit:
        playback = open_playback(emit, _NAMING_ABSENT, None, sink)
        list(playback.events(None, None))
        snapshot = playback.snapshot(_T)
        snapshot.record_state("courier")
        snapshot.membership_state("courier", "capacity__holders")
        position = playback.seek(_T)
        position.snapshot().record_state("courier")
        position.snapshot().membership_state("courier", "capacity__holders")
        list(position.events())
    assert len(sink.notices) == 2


@pytest.mark.parametrize(
    ("selection_type", "arguments"),
    [
        (RecordAtomSelection, ("courier", None, None)),
        (MembershipAtomSelection, ("courier", "capacity__holders", None, None)),
        (PlaybackSelection, ((), ())),
    ],
    ids=["record", "membership", "selection"],
)
def test_positional_selection_is_a_type_error(
    selection_type: Callable[..., object], arguments: tuple[object, ...]
) -> None:
    with pytest.raises(TypeError):
        selection_type(*arguments)

#!/usr/bin/env python
"""
Demo: the marked-bundle rule and the keyword-only selection surface.

Builds the claim-15 marked bundle: the spanning fixture corrupted by one
`corrupt` run that drops `courier.prop__name` and `courier.capacity__holders`'
`elem__claim` (one `schema_drift` per table). Opens a selection naming
`properties=("name", "capacity__units")` and `fields=("claim", "holder")` with a
printing sink: prints the two `column-absent-from-corrupted-bundle` notices
(checked against `column_absent_notice`) and one `courier` event, whose
after-image omits `prop__name`. Then shows the unmarked copy's `PlaybackError`
for the same selection, and the `TypeError` of a positional selection and of an
`open_playback` call without a sink.

Sprint: playback-selection-surface
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/playback-selection-surface/demos/
        phase_3_marked_bundle.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from exporters._corrupted_bundles import unmarked_copy  # noqa: E402
from fabulexa_forge.config.models import (  # noqa: E402
    CorruptConfig,
    SchemaDrift,
    Target,
)
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.notices import (  # noqa: E402
    OMITTED_FROM_OUTPUT,
    column_absent_notice,
)
from fabulexa_forge.playback import (  # noqa: E402
    MembershipAtomSelection,
    PlaybackError,
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.notices import Notice

KIND = "courier"
COLLECTION = "capacity__holders"
MEMBERSHIP_TABLE = "membership__courier__capacity__holders"

DROPS = CorruptConfig(
    seed=1,
    operations=[
        SchemaDrift(
            kind="schema_drift",
            target=Target(table=f"records__{KIND}"),
            drop=["prop__name"],
        ),
        SchemaDrift(
            kind="schema_drift",
            target=Target(table=MEMBERSHIP_TABLE),
            drop=["elem__claim"],
        ),
    ],
)

SELECTION = PlaybackSelection(
    records=(
        RecordAtomSelection(
            kind=KIND, properties=("name", "capacity__units"), record_ids=None
        ),
    ),
    memberships=(
        MembershipAtomSelection(
            owner_kind=KIND,
            property_name=COLLECTION,
            fields=("claim", "holder"),
            owner_record_ids=None,
        ),
    ),
)

EXPECTED_MESSAGES = [
    column_absent_notice(
        f"records__{KIND}",
        "name",
        f"record atom '{KIND}' (properties)",
        OMITTED_FROM_OUTPUT,
    ).message,
    column_absent_notice(
        MEMBERSHIP_TABLE,
        "claim",
        f"membership atom '{KIND}.{COLLECTION}' (fields)",
        OMITTED_FROM_OUTPUT,
    ).message,
]


def build_marked_bundle(root: Path) -> Path:
    """The spanning fixture under `root/clean`, corrupted into `root/marked`."""
    clean = root / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    marked = root / "marked"
    with open_emit(clean) as emit:
        corrupt_emit(emit, DROPS, marked)
    return marked


def show_marked(bundle: Path) -> bool:
    """Open the selection on the marked bundle; print notices and one event."""
    notices: list[Notice] = []

    def printing_sink(notice: Notice) -> None:
        print(f"  notice [{notice.code}]: {notice.message}")
        notices.append(notice)

    print("marked bundle: open_playback with a printing sink")
    with open_emit(bundle) as emit:
        playback = open_playback(emit, SELECTION, None, printing_sink)
        event = next(e for e in playback.events(None, None) if e.atom.kind == KIND)
        membership = next(
            e for e in playback.events(None, None) if e.op in ("join", "leave")
        )
    print(f"  courier event: seq={event.seq} op={event.op} after={event.after}")
    print(f"  membership event: op={membership.op} after={membership.after}")
    ok = [n.message for n in notices] == EXPECTED_MESSAGES
    ok &= event.after is not None and "prop__name" not in event.after
    ok &= "prop__capacity__units" in (event.after or {})
    ok &= membership.after is not None and "elem__claim" not in membership.after
    print(f"  two notices, in selection order, absent names omitted: {ok}")
    return ok


def show_unmarked(bundle: Path) -> bool:
    """The unmarked copy raises today's PlaybackError for the same selection."""
    print("unmarked copy: the same selection")
    with open_emit(unmarked_copy(bundle)) as emit:
        try:
            open_playback(emit, SELECTION, None, lambda _notice: None)
        except PlaybackError as exc:
            print(f"  PlaybackError: {exc}")
            return str(exc) == f"kind {KIND!r} has no property 'name'"
    return False


def raises_type_error(label: str, call: Any, *args: Any) -> bool:
    """Whether `call(*args)` raises TypeError; prints the outcome."""
    try:
        call(*args)
    except TypeError as exc:
        print(f"  {label}: TypeError: {exc}")
        return True
    print(f"  {label}: no TypeError")
    return False


def show_type_errors(bundle: Path) -> bool:
    """A positional selection and a sinkless open_playback raise TypeError."""
    print("keyword-only selections and the required sink")
    ok = raises_type_error(
        'RecordAtomSelection("courier", None, None)',
        RecordAtomSelection,
        KIND,
        None,
        None,
    )
    ok &= raises_type_error(
        "MembershipAtomSelection(owner, property, None, None)",
        MembershipAtomSelection,
        KIND,
        COLLECTION,
        None,
        None,
    )
    ok &= raises_type_error("PlaybackSelection((), ())", PlaybackSelection, (), ())
    with open_emit(bundle) as emit:
        ok &= raises_type_error(
            "open_playback(emit, selection, anchor)",
            open_playback,
            emit,
            SELECTION,
            None,
        )
    return ok


def main() -> int:
    """Run the demonstration; 0 when every check holds."""
    with tempfile.TemporaryDirectory() as tmp:
        bundle = build_marked_bundle(Path(tmp))
        ok = show_marked(bundle)
        ok &= show_unmarked(bundle)
        ok &= show_type_errors(bundle)
    if not ok:
        print("FAILURE: a marked-bundle or keyword-only check did not hold")
        return 1
    print(
        "SUCCESS: the marked bundle opens with two notices and omits the absent "
        "names; the unmarked copy raises; positional selections and a sinkless "
        "open raise TypeError"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

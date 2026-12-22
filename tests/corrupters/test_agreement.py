"""Manifest / validate agreement invariant -- claim 7 on every case.

For matrices of configs over the bed world, the history-series fixture and the
interval-timelines emit --
including deliberate heals (a later operation un-breaking a check an earlier one
declared) -- validate's whole failing set, structural checks included, is
contained in the manifest's declared codes, and no structural check but C3 and
C12 fails. On every case built without healing the failing set equals the
declared codes; on a heal only containment holds (Decision 6).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from reader._fixtures_build import build_history_series
from recipes._harness import IMPACT_SENTINELS, failing_and_declared
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.config.models import (
    Amount,
    ClusteredTemporal,
    CorruptConfig,
    DangleReference,
    DeleteRows,
    DistortIntervals,
    Distribution,
    DropEvents,
    DuplicateRows,
    FreezeSeries,
    InsertRows,
    MispointReference,
    MutateCells,
    MutationCase,
    MutationOutOfDomain,
    MutationSentinel,
    MutationTypo,
    NullCells,
    SchemaDrift,
    ShiftOffset,
    ShiftSimTime,
    Target,
)
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader.emit import open_emit

from ._claims import corrupt_and_validate
from ._intervals import INTERVAL_TABLE, build_interval_timelines

if TYPE_CHECKING:
    from collections.abc import Callable


def _config_null_status() -> CorruptConfig:
    """null_cells on records__patient.prop__status (history-tracked, VARCHAR)."""
    return CorruptConfig(
        seed=1,
        operations=[
            NullCells(
                kind="null_cells",
                target=Target(table="records__patient", columns=["prop__status"]),
                amount=Amount(rate=1.0),
            )
        ],
    )


def _config_duplicate_pinned() -> CorruptConfig:
    """duplicate_rows of the pinned patient p001's row."""
    return CorruptConfig(
        seed=2,
        operations=[
            DuplicateRows(
                kind="duplicate_rows",
                target=Target(table="records__patient", where={"record_id": "p001"}),
                amount=Amount(count=1),
            )
        ],
    )


def _config_schema_drift_rename() -> CorruptConfig:
    """schema_drift rename of the patient's tracked status column."""
    return CorruptConfig(
        seed=3,
        operations=[
            SchemaDrift(
                kind="schema_drift",
                target=Target(table="records__patient"),
                rename_to={"prop__status": "prop__admission_status"},
            )
        ],
    )


def _config_dangle_membership() -> CorruptConfig:
    """dangle_reference on the bed holders' any-kind member reference."""
    return CorruptConfig(
        seed=4,
        operations=[
            DangleReference(
                kind="dangle_reference",
                target=Target(
                    table="membership__bed__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
            )
        ],
    )


def _config_four_operations() -> CorruptConfig:
    """One of null_cells, duplicate_rows, schema_drift and dangle_reference, over
    the bed world's tables."""
    return CorruptConfig(
        seed=42,
        operations=[
            NullCells(
                kind="null_cells",
                target=Target(table="records__patient", columns=["prop__name"]),
                amount=Amount(rate=1.0),
            ),
            DuplicateRows(
                kind="duplicate_rows",
                target=Target(table="records__doctor"),
                amount=Amount(count=1),
            ),
            SchemaDrift(
                kind="schema_drift",
                target=Target(table="records__patient"),
                rename_to={"prop__status": "prop__admission_status"},
            ),
            DangleReference(
                kind="dangle_reference",
                target=Target(
                    table="membership__bed__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
            ),
        ],
    )


def _config_c7_heal() -> CorruptConfig:
    """Null both halves of the bed holders' member pair, across two operations.

    The first null (member__subject__kind) leaves a half-null pair -- declares
    C7. The second null (member__subject__id) completes an all-NULL pair --
    C7-conformant in the final emit -- and HEALS the first null's C7: validate
    no longer reports C7 failing, yet the manifest still declares it (a sound
    over-approximation). Containment still holds; set equality would not.
    """
    return CorruptConfig(
        seed=5,
        operations=[
            NullCells(
                kind="null_cells",
                name="null_member_kind",
                target=Target(
                    table="membership__bed__capacity__holders",
                    columns=["member__subject__kind"],
                ),
                amount=Amount(rate=1.0),
            ),
            NullCells(
                kind="null_cells",
                name="null_member_id",
                target=Target(
                    table="membership__bed__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
            ),
        ],
    )


def _config_class_targeted_null() -> CorruptConfig:
    """null_cells over `category: records` -- pooled across every records table
    with a prop__name column, one op, one rule, per-table locators."""
    return CorruptConfig(
        seed=6,
        operations=[
            NullCells(
                kind="null_cells",
                target=Target(category="records", columns=["prop__name"]),
                amount=Amount(rate=1.0),
            )
        ],
    )


_CONFIG_FACTORIES: dict[str, "Callable[[], CorruptConfig]"] = {
    "null_only": _config_null_status,
    "duplicate_pinned": _config_duplicate_pinned,
    "schema_drift_rename": _config_schema_drift_rename,
    "dangle_membership": _config_dangle_membership,
    "four_operations": _config_four_operations,
    "c7_heal": _config_c7_heal,
    "class_targeted_null": _config_class_targeted_null,
}
"""The bed-world matrix: its records-kind and membership-pair cases need a pinned,
history-tracked kind and an owner's member pair, which the bed world carries."""


# ---------------------------------------------------------------------------
# Family-C matrix entries -- over the history-series fixture
# ---------------------------------------------------------------------------


def _config_freeze_flips_c6() -> CorruptConfig:
    """freeze_series suppresses the status series' anchor tail -> C6."""
    return CorruptConfig(
        seed=101,
        operations=[
            FreezeSeries(
                kind="freeze_series",
                name="freeze_status_series",
                target=Target(table="history", where={"property": "status"}),
                amount=Amount(rate=1.0),
                cut="after_first",
            )
        ],
    )


def _config_drop_mid_series() -> CorruptConfig:
    """drop_events, clustered_temporal-placed to hit only a non-anchor
    mid-series `name` event -> impact is `none`."""
    return CorruptConfig(
        seed=4,
        operations=[
            DropEvents(
                kind="drop_events",
                name="drop_name_events",
                target=Target(table="history", where={"property": "name"}),
                amount=Amount(count=1),
                placement=ClusteredTemporal(
                    kind="clustered_temporal", column="sim_time", clusters=1, width=1
                ),
            )
        ],
    )


def _config_family_c_heal() -> CorruptConfig:
    """A shift promotes an event to the `name` series' anchor (declares C6);
    a later drop_events removes that very event -- the shift's C6 label
    becomes a sound over-declaration once the promoted event is gone.
    """
    return CorruptConfig(
        seed=8,
        operations=[
            ShiftSimTime(
                kind="shift_sim_time",
                name="promote_v2_to_anchor",
                target=Target(
                    table="history", where={"property": "name", "sim_time": "60"}
                ),
                amount=Amount(count=1),
                shift=ShiftOffset(
                    kind="offset",
                    distribution=Distribution(shape="uniform", low=35, high=35),
                ),
            ),
            DropEvents(
                kind="drop_events",
                name="drop_promoted_event",
                target=Target(
                    table="history", where={"property": "name", "sim_time": "95"}
                ),
                amount=Amount(count=1),
            ),
        ],
    )


def _config_schema_drift_then_freeze() -> CorruptConfig:
    """schema_drift drops records__actor.prop__status; the following
    freeze_series on the status series is then skip-gated (no round-trippable
    prop__ column) and declares no defect.
    """
    return CorruptConfig(
        seed=9,
        operations=[
            SchemaDrift(
                kind="schema_drift",
                name="drop_status_column",
                target=Target(table="records__actor"),
                drop=["prop__status"],
            ),
            FreezeSeries(
                kind="freeze_series",
                name="freeze_status_series_skip_gated",
                target=Target(table="history", where={"property": "status"}),
                amount=Amount(rate=1.0),
                cut="after_first",
            ),
        ],
    )


_FAMILY_C_CONFIG_FACTORIES: dict[str, "Callable[[], CorruptConfig]"] = {
    "freeze_flips_c6": _config_freeze_flips_c6,
    "drop_mid_series": _config_drop_mid_series,
    "family_c_heal": _config_family_c_heal,
    "schema_drift_then_freeze_skip_gated": _config_schema_drift_then_freeze,
}


def _agreement(
    config: CorruptConfig,
    tmp_path: Path,
    build_fixture: "Callable[[Path], None]",
) -> tuple[set[str], set[str]]:
    """Run `config` against a fresh fixture, assert claim 7, and return the sets.

    Claim 7: validate's whole failing set, structural checks included, is
    contained in the manifest's declared codes, and no structural check but C3
    and C12 fails (`failing_and_declared` refuses the latter).

    Args:
        config: The corrupter config to apply.
        tmp_path: A per-test scratch directory.
        build_fixture: The fixture builder the case's tables come from.

    Returns:
        A tuple of (validate's whole failing set on the corrupted emit, the
        manifest's impact union, sentinels included).
    """
    emit_dir = tmp_path / "source"
    emit_dir.mkdir()
    build_fixture(emit_dir)
    out_dir = tmp_path / "out"

    with open_emit(emit_dir) as emit:
        corrupt_emit(emit, config, out_dir)

    failing, declared = failing_and_declared(out_dir)
    assert failing <= declared
    return failing, declared


_HEALS: frozenset[str] = frozenset(
    {
        "c7_heal",
        "family_c_heal",
        "heal_dangle_then_delete_membership",
        "heal_duplicate_then_delete_some_copies",
    }
)
"""The matrix cases a later operation heals: a declared check stops failing, so
only containment holds on them."""


def _assert_equality_unless_healed(
    name: str, failing: set[str], declared: set[str]
) -> None:
    """On a case built without healing, the failing set equals the declared codes.

    Args:
        name: The matrix case's name.
        failing: validate's whole failing set.
        declared: The manifest's impact union, sentinels included.
    """
    if name not in _HEALS:
        assert failing == declared - IMPACT_SENTINELS


@pytest.mark.parametrize("name", sorted(_CONFIG_FACTORIES), ids=lambda n: n)
def test_containment_holds(name: str, tmp_path: Path) -> None:
    """Claim 7 over the bed-world matrix; equality on every case but the heal."""
    config = _CONFIG_FACTORIES[name]()
    failing, declared = _agreement(config, tmp_path, build_recipe_emit)
    _assert_equality_unless_healed(name, failing, declared)


def test_c7_heal_demonstrates_sound_overapproximation(tmp_path: Path) -> None:
    """The C7-heal config: C7 is declared but no longer fails validate.

    A concrete witness that containment (not set equality) is what universally
    holds -- the manifest may over-declare relative to the final emit's
    validate verdict, never under-declare.
    """
    failing, declared = _agreement(_config_c7_heal(), tmp_path, build_recipe_emit)
    assert "C7" in declared
    assert "C7" not in failing


# ---------------------------------------------------------------------------
# Family-C matrix -- over the history-series fixture
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(_FAMILY_C_CONFIG_FACTORIES), ids=lambda n: n)
def test_family_c_containment_holds(name: str, tmp_path: Path) -> None:
    """Claim 7, and equality on every case built without healing, over the family-C
    matrix (history-series fixture)."""
    config = _FAMILY_C_CONFIG_FACTORIES[name]()
    failing, declared = _agreement(config, tmp_path, build_history_series)
    _assert_equality_unless_healed(name, failing, declared)


def test_freeze_flips_c6_exactly(tmp_path: Path) -> None:
    """freeze_series suppresses the status series' anchor tail: the manifest
    declares exactly C6, and validate fails exactly C6."""
    failing, declared = _agreement(
        _config_freeze_flips_c6(), tmp_path, build_history_series
    )
    assert declared == {"C6"}
    assert failing == {"C6"}


def test_drop_mid_series_declares_none_validate_fully_passes(tmp_path: Path) -> None:
    """The mid-series drop: the series' anchor is untouched, so impact is `none`
    and validate reports no failing check at all."""
    failing, declared = _agreement(
        _config_drop_mid_series(), tmp_path, build_history_series
    )
    assert declared == {"none"}
    assert failing == set()


def _config_shift_past_slice_at() -> CorruptConfig:
    """shift_sim_time moves a001's `name` anchor row (sim_time 90) to 110, past
    slice_at=100: the latest pre-slice value is now the 60 row's -> C6."""
    return CorruptConfig(
        seed=10,
        operations=[
            ShiftSimTime(
                kind="shift_sim_time",
                name="shift_anchor_past_slice_at",
                target=Target(
                    table="history", where={"property": "name", "sim_time": "90"}
                ),
                amount=Amount(count=1),
                shift=ShiftOffset(
                    kind="offset",
                    distribution=Distribution(shape="uniform", low=20, high=20),
                ),
            )
        ],
    )


def test_shift_past_slice_at_trips_c6_pre_slice_gate(tmp_path: Path) -> None:
    """A row shifted past slice_at leaves the C6 pre-slice gate: the records cell
    no longer equals its series' latest pre-slice value, validate fails C6, the
    manifest declares it, and failing equals declared (sentinels aside)."""
    failing, declared = _agreement(
        _config_shift_past_slice_at(), tmp_path, build_history_series
    )
    assert "C6" in failing
    assert failing == declared - IMPACT_SENTINELS


def test_family_c_heal_demonstrates_sound_overapproximation(tmp_path: Path) -> None:
    """A shift promotes an event to anchor (declares C6); a later drop_events
    removes that very event, healing the round-trip -- C6 no longer fails
    validate, yet the manifest still declares it.
    """
    failing, declared = _agreement(
        _config_family_c_heal(), tmp_path, build_history_series
    )
    assert "C6" in declared
    assert "C6" not in failing


def test_schema_drift_then_freeze_skip_gates_freeze_defects(tmp_path: Path) -> None:
    """schema_drift drops the tracked prop__ column before freeze_series runs:
    the freeze is skip-gated and declares no defect; only the drop's own C11
    declaration appears."""
    failing, declared = _agreement(
        _config_schema_drift_then_freeze(),
        tmp_path,
        build_history_series,
    )
    assert declared == {"C11"}
    assert failing == {"C11"}


# ---------------------------------------------------------------------------
# mutate_cells matrix -- over the history-series fixture
# ---------------------------------------------------------------------------


def _config_mutate_records_c6() -> CorruptConfig:
    """mutate_cells case-drift on a tracked records prop__ cell -- the
    records surface of C6 (the cell itself now disagrees with its series'
    anchor)."""
    return CorruptConfig(
        seed=201,
        operations=[
            MutateCells(
                kind="mutate_cells",
                name="drift_status_cell",
                target=Target(table="records__actor", columns=["prop__status"]),
                amount=Amount(rate=1.0),
                mutation=MutationCase(kind="case", form="upper"),
            )
        ],
    )


def _config_mutate_history_c6() -> CorruptConfig:
    """mutate_cells case-drift on the `name` series' anchor row in
    `history.value` -- the changelog surface of C6."""
    return CorruptConfig(
        seed=202,
        operations=[
            MutateCells(
                kind="mutate_cells",
                name="drift_name_anchor",
                target=Target(
                    table="history",
                    where={"property": "name", "sim_time": "90"},
                    columns=["value"],
                ),
                amount=Amount(rate=1.0),
                mutation=MutationCase(kind="case", form="upper"),
            )
        ],
    )


def _config_mutate_declares_none() -> CorruptConfig:
    """mutate_cells sentinel on an untracked records prop__ column -- impact
    `none`, no C6 or C16 anywhere."""
    return CorruptConfig(
        seed=204,
        operations=[
            MutateCells(
                kind="mutate_cells",
                name="sentinel_doctor_name",
                target=Target(table="records__doctor", columns=["prop__name"]),
                amount=Amount(rate=1.0),
                mutation=MutationSentinel(kind="sentinel", value="N/A"),
            )
        ],
    )


def _config_mutate_cells_with_every_family() -> CorruptConfig:
    """mutate_cells (records C6, history C6, and out-of-domain C16) mixed with one
    operation from every other shipped family: null_cells (family A's other
    member), duplicate_rows, schema_drift, dangle_reference, and
    drop_events (family C)."""
    return CorruptConfig(
        seed=205,
        operations=[
            MutateCells(
                kind="mutate_cells",
                name="drift_status_cell",
                target=Target(table="records__actor", columns=["prop__status"]),
                amount=Amount(rate=1.0),
                mutation=MutationCase(kind="case", form="upper"),
            ),
            MutateCells(
                kind="mutate_cells",
                name="drift_wait_minutes_anchor",
                target=Target(
                    table="history",
                    where={"property": "wait_minutes", "sim_time": "50"},
                    columns=["value"],
                ),
                amount=Amount(rate=1.0),
                mutation=MutationCase(kind="case", form="upper"),
            ),
            MutateCells(
                kind="mutate_cells",
                name="drift_actor_type",
                target=Target(table="records__actor", columns=["prop__actor_type"]),
                amount=Amount(rate=1.0),
                mutation=MutationOutOfDomain(kind="out_of_domain"),
            ),
            NullCells(
                kind="null_cells",
                name="null_slot",
                target=Target(
                    table="membership__actor__capacity__holders", columns=["elem__slot"]
                ),
                amount=Amount(rate=1.0),
            ),
            DuplicateRows(
                kind="duplicate_rows",
                target=Target(table="records__doctor"),
                amount=Amount(count=1),
            ),
            SchemaDrift(
                kind="schema_drift",
                name="rename_doctor_name",
                target=Target(table="records__doctor"),
                rename_to={"prop__name": "prop__full_name"},
            ),
            DangleReference(
                kind="dangle_reference",
                target=Target(
                    table="membership__actor__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
            ),
            DropEvents(
                kind="drop_events",
                name="drop_name_v0",
                target=Target(
                    table="history", where={"property": "name", "sim_time": "10"}
                ),
                amount=Amount(count=1),
            ),
        ],
    )


_MUTATE_CONFIG_FACTORIES: dict[str, "Callable[[], CorruptConfig]"] = {
    "mutate_records_c6": _config_mutate_records_c6,
    "mutate_history_c6": _config_mutate_history_c6,
    "mutate_declares_none": _config_mutate_declares_none,
    "mutate_cells_with_every_family": _config_mutate_cells_with_every_family,
}


@pytest.mark.parametrize("name", sorted(_MUTATE_CONFIG_FACTORIES), ids=lambda n: n)
def test_mutate_cells_containment_holds(name: str, tmp_path: Path) -> None:
    """Claim 7, and equality on every case built without healing, over the
    mutate_cells matrix (history-series fixture)."""
    config = _MUTATE_CONFIG_FACTORIES[name]()
    failing, declared = _agreement(config, tmp_path, build_history_series)
    _assert_equality_unless_healed(name, failing, declared)


def test_mutate_records_c6_c16_exactly(tmp_path: Path) -> None:
    """A records-surface mutate_cells C6 declaration (its upper-cased status
    value also leaves the status domain): the manifest declares exactly
    C6 and C16, and validate fails exactly C6 and C16."""
    failing, declared = _agreement(
        _config_mutate_records_c6(), tmp_path, build_history_series
    )
    assert declared == {"C6", "C16"}
    assert failing == {"C6", "C16"}


def test_mutate_history_c6_exactly(tmp_path: Path) -> None:
    """A history-surface mutate_cells C6 declaration: the manifest declares
    exactly C6, and validate fails exactly C6."""
    failing, declared = _agreement(
        _config_mutate_history_c6(), tmp_path, build_history_series
    )
    assert declared == {"C6"}
    assert failing == {"C6"}


def test_mutate_declares_none_validate_fully_passes(tmp_path: Path) -> None:
    """The mutate_cells case that breaks no rule: impact is `none` and validate
    reports no failing check at all."""
    failing, declared = _agreement(
        _config_mutate_declares_none(),
        tmp_path,
        build_history_series,
    )
    assert declared == {"none"}
    assert failing == set()


# ---------------------------------------------------------------------------
# mispoint_reference matrix -- over the history-series fixture
# ---------------------------------------------------------------------------


def _config_mispoint_unconstrained() -> CorruptConfig:
    """Unconstrained mispoint_reference on the capacity holder's member id --
    the donor resolves by construction, so impact is `none`."""
    return CorruptConfig(
        seed=301,
        operations=[
            MispointReference(
                kind="mispoint_reference",
                name="mispoint_holder_doctor",
                target=Target(
                    table="membership__actor__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
            )
        ],
    )


def _config_mispoint_constrained() -> CorruptConfig:
    """`constraint: created_after_reference` mispoint_reference on the same
    cell -- still a valid FK (impact `none`), but the point-in-time class it
    declares is recoverable only via the manifest."""
    return CorruptConfig(
        seed=302,
        operations=[
            MispointReference(
                kind="mispoint_reference",
                name="late_doctor_on_holder",
                target=Target(
                    table="membership__actor__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
                constraint="created_after_reference",
            )
        ],
    )


def _config_mispoint_mixed_with_every_family() -> CorruptConfig:
    """Both mispoint_reference variants (unconstrained on a records prop__
    reference, constrained on the capacity holder's member reference) mixed with one
    operation from every other shipped family: null_cells, duplicate_rows,
    schema_drift, dangle_reference, and drop_events."""
    return CorruptConfig(
        seed=303,
        operations=[
            MispointReference(
                kind="mispoint_reference",
                name="mispoint_prop_doctor_id",
                target=Target(table="records__actor", columns=["prop__doctor_id"]),
                amount=Amount(rate=1.0),
            ),
            MispointReference(
                kind="mispoint_reference",
                name="late_doctor_on_holder",
                target=Target(
                    table="membership__actor__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
                constraint="created_after_reference",
            ),
            NullCells(
                kind="null_cells",
                name="null_actor_name",
                target=Target(table="records__actor", columns=["prop__name"]),
                amount=Amount(rate=1.0),
            ),
            DuplicateRows(
                kind="duplicate_rows",
                target=Target(table="records__doctor"),
                amount=Amount(count=1),
            ),
            SchemaDrift(
                kind="schema_drift",
                name="rename_doctor_name",
                target=Target(table="records__doctor"),
                rename_to={"prop__name": "prop__full_name"},
            ),
            DropEvents(
                kind="drop_events",
                name="drop_name_v0",
                target=Target(
                    table="history", where={"property": "name", "sim_time": "10"}
                ),
                amount=Amount(count=1),
            ),
        ],
    )


_MISPOINT_CONFIG_FACTORIES: dict[str, "Callable[[], CorruptConfig]"] = {
    "mispoint_unconstrained": _config_mispoint_unconstrained,
    "mispoint_constrained": _config_mispoint_constrained,
    "mispoint_mixed_with_every_family": _config_mispoint_mixed_with_every_family,
}


@pytest.mark.parametrize("name", sorted(_MISPOINT_CONFIG_FACTORIES), ids=lambda n: n)
def test_mispoint_reference_containment_holds(name: str, tmp_path: Path) -> None:
    """Claim 7, and equality on every case built without healing, over the
    mispoint_reference matrix (history-series fixture) -- including constrained and
    unconstrained mispoint_reference alongside every other shipped family."""
    config = _MISPOINT_CONFIG_FACTORIES[name]()
    failing, declared = _agreement(config, tmp_path, build_history_series)
    _assert_equality_unless_healed(name, failing, declared)


def test_mispoint_unconstrained_validate_fully_passes(tmp_path: Path) -> None:
    """The unconstrained mis-point: impact is `none` and validate reports no
    failing check at all -- green RI over a wrong-but-real donor."""
    failing, declared = _agreement(
        _config_mispoint_unconstrained(), tmp_path, build_history_series
    )
    assert declared == {"none"}
    assert failing == set()


def test_mispoint_constrained_validate_fully_passes(tmp_path: Path) -> None:
    """The constrained mis-point (point-in-time dangle): impact is `none` and
    validate reports no failing check at all -- the late-arriving-dimension
    defect is invisible to validate by construction."""
    failing, declared = _agreement(
        _config_mispoint_constrained(), tmp_path, build_history_series
    )
    assert declared == {"none"}
    assert failing == set()


# ---------------------------------------------------------------------------
# Row-set operations matrix -- over the history-series fixture
# ---------------------------------------------------------------------------


def _config_delete_referenced_doctor_c10() -> CorruptConfig:
    """delete_rows on the referenced doctor -- the capacity-holder row and the
    actor's prop__doctor_id survive, now resolving to a dangling id -- C10 and
    C17, with C6 for the doctor's orphaned series."""
    return CorruptConfig(
        seed=401,
        operations=[
            DeleteRows(
                kind="delete_rows",
                name="delete_referenced_doctor",
                target=Target(table="records__doctor", where={"record_id": "d001"}),
                amount=Amount(count=1),
            )
        ],
    )


def _config_delete_pinned_actor_c6_c13() -> CorruptConfig:
    """delete_rows on the pinned actor, with a bystander phantom keeping the
    table non-empty -- C6 (orphaned series) + C13 (the phantom's missing
    genesis rows)."""
    return CorruptConfig(
        seed=402,
        operations=[
            InsertRows(
                kind="insert_rows",
                name="bystander_actor",
                target=Target(table="records__actor"),
                amount=Amount(count=1),
            ),
            DeleteRows(
                kind="delete_rows",
                name="delete_pinned_actor",
                target=Target(table="records__actor", where={"record_id": "a001"}),
                amount=Amount(count=1),
            ),
        ],
    )


def _config_delete_membership_declares_none() -> CorruptConfig:
    """delete_rows on the owner's only membership row (join_index 0 with no
    later join) -- impact `none`."""
    return CorruptConfig(
        seed=403,
        operations=[
            DeleteRows(
                kind="delete_rows",
                name="delete_membership_row",
                target=Target(table="membership__actor__capacity__holders"),
                amount=Amount(rate=1.0),
            )
        ],
    )


def _config_insert_rows_c13() -> CorruptConfig:
    """insert_rows into a kind with a tracked property -- the phantom carries no
    history, so it lacks its genesis row for `prop__specialty` (C13)."""
    return CorruptConfig(
        seed=404,
        operations=[
            InsertRows(
                kind="insert_rows",
                name="ghost_doctors",
                target=Target(table="records__doctor", columns=["prop__name"]),
                amount=Amount(count=2),
            )
        ],
    )


def _config_duplicate_mutation_c6_c9() -> CorruptConfig:
    """duplicate_rows `mutation: typo` on the pinned actor's tracked name --
    C6 (round-trip failure) + C9 (pinned id), a duplicate_rows mutation arm."""
    return CorruptConfig(
        seed=405,
        operations=[
            DuplicateRows(
                kind="duplicate_rows",
                name="split_brain_actor_name",
                target=Target(table="records__actor", columns=["prop__name"]),
                amount=Amount(count=1),
                mutation=MutationTypo(kind="typo"),
            )
        ],
    )


def _config_heal_dangle_then_delete_membership() -> CorruptConfig:
    """A dangle_reference declares C10 on a capacity holder's member reference;
    a later delete_rows removes that very membership row -- the row itself is gone,
    healing C10 in the final emit while the manifest still declares it (a
    sound over-approximation)."""
    return CorruptConfig(
        seed=407,
        operations=[
            DangleReference(
                kind="dangle_reference",
                name="dangle_membership",
                target=Target(
                    table="membership__actor__capacity__holders",
                    columns=["member__subject__id"],
                ),
                amount=Amount(rate=1.0),
            ),
            DeleteRows(
                kind="delete_rows",
                name="delete_membership_row",
                target=Target(table="membership__actor__capacity__holders"),
                amount=Amount(rate=1.0),
            ),
        ],
    )


def _config_heal_duplicate_then_delete_some_copies() -> CorruptConfig:
    """duplicate_rows raises the pinned actor's row count to two; deleting
    only one copy restores single-copy survival, healing the duplicate's own
    C9 in the final emit while the manifest still declares it."""
    return CorruptConfig(
        seed=408,
        operations=[
            DuplicateRows(
                kind="duplicate_rows",
                name="duplicate_pinned_actor",
                target=Target(table="records__actor"),
                amount=Amount(count=1),
            ),
            DeleteRows(
                kind="delete_rows",
                name="delete_one_of_two_copies",
                target=Target(table="records__actor", where={"record_id": "a001"}),
                amount=Amount(count=1),
            ),
        ],
    )


_ROWSET_CONFIG_FACTORIES: dict[str, "Callable[[], CorruptConfig]"] = {
    "delete_referenced_doctor_c10": _config_delete_referenced_doctor_c10,
    "delete_pinned_actor_c6_c13": _config_delete_pinned_actor_c6_c13,
    "delete_membership_declares_none": _config_delete_membership_declares_none,
    "insert_rows_c13": _config_insert_rows_c13,
    "duplicate_mutation_c6_c9": _config_duplicate_mutation_c6_c9,
    "heal_dangle_then_delete_membership": _config_heal_dangle_then_delete_membership,
    "heal_duplicate_then_delete_some_copies": (
        _config_heal_duplicate_then_delete_some_copies
    ),
}


@pytest.mark.parametrize("name", sorted(_ROWSET_CONFIG_FACTORIES), ids=lambda n: n)
def test_rowset_containment_holds(name: str, tmp_path: Path) -> None:
    """Claim 7, and equality on every case built without healing, over the row-set
    operations matrix (history-series fixture) -- delete_rows wake arms, the
    insert_rows C13 genesis gap, duplicate_rows mutation arms, and the healing
    compositions those operations introduce."""
    config = _ROWSET_CONFIG_FACTORIES[name]()
    failing, declared = _agreement(config, tmp_path, build_history_series)
    _assert_equality_unless_healed(name, failing, declared)


def test_insert_rows_declares_c13_genesis_gap(tmp_path: Path) -> None:
    """insert_rows into a tracked kind: the phantom has no genesis history row,
    and its created_sim_time is its donor's, before the last row's: the manifest
    declares C13 and C23 and validate agrees (the only breaks -- the phantom is
    otherwise isolated by construction)."""
    failing, declared = _agreement(
        _config_insert_rows_c13(), tmp_path, build_history_series
    )
    assert declared == {"C13", "C23"}
    assert failing == {"C13", "C23"}


def test_heal_dangle_then_delete_membership_demonstrates_sound_overapproximation(
    tmp_path: Path,
) -> None:
    """The dangle_reference-then-delete_rows heal: C10 is declared but no
    longer fails validate once the dangled row itself is gone."""
    failing, declared = _agreement(
        _config_heal_dangle_then_delete_membership(),
        tmp_path,
        build_history_series,
    )
    assert "C10" in declared
    assert "C10" not in failing


def test_heal_duplicate_then_delete_some_copies_demonstrates_sound_overapproximation(
    tmp_path: Path,
) -> None:
    """The duplicate_rows-then-delete_rows heal: C9 is declared by the
    duplicate but no longer fails validate once single-copy survival is
    restored."""
    failing, declared = _agreement(
        _config_heal_duplicate_then_delete_some_copies(),
        tmp_path,
        build_history_series,
    )
    assert "C9" in declared
    assert "C9" not in failing


# ---------------------------------------------------------------------------
# Family-E matrix -- over the interval-timelines emit
# ---------------------------------------------------------------------------


def _distort(
    name: str, mode: str, where: dict[str, str] | None = None
) -> DistortIntervals:
    """`distort_intervals` in `mode` over every unit of the interval emit's holder
    table, narrowed by `where` when given."""
    return DistortIntervals(
        kind="distort_intervals",
        name=name,
        mode=mode,
        target=Target(table=INTERVAL_TABLE, where=where),
        amount=Amount(rate=1.0),
    )


def _config_distort_overlap_and_gap() -> CorruptConfig:
    """overlap + gap over the crew holders -- impact `none`: over-allocation and
    a shortened interval break no rule."""
    return CorruptConfig(
        seed=601,
        operations=[
            _distort("holders_overlap", "overlap"),
            _distort("holders_gap", "gap"),
        ],
    )


def _config_distort_left_before_join() -> CorruptConfig:
    """left_before_join over the crew holders -- declares C10, and validate
    fails it."""
    return CorruptConfig(
        seed=602,
        operations=[_distort("holders_invert", "left_before_join")],
    )


def _config_distort_mixed_three_modes() -> CorruptConfig:
    """One of each distort_intervals mode, where-scoped to distinct owners (c001's
    held-twice pair, c003's lone closed interval, c007's split pair) so the three
    rewrites never touch the same physical row."""
    return CorruptConfig(
        seed=603,
        operations=[
            _distort("holders_overlap", "overlap", {"record_id": "c001"}),
            _distort("holders_gap", "gap", {"record_id": "c003"}),
            _distort("holders_invert", "left_before_join", {"record_id": "c007"}),
        ],
    )


_FAMILY_E_CONFIG_FACTORIES: dict[str, "Callable[[], CorruptConfig]"] = {
    "distort_overlap_and_gap": _config_distort_overlap_and_gap,
    "distort_left_before_join": _config_distort_left_before_join,
    "distort_mixed_three_modes": _config_distort_mixed_three_modes,
}


@pytest.mark.parametrize("name", sorted(_FAMILY_E_CONFIG_FACTORIES), ids=lambda n: n)
def test_family_e_containment_holds(name: str, tmp_path: Path) -> None:
    """Claim 7, and equality on every case built without healing, over the family-E
    matrix (interval-timelines emit)."""
    config = _FAMILY_E_CONFIG_FACTORIES[name]()
    failing, declared = _agreement(config, tmp_path, build_interval_timelines)
    _assert_equality_unless_healed(name, failing, declared)


def test_distort_overlap_and_gap_validate_fully_passes(tmp_path: Path) -> None:
    """overlap + gap: impact is `none` and validate reports no failing check
    at all."""
    failing, declared = _agreement(
        _config_distort_overlap_and_gap(), tmp_path, build_interval_timelines
    )
    assert declared == {"none"}
    assert failing == set()


def test_distort_left_before_join_fails_c10(tmp_path: Path) -> None:
    """left_before_join: C10 is in the manifest impact union and in
    validate's failing set."""
    failing, declared = _agreement(
        _config_distort_left_before_join(), tmp_path, build_interval_timelines
    )
    assert "C10" in declared
    assert "C10" in failing


@pytest.mark.parametrize(
    ("build", "mode", "rewrites"),
    [
        (build_interval_timelines, "overlap", True),
        (build_interval_timelines, "gap", True),
        # The bed world's one pair: t002 holds s001 twice (the team holders).
        (build_recipe_emit, "overlap", True),
        (build_recipe_emit, "gap", True),
    ],
    ids=lambda value: getattr(value, "__name__", None),
)
def test_claim_56_overlap_and_gap_never_fail_c10_or_c20(
    tmp_path: Path,
    build: "Callable[[Path], None]",
    mode: str,
    rewrites: bool,
) -> None:
    """Claim 56: `overlap` and `gap` at `rate: 1.0` over every membership table of a
    conformant source -- the interval emit and the bed world -- never make C10 or
    C20 fail, and validate's failing set stays within the declared impacts."""
    corrupted = corrupt_and_validate(
        tmp_path,
        build,
        DistortIntervals(
            kind="distort_intervals",
            mode=mode,
            target=Target(category="membership"),
            amount=Amount(rate=1.0),
        ),
    )
    assert bool(corrupted.defects) == rewrites
    assert not corrupted.failing & {"C10", "C20"}
    assert corrupted.failing <= set().union(*corrupted.impacts)

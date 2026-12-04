"""Tests for `where` plan-time resolution on every source unit: the
constant-column gate over source column names (`_resolve_where_selection`),
castability (`SourceWhereValueUncastable`), events-source disjointness, and
the declared-domain notice (`check_where_values_declared`) —
`exporters/source/plan.py`, doc § Source: row selection (claims 24-31).

Every fixture is a declared-type emit written through `write_emit`: the
gate-matrix and domain-notice cases reuse `_source_emits.py`'s builders and
the spanning fixture (`_support/spanning.py`: origins, an engine kind's
constant and tracked any-kind references, a constant enum property); the
castability cases need a `constant`-class BIGINT payload property no shared
builder declares, so they use a small bespoke emit (0 rows — no gate here
consults row data). The owner cases (`where` through a membership unit) need
an owner with both a tracked and a constant payload property and a
collection (`MEMBERS_PROPERTY`) carrying a same-named element field, so they
use their own bespoke emit for the same reason.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import enum_options, write_emit
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.errors import (
    SourceEventSourceOverlap,
    SourceWhereColumnUnresolved,
    SourceWhereNotConstant,
    SourceWhereValueUncastable,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.selection_spine import PREDICATE_VALUE_OUTSIDE_DOMAIN
from fabulexa_forge.exporters.source.engine import build_source_query_specs
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    SourceStateTablePlan,
    build_source_plan,
)
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import (
    LINK_KIND,
    MEMBERS_PROPERTY,
    build_declared_targets_emit,
    build_slice_only_source_emit,
    build_source_test_emit,
    listed_type,
    prop,
)

if TYPE_CHECKING:
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.exporters.source.plan import SourcePlan
    from fabulexa_forge.reader.emit import Emit

# ---------------------------------------------------------------------------
# Config + plan-build helpers
# ---------------------------------------------------------------------------

_RUNTIME: dict[str, object] = {
    "timezone": "UTC",
    "start_datetime": "2024-01-01T00:00:00+00:00",
}


def _config(
    tables: "tuple[SourceTableDecl, ...]" = (),
    events: "SourceEventsDecl | None" = None,
) -> ExportConfig:
    """Build a `mode: source` ExportConfig from a declared table/events set."""
    return ExportConfig(
        mode="source", source=SourceConfig(tables=tables, events=events)
    )


def _open_plan(
    emit_dir: Path,
    config: ExportConfig,
    *,
    notice_sink: "NoticeSink" = discard_notice_sink,
) -> "SourcePlan":
    """Open `emit_dir` and build a SourcePlan against it."""
    with open_emit(emit_dir) as emit:
        return _plan(emit, config, notice_sink)


def _plan(
    emit: "Emit", config: ExportConfig, notice_sink: "NoticeSink"
) -> "SourcePlan":
    """Build a SourcePlan against the open emit, resolving the anchor and
    election the way the engine does."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "every fixture here declares a runtime block"
    election = resolve_election(emit.sidecar, None)
    return build_source_plan(emit, config, anchor, election, notice_sink)


def _export_rows(
    emit_dir: Path, config: ExportConfig, notice_sink: "NoticeSink"
) -> dict[str, list[tuple[object, ...]]]:
    """Every output table of the full export of `config`, by name: its rows
    in the render's order."""
    with open_emit(emit_dir) as emit:
        specs = build_source_query_specs(_plan(emit, config, notice_sink))
        return {spec.table_name: list(emit.query(spec.sql, ())) for spec in specs}


def _spanning_emit(tmp_path: Path) -> Path:
    """The positive spanning fixture's emit directory."""
    write_spanning(tmp_path, None)
    return tmp_path


def _state(plan: "SourcePlan", name: str) -> SourceStateTablePlan:
    """The sole `state` unit named `name`."""
    table = next(t for t in plan.tables if t.name == name)
    assert isinstance(table, SourceStateTablePlan)
    return table


def _junction(plan: "SourcePlan", name: str) -> SourceJunctionTablePlan:
    """The sole `junction` unit named `name`."""
    table = next(t for t in plan.tables if t.name == name)
    assert isinstance(table, SourceJunctionTablePlan)
    return table


# ---------------------------------------------------------------------------
# Gate matrix (doc § The constant-column gate, all seven rows)
# ---------------------------------------------------------------------------


def test_where_constant_property_accepted(tmp_path: Path) -> None:
    """A `constant`-class payload property resolves: one
    `SourceWhereEntry` carrying the source column, sidecar type, verbatim
    value, and its typed cast."""
    tables = (
        SourceTableDecl(name="loc", kind="location", where={"prop__name": "Ward A"}),
    )
    plan = _open_plan(build_source_test_emit(tmp_path), _config(tables))
    table = _state(plan, "loc")
    assert len(table.where) == 1
    entry = table.where[0]
    assert entry.key == "prop__name"
    assert entry.source_column == "prop__name"
    assert entry.sql_type == "VARCHAR"
    assert entry.value == "Ward A"
    assert entry.typed_values == ("Ward A",)


def test_where_tracked_column_refused(tmp_path: Path) -> None:
    """A `tracked`-class column is refused with the tracked message variant."""
    tables = (SourceTableDecl(name="v", kind="visit", where={"prop__status": "open"}),)
    with pytest.raises(SourceWhereNotConstant, match="temporal_class: tracked"):
        _open_plan(build_source_test_emit(tmp_path), _config(tables))


def test_where_slice_only_column_refused(tmp_path: Path) -> None:
    """A `slice_only`-class column is refused with the slice_only message
    variant — `SourceSliceOnlyRead`'s population never extends to `where`."""
    tables = (
        SourceTableDecl(name="p", kind="patient", where={"prop__loyalty_tier": "gold"}),
    )
    with pytest.raises(SourceWhereNotConstant, match="temporal_class: slice_only"):
        _open_plan(build_slice_only_source_emit(tmp_path), _config(tables))


def test_where_structural_column_unresolved(tmp_path: Path) -> None:
    """A structural column (`record_id`) is not a row-selection key and is
    refused — `SourceWhereColumnUnresolved`, not any other class."""
    tables = (SourceTableDecl(name="v", kind="visit", where={"record_id": "v001"}),)
    with pytest.raises(
        SourceWhereColumnUnresolved, match="that row selection can read"
    ):
        _open_plan(build_source_test_emit(tmp_path), _config(tables))


def test_where_unknown_column_unresolved(tmp_path: Path) -> None:
    """A key naming no column of the subject kind is refused."""
    tables = (
        SourceTableDecl(name="loc", kind="location", where={"prop__nonexistent": "x"}),
    )
    with pytest.raises(
        SourceWhereColumnUnresolved, match="that row selection can read"
    ):
        _open_plan(build_source_test_emit(tmp_path), _config(tables))


def test_where_bare_name_missing_prefix_unresolved(tmp_path: Path) -> None:
    """A `kind:` table's `where` key must carry the `prop__` prefix; a bare
    name is refused as unresolved, never silently prefixed."""
    tables = (SourceTableDecl(name="loc", kind="location", where={"name": "Ward A"}),)
    with pytest.raises(
        SourceWhereColumnUnresolved, match="that row selection can read"
    ):
        _open_plan(build_source_test_emit(tmp_path), _config(tables))


# ---------------------------------------------------------------------------
# Bespoke emit: an owner ('clinician') with a tracked and a constant payload
# property, owning its `MEMBERS_PROPERTY` collection with one element field —
# the owner `where` gate matrix (doc § Source: row selection).
# ---------------------------------------------------------------------------


def _write_clinician_emit(tmp_path: Path) -> Path:
    """A `clinician` type (0 rows) owning `MEMBERS_PROPERTY`: `prop__region`
    (constant, declared `enum_domains` for the out-of-domain notice),
    `prop__status` (tracked), and an element field (`elem__shift_note`) no
    owner column carries."""
    clinician = listed_type(
        "clinician",
        (prop("region", "VARCHAR", "constant"), prop("status", "VARCHAR", "tracked")),
        members=({"name": "elem__shift_note", "type": "VARCHAR"},),
    )
    write_emit(
        tmp_path,
        types=(clinician,),
        rows={},
        extra={
            "runtime": _RUNTIME,
            "enum_domains": {"clinician": {"region": enum_options("east", "west")}},
        },
    )
    return tmp_path


def _clinician_junction(
    where: "dict[str, str | list[str]]",
) -> tuple[SourceTableDecl, ...]:
    """A `watchers` junction over the clinician's `MEMBERS_PROPERTY`."""
    return (
        SourceTableDecl(
            name="watchers",
            membership=MembershipRef(kind="clinician", property=MEMBERS_PROPERTY),
            where=where,
        ),
    )


# ---------------------------------------------------------------------------
# Owner `where` gate matrix (junction tables)
# ---------------------------------------------------------------------------


def test_junction_where_element_only_field_unresolved(tmp_path: Path) -> None:
    """An `elem__` key naming only an element field (no owner column) is
    refused — owner selection never falls through to the membership
    table's own columns."""
    tables = _clinician_junction(where={"elem__shift_note": "urgent"})
    with pytest.raises(
        SourceWhereColumnUnresolved, match="that row selection can read"
    ):
        _open_plan(_write_clinician_emit(tmp_path), _config(tables))


def test_junction_where_owner_tracked_property_refused(tmp_path: Path) -> None:
    """An owner `tracked` property is refused, as for a records-backed table."""
    tables = _clinician_junction(where={"prop__status": "on_duty"})
    with pytest.raises(SourceWhereNotConstant, match="temporal_class: tracked"):
        _open_plan(_write_clinician_emit(tmp_path), _config(tables))


def test_junction_where_domain_notice_reused(tmp_path: Path) -> None:
    """An out-of-domain owner `where` value draws the same
    `predicate-value-outside-domain` notice a state table's does — never an
    error."""
    tables = _clinician_junction(where={"prop__region": "south"})
    sink = RecordingNoticeSink()
    emit_dir = _write_clinician_emit(tmp_path)
    plan = _open_plan(emit_dir, _config(tables), notice_sink=sink)
    assert _junction(plan, "watchers").where  # the gate passed
    assert len(sink.notices) == 1
    assert sink.notices[0].code == PREDICATE_VALUE_OUTSIDE_DOMAIN


# ---------------------------------------------------------------------------
# Bespoke emit: a `constant`-class BIGINT property no spanning builder
# declares (castability), plus an enum_domains entry no spanning builder
# declares (the out-of-domain notice).
# ---------------------------------------------------------------------------


def _write_sensor_emit(tmp_path: Path) -> Path:
    """A flat `sensor` type (0 rows): `prop__reading` (BIGINT, constant) for
    castability, `prop__category` (VARCHAR, constant) with a declared
    enum_domains entry for the out-of-domain notice."""
    sensor = listed_type(
        "sensor",
        (
            prop("reading", "BIGINT", "constant"),
            prop("category", "VARCHAR", "constant"),
        ),
    )
    write_emit(
        tmp_path,
        types=(sensor,),
        rows={},
        extra={
            "runtime": _RUNTIME,
            "enum_domains": {"sensor": {"category": enum_options("indoor", "outdoor")}},
        },
    )
    return tmp_path


# ---------------------------------------------------------------------------
# Castability
# ---------------------------------------------------------------------------


def test_where_uncastable_element_refused(tmp_path: Path) -> None:
    """A non-numeric element on a BIGINT column is refused, naming the
    element — before any write."""
    tables = (SourceTableDecl(name="s", kind="sensor", where={"prop__reading": "abc"}),)
    with pytest.raises(
        SourceWhereValueUncastable, match="'abc'.*does not cast to BIGINT"
    ):
        _open_plan(_write_sensor_emit(tmp_path), _config(tables))


def test_where_castable_element_resolves_typed_value(tmp_path: Path) -> None:
    """A castable BIGINT element resolves to its typed (int) value."""
    tables = (SourceTableDecl(name="s", kind="sensor", where={"prop__reading": "42"}),)
    plan = _open_plan(_write_sensor_emit(tmp_path), _config(tables))
    table = _state(plan, "s")
    assert table.where[0].typed_values == (42,)


# ---------------------------------------------------------------------------
# Domain notice (predicate-value-outside-domain, never an error)
# ---------------------------------------------------------------------------


def test_where_scalar_observed_emits_no_notice(tmp_path: Path) -> None:
    """A scalar value inside the declared enum_domains entry emits nothing."""
    tables = (
        SourceTableDecl(name="s", kind="sensor", where={"prop__category": "indoor"}),
    )
    sink = RecordingNoticeSink()
    _open_plan(_write_sensor_emit(tmp_path), _config(tables), notice_sink=sink)
    assert sink.notices == []


def test_where_scalar_unobserved_emits_one_notice_no_rows(tmp_path: Path) -> None:
    """A scalar value outside the domain emits one notice stating the unit
    renders no rows — never an error."""
    tables = (
        SourceTableDecl(
            name="s", kind="sensor", where={"prop__category": "underground"}
        ),
    )
    sink = RecordingNoticeSink()
    plan = _open_plan(_write_sensor_emit(tmp_path), _config(tables), notice_sink=sink)
    assert _state(plan, "s").where  # the gate passed; only the value notices
    assert len(sink.notices) == 1
    assert sink.notices[0].code == PREDICATE_VALUE_OUTSIDE_DOMAIN
    assert sink.notices[0].message == (
        "table 's': where value 'underground' for 'prop__category' is outside"
        " the declared domain; the unit renders no rows"
    )


def test_where_list_wholly_unobserved_emits_one_notice_per_element(
    tmp_path: Path,
) -> None:
    """A list with no element observed emits one notice per element, config
    element order, each keeping the "renders no rows" wording."""
    tables = (
        SourceTableDecl(
            name="s",
            kind="sensor",
            where={"prop__category": ["underground", "space"]},
        ),
    )
    sink = RecordingNoticeSink()
    _open_plan(_write_sensor_emit(tmp_path), _config(tables), notice_sink=sink)
    assert [n.code for n in sink.notices] == [PREDICATE_VALUE_OUTSIDE_DOMAIN] * 2
    assert "underground" in sink.notices[0].message
    assert "renders no rows" in sink.notices[0].message
    assert "space" in sink.notices[1].message
    assert "renders no rows" in sink.notices[1].message


def test_where_list_partially_observed_emits_only_unobserved_elements(
    tmp_path: Path,
) -> None:
    """A list with some elements observed emits one notice per unobserved
    element only, config order, with the weaker "contributes no rows"
    wording — the unit is not, in fact, empty."""
    tables = (
        SourceTableDecl(
            name="s",
            kind="sensor",
            where={"prop__category": ["indoor", "underground", "outdoor", "space"]},
        ),
    )
    sink = RecordingNoticeSink()
    _open_plan(_write_sensor_emit(tmp_path), _config(tables), notice_sink=sink)
    assert len(sink.notices) == 2
    assert "underground" in sink.notices[0].message
    assert "contributes no rows" in sink.notices[0].message
    assert "space" in sink.notices[1].message
    assert "contributes no rows" in sink.notices[1].message


def test_where_column_absent_from_registry_emits_no_notice(tmp_path: Path) -> None:
    """A `where` column with no `enum_domains` entry is unchecked, whatever
    value it carries."""
    tables = (SourceTableDecl(name="s", kind="sensor", where={"prop__reading": "5"}),)
    sink = RecordingNoticeSink()
    _open_plan(_write_sensor_emit(tmp_path), _config(tables), notice_sink=sink)
    assert sink.notices == []


# ---------------------------------------------------------------------------
# Events sources: `where` gate matrix (source column names, `events source
# #<n>` labels)
# ---------------------------------------------------------------------------


def _events(*sources: SourceEventSourceDecl) -> SourceEventsDecl:
    """A one-line `SourceEventsDecl` builder for the disjointness/gate tests."""
    return SourceEventsDecl(name="log", sources=sources)


def test_events_records_source_where_source_column_key_resolves(
    tmp_path: Path,
) -> None:
    """A records events source's `where` key is a source column name — the
    state table's `prop__<p>` form (source.md § Row selection)."""
    events = _events(
        SourceEventSourceDecl(kind="location", where={"prop__name": "Ward A"})
    )
    plan = _open_plan(build_source_test_emit(tmp_path), _config(events=events))
    assert plan.events is not None
    entry = plan.events.sources[0].where[0]
    assert entry.key == "prop__name"
    assert entry.source_column == "prop__name"


def test_events_records_source_where_bare_key_unresolved(tmp_path: Path) -> None:
    """A bare property name is refused as unresolved — never silently
    prefixed — labeled `events source #1`."""
    events = _events(SourceEventSourceDecl(kind="location", where={"name": "Ward A"}))
    with pytest.raises(SourceWhereColumnUnresolved, match="events source #1"):
        _open_plan(build_source_test_emit(tmp_path), _config(events=events))


def test_events_membership_source_where_resolves_owner_constant(
    tmp_path: Path,
) -> None:
    """A membership events source's `where` resolves an owner constant
    column, never the membership table's own columns."""
    events = _events(
        SourceEventSourceDecl(
            membership=MembershipRef(kind="clinician", property=MEMBERS_PROPERTY),
            where={"prop__region": "east"},
        )
    )
    plan = _open_plan(_write_clinician_emit(tmp_path), _config(events=events))
    assert plan.events is not None
    entry = plan.events.sources[0].where[0]
    assert entry.key == "prop__region"
    assert entry.source_column == "prop__region"


def test_events_records_source_where_tracked_refused_with_label(
    tmp_path: Path,
) -> None:
    """A `tracked`-class column is refused, labeled `events source #1` — the
    full constant-column gate applies to events sources."""
    events = _events(
        SourceEventSourceDecl(kind="visit", where={"prop__status": "open"})
    )
    with pytest.raises(SourceWhereNotConstant, match="events source #1"):
        _open_plan(build_source_test_emit(tmp_path), _config(events=events))


def test_events_records_source_where_uncastable_refused_with_label(
    tmp_path: Path,
) -> None:
    """An uncastable element is refused, labeled `events source #1`, before
    any write."""
    events = _events(
        SourceEventSourceDecl(kind="sensor", where={"prop__reading": "abc"})
    )
    with pytest.raises(SourceWhereValueUncastable, match="events source #1"):
        _open_plan(_write_sensor_emit(tmp_path), _config(events=events))


def test_events_second_source_label_uses_its_declaration_index(
    tmp_path: Path,
) -> None:
    """The label tracks declaration position, not just the first source."""
    events = _events(
        SourceEventSourceDecl(
            kind="location", where={"prop__name": "Ward A"}, item_type="a"
        ),
        SourceEventSourceDecl(kind="location", where={"bogus": "x"}, item_type="b"),
    )
    with pytest.raises(SourceWhereColumnUnresolved, match="events source #2"):
        _open_plan(build_source_test_emit(tmp_path), _config(events=events))


# ---------------------------------------------------------------------------
# Events sources: selection-aware disjointness (doc § Event-source
# disjointness — every row of the table)
# ---------------------------------------------------------------------------


def test_disjointness_common_column_disjoint_typed_values_legal(
    tmp_path: Path,
) -> None:
    """Both sources declare `where` on one common column whose typed value
    sets are disjoint — legal, whatever their other entries do."""
    events = _events(
        SourceEventSourceDecl(
            kind="sensor", where={"prop__reading": "5"}, item_type="a"
        ),
        SourceEventSourceDecl(
            kind="sensor", where={"prop__reading": "9"}, item_type="b"
        ),
    )
    plan = _open_plan(_write_sensor_emit(tmp_path), _config(events=events))
    assert plan.events is not None


def test_disjointness_05_and_5_on_bigint_resolve_one_typed_value_refused(
    tmp_path: Path,
) -> None:
    """`'5'` and `'05'` on a BIGINT column are one typed value, never a
    disjoint pair — string comparison would silently license double-logging."""
    events = _events(
        SourceEventSourceDecl(
            kind="sensor", where={"prop__reading": "5"}, item_type="a"
        ),
        SourceEventSourceDecl(
            kind="sensor", where={"prop__reading": "05"}, item_type="b"
        ),
    )
    with pytest.raises(
        SourceEventSourceOverlap, match="selections do not establish disjointness"
    ):
        _open_plan(_write_sensor_emit(tmp_path), _config(events=events))


def test_disjointness_no_common_predicated_column_refused(tmp_path: Path) -> None:
    """No column is common to both sources' `where` — nothing to disjoin."""
    events = _events(
        SourceEventSourceDecl(
            kind="sensor", where={"prop__reading": "5"}, item_type="a"
        ),
        SourceEventSourceDecl(
            kind="sensor", where={"prop__category": "indoor"}, item_type="b"
        ),
    )
    with pytest.raises(
        SourceEventSourceOverlap, match="selections do not establish disjointness"
    ):
        _open_plan(_write_sensor_emit(tmp_path), _config(events=events))


def test_disjointness_only_one_source_selective_refused(tmp_path: Path) -> None:
    """One source declares no `where` at all — the other's selection alone
    cannot establish disjointness."""
    events = _events(
        SourceEventSourceDecl(
            kind="sensor", where={"prop__reading": "5"}, item_type="a"
        ),
        SourceEventSourceDecl(kind="sensor", item_type="b"),
    )
    with pytest.raises(
        SourceEventSourceOverlap, match="selections do not establish disjointness"
    ):
        _open_plan(_write_sensor_emit(tmp_path), _config(events=events))


def test_disjointness_every_common_column_intersects_refused(tmp_path: Path) -> None:
    """Both common columns' value sets intersect (identical selections) —
    refused, even though two columns are shared."""
    events = _events(
        SourceEventSourceDecl(
            kind="sensor",
            where={"prop__reading": "5", "prop__category": "indoor"},
            item_type="a",
        ),
        SourceEventSourceDecl(
            kind="sensor",
            where={"prop__reading": "5", "prop__category": "indoor"},
            item_type="b",
        ),
    )
    with pytest.raises(SourceEventSourceOverlap):
        _open_plan(_write_sensor_emit(tmp_path), _config(events=events))


def test_disjointness_one_disjoint_common_column_suffices(tmp_path: Path) -> None:
    """`prop__reading` is disjoint (5 vs 9) despite `prop__category` intersecting on both
    (indoor) — legality is existential, one disjoint column suffices."""
    events = _events(
        SourceEventSourceDecl(
            kind="sensor",
            where={"prop__reading": "5", "prop__category": "indoor"},
            item_type="a",
        ),
        SourceEventSourceDecl(
            kind="sensor",
            where={"prop__reading": "9", "prop__category": "indoor"},
            item_type="b",
        ),
    )
    plan = _open_plan(_write_sensor_emit(tmp_path), _config(events=events))
    assert plan.events is not None


def test_disjointness_membership_common_where_column_disjoint_legal(
    tmp_path: Path,
) -> None:
    """Membership sources of one `(kind, property)` with a common owner
    `where` column whose typed value sets are disjoint are legal."""
    events = _events(
        SourceEventSourceDecl(
            membership=MembershipRef(kind="clinician", property=MEMBERS_PROPERTY),
            where={"prop__region": "east"},
            item_type="a",
        ),
        SourceEventSourceDecl(
            membership=MembershipRef(kind="clinician", property=MEMBERS_PROPERTY),
            where={"prop__region": "west"},
            item_type="b",
        ),
    )
    plan = _open_plan(_write_clinician_emit(tmp_path), _config(events=events))
    assert plan.events is not None


# ---------------------------------------------------------------------------
# Source column keys over the spanning fixture (doc § Source: row selection,
# claims 24-27)
# ---------------------------------------------------------------------------


def test_where_origin_origin_number_and_constant_ref_kind_accepted_typed(
    tmp_path: Path,
) -> None:
    """Claim 24: `origin`, `origin_number`, and `ref_kind__subject` beside a
    constant sibling are accepted, each cast to its column's type —
    `origin` / `ref_kind__<p>` `VARCHAR`, `origin_number` `BIGINT`."""
    tables = (
        SourceTableDecl(name="c", kind="customer", where={"origin": "listed"}),
        SourceTableDecl(name="r", kind="courier", where={"origin_number": "0"}),
        SourceTableDecl(
            name="x", kind="engine__decision", where={"ref_kind__subject": "order"}
        ),
    )
    plan = _open_plan(_spanning_emit(tmp_path), _config(tables))
    resolved = {
        name: (e.source_column, e.sql_type, e.typed_values)
        for name in ("c", "r", "x")
        for e in _state(plan, name).where
    }
    assert resolved == {
        "c": ("origin", "VARCHAR", ("listed",)),
        "r": ("origin_number", "BIGINT", (0,)),
        "x": ("ref_kind__subject", "VARCHAR", ("order",)),
    }


def test_where_tracked_prop_refused(tmp_path: Path) -> None:
    """Claim 25: a `tracked` `prop__head` is refused with the tracked
    message variant."""
    tables = (
        SourceTableDecl(name="q", kind="engine__queue", where={"prop__head": "o03"}),
    )
    with pytest.raises(SourceWhereNotConstant, match="temporal_class: tracked"):
        _open_plan(_spanning_emit(tmp_path), _config(tables))


def test_where_ref_kind_beside_tracked_sibling_refused_naming_both(
    tmp_path: Path,
) -> None:
    """Claim 25: `ref_kind__head` beside its tracked `prop__head` sibling is
    refused, the message naming both columns."""
    tables = (
        SourceTableDecl(
            name="q", kind="engine__queue", where={"ref_kind__head": "order"}
        ),
    )
    with pytest.raises(
        SourceWhereNotConstant,
        match="where key 'ref_kind__head' follows 'prop__head', which is"
        " temporal_class: tracked",
    ):
        _open_plan(_spanning_emit(tmp_path), _config(tables))


@pytest.mark.parametrize(
    "decl",
    [
        SourceTableDecl(name="t", kind="customer", where={"segment": "retail"}),
        SourceTableDecl(
            name="t",
            membership=MembershipRef(kind="courier", property="capacity__holders"),
            where={"elem__claim": "route:west"},
        ),
        SourceTableDecl(name="t", kind="customer", where={"record_id": "k01"}),
        SourceTableDecl(name="t", kind="customer", where={"created_sim_time": "0"}),
        SourceTableDecl(name="t", kind="customer", where={"active": "true"}),
    ],
    ids=["bare-name", "elem-field", "record_id", "created_sim_time", "active"],
)
def test_where_non_source_column_keys_unresolved(
    tmp_path: Path, decl: SourceTableDecl
) -> None:
    """Claim 26: a bare property name, an `elem__` field, `record_id`,
    `created_sim_time` and `active` raise `SourceWhereColumnUnresolved` with
    the doc's message."""
    with pytest.raises(
        SourceWhereColumnUnresolved,
        match="table 't': where key '.*' is not a records column of kind"
        " '(customer|courier)' that row selection can read",
    ):
        _open_plan(_spanning_emit(tmp_path), _config((decl,)))


def test_events_sources_split_by_origin_disjoint(tmp_path: Path) -> None:
    """Claim 27: two customer events sources split `origin: listed` /
    `origin: arrives:signup` are disjoint — the plan builds."""
    events = _events(
        SourceEventSourceDecl(
            kind="customer", where={"origin": "listed"}, item_type="a"
        ),
        SourceEventSourceDecl(
            kind="customer", where={"origin": "arrives:signup"}, item_type="b"
        ),
    )
    plan = _open_plan(_spanning_emit(tmp_path), _config(events=events))
    assert plan.events is not None
    assert [s.where[0].typed_values for s in plan.events.sources] == [
        ("listed",),
        ("arrives:signup",),
    ]


def test_events_sources_sharing_origin_overlap_refused(tmp_path: Path) -> None:
    """Claim 27: two customer events sources sharing the `origin` value
    `listed` raise `SourceEventSourceOverlap`."""
    events = _events(
        SourceEventSourceDecl(
            kind="customer", where={"origin": "listed"}, item_type="a"
        ),
        SourceEventSourceDecl(
            kind="customer",
            where={"origin": ["listed", "arrives:signup"]},
            item_type="b",
        ),
    )
    with pytest.raises(SourceEventSourceOverlap):
        _open_plan(_spanning_emit(tmp_path), _config(events=events))


# ---------------------------------------------------------------------------
# Declared-domain notices over source column keys (claims 28-31)
# ---------------------------------------------------------------------------


def _notice_messages(emit_dir: Path, config: ExportConfig) -> list[str]:
    """Plan `config` over `emit_dir`; every `predicate-value-outside-domain`
    notice's message, in emission order (the spanning kinds' slice_only
    columns draw their own omission notices, not under test here)."""
    sink = RecordingNoticeSink()
    _open_plan(emit_dir, config, notice_sink=sink)
    return [n.message for n in sink.notices if n.code == PREDICATE_VALUE_OUTSIDE_DOMAIN]


def test_where_origin_outside_type_origin_ids_notices(tmp_path: Path) -> None:
    """Claim 28: an `origin` element outside the type's origin ids draws one
    notice in source's wording — on a state table and on an events source."""
    config = _config(
        (SourceTableDecl(name="c", kind="customer", where={"origin": "elsewhere"}),),
        _events(SourceEventSourceDecl(kind="customer", where={"origin": "elsewhere"})),
    )
    assert _notice_messages(_spanning_emit(tmp_path), config) == [
        "table 'c': where value 'elsewhere' for 'origin' is outside the declared"
        " domain; the unit renders no rows",
        "events source #1: where value 'elsewhere' for 'origin' is outside the"
        " declared domain; the unit renders no rows",
    ]


def test_where_origin_on_engine_kind_every_element_but_engine_notices(
    tmp_path: Path,
) -> None:
    """Claim 28: on an engine kind every `origin` element other than
    `engine` draws the notice."""
    tables = (
        SourceTableDecl(
            name="x",
            kind="engine__decision",
            where={"origin": ["engine", "listed", "arrives:signup"]},
        ),
    )
    assert _notice_messages(_spanning_emit(tmp_path), _config(tables)) == [
        f"table 'x': where value '{element}' for 'origin' is outside the declared"
        " domain; it contributes no rows"
        for element in ("listed", "arrives:signup")
    ]


def test_where_ref_kind_outside_references_kinds_notices(tmp_path: Path) -> None:
    """Claim 29: a `ref_kind__subject` element outside its sibling's
    `references_kinds` (`customer`, `order`) draws the notice."""
    tables = (
        SourceTableDecl(
            name="x", kind="engine__decision", where={"ref_kind__subject": "courier"}
        ),
    )
    assert _notice_messages(_spanning_emit(tmp_path), _config(tables)) == [
        "table 'x': where value 'courier' for 'ref_kind__subject' is outside the"
        " declared domain; the unit renders no rows"
    ]


def test_where_ref_kind_empty_references_kinds_every_element_notices(
    tmp_path: Path,
) -> None:
    """Claim 29: an empty `references_kinds` (`engine__link.none`) makes
    every `ref_kind__none` element outside — one notice per element."""
    tables = (
        SourceTableDecl(
            name="l", kind=LINK_KIND, where={"ref_kind__none": ["alpha", "beta"]}
        ),
    )
    assert _notice_messages(build_declared_targets_emit(tmp_path), _config(tables)) == [
        f"table 'l': where value '{element}' for 'ref_kind__none' is outside the"
        " declared domain; the unit renders no rows"
        for element in ("alpha", "beta")
    ]


def test_where_constant_prop_outside_enum_domain_notices(tmp_path: Path) -> None:
    """Claim 30: a constant `prop__segment` element outside its
    `enum_domains` entry (`retail`, `business`) draws the notice."""
    tables = (
        SourceTableDecl(
            name="c", kind="customer", where={"prop__segment": "wholesale"}
        ),
    )
    assert _notice_messages(_spanning_emit(tmp_path), _config(tables)) == [
        "table 'c': where value 'wholesale' for 'prop__segment' is outside the"
        " declared domain; the unit renders no rows"
    ]


def test_where_constant_prop_without_enum_entry_unchecked(tmp_path: Path) -> None:
    """Claim 30: a constant property with no `enum_domains` entry
    (`courier.name`) is unchecked, whatever value it carries."""
    tables = (
        SourceTableDecl(name="r", kind="courier", where={"prop__name": "nobody"}),
    )
    assert _notice_messages(_spanning_emit(tmp_path), _config(tables)) == []


def test_where_partly_outside_list_weaker_wording_per_outside_element(
    tmp_path: Path,
) -> None:
    """Claim 31: a partly-outside `origin` list draws the weaker wording
    once per outside element, config order; inside elements draw nothing."""
    tables = (
        SourceTableDecl(
            name="c",
            kind="customer",
            where={"origin": ["elsewhere", "listed", "nowhere"]},
        ),
    )
    assert _notice_messages(_spanning_emit(tmp_path), _config(tables)) == [
        f"table 'c': where value '{element}' for 'origin' is outside the declared"
        " domain; it contributes no rows"
        for element in ("elsewhere", "nowhere")
    ]


def test_where_declared_value_no_row_holds_no_notice(tmp_path: Path) -> None:
    """Claim 31: a declared value no row holds draws nothing — the check
    reads the registries, never rows (`engine__pairing` has zero rows; its
    `origin` domain is `engine`)."""
    tables = (
        SourceTableDecl(name="p", kind="engine__pairing", where={"origin": "engine"}),
    )
    assert _notice_messages(_spanning_emit(tmp_path), _config(tables)) == []


def test_where_domain_notice_changes_no_output(tmp_path: Path) -> None:
    """Claim 31: a domain notice changes neither output nor outcome — the
    export of `origin: [listed, elsewhere]` notices, raises nothing, and
    renders exactly the rows of `origin: listed`."""
    emit_dir = _spanning_emit(tmp_path)
    sink = RecordingNoticeSink()
    noticed = _export_rows(
        emit_dir,
        _config(
            (
                SourceTableDecl(
                    name="c", kind="customer", where={"origin": ["listed", "elsewhere"]}
                ),
            )
        ),
        sink,
    )
    clean = _export_rows(
        emit_dir,
        _config(
            (SourceTableDecl(name="c", kind="customer", where={"origin": "listed"}),)
        ),
        discard_notice_sink,
    )
    assert [n.code for n in sink.notices].count(PREDICATE_VALUE_OUTSIDE_DOMAIN) == 1
    assert noticed["c"]
    assert noticed == clean

"""Tests for an events source's own `render` (`SourceEventSourceDecl.render`;
`docs/architecture/source.md` § The event log, Elected rendering inside
`changes`): its elections reach the log's `changes` entries when the log is
exported alone, they join the per-kind `ElectionKindConflict` agreement gate
beside the declared tables, their keys and values are checked by the table
sites' rules, and the `instant-written-as-nanoseconds` notice names the
setting for an instant the sidecar declares and no election renders.

Every scenario plans through `build_source_plan` and renders through
`build_event_log_sql`, over `build_value_election_events_emit` (one `widget`
kind with a tracked column per election kind and a `safe` / `risky` tier),
the reach fixture `test_value_election_events.py` uses.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator

import pytest
from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    one_state_lifecycle,
    prop_column,
    write_emit,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    ExportConfig,
    InstantElection,
    JsonKeys,
    JsonKeysElection,
    MembershipRef,
    SourceConfig,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.errors import (
    ElectionKindConflict,
    InstantSourceIsBigint,
    RenderKeyResolves,
    SourceColumnUnresolved,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.instant_formats import RAW_NANOSECOND_INSTANT
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.events import build_event_log_sql
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.incremental.fingerprint import compute_fingerprint
from fabulexa_forge.notices import JSON_KEY_UNSEEN
from fabulexa_forge.reader.emit import open_emit

from ._event_log_helpers import changes_of, row_for, staged_log_rows
from ._source_emits import (
    MEMBERS_PROPERTY,
    build_tracked_reference_emit,
    build_value_election_events_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue, RenderElection
    from fabulexa_forge.notices import Notice

_SAFE: "dict[str, PredicateValue]" = {"prop__widget_type": "safe"}
_RISKY: "dict[str, PredicateValue]" = {"prop__widget_type": "risky"}
_TIMESTAMP = InstantElection(instant="timestamp")


@contextmanager
def _planned(
    emit_dir: Path, source: SourceConfig, notices: "list[Notice] | None" = None
) -> Iterator[list[dict[str, object]]]:
    """Plan `source` over `emit_dir` and yield its event log's rows."""
    config = ExportConfig(title="Test export", mode="source", source=source)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        sink = (lambda _n: None) if notices is None else notices.append
        plan = build_source_plan(
            emit, config, anchor, resolve_election(emit.sidecar, config.keys), sink
        )
        assert plan.events is not None
        sql = build_event_log_sql(emit.sidecar, plan.fork_path, plan.events, anchor)
        yield staged_log_rows(emit, sql)


def _rows(
    tmp_path: Path,
    sources: tuple[SourceEventSourceDecl, ...],
    tables: tuple[SourceTableDecl, ...] = (),
) -> list[dict[str, object]]:
    """The log's rows over the reach fixture."""
    source = SourceConfig(
        tables=tables, events=SourceEventsDecl(name="widget_events", sources=sources)
    )
    with _planned(build_value_election_events_emit(tmp_path), source) as rows:
        return rows


def _safe(
    render: "dict[str, RenderElection] | None" = None, **kw: object
) -> SourceEventSourceDecl:
    """The `safe` tier's records source, with its own `render`."""
    return SourceEventSourceDecl(kind="widget", where=_SAFE, render=render, **kw)


def _table(render: "dict[str, RenderElection] | None", **kw: object) -> SourceTableDecl:
    """A `safe`-tier `widget` table."""
    return SourceTableDecl(
        name="widgets", kind="widget", where=_SAFE, render=render, **kw
    )


class TestLogAlone:
    def test_instant_renders_as_a_time_where_it_was_raw_nanoseconds(
        self, tmp_path: Path
    ) -> None:
        """A log exported alone writes an instant as raw nanoseconds; the
        source's own `instant` election writes it as the pinned time text,
        create and update alike."""
        (tmp_path / "raw").mkdir()
        (tmp_path / "elected").mkdir()
        raw = _rows(tmp_path / "raw", (_safe(),))
        assert changes_of(row_for(raw, "w001", "create"))["offset_ns"] == [
            None,
            "18000000000000",
        ]
        rows = _rows(tmp_path / "elected", (_safe({"offset_ns": _TIMESTAMP}),))
        assert changes_of(row_for(rows, "w001", "create"))["offset_ns"] == [
            None,
            "2024-01-01 00:00:00",
        ]
        (update,) = [r for r in rows if "offset_ns" in changes_of(r) and r["id"] == 2]
        assert changes_of(update)["offset_ns"] == [
            "2024-01-01 00:00:00",
            "2024-01-01 00:00:00.000500",
        ]

    def test_decimal_and_json_keys_reach_the_log(self, tmp_path: Path) -> None:
        """Every typed election form a table takes reaches the log from the
        source: a rounded decimal, a JSON payload's kept keys."""
        rows = _rows(
            tmp_path,
            (
                _safe(
                    {
                        "amount": DecimalElection(decimal=(6, 3)),
                        "payload": JsonKeysElection(json_keys=JsonKeys(keep=("pct",))),
                        "opened_at": DateParseElection(date_parse="%Y-%m-%d"),
                    }
                ),
            ),
        )
        changes = changes_of(row_for(rows, "w001", "create"))
        assert changes["amount"] == [None, "12.346"]
        assert changes["payload"] == [None, '{"pct":0.125}']
        assert changes["opened_at"] == [None, "2024-02-01"]

    def test_membership_source_elects_an_element_field(self, tmp_path: Path) -> None:
        """A membership source keys its `render` by element-field name."""
        source = SourceEventSourceDecl(
            membership=MembershipRef(kind="widget", property=MEMBERS_PROPERTY),
            render={"weight": DecimalElection(decimal=(4, 2))},
        )
        rows = _rows(tmp_path, (source,))
        assert changes_of(rows[0])["weight"] == [None, "3.14"]

    def test_one_source_elects_for_its_silent_sibling(self, tmp_path: Path) -> None:
        """Two sources of one kind render a property one way: a silent source
        takes the election its sibling declares."""
        risky = SourceEventSourceDecl(kind="widget", where=_RISKY)
        rows = _rows(tmp_path, (_safe({"offset_ns": _TIMESTAMP}), risky))
        assert changes_of(row_for(rows, "w002", "create"))["offset_ns"] == [
            None,
            "2024-01-01 00:00:00",
        ]


class TestAgreementWithTables:
    def test_identical_elections_agree(self, tmp_path: Path) -> None:
        election = DecimalElection(decimal=(6, 3))
        rows = _rows(
            tmp_path,
            (_safe({"amount": election}),),
            (_table({"prop__amount": election}),),
        )
        assert changes_of(row_for(rows, "w001", "create"))["amount"] == [None, "12.346"]

    def test_differing_elections_are_refused(self, tmp_path: Path) -> None:
        with pytest.raises(ElectionKindConflict) as excinfo:
            _rows(
                tmp_path,
                (_safe({"amount": DecimalElection(decimal=(6, 2))}),),
                (_table({"prop__amount": DecimalElection(decimal=(6, 3))}),),
            )
        assert str(excinfo.value) == (
            "property 'amount' of kind 'widget': 'widgets' and 'events source #1'"
            " declare conflicting render elections"
        )

    def test_source_election_beside_a_silent_table_is_refused(
        self, tmp_path: Path
    ) -> None:
        """A table that publishes the property raw beside a log that elects
        it would show one value two ways: refused, as an electing table
        beside a silent one is."""
        with pytest.raises(ElectionKindConflict) as excinfo:
            _rows(tmp_path, (_safe({"offset_ns": _TIMESTAMP}),), (_table(None),))
        assert str(excinfo.value) == (
            "property 'offset_ns' of kind 'widget': 'events source #1' declares a"
            " render election and 'widgets' declares none"
        )

    def test_a_table_leaving_the_property_out_does_not_constrain(
        self, tmp_path: Path
    ) -> None:
        rows = _rows(
            tmp_path,
            (_safe({"offset_ns": _TIMESTAMP}),),
            (_table(None, ignore=("prop__offset_ns",)),),
        )
        assert changes_of(row_for(rows, "w001", "create"))["offset_ns"] == [
            None,
            "2024-01-01 00:00:00",
        ]

    def test_two_sources_electing_differently_are_refused(self, tmp_path: Path) -> None:
        risky = SourceEventSourceDecl(
            kind="widget",
            where=_RISKY,
            render={"offset_ns": InstantElection(instant="date")},
        )
        with pytest.raises(ElectionKindConflict) as excinfo:
            _rows(tmp_path, (_safe({"offset_ns": _TIMESTAMP}), risky))
        assert str(excinfo.value) == (
            "property 'offset_ns' of kind 'widget': 'events source #1' and"
            " 'events source #2' declare conflicting render elections"
        )


class TestKeysAndValues:
    def test_a_key_that_is_no_property_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(SourceColumnUnresolved, match="'nope' not a column"):
            _rows(tmp_path, (_safe({"nope": _TIMESTAMP}),))

    def test_a_key_left_out_of_the_audited_set_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(
            SourceColumnUnresolved,
            match=r"^events source #1: 'offset_ns' not a column of its source$",
        ):
            _rows(tmp_path, (_safe({"offset_ns": _TIMESTAMP}, ignore=("offset_ns",)),))

    def test_the_table_sites_type_gate_applies(self, tmp_path: Path) -> None:
        with pytest.raises(InstantSourceIsBigint) as excinfo:
            _rows(tmp_path, (_safe({"amount": _TIMESTAMP}),))
        assert str(excinfo.value) == (
            "render key 'amount' on 'events source #1': instant rendering requires"
            " a BIGINT sim-time source (got DOUBLE)"
        )

    def test_the_bare_shorthand_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(RenderKeyResolves, match="takes a typed election"):
            _rows(tmp_path, (_safe({"offset_ns": "timestamp"}),))

    def test_join_index_is_refused(self, tmp_path: Path) -> None:
        source = SourceEventSourceDecl(
            membership=MembershipRef(kind="widget", property=MEMBERS_PROPERTY),
            render={"join_index": DecimalElection(decimal=(4, 2))},
        )
        with pytest.raises(RenderKeyResolves, match="'join_index' is not a payload"):
            _rows(tmp_path, (source,))

    def test_a_reference_is_refused(self, tmp_path: Path) -> None:
        source = SourceConfig(
            events=SourceEventsDecl(
                name="log",
                sources=(
                    SourceEventSourceDecl(
                        kind="ticket",
                        render={
                            "owner": JsonKeysElection(json_keys=JsonKeys(keep=("a",)))
                        },
                    ),
                ),
            )
        )
        with (
            pytest.raises(RenderKeyResolves, match="'owner' is not a payload"),
            _planned(build_tracked_reference_emit(tmp_path), source),
        ):
            pass


def _entered_emit(tmp_path: Path) -> Path:
    """One `visit` running the one-state lifecycle `stay` from its creation,
    its `entered__stay` tracked (a scenario may track it) and so audited: the
    sidecar declares it `engine_written: lifecycle_entered`, an instant. Beside
    it an undeclared BIGINT `length_ns`."""
    visit = TypeDecl(
        name="visit",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__length_ns",
                "BIGINT",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
        lifecycles=("stay",),
        element_columns={
            "roles__bound": role_elements(),
            "roles__output": role_elements(),
        },
        temporal_overrides={"entered__stay": (True, "tracked")},
    )
    record = structural_row("visit_a", 0, 0, 0, "listed", None)
    record.update(
        {
            "prop__state__stay": "open",
            "prop__run__stay": 1,
            "prop__entered__stay": 0,
            "prop__length_ns": 7,
        }
    )
    tmp_path.mkdir(parents=True, exist_ok=True)
    write_emit(
        tmp_path,
        types=(visit,),
        lifecycles=(one_state_lifecycle("stay", ()),),
        rows={
            "records__visit": [record],
            "history": [
                history_row("visit", "visit_a", "state__stay", 0, "open"),
                history_row("visit", "visit_a", "run__stay", 0, "1"),
                history_row("visit", "visit_a", "entered__stay", 0, "0"),
                history_row("visit", "visit_a", "length_ns", 0, "7"),
            ],
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 10, "replication": ""}
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return tmp_path


def _notices(
    tmp_path: Path,
    render: "dict[str, RenderElection] | None",
    tables: tuple[SourceTableDecl, ...] = (),
) -> list[str]:
    """The `instant-written-as-nanoseconds` messages of a `visit` log."""
    notices: list[Notice] = []
    source = SourceConfig(
        tables=tables,
        events=SourceEventsDecl(
            name="visits_log",
            sources=(SourceEventSourceDecl(kind="visit", render=render),),
        ),
    )
    with _planned(_entered_emit(tmp_path), source, notices):
        pass
    return [n.message for n in notices if n.code == RAW_NANOSECOND_INSTANT]


class TestRawInstantNotice:
    def test_a_declared_instant_left_raw_names_the_source_setting(
        self, tmp_path: Path
    ) -> None:
        """Once, for the declared instant only: the undeclared BIGINT
        `length_ns` draws nothing, since the sidecar does not say it is an
        instant."""
        assert _notices(tmp_path, None) == [
            "events 'visits_log', events source #1 (kind 'visit'): property"
            " 'entered__stay' is an instant and no render elects it, so its"
            " changes entries are raw nanoseconds since the tape began; add"
            " render: {entered__stay: {instant: timestamp}} to the source"
        ]

    def test_with_a_table_publishing_it_the_setting_is_the_tables(
        self, tmp_path: Path
    ) -> None:
        table = SourceTableDecl(name="visits", kind="visit")
        (message,) = _notices(tmp_path, None, (table,))
        assert message.endswith(
            "add render: {prop__entered__stay: {instant: timestamp}} to table 'visits'"
        )

    def test_an_elected_instant_draws_none(self, tmp_path: Path) -> None:
        assert _notices(tmp_path, {"entered__stay": _TIMESTAMP}) == []

    def test_the_tables_remedy_silences_it(self, tmp_path: Path) -> None:
        """The setting the table-side notice names, written, renders the
        instant: no notice."""
        table = SourceTableDecl(
            name="visits",
            kind="visit",
            render={"prop__entered__stay": _TIMESTAMP},
        )
        assert _notices(tmp_path, None, (table,)) == []


class TestConfigDump:
    def test_an_absent_render_is_left_out_of_the_dump(self) -> None:
        """The manifest's config and a drip's fingerprint dump the config:
        a source without `render` dumps as it did before the key existed."""
        source = SourceEventSourceDecl(kind="widget")
        assert "render" not in source.model_dump(mode="json")
        elected = SourceEventSourceDecl(kind="widget", render={"offset_ns": _TIMESTAMP})
        assert elected.model_dump(mode="json")["render"] == {
            "offset_ns": {"instant": "timestamp"}
        }

    def test_a_render_moves_the_drip_fingerprint(self) -> None:
        def fingerprint(render: "dict[str, RenderElection] | None") -> str:
            config = ExportConfig(
                title="t",
                mode="source",
                source=SourceConfig(
                    events=SourceEventsDecl(
                        name="log",
                        sources=(SourceEventSourceDecl(kind="widget", render=render),),
                    )
                ),
            )
            return compute_fingerprint(config, None, "0" * 64, "trunk", "csv", "v", ())

        assert fingerprint(None) != fingerprint({"offset_ns": _TIMESTAMP})


def _unseen_messages(
    tmp_path: Path,
    render: "dict[str, RenderElection]",
    tables: tuple[SourceTableDecl, ...] = (),
) -> list[str]:
    """The `json-key-unseen` messages of a full export of the reach fixture."""
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(
            tables=tables,
            events=SourceEventsDecl(name="widget_events", sources=(_safe(render),)),
        ),
    )
    notices: list[Notice] = []
    (tmp_path / "emit").mkdir()
    with open_emit(build_value_election_events_emit(tmp_path / "emit")) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(
            emit,
            config,
            tmp_path / "out.duckdb",
            "duckdb",
            anchor,
            notice_sink=notices.append,
            overlay=None,
        )
    return [n.message for n in notices if n.code == JSON_KEY_UNSEEN]


class TestUnseenJsonKey:
    def test_a_sources_own_keep_is_checked(self, tmp_path: Path) -> None:
        """A misspelt key in a source's own `json_keys` is reported against
        the log, as a table's is against the table."""
        keep = JsonKeysElection(json_keys=JsonKeys(keep=("pcct",)))
        assert _unseen_messages(tmp_path, {"payload": keep}) == [
            "table 'widget_events': json_keys names 'pcct' in 'prop__payload', but"
            " no value of it in this emit has that key"
        ]

    def test_an_election_a_table_makes_is_reported_once(self, tmp_path: Path) -> None:
        """When the table makes the same election, the table's notice is the
        one notice: the log adds no second."""
        keep = JsonKeysElection(json_keys=JsonKeys(keep=("pcct",)))
        table = _table({"prop__payload": keep})
        assert _unseen_messages(tmp_path, {"payload": keep}, (table,)) == [
            "table 'widgets': json_keys names 'pcct' in 'prop__payload', but no"
            " value of it in this emit has that key"
        ]

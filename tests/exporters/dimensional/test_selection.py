"""Tests for `build_query_specs(..., tables=)`: per-table compile, selection
order, projection invariance, selection-scoped notices/guards, horizon
economy, and the undeclared-name assertion (`exporters/dimensional/engine.py`).

Three declared tables drive most of this module: `dim_gadget` (type-1 dim,
'snapshot' delivery, filtered on `category`), `fact_append` (reads only
horizon-invariant channels, 'append' delivery, no `where`), `fact_upsert`
(reads a tracked channel, 'upsert' delivery, filtered on `category`). The
filter value is a declared value no row holds by default; the out-of-domain
tests pass one outside the declared domain {A, B}.
`fact_dupkey`, keyed on a column two rows share, is used only by the
WindowKeyDuplicate tests. The dim-side-leg tests reuse
`test_election_fk.py`'s star fixtures directly, per the sprint's test plan.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from _support.corrupted_marker import mark_bundle, with_absent_where
from _support.emit_rows import history_row, structural_row
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    reference_columns,
    write_emit,
)

from exporters.dimensional.test_election_fk import build_star_emit, star_config
from fabulexa_forge.config.models import (
    ColumnDecl,
    DimensionalConfig,
    FkClause,
    SourceDecl,
    TableDecl,
)
from fabulexa_forge.errors import (
    ElectedKeyDuplicate,
    ExportError,
    PredicateValueOutsideDomain,
)
from fabulexa_forge.exporters.dimensional import engine as dimensional_engine
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import QuerySpec
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from fabulexa_forge.notices import NoticeSink

#: A declared `category` value no row holds: every unit it filters is empty.
_UNHELD = "B"

#: A `category` value outside the declared domain {A, B}.
_OUTSIDE = "Z"

# ---------------------------------------------------------------------------
# Emit fixture: gadget (dim source), widget (fact_append + fact_upsert
# source), part (fact_dupkey source).
# ---------------------------------------------------------------------------

_LISTED = (OriginDecl("listed", "listed"),)

_CATEGORY = prop_column(
    "prop__category", "VARCHAR", history_tracked=False, temporal_class="constant"
)

_STATUS = prop_column(
    "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
)

_GADGET = TypeDecl(
    name="gadget", role="dimension", origins=_LISTED, properties=(_CATEGORY,)
)

_WIDGET = TypeDecl(
    name="widget",
    role="fact",
    origins=_LISTED,
    properties=(
        *reference_columns(
            "gadget_id", "gadget", history_tracked=False, temporal_class="constant"
        ),
        _CATEGORY,
        _STATUS,
    ),
)

_PART = TypeDecl(
    name="part", role="fact", origins=_LISTED, properties=(_CATEGORY, _STATUS)
)

#: The window every windowed compile in this module shares: [0, 100). Every
#: widget/part row is created below 100 (10, 20, 60, 70), so both horizons
#: see every row.
_WINDOW = Window(index=0, start_ns=0, end_ns=100, label="w0")

#: A widget's reference to the one gadget row.
_REFERENCES_G1: dict[str, object] = {"prop__gadget_id": "g1", "ref_index__gadget_id": 0}


def _row(
    record_id: str, record_index: int, created: int, columns: dict[str, object]
) -> dict[str, object]:
    """A row created (and last mutated) at `created`, category 'A'."""
    return {
        **structural_row(record_id, record_index, created, created, "listed", None),
        "prop__category": "A",
        **columns,
    }


def _build_selection_emit(tmp_path: Path) -> Path:
    """Write the emit `_selection_config` / `_duplicate_key_config` compile against.

    gadget: one dim row. widget: two rows sharing a gadget reference
    (fact_append's fk edge) with distinct statuses (fact_upsert's varying
    channel). part: two rows sharing a category (fact_dupkey's duplicate
    key) with distinct statuses (making fact_dupkey 'upsert'-class).
    `category` declares the domain {A, B} on gadget and widget.

    Args:
        tmp_path: Directory for the emit artifacts.

    Returns:
        tmp_path (the emit directory).
    """
    write_emit(
        tmp_path,
        types=[_GADGET, _WIDGET, _PART],
        rows={
            "records__gadget": [_row("g1", 0, 0, {})],
            "records__widget": [
                _row("w1", 0, 10, {**_REFERENCES_G1, "prop__status": "new"}),
                _row("w2", 1, 60, {**_REFERENCES_G1, "prop__status": "used"}),
            ],
            "records__part": [
                _row("p1", 0, 20, {"prop__status": "new"}),
                _row("p2", 1, 70, {"prop__status": "used"}),
            ],
            "history": [
                history_row("widget", "w1", "status", 10, "new"),
                history_row("widget", "w2", "status", 60, "used"),
                history_row("part", "p1", "status", 20, "new"),
                history_row("part", "p2", "status", 70, "used"),
            ],
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 200, "replication": ""}
        ],
        extra={
            "enum_domains": {
                "gadget": {"category": enum_options("A", "B")},
                "widget": {"category": enum_options("A", "B")},
            }
        },
    )
    return tmp_path


def _from_col(name: str, src: str) -> ColumnDecl:
    return ColumnDecl(name=name, **{"from": src})


def _fk_col(name: str, to: str) -> ColumnDecl:
    return ColumnDecl(name=name, fk=FkClause(to=to, via="reference"))


def _selection_config(category: str = _UNHELD) -> DimensionalConfig:
    """dim_gadget ('snapshot') + fact_append ('append') + fact_upsert ('upsert').

    dim_gadget and fact_upsert each narrow prop__category on `category`; with
    `_OUTSIDE` each compile of either refuses PredicateValueOutsideDomain.
    """
    return DimensionalConfig(
        tables=[
            TableDecl(
                name="dim_gadget",
                role="dim",
                scd="type1",
                source=SourceDecl(
                    grain="records", kind="gadget", where={"prop__category": category}
                ),
                key=["record_id"],
                columns=[_from_col("record_id", "record_id")],
            ),
            TableDecl(
                name="fact_append",
                role="fact",
                source=SourceDecl(grain="records", kind="widget"),
                key=["record_id"],
                columns=[
                    _from_col("record_id", "record_id"),
                    _fk_col("gadget_ref", "dim_gadget"),
                ],
            ),
            TableDecl(
                name="fact_upsert",
                role="fact",
                source=SourceDecl(
                    grain="records", kind="widget", where={"prop__category": category}
                ),
                key=["record_id"],
                columns=[
                    _from_col("record_id", "record_id"),
                    _from_col("status", "prop__status"),
                ],
            ),
        ]
    )


def _duplicate_key_config() -> DimensionalConfig:
    """dim_gadget + fact_dupkey, keyed on a stable column two rows share."""
    return DimensionalConfig(
        tables=[
            TableDecl(
                name="dim_gadget",
                role="dim",
                scd="type1",
                source=SourceDecl(grain="records", kind="gadget"),
                key=["record_id"],
                columns=[_from_col("record_id", "record_id")],
            ),
            TableDecl(
                name="fact_dupkey",
                role="fact",
                source=SourceDecl(grain="records", kind="part"),
                key=["category"],
                columns=[
                    _from_col("category", "prop__category"),
                    _from_col("status", "prop__status"),
                ],
            ),
        ]
    )


# ---------------------------------------------------------------------------
# Order: tables=None (declaration order); a selection (declaration order,
# regardless of the collection's own iteration order); a repeated name.
# ---------------------------------------------------------------------------


def test_tables_none_returns_declared_order_full_export(tmp_path: Path) -> None:
    emit_dir = _build_selection_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _selection_config(),
            None,
            None,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
    assert [s.table_name for s in specs] == ["dim_gadget", "fact_append", "fact_upsert"]


def test_tables_none_returns_declared_order_windowed(tmp_path: Path) -> None:
    emit_dir = _build_selection_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _selection_config(),
            None,
            _WINDOW,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
    assert [s.table_name for s in specs] == ["dim_gadget", "fact_append", "fact_upsert"]


def test_selection_returns_declared_order_regardless_of_iteration_order(
    tmp_path: Path,
) -> None:
    """A selection list ordered opposite to declaration order still yields
    the selected specs in declaration order."""
    emit_dir = _build_selection_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _selection_config(),
            None,
            None,
            discard_notice_sink,
            base_relations=None,
            tables=["fact_upsert", "dim_gadget"],
        )
    assert [s.table_name for s in specs] == ["dim_gadget", "fact_upsert"]


def test_selection_repeated_name_yields_one_spec(tmp_path: Path) -> None:
    emit_dir = _build_selection_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _selection_config(),
            None,
            None,
            discard_notice_sink,
            base_relations=None,
            tables=["fact_upsert", "fact_upsert"],
        )
    assert [s.table_name for s in specs] == ["fact_upsert"]


# ---------------------------------------------------------------------------
# Projection invariance: a singleton selection's spec equals the same
# table's spec under tables=None, full export and windowed.
# ---------------------------------------------------------------------------


def _assert_spec_equal(selected: QuerySpec, whole: QuerySpec) -> None:
    """Compare the fields projection invariance covers: sql, write_mode,
    upsert_key, provenance."""
    assert selected.sql == whole.sql
    assert selected.write_mode == whole.write_mode
    assert selected.upsert_key == whole.upsert_key
    assert selected.provenance == whole.provenance


def test_projection_invariance_full_export(tmp_path: Path) -> None:
    emit_dir = _build_selection_emit(tmp_path)
    config = _selection_config()
    with open_emit(emit_dir) as emit:
        whole_specs = build_query_specs(
            emit,
            config,
            None,
            None,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
    for whole in whole_specs:
        with open_emit(emit_dir) as emit:
            selected = build_query_specs(
                emit,
                config,
                None,
                None,
                discard_notice_sink,
                base_relations=None,
                tables={whole.table_name},
            )
        assert len(selected) == 1
        _assert_spec_equal(selected[0], whole)


def test_projection_invariance_windowed(tmp_path: Path) -> None:
    emit_dir = _build_selection_emit(tmp_path)
    config = _selection_config()
    with open_emit(emit_dir) as emit:
        whole_specs = build_query_specs(
            emit,
            config,
            None,
            _WINDOW,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
    for whole in whole_specs:
        with open_emit(emit_dir) as emit:
            selected = build_query_specs(
                emit,
                config,
                None,
                _WINDOW,
                discard_notice_sink,
                base_relations=None,
                tables={whole.table_name},
            )
        assert len(selected) == 1
        _assert_spec_equal(selected[0], whole)


# ---------------------------------------------------------------------------
# Unselected notices/guards are skipped.
# ---------------------------------------------------------------------------


def test_unselected_table_notice_not_emitted(tmp_path: Path) -> None:
    """dim_gadget's PredicateValueOutsideDomain refusal fires under
    tables=None; a sibling-only selection that never compiles dim_gadget
    refuses nothing and emits nothing."""
    emit_dir = _build_selection_emit(tmp_path)
    config = _selection_config(_OUTSIDE)

    with open_emit(emit_dir) as emit:
        with pytest.raises(
            PredicateValueOutsideDomain, match=r"(?s)tables\[dim_gadget\].*'Z'"
        ):
            build_query_specs(
                emit,
                config,
                None,
                None,
                discard_notice_sink,
                base_relations=None,
                tables=None,
            )

    sibling_sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        build_query_specs(
            emit,
            config,
            None,
            None,
            sibling_sink,
            base_relations=None,
            tables={"fact_append"},
        )
    assert sibling_sink.notices == []


def test_unselected_upsert_duplicate_key_does_not_refuse_sibling(
    tmp_path: Path,
) -> None:
    """fact_dupkey's duplicate key never runs WindowKeyDuplicate when it is
    not the selection — a sibling-only windowed compile succeeds."""
    emit_dir = _build_selection_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _duplicate_key_config(),
            None,
            _WINDOW,
            discard_notice_sink,
            base_relations=None,
            tables={"dim_gadget"},
        )
    assert [s.table_name for s in specs] == ["dim_gadget"]


def test_selecting_duplicate_key_table_refuses(tmp_path: Path) -> None:
    """Selecting fact_dupkey runs its per-table compile and WindowKeyDuplicate
    refuses the duplicate key."""
    emit_dir = _build_selection_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        with pytest.raises(ExportError):
            build_query_specs(
                emit,
                _duplicate_key_config(),
                None,
                _WINDOW,
                discard_notice_sink,
                base_relations=None,
                tables={"fact_dupkey"},
            )


# ---------------------------------------------------------------------------
# Horizon economy: a snapshot-only selection opens one horizon; a selection
# containing an upsert or append table opens both — a selection-wide
# decision, not a per-table one. Either way each plan notice is delivered
# once: the start horizon's notices are the end horizon's, and are dropped.
# Each case marks the emit as a corrupted bundle and adds a `where` element
# naming an absent column, so each plan build draws one
# 'column-absent-from-corrupted-bundle' notice; an out-of-domain `where`
# value is refused once, naming its table.
# ---------------------------------------------------------------------------


def record_horizons(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Record the at-sim-time of every horizon the windowed compile opens."""
    opened: list[int] = []
    compile_horizon = dimensional_engine._compile_horizon

    def recording(*args: Any) -> Any:
        opened.append(args[3])
        return compile_horizon(*args)

    monkeypatch.setattr(dimensional_engine, "_compile_horizon", recording)
    return opened


def _compile_windowed(
    emit_dir: Path,
    config: DimensionalConfig,
    sink: "NoticeSink",
    tables: set[str],
) -> None:
    """Compile `config`'s `tables` over `_WINDOW`."""
    with open_emit(emit_dir) as emit:
        build_query_specs(
            emit, config, None, _WINDOW, sink, base_relations=None, tables=tables
        )


def test_horizon_economy_snapshot_only_selection_delivers_notice_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A snapshot-only selection opens the end horizon alone."""
    opened = record_horizons(monkeypatch)
    emit_dir = mark_bundle(_build_selection_emit(tmp_path))
    sink = RecordingNoticeSink()
    config = with_absent_where(_selection_config(), "dim_gadget")
    _compile_windowed(emit_dir, config, sink, {"dim_gadget"})
    assert opened == [_WINDOW.end_ns - 1]
    assert [n.code for n in sink.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]
    with pytest.raises(
        PredicateValueOutsideDomain, match=r"(?s)tables\[dim_gadget\].*'Z'"
    ):
        _compile_windowed(
            emit_dir, _selection_config(_OUTSIDE), discard_notice_sink, {"dim_gadget"}
        )


def test_horizon_economy_upsert_selection_delivers_notice_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An upsert selection opens both horizons; the notice reaches the sink
    once, from the end horizon, and the out-of-domain value is refused
    naming fact_upsert."""
    opened = record_horizons(monkeypatch)
    emit_dir = mark_bundle(_build_selection_emit(tmp_path))
    sink = RecordingNoticeSink()
    config = with_absent_where(_selection_config(), "fact_upsert")
    _compile_windowed(emit_dir, config, sink, {"fact_upsert"})
    assert opened == [_WINDOW.end_ns - 1, _WINDOW.start_ns - 1]
    assert [n.code for n in sink.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]
    with pytest.raises(
        PredicateValueOutsideDomain, match=r"(?s)tables\[fact_upsert\].*'Z'"
    ):
        _compile_windowed(
            emit_dir, _selection_config(_OUTSIDE), discard_notice_sink, {"fact_upsert"}
        )


def test_horizon_economy_append_sibling_delivers_dim_notice_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """fact_append itself never notices; joining it to the selection forces
    the second horizon, and dim_gadget's notice still reaches the sink once;
    dim_gadget's out-of-domain value is still refused naming dim_gadget."""
    opened = record_horizons(monkeypatch)
    emit_dir = mark_bundle(_build_selection_emit(tmp_path))
    sink = RecordingNoticeSink()
    config = with_absent_where(_selection_config(), "dim_gadget")
    _compile_windowed(emit_dir, config, sink, {"dim_gadget", "fact_append"})
    assert opened == [_WINDOW.end_ns - 1, _WINDOW.start_ns - 1]
    assert [n.code for n in sink.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]
    with pytest.raises(
        PredicateValueOutsideDomain, match=r"(?s)tables\[dim_gadget\].*'Z'"
    ):
        _compile_windowed(
            emit_dir,
            _selection_config(_OUTSIDE),
            discard_notice_sink,
            {"dim_gadget", "fact_append"},
        )


# ---------------------------------------------------------------------------
# Dim-side leg locality: reuses test_election_fk.py's star fixtures.
# `_guard_fk_columns` resolves the fk target through `config`, not the
# compiled selection, so a selected fact still catches a corrupted
# presentation_id on the dim it reaches even when the dim itself is not
# selected; the dim compiled alone never runs the check (`dim_decls` /
# `dim_surfaces` only ever accumulate from a compiled fact's edges).
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks={"C25"},
    reason="the duplicated presentation_id is the guard's subject",
)
def test_dim_side_leg_guard_runs_when_fact_selected_dim_is_not(tmp_path: Path) -> None:
    emit_dir = build_star_emit(tmp_path, duplicate_presentation_id=True)
    with open_emit(emit_dir) as emit:
        with pytest.raises(ElectedKeyDuplicate):
            build_query_specs(
                emit,
                star_config(),
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                election=resolve_election(emit.sidecar, {"entity": "presentation_id"}),
                tables={"fact_booking"},
            )


@pytest.mark.nonconformant_emit(
    checks={"C25"},
    reason="the duplicated presentation_id is the guard's subject",
)
def test_dim_side_leg_guard_skipped_when_dim_selected_alone(tmp_path: Path) -> None:
    emit_dir = build_star_emit(tmp_path, duplicate_presentation_id=True)
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            star_config(),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            election=resolve_election(emit.sidecar, {"entity": "presentation_id"}),
            tables={"dim_entity"},
        )
    assert [s.table_name for s in specs] == ["dim_entity"]


# ---------------------------------------------------------------------------
# An undeclared name in `tables` is a programming error, not a config refusal.
# ---------------------------------------------------------------------------


def test_undeclared_selection_name_asserts(tmp_path: Path) -> None:
    emit_dir = _build_selection_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        with pytest.raises(AssertionError):
            build_query_specs(
                emit,
                _selection_config(),
                None,
                None,
                discard_notice_sink,
                base_relations=None,
                tables={"nonexistent_table"},
            )

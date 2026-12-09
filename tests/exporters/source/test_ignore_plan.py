"""`tables[].ignore` on source state and junction tables: the plan-time
exclusion from the default projection (source.md § column selection).

`ignore` names source columns (the `columns` / `rename` vocabulary); present,
the table projects its default columns less the named ones, default order
kept. Each entry passes the checks a `columns` entry passes, plus a state-table
default-membership check (`ignore` never adds a column). An ignored reference
loses its edge surface, and the export of an ignoring config equals the
unignoring one less the ignored column.

Emit: the spanning fixture (`_support/spanning.py`).
"""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.config.models import (
    MembershipRef,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.errors import (
    SourceColumnNotAddressable,
    SourceColumnUnresolved,
    SourceSliceOnlyRead,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.plan import (
    SourceJunctionTablePlan,
    SourceStateTablePlan,
    build_source_plan,
)
from fabulexa_forge.reader.emit import open_emit

from ._source_emits import REBOOKING_KIND, build_slice_only_kind_column_emit
from ._spanning_helpers import resolved_anchor, source_config

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig

_HOLDERS_REF = MembershipRef(kind="courier", property="capacity__holders")


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture's emit directory, shared read-only."""
    emit_dir = tmp_path_factory.mktemp("spanning")
    write_spanning(emit_dir, None)
    return emit_dir


def _plan_table(
    emit_dir: Path, decl: SourceTableDecl
) -> SourceStateTablePlan | SourceJunctionTablePlan:
    """The resolved unit of the one-table config over `decl`."""
    config = source_config(decl)
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(
            emit, config, resolved_anchor(emit), election, discard_notice_sink
        )
    (table,) = plan.tables
    return table


def _state_plan(emit_dir: Path, decl: SourceTableDecl) -> SourceStateTablePlan:
    """The resolved state-table unit of the one-table config over `decl`."""
    table = _plan_table(emit_dir, decl)
    assert isinstance(table, SourceStateTablePlan)
    return table


def _couriers(ignore: tuple[str, ...] | None) -> SourceTableDecl:
    """A `couriers` state table over `courier` ignoring `ignore`."""
    return SourceTableDecl(name="couriers", kind="courier", ignore=ignore)


def _outputs(table: SourceStateTablePlan | SourceJunctionTablePlan) -> list[str]:
    """The unit's output column names, in order."""
    return [out for _src, out in table.columns]


# ---------------------------------------------------------------------------
# State tables: removal and order
# ---------------------------------------------------------------------------


def test_state_ignore_removes_named_columns_keeps_order(spanning: Path) -> None:
    """`ignore: [prop__name, deactivated_at]` -> the default pairs less those
    two, default order."""
    ignored = ("prop__name", "deactivated_at")
    default = _state_plan(spanning, _couriers(None)).columns
    assert {src for src, _out in default} >= set(ignored)

    columns = _state_plan(spanning, _couriers(ignored)).columns

    assert columns == tuple(pair for pair in default if pair[0] not in ignored)


def test_state_ignore_reference_loses_its_edge(spanning: Path) -> None:
    """Ignoring `prop__capacity__queue` on `courier` removes it from
    `edge_surfaces`."""
    default = _state_plan(spanning, _couriers(None))
    assert [e.source_column for e in default.edge_surfaces] == ["prop__capacity__queue"]

    ignoring = _state_plan(spanning, _couriers(("prop__capacity__queue",)))

    assert ignoring.edge_surfaces == ()
    assert "capacity__queue" not in _outputs(ignoring)


@pytest.mark.parametrize(
    ("ignore", "gone"),
    [
        (("prop__subject", "ref_kind__subject"), {"subject", "subject_kind"}),
        (("prop__subject",), {"subject"}),
    ],
    ids=["pair", "id-only"],
)
def test_state_ignore_any_kind_pair(
    spanning: Path, ignore: tuple[str, ...], gone: set[str]
) -> None:
    """Naming `prop__subject` and `ref_kind__subject` removes both output
    columns; naming only `prop__subject` leaves `subject_kind` (as `columns`
    would)."""
    decl = SourceTableDecl(name="decisions", kind="engine__decision")
    default = _outputs(_state_plan(spanning, decl))
    assert {"subject", "subject_kind"} <= set(default)

    outputs = _outputs(
        _state_plan(spanning, decl.model_copy(update={"ignore": ignore}))
    )

    assert outputs == [out for out in default if out not in gone]


# ---------------------------------------------------------------------------
# State tables: refusals
# ---------------------------------------------------------------------------


def _refusal(emit_dir: Path, decl: SourceTableDecl) -> tuple[type[Exception], str]:
    """The (exception class, message) planning `decl` raises."""
    with pytest.raises(Exception) as excinfo:  # noqa: PT011 - the class is asserted
        _plan_table(emit_dir, decl)
    return type(excinfo.value), str(excinfo.value)


def test_state_ignore_unknown_name_refused(spanning: Path) -> None:
    """An entry naming no column of the source -> `SourceColumnUnresolved`
    naming the table and the entry."""
    assert _refusal(spanning, _couriers(("prop__nope",))) == (
        SourceColumnUnresolved,
        "table 'couriers': 'prop__nope' not a column of its source",
    )


def test_state_ignore_opt_in_column_refused(spanning: Path) -> None:
    """`ignore: [origin]` (a real, addressable column outside the default
    projection) -> `SourceColumnUnresolved`: ignore removes default columns."""
    assert _refusal(spanning, _couriers(("origin",))) == (
        SourceColumnUnresolved,
        "table 'couriers': 'origin' is not among this table's default"
        " columns; ignore removes default columns",
    )


def test_state_ignore_identity_surface_refused(spanning: Path) -> None:
    """The elected identity surface (`record_id`, no election) ->
    `SourceColumnNotAddressable`."""
    assert _refusal(spanning, _couriers(("record_id",))) == (
        SourceColumnNotAddressable,
        "table 'couriers': 'record_id' is this table's elected identity"
        " surface; identity is election-governed, not selection-governed",
    )


def test_state_ignore_mechanism_column_refused(spanning: Path) -> None:
    """`fork_path` -> `SourceColumnNotAddressable`."""
    assert _refusal(spanning, _couriers(("fork_path",))) == (
        SourceColumnNotAddressable,
        "table 'couriers': 'fork_path' is not addressable here (a mechanism column)",
    )


def test_state_ignore_slice_only_refused(spanning: Path) -> None:
    """The `slice_only` `prop__capacity__retiring` -> `SourceSliceOnlyRead`
    naming the table and the column."""
    assert _refusal(spanning, _couriers(("prop__capacity__retiring",))) == (
        SourceSliceOnlyRead,
        "table 'couriers': column 'prop__capacity__retiring' reads"
        " 'records__courier.prop__capacity__retiring' which is temporal_class:"
        " slice_only; its value is known only at the emit's slice and cannot be"
        " presented as an as-of value",
    )


def test_state_ignore_slice_only_siblings_kind_column_refused(
    tmp_path: Path,
) -> None:
    """`ignore: [ref_kind__rebooked_to]` beside its slice_only
    `prop__rebooked_to` -> `SourceSliceOnlyRead` naming both."""
    decl = SourceTableDecl(
        name="bookings", kind=REBOOKING_KIND, ignore=("ref_kind__rebooked_to",)
    )
    assert _refusal(build_slice_only_kind_column_emit(tmp_path), decl) == (
        SourceSliceOnlyRead,
        "table 'bookings': column 'ref_kind__rebooked_to' reads"
        f" 'records__{REBOOKING_KIND}.prop__rebooked_to' which is"
        " temporal_class: slice_only; its value is known only at the emit's"
        " slice and cannot be presented as an as-of value",
    )


def test_rename_key_on_ignored_column_refused(spanning: Path) -> None:
    """A `rename` keyed on an ignored column fails as one outside `columns`
    does."""
    decl = SourceTableDecl(
        name="couriers",
        kind="courier",
        ignore=("prop__name",),
        rename={"prop__name": "courier_name"},
    )
    assert _refusal(spanning, decl) == (
        SourceColumnUnresolved,
        "table 'couriers': 'prop__name' is not among this table's projected columns",
    )


# ---------------------------------------------------------------------------
# Junction tables
# ---------------------------------------------------------------------------


def _holders(ignore: tuple[str, ...] | None) -> SourceTableDecl:
    """A `holders` junction over `courier.capacity__holders` ignoring
    `ignore`."""
    return SourceTableDecl(name="holders", membership=_HOLDERS_REF, ignore=ignore)


def test_junction_ignore_removes_named_columns(spanning: Path) -> None:
    """`ignore: [join_index]` on a junction drops `join_index` only."""
    default = _plan_table(spanning, _holders(None)).columns
    assert "join_index" in {src for src, _out in default}

    columns = _plan_table(spanning, _holders(("join_index",))).columns

    assert columns == tuple(pair for pair in default if pair[0] != "join_index")


def test_junction_ignore_owner_column_refused(spanning: Path) -> None:
    """`ignore: [record_id]` (the owner column) -> `SourceColumnNotAddressable`."""
    error, message = _refusal(spanning, _holders(("record_id",)))
    assert error is SourceColumnNotAddressable
    assert message.startswith("table 'holders': 'record_id'")


def test_junction_ignore_unknown_name_refused(spanning: Path) -> None:
    """A junction entry naming no column of the membership table ->
    `SourceColumnUnresolved`."""
    assert _refusal(spanning, _holders(("nope",))) == (
        SourceColumnUnresolved,
        "table 'holders': 'nope' not a column of its source",
    )


def test_junction_ignore_fork_path_refused(spanning: Path) -> None:
    """`ignore: [fork_path]` on a junction -> `SourceColumnNotAddressable`."""
    assert _refusal(spanning, _holders(("fork_path",))) == (
        SourceColumnNotAddressable,
        "table 'holders': 'fork_path' is not addressable here (a mechanism column)",
    )


# ---------------------------------------------------------------------------
# The export: the unignored export less the ignored column
# ---------------------------------------------------------------------------


def _full_config(courier_ignore: tuple[str, ...] | None) -> ExportConfig:
    """Every spanning type's state table, `engine__decision`, the holders
    junction and a `versions` log, the `courier` table ignoring
    `courier_ignore`."""
    types = ("courier", "customer", "depot", "order", "parcel")
    return source_config(
        *(
            SourceTableDecl(
                name=kind,
                kind=kind,
                ignore=courier_ignore if kind == "courier" else None,
            )
            for kind in types
        ),
        SourceTableDecl(name="decisions", kind="engine__decision"),
        _holders(None),
        events=SourceEventsDecl(
            name="versions",
            sources=tuple(SourceEventSourceDecl(kind=kind) for kind in types),
        ),
    )


def _export_csv(emit_dir: Path, config: ExportConfig, out: Path) -> dict[str, bytes]:
    """Export `config` to CSV under `out` (created); file stem -> bytes."""
    out.mkdir()
    with open_emit(emit_dir) as emit:
        export_source(
            emit, config, out, "csv", resolved_anchor(emit), discard_notice_sink, None
        )
    return {path.stem: path.read_bytes() for path in sorted(out.glob("*.csv"))}


def _csv_rows(content: bytes) -> list[dict[str, str]]:
    """A CSV's rows, keyed by header."""
    return list(csv.DictReader(content.decode("utf-8").splitlines()))


def test_ignore_export_matches_unignored_less_the_column(
    spanning: Path, tmp_path: Path
) -> None:
    """With and without `ignore: [prop__capacity__queue]` on `courier`: every
    other table byte-identical; `courier` identical but for the missing
    `capacity__queue` column."""
    plain = _export_csv(spanning, _full_config(None), tmp_path / "plain")
    ignoring = _export_csv(
        spanning, _full_config(("prop__capacity__queue",)), tmp_path / "ignoring"
    )

    assert set(ignoring) == set(plain)
    for name, content in plain.items():
        if name != "courier":
            assert ignoring[name] == content, name
    plain_rows = _csv_rows(plain["courier"])
    ignoring_rows = _csv_rows(ignoring["courier"])
    assert [row["capacity__queue"] for row in plain_rows] == ["q01", "q02"]
    assert list(ignoring_rows[0]) == [
        column for column in plain_rows[0] if column != "capacity__queue"
    ]
    assert ignoring_rows == [
        {column: value for column, value in row.items() if column != "capacity__queue"}
        for row in plain_rows
    ]

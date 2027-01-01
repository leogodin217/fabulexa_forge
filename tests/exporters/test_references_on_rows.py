"""Every reference entry a manifest states holds on the exported rows.

Claim 13: the dimensional and source `init` proposals and a bare base config
over each conformant fixture emit, and every export recipe, are exported to
DuckDB in full, window by window under `--next`, and as a range from inside
the tape; `_support.reference_rows` then joins each entry on the rows of each
delivery. Claim 14: a range marks the keys into a table it delivers in part,
and nothing else changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import duckdb
import pytest
import yaml
from _support.capacity_origin_worlds import (
    write_gated_world,
    write_rate_per_world,
    write_shared_queue_world,
)
from _support.driver_zone_world import write_driver_zone_world
from _support.evidence_world import write_evidence_emit
from _support.fanout_emit import write_fanout_emit
from _support.nhs_pathway_world import write_nhs_pathway_world
from _support.notices import discard_notice_sink
from _support.predicate_emit import write_predicate_emit
from _support.reference_rows import ReferenceRows, check_reference_rows
from _support.role_split import write_role_split_emit
from _support.slice_emit import slice_emit
from _support.spanning import (
    write_spanning,
    write_spanning_presentation,
    write_spanning_presentation_typed,
    write_spanning_rejoin,
)
from _support.typed_world import write_typed_pairs_emit
from _support.ward_world import write_ward_emit
from pydantic import ValidationError
from recipes._harness import (
    WORLD_BUILDERS,
    RecipeFolder,
    discover_recipes,
    load_expectation,
)

from exporters.base._base_emits import build_any_kind_reference_emit
from exporters.dimensional._scd2_emits import write_any_kind_same_id_emit
from exporters.source._source_emits import (
    build_declared_targets_emit,
    build_kind_change_emit,
    build_source_election_emit,
    build_tracked_reference_emit,
    build_windowed_source_test_emit,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.exporters.companion.artifacts import companion_artifact_paths
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.dimensional.init import generate_init_config
from fabulexa_forge.exporters.query_spec import ColumnReference
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.init import generate_source_init_config
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.incremental.driver import export_incremental_next, export_window
from fabulexa_forge.incremental.windows import Window, parse_range
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.supplements import ResolvedSupplement
    from fabulexa_forge.reader.emit import Emit

Mode = Literal["dimensional", "source", "base"]
Form = Literal["full", "next", "range"]

MODES: tuple[Mode, ...] = ("dimensional", "source", "base")
FORMS: tuple[Form, ...] = ("full", "next", "range")

_DAY = timedelta(days=1) // timedelta(microseconds=1) * 1000

# ---------------------------------------------------------------------------
# The emits and the configs
# ---------------------------------------------------------------------------

EMITS: dict[str, Callable[[Path], object]] = {
    "spanning": partial(write_spanning, defect=None),
    "spanning-rejoin": write_spanning_rejoin,
    "spanning-presentation": partial(
        write_spanning_presentation,
        customer_start=1001,
        courier_prefix="CR-",
        courier_width=2,
        courier_start=1,
    ),
    "spanning-uuid": partial(write_spanning_presentation_typed, customer_type="UUID"),
    "gated": write_gated_world,
    "rate-per": write_rate_per_world,
    "shared-queue": write_shared_queue_world,
    "driver-zone": write_driver_zone_world,
    "evidence": write_evidence_emit,
    "fanout": write_fanout_emit,
    "nhs-pathway": write_nhs_pathway_world,
    "predicate": write_predicate_emit,
    "role-split": write_role_split_emit,
    "typed-pairs": write_typed_pairs_emit,
    "ward": write_ward_emit,
    "source-windowed": build_windowed_source_test_emit,
    "source-targets": build_declared_targets_emit,
    "source-kind-change": build_kind_change_emit,
    "source-tracked": build_tracked_reference_emit,
    "source-election": build_source_election_emit,
    "base-any-kind": build_any_kind_reference_emit,
    "same-id": write_any_kind_same_id_emit,
    **WORLD_BUILDERS,
}
"""The conformant fixture emits: the shared worlds, the two recipe worlds and
the per-mode emits that declare references."""

_TAPE_ENDS = {"predicate": 1}
"""The emits written with `slice_at: 0`, sliced here at a position past their
data: a drip ends at the slice."""

_RECIPES_ROOT = Path(__file__).parents[2] / "examples" / "recipes"
_RECIPES: list[RecipeFolder] = [
    recipe
    for folder in (_RECIPES_ROOT, _RECIPES_ROOT / "source", _RECIPES_ROOT / "base")
    for recipe in discover_recipes(folder)
]

NOT_DRIPPED = {
    "base-slice-at": "base.slice_at and incremental are mutually exclusive",
}
"""The recipes `--next` refuses, each with the reason it gives."""

FORWARD_REFERENCES = {"base-any-kind"}
"""The emits no drip is expected to hold on: a row names a record created days
after it (`build_any_kind_reference_emit`'s q03), which no clean bundle does
(`docs/architecture/key-election.md`) and `validate` does not see."""


@dataclass(frozen=True)
class Case:
    """One config over one emit: a recipe, or `mode`'s proposal (base: the
    bare config) when `recipe` is None."""

    emit: str
    mode: Mode
    recipe: RecipeFolder | None

    def __str__(self) -> str:
        if self.recipe is not None:
            return f"recipe-{self.recipe.name}"
        return f"{self.mode}-{self.emit}"


def _recipe_case(recipe: RecipeFolder) -> Case:
    """The recipe over its own world."""
    document = yaml.safe_load(recipe.config_path.read_text(encoding="utf-8"))
    world = load_expectation(recipe.expect_path).world
    return Case(emit=world, mode=document["mode"], recipe=recipe)


CASES = [Case(emit, mode, None) for emit in EMITS for mode in MODES] + [
    _recipe_case(recipe) for recipe in _RECIPES
]


def _forms(case: Case) -> tuple[Form, ...]:
    """The forms `case` is delivered in."""
    if case.emit in FORWARD_REFERENCES or (
        case.recipe is not None and case.recipe.name in NOT_DRIPPED
    ):
        return ("full", "range")
    return FORMS


# ---------------------------------------------------------------------------
# Exporting
# ---------------------------------------------------------------------------


def _config_document(case: Case, emit: Emit) -> dict[str, Any]:
    """The config of `case` as an author holds it, parsed from YAML."""
    if case.recipe is not None:
        text = case.recipe.config_path.read_text(encoding="utf-8")
    elif case.mode == "dimensional":
        text = generate_init_config(emit, discard_notice_sink)
    elif case.mode == "source":
        text = generate_source_init_config(emit, discard_notice_sink)
    else:
        text = 'title: "Every record"\nmode: base\n'
    document: dict[str, Any] = yaml.safe_load(text)
    return document


def _clock(
    case: Case, config: ExportConfig, emit: Emit, end: int
) -> tuple[EffectiveAnchor | None, dict[str, object]]:
    """The anchor and the cadence that cut the tape `[0, end]` into several
    windows.

    A recipe, or a tape of days, keeps the emit's anchor. A shorter tape is
    rebased so that a midnight falls in its middle. One too short for that
    (nanoseconds) runs unanchored; source requires an anchor, so there it has
    one window.
    """
    runtime = emit.sidecar.runtime()
    base_date = None
    if case.recipe is None and end < _DAY:
        if end // 2 >= 1000:
            base_date = datetime(2024, 1, 2) - timedelta(microseconds=end // 2000)
        elif case.mode != "source":
            runtime = None
    if runtime is None and case.mode == "source":
        base_date = datetime(2024, 1, 1)
    zone = None if base_date is None else "UTC"
    anchor = resolve_effective_anchor(runtime, config.rebase, base_date, zone)
    if anchor is None:
        return None, {"sim_period_ns": end // 3 + 1}
    return anchor, {"period": "day" if end < 7 * _DAY else "week"}


def _export_full(
    emit: Emit,
    config: ExportConfig,
    out: Path,
    anchor: EffectiveAnchor | None,
    supplements: Sequence[ResolvedSupplement],
) -> None:
    """The one-shot export to the DuckDB file `out`."""
    exporters = {
        "dimensional": partial(export_dimensional, supplements=supplements),
        "source": export_source,
        "base": export_base,
    }
    exporters[config.mode](
        emit, config, out, "duckdb", anchor, discard_notice_sink, None
    )


class Deliveries:
    """Each (case, form) exported and checked once, the emits built on use."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._emits: dict[str, Path] = {}
        self._checks: dict[tuple[Case, Form], list[ReferenceRows]] = {}

    def emit_dir(self, name: str) -> Path:
        """The fixture emit `name`, sliced past its data where its own slice
        is 0."""
        if name not in self._emits:
            emit_dir = self._root / name
            emit_dir.mkdir()
            EMITS[name](emit_dir)
            if name in _TAPE_ENDS:
                emit_dir = slice_emit(
                    emit_dir, self._root / f"{name}-sliced", _TAPE_ENDS[name]
                )
            self._emits[name] = emit_dir
        return self._emits[name]

    def paths(self, case: Case, form: Form) -> tuple[Path, Path]:
        """The DuckDB file of a delivery and its manifest."""
        out = self._root / f"{case}-{form}.duckdb"
        return out, companion_artifact_paths(out, case.mode, "duckdb")[1]

    def check(self, case: Case, form: Form) -> list[ReferenceRows]:
        """The entries of `case` on the rows of `form`: one result, or under
        `next` one per window."""
        if (case, form) not in self._checks:
            self._checks[case, form] = self._deliver(case, form)
        return self._checks[case, form]

    def _deliver(self, case: Case, form: Form) -> list[ReferenceRows]:
        out, manifest = self.paths(case, form)
        with open_emit(self.emit_dir(case.emit)) as emit:
            document = _config_document(case, emit)
            config = ExportConfig.model_validate(document)
            supplements = (
                load_supplements(config, case.recipe.config_path.parent)
                if case.recipe is not None
                else ()
            )
            (branch,) = emit.sidecar.branches()
            end = branch.slice_at
            anchor, cadence = _clock(case, config, emit, end)
            if form == "full":
                _export_full(emit, config, out, anchor, supplements)
                return [check_reference_rows(out, manifest)]
            if form == "range":
                export_window(
                    emit,
                    config,
                    out,
                    "duckdb",
                    anchor,
                    Window(None, end // 3, 2 * end // 3 + 1, "r_middle"),
                    None,
                    discard_notice_sink,
                    None,
                    supplements,
                )
                return [check_reference_rows(out, manifest)]
            dripped = ExportConfig.model_validate({**document, "incremental": cadence})
            checks = []
            while (
                export_incremental_next(
                    emit,
                    dripped,
                    out,
                    "duckdb",
                    anchor,
                    discard_notice_sink,
                    None,
                    supplements=supplements,
                ).status
                == "emitted"
            ):
                checks.append(check_reference_rows(out, manifest))
            return checks


@pytest.fixture(scope="module")
def deliveries(tmp_path_factory: pytest.TempPathFactory) -> Deliveries:
    """The module's exports, each made once."""
    return Deliveries(tmp_path_factory.mktemp("deliveries"))


# ---------------------------------------------------------------------------
# Claim 13: the entries hold on the rows
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "form"),
    [
        pytest.param(case, form, id=f"{case}-{form}")
        for case in CASES
        for form in _forms(case)
    ],
)
def test_every_entry_holds_on_the_exported_rows(
    deliveries: Deliveries, case: Case, form: Form
) -> None:
    """No entry the manifest states without `partial` has an orphan value."""
    checks = deliveries.check(case, form)
    assert checks
    assert [check.broken for check in checks] == [()] * len(checks)


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("mode", MODES)
def test_every_mode_contributes_entries(
    deliveries: Deliveries, mode: Mode, form: Form
) -> None:
    """Entries of the mode were compared on values in the form; a drip's, in a
    window after its first."""
    skip = 1 if form == "next" else 0
    assert any(
        check.checked
        for case in CASES
        if case.mode == mode and form in _forms(case)
        for check in deliveries.check(case, form)[skip:]
    )


@pytest.mark.parametrize("name", NOT_DRIPPED)
def test_a_listed_recipe_is_refused_under_next(name: str) -> None:
    """The recipe's config and a cadence are refused together, for the listed
    reason."""
    (recipe,) = [recipe for recipe in _RECIPES if recipe.name == name]
    document = yaml.safe_load(recipe.config_path.read_text(encoding="utf-8"))
    ExportConfig.model_validate(document)
    with pytest.raises(ValidationError, match=NOT_DRIPPED[name]):
        ExportConfig.model_validate({**document, "incremental": {"period": "day"}})


@pytest.mark.parametrize("name", sorted(FORWARD_REFERENCES))
def test_a_listed_forward_reference_has_no_row_yet(
    deliveries: Deliveries, name: str
) -> None:
    """The listed emit's first window holds a value whose record is not
    created, and its last window holds it."""
    first, *_, last = deliveries.check(Case(name, "source", None), "next")
    assert first.broken
    assert not last.broken


# ---------------------------------------------------------------------------
# The check itself
# ---------------------------------------------------------------------------


def _entry(
    table: str,
    column: str | None,
    when: dict[str, str] | None = None,
    *,
    is_partial: bool = False,
) -> dict[str, object]:
    """One `references` entry as the manifest writes it."""
    return {"table": table, "column": column, "when": when, "partial": is_partial}


def _check_planted(tmp_path: Path, entry: dict[str, object]) -> ReferenceRows:
    """`entry` on `visits.who`, over patients 1 and 2 (INTEGER ids) and staff
    7. The visits name patients 1 and 2, staff 7 and nobody, as text."""
    dataset = tmp_path / "planted.duckdb"
    with duckdb.connect(str(dataset)) as conn:
        conn.execute("CREATE TABLE patients AS FROM (VALUES (1), (2)) t(id)")
        conn.execute("CREATE TABLE staff AS FROM (VALUES (7)) t(id)")
        conn.execute(
            "CREATE TABLE visits AS FROM (VALUES ('1', 'patient'), ('2', 'patient'),"
            " ('7', 'staff'), (NULL, 'nobody')) t(who, who_type)"
        )
    manifest = tmp_path / "manifest.json"
    column = {"name": "who", "references": [entry]}
    document = {
        "anchor": None,
        "tables": [{"name": "visits", "columns": [column]}],
    }
    manifest.write_text(json.dumps(document), encoding="utf-8")
    return check_reference_rows(dataset, manifest)


_PATIENT = {"column": "who_type", "value": "patient"}


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (_entry("patients", "id", _PATIENT), (1, 0, 0, 0)),
        (
            _entry("patients", "id", {"column": "who_type", "value": "nobody"}),
            (0, 1, 0, 0),
        ),
        (_entry("staff", "id", is_partial=True), (0, 0, 1, 0)),
        (_entry("staff", None), (0, 0, 0, 1)),
    ],
    ids=["when", "no-value", "partial", "no-column"],
)
def test_check_counts_an_entry_that_holds_or_is_skipped(
    tmp_path: Path, entry: dict[str, object], expected: tuple[int, int, int, int]
) -> None:
    """`when` limits the rows, NULLs are ignored, text compares with a number,
    and a partial or keyless entry is counted without being compared."""
    rows = _check_planted(tmp_path, entry)
    assert (rows.checked, rows.empty, rows.partial, rows.unkeyed) == expected
    assert rows.broken == ()


@pytest.mark.parametrize(
    ("entry", "complaint"),
    [
        (_entry("staff", "id", _PATIENT), "2 of 2 have no row"),
        (_entry("patients", "id"), "1 of 3 have no row"),
        (_entry("wards", "id"), "the dataset has no ['wards.id']"),
        (_entry("patients", "code"), "the dataset has no ['patients.code']"),
        (
            _entry("patients", "id", {"column": "kind", "value": "patient"}),
            "the dataset has no ['visits.kind']",
        ),
    ],
    ids=["wrong-table", "no-when", "absent-table", "absent-column", "absent-when"],
)
def test_check_fails_a_planted_entry(
    tmp_path: Path, entry: dict[str, object], complaint: str
) -> None:
    """A wrong target, a missing condition and an absent name are broken."""
    (broken,) = _check_planted(tmp_path, entry).broken
    assert broken.startswith("visits.who -> ")
    assert broken.endswith(complaint)


@pytest.mark.parametrize("mode", MODES)
def test_check_fails_a_wrong_target_in_a_real_manifest(
    deliveries: Deliveries, mode: Mode, tmp_path: Path
) -> None:
    """One entry of a holding export, pointed at another column of its target
    table, is the one broken entry."""
    case = Case("spanning", mode, None)
    (check,) = deliveries.check(case, "full")
    assert check.broken == ()
    dataset, manifest = deliveries.paths(case, "full")
    document = json.loads(manifest.read_text(encoding="utf-8"))
    columns = {t["name"]: [c["name"] for c in t["columns"]] for t in document["tables"]}
    entry = next(
        reference
        for table in document["tables"]
        for column in table["columns"]
        for reference in column["references"] or ()
        if len(columns[reference["table"]]) > 1
    )
    entry["column"] = next(c for c in columns[entry["table"]] if c != entry["column"])
    planted = tmp_path / "manifest.json"
    planted.write_text(json.dumps(document), encoding="utf-8")
    (broken,) = check_reference_rows(dataset, planted).broken
    assert f"'column': '{entry['column']}'" in broken


# ---------------------------------------------------------------------------
# Claim 14: what a range marks
# ---------------------------------------------------------------------------

_RANGE_DIMENSIONAL = """
title: "Parcel shop: data warehouse"
mode: dimensional
date_dimension: {from: "2024-01-01", to: "2024-12-31"}
dimensional:
  tables:
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
        - name: courier_key
          fk: {to: dim_courier, via: reference, path: [prop__courier]}
        - name: created_key
          date_ref: {source: created_sim_time}
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
    - name: dim_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
"""

_RANGE_SOURCE = """
title: "Parcel shop: application database"
mode: source
source:
  tables:
    - {name: customers, kind: customer}
    - {name: retail_customers, kind: customer, where: {prop__segment: retail}}
    - {name: orders, kind: order}
  events:
    name: change_log
    sources:
      - {kind: customer}
      - {kind: order}
"""

_RANGE_BASE = """
title: "Parcel shop: every record but couriers, parcels, decisions"
mode: base
base:
  exclude: [courier, parcel, engine__decision]
"""

_HEAD_CUSTOMER = {"column": "ref_kind__head", "value": "customer"}
_HEAD_ORDER = {"column": "ref_kind__head", "value": "order"}

_FULL_ENTRIES: dict[Mode, dict[str, list[dict[str, object]]]] = {
    "dimensional": {
        "fact_order.customer_key": [_entry("dim_customer", "customer_id")],
        "fact_order.courier_key": [_entry("dim_courier", "courier_id")],
        "fact_order.created_key": [_entry("dim_date", "date_key")],
    },
    "source": {
        "orders.customer": [
            _entry("customers", "id"),
            _entry("retail_customers", "id", is_partial=True),
        ],
        "change_log.item_id": [
            _entry("customers", "id", {"column": "item_type", "value": "customer"}),
            _entry("orders", "id", {"column": "item_type", "value": "order"}),
        ],
    },
    "base": {
        "order.prop__customer": [_entry("customer", "id")],
        "order.customer_key": [_entry("customer", "customer_key")],
        "engine__queue.prop__head": [
            _entry("customer", "id", _HEAD_CUSTOMER),
            _entry("order", "id", _HEAD_ORDER),
        ],
        "engine__queue.head_key": [
            _entry("customer", "customer_key", _HEAD_CUSTOMER),
            _entry("order", "order_key", _HEAD_ORDER),
        ],
    },
}
"""The entries of a full export and of a drip, by hand."""

_RANGE_ENTRIES = {
    **_FULL_ENTRIES,
    "dimensional": {
        **_FULL_ENTRIES["dimensional"],
        "fact_order.customer_key": [
            _entry("dim_customer", "customer_id", is_partial=True)
        ],
    },
}
"""The entries of a range, by hand: the key into the dimension with history is
`partial`, all else as in full."""

_RANGE_CONFIGS: dict[Mode, str] = {
    "dimensional": _RANGE_DIMENSIONAL,
    "source": _RANGE_SOURCE,
    "base": _RANGE_BASE,
}


def _stated(emit: Emit, mode: Mode, out: Path, form: Form) -> dict[str, Any]:
    """`table.column` -> the entries stated by `form`'s manifest, the columns
    that reference nothing left out."""
    document = yaml.safe_load(_RANGE_CONFIGS[mode])
    if form == "next":
        document["incremental"] = {"period": "day"}
    config = ExportConfig.model_validate(document)
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    if form == "full":
        _export_full(emit, config, out, anchor, ())
    elif form == "next":
        export_incremental_next(
            emit,
            config,
            out,
            "duckdb",
            anchor,
            discard_notice_sink,
            None,
            supplements=(),
        )
    else:
        window = parse_range("2024-01-01", "2024-01-02", anchor)
        export_window(
            emit,
            config,
            out,
            "duckdb",
            anchor,
            window,
            None,
            discard_notice_sink,
            None,
            (),
        )
    manifest = companion_artifact_paths(out, mode, "duckdb")[1]
    return {
        f"{table['name']}.{column['name']}": column["references"]
        for table in json.loads(manifest.read_text(encoding="utf-8"))["tables"]
        for column in table["columns"]
        if column["references"] is not None
    }


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("mode", MODES)
def test_only_a_range_marks_the_keys_into_a_dimension_with_history(
    deliveries: Deliveries, mode: Mode, form: Form, tmp_path: Path
) -> None:
    """In a range the `fk` into the type-2 dimension is `partial`; the `fk`
    into the type-1 dimension, the calendar key and every source and base
    entry read as in a full export; `--next` marks nothing."""
    expected = _RANGE_ENTRIES if form == "range" else _FULL_ENTRIES
    with open_emit(deliveries.emit_dir("spanning")) as emit:
        assert _stated(emit, mode, tmp_path / "out.duckdb", form) == expected[mode]


@pytest.mark.parametrize(
    ("closing_columns", "write_mode"),
    [
        ([], "append"),
        ([{"name": "valid_to", "derived": {"scd_window": "valid_to"}}], "upsert"),
    ],
    ids=["append", "upsert"],
)
def test_a_range_marks_the_key_into_a_dimension_it_appends_or_upserts(
    deliveries: Deliveries,
    closing_columns: list[dict[str, object]],
    write_mode: str,
    tmp_path: Path,
) -> None:
    """A type-2 dimension whose columns never change on a delivered row is
    appended; one with `valid_to`, which a later version closes, is upserted.
    The `fk` into either is `partial`."""
    document = yaml.safe_load(_RANGE_DIMENSIONAL)
    dimension = next(
        table
        for table in document["dimensional"]["tables"]
        if table["name"] == "dim_customer"
    )
    dimension["columns"] += closing_columns
    # k01's two versions start 40 ns apart, at one printed `valid_from`; an
    # upsert needs a key that tells them apart.
    dimension["key"] = ["customer_id", "loyalty", "valid_from"]
    config = ExportConfig.model_validate(document)
    with open_emit(deliveries.emit_dir("spanning")) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export = export_window(
            emit,
            config,
            tmp_path / "out.duckdb",
            "duckdb",
            anchor,
            parse_range("2024-01-01", "2024-01-02", anchor),
            None,
            discard_notice_sink,
            None,
            (),
        )

    tables = {table.name: table for table in export.report.tables}
    assert tables["dim_customer"].write_mode == write_mode
    assert tables["fact_order"].references["customer_key"] == (
        ColumnReference("dim_customer", "customer_id", None, True),
    )

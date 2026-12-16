"""Base's rendering of unresolved references (design doc
`docs/architecture/key-election.md` § Rendering a reference;
the S5 design's Claims 4, 5, 6 and 8's base parts).

The main bundle is the presentation variant (`customer` BIGINT 1001/1002,
`courier` VARCHAR CR-01/CR-02) after one corrupt run, seed 1: customer k02
and courier r02 deleted, `order.customer` and `order.courier` dangled. The
seed lands both dangles on o01 (`__dangling__0`, index -1), leaving o02 naming
the deleted k02 and o03 the deleted r02. Each case reads base at the tape's
end (cell sites), at `slice_at: 50` and in an incremental window ending at 51
(translated sites, before the fixture's tail at 60-100).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.base_export import export_base_table
from _support.corrupt_runs import (
    add_orphan_keys,
    dangle_order_reference,
    delete_record,
    presentation_dir,
    run_corrupt,
)
from _support.spanning import (
    CONFLICTING_K01_ROW,
    write_spanning,
    write_spanning_presentation_typed,
)

from fabulexa_forge.incremental.windows import Window

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

#: The seed whose dangles land on o01 (see the module docstring).
_SEED = 1

#: Before the spanning fixture's tail (history at 60; slice_at 100).
_SLICE_AT = 50

#: The window whose end horizon matches `slice_at: 50`'s.
_WINDOW = Window(index=0, start_ns=0, end_ns=_SLICE_AT + 1, label="w0")

#: Each horizon: its id, the config's `base` section, and the window.
_HORIZONS = (
    pytest.param({}, None, id="tape_end"),
    pytest.param({"slice_at": _SLICE_AT}, None, id="slice_at"),
    pytest.param({}, _WINDOW, id="window"),
)

#: A presentation_id election on both presentation kinds.
_PRESENTATION = {"customer": "presentation_id", "courier": "presentation_id"}


def _config(
    base: Mapping[str, object], keys: Mapping[str, str] | None = None
) -> dict[str, object]:
    """A base export config with `base` as its section (omitted when empty,
    as an author writes a bare current-state dump) and `keys` elected."""
    config: dict[str, object] = {"title": "Test export", "mode": "base"}
    if base:
        config["base"] = dict(base)
    if keys is not None:
        config["keys"] = dict(keys)
    return config


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The main bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("marked")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            delete_record("records__customer", "k02"),
            delete_record("records__courier", "r02"),
            dangle_order_reference("prop__customer"),
            dangle_order_reference("prop__courier"),
        ],
        work / "out",
        _SEED,
    )


@pytest.mark.parametrize(("base", "window"), _HORIZONS)
def test_dangle_renders_sentinel_and_recorded_index(
    marked: Path, base: dict[str, object], window: Window | None
) -> None:
    """Claim 4: o01's dangled `customer` renders the sentinel under the
    default `record_id` surface and -1 (the recorded index the `ref_index__`
    cell holds) as `customer_key`, at every horizon; no notice."""
    table = export_base_table(marked, _config(base), "order", window)

    assert table.column("prop__customer")["o01"] == "__dangling__0"
    assert table.column("customer_key")["o01"] == -1
    assert table.unrenderable == []


@pytest.mark.parametrize(("base", "window"), _HORIZONS)
def test_deleted_target_renders_its_old_keys(
    marked: Path, base: dict[str, object], window: Window | None
) -> None:
    """Claim 5: o02 names the deleted k02 and o03 the deleted r02. Under
    `record_id` the ids render; `customer_key` is k02's old index 1; under a
    `presentation_id` election `prop__customer` is k02's recorded 1002 and
    `prop__courier` r02's 'CR-02' (step 3, the recorded orphan key), at every
    horizon; no notice."""
    plain = export_base_table(marked, _config(base), "order", window)
    elected = export_base_table(marked, _config(base, _PRESENTATION), "order", window)

    assert plain.column("prop__customer")["o02"] == "k02"
    assert plain.column("prop__courier")["o03"] == "r02"
    assert plain.column("customer_key")["o02"] == 1
    assert plain.column("courier_key")["o03"] == 1
    assert elected.column("prop__customer")["o02"] == 1002
    assert elected.column("prop__courier")["o03"] == "CR-02"
    assert plain.unrenderable == elected.unrenderable == []


@pytest.mark.parametrize(("base", "window"), _HORIZONS[:2])
def test_dangle_renders_minted_presentation_keys(
    marked: Path, base: dict[str, object], window: Window | None
) -> None:
    """Claim 6: under a `presentation_id` election, o01's dangles render the
    minted keys: -1 in the BIGINT `prop__customer`, '__dangling__0' in the
    VARCHAR `prop__courier`, at the tape's end and at `slice_at`; no
    notice."""
    table = export_base_table(marked, _config(base, _PRESENTATION), "order", window)

    assert table.types["prop__customer"] == "BIGINT"
    assert table.types["prop__courier"] == "VARCHAR"
    assert table.column("prop__customer")["o01"] == -1
    assert table.column("prop__courier")["o01"] == "__dangling__0"
    assert table.unrenderable == []


@pytest.mark.nonconformant_emit(
    checks={"C6", "C10", "C17"},
    reason="k02's row is deleted as a corrupt run deletes it: its history, its"
    " waiter and the references naming it stay",
)
def test_uuid_deleted_target_renders_its_uuid_key(tmp_path: Path) -> None:
    """O2.3 in an export: on the UUID variant with k02 deleted, under a
    `presentation_id` election on customer, o02's `prop__customer` renders
    k02's recorded UUID key and the column is typed UUID (the one cast rule).

    Built on the UUID source hand-marked with a corrupt run's recorded orphan
    keys and k02's row deleted by hand: a corrupt run rewrites a UUID
    `presentation_id` column to VARCHAR (a pre-existing finding on fc183a1,
    filed for control), so the run's own output cannot decide the UUID
    branch."""
    source = tmp_path / "source"
    source.mkdir()
    write_spanning_presentation_typed(source, "UUID")
    out = run_corrupt(
        source,
        [
            delete_record("records__customer", "k02"),
            dangle_order_reference("prop__customer"),
        ],
        tmp_path / "out",
        _SEED,
    )
    recorded = json.loads((out / "base.json").read_text(encoding="utf-8"))[
        "forge_corruption"
    ][-1]["orphan_keys"]
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    write_spanning_presentation_typed(bundle, "UUID")
    add_orphan_keys(bundle, 0, recorded)
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute("DELETE FROM records__customer WHERE record_id = 'k02'")
    sidecar = json.loads((bundle / "base.json").read_text(encoding="utf-8"))
    (customer,) = [t for t in sidecar["tables"] if t["name"] == "records__customer"]
    customer["rows"] -= 1
    (bundle / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")

    table = export_base_table(
        bundle, _config({}, {"customer": "presentation_id"}), "order"
    )

    assert table.types["prop__customer"] == "UUID"
    assert str(table.column("prop__customer")["o02"]) == (
        "00000000-0000-4000-8000-000000000002"
    )
    assert table.unrenderable == []


def test_target_created_after_slice_renders_its_own_index(tmp_path: Path) -> None:
    """Claim 8 (step 2): o01 (created 5) hand-pointed at k02 (created 15), a
    point-in-time dangle, renders k02's own index 1 and own presentation key
    1002 at `slice_at: 10`, a real key that joins no row at that horizon; no
    notice."""
    bundle = presentation_dir(tmp_path / "bundle")
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute(
            "UPDATE records__order SET prop__customer = 'k02',"
            " ref_index__customer = 1 WHERE record_id = 'o01'"
        )

    plain = export_base_table(bundle, _config({"slice_at": 10}), "order")
    elected = export_base_table(
        bundle, _config({"slice_at": 10}, {"customer": "presentation_id"}), "order"
    )

    assert plain.column("customer_key") == {"o01": 1}
    assert elected.column("prop__customer") == {"o01": 1002}
    assert plain.unrenderable == elected.unrenderable == []


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="o03 names k99, which no record holds: the unrecorded orphan",
)
def test_unrecorded_orphan_renders_null_with_one_notice(tmp_path: Path) -> None:
    """Claim 8 (first case): an unmarked bundle whose o03 names k99, which no
    record holds and no corrupt run recorded, renders `customer_key` NULL at
    `slice_at: 50` (BIGINT cannot hold the id) and draws exactly one
    `reference-unrenderable` notice naming the table, column and count 1."""
    bundle = presentation_dir(tmp_path / "bundle")
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        conn.execute(
            "UPDATE records__order SET prop__customer = 'k99' WHERE record_id = 'o03'"
        )

    table = export_base_table(bundle, _config({"slice_at": _SLICE_AT}), "order")

    assert table.column("customer_key")["o03"] is None
    assert table.column("prop__customer")["o03"] == "k99"
    assert [n.message for n in table.unrenderable] == [
        "table 'order' column 'customer_key': 1 reference(s) name no customer"
        " record and no corrupt run recorded a record_index key for them (or the"
        " row names no declared kind); the column's type BIGINT cannot hold the"
        " id, so they render NULL. Elect record_id for customer to render them"
        " verbatim"
    ]


def test_ubigint_dangle_renders_null_with_one_notice(tmp_path: Path) -> None:
    """Claim 8 (fourth case): on the UBIGINT variant the dangle records no
    presentation key (no UBIGINT value is absent by construction), so under a
    `presentation_id` election the dangled order's `prop__customer` renders
    NULL with exactly one notice; its `customer_key` is the cell's -1."""
    source = tmp_path / "source"
    source.mkdir()
    write_spanning_presentation_typed(source, "UBIGINT")
    bundle = run_corrupt(
        source,
        [
            delete_record("records__customer", "k02"),
            dangle_order_reference("prop__customer"),
        ],
        tmp_path / "out",
        _SEED,
    )

    table = export_base_table(
        bundle, _config({}, {"customer": "presentation_id"}), "order"
    )

    assert table.types["prop__customer"] == "UBIGINT"
    assert table.column("prop__customer") == {"o01": 1001, "o02": 1002, "o03": None}
    assert table.column("customer_key")["o03"] == -1
    assert [n.message.split(":", 1)[0] for n in table.unrenderable] == [
        "table 'order' column 'prop__customer'"
    ]
    assert " 1 reference(s) " in table.unrenderable[0].message


@pytest.mark.parametrize(("base", "window"), _HORIZONS[:2])
def test_self_key_reads_each_copys_own_cell(
    tmp_path: Path, base: dict[str, object], window: Window | None
) -> None:
    """Self key (spec decision 9): `CONFLICTING_K01_ROW` gives k01 two rows,
    indexes 0 and 7; the customer table carries two k01 rows with
    `customer_key` 0 and 7, each copy's own cell, where joining the
    record-index relation back on `record_id` fanned them into four (the
    doc's § Mechanism 4: no join multiplies a row)."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    write_spanning(bundle, CONFLICTING_K01_ROW)

    table = export_base_table(bundle, _config(base), "customer", window)

    k01 = [row["customer_key"] for row in table.rows if row["id"] == "k01"]
    assert len(k01) == 2
    assert set(k01) == {0, 7}
    assert len(table.rows) == 3


def test_translated_site_renders_the_least_presentation_key(tmp_path: Path) -> None:
    """Translated least key (cut decision 3): a marked duplicate of k01 whose
    copy carries `presentation_id` 999, with the customer table excluded and
    customer electing `presentation_id`: each order naming k01 renders once,
    with k01's least key 999 (the doc's § Mechanism 4: a translated site
    renders the record's least key)."""
    bundle = run_corrupt(
        presentation_dir(tmp_path / "source"),
        [
            {
                "kind": "duplicate_rows",
                "target": {
                    "table": "records__customer",
                    "where": {"record_id": "k01"},
                    "columns": ["presentation_id"],
                },
                "amount": {"count": 1},
                "mutation": {"kind": "sentinel", "value": 999},
            }
        ],
        tmp_path / "out",
        _SEED,
    )

    table = export_base_table(
        bundle,
        _config({"exclude": ["customer"]}, {"customer": "presentation_id"}),
        "order",
    )

    assert [row["id"] for row in table.rows] == ["o01", "o03", "o02"]
    assert table.column("prop__customer") == {"o01": 999, "o03": 999, "o02": 1002}

"""Dimensional export of a bundle `corrupt` marked (Decision 25).

On a marked bundle (`base.json` carries `forge_corruption`) a column the
config names but the bundle lacks is one `column-absent-from-corrupted-bundle`
notice per (bundle table, column, config site) and is resolved: the output
column is omitted (with every column derived from it), a predicate over it
matches no row, a type-2 table it leaves unversioned keeps one version per
record, and a table whose key it takes is omitted with every fk into it. On
the same bundle with the marker removed every config raises exactly today's
error (claim 50); the former Binder-error sites raise a forge error naming
the table site and column. The marker is read only on
the branch where a name is absent.

Bundles come from `_corrupted_bundles` (real `corrupt` runs); one more, the
bed world with `membership__bed__capacity__holders.elem__claim` dropped, is
built here for the membership predicate sites. Today's error texts were
probed on the phase's start commit.
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest
import yaml
from _support.notices import RecordingNoticeSink, discard_notice_sink

from exporters._corrupted_bundles import (
    BED_DRIFTS,
    KEYED_ON_PAYLOAD,
    SPANNING_DRIFTS,
    build_bed_bundles,
    build_spanning_bundles,
    unmarked_copy,
    write_drifted_bundle,
)
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import ExportConfig, SchemaDrift, Target
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.dimensional.init import generate_init_config
from fabulexa_forge.exporters.dimensional.populations import (
    fk_destination_population_sql,
)
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    Notice,
)
from fabulexa_forge.reader.emit import open_emit

_RECIPES = Path(__file__).resolve().parents[3] / "examples" / "recipes"
"""The author-facing recipe tree."""

_NOTICE_TEXT = (
    "table '{table}': column '{column}' is named by {site} but is absent from"
    " this corrupted bundle (base.json carries forge_corruption: a corrupt run"
    " dropped or renamed it, or the config misspells it); {result}"
)
"""The spec's notice message, verbatim."""

_OMITTED = "omitted from the output"
_NO_ROW = "the predicate matches no row"

_CLAIM_DROPPED = "claim_dropped"
"""The bed world with the membership element column `elem__claim` dropped."""

_CLAIM_DRIFT = SchemaDrift(
    kind="schema_drift",
    target=Target(table="membership__bed__capacity__holders"),
    drop=["elem__claim"],
)

_HOLDERS = "membership__bed__capacity__holders"

_UNITS_ENTRY = "- {name: capacity__units, from: prop__capacity__units}"
"""A column entry `init` offers as a commented candidate."""

# ---------------------------------------------------------------------------
# Configs (each names a column one bundle lacks)
# ---------------------------------------------------------------------------

_RECORDS_WHERE_ON_VANISHED = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_named
      role: dim
      scd: type1
      source: {grain: records, kind: patient, where: {prop__name: Alice}}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: dob, from: prop__dob}
"""
"""A records `where` on `prop__name` (a sidecar-checked key today)."""

_RECORDS_WHERE_BINDER_SITE = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_listed
      role: dim
      scd: type1
      source: {grain: records, kind: patient, where: {origin_kind: listed}}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
"""
"""A records `where` key outside `prop__`/`ref_*`: no sidecar check today,
so an unmarked bundle reaches DuckDB."""

_MEMBERSHIP_WHERE = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: fact_inpatient_stay
      role: fact
      source:
        grain: membership
        kind: bed
        property: capacity__holders
        where: {elem__claim: inpatient}
      key: [bed_id, join_index]
      columns:
        - {name: bed_id, from: record_id}
        - {name: join_index, from: join_index}
        - {name: patient_id, from: member__subject__id}
"""
"""A membership `source.where` key (a Binder-error site on an unmarked
bundle)."""

_FK_WHERE = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_patient
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
    - name: dim_bed
      role: dim
      scd: type1
      source: {grain: records, kind: bed}
      key: [bed_id]
      columns:
        - {name: bed_id, from: record_id}
        - name: inpatient_fk
          fk:
            to: dim_patient
            via: membership
            property: capacity__holders
            where: {elem__claim: inpatient}
"""
"""A membership fk `where` key."""

_DERIVED_INPUTS = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_patient
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: dob, from: prop__dob}
        - name: name_label
          derived: {value_map: {from: prop__name, map: {Alice: A, Bob: B}}}
        - name: since_named
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {origin: listed}
              start_source: prop__name
              end_source: created_sim_time
              unit: hours
"""
"""A `value_map` `from` and an elapsed `start_source` on `prop__name`."""

_MISSPELT_FROM = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
        - {name: courier_name, from: prop__nmae}
"""
"""A misspelt `from` on the spanning fixture's courier."""

_WINDOWED_INVALID = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: _export_meta
      role: fact
      source: {grain: records, kind: courier}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
        - name: depot_fk
          fk: {to: dim_nope, via: reference, path: [depot]}
        - {name: courier_name, from: prop__name}
"""
"""A windowed fact refused by delivery classification (an fk into an
undeclared dim) and by validation (a reserved name), naming `prop__name`."""

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spanning_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture (`clean`) and each `SPANNING_DRIFTS` bundle."""
    root = tmp_path_factory.mktemp("spanning_bundles")
    return {"clean": root / "clean", **build_spanning_bundles(root)}


@pytest.fixture(scope="module")
def bed_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean bed world (`clean`), each `BED_DRIFTS` bundle, and the
    `elem__claim`-dropped bundle."""
    root = tmp_path_factory.mktemp("bed_bundles")
    bundles = {"clean": root / "clean", **build_bed_bundles(root)}
    bundles[_CLAIM_DROPPED] = write_drifted_bundle(
        bundles["clean"], _CLAIM_DRIFT, root / _CLAIM_DROPPED
    )
    return bundles


@pytest.fixture(scope="module")
def unmarked(
    spanning_bundles: dict[str, Path], bed_bundles: dict[str, Path]
) -> dict[str, Path]:
    """Bundle name -> its unmarked copy, for every drifted bundle."""
    marked = {**spanning_bundles, **bed_bundles}
    return {
        name: unmarked_copy(path) for name, path in marked.items() if name != "clean"
    }


@pytest.fixture(scope="module")
def spanning_proposal(
    spanning_bundles: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> ExportConfig:
    """The dimensional `init` proposal over the clean spanning fixture, its
    commented `capacity__units` candidates uncommented: `dim_courier` names a
    column one of the drifts drops."""
    text = _proposal_text(spanning_bundles["clean"])
    assert _UNITS_ENTRY in text
    return _load_proposal(
        text.replace(f"# {_UNITS_ENTRY}", _UNITS_ENTRY),
        tmp_path_factory.mktemp("proposal"),
    )


@pytest.fixture(scope="module")
def bed_proposal(
    bed_bundles: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> ExportConfig:
    """The dimensional `init` proposal over the clean bed world."""
    return _proposal(bed_bundles["clean"], tmp_path_factory.mktemp("proposal"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _proposal(emit_dir: Path, work: Path) -> ExportConfig:
    """The dimensional `init` proposal over `emit_dir`, loaded as an author
    would load it.

    Args:
        emit_dir: The emit to propose from.
        work: A directory for the proposal's YAML.

    Returns:
        The loaded config.
    """
    return _load_proposal(_proposal_text(emit_dir), work)


def _proposal_text(emit_dir: Path) -> str:
    """The dimensional `init` proposal's YAML over `emit_dir`."""
    with open_emit(emit_dir) as emit:
        return generate_init_config(emit, discard_notice_sink)


def _load_proposal(text: str, work: Path) -> ExportConfig:
    """A proposal's YAML, written to `work` and loaded as an author would."""
    path = work / "proposal.yaml"
    path.write_text(text, encoding="utf-8")
    return load_export_config(path)


def _config(text: str) -> ExportConfig:
    """An embedded YAML config, validated."""
    return ExportConfig.model_validate(yaml.safe_load(text))


def _absent(table: str, column: str, site: str, result: str) -> Notice:
    """The expected absent-column notice, from the spec's verbatim text."""
    return Notice(
        code=COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
        message=_NOTICE_TEXT.format(
            table=table, column=column, site=site, result=result
        ),
    )


def _column_site(table: str, column: str, field: str) -> str:
    """The dimensional label of a column site."""
    return f"output table '{table}' column '{column}' ({field})"


def _export(bundle: Path, config: ExportConfig, out: Path) -> list[Notice]:
    """Export `config` over `bundle` to CSV under `out` (created).

    Args:
        bundle: The emit or bundle directory.
        config: The export config.
        out: The output directory (created when absent).

    Returns:
        The notices the export delivered, in order.
    """
    out.mkdir(parents=True, exist_ok=True)
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        export_dimensional(emit, config, out, "csv", None, sink, None, supplements=())
    return sink.notices


def _raised(bundle: Path, config: ExportConfig, out: Path) -> tuple[str, str]:
    """The (exception class name, message) the export of `config` over
    `bundle` raises.

    Args:
        bundle: The emit or bundle directory.
        config: The export config.
        out: The output directory (created when absent).

    Returns:
        The class name and message.
    """
    with pytest.raises(Exception) as excinfo:  # noqa: PT011 - the class is asserted
        _export(bundle, config, out)
    return type(excinfo.value).__name__, str(excinfo.value)


def _rows(path: Path) -> list[dict[str, str]]:
    """A CSV's rows."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _header(path: Path) -> list[str]:
    """A CSV's header."""
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def _csv_bytes(out: Path) -> dict[str, bytes]:
    """Every CSV under `out`: file name -> bytes."""
    return {path.name: path.read_bytes() for path in sorted(out.glob("*.csv"))}


# ---------------------------------------------------------------------------
# Claim 48: the proposal on each drifted bundle
# ---------------------------------------------------------------------------

_SPANNING_VANISHED: dict[str, list[tuple[str, str, str, str]]] = {
    "customer_loyalty_renamed": [],
    "order_fulfilment_run_dropped": [
        ("records__order", "prop__run__fulfilment", "fact_order", "run__fulfilment")
    ],
    "courier_capacity_units_dropped": [
        ("records__courier", "prop__capacity__units", "dim_courier", "capacity__units")
    ],
    "depot_booking_horizon_renamed": [],
    "courier_name_renamed": [("records__courier", "prop__name", "dim_courier", "name")],
}
"""Per spanning bundle: (bundle table, vanished column, output table, output
column) the spanning proposal names."""


def test_spanning_drift_names_are_the_fixture_drifts() -> None:
    """The expectation table covers exactly the drifted spanning bundles."""
    assert list(_SPANNING_VANISHED) == list(SPANNING_DRIFTS)


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_spanning_proposal_on_marked_bundle_omits_each_vanished_column(
    name: str,
    spanning_bundles: dict[str, Path],
    spanning_proposal: ExportConfig,
    tmp_path: Path,
) -> None:
    """The spanning proposal exports each drifted bundle: one notice per
    vanished (table, column, site), exact, and no output column from it."""
    notices = _export(spanning_bundles[name], spanning_proposal, tmp_path / "out")

    assert notices == [
        _absent(table, column, _column_site(output, output_column, "from"), _OMITTED)
        for table, column, output, output_column in _SPANNING_VANISHED[name]
    ]
    for _, _, output, output_column in _SPANNING_VANISHED[name]:
        assert output_column not in _header(tmp_path / "out" / f"{output}.csv")


def test_bed_proposal_on_name_dropped_omits_name(
    bed_bundles: dict[str, Path], bed_proposal: ExportConfig, tmp_path: Path
) -> None:
    """The bed proposal on `patient.prop__name` dropped exports with its one
    notice; `dim_patient` has no `name` column."""
    notices = _export(bed_bundles["patient_name_dropped"], bed_proposal, tmp_path)

    assert notices == [
        _absent(
            "records__patient",
            "prop__name",
            _column_site("dim_patient", "name", "from"),
            _OMITTED,
        )
    ]
    assert "name" not in _header(tmp_path / "dim_patient.csv")


@pytest.mark.parametrize("name", [*SPANNING_DRIFTS, *BED_DRIFTS])
def test_drifted_bundles_own_proposal_exports_with_no_notice(
    name: str,
    spanning_bundles: dict[str, Path],
    bed_bundles: dict[str, Path],
    tmp_path: Path,
) -> None:
    """A proposal made from the drifted bundle itself names no vanished
    column: it exports with no notice."""
    bundle = {**spanning_bundles, **bed_bundles}[name]

    notices = _export(bundle, _proposal(bundle, tmp_path), tmp_path / "out")

    assert notices == []


# ---------------------------------------------------------------------------
# Claim 49: every dimensional site's resolution
# ---------------------------------------------------------------------------


def test_records_where_on_vanished_column_matches_no_row(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A records `where` on a vanished column: the table is empty, with the
    table-site notice."""
    notices = _export(
        bed_bundles["patient_name_dropped"],
        _config(_RECORDS_WHERE_ON_VANISHED),
        tmp_path,
    )

    assert notices == [
        _absent(
            "records__patient",
            "prop__name",
            "output table 'dim_named' (where)",
            _NO_ROW,
        )
    ]
    assert _header(tmp_path / "dim_named.csv") == ["patient_id", "dob"]
    assert _rows(tmp_path / "dim_named.csv") == []


def test_records_where_binder_site_matches_no_row(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A records `where` key with no sidecar check today: on a marked bundle
    the presence check finds it absent and the table is empty."""
    notices = _export(
        bed_bundles["patient_name_dropped"],
        _config(_RECORDS_WHERE_BINDER_SITE),
        tmp_path,
    )

    assert notices == [
        _absent(
            "records__patient",
            "origin_kind",
            "output table 'dim_listed' (where)",
            _NO_ROW,
        )
    ]
    assert _rows(tmp_path / "dim_listed.csv") == []


def test_membership_where_on_vanished_column_matches_no_row(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A membership `source.where` key the bundle lost: the fact is empty,
    with the table-site notice."""
    notices = _export(bed_bundles[_CLAIM_DROPPED], _config(_MEMBERSHIP_WHERE), tmp_path)

    assert notices == [
        _absent(
            _HOLDERS,
            "elem__claim",
            "output table 'fact_inpatient_stay' (where)",
            _NO_ROW,
        )
    ]
    assert _header(tmp_path / "fact_inpatient_stay.csv") == [
        "bed_id",
        "join_index",
        "patient_id",
    ]
    assert _rows(tmp_path / "fact_inpatient_stay.csv") == []


def test_fk_where_on_vanished_column_resolves_to_null(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """An fk `where` key the bundle lost: the fk matches nothing and is NULL
    on every row (as an unmatched fk), with the fk-where notice; the clean
    world resolves it for the bed `p001` holds."""
    clean_out = tmp_path / "clean"
    _export(bed_bundles["clean"], _config(_FK_WHERE), clean_out)

    notices = _export(
        bed_bundles[_CLAIM_DROPPED], _config(_FK_WHERE), tmp_path / "marked"
    )

    assert notices == [
        _absent(
            _HOLDERS,
            "elem__claim",
            _column_site("dim_bed", "inpatient_fk", "fk where"),
            _NO_ROW,
        )
    ]
    assert {row["inpatient_fk"] for row in _rows(clean_out / "dim_bed.csv")} == {
        "p001",
        "",
    }
    marked_rows = _rows(tmp_path / "marked" / "dim_bed.csv")
    assert [row["bed_id"] for row in marked_rows] == ["b001", "b002"]
    assert {row["inpatient_fk"] for row in marked_rows} == {""}


def test_derived_columns_over_vanished_input_are_omitted(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A `value_map` `from` and an elapsed `start_source` on a vanished
    column: each derived column is omitted with the derived-result notice
    naming its own site; the rest of the table exports."""
    notices = _export(
        bed_bundles["patient_name_dropped"], _config(_DERIVED_INPUTS), tmp_path
    )

    assert notices == [
        _absent(
            "records__patient",
            "prop__name",
            _column_site("dim_patient", "name_label", "from"),
            "derived column 'name_label' is omitted",
        ),
        _absent(
            "records__patient",
            "prop__name",
            _column_site("dim_patient", "since_named", "start_source"),
            "derived column 'since_named' is omitted",
        ),
    ]
    assert _rows(tmp_path / "dim_patient.csv") == [
        {"patient_id": "p001", "dob": "1990-05-14"},
        {"patient_id": "p002", "dob": "1985-11-02"},
    ]


def test_type2_dim_losing_its_only_versioning_column_keeps_one_version(
    bed_bundles: dict[str, Path], bed_proposal: ExportConfig, tmp_path: Path
) -> None:
    """`dim_patient` (type 2) on `prop__status` dropped keeps its declared
    columns and key but `status`: one row per patient, equal to the clean
    export's first version (valid_from at creation) without `status`, and
    open-ended; with the one-version notice."""
    clean_out = tmp_path / "clean"
    _export(bed_bundles["clean"], bed_proposal, clean_out)

    notices = _export(
        bed_bundles["patient_status_dropped"], bed_proposal, tmp_path / "marked"
    )

    assert notices == [
        _absent(
            "records__patient",
            "prop__status",
            _column_site("dim_patient", "status", "from"),
            "omitted from the output; it was the only versioning column of"
            " type-2 table 'dim_patient', which keeps one version per record",
        )
    ]
    marked_path = tmp_path / "marked" / "dim_patient.csv"
    assert _header(marked_path) == ["id", "name", "dob", "valid_from", "valid_to"]
    first_versions: dict[str, dict[str, str]] = {}
    for row in _rows(clean_out / "dim_patient.csv"):
        first_versions.setdefault(row["id"], row)
    assert len(first_versions) == 2
    assert _rows(marked_path) == [
        {
            **{k: v for k, v in first.items() if k != "status"},
            "valid_to": "",
        }
        for first in first_versions.values()
    ]


def test_dim_keyed_on_vanished_column_is_omitted_with_its_fks(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A dim keyed on a dropped payload column is omitted; the fk into it is
    omitted with the cascade notice (carrying the root column's site); the
    remaining fk references only rows of its target dim."""
    notices = _export(
        bed_bundles["patient_name_dropped"], _config(KEYED_ON_PAYLOAD), tmp_path
    )

    root_site = _column_site("dim_patient_by_name", "patient_name", "from")
    assert notices == [
        _absent(
            "records__patient",
            "prop__name",
            root_site,
            "output table 'dim_patient_by_name' cannot be built without it and is"
            " omitted",
        ),
        _absent(
            "records__patient",
            "prop__name",
            root_site,
            "foreign key 'dim_bed.by_name_fk' into omitted table"
            " 'dim_patient_by_name' is omitted",
        ),
    ]
    assert not (tmp_path / "dim_patient_by_name.csv").exists()
    assert _header(tmp_path / "dim_bed.csv") == ["bed_id", "patient_fk"]
    patients = {row["patient_id"] for row in _rows(tmp_path / "dim_patient.csv")}
    referenced = {row["patient_fk"] for row in _rows(tmp_path / "dim_bed.csv")}
    assert referenced - {""} == {"p001"}
    assert referenced - {""} <= patients


# ---------------------------------------------------------------------------
# Claim 50: the unmarked copy raises exactly as today
# ---------------------------------------------------------------------------

_SPANNING_TODAY: dict[str, tuple[str, str] | None] = {
    "customer_loyalty_renamed": None,
    "order_fulfilment_run_dropped": (
        "ExportError",
        "column 'prop__run__fulfilment' not found on source of table 'fact_order'",
    ),
    "courier_capacity_units_dropped": (
        "ExportError",
        "column 'prop__capacity__units' not found on source of table 'dim_courier'",
    ),
    "depot_booking_horizon_renamed": None,
    "courier_name_renamed": (
        "ExportError",
        "column 'prop__name' not found on source of table 'dim_courier'",
    ),
}
"""Per spanning bundle, the spanning proposal's error on its unmarked copy
today (None: it exports, with no notice)."""


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_spanning_proposal_on_unmarked_copy_raises_as_today(
    name: str,
    unmarked: dict[str, Path],
    spanning_proposal: ExportConfig,
    tmp_path: Path,
) -> None:
    """The spanning proposal on each unmarked copy: today's error class and
    message, or today's clean export with no notice."""
    today = _SPANNING_TODAY[name]
    if today is None:
        assert _export(unmarked[name], spanning_proposal, tmp_path / "out") == []
    else:
        assert _raised(unmarked[name], spanning_proposal, tmp_path / "out") == today


@pytest.mark.parametrize(
    ("name", "today"),
    [
        (
            "patient_name_dropped",
            (
                "ExportError",
                "column 'prop__name' not found on source of table 'dim_patient'",
            ),
        ),
        (
            "patient_status_dropped",
            (
                "ExportError",
                "scd type2 table 'dim_patient' projects no history-tracked column,"
                " so it has no versions to keep; project a tracked column here, or"
                " declare scd: type1",
            ),
        ),
    ],
)
def test_bed_proposal_on_unmarked_copy_raises_as_today(
    name: str,
    today: tuple[str, str],
    unmarked: dict[str, Path],
    bed_proposal: ExportConfig,
    tmp_path: Path,
) -> None:
    """The bed proposal on each unmarked bed copy: today's error, exactly
    (the type-2 one-version rule is a marked-bundle resolution only)."""
    assert _raised(unmarked[name], bed_proposal, tmp_path / "out") == today


@pytest.mark.parametrize(
    ("name", "config_text", "today"),
    [
        (
            "patient_name_dropped",
            _RECORDS_WHERE_ON_VANISHED,
            (
                "ColumnNotFoundError",
                "no column named 'prop__name' on table 'records__patient'",
            ),
        ),
        (
            _CLAIM_DROPPED,
            _FK_WHERE,
            (
                "ExportError",
                "membership FK 'dim_bed.inpatient_fk' is unresolvable: where column"
                " 'elem__claim' is not an elem__ column or a member__<f>__kind"
                " / __id column on 'membership__bed__capacity__holders'",
            ),
        ),
        (
            "patient_name_dropped",
            _DERIVED_INPUTS,
            (
                "ExportError",
                "column 'prop__name' not found on source of table 'dim_patient'",
            ),
        ),
        (
            "patient_name_dropped",
            KEYED_ON_PAYLOAD,
            (
                "ExportError",
                "column 'prop__name' not found on source of table"
                " 'dim_patient_by_name'",
            ),
        ),
    ],
)
def test_site_config_on_unmarked_copy_raises_as_today(
    name: str,
    config_text: str,
    today: tuple[str, str],
    unmarked: dict[str, Path],
    tmp_path: Path,
) -> None:
    """Each claim-49 config with a sidecar check today: on the unmarked copy,
    today's error class and message."""
    assert _raised(unmarked[name], _config(config_text), tmp_path / "out") == today


@pytest.mark.parametrize(
    ("name", "config_text", "message"),
    [
        (
            "patient_name_dropped",
            _RECORDS_WHERE_BINDER_SITE,
            "output table 'dim_listed' (where): column 'origin_kind' not found on"
            " 'records__patient'",
        ),
        (
            _CLAIM_DROPPED,
            _MEMBERSHIP_WHERE,
            "output table 'fact_inpatient_stay' (where): column 'elem__claim' not"
            f" found on '{_HOLDERS}'",
        ),
    ],
)
def test_former_binder_site_on_unmarked_copy_is_a_forge_error(
    name: str,
    config_text: str,
    message: str,
    unmarked: dict[str, Path],
    tmp_path: Path,
) -> None:
    """A grain predicate key no other rule checks (a records `where` key
    outside `prop__`/`ref_*`, a membership `source.where` key): on the
    unmarked copy, a forge error naming the table site, the column and the
    bundle table, raised before any write (it used to reach DuckDB as a
    Binder error)."""
    out = tmp_path / "out"

    raised = _raised(unmarked[name], _config(config_text), out)

    assert raised == ("ExportError", message)
    assert not out.exists() or not any(out.iterdir())


def test_fk_destination_predicate_key_absent_on_unmarked_copy_is_a_forge_error(
    unmarked: dict[str, Path],
) -> None:
    """The fk population over a destination dim whose `where` names a column
    the unmarked bundle lacks refuses it (an fk can compile without its
    destination's own resolution), with the dim's table-site message."""
    destination = _config(_RECORDS_WHERE_BINDER_SITE).dimensional.tables[0]  # type: ignore[union-attr]
    with (
        open_emit(unmarked["patient_name_dropped"]) as emit,
        pytest.raises(ExportError) as raised,
    ):
        fk_destination_population_sql(emit.sidecar, "trunk", destination)
    assert str(raised.value) == (
        "output table 'dim_listed' (where): column 'origin_kind' not found on"
        " 'records__patient'"
    )


def test_misspelt_from_raises_on_clean_and_is_a_notice_on_marked(
    spanning_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A misspelt `from` on the clean spanning fixture raises as today; on a
    marked bundle (any drift) it is the absent-column notice."""
    config = _config(_MISSPELT_FROM)

    raised = _raised(spanning_bundles["clean"], config, tmp_path / "clean")
    notices = _export(
        spanning_bundles["customer_loyalty_renamed"], config, tmp_path / "marked"
    )

    assert raised == (
        "ExportError",
        "column 'prop__nmae' not found on source of table 'dim_courier'",
    )
    assert notices == [
        _absent(
            "records__courier",
            "prop__nmae",
            _column_site("dim_courier", "courier_name", "from"),
            _OMITTED,
        )
    ]
    assert _header(tmp_path / "marked" / "dim_courier.csv") == ["courier_id"]


def test_windowed_compile_on_unmarked_copy_refuses_with_classification_first(
    unmarked: dict[str, Path], tmp_path: Path
) -> None:
    """A windowed export of a config both delivery classification (an fk into
    an undeclared dim) and validation (a reserved table name) refuse: on an
    unmarked copy classification's error comes first, as today."""
    window = Window(index=None, start_ns=0, end_ns=10**18, label="range")

    with (
        pytest.raises(Exception) as excinfo,  # noqa: PT011 - the class is asserted
        open_emit(unmarked["courier_name_renamed"]) as emit,
    ):
        export_window(
            emit,
            _config(_WINDOWED_INVALID),
            tmp_path / "range.duckdb",
            "duckdb",
            None,
            window,
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )

    assert (type(excinfo.value).__name__, str(excinfo.value)) == (
        "ExportError",
        "FK target 'dim_nope' on '_export_meta.depot_fk' is not a declared dimension",
    )


# ---------------------------------------------------------------------------
# Claim 61: history sites read history rows a drop leaves in place
# ---------------------------------------------------------------------------


def test_fact_from_history_recipe_unchanged_on_status_dropped(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The `fact-from-history` recipe on the bed world with `prop__status`
    dropped (marked) exports the `status` history rows unchanged, with no
    notice."""
    config = load_export_config(_RECIPES / "fact-from-history" / "config.yaml")

    clean_notices = _export(bed_bundles["clean"], config, tmp_path / "clean")
    marked_notices = _export(
        bed_bundles["patient_status_dropped"], config, tmp_path / "marked"
    )

    assert clean_notices == marked_notices == []
    assert len(_rows(tmp_path / "marked" / "fact_status_event.csv")) == 4
    assert _csv_bytes(tmp_path / "marked") == _csv_bytes(tmp_path / "clean")


# ---------------------------------------------------------------------------
# The marker is read only on the absent branch
# ---------------------------------------------------------------------------


def test_malformed_marker_is_never_read_when_no_name_is_absent(
    spanning_bundles: dict[str, Path],
    spanning_proposal: ExportConfig,
    tmp_path: Path,
) -> None:
    """The clean spanning proposal on a copy of the clean fixture whose
    `forge_corruption` member is malformed (a string, which the accessor
    refuses): it exports byte-identical output with no error and the same
    notices — no site parses the member when no name is absent."""
    malformed = tmp_path / "malformed"
    shutil.copytree(spanning_bundles["clean"], malformed)
    sidecar_path = malformed / "base.json"
    raw = json.loads(sidecar_path.read_text(encoding="utf-8"))
    raw["forge_corruption"] = "not a list of marks"
    sidecar_path.write_text(json.dumps(raw), encoding="utf-8")

    clean_notices = _export(
        spanning_bundles["clean"], spanning_proposal, tmp_path / "clean"
    )
    malformed_notices = _export(malformed, spanning_proposal, tmp_path / "out")

    assert malformed_notices == clean_notices
    assert _csv_bytes(tmp_path / "out") == _csv_bytes(tmp_path / "clean")
    assert _csv_bytes(tmp_path / "clean")

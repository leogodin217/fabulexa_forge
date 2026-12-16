"""Drifted bundles: the corrupted inputs every export mode's marked-bundle tests read.

Each drifted bundle is written by a real `corrupt` run (`corrupt_emit` with one
`schema_drift`), so its `base.json` carries the `forge_corruption` marker the
base-emit writer writes (spec decision 18). Seven drifts:

- the spanning fixture's four structural drifts (Decision 10) and its
  author-column drift (`SPANNING_DRIFTS`);
- the bed world with `patient.prop__name` dropped and with
  `patient.prop__status` (its type-2 versioning column) dropped
  (`BED_DRIFTS`).

`build_ward_bundles` writes the ward world clean, hand-marked with nothing
lost, and with its visit lifecycle's state column dropped.

`KEYED_ON_PAYLOAD` is a dimensional config the bed bundles resolve by omitting
a whole table.

`unmarked_copy` gives the same bundle with the marker removed — the bundle an
export must refuse exactly as before.
"""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

from _support.corrupted_marker import mark_bundle
from _support.spanning import write_spanning
from _support.ward_world import WARD_KIND, write_ward_emit
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.config.models import CorruptConfig, SchemaDrift, Target
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

SPANNING_DRIFTS: Mapping[str, SchemaDrift] = {
    "customer_loyalty_renamed": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__customer"),
        rename_to={"prop__state__loyalty": "prop__state__loyalty_drifted"},
    ),
    "order_fulfilment_run_dropped": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__order"),
        drop=["prop__run__fulfilment"],
    ),
    "courier_capacity_units_dropped": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__courier"),
        drop=["prop__capacity__units"],
    ),
    "depot_booking_horizon_renamed": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__depot"),
        # Not prop__booking__window: the depot already carries that column.
        rename_to={"prop__booking__horizon": "prop__booking__horizon_drifted"},
    ),
    "courier_name_renamed": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__courier"),
        rename_to={"prop__name": "prop__courier_name"},
    ),
}
"""The spanning fixture's drifts: Decision 10's four structural drifts and the
author-column drift."""

BED_DRIFTS: Mapping[str, SchemaDrift] = {
    "patient_name_dropped": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__name"],
    ),
    "patient_status_dropped": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__status"],
    ),
}
"""The bed world's drifts: an untracked author column, and `dim_patient`'s
only versioning column."""

KEYED_ON_PAYLOAD = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_patient_by_name
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_name]
      columns:
        - {name: patient_name, from: prop__name}
        - {name: patient_id, from: record_id}
    - name: dim_patient
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: dob, from: prop__dob}
    - name: dim_bed
      role: dim
      scd: type1
      source: {grain: records, kind: bed}
      key: [bed_id]
      columns:
        - {name: bed_id, from: record_id}
        - name: by_name_fk
          fk: {to: dim_patient_by_name, via: membership, property: capacity__holders}
        - name: patient_fk
          fk: {to: dim_patient, via: membership, property: capacity__holders}
"""
"""A dim keyed on the payload column `prop__name`, and a dim with an fk into
it and an fk into an intact dim: on `patient_name_dropped` (marked) the
first is omitted with the fk into it."""

_UNMARKED_SUFFIX = "-unmarked"


def write_drifted_bundle(clean: Path, drift: SchemaDrift, bundle: Path) -> Path:
    """Corrupt `clean` with one `schema_drift` into `bundle` (absent: created).

    Args:
        clean: An uncorrupted emit directory.
        drift: The drift to apply.
        bundle: The output directory; must not exist.

    Returns:
        `bundle`, a marked bundle.
    """
    with open_emit(clean) as emit:
        corrupt_emit(emit, CorruptConfig(seed=1, operations=[drift]), bundle)
    return bundle


def _build_drifted_bundles(
    root: Path,
    write_clean: Callable[[Path], None],
    drifts: Mapping[str, SchemaDrift],
) -> dict[str, Path]:
    """Write one clean emit under `root/clean`, then each drift of it.

    Args:
        root: An existing directory to build under.
        write_clean: Writes the clean emit into an existing directory.
        drifts: Bundle name -> drift.

    Returns:
        Bundle name -> marked bundle directory (`root/<name>`), `drifts` order.
    """
    clean = root / "clean"
    clean.mkdir()
    write_clean(clean)
    return {
        name: write_drifted_bundle(clean, drift, root / name)
        for name, drift in drifts.items()
    }


def build_spanning_bundles(root: Path) -> dict[str, Path]:
    """The clean spanning fixture under `root/clean`, and each `SPANNING_DRIFTS`
    bundle of it under `root/<name>`.

    Args:
        root: An existing, empty directory.

    Returns:
        Bundle name -> marked bundle directory.
    """
    return _build_drifted_bundles(
        root, lambda clean: write_spanning(clean, None), SPANNING_DRIFTS
    )


def build_bed_bundles(root: Path) -> dict[str, Path]:
    """The clean bed world under `root/clean`, and each `BED_DRIFTS` bundle of
    it under `root/<name>`.

    Args:
        root: An existing, empty directory.

    Returns:
        Bundle name -> marked bundle directory.
    """
    return _build_drifted_bundles(root, build_recipe_emit, BED_DRIFTS)


def build_ward_bundles(root: Path) -> dict[str, Path]:
    """The ward world under `root`: `clean`, `marked` (nothing lost, so a name
    it lacks is resolved, not refused), and `visit_dropped` (a corrupt run
    dropped the visit lifecycle's state column).

    Args:
        root: An existing, empty directory.

    Returns:
        Emit name -> its directory.
    """
    clean, marked = root / "clean", root / "marked"
    clean.mkdir()
    marked.mkdir()
    write_ward_emit(clean)
    drift = SchemaDrift(
        kind="schema_drift",
        target=Target(table=f"records__{WARD_KIND}"),
        drop=["prop__state__visit"],
    )
    return {
        "clean": clean,
        "marked": mark_bundle(write_ward_emit(marked)),
        "visit_dropped": write_drifted_bundle(clean, drift, root / "visit_dropped"),
    }


def unmarked_copy(bundle: Path) -> Path:
    """A copy of `bundle` beside it, its `forge_corruption` member removed.

    The copy's `base.json` is re-dumped with the base-emit writer's
    formatting; `run.duckdb` is copied byte for byte.

    Args:
        bundle: A marked bundle directory.

    Returns:
        The copy, `<bundle>-unmarked` (must not exist).
    """
    copy = bundle.with_name(bundle.name + _UNMARKED_SUFFIX)
    shutil.copytree(bundle, copy)
    sidecar_path = copy / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    del sidecar["forge_corruption"]
    sidecar_path.write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return copy

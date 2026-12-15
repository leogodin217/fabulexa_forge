#!/usr/bin/env python
"""
Demo: a defect names every contract rule it breaks.

A ward holds two patients through their `care` lifecycle. Patient p1's run ended
and started again at 50, the instant its hold was released, so `history` shows
no terminal state there, only the run number moving to 2. Patient p2 is still in
its first run. Through the CLI:

1. `null_cells` on p1's `left_sim_time` opens the hold: `validate` passes it,
   and it outlives its run: `contract-only`, `["interval-within-holder"]`.
2. The same on p2's hold breaks nothing: `none`, and no `contract_rules`.
3. Deleting p1's records row breaks a check and a rule: the code in `impact`,
   the rule beside it.
4. The manifest is version 4, and its model refuses a `contract-only` defect
   that names no rule.

Exits non-zero on any step that does not hold.

Sprint: corrupter-grammar
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/corrupter-grammar/demos/phase_3_contract_rules.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

from pydantic import ValidationError

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.emit_rows import (  # noqa: E402
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (  # noqa: E402
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.cli import main as forge  # noqa: E402
from fabulexa_forge.corrupters import DefectManifest  # noqa: E402

HOLDERS = "membership__ward__capacity__holders"
SLICE_AT = 100

#: (patient, sim_time, state, run number) per change; a start writes both.
CHANGES: tuple[tuple[str, int, str, str | None], ...] = (
    ("p1", 0, "waiting", "1"),
    ("p1", 10, "in_bed", None),
    ("p1", 50, "waiting", "2"),
    ("p2", 0, "waiting", "1"),
    ("p2", 20, "in_bed", None),
)

#: Ward w1's tracked properties per change: two units, held as `hold` states.
WARD_CHANGES: tuple[tuple[str, int, str], ...] = (
    ("capacity__units", 0, "2"),
    ("capacity__queue", 0, "w1"),
    ("capacity__allocated", 0, "0"),
    ("capacity__allocated", 10, "1"),
    ("capacity__allocated", 20, "2"),
    ("capacity__allocated", 50, "1"),
    ("capacity__allocated", 60, "0"),
)

STRETCH = """
seed: 7
operations:
  - kind: null_cells
    name: open_hold
    target:
      table: membership__ward__capacity__holders
      columns: [left_sim_time]
      where: {member__patient__id: %s}
    amount: {rate: 1.0}
"""

LOSE_HOLDER = """
seed: 7
operations:
  - kind: delete_rows
    name: lost_patient
    target: {table: records__patient, where: {record_id: p1}}
    amount: {rate: 1.0}
"""


def check(holds: bool, claim: str) -> None:
    """Print a claim's verdict; raise SystemExit(1) when it does not hold."""
    print(f"  [{'ok' if holds else 'FAILED'}] {claim}")
    if not holds:
        raise SystemExit(1)


def patient_row(
    record_id: str, index: int, state: str, run: int, at: int
) -> dict[str, object]:
    """A patient's records row: its `care` lifecycle at the slice."""
    return {
        **structural_row(record_id, index, 0, at, "listed", None),
        "prop__state__care": state,
        "prop__run__care": run,
        "prop__entered__care": at,
    }


def ward_row() -> dict[str, object]:
    """Ward w1's records row: both holds released at the slice."""
    return {
        **structural_row("w1", 0, 0, 60, "listed", None),
        "prop__capacity__units": 2,
        "prop__capacity__allocated": 0,
        "prop__capacity__retiring": False,
        "prop__capacity__queue": "w1",
        "ref_index__capacity__queue": 0,
    }


def hold(patient: str, joined: int, left: int, join_index: int) -> dict[str, object]:
    """One hold of ward w1, taken by `patient`'s `admit` transition."""
    return membership_row(
        "w1",
        joined,
        left,
        join_index,
        {
            "elem__claim": "care:waiting:admit",
            "member__patient__kind": "patient",
            "member__patient__id": patient,
        },
    )


def build_ward_emit(dest: Path) -> None:
    """Write the conformant ward bundle (see the module docstring)."""
    ward = TypeDecl(
        name="ward",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        capacity="units",
        queue={"discipline": "fifo", "on_full": "queue"},
        element_columns={
            "capacity__holders": (
                {"name": "elem__claim", "type": "VARCHAR"},
                *member_columns("patient", ("patient",)),
            )
        },
    )
    patient = TypeDecl(
        name="patient",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        lifecycles=("care",),
        element_columns={
            name: ({"name": "elem__value", "type": "VARCHAR"},)
            for name in ("roles__bound", "roles__output")
        },
    )
    care = LifecycleDecl(
        name="care",
        initial_state="waiting",
        states=(
            StateDecl("waiting"),
            StateDecl("in_bed"),
            StateDecl("discharged", terminal=True, deactivates_record=False),
        ),
    )
    queue = EngineKindDecl(
        name="engine__queue",
        role="dimension",
        description="A wait line; declared because capacity__queue references it.",
        columns=(),
    )
    history = [history_row("ward", "w1", *change) for change in WARD_CHANGES]
    for record_id, at, state, run in CHANGES:
        history.append(history_row("patient", record_id, "state__care", at, state))
        if run is not None:
            history.append(history_row("patient", record_id, "run__care", at, run))
    dest.mkdir()
    write_emit(
        dest,
        types=(ward, patient),
        lifecycles=(care,),
        engine_kinds=(queue,),
        rows={
            "records__patient": [
                patient_row("p1", 0, "waiting", 2, 50),
                patient_row("p2", 1, "in_bed", 1, 20),
            ],
            "records__ward": [ward_row()],
            "records__engine__queue": [structural_row("w1", 0, 0, 0, "engine", None)],
            HOLDERS: [hold("p1", 10, 50, 0), hold("p2", 20, 60, 1)],
            "history": history,
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": SLICE_AT,
                "replication": "",
            },
        ),
    )


def corrupt(root: Path, clean: Path, name: str, config: str) -> dict[str, object]:
    """Run `corrupt` with `config`; its `defects.json`, one defect in it."""
    path, out = root / f"{name}.yaml", root / name
    path.write_text(config, encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        rc = forge(["corrupt", str(clean), "--config", str(path), "--out", str(out)])
    check(rc == 0, "corrupt exits 0")
    manifest: dict[str, object] = json.loads(
        (out / "defects.json").read_text(encoding="utf-8")
    )
    return manifest


def only_defect(manifest: dict[str, object]) -> dict[str, object]:
    """The manifest's one defect, its impact and rules printed."""
    defects = manifest["defects"]
    assert isinstance(defects, list)
    (defect,) = defects
    print(f"    impact {defect['impact']}, rules {defect.get('contract_rules')}")
    return dict(defect)


def validates(bundle: Path) -> bool:
    """Whether `validate` passes the bundle."""
    with contextlib.redirect_stdout(io.StringIO()):
        return forge(["validate", str(bundle)]) == 0


def outlived_run(root: Path, clean: Path) -> dict[str, object]:
    """Section 1: the hold outlives a run that restarted in one instant."""
    print("\n1. p1's hold opened: its run ended at 50")
    manifest = corrupt(root, clean, "outlived", STRETCH % "p1")
    defect = only_defect(manifest)
    check(defect["impact"] == ["contract-only"], "impact is contract-only")
    check(
        defect.get("contract_rules") == ["interval-within-holder"],
        "the one broken rule is interval-within-holder",
    )
    check(validates(root / "outlived"), "validate passes the corrupted bundle")
    return manifest


def same_run(root: Path, clean: Path) -> None:
    """Section 2: the same act inside a run that goes on breaks nothing."""
    print("\n2. p2's hold opened: its run goes on")
    defect = only_defect(corrupt(root, clean, "same_run", STRETCH % "p2"))
    check(defect["impact"] == ["none"], "impact is none")
    check("contract_rules" not in defect, "no contract_rules member is written")


def beside_codes(root: Path, clean: Path) -> None:
    """Section 3: rules are named beside check codes."""
    print("\n3. p1's records row deleted")
    defect = only_defect(corrupt(root, clean, "lost", LOSE_HOLDER))
    check("C10" in str(defect["impact"]), "impact carries the failing check")
    check(
        defect.get("contract_rules") == ["record-index-dense"],
        "the gap in record_index is named beside it",
    )


def published_shape(manifest: dict[str, object]) -> None:
    """Section 4: version 4, and the model's agreement with `impact`."""
    print("\n4. the manifest's shape")
    check(manifest["defect_manifest_version"] == 4, "defect_manifest_version is 4")
    DefectManifest.model_validate_json(json.dumps(manifest))
    only_defect(manifest)
    defects = manifest["defects"]
    assert isinstance(defects, list)
    del defects[0]["contract_rules"]
    try:
        DefectManifest.model_validate_json(json.dumps(manifest))
    except ValidationError as exc:
        check("requires contract_rules" in str(exc), "contract-only names its rule")
    else:
        check(False, "contract-only without a rule is refused")


def main() -> int:
    """Run the four sections over one temporary directory."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = root / "clean"
        build_ward_emit(clean)
        check(validates(clean), "the ward bundle is conformant")
        manifest = outlived_run(root, clean)
        same_run(root, clean)
        beside_codes(root, clean)
        published_shape(manifest)
    print("\nSUCCESS: each defect names the contract rules it breaks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

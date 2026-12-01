#!/usr/bin/env python
"""
Demo: the reader over the format-15 registries — types(), lifecycles(),
engine_kinds(), role_of, the identity class of origin / ref_kind__<n>, and a
sidecar missing a registry refused with the registry named.
Sprint: reader-over-registries
Phase: 1

The emit is built through the test tree's one fixture-emit authority
(`tests/_support/sidecar_builder.write_emit`); no literal emit is written.
Run from the repo root:
    uv run python docs/sprints/reader-over-registries/demos/phase_1_registries.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "tests"))

from _support.sidecar_builder import (  # noqa: E402
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.reader import (  # noqa: E402
    Sidecar,
    SidecarStructureError,
    open_emit,
    records_column_role,
)


def _build(dest: Path) -> None:
    """Write a small emit: a dimension type, a fact type running one
    lifecycle, and one engine kind."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("arrives", "arrives", name="walk_in"),),
                lifecycles=("stay",),
                # The engine-written collections a lifecycle with an occupying
                # state derives; each carries one plain element column.
                element_columns={
                    name: ({"name": "elem__value", "type": "VARCHAR"},)
                    for name in ("roles__bound", "roles__output", "presence__claims")
                },
            ),
        ),
        lifecycles=(
            LifecycleDecl(
                name="stay",
                initial_state="waiting",
                states=(
                    StateDecl("waiting"),
                    StateDecl("in_bay", occupies=True),
                    StateDecl("discharged", terminal=True, deactivates_record=True),
                ),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__queue",
                role="dimension",
                description="A wait line in front of a capacity row.",
                columns=(),
            ),
        ),
        rows={},
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp)
        _build(emit_dir)
        emit = open_emit(emit_dir)
        sidecar = emit.sidecar

        print("types():")
        for name, entry in sidecar.types().items():
            origins = {oid: (o.form, o.position) for oid, o in entry.origins.items()}
            print(f"  {name}: role={entry.role} lifecycles={entry.lifecycles}")
            print(f"    origins={origins} capacity={entry.capacity}")
        print("lifecycles():")
        for name, lifecycle in sidecar.lifecycles().items():
            states = [(s.name, s.terminal, s.occupies) for s in lifecycle.states]
            print(f"  {name}: subject={lifecycle.subject} states={states}")
        print("engine_kinds():")
        for name, kind in sidecar.engine_kinds().items():
            print(f"  {name}: role={kind.role} machinery={kind.machinery}")

        print(f"role_of('visit') = {sidecar.role_of('visit')}")
        print(f"role_of('engine__queue') = {sidecar.role_of('engine__queue')}")
        print(f"records_column_role('origin') = {records_column_role('origin')}")
        print(
            "records_column_role('ref_kind__holder') = "
            f"{records_column_role('ref_kind__holder')}"
        )
        assert sidecar.role_of("visit") == "fact"
        assert sidecar.role_of("engine__queue") == "dimension"
        assert records_column_role("origin") == "identity"
        assert records_column_role("ref_kind__holder") == "identity"

        raw = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
        del raw["lifecycles"]
        try:
            Sidecar.from_raw(raw)
        except SidecarStructureError as exc:
            print(f"missing lifecycles refused: {exc}")
            assert "lifecycles" in str(exc)
        else:
            print("FAILURE: a sidecar without lifecycles was accepted")
            return 1

    print("SUCCESS: the reader exposes the registries and refuses one absent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

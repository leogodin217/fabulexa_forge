"""The decision-binding emit: one ward running two lifecycles, whose decisions
bind roles.

No spanning fixture gives `engine__decision` its `bindings`, and each runs one
lifecycle per type, so none can tell a binding whose role is undeclared from
one whose run is out of bounds. Here both lifecycles are on run 1: a binding
moved between them keeps its run and loses its role.

- `ward` w0 runs `stay` (role `carer`, a nurse) and `billing` (role `payer`,
  a nurse); its `roles__bound` holds nurse n0 as `carer` of `stay`.
- decision d0 on `stay` binds n0 as `carer`; decision d1 on `billing` binds
  nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    RoleDecl,
    StateDecl,
    TypeDecl,
    decision_cells,
    decision_columns,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

DECISIONS = "records__engine__decision"
BINDINGS = "membership__engine__decision__bindings"
WARD_ROLES = "membership__ward__roles__bound"


def _lifecycle(name: str, role: str) -> LifecycleDecl:
    """A one-state lifecycle binding a nurse as `role`."""
    return LifecycleDecl(
        name=name,
        initial_state="open",
        states=(StateDecl("open"),),
        roles=(RoleDecl(role, "nurse", "roles__bound"),),
    )


def _decision_row(
    record_id: str, record_index: int, lifecycle: str
) -> dict[str, object]:
    """One decision on w0's run 1 of `lifecycle`."""
    return {
        **structural_row(record_id, record_index, 0, 0, "engine", None),
        **decision_cells(lifecycle=lifecycle, run=1, subject=("ward", "w0", 0)),
    }


def _carer(record_id: str, elements: dict[str, object]) -> dict[str, object]:
    """One open binding of n0 as `carer`."""
    return membership_row(
        record_id,
        0,
        None,
        0,
        {
            **elements,
            "member__bound__kind": "nurse",
            "member__bound__id": "n0",
            "elem__role_name": "carer",
        },
    )


def build_decision_bindings(dest: Path) -> None:
    """Write the emit the module docstring describes; `validate` passes it.

    Args:
        dest: An existing, empty directory.
    """
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=(
            TypeDecl(name="nurse", role="dimension", origins=listed),
            TypeDecl(
                name="ward",
                role="dimension",
                origins=listed,
                lifecycles=("stay", "billing"),
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
        ),
        lifecycles=(_lifecycle("stay", "carer"), _lifecycle("billing", "payer")),
        engine_kinds=(
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="A decision made on a ward's lifecycle run",
                columns=decision_columns(("ward",)),
                element_columns={
                    "bindings": (
                        *member_columns("bound", ("nurse",)),
                        {"name": "elem__role_name", "type": "VARCHAR"},
                    )
                },
            ),
        ),
        rows={
            "records__nurse": [structural_row("n0", 0, 0, 0, "listed", None)],
            "records__ward": [
                {
                    **structural_row("w0", 0, 0, 0, "listed", None),
                    **{
                        f"prop__{cell}__{lifecycle}": value
                        for lifecycle in ("stay", "billing")
                        for cell, value in (
                            ("state", "open"),
                            ("run", 1),
                            ("entered", 0),
                        )
                    },
                }
            ],
            DECISIONS: [
                _decision_row("d0", 0, "stay"),
                _decision_row("d1", 1, "billing"),
            ],
            BINDINGS: [_carer("d0", {})],
            WARD_ROLES: [_carer("w0", {"elem__lifecycle": "stay", "elem__run": 1})],
            "history": [
                history_row("ward", "w0", f"{series}__{lifecycle}", 0, value)
                for lifecycle in ("stay", "billing")
                for series, value in (("state", "open"), ("run", "1"))
            ],
        },
    )

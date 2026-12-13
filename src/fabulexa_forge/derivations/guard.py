"""Stage-wide single-branch guard for the derivations layer.

Enforces the trunk-only stage invariant: every derivation filters to the sole
branch's fork_path. This is the one implementation; all modes invoke it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.errors import ExportError


def require_single_branch(sidecar: "Sidecar") -> str:
    """Enforce the trunk-only stage guard and return the sole branch's fork_path.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The single branch's canonical fork_path, for derivations to filter on.

    Raises:
        ExportError: The sidecar enumerates zero or more than one branch.
    """
    branches = sidecar.branches()
    n = len(branches)
    if n != 1:
        raise ExportError(
            f"export requires a single-branch emit (trunk-only stage);"
            f" emit has {n} branches (branch-aware export is Stage 5)"
        )
    return branches[0].fork_path


def branch_slice_at(sidecar: "Sidecar", fork_path: str) -> int:
    """The tape's end: the `slice_at` of the branch at `fork_path`.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: A branch the sidecar enumerates (`require_single_branch`).

    Returns:
        The branch's `slice_at` (ns).
    """
    return next(b.slice_at for b in sidecar.branches() if b.fork_path == fork_path)

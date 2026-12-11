"""A non-root `branches[]` entry shared by the tests that read a branch's start."""

from __future__ import annotations

SURGE_BRANCH: dict[str, object] = {
    "fork_path": "trunk@surge",
    "parent": "trunk",
    "forked_at": 500,
    "slice_at": 1000,
    "replication": "",
}
"""A non-root branch: forked from trunk at 500, sliced at 1000."""

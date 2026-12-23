"""The host's transparent-huge-page mode, as the repo's cost tools report it
(`tools/merge_gate.py`, `tools/qa/asks_cost.py`) beside a measured peak."""

from __future__ import annotations

import re
from pathlib import Path

THP_ENABLED = Path("/sys/kernel/mm/transparent_hugepage/enabled")
"""The kernel's transparent-huge-page setting, its selected mode bracketed."""


def selected_thp_mode(path: Path) -> str | None:
    """The bracketed (selected) mode of a transparent-huge-page setting file, or
    None when the file cannot be read (off Linux) or brackets no mode."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"\[(\w+)\]", text)
    return None if match is None else match[1]

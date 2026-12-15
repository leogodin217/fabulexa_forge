#!/usr/bin/env python
"""
Demo: `_find_member_field`'s docstring names functions the fk module has.

Reads the docstring's backticked identifiers and looks each one up in
`exporters.dimensional.fk`; `reference_fields` must be among them. Exits
non-zero when a name is missing.

Sprint: history-value-fk
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/history-value-fk/demos/phase_3_cleanup.py
"""

from __future__ import annotations

import re

from fabulexa_forge.exporters.dimensional import fk


def main() -> int:
    """Check every function name the docstring gives; 0 when all exist."""
    named = re.findall(r"`([a-z_]+)`", fk._find_member_field.__doc__ or "")
    # `table.column`, the message label's form, has a dot and is not matched.
    missing = [name for name in named if not callable(getattr(fk, name, None))]
    print(f"_find_member_field names {named}; missing from the module: {missing}")
    if "reference_fields" not in named or missing:
        print("FAILED")
        return 1
    print("SUCCESS: every function the docstring names exists")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

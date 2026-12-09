"""SQL helper shared by the data-only QA tools — stdlib only.

The tools in this directory run as scripts, so their own directory is on
`sys.path` and they import this module by name. Like them, it must never import
`fabulexa_forge`: they verify exporter *output*, so trusting the exporter's own
code would make the checks circular.
"""

from __future__ import annotations


def quote_identifier(identifier: str) -> str:
    """A DuckDB-quoted identifier."""
    return '"' + identifier.replace('"', '""') + '"'

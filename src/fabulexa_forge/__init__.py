"""Fabulexa composite export — exporters and corrupters over base-layer emits.

Reads a base-layer emit (run.duckdb + base.json @ the supported
base_format_version) and writes differently-shaped datasets (exporters) or
realistically-broken base layers (corrupters). Zero dependencies outside the
vendored contract — the base-layer contract is the only coupling. See CLAUDE.md.
"""

__version__ = "0.0.1"

SUPPORTED_BASE_FORMAT_VERSION = 19
"""The one base_format_version this package interprets: the vendored
contract's (contract/base-format.schema.json pins it as `const`). The reader
refuses any other (no auto-upgrade)."""

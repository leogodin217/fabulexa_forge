"""Suite-wide plugins: the port ledger, the conformance sweep, and pytester (for
the plugins' own tests)."""

pytest_plugins = ["_support.port_ledger", "_support.conformance_sweep", "pytester"]

"""Suite-wide plugins: the conformance sweep, and pytester (for the sweep's own
tests)."""

pytest_plugins = ["_support.conformance_sweep", "pytester"]

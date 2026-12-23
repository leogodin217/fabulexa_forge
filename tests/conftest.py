"""Suite-wide plugins: the conformance sweep, and pytester (for the sweep's own
tests). Also answers `import pandas` at once, see `_NoPandas`."""

from __future__ import annotations

import importlib.util
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import ModuleType

pytest_plugins = ["_support.conformance_sweep", "pytester"]


class _NoPandas:
    """An import hook that answers `import pandas` with "not installed".

    DuckDB retries that import for every value bound to a statement, which is how
    fixtures write their rows, and Python searches the whole path each time. The
    answer is the one the search ends in, given sooner. For the tests only.

    A hook can end the search only by raising, so `importlib.util.find_spec(
    "pandas")` raises here too, where it would return None. Nothing asks that way.

    `sys.modules["pandas"] = None` would be shorter but does not work: pyarrow
    takes the None for the module and raises AttributeError on `pa.array`.
    """

    @staticmethod
    def find_spec(
        name: str, path: Sequence[str] | None = None, target: ModuleType | None = None
    ) -> None:
        """Refuse `pandas`; leave every other module to the next finder."""
        if name == "pandas":
            raise ModuleNotFoundError("No module named 'pandas'", name="pandas")


# Only where it is the truth: with pandas installed, the tests import it.
if importlib.util.find_spec("pandas") is None:
    sys.meta_path.insert(0, _NoPandas)

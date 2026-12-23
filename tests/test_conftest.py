"""Tests for the suite's own `conftest.py`: the `import pandas` hook."""

from __future__ import annotations

import sys

import pytest


def _import_error() -> ModuleNotFoundError:
    """What `import pandas` raises now."""
    with pytest.raises(ModuleNotFoundError) as raised:
        __import__("pandas")
    return raised.value


def test_pandas_hook_answers_as_the_interpreter_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hook is installed, and Python's own search, without it, ends in the
    same error: the hook saves the search and changes no answer."""
    hooked = _import_error()
    others = [
        finder
        for finder in sys.meta_path
        if getattr(finder, "__name__", None) != "_NoPandas"
    ]
    assert len(others) == len(sys.meta_path) - 1

    monkeypatch.setattr(sys, "meta_path", others)
    searched = _import_error()

    assert (str(hooked), hooked.name) == (str(searched), searched.name)

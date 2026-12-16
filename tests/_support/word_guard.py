"""The words forge's own text may not use, and the check that finds them."""

from __future__ import annotations

import re

GUARDED_WORDS = (
    "emit",
    "base layer",
    "sidecar",
    "bundle",
    "tape",
    "horizon",
    "slice",
    "election",
    "elected",
    "surface",
    "sim-time",
    "simulation",
    "simulated",
    "fabricated",
    "reshape",
    "declared",
    "fork",
    "branch",
    "anchor",
    "provenance",
    "build time",
    "kind",
    "ordinal",
    "mint",
    "spine",
    "projection",
    "scenario",
    "grain",
    "composite",
    "engine",
    "lifecycle",
)
"""The words forge's own text may not use: its name for a thing, not the
reader's."""

_GUARD = re.compile(
    r"\b(?:" + "|".join(w.replace(" ", r"\s+") for w in GUARDED_WORDS) + r")\b",
    re.IGNORECASE,
)


def guarded_words(text: str) -> list[str]:
    """The guarded words a text holds.

    Args:
        text: The text to read.

    Returns:
        The words, lowercased, in order: whole words, case ignored, text in
        backticks exempt.
    """
    return [match.lower() for match in _GUARD.findall(re.sub(r"`[^`]*`", "``", text))]

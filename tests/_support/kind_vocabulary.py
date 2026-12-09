"""The kind vocabulary no output name may use: the one home of the rule.

An output name (a table, a topic) is the domain's word, never the engine's.
The example-config guard (`tests/recipes/test_example_configs.py`) and the
preset topic test (`tests/recipes/test_demo_presets.py`) both apply
`kind_vocabulary_violation`, so widening the vocabulary here widens both.
"""

from __future__ import annotations

#: The format-13 kind names, then the engine kinds' bare words and `id`.
KIND_VOCABULARY = frozenset(
    {
        "actor",
        "entity",
        "resource",
        "journey_instance",
        "tick_decision",
        "queue",
        "id",
        "decision",
        "pairing",
    }
)

#: The prefix of every engine kind's contract name.
ENGINE_PREFIX = "engine__"


def kind_vocabulary_violation(word: str) -> str | None:
    """The reason a name word is kind vocabulary, or None when it is not.

    Args:
        word: One output name's word (a table name without its `dim_` /
            `fact_` prefix, a topic's last dotted segment).

    Returns:
        "is the kind vocabulary word '<word>'" when `word` is in
        KIND_VOCABULARY, "starts with the engine prefix 'engine__'" when it
        starts with ENGINE_PREFIX, None otherwise.
    """
    if word in KIND_VOCABULARY:
        return f"is the kind vocabulary word '{word}'"
    if word.startswith(ENGINE_PREFIX):
        return f"starts with the engine prefix '{ENGINE_PREFIX}'"
    return None

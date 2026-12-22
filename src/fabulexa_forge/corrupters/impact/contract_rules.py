"""The contract-rule oracle: which rules the contract states and its
conformance procedure does not check each draft breaks, by `ContractRule`
name.

The one rule left is a holders or waiters interval (`interval_rule`),
evaluated on the post-operation state for the subjects the drafts' acts
reach; no statement when none is reached. See `docs/architecture/corrupters.md`
§ The impact vocabulary.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.corrupters.impact.drafts import ContractRule
from fabulexa_forge.corrupters.impact.interval_rule import interval_rule_drafts

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.corrupters.impact.drafts import ResolutionScope


def contract_rules_broken(
    scope: "ResolutionScope",
) -> "Mapping[int, tuple[ContractRule, ...]]":
    """Every contract rule each draft of one operation breaks.

    Args:
        scope: The operation's resolution scope.

    Returns:
        Draft index to rule names in ContractRule order; a draft that breaks
        none is absent. A fixed number of statements per touched table and
        rule, whatever the draft count.
    """
    drafts = {ContractRule.INTERVAL_WITHIN_HOLDER: interval_rule_drafts(scope)}
    broken: dict[int, tuple[ContractRule, ...]] = {}
    for rule in ContractRule:
        for draft in drafts.get(rule, frozenset()):
            broken[draft] = (*broken.get(draft, ()), rule)
    return broken

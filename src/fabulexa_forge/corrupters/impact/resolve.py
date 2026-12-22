"""The impact resolver: one operation's drafts into defect records.

Every check oracle runs over the operation's resolution scope; a draft some
oracle returns declares those checks, sorted by number; a draft no oracle
returns declares `none`. See
`docs/architecture/corrupters.md` § The impact
model and § The impact vocabulary.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.corrupters.impact.interval_rule import C26Oracle
from fabulexa_forge.corrupters.impact.oracles_history import (
    C6Oracle,
    C11Oracle,
    C13Oracle,
    C21Oracle,
    C22Oracle,
)
from fabulexa_forge.corrupters.impact.oracles_identity import (
    C19Oracle,
    C20Oracle,
    C23Oracle,
    C25Oracle,
)
from fabulexa_forge.corrupters.impact.oracles_references import (
    C17Oracle,
    C18Oracle,
)
from fabulexa_forge.corrupters.impact.oracles_rows import (
    C7Oracle,
    C9Oracle,
    C10Oracle,
    C16Oracle,
    C24Oracle,
)
from fabulexa_forge.corrupters.impact.oracles_structural import C3Oracle, C12Oracle
from fabulexa_forge.corrupters.manifest import DefectRecord

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.impact.drafts import (
        CheckOracle,
        ResolutionScope,
    )
    from fabulexa_forge.corrupters.manifest import ImpactCode

CHECK_ORACLES: tuple[CheckOracle, ...] = (
    C3Oracle(),
    C6Oracle(),
    C7Oracle(),
    C9Oracle(),
    C10Oracle(),
    C11Oracle(),
    C12Oracle(),
    C13Oracle(),
    C16Oracle(),
    C17Oracle(),
    C18Oracle(),
    C19Oracle(),
    C20Oracle(),
    C21Oracle(),
    C22Oracle(),
    C23Oracle(),
    C24Oracle(),
    C25Oracle(),
    C26Oracle(),
)
"""One oracle per CheckCode, in check-number order."""


def resolve_impacts(scope: ResolutionScope) -> tuple[DefectRecord, ...]:
    """Turn one operation's drafts into defect records.

    Runs every check oracle, gives each draft the codes whose oracle returned
    it (in check-number order, the order of CHECK_ORACLES), and each draft no
    oracle returned `none`. Each record carries its draft's class, rule and
    locator.

    Args:
        scope: The operation's resolution scope.

    Returns:
        One DefectRecord per draft, in draft order.
    """
    codes: list[list[ImpactCode]] = [[] for _ in scope.drafts]
    for oracle in CHECK_ORACLES:
        for index in oracle.declaring_drafts(scope):
            codes[index].append(oracle.code)
    for declared in codes:
        if not declared:
            declared.append("none")
    return tuple(
        DefectRecord.model_validate(
            {
                "class": draft.defect_class,
                "rule": draft.rule,
                "impact": impact,
                "location": draft.location,
            }
        )
        for draft, impact in zip(scope.drafts, codes, strict=True)
    )

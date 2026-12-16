"""Defect manifest value and model types.

The manifest side of the corrupter engine's one seam: an operation emits
`DefectRecord`s; `manifest_build.build_defect_manifest` canonicalises and
id-assigns them into a `DefectManifest`. This module owns the frozen,
extra-forbidding models and their parse-time validators — see
`docs/architecture/corrupters.md` § Locators, `RowRef`, and `impact` and § Location and
schema ownership of the manifest.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, get_args

from pydantic import ConfigDict, Field, field_validator, model_validator
from typing_extensions import Self

from fabulexa_forge.config.models import StrictBaseModel
from fabulexa_forge.corrupters.impact.drafts import CheckCode, ContractRule, Sentinel

# ---------------------------------------------------------------------------
# Value types
# ---------------------------------------------------------------------------

ImpactCode = CheckCode | Sentinel
"""A defect's impact entry: a check an operation can break (C3 and C12
structural, from `schema_drift`; the rest semantic), or a sentinel when no
check fires -- `contract-only` (a contract rule the conformance procedure does
not check is broken) or `none` (the stored values are legal and wrong). A
defect's impact is a non-empty set of check codes or exactly one sentinel;
normalize_impact rejects a mix. Every break, structural or semantic, is
declared: the self-check refuses an output failing a code no defect names."""

_CHECK_CODES: frozenset[str] = frozenset(get_args(CheckCode))
_SENTINEL_ORDER: tuple[str, ...] = get_args(Sentinel)
"""The sentinels in impact order: `contract-only` before `none`."""
_IMPACT_CODES: frozenset[str] = _CHECK_CODES | frozenset(_SENTINEL_ORDER)

RowCategory = Literal["records", "history", "membership"]
"""The row-identity scheme a RowRef uses -- a RowRef tag, not a base table
category: `history` tags the fixed-category `history` table's five-column tick
identity, while `records` and `membership` tag those categories' identity
prefixes."""

DEFECT_MANIFEST_VERSION = 4
"""The manifest's own schema version (independent of base_format_version), a
code constant stamped by build_defect_manifest -- never a caller input."""

# A non-empty lower_snake_case identifier: a leading letter, single-underscore-
# separated segments, no leading/trailing/double underscore -- the defect_class
# shape (below).
IDENTIFIER_PATTERN = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"
_IDENTIFIER_RE = re.compile(rf"^{IDENTIFIER_PATTERN}$")

ROW_REF_KEYS: dict[RowCategory, tuple[str, ...]] = {
    "records": ("fork_path", "record_id"),
    "history": ("fork_path", "kind", "record_id", "property", "sim_time"),
    "membership": ("fork_path", "record_id", "join_index"),
}
"""Each RowRef category's identity-prefix columns, in order -- the contract's row
key per category (a membership row by its owner's `join_index`)."""


def impact_rank(code: str) -> tuple[int, int]:
    """One impact entry's position in impact order: check codes by number,
    then the sentinels after every code, `contract-only` before `none`.

    Args:
        code: An ImpactCode.

    Returns:
        `(0, number)` for a check code, `(1, position)` for a sentinel.
    """
    if code in _CHECK_CODES:
        return (0, int(code[1:]))
    return (1, _SENTINEL_ORDER.index(code))


def normalize_impact(v: object) -> tuple[ImpactCode, ...]:
    """Validate and canonicalise an impact set.

    Args:
        v: The declared codes (a list or tuple of ImpactCode strings).

    Returns:
        Check codes sorted by number and de-duplicated, or a one-element
        sentinel tuple.

    Raises:
        ValueError: v is not a list or tuple; is empty; holds an entry that is
            not an ImpactCode; mixes a sentinel with a check code; or holds
            both sentinels.
    """
    if not isinstance(v, (list, tuple)):
        raise ValueError("impact must be a list of ImpactCode values")
    if not v:
        raise ValueError("impact must be non-empty")
    unknown = [code for code in v if code not in _IMPACT_CODES]
    if unknown:
        raise ValueError(f"impact holds entries that are not ImpactCode: {unknown}")
    codes: list[ImpactCode] = sorted(set(v), key=impact_rank)
    if len(codes) > 1 and any(code in _SENTINEL_ORDER for code in codes):
        raise ValueError(
            "impact cannot mix a sentinel ('contract-only', 'none') with a check "
            f"code or with the other sentinel; got {codes}"
        )
    return tuple(codes)


# ---------------------------------------------------------------------------
# RowRef and Locator
# ---------------------------------------------------------------------------


class RowRef(StrictBaseModel):
    """A base row's structural identity, as codec-text key/value pairs."""

    model_config = ConfigDict(frozen=True)
    category: RowCategory
    keys: tuple[tuple[str, str], ...]

    @model_validator(mode="after")
    def check_rowref_matches_category(self) -> Self:
        """RowRef.keys column names equal the category's identity prefix, in
        order: records -> (fork_path, record_id); history -> (fork_path,
        kind, record_id, property, sim_time); membership -> (fork_path,
        record_id, join_index)."""
        expected = ROW_REF_KEYS[self.category]
        actual = tuple(name for name, _ in self.keys)
        if actual != expected:
            raise ValueError(
                f"RowRef.keys column names {actual} do not match category "
                f"{self.category!r} prefix {expected}"
            )
        return self


class ColumnLocator(StrictBaseModel):
    """Locates a defect at whole-column granularity (dropped/renamed/retyped)."""

    model_config = ConfigDict(frozen=True)
    kind: Literal["column"]
    table: str
    column: str


class RowLocator(StrictBaseModel):
    """Locates a defect at whole-row granularity (an injected duplicate row)."""

    model_config = ConfigDict(frozen=True)
    kind: Literal["row"]
    table: str
    row: RowRef


class CellLocator(StrictBaseModel):
    """Locates a defect at single-cell granularity (a nulled/overwritten cell)."""

    model_config = ConfigDict(frozen=True)
    kind: Literal["cell"]
    table: str
    row: RowRef
    column: str


Locator = Annotated[
    ColumnLocator | RowLocator | CellLocator,
    Field(discriminator="kind"),
]
"""A base coordinate at one of three granularities: column, row, or cell."""


# ---------------------------------------------------------------------------
# OrphanKeyModel
# ---------------------------------------------------------------------------


class OrphanKeyModel(StrictBaseModel):
    """A defect's orphan key, as defects.json carries it: the keys of the id it
    orphans, equal to the `forge_corruption` `orphan_keys` entry for
    `(kind, record_id)`: the run's, or, for a history value that lands on an id
    an earlier run orphaned, that run's (`docs/architecture/defect-visibility.md`
    § What `defects.json` promises a grader)."""

    model_config = ConfigDict(frozen=True)
    kind: str
    record_id: str
    record_index: int
    presentation_id: str | int | None = None
    """An int under an integer `presentation_id` type, else a str; omitted from
    the written JSON when None (the kind carries none, or none could be made)."""


# ---------------------------------------------------------------------------
# DefectRecord / ManifestDefect
# ---------------------------------------------------------------------------


class DefectRecord(StrictBaseModel):
    """One declared defect, as emitted by an operation (before id assignment).

    Fields:
        defect_class: The class tag (non-empty lower_snake_case identifier).
            Serialized on disk as the JSON key `class` via a pydantic field
            alias (alias="class", populate_by_name=True): both spellings
            validate on read-back, and `model_dump(by_alias=True)` /
            `model_json_schema(by_alias=True)` key on `class`.
        rule: The config operation's label that requested this injection (its
            `name`, or the "{kind}#{index}" fallback).
        impact: The conformance checks this defect breaks, or one sentinel
            when it breaks none; non-empty.
        contract_rules: The contract rules this defect breaks that no
            conformance check reads, in ContractRule order, without repeats:
            present whenever impact is `contract-only`, and beside check codes
            when it breaks both; None, and then omitted from the written JSON,
            when it breaks none. Not part of defect_id, canonical order or
            counts.
        location: The base coordinate where the defect was injected.
        orphan_key: The keys of the id this defect orphans: present on every
            defect that orphans an id whose kind has a records table, and equal
            to the `orphan_keys` entry for its `(kind, record_id)`: the run's,
            or, for a history value that lands on an id an earlier run
            orphaned, that run's. That is every records `deleted_row` whose
            record_id names no row of the kind after the run, and every defect
            whose reference id, in a cell or a history value, was rewritten to
            one that names no record. None on every other defect, and then
            omitted from the written JSON. Not part of defect_id, canonical
            order or counts.
    """

    model_config = ConfigDict(frozen=True)
    defect_class: str = Field(alias="class")
    rule: str
    impact: tuple[ImpactCode, ...]
    contract_rules: tuple[ContractRule, ...] | None = None
    location: Locator
    orphan_key: OrphanKeyModel | None = None

    @field_validator("impact", mode="before")
    @classmethod
    def check_impact(cls, v: object) -> tuple[ImpactCode, ...]:
        """impact is a non-empty set of check codes or exactly one sentinel,
        normalized by normalize_impact."""
        return normalize_impact(v)

    @model_validator(mode="after")
    def check_class_tag_shape(self) -> Self:
        """defect_class is a non-empty lower_snake_case identifier matching
        `^[a-z][a-z0-9]*(_[a-z0-9]+)*$` -- a leading letter, single-
        underscore-separated segments, no leading/trailing/double
        underscore."""
        if not _IDENTIFIER_RE.match(self.defect_class):
            raise ValueError(
                f"defect_class {self.defect_class!r} is not a non-empty "
                "lower_snake_case identifier"
            )
        return self

    @model_validator(mode="after")
    def check_contract_rules(self) -> Self:
        """contract_rules, when present, is non-empty, in ContractRule order
        and without repeats; it is present when impact is `contract-only` and
        absent when impact is `none`."""
        rules = self.contract_rules
        if rules is None:
            if self.impact == ("contract-only",):
                raise ValueError("impact 'contract-only' requires contract_rules")
            return self
        if self.impact == ("none",):
            raise ValueError("impact 'none' cannot carry contract_rules")
        if not rules or rules != tuple(rule for rule in ContractRule if rule in rules):
            raise ValueError(
                "contract_rules must be non-empty, in ContractRule order and "
                f"without repeats; got {[rule.value for rule in rules]}"
            )
        return self


class ManifestDefect(DefectRecord):
    """A DefectRecord after the engine assigns its deterministic id."""

    defect_id: str


# ---------------------------------------------------------------------------
# DefectManifest
# ---------------------------------------------------------------------------


class DefectSource(StrictBaseModel):
    """Stable identity of the input base emit this manifest describes."""

    model_config = ConfigDict(frozen=True)
    sidecar_sha256: str
    base_format_version: int


class DefectCounts(StrictBaseModel):
    """Derived summary; must equal the aggregation of `defects`.

    by_class partitions defects -- each defect has exactly one class, so
    sum(by_class.values()) == len(defects). by_impact counts code
    occurrences: a defect with a multi-code impact (e.g. ["C6", "C7"]) adds +1
    to each code it names, so sum(by_impact.values()) >= len(defects).
    """

    model_config = ConfigDict(frozen=True)
    by_class: dict[str, int]
    by_impact: dict[str, int]


class DefectManifest(StrictBaseModel):
    """The full defect manifest serialized to defects.json.

    Fields:
        defect_manifest_version: Our schema version (independent of the base
            format version), supplied by build_defect_manifest from the
            module constant DEFECT_MANIFEST_VERSION -- a code constant, not a
            caller input.
        source: Identity of the input base emit.
        config_fingerprint: SHA-256 of the canonicalized corrupter config.
        code_version: The fabulexa-export package version string.
        counts: Derived per-class and per-impact totals.
        defects: The canonically ordered, id-assigned defect records.
    """

    model_config = ConfigDict(frozen=True)
    defect_manifest_version: int
    source: DefectSource
    config_fingerprint: str
    code_version: str
    counts: DefectCounts
    defects: tuple[ManifestDefect, ...]

    @model_validator(mode="after")
    def check_counts_match(self) -> Self:
        """counts equals the aggregation of defects: by_class partitions the
        records (sum == len(defects)); by_impact tallies each impact-code
        occurrence (sum >= len(defects)). Enforced on every construction
        path, so a hand-assembled or round-tripped manifest cannot carry
        stale counts."""
        expected_by_class: dict[str, int] = {}
        expected_by_impact: dict[str, int] = {}
        for defect in self.defects:
            expected_by_class[defect.defect_class] = (
                expected_by_class.get(defect.defect_class, 0) + 1
            )
            for code in defect.impact:
                expected_by_impact[code] = expected_by_impact.get(code, 0) + 1
        if self.counts.by_class != expected_by_class:
            raise ValueError(
                "counts.by_class does not match the aggregation of defects: "
                f"expected {expected_by_class}, got {self.counts.by_class}"
            )
        if self.counts.by_impact != expected_by_impact:
            raise ValueError(
                "counts.by_impact does not match the aggregation of "
                f"defects: expected {expected_by_impact}, got "
                f"{self.counts.by_impact}"
            )
        return self

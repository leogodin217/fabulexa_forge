"""Tests for defect manifest canonicalisation, id assignment, and the
byte-deterministic defects.json serializer."""

from __future__ import annotations

import random
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.corrupters.impact.drafts import ContractRule
from fabulexa_forge.corrupters.manifest import (
    DefectManifest,
    DefectRecord,
    DefectSource,
    OrphanKeyModel,
)
from fabulexa_forge.corrupters.manifest_build import (
    build_defect_manifest,
    derive_defect_id,
    write_defect_manifest,
)
from fabulexa_forge.errors import CorruptError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.corrupters.manifest import RowCategory

_SOURCE = DefectSource(
    sidecar_sha256="a" * 64, base_format_version=SUPPORTED_BASE_FORMAT_VERSION
)
_CONFIG_FINGERPRINT = "b" * 64
_CODE_VERSION = "0.0.1"
_TABLES: dict[str, RowCategory] = {
    "records__patient": "records",
    "records__engine__decision": "records",
    "membership__bed__capacity__holders": "membership",
    "history": "history",
}
"""A source sidecar's table registry: each name with its RowRef category."""


def _column_locator(
    table: str = "records__patient", column: str = "prop__email"
) -> dict[str, object]:
    return {"kind": "column", "table": table, "column": column}


def _row_locator(
    table: str = "records__patient",
    category: str = "records",
    record_id: str = "r1",
) -> dict[str, object]:
    return {
        "kind": "row",
        "table": table,
        "row": {
            "category": category,
            "keys": [["fork_path", "trunk"], ["record_id", record_id]],
        },
    }


def _record(**overrides: object) -> DefectRecord:
    kwargs: dict[str, object] = {
        "class": "missing_value",
        "rule": "null_patient_email",
        "impact": ["C6"],
        "location": _column_locator(),
    }
    kwargs.update(overrides)
    return DefectRecord.model_validate(kwargs)


def _build(
    records: list[DefectRecord], tables: Mapping[str, RowCategory] = _TABLES
) -> DefectManifest:
    return build_defect_manifest(
        source=_SOURCE,
        config_fingerprint=_CONFIG_FINGERPRINT,
        code_version=_CODE_VERSION,
        records=records,
        tables=tables,
    )


# ---------------------------------------------------------------------------
# Canonical order
# ---------------------------------------------------------------------------


def test_canonical_order_by_impact_when_otherwise_identical() -> None:
    """Records differing only in impact order deterministically by impact."""
    a = _record(impact=["C7"])
    b = _record(impact=["C6"])
    manifest = _build([a, b])
    assert [d.impact for d in manifest.defects] == [("C6",), ("C7",)]


def test_canonical_order_compares_impacts_as_sequences() -> None:
    """Impacts compare as sequences in impact order: check codes by number (C6
    before C10 before C17, a prefix before its extension), then the sentinels
    after every code, `contract-only` before `none`."""
    impacts = [["none"], ["C17"], ["C6", "C10"], ["C10"], ["C6"]]
    contract_only = _record(
        impact=["contract-only"], contract_rules=[ContractRule.HISTORY_VALUE_CHANGES]
    )
    manifest = _build([contract_only, *(_record(impact=impact) for impact in impacts)])
    assert [d.impact for d in manifest.defects] == [
        ("C6",),
        ("C6", "C10"),
        ("C10",),
        ("C17",),
        ("contract-only",),
        ("none",),
    ]


def test_impact_sequence_order_places_c6_before_c6_c10() -> None:
    """The doc's swap case: of two defects sharing (class, rule, locator),
    `{C6}` takes ordinal 0 and `{C6, C10}` ordinal 1 -- version 1's text order
    put `("C10", "C6")` first, so their defect_ids swap between versions."""
    with_c10 = _record(impact=["C6", "C10"])
    c6_only = _record(impact=["C6"])
    manifest = _build([with_c10, c6_only])
    ids_by_impact = {d.impact: d.defect_id for d in manifest.defects}
    assert [d.impact for d in manifest.defects] == [("C6",), ("C6", "C10")]
    assert ids_by_impact[("C6",)] == derive_defect_id(c6_only, 0)
    assert ids_by_impact[("C6", "C10")] == derive_defect_id(with_c10, 1)


def test_identical_records_get_sequential_ordinals_and_distinct_ids() -> None:
    """N identical records get ordinals 0..N-1 and distinct defect_ids."""
    records = [_record() for _ in range(3)]
    manifest = _build(records)
    ids = [d.defect_id for d in manifest.defects]
    assert len(ids) == 3
    assert len(set(ids)) == 3


def test_input_order_of_records_irrelevant_to_output_bytes(tmp_path: Path) -> None:
    """Shuffling the input records list yields byte-identical defects.json."""
    records = [_record(rule=f"rule_{i}") for i in range(5)]
    shuffled = list(records)
    rng = random.Random(7)
    rng.shuffle(shuffled)

    manifest_a = _build(records)
    manifest_b = _build(shuffled)

    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    out_a.mkdir()
    out_b.mkdir()
    path_a = write_defect_manifest(manifest_a, out_a)
    path_b = write_defect_manifest(manifest_b, out_b)
    assert path_a.read_bytes() == path_b.read_bytes()


# ---------------------------------------------------------------------------
# derive_defect_id
# ---------------------------------------------------------------------------


def test_derive_defect_id_omits_impact() -> None:
    """Two records sharing (class, rule, locator) but differing in impact
    still get distinct ids, disambiguated via the occurrence ordinal."""
    a = _record(impact=["C6"])
    b = _record(impact=["C7"])
    manifest = _build([a, b])
    ids = {d.defect_id for d in manifest.defects}
    assert len(ids) == 2


def test_derive_defect_id_deterministic() -> None:
    """derive_defect_id is a pure function of its inputs."""
    record = _record()
    assert derive_defect_id(record, 0) == derive_defect_id(record, 0)
    assert derive_defect_id(record, 0) != derive_defect_id(record, 1)


def test_orphan_key_is_outside_identity_order_and_counts() -> None:
    """Claim 7: two runs whose records are equal but for one record's
    `orphan_key` get the same defect_ids, canonical order and counts; the
    built defect carries the key."""
    key = OrphanKeyModel(kind="patient", record_id="r1", record_index=0)
    others = [_record(rule="a_rule"), _record(rule="z_rule")]
    deleted = _record(
        **{"class": "deleted_row"},
        rule="m_rule",
        impact=["contract-only"],
        contract_rules=[ContractRule.RECORD_INDEX_DENSE],
        location=_row_locator(),
    )

    plain = _build([*others, deleted])
    keyed = _build([*others, deleted.model_copy(update={"orphan_key": key})])

    assert [d.defect_id for d in keyed.defects] == [d.defect_id for d in plain.defects]
    assert [d.rule for d in keyed.defects] == [d.rule for d in plain.defects]
    assert keyed.counts == plain.counts
    assert {d.rule: d.orphan_key for d in keyed.defects} == {
        "a_rule": None,
        "m_rule": key,
        "z_rule": None,
    }


def test_contract_rules_are_outside_identity_order_and_counts() -> None:
    """Records that name contract rules beside their codes, and the same
    records with the member stripped, get the same defect_ids, canonical order
    and counts, two of them apart only by their rules included; the built
    defects carry the rules."""
    time, value = (
        (ContractRule.HISTORY_TIME_INCREASES,),
        (ContractRule.HISTORY_VALUE_CHANGES,),
    )
    named = [
        _record(rule="z_rule", contract_rules=time),
        _record(rule="m_rule", contract_rules=value),
        _record(rule="m_rule", contract_rules=time),
        _record(rule="a_rule"),
    ]
    stripped = [record.model_copy(update={"contract_rules": None}) for record in named]

    with_rules, without = _build(named), _build(stripped)

    assert [d.defect_id for d in with_rules.defects] == [
        d.defect_id for d in without.defects
    ]
    assert with_rules.counts == without.counts
    assert [(d.rule, d.contract_rules) for d in with_rules.defects] == [
        ("a_rule", None),
        ("m_rule", value),
        ("m_rule", time),
        ("z_rule", time),
    ]
    assert [(d.rule, d.contract_rules) for d in without.defects] == [
        ("a_rule", None),
        ("m_rule", None),
        ("m_rule", None),
        ("z_rule", None),
    ]


# ---------------------------------------------------------------------------
# Build invariants
# ---------------------------------------------------------------------------


def test_locator_naming_absent_table_raises_corrupt_error() -> None:
    """KnownLocatorTable: a locator whose table is not a table of the source
    sidecar is refused with CorruptError (claim 28's refusal half)."""
    record = _record(location=_column_locator(table="records__ward"))
    with pytest.raises(CorruptError, match="records__ward"):
        _build([record])


@pytest.mark.parametrize(
    "table", ["records__engine__decision", "membership__bed__capacity__holders"]
)
def test_double_underscore_table_names_accepted(table: str) -> None:
    """KnownLocatorTable reads the registry, never parses the name: a
    `__`-bearing table of the source sidecar is accepted."""
    record = _record(location=_column_locator(table=table))
    manifest = _build([record])
    assert [d.location.table for d in manifest.defects] == [table]


def test_rowref_category_table_mismatch_raises_corrupt_error() -> None:
    """RowRefCategoryMatchesTable: a membership RowRef on a records table is
    refused with CorruptError. The RowRef's own keys are self-consistent with
    its declared category; it is the table's sidecar category that differs."""
    record = _record(
        **{"class": "duplicate_row"},
        impact=["contract-only"],
        contract_rules=[ContractRule.ONE_ROW_PER_RECORD],
        location={
            "kind": "row",
            "table": "records__patient",
            "row": {
                "category": "membership",
                "keys": [
                    ["fork_path", "trunk"],
                    ["record_id", "r1"],
                    ["join_index", "0"],
                ],
            },
        },
    )
    with pytest.raises(CorruptError, match="does not match table 'records__patient'"):
        _build([record])


def test_duplicate_defect_id_raises_corrupt_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The UniqueDefectId guard raises CorruptError on an id collision.

    A genuine collision needs two SHA-256 payloads hashing identically, so the
    guard is forced synthetically: derive_defect_id is monkeypatched to a
    constant, making the second record's id collide with the first's."""
    from fabulexa_forge.corrupters import manifest_build as manifest_build_module

    monkeypatch.setattr(
        manifest_build_module,
        "derive_defect_id",
        lambda record, ordinal: "0" * 64,
    )
    with pytest.raises(CorruptError, match="duplicate defect_id"):
        _build([_record(), _record()])


def test_known_records_table_accepted() -> None:
    """A row locator on a known records table with a matching category builds
    cleanly."""
    record = _record(
        **{"class": "duplicate_row"},
        impact=["contract-only"],
        contract_rules=[ContractRule.ONE_ROW_PER_RECORD],
        location=_row_locator(table="records__patient", category="records"),
    )
    manifest = _build([record])
    assert len(manifest.defects) == 1


# ---------------------------------------------------------------------------
# write_defect_manifest
# ---------------------------------------------------------------------------


def test_write_defect_manifest_is_byte_deterministic(tmp_path: Path) -> None:
    """Writing the same manifest twice produces byte-identical files."""
    manifest = _build([_record()])
    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    out_a.mkdir()
    out_b.mkdir()
    path_a = write_defect_manifest(manifest, out_a)
    path_b = write_defect_manifest(manifest, out_b)
    assert path_a.read_bytes() == path_b.read_bytes()


def test_write_defect_manifest_sorted_keys_and_trailing_newline(tmp_path: Path) -> None:
    """The written file has sorted keys, compact separators, and a trailing
    newline."""
    manifest = _build([_record()])
    path = write_defect_manifest(manifest, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert not text.endswith("\n\n")
    assert ", " not in text
    assert ": " not in text
    keys_in_order = [
        "code_version",
        "config_fingerprint",
        "counts",
        "defect_manifest_version",
    ]
    positions = [text.index(f'"{key}"') for key in keys_in_order]
    assert positions == sorted(positions)

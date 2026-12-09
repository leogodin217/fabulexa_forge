"""Tests for the conformance fixtures: the spanning positive fixture passes every
check `validate` returns, and each `SPANNING_VARIANTS` entry fails exactly its
expected check set.

Dogfoods the reader (open_emit, conformance) against the built fixtures.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.reader import conformance, open_emit

from ._spanning_variants import SPANNING_VARIANTS
from .test_conformance_structural import _VALIDATE_IDS

if TYPE_CHECKING:
    from pathlib import Path

    from ._spanning_variants import SpanningVariant


def _variant_id(variant: SpanningVariant) -> str:
    """The pytest id of a variant: its defect name."""
    return variant.defect.name


class TestSpanningConformance:
    """The spanning positive fixture is conformant (the carried sprint gate)."""

    def test_spanning_passes_every_check(self, base_fixtures: dict[str, Path]) -> None:
        """validate(spanning) is ok: every result passed with no message."""
        with open_emit(base_fixtures["spanning"]) as emit:
            report = conformance.validate(emit)
        failing = [r for r in report.results if not r.passed or r.messages]
        assert report.ok
        assert failing == []

    def test_report_spans_c1_to_c20(self, base_fixtures: dict[str, Path]) -> None:
        """validate(spanning) reports exactly C1..C13 then C15..C20, all passed."""
        with open_emit(base_fixtures["spanning"]) as emit:
            report = conformance.validate(emit)
        assert tuple(r.check for r in report.results) == _VALIDATE_IDS
        assert all(r.passed for r in report.results)


@pytest.mark.parametrize("variant", SPANNING_VARIANTS, ids=_variant_id)
class TestVariants:
    """Each negative variant opens and fails exactly its expected checks."""

    def test_variant_fails_exactly_its_checks(
        self, variant: SpanningVariant, base_fixtures: dict[str, Path]
    ) -> None:
        """The set of failed check ids equals variant.fails."""
        with open_emit(base_fixtures[variant.defect.name]) as emit:
            report = conformance.validate(emit)
        failed = {r.check for r in report.results if not r.passed}
        assert failed == variant.fails, (variant.clause, report.results)

    def test_variant_opens(
        self, variant: SpanningVariant, base_fixtures: dict[str, Path]
    ) -> None:
        """open_emit accepts the variant; validate, not the reader, judges it."""
        with open_emit(base_fixtures[variant.defect.name]) as emit:
            assert emit.sidecar.base_format_version == SUPPORTED_BASE_FORMAT_VERSION

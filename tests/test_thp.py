"""Tests for the transparent-huge-page mode reader (`fabulexa_forge._thp`)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge._thp import selected_thp_mode

if TYPE_CHECKING:
    from pathlib import Path


def test_selected_thp_mode_reads_the_bracketed_mode(tmp_path: Path) -> None:
    """The selected mode is the bracketed word; a missing file is None."""
    setting = tmp_path / "enabled"
    setting.write_text("always [madvise] never\n", encoding="utf-8")

    assert selected_thp_mode(setting) == "madvise"
    assert selected_thp_mode(tmp_path / "absent") is None

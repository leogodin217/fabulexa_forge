"""Shaped playback open on a bundle `corrupt` marked (decision 13).

A table the marked bundle omits (its `key` loses a column) is left out of
`tables()`, as `window()` and `state()` never deliver it; the same config on
the unmarked copy raises today's error.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from _support.notices import discard_notice_sink

from exporters._corrupted_bundles import (
    KEYED_ON_PAYLOAD,
    build_bed_bundles,
    unmarked_copy,
)
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.playback.shaped import ShapedTableDecl, open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def name_dropped(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bed world with `patient.prop__name` dropped (marked)."""
    return build_bed_bundles(tmp_path_factory.mktemp("bed_bundles"))[
        "patient_name_dropped"
    ]


def _keyed_on_payload() -> ExportConfig:
    return ExportConfig.model_validate(yaml.safe_load(KEYED_ON_PAYLOAD))


def test_tables_omits_a_table_the_marked_bundle_omits(name_dropped: Path) -> None:
    """`dim_patient_by_name`, keyed on the dropped `prop__name`, is absent
    from `tables()`; the intact dims remain, in declaration order."""
    with open_emit(name_dropped) as emit:
        head = open_shaped_playback(
            emit, _keyed_on_payload(), None, discard_notice_sink, supplements=()
        )

        assert head.tables() == (
            ShapedTableDecl(name="dim_patient", window_delivery="snapshot"),
            ShapedTableDecl(name="dim_bed", window_delivery="snapshot"),
        )


def test_open_on_unmarked_copy_raises_as_today(name_dropped: Path) -> None:
    """The same config on the unmarked copy raises today's error."""
    with (
        open_emit(unmarked_copy(name_dropped)) as emit,
        pytest.raises(ExportError) as excinfo,
    ):
        open_shaped_playback(
            emit, _keyed_on_payload(), None, discard_notice_sink, supplements=()
        )

    assert type(excinfo.value) is ExportError
    assert str(excinfo.value) == (
        "column 'prop__name' not found on source of table 'dim_patient_by_name'"
    )

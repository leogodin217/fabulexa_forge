"""Source export of a bundle `corrupt` marked (Decision 25).

On a marked bundle (`base.json` carries `forge_corruption`) a column a source
config names but the bundle lacks is one `column-absent-from-corrupted-bundle`
notice per (bundle table, column, config site), resolved per the spec's source
rows: a state table's `columns` or `ignore` entry is omitted, a `rename` /
`render` entry is dropped, a table or event-source `where` matches no row, and
an event source's `only` / `ignore` entry contributes no update. On the same bundle
with the marker removed every config raises exactly today's error (claim 50);
today's texts were probed on the sprint's start commit.

Bundles come from `_corrupted_bundles` (real `corrupt` runs). The configs are
hand-written (decision 17): the source proposal names no column, so it
exports each drifted bundle with no notice.

Copy order (sprint decision 8): the bed world with `records__team` `t001`
duplicated (`_support.copy_order`, exactly and under a `typo`) exports under
the source proposal byte-identically to its twin with every `records__*`
table physically reversed, run after run.
"""

from __future__ import annotations

import csv
import json
from functools import partial
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.copy_order import (
    COPY_BUNDLES,
    copy_order_differences,
    write_copy_order_bundles,
)
from _support.notices import RecordingNoticeSink, discard_notice_sink

from exporters._corrupted_bundles import (
    SPANNING_DRIFTS,
    build_bed_bundles,
    build_spanning_bundles,
    unmarked_copy,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.init import generate_source_init_config
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    Notice,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_NOTICE_TEXT = (
    "table '{table}': column '{column}' is named by {site} but is absent from"
    " this corrupted bundle (base.json carries forge_corruption: a corrupt run"
    " dropped or renamed it, or the config misspells it); {result}"
)
"""The spec's notice message, verbatim."""

_OMITTED = "omitted from the output"
_ENTRY_DROPPED = "the entry is dropped; the rest of the map applies"
_NO_ROW = "the predicate matches no row"
_NO_UPDATE = "it contributes no update"

_SPANNING_VANISHED: dict[str, tuple[str, str]] = {
    "customer_loyalty_renamed": ("customer", "prop__state__loyalty"),
    "order_fulfilment_run_dropped": ("order", "prop__run__fulfilment"),
    "courier_capacity_units_dropped": ("courier", "prop__capacity__units"),
    "depot_booking_horizon_renamed": ("depot", "prop__booking__horizon"),
    "courier_name_renamed": ("courier", "prop__name"),
}
"""Per drifted spanning bundle: (kind, the column the drift removed or renamed
away)."""

_BED_VANISHED = ("patient", "prop__name")
"""The bed world's `patient_name_dropped` bundle: (kind, vanished column)."""

_MISSPELT = ("patient", "prop__nmae")
"""A misspelling of the bed world's `patient.prop__name`."""

# ---------------------------------------------------------------------------
# Configs (`{kind}`, `{column}`, `{bare}` = the column less `prop__`)
# ---------------------------------------------------------------------------

_STATE_AND_ONLY = """
title: Test export
mode: source
source:
  tables:
    - name: {kind}_state
      kind: {kind}
      columns: [created_sim_time, {column}]
      rename: {{{column}: vanished}}
  events:
    name: log
    sources:
      - kind: {kind}
        only: [{bare}]
"""
"""A state table's `columns` and `rename`, and an event source's `only`."""

_WHERES = """
title: Test export
mode: source
source:
  tables:
    - name: {kind}_state
      kind: {kind}
      where: {{{column}: x}}
  events:
    name: log
    sources:
      - kind: {kind}
        where: {{{column}: x}}
"""
"""A table `where` and an event-source `where`."""

_ONLY = """
title: Test export
mode: source
source:
  tables: []
  events:
    name: log
    sources:
      - kind: {kind}
        only: [{bare}]
"""
"""An event source's `only`."""

_IGNORE = """
title: Test export
mode: source
source:
  tables: []
  events:
    name: log
    sources:
      - kind: {kind}
        ignore: [{bare}]
"""
"""An event source's `ignore`."""

_TABLE_IGNORE = """
title: Test export
mode: source
source:
  tables:
    - name: {kind}_state
      kind: {kind}
      ignore: [{column}]
"""
"""A state table's `ignore`."""

_RENDER = """
title: Test export
mode: source
source:
  tables:
    - name: {kind}_state
      kind: {kind}
      render:
        {column}: {{date_parse: "%Y-%m-%d"}}
"""
"""A state table's `render` election."""

_EVENT_RENDER = """
title: Test export
mode: source
source:
  events:
    name: log
    sources:
      - kind: {kind}
        render:
          {bare}: {{date_parse: "%Y-%m-%d"}}
"""
"""An events source's `render` election."""

_STATE_COLUMN_ERROR = (
    "SourceColumnUnresolved",
    "table '{kind}_state': '{column}' not a column of its source",
)
_EVENT_FIELD_ERROR = (
    "SourceColumnUnresolved",
    "events source #1: '{bare}' not a column of its source",
)
_TABLE_WHERE_ERROR = (
    "SourceWhereColumnUnresolved",
    "table '{kind}_state': where key '{column}' is not a records column of kind"
    " '{kind}' that row selection can read",
)

_TODAYS_ERRORS: dict[str, tuple[str, str]] = {
    _STATE_AND_ONLY: _STATE_COLUMN_ERROR,
    _WHERES: _TABLE_WHERE_ERROR,
    _ONLY: _EVENT_FIELD_ERROR,
    _IGNORE: _EVENT_FIELD_ERROR,
    _RENDER: _STATE_COLUMN_ERROR,
    _EVENT_RENDER: _EVENT_FIELD_ERROR,
}
"""Per config: today's (exception class, message template) on a bundle
lacking its column."""

_CONFIG_IDS = ["state_and_only", "wheres", "only", "ignore", "render", "event_render"]

_STATE_COLUMN_PREFIX = "prop__state__"
"""A lifecycle's state column: a `where` key naming one is refused with
`StateColumnAsWhereKey` before the absent-key rule (Claim 10)."""

_WHERE_DRIFTS = [
    name
    for name, (_, column) in _SPANNING_VANISHED.items()
    if not column.startswith(_STATE_COLUMN_PREFIX)
]
_STATE_WHERE_DRIFTS = [name for name in _SPANNING_VANISHED if name not in _WHERE_DRIFTS]

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spanning_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each `SPANNING_DRIFTS` bundle."""
    return build_spanning_bundles(tmp_path_factory.mktemp("spanning_bundles"))


@pytest.fixture(scope="module")
def bed_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean bed world (`clean`) and each `BED_DRIFTS` bundle."""
    root = tmp_path_factory.mktemp("bed_bundles")
    return {"clean": root / "clean", **build_bed_bundles(root)}


@pytest.fixture(scope="module")
def unmarked(
    spanning_bundles: dict[str, Path], bed_bundles: dict[str, Path]
) -> dict[str, Path]:
    """Bundle name -> its unmarked copy, for every drifted bundle."""
    marked = {**spanning_bundles, **bed_bundles}
    return {
        name: unmarked_copy(path) for name, path in marked.items() if name != "clean"
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fill(template: str, kind: str, column: str) -> str:
    """`template` with `{kind}`, `{column}` and `{bare}` filled."""
    return template.format(kind=kind, column=column, bare=column.removeprefix("prop__"))


def _config(template: str, kind: str, column: str) -> ExportConfig:
    """`template` filled for (`kind`, `column`), validated."""
    return ExportConfig.model_validate(yaml.safe_load(_fill(template, kind, column)))


def _absent(kind: str, column: str, site: str, result: str) -> Notice:
    """The expected absent-column notice on `records__<kind>`."""
    return Notice(
        code=COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
        message=_NOTICE_TEXT.format(
            table=f"records__{kind}", column=column, site=site, result=result
        ),
    )


def _export(bundle: Path, config: ExportConfig, out: Path) -> list[Notice]:
    """Export `config` over `bundle` to CSV under `out` (created).

    Args:
        bundle: The emit or bundle directory.
        config: The export config (mode='source').
        out: The output directory (created when absent).

    Returns:
        The column-absent notices the export delivered, in order.
    """
    out.mkdir(parents=True, exist_ok=True)
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, "csv", anchor, sink, None)
    return [
        notice
        for notice in sink.notices
        if notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ]


def _expected_error(template: str, kind: str, column: str) -> tuple[str, str]:
    """The (exception class name, message) `template` raises over a bundle
    lacking `column`: today's error, except a `where` on a lifecycle's state
    column, refused by name with `StateColumnAsWhereKey` (Claim 10)."""
    if template is _WHERES and column.startswith(_STATE_COLUMN_PREFIX):
        lifecycle = column.removeprefix(_STATE_COLUMN_PREFIX)
        return (
            "StateColumnAsWhereKey",
            f"source.tables[{kind}_state].where.{column}: select the state of"
            f" lifecycle '{lifecycle}' with `state: {{{lifecycle}: …}}`",
        )
    error_class, message = _TODAYS_ERRORS[template]
    return error_class, _fill(message, kind, column)


def _raised(bundle: Path, config: ExportConfig, out: Path) -> tuple[str, str]:
    """The (exception class name, message) the export of `config` over
    `bundle` raises."""
    with pytest.raises(Exception) as excinfo:  # noqa: PT011 - the class is asserted
        _export(bundle, config, out)
    return type(excinfo.value).__name__, str(excinfo.value)


def _rows(path: Path) -> list[dict[str, str]]:
    """A CSV's rows."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _header(path: Path) -> list[str]:
    """A CSV's header."""
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def _changed_properties(log: Path) -> set[str]:
    """Every property any event in the log's `changes` carries."""
    return {name for row in _rows(log) for name in json.loads(row["changes"] or "{}")}


def test_spanning_drift_names_are_the_fixture_drifts() -> None:
    """The expectation table covers exactly the drifted spanning bundles."""
    assert list(_SPANNING_VANISHED) == list(SPANNING_DRIFTS)


# ---------------------------------------------------------------------------
# Claim 48: a hand config naming each drifted column; the proposal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_hand_config_on_marked_bundle_omits_each_vanished_column(
    name: str, spanning_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """`columns`, `rename` and an event source's `only` naming the vanished
    column export: one notice per site, exact, in order, and no output column
    or event change from the vanished name."""
    kind, column = _SPANNING_VANISHED[name]
    bare = column.removeprefix("prop__")

    notices = _export(
        spanning_bundles[name], _config(_STATE_AND_ONLY, kind, column), tmp_path
    )

    state = f"table '{kind}_state'"
    assert notices == [
        _absent(kind, column, f"{state} (columns)", _OMITTED),
        _absent(kind, column, f"{state} (rename)", _ENTRY_DROPPED),
        _absent(kind, bare, "events source #1 (only)", _NO_UPDATE),
    ]
    header = _header(tmp_path / f"{kind}_state.csv")
    assert not {"vanished", column, bare} & set(header)
    assert bare not in _changed_properties(tmp_path / "log.csv")


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_source_proposal_on_marked_bundle_exports_without_notice(
    name: str, spanning_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The source proposal from the drifted bundle names no vanished column,
    so it exports with no column-absent notice."""
    with open_emit(spanning_bundles[name]) as emit:
        text = generate_source_init_config(emit, discard_notice_sink)
    proposal = tmp_path / "proposal.yaml"
    proposal.write_text(text, encoding="utf-8")

    assert (
        _export(spanning_bundles[name], load_export_config(proposal), tmp_path / "out")
        == []
    )


# ---------------------------------------------------------------------------
# Claim 49: `where` matches no row; `only` / `ignore` contribute no update
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", _WHERE_DRIFTS)
def test_where_on_vanished_column_matches_no_row(
    name: str, spanning_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A table `where` and an event-source `where` on the vanished column:
    each one notice; the state table and the log have zero rows."""
    kind, column = _SPANNING_VANISHED[name]

    notices = _export(spanning_bundles[name], _config(_WHERES, kind, column), tmp_path)

    assert notices == [
        _absent(kind, column, f"table '{kind}_state' (where)", _NO_ROW),
        _absent(kind, column, "events source #1 (where)", _NO_ROW),
    ]
    assert _rows(tmp_path / f"{kind}_state.csv") == []
    assert _rows(tmp_path / "log.csv") == []


@pytest.mark.parametrize("name", _STATE_WHERE_DRIFTS)
def test_where_on_vanished_state_column_is_refused(
    name: str, spanning_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A `where` on a lifecycle's state column is refused by name on the
    marked bundle too, before the absent-key rule (Claim 10)."""
    kind, column = _SPANNING_VANISHED[name]

    raised = _raised(spanning_bundles[name], _config(_WHERES, kind, column), tmp_path)

    assert raised == _expected_error(_WHERES, kind, column)


@pytest.mark.parametrize(("template", "field"), [(_ONLY, "only"), (_IGNORE, "ignore")])
@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_change_scope_on_vanished_column_contributes_no_update(
    name: str,
    template: str,
    field: str,
    spanning_bundles: dict[str, Path],
    tmp_path: Path,
) -> None:
    """An event source's `only` / `ignore` naming the vanished column: one
    notice; no event's `changes` carries it."""
    kind, column = _SPANNING_VANISHED[name]
    bare = column.removeprefix("prop__")

    notices = _export(spanning_bundles[name], _config(template, kind, column), tmp_path)

    assert notices == [_absent(kind, bare, f"events source #1 ({field})", _NO_UPDATE)]
    assert bare not in _changed_properties(tmp_path / "log.csv")


# ---------------------------------------------------------------------------
# Claim 60 (source half): a `render` election on the bed world's dropped name
# ---------------------------------------------------------------------------


def test_render_on_dropped_name_drops_the_entry(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A state table's `render` naming `patient.prop__name` on the
    name-dropped bed bundle exports with its one notice."""
    kind, column = _BED_VANISHED

    notices = _export(
        bed_bundles["patient_name_dropped"], _config(_RENDER, kind, column), tmp_path
    )

    assert notices == [
        _absent(kind, column, f"table '{kind}_state' (render)", _ENTRY_DROPPED)
    ]
    assert column not in _header(tmp_path / f"{kind}_state.csv")


def test_event_source_render_on_dropped_name_drops_the_entry(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """An events source's `render` naming `patient.name` on the name-dropped
    bed bundle exports with its one notice, in place of the refusal an
    unmarked bundle raises."""
    kind, column = _BED_VANISHED

    notices = _export(
        bed_bundles["patient_name_dropped"],
        _config(_EVENT_RENDER, kind, column),
        tmp_path,
    )

    assert notices == [
        _absent(
            kind,
            column.removeprefix("prop__"),
            "events source #1 (render)",
            _ENTRY_DROPPED,
        )
    ]


# ---------------------------------------------------------------------------
# Claim 50: unmarked copies and the clean bed world raise as today
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("template", list(_TODAYS_ERRORS), ids=_CONFIG_IDS)
@pytest.mark.parametrize("name", [*SPANNING_DRIFTS, "patient_name_dropped"])
def test_unmarked_copy_raises_todays_error(
    name: str, template: str, unmarked: dict[str, Path], tmp_path: Path
) -> None:
    """Every config above, on the bundle with its marker removed, raises
    today's error class and message exactly (a `where` on a state column:
    `StateColumnAsWhereKey`)."""
    kind, column = _SPANNING_VANISHED.get(name, _BED_VANISHED)

    raised = _raised(unmarked[name], _config(template, kind, column), tmp_path)

    assert raised == _expected_error(template, kind, column)


@pytest.mark.parametrize("template", list(_TODAYS_ERRORS), ids=_CONFIG_IDS)
def test_misspelt_column_on_clean_bed_world_raises_todays_error(
    template: str, bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A misspelt column on the clean (unmarked) bed world raises as today."""
    kind, column = _MISSPELT
    error_class, message = _TODAYS_ERRORS[template]

    raised = _raised(bed_bundles["clean"], _config(template, kind, column), tmp_path)

    assert raised == (error_class, _fill(message, kind, column))


# ---------------------------------------------------------------------------
# A state table's `ignore` naming the vanished column
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_marked_bundle_ignore_absent_name_notice(
    name: str, spanning_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A state table's `ignore` naming the vanished column on the marked
    bundle: one notice, site `table '<t>' (ignore)`, result "omitted from the
    output"; the export completes, the column absent from the table."""
    kind, column = _SPANNING_VANISHED[name]

    notices = _export(
        spanning_bundles[name], _config(_TABLE_IGNORE, kind, column), tmp_path
    )

    assert notices == [
        _absent(kind, column, f"table '{kind}_state' (ignore)", _OMITTED)
    ]
    header = _header(tmp_path / f"{kind}_state.csv")
    assert "id" in header
    assert column.removeprefix("prop__") not in header


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_unmarked_bundle_ignore_absent_name_refused(
    name: str, unmarked: dict[str, Path], tmp_path: Path
) -> None:
    """The same `ignore` on the bundle with its marker removed raises
    `SourceColumnUnresolved`, naming the table and the entry."""
    kind, column = _SPANNING_VANISHED[name]
    error_class, message = _STATE_COLUMN_ERROR

    raised = _raised(unmarked[name], _config(_TABLE_IGNORE, kind, column), tmp_path)

    assert raised == (error_class, _fill(message, kind, column))


# ---------------------------------------------------------------------------
# Copy order: a duplicated record's copies export in one order (decision 8)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def copy_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The bed world's copy-order bundles and their reversed twins."""
    return write_copy_order_bundles(tmp_path_factory.mktemp("copy_order"))


@pytest.fixture(scope="module")
def bed_proposal(
    copy_bundles: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> ExportConfig:
    """The source proposal of the clean bed world, loaded as an author would."""
    with open_emit(copy_bundles["clean"]) as emit:
        text = generate_source_init_config(emit, discard_notice_sink)
    proposal = tmp_path_factory.mktemp("bed_proposal") / "proposal.yaml"
    proposal.write_text(text, encoding="utf-8")
    return load_export_config(proposal)


def _export_csv(config: ExportConfig, bundle: Path, out: Path) -> None:
    """Export `config` over `bundle` to CSV in `out`, notices discarded."""
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, "csv", anchor, discard_notice_sink, None)


@pytest.mark.parametrize("name", list(COPY_BUNDLES))
def test_copies_export_identically_whatever_the_physical_order(
    name: str,
    copy_bundles: dict[str, Path],
    bed_proposal: ExportConfig,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`t001` copied (exactly, or with a typo'd `prop__name`): the bundle and
    its physically reversed twin each export twice on 4-thread connections
    to the same bytes in every file, `team.csv` and the log included.

    Guards against: the records render ordered by `(created_sim_time,
    record_id)` alone (`records_render_order_by_sql`) -- the typo twin's
    `team.csv` then lists `Alpha` before `Alpah`."""
    differing = copy_order_differences(
        copy_bundles, name, partial(_export_csv, bed_proposal), tmp_path, monkeypatch
    )

    assert differing == set()

"""Streaming export of a bundle `corrupt` marked (Decision 25).

On a marked bundle (`base.json` carries `forge_corruption`) a column a stream
names but the bundle lacks is one `column-absent-from-corrupted-bundle` notice
per (stream, column, site), resolved per the spec's streaming rows: a
`properties` name is omitted from the after-image, a `where` on it matches no
row (the stream's topic still declared, with no events), an `only` / `ignore`
entry contributes no update, and a `render` / `rename` entry is dropped. On
the same bundle with the marker removed every config raises exactly today's
error (claim 50); today's texts were probed on the sprint's plan commit's
`src`.

Decision 10 at the library level: `stream_export` delivers each eager-pass
notice once, and the render pass's notices are a subset of the head's.

Bundles come from `_corrupted_bundles` (real `corrupt` runs).
"""

from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.notices import RecordingNoticeSink, discard_notice_sink

from exporters._corrupted_bundles import (
    SPANNING_DRIFTS,
    build_bed_bundles,
    build_spanning_bundles,
    unmarked_copy,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import KindStream, StreamConfig
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.exporters.streaming.init import generate_stream_init_config
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    Notice,
)
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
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

_SPANNING_VANISHED: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "customer_loyalty_renamed": ("customer", "state__loyalty", ("customer",)),
    "order_fulfilment_run_dropped": ("order", "run__fulfilment", ("order",)),
    "courier_capacity_units_dropped": ("courier", "capacity__units", ("courier",)),
    "depot_booking_horizon_renamed": ("depot", "booking__horizon", ()),
    "courier_name_renamed": ("courier", "name", ("courier",)),
}
"""Per drifted spanning bundle: (kind, the property the drift removed or
renamed away, the streaming proposal's streams naming it). The proposal does
not name `booking__horizon` (it proposes no `slice_only` property)."""

_UPDATING_DRIFTS = [
    name for name in SPANNING_DRIFTS if name != "customer_loyalty_renamed"
]
"""The drifted spanning bundles whose vanished property's kind emits `u`
events: `customer` emits only creations, so an `only` / `ignore` test on it
could not fail."""

_STATE_PROPERTY_PREFIX = "state__"
"""A lifecycle's state property: a `where` key naming its column is refused
with `StateColumnAsWhereKey` before the absent-key rule (Claim 10)."""

_WHERE_DRIFTS = [
    name
    for name, (_, bare, _) in _SPANNING_VANISHED.items()
    if not bare.startswith(_STATE_PROPERTY_PREFIX)
]
"""The drifted spanning bundles whose vanished column a `where` may name."""

_STATE_WHERE_DRIFTS = [name for name in _SPANNING_VANISHED if name not in _WHERE_DRIFTS]
"""The drifted spanning bundles whose vanished column is a lifecycle's state."""

_BED_VANISHED = ("patient", "name")
"""The bed world's `patient_name_dropped` bundle: (kind, vanished property)."""

_BED_KEPT = ("status",)
"""A bed-world patient property every bed bundle keeps."""

_STREAM = "s"
"""The one stream a hand config declares."""

# ---------------------------------------------------------------------------
# Hand configs (`{kind}`, `{bare}`, `{properties}`: a flow list)
# ---------------------------------------------------------------------------

_PLAIN = """
content: state-changes
streams:
  - {{name: s, kind: {kind}, properties: {properties}}}
"""
"""The stream with no site naming the vanished property."""

_WHERE = """
content: state-changes
streams:
  - {{name: s, kind: {kind}, properties: {properties}, where: {{prop__{bare}: x}}}}
"""
"""A `where` on the vanished column."""

_ONLY = """
content: state-changes
streams:
  - {{name: s, kind: {kind}, properties: {properties}, only: [{bare}]}}
"""
"""An `only` naming the vanished property."""

_IGNORE = """
content: state-changes
streams:
  - {{name: s, kind: {kind}, properties: {properties}, ignore: [{bare}]}}
"""
"""An `ignore` naming the vanished property."""

_PROPERTY_RENDER_RENAME = """
content: state-changes
streams:
  - name: s
    kind: {kind}
    properties: [{bare}, {properties_inner}]
    render: {{{bare}: {{decimal: [10, 2]}}}}
    rename: {{{bare}: renamed}}
"""
"""`properties`, `render` and `rename` naming the vanished property."""

_RENDER_RENAME = """
content: state-changes
streams:
  - name: s
    kind: {kind}
    properties: {properties}
    render: {{{bare}: {{decimal: [10, 2]}}}}
    rename: {{{bare}: renamed}}
"""
"""`render` and `rename` naming the vanished property, unselected."""

_WHERE_ERROR = (
    "StreamWhereColumnUnresolved",
    "stream 's': where key 'prop__{bare}' is not a records column of kind"
    " '{kind}' that row selection can read",
)
_ONLY_ERROR = (
    "StreamChangeScopeUnresolvable",
    "stream 's': only entry '{bare}' has no prop__{bare} column on kind '{kind}'",
)
_IGNORE_ERROR = (
    "StreamChangeScopeUnresolvable",
    "stream 's': ignore entry '{bare}' has no prop__{bare} column on kind '{kind}'",
)
_PROPERTY_ERROR = (
    "ExportError",
    "stream '{stream}': property '{bare}' has no prop__{bare} column on kind '{kind}'",
)
_RENDER_ERROR = (
    "RenderKeyResolves",
    "stream 's': render key '{bare}' does not name a declared property of the"
    " stream's projection",
)

_TODAYS_ERRORS: dict[str, tuple[str, str]] = {
    _WHERE: _WHERE_ERROR,
    _ONLY: _ONLY_ERROR,
    _IGNORE: _IGNORE_ERROR,
    _PROPERTY_RENDER_RENAME: _PROPERTY_ERROR,
    _RENDER_RENAME: _RENDER_ERROR,
}
"""Per hand config: today's (exception class, message template) on a bundle
lacking its column (probed on the plan commit's `src`)."""

_CONFIG_IDS = ["where", "only", "ignore", "property_render_rename", "render_rename"]

_BED_STREAMS = """
content: state-changes
streams:
  - name: patient
    kind: patient
    properties: [status, name]
    render: {name: {decimal: [10, 2]}}
    rename: {name: patient_name}
  - name: patient_named
    kind: patient
    properties: [status]
    where: {prop__name: Alice}
"""
"""Bed-world streams naming the dropped `prop__name` at the `properties`,
`render`, `rename` and `where` sites."""

_BED_STREAMS_NOWHERE = (
    _BED_STREAMS
    + """
  - name: patient_nowhere
    kind: patient
    properties: [status]
    where: {origin: nowhere}
"""
)
"""`_BED_STREAMS` plus a stream whose `where` value is outside its column's
declared domain."""

_OUTSIDE_DOMAIN = (
    "PredicateValueOutsideDomain",
    "streams[patient_nowhere].where.origin:\n"
    "  'nowhere' is not an origin id of type patient.\n"
    "  Declared values: listed.",
)
"""The outside-domain refusal `_BED_STREAMS_NOWHERE` raises at load."""

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spanning_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture (`clean`) and each `SPANNING_DRIFTS` bundle."""
    root = tmp_path_factory.mktemp("spanning_bundles")
    return {"clean": root / "clean", **build_spanning_bundles(root)}


@pytest.fixture(scope="module")
def bed_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each `BED_DRIFTS` bundle."""
    return build_bed_bundles(tmp_path_factory.mktemp("bed_bundles"))


@pytest.fixture(scope="module")
def unmarked(
    spanning_bundles: dict[str, Path], bed_bundles: dict[str, Path]
) -> dict[str, Path]:
    """Bundle name -> its unmarked copy, for every drifted bundle."""
    marked = {**spanning_bundles, **bed_bundles}
    return {
        name: unmarked_copy(path) for name, path in marked.items() if name != "clean"
    }


@pytest.fixture(scope="module")
def proposal(spanning_bundles: dict[str, Path]) -> StreamConfig:
    """The streaming `init` proposal over the clean spanning fixture."""
    with open_emit(spanning_bundles["clean"]) as emit:
        text = generate_stream_init_config(emit, discard_notice_sink)
    return StreamConfig.model_validate(yaml.safe_load(text))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _kept_properties(proposal: StreamConfig, kind: str, bare: str) -> list[str]:
    """The proposal's properties for `kind`'s stream, less `bare`."""
    (stream,) = (
        s for s in proposal.streams if isinstance(s, KindStream) and s.kind == kind
    )
    return [prop for prop in stream.properties if prop != bare]


def _config(template: str, kind: str, bare: str, properties: list[str]) -> StreamConfig:
    """`template` filled for (`kind`, `bare`, `properties`), validated."""
    text = template.format(
        kind=kind,
        bare=bare,
        properties=f"[{', '.join(properties)}]",
        properties_inner=", ".join(properties),
    )
    return StreamConfig.model_validate(yaml.safe_load(text))


def _absent(kind: str, column: str, stream: str, field: str, result: str) -> Notice:
    """The expected absent-column notice on `records__<kind>`."""
    return Notice(
        code=COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
        message=_NOTICE_TEXT.format(
            table=f"records__{kind}",
            column=column,
            site=f"stream '{stream}' ({field})",
            result=result,
        ),
    )


def _stream(bundle: Path, config: StreamConfig, out: Path) -> list[Notice]:
    """Stream `config` over `bundle` as JSONL topic files under `out` (created).

    Args:
        bundle: The emit or bundle directory.
        config: The stream config.
        out: The output directory (created when absent).

    Returns:
        Every notice the run delivered, in order.
    """
    out.mkdir(parents=True, exist_ok=True)
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        stream_export(emit, config, "jsonl", "file", out, anchor, sink)
    return sink.notices


def _absent_only(notices: list[Notice]) -> list[Notice]:
    """The column-absent notices among `notices`."""
    return [n for n in notices if n.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]


def _raised(bundle: Path, config: StreamConfig, out: Path) -> tuple[str, str]:
    """The (exception class name, message) streaming `config` over `bundle`
    raises."""
    with pytest.raises(Exception) as excinfo:  # noqa: PT011 - the class is asserted
        _stream(bundle, config, out)
    return type(excinfo.value).__name__, str(excinfo.value)


def _expected_error(template: str, kind: str, bare: str) -> tuple[str, str]:
    """The (exception class name, message) `template` raises over a bundle
    lacking `prop__<bare>`: today's error, except a `where` on a lifecycle's
    state column, refused by name with `StateColumnAsWhereKey` (Claim 10)."""
    if template is _WHERE and bare.startswith(_STATE_PROPERTY_PREFIX):
        lifecycle = bare.removeprefix(_STATE_PROPERTY_PREFIX)
        return (
            "StateColumnAsWhereKey",
            f"streams[{_STREAM}].where.prop__{bare}: select the state of"
            f" lifecycle '{lifecycle}' with `state: {{{lifecycle}: …}}`",
        )
    error_class, message = _TODAYS_ERRORS[template]
    return error_class, message.format(stream=_STREAM, kind=kind, bare=bare)


def _events(out: Path, topic: str) -> list[dict[str, object]]:
    """A topic file's events."""
    lines = (out / f"{topic}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line]


def _after_keys(events: list[dict[str, object]]) -> set[str]:
    """Every after-image key any of `events` carries."""
    keys: set[str] = set()
    for event in events:
        after = event["after"]
        if isinstance(after, dict):
            keys |= set(after)
    return keys


def _ops(events: list[dict[str, object]]) -> Counter[str]:
    """`events`' op codes, counted."""
    return Counter(str(event["op"]) for event in events)


def test_spanning_drift_names_are_the_fixture_drifts() -> None:
    """The expectation table covers exactly the drifted spanning bundles."""
    assert list(_SPANNING_VANISHED) == list(SPANNING_DRIFTS)


# ---------------------------------------------------------------------------
# Claim 48: the spanning proposal streams each drifted bundle
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_proposal_on_marked_bundle_omits_the_vanished_property(
    name: str,
    spanning_bundles: dict[str, Path],
    proposal: StreamConfig,
    tmp_path: Path,
) -> None:
    """The clean fixture's proposal streams the drifted bundle: one notice per
    stream naming the vanished property, exact, each once; no after-image of
    the kind's stream carries it, and the kept properties still stream."""
    kind, bare, naming = _SPANNING_VANISHED[name]

    notices = _stream(spanning_bundles[name], proposal, tmp_path)

    assert _absent_only(notices) == [
        _absent(kind, bare, stream, "properties", _OMITTED) for stream in naming
    ]
    assert all(count == 1 for count in Counter(notices).values())
    keys = _after_keys(_events(tmp_path, kind))
    assert bare not in keys
    assert set(_kept_properties(proposal, kind, bare)) <= keys


# ---------------------------------------------------------------------------
# Claim 49: `where` matches no row; `only` / `ignore` contribute no update
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", _WHERE_DRIFTS)
def test_where_on_vanished_column_streams_no_event(
    name: str,
    spanning_bundles: dict[str, Path],
    proposal: StreamConfig,
    tmp_path: Path,
) -> None:
    """A `where` on the vanished column: one notice; the stream's topic is
    declared, with no events."""
    kind, bare, _ = _SPANNING_VANISHED[name]
    config = _config(_WHERE, kind, bare, _kept_properties(proposal, kind, bare))

    notices = _stream(spanning_bundles[name], config, tmp_path)

    assert _absent_only(notices) == [
        _absent(kind, f"prop__{bare}", _STREAM, "where", _NO_ROW)
    ]
    assert _events(tmp_path, _STREAM) == []


@pytest.mark.parametrize("name", _STATE_WHERE_DRIFTS)
def test_where_on_vanished_state_column_is_refused(
    name: str,
    spanning_bundles: dict[str, Path],
    proposal: StreamConfig,
    tmp_path: Path,
) -> None:
    """A `where` on a lifecycle's state column is refused by name on the
    marked bundle too, before the absent-key rule (Claim 10)."""
    kind, bare, _ = _SPANNING_VANISHED[name]
    config = _config(_WHERE, kind, bare, _kept_properties(proposal, kind, bare))

    raised = _raised(spanning_bundles[name], config, tmp_path)

    assert raised == _expected_error(_WHERE, kind, bare)


@pytest.mark.parametrize("name", _UPDATING_DRIFTS)
def test_only_on_vanished_property_adds_no_update(
    name: str,
    spanning_bundles: dict[str, Path],
    proposal: StreamConfig,
    tmp_path: Path,
) -> None:
    """An `only` naming the vanished property: one notice; the stream emits
    no `u` event, though its creations still stream — and the same stream
    with no `only` does emit updates."""
    kind, bare, _ = _SPANNING_VANISHED[name]
    kept = _kept_properties(proposal, kind, bare)
    bundle = spanning_bundles[name]

    notices = _stream(bundle, _config(_ONLY, kind, bare, kept), tmp_path / "only")
    _stream(bundle, _config(_PLAIN, kind, bare, kept), tmp_path / "plain")

    assert _ops(_events(tmp_path / "plain", _STREAM))["u"] > 0
    assert _absent_only(notices) == [_absent(kind, bare, _STREAM, "only", _NO_UPDATE)]
    ops = _ops(_events(tmp_path / "only", _STREAM))
    assert ops["u"] == 0
    assert ops["c"] > 0


@pytest.mark.parametrize("name", _UPDATING_DRIFTS)
def test_ignore_on_vanished_property_changes_nothing(
    name: str,
    spanning_bundles: dict[str, Path],
    proposal: StreamConfig,
    tmp_path: Path,
) -> None:
    """An `ignore` naming the vanished property: one notice; the stream's
    events, updates among them, equal the same stream's with no `ignore`."""
    kind, bare, _ = _SPANNING_VANISHED[name]
    kept = _kept_properties(proposal, kind, bare)
    bundle = spanning_bundles[name]

    notices = _stream(bundle, _config(_IGNORE, kind, bare, kept), tmp_path / "ignore")
    _stream(bundle, _config(_PLAIN, kind, bare, kept), tmp_path / "plain")

    assert _ops(_events(tmp_path / "plain", _STREAM))["u"] > 0
    assert _absent_only(notices) == [_absent(kind, bare, _STREAM, "ignore", _NO_UPDATE)]
    assert _events(tmp_path / "ignore", _STREAM) == _events(tmp_path / "plain", _STREAM)


# ---------------------------------------------------------------------------
# Claim 60 (stream half): `render` and `rename` on the bed world's dropped name
# ---------------------------------------------------------------------------


def test_property_render_rename_on_dropped_name_drop_each_entry(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """`properties`, `render` and `rename` naming `patient.name` on the
    name-dropped bed bundle stream: one notice per entry; no after-image
    carries `name` or its rename."""
    kind, bare = _BED_VANISHED
    config = _config(_PROPERTY_RENDER_RENAME, kind, bare, list(_BED_KEPT))

    notices = _stream(bed_bundles["patient_name_dropped"], config, tmp_path)

    assert _absent_only(notices) == [
        _absent(kind, bare, _STREAM, "properties", _OMITTED),
        _absent(kind, bare, _STREAM, "render", _ENTRY_DROPPED),
        _absent(kind, bare, _STREAM, "rename", _ENTRY_DROPPED),
    ]
    keys = _after_keys(_events(tmp_path, _STREAM))
    assert not {bare, "renamed"} & keys
    assert set(_BED_KEPT) <= keys


def test_render_rename_on_dropped_name_drop_each_entry(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """`render` and `rename` naming `patient.name` (unselected) on the
    name-dropped bed bundle stream: one notice per entry."""
    kind, bare = _BED_VANISHED
    config = _config(_RENDER_RENAME, kind, bare, list(_BED_KEPT))

    notices = _stream(bed_bundles["patient_name_dropped"], config, tmp_path)

    assert _absent_only(notices) == [
        _absent(kind, bare, _STREAM, "render", _ENTRY_DROPPED),
        _absent(kind, bare, _STREAM, "rename", _ENTRY_DROPPED),
    ]
    keys = _after_keys(_events(tmp_path, _STREAM))
    assert not {bare, "renamed"} & keys
    assert set(_BED_KEPT) <= keys


# ---------------------------------------------------------------------------
# Claim 50: unmarked copies raise as today
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(SPANNING_DRIFTS))
def test_proposal_on_unmarked_copy_raises_todays_error(
    name: str, unmarked: dict[str, Path], proposal: StreamConfig, tmp_path: Path
) -> None:
    """The proposal on the bundle with its marker removed raises today's
    error for the first stream naming the vanished property; a drift the
    proposal does not name streams with no notice, as today."""
    kind, bare, naming = _SPANNING_VANISHED[name]

    if not naming:
        assert _absent_only(_stream(unmarked[name], proposal, tmp_path)) == []
        return
    error_class, message = _PROPERTY_ERROR
    assert _raised(unmarked[name], proposal, tmp_path) == (
        error_class,
        message.format(stream=naming[0], kind=kind, bare=bare),
    )


@pytest.mark.parametrize("template", list(_TODAYS_ERRORS), ids=_CONFIG_IDS)
@pytest.mark.parametrize("name", [*SPANNING_DRIFTS, "patient_name_dropped"])
def test_hand_config_on_unmarked_copy_raises_todays_error(
    name: str,
    template: str,
    unmarked: dict[str, Path],
    proposal: StreamConfig,
    tmp_path: Path,
) -> None:
    """Every hand config above, on the bundle with its marker removed, raises
    today's error class and message exactly (a `where` on a state column:
    `StateColumnAsWhereKey`)."""
    if name in _SPANNING_VANISHED:
        kind, bare, _ = _SPANNING_VANISHED[name]
        kept = _kept_properties(proposal, kind, bare)
    else:
        kind, bare = _BED_VANISHED
        kept = list(_BED_KEPT)

    raised = _raised(unmarked[name], _config(template, kind, bare, kept), tmp_path)

    assert raised == _expected_error(template, kind, bare)


# ---------------------------------------------------------------------------
# Decision 10: each eager-pass notice delivered once
# ---------------------------------------------------------------------------


def test_stream_export_delivers_each_eager_pass_notice_once(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """`stream_export` delivers the column-absent notices each exactly once,
    in order; an outside-domain `where` value is refused at load."""
    kind, bare = _BED_VANISHED
    bundle = bed_bundles["patient_name_dropped"]
    config = StreamConfig.model_validate(yaml.safe_load(_BED_STREAMS))
    nowhere = StreamConfig.model_validate(yaml.safe_load(_BED_STREAMS_NOWHERE))

    notices = _stream(bundle, config, tmp_path)

    assert [n.message for n in notices] == [
        *(
            _absent(kind, column, stream, field, result).message
            for stream, column, field, result in (
                ("patient", bare, "properties", _OMITTED),
                ("patient", bare, "render", _ENTRY_DROPPED),
                ("patient", bare, "rename", _ENTRY_DROPPED),
                ("patient_named", f"prop__{bare}", "where", _NO_ROW),
            )
        ),
    ]
    assert _events(tmp_path, "patient_named") == []
    assert _raised(bundle, nowhere, tmp_path / "nowhere") == _OUTSIDE_DOMAIN


def test_render_pass_notices_are_a_subset_of_the_heads(
    bed_bundles: dict[str, Path],
) -> None:
    """The render's eager pass draws no notice the head's pass does not."""
    config = StreamConfig.model_validate(yaml.safe_load(_BED_STREAMS))
    head_sink = RecordingNoticeSink()
    render_sink = RecordingNoticeSink()

    with open_emit(bed_bundles["patient_name_dropped"]) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        open_stream_playback(emit, config, anchor, head_sink)
        resolve_stream_render(emit, config, "jsonl", anchor, render_sink)

    assert head_sink.notices
    assert set(render_sink.notices) <= set(head_sink.notices)

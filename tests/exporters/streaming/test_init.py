"""Tests for `exporters.streaming.init.generate_stream_init_config`.

One case per proposal-table row (design doc § `init --mode streaming`,
Decisions 17-19) and per claim 30-34, plus sprint stream-presentation
Decision 5 (the Debezium skeleton):
- >= 1 records kind -> live `content: state-changes`, membership alternative
  fully commented.
- Every records kind -> one live stream named by its kind, types in
  type-name order then engine kinds in name order; `properties` = payload-role
  `prop__` columns bare (ref_index__* and presentation_id never selected), or
  `properties: []`.
- A kind with no tracked property -> live under an advisory lifecycle-only
  comment.
- `keys:` proposal: uniform `record_index` active for every kind,
  `presentation_id` offered as a commented alternative only where
  registry-claimed.
- Each collection -> one commented entry in the membership-events
  alternative, owners in the active order, named by a placeholder the
  loader refuses, `fields` bare or `fields: []`.
- A kind with no rows -> its entry commented out under a note; a collection
  with no rows -> commented one level deeper than the alternative block; no
  collection with rows -> one line in the block's place.
- No records kind, or none with rows -> `StreamInitNothingToStream`.
- An emit predating per-column temporal classes -> `TemporalClassUnavailableError`.
- `slice_only` columns are never proposed; one notice each, one for an
  any-kind pair.
- The `rebase`/`debezium`/`clock`/`kafka` blocks and the authoring fields
  (`rename`/`kind_label`/`kind_labels`/`where`/`only`/`ignore`/`identity`)
  are never proposed, named in a trailing comment; `debezium:` is shown as a
  commented skeleton that refuses at load until filled.
- Round-trip: the unedited proposal streams through the CLI with exit 0, as
  does the membership alternative uncommented and named.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.emit_rows import structural_row
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    identity_column,
    prop_column,
    write_emit,
)
from _support.spanning import constant_property, write_spanning
from recipes._recipe_fixture import build_recipe_emit

from exporters.source._source_emits import build_source_test_emit
from exporters.streaming._election_fixtures import (
    FULL_REGISTRY,
    build_election_emit,
)
from fabulexa_forge.cli import main
from fabulexa_forge.config.loader import load_stream_config
from fabulexa_forge.errors import ConfigError, StreamInitNothingToStream
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.init import generate_stream_init_config
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TemporalClassUnavailableError

from ._helpers import HOLDERS, QUEUE_KIND, WAITERS, write_positional_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _generate(emit_dir: Path) -> str:
    """Generate the candidate config, discarding notices."""
    with open_emit(emit_dir) as emit:
        return generate_stream_init_config(emit, discard_notice_sink)


def _generate_recording_notices(emit_dir: Path) -> tuple[str, RecordingNoticeSink]:
    """Generate the candidate config, recording every notice."""
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        content = generate_stream_init_config(emit, sink)
    return content, sink


def _assert_round_trip_streams_clean(
    emit_dir: Path, content: str, tmp_path: Path
) -> None:
    """Load the generated YAML and drain `iter_stream_events` -- must not raise."""
    cfg_path = tmp_path / "candidate.yaml"
    cfg_path.write_text(content, encoding="utf-8")
    config = load_stream_config(cfg_path)
    with open_emit(emit_dir) as emit:
        list(iter_stream_events(emit, config, None, notice_sink=discard_notice_sink))


def _uncomment_membership_alternative(content: str) -> str:
    """Turn the fully-commented membership-events block into a live config.

    Strips exactly one leading '#' (and one following space, when present)
    from every line starting at `# content: membership-events`, and pairs it
    with the original `keys:` block (unaffected by content type) -- the
    "uncomment wholesale" the design doc guarantees parses and streams clean.
    """
    marker = "# content: membership-events\n"
    alt_tail = content[content.index(marker) :]
    uncommented = "\n".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in alt_tail.splitlines()
    )
    keys_start = content.index("keys:")
    keys_end = content.index("\n# rebase:")
    keys_block = content[keys_start:keys_end]
    return f"{uncommented}\n\n{keys_block}"


#: The membership alternative's placeholder stream name.
_PLACEHOLDER = "<name this stream>"


#: The note heading an entry whose source has no rows.
_NO_ROWS_NOTE = (
    "# NOTE: no rows in this emit; commented out -- uncomment to keep the topic"
)


def _uncomment_withheld(text: str, indent: str) -> str:
    """Uncomment every entry `init` withheld for having no rows.

    Args:
        text: A proposal, or its uncommented membership alternative.
        indent: The indentation of a `streams:` entry in `text`.

    Returns:
        `text` with each withheld entry's lines stripped of one `# `.
    """
    comment = f"{indent}# "
    lines: list[str] = []
    withheld = named = False
    for line in text.splitlines():
        if line == f"{indent}{_NO_ROWS_NOTE}":
            withheld, named = True, False
            lines.append(line)
            continue
        # After its `- name:` line an entry's lines are indented two further.
        withheld = withheld and line.startswith(f"{comment}  " if named else comment)
        named = named or (withheld and line.startswith(f"{comment}- name:"))
        lines.append(indent + line.removeprefix(comment) if withheld else line)
    return "\n".join(lines) + "\n"


def _name_membership_entries(text: str) -> str:
    """Replace each membership placeholder name with a legal, distinct name."""
    first, *rest = text.split(_PLACEHOLDER)
    return first + "".join(f"membership_{i}{part}" for i, part in enumerate(rest))


def _write_named_alternative(content: str, tmp_path: Path) -> Path:
    """Write the membership alternative, uncommented and named, as a config."""
    cfg_path = tmp_path / "membership.yaml"
    cfg_path.write_text(
        _name_membership_entries(_uncomment_membership_alternative(content)),
        encoding="utf-8",
    )
    return cfg_path


def _write_spanning_fixture(dest: Path) -> None:
    """Write the conformant spanning fixture into `dest`, created if absent."""
    dest.mkdir(parents=True, exist_ok=True)
    write_spanning(dest, None)


#: The two worlds claim 30 names: the recipe world and the spanning fixture.
_WORLDS = [
    pytest.param(build_recipe_emit, id="recipe-world"),
    pytest.param(_write_spanning_fixture, id="spanning"),
]


def _init_through_cli(build: Callable[[Path], None], tmp_path: Path) -> Path:
    """Build a world under `tmp_path/emit` and run `init --mode streaming` on it.

    Returns:
        The written proposal's path.
    """
    emit_dir = tmp_path / "emit"
    build(emit_dir)
    proposal = tmp_path / "stream.yaml"
    assert main(["init", str(emit_dir), str(proposal), "--mode", "streaming"]) == 0
    return proposal


def _stream_through_cli(tmp_path: Path, config: Path, fmt: str) -> int:
    """`stream` the emit under `tmp_path/emit` to stdout; the exit code."""
    return main(
        [
            "stream",
            str(tmp_path / "emit"),
            str(config),
            "--fmt",
            fmt,
            "--sink",
            "stdout",
        ]
    )


#: Values filling the Debezium skeleton's five empty `source` keys.
_SOURCE_FILL = {
    "connector": "postgresql",
    "name": "forge",
    "db": "ward",
    "schema": "public",
    "version": '"1.0"',
}


def _uncomment_debezium_skeleton(content: str) -> str:
    """The proposal with its commented `debezium:` skeleton uncommented, unedited."""
    lines = content.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("# debezium:"))
    end = lines.index("#     version:", start)
    for i in range(start, end + 1):
        lines[i] = lines[i][2:]
    return "\n".join(lines) + "\n"


def _fill_debezium_source(text: str) -> str:
    """An uncommented skeleton with each empty `source` key given a value."""
    for key, value in _SOURCE_FILL.items():
        text = text.replace(f"\n    {key}:\n", f"\n    {key}: {value}\n", 1)
    return text


_IDENTITY_PREFIX: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]


# ---------------------------------------------------------------------------
# >= 1 records kind -> live state-changes, membership alternative commented
# ---------------------------------------------------------------------------


def test_records_kind_proposes_live_state_changes_with_commented_alternative(
    tmp_path: Path,
) -> None:
    """>= 1 records kind -> `content: state-changes` live, the membership
    alternative fully commented below it."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert "content: state-changes\n" in content
    assert "\n# content: membership-events\n" in content
    assert "\n# streams:\n" in content


# ---------------------------------------------------------------------------
# Records kind -> one live stream, payload-role prop__ columns bare
# ---------------------------------------------------------------------------


def test_flat_kind_properties_are_bare_prop_columns_only(tmp_path: Path) -> None:
    """A kind's stream selects its payload-role `prop__` columns bare,
    never `ref_index__*` (identity-role)."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert (
        "    - name: order\n      kind: order\n      properties:\n"
        "        - location_id\n"
        "        - amount\n" in content
    )
    assert "ref_index" not in content


# ---------------------------------------------------------------------------


def test_lifecycle_only_flat_population_live_under_comment(tmp_path: Path) -> None:
    """A kind with no tracked property proposes live, headed by the
    lifecycle-only comment -- deleting it opts out."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert (
        "    # NOTE: this kind carries no tracked property; the feed is"
        " lifecycle-only (c/d events only) -- delete to opt out\n"
        "    - name: location\n"
        "      kind: location\n"
        "      properties:\n"
        "        - name\n"
        "        - region\n" in content
    )


# ---------------------------------------------------------------------------
# `keys:` proposal — uniform record_index active, resolvability alternatives
# ---------------------------------------------------------------------------


def test_keys_registry_declared_proposes_presentation_id_alternative(
    tmp_path: Path,
) -> None:
    """Every kind proposes the uniform `record_index` active election; a
    registry-claimed kind additionally offers `presentation_id` as a
    commented alternative, an unclaimed one offers only `record_id`."""
    build_election_emit(tmp_path, presentation_keys=FULL_REGISTRY)
    content = _generate(tmp_path)
    assert "  # widget: presentation_id\n  widget: record_index\n" in content
    assert "# gadget: presentation_id" not in content
    assert "  gadget: record_index\n" in content
    assert "  # person: presentation_id\n  person: record_index\n" in content
    assert "  # pet: presentation_id\n  pet: record_index\n" in content


def test_keys_undeclared_registry_proposes_record_index(tmp_path: Path) -> None:
    """No `presentation_keys` block at all -> every kind proposes the
    `record_index` scalar, with only the record_id alternative commented."""
    build_election_emit(tmp_path, presentation_keys=None)
    content = _generate(tmp_path)
    assert "  # widget: record_id\n  widget: record_index\n" in content
    assert "  # person: record_id\n  person: record_index\n" in content
    assert "  # pet: record_id\n  pet: record_index\n" in content
    assert "presentation_id" not in content


# ---------------------------------------------------------------------------
# Membership tables -> one commented stream per table
# ---------------------------------------------------------------------------


#: The spanning fixture's collections as claim 33 orders them: owners in the
#: active order (types by name, then engine kinds by name), each owner's
#: collections in sidecar order, each with its element fields bare.
_SPANNING_COLLECTIONS = [
    ("courier", "capacity__holders", ["subject", "claim"]),
    ("customer", "roles__bound", ["lifecycle", "run", "role_name", "bound"]),
    ("customer", "roles__output", ["lifecycle", "run", "role_name", "bound"]),
    ("depot", "booking__free_list", ["slot_start", "slot_end"]),
    ("depot", "booking__supply_modulations", ["at", "delta"]),
    ("order", "roles__bound", ["lifecycle", "run", "role_name", "bound"]),
    ("order", "roles__output", ["lifecycle", "run", "role_name", "bound"]),
    ("engine__pairing", "pairs", ["partner"]),
    (QUEUE_KIND, WAITERS, ["subject", "on_acquired_rule"]),
]


#: The (owner, collection) pairs of the spanning fixture that hold rows.
_SPANNING_COLLECTIONS_WITH_ROWS = {
    ("courier", "capacity__holders"),
    ("depot", "booking__free_list"),
    (QUEUE_KIND, WAITERS),
}


def _membership_entries(text: str) -> list[tuple[str, str, str, list[str]]]:
    """(name, owner, collection, fields) of each stream an uncommented
    membership alternative declares."""
    return [
        (s["name"], s["membership"]["kind"], s["membership"]["property"], s["fields"])
        for s in yaml.safe_load(text)["streams"]
    ]


def test_membership_table_proposes_commented_stream_with_bare_fields(
    tmp_path: Path,
) -> None:
    """Claim 33: each collection appears once in the commented alternative,
    owners in the active order and each owner's collections in
    `Sidecar.membership_tables` order, every entry named by the placeholder
    with `membership: {kind, property}` and every element field bare; no
    line names `<K>_<p>`. The collections with no rows stay commented when the
    block is uncommented."""
    _write_spanning_fixture(tmp_path)
    content = _generate(tmp_path)
    alternative = _uncomment_membership_alternative(content)
    assert _membership_entries(alternative) == [
        (_PLACEHOLDER, *collection)
        for collection in _SPANNING_COLLECTIONS
        if collection[:2] in _SPANNING_COLLECTIONS_WITH_ROWS
    ]
    assert _membership_entries(_uncomment_withheld(alternative, "  ")) == [
        (_PLACEHOLDER, *collection) for collection in _SPANNING_COLLECTIONS
    ]
    for kind, prop, _ in _SPANNING_COLLECTIONS:
        assert f"{kind}_{prop}" not in content


# ---------------------------------------------------------------------------
# Refusals: no records kind, predating temporal classes
# ---------------------------------------------------------------------------


def _build_no_records_kind_emit(tmp_path: Path) -> Path:
    """An emit carrying no `records__<kind>` table at all -- only a `fixed`
    table."""
    return write_positional_emit(tmp_path, slice_at=100)


def test_no_records_kind_raises_nothing_to_stream(tmp_path: Path) -> None:
    """No records kind -> `StreamInitNothingToStream`; a recordless emit has
    nothing to stream."""
    _build_no_records_kind_emit(tmp_path)
    with pytest.raises(StreamInitNothingToStream, match="no records kind"):
        _generate(tmp_path)


# ---------------------------------------------------------------------------
# Kinds with no rows
# ---------------------------------------------------------------------------

_VACANT_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__status",
        "VARCHAR",
        history_tracked=True,
        temporal_class="tracked",
        description="Opening state.",
    ),
]


def _build_vacant_kinds_emit(tmp_path: Path, *, populated: bool) -> Path:
    """A `room` type (one row when `populated`, else none), a documented `annex`
    type and the engine kind `engine__queue`, both with no rows."""
    rows = [("trunk", "r1", 10, True, None, 10, 0, "open")] if populated else []
    history = [("trunk", "room", "r1", "status", 10, "open")] if populated else []
    return write_positional_emit(
        tmp_path,
        records={
            "annex": (_VACANT_COLUMNS, []),
            QUEUE_KIND: (_IDENTITY_PREFIX, []),
            "room": (_VACANT_COLUMNS, rows),
        },
        history=history,
        kind_descriptions={"annex": "Overflow rooms."},
        slice_at=100,
    )


def test_kind_with_no_rows_is_commented_out_under_a_note(tmp_path: Path) -> None:
    """C6: an empty type and an empty engine kind keep their place, every line
    commented out under the note; the kind with rows is live and the `keys:`
    block still elects for all three."""
    content = _generate(_build_vacant_kinds_emit(tmp_path, populated=True))
    assert (
        "streams:\n"
        f"    {_NO_ROWS_NOTE}\n"
        "    # # Overflow rooms.\n"
        "    # - name: annex\n"
        "    #   kind: annex\n"
        "    #   properties:\n"
        "    #     - status  # Opening state.\n"
        "    - name: room\n"
        "      kind: room\n"
        "      properties:\n"
        "        - status  # Opening state.\n"
        f"    {_NO_ROWS_NOTE}\n" in content
    )
    assert f"    # - name: {QUEUE_KIND}\n    #   kind: {QUEUE_KIND}\n" in content
    parsed = yaml.safe_load(content)
    assert [s["name"] for s in parsed["streams"]] == ["room"]
    assert set(parsed["keys"]) == {"annex", "room", QUEUE_KIND}
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


def test_uncommented_empty_kind_streams_an_empty_topic(tmp_path: Path) -> None:
    """C6: with the withheld entries uncommented the config loads, and the file
    sink writes each empty kind an empty topic file."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    content = _generate(_build_vacant_kinds_emit(emit_dir, populated=True))
    config = tmp_path / "stream.yaml"
    config.write_text(_uncomment_withheld(content, "    "), encoding="utf-8")
    out = tmp_path / "topics"
    argv = ["stream", str(emit_dir), str(config), "--fmt", "jsonl", "--fast"]
    assert main([*argv, "--sink", "file", "--out", str(out)]) == 0
    sizes = {path.name: path.stat().st_size for path in out.glob("*.jsonl")}
    assert sizes.keys() == {"annex.jsonl", "room.jsonl", f"{QUEUE_KIND}.jsonl"}
    assert [name for name, size in sizes.items() if size > 0] == ["room.jsonl"]


def test_every_kind_empty_raises_naming_no_rows(tmp_path: Path) -> None:
    """C6: kinds without a single row -> `StreamInitNothingToStream`, whose
    message says the kinds have no rows."""
    _build_vacant_kinds_emit(tmp_path, populated=False)
    with pytest.raises(StreamInitNothingToStream, match="records kinds have no rows"):
        _generate(tmp_path)


_LEGACY_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    {"name": "prop__name", "type": "VARCHAR"},
]


def _build_temporal_class_unavailable_emit(tmp_path: Path) -> Path:
    """A kind whose sole `prop__` column carries neither
    `history_tracked` nor `temporal_class` -- an emit predating the flags."""
    return write_positional_emit(
        tmp_path,
        records={
            "legacy": (
                _LEGACY_COLUMNS,
                [("trunk", "l1", 10, True, None, 10, 0, "Widget")],
            )
        },
        slice_at=100,
    )


@pytest.mark.nonconformant_emit(
    checks={"C13"},
    reason="a property column carries neither temporal flag, the case init refuses",
)
def test_emit_predating_temporal_classes_raises(tmp_path: Path) -> None:
    """An emit predating per-column temporal classes ->
    `TemporalClassUnavailableError` propagates from the reader."""
    _build_temporal_class_unavailable_emit(tmp_path)
    with pytest.raises(TemporalClassUnavailableError):
        _generate(tmp_path)


# ---------------------------------------------------------------------------
# slice_only columns
# ---------------------------------------------------------------------------

_SENSOR2_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__zone_note", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
]


def _build_slice_only_notice_emit(tmp_path: Path) -> Path:
    """A kind carrying one tracked property and one `slice_only`
    property."""
    return write_positional_emit(
        tmp_path,
        records={
            "sensor2": (
                _SENSOR2_COLUMNS,
                [("trunk", "s1", 10, True, None, 10, 0, "online", "north")],
            )
        },
        history=[("trunk", "sensor2", "s1", "status", 10, "online")],
        slice_at=100,
    )


def test_slice_only_column_never_proposed_one_notice(tmp_path: Path) -> None:
    """A `slice_only` column is never proposed; exactly one
    'slice-only-column-omitted' notice fires for it."""
    _build_slice_only_notice_emit(tmp_path)
    content, sink = _generate_recording_notices(tmp_path)
    assert "zone_note" not in content
    assert "properties:\n        - status\n" in content
    slice_only_notices = [
        n for n in sink.notices if n.code == "slice-only-column-omitted"
    ]
    assert len(slice_only_notices) == 1
    assert "prop__zone_note" in slice_only_notices[0].message
    assert "sensor2" in slice_only_notices[0].message


# ---------------------------------------------------------------------------
# rebase / debezium / clock / kafka -- never proposed
# ---------------------------------------------------------------------------


def test_delivery_blocks_never_proposed_trailing_comment(tmp_path: Path) -> None:
    """Decision 5: `rebase`/`debezium`/`clock`/`kafka` are never proposed;
    one trailing comment names them, followed by the commented `debezium:`
    skeleton whose five `source` keys are left empty."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    assert "rebase:\n" not in content
    assert "debezium:\n" not in content
    assert "clock:\n" not in content
    assert "kafka:\n" not in content
    assert (
        "# rebase: / debezium: / clock: / kafka: -- never proposed; delivery and"
        " environment\n"
        "# knobs, not emit-derived. Add them yourself.\n"
        "# debezium:   # required by --fmt debezium: the source identity your"
        " consumers see\n"
        "#   source:   # yours to name; forge cannot derive it from the emit\n"
        "#     connector:\n"
        "#     name:\n"
        "#     db:\n"
        "#     schema:\n"
        "#     version:\n" in content
    )


def test_debezium_skeleton_uncommented_unedited_refused_at_load(
    tmp_path: Path,
) -> None:
    """Decision 5: the `debezium:` skeleton uncommented unedited loads each
    empty `source` key as null, and the loader refuses it naming
    `connector`."""
    build_recipe_emit(tmp_path)
    cfg_path = tmp_path / "skeleton.yaml"
    cfg_path.write_text(_uncomment_debezium_skeleton(_generate(tmp_path)))
    with pytest.raises(ConfigError, match=r"debezium\.source\.connector"):
        load_stream_config(cfg_path)


@pytest.mark.parametrize("build", _WORLDS)
def test_unedited_proposal_debezium_refused_naming_source_keys(
    build: Callable[[Path], None],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Decision 5: the unedited proposal under `--fmt debezium` exits
    non-zero with a message naming `source` and its five keys."""
    proposal = _init_through_cli(build, tmp_path)
    capsys.readouterr()
    assert _stream_through_cli(tmp_path, proposal, "debezium") != 0
    err = capsys.readouterr().err
    assert "source" in err
    for key in _SOURCE_FILL:
        assert key in err


@pytest.mark.parametrize("build", _WORLDS)
def test_filled_debezium_skeleton_streams_debezium(
    build: Callable[[Path], None],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Decision 5: the skeleton uncommented with its five `source` keys
    filled streams Debezium with exit 0."""
    proposal = _init_through_cli(build, tmp_path)
    filled = tmp_path / "filled.yaml"
    filled.write_text(
        _fill_debezium_source(_uncomment_debezium_skeleton(proposal.read_text()))
    )
    capsys.readouterr()
    assert _stream_through_cli(tmp_path, filled, "debezium") == 0
    assert capsys.readouterr().out


def test_authoring_fields_never_proposed_trailing_comment(tmp_path: Path) -> None:
    """`rename`/`kind_label`/`kind_labels`/`where`/`only`/`ignore`/`identity`
    are never proposed -- `init` proposes no
    `identity` block, joining streaming's never-proposed list; the trailing
    comment names them alongside the delivery blocks, and the proposal is
    otherwise unchanged and parse-clean."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    live_lines = [
        line for line in content.splitlines() if not line.strip().startswith("#")
    ]
    for field in (
        "rename:",
        "kind_label:",
        "kind_labels:",
        "where:",
        "only:",
        "ignore:",
        "identity:",
    ):
        assert not any(line.strip().startswith(field) for line in live_lines)
    assert (
        "# rename: / kind_label: / kind_labels: / where: / only: / ignore: /"
        " identity: --\n"
        "# never proposed either; each is author intent with no sidecar-derived"
        " value (proposing one would be invention). Add them yourself.\n" in content
    )
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


# ---------------------------------------------------------------------------
# `init` documentation annotations
# ---------------------------------------------------------------------------

#: A documented `location` kind (a tracked, documented `name`; an
#: untracked, documented-with-unit `capacity`; an undocumented `notes`) plus
#: a documented `vehicle` kind (a documented `label`) that owns a
#: documented `capacity__holders` collection with a documented reference
#: field (`subject`) and an undocumented plain field (`seat`).
_DOC_LOCATION_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__name",
        "VARCHAR",
        history_tracked=True,
        temporal_class="tracked",
        description="Human-readable location name.",
    ),
    prop_column(
        "prop__capacity",
        "BIGINT",
        history_tracked=False,
        temporal_class="constant",
        description="Maximum occupancy.",
        unit="people",
    ),
    prop_column(
        "prop__notes", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
]

_DOC_VEHICLE_COLUMNS: list[dict[str, object]] = [
    *_IDENTITY_PREFIX,
    prop_column(
        "prop__label",
        "VARCHAR",
        history_tracked=False,
        temporal_class="constant",
        description="Vehicle's fleet label.",
    ),
]

_DOC_PASSENGERS_COLUMNS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__seat", "type": "VARCHAR"},
    {
        "name": "member__subject__kind",
        "type": "VARCHAR",
        "references_kinds": ["location"],
        "description": "Kind of the passenger riding this vehicle.",
    },
    {"name": "member__subject__id", "type": "VARCHAR"},
]


def _build_documented_streaming_emit(
    tmp_path: Path, *, scenario_description: str | None, boarded: bool = True
) -> Path:
    """A documented `location` kind plus a documented `vehicle` kind owning
    a documented `capacity__holders` collection, with one row when `boarded`."""
    extra: dict[str, object] = {}
    if scenario_description is not None:
        extra["scenario_description"] = scenario_description
    return write_positional_emit(
        tmp_path,
        records={
            "location": (
                _DOC_LOCATION_COLUMNS,
                [("trunk", "loc1", 10, True, None, 10, 0, "Central Depot", 40, None)],
            ),
            "vehicle": (
                _DOC_VEHICLE_COLUMNS,
                [("trunk", "veh1", 10, True, None, 10, 0, "Shuttle-1")],
            ),
        },
        memberships={
            ("vehicle", HOLDERS): (
                _DOC_PASSENGERS_COLUMNS,
                [("trunk", "veh1", 5, None, "1A", "location", "loc1")]
                if boarded
                else [],
            )
        },
        history=[("trunk", "location", "loc1", "name", 10, "Central Depot")],
        kind_descriptions={
            "location": "Physical locations recorded during the run.",
            "vehicle": "Vehicles operating in the fleet.",
        },
        collection_descriptions={
            ("vehicle", HOLDERS): "Passengers riding each vehicle."
        },
        slice_at=100,
        extra=extra,
    )


def test_scenario_comment_present_when_declared(tmp_path: Path) -> None:
    """A declared `scenario_description` renders as a `# Scenario:` block."""
    _build_documented_streaming_emit(
        tmp_path, scenario_description="A city fleet simulation."
    )
    content = _generate(tmp_path)
    assert "# Scenario:\n#   A city fleet simulation.\n" in content


def test_scenario_comment_absent_when_not_declared(tmp_path: Path) -> None:
    """No `scenario_description` -> no `# Scenario:` block anywhere."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert "# Scenario:" not in content


def test_table_description_annotates_stream_stub(tmp_path: Path) -> None:
    """Each stream's source table's description comments its stub."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert "    # Physical locations recorded during the run.\n" in content
    assert "    # Vehicles operating in the fleet.\n" in content


def test_property_entries_carry_description_and_unit(tmp_path: Path) -> None:
    """Block-style `properties:` entries carry description (+ unit);
    undocumented properties carry no comment."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert (
        "      properties:\n"
        "        - name  # Human-readable location name.\n"
        "        - capacity  # Maximum occupancy. (people)\n"
        "        - notes\n" in content
    )
    assert "        - label  # Vehicle's fleet label.\n" in content


def test_membership_alternative_annotates_reference_field(tmp_path: Path) -> None:
    """The membership alternative's reference field reads its
    `member__<f>__kind` documentation; the undocumented plain field
    carries no comment."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None)
    content = _generate(tmp_path)
    assert "#   # Passengers riding each vehicle.\n" in content
    assert (
        "#       - seat\n"
        "#       - subject  # Kind of the passenger riding this vehicle.\n" in content
    )


def test_every_collection_empty_offers_no_alternative_to_uncomment(
    tmp_path: Path,
) -> None:
    """No collection has rows: one line says so and nothing invites uncommenting,
    since a block holding no live stream would not load. The proposal streams."""
    _build_documented_streaming_emit(tmp_path, scenario_description=None, boarded=False)
    content = _generate(tmp_path)
    assert content.endswith(
        "\n\n# No membership-events alternative: no collection in this emit has rows.\n"
    )
    assert "# Alternative:" not in content
    assert "# streams:" not in content
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


def test_documented_proposal_streams_clean(tmp_path: Path) -> None:
    """Claim 31: a collection with no element fields (the adapter's
    `engine__queue` `waiters`) is proposed `fields: []`, withheld for having
    no rows, and its fieldless owner `properties: []` (live: the queue the
    vehicles name is its row); the proposal and the alternative uncommented
    and named load and stream clean, unedited and with the withheld entries
    uncommented."""
    _build_documented_streaming_emit(
        tmp_path, scenario_description="A city fleet simulation."
    )
    content = _generate(tmp_path)
    assert (
        f"    - name: {QUEUE_KIND}\n"
        f"      kind: {QUEUE_KIND}\n"
        "      properties: []\n" in content
    )
    assert (
        f"#   #   membership: {{kind: {QUEUE_KIND}, property: {WAITERS}}}\n"
        "#   #   fields: []\n" in content
    )
    alternative = _name_membership_entries(_uncomment_membership_alternative(content))
    for config in (
        content,
        _uncomment_withheld(content, "    "),
        alternative,
        _uncomment_withheld(alternative, "  "),
    ):
        _assert_round_trip_streams_clean(tmp_path, config, tmp_path)


@pytest.mark.parametrize("build", _WORLDS)
def test_unedited_proposal_streams_jsonl_through_cli(
    build: Callable[[Path], None],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Claim 30: the unedited proposal over the recipe world and over the
    spanning fixture loads and streams JSONL through the CLI with exit 0."""
    proposal = _init_through_cli(build, tmp_path)
    capsys.readouterr()
    assert _stream_through_cli(tmp_path, proposal, "jsonl") == 0
    assert capsys.readouterr().out


# ---------------------------------------------------------------------------
# Round-trip
# ---------------------------------------------------------------------------


def test_round_trip_parses_and_streams_clean(tmp_path: Path) -> None:
    """The full candidate -- every records kind, lifecycle-only, and
    a membership table -- loads and streams clean."""
    build_source_test_emit(tmp_path)
    content = _generate(tmp_path)
    _assert_round_trip_streams_clean(tmp_path, content, tmp_path)


def test_membership_alternative_uncommented_wholesale_streams_clean(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Claim 31: uncommenting the spanning proposal's membership alternative
    and naming each placeholder yields a config that loads and streams through
    the CLI with exit 0, its empty collections still commented."""
    proposal = _init_through_cli(_write_spanning_fixture, tmp_path)
    content = proposal.read_text()
    named = _write_named_alternative(content, tmp_path)
    capsys.readouterr()
    assert _stream_through_cli(tmp_path, named, "jsonl") == 0
    assert capsys.readouterr().out


#: The spanning fixture's records kinds in claim 32's order: types in
#: type-name order, then engine kinds in name order. `engine__pairing` has no
#: rows.
_SPANNING_KINDS = [
    "courier",
    "customer",
    "depot",
    "order",
    "parcel",
    "engine__decision",
    "engine__pairing",
    QUEUE_KIND,
]


def test_active_streams_are_the_records_kinds_in_order(tmp_path: Path) -> None:
    """Claim 32: the streams are exactly the records kinds, each `name` equal
    to its `kind`, types in type-name order then engine kinds in name order;
    only the kind with no rows is commented out."""
    _write_spanning_fixture(tmp_path)
    content = _generate(tmp_path)
    with open_emit(tmp_path) as emit:
        record_kinds = set(emit.sidecar.record_kinds())
    streams = yaml.safe_load(content)["streams"]
    assert [(s["name"], s["kind"]) for s in streams] == [
        (kind, kind) for kind in _SPANNING_KINDS if kind != "engine__pairing"
    ]
    every = yaml.safe_load(_uncomment_withheld(content, "    "))["streams"]
    assert [(s["name"], s["kind"]) for s in every] == [
        (kind, kind) for kind in _SPANNING_KINDS
    ]
    assert set(_SPANNING_KINDS) == record_kinds
    active = content[: content.index("\nkeys:\n")]
    commented = re.findall(r"^\s*#\s*- name: (\S+)", active, re.MULTILINE)
    assert commented == ["engine__pairing"]


def test_unnamed_membership_entry_refused_at_load(tmp_path: Path) -> None:
    """Claim 32: uncommenting the membership alternative without naming its
    entries is refused by the loader on the placeholder."""
    _write_spanning_fixture(tmp_path)
    cfg_path = tmp_path / "membership.yaml"
    cfg_path.write_text(_uncomment_membership_alternative(_generate(tmp_path)))
    with pytest.raises(ConfigError, match=re.escape(f"'{_PLACEHOLDER}'")):
        load_stream_config(cfg_path)


# ---------------------------------------------------------------------------
# A slice-only any-kind property
# ---------------------------------------------------------------------------


def _build_slice_only_any_kind_emit(tmp_path: Path) -> None:
    """A `customer` type plus an engine kind `engine__occurrence` carrying a
    constant `run` and a `slice_only` any-kind reference `target` over
    `customer`."""
    write_emit(
        tmp_path,
        types=(
            TypeDecl(
                name="customer",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__occurrence",
                role="fact",
                description="An occurrence naming a customer at the slice",
                columns=(
                    constant_property("run", "BIGINT"),
                    *any_kind_reference_columns(
                        "target",
                        ("customer",),
                        history_tracked=False,
                        temporal_class="slice_only",
                    ),
                ),
            ),
        ),
        rows={
            "records__customer": [structural_row("k01", 0, 0, 0, "listed", None)],
            "records__engine__occurrence": [
                {
                    **structural_row("x01", 0, 10, 10, "engine", None),
                    "prop__run": 1,
                    "prop__target": "k01",
                    "ref_kind__target": "customer",
                    "ref_index__target": 0,
                }
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )


def test_slice_only_any_kind_pair_one_notice_neither_proposed(
    tmp_path: Path,
) -> None:
    """Claim 34: a slice-only any-kind property draws exactly one notice,
    and neither `<p>` nor `<p>_kind` is proposed."""
    _build_slice_only_any_kind_emit(tmp_path)
    content, sink = _generate_recording_notices(tmp_path)
    assert (
        "    - name: engine__occurrence\n"
        "      kind: engine__occurrence\n"
        "      properties:\n"
        "        - run\n"
        "\nkeys:\n" in content
    )
    assert "target" not in content
    notices = [n for n in sink.notices if n.code == "slice-only-column-omitted"]
    assert len(notices) == 1
    assert "'prop__target'" in notices[0].message
    assert "engine__occurrence" in notices[0].message

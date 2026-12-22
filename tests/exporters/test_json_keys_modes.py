"""One `json_keys` election in every mode: the same text in every place that
shows a payload, the refusals of the compile, and what `where` reads.

Every case runs the CLI over the emit of `_support.json_keys_twin`, but the
decision's `context` with a null key, over an emit of its own.
"""

from __future__ import annotations

import json
from functools import partial
from typing import TYPE_CHECKING, cast

import pytest
from _support.emit_rows import history_row, role_elements, structural_row
from _support.json_keys_twin import (
    HIDDEN_MARKER,
    KEEP,
    MODE_CONFIGS,
    ROUND_ALONE,
    SESSION,
    SESSION_ID,
    derived_table,
    dimensional_envelope,
    kind_stream_config,
    run_forge,
    write_sessions,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    decision_cells,
    decision_columns,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from _support.json_keys_twin import Config, Election, Written

    Texts = dict[str, str | None]
    """Session -> the text a place shows for its payload."""

_BOTH = '{"stage":"moving","host":"web-1","bytes":856146.9777669674}'
_AS_PUBLISHED = '{"host":"web-1","bytes":856147}'
"""What `_BOTH` shows under `KEEP`, and another session's whole payload."""

PAYLOADS: Texts = {
    "s1": _BOTH,
    "s2": _AS_PUBLISHED,
    "s3": '{ "bytes": 60210.5, "stage": "idle" }',
    "s4": '{"stage":"auth_failed"}',
    "s5": "{}",
    "s6": None,
}

EXPECTED: dict[str, tuple[Election, Texts]] = {
    "keep": (
        KEEP,
        {
            "s1": _AS_PUBLISHED,
            "s2": _AS_PUBLISHED,
            "s3": '{"bytes":60211}',
            "s4": "{}",
            "s5": "{}",
            "s6": None,
        },
    ),
    "round-alone": (
        ROUND_ALONE,
        {
            **PAYLOADS,
            "s1": '{"stage":"moving","host":"web-1","bytes":856147}',
            "s3": '{ "bytes": 60211, "stage": "idle" }',
        },
    ),
}
"""An election and what every place shows under it."""


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The emit holding `PAYLOADS`."""
    return write_sessions(tmp_path_factory.mktemp("sessions") / "emit", PAYLOADS)


# ---------------------------------------------------------------------------
# One text in every place
# ---------------------------------------------------------------------------


def table_texts(table: str, session: str, column: str, written: Written) -> Texts:
    """An exported table's `column` by its `session` column."""
    return {row[session]: row[column] or None for row in written.rows(table)}


def log_texts(item_type: str, entry: str, written: Written) -> Texts:
    """The new value of `entry` in each of the log's rows of `item_type`; a
    waiter's session is an entry of its own. No entry is a NULL."""
    texts: Texts = {}
    for row in written.rows("versions"):
        if row["item_type"] == item_type:
            changes = json.loads(row["changes"])
            session = changes["session"][1] if "session" in changes else row["item_id"]
            texts[session] = changes[entry][1] if entry in changes else None
    return texts


def stream_texts(stream: str, session: str, column: str, written: Written) -> Texts:
    """A stream's `column` by its `session` column."""
    return cast(
        "Texts", {image[session]: image[column] for image in written.images(stream)}
    )


_PLACES: dict[str, tuple[str, Callable[[Written], Texts]]] = {
    "source-state": ("source", partial(table_texts, "sessions", "id", "context")),
    "source-state-tracked": (
        "source",
        partial(table_texts, "sessions", "id", "detail"),
    ),
    "source-junction": ("source", partial(table_texts, "waits", "session", "payload")),
    "log": ("source", partial(log_texts, SESSION, "context")),
    "log-tracked": ("source", partial(log_texts, SESSION, "detail")),
    "log-membership": (
        "source",
        partial(log_texts, "engine__queue.waiters", "payload"),
    ),
    "base": ("base", partial(table_texts, "session", "id", "prop__context")),
    "type1": ("dimensional", partial(table_texts, "dim_session", "session", "details")),
    "type2": (
        "dimensional",
        partial(table_texts, "dim_session_version", "session", "details"),
    ),
    "membership-grain": (
        "dimensional",
        partial(table_texts, "fact_wait", "session", "details"),
    ),
    "kind-stream": (
        "kind-stream",
        partial(stream_texts, "sessions", "record_id", "context"),
    ),
    "kind-stream-tracked": (
        "kind-stream",
        partial(stream_texts, "sessions", "record_id", "detail"),
    ),
    "membership-stream": (
        "membership-stream",
        partial(stream_texts, "waits", "session", "payload"),
    ),
}
"""Each place a payload shows: its mode and how to read it."""


@pytest.fixture(scope="module", params=EXPECTED)
def runs(
    request: pytest.FixtureRequest,
    bundle: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[dict[str, Written], Texts]:
    """Every mode's run under one election, and the texts it is to show."""
    election, expected = EXPECTED[request.param]
    work = tmp_path_factory.mktemp("runs")
    return {
        mode: run_forge(bundle, config(election), work / mode)
        for mode, config in MODE_CONFIGS.items()
    }, expected


@pytest.mark.parametrize("place", _PLACES)
def test_every_place_shows_the_same_text(
    runs: tuple[dict[str, Written], Texts], place: str
) -> None:
    """Every table, junction, log entry, dimension and stream shows one text
    per payload; without `keep` each shows the left-out keys."""
    written, expected = runs
    mode, read = _PLACES[place]

    assert written[mode].exit_code == 0, written[mode].printed
    assert read(written[mode]) == expected


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_refused_cell_is_written_nowhere_under_keep(tmp_path: Path, mode: str) -> None:
    """A cell that is not a JSON object stops the run. Nothing the run writes
    holds its text under `keep`; with `round` alone the message shows it."""
    broken = write_sessions(tmp_path / "emit", {"s1": f"stage={HIDDEN_MARKER}"})
    config = MODE_CONFIGS[mode]

    withheld = run_forge(broken, config(KEEP), tmp_path / "keep")
    shown = run_forge(broken, config(ROUND_ALONE), tmp_path / "round")

    assert withheld.exit_code != 0 and shown.exit_code != 0
    assert "json_keys requires a JSON object (the text is not" in withheld.printed
    assert HIDDEN_MARKER not in withheld.text()
    assert f"(value: stage={HIDDEN_MARKER})" in shown.printed


# ---------------------------------------------------------------------------
# where reads the emit's value
# ---------------------------------------------------------------------------


def source_where(where: Config) -> Config:
    """The state table `sessions` and the log, both narrowed."""
    return {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "sessions",
                    "kind": SESSION,
                    "where": where,
                    "render": {"prop__context": {"json_keys": KEEP}},
                }
            ],
            "events": {
                "name": "versions",
                "sources": [{"kind": SESSION, "where": where}],
            },
        },
    }


def dimensional_where(where: Config) -> Config:
    """The type-1 dimension, narrowed."""
    sessions = {"grain": "records", "kind": SESSION, "where": where}
    table = derived_table(
        "dim_session", "dim", sessions, [SESSION_ID], "prop__context", KEEP
    )
    return dimensional_envelope([{"scd": "type1"} | table])


def stream_where(where: Config) -> Config:
    """The session stream, narrowed."""
    config = kind_stream_config(KEEP)
    (stream,) = cast("list[Config]", config["streams"])
    return {**config, "streams": [{**stream, "where": where}]}


@pytest.mark.parametrize(
    ("config", "place"),
    [
        (source_where, "source-state"),
        (source_where, "log"),
        (dimensional_where, "type1"),
        (stream_where, "kind-stream"),
    ],
    ids=["source-state", "log", "type1", "kind-stream"],
)
@pytest.mark.parametrize(
    ("value", "selected"), [(_BOTH, "s1"), (_AS_PUBLISHED, "s2")], ids=["s1", "s2"]
)
def test_where_selects_by_the_whole_payload(
    bundle: Path,
    tmp_path: Path,
    config: Callable[[Config], Config],
    place: str,
    value: str,
    selected: str,
) -> None:
    """Two sessions show one text under `keep`; a `where` on the column tells
    them apart by the payloads the emit holds, the left-out key among them."""
    written = run_forge(bundle, config({"prop__context": value}), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    _, read = _PLACES[place]
    assert read(written) == {selected: _AS_PUBLISHED}


# ---------------------------------------------------------------------------
# What the compile refuses
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "column", "other"),
    [
        pytest.param("source", "prop__context", "prop__bytes", id="source-state"),
        pytest.param("source", "elem__payload", "elem__wait", id="source-junction"),
        pytest.param("base", "prop__context", "prop__bytes", id="base"),
        pytest.param("dimensional", "prop__context", "prop__bytes", id="type1"),
        pytest.param("dimensional", "elem__payload", "elem__wait", id="membership"),
        pytest.param("kind-stream", "context", "bytes", id="kind-stream"),
        pytest.param("membership-stream", "payload", "wait", id="membership-stream"),
    ],
)
def test_source_column_that_is_not_varchar_refused(
    bundle: Path, tmp_path: Path, mode: str, column: str, other: str
) -> None:
    """The election on a BIGINT column is refused in every mode, before
    anything is written."""
    text = json.dumps(MODE_CONFIGS[mode](KEEP)).replace(f'"{column}"', f'"{other}"')

    written = run_forge(bundle, json.loads(text), tmp_path / "out")

    assert written.exit_code != 0
    assert "json_keys requires a VARCHAR JSON column (got BIGINT)" in written.printed
    assert not written.files


def history_config(grain: str, election: Election) -> Config:
    """A history fact of the tracked property, its `value` electing."""
    source = {"grain": grain, "kind": SESSION, "property": "detail"}
    at = {"name": "at", "from": "sim_time"}
    return dimensional_envelope(
        [
            derived_table(
                "fact_detail", "fact", source, [SESSION_ID, at], "value", election
            )
        ]
    )


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_history_grain_takes_round_and_refuses_keep(
    bundle: Path, tmp_path: Path, grain: str
) -> None:
    """A history grain has one row per write, so `keep` is refused there;
    `round` alone works on its `value`."""
    refused = run_forge(bundle, history_config(grain, KEEP), tmp_path / "keep")
    rounded = run_forge(bundle, history_config(grain, ROUND_ALONE), tmp_path / "round")

    assert refused.exit_code != 0
    assert (
        f"column 'details' on 'fact_detail': json_keys.keep is not available on a"
        f" {grain} grain, which has one row per write; use an scd: type2 dimension"
    ) in refused.printed
    assert rounded.exit_code == 0, rounded.printed
    _, expected = EXPECTED["round-alone"]
    assert table_texts("fact_detail", "session", "details", rounded) == expected


def two_tables_config(first: list[str], second: list[str]) -> Config:
    """Two state tables over the sessions, each with its own `keep`, and the
    log that renders the property once."""
    return {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": name,
                    "kind": SESSION,
                    "render": {"prop__context": {"json_keys": {"keep": keep}}},
                }
                for name, keep in (("logins", first), ("traffic", second))
            ],
            "events": {"name": "versions", "sources": [{"kind": SESSION}]},
        },
    }


def test_keep_in_another_order_shares_the_log_rendering(
    bundle: Path, tmp_path: Path
) -> None:
    """Two tables that keep the same keys in another order agree: both and
    the log show one text, in the payload's own order."""
    config = two_tables_config(["bytes", "host"], ["host", "bytes"])

    written = run_forge(bundle, config, tmp_path / "out")

    assert written.exit_code == 0, written.printed
    logged = log_texts(SESSION, "context", written)
    assert logged["s1"] == '{"host":"web-1","bytes":856146.9777669674}'
    for table in ("logins", "traffic"):
        assert table_texts(table, "id", "context", written) == logged


DECISION_CONTEXTS: Texts = {
    "d1": '{"rule":"triage","patience":null,"note":"busy"}',
    "d2": '{"patience":null}',
}
"""Each decision's `context`, a key of each null."""


def write_decisions(dest: Path) -> Path:
    """Write into `dest` an emit of one `engine__decision` row per
    `DECISION_CONTEXTS` entry, each on ticket t0's run 1 of `life`, its
    `prop__context` that context."""
    context = prop_column(
        "prop__context", "VARCHAR", history_tracked=False, temporal_class="constant"
    )
    ticket = {
        "prop__state__life": "open",
        "prop__run__life": 1,
        "prop__entered__life": 0,
    }
    dest.mkdir()
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="ticket",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                lifecycles=("life",),
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
        ),
        lifecycles=(LifecycleDecl("life", "open", (StateDecl("open"),), roles=()),),
        engine_kinds=(
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="One decision a lifecycle made",
                columns=(*decision_columns(("ticket",)), context),
            ),
        ),
        rows={
            "records__ticket": [structural_row("t0", 0, 0, 0, "listed", None) | ticket],
            "records__engine__decision": [
                structural_row(decision, index, 0, 0, "engine", None)
                | decision_cells(lifecycle="life", run=1, subject=("ticket", "t0", 0))
                | {"prop__context": text}
                for index, (decision, text) in enumerate(DECISION_CONTEXTS.items())
            ],
            "history": [
                history_row("ticket", "t0", "state__life", 0, "open"),
                history_row("ticket", "t0", "run__life", 0, "1"),
            ],
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 10, "replication": ""}
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


def test_keep_carries_a_null_key_of_a_decision_context(tmp_path: Path) -> None:
    """A decision's `context` may hold a key whose value is null: `keep` keeps
    that key, its null as written, and leaves out the rest."""
    bundle = write_decisions(tmp_path / "emit")
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "decisions",
                    "kind": "engine__decision",
                    "render": {
                        "prop__context": {"json_keys": {"keep": ["patience", "rule"]}}
                    },
                }
            ]
        },
    }

    written = run_forge(bundle, config, tmp_path / "out")

    assert written.exit_code == 0, written.printed
    assert table_texts("decisions", "id", "context", written) == {
        "d1": '{"rule":"triage","patience":null}',
        "d2": '{"patience":null}',
    }


def test_keep_of_another_key_conflicts_in_the_log(bundle: Path, tmp_path: Path) -> None:
    """Two tables that keep different keys leave the log no one rendering:
    the config is refused, naming both."""
    config = two_tables_config(["bytes", "host"], ["bytes"])

    written = run_forge(bundle, config, tmp_path / "out")

    assert written.exit_code != 0
    assert "conflicting render elections" in written.printed
    assert "'logins'" in written.printed and "'traffic'" in written.printed
    assert not written.files

"""The JSON properties an export publishes by key.

A property published under `json_keys.keep` is compared by its kept text: a
write to a key the export leaves out is no change of it. The event log and the
streams both take that mapping from the render map they render by, so what
they compare cannot drift from what they show.

`keep` fails towards hiding, so a misspelt key is silent in the data. Every
mode hands its elected columns, as `JsonKeysRead`s, to `emit_unseen_json_keys`,
which reports each named key no value in the emit has.

Layer-direction invariant: mode-neutral; imports config.models, notices, the
SQL quoting and the reader. Never imports
exporters.base.*, exporters.dimensional.*, exporters.source.* or
exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from fabulexa_forge.config.models import JsonKeys, RenderElection
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.config.models import JsonKeysElection
from fabulexa_forge.notices import JSON_KEY_UNSEEN, Notice
from fabulexa_forge.reader.records_columns import PROP_PREFIX


def kept_keys_by_property(
    elections: "Iterable[tuple[str, RenderElection]]",
) -> dict[str, tuple[str, ...]]:
    """The properties a resolved render map publishes under `keep`.

    Args:
        elections: (property, election) pairs of one log source, stream or
            table; the property is spelled as the caller's map spells it, bare
            or as its source column.

    Returns:
        Property -> its `keep`, in author order; no entry for an election
        without `keep` or of another form.
    """
    return {
        prop: tuple(election.json_keys.keep)
        for prop, election in elections
        if isinstance(election, JsonKeysElection)
        and election.json_keys.keep is not None
    }


@dataclass(frozen=True)
class JsonKeysRead:
    """One output column under `json_keys`, as the unseen-key check reads it."""

    output_table: str
    """The table or stream the notice names."""
    source_table: str
    """The emit's records or membership table holding the cells."""
    source_column: str
    """The column there, which the notice names."""
    tracked_property: str | None
    """The bare property whose `history` is read too; None when it has none."""
    keys: tuple[str, ...]
    """`keep`, then the `round` keys not in it."""


def named_json_keys(json_keys: "JsonKeys") -> tuple[str, ...]:
    """Every key one election names, each once.

    Args:
        json_keys: The election.

    Returns:
        `keep`, then the `round` keys not in it, author order.
    """
    return tuple(dict.fromkeys([*(json_keys.keep or ()), *(json_keys.round or ())]))


def json_keys_read(
    sidecar: "Sidecar",
    output_table: str,
    source_table: str,
    source_column: str,
    json_keys: "JsonKeys",
) -> JsonKeysRead:
    """The read of one column whose cells are a source column's own.

    Args:
        sidecar: The open emit's sidecar.
        output_table: The output table or stream name.
        source_table: The emit's table holding the cells.
        source_column: The column there.
        json_keys: The column's election.

    Returns:
        The read; `tracked_property` is set when the sidecar marks the column
        history-tracked.

    Raises:
        TableNotFoundError: `source_table` is not declared by the sidecar.
    """
    tracked = any(
        col_spec.name == source_column and col_spec.history_tracked is True
        for col_spec in sidecar.columns(source_table)
    )
    return JsonKeysRead(
        output_table=output_table,
        source_table=source_table,
        source_column=source_column,
        tracked_property=source_column.removeprefix(PROP_PREFIX) if tracked else None,
        keys=named_json_keys(json_keys),
    )


def render_map_reads(
    sidecar: "Sidecar",
    output_table: str,
    source_table: str,
    elections: "Iterable[tuple[str, RenderElection]]",
) -> list[JsonKeysRead]:
    """The reads of one resolved render map.

    Args:
        sidecar: The open emit's sidecar.
        output_table: The output table or stream name.
        source_table: The emit's table the map's columns are of.
        elections: (source column, election) pairs.

    Returns:
        One read per `json_keys` election, in the order given.

    Raises:
        TableNotFoundError: `source_table` is not declared by the sidecar.
    """
    return [
        json_keys_read(sidecar, output_table, source_table, column, election.json_keys)
        for column, election in elections
        if isinstance(election, JsonKeysElection)
    ]


def _unseen_keys(emit: "Emit", read: JsonKeysRead) -> list[str]:
    """The keys of one read that no value has.

    Text that is not a JSON object has no keys. The tests for it sit in one
    nested CASE, never in a WHERE: DuckDB orders filters as it likes, and its
    JSON functions fail the query on invalid text and print it.

    Args:
        emit: The open emit.
        read: The column to read.

    Returns:
        The unseen keys, `read.keys` order.

    Raises:
        RunDatabaseError: The query fails.
    """
    parameters: list[object] = list(read.keys)
    cells = (
        f'SELECT {quote_identifier(read.source_column)} AS "cell"'
        f" FROM {quote_identifier(read.source_table)}"
    )
    if read.tracked_property is not None:
        cells += (
            ' UNION ALL SELECT "value" FROM "history"'
            ' WHERE "kind" = ? AND "property" = ?'
        )
        kind = emit.sidecar.table(read.source_table).record_kind
        parameters += [kind, read.tracked_property]
    seen = ", ".join('bool_or(list_contains("keys", ?))' for _ in read.keys)
    sql = (
        f'SELECT {seen} FROM (SELECT CASE WHEN json_valid("cell") THEN'
        ' CASE WHEN json_type("cell") = \'OBJECT\' THEN json_keys("cell") END END'
        f' AS "keys" FROM ({cells}))'
    )
    row = emit.query(sql, tuple(parameters))[0]
    return [key for key, found in zip(read.keys, row, strict=True) if not found]


def _unseen_key_notice(read: JsonKeysRead, key: str) -> Notice:
    """The notice for one key of one column that no value has.

    Args:
        read: The column.
        key: The unseen key.

    Returns:
        The Notice, code JSON_KEY_UNSEEN.
    """
    return Notice(
        code=JSON_KEY_UNSEEN,
        message=(
            f"table '{read.output_table}': json_keys names '{key}' in"
            f" '{read.source_column}', but no value of it in this emit has that"
            " key"
        ),
    )


def emit_unseen_json_keys(
    emit: "Emit",
    reads: "Sequence[JsonKeysRead]",
    notice_sink: "NoticeSink",
) -> None:
    """Report each named key that no value in the emit has (`json-key-unseen`).

    Two columns of one table over the same source column report a key once:
    the notice names the source column, so a second would repeat the first.

    Args:
        emit: The open emit; its whole column is read, never a truncation.
        reads: One per elected output column, in plan order.
        notice_sink: Receives one notice per unseen key, in `reads` order,
            after the compile and before any data.

    Returns:
        None.

    Raises:
        RunDatabaseError: The check's query fails.
    """
    notices = [
        _unseen_key_notice(read, key)
        for read in reads
        for key in _unseen_keys(emit, read)
    ]
    for notice in dict.fromkeys(notices):
        notice_sink(notice)

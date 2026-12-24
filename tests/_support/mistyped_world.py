"""The mistyped world: one desk whose every reference to owner `own02` is
misspelt `OWN02`, under each key style an export can elect.

The trunk is sliced at day 2, zone UTC, starting 2024-01-01:

- `owner` (`own01`, `own02`) and `team` (`tem01`), created at 0, both carrying
  a `presentation_id` of the style's type;
- `engine__commitment`, whose references cover every shape: `maker` (constant, to
  owner), `holder` (tracked, to owner), `subject` (constant, any-kind) and
  `head` (tracked, any-kind), the two any-kind ones over owner and team. Each
  tracked one names `own01` from 0 and `own02` from `CHANGED_AT` (day 1), the
  constant ones `own02`. `d01` is the desk that is mistyped, `d02` its
  untouched twin, `d03` a twin deactivated at `DEACTIVATED_AT` (day 1.5);
- `desk.visitors`, whose member `visitor` is over owner and team: `own02`
  visits d01 from `JOINED_AT` (day 0.25) to `LEFT_AT` (day 1.25) and d02 from
  `JOINED_AT` on.

`write_mistyped_bundle` runs one `mistype_reference` per reference of d01 with
`case: upper`. The values leave the operation one key to slip to: the index 1
and the integer key 22 have no two digits to exchange, so their last digit is
struck again (11, 222); the text key is upper-cased as the id is; the UUID has
one pair of digits whose exchange gives another UUID. `STYLES` states each.

`source_config`, `base_config` and `warehouse_config` are the export configs
the modes read the desks with, under a style's election.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from _support.corrupt_runs import null_cell, run_corrupt
from _support.dimensional_export import dimensional_config, records_dim, records_fact
from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    key_space,
    partition_key,
    reference_columns,
    write_emit,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor

DAY_NS = 86_400 * 10**9
"""One day of sim time."""

JOINED_AT = DAY_NS // 4
"""When `own02` starts visiting d01 and d02."""

CHANGED_AT = DAY_NS
"""When every tracked reference moves from `own01` to `own02`."""

LEFT_AT = DAY_NS + DAY_NS // 4
"""When `own02` leaves d01."""

DEACTIVATED_AT = DAY_NS + DAY_NS // 2
"""When d03 is deactivated."""

SLICE_AT = 2 * DAY_NS
"""The trunk's slice."""

COMMITMENT_KIND = "engine__commitment"
"""The kind that holds every reference."""

ORPHAN_ID = "OWN02"
"""The misspelt id."""

ORPHAN_INDEX = 11
"""The index every misspelt reference carries."""

REFERENCES = ("maker", "holder", "subject", "head")
"""Every records reference of the desk, column order."""

CONSTANT_REFERENCES = ("maker", "subject")
"""The references no `history` tracks."""

TRACKED_REFERENCES = ("holder", "head")
"""The references whose clean trail `history` keeps."""

_FIRST_UUID = "11111111-1111-1111-1111-111111111112"
_CLEAN_UUID = "22222222-2222-2222-2222-222222222223"
_ORPHAN_UUID = "22222222-2222-2222-2222-222222222232"
_TEAM_UUID = "33333333-3333-3333-3333-333333333334"


@dataclass(frozen=True)
class _PresentationKeys:
    """One `presentation_id` type of owner and team, with every record's key."""

    sql_type: str
    owners: tuple[object, object]
    team: object
    owner_space: dict[str, object]
    team_space: dict[str, object]


_PRESENTATIONS: dict[str, _PresentationKeys] = {
    "VARCHAR": _PresentationKeys(
        "VARCHAR",
        ("ow-01", "ow-02"),
        "tm-01",
        key_space("counter", prefix="ow-", width=2, start=1),
        key_space("counter", prefix="tm-", width=2, start=1),
    ),
    "BIGINT": _PresentationKeys(
        "BIGINT",
        (21, 22),
        31,
        key_space("counter", prefix="", width=0, start=21),
        key_space("counter", prefix="", width=0, start=31),
    ),
    "UUID": _PresentationKeys(
        "UUID",
        (_FIRST_UUID, _CLEAN_UUID),
        _TEAM_UUID,
        key_space("uuid"),
        key_space("uuid"),
    ),
}


@dataclass(frozen=True)
class KeyStyle:
    """One key style: what owner and team elect, and what each id of the desks'
    references renders as."""

    surface: str
    """The surface both kinds elect."""
    presentation: str
    """The owners' and teams' `presentation_id` type."""
    nulled: bool
    """Whether own02's `presentation_id` is nulled before d01 is mistyped, so
    the orphan has no key to slip."""
    first: object
    """`own01`'s key."""
    clean: object
    """`own02`'s key."""
    orphan: object
    """The misspelt id's key in a typed column."""
    orphan_text: str
    """The misspelt id's key in a text carrier (an event log's `changes`),
    which shows the id itself where no key is recorded. A stream shows the id
    there too, and a recorded key in the key's own type."""


STYLES: dict[str, KeyStyle] = {
    "record_id": KeyStyle(
        "record_id", "BIGINT", False, "own01", "own02", ORPHAN_ID, ORPHAN_ID
    ),
    "record_index": KeyStyle("record_index", "BIGINT", False, 0, 1, 11, "11"),
    "varchar": KeyStyle(
        "presentation_id", "VARCHAR", False, "ow-01", "ow-02", "OW-02", "OW-02"
    ),
    "bigint": KeyStyle("presentation_id", "BIGINT", False, 21, 22, 222, "222"),
    "uuid": KeyStyle(
        "presentation_id",
        "UUID",
        False,
        UUID(_FIRST_UUID),
        UUID(_CLEAN_UUID),
        UUID(_ORPHAN_UUID),
        _ORPHAN_UUID,
    ),
    "none_recorded": KeyStyle(
        "presentation_id", "BIGINT", True, 21, None, None, ORPHAN_ID
    ),
}
"""Every key style, by name."""


def elected(style: KeyStyle) -> dict[str, str]:
    """The `keys` block electing the style's surface for owner and team."""
    return {"owner": style.surface, "team": style.surface}


def as_text(key: object) -> str | None:
    """A key as a text carrier shows it; None for a NULL key."""
    return None if key is None else str(key)


def emit_anchor(bundle: Path) -> EffectiveAnchor:
    """The bundle's own `runtime` anchor."""
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def _party(name: str, sql_type: str) -> TypeDecl:
    """A referenced type with a `presentation_id` of `sql_type`."""
    return TypeDecl(
        name=name,
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        presentation_id_type=sql_type,
    )


_PARTIES = ("owner", "team")
"""The kinds an any-kind reference or a visitor may name."""

_COMMITMENT = EngineKindDecl(
    name=COMMITMENT_KIND,
    role="fact",
    description="A commitment owners and teams use",
    columns=(
        *reference_columns(
            "maker", "owner", history_tracked=False, temporal_class="constant"
        ),
        *reference_columns(
            "holder", "owner", history_tracked=True, temporal_class="tracked"
        ),
        *any_kind_reference_columns(
            "subject", _PARTIES, history_tracked=False, temporal_class="constant"
        ),
        *any_kind_reference_columns(
            "head", _PARTIES, history_tracked=True, temporal_class="tracked"
        ),
    ),
    element_columns={"visitors": member_columns("visitor", _PARTIES)},
)


def _commitment_row(
    record_id: str, record_index: int, deactivated_at: int | None
) -> dict[str, object]:
    """One desk at the tape's end, its every reference naming `own02`."""
    last_mutation = CHANGED_AT if deactivated_at is None else deactivated_at
    row = structural_row(record_id, record_index, 0, last_mutation, "engine", None)
    row["active"] = deactivated_at is None
    row["deactivated_at"] = deactivated_at
    for name in REFERENCES:
        row[f"prop__{name}"] = "own02"
        row[f"ref_index__{name}"] = 1
    row["ref_kind__subject"] = row["ref_kind__head"] = "owner"
    return row


def _visit(desk: str, left: int | None) -> dict[str, object]:
    """`own02`'s visit to `desk`."""
    member: dict[str, object] = {
        "member__visitor__kind": "owner",
        "member__visitor__id": "own02",
    }
    return membership_row(desk, JOINED_AT, left, 0, member)


def _write_clean(dest: Path, keys: _PresentationKeys) -> Path:
    """Write the conformant world into `dest`, which must not exist."""
    dest.mkdir(parents=True)
    owners = [
        {
            **structural_row(record_id, index, 0, 0, "listed", None),
            "presentation_id": keys.owners[index],
        }
        for index, record_id in enumerate(("own01", "own02"))
    ]
    team = {
        **structural_row("tem01", 0, 0, 0, "listed", None),
        "presentation_id": keys.team,
    }
    trail = ((0, "own01"), (CHANGED_AT, "own02"))
    write_emit(
        dest,
        types=(_party("owner", keys.sql_type), _party("team", keys.sql_type)),
        engine_kinds=(_COMMITMENT,),
        rows={
            "records__owner": owners,
            "records__team": [team],
            f"records__{COMMITMENT_KIND}": [
                _commitment_row("d01", 0, None),
                _commitment_row("d02", 1, None),
                _commitment_row("d03", 2, DEACTIVATED_AT),
            ],
            f"membership__{COMMITMENT_KIND}__visitors": [
                _visit("d01", LEFT_AT),
                _visit("d02", None),
            ],
            "history": [
                history_row(COMMITMENT_KIND, desk, name, at, f"{prefix}{owner}")
                for desk in ("d01", "d02", "d03")
                for name, prefix in (("holder", ""), ("head", "owner:"))
                for at, owner in trail
            ],
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": SLICE_AT,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "presentation_keys": {
                "owner": {"key": partition_key(keys.owner_space)},
                "team": {"key": partition_key(keys.team_space)},
            },
        },
    )
    return dest


def mistype(table: str, record_id: str, column: str) -> dict[str, object]:
    """A `case: upper` mistype_reference of `record_id`'s one `column` cell of
    `table`."""
    return {
        "kind": "mistype_reference",
        "target": {
            "table": table,
            "where": {"record_id": record_id},
            "columns": [column],
        },
        "amount": {"count": 1},
        "mutation": {"kind": "case", "form": "upper"},
    }


D01_MISTYPED: tuple[dict[str, object], ...] = (
    *(
        mistype(f"records__{COMMITMENT_KIND}", "d01", f"prop__{name}")
        for name in REFERENCES
    ),
    mistype(f"membership__{COMMITMENT_KIND}__visitors", "d01", "member__visitor__id"),
)
"""The operations misspelling every reference of d01."""


def write_mistyped_bundle(
    root: Path, style: KeyStyle, operations: Sequence[dict[str, object]]
) -> Path:
    """Write the style's world into `root` and run `operations` over it, after
    nulling own02's `presentation_id` where the style records no key.

    Args:
        root: The directory to write into; must not exist.
        style: The key style.
        operations: The corrupt operations, each as an author writes it.

    Returns:
        The corrupted bundle's directory.
    """
    source = _write_clean(root / "source", _PRESENTATIONS[style.presentation])
    nulled = (
        [null_cell("records__owner", "own02", "presentation_id")]
        if style.nulled
        else []
    )
    return run_corrupt(source, [*nulled, *operations], root / "bundle", 1)


def write_style_bundles(root: Path) -> dict[str, Path]:
    """The world under every key style with d01's every reference misspelt,
    each in a directory of `root`; style name -> bundle."""
    return {
        name: write_mistyped_bundle(root / name, style, D01_MISTYPED)
        for name, style in STYLES.items()
    }


# ---------------------------------------------------------------------------
# The export configs
# ---------------------------------------------------------------------------


def source_config(style: KeyStyle) -> dict[str, object]:
    """The `desks` state table, the `visits` junction and the event log `log`
    over both."""
    visitors = {"membership": {"kind": COMMITMENT_KIND, "property": "visitors"}}
    return {
        "title": "Test export",
        "mode": "source",
        "keys": elected(style),
        "source": {
            "tables": [
                {"name": "desks", "kind": COMMITMENT_KIND},
                {"name": "visits", **visitors},
            ],
            "events": {"name": "log", "sources": [{"kind": COMMITMENT_KIND}, visitors]},
        },
    }


def base_config(style: KeyStyle, slice_at: int | None) -> dict[str, object]:
    """Base at `slice_at`, or at the tape's end for None."""
    config: dict[str, object] = {
        "title": "Test export",
        "mode": "base",
        "keys": elected(style),
    }
    if slice_at is not None:
        config["base"] = {"slice_at": slice_at}
    return config


def warehouse_config(style: KeyStyle) -> dict[str, object]:
    """`dim_owner` keyed by the style's surface; `fact_desk` with one
    `<reference>_key` fk per reference and `visitor_key` through the
    membership; the membership fact `fact_visit`; the history fact
    `fact_holder`, whose `owner_key` reads `holder`'s own values; and the
    type-2 `dim_desk` over the two tracked references."""
    visitor_fk = {"to": "dim_owner", "via": "membership", "property": "visitors"}
    reference_fks = {
        f"{name}_key": {
            "to": "dim_owner",
            "via": "reference",
            "path": [f"prop__{name}"],
        }
        for name in REFERENCES
    }
    return dimensional_config(
        elected(style),
        [
            records_dim("dim_owner", "owner", style.surface),
            records_fact(
                "fact_desk",
                COMMITMENT_KIND,
                {**reference_fks, "visitor_key": visitor_fk},
            ),
            {
                "name": "fact_visit",
                "role": "fact",
                "source": {
                    "grain": "membership",
                    "kind": COMMITMENT_KIND,
                    "property": "visitors",
                },
                "key": ["id", "position"],
                "columns": [
                    {"name": "id", "from": "record_id"},
                    {"name": "position", "from": "join_index"},
                    {"name": "visitor_id", "from": "member__visitor__id"},
                    {"name": "visitor_key", "fk": visitor_fk},
                ],
            },
            {
                "name": "fact_holder",
                "role": "fact",
                "source": {
                    "grain": "history_point",
                    "kind": COMMITMENT_KIND,
                    "property": "holder",
                },
                "key": ["id", "at"],
                "columns": [
                    {"name": "id", "from": "record_id"},
                    {"name": "at", "from": "sim_time"},
                    {"name": "owner_key", "fk": {"to": "dim_owner", "via": "value"}},
                ],
            },
            {
                "name": "dim_desk",
                "role": "dim",
                "scd": "type2",
                "source": {"grain": "records", "kind": COMMITMENT_KIND},
                "key": ["id", "valid_from"],
                "columns": [
                    {"name": "id", "from": "record_id"},
                    {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
                    {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
                    {"name": "holder", "from": "prop__holder"},
                    {"name": "head", "from": "prop__head"},
                ],
            },
        ],
    )

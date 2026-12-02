"""Row and element-column helpers shared by the declared-type fixture builders.

Each returns a mapping `write_emit` takes verbatim: a records row's structural
prefix, a membership interval, a history row, or a collection's element
columns. Every value is the caller's; the helpers fix only the trunk
`fork_path` and the column names the contract gives.
"""

from __future__ import annotations


def member_columns(field: str, kinds: tuple[str, ...]) -> tuple[dict[str, object], ...]:
    """A membership reference field's `member__<f>__kind` / `__id` pair."""
    return (
        {
            "name": f"member__{field}__kind",
            "type": "VARCHAR",
            "references_kinds": sorted(kinds),
        },
        {"name": f"member__{field}__id", "type": "VARCHAR"},
    )


def role_elements() -> tuple[dict[str, object], ...]:
    """The element columns of a roles collection."""
    return (
        {"name": "elem__lifecycle", "type": "VARCHAR"},
        {"name": "elem__run", "type": "BIGINT"},
    )


def structural_row(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    origin: str,
    origin_number: int | None,
) -> dict[str, object]:
    """A records row's structural prefix on the trunk; every row is active."""
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "created_sim_time": created,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": last_mutation,
        "record_index": record_index,
        "origin": origin,
        "origin_number": origin_number,
    }


def membership_row(
    record_id: str,
    joined: int,
    left: int | None,
    join_index: int,
    elements: dict[str, object],
) -> dict[str, object]:
    """One membership interval on the trunk."""
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "joined_sim_time": joined,
        "left_sim_time": left,
        "join_index": join_index,
        **elements,
    }


def history_row(
    kind: str, record_id: str, prop: str, sim_time: int, value: str | None
) -> dict[str, object]:
    """One history row on the trunk."""
    return {
        "fork_path": "trunk",
        "kind": kind,
        "record_id": record_id,
        "property": prop,
        "sim_time": sim_time,
        "value": value,
    }

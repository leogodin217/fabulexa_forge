"""The host world (`write_hosts_emit`): `log` records each naming one `host`,
whose ids and presentation keys the test picks. The orphan-key tests, the chained
corrupt tests and the corrupter's scale tests read it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from _support.emit_rows import structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    reference_columns,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

_LISTED = (OriginDecl("listed", "listed"),)


@dataclass(frozen=True)
class Host:
    """One `host` record; its `record_index` is its position."""

    record_id: str
    presentation_id: str | None
    """Its key as DuckDB text; None for NULL."""


def host_decls(key_type: str) -> tuple[TypeDecl, TypeDecl]:
    """The `host` type, keyed by `key_type`, and the `log` type naming it."""
    return (
        TypeDecl(
            name="host",
            role="dimension",
            origins=_LISTED,
            presentation_id_type=key_type,
        ),
        TypeDecl(
            name="log",
            role="dimension",
            origins=_LISTED,
            properties=reference_columns(
                "host", "host", history_tracked=False, temporal_class="slice_only"
            ),
        ),
    )


def host_presentation_keys(key_type: str) -> dict[str, object]:
    """The `presentation_keys` block of the host world keyed by `key_type`: a
    `uuid` key space for a UUID key, an unprefixed counter for any other."""
    space = (
        key_space("uuid")
        if key_type == "UUID"
        else key_space("counter", prefix="", width=0, start=1)
    )
    return {"host": {"key": partition_key(space)}}


def write_hosts_emit(
    dest: Path, key_type: str, hosts: Sequence[Host], named: Sequence[int]
) -> Path:
    """Write the host world into `dest` (created): `hosts`, and one log per
    entry of `named`, naming the host at that position.

    Args:
        dest: The emit directory.
        key_type: The hosts' `presentation_id` type.
        hosts: Every host, `record_index` order.
        named: The host each log names.

    Returns:
        `dest`.
    """
    dest.mkdir()
    write_emit(
        dest,
        types=host_decls(key_type),
        rows={
            "records__host": [
                {
                    **structural_row(host.record_id, index, 0, 0, "listed", None),
                    "presentation_id": host.presentation_id,
                }
                for index, host in enumerate(hosts)
            ],
            "records__log": [
                {
                    **structural_row(f"log{index:05d}", index, 0, 0, "listed", None),
                    "prop__host": hosts[position].record_id,
                    "ref_index__host": position,
                }
                for index, position in enumerate(named)
            ],
        },
        extra={"presentation_keys": host_presentation_keys(key_type)},
    )
    return dest

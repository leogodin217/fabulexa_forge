"""The membership fan-out fixture emit and its dimensional export config.

Shared by `tests/exporters/dimensional/test_membership_fanout.py` (Claim 26)
and the sprint's Phase 4 demo; written through `write_emit`.

`engine__enrollment` owners over `person` members through the field `player`,
element `elem__role`, each row's interval [join_index, join_index + 1):

- t01: lead p001 twice (a rejoin), coach p002 twice
- t02: lead p001, lead p002 (distinct members)
- t03: lead p003, lead p001, lead p003 (three rows, two members), coach p001
- t04: no member

Every person is last mutated at T=1, the point-in-time FK's firing time. The
trunk is sliced at 6, where t05's last interval ends.

`PRODUCT_MEMBERS` (written with `PRODUCT_TEAMS` in place of the above) is
one team whose two edges each repeat a member, for `fact_lead_coach`'s
product (Claim 26: a grain row yields ∏ m_e rows where it yielded ∏ k_e):

- t05: lead p001, lead p002, lead p001 (k = 3, m = 2); coach p003,
  coach p001, coach p003 (k = 3, m = 2)

`FANOUT_CONFIG` is the dimensional export an author writes in YAML:
`fact_lead` (one membership edge, `elem__role: lead`), `fact_lead_coach`
(two edges, lead and coach), `dim_team` (a records-grain dimension over the
coach edge) and `fact_person_team` (a point-in-time membership FK as of
each person's `last_mutation_sim_time`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import member_columns, membership_row, structural_row
from _support.sidecar_builder import EngineKindDecl, OriginDecl, TypeDecl, write_emit

if TYPE_CHECKING:
    from pathlib import Path

_MEMBERS = (
    ("t01", "p001", "lead"),
    ("t01", "p001", "lead"),
    ("t01", "p002", "coach"),
    ("t01", "p002", "coach"),
    ("t02", "p001", "lead"),
    ("t02", "p002", "lead"),
    ("t03", "p003", "lead"),
    ("t03", "p001", "lead"),
    ("t03", "p003", "lead"),
    ("t03", "p001", "coach"),
)
_TEAMS = ("t01", "t02", "t03", "t04")

PRODUCT_MEMBERS = (
    ("t05", "p001", "lead"),
    ("t05", "p002", "lead"),
    ("t05", "p001", "lead"),
    ("t05", "p003", "coach"),
    ("t05", "p001", "coach"),
    ("t05", "p003", "coach"),
)
PRODUCT_TEAMS = ("t05",)

FANOUT_CONFIG = """\
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_person
      role: dim
      scd: type1
      source: {grain: records, kind: person}
      key: [person_id]
      columns:
        - {name: person_id, from: record_id}
    - name: fact_lead
      role: fact
      source: {grain: records, kind: engine__enrollment}
      key: [team_id]
      columns:
        - {name: team_id, from: record_id}
        - name: lead_id
          fk: {to: dim_person, via: membership, member_field: player,
               where: {elem__role: lead}}
    - name: fact_lead_coach
      role: fact
      source: {grain: records, kind: engine__enrollment}
      key: [team_id]
      columns:
        - {name: team_id, from: record_id}
        - name: lead_id
          fk: {to: dim_person, via: membership, member_field: player,
               where: {elem__role: lead}}
        - name: coach_id
          fk: {to: dim_person, via: membership, member_field: player,
               where: {elem__role: coach}}
    - name: dim_team
      role: dim
      scd: type1
      source: {grain: records, kind: engine__enrollment}
      key: [team_id]
      columns:
        - {name: team_id, from: record_id}
        - name: coach_id
          fk: {to: dim_person, via: membership, member_field: player,
               where: {elem__role: coach}}
    - name: fact_person_team
      role: fact
      source: {grain: records, kind: person}
      key: [person_id]
      columns:
        - {name: person_id, from: record_id}
        - name: team_id
          fk: {to: dim_team, via: membership, member_field: player,
               as_of: last_mutation_sim_time, member_path: []}
"""


def write_fanout_emit(
    dest: Path,
    members: tuple[tuple[str, str, str], ...] = _MEMBERS,
    teams: tuple[str, ...] = _TEAMS,
) -> None:
    """Write the module docstring's fixture to `dest`: `teams` owning the
    (owner, member, role) rows `members`."""
    listed = (OriginDecl("listed", "listed"),)
    join_indexes: dict[str, int] = {}
    rows: list[dict[str, object]] = []
    for owner, member, member_role in members:
        join_index = join_indexes.get(owner, 0)
        join_indexes[owner] = join_index + 1
        rows.append(
            membership_row(
                owner,
                join_index,
                join_index + 1,
                join_index,
                {
                    "member__player__kind": "person",
                    "member__player__id": member,
                    "elem__role": member_role,
                },
            )
        )
    write_emit(
        dest,
        types=(TypeDecl(name="person", role="dimension", origins=listed),),
        engine_kinds=(
            EngineKindDecl(
                name="engine__enrollment",
                role="dimension",
                description="A team",
                columns=(),
                element_columns={
                    "members": (
                        *member_columns("player", ("person",)),
                        {"name": "elem__role", "type": "VARCHAR"},
                    )
                },
            ),
        ),
        rows={
            "records__person": [
                structural_row(f"p00{n}", n - 1, 0, 1, "listed", None)
                for n in (1, 2, 3)
            ],
            "records__engine__enrollment": [
                structural_row(team, index, 0, 0, "engine", None)
                for index, team in enumerate(teams)
            ],
            "membership__engine__enrollment__members": rows,
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 6,
                "replication": "",
            },
        ),
    )

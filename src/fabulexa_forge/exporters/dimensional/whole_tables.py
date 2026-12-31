"""Tables of a warehouse stored whole, beside what the warehouse delivers of them.

A window delivers a day's changes of a table, and an ask some of the tables; what
an author's query reads is every row of its inputs as they stand at that moment.
`WholeTables` names the tables wanted so and collects them: the compile stores
each once (`reader.staging`), and what it delivers of such a table, whole or as
changes, is read from the same stored rows.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from fabulexa_forge.reader.staging import (
    create_temp_table_from,
    staged_reference,
    staged_relation,
)

if TYPE_CHECKING:
    from fabulexa_forge.exporters.query_spec import QuerySpec


class WholeTables:
    """The tables wanted whole at one moment, and what the compile stored of them.

    names: The output names wanted.
    specs: Filled by the compile, name -> the table whole at the moment: the
        table's spec, its one part a SELECT of every row in the table's order. A
        wanted table that a marked bundle omits has no entry.
    selects: Filled beside `specs`, name -> the same rows as one SELECT that reads
        nothing stored here, so that its columns can be described before the table is
        built.
    """

    def __init__(self, names: frozenset[str]) -> None:
        """Ask for `names`; nothing is stored yet.

        Args:
            names: The output names wanted.
        """
        self.names = names
        self.specs: dict[str, QuerySpec] = {}
        self.selects: dict[str, str] = {}

    def store(self, spec: "QuerySpec", horizon: int | None) -> "QuerySpec":
        """Have a wanted table's rows stored, and read from there.

        Each part is stored as a relation of its own, so a day's changes can still
        be taken part by part, as they are ordered; `specs` reads the parts one
        after the other. Like every staged relation, one is built when it is first
        read.

        Args:
            spec: One table's compiled spec at the moment, whole.
            horizon: The moment, with which the stored rows go; None for a table
                that is the same at every moment, stored once for the emit.

        Returns:
            For a wanted table, `spec` with each part read from its stored rows;
            any other `spec` unchanged.
        """
        if spec.table_name not in self.names:
            return spec
        self.selects[spec.table_name] = " UNION ALL ".join(
            f"SELECT * FROM ({part})" for part in spec.parts
        )
        relations = tuple(
            staged_relation(partial(create_temp_table_from, part), horizon, False)
            for part in spec.parts
        )
        stored = replace(
            spec,
            parts=tuple(staged_reference(relation) for relation in relations),
            staged=spec.staged + relations,
        )
        self.specs[spec.table_name] = replace(
            stored, parts=(" UNION ALL ".join(stored.parts),)
        )
        return stored

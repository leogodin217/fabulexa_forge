"""The builder scaffold of the base exporter's tests: declared-type emits.

Each builder writes one emit through `_support.sidecar_builder.write_emit`
only (a corrupted shape through a named `Defect`) and returns the emit
directory. Every builder keeps the scenario of its `_base_fixtures.py`
namesake — record ids, sim times, values and presentation keys — on a trunk
sliced at `5 * DAY_NS` with a UTC `runtime` anchor from 2024-01-01. Every
kind is a listed-origin dimension type with no lifecycle, capacity or
collection.

Where the base-format contract forces a difference from the old fixtures:

- Every records row carries `origin` (`listed`) and `origin_number` (NULL),
  and the sidecar carries the `types` registry the builder derives.
- `record_index` is an identity column the builder derives; each kind's rows
  number from 0 in creation order, as before.
- Every reference target is a declared kind, and each `ref_index__<p>`
  holds the referenced record's `record_index` (NULL where the id names no
  record or the property is absent), where the old fixtures left it NULL.
- A kind with a tracked `status` has a genesis history row for every
  record (C11, C13), so `p001` carries its admitted -> active -> discharged
  trail wherever it appears, and the corrupted patients theirs.
- A corrupted shape is a named `Defect` over a consistent emit: the
  dangling `t999` lead of `build_reference_edge_emit`'s a002, the shared
  `presentation_id` 999, and the duplicated `w001` target row.
- A kind carries `presentation_id` iff `presentation_keys` claims it, so
  the unclaimed `doctor` has no `presentation_id` column (identity keys
  only).
- Records tables are in kind-name order, so `build_multi_kind_base_emit`'s
  sidecar declares `doctor` before `patient`.

`build_any_kind_reference_emit` has no `_base_fixtures.py` namesake: it is
the any-kind reference scenario (`engine__queue`'s references over two
declared types, one with an empty `references_kinds`), optionally with the
`UNDECLARED_KIND_CELL` defect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    import duckdb

DAY_NS = 86_400 * 1_000_000_000  # one civil day, in sim-time nanoseconds

_TRUNK: tuple[dict[str, object], ...] = (
    {"fork_path": "trunk", "parent": None, "slice_at": 5 * DAY_NS, "replication": ""},
)

_RUNTIME: dict[str, object] = {
    "timezone": "UTC",
    "start_datetime": "2024-01-01T00:00:00+00:00",
}

_LISTED = OriginDecl("listed", "listed")


def _constant(name: str, duckdb_type: str) -> dict[str, object]:
    """An untracked, constant-class property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=False, temporal_class="constant"
    )


_STATUS = prop_column(
    "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
)


def _dimension(
    kind: str,
    properties: Sequence[dict[str, object]] = (),
    *,
    presentation_id_type: str | None = None,
) -> TypeDecl:
    """One listed-origin dimension type with no lifecycle, capacity or collection."""
    return TypeDecl(
        name=kind,
        role="dimension",
        origins=(_LISTED,),
        properties=tuple(properties),
        presentation_id_type=presentation_id_type,
    )


_PATIENT = _dimension(
    "patient", (_STATUS, _constant("age", "BIGINT")), presentation_id_type="BIGINT"
)
PATIENT_COUNTER_KEYS: dict[str, object] = {
    "patient": {"key": partition_key(key_space("counter", prefix="", width=4, start=1))}
}
"""A counter-class `patient` claim: the `presentation_keys` block a builder
whose `patient` carries `presentation_id` writes unless the caller supplies
its own."""
_DOCTOR = _dimension("doctor")
_TARGET = _dimension("target")
_ACTOR = _dimension(
    "actor",
    (
        *reference_columns(
            "lead_id", "target", history_tracked=False, temporal_class="constant"
        ),
        *reference_columns(
            "backup_id", "target", history_tracked=False, temporal_class="constant"
        ),
    ),
)


def _record(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    *,
    deactivated_at: int | None = None,
    presentation_id: object = None,
    **values: object,
) -> dict[str, object]:
    """One listed-origin records row on the trunk.

    Args:
        record_id: `record_id`.
        record_index: `record_index`.
        created: `created_sim_time`.
        last_mutation: `last_mutation_sim_time`.
        deactivated_at: `deactivated_at`; a value also sets `active` False.
        presentation_id: `presentation_id`; the column is written iff not None.
        **values: Every value column (`prop__<p>`, `ref_index__<p>`) by name.

    Returns:
        The row mapping, keyed by column name.
    """
    row = {
        **structural_row(
            record_id, record_index, created, last_mutation, _LISTED.origin_id, None
        ),
        **values,
    }
    if deactivated_at is not None:
        row.update(active=False, deactivated_at=deactivated_at)
    if presentation_id is not None:
        row["presentation_id"] = presentation_id
    return row


def _write(
    dest: Path,
    types: Sequence[TypeDecl],
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    *,
    presentation_keys: Mapping[str, object] | None = None,
    defect: Defect | None = None,
    engine_kinds: Sequence[EngineKindDecl] = (),
) -> Path:
    """Write the emit on the sliced trunk with the UTC anchor.

    Args:
        dest: The emit directory.
        types: The declared types.
        rows: Table name -> rows.
        presentation_keys: The sidecar `presentation_keys` block, or None for
            none.
        defect: The one named defect of a corrupted shape, or None.
        engine_kinds: The declared engine kinds.

    Returns:
        dest.
    """
    extra: dict[str, object] = {"runtime": _RUNTIME}
    if presentation_keys is not None:
        extra["presentation_keys"] = presentation_keys
    write_emit(
        dest,
        types=types,
        engine_kinds=engine_kinds,
        rows=rows,
        branches=_TRUNK,
        extra=extra,
        defect=defect,
    )
    return dest


def _patient_p001() -> dict[str, object]:
    """Patient p001: created day 0, last mutated day 4, status discharged."""
    return _record(
        "p001",
        0,
        0,
        4 * DAY_NS,
        presentation_id=1001,
        prop__status="discharged",
        prop__age=30,
    )


def _p001_status_history() -> list[dict[str, object]]:
    """Patient p001's status trail: admitted 0, active 2*DAY, discharged 4*DAY."""
    return [
        history_row("patient", "p001", "status", sim_time, value)
        for sim_time, value in (
            (0, "admitted"),
            (2 * DAY_NS, "active"),
            (4 * DAY_NS, "discharged"),
        )
    ]


def build_base_test_emit(
    tmp_path: Path, *, presentation_keys: dict[str, object] | None = None
) -> Path:
    """Build the `patient`-kind emit for `build_base_render_sql`.

    - p001: created at 0, tracked `prop__status` "admitted" -> "active" (at
      2*DAY) -> "discharged" (at 4*DAY); constant `prop__age` 30; active at
      the tape's end.
    - a002: created at 0, deactivated at 2*DAY; status seeded once
      ("waiting"), never reasserted.
    - p003: created exactly at 1*DAY — absent from a state-at reconstruction
      whose horizon is 1*DAY.

    Args:
        tmp_path: Directory to write the emit artifacts into.
        presentation_keys: The sidecar `presentation_keys` block, or None
            for the counter-class `patient` claim `PATIENT_COUNTER_KEYS`.

    Returns:
        tmp_path (the emit directory).
    """
    records = [
        _patient_p001(),
        _record(
            "a002",
            1,
            0,
            2 * DAY_NS,
            deactivated_at=2 * DAY_NS,
            presentation_id=1002,
            prop__status="waiting",
            prop__age=45,
        ),
        _record(
            "p003",
            2,
            DAY_NS,
            DAY_NS,
            presentation_id=1003,
            prop__status="admitted",
            prop__age=50,
        ),
    ]
    history = [
        *_p001_status_history(),
        history_row("patient", "a002", "status", 0, "waiting"),
        history_row("patient", "p003", "status", DAY_NS, "admitted"),
    ]
    return _write(
        tmp_path,
        (_PATIENT,),
        {"records__patient": records, "history": history},
        presentation_keys=(
            PATIENT_COUNTER_KEYS if presentation_keys is None else presentation_keys
        ),
    )


def build_base_render_election_emit(tmp_path: Path) -> Path:
    """Build a `patient`-kind emit for render/date_parse election tests: a
    VARCHAR `prop__signup_date` (a date_parse candidate) beside the lifecycle
    columns a `render` election targets.

    - p001: created day 0, deactivated day 2, signup_date '2024-01-15'.
    - p002: created day 0, never deactivated, signup_date NULL (a date_parse
      lets NULL flow through untouched).

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    patient = _dimension(
        "patient",
        (_STATUS, _constant("signup_date", "VARCHAR")),
        presentation_id_type="BIGINT",
    )
    records = [
        _record(
            "p001",
            0,
            0,
            2 * DAY_NS,
            deactivated_at=2 * DAY_NS,
            presentation_id=1001,
            prop__status="admitted",
            prop__signup_date="2024-01-15",
        ),
        _record(
            "p002",
            1,
            0,
            0,
            presentation_id=1002,
            prop__status="admitted",
            prop__signup_date=None,
        ),
    ]
    history = [
        history_row("patient", "p001", "status", 0, "admitted"),
        history_row("patient", "p002", "status", 0, "admitted"),
    ]
    return _write(
        tmp_path,
        (patient,),
        {"records__patient": records, "history": history},
        presentation_keys=PATIENT_COUNTER_KEYS,
    )


#: `prop__requested_offset_ns` shares `created_sim_time`'s raw ns value (an
#: `instant` renders identically to a structural instant of the same value).
_VALUE_ELECTION_OFFSET_NS = 5 * 3600 * 1_000_000_000


def build_base_value_election_emit(tmp_path: Path) -> Path:
    """Build the value-rendering-election fixture: one `widget` kind, one row
    w001, carrying one payload column per value election (`decimal`:
    `prop__error_rate` DOUBLE; `instant`: `prop__requested_offset_ns` BIGINT,
    the raw ns of `created_sim_time`; `json_precision`: `prop__context`
    VARCHAR JSON) beside an unelected VARCHAR `prop__opened_at`.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    widget = _dimension(
        "widget",
        (
            _constant("error_rate", "DOUBLE"),
            _constant("requested_offset_ns", "BIGINT"),
            _constant("opened_at", "VARCHAR"),
            _constant("context", "VARCHAR"),
        ),
    )
    record = _record(
        "w001",
        0,
        _VALUE_ELECTION_OFFSET_NS,
        _VALUE_ELECTION_OFFSET_NS,
        prop__error_rate=12.3456,
        prop__requested_offset_ns=_VALUE_ELECTION_OFFSET_NS,
        prop__opened_at="2024-02-01",
        prop__context='{"discount_pct": 0.125, "note": "vip"}',
    )
    return _write(tmp_path, (widget,), {"records__widget": [record]})


def _share_presentation_id(conn: duckdb.DuckDBPyConnection) -> None:
    """Give every patient the one `presentation_id` 999."""
    conn.execute('UPDATE "records__patient" SET "presentation_id" = 999')


_SHARED_PRESENTATION_ID = Defect(
    name="shared_presentation_id", database=_share_presentation_id
)
"""Both patients carry `presentation_id` 999: a corrupted elected key."""


def build_corrupted_presentation_id_patient_emit(tmp_path: Path) -> Path:
    """Build a `patient`-kind emit whose two records p001 and p002 share the
    `presentation_id` 999 under a counter-class claim — the self-identity
    guard's target.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    records = [
        _record(
            record_id,
            record_index,
            0,
            0,
            presentation_id=presentation_id,
            prop__status="admitted",
            prop__age=30,
        )
        for record_id, record_index, presentation_id in (
            ("p001", 0, 998),
            ("p002", 1, 999),
        )
    ]
    history = [
        history_row("patient", record_id, "status", 0, "admitted")
        for record_id in ("p001", "p002")
    ]
    return _write(
        tmp_path,
        (_PATIENT,),
        {"records__patient": records, "history": history},
        presentation_keys=PATIENT_COUNTER_KEYS,
        defect=_SHARED_PRESENTATION_ID,
    )


def _actor(
    record_id: str,
    record_index: int,
    lead: tuple[str | None, int | None],
    backup: tuple[str | None, int | None],
) -> dict[str, object]:
    """One actor row created at 0: each reference as (id, target record_index)."""
    return _record(
        record_id,
        record_index,
        0,
        0,
        prop__lead_id=lead[0],
        ref_index__lead_id=lead[1],
        prop__backup_id=backup[0],
        ref_index__backup_id=backup[1],
    )


def _dangle_a002_lead(conn: duckdb.DuckDBPyConnection) -> None:
    """Point actor a002's `lead_id` at t999, a target no record carries."""
    conn.execute(
        'UPDATE "records__actor" SET "prop__lead_id" = \'t999\','
        ' "ref_index__lead_id" = NULL WHERE "record_id" = \'a002\''
    )


_DANGLING_A002_LEAD = Defect(name="dangling_a002_lead", database=_dangle_a002_lead)
"""Actor a002's `lead_id` names t999, which resolves to no target (a dangling
reference)."""


def build_reference_edge_emit(
    tmp_path: Path,
    *,
    target_presentation_id: bool = False,
    presentation_keys: dict[str, object] | None = None,
) -> Path:
    """Build a two-kind emit for reference-edge key-column render tests.

    `target` has no properties (plus a VARCHAR `presentation_id` when
    `target_presentation_id=True`); `actor` carries two constant references
    onto `target`, `lead_id` and `backup_id`, covering every key/value
    scenario at the mid-tape horizon `2*DAY_NS + 1`:

    - t001: created day 0, never deactivated ("T001").
    - t002: created day 0, deactivated day 1 — still resolvable ("T002").
    - t003: created day 3 — absent from the mid-tape horizon's index
      relation, present at the tape's end ("T003").
    - a001: lead t001, backup t002 (resolved despite deactivation).
    - a002: lead t999 (dangling — no such target), backup t001.
    - a003: lead NULL (absent property), backup t001.
    - a004: lead t003 (key NULL mid-tape, resolved at the tape's end),
      backup t001.

    Every actor is created at 0.

    Args:
        tmp_path: Directory to write the emit artifacts into.
        target_presentation_id: Give `target` a `presentation_id` column,
            so a `target` election can elect it.
        presentation_keys: An optional sidecar `presentation_keys` block —
            a `target` claim, supplied alongside `target_presentation_id`.

    Returns:
        tmp_path (the emit directory).
    """
    target = (
        _dimension("target", presentation_id_type="VARCHAR")
        if target_presentation_id
        else _TARGET
    )
    targets = [
        _record(
            record_id,
            record_index,
            created,
            created if deactivated_at is None else deactivated_at,
            deactivated_at=deactivated_at,
            presentation_id=record_id.upper() if target_presentation_id else None,
        )
        for record_id, record_index, created, deactivated_at in (
            ("t001", 0, 0, None),
            ("t002", 1, 0, DAY_NS),
            ("t003", 2, 3 * DAY_NS, None),
        )
    ]
    actors = [
        _actor("a001", 0, ("t001", 0), ("t002", 1)),
        _actor("a002", 1, ("t001", 0), ("t001", 0)),
        _actor("a003", 2, (None, None), ("t001", 0)),
        _actor("a004", 3, ("t003", 2), ("t001", 0)),
    ]
    return _write(
        tmp_path,
        (target, _ACTOR),
        {"records__target": targets, "records__actor": actors},
        presentation_keys=presentation_keys,
        defect=_DANGLING_A002_LEAD,
    )


def _duplicate_w001_row(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert one exact extra copy of target w001's records row."""
    conn.execute(
        'INSERT INTO "records__target"'
        ' SELECT * FROM "records__target" WHERE "record_id" = \'w001\''
    )


_DUPLICATED_W001_ROW = Defect(name="duplicated_w001_row", database=_duplicate_w001_row)
"""One exact extra copy of target w001's records row (a row-duplicated emit)."""


def build_duplicated_target_emit(tmp_path: Path) -> Path:
    """Build a two-kind emit whose target table holds `w001`'s row twice,
    identically — the record-index resident's DISTINCT must keep actor g001's
    edge-key join (lead w001, backup NULL) from fanning the spine out.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    return _write(
        tmp_path,
        (_TARGET, _ACTOR),
        {
            "records__target": [_record("w001", 0, 0, 0)],
            "records__actor": [_actor("g001", 0, ("w001", 0), (None, None))],
        },
        defect=_DUPLICATED_W001_ROW,
    )


def build_base_keys_emit(tmp_path: Path) -> Path:
    """Build a two-kind emit for `declare_keys` engine tests: `patient` (p001)
    carries a record_index-class presentation_keys claim, `doctor` (d001)
    carries none — declared identity keys only.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    return _write(
        tmp_path,
        (_PATIENT, _DOCTOR),
        {
            "records__patient": [_patient_p001()],
            "records__doctor": [_record("d001", 0, 0, 4 * DAY_NS)],
            "history": _p001_status_history(),
        },
        presentation_keys={
            "patient": {
                "key": partition_key(
                    key_space("record_index", prefix="", width=4, start=1)
                )
            },
        },
    )


def build_multi_kind_base_emit(tmp_path: Path) -> Path:
    """Build a two-kind emit: `patient` (p001) and `doctor` (zero rows).

    The engine's kind-order and zero-row-still-emitted contract tests.

    Args:
        tmp_path: Directory to write the emit artifacts into.

    Returns:
        tmp_path (the emit directory).
    """
    return _write(
        tmp_path,
        (_PATIENT, _DOCTOR),
        {"records__patient": [_patient_p001()], "history": _p001_status_history()},
        presentation_keys=PATIENT_COUNTER_KEYS,
    )


#: The any-kind scenario's engine kind: `engine__queue`, whose `head` the
#: contract makes an any-kind reference (`engine__decision` would add C18's
#: lifecycle-run clause, which needs lifecycles on both targets).
QUEUE_KIND = "engine__queue"

_CUSTOMER = _dimension("customer", presentation_id_type="VARCHAR")
_ORDER = TypeDecl(
    name="order", role="fact", origins=(_LISTED,), presentation_id_type="BIGINT"
)
_QUEUE = EngineKindDecl(
    name=QUEUE_KIND,
    role="dimension",
    description="A queue whose head is a customer or an order",
    columns=(
        *any_kind_reference_columns(
            "head",
            ("customer", "order"),
            history_tracked=False,
            temporal_class="constant",
        ),
        *any_kind_reference_columns(
            "idle", (), history_tracked=False, temporal_class="constant"
        ),
    ),
)

ANY_KIND_PRESENTATION_KEYS: dict[str, object] = {
    "customer": {
        "key": partition_key(key_space("counter", prefix="C", width=3, start=1))
    },
    "order": {"key": partition_key(key_space("counter", prefix="", width=4, start=1))},
}
"""Counter-class claims on `customer` (VARCHAR `C001`...) and `order` (BIGINT
`5001`...), so either target can elect `presentation_id`."""


def _queue(
    record_id: str, record_index: int, head: tuple[str, str, int] | None
) -> dict[str, object]:
    """One queue created at 0; `head` is (kind, record_id, record_index)."""
    kind, target_id, target_index = head if head is not None else (None, None, None)
    return {
        **structural_row(record_id, record_index, 0, 0, "engine", None),
        "prop__head": target_id,
        "ref_kind__head": kind,
        "ref_index__head": target_index,
        "prop__idle": None,
        "ref_kind__idle": None,
        "ref_index__idle": None,
    }


def _relabel_q02_head_kind(conn: duckdb.DuckDBPyConnection) -> None:
    """Make queue q02's `ref_kind__head` name `widget`, a kind outside the
    column's `references_kinds` (its id `o01` and index kept)."""
    conn.execute(
        f'UPDATE "records__{QUEUE_KIND}" SET "ref_kind__head" = \'widget\''
        " WHERE \"record_id\" = 'q02'"
    )


UNDECLARED_KIND_CELL = Defect(
    name="undeclared_kind_cell", database=_relabel_q02_head_kind
)
"""Queue q02's `ref_kind__head` names `widget`, outside the declared targets
`customer` / `order` (C17); its id `o01` is kept."""


def build_any_kind_reference_emit(
    tmp_path: Path, *, defect: Defect | None = None
) -> Path:
    """Build the any-kind reference emit: two declared types and an engine
    kind whose references span them.

    - `customer` (VARCHAR `presentation_id`): k01 ("C001", index 0) created
      at 0; k02 ("C002", index 1) created at 3*DAY.
    - `order` (BIGINT `presentation_id`): o01 (5001, index 0) created at 0.
    - `engine__queue`, every row created at 0, with the constant any-kind
      `head` over `customer` / `order` and the any-kind `idle` whose
      `references_kinds` is empty (NULL on every row):
      q01 head customer k01; q02 head order o01; q03 head customer k02 (its
      key NULL under a horizon at or before 3*DAY, resolved at the tape's
      end); q04 no head.

    Both types carry `ANY_KIND_PRESENTATION_KEYS`' claims.

    Args:
        tmp_path: Directory to write the emit artifacts into.
        defect: The one named defect (`UNDECLARED_KIND_CELL`), or None.

    Returns:
        tmp_path (the emit directory).
    """
    customers = [
        _record("k01", 0, 0, 0, presentation_id="C001"),
        _record("k02", 1, 3 * DAY_NS, 3 * DAY_NS, presentation_id="C002"),
    ]
    orders = [_record("o01", 0, 0, 0, presentation_id=5001)]
    queues = [
        _queue("q01", 0, ("customer", "k01", 0)),
        _queue("q02", 1, ("order", "o01", 0)),
        _queue("q03", 2, ("customer", "k02", 1)),
        _queue("q04", 3, None),
    ]
    return _write(
        tmp_path,
        (_CUSTOMER, _ORDER),
        {
            "records__customer": customers,
            "records__order": orders,
            f"records__{QUEUE_KIND}": queues,
        },
        presentation_keys=ANY_KIND_PRESENTATION_KEYS,
        defect=defect,
        engine_kinds=(_QUEUE,),
    )

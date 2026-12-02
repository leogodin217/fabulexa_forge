# Sprint: any-kind-folds-and-trail

Sprint 1 of Doc 3's cut (`docs/sprints/source-and-base-over-declared-types-cut.md`).
Design: `docs/architecture/pending/source-and-base-over-declared-types.md` § Any-kind
references in the folds, § Source: `updated_at` is the recorded trail, § Tests and the
port ledger; Decisions 3, 12, 22, 25, 30; claims 1–8 and 42's entry-point half (cited
below as "the doc").

## Purpose

The two folds both exporters compose reconstruct an any-kind reference as an id beside
its kind, so a tracked one no longer reads `order:o03` where the records table holds
`o03`, and one resident computes the recorded trail every `updated_at` will read. An
author sees it first in a stream: `engine__queue.head` publishes `o03`, then `k02`,
instead of `order:o03`, then `customer:k02`.

## Scope

**Capabilities touched:**
- derivations: state-at-any-kind-pair, row-state-events-any-kind-pair,
  recorded-trail-resident
- streaming: fold-kind-column-skip (Decision 25)
- test-infrastructure: shared-spanning-fixture, fold-tests-on-the-builder

**Not included:** the reader's membership locator and `column_target_kinds` (with
their first consumers, sprints 3 and 2); every base and source change; the
record-index and presentation-key residents and their ledgered tests; how streaming
or playback present the kind column (forward constraints, the doc).

## Breaking Changes

- **The fold relations.** State-at (both entry points) and row-state-events carry
  `ref_kind__<p>` immediately after every selected any-kind `prop__<p>`;
  `resolve_stream_columns` and `fold_row_column_names` list it. Every consumer selects
  by name or destructures through those producers, so base and source ignore it until
  their ports, and playback's record-state table carries it (the doc's forward
  constraint).
- **A tracked any-kind id is corrected.** The folds read the text after the history
  value's first colon. A stream's `head` value changes from `order:o03` to `o03`; base
  and source read the corrected id through the folds.
- **Streaming publishes no `ref_kind__` key** (Decision 25): its output-name resolution
  passes over those columns, so a stream's keys are unchanged.
- **Test-internal.** The spanning fixture moves to `tests/_support/spanning.py`
  (`write_dimensional_spanning` becomes `write_spanning`; `constant_property` moves
  with it); `spanning_dimensional_config*` stays in the dimensional `_spanning.py`.

## Decisions

The doc's decisions hold the design. Planning decisions (numbered across the cut's
planning; see the control report):

1. **The rebuilt fold tests get their own builder scaffold**,
   `tests/derivations/_fold_emits.py`. The retired `_fixtures.py` stays untouched: the
   ledgered `test_record_index.py` and `test_presentation_key.py` import it and stay
   with the derivations port (the doc's § Tests and the port ledger, fixed in place).
2. **The fold tests are rebuilt against the unchanged folds first** (phase 2), so they
   are the regression guard when phase 3 changes the folds. Phase 3's claim tests go
   in a new file, so phase 2's files and phase 3's are disjoint.
3. **The fixture's `slice_only` write is a lifecycle re-entry**: customer k02
   re-enters `member` at 70, so `prop__entered__loyalty` and `last_mutation_sim_time`
   are 70 with no history row, and its trail stays 15. This is the format-15 shape the
   doc's problem 5 names, and it adds no column, kind or table to the fixture.
4. **The fixture's zero-row engine kind is `engine__pairing`**, owning a collection
   `pairs` whose member field `partner` lists `courier`; no records or membership rows.
   (security-logs' zero-row engine kind has the same name.)
5. **The duplicated-row emit is a named `Defect` of the spanning fixture**
   (`DUPLICATED_K01_ROW`: one exact extra copy of customer k01's records row, applied
   by `write_emit`'s `database` hook), so claim 42 and later sprints' claims 52 and 57
   read one emit written through `write_emit` only.
6. **The recorded trail lives in a new derivations module**, `recorded_trail.py`, next
   to the other residents; the truncated records presenter composes its horizoned
   entry point as a `LEFT JOIN` on `record_id` and `_build_recorded_trail` is deleted.
7. **Claim 8's test is a new streaming file** (`test_fold_kind_columns.py`): every
   other streaming test file that runs on builder emits has another subject, and the
   ledgered ones stay for the streaming port.

## Success Criteria

- [ ] Claims 1–8 and 42 (entry-point half) each decided by a named test; the delivery
      check maps each to file and line.
- [ ] On the spanning fixture, state-at reads q02's `head` as (`o03`, `order`) at
      horizon 40 and (`k02`, `customer`) at the tape's end; no fold row carries
      `<kind>:<id>` text.
- [ ] A JSONL stream over `engine__queue` publishes `head` as `o03` then `k02`, with no
      key derived from `ref_kind__head`; the Debezium value schema has no such field.
- [ ] k02's end-of-tape trail is 15 while its physical `last_mutation_sim_time` is 70.
- [ ] The 79 `derivations` ledger ids of `test_state_at.py`, `test_state_at_end.py` and
      `test_row_state_events.py` are gone and their tests pass on the builder.
- [ ] `make check` green through the gate script, ledger exact (no XPASS, no stale id).

## Contracts

### `src/fabulexa_forge/derivations/state_at.py`

```python
def build_state_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    horizon_ns: int,
) -> str:
    """Build the canonical state-at SELECT for one kind at a single horizon.

    Unchanged but for the any-kind pair. Columns: STATE_AT_COLUMNS,
    presentation_id when carried, then per selected property in sidecar
    column order `prop__<p>` (codec VARCHAR) — followed, when the column's
    entry carries `references_kind_column`, by `ref_kind__<p>`:
    - untracked (constant) sibling: the records `prop__<p>` and
      `ref_kind__<p>` values, each cast to VARCHAR, verbatim;
    - tracked sibling: the as-of history value split at its first colon by
      `split_any_kind_history_value` (kind before, id after; both NULL for a
      NULL value or one with no colon).
    A fixed reference is unchanged (one column). No fold column reads
    `ref_index__`, `origin` or `origin_number`.

    Args / Returns / Raises: as today.
    """


def build_state_at_end_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
) -> str:
    """The end-of-tape entry point: no horizon predicate; the same columns,
    any-kind pair included, and order as build_state_at_sql.

    Args / Returns / Raises: as today.
    """
```

### `src/fabulexa_forge/derivations/row_state_events.py`

```python
def resolve_stream_columns(
    sidecar: "Sidecar", kind: str, properties: frozenset[str]
) -> list[str]:
    """The one after-image column-order producer: 'record_id',
    'presentation_id' when carried, then per selected property in sidecar
    order 'prop__<p>', followed by 'ref_kind__<p>' when the column carries
    `references_kind_column`.

    Raises: as today.
    """


def fold_row_column_names(
    sidecar: "Sidecar", kind: str, properties: frozenset[str]
) -> list[str]:
    """ROW_STATE_EVENT_COLUMNS then resolve_stream_columns[1:] — so the
    any-kind kind column is listed too. Docstring updated; body unchanged."""


def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
) -> str:
    """Unchanged but for the any-kind pair. Each after-image column follows
    resolve_stream_columns; for an any-kind property `prop__<p>` and
    `ref_kind__<p>` are the records pair verbatim (constant sibling) or the
    as-of history value split at its first colon (tracked sibling), both
    NULL on a 'd' row, both NULL for a NULL or colon-less value. Event
    membership is unchanged: the kind column adds no event.

    Args / Returns / Raises: as today.
    """
```

### `src/fabulexa_forge/derivations/recorded_trail.py` (new)

```python
RECORDED_TRAIL_COLUMNS: tuple[str, ...] = ("record_id", "recorded_trail")


def build_recorded_trail_at_sql(fork_path: str, kind: str, at_sim_time: int) -> str:
    """The recorded trail at an inclusive position T.

    Per record of `kind` created at or before T: greatest(created_sim_time,
    its latest `history` sim_time <= T over every property of the kind,
    deactivated_at when <= T), grouped by record_id with each component the
    greatest over the record's rows, so one row per record_id even on a
    row-duplicated emit (Decision 30). Membership activity is not a
    component. A join relation with no ORDER BY. Reads
    `main."records__<kind>"` and `main."history"` schema-qualified and bounds
    both by T: it is composed inside the truncated records presenter, under
    the shadow wrap, where a bare name would bind the presenter's own
    relation.

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        at_sim_time: Inclusive position T (ns).

    Returns:
        A SELECT of RECORDED_TRAIL_COLUMNS.
    """


def build_recorded_trail_end_sql(fork_path: str, kind: str) -> str:
    """The recorded trail at the tape's end: no horizon predicate; one row
    per record_id, grouped as the horizoned entry point is. Reads
    `records__<kind>` and `history` by bare name, so composed under the
    truncated tape's shadow wrap it is the trail at the truncation.

    Args:
        fork_path: The sole branch.
        kind: The records kind.

    Returns:
        A SELECT of RECORDED_TRAIL_COLUMNS.
    """
```

Both are exported from `fabulexa_forge.derivations` beside the other residents.

### `src/fabulexa_forge/derivations/truncated_tape.py`

`build_truncated_records_sql` keeps its signature, columns and values;
`last_mutation_sim_time` is read from `build_recorded_trail_at_sql(fork_path, kind,
at_sim_time)` joined `LEFT JOIN … ON record_id`. `_build_recorded_trail` is deleted.

### `src/fabulexa_forge/exporters/streaming/presentation.py`

```python
def resolve_stream_output_columns(
    sidecar: "Sidecar",
    kind: str,
    properties: "Sequence[str]",
    rename: "Mapping[str, str] | None",
    identity: IdentityProjection,
) -> list[OutputEntry]:
    """Unchanged but one rule: a fold column named `ref_kind__<p>` yields no
    entry (Decision 25: until the streaming port decides the kind column's
    presentation, a stream publishes the id alone). Every consumer of the
    entry list — after-image keying, the JSONL renderer, the Debezium value
    schema, shaped playback's stream render — therefore skips it. A rename
    key naming `ref_kind__<p>` or `<p>_kind` is not admitted (unchanged:
    rename keys are selected properties or published surfaces).
    """
```

### Test support

```python
# tests/_support/spanning.py (moved from tests/exporters/dimensional/_spanning.py)
def write_spanning(dest: Path, defect: Defect | None) -> None:
    """Write the spanning fixture (module docstring lists every record) into
    dest through write_emit only; the former write_dimensional_spanning,
    extended by Decisions 3 and 4."""

def constant_property(name: str, duckdb_type: str) -> dict[str, object]:
    """An untracked, constant-class author property column (moved)."""

DUPLICATED_K01_ROW: Defect
"""One exact extra copy of customer k01's records row (Decision 5)."""
```

`tests/derivations/_fold_emits.py` (new): the builder scaffold the rebuilt fold tests
share — one declared type (or engine kind) per test emit with the property classes
the old `_RECORD_COLS*` lists carried (tracked, constant, `slice_only`, interleaved
order, optional `presentation_id`), rows and history passed by the caller, written
through `write_emit` only. Its exact helpers are the phase 2 author step's to design.

## Phases

Review protocol for every phase: the reviewer lists each file of the phase diff it
read, and for each claim of the phase cites the deciding test by file and line. An
approval without both lists is re-run, not counted (RULES § Known traps).

Rules for every implementer and reviewer prompt (RULES):
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION` or the vendored contract.
- A gate's exit code is the command's own (make's, never a trailing echo's); read
  pytest's summary line before any commit. XPASS(strict) and stale ledger ids are red.
- Heavy runs (`make check`, a full `uv run pytest`, `tools/qa/run_gates.sh`) go through
  `~/.claude/handoffs/control2/gate <command>`; never `flock` the lock files directly.
  Pre-commit and targeted pytest of a few files need no gate.
- `rm` only with a literal path typed out, or `"${VAR:?}"` of a variable set in the
  same command; never a command substitution, a path read from a file, or chained
  after another command.
- Never touch `~/projects/fabulexa_composite` or `~/projects/leos_claude_starter`.

### Phase 1: The shared fixture and the recorded trail

**Delivers:** the spanning fixture in `tests/_support/spanning.py`, extended by
Decisions 3–5; every importer moved to it; the recorded-trail resident; the truncated
records presenter composing it; claims 7 and 42 (entry-point half).
**Demo:** writes the spanning fixture and prints, per customer, `created_sim_time`,
the physical `last_mutation_sim_time` and the end-of-tape trail (k02: 15, 70, 15);
composes the end entry point over the truncated tape at T = 45 and prints that it
equals the horizoned entry point at 45 and the truncated records relation's
`last_mutation_sim_time`; on `DUPLICATED_K01_ROW` prints that both entry points hold
one row per `record_id` while `records__customer` holds three rows. Exits non-zero on
any mismatch.
**Contracts:** `recorded_trail.py`; `build_truncated_records_sql` (composition);
`write_spanning`, `constant_property`, `DUPLICATED_K01_ROW`.
**Steps:** `source → migrate (codemod, 9 files)` — moving the module breaks every
importer until migrated (atomic).

**Files:**
| Action | File |
|--------|------|
| Create | `tests/_support/spanning.py` |
| Modify | `tests/exporters/dimensional/_spanning.py` |
| Create | `src/fabulexa_forge/derivations/recorded_trail.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Create | `tests/derivations/test_recorded_trail.py` |
| Modify | `tests/exporters/dimensional/conftest.py` |
| Modify | `tests/exporters/dimensional/test_spanning_fixture.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `tests/derivations/test_truncated_records.py` |
| Modify | `tests/exporters/test_notices.py` |
| Modify | `tests/qa/_gate_runs.py` |
| Modify | `tests/qa/test_run_gates.py` |
| Modify | `tests/test_cli_export.py` |
| Modify | `tests/test_cli_init.py` |
| Create | `docs/sprints/any-kind-folds-and-trail/demos/phase_1_recorded_trail.py` |

**Tests:**
- `test_recorded_trail.py` (new):
  - Claim 7: on the spanning fixture the end entry point equals, per record,
    greatest(`created_sim_time`, last history instant, `deactivated_at`): k01 40,
    k02 15 (its physical `last_mutation_sim_time` is 70), o01 60, q02 60, d01 50.
  - Claim 7: for T in {0, 20, 45, 100}, the end entry point composed over the
    truncated tape at T equals `build_recorded_trail_at_sql` at T, and both equal
    the truncated `records__<kind>`'s `last_mutation_sim_time`, for every kind.
  - Claim 7: `build_recorded_trail_at_sql` excludes records created after T and
    ignores history after T (o02, created at 25, absent at T = 20; k01 at T = 39 is
    0).
  - Claim 42 (entry points): on `write_spanning(_, DUPLICATED_K01_ROW)` both entry
    points return one row per `record_id` for `customer` (2 rows over 3 records
    rows), k01's trail unchanged.
  - Every non-`record_id` column of `RECORDED_TRAIL_COLUMNS` is non-NULL for every
    record (created_sim_time is a floor).
- `test_spanning_fixture.py`: the extended positive fixture passes all nineteen
  checks; `engine__pairing` and `membership__engine__pairing__pairs` exist with zero
  rows; k02's `last_mutation_sim_time` exceeds its last history instant.
- Migrate (codemod, one uniform transform): every
  `from exporters.dimensional._spanning import write_dimensional_spanning` /
  `constant_property` becomes `from _support.spanning import write_spanning` /
  `constant_property`, and each call `write_dimensional_spanning(` becomes
  `write_spanning(`; `spanning_dimensional_config*` imports are untouched.
- Existing that must still pass: `test_truncated_records.py` (the extraction's
  guard: `test_recorded_trail` and the shadow-wrap tests unchanged), every
  dimensional and QA test that reads the fixture. A test that enumerates the
  fixture's kinds or tables, or reads k02's `last_mutation_sim_time` or
  `entered__loyalty`, is updated to the extended fixture in the source step; no other
  assertion changes.

### Phase 2: The fold tests rebuilt on the builder

**Delivers:** `_fold_emits.py`; `test_state_at.py`, `test_state_at_end.py` and
`test_row_state_events.py` running on it against the unchanged folds; their 79
`derivations` ledger ids removed.
**Demo:** builds one `_fold_emits` emit with a tracked, a constant and a `slice_only`
property and `presentation_id`, and prints state-at at two horizons, the end entry
point and the row-state-events rows; then prints that none of the three test files
imports `_fixtures` and that `tests/port_ledger.yaml` lists none of their ids. Exits
non-zero otherwise.
**Contracts:** `_fold_emits.py` (test support).
**Steps:** `author (1 file + scaffold) → migrate (fan-out, 2 files)`.

**Files:**
| Action | File |
|--------|------|
| Create | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_state_at.py` |
| Modify | `tests/derivations/test_state_at_end.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/any-kind-folds-and-trail/demos/phase_2_fold_tests_on_builder.py` |

**Tests:**
- Each of the three files: every test keeps its name, its subject and its assertions;
  only how its emit is built changes (`_fold_emits` through `write_emit`). A test
  whose shape the builder refuses (a non-conformant sidecar the old scaffold allowed,
  e.g. a `history_tracked: None` flag) is rewritten to the nearest conformant shape
  that keeps its subject, or, if its subject cannot exist at format 15, deleted and
  listed in the phase report with the reason.
- `tests/port_ledger.yaml`: the 79 ids of the three files removed, all by the author
  step (the fan-out agents never edit the ledger); `_fixtures.py`,
  `test_record_index.py` and `test_presentation_key.py` untouched and still ledgered.
- Existing that must still pass: `tests/derivations` (ledger exact).

### Phase 3: The any-kind pair in both folds, and streaming's skip

**Delivers:** the contracts of `state_at.py`, `row_state_events.py` and
`presentation.py` above; claims 1–6 and 8.
**Demo:** on the spanning fixture, prints q01 and q02's state-at rows at horizon 40 and
at the tape's end, and q02's row-state-events rows, with `prop__head` /
`ref_kind__head`; prints x01 / x02's constant `subject` pair; then streams
`engine__queue` (properties `head`, `courier`) to JSONL and prints its lines and the
Debezium value schema's field names. Succeeds on (`o03`, `order`) at 40, (`k02`,
`customer`) at the end, `head` `o03` then `k02` in the stream and no `ref_kind`-derived
key anywhere.
**Contracts:** `build_state_at_sql`, `build_state_at_end_sql`,
`resolve_stream_columns`, `fold_row_column_names`, `build_row_state_events_sql`,
`resolve_stream_output_columns`.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/state_at.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/presentation.py` |
| Create | `tests/derivations/test_any_kind_pair.py` |
| Create | `tests/exporters/streaming/test_fold_kind_columns.py` |
| Create | `docs/sprints/any-kind-folds-and-trail/demos/phase_3_any_kind_pair.py` |

**Tests:**
- `test_any_kind_pair.py` (new), on the spanning fixture unless stated:
  - Claim 1: state-at (both entry points) over `engine__queue` with `{head,
    courier}` has columns `STATE_AT_COLUMNS + (prop__courier, prop__head,
    ref_kind__head)` in sidecar order (kind column right after its id); over
    `engine__decision` with `{subject}` `ref_kind__subject` follows `prop__subject`;
    over `order` with `{customer}` no kind column.
  - Claim 2: q02 reads (`o03`, `order`) at horizon 40 and (`k02`, `customer`) at
    the tape's end.
  - Claim 3: q01 reads (`NULL`, `NULL`) at every horizon; on a builder emit (a
    `Defect` rewriting q02's 20 history value to `o03`) q02 at 40 reads (`NULL`,
    `NULL`).
  - Claim 4: x01 reads (`k01`, `customer`) at horizons 45, 55 and the end; x02
    (created at 50) reads (`o03`, `order`) at 55 and the end.
  - Claim 5: row-state-events over `engine__queue` with `{head}`: q02's `u` at 20
    carries (`o03`, `order`), its `u` at 60 (`k02`, `customer`); no row carries text
    containing `:` in `prop__head`; a `d` row (a builder emit deactivating q02)
    carries `NULL` in both.
  - Claim 6: `resolve_stream_columns(sidecar, "engine__queue", {head, courier})` is
    `["record_id", "prop__courier", "prop__head", "ref_kind__head"]`; the fold's
    SELECT column names (`DESCRIBE`) equal `fold_row_column_names` for the same
    arguments, for `engine__queue`, `engine__decision` and `customer`.
- `test_fold_kind_columns.py` (new), claim 8: a JSONL kind stream over spanning
  `engine__queue` with `properties: [head, courier]` publishes `after.head` `null`,
  `null`, `o03`, `k02` in order and no key containing `kind` in any `after`; the
  Debezium value schema for that stream lists no field derived from
  `ref_kind__head`; a stream over `engine__decision` with `[subject]` publishes
  `subject` `k01` / `o03` and no kind key.
- Existing that must still pass: phase 2's three rebuilt files (the folds' unchanged
  behavior), `test_truncated_records.py`, every streaming and playback test that runs
  today.

## What Doesn't Change

- Base and source renders: both select fold columns by name, so neither ships a kind
  column until its port (sprints 2 and 3); each reads the corrected tracked id.
- `_fixtures.py`, the record-index and presentation-key residents and their ledgered
  tests (derivations port).
- The truncated records presenter's columns and values; the truncated tape's other
  relations; `split_any_kind_history_value`.
- Membership-events, membership state-at, versioned intervals, the reference graph.
- Streaming's routing (by name, a forward constraint), `where` grammar, notices and
  published keys; playback code (it receives the pair through state-at; forward
  constraint).
- Dimensional: its SCD-2 per-version read already splits; `spanning_dimensional_config`
  and its FK-validity gate are unchanged.
- The ledger's `source`, `base` and every other area but the 79 fold ids.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/recorded_trail.py` | New resident: the recorded trail, horizoned and end-of-tape |
| `src/fabulexa_forge/derivations/__init__.py` | Export the recorded-trail resident |
| `src/fabulexa_forge/derivations/truncated_tape.py` | Compose the resident; delete `_build_recorded_trail` |
| `src/fabulexa_forge/derivations/state_at.py` | Any-kind pair in both entry points |
| `src/fabulexa_forge/derivations/row_state_events.py` | Any-kind pair in the column producer and the fold |
| `src/fabulexa_forge/exporters/streaming/presentation.py` | Skip `ref_kind__` fold columns (Decision 25) |
| `tests/_support/spanning.py` | The shared, extended spanning fixture |
| `tests/exporters/dimensional/_spanning.py` | Keeps the dimensional config only |
| `tests/derivations/_fold_emits.py` | Builder scaffold for the fold tests |
| `tests/derivations/test_recorded_trail.py` | Claims 7, 42 (entry points) |
| `tests/derivations/test_any_kind_pair.py` | Claims 1–6 |
| `tests/exporters/streaming/test_fold_kind_columns.py` | Claim 8 |
| `tests/derivations/test_state_at.py`, `test_state_at_end.py`, `test_row_state_events.py` | Rebuilt on the builder |
| `tests/port_ledger.yaml` | 79 fold ids removed |
| 9 spanning importers (see phase 1) | Import the shared fixture |
| `docs/sprints/any-kind-folds-and-trail/demos/phase_{1,2,3}_*.py` | Phase demos |

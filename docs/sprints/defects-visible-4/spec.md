# Sprint: defects-visible-4 (S5 sprint 4, same-instant ties)

## Purpose

When a corrupted bundle puts two `history` rows of one series at one instant (a
`shift_sim_time` collide, a duplicated `history` row), every event and version output
shows each tied state instead of silently keeping the least value: two source `update`
rows, two streamed `u`, two tier-1 `u`, and a zero-length SCD-2 / `history_interval`
version. A student hunting a `tick_collision` finds it in the data; the last sub-event
still agrees with every snapshot at that instant.

Design: `docs/architecture/pending/defects-visible-in-every-mode.md` (cited as "the
doc"), § Mechanism 2 (same-instant ties), § Drips over a corrupted bundle, § Interface
Contracts › Derivations (`build_tracked_carry_sql`, `build_row_state_events_sql`,
`build_versioned_intervals_sql`, without sprint 5's `reconcile`), § Streaming and
playback events, Decisions 11, 12, 13, 18, 19, 20. Cut:
`docs/sprints/defects-visible-in-every-mode-cut.md`, sprint 4 row; Claims 3, 12, 13,
14, Claim 2's S4 part (every fold row `tie_ordinal` 1 on Claim 1's inputs) and Claim
24's S4 part (zero-length versions); § The probe's 47 suite failures (the ten tie
failures). The doc gives the semantics; this spec gives contracts, phases and tests
and does not repeat its prose.

## Scope

**Capabilities touched:**
- Derivations: the window carry ranks tied `history` rows (the tie order) and takes a
  per-probe tie rank (`probe_tie_column`); row-state-events emits *k* sub-events per
  tied instant, *k* taken over the change scope, with `tie_ordinal`; versioned
  intervals deduplicate on `(record_id, sim_time, tie_ordinal)` with zero-length
  versions 1…*k*−1.
- Source exporter: the event log orders and pairs sub-events by `tie_ordinal` and
  renders every fold update, an empty one as `changes = {}` with its own `id`; state
  tables order a duplicated record's copies totally (vault finding).
- Base exporter: records tables order a duplicated record's copies totally (vault
  finding).
- Streaming exporter and tier-1 playback: sub-events stream in tie order with
  consecutive `seq`; a duplicated record's copy plays all its sub-events before the
  next copy; no field is added (Decision 18).
- Dimensional exporter: SCD-2 dimensions and `history_interval` facts show a collision
  as a zero-length version; the history-point grain's order is total over every
  projected column (vault finding); a drip of a marked tied bundle takes sprint 1's
  `window-key-duplicate` fallback.
- Corrupters (vault finding): `mispoint_reference`'s `created_after_reference`
  selection pinned on the spanning fixture.
- Out of repo: Decision 12's peak kit (`~/.claude/handoffs/s5-design/peaks/`) and its
  start- and end-tree medians.

**Not included:** tape's-end authority, reconciliation, `r` events, closing versions
(sprint 5); any config key or `init` change; base or source state at a horizon (a
snapshot keeps the as-of winner, unchanged); the real-emit check (after sprint 5).

## Breaking Changes

Internal interfaces only; no config key, `init` proposal or conformant output changes
(Claim 1, held by `tests/integration/test_clean_identity.py`, unedited).

- `build_tracked_carry_sql` gains `probe_tie_column` (Phase 1); both callers pass it.
- The row-state-events fold gains a `tie_ordinal` column after `op`
  (`ROW_STATE_EVENT_COLUMNS` grows to five); every positional reader of fold rows
  (streaming engine, tier-1 playback) shifts in the same phase (Phase 1).
- `build_versioned_intervals_sql` returns `tie_ordinal` after `version_end`
  (`VERSIONED_INTERVAL_COLUMNS` grows to four) (Phase 1).
- `build_copy_ranked_row_state_events_sql` keeps `row_ordinal` before `copy_rank`
  (Phase 2).
- `build_scd2_merge_sql` and `build_one_version_sql` return `tie_ordinal` (Phase 3).
- Observable on corrupted or contract-dishonest bundles only: see § Visible to authors
  and consumers at the end.

## Success Criteria

- [ ] A `tick_collision` yields two source `update` rows, two streamed `u` (consecutive
      `seq`), two tier-1 `u`, and one zero-length SCD-2 and `history_interval` version;
      the last sub-event's after-image equals `snapshot` at that instant; adding a tied
      property to a stream's projection alone adds no event (Claim 12).
- [ ] An exact duplicate `history` row yields a second event; in the source log an
      `update` with `changes = {}` and its own `id` (Claim 13).
- [ ] Sub-events follow the tie order (NULL first, values descending, the least
      non-NULL last); a duplicated record's copies play their sub-events contiguously,
      in their existing relative order (Claim 14).
- [ ] On the spanning fixture and its rejoin variant every fold row and every version
      has `tie_ordinal` 1 (Claim 2, S4); no source log update has an empty diff on a
      conformant emit, so removing suppression changes no clean output (Claim 3).
- [ ] A drip of a marked tied bundle delivers an SCD-2 / `history_interval` window as a
      snapshot with one `window-key-duplicate` notice and drains to the one-shot export;
      an unmarked tied bundle refuses with `WindowKeyDuplicate` (Claim 24, S4).
- [ ] Source and base output of a conflicting duplicate is byte-identical whatever the
      records table's physical row order; the history-point grain's order is total over
      every projected column; `created_after_reference` is pinned on the spanning
      fixture; `dimensional/grains.py` (history-grain notice count) and
      `source/renders.py` (junction `where` matching no row) are covered (scheduled
      vault findings).
- [ ] Decision 12: every carry-composing export of nhs and security-logs (source,
      streaming, dimensional, dimensional drip) has an end-tree median peak within 20%
      of its start-tree median and under 4 GiB, THP recorded; security-logs dimensional
      is also compared with 9bf4ee2.
- [ ] Clean identity: the golden test passes unedited in every phase's `make check`;
      the published-world compare matches all 22 (world, config) runs at every phase
      end and at sprint end, peak under 4 GiB, wall read against sprint 3's compare.
- [ ] `docs/sprints/defects-visible-4/evidence.md` maps every claim part to a test and
      a killed mutant.

## Contracts

Signatures and docstrings only; the doc's § Interface Contracts carries the full
semantics and the implementer reads it. No defaults; every caller passes every
argument.

### Phase 1: the ranked carry and the two folds

```python
# src/fabulexa_forge/derivations/properties.py

def build_tracked_carry_sql(
    fork_path: str,
    kind: str,
    tracked_props: Sequence[str],
    probes_cte: str,
    probe_time_column: str,
    probe_tie_column: str,
    probe_columns: Sequence[str],
) -> str:
    """Carry each tracked property's as-of value onto every probe row, tie-ranked.

    The kind's history rows for tracked_props are interleaved with the probe rows
    per record_id and ordered by (sim_time, tie rank). A history row's tie rank is
    its position in its series' tie order at its instant: row_number() over
    (record_id, property, sim_time) ordered by the value as VARCHAR DESC NULLS
    FIRST, so NULLs rank first and the as-of winner (the least non-NULL value, or
    NULL when every tied row is NULL) ranks last; byte-identical rows are
    interchangeable. A probe's tie rank is its probe_tie_column value; a NULL rank
    sorts after every history row at its instant. A history row sorts before a
    probe at the same instant and the same or a lower rank (the inclusive bound).
    So a probe at (t, j) carries, per property with n rows at t, that property's
    row min(j, n); a probe at (t, NULL) carries row n, the winner; with no row at
    t, the previous carried value. Values are carried wrapped, so a NULL value is a
    real carry. With every probe rank NULL the output equals today's as-of carry.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: The history-tracked properties to carry (bare names), in
            output order; may be empty (the probes pass through alone).
        probes_cte: The name of a CTE in the enclosing WITH holding the probe
            rows; it has a record_id column.
        probe_time_column: The probe CTE's sim-time column (ns).
        probe_tie_column: The probe CTE's tie-rank column (BIGINT >= 1, or NULL
            for "after every history row at its instant"). It need not be one of
            probe_columns.
        probe_columns: The probe CTE's columns passed through, in order,
            record_id and probe_time_column included.

    Returns:
        A SELECT body emitting exactly one row per probe row: probe_columns, then
        one VARCHAR column "_v<i>" per tracked_props[i]. No ORDER BY.
    """
```

```python
# src/fabulexa_forge/derivations/row_state_events.py

TIE_ORDINAL_COLUMN: Final[str] = "tie_ordinal"
"""A fold event's or version's position among the sub-events of its instant:
1..k, 1 on every row of an emit without same-instant ties."""

ROW_STATE_EVENT_COLUMNS: tuple[str, ...] = (
    "record_id",
    "event_sim_time",
    "event_class",
    "op",
    "tie_ordinal",
)
"""The fold's fixed prefix columns; fold_row_column_names and every positional
reader of fold rows (streaming engine, tier-1 playback) follow it."""


def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
    with_row_ordinal: bool,
    record_identity: tuple[str, ...],
) -> str:
    """The row-state-events fold, with same-instant ties expanded into sub-events.

    Unchanged signature; behaviour changes (the doc's § Mechanism 2 and its
    contract, without `reconcile`, which is sprint 5's). Per records row: one `c` at
    created_sim_time; at each instant t >= created_sim_time where change_scope's
    tracked properties have history rows, k events, k being the largest number of
    rows any tracked property of change_scope has at t (k never depends on
    `properties`): with tie_ordinal 1..k at a later instant, all `u`; at the
    creation instant the `c` is tie_ordinal 1 and tie_ordinals 2..k are `u` (no `u`
    there when k = 1, as today); one `d` (tie_ordinal 1) at a non-NULL
    deactivated_at. Sub-event j < k reads the carry at tie rank j, sub-event k at
    NULL rank, so sub-event j carries every projected tracked property's tie-order
    row min(j, n) and sub-event k carries each one's winner (the as-of value; equal
    to every snapshot at t). A projected property outside change_scope with n > k
    rows shows rows k..n-1 in no event.

    Output columns: ROW_STATE_EVENT_COLUMNS (tie_ordinal BIGINT after op), then the
    after-image columns as today, then row_ordinal last under with_row_ordinal.
    Under `ordered`, ORDER BY (event_sim_time, event_class, record_id, row_ordinal,
    tie_ordinal): row_ordinal is ordered on whether or not it is projected (1 on
    every row of a conformant emit), so a repeated record's copies are contiguous.
    On an emit without same-instant ties the rows are today's rows with
    tie_ordinal 1, in today's order.

    Args / Raises: as today.

    Returns:
        A complete SELECT of fold_row_column_names' columns, plus row_ordinal last
        under with_row_ordinal.
    """
```

```python
# src/fabulexa_forge/derivations/versioned_intervals.py

VERSIONED_INTERVAL_COLUMNS: tuple[str, ...] = (
    "record_id",
    "version_start",
    "version_end",
    "tie_ordinal",
)


def build_versioned_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter: Mapping[str, str | list[str]],
) -> str:
    """One row per (record_id, version) over tracked_properties, ties expanded.

    Unchanged signature (sprint 5 adds `reconcile`). Boundaries are the union of
    the properties' change points, deduplicated on (record_id, sim_time,
    tie_ordinal): at an instant where some tracked property has k rows the record
    has k boundaries, tie_ordinal 1..k. Versions 1..k-1 at t are zero-length
    (version_start = version_end = t); version k runs to the next boundary (NULL
    when last). Each property's value at boundary (t, j) is read through the carry
    at tie rank j for j < k and NULL rank for j = k: its tie-order row min(j, n),
    the winner at k. Ordered (record_id, version_start, tie_ordinal). An exact
    duplicate history row is a k = 2 tie: it adds a zero-length version carrying
    the same value. On an emit without ties: today's rows with tie_ordinal 1.

    Args / Raises: as today.

    Returns:
        A complete SELECT: VERSIONED_INTERVAL_COLUMNS, then prop__<p> per tracked
        property in sidecar order.
    """
```

Positional readers kept whole in Phase 1 (no signature change): the streaming
engine's after-image start index and the tier-1 playback after-image loop read from
`len(ROW_STATE_EVENT_COLUMNS)`, and neither publishes `tie_ordinal`.

### Phase 1: test support

```python
# tests/_support/corrupt_runs.py

def collide_history(
    kind: str, record_id: str, property_name: str, value: str
) -> dict[str, object]:
    """A shift_sim_time `collide` on the one history row of `record_id`'s
    `property_name` series whose value is `value`: the row moves onto its
    predecessor tick (a `tick_collision` defect)."""


def duplicate_history_row(
    kind: str, record_id: str, property_name: str, value: str
) -> dict[str, object]:
    """A duplicate_rows operation copying that one history row exactly (a
    `duplicate_row` defect: an exact duplicate tick)."""
```

Checked at planning against the spanning fixture (scratch probe, both build and run at
seed 1): `collide_history("order", "o01", "state__fulfilment", "delivered")` gives
o01 `placed@5, dispatched@30, delivered@30` (the doc's example; o01's records cell is
`delivered`, the winner); `("order", "o01", "state__fulfilment", "dispatched")` gives
a tie at o01's creation instant 5; `("order", "o03", "state__fulfilment", "placed")`
gives `NULL, placed` at o03's creation instant 20; `("order", "o03",
"run__fulfilment", "1")` ties `run__fulfilment` only; `("customer", "k01",
"state__loyalty", "gold")` gives `member, gold` at k01's creation instant 0;
`duplicate_history_row("order", "o02", "state__fulfilment", "dispatched")` doubles
o02's `dispatched@30`; an exact `duplicate_rows` of `records__order` o01 followed by
the first collide gives two o01 copies sharing the tie. (A sentinel copy on a
reference or identity column is refused by `duplicate_rows`' validation, so the
duplicated-record cases use an exact copy.) Each output is marked; `unmarked_copy`
(`tests/exporters/_corrupted_bundles.py`) gives its unmarked twin.

### Phase 2: event outputs

```python
# src/fabulexa_forge/derivations/row_state_events.py

def build_copy_ranked_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    record_identity: tuple[str, ...],
) -> str:
    """The row-state-events fold with each row's row_ordinal and copy rank.

    Unchanged signature; the return gains row_ordinal. Heads order a repeated
    record_id's events by (copy_rank, row_ordinal, tie_ordinal) after
    (event_sim_time, event_class, record_id), so each copy plays all its sub-events
    before the next copy and copies keep their existing copy_rank order; copies
    equal on copy_rank publish equal after-images at every sub-event, so
    row_ordinal only makes them contiguous. Each head projects row_ordinal,
    copy_rank and tie_ordinal out before publishing.

    Returns:
        A SELECT of fold_row_column_names(sidecar, kind, properties,
        record_identity)'s columns, then ROW_ORDINAL_COLUMN, then
        COPY_RANK_COLUMN; unordered.
    """
```

Internal changes, no public signature (each named so the reviewer can find it):
- `exporters/source/events.py`: the pairing window
  (`LAG … OVER (PARTITION BY record_id, row_ordinal ORDER BY …)`) orders by
  `(event_sim_time, event_class, tie_ordinal)`; the log's `id` key
  (`_build_numbered_log_sql` and the records arm's `_order_fields`) orders a record's
  sub-events by `tie_ordinal` after `row_ordinal`; the empty-update predicate
  (`WHERE NOT (_event = 'update' AND _changes = '{}')`) is removed, so every fold
  update renders, an empty one as `changes = {}`. The one-shot log and the drip's
  window log share `_build_numbered_log_sql`, so both change together.
- `exporters/streaming/engine.py`: `_stream_order_by_sql` ends in `tie_ordinal`, after
  `copy_rank, row_ordinal` when the copy tail applies; neither `tie_ordinal` nor
  `row_ordinal` reaches an after-image, a JSONL line or a Debezium schema.
- `playback/events.py`: `_ATOM_ORDER_PREFIX`'s order ends in `tie_ordinal` (after the
  copy tail); the `* EXCLUDE` / `*` projections drop it; `PlaybackEvent` is unchanged.
- `exporters/source/renders.py` `build_state_render_sql` and
  `exporters/base/renders.py` `build_base_render_sql`: ORDER BY
  `(created_sim_time, record_id)` then every output column in output order, ASC NULLS
  FIRST (sprint decision 8).

### Phase 3: versions in dimensional

```python
# src/fabulexa_forge/exporters/dimensional/scd.py

def build_scd2_merge_sql(
    derivation_sql: str,
    tracked_props: frozenset[str],
    sidecar: "Sidecar",
    source_table_name: str,
) -> str:
    """Merge the versions whose presented tracked values repeat the previous one.

    Unchanged signature and rule; the window orders (version_start, tie_ordinal), so
    a zero-length version is a version like any other: a collision's zero-length
    version (its values differ from both neighbours) survives; an exact duplicate
    tick's second version repeats the first and merges away, as any repeating
    version does (sprint decision 5). tie_ordinal passes through.

    Returns:
        A SELECT of record_id, version_start, version_end, tie_ordinal and one
        prop__<p> per tracked property.
    """


def build_one_version_sql(
    records_sql: str, sidecar: "Sidecar", source_table_name: str
) -> str:
    """One version per record, from its creation, open-ended.

    Unchanged rule; also returns tie_ordinal = CAST(1 AS BIGINT), so the SCD-2
    relation's ORDER BY binds on either branch.

    Returns:
        A SELECT of record_id, version_start, version_end and tie_ordinal.
    """
```

```python
# src/fabulexa_forge/exporters/dimensional/grains.py

def _history_point_order_by(columns: "Sequence[ColumnSpec]") -> str:
    """The history-point grain's total ORDER BY list (replaces the constant
    _HISTORY_POINT_ORDER_BY).

    record_id, sim_time, the value as VARCHAR DESC NULLS FIRST (the tie order),
    then every remaining projected history column in sidecar order, ASC NULLS
    FIRST, so rows that tie on every sort key are identical in every column,
    written_by_* included (vault finding; the membership grain's idiom).

    Args:
        columns: The history relation's projected columns, sidecar order.

    Returns:
        The ORDER BY expression list, qualified against "_grain".
    """
```

The SCD-2 relation and the `history_interval` grain order
`(record_id, version_start, tie_ordinal)`; `tie_ordinal` is never an output column of a
dimensional table (each table's SELECT lists its declared columns only).

## Phases

Every phase:
- writes its claim → deciding test (file:line) → mutant → failing assertion rows to
  `docs/sprints/defects-visible-4/evidence.md` as it goes;
- runs its working suites shuffled (never `-p no:randomly`) and names them with
  minutes in the phase note, then the two `gates.tests` commands at phase end:
  `~/.claude/handoffs/control2/gate make check` (reading pytest's summary line before
  the commit) and the published-world compare
  (`REPO=/home/leo/projects/worktrees/defects-visible-4
  ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare`, 22 runs, each its
  own `gate --exclusive`, about 3 minutes, THP recorded). The phase note records the
  compare's match column **and** its wall column against sprint 3's compare (the block
  `repo=…@a0af07f` in `clean-identity/logs/compare-baseline.txt`): a run more than 50%
  slower or higher in peak is fixed in the phase (policy), 20–50% is named in the note
  (Decision 12's medians decide the carry exports at sprint end);
- runs `tests/test_version_literal_hygiene.py` when it adds a test file;
- keeps `tests/integration/test_clean_identity.py` and its goldens unedited, and the
  spanning fixture unchanged (tie cases are corrupt runs over it).

**Phase review (every phase).** The reviewer prompt itself must require, and an
approval without them is re-run, not counted: (1) the list of every file of the diff
the reviewer read; (2) for each claim of the phase, the deciding test cited by file
and line *as opened in the test file*, not as quoted in evidence.md; (3) one mutant
per claim re-run or its evidence row checked against the code; (4) a check that every
changed test's intent matches the spec (a flipped expectation cites the doc's rule).
Every agent prompt carries RULES § Safety and Known traps: `rm` only a literal path or
`"${VAR:?}"` set in the same command; kill by PID, never `pkill -f`; long runs through
`~/.claude/handoffs/control2/gate`, real-emit runs one at a time under
`gate --exclusive`; single tests and scripts under `timeout 300`; never a bare
base-format version literal; never `-p no:randomly`; a background gate reports
pytest's or make's own exit code.

### Phase 1: The ranked carry and the two folds

**Delivers:** the tie-ranked carry (`probe_tie_column`); row-state-events with *k*
sub-events over the change scope and `tie_ordinal`; versioned intervals with
zero-length versions; the streaming engine and tier-1 playback reading fold rows past
the new column; the fold SQL goldens re-captured and the ordinal-window profile guard
revised (the probe's ten tie failures, each changed with its reason); the tie-fixture
helpers.
**Demo:** over the spanning fixture with `collide_history("order", "o01",
"state__fulfilment", "delivered")`: o01's fold rows at 30 are two `u` with
`tie_ordinal` 1 (`dispatched`) and 2 (`delivered`); its versions show `dispatched`
from 30 to 30 then `delivered` from 30; the clean spanning fixture's every fold row and
version has `tie_ordinal` 1.
**Contracts:** Phase 1 contracts above.
**Steps:** `source → author` (the carry and both folds, then the derivation tests over
the same surface in fresh context).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/versioned_intervals.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `tests/_support/corrupt_runs.py` |
| Modify | `tests/derivations/golden/fold_sql/recipe` |
| Modify | `tests/derivations/golden/fold_sql/spanning` |
| Modify | `tests/derivations/test_fold_row_grain.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/derivations/test_versioned_intervals.py` |
| Create | `tests/derivations/test_tie_expansion.py` |
| Create | `docs/sprints/defects-visible-4/demos/phase_1_tie_expansion.py` |

In the two golden directories only the 15 `row_state_events__*.sql` files change
(7 recipe, 8 spanning); `state_at__*.sql` and `membership_events__*.sql` stay
byte-identical, and a re-capture that changes them is a defect.

**Tests (each kills the named mutant):**
- Carry unit (`test_tie_expansion.py`, a probes CTE over a small builder emit with
  `b, a, NULL` at t for one property and one row at t for another): a probe at
  `(t, 1)` carries NULL, `(t, 2)` `b`, `(t, 3)` and `(t, NULL)` `a`; the single-row
  property carries its row at every rank; a probe at `(t, 5)` carries `a` (min(j, n)).
  Mutants: probe sorted before history at its rank (exclusive bound); tie rank ASC
  instead of DESC; NULL rank sorting first.
- Claim 12 (fold): the o01 collide gives two `u` at 30, tie_ordinal 1 `dispatched`, 2
  `delivered`; the last after-image equals `build_state_at_sql` at 30. Mutant: today's
  one event per instant (`SELECT DISTINCT` on sim_time).
- Claim 12 (change scope only, Decision 19): the `run__fulfilment` tie on o03 adds no
  event under change scope `{state__fulfilment}` whatever the projection (with and
  without `run__fulfilment` projected), and its last sub-event carries the winner.
  Mutant: *k* over projection ∪ change scope.
- Creation instant: the o01 `dispatched` collide gives `c` (tie 1, `dispatched`) then
  `u` (tie 2, `placed`) at 5; the o03 `placed` collide gives `c` (tie 1, NULL) then `u`
  (tie 2, `placed`) at 20. Mutants: `u` events only strictly after creation; NULLs
  ranked last.
- Claim 13 (fold): the o02 `dispatched@30` duplicate gives two `u` at 30 with equal
  after-images. Mutant: tie rank by `dense_rank` (exact rows share a rank, one event).
- Claim 14 (fold order): with the exact o01 copy plus the collide, `ordered=True` rows
  at 30 read copy 1's ties 1, 2, then copy 2's ties 1, 2. Mutant: ORDER BY with
  `tie_ordinal` before `row_ordinal`.
- Versions: the o01 collide gives `(30, 30, 1, dispatched)` and `(30, NULL, 2,
  delivered)`; the duplicate gives a zero-length version with the same value; a
  two-property instant with one row each stays one boundary. Mutants: boundaries
  deduplicated on `(record_id, sim_time)` (one version); every version read at NULL
  rank (both carry `delivered`).
- Claim 2, S4: on the spanning fixture and its rejoin variant, every row-state-events
  row (every kind, full scope) and every versioned-intervals row (every kind, all
  tracked properties) has `tie_ordinal` 1. Mutant: tie ordinal counted over all
  properties' rows at an instant (genesis rows at one tick then expand).
- Flips (the probe's ten tie failures, each citing the doc): `TestSameInstantTies`
  (3) asserts the sub-events in tie order instead of one least-value event (§
  Mechanism 2); `TestDuplicateRows::test_duplicate_history_row_adds_no_version` (2
  params) asserts the duplicate's zero-length version (§ Mechanism 2, Versions); the
  fold goldens (`test_fold_texts_match_golden`,
  `test_unordered_fold_texts_drop_the_golden_order_by`, each `[recipe]` and
  `[spanning]`) re-captured through `_support.golden`'s explicit regeneration, only
  `row_state_events__*.sql` changing; `test_ordinal_window_reads_only_repeated_rows`
  revised (sprint decision 6): the spine's ordinal window still reads 0 rows on the
  clean bed world and the wide emit and 2 on the `t001` copy; the tie-rank window reads
  exactly the change scope's tracked history rows (no other `ROW_NUMBER` window).
  Mutant for the guard: the ordinal window over every records row (no repeated-rows
  arm).
- `test_versioned_intervals.py`'s column-constant assertion updated to four columns.
- Existing: `tests/derivations`, `tests/exporters/streaming`, `tests/playback`,
  `tests/exporters/test_base_relations.py` green.

**Working suites:** `uv run pytest tests/derivations tests/exporters/streaming
tests/playback tests/exporters/test_base_relations.py
tests/test_version_literal_hygiene.py` (about 9 minutes).

### Phase 2: Event outputs: source log, streaming, tier-1 playback

**Delivers:** the source log's tie order and empty `update`; streaming and tier-1
playback sub-event order with copies contiguous; the copy-ranked relation keeping
`row_ordinal`; total copy order in source and base records tables; the scheduled
`mispoint_reference` and junction-`where` tests.
**Demo:** over the o01 collide: the source log shows two `update` rows for o01 at 30
(`placed→dispatched`, then `dispatched→delivered`, consecutive ids); over the o02
duplicate: an `update` with `changes = {}` and its own id; a JSONL stream of `order`
shows two `u` for o01 at 30 with consecutive `seq` and no `tie_ordinal` key; a tier-1
play shows the same two events and `snapshot(30)` reads `delivered`; source and base
output of the bed world's typo'd copy are byte-identical with the records table
physically reversed.
**Contracts:** Phase 2 contracts above.
**Steps:** `source → author (ties) → author (scheduled items)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Create | `tests/exporters/source/test_same_instant_ties.py` |
| Create | `tests/exporters/streaming/test_same_instant_ties.py` |
| Create | `tests/playback/test_same_instant_ties.py` |
| Modify | `tests/derivations/test_fold_keywords.py` |
| Modify | `tests/exporters/source/test_corrupted_bundle.py` |
| Modify | `tests/exporters/base/test_duplicate_rows.py` |
| Modify | `tests/exporters/source/test_renders.py` |
| Modify | `tests/corrupters/operations/test_mispoint_reference.py` |
| Create | `docs/sprints/defects-visible-4/demos/phase_2_tie_events.py` |

**Tests (each kills the named mutant):**
- Claim 12 (source): the o01 collide's log has two `update` rows for o01 at 30,
  `{"state__fulfilment": ["placed", "dispatched"]}` then `["dispatched", "delivered"]`
  (the state column's rendered name), consecutive ids. Mutants: LAG ordered without
  `tie_ordinal` (pairs mis-ordered on a seeded run: assert both diffs exactly); id key
  without `tie_ordinal`.
- Claim 13 (source): the o02 duplicate's log has an `update` for o02 at 30 with
  `changes = {}` and its own id after the `placed→dispatched` update. Mutant: the
  empty-update predicate restored.
- Source drip: the log of a drip of the collide bundle (sim-time regime) concatenated
  over windows equals the one-shot log, ids included. Mutant: window log ordered
  without `tie_ordinal`.
- Claim 12 (streaming): a JSONL stream of `order` over the collide gives two `u` for
  o01 at 30 with consecutive `seq`, after-images `dispatched` then `delivered`; no line
  and no Debezium schema field carries `tie_ordinal` or `row_ordinal`; adding
  `run__fulfilment` to the projection over the `run__fulfilment` tie adds no event.
  Mutants: `tie_ordinal` left out of the stream order; after-image start index left at
  4 (the ordinal leaks as a column).
- Claim 14 (streaming): the exact-copy-plus-collide bundle streams copy 1's two `u`
  then copy 2's two `u` (contiguous). Mutant: order `(copy_rank, tie_ordinal)` without
  `row_ordinal`.
- Seek and bounded heads: a bounded head and a seek over the collide bundle assign the
  same `seq` to the two sub-events as the whole play. Mutant: the count fold given the
  projection as change scope.
- Claim 12 (tier 1): a whole-tape play of the collide gives two `u` for o01 at 30 with
  consecutive `seq`; the second's after-image equals `snapshot(30)`; `PlaybackEvent`'s
  fields are unchanged (field-name tuple asserted). Mutant: tier-1 order without
  `tie_ordinal`.
- Claim 14 (tier 1): copies contiguous on the exact-copy-plus-collide bundle. Mutant
  as streaming.
- `test_fold_keywords.py`: the copy-ranked relation's columns end
  `row_ordinal, copy_rank`. Mutant: `EXCLUDE (row_ordinal)` restored.
- Copy order (vault finding, `test_corrupted_bundle.py` source,
  `test_duplicate_rows.py` base): the recipe bed world with `records__team` `t001`
  duplicated under a `typo` on `prop__name` (the `typo` bundle
  `tests/derivations/test_fold_row_grain.py::build_bed_worlds` builds; rebuilt here with
  `build_recipe_emit` and `run_corrupt`, not by importing that test module) and its
  twin with every `records__*` table physically reversed export
  byte-identically (CSV, 4 threads), two runs each; the `exact` bundle likewise.
  Mutant: ORDER BY `(created_sim_time, record_id)` alone (the reversed twin's
  `team.csv` differs; seen at planning).
- `created_after_reference` (vault finding, `test_mispoint_reference.py`): on the
  spanning fixture at seeds 1–3 it selects nothing on `records__order` (every customer
  and courier is created at 15 or earlier, before each order's anchor 30–60) and
  exactly one `point_in_time_dangling_reference` on each of
  `records__courier.prop__capacity__queue` (r01 → q02),
  `records__engine__queue.prop__courier` (q01 → r02) and the queue waiters (o03 → o02).
  Mutant: the anchor read as the row's `created_sim_time` (`records__order` becomes
  eligible).
- `source/renders.py` (vault finding, `test_renders.py`): a junction whose `where`
  matches no row returns no unrenderable sites
  (`build_junction_unrenderable_sites(...) == ()`) and draws no
  `reference-unrenderable` notice. Mutant: the `where_matches_no_row` early return
  removed.
- Claim 3 (held): the unedited clean-identity goldens and the phase-end compare (every
  source log byte-identical with suppression removed).
- Existing: `tests/exporters/source`, `tests/exporters/base`, `tests/exporters/streaming`,
  `tests/playback`, `tests/incremental`, `tests/derivations/test_fold_keywords.py`,
  `tests/corrupters/operations` green.

**Working suites:** `uv run pytest tests/exporters/source tests/exporters/base
tests/exporters/streaming tests/playback tests/incremental
tests/derivations/test_fold_keywords.py tests/derivations/test_copy_rank.py
tests/corrupters/operations/test_mispoint_reference.py
tests/test_version_literal_hygiene.py` (about 11 minutes).

### Phase 3: Versions in dimensional

**Delivers:** SCD-2 dimensions and `history_interval` facts show a collision as a
zero-length version (ordered by `tie_ordinal`, never an output column); the SCD-2
merge over zero-length versions; the history-point grain's total order over every
projected column; a drip of a marked tied bundle through the `window-key-duplicate`
fallback; the scheduled history-grain notice-count tests.
**Demo:** over `collide_history("customer", "k01", "state__loyalty", "gold")`: the
SCD-2 customer dimension shows k01 `member` valid 0–0 then `gold` from 0; over the
o01 collide, a `history_interval` fact on `state__fulfilment` shows `dispatched` 30–30
then `delivered` from 30; over the o02 duplicate, the SCD-2 dimension shows no extra
version while the `history_interval` fact shows the zero-length one; a sim-time drip
of the marked collide bundle prints one `window-key-duplicate` notice and drains to
the one-shot; its unmarked twin refuses with `WindowKeyDuplicate`.
**Contracts:** Phase 3 contracts above.
**Steps:** `source → author`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Create | `tests/exporters/dimensional/test_same_instant_ties.py` |
| Modify | `tests/exporters/dimensional/test_window_key_fallback.py` |
| Modify | `tests/exporters/dimensional/test_grain_order.py` |
| Modify | `tests/exporters/dimensional/test_unresolved_references.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Create | `docs/sprints/defects-visible-4/demos/phase_3_zero_length_versions.py` |

**Tests (each kills the named mutant):**
- Claim 12 (SCD-2): the k01 collide gives k01 `member` with `valid_from` =
  `valid_to` = 0 then `gold` from 0, in that order, 4 DuckDB threads, two runs
  identical; the dimension has no `tie_ordinal` column. Mutants: merge window ordered
  by `version_start` alone (rows tie: the order assertion over 2 runs and a permuted
  history fails); final ORDER BY without `tie_ordinal`.
- Claim 12 (`history_interval`): the o01 collide gives `dispatched` 30–30 then
  `delivered` from 30. Mutant: grain ORDER BY without `tie_ordinal`.
- Sprint decision 5: the o02 duplicate adds no SCD-2 version (merged) and one
  zero-length `history_interval` row. Mutant: the merge skips zero-length versions
  (the SCD-2 assertion fails).
- `build_one_version_sql` (a marked bundle whose `schema_drift` dropped the versioning
  column) still exports with tie_ordinal bound. Mutant: tie_ordinal omitted there
  (binder error).
- Claim 24, S4 (`test_window_key_fallback.py`): a sim-time drip of the marked k01
  collide over an SCD-2 customer dimension keyed `[customer_id, valid_from]` (and of
  the o01 collide over a `history_interval` fact keyed `[order_id, valid_from]`)
  delivers the repeating window as a snapshot with exactly one `window-key-duplicate`
  notice per repeating window, later windows `upsert`, and the drained state equals the
  one-shot; the unmarked twin refuses with `WindowKeyDuplicate` and today's text.
  Mutant: the fallback forced off (marked tests raise).
- History-point order (vault finding, `test_grain_order.py`): two history rows equal
  on record, instant and value whose sidecar lists a `written_by_actor` column
  (written unchecked; C4 refuses it) export in `written_by_actor` order whatever the
  insertion order. Mutant: the constant order without trailing columns.
- History-grain notice count (vault finding, `test_unresolved_references.py`): a
  `history_point` and a `history_interval` fact whose FK names an unrenderable target
  (the sprint-3 UBIGINT presentation variant, a dangled `order.customer`) draw one
  `reference-unrenderable` notice with the history grain's row count
  (`dimensional/grains.py` `build_grain_count_sql`'s `history_point` and
  `history_interval` arms, lines 667 and 671 at b683357; the dangled order has several
  history rows, so a per-record count differs). Mutant: the history arms counted over
  `_records_query` (one per record instead of one per history row).
- `test_scd.py`: any assertion on the merge or derivation text updated for
  `tie_ordinal` (intent unchanged).
- Existing: `tests/exporters/dimensional`, `tests/incremental`, `tests/playback`
  (tier-2 shapes), `tests/derivations`, `tests/exporters/test_base_relations.py` green.

**Working suites:** `uv run pytest tests/exporters/dimensional tests/incremental
tests/playback tests/derivations tests/exporters/test_base_relations.py
tests/test_version_literal_hygiene.py` (about 10 minutes).

### Sprint end

In order, when no review coverage run holds the gate:
1. **Decision 12's peaks** (one implementer, out of repo; sprint decision 10). The kit
   at `~/.claude/handoffs/s5-design/peaks/` (`peaks.sh`, `selftest.sh`, `COMMANDS.md`):
   `peaks.sh <tree> <label>` runs, three times each under
   `~/.claude/handoffs/control2/gate --exclusive timeout 300 /usr/bin/time -v`, the
   published `source.yaml`, `stream.yaml` (JSONL, file sink, `--fast`),
   `dimensional.yaml`, and a dimensional drip window (`export --from/--to` over the
   tape's last calendar day; integer ns in the sim-time regime) for nhs and
   security-logs from `~/.cache/forge-control/emits/4a284c048/`, and prints each
   export's three peaks, median, wall and THP. `compare` takes two labels and flags
   any export whose median rises more than 20% or reaches 4 GiB. `selftest.sh` runs
   the same on the synthetic spanning emit (no gate) and proves the trigger on canned
   triples: a 25% rise flags, 15% passes, a 4.1 GiB median flags; mutant: median
   taken as the minimum (the 25% case passes), killed. Runs: the start tree
   (b683357, a detached scratch worktree, `uv sync --all-extras`), security-logs
   dimensional on 9bf4ee2 the same way (the vault finding's baseline), the end tree.
   About 20 minutes of real-emit runs. Within the trigger, the two peak findings
   resolve as measured; past it, the named remedy (Decision 12) is built with a
   memory test and a fresh `make check`, or control decides.
2. `/review-sprint` (its reviewer prompt carries the phase reviews' read-and-cite
   requirements).
3. Phase 3's `make check` stands as the sprint-end check when only `docs/sprints/`
   changes after it (control's ruling); otherwise `gate make check` on the final tree.
4. The published-world compare on the final tree (`REPO=<worktree> run_all.sh
   compare`), every clean export byte-identical, peak under 4 GiB, THP recorded, wall
   read against sprint 3's.
5. Demos twice; evidence.md § Sprint end; a citation re-check if any test file changed
   after its phase; each scheduled vault finding resolved with its commit.

## Sprint decisions

1. **Three code phases at true dependencies, peaks at sprint end.** Phase 1 lands the
   carry and both folds with the positional readers kept whole: adding `tie_ordinal`
   after `op` shifts every positional reader of fold rows, so the fold change and the
   engine/playback index shift are atomic. Phase 2 is every consumer of event order
   (source log, streaming, tier 1), which share the copy-ranked relation. Phase 3 is
   every consumer of versions (dimensional and its drips). Lost: two phases (events and
   versions together: eight source files and nine test files in one review); a phase
   per mode (streaming and tier 1 share the copy tail and the count fold; splitting
   them half-migrates the copy-ranked contract); the peak kit as a fourth phase (its
   phase-end `make check` would re-run Phase 3's tree byte for byte, 30 minutes for
   nothing; at sprint end Phase 3's `make check` stands, which is the ruling's own
   exception). Cost: three `make check` runs and three phase-end compares. Would change
   the call: a peak kit that needed repo code.
2. **`tie_ordinal` is a fold column after `op`, as the doc's contract places it;
   `ROW_STATE_EVENT_COLUMNS` grows and positional readers read past it.** Lost:
   appending it last (fewer index shifts, but the column order would then differ from
   the doc's contract and from `fold_row_column_names`' "fixed prefix" rule). The
   heads drop it, so no published shape changes (Decision 18).
3. **The fold's ORDER BY always orders `row_ordinal` (the doc's `[, row_ordinal]`
   read as "whether or not projected").** Without it, `ordered=True` with
   `with_row_ordinal=False` would interleave a repeated record's sub-events (Claim 14).
   On a conformant emit `row_ordinal` is 1 everywhere: no clean change. A wording
   refinement of the doc, not a disagreement.
4. **Heads order copies by `(copy_rank, row_ordinal, tie_ordinal)`; the copy-ranked
   relation keeps `row_ordinal`.** Copies equal on `copy_rank` publish equal
   after-images at each sub-event, so `row_ordinal` changes no output today and makes
   copies contiguous under ties. Lost: `(copy_rank, tie_ordinal)` (identical copies
   interleave: `X1 X1 X2 X2` instead of `X1 X2 X1 X2`, breaking Claim 14); a total
   `copy_rank` (`row_number` over rank columns then `row_ordinal`) — it changes the
   rank's documented "equal copies share a rank" contract for every head. Would
   change the call: a head that must not see `row_ordinal`.
5. **The SCD-2 merge treats a zero-length version like any other.** A collision's
   zero-length version (values differ from both neighbours) survives; an exact
   duplicate tick's second version repeats the first and merges away, as every
   repeating version does today; a `history_interval` fact has no merge and shows
   both. What it teaches: a type-2 dimension records changes of state, and a
   duplicate write is not one; the student finds the duplicate tick where the data
   records writes (the source log's empty `update`, the `history_interval` fact, the
   streamed `u`). Lost: exempting zero-length versions from the merge (a duplicate
   tick would then show as a version whose state did not change, which the merge
   exists to suppress for any other repeat). Would change the call: an owner ruling
   that every `history` row must show in a type-2 dimension.
6. **The ordinal-window profile guard keeps its purpose and gains the tie rank.** The
   spine's ordinal window still reads 0 rows on clean emits and 2 on the copy; the
   tie-rank window reads exactly the change scope's tracked history rows, the same rows
   the carry reads (Decision 12's "a window over the same `history` rows the carry
   reads"). Lost: deleting the guard (loses the spine's cost guarantee); counting every
   `ROW_NUMBER` window (contradicted by the always-ranked carry, Decision 12).
7. **The source log renders every fold update; removing suppression renumbers later
   ids only on a bundle that has an empty update.** On a conformant emit there is none
   (Claim 3: the change scope is the audited set and consecutive values differ), so no
   clean id moves; the drip's window log shares the one numbering, so drip ids equal
   the one-shot's. Per Decision 13.
8. **Source and base records tables order a duplicated record's copies by every output
   column after `(created_sim_time, record_id)` (vault finding).** Planning found the
   order not total: on the bed world's typo'd copy, reversing the records table's
   physical order moves the `Alpah` row in source and base `team.csv`. Appending the
   output columns makes rows that tie on every key byte-identical; the contract's one
   row per `record_id` on a branch means the appended keys are never reached on a
   conformant emit. Lost: carrying the spine's `row_ordinal` through state-at into both
   renders (one numbering shared with dimensional and the log, but a derivation
   signature change sprint 5 rewrites anyway, for an order whose only requirement is
   determinism). What it teaches: nothing about copies is implied by their order; the
   student sees the same bytes every run. Would change the call: a source or base wall
   rise over 50% in the phase-end compare (then `row_ordinal`).
9. **The history-point order appends every remaining projected column (vault
   finding).** Under format 19, C4 fixes `history` at six columns, so rows equal on
   record, instant and value are identical unless a sidecar lists a `written_by_*`
   column, which the reader still projects (a relic; new finding below). The membership
   grain's idiom closes it for any sidecar at no clean cost. Lost: "will not fix" (the
   reader would still project an unordered column); removing the relic here (a reader
   change outside ties).
10. **Decision 12's kit lives out of repo and runs at sprint end.** Like the
   clean-identity kit, it reads machine-local emits, so it is outside the repo and
   sprint 5's real-emit kit reuses it. The start tree is measured from a detached
   scratch worktree at b683357, so the order of measurement does not matter; the drip
   is measured as one `--from/--to` range over the tape's last calendar day, the
   window whose two horizons both read nearly the whole tape (the heaviest a real drip
   runs). Lost: measuring a whole `--next` drain (many windows, minutes per world, the
   peak is one window's anyway); measuring in Phase 1 (the end tree must be final).
   Would change the call: a regression first visible at sprint end that the
   phase-end compares' single runs missed; the per-phase compare is there to catch the
   gross ones earlier.
11. **Tie fixtures are corrupt runs over the spanning fixture** (`collide_history`,
   `duplicate_history_row`, `unmarked_copy` for the unmarked twin), not a hand-built
   variant: each tie case the claims need is reachable by a corrupter (checked at
   planning), so the tests exercise exactly the bundles a student's `corrupt` run
   makes, `defects.json` included, and the spanning fixture stays unchanged (control's
   ruling). Lost: a hand-built tied variant (cases no corrupter makes are not this
   sprint's claims).
12. **`mispoint_reference`'s `created_after_reference` selection is correct; the
   spanning fixture's `records__order` has no eligible target** (vault finding).
   Diagnosed at planning: a donor qualifies when its first creation is strictly after
   the cell's write anchor (`corrupters/operations/mispoint_reference.py`); every
   customer and courier is created at 15 or earlier, every order's anchor is 30–60.
   Three spanning tables have one eligible target each; Phase 2 pins all four facts.
   Lost: a fixture variant (none is needed; later tests can use the eligible tables).
13. **Every phase review lists each diff file read and cites each claim's test by file
   and line as opened** (sprint 3's rule, kept).

Escalations: none. Disagreements with the doc: none (decision 3 refines wording).

## New finding at planning (pre-existing, for control)

- `reader/relations.py` `build_history_relation_sql` still projects `written_by_*`
  columns "when the sidecar lists them"; format 19's C4 fixes `history` at six columns
  and `dimensional.md` says the subset carries none, so the branch is dormant (a
  format-15 relic) and reachable only from a non-conformant sidecar. Proposed:
  scheduled for a later findings batch (removing it is a reader change and drops a
  path a hand-edited sidecar can reach today); sprint decision 9 makes the
  history-point order total meanwhile.

## What Doesn't Change

- `build_state_at_sql`, `build_state_at_end_sql`, the truncated presenter and base's
  fill: a snapshot keeps the as-of winner, which is already the least non-NULL value
  (their `ROW_NUMBER` tie-break picks the same row the tie order puts last).
- `PlaybackEvent`, `StreamEvent`, JSONL lines and Debezium schemas: no field added
  (Decision 18).
- The membership-events fold and its goldens; `state_at__*.sql` goldens.
- `tests/integration/test_clean_identity.py` and its goldens; the spanning fixture.
- Copy rank's rule (`build_copy_rank_sql`): equal copies still share a rank.
- `WindowKeyDuplicate` and the `window-key-duplicate` fallback (sprint 1): unchanged;
  this sprint only adds the zero-length-version case to their tests.
- No config key, `init` proposal or notice text.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/properties.py` | carry tie rank, `probe_tie_column` (P1) |
| `src/fabulexa_forge/derivations/row_state_events.py` | *k* sub-events, `tie_ordinal`, ORDER BY with `row_ordinal` (P1); copy-ranked keeps `row_ordinal` (P2) |
| `src/fabulexa_forge/derivations/versioned_intervals.py` | tie boundaries, zero-length versions, `tie_ordinal` (P1) |
| `src/fabulexa_forge/exporters/streaming/engine.py` | after-image index past `tie_ordinal` (P1); stream order tail (P2) |
| `src/fabulexa_forge/playback/events.py` | after-image loop past `tie_ordinal` (P1); tier-1 order tail (P2) |
| `src/fabulexa_forge/exporters/source/events.py` | pairing and id by `tie_ordinal`; empty `update` rendered (P2) |
| `src/fabulexa_forge/exporters/source/renders.py` | state ORDER BY total over copies (P2) |
| `src/fabulexa_forge/exporters/base/renders.py` | records ORDER BY total over copies (P2) |
| `src/fabulexa_forge/exporters/dimensional/scd.py` | merge and order by `tie_ordinal`; one-version ordinal (P3) |
| `src/fabulexa_forge/exporters/dimensional/grains.py` | `history_interval` order; history-point total order (P3) |
| `tests/_support/corrupt_runs.py` | `collide_history`, `duplicate_history_row` (P1) |
| `tests/derivations/golden/fold_sql/{recipe,spanning}/row_state_events__*.sql` | re-captured (P1) |
| `tests/derivations/test_tie_expansion.py` | new: carry, sub-events, versions, Claim 2 S4 (P1) |
| `tests/derivations/test_row_state_events.py` | `TestSameInstantTies` flipped (P1) |
| `tests/derivations/test_versioned_intervals.py` | duplicate-history flip; column constant (P1) |
| `tests/derivations/test_fold_row_grain.py` | profile guard revised (P1) |
| `tests/exporters/source/test_same_instant_ties.py` | new (P2) |
| `tests/exporters/streaming/test_same_instant_ties.py` | new (P2) |
| `tests/playback/test_same_instant_ties.py` | new (P2) |
| `tests/derivations/test_fold_keywords.py` | copy-ranked columns (P2) |
| `tests/exporters/source/test_corrupted_bundle.py` | copy-order determinism (P2) |
| `tests/exporters/base/test_duplicate_rows.py` | copy-order determinism (P2) |
| `tests/exporters/source/test_renders.py` | junction `where` matching no row (P2) |
| `tests/corrupters/operations/test_mispoint_reference.py` | `created_after_reference` on spanning (P2) |
| `tests/exporters/dimensional/test_same_instant_ties.py` | new (P3) |
| `tests/exporters/dimensional/test_window_key_fallback.py` | zero-length-version drips (P3) |
| `tests/exporters/dimensional/test_grain_order.py` | history-point trailing columns (P3) |
| `tests/exporters/dimensional/test_unresolved_references.py` | history-grain notice count (P3) |
| `tests/exporters/dimensional/test_scd.py` | text assertions for `tie_ordinal` (P3) |
| `docs/sprints/defects-visible-4/demos/phase_{1,2,3}_*.py` | demos |

## Visible to authors and consumers

On corrupted or contract-dishonest bundles only; no clean output, config key, `init`
proposal or notice text changes.
- **`tie_ordinal`** is internal: a column of the row-state-events and versioned-intervals
  relations (1 on every clean row), never a column of any export, stream or tier-1
  event. What a student reads is its effect below: each tied state appears once, in
  the tie order.
- **Source event log**: a `tick_collision` shows as two `update` rows for one `item_id`
  at one instant (`placed→dispatched`, then `dispatched→delivered`); an exact
  duplicate tick or a `drop_events` that leaves equal neighbours shows as an `update`
  with `changes = {}` and its own `id`, so later `id`s on that bundle shift by one per
  such row. Teaches: two changes in one tick, and an audit row that changed nothing,
  are both things a real audit log contains and a student can query for
  (`GROUP BY item_id, sim_time HAVING count(*) > 1`; `changes = '{}'`).
- **Streaming and tier-1 playback**: two `u` events for one record at one instant, with
  consecutive `seq`, the second agreeing with `snapshot` at that instant; a duplicated
  record's copy plays all its sub-events before the next copy. No field is added.
  Teaches: a consumer that keys state by `(id, time)` silently loses a write; one that
  applies in `seq` order ends in the right state.
- **Dimensional**: a collision shows as a zero-length SCD-2 version (`valid_from` =
  `valid_to`) and a zero-length `history_interval` row; an exact duplicate tick merges
  away in an SCD-2 dimension but shows in a `history_interval` fact. A drip of a marked
  tied bundle delivers the repeating window as a snapshot with a
  `window-key-duplicate` notice (sprint 1's fallback); an unmarked tied bundle (one
  that passes C1–C20 while carrying a tie) now refuses a drip with `WindowKeyDuplicate`
  where it delivered one version per instant before (the doc's Decision 20 keeps the
  refusal for unmarked bundles). Teaches: a zero-length interval is the classic SCD-2
  smell for two writes in one tick, and `(id, valid_from)` is not a key on such data.
- **Copy order**: source state tables and base records tables now order a duplicated
  record's copies by their output columns (deterministic run to run, whatever the
  emit's physical order); the history-point grain orders rows equal on record, instant
  and value by their remaining columns.

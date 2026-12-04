# Sprint: fold-window-pass

## Purpose

The row-state-events fold reconstructs every tracked after-image column in one
window pass instead of one ASOF join per column. Its peak memory then stops scaling
with the number of tracked columns, so a source events log, a streaming kind and
playback over a wide record type (format 15 puts lifecycle state and run counts on
the record: 22 tracked columns on security-logs' `host`) fit Decision 21's 4 GB bound.
Authors change nothing: same configs, same output.

Spec source: control's brief (no pending doc). Finding: Doc 3's real-emit check on
composite d03cd379 security-logs (handoff `source-and-base-over-declared-types`).

## Scope

**Capabilities touched:**
- derivations: row-state-events fold — after-image reconstruction mechanism (one
  window pass), deterministic same-instant tie rule, NULL-faithful carry.

**Not included:**
- The source events-log arm's per-property LAG window and JSON building
  (`exporters/source/events.py`). Measured during planning (below) and reported to
  control; unchanged here.
- `build_history_asof_join` (`state_at`, truncated tape): its same-instant tie stays
  arbitrary (Decision 8).
- Re-measuring the real emit: control does it after accept.

## Breaking Changes

None on a conformant emit: output is byte-identical. On a **non-conformant** emit the
fold's output changes in exactly two cases, both from arbitrary or wrong to defined:

- Two `history` rows for one record, property and instant: today the first-written row
  wins (insertion order); after, the least value wins (Decision 3).
- A NULL `history.value` after a non-NULL one in the same series (the contract forbids
  NULL writes after creation): today the fold reads the earlier non-NULL value, because
  DuckDB 1.3.2's ASOF join replaces a NULL payload in the matched row with an earlier
  row's value; after, it reads NULL, as the contract's point-in-time lookup does
  (Decision 2).

## Planning measurements (the "before" figures)

Builder emits, `threads=1` unless stated, DuckDB profiler `system_peak_buffer_memory`
(fold alone) or peak RSS (whole process, ~100 MB of it the Python baseline).

| Measurement | ASOF chain (today) | Window pass (prototype) |
|---|---|---|
| Fold, 12 records, 22 tracked, change scope all 22: after-image 2 cols | 25.5 MB | — |
| Same emit, after-image 22 cols | 261.2 MB (10.2×) | — |
| Fold, 12 records, separate emits 2 vs 22 tracked | 25.5 → 261.2 MB | 8.7 → 12.3 MB (1.4×) |
| Fold, 40 records ~31k history rows, default threads (32): 2 / 11 / 22 cols | 82 / 247 / 438 MB | 75 / 132 / 181 MB |
| Fold alone, 22 cols, peak RSS, threads 1 / 4 / 32 | 571 MB / 863 MB / 3.6 GB | 216 MB / 302 MB / 0.9 GB |
| Source events-only export (init's proposal), 22 audited, peak RSS, threads 1 / 4 / 32 | 589 MB / 1.13 GB / 5.6 GB | 276 MB / 581 MB / 2.6 GB |

Output identical in every run (row counts and ordered digests; the source export's
`host` and `versions` tables hash-equal). After the change the source arm's LAG/JSON
stage is about as large as the fold at 4 threads and larger at 32 (it grows with
threads); it stays out of scope (Decision 7).

## Success Criteria

- [ ] `build_row_state_events_sql` emits no ASOF join; every tracked after-image column
      comes from one window over a per-record stream of history and event rows.
- [ ] Output byte-identical on conformant emits: the new contract-oracle test passes
      before and after; every existing fold test passes unchanged; streaming, playback
      and source suites stay as green as `tests/port_ledger.yaml` says.
- [ ] Same-instant history ties resolve to the least value, independent of write order.
- [ ] A NULL history value carries as NULL.
- [ ] The memory test fails on the unchanged builder and passes after.
- [ ] The demo reports the window pass's peaks at 2 / 11 / 22 tracked columns and the
      source arm's share.

## Claims → tests

All in `tests/derivations/test_row_state_events.py` unless stated.

| # | Claim | Deciding test | Today |
|---|---|---|---|
| 1 | Output unchanged on conformant emits | `TestWindowPassEquivalence::test_after_images_match_point_in_time_oracle` (new), plus every existing test in this file and `test_any_kind_pair.py`, and the streaming / playback / source suites at ledger level | passes |
| 2 | Same-instant ties: least value wins, write-order independent; a value beats NULL; all-NULL stays NULL | `TestSameInstantTies` (new, three tests) | fails (first-written wins) |
| 3 | NULL-faithful carry | `TestNullCarry::test_mid_series_null_reads_null_until_next_change` (new) | fails (reads `x`) |
| 4 | Peak memory sub-linear in after-image width | `TestFoldMemory::test_peak_buffer_memory_bounded_across_after_image_width` (new) | fails (~10×) |
| 5 | Source arm measured, reported | Demo (local-only measurement, Decision 6) | — |

## Contracts

### Modified: `build_row_state_events_sql` (`src/fabulexa_forge/derivations/row_state_events.py`)

Signature, return shape, column order, column types, event set and ordering unchanged.
The docstring's after-image paragraph is rewritten to state the mechanism and the two
rules below; nothing else in it changes.

```python
def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
) -> str:
    """Build the canonical row-state-events SELECT for one kind.

    (Two-scope contract paragraph: unchanged.)

    The after-image columns reconstruct the full row at the event sim_time —
    each selected history-tracked property as the value of its latest
    history row at or before that time (inclusive sim_time <= event_sim_time;
    codec VARCHAR; NULL when none is at or before), each selected
    current-value property as the record's current records__<kind> value cast
    to codec VARCHAR (temporally constant). Every tracked after-image column
    comes from one window pass: the kind's history rows for the selected
    tracked properties are interleaved with the event rows per record_id,
    ordered by time with a history row sorting before an event row at the
    same instant (the inclusive bound), and each property's latest value is
    carried forward under that single window — one sort, however many
    tracked columns are selected. The carried value is the latest row's,
    NULL included: a NULL history value reads NULL, as the contract's
    point-in-time lookup does. Two history rows for one record, property and
    instant (a non-conformant emit) resolve to the least value (VARCHAR
    order); a non-NULL value beats NULL, and NULL results only when every
    tied row is NULL — independent of row order in the emit.

    (Remaining paragraphs — identity casts, any-kind pair, 'd' rows, the
    class partition, relations read, single-branch, raw values: unchanged.
    "Reads history" keeps naming the same relations, spelled as today.)

    Args: (unchanged)
    Returns: (unchanged)
    Raises: (unchanged)
    """
```

### Removed: `_build_prop_asof_join`

Deleted with the ASOF chain. Any private helper the window pass needs is the
implementer's, called from `build_row_state_events_sql` only.

### Test helper: `write_wide_fold_emit` (`tests/derivations/_fold_emits.py`)

Shared by the memory test and the demo. Ordinary test Python (Principle #7's
test-helper scope).

```python
def write_wide_fold_emit(
    dest: Path,
    *,
    kind: str,
    records: int,
    tracked_count: int,
    changes_per_property: int,
    seed: int,
) -> frozenset[str]:
    """Write a conformant emit of one kind with many tracked properties.

    `records` records created at 0; `tracked_count` tracked VARCHAR properties
    named p00, p01, ...; each record's series is a genesis row at 0 then
    `changes_per_property` changes at distinct seeded-random instants with
    values differing from their predecessor; every fifth record deactivated
    after its last change. Written through `write_fold_emit` only.

    Returns:
        The property names, for the fold's `properties` / `change_scope`.
    """
```

## Phases

### Phase 1: Fold window pass

**Delivers:** the window-pass fold, the tie and NULL rules, the oracle, tie, NULL and
memory tests, the demo.
**Demo:** on a builder emit at demo scale, the window pass's DuckDB peak at after-image
widths 2 / 11 / 22 with the ratio, row count and digest; then local-only peak RSS of
the fold alone vs the source events-log export over all 22 columns, each in a fresh
subprocess, and the arm's share.
**Contracts:** `build_row_state_events_sql` (modified), `_build_prop_asof_join`
(removed), `write_wide_fold_emit` (test helper).
**Steps:** none (single implementer).

**Order of work (the before/after proof):** author the four new test classes first and
run them against the unchanged builder: the oracle test must pass, and the tie, NULL and
memory tests must fail. Record that run's pytest summary line and the memory test's two
peaks in the phase report. Then rewrite the builder.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Create | `docs/sprints/fold-window-pass/demos/phase_1_fold_window_pass.py` |

**Tests:**
- `TestWindowPassEquivalence::test_after_images_match_point_in_time_oracle`: one
  conformant builder emit of a `fold_type` with `presentation_id`, tracked and
  `slice_only` properties interleaved, ~20 records with seeded-random change instants
  that collide across properties, genesis-NULL seeds on some series, deactivations, and
  one record whose update and deactivation share an instant. Run the fold three times —
  change scope equal to, wider than, and disjoint from the after-image. Every row's
  every tracked after-image column equals the oracle: per (record, event_sim_time,
  property), `SELECT value FROM history WHERE fork_path, kind, record_id, property match
  AND sim_time <= event_sim_time ORDER BY sim_time DESC LIMIT 1` (the contract's
  § Point-in-time value reconstruction; not ASOF, which carries the DuckDB defect), NULL
  on 'd' rows. Row count and row order also checked against the fold's own ORDER BY.
- `TestSameInstantTies::test_least_value_wins_independent_of_write_order`: `NAME` type,
  genesis `seed` at 0, then `b` and `a` both at 5, written in both orders (two emits):
  the 'u' at 5 and a later 'u' at 6 (another tracked property changes there — use
  `INTERLEAVED` or a two-tracked type) read `a` in both emits.
- `TestSameInstantTies::test_value_beats_null_at_the_same_instant`: NULL and `x` at 5,
  both write orders → `x`.
- `TestSameInstantTies::test_all_null_tie_reads_null`: two NULLs at 5 → NULL.
- `TestNullCarry::test_mid_series_null_reads_null_until_next_change`: `x` at 0, NULL at
  5, `y` at 7, a 'u' at 6 from a second tracked property → after-image `x`, NULL, NULL,
  `y` at 0, 5, 6, 7.
- `TestFoldMemory::test_peak_buffer_memory_bounded_across_after_image_width`: one
  module-scoped `write_wide_fold_emit` emit (12 records, 22 tracked, ≤ 3k history rows);
  open its `run.duckdb` read-only with `duckdb` directly (precedent:
  `tests/_support/duckdb_introspect.py`), `SET threads=1`, JSON profiling to `tmp_path`
  with `custom_profiling_settings` enabling `SYSTEM_PEAK_BUFFER_MEMORY`; run the fold
  with `change_scope` = all 22 and `properties` = {p00, p01}, then all 22; assert
  `peak(22) <= 3 * peak(2)`, the message carrying both peaks. Same row count in both runs.
- Existing, unchanged and green: all of `tests/derivations/` (fold tests in
  `test_row_state_events.py`, `test_any_kind_pair.py`), `tests/exporters/streaming/`,
  `tests/playback/`, `tests/exporters/source/`, `tests/test_cli_stream.py` — at the
  ledger's level (strict xfails stay xfail; no XPASS).

## Decisions

1. **One window pass replaces the ASOF chain.** Least new mechanism: one stream, one
   window, `_build_prop_asof_join` deleted. Prototype: same output, 1.4× vs 10× growth.
2. **NULL-faithful carry, not plain `IGNORE NULLS`.** NULL is a legal history value (the
   genesis seed); the contract reads a NULL at T as "genuinely NULL". DuckDB 1.3.2's ASOF
   join returns an earlier row's value when the matched row's payload is NULL (reproduced
   in memory: probe at 5 over `x@0, NULL@5` returns `x` with matched `sim_time` 5). Plain
   `IGNORE NULLS` would reproduce that defect. Genesis NULLs are unaffected (checked: 0
   mismatches on 100k rows), so conformant output is unchanged.
3. **Same-instant ties: least value, MIN semantics.** The code has no established
   history tie-break (`build_history_asof_join` orders by `sim_time` alone). The nearest
   precedents are Decision 33 (a record with several keys renders its least) and the
   truncated tape's least `record_index`. MIN semantics: NULL never beats a value.
4. **Memory test: DuckDB's `system_peak_buffer_memory`, one emit, threads pinned to 1,
   width 2 vs 22 at a fixed event set, bound 3×.** DuckDB's own measurement, not RSS;
   the event set is fixed by `change_scope`, so only the column count varies; one emit
   to build. Measured 10.2× today, ~1.4× for the prototype: wide margin both ways.
5. **Equivalence by a contract oracle, not a pinned digest.** The oracle is the
   contract's own point-in-time recipe, readable and independent of the mechanism; a
   pinned digest proves nothing a reader can check.
6. **Demo at reduced scale, RSS local-only for the source arm.** The builder writes about
   500 rows/s (DuckDB `executemany` probes `import pandas` four times per row), so 750k
   history rows would take ~25 minutes. The demo uses 121 records (the real emit's
   count), 22 tracked properties and ~30k history rows. The source-arm comparison is peak
   RSS of fresh subprocesses: the export runs many queries, so a per-query DuckDB metric
   cannot cover it. Local only, never a test.
7. **Source arm LAG/JSON out of scope.** Measured (table above): after the fix it is
   about the fold's size at 4 threads and larger at 32. It does not dominate today's
   peak, which the chain does. Reported to control with the numbers.
8. **`build_history_asof_join`'s tie stays arbitrary this sprint.** Fixing it changes
   playback tier-2 and base truncated-tape output on corrupted emits, outside the brief.
   For control, with a recommendation to adopt Decision 3's rule there.
9. **The builder's per-row pandas probe is not fixed here.** Suite-speed finding for
   control.
10. **One phase, no steps.** One source file, one test file plus its helper, one demo.

## What Doesn't Change

- `_build_events_cte`: the event set ('c' / DISTINCT 'u' / 'd') and its SQL.
- `resolve_stream_columns`, `fold_row_column_names`, `ROW_STATE_EVENT_COLUMNS`,
  `EVENT_CLASS_*`: column names, order and VARCHAR types.
- The final `ORDER BY event_sim_time, event_class, record_id`, the 'd'-row NULLing, the
  `records__<kind>` LEFT JOIN for `presentation_id` and current-value properties,
  `fold_property_exprs` (the any-kind split).
- Relation spelling: `"history"` and `"records__<kind>"` stay unqualified as today, so a
  caller that shadows them (the base-relations wrap) binds identically.
- `derivations/properties.py` (`build_history_asof_join`, `state_at`, truncated tape).
- Every fold caller: `exporters/source/events.py`, `exporters/streaming/engine.py`,
  `playback/events.py` — signature unchanged, no edits.
- `tests/port_ledger.yaml`: no entry added or removed.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/row_state_events.py` | ASOF chain → one window pass; `_build_prop_asof_join` removed; docstring states the tie and NULL rules |
| `tests/derivations/_fold_emits.py` | `write_wide_fold_emit` |
| `tests/derivations/test_row_state_events.py` | Oracle, tie, NULL-carry and memory tests |
| `docs/sprints/fold-window-pass/demos/phase_1_fold_window_pass.py` | Demo: peaks by width, source-arm share |

## Doc follow-up (after accept, separate commit)

`docs/architecture/derivations.md` § row-state-events: the window-pass mechanism, the
tie rule, the NULL carry; Decision 21's measured peaks per control's ruling.

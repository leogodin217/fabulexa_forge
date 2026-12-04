# Sprint: recipe-world-and-windowed-check

Doc 4 sprint 2 of 2 (`docs/sprints/shared-surfaces-and-windowed-export-cut.md`).
Design: `docs/architecture/pending/shared-surfaces-and-windowed-export.md`, cited below
as "the doc". This spec gives contracts, phases and test cases; the doc gives the
semantics and the reasons. Where they differ, the doc wins and the difference is a
planning error to report.

## Purpose

Rebuild the recipe world as a ward's beds (Decision 10), so that every membership and
engine-kind recipe teaches what its name says over the collections the engine actually
writes, and prove the windowed modes over that world. An author copying
`fact-from-membership` or `source-junction-from-membership` onto a real emit gets a
config that loads and keys correctly; control gets a measured diagnosis of the
security-logs windowed source peak (Decision 21) and a complete real-emit kit.

## Scope

**Capabilities touched:**
- test-infrastructure: the bed world in `tests/recipes/_recipe_fixture.py`; the horizon
  suite's case list (Decision 12)
- recipes: the nine membership and engine-kind recipes rewritten; three stale base
  expects rewritten
- incremental: the horizon suite green on the new world; the driver's `where`-narrowed
  source drip on corrected config
- exporters / writers: the small test-side corrections (doc § Small test-side
  corrections)
- source (conditional): the windowed event-log delta, only if the Decision 21 diagnosis
  rules a contained fix
- the port ledger: `incremental`, `exporters`, `writers` emptied; the 23 in-scope
  `recipes` ids removed

**Not included:**
- The real-emit check's own run (drips, honesty slices, QA gates, the peak report;
  claims 44, 45, 46, 47's report half, 48). Control runs it after this sprint.
- Stream, corrupt and demo-preset recipe ledger entries (Docs 5 and 6). They stay
  ledgered; the bed world only must not flip their status.
- Doc updates (`docs/recipes/README.md`, `docs/architecture/*.md`, promoting the pending
  doc). They ship after the sprint, with the fold.
- Any `src/` change except a Decision 21 fix that passes Phase 1's rule.

## Breaking Changes

None to an author surface. The recipe world and nine recipes change their story and
names (the doc § Abilities this doc removes: recipes are teaching, not an export
ability). If Phase 1 lands a fix, a windowed source export's output, ids and notice
sequence stay identical (Phase 1's rule); only its peak memory changes.

## Success Criteria

- [ ] Claims 25–43 each decided by a named test (the delivery check maps each).
- [ ] Claim 47's diagnosis half: the stage dominating the security-logs source windowed
      peak is named, with its share from the stage sampler, and Decision 21's outcome
      recorded in the kit.
- [ ] `tests/port_ledger.yaml` has no `incremental:`, `exporters:` or `writers:` key and
      none of the 23 in-scope `recipes` ids; `make check` (through the gate script)
      reports no failure and no unexpected pass.
- [ ] The real-emit kit under `~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/`
      is complete for control (Phase 4's list).

## Rules for every phase (put these in every implementer, reviewer and fixer prompt)

- Every heavy run goes through `~/.claude/handoffs/control2/gate <command>`: `make check`,
  a whole-directory `uv run pytest`. Pre-commit and a few-file pytest need no gate.
  Every run over the security-logs or nhs emit in Phase 1 uses
  `~/.claude/handoffs/control2/gate --exclusive <command>` (Phase 4's nhs runs use the
  plain gate). Never `flock` the lock files directly.
- Read a gate from make's own exit code and pytest's final summary line before any
  commit. Nothing commits on red.
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION` or the vendored contract
  (`test_version_literal_hygiene` refuses it).
- A ledger id leaves the ledger only by its test passing (strict XPASS is a gate
  failure, so an id the phase makes pass is removed in that same phase). No test is
  silenced, skipped or deleted to leave the ledger. A rebuilt test that still fails for
  another area's reason moves to that area's list.
- `rm`: a literal path typed out, or `"${VAR:?}"` of a variable set in the same
  command; never a command substitution, a path read from a file, or chained after
  another command.
- Do not push, merge or tag. Never write in `~/projects/leos_claude_starter` or
  `~/projects/fabulexa_composite`.
- Phase reviews list every file of the diff they read and cite, for each claim of the
  phase, the deciding test by file and line. An approval without that list is re-run.

## Contracts

This sprint is test-side. Its contracts are test-support behaviour, two scratch tools,
and one conditional `src/` behaviour.

```python
# tests/recipes/_recipe_fixture.py — signature unchanged, world rebuilt
def build_recipe_emit(dest: Path) -> None:
    """Build the recipe fixture emit (the bed world) into dest.

    The world is the doc's § The recipe world table, exactly: the new unit-capacity
    type `bed` (role dimension, listed, no lifecycle, constant `prop__ward`; b001
    `north`, b002 `south`, both created at 50, one unit each, served by queue q002,
    `capacity__allocated` and `capacity__retiring` `slice_only` with values 0 / False);
    `records__engine__queue` q001 serving `team`, q002 serving `bed`
    (`enum_domains` `serves`: `bed`, `team`); `records__patient` without the capacity
    block; `membership__bed__capacity__holders` b001/p001 joined 2·DAY, left 3·DAY,
    join_index 0, `elem__claim` `inpatient`; `membership__engine__queue__waiters` on
    owner q002 (p001 priority "2" 1·DAY–2·DAY join_index 0; p002 priority "1" from
    2·DAY, open, join_index 1); `membership__team__capacity__holders` as before with the
    member field `subject`; `history` with the patient and team series as before plus
    capacity seeds for b001, b002 at 50 and t001, t002 at creation, and no patient
    capacity seeds. Member pairs are `member__subject__kind` / `member__subject__id` on
    every collection (Decision 11). `pinned_ids`, `runtime`, `slice_at` unchanged.

    Deterministic; passes C1–C20 and `open_emit` (claim 25). Writes nothing the
    declarations do not derive.

    Args:
        dest: Directory to write run.duckdb + base.json into (created if absent).
    """
```

```python
# tests/incremental/test_horizon_acceptance.py — case list (Decision 12)
# _RECIPES lists every dimensional, source and base recipe whose config does NOT set
# base.slice_at. The per-case pytest.skip for base.slice_at is removed: such a recipe
# generates no case at all.
```

**Stage sampler (scratch, Phase 1; not in the repo).**
`~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/diagnosis/stage_sampler.py`,
run with `uv run python <path> ...` from the worktree root so it imports the worktree's
`fabulexa_forge`. It runs one source export invocation (a one-shot `export`, or one
`export --next` window against a given warehouse) in-process, and attributes peak
resident memory to compiled stages:
- a sampling thread reads the process's `VmRSS` (`/proc/self/status`) at a fixed
  interval of 50 ms or less and records the peak per labelled interval;
- the label is the stage running: each statement the emit connection executes
  (wrapped at the reader's query entry points by monkeypatching in the sampler, never
  by editing `src/`), named by the query spec or derivation that issued it;
- the stage whose interval holds the invocation's peak is re-run in isolation and, if
  it is one CTE chain, bisected by materializing successive CTE prefixes, until the
  dominating construct is named;
- it writes `peaks.json` (`{"invocation": ..., "threads": ..., "peak_gib": ...,
  "stages": [{"stage": ..., "peak_gib": ..., "share": ...}]}`, shares summing the
  peak's attribution) beside itself.

Its whole-invocation peak is cross-checked against `/usr/bin/time -v`'s maximum resident
set size for the same invocation (they must agree within 10 %; otherwise the sampler's
interval is too coarse and is shortened).

**Conditional: the windowed event-log delta (`src/fabulexa_forge/exporters/source/engine.py`,
`build_windowed_source_query_specs`).** Only if Phase 1 rules a contained fix there.
Behaviour it must keep: window k's event-log rows, their whole-tape `id`, columns, order
and the notice sequence are identical to today's "log over the tape at `end_ns − 1`
minus the log at `start_ns − 1`" (source.md § Incremental composition), and every
other unit's spec is unchanged. If the fix is elsewhere, its contract is the same
sentence for the unit it touches: identical rows, ids, order and notices.

## Phases

### Phase 1: Windowed source peak diagnosis (Decision 21)

**Delivers:** Claim 47's diagnosis half: the stage that dominates the security-logs
source windowed peak, its share from the stage sampler, and Decision 21's outcome. A
fix with an identical-output test if, and only if, the rule below admits it.

**Why first:** control's brief: early enough that a fix fits inside the sprint. The
cut's reason for placing it last (it measures code both sprints leave) still holds:
Phases 2 to 4 change no `src/`, and Phase 3's horizon run re-proves the windowed modes
over any fix.

**Method.**
1. Write the scratch drip config
   `real-emit/security-logs-source-drip.yaml`: a copy of
   `docs/examples/security-logs/source.yaml` with `incremental: {period: week}` added
   and nothing else (Decision 16; Phase 4 reuses it as one of the six).
2. Baseline, each through `~/.claude/handoffs/control2/gate --exclusive`, at the
   default thread cap (`FABULEXA_FORGE_DUCKDB_THREADS` unset), each CLI invocation
   under `/usr/bin/time -v`: the one-shot source export (`--fmt duckdb`); the 13-window
   drip from an empty warehouse, keeping a copy of the warehouse after window 12. This
   reproduces (or corrects) the probe's 2.86 GB one-shot and 7.6 GB last window.
3. The stage sampler on window 13 (from the window-12 warehouse copy) at the default
   cap and at `FABULEXA_FORGE_DUCKDB_THREADS=1`, and on the one-shot for comparison.
4. Name the dominating stage and its share. Hypotheses to test, in this order (a
   hypothesis is confirmed or refuted by the sampler, never assumed):
   - the event log's `append` delta: two full event-log builds (at both horizons) and
     the set difference between them (source.md § Incremental composition);
   - the truncated records presenter (`build_history_asof_join`, changed by sprint 1)
     under the `state` units;
   - the elected-key check (one data read per invocation);
   - materialization of a unit's relation to Arrow for the writer.
5. Write `real-emit/diagnosis/REPORT.md`: the baseline table (one-shot and every
   window, GiB), the sampler's stage table for window 13 at both thread settings, the
   named stage and its share, and the outcome below.

**Rule (Decision 21, made exact).** Fix in this phase if and only if the cause is in
code Doc 4 changed (`build_history_asof_join`, the truncated records presenter, the
SCD-2 carry) or the fix is contained: about 2 h, `src/` change local to the named
stage, and output identical (tables, rows, row order, ids, the notice sequence). A fix
that would change what an author writes or a consumer reads (a notice count, an `id`,
a refusal) is not contained: report it to control with options instead. Otherwise
record a dated performance item in `REPORT.md`, due before Doc 5's real-emit check,
with the evidence.

If a fix lands: re-measure with the sampler and `/usr/bin/time -v` (same runs as
step 2–3, through `--exclusive`), and show (a) every window and the one-shot under
4 GiB, (b) `fabulexa-forge compare --tables <every author table>` of the drained
warehouse against the one-shot exits 0, and (c) honesty at the mid-tape cutoff
(window 7's warehouse against the one-shot of the emit sliced at its cutoff by
`tests/_support/slice_emit.py::slice_emit`, run from scratch). If the fix lowers the
peak but leaves a window over 4 GiB, see question Q1.

**Demo:** `phase_1_window_peak.py` prints `REPORT.md`'s outcome line and
`peaks.json`'s stage table for window 13, and asserts that one stage is named with a
share in (0, 1]. If a fix landed, it also builds the recipe emit, drips the
`source-log-only` recipe by day and prints each window's event-log rows beside the
one-shot-at-cutoff difference, asserting equality.
**Contracts:** the stage sampler; the conditional windowed event-log delta.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify (only if the rule admits a fix) | `src/fabulexa_forge/exporters/source/engine.py` (or the module of the named stage) |
| Create (only if a fix lands) | `tests/exporters/source/test_windowed_event_log.py` |
| Create | `docs/sprints/recipe-world-and-windowed-check/demos/phase_1_window_peak.py` |

Scratch (outside the repo, not in any commit):
`real-emit/security-logs-source-drip.yaml`, `real-emit/diagnosis/stage_sampler.py`,
`real-emit/diagnosis/peaks.json`, `real-emit/diagnosis/REPORT.md`.

**Tests (only if a fix lands):**
- For every window of a day-cadence drip of the recipe emit under a source config with
  an event log over a records source and a membership source: the window's delivered
  event-log rows equal the one-shot event log of the emit sliced at the window's end
  cutoff minus the one-shot sliced at its start cutoff, `id` included, in order.
- The same drip's notice sequence equals the sequence the unfixed code emits, recorded
  as a literal in the test (captured once before the change; rebuild before change).
- An empty window delivers no event-log rows and consumes no `id`.
- A drained warehouse equals the one-shot export (`compare_datasets`).
- Existing: `tests/incremental`, `tests/exporters/source`, the horizon suite.

### Phase 2: The bed world and its recipes

**Delivers:** Claims 25–36. The bed world in the recipe fixture; the nine membership and
engine-kind recipes rewritten to the doc's § The recipe world tables and § Configuration
(each one teaching what its name says, per the "Teaches" column); the three stale base
expects rewritten; `source-descriptions` and `source-state-tables` passing unedited;
every other consumer of the world kept at its status. Every ledger id the world change
makes pass leaves the ledger in this phase: the 23 in-scope `recipes` ids and each
horizon case of the nine recipes that passes (strict XPASS would fail the gate). A
horizon case that still fails after its recipe loads stays ledgered for Phase 3.

**Expect files.** Each expect is written from the doc's semantics and fixture table
first, then confirmed against a run; a mismatch between the two is investigated, not
copied from the run. Each rewritten config keeps the recipe's header comment block
(what it teaches, the fixture slice it reads, the output) rewritten for the bed world.
`fact-fk-via-membership` states the edge's cardinality rule in its comments (the doc,
after Decision 19). Engine kind names leave the export through `rename` and
`kind_labels`, except in `mode: base`.

**Demo:** `phase_2_bed_world.py` builds the recipe emit into a temp dir, prints the
p001 / p002 timeline across `history`, the waiters and the bed holders, runs
`fact-from-membership`, `fact-identity-via-thin-dim`, `source-junction-from-membership`
and `base-rename-table`, and prints `fact_bed_stay`, `fact_bed_wait`, `bed_waits` and
`queues`.
**Contracts:** `build_recipe_emit`.
**Steps:** `source (fixture) → author (dimensional recipes) → author (source recipes) →
author (base recipes) → author (other consumers and the ledger)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/recipes/_recipe_fixture.py` |
| Modify | `examples/recipes/fact-from-membership/config.yaml` |
| Modify | `examples/recipes/fact-from-membership/expect.yaml` |
| Modify | `examples/recipes/fact-fk-via-membership/config.yaml` |
| Modify | `examples/recipes/fact-fk-via-membership/expect.yaml` |
| Modify | `examples/recipes/fact-identity-via-thin-dim/config.yaml` |
| Modify | `examples/recipes/fact-identity-via-thin-dim/expect.yaml` |
| Modify | `examples/recipes/source/source-junction-from-membership/config.yaml` |
| Modify | `examples/recipes/source/source-junction-from-membership/expect.yaml` |
| Modify | `examples/recipes/source/source-log-only/config.yaml` |
| Modify | `examples/recipes/source/source-log-only/expect.yaml` |
| Modify | `examples/recipes/source/source-domain-vocabulary/config.yaml` |
| Modify | `examples/recipes/source/source-domain-vocabulary/expect.yaml` |
| Modify | `examples/recipes/base/base-exclude-kind/config.yaml` |
| Modify | `examples/recipes/base/base-exclude-kind/expect.yaml` |
| Modify | `examples/recipes/base/base-rename-table/config.yaml` |
| Modify | `examples/recipes/base/base-rename-table/expect.yaml` |
| Modify | `examples/recipes/base/base-rename-descriptions/config.yaml` |
| Modify | `examples/recipes/base/base-rename-descriptions/expect.yaml` |
| Modify | `examples/recipes/base/base-current-state/expect.yaml` |
| Modify | `examples/recipes/base/base-render-election/expect.yaml` |
| Modify | `examples/recipes/base/base-slice-at/expect.yaml` |
| Modify | `tests/recipes/test_base_recipes.py` (only if no claim-34 compare test exists) |
| Modify | `tests/recipes/test_recipe_conformance.py` (only if it needs a claim-25 assertion it lacks) |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/recipe-world-and-windowed-check/demos/phase_2_bed_world.py` |

A test outside the corpora that the world change breaks is corrected in its expect or
assertion only, keeping its scenario (the doc § Every other consumer); it is added to
the phase report with the reason. None is known at planning: no consumer outside the
corpora names the holder, waiter, visits or patient-capacity shapes.

**Tests (each is the deciding test of its claim):**
- Claim 25: the recipe fixture passes C1–C20 and `open_emit`
  (`tests/recipes/test_recipe_conformance.py`).
- Claim 26: `fact-from-membership` → `fact_bed_stay` one row `b001`, 0, `p001`, 2·DAY,
  3·DAY, `inpatient`, keyed `[bed_id, join_index]`.
- Claim 27: `fact-fk-via-membership` → `dim_bed` 2 rows, `stay_patient_fk` `p001` on
  `b001`, `NULL` on `b002`; `dim_patient` 2 rows.
- Claim 28: `fact-identity-via-thin-dim` → `fact_bed_wait` keyed `[queue_id,
  join_index]`, rows `q002`/0 and `q002`/1, `patient_key` 0 / 1, `patient_record_id`
  `p001` / `p002`, `priority` `2` / `1`; `dim_patient` keyed 0, 1.
- Claim 29: `source-junction-from-membership` → `bed_waits` 2 rows on `queue_id`
  `q002`, `p001` with `left_at` set, `p002` with `left_at` `NULL`, a `join_index`
  column, the member pair renamed `patient_kind` / `patient_id`; `bed_queues` 2 rows;
  `patients` 2 rows.
- Claim 30: `source-log-only` → `waiter_log` 3 rows, `item_type` `bed_wait`, `item_id`
  `q002`: create, create, destroy.
- Claim 31: `source-domain-vocabulary` → `bed_waits` (owner column `queue_id`) with
  `subject_kind` `person`; `versions` 6 rows: 3 `encounter` (two keyed `department`,
  `a002`'s deactivation keyed `active` / `deactivated_at`), 3 `bed_queue.waiters` with
  `subject_kind` `person` in `changes`.
- Claim 32: `base-current-state` → exactly `admission`, `bed`, `doctor`,
  `engine__queue`, `patient`, `staff`, `team`; `bed` has no `prop__capacity__allocated`
  or `prop__capacity__retiring`.
- Claim 33: `base-exclude-kind` → six tables, no `engine__queue`,
  `capacity__queue_key` non-`NULL` on every `bed` and `team` row.
- Claim 34: `base-rename-table` and `base-rename-descriptions` → `queues` 2 rows (`q001`
  `team`, `q002` `bed`); a test (in `tests/recipes/test_base_recipes.py`, if none
  exists) that `compare_datasets` of the two outputs is equal.
- Claim 35: every recipe of the three corpora passes run-and-assert
  (`test_recipes.py`, `test_source_recipes.py`, `test_base_recipes.py`) and
  `test_determinism.py`.
- Claim 36: `make check` reports no off-ledger failure and no unexpected pass among
  the stream and corrupt recipe tests, `test_recipe_conformance.py`,
  `tests/incremental/test_date_dimension.py`, `tests/playback/test_shaped_date_dimension.py`,
  `tests/integration/test_corrupt_base.py` and `tests/recipes/test_demo_presets.py`.

### Phase 3: Windowed closeout and the small corrections

**Delivers:** Claims 37–43. The horizon suite without `base.slice_at` cases (Decision
12), every remaining horizon case green; the doc's § Small test-side corrections; the
`incremental`, `exporters` and `writers` areas deleted from the ledger.

A horizon, determinism or recipe case still failing after Phase 2 is a windowed defect
in an accepted mode: fixed here if mechanical (a test-side cause, or a `src/` fix of a
few lines with output on conformant emits otherwise unchanged), else left ledgered and
listed for control with the failing case and its error. Phase 4 cannot then close the
area; that is reported, not worked around.

**Demo:** `phase_3_windowed_closeout.py` collects the horizon suite and prints its case
ids (asserting no `base-slice-at` case), runs the driver's `where`-narrowed source drip
on the corrected config and prints windowed vs full ids, and prints the remaining
ledger areas.
**Contracts:** the horizon case list.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/incremental/test_horizon_acceptance.py` |
| Modify | `tests/incremental/test_driver.py` |
| Modify | `tests/writers/test_csv.py` |
| Modify | `tests/writers/test_duckdb.py` |
| Modify | `tests/exporters/test_query_spec.py` |
| Modify | `tests/exporters/test_notices.py` |
| Modify | `tests/exporters/test_base_relations.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/recipe-world-and-windowed-check/demos/phase_3_windowed_closeout.py` |

**Tests:**
- Claim 37: `pytest --collect-only tests/incremental/test_horizon_acceptance.py` lists
  no case whose id names a recipe setting `base.slice_at`; a test in that file asserts
  the case list excludes every such recipe by reading each config (not by name).
- Claim 38: every generated case of `test_drip_reconciles_to_one_shot` and
  `test_window_is_honest_at_its_cutoff` passes, the nine rewritten recipes included.
- Claim 39: `test_source_mode_events_where_narrowed_windowed_ids_match_full_export`
  passes with its junction naming an existing `(owner, property)` and `where` keyed on
  `prop__amount`; `test_source_mode_export_window_explicit_range_dispatches_to_source_engine`
  passes on the same correction.
- Claim 40: `test_write_csv_returns_row_count`, `test_write_duckdb_returns_row_counts`
  and `test_write_query_specs_duckdb_arm_lands_keyed_constraints` assert 7 `history`
  rows, with a comment saying the 7 are the fixture's creation seeds plus its writes.
- Claim 41: `test_export_window_threads_sink_to_dimensional_compile` asserts
  `predicate-value-outside-domain`; `test_cli_export_run_twice_byte_identical_notice_sequence`
  asserts the new code's whole notice line.
- Claim 42: `test_dimensional_fk_hop_shadowed_total` passes over `customer` / `order`.
- Claim 43: `tests/port_ledger.yaml` has no `incremental`, `exporters` or `writers` key;
  `make check` reports no failure and no unexpected pass.
- No correction weakens an assertion: each keeps its scenario and changes only the name
  or number the contract forced.

### Phase 4: The real-emit kit and the ledger closeout check

**Delivers:** the kit control's real-emit check runs (the cut § What sprint 2 leaves),
complete under `~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/`, and
the sprint's empty-area check as the last phase's gate.

Kit contents (each file loaded or run by the phase, not only written):
- `nhs/dimensional.yaml`: `fabulexa-forge init --mode dimensional` on the nhs emit with
  exactly Decision 15's edit (the added `fact_consultant_hold`, grain `membership` over
  `consultant.capacity__holders`, key `[consultant_id, join_index]`, the
  `fact-from-membership` column shape).
- `nhs/source.yaml`: `init --mode source` with the commented `consultant.capacity__holders`
  junction made active as `consultant_holds` and the commented membership events source
  made active in `versions`.
- `nhs/base.yaml`: `mode: base`.
- The six drip configs, each its one-shot config plus `incremental: {period: week}`
  (security-logs) or `{period: month}` (nhs) and nothing else:
  `security-logs-{dimensional,source,base}-drip.yaml` (source's from Phase 1),
  `nhs-{dimensional,source,base}-drip.yaml`.
- `nhs/expected-empty.yaml` in the zero-row gate's format (mode → {table: reason}):
  `engine__pairing` and `engine__waiter` under base with their reasons, and every
  active proposal table that exports empty, found by running the three nhs one-shots
  (through `~/.claude/handoffs/control2/gate`) and `tools/qa/zero_rows.py`. A table is
  never edited out of a proposal to pass.
- `COMMANDS.md`: the exact commands for each of the doc's real-emit items 1–7 per
  world × mode, gate-wrapped (`~/.claude/handoffs/control2/gate`, not `--exclusive`),
  with `/usr/bin/time -v` on every invocation, the `compare --tables` table lists, the
  mid-tape cutoff per case and the scratch `slice_emit` call, and the
  `tools/qa/run_gates.sh --dataset ... --expected-empty ...` calls.
- `diagnosis/REPORT.md` from Phase 1.

If an `init` proposal differs from what Decision 15 describes (a unit to uncomment, a
type-2 `dim_consultant`, the commented junction), the phase applies the edit's intent,
records the difference in `COMMANDS.md`, and lists it for control as a doc fix.

**Demo (the phase's gate for the empty areas):** `phase_4_kit_and_ledger.py` exits
non-zero unless: `tests/port_ledger.yaml` has no `incremental`, `exporters`,
`writers` or `derivations` key and none of the 23 in-scope `recipes` ids (listed
literally in the demo); every kit file above exists; each config loads through
`load_export_config`; each drip config equals its one-shot config with only
`incremental` added (YAML-parsed comparison); each allowlist parses as mode →
{table: reason}. It prints the kit's tree and the remaining ledger area counts.
**Contracts:** none.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/recipe-world-and-windowed-check/demos/phase_4_kit_and_ledger.py` |

**Tests:**
- The demo's checks above (it is the gate for claim 43's area half).
- Existing: `make check` through the gate script.

## Claims → phase

| Claims | Phase | Deciding tests |
|---|---|---|
| 47 (diagnosis half) | 1 | `real-emit/diagnosis/REPORT.md` + `peaks.json`; `tests/exporters/source/test_windowed_event_log.py` if a fix lands |
| 25–36 | 2 | recipe corpora, `test_determinism.py`, `test_recipe_conformance.py`, `make check` |
| 37–43 | 3 | `test_horizon_acceptance.py`, `test_driver.py`, writer / query-spec / notice / base-relations tests, the ledger |
| 43 (area check) | 4 | the Phase 4 demo |
| 44–46, 47 (report half), 48 | control, after the sprint | the kit |

## What Doesn't Change

- No `src/` file changes outside a Phase 1 fix that passes its rule. Phases 2–4 are
  test, example and scratch only.
- No config grammar, notice code, error class or output schema (the doc § What Doesn't
  Change).
- Stream, corrupt and demo-preset recipes and their expects: untouched, still ledgered
  (Docs 5 and 6 rewrite them over the bed world). Their ledger ids stay.
- `dev/demo/build_emit.py`: unchanged; it builds whatever world the fixture builds.
- `docs/examples/*` configs and allowlists: unchanged; the nhs configs live in scratch
  (Decision 15).
- The streaming, playback and corrupter membership-name composition sites (the doc §
  Forward constraints introduced).
- The source event log's `LAG` / JSON stage, unless Phase 1 names it as the dominating
  stage and the rule admits a contained, output-identical fix.

## Module Changes Summary

| File | Change |
|------|--------|
| `tests/recipes/_recipe_fixture.py` | The bed world (Decisions 10, 11, 18) |
| `examples/recipes/{fact-from-membership,fact-fk-via-membership,fact-identity-via-thin-dim}/{config,expect}.yaml` | Rewritten over `bed.capacity__holders` / `engine__queue.waiters` |
| `examples/recipes/source/{source-junction-from-membership,source-log-only,source-domain-vocabulary}/{config,expect}.yaml` | Rewritten over `engine__queue.waiters` |
| `examples/recipes/base/{base-exclude-kind,base-rename-table,base-rename-descriptions}/{config,expect}.yaml` | Rewritten for `engine__queue` |
| `examples/recipes/base/{base-current-state,base-render-election,base-slice-at}/expect.yaml` | Rewritten for `bed` and `engine__queue` |
| `tests/recipes/test_recipe_conformance.py`, `tests/recipes/test_base_recipes.py` | Only if a claim-25 or claim-34 assertion is missing |
| `tests/incremental/test_horizon_acceptance.py` | No `base.slice_at` cases (Decision 12) |
| `tests/incremental/test_driver.py` | Membership table by an existing pair; `where` on `prop__amount` |
| `tests/writers/test_csv.py`, `tests/writers/test_duckdb.py`, `tests/exporters/test_query_spec.py` | 7 `history` rows |
| `tests/exporters/test_notices.py` | `predicate-value-outside-domain` |
| `tests/exporters/test_base_relations.py` | `customer` / `order` |
| `tests/port_ledger.yaml` | 23 recipes ids, all `incremental`, `exporters`, `writers` ids removed |
| `src/fabulexa_forge/exporters/source/engine.py` (conditional) | Decision 21 fix, output identical |
| `tests/exporters/source/test_windowed_event_log.py` (conditional) | The fix's identical-output test |
| `docs/sprints/recipe-world-and-windowed-check/demos/phase_{1..4}_*.py` | Phase demos |

## Questions for control

**Q1. A contained fix that lowers the peak but leaves a window over 4 GiB.** Decision
21's "fixed" outcome says the re-measure shows every window under 4 GiB; it does not say
what happens to a contained, output-identical fix that roughly halves the peak but
leaves the last window at, say, 4.5 GiB. Options: (a) land it and also file the dated
performance item for the remainder; (b) do not land it and file the item for the whole
peak. Impact: (a) improves every later real-emit run at no output risk; (b) keeps
Decision 21's two outcomes exactly as written. Recommendation: (a). The phase proceeds
on (a) unless control rules otherwise before Phase 1 ends.

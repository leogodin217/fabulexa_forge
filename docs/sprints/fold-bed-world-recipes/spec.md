# Sprint: fold-bed-world-recipes

Doc 6 sprint 5, the last of the cut. Design: `docs/architecture/pending/corrupters-over-declared-types.md`
(cited as "the doc"), Decisions 19, 21, 22, 27 and § The corrupt-config skill; the cut
`docs/sprints/corrupters-over-declared-types-cut.md` (sprint 5's row, claims, ledger entries, gates).
Claims 37, 38, 39, 41, 42, 43, 55, 59 and 8 whole; 7, 33 and 44 in part (the cut's S5 share). The port
ledger's 16 corrupt-recipe entries. Carried in: sprint 3's refusal wording (P3-1) and
`bed-distort-overlap`; sprint 4's retired-names guard over `examples/` and its notice counter.

Probes run while planning (scratch worktree of `base-format-15` at eaf10c3, removed after):
- **Probe A, the bed world.** Decision 21's extension built exactly as the doc states passes C1–C20.
  Every test file that imports `build_recipe_emit` (cclsp: 26 files) plus `tests/recipes` ran on it:
  52 failed, 1,692 passed, 9.7 min. The 52 are all named in phase 3 below; nothing else moved.
- **Probe B, the recipes.** An agent wrote the 27 recipes over the extended world from Decision 22's
  table and ran `corrupt`, `validate`, `init --mode source` and the export of the proposal on each.
  All 27 inject the row's defects on the row's records, declare the row's impact union, and pass set
  equality with `validate`; every run exits 0. Two of the doc's sentences were wrong (doc fixes 2, 3).
  Configs and the full results: `~/.claude/handoffs/corrupters/s5-probe/` (`RESULTS.md`,
  `recipes/<name>/config.yaml`). Phase 4 starts from them.

## Purpose

The fold carries each records row once, so a duplicated record shows downstream as exactly its
copies' events, the same under every projection, and source's event log diffs each copy against
itself. The bed world gains a tracked number and a nurse rostered twice. The 27 corrupt recipes are
rewritten over it, each one a lesson: what breaks, how `validate` and `defects.json` show it, and
where a student sees it in an export. The corrupt-config skill teaches the version-2 vocabulary and
the notices. Control gets a self-tested kit for the real-emit check.

A student copies a recipe, runs `corrupt`, `validate` and an export, and finds in the recipe's
header the defect they should see, the checks it fails (or why none can), and the row of the export
where it shows.

## Scope

**Capabilities touched:**
- derivations: the row-state-events fold at row grain with the repeated-rows ordinal (Decision 19),
  `with_row_ordinal` (Decision 27)
- source: the event log's per-copy `LAG` and ordinal-ordered `id` (Decision 27)
- streaming, playback: call the fold with `with_row_ordinal=False` (event sets change only for a
  repeated `record_id`)
- corrupters: the reference refusal of the four value-operation gates (decision 9)
- recipes: the bed world's extensions (Decision 21); the 27 corrupt recipes (Decision 22)
- skill: `corrupt-config` rewritten (§ The corrupt-config skill)
- the real-emit kit for control (outside the repo)

**Not included:** typo'd reference ids (owner ruling: a later design); playback's own tie-break
among a record's copies (Doc 7's forward constraint); the real-emit check itself (control, after
this sprint); `examples/recipes/exclude-kinds-tables` naming a format-13 collection (control's list,
sprint 3 decision 10); the doc fold.

## Breaking Changes

- `build_row_state_events_sql` gains a required keyword `with_row_ordinal: bool`. Its callers are
  source's records arm (`True`), the streaming engine and playback (`False`), and tests. Internal.
- On a records table that repeats a `record_id` (only a corrupted bundle can), the fold yields
  n·(1 + U + D) events for the record under every projection (before: a count that depended on
  whether the projection read a current-value column). Streams, playback event surfaces and
  source's event log of such a bundle change; nothing changes on a conformant emit.
- The bed world gains `team.prop__headcount` and a second `t002` hold. The six base recipes'
  expectations gain the column; every `bed-*` corrupter golden is regenerated.
- The 27 corrupt recipes are rewritten over the bed world (configs, expectations, header comments).
- Four refusals that today read "matches no …-eligible column" for a column that is a reference now
  name the reference (decision 9). Every other refusal text is unchanged.

## Success Criteria

- [ ] On every conformant fixture emit the fold, the event log and every recipe export are
      byte-identical before and after the fold change (claim 37; the identity harness).
- [ ] A duplicated `t001` gives 2 `c` and 4 `u` events under four projections; `a002` duplicated
      gives 2 `d`; the event log gives 2 `create` and 4 `update` per copy pair, each copy diffed
      against itself, deterministic (claims 38, 39, 55).
- [ ] No full-content `row_number()` touches a non-repeated row (claim 59), with its mutant killed.
- [ ] Every published example export path the fold feeds peaks under 4 GiB on security-logs and
      nhs (decision 6's measurement).
- [ ] The extended bed world passes C1–C20 with 21 `history` rows and 3 team holders (claim 41);
      the outputs that change are exactly those named in phase 3 (claim 42).
- [ ] Each of the 27 recipes declares its stated lesson and passes set equality with `validate`
      (claims 7, 8, 43); each one's bundle exports through its source `init` proposal with exit 0.
- [ ] No corrupt-recipe entry in `tests/port_ledger.yaml` (184 → 168); `examples/` in the
      retired-names scan (claim 44).
- [ ] The kit's self-tests pass with every mutant killed (the cut's kit gate).

## Decisions

Each records the options, why the others lost, and what would change the call.

1. **Five phases: identity first, then the fold, then the bed world, then the recipes, then the
   kit.** The fold's identity proof must run on the unchanged bed world, or a difference could come
   from either cause; the recipes need both the fold (their export lessons read the event log of a
   duplicated record) and the extended world. Options: fold and bed world in one phase (lost: one
   diff with two causes, and one review reading the fold, source's log and 42 goldens); recipes
   before the fold (lost: three recipes' export lines would teach the squared count the fold
   removes). *Would change the call:* none.
2. **Claim 37's evidence is a committed golden test plus a sprint-local copy of sprint 4's identity
   harness.** `tests/derivations/test_fold_identity.py` captures, on phase 1's untouched `src`, the
   fold's ordered output for every kind of the bed world, the clean spanning fixture and
   `write_wide_fold_emit`, each under the two projections and change scopes the test names
   explicitly (the empty projection, and the property list as it stands at phase 1), so the bed
   world's new property in phase 3 does not move them. Phase 2 asserts `with_row_ordinal=False`
   equals each golden and `True` equals it plus a `row_ordinal` column of 1s (claim 59's second
   half). The harness (`demos/identity_harness.py`, copied with its baseline path and docstring
   changed) exports every non-corrupt recipe, each mode's `init` proposal over spanning and the
   three drips through the CLI; phase 1 captures, phase 2 compares (no expected difference),
   phase 3 compares with exactly the base recipes that output `records__team` expected to differ.
   The other suites' fixtures are covered by their own assertions (the doc's probe: 1,693 passed
   unchanged with the prototype). Options: the harness alone (lost: it leaves the sprint with its
   demos); a golden of every suite's every fixture (lost: dozens of builders for no case the three
   shared fixtures and the suites' own assertions do not already decide). *Would change the call:*
   a fixture builder outside the three that only a fold test reads.
3. **The fold is Decision 19 and Decision 27 as written.** Two-arm spine (`record_id` not in
   `GROUP BY record_id HAVING count(*) > 1` at ordinal 1, `UNION ALL` the repeated rows numbered by
   `row_number()` over their full content in sidecar column order, ascending, NULLS FIRST); the
   current-value join on `(record_id, ordinal)`; `row_ordinal` emitted only under
   `with_row_ordinal=True`; source's `LAG` partitioned by `(record_id, row_ordinal)` and its `id`
   order key's `_order_fields` slot filled with the ordinal on the records arm. Streaming keeps its
   repeat tail; playback inherits the tie (Doc 7). The probe measured the alternatives; nothing in
   the code contradicts them. *Would change the call:* the doc's own (Doc 7 needing a pairing).
4. **Claim 59 is decided by a DuckDB operator metric, with the every-row ordinal as the mutant.**
   On an emit with no repeated `record_id`, the profiled fold's `row_number` window operator reports
   cardinality 0; on the bed world with `t001` duplicated it reports 2. The mutant (number every
   row) makes the first n and is killed. This is RULES' "DuckDB-metric test on a fixture that fails
   before the fix": the peak ratio itself is real-emit evidence (decision 6), since both forms share
   the spine and a peak test on a synthetic emit cannot tell them apart. Options: a peak ratio
   between `with_row_ordinal` true and false (lost: equal under the mutant too). *Would change the
   call:* DuckDB's profile not naming the window's function (then the test reads the plan text).
5. **The fold-text goldens move twice, each named.** Phase 2 regenerates every
   `row_state_events__<kind>.sql` of the recipe and spanning worlds (the builder's text changes;
   the doc's probe: only these four tests move); phase 3 regenerates the recipe world's
   `row_state_events__team.sql` and `state_at__team.sql` (the new tracked property). Each
   regeneration is classified in its phase demo. *Would change the call:* none.
6. **The measurement: one run each of five commands, after phase 2's full gate, through
   `gate --exclusive`, compared with Doc 5's peaks.** The fold feeds streaming, playback and
   source's event log; the measured commands are the heaviest published use of each, with Doc 5's
   kit's generated configs (`~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit-runs/configs/`)
   and Doc 4's source drip config one-shot:

   | Run | Command | Doc 5 peak (THP madvise) |
   |---|---|---|
   | security-logs stream | `stream --sink file --fast`, `configs/security-logs/proposal.yaml` (every kind, every property), jsonl | 2.630 GiB |
   | nhs stream | the same over `configs/nhs/proposal.yaml` | 1.145 GiB |
   | security-logs source | one-shot `export` of `~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/security-logs-source-drip.yaml` | 2.563 GiB |
   | nhs source | `export` of `configs/nhs/source-init.yaml` | 1.346 GiB |
   | security-logs seek | Doc 5 item 7's `seek_check.py` over `state-changes-debezium.yaml` | 2.792 GiB |

   The bound: every peak under 4 GiB at the default four threads, THP recorded beside it. A peak
   above 1.2 times its Doc 5 figure is a finding diagnosed in phase 2 on a synthetic emit first, not
   re-run. Wall times are recorded for control (no Doc 5 wall survives; item 12 compares against the
   pre-sprint tree in control's check). The script, `fold_measure.sh` in the kit, is self-tested
   first (decision 13) on a synthetic emit with three mutants killed (the RSS read as bytes, the
   4 GiB bound compared the wrong way, the THP field dropped). Seek is included although the brief
   names fold and source paths: it is the highest Doc 5 peak and reads the fold. Options: item 12's
   two streams and `source.yaml` (lost: no Doc 5 figure to compare; control runs them after the
   sprint anyway); measuring before and after on the real emit (lost: doubles the exclusive runs,
   and identity is decided synthetically). *Would change the call:* a Doc 5 config that no longer
   loads on today's tree (`check_configs.py` fails); then that run takes the nearest loadable config,
   named.
7. **The bed world's change is Decision 21's, and phase 3 gates on the full `make check`.** The bed
   world is read by 26 test files across seven areas (the doc and the cut call it a shared surface).
   Options: gate on only the files that import it (lost: the cut's gate table names it; the saving
   is one 20-minute check). *Would change the call:* none.
8. **The recipes keep two files; the lesson is the config's header comment.** Every export recipe
   teaches in a header comment (`# Recipe: …`, the fixture world, the output); the corrupt recipes
   carry one-line operation comments and no lesson. Each `config.yaml` gains the same header, in
   four parts: **Teaches** (the defect in the bed world's story), **validate** (the checks that fail,
   or why none can), **defects.json** (class, count, the record and impact that carry the lesson),
   **In an export** (the command and the row where a student sees it, or that an unedited proposal
   hides it and the one edit that shows it). `expect.yaml` states the lesson as assertions:
   exact `defect_counts` and `impact_union`, and `contains_defects` naming the lesson's records
   (`location.record_id` or row keys) with their impacts. A new gate runs every recipe's corrupted
   bundle through its source `init` proposal and an export, exit 0 (the owner ruling that a
   corrupted bundle exports as well as it can; the synthetic side of real-emit item 6). Options: a
   README per recipe (lost: a second file per folder drifts from the config, and the 59 other
   recipes keep their lesson in the config); an `export:` assertion block per recipe (lost: a
   harness grammar for 27 different observations; the locator already pins the record, and the
   export line is run by the implementer and listed in the phase note). *Would change the call:* a
   workshop wanting rendered pages; then `docs/recipes/README.md` is generated from the headers.
9. **The reference refusal.** When a `target.columns` entry of `mutate_cells`, `duplicate_rows`
   (jitter or conflict mutation) or `insert_rows` (resample) matches no eligible column in any
   resolved table, and matches a reference column (`is_reference_column`: fixed, any-kind,
   engine-written, or a membership member id) of one, the refusal names it:

   `operation <i> (<operation>): columns entry '<entry>' names reference column '<table>.<column>'; a value operation never rewrites a reference id (dangle_reference or mispoint_reference breaks a reference, null_cells removes one)`

   `<table>.<column>` is the first reference match in resolved-table order, column order. An entry
   that matches no eligible column and no reference keeps its text exactly; so does an entry that
   matches an eligible column somewhere (a glob that also reaches a reference is accepted, the
   reference skipped, as today). Fixed and any-kind references get one text: the rule is one edge
   (sprint 3 decision 6). `duplicate_rows`' jitter path writes `operation[<i>]:` today; its new
   reference text uses `operation <i> (duplicate_rows):` like the other three. One helper builds it
   for the four gates. It teaches what to do instead. Options: keep the shared text (lost: P3-1,
   it never says "reference"); a per-gate text (lost: four copies drift, the cause of the payload
   gap sprint 3 fixed); teach it only in the skill (lost: the author meets the error, not the
   skill). *Would change the call:* the later typo'd-reference-ids design lifting the refusal for
   one operation; that operation then leaves the helper.
10. **`bed-distort-overlap` moves, named.** With `t002` held twice it injects one defect: hold 0's
    leave stretched to 2·DAY + 21 h, `overlapping_interval`, impact `none` (probe B). Its golden is
    regenerated in phase 3 with that expectation in the case's comment; `test_claim_17…` and
    `test_claim_56…`'s bed-world `overlap` parameter flips from "rewrites nothing" to "rewrites
    `membership__team__capacity__holders`". Claim 33's bed-world half is added beside the
    unit-test emit's.
11. **The recipe suite's emit becomes the bed world, built through the `recipe_emit_dir` fixture
    the other recipe suites use.** Sprint 3 decision 9 parked it on `history_series` until now.
12. **The skill is rewritten for authors, in the doc's six points, and corrected where it is wrong
    against the code.** Beyond § The corrupt-config skill: the operation table lists all twelve;
    the recipe pointers are the bed-world recipes and their lessons; "structural conformance
    survives" goes (owner ruling: corrupters break structural checks on purpose, declared; the
    self-check refuses only an undeclared failure); `beyond-c1-c12` goes; the fixture advice is
    the bed world for every operation; the reference refusal and what to use instead; the zero-unit
    run (a `where` that selects nothing exits 0 with an empty manifest; probe B met it) in
    run-iterate. *Would change the call:* none.
13. **The kit: scripts self-tested on forge's own fixtures, real configs load-checked against the
    real sidecars.** A synthetic emit with security-logs' and nhs' exact declarations would need a
    generator for every lifecycle, capacity and engine kind they use. Instead each script's
    self-test runs on the conformance spanning fixture and the bed world (which carry engine kinds,
    lifecycles, holders, waiters and an any-kind subject), each real config has a self-test twin
    with the same operations on spanning names, and `check_configs.py` loads and validates every
    real config against the real `base.json` (no row read) before control's first run. Every
    script kills at least one mutant. Options: a hand-built synthetic security-logs emit (sprint
    1's choice for one table pair; lost at this breadth); subsampling the real emit (lost: real
    data first, against RULES § Evidence). *Would change the call:* a script whose real input
    shape spanning lacks; it then gets a `write_emit` emit of its own.
14. **The notice counter is self-tested against sprint 4's marked bundles.** It reads a run's
    stderr and the config, and asserts one `column-absent-from-corrupted-bundle` line per named
    vanished column per site, with the base `rename` entry for the renamed column among them
    (item 11). Its self-test runs on `tests/exporters/_corrupted_bundles.py`'s bed-world bundles
    with the configs `tests/test_cli_corrupted_bundle.py` uses; the mutant drops one expected
    site.

## Contracts

### `derivations/row_state_events.py`

```python
def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
    with_row_ordinal: bool,
) -> str:
    """Build the canonical row-state-events SELECT for one kind.

    (Existing text kept; the spine and the after-image paragraphs change as follows.)

    The fold's unit is a records row, not a record_id (Decision 19). Each records row
    of the kind on `fork_path` yields one 'c' at its created_sim_time, one 'u' at
    each distinct later change instant of its record's `change_scope` history-tracked
    subset, and one 'd' at its deactivated_at when non-NULL. Its current-value
    after-image columns and presentation_id come from its own row; its tracked
    after-image columns from its record's history, as before. A record with n rows
    yields n·(1 + U + D) events under every `properties`.

    Rows are told apart by a per-record row ordinal computed only where a record_id
    repeats: a row whose record_id is unique on the branch takes ordinal 1 with no
    sort; the rows of a repeated record_id are numbered by row_number() over their
    full content in sidecar column order, ascending, NULLS FIRST. Identical copies
    tie and are interchangeable. The current-value join matches (record_id, ordinal);
    no join fans an event out over a record's other rows. On a conformant emit the
    output is byte-identical to the fold before this change.

    Args:
        (existing args unchanged)
        with_row_ordinal: True appends one last column, `row_ordinal` (BIGINT; 1 on
            every row of a conformant emit), for a caller that pairs a record's
            consecutive events per copy (source's event log). False leaves the
            columns fold_row_column_names names. Required: every caller states it.

    Returns:
        A complete SELECT producing fold_row_column_names' columns, plus
        `row_ordinal` last under `with_row_ordinal`; under `ordered`, ordered by
        (event_sim_time, event_class, record_id).

    Raises:
        (unchanged)
    """
```

### `exporters/source/events.py`

The records arm (`_records_arm_sql` or its successor; name unchanged) calls the fold with
`with_row_ordinal=True`. Its old-value `LAG` partitions by `("record_id", "row_ordinal")`, so each
copy's update diffs against that copy's previous event; its `_order_fields` slot carries the
ordinal, so a record's copies number in ordinal order. Its docstring's "the fold emits at most one
event per (record_id, event_sim_time, event_class)" becomes the per-copy statement. Membership
arms are unchanged.

### `exporters/streaming/engine.py`, `playback/events.py`

Each fold call passes `with_row_ordinal=False`; no other change.

### `corrupters/validate.py`

```python
def _unmatched_entry_error(
    entry: str,
    operation_label: str,
    eligible_label: str,
    resolved_specs: "Sequence[TableSpec]",
) -> CorruptValidationError:
    """The refusal for a `target.columns` entry no resolved table's eligible
    columns match (decision 9).

    Args:
        entry: The unmatched `target.columns` entry (exact name or pattern).
        operation_label: The refusal's prefix, `operation <i> (<operation>)`.
        eligible_label: The class's existing wording, e.g. "typo-eligible",
            "eligible", "insert-eligible".
        resolved_specs: The operation's resolved tables' current TableSpecs, in
            resolution order.

    Returns:
        When `entry` matches a reference column (`is_reference_column`) of a
        resolved table: the error naming the first such '<table>.<column>' and
        saying a value operation never rewrites a reference id, with
        dangle_reference / mispoint_reference / null_cells as what to use.
        Otherwise the class's existing text, unchanged.
    """
```

Called by `_check_mutable_columns`, `_check_conflict_mutable_columns`,
`_check_phantom_resample_columns`, and `_check_column_entries_match` for `duplicate_rows` jitter
only (`null_cells`, `dangle_reference` and `mispoint_reference` keep their path and text).

## Phases

Gate minutes are probe or sprint-4 figures; each phase note records its own. Area suites run in
shuffled order (pytest-randomly's default); never `-p no:randomly`, not even while debugging.

### Phase 1: The identity baseline

**Delivers:** Claim 37's evidence captured on untouched `src` (decision 2). No `src` change.
**Demo:** captures the harness baseline, then runs the fold-identity test and `compare`, both equal.
**Contracts:** none.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Create | `tests/derivations/test_fold_identity.py` |
| Create | `docs/sprints/fold-bed-world-recipes/demos/identity_harness.py` |
| Create | `docs/sprints/fold-bed-world-recipes/demos/identity_baseline.json` |
| Create | `docs/sprints/fold-bed-world-recipes/demos/phase_1_identity_baseline.py` |

Golden files land under `tests/derivations/golden/fold_identity/` (created by the capture; the
test's regeneration follows `test_fold_sql_golden.py`'s mechanism).

**Tests:**
- `test_fold_output_matches_golden[<fixture>-<kind>-<projection>]`: every kind of the bed world,
  the clean spanning fixture (`write_spanning`) and `write_wide_fold_emit`; projections: `[]`
  and the kind's property list written out in the test (not read from the sidecar); change scope
  each kind's full tracked list, written out likewise; `ordered=True`; canonical rows (one JSON
  array per row) compared with the golden.
- The harness: `capture` on untouched `src`, then `compare` equal (two runs, deterministic).

**Gate:** `uv run pytest tests/derivations -q` (~1 min) and pre-commit. No shared surface.

### Phase 2: The fold at row grain and the per-copy event log

**Delivers:** Decisions 19 and 27 (decision 3); claims 37, 38, 39, 55, 59; the measurement
(decision 6).
**Demo:** the duplicated, conflicting and deactivated bed worlds' event counts under four
projections; source's log for `t001` exact and typo'd; the cardinality of the ordinal window on a
clean and a duplicated emit; then the harness `compare` (all equal) and the fold-identity test.
**Contracts:** `build_row_state_events_sql`; source's records arm; the two `False` call sites.
**Steps:** `source → author (1 group, 4 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/derivations/test_fold_sql_golden.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/derivations/test_fold_identity.py` |
| Modify | `docs/sprints/bounded-stream-engine/demos/phase_2_batched_reads.py` |
| Create | `tests/derivations/test_fold_row_grain.py` |
| Create | `tests/exporters/source/test_event_log_copies.py` |
| Create | `tests/exporters/streaming/test_duplicated_record_events.py` |
| Create | `docs/sprints/fold-bed-world-recipes/demos/phase_2_fold_row_grain.py` |

Fold-text goldens under `tests/derivations/golden/fold_sql/` are regenerated (decision 5). The kit
files `lib.sh`, `fold_measure.sh` and `selftest_fold.sh` (+ their synthetic builder) are created
under `~/.claude/handoffs/corrupters/real-emit/` (outside the repo; decision 6).

**Tests:**
- *Source step:* every existing caller passes `with_row_ordinal` (tests: `False`, as the
  production streaming callers; `measure_fold_peak` takes it as a parameter).
- `test_fold_identity.py`: `with_row_ordinal=False` equals every golden; `True` equals it plus
  `row_ordinal` all 1 (claims 37, 59 second half).
- `test_fold_row_grain.py`, on the bed world duplicated by `corrupt_emit` (`duplicate_rows`, `where:
  {record_id: t001}`, exact; and with a `typo` mutation on `prop__name`):
  - claim 38: `t001` gives 2 `c` and 4 `u` under `[name]`, `[]`, `[status, shift]` and
    `[name, status]`, change scope `[status, shift]`; exact and typo'd alike; `a002` duplicated
    gives 2 `d` events (and 2 `c`);
  - claim 39: on the typo'd copy every event's `name` after-image is its own row's value (one
    copy's events read `Alpha`, the other's the typo);
  - claim 59: profiled on one thread, the `row_number` window operator's cardinality is 0 on the
    clean bed world and on a 2,000-record `write_wide_fold_emit`, and 2 on the `t001` copy; a
    mutant numbering every row is killed (run once, reported in the phase note);
  - repeat runs give identical rows (determinism).
- `test_event_log_copies.py` (source, `team` log over `[status, shift]`): exact copy 2 `create`,
  4 `update`; typo'd copy 2 `create`, 4 `update`, no `update` whose `changes` holds only `name`,
  each copy's `changes` its own `status` and `shift` (claims 38, 55); the two copies' rows number
  in ordinal order; two runs byte-identical (claim 55); the clean world's log unchanged.
- `test_duplicated_record_events.py`: a `team` stream of the typo'd copy orders the two copies'
  tied events by the after-image tail (claim 39); counts as claim 38 under `properties: [name]`
  and `[]`.
- Fold-text goldens regenerated; every other existing test unchanged.
- Measurement: `selftest_fold.sh` (`SELFTEST OK`, three mutants killed), then the five runs.

**Gate:** areas `uv run pytest tests/derivations tests/exporters/streaming tests/exporters/source
tests/playback tests/test_cli_stream.py -q` (~3 min), then `~/.claude/handoffs/control2/gate make
check` (~20 min; the fold and source's event log are shared surfaces). Then the five measured runs,
one at a time, each through `gate --exclusive` (~15 min including the self-test).

**Review read set:** the four `src` files in full (4,676 lines: `streaming/engine.py` 2,521 is
one changed call; read in full all the same); the three new test files in full;
`test_row_state_events.py` (1,772 lines) as its diff hunks plus every function they touch, said so.

### Phase 3: The bed world's extensions

**Delivers:** Decision 21; claims 41, 42, 33 (bed-world half); `bed-distort-overlap` moved
(decision 10).
**Demo:** builds the extended world and prints its `validate` report, 21 `history` rows and 3
team holders; runs the harness `compare` with only the base recipes over `records__team` expected
to differ and shows each difference is the `prop__headcount` column; classifies every regenerated
`bed-*` golden's diff by cause (the new column, the three history rows, the split hold, or a draw
over a population they changed) and fails on any other.
**Contracts:** none.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/recipes/_recipe_fixture.py` |
| Modify | `tests/recipes/test_recipe_conformance.py` |
| Modify | `examples/recipes/base/base-current-state/expect.yaml` |
| Modify | `examples/recipes/base/base-exclude-kind/expect.yaml` |
| Modify | `examples/recipes/base/base-rename-descriptions/expect.yaml` |
| Modify | `examples/recipes/base/base-rename-table/expect.yaml` |
| Modify | `examples/recipes/base/base-render-election/expect.yaml` |
| Modify | `examples/recipes/base/base-slice-at/expect.yaml` |
| Modify | `tests/corrupters/_golden_cases.py` |
| Modify | `tests/corrupters/test_agreement.py` |
| Modify | `tests/corrupters/operations/test_distort_intervals.py` |
| Modify | `docs/sprints/fold-bed-world-recipes/demos/identity_baseline.json` |
| Create | `docs/sprints/fold-bed-world-recipes/demos/phase_3_bed_world.py` |

Regenerated: the 42 `tests/corrupters/golden/bed-*` cases; the recipe world's
`row_state_events__team.sql` and `state_at__team.sql`.

**Tests (probe A's 52, each named):**
- `_recipe_fixture.py`: `team.prop__headcount` (BIGINT, tracked, after `prop__team_type`; `t001`
  4 at 1·DAY and 6 at 2·DAY, records 6; `t002` 3 at 2·DAY, records 3); `t002`'s hold split into
  `[2·DAY, 2·DAY + 12 h)` at `join_index` 0 and `[2·DAY + 18 h, 3·DAY)` at 1; docstring restated.
- `test_recipe_conformance.py`: claim 41 (C1–C20 pass; `history` 21 rows; team holders 3).
- The six base recipes: `records__team` gains `prop__headcount` after `prop__team_type` (6 and 3;
  `base-slice-at` its own slice's values).
- The 42 `bed-*` goldens regenerated with `FORGE_REGENERATE_GOLDENS=1` for those cases only;
  `bed-distort-overlap`'s case comment states its one defect (decision 10).
- `test_agreement.py::test_claim_56…` and `test_distort_intervals.py::test_claim_17…`: the
  bed-world `overlap` parameter now rewrites the team holders table; `test_distort_intervals.py`
  gains `test_claim_33_bed_world_t002_held_twice_forms_one_timeline_and_one_overlap_pair`.
- The two fold-text goldens regenerated; the fold-identity goldens unchanged (decision 2).
- Every other test unchanged (probe A). The doc's claim that source's windowed event-log test and
  the stream engine's bounded-read tests change is wrong; they pass unchanged (doc fix 1).

**Gate:** areas: the 26 files probe A ran plus `tests/recipes` (~10 min), then
`~/.claude/handoffs/control2/gate make check` (~20 min; decision 7).

**Review read set:** `_recipe_fixture.py` in full; the test diffs; the six expect files; the
demo's golden classification output in place of the 42 golden dirs (said so).

### Phase 4: The 27 recipes, the refusal and the skill

**Delivers:** Decision 22 with this spec's lessons; claims 7, 8, 43, 44 (recipes part); decisions
8, 9, 11, 12; the retired-names guard over `examples/`; the ledger 184 → 168.
**Demo:** runs every recipe (corrupt, validate, the source proposal export), prints each one's
header **Teaches** line, its declared classes and impacts and `validate`'s failing set; prints the
four reference refusals and an unchanged non-reference refusal.
**Contracts:** `_unmatched_entry_error`.
**Steps:** `source → author (recipes, 54 files) → author (tests and skill, 5 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/corrupters/validate.py` |
| Modify | `examples/recipes/corrupt/<each of the 27>/config.yaml` |
| Modify | `examples/recipes/corrupt/<each of the 27>/expect.yaml` |
| Modify | `tests/recipes/test_corrupt_recipes.py` |
| Modify | `tests/corrupters/test_validate_config.py` |
| Modify | `tests/test_retired_format13_names.py` |
| Modify | `tests/port_ledger.yaml` |
| Modify | `.claude/skills/corrupt-config/SKILL.md` |
| Create | `docs/sprints/fold-bed-world-recipes/demos/phase_4_recipes.py` |

(The 27 folders are the ones listed in the lessons table below; each row is two Modify rows.)

**Recipe lessons.** Every line is probe B's run on the extended world; counts and impacts are the
oracles', each matching Decision 22's row. "In an export" is the source `init` proposal exported
unedited unless it says otherwise. Each header is written from its line; the phase note lists, per
recipe, the export command run and the value seen.

| Recipe | Teaches | validate fails | defects.json | In an export |
|---|---|---|---|---|
| `category-null-cells` | a class selector pools every records table; tables without `prop__name` add nothing | nothing (untracked names) | `missing_value` 7, `none` (d001, p001, p002, s001, s002, t001, t002) | `doctor.csv`, `patient.csv`, `staff.csv`, `team.csv` `name` empty; `versions.csv` creates lack `name` |
| `entity-scoped-placement` | defects concentrate on one record | nothing | `missing_value` 2, `none`, both on one patient | `patient.csv` one row's `name` and `dob` empty, the other intact |
| `mnar-correlated-nulls` | missing-not-at-random: the discharged patient is the likelier loss | nothing | `missing_value` 1 on p001, `none` | `patient.csv` id 0 `name` empty |
| `mutate-typo-mnar-placement` | a correlated typo no check can see | nothing | `typo_value` 1 on p001, `none` | `patient.csv` id 0 `name` `Ailce` |
| `mutate-string-dirt` | the same dirt is invisible on free text and caught twice on a tracked closed-domain column | C6, C16 | `whitespace_pad` 3: p001/p002 `status` C6+C16, d001 `name` `none` | `patient.csv` `status` with a trailing space; `doctor.csv` `name` with a leading one |
| `mutate-sentinel-and-case` | case dirt in a record; a sentinel hiding in an engine-written collection | nothing | `case_drift` 1 (d001), `sentinel_value` 1 (b001's holder claim), `none` | `doctor.csv` `DR. CARTER`; the claim shows once the proposal's `membership__bed__capacity__holders` junction is uncommented |
| `mutate-out-of-domain` | closed domains on author and engine columns; the tracked one also fails the round-trip | C6, C16 | `out_of_domain_value` 4 | `patient.csv` `status` `dsicharged`; `serves` shows once `engine__queue` is uncommented |
| `mutate-numeric-scale` | a unit error on a tracked number, caught because the history disagrees | C6 | `scaled_value` 2 (t001, t002) | `team.csv` `headcount` 6000 and 3000 while `versions.csv` says 4 → 6 |
| `duplicate-rows-near-duplicate` | a near-duplicate whose jittered count disagrees with its history | C6 | `near_duplicate_row` 1 (t001) | `team.csv` a second id-0 row (`headcount` 11); the event log carries both copies' events, each diffed against itself (phase 2) |
| `schema-drift-retype-and-drop` | a retype changes how values encode; a dropped tracked column orphans its history | C6, C11 | `column_retype` 1 C6, `column_drop` 1 C11 | `team.csv` `headcount` `6.0`; `patient.csv` has no `status`, and patient leaves the event log (no tracked property left) |
| `drift-and-duplicates` | the two defects `validate` cannot see: a duplicate breaks the one-row rule (R4), an untracked rename breaks nothing | nothing | `duplicate_row` 1 (p002) `contract-only`, `column_rename` 1 `none` | `patient.csv` header `full_name`; id 1 twice; its copies' events twice |
| `split-brain-duplicates` | two rows for one pinned id | C9 | `conflicting_duplicate_row` 1 (p001), C9 | `patient.csv` two id-0 rows, `Alice` and the typo; each copy's own events (phase 2: no phantom name flips) |
| `phantom-ghost-records` | a ghost that passes every check and rule; only the answer key knows | nothing | `phantom_row` 1 on `records__staff` (`none`) | `staff.csv` id 2 `Owen Reed, nurse`, a name borrowed from s002 |
| `hard-deleted-parents` | what a hard delete trips in format 15; why C9 stays silent on a deleted pin | C6, C10, C17 | `deleted_row` 2 (d001 C17; p001 C6, C10) | `doctor.csv` empty; `patient.csv` only Bob, `doctor_id` blanked with no notice |
| `null-and-dangle` | a missing name breaks nothing; a dangling waiter fails membership integrity | C10 | `missing_value` 2 `none`; `dangling_reference` 2 C10 | `patient.csv` `name` empty; the waiters show once the waiters junction is uncommented |
| `half-null-pair` | a half-present member pair | C7 | `missing_value` 1 (b001's holder `member__subject__id`) C7 | shows once the bed holders junction is uncommented |
| `mispoint-reference` | a waiter pointing at the wrong patient, invisible to `validate` | nothing | `mispointed_reference` 1 (q002 `join_index` 1 → p001), `none` | shows once the waiters junction is uncommented |
| `point-in-time-dangle` | a reference that resolves now but did not exist when written | nothing | `point_in_time_dangling_reference` 1 (q002 `join_index` 0 → p002, created at 2·DAY), `none` | shows once the waiters junction is uncommented |
| `target-glob-and-record-kind` | `record_kind` pools a kind's records and collections; an engine-written reference is a target; a glob reaches every type's holders | C6, C10, C17 | `dangling_reference` 3, `missing_value` 4 | `bed.csv` id 0 `capacity__queue` blanked, no notice |
| `interval-overlap-and-gap` | a nurse double-booked across her break; a coverage gap; neither visible to `validate` | nothing | `overlapping_interval` 1, `interval_gap` 1 (t002 holds 0 and 1, both now ending 2·DAY + 21 h), `none` | shows once the team holders junction is uncommented |
| `inverted-intervals` | a stay that ends before it begins | C10 | `inverted_interval` 1 (b001's stay) | shows once the bed holders junction is uncommented |
| `event-outage-window` | a CDC outage: one loss invisible, one caught by the round-trip, two only by the series census | C6, C13 | `dropped_event` 4: p001 `none`, t001 C6, p002 and t002 C13 | `versions.csv`: p002's create has no `status`; t001's 2024-01-03 update carries only `headcount` |
| `frozen-status-series` | a stuck feed: the record moved on, its history did not | C6 | `frozen_series_event` 2: the 3·DAY anchor C6, the 2·DAY row `none` | `patient.csv` `discharged` with `updated_at` 2024-01-02; no p001 updates in `versions.csv` |
| `mutate-history-value` | a history value that no longer matches its record | C6 | `case_drift` 1 (p001 `status` at 3·DAY) | `versions.csv` `["active","DISCHARGED"]` beside `patient.csv` `discharged` |
| `mutate-resample` | a plausible wrong value drawn from the column: caught on an anchor, a contract break when it repeats a neighbour, invisible elsewhere | C6 | `resampled_value` 7 (seed 11): C6 on the four series' anchors (p001@3·DAY, p002, t001, t002 @2·DAY); `contract-only` p001@1·DAY and @2·DAY (R2 repeat); `none` t001@1·DAY | p001's create reads `discharged` at 2024-01-02 and its 2024-01-03 update is gone |
| `shift-sim-time-swap` | reordered events: the latest value is now the wrong one | C6 | `reordered_event` 2 (the swapped pair), C6 | `versions.csv` 2024-01-04 `["discharged","active"]` |
| `clock-skew-and-collisions` | two clock defects `validate` cannot see: an event after the slice end (R3), two changes at one instant C6's tie-break hides (R1) | nothing (C13 passes on the collide) | `shifted_event_time` 1, `tick_collision` 1, `contract-only` | `versions.csv` a p001 update dated 2024-01-05, after the slice; t001's `day → night` update gone while `team.csv` says `night` |

Pinned refinements of Decision 22's lines (doc fix 3): counts `mutate-string-dirt` 3,
`mutate-out-of-domain` 4, `mutate-numeric-scale` 2, `shift-sim-time-swap` 2; `mutate-resample`'s
seed and per-defect impacts as above (its pool is `history.value` across kinds; the seed is pinned
because another can give a patient a team status, which no check reads); `point-in-time-dangle`
has no `where` (doc fix 2). The duplicate recipes' export lines depend on phase 2 and are checked
after it.

**Tests:**
- *Source step:* `_unmatched_entry_error` and its four callers (decision 9); the demo.
- *Recipes step:* the 27 configs from probe B (`~/.claude/handoffs/corrupters/s5-probe/recipes/`),
  each with its four-part header; each `expect.yaml` per the table (exact `defect_counts` and
  `impact_union`; `contains_defects` naming the lesson's records with their impacts); every
  `oncall` and `records__actor` gone.
- *Tests step:* `test_corrupt_recipes.py`: the emit fixture becomes `recipe_emit_dir` (decision
  11); gate 5 `test_corrupt_recipe_exports_through_source_proposal[<recipe>]` (decision 8); the
  module docstring restated. The 16 ledgered recipe tests run with `--runxfail` first, then leave
  `tests/port_ledger.yaml` (184 → 168; `recipes:` keeps only the four `test_demo_presets`
  entries). `test_validate_config.py`: the reference cases (around line 1919 and
  `test_claim_26_any_kind_reference_is_refused_as_a_fixed_reference_is`) assert the new text for
  each of the four gates, fixed and any-kind references, and an engine-written one
  (`records__bed.prop__capacity__queue`); a non-reference unmatched entry keeps its old text; a
  glob reaching both a payload and a reference column is still accepted.
  `test_retired_format13_names.py`: `_SCANNED_TREES` gains `examples`; docstring restated.
  `SKILL.md` per decision 12.

**Gate:** `uv run pytest tests/corrupters tests/recipes tests/test_cli_corrupt.py
tests/integration/test_corrupt_source.py tests/test_retired_format13_names.py -q` (~11 min:
the corrupter floor ~9.7, recipes ~1). No shared surface.

**Review read set:** `validate.py` in full; `test_corrupt_recipes.py` in full;
`test_validate_config.py` (~2,000 lines) as hunks plus touched functions, said so; every recipe's
`config.yaml` and `expect.yaml` (54 short files); `SKILL.md` in full.

### Phase 5: The real-emit kit

**Delivers:** the cut's § What sprint 5 leaves for the real-emit check; decisions 13, 14.
**Demo:** runs the kit's self-test (`selftest.sh`), prints each script's verdict and each killed
mutant, and the load check of every real config against the two real sidecars (no rows read).
**Contracts:** none (outside `src`).
**Steps:** none (single implementer; every file but the demo is outside the repo).

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/fold-bed-world-recipes/demos/phase_5_kit.py` |

**The kit**, under `~/.claude/handoffs/corrupters/real-emit/` (phase 2 left `lib.sh`,
`fold_measure.sh`, `selftest_fold.sh`):

| File | What | Item |
|---|---|---|
| `configs/security-logs/corrupt.yaml` | Decision 24's security-logs row at about 1 %, with the probe's adjustments (a `duplicate_rows` of one pinned host by `where` on its `record_id`; `overlap` here only) | 1–5, 8–10 |
| `configs/security-logs/corrupt-structural.yaml` | rename `records__host.prop__state__dispatch`, drop `prop__entered__dispatch`, drop the author column the earlier security-logs dimensional or source config names (the kit names which) | 11 |
| `configs/nhs/corrupt.yaml` | Decision 24's nhs row | 1–5, 8–10 |
| `configs/earlier/` | the earlier docs' security-logs dimensional, source, streaming and base configs items 6, 11, 12 run, copied and named from their kits | 6, 11, 12 |
| `configs/selftest/` | each real config's twin: the same operations on the spanning fixture's names | self-test |
| `check_configs.py <emit> <yaml>...` | corrupt configs: `load_corrupt_config` + `validate_corrupt_config` against the sidecar; export configs: load and resolve; no rows read | before 1 |
| `declared_vs_failing.py <out>` | declared codes vs `validate`'s failing set; equality, differences listed | 1, 2 |
| `contract_rules.py <source> <out>` | R1–R8 from the contract's text in its own SQL, never importing forge's oracle: every `contract-only` defect breaks its rule, every `none` defect none | 3 |
| `repeat_identity.sh` | two runs; `measure/compare.py` on the pair | 4 |
| `census_check.py <out>` | `row_census` equals the written row and series counts | 5 |
| `event_counter.py <clean> <out> <stream out>...` | per duplicated host n·(1 + U + D) events, every other host the clean count, under `[name]` and `[]` | 7 |
| `op_coverage.py <defects.json>...` | each of the twelve operations injected ≥ 1 defect; the four target classes reached | 10 |
| `notice_counter.py <config> <stderr> <bundle>` | one `column-absent-from-corrupted-bundle` line per named vanished column per site; the base `rename` entry among them; one `forge_corruption` entry equal to `defects.json`'s fingerprint | 11 |
| `selftest.sh` | every script above on spanning or the bed world, each with a mutant killed: `contract_rules` without R3 (clock-skew's `contract-only` left unexplained); `census_check` off by one; `event_counter` without the D term (`a002`); `notice_counter` missing one site (sprint 4's bundles, decision 14); `op_coverage` with one operation removed; `declared_vs_failing` ignoring one code; `repeat_identity` on a pair differing in one row | all |
| `COMMANDS.md` | in the form of Doc 5's: setup, the pre-sprint-5 tree for item 12 (commit eaf10c3, a detached worktree), each item's commands, through `gate --exclusive`, with `measure/` reused for items 8 and 9 | all |

**Tests:** the self-test prints `SELFTEST OK` with every mutant killed; `check_configs.py`
passes on both real sidecars.

**Gate:** `~/.claude/handoffs/control2/gate --exclusive timeout 3600
~/.claude/handoffs/corrupters/real-emit/selftest.sh` (~15 min, mostly gate waits; the reason for
the longer timeout goes in the status file first), and the `check_configs.py` load checks. No
repo test changes.

**Review read set:** every kit script in full and `COMMANDS.md`.

### Sprint end

`~/.claude/handoffs/control2/gate make check` once, on the final committed tree (~20 min): the
port-ledger check and the acceptance gate. The ledger reads 168. Anything it catches that a phase
gate missed is reported. No CI (sprint branches get none); control runs the Kafka rig at accept.

## Gates and agent rules (RULES v2; every agent prompt carries these)

- Phase gates run their area suites in shuffled order, never `-p no:randomly`, not even while
  debugging; each phase note names the suites and their minutes. Phases 2 and 3 change shared
  surfaces and take the full `gate make check` after their areas.
- Phase reviews list each file of the diff they read and cite each claim's deciding test by file
  and line. Source files are read in full; a test file over about 500 lines may be read as its
  diff hunks plus every function they touch, and the review says so. An approval that does
  neither is re-run.
- Single tests and one-off scripts run under `timeout 300`; a longer bound needs its reason in
  the status file before the run. A background gate reports pytest's or make's own exit code,
  never a trailing `tee`'s; read pytest's summary line before any commit.
- Real-emit runs and peak measurements: `~/.claude/handoffs/control2/gate --exclusive`, one at a
  time, THP (`cat /sys/kernel/mm/transparent_hugepage/enabled`) recorded beside each figure; each
  runs once, after its synthetic self-test with a killed mutant. The real emits are read only.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and proves it
  with `cmp`.
- rm only literal paths, or `"${VAR:?}"` of a variable set in the same command, never chained
  after another command, never a command substitution or a path read from a file.
- Never write a bare base-format version literal in a test or source file.
- Report the port-ledger count per commit, read from `tests/port_ledger.yaml`. A ledgered test that
  starts passing is read, removed and named.
- Every change an author or consumer reads goes as a note in
  `~/.claude/handoffs/corrupters/for-fold/fold-bed-world-recipes.md`, each phase confirming its
  section.

## Doc fixes (made in place in the pending doc at plan time)

1. Decision 21's "What changes" table: source's windowed event-log test and the stream engine's
   bounded-read tests pass unchanged on the extended world (probe A); the rows that do change are
   added: the 42 `bed-*` corrupter goldens (a fixture cause), claims 17 and 56's bed-world
   `overlap` parameter, and `bed-distort-overlap` (0 → 1 defect).
2. Decision 22, `point-in-time-dangle`: "the same" without the `where` (with it, the constraint
   selects nothing and the run declares no defect).
3. Decision 22, `mispoint-reference`: without the `where`, rate 1.0 also rewrites `join_index` 0
   to name p002 before p002 exists, which the manifest declares `mispointed_reference`; only
   `constraint: created_after_reference` gives `point_in_time_dangling_reference`. Pinned counts
   and `mutate-resample`'s pinned set added after the table.

## What Doesn't Change

- Streaming's conditional repeat tail and its `ORDER BY`; playback's order (Doc 7's tie-break).
- `fold_row_column_names` and every consumer's column list under `with_row_ordinal=False`.
- Source tables, base and dimensional outputs of a duplicated record (n rows verbatim; the
  `elected-key-duplicate` notice; dimensional versions per row), unchanged by this doc.
- The membership arms of source's event log.
- Every refusal text but the four reference cases of decision 9; `null_cells`',
  `dangle_reference`'s and `mispoint_reference`'s eligibility and texts; `schema_drift`'s
  reference refusal.
- Every non-corrupt recipe expectation but the six base recipes (claim 42).
- The `history_series` fixture and its 72 goldens; the spanning fixtures and their goldens.
- The ledger's playback (163), `datasets` (1) and `test_demo_presets` (4) entries.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/derivations/row_state_events.py` | row-grain fold, repeated-rows ordinal, `with_row_ordinal` |
| `src/fabulexa_forge/exporters/source/events.py` | per-copy `LAG`, ordinal in the `id` order |
| `src/fabulexa_forge/exporters/streaming/engine.py` | `with_row_ordinal=False` |
| `src/fabulexa_forge/playback/events.py` | `with_row_ordinal=False` |
| `src/fabulexa_forge/corrupters/validate.py` | `_unmatched_entry_error`, the reference refusal |
| `tests/derivations/test_fold_identity.py` | claim 37 goldens (new) |
| `tests/derivations/test_fold_row_grain.py` | claims 38, 39, 59 (new) |
| `tests/exporters/source/test_event_log_copies.py` | claims 38, 55 (new) |
| `tests/exporters/streaming/test_duplicated_record_events.py` | claims 38, 39 (new) |
| `tests/derivations/{_fold_emits,test_any_kind_pair,test_as_of_rule,test_fold_sql_golden,test_row_state_events}.py` | `with_row_ordinal` at every call |
| `tests/recipes/_recipe_fixture.py` | Decision 21 |
| `tests/recipes/test_recipe_conformance.py` | claim 41 |
| `tests/recipes/test_corrupt_recipes.py` | bed world emit; export gate |
| `tests/corrupters/{_golden_cases,test_agreement}.py`, `tests/corrupters/operations/test_distort_intervals.py` | bed-world overlap; claim 33 bed half |
| `tests/corrupters/test_validate_config.py` | reference refusal texts |
| `tests/test_retired_format13_names.py` | `examples/` scanned |
| `tests/port_ledger.yaml` | 16 recipe entries removed |
| `examples/recipes/base/*/expect.yaml` (6) | `prop__headcount` |
| `examples/recipes/corrupt/*/{config,expect}.yaml` (27 × 2) | rewritten over the bed world |
| `.claude/skills/corrupt-config/SKILL.md` | rewritten |
| `docs/sprints/bounded-stream-engine/demos/phase_2_batched_reads.py` | `with_row_ordinal=False` |
| `docs/sprints/fold-bed-world-recipes/demos/*` | harness, baseline, five phase demos |

## Estimate

Phase 1 0.5 h; phase 2 1.5 h (with the measurement); phase 3 0.75 h; phase 4 1.5 h; phase 5
1.25 h; sprint end 0.4 h. About 5.75 h, against the cut's 4.5: the cut did not price the kit's
eight scripts and their mutants, nor a lesson per recipe. The probes front-loaded phase 4's
configs and phase 3's named changes, so the gates should pass first time. Gate time: three full
`make check`s (~60 min) and about 30 min of exclusive runs.

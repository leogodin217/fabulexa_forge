---
name: corrupt-config
description: Author or edit a Fabulexa CorruptConfig YAML — start from the bed-world corrupt recipe whose lesson matches the defect you want, look up only the operation/grammar types you change in the models via cclsp, then run-iterate against an emit until fabulexa-forge corrupt exits 0 AND defects.json declares exactly the defects and impacts you intended. Use when writing or modifying a corrupter config (any of the thirteen operations: null_cells, mutate_cells, duplicate_rows, delete_rows, insert_rows, schema_drift, dangle_reference, mispoint_reference, mistype_reference, drop_events, freeze_series, shift_sim_time, distort_intervals).
argument-hint: [what defect the corruption should inject]
---

# Corrupt-Config Authoring

Produce or edit a `CorruptConfig` YAML that loads, runs, and **declares the defect you
meant to inject**. `fabulexa-forge corrupt` exiting 0 is necessary but not sufficient;
see § Run-iterate.

The author writes YAML, never Python. Everything below is said in YAML and CLI terms;
the model classes are named only so the assistant can look a field up.

This is the sibling skill to [`export-config`](../export-config/SKILL.md). Reach for
`export-config` when the goal is a differently *shaped* output; reach for this skill
when the goal is a realistically *broken* base layer. The two are never combined in one
config.

## Source of truth (never hand-author field shapes)

| Material | What it gives you | How to read it |
|---|---|---|
| `examples/recipes/corrupt/<name>/config.yaml` | **The primary copy-adapt source.** 29 recipes, all on the bed world. Each `config.yaml` opens with a four-part header: **Teaches** (the defect in the bed world's story), **validate** (the checks that fail, or why none can), **defects.json** (classes, counts, the record and impact that carry the lesson), **In an export** (the command and the row where you see it). `expect.yaml` states the same lesson as assertions. | Pick from § The recipes below, read its header, copy its operations. |
| `src/fabulexa_forge/config/models.py` | Every config type: fields, required/optional, cross-field rules. `Target`, `Amount`, `Distribution`, the three placements (`EntityScoped`, `ClusteredTemporal`, `Correlated`), the thirteen operation models, `MutationSpec` (eleven mutation kinds) and `ShiftSpec` (`offset` / `collide` / `swap`). | cclsp ONLY: `find_definition` / `get_hover` on the class name. Attribute docstrings carry field meaning; `@model_validator` docstrings carry the cross-field rules. **Never read the whole file to find one field.** |
| `fabulexa-forge corrupt <emit_dir> --config <cfg> --out <out_dir>` | The authoritative gate: the YAML load, the emit-dependent rules (checked before any row is read), the run, and the self-check. | Run until exit 0, then read `defects.json` (§ Run-iterate). There is no config-only check verb. |
| `fabulexa-forge validate <emit_dir>` | The contract's conformance checks (C1–C13, C15–C26) on any bundle. | Cross-check a corrupted bundle against its `defects.json`. |

## The one envelope

`CorruptConfig` is a third top-level envelope, a sibling of the export and stream
configs, never a mode of either: `seed` (the master seed; same emit + seed + config +
code version gives byte-identical output) and `operations`, a non-empty, ordered list
of blocks each keyed by `kind`. Operations apply in list order over one shared working
set, so a later operation sees an earlier one's result (a drift's renamed column, a
copy's extra row). Every operation may carry `name:`, which becomes each of its
defects' `rule` in `defects.json` (default `<kind>#<index>`).

| Piece | Role |
|---|---|
| `target` | Which tables, rows and columns. Exactly one of `table` / `tables` / `glob` / `category` (`fixed`, `records`, `membership`) / `record_kind`; an optional `where` (the exports' grammar: a value, a list that may name `null`, or `{not_in: …}`; every key present in at least one resolved table). A list is one population with one draw, so one outage over several series is one operation: `where: {kind: patient, property: [state__a, state__b]}`. Keys take no patterns: name each property. A misspelt `kind`, `property`, enum value or state is refused at load with the closest declared value. Over `history`, `value` compares as the property's type when `kind` and `property` leave one property. A date-time without an offset is UTC; optional `columns` (exact names or fnmatch patterns over the operation's eligible columns). A resolved table lacking a `columns` entry, a `where` key or a placement column contributes nothing, so a class selector stays portable. |
| `amount` | Exactly one of `rate` (a fraction in (0, 1] of the pooled population; `floor(rate × N)` units) or `count` (at least 1; `min(count, N)` units). |
| `placement` | Optional biased draw: `entity_scoped` (concentrate on a seeded subset of records), `clustered_temporal` (windows around seeded instants of a BIGINT sim-time column), `correlated` (weight rows where a column equals a value: missing-not-at-random; the value is checked at load as a `where` value is). Omit for a uniform draw. Every operation but `schema_drift` accepts one. Under `clustered_temporal` the draw is confined to the windows, so a `count` above what they hold is a cap: every row in the windows is hit, and `units_selected` reports how many that was (an outage that loses everything in it). Its centres are drawn from the selected rows' own values of the column, so every window holds at least one row, however sparse the series. |

**Selectors reach engine kinds and engine-written tables.** `category`, `record_kind`
and `glob` resolve over every table in `base.json`. `category: records` on the bed
world includes `records__engine__queue`; `record_kind: engine__queue` resolves
`records__engine__queue` and `membership__engine__queue__waiters`;
`glob: "*__capacity__holders"` reaches every type's holders collection. Nothing is
excluded by kind. To touch only author types, name them with `table`, `tables` or a
narrower glob.

## The thirteen operations

| `kind` | Injects | Target | `target.columns` | Its own fields | `defects.json` class |
|---|---|---|---|---|---|
| `null_cells` | missing values | records or membership tables | required: `prop__*`, `elem__*`, `member__*` (references included: nulling one removes it), `presentation_id`, `deactivated_at`, `left_sim_time` | — | `missing_value` |
| `mutate_cells` | a wrong value of the same type | any table | required: records `prop__*` (not references) and `presentation_id`, membership `elem__*`, `history.value`; each mutation kind gates by declared type | `mutation:` one of `sentinel` (`value`, any type), `typo` (VARCHAR, BIGINT), `case` (`form`), `whitespace` (`where`), `truncate` (`max_length`), `mojibake`, `format_dirt` (all VARCHAR), `precision_drop` (`digits`, DOUBLE), `scale` (`factor`, BIGINT or DOUBLE), `resample` (any type), `out_of_domain` (VARCHAR with a declared enum domain) | `sentinel_value`, `typo_value`, `case_drift`, `whitespace_pad`, `truncated_value`, `precision_drop`, `scaled_value`, `mojibake_value`, `format_dirt`, `resampled_value`, `out_of_domain_value` |
| `duplicate_rows` | an extra copy of a row | any table | exact copy: forbidden. `jitter`: required, numeric (BIGINT, DOUBLE) `prop__*` / `elem__*` payload. `mutation`: required, as `mutate_cells` minus `history.value` | at most one of `jitter:` (a `Distribution`) and `mutation:` | `duplicate_row`, `near_duplicate_row`, `conflicting_duplicate_row` |
| `delete_rows` | a hard delete | records or membership tables (never `history`) | forbidden | — | `deleted_row` |
| `insert_rows` | a phantom record under a fresh id | records tables only | optional: columns to resample from the column's other values (records `prop__*` payload, `presentation_id`) | — | `phantom_row` |
| `schema_drift` | a changed catalog | `table:` only, no `where` / `columns` | forbidden | at least one of `rename_to:`, `retype_to:`, `drop:` over payload columns (records `prop__*` that are not references, membership `elem__*`), engine-written ones included | `column_rename`, `column_retype`, `column_drop` |
| `dangle_reference` | an id that names nothing | records or membership tables | required: reference columns (a records `prop__*` with a fixed or any-kind reference, a membership `member__<f>__id`) | — | `dangling_reference` |
| `mispoint_reference` | an id that names the wrong real row | records or membership tables | required: reference columns | optional `constraint: created_after_reference` (the donor was created after the reference was written) | `mispointed_reference`; with the constraint, `point_in_time_dangling_reference` |
| `mistype_reference` | an id that is almost right and names nothing | records or membership tables; only references that resolve | required: reference columns | `mutation:` one of `typo` (two characters swapped), `case` (`form`), `whitespace` (`where`) | `mistyped_reference`, `case_drift_reference`, `whitespace_pad_reference` |
| `drop_events` | lost change events | `history` only | forbidden | — | `dropped_event` |
| `freeze_series` | a series stuck at an early value | `history` only (series with at least two rows) | forbidden | `cut: after_first` or `random` | `frozen_series_event` |
| `shift_sim_time` | a wrong event time | `history` only | forbidden | `shift:` `offset` (with a `distribution`, ns), `collide` (onto the previous tick), `swap` (with the previous tick) | `shifted_event_time`, `tick_collision`, `reordered_event` |
| `distort_intervals` | a broken membership interval | membership tables only | forbidden | `mode: overlap`, `gap` or `left_before_join` | `overlapping_interval`, `interval_gap`, `inverted_interval` |

## The recipes (all on the bed world)

The fixture world for every operation is the bed world
(`tests/recipes/_recipe_fixture.py`, `build_recipe_emit`; its story is in
`docs/recipes/README.md` § The recipe world): patients wait in a bed queue and hold
beds, teams are held by staff, a doctor is named by a patient. It carries engine kinds,
engine-written columns and collections, an enum-domained tracked status, and history
series long enough for every `history` operation. Pick by the lesson:

| Recipe | Teaches | `validate` fails |
|---|---|---|
| `category-null-cells` | a class selector pools every records table; tables without the column add nothing | nothing |
| `entity-scoped-placement` | defects concentrated on one record | nothing |
| `mnar-correlated-nulls` | missing-not-at-random: the discharged patient is the likelier loss | nothing |
| `mutate-typo-mnar-placement` | a correlated typo no check can see | nothing |
| `mutate-string-dirt` | the same dirt is invisible on free text and caught twice on a tracked closed-domain column | C6, C16 |
| `mutate-sentinel-and-case` | case dirt in a record; a sentinel in an engine-written collection | nothing |
| `mutate-out-of-domain` | closed domains on author and engine columns | C6, C16 |
| `mutate-numeric-scale` | a unit error on a tracked number, caught because the history disagrees | C6 |
| `mutate-history-value` | a history value that no longer matches its record | C6 |
| `mutate-resample` | a plausible wrong value: caught on an anchor (C6) and where it repeats its neighbour (C22), invisible elsewhere | C6, C22 |
| `duplicate-rows-near-duplicate` | a near-duplicate whose jittered count disagrees with its history | C6, C23 |
| `split-brain-duplicates` | two rows for one pinned id | C9, C23 |
| `drift-and-duplicates` | a duplicate `validate` catches (C23) beside an untracked rename it cannot see (`none`) | C23 |
| `schema-drift-retype-and-drop` | a retype changes how values encode; a dropped tracked column orphans its history | C6, C11 |
| `phantom-ghost-records` | a ghost that passes every check; only `defects.json` knows | nothing |
| `hard-deleted-parents` | what a hard delete trips; why the pin check stays silent | C6, C10, C17, C23 |
| `null-and-dangle` | a missing name breaks nothing; a dangling waiter fails membership integrity | C10 |
| `half-null-pair` | a half-present member pair | C7 |
| `mispoint-reference` | a waiter pointing at the wrong patient, invisible to `validate` | nothing |
| `point-in-time-dangle` | a reference that resolves now but did not exist when written | nothing |
| `mistyped-reference` | foreign keys that are almost right: an integer key hides the spelling, a `record_id` key shows it | C17 |
| `target-glob-and-record-kind` | `record_kind` pools records and collections; an engine-written reference is a target; a glob reaches every type's holders | C6, C10, C17 |
| `interval-overlap-and-gap` | a double-booking and a coverage gap, neither visible to `validate` | nothing |
| `inverted-intervals` | a stay that ends before it begins | C10 |
| `event-outage-window` | a CDC outage: one loss invisible, one caught by the round-trip, two by the creation-row census | C6, C13 |
| `outage-across-series` | `where` with a list: one outage, one draw over three tracked properties | C6, C13 |
| `frozen-status-series` | a stuck feed: the record moved on, its history did not | C6 |
| `shift-sim-time-swap` | reordered events: the latest value is now the wrong one | C6 |
| `clock-skew-and-collisions` | two clock defects: a row past the slice (C21) and a tick collision (C22) | C21, C22 |

Several lessons only show in an export once one line of the source proposal is
uncommented (a membership junction such as the bed holders or the queue waiters); the
recipe's **In an export** part names the line. A lesson on a reference into a kind the
proposal comments out (`prop__capacity__queue` into `engine__queue`) also needs the
`ignore:` entries `init --mode source` writes for that reference deleted, on the
state table and on its `versions` source; unedited, the proposal does not export the
column at all.

## Impact: what `defects.json` declares

Every defect carries an `impact`: either a non-empty set of check codes, or exactly
`none`, which never joins a code.

| `impact` | Meaning | `validate` sees it |
|---|---|---|
| `C3`, `C12` (structural); `C6`, `C7`, `C9`, `C10`, `C11`, `C13`, `C16` to `C26` (semantic) | this defect makes that check fail | yes |
| `none` | no check fails: the stored values are legal and wrong | no |

`defects.json` is version 5: one vocabulary, the check numbers. A student who finds a
duplicate with `validate` and a grader with the answer key use one word for it, C23. In
`clock-skew-and-collisions` the shifted event lands after the slice end (C21) and the
collided one shares an instant with its predecessor (C22). In `phantom-ghost-records` the
ghost staff row breaks nothing the contract says; only domain knowledge, or the answer
key, catches it (`none`).

What the newer checks catch, by the operation that breaks them:

| Check | What it holds | Broken by |
|---|---|---|
| C21 | no row or instant lies past `slice_at` | a `shift_sim_time` offset past `slice_at`; scaling or jittering `prop__entered__<L>` past it |
| C22 | a series' `sim_time` strictly increases, consecutive values differ, and a row after the first is NULL only in a `may_be_emptied` column | `shift_sim_time` `collide`, or an `offset` onto an existing tick; `drop_events` bringing two equal values together; a `mutate_cells` rewrite or a `swap` that makes neighbours equal; `duplicate_rows` on `history` |
| C23 | one records row per record id; `record_index` dense, in creation order | `duplicate_rows` on a records table; `delete_rows` (unless it removed the highest index); `insert_rows` (a phantom whose index outranks a later record) |
| C24 | `required` and never-NULL columns hold a value; `min` / `max` hold, in `history` too | `null_cells` on a `required` or never-NULL engine-written column; a value pushed past a declared `min` or `max`; a bounded column retyped to text |
| C25 | presentation keys are present and unique | `duplicate_rows`, `insert_rows` (a phantom keeping its donor's key), `null_cells`, `mutate_cells` on a kind with a `presentation_id` |
| C26 | a hold or wait ends no later than its holder, the holder's lifecycle run, and, for a wait, its stay in the claim's state | `null_cells` on `left_sim_time`; `distort_intervals` `overlap` across two runs; `mispoint_reference` on a member id or a waiter's subject; a shifted or rewritten state, run or waiter `status` row |

C10 also fails a membership row whose owner was deleted, C12 an engine-written column
retyped off its contract type, and C18 a misspelt or emptied role name.

**A planted NULL or a real one.** `null_cells` touches the records cell only. On a
tracked column of a type C6 round-trips (BIGINT, DOUBLE, BOOLEAN, VARCHAR) the history
still ends on a value, so C6 fails and `defects.json` lists
the cell; a real emptying (a column marked `may_be_emptied`) has NULL in both and passes.
In an export without its bundle, only the answer key tells them apart.

A defect's impact is decided by forge from the corrupted state, per defect, not by the
operation's kind: the same `null_cells` is `C6` on a tracked column and `none` on an
untracked one (`category-null-cells` shows the `none` half).

## Engine kinds and engine-written columns

Engine kinds (`engine__queue` and the others) and engine-written columns (`capacity__*`,
`state__*`, `run__*`, the holders and waiters collections) are ordinary targets. An
engine-written column is a `prop__<name>` column, so the payload operations take it;
`capacity__queue` and a parent link carry a reference, so they are reference columns
(see § The reference refusal). What a defect on one declares, as forge's oracles found
on the fixtures (each line assumes a clean source and no earlier operation; your run's
`defects.json` is the authority):

| Target | Operation | Declares |
|---|---|---|
| `prop__capacity__units` (tracked) | `mutate_cells` `scale` | C6 |
| `prop__capacity__retiring` and the other never-NULL untracked engine-written columns | `null_cells` | C24 |
| `prop__capacity__open` (a gated type's never-NULL tracked BOOLEAN) | `null_cells` | C24 as for `prop__capacity__retiring`, plus C6 because the column is tracked — the declaration `prop__capacity__allocated` gets |
| `prop__capacity__queue` (tracked reference to `engine__queue`) | `dangle_reference` | C6, C17 |
| `prop__capacity__queue` | `mispoint_reference` | C6 |
| `records__engine__queue.prop__serves` (enum-domained) | `mutate_cells` `out_of_domain` | C16, plus C17 for each waiter whose non-NULL `elem__eligible` it governs |
| a row of an engine kind | `duplicate_rows` | C23, plus C17 when another row references it |
| `prop__state__<L>` (tracked lifecycle state) | `mutate_cells` to a value outside L's states | C6, C16, C18 |
| `prop__state__<L>` | `mutate_cells` `resample` to another state | C6 |
| `prop__entered__<L>` (untracked) | `mutate_cells` | `none`, or C21 when the new instant lies past `slice_at` |
| `records__engine__decision.prop__subject` (any-kind reference) | `dangle_reference` | C17, C18 |
| an engine-written column | `schema_drift` retype away from its contract type, values still casting | C12 (a roles `elem__run` or a decision's `prop__run` carries no `engine_written`: `none`) |
| an engine-written column | `schema_drift` rename or drop | C12, plus what the vanished column carried: C11 for a tracked one, C13 too on a rename of a round-trippable tracked one (a drop leaves C13 nothing to check), C18 for a lifecycle state or run column |

## Structural breaks are declared, not avoided

Corrupters break conformance on purpose, structural checks included, and every break is
declared. Only `schema_drift` can break a structural check, and only two:

- **C12**: renaming or dropping an engine-written column (the type no longer carries
  the column under its contract name), retyping one away from its contract type, or
  renaming any column to a name whose property part contains `__`. Renaming `records__bed.prop__capacity__units` on the bed world
  declares one `column_rename` with impact C11, C12, C13, and `validate` fails exactly
  those three.
- **C3**: renaming or dropping a column an `ids_of_kind_in` names
  (`records__engine__queue.prop__serves`).

No other structural check can break: no operation adds, removes or renames a table,
writes an identity column, or touches `branches`.

**Downstream, a corrupted bundle exports as well as it can.** `corrupt` marks the bundle
it writes (`base.json` carries `forge_corruption`). On a marked bundle, a column an
export or stream config names that the bundle lacks, author or engine-written, is a
`column-absent-from-corrupted-bundle` notice on stderr (`notice: table '<table>':
column '<column>' is named by <site> but is absent from this corrupted bundle …`) and
the export carries on without it, exit 0. On a clean bundle the same config error stays
an error. Each mode's own `init` proposal, made on the corrupted bundle, exports.

**Aim a defect at what the export reads.** A defect shows downstream only where an
export reads the cells it hit, so find the export table that reads a target before
choosing it, and say in the header where a student sees the defect:

- `drop_events`, `freeze_series` and `shift_sim_time` change only `history`. They show
  where an export reads a series over time (a Type-2 dim, a history-grain fact, a
  source `versions` log, a stream's `u` events); a column read only at the horizon
  shows nothing of a lost middle event. One `drop_events` operation declares a mix
  of impacts, decided per lost row: `none` for a middle row, C13 for a series'
  first row (written at the record's creation), C6 for its last row (the records
  row no longer matches its history), C22 where the loss brings
  two equal values together. Read `counts.by_impact` and say the mix in the
  header; do not promise one impact per operation.
- `null_cells` on a history-tracked column changes the records row, not its history: a
  source state table shows the gap, while base carries the column's latest history value
  and shows none. A column no export config projects shows the defect nowhere but the
  corrupted bundle itself.
- A `duplicate_rows` copy on a records table is a second record under one id. A source
  state table shows two rows, and so does a dimensional fact over that kind: its joins do
  not multiply the copy. A membership-grain fact of that kind still shows one row per
  membership, so count rows per key in the export rather than assuming two.

## The reference refusal

`mutate_cells`, `duplicate_rows` (jitter or conflict `mutation`) and `insert_rows`
(resample columns) rewrite values; they never rewrite a reference id. An entry that
names only a reference column is refused before the corruption runs:

```
operation 0 (mutate_cells): columns entry 'prop__capacity__queue' names reference column 'records__bed.prop__capacity__queue'; a value operation never rewrites a reference id (dangle_reference, mispoint_reference or mistype_reference breaks a reference, null_cells removes one)
```

This holds for fixed references, any-kind references (`engine__decision.prop__subject`),
engine-written ones (`capacity__queue`) and membership member ids. Use instead:

- `dangle_reference` — the id names nothing (`null-and-dangle`, `target-glob-and-record-kind`);
- `mispoint_reference` — the id names the wrong real row (`mispoint-reference`), or one
  created after the reference was written (`point-in-time-dangle`);
- `mistype_reference` — the id is almost right and names nothing (`mistyped-reference`);
- `null_cells` — the reference is removed (`half-null-pair` removes half of a member
  pair).

A glob such as `prop__*` that reaches payload and reference columns is accepted: the
references are skipped and the payload is rewritten. An entry that matches no column at
all keeps its own message (`… matches no <kind>-eligible column in any resolved table`).

## Workflow

1. **Pick the nearest recipe by lesson.** Use § The recipes; read the recipe's header,
   copy its operations, and edit the target, amount, placement or operation fields
   rather than starting from a blank file.

   Size the edit against the emit before running it. `base.json` may carry an optional
   `row_census` block (rows per table and per history series), the population your
   `target` draws from, so a `rate` or `count` can be chosen against a real
   denominator. Two per-column declarations bound the edit: `min` / `max` are the value
   domain the producer enforces, so a value pushed past them breaks C24, and a `required`
   column is one a real run never leaves NULL (C24 again). Breaking either
   is often the point; make it a choice.

2. **Look up only the types you change** (assistant step). For a block you edit
   (`target:`, `amount:`, `placement:`, `mutation:`, `shift:`, `rename_to:` …), cclsp
   `find_definition` / `get_hover` on its model class and read its attribute and
   `@model_validator` docstrings, one symbol at a time.

3. **Run-iterate until the manifest declares what you meant.** Build or reuse an emit
   (a real one, or the bed world for every operation, built with the command in
   `docs/recipes/README.md` § Running a recipe). Then:
   ```bash
   fabulexa-forge corrupt /tmp/some-emit --config my-corrupt.yaml --out /tmp/corrupt-out
   cat /tmp/corrupt-out/defects.json
   fabulexa-forge validate /tmp/corrupt-out
   ```
   `corrupt` prints one line per operation (`units_selected=… units_affected=…`).
   **Exit 0 is not the gate.** A correctly spelled `where` that no row meets, or a target with no
   eligible unit, runs with zero units (a misspelt value is refused, unless an earlier
   `mutate_cells` of the config writes that column): exit 0, `units_selected=0`, and a
   `defects.json` whose `defects` list is empty. Check `counts.by_class` and each
   defect's `impact` against your intent. Then `validate`'s failing checks must be
   exactly the check codes the manifest declares (`none` never fails a check).

   A non-zero exit names what failed:
   - a `ConfigError`: a bad, unknown or missing field, or a violated cross-field rule;
   - a `CorruptValidationError`: a rule the emit decides (an unknown table, column or
     `where` key, a `where` or placement value outside its column's declared ones, a `history`-only operation aimed elsewhere, the reference refusal, an
     output directory that already holds an emit) or a source emit that is not
     conformant: a source must pass every check `validate` runs, as it always had to. A
     corrupted bundle that fails a check (one duplicate, one deleted record, one tied
     event is enough) cannot be corrupted again, so chain defects as operations in one
     config;
   - a `CorruptError` saying the corrupted emit fails a check `defects.json` would not
     declare and that "this is a forge defect": forge's self-check found a break no
     defect declares. That is a bug in forge to report (with the config and the
     emit), not a config to change. `run.duckdb` and `base.json` were written,
     `defects.json` was not.

   Fix and re-run into a fresh `--out` directory.

## Hard rules

- **The Principle #3 exception, and its limit.** A corrupter is the one place in this
  package that writes values the emit never held, and only the defect each operation
  declares. Never reach for a corrupter to reshape data; that is `export-config`'s job.
- **Never invent target values (Principle #7).** Table selectors, column entries and
  `where` keys and values must name things in the target emit's `base.json`. If unknown,
  ASK the author; a refusal on an unresolvable target is correct behaviour.
- **Every break is declared.** A corrupted bundle may fail structural and semantic
  checks; each failing check is a code some defect declares. The self-check refuses
  only an undeclared failure.
- **`defects.json` is generated, never hand-edited.** It is the deterministic answer
  key; if it does not say what you intended, fix the config.
- **The model is read-scoped, not read-whole.** cclsp, one type at a time.

## Side effect — noticing drift

While authoring, flag (a `note` finding, or fix in passing):

- A defect combination you need has **no recipe**.
- A recipe under `examples/recipes/corrupt/` is missing from `docs/recipes/README.md`
  § Corrupters, or an index entry disagrees with the recipe's header.
- A recipe's header disagrees with what its run declares (the run wins; fix the header).

## When authoring a recipe (not just a one-off config)

- **One lesson per recipe**: one operation, or a small deliberately composed set.
- It runs on the bed world. Every `expect.yaml` assertion must be traceable by hand to
  that world's rows (do not invent counts; Principle #7).
- `config.yaml` opens with the four-part header (**Teaches**, **validate**,
  **defects.json**, **In an export**); each operation carries a one-line comment.
- `expect.yaml`: exact `defect_counts` and `impact_union` (the check codes, never `none`), and
  `contains_defects` naming the lesson's records by `location.row.keys` with their
  `impact`. Curate it so every declared code fires on `validate` and no undeclared one
  does: the gate asserts `validate`'s failing set equals the union.
- The folder holds exactly `{config.yaml, expect.yaml}` under
  `examples/recipes/corrupt/<name>/`.
- The corrupted bundle must export through its own source `init` proposal (exit 0).
- Add it to `docs/recipes/README.md` § Corrupters and run
  `uv run pytest tests/recipes/test_corrupt_recipes.py`.

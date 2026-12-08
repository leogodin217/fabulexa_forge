# Step 3: folding the blind test's gaps into the export-config skill

Source: `report.md` § Where the skill let me down (15 gaps; gap 15 has six items).
Target: `.claude/skills/export-config/SKILL.md`. Line numbers below are in the folded
skill. Every new or changed YAML fragment was loaded against the model and exported
against the recipe fixture (all exit 0). Every new script was run: on the 5f64ab82
ride-sharing emit (through `gate --exclusive` when it opens `run.duckdb`), on the
recipe fixture, or on an export of either. The skill's examples stay on the bed world.
None of the blind agent's ride-sharing answers were copied into it.

## Gaps

| Gap | Folded? | What changed in the skill, or why not |
|---|---|---|
| 1. Decision log learnable only from `docs/examples/` | Folded | § Decision logs (L623-660) now opens with the convention itself (the header is the step-2 mapping table plus evidence). It adds a worked bed-world header for the § Decision rules collections config. Each count in it comes from a report run on the recipe fixture: the DuckDB-fallback census (patient 2, bed 2, queue 2, holders 1, waiters 2, `patient.status` 4/2 = 2.0x), the values script (`prop__serves`: bed 1, team 1; `member__subject__id`: 2 distinct), and the export (`dim_bed_queue` 1 row). The § Source of truth `docs/examples/` row (L99) now marks those configs optional. |
| 2. `get_hover` shows only the class docstring; first cclsp call timed out | Folded | § Source of truth models row (L96) and Workflow step 3 (L298-306): find the class with `find_workspace_symbols` / `find_definition`, then read its body from that line with an offset and a limit. `get_hover` returns only the class docstring. A first-call timeout means the index is still warming, so retry once. The rule against reading the whole file stays. |
| 3. Model docstrings contradict working behaviour | Folded; docstrings fixed | Verified on the recipe fixture (scratchpad script). `derived-elapsed` with `correlate_on: record_id` exits 0. With the output column `patient_id`, it exits 1: `correlate_on 'patient_id' not found on source table 'history'`. `fact-identity-via-thin-dim` with `to: dim_patient` exits 0. With the kind `patient`, it exits 1: `FK target 'patient' ... is not a declared dimension`. The code agrees: `fk.py` resolves `fk.to` through `declared_dim`, and `columns.py` / `validation.py` read `correlate_on` as a source-table column. Changes in `src/fabulexa_forge/config/models.py`, docstring text only: `FkClause.to` now reads "the name of the declared `role: dim` output table ... not a kind name", and `ElapsedSpec.correlate_on` now reads "the source-table column (a base column such as `record_id`, not an output column name)". Skill § Hard rules, Code Is Truth (L852-856): field types and validators are the authority. Docstring prose can lag, so when it disagrees with a tested recipe, run both against the fixture and flag the loser. The § Source of truth row and the § Side effect bullet now say the same. |
| 4. Never says an fk targets only a dim | Folded | New rule in § Decision rules (L519-525): `to:` names a declared `role: dim` table, never a fact or a kind, and gives the error text. A fact-role type joined from other facts gets a thin Type-1 dim (`fact-identity-via-thin-dim`, linked). |
| 5. `keys:` barely explained; init's election and stubs disagree | Folded (plus a vault candidate) | New § Per mode, Dimensional bullet (L673-683). The rendering rule: an election reaches only fk columns and dim keys `from:` the elected surface, and a plain `from: record_id` / `member__<f>__id` stays the raw engine id. When to elect `presentation_id` and when `record_index`. `init` elects `record_index` everywhere while its fact stubs key `from: record_id`, so re-decide both. Pointer added after § The four shapes' `keys:` sentence. Also confirmed in `FkClause.target_key`'s docstring: an fk inherits the target dim's kind's election, and renders `record_id` when the kind has none. |
| 6. Membership example keys the owner `from: record_id` | Folded | The § Decision rules collections rule (L527-597) now says the owner reaches its dim through `fk: {via: reference}`. The example is now a tested bed-world config: `keys:` elects `record_index`, plus `dim_bed`, a domain-named `dim_bed_queue` over `engine__queue` (records grain, filtered `prop__serves: bed`), `fact_bed_stay` and `fact_bed_wait` with owner fks. Exported on the fixture: owners render the election (`bed_id` 0, `bed_queue_id` 1), not the raw id. |
| 7. Bare `fabulexa-forge` not on PATH; memory command pipes away the exit code | Folded | Every command in the skill is now `uv run fabulexa-forge`: the § Source of truth `init` and export/stream rows, the § The four shapes "Run with" column, step 4, and § Publishing memory. The only bare mention left is the prose at L10, which names the verbs and is not a command. The memory command (L824-827) now writes `export.log`, echoes the exit code and greps the log. It was run through the gate on the emit: exit 0, 145140 KiB. |
| 8. Re-export onto an existing `.duckdb` fails | Folded (plus a vault candidate) | Step 4 (L332-337): a `.duckdb` target must not exist yet. Delete it or write a fresh path. The step also names the companion files `<out>-<mode>-readme.md` / `-manifest.json` (and `<mode>-*` inside a csv directory), taken from `exporters/companion/artifacts.py`. Reproduced on the fixture: the second export of one config to one path exits 1 with `Table with name "dim_patient" already exists!`. |
| 9. "A queue's waiters are the waits" misleads for wait-to-match | Folded | § What an emit is made of (L44-45) now reads "the waits of the subjects that had to queue". New rule in § Decision rules (L599-608): waiters are the conditional wait. Compare distinct members with the subject's records. For the unconditional wait, use `elapsed` on a `history_point` fact (`derived-elapsed`, linked) or the `history_interval` time in state. |
| 10. "When it mirrors the states" needs a census check | Folded | The lifecycle rule (L473-485): a status mirrors the states only when its census rows equal `state__<L>`'s and a history comparison shows the same values and counts. The description is not evidence. New step-1 script (L271-285) compares history series value by value. It was run on the emit (gated): `status` lacks `matching` (840). |
| 11. Step-1 column report hides structural columns | Folded | The step-1 column report now prints each table's structural columns on one line. It was run on the emit's `base.json` (no gate needed). A new paragraph (L201-208) lists the records-grain surface (`record_id`, `presentation_id`, `record_index`, `created_sim_time`, `deactivated_at`, `active`, `origin`). It also lists which columns work as a `derived: timestamp` source. The blind config's exported `created_sim_time` / `deactivated_at` timestamps back that list. |
| 12. No step shows the role names for `where` | Folded | The values script now takes any `<table> <column>`, including a collection's `elem__` field (L250-253). A paragraph (L266-269) says to run it on `roles__bound`'s `elem__role_name` before any role `where`: role names are not kind names, and init's candidates are named by kind. It was run on the emit (gated): rider / pickup_zone / driver, 1407 each. |
| 13. Generated readme in engine terms | Folded (plus a vault candidate) | Step 5 (L401-407): read `<out>-<mode>-readme.md` and override each wrong or missing description with `description:` (`table-descriptions`, linked). It names the inherited-description patterns the blind agent saw. |
| 14. Empty-kind rule reads as "ship empty tables" in dimensional | Folded | The rule (L610-618) is now per mode. Base ships every kind and allowlists the empty ones. Dimensional, source and streaming ship the tables the model needs: never drop a needed table because it is empty, and never add one only because the kind exists. Either way the census line goes in the decision log. |
| 15a. `scenario_name` absent | Folded | The step-1 types script prints only `scenario_description`. That is the only scenario key in the 5f64ab82 sidecar (its top-level keys were checked). |
| 15b. `--expected-empty` shown as required | Folded | The § Publishing gate command shows it in brackets, and a new sentence says to leave it out when no table is empty. Confirmed in `run_gates.sh`'s usage ("default: none"). |
| 15c. scd2 gate passes without checking anything when there is no Type-2 dim | Folded (plus a vault candidate) | It is worse than reported. `tools/qa/scd2_windows.py` checks only tables with columns literally named `id`, `valid_from` and `valid_to`, so a Type-2 dim with a domain-named key is skipped too. Reproduced twice. On the fixture's `dim-scd2-from-records` output (`patient_id`), it gives `scd2_tables_checked: []`, pass. On a scratch export of the emit (a 1140-row Type-2 `dim_driver` keyed `driver_id`), it gives the same. New § Publishing paragraph "Know what each PASS covers" (L801-805). Step 5 gains a window check (overlaps, inverted windows, exactly one open row per key). It was run on both outputs: all 0. |
| 15d. No guidance on the `date_dimension` range; sim_time in ns not stated | Folded | § What an emit is made of, Other registries (L38): every `*sim_time` and `deactivated_at` is integer nanoseconds from `runtime.start_datetime`. New § Per mode, Dimensional bullet (L684-706) with a script that reads the anchor and the history's sim_time span. It was run on the emit (gated): 2026-01-05 .. 2026-01-11. The bullet adds the rule to widen the range for parsed dates and links the `date-dimension` recipe. |
| 15e. Fixture built into `/tmp/recipe-emit` | Folded | Step 4 builds into `"$(mktemp -d)/recipe-emit"`, passes the path as an argument and prints it, and later commands use `<fixture>` / `<out>`. The step says the build fails on a directory that already holds a fixture (reproduced: `Table with name "history" already exists!`). The new form was run: it builds. The skill names no `/tmp` path any more. |
| 15f. init proposes `fact_trip_trip` and a Type-2 dim carrying a 190x counter | Folded (plus a vault candidate) | The § Source of truth `init` row (L97) lists what dimensional `init` proposes that § Decision rules rejects. That covers the `record_index` election against fact stubs keyed `from: record_id`, a Type-2 dim for any type with a tracked column (capacity counters included), and a lifecycle fact named `fact_<type>_<lifecycle>`. It ends "judge each against the census". |

Count: 20 items (gaps 1-14 plus 15a-15f). All 20 are folded; none were left out.

## For a vault finding

These are forge defects, not skill wording. The skill now works around each one;
none is fixed here.

1. **Export onto an existing `.duckdb` fails mid-write (gap 8).** A second
   `export` to the same path exits 1 with `ERROR: failed to write table 'dim_rider'
   to .../rs.duckdb: Catalog Error: Table with name "dim_rider" already exists!`
   (blind agent). Reproduced on the fixture with `dim_patient`. Forge neither
   refuses the existing target up front nor replaces it. It fails at the first
   table write, as a raw DuckDB catalog error.
2. **Dimensional `init` contradicts its own `keys:` block (gap 5).** On ride-sharing,
   `init-candidate.yaml` elects `record_index` for every population (engine kinds
   included) and keys each dim `{name: id, from: record_index}`. Its `fact_trip`
   stub keys `{name: id, from: record_id}`, and its `fact_trip_trip` keys
   `trip_id from: record_id`. Unedited, the proposal's fact identities cannot join
   its dims' identities.
3. **Dimensional `init` names and shapes (gap 15f).** The journey fact is named
   `fact_trip_trip`, the type name followed by the lifecycle name, which repeats when
   the two are equal. `dim_driver` is proposed Type 2 (`key: [id, valid_from]`) because
   `capacity__allocated` is tracked, although its own comment reads "190.0
   versions/record". That is the timeline-as-dimension shape the skill tells authors
   to reject.
4. **Generated readme inherits engine-term descriptions (gap 13).** In the blind
   agent's first render, the membership facts `fact_match_wait` and
   `fact_driver_assignment` read "Membership table of every record currently waiting
   for a unit governed by this queue" and "... currently holding one or more units of
   this row". Those tables hold past, closed intervals. `dim_trip` and `fact_trip`
   both inherited the trip type's "transactional fact whose history-tracked status
   becomes the CDC changelog". FK and `elapsed` columns got no description.
5. **The SCD-2 QA gate checks only tables with a column named `id` (gap 15c).**
   `tools/qa/scd2_windows.py` selects tables by `{"id", "valid_from", "valid_to"}`.
   Every Type-2 dim keyed the way the skill and Principle 2 require (`driver_id`) is
   skipped, and the gate reports PASS. Evidence: a 1140-row Type-2 `dim_driver` on the
   5f64ab82 ride-sharing emit gives `scd2_tables_checked: []`, `pass: true`. The
   skill's step-5 window query finds 0 defects on the same table, so the data is
   sound. The gate checked nothing.

Not vault findings:
- Gap 3's docstring drift is fixed in this step. The behaviour was right; the text
  was wrong.
- Gap 2's hover and timeout behaviour belongs to the language server, not forge.

Incidental drift seen while tracing gap 1's counts (not in this step's files): the
`docs/recipes/README.md` § The recipe world table says
`membership__team__capacity__holders` has 2 rows and `history` 18. The built fixture
has 3 and 21, and a `team.headcount` series (3 rows / 2 records) that the table does
not list. Corrected in review: the table now reads 3 and 21 and lists `team.headcount`.

## Decisions

- The membership example became the one bed-world config used for gaps 1, 6 and 9:
  owner fks, an engine-kind owner with its own domain-named dim (`dim_bed_queue`), and
  an election that every key renders. One tested config teaches the join rule, the
  naming rule and the decision-log format together, instead of three fragments that
  could drift apart.
- Gap 14 was folded per mode rather than by reversing the rule. Base keeps "ship every
  kind and allowlist it". In the analyst modes the test is whether the model needs the
  table: an empty table is never dropped for being empty, and never added for
  existing. That keeps the spec's lesson (empty is a world fact, not a reason to
  exclude) and removes the blind agent's misreading.
- Gap 15c got a window-check query in step 5 rather than only a warning. A warning
  alone would leave an author with no way to check a Type-2 dim before publishing.

## Review-driven folds

Two reviewer findings on the blind config were folded into the skill rather than
fixed in the config, which is evidence and stays as the blind agent wrote it.

- **Role-named FK (`config.yaml:136`, `pickup_zone_id` into `dim_zone.zone_id`).** The
  skill said only that a fact's FK carries its target key's name. § Naming now says
  that is the default, and that an FK carries `<role>_<target key>` when the role
  carries meaning: always for two FKs on one table into one dim (a role-playing
  dimension), and when a `roles__bound` binding's `elem__role_name` differs from the
  target kind's name. The bed-world example is the patient's `primary_staff_id` /
  `backup_staff_id` into `dim_staff` (`fk-ambiguous-path-hint`'s `path:`), exported on
  the recipe fixture (exit 0: p001 s001/s002, p002 s002/blank). Under the folded rule
  the blind config's `pickup_zone_id` (role `pickup_zone`, kind `zone`) is correct.
- **`sim_time` in an output name (`config.yaml:163`, `entered_sim_time`).** The
  lifecycle-timeline rule, next to its `history_interval` example, now says a
  `history_interval` or `history_point` fact's time columns take domain names and no
  output column name carries `sim_time`, `lead_sim_time` or `joined_sim_time`. The
  blind config's `entered_sim_time` misses this rule; the config is left as evidence.

The gap table's `L` numbers predate these two folds: skill lines after § Naming sit
14 lower, and lines after the `fact-from-history-interval` example 18 lower.

# Sprint: s1-teaching (the recipes and readme text that teach what S1 built)

## Purpose

An export author learns forge by copying a recipe, and no recipe shows three things S1
shipped: splitting a kind by lifecycle state, the journey grain, and a foreign key taken
from a history row's own value. This sprint adds those recipes, corrects the recipe text
S1 made false, and corrects the readme every dimensional export ships, which tells its
reader that a key into a type-2 dimension already picks the version.

The specification is the canonical docs, not a design doc:
[`state-selection.md`](../../architecture/state-selection.md),
[`row-predicates.md`](../../architecture/row-predicates.md),
[`selection-spine.md`](../../architecture/selection-spine.md),
[`dimensional.md`](../../architecture/dimensional.md) (§ Foreign keys, § The journey grain).

## Scope

**Capabilities touched:**
- recipes: five new ones, a second recipe world to run them, the index.
- companion readme: the dimensional template's two passages on type-2 keys.
- export-config skill: its pointers to recipes, and what it says of the recipe fixture.

**Not included:** any change to what an export computes; a recipe for the version-window
join; `state` in a published example config; an element-field `where` recipe (the corrected
text states it); the writers' DuckDB settings (fold finding 2).

## Success Criteria

- [ ] C1. Each new recipe runs through its family's gates, the determinism gate and, for the
      three modes that write tables, the drip acceptance at all four windows.
- [ ] C2. The pathway world passes every conformance check with nothing skipped.
- [ ] C3. The bed world is unchanged: no existing `expect.yaml` and no golden built from it moves.
- [ ] C4. No recipe comment or index row says an element field cannot be a `where` key, or that
      a member who returns repeats the owner's row.
- [ ] C5. The dimensional readme says a key into a type-2 dimension names the entity, and each
      of the two joins it gives returns one row per fact.
- [ ] C6. Over the 22 published runs only the six `dimensional-readme.md` files move, by exactly
      the lines in § The readme text.
- [ ] C7. The index lists every recipe folder and every row names a folder.

## Contracts

### The readme text (Phase 1)

`src/fabulexa_forge/exporters/companion/templates/dimensional.md`. Six lines replace six;
every other byte stays. From:

```
columns. A fact's foreign key into an SCD-2 dimension is the dimension's
surrogate key as of the fact's own timestamp — resolved once at build time,
not re-derived by the consumer.
```
```
columns; for an SCD-2 dimension, either join on its current-row surrogate key
(if you only need current attributes) or perform the validity-interval join
above (if you need attribute-as-of-the-fact).
```

to:

```
columns. A foreign key into an SCD-2 dimension names the entity, not one of
its versions: it holds the entity's key, which every version row of that
entity repeats. A join on the key alone returns one row per version.
```
```
columns. For an SCD-2 dimension, add the condition that picks one version:
`valid_to IS NULL` for the entity's current attributes, or the
validity-interval join above for its attributes as of the fact.
```

### The pathway world (Phase 2)

`tests/recipes/_pathway_fixture.py`, through `write_emit` only:

```python
def build_pathway_emit(dest: Path) -> None:
    """Build the pathway world into dest: patients moving through an emergency
    department and onto wards.

    Deterministic: every value is fixed, no randomness, no clock. Passes every
    conformance check with nothing skipped.

    Args:
        dest: Directory to write run.duckdb and base.json into (created if absent).
    """
```

Same calendar as the bed world: runtime 2024-01-01T00:00:00 UTC, trunk sliced at 3×DAY,
so every recipe drips over the acceptance suite's four day-windows. No unit capacity, no
engine kind, no pins.

- `ward` (dimension, listed): `w001` Cardiology, `w002` Surgery; `prop__name` constant; created 0.
- `patient` (dimension, listed): `prop__name` constant; `prop__ward`, a **tracked** fixed
  reference to `ward`; lifecycles `ed_visit`, `inpatient_stay` in that order; empty
  `roles__bound` / `roles__output`.
- `ed_visit`: `waiting` (initial), `in_treatment`, `admitted` (terminal), `sent_home` (terminal).
- `inpatient_stay`: `on_ward` (initial), `went_home` (terminal). No terminal state
  deactivates the record. Every state and lifecycle carries a description.

| Instant | p001 Alice | p002 Bob | p003 Cara |
|---|---|---|---|
| day 1, 00:00 | arrives, `waiting` | | arrives, `waiting` |
| day 1, 06:00 | `in_treatment` | | |
| day 1, 12:00 | `admitted`; `on_ward`, ward w001 | arrives, `waiting` | `in_treatment` |
| day 1, 18:00 | | `in_treatment` | `admitted`; `on_ward`, ward w001 |
| day 2, 00:00 | | `sent_home` | |
| day 2, 12:00 | moves to ward w002 | | |
| day 2, 18:00 | | | `went_home`; ward cleared |
| day 3, 00:00 | still on w002 | back: `waiting`, run 2 | |

Day 1 is 2024-01-02. `history` holds 32 rows: the changes above plus the creation rows
(a lifecycle not yet started is state NULL, run 0; `ward` is NULL).

### Choosing a world (Phase 2)

In `tests/recipes/_harness.py`:

```python
RecipeWorld = Literal["bed", "pathway"]

WORLD_BUILDERS: dict[RecipeWorld, Callable[[Path], None]]
"""Each recipe world's emit builder."""
```

`RecipeExpectation` and `StreamRecipeExpectation` gain `world: RecipeWorld = "bed"`, "the
recipe world the config runs against". `conftest.py` gains the session fixture
`recipe_emit_dirs: dict[RecipeWorld, Path]`; `recipe_emit_dir` stays (the bed world). The
dimensional, source, base and streaming gates, the determinism gate and the horizon
acceptance pick the emit by the recipe's `world`. Corrupt recipes run on the bed world and
take no key.

### The five recipes (Phase 2)

Each `config.yaml` opens with the house header (what it demonstrates, the rule, "Fixture
world (pathway emit)", the output), and each `expect.yaml` declares `world: pathway`, exact
columns, exact counts and the rows below. One lesson each; no two repeat one.

**`dim-type1-state-split`.** Two type-1 dims over `patient`, columns `patient_id`,
`patient_name`. `dim_ward_patient` `state: {inpatient_stay: on_ward}` holds p001 Alice;
`dim_never_admitted_patient` `state: {inpatient_stay: [null]}` holds p002 Bob.
*Teaches:* `state` against `where` (a lifecycle moves, so its column is refused as a `where`
key); `[null]` is "never started it". Cara went home, so she is in neither table: a table
holds a record *while* it is in the states, not because it once was. Comment: an fk into
such a dim is NULL for a patient it does not hold.

**`source/source-state-split`.** `ed_patients` `state: {ed_visit: [waiting, in_treatment]}` and
`past_ed_patients` with the `not_in` of the same list, `columns` name, state, run; the log
`versions` with one events source per table, the same `state`, `item_type` `ed_patient` /
`past_ed_patient`, `only: [name, state__ed_visit]`.
*Teaches:* `not_in` is the exact complement, so every patient is in exactly one table; a move
is a `destroy` in one table's log and a `create` in the other's at one instant.
`ed_patients`: p002 (waiting, run 2). `past_ed_patients`: p001, p003 (admitted, run 1).
`versions`, 14 rows, by `id`: 1 create p001; 2 create p003; 3 update p001; 4 create p002;
5 destroy p001; 6 update p003; 7 create p001 (past); 8 update p002; 9 destroy p003;
10 create p003 (past); 11 destroy p002; 12 create p002 (past); 13 create p002; 14 destroy
p002 (past). Comment: two sources over one kind must be provably disjoint on one lifecycle.

**`streaming/stream-state-split`.** Topics `ed_patients` (`state: {ed_visit: [waiting,
in_treatment]}`, `properties: [name, state__ed_visit]`, `only: [state__ed_visit]`) and
`ward_patients` (`state: {inpatient_stay: on_ward}`, `properties: [name, ward]`, `only: [ward]`).
*Teaches:* entering is a `c`, leaving a `d`; a consumer must accept several `c` and `d` per
key; a `d` here is a move, not a deletion; replayed to the end the topic is the live table.
`ed_patients`, 10 events (seq op id): 1 c p001, 2 c p003, 3 u p001, 4 c p002, 5 d p001,
6 u p003, 8 u p002, 9 d p003, 11 d p002, 14 c p002 (`waiting`). `ward_patients`, 4: 7 c p001
(w001), 10 c p003 (w001), 12 u p001 (w002), 13 d p003.

**`fact-from-journey`.** `fact_patient_pathway`, `{grain: journey, kind: patient, lifecycles:
[ed_visit, inpatient_stay]}`, key `[patient_id, pathway, episode_number, entered_sim_time]`,
columns those plus `state`, `left_sim_time`. 13 rows, as hours from the anchor:
p001 ed 1: waiting 24–30, in_treatment 30–36, admitted 36–open; p002 ed 1: waiting 36–42,
in_treatment 42–48, sent_home 48–72, ed 2: waiting 72–open; p003 ed 1: waiting 24–36,
in_treatment 36–42, admitted 42–open; p001 stay 1: on_ward 36–open; p003 stay 1: on_ward
42–66, went_home 66–open.
*Teaches:* one table carries every lifecycle of a type; a new run is a new episode (Bob); a
lifecycle never started has no row (Bob's stay); a terminal state stays open until the next
run; key on the raw instant.

**`fact-fk-via-value`.** `dim_ward` (`ward_id`, `ward_name`; 2 rows) and `fact_ward_stay`,
`{grain: history_interval, kind: patient, property: ward, where: {value: {not_in: [null]}}}`,
key `[patient_id, entered_sim_time]`, `ward_id` as `fk: {to: dim_ward, via: value}`,
`entered_sim_time`, `left_sim_time`. 3 rows: p001 w001 36–60; p001 w002 60–open; p003 w001 42–66.
*Teaches:* each stay keeps the ward it was in; `via: reference` would give every row the
patient's ward at the tape's end (w002 on both of Alice's, NULL on Cara's). The `where` drops
the time on no ward after the intervals form. Comment: into a type-2 dim the key is the
entity's, and the version is picked by the window join.

## Phases

Gate for every phase: the union in `state.yaml` (4.3 to 5.2 min measured on S1), then the
hygiene pair. Minutes below are set from what S1 sprint 3's commits show (57 min against an
estimate of 175).

### Phase 1: the readme text (15 min)

**Delivers:** the corrected template. **Demo:** exports a type-2 dim and a fact, then runs the
join on the key alone (10 rows for 4 facts) and each join the readme gives (4).
**Contracts:** § The readme text. **Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/companion/templates/dimensional.md` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/exporters/test_companion_integration.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `docs/sprints/s1-teaching/demos/phase_1_type2_key.py` |

**Tests:**
- The dimensional readme says the key names the entity and the text "surrogate key" is gone.
- On the bed world, `dim_patient` type 2 on `status` and a fact over `patient.status` changes
  with `fk: {to: dim_patient, via: reference}`: 4 facts; the key alone joins to 10 rows; with
  `valid_to IS NULL`, 4; with the validity interval, 4, each on the version holding the fact's
  own status. Mutant: the interval's upper bound dropped.
- **Predicted golden moves:** the `dimensional-readme.md` digest of `drip-dimensional`,
  `export-dimensional` and `export-dimensional-grains` in each of the two files: six digests,
  no other line. (Measured at planning with this exact text.)

### Phase 2: the pathway world and the five recipes (30 min)

**Delivers:** the world, the routing, the recipes, their index rows. **Demo:** builds the world,
runs the five configs through the CLI and prints each table and topic.
**Contracts:** § The pathway world, § Choosing a world, § The five recipes.
**Steps:** `source → author` (world and routing, then the recipes).

| Action | File |
|--------|------|
| Create | `tests/recipes/_pathway_fixture.py` |
| Modify | `tests/recipes/_harness.py` |
| Modify | `tests/recipes/conftest.py` |
| Modify | `tests/recipes/test_recipes.py` |
| Modify | `tests/recipes/test_source_recipes.py` |
| Modify | `tests/recipes/test_base_recipes.py` |
| Modify | `tests/recipes/test_stream_recipes.py` |
| Modify | `tests/recipes/test_determinism.py` |
| Modify | `tests/recipes/test_recipe_conformance.py` |
| Modify | `tests/incremental/test_horizon_acceptance.py` |
| Modify | `Makefile` |
| Modify | `.pre-commit-config.yaml` |
| Create | `examples/recipes/dim-type1-state-split/config.yaml` |
| Create | `examples/recipes/dim-type1-state-split/expect.yaml` |
| Create | `examples/recipes/fact-from-journey/config.yaml` |
| Create | `examples/recipes/fact-from-journey/expect.yaml` |
| Create | `examples/recipes/fact-fk-via-value/config.yaml` |
| Create | `examples/recipes/fact-fk-via-value/expect.yaml` |
| Create | `examples/recipes/source/source-state-split/config.yaml` |
| Create | `examples/recipes/source/source-state-split/expect.yaml` |
| Create | `examples/recipes/streaming/stream-state-split/config.yaml` |
| Create | `examples/recipes/streaming/stream-state-split/expect.yaml` |
| Modify | `docs/recipes/README.md` |
| Create | `docs/sprints/s1-teaching/demos/phase_2_pathway_recipes.py` |

`Makefile` and the pre-commit mypy hook name the bed fixture file; add the new one beside it.
The index gains the five rows, § The pathway world (tables and timeline, after the bed
world's), the build command for it, and `world:` in § The expect.yaml schema.

**Tests:**
- The conformance test runs over both worlds: no failure, no skip.
- Each recipe: config load, run-and-assert, folder well formed, names guard (streaming),
  determinism (table modes), drip to one-shot and honest at each of four cutoffs (table modes).
- Each `expect.yaml` states every count and every row or event listed above.
- Mutants, one per recipe, each killed by its own `expect.yaml`: the `state` entry removed
  (three recipes); `lifecycles` cut to `[ed_visit]`; `via: value` replaced by `via: reference`.
- No bed-world `expect.yaml` and no golden is touched (`git diff --stat`).

### Phase 3: the text S1 made false, and the skill (12 min)

**Delivers:** corrected comments, index rows and skill. **Demo:** runs an element-field `where`
on a membership stream and a bed whose patient returned through `via: membership`, showing
one event kept and one row, as the corrected text says.
**Contracts:** none. **Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `examples/recipes/streaming/membership-owner-where/config.yaml` |
| Modify | `examples/recipes/fact-fk-via-membership/config.yaml` |
| Modify | `docs/recipes/README.md` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Create | `docs/sprints/s1-teaching/demos/phase_3_corrected_text.py` |

- `membership-owner-where` (two comments and the index row): a `where` on a membership stream
  reads the owner's creation-constant columns (`prop__ward`) **and** the interval's own fields
  (`elem__claim`, `member__subject__kind`, `member__subject__id`); this recipe shows the owner side.
- `fact-fk-via-membership` (the cardinality comment and the index row): one row per owner and
  *distinct* member. A patient who returns to the bed does not repeat its row; two patients do
  give two rows, unless `where` narrows them. Config and expected output stay.
- The skill: the recipe table names the new recipes and the second world; its state, journey,
  tracked-reference and split rules, and § Per mode, each point at their recipe; the fixture
  step builds either world; § When authoring a recipe says how `world:` is chosen; its
  streaming paragraph stops saying a membership `where` reads the owner's columns only.

**Tests:** the two recipes' gates, with both `expect.yaml` files untouched. A read of every
non-corrupt recipe comment that mentions `where`, fan-out or element fields, listed in the review.

### Phase 4: cleanup (15 min, 16% of the sprint)

**Delivers:** the small findings below and those the phase reviews open. **Demo:** prints the
index against the folders. **Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `docs/recipes/README.md` |
| Create | `tests/recipes/test_recipe_index.py` |
| Create | `docs/sprints/s1-teaching/demos/phase_4_index.py` |

**Tests:** every recipe folder of the four table, stream and corrupt families and base has an
index row, and every row's folder exists. Mutants: a row removed; a row naming a missing folder.

### Sprint end (not a code phase), 20 min

Heavy runs wait until the nightly run releases the gate (it holds it about 02:00 to 04:30).

1. **Sprint review:** `/review-sprint`, then a reviewer over the whole diff (files read listed,
   each criterion's deciding test cited). 10 min.
2. **The compare**, run bare (the kit gates each world itself); about 1 min each way in sprint 3.
   Baseline: `git worktree add --detach ~/projects/worktrees/s1t-baseline-d58b983 d58b983`,
   `uv sync --all-extras`, then
   `REPO=/home/leo/projects/worktrees/s1t-baseline-d58b983 ~/.claude/handoffs/s5-design/clean-identity/run_all.sh capture ~/.claude/handoffs/s1-teaching/compare/baseline`
   and, on the final tree,
   `REPO=/home/leo/projects/worktrees/s1-teaching ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare ~/.claude/handoffs/s1-teaching/compare/baseline`.
   `REPO` is required: without it the kit reads the main checkout.
   **Predicted (22 runs, kit exit 1 by design):** 16 runs `match` (6 base, 5 source, 5 stream).
   The 6 dimensional runs (nhs, retail, ride-sharing, ride-sharing-marketplace, saas-billing,
   security-logs) `DIFFERS` by one file each, `dimensional-readme.md`. Every CSV, manifest,
   notice line and exit code is equal. Anything else is a defect fixed in the sprint.
3. **The line check** (C6): `~/.claude/handoffs/s1-teaching/readme_check.py`, to be written. It
   exports the six dimensional configs on the final tree, puts the six old lines back in each
   readme (each new passage must occur exactly once) and requires the SHA-256 the capture
   recorded. A match proves the readme moved by those lines alone. Written against the
   spanning fixture first, whose six old digests are in git at d58b983, with a mutant killed
   (one other character changed). One real run under `gate --exclusive`, about 1 min.
4. **Doc commit:** the sentences this sprint makes false: `dimensional.md` § The journey grain
   ("No recipe covers either…"), `CAPABILITIES.md` (split by lifecycle state, "No published
   config or recipe uses `state` yet": a recipe now does, no published config does).
5. **Demos twice, `evidence.md`**, then "Control session: READY FOR CI <sha>". CI is the
   integration check; no local `make check`.

**Total: 92 min** (15 + 30 + 12 + 15 + 20).

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal in a test or source file; compare against
  `SUPPORTED_BASE_FORMAT_VERSION`.
- Read pytest's own summary line and exit code before any commit. Single scripts run under
  `timeout 300`; a timeout is a failure to diagnose.
- Suites and mutant runs are shuffled; never `-p no:randomly`. The gate in `state.yaml` is the
  widest local run.
- Parallel agents get disjoint file lists. Kill only your own processes, by PID, never by
  pattern. `rm` only a literal path or `"${VAR:?}"` set in the same command, never a command
  substitution, never chained after another command.
- Real emits only under `gate --exclusive`, only at sprint end, only from
  `~/.cache/forge-control/emits/4a284c048`. Never `flock` the lock files.
- Phase reviews list each file of the diff they read and cite each claim's deciding test by
  file and line; an approval without the list is re-run.
- Mutant checks edit a copy, or edit and restore the file, proven by `cmp`.
- Do not push, merge or tag. Do not write in `~/projects/leos_claude_starter`.

## Sprint decisions

1. **A second small world, not a larger bed world.** Options: (a) give the bed world's patients
   a lifecycle and a tracked reference; (b) add a new type with them to the bed world; (c) a
   second world. Chosen: (c). It teaches better: the bed world's story is waiting for and
   holding a bed, told by collections, and its patients' `status` already reads pending,
   active, discharged, so a lifecycle there would say the same thing twice. The pathway world
   needs what the bed world lacks: a return visit, two lifecycles, a move between wards. It
   also costs least: measured on 16 golden and recipe suites (1,017 tests, all passing at d58b983), one
   lifecycle on the bed world's patient breaks 81 (42 corrupter goldens, 27 playback goldens,
   2 fold goldens, 9 base and source recipes, 1 conformance claim), and one new type breaks
   62 (the same 42, 9 playback, 6 base recipes among them); (c) moves nothing. The price is a second world for authors to
   read and a `world:` key in `expect.yaml`. *Would change:* a recipe that needs a lifecycle and
   a capacity collection in one story.
2. **The world keeps the bed world's calendar.** The drip acceptance reads days 1 to 3 in four
   windows; a longer tape would need its own window list. Within them Bob leaves and returns
   on window edges, so the split tables change at every cutoff.
3. **`world:` in `expect.yaml`, defaulting to the bed world.** Options: a sub-directory per
   world (the corpus is laid out by mode, and the index would split); a required key (about 60
   files edited to say "bed"); a default. Chosen: the default, as `format:` already does in the
   same file. It is a test key, not author config. *Would change:* a third world.
4. **Five recipes, and each `state` recipe has its own lesson.** One split shown three times
   would teach one thing. Dimensional shows `[null]` and "while it is in them"; source the
   exact complement and the paired log; streaming enter, exit and return. Lost: a separate
   recipe for the log, since a split table and its log are one decision for the author.
5. **`via: value` lands in a type-1 dimension.** A type-2 one would add the window join, a
   second lesson. The comment and the corrected readme carry it.
6. **The readme says "entity", and gives both joins.** Options: only delete the false
   sentence; state the rule and the two conditions. Chosen: the second, since a reader who
   joins on the key alone gets silently multiplied rows. The word "surrogate" goes: the key
   may be an engine id, a creation-order number or a presentation id.
7. **Contracts by the planning session, from a prototype** (`~/.claude/handoffs/s1-teaching/prototype/`).
   Every count and row above was read from its output at d58b983. No architect agent: the one
   interface is a test key.

## What Doesn't Change

- Every exporter, the config models, the reader, derivations, writers, playback, the mixer:
  no `.py` file under `src` changes.
- `tests/recipes/_recipe_fixture.py` and everything built from it: existing `expect.yaml`
  files, corrupt recipes, the demo emit, the fold, playback and corrupter goldens.
- The source and base readme templates. `docs/examples/` (configs, READMEs, overlays).
- The corrupt-config skill: its recipes stay on the bed world.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/companion/templates/dimensional.md` | type-2 key text (P1) |
| `tests/exporters/companion/test_readme.py`, `tests/exporters/test_companion_integration.py` | text and join tests (P1) |
| `tests/integration/golden/clean_identity/spanning.json`, `spanning-rejoin.json` | six readme digests (P1) |
| `tests/recipes/_pathway_fixture.py` | the second world (P2) |
| `tests/recipes/_harness.py`, `conftest.py`, five recipe gate modules, `test_recipe_conformance.py`, `tests/incremental/test_horizon_acceptance.py` | world routing (P2) |
| `Makefile`, `.pre-commit-config.yaml` | type-check the new fixture (P2) |
| `examples/recipes/` (five new folders) | the recipes (P2) |
| `examples/recipes/streaming/membership-owner-where/config.yaml`, `fact-fk-via-membership/config.yaml` | comments (P3) |
| `docs/recipes/README.md` | rows and world (P2), false rows (P3), missing rows (P4) |
| `.claude/skills/export-config/SKILL.md` | recipe pointers (P3) |
| `tests/recipes/test_recipe_index.py` | index against folders (P4) |
| `docs/sprints/s1-teaching/demos/phase_{1,2,3,4}_*.py` | demos |

## Findings at planning

- **F1 (small): the index omits two recipes**, `fact-from-records` and
  `source/source-domain-vocabulary`, and nothing checks it. Older than S1. Phase 4.
- **F2 (small, caused by S1): the export-config skill says a membership stream's `where` reads
  the owner's columns only.** Element fields are keys too. Phase 3.
- **F3 (small, caused by S1): two index rows and three recipe comments are false** (fold
  finding 1). Phase 3.
- **F4 (medium, scheduled here): the dimensional readme's type-2 key text** (the vault finding
  in the brief). Phase 1; resolved in the vault at acceptance.

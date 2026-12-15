# Sprint: history-value-fk (S1 cut, sprint 3: a tracked reference's past value as a foreign key)

## Purpose

An author gives a history fact a foreign key to the record its *past value* named:
`{grain: history_interval, kind: driver, property: zone}` with
`{name: zone_id, fk: {to: dim_zone, via: value}}` is one row per stay of a driver in a
zone, joined to `dim_zone` like every other fact. Today the row's `value` is the target's
engine id, which no dimension carries, so the fact joins nothing and
ride-sharing-marketplace ships no driver-zone fact.

Design: `docs/architecture/pending/lifecycle-selection-and-predicates.md` ("the doc")
§ 10, § Dimensional foreign key, § Validation Rules, Decision 17, Claim 27. The cut:
`docs/sprints/lifecycle-selection-and-predicates-cut.md`. Sprints 1 and 2 are merged
(PRs #105, #106). This spec gives contracts, phases and tests; the doc gives the
semantics and the reasons.

## Scope

**Capabilities touched:**
- config grammar: `fk.via: value` and its parse refusals.
- derivations: the hop chain of a value edge (`resolve_value_path`).
- dimensional: the value edge on `history_point` and `history_interval` (fixed, any-kind
  and self references, further hops, closure, surfaces, unresolved references), its
  refusals, its window reading.
- published: ride-sharing-marketplace's `fact_driver_zone` (config, README); the
  export-config skill's text this sprint makes wrong.

**Not included:** an as-of foreign key that picks a type-2 destination's version (the
consumer joins on the version window; the doc's Decision 17 says what would change it); a
recipe for `via: value` (finding F2); an `init` proposal for it (sprint decision 8); the
canonical architecture docs (the S1 fold, after this sprint).

## Success Criteria

- [ ] On a history grain over a reference, `via: value` renders each row's value as the
      destination's elected key, closed over its population; NULL for a NULL value, for a
      target outside the population and for an any-kind value of another kind (Claim 27).
- [ ] A type-2 destination joins on its durable key, and the consumer's window join finds
      exactly one version per stay.
- [ ] A drip drained to the end equals the one-shot export.
- [ ] `via: value` elsewhere, or over a property that is not a reference, is
      `FkValueNotReference`; with a membership field it is refused at parse.
- [ ] ride-sharing-marketplace ships `fact_driver_zone`; its README answers "which zones
      do drivers drain into", and the fact's SQL runs on the real export.
- [ ] Every other published export is byte-identical, manifests included (Claim 1).
- [ ] Every published export peaks under 4 GiB, wall and peak within 50% of the timing
      log's median (Claim 28).

## Contracts

### Phase 1

`config/models.py`, `FkClause`:

```python
via: Literal["reference", "membership", "value"]
"""Which edge to pathfind along: a declared reference, a membership interval, or
(`value`, history grains only) the reference the history row's own `value` names."""
```

`path`'s docstring adds: under `via: value` the chain starts with the grain's own
property column (an any-kind one in `PathHop` form unless it is the last entry).
`membership_fk_shape` refuses, under `via: value`, each of `where`, `member_field`,
`property`, `as_of`, `member_path`: `"fk with via='value' may not set membership fields:
[...]"`, the wording of `via: reference`'s refusal. `path` and `target_key` are admitted.

`errors.py`:

```python
class FkValueNotReference(ExportError):
    """An `fk: {via: value}` on a grain that is not history_point or
    history_interval, or over a property that is not a reference. Message
    names the fk column and either the grain and the two grains that carry a
    history value, or the kind and property."""
```

`derivations/reference_resolution.py`:

```python
def resolve_value_path(
    kind: str,
    property_name: str,
    to_kind: str,
    path_hint: "Sequence[str | HopHint] | None",
    sidecar: "Sidecar",
    context_label: str,
) -> tuple[ReferenceHop, ...]:
    """The hop chain of a history value's edge: the property's own hop, then
    the reference hops from the kind it lands on to `to_kind`.

    The first hop is `prop__<property_name>`'s; its reference is read from the
    history value, every later hop from records cells. Without a hint a fixed
    reference lands on its `references` kind and the rest is
    `resolve_reference_path` from there (so a reference to the grain's own
    kind is one hop, never the record itself); an any-kind reference lands on
    `to_kind`, which must be in its `references_kinds`. With a hint,
    `resolve_path_hint` resolves the whole chain from `kind`, and its first
    entry must be the property's column.

    Args:
        kind: The history grain's record kind.
        property_name: The grain's property; a reference of `kind` (the
            caller has checked it).
        to_kind: The destination dim's source kind.
        path_hint: The fk's `path`, or None.
        sidecar: The open emit's sidecar.
        context_label: `table.column`, for error messages.

    Returns:
        The hops, never empty; the first is the property's.

    Raises:
        ExportError: ReferencePathResolvable, in its one message form: no
            path or several from the landing kind; an any-kind property
            without a hint whose `references_kinds` lack `to_kind` (the
            reason says to supply `path`); a hint that is empty or starts at
            another column (the reason names the grain's property); any
            `resolve_path_hint` refusal.
    """
```

`exporters/dimensional/fk.py`:

```python
def build_value_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    destination: "TableDecl",
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> FkRender:
    """Build the FK render of a `via: value` FK: the history row's `value` is
    the edge's first reference (doc § 10).

    A fixed reference's value is the target's id. An any-kind value
    `<kind>:<id>` is split by `split_any_kind_history_value` and gives its id
    only on rows naming the first hop's kind, NULL on the others. With no
    further hop the value is the edge's reference, a translated site (no
    index cell); with further hops the reference-path relation from the
    landing kind, one row per record_id, is joined on the value's id, and the
    last hop's records cell is the site, as for `via: reference`. Closure,
    surface and unresolved references are `_fk_value`'s, every FK form's.
    Never multiplies a grain row.

    Args:
        col_decl: The FK column declaration (fk.via == 'value').
        table_decl: The output table declaration; its source gives the kind
            and property.
        destination: The fk's destination dim declaration.
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        The FkRender.

    Raises:
        FkValueNotReference: The grain is not a history grain, or its
            property is not a reference of the kind.
        ExportError: ReferencePathResolvable (`resolve_value_path`).
        SidecarStructureError: As `build_edge_render`.
    """
```

Behaviour changes to existing functions (signatures unchanged):
- `build_fk_expr` dispatches `via: value` to `build_value_fk_expr`. The grain check runs
  there, so every grain reaches `FkValueNotReference`, not a Binder error.
- `check_fk_slice_only` checks a value edge's hops after the first (the first reads
  `history`, which holds no `slice_only` property). `via: membership` is unchanged.
- `_channel_variance` (windowing): after the destination-population reading every FK
  form shares, a value edge is horizon-invariant iff each hop after the first is, by
  `_reference_fk_variance`'s per-hop rule (and its `history_tracked` availability rule
  when such a hop exists). The value itself never changes on a row.

### Phase 2

None (config, README, skill text and tests).

## Phases

Every phase: pre-commit on the touched files; the phase gate, shuffled (never
`-p no:randomly`, not even for a mutant run), its pytest summary line read before any
commit; the hygiene pair. Every behaviour change has a fixture test and a mutant killed by
an assertion (a copy edited, or the file edited and restored, proven by `cmp`). The phase
note records the gate's minutes and count, the mutants and their killing assertions
(file:line), and the findings opened and closed, sized. Each phase appends its visible
changes to `~/.claude/handoffs/s1-design/for-fold/history-value-fk.md`.

**The phase gate (every phase), 4.3-5.2 min measured in sprint 2:** sprint 2's union set
with the two suites it widened to on the way (`tests/writers`, `tests/qa/test_trace_domain.py`):
the command in `state.yaml`. It proves that every reader of the config models and of the
dimensional compile holds in random order.

**Clean-identity goldens: no entry moves in any phase.** `via` is an existing key and no
field is added, so no config's echo, cursor fingerprint or output changes. A moved entry
is a defect fixed in the phase.

### Phase 1: the value edge

**Delivers:** `fk: {via: value}` on the history grains, end to end: grammar, hop chain,
render, refusals, slice-only and window readings.
**Claims:** 27 (all of it, on fixtures); 1 (goldens unmoved).
**Demo:** on the driver-zone world: `fact_driver_stay` with each stay's zone key; the
same fact joined to a type-2 `dim_zone` on the stay's start, one version per stay; the
key of the region one hop further; the two refusals' messages.
**Steps:** `source → author (2 groups)`. The source step also writes the fixture world and
the demo.
**Estimate:** 60 min (source 20, author 20, gate 5, review 8, fixes 5, demo and commit 2).

**The driver-zone world** (`tests/_support/driver_zone_world.py`, through `write_emit`;
hours from the anchor, sliced at 40): `region` r1, r2; `zone_market` z3, z1, z2 in
record_index order 0, 1, 2 (index and id order disagree), presentation ids minted, a
constant `region` (z1 r1; z2, z3 r2) and a tracked `surge` (z1 `low` at 0, `high` at 20;
the others `low`); `driver` d1 (zone z1 at 0, z2 at 10, z1 again at 30; tracked
self-reference `mentor` NULL at 0, d2 at 10) and d2 (created 5; zone NULL, z3 at 20;
mentor NULL). The any-kind cases use the spanning fixture's `engine__queue.head` (q02:
NULL at 10, `order:o03` at 20, `customer:k02` at 60).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/derivations/reference_resolution.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Create | `tests/_support/driver_zone_world.py` |
| Create | `tests/exporters/dimensional/test_value_fk.py` |
| Modify | `tests/config/test_models.py` |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Modify | `tests/exporters/dimensional/test_windowing.py` |
| Create | `docs/sprints/history-value-fk/demos/phase_1_value_fk.py` |

**Tests** (group A, `test_value_fk.py`):
- Each stay renders its own zone under `record_id`, `record_index` and `presentation_id`
  (z1, z2, z1; NULL, z3), on both history grains. Mutant: the hop reads the driver's
  records cell; killed on d1's stay at 10.
- A NULL value renders NULL, with no notice.
- Closure: `dim_zone` with `where` excluding z3 gives d2's second stay NULL. Mutant: the
  population narrowing skipped.
- Any-kind: into `dim_customer` only q02's row at 60 has a key; into `dim_order` only the
  row at 20. Mutant: the kind match dropped (o03 would render in the customer key).
- Self-reference: `mentor` into `dim_driver` gives d1's interval at 10 the key of d2.
  Mutant: the pathfind starts at the grain's kind (a zero-hop path gives d1 itself).
- Further hops: `zone` into `dim_region` without a hint (r1, r2, r1; NULL, r2); `head` into
  `dim_customer` with `path: [{column: prop__head, kind: order}, prop__customer]` gives
  k01 at 20 only.
- `where: {value: z1}` beside the fk keeps d1's two z1 stays, each with its key and its
  own end.
- A type-2 `dim_zone`: the fk is the durable key; joined on
  `valid_from <= entered < valid_to` (open end unbounded) each non-NULL stay meets exactly
  one version, d1's stay at 0 the `low` one and at 30 the `high` one.
- Unresolved references: after a corrupt run deletes z2, d1's stay at 10 renders `z2`
  under `record_id` and its recorded key under `record_index` and `presentation_id`, and
  NULL into `dim_region`; an unrecorded id (the history row hand-edited to name no zone)
  renders the id under `record_id`, and NULL with one `reference-unrenderable` notice
  counting 1 under `record_index`.
- Drip: three windows through the incremental driver, drained, equal the one-shot table
  (`(driver_id, entered, left, zone key)` rows), with an unfiltered and with a `where`
  destination.
- `FkValueNotReference` on the records, membership and journey grains and over
  `state__loyalty`, each message naming the column. Mutant: the grain check removed
  (a Binder error, or another error, reaches the author).
- A `slice_only` second hop is refused by the slice-only check, naming the column.
  Mutant: the value branch returns early.

**Tests** (group B, the existing files):
- `test_models.py`: `via: value` parses with `path` and `target_key`; each of the five
  membership fields is refused (parametrized).
- `test_reference_resolution.py`, `resolve_value_path`: fixed to its own target (one hop);
  self-reference (one hop); fixed then one further hop; several further paths refused,
  naming each; any-kind without a hint to a listed kind and to an unlisted one; a hint as
  bare column, as `PathHop`, empty, and starting at another column.
- `test_windowing.py`: a value fk with no further hop and an unfiltered destination is
  invariant (`append`, and admitted in `key`); a destination with `where` on a tracked
  column is `upsert`; a tracked further hop varies and is refused in `key`. Mutant: value
  edges read as always invariant.
- Existing tests that must still pass: the whole gate, goldens unmoved.

### Phase 2: the driver-zone fact and the skill

**Delivers:** ride-sharing-marketplace's `fact_driver_zone`, the README lesson it makes
possible, and the export-config skill's tracked-reference rule rewritten.
**Claims:** 27 on the published declaration (fixture half).
**Demo:** the published declaration, unedited, exported on the driver-zone world: its
rows, its key, and each zone's stays by home and visiting drivers (the README's query also
needs the driver journey, which this world does not run; it runs at sprint end).
**Steps:** none.
**Estimate:** 40 min (config, README and skill 18, test and demo 7, gate 5, review 6,
fixes and commit 4).

The declaration (names follow the world's other interval facts, sprint decision 5):

```yaml
- name: fact_driver_zone
  role: fact
  source: {grain: history_interval, kind: driver, property: zone}
  key: [driver_id, entered_sim_time]
  columns:
    - {name: driver_id, fk: {to: dim_driver, via: reference}}
    - {name: zone_id, fk: {to: dim_zone, via: value}}
    - {name: entered_sim_time, from: sim_time}
    - {name: entered_at, derived: {timestamp: {source: sim_time}}}
    - {name: entered_date_key, date_ref: {source: sim_time}}
    - {name: exited_at, derived: {timestamp: {source: lead_sim_time}}}
```

with a `description` on the table and on every column, as its siblings have. Facts
measured at planning on the 4a284c048 emit, for the header and the README (the sprint-end
run confirms them):
- 5,777 stays: 2,073 log-ons (each at the driver's base zone), 2,610 trip ends, 1,094
  returns to base. No NULL zone.
- A driver's last stay stays open after it logs off (2,073 open stays, 13 drivers online):
  the trap. Time in a zone ends at the driver's `offline` row in `fact_driver_journey`.
- Driver-hours stood in each zone against the hours of the drivers based there: Downtown
  3,440.7 against 2,664.3, Midtown 2,314.6 against 2,690.8, Riverside 1,699.4 against
  2,099.6. Trips drain supply into Downtown; Riverside, the zone that matches least, loses
  a fifth of its own.
- 1,820 of 6,520 matches found the driver away from its base.

Text to change: `dimensional.yaml`'s census line for history, the decision-log entry "Not
shipped: the driver's current zone" (now the fact's entry, saying why `via: value`), "What
each table teaches", "Traps" and the two `dim_driver` mentions of the current zone;
`README.md`'s config table row, the end of lesson two (the drift query, one SQL block), and
"What the configs cannot show" (finding F1: a match's `pickup_zone_id` is the driver's zone
on all 6,520 matches, so the bullet goes). `SKILL.md`: the sentence that calls a tracked
reference "the exception" whose interval fact joins nothing becomes the rule to write
`fk: {via: value}`, with the NULL and any-kind cases, `path`'s first entry, and the type-2
window join; `via: value` joins the fk forms in § Per mode.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/ride-sharing-marketplace/dimensional.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/README.md` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Create | `tests/exporters/dimensional/test_marketplace_driver_zone.py` |
| Create | `docs/sprints/history-value-fk/demos/phase_2_driver_zone_fact.py` |

**Tests:**
- `test_marketplace_driver_zone.py` (the pattern of `test_nhs_pathway_state.py`): the
  declaration read from the published YAML, exported unedited through the CLI on the
  driver-zone world beside thin dims under the config's own `keys`: the exact rows (five
  stays, `zone_id` the presentation ids) and a unique key. Mutants: `via: value` read as
  the records cell; the key on (`driver_id`, `zone_id`), which repeats on d1's return.
- `tests/recipes/test_example_configs.py` passes unedited (R1 loads the config; R6 reads
  the README's `table.column` tokens and SQL headers).
- Existing tests that must still pass: the whole gate.

### Phase 3: Cleanup

**Delivers:** the small findings of the sprint's touched code and its phase reviews,
time-boxed at 30 min (17% of 175); each behaviour change with a test and a mutant killed;
clean output byte-identical; no escalation kind. What does not fit is filed as medium.
Known at planning: `fk.py` `_find_member_field`'s docstring names `_reference_fields`; the
function is `reference_fields` (finding F3).
**Demo:** one block per finding that changes behaviour; for F3, the docstring names a
function the module has.
**Steps:** none.
**Estimate:** 30 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Create | `docs/sprints/history-value-fk/demos/phase_3_cleanup.py` |

Further files are those the reviews' findings name; the phase note lists each.

### Sprint end (not a code phase), 45 min

Each heavy run once, under `~/.claude/handoffs/control2/gate --exclusive`, recording wall,
peak and THP, against the timing log's median
(`cd ~/projects/leos_claude_starter/tools && python3 -m factory timings`, read only). A
move past 50% is fixed in the sprint.

1. **Sprint review** (`/review-sprint`, then a reviewer over the whole diff, listing the
   files it read and each claim's deciding test by file and line). 15 min.
2. **The compare** (Claims 1, 28), run bare (the kit gates each world itself). 6 min.
   Baseline tree: `git worktree add --detach ~/projects/worktrees/s3-baseline-c8578b0 c8578b0`,
   `uv sync --all-extras`; then
   `REPO=/home/leo/projects/worktrees/s3-baseline-c8578b0 ~/.claude/handoffs/s5-design/clean-identity/run_all.sh capture ~/.claude/handoffs/s1-design/compare/s3-baseline`
   and, on the final tree,
   `REPO=/home/leo/projects/worktrees/history-value-fk ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare ~/.claude/handoffs/s1-design/compare/s3-baseline`.
   **Predicted (22 runs; kit exit 1 by design):**
   - 21 runs `match`, every file including each manifest: 6 base, 5 source, 5 stream, and
     the dimensional runs of nhs, retail, ride-sharing, saas-billing and security-logs.
     `via: value` adds no field, so **no manifest echo moves** where no table is added.
   - ride-sharing-marketplace/dimensional.yaml `DIFFERS` by exactly three files:
     `fact_driver_zone.csv` new (5,777 rows); `dimensional-manifest.json`, which gains that
     table's entry and its declaration in the `config` echo; `dimensional-readme.md`, which
     gains its table and columns (its data dictionary). The 12 other CSVs, exit code and
     notices equal. Content check: both manifests parsed, the new one less
     `fact_driver_zone`'s entries equals the baseline's; the readme's diff is additions
     only.
   Any other difference is a defect fixed in the sprint.
3. **The marketplace export's gates**: one real run, after the same script on the
   driver-zone world with a mutant killed (the key on (`driver_id`, `zone_id`) reports a
   repeat). `~/.claude/handoffs/s1-design/real-emit/marketplace_dimensional.sh`, from
   sprint 2's `nhs_dimensional.sh`, with `SPRINT` this worktree: export to DuckDB;
   5,777 rows and a unique (`driver_id`, `entered_sim_time`); `run_gates.sh`;
   `readme_sql.py` over the README; `profile.py`. Median for the export: 1 s, 0.23 GiB.
   3 min.
4. **Doc commit** from those outputs: `docs/qa/merge-gate/profiles/ride-sharing-marketplace/dimensional.md`
   (regenerated), the marketplace dimensional passage of
   `docs/qa/merge-gate/domain-reading.md`, and any README number the run corrects. 5 min.
5. **Demos twice, `evidence.md`**, the for-fold note, then "Control session: READY FOR CI
   <sha>". 16 min. CI on the PR is the integration check; no local `make check`.

## Claims to phases

| Claim | Where | Decided by |
|---|---|---|
| 27 | Phase 1; Phase 2 on the published declaration | `test_value_fk.py`; `test_marketplace_driver_zone.py` |
| 1 (S3) | Phase 1 goldens; sprint-end compare | `test_clean_identity.py`; item 2 |
| 28 (S3) | sprint end | items 2 and 3 |

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION`.
- Read pytest's own summary line and exit code before any commit, never a trailing
  echo's. Single scripts run under `timeout 300`; a timeout is a failure to diagnose.
- Suites and mutant runs are shuffled; never `-p no:randomly`. No agent runs the full
  suite locally (sprint 2 had a breach): the gate in `state.yaml` is the widest local run.
- Parallel agents get disjoint file lists. Kill only your own processes, by PID, never by
  pattern. `rm` only a literal path or `"${VAR:?}"` set in the same command, never a command substitution,
  never chained after another command.
- Real emits only under `~/.claude/handoffs/control2/gate --exclusive`, only at sprint
  end, only from `~/.cache/forge-control/emits/4a284c048`. Never `flock` the lock files.
- Phase reviews list each file of the diff they read and cite each claim's deciding test
  by file and line; an approval without the list is re-run.
- Mutant checks edit a copy, or edit and restore the file, proven by `cmp`.
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Do not push, merge or tag. Do not write in `~/projects/leos_claude_starter`.

## Sprint decisions

1. **The optional driver-zone fact ships.** Options: grammar only (the cut lets control
   drop the fact; the sprint then needs no real-emit gates); the fact. It earns its place
   by what it teaches. The world's headline is supply deserts that trips drain and
   repositioning refills, and today the README can only point at `repositioning` rows; the
   fact shows the drain (Riverside loses a fifth of its own drivers' hours, Downtown gains
   776). It is also the only published use of `via: value`, and the config header and README
   each tell the reader the fact is missing because forge could not join it. Cost: about
   45 min with its sprint-end run. *Would change:* the zones showing no drift, or the fact
   repeating a table the world has (`fact_match` holds only matched moments;
   `fact_zone_supply_pressure` counts free drivers through a curve, not whose they are).
2. **`path` names the whole chain, the grain's own property first.** The doc gives an
   any-kind value its kind from `path`'s first entry and is silent on a fixed one. Options:
   `path` lists only the hops after the value; `path` starts at the property. Chosen: the
   second. One reading serves both reference forms, the entry rules of `via: reference`
   apply unchanged, and the chain reads as what it is. Lost: the first, under which an
   any-kind path would still have to start with the property and a fixed one could not.
   *Would change:* authors routinely writing the short form; it would then be refused by
   name today.
3. **The pathfind starts at the value's kind, never the grain's.** A search from the
   grain's kind finds the zero-hop path for a self-reference and answers with the record
   itself, and for an ordinary one offers paths through the grain's other columns.
   `resolve_value_path` is its own resolver beside `resolve_reference_path` for that
   reason, and the fk builder, the slice-only check and the window reading all call it.
4. **The site is the last reference's.** The doc says a history value is a translated
   site. That holds when the value is the edge's last reference. With further hops the last
   reference is a records cell, and the key-election rule makes that a cell site, as for
   `via: reference` over the same hop. The two differ only on a corrupted bundle. Options:
   translate everywhere (one sentence, but two edges reading one cell would disagree).
   Chosen: the rule that already exists. *For the fold:* state it in § 10's place.
5. **The fact's columns follow its siblings.** The doc's sketch has `left_at` and no date
   key. The world's seven interval facts all have `entered_at`, `entered_date_key`,
   `exited_at`; a student reads one vocabulary. The key is `entered_sim_time` as the doc's
   Decision 21 rules, though the siblings key on `entered_at`; re-keying them is outside
   the sprint. Chosen: sibling names, ruled key.
6. **`FkValueNotReference` is raised by the builder, for the grain too.** A table validator
   could refuse the grain at parse, but the doc makes it one plan-time error, and the
   property half needs the sidecar. One error, one place, one message form.
7. **No echo check script this sprint.** Sprints 1 and 2 needed one because fields moved in
   every manifest. Here no field is added, so the compare's byte equality over 21 runs is
   the stronger check, and the one moved manifest is content-checked.
8. **`init` proposes no value edge.** It proposes no property-timeline fact at all (only
   journeys), so there is no stub to carry one; adding the family is a feature, not this
   edge. The skill teaches it.
9. **Contracts written by the planning session, not an architect agent.** The doc fixes the
   signature's job; the edge was prototyped at planning instead (scratch copy, not in the
   repo) over fixed, any-kind, self and further-hop references, three drip windows and a
   deleted target, all with the values this spec's tests state.

## What Doesn't Change

- `via: reference` and `via: membership` on every grain: SQL text and rows. `via: reference`
  on a history grain still reads the record's cell at the tape's end.
- The FK internals every form shares (`_fk_value`, `_narrow_to_population`,
  `_dispatch_fk_surface`, `build_edge_render`, `build_reference_path_sql`): called, not
  changed.
- `validation.py`: its FK loop calls `build_fk_expr` and `check_fk_slice_only` already; the
  type-2 column gate already refuses every `fk` on a type-2 table.
- `from: value` still projects the raw value. The history grains' rows, order and `where`.
- Delivery classes as such; the incremental driver; playback; source, streaming, base.
- `init`; the corrupters; `tools/qa` (`refs_resolve.py` checks any `fk` by its `to`;
  `trace_domain.py` skips `fk` columns).
- The other marketplace configs, `corrupt.yaml` (no operation touches a driver) and every
  other world.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/config/models.py` | `FkClause.via` gains `value`; its membership-field refusal (P1) |
| `src/fabulexa_forge/errors.py` | `FkValueNotReference` (P1) |
| `src/fabulexa_forge/derivations/reference_resolution.py` | `resolve_value_path` (P1) |
| `src/fabulexa_forge/exporters/dimensional/fk.py` | `build_value_fk_expr`, dispatch, slice-only hops, module docstring (P1); a docstring (P3) |
| `src/fabulexa_forge/exporters/dimensional/windowing.py` | the value edge's variance (P1) |
| `docs/examples/ride-sharing-marketplace/dimensional.yaml`, `README.md` | `fact_driver_zone` and its lesson (P2) |
| `.claude/skills/export-config/SKILL.md` | the tracked-reference rule (P2) |
| tests (listed per phase) | one world, two new modules, three extended |
| `docs/sprints/history-value-fk/demos/phase_{1,2,3}_*.py` | demos |

## Findings at planning

- **F1 (small): the marketplace README says the warehouse cannot show where a driver was
  when matched.** It can: matching pairs a rider with a driver in the rider's zone, and
  `fact_match.pickup_zone_id` equals the driver's zone on all 6,520 matches. Phase 2.
- **F2 (medium): no recipe teaches `via: value`.** The recipe world has no reference that
  changes; adding one changes the base recipes' outputs. Proposed: with sprint 2's F1 (no
  recipe for `state` or the journey grain), one fixture change in the S1 fold.
- **F3 (small): `_find_member_field`'s docstring names a renamed function.** Phase 3.

## Visible to authors and consumers

- New `fk: {to: <dim>, via: value}` on `history_point` and `history_interval` over a
  reference property: the key of the record the row's value names, NULL when the value is
  NULL, outside the dimension's population or (any-kind) of another kind. `path`, when
  needed, starts at the grain's property. `target_key` works as on every fk.
- New refusals: `FkValueNotReference` (another grain, or a property that is not a
  reference); membership fields under `via: value` at parse.
- ride-sharing-marketplace dimensional: new table `fact_driver_zone` (5,777 rows;
  `driver_id`, `zone_id`, `entered_sim_time`, `entered_at`, `entered_date_key`,
  `exited_at`; key `[driver_id, entered_sim_time]`), in the manifest, readme and
  dictionary; the README gains the drift lesson and loses the "cannot show" bullet. Every
  other table unchanged; complex_queries and loom may read the new one.
- The export-config skill teaches `via: value` where it said a tracked reference's interval
  fact joins nothing.
- No manifest, cursor or output of any other config moves.

# Sprint: consumer-readme (S7 cut, sprint B)

## Purpose

A student who opens an export's README reads what the data is about, which dates it covers, what each table is
and what joins to what, in words that say nothing about how the data was made. An author writes a title and an
overview; forge writes the rest from what this export holds.

**Design:** `docs/architecture/pending/consumer-voice-readme.md` ("the doc"), § Semantics 2, 3, 6, 7 and 9,
§ Interface Contracts, Decisions 4-6, 9, 12-15 and 20-25, Claims 17-34. It holds every sentence and rule; this spec
holds contracts, phases and tests and does not repeat it. The doc is closed to review. Where this spec's § Sprint
decisions say more, they win.
**Cut:** `docs/sprints/consumer-voice-readme-cut.md`. **Sprint A** (title, references, manifest 7): PR #116, merged.
**Tier: standard** (policy.md, 2026-12-15).

## Scope

**Capabilities touched:** companion README (order, text, column lines); companion dictionary (reworded strings, base's
number columns); table report (shape, upsert key); incremental driver (the period a delivery covers); the published
worlds' overviews and prose; the merge-gate matrix's README check; the consumer note for both S7 sprints.

**Not included:** a README for streams or corrupted bundles (doc Decisions 10, 11); anything in the manifest but
description values; the README check comparing printed results (batch C); canonical architecture docs and
`CAPABILITIES.md` (the fold after this sprint).

## Step 0: merge main (5 min)

`git merge origin/main` if it moved past `baseline_sha`, then `uv sync --all-extras`. Merge again before the sprint-end
review. After each merge run `tools/codemods/add_export_title.py --check`. A conflict in
`tests/integration/golden/clean_identity/*.json` is never resolved by hand: take main's file, re-baseline, and check that
only the cases of § Predicted moves and the merged branch's own predictions differ.

## Files shared with the sessions beside this one

**S4 sprint C (`typoed-references`, building; its phase 2 of 5).** One shared file:

| File | S4 C | This sprint |
|---|---|---|
| `tests/qa/test_merge_gate.py` | the coverage count, 12 to 13 (its phase 4) | the README-check tests at the end of the file (phase 3) |

It also edits `docs/examples/security-logs/corrupt.yaml` and `exporters/dimensional/{fk,scd,grains}.py`; this sprint edits none of
them. Stay out of `corrupters/`, `derivations/`, `playback/`, `exporters/streaming/`, `docs/recipes/` and `examples/recipes/`.

**S6 (`json-key-selection`, being planned; 4.5 h against this sprint's 3.75 h).**

| File | S6 | This sprint |
|---|---|---|
| `exporters/companion/dictionary.py` | its phase 3: a column under `keep` gets a sentence built from its kept keys, no values, no unit | phase 1 rewords every string and the structural lookup; phase 2 replaces `event_log` |
| `exporters/query_spec.py` | `ColumnProvenance.kept_keys` | `TableShape`; fields of `QuerySpec` and `TableReport` |
| `exporters/{source,dimensional,base}/engine.py`, `exporters/base/plan.py` | the election, its rules and notice | the shape stamps; `BaseTableSpec.computed_docs` |
| `tests/exporters/companion/` | tests of that sentence | most files |
| `tests/integration/golden/clean_identity/*.json` | dimensional manifests (the config copy's field name) | README and manifest of eight cases |
| `docs/examples/security-logs/README-hunt.md` | the handout's question on volume | one word of the closing paragraph |
| `.claude/skills/export-config/SKILL.md` | the election's new name | what the README shows |

`docs/examples/security-logs/source.yaml` is S6's alone: no prose in it needs a change here.

**Order: this sprint lands first.** It is shorter, S6 reaches the README only in its third phase, and S6 adds one sentence where
this sprint rewords all of them. S6 merges main before its phase 3 and adapts in three places:
1. In `resolve_column_doc` its sentence comes after the author's description and before the structural and source lookup.
2. Its sentence joins the forge-written strings the word guard reads (`tests/exporters/companion/test_wording.py`). The design's
   wording passes the guard today.
3. Values now sit on the column's own line, so "no declared values" is `resolve_column_enum_options` returning none: no README code.

**If S6 lands first:** merge main, keep its branch ahead of the rewording in `resolve_column_doc`, add its sentence to the guard's
list, and re-baseline the goldens as in step 0.

## Breaking Changes

- The README's text, order and sections. The "Anchor" and "Emit Identity" sections are gone; the manifest keeps those facts.
- An overlay's `## overview` replaces the emit's narrative in the README; both used to print.
- Description values in the manifest (no key changes; the version stays 7).
- Internal: `QuerySpec` and `TableReport` lose `event_log` and gain a required `shape`; `TableReport` gains `upsert_key`;
  `WindowedArtifactState` gains `start_ns` and `end_ns`; `render_readme` takes `fmt` and `windowed`; the packaged templates go.

Every config loads and exports the same tables, notices and exit codes.

## Success Criteria

The doc's claims 17-34, word for word. § Claims to phases maps each to its phase.

## Contracts

`TableForm`, `TableShape`, `WindowedArtifactState` and `render_readme`: signatures and docstrings exactly as in the doc's
§ Interface Contracts. The rest:

```python
# exporters/query_spec.py, on QuerySpec (before every defaulted field) and on TableReport
shape: TableShape
"""What a reader is looking at (no default: every compiler states it).
`shape.form == "change_log"` is the one mark of the source event log."""

# exporters/query_spec.py, on TableReport
upsert_key: tuple[str, ...] | None
"""The spec's `upsert_key`, forwarded: set iff `write_mode` is 'upsert'."""


# exporters/dimensional/shapes.py
def dimensional_shape(table_decl: "TableDecl", matches_no_row: bool) -> TableShape:
    """One dimensional table's shape, from its role, grain and `scd`.

    Args:
        table_decl: The output table's resolved declaration.
        matches_no_row: The resolution dropped a predicate key the bundle
            lacks; the table selects rows all the same.

    Returns:
        The shape. On a `dimension_history`, `start` and `end` are the output
        names of the columns deriving the `valid_from` and `valid_to` bounds
        (`scd_window_bound`, so both spellings), the first of each in
        declaration order. A `date_ref` to a bound is a calendar key, not a
        bound. `selected` is True under `where`, `state` or `matches_no_row`.
    """


# exporters/source/shapes.py
def source_shape(
    unit: "SourceStateTablePlan | SourceJunctionTablePlan",
) -> TableShape:
    """One state or junction table's shape.

    Args:
        unit: The resolved unit.

    Returns:
        `current_records` for a state table. For a junction `link_span`, its
        `start` and `end` the output names of the interval's two columns,
        when it delivers at least one of them; else `link`. `selected` is
        True under `where`, `state` or `where_matches_no_row`.
    """


# exporters/base/plan.py, on BaseTableSpec
computed_docs: "Mapping[str, ColumnDoc]" = field(default_factory=dict)
"""Output column -> forge's description, origin "forge", no unit: one entry
for the table's own number, one per surviving reference's number. Disjoint
from `provenance`. `_resolve_specs` always stamps it."""


# exporters/companion/reading_guide.py: the README's text. No emit, no SQL.
def coverage_line(
    anchor: "EffectiveAnchor | None",
    slice_ns: int,
    windowed: "WindowedArtifactState | None",
    table_count: int,
) -> str:
    """The README's second line: dates, zone, number of tables (doc § 2).

    Args:
        anchor: The resolved anchor, or None.
        slice_ns: Where the data ends: the branch's slice, or a base
            export's `slice_at`.
        windowed: The window's facts, or None for a full export.
        table_count: The report's tables, calendar and side tables included.

    Returns:
        One line. A window's end is the earlier of its own end and
        `slice_ns`. Instants are the anchor's wall clock in its zone; both
        show seconds when either has any.
    """


def how_to_read(
    mode: Literal["dimensional", "source", "base"],
    fmt: Literal["csv", "duckdb"],
    tables: "Sequence[TableReport]",
    windowed: "WindowedArtifactState | None",
    raw_times: bool,
) -> str:
    """The body of "How to read these tables" (doc § 2).

    Args:
        mode: The export mode: its opening sentence.
        fmt: The output format, for a `--next` export's paragraph.
        tables: The report's tables, output order.
        windowed: The window's facts, or None for a full export.
        raw_times: Some delivered time is a whole number.

    Returns:
        The mode's sentence, one paragraph per form present in the doc's
        order, then the closing notes that apply. It names no form and no
        column the export does not hold.
    """


def shape_lines(
    table: "TableReport",
    fmt: Literal["csv", "duckdb"],
    windowed: "WindowedArtifactState | None",
) -> tuple[str, ...]:
    """The lines under one table's heading (doc § 2): its form's line, the
    "leaves some records out" line when it selects rows, its delivery line.

    Args:
        table: The table's report.
        fmt: The output format.
        windowed: The window's facts, or None for a full export.

    Returns:
        The lines that apply, in that order; empty when none does.
    """


FORGE_TEXT: "Final[tuple[str, ...]]"
"""Every block, label and line this module can print, placeholders in
backticks. What the word guard reads."""
```

**What the code adds to the doc's rules:**

- *The structural rewording table* (`dictionary.py`) is keyed by (family, column), `ref_kind__<name>` and `ref_index__<name>` by their
  template keys. Its key set equals the reader's pinned block (`reader/documentation.py`), and a test says so: a re-vendor that adds a
  structural column then fails until someone words it. The reader's own strings are the contract's and do not change.
- *A column's line* prints one set of facts in one place: `readme.py` renders it from the report, the resolved doc and the target
  tables' column types. "(compare as text)" reads the two types from the report.
- *`raw_times`* is True when some column carries a structural instant or a version bound and its delivered type is an integer. Not
  "any column with unit ns": an emit may declare that unit on a duration.
- *A calendar key's `<column>`* is the first other column of the table, output order, whose provenance is the same source table and
  column and which is not itself a calendar key.
- *The word guard's list* is the doc's § 3, stated once, in the test. It is matched whole-word, case ignored, backticked text removed.

## Phases

### Phase 1: the words (45 min)

**Cause:** forge describes columns in the contract's words, and base's number columns not at all. **Claims:** 27, 28, and 29 for the
dictionary's strings.
**Delivers:** every string of the doc's § 3 tables in README and manifest alike; `BaseTableSpec.computed_docs`.
**Demo:** one spanning export per mode; prints each structural, computed and calendar column with its description.
**Steps:** source → author (3 files).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/journey.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `tests/_support/computed_columns.py` |
| Modify | `tests/exporters/companion/_fixtures.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/exporters/companion/test_manifest.py` |
| Modify | `tests/exporters/companion/test_date_dimension.py` |
| Modify | `tests/exporters/test_companion_integration.py` |
| Modify | `tests/exporters/dimensional/test_journey_grain.py` |
| Modify | `tests/exporters/base/test_provenance.py` |
| Create | `tests/exporters/companion/test_wording.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `docs/sprints/consumer-readme/demos/phase_1_words.py` |

Reworded here: the structural columns (all families), an interval's end, the journey channels, `elapsed`, the three `date_ref` texts,
the change log's table and columns, `dim_date`'s table. Unchanged: `fk`, `ordinal`, `scd_window`, the calendar's columns, every unit.

**Tests:**
- The rewording table's keys equal the reader's pinned block, per family; each key's text reaches a column of a fixture export in
  README and manifest alike, and an author's override wins on one of each family (claim 27).
- The journey columns, an interval's end, the change log's table and six columns, and the calendar: same text in both files.
- Base: `<kind>_key` and each `<p>_key` described after a rename and for a kind that elects its number; an override wins; no column of a
  bare base export of the spanning emit but the emit's own undocumented ones lacks a description (claim 28).
- Calendar keys: the text names the table's own column for the same source after a rename; without one it reads "A day, as `yyyymmdd`.";
  each bound has its own text.
- No dictionary string, journey or computed text holds a guarded word; a planted one fails the check (claim 29, part).

### Phase 2: the README (75 min)

**Cause:** the README is written about the mode, not this export. **Claims:** 17-26, 29-33.
**Delivers:** table shapes, the upsert key, the delivery period, the new README; the templates and their loader gone.
**Demo:** prints the README of a source export and of a `--next` CSV window of a dimensional one, both from the spanning fixture.
**Steps:** source → source → author (3 files) → author (3 files).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/query_spec.py` |
| Create | `src/fabulexa_forge/exporters/dimensional/shapes.py` |
| Create | `src/fabulexa_forge/exporters/source/shapes.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `src/fabulexa_forge/exporters/date_dimension.py` |
| Modify | `src/fabulexa_forge/exporters/supplements.py` |
| Modify | `src/fabulexa_forge/incremental/driver.py` |
| Create | `src/fabulexa_forge/exporters/companion/reading_guide.py` |
| Modify | `src/fabulexa_forge/exporters/companion/readme.py` |
| Modify | `src/fabulexa_forge/exporters/companion/artifacts.py` |
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Delete | `src/fabulexa_forge/exporters/companion/templates/base.md` |
| Delete | `src/fabulexa_forge/exporters/companion/templates/dimensional.md` |
| Delete | `src/fabulexa_forge/exporters/companion/templates/source.md` |
| Modify | `tests/_support/computed_columns.py` |
| Modify | `tests/exporters/companion/_fixtures.py` |
| Modify | `tests/exporters/companion/test_artifacts.py` |
| Modify | `tests/exporters/companion/test_date_dimension.py` |
| Modify | `tests/exporters/companion/test_manifest.py` |
| Modify | `tests/exporters/companion/test_paths.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/exporters/companion/test_wording.py` |
| Modify | `tests/exporters/test_query_spec.py` |
| Modify | `tests/exporters/test_date_dimension.py` |
| Modify | `tests/exporters/test_supplements_compile.py` |
| Modify | `tests/exporters/test_companion_integration.py` |
| Modify | `tests/exporters/dimensional/test_journey_grain.py` |
| Modify | `tests/exporters/dimensional/test_provenance.py` |
| Modify | `tests/exporters/source/test_provenance.py` |
| Modify | `tests/exporters/source/test_windowed_event_log.py` |
| Modify | `tests/incremental/test_companion_artifacts.py` |
| Modify | `tests/playback/test_shaped_state.py` |
| Modify | `tests/writers/test_duckdb_window.py` |
| Modify | `tests/writers/test_typed_columns.py` |
| Create | `tests/exporters/dimensional/test_shapes.py` |
| Create | `tests/exporters/source/test_shapes.py` |
| Create | `tests/exporters/companion/test_reading_guide.py` |
| Create | `tests/exporters/companion/test_column_line.py` |
| Create | `tests/exporters/test_consumer_readme.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Create | `docs/sprints/consumer-readme/demos/phase_2_readme.py` |

The long list is construction sites: 29 `QuerySpec(` and 25 `TableReport(` calls gain `shape`, 23 and 22 of them in tests, one added
argument each. The first source step lands the types, the stamps and every site, so the suite is green; the second writes the
renderer and deletes the templates. Tests that pin the old text are rewritten by the author steps; tests of the template loader go.
`test_type2_key_joins_one_version_per_fact_under_each_readme_condition` keeps its queries: the new text gives the same two conditions.

The skill: § step 5's paragraph on the generated README (`fk` and computed columns do have descriptions), and the section that says the
README repeats the emit's narrative after the overlay's overview, and its "`Declared values:` lists".

**Tests:**
- Section order; no overview section without text; the index with counts on a full export and without the column on a window (claim 17).
- The four overlay rows of the doc's overview table, each with the manifest's `scenario_description` beside it (claim 18).
- Coverage: full; base `slice_at`; `--next` before the end, and at and past it; a range; full, `--next` and range without an anchor; a
  non-UTC zone across a clock change; a start with seconds; each grain election; one table (claim 19).
- "How to read", per form: present exactly when the export holds it, all twelve forms; `dimension` beside `dimension_other`; a change
  log with and without current records; a history dimension without its end column ends before "Pick one version" (claim 20).
- Shape lines: a renamed pair, both `scd_window` spellings, one bound missing, both missing; a junction the same (claim 21).
- Delivery lines: range, `--next` CSV and `--next` DuckDB, each with replace, append and upsert; the calendar and a side table in a range;
  none on a full export; an upsert line names its key columns (claim 22).
- Column lines: each row of the doc's table, two types that differ, several conditions, `partial` alone, a target without the column, a
  primary key and a unique beside a join (claim 23); values plain, glossed, mixed (claim 24).
- A table under `where`, under `state`, and one whose key a marked bundle lacks says it leaves records out; others do not (claim 25).
- Base: one type electing its number and another keeping its id: every column the paragraph promises is there (claim 26).
- The guard over `FORGE_TEXT` and one whole README per mode from a fixture whose own prose is clean (claim 29).
- No fence the overlay did not write; an overlay's blocks byte for byte (claim 30). `readme_sql.py` finds no unknown column in the README
  of any fixture export, proposal or recipe, and fails one with a planted token (claim 31).
- Two exports differing only in title and overlay: every data file, notice and exit code equal (claim 32).
- A corrupted bundle against its clean one, per mode: the same text but for counts and what the drift removed; every table and column the
  README names is in the dataset (claim 33).
- `raw_times`: true for an unanchored lifecycle column and version bound; false when the only whole number with unit `ns` is a property.

### Phase 3: the published worlds (60 min)

**Cause:** twelve published exports open with the engine's narrative, and forge's own example prose uses its words. **Claims:** 34.
**Delivers:** five shared overviews, the prose edits, the matrix's README check, the rule that keeps both, the consumer note.
**Demo:** the rule on the committed worlds, then on a copy with "horizon" planted in a description; prints the violation.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Create | `docs/examples/nhs/README-overview.md` |
| Create | `docs/examples/retail/README-overview.md` |
| Create | `docs/examples/ride-sharing/README-overview.md` |
| Create | `docs/examples/ride-sharing-marketplace/README-overview.md` |
| Create | `docs/examples/parent-child/README-overview.md` |
| Modify | `docs/examples/nhs/README-overlay.md` |
| Modify | `docs/examples/saas-billing/README-overlay.md` |
| Modify | `docs/examples/security-logs/README-evaluate.md` |
| Modify | `docs/examples/security-logs/README-hunt.md` |
| Modify | `docs/examples/nhs/dimensional.yaml` |
| Modify | `docs/examples/nhs/source.yaml` |
| Modify | `docs/examples/nhs/base.yaml` |
| Modify | `docs/examples/retail/dimensional.yaml` |
| Modify | `docs/examples/retail/source.yaml` |
| Modify | `docs/examples/retail/base.yaml` |
| Modify | `docs/examples/ride-sharing/dimensional.yaml` |
| Modify | `docs/examples/ride-sharing/source.yaml` |
| Modify | `docs/examples/ride-sharing/base.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/dimensional.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/source.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/base.yaml` |
| Modify | `docs/examples/saas-billing/dimensional.yaml` |
| Modify | `docs/examples/parent-child/base.yaml` |
| Modify | `tools/merge_gate.py` |
| Modify | `tests/qa/test_merge_gate.py` |
| Modify | `tests/recipes/test_example_configs.py` |
| Create | `docs/migrations/titles-references-and-readme.md` |
| Create | `docs/sprints/consumer-readme/demos/phase_3_worlds.py` |

**Order of work, so the published exports run once:**
1. The prose edits: 56 descriptions in ten configs and ten places in four overlays hold horizon, tape, spine, simulation, simulated or
   emit. The doc's § 9 gives the replacements; "the simulation rolled" is "drawn", and "simulated nanoseconds from the start of the run"
   is "nanoseconds from the start of the data". YAML comments are for authors and stay.
2. `readme_overlay: README-overview.md` in the twelve configs, with the five files holding their prose and no counts yet.
3. **The one run:** a scratch script under `~/.claude/handoffs/control2/gate --exclusive timeout 900` exports the 17 configs (DuckDB)
   from `~/.cache/forge-control/emits/4a284c048/<world>/bundle` and keeps the datasets. First prove the script on a fixture world.
4. From the kept files: the counts the overviews quote; reference columns and entries per manifest against § Predicted moves;
   `readme_sql.py` on each generated README; `label_free.py` with `--readme` and `--manifest` on security-logs' source; the word check.
5. Write the counts into the five overviews and run `readme_sql.py` on those files against the kept datasets. The overview is
   carried verbatim (phase 2's tests), so the exports are not run again; the nightly renders the final READMEs.

A count in a shared overview is of things ("6 drivers"), never of one export's rows or tables, and it names no table that one of its
configs lacks. No overview holds a SQL block.

**The matrix:** the README check runs on every curated dimensional, source and base row, with the export's own README added to the
world's files. Its text in `merge_gate.py` (module docstring, the report's preamble) says so.

**The consumer note** covers both S7 sprints and holds what the doc's § Sprint cut lists for it.

**Tests:**
- A new rule in `test_example_configs.py`: every committed export config names an overlay with a non-empty overview, and no overlay or
  description holds one of the six words. One negative test per half.
- The matrix: a curated row's log shows the generated README checked; a config whose override names an unknown `table.column` makes
  its row not clean; a curated row of a world without a README file has the cell; `init` and bare rows still have none.

### Phase 4: cleanup (25 min)

**Cause:** small findings of the sprint's own code and its phase reviews. No row and no published text moves.
**Demo:** one README per mode from the spanning fixture, each rendered twice and compared byte for byte.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/documentation.py` |
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Create | `docs/sprints/consumer-readme/demos/phase_4_cleanup.py` |

- `ColumnDoc`'s docstring says "forge" comes only from the change log's strings; the module docstring of the dictionary still explains the
  contract pointers it used to strip.
- The phase reviews' small findings, time-boxed.
- Visible changes written to `~/.claude/handoffs/s7-design/for-fold/consumer-readme.md`, with sprint A's corrections left in their own
  file. Named for the fold: `companion-artifacts.md` § The README links the deleted templates; `documentation-channel.md` and
  `date-dimension.md` quote reworded strings.

**Tests:** the touched areas' suites; the phase gate.

### Sprint end (not a code phase), 20 min

Merge main if it moved (step 0). One whole-diff review that reads every file, and the delivery check: claims 17-34, each to its deciding
test by file and line, or a gap. Then `Control session: READY FOR CI <sha>`.

No compare, no demo runs, no real-emit timing: no query is added to an export.

**Total: 230 min** (step 0: 5; phases 45 + 75 + 60; cleanup 25; end 20). Cleanup is 11%. Measured sprints of this size: batch A 2.4 h,
S4 B 3 h, S7 A 1.8 h. Hand off after phase 2 if the session's context is large.

## Claims to phases

| Claims | Phase |
|---|---|
| 27, 28, 29 (dictionary strings) | 1 |
| 17-26, 29 (text blocks, whole README), 30-33 | 2 |
| 34 | 3 |

## Predicted moves

**No data file, stream file, notice or exit code moves.** Every published README and manifest moves, for one named cause: **the consumer
README** (this sprint). What moves in each, for the nightly:

| World, mode | README lines, about | Reference columns, entries (unchanged since sprint A) | Descriptions reworded, README and manifest | Overview | Config or overlay prose |
|---|---|---|---|---|---|
| nhs dimensional | 1,604 → 1,079 | 58, 58 | 87 | own, edited | 9 descriptions, 4 overlay places |
| nhs source | 670 → 465 | 14, 28 | 62 | new | — |
| nhs base | 731 → 479 | 13, 17 | 100 | new | 7 descriptions |
| retail dimensional | 209 → 131 | 6, 6 | 3 | new | 3 |
| retail source | 215 → 125 | 5, 7 | 6 | new | 4 |
| retail base | 250 → 163 | 4, 4 | 26 | new | 7 |
| ride-sharing dimensional | 186 → 137 | 11, 11 | 3 | new | 5 |
| ride-sharing source | 213 → 155 | 9, 11 | 6 | new | — |
| ride-sharing base | 221 → 160 | 5, 5 | 36 | new | 5 |
| ride-sharing-marketplace dimensional | 268 → 207 | 26, 26 | 3 | new | 11 |
| ride-sharing-marketplace source | 213 → 145 | 7, 9 | 6 | new | — |
| ride-sharing-marketplace base | 255 → 175 | 12, 12 | 23 | new | 5 |
| saas-billing dimensional | 556 → 475 | 31, 31 | 6 | own, edited | 1 description, 4 overlay places |
| security-logs dimensional | 452 → 272 | 20, 20 | 44 | own, edited | 1 overlay place |
| security-logs source | 322 → 187 | 5, 11 (4 `partial`) | 26 | own, edited | 1 overlay place |
| security-logs base | 439 → 303 | 2, 2 | 28 | own, edited | 1 overlay place |
| parent-child base | 147 → 104 | 2, 2 | 30 | new | — |

Line counts are the design prototype's, before the overviews are added (about 10-25 lines each), and hold to a few lines a table. The
reworded counts are the prototype's too; the 33 and 11 `fk` texts it listed beside them shipped in the final wording with
author-cli-findings and do not move. A "place" is one line of an overlay.

In every manifest: `columns[].description`, and in twelve `config.readme_overlay` (null → the file name); where a description was edited,
the config copy too. `references`, `scenario_description`, `title`, keys and version do not move.

The merge-gate matrix: `parent-child/base` gains a `readme` cell, since that world has a README file for the first time. No other cell
changes state. `docs/qa/merge-gate/matrix.md` itself is rewritten when the matrix next runs.

In the repo, both clean-identity goldens, in the eight cases `export-source`, `export-dimensional`, `export-dimensional-grains`,
`export-base`, `export-base-slice-50`, `drip-source`, `drip-dimensional`, `drip-base`:

| Phase | Files |
|---|---|
| 1 | README and manifest |
| 2 | README only |
| 3, 4 | none |

Every other case and file is unchanged. Anything else that moves is a defect.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal; compare against `SUPPORTED_BASE_FORMAT_VERSION`. Run `tests/test_version_literal_hygiene.py`
  when a test file is added or renamed. A new `ExportConfig` in a test has a title.
- The doc's sentences are copied, not paraphrased. A sentence that turns out false of some export is reported, not quietly changed.
- Read pytest's own summary line and exit code before any commit. Single scripts run under `timeout 300`.
- Suites run shuffled; never `-p no:randomly`.
- Agents run only the tests for the files they touched (`uv run pytest <files> -q`), plus pre-commit on those files; never a whole suite, a union
  of suites, or `make check`. The phase gate runs that, once per phase, after the review's fixes are in. After a fix: `uv run pytest --lf -q`, then the
  gate once.
- Stop your own gated run with plain `kill <pid>`, never `kill -9` and never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same
  command, never chained after another command. Never `flock` the gate's lock files.
- Real emits are read once, by phase 3's one gated run, from the cached emits; never from `~/projects/fabulexa_composite`.
- A phase review lists each file of the diff it read and cites each claim's deciding test by file and line; without that list it is re-run. Mutants
  only where the reviewer suspects a weak test, on a copy or restored and proven by `cmp`.
- Do not push, merge (but for step 0) or tag. Do not write in `~/projects/leos_claude_starter`.

## Sprint decisions

1. **The words and the README are two phases.** The cut has them as one of 90 min. They have two causes (what a column is called; what the page
   says about this export), touch different modules, and one phase would hold 16 claims and 50 files. The words also have to be final before a
   whole README can be guarded. Costs one more gate and review, about 15 min. Would change it: nothing seen.
2. **The text lives in a Python module, not in packaged templates.** It is chosen paragraph by paragraph and takes column names, so a template
   file would need its own little language. Lost: one file per mode, which is what made the text explain things the export does not hold.
3. **Shapes resolve in a module of their own for source and dimensional**, as sprint A's references do: pure functions, testable without an export,
   and out of the engines S6 edits. Base, calendar and side tables have one form each and state it where they compile.
4. **The published exports run once, between the prose and the counts.** The cut allows one run, and it has two jobs: the counts and claim 34.
   Considered: a run for each. The overview is carried byte for byte, so the README with the counts in it needs no second export.
5. **The word rule on published prose is a committed test.** The doc leaves it to the nightly, which does not read for words. It reads only committed
   files, costs nothing, and S6 edits that prose next. It covers the doc's words plus "simulation", "simulated" and "emit", which the same files use.
6. **The matrix checks every curated row's own README**, not only where the world has README files. An export without one still has generated text.
7. **The guarded-word list is stated in the test, not in the source.** No code reads it.
8. **A raw time is recognised by its source, not by its unit** (§ Contracts). Considered: any column whose unit is `ns`. The note would then call a
   duration a moment.
9. **This sprint lands before S6** (§ Files shared). Considered: S6 first, since it edits fewer strings. It would word its sentence into a page that is
   about to be replaced, and its goldens would move twice.
10. **Contracts come from the doc; no separate design pass.** They were reviewed there.
11. **History `value` reads "The value that took effect."**, without the doc's ", as text" (its § 3 is corrected to match). A `value_map` to
    numbers, for one, delivers the column as BIGINT, so the clause was false there; the README prints the type beside the name anyway.
12. **`how_to_read` takes `lists`** beside `raw_times`. Whether a column lists values is known from the emit's documentation, which no report holds.
13. **A range says nothing that only a whole export makes true.** One that starts at or past the data's end shows its own end (the earlier-of rule
    would print its dates backwards), and the change log's paragraph leaves out "To see what an item … looked like earlier": a range holds only its
    own rows.
14. **A partial target beside a complete one carries "(not every value has a row there)".** Split over several tables, all partial, stays unmarked as
    the doc has it. Unmarked beside a complete one, "or" would send a reader to a table that silently drops rows. Where only some targets of one
    condition deliver their key, the line reads "joins `a.id` or points at `b`".
15. **The change log is `selected` when any of its sources is filtered.** Considered: only when all are. It would hide that records are missing.

## What Doesn't Change

- Every compile's SQL, rows, types, notices and exit codes. The manifest's keys and version.
- `reader/documentation.py`'s pinned strings: they are the contract's, verbatim. Only the dictionary rewords.
- The overlay grammar and its refusals; `resolve_scenario_description`; author overrides and the unit rules.
- The three reference resolvers and `mark_range_partials`.
- The `emit` block of the manifest and `build_emit_identity`, whose last README reader goes.
- `StreamConfig`, `CorruptConfig`, streaming output, the playback seam's calls and types, every `init` proposal.
- `readme_sql.py`, `label_free.py`, `refs_resolve.py`, `run_gates.sh`; each world's hand-written `README.md`; `stream.yaml`, `corrupt.yaml` and
  `labels.yaml`; `docs/architecture/`, `docs/CAPABILITIES.md`, past sprints' files.

## Module Changes Summary

| File | Change |
|------|--------|
| `exporters/companion/dictionary.py` | every structural, change-log and calendar string reworded; the change log found by its shape |
| `exporters/dimensional/{engine,journey}.py`, `exporters/base/{plan,engine}.py` | `elapsed` and journey texts; base's number columns described; shape stamps |
| `exporters/query_spec.py` | `TableForm`, `TableShape`; `shape` in place of `event_log`; `upsert_key` on the report |
| `exporters/{dimensional,source}/shapes.py` | one resolver each (new) |
| `exporters/source/engine.py`, `exporters/date_dimension.py`, `exporters/supplements.py` | shape stamps |
| `incremental/driver.py`, `exporters/companion/artifacts.py` | the delivery's period; `shape` and `upsert_key` forwarded; the renderer's two new arguments |
| `exporters/companion/reading_guide.py` | the README's text (new) |
| `exporters/companion/readme.py` | the new order, index and column lines |
| `exporters/companion/templates/` | deleted |
| `tools/merge_gate.py` | the README check reads the export's own README |
| `docs/examples/` | five overviews, fourteen configs, four overlays |
| `docs/migrations/titles-references-and-readme.md` | the consumer note (new) |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| The export skill says `fk` and derived columns have no description; they have since PR #114 | small | phase 2, in a paragraph it rewrites anyway |
| `ColumnDoc`'s docstring names the change log as the only source of "forge" text | small | phase 4 |
| Security-logs' and nhs's overlays use "emit", "simulated" and "simulation", which the doc's word list for published prose misses | small | phase 3 (decision 5) |
| `parent-child/base` gains a matrix cell the doc does not predict | small | recorded in § Predicted moves |
| The canonical companion doc links the templates this sprint deletes | small | the fold, named in phase 4's note |

## Visible to authors and consumers

- The README: title, dates covered, overview, how to read these tables, an index with types and row counts, then each table with "joins" on its
  reference columns and values under their column. No engine words, no checksums; those stay in the manifest.
- A windowed export's README says which period it holds and how to take each table.
- An overlay's overview now stands alone: the emit's narrative no longer follows it. Text an author wants from it goes in the overlay.
- Structural, computed and calendar columns are described in a reader's words, in README and manifest; base's number columns have a description
  for the first time. Anyone quoting README text must check it.
- Twelve published exports open with an authored overview; example descriptions say "the end of the data" for "the horizon".
- The last line says the data is synthetic and made with fabulexa-forge.
- `docs/migrations/titles-references-and-readme.md` for anyone re-pinning forge.

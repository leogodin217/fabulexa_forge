# Sprint: author-cli-findings (finish plan § 4, batch A)

## Purpose

An author's first hour with forge should not need a workaround. After this sprint an export or a
stream makes its own output directory and refuses to write over an earlier run; a stream sent to
stdout is pure JSON lines; `init` proposes no empty topic and no dimension that versions the
engine's own bookkeeping; and every column an export computes says in the README what it is.

Five vault findings, no design doc. **Tier: standard** (policy.md, 2026-12-15).

| # | Finding (short) | Phase |
|---|---|---|
| 1 | an export onto an existing `.duckdb` fails partway with DuckDB's error | 1 |
| 2 | `stream --sink file` fails on a missing directory (and `export` fails mid-write) | 1 |
| 3 | `stream --sink stdout` appends summary lines to the JSONL | 1 |
| 4 | streaming `init` proposes topics that are empty in the emit | 2 |
| 5 | dimensional `init`: edges, names, Type-2 choice (2); README text (3) | 2, 3 |

## Step 0: merge main

Planned against main 4e0b582. S4 sprint A (declared-types) lands first. **When control says it has
landed, merge main into `sprint/author-cli-findings` before any edit**, run `uv sync --all-extras`,
and re-read the four shared source files below. Signatures here were checked against sprint A's head
(7a2487e): the functions this sprint edits in the three engines are the same there, one docstring word aside.

Files both sprints change:

| File | Sprint A | This sprint |
|---|---|---|
| `src/fabulexa_forge/exporters/query_spec.py` | reads through `query_typed` (+6 −4) | `computed_docs` on two dataclasses, two report sites |
| `src/fabulexa_forge/exporters/dimensional/engine.py` | casts and the unreadable-value notice (+210 −30) | `export_dimensional`'s write; one stamp on the `QuerySpec` |
| `src/fabulexa_forge/exporters/source/engine.py` | the notice (+68 −20) | `export_source`'s write |
| `src/fabulexa_forge/exporters/base/engine.py` | the notice (+22 −4) | `export_base`'s write |
| `tests/exporters/dimensional/test_export_dimensional.py` | two lines | only if a test there re-exports onto one target |

Sprint A also rewrites `writers/` and `dimensional/columns.py`; this sprint edits neither. S4 sprint B
builds beside this one: stay out of `src/fabulexa_forge/corrupters/` and, in `cli.py`, out of
`cmd_corrupt`, `_cmd_corrupt` and `_print_corrupt_report`. `errors.py` and `config/models.py` may gain
lines from both; keep edits there to the ones listed.

## Scope

**Capabilities touched:** export and stream CLI (output target, stdout); `init` streaming and
dimensional; companion README and manifest (dimensional).

**Not included:** `--force` (decision 3); source `init` (decision 8); an active role-bound edge
(decision 7); the corrupter's own target check.

## Breaking Changes

- A full export refuses a target that already holds a file it would write. Today CSV overwrites in
  silence and DuckDB fails partway. Two configs written into one `.duckdb` file, which works today
  when their table names differ, is refused too.
- `stream --sink file` refuses a directory that already holds one of its topic files (today:
  overwritten), and creates a missing one (today: refused).
- The per-topic counts of `--sink stdout` move to stderr.
- `TableReport` gains a required field, `computed_docs` (internal).

## Success Criteria

- [ ] C1. A full export and a file stream create every missing directory, parents included.
- [ ] C2. Each refuses when a file it would write exists, naming the file; nothing on disk changes. A re-run is refused before the compile.
- [ ] C3. A full export that fails leaves none of its files behind, so the corrected re-run works.
- [ ] C4. `--next` still continues a drip, and creates a missing parent directory for a `.duckdb` target.
- [ ] C5. Every stdout line of `--sink stdout` parses as JSON; the counts are on stderr. File and kafka sinks keep them on stdout.
- [ ] C6. Streaming `init` proposes a live topic only for a kind with rows; the rest are written commented out.
- [ ] C7. Dimensional `init` proposes Type 2 only when a proposed column can change, and never for an engine supply column.
- [ ] C8. Every unedited proposal still loads and exports or streams.
- [ ] C9. Every `fk`, `ordinal`, `elapsed` and `scd_window` column has a description in README and manifest; an author's own wins.
- [ ] C10. Only the files in § Predicted moves move.

## Contracts

### Phase 1: `src/fabulexa_forge/exporters/output_target.py` (new)

The rule, in one sentence for authors: **a run creates the directories it needs and refuses to write
over a file that is already there.** It is about files, not directories, so exports of different
modes, or two stream configs, still share a directory.

```python
def full_export_files(
    out: Path,
    table_names: Sequence[str],
    mode: str,
    fmt: Literal["csv", "duckdb"],
) -> tuple[Path, ...]:
    """Every file a full export writes; replaces `_dimensional_output_paths`.

    Args:
        out: The output directory (csv) or `.duckdb` file path (duckdb).
        table_names: The output tables, in plan order. Empty before the compile:
            the result is then the files known without one.
        mode: The export config's mode literal.
        fmt: The output format.

    Returns:
        Under csv, `csv_output_paths(out, table_names, None)`; under duckdb, `out`.
        Then the README and the manifest (`companion_artifact_paths`).
    """

def refuse_existing_outputs(files: Collection[Path]) -> None:
    """Refuse a target that already holds a file this run would write.

    Reads the file system only; writes nothing.

    Args:
        files: The files the run would write.

    Raises:
        OutputTargetExists: At least one of `files` exists (as a file, a directory or
            a link). Names up to five, sorted, and counts the rest, and says to remove
            them or write to a new path.
    """

def create_output_directories(files: Collection[Path]) -> None:
    """Create each file's parent directory, with its own parents.

    Args:
        files: The files the run will write.

    Raises:
        ExportRuntimeError: A parent exists and is not a directory, or cannot be
            created. Names the path.
    """

@contextmanager
def fresh_output_target(files: Collection[Path]) -> Iterator[None]:
    """Write a full export whole or not at all.

    On entry: `refuse_existing_outputs(files)`, then `create_output_directories(files)`.
    If the body raises an `Exception`, removes every one of `files` that now exists (all
    were written by this run) and re-raises the same error. Directories stay. An
    interrupt (`KeyboardInterrupt`) removes nothing.

    Args:
        files: Every file the body writes.

    Raises:
        OutputTargetExists, ExportRuntimeError: As the two functions above.
    """
```

`errors.py`: `class OutputTargetExists(ExportRuntimeError)`, "An export or a file stream would write
over a file that already exists. Names the files."

Call sites:

| Site | Behaviour |
|---|---|
| `export_dimensional`, `export_source`, `export_base` | First statement after the mode asserts: `refuse_existing_outputs(full_export_files(out, (), …))`, so a re-run is refused before the compile. Then, with every table name, `fresh_output_target(...)` around `write_query_specs` **and** `write_companion_artifacts`. Every other pre-write check keeps its place before it. |
| `export_window`, range, duckdb | `IncrementalRangeTargetExists` stays first and unchanged. Then `fresh_output_target((out, readme, manifest))` around the write and the artifacts: a rolled-back range no longer leaves an empty `.duckdb` that blocks its own re-run. |
| `export_window`, range, csv | Unchanged: it stages beside `out`, renames, and already creates parents. |
| `export_window`, `--next` | Never refuses: the cursor decides. Under duckdb, `create_output_directories((out,))` before the write. |
| `stream_export`, file sink | Replaces the missing-directory refusal. Where that check stands today: `refuse_existing_outputs` over `out/<topic>.jsonl` for every topic of `build_topic_set(config)`. Just before `write_line_stream`: `create_output_directories`. A failed stream keeps what it delivered (decision 4). |

`cmd_stream`: the per-topic counts print to `sys.stderr` when `sink == "stdout"`, else to stdout. Same text.

### Phase 2: `init`

`exporters/streaming/init.py`. "Empty" is `TableSpec.rows == 0` (a required sidecar field, equal by
contract to the optional census).

- An empty kind's stream keeps its place in `streams:`, every line commented out, under
  `# NOTE: no rows in this emit; commented out -- uncomment to keep the topic`. Uncommented, it is the
  entry proposed today.
- An empty collection's entry in the commented membership block gets the same treatment one level
  deeper, so uncommenting the block leaves it commented.
- Every kind empty: `StreamInitNothingToStream`, whose message says the kinds have no rows.
- The `keys:` block is unchanged: it elects for every kind of the emit.

`exporters/dimensional/init.py`:

- `_is_type2`: a dimension-role kind one of whose proposed columns has `temporal_class: tracked` (was:
  `history_tracked`). A `constant` column that is history-tracked holds one genesis row and versions nothing.
  The "tracked -> per-version" comment follows the same test.
- New, beside `_LIFECYCLE_ENGINE_WRITTEN`: the supply timelines, `engine_written` in
  `{"capacity", "booking_supply"}` with `temporal_class: tracked`. A dimension stub does not propose
  them; it writes each as a commented candidate, on Type-1 and Type-2 stubs alike:
  `# - {name: capacity__allocated, from: prop__capacity__allocated}  # candidate: the engine's supply timeline, 180.5 versions/record; keep its changes as a fact at grain history_interval`
  (the ratio from `_versions_per_record`). The reference `prop__capacity__queue` stays the edge candidate it is. Fact stubs do not change.
- `_membership_candidates`: for a collection whose table has `engine_written: roles`, the note goes on:
  `; add where: {elem__role_name: <role>} to the fk, or a record bound to several repeats its row`.

### Phase 3: computed columns in the README and manifest

```python
# exporters/query_spec.py
# QuerySpec: computed_docs: Mapping[str, ColumnDoc] = field(default_factory=dict)
# TableReport: computed_docs: Mapping[str, ColumnDoc]   (required, as its siblings)
#   output column name -> forge's description of a column the plan computes,
#   which no source column documents. Disjoint from `provenance`.

# exporters/dimensional/engine.py
def _table_computed_docs(
    table_decl: TableDecl, config: DimensionalConfig
) -> Mapping[str, ColumnDoc]:
    """The table's computed column -> forge-authored doc map, declaration order.

    One entry per `fk`, `derived: ordinal`, `derived: elapsed` and
    `derived: scd_window` column, origin "forge"; no entry for any other mode.

    Args:
        table_decl: The output table declaration.
        config: The dimensional config (fk resolution, as `_table_references`).

    Returns:
        Output column name -> ColumnDoc; empty when the table computes none.
    """
```

| Column | Description | Unit |
|---|---|---|
| `fk` | ``Foreign key into `<dim>`: join on its key.`` | none |
| `ordinal` | ``Position of the row within its `<partition_by>`, from 1, in `<order_by>` order.`` | none |
| `elapsed` | `Elapsed time from the correlated event to this one.` | the `unit`; none under `as: interval` |
| `scd_window` `valid_from` | `When this version took effect.` | `ns`, dropped by the existing rule unless the column is an integer |
| `scd_window` `valid_to` | `When this version stopped being current; NULL while it is.` | as above |

`resolve_column_doc` consults `computed_docs` where it returns None today for a column with no
provenance. With an author `description`, the author's text stands and the computed unit rides along,
as a carried column's unit does. `null:` columns stay undescribed. The three report-assembly sites
forward the field.

`templates/dimensional.md` gains one paragraph after the **Fact tables** one:

```
**Facts over holds, waits and other memberships** carry one row per interval,
ended ones included. Where a description says a record is "currently" holding
or waiting, read it as of that row's own interval: an interval that is still
open has no end.
```

## Phases

Every phase gates on `PYTEST_ADDOPTS=--maxfail=3 ~/.claude/handoffs/control2/gate make check` (about
5 min) plus pre-commit. After a fix: `uv run pytest --lf -q`, then `make check` once. Estimates rest on
sprint A's phases (19 to 61 min from commit to commit).

### Phase 1: where a run writes (75 min)

**Delivers:** findings 1, 2, 3. **Contracts:** § Phase 1.
**Demo:** export twice (second refused, files unchanged), export and stream into missing directories, pipe a stdout stream through `json.loads`.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/exporters/output_target.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/cli.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/driver.py` |
| Modify | `src/fabulexa_forge/incremental/driver.py` |
| Modify | `tools/run_all_exports.sh` |
| Create | `tests/exporters/test_output_target.py` |
| Modify | `tests/exporters/streaming/test_driver.py` |
| Modify | `tests/incremental/test_driver.py` |
| Modify | `tests/test_cli_stream.py` |
| Modify | `tests/test_cli_export.py` |
| Create | `docs/sprints/author-cli-findings/demos/phase_1_output_target.py` |

`run_all_exports.sh` deletes only the `.duckdb` before a re-run; it must delete that mode's README and
manifest too, or its second run is refused. `merge_gate.py`, `determinism.sh` and the pack builder write fresh paths.

**Tests:**
- Each mode × {csv, duckdb}: a missing nested directory is created (C1).
- Each mode × {csv, duckdb}: a second run exits 1 naming a file; every byte on disk is unchanged; the compile is never reached (C2).
- CSV: a lone `<table>.csv` with no README beside it is refused after the compile, before any write.
- CSV: two modes into one directory both succeed.
- `out` is a regular file (csv), or a directory (duckdb): refused, naming it.
- A writer failure on the second table, and a failure writing the manifest: no file of the run is left, a file that was there before is untouched, and a corrected re-run succeeds (C3).
- A duckdb range that fails leaves no `.duckdb`.
- `--next` under duckdb into a missing directory emits window 0, and the next call window 1 (C4).
- File stream: missing directory created; an existing topic file refused, an empty-topic file included, before the head opens; two configs with different topics share a directory. `test_file_sink_with_missing_out_dir_raises_naming_it` flips.
- A stream refused by a business rule creates no directory.
- Stdout sink: **every** stdout line parses, jsonl and debezium, paced and not; the counts are on stderr. The existing tests that filter lines starting with `{` read every line. File and kafka: counts on stdout (C5).
- An existing test that re-exports onto one target gets a fresh path, unless the overwrite was its subject.

### Phase 2: what `init` proposes (60 min)

**Delivers:** finding 4 and finding 5's proposals. **Contracts:** § Phase 2.
**Demo:** both proposals for the spanning emit, loaded and run unedited.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/init.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `tests/exporters/streaming/test_init.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `tests/test_cli_init.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `docs/sprints/author-cli-findings/demos/phase_2_init_proposals.py` |

**Tests:**
- Streaming: an empty type and an empty engine kind are commented with the note; uncommenting one gives a config that loads and streams an empty topic; a kind with rows is unchanged (C6).
- Streaming: an empty collection stays commented when the membership block is uncommented, and the result streams.
- Streaming: every kind empty raises; `init` exits 1 with no output.
- Dimensional: tracked only through capacity columns, or only through `booking__next_opening`: Type 1, with the candidates and their ratio (C7).
- Dimensional: a `constant`, history-tracked column alone: Type 1, the column still proposed.
- Dimensional: a capacity type with an author-tracked property: Type 2 on that property, its supply columns candidates only.
- Dimensional: a supply candidate, uncommented, exports on both a Type-1 and a Type-2 stub.
- A role collection's candidate carries the `where` note and still parses; a capacity collection's does not carry it.
- Every unedited proposal in the suite still loads and runs (C8). Tests that use `dim_courier` or `dim_depot` as their Type-2 example move to a type with an author-tracked property.

### Phase 3: what the README says of a computed column (60 min)

**Delivers:** finding 5's README text. **Contracts:** § Phase 3.
**Demo:** a config with all four computed modes and a membership fact; prints its README section.
**Steps:** none (single implementer). The `TableReport` test sites take one uniform added argument.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/query_spec.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/incremental/driver.py` |
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Modify | `src/fabulexa_forge/exporters/companion/templates/dimensional.md` |
| Modify | `tests/exporters/companion/_fixtures.py` |
| Modify | `tests/exporters/companion/test_artifacts.py` |
| Modify | `tests/exporters/companion/test_date_dimension.py` |
| Modify | `tests/exporters/companion/test_manifest.py` |
| Modify | `tests/exporters/companion/test_paths.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/exporters/test_companion_integration.py` |
| Modify | `tests/incremental/test_companion_artifacts.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `docs/sprints/author-cli-findings/demos/phase_3_computed_columns.py` |

**Tests:**
- One real export with all four modes: README and manifest carry the same exact text for each (C9).
- `elapsed`: the unit follows `unit`; `as: interval` gives none. `scd_window`: `ns` on raw integers, none on a rendered date or timestamp.
- An author description wins on each mode; on `elapsed` the unit stays.
- A `date_ref`, a carried column and a `null:` column resolve as before.
- A `--next` window and a range carry the same descriptions as the full export.

### Phase 4: cleanup and canonical docs (40 min)

**Delivers:** the phase reviews' small findings, the ones below, and the docs. **Demo:** prints `ColumnDecl.derived`'s docstring count against `DerivedSpec`'s fields.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `tools/merge_gate.py` |
| Create | `docs/sprints/author-cli-findings/demos/phase_4_cleanup.py` |

- `ColumnDecl.derived` says "one of the five derivation kinds"; there are eight.
- `merge_gate.py` makes the stream directory by hand; forge now does.

Canonical docs, in this phase's commit (there is no design doc to fold):
- `companion-artifacts.md`: § Writing rules ("Overwritten unconditionally" holds for `--next` only; a failed full export leaves nothing), Invariant 4, the computed-column rule.
- `dimensional.md` § `init` inference contract: the Type-2 rule, supply candidates, the role note, and the passage that says the ratio leaves the proposal unchanged.
- `streaming.md`: the "kind with no rows" row, the passage that reserves commenting-out for alternatives, the file sink's target, the stdout sink's counts.
- `incremental.md` (directories; which proposals are Type 2), `documentation-channel.md` (computed columns), `architecture/README.md` (the new module), `CAPABILITIES.md`.
- `README.md` § `export` and § `stream`: the target rule in one sentence; where the counts go.
- `.claude/skills/export-config/SKILL.md`: the "must not exist yet" paragraph, and what `init` proposes.

### Sprint end (not a code phase), 35 min

One whole-diff review that reads every file; the delivery check (C1 to C10, each to its deciding test
by file and line, or a gap); then `Control session: READY FOR CI <sha>`. No compare, no real-emit run,
no demo run: the nightly does those. No performance risk is predicted (no query changes).

**Total: 285 min** (75 + 60 + 60, cleanup 40, end 35, merge and sync 15). Cleanup is 14%. One session;
hand off after Phase 3 if its context is large.

## Predicted moves

Published worlds (the nightly's 22 runs). **No data file moves, and no source, base or stream file.**

| File | Worlds | Cause |
|---|---|---|
| `dimensional-readme.md` | all six: nhs, retail, ride-sharing, ride-sharing-marketplace, saas-billing, security-logs | the membership paragraph |
| the same | nhs (33 `fk`, 2 `scd_window`), security-logs (11 `fk`), retail (2 `scd_window`) | columns the configs leave undescribed |
| `dimensional-manifest.json` | nhs, security-logs, retail | the same columns' `description` |

The other three worlds describe every `fk` and window column themselves, so their manifests stay. No
published config uses `elapsed` or `ordinal`. No published config is an `init` output, and no
published README or script captures `--sink stdout`.

In the repo: the two clean-identity goldens.

| Case | Phase | Files |
|---|---|---|
| `init-dimensional`, `init-streaming` | 2 | the proposal |
| `export-dimensional` | 2 | `dim_courier.csv`, `dim_depot.csv`, README, manifest (both become Type 1) |
| `stream-jsonl`, `stream-debezium` | 2 | `engine__pairing.jsonl` (empty) is gone; every other topic's bytes stay |
| `export-dimensional`, `export-dimensional-grains`, `drip-dimensional` | 3 | README, manifest |

`docs/qa/merge-gate/configs/` holds committed `init` output: parent-child `stream.yaml` and
`dimensional.yaml`, saas-billing `stream.yaml`. They change when § 7 re-runs the matrix, not here.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal; compare against `SUPPORTED_BASE_FORMAT_VERSION`.
- Read pytest's own summary line and exit code before any commit. Single scripts run under `timeout 300`.
- Suites run shuffled; never `-p no:randomly`.
- Stop your own gated run with plain `kill <pid>`, never `kill -9` and never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same command, never chained after another command.
- No real emits in this sprint. Never `flock` the gate's lock files.
- A phase review lists each file of the diff it read and cites each claim's deciding test by file and line; without that list it is re-run. Mutants only where the reviewer suspects a weak test, on a copy or restored and proven by `cmp`.
- Do not push, merge (but for step 0) or tag. Do not write in `~/projects/leos_claude_starter`.

## Sprint decisions

1. **The rule is per file, not per directory.** Refusing a non-empty directory (finding 2's proposal)
   would stop a source and a dimensional export, or the two stream configs S11 documents, from sharing
   one. Refusing only an existing `.duckdb` would leave CSV's silent overwrite, the worse case: a
   renamed table's old file stays beside the new ones. The README and manifest count as files of the run,
   which is what catches a CSV re-run whose tables were all renamed. Would change it: a mode that
   writes files it cannot name in advance.
2. **Checked twice.** Once before the compile on the files already known, once with every table name.
   One late check would make a DuckDB author wait out a compile to learn the target exists.
3. **No `--force`.** Deleting the files is one command, and the refusal names them. A flag would be a
   second way to lose an earlier run. Would change it: a consumer that must re-run in place.
4. **A failed export removes its files; a failed stream keeps them.** Without the removal, the new rule would
   refuse the author's corrected re-run because of forge's own leftovers. It is safe because entry proved none
   of them existed. A stream's delivered events are real deliveries, and a paced one is often stopped by hand.
5. **`tables[].rows` decides "empty", not the census.** They are equal by contract, and the census is
   optional, so it would need a rule for its absence.
6. **Type 2 follows `temporal_class` and `engine_written`, not a versions-per-record threshold.** A
   threshold is an invented number, and the ratio grows with the length of the run. Over the nine frozen
   composite emits (sidecars read at planning) the two contract attributes turn 18 proposed dimensions Type 1: 8 tracked only
   through supply columns, ride-sharing's driver among them, and 10 whose columns never change. A scenario's own counter (shipping's
   `on_hand`, 110 versions per record) stays Type 2 with its ratio beside it: whether it is an attribute is the author's call.
7. **Role-bound edges stay candidates.** ride-sharing's `fact_trip` reaches its zone and driver only by role. The
   sidecar does not declare role names, and without one the edge repeats rows; `init` reads no data. The candidate now says what to add.
   Its rider edge is already active since section 5. `fact_trip_trip` is already gone: the journey fact is `fact_trip_journey`.
8. **Source `init` keeps empty tables.** An application's database has empty tables; a topic nothing
   was ever published to is noise.
9. **"Currently waiting" is answered in the template, not rewritten.** The words are the producer's table
   description, which forge forwards verbatim by rule (`companion/dictionary.py`). The root text is a composite finding.
10. **All four computed modes, not only `fk` and `elapsed`.** They share one cause: a computed column inherits
    nothing. Describing two would leave the same gap in the other two.

## What Doesn't Change

- `writers/`, `dimensional/columns.py`, every compile: no query and no row changes.
- `write_companion_artifacts` overwrites: `--next` rewrites the pair each window.
- `IncrementalRangeTargetExists`, `read_cursor`, the fresh/lost boundary, the fingerprint.
- `check_supplement_sources_not_outputs`: its message is the more specific one, and `--next` needs it.
- The export verb's stdout counts; the notice channel; exit codes.
- `keys_init.py`, source `init`, the corrupters and their CLI.

## Module Changes Summary

| File | Change |
|------|--------|
| `exporters/output_target.py` | the target rule (new) |
| `errors.py` | `OutputTargetExists` |
| `cli.py` | stdout sink's counts to stderr |
| `exporters/{dimensional,source,base}/engine.py` | the rule around each full export; dimensional stamps `computed_docs` |
| `exporters/streaming/driver.py`, `incremental/driver.py` | the rule; the driver forwards `computed_docs` |
| `exporters/{streaming,dimensional}/init.py` | empty kinds; Type-2 choice, supply and role candidates |
| `exporters/query_spec.py`, `companion/dictionary.py`, `companion/templates/dimensional.md` | computed-column docs, the membership paragraph |
| `config/models.py` | one docstring |
| `tools/run_all_exports.sh`, `tools/merge_gate.py` | delete the companions too; no hand-made directory |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| `run_all_exports.sh` leaves a mode's README and manifest, so its re-run would be refused | small | Phase 1 |
| "one of the five derivation kinds" | small | cleanup |
| `merge_gate.py`'s hand-made stream directory | small | cleanup |
| composite describes a holders or waiters table as records "currently" holding or waiting, though ended intervals are in it | small | composite, next text change |
| the sidecar declares no role names, so `init` cannot propose a fact's role-bound edges | medium | composite contract; needs a format change |

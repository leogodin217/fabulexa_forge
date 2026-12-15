# Sprint: title-and-references (S7 cut, sprint A)

## Purpose

An author names the dataset once, in the config, and the README and manifest carry that name. Anyone
reading the manifest, a loader or a student drawing the schema, learns which table and column each
reference points at, in every mode.

**Design:** `docs/architecture/pending/consumer-voice-readme.md` ("the doc"), § Semantics 1, 4, 5 and 8,
§ Interface Contracts, § Validation Rules, Decisions 1-3, 7, 8, 16-19, Claims 1-16. It holds the semantics;
this spec holds contracts, phases and tests and does not repeat it. The doc is closed to review. Where
this spec's § Sprint decisions say more, they win.
**Cut:** `docs/sprints/consumer-voice-readme-cut.md`.
**Tier: standard** (policy.md, 2026-12-15).

## Scope

**Capabilities touched:** export config (`title`); companion README (first line only) and manifest
(version 7); `init` dimensional and source; the incremental driver (fingerprint, range references); the
QA reference gate; every committed export config.

**Not included:** table shapes, the coverage line, the new README body, reworded descriptions, authored
overviews, the matrix's README check, the consumer note (all sprint B); streams and corrupted bundles;
canonical architecture docs (the fold after sprint B).

## Step 0: merge main (10 min)

`git merge origin/main` if it moved past `baseline_sha`, then `uv sync --all-extras`. S4 sprint B
(`corrupter-grammar`) builds beside this sprint and may land before, during or after it. **After every
later merge of main, run `tools/codemods/add_export_title.py` again**; never resolve a title conflict by
hand: take either side and re-run it.

## Files shared with S4 sprint B

Checked against its branch at b38dc12 and its working tree, which is in its phase 3 of 4.

| File | S4 sprint B | This sprint |
|---|---|---|
| `src/fabulexa_forge/config/models.py` | `Target.where` | `ExportConfig.title` and two validators, about 700 lines away |
| `tests/exporters/dimensional/test_elapsed.py`, `tests/exporters/test_predicate_checks.py`, `tests/exporters/test_state_checks.py` | new cases | the codemod |
| `tests/corrupters/test_empty_bundle.py`, `test_where_checks.py`, `test_where_forms.py`, `tests/exporters/test_queue_column_break.py` | new files holding untitled configs | the codemod, once both are on one branch |

It also changes `exporters/source/plan.py`, `selection_spine.py` and `dimensional/validation.py`. This
sprint reads those and edits none of them: the resolvers live in new modules. Stay out of
`src/fabulexa_forge/corrupters/`, `tests/corrupters/` (but for the codemod), `docs/examples/nhs/README.md`,
every `corrupt.yaml` and `docs/recipes/README.md`.

## Breaking Changes

- Every export config needs a `title`. One without it is refused at load, exit 1, saying what to write.
- `columns[].references` in the manifest is a list of objects or `null`; it was a table name or `null`.
- `manifest_format_version` 6 → 7, once for both.
- The README's first line is the title. The emit's `scenario_name` no longer appears there.
- Internal: `render_readme` takes `config` in place of `mode`; `TableReport` gains a required `write_mode`.

A drip already running keeps going: once its config has a title, the fingerprint is the one it stored, because
`title` is left out of it.

## Success Criteria

The doc's claims 1-16, word for word. § Claims to phases maps each to its phase.

## Contracts

`ReferenceCondition`, `ColumnReference`, `resolve_source_references`, `resolve_base_references`,
`resolve_dimensional_references`, `mark_range_partials`, `propose_title`, and `ExportConfig.title` with
`title_is_present` and `title_is_one_line`: signatures, docstrings and messages exactly as in the doc's
§ Interface Contracts and § Validation Rules. This table says where each lives and what the code around it needs.

| Contract | Module | Note |
|---|---|---|
| `title`, its two validators | `config/models.py` | no default. The fingerprint excludes `title` (`_FINGERPRINT_EXCLUDE`) |
| `propose_title` | `exporters/init_annotations.py` | beside `scenario_comment_lines`; the title goes under the header comments and above `mode:` |
| `ReferenceCondition`, `ColumnReference` | `exporters/query_spec.py` | `references` on `QuerySpec` and `TableReport` becomes `Mapping[str, tuple[ColumnReference, ...]]` |
| `resolve_<mode>_references` | `exporters/<mode>/references.py` (new, three) | pure: a plan or declarations in, entries out; no emit, no SQL |
| `mark_range_partials` | `incremental/driver.py` | applied where `export_window` builds a range's report, so the returned report and the manifest agree |

Changed behaviour of existing functions:

```python
def render_readme(
    config: "ExportConfig",
    emit: "Emit",
    report: "ExportReport",
    overlay: "ReadmeOverlay | None",
    anchor: "EffectiveAnchor | None",
    manifest_filename: str,
) -> str:
    """As today, but the first line is `# <config.title>` whatever the mode or
    the emit's `scenario_name`. `config.mode` selects the packaged template.
    Everything below the first line is unchanged in this sprint."""


def build_manifest_document(...) -> dict[str, object]:
    """As today, plus a top-level `title` (`config.title`), always present.
    `columns[].references` is null, or a list of `{"table", "column", "when",
    "partial"}` objects in the report's order, `when` null or
    `{"column", "value"}`. `manifest_format_version` is 7."""
```

`TableReport.write_mode` is the spec's `write_mode`, forwarded by the three report sites (`write_query_specs`
twice, `_build_windowed_report`). `mark_range_partials` is its only reader in this sprint.

**What the code adds to the doc's resolver rules:**

- *Dimensional.* A dimension may be declared after the fact that names it, so references are stamped once every
  table of the compile is resolved, not inside the loop that builds each spec. `dimensions` holds the resolved
  declarations of the tables this compile delivers: `_resolved_declaration`'s output, omitted tables left out.
  An `fk` to a dimension outside that set (a playback caller's `tables` selection) states no entry. A `date_ref`
  entry is always stated. The key style comes from `resolve_fk_surface`, the function the render uses.
- *Source.* `partial` is true when the target has `where`, `state` or `where_matches_no_row`: on a corrupted bundle a
  dropped `where` key leaves the entries empty, and the table still leaves records out. Two units select alike when
  their `where` entries, `state` entries and `where_matches_no_row` are all equal, order ignored.
- *Base.* A column's output name comes from `column_renames` for the two number families and from the spec's carried
  columns for the rest, as `_output_columns` resolves them.

**Two readers of the old string form** are not in the doc and must move with the type: `_date_ref_columns` in
`exporters/date_dimension.py`, which picks the columns the range guard checks, and the calendar-key branch of
`resolve_column_doc` in `companion/dictionary.py`. Both ask whether one of the column's references names `dim_date`.
If the first one misses, the guard silently checks nothing: its test must fail on an out-of-range date.

```python
"""tools/codemods/add_export_title.py: give every export config without a `title` one.

usage: add_export_title.py [--check] [PATH ...]

With no PATH: every tracked `.py`, `.yaml` and `.md` file under tests/, tools/, examples/recipes/,
docs/examples/, docs/qa/merge-gate/configs/ and .claude/skills/. docs/sprints/ is never touched.
Covers a YAML document or YAML text in a string or code fence holding a `mode: dimensional|source|base`
line, a mapping literal with such a `mode`, and an `ExportConfig(...)` call without `title=`. A manifest
document (`manifest_format_version`) is not a config.

Exit: 0 when nothing is left to do; with --check, 1 when a file would change, naming each, writing nothing.
"""
```

## Phases

### Phase 1: the required title (40 min)

**Cause:** nobody named the dataset. **Claims:** 1-5.
**Delivers:** § Contracts' title rows, the README's first line, manifest 7 with `title`, both `init` proposals, the
codemod and its run over the repo.
**Demo:** a config without a title is refused with the message; titled, its README's first line and manifest show it;
`init`'s unedited proposal exports.
**Steps:** source → author (10 files).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/incremental/fingerprint.py` |
| Modify | `src/fabulexa_forge/exporters/companion/readme.py` |
| Modify | `src/fabulexa_forge/exporters/companion/manifest.py` |
| Modify | `src/fabulexa_forge/exporters/companion/artifacts.py` |
| Modify | `src/fabulexa_forge/exporters/init_annotations.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `src/fabulexa_forge/exporters/source/init.py` |
| Create | `tools/codemods/add_export_title.py` |
| Modify | `tools/merge_gate.py` |
| Modify | `tests/config/test_models.py` |
| Modify | `tests/config/test_loader.py` |
| Modify | `tests/incremental/test_fingerprint.py` |
| Modify | `tests/incremental/test_companion_artifacts.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/exporters/companion/test_manifest.py` |
| Modify | `tests/exporters/companion/test_date_dimension.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `tests/exporters/source/test_init.py` |
| Modify | `tests/test_cli_init.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `docs/sprints/title-and-references/demos/phase_1_title.py` |

Also by the codemod: 123 test files, the 46 export recipes, the 17 published configs, the 4 matrix configs and the
export skill's YAML examples. By hand, the skill's § The four shapes: `title` is required in all three export modes.

**The codemod is prototyped** (`~/.claude/handoffs/title-and-references/add_title_prototype.py`, run at planning in a
scratch clone with the model change). It found every site, its second run changed nothing, and the whole suite then
failed only where expected: the two goldens, four assertions in `test_cli_init.py` that quote `init`'s output (the
codemod rewrote the expected text; write it by hand), and a line number in `test_loader.py`. What is left to write:
`--check`, explicit paths, and the titles:

| Where | Title |
|---|---|
| The 17 published configs | the doc's § 9 table |
| Recipes and the skill's examples, all on a hospital world | `Riverside Hospital: data warehouse`, `…: app database` or `…: every record`, by mode |
| `docs/qa/merge-gate/configs/` and `merge_gate.py`'s bare base config | what `init` proposes for that world and mode; `Every record` for the two base ones |
| Tests | `Test export` |

**Tests:**
- Each mode without `title`: refused at load, exit 1, with the doc's message. Blank, whitespace-only, and one holding `\n`, `\r`, `\x0b` or ` `: refused. A config that is not a mapping still gets Pydantic's own refusal (claim 1).
- Each mode × {csv, duckdb}: the README's first line is `# <title>`, the manifest's top-level `title` equals it and the version is 7, with and without a `scenario_name` in the emit (claim 2).
- `--next` with `title` changed between windows: no mismatch, and the second window's README and manifest carry the new title; a changed table name still mismatches (claim 3).
- `init`, dimensional and source: the proposed title for a declared name, none, a blank one, and one holding a colon, both quote characters, a line break and a leading `#`; each unedited proposal loads and exports (claim 4).
- `add_export_title.py --check` exits 0 on the committed tree; the recipe and example-config suites load every config (claim 5).

**Review of the codemod's diff:** run the committed codemod on the phase's parent commit in a scratch clone, format, and
compare. Files that match byte for byte are read as one change; every other file is read in full.

### Phase 2: where each reference points (70 min)

**Cause:** the plan knows every edge and the manifest does not say. **Claims:** 6-14.
**Delivers:** the reference types, the three resolvers, their stamps, the range rule, the manifest's new shape.
**Demo:** one spanning export per mode; prints each reference column with its targets, then a range's `partial` entries.
**Steps:** source → author (3 files) → author (2 files).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/query_spec.py` |
| Create | `src/fabulexa_forge/exporters/source/references.py` |
| Create | `src/fabulexa_forge/exporters/base/references.py` |
| Create | `src/fabulexa_forge/exporters/dimensional/references.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/date_dimension.py` |
| Modify | `src/fabulexa_forge/exporters/companion/manifest.py` |
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Modify | `src/fabulexa_forge/incremental/driver.py` |
| Create | `tests/_support/reference_rows.py` |
| Create | `tests/exporters/source/test_references.py` |
| Create | `tests/exporters/base/test_references.py` |
| Create | `tests/exporters/dimensional/test_references.py` |
| Create | `tests/exporters/test_references_on_rows.py` |
| Modify | `tests/exporters/dimensional/test_provenance.py` |
| Modify | `tests/exporters/test_query_spec.py` |
| Modify | `tests/exporters/test_date_dimension.py` |
| Modify | `tests/exporters/companion/_fixtures.py` |
| Modify | `tests/exporters/companion/test_artifacts.py` |
| Modify | `tests/exporters/companion/test_date_dimension.py` |
| Modify | `tests/exporters/companion/test_manifest.py` |
| Modify | `tests/exporters/companion/test_paths.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `docs/sprints/title-and-references/demos/phase_2_references.py` |

The source step also moves the existing construction and assertion sites (one added argument at the `TableReport`
sites, the new value at about a dozen assertions), so the suite runs before the authors start. The two tests that pin
empty references in base and source flip: they now assert entries.

**Tests:**
- *Source* (claim 6): a fixed reference; a junction's owner and member; an any-kind reference, with and without `kind_labels`; the log's `item_id`. Each names its table and identity column after a rename, under each key style.
- *Source*: a type split over two tables: both named, each `partial`, output order (claim 7).
- *Source* log (claim 8): one source with the same `where`, and the same `where` written in another order: that table only, not `partial`. The same `state`: that table, `partial`. Two sources of one item type: every table of the kind, once each. A membership source: the owner's tables.
- *Source*: an any-kind reference without its kind column: several targets state nothing, one target states an entry with `when: null`; no declared target states nothing (claim 9). A target type with no table: no entry, others kept (claim 10).
- *Base* (claim 11): id and number columns, a target that elects its number, an any-kind reference with `when`, a renamed table and column, an excluded kind.
- *Dimensional* (claim 12): the key column after a rename; one in the dimension's `key` preferred over another of the same style; an explicit `target_key` the dimension does not project gives `column: null`; both `date_ref` shapes; a dimension declared after its fact; a fact compiled without its dimension; `correlation` stays null.
- The calendar range guard still refuses an out-of-range `date_ref`, and a `date_ref` column keeps its description.
- *On rows* (claim 13): for the dimensional and source proposals and a bare base over each fixture emit, and for all 46 export recipes: every entry with `partial: false` holds on the exported rows, in a full export, after each `--next` window of a DuckDB drip, and in a range. A recipe that cannot be windowed is listed with its reason. The helper reads the manifest and the dataset only, and a planted wrong target makes it fail. Every mode must contribute entries: assert the count is not zero.
- *Range* (claim 14): a type-2 dimension and a fact naming it: the `fk` entry is `partial`, the `dim_date` entry and every source and base entry are unchanged; the same config under `--next` marks nothing.

If main has `tests/_support/drip.py` by then (S4 sprint B adds it), use it for the windows.

### Phase 3: the reference gate reads the manifest; cleanup (50 min: 25 + 25)

**Cause:** source and base rows pass the gate with nothing checked. **Claims:** 15, 16.
**Delivers:** `refs_resolve.py --manifest`, `run_gates.sh` passing it; then the cleanup.
**Demo:** the gate on a clean source export, then on a copy whose manifest names a wrong target.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `tools/qa/refs_resolve.py` |
| Modify | `tools/qa/run_gates.sh` |
| Modify | `tools/merge_gate.py` |
| Modify | `tests/qa/test_refs_resolve.py` |
| Modify | `tests/qa/test_run_gates.py` |
| Modify | `tests/qa/test_merge_gate.py` |
| Create | `docs/sprints/title-and-references/demos/phase_3_reference_gate.py` |

The gate's rules are the doc's § 8 table. It still imports only `duckdb`, `yaml` and the standard library, so it holds
its own copy of the manifest version it knows; a test compares that copy with the exporter's. `run_gates.sh` derives
the path by the companion naming rule, `<dataset stem>-<mode>-manifest.json` beside the dataset, the mode read from the
config. A missing manifest reads `UNGATED`, never a pass. `merge_gate.py` changes only in the text that says the refs
gate checks `fk:` columns alone.

**Tests:**
- Clean source and base exports exit 0 and report the edges checked; a wrong target, and a target column the dataset lacks, each exit 1 naming the column; an entry with `when` judges only its rows; a text column against an integer one compares as text (claim 15).
- `partial` entries and `column: null` are counted and never fail; a planted orphan under `partial` still exits 0.
- A missing manifest, one that is not JSON, and an unknown version each exit 3. No edge in either input exits 4.
- Without `--manifest`, every existing test of the gate passes unedited (claim 16). With it, a dangling `fk` is reported by the config check and by the manifest check.
- `run_gates.sh`: the source and base runs' refs cells go from `PASS(none-declared)` to `PASS`; the matrix's corrupted-source cell stays `info:` and uncounted.

**Cleanup** (time-boxed at 25 min): the phase reviews' small findings; `README.md` § `export` gains one sentence on the
required `title`; the docstrings that still describe `references` as a table name (`QuerySpec`, `TableReport`,
`build_query_specs`, the manifest module); visible changes written to
`~/.claude/handoffs/s7-design/for-fold/title-and-references.md`.

### Sprint end (not a code phase), 25 min

1. One whole-diff review that reads every file (the codemod's as in Phase 1), and the delivery check: claims 1-16, each
   to its deciding test by file and line, or a gap.
2. The nightly's kits, which keep three untitled configs outside this repo: `real-emit/selftest.sh:78`,
   `real-emit/selftest_emits.py:188` and `clean-identity/selftest.sh:46`, under `~/.claude/handoffs/s5-design/`. Title a
   **copy**, run both selftests once on it against the sprint tree through the gate, and leave the difference as
   `~/.claude/handoffs/title-and-references/kits.patch`. Never edit the kits themselves: main refuses `title` until the merge.
3. `Control session: READY FOR CI <sha>`, saying that the patch is applied with the merge.

No compare, no real-emit run, no demo run. No performance risk is predicted: no query is added to an export.

**Total: 195 min** (merge 10, phases 40 + 70 + 25, cleanup 25, end 25). Cleanup is 13%. One session; hand off after
Phase 2 if its context is large.

## Claims to phases

| Claims | Phase |
|---|---|
| 1-5 | 1 |
| 6-14 | 2 |
| 15, 16 | 3 |

## Predicted moves

Published worlds, for the nightly. **No data file and no stream file moves.**

| Files | Cause |
|---|---|
| All 17 READMEs: **line 1 only** | the title |
| All 17 manifests: `manifest_format_version`, `title`, `config.title` | the title |
| All 17 manifests: `columns[].references` | references. Entries: |

| World | dimensional | source | base |
|---|---|---|---|
| nhs | 58 columns, 58 entries | 14, 28 | 13, 17 |
| retail | 6, 6 | 5, 7 | 4, 4 |
| ride-sharing | 11, 11 | 9, 11 | 5, 5 |
| ride-sharing-marketplace | 26, 26 | 7, 9 | 12, 12 |
| saas-billing | 31, 31 | | |
| security-logs | 20, 20 | 5, 11 (4 `partial`) | 2, 2 |
| parent-child | | | 2, 2 |

260 entries in all. The dimensional columns held a table name before and now hold an object; the source and base ones
were null. (The doc's 262 counts the two change-log entries its Decision 19 removes.) No description moves in this sprint.

The merge-gate matrix: the refs cell of its 14 source and base rows goes from `PASS(none-declared)` to `PASS`. The
`corrupted-source` rows may show orphans as `info:FAIL`, not counted.

In the repo, both clean-identity goldens:

| Cases | Phase | Files |
|---|---|---|
| `init-source`, `init-dimensional` | 1 | the proposal |
| `export-source`, `export-dimensional`, `export-dimensional-grains`, `export-base`, `export-base-slice-50`, `drip-source`, `drip-dimensional`, `drip-base` | 1 | README, manifest |
| the same eight | 2 | manifest only |

Every other case and file is unchanged. Anything else that moves is a defect.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal; compare against `SUPPORTED_BASE_FORMAT_VERSION`. Run `tests/test_version_literal_hygiene.py` when a test file is added or renamed.
- Read pytest's own summary line and exit code before any commit. Single scripts run under `timeout 300`.
- Suites run shuffled; never `-p no:randomly`.
- Agents run only the tests for the files they touched (`uv run pytest <files> -q`), plus pre-commit on those files; never a whole suite, a union of suites, or `make check`. The phase gate runs that, once per phase. The codemod's agent checks its run with `tests/config`, `tests/recipes` and `tests/test_cli_init.py`.
- Stop your own gated run with plain `kill <pid>`, never `kill -9` and never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same command, never chained after another command.
- No real emits in this sprint. Never `flock` the gate's lock files.
- A phase review lists each file of the diff it read and cites each claim's deciding test by file and line; without that list it is re-run. Mutants only where the reviewer suspects a weak test, on a copy or restored and proven by `cmp`.
- Do not push, merge (but for step 0) or tag. Do not write in `~/projects/leos_claude_starter`.

## Sprint decisions

1. **The gate goes with the cleanup, not with the resolvers.** The doc puts it in phase 2. That phase already writes
   three resolvers and checks them on rows; the gate is shell and QA tooling that reads the finished manifest. A fourth
   phase would cost another `make check` and review for 25 minutes of work. Would change it: a gate that needs a design choice.
2. **References resolve in a module of their own per mode.** The source plan is 3,600 lines and S4 sprint B is editing
   it; the resolvers read a finished plan and need nothing private. Lost: methods on the plan types, which would put
   manifest vocabulary into planning.
3. **Dimensional references are stamped after the whole compile.** The target's key column must come from the resolved
   dimension, since a corrupted bundle can drop it. Resolving a dimension twice would also send its notices twice.
4. **An `fk` to a dimension outside the compile states nothing.** Source does the same for a type with no table. Only a
   playback selection reaches it, and playback delivers no manifest.
5. **`write_mode` joins `TableReport` now; `upsert_key` and the shape wait for sprint B.** The range rule needs the first.
   Nothing would read the others.
6. **`render_readme` takes `config` now.** It is the doc's final signature for that argument; passing a bare title would
   change the same callers twice.
7. **Recipes are titled for their world, not for their mechanism.** A title names a dataset for its readers; "Fact FK via
   value" would teach the opposite. One name for both recipe worlds: each is a hospital.
8. **The codemod has `--check` and no committed test.** It is a tool for two merges. `--check` proves claim 5 on the real
   tree, and a config it misses fails its own test with the title's message.
9. **The gate refuses a manifest version it does not know**, and a test ties the version it knows to the exporter's, so
   the next bump cannot leave every row `UNGATED` unnoticed.
10. **Contracts come from the doc; no separate design pass.** They were reviewed there. What planning added is in
    § Contracts: the two string readers, the stamping order, and the dropped-`where` case.

## What Doesn't Change

- Every compile's SQL, rows, types, notices and exit codes, but for the refusal of an untitled config.
- The README below its first line, the generated-file marker included. Every description.
- `scenario_name` and `scenario_description` in the manifest; the overlay grammar; `incremental`'s three keys.
- `QuerySpec.event_log` and `window_bounds`; the packaged mode templates.
- `StreamConfig`, `CorruptConfig`, streaming `init`, the playback seam's calls and types.
- The scd2, trace, zero-row and determinism gates; `refs_resolve.py`'s config check.
- `docs/architecture/`, `docs/CAPABILITIES.md`, `docs/qa/merge-gate/matrix.md`, past sprints' files.

## Module Changes Summary

| File | Change |
|------|--------|
| `config/models.py`, `incremental/fingerprint.py` | `title`, required; not part of a drip's identity |
| `exporters/companion/{readme,manifest,artifacts,dictionary}.py` | first line; version 7, `title`, reference objects; the config passed through; the calendar-key test |
| `exporters/init_annotations.py`, `exporters/{dimensional,source}/init.py` | the proposed title |
| `exporters/query_spec.py` | the reference types, `write_mode` on the report |
| `exporters/{source,base,dimensional}/references.py` | one resolver each (new) |
| `exporters/{source,base,dimensional}/engine.py` | the stamps |
| `exporters/date_dimension.py`, `incremental/driver.py` | the calendar-key test; the range rule |
| `tools/codemods/add_export_title.py` | the codemod (new) |
| `tools/qa/refs_resolve.py`, `tools/qa/run_gates.sh`, `tools/merge_gate.py` | the manifest check; its path; the bare base title and the gate's description |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| The nightly's kits hold three untitled configs outside the repo | small | this sprint's end: a tested patch, applied by control with the merge |
| Two readers of `references` as a string are not in the doc, one of them the calendar's range guard | small | Phase 2 |
| The doc says 262 entries; with its own Decision 19 applied there are 260 | small | recorded here; the fold uses 260 |

## Visible to authors and consumers

- Every export config needs a `title`; one without it is refused, and the message says what to write.
- `init` (dimensional and source) proposes one.
- The README's first line is the title, in place of "Dimensional Export" and the like.
- The manifest is version 7: top-level `title`; `columns[].references` is a list of objects, in every mode.
- The reference gate takes `--manifest` and checks source and base exports.
- Every recipe, published config and skill example shows a title.

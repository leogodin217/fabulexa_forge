# Sprint: structural-breaks-downstream

Doc 6 sprint 4. Design: `docs/architecture/pending/corrupters-over-declared-types.md` (cited
as "the doc"), Decisions 18 and 25, cut decision 3 of
`docs/sprints/corrupters-over-declared-types-cut.md`. Claims 36, 47–52, 60, 61. No port-ledger
entries (the cut gives this sprint none).

## Purpose

A bundle `corrupt` wrote says so in its `base.json`, and every export mode exports it as well
as it can: a column the config names but the corrupted bundle lacks is a notice naming the
table, the column, the config site and the cause, and the export carries on without it. A
student given a corrupted bundle runs their clean-world export config, gets exit 0, and reads
on stderr exactly which columns the corruption took and what the export did about each.

## Scope

**Capabilities touched:**
- corrupters: the base-emit writer's `forge_corruption` member and its recomputed `row_census`
  (Decisions 25, 18)
- reader: `Sidecar.forge_corruption` and `CorruptionMark`
- notices: the `column-absent-from-corrupted-bundle` code
- dimensional, source, streaming, base: a column a marked bundle lacks resolves as absent per
  Decision 25's table (as corrected by this spec's decisions 4–6), including the per-column-map
  row and the omitted-table cascade; incremental inherits each mode's compile
- streaming CLI: each eager-pass notice printed once (pre-existing double delivery fixed)

**Not included:** playback's own selection surface (Doc 7; it inherits through the shared
dimensional validation and the stream eager pass, decision 13); the fold's repeated-rows
ordinal and source's ordinal-partitioned event log (sprint 5); the corrupt recipes and the
corrupt-config skill (sprint 5); the real-emit kit (sprint 5) and the real-emit check
(control, after sprint 5); dirtying reference ids (owner ruling: value operations on reference
ids stay refused).

## Breaking Changes

- `write_base_emit` gains two required parameters (`marks`, `census_branch`); its one caller
  is `corrupt_emit`. Internal.
- Every `base.json` `corrupt` writes gains a top-level `forge_corruption` list, and its
  `row_census` (when the source carried one) is recomputed instead of copied. All 145
  corrupter goldens' `base.json` change by exactly that member (none carries a census).
- `corrupt` refuses a source whose `forge_corruption` member is malformed
  (`SidecarStructureError`, exit 1). Before, the member was copied verbatim.
- On a marked bundle, configs that raised a missing-column error now export with notices.
  On an unmarked bundle nothing changes, the error and its text included.
- `fabulexa-forge stream` prints each eager-pass notice once (it printed each twice).

## Success Criteria

- [ ] A corrupt run writes `forge_corruption`, oldest first, whose last entry equals its
      `defects.json`'s `code_version` and `config_fingerprint`; a second run appends (claim 47).
- [ ] The written `row_census` equals the contract's derivation over the written rows, and is
      absent when the source had none (claim 36).
- [ ] On every drifted bundle, each mode's clean-world config exits 0 with one notice per
      named vanished column per config site, and the output lacks the column (claims 48, 60).
- [ ] Predicates, change scopes, the type-2 one-version rule, the omitted-table cascade
      (claim 49), base's verbatim export (52), history facts (61) hold.
- [ ] The same configs on the unmarked copies raise exactly as today; a misspelt column on a
      clean bundle raises as today (claim 50).
- [ ] A windowed drip of a marked bundle equals its one-shot export (claim 51).
- [ ] Every unmarked export is byte-identical to the baseline: the identity harness compares
      equal in every phase demo (decision 8).
- [ ] The CLI evidence the real-emit check's item 11 will repeat exists on synthetic bundles
      (`tests/test_cli_corrupted_bundle.py`).

## Contracts

### Reader (`src/fabulexa_forge/reader/sidecar.py`, exported from `reader/__init__.py`)

```python
@dataclass(frozen=True)
class CorruptionMark:
    """One corrupt run that produced this bundle, as base.json's forge_corruption records it."""

    code_version: str
    """The forge package version of that run; equal to its defects.json code_version."""
    config_fingerprint: str
    """Equal to that run's defects.json config_fingerprint."""


class Sidecar:
    @property
    def forge_corruption(self) -> tuple[CorruptionMark, ...]:
        """The bundle's forge_corruption entries, oldest first; empty when the member is
        absent. A bundle is marked when this is non-empty.

        Parsed from `raw` on each access, never at `from_raw`: `validate`, `corrupt`'s source
        gate and every export whose config names only present columns never parse it, as the
        contract asks of a reader meeting an unknown top-level member. The truncated tape's
        sidecar shares `raw`, so a windowed compile sees the same marks. An entry's members
        other than the two are ignored.

        Raises:
            SidecarStructureError: The member is present but is not a list of objects each
                carrying a string code_version and a string config_fingerprint.
        """
```

### Base-emit writer (`src/fabulexa_forge/corrupters/base_writer.py`)

```python
def write_base_emit(
    state: "CorruptState",
    source_sidecar_raw: "Mapping[str, object]",
    out_dir: "Path",
    marks: "tuple[CorruptionMark, ...]",
    census_branch: str | None,
) -> None:
    """Write run.duckdb and base.json from the final working set, as today, with two
    top-level members not copied from the source:

    - `forge_corruption`: `marks` rendered as a list of {code_version, config_fingerprint}
      objects in tuple order (the caller passes the source's marks followed by this run's).
    - `row_census`: when `census_branch` is not None, recomputed from the database just
      written, by the contract's derivation: {census_branch: {"table_rows": {table: rows}
      for every written table, "history_series": {kind: {property: {"rows", "records"}}}
      over the written history's rows and distinct record_ids per (kind, property),
      series with zero rows absent}}, keys sorted at every level. When None, the output
      carries no row_census.

    Every other top-level member is copied verbatim, as today.

    Args:
        state: The final working set.
        source_sidecar_raw: The source sidecar's raw mapping.
        out_dir: The output directory.
        marks: Every corrupt run that produced the output, oldest first; non-empty.
        census_branch: The sole branch's fork_path when the source carries a row_census;
            None when it carries none.

    Raises:
        ExportRuntimeError: Opening or writing the output fails.
        duckdb.OutOfMemoryException: As today (corrupt_emit attaches the reader's sentence).
    """
```

`corrupt_emit` (behaviour change only, signature unchanged): reads
`emit.sidecar.forge_corruption` before materializing the working set (a malformed member
refuses before any work), computes `fingerprint_config(config)` once before the write, and
passes `(*source_marks, CorruptionMark(__version__, fingerprint))` and
`census_branch = fork_path if emit.sidecar.row_census is not None else None`. The manifest
uses the same fingerprint value.

### Notices (`src/fabulexa_forge/exporters/notices.py`)

```python
COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE: Final = "column-absent-from-corrupted-bundle"
"""The notice code for a column a marked bundle lacks (Decision 25)."""


def column_absent_notice(table: str, column: str, site: str, result: str) -> Notice:
    """The notice for one (bundle table, column, config site) a marked bundle lacks.

    message: "table '<table>': column '<column>' is named by <site> but is absent from
    this corrupted bundle (base.json carries forge_corruption: a corrupt run dropped or
    renamed it, or the config misspells it); <result>". The CLI's sink prefixes
    "notice: " as for every notice.

    Args:
        table: The bundle table the config site resolves against (records__<kind>,
            membership__..., history never: history sites are not column sites).
        column: The name the config gives, as the config spells it.
        site: The mode's label for the config site (the table below).
        result: One of the result phrasings below, exactly.

    Returns:
        The Notice, code COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE.
    """
```

**Result phrasings (exact; every mode uses these and no other):**

| Row (Decision 25) | `<result>` |
|---|---|
| output column list | `omitted from the output` |
| row predicate | `the predicate matches no row` |
| change scope | `it contributes no update` |
| input of a derived column | `derived column '<output column>' is omitted` |
| per-column map entry | `the entry is dropped; the rest of the map applies` |
| a type-2 table's only versioning column | `omitted from the output; it was the only versioning column of type-2 table '<table>', which keeps one version per record` |
| a key the output cannot be built without | `output table '<table>' cannot be built without it and is omitted` |
| the cascade (one per foreign key into the omitted table) | `foreign key '<table>.<column>' into omitted table '<target>' is omitted` |

The cascade notice carries the root vanished column's `table`, `column` and `site`, so every
omission names the column that caused it.

**Site labels:** dimensional `output table '<t>' column '<c>' (<field>)` for a column site
(`from`, a derived input such as `start_source`, `lookup`, `fk where`) and
`output table '<t>' (<field>)` for a table site (`source.filter`, `source.where`); source
the owner labels its errors use today (`table '<t>' (<field>)`, `events source #<n>
(<field>)`); streaming `stream '<n>' (<field>)`; base `base <rename|render> for table '<t>'
(<field>)`. `<field>` is the config key as the author wrote it (`columns`, `rename`,
`descriptions`, `render`, `where`, `filter`, `only`, `ignore`, `properties`, `fields`).

Example (stderr): `notice: table 'records__courier': column 'prop__name' is named by output
table 'dim_courier' column 'name' (from) but is absent from this corrupted bundle (base.json
carries forge_corruption: a corrupt run dropped or renamed it, or the config misspells it);
omitted from the output`

### The rule at every site (dimensional, source, streaming, base)

Every site that today checks a config-named column against the sidecar keeps its check; when
the name is absent from the site's sidecar table it reads `sidecar.forge_corruption`: empty
→ raise exactly today's error; non-empty → emit one `column_absent_notice` and resolve per
the table below. The marker is read only on that branch. Sites that today pass a name to SQL
with no sidecar check (dimensional records `filter` keys other than `prop__`/`ref_*`,
membership `source.where` keys, a destination dim's `filter` in the FK population) gain a
presence check that runs the marked branch only: on an unmarked bundle they reach DuckDB and
fail as today.

| Mode | Site | Resolution on a marked bundle |
|---|---|---|
| dimensional | column `from`, `correlation` | the output column is omitted; any output column or ordinal whose input it is, is omitted (derived) |
| dimensional | derived inputs (`value_map`/`date_parse`/`decimal`/`json_precision`/`date_ref` `from`, `timestamp.source`, `date_ref.source`, elapsed `correlate_on`/`start_source`/`end_source`/`other_where` keys, ordinal `partition_by`/`order_by` over an omitted column) | the derived column is omitted |
| dimensional | `lookup` `property` | the lookup column is omitted |
| dimensional | records `filter`, membership `source.where`, `fk` `where` | the predicate matches no row (an fk whose `where` matches nothing resolves to NULL, as an unmatched fk does today) |
| dimensional | `scd: type2` left with no projected tracked column | decision 5: the table keeps its declared columns and key, one version per record from its creation, open-ended |
| dimensional | a `key` column omitted | the table is omitted; every `fk` column into it, in any table, is omitted (cascade) |
| source | state/junction `columns` | omitted |
| source | `rename`, `descriptions`, `render` (state, junction, event-source property and member-field `rename`) | entry dropped |
| source | table and event-source `where` | matches no row |
| source | event `only`/`ignore` (records and membership) | contributes no update |
| streaming | `properties`, membership `fields` | omitted from the after-image |
| streaming | `where` | matches no row (the stream's topic is still declared, with no events) |
| streaming | `only`/`ignore` | contributes no update |
| streaming | `render`, `rename` entries | entry dropped |
| base | `rename[].columns`, `rename[].descriptions`, `render[].render` keys | entry dropped |

**Strict on every bundle, marked or not:** a table (grain, `kind`, `membership` property,
base `rename[].table`/`render[].table`/`exclude`), an election surface (`keys:`), a stream key,
a history site (`history_point`/`history_interval`/journey-fact `property`: it reads `history`
rows, which a rename or drop leaves in place, claim 61), a reference-path hop that names a
present non-reference column. No operation removes a table or an identity or reference column
(Decisions 12, 17), so none of these can be a corruption's wart.

**Downstream of a resolved site** the mode carries the resolution, not the config: streaming's
fold and the derivations layer (`derivations/properties.py`'s re-check) receive only present
columns; dimensional FK compilation, `_guard_fk_columns`, the companion artifacts and
`build_query_specs`' callers see the omitted tables as absent. The derivations layer is not
relaxed.

## Phases

Every phase: pre-commit on the touched files; the phase's area suites in shuffled order
(pytest-randomly's default; never `-p no:randomly`, not even while debugging), then its gate;
a review that lists each file of the diff it read and cites, for each claim of the phase, the
deciding test by file and line. Source files are read in full. A test file over about 500
lines may be read as its diff hunks plus every function they touch, and the review says so.
An approval that does neither is re-run, not counted. Report the area-suite and gate minutes
in the phase note.

**Agent rules (in every agent prompt).** Never a bare base-format version literal in a test
or source file (compare against `SUPPORTED_BASE_FORMAT_VERSION`). Read pytest's or make's own
summary line and exit code, never a trailing `tee`'s or echo's; a background gate reports
make's or pytest's own exit code. A DuckDB cursor does not inherit its connection's time zone.
`rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command; never a
command substitution, a path read from a file, or an `rm` chained after another command.
Single tests and one-off scripts under `timeout 300`; a longer bound needs its reason in the
status file before the run starts. Full `make check` only through
`~/.claude/handoffs/control2/gate make check`; a real-emit run only through
`~/.claude/handoffs/control2/gate --exclusive` (one is planned, phase 2). Kill a process by
PID, never `pkill -f`. A mutant check edits a copy, or edits and restores the file and proves
the restore with `cmp` against `git show HEAD:<path>`. Parallel agents in one worktree get
disjoint file lists. Navigate Python symbols with cclsp (a hook blocks symbol-shaped grep
over `.py`). Never write, stash or revert `~/projects/leos_claude_starter`; never touch
`~/projects/fabulexa_composite`.

**The ledger rule.** No phase adds a ledger entry. A strict XPASS in a gate is read, removed
from `tests/port_ledger.yaml` and named in the phase note.

**The golden rule.** `FORGE_REGENERATE_GOLDENS=1` is used only in phase 2, for the corrupter
goldens' `base.json`. Phase 2's demo classifies the golden diff against the phase's start
commit: every `base.json` differs only by the added `forge_corruption` member, every
`run.jsonl` and `defects.json` is byte-identical. Any other golden change in any phase is a
defect.

**The identity rule (decision 8).** From phase 1 on, every phase demo runs
`demos/identity_harness.py compare` and exits non-zero on any difference from
`demos/identity_baseline.json`, which phase 1 captures on the baseline `src`.

**For-fold note.** Each phase updates
`~/.claude/handoffs/corrupters/for-fold/structural-breaks-downstream.md` with every change an
author or consumer reads, before and after (written as planned at plan time; each phase
confirms or corrects its section).

### Phase 1: Carried in, and the identity baseline

**Delivers:** sprint 3's two review items, and the baseline every later phase is compared
against. No `src` change.
**Demo:** the retired-names guard fails on a scratch copy of `tests` with one retired token
planted and passes on the tree; the identity harness, run twice, compares equal to the
committed baseline (determinism), and `git diff <baseline_sha> -- src` is empty at the
phase's commit.
**Contracts:** none.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/corrupters/test_any_kind_references.py` |
| Create | `tests/test_retired_format13_names.py` |
| Create | `docs/sprints/structural-breaks-downstream/demos/identity_harness.py` |
| Create | `docs/sprints/structural-breaks-downstream/demos/identity_baseline.json` |
| Create | `docs/sprints/structural-breaks-downstream/demos/phase_1_carried_in.py` |

**Tests:**
- `test_null_kind_row_is_filtered_out_of_dangle_and_mispoint` (lines 120–139): the test
  nulls the whole edge (`null_cells` writes `prop__subject`, `ref_kind__subject`,
  `ref_index__subject`), so it proves the NULL-id filter, the case the code reaches first.
  Rename it `test_null_edge_row_is_filtered_out_of_dangle_and_mispoint` and say so in the
  docstring; add the case its old name claimed: a row whose `ref_kind__subject` alone is
  NULL (id present) is not eligible either (built on a `write_emit` copy of the spanning
  decision row, since no operation can write `ref_kind__` alone). If that row cannot pass
  `corrupt`'s source gate (C7 holds the edge NULL together), test the filter at the
  eligibility function instead and say which in the docstring.
- `tests/test_retired_format13_names.py`: no file under `src` or `tests` matches
  `build_membership_intervals`, `\bmembership_intervals\b`, `oncall`,
  `membership__actor__appointments` or `membership__patient__visits` (decision 11: not
  `records__actor`, the live `history_series` type); a second test pins the pattern's
  edges: it does not match the playback contract term "membership interval(s)" nor
  `membership__team__capacity__holders`, and does match each retired token. Each failure
  names file and line. `examples/` is outside the scan until sprint 5 rewrites the corrupt
  recipes that still name `oncall`.
- The identity harness (decision 8): `capture` and `compare` subcommands. It exports, with
  the CLI's own functions and fixed output paths, `--fmt csv` where the mode supports it:
  every non-corrupt recipe in `examples/recipes/` over the bed world (the recipe tests'
  emit); each mode's `init` proposal over the clean spanning fixture (dimensional, source,
  streaming), and a base export of it; one `--next` drip to completion per incremental mode
  (dimensional, source, base) on the bed world. It records each output file's SHA-256 and
  the notice sequence. It records the exception class and message of: each mode's spanning
  proposal on each drifted spanning bundle (decision 18's five) with any
  `forge_corruption` member stripped (JSON load, delete, dump with the writer's formatting);
  and one misspelt-column config per mode on the clean bed world.
- Gate: `uv run pytest tests/corrupters/test_any_kind_references.py tests/test_retired_format13_names.py -q`
  (about 1 min). No shared surface, so no full `make check`.

### Phase 2: The marker and the census

**Delivers:** `Sidecar.forge_corruption`, `CorruptionMark`, the writer's `forge_corruption`
member and recomputed `row_census`, `corrupt_emit` wiring; corrupter goldens regenerated.
**Demo:** corrupting the bed world twice gives two marks, oldest first, each equal to its
run's `defects.json`; a census-carrying emit after `duplicate_rows`, `delete_rows` and
`drop_events` gets a census equal to a recount of the written rows; a malformed member
refuses `corrupt`; the golden classifier (the golden rule); the identity compare.
**Contracts:** `CorruptionMark`, `Sidecar.forge_corruption`, `write_base_emit`,
`corrupt_emit`'s behaviour.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/reader/__init__.py` |
| Modify | `src/fabulexa_forge/corrupters/base_writer.py` |
| Modify | `src/fabulexa_forge/corrupters/engine.py` |
| Modify | `tests/corrupters/test_base_writer.py` |
| Modify | `tests/corrupters/golden/` (every case's `base.json`, regenerated) |
| Create | `tests/reader/test_forge_corruption.py` |
| Create | `tests/corrupters/test_corruption_mark.py` |
| Create | `docs/sprints/structural-breaks-downstream/demos/phase_2_marker_census.py` |

**Tests:**
- Reader (`test_forge_corruption.py`, emits from `write_emit` with `extra`): absent member →
  `()`; one and two entries → marks in order; an entry with an extra member parses; a
  non-list, a non-object entry, a missing or non-string `code_version` or
  `config_fingerprint` → `SidecarStructureError` naming the member; `from_raw` succeeds on a
  malformed member (lazy); the truncated-tape sidecar of a marked emit returns the same
  marks; `validate`'s report on a marked bundle equals its report with the member removed.
- Claim 47 (`test_corruption_mark.py`): a `corrupt` of the bed world (a `mutate_cells`
  `typo` on an author column, impact `none`, so the output passes the source gate) writes
  one mark equal to its `defects.json`'s `code_version` and `config_fingerprint`; corrupting
  that output again writes two, the first unchanged; `forge_corruption` is `()` on every
  uncorrupted fixture builder's emit (spanning, conformance spanning, bed, history_series,
  interval emit); a source carrying a malformed member → `SidecarStructureError`, and
  `out_dir` is not created.
- Claim 36: on a `write_emit` emit carrying a correct `row_census` (computed in the test),
  after `duplicate_rows` on a records table, `delete_rows`, and `drop_events` on `history`,
  the output's census equals a recount of the output `run.duckdb` (each table's rows; per
  `(kind, property)` history rows and distinct `record_id`s; a series emptied by the drops
  absent; keys sorted); a source with no census → output with none. Mutant: the writer
  copying the source census is killed by the `drop_events` case.
- `test_base_writer.py`: assertions that the written sidecar's top-level members equal the
  source's are restated as "equal except `forge_corruption` (and `row_census` when present)".
- Goldens: regenerated once (the golden rule).
- Area suites: `uv run pytest tests/reader tests/corrupters tests/recipes/test_corrupt_recipes.py tests/test_cli_corrupt.py tests/integration/test_corrupt_source.py tests/integration/test_corrupt_base.py`
  (about 12 min on 10b7909: reader 2.1, corrupter floor 9.7). Gate: `~/.claude/handoffs/control2/gate make check` (the reader is a
  shared surface).
- **One real-emit run (decision 12)**, after the gate passes: sprint 1's kit
  (`~/.claude/handoffs/corrupters/measure/`, `drop_1pct.yaml`) on security-logs at
  `5f64ab82` through `~/.claude/handoffs/control2/gate --exclusive`, under
  `/usr/bin/time -v`, default thread cap, THP recorded: peak under 4 GiB and wall time under
  120 s with the census recomputed (security-logs carries one). Its synthetic evidence first
  is the claim-36 test and its killed mutant. Compare only time and peak; the output now
  differs from the kit's kept runs by design. Command (`run.sh` takes the gate itself; pass
  `--forge` because its default is sprint 1's removed worktree):
  `~/.claude/handoffs/corrupters/measure/run.sh ~/.claude/handoffs/corrupters/measure/drop_1pct.yaml ~/.claude/handoffs/corrupters/measure/runs/s4-drop_1pct --forge ~/projects/worktrees/structural-breaks-downstream`.
  Record its `results.tsv` line, and also check that the output's `base.json` carries one
  mark and a `row_census` whose `history` count equals the written `history` rows.

### Phase 3: Dimensional on a marked bundle

**Delivers:** the notice device and the rule at every dimensional site, including the
one-version type-2 rule and the omitted-table cascade; the drifted-bundle test module the
later phases share.
**Demo:** the spanning fixture's dimensional proposal on each drifted bundle exits 0 and
prints its notices (shown); the same on the unmarked copies prints today's error; a dim
whose `key` comes from a dropped payload column is omitted with its foreign keys, and the
export has no dangling reference; the identity compare.
**Contracts:** `COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE`, `column_absent_notice`, the rule
(dimensional rows).
**Steps:** `source → author (1 file)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/notices.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/lookup.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/populations.py` |
| Modify | `tests/exporters/test_notices.py` |
| Create | `tests/exporters/_corrupted_bundles.py` |
| Create | `tests/exporters/dimensional/test_corrupted_bundle.py` |
| Create | `docs/sprints/structural-breaks-downstream/demos/phase_3_dimensional.py` |

**Tests:**
- `_corrupted_bundles.py` (decision 18): builds, by `corrupt_emit` with `schema_drift`, the
  four drifted spanning bundles of Decision 10 (rename `records__customer.prop__state__loyalty`;
  drop `records__order.prop__run__fulfilment`; drop `records__courier.prop__capacity__units`;
  rename `records__depot.prop__booking__horizon` to a non-colliding name), the author-column
  drift (rename `records__courier.prop__name`), and the bed world with `patient.prop__name`
  dropped and with `patient.prop__status` dropped; `unmarked_copy(dir)` removes the member.
  Probed on 10b7909: all seven corrupt runs succeed.
- Notice: `column_absent_notice`'s message verbatim; the code joins the registry test.
- Claim 48 (dimensional): the spanning proposal on each drifted bundle exports with exit 0,
  one notice per (table, column, site) with the exact message, and no output column from
  the vanished name; the bed proposal on `prop__name` dropped exports with its notice.
  Each mode's own proposal from the drifted bundle exports with no notice.
- Claim 49 (dimensional): a records `filter` on a vanished column → the table has zero rows,
  with the notice; a membership `source.where` key and an `fk` `where` likewise; a derived
  column whose input vanished (an elapsed `start_source`, a `value_map` `from`) is omitted
  with the derived-result notice; `dim_patient` (type 2) on `prop__status` dropped keeps
  its declared columns and key, one row per patient with `valid_from` at creation and
  `valid_to` NULL, with the one-version notice; a dim keyed on a dropped payload column is
  omitted, every `fk` into it is omitted with its cascade notice, and no fact column
  references a missing dim row.
- Claim 50 (dimensional): each of those configs on the unmarked copy raises today's error
  class and message (including the Binder-error sites, which stay DuckDB errors); a
  misspelt `from` on the clean spanning fixture raises as today; on a marked copy it gives
  the notice.
- Claim 61: on the bed world with `patient.prop__status` dropped and marked, the
  `fact-from-history` recipe exports the `status` history rows unchanged, with no notice.
- The marker is read only on the absent branch: an export of the clean spanning proposal
  on a bundle whose `forge_corruption` member is malformed exports byte-identical output
  with no error (the member is never parsed); a mutant that reads the marker before the
  presence check is killed by it.
- Area suites: `uv run pytest tests/exporters/dimensional tests/exporters/test_notices.py tests/recipes/test_recipes.py`
  (about 1 min on 10b7909). Gate: `~/.claude/handoffs/control2/gate make check`.

### Phase 4: Source and base on a marked bundle

**Delivers:** the rule at every source and base site.
**Demo:** a source config naming the drifted columns in `columns`, `rename`, `render`,
`where` and an event source's `only` exports each drifted bundle with its notices; base
exports a drifted bundle with the renamed column verbatim and `history` under the old
property, its `rename`/`descriptions` entry for the vanished column dropped; unmarked
copies raise as today; the identity compare.
**Contracts:** the rule (source and base rows).
**Steps:** `source → author (2 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Create | `tests/exporters/source/test_corrupted_bundle.py` |
| Create | `tests/exporters/base/test_corrupted_bundle.py` |
| Create | `docs/sprints/structural-breaks-downstream/demos/phase_4_source_base.py` |

**Tests:**
- Claim 48 (source): a hand config over the spanning fixture naming each drifted column in a
  state table's `columns` and `rename` and an event source's `only` (the proposal names
  none, probe) exports each drifted bundle with exit 0, one notice per site, and no output
  column from the vanished name. The source proposal from the drifted bundle exports with no
  notice.
- Claim 49 (source): a table `where` and an event-source `where` on a vanished column → zero
  rows, with the notice; `only`/`ignore` naming one → no update row carries it.
- Claim 50 (source, base): every config above on the unmarked copy raises today's error
  class and message; a misspelt column on the clean bed world raises as today.
- Claim 52: base exports the loyalty-rename bundle with `prop__state__tier` (the renamed
  column) carried verbatim and `history`'s rows under `state__loyalty`; no output file
  contains the string `forge_corruption`.
- Claim 60 (base and source halves): on the bed world with `patient.prop__name` dropped and
  marked, a base config whose `rename` and `descriptions` name `prop__name`, and a source
  config whose `render` election names it, export with exit 0 and one notice per entry; on
  the unmarked copy each raises as today.
- Area suites: `uv run pytest tests/exporters/source tests/exporters/base tests/recipes/test_source_recipes.py tests/recipes/test_base_recipes.py`
  (about 1.2 min on 10b7909). Gate: `~/.claude/handoffs/control2/gate make check`.

### Phase 5: Streaming, incremental, and the CLI evidence

**Delivers:** the rule at every streaming site; each eager-pass notice printed once by
`stream`; drips equal to one-shot exports; the CLI tests that are the real-emit check's
synthetic evidence; the Kafka rig case.
**Demo:** the spanning streaming proposal streams each drifted bundle with exit 0 and its
notices, printed once each; a `--next` drip to completion per incremental mode on a drifted
bundle equals the one-shot export; the identity compare.
**Contracts:** the rule (streaming rows).
**Steps:** `source → author (4 files)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/presentation.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/driver.py` |
| Create | `tests/exporters/streaming/test_corrupted_bundle.py` |
| Create | `tests/incremental/test_corrupted_drip.py` |
| Create | `tests/test_cli_corrupted_bundle.py` |
| Modify | `tests/integration/kafka/test_kafka_cli.py` |
| Create | `docs/sprints/structural-breaks-downstream/demos/phase_5_streaming_incremental.py` |

**Tests:**
- Claim 48 (streaming): the spanning proposal streams each drifted bundle with exit 0, one
  notice per (stream, column, site), and no after-image key for the vanished property.
- Claim 49 (streaming): `where` on a vanished column → no events for the stream (its topic
  declared); `only`/`ignore` naming one → it adds no `u` event.
- Claim 50 (streaming): the unmarked copies raise today's error and message.
- Claim 60 (stream half): on the bed world with `patient.prop__name` dropped and marked, a
  stream whose `render` and `rename` name `name` streams with exit 0 and one notice per
  entry; on the unmarked copy it raises as today.
- Sprint decision 10: `stream` (CLI) prints each eager-pass notice exactly once — the pre-existing
  outside-domain notice and the new one; the render pass's notices are a subset of the
  head's (asserted before its sink is discarded).
- Claim 51 (`test_corrupted_drip.py`): for dimensional, source and base, a `--next` drip
  to completion of a marked drifted bundle equals the one-shot export (rows, in canonical
  order), and each invocation's `column-absent-from-corrupted-bundle` notices equal the
  one-shot's (decision 9). If the dimensional windowed compile delivers a plan notice once
  per horizon, its start-horizon compile takes a discarding sink (every notice it can emit,
  the end horizon emits too) and the change is named (decision 9).
- CLI evidence (`test_cli_corrupted_bundle.py`, decision 15): `fabulexa-forge export`
  (dimensional, source, base) and `fabulexa-forge stream` on the units-drop and
  author-rename bundles exit 0 and print the exact notice lines on stderr, counted; on the
  unmarked copies exit 1 with today's error line.
- Kafka rig (`test_kafka_cli.py`, marker `kafka`): `cmd_stream` with `sink: kafka` on the
  units-drop bundle delivers the stream with no `capacity__units` key in any value and one
  notice. Skips without a broker; control runs it at accept.
- Area suites: `uv run pytest tests/exporters/streaming tests/incremental tests/test_cli_stream.py tests/test_cli_corrupted_bundle.py tests/recipes/test_stream_recipes.py tests/playback`
  (about 3 min on 10b7909, before the new files). Gate: `~/.claude/handoffs/control2/gate make check`.

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree: the
port-ledger check and the acceptance gate (about 19 min at sprint 3's end). The ledger holds
184 entries plus or minus any named move. `git diff <baseline_sha> -- tests/corrupters/golden`
shows only the `forge_corruption` member in each `base.json`. The identity harness compares
equal. The delivery check maps claims 36, 47–52, 60, 61 to their deciding tests by file and
line, or lists each gap. Report every phase's gate minutes and anything the sprint-end check
caught that a phase gate missed. No GitHub CI (sprint branches get none). Control runs the
Kafka rig at accept (`make kafka-up`, `~/.claude/handoffs/control2/gate make kafka-it`,
`make kafka-down`): phase 5's marked case is the rig's exercise of this sprint's streaming
change, and `test_kafka_cli.py`'s existing cases run the unmarked `cmd_stream` compile this
sprint touched end to end to a broker.

## What Doesn't Change

- Every export of an unmarked bundle: output bytes, notices, errors and their text
  (decision 8's harness; the Binder-error sites stay Binder errors).
- The derivations layer, the reader's relations and `validate`: no check added or removed,
  no verdict changed by the marker (pinned in phase 2).
- `init` in every mode: it proposes from the broken sidecar and never reads the marker.
- The corrupter operations, selection, the manifest, `defects.json` and `run.duckdb`.
- Playback's own selection surface (Doc 7).
- `tests/_support/` (no shared fixture change; the drifted bundles live in
  `tests/exporters/_corrupted_bundles.py`).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/reader/sidecar.py` | `CorruptionMark`; `Sidecar.forge_corruption` (lazy) |
| `src/fabulexa_forge/reader/__init__.py` | export `CorruptionMark` |
| `src/fabulexa_forge/corrupters/base_writer.py` | `marks`, `census_branch`; census from the written database |
| `src/fabulexa_forge/corrupters/engine.py` | source marks read first; fingerprint once; writer wiring |
| `src/fabulexa_forge/exporters/notices.py` | the code and `column_absent_notice` |
| `src/fabulexa_forge/exporters/dimensional/{validation,engine,fk,scd,lookup,populations}.py` | the rule; one-version type 2; omitted-table cascade |
| `src/fabulexa_forge/exporters/source/plan.py` | the rule |
| `src/fabulexa_forge/exporters/base/plan.py` | the rule (rename, descriptions, render keys) |
| `src/fabulexa_forge/exporters/streaming/{engine,selection,presentation}.py` | the rule |
| `src/fabulexa_forge/exporters/streaming/driver.py` | the render pass's notices discarded |
| `tests/test_retired_format13_names.py` | claim 40's guard, committed |
| `tests/corrupters/test_any_kind_references.py` | the NULL-edge test named for what it proves |
| `tests/reader/test_forge_corruption.py` | accessor |
| `tests/corrupters/test_corruption_mark.py` | claims 47, 36 |
| `tests/corrupters/test_base_writer.py` | top-level copy assertions restated |
| `tests/corrupters/golden/*/base.json` | `forge_corruption` added |
| `tests/exporters/_corrupted_bundles.py` | the drifted bundles |
| `tests/exporters/{dimensional,source,base,streaming}/test_corrupted_bundle.py` | claims 48–50, 52, 60, 61 per mode |
| `tests/exporters/test_notices.py` | the code registered |
| `tests/incremental/test_corrupted_drip.py` | claim 51 |
| `tests/test_cli_corrupted_bundle.py` | the CLI evidence |
| `tests/integration/kafka/test_kafka_cli.py` | one marked case |
| `docs/sprints/structural-breaks-downstream/demos/*` | five phase demos, the identity harness and baseline |

## Sprint decisions

1. **Five phases, four full checks plus the sprint end.** Phase 1 changes only tests (its
   own suites); phases 2–5 each change a shared surface (the reader; the exporters) and take
   `gate make check`. Options: three phases (marker with dimensional; source, base and
   streaming together) saves two full checks (about 38 min) but puts 7,000–8,000 source
   lines in each review read in full, past where phase reviewers have been seen approving
   without reading; one phase per mode (six, base alone) adds a full check for about 0.5 h
   of base work that shares the per-column-map row with source. *Would change the call:* a
   review rule letting source files be read as diff hunks, which would merge phases 4 and 5.
2. **The relaxation lives at each existing raise site, with one shared notice builder.**
   Options: a pre-pass that prunes the config against a marked sidecar before an unchanged
   compile (lost: it re-implements, in a second walker, every mode's "which bundle table does
   this name resolve against" — the knowledge whose check raises today — and still needs
   in-compile handling for predicates, the type-2 rule and the cascade, so two mechanisms
   where one serves); a marked-bundle flag threaded as a compile mode (lost: the marker is
   already on the sidecar every site holds). The doc's own contract places the read before
   each missing-column error. *Would change the call:* a fifth mode or a config grammar
   whose sites cannot see the sidecar.
3. **The marker is read lazily from `raw`, and only on the branch where a name is already
   absent.** So the conformant path does no new work and reads nothing new, and the
   truncated tape (which reuses `raw`) carries the marks into every windowed compile with no
   change to `derivations/truncated_tape.py`. **Memory answer:** no export path, conformant
   or marked, gains a pass over a table. Resolution reads only the sidecar (all four surveys
   and the probe: every site checks names before any row is read); a predicate that matches
   no row compiles to a false predicate; an omitted column, output or version only removes
   work. So no security-logs measurement is planned for the exporters; phase 3 pins "read
   only on the absent branch" with a malformed-marker test and a killed mutant. Options:
   parse at `from_raw` (lost: a malformed forge member would stop `validate` and every
   export, against the contract's unknown-member rule). *Would change the call:* a site that
   must know the marker before resolving names; none exists.
4. **The notice names the config site and the cause; the message carries no `notice: `
   prefix.** A student must learn which column, from which table, named where, and why: the
   doc's text named neither the site (two dims sourcing one column printed identical lines)
   nor what a marker means. The CLI's renderer already prefixes `notice: `, so the doc's
   text would have printed it twice. Options: the doc's text (lost: above); a structured
   notice (lost: notices are code + message by design, notices.md). *Would change the
   call:* authors reporting the line too long to read; then drop the cause clause, never the
   site.
5. **A type-2 dim left with no versioning column keeps its declared shape with one version
   per record**, not Decision 25's "renders as type 1". `init` keys every type-2 table on
   `[id, valid_from]` (probe), so type 1 would drop a declared key column and two declared
   columns, and break `as_of` foreign keys into the dim. One version per record from its
   creation, open-ended, is exactly what the versioned relation yields for a record whose
   versioning columns never change (its first boundary is the genesis row at creation, C13),
   so every value traces to the bundle. Options: type 1 (lost: above); omit the table (lost:
   loses every other column). *Would change the call:* a dimension grammar whose type-2 key
   omits the validity column.
6. **The omitted-output row is reachable only in dimensional.** A dim's `key` can come from
   a payload column, which `schema_drift` can drop. Source and streaming build outputs only
   on election surfaces (`record_id`, `record_index`, `presentation_id`) and `item_id`,
   which no operation removes (Decisions 12, 17); those sites stay strict on every bundle.
   Source references translate against the target kind's records, not output tables (survey),
   so no source cascade exists. *Would change the call:* an operation that can remove an
   identity column.
7. **The writer takes the full marks tuple and the census branch; the census is read back
   from the database just written.** The engine reads the source's marks through the
   accessor, so a malformed member refuses before any work, and the writer stays a
   serializer. The census describes the file it sits in (the contract's words) by counting
   that file. Options: the doc's `mark` appended to `source_raw`'s list inside the writer
   (lost: the writer would parse a sidecar member, the reader's job); `derive_row_census`
   over the Arrow working set (lost: counts a copy, not the file; no simpler).
8. **Conformant output is proven unchanged by a hash harness against a baseline captured on
   the baseline `src`.** Phase 1 captures (src untouched, proven by its demo); every later
   phase's demo compares; the sprint end compares. It covers every non-corrupt recipe (59),
   each mode's proposal on the spanning fixture, one drip per incremental mode, and the error
   class and text of every drifted config on its unmarked copy and of a misspelt column.
   Options: committed golden exports (lost: a second golden corpus maintained for a
   sprint-scoped proof; the recipe tests assert shape, not bytes); re-running each phase
   against a baseline worktree (lost: a second venv and tree per phase). *Would change the
   call:* the harness exceeding about 5 min, then drop the drips to one mode.
9. **Claim 51 compares the new notices, not every notice.** On today's code a source
   one-shot prints a `slice-only-column-omitted` notice that its drip does not (probed: the
   truncated tape carries no slice-only column), so "notices included" can only mean the
   `column-absent-from-corrupted-bundle` sequence per invocation. The dimensional windowed
   compile documents "a plan notice reaches the sink once per horizon compiled", against
   notices.md's "every driver invocation compiles exactly once": phase 5 probes first, and if
   the drip doubles, the start-horizon compile takes a discarding sink (lossless: same config,
   same column set) and the change is named for every notice code.
10. **`stream` prints each eager-pass notice once.** Probed on 10b7909: the stream CLI printed
    the outside-domain notice twice (`open_stream_playback` and `resolve_stream_render` each
    run the eager pass with the caller's sink). A pre-existing defect, small: the render pass
    gets a discarding sink. Fixed in phase 5 because claim 48 counts one notice per column.
11. **The retired-names guard scans `src` and `tests`, and not `records__actor`.** The
    brief lists `records__actor`, but it is the live `actor` type of the `history_series`
    fixture (209 test files and 72 goldens name it); the format-13 author collections were
    `membership__actor__appointments` and `membership__actor__oncall`. `examples/` still names
    `oncall` in sprint 5's ledgered corrupt recipes, so it joins the scan in sprint 5.
12. **One real-emit run, for the census.** The census adds one aggregate over `history` to the
    corrupt path when the source carries a census (security-logs does). It runs on the output
    connection under the reader's settings and is likely cheap beside the canonical sort, but
    sprint 1's bounds were measured without it. Phase 2 runs the kit's `drop_1pct` once
    through `gate --exclusive` after its claim-36 test and mutant; the kit is self-tested
    (sprint 1). *Would change the call:* control preferring to leave it to real-emit items 8
    and 9 after sprint 5.
13. **Playback inherits through shared code.** Shaped playback reaches dimensional
    validation and the stream CLI reaches the streaming eager pass through `playback/`, so
    both follow Decision 25 from this sprint on, as the doc's forward constraint requires of
    Doc 7. Playback's own selections stay Doc 7's.
14. **The Binder-error sites stay Binder errors on unmarked bundles.** Three dimensional sites
    pass a config name to SQL with no sidecar check today; the owner ruling keeps unmarked
    errors exactly as today, so the presence check runs only on marked bundles. Listed for
    control as a pre-existing gap (a friendly error would change unmarked error text).
15. **The real-emit check's synthetic evidence is `tests/test_cli_corrupted_bundle.py`**
    (CLI exit codes and exact stderr notice lines, marked and unmarked, every mode), with the
    per-mode `test_corrupted_bundle.py` files for each site. Item 11 runs the same verbs on the
    structurally broken security-logs emit; sprint 5's notice counter is self-tested against
    these bundles.
16. **The Kafka rig gains one marked case.** The resolution happens before the sink, so the
    existing rig cases already run the changed compile on unmarked emits; one marked case makes
    the rig see a stream whose after-image lacks a vanished column.
17. **The doc's claim 48 needs a hand source config.** Source's own proposal names no column
    (probe: it exports every drifted bundle today with no notice), so the source half of
    claims 48–50 uses a hand config naming the drifted columns.
18. **The drifted bundles are built by `corrupt_emit`, in a test-local module.** A real
    corrupt run is the only writer of the marker, so the exporters meet the marker the writer
    writes. `tests/exporters/_corrupted_bundles.py` keeps `tests/_support` (a shared surface)
    unchanged. The depot rename's target must not collide (probe: `prop__booking__window`
    exists).

## Pending-doc fixes (made in this plan's commit)

1. Decision 25's notice text: the message carries no `notice: ` prefix (the CLI's renderer
   adds it) and names the config site and the cause (decision 4).
2. Decision 25's type-2 row and claim 49: one version per record, declared shape kept, not
   type 1 (decision 5).
3. Decision 25's per-column-map row: dimensional has no `rename` or `descriptions` map; base
   has a `render` map too.
4. Decision 25's omitted-output row: reachable only in dimensional; election surfaces stay
   strict (decision 6).
5. Interface Contracts § Reader and Decision 23's sprint-4 row: four modes read the marker
   (base included), "four exporters".
6. Interface Contracts § Base-emit writer: `marks` and `census_branch`; the census counts the
   written database; `derive_row_census` is not a public function (decision 7).
7. Claim 51: the notices compared are the new code's (decision 9).
8. Text for the fold: notices.md's "Errors vs notices" and "Severity … table sets" rows join
   the table (a marked bundle turns a validation-time error into a notice and omits outputs).
9. Forward constraints, playback: shaped playback and the stream CLI inherit the rule now
   (decision 13).

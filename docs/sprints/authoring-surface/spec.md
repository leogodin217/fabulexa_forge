# Sprint: authoring-surface

Section 5, sprint 1 of the base-format-15 plan (`docs/sprints/section5-triage.md`
§ Work list, row 1; cut 3.75 h). Parent `base-format-15` at tag `base-format-15-32`
(98febcf).

## Purpose

Give export authors the surface sprints 2–5 write every example config with: source
tables gain an `ignore:` list, an unedited `init --mode source` proposal ships no
reference into a table it comments out, the `export-config` skill teaches format 15,
and the repo stops showing format-13 leftovers (the `examples/*/bundle` folders, the
recipe named for sub-types).

An author drops two columns from a 64-column source table by writing
`ignore: [prop__a, prop__b]` instead of listing the other 62; an author who runs
`init --mode source` on nhs or ride-sharing gets a proposal whose unedited export
carries no `capacity__queue` id into the commented-out queue table, with a comment
saying which line to delete when they uncomment that table.

## Scope

**Capabilities touched:**
- Source exporter: per-table column selection gains `ignore:` (state and junction
  tables); `init --mode source` writes it for references into commented-out kinds
  (table and event-log source). Closes vault finding
  `an-unedited-source-init-proposal-keeps-a-reference-column-into-a-table-it-comments-out`.
- Recipes: a new `source/source-ignore` recipe; `dim-type1-subtype-split` renamed
  `dim-type1-filter-split`; index wording.
- Authoring skills: `export-config` rewritten for format 15; `corrupt-config` swept.
- Repo hygiene: the tracked format-9 `examples/*/bundle` folders deleted; the
  `zero_rows.py` docstring and the dead `.gitignore` entry.

**Not included:** every example config rewrite (sprints 2–5); the dataset pack and
manifest (sprint 5); base `exclude.tables`' silent acceptance of unknown names (open
vault finding `a-base-export-s-exclude-tables-accepts-a-table-name-the-bundle-does-not-have-silently`,
not this sprint's surface); source init proposing engine kinds active (Doc 3's
recorded design; the triage filed it for the vault).

## Breaking Changes

None to the config grammar: `ignore:` is a new optional field; absent, every table
renders exactly as before. Two author-visible changes:

- `init --mode source` output changes on any emit where a type references only kinds
  the proposal comments out (nhs, ride-sharing, the bed world, the spanning fixture):
  an `ignore:` line (and its comment) on that type's table and on its `versions`
  source. The unedited proposal's export loses that one column and that one
  `changes` key.
- The recipe folder `examples/recipes/dim-type1-subtype-split/` moves to
  `examples/recipes/dim-type1-filter-split/`.

## Success Criteria

- [ ] `ignore:` on a source `tables` entry removes exactly the named columns from the
      table's default projection, on state and junction tables.
- [ ] An unknown, opt-in-only, identity, mechanism or `slice_only` name in `ignore:`
      is refused at plan time; `columns` with `ignore` is refused at load.
- [ ] On a marked (corrupted) bundle an `ignore:` name the table lacks is a
      `column-absent-from-corrupted-bundle` notice, exit 0.
- [ ] An unedited source `init` proposal exports with no column and no `changes` key
      referencing a kind it ships no table for: on the spanning fixture (test), and
      on nhs and ride-sharing at composite 5f64ab82 (one real run each).
- [ ] `source/source-ignore` recipe passes; `dim-type1-filter-split` passes under its
      new name.
- [ ] A fresh agent given only the rewritten `export-config` skill writes a
      ride-sharing dimensional config that exports, passes all five QA gates, and
      names nothing with engine vocabulary; every gap it reports is fixed in the
      skill.
- [ ] `git ls-files examples` lists nothing outside `examples/recipes/`.
- [ ] Sprint-end `~/.claude/handoffs/control2/gate make check` green as the ledger
      says (5 ledgered entries unchanged).

## Design: `ignore:` on source tables

The design lives here (no pending doc; the triage's § Design doc or not). The
canonical docs change in this sprint (phase 1): `docs/architecture/source.md`,
`docs/CAPABILITIES.md` (the source declared-table row), `docs/recipes/README.md`.

**Grammar.** `SourceTableDecl.ignore: tuple[str, ...] | None`. Entries are **source
column names**, the vocabulary of the same table's `columns`, `rename`, `where`,
`descriptions` and `render` (`prop__<p>`, `ref_kind__<p>`, `presentation_id`,
`created_sim_time`, `deactivated_at`, `elem__<f>`, `member__<f>__id`, ...). Parse time
(`table_shape`): present-but-empty or duplicate entries refused; `columns` and
`ignore` together refused (they state one set two ways, and events sources already
refuse `only` with `ignore`).

**Semantics.** Absent: the table's default projection, unchanged. Present: the default
projection less the named columns, in default order. `ignore` never adds a column. A
`rename`, `descriptions` or `render` key naming an ignored column fails as it does for a
column outside `columns` ("not among this table's projected columns"). `where` is
independent of projection, as with `columns`.

**Validation (plan time), per entry, state table** — the checks `columns` entries
already pass (`_check_state_column_name`, `allow_identity=False`):

| Entry | Result |
|---|---|
| Not a column of the kind's records table | `SourceColumnUnresolved` `"table '<t>': '<e>' not a column of its source"` |
| `fork_path`, `ref_index__*`, `record_index` not elected | `SourceColumnNotAddressable` |
| The elected identity surface | `SourceColumnNotAddressable` (identity is election-governed) |
| `record_id` under another election | `SourceColumnUnresolved` (not rendered) |
| A `slice_only` column or its `ref_kind__` | `SourceSliceOnlyRead` |
| A real, addressable column outside the default projection (`origin`, `origin_number`) | `SourceColumnUnresolved` `"table '<t>': '<e>' is not among this table's default columns; ignore removes default columns"` |

**Junction table:** `_check_junction_column_name` with `allow_owner=False` (unknown →
`SourceColumnUnresolved`; `fork_path` and the owner column `record_id` →
`SourceColumnNotAddressable`). Every other junction column is in the default set.

**Marked bundle:** `ignore` names pass through `BundleTableSites.drop_names(decl.ignore,
"ignore", OMITTED_FROM_OUTPUT)` before validation, like `columns`: an absent name is
one `column-absent-from-corrupted-bundle` notice, result "omitted from the output".

**Fingerprint:** `ignore` is not excluded from the drip fingerprint (it reshapes), so
the existing `model_dump` picks it up with no change.

**`init --mode source` rule.** Shipped kinds = the kinds the proposal gives an active
state table (today: every type). For each type `T` and each records column
`prop__<p>` of `T` that carries a reference (`references` or `references_kinds`), is
not `slice_only`, and whose every target kind is not shipped:

- `T`'s active state table carries `ignore:` listing `prop__<p>`, plus `ref_kind__<p>`
  for an any-kind reference, in sidecar column order across all such properties;
- `T`'s `versions` source, when active, carries `ignore:` listing bare `<p>`;
- each `ignore:` line is preceded, per property, by one comment line naming the
  property, its target kind(s), that their table is proposed commented out, and that
  the entry is deleted when that table is uncommented.

A reference with at least one shipped target is kept (the documented restricted
extract, § Boundaries). Commented-out entries get no `ignore:`. No `columns`, no
`where`, still. Example (nhs):

```yaml
    - name: consultant
      kind: consultant
      # capacity__queue references engine__queue, whose table is proposed commented out below; delete this entry if you uncomment it
      ignore: [prop__capacity__queue]
...
    sources:
      - kind: consultant
        # capacity__queue references engine__queue, whose table is proposed commented out above; delete this entry if you uncomment it
        ignore: [capacity__queue]
```

The exact comment wording is the implementer's within those four facts; the
`source.md` init table states the rule and the known-limitation paragraph is replaced
by it.

## Contracts

### `config/models.py`

```python
class SourceTableDecl(StrictBaseModel):
    ...
    columns: tuple[str, ...] | None = None
    """Source-column selection; absent = full classified projection. Mutually
    exclusive with `ignore`."""
    ignore: tuple[str, ...] | None = None
    """Source-column exclusion: source column names (the `columns` / `rename`
    vocabulary) removed from the table's default projection, default order
    kept. Mutually exclusive with `columns`. Absent = the default projection.
    Names resolved at plan time (unknown, opt-in-only, identity, mechanism
    and slice_only names refused)."""

    @model_validator(mode="after")
    def table_shape(self) -> Self:
        """... (existing) ...

        Raises:
            ValueError: (existing cases); `ignore` is present-but-empty or
                carries a duplicate entry; both `columns` and `ignore` are set.
        """
```

### `exporters/source/plan.py`

```python
def _apply_state_table_ignore_decl(
    columns: tuple[tuple[str, str], ...],
    candidate: tuple[tuple[str, str, bool], ...],
    decl_ignore: "tuple[str, ...] | None",
    identity_surface: "KeySurface",
    sidecar: "Sidecar",
    kind: str,
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Remove a state table's `ignore` names from its resolved projection.

    Runs after `_apply_state_table_columns_decl` (the two fields are exclusive
    at parse time, so at most one narrows). Absent `ignore`, `columns` is
    returned unchanged.

    Args:
        columns: The (source, output) pairs after `columns` selection.
        candidate: The table's projectable (source, output, in the default
            set) triples, for the default-membership check.
        decl_ignore: The `tables[].ignore` entry (marked-bundle absent names
            already dropped), or None.
        identity_surface: The table's gated elected identity surface.
        sidecar: The open emit's sidecar.
        kind: The table's record kind.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the kind's records table.

    Returns:
        `columns` less every pair whose source is named, order kept.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable,
            SourceSliceOnlyRead: Propagated from `_check_state_column_name`
            (`allow_identity=False`).
        SourceColumnUnresolved: A real, addressable name outside the default
            projection ("not among this table's default columns; ignore
            removes default columns").
    """


def _apply_junction_ignore_decl(
    columns: tuple[tuple[str, str], ...],
    decl_ignore: "tuple[str, ...] | None",
    table_name: str,
    all_source_columns: frozenset[str],
) -> tuple[tuple[str, str], ...]:
    """Remove a junction table's `ignore` names from its resolved projection.

    Args:
        columns: The (source, output) pairs after `columns` selection.
        decl_ignore: The `tables[].ignore` entry (marked-bundle absent names
            already dropped), or None.
        table_name: The table's output name, for errors.
        all_source_columns: Every real column name of the membership table.

    Returns:
        `columns` less every pair whose source is named, order kept.

    Raises:
        SourceColumnUnresolved, SourceColumnNotAddressable: Propagated from
            `_check_junction_column_name` (`allow_owner=False`).
    """
```

`_build_state_table_plan` and `_build_junction_table_plan` call these right after the
`columns` step, passing `bundle_table.drop_names(decl.ignore, "ignore",
OMITTED_FROM_OUTPUT)`. Their docstrings' Raises sections name the new cases. Edge
surfaces, keys, provenance and descriptions already derive from the resolved columns,
so an ignored reference loses its edge with no further change.

### `exporters/source/init.py`

```python
@dataclass(frozen=True)
class _UnshippedReference:
    """A type's reference property whose every target kind the proposal ships no
    active table for."""

    property: str
    """The bare property name `<p>` (the events-source `ignore` entry)."""
    columns: tuple[str, ...]
    """The state-table `ignore` entries: `prop__<p>`, then `ref_kind__<p>` for an
    any-kind reference."""
    targets: tuple[str, ...]
    """The target kinds, sidecar order, for the comment."""


def _unshipped_references(
    sidecar: Sidecar, type_name: str, shipped: frozenset[str]
) -> tuple[_UnshippedReference, ...]:
    """A type's non-slice_only reference properties whose every target kind is
    outside `shipped`, sidecar column order.

    Args:
        sidecar: The open emit's sidecar.
        type_name: A type with an active state stub.
        shipped: The kinds the proposal gives an active state table.

    Returns:
        One entry per such property; empty when there is none.

    Raises:
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
    """
```

`_type_stub` and `_events_block` take the type's `_UnshippedReference` tuple and write
the comment and `ignore:` lines (rule above). `generate_source_init_config`'s docstring
and the module docstring state the rule. The `slice-only-column-omitted` notices are
unchanged.

### Demo / real-emit check (phase 1)

`docs/sprints/authoring-surface/demos/phase_1_ignore_closure.py [--emit DIR]`:

- Without `--emit`: writes the spanning fixture to a temp dir.
- Runs `fabulexa-forge init <emit> <yaml> --mode source` and `export … --fmt duckdb`
  through the CLI, then the **closure check**: for each active state table of the
  proposal (kind `T`, unrenamed), every `prop__<p>` of `T` whose every target kind has
  no active table must have no output column `<p>` (nor `<p>_kind`); for each
  `versions` row whose `item_type` is `T`, `changes` must carry no key `<p>`. It reads
  only the export, `base.json` (through `open_emit`) and the proposal YAML.
- **Mutant direction:** the same proposal with every `ignore:` line removed is
  exported and checked; the check must report at least one violation (on the
  fixture, `courier.capacity__queue`), else the demo exits 1.
- Prints the proposal's `ignore:` lines, the violation count each direction, and exits
  0 only when the proposal has 0 and the mutant ≥ 1.
- With `--emit DIR` (read-only; outputs to a temp dir): the same on a real emit.
- Every subprocess under `timeout 300`.

## Phases

### Phase 1: `ignore:` on source tables, and `init` writes it

**Delivers:** the grammar field, its plan-time resolution on state and junction tables,
the init rule, the `source/source-ignore` recipe, the closure demo, and the canonical
docs (source.md, CAPABILITIES row, recipes index row).
**Demo:** `phase_1_ignore_closure.py` on the spanning fixture: the unedited proposal
has 0 edges into unshipped kinds; the ignore-stripped mutant has ≥ 1.
**Contracts:** `SourceTableDecl.ignore` + `table_shape`; `_apply_state_table_ignore_decl`;
`_apply_junction_ignore_decl`; `_UnshippedReference`; `_unshipped_references`.
**Steps:** `source → author (4 test files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/init.py` |
| Create | `examples/recipes/source/source-ignore/config.yaml` |
| Create | `examples/recipes/source/source-ignore/expect.yaml` |
| Create | `docs/sprints/authoring-surface/demos/phase_1_ignore_closure.py` |
| Modify | `tests/config/test_source_config.py` |
| Create | `tests/exporters/source/test_ignore_plan.py` |
| Modify | `tests/exporters/source/test_init.py` |
| Modify | `tests/exporters/source/test_corrupted_bundle.py` |

**Docs in this phase (brief's ruling: no pending doc; canonical docs land with the
code):** `docs/architecture/source.md` (Validation Rules: `table_shape`,
`SourceColumnUnresolved`, `SourceColumnNotAddressable`, `SourceSliceOnlyRead`,
`column-absent-from-corrupted-bundle` rows name table `ignore`; the column-selection
semantics; the init contract table gains the reference rule; the "Known limitation"
paragraph replaced by it; a Rationale entry for `ignore` recording decisions 1–4),
`docs/CAPABILITIES.md` (the source declared-table row: "`columns` or `ignore` /
`rename`"; the init row if it lists what init proposes), `docs/recipes/README.md` (the
`source/source-ignore` row).

**Recipe `source/source-ignore`** (bed world): a `bed` state table with
`ignore: [prop__capacity__queue]` and no queue table, the exact case `init` writes;
its header says what absent / `columns` / `ignore` each teach (absent: the default
projection; `columns`: a narrow table enumerated; `ignore`: a few columns dropped)
and that `ignore` names are source column names. `expect.yaml` states the exact
column set, hand-traced from the fixture.

**Tests** (deciding test per claim; names are the contract):

`tests/config/test_source_config.py`
- `test_table_ignore_parses` — a `tables` entry with `ignore: [prop__a]` loads; the
  field holds the tuple.
- `test_table_ignore_empty_refused` — `ignore: []` → `ValueError` naming
  `SourceTableDecl.ignore`.
- `test_table_ignore_duplicate_refused` — `ignore: [prop__a, prop__a]` refused.
- `test_table_columns_and_ignore_together_refused` — both set → refused, message names
  both fields.

`tests/exporters/source/test_ignore_plan.py` (new; synthetic emits from
`tests/_support/sidecar_builder.py` / the spanning fixture)
- `test_state_ignore_removes_named_columns_keeps_order` — `ignore: [prop__x,
  deactivated_at]` → the plan's columns are the default pairs less those two, default
  order.
- `test_state_ignore_reference_loses_its_edge` — ignoring `prop__capacity__queue` on
  `courier` removes it from `edge_surfaces`.
- `test_state_ignore_any_kind_pair` — naming `prop__p` and `ref_kind__p` removes both
  output columns (`p`, `p_kind`); naming only `prop__p` leaves `p_kind` (as `columns`
  would).
- `test_state_ignore_unknown_name_refused` — `SourceColumnUnresolved`, message names
  the table and entry.
- `test_state_ignore_opt_in_column_refused` — `ignore: [origin]` →
  `SourceColumnUnresolved` "not among this table's default columns".
- `test_state_ignore_identity_surface_refused` — the elected surface →
  `SourceColumnNotAddressable`.
- `test_state_ignore_mechanism_column_refused` — `fork_path` →
  `SourceColumnNotAddressable`.
- `test_state_ignore_slice_only_refused` — `SourceSliceOnlyRead`.
- `test_rename_key_on_ignored_column_refused` — `rename` keyed on an ignored column →
  `SourceColumnUnresolved` "not among this table's projected columns".
- `test_junction_ignore_removes_named_columns` — `ignore: [join_index]` on a junction
  drops `join_index` only.
- `test_junction_ignore_owner_column_refused` — `ignore: [record_id]` →
  `SourceColumnNotAddressable`.
- `test_ignore_export_matches_unignored_less_the_column` — spanning fixture, full
  export with and without `ignore: [prop__capacity__queue]` on `courier`: every other
  table byte-identical; `courier` identical but for the missing column.

`tests/exporters/source/test_corrupted_bundle.py`
- `test_marked_bundle_ignore_absent_name_notice` — a marked bundle lacking the named
  column: one `column-absent-from-corrupted-bundle` notice, site `table '<t>'
  (ignore)`, result "omitted from the output"; exit path continues.
- `test_unmarked_bundle_ignore_absent_name_refused` — the same name on an unmarked
  bundle → `SourceColumnUnresolved`.

`tests/exporters/source/test_init.py`
- `test_reference_into_commented_kind_gets_table_ignore` — spanning: the `courier`
  stub carries `ignore: [prop__capacity__queue]` preceded by a comment naming
  `capacity__queue` and `engine__queue`.
- `test_reference_into_commented_kind_gets_events_ignore` — spanning: the active
  `- kind: courier` source carries `ignore: [capacity__queue]`.
- `test_reference_into_shipped_type_kept` — `order` (`customer`, `courier`) and
  `parcel` (`shipment`) carry no `ignore:`.
- `test_any_kind_reference_into_commented_kinds_ignores_pair` — builder emit: an
  any-kind reference over two engine kinds → table `ignore` lists `prop__p,
  ref_kind__p`; events `ignore` lists `p`.
- `test_any_kind_reference_with_a_shipped_target_kept` — builder emit: targets one type
  and one engine kind → no `ignore:`.
- `test_slice_only_reference_not_named` — builder emit: a `slice_only` reference into
  an engine kind → no `ignore:` entry (and its existing notice).
- `test_unedited_proposal_ships_no_edge_into_an_unshipped_kind` — spanning: export the
  unedited proposal; no state table has an output column for a reference whose
  targets are all unshipped, and no `versions.changes` carries such a key. **This is
  the finding's deciding test on the fixture.** Mutant: with the init rule disabled
  (copy of `init.py`, never the tracked file, or restored and proven with `cmp`) this
  test fails.
- Existing tests whose exact-line expectations change (e.g.
  `test_versions_stub_active_for_tracked_types_rest_commented`) are updated to the new
  proposal with their intent kept; `test_never_proposes_where_or_columns` and
  `test_unedited_proposal_exports_clean` stay as they are and pass.

Recipe: `tests/recipes/test_source_recipes.py` discovers `source/source-ignore`.

**Gate (phase 1):**
1. Area suites, shuffled (never `-p no:randomly`):
   `uv run pytest tests/config tests/exporters/source tests/recipes tests/datasets tests/test_cli_init.py tests/test_version_literal_hygiene.py`
   — about 2.6 min (config + source 1.1 min measured on 98febcf; recipes + datasets
   1.4 min per the triage).
2. `models.py` is a shared surface: the full
   `~/.claude/handoffs/control2/gate make check` (about 25 min; status file rewritten
   before it starts) on the phase's committed tree.
3. Real-emit check, after 1–2 pass and the demo has passed on the fixture (its
   mutant killed): once per world, one at a time,
   `~/.claude/handoffs/control2/gate --exclusive /usr/bin/time -v timeout 300 uv run python docs/sprints/authoring-surface/demos/phase_1_ignore_closure.py --emit ~/.cache/forge-control/emits/5f64ab82/<world>/bundle`
   for `nhs` and `ride-sharing`. Record: the proposal's `ignore:` lines, violations
   0 / mutant ≥ 1, peak RSS GiB with `cat /sys/kernel/mm/transparent_hugepage/enabled`.
   The triage measured these exports at 1.36 GiB (nhs) and 0.20 GiB (ride-sharing).
   Not repeated.

### Phase 2: The authoring surface — skills, recipe name, dead folders

**Delivers:** the `export-config` skill rewritten for format 15 and tested by a blind
author; the `corrupt-config` sweep; the recipe rename; the `examples/*/bundle`
deletion; the `zero_rows.py` docstring and `.gitignore` fixes.
**Demo:** `phase_2_authoring_surface.py`: (a) `git ls-files examples` lists only
`examples/recipes/**`; (b) runs `dim-type1-filter-split` and `source/source-ignore`
against the recipe fixture and prints their tables; (c) scans both skills for
format-13 vocabulary (`record_roles`, `sub_type_columns`, `sub_type`, `sub-type`,
`journey_instance`, `tick_decision`, and `actor` / `entity` used as kind names) and
fails on a hit; (d) checks every recipe path the export-config skill names exists and
every model class it names is an attribute of `fabulexa_forge.config.models`; (e)
proves (c) and (d) bite by running them on a two-line string carrying one bad token
and one missing recipe path.
**Steps:** `source (skill rewrite + cleanups + demo) → author (blind skill test) →
source (fold the blind test's gaps into the skill)`

**Files:**
| Action | File |
|--------|------|
| Modify | `.claude/skills/export-config/SKILL.md` |
| Modify | `.claude/skills/corrupt-config/SKILL.md` |
| Rename | `examples/recipes/dim-type1-subtype-split/` → `examples/recipes/dim-type1-filter-split/` (`git mv`; header reworded) |
| Modify | `examples/recipes/source/source-domain-vocabulary/config.yaml` (header: "discriminator values", not "sub-type discriminator values") |
| Modify | `docs/recipes/README.md` (the renamed row, worded as a records-grain `filter` on a discriminator property) |
| Delete | `examples/{nhs,parent-child,retail,ride-sharing,ride-sharing-marketplace,saas,security-logs,shipping}/bundle` — eight `git rm -r` of literal paths |
| Modify | `tools/qa/zero_rows.py` (docstring line 9: "a type with no live records") |
| Modify | `.gitignore` (drop the `docs/examples/*/published/run.duckdb` entry and its three comment lines) |
| Create | `docs/sprints/authoring-surface/demos/phase_2_authoring_surface.py` |
| Create | `docs/sprints/authoring-surface/skill-test/` (the blind test's config, `expected-empty.yaml` if written, gate matrix and report) |

**The skill rewrite (step 1).** Rewrite, do not patch: the skill's lessons stay (domain
before grammar, profile after exit 0, decision logs re-derived, Principle #7), the
format-13 model goes. It must teach, from format 15's own surfaces:
- **What an emit is made of:** declared types (each its own `records__<type>`, named by
  the scenario: what was a sub-type is a type), engine kinds (`engine__decision`,
  `engine__queue`, `engine__pairing`, booking machinery; their `machinery` and
  `description`), collections (membership tables, located by `(kind, property)`), the
  `lifecycles` registry, and `role` on types and engine kinds as the simulation's hint,
  not a verdict. The atlas sections (Flow, Types, Capacity, Lifecycles, Influences,
  Streams, Events).
- **Naming:** type names are scenario nouns but not automatically warehouse names
  (`dim_patient`, `fact_trip`); an engine-kind name never names an output; keys are
  domain-named and a fact's FK carries its target key's name.
- **Reconnaissance scripts** that run on a format-15 `base.json`: types / engine kinds /
  lifecycles with roles and descriptions; per-type `prop__` columns with type,
  `temporal_class`, `references` / `references_kinds`, `required` / `immutable` /
  bounds / `unit` / `description`; `row_census` (`table_rows`, `history_series`) and
  the DuckDB fallback. Each script is run on a 5f64ab82 emit by the implementer before
  it goes in.
- **Decision rules re-founded:** splitting one type by a discriminator property is a
  records-grain `filter` (dimensional) / `where` (source, streaming) — the
  `dim-type1-filter-split` recipe; a lifecycle's timeline is a fact (decisions /
  state history), judged by versions per record from the census; an empty engine kind
  or collection is a world fact for `expected-empty.yaml`, not a reason to exclude.
- **Per mode:** source — `name` is the naming surface, `columns` vs `ignore` (what each
  says), init comments out engine kinds and writes `ignore:` for references into them
  (delete the entry when uncommenting the target); base — `exclude` is a list of kind
  names, exclude nothing by default, and check every `exclude.tables` name exists (it
  is not refused today); streaming — streams over kinds and memberships with `where`,
  `only` / `ignore`, no sub-type selector.
- **Recipes:** the bed world index (`docs/recipes/README.md`) as the copy-adapt source;
  the recipe-fixture build command (verified to run).
- **Publishing an example:** the five QA gates (`tools/qa/run_gates.sh`, `--dataset`
  for a config outside `docs/examples/`), `expected-empty.yaml`, and the 4 GiB peak at
  the default four DuckDB threads, measured with `/usr/bin/time -v`.
- The frontmatter `description` drops "sub-type partition".
- Each example is a YAML fragment that loads (the implementer checks each against the
  model or a recipe); for each, ask what an author copying it learns.

**The blind skill test (step 2).** A fresh agent with no sprint context. Its prompt
gives: the skill path, the emit `~/.cache/forge-control/emits/5f64ab82/ride-sharing/bundle`
(read only), an output dir under `docs/sprints/authoring-surface/skill-test/`, and the
goal: "a dimensional warehouse an analyst could query for trip volumes, wait to match,
driver utilisation and rider behaviour". It may use what the skill directs it to
(recipes, `init`, the atlas and sidecar, cclsp on models, the CLI). It must not open
`docs/examples/ride-sharing/`, `docs/sprints/`, or the triage. Every export and gate
run on the emit goes through `~/.claude/handoffs/control2/gate --exclusive` (one at a
time; the triage measured ride-sharing dimensional at 0.16 GiB). It ends with:
`config.yaml`, the `run_gates.sh --dataset` matrix (5/5 PASS, with its
`expected-empty.yaml` when it writes one), and `report.md`: each place the skill was
wrong, silent or misleading, with the line it was reading. Pass bar (judged in the
phase review): export exit 0; 5/5 gates; no output table or column named with
engine-kind or base-layer vocabulary (`engine__*`, `record_id`, a bare `id`,
`actor`, `entity`); every fact FK named for the key it targets; every count in its
header traced to a query it ran.

**Step 3** folds each gap in `report.md` into the skill (or records why not), and
re-runs the demo. The blind test is not repeated.

**Corrupt-config sweep.** The triage counted one stale line; this planner did not pin
it from the text. Sweep the skill against format 15 (the contract and the bed world)
and fix every line that names a format-13 surface; report each change, or "none found".

**Gate (phase 2):** shuffled area suites
`uv run pytest tests/recipes tests/datasets tests/qa tests/test_version_literal_hygiene.py`
(about 2 min; `tests/qa` because `zero_rows.py` changes). No `src/` change, so no
`make check` here. The blind test's real-emit runs are its evidence (above).

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` once, on the final committed
tree: the ledger check and the acceptance gate. Expected: green but the five ledgered
entries (4 recipes demo-preset skips, 1 datasets xfail) unchanged. Record for TRIAL.md
the phase-gate minutes and anything this caught that a phase gate missed.

## Gates and agent rules (RULES v2, binding on every agent this sprint runs)

- Area suites run in shuffled order; never pass `-p no:randomly`, not even while
  debugging.
- Single tests and one-off scripts run under `timeout 300`; a longer bound needs its
  reason in the status file (`~/.claude/handoffs/forge-control/status/<session>.md`)
  before the run starts. A timeout is a failure to diagnose.
- A background gate reports pytest's or make's own exit code, never a trailing
  `tee`'s; read pytest's summary line before any commit.
- `make check` and a full pytest go through `~/.claude/handoffs/control2/gate`; every
  real-emit run and peak measurement through `~/.claude/handoffs/control2/gate
  --exclusive`, one at a time. Never `flock` the lock files. Area suites, pre-commit
  and targeted pytest need no gate.
- Phase reviews list every file of the diff they read and cite each claim's deciding
  test by file and line. Source files are read in full; a test file over about 500
  lines may be read as its diff hunks plus every function they touch, and the review
  says so. An approval without both is re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and
  proves it with `cmp`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command;
  never a command substitution, a path read from a file, or chained after another
  command. Deleting `examples/*/bundle` is `git rm -r` of each literal path.
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION` (`test_version_literal_hygiene` refuses it).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Real emits under `~/.cache/forge-control/emits/5f64ab82/` are read only; outputs go
  to a temp dir or the sprint's `skill-test/` folder.
- Do not push, merge or tag. Never touch `~/projects/fabulexa_composite` or
  `~/projects/leos_claude_starter`.

## Decisions

1. **`ignore:` names are source column names, and exclude `columns`.** Options: source
   column names (chosen); bare property names like events sources' `ignore`; allowing
   `columns` and `ignore` together. Bare names cannot name the structural columns an
   author drops most (`deactivated_at`, `presentation_id`, `ref_kind__<p>`, a
   junction's `join_index`) and would make one table declaration speak two
   vocabularies, since `columns`, `rename`, `where`, `descriptions` and `render` all use
   source names. Together, the two fields state one set two ways and invite a
   contradiction; events sources already refuse `only` with `ignore`. What would change
   the call: a move of every table key to bare names.
2. **An unknown name in `ignore:` is refused** (`SourceColumnUnresolved`, plan time),
   matching `columns` and events sources' `ignore`; base `exclude.tables`' silent
   acceptance is the open finding's bug, not a model. It teaches that every name an
   author writes is checked against this emit, so a misspelt or stale name (a format-13
   column on a format-15 emit) fails before a row is written, instead of shipping the
   column it meant to drop. A real column outside the default projection (`origin`,
   `origin_number`) is refused too: an entry that changes nothing would teach the
   author it did something. On a marked bundle the existing notice posture applies.
   What would change the call: a ruling that config name lists be lenient for
   cross-world portability.
3. **`ignore:` applies to junction tables too.** It is one field on the one
   declaration model with the same rules `columns` already has there; state-only would
   need an extra validator and an asymmetry `columns` does not have. What would change
   it: none foreseen.
4. **Init writes `ignore:` on the event-log source as well as the state table.** On
   the fixture, nhs and ride-sharing the reference (`capacity__queue`) is `tracked`, so
   the unedited `versions` log's `changes` carries the same id into the same unshipped
   table; ignoring only the table column leaves the finding half-open. The events entry
   uses the events vocabulary (`capacity__queue`), and the two adjacent lines show the
   author the difference. This is within ruling 4's purpose (no proposal keeps a
   reference into a table it comments out); it adds one line per affected world beyond
   the ruling's literal text, so it is listed under Visible. Rejected: table only (half
   the edge stays); `columns:` lists (ruling); proposing `engine__queue` active (Doc 3's
   design). Mixed-target references stay (some edges land; § Boundaries' restricted
   extract). What would change it: control reading ruling 4 as table-only.
5. **`exporters/source/plan.py` changes too.** The brief lists models, init and
   source.md; the field has no effect without its plan-time resolution, which is where
   `columns` resolves. Not a scope change.
6. **A `source/source-ignore` recipe.** Recipes are the primary author-facing doc and
   the skill's copy-adapt source; the bed world has the init case (`bed` →
   `engine__queue`), so the recipe teaches exactly what `init` writes.
7. **Docs land in phase 1**, not in a post-archival commit: the brief rules there is
   no pending doc and the canonical docs change in this sprint.
8. **The closure check reads output** (the export, `base.json`, the proposal) by the
   unedited proposal's default names, since the manifest carries no source-column
   lineage and the claim is about unedited proposals. Synthetic first with the
   stripped-`ignore` mutant killed in the demo, then one real run per world.
9. **The skill is tested blind on ride-sharing, dimensional.** Options: ride-sharing
   (chosen: small, 0.16 GiB, so the blind author's run-iterate loop is minutes; it has a
   lifecycle fact, a capacity type referencing `engine__queue`, queue waiters and
   decisions); retail (a stronger grain trap, but two to three times the iteration
   time); saas-billing (sprint 2 writes it next, 8 types, 1.2 GiB); security-logs
   (already has format-15 configs the author could copy, which would test the configs,
   not the skill). Dimensional because it is the skill's core and the hardest mode.
   The test config stays in the sprint folder as evidence; sprint 4 writes the
   published ride-sharing config from scratch. What would change it: a blind run
   finishing so fast it tests nothing, then retail.
10. **Two phases.** The `src/` change first, because the skill teaches `ignore:`. The
    small cleanups ride with the skill rewrite: the skill names the renamed recipe, and
    the cleanups alone have no demo.
11. **Emits are read from the cache path**, not copied into the worktree's
    `docs/examples/<w>/bundle`: no config in this sprint needs that layout.
12. **Old sprint folders keep the recipe's old name** (`fold-bed-world-recipes`,
    `structural-breaks-downstream` demo baselines): history, read by no test or tool.

## What Doesn't Change

- `SourceEventSourceDecl.only` / `ignore` and their resolution: untouched; init only
  writes an `ignore:` the grammar already has.
- `columns`, `rename`, `where`, `descriptions`, `render` resolution: untouched except
  the call order gains the ignore step after `columns`.
- Source init's design: engine kinds and junctions stay commented; no `columns` or
  `where` is proposed; names, keys block, origin comments, the `versions` stub rule.
- Dimensional and streaming `init`: no change (streaming keeps engine kinds active).
- Base `exclude` and its silent unknown-name acceptance (open finding, not this sprint).
- The reader, the fixture builder, `exporters/_shared`, the folds, `notices.py` (its
  existing `drop_names` and `OMITTED_FROM_OUTPUT` serve `ignore` as they are).
- The incremental fingerprint (`ignore` participates through the existing dump).
- `docs/examples/**` configs (sprints 2–5), `tests/port_ledger.yaml` (5 entries).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/config/models.py` | `SourceTableDecl.ignore`; `table_shape` refuses empty / duplicate / with `columns` |
| `src/fabulexa_forge/exporters/source/plan.py` | `_apply_state_table_ignore_decl`, `_apply_junction_ignore_decl`, called after `columns`; marked-bundle drop |
| `src/fabulexa_forge/exporters/source/init.py` | `_UnshippedReference`, `_unshipped_references`; table and events `ignore:` with comments |
| `examples/recipes/source/source-ignore/{config,expect}.yaml` | New recipe |
| `tests/config/test_source_config.py` | Parse-time tests |
| `tests/exporters/source/test_ignore_plan.py` | New: plan and export tests |
| `tests/exporters/source/test_init.py` | Init rule tests; closure test; exact-line updates |
| `tests/exporters/source/test_corrupted_bundle.py` | Marked / unmarked bundle tests |
| `docs/sprints/authoring-surface/demos/phase_1_ignore_closure.py` | Closure demo and real-emit check |
| `.claude/skills/export-config/SKILL.md` | Rewritten for format 15 |
| `.claude/skills/corrupt-config/SKILL.md` | Format-13 sweep |
| `examples/recipes/dim-type1-filter-split/` | Renamed from `dim-type1-subtype-split`; header |
| `examples/recipes/source/source-domain-vocabulary/config.yaml` | Header wording |
| `docs/recipes/README.md` | Renamed row; new `source-ignore` row |
| `examples/<8 worlds>/bundle` | Deleted |
| `tools/qa/zero_rows.py` | Docstring |
| `.gitignore` | Dead entry removed |
| `docs/sprints/authoring-surface/demos/phase_2_authoring_surface.py` | Phase 2 demo |
| `docs/sprints/authoring-surface/skill-test/` | Blind test evidence |

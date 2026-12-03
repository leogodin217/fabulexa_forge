# Sprint: source-columns-and-selection

Sprint 3 of Doc 3's cut (`docs/sprints/source-and-base-over-declared-types-cut.md`).
Design: `docs/architecture/pending/source-and-base-over-declared-types.md` ("the doc");
this spec cites its sections and claims by number and does not restate its prose.

## Purpose

Source exports what a format-15 emit carries, faithfully: every referencing column
renders over its declared targets, an any-kind reference is the pair `<p>` /
`<p>_kind`, `origin` / `origin_number` / `join_index` present as the doc settles, `where`
selects on any creation-constant source column (`origin` included) with every element
checked against its declared domain, the event log carries any-kind pairs and drops
`[null, null]` entries, and `updated_at` is the recorded trail. An author writes
`tables: [{name: hosts, kind: host, where: {origin: listed}, columns: [origin, prop__name]}]`
and gets exactly the listed hosts, with an export whose drained warehouse equals the
one-shot export.

## Scope

**Capabilities touched:**
- reader: the membership locator (`Sidecar.membership_table(s)`,
  `membership_reference_fields`); dimensional delegates to it
- shared exporter layer: `declared_domain` moved from dimensional to
  `selection_spine.py`; `check_where_values_declared` reads it; the rendered-type rule
  shared in `election.py` (base and source); the population check over the kind
  registries
- source exporter: referencing columns over declared targets; the contract-added
  columns (`origin`, `origin_number`, `<p>`/`<p>_kind`, `join_index`, junction order);
  `where` on source column names on every unit, with the widened domain notice; the
  event log's any-kind pairs and null-entry drops; `updated_at` as the recorded trail;
  `SourceHistoryTrackedRequired` deleted
- test infrastructure: S3's five ledgered files rebuilt on the builder
  (`test_plan` 71, `test_where_plan` 30, `test_renders` 33, `test_events_render` 27,
  `test_provenance` 16)

**Not included (sprint 4):** `elected_key_counts` and the `elected-key-duplicate`
notice (claims 43–51); Decision 33's identity lookups and state-table identity from its
own row (52, 53); `init --mode source` (70–74), including moving `init.py` onto the
locator; determinism of source (75); the five QA gates on a source export (79); the
`source` ledger area's S4 files and the source CLI cases.

## Breaking Changes

- `SourceEdgeSurface` gains `kind_column`; a junction member's `per_kind_surfaces` are
  its declared targets, not every kind with a table, and its `rendered_type` follows
  the rendered-type rule (a one-kind `record_index` member is `BIGINT`, no longer a
  forced `VARCHAR`).
- `where` keys on events sources and membership units take source column names
  (`prop__<p>`, `origin`, …); a bare key raises `SourceWhereColumnUnresolved`
  (Decision 9). `SourceWhereColumnUnresolved`'s message changes to the doc's wording.
- Junctions gain `join_index` (`BIGINT`, default set) and order by
  `(record_id, join_index)` first; the `_id` fall-through column disappears.
- State tables gain `<p>_kind` beside an any-kind `<p>` by default; `columns` may name
  `origin` / `origin_number`, which now project.
- `create` / join / leave changesets drop null-valued entries; an audited any-kind
  property expands to `<p>` / `<p>_kind`.
- The event log's `item_id` type follows the rendered-type rule: sources mixing
  `record_index` and a `BIGINT` `presentation_id` now give `BIGINT` (was `VARCHAR`).
- Full-export `updated_at` is the recorded trail, not `last_mutation_sim_time`.
- `SourceHistoryTrackedRequired` (class, both raise sites, both tests) is deleted.
- `declared_domain` moves from `exporters/dimensional/validation.py` to
  `exporters/selection_spine.py`; base's `_surface_type` / `_rendered_type` move to
  `exporters/election.py` as public functions.

## Decisions

1. **Rebuild before change** (sprint 2's Decision 1). Phase 1 rebuilds S3's five files
   on the builder against today's code, keeping each test's name, subject and
   assertions, and removes each id that passes. A rebuilt test that fails on today's
   code *because of a gap this sprint closes* (the junction's `join_index` falling
   through as `_id`, member admitted sets, the full-export `updated_at`, bare
   events-source keys, null create entries) keeps its ledger id; the phase report lists
   it with the phase that closes it, and that phase removes the id (strict xfail
   enforces it). Any other failure on today's code: stop and report. A test whose
   subject is retired is deleted with its id, never re-ledgered.
2. **New scaffold, old one left.** `tests/exporters/source/_source_emits.py` (write_emit
   only) holds the rebuilt tests' builders; `_source_fixtures.py` stays for the
   ledgered S4, incremental, companion, CLI, streaming-init and base-relations tests
   that import it (doc § Tests and the port ledger, fixed in place).
3. **The rendered-type rule is shared** (sprint 2 left the call to this sprint). Source
   needs the identical rule for every referencing column and the log's `item_id` (doc
   § Referencing columns), and already carries a private copy of half of it
   (`_presentation_id_type`). Base's `_surface_type` / `_rendered_type` move to
   `exporters/election.py` as `surface_type` / `rendered_reference_type`; base and
   source import them; source's `_presentation_id_type` is deleted.
4. **The per-row join keys on the kind column, not the target count.** An any-kind or
   member column with one declared target still joins on `(kind, id)`, so a row naming
   another kind renders verbatim (`VARCHAR`) or `NULL` (claim 12). The doc's
   `SourceEdgeSurface.kind_column` text said otherwise; fixed in place.
5. **`item_id` follows the shared rule** (claim 13), the one consumer-visible type
   change listed under Breaking Changes.
6. **`SourceHistoryTrackedRequired` goes in Phase 3, with its init touch.** The class
   is raised in `plan.py` and in S4's `init.py`; the closing search (claim 67) needs
   both gone, so Phase 3 deletes `init.py`'s guard and `test_init.py`'s retired test,
   its import and its ledger id, and changes nothing else in either file.
   `Sidecar.history_tracked_available` stays (dimensional calls it).
7. **Source `init` stays on table names until sprint 4,** which rewrites `init`
   (Decision 20); this sprint moves the plan and the event log's membership arm onto
   the locator.
8. **The population check reads the registries** (`types` ∪ `engine_kinds`), per the
   doc's `check_kind_declared` contract; equivalent on a conformant emit.
9. **Phase 3 threads the kind column into the event log's records arm.** Phase 3's
   edge change makes an audited any-kind property a per-row edge, so its `<p>` value
   must join on the fold's `ref_kind__<p>` from that phase on; the `<p>_kind` entry,
   pair change detection and null drops are Phase 4.
10. **`updated_at` is one composition.** The state render LEFT JOINs
    `build_recorded_trail_end_sql` on `record_id` and renders the
    `last_mutation_sim_time` slot from its trail column (named through
    `RECORDED_TRAIL_COLUMNS`); the windowed compile gets the trail at its cutoff from
    the same SQL under its shadow wrap. Both sprint-1 symbols gain their production
    caller.
11. **Claim tests in two new files** (sprint 2's Decision 7): builder-only cases in
    `test_declared_targets.py`, spanning-fixture cases in `test_spanning_export.py`;
    each phase adds its claims to them.
12. **Closing checks are gate commands,** not tests: no `SourceHistoryTrackedRequired`
    in `src/` (a Python text search: the repo's grep hook refuses symbol-shaped grep
    over `.py`), and no ledger id of S3's five files. If one of those ids still fails
    for a sprint-4 reason, stop and report to control rather than keep it.
13. **Claims 32 and 69's "one resolver / one accessor" halves are decided by
    references,** not a test: on a conformant emit no test can tell the call path
    apart. The phase review cites `find_references` of `declared_domain` and
    `Sidecar.membership_table`; dimensional's unchanged tests decide the "unchanged"
    halves.
14. **No architect pass.** The contracts are the doc's; this spec names where each
    lands.

No question for control: the doc did not contradict itself against the code; its
three defects are fixed in place (see the plan report).

## Success Criteria

- [ ] No ledger id of `test_plan.py`, `test_where_plan.py`, `test_renders.py`,
      `test_events_render.py` or `test_provenance.py`; `test_init.py`'s
      `test_emit_predating_history_tracked_raises` gone; `make check` green
- [ ] No `SourceHistoryTrackedRequired` under `src/`
- [ ] Claims 10–42 (42's state-table half), 54 and 55 (source halves), 67 (source
      half), 68, 69 each decided by a named test or named reference check (map below)
- [ ] Base, dimensional and streaming tests green and unchanged apart from imports

## Claims -> phase map

| Claim | Phase | Deciding test (file) |
|---|---|---|
| 76 (S3's files on `write_emit` only) | 1 | the five rebuilt files; ledger gate in 4 |
| 68 | 2 | `tests/reader/test_sidecar.py` |
| 69 | 2 | references of `Sidecar.membership_table` (source plan, events arm, dimensional `find_membership_table`); a source junction over `capacity__holders` in `test_plan.py`; dimensional tests unchanged |
| 32 | 2 | references of `declared_domain` (dimensional validation, `check_where_values_declared`); dimensional domain-notice tests unchanged |
| 10, 11, 12 | 3 | `test_declared_targets.py` |
| 14–19 | 3 | `test_spanning_export.py` (17's refusal half in `test_plan.py`; 18 in `test_plan.py`) |
| 20, 21 | 3 | `test_spanning_export.py` (21's discriminating case in `test_declared_targets.py`); 20's `RenderKeyResolves` in `test_plan.py` |
| 40, 41, 42 (state-table half) | 3 | `test_spanning_export.py` |
| 55 (source state table) | 3 | `test_spanning_export.py` |
| 67 (source half) | 3 (code), 4 (gate) | retired tests deleted; the `src/` search gate |
| 13 | 4 | `test_declared_targets.py` |
| 22 | 4 | `test_spanning_export.py` |
| 23–27 | 4 | `test_where_plan.py` (23 and 27's outputs in `test_spanning_export.py`) |
| 28–31 | 4 | `test_where_plan.py` |
| 33, 36, 38 | 4 | `test_spanning_export.py` |
| 34, 35, 37, 39 | 4 | `test_events_render.py` (35, 39 on builder emits) |
| 54 (source half) | 4 | `test_spanning_export.py` (state table, junction and events source over `engine__pairing`) |

## Contracts

Signatures and semantics are the doc's (§ Interface Contracts); this section names where
each lands and what changes around it.

### `src/fabulexa_forge/reader/sidecar.py`

- `Sidecar.membership_tables(owner_kind) -> tuple[TableSpec, ...]` and
  `Sidecar.membership_table(owner_kind, property_name) -> TableSpec` — doc § Functions
  — reader, verbatim: selected by `category == "membership"`, `record_kind`,
  `property`; never by name. `membership_table` raises `TableNotFoundError` for an
  absent pair.
- `membership_reference_fields(table: TableSpec) -> tuple[str, ...]` (module function)
  — doc verbatim: each `<f>` whose `member__<f>__kind` column carries
  `references_kinds` and whose `member__<f>__id` sibling is present, column order.

### `src/fabulexa_forge/exporters/dimensional/fk.py`, `validation.py`

`find_membership_table` keeps its signature, errors and messages; it selects through
`Sidecar.membership_tables` / `membership_table` (catching `TableNotFoundError` into its
existing `ExportError`). `declared_domain` and its private helpers leave
`validation.py`; validation imports it from `selection_spine`.

### `src/fabulexa_forge/exporters/selection_spine.py`

- `declared_domain(sidecar, kind, column) -> tuple[str, ...] | None` — moved verbatim
  (doc § Functions — shared exporter layer).
- `check_where_values_declared` — signature unchanged; domain from
  `declared_domain(sidecar, subject_kind, entry.source_column)`; a `None` domain is
  unchecked. Streaming's entries are `prop__` columns only, so its behavior is
  unchanged.
- `WhereEntry.source_column` docstring: any records column of the subject kind the gate
  admits (`prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>`).

### `src/fabulexa_forge/exporters/election.py`

```python
def surface_type(sidecar: "Sidecar", kind: str, surface: "KeySurface") -> str:
    """The DuckDB type one kind's elected surface renders in.

    Args:
        sidecar: The open emit's sidecar.
        kind: A records kind.
        surface: The kind's elected surface.

    Returns:
        'VARCHAR' for record_id, 'BIGINT' for record_index, the kind's declared
        presentation_id type for presentation_id.

    Raises:
        ColumnNotFoundError: presentation_id elected on a kind whose table
            declares none (unreachable from a gated plan; propagated).
    """


def rendered_reference_type(
    sidecar: "Sidecar", per_kind_surfaces: "tuple[tuple[str, KeySurface], ...]"
) -> str:
    """The rendered-type rule (doc § Referencing columns resolve over declared
    targets) over one referencing column's declared targets, or over the
    event log's item kinds.

    Args:
        sidecar: The open emit's sidecar.
        per_kind_surfaces: Each declared target with its elected surface.

    Returns:
        The one surface type when every target's surface shares it (a single
        target included); 'VARCHAR' when they differ or there is no target.
    """
```

(The `Raises` of `surface_type` is whatever `sidecar.column` raises today; keep base's
behavior.) Base's `plan.py` imports both and deletes its private copies.

### `src/fabulexa_forge/exporters/populations.py`

`check_kind_declared` — doc § Functions — shared exporter layer: refuses a kind in
neither `sidecar.types()` nor `sidecar.engine_kinds()`; message unchanged.

### `src/fabulexa_forge/exporters/source/plan.py`

- **Locator (Phase 2).** A junction and a membership events source resolve their table
  through `Sidecar.membership_table` (`TableNotFoundError` -> `SourceTableMembershipUnknown`,
  message unchanged); `_membership_reference_fields` is replaced by the reader's
  `membership_reference_fields`.
- **`SourceEdgeSurface` (Phase 3)** — doc § Runtime Types, as fixed in place:
  `source_column`, `per_kind_surfaces` (the column's declared targets from
  `column_target_kinds`, or the owner's `record_kind`), `kind_column` (`ref_kind__<p>` /
  `member__<f>__kind` for every any-kind or member column; None for a fixed reference
  and the owner column), `rendered_type` (`rendered_reference_type`).
  `_resolve_reference_prop_edges` resolves fixed and any-kind `prop__` columns (empty
  `references_kinds` included); no edge is skipped for an absent target; the
  `known_kinds` admitted set is gone from edge resolution. `_presentation_id_type` is
  deleted.
- **State columns (Phase 3)** — doc § Source: presenting the contract-added columns.
  The candidate function yields the projectable set in records order, marking the
  default set: `origin` / `origin_number` projectable only (output names verbatim);
  `ref_kind__<p>` default with its sibling, output `<p>_kind`, rendered through
  `kind_labels`, omitted with its `slice_only` sibling under that sibling's one notice;
  `columns` / `rename` naming a `ref_kind__<p>` beside a `slice_only` sibling raises
  `SourceSliceOnlyRead` naming both. `descriptions` keys follow the projected set.
  `render` keys naming any of these raise `RenderKeyResolves` (projected) or
  `SourceColumnUnresolved` (not projected).
- **Junction columns (Phase 3)** — `join_index` projects as `join_index` (`BIGINT`,
  default set; selectable, omittable, renameable; a `render` key on it raises
  `RenderKeyResolves`); member pairs split as before. Member edges over declared
  targets (`column_target_kinds` on `member__<f>__id`).
- **Retired (Phase 3).** The `SourceHistoryTrackedRequired` guard and import.
- **Row selection (Phase 4)** — doc § Source: row selection. `_resolve_where_selection`
  loses `key_form`: every key is a source column name of the subject kind (the owner
  kind on a membership unit): a `constant` `prop__<p>`, `origin`, `origin_number`, or
  `ref_kind__<p>` beside a `constant` sibling. `tracked` / `slice_only` `prop__`, and
  `ref_kind__<p>` beside one, raise `SourceWhereNotConstant` (the latter naming both
  columns); identity and lifecycle columns, `elem__` / `member__` names, bare names and
  absent names raise `SourceWhereColumnUnresolved` with the doc's message. Elements
  cast to the column's sidecar type. Domain notices through
  `check_where_values_declared` on every unit (events sources included), source's
  existing two wordings.
- **Event log plan (Phase 4).** An audited any-kind property expands to changes keys
  `<p>` / `<p>_kind` (renamed together by an events `rename`; `only` / `ignore` address
  the bare name); the changes-key collision check includes `<p>_kind`; a slice_only
  any-kind property is refused / omitted under its sibling's rule. `item_id`'s type is
  `rendered_reference_type` over the sources' `(kind, item_surface)` pairs. Membership
  sources audit no `join_index`.

### `src/fabulexa_forge/exporters/source/renders.py`

`build_state_render_sql` / `build_junction_render_sql` — signatures unchanged.
- **Per-row edges (Phase 3).** A column with a `kind_column` joins one translation
  relation per declared target on `(kind_column value, id)`; a row whose kind is not a
  declared target renders its id verbatim when `rendered_type` is `VARCHAR`, `NULL`
  otherwise (claim 12); no declared target renders verbatim `VARCHAR`. When every target
  keeps `record_id` the column stays join-free, as today. Values CAST to
  `rendered_type` when it is not `VARCHAR`.
- **`updated_at` (Phase 3).** Decision 10.
- **State `ref_kind__<p>` (Phase 3).** `build_kind_label_expr` over the records column.
- **Junction order (Phase 3).** `ORDER BY record_id, join_index`, then the previous
  tail (`joined_sim_time`, then every other non-structural column `VARCHAR`-compared,
  `NULLS FIRST`).

### `src/fabulexa_forge/exporters/source/events.py`

`build_event_log_sql` and `edge_translation_join` — signatures unchanged.
- Phase 2: the membership arm reads its table through `Sidecar.membership_table`.
- Phase 3: `edge_translation_join` keys a per-row join on `edge.kind_column` (not on
  target count) with the claim-12 fall-through; the records arm passes the fold's
  `ref_kind__<p>` as the kind expression for an any-kind edge.
- Phase 4 (doc § Source: the event log): the records arm emits `<p>` then `<p>_kind`
  (through `kind_labels`) per audited any-kind property; an `update` carries both when
  either raw half differs, neither when both are equal (Decision 27); `create` omits an
  entry whose raw new value is `NULL` (both halves of a pair when both are), join omits
  `NULL` fields, leave omits fields whose raw old value is `NULL`; omission decides on
  raw values, so the event set and `id` numbering are unchanged; a `create` with every
  value `NULL` emits `changes = {}`; the deactivation changeset is unchanged.

### `src/fabulexa_forge/exporters/source/init.py`, `src/fabulexa_forge/errors.py`

Phase 3: `SourceHistoryTrackedRequired` deleted from `errors.py`; `init.py`'s guard and
its docstring `Raises` entry deleted; nothing else in `init.py` changes.

### `src/fabulexa_forge/config/models.py`

Phase 4: docstrings only — `SourceTableDecl.where` / `SourceEventSourceDecl.where`
state the source-column key form; `SourceConfig.kind_labels` states "kind name (a type
or an engine kind) -> domain label".

### Test support — `tests/exporters/source/_source_emits.py` (new)

Written through `_support.sidecar_builder.write_emit` only (defects through `Defect`).
Provides the nine builders S3's files use, by the same names and scenarios, returning
the emit directory: `build_source_test_emit`, `build_empty_source_emit`,
`build_slice_only_source_emit`, `build_source_keys_emit`,
`build_degenerate_slice_only_source_emit`, `build_source_junction_selection_emit`,
`build_events_test_emit`, `build_event_tie_test_emit`,
`build_event_log_suppressed_update_test_emit` (plus any module constant those files
import). Scenarios keep their record ids, sim times and values over declared types;
where format 15 forces a difference (registries, origins, `record_index`, membership
`join_index`, every reference target declared) the module docstring says so. Later
phases add the builders their claim tests need (an any-kind reference over two types
with elections that differ in surface type; an empty `references_kinds`; an
undeclared-kind cell defect; an owner with eleven same-instant members; a
null-valued audited property).

## Phases

### Phase 1: S3's source tests rebuilt on the builder

**Delivers:** `_source_emits.py`; S3's five files rebuilt on it against today's code;
every id that passes removed from the ledger (Decision 1); the retired
`test_history_tracked_required_unconditional` deleted with its id. Behavior unchanged.
**Demo:** builds `build_source_test_emit` and the spanning fixture, plans and exports a
source config with one state table over each to DuckDB through `export_source`, prints
per-table row counts, and prints how many ids of the five files remain in the ledger,
each with the phase that closes it.
**Contracts:** Test support — `_source_emits.py`.
**Steps:** `author (scaffold + test_renders.py) → migrate (fan-out, 4 files) → author (ledger)`

**Files:**
| Action | File |
|--------|------|
| Create | `tests/exporters/source/_source_emits.py` |
| Modify | `tests/exporters/source/test_renders.py` |
| Modify | `tests/exporters/source/test_plan.py` |
| Modify | `tests/exporters/source/test_where_plan.py` |
| Modify | `tests/exporters/source/test_events_render.py` |
| Modify | `tests/exporters/source/test_provenance.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/source-columns-and-selection/demos/phase_1_source_tests_on_builder.py` |

**Tests:**
- Every test of the five files keeps its name, subject and assertions, built on
  `_source_emits.py`; inline emits in those files go through `write_emit` with
  declared registries.
- `test_history_tracked_required_unconditional` is deleted (retired subject) with its
  ledger id and the file's `SourceHistoryTrackedRequired` import.
- Ids of rebuilt tests that pass are removed; ids of tests failing for a gap this
  sprint closes stay, listed in the phase report with the closing phase; any other
  failure stops the phase.
- The already-green tests of `test_events_render.py` (5) and `test_provenance.py` (1)
  stay green.

### Phase 2: The membership locator and the shared domain and type rules

**Delivers:** the reader's locator, dimensional delegating to it, source's plan and
event log on it; `declared_domain` in the shared layer with `check_where_values_declared`
reading it; the rendered-type rule shared in `election.py`; the population check over
the registries. Source and base outputs unchanged.
**Demo:** writes the spanning fixture; prints `membership_table("courier",
"capacity__holders").name`, `membership_tables("customer")`, and
`membership_reference_fields` of the holders table; prints `declared_domain` for
`customer.origin`, `engine__decision.ref_kind__subject`, `customer.prop__segment`; prints
`rendered_reference_type` for `(customer, record_index)` alone and with
`(order, record_id)`.
**Contracts:** reader; dimensional `fk.py` / `validation.py`; `selection_spine.py`;
`election.py`; `populations.py`; source `plan.py` and `events.py` (locator).
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/election.py` |
| Modify | `src/fabulexa_forge/exporters/populations.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `tests/reader/test_sidecar.py` |
| Modify | `tests/exporters/test_election.py` |
| Modify | `tests/exporters/source/test_plan.py` |
| Create | `docs/sprints/source-columns-and-selection/demos/phase_2_locator_and_shared_rules.py` |

**Tests:**
- `test_sidecar.py` (claim 68), over the spanning fixture: `membership_table("courier",
  "capacity__holders")` returns the holders entry (a property containing `__`);
  `membership_table("courier", "nope")` raises `TableNotFoundError`;
  `membership_tables("customer")` lists `roles__bound`, `roles__output` in sidecar
  order; `membership_tables("engine__decision")` is empty; `membership_reference_fields`
  of the holders table is `("holder",)` and of a `roles__*` table `()`.
- `test_election.py`: `surface_type` per surface; `rendered_reference_type` for one
  target, two targets of one type, differing types (`VARCHAR`), no target (`VARCHAR`).
- `test_plan.py` (claim 69, source half): a junction declared `membership: {kind:
  courier, property: capacity__holders}` over the spanning fixture plans with
  `source_table == "membership__courier__capacity__holders"`; an absent pair raises
  `SourceTableMembershipUnknown`.
- Unchanged and green: every dimensional test (claims 32, 69's dimensional halves), every
  base test, `tests/exporters/test_populations.py`.

### Phase 3: Source tables over declared targets

**Delivers:** referencing columns over declared targets with the shared rule and the
undeclared-kind fall-through; `origin` / `origin_number` / `<p>_kind` / engine-written
columns per the doc; `join_index` and the junction order; `updated_at` as the trail;
`SourceHistoryTrackedRequired` deleted; the event log's any-kind `<p>` value joined per
row (Decision 9).
**Demo:** writes the spanning fixture (and the `DUPLICATED_K01_ROW` variant); exports a
source config with `keys: {customer: record_index}` — `customers` (`columns` naming
`origin`, `origin_number`), `decisions` over `engine__decision`, `holders` over
`capacity__holders` — to DuckDB; prints `decisions` (x01 `subject` `0` /
`subject_kind` `customer`, x02 `o03` / `order`, column `VARCHAR`), `holders` in order
with `join_index`, k02's `updated_at` (the trail at 15, not 70), and the duplicated
emit's `customers` row count (3).
**Contracts:** source `plan.py` (edges, state and junction columns, retired guard),
`renders.py`, `events.py` (Phase 3 items), `init.py`, `errors.py`.
**Steps:** `source → migrate (fan-out, 2 files) → author (test_plan.py) → author (2 new files + ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/source/init.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `tests/exporters/source/test_init.py` |
| Modify | `tests/exporters/source/_source_emits.py` |
| Modify | `tests/exporters/source/test_plan.py` |
| Modify | `tests/exporters/source/test_renders.py` |
| Modify | `tests/exporters/source/test_provenance.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `tests/exporters/source/test_declared_targets.py` |
| Create | `tests/exporters/source/test_spanning_export.py` |
| Create | `docs/sprints/source-columns-and-selection/demos/phase_3_tables_over_declared_targets.py` |

**Tests:**
- Migrated (`test_plan.py`, `test_renders.py`, `test_provenance.py`): junction column
  sets and provenance gain `join_index`; member `per_kind_surfaces` are the declared
  targets and their `rendered_type` follows the rule; the admitted-set-over-the-universe
  tests are rewritten to declared targets; state column sets gain `<p>_kind` beside an
  any-kind `<p>`; `updated_at` expectations are the trail. Ids this phase closes are
  removed.
- `test_plan.py` additions: `columns` naming `ref_kind__head` (tracked sibling, fine) vs.
  a `slice_only` sibling's kind column → `SourceSliceOnlyRead` naming both (17);
  `fork_path`, `ref_index__courier`, unelected `record_index` in `columns` →
  `SourceColumnNotAddressable` (18); a `render` key on a projected `join_index` →
  `RenderKeyResolves` (20).
- `test_init.py`: `test_emit_predating_history_tracked_raises` and the import deleted,
  its ledger id removed; nothing else changes.
- `test_declared_targets.py` (builder emits): a member field over one `record_index`
  target renders `BIGINT`, over targets mixing `record_index` and `record_id` renders
  `VARCHAR` with the index digit-rendered (10); an any-kind column with empty
  `references_kinds` renders `VARCHAR`, `NULL` on a conformant emit and verbatim on a
  defect cell (11); a cell naming an undeclared kind renders its id verbatim under a
  `VARCHAR` column and `NULL` under a `BIGINT` one, in a state table and a junction,
  without error, including a one-target any-kind column (12); an owner with eleven
  members joining at one instant comes out in numeric `join_index` order (21).
- `test_spanning_export.py` (spanning fixture): absent `columns` no `origin` /
  `origin_number`; `columns: [origin, origin_number]` projects both in records order
  (14); `decisions` projects `subject`, `subject_kind` by default, `subject` the per-row
  elected surface under `keys: {customer: record_index}`, `subject_kind` through
  `kind_labels` (15); `subject` and `subject_kind` select and rename independently,
  omitting `subject_kind` legal (16); `queues` over `engine__queue` omits nothing tracked
  and projects `head` / `head_kind` as q02's current `k02` / `customer` (15); `couriers`
  projects `capacity__units` typed as declared and omits `capacity__retiring` with a
  notice, `customers` omits `entered__loyalty` with a notice (19); `holders` carries
  `join_index` `BIGINT`, selectable, omittable, renameable (20) and orders r01's o02
  then o01 (21); k02's `updated_at` renders sim time 15 (its trail), not 70 (40); the windowed
  compile's final-window `updated_at` equals the full export's on every customer (41);
  with `DUPLICATED_K01_ROW`, `customers` has 3 rows, k01 twice (42); o03 at a
  `slice_at`-free export shows `state__fulfilment` `placed` and before its start, in a
  windowed compile ending at 30, `NULL` with `run__fulfilment` `0` (55).
- Unchanged and green: base, dimensional, streaming-green, Phase 2's tests.

### Phase 4: Source row selection and the event log

**Delivers:** `where` on source column names on every unit with the widened domain
notice; the event log's any-kind pairs, pair change detection and null-entry drops;
`item_id` on the shared rule; the config docstrings; the sprint's closing checks.
**Demo:** writes the spanning fixture; exports a config with two state tables over
`customer` split by `where: {origin: listed}` / `where: {origin: [arrives:signup]}`, a
`versions` log with two disjoint events sources split the same way, and an events
source over `engine__queue`; prints both tables, the q02 `update` changesets
(`head` / `head_kind` as split ids and kinds), o03's `create` (no `state__fulfilment`
entry); then plans `where: {origin: elsewhere}` and prints the
`predicate-value-outside-domain` notice.
**Contracts:** source `plan.py` (row selection, event log plan), `events.py` (Phase 4
items), `config/models.py` (docstrings).
**Steps:** `source → migrate (fan-out, 1 file) → author (test_where_plan.py) → author (test_events_render.py) → author (2 new files + ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `tests/exporters/source/_source_emits.py` |
| Modify | `tests/exporters/source/test_where_plan.py` |
| Modify | `tests/exporters/source/test_events_render.py` |
| Modify | `tests/exporters/source/test_plan.py` |
| Modify | `tests/exporters/source/test_declared_targets.py` |
| Modify | `tests/exporters/source/test_spanning_export.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/source-columns-and-selection/demos/phase_4_selection_and_event_log.py` |

**Tests:**
- Migrated: bare `where` keys on events sources and membership units move to
  `prop__<p>`; `test_junction_where_owner_constant_property_resolves_owner_not_element`
  (Decision 9 retires its rule) is deleted with its id; create-changeset expectations
  drop null entries; changes-key sets gain `<p>_kind`. Ids this phase closes are
  removed.
- `test_where_plan.py`: `origin`, `origin_number`, `ref_kind__subject` (constant
  sibling) accepted and typed (24); a tracked `prop__` and `ref_kind__head` (tracked
  sibling) → `SourceWhereNotConstant`, the latter naming both (25); a bare name, an
  `elem__` field, `record_id`, `created_sim_time`, `active` →
  `SourceWhereColumnUnresolved` (26); events sources split `origin: listed` /
  `origin: arrives:signup` are disjoint, two sharing `listed` raise
  `SourceEventSourceOverlap` (27); an `origin` element outside the type's ids draws one
  notice in source's wording, and on an engine kind every element but `engine` (28); a
  `ref_kind__subject` element outside `references_kinds` draws it, and every element
  when a builder emit's list is empty (29); a constant `prop__segment` outside its
  `enum_domains` draws it, a constant property with no entry is unchecked (30); a
  partly-outside list draws the weaker wording per outside element, a declared value no
  row holds draws nothing, and no notice changes output or exit code (31).
- `test_declared_targets.py`: `item_id` follows the rule for uniform `record_index`
  (`BIGINT`), mixed `record_index` / `record_id` (`VARCHAR`), mixed `record_index` /
  `BIGINT` `presentation_id` (`BIGINT`) (13).
- `test_events_render.py`: a source `rename` of an any-kind property renames both
  entries, `only` / `ignore` take the bare name (34); an update changing kind but not id
  text carries both entries, one changing neither carries neither (35, builder emit); a
  join omits `NULL` fields and a leave omits fields whose old value is `NULL` (37); the
  same log with and without a null-valued audited property has the same `id`s and
  event set (39, builder emit).
- `test_spanning_export.py`: `where: {origin: listed}` over `courier` selects r01 alone
  in a state table, an events source, and the `capacity__holders` junction (owner r01's
  rows only) (23); the split events
  sources' outputs partition customer events (27); q02's updates carry `head` /
  `head_kind` as (`o03`, `order`) then (`k02`, `customer`), never `<kind>:<id>` (33);
  o03's `create` carries no `state__fulfilment` entry and its start update carries
  `[null, "placed"]` (36); a `create` whose audited values are all `NULL` emits
  `changes = {}` and a deactivation changeset is the fixed pair (38); a state table,
  junction and events source over `engine__pairing` emit empty tables and no events
  (54); a membership events source over `capacity__holders` audits no `join_index`
  (22).

**Phase gate (in addition to the sprint gates), all read before the commit:**
- `! grep -qE 'tests/exporters/source/test_(plan|where_plan|renders|events_render|provenance)\.py::' tests/port_ledger.yaml`
- `! grep -q 'test_emit_predating_history_tracked_raises' tests/port_ledger.yaml`
- no `SourceHistoryTrackedRequired` under `src/` (the Python search in `state.yaml`)

## What Doesn't Change

- The folds, the record-index and presentation-key residents, the recorded trail's two
  entry points, the truncated tape, membership-events and its column order.
- Base's output and behavior (Phase 2 only moves its type rule into `election.py`);
  dimensional's output and behavior (it delegates membership location and imports the
  moved `declared_domain`); streaming's `where` grammar, notice wording and published
  shape; playback; corrupters; the incremental driver; the companion artifacts.
- Source's identity elections, `check_elected_key_unique` callers, the self-identity
  join of a state table, `build_identity_translation_sql` (sprint 4: Decision 33 and
  the elected-key notice); `init.py` beyond deleting its guard; `engine.py`;
  `declare_keys`.
- The event log's fixed columns, `id` numbering, ordering, deactivation changeset,
  update suppression, disjointness gate, item-type and label rules.
- `tests/exporters/source/_source_fixtures.py`, `tests/_support/spanning.py`,
  `tests/derivations/_fixtures.py`; S4's source test files except `test_init.py`'s one
  retired test.
- `Sidecar.history_tracked_available` (dimensional calls it).
- `docs/examples/**` and every recipe.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/reader/sidecar.py` | `membership_tables`, `membership_table`, `membership_reference_fields` |
| `src/fabulexa_forge/exporters/dimensional/fk.py` | `find_membership_table` delegates to the locator |
| `src/fabulexa_forge/exporters/dimensional/validation.py` | `declared_domain` moved out; imported |
| `src/fabulexa_forge/exporters/selection_spine.py` | `declared_domain`; `check_where_values_declared` over it |
| `src/fabulexa_forge/exporters/election.py` | `surface_type`, `rendered_reference_type` |
| `src/fabulexa_forge/exporters/populations.py` | `check_kind_declared` over the registries |
| `src/fabulexa_forge/exporters/base/plan.py` | imports the shared type rule |
| `src/fabulexa_forge/exporters/source/plan.py` | locator; edges over declared targets; state / junction column sets; `where` gate; event-log any-kind keys and `item_id` rule; guard deleted |
| `src/fabulexa_forge/exporters/source/renders.py` | per-row edges, trail `updated_at`, `<p>_kind`, junction order |
| `src/fabulexa_forge/exporters/source/events.py` | locator; per-row edge on the kind column; any-kind pairs; null drops |
| `src/fabulexa_forge/exporters/source/init.py` | `SourceHistoryTrackedRequired` guard deleted |
| `src/fabulexa_forge/errors.py` | `SourceHistoryTrackedRequired` deleted |
| `src/fabulexa_forge/config/models.py` | `where` / `kind_labels` docstrings |
| `tests/exporters/source/_source_emits.py` | new builder scaffold |
| `tests/exporters/source/test_{plan,where_plan,renders,events_render,provenance}.py` | rebuilt, migrated, extended |
| `tests/exporters/source/test_declared_targets.py` | new: claims 10–13, 21 |
| `tests/exporters/source/test_spanning_export.py` | new: claims 14–20, 22, 23, 27, 33, 36, 38, 40–42, 54, 55 |
| `tests/exporters/source/test_init.py` | retired test deleted |
| `tests/reader/test_sidecar.py` | claim 68 |
| `tests/exporters/test_election.py` | the shared type rule |
| `tests/port_ledger.yaml` | S3's source ids and the retired init id removed |

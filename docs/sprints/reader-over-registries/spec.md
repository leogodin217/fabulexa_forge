# Sprint: reader-over-registries

## Purpose

The reader exposes the vendored format-15 contract as it is — the `types` /
`lifecycles` / `engine_kinds` registries, the new column and table attributes,
the new identity columns, a flat presentation-keys view — and the sub-type axis
leaves the reader, the config grammar, key election, every mode and playback.
An author's config names one population per declared type; a config that still
splits a kind by sub-type is refused at load.

Design: `docs/architecture/pending/reader-over-declared-types.md` ("the doc").
Cut: `docs/sprints/reader-over-declared-types-cut.md`, sprint 2 (claims 14,
23–40). This spec carries contracts, phases and tests; the doc carries the
semantics. Do not restate the doc — read the section each phase cites.

## Scope

**Capabilities touched:**
- reader: registries (`types()`, `lifecycles()`, `engine_kinds()`, `role_of()`)
  and their structural floor; the new descriptor attributes; the records-column
  taxonomy and structural-temporal answers for `origin`, `origin_number`,
  `ref_kind__<name>`; the documentation view's pinned strings; the flat
  presentation-keys view; the slice-only predicate without its carve-out
- configuration grammar: every sub-type field removed; `keys` narrowed to a
  surface name
- key election: one population per kind
- dimensional / source / base / streaming exporters and their `init` engines:
  the sub-type fan-out deleted; dimensional `init` reads `role_of`
- playback: atoms are kinds
- derivations: the truncated tape's `Sidecar` carries the registries
- conformance: the old C12 (role registry) and C14 deleted with their inputs
- test infrastructure: the spanning positive fixture over the builder; reader
  tests on the builder; the reader area of the ledger emptied

**Not included:** `validate` as C1–C13, C15–C20, the new C12, C17–C20, the
negative variants, the corrupter writer's attribute carriage, the truncated
tape's `origin` / `origin_number` carriage (all sprint 3); how any mode
*presents* a new column (each mode's port); the corrupters' adaptation to the
registries (the corrupters port).

## Breaking Changes

- **Config.** `RenameEntry.sub_type`, `SourceTableDecl.sub_types`,
  `SourceEventSourceDecl.sub_types`, `KindStream.sub_types` and
  `MembershipStream.sub_types` are removed: a config carrying one fails at load
  as an unknown key. A `keys` value that is a mapping fails at load. Each
  former sub-type is a declared type with its own records table (doc
  § Configuration).
- **Reader API.** `record_roles()`, `RecordRoles`, `sub_type_columns()`,
  `SubTypeColumns`, `subtype_values()`, `PresentationKeys.is_partitioned` /
  `sub_types` / `key_for` / `whole_table_claim`, `PartitionKey`,
  `WholeColumnClaim`, `union_safe`, `combined_claim`, `BranchCensus.sub_type_rows`
  are deleted. `PresentationKeys.key(kind)` returns `KeyClaim`. `Sidecar.from_raw`
  refuses a sidecar without the three registries.
- **Presentation-key coupling.** A `record_index`-class claim must carry
  `branch_stable: false`, as the contract states; the code required `true`.
  A block claiming `true` is now refused as incoherent.
- **Playback API.** `RecordAtom.sub_type`, `MembershipAtom.owner_sub_type`,
  `RecordAtomSelection.sub_types`, `MembershipAtomSelection.owner_sub_types` and
  the per-event sub-type stamp are removed.
- **Streaming.** The `route_table` leaf is the kind, never a sub-type value.
- **Election.** `ElectionPresentationUndeclared` now runs on every kind target;
  a flat dimensional FK `target_key: presentation_id` or a stream publishing a
  non-elected `presentation_id` on a kind with no `presentation_keys` claim was
  never checked and is now refused.
- **Conformance.** `validate` returns C1–C11, C13, C15, C16 (14 results) until
  sprint 3; `run_check(emit, "C12")` and `run_check(emit, "C14")` raise
  `ValueError` until sprint 3 adds the new C12.

## Success Criteria

- [ ] Every phase gate `flock ~/.claude/handoffs/control2/gate.lock make check`
      exits 0, read as stated in § Phase gates, before the phase commits
- [ ] The ledger has no `reader` area (from phase 2 on), and every entry the
      sprint adds is named in the sprint report with its reason
- [ ] No `sub_type` / `subtype` / `record_roles` / `union_safe` /
      `combined_claim` identifier in `src/` or the config grammar (phase 4)
- [ ] Claims 14 and 23–40 each mapped to a test in the delivery check, or
      listed as a gap

## Phase gates

Every phase is held to one gate, run from the worktree under the shared lock:

```bash
flock ~/.claude/handoffs/control2/gate.lock make check
```

`make check` is lint, mypy strict over `src`, and the whole suite with the port
ledger in force. **The gate is read before any commit**: read make's own exit
code and pytest's final summary line (`N passed, M xfailed, …`). A non-zero
exit, an `XPASS(strict)`, a stale-id collection error or any `failed` / `error`
count is red, and nothing is committed on red — not a fix, not a partial. A fix
is committed only after a fresh gate run on the fixed tree reads green. Record
the summary line in the phase report.

**Ledger rules for this sprint.** A ledgered test that now passes is removed
from the ledger (strictness names it). A ledgered test deleted with its
capability is removed (the stale-id check names it). The only additions
allowed: a test in a mode area that phase 1's floor change newly fails and
cannot be fixed by adding the three registries at the one place its file
builds a sidecar (Decision 1), and the `test_fixtures.py` classes phase 2
moves to the conformance area (Decision 4). Every addition is named in the
phase report. No test is silenced any other way.

## Contracts

### Reader runtime types and functions (phase 1)

Exactly as the doc's § Interface Contracts → Reader runtime types and → Reader
functions state them: `Role`, `OriginEntry`, `QueueSpec`, `CapacitySpec`,
`TypeEntry`, `StateEntry`, `LifecycleEntry`, `EngineKindEntry`,
`Sidecar.types()`, `Sidecar.lifecycles()`, `Sidecar.engine_kinds()`,
`Sidecar.role_of()`; the `ColumnSpec`, `TableSpec` and `BranchEntry` members
listed under the code block. `KeyClaim` and the flat `PresentationKeys` land in
phase 4. Parsing follows § Version gate and structural floor; answers follow
§ Registries and § Records-column taxonomy.

```python
# reader/errors.py
class RegistryValueError(ReaderError):
    """A registry entry declares a value outside its enum where a caller needs
    it narrowed (today: a role outside {"dimension", "fact"}).

    The message names the kind and the declared value and directs the caller to
    `fabulexa-forge validate`.
    """


# reader/sidecar.py
class Sidecar:
    def __init__(
        self,
        raw: Mapping[str, object],
        base_format_version: int,
        branches: tuple[BranchEntry, ...],
        tables: tuple[TableSpec, ...],
        runtime: RuntimeAnchor | None,
        pinned_ids: Mapping[str, Mapping[str, str]],
        enum_domains: Mapping[str, Mapping[str, tuple[str, ...]]],
        types: Mapping[str, TypeEntry],
        lifecycles: Mapping[str, LifecycleEntry],
        engine_kinds: Mapping[str, EngineKindEntry],
        presentation_keys_raw: Mapping[str, object] | None,
        row_census: BranchCensus | None,
    ) -> None:
        """
        Construct from parsed parts. This is the end state. Phase 1 inserts
        `types`, `lifecycles` and `engine_kinds` after `enum_domains`, beside
        the existing `record_roles: RecordRoles | None` and
        `sub_type_columns: SubTypeColumns | None`; phase 4 removes those two.
        Every other parameter is unchanged.

        Args:
            types: Type name -> entry, in name order.
            lifecycles: Lifecycle name -> entry, in name order.
            engine_kinds: Engine kind name -> entry, in name order.
        """

    @classmethod
    def from_raw(cls, raw: Mapping[str, object]) -> "Sidecar":
        """
        Parse base.json. Gate first, then the structural floor, which now
        includes the three registries per the doc's floor table.

        Raises:
            UnsupportedBaseFormatVersionError: base_format_version is a strict
                int other than SUPPORTED_BASE_FORMAT_VERSION.
            SidecarStructureError: Below the floor — the existing clauses, plus
                a registry absent or not an object, an entry not an object, or
                an entry missing (or mis-typing) a floor member; the message
                names registry, entry and member. A malformed
                base_format_version is a structure error, raised before the
                floor.
        """
```

`records_column_role`, `records_structural_column_is_mutable` and the
documentation view keep their signatures; their answers change per the doc
(§ Records-column taxonomy and the structural-temporal surface; § Documentation
view).

`derivations/truncated_tape.py`: the tape's `Sidecar` passes
`sidecar.types()`, `sidecar.lifecycles()` and `sidecar.engine_kinds()` through
verbatim (claim 40). Its records relation is unchanged this sprint.

### Reader test helpers and the spanning fixture (phase 2)

```python
# tests/reader/_fixtures_build.py
def build_spanning(dest: Path) -> None:
    """
    Build the spanning positive fixture into dest, through
    `_support.sidecar_builder.write_emit` only (no literal writes).

    Covers, with live rows, every input the doc's § The fixture builder →
    "The spanning fixture" lists: a dimension type and a fact type; a lifecycle
    with a terminal, a non-terminal and an occupying state, one record never
    started and one re-started; a type with a made_by origin, its parent link
    and a copies map beside listed, generated and arrives entries; a
    unit-capacity type with its queue and holders; an engine kind with a fixed
    reference and an any-kind tracked reference; a membership table with rows
    joining at one instant; pinned_ids including a listed id with no row;
    presentation_keys for one kind. Deterministic: building twice writes
    byte-identical base.json and identical row sets.

    Args:
        dest: An existing, empty directory.
    """


# tests/reader/_emit_helpers.py
def write_minimal_emit(dest: Path) -> Path:
    """
    Write the smallest valid format-15 emit (one type, no rows, the default
    trunk branch) into dest through `_support.sidecar_builder.write_emit`.

    Replaces the old `write_emit(sidecar dict, db_tables DDL)` and
    `_minimal_sidecar`, which are deleted.

    Args:
        dest: An existing, empty directory.

    Returns:
        dest.
    """
```

`tests/reader/conftest.py` gains a session-scoped `spanning_emit` fixture
(the spanning fixture built once, path returned); `emit_dir` builds through
`write_minimal_emit`. `base_fixtures` is unchanged (it still builds the old
negative variants, which sprint 3 rebuilds).

### Election and populations (phase 3)

Behavioural contract, applied to every function in `exporters/election.py`,
`exporters/populations.py`, `exporters/selection_spine.py`,
`exporters/keys_init.py` and each mode that calls them:

- A population is a kind. Every `sub_type` / `sub_types` / `owner_sub_type`
  parameter, field and return member is removed; a function whose only job was
  sub-type resolution is deleted, with its callers' use of it.
- `surface_for(kind)` returns the kind's one elected surface; per-population
  maps collapse to one surface per kind.
- Presentation claims are read through the existing flat
  `PresentationKeys.key(kind)` (phase 4 renames its return type to `KeyClaim`).
- `ElectionPresentationUndeclared` keeps its message shape and runs on every
  kind target, wherever the deleted edge union check ran it (dimensional FK
  `target_key: presentation_id`, a stream publishing a non-elected
  `presentation_id`, the table identity election).
- Population resolution collapses to the kind-existence check
  (`SourceTableKindUnknown`, kept).
- The doc's § Validation Rules → Business Rules table is the complete list of
  errors deleted and kept.

### Dimensional `init` (phase 3)

The candidate config proposes one table per key of `sidecar.types()` and
`sidecar.engine_kinds()`, in name order across both, each with
`role: sidecar.role_of(kind)`. `InitRequiresRecordRoles` is deleted; a
`RegistryValueError` from `role_of` propagates.

### Reader four-kind surface (phase 4)

The doc's `KeyClaim` and flat `PresentationKeys` (`kinds()`, `key(kind)`)
replace `PartitionKey`, `WholeColumnClaim` and the partitioned methods;
`Sidecar.presentation_keys()` raises `PresentationKeysInvalidError` naming kind
and clause for each clause of the doc's § Presentation keys table, with the
contract's coupling (`record_index` → `branch` / `false` / `true`). The rollup
clause, the sub-type domain clause, `union_safe` and `combined_claim` are
deleted. `BranchCensus.sub_type_rows` is deleted. Conformance's `_CHECKS`
loses `C12` and `C14` and their check functions.

## Phases

### Phase 1: Reader over the registries
**Delivers:** the registries parsed to the floor and exposed; `role_of`; the
new descriptor attributes; the taxonomy, structural-temporal and documentation
answers for the new identity columns; the truncated tape's `Sidecar` carrying
the registries. Every hand-built test sidecar adapted to the floor.
**Doc:** § Version gate and structural floor, § Registries, § Records-column
taxonomy, § Documentation view, § Interface Contracts → Reader.
**Demo:** builds a small emit through the fixture builder, opens it, prints
`types()`, `lifecycles()`, `engine_kinds()`, `role_of` for a type and an engine
kind, and the role of `origin` / `ref_kind__<n>`; then shows a sidecar missing
`lifecycles` refused with the registry named.
**Contracts:** reader runtime types and functions; `RegistryValueError`;
`Sidecar.__init__` / `from_raw`; truncated tape.
**Steps:** `source → migrate (fan-out, 23 files) → author (4 files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/reader/errors.py` |
| Modify | `src/fabulexa_forge/reader/__init__.py` |
| Modify | `src/fabulexa_forge/reader/records_columns.py` |
| Modify | `src/fabulexa_forge/reader/documentation.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | the 23 migrate files listed in `state.yaml` phase 1 |
| Create | `tests/reader/test_registries.py` |
| Modify | `tests/reader/test_records_columns.py` |
| Modify | `tests/reader/test_documentation.py` |
| Modify | `tests/derivations/test_truncated_tape.py` |
| Create | `docs/sprints/reader-over-registries/demos/phase_1_registries.py` |

**Migration rule (migrate step).** The 23 files are exactly the files whose
tests a floor-only spike newly failed (508 tests). In each, add `"types"`,
`"lifecycles"` and `"engine_kinds"` (empty objects unless a test reads one) at
the place the file builds its raw sidecar, and pass the three registries where
a file constructs `Sidecar(...)` directly (`tests/corrupters/_helpers.py`).
Intent is unchanged. A mode-area test that cannot be fixed by that one-place
edit is left failing and reported for ledgering under its mode area
(Decision 1); a reader-area test is always fixed.

**Tests (author step):**
- `test_registries.py`: the gate admits exactly 15 and refuses 14 and 16 before
  the floor runs (a version-14 sidecar with no registries raises the version
  error, not a structure error); a malformed version is a structure error
  (claim 23)
- one case per row of the doc's floor table: a missing registry, a registry
  that is not an object, an entry that is not an object, each missing or
  mis-typed floor member of a type, origin, capacity, queue, lifecycle, state
  and engine-kind entry — each raises `SidecarStructureError` whose message
  names registry, entry and member (claim 24)
- a mis-typed optional member (origin `name`/`parent`/`link`/`step`/`copies`,
  queue `shared_by`, state `deactivates_record`, any `description`) parses as
  absent; out-of-enum `role`, `form`, capacity `form`, `discipline`, `on_full`,
  `engine_written` are carried verbatim (claim 25)
- `types()`, `lifecycles()`, `engine_kinds()` return name order, `{}` when
  empty, and include a type whose records table has zero rows (claim 26)
- `role_of`: type; engine kind; a name in both answers the `types` role; a
  name in neither raises `KeyError`; an out-of-enum role raises
  `RegistryValueError` naming kind and value (claim 27)
- `OriginEntry` carries every member verbatim; `TypeEntry.origins` iterates in
  origin-id key order while `position` gives the declared order (claim 28)
- `ColumnSpec.engine_written` / `references_kind_column` / `references_kinds` /
  `ids_of_kind_in`, `TableSpec.engine_owned` / `engine_written`,
  `BranchEntry.replication` carry values verbatim and `None` when absent
  (claim 29, descriptor half)
- `test_records_columns.py`: `origin`, `origin_number`, `ref_kind__<n>` class
  as identity; an engine-written `prop__` column as payload; anything else no
  role (claim 30); `origin` and `origin_number` answer as set-once structural
  columns; `ref_kind__<n>` resolves through `prop__<n>` (claim 31)
- `test_documentation.py`: pinned strings for `origin`, `origin_number`,
  `ref_kind__<name>` (binding `<name>`) and `join_index`; a lifecycle state's
  gloss is `enum_options(type, "state__<L>")` (claim 34)
- `test_truncated_tape.py`: the tape's `Sidecar` returns the source's three
  registries verbatim (claim 40)
- Existing: the whole suite under the ledger

### Phase 2: Reader tests on the fixture builder
**Delivers:** the spanning positive fixture through the builder; every reader
test building its emit through the builder; the reader area of the ledger
emptied (observation 7.1's `test_schema_covers_supported_version` included).
**Doc:** § The fixture builder (the spanning fixture), § The port ledger.
**Demo:** builds the spanning fixture into a temp dir, opens it, prints each
registry entry's name and the row count per table, and shows that the ledger
file has no `reader` area.
**Contracts:** `build_spanning`, `write_minimal_emit`, the `spanning_emit` and
`emit_dir` fixtures.
**Steps:** `author (fixtures, 5 files) → migrate (fan-out, 9 files) → author (ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/reader/_fixtures_build.py` |
| Modify | `tests/reader/_emit_helpers.py` |
| Modify | `tests/reader/conftest.py` |
| Modify | `tests/reader/test_fixtures.py` |
| Create | `tests/reader/test_conformance_fixtures.py` |
| Modify | `tests/reader/test_emit.py` |
| Modify | `tests/reader/test_emit_query.py` |
| Modify | `tests/reader/test_history_tracked.py` |
| Modify | `tests/reader/test_open_emit.py` |
| Modify | `tests/reader/test_query_arrow.py` |
| Modify | `tests/reader/test_session_pin.py` |
| Modify | `tests/reader/test_relations.py` |
| Modify | `tests/datasets/test_pack_builder.py` |
| Modify | `tests/test_contract_vendored.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/reader-over-registries/demos/phase_2_spanning_fixture.py` |

**Tests:**
- `test_fixtures.py::TestSpanning` rewritten over `spanning_emit`: opens
  without error; every `types` / `lifecycles` / `engine_kinds` entry the
  builder wrote reads back verbatim through the reader — compare the written
  `base.json` registries to the descriptors member by member (claim 14);
  `history` fixed-category, no `firings`; one records table per type and
  engine kind; the membership table's rows; `pinned_ids` holds a listed id
  with no row; `presentation_keys` claims exactly one kind
- `TestVersionGate` / `TestWrongVersion` over the builder's
  `UNSUPPORTED_VERSION_SENTINEL` defect; `TestBuilderDeterminism` over the new
  `build_spanning`
- `TestHistorySeries` and `TestNegativeFixturesOpen` move unchanged to
  `test_conformance_fixtures.py`, their ledger entries moving from `reader` to
  `conformance` (Decision 4)
- migrate step: each of `test_emit`, `test_emit_query`, `test_history_tracked`,
  `test_open_emit`, `test_query_arrow`, `test_session_pin`, `test_relations`
  builds its emits through `_support.sidecar_builder.write_emit` from
  declarations (literal writes only for specimens below the floor: invalid
  JSON, a garbage database, a missing registry); intent unchanged.
  `test_emit`'s `record_roles` assertions become the same assertions over
  `types()`. `test_pack_builder.py` only re-points its import to
  `write_minimal_emit` (it stays ledgered under `datasets`).
  `test_contract_vendored.py`: the minimal sidecar gains the three
  registries; the `record_roles` / `sub_type_columns` schema tests are deleted
  (the contract removed that surface and its top level is open)
- ledger step: the `reader` area is removed; entries the strict and stale-id
  checks name are removed; the moved entries land under `conformance`
- Existing: the whole suite under the ledger

### Phase 3: The sub-type axis deleted from config, election and every mode
**Delivers:** no sub-type surface in the config grammar, key election, any
mode, any `init` engine, playback, the corrupter impacts or the slice-only
predicate; `subtype_values` deleted; dimensional `init` on `role_of`;
`ElectionPresentationUndeclared` on every kind target.
**Doc:** § Removing the sub-type axis, § Configuration, § Validation Rules,
§ Slice-only policy, § Affected Subsystems → Key election / Exporters /
Playback.
**Demo:** loads four configs and prints each refusal — a source table with
`sub_types`, a stream with `sub_types`, a base rename with `sub_type`, a `keys`
mapping — then runs dimensional `init` over a builder emit with a dimension
type, a fact type and an engine kind and prints the proposed roles.
**Contracts:** election and populations; dimensional `init`.
**Steps:** `source ×4 → author ×10 (test groups, one per area; source and streaming split in two) → author (ledger)`. This change is atomic (a half-removed axis
fails mypy strict, and modes share election), so the gate runs once after all
steps; the suite is expected red between steps.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/exporters/election.py` |
| Modify | `src/fabulexa_forge/exporters/populations.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/keys_init.py` |
| Modify | `src/fabulexa_forge/exporters/init_annotations.py` |
| Modify | `src/fabulexa_forge/exporters/slice_only.py` |
| Modify | `src/fabulexa_forge/reader/slice_only.py` |
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/{init,populations,validation,fk,engine,columns,lookup}.py` |
| Modify | `src/fabulexa_forge/exporters/base/{plan,engine,renders}.py` |
| Modify | `src/fabulexa_forge/exporters/source/{init,plan,renders,events}.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/{engine,init,routing,selection,__init__}.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/mixer/scheduler.py` (docstring) |
| Modify | `src/fabulexa_forge/playback/{types,selection,events,snapshot,stream_render,head}.py` |
| Delete | `src/fabulexa_forge/playback/stamp.py` |
| Modify | `src/fabulexa_forge/corrupters/operations/{_impact,mutate_cells,duplicate_rows}.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `src/fabulexa_forge/cli.py` (docstring) |
| Modify | the test files listed in `state.yaml` phase 3's author steps |
| Create | `tests/exporters/dimensional/test_init.py` |
| Create | `docs/sprints/reader-over-registries/demos/phase_3_sub_type_axis.py` |

**Per-file test rule (author steps).** In each listed test file: delete every
test that exercises a deleted capability (doc § Removing the sub-type axis,
rule "deleted with the capability, never ledgered"); migrate every other test
that touches a removed API to the kind-only API with its intent unchanged; fix
every import of a deleted name so the module stays importable. A shared
fixture module that makes a kind sub-typed (a `<kind>_type` enum domain, a
`record_roles` block, sub-typed `presentation_keys`) is made flat; a test
whose assertions depended on the split is deleted, not rewritten to a new
expectation. Per-file agents do not edit `tests/port_ledger.yaml`.

**Tests:**
- config (claim 36): one load test per removed field — `RenameEntry.sub_type`,
  `SourceTableDecl.sub_types`, `SourceEventSourceDecl.sub_types`,
  `KindStream.sub_types`, `MembershipStream.sub_types` — each refused as an
  unknown key
- config (claim 37): a mapping `keys` value is refused at load on
  `ExportConfig` and on `StreamConfig`, the error naming the kind; a surface
  name loads
- `test_election.py` (claim 38): one surface elected per kind; the election
  menu has one line per kind; a junction member column spanning two kinds is
  typed over each member kind's elected surface;
  `ElectionPresentationUndeclared` on a flat FK `target_key: presentation_id`
  with no claim
- `test_slice_only.py` (claim 35): `prop__<type>_type` with a `slice_only`
  class is refused like any `slice_only` column; an `entered__<L>` column is
  refused
- `tests/exporters/dimensional/test_init.py` (claim 39, new, builder emit):
  `init` proposes `role: dimension` for a dimension type, `role: fact` for a
  fact type, and the declared role for an engine kind, tables in name order;
  an out-of-enum role raises `RegistryValueError`
- streaming: a stream's `route_table` leaf is the kind
- ledger step: entries for deleted tests removed; entries the strict check
  names removed
- Existing: the whole suite under the ledger

### Phase 4: The reader's four-kind surface deleted
**Delivers:** the flat presentation-keys view with the contract's coherence
clauses; `record_roles`, `sub_type_columns`, the partitioned presentation-keys
types, the union algebra and `sub_type_rows` deleted; old C12 and C14 deleted.
**Doc:** § Presentation keys, § Removing the sub-type axis (Reader and
Conformance rows), § Interface Contracts → `KeyClaim`, `PresentationKeys`.
**Demo:** builds an emit with `presentation_keys` for one kind, prints its
`KeyClaim`; shows a `record_index` claim with `branch_stable: true` refused
naming kind and clause; prints the check ids `validate` returns and shows
`run_check(emit, "C14")` raising `ValueError`.
**Contracts:** reader four-kind surface.
**Steps:** `source → author (7 files) → author (ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/reader/__init__.py` |
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | any `src` consumer of `PartitionKey` / `key()`'s return type |
| Modify | `tests/reader/test_sidecar.py` |
| Modify | `tests/reader/test_presentation_keys.py` |
| Modify | `tests/reader/test_conformance_data.py` |
| Modify | `tests/reader/test_conformance_structural.py` |
| Modify | `tests/reader/_fixtures_build.py` |
| Modify | `tests/corrupters/_helpers.py` |
| Modify | `tests/derivations/test_truncated_tape.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/reader-over-registries/demos/phase_4_flat_presentation_keys.py` |

**Tests:**
- `test_presentation_keys.py` rewritten (claim 32): `kinds()` in block order;
  `key(kind)` verbatim as `KeyClaim`; `KeyError` for an unclaimed kind;
  absent block is no claims
- (claim 33) one incoherent case per clause, each raising
  `PresentationKeysInvalidError` naming kind and clause: a kind with
  `presentation_id` missing from the block; a block kind without
  `presentation_id`; an entry not exactly `{"key": …}`; a claim missing a
  scalar or `key_space`; each class's scalar coupling broken, including
  `record_index` with `branch_stable: true`; `prefix`/`width`/`start` on a
  non-digit class or missing on a digit class; `gaps` on a non-digit class
- `test_sidecar.py`: the `record_roles`, `sub_type_columns`, `subtype_values`
  and `sub_type_rows` tests deleted; a census without `sub_type_rows` parses
  (claim 29, census half)
- conformance: old C12 and C14 tests deleted with their ledger entries; the
  `build_c12_missing_subtype` and `build_c12_subtype_domain_mismatch`
  variants deleted from `_fixtures_build.py`
- `test_truncated_tape.py` / `corrupters/_helpers.py`: no `record_roles` /
  `sub_type_columns` left
- gate check (not a test): `grep -rnE
  'sub_type|subtype|record_roles|union_safe|combined_claim' src/` returns
  nothing
- Existing: the whole suite under the ledger

## What Doesn't Change

- `Emit`, the two query surfaces, the faithful-read SQL builders, the
  session-zone pin, the codec (doc § What Doesn't Change).
- C1–C11, C13, C15, C16: untouched this sprint, old semantics; sprint 3
  rewrites them. No C17–C20.
- What any mode presents: no hold-back gate, no presentation choice for a new
  column (doc § What Doesn't Change → What modes present).
- The truncated tape's records relation and `ref_kind__` handling (sprint 3 /
  the derivations port).
- `tests/_support/sidecar_builder.py`: phase 2 consumes it; nothing changes it.
  A builder defect found while building the spanning fixture is reported to
  control, not patched in passing.
- The corrupter operations, the defect manifest grammar and
  `defect_manifest.schema.json` (impact code `beyond-c1-c12` stays; the
  corrupters port).
- The `discriminator-value-unobserved` notice id: it covers any `where` value
  and is not a sub-type surface.
- Example configs, recipes, dataset packs.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/reader/sidecar.py` | P1 registries + floor + accessors + descriptor attrs; P3 `subtype_values` deleted; P4 four-kind surface deleted, flat presentation keys |
| `src/fabulexa_forge/reader/errors.py` | P1 `RegistryValueError` |
| `src/fabulexa_forge/reader/__init__.py` | P1 new exports; P4 deleted exports |
| `src/fabulexa_forge/reader/records_columns.py` | P1 new identity columns, set-once `origin` / `origin_number` |
| `src/fabulexa_forge/reader/documentation.py` | P1 pinned strings |
| `src/fabulexa_forge/reader/slice_only.py` | P3 carve-out deleted |
| `src/fabulexa_forge/reader/conformance.py` | P4 old C12, C14 deleted |
| `src/fabulexa_forge/derivations/truncated_tape.py` | P1 registries; P3 carve-out; P4 ctor |
| `src/fabulexa_forge/config/models.py` | P3 sub-type fields, validators, `keys` union removed |
| `src/fabulexa_forge/errors.py` | P3 sub-type errors deleted |
| `src/fabulexa_forge/exporters/{election,populations,selection_spine,keys_init,init_annotations,slice_only}.py` | P3 one population per kind |
| `src/fabulexa_forge/exporters/dimensional/*` | P3 sub-type fan-out deleted; `init` on `role_of` |
| `src/fabulexa_forge/exporters/source/*` | P3 `sub_types` selection and gates deleted |
| `src/fabulexa_forge/exporters/base/*` | P3 sub-type gates and mixed-edge renders deleted |
| `src/fabulexa_forge/exporters/streaming/*` | P3 sub-type leaf, owner selection, `init` units deleted |
| `src/fabulexa_forge/playback/*` | P3 atom sub-type fields and stamp deleted |
| `src/fabulexa_forge/corrupters/operations/{_impact,mutate_cells,duplicate_rows}.py` | P3 undeclared-sub-type impact deleted |
| `src/fabulexa_forge/cli.py`, `streaming/mixer/scheduler.py` | P3 stale docstrings |
| `tests/reader/*`, `tests/derivations/test_truncated_tape.py` | P1–P4 per phase |
| 23 floor-migration files | P1 registries added |
| 59 sub-type test files (+ new `dimensional/test_init.py`) | P3 delete / migrate per file |
| `tests/port_ledger.yaml` | P2 reader area removed; P2–P4 reconciled |
| `docs/sprints/reader-over-registries/demos/phase_{1..4}_*.py` | one demo per phase |

## Decisions

1. **Floor-broken mode tests are fixed, not ledgered.** A floor-only spike
   newly failed 508 tests in 23 files, every one fixable by adding the three
   registries where its file builds a sidecar. Ledgering the 295 mode tests
   would blind phase 3, which deletes mode code those tests guard. The cut's
   ledgering permission stays for any test that is not a one-place fix.
2. **The phase split follows mypy's atomic units.** The reader additions
   (phase 1) and the reader-test migration (phase 2) are additive; the
   sub-type axis across `src` is one atomic phase (3) because modes share
   election and a half-removed axis fails mypy strict; the reader's four-kind
   surface (4) separates cleanly because after phase 3 only the reader and
   conformance read it.
3. **Old C12 and C14 leave in this sprint.** They read `record_roles` and
   `sub_type_columns`; `validate` returns 14 results until sprint 3 adds the
   new C12 and C17–C20. No placeholder check.
4. **`test_fixtures.py`'s conformance-fixture tests move to the conformance
   area.** `TestHistorySeries` (a "passes every check" claim, sprint 3's claim
   15) and `TestNegativeFixturesOpen` (the old negative variants sprint 3
   rebuilds, claim 16) move unchanged into `test_conformance_fixtures.py`,
   with their ledger entries. Still strict, still listed; sprint 3 owns them.
5. **`ElectionPresentationUndeclared` is kept and runs per kind.** It lived
   inside the edge union check without being a union rule; deleting the check
   would have deleted an unlisted rule.
6. **Dimensional `init` proposes every type and engine kind, in name order.**
   `record_roles.kinds()` was the old set; claim 39 names both.
7. **The `route_table` leaf is the kind.** The doc's "per-sub-type topics" do
   not exist; the leaf is the real surface.
8. **`topic_illegal` in streaming `init` is deleted.** Only a sub-type value
   could fail the topic grammar; kind names match the author pattern.
9. **The `discriminator-value-unobserved` notice keeps its id.** It covers any
   `where` value; renaming it is not a sub-type deletion.
10. **Ledger edits are one serial step per phase.** Parallel per-file agents
    never touch `tests/port_ledger.yaml`; the strict and stale-id checks name
    what the ledger step removes.
11. **No architect pass for contracts.** The reader contracts are the doc's
    reviewed § Interface Contracts; the sprint adds only test helpers and
    behavioural rules for the deletion.
12. **The baseline suite runs despite `--skip-baseline-tests`.** The brief
    asks for a recorded green baseline; it costs one 3-minute gate.

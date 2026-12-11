# Sprint: format-19-reader

## Purpose

Forge reads base-format-19 emits: it accepts the version, parses and checks each
branch's start (`forked_at`), carries that start in every export's identity, knows a
gated unit-capacity type and a multi-property shared queue, and proves on synthetic
fixtures that the format-16 to format-18 surfaces (`rate_per` origins, waiter
`acquired_delay`, `prop__capacity__open`, several `shared__` queue columns) pass
through every mode, playback and corrupt with their meaning intact. An author with a
format-19 bundle runs `validate`, `init`, `export`, `stream` and `corrupt` as before.
The published dataset catalog says plainly that no format-19 pack exists yet.

Source: `~/.claude/handoffs/fv-scope/SCOPE.md` (accepted by control 2026-12-10,
decisions D1 to D10 binding). This spec takes SCOPE's change table as its
requirements and does not restate its rationale. Sprint 2 (`format-19-examples`:
real-emit rebuild, curated configs) is separate and not planned here. The branch
`revendor-19` merges to main after sprint 2 (control).

## Scope

**Capabilities touched:**
- reader: version gate at the vendored contract's version; `BranchEntry.forked_at`;
  `QueueSpec.shared_by` as a list; `CapacitySpec.gated`; origin-form docstring gains
  `rate_per` (not `while`/`scale_by`, D3)
- conformance: C8's two `forked_at` clauses; C12's `prop__capacity__open` clause
  (not position, D11)
- companion artifacts: manifest `emit.forked_at` and the README identity line (D1)
- corrupters: engine-column contract entry for `prop__capacity__open`; regenerated
  goldens at the new version
- datasets: shipped catalog emptied with a reason; `datasets get` names the reason
- test infrastructure: fixture builder support for `forked_at` (D10), `rate_per`
  origins, gated types, list `shared_by`; one fixture module of feature worlds
- docs: architecture docs, CAPABILITIES, skills, README, a loom migration note

**Not included:** real composite emits of any kind (sprint 2, including the D7
shipping/saas one-off); curated example configs and overlays; a dataset pack (plan
§7); any branch-start cut surface (D2); parsing `while`, `scale_by` or `on_close`
(D3, D4); the C8 empty-emit finding (D8: not taken, the new clauses read only the
sidecar); the `distort_intervals` guarantee observation (filed for §4 by SCOPE § 5).

## Breaking Changes

- **Forge refuses base-format-15 bundles.** `SUPPORTED_BASE_FORMAT_VERSION` follows
  the vendored contract; an older emit is refused at the version gate (C1). Authors
  with a format-15 emit use a forge commit before the re-vendor (tag
  `base-format-15`). External contract bump: adapting is versioning, not a shim.
- **`BranchEntry` gains a required `forked_at`** (no default). Python callers that
  build one by hand (one test) pass it. Sidecars without the key are below the
  reader's floor and raise `SidecarStructureError`, like a missing `parent`.
- **`QueueSpec.shared_by` becomes `tuple[str, ...] | None`.** Nothing in `src/` reads
  it; a format-19 sidecar's list previously parsed silently as `None`.
- **Export manifests and READMEs gain `forked_at`** in the emit block (D1). Additive
  key; consumers that treat the block as closed see a new member.
- **`datasets list` shows no packs; `datasets get <name>` fails** with the stated
  reason (control ruling, SCOPE § 6). Exit codes unchanged.

## Success Criteria

- [ ] `SUPPORTED_BASE_FORMAT_VERSION` equals the vendored schema's `const`; every
      fixture emit builds and validates at it.
- [ ] `BranchEntry.forked_at` parses `null` on a root branch and an integer on a
      non-root branch; an absent key raises `SidecarStructureError`.
- [ ] C8 fails a non-root branch with null `forked_at`, a root branch with an
      integer `forked_at`, and `forked_at > slice_at`; passes `forked_at == slice_at`.
- [ ] Every export manifest's `emit` block carries `forked_at` (null on trunk, the
      integer on a non-root emit); the README identity section carries it.
- [ ] `corrupt` over a non-root emit writes a `base.json` whose branch keeps
      `forked_at`; the 145 regenerated corrupter goldens differ from the committed
      ones only in the version, `forked_at`, and the defect manifest's source digest.
- [ ] C12 passes a gated type carrying `prop__capacity__open`; fails a gated type
      lacking it, an ungated type carrying it, and a wrong `engine_written` on it.
- [ ] `null_cells` on `prop__capacity__open` declares the same contract-rule
      breakage as on `prop__capacity__retiring`.
- [ ] A `rate_per` type with numbers restarting per parent passes C19; a duplicated
      (parent, number) fails C19; `init` proposes the parent link as an FK.
- [ ] `elem__acquired_delay`, two `prop__shared__<p>` columns and the open/closed
      series reach base, source, dimensional, stream and playback output unchanged.
- [ ] Every new surface above has a mutant killed by an assertion, recorded in the
      phase commit message (file:line mutated, failing test, restored with `cmp`).
- [ ] The shipped catalog is empty with an `empty_reason` naming `datasets-v11`;
      `datasets get nhs` fails naming it.
- [ ] Docs an author or consumer reads say base format 19 and describe every change
      in "Visible to authors and consumers".
- [ ] Sprint-end `~/.claude/handoffs/control2/gate make check` green on the final tree.

## Facts the plan is written on (queried at planning, 639c6e9)

- Version constant: `src/fabulexa_forge/__init__.py:13`. The vendored schema pins
  `base_format_version` to `const` and closes the branch entry with `forked_at` in
  `required`.
- `_parse_branch` (`reader/sidecar.py:661`) is a floor parse; `parent` is the one
  nullable floor field today (`docs/architecture/reader.md` § the floor).
- Nothing in `src/` reads `BranchEntry.parent`; the only hand construction of a
  `BranchEntry` outside the reader is `tests/corrupters/operations/test_mutate_cells.py:209`.
- `_check_c8` (`reader/conformance.py:1376`) checks cardinality and data fork paths.
- C12 is presence-based for every engine-written column (`_c12_expected_engine_columns`,
  `conformance.py:1891`; `_check_c12_type_columns`). Composite's own C12 at the freeze
  tag adds `prop__capacity__open` to the expected set by presence of `open_when`
  (`packages/emitters/src/emitters/conformance.py:1426`); position is checked only in
  composite's integration test, not in C12.
- `_ENGINE_COLUMN_CONTRACT` (`corrupters/impact/contract_rules.py:77`) lists each
  capacity column's type and never-NULL flag.
- `build_emit_identity` (`exporters/companion/manifest.py:81`) feeds both the manifest
  `emit` block and `_render_emit_identity_section` (`exporters/companion/readme.py`).
  The defect manifest's `source` block carries only version and digest.
- `corrupters/base_writer.py` regenerates only `tables` and carries the rest of
  `base.json`; SCOPE § 3 layer 2 shows `forked_at: null` in every regenerated golden.
- Fixture builder: `_DEFAULT_BRANCHES` lacks `forked_at`; `OriginDecl.form` lacks
  `rate_per`; `_parent_link_props` links only `made_by`; `TypeDecl.queue` is
  `Mapping[str, str]`; `_units_props` has no gate column. Engine kinds (including
  `engine__queue` and its `waiters` element columns) are declared by the test, so
  `elem__acquired_delay` and `prop__shared__<p>` need no builder change.
- No fixture today has a `rate_per` origin, a gated type, a list `shared_by`, several
  `shared__` columns, a non-empty waiter element list, or a non-root branch (SCOPE § 3).
- `datasets/fetch.py:_resolve_entry` raises `unknown dataset ...; valid names: ` on an
  empty catalog; `DatasetManifest.empty_reason` exists and is valid only when empty.

## Contracts

Signatures and docstrings only. No parameter defaults on production code
(Principle 7); test-helper dataclass defaults are ordinary Python.

### `src/fabulexa_forge/__init__.py`

```python
SUPPORTED_BASE_FORMAT_VERSION: Final[int]
"""The one base_format_version this package interprets: the vendored
contract's (contract/base-format.schema.json pins it as `const`)."""
```

### `src/fabulexa_forge/reader/sidecar.py`

```python
@dataclass(frozen=True)
class BranchEntry:
    """One branch present in the emit.

    Attributes:
        fork_path: The @-joined fork path.
        parent: The @-joined parent path, or None for the root branch.
        forked_at: The sim_time this branch forked from its parent, the instant
            it starts at; None exactly on a root branch (C8 holds the pairing
            and forked_at <= slice_at). A floor field: the key must be present.
        slice_at: The sim_time this branch was sliced at.
        replication: The effective replication label; None when absent or
            mis-typed.
    """

    fork_path: str
    parent: str | None
    forked_at: int | None
    slice_at: int
    replication: str | None = None


def _parse_branch(raw_branch: object, branch_idx: int) -> BranchEntry:
    """Parse a single branch entry from the sidecar branches list.

    `forked_at` is a floor field like `parent`: the key must be present and its
    value an integer (not a boolean) or null. Whether null pairs with a null
    `parent`, and whether it exceeds `slice_at`, is C8's, not the floor's.

    Raises:
        SidecarStructureError: The branch is not a mapping; `fork_path` is
            missing or not a string; `parent` is missing or neither a string nor
            null; `forked_at` is missing or neither an integer nor null;
            `slice_at` is missing or not an integer.
    """


@dataclass(frozen=True)
class QueueSpec:
    """The queue of a unit-capacity type, verbatim.

    Attributes:
        discipline: Declared discipline ("fifo", "priority", "preempt").
        on_full: Declared full-queue behaviour ("queue", "reject", "reroute", "retry").
        shared_by: The properties whose values the rows sharing one queue have
            alike, in declared order; None when the queue is not shared, or when
            the member is present but not a list of strings (parses as absent,
            C1 diagnoses it).
    """

    discipline: str
    on_full: str
    shared_by: tuple[str, ...] | None


@dataclass(frozen=True)
class CapacitySpec:
    """A type's declared capacity.

    Attributes:
        form: "units" or "booking", verbatim.
        queue: The queue for form "units"; None for "booking".
        gated: True exactly when the entry carries `open_when` as an object: the
            type takes work only while a listed state of its gating lifecycle is
            under way, and its records table carries prop__capacity__open.
            A present but mis-typed `open_when` parses as absent (False).
            `open_when`'s members and `on_close` are not parsed.
    """

    form: str
    queue: QueueSpec | None
    gated: bool


def _parse_capacity(raw: Mapping[str, object], where: str) -> CapacitySpec | None:
    """Parse a type entry's `capacity` member: null, or an object at the floor.

    Adds to today's behaviour: `queue.shared_by` parses to a tuple when it is a
    list of strings; `gated` is read from the presence of an `open_when` object.
    Neither is a floor member: neither raises.

    Raises:
        SidecarStructureError: unchanged from today.
    """
```

`OriginEntry`'s docstring: `form` lists `"rate_per"`; `name`, `parent`, `link` are
present on a `rate_per` entry as on `made_by` (`step` and `copies` stay `made_by`
only). No new field (D3).

### `src/fabulexa_forge/reader/conformance.py`

```python
def _check_c8(emit: "Emit") -> CheckResult:
    """C8: Exactly one branch; each branch's start is consistent; distinct
    fork_path across all tables equals that branch.

    Clauses, each reported on its own message:
      - `branches` has exactly one entry;
      - for every entry: `forked_at` is None exactly when `parent` is None;
      - for every entry: `forked_at` is None or `forked_at <= slice_at`
        (equality conforms: an emit sliced at its fork instant);
      - every fork_path in the data is a sidecar branch's, and every sidecar
        branch's fork_path is in the data (unchanged).
    The two forked_at clauses read only the sidecar and run whatever the
    cardinality.
    """


def _c12_expected_engine_columns(
    type_entry: "TypeEntry", origins: list["OriginEntry"]
) -> dict[str, str]:
    """The engine-written columns a type's records table must carry.

    Each lifecycle's state/run/entered columns; its capacity form's block, plus
    prop__capacity__open (engine_written "capacity") when the capacity is units
    and gated; each linked origin's prop__<link> and ref_index__<link>,
    whatever the origin's form (made_by or rate_per).

    Returns:
        Column name -> the engine_written value it must carry, in schema order.
        C12 checks presence and value, not position (D11).
    """
```

### `src/fabulexa_forge/corrupters/impact/contract_rules.py`

`_ENGINE_COLUMN_CONTRACT` gains `"prop__capacity__open": ("BOOLEAN", True)`, after
`prop__capacity__retiring` (§ Engine-written columns: never NULL).

### `src/fabulexa_forge/exporters/companion/manifest.py` and `readme.py`

```python
@dataclass(frozen=True)
class EmitIdentity:
    base_format_version: int
    sidecar_sha256: str
    fork_path: str
    forked_at: int | None
    slice_at: int
    runtime: RuntimeIdentity | None


def build_emit_identity(emit: "Emit") -> EmitIdentity:
    """Compute one emit's identity facts, shared verbatim by the manifest's
    `emit` block and the README's emit-identity section. `forked_at` is the
    sole branch's, None on a root branch."""


def _emit_identity_json(identity: EmitIdentity) -> dict[str, object]:
    """The manifest's `emit` block: base_format_version, sidecar_sha256,
    fork_path, forked_at, slice_at, runtime. `forked_at` is always present,
    JSON null on a root branch (D1)."""


def _render_emit_identity_section(identity: "EmitIdentity") -> str:
    """The emit-identity facts section. Adds the line
    `- forked_at: <int>` after fork_path, or `- forked_at: none (root branch)`
    when None (D16)."""
```

### `src/fabulexa_forge/datasets/fetch.py`

```python
def _resolve_entry(manifest: "DatasetManifest", name: str) -> "DatasetEntry":
    """Look up a dataset entry by name.

    Raises:
        DatasetError: The name is not in the catalog. On a populated catalog the
            message names the valid names (unchanged). On an empty catalog that
            declares `empty_reason`, the message is
            "unknown dataset '<name>': no datasets are published; <empty_reason>".
    """
```

`src/fabulexa_forge/datasets/manifest.yaml`: `datasets: []` and one `empty_reason`
line saying no pack is published yet for the supported base format, and that the
`datasets-v11` release holds the format-15 packs for forge commits before the
re-vendor (tag `base-format-15`). The authoring comment block stays.

### `tests/_support/sidecar_builder.py` (test helper)

```python
@dataclass(frozen=True)
class OriginDecl:
    """An origin entry. `origin_id` is a value the test writes, as it writes each
    row's `origin`. `rate_while` and `scale_by` are written as the entry's
    `while` and `scale_by` on a rate_per entry (always both; `while` null when
    rate_while is None) and refused on any other form."""

    origin_id: str
    form: Literal["listed", "generated", "arrives", "made_by", "rate_per"]
    name: str | None = None
    parent: str | None = None
    link: str | None = None
    step: str | None = None
    copies: Mapping[str, str] | None = None
    rate_while: tuple[str, ...] | None = None
    scale_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class TypeDecl:
    # ... existing fields unchanged, except:
    queue: Mapping[str, object] | None = None   # shared_by is a list of property names
    open_when: Mapping[str, object] | None = None   # {"lifecycle", "states"}; units only
    on_close: Mapping[str, str] | None = None        # {"in_hand", "waiting"}; with open_when


def write_emit(...) -> None:  # signature unchanged
    """... branches: The branches list; defaults to the single trunk entry
    `{"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0,
    "replication": ""}`. A root entry (parent None) that omits `forked_at` is
    written with `forked_at: None` (the contract fixes it, D10); a non-root
    entry must state it.

    Raises:
        ValueError: (adds) a non-root branch omits forked_at; open_when without
            on_close or the reverse, or either on a type whose capacity is not
            "units"; rate_while or scale_by on an origin whose form is not
            rate_per.
    """
```

`_parent_link_props` links `made_by` and `rate_per` entries; `_units_props` takes
whether the type is gated and inserts `capacity__open` (BOOLEAN, `capacity`,
tracked, value class as `capacity__allocated`) after `capacity__retiring`;
`_type_entry` writes `open_when` / `on_close` into the capacity entry.

### `tests/_support/capacity_origin_worlds.py` (new test helper)

Three small conformant worlds, each built only through `write_emit`, each with a
documented row set the area tests assert against. No world is a real scenario.

```python
def write_gated_world(dest: Path) -> None:
    """A gated unit-capacity type (`server`, lifecycle `shift` with states
    `off` / `on`, open_when {shift: [on]}, on_close finish/stay) and a job type.
    Two servers: one opens at t1 and closes at t2 (history rows for
    capacity__open false -> true -> false), one never opens. Plus one ungated
    unit-capacity type, so C12 sees both shapes in one emit."""


def write_rate_per_world(dest: Path) -> None:
    """A parent type (`rider`, two records) and a child type (`trip`) with one
    rate_per origin entry (stream `trip_requests`, link `rider`, while null,
    scale_by []). origin_number restarts per rider: rider A's trips 0, 1, 2;
    rider B's trips 0, 1."""


def write_shared_queue_world(dest: Path) -> None:
    """Two unit-capacity types sharing one queue by two properties
    (shared_by ["zone", "skill"]); engine__queue carries prop__shared__zone and
    prop__shared__skill; its `waiters` membership carries the waiter element
    columns including elem__acquired_delay (one waiter with a non-zero delay,
    one with 0)."""
```

## Phases

Mutant discipline (all phases): each mutant is applied to the named source line,
the deciding test is run and must fail, the file is restored and proven with `cmp`
against a saved copy. The commit message lists each mutant: file:line, the change,
the failing test. A mutant that survives is a missing assertion: fix the test.

### Phase 1: Version and branches

**Delivers:** forge opens and validates format-19 emits; `forked_at` parsed, checked
by C8, carried in export identity and through corrupt; every existing fixture and
golden at the new version; the shipped dataset catalog emptied (D15).
**Demo:** a trunk emit and a non-root emit (fork_path `trunk@surge`, parent `trunk`,
forked_at 500, slice_at 1000) validate; a non-root emit with null `forked_at` and one
with `forked_at` 1200 each fail C8 with their message; a base-mode export of each
prints the manifest `emit` block and README identity lines; corrupt over the
non-root emit keeps `forked_at`; `datasets list` prints the reason.
**Contracts:** `SUPPORTED_BASE_FORMAT_VERSION`, `BranchEntry`, `_parse_branch`,
`_check_c8`, `EmitIdentity` / `build_emit_identity` / `_emit_identity_json` /
`_render_emit_identity_section`, builder `write_emit` branches default (D10),
`manifest.yaml`.
**Steps:** `source → migrate (fan-out, 3 files) → migrate (codemod: regenerate corrupter goldens) → author (6 files; includes the builder test's default-branch pin, so step file lists stay disjoint)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/__init__.py` |
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `src/fabulexa_forge/exporters/companion/manifest.py` |
| Modify | `src/fabulexa_forge/exporters/companion/readme.py` |
| Modify | `src/fabulexa_forge/datasets/manifest.yaml` |
| Modify | `tests/_support/sidecar_builder.py` |
| Modify | `tests/_support/test_sidecar_builder.py` |
| Modify | `tests/test_contract_vendored.py` |
| Modify | `tests/corrupters/operations/test_mutate_cells.py` |
| Modify | `tests/datasets/test_manifest.py` |
| Modify | `tests/corrupters/golden/` (145 cases, regenerated) |
| Modify | `tests/reader/test_sidecar.py` |
| Modify | `tests/reader/test_conformance_structural.py` |
| Modify | `tests/exporters/companion/test_manifest.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Modify | `tests/corrupters/test_base_writer.py` |
| Create | `docs/sprints/format-19-reader/demos/phase_1_branch_start.py` |

**Tests:**
- Author step (`test_sidecar_builder.py`): the default-branch pin expects `forked_at: None`.
- Migrate (`test_contract_vendored.py`): `test_schema_covers_supported_version`'s
  sample sidecar carries `forked_at: null`.
- Migrate (`test_mutate_cells.py`): the hand-built `BranchEntry` passes `forked_at=None`.
- Migrate (`test_manifest.py`): `test_load_manifest_returns_populated_catalog`
  becomes: the shipped catalog is empty and its `empty_reason` names `datasets-v11`
  and base format 15 (spelled as the reason spells it, no bare version literal in the
  test: compare against the manifest text or `SUPPORTED_BASE_FORMAT_VERSION`).
  `test_manifest_hygiene.py::test_shipped_manifest_version_agreement` passes unchanged.
- Codemod (goldens): `FORGE_REGENERATE_GOLDENS=1 uv run pytest
  tests/corrupters/test_golden_output.py`, then a scratch checker (not committed)
  compares every regenerated JSON file with `git show HEAD:<path>` as parsed JSON and
  allows exactly: `base.json` `base_format_version`, `branches[*].forked_at` added as
  null; `defects.json` `source.base_format_version` and `source.sidecar_sha256`. Any
  other difference in any file (including `run.jsonl`) halts the phase. The commit
  message records the file count per allowed difference. The suite then passes
  without the variable.
- Author (`test_sidecar.py`): root branch parses `forked_at` None; non-root parses
  500; absent key raises `SidecarStructureError` naming `forked_at`; `true` and
  `"500"` raise. Mutant: parse `forked_at` as always None → non-root test fails.
- Author (`test_conformance_structural.py`): non-root with `forked_at` 500, slice_at
  1000 passes C8; with `forked_at == slice_at` passes C8 (mutant: `<=` → `<` killed);
  non-root with explicit null fails C8 naming the clause (mutant: drop clause 1
  killed); root with an integer fails C8; `forked_at` 1200 > slice_at 1000 fails C8
  (mutant: drop clause 2 killed). Each negative asserts only C8 among C2–C20 fails
  (C1's result asserted as the schema gives it).
- Author (`test_manifest.py`): an `export` over the trunk fixture writes
  `emit.forked_at` present and null (mutant: omit the key when None, killed); over the
  non-root fixture writes 500 and `fork_path` `trunk@surge`; key order in the block is
  as the contract lists.
- Author (`test_readme.py`): the identity section has `- forked_at: none (root
  branch)` on trunk and `- forked_at: 500` on the non-root emit, after fork_path
  (mutant: drop the line, killed).
- Author (`test_base_writer.py`): `corrupt` over the non-root emit with one
  `null_cells` act writes a `base.json` whose `branches` equals the input's (mutant:
  writer drops `forked_at`, killed) and which validates apart from the declared check.
- Author (`test_sidecar_builder.py`): a non-root branch without `forked_at` raises
  `ValueError` (mutant: default it to None on every branch, killed); a root branch
  without it is written with null.
- Existing: the whole suite under the full gate.

**Gate:** full `~/.claude/handoffs/control2/gate make check` (shared surfaces: reader,
fixture builder). Develop against `uv run pytest tests/reader tests/_support
tests/exporters/companion tests/corrupters tests/datasets tests/test_contract_vendored.py
tests/test_version_literal_hygiene.py` (no gate needed).

### Phase 2: Capacity and origins

**Delivers:** the reader knows gated types and list `shared_by`; C12 holds
`prop__capacity__open`; the contract rules cover it; the builder writes `rate_per`
origins and gated types; three feature worlds prove every format-16 to format-18
surface through reader, conformance, base, source, dimensional (and `init`), stream,
playback and corrupt.
**Demo:** builds the three worlds and validates them; prints C12's message for a
gated world whose `prop__capacity__open` column is removed and for an ungated type
carrying one; prints the open/closed series of the gated server from a source-mode
versions table and a dimensional SCD-2 dimension; prints rider A's and B's
`origin_number`s and the `init` FK proposal for `trip.rider`; prints the waiter rows
with `elem__acquired_delay` and the two `shared__` columns from a base-mode export;
prints `defects.json`'s declared impact for `null_cells` on `prop__capacity__open`.
**Contracts:** `QueueSpec`, `CapacitySpec`, `_parse_capacity`, `OriginEntry`
docstring, `_c12_expected_engine_columns`, `_ENGINE_COLUMN_CONTRACT`, builder
`OriginDecl` / `TypeDecl` / `_parent_link_props` / `_units_props` / `_type_entry`,
`capacity_origin_worlds`.
**Steps:** `source → author (5 files: reader, conformance, builder, contract rules) → author (6 files: per-area pass-through)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/sidecar.py` |
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Modify | `src/fabulexa_forge/corrupters/impact/contract_rules.py` |
| Modify | `tests/_support/sidecar_builder.py` |
| Create | `tests/_support/capacity_origin_worlds.py` |
| Modify | `tests/reader/test_registries.py` |
| Modify | `tests/reader/test_conformance_structural.py` |
| Modify | `tests/reader/test_conformance_data.py` |
| Modify | `tests/_support/test_sidecar_builder.py` |
| Modify | `tests/corrupters/impact/test_contract_rules.py` |
| Create | `tests/exporters/base/test_capacity_and_origin_columns.py` |
| Create | `tests/exporters/source/test_capacity_and_origin_columns.py` |
| Create | `tests/exporters/dimensional/test_capacity_and_origin_columns.py` |
| Create | `tests/exporters/streaming/test_capacity_and_origin_columns.py` |
| Create | `tests/playback/test_capacity_and_origin_columns.py` |
| Create | `tests/corrupters/test_capacity_and_origin_targets.py` |
| Create | `docs/sprints/format-19-reader/demos/phase_2_capacity_and_origins.py` |

**Tests:**
- Reader (`test_registries.py`): `shared_by` `["zone"]` → `("zone",)`; `["zone",
  "skill"]` → `("zone", "skill")` in order (mutant: keep `_optional_str`, killed);
  absent → None; a string → None. `open_when` object → `gated` True (mutant: always
  False, killed); absent → False; a string → False. A `rate_per` origin parses with
  `form`, `name`, `parent`, `link`.
- Conformance (`test_conformance_structural.py`, `capacity_origin_worlds`): the
  gated world passes C12; with `prop__capacity__open` removed it fails C12 naming the
  column (mutant: never expect the column → the passing world fails, killed); an
  ungated type carrying it fails C12 (mutant: expect it on every units type → the
  bed world fails, killed); `engine_written` changed on it fails C12. The rate_per
  world passes C12.
- Conformance (`test_conformance_data.py`): the rate_per world passes C19; a second row with rider A's number 1 fails C19 (mutant:
  C19 key without the link → the passing world fails, killed); the link column NULL
  on a rate_per row fails C19.
- Builder (`test_sidecar_builder.py`): `capacity__open` sits after
  `capacity__retiring` on a gated type and is absent otherwise; `open_when` without
  `on_close` raises; `open_when` on a booking type raises; `rate_while` on a
  `made_by` origin raises; a `rate_per` entry writes `while` and `scale_by` always;
  a `rate_per` link gets `prop__<link>` + `ref_index__<link>`.
- Contract rules (`test_contract_rules.py`): `engine_column_contract` returns
  `("BOOLEAN", True)` for `prop__capacity__open` (mutant: entry removed, killed).
- Base (`exporters/base/...`): the gated server's `prop__capacity__open` values and
  history rows reach the output; `engine__queue` keeps both `prop__shared__zone` and
  `prop__shared__skill` with values; the `waiters` membership output carries
  `elem__acquired_delay` with the non-zero and zero values; `trip.prop__rider` and
  `origin_number` reach the output. Mutant: restrict membership element columns to the
  format-16 list at the selection site (file:line recorded), killed.
- Source (`exporters/source/...`): the open/closed series renders as versions rows
  (false → true → false) for the server that opens, one row for the one that never
  does; shared columns and waiter elements pass through. Mutant: route
  `prop__capacity__open` as untracked, killed.
- Dimensional (`exporters/dimensional/...`): an SCD-2 dimension over `server`
  carrying `capacity__open` has the three versions; `init` on the rate_per world
  proposes `trip.rider` as an FK to the rider dimension (mutant: FK proposals only for
  `made_by` origins, killed).
- Streaming (`exporters/streaming/...`): the stream carries update events for
  `capacity__open` at t1 and t2 and the waiter's `elem__acquired_delay`.
- Playback (`playback/...`): a record selection on `server` yields the open/closed
  updates; a membership selection on `engine__queue` `waiters` yields the element
  fields including `acquired_delay`; snapshot at a time between t1 and t2 reads open.
- Corrupt (`corrupters/...`): `null_cells` on `prop__capacity__open` declares the
  same checks as the same act on `prop__capacity__retiring` (assert by comparing the
  two declarations); a `mutate_cells` on a rate_per row's `origin_number` that
  collides with a sibling declares C19.
- Existing: the whole suite under the full gate. New test files → also
  `tests/test_version_literal_hygiene.py`.

**Gate:** full `~/.claude/handoffs/control2/gate make check` (shared surfaces: reader,
fixture builder). Develop against `uv run pytest tests/reader tests/_support
tests/exporters tests/playback tests/corrupters tests/test_version_literal_hygiene.py`.

### Phase 3: Docs and datasets

**Delivers:** `datasets get` names the catalog's reason; every doc an author or
consumer reads says base format 19 and describes the sprint's changes.
**Demo:** `datasets list` (text and json) and `datasets get nhs` against the shipped
manifest, printing the reason and the exit codes; then lists, for each doc row
below, the doc and the new fact it states (a grep for `forked_at`,
`prop__capacity__open`, `rate_per`, `acquired_delay`, `datasets-v11` in the named
file, failing if absent).
**Contracts:** `_resolve_entry`.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/datasets/fetch.py` |
| Modify | `tests/datasets/test_get_dataset.py` |
| Modify | `tests/test_cli_datasets.py` |
| Modify | `docs/architecture/reader.md` |
| Modify | `docs/architecture/conformance.md` |
| Modify | `docs/architecture/companion-artifacts.md` |
| Modify | `docs/architecture/bundle.md` |
| Modify | `docs/architecture/datasets.md` |
| Modify | `docs/architecture/playback.md` |
| Modify | `docs/architecture/README.md` |
| Modify | `docs/CAPABILITIES.md` |
| Modify | `README.md` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Modify | `.claude/skills/corrupt-config/SKILL.md` |
| Create | `docs/migrations/loom-base-format-19.md` |
| Create | `docs/sprints/format-19-reader/demos/phase_3_datasets_and_docs.py` |

Doc content (D18):
- `reader.md`: floor gains `forked_at` (nullable, like `parent`); `BranchEntry`,
  `QueueSpec.shared_by` (tuple), `CapacitySpec.gated` in the accessor table; origin
  forms include `rate_per`; line 144 "minted record id" → "record id (an opaque digest
  fixed at run initialization)" (SCOPE change 11).
- `conformance.md`: C8's two clauses; C12's `prop__capacity__open` clause, presence
  not position.
- `companion-artifacts.md`: the `emit` block and README identity carry `forked_at`.
- `bundle.md`: what forge reads of a branch entry; the pass-through surfaces
  (`rate_per` origins and their parent link, `prop__capacity__open`,
  `elem__acquired_delay`, several `shared__` columns).
- `datasets.md` and `README.md` § `datasets`: no format-19 pack until the next
  release; `datasets-v11` for format-15 forge commits; `get` names the reason.
- `playback.md`: links the new loom note beside the format-15 one.
- `architecture/README.md` § Status and `CAPABILITIES.md`: contract at the new
  version (version-free prose per the hygiene rule); the reader/conformance rows.
- Skills: "base-format-15" → "base-format-19" in `export-config`'s description and
  any body text; `corrupt-config` checked for format-specific wording.
- `loom-base-format-19.md` (short, as for 15): the manifest `emit.forked_at`; the
  pass-through columns a loom selection can now meet; nothing on the playback call
  surface changes.
- `CLAUDE.md`: checked; it states no format-specific fact today, so it changes only if
  this sprint makes one of its lines false (record "checked, unchanged" otherwise).

**Tests:**
- `test_get_dataset.py`: `get_dataset("nhs", ...)` on the shipped manifest raises
  `DatasetError` whose message contains the manifest's `empty_reason` (mutant: drop the
  reason from the message, killed); on a populated test catalog the message still names
  the valid names; on an empty catalog the target path is untouched.
- `test_cli_datasets.py`: `datasets get nhs` exits with today's error code and prints
  the reason; `datasets list` text and json on the shipped manifest show the reason and
  no entries.
- `tests/test_version_literal_hygiene.py` over the edited docs.

**Gate:** `uv run pytest tests/datasets tests/test_cli_datasets.py
tests/test_contract_vendored.py tests/test_version_literal_hygiene.py` (no gate
needed), plus pre-commit.

### Sprint end

- `~/.claude/handoffs/control2/gate make check` once on the final committed tree;
  record minutes and anything it caught that a phase gate missed (TRIAL.md).
- Control runs the Kafka rig on that tree (`make kafka-up`, `gate make kafka-it`,
  `make kafka-down`).
- Delivery check: each Success Criterion mapped to its deciding test (file:line) or
  listed as a gap.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Area suites run in shuffled order. Never pass `-p no:randomly`, not even while
  debugging. Every phase that adds or renames test files runs
  `tests/test_version_literal_hygiene.py`. Name each suite and its minutes in the
  phase note.
- Single tests and one-off scripts run under `timeout 300`. A longer bound (`make
  check`) needs its reason and expected end in
  `~/.claude/handoffs/forge-control/status/<session>.md` before it starts. A timeout
  is a failure to diagnose.
- `make check` and a full pytest go through `~/.claude/handoffs/control2/gate`. Never
  `flock` the lock files. Area suites, pre-commit and targeted pytest need no gate.
  This sprint runs no real emit; if one became necessary it goes through `gate
  --exclusive`, one at a time, and is a scope change for control.
- A background gate reports pytest's or make's own exit code, never a trailing
  `tee`'s or `echo`'s. Read pytest's summary line before any commit.
- Behaviour is proven on synthetic builder emits (`write_emit`,
  `capacity_origin_worlds`). Every new surface has a mutant killed by an assertion.
- Phase reviews list every file of the diff they read and cite, for each claim of the
  phase, the deciding test by file and line; source read in full. An approval
  without both is re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant edits the file and restores it, proven
  with `cmp` against a saved copy.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command.
  Never a command substitution or a path read from a file, and never chain `rm`
  after another command.
- Never write a bare base-format version literal in a test or source file. Compare
  against `SUPPORTED_BASE_FORMAT_VERSION` or the vendored contract
  (`test_version_literal_hygiene` scans `.py` and `.md`).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Check a premise against the file before writing a claim on it.
- Shipped files (docs, skills, the manifest) carry no sprint, phase, decision or
  ruling numbers.
- Do not push, merge, tag or upload. Never write `~/projects/fabulexa_composite`, its
  worktrees, or `~/projects/leos_claude_starter`. Never write the vault. No GitHub CI
  on sprint branches.

## Decisions

D1 to D10 are SCOPE's and stand. Planning decisions:

**D11. C12 holds `prop__capacity__open` by presence and value, not by position.**
Options: (a) presence and `engine_written`, like every other engine column; (b) also
its position after `prop__capacity__retiring`; (c) the whole capacity block's order.
The contract's C12 pseudocode says the records table "carries the capacity__ column
block ... with prop__capacity__open exactly when ... open_when"; forge's C12 checks no
engine column's position, and composite's own C12 at the tag adds the column by
presence only (position lives in composite's integration test). (b) would make one
column's position a C12 failure when no other is; (c) is a new check the contract
does not number. **Disagreement with SCOPE's evidence column**, which lists a
"misplaced" mutant: dropped. The builder still writes the column in schema order,
and a builder test pins it. What would change the call: a contract revision that
numbers schema order in C12.

**D12. `forked_at` is a floor field.** Options: (a) floor, like `parent` (absent
raises); (b) optional above the floor (absent → None, C1 diagnoses). (b) would make
an absent key indistinguishable from a root branch's null, so C8's pairing clause and
the manifest would both read a lie on a broken sidecar. (a) matches `parent`, the
field it pairs with.

**D13. `CapacitySpec.gated: bool`, not a parsed `open_when`.** Refines D4. Options:
(a) a boolean from `open_when`'s presence; (b) a typed `OpenWhen(lifecycle,
states)`; (c) the raw mapping. C12 reads only presence; nothing reads the gating
lifecycle or states. (b) parses members no caller reads (D3's rule); (c) carries an
untyped blob. What would change the call: a caller that needs the gating lifecycle
(an exporter labelling what drives the open series), which would parse (b) then.

**D14. `shared_by` parses to a tuple when it is a list of strings, else None.**
A string (the pre-18 shape) is mis-typed at this format and parses as absent, as the
floor rule says for optional members; C1 refuses it. An empty list parses to `()`
and C1 refuses it (`minItems`). No caller reads it today; the type is fixed so the
first reader does not inherit a silent None.

**D15. The shipped catalog is emptied in Phase 1, not Phase 3.** Control's ruling
puts the datasets work in Phase 3. The version bump makes
`test_shipped_manifest_version_agreement` fail (the v11 packs are at format 15), and
Phase 1's gate is the full `make check`, which cannot then be green; RULES forbids
silencing a test. Options: (a) move only the `manifest.yaml` change and the flip of
`test_load_manifest_returns_populated_catalog` into Phase 1, leaving `datasets get`'s
reason, its tests and the docs in Phase 3; (b) keep everything in Phase 3 and accept
a red Phase 1 gate; (c) reorder the phases. (b) breaks the gate rule; (c) puts
datasets before the reader for no reason. (a) changes when, not what. **Reported to
control** as a placement change to a ruling in the brief; the plan is written with
(a).

**D16. The README renders a root branch's start as `none (root branch)`.** Options:
(a) `none (root branch)`; (b) `null`; (c) omit the line on trunk. (c) contradicts D1
(always present). (b) is JSON vocabulary in prose. (a) matches the section's existing
`runtime: none declared` and tells a student why it is empty. The manifest carries
JSON null.

**D17. The format-16 to format-18 fixtures are three worlds in one support module.**
Options: (a) one module `tests/_support/capacity_origin_worlds.py`, three writers,
shared by every area's test; (b) a fixture per test file; (c) one world carrying
every feature. (b) duplicates the same declarations six times and lets them drift;
(c) couples unrelated features, so one failing clause hides another. (a) keeps each
world small and each area test asserting against one documented row set.

**D18. The canonical docs ship in this sprint, in Phase 3's Files table.** The
create-sprint skill moves architecture-doc updates to a commit after archival;
the control brief requires every change to what an author or consumer reads to update
the canonical docs in the sprint. The brief wins.

**D19. Pass-through surfaces are mutation-tested at the place forge would pin a
format-15 shape.** Where forge changes no code (waiter elements, shared columns, the
`rate_per` link in `init`, the open series in exporters), the killed mutant
restricts the generic code to the old shape: a fixed element-column list, an FK
proposal filtered to `made_by`, a column routed by name rather than by
`temporal_class`. That is the regression these surfaces could actually suffer.

**D20. Golden re-bless is checked, not trusted.** The regenerated goldens are
compared as parsed JSON with the committed ones and only the four named differences
are allowed; the checker lives in scratch and its counts go in the commit message.
SCOPE § 3 predicts two keys in `base.json`; the defect manifest's `source` block also
moves (version and the digest of the changed `base.json`), so it is allowed by name.

D8's C8 empty-emit finding is not taken: the new clauses read only the sidecar and
do not touch the data clause that finding is about.

## What Doesn't Change

- No branch-start cut surface in playback, incremental, windows or export (D2).
- `rate_per`'s `while` / `scale_by` and capacity's `on_close` are not parsed (D3, D4).
- Exporters, playback, derivations, streaming and corrupter operations get no code
  change: every new column passes through by the sidecar (SCOPE change table). If a
  pass-through test fails, that is a finding for control, not a licence to add a
  name-keyed branch.
- C19, C20 and every check other than C8 and C12 are unchanged.
- The defect manifest's format (`defect_manifest_version`) is unchanged; only its
  `source` values move with the input.
- Curated example configs, overlays, `docs/examples/*`, `tools/merge_gate.py` and the
  dataset pack builder are sprint 2's or §7's.
- `contract/` is not edited (verbatim copy, commit 639c6e9).
- `docs/migrations/loom-base-format-15.md` stays; the new note sits beside it.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/__init__.py` | Version constant at the vendored contract's version |
| `src/fabulexa_forge/reader/sidecar.py` | `BranchEntry.forked_at` (floor); `QueueSpec.shared_by` tuple; `CapacitySpec.gated`; origin docstring |
| `src/fabulexa_forge/reader/conformance.py` | C8 `forked_at` clauses; C12 `prop__capacity__open` |
| `src/fabulexa_forge/corrupters/impact/contract_rules.py` | `prop__capacity__open` contract entry |
| `src/fabulexa_forge/exporters/companion/manifest.py` | `EmitIdentity.forked_at`; `emit` block key |
| `src/fabulexa_forge/exporters/companion/readme.py` | README identity line |
| `src/fabulexa_forge/datasets/manifest.yaml` | Empty catalog with `empty_reason` |
| `src/fabulexa_forge/datasets/fetch.py` | `get` names the empty catalog's reason |
| `tests/_support/sidecar_builder.py` | `forked_at` default (D10); `rate_per`; gated types; list `shared_by` |
| `tests/_support/capacity_origin_worlds.py` | New: gated, rate_per, shared-queue worlds |
| `tests/_support/test_sidecar_builder.py` | Default pin; non-root guard; new declaration nets |
| `tests/test_contract_vendored.py` | Sample sidecar carries `forked_at` |
| `tests/corrupters/operations/test_mutate_cells.py` | `BranchEntry(forked_at=None)` |
| `tests/corrupters/golden/` | 145 cases regenerated (checked diff) |
| `tests/corrupters/test_base_writer.py` | Non-root round-trip keeps `forked_at` |
| `tests/corrupters/impact/test_contract_rules.py` | Open column's contract |
| `tests/corrupters/test_capacity_and_origin_targets.py` | New: open-column and rate_per declarations |
| `tests/reader/test_sidecar.py` | `forked_at` parse |
| `tests/reader/test_registries.py` | `shared_by`, `gated`, `rate_per` parse |
| `tests/reader/test_conformance_structural.py` | C8 clauses; C12 open column and rate_per links |
| `tests/reader/test_conformance_data.py` | C19 over rate_per numbering |
| `tests/exporters/companion/test_manifest.py` | `emit.forked_at` |
| `tests/exporters/companion/test_readme.py` | Identity line |
| `tests/exporters/base/test_capacity_and_origin_columns.py` | New: base pass-through |
| `tests/exporters/source/test_capacity_and_origin_columns.py` | New: source pass-through |
| `tests/exporters/dimensional/test_capacity_and_origin_columns.py` | New: SCD-2 + `init` FK |
| `tests/exporters/streaming/test_capacity_and_origin_columns.py` | New: stream pass-through |
| `tests/playback/test_capacity_and_origin_columns.py` | New: playback pass-through |
| `tests/datasets/test_manifest.py` | Shipped catalog empty with reason |
| `tests/datasets/test_get_dataset.py` | `get` names the reason |
| `tests/test_cli_datasets.py` | CLI `list`/`get` on the empty catalog |
| Docs (Phase 3 table) | reader, conformance, companion-artifacts, bundle, datasets, playback, architecture README, CAPABILITIES, README, two skills, new loom note |
| `docs/sprints/format-19-reader/demos/phase_{1,2,3}_*.py` | Phase demos |

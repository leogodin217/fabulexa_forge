# Sprint: ledger-and-fixture-builder

## Purpose

Make the `base-format-15` branch's test jobs green and give every later port a way
to build format-15 test emits: the version literal moves to 15, a checked-in ledger
of strict expected failures carries every test that fails until its area is
ported, and the fixture builder writes both files of a fixture emit from type
declarations. A port author then writes `write_emit(dest, types=[...],
rows={...})` and gets a schema-valid, catalog-consistent emit, and removes the
ledger entries of the tests the port fixes.

Design: `docs/architecture/pending/reader-over-declared-types.md` (cited as "the
doc"), § The fixture builder, § The port ledger, and § Interface Contracts →
Fixture builder / Port ledger. Doc 1's cut: `docs/sprints/reader-over-declared-types-cut.md`
(this sprint decides claims 1–13 and 17–22).

## Scope

**Capabilities touched:**
- test infrastructure: the port ledger; the fixture builder (format-15 sidecar and DuckDB)
- reader: the supported-version literal only (the reader's own changes are the next sprint)

**Not included:** every reader, conformance, config, election, mode, playback,
derivations and corrupter change (sprints 2 and 3 of the cut); migrating any
caller of `write_emit` other than the builder's own tests; the spanning fixture
(sprint 2 builds its positive form, sprint 3 its negatives).

## Breaking Changes

- `SUPPORTED_BASE_FORMAT_VERSION` becomes 15. The reader refuses every format-13
  emit; every test that opens one fails and is ledgered.
- `write_emit` takes declarations (`types`, `lifecycles`, `engine_kinds`, `rows`,
  `branches`, `extra`, `defect`, `base_format_version`) instead of a raw `tables`
  list and the `surface` / `schema_valid` / `records_shape_valid` flags, and now
  writes `run.duckdb` as well as `base.json`. Every existing caller fails at call
  time, inside a ledgered test; each port migrates its own callers.

## Success Criteria

- [ ] `flock ~/.claude/handoffs/control2/gate.lock make check` is green on the sprint branch, with the ledger in force
- [ ] A second full run with a different `pytest-randomly` seed is green (the seed is order-stable)
- [ ] Every ledger rule (claims 17–22) has a passing pytester test
- [ ] A test builds a format-15 emit with a lifecycle, a unit capacity, a `made_by` origin and an engine kind with an any-kind reference through `write_emit` alone, and both files agree (columns, DDL, row counts)
- [ ] The builder imports only `SUPPORTED_BASE_FORMAT_VERSION` from `fabulexa_forge`
- [ ] The ledger has no `fixture-builder` area at sprint end

## Contracts

### Version literal

`src/fabulexa_forge/__init__.py`: `SUPPORTED_BASE_FORMAT_VERSION = 15` (the vendored
contract's version). No other `src` change.

### Port ledger

The hook is the doc's `pytest_collection_modifyitems` contract, implemented as a
pytest plugin module and registered from a new top-level `tests/conftest.py`
(`pytest_plugins = ["_support.port_ledger", "pytester"]`).

```python
# tests/_support/port_ledger.py

@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(
    session: pytest.Session,
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """
    Mark every ledgered test as a strict expected failure; refuse stale entries.

    Reads `<rootpath>/tests/port_ledger.yaml`: a mapping of area name to a list
    of node ids, as pytest prints them relative to the rootdir. Every collected
    item whose node id is listed gets `pytest.mark.xfail(strict=True,
    reason="awaits the <area> port")`. `tryfirst` makes this run before the
    keyword, marker and `--deselect` filters, so those filters never make an id
    stale.

    A file is collected whole when it lies under a session argument that names
    a file or directory (no `::`), is not narrowed by a node-id argument, and
    yielded at least one item. A file that yielded no item (ignored, or not
    under any argument) was not collected; a listed id there has no effect.

    Under `--lf` (`config.getoption("lf")`), pytest has already narrowed
    `items`, so the stale-id check is skipped and only the marking runs.

    Args:
        session: The pytest session.
        config: The pytest config.
        items: The collected items, marked in place.

    Raises:
        pytest.UsageError: The ledger file is missing or is not a mapping of
            area name to a list of node-id strings; an id is listed twice; a
            listed id names a file that does not exist; or a listed id's file
            was collected whole and did not yield it. The message names the
            area and the id.
    """
```

Ledger file `tests/port_ledger.yaml`: one top-level key per area, each a list of
quoted node ids sorted by id; areas in the order of the table below; a header
comment naming the doc's § The port ledger. Area of a test, by its path:

| Path | Area |
|---|---|
| `tests/reader/test_conformance_*.py` | `conformance` |
| `tests/reader/` (every other module) and root modules that are not `test_cli*.py` | `reader` |
| `tests/_support/` | `fixture-builder` |
| `tests/exporters/dimensional/` | `dimensional` |
| `tests/exporters/source/` | `source` |
| `tests/exporters/base/` | `base` |
| `tests/exporters/streaming/` | `streaming` |
| `tests/exporters/companion/` | `companion` |
| `tests/exporters/*.py` (election, keys, notices, query spec, supplements, date dimension, base relations) | `exporters` |
| `tests/playback/` | `playback` |
| `tests/derivations/` | `derivations` |
| `tests/incremental/` | `incremental` |
| `tests/corrupters/` | `corrupters` |
| `tests/writers/` | `writers` |
| `tests/test_cli*.py` | `cli` |
| `tests/recipes/` | `recipes` |
| `tests/datasets/` | `datasets` |
| `tests/integration/` | `integration` |
| `tests/config/`, `tests/compare/`, `tests/qa/` | `config`, `compare`, `qa` |

The planning run at the branch tip had 2,692 of 6,461 tests failing or erroring,
in every area above except config, compare and qa; the seed run at literal 15 is
authoritative. A failing test whose path matches no row stops the
seeding: report it.

### Fixture builder

The doc's § Interface Contracts → Fixture builder is the contract: `TemporalClass`,
`StateDecl`, `LifecycleDecl`, `OriginDecl`, `TypeDecl`, `EngineKindDecl`, `Defect`,
`reference_columns`, `any_kind_reference_columns`, `write_emit`, with the rules of
§ Semantics → The fixture builder (derived vs. written, lifecycle order, default
temporal pair, construction nets, independence, negative fixtures). These
clarifications bind:

- **Kept, unchanged:** `UNSUPPORTED_VERSION_SENTINEL`, `prop_column` (its
  `temporal_class` typed by the builder's own `TemporalClass`), `enum_options`,
  `KeySpaceClass`, `key_space`, `partition_key`. Other test modules import all
  six; none may disappear.
- **`identity_column(name, duckdb_type)`** keeps its signature and accepts
  exactly `fork_path`, `record_id`, `record_index`, `origin`, `origin_number`,
  `join_index`, `ref_kind__<name>` and `ref_index__<name>`; anything else is a
  `ValueError`. The previous accepted set is a subset, so no module-level call
  in the tree starts raising at import.
- **Independence:** the module imports nothing from `fabulexa_forge` but
  `SUPPORTED_BASE_FORMAT_VERSION`. It loads `contract/base-format.schema.json`
  itself (path resolved from the module's own location), not through
  `fabulexa_forge.reader._schema`; it no longer reuses the reader's C5 check or
  taxonomy. Its column order and attributes come from its own reading of
  `contract/base-format.md` § Records-category tables (schema order, engine-written
  columns, origin columns, lifecycle columns, references), § Membership-category
  tables (prefix, which collections) and § Type and lifecycle registries.
- **Default branches** are `[{"fork_path": "trunk", "parent": None, "slice_at": 0,
  "replication": ""}]` — the schema requires `replication`, and the trunk's is `""`.
- **Derived attributes the contract fixes:** a parent link is `references:
  <parent>`, `immutable: true`, never `required`; `prop__run__<L>` is `required:
  true`; `prop__capacity__queue` is `references: "engine__queue"` with a
  `ref_index__capacity__queue` sibling; a `ref_index__` of an engine-written
  column carries its sibling's `engine_written`; a type's membership tables carry
  `engine_written` (`roles`, `capacity`, `booking_supply`, `presence`); an engine
  kind's records table carries its `description` and `engine_owned: true`, a
  type's `engine_owned: false`; no engine kind table or column carries
  `engine_written`.
- **DuckDB:** one `CREATE TABLE` per sidecar table with the sidecar's column
  names and types in order (no `NOT NULL`), rows inserted by column name, in the
  order given. `history` always exists with its six columns. A table absent from
  `rows` is created empty and its `rows` is 0.

## Phases

### Phase 1: Port ledger and the version literal

**Delivers:** The version literal at 15; the ledger plugin and its pytester tests;
the ledger seeded from a full run at 15 plus the two Kafka ids from CI. `make check`
goes green.
**Demo:** Prints the ledger's per-area counts, then runs one ledgered reader test
file in a subprocess and shows its tests reported `xfailed` with reason "awaits
the reader port", and runs pytest against a scratch ledger carrying a stale id to
show the collection-time refusal naming it.
**Contracts:** Version literal; Port ledger.
**Steps:** none (single implementer)

**Deleted, not ledgered:** the five `tests/test_contract_vendored.py` tests whose
subject the vendored contract removed — `test_sidecar_without_record_roles_validates`,
`test_sidecar_with_well_formed_record_roles_validates`,
`test_sidecar_with_bare_string_only_record_roles_validates`,
`test_sidecar_without_sub_type_columns_validates`,
`test_sidecar_with_well_formed_sub_type_columns_validates` (the doc: a test of a
deleted capability is deleted with it, never ledgered). The module's other tests
stay; `test_schema_covers_supported_version` passes once the literal is 15.

**Seeding (run once, in this phase, after the literal moves, the five tests are
deleted, and the plugin is in place with an empty ledger):**
1. `flock ~/.claude/handoffs/control2/gate.lock uv run pytest --randomly-seed=1 --tb=no -q -rfE > <scratch>/seed.log`
   — every node id on a `FAILED` or `ERROR` summary line goes into the ledger
   under its area (strip the ` - <message>` suffix). Use the summary lines, not
   junit classnames, which do not give node ids; `--tb=no` matters — full
   tracebacks run to ~500 MB.
2. Add the two Kafka ids that fail against a broker (CI run 46659578718, which
   cannot be reproduced here without docker), under `integration`:
   `tests/integration/kafka/test_kafka_cli.py::TestKafkaCliDebezium::test_debezium_delivers_full_stream`
   and `tests/integration/kafka/test_kafka_cli.py::TestKafkaCliJsonl::test_jsonl_delivers_full_stream`.
3. `flock ~/.claude/handoffs/control2/gate.lock make check` — green.
4. `flock ~/.claude/handoffs/control2/gate.lock uv run pytest --randomly-seed=1515` — green. A test that passes in one order and fails in another is not ledgered: report it to control (pre-existing flake), do not silence it.
The seed script lives in scratch, not the repo.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/__init__.py` |
| Modify | `tests/test_contract_vendored.py` |
| Create | `tests/conftest.py` |
| Create | `tests/_support/port_ledger.py` |
| Create | `tests/port_ledger.yaml` |
| Create | `tests/_support/test_port_ledger.py` |
| Create | `docs/sprints/ledger-and-fixture-builder/demos/phase_1_port_ledger.py` |

**Tests** (`tests/_support/test_port_ledger.py`, pytester, each writing its own
`tests/port_ledger.yaml` and test files into the pytester dir and running with
`-p _support.port_ledger`):
- A listed test that fails reports `xfailed`, reason "awaits the <area> port"; the run exits 0
- A listed test whose fixture raises in setup reports `xfailed`
- A listed test that passes fails the run with `XPASS(strict)`
- A listed id whose file does not exist: the session errors at collection, the message naming the id
- A listed id in a file collected whole (by directory, and by file path) that has no such test: collection error naming the id
- A listed id in a file narrowed by node id to another test: no error, the narrowed test runs normally
- A listed id in a file not collected (another file passed as the argument): no error
- `-k`, `-m` and `--deselect` each excluding the listed test: no error, exit 0
- `--lf` after a run where the listed test failed: it is still marked xfail; a stale id in the ledger raises no error
- An id listed twice, and a ledger that is not an area→list mapping: usage error
- An unlisted failing test still fails the run
- Existing tests: the whole suite under the seeded ledger (the phase gate)

### Phase 2: Fixture builder over declarations

**Delivers:** `tests/_support/sidecar_builder.py` rewritten to the doc's contract:
`write_emit` derives both files from `TypeDecl` / `LifecycleDecl` /
`EngineKindDecl` and named rows; `reference_columns`, `any_kind_reference_columns`
and `Defect` are new; the module is independent of the reader. Its own tests are
rewritten and their old ledger entries removed.
**Demo:** Builds one emit with a dimension type and a fact type, a lifecycle with
terminal and occupying states, a unit-capacity type with `engine__queue`, a
`made_by` origin with a parent link and `copies`, and an engine kind with an
any-kind reference and a collection; prints the `types` / `lifecycles` /
`engine_kinds` registries, each records table's column list from `base.json`
beside its DuckDB `DESCRIBE`, and the row counts; then shows one construction net
refusing a row with a missing column, naming the table and column.
**Contracts:** Fixture builder.
**Steps:** `source → author (1 file)`

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/_support/sidecar_builder.py` |
| Modify | `tests/_support/test_sidecar_builder.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/ledger-and-fixture-builder/demos/phase_2_fixture_builder.py` |

**Tests** (`tests/_support/test_sidecar_builder.py`, rewritten; assertions read the
written `base.json` and `run.duckdb` directly — `tests/_support/duckdb_introspect.py`
for the catalog — never the reader):
- A minimal emit (one dimension type, one `listed` origin, one property, one row) writes both files; the sidecar validates against the vendored schema; DuckDB tables, column names and types equal the sidecar's, in order; `rows` equals the inserted count; `surface` is `"published"`; branches is the default trunk entry with `replication: ""`
- Records column order for a type with two lifecycles, unit capacity, two `made_by` origins (declared out of origin-id order) and author properties including a fixed reference: prefix, lifecycle blocks in the `lifecycles` argument's order, capacity block, parent links by `position`, properties with `ref_index__` siblings
- `presentation_id_type` puts `presentation_id` at slot 3
- Booking capacity renders the seven booking columns in contract order with their default pairs and `engine_written: "booking_supply"`
- Each row of the default temporal-pair table, as written to the sidecar
- `temporal_overrides`: an overridable column is replaced; refused for `state__<L>` / `run__<L>` / `capacity__units` / `capacity__queue`, for a parent link to `tracked`, for an unknown or author property, and for a pair breaking an implication
- An engine kind's records columns are the prefix plus its declared columns in order; its table has `engine_owned: true` and its `description`; no `engine_written` anywhere on it
- `any_kind_reference_columns` yields `prop__` / `ref_kind__` / `ref_index__` with `references_kind_column` and sorted `references_kinds`; both reference constructors refuse a pair breaking an implication
- Registries: `types` entries (key defaulting to name, role, lifecycles, collections, origins keyed by origin id with `position`, capacity with queue), `lifecycles` entries (subject derived from the listing type, states with `deactivates_record` only where given), `engine_kinds` entries (collections from `element_columns` key order); every object's keys sorted
- Type collections, in schema order: `roles__bound` / `roles__output` with a lifecycle, `capacity__holders` for units, the two booking collections for booking, `presence__claims` with an occupying state; each has a membership table with the five-column prefix then its element columns, `record_kind`, `property`, `engine_owned`, `engine_written`
- `enum_domains`: the derived `state__<L>` entry lists the states in order, merged with a test-supplied entry for another property of the same kind; a supplied entry for the derived pair is refused
- Row values, `record_index`, `origin` and `ref_index__` included, are stored exactly as given (no derivation)
- Construction nets, one test each, each asserting the message names the item: missing column; unknown column; undeclared table; name outside the author pattern; lifecycle listed by no type and by two; out-of-order `TypeDecl.lifecycles`; `made_by` parent undeclared; reference target undeclared; `element_columns` keys unequal to the derived collections; each reserved `extra` member
- `Defect`: a sidecar transform is applied before writing; a database transform after; `schema_valid=False` skips schema validation only (the construction nets still run); a schema-breaking defect without it raises `jsonschema.ValidationError`
- The version-gate form: `base_format_version=UNSUPPORTED_VERSION_SENTINEL` with a `schema_valid=False` defect writes that version
- `prop_column` and `identity_column`: the implication refusals, and the accepted identity names (each of the eight) and a refused one
- Independence: an AST read of the module finds no `fabulexa_forge` import but `SUPPORTED_BASE_FORMAT_VERSION`
- Existing tests: the whole suite under the ledger; the old `test_sidecar_builder.py` ids are removed from the ledger and the `fixture-builder` area is gone

## What Doesn't Change

- Every `src/` module except the version literal: the reader still parses the format-13 shape and fails on format-15 sidecars, which is why its tests are ledgered until sprint 2.
- Every caller of `write_emit` outside `tests/_support/test_sidecar_builder.py` (including `tests/_support/slice_emit.py`, `tests/reader/_emit_helpers.py`, `tests/reader/_fixtures_build.py`): left on the old call shape, failing at call time inside ledgered tests. Each port migrates its own.
- `tests/_support/duckdb_introspect.py`, `tests/_support/notices.py`.
- `.github/workflows/*`, `Makefile`, `pyproject.toml`: CI already runs `make check` and `make kafka-it`; the ledger plugin needs no new dependency.
- No test is skipped, deselected or marked any way but through the ledger.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/__init__.py` | `SUPPORTED_BASE_FORMAT_VERSION` 13 → 15 |
| `tests/test_contract_vendored.py` | Five tests of the removed `record_roles` / `sub_type_columns` schema members deleted |
| `tests/conftest.py` | New; registers the ledger plugin and `pytester` |
| `tests/_support/port_ledger.py` | New; the ledger hook |
| `tests/port_ledger.yaml` | New; the seeded ledger; phase 2 drops the `fixture-builder` area |
| `tests/_support/test_port_ledger.py` | New; pytester tests of every ledger rule |
| `tests/_support/sidecar_builder.py` | Rewritten to the declaration builder |
| `tests/_support/test_sidecar_builder.py` | Rewritten for the new builder |
| `docs/sprints/ledger-and-fixture-builder/demos/phase_1_port_ledger.py` | New demo |
| `docs/sprints/ledger-and-fixture-builder/demos/phase_2_fixture_builder.py` | New demo |

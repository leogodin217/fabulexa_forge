# Sprint: dimensional-init-and-gates

Sprint 3 of 3 of Doc 2's cut (`docs/sprints/dimensional-over-declared-types-cut.md`,
row 3, claims marked S3). Design: `docs/architecture/pending/dimensional-over-declared-types.md`
(cited as "the doc"; its claims are cited by number). The input contract is
`contract/base-format.md` (cited as "the contract").

## Purpose

`fabulexa-forge init` proposes a dimensional config from what the emit declares —
one stub per type, a journey fact per lifecycle, a commented stub per engine kind
whose name the author supplies, and reference edges offered as candidates that
follow the target's role — and the QA gates the payoff slice runs work on a
format-15 dimensional dataset. An author runs `init`, exports the active part
unedited, names the engine-kind tables they keep, adds a filtered dimension, and
gates the result with `tools/qa/run_gates.sh`.

## Scope

**Capabilities touched:**
- dimensional: `init` rebuilt from the `types`, `lifecycles`, `engine_kinds` and
  origin registries (the doc's § `init` proposal): stub order and names, journey
  facts, commented engine-kind stubs, proposed columns, `origin` on multi-origin
  types, edge and membership-reference-field candidates by target role, name
  collisions; `reference_fields` made public in `fk.py` for `init` to share
- qa-tooling: the refs and trace gates on format 15 — no per-sub-type election
  branch, the elected surface from the `keys` entry alone, and a tracked any-kind
  reference's history domain compared by its id portion, recognised from
  `base.json`
- test-infrastructure: the CLI `init` tests rebuilt over `write_emit` (35 ledger
  ids leave the `cli` area); the five QA gates run as a test on DuckDB exports of
  the spanning fixture; `_spanning.py` exposes its config's YAML text

**Ledger ids this sprint takes** (all in the `cli` area; the `dimensional` area is
already empty): every `tests/test_cli_init.py` id except
`test_mode_source_dispatches_to_source_engine`,
`test_mode_streaming_dispatches_to_streaming_engine` and
`test_mode_streaming_no_records_kind_returns_1`, which are the source and streaming
ports' (cut § Ledger entries). That is 35 ids. Any other ledgered test that starts
passing is removed too (the doc's Decision 11).

**Not included:**
- The payoff slice (control runs it after acceptance). This sprint does **not**
  write `docs/examples/security-logs/dimensional.yaml` or
  `docs/examples/security-logs/expected-empty.yaml`: the cut assigns them to the
  slice (cut § What sprint 3 leaves for the payoff slice; the doc's Decisions 16
  and 24).
- The source and streaming `init` engines, and `tests/exporters/test_keys_init.py::
  test_propose_and_render_matches_all_three_mode_engines` (it calls all three
  engines; stays ledgered for their ports).
- `docs/architecture/*` promotion of the pending doc (after acceptance, separately).

## Breaking Changes

- `generate_init_config` output changes shape (the doc's § `init` proposal). No
  caller parses it except tests; the CLI writes it verbatim. Engine-kind stubs are
  now commented out (Decision 14 of the doc: no active engine-kind table).
- `fk._reference_fields` becomes `fk.reference_fields` (internal rename; callers
  updated).
- `tools/qa/refs_resolve.py` and `tools/qa/trace_domain.py` drop their
  per-sub-type (`keys` map) branches; the config grammar admits only a scalar
  `keys` entry (`keys: dict[str, KeySurface]`), so no valid config reaches them.

## Success Criteria

- [ ] `init` on the spanning fixture writes, in order, the `keys` block, each type's
      stub followed by its journey facts, then a commented stub per engine kind; no
      active table name contains `__` (claims 52–56).
- [ ] Proposed columns, `origin`, candidates and collisions follow the doc's tables
      (claims 57–63).
- [ ] The active part of `init`'s output on the spanning fixture exports to DuckDB
      and CSV without error, identically across two runs (claims 64, 65).
- [ ] `tests/test_cli_init.py` builds every emit through `write_emit`; its 35
      dimensional ids are out of the ledger; the `dimensional` area stays absent
      (claims 66, 67).
- [ ] The refs gate passes on a filtered-dimension FK and fails on a dangling one;
      the trace gate passes on a type-2 dimension versioning a tracked any-kind
      reference and fails on a fabricated id; both read the elected surface from
      `keys` alone (claims 69–71).
- [ ] `tools/qa/run_gates.sh` reports PASS on all five gates for a DuckDB export of
      the spanning fixture with `spanning_dimensional_config()`, and of a
      second-scale builder emit with `init`'s unedited proposal (the cut's S3 gate;
      Decision 8), decided by a test.
- [ ] `~/.claude/handoffs/control2/gate make check` green at every phase.

## Gates (every phase)

Run in order from the worktree; any non-zero exit is red. `P` is
`state.yaml:current_phase`, the phase being gated.

1. `uv run pytest tests/exporters/dimensional/test_spanning_fixture.py tests/exporters/dimensional/test_spanning_fk_closure.py -q -p no:randomly`
   — the spanning fixture stays conformant (all nineteen checks, C12's booking
   clause) and every non-`NULL` FK of its config is a key of its destination
   (claim 21). Targeted; no lock.
2. No `dimensional` key in `tests/port_ledger.yaml` (claim 66's area clause; the
   cut's "S2's end and after").
3. From phase 2: `~/.claude/handoffs/control2/gate uv run pytest tests/qa -q -p no:randomly`
   — the gate tools' own tests, including the five-gate run (the cut's S3 gate). It
   runs `tools/qa/run_gates.sh`, so it goes through the gate script.
4. `~/.claude/handoffs/control2/gate make check` — lint, mypy strict over `src`, the
   whole suite with the ledger in force (exactly CI's job).

**Read the gate before any commit:** make's own exit code (never a trailing `echo`'s)
and pytest's final summary line. Non-zero exit, any XPASS(strict), a stale-id
collection error, or a failed/error count is red; nothing commits on red, fixes
included; a fix commits only after a fresh gate on the fixed tree. Record make check's
summary line in the phase report. Every heavy run (`make check`, a full
`uv run pytest`, `tools/qa/run_gates.sh` or a test that runs it) goes through
composite control2's gate script, `~/.claude/handoffs/control2/gate <command>`, with
`run_in_background`: it runs up to three long suites at a time and waits for a free
slot. Never `flock` the lock files directly (a plain `flock gate.lock` queues behind
composite's exclusive runs). Pre-commit and targeted pytest of a few files need no
gate.

## Rules for every agent of this sprint

- **Phase review reads the code.** Each phase review reads the phase's whole diff
  (`git diff` against the phase's starting commit) and, for every claim the phase
  serves (§ Phases, "Claims"), names the test that decides it with `path:line`, or
  states the gap. A review that has not opened the changed source is not a review.
- **Ledger edits.** A test rebuilt so it passes has its id removed from
  `tests/port_ledger.yaml`; a test deleted or renamed has its old id removed (a stale
  id fails collection). Only the step whose `files` lists `tests/port_ledger.yaml`
  edits it. A ledgered test in another area that starts passing (XPASS strict) is
  removed and listed in the phase report (the doc's Decision 11).
- **Fixture rule.** Every emit is built with `_support.sidecar_builder.write_emit`
  from `TypeDecl` / `LifecycleDecl` / `EngineKindDecl` / `OriginDecl` declarations:
  the spanning fixture (`exporters.dimensional._spanning.write_dimensional_spanning`,
  witness rows in its module docstring) where it has the input, a test-local
  `write_emit` emit otherwise. No test writes a `run.duckdb` table or a `base.json`
  by hand; `_emit_fixtures.py`'s `_create_ddl` / `_table_spec` / `build_test_emit`,
  `exporters.source._source_fixtures` and `recipes._recipe_fixture.build_recipe_emit`
  are not used by any dimensional case this sprint rebuilds. A QA-gate test may
  mutate an **export output** (the dataset, never the bundle) to make a negative
  case. A test whose subject is a deleted capability is deleted, never ledgered; a
  rebuilt test keeps its intent, renamed from the four-kind vocabulary (`flat`,
  `discriminator`, `actor`, …) where its name carried it.
- **Version literal.** Never write a bare base-format version literal (e.g. `15`) in
  a test or source file; compare against `SUPPORTED_BASE_FORMAT_VERSION` or the
  vendored contract. `test_version_literal_hygiene` refuses it.
- **QA tools stay data-only.** `tools/qa/*.py` import only `duckdb`, `yaml` and the
  stdlib, never `fabulexa_forge`. Their tests run them as subprocesses, judged on
  exit code and JSON report, as `tests/qa/test_zero_rows.py` does.
- **rm.** Only a literal path typed out, or `"${VAR:?}"` of a variable set in the
  same command; never a command substitution, a path read from a file, or chained
  after another command.
- **Gate script.** Every `make check`, full `uv run pytest`, `tools/qa/run_gates.sh`
  (or a test that runs it) goes through `~/.claude/handoffs/control2/gate <command>`;
  anything that runs a composite example world uses
  `~/.claude/handoffs/control2/gate --exclusive <command>`. Never `flock` the lock
  files directly. Pre-commit and targeted pytest of a few files need no gate. Never write
  `~/projects/leos_claude_starter` or anything under `~/projects/fabulexa_composite`.

## Decisions (planning)

1. **Two phases: `init`, then the gates.** The five-gate run exports `init`'s
   proposal, so the gates phase follows `init`.
2. **Phase 1 is a three-step pipeline.** The source rewrite, the engine-level claim
   tests and the 1183-line CLI test rebuild each read the sidecar builder and the
   proposal shape; fresh contexts keep each within one window. The CLI step owns the
   ledger edit.
3. **Claims 52–65 are decided at the engine** (`generate_init_config`, in
   `tests/exporters/dimensional/test_init.py`). `tests/test_cli_init.py` keeps its
   CLI subjects (file/stdout, `main` dispatch, `--mode`, stderr notices, the scenario,
   table and column annotations, census evidence, the `presentation_keys` advisory,
   determinism through the CLI), rebuilt over `write_emit` with assertions updated
   to the new proposal.
4. **Four CLI tests are rewritten to the new rules and renamed** (old ids leave the
   ledger): `test_bare_fact_no_discriminator_proposes_single_stub` →
   `test_fact_type_proposes_fact_stub`;
   `test_bare_fact_no_discriminator_has_fk_candidate_comment` →
   `test_fixed_reference_to_dimension_offers_fk_candidate` (claim 59's form);
   `test_membership_kind_appends_fk_comments` →
   `test_membership_reference_field_offers_fk_candidate` (claim 61's form);
   `test_claimed_flat_kind_dim_key_sources_record_index` →
   `test_claimed_kind_dim_key_sources_record_index`. The rest keep their names.
   `test_documented_proposal_passes_its_own_gates` keeps its helper
   (`resolve_election` + `validate_table` over the emitted config).
5. **`init` reads edges the way the export does.** Reference candidates come from
   `derivations.reference_resolution.build_reference_graph`; membership candidates
   from `fk.find_membership_table` (the table by `record_kind` and `property`) and
   `fk.reference_fields` (made public), so the proposal and the export can never
   disagree on what an edge is.
6. **Kept as today:** the `keys` block (`keys_init`), the scenario / table / column
   annotations (`init_annotations`), the versions-per-record evidence on a type-2
   tracked column, and the `presentation_keys` advisory comment on a claimed kind's
   stub (the doc's contract still raises `PresentationKeysInvalidError`).
7. **A type-2 stub proposes no reference column** (the doc's rule, kept). On the
   spanning fixture `engine__queue` is type-2 only through its tracked any-kind
   `head`, which is a reference column, so its (commented) stub versions on a
   column it does not show. A probe export of that shape succeeded (4 version rows);
   the author adds `{name: head, from: prop__head}` (claim 41 reads it per version).
   Observation for control, not a change: the doc is consistent with the code.
8. **The five-gate run is two runs, one test parametrized over both.**
   (a) `spanning_dimensional_config()` on the spanning fixture (control's carry:
   filtered dimensions, FKs into them, the any-kind edge, `record_index`
   elections). It has no type-2 table, so its scd2 cell passes vacuously.
   (b) `init`'s unedited proposal on a test-local `write_emit` emit whose sim times
   are whole seconds in nanoseconds, under a `runtime` anchor: a dimension type
   with a lifecycle and two origins (type-2 stub, `origin`, a journey fact with an
   `fk`), a fact type with a lifecycle and a fixed reference to it (a journey fact
   on `record_id`, an `fk` candidate), and an engine kind with an any-kind
   reference (a commented stub). This is the cut's "init's proposal" run, with the
   scd2 gate judging real windows. **Not on the spanning fixture**, found by a
   probe at planning: its sim times are 0–60 *nanoseconds*, so under its anchor
   every version boundary renders `2024-01-01 00:00:00` (microsecond truncation)
   and every type-2 window is zero-length, which the scd2 gate rightly fails
   (`dim_customer`, `dim_courier`, `dim_depot`). Rescaling the fixture would
   rewrite the raw sim times sprints 1 and 2 assert. The two configs are not merged
   either: their table names collide (`dim_customer`, `fact_order`, `fact_parcel`).
9. **`_spanning.py` exposes the config's YAML text** (`spanning_dimensional_config_text()`),
   which `spanning_dimensional_config()` validates. The gates read a YAML file; the
   test writes that same text, with no model-to-YAML round trip.
10. **The trace gate's any-kind rule applies to the history half of a records-grain
    `prop__` column's domain only.** The set of tracked any-kind columns is read from
    `base.json` once and passed to `check_column`; a history grain projects
    `<kind>:<id>` verbatim (claim 51) and is traced verbatim. A missing or
    unreadable sidecar gives the empty set, as `load_reference_targets` does today.
11. **The gates' election readers become scalar.** `refs_resolve.elected_surface`
    returns the `keys` entry or `record_id`; `trace_domain.resolve_elections` returns
    the scalar map; every `'mixed'` branch goes.
12. **Claim 66 is decided by gates, claim 67 by a search.** The strict ledger and
    its stale-id check (gate 4) and gate 2 decide 66. Claim 67 is an absence over
    test sources, decided in the delivery check by the search in § Phases (as S1
    decided claim 40), not by a test.
13. **An any-kind `fk` candidate names its hop as a `PathHop`**
    (`path: [{column: prop__<p>, kind: K}]`). The doc fixes the candidate's name but
    not its path; the explicit hop resolves the target whatever other paths exist
    (on the spanning fixture `engine__decision` reaches `customer` also through
    `order`), so an uncommented candidate never proposes an ambiguity error.
14. **Baseline: pre-commit only.** `--skip-baseline-tests` was passed; `make check`
    and CI were green on `47d8ccc` (4808 passed, 18 skipped, 1889 xfailed), and the
    parent HEAD `abfca5d` only deletes sprint 2's plan files.
15. **The membership-grain trace source stays name-built**
    (`membership__<kind>__<property>`, `trace_domain.grain_source`). The gate is
    data-only and runs on conformant emits, where that is the table's name; the
    exporter's sidecar-entry locator (claim 29) guards a schema-invalid case the
    gates never see.

## Contracts

### Dimensional — `exporters/dimensional/init.py` (phase 1)

```python
def generate_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """A commented candidate dimensional config, proposed from the registries.

    Header comments and the scenario block (as today), `mode: dimensional`, the
    `keys` block (`keys_init.propose_key_election` / `render_keys_block`,
    unchanged), then `dimensional: tables:` holding, in order:

    1. One stub per type (`Sidecar.types()`) in name order, each followed by one
       journey fact per lifecycle in `TypeEntry.lifecycles` order.
    2. One stub per engine kind (`Sidecar.engine_kinds()`) in name order, every
       line commented out, its `name` left for the author
       (`# - name: <name this engine__<k> table>` or equivalent), with
       `EngineKindEntry.description` in a comment beside it.

    Names: type `T` -> `dim_<T>` (role `dimension`) or `fact_<T>` (role `fact`),
    from `Sidecar.role_of`; journey fact -> `fact_<T>_<L>`. A proposed name equal
    to an earlier stub's makes the later stub written commented out with a note
    naming the collision.

    Records stubs (the doc's § `init` proposal, "Stubs"):
    - dimension with >= 1 history-tracked column on its records table:
      `role: dim`, `scd: type2`, `key: [id, valid_from]`, `id` from
      `record_index`, the proposed columns, `valid_from` / `valid_to`
      (`derived: {scd_window: ...}`).
    - dimension with none: `role: dim`, `scd: type1`, `key: [id]`, `id` from
      `record_index`, the proposed columns.
    - fact: `role: fact`, `key: [id]`, `id` from `record_id`, the proposed
      columns.
    Proposed columns, in sidecar order: the records table's `payload` and
    `presentation` columns (`records_column_role`), less `slice_only` columns
    (one `slice-only-column-omitted` notice each, naming kind and column) and
    reference columns (a `prop__` column carrying `references` or
    `references_kinds`); each as `{name: <p>, from: prop__<p>}` (a presentation
    column keeps its name). Identity columns are never proposed except `id` and,
    on a type with more than one origin entry, `{name: origin, from: origin}`
    whose comment lists each origin id with its form and name. A type-2 stub's
    tracked column carries `tracked -> per-version; <versions/record evidence>`;
    a documented column carries its description (unit appended), as today.

    Journey fact of type `T` over lifecycle `L`: `role: fact`, source
    `{grain: history_interval, kind: T, property: state__<L>}`,
    `key: [<T>_id, entered_sim_time]`; columns `<T>_id` (`fk: {to: dim_<T>,
    via: reference}` when `T` is a dimension, else `from: record_id`),
    `state` from `value`, `entered_sim_time` from `sim_time`, `entered_at` and
    `left_at` as `derived: {timestamp: {source: sim_time}}` /
    `{source: lead_sim_time}`.

    Candidates (comments, never active), on every records stub that is not
    type-2, from `build_reference_graph` hops of the kind and the kind's
    collections (`TypeEntry.collections` / `EngineKindEntry.collections`):
    - fixed reference `prop__<p>` to a dimension-role kind:
      `{name: <p>_id, fk: {to: <stub name>, via: reference, path: [prop__<p>]}}`;
      to a fact-role kind: `{name: <p>_id, correlation: prop__<p>}`.
    - any-kind reference `prop__<p>`: one `fk` candidate per dimension-role kind
      `K` in `references_kinds`, named `<p>_<K>_id`, with
      `path: [{column: prop__<p>, kind: K}]`; and, when any listed kind is
      fact-role, `{name: <p>_id, correlation: prop__<p>}` then
      `{name: <p>_kind, from: ref_kind__<p>}`.
    - membership reference field `<f>` of collection `<c>` (table located by
      `find_membership_table`, fields by `reference_fields`): one
      `fk: {to: <stub name>, via: membership, property: <c>, member_field: <f>}`
      candidate per dimension-role kind in `member__<f>__kind`'s
      `references_kinds`. `elem__` columns get none.
    A target's stub name is `dim_<T>` for a type and the literal placeholder
    `<name of the K table>` for an engine kind `K`. No candidate carries
    `target_key`.

    The `presentation_keys` advisory comment is written on a claimed kind's stub,
    as today. The active part loads and exports without error on a conformant
    emit. A pure function of (emit, code version): no RNG, clock or data read
    beyond the sidecar.

    Args:
        emit: The open emit.
        notice_sink: Receiver for `slice-only-column-omitted` notices.

    Returns:
        The candidate config as YAML text with comments.

    Raises:
        RegistryValueError: A kind's declared role is outside the enum.
        PresentationKeysInvalidError: The `presentation_keys` block is incoherent.
        TemporalClassUnavailableError: A consulted column's pair is unavailable.
    """
```

### Dimensional — `exporters/dimensional/fk.py` (phase 1)

```python
def reference_fields(membership: "TableSpec") -> list[str]:
    """The reference fields of a membership table, in column order.

    Renamed from `_reference_fields`; behaviour unchanged. A field `<f>` is a
    `member__<f>__kind` column carrying `references_kinds` whose
    `member__<f>__id` sibling is present.

    Args:
        membership: The membership table entry.

    Returns:
        The field names `<f>`.
    """
```

### Test support — `tests/exporters/dimensional/_spanning.py` (phase 2)

```python
def spanning_dimensional_config_text() -> str:
    """The spanning dimensional export config as YAML text (the module docstring
    describes it); `spanning_dimensional_config()` validates this text.

    Returns:
        The `mode: dimensional` config YAML, `keys` block included.
    """
```

### QA — `tools/qa/refs_resolve.py` (phase 2)

```python
def elected_surface(cfg: dict, kind: str) -> str:
    """The identity surface the config's `keys` block elects for `kind`.

    The scalar `keys` entry for the kind, else `record_id` (key-election.md's
    inheritance rule; the grammar admits only scalar entries). Replaces the
    per-sub-type resolver; `resolve_target_key` calls it with the target
    table's `source.kind` when the FK carries no `target_key`.

    Args:
        cfg: The parsed export config.
        kind: The destination table's source kind.

    Returns:
        `record_id`, `record_index` or `presentation_id`.
    """
```

### QA — `tools/qa/trace_domain.py` (phase 2)

```python
def resolve_elections(cfg: dict) -> dict[str, str]:
    """{kind: surface} from the config's scalar `keys:` block.

    The per-sub-type map branch and the `'mixed'` value are gone; callers drop
    their `'mixed'` skips. Absent kinds default to `record_id` at the caller.
    """


def load_tracked_any_kind_references(bundle_run_duckdb: str) -> frozenset[tuple[str, str]]:
    """{(kind, prop column)} of every tracked any-kind reference in the bundle.

    Read from the sidecar (`base.json` beside `run.duckdb`): a
    `records__<kind>` column whose entry carries `references_kinds` and
    `history_tracked: true`. Such a column's `history.value` is the contract's
    `<kind>:<id>` form, while its records column and an SCD-2 version row carry
    the id. A missing or unreadable sidecar gives the empty set.

    Args:
        bundle_run_duckdb: Path to the bundle's `run.duckdb`.

    Returns:
        The (kind, `prop__<name>`) pairs.
    """


def check_column(
    con: duckdb.DuckDBPyConnection,
    output_table: str,
    source: dict,
    out_col: str,
    source_col: str,
    tracked_any_kind: frozenset[tuple[str, str]],
) -> dict:
    """Assert every distinct output value lies in its source column's domain.

    Unchanged except: for a records-grain `prop__` column with
    `(kind, source_col)` in `tracked_any_kind`, the history half of the domain is
    the text after the first `:` of each `history.value` (the id portion);
    a value with no `:` contributes nothing. The records half and every other
    column are traced as before; a history grain's `value` stays verbatim.
    `main` reads the set once with `load_tracked_any_kind_references` and passes
    it for every column, in every mode.
    """
```

## Phases

### Phase 1: `init` from the registries

**Delivers:** the rebuilt `generate_init_config`; `fk.reference_fields` public; the
engine-level claim tests; the CLI `init` tests rebuilt over `write_emit` and their 35
ids out of the ledger.

**Claims:** 52–65 (`test_init.py`), 66 (gates 2 and 4), 67 (the search below).

**Demo:** builds the spanning fixture in a temp dir, prints `init`'s proposal, loads
it with `load_export_config`, exports it to DuckDB and to CSV, and prints each
table's row count and the `slice-only-column-omitted` notices. Success: exit 0, no
active table name contains `__`, both journey facts (`fact_customer_loyalty`,
`fact_order_fulfilment`) present with rows.

**Contracts:** `generate_init_config`, `reference_fields`.

**Steps:** `source → author (1 file) → author (2 files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `tests/test_cli_init.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-init-and-gates/demos/phase_1_init_proposal.py` |

**Tests** (`tests/exporters/dimensional/test_init.py`, over the spanning fixture
unless a test-local `write_emit` emit is named; the two existing tests are replaced —
`test_init_proposes_each_kinds_declared_role_in_name_order` asserts active
engine-kind stubs, which the doc's Decision 14 removes;
`test_init_out_of_enum_role_raises_registry_value_error` is kept, rebuilt if needed):
- Claim 52: table names in output order are `dim_courier`, `dim_customer`,
  `fact_customer_loyalty`, `dim_depot`, `fact_order`, `fact_order_fulfilment`,
  `fact_parcel`, then the commented `engine__decision` and `engine__queue` stubs;
  the `keys:` block precedes `dimensional:`. A test-local type with two lifecycles
  gets its journey facts in `TypeEntry.lifecycles` order.
- Claim 53: `dim_customer` (lifecycle) and `dim_courier` / `dim_depot` (tracked
  capacity / booking columns) are `scd: type2` with `key: [id, valid_from]`; a
  test-local dimension type with only constant columns is `scd: type1`, `key: [id]`;
  `order` and `parcel` are `fact_*`.
- Claim 54: `fact_customer_loyalty` is active, `history_interval` over
  `state__loyalty`, `key: [customer_id, entered_sim_time]`, `customer_id` an `fk`
  to `dim_customer` via `reference`; `fact_order_fulfilment`'s `order_id` is
  `from: record_id`; both carry `state`, `entered_sim_time`, `entered_at`,
  `left_at`.
- Claim 55: each engine kind's stub is wholly commented (parsing the YAML yields no
  table for it), carries no active `name`, and its kind's description appears in a
  comment within the stub.
- Claim 56: no active table name contains `engine__` or `__`.
- Claim 57: `dim_customer` proposes `state__loyalty`, `run__loyalty`, `segment`;
  not `entered__loyalty` (one notice), and no `ref_kind__`, `ref_index__` or
  `origin_number` anywhere active; `fact_order` proposes no `customer` / `courier`
  column (reference columns); `dim_courier` omits `capacity__retiring` (notice)
  and `capacity__queue` (a reference). Notices arrive in sidecar column order.
- Claim 58: `dim_customer` and `dim_courier` carry `{name: origin, from: origin}`
  whose comment lists `listed` and `arrives:signup` / `arrives:agency` with form
  and name; `dim_depot` (one origin) has no `origin` column.
- Claim 59: `fact_order` carries the comment candidate
  `{name: customer_id, fk: {to: dim_customer, via: reference, path: [prop__customer]}}`
  (and the courier one); `fact_parcel` carries `{name: shipment_id, correlation:
  prop__shipment}` (`order` is fact-role).
- Claim 60: the commented `engine__decision` stub carries `subject_customer_id`
  (`fk` to `dim_customer`, `path: [{column: prop__subject, kind: customer}]`) and,
  since `order` is fact-role, `subject_id` (`correlation: prop__subject`) then
  `subject_kind` (`from: ref_kind__subject`); no `subject_order_id`.
- Claim 61: a test-local kind whose stub is not type-2 (e.g. a fact-role engine
  kind with no tracked column) owning a collection whose reference field `<f>`
  lists a dimension-role kind and a fact-role kind gets exactly one
  `fk via: membership` candidate (the dimension one) with `property` and
  `member_field`; its `elem__` columns get none. (On the spanning fixture every
  collection with a reference field belongs to a type-2 kind — capacity columns and
  `engine__queue.head` are tracked — so it carries no membership candidate.)
- Claim 62: no type-2 stub (`dim_customer`, `dim_courier`, `dim_depot`, the
  `engine__queue` stub) carries an edge candidate.
- Claim 63: a test-local fact type named `<T>_<L>` whose `fact_<T>_<L>` equals an
  earlier journey fact's name is written commented out with a collision note, and
  the earlier stub stays active.
- Claim 64: the output, parsed and loaded unedited, exports the spanning fixture to
  DuckDB and to CSV without error, every active table present.
- Claim 65: two `generate_init_config` calls on one emit return equal text.
- Every candidate comment is `target_key`-free; every candidate line parses as YAML
  once uncommented.

**`tests/test_cli_init.py` (rebuilt):** every helper builds its emit through
`write_emit` (the `_LOCATION_COLUMNS` / `_SENSOR_COLUMNS` dicts,
`_write_sidecar`, `_type_entry`, `_base_sidecar`, `_create_ddl` and
`build_source_test_emit` uses go from dimensional cases); assertions follow the new
proposal; Decision 4's renames. The three source/streaming dispatch cases are left
exactly as they are (still ledgered). The claim-67 search, run and quoted in the
delivery check: no `CREATE TABLE`, `_create_ddl(`, `_table_spec(`, `json.dump(` or
`base.json` write in `tests/exporters/dimensional/` (bar `test_columns.py`'s scratch
`_grain` tables) or in the dimensional cases of `tests/test_cli_init.py` and
`tests/test_cli_export.py`.

**Existing tests that must still pass:** everything `make check` runs; in
particular `test_spanning_fixture.py`, `test_spanning_fk_closure.py`,
`test_membership_edges.py` (the `reference_fields` rename), `test_keys_init.py`'s
unledgered cases.

### Phase 2: QA gates on format 15

**Delivers:** the refs and trace gates without per-sub-type branches; the trace
gate's any-kind history domain; the gate tools' tests; the five-gate run as a test.

**Claims:** 69, 70, 71; the cut's S3 gate (`run_gates.sh`, all five PASS).

**Demo:** builds the spanning fixture, exports `spanning_dimensional_config_text()`
to DuckDB, runs `tools/qa/run_gates.sh --dataset … --config … --bundle …`, prints
the gate matrix; then adds a type-2 `engine__queue` dimension projecting `prop__head`
and shows the trace gate's report passing on its version rows (`o03` traced through
`order:o03`). Success: exit 0 and PASS in all five cells.

**Contracts:** `spanning_dimensional_config_text`, `elected_surface`,
`resolve_elections`, `load_tracked_any_kind_references`, `check_column`.

**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tools/qa/refs_resolve.py` |
| Modify | `tools/qa/trace_domain.py` |
| Modify | `tests/exporters/dimensional/_spanning.py` |
| Create | `tests/qa/test_refs_resolve.py` |
| Create | `tests/qa/test_trace_domain.py` |
| Create | `tests/qa/test_run_gates.py` |
| Create | `docs/sprints/dimensional-init-and-gates/demos/phase_2_qa_gates.py` |

**Tests** (subprocess runs of the tools, as `test_zero_rows.py`; the bundle is the
spanning fixture written by `write_dimensional_spanning`, datasets exported from it
with `export_dimensional` or the CLI):
- Claim 69 (`test_refs_resolve.py`): on the spanning config's DuckDB export the refs
  gate exits 0 and its report checked `fact_order.staff_courier_key` against
  `dim_staff_courier` (a filtered dimension); after setting one
  `fact_order.staff_courier_key` in the **dataset** to a value no
  `dim_staff_courier` row holds, it exits 1 naming that column.
- Claim 71, refs: `fact_order.customer_key` is checked against
  `dim_customer.customer_key` on surface `record_index` (the `keys` entry);
  `fact_parcel.order_id` against `dim_order.order_id` on `record_id` (no entry).
- Claim 70 (`test_trace_domain.py`): a config with a type-2 dimension over
  `engine__queue` projecting `{name: head, from: prop__head}` (plus `id` from
  `record_index`, `valid_from`, `valid_to`) exports; the trace gate exits 0 although
  `o03` appears in `history.value` only as `order:o03`; setting one version row's
  `head` in the dataset to `zz9` makes it exit 1 with `zz9` in the fabricated sample.
- Claim 70's boundary: a `history_point` table over `head` projecting `value`
  traces `order:o03` / `customer:k02` verbatim and passes.
- Claim 71, trace: under `keys: {customer: record_index}` a dimension's
  `{name: customer_key, from: record_index}` is reported traced against
  `record_index` and passes.
- The five-gate run (`test_run_gates.py`), parametrized over Decision 8's two runs
  — (a) the spanning fixture with `spanning_dimensional_config_text()`, (b) a
  test-local second-scale `write_emit` emit with `generate_init_config`'s output
  written unedited: write the bundle, then the config file, then export to DuckDB
  (so no input is newer than the dataset), run
  `bash tools/qa/run_gates.sh --dataset … --config … --bundle …`; exit 0 and the
  matrix row reads PASS for scd2, refs, trace, zero and determinism. Run (b) also
  asserts its export has at least one `scd: type2` table with more than one version
  of some record, so its scd2 PASS is not vacuous. If a table is empty by design,
  an `--expected-empty` file written by the test names it with its reason (none is
  expected: the planning probe found every table populated).

**Existing tests that must still pass:** `tests/qa/test_zero_rows.py`;
`test_spanning_fk_closure.py` (reads `spanning_dimensional_config()`).

## What Doesn't Change

- `cli.cmd_init` and the `init` parser surface (`--mode`, output to file or stdout).
- `keys_init.propose_key_election` / `render_keys_block` and `init_annotations`: the
  `keys` block and the documentation comments are byte-identical in kind to today's.
- The source and streaming `init` engines and their ledgered tests.
- The export compile, FK closure, membership locator and reference graph (sprints 1
  and 2): `init` reads them, never changes them (save the `reference_fields` rename).
- `tools/qa/scd2_windows.py`, `zero_rows.py`, `determinism.sh` and `run_gates.sh`:
  run as they are; the base/source auto-mode trace paths change only by the scalar
  election reader.
- `docs/examples/**`: no example config, bundle or allowlist is written or changed.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/dimensional/init.py` | Proposal rebuilt from the registries (stubs, journey facts, commented engine-kind stubs, columns, candidates, collisions) |
| `src/fabulexa_forge/exporters/dimensional/fk.py` | `_reference_fields` → public `reference_fields` |
| `tests/exporters/dimensional/test_init.py` | Claims 52–65 over the spanning fixture and test-local emits |
| `tests/test_cli_init.py` | Dimensional cases rebuilt over `write_emit`; four renames |
| `tests/port_ledger.yaml` | 35 `test_cli_init.py` ids removed (and any XPASS) |
| `tools/qa/refs_resolve.py` | Scalar `elected_surface(cfg, kind)` |
| `tools/qa/trace_domain.py` | Scalar `resolve_elections`; tracked any-kind history domain by id portion |
| `tests/exporters/dimensional/_spanning.py` | `spanning_dimensional_config_text()` |
| `tests/qa/test_refs_resolve.py` | Claims 69, 71 (refs) |
| `tests/qa/test_trace_domain.py` | Claims 70, 71 (trace) |
| `tests/qa/test_run_gates.py` | The five gates on the spanning config's export and on `init`'s proposal over a second-scale builder emit |
| `docs/sprints/dimensional-init-and-gates/demos/phase_1_init_proposal.py` | Phase 1 demo |
| `docs/sprints/dimensional-init-and-gates/demos/phase_2_qa_gates.py` | Phase 2 demo |

# Sprint: security-logs-and-saas-billing

Section 5, sprint 2 of the base-format-15 plan (`docs/sprints/section5-triage.md`
§ Work list, row 2; cut 4.25 h), plus a first phase control added (the QA surface
section 6 relies on; about 1–1.5 h). Parent `base-format-15` at tag
`base-format-15-33` (c814e2e).

## Purpose

Make the QA gates and the dimensional `init` proposal trustworthy for every later
published example, then write the security-logs and saas-billing pack contents and
parent-child's base config on the 5f64ab82 emits.

A teacher hands students the security-logs source database and live feed and can
say, with a check behind it, that no row names the attack; the labeled warehouse and
the base answer key are for evaluation. A complex_queries author reads a format-15
saas-billing warehouse whose table names are the ones its exercises already use. An
author who runs `init --mode dimensional` gets facts that carry their dimension keys,
and every Type-2 dimension they publish is window-checked by the SCD-2 gate whatever
its key is called.

## Scope

**Capabilities touched:**
- QA gates: the SCD-2 gate finds Type-2 tables from the export config, checks each
  one whatever its key and window columns are named, honours the `date` election, and
  never passes a declared Type-2 table it could not check. `run_gates.sh` passes it
  the config.
- Dimensional `init`: a fact-role type's constant fixed references to other types
  are proposed as active `fk` / `correlation` columns, so the unedited proposal's
  facts join its dimensions. Closes the key item of vault finding
  `dimensional-init-proposes-keys-its-own-facts-do-not-join-on-plus-engine-term-names-and-readme-text`.
- Example configs (pack contents): security-logs in two tiers (ruling 2): source and
  stream unlabeled, the README rewritten, `corrupt.yaml` promoted (ruling 6),
  `labels.yaml` and a label check; saas-billing dimensional rewritten with its overlay,
  supplement and `expected-empty.yaml`; parent-child base and `expected-empty.yaml`
  (ruling 3).
- The `export-config` skill, wherever it was wrong or silent while these were written.

**Not included:** the finding's naming (`fact_trip_trip`), Type-2 shape and readme-text
items (after the merge); nhs, retail and both ride-sharing worlds (sprints 3–5);
building the packs, the manifest and the release (sprint 5); saas-billing's other modes
and corrupt configs for saas-billing and parent-child (ruling 6); a surface that drops
one JSON key (vault finding `no-export-surface-drops-a-single-key-from-a-json-column-...`);
complex_queries' re-vendor (its own step).

## Breaking Changes

No config grammar changes. Author- and consumer-visible:

- `tools/qa/scd2_windows.py` takes `<config.yaml> <dataset.duckdb>` (was the dataset
  alone), the argument order `refs_resolve.py` and `zero_rows.py` use. Its JSON gains
  `scd2_tables_declared`; a declared Type-2 table it cannot check exits 3 (UNGATED)
  instead of being skipped. A dataset that passed by checking nothing can now be
  UNGATED or FAIL.
- `init --mode dimensional`: a fact stub over a type with a constant fixed reference
  to another type now carries that edge active. The unedited proposal's fact tables
  gain columns (on the fixture `fact_order.customer_id`, `courier_id`,
  `fact_parcel.shipment_id`).
- security-logs source loses three columns; the stream, README, saas-billing,
  parent-child files are new (§ Visible, in the report).

## Success Criteria

- [ ] The SCD-2 gate checks a Type-2 dim keyed `patient_id` (today it reports
      `scd2_tables_checked: []`), catches a planted overlapping window, passes a
      `date`-elected window with collapsed same-day versions, and exits 3 when a
      declared Type-2 table is absent.
- [ ] The unedited dimensional proposal on the spanning fixture exports facts whose
      every active `fk` value is a key of its target dim and whose correlation values
      are ids of the target fact (0 orphans); the rule-disabled mutant fails that test.
- [ ] The marketplace's unedited dimensional proposal exports at 5/5 gates with its
      fact→dim edges checked by the refs gate (one real run).
- [ ] The label check fails on today's security-logs source config and on the
      unedited streaming proposal, and passes on the new source export and stream,
      on the 5f64ab82 emit.
- [ ] Every published export of this sprint (security-logs dimensional, source, base;
      saas-billing dimensional; parent-child base) exports and passes 5/5 gates, each
      under 4 GiB peak; the stream and the corrupt run each under 4 GiB; `corrupt`
      exits 0 and `defects.json` declares what the config intends.
- [ ] saas-billing's table names match complex_queries' names wherever grain and
      meaning hold; every renamed or dropped one is listed in its header.
- [ ] Sprint-end `~/.claude/handoffs/control2/gate make check` green as the ledger
      says (5 entries unchanged).

## Contracts

Python contracts only; configs and READMEs are specified in their phases.

### `tools/qa/scd2_windows.py` (phase 1)

Stays DATA-ONLY: `duckdb`, `yaml` and stdlib; never imports `fabulexa_forge`.

```python
@dataclass(frozen=True)
class Type2Table:
    """One `scd: type2` table the export config declares, as the gate checks it.

    Attributes:
        name: The output table name (`dimensional.tables[].name`).
        entity_key: The declared `key` columns less the valid_from window column,
            in declared order: the columns a version history is partitioned by.
        valid_from: The output column declared `derived: {scd_window: valid_from}`
            (bare or object form `{bound: valid_from, as: ...}`).
        valid_to: The output column declared `scd_window: valid_to`, or None when
            the table declares none.
        date_grain: True when either window column elects `as: date` (same-day
            versions collapse to valid_from = valid_to, dimensional.md § SCD-2).
    """


def load_type2_tables(config_path: str) -> list[Type2Table]:
    """Every `scd: type2` table the export config declares, in declaration order.

    Reads `dimensional.tables` from the YAML; a config without that block (base,
    source) declares none. A `date_ref: {scd_window: ...}` column is a calendar key,
    not a window column, and is ignored.

    Args:
        config_path: The export config the dataset was exported from.

    Returns:
        The declared Type-2 tables; empty when the config declares none.

    Raises:
        OSError / yaml.YAMLError: The config cannot be read or parsed (main turns
            either into exit 3).
    """


def check_table(con: duckdb.DuckDBPyConnection, table: Type2Table) -> dict[str, object]:
    """Window sanity of one declared Type-2 table, per entity key, ordered by
    (valid_from, valid_to NULLS LAST).

    (a) inverted windows: valid_from >= valid_to, or > under date_grain  -> fail
    (b) overlaps: a closed version's valid_to after the next valid_from   -> fail
    (c) exactly one open version per entity key (NULL valid_to, or the
        sentinel detected from the data as today)                          -> fail
    (d) gaps                                                               -> warning

    Args:
        con: A read-only connection to the dataset.
        table: The declared table.

    Returns:
        The per-table result: today's keys (inverted_intervals, overlaps, gaps,
        open_row_violations, fail) plus `entity_key`, `valid_from`, `valid_to`,
        `date_grain`; samples name the entity key values.
    """


def main() -> int:
    """`scd2_windows.py <config.yaml> <dataset.duckdb>`.

    Prints JSON: dataset, config, `scd2_tables_declared`, `scd2_tables_checked`,
    `unchecked` (table -> reason), results, pass.

    Returns:
        0: every declared Type-2 table was checked and is sane, or none is declared
           (`scd2_tables_declared: []`, the "no declared FKs" posture of
           refs_resolve).
        1: a window violation in a checked table (outranks 3).
        3: ungated: the dataset cannot be opened read-only, the config cannot be
           read, or a declared table cannot be checked: absent from the dataset, a
           declared key or window column absent, or no valid_to column declared.
    """
```

`run_gates.sh` calls `scd2_windows.py "$cfg" "$ds"`; nothing else in it changes.

### `src/fabulexa_forge/exporters/dimensional/init.py` (phase 1)

```python
def _active_fact_edges(
    sidecar: Sidecar,
    kind: str,
    hops: Sequence[ReferenceHop],
) -> tuple[list[str], tuple[ReferenceHop, ...]]:
    """The edge columns a fact-role type's records stub proposes active.

    A fixed (single-target) reference column of `temporal_class: constant` whose
    target is a declared type becomes an active column, in sidecar column order:
    to a dimension-role type `{name: <p>_id, fk: {to: dim_<T>, via: reference,
    path: [prop__<p>]}}` with the comment `# proposal: constant reference to
    dimension-role '<T>'`; to a fact-role type `{name: <p>_id, correlation:
    prop__<p>}` with `# proposal: constant reference to fact-role '<T>'`. These are
    the same entries `_reference_candidates` writes as comments today.

    Every other hop stays a candidate: an any-kind reference, a tracked reference
    (the records grain would read its last value, not the fact's), and a reference
    into an engine kind (its stub is commented out and its name is the author's).

    Args:
        sidecar: The open emit's sidecar.
        kind: The fact-role type (`Sidecar.role_of(kind) == "fact"`, in `types()`).
        hops: The kind's reference-graph hops, in sidecar column order.

    Returns:
        (active column lines, the hops `_reference_candidates` still offers).
    """
```

`_records_stub` behaviour change: on a fact-role type, the active edge lines follow
the proposed columns and `_reference_candidates` receives only the remaining hops;
membership candidates are unchanged. Dimension stubs, journey facts, engine-kind stubs
and the `keys` block are unchanged. `generate_init_config`'s docstring and
`docs/architecture/dimensional.md` § `init` inference contract (the Stubs and
Candidates tables, and "Gate-clean by construction": an active fact edge is a zero-hop
`via: reference` edge to a stub `init` itself proposed, or a raw correlation) say so.

### `tools/qa/label_free.py` (phase 2)

DATA-ONLY: `duckdb`, `yaml`, stdlib.

```python
def load_labels(path: str) -> dict[str, str]:
    """The forbidden label vocabulary: token -> the reason it labels the answer.

    The file is `{tokens: {<token>: <reason>, ...}}`; every reason non-empty.

    Raises:
        ValueError: Missing `tokens`, an empty map, or an empty reason (main: exit 3).
    """


def scan_dataset(con: duckdb.DuckDBPyConnection, tokens: Mapping[str, str]) -> list[dict[str, object]]:
    """Every (table, column, token, count) where a VARCHAR or JSON cell equals a
    token, or contains it as a JSON string (`"<token>"`, a key or a value).

    Exact and JSON-quoted matching only, never bare substrings, so a token inside a
    longer name (`state__session_developer`, a hostname) is not a hit.

    Returns:
        One entry per (table, column, token) with a nonzero count; empty when clean.
    """


def scan_stream(stream_dir: str, tokens: Mapping[str, str]) -> list[dict[str, object]]:
    """Every (file, token, count) where a JSONL event's string leaf or object key
    equals a token, over every `*.jsonl` file under stream_dir.

    Raises:
        ValueError: stream_dir holds no `*.jsonl` file (main: exit 3).
    """


def main() -> int:
    """`label_free.py --labels <labels.yaml> (--dataset <x.duckdb> | --stream-dir <dir>)`.

    Prints JSON: target, tokens checked, hits, pass.

    Returns:
        0 no hit; 1 at least one hit (a label leaked); 3 ungated (labels file
        malformed, dataset unreadable, no stream files).
    """
```

## Phases

### Phase 1: The QA surface — config-driven SCD-2 gate, joining `init` facts

**Delivers:** the SCD-2 gate reads Type-2 tables from the config; `run_gates.sh` passes
it; dimensional `init` proposes a fact type's constant fixed edges active; the skill
and `dimensional.md` say both.
**Demo:** `phase_1_qa_surface.py` on the recipe fixture and the spanning fixture:
(a) exports `dim-scd2-from-records` and `dim-scd2-date-window`; runs the baseline gate
(`git show c814e2e:tools/qa/scd2_windows.py` into a temp copy) and the new one on the
first: baseline `scd2_tables_checked: []`, new `["dim_patient"]`, exit 0; the date
window passes; (b) plants an overlap in a copy of the first dataset: new gate exit 1,
the overlap sample names `p001`; (c) a config declaring a Type-2 table the dataset
lacks: exit 3; (d) runs `init --mode dimensional` on the spanning fixture, exports it
unedited, prints `fact_order` / `fact_parcel` columns and 0 orphans per edge, and runs
`refs_resolve.py`, which now lists the two `fk`s.
**Contracts:** `Type2Table`, `load_type2_tables`, `check_table`, `main`
(scd2_windows); `_active_fact_edges` and the `_records_stub` change.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `tools/qa/scd2_windows.py` |
| Modify | `tools/qa/run_gates.sh` |
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Create | `tests/qa/test_scd2_windows.py` |
| Modify | `tests/qa/test_run_gates.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Create | `docs/sprints/security-logs-and-saas-billing/demos/phase_1_qa_surface.py` |

Docs in this phase (canonical; no pending doc, as sprint 1): `docs/architecture/dimensional.md`
§ `init` inference contract. `tests/test_cli_init.py` changes only if it pins the
dimensional proposal's lines (check; if it does, update with intent kept and name it).

**The skill (same phase):** § Source of truth `init` row (L111) and § Per mode, the
`keys:` bullet (L690–700): drop "those two disagree, so re-decide both"; say instead
that dims and every `fk` render the election (`record_index`), fact ids and
`correlation` columns are `record_id`-space by contract (key-election.md § Boundaries),
and the election reaches a fact-role kind only through an `fk` into a thin dim over it;
say `init` now proposes a fact's constant fixed edges active and leaves any-kind,
tracked, engine-kind and membership edges as candidates. § Publishing "Know what each
PASS covers" (L819) and step 5's window check: the gate now reads the config and checks
every declared Type-2 table; a declared one it cannot check is UNGATED, never PASS.
Remove the step-5 window query the gate now covers.

**Tests** (deciding test per claim; names are the contract):

`tests/qa/test_scd2_windows.py` (new; datasets from recipe exports through the
existing `tests/qa/_gate_runs.py` / recipe fixture helpers)
- `test_domain_named_type2_dim_is_checked` — `dim-scd2-from-records` export
  (`patient_id`): `scd2_tables_checked == ["dim_patient"]`, exit 0. **Deciding test for
  "today's gate checks nothing":** run against the baseline script copy it fails
  (recorded in the phase note; the copy is a temp file, never the tracked one).
- `test_planted_overlap_fails` — a copy of that dataset with one closed version's
  `valid_to` moved past the next `valid_from`: exit 1, `overlaps.count >= 1`, sample
  names the entity key.
- `test_inverted_window_fails` — `valid_from > valid_to` planted: exit 1.
- `test_two_open_versions_fail` — a closed version's `valid_to` set NULL: exit 1,
  `multi_open_keys == 1`.
- `test_date_election_collapsed_versions_pass` — `dim-scd2-date-window` export:
  `date_grain` true, exit 0 (a same-day version has `valid_from = valid_to`; if the
  recipe fixture has none, plant one in a copy and say so in the test).
- `test_date_election_still_catches_inversion` — a date-grain copy with
  `valid_from > valid_to`: exit 1.
- `test_declared_type2_table_absent_is_ungated` — config declares a Type-2 table the
  dataset lacks: exit 3, `unchecked` names it.
- `test_renamed_window_columns_are_checked` — a config whose window columns are
  `effective_from` / `effective_to` (fixture export of an edited copy of the recipe):
  checked, exit 0.
- `test_config_without_type2_tables_passes_declaring_none` — a base recipe config and
  its export: `scd2_tables_declared == []`, exit 0.
- `test_unreadable_config_is_ungated` — exit 3.
- If the model lets a Type-2 table omit `valid_to` (check `Scd2NeedsHistory` and the
  model via cclsp): `test_type2_without_valid_to_is_ungated`; otherwise no test and the
  phase note says why.

`tests/qa/test_run_gates.py`
- `test_dataset_mode_scd2_fails_on_planted_overlap` — `run_gates.sh --dataset` over a
  Type-2 recipe dataset with a planted overlap: scd2 cell FAIL, exit ≥ 1. Existing
  tests keep passing (any that pins the scd2 call's arguments is updated, intent kept).

`tests/exporters/dimensional/test_init.py`
- `test_fact_stub_constant_reference_to_a_dimension_type_is_active` — spanning:
  `fact_order` carries active `customer_id` and `courier_id` fk lines exactly as
  specified, with their comments; no commented candidate for either.
- `test_fact_stub_constant_reference_to_a_fact_type_is_an_active_correlation` —
  spanning: `fact_parcel` carries active `{name: shipment_id, correlation:
  prop__shipment}`.
- `test_fact_stub_tracked_reference_stays_a_candidate` — builder emit with a tracked
  fixed reference from a fact type to a dimension type: commented candidate only.
- `test_fact_stub_any_kind_and_engine_kind_edges_stay_candidates` — builder emit: an
  any-kind reference and a fixed reference into an engine kind on a fact type stay
  commented candidates.
- `test_dimension_stub_reference_candidates_unchanged` — a type-1 dimension's fixed
  reference to another dimension stays a commented candidate.
- `test_unedited_proposal_facts_join_their_dimensions` — spanning: export the unedited
  proposal; every active `fk` column's non-NULL values are keys of its target dim and
  every active correlation's values are ids of the target fact (0 orphans each), and
  `fact_order` has both fk columns. **Deciding test for the init fix.** Mutant: with
  `_active_fact_edges` returning no active lines (a copy of `init.py`, never the
  tracked file, or restored and proven with `cmp`) it fails.
- Existing `test_fixed_reference_to_a_dimension_offers_an_fk_candidate` and
  `test_fixed_reference_to_a_fact_offers_a_correlation_candidate`: their intent moves
  to the dimension-stub and remaining-candidate cases (rewritten, named in the phase
  note); `test_every_candidate_parses_and_carries_no_target_key` and
  `test_unedited_proposal_loads_and_exports` stay and pass.

**Gate (phase 1):**
1. Area suites, shuffled (never `-p no:randomly`):
   `uv run pytest tests/qa tests/exporters/dimensional tests/test_cli_init.py tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   — measured at 2.5 min on c814e2e (1,277 passed, 5 xfailed: the ledger). `tools/qa` and
   `exporters/dimensional/init.py` are not shared surfaces (not the reader, the
   builder, `exporters/_shared` or the folds), so no phase `make check`.
2. Real-emit checks, after 1 passes and the demo passed on the fixtures, each once,
   one at a time, `~/.claude/handoffs/control2/gate --exclusive /usr/bin/time -v timeout 300 ...`:
   - ride-sharing-marketplace: `init --mode dimensional` → export unedited (DuckDB) →
     `tools/qa/run_gates.sh --dataset ... --config ... --bundle ...`. Record: the active
     fact edges the proposal wrote (expected `base_zone_id` on `fact_driver`, `zone_id`
     and `dest_zone_id` on `fact_rider`; `driver.prop__zone` is tracked and stays a
     candidate), refs gate JSON listing them, 5/5, peak (triage: 0.22 GiB) with THP.
   - ride-sharing: export `docs/sprints/authoring-surface/skill-test/config.yaml` and run
     the new scd2 gate on it: `scd2_tables_checked` includes the 1,140-row `dim_driver`
     (the finding's case), exit 0. Peak (triage: 0.16 GiB).

### Phase 2: security-logs in two tiers

**Delivers:** the label checker and its vocabulary; security-logs source unlabeled;
`stream.yaml` rewritten for format 15, unlabeled; the dimensional header as the labeled
warehouse; the README rewritten around two lessons; `corrupt.yaml` promoted with a
lesson header; `expected-empty.yaml` restated on 5f64ab82; every export gated and
peaked once.
**Demo:** `phase_2_security_logs_tiers.py`: (a) on a synthetic builder emit of the same
shape (a decision kind with a lifecycle column and a JSON context carrying a
lifecycle state): the label checker exits 1 on a source export keeping the lifecycle,
1 on one keeping only the context, 0 on one dropping both, and 1 / 0 on a labeled /
clean JSONL stream; (b) loads all five security-logs configs through their loaders
(`load_export_config`, `load_stream_config`, the corrupt loader) and prints each
config's tables / streams / operations; (c) asserts the source and stream configs
project none of `prop__lifecycle`, `prop__run`, `prop__context` of `engine__decision`
nor `host_role`, and that today's source config (from `git show c814e2e:...`) does.
**Contracts:** `load_labels`, `scan_dataset`, `scan_stream`, `main` (label_free).
**Steps:** `source (label checker, its test, the demo) → source (the security-logs pack
contents, their real-emit runs, skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Create | `tools/qa/label_free.py` |
| Create | `tests/qa/test_label_free.py` |
| Create | `docs/sprints/security-logs-and-saas-billing/demos/phase_2_security_logs_tiers.py` |
| Create | `docs/examples/security-logs/labels.yaml` |
| Modify | `docs/examples/security-logs/source.yaml` |
| Modify | `docs/examples/security-logs/stream.yaml` |
| Modify | `docs/examples/security-logs/dimensional.yaml` |
| Modify | `docs/examples/security-logs/README.md` |
| Modify | `docs/examples/security-logs/expected-empty.yaml` |
| Create | `docs/examples/security-logs/corrupt.yaml` |
| Modify | `.claude/skills/export-config/SKILL.md` (only where it was wrong or silent; step 2) |

(The README is listed because it is pack content, not an architecture doc.)

**What each file says.**
- `labels.yaml`: `tokens:` every lifecycle name the sidecar declares (11: the three
  `approach_*` intrusion walks, the seven session types, `dispatch`), and every state
  only the `approach_*` lifecycles declare (`probing`, `resolve_probe`, `probe_again`,
  `presenting_credentials`, `attempt_rejected`, `persisting`, `locked_out`, `inside`,
  `staging`, `moving`, `away`), and `external` (the host role that flags the attackers);
  each with its reason from the atlas. If a token collides with a legitimate value of a
  shipped column (for example `external` as a zone), the implementer drops it, and the
  file's header names the collision and the column. Queried from `base.json`.
- `source.yaml` (ruling 2): `security_events` drops `session_type`
  (`prop__lifecycle`), `session_number` (`prop__run`) and `details` (`prop__context`).
  The header's KNOWN LEAK paragraph becomes the decision: what is dropped and why,
  that `bytes_transferred` leaves with `details` (no surface drops one JSON key; vault
  finding), and that sessions are now found by time gaps (sessionizing). Counts
  re-queried on 5f64ab82. Everything else stays (it is already format 15).
- `stream.yaml`: written from `init --mode streaming` on the emit and `ATLAS.md` with
  the skill, not converted: the live feed of security events (decision type, source
  host, bindings as the involved server / account / rule) and server inventory drift,
  domain stream names, no lifecycle, run, context or `host_role`. Header with counts.
- `dimensional.yaml`: header only. The warehouse is the labeled tier: it keeps
  sessions and journeys by name for supervised exercises; it is not a student product
  for unsupervised hunting. Counts re-checked on 5f64ab82.
- `README.md`: rewritten around two lessons: hunt in source and stream (no row names
  the attack; `label_free.py` checks it), evaluate in the warehouse (labeled) and the
  base answer key. The four exports plus the corrupt config, how to run each
  (`uv run fabulexa-forge ...`), what to look for, sessionizing by time gaps.
- `corrupt.yaml`: promoted from `~/.claude/handoffs/corrupters/real-emit/configs/security-logs/corrupt.yaml`
  (read it whole first), with a lesson header like the corrupt recipes' (what a student
  hunts for, that `defects.json` is the answer key, which checks it breaks). The
  structural-drift config stays a kit file.
- `expected-empty.yaml`: restated on 5f64ab82 (each mode's empty tables with the census
  line as reason; base keeps `engine__pairing`).

**Tests:**
`tests/qa/test_label_free.py` (synthetic builder emits, `tests/_support/sidecar_builder.py`)
- `test_lifecycle_column_is_a_hit` — a source export keeping the decision's lifecycle:
  exit 1, the hit names table, column, token, count.
- `test_json_context_state_is_a_hit` — keeping only the JSON context: exit 1.
  **Mutant:** without the JSON-quoted match this test fails.
- `test_token_inside_a_longer_name_is_not_a_hit` — a value `state__<lifecycle>` and a
  hostname containing a token: exit 0.
- `test_clean_export_passes` — both dropped: exit 0.
- `test_stream_key_and_value_hits` — JSONL with a token as a value and as a key:
  exit 1; a clean file: exit 0.
- `test_malformed_labels_is_ungated`, `test_empty_stream_dir_is_ungated`: exit 3.

**Gate (phase 2):**
1. Area suites, shuffled: `uv run pytest tests/qa tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   (about 1.5 min; no `src/` change).
2. Real-emit runs on `~/.cache/forge-control/emits/5f64ab82/security-logs/bundle`, each
   once, one at a time, `gate --exclusive /usr/bin/time -v timeout <n>`, THP recorded:
   - the label check's "fails today": export today's source config (`git show
     c814e2e:docs/examples/security-logs/source.yaml` to a temp file) and run
     `label_free.py` on it: exit 1 (expected hits: `session_type`, `details`). Then the
     unedited `init --mode streaming` proposal streamed to JSONL (`--fast`; triage 2.51
     GiB) and `label_free.py --stream-dir`: exit 1. (Today's `stream.yaml` is format 13
     and refuses to load, so the proposal is the stream's "today".)
   - the new source export, `label_free.py` exit 0, then `run_gates.sh --dataset` 5/5.
     `timeout 900` for `run_gates` (its determinism gate re-exports a 3 GiB source
     twice); write the reason in the status file first.
   - the new stream to JSONL (`--fast`), `label_free.py --stream-dir` exit 0, peak.
   - dimensional and base exports, each `run_gates.sh --dataset` 5/5 (the dimensional
     JSON lists `dim_server` among `scd2_tables_checked`).
   - `fabulexa-forge corrupt` with `corrupt.yaml`: exit 0; `defects.json` declares every
     operation and the impacts the config intends; peak.
   Triage peaks: source 3.00 (gates 3.10), dimensional 0.90, base 1.01 GiB.

### Phase 3: saas-billing warehouse and parent-child base

**Delivers:** saas-billing dimensional written from scratch with its README overlay,
`custom_tier` supplement and `expected-empty.yaml`; parent-child `base.yaml` and
`expected-empty.yaml`; each exported, gated and peaked once.
**Demo:** `phase_3_saas_billing_parent_child.py`: loads both configs through
`load_export_config`; prints saas-billing's tables beside complex_queries' twelve
known names (`dim_company`, `dim_account`, `dim_account_terms`, `dim_plan_terms`,
`dim_sku`, `dim_rate_tier`, `dim_promotion`, `dim_user`, `dim_user_status`,
`fact_credit`, `fact_usage_event`, `fact_lifecycle_interval`) and `custom_tier`, marking
kept / renamed / dropped and failing if a dropped or renamed one is not named in the
config header; checks `custom_tier.csv`'s header equals the supplement's declared
columns; asserts parent-child's base config has no `exclude` and every kind it ships
empty is in its `expected-empty.yaml`.
**Contracts:** none (configs and docs).
**Steps:** `source (saas-billing: config, overlay, supplement, allowlist, runs) →
source (parent-child base, allowlist, run; skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/saas-billing/dimensional.yaml` |
| Modify | `docs/examples/saas-billing/README-overlay.md` |
| Modify | `docs/examples/saas-billing/custom_tier.csv` |
| Create | `docs/examples/saas-billing/expected-empty.yaml` |
| Modify | `docs/examples/parent-child/base.yaml` |
| Create | `docs/examples/parent-child/expected-empty.yaml` |
| Create | `docs/sprints/security-logs-and-saas-billing/demos/phase_3_saas_billing_parent_child.py` |
| Modify | `.claude/skills/export-config/SKILL.md` (only where it was wrong or silent; step 2) |

**saas-billing.** From `init --mode dimensional` on the emit (now with active fact
edges), `ATLAS.md` (82 lines) and the skill, domain names, never converted from the
format-12 file. The old file may be read for one thing only: the list of names
complex_queries' exercises use (above). Rule (decision 6): keep a known name when the
table's grain and meaning hold on 5f64ab82; when one old table becomes two, the known
name stays with the old meaning and the other gets a new domain name; every kept,
renamed and dropped name is in the header's mapping table with its census count.
Facts that shape it (queried on the emit's sidecar at planning): 533 companies, 533
company hubs (billing tenants), 9,749 users (a fact-role type now; a dimension for
analysis is the author's call, role is a hint), 406 credits, 474,354 decisions,
`state__user_lifecycle` 974,260 history rows over 9,749 users, `state__company_lifecycle`
7,119 over 533, `user.status` 25,567, `company.status` 1,360, the hub's tracked terms
(`term_commit` 995, `allowance_override` 990, `pct_of_list_rate` 983, `seat_price`
3,095, `engagement_score` 10,929 — about 20 versions per hub: judge it as a timeline,
not an attribute). `custom_tier.csv`: re-derive "the four largest enterprise accounts
by usage volume" on 5f64ab82 and key the rows the way `dim_account` keys accounts; the
header says how they were chosen and that the rates are the author's data
(supplements.md). The overlay is rewritten for the new counts and traps (the two
"companies" if they still hold). `expected-empty.yaml`: every empty table with its
census reason, or `dimensional: {}` with a header saying none is empty.

**parent-child.** `base.yaml` from scratch (ruling 3): exclude nothing; domain table
renames for `group` and `member`; engine kinds kept under their names. The emit has no
`runtime` block, so base writes every instant as the raw sim-time `BIGINT`
(nanoseconds from the run's start; base.md § anchor), and the header says that, why no
`rebase:` is declared (decision 8), and what a teacher who wants wallclock adds.
`expected-empty.yaml` lists each empty table base ships (expected: `engine__decision`
and `engine__pairing`, and every membership table base ships, all 0 rows on the
census) with the world fact as its reason.

**Tests:** none new (configs). The demo is the phase's check; the real-emit runs below
are the evidence.

**Gate (phase 3):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets` (about 1.4 min).
2. Real-emit runs, each once, `gate --exclusive /usr/bin/time -v timeout <n>`, THP:
   saas-billing dimensional export + `run_gates.sh --dataset` 5/5 (triage proposal:
   1.19 GiB; `timeout 600` for `run_gates`, reason in the status file); parent-child
   base export + `run_gates.sh --dataset` 5/5 (0.14 GiB class).

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` once, on the final committed
tree: the ledger check and the acceptance gate. Expected: green, the five ledgered
entries unchanged. Record for TRIAL.md each phase gate's minutes and anything this
caught that a phase gate missed.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Area suites run in shuffled order; never pass `-p no:randomly`, not even while
  debugging. Every phase that adds or renames a test file also runs
  `tests/test_version_literal_hygiene.py`. Name each suite run and its minutes in the
  phase note.
- Single tests and one-off scripts run under `timeout 300`; a longer bound needs its
  reason in `~/.claude/handoffs/forge-control/status/<session>.md` before the run starts.
  A timeout is a failure to diagnose.
- A background gate reports pytest's or make's own exit code, never a trailing
  `tee`'s; read pytest's summary line before any commit.
- `make check` and a full pytest go through `~/.claude/handoffs/control2/gate`; every
  real-emit run (export, stream, corrupt, gate run on its output) and peak measurement
  through `~/.claude/handoffs/control2/gate --exclusive`, one at a time, at the default
  four DuckDB threads and the 3 GiB memory limit (`FABULEXA_FORGE_DUCKDB_THREADS` and
  `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` unset), peak from `/usr/bin/time -v` with
  `cat /sys/kernel/mm/transparent_hugepage/enabled` beside it. Never `flock` the lock
  files. Area suites, pre-commit and targeted pytest need no gate. Each real-emit run
  runs once; its output is its evidence.
- A real-emit check first has a fast test against a small synthetic emit of the same
  shape with a mutant killed (phase 1: the scd2 and init tests; phase 2:
  `test_label_free.py`).
- Emits: `~/.cache/forge-control/emits/5f64ab82/<world>/bundle`, read only. Outputs go
  to a temp dir; nothing under `docs/examples/*/exports` is committed.
- Phase reviews list every file of the diff they read and cite each claim's deciding
  test or run by file and line. Configs and READMEs are read in full. An approval
  without both is re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and
  proves it with `cmp`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command
  (write `"${S:?}"/"${f:?}"`, never `$S/$f`); never a command substitution, a path read
  from a file, or chained after another command.
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION` (`test_version_literal_hygiene` refuses it).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Every config is written from the world's `init` proposal and `ATLAS.md` with the
  `export-config` skill, with domain table names; header counts are queried on the
  5f64ab82 emit. Where the skill was wrong or silent, fix it in the same phase and say
  so in the phase note.
- Do not push, merge or tag. Never touch `~/projects/fabulexa_composite` or
  `~/projects/leos_claude_starter`. No GitHub CI on sprint branches.

## Decisions

1. **The SCD-2 gate reads its tables from the export config.** Options: the config
   (chosen); the companion manifest; a column-name heuristic widened to `*_id`. The
   manifest records no SCD class today, so using it means a `src/` change to the
   companion writer and a gate that trusts the exporter's own account of itself, which
   the QA scripts refuse by design (data-only). A widened heuristic would still miss a
   renamed window (`effective_from`) and cannot see the `date` election, which changes
   what an inverted window is. The config is the author's declaration, already read by
   `refs_resolve.py`, `trace_domain.py` and `zero_rows.py`, so the gate joins them with
   the same argument order. What would change it: the manifest gaining per-table SCD
   metadata for another consumer.
2. **A declared Type-2 table the gate cannot check is UNGATED (exit 3), never PASS
   and never FAIL.** It is the gates' posture ("a checker that cannot run says so"), and
   `run_gates.sh` already counts UNGATED and exits 3, so it is loud without calling a
   stale dataset a data defect. A config declaring no Type-2 table passes, declaring
   none, like `refs_resolve`'s "no declared FKs". No fallback heuristic over undeclared
   tables: base and source write no Type-2 table, and a supplement's date columns are
   the author's data (CLAUDE.md principle 4). What would change it: a mode that writes
   version windows without `scd: type2`.
3. **Order versions by (valid_from, valid_to NULLS LAST), and under the `date`
   election an inverted window is `valid_from > valid_to`.** dimensional.md § SCD-2:
   an elected date collapses same-day versions to `valid_from = valid_to`; without the
   tie order, two same-day versions read as an overlap.
4. **The `init` fix: a fact-role type's constant fixed references to other types are
   proposed active; the keys block and fact `id from: record_id` stay.** Confirmed on
   the spanning fixture at planning: the unedited proposal's only fact→dim edge is the
   journey fact's (0 orphans); `fact_order` carries no customer or courier column, and
   `fact_parcel` no order column, because those edges are comments. Uncommenting them
   exported with 0 orphans each. On ride-sharing at 5f64ab82 (sprint 1's
   `init-candidate.yaml`) `fact_trip` likewise carries no dim edge. **This re-decides the
   finding's diagnosis (a disagreement, reported):** the election and the fact stubs'
   `record_id` do not break a join the proposal declares. Dims and every `fk` render
   `record_index`; fact ids and `correlation` columns are `record_id`-space by contract
   (key-election.md § Boundaries), so they agree with each other. The defect is that a
   fact's edges are all comments. Options: activate constant fixed edges on fact
   stubs (chosen); activate every candidate (membership edges fan a fact out per
   binding without the role `where`, whose values are data `init` does not read, and
   engine-kind targets have no table name yet); key fact stubs `from: record_index`
   (breaks fact-to-fact correlation joins, which are `record_id` by contract); drop
   fact-role kinds from the keys block (it is one renderer shared by three modes,
   key-election.md § `init` proposals). Tracked references stay candidates: a records-
   grain fact would read the record's last value, not the fact's. What it teaches: an
   unedited star whose facts carry their dimension keys. Residual: on ride-sharing the
   trip's dimensions are reached only through role bindings, so its unedited `fact_trip`
   still has no dim edge; the skill already teaches the role `where`. What would change
   it: role names entering the sidecar (then `init` could propose role-filtered
   membership edges).
5. **The label check is a permanent data-only QA script with a vocabulary file**, not a
   sprint demo. The pack's central promise is "no row names the attack"; a sprint demo
   is deleted at accept, while sprint 5 and section 6 rebuild these exports. Matching is
   exact or JSON-quoted, never substring, so `state__session_developer` keys in the
   audit log and hostnames do not false-positive. It is not a sixth `run_gates.sh` gate:
   it applies to one world's unlabeled tier, not to every export. Rejected: a
   config-only check (proves what was configured, not what was written; `details`
   leaked through a kept column). What would change it: a second unlabeled world.
6. **saas-billing names: keep complex_queries' names where grain and meaning hold.**
   Its exercises query twelve warehouse names (counted in `fabulexa_complex_queries`).
   Keeping them makes the re-vendor a data change, not a rename exercise; a name whose
   table changed meaning would mislead, so it changes and the header says so. The
   format-12 file is read only for that list (the ruling forbids converting it).
7. **saas-billing's `expected-empty.yaml` exists even if empty**, with a header saying
   which census lines make it so, so the pack's gate run reads one convention for every
   world.
8. **parent-child base writes raw sim-time integers; no `rebase:`.** The emit has no
   `runtime` block (a composite emit fact, already filed); base renders raw ns when no
   anchor resolves (base.md § anchor) and needs none. A `rebase:` date would be a date
   the world does not have, and this world exists to show the bundle's own shape. What
   would change it: a teaching use that needs wallclock, then the author declares one
   and the header says it is theirs.
9. **The phase-1 real-emit checks are marketplace (init) and ride-sharing (scd2).** The
   marketplace has constant fact→dim references, including two into one dim
   (`zone_id`, `dest_zone_id`), and one tracked reference that must stay a candidate;
   ride-sharing's skill-test config is the finding's own case (1,140-row `dim_driver`).
   Both run under 0.25 GiB. saas-billing and parent-child exercise the init change
   again in phase 3.
10. **security-logs dimensional changes only its header**, and base not at all
    (it already excludes nothing, ruling 3). Both are re-exported and re-gated once
    because the pack ships them and the SCD-2 gate now checks `dim_server`.
11. **Three phases.** Phase 1 first: later phases gate with the fixed SCD-2 gate, and
    saas-billing is written from the fixed `init`. security-logs and saas-billing are
    separate phases: disjoint worlds, and each phase's review reads its configs whole.
    parent-child rides with saas-billing (one small config). Phases 2 and 3 run as two
    fresh-context steps each: the tool before its configs, the big config before the
    small.
12. **Emits are read from the cache path**, not copied into `docs/examples/<w>/bundle`
    (as sprint 1, decision 11); `run_gates.sh --dataset` takes `--bundle` explicitly.

## What Doesn't Change

- `refs_resolve.py`, `trace_domain.py`, `zero_rows.py`, `determinism.sh` and
  `run_gates.sh`'s matrix, cells and exit codes.
- Dimensional `init`'s dimension stubs, journey facts, engine-kind stubs, names, the
  Type-2 rule and readme text (the finding's other items), and the cross-mode `keys`
  block (`keys_init.py`). Source and streaming `init`.
- The reader, the fixture builder, `exporters/_shared`, the folds, the config models.
- security-logs `base.yaml`; nhs, retail, both ride-sharing worlds' files;
  `tests/port_ledger.yaml` (5 entries); the dataset manifest and pack builder.

## Module Changes Summary

| File | Change |
|------|--------|
| `tools/qa/scd2_windows.py` | Config-driven Type-2 discovery; date election; UNGATED for unchecked declared tables |
| `tools/qa/run_gates.sh` | Passes the config to the SCD-2 gate |
| `src/fabulexa_forge/exporters/dimensional/init.py` | `_active_fact_edges`; fact stubs carry constant fixed edges active |
| `tests/qa/test_scd2_windows.py` | New: the gate's tests |
| `tests/qa/test_run_gates.py` | Planted-overlap matrix test |
| `tests/exporters/dimensional/test_init.py` | Active fact edges; join test; candidate tests re-aimed |
| `tools/qa/label_free.py` | New: the label check |
| `tests/qa/test_label_free.py` | New: its tests |
| `.claude/skills/export-config/SKILL.md` | init and SCD-2 gate passages; skill feedback from phases 2–3 |
| `docs/examples/security-logs/{source,stream,dimensional}.yaml` | Ruling 2; stream rewritten; header |
| `docs/examples/security-logs/{README.md,expected-empty.yaml}` | Rewritten; restated |
| `docs/examples/security-logs/{labels,corrupt}.yaml` | New |
| `docs/examples/saas-billing/{dimensional.yaml,README-overlay.md,custom_tier.csv}` | Rewritten |
| `docs/examples/saas-billing/expected-empty.yaml` | New |
| `docs/examples/parent-child/base.yaml` | Rewritten |
| `docs/examples/parent-child/expected-empty.yaml` | New |
| `docs/sprints/security-logs-and-saas-billing/demos/phase_{1,2,3}_*.py` | Phase demos |

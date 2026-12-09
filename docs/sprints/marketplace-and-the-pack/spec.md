# Sprint: marketplace-and-the-pack

Section 5, sprint 5 of the base-format-15 plan, the last sprint of section 5
(`docs/sprints/section5-triage.md` § Work list, row 5, less the marketplace stream and
preset sprint 4 took; cut 5.25 h). Parent `base-format-15` at tag `base-format-15-36`
(0b5af79). It writes the last named world's examples, applies sprint 4's base naming
rule to nhs and security-logs, commits a guard over every example config, builds the
three format-15 dataset packs, stops for control's release upload, then restamps the
manifest, empties the port ledger and brings the docs to the port's end state.

## Purpose

Finish the format-15 examples and publish them. A student opening
`docs/examples/ride-sharing-marketplace/` finds the two-sided market in every mode: a
warehouse whose facts are the matches and the timelines that explain them (rider wait,
surge by zone, where the drivers are, loyalty churn), the platform's app database in the
live feed's words, the answer key and a corrupted extract. A pack user who runs
`fabulexa-forge datasets get nhs`, `saas-billing` or the new `security-logs` receives a
format-15 bundle and configs that run under the merged wheel, and the security-logs
pack tells them, inside each export's README and in its output names, which products
are the unlabeled hunt and which give the answer away.

## Scope

**Capabilities touched:**
- Example configs: ride-sharing-marketplace `dimensional.yaml`, `source.yaml`,
  `base.yaml`, `corrupt.yaml` (rewritten), `expected-empty.yaml` and `README.md` (new);
  nhs and security-logs `base.yaml` renamed (sprint 4's decision 1); security-logs
  README and two README overlays (new); retail README and `corrupt.yaml` wording.
- Example guard (new): `tests/recipes/test_example_configs.py`, bundle-free, over every
  `docs/examples/*/*.yaml`; `test_no_topic_is_an_engine_kind_name` widened.
- Dataset distribution: three packs built (nhs, saas-billing, security-logs new), the
  manifest's authored fields and then its stamps, the datasets ledger entry removed
  (ledger empty), the workflow's branch skip removed.
- Docs: `docs/PROCESS.md` (a non-additive bump), `CLAUDE.md`, `docs/CAPABILITIES.md`,
  `docs/architecture/README.md`; the corrupt-config skill's one word.

**Not included:**
- The release upload (control's; phase 3 stops for it).
- Any `src/` change outside `src/fabulexa_forge/datasets/manifest.yaml`; any change to
  `tools/build_dataset_pack.py` or the pack layout (decision 8).
- Packing corrupt configs or mixer presets (decisions 8, 9); retail and ride-sharing
  pack entries (ruling 5).
- Deleting the port-ledger mechanism, and the section 6 run list (control's).
- Folder READMEs for nhs and saas-billing (vault finding).

## Breaking Changes

No grammar or behaviour change. Consumer-visible (listed in the plan report's
"Visible to authors and consumers"): nhs and security-logs base exports rename tables;
the marketplace's configs are new; the manifest moves to release `datasets-v11` at
the supported format and gains `security-logs`; the security-logs exports gain a
README overlay. Main's installed wheel pins `datasets-v10` and is untouched.

## Success Criteria

1. The marketplace's dimensional, source and base configs each export on the 5f64ab82
   emit, pass all five QA gates (`run_gates.sh --dataset`), and peak under 4 GiB
   (four DuckDB threads, 3 GiB memory limit, THP recorded). `corrupt` exits 0,
   `defects.json` declares exactly the operations and impacts intended, and the
   dimensional config exports the corrupted output with exit 0.
2. The marketplace's source tables are named `riders`, `drivers`, `zones`, `matches`
   (keys `rider_id`, `driver_id`, `zone_id`, `match_id`), the words its
   `stream.yaml` header fixes; base ships `riders`, `drivers`, `zones`, `matches` and
   `engine__decision` (empty, contract name); `expected-empty.yaml`'s `base:` keys are
   exactly `engine__decision`; `dim_date` is 2026-01-09..2026-02-08.
3. nhs base ships `clinical_events`, `appointments`, `specialty_queues`, and
   `engine__pairing` / `engine__waiter` under contract names; security-logs base ships
   `hosts`, `accounts`, `servers`, `firewall_rules`, `security_events`, and
   `engine__pairing`. No text in either world names a base table by its old name.
4. `tests/recipes/test_example_configs.py` passes over every world with no bundle, and
   each of its rules has a committed negative test that fails the rule on a violating
   copy. `test_no_topic_is_an_engine_kind_name` refuses `queue`, `id`, `decision`,
   `pairing` as well as `engine__*` and the five format-13 names, with a committed
   negative case per added word.
5. "tracked" reads "history-tracked" where the sidecar's `history_tracked` is meant
   (retail README, retail `corrupt.yaml`, corrupt-config skill).
6. Each pack builds twice byte-identically; its members are exactly the bundle triple,
   its configs and the files they name. Every export the pack's commands produce, run
   from the extracted archive, passes all five QA gates and peaks under 4 GiB;
   `label_free.py` passes on security-logs' source export and stream.
7. After control's upload: every manifest entry names `datasets-v11`, carries the
   builder's sha256 and size and the supported `base_format_version`;
   `test_shipped_manifest_version_agreement` passes and leaves the ledger (ledger
   empty); `datasets get` against the real release and every printed command exit 0
   with non-empty stdout, for all three entries.
8. `.github/workflows/datasets.yml` has no `head_ref` skip.
9. Each README's table and `table.column` names exist in the real exports, and each SQL
   block runs on them; recorded in the phase commit message.
10. Sprint-end `~/.claude/handoffs/control2/gate make check` passes with an empty ledger.

## Contracts

No Python contracts: no `src/` signature changes. The tests are specified in phase 2;
configs, READMEs, the manifest and docs in their phases.

## Facts the work is written on (queried at planning, 5f64ab82)

**ride-sharing-marketplace** (`~/.cache/forge-control/emits/5f64ab82/ride-sharing-marketplace/bundle`;
ATLAS.md 112 lines; runtime 2026-01-09T00:00 UTC; `slice_at` 2,592,000,000,000,000 ns
= 30 days, horizon 2026-02-08):
- Types: `rider` 2,369 and `driver` 2,162 (both role `fact`, presentation counters
  from 1, three arrival origins each, one per zone), `zone_market` 3 (role
  `dimension`, listed). No capacity, no influences.
- Engine kinds: `engine__pairing` 6,233 (requester the rider, counterpart the driver;
  active while claimed, released on deactivation); `engine__decision` **0**. Every
  membership table is **0** (`roles__bound`, `roles__output`, the decision bindings).
- `history` 184,650. rider: `state__rider_journey` 35,607, `status` 19,834,
  `run__rider_journey` 6,786, `ride_count` 6,264, `loyalty_band` 4,824; driver:
  `state__driver_journey` 23,203, `status` 12,942, `session_rides` 6,057, `zone`
  5,694 (the driver's current zone); zone_market: `supply_pressure` 1,328,
  `demand_pressure` 620. Every other property: one row per record.
- Lifecycles: rider_journey (requesting, seeking, waiting, enroute, arrived, on_trip,
  tally, idle, penalty, lapsed), driver_journey (available, reviewing, driving,
  repositioning, offline). The atlas's lessons: wait, match success, supply deserts,
  surge episodes, loyalty-driven churn.
- `stream.yaml` and `demo.yaml` are format 15 already (sprint 4); its header fixes the
  extract's words. Unedited proposals (triage): dimensional 0.22 GiB, source 0.55 GiB.

**Calendar spans** (runtime start to start + `slice_at`; the guard's pins, decision 14):
nhs 2023-01-01..2025-12-31; retail 2022-03-01..2025-01-01; ride-sharing
2026-01-05..2026-01-12; ride-sharing-marketplace 2026-01-09..2026-02-08; saas-billing
2026-01-01..2030-12-31; security-logs 2026-01-05..2026-04-05 (anchor 08:00);
parent-child has no runtime and no dimensional config. The committed dimensional
calendars of saas-billing (2025-12-01..2031-12-31) and security-logs
(2026-01-01..2026-04-30) are wider than their spans and cover them.

**The pack machinery** (read at planning): the builder reads the entry by name from the
shipped manifest, packs `bundle/{run.duckdb,base.json,ATLAS.md}`, the entry's
`configs` and every supplement and `readme_overlay` they name, and refuses any
`configs` file whose top level has neither `mode` nor `streams` (a corrupt config or a
mixer preset). `tests/test_cli_datasets.py:86` and `tests/datasets/test_manifest.py:48`
pin the shipped names `["saas-billing", "nhs"]`. Bundles: nhs 32 MB, saas-billing
78 MB, security-logs 55 MB. The version-literal hygiene test scans `.py` and `.md`
only, so `manifest.yaml` may carry the stamped integer.

## Phases

### Phase 1: The marketplace

**Delivers:** the marketplace's `dimensional.yaml`, `source.yaml`, `base.yaml`,
`corrupt.yaml` (rewritten from `init` and the atlas), `expected-empty.yaml` and
`README.md` (new). Each export gated and peaked once; corrupt run once and its output
exported once.
**Demo:** `phase_1_marketplace.py`, which needs no emit:
- loads the four configs through their loaders (`load_export_config`,
  `load_corrupt_config`) and prints each one's tables;
- asserts no table outside base is a kind-vocabulary name or starts with `engine__`,
  and no config has `exclude`;
- asserts source's tables include `riders`, `drivers`, `zones`, `matches` with the key
  columns `rider_id`, `driver_id`, `zone_id`, `match_id`;
- asserts base's names are `riders`, `drivers`, `zones`, `matches` and that
  `engine__decision` is not renamed; `expected-empty.yaml`'s `base:` keys are exactly
  `engine__decision`;
- asserts `date_dimension` is 2026-01-09..2026-02-08;
- asserts every corrupt target table is one of the marketplace sidecar's table names
  (a literal list from 5f64ab82) and none is a format-13 name;
- asserts every table and `table.column` token in `README.md` is a declared table (or
  `dim_date`) or a declared column of one.
**Contracts:** none.
**Steps:** `source (dimensional.yaml, expected-empty's dimensional section, the demo,
the warehouse run) → source (source.yaml, base.yaml, corrupt.yaml, their sections,
README.md, their runs, skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/ride-sharing-marketplace/dimensional.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/source.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/base.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/corrupt.yaml` |
| Create | `docs/examples/ride-sharing-marketplace/expected-empty.yaml` |
| Create | `docs/examples/ride-sharing-marketplace/README.md` |
| Create | `docs/sprints/marketplace-and-the-pack/demos/phase_1_marketplace.py` |
| Modify | `.claude/skills/export-config/SKILL.md`, `.claude/skills/corrupt-config/SKILL.md` (only where wrong or silent) |

(The README is example content, not an architecture doc.)

**`dimensional.yaml`** (from `init --mode dimensional`, ATLAS.md and the skill; the
marketplace analytics team's star; decision 4):
- `dim_rider`, `dim_driver`: type 1, each side's constant description (contact, home,
  payment card; vehicle, plate), with zone fks (`pickup_zone`/`dropoff_zone` for the
  rider, `base_zone` for the driver; the implementer checks which are constant on the
  sidecar).
- `dim_zone` over `zone_market`: type 1 (the three zones' place attributes).
- `fact_match` (records grain over `engine__pairing`): rider and driver fks, matched
  and released instants. 6,233 rows; the header says three are still held at the
  horizon.
- Timelines as facts, not type-2 dims (decision 4): the rider journey
  (`state__rider_journey`; where `seeking`/`waiting` is the wait and the outcomes are
  read), the driver journey, the zone pressure series (demand and supply: surge), the
  driver's current zone (supply deserts) and the rider's loyalty band (churn). The
  implementer judges grain (history vs history_interval) and names per the skill, and
  may merge or drop one with the reason in the header.
- No membership facts (every collection is empty) and no decision facts (no
  decisions); the header says so.
- `dim_date` 2026-01-09..2026-02-08 (30 days, 31 dates).
- The header: census, what each table teaches (wait, match success, surge, deserts,
  churn), the traps.

**`source.yaml`** (from `init --mode source`, the atlas and the skill; the platform's
app database; decision 5): `riders`, `drivers`, `zones`, `matches` keyed `rider_id`,
`driver_id`, `zone_id`, `match_id` (stream header words); `matches.rider_id` and
`matches.driver_id` join the two sides; `versions`, the audit log of tracked changes,
if the skill's judgement keeps it (record the call). No events table: the world has no
decisions. Header counts queried on the emit.

**`base.yaml`** (decision 3): excludes nothing; `riders`, `drivers`, `zones`,
`matches`; `engine__decision` ships empty under its contract name. Keys and column
renames follow source's. The header states the census and why the empty kind ships.

**`corrupt.yaml`** (corrupt-config skill; decision 6): the old file's three defect
families on format-15 tables, re-sized to 2,369 riders and 6,233 matches: MNAR-missing
rider data on `records__rider` (`where` takes exact values only), double-recorded
matches (`duplicate_rows` on `records__engine__pairing`), a telemetry outage
(`drop_events` on `history` for a property the warehouse reads, so the outage is
visible in the export; the header says which). The header gives counts and that the
output composes with any export config.

**`expected-empty.yaml`**: `dimensional:` and `source:` list each declared table that
exports empty (`{}` if none, said in the header); `base:` lists `engine__decision` (0
rows: the world makes no decisions; its events are matches).

**`README.md`** (as ride-sharing's and retail's): the world in two sentences; each file,
what it teaches and its command (bundle convention
`docs/examples/ride-sharing-marketplace/bundle`, built with composite's
`tools/regen_example_bundles.sh`); two lessons with SQL on the warehouse (rider wait
and match success by zone and hour; surge from the two pressures), the corrupt run and
`defects.json`, the traps (no decisions: the matches are the events). No sprint,
phase, decision or ruling numbers.

**Tests:** none new (phase 2's guard covers these files).

**Gate (phase 1):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   (about 1.5 min).
2. Real-emit evidence runs on the marketplace emit, each once,
   `~/.claude/handoffs/control2/gate --exclusive /usr/bin/time -v timeout 300 ...`, THP
   recorded: dimensional, source, base to DuckDB with peaks; `run_gates.sh --dataset
   <out> --config <cfg> --bundle <emit> --expected-empty
   docs/examples/ride-sharing-marketplace/expected-empty.yaml`, 5/5 each; `corrupt`
   (exit 0, `defects.json` read against the intent); the dimensional export of the
   corrupted output (exit 0); the README check (names in `duckdb_columns()`, every SQL
   block runs), recorded in the commit message.

### Phase 2: The answer keys renamed, the guard and sprint 4's notes

**Delivers:** nhs and security-logs `base.yaml` in the domain's words (sprint 4's
decision 1); the security-logs README and its two overlays (decision 10); the
"history-tracked" wording; the bundle-free example guard and the widened topic test.
**Demo:** `phase_2_names_and_guard.py`, which needs no emit: prints nhs's and
security-logs' base names (from `rename`) beside their engine kinds; asserts decision 2's
name lists; runs every guard rule over every world and prints each rule's verdict;
asserts `README-hunt.md` contains no token of `labels.yaml` as a word and that
`source.yaml` names it as its overlay while `dimensional.yaml` and `base.yaml` name
`README-evaluate.md`; asserts every table and `table.column` token in the security-logs
README is a declared table or column of its configs.
**Contracts:** none.
**Steps:** `source (nhs base.yaml, security-logs base.yaml, README.md, the two
overlays and the three overlay lines, the retail and corrupt-config wording, the demo,
a development export of each renamed base config) → author
(tests/_support/kind_vocabulary.py, tests/recipes/test_example_configs.py,
tests/recipes/test_demo_presets.py)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/nhs/base.yaml` |
| Modify | `docs/examples/security-logs/base.yaml` |
| Modify | `docs/examples/security-logs/source.yaml` (the `readme_overlay` line and any header naming a base table) |
| Modify | `docs/examples/security-logs/dimensional.yaml` (the same) |
| Modify | `docs/examples/security-logs/README.md` |
| Create | `docs/examples/security-logs/README-hunt.md` |
| Create | `docs/examples/security-logs/README-evaluate.md` |
| Modify | `docs/examples/retail/README.md` (the "tracked" wording) |
| Modify | `docs/examples/retail/corrupt.yaml` (the same) |
| Modify | `.claude/skills/corrupt-config/SKILL.md` (the same) |
| Create | `tests/_support/kind_vocabulary.py` |
| Create | `tests/recipes/test_example_configs.py` |
| Modify | `tests/recipes/test_demo_presets.py` |
| Create | `docs/sprints/marketplace-and-the-pack/demos/phase_2_names_and_guard.py` |

**nhs `base.yaml`** (decision 2): `records__engine__decision` → `clinical_events`,
`records__engine__booking` → `appointments`, `records__engine__queue` →
`specialty_queues`; `engine__pairing` and `engine__waiter` unchanged. Key and column
words follow source's for the same rows where source has them (`clinical_events`,
`appointments`); `specialty_queues` keeps `queue_key`, which `consultants.queue_key`
joins. The RENAME paragraph, the "(contract names)" section comment, and every
description saying "source.yaml ships it as …" or "join to engine__queue.queue_key"
are restated.

**security-logs `base.yaml`** (decision 2): `host` → `hosts`, `account` → `accounts`,
`server` → `servers`, `firewall_rule` → `firewall_rules`, `security_event` →
`security_events`; `engine__pairing` unchanged. The RENAME line is restated, and the
header's stale tier text ("the dimensional and source exports … hide the columns that
label the attack") is restated for the two tiers: source and stream unlabeled, the
warehouse and base labeled. It gains `readme_overlay: README-evaluate.md`.

**The overlays** (decision 10; `## overview` slot only, so one file can serve two
configs): `README-hunt.md`, named by `source.yaml`: this is the unlabeled tier, what a
SIEM store holds, and the README's "What to look for (no spoilers)" questions;
it contains no `labels.yaml` token. `README-evaluate.md`, named by `dimensional.yaml`
and `base.yaml`: this is the labeled tier, it gives the answer away, use it to score a
hunt or label a training set, never as the student's hunting data.

**security-logs `README.md`**: base's table names in the config table; how to get the
emit and configs without composite (`fabulexa-forge datasets get security-logs`, the
pack's `bundle/`); the overlays named; commands unchanged otherwise.

**"history-tracked"** (sprint 4's review O5): where the retail README, retail
`corrupt.yaml` and the corrupt-config skill call `prop__phone` / `prop__street_address`
"tracked" meaning the sidecar's `history_tracked: true` (their `temporal_class` is
`constant`), say "history-tracked". Nowhere else.

**`tests/_support/kind_vocabulary.py`** (decision 16): the one home of the rule both
tests apply. `KIND_VOCABULARY`: `actor`, `entity`, `resource`, `journey_instance`,
`tick_decision`, `queue`, `id`, `decision`, `pairing`; `ENGINE_PREFIX = "engine__"`; one
function `kind_vocabulary_violation(word: str) -> str | None` returning the reason a
name word is kind vocabulary (equal to a vocabulary word, or starting with the prefix),
`None` otherwise.

**`tests/recipes/test_example_configs.py`** (decisions 14, 15): every rule a function
returning a list of violation strings, a positive test parametrized over the worlds
(`docs/examples/*/` holding at least one `.yaml`) asserting `[]`, and a negative test
per rule that builds a violating config in `tmp_path` (a copy of a real example with
one edit) and asserts the violation names the file and the offence. The model is
`tests/datasets/test_manifest_hygiene.py`. Rules:
- **R1, every YAML is a known shape and loads.** `demo.yaml`, `expected-empty.yaml` and
  `labels.yaml` are data files (skipped by name); every other top-level `*.yaml` loads
  through the loader its shape names (`mode` → `load_export_config`, `streams` →
  `load_stream_config`, `operations` → `load_corrupt_config`); an unknown shape is a
  violation. Negative cases: a copy with `sub_types:` on a source table (the loader
  refuses it: this is how "no `sub_types`" is enforced) and a file of unknown shape.
- **R2, no output name is kind vocabulary.** Dimensional table names with a leading
  `dim_` / `fact_` removed, source table names, base `rename` names, and each stream
  topic's last dotted segment (`build_topic_set`) pass `kind_vocabulary_violation`.
  Base's unrenamed engine kinds are R4's concern, not R2's. Negative: a copy with
  `fact_pairing`, and one with a stream named `engine__pairing`.
- **R3, base excludes nothing.** No base config sets `exclude`. Negative: a copy with
  `exclude: [engine__pairing]`.
- **R4, base names an engine kind in the domain's words iff it has rows.** For every
  engine kind a base config names (in `keys` or `rename`): it has a `rename` `name:`
  unless `expected-empty.yaml`'s `base:` section lists it, and an allowlisted one has
  no `name:`. Negatives: nhs's base with the `clinical_events` name removed;
  security-logs' base with a name on `engine__pairing`.
- **R5, the calendar covers the emit's span.** Each world with a dimensional config has
  a pinned span (the Facts section's list, 5f64ab82) and its `date_dimension` covers
  it (`from` ≤ span start, `to` ≥ span end); a dimensional world without a pin is a
  violation. Negative: a copy whose `to` is one day short.

**`tests/recipes/test_demo_presets.py`** (decision 17):
`test_no_topic_is_an_engine_kind_name` applies `kind_vocabulary_violation`, so it also
refuses `queue`, `id`, `decision`, `pairing`; a negative test parametrized over those
four words loads a copy of the marketplace `stream.yaml` with one stream renamed to
`marketplace.<word>` and asserts the check reports it. The module docstring's list
follows.

**Gate (phase 2):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   (about 1.5 min; new test files).
2. One development export each of nhs `base.yaml` and security-logs `base.yaml` under
   `gate --exclusive timeout 300`, to catch plan-time errors and see the overlay in the
   security-logs base README. These are not evidence; phase 3's pack runs are
   (decision 12). Say so in the commit message.

### Phase 3: The packs, built and gated, then the upload stop

**Delivers:** the manifest's authored fields for three entries (decision 11); the
two tests that pin the shipped names; the three archives built twice and identical;
every export of every pack run once from the extracted archive and gated; then the stop.
**Demo:** `phase_3_packs.py`: builds each pack (through `build_pack`, reading the
worktree's gitignored `docs/examples/<name>/bundle`) into two temp dirs and asserts the
bytes are identical; asserts each archive's member list equals the expected list
(decision 8); prints each stamp fragment; asserts every entry's commands name only its
configs and that security-logs' output names carry the tier (decision 13). Needs the
three bundles copied in (below).
**Contracts:** none.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/datasets/manifest.yaml` (authored fields only) |
| Modify | `tests/test_cli_datasets.py` (the shipped names list) |
| Modify | `tests/datasets/test_manifest.py` (the same) |
| Create | `docs/sprints/marketplace-and-the-pack/demos/phase_3_packs.py` |

**Setup:** copy each world's 5f64ab82 bundle into the worktree's gitignored
`docs/examples/<name>/bundle` (nhs, saas-billing, security-logs; the marketplace's for
phase 1), from `~/.cache/forge-control/emits/5f64ab82/<name>/bundle`. Never commit it.

**The manifest's authored fields** (decisions 8, 11, 13, 14), entry order saas-billing,
nhs, security-logs:
- saas-billing: `configs: [dimensional.yaml]`; command unchanged; description checked
  against the atlas and the format-15 counts.
- nhs: `configs: [dimensional.yaml, source.yaml, base.yaml, stream.yaml]`; commands
  unchanged; description checked against the atlas.
- security-logs (new): `configs: [source.yaml, stream.yaml, dimensional.yaml,
  base.yaml]`; commands in that order, outputs named for the tier:
  `security-logs-siem-unlabeled.duckdb`, the stream to stdout,
  `security-logs-warehouse-labeled.duckdb`, `security-logs-answer-key.duckdb`; a
  description that names the two tiers. Its stamped fields are first-time placeholders
  (`datasets.md` § Pack builder): url
  `https://github.com/leogodin217/fabulexa_forge/releases/download/datasets-v11/security-logs.tar.gz`,
  sha256 sixty-four `0`, `size_bytes: 1`, `base_format_version: 1`.
- nhs's and saas-billing's stamped fields are not touched until phase 4.
- `tests/test_cli_datasets.py:86` and `tests/datasets/test_manifest.py:48` pin
  `["saas-billing", "nhs", "security-logs"]`; their order assertions stay.

**Build:** `uv run python tools/build_dataset_pack.py <name> --out <dir>` for each name,
twice into two dirs, `cmp` each pair. Record path, size and sha256.

**Gate (phase 3):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets tests/test_cli_datasets.py tests/test_version_literal_hygiene.py`
   (about 1.6 min). The datasets entry still xfails (strict), as the ledger says.
2. Evidence runs from each archive extracted to a temp dir, each once, `gate
   --exclusive /usr/bin/time -v timeout <n>`, THP recorded, at the default four
   threads and 3 GiB limit (decision 12):
   - every export the entry's commands name, to DuckDB, with its peak; then
     `run_gates.sh --dataset <out> --config <pack>/<cfg> --bundle <pack>/bundle
     --expected-empty docs/examples/<name>/expected-empty.yaml`, 5/5 each;
   - each pack's stream config once with `--fmt jsonl --sink file --out <dir> --fast`,
     with its peak;
   - `tools/qa/label_free.py --labels docs/examples/security-logs/labels.yaml` on the
     security-logs source export (`--dataset`) and stream (`--stream-dir`): exit 0;
   - the security-logs README check on the base and source exports (names, SQL), and
     the overlay present in each companion README.
   - Timeouts: `timeout 300` for nhs dimensional and base, security-logs dimensional
     and base and every stream; `timeout 900` for nhs source and saas-billing
     dimensional `run_gates`; `timeout 1200` for security-logs source `run_gates` (its
     determinism gate re-exports a 3 GiB extract twice). Write each longer bound's
     reason in the status file before its run.
   - Every result goes in the phase commit message: per export, peak GiB and gates.
3. **Stop.** After the phase commit, the orchestrator ends its turn with "Control
   session: UPLOAD NEEDED", listing each archive's absolute path, size in bytes and
   sha256, the phase commit, and the proposed release notes (decision 13). Phase 4
   does not start until control replies with the asset URLs.

### Phase 4: The release restamped, the ledger emptied, the docs

**Precondition:** control's reply naming release `datasets-v11` and its three asset
URLs. If a URL differs from the pattern
`.../releases/download/datasets-v11/<name>.tar.gz`, use control's.
**Delivers:** the manifest's stamps; the empty ledger; the workflow without its skip;
the docs at the port's end state; the real `get` run.
**Demo:** `phase_4_release.py`, offline: loads the shipped manifest; asserts every entry
is at `SUPPORTED_BASE_FORMAT_VERSION`, its url names `datasets-v11/<name>.tar.gz`, and
its sha256 and size equal the phase 3 build's (recomputed by building to a temp dir);
prints `datasets list`; asserts `tests/port_ledger.yaml` holds no entry and
`.github/workflows/datasets.yml` has no `head_ref` condition.
**Contracts:** none.
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/datasets/manifest.yaml` (url, sha256, size_bytes, base_format_version) |
| Modify | `tests/port_ledger.yaml` |
| Modify | `.github/workflows/datasets.yml` |
| Modify | `docs/PROCESS.md` |
| Modify | `CLAUDE.md` |
| Modify | `docs/CAPABILITIES.md` |
| Modify | `docs/architecture/README.md` |
| Create | `docs/sprints/marketplace-and-the-pack/demos/phase_4_release.py` |

(The docs are listed because the brief puts them in this sprint, decision 19.)

- **Manifest:** paste each builder fragment (sha256, size_bytes, base_format_version)
  and control's URL into its entry. Nothing else changes.
- **Ledger:** `test_shipped_manifest_version_agreement` now passes; remove its entry
  and the empty `datasets:` key, leaving the file in the form the ledger loader reads
  as empty (`tests/_support/port_ledger.py`); name the removal and the count (1 → 0)
  in the commit message. The mechanism stays (section 6 deletes it).
- **Workflow:** delete `if: github.head_ref != 'base-format-15'` and the comment
  above it; correct the stdout-size comment if the measured stream outputs exceed it.
- **`docs/PROCESS.md`** (decision 19): § Adopting a contract version bump gains what to
  do when phase 1 cannot go green additively (a non-additive bump), self-contained
  and version-free: a long-lived branch off main that main never merges into, main
  taking fixes only; a port ledger of strict expected failures by test area, each
  entry removed only by the port that makes it pass, empty before the merge; one
  design per mode or area, probed against real emits before its sprint; a triage
  before the examples; examples rewritten from `init` and the atlas, never converted;
  dataset packs rebuilt and uploaded to a new release before the merge (the installed
  wheel pins the old release's URLs, so the new one is marked not-latest until the
  merge), and the datasets workflow skip removed so the merge PR runs the real `get`.
  It names no version number (hygiene test).
- **`CLAUDE.md`:** the stale items, each checked against `contract/base-format.md`: the
  conformance range in the Phase Status table (the contract defines C1–C20; state what
  `validate` runs); the Vocabulary list (drop "provenance opt-in" if the contract no
  longer has it; add the format's own terms an author meets: declared record type,
  engine kind, collection, lifecycle); anything else that describes the four-kind
  model. Nothing else.
- **`docs/CAPABILITIES.md`:** the port paragraph (lines 40-47) says the ledger is empty;
  the dataset-pack entries and examples at their end state.
- **`docs/architecture/README.md`:** § The port ledger states the ledger is empty; the
  Status rows in step. (The triage's line-95 parent-child example is already fixed.)

**Gate (phase 4):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets tests/test_cli_datasets.py tests/test_version_literal_hygiene.py tests/_support/test_port_ledger.py`
   (about 1.7 min). Read the summary: no xfailed datasets case remains.
2. The real release, each entry once: `uv run fabulexa-forge datasets get <name> --dir
   <tmp>/<name>` (network), then every printed command exactly as printed from a
   working dir, each under `gate --exclusive /usr/bin/time -v timeout 900`: exit 0 and
   non-empty stdout, as the workflow judges; peaks recorded. Every printed command and
   its result goes in the commit message.

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` runs once, on the final committed
tree: the ledger check and the acceptance gate. Expected: green with an empty ledger.
For TRIAL.md, record each phase gate's minutes and anything this run caught that a
phase gate missed.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Area suites run in shuffled order. Never pass `-p no:randomly`, not even while
  debugging. Every phase runs `tests/test_version_literal_hygiene.py`. Name each suite
  and its minutes in the phase note.
- Single tests and one-off scripts run under `timeout 300`. A longer bound needs its
  reason in `~/.claude/handoffs/forge-control/status/<session>.md` before the run
  starts. A timeout is a failure to diagnose.
- A background gate reports pytest's or make's own exit code, never a trailing
  `tee`'s. Read pytest's summary line before any commit.
- `make check` and a full pytest go through `~/.claude/handoffs/control2/gate`.
- Every real-emit run goes through `~/.claude/handoffs/control2/gate --exclusive`, one
  at a time: an export, stream or corrupt run, a gate run on its output, and every
  development export. So does every peak measurement.
  - Run at the default four DuckDB threads and the 3 GiB memory limit
    (`FABULEXA_FORGE_DUCKDB_THREADS` and `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` unset).
  - Take the peak from `/usr/bin/time -v`, with
    `cat /sys/kernel/mm/transparent_hugepage/enabled` recorded beside it.
  - Never `flock` the lock files. Area suites, pre-commit and targeted pytest need no
    gate. Each evidence run runs once; its output is its evidence.
- Behaviour is proven on synthetic builder emits; this sprint changes no behaviour.
  The guard and the topic test need no emit. README checks are proven first by each
  phase demo's config-level twin.
- Record export-side evidence (peaks, gate results, README name and SQL checks, build
  sha256s, every printed command) in the phase commit message, never only in scratch.
- Emits: `~/.cache/forge-control/emits/5f64ab82/<world>/bundle`, read only; copies in
  `docs/examples/<world>/bundle` (gitignored). Outputs go to a temp dir. Nothing under
  `docs/examples/*/exports` or `docs/examples/*/bundle`, and no archive, is committed.
- Phase reviews list every file of the diff they read and cite each claim's deciding
  test or run by file and line. Configs, READMEs and overlays are read in full. An
  approval without both is re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and
  proves it with `cmp`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command.
  Write `"${S:?}"/"${f:?}"`, never `$S/$f`. Never use a command substitution or a path
  read from a file, and never chain `rm` after another command.
- Never write a bare base-format version literal in a test or source file. Compare
  against `SUPPORTED_BASE_FORMAT_VERSION` (`test_version_literal_hygiene` refuses a
  bare literal; it scans `.md` and `.py`, `docs/examples` prose included).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Write every config from the world's `init` proposal and `ATLAS.md`, with the skill
  and with domain table names, never converted from the format-13 file (it may be read
  for the lesson it taught). Query header counts on the 5f64ab82 emit. Where a skill
  was wrong or silent, fix it in the same phase and say so. Keep emit-specific figures
  out of the skills.
- Check a premise against the file before writing a claim on it.
- Shipped example files carry no sprint, phase, decision or ruling numbers.
- Do not push, merge, tag or upload. Never touch `~/projects/fabulexa_composite` or
  `~/projects/leos_claude_starter`. No GitHub CI on sprint branches.

## Decisions

1. **Four phases: the marketplace, then the renames and the guard, then the packs and
   the stop, then the release and the docs.**
   - The guard covers every world, so it lands after the last format-13 configs (the
     marketplace's) are gone; a guard over a world still at format 13 would need an
     exclusion or a ledger entry, and both hide what it guards.
   - The renames land before the packs: nhs and security-logs base are pack content.
   - Phase 3 ends at the upload because everything after it reads the release.
   - The docs go with the restamp: they describe the end state (empty ledger, packs at
     `datasets-v11`), which exists only then.
   - Rejected: docs before the stop (true for one phase only); a fifth docs-only phase
     (no natural demo; it would be merged back).
2. **The base renames are sprint 4's decision 1, applied as listed; key words follow
   source's.** nhs: `clinical_events`, `appointments`, `specialty_queues`; security-logs:
   `hosts`, `accounts`, `servers`, `firewall_rules`, `security_events`; the empty kinds
   keep contract names. A teacher grading a student's query against the answer key
   then meets the same table and key words the student used. `specialty_queues` keeps
   `queue_key` because `consultants.queue_key` is the column that joins it. What would
   change it: a consumer reading base exports by contract name (none does).
3. **The marketplace's base ships `riders`, `drivers`, `zones`, `matches`, and
   `engine__decision` empty under its contract name.** Decision 1's rule: names from
   source's words, and an empty kind keeps the contract name that tells a teacher
   exactly which engine surface the world never uses. Base writes no membership table,
   so the empty collections need no allowlist entry.
4. **The marketplace's warehouse: the sides as type-1 dimensions, the matches as the
   fact, every timeline a fact.**
   - The agents are what the market is sliced by; their descriptions are constant.
   - Their tracked properties are operational state (status, current zone, pressure,
     loyalty), changing thousands of times: as type-2 dims a driver would version on
     every trip. As facts they are the series the atlas's lessons read (wait, deserts,
     surge, churn). This is ride-sharing's decision 12 and the format-13 config's own
     lesson, re-derived on format-15 counts.
   - `fact_match` is the events table, because this world's events are pairings.
   - Rejected: type-2 `dim_zone` over the pressures (600-1,300 versions of three rows);
     a decision fact (there are none).
5. **The marketplace's source uses the stream's words and ships no events table.** The
   stream header fixed `riders`, `drivers`, `zones`, `matches` so a consumer joins the
   feed to the extract without translation (sprint 4's decision 7). The event log
   would be the empty decisions; an app database does not keep an empty log of
   something its domain never does. Rejected: an empty `events` table to mirror other
   worlds (teaches a table with no meaning).
6. **The marketplace's corrupt keeps its three defect families, re-targeted and
   re-sized, and one run exports the corrupted output.** Same reasoning as retail's
   and nhs's: missing data, duplicates and lost events are the three a teacher wants
   first; the outage lands on a property the warehouse reads so students can see it.
7. **The marketplace gets a README** (sprint 4's decision 8): a repo example needs an
   entry point; the lessons are shown with SQL checked on the real export.
8. **Each pack holds what its configs need, and the builder is not changed.**
   - nhs: `dimensional.yaml` (with `README-overlay.md`), `source.yaml`, `base.yaml`,
     `stream.yaml`. saas-billing: `dimensional.yaml` (with `README-overlay.md` and
     `custom_tier.csv`). security-logs: `source.yaml` (with `README-hunt.md`),
     `stream.yaml`, `dimensional.yaml` and `base.yaml` (with `README-evaluate.md`).
     Each with the bundle triple.
   - Not packed: `corrupt.yaml`, `demo.yaml`, `expected-empty.yaml`, `labels.yaml`.
     The builder refuses a config that is neither an export nor a stream config, and
     the pack contract (`datasets.md` § Pack) excludes demo glue. The QA files feed
     repo-side tools a wheel user does not have. nhs's v10 pack held the same four
     configs, so no pack user loses anything.
   - Rejected: teaching the builder corrupt configs (a new pack capability, its own
     design, with workshop as the consumer to ask). Filed for the vault.
9. **nhs's `demo.yaml` does not ship** (sprint 3's decision 14). A pack user has no
   launcher: `dev/demo/run.sh` is repo-side, and no CLI verb reads a preset (the mixer
   takes `--join` flags). Shipping it needs a builder and contract change for a file
   the user cannot run, and the workflow could not run a mixer command (no broker in
   CI). What would change it: a `mixer --preset` input.
10. **security-logs' tiers travel inside the pack, in three places.**
    - The pack has no folder README, so ruling 2's lesson (hunt in source and stream,
      evaluate in the warehouse and the key) would not reach a pack user, and a
      teacher could hand out the labeled warehouse.
    - Overlays put the lesson where it is read: the source export's README is the
      student handout (the unlabeled tier and the no-spoiler questions); the
      warehouse's and base's carry the warning. `## overview` only, so one file serves
      two configs without table-slot drift.
    - The output names (decision 13) and the manifest description say it again at the
      moment of use.
    - The overlay is prose in the export's companion README, not a table, so
      `label_free.py` does not read it; phase 2's demo checks the hunt overlay against
      `labels.yaml` instead.
    - Rejected: description only (one line in `datasets list`, read once);
      packing `README.md` (a builder and contract change).
11. **The manifest's authored fields are committed in phase 3, its stamps in phase 4.**
    The builder reads the entry from the shipped manifest, so the entry exists before
    the build (`datasets.md`: "the entry comes first; the builder stamps it"). The
    ruling puts every stamp after the upload, so the new entry carries the documented
    first-time placeholders and the two existing entries keep their v10 stamps until
    then. The version test stays a strict expected failure through phase 3, as the
    ledger says. Rejected: building from an uncommitted manifest edit (the archive
    would come from a tree no commit holds); stamping before the upload (against the
    ruling, and it would name assets that do not exist yet).
12. **The pack exports' evidence runs are made from the extracted archives, once, in
    phase 3.** That is what a pack user runs: the packed configs and bundle, byte for
    byte. Phase 2's base exports are development runs only, so no check runs twice.
    Phase 4's `get` run is a different check (the release path), as the workflow is.
13. **The release notes and the commands.** nhs's and saas-billing's commands are kept
    (their output names are already what installed users know). security-logs' commands
    run the hunt products first and name each output for its tier. The proposed release
    notes (in the UPLOAD NEEDED report): what `datasets-v11` holds (three packs at the
    supported format, emits from composite 5f64ab82), that security-logs is new and
    has two tiers, that nhs and saas-billing are rebuilt (saas-billing 533 companies,
    not 541), that the `datasets-v10` airline-ops asset is not carried forward, and that
    it is not-latest until forge's base-format-15 merge.
14. **The guard is five rules over every `docs/examples/*/*.yaml`, needing no bundle;
    the calendar rule is coverage, not equality.**
    - The rules are the invariants that hold for every world today: every file is a
      known shape and loads (which is how `sub_types` is refused), no output name is
      kind vocabulary, base excludes nothing, base names an engine kind iff it has
      rows, the calendar covers the emit's span.
    - Coverage, because saas-billing's and security-logs' calendars are deliberately
      wider than their spans; equality would fail two committed worlds that are right.
      Dates outside the span are already caught on real exports by `refs_resolve`.
    - The spans are pinned from 5f64ab82 in the test; a regenerated emit updates them
      with the configs.
    - Rejected: equality (false for two worlds); reading the span from a bundle (absent
      in CI).
    - What would change it: a `date_dimension` the grammar derives from the emit.
15. **Each rule's mutant is a committed negative test, not a scratch run.** A negative
    test that builds the violation in `tmp_path` proves the rule non-vacuous on every
    run, which a scratch mutant proves once. This is `test_manifest_hygiene.py`'s
    pattern. Rejected: scratch mutants recorded in a commit message (they decay).
16. **One vocabulary, one home.** `tests/_support/kind_vocabulary.py` holds the word list
    and the prefix rule; the guard and the topic test both read it, so widening one
    widens both. Rejected: two lists (they drifted once already: demo 3 and the test).
17. **The topic test is widened as asked, with a negative case per added word.** It
    stays the preset contract the mixer demo reads; the guard's R2 covers stream
    configs without a preset (security-logs) too, through the same function.
18. **"history-tracked" only where the sidecar flag is meant.** Elsewhere "tracked" is
    the temporal class, and is correct.
19. **The docs ship in this sprint, against the skill's default.** The brief puts them
    in scope because they describe the port's end state, which this sprint reaches.
    PROCESS.md's text is self-contained and names no soon-deleted section: section 6
    deletes the ledger mechanism, and the practice outlives it.
20. **The empty ledger file stays.** The ledger is empty once the version test passes;
    the hook and the file are section 6's to delete.

## What Doesn't Change

- `src/` except `src/fabulexa_forge/datasets/manifest.yaml`; `tools/` entirely
  (`build_dataset_pack.py`, `tools/qa/*`).
- The marketplace's `stream.yaml` and `demo.yaml`; `dev/demo/`.
- nhs, saas-billing, retail, ride-sharing and parent-child configs other than those
  listed; `docs/examples/*/expected-empty.yaml` other than the marketplace's new one.
- `docs/architecture/datasets.md` (the pack contract is unchanged).
- The port-ledger mechanism (`tests/_support/port_ledger.py`, the hook).

## Module Changes Summary

| File | Change |
|------|--------|
| `docs/examples/ride-sharing-marketplace/{dimensional,source,base,corrupt}.yaml` | Rewritten from `init` and the atlas |
| `docs/examples/ride-sharing-marketplace/{expected-empty.yaml,README.md}` | New |
| `docs/examples/nhs/base.yaml` | Engine kinds in the domain's words |
| `docs/examples/security-logs/{base,source,dimensional}.yaml` | Base renamed; overlay lines; tier text |
| `docs/examples/security-logs/{README.md,README-hunt.md,README-evaluate.md}` | README updated; two overlays new |
| `docs/examples/retail/{README.md,corrupt.yaml}`, `.claude/skills/corrupt-config/SKILL.md` | "history-tracked" |
| `.claude/skills/export-config/SKILL.md` | Where wrong or silent |
| `tests/_support/kind_vocabulary.py` | New: the kind-vocabulary rule |
| `tests/recipes/test_example_configs.py` | New: the five-rule guard with negatives |
| `tests/recipes/test_demo_presets.py` | Topic test widened, negatives per word |
| `src/fabulexa_forge/datasets/manifest.yaml` | security-logs entry; then `datasets-v11` stamps |
| `tests/test_cli_datasets.py`, `tests/datasets/test_manifest.py` | Shipped names include security-logs |
| `tests/port_ledger.yaml` | 1 → 0 entries |
| `.github/workflows/datasets.yml` | Branch skip removed |
| `docs/PROCESS.md`, `CLAUDE.md`, `docs/CAPABILITIES.md`, `docs/architecture/README.md` | Port end state |
| `docs/sprints/marketplace-and-the-pack/demos/phase_{1,2,3,4}_*.py` | Phase demos |

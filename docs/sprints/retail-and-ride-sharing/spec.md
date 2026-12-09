# Sprint: retail-and-ride-sharing

Section 5, sprint 4 of the base-format-15 plan (`docs/sprints/section5-triage.md`
§ Work list, row 4; cut 5.25 h). Parent `base-format-15` at tag `base-format-15-35`
(8037c18). It also takes the marketplace's preset (its `stream.yaml` and `demo.yaml`)
and the fourth demo-preset test from row 5, because the ledger's third join entry is
the marketplace's (decision 4), and it decides the base engine-kind naming rule for
every world (decision 1).

## Purpose

Write the retail and ride-sharing examples for base format 15 on the 5f64ab82 emits,
as teaching examples a reader opens in the repo: each world's warehouse, operational
extract, answer key, live feed and mixer preset, retail's corrupted extract, the
empty-table allowlists, and a README per world. Rewrite the marketplace's live feed and
preset so the demo-preset ledger empties.

A student opening `docs/examples/ride-sharing/` finds the world's headline, rider
match-wait, in every mode that can carry it: the warehouse has a wait fact and the
driver fleet's busy timeline, the app database has the dispatch queue and every wait
on it, and the README shows the one query that measures it. A teacher opening
`docs/examples/retail/` gets TechMart's star (clickstream, catalogue, storefront
incident timeline), the shop's app database, the answer key, a clickstream feed whose
actions join to customers in the mixer, and a corrupted extract with its
`defects.json`. Every table is named in the domain's words; base names engine kinds
the same way.

## Scope

**Capabilities touched:**
- Example configs (repo examples, ruling 5): ride-sharing `dimensional.yaml`,
  `source.yaml`, `base.yaml` (ruling 3: excludes nothing), `stream.yaml`, `demo.yaml`,
  `expected-empty.yaml` (new), `README.md` (new); retail `dimensional.yaml`,
  `source.yaml`, `base.yaml`, `stream.yaml`, `demo.yaml`, `corrupt.yaml`,
  `expected-empty.yaml` (new), `README.md` (new); ride-sharing-marketplace
  `stream.yaml` and `demo.yaml`.
- The demo-preset tests: the three ledgered join cases pass and leave the ledger; the
  format-13 `test_entity_not_in_marketplace_topic_set` is replaced by a bundle-free
  format-15 claim over every preset and leaves the ledger. Ledger 5 → 1.
- The base engine-kind naming rule, decided here, applied to retail and ride-sharing;
  the nhs and security-logs edits listed for sprint 5 (decision 1).
- `dev/demo/README.md`: the ride-sharing, retail and marketplace preset rows.
- The `export-config` and `corrupt-config` skills, wherever they were wrong or silent
  while these files were written.

**Not included:**
- The marketplace's dimensional, source, base and corrupt configs (sprint 5). Its
  source tables take the stream's words (decision 7); the stream header names them.
- Applying the base naming rule to nhs and security-logs (sprint 5; edit list in
  decision 1).
- A ride-sharing corrupt config (ruling 6).
- Pack entries for retail or ride-sharing (ruling 5), the manifest, the datasets
  ledger entry.
- Any `src/` change. Queue-state export (stage 5 of the roadmap) stays a vault finding;
  this sprint reports what the configs show of the queue (decision 3).

## Breaking Changes

No grammar or `src/` change. Author- and consumer-visible (§ Visible, in the plan
report): every retail and ride-sharing config is new, both worlds gain a README and an
`expected-empty.yaml`, the marketplace's stream topics and preset joins are renamed,
three mixer preset rows change, and `test_entity_not_in_marketplace_topic_set` is
replaced by `test_no_topic_is_an_engine_kind_name`.

## Success Criteria

- [ ] ride-sharing dimensional, source and base, and retail dimensional, source and
      base, each export on the 5f64ab82 emit, pass all five QA gates
      (`run_gates.sh --dataset`), and peak under 4 GiB (four DuckDB threads, 3 GiB
      memory limit, THP recorded).
- [ ] ride-sharing, retail and marketplace streams (JSONL, `--fast`) each finish under
      4 GiB. retail `corrupt` exits 0, `defects.json` declares exactly the operations
      and impacts the config intends, and the retail dimensional config exports the
      corrupted output with exit 0.
- [ ] Each README's table and `table.column` names exist in the real exports, and each
      SQL query it shows runs on the real export; the result is recorded in the phase
      commit message (sprint 3's review B2). The phase demos check the same names
      against the configs.
- [ ] ride-sharing's source ships the dispatch queue and its waits and carries no
      `ignore:` of `capacity__queue`; its warehouse has a membership-grain wait fact
      (decision 2).
- [ ] Every base config excludes nothing and names each non-empty engine kind in the
      domain's words; `expected-empty.yaml`'s `base:` keys are exactly
      `engine__pairing` for both worlds (decisions 1, 5).
- [ ] `test_demo_joins_resolve_against_topic_set[ride-sharing]`, `[retail]` and
      `[ride-sharing-marketplace]` pass without a bundle and leave
      `tests/port_ledger.yaml`; `test_entity_not_in_marketplace_topic_set` is
      replaced and its entry leaves. Ledger after phase 1: 4; after phase 3: 1 (the
      datasets entry). Each commit message names the entries it removes and the count.
- [ ] No config of either world, and no stream topic, is named after the base layer's
      kind vocabulary (`actor`, `entity`, `resource`, `journey_instance`,
      `tick_decision`, `queue`, generic `id` as a table) or starts with `engine__`,
      except base's empty engine kinds (decision 1). None uses `sub_types` or
      `exclude`.
- [ ] Each `dim_date` covers its emit's span: ride-sharing 2026-01-05..2026-01-12 (7
      days, 8 dates), retail 2022-03-01..2025-01-01 (1,037 days, 1,038 dates).
- [ ] Sprint-end `~/.claude/handoffs/control2/gate make check` passes with one ledger
      entry left.

## Contracts

No Python contracts: no `src/` signature changes. The test-side change is specified in
phase 3. Configs, READMEs and presets are specified in their phases.

## Facts the configs are written on (queried at planning, 5f64ab82)

**ride-sharing** (`~/.cache/forge-control/emits/5f64ab82/ride-sharing/bundle`; ATLAS.md
55 lines; runtime 2026-01-05T00:00 UTC; `slice_at` 604,800,000,000,000 ns = 7 days):
- Types: `trip` (fact role, 1,407: completed 1,199, cancelled 208), `rider` (12),
  `zone` (5), `driver` (6, unit capacity, one shared queue). Engine kinds:
  `engine__decision` 2,814 (`rider_assigned` and `pickup_assigned`, one each per trip,
  context `{}`), `engine__queue` 1 (serves driver, `fifo`, `on_full: queue`,
  `shared__region: metro`), `engine__pairing` 0.
- Membership: `trip.roles__bound` 4,221 (roles `rider`, `pickup_zone`, `driver`, one
  each per trip; carries the trip's links, which `records__trip` does not);
  `engine__decision.bindings` 2,814 (rider and pickup_zone only);
  `driver.capacity__holders` 1,407 (one hold per trip, none open at the horizon);
  `engine__queue.waiters` **840** (each waiting trip's join and leave; none open; wait
  0.03–74.8 min, mean 25.1 min); `trip.roles__output` 0.
- `history` 14,239. The trip's `status` series (5,420) never records `matching`; its
  `state__trip` series (6,260) does, 840 times, each at exactly a waiter's join time.
  The app-visible status hides the wait; the journey and the queue show it.
- `driver.capacity__allocated` is tracked: 1,140 rows, the fleet's busy/free timeline.
- `trip.surge_tier` is `elevated` on every row and slice-only.
- Unedited proposals (triage): dimensional 0.16 GiB, source 0.20 GiB, stream 11,639
  events, 0.14 GiB.

**retail** (`.../retail/bundle`; ATLAS.md 144 lines; runtime 2022-03-01T00:00 UTC;
`slice_at` 89,596,800,000,000,000 ns = 1,037 days, to 2025-01-01):
- Types: `customer` (11,400, all active, one shopping_session lifecycle), `product`
  (199: 149 accessories; origins listed 4, generated 40, minted 155), `infrastructure`
  (1 storefront host, storefront_health lifecycle; `status` and `error_rate` 119
  versions each: the five incidents). Engine kinds: `engine__decision` 122,886 (every
  subject a customer; lifecycle shopping_session; `visit` 31,148, `product_view`
  46,237, `add_to_cart` 36,045, `product_comparison` 3,924, `begin_checkout` 2,461,
  `purchase` 3,071; `session_key` names the session, 31,148 distinct; context carries
  `quantity` on carts and `discount_pct` on purchases), `engine__pairing` 0.
- Membership: `engine__decision.bindings` 93,201 (`viewed_product` 46,237,
  `carted_product` 39,116, `compared_products` 7,848, all products);
  `customer.roles__bound` 89,879; `customer.roles__output`,
  `infrastructure.roles__bound` and `infrastructure.roles__output` 0.
- `history` 704,676, of which `state__shopping_session` 399,022.
- `customer.prop__store` is one constant reference (the one host) on every row.
- Unedited proposals (triage): dimensional 0.58 GiB, source 1.26 GiB, stream 522,238
  events, 1.21 GiB. retail is the slower world to iterate.

**ride-sharing-marketplace** (`.../ride-sharing-marketplace/bundle`; runtime
2026-01-09; 30 days): `rider` 2,369 and `driver` 2,162 (fact role, each tracks `zone`;
rider also `dest_zone`), `zone_market` 3 (`demand_pressure`, `supply_pressure`
tracked), `engine__pairing` 6,233 (`requester` the rider, `counterpart` the driver),
`engine__decision` 0, every membership 0. Stream proposal 74,969 events, 0.36 GiB.

## Phases

### Phase 1: ride-sharing

**Delivers:** every ride-sharing file: `dimensional.yaml`, `source.yaml`, `base.yaml`,
`stream.yaml`, `demo.yaml`, `expected-empty.yaml` (new), `README.md` (new); the
ride-sharing row of `dev/demo/README.md`; the ledger's `[ride-sharing]` entry removed.
Each export gated and peaked once; the stream run once.
**Demo:** `phase_1_ride_sharing.py`, which needs no emit:
- loads the five configs through their loaders (`load_export_config`,
  `load_stream_config`) and prints each one's tables or streams;
- asserts no table or topic outside base is a kind-vocabulary name or starts with
  `engine__`, and no config has `sub_types` or `exclude`;
- asserts source declares a table over `engine__queue` and a junction over its
  `waiters`, and that no table or events source ignores `capacity__queue`;
- asserts the dimensional config declares a `membership` grain over
  `engine__queue.waiters` and that `date_dimension` is 2026-01-05..2026-01-12;
- asserts `expected-empty.yaml`'s `base:` keys are exactly `engine__pairing`;
- asserts every `demo.yaml` join resolves against `build_topic_set`, and the joins equal
  the pinned list;
- asserts every table and `table.column` token in `README.md` is a declared table (or
  `dim_date`) or a declared column of one.
**Contracts:** none.
**Steps:** `source (dimensional.yaml, expected-empty's dimensional section, the demo,
the warehouse run) → source (source.yaml, base.yaml, stream.yaml, demo.yaml,
README.md, the dev/demo row, the ledger entry, their runs, skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/ride-sharing/dimensional.yaml` |
| Modify | `docs/examples/ride-sharing/source.yaml` |
| Modify | `docs/examples/ride-sharing/base.yaml` |
| Modify | `docs/examples/ride-sharing/stream.yaml` |
| Modify | `docs/examples/ride-sharing/demo.yaml` |
| Create | `docs/examples/ride-sharing/expected-empty.yaml` |
| Create | `docs/examples/ride-sharing/README.md` |
| Modify | `dev/demo/README.md` (the ride-sharing preset row only) |
| Modify | `tests/port_ledger.yaml` (the `[ride-sharing]` entry only) |
| Create | `docs/sprints/retail-and-ride-sharing/demos/phase_1_ride_sharing.py` |
| Modify | `.claude/skills/export-config/SKILL.md` (only where it was wrong or silent) |

(The README is listed because it is example content, not an architecture doc.)

**`dimensional.yaml`** (from `init --mode dimensional`, ATLAS.md and the skill; the
marketplace analytics team's star; decision 12):
- `dim_rider`, `dim_zone`: type 1 (no tracked column).
- `dim_driver`: type 1. The proposal's type 2 comes from `capacity__allocated`, which
  is the fleet's busy timeline, not an attribute; it goes to a fact.
- `fact_trip` (records grain over `trip`): `rider_id`, `pickup_zone_id`, `driver_id`
  as membership fks over `roles__bound` with the role `where`; requested and settled
  instants; final status.
- `fact_trip_state` (history_interval over `state__trip`): the journey, where
  `state = 'matching'` is the wait. Name it in the domain's words, not the proposal's
  `fact_trip_trip`.
- A wait fact (membership grain over `engine__queue.waiters`): one row per waiting
  trip, its trip key and the join and leave instants. The header says it holds the
  same 840 waits as the journey's `matching` rows, and why both exist (the queue's
  record and the trip's).
- A driver hold fact (membership grain over `driver.capacity__holders`): which trip
  held which driver, from match to drop-off.
- A driver busy timeline (history over `capacity__allocated`): supply against demand,
  the other half of the wait lesson.
- `dim_date` 2026-01-05..2026-01-12, the emit's span (7 days, 8 dates).
- No `exclude` (ruling 3). The engine kinds the warehouse does not use (the decisions,
  which repeat `roles__bound`'s rider and pickup zone) are left out by not declaring
  them; the header says so.
- The header: the census, what each table teaches, and the wait query.

**`source.yaml`** (from `init --mode source`, the atlas and the skill; the platform's
app database; decisions 2, 11):
- `trips`, `riders`, `zones`, `drivers`.
- `trip_parties` (or the implementer's better domain word): the junction over
  `trip.roles__bound`, one row per role a trip fills (rider, pickup zone, driver), with
  `role_name`. A source junction cannot be split by role: `where` keys name owner
  columns only (`source.md` § Row selection), so one junction with a role column is
  the extract's shape.
- `driver_assignments`: the junction over `driver.capacity__holders`, each hold's
  trip and interval.
- `dispatch_queues`: `engine__queue`, one row (fifo, `on_full: queue`, region metro).
  The driver's `capacity__queue` reference stays and joins it.
- `dispatch_queue_waits`: the junction over `engine__queue.waiters`, one row per wait
  (the trip, `joined_at`, `left_at`). Mechanism fields that are constant on every row
  (`priority` 0, `requested_count` 1, `on_acquired_rule`, the empty
  `on_preempted_rule` and `eligible`, and `enqueued_at`, which equals the join) are
  ignored, and the header lists them.
- No `ignore: [prop__capacity__queue]` (decision 2).
- The decisions are not shipped: their rider and pickup-zone bindings repeat
  `trip_parties`, and their context is `{}`. The header says so.
- `versions`: the audit log of tracked changes (trip status and state, driver
  allocation).
- Header counts queried on the emit.

**`base.yaml`** (the kind-shaped answer key; decision 1):
- Excludes nothing. `trips`, `riders`, `zones`, `drivers`; `engine__decision` as
  `trip_assignments`, `engine__queue` as `dispatch_queues`; `engine__pairing` ships
  empty under its contract name.
- Keys and column renames match source's where source renames.
- The header states the census, the rule, and why the empty kind ships.

**`stream.yaml`** (from `init --mode streaming`, the atlas and the skill; decisions 6,
7): the trip status CDC feed and the driver fleet's allocation under `rides.*` topics
named for source's tables (`rides.trip`, `rides.driver`). The header says what the
feed cannot carry: the trip's rider, zone and driver are role bindings and the waits
are queue membership, and a state-changes feed carries neither.

**`demo.yaml`**: no joins (decision 6). The header lists the topic set and says why the
preset is read-back: no streamed payload names another streamed record's key.

**`expected-empty.yaml`**: `dimensional:` and `source:` list each declared table that
exports empty (`{}` if none, said in the header); `base:` lists `engine__pairing`
(0 rows: the world declares no match). Base writes no membership table, so the empty
`trip.roles__output` needs no entry.

**`README.md`** (decision 8): the world in two sentences; each file, what it teaches
and the command that runs it (`uv run fabulexa-forge export|stream ...` with the
bundle path convention `docs/examples/ride-sharing/bundle`, and how to build one with
composite's `tools/regen_example_bundles.sh`); the wait lesson with its SQL on the
warehouse and on the extract; the status-hides-the-wait trap. No sprint or decision
numbers.

**Tests:** none new. `tests/port_ledger.yaml` loses
`test_demo_joins_resolve_against_topic_set[ride-sharing]` once that case passes.

**Gate (phase 1):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   (about 1.5 min; the hygiene test scans `docs/examples`). Read the summary: the
   `[ride-sharing]` case passes, `[retail]` and `[ride-sharing-marketplace]` xfail.
2. Real-emit evidence runs on `~/.cache/forge-control/emits/5f64ab82/ride-sharing/bundle`,
   each once, one at a time, `~/.claude/handoffs/control2/gate --exclusive
   /usr/bin/time -v timeout <n>`, THP recorded:
   - the dimensional, source and base exports to DuckDB, each with its peak;
   - `run_gates.sh --dataset <out> --config <cfg> --bundle <emit> --expected-empty
     docs/examples/ride-sharing/expected-empty.yaml`: 5/5 each (`timeout 300`; the
     world is small);
   - `fabulexa-forge stream ... --fmt jsonl --fast` to a temp dir, with its peak;
   - the README check: every table and `table.column` token is in the export's
     `duckdb_columns()`, and every SQL block runs; the result goes in the commit
     message.

### Phase 2: The retail warehouse, extract and answer key

**Delivers:** retail `dimensional.yaml`, `source.yaml`, `base.yaml`,
`expected-empty.yaml` (new, all three sections); each exported, gated and peaked once.
**Demo:** `phase_2_retail_tables.py`, which needs no emit: loads the three configs and
prints their tables; asserts the vocabulary rule, no `sub_types` or `exclude`,
`date_dimension` 2022-03-01..2025-01-01, base's engine-kind names (decision 1), and
`expected-empty.yaml`'s `base:` keys are exactly `engine__pairing`. It imports the
phase 1 demo's shared checks.
**Contracts:** none.
**Steps:** `source (dimensional.yaml, expected-empty's dimensional section, the demo,
the warehouse run) → source (source.yaml, base.yaml, their sections, their runs, skill
feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/retail/dimensional.yaml` |
| Modify | `docs/examples/retail/source.yaml` |
| Modify | `docs/examples/retail/base.yaml` |
| Create | `docs/examples/retail/expected-empty.yaml` |
| Create | `docs/sprints/retail-and-ride-sharing/demos/phase_2_retail_tables.py` |
| Modify | `.claude/skills/export-config/SKILL.md` (only where it was wrong or silent) |

**`dimensional.yaml`** (from `init`, ATLAS.md and the skill; TechMart's e-commerce
analytics star; decision 10):
- `dim_customer`: the commercial attributes and demographics. Judge `total_purchases`
  (13,266 history rows) as a timeline or a current attribute, and record the call.
- `dim_product`: type 1 (category, price, popularity, margin, identity).
- `dim_storefront`: type 2 over `status` and `error_rate`, the five incidents (119
  versions). The SCD-2 gate checks it.
- `fact_customer_action` (records over `engine__decision`): the clickstream, keyed by
  session (`session_key`, `run`), customer fk; the product through the bindings' role
  `where` for single-pick roles. Comparisons bind two products, so they need a
  membership-grain fact (`dimensional.md` § Membership-grain facts).
- The shopping-session state journey (399,022 rows) stays out of the warehouse
  (decision 10); base keeps it.
- `dim_date` 2022-03-01..2025-01-01 (1,037 days, 1,038 dates).
- The header: census, what each table teaches (funnel conversion, incident impact on
  checkout, the October 2024 VIP push, Black Friday), and the traps.

**`source.yaml`** (TechMart's shop database): `customers`, `products`,
`storefront_hosts`, `customer_actions` (`engine__decision`, keyed by action type),
`customer_action_products` (its bindings, with the role), `versions`. Judge whether
`customer.roles__bound` (89,879; 13,286 cart bindings open at the horizon) teaches
cart contents an app database keeps, and record the call. No `ignore:` is needed
(retail has no queue). Header counts queried on the emit.

**`base.yaml`**: excludes nothing; `customers`, `products`, `storefront_hosts`,
`engine__decision` as `customer_actions`; `engine__pairing` ships empty under its
contract name. Column renames follow source's.

**`expected-empty.yaml`**: as phase 1's convention; `base:` is `engine__pairing`.

**Tests:** none new.

**Gate (phase 2):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   (about 1.5 min).
2. Real-emit evidence runs on `.../retail/bundle`, each once, `gate --exclusive
   /usr/bin/time -v timeout <n>`, THP recorded:
   - the dimensional, source and base exports with peaks (triage: dimensional 0.58,
     source 1.26 GiB);
   - `run_gates.sh --dataset ...`: 5/5 each. Use `timeout 900` for the source and
     base `run_gates` (the determinism gate re-exports a 122,886-event extract twice)
     and write the reason in the status file first.

### Phase 3: The live feeds, the presets and the corrupted extract

**Delivers:** retail `stream.yaml`, `demo.yaml`, `corrupt.yaml`, `README.md` (new);
the marketplace's `stream.yaml` and `demo.yaml`; `test_demo_presets.py` with the
marketplace test replaced and the joins pinned; the retail and marketplace rows of
`dev/demo/README.md`; the ledger's last three recipes entries removed.
**Demo:** `phase_3_feeds_presets_corrupt.py`, which needs no emit: loads both stream
configs and prints `build_topic_set`; asserts every preset join resolves and equals
the pinned list; loads `corrupt.yaml` through the corrupt loader, prints its
operations, and asserts every target table is one of the 5f64ab82 retail sidecar's
table names (a literal list) and none is a format-13 name; runs the README name check
on retail's README against the three phase 2 configs.
**Contracts:** none.
**Steps:** `source (retail stream.yaml, demo.yaml, corrupt.yaml with the corrupt-config
skill, README.md, the demo, their runs) → source (marketplace stream.yaml and
demo.yaml, test_demo_presets.py, the dev/demo rows, the ledger entries, the
marketplace stream run, skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/retail/stream.yaml` |
| Modify | `docs/examples/retail/demo.yaml` |
| Modify | `docs/examples/retail/corrupt.yaml` |
| Create | `docs/examples/retail/README.md` |
| Modify | `docs/examples/ride-sharing-marketplace/stream.yaml` |
| Modify | `docs/examples/ride-sharing-marketplace/demo.yaml` |
| Modify | `tests/recipes/test_demo_presets.py` |
| Modify | `tests/port_ledger.yaml` (the three remaining recipes entries) |
| Modify | `dev/demo/README.md` (the retail and marketplace rows only) |
| Create | `docs/sprints/retail-and-ride-sharing/demos/phase_3_feeds_presets_corrupt.py` |
| Modify | `.claude/skills/export-config/SKILL.md`, `.claude/skills/corrupt-config/SKILL.md` (only where wrong or silent) |

**retail `stream.yaml`** (from `init --mode streaming`, the atlas and the skill;
decision 7): `retail.customer_action` (the clickstream, payload carrying the
customer's key), `retail.customer`, `retail.product`, `retail.storefront_host` (the
incident timeline). The customer strip leaves out the session state and run series
(399,022 + 31,148 changes) so the feed is the clickstream, not the engine's state
machine; the header gives the event counts measured from the emit.

**retail `demo.yaml`** (decision 6): one join, `{fact: retail.customer_action, dim:
retail.customer}`: lag the customer strip and the enriched clickstream stalls.

**retail `corrupt.yaml`** (corrupt-config skill; decision 9): the same three defect
families on format-15 tables, re-sized to 11,400 customers and 122,886 actions:
MNAR-missing phone weighted to budget-segment shoppers and blank street addresses
(`records__customer`), double-fired actions (`duplicate_rows` on
`records__engine__decision`), and a tracking outage (`drop_events` on `history` for a
property the warehouse reads, so the outage is visible in the export; the header says
which). The header gives the counts and that the output composes with any export
config.

**retail `README.md`** (decision 8): as ride-sharing's: the world, each file and its
command, two warehouse queries (funnel conversion by channel; checkout completion
during an incident), the corrupt run and `defects.json`, the traps.

**marketplace `stream.yaml`** (from `init --mode streaming` on the marketplace emit,
its atlas and the skill; decision 4): `marketplace.rider`, `marketplace.driver`,
`marketplace.zone` (`zone_market`: demand and supply pressure), `marketplace.match`
(`engine__pairing`, payload carrying the rider and the driver). The header names the
words sprint 5's source must use (`riders`, `drivers`, `zones`, `matches`).

**marketplace `demo.yaml`**: the four joins it teaches today under the new topics
(rider → zone, driver → zone, match → rider, match → driver), each a payload
reference.

**`test_demo_presets.py`** (decision 4):
- `_EXPECTED_JOINS` pins retail's one join and the marketplace's four; ride-sharing
  stays `[]`.
- `test_entity_not_in_marketplace_topic_set` is replaced by
  `test_no_topic_is_an_engine_kind_name`, parametrized over `_PRESET_NAMES`, needing
  no bundle: no topic in `build_topic_set` starts with `engine__` or equals a format-13
  kind name (`actor`, `entity`, `resource`, `journey_instance`, `tick_decision`).
  **Mutant:** on a copy of the marketplace `stream.yaml` with one stream named
  `engine__pairing`, the assertion fails (a scratch run that loads the copy through
  the same check); prove the committed file is untouched with `cmp`.
- The module docstring loses "Only test_entity_not_in_marketplace_topic_set still
  skips without its bundle."
- `tests/port_ledger.yaml` loses `[retail]`, `[ride-sharing-marketplace]` and the
  entity test; one entry (datasets) remains, and the empty `recipes:` key goes.

**Gate (phase 3):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   (about 1.5 min). Read the summary: no xfailed recipes case remains.
2. Real-emit runs, each once, `gate --exclusive /usr/bin/time -v timeout <n>`, THP
   recorded:
   - the retail stream (`--fmt jsonl --fast`; triage 1.21 GiB) and the marketplace
     stream (triage 0.36 GiB);
   - `fabulexa-forge corrupt` with retail's `corrupt.yaml`: exit 0, `defects.json`
     declares every operation and the impacts intended;
   - the retail dimensional export of the corrupted output: exit 0;
   - the retail README check on the phase 2 exports (names and SQL), recorded in the
     commit message.

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` runs once, on the final
committed tree: the ledger check and the acceptance gate. Expected: green, one ledger
entry (the datasets manifest). For TRIAL.md, record each phase gate's minutes and
anything this run caught that a phase gate missed.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Area suites run in shuffled order. Never pass `-p no:randomly`, not even while
  debugging. Every phase runs `tests/test_version_literal_hygiene.py` (it scans
  `docs/examples`, which every phase writes). Name each suite run and its minutes in
  the phase note.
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
  - Never `flock` the lock files.
  - Area suites, pre-commit and targeted pytest need no gate.
  - Each evidence run runs once; its output is its evidence.
- Behaviour is proven on synthetic builder emits; this sprint changes no behaviour. The
  README checks are name lookups and queries over an export, proven first by each
  phase demo's config-level twin (sprint 3's decision 10).
- Record export-side evidence (the README name and SQL checks, peaks, gate results) in
  the phase commit message, never only in scratch (sprint 3's review B2).
- Emits: `~/.cache/forge-control/emits/5f64ab82/{ride-sharing,retail,ride-sharing-marketplace}/bundle`,
  read only. Outputs go to a temp dir. Nothing under `docs/examples/*/exports` or
  `docs/examples/*/bundle` is committed.
- Phase reviews list every file of the diff they read and cite each claim's deciding
  test or run by file and line. Configs and READMEs are read in full. An approval
  without both is re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and
  proves it with `cmp`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command.
  Write `"${S:?}"/"${f:?}"`, never `$S/$f`. Never use a command substitution or a path
  read from a file, and never chain `rm` after another command.
- Never write a bare base-format version literal in a test or source file. Compare
  against `SUPPORTED_BASE_FORMAT_VERSION` (`test_version_literal_hygiene` refuses a
  bare literal; it scans `docs/examples` prose too).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Write every config from the world's `init` proposal and `ATLAS.md`, with the skill
  and with domain table names, never converted from the format-13 file (the old file
  may be read for the lesson it taught, as sprint 3 read complex_queries' names).
  Query header counts on the 5f64ab82 emit. Where a skill was wrong or silent, fix it
  in the same phase and say so in the phase note. Keep emit-specific figures out of
  the skills (sprint 3's review O4).
- Check a premise against the file before writing a claim on it (sprint 3's review
  B1: a header described a table's grain wrongly).
- Shipped example files carry no sprint, phase, decision or ruling numbers.
- Do not push, merge or tag. Never touch `~/projects/fabulexa_composite` or
  `~/projects/leos_claude_starter`. No GitHub CI on sprint branches.

## Decisions

1. **Base names every table in the domain's words, engine kinds included; an empty
   engine kind keeps its contract name.**
   - The rule: a base table takes the plural noun the world's source extract uses for
     the same rows. Where source splits a kind (security-logs' `managed_hosts` /
     `fleet_hosts`), base takes the noun of the whole (`hosts`). Where source does not
     ship a non-empty kind, base takes the noun the atlas gives it. A kind with no rows
     keeps its contract name.
   - What the answer key teaches: it is read beside the student's products to check
     an answer. A teacher grading "mean match wait" looks for the rows under the same
     noun the student queried. Two names for one set of rows make every check a
     translation.
   - Base stays kind-shaped: one table per kind, every column, nothing filtered. The
     name is presentation; renaming the types is already every base config's
     practice. Renaming types but not engine kinds teaches a false split between
     "domain" and "machinery": the decision log is the world's event log.
   - An empty kind has no rows to name and no meaning in a world that never uses it.
     Its contract name tells the teacher exactly which engine surface is absent.
   - Options rejected: contract names for every engine kind (nhs today; a second
     vocabulary in the key); domain names for every kind, empty ones included (a noun
     the world does not have, invented); the singular form (security-logs today;
     disagrees with source's plural table words).
   - Applied here: ride-sharing `trips`, `riders`, `zones`, `drivers`,
     `trip_assignments`, `dispatch_queues`, `engine__pairing`; retail `customers`,
     `products`, `storefront_hosts`, `customer_actions`, `engine__pairing`.
   - **Sprint 5 edits to match:**
     - nhs `base.yaml`: `records__engine__decision` → `clinical_events`,
       `records__engine__booking` → `appointments`, `records__engine__queue` →
       `specialty_queues` (source does not ship it; its description already says "one
       consultant specialty's priority queue"); `engine__pairing` and
       `engine__waiter` unchanged. The RENAME paragraph and the descriptions that
       say "source.yaml ships it as …" or "join to engine__queue.queue_key" follow.
     - security-logs `base.yaml`: `host` → `hosts`, `account` → `accounts`, `server`
       → `servers`, `firewall_rule` → `firewall_rules`, `security_event` →
       `security_events`; `engine__pairing` unchanged; the RENAME line restated. Its
       README and any file naming a base table follow.
     - parent-child: already plural, and both engine kinds are empty; no edit.
   - What would change it: a consumer that reads a base export by contract table name.
     None does today: the corrupters and loom read bundles, not base exports.
2. **ride-sharing's source drops `ignore: [prop__capacity__queue]` and ships the
   queue.** The opposite of nhs's decision 5, for the reason that decision named.
   - The atlas's headline is "rider match-wait emerges from a peaking demand stream
     contending for a fixed fleet". The queue holds the wait: 840 of 1,407 trips
     waited, 0.03 to 74.8 minutes, mean 25.1.
   - The app database without it shows the wait nowhere a status column would: the
     trip's `status` never says `matching`. With `dispatch_queues` and
     `dispatch_queue_waits` it is one subtraction, and the driver's queue reference
     joins something.
   - nhs keeps its `ignore:` because its six queues never held a waiter.
   - Rejected: keep the `ignore:` (hides the world's headline); `columns:` (ruling 4).
   - What would change it: none in this world; a world whose queue is pure
     configuration gets nhs's answer.
3. **The queue: what these configs show and what they cannot.**
   - Shown: every wait's trip, start and end (source junction, warehouse membership
     fact); the queue's discipline and full-pool policy (one row); the trip's
     `matching` interval, which coincides with the wait (840 = 840, same instants); the
     fleet's busy timeline (`capacity__allocated`), so waits read against supply.
   - Derivable by the student: queue length at any instant (overlapping intervals),
     waits by hour, a FIFO check (leave order against join order).
   - Not shown: queue length as a recorded series (no tracked property on the queue);
     a waiter's position while waiting (`join_index` is join order, not position);
     priority discipline (this queue is FIFO and every priority is 0; nhs's priority
     queues are empty); the waits in a stream (state-changes feeds carry no membership,
     and `content: membership-events` cannot share a config with the trip CDC feed);
     why a wait ended beyond "a driver freed up" (no reason field).
   - Reported under "For a vault finding" as queue-state design input.
4. **The three ledgered join cases leave in this sprint, so the marketplace's preset
   moves here from sprint 5, and the fourth test with it.**
   - The ledger's third join entry is the marketplace's. It passes only when the
     marketplace's `stream.yaml` loads, so the brief's "three entries" needs that file
     rewritten here. Sprint 5 keeps the marketplace's dimensional, source, base and
     corrupt configs.
   - `test_entity_not_in_marketplace_topic_set` reads only that stream config. Its
     premise is format 13 (no `entity` kind exists). It becomes a format-15 claim over
     every preset (no topic is an engine-kind name or a format-13 kind name), bundle
     free, so it runs everywhere and guards the lazy `name: engine__…` an unedited
     proposal writes.
   - Ledger: 5 → 4 (phase 1) → 1 (phase 3).
   - Rejected: removing only retail and ride-sharing (leaves a ledger entry whose
     config this sprint would have to leave format 13); moving the marketplace's
     source here too (parity is kept by the stream header naming source's words, at
     less cost).
   - What would change it: control keeping the marketplace whole in sprint 5; then
     phase 3's second step moves there unchanged.
5. **Base's empty kinds are `engine__pairing` in both worlds.** Base excludes nothing
   (ruling 3). ride-sharing's queue (1 row) and decisions ship; retail has no queue.
   Base writes no membership table, so `trip.roles__output` and retail's three empty
   role collections need no entry.
6. **Presets: retail gains one join, ride-sharing stays read-back, the marketplace
   keeps four.**
   - A join is a payload field naming another streamed record's key. retail's actions
     name their customer: the enriched clickstream is the canonical stream-table join.
   - ride-sharing's trip names no rider, zone or driver in its payload (they are role
     bindings), and its decisions' payloads name only the trip. An "assignment →
     trip" join would join a record to itself with no attribute gained. The read-back
     preset teaches the opposite lesson honestly: a CDC feed of a normalized schema
     does not carry the link table.
   - The marketplace's riders and drivers carry their zone, and each match its rider
     and driver.
   - Rejected: a ride-sharing join for the demo's sake.
7. **Stream topics are `<namespace>.<source table word, singular>`**: `rides.*`,
   `retail.*`, `marketplace.*`, as nhs's `nhs.*`. A consumer joins the feed against the
   app database, so the words match source's (nhs's decision 7). The marketplace's
   stream fixes the words its sprint 5 source uses.
8. **Each world gets a `README.md`.** Ruling 5 makes them examples a reader opens in
   the repo; a folder of six headers has no entry point. The README says which file to
   open first, the command for each, and the world's one or two lessons with the SQL
   that answers them, checked on the real export. Rejected: headers only (the reader
   must guess the order); a pack-style overlay (`readme_overlay:` writes into an
   export, not the folder).
9. **retail's corrupt keeps its three defect families, re-sized and re-targeted, and
   its outage lands on a property the warehouse reads.** The old outage dropped
   session state changes, which the warehouse no longer exports (decision 10), so it
   would be invisible to the students the header addresses. One run exports the
   corrupted output (sprint 3's decision 9).
10. **retail's warehouse leaves out the shopping-session state journey; base keeps
    it.** 399,022 rows, most of them gate and loop states a shop's instrumentation
    never observes (`browse_view_gate`, `browse_loop`); its milestones repeat the
    clickstream. Abandonment is found by sessionizing the actions, as a real
    warehouse does. The answer key keeps the journey, so a teacher can check a
    student's sessionization against the engine's states. What would change it: a
    teaching use for the funnel's hidden states.
11. **ride-sharing's source does not ship the decisions.** Their bindings repeat
    `trip_parties`' rider and pickup zone and lack the driver; their context is `{}`.
    Base ships them as `trip_assignments`.
12. **ride-sharing's warehouse puts the busy timeline in a fact, not in `dim_driver`.**
    `capacity__allocated` changes 1,140 times across 6 drivers: a type-2 dim would
    version the driver on every pickup. As a fact it is the supply series the waits
    are read against.
13. **Three phases: ride-sharing whole, then retail's tables, then the feeds, presets
    and corruption.** ride-sharing is the smallest world (seconds per export) and
    carries decisions 1 and 2, which retail and the marketplace follow. Retail's
    stream follows its source (decision 7). Each phase runs two fresh-context steps:
    the warehouse before the rest; retail before the marketplace.
14. **The emits are read from the cache path** (sprint 2's decision 12); `run_gates.sh`
    takes `--bundle`.
15. **The calendar spans come from the emit:** `runtime.start_datetime` to
    start + `slice_at`. ride-sharing: 7 days, 8 dates; retail: 1,037 days, 1,038 dates.
    The format-13 configs' whole-month calendar is not carried over.

## What Doesn't Change

- `src/` entirely; `tools/qa/*` and `run_gates.sh`.
- nhs, security-logs, saas-billing and parent-child files (decision 1's edits are
  sprint 5's).
- The marketplace's dimensional, source, base and corrupt configs (sprint 5).
- `src/fabulexa_forge/datasets/manifest.yaml` and the datasets ledger entry.
- `dev/demo/README.md` outside the three preset rows.

## Module Changes Summary

| File | Change |
|------|--------|
| `docs/examples/ride-sharing/{dimensional,source,base,stream,demo}.yaml` | Rewritten from `init` and the atlas; the queue shipped |
| `docs/examples/ride-sharing/{expected-empty.yaml,README.md}` | New |
| `docs/examples/retail/{dimensional,source,base,stream,demo,corrupt}.yaml` | Rewritten from `init` and the atlas |
| `docs/examples/retail/{expected-empty.yaml,README.md}` | New |
| `docs/examples/ride-sharing-marketplace/{stream,demo}.yaml` | Rewritten: `marketplace.*` topics, four joins |
| `tests/recipes/test_demo_presets.py` | Joins pinned; the entity test replaced by `test_no_topic_is_an_engine_kind_name` |
| `tests/port_ledger.yaml` | 5 → 1 entries |
| `dev/demo/README.md` | Three preset rows |
| `.claude/skills/export-config/SKILL.md`, `.claude/skills/corrupt-config/SKILL.md` | Where wrong or silent |
| `docs/sprints/retail-and-ride-sharing/demos/phase_{1,2,3}_*.py` | Phase demos |

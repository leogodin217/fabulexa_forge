# Section 5 step-0 triage: examples, recipes and datasets

This triage ran before any section 5 work. Section 5 is the last stage of the
base-format-15 plan before its merge gate (section 6). It covers the example export
configs of the named worlds, the recipes the mode docs left, the kind-shaped tests,
docs and QA files no mode doc moved, the committed bundle folders, and a format-15
dataset pack.

The branch `triage/section5` (from 0f97bc9, the Doc 7 fold) built the five missing
named-world emits at composite 5f64ab82, ran every committed config and every unedited
`init` proposal against its emit, ran the QA gates, and prepared the rulings. It
changes nothing in `src/` and nothing in `tests/`.

## Result

- **Every committed config outside security-logs fails, and every failure is the
  grammar or the names.** 22 of the 27 committed configs fail; all 22 stop at load or
  plan time, before any data is read (§ Config runs). The causes are format-13 kind
  names (`actor`, `entity`, `records__actor`) and removed grammar (`sub_types`,
  `exclude: {kinds: ...}`). No failure is a forge defect.
- **Every unedited `init` proposal works on every named world.** All 7 dimensional, 6
  of 7 source and all 7 streaming proposals export or stream, and every exported
  proposal passes all five QA gates. The one failure is parent-child's source
  proposal: that emit has no `runtime` anchor, and source renders wallclock time.
- **Every run peaks under 4 GiB.** The highest is 3.10 GiB, security-logs source's
  determinism re-export; the highest stream is 2.51 GiB. THP `madvise` for every
  figure.
- **All seven emits pass conformance**: 19 of 19 checks each.
- **The security-logs leak is wider than the `stage` key.** All three student-facing
  configs export the decision's lifecycle name (`session_type`). The four attacker
  hosts run only `approach_*` lifecycles, so that column labels every attack event
  (§ Ruling 2).
- **The source-init finding has two named-world instances**, nhs and ride-sharing, so
  section 5 settles it (§ Ruling 4).
- **The forge `export-config` skill is entirely format 13** (`record_roles`, the
  sub-type partition, the four-kind table). It is the tool section 5 would author
  every config with, so it is rewritten first.
- **No design doc.** One small grammar addition (`ignore:` on source tables) is the
  only `src/` change; its design fits in sprint 1's spec (§ Design doc or not).
- **Estimate: five sprints, cut 23.5 h; at the calibration range, 13–26 h of sprint
  time, most likely about 18 h** (§ Estimate).

## Inventory, by plan item

### Example export configs (named worlds × modes)

27 configs and 4 mixer presets, all under `docs/examples/`. `examples/` holds no
configs, only format-9 bundles and the recipes.

| World | Configs | Format-15 already | Old-vocabulary hits |
|---|---|---|---|
| nhs | dimensional (1,211 lines), source, base, stream, corrupt; `demo.yaml`; `README-overlay.md` | none | 52 / 32 / 17 / 11 / 3 |
| retail | dimensional, source, base, stream, corrupt; `demo.yaml` | none | 20 / 34 / 25 / 11 / 4 |
| ride-sharing | dimensional, source, base, stream; `demo.yaml` | none | 22 / 18 / 10 / 6 |
| ride-sharing-marketplace | dimensional, source, base, stream, corrupt; `demo.yaml` | none | 7 / 19 / 9 / 10 / 3 |
| saas-billing | dimensional (681 lines); `README-overlay.md`; `custom_tier.csv` (supplement) | none | 18 |
| security-logs | dimensional, source, base, stream; `README.md`; `expected-empty.yaml` | dimensional, source, base (payoff slice, re-pin) | stream 12 |
| parent-child | base | none | 5 |

- The Doc 6 fold changed only the target-table spellings of three corrupt configs;
  they still name `records__actor`.
- Hits count `sub_types`, the four kind names, `tick_decision`, `journey_instance` and
  `kinds:` per file (a rough size signal; every file is rewritten from scratch,
  principle 1).

**Worlds outside the named list.**

| World | Where in forge | At composite 5f64ab82 |
|---|---|---|
| airline-ops | gitignored bundle in the main checkout's `docs/examples/` only (format 13); an asset of release `datasets-v10`, not in the manifest | gone |
| saas | `examples/saas/bundle` (format 9, committed); gitignored bundle in the main checkout (format 12); no configs. saas-billing's config says it was forked from "the retired `saas` example" | still a showcase |
| shipping | `examples/shipping/bundle` (format 9, committed); gitignored bundle in the main checkout (format 12); no configs | still a showcase |

None has a forge config, so none is section 5's (decision 9).

### Recipes the mode docs left

None needs a rewrite. All 86 (27 dimensional, 6 base, 8 source, 18 streaming, 27
corrupt) are on the bed world and pass (`tests/recipes`: 488 passed). Two carry old
words in what an author reads:

- `dim-type1-subtype-split` teaches a records-grain `filter` on a discriminator
  property. The lesson is right, but the name and header say "sub-type". Rename it
  `dim-type1-filter-split` and reword the header (decision 10).
- `docs/recipes/README.md` lists it with "per-sub-type" wording, and
  `source-domain-vocabulary`'s header says "sub-type discriminator values".

### Kind-shaped tests, docs and QA files no mode doc moved

| Surface | Finding | Disposition |
|---|---|---|
| `.claude/skills/export-config/SKILL.md` | Entirely format 13: the four-kind table, `record_roles`, "the sub-type partition", reading `ATLAS.md` per sub-type (45 hits) | Rewrite in sprint 1, before any config (decision 12) |
| `.claude/skills/corrupt-config/SKILL.md` | One stale line | Sprint 1 |
| `tests/recipes/test_demo_presets.py` | Four ledgered tests. They skip when `docs/examples/<w>/bundle` is absent (always in CI). `test_entity_not_in_marketplace_topic_set` asserts that `entity` is not a topic, which is vacuous in format 15 | Sprint 4/5: rewrite the format-13 test; run the join check without needing a bundle where the topic set does not need one |
| Tests naming `records__actor` / `records__entity` (about 30 files) | Synthetic type names in unit fixtures. `tests/test_retired_format13_names.py` states `records__actor` is live; the `sub_type` hits are refusal tests of removed fields | Will not fix (decision 11) |
| `docs/architecture/README.md:95` | parent-child example "`actor.prop__group → entity.id`" | Sprint 5 docs |
| `tools/qa/zero_rows.py:9` | Docstring mentions "a sub-type with no live records" | Sprint 1 |
| `.gitignore` | `docs/examples/*/published/run.duckdb`: no such folder exists | Sprint 1 |
| `CLAUDE.md`, `docs/CAPABILITIES.md`, `docs/architecture/README.md`, `docs/PROCESS.md` | The plan's section 5 item: PROCESS amended for a non-additive bump; status rows updated | Sprint 5 |
| `docs/migrations/loom-base-format-15.md:173` | Says the format-15 packs come from this plan | Holds; no change |

### Committed bundle folders and their formats

| Folder | Format | Size | Tracked | Read by |
|---|---|---|---|---|
| `examples/{nhs,parent-child,retail,ride-sharing,ride-sharing-marketplace,saas,security-logs,shipping}/bundle` | 9 | 115 MB | yes, since d195801 (2026-08-30) | nothing in `src`, `tests`, `tools`, `dev` or the docs |
| `docs/examples/*/bundle` (main checkout) | 12 (airline-ops 13) | 1.3–55 MB each | gitignored | the pack builder, `tools/qa/run_gates.sh`, `tools/run_all_exports.sh`, `dev/demo/run.sh`, `test_demo_presets.py` |
| `qa/wh/bundle` (main checkout) | 11 | 55 MB | gitignored (`/qa/`) | nothing; a local saas-billing working copy (beside its old export) |

### The dataset pack machinery

| Piece | Today |
|---|---|
| `src/fabulexa_forge/datasets/manifest.yaml` | Two entries, both `base_format_version: 13`, release `datasets-v10`: saas-billing (`dimensional.yaml`), nhs (dimensional, source, base, stream). Same as main |
| `fabulexa-forge datasets list / get` | `get` downloads the manifest URL, checks size and sha256, refuses unsafe members, extracts, and prints the entry's commands |
| `tools/build_dataset_pack.py` | Packs `docs/examples/<name>/`: the bundle triple, the configs the entry names, and every supplement and overlay they name. Opens the bundle through `open_emit` (so the version gate is the publish gate), loads every config through its loader, writes a byte-deterministic archive, prints the stamped fields |
| `.github/workflows/datasets.yml` | On PRs, main pushes and weekly: `datasets get` per entry, then every printed command. The manifest job is skipped when `github.head_ref == 'base-format-15'` |
| `tests/datasets/test_manifest_hygiene.py::test_shipped_manifest_version_agreement` | Ledgered: every entry must equal `SUPPORTED_BASE_FORMAT_VERSION` |
| Release `datasets-v10` | Assets nhs, saas-billing and airline-ops (the last not in the manifest) |

### The ledger's last five entries

| Entry | Why it fails | Passes when |
|---|---|---|
| `test_demo_presets.py::test_demo_joins_resolve_against_topic_set[retail]`, `[ride-sharing]`, `[ride-sharing-marketplace]` | Skips here (no bundle). With a format-12 bundle the old `stream.yaml` refuses to load | The three `stream.yaml` and `demo.yaml` presets are rewritten, and the test runs (decision 13) |
| `test_demo_presets.py::test_entity_not_in_marketplace_topic_set` | The same, and its premise is format 13 | Rewritten against a format-15 claim (the marketplace's domain topics are not engine-kind names) |
| `test_manifest_hygiene.py::test_shipped_manifest_version_agreement` | The shipped entries are format 13 | The manifest is restamped from format-15 packs |

## Emits (composite 5f64ab82)

The five missing emits were built in a private clone (`git clone --no-hardlinks`,
checkout 5f64ab82, `uv sync`), one at a time under `gate --exclusive`, with
`tools/regen_example_bundles.sh <world> --jobs 1 --copy-published
~/.cache/forge-control/emits/5f64ab82`. Each has a `README.txt` beside its bundle.
security-logs and nhs were already there (the re-pin check). None failed.

| World | Wall | Composite peak RSS | Emit id |
|---|---|---|---|
| retail | 2:08 | 0.98 GiB | 01M99DQKTJ0HCC18SJQ4HWQT6K |
| ride-sharing | 0:06 | 0.25 GiB | 01M99DR4CKFGMEXVBASPNYX9JX |
| ride-sharing-marketplace | 0:29 | 0.41 GiB | 01M99DRYB8H0Y48A3R48C9Y5M9 |
| saas-billing | 6:15 | 1.41 GiB | 01M99E46CFRQNZYSQ8BG864YA8 |
| parent-child | 0:04 | 0.21 GiB | 01M99E4KPM08JTAKS6WM1WW5C9 |

Peak RSS is the largest single process (`/usr/bin/time -v`), THP `madvise`.

### Profiles

Every lifecycle started on at least one record in every world, so no lifecycle is
never-started world-wide. Per record, many never start one; for example 64 of 104
fleet workstations never run `session_developer`.

| World | Types (rows of the largest) | Tracked columns per type (engine-written) | Engine kinds (empty in bold) | Membership rows | `history` rows |
|---|---|---|---|---|---|
| security-logs | 4 (host 121) | host 26 (22), server 1 (0), account 0, fw_rule 0 | decision 438,499; **pairing 0** | 651,731 (bindings 325,939; host roles bound 325,792; **host roles output 0**) | 903,617 |
| nhs | 10 (patient 15,313) | patient 25 (18), consultant 2 (2), three clinics/lists 1 (1) each, others 0 | booking 9,554; decision 118,764; queue 6; **pairing 0**; **waiter 0** | 76,491 (consultant holders 12,865; bindings 23,974; patient roles 38,170 / 1,482; **queue waiters, waiter priority map and all six booking collections 0**) | 743,708 |
| retail | 3 (customer 11,400) | customer 3 (2), infrastructure 4 (2), product 0 | decision 122,886; **pairing 0** | 183,080 (customer roles bound 89,879; bindings 93,201; **three role collections 0**) | 704,676 |
| ride-sharing | 4 (trip 1,407) | trip 3 (2), driver 2 (2), rider 0, zone 0 | decision 2,814; queue 1; **pairing 0** | 9,282 (driver holders 1,407; bindings 2,814; **queue waiters 840**; trip roles 4,221) | 14,239 |
| ride-sharing-marketplace | 3 (rider 2,369) | driver 5 (2), rider 5 (2), zone_market 2 (0) | **decision 0**; pairing 6,233 | **0 in every collection** | 184,650 |
| saas-billing | 8 (user 9,749) | company_hub 7 (0), company 3 (2), user 3 (2), others 0 | decision 474,354; **pairing 0** | 793,330 (bindings 474,354; user roles 318,037; company roles 939) | 1,120,568 |
| parent-child | 2 (member 27) | member 2 (2), group 0 | **decision 0**; **pairing 0** | **0** | 186 |

Facts that shape the rewrites:

- **ride-sharing is the only named world with queue waiters** (840). nhs's queues have
  none. This is input for the queue-state finding, not for section 5.
- **ride-sharing-marketplace has no decisions and no memberships.** Its events are the
  6,233 pairings; its old configs read `tick_decision` and role bindings.
- **parent-child has no `runtime` block.** Source and streaming need `--base-date`
  there; its only config is base, which does not.
- **saas-billing's populations moved**: 533 companies (format 12 had 541) and 9,749
  users (9,858).
- Empty engine kinds and collections need an `expected-empty.yaml` entry wherever a
  config ships them (security-logs' base allowlists `engine__pairing` this way).

## Config runs

Every run went through `gate --exclusive` once, under `/usr/bin/time -v` (peak =
largest process RSS), on the worktree's `.venv`, at the default four DuckDB threads
and the 3 GiB memory limit. THP was `madvise` for every row. The harness was checked
first: a 500 MiB allocation read 0.50 GiB. Exports were DuckDB; streams were JSONL to
files with `--fast`.

### Committed configs

| Config | Result | Cause | Peak GiB |
|---|---|---|---|
| security-logs dimensional | exports; 5/5 gates | — | 0.90 (gates 0.95) |
| security-logs source | exports; 5/5 gates | — | 3.00 (gates 3.10) |
| security-logs base | exports; 5/5 gates | — | 1.01 (gates 1.03) |
| security-logs stream | refused at load | grammar: `streams.1.kind.sub_types`; also names (`tick_decision`, `entity`) | 0.04 |
| nhs dimensional | refused at plan | names: `keys.actor` | 0.09 |
| nhs source | refused at load | grammar: `sub_types` on five tables | 0.04 |
| nhs base | refused at load | grammar: `exclude: {kinds: [queue]}` (now a list) | 0.04 |
| nhs stream | refused at plan | names: kind `actor` | 0.09 |
| nhs corrupt | refused at plan | names: `records__actor` | 0.29 |
| retail dimensional | refused at plan | names: `keys.actor` | 0.09 |
| retail source | refused at load | grammar: `sub_types` on 4 tables and 4 event sources | 0.04 |
| retail base | refused at plan | names: `keys.actor` | 0.09 |
| retail stream | refused at load | grammar: `sub_types` on 3 streams | 0.04 |
| retail corrupt | refused at plan | names: `records__actor` | 0.37 |
| ride-sharing dimensional | refused at plan | names: `keys.entity` | 0.09 |
| ride-sharing source | refused at load | grammar: `sub_types` | 0.04 |
| ride-sharing base | refused at load | grammar: `exclude: {kinds: [tick_decision, queue]}` | 0.04 |
| ride-sharing stream | refused at load | grammar: `sub_types` | 0.04 |
| ride-sharing-marketplace dimensional | refused at plan | names: `keys.actor` | 0.09 |
| ride-sharing-marketplace source | refused at load | grammar: `sub_types` | 0.04 |
| ride-sharing-marketplace base | refused at plan | names: `rename` targets `records__actor` | 0.09 |
| ride-sharing-marketplace stream | refused at load | grammar: `sub_types` | 0.04 |
| ride-sharing-marketplace corrupt | refused at plan | names: `records__actor` | 0.16 |
| saas-billing dimensional | refused at plan | names: `keys.actor` | 0.09 |
| parent-child base | refused at plan | names: `rename` targets `records__actor` | 0.09 |

- Each failure is the first error the config meets. The configs are rewritten from
  scratch (principle 1), so the triage did not chase the errors behind the first.
- No failure is a forge defect or a composite emit fact. `demo.yaml` is a mixer
  preset, not a config; it is checked by `test_demo_presets.py`.

### Unedited `init` proposals (the rewrite baseline)

| World | Dimensional export / gates / peak | Source export / gates / peak | Streaming: events, size, peak |
|---|---|---|---|
| security-logs | ok / 5 of 5 / 0.53 | ok / 5 of 5 / 2.76 (gates 2.82) | 1,195,644, 938 MB, 2.51 |
| nhs | ok / 5 of 5 / 0.41 | ok / 5 of 5 / 1.36 (gates 1.39) | 360,061, 301 MB, 1.19 |
| retail | ok / 5 of 5 / 0.58 | ok / 5 of 5 / 1.26 | 522,238, 309 MB, 1.21 |
| ride-sharing | ok / 5 of 5 / 0.16 | ok / 5 of 5 / 0.20 | 11,639, 2.4 MB, 0.14 |
| ride-sharing-marketplace | ok / 5 of 5 / 0.22 | ok / 5 of 5 / 0.55 | 74,969, 46 MB, 0.36 |
| saas-billing | ok / 5 of 5 / 1.19 (gates 1.20) | ok / 5 of 5 / 2.32 (gates 2.12) | 1,469,961, 601 MB, 1.78 |
| parent-child | ok / 5 of 5 / 0.14 | **refused**: the emit has no runtime anchor (composite emit fact) | 39, 16 KB, 0.11 |

`validate` passed 19 of 19 on every emit (peaks 0.10–0.65 GiB).

## Rulings

### Ruling 1: the committed bundle folders

**Recommendation: delete `examples/*/bundle` in sprint 1; keep `docs/examples/*/bundle`
as the local, gitignored home of each world's format-15 emit; leave `qa/wh/bundle` to
the owner.**

- `examples/*/bundle` (format 9, 115 MB, 8 worlds, tracked).
  - Delete (recommended). Nothing has read them since 2026-08-30; no current forge
    opens a format-9 bundle. They teach a student who clones the repo that the
    examples live there, in a format forge refuses. Git history keeps them.
  - Regenerate at format 15 and commit: puts 130 MB of binaries back in git, against
    the repo's rule that example binaries ship as release assets (the `.gitignore`
    note and finding `ship-real-producer-datasets-outside-git`), and duplicates the
    pack.
  - Keep: dead weight that contradicts the docs.
- `docs/examples/*/bundle` (gitignored; 12–13 in the main checkout).
  - Keep the convention (recommended). The pack builder, the QA gates, the export
    runner, the mixer demo and the demo-preset tests all read it, and composite's
    `--copy-published` already targets this layout. Each sprint worktree copies the
    5f64ab82 emits in from `~/.cache/forge-control/emits/5f64ab82/<w>/bundle`. The
    main checkout's format-12 copies become stale at the merge; replacing them is a
    local step for the owner, not repo state.
  - The main checkout's local airline-ops, saas and shipping folders have no configs
    and are not named; delete them locally or leave them. airline-ops cannot be
    rebuilt (composite dropped it).
- `qa/wh/bundle` (format 11, a local saas-billing working copy): not repo state and
  read by nothing. The owner can delete it; section 5 does not touch it.
- What would change the call: a test or tool that needs a real emit in CI. None does;
  CI uses synthetic builder emits by design.

### Ruling 2: security-logs' attack label

**What leaks, measured on the emit.** The four `external` hosts run only `approach_*`
lifecycles (no benign session), so the lifecycle name labels every one of their 2,687
events (0.6% of 438,499). The `stage` key in `prop__context` leaks on 454 of them
(`attempt_rejected` 448, `staging` 3, `moving` 3); its other values (`auth_failed`,
`session_active`) also occur on benign sessions. Lifecycle `dispatch` is clean
(states `classifying`, `routed`).

| Config | Where it says "attack" |
|---|---|
| dimensional | `fact_security_event.session_type` (`approach_burst`, ...); three journey facts named `fact_host_approach_*`; the absence of the four hosts from every benign journey fact; `details` carries `stage` |
| source | `security_events.session_type`; `details` carries `stage` (the header already names this leak) |
| stream (once rewritten) | whatever it carries of `lifecycle` and `context` (today's format-13 config carries `context`) |
| base | everything, by design: the answer key |

The README promises "No row anywhere says attack" and "Hand students the dimensional,
source, or stream outputs". In format 15 that is false for all three. The format-13
configs hid labels that lived on separate records (`journey_instance`). Format 15
writes the lifecycle onto every decision (C17).

**Options, by what the pack teaches:**

1. **One answer key, three unlabeled products.** Dimensional, source and stream drop
   every lifecycle-derived column and table: `session_type`, `session_number`,
   `details`, and every journey fact (dropping only the `approach_*` facts still leaks
   by omission). Teaches unsupervised hunting everywhere. But the star loses the
   journey grain, the payoff slice's reason for being, and no export keeps sessions.
2. **Two tiers (recommended).** The student products are the ones a SOC has: source
   (the SIEM's backing store) and stream (the live feed). They carry no label: they
   drop `session_type`, `session_number` and `details`. The dimensional star becomes
   the labeled warehouse: it keeps sessions and journeys by name, for supervised
   exercises (train on behaviour, score against `session_type`). Base stays the full
   answer key.
   - The README is rewritten around the two lessons: hunt in source/stream, evaluate
     in the warehouse.
   - Source's "session" exercise becomes sessionizing by time gaps, a standard SIEM
     task.
   - The cost: `bytes_transferred` leaves the student products with `details`, because
     no surface drops one JSON key (vault finding).
3. **Reframe the pack as labeled.** Keep everything and rewrite the README. This is the
   cheapest option, but it loses the pack's one distinct lesson: no other named world
   teaches detection without labels.
4. **A new forge surface** (drop one JSON key, or recode values in source), then
   decide. That is a `src/` design after the merge. It would bring back
   `bytes_transferred` and could keep sessions under neutral codes, but rarity alone
   would still expose three session types used by four hosts. It does not remove the
   need to choose 1, 2 or 3 now.

Why 2: it keeps the distinctive lesson where it is realistic (a SOC's log store does
not name the attack), keeps the payoff slice's warehouse design whole, and gives ML
researchers, one of forge's named audiences, a labeled set. It needs no `src/` change.
It reverses the README's "hand students the dimensional output" and the dimensional
header's placement of the warehouse among the student products, so it is listed under
"Visible to authors and consumers". What would change the call: an owner preference
for one product type per pack, or the JSON-key surface landing before the pack ships.

### Ruling 3: nhs `source.yaml`, and the old `exclude` in base configs

- `docs/examples/nhs/source.yaml` declares `sub_types` on five tables (ward, theatre,
  diagnostic, procedure, medication). In format 15 each of these is its own type, so
  the split tables map one-to-one onto types and need no selector.
  - **Recommendation: rewrite from scratch from `init --mode source` plus the atlas**
    (it exports and passes every gate unedited, 1.36 GiB). Do not convert line by
    line (principle 1).
  - Deleting nhs source is not an option: the nhs pack ships it.
- `docs/examples/{nhs,ride-sharing}/base.yaml` use `exclude: {kinds: [...]}`. `exclude`
  is now one list of kind names, and the names they list (`queue`, `tick_decision`)
  are now `engine__queue` and `engine__decision`, both non-empty.
  - **Recommendation: base excludes nothing.** Ship every kind, as security-logs'
    base does, and allowlist each empty kind in `expected-empty.yaml`, with the world
    fact as its reason. Base is the kind-shaped answer key, and an empty table states
    that the world has no pairings honestly.
  - Excluding `engine__queue` would also leave consultant's and driver's
    `capacity__queue` keys pointing at a table the export does not ship (base keeps
    an excluded target's key).
  - The dimensional `exclude: {kinds: [queue]}` guards in nhs and ride-sharing name
    nothing that exists. They go in the rewrite.

### Ruling 4: the source-init reference into a commented-out table

**A named world has an instance, so section 5 settles it.** The check script found
the known instance on the spanning fixture, and its mutant (without the single-target
reference branch) found none. On the named worlds:

| World | Instance |
|---|---|
| nhs | `consultant.prop__capacity__queue → engine__queue` (commented out) |
| ride-sharing | `driver.prop__capacity__queue → engine__queue` (commented out) |
| security-logs, retail, ride-sharing-marketplace, saas-billing, parent-child | none |

Options:

- **(a)** `init` writes a full `columns:` list without the column. Init-only, but the
  list hides the table's other columns behind an enumeration, and it goes stale when
  the author edits the table.
- **(b) recommended:** source tables gain **`ignore:`**, the word and the semantics
  events sources already have (`only` / `ignore`: widen by subtraction). `init` writes
  `ignore: [prop__capacity__queue]` with a comment naming the commented-out target.
  Uncommenting the target means deleting that line. It is a general authoring gain
  too: today, dropping two columns from a 64-column table means listing the other 62
  (nhs's source header complains of exactly this).
- **(c)** Make source init propose engine kinds active, as streaming init does. This
  reverses Doc 3's recorded `init` design (engine kinds commented, their names left to
  the author), so it is not recommended here. The broader question is filed as a vault
  finding: source init comments out every world's event log.

Cost of (b): one model field with the existing `only`/`ignore` validation (unknown
names, slice-only names), the init rule, `source.md`, and tests on the spanning
fixture. About 2 h, in sprint 1. It is the only `src/` change section 5 needs.

### Ruling 5 (prepared for control): what the format-15 pack holds

See § The pack. **Recommendation: nhs, saas-billing and security-logs.** Adding
security-logs is a new entry consumers will see, so it is an ask.

### Ruling 6 (prepared for control): what "every mode and corrupter exports every named world" runs

Section 6's check, read literally, covers modes and corrupters some worlds have no
config for (saas-billing has only dimensional; security-logs, ride-sharing and
parent-child have no corrupt config).

- **Recommendation.**
  - The curated configs that exist are rewritten.
  - security-logs gets a `corrupt.yaml`, promoted from Doc 6's real-emit config. It is
    the flagship format-15 world, and a corrupted SIEM log is a good data-quality
    lesson.
  - Section 6's matrix runs the unedited `init` proposals (dimensional, source,
    streaming) and a bare base config for every pair with no curated config. This
    triage already shows those pass.
  - Corrupters run on the four worlds that have a corrupt config.
- No new curated configs are written for saas-billing's other modes, or for corrupt on
  ride-sharing, parent-child and saas-billing. Writing them is about 4–6 h of examples
  nobody has asked to teach from.
- Because this narrows the literal reading of a plan check, it goes to control as a
  scope question.

## The pack

**How it is built, published and read.**

1. Author the configs in `docs/examples/<name>/`.
2. `uv run python tools/build_dataset_pack.py <name> --out <dir>` builds the archive and
   prints the stamped fields.
3. Upload the archive to a GitHub release.
4. Paste the entry (URL, sha256, size, `base_format_version`) into
   `src/fabulexa_forge/datasets/manifest.yaml`.

An installed forge reads only the manifest baked into its wheel. `datasets get <name>`
downloads that URL, verifies it, extracts it and prints the commands; the reader's
version gate then opens only bundles at the wheel's supported version.

**What main's install reads.** Today main's wheel is at format 13 and its manifest
points at `datasets-v10` (format 13), which works. At the merge, main's wheel becomes
format 15. Its manifest must then name format-15 packs that already exist as release
assets, or `datasets get` hands users bundles the reader refuses.

**What changes:**

| Change | Where | Who |
|---|---|---|
| Format-15 bundles (5f64ab82) in the worktree's `docs/examples/<name>/bundle` | local | sprint |
| Rewritten configs, overlays and supplements per packed world | `docs/examples/` | sprints 2–3 |
| Build each pack; the builder's load check and version gate pass by construction | `tools/build_dataset_pack.py` (unchanged) | sprint 5 |
| Upload to a new release, `datasets-v11` | GitHub | **control or owner** (outward-facing) |
| Restamp the manifest entries (URL, sha256, size, version 15); commands per entry | `manifest.yaml` | sprint 5, after the upload |
| Remove the ledger's datasets entry (the hygiene test then passes) | `tests/port_ledger.yaml` | sprint 5 |
| Remove the `if: github.head_ref != 'base-format-15'` skip, so the merge PR runs the real `get` and every command | `.github/workflows/datasets.yml` | sprint 5 |
| Row-count comparison against `datasets-v10` | `fabulexa-forge compare` | informational only (principle 2) |

**Which datasets (ruling 5).**

- **nhs and saas-billing:** keep both names, so `datasets get nhs` and `datasets get
  saas-billing` keep working for installed users and for complex_queries'
  provenance notes.
- **security-logs:** add it. It is format 15's flagship, its configs are the
  most-checked in the repo, and it is the one unsupervised-detection lesson.
- Retail and the two ride-sharing worlds stay repo examples; a later manifest entry
  can add them.
- Peaks so far: nhs and saas-billing proposals at most 2.32 GiB; security-logs at most
  3.10 GiB.

## Work list, as sprints

| # | Sprint | Contents | Cut |
|---|---|---|---|
| 1 | `authoring-surface` | `ignore:` on source tables, and init writes it (ruling 4; the one `src/` change: `config/models.py`, `exporters/source/init.py`, `source.md`, tests on the spanning fixture); the `export-config` skill rewritten for format 15 and the `corrupt-config` line; delete `examples/*/bundle`; recipe rename `dim-type1-filter-split` and the README wording; the `zero_rows.py` docstring and the dead `.gitignore` line | 3.75 h |
| 2 | `security-logs-and-saas-billing` | security-logs: ruling 2 applied to source, plus the README rewrite; `stream.yaml` rewritten; `corrupt.yaml` promoted; `expected-empty.yaml`. saas-billing: dimensional rewritten from scratch (domain names kept where the warehouse's readers know them), overlay and supplement, `expected-empty.yaml`. parent-child: base. Each export gated and peaked once | 4.25 h |
| 3 | `nhs-examples` | nhs dimensional (the largest config), source, base, stream, corrupt, `demo.yaml`, README overlay, `expected-empty.yaml`; gates and peaks | 5.0 h |
| 4 | `retail-and-ride-sharing` | retail and ride-sharing, all modes and presets; the three `test_demo_presets` join entries leave the ledger (the test made to run without a bundle where it can) | 5.25 h |
| 5 | `marketplace-and-the-pack` | ride-sharing-marketplace (its events are pairings; it has no decisions or memberships), its preset and the rewritten fourth demo test; build the three packs; manifest restamp after control's upload; the datasets ledger entry; the workflow skip removed; `PROCESS.md` amended for a non-additive bump; `CLAUDE.md`, `CAPABILITIES.md` and `architecture/README.md` updated | 5.25 h |
| | **Total cut** | | **23.5 h** |

- Every sprint gates on `tests/recipes`, `tests/datasets` and the area it touches;
  sprint 1 also gates on `tests/config` and `tests/exporters/source`. Every published
  export runs once under `gate --exclusive` with its peak and all five QA gates.
- Sprints 2–5 are authoring. A rewritten config starts from the world's `init`
  proposal and its `ATLAS.md`, with domain table names, never kind names. It is not
  converted from the format-13 file. Header counts are queried on the 5f64ab82 emit.

### Estimate

- **Calibration.** Doc 7's sprints took 3.2, 3.15 and 3.6 h against plans of 7.75, 5.5
  and 6.5 (0.41–0.57 of plan; 0.54 of its cut). Doc 6 ran at 1.10 of its cuts.
- **Most likely about 18 h of sprint time**, the midpoint of 0.55–1.10 × 23.5 h
  (13–26 h). Authoring sits nearer Doc 6 than Doc 7: every config is a set of
  domain judgements with a real-emit run behind each.
- Active wall time at 1.6–1.9×: about 29–34 h.
- **Risks.** The nhs dimensional rewrite (1,211 lines; the biggest single unknown).
  The marketplace's changed event model (its old star read decisions and bindings
  that no longer exist). Any rewritten source config near the 3 GiB memory limit: the
  security-logs source export sits at 3.00 GiB today.
- The release upload waits on control. Sprint 5 can finish everything else first, and
  restamp after the upload.

### Design doc or not

**Straight to sprints. No `/arch-design`.**

- Section 5 has one `src/` change: `ignore:` on source tables. It is additive, it
  mirrors a field events sources already carry, and it touches no shared surface (not
  the reader, the builder, `exporters/_shared` or the folds). Sprint 1's spec records
  its design: semantics, validation, the init rule and the `source.md` section.
- Everything else is authoring against grammar the mode docs already designed, folded
  and recorded.
- A design doc would spend a review cycle on about 2 h of code.
- What would change the call: choosing option 4 of ruling 2 (a JSON-key or
  value-recode surface) for the pack, or the nhs or marketplace rewrite finding a mode
  that cannot express a needed shape. Either is a new surface and would get its own
  doc.

### Section 6 checks that section 5 feeds

| Section 6 check | Fed by |
|---|---|
| Every mode and corrupter exports every named world cleanly, each under 4 GB | sprints 2–5's configs and peaks; ruling 6's matrix |
| QA gates on every example export | each sprint's gate runs; `expected-empty.yaml` per world |
| The Datasets workflow green on the format-15 pack | sprint 5 (pack, manifest, workflow skip removed) and control's release upload |
| Port ledger empty, then its hook and YAML deleted | sprints 4–5 remove the last five entries; section 6 deletes the mechanism |
| Every capability dropped or redesigned recorded in section 1 | ruling 2 (labels dropped from security-logs' student products: a config choice, not a capability); ruling 4 (a capability added) |
| CI green, full suite | every sprint's final `make check` |

## Ledger before and after

- Before: 5 entries: `recipes` 4 (the demo presets), `datasets` 1.
- After: 5, unchanged. The triage changed no test. All five are section 5's, as the
  work list shows.

## Gates

| Run | Command | Minutes | Result |
|---|---|---|---|
| Area suites, shuffled | `uv run pytest tests/recipes tests/datasets tests/test_cli_datasets.py` | 1.4 | 488 passed, 5 skipped (the five bundle-dependent demo-preset tests: no bundle here), 1 xfailed (the datasets entry) |
| Emit builds (5 worlds, serial, `gate --exclusive`) | `tools/regen_example_bundles.sh <w> --jobs 1 --copy-published …` in the private clone | 9.0 | all built |
| Config runs (7 worlds: profile, validate, committed configs, init proposals and their exports, QA gates; each step `gate --exclusive`) | `run_world.sh` (scratch) | 7.1 | as tabled |
| Streaming init proposals (7 runs, `gate --exclusive`) | `fabulexa-forge stream … --fast` | 1.1 | all streamed |
| Init-check script against the spanning fixture, and its mutant | scratch | < 0.1 | instance found; mutant killed |
| Final ledger check | `~/.claude/handoffs/control2/gate make check` on 68bfb5a (the report commit) | 24.4 | rc 0; 8,905 passed, 19 skipped (the four ledgered demo presets among them), 1 xfailed (the datasets entry) |

- The commit after 68bfb5a edits only this table, to record the result.
- For TRIAL.md: the full `make check` caught nothing the area suites missed (the
  triage changed no test or source file).

## Decisions

1. **Run the unedited `init` proposals as well as the committed configs.** They are
   the rewrite baseline and the parity evidence for every world × mode pair without a
   curated config. The committed configs alone would have shown only that 22 of 27 do
   not load. Rejected: committed configs only.
2. **Classify by first error; do not chase deeper ones.** Every failing config is
   rewritten from scratch (principle 1), so its second error has no value. What would
   change it: a config to be converted rather than rewritten.
3. **security-logs: two tiers (ruling 2, option 2).** Rejected: one answer key with
   three unlabeled products (it destroys the star's journey grain); relabeling the
   pack (it loses the pack's unique lesson); waiting on a new surface (`src/` after
   the merge, and the choice remains). What would change it: the owner wanting one
   product type per pack.
4. **Bundle folders: delete `examples/*/bundle`, keep the gitignored
   `docs/examples/*/bundle` convention, leave `qa/wh` to the owner (ruling 1).**
   Rejected: committing format-15 binaries (against the repo's rule and duplicating
   the pack); keeping dead format-9 data.
5. **Base configs exclude nothing and allowlist empty kinds (ruling 3).** Rejected:
   rewriting `exclude` with the engine-kind names (it leaves a reference key into an
   unshipped table and hides an honest world fact).
6. **The source-init remedy is `ignore:` on source tables (ruling 4).** Rejected:
   `init` writing `columns:` (opaque and goes stale); init proposing engine kinds
   active (reverses Doc 3's recorded design). What would change it: control preferring
   to keep source's grammar frozen until after the merge.
7. **The pack holds nhs, saas-billing and security-logs (ruling 5; for control).**
   Rejected: the same two as today (it leaves out the format's best example); all
   seven worlds (more CI jobs and examples with no teaching plan behind them).
8. **Section 6's matrix is the curated configs plus the unedited proposals (ruling 6;
   for control).** Rejected: writing about ten more curated configs.
9. **Worlds outside the named list stay out.** airline-ops is gone from composite;
   saas and shipping have no forge config and saas was retired in favour of
   saas-billing.
10. **Rename the recipe `dim-type1-subtype-split` to `dim-type1-filter-split`.** Its
    lesson (a records-grain `filter` on a discriminator) is format-15 correct, but its
    name teaches a concept forge removed.
11. **Synthetic `records__actor` / `records__entity` names in unit tests stay.** They
    are legal type names (`test_retired_format13_names.py` says so), the tests assert
    format-15 behaviour, and renaming about 30 files buys nothing a reader needs.
12. **The `export-config` skill is rewritten first (sprint 1).** Every config in
    sprints 2–5 is authored with it, and today it teaches `record_roles` and the
    sub-type partition.
13. **The demo-preset join test runs without a bundle where it can.** Today it skips
    in CI, so its ledger entries can be checked only where bundles exist. Sprint 4
    checks whether `build_topic_set` needs the emit; if not, it drops the skip.
14. **No design doc** (§ Design doc or not).
15. **No test-only change in this triage.** No ledgered test can pass without the
    rewrites.

## For a vault finding

- **Source init comments out every world's event log.** Its proposal keeps types only,
  so on every named world the unedited source extract has no events table
  (`engine__decision`) and no bookings. Streaming init keeps engine kinds active
  (control's Doc 5 ruling). The two `init`s disagree on what a first export of a
  format-15 world teaches. Not section 5's: it is Doc 3's recorded design.
- **No surface drops one key from an `extra_data` JSON column.** security-logs'
  `details` must leave the student products whole to drop `stage`, and
  `bytes_transferred` goes with it.
- **parent-child's emit has no `runtime` block** (a composite emit fact). Source and
  streaming need `--base-date` on it; its unedited source proposal fails without one.
- **ride-sharing-marketplace's emit has no decisions and no memberships.** Every
  collection is empty and events are pairings only. For composite to confirm it is
  intended; section 5 rewrites the marketplace around it.
- **ride-sharing is the only named world with queue waiters (840).** Input for the
  queue-state finding (nhs's queues have none).
- **complex_queries vendors a format-12 saas-billing warehouse** (`saas-billing-v3`,
  from `datasets-v7`). The format-15 pack changes the data (533 companies instead of
  541); re-vendoring and re-grading is complex_queries' own step.

## Visible to authors and consumers

All forecasts: section 5 has not built them.

- **Export authors.**
  - Source tables gain `ignore:` (a column denylist, the same word events sources
    use).
  - `init --mode source` writes `ignore:` for a reference column whose target table it
    comments out; nhs's and ride-sharing's proposals change by one line each.
  - The `export-config` skill teaches format 15.
  - The recipe `dim-type1-subtype-split` becomes `dim-type1-filter-split`.
- **Students and teachers using the examples.**
  - Every example config except security-logs' three is new, with domain table names
    and format-15 counts. Table and column names change wherever the old ones were
    kind-shaped (for example nhs's catalogue tables, retail's `actor`-keyed tables).
  - security-logs' source and stream outputs lose `session_type`, `session_number` and
    `details`.
  - The security-logs README changes its premise: source and stream are the unlabeled
    student products; the dimensional warehouse is labeled.
  - Base configs ship empty engine kinds as empty tables.
  - The format-9 `examples/*/bundle` folders disappear from the repo.
- **The pack (`datasets list` / `get`).**
  - A new release, `datasets-v11`; entries at format 15.
  - nhs and saas-billing keep their names with new data.
  - security-logs is new if control agrees.
  - The airline-ops asset is not carried forward.
  - Commands per entry may change with the configs.
- **complex_queries.** Its vendored warehouse is unaffected until it re-vendors. A
  re-vendor from the format-15 saas-billing pack brings new row counts, and possibly
  new table or column names where the old ones were kind-shaped; every tier must be
  re-graded.
- **Workshop.** No change from section 5 beyond Doc 6's `defects.json` version 2. The
  example corrupt configs' table names change (`records__patient`, not
  `records__actor`).
- **Loom.** No change from section 5. The migration note's statement that the
  format-15 packs come from this plan becomes true at the merge.

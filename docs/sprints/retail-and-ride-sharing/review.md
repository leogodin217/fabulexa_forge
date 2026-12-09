# Sprint Review: retail-and-ride-sharing (cycle 2)

**Date:** 2026-12-09
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: merge-base with `base-format-15` (3886b1c); commits 4be66b2, de90c56,
a77526c, f1cd38b. The sprint changes no `src/`. Gates 1, 2, 5, 6 apply mainly to the
three demos and `tests/recipes/test_demo_presets.py`.

## Cycle 1

Blockers recorded in cycle 1, and how f1cd38b resolved them (verified in the tree):

- **B1 (stale ledger count)**: FIXED. `docs/architecture/README.md:390-392` now says
  "cli, recipes, integration and playback areas carry no entries ... One datasets entry
  remains"; the Status row at `:442` lists `recipes` among the ported areas;
  `docs/CAPABILITIES.md:45-47` says "The one test that awaits a port — a datasets test".
  `tests/port_ledger.yaml` holds exactly one entry (datasets), so all three agree.
- **B2 (recipes README said base keeps engine kinds under contract names)**: FIXED.
  `docs/recipes/README.md:209-215` now says engine kind names leave an export through
  `rename`/`kind_labels`, `mode: base` included; base's derived default is
  `engine__queue` / `engine__queue_key`; a base `rename` gives the domain noun
  (`base/base-rename-table`: `queues`, checked against
  `examples/recipes/base/base-rename-table/config.yaml`); the naming rule is stated as
  every kind with rows takes source's plural noun, an empty engine kind keeps its
  contract name. This matches the retail and ride-sharing `base.yaml` files
  (`customer_actions`, `trip_assignments`, `dispatch_queues`; `engine__pairing` with no
  rename) and the skill (`export-config/SKILL.md:75-77`, `:926-932`). The text names no
  nhs or security-logs file and does not claim they follow the rule.

Cycle 1 observations carried: single-call demo helpers (O1), the topic-name test not
refusing `queue`/`id`/`decision`/`pairing` (O2), one long skill line (O3, now five).

## Files read

Read IN FULL: `docs/examples/ride-sharing/{README.md,dimensional,source,base,stream,demo,expected-empty}`
(.yaml), `docs/examples/retail/{README.md,dimensional,source,base,stream,demo,corrupt,expected-empty}`,
`docs/examples/ride-sharing-marketplace/{stream,demo}.yaml`, `dev/demo/README.md`,
`tests/port_ledger.yaml`, `tests/recipes/test_demo_presets.py` (147 lines, whole),
the three demos (`phase_1_ride_sharing.py` 548, `phase_2_retail_tables.py` 227,
`phase_3_feeds_presets_corrupt.py` 272), `.claude/skills/export-config/SKILL.md`
(1136 lines, whole), `.claude/skills/corrupt-config/SKILL.md` (330 lines, whole),
spec.md (679 lines, whole). Canonical docs: the f1cd38b diff plus the surrounding
sections read in `docs/architecture/README.md` (§ The port ledger, § Status),
`docs/CAPABILITIES.md` (lines 20-60) and `docs/recipes/README.md` (190-230, 405-410);
grepped `docs/architecture/*.md`, `CAPABILITIES.md`, `README.md`, `Makefile` for stale
mentions (none). Not read in full: `docs/sprints/.../state.yaml` (status flips only,
diff read). Read-only checks on the 5f64ab82 emits: retail sidecar columns
`prop__phone`/`prop__street_address` and the ride-sharing waiters table.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No src. Single-call helpers in the demos (O1). |
| 2. Consistency / DRY | clean | 0 | Demos 2 and 3 import phase 1's checks; the format-13 kind list repeats in demo 3, the test and demo 1's vocabulary (demo-scope only). |
| 3. Test names | clean | 0 | `test_no_topic_is_an_engine_kind_name` (test_demo_presets.py:131) asserts `engine__` prefix and the five format-13 names, per preset. |
| 4. Test value | observations | 1 | The new test pins `engine__` and five format-13 names only (O2). |
| 5. Coverage | clean | 0 | No src file changed; coverage not run. Targeted run: `pytest tests/recipes/test_demo_presets.py tests/test_version_literal_hygiene.py` 22 passed. |
| 6. Type-ignore density | clean | 0 | `grep` of the full diff: 0 `type: ignore` added. |
| 7. Spec <-> codebase | observations | 3 | Both cycle-1 blockers fixed; no other canonical doc stale. Three observations (O3-O5). |
| 8. Workspace | clean | 0 | `git status --porcelain`: only this `review.md`; nothing tracked under `docs/examples/*/bundle` or `exports`. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` once: exit 0, every hook Passed. |
| 10. Demos | clean | 0 | Each demo run twice: exit 0, outputs identical (cmp). |

## Findings

### Gate 1: Dead code
- **O1** (observation) `phase_1_ride_sharing.py:132` `name_stem`, `phase_2_retail_tables.py:136` `base_names_by_kind`, `:142` `source_names_by_kind` and `phase_3_feeds_presets_corrupt.py:155` `operation_tables` each have one call site. Sprint demos, not product code; inlining is optional.

### Gate 4: Test value
- **O2** (observation) `tests/recipes/test_demo_presets.py:131` `test_no_topic_is_an_engine_kind_name` refuses a topic whose last segment starts with `engine__` or is `actor`, `entity`, `resource`, `journey_instance`, `tick_decision`. This is exactly spec phase 3 (lines 429-432). Success Criterion 7 (spec line 90) also names `queue`, `decision`-style and generic `id` words; only the demos' `KIND_VOCABULARY` enforces those, on these worlds only. A preset topic `x.queue` passes the committed test. The skill text (export-config:1012-1015) describes the test accurately.

### Gate 7: Spec <-> codebase

Success Criteria (spec 65-99), against the committed files:
1. ride-sharing and retail dimensional/source/base exports, 5/5 gates, peaks: evidence in the phase 1 and 2 commit messages (ride-sharing 0.17/0.20/0.17 GiB; retail 0.42/0.48/0.56 GiB; run_gates 5/5 each); not re-run by rule. All under 4 GiB.
2. Streams under 4 GiB; retail corrupt exit 0, 974 defects (C6 684, contract-only 290), corrupted dimensional export exit 0: phase 3 commit message (retail stream 0.39 GiB, marketplace 0.21 GiB, corrupt 1.87 GiB, export 0.41 GiB). `corrupt.yaml` declares four operations; the header's counts reconcile (456+228=684; 245; 45).
3. README names and SQL on the real exports: recorded in the phase 1 (30 names, 6 SQL), phase 3 (35 names, 13 tables, 4 SQL) commit messages. Demo part (k)/(f) re-checks names against the configs; ran green twice. I confirmed 840 waits, mean 25.1 min on the emit.
4. ride-sharing source ships `dispatch_queues` and `dispatch_queue_waits` (`source.yaml:248-279`), no `ignore` of `capacity__queue` (demo phase 1 part h); `dimensional.yaml` `fact_match_wait` is membership grain over `engine__queue.waiters`.
5. Both `base.yaml` files have no `exclude`; each names every non-empty engine kind in the domain's words; both `expected-empty.yaml` `base:` keys are exactly `engine__pairing` (demo parts i).
6. Join cases: `test_demo_joins_resolve_against_topic_set` and the pinned list pass for all four presets (22 passed); `tests/port_ledger.yaml` has the datasets entry only, empty `recipes:` key gone.
7. No table or topic is kind vocabulary; no `sub_types`/`exclude` (demo `check_vocabulary`, `check_forbidden_keys`).
8. `date_dimension`: ride-sharing 2026-01-05..2026-01-12 (`dimensional.yaml:106-108`), retail 2022-03-01..2025-01-01.
9. Sprint-end gate is the orchestrator's; not run.

Decisions: 1 holds (ride-sharing `trips, riders, zones, drivers, trip_assignments, dispatch_queues`; retail `customers, products, storefront_hosts, customer_actions`; `engine__pairing` unrenamed; names equal source's, demo phase 2 `check_base_names`). 2, 3, 4, 5, 6 (retail one join, ride-sharing none, marketplace four), 7 (`rides.*`, `retail.*`, `marketplace.*`), 8 (READMEs, no sprint/decision numbers), 9, 10, 11, 12, 15 hold. Decision 13/14 are process.

Sprint-5 hand-off: spec decision 1 (lines 542-553) lists each nhs and security-logs rename, what stays, and the follow-on text; decision 7 is met by `ride-sharing-marketplace/stream.yaml:16-21` (tables `riders, drivers, zones, matches` with `rider_id`, `driver_id`, `zone_id`, `match_id`). Concrete enough to act on.

No-stale check across canonical docs: `docs/CAPABILITIES.md`, `docs/architecture/README.md`, `docs/recipes/README.md`, `dev/demo/README.md` (three preset rows match the committed `stream.yaml` topics and `demo.yaml` joins), `Makefile`'s preset list, both skills: no remaining statement of the old ledger count, base keeping contract names, or the old preset topics. `docs/architecture/source.md:1569` ("nhs and ride-sharing" `capacity__queue` in `init`'s proposal) describes `init`'s behavior, still true.

Findings:
- **O3** (observation) `.claude/skills/export-config/SKILL.md:577` (carried, cycle-1 O3) and now `:621`, `:827`, `:986`, `:994` are long unwrapped lines inside 88-column-wrapped paragraphs (edit seams). Cosmetic.
- **O4** (observation) `docs/recipes/README.md:213-215` and `.claude/skills/export-config/SKILL.md:926-932` state the base naming rule without qualification, while `docs/examples/nhs/base.yaml` (engine kinds on contract names) and `docs/examples/security-logs/base.yaml` (`host`, `account`, `server`, `firewall_rule`, `security_event`) still contradict it until sprint 5 applies spec decision 1's edits. The skill (`:117`) points authors at curated examples as models of reasoning. No text claims they already follow it; this is the planned interim state.
- **O5** (observation) `docs/examples/retail/README.md` (corrupted-extract section), `docs/examples/retail/corrupt.yaml:34-37` and `corrupt-config/SKILL.md:210-213` say base shows no phone or address gap because the column is "tracked". The sidecar declares `prop__phone` and `prop__street_address` `temporal_class: constant` with `history_tracked: true`. The claim is right (base reads the history genesis row for any `history_tracked` column: `derivations/properties.py:72-74`), but the word "tracked" reads as `temporal_class: tracked` to an author checking the sidecar. Say "history-tracked".

### Gates 2, 3, 5, 6, 8, 9, 10
Clean; evidence in the Summary table. Gate 9: `pre-commit run --all-files` exit 0. Gate 10: `phase_1`, `phase_2`, `phase_3` each exit 0 twice with byte-identical output.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers. Both cycle-1 blockers are fixed in f1cd38b. Observations O1-O5 are for the user's per-item decision.

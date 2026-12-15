# Sprint history-value-fk: evidence

Sprint 3 of 3 of the S1 design (`docs/architecture/pending/lifecycle-selection-and-predicates.md`).
Plan f27a46c from main c8578b0. Session: s1s3-impl.

## Commits

| Commit | Cause |
|---|---|
| 608c3a3 | Phase 1: `fk: {via: value}` on the history grains |
| 0295c50 | Phase 2: ride-sharing-marketplace `fact_driver_zone`, its README lesson, the export-config skill |
| 7aa5a3e | Phase 3: cleanup (findings 3-6) |
| 2e9d337 | Sprint review's two test gaps (finding 7) |
| 1542cba | Sprint-end docs from the real run (finding 8; profile, domain reading) |
| 2d2d636 | README: where an open interval ends (finding 9) |

## Gates (union, `-n 6`, shuffled, through control2/gate; hygiene pair 14 passed each time)

| Step | Passed | Minutes |
|---|---|---|
| P1, before the review fix | 8080 | 4.4 |
| P1, after it | 8084 | 4.4 |
| P2 | 8086 | 4.6 |
| P3 | 8086 | 5.2 |
| Final (the code and tests of 2e9d337, the docs of 1542cba) | 8089 | 4.4 |

After the final gate only README prose moved (2d2d636): `tests/recipes/test_example_configs.py` 54 passed and
`readme_sql.py` 0 findings on it. No full local suite ran; CI is the integration check.

## Claims -> deciding test -> mutant killed

Every citation is the `def` line at HEAD. V = tests/exporters/dimensional/test_value_fk.py,
W = tests/exporters/dimensional/test_windowing.py, R = tests/derivations/test_reference_resolution.py,
M = tests/config/test_models.py, D = tests/exporters/dimensional/test_marketplace_driver_zone.py.

| Claim 27, part | Deciding test | Mutant killed |
|---|---|---|
| Each stay its own zone, three surfaces, both grains | V:206 | the hop reads the driver's records cell |
| `target_key` over the elected surface | V:206 (`target_key_over_elected`) | `target_key` ignored on value edges |
| NULL value: NULL, no notice | V:234 | NULL read as an empty id |
| Closure over the population | V:245 | narrowing skipped |
| Self-reference | V:262 | pathfind from the grain's kind |
| Any-kind | V:297 | kind match dropped |
| `where: {value}` | V:311 | filter before the interval ends |
| Type-2 destination, one version per stay | V:339 | reads the records cell |
| Further hops, fixed and any-kind | V:389, V:406 | later hops dropped |
| Deleted target | V:434, V:447 | unresolved gives NULL; inner join |
| Unrecorded id and its one notice | V:463, V:474 | unresolved gives NULL; unrenderable dropped |
| Drained drip equals one-shot | V:536 | filtered destination read as invariant |
| Two value edges on one table, one in `key` | V:562 | both edges share one hop chain |
| `FkValueNotReference`: grain, property; one-shot and drip | V:657, V:673 | grain check, property check removed; check run by the builder only |
| Slice-only further hop refused | V:693 | the value branch returns early |
| Grammar; five membership fields refused | M:1248, M:1276 | refusal dropped (M:1276) |
| `resolve_value_path` | R:494, R:509, R:579 | pathfind from the grain's kind; `references_kinds`, empty-hint and first-entry checks dropped |
| Window reading | W:733, W:742, W:756, W:770, W:788, W:793 | first hop counted; availability rule skipped, and applied without a further hop; population check skipped; always invariant |
| The published declaration | D:99, D:152 | `via: value` as the records cell; key (`driver_id`, `zone_id`) |
| Claim 1 (S3) | tests/integration/test_clean_identity.py (goldens unmoved); the compare | |
| Claim 28 (S3) | the compare and the real run | |

Mutants ran on scratch copies of `src` (`fabulexa_forge.__file__` confirmed), shuffled. Not mutated: M:1248 (parses)
and the two accepted hint forms of R:494.

## Compare (Claims 1, 28)

Capture at c8578b0 (detached worktree s3-baseline-c8578b0), compare at 7aa5a3e (src as final; the later
`dimensional.yaml` edit is a comment, parsed config equal). 22 runs, kit status 1 by design. As predicted:
- 21 runs match, every file including each manifest.
- ride-sharing-marketplace/dimensional.yaml differs by `fact_driver_zone.csv` (new), `dimensional-manifest.json` and
  `dimensional-readme.md` only. Content-checked by exporting both trees: the manifest less the new table's two entries
  (`config.dimensional.tables`, `tables`) equals the baseline's; the readme diff is 15 added lines, none removed.
- No run is more than 13% above its capture in wall or peak; highest peak 1.27 GiB (nhs source).

A first compare started without `REPO` and read the main checkout; it was stopped after three runs and is not evidence
(`compare_s3_wrong-repo.log`).

No echo check ran (sprint decision 7): no field is added, and 21 manifests are byte-equal.

## Real-emit runs (4a284c048 emit; THP `always [madvise] never`)

| Run | Command (gate --exclusive) | Exit | Wall | Peak | Timing log |
|---|---|---|---|---|---|
| marketplace dimensional | real-emit/marketplace_dimensional.sh: export, key, run_gates, readme_sql, profile | 0 (0 failed steps) | export 0.99 s | 0.27 GiB | 1 s, 0.23 GiB (csv) |
| compare, marketplace dimensional | clean_identity.py compare | by design 1 | 1.35 s | 0.23 GiB | 1 s, 0.23 GiB |
| content check, two csv exports | fabulexa-forge export, both trees | 0, 0 | | | |

- 5,777 rows; (`driver_id`, `entered_sim_time`) unique; scd2, refs, trace, zero and determinism PASS.
- Synthetic first (`synthetic_s3.log`): clean 5 rows, 0 failed steps; mutant key (`driver_id`, `zone_id`) killed
  (driver 501 twice in zone 102).
- The first call gave a path one level too high and stopped before any export.
- README numbers, queried on that export: the three driver-hours rows exact; 1,820 of 6,520 matches away from base;
  the driver's zone equals `pickup_zone_id` on all 6,520 (F1); 2,073 open stays, 13 drivers online.
- Corrected: the moves are 2,606 trip ends and 1,098 returns, not 2,610 and 1,094.

## Decisions (implementation)

1. `value_fk_hops` is the one place that checks the grain and the property and resolves the chain; the builder, the
   slice-only check and the window reading call it. Lost: the check in the builder alone, which the incremental path
   reaches second. Would change: a fourth reader that needs the hops of an unchecked edge.
2. The records-cell site is one helper shared with `via: reference`. Lost: a copy in the value builder, which could drift.
3. The published-declaration test takes the two elections its world can use from the published `keys`. Lost: retyped
   keys (would not follow the file), and growing the world a `rider` no claim needs.
4. The demo's home zone is a driver's first zone; the world has no base zone.
5. The compare ran at 7aa5a3e, while tests were still being written: only tests, comments and prose moved after it.

## Findings

| # | Finding | Size | Closed |
|---|---|---|---|
| 1 | Incremental export of a misplaced `via: value` raised AssertionError or another error, not `FkValueNotReference` (review, P1) | medium | 608c3a3 |
| 2 | F1: README said the warehouse cannot show where a driver was when matched | small | 0295c50 |
| 3 | F3: `_find_member_field`'s docstring named a renamed function | small | 7aa5a3e |
| 4 | An over-long comment line in the marketplace header | small | 7aa5a3e |
| 5 | The driver-hours query's end-of-run date was unexplained | small | 7aa5a3e |
| 6 | The refusal tests accepted any exception before checking its type | small | 7aa5a3e |
| 7 | `target_key`, two value edges and a value edge in `key` untested | small | 2e9d337 |
| 8 | Planning's split of the moves was four off | small | 1542cba |
| 9 | Lesson two's other queries used the end-of-run date unexplained | small | 2d2d636 |
| 10 | F2: no recipe teaches `via: value` | medium | open: the S1 fold |
| 11 | The readme every dimensional export writes says an fk into a type-2 dim is the surrogate key as of the fact's time; it is the durable id (`exporters/companion/templates/dimensional.md:21`; older than the sprint) | medium | open: proposed for the S1 fold |
| 12 | `readme_sql.py` runs a README's queries but does not compare the results printed under them | medium | open: proposed, schedule with the next tools/qa change |

Will not fix: the demo and the published-declaration test each build the same small config (a demo is a standalone
script); `_history_value_id_expr` and `_value_hop` have one caller each (documented steps of one rule); the
`history_tracked` refusal of a further hop now follows path resolution (no config reaches the difference).

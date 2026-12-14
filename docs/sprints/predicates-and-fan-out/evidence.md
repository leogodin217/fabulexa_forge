# Evidence: predicates-and-fan-out (S1 sprint 1 of 3)

Final tree 6b85ee2 (plan ade16a9, from main 8710fe6). Line numbers are at 6b85ee2.

## Claims → deciding tests → mutants

| Claim | Deciding test (path:line) | Mutant killed (where) |
|---|---|---|
| 1 (in-repo) scalar/list SQL text unchanged | tests/test_sql.py:79-156 (pre-sprint pins, unchanged by the diff) | — (pins kept verbatim); real half: the compare below |
| 1 (compare) every published table byte-identical; only dimensional manifests' echo moves | compare: 16 match, 6 DIFFERS on `dimensional-manifest.json` only; echo check 9/9 | echo check's forget-`value` mutant killed (derived-elapsed `source.where`) |
| 2 rendering authority: IS NULL, list-with-null, exact complement; one renderer | tests/test_sql.py:258-266, :279-299; structural :383-397 | planted complement / positive renderers killed at test_sql.py:395, :397 |
| 3 value and complement partition the rows, every mode | tests/exporters/test_predicate_modes.py:176-192 | complement as NOT(...) killed at :185 |
| 4 bare null / malformed refused at the entry path | tests/config/test_predicate_value.py:93-102, :122-132 | bare-null skip killed at :99; empty/duplicate skip killed at :128 |
| 5 domain check on every form, null never refused, empty unit legal | tests/exporters/test_predicate_checks.py:136-149, :172-180, :183-200; test_predicate_modes.py:256-272 | not_in skips domain killed at test_predicate_checks.py:87 via :146; whole check skipped killed at :147 and test_predicate_modes.py:264 |
| 6 numeric bounds | test_predicate_checks.py:223-237 | bounds skipped killed at :228 |
| 7 uncastable refused in every mode (dimensional at load) | test_predicate_checks.py:243-249; test_predicate_modes.py:276-289, :432-465; history grains tests/exporters/dimensional/test_predicate_value_paths.py:89-113 | accept-every-element killed at test_predicate_checks.py:246, test_predicate_modes.py:285; hard-coded VARCHAR killed at test_predicate_value_paths.py:110 |
| 8 message: declared values (first 40 + count), close match, deterministic | test_predicate_checks.py:252-286 | close match dropped killed at :255 (and test_predicate_modes.py:267); cap 41 killed at :274 |
| 9 (S1) not_in covering a closed domain and null selects nothing | test_predicate_checks.py:289-315; every mode test_predicate_modes.py:293-308 | check skipped killed at test_predicate_modes.py:308 |
| 12 membership units split by role (disjoint, union = collection) | tests/exporters/test_role_split.py:73-87 (junctions), :96-129 (events sources), :132-151 (streams), :154-172 (dimensional) | element conditions dropped killed at :69 / :82 / :101 / :125 |
| 26 edge one row per (owner, member); ∏ over edges; as_of at most one | tests/exporters/dimensional/test_membership_fanout.py:68-75 (8→6, 10→6), :85-96, :99-109, :112-120, :123-133, :136-156 (9→4); tests/derivations/test_reference_resolution.py:1099-1116 | one row per owner killed at test_membership_fanout.py:67 (4,4); no collapse at :67 (8,10), :150, test_reference_resolution.py:1116; pre-phase edge at tests/integration/test_clean_identity.py:544 |
| 31 history_interval where narrows after formation | tests/exporters/dimensional/test_where_per_grain.py:208-219 | narrow-first killed at :214 |
| 32 history_point where: {value} = pre-rename bytes; value checks | test_where_per_grain.py:201-205 (digest captured at ade16a9); test_predicate_modes.py:409-429; test_predicate_value_paths.py:89-113 | digest narrowing killed at :205; VARCHAR cast killed at test_predicate_value_paths.py:110 |
| 35 (S1) the fan-out fix moves no published row | compare (every data table match); fixture half = Claim 26 | — |
| 36 events-source gate decides by the form rule | tests/exporters/source/test_events_gate_forms.py:94-107 | gate ignores complement killed at :103 |
| 28 (S1) peak and wall of every heavy run | compare log below | — |

Also decided this sprint (not numbered claims): retired `filter`/`value` refused (test_where_per_grain.py:168-171; no-op mutant killed at :170); membership grain owner keys (tests/exporters/dimensional/test_membership_grain_where.py:88-114; tracked-admitted mutant killed at :98); fk destination over a membership dim with owner keys (tests/exporters/dimensional/test_membership_destination_owner_where.py:176-253; old branch killed at :182, :226); records grain + `property` refused (tests/config/test_models.py:1143-1151; killed at :1145); absent predicate column raises (tests/reader/test_relations_predicate_types.py:95-158; VARCHAR fallback killed in every case).

## Sprint-end heavy runs (THP `always [madvise] never` for every figure)

- Capture at 8710fe6 (detached worktree ~/projects/worktrees/s1-baseline-8710fe6, `uv sync --all-extras`), 17:20-17:22: 22 runs, all exit 0, max peak 1.31 GiB (nhs/source).
- Compare on 6b85ee2, 18:07-18:08: 22 runs. Every base, source and stream line `match` (16). The six dimensional lines (nhs, retail, ride-sharing, ride-sharing-marketplace, saas-billing, security-logs) `DIFFERS` with `dimensional-manifest.json` the only differing file, exit 0 and notice counts equal: the predicted echo move. Kit status 1 by design. Max peak 1.29 GiB (nhs/source); every run under 4 GiB. Wall and peak within about 5% of the timing log's median for the same run (the log holds the capture and compare of this sprint only, two entries per run); no move near 50%.
- Manifest echo check (~/.claude/handoffs/s1-design/compare/echo_check.py, the manifest's echo `config.model_dump(mode="json")` of `load_export_config`): proven first on dim-type1-where-split + derived-elapsed (forget-`value` mutant killed at derived-elapsed `$.dimensional.tables[0].source.where`), then 9/9 equal on 6b85ee2 (6 published dimensional configs, 3 recipes; 101 source decls moved).
- Demos: all five twice, byte-identical output, SUCCESS.

## Gates per phase (shuffled, -n 6 through the shared gate)

| Phase | Suites | Result | Minutes |
|---|---|---|---|
| 1 | phase-1 set | 3327 passed | 3.1 / 3.6 / 3.6 |
| 2 | phase-2 set, widened with test_cli_mixer + clean identity | 5723-5767 passed | 3.3-4.2 |
| 3 | widened (config, exporters, playback, notices, cli_corrupted_bundle, cli_mixer, clean identity) | 4811 passed | 2.8-3.7 |
| 4 | widened + derivations, recipes | 5827 + 2 failed (rejoin pins), then 5829 passed | 3.5, 4.0 |
| 5 | widened + derivations, recipes, reader, incremental | 7246 passed | 4.8 |
| review cleanup | union of every touched area + cli_init + qa merge gate | 7492 passed | 5.0 |

Hygiene pair (version literal, retired format-13 names): 14 passed after every phase.

## Findings opened and closed

Opened in the sprint's area: P1 9 small; P2 6 medium + 8 small + 3 out-of-gate failures; P3 1 medium + 4 small; P4 2 gate failures (caused, inverted pins); sprint review 1 blocker (small) + 11 observations (small); claims review 4 small gaps + 1 partial (Claim 32 castability); re-review 2 small observations.

Closed: every one above except two, each decided:
- `config/models.py:948` uncovered `return data` passthrough of a before-validator: will not fix (a test would pin pydantic's own type error).
- `docs/CAPABILITIES.md:180,195,405`, `docs/architecture/README.md:390,396` stale filter/value/notice text: the fold (for-fold note).
Also decided: the spec's Files-table drift (`tests/playback/_stream_config.py` listed, untouched): will not fix, the sprint dir goes at acceptance; 10 stale `.test_durations` keys (pre-sprint or replaced tests): will not fix.
Open after the sprint in its area: 0 beyond the fold item.

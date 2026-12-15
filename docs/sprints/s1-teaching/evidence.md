# Sprint s1-teaching: evidence

Plan fcba1c9 from main d58b983. Session: s1t-impl.

## Commits

| Commit | Cause |
|---|---|
| 9e9248e | Phase 1: the dimensional readme's type-2 key text |
| 4445873 | Phase 2: the pathway world and the five recipes |
| 0429fca | Phase 3: the recipe text S1 made false, and the export-config skill |
| 59a17d3 | Phase 4: cleanup (the index and its test, the drip tests' oracle) |
| d7c0125 | Sprint review's blocker, and the two doc passages the sprint made false |

## Gates (union, `-n 6`, shuffled, through control2/gate; hygiene pair 14 passed each time)

| Step | Passed | Minutes |
|---|---|---|
| P1 | 8091 | 4.9 |
| P2 | 8133 | 5.0 |
| P3 | 8133 | 4.7 |
| P4 | 8142 | 4.9 |

Each gate ran on a detached worktree holding that phase's exact tree, because the nightly run held the machine gate while
the later phases were written; the phase commit is that tree plus its `state.yaml` line. After P4 only prose moved
(d7c0125): `tests/recipes` 486 passed on it. No full local suite ran; CI is the integration check.

## Criteria -> deciding test -> mutant killed

Every citation is the `def` line at HEAD. Mutants ran shuffled, on scratch copies or restored and proven with `cmp`.

| Criterion | Deciding test | Mutant killed |
|---|---|---|
| C1 run and assert | tests/recipes/test_recipes.py:55, test_source_recipes.py:62, test_stream_recipes.py:69 | the five recipe mutants below |
| C1 determinism, names guard | test_determinism.py:133, test_stream_recipes.py:178 | a recipe's `world` ignored |
| C1 drip at four windows | tests/incremental/test_horizon_acceptance.py:170, :200 | a recipe's `world` ignored |
| C2 conformance, nothing skipped, both worlds | test_recipe_conformance.py:28 | `ref_index__ward` fixed at 0 (C17); ward not cleared (C6); creation run row dropped (C13); unstarted run set to 1 (C18) |
| C2 the 32 history rows | test_recipe_conformance.py:88 | the pathway world built as the bed world |
| C3 bed world unchanged | no bed `expect.yaml` in the diff; golden moves are the six digests (tests/integration/test_clean_identity.py) | |
| C4 corrected text | demos/phase_3_corrected_text.py, both rules on a fixture | an interval-field `where` ignored (5 events, not 1); a returning member not collapsed (2 rows, not 1) |
| C5 the text | tests/exporters/companion/test_readme.py:1033 | the old text; "surrogate key" added to the new |
| C5 each join, one row per fact | tests/exporters/test_companion_integration.py:311 | the interval's upper bound dropped (7 rows, not 4); `valid_to IS NULL` dropped (10) |
| C6 | the compare and the line check, below | one other character changed (0 of 6) |
| C7 | tests/recipes/test_recipe_index.py:34, :43 | a row removed; a row naming a missing folder; the recipe root missing |
| The drip oracle's reference columns | tests/_support/test_slice_emit.py:59, :86 | the index repoint removed; the any-kind split removed |

| Recipe | Mutant | Killed by its `expect.yaml` |
|---|---|---|
| dim-type1-state-split | `state` removed, each table | 3 rows, not 1 |
| source/source-state-split | `state` removed, each table | 3 rows, not 1 and 2 |
| | `state` removed from a log source | refused as overlapping; one unfiltered source alone gives 10 log rows, not 14 |
| streaming/stream-state-split | `state` removed, each topic | `d` at seq 5 missing; `u` at seq 3 missing |
| fact-from-journey | `lifecycles: [ed_visit]` | 10 rows, not 13 |
| fact-fk-via-value | `via: reference` | Alice's w001 stay missing |

No recipe covers the base gate's routing by `world` (the five are not base recipes); a throwaway base recipe killed its
mutant.

## Compare (C3, C6)

Capture at d58b983 (detached worktree s1t-baseline-d58b983), compare at d7c0125, emits 4a284c048, THP
`always [madvise] never`. 22 runs, kit exit 1 by design. As predicted:
- 16 runs match (6 base, 5 source, 5 stream): every file, notice line and exit code.
- The 6 dimensional runs (nhs, retail, ride-sharing, ride-sharing-marketplace, saas-billing, security-logs) differ by
  `dimensional-readme.md` alone.
- Highest peak 1.35 GiB (nhs source, THP as above), 1.24 GiB in the capture.

Line check (`~/.claude/handoffs/s1-teaching/readme_check.py`, one run under `gate --exclusive`): 6 of 6. Each readme with
the six old lines put back has the captured SHA-256, so it moved by those lines alone. Proven first on the two spanning
fixtures' six readmes against the digests in git at d58b983 (6 of 6; one other character changed, 0 of 6).

## Decisions (implementation)

1. The union gates ran on frozen trees in detached worktrees. Lost: waiting for the nightly run before each next phase
   (over an hour idle), and gating a tree another agent was editing. Would change: a free gate.
2. Two more recipe comments were corrected than the plan lists (`streaming/stream-where`, `exclude-kinds-tables`): they
   made the same false "load time" claim the Phase 2 review found. Lost: filing them, since the fix is one clause.
3. The stream recipe says a `d` means "the patient moved on", not the plan's "a move": Bob and Cara go home to no other
   topic. Lost: the plan's wording, which its own rows contradict.
4. `source-state-split` pins all 14 log rows with instants and changes, beyond the plan's list, since the paired rows at one
   instant are the lesson.
5. The oracle's test judges C6, C7 and C17, not every check: `slice_only` columns stay at the tape's end by design
   (review.md, will not fix). Would change: an export that reads a `slice_only` column.

## Findings

| # | Finding | Size | Closed |
|---|---|---|---|
| F1 | The index omitted two recipes and nothing checked it | small | 59a17d3 |
| F2 | The skill said a membership stream's `where` reads the owner only | small | 0429fca |
| F3 | Two index rows and three recipe comments false since S1 | small | 0429fca |
| F4 | The dimensional readme's type-2 key text (vault) | medium | 9e9248e; control resolves the note |
| 5 | Two new comments gave the wrong time of a refusal (Phase 2 review) | small | 4445873 |
| 6 | Two older comments and an index row made the same claim | small | 0429fca |
| 7 | The skill said a junction cannot be split by role, and counted bindings, not members, in its fan-out check | small | 0429fca |
| 8 | The drip tests' oracle left `ref_index__` and `ref_kind__` at the tape's end, and an any-kind value as `<kind>:<id>` | small | 59a17d3 |
| 9 | The index's opening and its Corrupters section knew one world (sprint review, blocker) | small | d7c0125 |
| 10 | `dimensional.md` and `CAPABILITIES.md` said no recipe shows state, journeys or `via: value` | small | d7c0125 |

Ten opened (four at planning), ten closed, none left open. Will not fix: review.md.

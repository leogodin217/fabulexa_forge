# S1 cut: lifecycle selection and predicates

Design: `docs/architecture/pending/lifecycle-selection-and-predicates.md` (cited below
as "the doc"), merged to main as PR #104 after two review rounds and the fan-out count
probe. Three sprints, in order; each is planned only after the one before it is merged.
Visible changes go as notes in `~/.claude/handoffs/s1-design/for-fold/`, one file per
sprint, while the doc is open; a fold after sprint 3 turns them into canonical docs.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `predicates-and-fan-out` (S3, the junction split by role, the fan-out bug) | Dimensional `filter` / `value` renamed `where` (no alias), `where` on every dimensional grain over its own row, `where: {value}` on `history_interval`; the published configs, recipes and the export-config skill rewritten; `PredicateValue`'s `[null]` and `{not_in: …}` forms and the bare-`null` refusal; the rendering authority's new forms; the shared value checks (`PredicateValueOutsideDomain`, `PredicateValueUncastable`, `PredicateSelectsNothing` over a `where` domain) in every mode, the notice retired; the events-source gate's form rule; element and member columns as `where` keys on every membership unit, owner-constant keys on the dimensional membership grain; the membership edge one row per (owner, member) | — | 3 h |
| 2 | `lifecycle-selection` (S1) | `state` on every unit over records and its refusals (`StateLifecycleUnknown`, `StateSelectorNotAdmitted`, `StateColumnAsWhereKey`, `PredicateSelectsNothing` over a lifecycle); table renders at the horizon; the state-selection derivation and the selection-aware fold (enter, exit, ties, `r`); kind streams and stream playback's seek; source events sources and the gate's `state` entries; the journey grain and `init`'s journey proposal; nhs's `fact_pathway_state` | 1 | 4.5 h |
| 3 | `history-value-fk` (S10, low priority) | `via: value` on the history grains; a ride-sharing-marketplace driver-zone fact | 1 (the `where` on `history_interval`); runs after 2 | 1.25 h |

Why this order: the doc's Decision 20. S3 lands with or before S1 (owner ruling); the
fan-out fix is a wrong result on clean emits; `state`'s domain checks and its refusals
are sprint 1's shared value checks applied to a lifecycle. Sprint 3 needs nothing of
sprint 2's and could follow sprint 1 directly; it stays third because it is low
priority, and control may drop its example fact and keep the grammar (the doc's sprint
cut).

Estimates are at today's measured speed: the forge suite runs in about 5 min locally
(12 workers), an area suite in 1-4 min, CI on a PR in about 7 min, and the findings
sweep built in about 70 min what an older calibration estimated at 455. Each estimate
is built from its phases' minutes (implementer, area gate, review, fix, demo, commit),
the cleanup phase (15-20% of the sprint), the sprint-end heavy runs and the delivery
check. The doc's own estimates (3, 5, 1.25 h) were already at today's speed; sprint 1
holds the doc's 3 h: its two grammar phases merge (cut decision 3) and the published-value
check is done (cut decision 4), and the sprint end adds a baseline capture (cut decision 6). Total 8.75 h.

## Claims

The doc's 36 claims, with the sprint that decides each. A claim split across sprints is
decided in parts. Every behaviour claim is proven on a synthetic fixture emit with a
mutant killed by an assertion, in the sprint that decides it.

| Claims | Sprint | Part |
|---|---|---|
| 1 | 1, 2, 3 | S1: the compare over every published world (every table byte-identical; only the dimensional manifests' `config` echo moves) and the rendering authority's SQL text for scalars and lists unchanged. S2: the same compare with nhs's named move and the echo's `state` / `lifecycles` keys. S3: the same with the driver-zone table |
| 2, 3, 4, 5, 6, 7, 8, 36 | 1 | — |
| 9 | 1, 2 | S1: a `not_in` covering a closed `where` domain and `null`. S2: the same over a lifecycle's states |
| 10 | 2 | Moved from the doc's sprint 1 (cut decision 1) |
| 12, 26, 31, 32, 35 | 1 | 35 at the sprint-end compare; 26 on the probe's fixture |
| 11, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 29, 30, 33, 34 | 2 | 17 and 23 also on the real emits at sprint end |
| 27 | 3 | — |
| 28 | 1, 2, 3 | Each sprint-end heavy run records peak (THP noted) and wall against the timing log's median. S2 also measures the nhs dimensional export and a security-logs state-split stream |

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| The phase's area suites, shuffled (never `-p no:randomly`), through `~/.claude/handoffs/control2/gate uv run pytest -n 6 -q <dirs>`, minutes in the phase note; pre-commit on the touched files | every phase | The phase's own surfaces pass in random order, so no fixture leaks state between tests |
| `tests/test_version_literal_hygiene.py` and `tests/test_retired_format13_names.py` | every phase that adds or renames a test file | No bare base-format literal and no retired name entered a test (the sweep's CI caught a retired name its phase gates missed) |
| Each behaviour change's fixture test with a mutant killed (a copy edited, or the file restored and proven by `cmp`) | every phase | The test decides the behaviour; it is not a test that passes on the old code |
| Phase review listing each file of the diff it read, citing each claim's deciding test by file and line | every phase | The approval read the code; one without the list is re-run |
| CI on the sprint's PR (lint, mypy strict, the suite in six shards, the Kafka rig) | every sprint | The integration check: the sprint holds across areas. No local `make check`; the session reports READY FOR CI |
| The published-world compare (`REPO=<tree> ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare <dir>`, each run its own `gate --exclusive`), against a capture of the sprint's baseline sha taken at sprint end | every sprint end | Clean exports move only by the sprint's named causes (Claims 1, 35); every published export peaks under 4 GiB, wall and peak against the timing log's median (Claim 28). The nightly runs these on main from 2026-12-14; until it has run green once, each sprint runs its own |
| The manifest echo check: each published config's validated model dumped by the baseline tree and by the sprint tree, the difference equal to the predicted key moves | 1, 2 | The `config` echo moves exactly as decision 26 names, on real configs, with no export |
| Sprint 2's real-emit runs under `gate --exclusive`, each after the same command on a synthetic emit with a mutant killed: the nhs dimensional export; a security-logs kind stream split by `session_developer` state, materialized at three cutoffs and the tape's end against the source split table | 2 | Claims 17, 23 and 28 on real data |
| Each claim mapped to a test or listed as a gap | every sprint's delivery check | The sprint built what it claims |

## Cut decisions

1. **`StateColumnAsWhereKey` (Claim 10) lands in sprint 2, with `state`.** The doc's cut
   put it in sprint 1 Phase 3. Its message names the `state` form, which sprint 1's tree
   does not have, and between the two merges main would refuse a dimensional
   `prop__state__<L>` key with no other way to select a state. No published config uses
   the key, so nothing breaks either way; the refusal belongs beside the form it points
   to. *Would change:* `state` landing in sprint 1.
2. **Sprint 1 renames first.** The rename is the sprint's widest mechanical migration
   (about 20 test files and every dimensional config). Done first, every later phase
   writes its fixtures and tests in the final spelling, and no phase migrates tests an
   earlier phase just wrote. Lost: the doc's order (grammar first), which would write the
   dimensional value-check tests with `filter:` and migrate them two phases later.
3. **The grammar and the shared value checks are one phase, in steps.** Widening
   `PredicateValue` is atomic with its consumers: mypy strict refuses every consumer that
   treats a value as `str | list[str]`, and the outside-domain notice cannot iterate a
   `not_in`. A grammar phase that kept the old checks green would write consumer code the
   next phase deletes. One phase with a source step, a migrate step and an author step
   keeps each context small and the gate green at the phase end. Lost: the doc's two
   phases.
4. **The published-value check is done.** The doc's sprint 1 Phase 2 opened with
   checking every published predicate value against its emit's domain. Done at planning
   (s1-cut, 2026-12-14, base.json of the 4a284c048 emits, no export): 29 entries in six
   configs, every enum, origin and numeric value inside its declaration; the eight
   `fk.where` entries name `elem__role_name`, which has no declared domain. Predicted
   move from the refusal: none. Recipes run on fixtures in the suite, which the phase
   gate covers.
5. **Sprint 1's compare predicts only the dimensional manifests' echo.** Source's models
   gain nothing until sprint 2 (`state`), so no source manifest moves in sprint 1; the
   doc's cut says so, and the sprint-1 brief's "dimensional and source" applies to
   sprint 2. In each dimensional manifest every table's `source` loses `filter` and
   `value`, and a table that wrote `filter: F` or `value: V` now carries `where: F` or
   `where: {value: V}`.
6. **The compare's baseline is captured at sprint end from the sprint's baseline sha.**
   The kit's committed baseline predates PRs that may have moved output for named
   causes; comparing against it would charge their moves to this sprint. Cost: one
   capture (22 runs, about 6 min) beside the compare. *Would change:* the nightly
   keeping a baseline of main's head.
7. **The recipe `dim-type1-filter-split` becomes `dim-type1-where-split`.** A recipe is
   the primary author-facing doc and its name teaches the word; section 5 named it for
   the field, and the field is now `where`. Its row in `docs/recipes/README.md` and the
   export-config skill change in sprint 1 with it, since they would otherwise point at a
   dead path and teach a refused field the day sprint 1 merges. Canonical architecture
   docs wait for the fold.

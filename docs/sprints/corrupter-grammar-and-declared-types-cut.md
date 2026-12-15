# S4 cut: declared types, corrupter grammar, typo'd references

Design: `docs/architecture/pending/corrupter-grammar-and-declared-types.md` (cited below as
"the doc"), merged as PR #110 after two review rounds. Three sprints, in order; each is
planned only after the one before it is merged. Visible changes go as notes in
`~/.claude/handoffs/s4-design/for-fold/`, one file per sprint, while the doc is open; a fold
after sprint C turns them into canonical docs.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| A | `declared-types` | The structural type-name check and the one cast function behind every producer-declared type; predicate and `value_map` literals on any declared scalar type; every `history` value read through one `TRY_CAST`, at every site, and the `history-value-uncastable` notice; typed carriage out of DuckDB in the writers, the playback seam and `corrupt`; `compare` over the types exports now keep | — | 5.25 h |
| B | `corrupter-grammar` | C8 as the contract states it, the erasure guard gone, the C3 break tested in every mode; the predicate grammar and its load checks in `target.where`; the nine contract rules by name, the interval rule among them, and `defects.json` version 4; nhs's outage over its nine journeys and a recipe | A (both edit the corrupt engine) | 4.25 h |
| C | `typoed-references` | `mistype_reference` and its slipped orphan key; orphan keys on a reference's history values; phantom and sentinel avoidance; the rendering tests in every mode; a recipe, the every-operation tool and the real-emit kit at thirteen operations | A (a typed presentation key needs the carriage), B (the manifest at version 4, the `where` forms the kit exercises) | 5.25 h |

Why this order: the doc's § Sprint cut. C's slipped keys are compared as typed values, which
needs A's carriage. B moves the manifest version once with the full version-4 contract, so C
adds classes only. A and B edit the corrupt engine in separate places, so they run one after
the other, not side by side.

**Estimates** come from measured minutes. S1's three sprints took 4.2 h, 5.5 h and 1 h. Their
15 phases ran 8-90 min from commit to commit, 31 on average, a 4.3-5.2 min gate included; review
fix cycles made the long ones. Their sprint ends took 14-116 min, and the long one was a
peak-memory fix found there. Each sprint's cleanup phase is 15-20%.

| Sprint | Phases (min) | Cleanup | Sprint end | Total |
|---|---|---|---|---|
| A | 40 + 40 + 40 + 45 + 50 | 50 | 50 | 315 |
| B | 30 (C8, guard, C3) + 45 (`where`) + 60 (rules, version 4) + 30 (nhs, recipe) | 40 | 50 | 255 |
| C | 60 (operation, key) + 45 (history values, phantoms) + 45 (modes) + 45 (recipe, tool, kit) | 50 | 75 | 320 |

## Claims

The doc's 38 claims; none is split across sprints.

| Claims | Sprint | Decided by |
|---|---|---|
| 1-12, 14 | A | Fixture tests, each with a mutant killed |
| 13 | A | The published-world compare and its peaks |
| 15-19, 21-25 | B | Fixture tests, each with a mutant killed |
| 20, 26 | B | Fixture tests; the nhs header's counts and the 120 s bound by one real run each |
| 27-37 | C | Fixture tests, each with a mutant killed |
| 38 | C | The real-emit kit on nhs and security-logs |

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| The union gate, every phase: every reader's suites (S1 sprint 2's set, plus `tests/corrupters`, all CLI suites and `tests/qa`) and the phase's own areas, shuffled (never `-p no:randomly`), through `~/.claude/handoffs/control2/gate uv run pytest -n 6` | all | No reader of a shared surface broke, in random order. S1's set took 4.3-5.2 min without the corrupters, which took 2.8 min beside it with compare and datasets; expect about 7 |
| Pre-commit on the touched files; `tests/test_version_literal_hygiene.py` and `tests/test_retired_format13_names.py` for new or renamed tests | every phase | Lint and types hold; no bare format literal and no retired name entered a test |
| Each behaviour change's test on a synthetic fixture emit, with a mutant killed by an assertion (a copy edited, or the file restored and proven by `cmp`) | every phase | The test decides the behaviour |
| Phase review listing each file of the diff it read and each claim's deciding test by file and line. A third fix cycle in a phase stops and reports to control | every phase | The approval read the code |
| CI on the sprint's PR | all | The integration check; no local `make check` |
| The published-world compare (22 runs), captured at the sprint's baseline sha | A | Claim 13: clean exports and their manifests are byte-identical, so no published column has a type Arrow loses; every export peaks under 4 GiB |
| One packaged `corrupt` of security-logs on the baseline and on the sprint tree | A | Claim 14 on real data, and that carriage adds nothing to a run that peaks at 3.2-3.4 GiB today |
| security-logs corrupted with every operation; nhs's packaged `corrupt` | B | Claim 26's 120 s bound with the rules evaluated for every defect, its peak under 4 GiB; Claim 20's counts |
| The real-emit kit on both worlds, its self-test first (7 and 26 min on 2026-12-15's nightly) | C | Claim 38: every declared defect found in every mode or under a named scope limit, nothing on the clean bundles, peaks under 4 GiB |
| Each claim mapped to a test, or listed as a gap | every sprint's delivery check | The sprint built what it claims |

Heavy runs happen only at a sprint's end, once each, through `gate --exclusive` (the two kits
gate each world themselves: run them bare), with the THP setting recorded. The nightly holds
the gate from 02:00 to about 04:30.

## Carried into the later sprints

- **B starts the interval rule** from `~/.claude/handoffs/s4-design/spikes/review2/runend3.py`
  (13 known-answer cases and a killed mutant). The implementation semi-joins `history` to the
  claimed members and series first: the first real run, an unfiltered self-join, ran out of memory.
- **B's cleanup phase** takes the two review findings: the counts in security-logs
  `corrupt.yaml`'s header, and the peak figure in `corrupters.md`.
- **C teaches the real-emit kit** the three new classes, version 4, history-value orphan keys,
  NULL for an unreadable value in a typed column, and 13 of 13 operations with one list-valued
  `where` and one `not_in`, each with a mutant its self-test kills. The nightly runs that
  self-test before its real-emit checks, so the kit changes only when main has the sprint.
- **The kit does not read the manifest's version** (checked at planning), so the nightly between
  B and C is safe from B's move to version 4.

## Cut decisions

1. **The doc's three sprints stand, with its claims as it assigned them.** Nothing found at
   planning moves a claim between sprints.
2. **Sprint A grows by `compare` and one phase** (5.25 h against the doc's 4.5 h). `compare` reads
   forge's DuckDB exports and works on a `UUID` column today only because the export turns it
   into text; keeping the type would make it refuse the dataset. The notice gets its own phase,
   apart from the reads it counts. Reasons: sprint A's spec, decisions 1 and 7.
3. **No compare in B or C.** Neither changes what a clean export writes, and the nightly
   compares main every night. *Would change:* a B or C phase that edits an exporter's source.

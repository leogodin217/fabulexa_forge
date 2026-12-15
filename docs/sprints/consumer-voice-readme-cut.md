# S7 cut: required title, references, consumer-voice README

Design: `docs/architecture/pending/consumer-voice-readme.md` (cited below as "the doc"), merged as
PR #112 after one review round, which is its last. Two sprints, in order; B is planned after A is
merged. Both are **standard tier**: one companion subsystem, no data path and no architecture change.
Visible changes go as notes in `~/.claude/handoffs/s7-design/for-fold/`, one file per sprint, while
the doc is open; a fold after sprint B turns them into canonical docs.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| A | `title-and-references` | The required `title`: its refusals, the README's first line, the manifest's top-level key, `init`, every committed config, through a codemod that can be run again; `columns[].references` as objects in every mode, honest in a range; the reference gate reading the manifest; `manifest_format_version` 7 | author-cli-findings (merged, PR #114) | 3.25 h |
| B | `consumer-readme` | Table shapes, the coverage and delivery lines, the new README, the reworded dictionary and its word guard; the published worlds' overviews and prose; the matrix's README check; the consumer note | A (prints its title and references) | 3.75 h |

Why this order: the doc's § Sprint cut. A puts the title on the README's first line, so the field does
something from the day it is required. Both land before batch C's README check learns to compare
printed results. A may run beside S4 sprint B; its spec names the shared files.

**Estimates** come from measured minutes. author-cli-findings ran four phases, merges and its sprint end
in 2.4 h, about 35 min a phase with `make check` at 5-7 min. A's second phase (three resolvers) and B's
first (a new renderer) are each about two such phases.

| Sprint | Phases (min) | Cleanup | Merge, sprint end | Total |
|---|---|---|---|---|
| A | 40 (title) + 70 (references) + 25 (gate) | 25 | 10 + 25 | 195 |
| B | 90 (renderer, dictionary) + 75 (published worlds) | 25 | 35 | 225 |

## Claims

The doc's 34 claims; none is split across sprints.

| Claims | Sprint | Decided by |
|---|---|---|
| 1-5 | A | Fixture tests; 5 also by the codemod's `--check` |
| 6-12 | A | Fixture tests, one resolver per mode |
| 13, 14 | A | Every entry checked on exported rows: each proposal and export recipe, in full, after each `--next` window and in a range |
| 15, 16 | A | The gate's own tests, on clean and altered datasets |
| 17-33 | B | Fixture tests |
| 34 | B | One export of the 17 published configs under `gate --exclusive` in B's second phase, then the nightly |

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| `PYTEST_ADDOPTS=--maxfail=3 ~/.claude/handoffs/control2/gate make check`, once per phase; after a fix, the failed tests first | both | Lint, types and the whole suite: no reader of a shared type broke, and the clean-identity goldens moved only where the phase predicts |
| Pre-commit on the touched files | both | Lint and types hold per file |
| Phase review that reads every file of the diff and cites each claim's deciding test. Mutants only where it suspects a weak test | both | The approval read the code |
| `tools/codemods/add_export_title.py --check` | A, and after any merge of main while a branch is open | No committed export config lacks a title |
| The nightly kits' selftests, once, on titled copies | A, sprint end | The nightly still runs after the merge (cut decision 2) |
| The 17 published exports, once, under `gate --exclusive` | B, phase 2 | The counts the overviews quote; claim 34 |
| Whole-diff review and delivery check | both, sprint end | The sprint built what it claims, or lists the gap |
| CI on the pull request | both | The integration check |

No compare, no demo runs and no real-emit timing in either sprint: no query is added to an export. The
nightly confirms the predicted moves.

## Carried into sprint B

- `TableReport.upsert_key`, `TableShape`, and `event_log` giving way to the shape: B is their first reader.
- The `fk` text already ships in the doc's wording (author-cli-findings took it). Of the computed columns B rewords
  only `elapsed` and `date_ref`, so the doc's predicted "33 `fk`" and "11 `fk`" rewordings do not happen.
- The consumer note for anyone re-pinning forge. It covers both sprints, so B writes it.
- The four export configs under `docs/qa/merge-gate/configs/` are output of the matrix; they get titles in A
  and are otherwise rewritten when the matrix next runs.

## Cut decisions

1. **The doc's two sprints and its claims stand.** A's estimate is 15 min over the doc's: merging main and
   running the codemod again beside S4 sprint B, and the nightly's kits.
2. **A also readies the nightly's kits.** Three selftest configs outside the repo have no title, and a
   required field would fail them on the first night after the merge. They cannot change earlier, since
   today's main refuses an unknown `title`. The sprint leaves a tested patch; control applies it with the merge.

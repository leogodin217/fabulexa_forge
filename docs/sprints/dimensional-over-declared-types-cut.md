# Doc 2 cut: the dimensional mode over declared record types

Design: `docs/architecture/pending/dimensional-over-declared-types.md` (cited below as
"the doc"). Five sprints, in order; each is accepted and tagged before the next is
planned. Sprint 4 was added after the payoff slice (Decision 25), sprint 5 before the fold (Decision 26). Every sprint's phases are held to `make check` (lint, mypy strict over
`src`, the whole suite with the port ledger in force), run under the shared gate
lock. The payoff slice (plan § 4; the doc's § Payoff slice) follows sprint 3 and is
not a sprint of this cut: control runs it on a composite emit at `d03cd379`.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `dimensional-membership-and-domain` | The spanning dimensional fixture (with the booking-capacity type, so C12's booking clause gets its test); membership grain identity `(record_id, join_index)`; one membership-table locator for grains and edges, with the static member-kind check; the domain notice `predicate-value-outside-domain` on every emitter (dimensional, the source plan, the streaming eager pass); the contract-added columns' presentation tested on the fixture; every dimensional test whose subject the doc does not change rebuilt on the builder | — | 3.5 h |
| 2 | `dimensional-reference-edges` | The reference graph of `(column, kind)` hops with `PathHop` hints, through FK, `lookup`, the slice-only hop check and the windowing reading; FK closure over the destination population for every FK form and surface; the truncated tape's any-kind carriage; the SCD-2 id split and `Scd2TrackedSiblingRefused`; identity siblings read by their sibling's class; the rest of the dimensional tests rebuilt; the `dimensional` ledger area emptied | 1 | 4.5 h |
| 3 | `dimensional-init-and-gates` | `init` rebuilt from the registries; the CLI `init` tests rebuilt; the refs and trace QA gates on format 15 (no sub-type branch, elected surface from `keys`, any-kind history domain from `base.json`); the five QA gates run on a dimensional export of the spanning fixture | 2 | 3 h |
| 4 | `dimensional-init-lifecycle-dims` | `init`'s `dim_<T>` stub proposes none of its type's lifecycle columns and is type-2 exactly when a column it proposes is tracked (Decision 25, a control ruling after the payoff slice found `dim_host` at 756,968 versions for 121 hosts); the `init` tests updated; the five-gate run's `init` emit gains a tracked author property so its type-2 assertion keeps its meaning | 3 | 1 h |
| 5 | `dimensional-scd2-output-boundaries` | A type-2 table's version boundaries are the change instants of the tracked columns it projects, not of every tracked column of its kind (Decision 26, a control ruling: on a security-logs-shaped builder emit `init`'s `dim_host` falls from 63.00 to 3.00 versions per host); a type-2 table projecting no tracked column refused by `Scd2NeedsHistory` (Decision 27); versions merged where a tracked any-kind reference's id portion repeats (Decision 28); the six tests that used a type-2 table of static columns given a projected tracked column | 4 | 2 h |

Why this order: the fixture comes first because every later claim that names "the
spanning fixture" (21, 26, 64, 68) reads it. Membership and the domain notice are
independent of the reference graph, and their tests live in files sprint 1 rebuilds
anyway (`test_grains.py`, `test_validation.py`, `test_selection.py`), so landing them
with the fixture avoids rebuilding those files twice and balances the sprints. The
reference graph, FK closure, the truncated tape and the identity-sibling reads all
meet in one place (an edge from a row to another table's row, at a horizon), so they
land together; splitting them would rewrite `fk.py` and `test_fk.py` twice. `init`
comes last: its candidates are the reference graph's edges and the membership
locator's reference fields, and claim 64 exports its proposal. The QA gates come
with `init` because the gate run on a dimensional export of the fixture, sprint 3's
payoff-readiness proof, needs a config, which `init` proposes.

Sprint 4 is a design change found by the payoff slice, owned by this doc: the
slice ran on `init`'s proposal, so the rule it changed is decided where `init` lives.
Sprint 5 is a design change found by sprint 4's planner and ruled into this doc by
control: the rule that made `init`'s lifecycle-dimension stubs explode also versioned
every author-written type-2 table on columns it does not output.

Estimates are calibrated on Doc 1, whose three sprints took 2.4, 4.2 and 2.9 h
against 8, 8 and 6 h planned.

## Claims

The doc's 76 claims, unrenumbered, with the sprint that decides each. Claims decided
by a gate rather than a test are under § Gates.

| Doc section | Claims | Sprint |
|---|---|---|
| Membership (§ Membership grain identity and order; § Locating membership tables) | 27–32 | S1 |
| Domain notice (§ Domain notice) | 33–40 (40's "no longer registered" is the notices registry, `docs/architecture/notices.md`, changed at the fold; "no longer emitted" is tested) | S1 |
| Contract-added columns (§ Contract-added columns) | 47–51 | S1 |
| C12 booking clause (§ Tests and the port ledger) | 68 | S1 |
| Reference edges (§ Reference edges) | 1–13 | S2 |
| FK closure (§ Foreign keys close over the destination population; § Any-kind references on the truncated tape) | 14–26 | S2 |
| SCD-2 and windowing (§ SCD-2 per-version reads; § Windowing reading) | 41–46 | S2 |
| `init` (§ `init` proposal) | 52–65 | S3; 53 and 57 amended by Decision 25 and decided again by S4 |
| Ledger and no hand-built emits (§ Tests and the port ledger) | 66, 67 | S3 (S1 and S2 each leave their own files compliant; S3 closes both claims) |
| QA gates (§ Affected Subsystems → QA gates) | 69–71 | S3 |
| SCD-2 version boundaries (§ SCD-2 version boundaries) | 72–76 | S5 |

Count: S1 20, S2 32, S3 19, S5 5; S4 re-decides 2 of S3's.

## Ledger entries each sprint takes

| Sprint | `dimensional` area | Other areas |
|---|---|---|
| S1 | `test_date_ref`, `test_election_fk`, `test_export_date_dimension`, `test_export_dimensional`, `test_export_supplements`, `test_grains`, `test_provenance`, `test_rebasing`, `test_scd`, `test_scd2_renderings`, `test_scd2_source_filter`, `test_selection`, `test_validation` (195 ids) | derivations: the seven `build_membership_edge_sql` tests of `test_reference_resolution.py`; cli: the dimensional full-export cases of `test_cli_export.py`; exporters: the three `test_discriminator_*` tests of `test_notices.py` |
| S2 | `test_fk`, `test_lookup`, `test_windowing` (89 ids): the area is empty at S2's end | derivations: the other ten tests of `test_reference_resolution.py`, all twelve of `test_truncated_records.py` |
| S3 | — | cli: every `test_cli_init.py` case but the source and streaming dispatch cases |
| S4 | — | — |
| S5 | — | — (sprint 5's planning probe of the rule ran the dimensional, incremental, QA, playback, derivations, recipe and CLI suites: no ledgered test passes) |

A dimensional-area test whose subject is another mode's is rebuilt like the rest and,
if it still fails for its own mode's reason, moves to that mode's area (the doc's §
Tests and the port ledger). Any other test a sprint makes pass (XPASS strict) is
removed from the ledger by that sprint (the doc's Decision 11).

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| `make check` through `~/.claude/handoffs/control2/gate` (earlier sprints: the shared lock), every phase | 1–5 | Lint and mypy strict over `src` are clean, and every test passes except the ledgered ones, which fail as expected; strictness plus the stale-id check prove the ledger exact in both directions |
| The spanning fixture's own test (`tests/exporters/dimensional/test_spanning_fixture.py`), every phase from the phase that adds it | 1–3 | The fixture every later claim reads stays conformant (all nineteen checks), and C12's booking clause holds on it and fails on its negative variant |
| The spanning config's FK-validity test (claim 21's), every phase from the phase that adds it | 2–3 | Principle #4 for the mode on live input: every non-`NULL` FK value is a key of its destination, filtered dimensions and the any-kind edge included |
| No `discriminator-value-unobserved` in `src/` at S1's end | 1 | The retired code is emitted nowhere (claim 40); absence is decided by a search, not a test |
| No `dimensional:` key in `tests/port_ledger.yaml` at S2's end and after | 2–3 | The doc's "empties the `dimensional` ledger area" (claim 66) |
| `tools/qa/run_gates.sh` on a DuckDB export of the spanning fixture, with `init`'s proposal plus a filtered dimension and an FK into it, all five gates PASS | 3 | The gates the payoff slice runs work on a format-15 dimensional dataset before control points them at a composite emit |
| `tests/qa/test_run_gates.py` (`run_gates.sh` on `init`'s unedited proposal over the gate-run emit), all five gates PASS, and a type-2 table of that export holds more than one version of some record | 4–5 | The rule change keeps the proposal gate-clean, and the scd2 gate is not vacuous: the gate-run emit's `member` type carries a tracked author property, so `dim_member` stays type-2 over a proposed column |
| The SCD-2 tests (`tests/exporters/dimensional/test_scd.py`) on the two builder emits of the doc's Decision 31, every phase | 5 | Claims 72–76 on emits that witness them: the spanning fixture's versions do not move under the rule, so it cannot (the doc's measure) |
| CI on the pushed commit (control) | 1–5 | The "lint + typecheck + test" and Kafka rig jobs are as green as the ledger says |
| Each claim above mapped to a test, or listed as a gap, in the sprint's delivery check | 1–5 | The sprint built what it claims |

## What sprint 3 leaves for the payoff slice

The doc's § Payoff slice needs, and the cut delivers: `validate` on a format-15 emit
(Doc 1); `init` whose active part exports unedited with no base-layer name (S3,
claims 52–65); a filtered dimension whose FKs close (S2, 14–23); the engine-kind fact
joined to a type's dimension through the any-kind `prop__subject` edge (S2, 5);
DuckDB and CSV export identical on a second run, CSV byte for byte and DuckDB by
content (S1 rebuilds the CLI export tests; S3's gate run includes the determinism
gate); the five QA gates on format 15
with `--expected-empty` (S3, 69–71 and the gate run above). The slice's own outputs
(`docs/examples/security-logs/dimensional.yaml` and `expected-empty.yaml`, Decisions
16 and 24) are the slice's, not a sprint's.

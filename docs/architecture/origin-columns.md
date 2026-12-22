# The Origin Columns

Every records row of a bundle carries two columns the contract adds: `origin`,
which entry of the scenario made the row (`listed`, `generated:<name>`,
`arrives:<stream>`, `rate_per:<stream>`, `made_by:<lifecycle>.<state>.<step>`, or
`engine` on an engine kind), and `origin_number`, the row's number within that entry
(from 0, with gaps; NULL on a listed row). This doc owns one rule for them:
**forge's exports leave both out unless the author asks for them.** The bundle
keeps them; the contract does not change (owner, 2026-12-21).

**Source:** [`config/models.py`](../../src/fabulexa_forge/config/models.py)
(`BaseConfig.include_origin`),
[`exporters/base/plan.py`](../../src/fabulexa_forge/exporters/base/plan.py) /
[`renders.py`](../../src/fabulexa_forge/exporters/base/renders.py) (the setting and
the refusal), [`exporters/init_annotations.py`](../../src/fabulexa_forge/exporters/init_annotations.py)
(`ORIGIN_LEFT_OUT`, the one sentence `init` writes). Tests:
[`tests/exporters/base/test_spanning_export.py`](../../tests/exporters/base/test_spanning_export.py),
[`tests/exporters/base/test_plan.py`](../../tests/exporters/base/test_plan.py),
[`tests/exporters/test_init_origin.py`](../../tests/exporters/test_init_origin.py),
the recipe [`base/base-include-origin`](../../examples/recipes/base/base-include-origin/config.yaml),
and guard rule R9 of
[`tests/recipes/test_example_configs.py`](../../tests/recipes/test_example_configs.py).

## Why they are left out

They show how the simulation made the data, which no company's database records,
and where a scenario plants a cause they name it: in Cascade, `rate_per:grinder_faults`
marks exactly the eleven support cases a learner should trace to the bad burrs. An
export is what a learner opens, so it carries them only when its author decided the
reader may know. The two counters some worlds published from `origin_number` (a
rider's trip number, a company's seat number) are not lost: a learner computes them
with `ROW_NUMBER()`.

## The rule, per surface

| Surface | Default | To ship them |
|---|---|---|
| `mode: base` | neither column | `base: {include_origin: true}` puts both back on every table, right after `deactivated_at`, under these names; `rename` and `descriptions` then address them by these names. Without the setting a `rename`, `descriptions` or `render` key naming either is refused (`BaseOriginNotIncluded`), naming the setting |
| `mode: source` | neither (outside the default set, [`source.md`](source.md)) | name them in the table's `columns` |
| `mode: dimensional` | neither ([`dimensional.md`](dimensional.md)) | a column `from: origin` / `from: origin_number` |
| streaming | never ([`streaming.md`](streaming.md) § Rationale) | no way: a stream's payload is properties |
| `init` | never an active line | on a type with more than one origin entry, dimensional writes `origin` and `origin_number` as commented column entries and source a commented `columns:` line naming them with the default projection; each under the sentence *origin and origin_number say which step of the simulation made the row; they are left out because they can give away planted causes*. Uncommented, they load and work. A type with one entry gets no line: its `origin` is one value on every row. Streaming and base have no line (base has no `init`) |

Everything that reads an export follows it: the generated README and manifest, the
dictionary, the QA gates, `compare`, incremental windows and tier-2 playback (a shaped
config's tables).

## What stays

- **The bundle.** A dataset pack ships the published bundle beside the configs, so
  whoever opens `run.duckdb` reads `origin`. Known and accepted (owner, 2026-12-21).
- **Selecting rows by origin.** `where: {origin: …}` in every mode reads the column and
  shows none: security-logs splits its hosts into `managed_hosts` and `fleet_hosts` so.
- **Tier-1 playback.** `open_playback` is a player's raw view of the bundle, not an
  export: its `identity` surfaces include both columns by default
  ([`playback.md`](playback.md) § tier 1).
- **Corrupters.** They write bundles, not exports, and keep both columns as the contract
  has them.

## Who turns it on

An author turns it on only for a teacher's file: an answer key read beside the
learner's extract, a grader that needs to know which rows a planted cause made. No
published world's config ships either column under any name (guard rule R9); a
recipe that teaches the columns turns them on.

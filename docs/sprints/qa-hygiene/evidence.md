# Evidence: qa-hygiene

## Phase 1: the three pages on their real exports

Data: the dimensional and source exports of the three worlds, and the dimensional export of the corrupted emit of retail and
ride-sharing-marketplace, from the 4a284c048 bundles, in `~/.cache/qa-hygiene/data` (`$D`). Run from the worktree root, one command per world.

```bash
uv run python tools/qa/readme_sql.py --export dimensional.yaml=$D/ride-sharing-dimensional.duckdb \
    --export source.yaml=$D/ride-sharing-source.duckdb --readme docs/examples/ride-sharing/README.md
uv run python tools/qa/readme_sql.py --export dimensional.yaml=$D/retail-dimensional.duckdb \
    --export source.yaml=$D/retail-source.duckdb --corrupted dimensional.yaml=$D/retail-corrupted-dimensional.duckdb \
    --readme docs/examples/retail/README.md
uv run python tools/qa/readme_sql.py --export dimensional.yaml=$D/ride-sharing-marketplace-dimensional.duckdb \
    --export source.yaml=$D/ride-sharing-marketplace-source.duckdb \
    --corrupted dimensional.yaml=$D/ride-sharing-marketplace-corrupted-dimensional.duckdb \
    --readme docs/examples/ride-sharing-marketplace/README.md
```

| World | Exit | Summary line |
|---|---:|---|
| ride-sharing | 0 | 0 finding(s): 8 block(s) run, 1 expecting no rows, 7 printed result(s) compared, 0 block(s) with neither, 17 token(s) checked, 0 skipped (dataset not given) |
| retail | 0 | 0 finding(s): 4 block(s) run, 0 expecting no rows, 6 printed result(s) compared, 0 block(s) with neither, 14 token(s) checked, 0 skipped (dataset not given) |
| ride-sharing-marketplace | 0 | 0 finding(s): 10 block(s) run, 0 expecting no rows, 12 printed result(s) compared, 0 block(s) with neither, 21 token(s) checked, 0 skipped (dataset not given) |

25 results compared (21 clean, 4 corrupted), 0 findings, 0 blocks with neither.

**Negative.** The same commands on a copy of a page with one digit changed, each exit 1 with 1 finding:

| Copy of | Changed | Finding |
|---|---|---|
| retail, the corrupted result | 123,812 to 123,813 | `:166: row 1, action_rows: prints 123,813, the query returns 123812` |
| marketplace, requests by hour | 92.0 to 92.1 at 14:00 | `:119: row 15, match_pct: prints 92.1, the query returns 92.0` |

## Corrected beyond the three known results

| Where | Said | The data |
|---|---|---|
| `docs/examples/retail/corrupt.yaml` header | the eight doubled comparisons show as two rows per side in `fact_product_comparison` | one row per side: 7,882 rows, as on the clean export |
| marketplace README, requests by hour | 94 to 96% matched at 17:00 to 20:00 | 94.3 to 95.2, now "94 to 95%" |

## Findings

| Finding | Size | Proposed |
|---|---|---|
| Three queries in `docs/examples/nhs/README-overlay.md` (lines 82, 161 and 348) neither expect no rows nor print a result. The plan counted none. The overlay is part of a generated README, which this sprint does not move, so the guard's rule reads each world's `README.md` only | small | decide whether overlays follow the rule, with the nhs export at hand |
| `.claude/skills/corrupt-config/SKILL.md` still says a dimensional fact can show a doubled record more than twice, because each join multiplies it | small | correct it; outside this phase's files |

## Phase 2: no published README moves

`contained` applied to every string of the nine cached bundles' `base.json`, every example config, and every example page whole and by section:
13,882 texts, 30 with a code fence, 0 changed. The planning check against a CommonMark parser, repeated on the built code: of 542,904 generated
texts, 332,005 broke the README as they were, none after.

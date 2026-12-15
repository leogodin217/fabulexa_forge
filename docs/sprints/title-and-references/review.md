# Sprint review: title-and-references

Standard tier. Whole diff against main 18c62e16: 61 files read in full; 179 files proven byte for byte the output of
`tools/codemods/add_export_title.py` and read as one change. Verdict: APPROVED after one fix cycle.

## Findings

| Finding | Size | Decision |
|---|---|---|
| Phase 1: `test_mode_cdc_config_rejected` had come to refuse for the missing title, not the mode | small | fixed, 5a7710f |
| Phase 3: four descriptions of the refs gate were stale (`docs/PROCESS.md` twice, the export skill, `domain-reading.md`) | small | fixed, ee82a73f |
| Phase 3: an entry naming a column the dataset lacks passed the gate under `partial` | small | fixed, ee82a73f |
| Phase 3: a manifest without `tables` crashed the gate, exit 1 | small | fixed, ee82a73f: exit 3 |
| Sprint end: no test reached the `upsert` leg of `mark_range_partials` (claim 14) | small | fixed here: one range export covers both legs, a mutant killed for each |
| Sprint end: a private copy of `prop__`; the codemod did not escape quotes; no `where` list or `not_in` in the change-log tests; the streaming `# Scenario:` line untested | small | fixed here |
| A legal emit may hold a reference to a record created later; an early `--next` window then holds an orphan under an entry not marked `partial` | small | no code change; one sentence for the fold |
| The real-emit kit's selftest has failed one sub-check since PR #114, which changed what `init` proposes | small | outside the repo: a tested patch, left to control |

From planning: both string readers of `references` fixed in Phase 2, each with a test. The 260 count goes to the fold.

## Claims to deciding tests

| Claim | Test |
|---|---|
| 1 | `tests/config/test_loader.py` :102, :120, :128; `tests/config/test_models.py` :1852 |
| 2 | `tests/exporters/companion/test_manifest.py` :198 |
| 3 | `tests/incremental/test_companion_artifacts.py` :354; `tests/incremental/test_fingerprint.py` :157 |
| 4 | `tests/test_cli_init.py` :537; `tests/exporters/dimensional/test_init.py` :1363; `tests/exporters/source/test_init.py` :536 |
| 5 | `tests/recipes/test_example_configs.py`; `add_export_title.py --check` exits 0 on this tree (no committed test: spec decision 8) |
| 6 | `tests/exporters/source/test_references.py` :118, :187 |
| 7 | the same file :213, :229 |
| 8 | the same file :382, :399, :431 |
| 9 | the same file :464, :489 |
| 10 | the same file :504 |
| 11 | `tests/exporters/base/test_references.py` :76, :144, :163, :202, :218 |
| 12 | `tests/exporters/dimensional/test_references.py` :128, :179, :208, :225, :237 |
| 13 | `tests/exporters/test_references_on_rows.py` :353, :364; a planted wrong target :474, :484 |
| 14 | the same file :670, :689 |
| 15 | `tests/qa/test_refs_resolve.py` :221, :234, :260, :341, :364, :427, :497 |
| 16 | the same file :56, :69, :85, :107 (unedited), :506 |

The calendar's range guard: `tests/exporters/test_date_dimension.py` :366. The calendar key's description:
`tests/exporters/companion/test_date_dimension.py`, `test_date_ref_column_keeps_its_description_beside_an_fk`.

## Predicted moves

Both clean-identity goldens moved in the ten predicted cases only. The published worlds' moves (260 entries) are for the
nightly: no real emit ran in this sprint.

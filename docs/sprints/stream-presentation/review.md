# Sprint Review: stream-presentation

**Date:** 2026-12-04
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** fb7d13e..HEAD (49354be, 0b71839, ad38cdc, f95a440), 35 files.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No TODO/Future/print/inert renames in the src diff. `is_where_key`, `where_gate_column`, `kind_any_kind_references`, `_translate_any_kind_references` all have production callers (source/plan.py, streaming/selection.py, engine.py). `routing.membership_reference_fields` deleted, no stragglers. |
| 2. Consistency / DRY | observations | 3 | Duplicated origin/origin_number set; init keeps a local `_PROP_PREFIX`; init's elem__/member__ prefix parsing resembles derivations/membership_events. |
| 3. Test names | clean | 0 | Read test_any_kind_pair, test_selection, test_membership_locator, test_engine_written_columns bodies against names and docstrings; each asserts what it claims (messages matched, exact lists compared). |
| 4. Test value | observations | 2 | `spanning` fixture copied into four test modules; two element-field refusal tests overlap. Parametrization is used correctly elsewhere; no `len(x) > 0`; `is not None` asserts are type narrowing before exact-value asserts. |
| 5. Coverage | clean | 0 | 2526 passed, 163 xfailed (ledgered playback/other areas, none streaming). Sprint-touched src files 97-100%; no new src files. |
| 6. Type-ignore density | clean | 0 | Zero `type: ignore` added in the sprint diff. |
| 7. Spec <-> codebase | observations | 1 | Contracts match in both directions; one disagreement with a recorded implementer decision (below). |
| 8. Workspace | clean | 0 | `git status --porcelain` empty. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files`: all 8 hooks Passed (whitespace, eof, yaml, toml, ruff, ruff format, mypy strict, understand bundles). |
| 10. Demos | clean | 0 | All four demos exit 0 twice with byte-identical stdout (diffed under the scratchpad). |

Config boundary: no defaulted author values found. `init` proposes (placeholder `<name this stream>` refused at load, empty `source` keys refused at load) and export-time code assumes nothing; `where` keys are refused by `StreamWhereColumnUnresolved` rather than guessed; absent membership collection raises `ExportError`. Reader-first: streaming locates tables through `Sidecar.membership_table` and the reader's `membership_reference_fields`; no composed table name remains.

## Findings

### Gate 2: Consistency / DRY

- **finding 1** (observation): `_CREATION_SET_COLUMNS = frozenset({"origin", "origin_number"})` at src/fabulexa_forge/exporters/selection_spine.py:49 repeats `_OPT_IN_IDENTITY_COLUMNS` at src/fabulexa_forge/exporters/source/plan.py:158 (same two members). Phase 2 note decided "spine keeps its own set; does not import source". DISAGREEMENT: the direction of the import is the point; source already imports the spine, so plan.py could take the spine's set (or the spine could expose it) and leave one copy of a rule Decision 2 exists to make single. plan.py:632 uses its copy for column selection, a different use, which is why it survived. Also a 2-element frozenset used at two sites (selection_spine.py:95, :114).
- **finding 2** (observation): src/fabulexa_forge/exporters/streaming/init.py:62 keeps a local `_PROP_PREFIX = "prop__"` while this sprint's engine.py, presentation.py and routing.py import `PROP_PREFIX` from `reader.records_columns`. The sprint touched init.py wholesale and left the divergence (the local copy pattern is pre-existing across exporters/base, source, reader/slice_only).
- **finding 3** (observation): src/fabulexa_forge/exporters/streaming/init.py:204-223 `_membership_fields` parses `elem__` / `member__<f>__kind` prefixes by hand; src/fabulexa_forge/derivations/membership_events.py:110-117 does the same walk with a different return shape. Not identical (below the 30% bar), recorded as a candidate for one reader-side element-field helper.

### Gate 4: Test value

- **finding 4** (observation): the identical module-scoped `spanning` fixture (`mktemp("spanning")` + `write_spanning(dest, None)`) is defined in four new/changed modules: tests/exporters/streaming/test_any_kind_pair.py:71, test_engine_written_columns.py:31, test_membership_locator.py:69, test_selection.py:708. There is no conftest.py in tests/exporters/streaming; one conftest fixture removes three copies.
- **finding 5** (observation): tests/exporters/streaming/test_selection.py:379 (`test_membership_element_field_unresolvable`, keys `shift`/`elem__shift`) and :821 (`test_element_field_key_unresolved_on_membership_stream`, keys `claim`/`elem__claim`/`holder`) assert the same refusal shape on two fixtures; fold into one parametrization if the gizmo fixture's coverage is not needed separately. Also tests/exporters/streaming/test_any_kind_pair.py (`test_decision_jsonl_after_publishes_subject_then_subject_kind`) ends with a key-set assertion already implied by the preceding list equality.

### Gate 7: Spec <-> codebase

- **finding 6** (observation): 7b: every contract signature and docstring in the spec exists as written (`is_where_key`, `where_gate_column`, `resolve_stream_selection`, `resolve_stream_output_columns`, `kind_any_kind_references`, `_validate_membership_stream`, `generate_stream_init_config`); success criteria verified: ledger `streaming:` key gone (git grep empty), goldens untouched (diff over golden dirs empty), `_golden_scenarios.py` differs only in `where:` lines. 7c: the spec's Decision 2 moved the rule to the spine without listing source's `_OPT_IN_IDENTITY_COLUMNS` for removal, which caused finding 1 (spec-time miss: the audit caught what the spec did not). Recorded decisions otherwise accepted: Decision 4 (verbatim unknown kind, covered by test_unknown_subject_kind_publishes_verbatim), Decision 5 (skeleton, three tests), phase-3 separate any-kind translator (reasonable: membership path has no known-kinds guard), phase-4 "3 formerly ledgered test names kept".

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 6 observations recorded (findings 1-6). Mergeable.

## Decisions on the observations (orchestrator, per RULES § Findings)

| Finding | Decision | Done |
|---|---|---|
| Gate 2 #1 + Gate 7 (duplicated origin/origin_number set; spec-time miss) | This sprint. The reviewer's disagreement holds: source already imports the spine, so one public `CREATION_SET_COLUMNS` in `selection_spine` serves both. | review cleanup commit |
| Gate 2 #2 (`init.py` local `_PROP_PREFIX`) | This sprint. | review cleanup commit |
| Gate 2 #3 (`init.py` membership-field walk resembles `derivations/membership_events`) | Will not fix: sharing it means changing the fold builders, which the spec holds unchanged. | — |
| Gate 4 #1 (`spanning` fixture in four modules) | This sprint: one module-scoped fixture in `tests/exporters/streaming/conftest.py`. | review cleanup commit |
| Gate 4 #2 (overlapping refusal asserts) | Will not fix: nit. | — |

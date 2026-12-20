# forge-prep

Plan finish, forge's C2 list: two items that do not wait for composite's freeze, done now
so the re-vendor is shorter. Standard tier. Branch `forge-prep` from main 77dff61a.
Brief: control, 2026-12-20; item 1's shape ruled by control the same day (option 1).

## Phase 1: an operation's two milestone rows, told apart (config only)

**Cause.** Finding `nhs-records-two-surgery-performed-rows-per-operation-at-the-same-instant`.
In nhs's `fact_surgical_pathway` an operation is two `surgery_performed` rows and a pre-op
assessment two `pre_op_assessment` rows, alike in every column but `event_id`. A learner
sees an exact duplicate. The emit already tells them apart by what each decision binds
(read on the nightly's nhs emit, 2026-12-20):

| milestone | binds | decisions |
|---|---|---|
| `surgery_performed` | `surgery_theatre` | 1,486 |
| `surgery_performed` | `surgery_procedure` | 1,486 |
| `pre_op_assessment` | `surgery_procedure` (the procedure pick) | 1,885 |
| `pre_op_assessment` | nothing (the assessment itself) | 1,885 |

**Change.** In `docs/examples/nhs/dimensional.yaml`, `fact_surgical_pathway` gains two
columns, after `milestone`:

- `theatre_id`: `fk: {to: dim_theatre, via: membership, property: bindings, where: {elem__role_name: surgery_theatre}, member_field: bound}`
- `procedure_id`: `fk: {to: dim_procedure, via: membership, property: bindings, where: {elem__role_name: surgery_procedure}, member_field: bound}`

Each is a left join, so a decision without that binding reads NULL and keeps its row. The
filled key says which record a row is: an operation's theatre row has `theatre_id`, its
procedure row `procedure_id`; a pre-op assessment's procedure pick has `procedure_id`, the
assessment itself neither. `surgeon_assigned` and `recovery_started` rows have neither.
Each column gets a `description` saying so. The table's `description` and the config's
header notes (the table list and the "Care facts" paragraph) say the two keys exist.

`README-overlay.md`: the traps "An operation is two milestone rows" and "Procedures bind
twice" keep their lessons (count distinct `(patient_id, episode_number)` for operations;
filter the milestone for income) and say how to tell the rows apart by the filled key.
Item 10 (casemix income) uses the direct join `fact_surgical_pathway.procedure_id` →
`dim_procedure` where it is simpler than going through `fact_procedure`. Every number the
overlay prints stays true on the emit (checked by `tools/qa/readme_sql.py`, below).

Composite changes nothing. No code changes: the grammar already has records-grain
membership foreign keys (`docs/architecture/dimensional.md` § Foreign keys).

**Tests.** No new test: the change is a config, and the grammar it uses is tested. Proof
is the one real run (Sprint end): the export succeeds, readme_sql passes on the overlay
and the companion README, the query in the report shows the counts, and a diff against
the nightly's export shows only the predicted moves.

**Predicted moves.** Only nhs's dimensional export: `fact_surgical_pathway` gains two
columns (10,112 rows, same rows, 6 → 8 columns) and the companion
`dimensional-readme.md` / `dimensional-manifest.json` describe them. Every other table of
every nhs export, and every other world, byte-identical. nhs's source, base and stream
configs do not carry the fact (source keeps decisions and bindings as their own tables).
No test golden moves: no test reads nhs's dimensional config against data.

## Phase 2: the fixture builder refuses engine kinds the contract does not list

**Cause.** Finding
`test-fixtures-use-about-15-engine-kind-names-the-contract-does-not-list-and-nothing-refuses-them`.
Test fixtures declare engine kinds (`engine__team`, `engine__audit`, `engine__probe`, …)
that the contract's closed list (`contract/base-format.md` § Engine kinds: "The engine
kinds an emit can carry are …", ten names) does not contain, and nothing refuses them.

**Change.**
- `tests/_support/sidecar_builder.py` refuses, where an engine kind is declared, a name not
  on the closed list, with a `ValueError` naming the kind and the list. The list is read
  from the vendored `contract/base-format.md` sentence, so a re-vendor updates it; if the
  sentence is not found the builder fails loudly (not an empty list).
- Every fixture using an unlisted name is renamed to a listed kind whose meaning fits
  (or the nearest), its tests' expectations renamed with it. Found by a scan of `tests/`
  (2026-12-20): `engine__audit`, `engine__probe`, `engine__team`, `engine__zone`,
  `engine__roster`, `engine__slot`, `engine__visit`, `engine__trip`, `engine__desk`,
  `engine__a`, `engine__b`, `engine__note`, `engine__link`, `engine__ward`,
  `engine__ledger`, `engine__hop`, `engine__gizmo`, `engine__ticket`, in about 25 files.
  A name used deliberately to test a refusal of an unlisted kind stays, if any.
- A fixture whose renamed kind collides with a kind of the same fixture, or whose
  derived output names (`fact_<x>`, columns) change, renames those too; expectations
  change only by the rename.

**Tests.** `tests/_support/` gets a test (in the existing test file for the builder, or
beside it) that an unlisted engine kind is refused with its name in the message, that
every listed kind is accepted, and that the list read from the contract has exactly the
ten names. Standard tier: a mutant only where the reviewer suspects a weak test.

**Predicted moves.** None outside `tests/`. No export, golden or emitted row of a real
world moves; test expectations change only by the rename.

## Phase 3: cleanup

The small findings of the phases' reviews and the whole-diff review, in touched code,
time-boxed at 20 minutes. Skipped (recorded so) if there are none. No rows move.

## Gates

Every phase: `PYTEST_ADDOPTS=--maxfail=3 ~/.claude/handoffs/control2/gate make check`
(12 workers). After a fix: the failed tests first (`uv run pytest --lf -q`), then the gate
once. Pre-commit by implementer and reviewer.

## Sprint end

- One real nhs export, under `~/.claude/handoffs/control2/gate --exclusive`, never from
  01:20 until the nightly ends: the dimensional config on the nightly's emit
  (`~/.cache/forge-control/emits/4a284c048/nhs/bundle`, base format 19), CSV, to
  `~/.cache/forge-prep/nhs-dimensional/`; then `tools/qa/readme_sql.py` on the overlay
  and on the written companion README; then a diff against the nightly's
  `x-clean/dimensional` of 2026-12-19 (only the predicted files move).
- The whole-diff review. Forge's CI on the pull request (control opens it) is the
  integration check; no local full suite repeats it.
- Not regenerated: `docs/qa/merge-gate/` (matrix and profiles record a dated merge-gate
  run of every world; its nhs dimensional profile will read 8 columns for
  `fact_surgical_pathway` when the merge gate next runs).

## Allowed moves

```toml
# Allowed moves for sprint forge-prep (plan finish, forge C2 prep).
sprint = "forge-prep"
repo = "forge"
plan = "plan-finish"

# Phase 1: nhs fact_surgical_pathway gains theatre_id and procedure_id (membership fks by role).
# Same 10,112 rows; two columns added. Every nhs export of the dimensional config: clean,
# and the corrupted extracts (every-op, packed) the nightly exports through it.
[[move]]
cause = "phase 1: fact_surgical_pathway theatre_id / procedure_id (nhs dimensional only)"
paths = [
  "forge-real-emit-nhs/x-clean/dimensional/fact_surgical_pathway.csv",
  "forge-real-emit-nhs/x-every/dimensional/fact_surgical_pathway.csv",
  "forge-real-emit-nhs/x-packed/dimensional/fact_surgical_pathway.csv",
  "forge-real-emit-nhs/x-*/dimensional/dimensional-readme.md",
  "forge-real-emit-nhs/x-*/dimensional/dimensional-manifest.json",
  "merge-gate/nhs/dimensional/*",
]
# Not allowed: any other table of any nhs export, any other world, any source, base or
# stream export. Phase 2 moves nothing outside tests/.
```

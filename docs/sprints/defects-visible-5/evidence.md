# defects-visible-5 evidence: claim → test → mutant

Each phase rewrites its own section as it goes (written during the phase, not after).
One row per claim part: the deciding test as `file:line` (the line of the `def`,
checked against the file at commit time), the mutant (what it restores or breaks,
where), and the assertion that failed under it. A mutant is run on a copy, restored,
and the restore proved with `cmp`. An equivalent mutant is named as such with its
reason. **Every phase end runs the name-and-def citation check over every row of this
file, earlier phases' included**, and records its result in the phase section.

Claims: the doc's numbering (`docs/architecture/pending/defects-visible-in-every-mode.md`
§ Claims); "V…" rows are the scheduled vault findings (spec § Sprint decisions 5, 8).

## Phase 1: Tape's-end snapshots and tier-1 reconciliation

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Re-based or flipped tests (file::test → reason: doc rule or sprint decision 11):

Citation check over every row:

Phase-end compare (match / wall and peak vs 067f16e):

## Phase 2: Streaming reconciliation

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Re-based or flipped tests:

Citation check over every row:

Phase-end compare (match / wall and peak vs 067f16e):

## Phase 3: Closing versions in SCD-2

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Re-based or flipped tests:

Citation check over every row:

Phase-end compare (match / wall and peak vs 067f16e):

## Sprint end

Decision 12's peaks (start: logs/end-f61c5eb.txt, sprint decision 9; end tree; security-logs
dimensional also vs base-9bf4ee2; median of three each; THP; drip runs `timeout 600`):

| World / export | Start median | End median | Change | Trigger |
|---|---|---|---|---|

Peak kit self-test and its killed mutant:

Real-emit kit self-tests (each checker: command, synthetic result, mutant, KILLED):

Claim 2 (S5) on the published worlds (reconcile_count.py, nine worlds, zero rows):

Published-world compare on the final tree:

Citation check over every row:

Vault findings resolved (slug → commit):

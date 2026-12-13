# defects-visible-4 evidence: claim → test → mutant

Each phase rewrites its own section as it goes (written during the phase, not after).
One row per claim part: the deciding test as `file:line` (the line of the `def`,
checked against the file at commit time), the mutant (what it restores or breaks,
where), and the assertion that failed under it. A mutant is run on a copy, restored,
and the restore proved with `cmp`. An equivalent mutant is named as such with its
reason. A sprint-end edit to a test file re-runs the citation check over every row.

Claims: the doc's numbering (`docs/architecture/pending/defects-visible-in-every-mode.md`
§ Claims); "V…" rows are the scheduled vault findings (spec § Sprint decisions 8, 9,
12 and the coverage items).

## Phase 1: The ranked carry and the two folds

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Phase-end compare (match / wall vs a0af07f / peak):

## Phase 2: Event outputs: source log, streaming, tier-1 playback

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Phase-end compare (match / wall vs a0af07f / peak):

## Phase 3: Versions in dimensional

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Phase-end compare (match / wall vs a0af07f / peak):

## Sprint end

Decision 12's peaks (start b683357, end tree; security-logs dimensional also 9bf4ee2;
median of three each, THP):

| World / export | Start median | End median | Change | Trigger |
|---|---|---|---|---|

Kit self-test and its killed mutant:

Published-world compare on the final tree:

Vault findings resolved (slug → commit):

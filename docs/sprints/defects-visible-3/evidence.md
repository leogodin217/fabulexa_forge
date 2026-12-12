# defects-visible-3 evidence: claim → test → mutant

Each phase rewrites its own section as it goes (sprint lesson: written during the
phase, not after). One row per claim part: the deciding test as `file:line` (the line
of the `def`, checked against the file at commit time), the mutant (what it restores
or breaks, where), and the assertion that failed under it. A mutant is run on a copy,
restored, and the restore proved with `cmp`. An equivalent mutant is named as such with
its reason.

Claims: the doc's numbering (`docs/architecture/pending/defects-visible-in-every-mode.md`
§ Claims); "O…" rows are the scheduled vault findings' items.

## Phase 1: Orphan-key plumbing and the scheduled corrupter items

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Phase 2: The shared edge render, in base

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Phase 3: The elected-key guard as a notice; streaming's identity

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Phase 4: Source

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Phase 5: Dimensional and the truncated presenter

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

## Sprint end

Gates (command, tree, result, minutes), the published-world compare (runs, exits,
peak max, THP), and each scheduled vault finding with its resolving commit.

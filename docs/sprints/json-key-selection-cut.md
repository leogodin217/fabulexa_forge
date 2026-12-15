# Cut: JSON key selection (S6)

Design: [`json-key-selection.md`](../architecture/pending/json-key-selection.md), 19 claims. One sprint,
`json-key-selection`, five phases. It also carries two CSV fixes that need no design (phase 4).

**Tier: standard.** One election gains a part, one shared query gains a parameter. No layer, reader contract or
storage changes. The plan predicts one performance risk, so the sprint end measures it once (below).

**Base:** forge main after `title-and-references` merges; its required `title` is in every config these phases edit.

## Phases

| # | Phase: cause and purpose | Claims | Min |
|---|---|---|---|
| 1 | **What the column shows.** `json_keys` replaces `json_precision` in the models and at every place it attaches (source, base, stream, dimensional, the log's `changes`); the batched function; error text; parse and plan rules. The twin-emit fixture starts here, on constant columns | 1, 2, 9–12, 15, 16, 18 | 65 |
| 2 | **A hidden change is not a change.** `kept_keys` in the fold and the end-of-data check; the log's diff; the type-2 merge; the twin emit on tracked columns, clean and marked, full and windowed | 3–8, 17 | 55 |
| 3 | **What the author and the reader are told.** The unseen-key notice; the column description; security-logs' source and stream, their headers, READMEs and the hunt handout's question on volume; one recipe for `keep` | 13, 14, 19 | 50 |
| 4 | **CSV cells in one documented notation** (below) | F1–F3 | 30 |
| 5 | **Cleanup**, time-boxed: the small findings below and the phase reviews' | | 40 |
| | Merge main; whole-diff review; delivery check; the one measurement | | 30 |

**Total 270 min (4.5 h).** Measured: author-cli-findings ran four phases and its end in 2.4 h, corrupter-grammar in
3 h, so 36 to 45 min a phase all in. Phases 1 to 3 are heavier than that average: phase 1 respells about 20 test files,
phase 2 is the twin fixture. Phase 4 is short and stays apart because its cause is unrelated. Hand off to a fresh session
after phase 3.

Each phase gates once on `make check`. At the sprint end, security-logs' source export runs once under
`gate --exclusive` for wall time and peak memory: expect about 4 s against 1.5 s without the column, and under
1 GB. The spike's row-at-a-time version took 180 s.

## Phase 4: CSV text

`writers/csv.py` writes what Python prints for any type without a pinned form.

- **F1. A nested cell (list, struct, map) is DuckDB's text of it, in the session zone.**
  `[datetime.datetime(2024, 7, 5, …)]` becomes `['2024-07-05 08:00:00-04']`. A timestamp inside takes DuckDB's form,
  not the pinned form of a top-level column: the whole cell is then one notation, which DuckDB casts back to
  the declared type (checked for lists, structs and a nested BLOB).
- **F2. A top-level `BLOB` is lowercase hex,** as `compare` already reads it. Today it is `b'\xab'`, so a forge CSV
  holding one cannot compare equal to its own DuckDB export.
- **F3. Every other CSV is byte-identical.** No published table has a nested or BLOB column.

F1 closes the finding `a-csv-export-writes-a-list-or-struct-column-in-python-s-notation-…`.

## Findings taken in phase 5

| Finding | Size |
|---|---|
| `label_free.py` misses a token inside the event log's `changes` when the property is itself JSON: the quotes there are escaped (`\"moving\"`) and it looks for `"moving"`. Shown on a synthetic export: 3 leaking cells, exit 0. No published export is affected. The check must see it before anyone relies on it for a log | small |
| An error raised in a Python function reaches the author with DuckDB's `At: <local path>(line)` trace attached | small |

## Predicted moves (nightly)

- security-logs source: `security_events` gains `details` (340,209 `{}`, 98,290 with `bytes_transferred`); its README
  and manifest follow. No row count moves.
- security-logs stream: each `security_events` after-image gains `details`. No event count or `seq` moves.
- Nothing else.

## Shared files

`consumer-readme` (S7 sprint B) also edits the companion dictionary and security-logs' `README-hunt.md`. The hunks are
separate; whoever merges second takes both.

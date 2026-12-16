# Sprint: qa-hygiene (batch C, first part)

## Purpose

A number printed under a query in a world's README is compared with what the query returns, so the data QA and the release can rely on those
numbers. Two smaller gaps close with it: a description that leaves a code fence open no longer hides the rest of an export's README, and the
committed merge-gate report shows today's gates.

**Findings** (vault, `findings/`): the README SQL check that never compares results (medium), the unclosed code fence (medium), the stale
merge-gate report (small). **The fourth finding of the batch, unchecked test emits, does not fit this sprint.** It is planned in full as
`docs/sprints/conformance-sweep/`: 310 min beside this sprint's 215. The two share no file and can be built side by side.
**Tier: standard** (policy.md, 2026-12-15).

## Scope

**Capabilities touched:**
- QA gates: `readme_sql.py` compares printed results, clean and corrupted; the matrix runs both; the example guard refuses a query without one
- examples: 25 results on three world pages become tables; three wrong ones are corrected
- companion README: a description with an open code fence is contained

**Not included:**
- Numbers in prose. The check reads results printed under a query. About 320 numbers on the world pages stand in sentences, 170 of them in nhs;
  nhs, saas-billing and security-logs print no query result at all. See § Findings at planning.
- `docs/architecture/` and `docs/CAPABILITIES.md` (the fold). Notes go to `~/.claude/handoffs/qa-hygiene/for-fold.md`.

## Step 0: merge main (5 min)

`git merge origin/main`, then `uv sync --all-extras`. `ff-world-readmes` must be in it before Phase 1's second step. If it is not, do Phase 2 first.

## Files shared with the sessions beside this one

| File | The other session | This sprint | Who adapts |
|---|---|---|---|
| `tests/qa/test_merge_gate.py` | S4 C: the coverage count, 12 to 13 | README-cell tests at the end of the file (Phase 1) | whoever merges second; the edits are far apart |
| `docs/examples/{retail,ride-sharing-marketplace}/README.md` | ff-world-readmes: prose | results and three passages (Phase 1) | this sprint: it starts from the merged pages |
| `docs/PROCESS.md` | the S7 fold (merged, in the baseline) | the paragraph on the README check (Phase 1) | nobody |
| `docs/qa/merge-gate/` | S4 C leaves it alone; its thirteenth operation changes every generated corrupt config | re-rendered at the sprint end | this sprint: the run needs S4 C merged |

S4 C also edits `tools/every_operation.py`, `tests/qa/test_every_operation.py`, `reader/conformance.py`, `corrupters/` and
`docs/examples/security-logs/corrupt.yaml`. This sprint edits none of them. Only the matrix run waits for S4 C.

## Breaking Changes

- `readme_sql.py`: `--export` may be left out when `--corrupted` is given; the summary line has new counts. Every command in use today still works.
- `check_readme` gains a required `corrupted` argument. Callers: `tests/qa/test_readme_sql.py`, `tests/exporters/test_consumer_readme.py`, and
  three old sprints' demos, which are not kept running.
- A world README whose query neither expects no rows nor prints a result fails `tests/recipes/test_example_configs.py`.

No config, export, manifest, notice or exit code of `fabulexa-forge` changes.

## Success Criteria

1. A printed cell that differs from the query's result in any printed digit is a finding that names the row, the column and both values.
2. Every query on a published world page prints its result or expects no rows. CI refuses one that does neither, with no bundle needed.
3. The results printed for the corrupted extract are compared with an export of the corrupted emit, by the matrix.
4. All 25 printed results on the three pages pass on real exports.
5. No description, table note, overview or narrative that opens a code fence hides a later section. Every published README stays byte-identical
   (2,228 published texts checked at planning: none is affected).
6. `docs/qa/merge-gate/` comes from one run of today's tools on today's configs, and every moved profile has a named cause.

## The convention (decided)

A result is a Markdown table under a caption line, below its query:

````markdown
```sql
-- on the dimensional.yaml export
select count(*) as action_rows, count(distinct action_id) as actions
from fact_customer_action;
```

Result:

| action_rows | actions |
|---:|---:|
| 123,565 | 123,565 |

Result on the corrupted extract:

| action_rows | actions |
|---:|---:|
| 123,812 | 123,565 |
````

- The caption is a line that is exactly `Result:` or `Result on the corrupted extract:`, outside fences. It belongs to the nearest SQL block above it;
  prose may stand between. A caption with no SQL block above it is a finding.
- The table is whole: the query's column names, in order, and every row, in the query's order.
- **Tolerance: the printed precision, and nothing more.** A number is right when the query's value rounds to it: |value − printed| is at most half a
  unit of the last digit printed. `95.5` accepts 95.5045 and refuses 95.56. `2,610` refuses 2,606. Thousands commas are read. No relative tolerance.
- Text, dates and booleans match exactly (`true`, `false`); NULL prints as `NULL`.

## Contracts

```python
# tools/qa/readme_sql.py  (duckdb + stdlib only, as today)

@dataclass(frozen=True)
class PrintedResult:
    """One result a page prints: its caption's 1-based line, whether the caption names the corrupted extract, the table's column names and its rows,
    every cell as the text printed. A caption with no table below it has no columns and no rows."""

    line: int
    corrupted: bool
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


class SqlBlock:
    """As today, plus the results printed for it."""

    results: tuple[PrintedResult, ...]


def same_value(printed: str, value: object) -> bool:
    """
    Whether a printed cell states a query's value.

    Args:
        printed: The cell's text, trimmed, `\\|` already read as `|`.
        value: The value DuckDB returned.

    Returns:
        For a number and a cell that is a plain decimal, thousands commas allowed: whether the value lies within half a unit of the cell's last
        digit, both ends included. Otherwise whether the cell equals the value's text: `NULL`, `true`, `false`, else `str(value)`. A NaN or an
        infinity is compared as text. A cell with a unit or a percent sign never equals a number.
    """


def result_difference(
    printed: PrintedResult, columns: Sequence[str], rows: Sequence[Sequence[object]]
) -> str | None:
    """
    The first difference between a printed table and a query's result.

    Args:
        printed: The table the page prints.
        columns: The query's column names.
        rows: The query's rows, in its order.

    Returns:
        None when they agree. Else one line: the column names printed and returned; or the two row counts; or the first cell that differs, as
        `row <n>, <column>: prints <cell>, the query returns <value>`. A row with a missing or extra cell is named by its number.
    """


def check_readme_on(
    exports: Mapping[str, duckdb.DuckDBPyConnection],
    corrupted: Mapping[str, duckdb.DuckDBPyConnection],
    readme: Path,
) -> ReadmeReport:
    """
    One README checked on open datasets, each mapping keyed by config name.

    A block runs on its clean export as today, and each `Result:` table is compared. A block with a corrupted result also runs on the corrupted
    export of the same config. A dataset not given skips what needs it, counted. Prose names are checked on the clean exports only: a corrupted
    export may have drifted columns. A wrong result is a finding on its caption's line.

    Raises:
        OSError: The README cannot be read.
    """


def check_readme(
    exports: Mapping[str, Path], corrupted: Mapping[str, Path], readme: Path
) -> list[ReadmeFinding]:
    """As today, with the corrupted datasets beside the clean ones."""
```

- CLI: `[--export CONFIG=X.duckdb ...] [--corrupted CONFIG=Y.duckdb ...] --readme FILE.md ...`; at least one dataset, else exit 2. A CONFIG is given
  at most once per flag.
- Summary line: `<f> finding(s): <b> block(s) run, <e> expecting no rows, <r> printed result(s) compared, <u> block(s) with neither, <t> token(s)
  checked, <s> skipped (dataset not given)`. A block with neither is counted here and refused only by the guard: an author outside this repo may
  show a query without its answer.
- `ReadmeReport` carries those counts.

```python
# tools/merge_gate.py
def _corrupted_readme_check(
    row: MatrixRow, work: Path, wrap: Sequence[str], timeout_s: float
) -> str:
    """
    The README cell of a curated `corrupt` row.

    Exports the row's corrupted emit through each curated dimensional, source and base config of the world, then runs readme_sql.py on the world's
    README files with one `--corrupted CONFIG=DATASET` per export, each step through `measure`.

    Returns:
        The check's cell; FAIL or `timeout` when an export does not finish.
    """
```

- Runs only for a world with a page that has the line `Result on the corrupted extract:`; every other `corrupt` row keeps `-`. The preamble says so.

```python
# src/fabulexa_forge/exporters/companion/readme.py
def contained(text: str) -> str:
    """
    A free text as one README section may hold it.

    Args:
        text: Markdown the README did not write: the overview, the narrative, a table note, a table description.

    Returns:
        `text` unchanged when every code fence in it is closed. Else every line prefixed as a block quote, which ends with the section and closes
        the fence in it.
    """
```

- A fence counts as left open when the text ends inside it, or when a non-blank line inside an indented fence is indented less than its opener:
  there a list item may have closed it, and the next fence would open a new one. Backtick and tilde fences, up to three spaces of indent.
- Applied in `_render_overview` to whichever text it prints, and in `_render_table` to the note and the description. The manifest keeps the text as
  written.

## Phases

### Phase 1: a printed result is compared (85 min)

**Cause:** the check runs a page's queries and never reads the numbers under them.
**Delivers:** the convention, the comparison, the matrix cell, the three pages, the guard.
**Demo:** a synthetic export and a page with a right result, one wrong in its last digit, one rounded, and a corrupted one: the findings and both
exit codes.
**Contracts:** `readme_sql.py`, `merge_gate.py`.
**Steps:** source (the tool, the cell, their tests, the demo) → source (the pages, the guard, the two documents).

| Action | File |
|--------|------|
| Modify | `tools/qa/readme_sql.py` |
| Modify | `tools/merge_gate.py` |
| Modify | `tests/qa/test_readme_sql.py` |
| Modify | `tests/qa/test_merge_gate.py` |
| Modify | `tests/exporters/test_consumer_readme.py` |
| Modify | `docs/examples/retail/README.md` |
| Modify | `docs/examples/retail/corrupt.yaml` |
| Modify | `docs/examples/ride-sharing/README.md` |
| Modify | `docs/examples/ride-sharing-marketplace/README.md` |
| Modify | `docs/examples/ride-sharing-marketplace/corrupt.yaml` |
| Modify | `tests/recipes/test_example_configs.py` |
| Modify | `docs/PROCESS.md` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Create | `docs/sprints/qa-hygiene/demos/phase_1_results.py` |

**The pages.** 21 blocks get a `Result:` table (retail 4, ride-sharing 7, marketplace 10). Four of them also get `Result on the corrupted extract:`
(retail 2, marketplace 2). The trailing `--` comments go. A remark in a comment moves into the sentence beside the table if the page does not already say it.
marketplace's requests by hour print all 24 rows. The queries do not change.

**Three results are wrong on main today**, all on the corrupted extract, which was last checked on 2026-12-11, before the S5 sprints:

| Page | Printed | The export gives |
|---|---|---|
| retail, rows per action | 124,306; "each doubled action shows four times" | 123,812; twice |
| retail, storefront versions | 104 | 103 (51 degraded, as printed) |
| marketplace, rows per match | 6,923; "each shows as 32 rows" | 6,533; twice |

Joins no longer multiply a doubled record, and two equal states in a row are one version. The same claims stand in the prose around the queries and in both
`corrupt.yaml` headers (retail lines 38-47, marketplace lines 42-43); all are corrected. Every other number in those passages was checked at planning and holds.

**The data.** One build under `gate --exclusive`, into `~/.cache/qa-hygiene/`, from `~/.cache/forge-control/emits/4a284c048/<world>/bundle`: the
dimensional and source exports of the three worlds, and `corrupt` then the dimensional export for retail and marketplace. 20 s at planning. Delete it
by its literal path at the sprint end.

**Tests:**
- Parsing: a table after a blank line; prose between query and caption; two captions under one query; a caption inside a fence ignored; a caption with
  no table; a caption above every query; `\|` in a cell; an export README's own tables are not results.
- `same_value`: integers with and without commas; `2,610` against 2,606; 95.5 against 95.5045, 95.45, 95.55 and 95.56; `96` against 95.5; `33`
  and `33.0` against 33.0; a DECIMAL; NULL; a boolean; a VARCHAR that looks like a number; `95.5%` refused; NaN.
- `result_difference`: each of its messages, and None.
- A wrong clean result and a wrong corrupted one, each a finding on its caption's line. A block that expects no rows on the clean export and prints a
  corrupted result.
- `--corrupted` alone runs only the corrupted results; neither flag is exit 2; the summary's counts.
- The existing tests, with the new summary line.
- The matrix: a `corrupt` row in a world whose page prints a corrupted result has `readme=PASS`; one wrong digit makes the row not clean; a world
  without such a page has no cell.
- The guard, each rule with its negative: a block with neither; only a corrupted result; a corrupted result in a world with no `corrupt.yaml`; every
  committed page passes.
- By hand, once, recorded in `evidence.md`: the tool on the three pages and the data above, 0 findings, 25 results compared.

### Phase 2: an open code fence stays in its section (30 min)

**Cause:** free text goes into the README as raw Markdown, and an open fence runs to the end of the file. Unrelated to Phase 1.
**Delivers:** `contained`, on all four free texts.
**Demo:** one export whose table description opens a fence: the README, with the next table's heading intact, and the manifest with the text as written.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/companion/readme.py` |
| Modify | `tests/exporters/companion/test_readme.py` |
| Create | `docs/sprints/qa-hygiene/demos/phase_2_fence.py` |

**Tests:**
- The exact text of `contained` for: the finding's input; a tilde fence; a longer opener with a shorter closer; a closer with trailing text; an
  indented opener; a second fence opened after a closed one; a fence in a list item, closed (unchanged) and dedented (quoted); a nested fence at four spaces
  (unchanged); inline backticks (unchanged); blank lines inside a quoted text.
- In a whole README: the emit's narrative, an overlay's overview, a table note, an author's and the emit's table description, each with an open
  fence. Every later heading and column line is outside the quote.
- The manifest's description is the text as written.
- A closed fence renders byte for byte as today; no golden moves.

### Phase 3: cleanup (35 min)

**Cause:** small findings of the touched code and the two phase reviews.
**Demo:** the fixed findings, each shown once.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `.github/workflows/ci.yml` |
| Create | `docs/sprints/qa-hygiene/demos/phase_3_cleanup.py` |

- CI's actions warn of a deprecated Node version (control, 2026-12-13). Move `checkout`, `setup-uv`, `upload-artifact` and `download-artifact` to
  their current major version; read each release note first. The pull request's own run proves it.
- The phase reviews' small findings, time-boxed at 35 min (16%). What does not fit is sized and reported.
- `for-fold.md`: the convention and the tolerance, the new matrix cell, the fence rule and its limit.

### Sprint end (not a code phase), 60 min

1. Merge main if it moved.
2. **One whole-diff review** that reads every file, and the **delivery check**: each success criterion to its deciding test by file and line, or a gap.
3. **The matrix run**, the sprint's one named heavy run, with S4 C merged. Not merged yet: report READY FOR CI without it, and say so; the run then
   follows as its own small pull request. Nothing else waits.
   - A copy of `docs/examples/` under `~/.cache/qa-hygiene/`, each world's `bundle` linked to its cached emit.
   - `~/.claude/handoffs/control2/gate --exclusive uv run python tools/merge_gate.py --work <new dir> --report docs/qa/merge-gate --examples <the copy>`:
     one hold of the gate, no `--wrap`. The last full run measured 10.3 min of steps; expect 20 to 25 with start-up and the new cells.
   - Expected: 53 rows, all clean, coverage out of 13 operations, `PASS(none-declared)` where nothing is declared, `readme=PASS` on every curated export
     row and on the retail and marketplace `corrupt` rows, the generated configs with their full headers.
   - A moved profile has a named cause: the pull request that moved it. One without a cause is a defect: stop and report.
   - `domain-reading.md`: re-read and correct only the entries whose profile moved, its opening paragraph, and nhs's count of README blocks (it says
     5 blocks, 3 with an expectation; the overlay has 4 and 4).
   - Commit it alone, gate: pre-commit.
4. `Control session: READY FOR CI <sha>`.

**Total: 215 min** (5 + 85 + 30 + 35 + 60). No planned handoff: two code phases and a cleanup.

## Predicted moves

| What | Moves | Cause |
|---|---|---|
| three world READMEs, two `corrupt.yaml` headers | results as tables, three results and their prose corrected | Phase 1 |
| `docs/qa/merge-gate/` | matrix, every generated config, profiles of tables changed since 2026-12-11 | the run |

**No move:** every published export, generated README, manifest, stream, notice, `defects.json` and golden. `make check`'s time: within noise.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); a hook blocks symbol-shaped grep over `.py`. A timeout at server start is indexing: retry once.
- `tools/qa/` scripts import duckdb, the standard library and each other, never `fabulexa_forge`.
- Never write a bare base-format version literal. A new `ExportConfig` in a test has a title. No sprint, phase or decision references in `src`,
  `tools` or `tests`.
- Run only the tests of the files you touched, plus pre-commit on them; never a whole suite or `make check`. The phase gate runs that once, after the
  review's fixes. After a fix: `uv run pytest --lf -q`, then the gate once. Read pytest's summary line before any commit. Suites run shuffled; never
  `-p no:randomly`. Scripts run under `timeout 300`.
- Change a query's printed result only from the query's own output on the real export; never round or retype by hand.
- Stop your own gated run with plain `kill <pid>`; never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same command, never chained after
  another command. Never `flock` the gate's lock files. No push, tag or stash.
- A phase review lists each file of the diff it read and cites each claim's deciding test by file and line; without that list it is re-run.

## Sprint decisions

The prototypes behind them (the comparison, the build script, the fence check against a parser) are in `~/.claude/handoffs/qa-hygiene/planning/`.
They write to a scratch path of the planning session; change it before a run.

1. **A captioned table marks a printed result.** Considered: reading the numbers out of today's trailing comments (free prose, "each 94 to 96%"; only a
   loose "this number occurs somewhere" is possible, and it would pass a row with swapped columns); a strict comment format (readable to a parser, not to
   a student); a fenced text block (same strength, worse to read on GitHub). *Would change it:* a page rendered somewhere without tables.
2. **The tolerance is the printed precision.** The two wrong planning figures behind the finding were off by 0.15% and 0.4%: a 1% tolerance passes both.
   Exports are deterministic, so there is no noise to allow for: 25 results came out the same at 1, 4 and 16 threads. *Would change it:* a lesson on sampled data.
3. **The whole table, with no "first rows" form.** One of 21 queries printed a selection. A form for leaving rows out is a way to leave a wrong one out.
4. **The corrupted extract's results are checked too, and the matrix exports for them.** All three wrong results found at planning are there. Six small
   exports of two worlds, seconds each. Considered: checking clean results only; it would have passed main as it is.
5. **A query without a result is refused by this repo's guard, not by the tool.** The tool counts it. The rule is ours, for pages we publish.
6. **An open fence is contained, not refused and not closed.** *Refuse at load:* the text is often the emit's, not the author's, so an author could not
   export at all for a fault in someone else's prose. *Append a closing fence:* prototyped against a CommonMark parser, and it makes some texts
   worse. A fence in a list item ends with the item, so an added one opens a new block and hides the rest. *Block quote:* the container ends with its
   section whatever is open in it. Of 542,904 generated texts, 332,005 broke the README as they were; none did after. 32,595 that were harmless are
   quoted too, which loses nothing. *Would change it:* a published description with an open fence, whose author should hear of it: then a notice.
7. **A heading in the narrative stays a heading.** It adds a section and hides nothing, and saas-billing's overview uses headings on purpose.
8. **Only code fences.** An unclosed HTML comment also hides what follows. No published text and no reported case has one. Will not fix.
9. **The matrix run closes the sprint, after the new check exists.** One run renders the stale report and is the check's first full pass. §7 runs the matrix
   again on the release's worlds; this run lets that one start from a report whose every difference has a cause.
10. **Two sprints, not one.** With the sweep this is 8.8 h, three sessions, for findings that share no file. §7 needs this half, not the other.

## What Doesn't Change

- The queries, the expect-no-rows form, the `-- on the <config> export` line, the prose-name check.
- `run_gates.sh` and every other gate; the matrix's rows, columns and exit code.
- `_one_line` for column descriptions; the README's sections and order; the manifest; the word guard.
- `companion/overlay.py`: an overlay is read and refused as today.
- The sweep plugin and every fixture: `conformance-sweep`'s.

## Module Changes Summary

| File | Change |
|------|--------|
| `tools/qa/readme_sql.py` | printed results parsed and compared; `--corrupted`; the summary |
| `tools/merge_gate.py` | the README cell on a curated `corrupt` row |
| `exporters/companion/readme.py` | free text contained |
| `docs/examples/{retail,ride-sharing,ride-sharing-marketplace}/` | results as tables; three corrected |
| `tests/recipes/test_example_configs.py` | every query states its result |
| `docs/PROCESS.md`, `.claude/skills/export-config/SKILL.md` | the convention |
| `.github/workflows/ci.yml` | current action versions |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| Three printed results for the corrupted extract, their prose and two config headers are wrong on main | small | Phase 1 |
| About 320 numbers in the world pages' prose have no check; nhs, saas-billing and security-logs print no query result | medium | file it; §7's `/dataset-qa` reads them by hand. A lesson whose argument rests on a number gets a query with its result |
| `domain-reading.md` gives an old count of nhs README blocks | small | the sprint end |
| An unclosed HTML comment in a description hides the rest of the README | small | will not fix (decision 8) |
| Action versions in CI warn of a deprecated Node | small | Phase 3 |

## Visible to authors and consumers

- Students and teachers: the retail, ride-sharing and marketplace pages show results as tables, all 24 hours for requests by hour, and the corrupted
  extract's true counts: 123,812 rows, 103 versions, 6,533 rows, each doubled record shown twice.
- Anyone writing a page: the two captions, the tolerance, and a guard that refuses a query with no answer on a published page.
- Anyone running `readme_sql.py`: `--corrupted`, and a new summary line.
- Readers of an export whose description or overlay leaves a code fence open: that text is a block quote and the rest of the README is readable. No published README moves.
- No config key, refusal, notice, manifest or `init` proposal changes.

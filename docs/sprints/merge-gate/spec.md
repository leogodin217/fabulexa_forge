# Sprint: merge-gate

## Purpose

Leave `base-format-15` ready for the owner to merge: the port ledger mechanism is gone,
section 6's matrix runs every named world through every mode and the corrupters with
one committed command, its real run is committed as a table, and section 1 of the vault
plan is reconciled against what shipped.

An owner or a later plan (the catch-up to composite's current format) re-runs the whole
merge-gate matrix with one command and reads one committed table: world, mode, config
kind, exit, peak GiB, THP, gates.

## Scope

**Capabilities touched:**
- test infrastructure: the port ledger (collection hook, YAML, its tests, the docs that
  describe it) deleted
- QA tooling: a merge-gate matrix runner, a data-only export/stream profiler, and an
  every-operation corrupt-config generator, each with a self-test on a synthetic emit
  and a killed mutant
- examples QA files: `labels.yaml` declares its unlabeled configs; `expected-empty.yaml`
  entries only where the real run finds a census-backed empty table
- evidence: the real run's table, profiles, generated configs and domain reading under
  `docs/qa/merge-gate/`; the section 1 reconciliation report

**Not included:**
- CI on PR #67 and the Kafka rig (control, at accept and push).
- Flipping `datasets-v11` to Latest; merging, pushing, tagging (control, owner).
- Any re-vendor (composite main is at format 18; a separate plan).
- Editing the vault plan (control applies the reconciliation).
- New curated example configs for pairs without one (Ruling 6: the unedited `init`
  proposal or a bare base config stands in).
- Export behaviour changes, except a fix the real run proves necessary under Phase 3's
  findings rule.

## Breaking Changes

- The `_support.port_ledger` pytest plugin and `tests/port_ledger.yaml` are deleted. A
  test can no longer be marked a strict expected failure through the ledger. Nothing
  uses it (the ledger is empty). No author or consumer surface changes.
- `docs/examples/security-logs/labels.yaml` gains a top-level `unlabeled:` list.
  `tools/qa/label_free.py` reads only `tokens:` and ignores other keys, so existing
  invocations behave the same.

## Success Criteria

- [ ] `tests/port_ledger.yaml`, `tests/_support/port_ledger.py` and
      `tests/_support/test_port_ledger.py` are deleted; `tests/conftest.py` loads no
      ledger plugin; no living doc describes the mechanism as present (Decision 6).
- [ ] `uv run python tools/merge_gate.py --work DIR --report DIR [--wrap CMD]` runs
      section 6's matrix (Decision 2) and exits 0 only when every row is clean.
- [ ] The runner's self-test runs the whole matrix on a synthetic world and fails on
      each injected fault (failed run, peak over bound, gate FAIL, label hit,
      corrupt self-check refusal); a mutant of the runner's verdict is killed and the
      file restored, proven with `cmp`.
- [ ] `tools/every_operation.py` writes, for any emit, one corrupt config covering
      every operation the emit has an eligible target for, validated by forge's own
      validator; its self-test covers all twelve operations on the synthetic world
      and names each ineligible operation with a reason on an emit that lacks targets.
- [ ] `tools/qa/profile.py` profiles a DuckDB dataset and a JSONL stream directory;
      its self-test kills a mutant.
- [ ] The real run on the seven named worlds at 5f64ab82 is committed under
      `docs/qa/merge-gate/`: every row's exit, peak GiB, THP, gates; every peak under
      4 GiB; every counted gate PASS; the security-logs unlabeled tier label-free.
      Any row that is not clean is fixed under Phase 3's findings rule or listed for
      control with its cause.
- [ ] Every export and stream has a committed profile and a domain reading against
      its world's `ATLAS.md` (Decision 5), and the report names what remains for a
      human.
- [ ] `docs/sprints/section1-reconciliation.md` reports every row of § 1's tables as
      confirmed, changed (naming the doc that changed it) or missing.
- [ ] The sprint-end `~/.claude/handoffs/control2/gate make check` passes on the final
      committed tree.

## Facts the work is written on (queried at planning, d3cb499)

- The ledger is `{}`. Its only references outside `docs/sprints/` archives are
  `tests/conftest.py` (plugin list and docstring), the three ledger files,
  `docs/architecture/README.md` (§ The port ledger, lines 355-393, and the Status row
  at line 441), `docs/CAPABILITIES.md` lines 45-46 and `docs/PROCESS.md` lines
  104-107. No `.claude/` skill, workflow, Makefile target or tool names it.
- The named worlds are the `docs/examples/` directories with a committed config:
  nhs, retail, ride-sharing, ride-sharing-marketplace, saas-billing, security-logs,
  parent-child. `airline-ops`, `saas` and `shipping` hold only gitignored bundles.
- Curated configs: nhs, retail, ride-sharing-marketplace and security-logs have
  dimensional, source, base, stream and corrupt; ride-sharing has all but corrupt;
  saas-billing has dimensional only; parent-child base only. So the matrix's stand-ins
  are saas-billing source and streaming (`init`) and base (bare), and parent-child
  dimensional, source and streaming (`init`).
- parent-child's sidecar has no `runtime` block; its unedited source proposal was
  refused for it in the section 5 triage. `export` and `stream` take `--base-date`.
- `tools/qa/run_gates.sh --dataset PATH --config CFG --bundle DIR
  [--expected-empty FILE] [--label NAME]` gates DuckDB datasets only (scd2, refs,
  trace, zero, determinism; determinism re-exports twice). Exit 0 clean, N>0 failures,
  3 ungated.
- `tools/qa/label_free.py --labels FILE (--dataset X | --stream-dir D)
  [--readme R] [--manifest M]`: exit 0 clean, 1 hit, 3 ungated. It reads `tokens:`
  for data and `prose_tokens:` (required with either companion flag) for prose.
- `~/.claude/handoffs/control2/gate --exclusive CMD` takes all three slots and runs
  CMD; it measures nothing.
- The last `gate make check` (d3cb499) took 25.1 min: 9,035 passed, 14 skipped.
- The bed world (`tests/recipes/_recipe_fixture.py`) is the synthetic world all 27
  corrupt recipes run on; the spanning fixture (`tests/_support/spanning.py`) is the
  QA gates' test world (`tests/qa/_gate_runs.py`).

## Contracts

Signatures and docstrings only. These are tools, not package code: they live under
`tools/`, are run with `uv run python`, and are tested from `tests/qa/`. Module-level
constants named below are matrix-definitional (the owner's 4 GiB rule, the check's
fixed seed and base date), not author knobs.

### `tools/qa/profile.py` (data-only: duckdb + stdlib; never imports `fabulexa_forge`)

```python
@dataclass(frozen=True)
class ColumnProfile:
    name: str
    data_type: str
    null_fraction: float          # 0.0 on an empty table

@dataclass(frozen=True)
class TableProfile:
    name: str
    rows: int
    distinct_first_column: int    # rows vs. records for a dimension
    columns: tuple[ColumnProfile, ...]

@dataclass(frozen=True)
class TopicProfile:
    topic: str                    # the JSONL file stem
    events: int
    ops: dict[str, int]           # op letter -> count, as the events carry it

def profile_dataset(dataset: Path) -> tuple[TableProfile, ...]:
    """Every table of a DuckDB dataset, opened read-only, in name order.

    Raises:
        duckdb.Error: The dataset cannot be opened read-only (main: exit 3).
    """

def profile_stream(stream_dir: Path) -> tuple[TopicProfile, ...]:
    """Every `*.jsonl` topic file of a stream directory, in name order.

    Raises:
        FileNotFoundError: The directory holds no `*.jsonl` file (main: exit 3).
        ValueError: A non-blank line is not a JSON object carrying a string
            `op` (main: exit 3).
    """

def signatures(tables: Sequence[TableProfile]) -> list[str]:
    """The skill's profile signatures, one line each: a table with 0 rows; a column
    100 % NULL; a column over 30 % NULL; a table whose rows exceed its distinct first
    column. Each is a thing to read, not a verdict: an open interval's end column is
    legitimately NULL."""

def render_markdown(title: str, tables: Sequence[TableProfile] | None,
                    topics: Sequence[TopicProfile] | None) -> str:
    """One profile page: a table of tables (rows, columns, distinct first column),
    the signatures, then per table every column over 30 % NULL."""

def main(argv: Sequence[str]) -> int:
    """`profile.py (--dataset X | --stream-dir D) --title T --out PAGE.md`.
    Exit 0 written, 3 unreadable input. Never a data verdict."""
```

### `tools/every_operation.py` (imports forge's reader and corrupt validator)

```python
#: The check's fixed seed: the generated config is a pure function of the sidecar.
SEED: Final[int]

#: The twelve operation kinds, in the order the config lists them
#: (`schema_drift` last, so no later operation reads a drifted schema).
OPERATIONS: Final[tuple[str, ...]]

@dataclass(frozen=True)
class Coverage:
    operation: str
    target: str | None            # "<table>[.<column>]" when injected
    reason: str | None            # why no target was eligible, or why the kept one
                                  # cannot land; None when injected where it can land

def propose_every_operation(emit_dir: Path) -> tuple[dict[str, object], list[Coverage]]:
    """A corrupt config covering every operation the emit has an eligible target for.

    Reads the sidecar through forge's reader (`open_emit`), never `base.json` directly.
    For each operation, walks candidate targets in a fixed order (records tables by
    census rows descending then name; columns in sidecar order; history; membership
    tables by rows descending) and keeps the first that forge's
    `validate_corrupt_config` accepts as a one-operation config (an operation that
    can land nothing on it preferring an eligible target where it can, read from the
    emit's data); the mutation kind of
    `mutate_cells`, the `shift` kind and the `distort_intervals` mode come from the
    target's column type and table class. Doses are small and bounded: a count of at
    most 3 and at most 5 % of a table's census rows (at least 1) on records tables, a
    rate of 0.01 on history and membership tables over 10,000 rows, else a count.
    Every operation is named `every_<operation>`. The whole config is validated once
    more before it is returned.

    Returns:
        (the config as a YAML-ready mapping with `seed: SEED`, one Coverage per
        operation in OPERATIONS order).

    Raises:
        ReaderError: The emit cannot be opened or its version is not the supported one.
        CorruptValidationError: The assembled config fails validation (a generator
            defect: each operation passed alone).
    """

def main(argv: Sequence[str]) -> int:
    """`every_operation.py EMIT_DIR OUT.yaml`: writes the config with a header naming
    the emit by content (`# emit: base.json sha256 <hex>`, forge's
    `compute_sidecar_sha256`; never a path, so the bytes do not depend on where the
    emit lies) and each operation's target or reason, prints the coverage.
    Exit 0 written (whatever the coverage), 2 usage, 1 on either Raises."""
```

### `tools/merge_gate.py` (shells out to the CLI and the QA gates; imports forge's reader only to read whether an emit has a runtime anchor)

```python
#: The owner's rule: every published export peaks under 4 GiB.
PEAK_BOUND_GIB: Final[float]

#: The default bound, in seconds, on any one measured step.
STEP_TIMEOUT_S: Final[float]  # 1800.0

#: The base date given to source and stream runs on an emit with no runtime anchor.
ANCHORLESS_BASE_DATE: Final[str]

@dataclass(frozen=True)
class MatrixRow:
    world: str
    row: str          # validate | dimensional | source | base | stream | corrupt
                      # | corrupt-every-op | corrupted-source
    config_kind: str  # curated | init | bare | generated | none (validate)
    config: Path | None
    extra_args: tuple[str, ...]

@dataclass(frozen=True)
class RowResult:
    row: MatrixRow
    exit_code: int | None         # None: the run was killed at the step bound
    peak_gib: float               # the run itself
    gates_peak_gib: float | None  # run_gates.sh, when it ran
    seconds: float                # the run's wall seconds
    gates_seconds: float | None   # run_gates.sh's, when it ran
    step_timeout_s: float         # the bound the row's measured steps ran under
    thp: str                      # the bracketed THP setting at the run
    gates: dict[str, str]         # gate -> PASS | FAIL | UNGATED | ... | info:<cell>
    label: str | None             # PASS | FAIL | UNGATED, when the row is declared unlabeled
    profile: Path | None          # the committed profile page
    notes: tuple[str, ...]        # notices counted, defects declared, coverage

def worlds(examples_root: Path) -> list[str]:
    """Every directory under `examples_root` with a committed export, stream or
    corrupt config (`dimensional|source|base|stream|corrupt.yaml`) and a bundle, in
    name order. A directory with a config and no bundle is an error, not a skip.

    Raises:
        FileNotFoundError: A world has a config but no `bundle/base.json`.
    """

def plan_rows(examples_root: Path, world: str, work: Path) -> list[MatrixRow]:
    """The world's rows, by Ruling 6: `validate`; for dimensional, source, base and
    stream the curated config if present, else the unedited `init` proposal
    (dimensional, source, streaming, written into `work`) or a bare base config; the
    curated `corrupt.yaml` if present; `corrupt-every-op` (`every_operation.py`'s
    config); `corrupted-source` (the world's source row's config on the every-op
    output). Source and stream rows on an anchorless emit carry
    `--base-date ANCHORLESS_BASE_DATE`."""

def measure(command: Sequence[str], wrap: Sequence[str], log: Path,
            step_timeout_s: float) -> tuple[int | None, float, float, str]:
    """Run `wrap + [python, this file, --measure, SECONDS, --, *command]`: the
    self-invocation runs the command as its child in its own process group, waits
    up to `step_timeout_s` (killing the group at the bound, inside the wrap), and
    reports the largest waited descendant's resident peak
    (`getrusage(RUSAGE_CHILDREN).ru_maxrss`), the figure `/usr/bin/time -v`
    reports, and the command's wall seconds. THP is read from
    `/sys/kernel/mm/transparent_hugepage/enabled` at the run. Output goes to `log`.

    Returns:
        (the command's exit code, None when killed at the bound; peak GiB; wall
        seconds; THP setting).
    """

def run_row(row: MatrixRow, work: Path, report: Path, wrap: Sequence[str],
            peak_bound_gib: float, step_timeout_s: float) -> RowResult:
    """Run one row and its checks, each through `measure`:
    - an export row: the export, then `run_gates.sh --dataset` with the world's
      `expected-empty.yaml`, then `profile.py`; on `corrupted-source` the scd2 and refs
      cells are recorded as `info:<cell>` (Decision 4) and the trace check reads the
      corrupted bundle;
    - a stream row: `stream --fmt jsonl --sink file --fast`, then `profile.py`;
    - a corrupt row: `corrupt`, recording the declared defect count; on
      `corrupt-every-op` also the coverage;
    - `validate`: the exit only.
    A row named in the world's `labels.yaml` `unlabeled:` list also runs
    `label_free.py` on its output: its data cells, and, on an export row when the
    world declares `prose_tokens:`, the companion README and manifest the export
    wrote beside its dataset (`--readme` / `--manifest`, named by the companion
    writer's `companion_artifact_paths`; one label cell covers both, UNGATED when
    either is missing). A row whose run fails skips its checks (cells
    `skipped`)."""

def clean(result: RowResult, peak_bound_gib: float) -> bool:
    """Exit 0, every peak under the bound, every counted gate PASS (an `info:` cell
    is not counted), and the label check PASS where one ran."""

def write_report(results: Sequence[RowResult], report: Path,
                 kept: Sequence[Mapping[str, str]],
                 step_timeout_s: float) -> list[dict[str, str]]:
    """`report/matrix.tsv`: `kept` (an earlier report's rows) with each re-run row
    replaced by its result (keyed by world and row), in matrix order, the
    not-clean causes as its last column; `report/matrix.md` rendered from those
    rows: the table (world, row, config kind, config, exit, peak GiB, gates peak
    GiB, seconds, gates seconds, THP, gates, label, profile, args, notes, clean),
    then the not-clean rows with causes, under a preamble stating the run's
    step bound `step_timeout_s`; profiles under `report/profiles/`, generated
    and `init` configs under `report/configs/<world>/`. Returns the rows
    written."""

def main(argv: Sequence[str]) -> int:
    """`merge_gate.py --work DIR --report DIR [--wrap CMD] [--step-timeout SECONDS]
    [--only WORLD[/ROW]]...` or `merge_gate.py --measure SECONDS -- CMD...` (the
    self-invocation). `--wrap` is split with `shlex`. `--work` must not exist
    (outputs are large and never committed). With `--only`, an existing
    `matrix.tsv` under `--report` is merged into. Exit: the number of not-clean
    rows of the written report, kept rows included (0 = section 6's matrix is
    clean); 2 on a usage error."""
```

**The step bound.** Every measured step (a row's run, its `run_gates.sh`, its
`profile.py`, its `label_free.py`) runs under `--step-timeout SECONDS`, default
1800 (`STEP_TIMEOUT_S`). The default is control's 30-minute bound on any one
measured step: each step holds the exclusive gate, whose three slots composite's
sessions share, so a hung step must release it within half an hour. It is far
above any real step: the longest measured step of the full real run on the seven
worlds at 5f64ab82 is nhs dimensional's gates at 142.5 s (its run 69.5 s), so the
default is about 12 times it (seconds columns of `docs/qa/merge-gate/matrix.md`). The bound is enforced inside the wrap by the `--measure`
self-invocation, which starts the step in its own process group and kills the
whole group at the bound (a step may be `run_gates.sh` with grandchildren), so
the gate slot is released; the expired step's exit cell is `timeout`, its row is
not clean, and the not-clean list names the bound. The group is also killed when
the step exits on its own (a grandchild left behind) and when the self-invocation
is interrupted or sent SIGTERM or SIGHUP (the wrap's own timeout or cancel). The
limit: a grandchild that leaves the group (`setsid`) escapes the kill; no step the
matrix runs does so.

## Phases

### Phase 1: The port ledger deleted

**Delivers:** the mechanism gone, with the docs that describe it.
**Demo:** `phase_1_ledger_gone.py`: the three files are absent; `tests/conftest.py`'s
`pytest_plugins` names no ledger module; pytest collects `tests/_support` cleanly
(`--collect-only -q`, exit 0) and `--help` lists no ledger option; each living doc
(`docs/architecture/README.md`, `docs/CAPABILITIES.md`, `docs/PROCESS.md`) is scanned
and none says the ledger exists in the tree.
**Contracts:** none (deletion).
**Steps:** none (single implementer).

**Files:**
| Action | File |
|--------|------|
| Delete | `tests/port_ledger.yaml` |
| Delete | `tests/_support/port_ledger.py` |
| Delete | `tests/_support/test_port_ledger.py` |
| Modify | `tests/conftest.py` |
| Create | `docs/sprints/merge-gate/demos/phase_1_ledger_gone.py` |

**Docs in the same commit** (the deletion is atomic with its description; a doc pointing
at a deleted file is a broken doc): `docs/architecture/README.md` loses § The port ledger
and its Status row; `docs/CAPABILITIES.md` keeps "every area is ported" without the
ledger sentence; `docs/PROCESS.md`'s ledger bullet stays as a process step for the next
non-additive port, rewritten: the ledger is built for a port and deleted before its
merge, and the last implementation is at commit `d3cb499` (Decision 6).

**Tests:**
- No test is added. Every existing test passes without the plugin.
- `tests/test_version_literal_hygiene.py` passes over the edited docs.

**Gate:** shared surface (`conftest.py`, `tests/_support`): the full
`~/.claude/handoffs/control2/gate make check` (about 25 min), plus pre-commit.

### Phase 2: The matrix runner, the profiler and the every-operation generator

**Delivers:** the three tools and their self-tests, all on synthetic emits.
**Demo:** `phase_2_matrix_selftest.py`: builds the bed world into a temp examples root
with one curated config, runs `tools/merge_gate.py` over it (no wrap), prints the
committed-format table, asserts every row clean and `corrupt-every-op` covering twelve
of twelve; then re-runs one row with a peak bound of 0.001 GiB through `run_row` and
shows the row not clean.
**Contracts:** all three modules above.
**Steps:** `source → author`.

**Files:**
| Action | File |
|--------|------|
| Create | `tools/qa/profile.py` |
| Create | `tools/every_operation.py` |
| Create | `tools/merge_gate.py` |
| Create | `tests/qa/test_profile.py` |
| Create | `tests/qa/test_every_operation.py` |
| Create | `tests/qa/test_merge_gate.py` |
| Create | `docs/sprints/merge-gate/demos/phase_2_matrix_selftest.py` |

**Tests:**
- `test_profile.py`: a dataset built in the test with a full table, an empty table, an
  all-NULL column and a 40 %-NULL column: row counts exact; each signature named
  once, none for the clean table. A dimension with rows > distinct first column is
  flagged. A stream dir of two topics: events and ops per topic exact. A directory
  with no `*.jsonl` exits 3; a dataset path that is not a database exits 3.
- `test_every_operation.py`: on the bed world every one of the twelve operations has
  a target; the config passes `load_corrupt_config` + `validate_corrupt_config`; a
  real `corrupt` on it exits 0 (its self-check holds) and `defects.json` names at least
  one defect per operation. Two calls give byte-identical YAML. On an emit with no
  membership table (a builder emit of one records type) `distort_intervals` is
  reported ineligible with a reason, and the config still validates. Doses: no count
  exceeds 5 % of its table's census rows (at least 1).
- `test_merge_gate.py` (each case runs the real CLI as subprocesses, no wrap):
  - `worlds`: a directory with a config and a bundle is a world; one with only a
    bundle is not; one with a config and no bundle raises.
  - `plan_rows`: the bed world with a curated dimensional config yields validate,
    dimensional `curated`, source and stream `init`, base `bare`, `corrupt-every-op`
    and `corrupted-source`; an anchorless builder emit's source and stream rows carry
    `--base-date`.
  - `measure`: a child allocating 300 MiB reads at least 0.29 GiB; the THP cell is
    one of `always`, `madvise`, `never`.
  - The full matrix on the bed world: exit 0, every row clean, `matrix.md` and
    `matrix.tsv` hold one line per row, a profile per export and stream.
  - Injected faults, each making exactly its row not clean and the exit non-zero:
    a curated config that fails at load (exit cell); a peak bound of 0.001 GiB (peak);
    a curated config with a table whose `where` matches nothing and no allowlist
    entry (zero = FAIL); a `labels.yaml` declaring the source row unlabeled with a
    token the source export carries (label = FAIL); a curated corrupt config naming
    a table the bundle lacks (exit cell on a corrupt row).
  - `corrupted-source`: a refs or scd2 FAIL is recorded `info:FAIL` and the row stays
    clean; a trace FAIL is counted.
- Mutant, run by the phase reviewer and recorded in the phase commit message: change
  `clean` to ignore gate cells; `test_merge_gate.py`'s zero-FAIL case fails; restore
  and prove it with `cmp` against the saved copy. Same for `profile.py`'s all-NULL
  signature and `every_operation.py`'s 5 % dose bound.
- `tests/test_version_literal_hygiene.py` (new test files).

**Gate:** `uv run pytest tests/qa tests/test_version_literal_hygiene.py` (shuffled;
about 4 min with the new subprocess cases), plus pre-commit.

### Phase 3: The real run, and the domain reading

**Delivers:** section 6's matrix run once on the seven worlds at 5f64ab82, committed
under `docs/qa/merge-gate/`, with a domain reading of every export.
**Demo:** `phase_3_matrix_committed.py`: reads the committed `matrix.tsv`; asserts the
seven worlds, every Ruling 6 row present for each, every exit 0, every peak (run and
gates) under 4 GiB with a THP cell, every counted gate PASS, security-logs' source and
stream label PASS, a profile file per export and stream, a domain-reading entry per
profile, and `corrupt-every-op` coverage per world; prints the table.
**Contracts:** none new.
**Steps:** `source → source`.
  1. The run: `labels.yaml`'s `unlabeled:` list; then one command,
     `uv run python tools/merge_gate.py --work ~/.cache/forge-control/merge-gate-run
     --report docs/qa/merge-gate --wrap "$HOME/.claude/handoffs/control2/gate --exclusive"`,
     in the background (about 1.5 h; the status file names it and its expected end
     before it starts). Findings rule below. Commit the report with the run's summary
     in the message.
  2. The domain reading (fresh context): for each profile, read it against the
     world's `ATLAS.md`, its config's header and `expected-empty.yaml`, and write one
     entry in `docs/qa/merge-gate/domain-reading.md` (Decision 5).

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/security-logs/labels.yaml` |
| Create | `docs/qa/merge-gate/matrix.md` (written by the runner) |
| Create | `docs/qa/merge-gate/matrix.tsv` (written by the runner) |
| Create | `docs/qa/merge-gate/domain-reading.md` |
| Create | `docs/sprints/merge-gate/demos/phase_3_matrix_committed.py` |

(`docs/qa/merge-gate/profiles/` and `configs/` are written by the runner. An
`expected-empty.yaml` is modified only under the findings rule.)

**Findings rule.** A row that is not clean is diagnosed before anything is changed:
- A table empty because of a world fact (the census counts 0 rows in what it reads)
  gets an `expected-empty.yaml` entry whose reason quotes the census; never an entry
  to quiet a gate.
- A forge defect with a mechanical fix: a synthetic test that fails first, the fix,
  its area suite, then `--only` re-runs of the affected rows under the same wrap; the
  report is the re-run's. Name the fix and the re-run in the commit message.
- Anything else (a design change, a composite emit fact, a defect in an `init`
  proposal that needs a decision): stop that row, record it in `matrix.md`'s
  not-clean list with its cause, and bring it to control (escalation 4 if it leaves
  a § 6 item unmet).

**Tests:** existing suites only, unless the findings rule adds one. If it does, the
fix's area suite and `tests/test_version_literal_hygiene.py` join the gate.

**Gate:** `uv run pytest tests/qa tests/recipes/test_example_configs.py
tests/test_version_literal_hygiene.py` (shuffled; about 5 min), plus pre-commit; the
real run's own exit code (0) is the phase's evidence.

### Phase 4: Section 1 reconciled

**Delivers:** `docs/sprints/section1-reconciliation.md`: every row of § 1's tables
(the asks landed and used; landed with a change; not given; not in format 15; settled
while designing Doc 1; requests that were not format changes; the capabilities whose
input is gone; the fixes; the rulings from Docs 2 and 3) as confirmed, changed (naming
the doc, section and commit that changed it) or missing, compared with Docs 1-7's
folds (`docs/architecture/*.md`), `docs/CAPABILITIES.md`, the for-fold notes in the
sprint and triage records under `docs/sprints/`, `docs/migrations/loom-base-format-15.md`
and Phase 3's not-clean list. A second table lists every capability dropped or
redesigned in Docs 2-7 and section 5 that § 1 does not record (the input to control's
vault edit). The vault plan is read, never written.
**Demo:** `phase_4_reconciled.py`: reads the vault plan through
`python3 ~/.claude/skills/note/cli.py path forge-base-format-15-from-four-kinds-to-declared-record-types`,
extracts § 1's table rows, and asserts each appears in the report with exactly one of
the three verdicts; every `changed` row cites a path that exists in the tree; prints
the counts per verdict.
**Contracts:** none.
**Steps:** none (single implementer; reading-heavy, one output file).

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/section1-reconciliation.md` |
| Create | `docs/sprints/merge-gate/demos/phase_4_reconciled.py` |

**Tests:** none (a report).

**Gate:** pre-commit; `uv run pytest tests/test_version_literal_hygiene.py` (the report
is scanned `.md`; under 1 min).

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` runs once on the final committed
tree as the acceptance gate (about 25 min). For TRIAL.md, record each phase gate's
minutes and anything this run caught that a phase gate missed.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Area suites run in shuffled order. Never pass `-p no:randomly`, not even while
  debugging. Every phase that adds or renames test files runs
  `tests/test_version_literal_hygiene.py`. Name each suite and its minutes in the
  phase note.
- Single tests and one-off scripts run under `timeout 300`. A longer bound (the real
  run, `make check`) needs its reason in
  `~/.claude/handoffs/forge-control/status/<session>.md` before it starts. A timeout
  is a failure to diagnose.
- A background gate reports pytest's or make's own exit code, never a trailing
  `tee`'s. Read pytest's summary line before any commit. The same for the runner:
  record `merge_gate.py`'s own exit code.
- `make check` and a full pytest go through `~/.claude/handoffs/control2/gate`.
- Every real-emit run goes through `~/.claude/handoffs/control2/gate --exclusive`, one
  at a time; the runner does this per measured step through `--wrap`. Never wrap the
  whole runner in one exclusive call (it would hold every slot for 1.5 h).
  - Run at the default four DuckDB threads and the 3 GiB memory limit
    (`FABULEXA_FORGE_DUCKDB_THREADS` and `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` unset).
  - Every peak is recorded with the host's THP setting beside it.
  - Never `flock` the lock files. Area suites, pre-commit and targeted pytest need no
    gate. Each real run runs once; its output is its evidence.
- Behaviour is proven on synthetic builder emits (the bed world, the spanning
  fixture, `write_emit`). No check meets real data first at the real run: the
  runner, the profiler and the generator all pass their self-tests with a killed
  mutant before Phase 3.
- Evidence is durable: every real-run result is in the committed report or a commit
  message, never only in scratch.
- Emits: `~/.cache/forge-control/emits/5f64ab82/<world>/bundle`, read only; copies in
  `docs/examples/<world>/bundle` (gitignored). Run outputs go to the `--work` dir
  outside the repo. Nothing under `docs/examples/*/exports` or
  `docs/examples/*/bundle`, and no dataset, is committed.
- Phase reviews list every file of the diff they read and cite each claim's deciding
  test or run by file and line; source read in full. An approval without both is
  re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and
  proves it with `cmp`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command.
  Never a command substitution or a path read from a file, and never chain `rm`
  after another command.
- Never write a bare base-format version literal in a test or source file. Compare
  against `SUPPORTED_BASE_FORMAT_VERSION` (`test_version_literal_hygiene` refuses a
  bare literal; it scans `.md` and `.py`).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Check a premise against the file before writing a claim on it.
- Shipped example files carry no sprint, phase, decision or ruling numbers.
- Do not push, merge, tag or upload. Never touch `~/projects/fabulexa_composite` or
  `~/projects/leos_claude_starter`. Never write the vault. No GitHub CI on sprint
  branches.

## Decisions

1. **Four phases: the ledger, the tools, the real run, the reconciliation.**
   - The ledger deletion touches `conftest.py` and `tests/_support`, a shared surface
     that takes the full `make check`; alone it is a small phase with a clean gate,
     and every later phase gates on a tree without the plugin.
   - The tools come before the real run because RULES forbids a check meeting real
     data first: the self-tests with killed mutants are Phase 2's gate.
   - The run and its domain reading are one phase in two fresh-context steps: the
     reading needs the run's profiles, and the run's report is not complete without
     the reading.
   - The reconciliation is last so a capability the real run finds dropped or
     changed is in it.
   - Rejected: the reconciliation in Phase 1 (two work shapes, and reading every fold
     is a context of its own); one phase for tools and run (an untested runner would
     meet real data first).
   - What would change it: a real-run finding large enough to need its own phase;
     that is an escalation, not a plan change made silently.

2. **The runner is a new Python tool, `tools/merge_gate.py`, beside
   `run_all_exports.sh`; its rows are derived by rule from `docs/examples/`.**
   - A world is a directory with a committed config and a bundle; its rows follow
     Ruling 6 (curated, else `init`, else bare base; curated corrupt; every-op corrupt
     and the export of its output; `validate` of the input emit, since a clean export
     starts from a conformant emit). The truth about which configs exist is the tree
     itself, so the matrix cannot drift from it.
   - Each measured step goes through `--wrap` (the exclusive gate in the real run),
     so composite's sessions interleave between runs instead of waiting 1.5 h.
   - The peak comes from a self-invocation that reads `getrusage(RUSAGE_CHILDREN)`
     after its one child: the same figure `/usr/bin/time -v` gives, with no
     dependency the CI image may lack, so the self-test runs everywhere.
   - Python, not bash: the table, the TSV, the label list and the coverage are data
     handling, and the self-test drives functions, not only a process.
   - Rejected: extending `run_all_exports.sh` (it runs configs in parallel, four at
     a time, which defeats per-run peaks; its job is a quick regeneration, and that
     stays); a committed YAML matrix manifest (a second list of the tree's configs to
     keep in step); a pytest suite over real emits (real data in the test suite; the
     synthetic-evidence rule).
   - What would change it: a world needing a row the rule cannot derive, for example
     a second curated config per mode.

3. **"One generic config covering every operation" is one generator,
   `tools/every_operation.py`, that writes each world's every-operation config from its
   sidecar; the generated configs are committed with the report.**
   - Corrupt configs name tables and columns, and the seven worlds share none beyond
     `history` (three of the twelve operations). A static file would cover a quarter
     of the operations; seven hand-written files are curated examples in all but name
     and drift from each other. One rule applied to each sidecar is the generic
     config, and the written YAML shows exactly what ran.
   - Eligibility is forge's own: each candidate is accepted by
     `validate_corrupt_config`, so the generator never re-implements the validator's
     rules. The risk, a validator that wrongly refuses an eligible target hiding
     coverage, is visible: every ineligible operation is reported with the
     validator's reason, and the bed world self-test requires twelve of twelve.
     Among eligible targets the generator prefers one where the operation can land,
     read from the emit's data.
   - Doses follow Doc 6's real-emit config (counts on small tables, 1 % on large ones),
     bounded at 5 % of a table, so no small table empties and the export after it has
     something to read.
   - Rejected: a `corrupt --every-operation` CLI flag (new product surface nobody
     asked for; escalation kind 3); reusing Doc 6's kit configs (two worlds only, and
     outside the repo).
   - What would change it: a corrupt grammar with table-agnostic selectors (then one
     static file would do).

4. **The corrupted bundle is exported with the world's source row's config; trace,
   zero and determinism count on it, refs and scd2 are recorded but not counted.**
   - Corrupt-then-source is the documented teaching pipeline (a dirty dump), and source
     reads every records table and the history, the widest surface a corruption
     reaches.
   - Faithful reshaping and determinism are the exporter's own invariants and hold on
     any input; referential and temporal integrity come in via the base layer
     (principle 4), so on a bundle with declared dangling references and shifted ticks
     a refs or scd2 failure is the defect showing, not the exporter breaking. Every
     such cell is recorded as `info:FAIL` and read against `defects.json` in the
     domain reading.
   - Rejected: dimensional (its SCD-2 windows read shifted history and would fail by
     the corruption's design, counting nothing); counting every gate (a declared
     defect would read as a forge defect, the false-FAIL the gates' docs warn against).
   - What would change it: a gate that can attribute a failure to a declared defect.

5. **"A profile of each example export reads sensibly for its domain" is shown by a
   committed profile per export and stream plus a written reading of each against the
   world's atlas; a human's remaining part is named.**
   - The mechanical part is the export-config skill's semantic gate, made a tool
     (`tools/qa/profile.py`): row counts, 100 %- and over-30 %-NULL columns, rows vs
     distinct first column, empty tables, events per topic. The gates add values that
     trace to the emit and no unexplained empty table.
   - The reading (Phase 3 step 2) states for each export: its table names are domain
     words; its row counts match the populations the atlas and census name; every
     flagged column is explained (an open interval's end, an optional property) or
     listed as a finding; every empty topic or table is a census fact.
   - What remains for a human, and the report says so: whether the distributions tell
     the world's story (the atlas's lessons visible in the data), which counts and
     names cannot show.
   - Rejected: automated thresholds per world (inventing expectations the atlas does
     not state); leaving it all to a human (28 exports unread at the merge).

6. **The ledger deletion's extent: the plugin, the YAML, its test, the conftest entry,
   and every living doc; `PROCESS.md` keeps the ledger as a process step.**
   - Principle 8 forbids dormant code, not a recorded lesson. The next non-additive
     port (the catch-up to composite's current format may be one) needs to know to
     build a ledger, so `PROCESS.md` says to build one for the port and delete it
     before the merge, naming `d3cb499` as the last commit with an implementation.
   - `docs/architecture/README.md` loses § The port ledger and its Status row;
     `docs/CAPABILITIES.md` its ledger sentence.
   - `docs/sprints/` archives (specs, reviews, triage reports, old demos) are history
     and stay as written; no test runs an archived demo.
   - Rejected: deleting the `PROCESS.md` bullet (the lesson is lost); keeping the
     plugin for the next port (dormant mechanism on main).
   - What would change it: control or the owner wanting `docs/sprints/` pruned before
     the merge (a separate cleanup, not this mechanism).

7. **An anchorless emit's source and stream rows run with a base date the matrix
   fixes, rather than recording a refusal.** parent-child has no `runtime` block,
   which is a composite emit fact already filed. `--base-date` is how an author
   supplies the anchor, so forge's ability to export the world is tested as an author
   would use it; the date is a constant of the check, named in the report. What would
   change it: composite emitting a runtime anchor for parent-child.

8. **`labels.yaml` declares its unlabeled configs (`unlabeled: [source.yaml,
   stream.yaml]`).** The tier is a property of the vocabulary's world, written beside
   the tokens; the runner reads it, so no world is named in the tool. Rejected:
   naming security-logs in the runner; inferring the tier from the mode (another
   world may label differently).

9. **Stream rows are profiled and label-checked, not run through `run_gates.sh`.**
   The gates read DuckDB datasets; a stream's evidence is its exit, its peak, its
   events per topic and, where declared, the label check. An empty topic is read in
   the domain reading.

10. **Curated `corrupt.yaml` configs are run (exit, peak, defects declared), without a
    following export.** Ruling 6 asks one export, of the every-operation bundle; the
    curated configs' exports were each run and gated in the section 5 sprint that
    wrote them.

11. **The report lives in `docs/qa/merge-gate/`, the reconciliation in
    `docs/sprints/section1-reconciliation.md`.** `docs/qa/` is the tracked reports
    folder; the reconciliation sits beside the section 5 triage, the other plan-level
    report.

## What Doesn't Change

The end state, after the control rulings recorded in the phase commits; each
named change entered by a ruling, not by this spec's plan.

- `tools/run_all_exports.sh` is unchanged. `tools/qa/run_gates.sh` and
  `determinism.sh` changed only to take `--base-date` / `--timezone`, passed
  verbatim to the determinism gate's export runs (an anchorless emit's source rows).
- `tools/qa/label_free.py` gained `--readme` / `--manifest`, checked against the
  labels file's `prose_tokens:`. `zero_rows.py`, `refs_resolve.py` and
  `trace_domain.py` are unchanged; `label_free.py`, `profile.py` and
  `scd2_windows.py` share one stdlib-only identifier quoter, `tools/qa/qa_sql.py`.
- `src/` changed only by ruling: the readme_overlay `## scenario` slot (README and
  manifest), the optional events-source `description:` (a label's README gloss,
  exempt from the incremental fingerprint), the companion manifest's
  `scenario_description_origin`, and `init`'s single trailing newline.
- Curated example configs are unchanged except security-logs' (source, stream,
  READMEs, `labels.yaml`), changed by ruling to stop the unlabeled tier leaking the
  answer; saas-billing gained `expected-empty.yaml` entries. No new curated configs
  for missing pairs.
- `tests/_support/conformance_sweep.py` stays a plugin in `tests/conftest.py`.
- `docs/sprints/` archives stay as written.
- The datasets workflow is unchanged. The security-logs pack was rebuilt and
  replaced, and `datasets/manifest.yaml` restamped for it; every other pack is
  unchanged.

## Module Changes Summary

| File | Change |
|------|--------|
| `tests/port_ledger.yaml` | Deleted |
| `tests/_support/port_ledger.py` | Deleted |
| `tests/_support/test_port_ledger.py` | Deleted |
| `tests/conftest.py` | Ledger plugin removed from `pytest_plugins` and the docstring |
| `tools/qa/profile.py` | New: data-only dataset and stream profiler |
| `tools/every_operation.py` | New: every-operation corrupt config from an emit's sidecar |
| `tools/merge_gate.py` | New: section 6's matrix runner and report |
| `tests/qa/test_profile.py` | New |
| `tests/qa/test_every_operation.py` | New |
| `tests/qa/test_merge_gate.py` | New |
| `docs/examples/security-logs/labels.yaml` | `unlabeled:` list |
| `docs/qa/merge-gate/*` | The real run's report, profiles, configs, domain reading |
| `docs/sprints/section1-reconciliation.md` | Section 1 reconciled |
| `docs/sprints/merge-gate/demos/phase_{1..4}_*.py` | Phase demos |

# Fabulexa Forge

**Downstream exporter + corrupter for Fabulexa composite base-layer emits.**

Reads a base-layer emit (`run.duckdb` + `base.json`) and writes differently-shaped
datasets (**exporters**) or realistically-broken base layers (**corrupters**). A
downstream consumer of Fabulexa composite base-layer emits; its **only** coupling is
the vendored bundle contract in `contract/`.

```
base-layer emit (run.duckdb + base.json @ the supported `base_format_version`)
        │
        ▼
   base reader  ──▶ exporters  (dimensional / source / streaming / base)
                └─▶ corrupters (data-quality injection)
        │
        ▼
   datasets (CSV, DuckDB, Parquet, JSONL)
```

## Status: standalone

This package is its own standalone repo. Its sole input is the bundle it receives
(`run.duckdb` + `base.json`); its sole coupling is the vendored contract in
`contract/` (below). It carries no dependency on whatever produces the bundle.

**Current stage: trunk-only.** The first implementation assumes a single branch
(`branches` has one entry). Multi-branch / fork-aware export (paired counterfactuals,
per-branch slices) is a deliberately deferred later stage. See
`docs/architecture/README.md` for the staged roadmap.

---

## The boundary (non-negotiable)

The **only** input is two files per emit — `run.duckdb` + `base.json` — at the
supported `base_format_version`, defined by `contract/base-format.md` +
`contract/base-format.schema.json` (vendored copies of the base-format spec).

- **The bundle + `contract/` is the only interface.** This package carries no
  dependency on whatever produces the bundle; the base-layer contract is the only
  coupling. The standalone `.venv` makes this physical — anything outside the contract
  is unresolvable, and mypy-strict and the tests surface any stray import.
- **Read the sidecar, not this spec.** `base.json` is the authoritative, *per-emit*
  table and column list. The spec is the *minimum* — each emit carries its own kinds
  and value columns, and its sidecar may carry fields the spec does not list. Never
  hard-code column lists from the spec.
- **Version-gate.** Refuse any `base_format_version` the vendored contract does not
  define. No auto-upgrade.
- **Vendored, not linked.** `contract/` holds copies, re-synced when the spec version
  bumps (see `contract/README.md`). The contract lives only at `contract/`; read it
  there — there is no other tree to reach into.

---

## Environment (which venv)

This package has its **own** venv (`.venv` at the repo root) and is a standalone
uv project with its own lock. Only this package's own dependencies are
installed there, so the boundary is physical: anything outside the bundle contract is
simply not importable.

**Work through `uv run` or `make` from the repo root:**

```bash
uv sync            # create / update .venv
uv run pytest      # or: make test / make check  — all resolve this repo's .venv
```

- `uv run` and `make` always resolve this repo's `.venv`. If some other repo's `.venv`
  happens to be the active `VIRTUAL_ENV`, uv ignores the mismatch with a warning —
  that warning is expected and harmless.
- **Run this code only in its own `.venv`** — never under another project's
  interpreter where extra packages happen to be installed. That is the one way to
  defeat the boundary: an import that should be unresolvable would resolve. `uv run`
  and `make` always select the right venv; the discipline is to use them.

---

## Core Principles

Non-negotiable. Every decision must be checkable against these.

1. **Everything about a dataset is in its config.** Its tables, names and formats are
   described there, and most things can be configured. The code knows no dataset: no
   `if nhs:`, no `if retail:`.
2. **All output is configurable.** No hardcoded target schemas, table names, or
   domains.
3. **Faithful reshaping — reshape, never fabricate.** Every exporter output value
   traces to a base-layer value. Exporters may drop, rename, denormalize,
   aggregate, or reconstruct point-in-time state — never invent. Exactly four
   named exceptions exist, each declared in config and named in a manifest:
   - **Supplements** — author-supplied tables carried verbatim, cast to their
     declared types. Sourced from the author instead of the emit; the manifest
     names which.
   - **The generated calendar** (`date_dimension` → `dim_date`) — a pure function
     of the author-declared range, byte-identical for the same range; the
     manifest records the range. Its rows trace to neither the emit nor an
     author-supplied cell.
   - **Corrupters** — they intentionally break conformance to inject realistic
     data-quality defects, structural checks included (a `schema_drift` column act
     can break C3 or C12); `defects.json` names every injected defect and every
     check it breaks, and `corrupt` refuses (exit 1) an output that fails a check it
     did not declare, as a forge defect. Breaking the data is the corrupter's
     declared purpose; an exporter never does it — it exports a corrupted bundle as
     well as it can, warts and all.
   - **Tables made by a query** (`query_tables`) — the answer to an author's `SELECT`
     over the finished tables of the same export. The author answers for what the
     query says, fixed texts such as "left at checkout" included; the manifest shows
     the query.

   Nothing else may fabricate. A new source of output values is an amendment to
   this list, not a local decision.
4. **Referential and temporal integrity preserved.** Exporters introduce no dangling
   references, no forward references, and no non-monotonic time. These guarantees come
   in via the base layer; an exporter must not destroy them. A supplement's columns
   are the author's data: forge declares no reference for them and makes no integrity
   claim about them, and delivers the supplement whole regardless of which rows it may
   name have been delivered yet — forge's own reshape still introduces no dangling or
   forward reference on a supplement's account. The links an author declares for a query
   table are counted before anything is written: a value without a row in its target is
   refused on a clean bundle and is a notice on a corrupted one.
5. **Realistic complexity, faithfully.** Exporters may target clean OLAP shapes or
   messy OLTP shapes (change logs, late-arriving data). Fidelity to the source, not
   messiness, is the invariant.
6. **Good enough beats perfect.** Usefulness over statistical or structural
   perfection.
7. **No invented mapping values.** The exporter never invents the grain, keys, or
   target schema the author must specify. Missing required export config = error at
   load time, not a silent default or fallback.

   ```python
   grain = config.grain or "event"  # WRONG — invents the fact grain
   fmt: str = "csv"                 # WRONG — Pydantic default lets a missing YAML key work
   slice_at: int | None = None      # fine — absence detection; the code must then
                                    # genuinely take the tape's-end path, not substitute
   _EVENT_LOG_FIRST_ID = 1          # fine — mode-definitional (the log's published contract)
   ```

   Sidecar values are *sourced*, not invented; values a mode's published contract
   fixes are mode-definitional, not knobs; test/fixture/internal-helper arguments
   are ordinary Python. Full scope test + reject/accept examples:
   `.claude/worker-protocol.md` § The Config Boundary.
8. **No future scaffolding.** No stub modules, no-op loops, or `# TODO` placeholders
   for features that don't exist yet. Add code when the feature lands.
9. **Breaking changes are acceptable — internally.** Greenfield package; redesign
   freely, no back-compat shims. **But the base-format contract is external and is NOT
   ours to break.** We adapt to its version bumps; we never redefine it.
10. **Reader-first.** Every exporter and corrupter reads through the **one** base
    reader. No module opens `run.duckdb` or parses `base.json` ad hoc; none hard-codes
    column lists; all schema knowledge flows from the sidecar.

---

## Key Invariants

| Invariant | Meaning |
|---|---|
| Deterministic | Same emit + same export/corrupt config + same code version → identical output. |
| Faithful reshaping | Every exporter output value traces to a base-layer value, or to one of Principle #3's four named exceptions (a supplement's author data, the generated calendar's declared range, a corrupter's declared defect, an author's query) — each named in a manifest; no other fabrication. |
| Integrity preserved | Exporters emit no dangling/forward references; monotonic time survives the reshape. A supplement's values carry no forge integrity claim — they are the author's data, delivered whole. A query table's key and declared links are counted; whether its sums are right is the author's to answer. |
| Version-gated input | Unknown `base_format_version` → refuse to interpret. |
| Single coupling | The bundle + vendored `contract/` is the only interface; no dependency on the bundle's producer. |

---

## Anti-Patterns

Concrete patterns to avoid and detect during review.

### Backward-Compatibility Violations (breaking-changes principle)

Internally greenfield — these shouldn't exist. (The base-format contract is the
one external surface: adapting to its version bumps is versioning, not a shim.)

| Pattern | Example | Fix |
|---|---|---|
| Renamed unused vars | `_old_name = new_name` | Delete the alias |
| Re-exported symbols | `from .new import X as OldX` | Update callers |
| Deprecation warnings | `warnings.warn("deprecated")` | Remove old code |
| Compatibility shims | `def old_func(): return new_func()` | Update callers |
| Removal comments | `# removed: old_field` | Just delete it |

### Boundary Violations (reader-first principle)

| Pattern | Fix |
|---|---|
| Opening `run.duckdb` or parsing `base.json` outside the reader | Read through the one base reader |
| Hard-coded table or column lists | Read the sidecar |
| Column lists derived from the spec instead of `base.json` | The sidecar is per-emit authoritative; the spec is the minimum |

### Export Shape

Bundles are shaped for simulation, not for export.

| Pattern | Fix |
|---|---|
| An export table named for the base layer's own kinds (`actor`, `entity`, `journey_instance`, a generic `id`) | A domain name, read from the atlas and the sidecar. `mode: base` is the exception: it is kind-shaped by definition |

### Over-Engineering

| Pattern | Example | Fix |
|---|---|---|
| One-use abstractions | `class BaseX` with a single subclass | Inline it |
| Impossible error handling | Validating internal inputs | Trust internal code |
| Defensive copies | `list(x)` for already-owned data | Remove copy |
| Premature helpers | `_format_x()` called once | Inline it |

### Dead Code

| Pattern | Detection |
|---|---|
| Unused imports | Linter |
| Uncalled functions | Look for every use, imports under another name included |
| Unreachable branches | `if False:` or impossible conditions |
| Commented-out code | Delete it (git has history) |

---

## Phase Status

| Stage | Scope | Status |
|---|---|---|
| 1 | Reader + conformance (`validate` runs C1–C13 and C15–C26; the contract has no C14), trunk-only | Shipped |
| 2 | Dimensional exporter, config envelope, CSV/DuckDB writers, anchor, `export` + `init` | Shipped |
| 3 | Source + base + streaming exporters, derivations layer, incremental driver, playback, mixer | Shipped |
| 4 | Corrupter family + defect manifest | Shipped |
| 5 | Queue-state export (`membership__*` → wait time, FIFO/priority) | Planned — the join order it needs ships in the membership feeds (`join_index`); the export waits for a world with priority waits |

Per-feature status lives in `docs/architecture/README.md` § Status (authoritative);
keep this table in step when a stage ships. Multi-branch / provenance export is
parked pending a contract extension.

---

## Vocabulary (reuse the base-format contract's terms exactly)

These come from the bundle contract (`contract/`) — **never alias them**: emit, base layer, sidecar
(`base.json`), `fork_path`, branch, trunk, slice / `slice_at`, pin / `pinned_ids`,
`runtime` anchor, history (long-form SCD-2), membership interval,
fixed-category / records-category / membership-category table, declared type, engine
kind, collection, lifecycle.

Repo-local terms: **exporter** (base → different shape), **corrupter** (base → broken
base), **export config**, **target shape**, **fidelity**, **reader**, **recipe**
(minimal single-feature export config, test-guarded — the primary author-facing doc),
**supplement** (an author-supplied table declared in the export config and carried
verbatim into the export — the manually-entered-warehouse-data case; never emit
data, never a kind), **query table** (a warehouse table whose rows are the answer to an
author's SQL query over the finished tables of the same export; summing is one use of
it, not the feature).

## Audience

Downstream authors: educators, data engineers, ML researchers, analysts. They pick a
mode, adjust YAML, and run the CLI. They do not write Python.

---

## DO NOT

- Add any dependency on the bundle's producer — the vendored `contract/` is the only coupling.
- Hard-code table or column lists — read `base.json`.
- Interpret an unrecognized `base_format_version`.
- Invent target grain, keys, or schema the author must specify (Principle #7).
- Write code for features that don't exist yet (Principle #8).
- Look anywhere but the vendored `contract/` for the input spec — it lives only there.
- Fabricate data in an exporter (Principle #3). Supplements, the generated calendar
  and query tables are its named exceptions — a supplement's cells are never
  interpreted, filled, or derived from, except by an author's query; the calendar
  derives from nothing but its declared range; a query table holds its query's answer
  and nothing else. Only corrupters break conformance, and only as declared in
  `defects.json`.

---

## Documentation Map

| Location | Contents | When |
|---|---|---|
| `CLAUDE.md` | Principles, invariants, boundary, vocabulary | Always |
| `~/projects/fabulexa_ecosystem/HOW-WE-WORK.md` | How we decide, prove, report and stay safe, and which tests run when. On the owner's machine, not in this repo | Always |
| `contract/base-format.md` + `.schema.json` | The input contract (vendored) | Reading or writing the reader |
| `contract/README.md` | How the contract is vendored + re-synced (do not hand-edit) | Before touching `contract/` |
| `docs/CAPABILITIES.md` | Feature inventory + status (exporter modes, corrupters, reader) | Tracking what to build / what's shipped |
| `docs/architecture/README.md` | Design index, package layout, staged roadmap, status | Planning / orientation |
| `src/fabulexa_forge/` | Code is the contract; docstrings + tests own behavior | Implementing |
| `frontend/README.md` | FabulMixer live-perform UI — an app *over* the library; talks only to the mixer HTTP control API, never the bundle or `contract/` | Working on the mixer / streaming demo |

## Context Efficiency

- Read the sidecar (`base.json`) before the DuckDB — it tells you what exists.
- Keep explanations proportional to complexity.

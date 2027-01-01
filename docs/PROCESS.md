# Development Process

How we architect, develop, and document Fabulexa Forge.

---

## Design Timing

**Last responsible moment:** Design when you have enough context to decide well—not before, not after.

This is about information, not calendars. Design a subsystem when:
- You understand the problem it solves
- You know the constraints it operates under
- Delaying further would force rework

---

## What Gets Designed When

| Category | When to Design | Examples |
|----------|----------------|----------|
| **Foundational** | Before any implementation touches it | The base reader, the reader→exporter boundary, the export-config schema, core invariants |
| **Structural** | Before implementing the subsystem | A new exporter shape (dimensional, source, streaming), a corrupter family, the anchor/rebasing model |
| **Emergent** | During implementation | Specific column mappings, query-spec shapes, optimizations |

Foundational designs can (and should) exist before sprints that implement them. The design captures the vision; sprints implement pieces of it.

---

## Sprints vs Design

**Sprints** define implementation scope—what gets built now.

**Architecture docs** capture system design—how subsystems work.

These are independent:
- A sprint may implement part of an existing design
- A sprint may require new design work
- Design docs may describe things not yet implemented

See [`sprints/README.md`](sprints/README.md) for the sprint-directory layout.

---

## Code Is Truth

Once implemented, code is the specification.

| Before Implementation | After Implementation |
|-----------------------|----------------------|
| Doc specifies behavior | Code specifies behavior |
| Doc has examples | Tests have examples |

Docs link to code, not duplicate it.

---

## What Lives Where

| Content | Location |
|---------|----------|
| Principles, invariants, boundary, vocabulary | `CLAUDE.md` |
| The input contract (vendored) | `contract/base-format.md` + `.schema.json` |
| Architecture index + staged roadmap | `docs/architecture/README.md` |
| Per-area design | `docs/architecture/*.md` (one per reader/exporter/corrupter area) |
| Informational / speculative design context | Obsidian (`note` skill, area `export`) |
| Sprint scope | `docs/sprints/<sprint>/` |
| Schema | JSON Schema files or code |
| Algorithms | Code + docstrings |
| Examples | Tests |
| Author-facing documentation | Recipes + config-model docstrings — see § Authoring Documentation |

The base-format contract is **external** — vendored, not authored here (CLAUDE.md § The boundary). It is not subject to this process; we adapt to its version bumps, we never redesign it.

---

## Adopting a contract version bump

A `base_format_version` bump is adopted in two phases, each its own unit of work:

1. **Compatibility.** Re-vendor `contract/`, bump the gate
   (`SUPPORTED_BASE_FORMAT_VERSION`), make the fixtures genuinely new-version-shaped,
   run the suite. *Green is the goal* — it means the new format is additively
   compatible and forge is not broken. Every red is a guarantee having changed
   underneath, and each red is a decision to make deliberately, never a test to
   silence. Phase 1 includes the conformance work the bump obliges: forge judges the
   format, so it cannot adopt a version whose guarantees it does not check. Phase 1
   touches the version integer in exactly the sites the hygiene test allowlists —
   the code literal, the architecture README's status row, and `contract/` itself
   (re-vendored wholesale). If the bump tempts you to write 'vN' anywhere else,
   that sentence is delta voice: state the new contract plainly or cite its
   section. The hygiene test failing on a new literal is the mechanism working.
2. **Adoption.** Decide, deliberately, which new capability to *use* (a new
   attribute consulted, a fold redesigned around a new guarantee). Each is its own
   design and its own sprint.

When phase 1 cannot go green additively — the bump changes what the format means,
not only what it adds — the bump becomes a port, run as its own line of work:

- **A long-lived port branch.** It branches off main, and main never merges into
  it. Main keeps shipping, but takes fixes only; each fix is carried to the port
  branch by hand. The port branch merges to main once, when the port is done.
- **A port ledger, built for the port and deleted before its merge.** A file
  lists, by test area, the tests expected to fail until their area is ported; a
  collection hook runs each as a strict expected failure, so a listed test that
  starts passing fails the run. An entry is removed only by the port that makes
  its test pass. Once the ledger is empty, the file, the hook and its tests are
  deleted before the port branch merges; no ledger lives on main between ports.
  The last implementation is at commit `d3cb499` (`tests/port_ledger.yaml`,
  `tests/_support/port_ledger.py` and its tests); restore it from there for the
  next port.
- **One design per mode or area,** each probed against real emits of the new
  format before its sprint starts, so the design is written on what the emits
  hold, not on what the contract text suggests.
- **A triage before the examples.** Every shipped example and recipe is sorted by
  what the new format does to it before any is touched.
- **Examples rewritten, never converted.** Each example config is written afresh
  from the new emit's `init` proposal and the `ATLAS.md` guide the emit ships
  beside `run.duckdb` and `base.json`; the old config may be read for the lesson
  it taught, never edited into the new one. Each rebuilt emit is profiled on
  arrival with `uv run python tools/qa/emit_facts.py <emit_dir> --title T --out
  PAGE.md` (its version, branches, table census, and each type's tracked columns,
  capacity, gating, queue sharing and origins, read through the reader), and the
  config headers quote that page or a query on the emit. The headers speak to the person
  who downloaded the pack: which commit an emit was built at, what moved and what is left
  out on purpose go to [`qa/example-configs.md`](qa/example-configs.md). Each rewritten README and
  overlay is checked on its exports with `uv run python tools/qa/readme_sql.py
  --export CONFIG=X.duckdb [--export ...] [--corrupted CONFIG=Y.duckdb ...]
  --readme FILE.md`: every SQL block runs on the export its `-- on the <config>
  export` line names, a block with a leading `-- expect: no rows` line must
  return nothing, the table under a `Result:` line must be what the query above
  it returns, and every `table.column` prose token on an exported table must name
  its column, on any export given (`--names X.duckdb` gives one for its columns
  alone). A table under `Result on the corrupted extract:` is compared on the
  export of the corrupted emit, given by `--corrupted`. A printed number is right
  when the query's value rounds to it at the digits printed. The merge-gate matrix
  runs the same check on every curated export row, and on the corrupted emit's
  exports for a world that prints a corrupted result; the example guard refuses a
  query in a world's `README.md` or an overlay that neither expects no rows nor
  prints its result. Both tools are tested on synthetic
  emits and datasets before they meet real data.
- **A figure in a sentence has a query.** `docs/qa/page-numbers/<world>.sql` quotes each
  sentence of the world's pages, and each description of its configs, that states a figure or
  a claim the data can decide, with a query that must say the same;
  `tools/qa/page_numbers.py` runs them. The suite checks without data that no figure is
  without an entry and no entry without its sentence. The matrix runs the queries as each
  world's `page-numbers` row, and on a new emit
  `tools/qa/page_numbers_worlds.sh EMIT_ROOT OUT_DIR` exports every world once
  and prints what no longer holds. A lesson that fails there is a finding about the world, not a
  sentence to reword.
- **The names are read before a config is published**: a scan for engine words and one fresh
  reviewer (the export-config skill, § The names review; `tools/qa/naming_review.py`).
- **The merge-gate matrix run before the merge.** One command,
  `uv run python tools/merge_gate.py --work DIR --report DIR [--wrap CMD]`, runs
  every world under `docs/examples/` through `validate`, every mode (the curated
  config, else the unedited `init` proposal, else a bare base config), its curated
  `corrupt.yaml`, an every-operation corrupt config (`tools/every_operation.py`)
  and the source export of that corrupted bundle. Each export is gated by
  `tools/qa/run_gates.sh`, each export and stream profiled by
  `tools/qa/profile.py`, each config a world's `labels.yaml` lists under
  `unlabeled:` label-checked; every run's resident peak must stay under 4 GiB.
  Every measured step is bounded by `--step-timeout SECONDS` (default 1800, so a
  hung step releases the shared exclusive gate within half an hour): at the bound
  its whole process group is killed and its row is recorded `timeout`, not clean.
  The report carries each run's and its gates' resident peak and wall seconds.
  The scd2 and refs gates check only what is declared: a dimensional config's
  `scd: type2` tables; its `fk:` columns, and every reference the export's
  companion manifest states, in any mode. A gate with nothing declared exits 4
  and `run_gates.sh` prints `PASS(none-declared)` for it (scd2 on every source
  and base row and on a dimensional row without a Type-2 table; refs only where
  neither the config nor the manifest states an edge). The every-operation row's coverage counts the operations
  that injected at least one defect (read from its `defects.json`) beside those
  targeted, and names each targeted operation that injected nothing. It
  exits 0 only when every row is clean, and its report (`matrix.md`, `matrix.tsv`,
  profiles, the configs it wrote) is committed under `docs/qa/merge-gate/`.
  `--only WORLD[/ROW]` re-runs rows into an existing report: the re-run rows
  replace their own, every other row is kept, and the exit counts the merged
  table's not-clean rows.
- **Dataset packs rebuilt and uploaded before the merge.** The installed wheel pins
  its manifest's release asset URLs, so the rebuilt packs go to a new release,
  marked not-latest until the merge, and the manifest is restamped to them. The
  datasets workflow is skipped on the port branch while its packs carry the old
  format, which the port's reader refuses; the skip is removed with the restamp, so
  the merge PR runs the real `datasets get` and every printed command.

Three costs attend a re-vendor; only the third deserves thought, and the fixture
invariants exist so the first two cannot bury it (see
[`architecture/README.md`](architecture/README.md) § Inputs and fixtures):

| Cost | Contained by |
|---|---|
| Version-integer churn | The single version-literal authority; the never-valid sentinel for gate-negative tests |
| Sidecar-shape churn | The single fixture sidecar writer (`write_emit`, schema-validating) and column constructor (`prop_column`) |
| **Semantic churn** | Nothing — deliberately. A published ground truth that moves (a recipe's `impact` set, a genre reclassification) is the system reporting that the contract changed meaning, and that alarm stays loud |

---

## Note conventions

The `note` skill (Obsidian-backed) tracks findings, features, questions, retros, decisions, and research. Conventions:

- **`area` is required, one value per note.** Notes from this repo use **`export`** (or `cross-cutting` for a note that spans multiple areas). The area vocabulary is a controlled list sourced from the vault (`meta/note-areas.md`); the skill enforces it at creation. To add a finer-grained area, edit that vault file — not `cli.py`.
- **Tags are free-form and topic-only.** Run `note tags` before inventing a new tag — reuse existing ones. `kind`, `severity`, and `discovered-in` are structured fields — never duplicate them as tags. **Separator convention (enforced): tags use `-` only and must not contain `:`; property values (e.g. `discovered-in`) use `__` as the domain/topic separator, never `:`** (Obsidian renders colons as broken links).
- **Cross-note references go in the `related-notes` frontmatter field as wikilinks** (e.g. `"[[other-note]]"`). `note lint` validates that wikilinks resolve.
- **Slug references in prose must use the exact filename slug.** The skill does not lint prose; consistency is convention.

---

## Documentation Lifecycle

### Write (when designing architecture)

- The behaviour, and what an author writes and a consumer reads, exactly
- Where the idea lives and how its parts connect; no signatures, no code
- Non-obvious decisions and rationale
- Constraints (what we ruled out)
- Invariants (what must always hold)

### Prune (after implementation)

- Schema details → link to schema files
- Algorithm steps → link to code
- Examples → link to tests
- Delete anything code makes obvious

### Keep

- Rationale (why X over Y)
- Constraints (what's explicitly not supported)
- Invariants (rules that must hold)

---

## Folding Pending Information

Pending docs live at `docs/architecture/pending/<name>.md`. When a sprint that implemented a pending doc ships, the information in that doc is folded into the canonical architecture. The `/fold-pending` skill runs this process end to end; this section is the rationale behind it.

**Folding transfers information; it does not promote a file.** The pending doc was a temporary carrier — a single self-contained narrative written for design review. Post-implementation each unit of information has a correct home determined by who owns the contract now, not by where the pending file lived. Nothing "graduates": the pending file is deleted at the end.

Two steps are gated and must not be skipped:

1. **Verify delivery.** Everything the doc claims as shipped must exist in code with the matching contract. If any code is missing or partial, **STOP** and ask what to do.
2. **Re-voice and re-structure.** Folded information is rewritten from delta voice ("X now does Y", "we rejected W") into steady-state voice — a plain statement of current contract — and re-sorted out of the pending doc's narrative arc (Problem → Solution → design) into canonical contract sections (Boundary, Semantics, Invariants, Rationale, Boundaries). A reader who never saw the pending doc must read every folded sentence as settled contract, not proposal.

The deciding question per unit: *who owns this contract now, and where would an implementer or reviewer expect to find it?*

| Content | Destination |
|---|---|
| Semantics extending an existing subsystem | Merged into that subsystem's `docs/architecture/*.md` doc |
| A coherent new contract surface | Its own doc under `docs/architecture/<name>.md`; add to the README reading order |
| Rationale, constraints, invariants, boundaries still load-bearing | Kept (per Documentation Lifecycle § Keep) |
| Schema / field shapes the code restates | Deleted — link to the model |
| Normative or non-obvious algorithms | Kept — state the contract the code conforms to |
| Examples | Deleted — tests are the examples |
| Speculative / forward-notes | Resolved in Obsidian via `note status <slug> complete/answered` |

A large pending doc often **splits**: most sections merge into an existing arch doc, but a coherent subset (its own contract surface) is promoted to a sibling doc rather than buried. Make the split call explicitly before folding — "merge everything into the nearest existing doc" is the default failure mode.

A folded doc — merged or new — targets the canonical section spine in `.claude/skills/fold-pending/templates/canonical-arch-doc.md`. The pending doc carries Interface Contracts and example config in full because no code exists yet; folding prunes those to links.

Mechanical steps after the redistribution decision:

1. Write the new / merged content into its destination doc(s); update the `docs/architecture/README.md` reading order and status table.
2. Resolve Obsidian forward-notes for the shipped area (`note list --forward --area export`, then `note status … complete/answered`).
3. Delete the `pending/<name>.md` file.
4. Run `note lint` to catch broken `related-notes` wikilinks.

---

## Authoring Documentation

Export config is authored in YAML by non-Python users (CLAUDE.md § Audience). Author-facing documentation rests on two pillars, split by audience and by source-of-truth direction:

- **Recipes** — minimal, single-feature, domain-agnostic export configs, test-guarded against a fixture emit. The primary author-facing doc: an author learns a feature by reading the recipe that uses it. They live at `examples/recipes/<name>/` (streaming recipes nest under `examples/recipes/streaming/<name>/`) with paired tests in `tests/recipes/`, indexed by [`docs/recipes/README.md`](recipes/README.md). Authored via the [`/export-config`](../.claude/skills/export-config/SKILL.md) skill.
- **Model documentation** — the export-config Pydantic models carry the developer reference layer through the three-channel docstring convention (class / attribute / validator). See [`architecture/config-docstrings.md`](architecture/config-docstrings.md). There are deliberately **no field-level author-facing docs** — authors learn fields through recipes.

**Published worlds.** Every export config under `docs/examples/` carries a title and an overlay whose overview is written for the person who opens the data: who or what it is about, what happens over the period, how large it is, what to look at first. It quotes only counts queried from the export. An overlay several configs share is read beside different sets of tables, so its counts are of things ("6 drivers"), never of one export's rows; it names no table one of them lacks, and a SQL block in it carries its `-- on the <config> export` line. No title, overlay or description there uses the words of how the data was made (rule R7, `tests/recipes/test_example_configs.py`). Everything else in the generated README is forge's ([`architecture/companion-artifacts.md`](architecture/companion-artifacts.md) § The README).

**Direction of truth.** The config models are authoritative. Any author-facing schema or reference is generated from them, never hand-edited; arch docs link to the model, never restate fields (the duplicate-schema-in-prose anti-pattern).

**Process placement.** Authoring documentation lands *outside* the standard arch-design → sprint cycle, and is independent of folding (folding is unchanged):

- The **model-documentation** pillar lands incrementally by hand — a docstring pass whenever a config model is added or changed, gated by the convention test (`tests/config/test_docstring_convention.py`).
- **Recipe creation** is its own lifecycle step after a feature ships (design → sprint → implement → *create recipes*), warranting a sprint of its own only when the recipe set is large enough to merit one.

---

## Anti-Patterns

| Don't | Why |
|-------|-----|
| Duplicate schema in prose | Drifts from code |
| Write examples in docs | Tests are better examples |
| Keep stale documentation | Misleads future readers |
| Design without understanding | Premature abstraction |
| Delay design until a sprint needs it | Fragments coherent subsystems |
| Fold pending information by moving the file | Skips the redistribution and re-voicing steps; leaks proposal voice into canon |
| Redesign the base-format contract | It is external and vendored — adapt to its versions, never redefine |

---

## Traps in tests

- The nightly checks read the config language with tools that live outside this repo. A change to `init` or to the config language runs their self-tests before it lands.
- No base-format version is written out as a number in code or tests; compare with `SUPPORTED_BASE_FORMAT_VERSION` or the vendored contract.
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Tests run in shuffled order. Never fix the order (`-p no:randomly`): it hides a fixture that leaks state.

---

## Verifying Features

A feature is verified when its behavior is exercised by the conformance suite and the test suite, and `make check` is green (lint + typecheck + conformance + tests). Determinism, faithful reshaping, and version-gating are the invariants worth a dedicated test (CLAUDE.md § Key Invariants).

---

## Dataset QA round

A published dataset is judged in the fleet's **dataset QA round**, invoked from the ecosystem repo's `/dataset-qa` skill — two lenses: **mechanism QA** (intent-aware: does the export faithfully reshape what the bundle declares) and **realism QA** (intent-blind reviewers reading the output cold). Forge owns the export half of mechanism QA and is driven only through three stable entry points: `tools/qa/run_gates.sh` (the five mechanical gates — scd2, refs, trace, zero-row, determinism — on an example or, with `--dataset/--config/--bundle`, on a staged pack at any path, its companion manifest `<dataset stem>-<mode>-manifest.json` beside the dataset, without which refs reads `UNGATED`; `--base-date/--timezone` carry the anchor a pack of an anchorless emit was exported under into the determinism gate's re-export), `fabulexa-forge export`, and `fabulexa-forge compare` (dataset equality, or `--manifests` for the per-table row-count diff of a fresh render against the previously published one). Nothing else in the repo is a round-facing surface.

Forge triages every finding into one of four buckets: **config error** (fix the export config), **forge gap** (a reshape the grammar cannot express or a defect in the engine — a sprint), **inherited from emit** (the bundle itself carries it — handed to composite through the round, never patched here), or **faithful-and-dropped** (a true reshape of something not worth keeping — closed with a note). The expected-empty allowlist a gate consults lives beside the example's configs (`docs/examples/<example>/expected-empty.yaml`; see `tools/qa/zero_rows.py`); the row-count diff lives in the compare surface ([`architecture/compare.md`](architecture/compare.md) § The manifest row-count diff). The fleet vocabulary above is the round's; forge's own earlier tier A / tier B record stays as written in [`qa/data_qa-round.md`](qa/data_qa-round.md).

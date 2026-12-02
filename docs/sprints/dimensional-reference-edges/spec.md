# Sprint: dimensional-reference-edges

Sprint 2 of 3 of Doc 2's cut (`docs/sprints/dimensional-over-declared-types-cut.md`,
row 2, claims marked S2). Design: `docs/architecture/pending/dimensional-over-declared-types.md`
(cited as "the doc"; its claims are cited by number). The input contract is
`contract/base-format.md` (cited as "the contract").

## Purpose

The dimensional mode follows every reference the emit declares, any-kind references
included, and every foreign key closes over the rows its destination dimension
actually holds. An author can join an engine kind's fact to the dimension of the
record it is about (`fk` through `prop__subject`, with a `{column, kind}` path hop
when the target is ambiguous), split one type into several filtered dimensions and
get `NULL`, never a dangling key, where a fact's target is not in a dimension, and
export windowed an emit that carries any-kind references. A type-2 dimension
versions a tracked any-kind reference by its id, and refuses an identity sibling that
has no per-version value.

## Scope

**Capabilities touched:**
- derivations: the reference graph of `(column, kind)` hops (`ReferenceHop`), path
  finding, hint resolution and the reference-path relation over hops; the truncated
  tape carries any-kind references (`ref_kind__` projected, any-kind `ref_index__`
  re-derived, a tracked any-kind value split); the any-kind history split helper
- config: `PathHop` entries in `fk.path`, `fk.member_path`, `lookup.path`
- dimensional: `via: reference` FKs and `lookup` over any-kind hops; the slice-only
  hop check, `lookup`'s constancy gate and the windowing reading by hop; FK closure
  over the destination population for every FK form and surface; the SCD-2 id split
  and `Scd2TrackedSiblingRefused`; `SliceOnlyColumnRefused` over identity siblings;
  `KeyColumnsStable` / the delivery classifier reading identity siblings by their
  sibling's class and FKs into narrowed populations; the history grains' dead
  `property or ""` fallback removed
- reader: `ref_sibling_property`, the identity-sibling-to-property name rule
- test-infrastructure: the `dimensional` ledger area emptied (89 ids: `test_fk.py`,
  `test_lookup.py`, `test_windowing.py`); the derivations area's
  `test_reference_resolution.py` (10) and `test_truncated_records.py` (12) ids; the
  spanning dimensional config and its FK-validity gate test

**Not included:** sprint 3's `init` rebuild, the CLI `init` tests, the refs and trace
QA gates, and the five-gate run (claims 52–65, 69–71); claims 66–67 close in sprint 3
(this sprint leaves its own files compliant and the `dimensional` area empty). Other
modes' predicate coverage, the incremental driver's and playback's own ledgered tests
(they inherit the compile's changes; the doc's § What Doesn't Change). Architecture
docs other than the pending doc change at the doc's fold.

## Breaking Changes

- An FK into a dimension whose population is narrowed (a records `filter`, a
  `history_point` / `history_interval` / `membership` grain) renders `NULL` where the
  resolved target is outside that population (it rendered the target's key, which the
  dimension did not carry). Unfiltered records destinations compile unchanged.
- An `fk via: reference` or `lookup` path can now traverse an any-kind reference. A
  destination reachable through two target kinds of one any-kind column is refused as
  ambiguous without a hint (it was unreachable before). The `ReferencePathResolvable`
  messages take the doc's form (`no reference path for '{table}.{column}': {reason}`;
  ambiguity names each candidate path).
- A hint whose path ends on a kind other than the destination's is refused (it was
  silently accepted).
- `path` / `member_path` / `lookup.path` entries may be `{column, kind}` objects.
- On an `scd: type2` table a tracked any-kind reference reads per version as its id
  (it read the `<kind>:<id>` history text); a `ref_kind__` / `ref_index__` read whose
  sibling is tracked is refused (`Scd2TrackedSiblingRefused`; it stamped the slice
  value on every version).
- A read of `ref_kind__<p>` / `ref_index__<p>` whose sibling is `slice_only` is refused
  (`SliceOnlyColumnRefused`).
- `KeyColumnsStable` and the delivery classifier: `ref_kind__` / `ref_index__` are
  invariant iff their sibling is `constant` (`ref_kind__` was refused as unknown
  constancy; `ref_index__` beside an untracked or type-2 sibling counted invariant); an
  FK into a narrowed population varies unless that population is a records `filter`
  on horizon-invariant keys.
- The truncated records relation projects `ref_kind__<name>` (it dropped it) and
  re-derives an any-kind `ref_index__<name>` (it failed an assertion). Its format-13
  branches for an absent reference-target table and for an emit with no `history`
  table are removed: the contract puts every table in every emit.
- Internal API: `_collect_reference_columns`, `_find_all_reference_paths` and
  `_path_hint_to_cols` are replaced by `build_reference_graph`,
  `find_reference_paths`, `resolve_path_hint` and `resolve_reference_path`;
  `build_reference_path_sql` takes hops and no sidecar; `build_fk_expr` and the four FK
  builders take the destination `TableDecl` instead of its kind. No shims.

## Success Criteria

- [ ] Claims 1–26 and 41–46 each mapped to a test in the delivery check (or listed as
      a gap with its reason).
- [ ] `tests/port_ledger.yaml` has no `dimensional:` key; the 22 derivations ids of
      `test_reference_resolution.py` and `test_truncated_records.py` are gone; any
      other id that started passing is removed and listed in the phase report.
- [ ] The spanning config's FK-validity test passes from phase 3 on (gate 2).
- [ ] No file this sprint rebuilds or creates builds an emit other than through
      `write_emit` (claim 67's rule, for this sprint's files).
- [ ] `grep -nE 'property or ""' src/fabulexa_forge/exporters/dimensional/grains.py`
      is empty.
- [ ] `flock ~/.claude/handoffs/control2/gate.lock make check` green at every phase.

## Gates (every phase)

Run in order from the worktree; any non-zero exit is red. `P` is
`state.yaml:current_phase`, the phase being gated.

1. `uv run pytest tests/exporters/dimensional/test_spanning_fixture.py -q -p no:randomly`
   — the spanning fixture stays conformant (sprint 1's gate).
2. From phase 3: `tests/exporters/dimensional/test_spanning_fk_closure.py` — every
   non-`NULL` FK value of the spanning config's exports (full, DuckDB and CSV, and at
   horizons) is a key of its destination (claim 21, Principle #4). Created in phase 3.
3. Phase 4: no `dimensional` key in `tests/port_ledger.yaml` (claim 66's area clause).
4. `flock ~/.claude/handoffs/control2/gate.lock make check` — lint, mypy strict over
   `src`, the whole suite with the ledger in force (exactly CI's job).

**Read the gate before any commit:** make's own exit code (never a trailing `echo`'s)
and pytest's final summary line. Non-zero exit, any XPASS(strict), a stale-id
collection error, or a failed/error count is red; nothing commits on red, fixes
included; a fix commits only after a fresh gate on the fixed tree. Record make check's
summary line in the phase report. Every heavy run (full `make check`, full
`uv run pytest`) runs under the gate lock, with `run_in_background`; composite holds
the lock for 10+ minutes tonight, so expect waits. Targeted pytest of a few files
needs no lock.

## Rules for every agent of this sprint

- **Phase review reads the code.** Each phase review reads the phase's whole diff
  (`git diff` against the phase's starting commit) and, for every claim the phase
  serves (§ Phases, "Claims"), names the test that decides it with `path:line`, or
  states the gap. A review that has not opened the changed source is not a review.
- **Ledger edits.** A test rebuilt so it passes has its id removed from
  `tests/port_ledger.yaml`; a test deleted or renamed has its old id removed (a stale
  id fails collection). Only the step whose `files` lists `tests/port_ledger.yaml`
  edits it, for every file its phase touched. A ledgered test in another area that
  starts passing (XPASS strict) is removed and listed in the phase report (the doc's
  Decision 11).
- **Fixture rule.** Every emit is built with `_support.sidecar_builder.write_emit`
  from `TypeDecl` / `LifecycleDecl` / `EngineKindDecl` / `OriginDecl` declarations,
  the spanning fixture (`exporters.dimensional._spanning.write_dimensional_spanning`,
  witness rows in its module docstring) where it has the input, a test-local
  `write_emit` emit otherwise. No test writes a `run.duckdb` table or a `base.json`
  by hand; `_emit_fixtures.py`'s `_create_ddl` / `_table_spec` / `build_test_emit`
  and `recipes._recipe_fixture.build_recipe_emit` are not used by any file this
  sprint rebuilds. `write_emit` writes row values as given, so non-conformant rows
  (a dangling or forward reference, a corrupted history value) are written through
  it. A test whose subject is a deleted capability is deleted, never ledgered; a
  rebuilt test keeps its intent, renamed from the four-kind vocabulary
  (`actor`, `journey`, `discriminator`, …) to the declared types where its name
  carried it.
- **Version literal.** Never write a bare base-format version literal (e.g. `15`) in
  a test or source file; compare against `SUPPORTED_BASE_FORMAT_VERSION` or the
  vendored contract. `test_version_literal_hygiene` refuses it.
- **Layer direction.** `derivations/*` imports only the reader, `errors`, `_sql` and
  stdlib, never `config` or `exporters`; the hint entry is typed by `HopHint`.
- **rm.** Only a literal path typed out, or `"${VAR:?}"` of a variable set in the
  same command; never a command substitution, a path read from a file, or chained
  after another command.
- **Gate lock.** Every `make check`, full `uv run pytest` or full export run goes
  under `flock ~/.claude/handoffs/control2/gate.lock`. Never write
  `~/projects/leos_claude_starter` or anything under `~/projects/fabulexa_composite`.

## Decisions (planning)

1. **Phase order: tape, graph, closure, SCD-2 and windowing.** The closure's horizon
   claims (22, 26) need the tape's any-kind carriage and the any-kind edge; the
   windowing reading of an FK (46) needs the population.
2. **`HopHint` protocol in derivations.** Derivations never import config, so the hint
   entry is typed by shape and `PathHop` satisfies it with no conversion (the doc's
   contract named `PathHop`; corrected in place).
3. **One resolver, `resolve_reference_path`.** `fk`, `lookup`, the slice-only hop check
   and windowing each carried their own search-and-ambiguity copy; one function gives
   one `ReferencePathResolvable`.
4. **The point-in-time `member_path` joins through `build_reference_path_sql`.** One
   any-kind hop-join renderer, not a second inline one in `fk.py`.
5. **The tape's absent-target and no-`history` branches are removed, with their test.**
   Every table is present in every emit (contract § Required tables), so both are
   format-13 tolerances; `test_ref_index_absent_target_table_projects_null` tests the
   deleted branch and is deleted.
6. **The spanning fixture's order indices are corrected** (phase 1): creation order
   gives o03 index 1 and o02 index 2. No conformance check covers row order (contract
   line 1149), so sprint 1 did not catch it.
7. **History-grain `property or ""`: an assert, no new test.** Parse refuses a history
   grain without `property` (`SourceDecl.source_fields_match_grain`, tested in
   `tests/config/test_models.py`), so the fallback is unreachable and narrows exactly
   as sprint 1 narrowed the membership grain.
8. **The FK builders take the destination `TableDecl`.** The narrowing needs the
   destination's grain and predicates; both callers already hold the declaration.
9. **Identity siblings are read through `ref_sibling_property`.** `is_slice_only`
   stays as it is, because the tape, source and streaming read it unchanged. The
   dimensional checks and windowing map a sibling to its `prop__` through this one rule.
10. **One any-kind split helper; a value with no colon gives `NULL`.** The tape and the
    SCD-2 read share it; the doc left the corrupted-value case open (corrected in place).
11. **Phase-scoped gates read `current_phase`.** Gate 2 runs from phase 3 and gate 3
    in phase 4, so `gates.tests` stays one list.
12. **`test_fk.py` and `test_lookup.py` are migrated, not re-authored.** They keep
    their intent, fan out in parallel, and the new claims go into new files
    (`test_reference_edges.py`, `test_fk_closure.py`, `test_spanning_fk_closure.py`).
13. **The spanning config lives in `_spanning.py`.** Sprint 3's QA-gate run reuses it.

## Contracts

### Config — `config/models.py` (phase 2)

```python
class PathHop(StrictBaseModel):
    """One hop of a reference path along an any-kind reference, naming its target.

    A fixed reference column is written as a bare string; only an any-kind
    reference column takes this form, because its target kind varies per row
    and a path must say which declared target the hop follows. Both fields are
    non-empty strings (parse refuses an empty one).
    """

    column: str
    """The any-kind reference column (`prop__<name>`) on the hop's current kind."""

    kind: str
    """The kind the hop lands on; one of the column's declared `references_kinds`."""


# FkClause.path: list[str | PathHop] | None
# FkClause.member_path: list[str | PathHop] | None
# LookupClause.path: list[str | PathHop] | None
# Existing shape validators unchanged.
```

### Derivations — `derivations/reference_resolution.py` (phase 2)

The doc's § Interface Contracts → Functions — derivations, as corrected in place
(`HopHint`, `build_reference_path_sql` without `sidecar`), plus one resolver every
caller shares. Delete `_collect_reference_columns`, `_find_all_reference_paths` and
`_path_hint_to_cols`; `build_membership_edge_sql` and
`get_fork_path_from_sidecar` are unchanged.

```python
@dataclass(frozen=True)
class ReferenceHop:
    """One edge of the reference graph: a records column leading to one kind.

    Attributes:
        source_kind: The kind whose records table carries `column`.
        column: The `prop__<name>` reference column's sidecar entry.
        target_kind: The kind the hop lands on.
        kind_column: The row's per-row kind column (`ref_kind__<name>`) for an
            any-kind reference, whose value must equal `target_kind` for the hop
            to resolve; None for a fixed reference.
    """


class HopHint(Protocol):
    """An object hint entry, typed by shape (`PathHop` satisfies it)."""

    @property
    def column(self) -> str: ...

    @property
    def kind(self) -> str: ...


def build_reference_graph(sidecar: "Sidecar") -> Mapping[str, tuple[ReferenceHop, ...]]:
    """The emit's reference graph, from declared column attributes alone.

    Over records-category `prop__` columns: one hop per column carrying
    `references`; one hop per kind in the `references_kinds` of a column
    carrying `references_kind_column` (none for an empty list). Never reads
    data.

    Returns:
        Source kind -> its hops, in sidecar column order and, within one
        any-kind column, in `references_kinds` order. A kind with no reference
        column is absent.
    """


def find_reference_paths(
    from_kind: str,
    to_kind: str,
    graph: Mapping[str, tuple[ReferenceHop, ...]],
) -> list[tuple[ReferenceHop, ...]]:
    """Every non-cyclic hop sequence from `from_kind` to `to_kind`.

    A kind is visited at most once per path; two paths differ when any hop
    differs in column or in target kind.

    Returns:
        `[()]` when the kinds are equal; otherwise every path in breadth-first
        order; empty when none exists.
    """


def resolve_path_hint(
    path_hint: "Sequence[str | HopHint]",
    from_kind: str,
    destination_kind: str | None,
    sidecar: "Sidecar",
    context_label: str,
) -> tuple[ReferenceHop, ...]:
    """Resolve an author path hint to hops, validating each against the sidecar.

    As the doc's contract: a string fixed-reference entry hops to its
    `references`; a string any-kind entry only as the last entry with a
    destination, hopping to it; an object entry names an any-kind column and
    one of its `references_kinds`.

    Raises:
        ExportError: An entry is not a reference column on its current kind; an
            object entry names a fixed reference; an object kind, or a final
            string hop's destination, is not in the column's `references_kinds`;
            a string any-kind entry is not last or has no destination; the path
            ends on a kind other than `destination_kind`. Messages take the
            `ReferencePathResolvable` form `no reference path for
            '{context_label}': {reason}`.
    """


def resolve_reference_path(
    from_kind: str,
    to_kind: str,
    path_hint: "Sequence[str | HopHint] | None",
    sidecar: "Sidecar",
    context_label: str,
) -> tuple[ReferenceHop, ...]:
    """ReferencePathResolvable, once for every caller (fk, lookup, windowing).

    With a hint: `resolve_path_hint(path_hint, from_kind, to_kind, ...)`;
    search is not run. Without: `find_reference_paths` over
    `build_reference_graph(sidecar)`; exactly one path is returned.

    Raises:
        ExportError: `no reference path for '{context_label}': {reason}` — no
            path; several paths (the reason names every candidate, each hop as
            `prop__<x>` for a fixed hop or `prop__<x>→<kind>` for an any-kind
            one); or any `resolve_path_hint` refusal.
    """


def build_reference_path_sql(
    fork_path: str,
    anchor_kind: str,
    hops: "Sequence[ReferenceHop]",
    terminal_projection: str,
) -> str:
    """The reference-path relation: one resolved value per anchor record.

    One LEFT JOIN per hop on the target's `record_id` and, for an any-kind
    hop, the previous row's `kind_column` equal to the hop's `target_kind`.
    Fan-out-free; a broken chain resolves NULL; zero hops project off the
    anchor's own row.

    Returns:
        A complete SELECT producing (record_id, resolved), no ORDER BY.

    Raises:
        ExportError: `terminal_projection` is neither 'record_id' nor 'prop__<p>'.
    """
```

### Derivations — `derivations/properties.py` (phase 1)

```python
def split_any_kind_history_value(value_expr: str) -> tuple[str, str]:
    """Split a tracked any-kind reference's history value into kind and id.

    The contract's `<kind>:<id>` form, split at the first colon (a kind never
    contains one). Shared by the truncated tape and the SCD-2 per-version read
    so the split cannot drift.

    Args:
        value_expr: A VARCHAR SQL expression holding the history value.

    Returns:
        (kind_expr, id_expr): VARCHAR SQL expressions — the text before and
        after the first colon; both NULL when the value is NULL or holds no
        colon.
    """
```

### Derivations — `derivations/truncated_tape.py` (phase 1)

`build_truncated_records_sql(sidecar, fork_path, kind, at_sim_time) -> str` — same
signature; behaviour per the doc's § Any-kind references on the truncated tape (as
corrected): `ref_kind__<name>` projected verbatim beside a `constant` or `slice_only`
sibling; beside a tracked one, `split_any_kind_history_value` over the as-of value
gives `ref_kind__` (kind) and `prop__` (id, `TRY_CAST` to the column type); an
any-kind `ref_index__<name>` re-derived per row against the truncated spine of the
kind its `ref_kind__` names (one LEFT JOIN per listed kind, each conditioned on the
kind, the matched `record_index` taken from the one that matches), typed `NULL` for an
empty `references_kinds`. The absent-target-table branch and the recorded trail's
no-`history` branch are removed. The truncated sidecar view is unchanged.

### Dimensional — `exporters/dimensional/fk.py`, `lookup.py`, `windowing.py` (phase 2)

- `build_reference_fk_expr`: hops from `resolve_reference_path(anchor_kind,
  destination kind, fk.path, …)`; SQL from `build_reference_path_sql`.
- `build_point_in_time_membership_fk_expr`: `member_path` through
  `resolve_path_hint(member_path, anchor_kind, None, …)`; the member kind is the
  last hop's `target_kind` (the anchor kind when empty); the member identity comes
  from `build_reference_path_sql(..., terminal_projection="record_id")` joined on the
  grain's `record_id` — one hop-join renderer, no second inline one.
- `check_fk_slice_only`: walks `ReferenceHop`s, checking
  `is_slice_only(sidecar, hop.source_kind, hop.column.name)`.
- `lookup.py`: `_resolve_lookup_hops` and `check_lookup_temporal_safety` take hops
  from `resolve_reference_path` (zero hops for a self lookup); constancy is read on
  each hop's `column` on its `source_kind`.
- `windowing._reference_fk_variance`: hops from `resolve_reference_path`; a hop
  varies unless its `column` is `constant` or `history_tracked: false`.

### Dimensional — `exporters/dimensional/populations.py` (phase 3)

```python
def fk_destination_population_sql(
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
) -> str | None:
    """The population an FK into `destination` closes over.

    The distinct `record_id`s of the destination's grain relation, composed
    through the reader relations the destination's own compile uses
    (`build_records_relation_sql` with its `filter`; `build_history_relation_sql`
    with `property` and `value` for history_point, `property` alone for
    history_interval; `build_membership_relation_sql` with `property` and
    `where`), reading base tables by name so a truncated-tape compile's shadow
    wrap substitutes into it. A history or membership destination's `property`
    is parse-required (asserted, as the grain builders do).

    Args:
        sidecar: The open emit's sidecar (the tape's view under a truncated
            compile).
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.

    Returns:
        `SELECT DISTINCT "record_id" FROM (...)`, or None for an unfiltered
        records grain (any `scd`), whose population is the whole kind.

    Raises:
        ExportError: A predicate column's type is not one the typed-literal
            renderer recognizes (propagated).
        TableNotFoundError: A relation's table is absent (propagated).
    """
```

### Dimensional — `exporters/dimensional/fk.py` (phase 3)

`build_fk_expr`, `build_reference_fk_expr`, `build_membership_fk_expr_on_records`,
`build_membership_fk_expr_on_membership` and `build_point_in_time_membership_fk_expr`
take `destination: TableDecl` in place of `target_kind: str` (the kind is
`destination.source.kind`); `columns.build_column_expr` and
`validation.validate_table` pass the `TableDecl` they already hold. Each builder
narrows the resolved `record_id` to `fk_destination_population_sql(...)` before
`_dispatch_fk_surface` projects the elected surface: a target outside the population
is `NULL`. When the population is None, no narrowing is composed and the SQL is
byte-identical to the unnarrowed edge's (claim 18). For the point-in-time form the
narrowing applies to the owner the deterministic `LIMIT 1` pick resolved (pick, then
admit), not to the candidates. Alias names stay namespaced by the output column.
`_guard_fk_columns` (engine.py) is unchanged (Decision 22).

### Dimensional — `exporters/dimensional/grains.py` (phase 3)

`build_history_point_sql` and `build_history_interval_sql` assert `source.property is
not None` (parse requires it: `SourceDecl.source_fields_match_grain`, tested by
`tests/config/test_models.py::test_history_without_property_raises` and
`::test_history_interval_without_property_raises`) and pass it; no `or ""` fallback.

### Reader — `reader/records_columns.py` (phase 4)

```python
def ref_sibling_property(column_name: str) -> str | None:
    """The `prop__<name>` an identity sibling column follows.

    Pure name rule, the inverse of `ref_index_sibling` for both sibling
    prefixes.

    Args:
        column_name: A records-category column name.

    Returns:
        `prop__<name>` for `ref_index__<name>` or `ref_kind__<name>`; None for
        any other name.
    """
```

### Dimensional — `exporters/dimensional/validation.py` (phase 4)

```python
def check_scd2_tracked_sibling_refused(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce Scd2TrackedSiblingRefused (the doc's Decision 13).

    No-op unless `table_decl.scd == "type2"`. For each value read of the
    column that a type-2 table admits (`from`, the `derived` value renderings
    value_map / timestamp / date_parse / decimal / json_precision, and
    `date_ref`'s source), refuse a `ref_index__<p>` or `ref_kind__<p>` whose
    sibling `prop__<p>` is `history_tracked: true`. Runs in `validate_table`'s
    per-column loop right after `check_scd2_column_mode_supported`; reads only
    the sidecar.

    Raises:
        ExportError: "column '{name}' on table '{table}': {source} is the
            identity sibling of tracked property '{prop}' and has no
            per-version value on an scd: type2 table; project '{prop}' here, or
            read {source} on a type-1 dimension or a records fact".
    """
```

`check_slice_only_column_reads` and `check_slice_only_filter_keys`: a read naming
`ref_index__<p>` or `ref_kind__<p>` is refused when `ref_sibling_property` gives a
`slice_only` `prop__<p>`; the message is `slice_only_refusal_message` naming the
identity column and then its sibling (Decision 20). `is_slice_only` itself is
unchanged (the truncated tape, source and streaming keep reading it as today).

### Dimensional — `exporters/dimensional/scd.py` (phase 4)

`build_scd2_column_expr_flag`: a tracked source column carrying
`references_kind_column` reads per version as the id part of
`split_any_kind_history_value` over the versioned value, cast to the column type
(claim 41); every other path unchanged. History grains still project `history.value`
verbatim (claim 51).

### Dimensional — `exporters/dimensional/windowing.py` (phase 4)

- `_source_variance`: a records column for which `ref_sibling_property` gives
  `prop__<p>` is invariant iff `prop__<p>` is `temporal_class: constant`; otherwise
  `"reads identity sibling of '<p>', which is not constant"` (a type-2 read no longer
  excuses it). `origin`, `origin_number`, `record_index` (set once) and `join_index`
  on a membership grain stay invariant.
- `_channel_variance` for an `fk` column: when
  `fk_destination_population_sql(...)` for its destination is not None, the channel
  varies (`"the target may enter the destination's population later"`) unless the
  destination is a records grain every one of whose `filter` keys is invariant by
  `_source_variance`; otherwise the existing reading (reference hops; membership
  forms) applies.

## Phases

### Phase 1: Any-kind references on the truncated tape
**Delivers:** the truncated records relation carries any-kind references; the shared
history split helper.
**Claims:** 24, 25.
**Demo:** opens the spanning fixture's tape at two horizons (before 20, and between 20
and 60) and prints `records__engine__decision` and `records__engine__queue` there:
`ref_kind__subject` / `ref_index__subject` beside the constant subject; q02's
`ref_kind__head` / `prop__head` / `ref_index__head` split from `order:o03` at T=30
and `customer:k02` at the slice; the relation's column list equals the truncated
sidecar's.
**Steps:** `source → author (fixture + 4 files) → author (1 file + ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/derivations/truncated_tape.py` |
| Modify | `tests/exporters/dimensional/_spanning.py` |
| Modify | `tests/exporters/dimensional/test_spanning_fixture.py` |
| Modify | `tests/exporters/dimensional/test_contract_columns.py` |
| Modify | `tests/exporters/dimensional/test_grains.py` |
| Modify | `tests/exporters/dimensional/test_membership_edges.py` |
| Modify | `tests/derivations/test_truncated_records.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-reference-edges/demos/phase_1_tape_any_kind.py` |

**Fixture correction** (first author step; Decision 6): the spanning fixture gives
o03 (created 20) `record_index` 2 and o02 (created 25) index 1, against the contract's
creation order (§ Dense record index; contract line 1149: no conformance check catches
it), so a horizon in [20, 25) would hold a non-dense index prefix. Make o03 index 1 and
o02 index 2, list `records__order` rows in creation order (o01, o03, o02), and update
every `ref_index__` naming them (p02's `ref_index__shipment` → 2; x02's
`ref_index__subject` → 1) and the module docstring. Update only the assertions of
`test_spanning_fixture.py`, `test_contract_columns.py`, `test_grains.py` and
`test_membership_edges.py` that cite those indices or that row order; run the four
files and gate 1 green before the next step.

**Tests** (`tests/derivations/test_truncated_records.py`, rebuilt on `write_emit`;
remove its 12 ids from the ledger):
- Rebuild the existing cases with their intent: rows created after T excluded;
  identity, `record_index`, `origin`, `origin_number` verbatim; `active` /
  `deactivated_at` horizon-rendered; a tracked property reconstructed and
  `TRY_CAST`; a constant property verbatim; a `slice_only` property dropped
  (renamed from `..._discriminator_kept`: a constant sibling property kept); the
  recorded trail; a fixed `ref_index__` re-derived (intact, NULL, dangling, a target
  created after T); the column list agrees with the truncated sidecar; the
  self-referencing kind and the two-kind cycle under the shadow wrap.
- Delete `test_ref_index_absent_target_table_projects_null` (its subject, an absent
  target table, cannot occur at format 15; Decision 5).
- Claim 24: beside a constant any-kind reference, `ref_kind__` verbatim and
  `ref_index__` the target's `record_index` in the kind the row names (x01 → customer
  k01 = 0; x02 → order o03 = 1), `NULL` when the target has no spine row at T (a
  test-local emit whose referrer names a record created after T).
- Claim 25: beside a tracked any-kind reference (q02's `head`), at T=30 `ref_kind__head
  = 'order'`, `prop__head = 'o03'`, `ref_index__head = 1`; at T=70
  `customer` / `k02` / 1; q01 (head NULL) all three `NULL`; a corrupted value with no
  colon (test-local emit) all three `NULL`.
- Beside a `slice_only` any-kind reference (test-local, as
  `engine__booking.rebooked_to`): `prop__` dropped, `ref_kind__` verbatim,
  `ref_index__` re-derived from the verbatim pair; an empty `references_kinds` gives a
  typed `NULL` `ref_index__`.
- `split_any_kind_history_value` evaluated over a scratch in-memory relation: kind and
  id; NULL; no colon; an id containing a further colon keeps it.

### Phase 2: The reference graph of hops
**Delivers:** reference edges over `(column, kind)` hops; `PathHop` hints; `fk via:
reference`, the point-in-time `member_path`, `lookup`, the slice-only hop check and the
windowing hop reading all resolve through one resolver.
**Claims:** 1–13.
**Demo:** exports the spanning fixture (DuckDB) with `dim_customer`, `dim_order`, and
`fact_decision` over `engine__decision` with `customer_key: fk {to: dim_customer, via:
reference, path: [prop__subject]}` and `order_key` through `[{column: prop__subject,
kind: order}]`; prints x01 → k01's key / NULL and x02 → NULL / o03's key; shows the
no-hint config refused naming both candidate paths; a `fact_parcel` FK to `dim_order`
through the parent link.
**Steps:** `source → migrate (fan-out, 2 files) → author (2 files) → author (1 file + ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/derivations/reference_resolution.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/lookup.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Modify | `tests/exporters/dimensional/test_fk.py` |
| Modify | `tests/exporters/dimensional/test_lookup.py` |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Modify | `tests/config/test_models.py` |
| Create | `tests/exporters/dimensional/test_reference_edges.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-reference-edges/demos/phase_2_reference_edges.py` |

**Tests:**
- `test_fk.py` (migrate, all 43 tests on `write_emit`, intent kept; error-message
  matches move to the `no reference path for '…'` form; four-kind names renamed).
- `test_lookup.py` (migrate, all 30 tests on `write_emit`, intent kept; same message
  move).
- `test_reference_resolution.py` (author): its reference-graph tests rewritten for
  the new API — claim 1 (one hop per `references` column, one per listed kind, none
  for an empty list; built with no data read: the graph of a sidecar whose
  `run.duckdb` is absent); claim 4 (zero-hop for equal kinds; every non-cyclic path,
  breadth-first, paths differing by column or kind); claim 2 (an any-kind hop
  resolves only where `ref_kind__` matches, `NULL` otherwise); claim 3 (one row per
  anchor over any-kind hops); `resolve_path_hint` accept/refuse cases for claims 7–9;
  zero-hop and multi-hop `build_reference_path_sql`; the invalid terminal refusal.
  The seven `build_membership_edge_sql` tests stay as sprint 1 left them. Old ids
  removed from the ledger.
- `tests/config/test_models.py` (author): claim 10 — `PathHop` with a missing field or
  an extra field refused at load; an entry that is neither string nor object refused;
  the mixed list `[{column, kind}, prop__x]` parses on `fk.path`, `fk.member_path`,
  `lookup.path`.
- `test_reference_edges.py` (author, spanning fixture unless noted): claim 5 (x01 →
  k01's key, x02 → `NULL` through `path: [prop__subject]` to `dim_customer`); claim
  6 (no hint: refused, the message names `prop__subject→customer` and
  `prop__subject→order, prop__customer`); claim 7 (string `prop__subject` last
  accepted to `dim_customer`; refused to a destination outside `references_kinds`);
  claim 8 (string any-kind entry not last refused; in a `member_path` refused; the
  `PathHop` form of each accepted); claim 9 (`PathHop` on fixed `prop__customer`
  refused; `PathHop.kind` outside `references_kinds` refused); claim 11 (lookup of
  `segment` across the constant `subject` hop resolves; across the tracked
  `engine__queue.head` refused naming `prop__head`); claim 12 (a test-local emit: a
  `slice_only` reference on the kind reached through an any-kind hop refused by the
  slice-only hop check, naming it); claim 13 (`fact_parcel` FK to a `dim_order`
  through `prop__shipment` resolves p01→o01's key; `lookup` of the constant
  `customer` across the link resolves o01's customer); a hint ending on the wrong
  kind refused. Remove every id of `test_fk.py` and `test_lookup.py` and the ten
  `test_reference_resolution.py` ids from the ledger.

### Phase 3: FK closure over the destination population
**Delivers:** every FK form and surface closes over its destination's population;
the history grains' fallback removed; the spanning config and its FK-validity gate.
**Claims:** 14–23, 26.
**Demo:** exports the spanning fixture with `dim_staff_courier` (`origin: listed`),
`dim_agency_courier` (`origin: "arrives:agency"`), `dim_gold_customer`
(`prop__state__loyalty: gold`) and `fact_order` with an FK into each; prints o01/o02 →
r01's staff key and agency `NULL`, o03 → staff `NULL` and r02's agency key, o02's
gold-customer key `NULL`; then a two-window windowed export completing, with
`ref_kind__subject` at each horizon.
**Steps:** `source → author (1 file) → author (2 files + ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/populations.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/columns.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Create | `tests/exporters/dimensional/test_fk_closure.py` |
| Modify | `tests/exporters/dimensional/_spanning.py` |
| Create | `tests/exporters/dimensional/test_spanning_fk_closure.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-reference-edges/demos/phase_3_fk_closure.py` |

**Tests:**
- `test_fk_closure.py` (spanning fixture unless noted): claim 14 (filter on `origin`:
  `NULL` outside, key inside); claim 15 (filter on `prop__state__loyalty`: k01 (gold)
  in, k02 out); claim 16 (`scd: type2` dim with a filter: closes over the filtered
  records); claim 17 (`history_point`, `history_interval` and `membership` grain
  destinations close over their distinct record ids); claim 18 (into an unfiltered
  records dim the compiled SQL equals the SQL compiled with no narrowing — compare
  against a destination with no filter on the same kind, the population helper
  returning None); claim 19 (`via: membership` on a records grain, on a membership
  grain, and the point-in-time `as_of` form, each `NULL` for a target outside the
  destination's filter); claim 20 (`record_index` and a `presentation_id` FK — a
  test-local emit with `presentation_keys` — `NULL` where the `record_id` FK is);
  claim 23 (a test-local emit whose elected key is duplicated only on records outside
  the destination's `filter` still raises `ElectedKeyDuplicate` on that FK).
- `_spanning.py`: add `spanning_dimensional_config() -> DimensionalConfig` (a
  `keys` block electing `record_index` for customer and courier; the dims above plus
  `dim_customer`, `dim_order`; `fact_order`, `fact_parcel`, `fact_decision` with the
  phase-2 any-kind FK), documented in the module docstring for sprint 3's gate run.
- `test_spanning_fk_closure.py` (gate 2): claim 21 (export to DuckDB and to CSV; for
  every FK column, every non-`NULL` value is a value of the destination's key column —
  read back from the written output); claim 22 (compile over the truncated tape at
  T=30 and at the slice: the same property per horizon, through the fixed `courier`
  edge and the any-kind `subject` edge); claim 26 (a windowed export of the config
  over two windows completes, and the engine kind's truncated relation at each
  horizon carries `ref_kind__subject`).
- Remove any XPASS id from the ledger (none expected; list any in the report).

### Phase 4: SCD-2 and windowing over identity siblings
**Delivers:** the SCD-2 id split and `Scd2TrackedSiblingRefused`;
`SliceOnlyColumnRefused` over identity siblings; the windowing reading by sibling class
and population; `test_windowing.py` rebuilt; the `dimensional` ledger area empty.
**Claims:** 41–46.
**Demo:** a type-2 `dim_queue` over `engine__queue` projecting `prop__head` prints q02's
versions (`o03`, then `k02`); adding `{name: head_kind, from: ref_kind__head}` is
refused with the remedy; `window_delivery_class` printed for a fact keyed on
`ref_kind__subject` (append), a fact with an FK into `dim_gold_customer` (upsert) and
into `dim_staff_courier` (append); `KeyColumnsStable` refusing a key on an FK into
`dim_gold_customer`.
**Steps:** `source → author (1 file) → author (3 files + ledger)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/records_columns.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Modify | `tests/exporters/dimensional/test_windowing.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Modify | `tests/exporters/dimensional/test_validation.py` |
| Modify | `tests/reader/test_records_columns.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/dimensional-reference-edges/demos/phase_4_scd2_windowing.py` |

**Tests:**
- `test_windowing.py` (author: rebuilt off `build_recipe_emit` onto the spanning
  fixture or test-local `write_emit` emits, every existing case kept by intent with
  its column renamed for the declared types; the literal-relation cases unchanged):
  plus claim 43 (`ref_kind__subject` / `ref_index__subject` in a `key` admitted beside
  the constant `subject`; `ref_index__head` refused beside the tracked `head`); claim
  45 (`origin`, `origin_number`, `record_index` in a records `key` admitted;
  `join_index` in a membership `key` admitted); claim 46 (FK into a dim filtered on
  `origin` or a constant property: invariant, its table `append`; into a dim filtered
  on `prop__state__loyalty` or `active`, or into a `history_interval` dim: varies —
  refused in a `key` by `KeyColumnsStable`, table delivered `upsert`). Remove its 43
  ids from the ledger.
- `test_scd.py`: claim 41 (type-2 over `engine__queue`: q02's `prop__head` per
  version is `o03` then `k02`; the current version equals the records column); claim
  42 (`from: ref_index__head`, `derived: value_map` over `ref_kind__head`, and a
  `date_ref` over a tracked sibling each raise `Scd2TrackedSiblingRefused` before any
  SQL — monkeypatch-free: the refusal comes from `validate_table` — naming table,
  column and `prop__head` with the remedy; `ref_index__courier` on a type-2 table
  (sibling constant) reads per record).
- `test_validation.py`: claim 44 (`from: ref_index__<p>`, `from: ref_kind__<p>`, a
  filter key on each, and a `key` column reading one, refused by
  `SliceOnlyColumnRefused` naming the identity column and its `slice_only` sibling —
  on a fixed reference and on an any-kind one, test-local emits).
- `tests/reader/test_records_columns.py`: `ref_sibling_property` for both prefixes
  and for a non-sibling name.
- Gate 3: `tests/port_ledger.yaml` has no `dimensional` key.

## What Doesn't Change

- The compile's two tiers, grain set, column modes, SCD-2 reconstruction and value
  elections; the date dimension, supplements, writers, companion artifacts.
- `ElectedKeyDuplicate` and `_guard_fk_columns` (Decision 22): the guard checks the
  destination kind's whole identity relation.
- `dim_identity_relation_at_end_sql`, `resolve_fk_surface`, `_dispatch_fk_surface`.
- `find_membership_table`, `check_member_kind_declared`, `build_membership_edge_sql`
  and the membership grain (sprint 1).
- `is_slice_only` and `build_truncated_sidecar`; the source and streaming slice-only
  policing.
- History grains project `history.value` verbatim, a tracked any-kind reference's
  `<kind>:<id>` included (claim 51).
- `init.py` (sprint 3), the QA gates, other modes, the incremental driver and
  playback (they inherit the compile).
- The single-branch guard and its message.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/config/models.py` | `PathHop`; `path` / `member_path` / `lookup.path` take `str \| PathHop` |
| `src/fabulexa_forge/derivations/reference_resolution.py` | `ReferenceHop`, `HopHint`, graph, path finding, hint and path resolution over hops; old helpers deleted |
| `src/fabulexa_forge/derivations/properties.py` | `split_any_kind_history_value` |
| `src/fabulexa_forge/derivations/truncated_tape.py` | any-kind carriage; dead format-13 branches removed |
| `src/fabulexa_forge/exporters/dimensional/fk.py` | hops; one resolver; PIT member path through the path relation; population narrowing; `destination: TableDecl` |
| `src/fabulexa_forge/exporters/dimensional/lookup.py` | hops through the one resolver |
| `src/fabulexa_forge/exporters/dimensional/populations.py` | `fk_destination_population_sql` |
| `src/fabulexa_forge/exporters/dimensional/columns.py` | pass the destination `TableDecl` |
| `src/fabulexa_forge/exporters/dimensional/grains.py` | history grains assert `property` |
| `src/fabulexa_forge/exporters/dimensional/validation.py` | pass the destination; `check_scd2_tracked_sibling_refused`; slice-only over identity siblings |
| `src/fabulexa_forge/exporters/dimensional/scd.py` | tracked any-kind id split per version |
| `src/fabulexa_forge/exporters/dimensional/windowing.py` | hop reading (P2); sibling-class and population reading (P4) |
| `src/fabulexa_forge/reader/records_columns.py` | `ref_sibling_property` |
| `tests/derivations/test_truncated_records.py` | rebuilt on `write_emit`; claims 24–25 |
| `tests/exporters/dimensional/test_spanning_fixture.py`, `test_contract_columns.py`, `test_grains.py`, `test_membership_edges.py` | P1: assertions citing the corrected order indices |
| `tests/derivations/test_reference_resolution.py` | reference-graph tests on the new API; claims 1–4, 7–9 |
| `tests/config/test_models.py` | claim 10 |
| `tests/exporters/dimensional/test_fk.py` | rebuilt on `write_emit` |
| `tests/exporters/dimensional/test_lookup.py` | rebuilt on `write_emit` |
| `tests/exporters/dimensional/test_reference_edges.py` | new: claims 5–9, 11–13 |
| `tests/exporters/dimensional/test_fk_closure.py` | new: claims 14–20, 23 |
| `tests/exporters/dimensional/_spanning.py` | P1: order indices in creation order; P3: `spanning_dimensional_config` |
| `tests/exporters/dimensional/test_spanning_fk_closure.py` | new (gate 2): claims 21, 22, 26 |
| `tests/exporters/dimensional/test_windowing.py` | rebuilt on `write_emit`; claims 43, 45, 46 |
| `tests/exporters/dimensional/test_scd.py` | claims 41, 42 |
| `tests/exporters/dimensional/test_validation.py` | claim 44 |
| `tests/reader/test_records_columns.py` | `ref_sibling_property` |
| `tests/port_ledger.yaml` | 89 dimensional + 22 derivations ids removed; `dimensional` key gone |
| `docs/sprints/dimensional-reference-edges/demos/phase_{1..4}_*.py` | one demo per phase |

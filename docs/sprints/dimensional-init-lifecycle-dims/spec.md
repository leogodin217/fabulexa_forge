# Sprint: dimensional-init-lifecycle-dims

Sprint 4 of Doc 2's cut (`docs/sprints/dimensional-over-declared-types-cut.md`).
Design: `docs/architecture/pending/dimensional-over-declared-types.md` § `init`
proposal, Decision 25 (cited below as "the doc").

## Purpose

`init`'s `dim_<T>` stub stops proposing its type's lifecycle columns and is type-2
only when a column it does propose is tracked, so an author who exports the
proposal unedited gets one row per record on a dimension whose only tracked
columns were its lifecycles (security-logs' `dim_host`: 756,968 versions for 121
hosts before), and reads each lifecycle's states from its journey fact.

## Scope

**Capabilities touched:**
- dimensional: init-dim-stub-omits-lifecycle-columns, init-type2-over-proposed-columns
- test-infrastructure: five-gate-run-init-emit-tracked-property

**Not included:**
- Version boundaries of an `scd: type2` table still span every tracked column of
  its kind, projected or not (`docs/architecture/dimensional.md` § SCD-2 wide
  reconstruction; `scd.py` `_collect_tracked_props`). A type-2 table on a type that
  also runs a lifecycle still versions at each lifecycle change. Listed for control
  as a finding; not this sprint.
- Fact stubs (`fact_<T>`) keep their lifecycle columns (Decision 2 below).
- The journey fact's `NULL`-state creation row stays (the doc, § `init` proposal).

## Breaking Changes

- `fabulexa-forge init`'s output changes: a `dim_<T>` stub no longer lists
  `state__<L>` / `run__<L>` (`entered__<L>` was already omitted as `slice_only`),
  and a dimension whose only tracked columns are lifecycle or reference columns
  is proposed `scd: type1`, `key: [id]`, with its edge candidates. No config an
  author wrote changes meaning: `init` output is a proposal, and a type-2 table
  over lifecycle columns is still accepted when an author writes it.
- The stub's `scd` comment wording changes (below). No test pins it.

## Decisions

1. **Lifecycle columns are read from the sidecar's `engine_written`**
   (`lifecycle_state`, `lifecycle_run`, `lifecycle_entered`), not from a name
   prefix or from the lifecycles registry. Reason: the per-column sidecar entry is
   authoritative for the emit (Principle #10); the three enum values are the
   contract's, so naming them in `init` is mode-definitional, and conformance's
   own table of them is private.
2. **The exclusion applies to dimension-role stubs only.** The ruling names the
   `dim_<T>` stub; a fact is never type-2, so a records fact's lifecycle columns
   cost one value per record and give the current state. Applied by role, not by
   "is a type", so a dimension-role engine kind follows the same rule (engine
   kinds run no lifecycles, so nothing changes for them on that account).
3. **Type-2 is decided over the proposed columns, literally.** Reference columns
   are never proposed, so a dimension whose only tracked columns are lifecycle or
   reference columns is type-1 and carries its candidates. On the spanning fixture
   this turns the commented `engine__queue` stub (tracked only through its
   any-kind `head`) type-1, with its `courier`, `head` and `waiters` candidates.
   Reason: the ruling's wording; the old stub was type-2 over a column it did not
   project. Claim 62 (a type-2 stub carries no candidate) still holds, on
   `dim_courier` and `dim_depot`.
4. **The `slice-only-column-omitted` notice for `entered__<L>` stays.** The
   slice-only check runs before the lifecycle exclusion, so the notice list is
   unchanged and claim 57's notice test keeps its expected list. Reason: least
   change; the notice remains true and tells the author why the column would be
   refused if added.
5. **No extra comment pointing to the journey facts.** They are written right
   after the dim stub. Only the `scd` reason comment changes, to stay true:
   `scd: type2  # proposal: a proposed column is history_tracked`,
   `scd: type1  # proposal: no proposed column is history_tracked`, section label
   `type-2 dim (a proposed column is history_tracked)`.
6. **The five-gate run's `init` emit gains a tracked author property.** `member`
   (dimension, lifecycle `tier`) was type-2 only through `tier`, so the rule makes
   `dim_member` type-1 and `_assert_type2_versions` would fail. `member` gets
   `prop__plan` (VARCHAR, `history_tracked: true`, `temporal_class: tracked`),
   `m01` going `basic` → `plus` at 20 s, `m02` `basic` from 10 s, with their
   `history` rows. `dim_member` stays type-2 over `plan`, and `m01` has two
   versions. The assertion is kept unchanged. Prototyped at planning on the
   baseline with the rule patched in: both runs pass all five gates.
7. **One phase, no steps.** One source file and two test files, all reading the
   same small surface.
8. **The measure is the demo.** The "before" figures were measured at planning
   on the baseline (below); the demo prints the "after" on the worktree's code
   and asserts it.

Measured at planning, spanning fixture, `init`'s unedited proposal exported to
DuckDB, versions per record = rows / distinct `id`:

| dim | before (baseline `d63a5be`) | after (rule patched in) |
|---|---|---|
| `dim_customer` | type-2, 3 rows / 2 records = 1.50 | type-1, 2 / 2 = 1.00 |
| `dim_courier` | type-2, 4 / 2 = 2.00 | type-2, 4 / 2 = 2.00 |
| `dim_depot` | type-2, 2 / 1 = 2.00 | type-2, 2 / 1 = 2.00 |

The gate-run emit's `dim_member`: type-2 at 1.50 before; type-1 at 1.00 under the
rule without Decision 6; type-2 with `m01` at two versions with it.

## Success Criteria

- [ ] A `dim_<T>` stub proposes no column the sidecar marks `engine_written`
      `lifecycle_state`, `lifecycle_run` or `lifecycle_entered`; a `fact_<T>` stub
      still proposes `state__<L>` and `run__<L>`.
- [ ] A dimension stub is type-2 exactly when a proposed column is tracked:
      `dim_customer` and the `engine__queue` stub type-1; `dim_courier`,
      `dim_depot` type-2.
- [ ] The newly type-1 stubs carry their candidates; type-2 stubs still carry none.
- [ ] The unedited proposal still loads and exports to DuckDB and CSV (claim 64).
- [ ] `tests/qa/test_run_gates.py` passes both runs, and the `init_proposal` run's
      type-2 assertion holds unchanged.
- [ ] `make check` green with the port ledger in force.

## Contracts

All in `src/fabulexa_forge/exporters/dimensional/init.py`. Private helpers; their
docstrings state the behaviour. No new public API.

```python
#: The contract's `engine_written` values of a type's lifecycle columns
#: (`prop__state__<L>`, `prop__run__<L>`, `prop__entered__<L>`); a dimension stub
#: proposes none of them (the doc, Decision 25).
_LIFECYCLE_ENGINE_WRITTEN: frozenset[str] = ...


def _proposed_columns(
    sidecar: Sidecar, kind: str, notice_sink: NoticeSink
) -> list[ColumnSpec]:
    """The payload and presentation columns a kind's records stub proposes.

    In sidecar column order, less `slice_only` columns (one
    `slice-only-column-omitted` notice each, naming kind and column), reference
    columns (offered as candidates instead) and, on a dimension-role kind, every
    column whose `engine_written` is in `_LIFECYCLE_ENGINE_WRITTEN` (the journey
    facts carry the lifecycle). The slice-only check comes first, so a
    `slice_only` lifecycle column still gives its notice. Called once per stub:
    its notices are emitted once.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        notice_sink: Receiver for the slice-only notices.

    Returns:
        The proposed column entries.
    """


def _is_type2(sidecar: Sidecar, kind: str, proposed: Sequence[ColumnSpec]) -> bool:
    """Whether a kind's records stub is proposed `scd: type2`.

    A dimension-role kind one of whose proposed columns is `history_tracked`;
    never a fact-role kind. A dimension tracked only through lifecycle or
    reference columns is type-1.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        proposed: The stub's proposed columns (`_proposed_columns`).

    Returns:
        True for a type-2 stub.
    """


def _records_stub(
    sidecar: Sidecar,
    kind: str,
    name_entry: str,
    hops: Sequence[ReferenceHop],
    collections: Sequence[str],
    origins: Mapping[str, OriginEntry],
    proposed: Sequence[ColumnSpec],
) -> list[str]:
    """The records-grain stub of one type or engine kind, uncommented.

    Changed: takes the stub's proposed columns (computed once by its caller)
    instead of a notice sink, and decides `scd` with `_is_type2` over them. The
    `scd` comment reads `proposal: a proposed column is history_tracked` or
    `proposal: no proposed column is history_tracked`.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind name.
        name_entry: The stub's `name` value, with any trailing comment.
        hops: The kind's reference-graph hops.
        collections: The kind's collection property names.
        origins: The kind's origin registry; empty for an engine kind.
        proposed: The stub's proposed columns (`_proposed_columns`).

    Returns:
        The stub's lines, from `- name:` on.
    """
```

`_type_section` and `_engine_kind_section` each compute `_proposed_columns` once
and pass it to `_records_stub` (and `_type_section` to `_is_type2` for its label,
`type-2 dim (a proposed column is history_tracked)`). `generate_init_config`'s
signature is unchanged; its docstring's records-stub paragraph says a dimension
is type-2 when a proposed column is tracked and that a dimension stub proposes
none of its type's lifecycle columns. The module docstring is unchanged.

## Phases

### Phase 1: Dimension stubs without lifecycle columns

**Delivers:** the rule in `init`, its tests, and the gate-run emit's tracked
property.
**Demo:** over the spanning fixture, `init`'s proposal has no lifecycle column on
any `dim_` stub, `dim_customer` type-1, `dim_courier` / `dim_depot` type-2, both
journey facts active; exported unedited to DuckDB, it prints each dim's scd,
rows, records and versions per record, and asserts the "after" column of the
table above.
**Contracts:** `_LIFECYCLE_ENGINE_WRITTEN`, `_proposed_columns`, `_is_type2`,
`_records_stub` (and their two callers).
**Steps:** none (single implementer)

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/dimensional/init.py` |
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `tests/qa/test_run_gates.py` |
| Create | `docs/sprints/dimensional-init-lifecycle-dims/demos/phase_1_lifecycle_dims.py` |

**Tests** (`tests/exporters/dimensional/test_init.py`; claims 53, 57, 62 of the
doc):
- `test_dimension_with_a_tracked_column_is_type2`: parametrize on `dim_courier`
  and `dim_depot` only (a tracked capacity / booking column proposed); docstring
  cites claim 53 as amended.
- New: `dim_customer`, tracked only through lifecycle `loyalty`, is `scd: type1`,
  `key: [id]`, no `valid_from` / `valid_to`, columns `[id, origin, segment]`.
- New: the commented `engine__queue` stub, tracked only through its any-kind
  reference `head`, is `scd: type1` and carries its candidates (the `courier`
  `fk`, the `head_customer_id` `fk`, the `head` correlation and `head_kind`, the
  `waiters` membership `fk`).
- `test_customer_dim_proposes_payload_columns_less_slice_only`: rewrite to claim
  57 as amended: `dim_customer` proposes `segment` and none of
  `state__loyalty`, `run__loyalty`, `entered__loyalty` (by name or by `from`).
- New: no active `dim_` stub's column reads a lifecycle column — checked against
  the sidecar's `engine_written`, over every dim stub of the spanning fixture.
- New: `fact_order` (a fact type running `fulfilment`) still proposes
  `state__fulfilment` and `run__fulfilment`, each from its `prop__` column; the
  local emit's `ticket` likewise for `triage` and `billing`.
- `test_type2_stub_carries_no_edge_candidate`: parametrize on `courier` and
  `depot` (still type-2); `courier` keeps the reference and collection the
  docstring names.
- `test_slice_only_columns_each_notice_once_in_sidecar_order`: unchanged, and
  must still pass (Decision 4: notices emitted once each).
- `test_unedited_proposal_loads_and_exports` (both formats),
  `test_proposal_is_deterministic`, `test_every_candidate_parses_and_carries_no_target_key`:
  unchanged, must pass.

**Tests** (`tests/qa/test_run_gates.py`): Decision 6's `plan` property on
`member` (declaration, records values, `history` rows); module docstring updated
(`member`'s stub is type-2 over `plan`, and versions `m01` twice).
`_assert_type2_versions` unchanged. Both parametrized runs pass all five gates.

**Existing tests that must still pass:** `tests/test_cli_init.py`,
`tests/exporters/test_keys_init.py` (both pass with the rule patched in at
planning), the spanning fixture's own tests, the whole suite under `make check`.

## What Doesn't Change

- `scd.py` and the versioned-intervals derivation: version boundaries stay the
  union of every tracked property's changes (the Not included finding).
- The journey fact stub (`_journey_fact_stub`): same columns, key and `NULL`-state
  rows.
- Config validation: a type-2 table over `prop__state__<L>` written by an author
  still loads and exports (the doc's Configuration example).
- Candidate shapes (`_reference_candidates`, `_membership_candidates`), names,
  order, collisions and the `keys` block.
- `docs/examples/security-logs/dimensional.yaml`: authored, not `init` output.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/dimensional/init.py` | Dim stubs omit lifecycle columns; type-2 over proposed columns; proposed columns computed once per stub; `scd` comment wording |
| `tests/exporters/dimensional/test_init.py` | Claims 53, 57, 62 tests updated; new type-1, candidate, lifecycle-exclusion and fact-keeps-lifecycle tests |
| `tests/qa/test_run_gates.py` | `member` gains tracked `plan` so `dim_member` stays type-2 |
| `docs/sprints/dimensional-init-lifecycle-dims/demos/phase_1_lifecycle_dims.py` | Demo: the proposal's dims and their versions per record |

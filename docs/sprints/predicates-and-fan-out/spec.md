# Sprint: predicates-and-fan-out (S1 cut, sprint 1: S3, the junction split by role, the fan-out bug)

## Purpose

One predicate grammar, checked against the emit's declarations, in every mode: an author
writes `where` on every unit (dimensional's `filter` and `value` are gone), can select NULL
(`[null]`) and a complement (`{not_in: …}`), gets a load-time error naming the declared
values when a value is outside its domain, splits a junction by role
(`where: {elem__role_name: driver}`), and a `via: membership` foreign key no longer repeats a
fact row when its owner holds one member in several membership rows.

Design: `docs/architecture/pending/lifecycle-selection-and-predicates.md` ("the doc"). The
cut: `docs/sprints/lifecycle-selection-and-predicates-cut.md`. This spec gives contracts,
phases and tests; the doc gives the semantics and the reasons. Do not restate the doc;
cite its sections.

## Scope

**Capabilities touched:**
- config grammar: `PredicateValue` forms (`[null]`, `[a, null]`, `{not_in: …}`) and the
  bare-`null` refusal; dimensional `SourceDecl.where` on every grain, `filter` / `value`
  retired; `fk.where` gains `member__<f>__…` keys.
- rendering authority: `IS NULL`, list with `null`, the complement.
- selection spine: the shared value checks (domain, castability, selects-nothing), one
  error name each in every mode; the outside-domain notice retired; the disjointness
  gate's form rule.
- source / streaming: element and member columns as `where` keys on junctions, membership
  events sources and membership streams.
- dimensional: `where` per grain (records columns; `value` on both history grains;
  element, member and owner-constant columns on membership); plan-time castability; the
  membership edge one row per (owner, member).
- published configs, recipes, the export-config skill: the rename.

**Not included (cut):** `state` and everything over lifecycles, `StateColumnAsWhereKey`
(Claim 10, cut decision 1), the journey grain, `init` (sprint 2); `via: value` (sprint 3);
the corrupter's `Target.where` (S4); canonical architecture docs (the fold after sprint 3).

## Breaking Changes

- **Dimensional `source.filter` and `source.value` are removed** (control's ruling: no
  alias, no shim). A config using either fails at load: "renamed: write `where: {…}`" /
  "renamed: write `where: {value: …}`". Every published dimensional config and recipe is
  rewritten in Phase 1; output is unchanged.
- **The manifest's `config` echo of every dimensional export moves** (doc Decision 26):
  each table's `source` loses `filter` and `value`; a table that wrote `filter: F` carries
  `where: F`, one that wrote `value: V` carries `where: {value: V}`. Source, base and
  stream outputs do not move.
- **An out-of-domain predicate value is refused at load** (`PredicateValueOutsideDomain`)
  in source, streaming and dimensional, where it drew the `predicate-value-outside-domain`
  notice and shipped an empty unit at exit 0. The notice code no longer exists.
- **`SourceWhereValueUncastable` and `StreamWhereValueUncastable` become one
  `PredicateValueUncastable`**, raised at load in dimensional too (it failed inside DuckDB
  at render).
- **A bare `null` predicate value is refused at parse time** (doc Decision 8); no mode
  accepted one before, so nothing that loaded stops loading on this account.
- **A `via: membership` foreign key over an owner holding one member in several rows**
  yields one row where it yielded one per row (doc § 9). No published config has one
  (probe 0e2632b); the shipped test pinning the old count is inverted.

## Success Criteria

- [ ] Every published dimensional config, recipe and the export-config skill spell
      `where`; `filter` / `value` refused with the new spelling named.
- [ ] Every `PredicateValue` form parses, refuses its malformed shapes at the entry's
      path, and renders through `render_predicate_condition` alone (Claims 2-4).
- [ ] One value check in every mode: domain, numeric bounds, castability, selects-nothing,
      with the doc § 4 message (Claims 5-9).
- [ ] The events-source gate decides by the form rule (Claim 36).
- [ ] Two junctions over one collection split by `elem__role_name` hold disjoint rows
      whose union is the collection, in source, streaming and dimensional (Claim 12).
- [ ] `where: {value}` on `history_interval` narrows after interval formation (Claim 31);
      on `history_point` it exports today's bytes (Claim 32).
- [ ] The membership edge yields one row per (owner, member) on the probe's fixture
      (8 -> 6, 10 -> 6, distinct-member mutant killed) (Claim 26).
- [ ] Sprint-end compare: every published table byte-identical; only the six dimensional
      manifests differ, exactly by the echo move; peaks under 4 GiB (Claims 1, 28, 35).
- [ ] Every claim of this sprint maps to a deciding test (evidence.md); CI green.

## Contracts

Signatures and docstrings; the doc § Interface Contracts is the fuller statement and
wins on any wording difference. No default parameters on new functions; Pydantic `None`
defaults are absence detection on optional author fields (Principle 7's accepted form).

### Phase 1: the rename

```python
# src/fabulexa_forge/config/models.py
class SourceDecl(StrictBaseModel):
    """The grain source binding for one dimensional output table."""

    grain: Literal["records", "history_point", "history_interval", "membership"]
    kind: str
    property: str | None = None
    where: dict[str, PredicateValue] | None = None
    """Row predicate over the grain's own row (doc § 2): records columns on
    records; `value` (the only key) on history_point and history_interval;
    element, member and (Phase 3) owner-constant columns on membership."""

    @model_validator(mode="before")
    @classmethod
    def retired_fields_named(cls, data: object) -> object:
        """Refuse `filter` and `value` with the new spelling.

        Raises:
            ValueError: "`filter` is renamed: write `where: {…}`" /
                "`value` is renamed: write `where: {value: …}`".
        """

    @model_validator(mode="after")
    def source_fields_match_grain(self) -> Self:
        """`property` required on history/membership grains and forbidden on
        records; on a history grain `where` has exactly the key `value`.

        Raises:
            ValueError: a history grain's `where` names a key other than
                `value`, or `property` is missing / present against the grain.
        """
```

```python
# src/fabulexa_forge/exporters/dimensional/grains.py — behaviour change only
def build_history_interval_sql(...) -> str:
    """...unchanged, plus: a `where: {value: X}` keeps the intervals whose
    value X selects, AFTER the versioned-intervals derivation formed them over
    the whole series, so a kept interval ends at the series' next change
    whatever that value is (doc Decision 24). Renders through
    render_predicate_condition against the interval's VARCHAR value."""
```

Every other reader of `source.filter` / `source.value` (validation, windowing, scd,
populations, grains' records and history_point arms, the slice-only key check) reads
`source.where`, with today's behaviour.

### Phase 2: grammar and the shared value checks

```python
# src/fabulexa_forge/config/models.py
class NotIn(StrictBaseModel):
    """The complement of a positive predicate value (doc § 1). `{not_in: X}`
    selects exactly the rows X does not, NULL rows included unless X lists
    `null`. X is a scalar or a non-empty duplicate-free list of scalars and at
    most one `null`; never a bare null, never another NotIn, never empty."""

    not_in: "PositiveValue"


PositiveValue: TypeAlias = Annotated[
    str | list[str | None], AfterValidator(_reject_malformed_predicate)
]
PredicateValue: TypeAlias = PositiveValue | NotIn
"""Every predicate's value on every surface. A bare null (also a key written
with no value) is refused at the entry's path with "write `[null]` to select
NULL"; an empty list, a repeated element (two nulls included), `{not_in: []}`
and a nested not_in are refused at the entry's path."""
```

```python
# src/fabulexa_forge/_sql.py
def render_predicate_condition(
    column: str, value: "PredicateValue", sql_type: str, alias: str | None
) -> str:
    """Scalar `=`, `[null]` `IS NULL`, list `IN`, list with null
    `(… IN (…) OR … IS NULL)`, `{not_in: X}` `(<X's condition>) IS NOT TRUE`.
    A scalar and a list without null render byte-for-byte as today. The form
    is read from the value alone, never a list's length or the column.

    Raises:
        ExportError: `sql_type` is not a type render_typed_literal recognizes.
    """
```

```python
# src/fabulexa_forge/exporters/selection_spine.py
@dataclass(frozen=True)
class DeclaredDomain:
    values: tuple[str, ...] | None
    minimum: float | None
    maximum: float | None
    described_as: str


def declared_domain(sidecar: "Sidecar", table: "TableSpec", column: str) -> DeclaredDomain | None:
    """The declared domain of one column of a records or membership table (doc
    § 4 rows sprint 1 owns): `prop__<p>` (enum_domains, numeric min/max),
    `origin`, `ref_kind__<p>`, `member__<f>__kind`, a roles collection's
    `elem__lifecycle`. None for a column with no declaration. Replaces the
    kind-keyed resolver; reads the sidecar only, never rows."""


def history_value_domain(sidecar: "Sidecar", kind: str, prop: str) -> DeclaredDomain | None:
    """The domain a history grain's `where: {value}` checks against: the
    property's own records-column declaration (enum_domains, min/max)."""


@dataclass(frozen=True)
class TypedPredicate:
    elements: frozenset[object]
    """Typed non-null elements of the positive value (of a not_in's inner
    value), plus None when it lists null."""
    complement: bool


def predicates_disjoint(a: TypedPredicate, b: TypedPredicate) -> bool:
    """No row satisfies both (doc § 6 form rule): two positives share no
    element; a positive and a not_in: every element of the positive is in the
    not_in's; two not_ins: never."""


def check_predicate_value(
    value: "PredicateValue", domain: DeclaredDomain | None, sql_type: str, location: str
) -> TypedPredicate:
    """The one value check of every mode: cast every non-null element (inside
    not_in too), check it against the domain's values and bounds; null is
    never checked.

    Raises:
        PredicateValueUncastable: an element does not cast to `sql_type`.
        PredicateValueOutsideDomain: an element is outside the values or
            bounds; message per doc § 4 (location, element, what the domain
            is, its first 40 values with the remainder counted, the difflib
            close match at its default cutoff).
        PredicateSelectsNothing: a not_in whose inner value covers every value
            of a closed domain and null.
    """
```

`WhereEntry.value` becomes `PredicateValue`; `WhereEntry.typed_values` becomes
`typed: TypedPredicate`. Retired: `PREDICATE_VALUE_OUTSIDE_DOMAIN`,
`notice_values_outside_domain`, `check_where_values_declared`,
`where_predicate_elements`, dimensional `check_predicate_values_declared` and every
per-mode outside-domain message helper.

```python
# src/fabulexa_forge/errors.py — replacing SourceWhereValueUncastable / StreamWhereValueUncastable
class PredicateValueUncastable(ExportError):
    """A predicate element does not cast to its column's declared type; every mode, at load."""

class PredicateValueOutsideDomain(ExportError):
    """A predicate element is outside its column's declared domain; every mode, at load."""

class PredicateSelectsNothing(ExportError):
    """A not_in over a closed domain excludes every value and NULL."""
```

Callers: source `_resolve_where_selection` / `_resolve_unit_where`, streaming
`_resolve_stream_where` / `resolve_stream_selection`, dimensional validation over every
grain's `where`, `fk.where` and `derived.elapsed.other_where`. The location string is
the config path (`source.tables[<name>].where.<key>`, `streams[<name>].where.<key>`,
`dimensional.tables[<name>].source.where.<key>`, `…columns[<col>].fk.where.<key>`). The
gate (`_common_disjoint_where_column`) calls `predicates_disjoint` on `WhereEntry.typed`.

### Phase 3: keys on membership units

```python
# src/fabulexa_forge/exporters/selection_spine.py
@dataclass(frozen=True)
class WhereEntry:
    key: str
    side: Literal["owner", "membership"]
    """`owner`: a records column of the subject (owner) kind, read through the
    spine's parent lookup; `membership`: a column of the membership row itself
    (`elem__<f>`, `member__<f>__kind`, `member__<f>__id`)."""
    source_column: str
    sql_type: str
    value: "PredicateValue"
    typed: TypedPredicate


def membership_row_conditions(entries: "tuple[WhereEntry, ...]", alias: str | None) -> list[str]:
    """The `side == "membership"` entries rendered through
    render_predicate_condition over the membership row, AND-joinable beside the
    owner spine semi-join. Empty when there are none."""
```

- Source `_gate_where_key` / streaming `_resolve_stream_where`: on a membership unit,
  `elem__<f>`, `member__<f>__kind`, `member__<f>__id` of the membership table resolve
  with `side="membership"`, no class gate (doc Decision 18); structural columns
  (`fork_path`, `record_id`, `join_index`, `joined_sim_time`, `left_sim_time`) stay the
  mode's unresolved-key error; owner keys keep the creation-constant gate.
- The junction render, the membership events-source arm and the membership stream apply
  `membership_row_conditions` to the membership rows / membership events.
- Dimensional membership grain: `where` admits element and member columns and the
  owner's creation-constant records columns (semi-joined through the spine);
  `MembershipOwnerWhereNotConstant(ExportError)` for an owner key that is not
  constant. `fk.where` (`_resolve_where_columns`) admits `member__<f>__kind` /
  `__id` beside `elem__<f>`.

### Phase 4: the membership edge

```python
# src/fabulexa_forge/derivations/reference_resolution.py
def build_membership_edge_sql(
    fork_path: str,
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    where_predicate: "Mapping[str, PredicateValue]",
) -> str:
    """One row per (owner, resolved member). Rows narrow to the member kind and
    `where_predicate`; a repeated join_index (corrupted bundle) first reduces to
    the least member id among its passing copies (as today); rows naming one
    member then collapse to one carrying its least join_index as the edge's
    order; distinct members still yield one row each, in that order.

    Returns:
        SELECT (record_id, join_index, resolved), unique on (record_id,
        resolved). No ORDER BY.

    Raises:
        ExportError: as today.
    """
```

## Phases

Every phase: the implementer and reviewer run `pre-commit run --files <touched>`; the
gate below runs shuffled (never `-p no:randomly`) and its pytest summary line is read
before any commit; a phase that adds or renames a test file also runs
`uv run pytest -q tests/test_version_literal_hygiene.py tests/test_retired_format13_names.py`.
Every behaviour change has a fixture test (`tests/_support/sidecar_builder.py`,
`write_emit`) and a mutant killed by an assertion: the mutant edits a copy, or edits the
file and restores it, proven by `cmp` against the committed file. The phase note records
the gate's minutes, the mutants and their killing assertions, and the findings opened and
closed. Each phase appends its visible changes to
`~/.claude/handoffs/s1-design/for-fold/predicates-and-fan-out.md` (outside the repo).

### Phase 1: The rename

**Delivers:** `SourceDecl.where` on every grain; `filter` / `value` refused with the new
spelling; `where: {value}` on `history_interval` (Claim 31) and `history_point`
(Claim 32's bytes half); every published dimensional config, recipe, the recipes index
row and the export-config skill rewritten; the recipe directory renamed (cut decision 7).
**Demo:** a fixture emit; a `history_point` `where: {value}` export equals the pre-rename
bytes (the demo embeds the expected digest computed from the same fixture with today's
`value:`, captured once at phase start); a `history_interval` `where: {value: v}` keeps
the `v` intervals with their full spans; `filter:` refused with the new spelling.
**Contracts:** Phase 1 above.
**Steps:** `source → migrate (fan-out, 15 files) → author (1 file)`. The source step first captures the Claim 32 digest (sprint decision 4) before any edit.
**Gate (about 4 min):** `~/.claude/handoffs/control2/gate uv run pytest -n 6 -q tests/config tests/exporters/dimensional tests/recipes tests/incremental tests/playback tests/qa/test_merge_gate.py tests/test_notices.py tests/test_cli_init.py`, plus the hygiene pair (a test file is renamed).
**Estimate:** 30 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/populations.py` |
| Modify | `docs/examples/nhs/dimensional.yaml` |
| Modify | `docs/examples/saas-billing/dimensional.yaml` |
| Modify | `docs/examples/security-logs/dimensional.yaml` |
| Modify | `examples/recipes/derived-elapsed/config.yaml` |
| Modify | `examples/recipes/derived-elapsed-interval/config.yaml` |
| Rename | `examples/recipes/dim-type1-filter-split/` -> `examples/recipes/dim-type1-where-split/` (`config.yaml`, `expect.yaml`; header and comment reworded) |
| Modify | `docs/recipes/README.md` (the recipe's row and the line-194 `source.filter` wording only; cut decision 7) |
| Modify | `.claude/skills/export-config/SKILL.md` (every dimensional `filter` / `value` spelling and the line-775 sentence; cut decision 7) |
| Modify | `tests/config/test_models.py` |
| Modify | `tests/_support/dimensional_export.py` |
| Modify | `tests/exporters/dimensional/_spanning.py` |
| Modify | `tests/exporters/dimensional/test_corrupted_bundle.py` |
| Modify | `tests/exporters/dimensional/test_export_dimensional.py` |
| Modify | `tests/exporters/dimensional/test_fk_closure.py` |
| Modify | `tests/exporters/dimensional/test_grains.py` |
| Modify | `tests/exporters/dimensional/test_grains_failfast.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Rename | `tests/exporters/dimensional/test_scd2_source_filter.py` -> `tests/exporters/dimensional/test_scd2_source_where.py` |
| Modify | `tests/exporters/dimensional/test_selection.py` |
| Modify | `tests/exporters/dimensional/test_validation.py` |
| Modify | `tests/exporters/dimensional/test_windowing.py` |
| Modify | `tests/qa/test_merge_gate.py` |
| Modify | `tests/test_notices.py` |
| Create | `tests/exporters/dimensional/test_where_per_grain.py` |
| Create | `docs/sprints/predicates-and-fan-out/demos/phase_1_rename.py` |

**Tests:**
- `filter: {...}` and `value: x` each refused at parse with the new spelling named; a
  records `where` loads; a history grain `where` with a key other than `value` refused.
- `history_point` `where: {value: [a, b]}` exports the bytes `value: [a, b]` exported
  (digest captured from the pre-rename tree on the same fixture, recorded in the test as
  a literal with a comment naming the capture commit).
- `history_interval` `where: {value: v}`: a series a -> v -> b -> v keeps two intervals,
  each ending at the next change (b, and the series' end); mutant: narrow before forming
  the intervals (the first kept interval then stretches over b) — killed.
- Records `where` keeps today's behaviour (every migrated test green unedited in intent).
- Recipes: `tests/recipes` passes with the renamed directory (the recipe runner globs).
- Existing tests that must still pass: the whole gate set.

### Phase 2: Predicate grammar and the shared value checks

**Delivers:** the `[null]` / `[a, null]` / `{not_in: …}` forms and their parse rules;
the rendering authority's new forms; `check_predicate_value` in every mode (source,
streaming, dimensional `where`, `fk.where`, `other_where`), the notice retired, the
per-mode uncastable errors merged, dimensional castability at load; the events-source
gate's form rule (Claims 2-9, 36; Claim 9 for `where` domains; Claim 32's check half).
**Demo:** one fixture emit; a source state table split by X and by `{not_in: X}` over a
column with NULLs and (on a corrupted copy, `mutate_cells`) a value outside the domain:
the two tables partition the rows, NULL and the defective row each in exactly one; a
typo'd value refused with the same error name and message shape in source, streaming
and dimensional; `{not_in: [a, null]}` vs `[a]` passes the gate, `[a, null]` vs
`[b, null]` refused.
**Contracts:** Phase 2 above.
**Steps:** `source → migrate (fan-out, 14 files) → author (5 files)`.
**Gate (about 5 min):** `~/.claude/handoffs/control2/gate uv run pytest -n 6 -q tests/test_sql.py tests/test_notices.py tests/test_cli_corrupted_bundle.py tests/config tests/reader/test_relations.py tests/exporters tests/playback tests/incremental tests/recipes`, plus the hygiene pair.
**Estimate:** 45 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/reader/relations.py` |
| Modify | `tests/test_notices.py` |
| Modify | `tests/test_cli_corrupted_bundle.py` |
| Modify | `tests/exporters/dimensional/test_selection.py` |
| Modify | `tests/exporters/dimensional/test_validation.py` |
| Modify | `tests/exporters/source/test_where_plan.py` |
| Modify | `tests/exporters/source/test_windowed_event_log.py` |
| Modify | `tests/exporters/streaming/test_bounded_engine.py` |
| Modify | `tests/exporters/streaming/test_notice_sink.py` |
| Modify | `tests/exporters/streaming/test_selection.py` |
| Modify | `tests/exporters/streaming/test_corrupted_bundle.py` |
| Modify | `tests/playback/test_shaped_supplements.py` |
| Modify | `tests/playback/test_stream_head.py` |
| Modify | `tests/playback/test_stream_render.py` |
| Modify | `tests/playback/_stream_config.py` |
| Modify | `tests/test_sql.py` |
| Create | `tests/config/test_predicate_value.py` |
| Create | `tests/exporters/test_predicate_checks.py` |
| Create | `tests/exporters/test_predicate_modes.py` |
| Create | `tests/exporters/source/test_events_gate_forms.py` |
| Create | `docs/sprints/predicates-and-fan-out/demos/phase_2_grammar_and_checks.py` |

**Tests:**
- Parse (`test_predicate_value.py`, Claim 4): `[null]`, `[a, null]`, `{not_in: a}`,
  `{not_in: [a, null]}` accepted; bare `null`, a key with no value, a commented-out value
  (YAML text), `{not_in: null}`, `[]`, `[a, a]`, `[null, null]`, `{not_in: []}`,
  `{not_in: {not_in: a}}`, `{not_in: a, x: b}` refused at the entry's path; the bare-null
  message says "write `[null]` to select NULL".
- Render (`test_sql.py`, Claim 2): each form's exact SQL; scalar and list text equal to
  the pre-sprint literals already in the file (unchanged assertions).
- Complement (`test_predicate_modes.py`, Claim 3): on a fixture with values a, b, NULL
  and a corrupted copy with an out-of-domain value, for every positive X the rows of X
  and of `{not_in: X}` partition the table in source, streaming and dimensional;
  mutant: render `not_in` as `NOT (…)` (drops NULL rows) — killed.
- Checks (`test_predicate_checks.py`, Claims 5-9): an enum, origin, `ref_kind__`,
  `member__<f>__kind`, `elem__lifecycle` element outside refused, inside `not_in` too;
  `null` never refused; a declared value no row holds legal; numeric below `min` / above
  `max` refused, inside accepted; uncastable refused; message text (location, element,
  domain description, first 40 values + "and N more", difflib match; same input same
  text); `{not_in: [every value, null]}` refused `PredicateSelectsNothing`, without
  `null` accepted. Mutant: skip elements inside `not_in` — killed.
- Every mode (`test_predicate_modes.py`, Claims 5, 7): one typo'd value raises
  `PredicateValueOutsideDomain` in source, streaming and dimensional (records `where`,
  `fk.where`, `other_where`, history `where: {value}` reading the property's domain);
  dimensional uncastable raises at load, before any SQL runs.
- Gate (`test_events_gate_forms.py`, Claim 36): the doc's four pairs; scalars and lists
  without null give today's verdict (a pair table carried over from `test_where_plan.py`).
  Mutant: compare plain element sets ignoring `complement` — killed.
- Migrated: every notice assertion becomes the error assertion with the same element and
  unit; tests that used an out-of-domain value only to get an empty unit use a declared
  value no row holds.

### Phase 3: Keys on membership units

**Delivers:** `elem__<f>`, `member__<f>__kind`, `member__<f>__id` as `where` keys on
source junctions, source membership events sources and membership streams; owner
creation-constant keys on the dimensional membership grain
(`MembershipOwnerWhereNotConstant`); `member__` spellings in `fk.where`; structural
membership columns refused (Claim 12).
**Demo:** a fixture trip-binding collection with roles driver and rider; two source
junctions, two membership streams and two dimensional membership tables split by
`elem__role_name`: each pair disjoint, union equal to the collection; an owner tracked
key on the dimensional membership grain refused.
**Contracts:** Phase 3 above.
**Steps:** `source → author (7 files)`.
**Gate (about 4 min):** `~/.claude/handoffs/control2/gate uv run pytest -n 6 -q tests/config tests/exporters/source tests/exporters/streaming tests/exporters/dimensional tests/playback`, plus the hygiene pair.
**Estimate:** 30 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/selection_spine.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/grains.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/fk.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `tests/exporters/source/test_where_plan.py` |
| Modify | `tests/exporters/streaming/test_selection.py` |
| Modify | `tests/exporters/dimensional/test_fk.py` |
| Create | `tests/exporters/source/test_membership_where.py` |
| Create | `tests/exporters/streaming/test_membership_where.py` |
| Create | `tests/exporters/dimensional/test_membership_grain_where.py` |
| Create | `tests/exporters/test_role_split.py` |
| Create | `docs/sprints/predicates-and-fan-out/demos/phase_3_membership_keys.py` |

**Tests:**
- Role split (`test_role_split.py`, Claim 12): source junctions, membership streams
  (materialized at the tape's end) and dimensional membership tables split by
  `elem__role_name`: pairwise disjoint, union equal to the unsplit unit. Mutant: element
  conditions not applied (the spine alone) — killed.
- Source / streaming: each element / member key resolves; `member__<f>__kind` outside
  its `references_kinds` refused (Phase 2's check); a structural column refused with the
  mode's unresolved-key error; an owner tracked key still refused not-constant; element
  and owner entries AND-join; the membership events source narrows its join/leave events.
- Dimensional: owner constant key accepted and semi-joined; owner tracked key
  `MembershipOwnerWhereNotConstant`; `fk.where: {member__<f>__kind: …}` accepted, an
  owner column in `fk.where` still refused.
- Flipped (intent changes, cited to doc § 2): the existing tests asserting an `elem__` /
  `member__` key is refused on a source junction or membership stream, and
  `test_pit_membership_where_non_elem_column_raises` for `member__` keys.

### Phase 4: The membership edge one row per (owner, member)

**Delivers:** doc Decision 16 in `build_membership_edge_sql`; the shipped two-rows pin
inverted; the probe's fixture as the evidence; the `as_of` at-most-one pin (Claim 26;
Claim 35's fixture half).
**Demo:** the probe's fixture (t01 one member twice per role, t02 two distinct, t03 three
rows of two members, t04 none): one-edge fact 8 -> 6, two-edge fact 10 -> 6, t03's members
in first-join order, a fanned dimension's key no longer repeated.
**Contracts:** Phase 4 above.
**Steps:** none (single implementer).
**Gate (about 2 min):** `~/.claude/handoffs/control2/gate uv run pytest -n 6 -q tests/derivations tests/exporters/dimensional tests/recipes`, plus the hygiene pair.
**Estimate:** 20 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/reference_resolution.py` |
| Modify | `tests/derivations/test_reference_resolution.py` |
| Create | `tests/exporters/dimensional/test_membership_fanout.py` |
| Create | `docs/sprints/predicates-and-fan-out/demos/phase_4_membership_fanout.py` |

**Tests:**
- `test_reference_resolution.py:1095` (one member in two rows) inverted to one row, its
  `join_index` the least; the repeated-`join_index` neighbours unchanged.
- `test_membership_fanout.py` (port of `~/.claude/handoffs/s1-design/probe/test_fanout_probe.py`
  onto the committed edge): 8 -> 6 and 10 -> 6; kept rows equal today's distinct rows
  (both set differences empty, computed against a literal of today's rows); first-join
  order; a records-grain dimension over the edge has unique keys. Mutant: one row per
  owner (the probe's) — killed (4 and 4); mutant: no collapse — killed (8 and 10).
- `as_of` pin: a point-in-time membership FK yields at most one row per grain row on a
  fixture where the owner holds the member twice over time.

### Phase 5: Cleanup

**Delivers:** the small findings of the sprint's touched code and its phase reviews,
time-boxed at 30 min (17% of the 3 h estimate); each with a fixture test and a mutant
killed when it changes behaviour, clean output byte-identical, no escalation kind. What
does not fit is filed as medium.
Known candidate at planning: `reader/relations.py:111` and `:206` default a predicate
column's type to `VARCHAR` when the column is absent (`col_types.get(col, "VARCHAR")`),
a silent fallback (small; Phase 2 touches the file). The phase reviews add theirs.
**Demo:** each fixed finding's behaviour on a fixture, one block per finding.
**Steps:** none.
**Gate (about 5 min):** the union of the touched areas' suites through the same gate form,
plus the hygiene pair if a test file was added.
**Estimate:** 30 min.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/relations.py` |
| Create | `tests/reader/test_relations_predicate_types.py` |
| Create | `docs/sprints/predicates-and-fan-out/demos/phase_5_cleanup.py` |

Further files are those of the findings the reviews name; the phase note lists each with
its commit.

### Sprint end (not a code phase)

1. **Sprint review** (`/review-sprint`, then a reviewer agent over the whole diff, listing
   each file it read and citing each claim's deciding test by file and line).
2. **The compare** (Claims 1, 28, 35), heavy runs, once. Capture at the baseline sha in a
   tree at exactly `baseline_sha` with its own `.venv` (the main checkout if its HEAD is
   still `baseline_sha`; otherwise a detached worktree of it, `uv sync --all-extras`):
   `REPO=<baseline tree> ~/.claude/handoffs/s5-design/clean-identity/run_all.sh capture ~/.claude/handoffs/s1-design/compare/s1-baseline`,
   then `REPO=/home/leo/projects/worktrees/predicates-and-fan-out ~/.claude/handoffs/s5-design/clean-identity/run_all.sh compare ~/.claude/handoffs/s1-design/compare/s1-baseline`.
   Run the kit bare: it gates each world itself (`gate --exclusive`, nest-safe). Expected:
   22 runs; every source, base and stream line `match`; each of the six dimensional lines
   (nhs, retail, ride-sharing, ride-sharing-marketplace, saas-billing, security-logs)
   `DIFFERS` with `dimensional-dimensional-manifest.json` the only differing file, exit
   code and notices equal; so the kit exits 1 by design. Any other difference is a defect
   fixed in the sprint. Every peak under 4 GiB (THP recorded); wall and peak against the
   timing log's median for the same run, a move past 50% fixed in the sprint, under 50%
   a vault finding with the numbers.
3. **The manifest echo check** (Decision 26): a script outside the repo
   (`~/.claude/handoffs/s1-design/compare/echo_check.py`, under `timeout 300`) dumps each
   published dimensional config's echo through the manifest writer's own echo function
   (found via cclsp) in the baseline tree and in the sprint tree, applies the predicted
   move (drop `filter` and `value`; `where` := the old `filter`, or `{value: V}` for the
   old `value`, else the old `where`) to the baseline dump, and asserts equality. First run
   on the recipe configs (`dim-type1-where-split`, `derived-elapsed`) with a mutant
   (the move forgets `value`) killed. Reads configs only; no emit, no gate.
4. **Demos twice**, **evidence.md** (claims to deciding tests, file:line; the compare and
   echo results; findings opened and closed), the for-fold note complete, then
   "Control session: READY FOR CI <sha>". CI on the PR (make check in six shards, the
   Kafka rig) is the integration check; no local `make check`.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); never grep a symbol in `.py`.
- Never write a bare base-format version literal in a test or source file; compare
  against `SUPPORTED_BASE_FORMAT_VERSION`.
- A background gate reports make's or pytest's own exit code, never a trailing echo's;
  read pytest's summary line before any commit. Single scripts run under `timeout 300`;
  a timeout is a failure to diagnose.
- Area suites run shuffled; never `-p no:randomly`.
- Parallel agents get disjoint file lists. Kill by PID, never `pkill -f`. `rm` only a
  literal path or `"${VAR:?}"` set in the same command, never a command substitution,
  never chained after another command.
- Real emits only under `~/.claude/handoffs/control2/gate --exclusive`, only at sprint
  end; `gate make check` is not run locally. Never `flock` the lock files.
- Phase reviews list each file of the diff they read and cite each claim's deciding test
  by file and line; an approval without the list is re-run.
- Mutant checks edit a copy, or edit and restore the file, proven by `cmp`.
- Do not push, merge or tag. Do not write in `~/projects/leos_claude_starter` or any
  composite checkout.

## Sprint decisions

1. **Area gates run through the shared gate with 6 workers.** Options: serial and
   ungated (RULES' example; playback alone is 8.9 min serial, so Phase 2's set would take
   about 20 min); `-n 6` ungated (about 2.5 GB beside other sessions, against RULES' "pass
   `gate --parallel` for any other parallel pytest"); `-n 6` through the gate, which
   detects `-n` and admits one parallel suite machine-wide. Chosen: the last; minutes per
   gate from `.test_durations` (serial sums / 6 plus start-up). *Would change:* the gate
   queue routinely holding a parallel suite for long; then serial runs of the smaller
   phases.
2. **Phase 2's notice-to-error flips are `migrate`, not `author`.** The intent of each
   test (an out-of-domain value is reported, naming the element and the unit) holds; the
   channel changes. Each per-file agent gets the change line and the doc § 4 message
   shape.
3. **History-grain `where` keys are checked at parse time.** On `history_point` and
   `history_interval` the only key is `value`; that needs no sidecar, so the model
   refuses any other key at its path, as it refused `value` on other grains before.
   Records and membership keys need the sidecar and stay plan-time.
4. **The `history_point` bytes are pinned by a digest literal captured from the
   pre-rename tree.** Claim 32's "exports the bytes `value:` exported" cannot be tested
   after the rename by running the old spelling; a digest of the fixture export taken at
   phase start (commit recorded beside it) is the comparison.
5. **The role split gets one cross-mode test file** (`tests/exporters/test_role_split.py`),
   as `test_predicate_modes.py` holds the cross-mode value checks: Claim 12 is one claim
   over three modes, and one fixture decides it in all three.
6. **`declared_domain` takes the located table, not the kind.** `member__<f>__kind` and
   `elem__lifecycle` live on membership tables; the kind-keyed resolver cannot reach
   them. The doc's contract already says so.

## What Doesn't Change

- `Target.where` and every corrupter (S4).
- Base mode: no predicate.
- Every `where` key gate of source and streaming over records (creation-constant only).
- The dimensional records grain's key breadth (any non-`slice_only` records column,
  `prop__state__<L>` included until sprint 2).
- The membership grain's own foreign key (`build_membership_fk_expr_on_membership`) and
  the `as_of` form's resolution (only pinned).
- The rendered SQL text of every scalar and list predicate.
- `history_interval` over `state__<L>` (a generic property interval).
- Playback tier 1, delivery classes, determinism, elections, `seq` / `id` numbering.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/config/models.py` | `SourceDecl.where` on every grain, retired-field refusal; `NotIn`, `PositiveValue`, `PredicateValue` |
| `src/fabulexa_forge/_sql.py` | `render_predicate_condition` new forms |
| `src/fabulexa_forge/errors.py` | `PredicateValueUncastable`, `PredicateValueOutsideDomain`, `PredicateSelectsNothing`, `MembershipOwnerWhereNotConstant`; the two per-mode uncastable errors removed |
| `src/fabulexa_forge/exporters/selection_spine.py` | shared value checks, `DeclaredDomain`, `TypedPredicate`, `predicates_disjoint`; notice retired; `WhereEntry.side`, membership-row conditions |
| `src/fabulexa_forge/exporters/source/plan.py` | checks wired; gate form rule; membership-row keys |
| `src/fabulexa_forge/exporters/source/renders.py` | junction element conditions |
| `src/fabulexa_forge/exporters/source/events.py` | membership events-source element conditions |
| `src/fabulexa_forge/exporters/streaming/selection.py` | checks wired; membership-row keys |
| `src/fabulexa_forge/exporters/streaming/engine.py` | membership stream element conditions |
| `src/fabulexa_forge/exporters/dimensional/validation.py` | `where` per grain; checks at load; owner keys on membership grain |
| `src/fabulexa_forge/exporters/dimensional/grains.py` | `where` reads; `history_interval` narrowing after formation; membership owner keys |
| `src/fabulexa_forge/exporters/dimensional/windowing.py`, `scd.py`, `populations.py` | `where` reads |
| `src/fabulexa_forge/exporters/dimensional/fk.py` | `fk.where` `member__` keys |
| `src/fabulexa_forge/derivations/reference_resolution.py` | edge one row per (owner, member) |
| `src/fabulexa_forge/reader/relations.py` | `PredicateValue` types; cleanup candidate |
| `docs/examples/{nhs,saas-billing,security-logs}/dimensional.yaml` | `filter` / `value` -> `where` |
| `examples/recipes/{derived-elapsed,derived-elapsed-interval}/config.yaml`, `dim-type1-where-split/` | rename |
| `docs/recipes/README.md`, `.claude/skills/export-config/SKILL.md` | the rename's author-facing text (cut decision 7) |
| tests (listed per phase) | migrations and new tests |
| `docs/sprints/predicates-and-fan-out/demos/phase_{1..5}_*.py` | demos |

## Visible to authors and consumers

- Dimensional `source.filter` / `source.value` are refused; write `where` (`where: {value: …}`
  on history grains). Every published dimensional config and recipe is rewritten; the
  recipe `dim-type1-filter-split` is now `dim-type1-where-split`.
- `where` on `history_interval` (new): the time spent in a value.
- New value forms in every mode: `[null]`, `[a, null]`, `{not_in: …}` (the exact
  complement, NULL rows included unless `null` is listed). A bare `null` is refused.
- An out-of-domain value is an error at load (`PredicateValueOutsideDomain`, with the
  declared values and a close match) in every mode; the `predicate-value-outside-domain`
  notice is gone. Uncastable values: `PredicateValueUncastable` in every mode (renamed
  from `SourceWhereValueUncastable` / `StreamWhereValueUncastable`; new in dimensional).
- Source junctions, membership events sources and membership streams take
  `elem__<f>` / `member__<f>__kind` / `member__<f>__id` keys (the split by role); the
  dimensional membership grain takes owner creation-constant keys; `fk.where` takes
  `member__` keys.
- The events-source gate accepts pairs disjoint by `not_in` and refuses `[a, null]` with
  `[b, null]`.
- A `via: membership` FK over an owner holding one member in several rows yields one row
  per member (no published table moves).
- Every dimensional manifest's `config` echo: `source` loses `filter` / `value`.
- A typo'd `elem__role_name` still selects nothing at exit 0 (no declared role-name
  domain; the doc's composite ask).

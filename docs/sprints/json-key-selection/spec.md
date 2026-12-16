# Sprint: json-key-selection (S6)

## Purpose

An author publishes a JSON column with only the keys they name. Every other key stays out of the output: its value, its name, and the
moments it changed. security-logs' unlabelled products get their volume signal back without the key that names the attack.

**Design:** `docs/architecture/pending/json-key-selection.md` ("the doc"): semantics, contracts, 12 decisions, 19 claims. Converged; not
re-reviewed. This spec holds contracts the doc leaves open, phases and tests, and does not repeat it. Where § Sprint decisions say more, they win.
**Cut:** `docs/sprints/json-key-selection-cut.md` (claim-to-test table, CSV fixes F1-F3, cleanup findings, predicted moves).
**Tier: standard** (policy.md, 2026-12-15).

## Scope

**Capabilities touched:** rendering elections (`json_keys` replaces `json_precision` in four modes); the fold and the end-of-data check
(compare kept text); the type-2 merge; notices (one new); the companion dictionary (a column under `keep`); the CSV writer (nested and BLOB
cells); security-logs' source and stream configs; one recipe.

**Not included:** nested paths, recoding values, splitting a key into its own column; anything in the reader's contract surface, conformance,
corrupters, `compare` or tier-1 playback; `init` proposals; canonical architecture docs and `CAPABILITIES.md` (the fold after this sprint).

## Step 0: merge main (5 min)

`git merge origin/main`, then `uv sync --all-extras`. Again at every phase boundary where main moved, **always before Phase 4**, and before the
sprint-end review. After each merge run `tools/codemods/add_export_title.py --check`. A conflict in
`tests/integration/golden/clean_identity/*.json` is never resolved by hand: take main's file, re-baseline, and check that only
`export-dimensional`'s `dimensional-manifest.json` differs from main's.

## Files shared with the sessions beside this one

**S7 sprint B (`consumer-readme`) lands first** (control, 2026-12-15). Its spec § Files shared says how this sprint adapts. Phase 4 starts
only with it merged; phases 1-3 need nothing from it.

| File | S7 B | This sprint | Phase |
|---|---|---|---|
| `exporters/companion/dictionary.py` | every string reworded; `event_log` replaced by the shape | a column under `keep`: its sentence, no values, no unit | 4 |
| `exporters/query_spec.py` | `TableShape`; fields of `QuerySpec` and `TableReport` | `ColumnProvenance.kept_keys`, `build_carried_provenance`'s argument | 4 |
| `exporters/{source,dimensional,base}/engine.py` | shape stamps | the unseen-key reads | 4 |
| `exporters/base/plan.py` | `BaseTableSpec.computed_docs` | the election's type gate (1), the provenance stamp (4) | 1, 4 |
| `tests/exporters/companion/` (`test_wording.py` is theirs, new) | most files | the new sentence in the word guard; one new file | 4 |
| `tests/integration/golden/clean_identity/*.json` | README and manifest of eight cases | the manifest of `export-dimensional` | 1 |
| `docs/examples/security-logs/README-hunt.md` | one word of the closing paragraph | one question | 4 |
| `docs/examples/saas-billing/dimensional.yaml` | one description | one header comment | 4 |
| `.claude/skills/export-config/SKILL.md` | what the README shows | one new passage on `json_keys` | 4 |

Adapting in Phase 4: (1) in `resolve_column_doc` the sentence comes after the author's description and before the structural and source lookup;
(2) it joins the forge strings the word guard reads; (3) "no declared values" is `resolve_column_enum_options` returning none: no README code.

**S4 sprint C (`typoed-references`, building).** No order is ruled: whoever merges second adapts. `_arrow_cells.py` is not shared: neither sprint edits it.

| File | S4 C | This sprint |
|---|---|---|
| `src/fabulexa_forge/_sql.py`, `tests/test_sql.py` | `holds_zoned_instant` (phase 1, committed) | the JSON functions (1), the digit limit (5) |
| `config/models.py` | `MistypeReference`, `Correlated.value` | `JsonKeys*` (1) |
| `derivations/properties.py` | `history_value_text`; `split_any_kind_history_value` gains `sole_kind` | `build_tie_counts_sql` (2) |
| `derivations/row_state_events.py`, `derivations/tape_end.py` | the split's callers | `kept_keys` (2) |
| `exporters/dimensional/scd.py` | the split's caller | the merge (2) |
| `exporters/streaming/engine.py` | the zone pin | the election (1), the fold's keyword (2), the notice (4) |
| `reader/emit.py` | two docstrings | `run_database_error` (5) |
| `tests/derivations/test_history_value.py` | new cases | the keyword at its call (2) |
| `docs/recipes/README.md` | one index row | one index row, the pathway world's description (4) |

- *If S4 C lands first:* the kept-text arm of the disagreement check goes before its any-kind arm (a JSON column is never a reference, so
  `sole_kind` does not reach it), and the keyword codemod of Phase 2 runs again over its new tests.
- *If this sprint lands first:* every call S4 C adds to the four builders passes `kept_keys={}`.
- `fold_sql/spanning/{row_state_events,state_at}__engine__queue.sql` move with **its** PR. This sprint moves no fold golden.

## Breaking Changes

- `json_precision` is gone from `render` maps and from dimensional `derived`; `json_keys` takes its place. No alias: no config in any repo
  uses it. An old spelling is refused as an unknown key.
- A dimensional `--next` sequence whose config has a `derived` column and that started before the change is refused on its fingerprint and
  starts again.
- A CSV cell of a list, struct or map is DuckDB's text, where it was Python's; a BLOB cell is hex, where it was `b'…'`.
- Internal: the four fold builders and `build_scd2_merge_sql` take a required `kept_keys`; `build_carried_provenance` a required `kept_keys`.

## Success Criteria

The doc's claims 1-19, word for word, and F1-F3 of the cut. § Claims to phases maps each.

## Contracts

`JsonKeys`, `JsonKeysElection`, `JsonKeysSpec`, `render_json_keys_expr`, `kept_json_text_expr`, `register_render_functions`, the four builders'
`kept_keys` keyword, `JsonKeysRead`, `emit_unseen_json_keys` and `ColumnProvenance.kept_keys`: exactly as in the doc's § Interface Contracts.
The rest:

```python
# src/fabulexa_forge/_sql.py: the two per-cell functions the batched ones call once per distinct payload of a batch
def published_json_text(
    payload: str,
    keep: "frozenset[str] | None",
    digits: "Mapping[str, int]",
    column_label: str,
    table_label: str,
) -> str:
    """What a JSON cell shows (the doc's § What a cell shows).

    Args:
        payload: The cell's text.
        keep: Keys published, or None for all.
        digits: Key -> fraction digits; empty rounds nothing.
        column_label: Column name for the error text.
        table_label: Output table or stream name for the error text.

    Returns:
        With `keep`: the kept members in source order as `{k:v,k:v}`, each
        key and value its source text, rounded values in their rounded text.
        Without: the payload with rounded numbers replaced in place, every
        other byte as it was.

    Raises:
        ValueError: The payload is not a JSON object (its text is in the
            message only when `keep` is None), or a rounded key's value is
            not a number or occurs twice.
    """


def kept_json_text(payload: str, keep: "frozenset[str]") -> str:
    """The text two payloads are compared by.

    Args:
        payload: The cell's text.
        keep: Keys published.

    Returns:
        The kept members, unrounded, as `published_json_text` joins them; the
        payload itself when it is not a JSON object.

    Raises:
        Nothing.
    """


# src/fabulexa_forge/errors.py
class JsonKeysSourceIsVarchar(ExportError): ...   # replaces JsonPrecisionSourceIsVarchar, same sites
class JsonKeepOnHistoryGrain(ExportError): ...    # raised by dimensional/validation.py


# src/fabulexa_forge/exporters/json_keys.py  (new; mode-neutral, as history_notice.py)
def kept_keys_by_property(
    elections: "Iterable[tuple[str, RenderElection]]",
) -> dict[str, tuple[str, ...]]:
    """The properties a resolved render map publishes under `keep`.

    Args:
        elections: (bare property, election) pairs of one log source or stream.

    Returns:
        Property -> its `keep`, in author order; no entry for an election
        without `keep` or of another form.
    """

# JsonKeysRead and emit_unseen_json_keys (the doc's) live here too.


# src/fabulexa_forge/exporters/dimensional/scd.py
def scd2_kept_keys(table_decl: "TableDecl") -> dict[str, tuple[str, ...]]:
    """The properties a type-2 table reads only under `keep`.

    Args:
        table_decl: The resolved `scd: type2` table.

    Returns:
        Bare property -> the union of its readers' keys, first reader first.
        A property some column reads without `keep` (a `from`, a `round`
        alone, any other rendering) has no entry: it compares raw.
    """

def build_scd2_merge_sql(derivation_sql, tracked_props, sidecar, source_table_name, kept_keys):
    """As today; a property in `kept_keys` presents kept_json_text_expr of its
    value. An empty mapping gives today's SQL text."""


# src/fabulexa_forge/exporters/query_spec.py
def build_carried_provenance(
    source_table: str,
    columns: "Iterable[tuple[str, str]]",
    kept_keys: "Mapping[str, tuple[str, ...]]",
) -> "dict[str, ColumnProvenance]":
    """As today; `kept_keys` (source column -> its `keep`) is stamped on the
    entry of each column it names."""
```

**What the code adds to the doc's rules:**

- *SQL names:* `forge_json_keys` (rendering) and `forge_json_kept` (comparison). `json_keys` is a DuckDB built-in; never register that name.
- *Constant arguments* are read from a batch's first row. DuckDB hands over a batch of NULLs with no rows, so each function tests for an empty
  batch before it reads one.
- *A change instant* (the doc's § A change to a left-out key): per kept property, group its `history` rows by `(record_id, sim_time)`; the
  instant's winner is the kept text of the least non-NULL raw value; the instant is hidden when every tied row has one kept text (or all are
  NULL) equal to the previous instant's winner and it is not the property's first instant. Raw properties keep today's arm, and an empty mapping
  today's text. The prototype (`~/.claude/handoffs/s6/prototype.patch`) has a working form; it is evidence, not the implementation.
- *The end-of-data check* compares kept text with kept text for a property in the mapping, both sides VARCHAR.
- *The log's diff* compares kept text; its `[old, new]` pair is the rendering. The create arm tests kept text for NULL, so `{}` is listed.
- *The stream's mapping* comes from its `render` map, so a property in the change scope that is not projected has no entry and compares raw.
- *The unseen-key query* takes keys inside one `CASE WHEN json_valid(x) THEN CASE WHEN json_type(x) = 'OBJECT' THEN json_keys(x) END END`, never
  behind a `WHERE`: a filter's order is the optimizer's. Probed: escaped names come back decoded, `{"a":1,}` counts as an object.
- *Where the notice fires:* source, base and dimensional beside `report_uncastable_history_values`, after it, for the selected tables (a
  dimensional window: the end horizon only). `export_source` has no uncastable report: after its unrenderable one. Streams: in the pre-pass
  (`build_stream_identity`'s two callers run it once, before the first event), not in `resolve_streams`, which reads no row (decision 3).
- *A history grain* reads `round` on `value`: its `JsonKeysRead` names the property's records column and the property itself.

## Phases

| # | Phase | Claims | Min |
|---|---|---|---|
| 1 | What the column shows | 1, 2, 9, 10 (exports), 11, 12 (errors), 15, 16, 18 | 65 |
| 2 | A hidden change is not a change | 3-8, 10 (SQL text), 17 | 55 |
| 3 | CSV cells in one documented notation | F1-F3 | 25 |
| 4 | What the author and the reader are told | 12 (the check), 13, 14, 19 | 55 |
| 5 | Cleanup | - | 40 |

Every phase gates once on `PYTEST_ADDOPTS=--maxfail=3 ~/.claude/handoffs/control2/gate make check`, after its review's fixes are in, plus
pre-commit by implementer and reviewer.

### Phase 1: what the column shows (65 min)

**Cause:** a JSON column can be rounded but not narrowed. **Claims:** 1, 2, 9, 10 (exports), 11, 12 (errors), 15, 16, 18.
**Delivers:** `json_keys` with `keep` and `round` wherever `json_precision` attached; the batched functions; messages; parse and plan rules; the
twin fixture on constant columns. `json_precision` is gone.
**Demo:** one small emit through source, base, dimensional and stream under the same election; prints the four texts and the refusal of a cell
that is not an object.
**Steps:** source → migrate (codemod, 18 files) → author.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/columns.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/windowing.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Modify | `tests/config/test_models.py` |
| Modify | `tests/config/test_stream_config.py` |
| Modify | `tests/exporters/base/_base_emits.py` |
| Modify | `tests/exporters/base/_base_fixtures.py` |
| Modify | `tests/exporters/base/test_value_election_plan.py` |
| Modify | `tests/exporters/base/test_value_election_renders.py` |
| Modify | `tests/exporters/dimensional/test_columns.py` |
| Modify | `tests/exporters/dimensional/test_scd2_renderings.py` |
| Modify | `tests/exporters/dimensional/test_scd2_source_where.py` |
| Modify | `tests/exporters/dimensional/test_validation.py` |
| Modify | `tests/exporters/source/_source_emits.py` |
| Modify | `tests/exporters/source/_source_fixtures.py` |
| Modify | `tests/exporters/source/test_value_election_events.py` |
| Modify | `tests/exporters/source/test_value_election_plan.py` |
| Modify | `tests/exporters/source/test_value_election_renders.py` |
| Modify | `tests/exporters/streaming/test_value_election_stream.py` |
| Modify | `tests/reader/test_duckdb_memory_settings.py` |
| Modify | `tests/reader/test_open_emit.py` |
| Modify | `tests/test_sql.py` |
| Modify | `tests/integration/golden/clean_identity/spanning.json` |
| Modify | `tests/integration/golden/clean_identity/spanning-rejoin.json` |
| Create | `tests/config/test_json_keys.py` |
| Create | `tests/_support/json_keys_twin.py` |
| Create | `tests/exporters/test_json_keys_twin.py` |
| Create | `tests/exporters/test_json_keys_modes.py` |
| Create | `docs/sprints/json-key-selection/demos/phase_1_columns.py` |

The source files are one respelling and one changed call each, but for `_sql.py`, `config/models.py`, `validation.py` (the history-grain rule)
and `source/plan.py` (`keep` compared as a set). `dictionary.py`, `scd.py` and `windowing.py` change names and prose only. The codemod is one
transform: `JsonPrecisionElection(json_precision=X)` → `JsonKeysElection(json_keys=JsonKeys(round=X))`, `JsonPrecisionSpec(**{"from": c, "leaves": X})`
→ `JsonKeysSpec(**{"from": c, "round": X})`, the class and YAML names. It lives in the scratchpad. The expected bytes in those tests do not change:
they are claim 9's evidence.

**Tests:**
- The rendering function over a payload table (`test_sql.py`): whitespace inside and around, escaped key names matched decoded and printed as
  written, a kept key twice, a left-out key twice, nested values whole, kept `null`, `{}`, no kept key, SQL NULL, case-sensitive names (1, 2).
- `round` alone: today's expected values, unchanged, whitespace included (9).
- Errors: a non-object of each kind with a marker word inside, with and without `keep`; a rounding error names its key and value only; the message's
  query finds each of those rows but the three the doc excepts (12).
- Batched: the number of Python calls for 100,000 rows is far below the row count; a column of NULLs; a constant NULL; two connections to one
  database; equal payloads computed once (18).
- Parse: each rule of the doc's table with its message; `json_precision` refused as an unknown key in all four places (9, 15).
- One election through source state, source junction, base, dimensional type 1, type 2 and membership, the log's `changes`, a kind stream and a
  membership stream: one expected text (11). `where` on a left-out key selects the emit's rows (16).
- Plan: a source that is not VARCHAR in each mode; `keep` on `history_point` and `history_interval`, and `round` there works; two tables with
  `keep` in another order share one log rendering, with another key they conflict (15).
- The twin on constant columns: source, base, dimensional and stream equal, whole files compared (part of 3).
- Goldens: only `export-dimensional`'s `dimensional-manifest.json` digest moves in the two clean-identity files (10).

### Phase 2: a hidden change is not a change (55 min)

**Cause:** a write to a left-out key still shows as an event, a version or a closing row. **Claims:** 3-8, 10 (SQL text), 17.
**Delivers:** `kept_keys` in the fold, the end-of-data check, the log's diff and the type-2 merge.
**Demo:** the twin's two emits through log, type-2 dimension and stream: equal under `keep`; then without `keep`, the extra rows printed.
**Steps:** source (with the keyword codemod over its 16 test files, so the suite is green) → author.

| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/exporters/json_keys.py` |
| Modify | `src/fabulexa_forge/derivations/properties.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/tape_end.py` |
| Modify | `src/fabulexa_forge/derivations/versioned_intervals.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/scd.py` |
| Modify | `tests/_support/fold_order.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/derivations/test_copy_rank.py` |
| Modify | `tests/derivations/test_fold_identity.py` |
| Modify | `tests/derivations/test_fold_keywords.py` |
| Modify | `tests/derivations/test_fold_row_grain.py` |
| Modify | `tests/derivations/test_fold_sql_golden.py` |
| Modify | `tests/derivations/test_history_value.py` |
| Modify | `tests/derivations/test_reconciliation.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/derivations/test_state_selection_fold.py` |
| Modify | `tests/derivations/test_tie_expansion.py` |
| Modify | `tests/exporters/dimensional/test_closing_versions.py` |
| Modify | `tests/exporters/dimensional/test_scd.py` |
| Modify | `tests/_support/json_keys_twin.py` |
| Modify | `tests/exporters/test_json_keys_twin.py` |
| Create | `tests/derivations/test_kept_change_instants.py` |
| Create | `tests/incremental/test_json_keys_drip.py` |
| Create | `docs/sprints/json-key-selection/demos/phase_2_twin.py` |

`playback/events.py` and `versioned_intervals.py` pass an empty mapping: tier-1 playback sees whole payloads, and type-2 tables drop the repeat
in the merge. No file under `tests/derivations/golden/` changes.

**The twin** is one declaration written twice, with and without the left-out keys; a write that changes only them is absent from the second. It
holds: a hidden-only write; one at the instant another property changes; a hidden last write; a kept change; a kept change that rounds away; `NULL`
to an object with no kept key; a write outside the stream's projection; a record whose every write is hidden. Both emits pass conformance. Marked
copies, built on both: a cell that disagrees with `history` only in a left-out key; one that disagrees in a kept key; ties at creation, on a
hidden write and on a visible one.

**Tests:**
- Log, state table, type-2 dimension and stream, exported from both emits: equal byte for byte, `updated_at` not projected; the three without
  `keep` differ, so the comparison can fail (3).
- Each hidden write adds no row, no `u`, no version; `id` and `seq` run 1..n (4). At a shared instant the update exists with no entry for the
  property (5). Only hidden writes: one create, one version.
- The hidden last write: no `r`, no closing version, clean and marked; the kept-key disagreement still closes in both (6).
- A kept change that rounds away is an event and a version with equal values (7).
- Type 2: two `keep` lists compare on their union; one raw reader restores the raw versions (8). `scd2_kept_keys` for each kind of reader.
- A stream with the property in `only` but not projected compares raw; `ignore` silences it.
- Instants (`test_kept_change_instants.py`): ties all hidden; ties with one visible, where every tied row counts; the first `history` row; NULL
  before and after; text that is not an object compares as itself and raises nothing; two kept properties beside a raw one.
- Copies of a repeated record: the copy-ranked stream fold takes the mapping too.
- `tests/derivations/golden/fold_sql` unchanged under an empty mapping (10).
- A daily drip of the twin: a window of hidden writes only moves no row of log, type-2 or state table; the drained target equals the full
  export; `id`s and versions too (17).

### Phase 3: CSV cells in one documented notation (25 min)

**Cause:** the CSV writer prints what Python prints for a type without a pinned form. Unrelated to the election. **Claims:** F1-F3.
**Delivers:** a nested cell is DuckDB's text in the session's zone; a BLOB is lowercase hex.
**Demo:** one query with a list of instants, a struct, a map and a BLOB, written to CSV and read back by DuckDB into the declared types.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/writers/csv.py` |
| Modify | `tests/writers/test_csv.py` |
| Modify | `tests/compare/test_typed_columns.py` |
| Create | `docs/sprints/json-key-selection/demos/phase_3_csv.py` |

A nested Arrow column goes whole through the DuckDB-text path `_arrow_cells.py` already has for single cells. Probed on 28 types: its text equals
`CAST(x AS VARCHAR)` for each but a nested `BIT` or `TIME WITH TIME ZONE`, which the reader already carries as text. No change in `_arrow_cells.py`
but a public name for that function if pre-commit asks for one.

**Tests:**
- List, struct, map, fixed-size array, a list of structs, an empty list, a NULL cell, a NULL element: the text equals DuckDB's cast and casts back
  to the declared type (F1). `[TIMESTAMPTZ]` in New York, a summer and a winter instant. Nested `BLOB`, `BIT`, `TIME WITH TIME ZONE`, `UUID`.
- The manifest's column type stays the nested type (F1).
- A top-level BLOB: hex, empty, NULL; a CSV export compares equal to its DuckDB export (F2).
- Every pinned form and plain type as today; no clean-identity golden moves (F3).

### Phase 4: what the author and the reader are told (55 min)

**Starts with S7 sprint B merged** (§ Files shared). Not landed yet: do Phase 5's three named findings first, then report to control.
**Cause:** a misspelt key is silent, and the README would describe the payload the column no longer holds. **Claims:** 12 (the check), 13, 14, 19.
**Delivers:** the unseen-key notice; a kept column's description, without values or unit; security-logs' source and stream; one recipe.
**Demo:** a small export with one misspelt key: the notice, the README lines of the column, and `label_free.py`'s exit with and without `keep`.
**Steps:** source → author (4 files) → source (the pack, the recipe, the skill).

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/notices.py` |
| Modify | `src/fabulexa_forge/exporters/json_keys.py` |
| Modify | `src/fabulexa_forge/exporters/query_spec.py` |
| Modify | `src/fabulexa_forge/exporters/source/plan.py` |
| Modify | `src/fabulexa_forge/exporters/source/engine.py` |
| Modify | `src/fabulexa_forge/exporters/base/plan.py` |
| Modify | `src/fabulexa_forge/exporters/base/engine.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/columns.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/playback/stream.py` |
| Modify | `src/fabulexa_forge/exporters/companion/dictionary.py` |
| Create | `tests/exporters/test_json_keys_notice.py` |
| Create | `tests/exporters/companion/test_json_keys_docs.py` |
| Modify (arrives with S7 B) | `tests/exporters/companion/test_wording.py` |
| Modify | `tests/qa/test_label_free.py` |
| Modify | `docs/examples/security-logs/source.yaml` |
| Modify | `docs/examples/security-logs/stream.yaml` |
| Modify | `docs/examples/security-logs/README-hunt.md` |
| Modify | `docs/examples/saas-billing/dimensional.yaml` |
| Create | `examples/recipes/source/source-json-keys/config.yaml` |
| Create | `examples/recipes/source/source-json-keys/expect.yaml` |
| Modify | `tests/recipes/_pathway_fixture.py` |
| Modify | `docs/recipes/README.md` |
| Modify | `.claude/skills/export-config/SKILL.md` |
| Create | `docs/sprints/json-key-selection/demos/phase_4_told.py` |

**The pack.** Both elections as in the doc's § Configuration; the stream renames `context` to `details`. The headers' "DROPPED" and "Not streamed"
passages say what is published and why `stage` is not. The handout gains one question on volume that names `security_events.details` and the
`bytes_transferred` key, and no answer. saas-billing's header comment "no surface drops or extracts a JSON key" loses "drops or". Prose rules: no
`prose_tokens` phrase, none of S7 B's six words.
**The recipe** runs on the pathway world, which gains one kind, `triage`, with a tracked JSON property: one key to publish, one rounded, one
left out, and a write that changes only the left-out one. Its event log shows two rows where `history` has three. The index row (a test
requires it) and the world's table say so.
**The skill:** one passage: publish a JSON column by named keys, and where `keep` does not reach (the doc's § What `keep` does not hide).

**Tests:**
- The notice (`test_json_keys_notice.py`): per table, column and key, `keep` before `round`, a key in both once; in source (state, junction), base,
  dimensional (type 1, type 2, membership, a history grain's `round`), kind and membership streams, before any data; a stream head's `open` runs
  no query and its first pull gives the notice once; the same notice in two windows and under a `where` that selects nothing; a key only in
  `history` is seen; a misspelling in one table of two; a column a marked bundle lacks is not checked (13).
- Invalid JSON, arrays and `null` beside valid cells: the check passes and prints none of them (12).
- README and manifest of an emit whose description, declared values and unit for the column name a left-out key: forge's sentence, one key and
  several in `keep` order, no values, no unit, no such text in either file; an author's description wins and brings neither back; `round` alone
  inherits all three; each mode (14). The sentence passes the word guard.
- `label_free.py` on source and stream exports of a small emit of security-logs' shape: exit 0 with `keep`, 1 without (19).
- The recipe's and the example configs' own suites.

### Phase 5: cleanup (40 min)

**Cause:** small findings of the touched code and the phase reviews. No published row or text moves.
**Demo:** an export that fails in the rendering function, its whole stderr; `label_free.py` on a log whose `changes` hides a token, exit 1.
**Steps:** none (single implementer).

| Action | File |
|--------|------|
| Modify | `tools/qa/label_free.py` |
| Modify | `tests/qa/test_label_free.py` |
| Modify | `src/fabulexa_forge/reader/emit.py` |
| Modify | `tests/reader/test_open_emit.py` |
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `tests/test_sql.py` |
| Create | `docs/sprints/json-key-selection/demos/phase_5_cleanup.py` |

- `label_free.py` finds a token quoted inside JSON text that is itself a JSON string (`\"moving\"` in `changes`), in the dataset scan and the stream
  scan, through its one match rule.
- `run_database_error` drops the `At: <path>(line)` trace DuckDB appends to an error raised in a Python function. Every read goes through it.
- A rounded result of more than 28 digits is refused naming table, column and key, with the key's value, as the other rounding errors are.
- The phase reviews' small findings, time-boxed at 40 min (15% of the sprint); what does not fit is sized and reported.
- `~/.claude/handoffs/s6/for-fold.md`: the visible changes, and the canonical docs that still say `json_precision` (`value-rendering-elections.md`,
  `dimensional.md`, `base.md`, `source.md`, `streaming.md`, `incremental.md`, `reader.md`, `documentation-channel.md`, `architecture/README.md`,
  `CAPABILITIES.md`), `writers.md`'s CSV table, `notices.md`'s codes, and the recipe count where one is stated.

**Tests:** one per finding: a hit at each quoting depth and none for a bare substring; an export's and a stream's error text holds no path; 28 and
29 digits.

### Sprint end (not a code phase), 30 min

1. Merge main if it moved (step 0).
2. **One whole-diff review** that reads every file, and the **delivery check**: claims 1-19 and F1-F3, each to its deciding test by file and line,
   or a gap. Fixes, then `make check` once on the final tree.
3. **The one measurement**, after the last change to `src/`: security-logs' `source.yaml`, DuckDB, from
   `~/.cache/forge-control/emits/4a284c048/security-logs/bundle`, under `gate --exclusive /usr/bin/time -v`, THP recorded, output in the scratchpad and
   deleted afterwards. Expected about 4 s and under 1 GB (1.5 s and 0.77 GB without the column). **Stop and report** over 8 s or 1.5 GB: the batching
   is not working. From the file it leaves, with no second run: 340,209 `{}`, 98,290 with the one key.
4. `Control session: READY FOR CI <sha>`. No compare, no demo runs, no other real emit.

**Total: 275 min** (step 0: 5; phases 65 + 55 + 25 + 55 + 40; end 30). Cleanup is 15%. Measured: batch A 2.4 h, S4 B 3 h, S7 A 1.8 h for 3-4 phases,
36-45 min a phase with its gate and review; phases 1, 2 and 4 are heavier than that average. **One planned handoff, after Phase 3**: the fresh session
opens on the merge of S7 sprint B.

## Claims to phases

| Claims | Phase | Decided by |
|---|---|---|
| 1, 2, 9, 12 (errors), 18 | 1 | `tests/test_sql.py`; 9 also `tests/config/test_json_keys.py` and the respelled tests |
| 15 | 1 | `tests/config/test_json_keys.py`, `tests/exporters/test_json_keys_modes.py` |
| 11, 16 | 1 | `tests/exporters/test_json_keys_modes.py` |
| 10 | 1, 2 | `tests/integration/test_clean_identity.py`; `tests/derivations/test_fold_sql_golden.py` |
| 3-8 | 2 (3 starts in 1) | `tests/exporters/test_json_keys_twin.py`, `tests/derivations/test_kept_change_instants.py` |
| 17 | 2 | `tests/incremental/test_json_keys_drip.py` |
| F1-F3 | 3 | `tests/writers/test_csv.py`, `tests/compare/test_typed_columns.py` |
| 12 (the check), 13 | 4 | `tests/exporters/test_json_keys_notice.py` |
| 14 | 4 | `tests/exporters/companion/test_json_keys_docs.py` |
| 19 | 4 | `tests/qa/test_label_free.py`; the published pack: the nightly |
| 18 (the time) | sprint end | the measurement |

## Predicted moves

For the nightly, each with this PR as its cause. Anything else that moves is a defect.

| Published output | Moves | Cause |
|---|---|---|
| security-logs source, dataset | `security_events` gains `details`: 340,209 `{}`, 98,290 `{"bytes_transferred":N}`. No row count moves, no other table | the pack publishes the key |
| security-logs source, README and manifest | the column's entry, the config copy, the handout's new question; `label_free` stays PASS | the same |
| security-logs stream | each `security_events` after-image gains `details`; 438,499 + 51 events, `seq` unmoved; `label_free` stays PASS | the same |
| security-logs corrupted, its source export and stream (packaged and every-operation) | the same column, on that bundle's rows. No operation of either config writes `prop__context`, so no cell is refused | the same |
| the manifest of all six published dimensional exports | `"json_keys": null` where the config copy said `"json_precision": null`, in each `derived` block; nothing else | the renamed field |
| timings of the security-logs source and stream rows | source about 1.5 s → 4 s; the stream by a like amount; peak within 0.1 GB | 438,499 cells rendered |

**No move:** every other data file, README, stream, notice, exit code and `init` proposal; every published CSV (no published table has a nested or
BLOB column). `defects.json`: none.

**In the repo**, measured at planning on a copy of `src` with the field renamed and the CSV change in: `clean_identity/{spanning,spanning-rejoin}.json`,
case `export-dimensional` alone (its manifest's digest), in Phase 1. No drip case: its config has no `derived` column. No writer, recipe or fold
golden. `docs/qa/merge-gate/` is rewritten when the matrix next runs.

## Agent rules (every agent prompt carries these)

- Navigation is cclsp-first (`.claude/worker-protocol.md`); a hook blocks symbol-shaped grep over `.py`. Do not work around it. A timeout at
  server start is indexing: retry once.
- Never write a bare base-format version literal; compare against `SUPPORTED_BASE_FORMAT_VERSION`. A new `ExportConfig` in a test has a title.
- No sprint, phase, claim or decision references in `src` or `tests`. Correct a docstring you make stale.
- Run only the tests of the files you touched (`uv run pytest <files> -q`), plus pre-commit on them; never a whole suite, a union of suites or
  `make check`. The phase gate runs that, once, after the review's fixes are in. After a fix: `uv run pytest --lf -q`, then the gate once.
- Read pytest's own summary line and exit code before any commit. Suites run shuffled; never `-p no:randomly`. Scripts under `timeout 300`.
- Synthetic fixtures only (`tests/_support/sidecar_builder.py`); the sprint end's one run is the only real emit. Never from `~/projects/fabulexa_composite`.
- Stop your own gated run with plain `kill <pid>`, never `kill -9` and never by pattern. `rm` only a literal path or `"${VAR:?}"` set in the same
  command, never chained after another command. Never `flock` the gate's lock files. No push, tag, stash, or merge but step 0's. Write nothing
  in another repo.
- A phase review lists each file of the diff it read and cites each claim's deciding test by file and line; without that list it is re-run. A
  mutant only where the reviewer suspects a weak test, on a copy of `src` proven to be the one imported, or restored and proven by `cmp`.
- A golden that moves outside § Predicted moves is a defect: stop and report.
- Traps: `tests/_support` is under mypy. A DuckDB cursor does not inherit its connection's zone. `write_emit`'s default trunk has `slice_at` 0:
  state the branch, or every later change is past the tape's end. A test that looks for hidden text looks in stdout, stderr, README, manifest and
  data, and first proves it finds that text without `keep`.

## Sprint decisions

1. **CSV is Phase 3 and the README is Phase 4**; the cut has them the other way round. S7 sprint B lands first, and only the README phase needs it.
   This order gives it about 2.5 h of this sprint to land in and puts the handoff on the merge. Considered: the cut's order, waiting. Nothing in
   the CSV phase depends on either neighbour.
2. **The CSV phase stays apart at 25 min**, under the 60-90 rule. Its cause is unrelated, and the cut rules it one phase. Merging it with the cleanup
   would hide three behaviour changes among findings. Costs one gate, about 6 min.
3. **A stream's notice comes from the pre-pass, not from `resolve_streams`.** The doc says "after the compile and before any data" and does not say
   where. Opening a stream head promises no query on `run.duckdb`, and the pass runs twice per CLI run. The pre-pass already reads rows, runs once,
   has the sink, and precedes the first event. Lost: a notice at `open` for a library caller, which gets it at its first pull, as the
   elected-key notice.
4. **`kept_keys` on `ColumnProvenance` lands in Phase 4**, not with the election. Nothing reads it before, and `query_spec.py` is S7 B's until it lands.
5. **The recipe gets a new kind in the pathway world.** Considered: a property on a bed-world kind; it would move the fold's SQL goldens, whose
   standing still is claim 10's evidence. A third world: 80 lines for one recipe. A property on the pathway's `patient`: five recipes' expected columns.
6. **The recipe is a source recipe with an event log.** The log is where a student would see a hidden change, so the recipe teaches both halves of `keep`.
7. **Two per-cell Python functions under two batched wrappers**, so the payload table tests run without DuckDB and the batch tests test only batching.
8. **The measurement is over policy's 50% line and is not a regression.** The export gains a column of 438,499 rendered cells; the same config without it
   costs what it did. The limit that means a defect is 8 s: row-at-a-time took 180 s.
9. **Contracts come from the doc; no separate design pass.** They were reviewed there.

## What Doesn't Change

- `where`, `state` and every selection read the emit's own value. `last_mutation_sim_time` moves on a hidden write.
- The other elections (`decimal`, `instant`, `date_parse`, the temporal shorthands) and their messages.
- `build_state_at_sql`, the membership folds, the versioned-intervals builder's rows, `truncated_tape.py`, the windowing classes.
- `lookup`, which copies the other record's whole value. `resolve_streams`, which reads no row.
- The reader's contract surface and conformance; `corrupters/`; `compare/` (its CSV reading already expects hex); tier-1 playback's output.
- Every `init` proposal. security-logs' dimensional and base configs, `labels.yaml` and `corrupt.yaml`. The warehouse keeps `details` whole.
- `.test_durations`: 48 of its names change; a stale name costs shard balance, never coverage.
- `docs/architecture/`, `docs/CAPABILITIES.md`, past sprints' files.

## Module Changes Summary

| File | Change |
|------|--------|
| `_sql.py` | the JSON rendering and comparison functions, batched; a named digit limit |
| `config/models.py`, `errors.py` | `JsonKeys`, its two spellings; two error classes |
| `exporters/json_keys.py` | the kept-keys mapping, the unseen-key read and notice (new) |
| `derivations/{properties,row_state_events,tape_end}.py` | `kept_keys`: change instants and the end-of-data check on kept text |
| `derivations/versioned_intervals.py`, `playback/events.py` | pass an empty mapping |
| `exporters/source/{plan,renders,events,engine}.py` | the election, the set agreement, the log's diff, stamps, the notice |
| `exporters/base/{plan,renders,engine}.py` | the election, stamps, the notice |
| `exporters/dimensional/{columns,validation,scd,windowing,engine}.py` | the election, the history-grain rule, the merge, stamps, the notice |
| `exporters/streaming/engine.py`, `playback/stream.py` | the election, the fold's mapping, the notice in the pre-pass |
| `exporters/query_spec.py`, `exporters/companion/dictionary.py`, `notices.py` | a kept column's provenance and description; the notice code |
| `writers/csv.py` | nested cells as DuckDB text, BLOB as hex |
| `reader/emit.py` | no Python trace in a database error |
| `tools/qa/label_free.py` | a token inside JSON inside JSON |
| `docs/examples/security-logs/`, `examples/recipes/source/source-json-keys/` | the pack publishes `details`; one recipe |

## Findings at planning

| Finding | Size | Proposed |
|---|---|---|
| `label_free.py` misses a token in a log's `changes` when the property is itself JSON | small | Phase 5 (the cut's) |
| A Python function's error reaches the author with a local path and line | small | Phase 5 (the cut's); one function wraps every read |
| Rounding past 28 digits fails with a bare `InvalidOperation` | small | Phase 5 (the cut's); shown at `1e28`, 0 digits |
| saas-billing's header says no surface drops a JSON key | small | Phase 4 |
| S7 B's shared-files table says the export skill names this election; it never did | small | no fix: Phase 4 adds the passage |
| The design does not say where a stream's notice fires; `open` promises no query | small | decision 3; the fold writes it into `streaming.md` and `notices.md` |

## Visible to authors and consumers

- Authors, every mode: `json_keys: {keep: [...], round: {...}}` (dimensional: `derived: {json_keys: {from: ..., ...}}`). `json_precision` is gone and refused.
- Authors: a named key that no value has gives one notice per table, column and key; new refusals for `keep` on a history grain and for the parse rules.
- Authors of a dimensional config with a `derived` column: a running `--next` sequence must start again.
- Readers of an export under `keep`: no event, version or closing row for a hidden change; the README and manifest describe the column by its
  published keys, with no declared values and no unit.
- Readers of any dimensional manifest: the config copy's unset field is `json_keys`.
- Readers of a CSV: a list, struct or map cell is DuckDB's text in the export's zone; a BLOB cell is lowercase hex. No published file has either.
- security-logs students: `security_events.details` in the source database and the live feed, with `bytes_transferred` alone, and a handout question on volume.
- Anyone running `label_free.py`: it also finds a token inside JSON text nested in a log's `changes`.
- New recipe `source/source-json-keys`. No `init` proposal changes.

---
status: draft
---

# JSON key selection

An author publishes a JSON column with only the keys they name. Every other key stays out of the output: its
value, its name, and the moments it changed.

Terms. The **emit** is the input bundle (`run.duckdb` + `base.json`); a **kind** is one of its record types. A
**JSON column** is a VARCHAR column whose cells are JSON object text. A **tracked** property has its past values
in the emit's `history` table; a **constant** one never changes. A **render election** is an entry of an export
config's `render:` map that says how one column is shown. The **event log** is source mode's audit table (one row per
change, with `[old, new]` pairs). A **type-2 dimension** has one row per version of a record. The **fold** is the
shared query that turns `history` into create / update / delete events for the event log and the streams. A
**marked bundle** is one that `corrupt` wrote.

## Problem

security-logs' `engine__decision.prop__context` holds two keys:

```json
{"stage":"moving","bytes_transferred":856146.9777669674}
```

`stage` names the attack on 454 of 438,499 events. `bytes_transferred` is a feature every SIEM has. The pack's two
unlabelled products (the source database and the live feed) must not carry `stage`, and no export config can leave
out one key. So the whole column goes, and the exfiltration has no volume signal in the data students hunt in.

The one JSON election today, `json_precision`, rounds named keys and passes every other byte through. It takes the
column's only election slot, so a separate "leave keys out" election could not be combined with it, and this column
needs both: its byte counts carry ten decimal places.

Leaving the key out of the text is not enough either. On a tracked JSON property, a write that changes only the
hidden key is still a change in `history`. The event log would show `[X, X]`, a stream an update with nothing new
in it, a type-2 dimension two equal versions. Each tells the student when the hidden thing moved.

## Solution

One JSON election, `json_keys`, with two optional parts. `keep` lists the keys to publish. `round` rounds numeric
keys, as `json_precision` does today, and replaces it.

```yaml
# source and base: in the table's render map; streaming: in the stream's (key `context`)
render:
  prop__context: {json_keys: {keep: [bytes_transferred], round: {bytes_transferred: 0}}}
```
```yaml
# dimensional: on the column
- name: details
  derived: {json_keys: {from: prop__context, keep: [bytes_transferred], round: {bytes_transferred: 0}}}
```

| Emit | Published |
|---|---|
| `{"stage":"session_active","bytes_transferred":1743853.8706670806}` | `{"bytes_transferred":1743854}` |
| `{"stage":"auth_failed"}` | `{}` |
| `{}` | `{}` |

**The guarantee.** Take an emit, and a twin of it in which the left-out keys never existed. The table, event log,
type-2 dimension and stream exported from each are byte-identical, apart from the record-level facts listed under
"What `keep` does not hide".

## Affected Subsystems

- **Export config.** `json_keys` replaces `json_precision` on source tables, base render entries, streams and
  dimensional columns. One column still takes one election.
- **JSON rendering.** The one shared function gains key selection, stops printing a payload it is hiding from, and
  runs on batches of rows instead of one row per call.
- **Derivations (the fold, and the check of records against history at the end of the data).** Both accept, per
  property, the keys kept, and compare that property's *kept text* where they compared its raw text.
- **Source, streaming, dimensional.** Each passes its declared `keep` to the fold, the audit diff or the version
  merge.
- **Notices.** One new notice: a named key that no value in the emit has.
- **Companion README and manifest.** A column under `keep` gets a description forge writes from the kept keys.
- **security-logs pack.** Its source and stream configs publish `details` again.

## What Doesn't Change

- A config without `json_keys` exports byte for byte what it exports today.
- `round` without `keep`: the same bytes, the same event set and the same errors as `json_precision`.
- Top-level keys only. No nested paths, no recoding of values, no splitting a key into its own column.
- `where` reads the emit's own value, as it does beside every election.
- The reader, conformance, corrupters, `compare` and tier-1 playback see whole payloads.
- `init` proposes no `json_keys`: nothing in the emit says which key is a secret.

## Semantics

### What a cell shows

| Condition | Result with `keep` |
|---|---|
| Cell is `NULL` | `NULL` |
| Cell is a JSON object | `{`, the kept members in the cell's own order joined by `,`, then `}`. Each member is the key's source text, `:`, the value's source text |
| No kept key in the cell | `{}` |
| A kept key is absent from this row | That member is absent; no `null` is invented |
| Keys are matched | By decoded name (`"stage"` is `stage`), exactly and case-sensitively |
| A kept key occurs twice at top level | Both members, in order |
| A left-out key occurs twice, or holds any value | Nothing: no error, no trace |
| A kept key's value is an object or array | Its whole source text |
| A kept key also has `round` | The value's rounded text, by today's rounding rules |

Punctuation between members is always `,` and `:` with no spaces, in every row, whether or not the row lost a key.
Whitespace carried over from the source would show which rows had one. Emits write compact JSON, so a kept member
looks exactly as it does there.

Without `keep`, every byte outside a rounded number is preserved, whitespace included, as today.

### A change to a left-out key is not a change

Wherever forge compares two values of a property published under `keep`, it compares their kept text, before
rounding.

| Surface | Condition | Result |
|---|---|---|
| Event log | A write changes only left-out keys | No `update` row; `id` stays dense without it |
| Event log | The same instant changes another audited property | One `update`, with no entry for the JSON property |
| Stream | A write changes only left-out keys, and no other property in the stream's change scope changes then | No `u` event; it takes no `seq` |
| Stream | The property is in the change scope but not projected (so it has no `render` entry) | Raw comparison, as today; `ignore` silences it |
| Type-2 dimension | A write changes only left-out keys | No new version; the current one runs on |
| Type-2 dimension | Several columns read the property, all with `keep` | Compared on the union of their keys |
| Type-2 dimension | Some column reads it without `keep` | Compared raw: that column shows the change |
| Any | A kept key changes but rounds to the same number | Still an event or a version, showing equal values, as rounding does today |
| Any | The cell goes from `NULL` to an object with no kept key | A change, `NULL` to `{}`: whether a payload exists is not a key |
| Stream's closing `r` event, type-2 closing version | A marked bundle's record disagrees with `history` only in a left-out key | None |

An instant with several tied rows (marked bundles only) is dropped when every row tied there has the kept text of
the value standing before that instant. Otherwise all its rows stay, so an injected duplicate of a visible change
still shows. A creation is never dropped.

For the comparison alone, text that is not a JSON object compares as itself. The comparison never raises; the error
comes from rendering, and so only for a row the export selects.

Membership collections have no updates, so on a junction, a membership stream and a membership's log entries `keep`
only selects.

Rounding keeps its rule: it never moves the event set. `keep` does, because it decides what the column contains, as
`only` and `ignore` decide what the log audits. A stream's event set is therefore set by its row scope, its change
scope and the `keep` of the properties it projects.

### What `keep` does not hide

Facts about the record rather than the property, the same ones an unlisted column leaves visible today:

- `last_mutation_sim_time` (`updated_at` in source) moves on any write, and an incremental window delivers a
  record again after one.
- A column that publishes the same property without `keep`, in another table.
- The value of a `where` entry, which the manifest's copy of the config carries.
- On a marked bundle only: a duplicated write of a hidden change may show as an empty `{}` update, and the order of
  a duplicated record's copies in a stream follows raw values.

### Where it applies

| Place | Behaviour |
|---|---|
| Source state table, base table | The column |
| Source junction, membership stream | An element field, under its existing key |
| Source event log | Inherits the tables' election by today's agreement rule: where the log renders the property, every table that emits it declares the same election, or the config is refused. Two `keep` lists with the same keys in another order are the same election |
| Stream | The projected property |
| Dimensional column on a record or membership grain, either SCD type | `derived: {json_keys: …}` |
| Dimensional `history_point` and `history_interval` grains | `round` works on `value`; `keep` is refused. The grain has one row per write, so a write to a left-out key would be a row |
| Dimensional `lookup` | Not reached, like every `derived` rendering: a lookup copies the other record's whole value. Select the keys on the table that owns the property and join to it |
| `slice_only` property | Refused, as for any election |
| Incremental windows, shaped playback | Same compile, same result |

### A named key no row has

`keep` fails towards hiding: a misspelt key publishes nothing it should not. The author still loses the key they
wanted, so every export and stream checks each key named in `keep` or `round` and reports one that no value has:

```text
notice: table 'security_events': json_keys names 'bytes_transfered' in 'prop__context', but no value of it in this emit has that key
```

- One notice per output table, column and key, in plan order, `keep` before `round`; a key in both is reported once.
- The check reads the whole emit: the column's cells and, for a tracked property, its `history`. It does not depend
  on `where`, window or horizon, so each `--next` repeats the same notice.
- Cells that are not JSON objects are skipped.
- It never stops the run. A short emit may have no such row yet.

### Errors

| Condition | With `keep` | Without `keep` |
|---|---|---|
| A selected cell is not a JSON object | Refused; the message does not show the cell and says why | Refused, showing the value, as today |
| A rounded key is not a number, or occurs twice | Refused, showing that key's value: the key is published | The same, as today |

```text
column 'prop__context' on 'security_events': json_keys requires a JSON object (the text is not shown, because `keep` leaves keys out; find the rows in run.duckdb with NOT json_valid(...) or json_type(...) <> 'OBJECT')
```

No message, notice, README or manifest text that forge writes names a key or a value `keep` left out.

### README and manifest

- A column under `keep` does not inherit the emit's description, which describes the whole payload and may name a
  left-out key. Forge writes: *"A JSON object holding `bytes_transferred`. A row has only the keys recorded for it."*
  An author's description wins, as for every column.
- Neither file says that keys were left out, as neither says that a column was.
- The manifest's copy of the config shows `keep`, so it names what is published and nothing else.

### Cost

The shared function is registered with DuckDB as a batched (Arrow) function. Registered one row at a time, as
today, DuckDB attempts `import pandas` twice for every value; forge does not install pandas, and a failed import is
never cached. Within a batch, equal payloads are computed once.

| 438,499 cells | Time |
|---|---|
| security-logs source, `details` whole (today's code) | 1.5 s for the export |
| The same with `keep` and `round`, row-at-a-time registration | 180 s for the export |
| The function alone, batched, security-logs' mix (76% `{}`) | 2.2–2.7 s |
| The function alone, batched, every payload distinct | 6.7–7.0 s |
| The unseen-key check | under 0.1 s |

Peak memory did not move (0.77 GB with, 0.80 GB without; transparent huge pages `madvise`).

## Configuration

| Field | Type | Required | Description |
|---|---|---|---|
| `json_keys.keep` | list of strings | one of `keep` / `round` | Top-level keys to publish; everything else is left out |
| `json_keys.round` | map, key to digits 0–12 | one of `keep` / `round` | Numeric keys rounded to that many fraction digits |
| `json_keys.from` | string | dimensional only | The source column |

security-logs, source (`stream.yaml` takes the same election under `context`):

```yaml
    - name: security_events
      kind: engine__decision
      columns: [created_sim_time, prop__subject, ref_kind__subject, prop__decision_type, prop__context]
      rename: {prop__context: details}   # beside the existing renames
      render:
        prop__context: {json_keys: {keep: [bytes_transferred], round: {bytes_transferred: 0}}}
      descriptions:
        prop__context: JSON detail of the event. On session_opened, the bytes the session transferred.
```

The warehouse keeps `details` whole: it is the labelled tier.

**Payoff, measured on the real emit.** `label_free.py` passes the source database, its README and manifest, and the
stream (exit 0). It fails the same export without `keep` (exit 1). The rows are 340,209 `{}` and 98,290
`{"bytes_transferred":N}`, and every `session_opened` event has the key, intruder or not, so the shape of a row
labels nothing. The six intrusion sessions carry 0.25 to 3.2 MB against a benign median of 60 kB and a maximum of
2.28 GB: a signal to find, not an answer.

## Interface Contracts

### Config models

```python
class JsonKeys(StrictBaseModel):
    """Which top-level keys of a JSON column are published, and how numbers show."""

    keep: list[str] | None = None
    """Keys to publish; absent publishes every key."""
    round: dict[str, int] | None = None
    """Key -> fraction digits (0..12)."""


class JsonKeysElection(StrictBaseModel):
    """The `render`-map form (source, base, streaming)."""

    json_keys: JsonKeys


class JsonKeysSpec(JsonKeys):
    """The dimensional `derived` form."""

    from_: str = Field(alias="from")
```

### Rendering

```python
def render_json_keys_expr(
    source_expr: str,
    keep: "Sequence[str] | None",
    digits: "Mapping[str, int]",
    column_label: str,
    table_label: str,
) -> str:
    """The published text of a JSON cell: the one rendering every mode composes.

    Args:
        source_expr: SQL for the VARCHAR payload.
        keep: Keys published, or None for all.
        digits: Key -> fraction digits; empty rounds nothing.
        column_label: Column name for the error text.
        table_label: Output table or stream name for the error text.

    Returns:
        A VARCHAR SQL expression; NULL in, NULL out.

    Raises:
        Nothing here. The query fails on a payload that is not a JSON object,
        or a rounded key that is not a number or occurs twice.
    """


def kept_json_text_expr(text_expr: str, keep: "Sequence[str]") -> str:
    """The text two payloads are compared by: the kept members, unrounded.

    Args:
        text_expr: SQL for the VARCHAR payload.
        keep: Keys published.

    Returns:
        A VARCHAR SQL expression; NULL in, NULL out; text that is not a JSON
        object is returned as it is. It never fails the query.

    Raises:
        Nothing.
    """


def register_render_functions(conn: "duckdb.DuckDBPyConnection") -> None:
    """Register the rendering and the comparison functions, batched.

    Each is a pure function of its arguments. A function the database already
    holds is not registered again.

    Args:
        conn: The emit's connection.

    Returns:
        None.

    Raises:
        duckdb.Error: Registration fails.
    """
```

### Derivations

`build_row_state_events_sql`, `build_copy_ranked_row_state_events_sql`, `build_tie_counts_sql` and
`build_tape_end_disagreement_sql` each take one more required keyword:

```python
    kept_keys: "Mapping[str, tuple[str, ...]]"
    """Bare property -> the keys its readers publish. Its change instants and
    its end-of-data check compare kept text (kept_json_text_expr). An empty
    mapping gives today's SQL text. Values in the output stay raw."""
```

The versioned-intervals builder passes an empty mapping. The type-2 merge, which already drops a version whose
presented values repeat the previous one's, takes the same mapping and treats the kept text as the presented value.

### Notices and provenance

```python
def emit_unseen_json_keys(
    emit: "Emit",
    reads: "Sequence[JsonKeysRead]",
    notice_sink: "NoticeSink",
) -> None:
    """Report each named key that no value in the emit has (`json-key-unseen`).

    Args:
        emit: The open emit; its whole column is read, never a truncation.
        reads: Per elected output column: output table, source table, source
            column, tracked property or None, keys in `keep` then `round` order.
        notice_sink: Receives one notice per unseen key, in `reads` order,
            after the compile and before any data.

    Returns:
        None.

    Raises:
        RunDatabaseError: The check's query fails.
    """
```

A carried column's provenance gains `kept_keys: tuple[str, ...] | None`, read by the README and manifest
description.

## Validation Rules

Parse time:

| Rule | Error |
|---|---|
| Neither `keep` nor `round` | `json_keys must set 'keep', 'round' or both` |
| `keep: []` | `json_keys.keep must name at least one key (to publish none, leave the column out)` |
| Empty or repeated key in `keep` | Names the key |
| `round` empty, an empty key, or digits outside 0–12 | Today's messages, under the new name |
| `round` names a key `keep` leaves out | `json_keys.round names 'x', which keep leaves out` |

Plan time:

| Rule | Checks | Error |
|---|---|---|
| `JsonKeysSourceIsVarchar` | The source column is declared VARCHAR | `json_keys requires a VARCHAR JSON column (got {type})` |
| `JsonKeepOnHistoryGrain` | No `keep` on a history grain's `value` | `column '{c}' on '{t}': json_keys.keep is not available on a {grain} grain, which has one row per write; use an scd: type2 dimension` |
| `ElectionKindConflict` | As today, `keep` compared as a set | As today |

## Decisions

1. **One election, `json_keys`, holding `keep` and `round`.** A second election beside `json_precision` could not be
   combined with it on one column, and this pack's one column needs both. A key list outside `render` would be
   purer, since `keep` moves the event set, but it means five new config places, each with its own address,
   type and agreement checks, and two places to look for one column. `json:` fails: the name is already an
   attribute of every Pydantic model. `round` and not `precision`: in SQL, precision counts all digits. No config
   uses `json_precision`, so it goes without an alias. *Would change it:* a selection that applies to non-JSON
   columns.
2. **`keep` only; no `drop`.** They differ in how they fail. With `drop`, a misspelt key, or a key a later emit adds,
   is published. With `keep`, both stay hidden. `drop: [stage]` would also sit in the manifest beside the data and
   tell the student what was hidden. `keep` also teaches what practice teaches: publish by allowlist. The cost is
   listing the keys of a wide payload. *Would change it:* a payload with more keys than an author can list.
3. **A key no row has is a notice.** Refusing would stop a correct config on a short emit. Silence would let an
   export ship `{}` everywhere and pass every label check. Since `keep` fails safe, a notice is enough.
4. **A change to a left-out key alone is not an event, a version or a closing row.** The alternative, today's raw
   comparison, publishes the timing of what was hidden. Refusing `keep` on tracked properties would be safe, and
   cheaper, but would take the feature from the log, streams and type-2 dimensions. The spike showed one
   parameter on the fold is enough.
5. **The fold compares kept text; its values stay raw.** Rewriting `history` and the records table beneath every
   query was the alternative: it needs no parameter, but makes `where` read the kept text and has to be layered over
   the window truncation.
6. **Fixed punctuation, source order.** Preserving the source's whitespace would show which rows lost a key. The
   author's `keep` order would reorder data for no gain.
7. **Errors withhold the payload only under `keep`.** Without it nothing is hidden, and the value is the best
   diagnostic.
8. **A column under `keep` gets forge's own description.** The inherited one describes a payload the column does not
   hold. Printing it and trusting the author to notice is the mistake `keep` exists to prevent.
9. **`keep` is refused on history grains.** Their rows are writes. Merging rows there would change what the grain
   means.
10. **`keep` covers its column, not the property everywhere.** Refusing a config that publishes the property whole
    elsewhere would be a new kind of rule: leaving a column out of one table does not remove it from others either.
    `label_free.py` is the check on the finished dataset.
11. **Batched registration is part of this feature.** The cost is old, but no published config reached it; the
    first one that does would take three minutes instead of seconds.

## Claims

1. `keep` publishes exactly the named top-level members, in source order, as `{k:v,k:v}`; a row with none gives
   `{}`; `NULL` stays `NULL`.
2. A kept member's key and value text equal the source's; a nested or repeated kept member is whole.
3. An emit and its twin without the left-out keys export byte-identical source tables, event log, type-2 dimension
   and stream (record-level mutation times not projected).
4. A write that changes only left-out keys adds no log row, no `u` and no version; `id` and `seq` stay dense.
5. When such a write coincides with another property's change, the event exists and has no entry for the JSON
   property in the log.
6. Claim 4 holds for a record whose last write is hidden: no closing `r` and no closing version, on a clean emit and
   on a marked bundle whose record differs from `history` only in a left-out key.
7. A kept change that rounds away is still an event and a version.
8. On a type-2 dimension, columns with different `keep` lists compare on their union; one raw reader restores raw
   comparison.
9. `round` alone gives the bytes, events and errors `json_precision` gives today, and `json_precision` is refused as
   an unknown key.
10. An export with no `json_keys` is byte-identical, and the fold's SQL text is unchanged.
11. The same election gives the same text in source, base, dimensional, the log's `changes` and a stream.
12. Under `keep`, no error text contains any part of a payload that is not an object; a rounding error shows only
    the rounded key's value.
13. A kept or rounded key that no value has gives one notice per table, column and key, before data, in every mode,
    the same in every window; a key only in `history` is seen.
14. The README and manifest of an export under `keep` hold no left-out key name and describe the column by its kept
    keys; an author's description wins.
15. Each parse-time and plan-time rule above refuses its case with its message; two tables whose `keep` lists differ
    only in order share one log rendering.
16. `where` on a column under `keep` selects the rows the emit's own value selects.
17. An incremental source log and type-2 dimension under `keep` number and version as the full export does.
18. The rendering function runs batched: 438,499 cells of security-logs' mix in under 5 s on the development machine.
19. security-logs' source and stream publish `details` with `bytes_transferred` alone and pass `label_free.py`; the
    same export without `keep` fails it.

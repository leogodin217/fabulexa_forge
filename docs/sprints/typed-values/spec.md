# Sprint: typed-values (plan finish E4, from the names review)

## Purpose

A stream carries real values, and a length of time and a history fact's value read as what
they are. After this sprint `"retiring":"false"` streams as `"retiring":false`,
`"price_cents":"90600"` as `"price_cents":90600`, the JSONL envelope says `entity` where it
said `kind`, an author can name or drop a reference's kind field, a column of nanoseconds can be
published as whole days, hours or minutes in source, dimensional and streams. (Row 6, a
warehouse history fact's `value` in its property's own type, was planned here as phase 7 and is
taken out: session typed-history builds it now, control 2026-12-23.)

The owner approved all four on 2026-12-23 (names review, rows 1, 17, 7 and 6;
`~/.claude/handoffs/naming-review/LIST.md`, "owner, 2026-12-23: yes, all"). **Tier: standard.**

**Amended at the build's start (2026-12-23), by the owner's and control's rulings:** Decision 7 is
replaced (a corrupted value goes out as the text it is); Decisions 6 and 12 follow its principle;
phase 6b is new (`bool_parse`, names list row 3); phase 8 takes typed-history's finding on a dropped
column and a vendored text fix; the measurement uses the current Cascade emit.

| Row | Ask | Phases |
|---|---|---|
| 1 | every stream value is quoted text | 1, 2, 3 |
| 17 | envelope field `kind`; the generated `<ref>_kind` fields | 4, 5 |
| 7 | lengths of time in raw nanoseconds | 6 |
| 3 | a yes/no text a warehouse wants as BOOLEAN | 6b |
| 6 | numbers as text in warehouse history facts | 7: taken out, session typed-history |

### Step 0: done
main `fa23e4fe` is merged (b1cfe7e7 amended; forge-perf-2, typed-history, freeze-4-forge, names-1,
lessons and fast-open are in). The build runs in this worktree on branch `typed-values`; no second
worktree. What follows is the plan's record of where the two met.

The build starts when control has landed forge-perf-2 (session forge-perf-b, branch
`~/projects/worktrees/forge-perf-2`, phases 3 to 9). Merge main into the sprint's parent branch
first, run `uv sync --all-extras`, then create the worktree (this plan creates none: a worktree
forked now would fork from the pre-perf tree and its baseline gate would be stale).

Where the two meet, read against forge-perf-2 at `5f2035d6` or later (its spec says the
streaming engine is untouched; its branch does change it, control 2026-12-23):

| File | forge-perf-2 | This sprint |
|---|---|---|
| `exporters/streaming/engine.py` | 8 lines: `_kind_stream_fold` and `_iter_kind_snapshot_events` ask `record_id_repeats(emit, fork_path, kind)` instead of running `build_record_id_repeat_sql` themselves | phases 1, 2, 3, 6. Phase 1 edits `_iter_kind_snapshot_events`' render wrapper, beside the changed line: merge first, then edit |
| `playback/snapshot.py` | 7 lines: `_record_state_order` asks `record_id_repeats` | nothing (tier 1 stays text) |
| `playback/shaped.py` | 3 lines: stages guarded specs | nothing: drips and shaped plays compile through the source and dimensional compiles, so phase 6 reaches them with no edit there |
| other `exporters/streaming/` modules, `playback/events.py`, `playback/stream*.py` | untouched | phases 1-5 |
| `writers/csv.py` | phase 7: streamed batches, per-type rendering | nothing: a length is a BIGINT, a type the CSV writer already renders |
| `exporters/dimensional/engine.py` | `stage_guarded_specs` before the date-range guard | nothing (phase 6 edits `columns.py` and `validation.py`) |
| `reader/` | conformance, staging | nothing |

## Scope

**Capabilities touched** (`docs/CAPABILITIES.md`): the streaming exporter (after-image, key and
Debezium schema types; instant form; envelope; reference pair naming), stream playback (head,
seek, render), the value-rendering elections (a new `duration` form in source, dimensional and
streams).

**Not included**
- Base mode (the brief). `BaseRenderDecl.render` keeps today's union, so a base config with a
  `duration` entry is refused at load by the schema. Only Cascade's separate base export
  (`base.yaml`) keeps its lengths in nanoseconds; its app database is source mode and phase 6
  covers it (Decision 14).
- Row 6, typed history-fact values (planned as phase 7): taken out, session typed-history builds
  it now (control 2026-12-23). Decision 13 and phase 7 stay below as the record of what was planned.
- Source's event log `changes` column: a JSON map in a table, a text place by its contract
  (`declared-types.md` § Reading a `history` value). It keeps text values (Decision 6).
- Tier-1 playback (`events`, `snapshot`): its contract is text (`playback.md` § the
  `str`-or-`None` rule); loom lands it as Arrow it does not interpret.
- Renames a config can do today (another session's): `_ns` → `_days` names, `busy`, `caseload`,
  the descriptions that say "Exported as VARCHAR". The note for the config session
  (`config-session-note.md`) lists them.
- A number above 2^53 rendered as text for JavaScript readers (Decision 3).
- Nested types (`LIST`, `STRUCT`, `MAP`) as JSON arrays and objects (Decision 4).

## Breaking Changes

Forge is internally greenfield (Principle 9); these are consumer-visible and listed in
"Visible to authors and consumers" at the end.

- `StreamEvent.after` values and `StreamEvent.key_value` are typed: `str | int | float | bool |
  ExactNumber | None` (phase 1). A library consumer that compared them to strings breaks; loom
  does not (it reads only `topic`, `event_sim_time` and `seq`, consult of 2026-12-23).
- `build_debezium_value_schema` takes `(output key, Connect type)` pairs (phase 1). Internal.
- `render_jsonl_object` takes the envelope's entity field name (phase 4). Internal.
- `KindStream.rename` / `MembershipStream.rename` values become `str | PairRename` (phase 5);
  every existing string entry keeps its meaning.
- Source `render:` maps admit `{duration: …}`; dimensional `DerivedSpec` gains `duration`
  (phase 6). Additive.
- `json_keys` and `date_parse` on a reference property are refused when the config is planned, in
  source tables and (`json_keys`) streams (phase 8). They failed at run time before.

## Success Criteria

- [ ] A stream's BIGINT, DOUBLE, DECIMAL and BOOLEAN after-image values, its integer-surface keys
  (`record_index`, `join_index`, an integer `presentation_id`) and its references to them are JSON
  numbers and `true`/`false`, in JSONL and Debezium alike; the Debezium value schema types each
  field to match; the fold SQL goldens (`tests/derivations/golden`) do not move.
- [ ] A number's JSON token is DuckDB's text of the value, byte for byte (the text today's stream
  carries in quotes); two runs are byte-identical.
- [ ] A seek's `r`, a closing `r`, a bounded play and `stream_export` give the same typed values for
  the same state; the mixer's released `seq` sets do not move.
- [ ] On a corrupted bundle a value whose text is not its type's own text streams as that text, a
  JSON string (`"abc"`, `"12,345"`, `" 7"`, `"TRUE"`); the run finishes and delivers one
  `stream-value-sent-as-text` notice per (stream, field) with the count of events; the closing `r`
  carries the cell (Decision 7).
- [ ] A clean bundle streams no string in a field typed as a number or a boolean: a scan of every
  clean fixture stream against its Debezium schema.
- [ ] Every instant on the stream wire reads in ISO-8601 with a `T`, in the form `ts` has.
- [ ] The JSONL envelope field is `entity`; `envelope.entity` renames or drops it.
- [ ] `rename: {<p>: {id: …, kind: …}}` names a reference pair's two fields; `kind: false` drops
  the kind field where the reference can name one kind only.
- [ ] `{duration: days | hours | minutes}` renders a BIGINT-nanosecond column as a whole BIGINT in
  source tables, the source event log, dimensional columns and streams; an inexact value refuses
  an unmarked bundle; on a marked one it is NULL with a notice in a table and its own text in a
  stream or the event log.
- [ ] `{bool_parse: {true: "yes", false: "no"}}` renders a two-valued text as BOOLEAN in source,
  dimensional and streams; any other text refuses an unmarked bundle and follows the same split on a
  marked one.
- [ ] On a marked bundle whose property column a corrupt run dropped, `decimal`, `date_parse` and
  `json_keys` over a history fact's `value` render instead of refusing.
- [ ] One Cascade stream export, before and after, wall and peak, once each under
  `gate --exclusive`: within 50 %, or fixed in the sprint (Decision 18).
- [ ] Every moved golden is in `allowed-moves.toml` under its phase's cause.

## Decisions

Each records the options, why the others lost, and what would change the call. All but
Decision 7 are the plan's or the build's (RULES.md § Deciding). **Decision 7 is the owner's**
(2026-12-23).

1. **Where a value gets its type: at the stream's render seam, not in the fold.** The shared folds
   (`derivations/row_state_events.py`, `state_at.py`, `membership_events.py`) cast every column to
   VARCHAR; source's event log and tier-1 playback read them as text. The stream's outermost
   SELECT (`_render_select_list`, `exporters/streaming/engine.py`) already reads elected columns
   back to `DOUBLE` / `BIGINT` with `read_history_value`; every typed column joins it there.
   *Lost:* typing the folds (two text consumers would need a second cast back; the fold SQL goldens
   and source would move for no cause); typing in Python from the text (a second parser beside
   DuckDB's: `int(' 7')` and `TRY_CAST(' 7' AS BIGINT)` agree, `int('1_000')` and DuckDB's
   `1_000` happen to, but nothing holds them together). *Would change:* a fold consumer that wants
   typed values too.
2. **What is a number.** By the column's declared type in the bundle's sidecar (a corrupted bundle's
   retyped column included):

   | Declared type | JSON | Debezium schema |
   |---|---|---|
   | `TINYINT`, `SMALLINT`, `INTEGER`, `BIGINT`, `UTINYINT`, `USMALLINT`, `UINTEGER` | number | `int8`, `int16`, `int32`, `int64`, `int16`, `int32`, `int64` |
   | `UBIGINT`, `HUGEINT`, `UHUGEINT` | string (DuckDB's text) | `string` |
   | `FLOAT`, `DOUBLE` | number; `NaN` / `Infinity` / `-Infinity` as those strings | `float32`, `float64` |
   | `DECIMAL(p, s)`, and a `decimal` election | number with exactly `s` fraction digits | `float64` |
   | `BOOLEAN` | `true` / `false` | `boolean` |
   | a `duration` election (phase 6) | number | `int64` |
   | everything else (`VARCHAR`, `UUID`, `ENUM`, `JSON`, temporal types, nested types) | string, as today | `string` |

   *Lost:* a Connect `Decimal` (bytes, base64: Debezium's default `decimal.handling.mode=precise`,
   unreadable in a JSON line); `decimal.handling.mode=string` (keeps the complaint). `float64` is
   Debezium's `decimal.handling.mode=double`, a real connector setting, so the masquerade stays
   honest. The three wide integer types have no Connect type, and no producer in the fleet declares
   them; a JSON number in an `int64` field would break a Connect reader past 2^63. Non-finite
   doubles: bare `NaN` is not JSON; `null` would lose a value; Jackson, which Kafka Connect's
   JSON converter writes with, quotes them by default. *Would change:* a producer declaring wide
   integers (then Connect `Decimal` with scale 0).
3. **A BIGINT beyond 2^53 is a number.** JavaScript's `JSON.parse` rounds it; Debezium writes
   `int64` as a number too; `ts` without an anchor is already a bare integer of nanoseconds. Raw
   sim-time columns pass 2^53 after about 104 days of simulated time, and they are exactly the ones
   the `instant` and `duration` elections turn into readable values. No fleet consumer parses
   stream JSON in JavaScript (loom passes bytes; the mixer UI reads no payload). *Lost:* a per-value
   string above 2^53 (a column whose JSON type depends on the data); a per-column text setting
   (Decision 5). *Would change:* a JavaScript consumer that must read a raw-nanosecond stream column.
4. **Nested and other types stay strings.** The owner asked for numbers and booleans. A `LIST` or
   `STRUCT` as a JSON array would need a type rule per element (a decimal inside a struct) and a
   Connect array schema. *Would change:* a world that streams a nested column.
5. **Text does not stay available as a setting.** Typed is the stream's one contract. A second
   wire form doubles every stream test, golden and the Debezium schema build, and serves no
   consumer: loom passes bytes through, the decimal and instant elections already give the text
   forms an author wants, and a consumer that wants strings can stringify. *Lost:* a
   `values: text` escape for a pinned consumer (Principle 9 rules out keeping one for back-compat).
   *Would change:* a consumer that cannot re-pin when it upgrades.
6. **Ids.** Each identity entry and the message key take the elected surface's wire type:
   `record_id` is `VARCHAR` (a string); `record_index` and `join_index` are numbers; a
   `presentation_id` takes its declared type. A fixed reference takes its target's surface type. An
   any-kind reference or a membership member id takes the one type of its declared kinds' elected
   surfaces, or string when they differ. **An id no step of the translated order resolves goes out as
   it is, a JSON string, in a field typed as a number too** (amended at the build, by Decision 7's
   principle), and counts under Decision 7's notice. The cases: an orphan no corrupt run recorded, a
   member pair whose kind half was nulled, an any-kind value whose kind was broken (`oredr:o03`).
   `key-election.md` step 4 stays true of a stream: it can carry the id. So
   `reference-unrenderable` keeps its one meaning, "this column is NULL because its type cannot hold
   the id", in the table modes, and a stream still never draws it. The orphan keys a corrupt run
   recorded (`-1` for a dangle, a slipped index for a mistyped id) are integers and stream as
   numbers. A digit-only raw id stays a string: it is an id, not a key. *Lost:* `null` with
   `reference-unrenderable` (the plan's first answer: it hides the mangled id from the consumer the
   owner wants broken, and is a step back from what streams do today). The Kafka key bytes of an integer surface move
   (`{"record_index":3}`); a log-compacted topic keys on bytes, and every key moves together, so
   compaction stays coherent within one run. Source's event log stays text (Not included).
7. **A value its field's type cannot carry goes out as the text it is** (owner, 2026-12-23: "The
   whole point of corruption is to send bad data ... we'd want downstream to break, right? But forge
   should still be able to run."). This replaces the plan's proposal (`null` with a notice).
   - **On a marked bundle** (`forge_corruption`) a value is a JSON number or boolean only when its
     text is exactly the text DuckDB writes for that value. Any other text is a JSON string,
     unchanged: `"abc"`, `"12,345"`, `" 7"`, `"TRUE"`. Nothing is mended, nothing becomes null for
     this reason. The closing `r` restores the cell where a text its type cannot read disagrees with
     it. A readable but untidy one (`" 7"` over a cell of 7) is equal to its cell in the shared fold's
     typed comparison, so it draws no `r` of its own: the event set does not change (found at the
     build).
   - **On an unmarked bundle** a value is typed when its type reads it; a text the type cannot read
     goes out as text all the same. The exactness test needs the mark because the contract lets a
     producer spell a value its own way as long as it round-trips (`7.50` for a DOUBLE): a conformant
     emit must never send such a string. *Lost:* one rule for both, which would break that promise
     for a producer other than ours. *Would change:* unmarked corrupted bundles in the fleet.
   - **An elected render** (`decimal`, `instant`, `duration`) of a text its source type cannot read is
     the text itself, as today; a readable but untidy one (`" 7"`) renders by the election.
     A readable value the election cannot express (a length that is not whole, a text outside
     `bool_parse`'s two) is also the text itself in a stream (Decisions 12, 19). So is a value a
     `decimal` election's DECIMAL cannot hold (`nan`, `inf`, an overflow), on a marked bundle, counted
     like the others (found at the whole-diff review). Tables and the event log still refuse there.
   - **A declared temporal column** (Decision 8) follows the same rule: its `T` form when the text is
     the type's own, else the text.
     One limit (found at the build): a zoned text is reprinted in the session's zone by the shared
     fold (`history_value_text`), before the stream sees it, so an untidy but readable
     `TIMESTAMPTZ` text goes out tidied and uncounted. The event log and tier-1 playback share that
     reprint, and no producer in the fleet declares a zoned payload column, so the fold stays as it is.
   - **The notice** is `stream-value-sent-as-text`, one per (stream, field), with the count of events
     that carry such a value over the whole tape. It covers the fields the render seam types or
     formats: numbers, booleans, declared temporal columns, elected columns, and references and keys
     typed as numbers. A UUID, an ENUM or a nested value is passed as text always, so it is no site.
     The name says what the consumer meets; `history-value-uncastable` means "renders NULL" and stays
     the tables' (whose NULLs and notice do not change: a number column cannot hold the text).
   - **The Debezium schema keeps the declared type** while the payload carries the string. A consumer
     that checks types strictly rejects that message. Kafka Connect's own `JsonConverter` does not: it
     reads the string in a numeric or boolean field as `0`, `0.0` or `false` and rejects nothing (found
     at the build, in Kafka's source). `streaming.md`, the porter note and the migration note say so.
   - **A column `schema_drift` retyped** is read as its new type (Decision 2), so a `history` text of
     the old type (`7` under DOUBLE, whose own text is `7.0`) is text too: the feed still speaks the
     old schema.
   - **How:** the typed expression and, beside it, one companion column holding the text where the
     field cannot carry the value (NULL otherwise); the assembly takes the companion when it is there.
     The notice counts that same expression, so count and output agree by construction. *Lost:* one
     `UNION(v T, s VARCHAR)` column (spike of 2026-12-23, 1M rows x 3 columns: 1.7-2.0 s against
     0.56 s with companions and 0.53 s for today's text); comparing in Python (a second parser).
8. **Instants take `ts`'s form.** Every instant on the stream wire (an `instant` election,
   `created_sim_time`, a declared `DATE` / `TIME` / `TIMESTAMP` / `TIMESTAMPTZ` column) prints as
   Python's `isoformat` prints it, the renderer `ts` uses: `2026-01-05T08:00:00`,
   `2026-01-05T08:00:00.500000`, `2026-01-05T08:00:00+00:00`, `2026-01-05`, `08:00:00`. The
   election's meaning is kept (`timestamp` is a naive wall clock, `timestamptz` carries the offset);
   only the text form changes. A value Python cannot hold (`infinity`, a nanosecond type) prints
   DuckDB's text with `T` for the space. *Lost:* the writers' CSV text (`2026-01-05 08:00:00`),
   which equals source's CSV cell but not `ts`, and which JavaScript's `Date` parses only by
   implementation. Equality with the table modes is now of value, not of text. *Would change:*
   nothing foreseeable.
9. **The envelope field is `entity` by default; `envelope.entity` renames or drops it.** The
   owner's ruling (row 17). A field name is one per run (a stdout stream interleaves every topic, so
   lines must share one shape): a run-level block, not a per-stream one. `entity: false` drops it,
   for a consumer that reads one file per topic, where the field is constant. The value is
   unchanged: `kind_label`, then `kind_labels`, then the kind's name. Debezium has no such field.
   `StreamEvent.kind` keeps its name: forge's vocabulary (the contract's "kind"), read by no
   consumer. *Lost:* keeping `kind` (overruled); `topic` or `stream` (two streams of one kind
   already share the value; the topic is the file name or Kafka topic).
10. **A reference's kind field keeps its default name; the author names or drops it.** `<p>_kind`
    stays the default because source's state tables and event log use the same pair names, and the
    names review flagged only the envelope; moving streams alone would split the modes. The new
    object form names each half: `rename: {supply: {id: book_id, kind: book_type}}`; `kind: false`
    drops the kind field, refused (`StreamKindFieldRequired`) where the reference can name more
    than one kind, because the id alone could not be joined. *Lost:* `<p>_type` as the default (the
    Rails idiom; a cross-mode defaults review would decide it for source and streams together);
    dropping it always (an unjoinable id breaks the integrity claim streams make for every
    reference). *Would change:* that review.
11. **A length of time is a fourth typed rendering, `{duration: days | hours | minutes}`.** It
    attaches wherever `decimal` does (source declared tables and the event log's sources, streams'
    `render:`), and in dimensional as `derived: {duration: {from, unit}}`. Its source must be an
    integer-typed payload column (`DurationSourceIsInteger`); a structural instant is refused.
    Output is BIGINT. The author elects it, because the sidecar's `unit: "ns"` marks instants and
    lengths alike. *Lost:* `INTERVAL` (CSV prints `30 days` or `25:01:01`, streams a string, and
    the owner asked for a whole number in a named unit); fractional units (`DOUBLE`, the `elapsed`
    posture: 0.0416 days teaches nothing); `seconds` (not asked; one word to add). The name
    `duration` joins the temporal family's "duration election" (`elapsed`'s `as: interval`).
12. **Exact or refused; on a corrupted bundle, the rule of its place.** A value that is not a whole
    number of the unit refuses an unmarked bundle (`DurationNotWhole`, naming the table or stream,
    the column, the value and the unit): in table modes from the SQL, as decimal overflow does; in
    a stream at the identity pre-pass, before the first event, so no partial stream is written. On a
    marked bundle (`forge_corruption`) a typed column renders NULL and delivers one
    `duration-not-whole` notice per output column with its count; a stream field and the event log's
    `changes` carry the nanoseconds' own text (amended at the build: the plan had `null` in a stream
    too, which Decision 7's ruling rules out), counted by `stream-value-sent-as-text`. A bare number
    there would read as that many days; a consumer that checks types can tell the string from one.
    *Lost:* rounding (fabricates), truncation (silent).
13. **(Taken out with phase 7: session typed-history decides it now; kept as this plan's proposal.)
    A history fact's value takes its property's type, always.** Both history grains name exactly
    one property (`history_interval` and `history_point` require `property`), so the type is known;
    `value` reads through `read_history_value` (NULL plus `history-value-uncastable` on an unreadable
    text, the typed-place rule) instead of `history_value_text`. No opt-in: a knob nobody would set
    to text. On a clean bundle the CSV bytes do not change (DuckDB's text of a BIGINT, DOUBLE or
    BOOLEAN equals the producer's history text, spike of 2026-12-23); the DuckDB column, the
    manifest's type and the README's type do. *Lost:* an opt-in `value: typed` (the agent's
    smallest surface; one more knob, and the text default would remain a trap). *Would change:* a
    grain over several properties (then text, as `elapsed` already rules).
14. **Base mode stays out, as briefed.** The `duration` form joins source's render map, not base's
    (`BaseRenderDecl`), so a base config refuses it at load and no base code changes. Cascade's
    app database is source mode (`docs/examples/cascade-coffee-supply/source.yaml`: `terms_ns`,
    `delivery_time_ns`, the policy lengths and their event-log names), its stream carries
    `terms_ns` (`stream.yaml`), and dim_policy's thirteen are dimensional: phase 6 covers all of
    them (corrected by control, 2026-12-23; the plan had read `base.yaml` as the app database).
    Only Cascade's separate base export (`base.yaml`) keeps its lengths in nanoseconds until base
    gets the same attach, which is small (the same authority through `base/renders.py`) and for
    control to place; the finding stays open for base alone.
15. **No demo scripts** (standard tier, control 2026-12-22): each phase's tests are its evidence.
16. **No worktree now** (Step 0): the build forks after forge-perf-2 lands.
17. **Phase 7 is taken out** (control, 2026-12-23): session typed-history builds row 6 now, in its
    own branch. It shares `dimensional/validation.py` with phase 6 (`_resolve_grain_source_type`
    there, the derived-column gates here); whichever lands second merges the other.
18. **The cast's cost is measured once, at the sprint end** (control, 2026-12-23): every value of
    every streamed event is now cast (`TRY_CAST` at the render seam, Decision 1), so one stream
    export of Cascade runs before (the build's baseline) and after (the final commit), wall time and
    peak memory, once each, under `~/.claude/handoffs/control2/gate --exclusive /usr/bin/time -v`
    (forge-perf's way: wall and peak RSS from `time -v`, the THP setting and the start load
    recorded) on the Cascade emit forge-perf measured
    (now `~/.cache/forge-control/emits/fdd34de09/cascade-coffee-supply/bundle`, read only, for both
    runs: control, 2026-12-23, replacing 65e40fad5) with
    `docs/examples/cascade-coffee-supply/stream.yaml`, `--sink file`, `--fmt jsonl`. Over 50 % worse in either is fixed in the
    sprint; under it lands and becomes a vault finding with the numbers (RULES.md § Deciding).
19. **`bool_parse`: a text of two values as BOOLEAN** (names list row 3, approved; faults.md § Row 3,
    option 1). `{bool_parse: {true: "yes", false: "no"}}` in source `render:` maps and stream
    `render:`; `derived: {bool_parse: {from: <column>, texts: {true: "yes", false: "no"}}}` in
    dimensional. The source is a VARCHAR payload column, both texts are required and distinct, and
    matching is exact. YAML reads a bare `yes` / `no` as a boolean, so a text that is not a string is
    refused at load with "quote it". Any other non-NULL text refuses an unmarked bundle
    (`BoolTextUnmatched`, naming table or stream, column and value; a stream at its pre-pass); on a
    marked one a typed column is NULL with one `bool-text-unmatched` notice per column, and a stream
    field or a `changes` entry is the text itself. Base refuses it at load, as it does `duration`.
    *Lost:* `value_map` to `true`/`false` (delivers VARCHAR, and an unlisted value turns NULL
    silently); case-insensitive or trimmed matching (mends); `texts` spelled as two flat keys beside
    `from` in dimensional (YAML gives one string key and two boolean keys in one map). *Would
    change:* a source with more than one spelling per value (then a list per side).
20. **A dropped property's history value on a marked bundle** (control's ruling on typed-history's
    finding). The column is gone from the sidecar, so `value` has no declared type. Marked: `decimal`
    reads each text as DOUBLE and renders NULL with `history-value-uncastable` where it is not one or
    does not fit DECIMAL(p, s);
    `date_parse` and `json_keys` read the text itself, which is their source type, and a text they
    cannot read follows the same NULL and notice. `duration` reads each text as BIGINT, `bool_parse` the
    text itself. Their notices `duration-not-whole` and `bool-text-unmatched` end there "The bundle's
    history holds the nanoseconds" and "The bundle's history holds the text", because no event log or
    stream shows the property. Unmarked: nothing changes, `decimal` and `duration` are refused.

## Contracts

Signatures and docstrings only. New module: `exporters/streaming/wire.py`, the one place a
column's wire type is decided; presentation, the engine's select list, the after-image assembly
and the Debezium schema all read its answer, so schema and rows agree by construction.

```python
# exporters/streaming/wire.py  (phase 1)

ConnectType = Literal["int8", "int16", "int32", "int64", "float32", "float64", "boolean", "string"]


@dataclass(frozen=True)
class WireType:
    """How one after-image or key column reaches the wire."""

    json: Literal["integer", "number", "exact", "boolean", "string"]
    """The JSON token: an integer, a float, an exact decimal (ExactNumber), true/false, or a string."""
    connect: ConnectType
    """The Debezium value schema's field type."""
    read_as: str | None
    """The DuckDB type the column's codec text is read back as at the render seam
    (`typed_cell_sql`), or None when the text passes as it is."""


def wire_type_for_declared(sql_type: str) -> WireType:
    """The wire type of a column of a producer-declared type (Decision 2's table).

    Args:
        sql_type: The column's declared type from the bundle's sidecar.

    Returns:
        Its wire type; every type outside the numeric and boolean families is a string.

    Raises:
        SidecarStructureError: `sql_type` is not a type name (`is_declared_type_name`).
    """


def wire_type_for_election(
    election: "StreamRenderElection | TemporalRender",
    declared_type: str,
) -> WireType:
    """The wire type of an elected column: `decimal` exact, `duration` integer, `bool_parse`
    boolean, `instant`, the creation instant's bare rendering and `json_keys` strings.

    Args:
        election: The stream's render entry for the column.
        declared_type: The column's declared type, which a `duration` is read as: it takes any
            integer type, every other election one alone.

    Returns:
        The elected column's wire type.
    """


def wire_type_for_surface(sidecar: "Sidecar", kind: str, surface: "KeySurface") -> WireType:
    """The wire type of a kind's elected or published identity surface.

    Args:
        sidecar: The bundle's sidecar.
        kind: The kind whose surface renders.
        surface: `record_id`, `record_index` or `presentation_id`.

    Returns:
        The surface column's declared type's wire type.
    """


def wire_type_for_targets(
    sidecar: "Sidecar", kinds: "Sequence[str]", election: "Election | None",
) -> WireType:
    """The wire type of a reference id that renders a target kind's elected surface.

    Args:
        sidecar: The bundle's sidecar.
        kinds: The kinds the reference may name (one for a fixed reference; the declared set
            for an any-kind reference or a membership member).
        election: The config's key election; None elects `record_id` for every kind.

    Returns:
        The one wire type every named kind's surface has; a string when they differ.
    """


def encode_wire_value(value: object, sent_as_text: str | None, wire: WireType) -> "WireValue":
    """One fetched cell as its JSON value.

    Args:
        value: The cell as DuckDB returns it for the column's `read_as` type (int, float,
            Decimal, bool, str) or None.
        sent_as_text: The cell's companion: the text the field's type cannot carry, or None.
        wire: The column's wire type.

    Returns:
        `sent_as_text` when it is not None; else None for None; an int; a float, or the strings
        'NaN' / 'Infinity' / '-Infinity' for a non-finite float; an ExactNumber whose text is the
        Decimal's fixed-point text (`format(d, 'f')`, equal to DuckDB's `CAST(d AS VARCHAR)`); a
        bool; or the str.
    """
```

```python
# exporters/streaming/encoding.py  (phase 1)

@dataclass(frozen=True)
class ExactNumber:
    """A decimal number written as its own digits, never through a float."""

    text: str
    """The number's fixed-point text, e.g. '12.50'."""


WireValue = str | int | float | bool | ExactNumber | None


def encode_pinned(obj: dict[str, object]) -> str:
    """(Behaviour change.) As today, and an ExactNumber leaf is written as its `text`,
    unquoted. Every other leaf is written as `json.dumps` writes it; a float's token is
    `repr(float)`, which equals DuckDB's text of the DOUBLE.

    Raises:
        ValueError: A float leaf is not finite (encode_wire_value has already turned
            non-finite floats into strings; reaching here is a forge defect).
    """
```

```python
# exporters/streaming/presentation.py  (phase 1)
# OutputEntry gains `wire: WireType`, filled by resolve_stream_output_columns and
# resolve_membership_output_columns from wire.py; the membership `event` column is
# WireType(json="string", connect="string", read_as=None).
```

```python
# exporters/streaming/debezium.py  (phase 1)

def build_debezium_value_schema(
    table: str,
    columns: "list[tuple[str, ConnectType]]",
    source_name: str,
    connector: str,
) -> dict[str, object]:
    """(Behaviour change.) Each before/after field is an optional field of its Connect
    type, named by its output key, in after-image order; everything else as today.

    Args:
        table: The table identity (route_table or topic per table_identity).
        columns: (output key, Connect type) per after-image column, `event` first on a
            membership stream.
        source_name: The source.name.
        connector: The source.connector.

    Returns:
        The Connect struct schema.
    """
```

```python
# derivations/properties.py  (phase 1)

def text_not_carried_sql(text_expr: str, sql_type: str, marked: bool) -> str:
    """The text a typed field cannot carry (Decision 7), or NULL.

    Args:
        text_expr: SQL of the codec text (VARCHAR).
        sql_type: The type the field reads it as.
        marked: The bundle carries `forge_corruption`.

    Returns:
        A VARCHAR expression: `text_expr` where the type cannot read it, and on a marked bundle also
        where the typed value's DuckDB text is not `text_expr`; NULL otherwise and for NULL.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
```

```python
# exporters/streaming/engine.py  (phase 2)

def deliver_text_carried_values(
    emit: "Emit", resolution: "StreamResolution", notice_sink: "NoticeSink",
) -> None:
    """One `stream-value-sent-as-text` notice per (stream, field) whose events carry a value as
    text its field's type cannot hold (Decision 7), with the count of such events over the whole
    tape, in stream declaration then column order. Runs in the identity pre-pass (it reads rows),
    so a playback head delivers it once, at the first pull. Counts the render seam's own companion
    expressions over the stream's own fold and selection. Runs no counting query for a stream none
    of whose fields can hold such a value: one scan of `history` (the `unreadable_properties`
    shape) and, for typed references, the ids no step resolves decide that first, so a conformant
    emit counts nothing.

    Args:
        emit: The open emit.
        resolution: The eager pass's resolution.
        notice_sink: Where the notices go.
    """
```

```python
# _sql.py  (phase 3)

def render_wire_instant_expr(typed_expr: str, sql_type: str) -> str:
    """A temporal value's stream-wire text: Python's `isoformat` form, as `ts` prints.

    Args:
        typed_expr: SQL of a DATE, TIME, TIMESTAMP or TIMESTAMPTZ value (a zoned one already
            in the session's zone).
        sql_type: Its type.

    Returns:
        A VARCHAR expression: date `YYYY-MM-DD`; time `HH:MM:SS[.ffffff]`; timestamp
        `YYYY-MM-DDTHH:MM:SS[.ffffff]`; timestamptz the same plus `±HH:MM`; the fraction
        six digits when not zero and absent when zero; a value outside Python's range or of
        a nanosecond type is DuckDB's text with `T` for the space. NULL gives NULL.
    """
```

```python
# config/models.py  (phase 4)

class StreamEnvelope(StrictBaseModel):
    """The JSONL envelope's author-named fields."""

    entity: str | Literal[False]
    """The name of the field that carries the stream's kind label; False drops the field.
    Refused when it equals seq, op, ts, key or after, or is empty."""

# StreamConfig gains `envelope: StreamEnvelope | None = None`: absent, the field is named
# `entity`, the JSONL format's published name (mode-definitional, Principle 7).
```

```python
# exporters/streaming/jsonl.py  (phase 4)

def render_jsonl_object(event: "StreamEvent", entity_field: str | None) -> dict[str, object]:
    """(Behaviour change.) {seq, op, ts, <entity_field>, key, after}; with entity_field None
    the field is absent: {seq, op, ts, key, after}.

    Args:
        event: The event to render.
        entity_field: The resolved envelope field name, or None when the config drops it.

    Returns:
        The JSON object for one line.
    """
```

```python
# config/models.py  (phase 5)

class PairRename(StrictBaseModel):
    """A reference pair's two output names: an any-kind property or a membership member."""

    id: str
    """The id field's output key."""
    kind: str | Literal[False]
    """The kind field's output key; False drops it."""

# KindStream.rename and MembershipStream.rename: dict[str, str | PairRename].
# A string entry on a pair renames both as today (<r>, <r>_kind / <r>_kind, <r>_id).
# PairRename on a key that is no pair: StreamRenameUnresolvable.
# kind: False on a reference that may name more than one kind: StreamKindFieldRequired.
```

```python
# config/models.py  (phase 6)

class DurationElection(StrictBaseModel):
    """A length of time in nanoseconds, published as whole units."""

    duration: Literal["days", "hours", "minutes"]
    """The unit; the column renders BIGINT ns divided by it, exactly."""


class DurationSpec(StrictBaseModel):
    """Dimensional derived spelling of the duration election."""

    from_: str = Field(alias="from")
    """The grain-surface source column (an integer payload column of nanoseconds)."""
    unit: Literal["days", "hours", "minutes"]
    """The unit."""

# SourceRenderElection = RenderElection | DurationElection on source's table and events
# render maps; BaseRenderDecl.render keeps RenderElection; StreamRenderElection gains
# DurationElection; DerivedSpec gains `duration: DurationSpec | None`.
```

```python
# _sql.py  (phase 6)

def render_duration_expr(
    ns_expr: str,
    unit: Literal["days", "hours", "minutes"],
    on_inexact: Literal["error", "null"],
    table: str,
    column: str,
) -> str:
    """A nanosecond length as whole units: the one duration authority every mode compiles.

    Args:
        ns_expr: SQL of the BIGINT nanoseconds (an unreadable history text already NULL).
        unit: The elected unit (86_400e9, 3_600e9 or 60e9 ns).
        on_inexact: "error" raises from SQL naming table, column, value and unit (an unmarked
            bundle); "null" yields NULL (a marked bundle: a table counts it, a text place falls back
            to the text).
        table: The output table or stream, for the message.
        column: The output column, for the message.

    Returns:
        A BIGINT expression; NULL gives NULL; a negative whole length divides exactly.
    """
```

```python
# config/models.py  (phase 6b)

class BoolTexts: ...
"""The two texts of a two-valued column: YAML keys `true` and `false`, both required, distinct
strings; a non-string value is refused with "quote it"."""

class BoolParseElection(StrictBaseModel):
    """A text of two values, published as BOOLEAN."""
    bool_parse: BoolTexts

class BoolParseSpec(StrictBaseModel):
    """Dimensional derived spelling."""
    from_: str = Field(alias="from")
    texts: BoolTexts

# _sql.py  (phase 6b): render_bool_parse_expr(text_expr, texts, on_unmatched: "error" | "null",
# table, column) -> a BOOLEAN expression, the one authority every mode compiles.
```

```python
# exporters/dimensional/grains.py  (phase 7: TAKEN OUT, session typed-history builds it; the
# record of what this plan proposed, not a contract for this sprint)
# _history_interval_query and _history_point_query read `value` through
# read_history_value(<text>, history_value_type(sidecar, kind, property)).expr instead of
# history_value_text, and register the column for the history-value-uncastable count.
# exporters/dimensional/validation.py: _resolve_grain_source_type reports the property's
# declared type for `value`, so derived decimal / duration / value_map gates read it.
```

## Phases

Hours are a working session's, gates included (`make check` ≈ 8.5 min at 12 workers, through
the suite lock). Every phase gate: `flock -o ~/.claude/handoffs/control2/forge-suite.lock
~/.claude/handoffs/control2/gate make check`. Handoffs after phases 3 and 6.

### Phase 1: A stream value carries its column's declared type — 14 h
**Cause:** row 1. Every after-image, identity entry, key and reference value is codec text.
**Delivers:** Decisions 1-7 (the notice is phase 2's): `wire.py`; `text_not_carried_sql` and the
companion columns; `OutputEntry.wire`; the render seam reads
each typed column back to its `read_as` type (`_render_select_list`, and the seek's state-at wrapper
that reuses it); the after-image assembly, the identity index and the message key encode through
`encode_wire_value`; `encode_pinned` writes `ExactNumber`; the Debezium value schema types each
field; `StreamEvent.after` / `key_value` typed. Kind and membership streams together (one resolver
family; a membership-only intermediate would leave half the wire text).
**Moves:** every stream golden (`tests/exporters/streaming/golden/**` except `mixer_ticks.json`),
`spanning.json` (`stream-jsonl`, `stream-debezium`), the stream recipes' expectations; published:
every world's stream export. Not the fold SQL goldens, not tier-1 playback goldens.
**Steps:** `source → migrate (fan-out, 26 files) → author (2 files)`.

| Action | File |
|--------|------|
| Create | `src/fabulexa_forge/exporters/streaming/wire.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/presentation.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/encoding.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/debezium.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/jsonl.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/types.py` |
| Modify | `src/fabulexa_forge/playback/stream_render.py` |
| Create | `tests/exporters/streaming/test_wire_types.py` |
| Modify | `tests/exporters/streaming/test_encoding.py` |

**Tests (new):**
- `wire_type_for_declared` over every row of Decision 2's table, a `DECIMAL(18,3)` and an `ENUM`.
- A BIGINT, a DOUBLE (`1.25`, `1e+20`, `5e-324`, `-0.0`), a BOOLEAN and a VARCHAR property stream as
  `1`, the doubles' DuckDB text unquoted, `true`, `"x"`; the Debezium schema says `int64`,
  `float64`, `boolean`, `string`.
- A declared `DECIMAL(10,2)` value `12.50` and a `decimal: [10, 2]` election stream as `12.50`
  (two digits kept); a `DECIMAL(38,0)` of 38 digits streams exactly.
- A DOUBLE `NaN` and `inf` stream as `"NaN"` and `"Infinity"`.
- `record_index` election: key `{"record_index":3}`, identity entry `3`, a fixed reference to that kind
  `3`; `record_id` stays `"p003"`; an integer `presentation_id` is a number, a VARCHAR one a string.
- An any-kind reference over two kinds electing `record_index` is a number; over one electing
  `record_index` and one `record_id`, a string.
- A membership stream: `join_index` a number, an integer element field a number, `event` a string;
  the Debezium `after` minus `event` equals the JSONL `after` byte for byte.
- A corrupted bundle's dangle under `record_index` streams `-1`; an unrecorded raw id under an integer
  surface streams as the id, a string, and no `reference-unrenderable` is delivered.
- On a marked bundle, `history` texts `abc`, `12,345`, ` 7` on a BIGINT and `TRUE` on a BOOLEAN stream as
  those strings, the Debezium field stays `int64` / `boolean`, and the closing `r` carries the typed
  cell. ` 7` on the same bundle unmarked streams `7`; `abc` unmarked streams `"abc"`.
- On a marked bundle under elections: `abc` with `decimal` is `"abc"`; ` 7` with `decimal: [10, 2]` is
  `7.00`.
- **Clean scan:** every event of every clean fixture stream, field by field against its Debezium schema:
  no string in a field typed as a number or boolean.
- A seek `r` at T, a closing `r`, `events(T+1, end)` and `stream_export` agree value for value on one
  record (fixture: the golden scenario's sensors, `level` DOUBLE).
- `encode_pinned` writes `ExactNumber("12.50")` as `12.50` and refuses a non-finite float.
- The fold SQL goldens are unchanged (`tests/derivations/test_fold_sql_golden.py`, no edit).

**Existing tests that must pass after migration:** the migrate list in `state.yaml`; the mixer's
`mixer_ticks.json` unchanged.

### Phase 2: A stream names the values it sent as text — 3 h
**Cause:** Decision 7's notice.
**Delivers:** the code `stream-value-sent-as-text`; `deliver_text_carried_values` in the identity
pre-pass; a playback head memoizes it with the pre-pass (one delivery per head).
**Moves:** nothing (no golden world holds such a text).
**Steps:** none.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/notices.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/derivations/unreadable_history.py` |
| Modify | `tests/exporters/test_history_value_notice.py` |
| Modify | `tests/exporters/test_unreadable_history_values.py` |

**Tests:**
- A mutated `history.value` `abc` on a BIGINT property of a marked bundle: one notice names the stream,
  the field, the count of events carrying it (counted from the delivered events, not restated) and that
  they were sent as text; the run finishes with exit 0.
- ` 7` on a marked bundle counts; under a `decimal` election it does not.
- An unresolved id under an integer surface counts; the recorded orphan key does not.
- A `where` or change scope that leaves the event out leaves it out of the count.
- A playback head pulled twice (seek, then events) delivers the notice once.
- A conformant emit delivers none and runs no counting query (spy).

### Phase 3: Instants on the stream wire take `ts`'s form — 4 h
**Cause:** row 1's "one form with `ts`" (Decision 8).
**Delivers:** `render_wire_instant_expr`; `_instant_text_sql` and every declared temporal column on a
stream render through it.
**Moves:** stream goldens that carry an instant (`render/**`), `spanning.json` stream entries where an
instant is streamed, the `stream-created` and `rebase-ts` recipes' expectations; published:
nhs.appointment (`requested_at`, `appointment_at`) and every stream with `created_sim_time` or an
`instant` election.
**Steps:** `source → migrate (fan-out, 5 files)`.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `tests/test_sql.py` |

**Tests:**
- On a marked bundle a declared `DATE` whose `history` text is `2026-1-5` or `garbage` streams that text
  and counts in the notice; its own text streams in the wire form.
- `render_wire_instant_expr` equals Python `isoformat` for a µs and a whole-second TIMESTAMP, a DATE, a
  TIME, a TIMESTAMPTZ under a non-UTC anchor zone and across a fall-back fold; `infinity` prints
  DuckDB's text with `T`.
- `created_sim_time` default (`timestamp`) streams `2026-01-05T08:00:00`; `timestamptz` streams the
  same text `ts` has for that instant.
- Under `rebase.grain: minute` the elected instant and `ts` truncate alike.

### Phase 4: The envelope field is `entity`, and the author names or drops it — 4 h
**Cause:** row 17, the owner's ruling (Decision 9).
**Delivers:** `StreamEnvelope`, `StreamConfig.envelope`, the resolved field name in `StreamRender`
and `render_jsonl_object`.
**Moves:** every JSONL stream golden, `spanning.json` `stream-jsonl`, every stream recipe's
expectation that names `kind`; published: every world's JSONL stream export. Debezium does not move.
**Steps:** `source → migrate (codemod, 7 files: the recipes' expect.yaml key kind → entity) → migrate (fan-out, 6 files)`.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/jsonl.py` |
| Modify | `src/fabulexa_forge/playback/stream_render.py` |
| Modify | `tests/config/test_stream_config.py` |

**Tests:**
- No `envelope`: the line is `{seq, op, ts, entity, key, after}` with today's label value.
- `envelope: {entity: object_type}`: the field is `object_type`, in the same position.
- `envelope: {entity: false}`: `{seq, op, ts, key, after}`.
- `entity: key` (and each reserved name), `entity: ""`: refused at load.
- Debezium bytes are identical with and without the block.

### Phase 5: An author names or drops a reference's kind field — 4 h
**Cause:** row 17's `<ref>_kind` part (Decision 10).
**Delivers:** `PairRename`; the naming authority resolves it for any-kind properties and membership
members; `StreamKindFieldRequired`.
**Moves:** nothing (opt-in grammar: today's configs' bytes stay).
**Steps:** none.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/presentation.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `tests/exporters/streaming/test_any_kind_pair.py` |
| Modify | `tests/exporters/streaming/test_presentation.py` |

**Tests:**
- `rename: {supply: {id: book_id, kind: book_type}}` on an any-kind property: `book_id`, `book_type`,
  adjacent, in the Debezium schema too.
- `{subject: {id: patient_id, kind: false}}` on a membership member whose declared kinds are one:
  `patient_id` alone; on one that may name two: `StreamKindFieldRequired`.
- A `PairRename` on a scalar property: `StreamRenameUnresolvable`; `book_type` colliding with another
  output key: `StreamOutputNameCollision`.
- `kind_labels` still maps the renamed kind field's values.
- A string entry on a pair keeps today's bytes.

### Phase 6: A length of time renders as whole days, hours or minutes — 9 h
**Cause:** row 7 and the finding a-length-of-time-ships-as-raw-nanoseconds-in-every-mode
(Decisions 11, 12, 14).
**Delivers:** `DurationElection`, `DurationSpec`, `render_duration_expr`; attaches in source declared
tables, the source event log's sources (its `changes` text carries the whole number), dimensional
derived columns (type-2 included, as a pure per-row rendering), and stream `render:` (a JSON
integer, `int64` in the Debezium schema); `DurationSourceIsInteger`; `DurationNotWhole` and the
`duration-not-whole` notice; the stream pre-pass check.
**Moves:** nothing (opt-in grammar).
**Steps:** `source → author (3 files)`.

| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/config/models.py` |
| Modify | `src/fabulexa_forge/_sql.py` |
| Modify | `src/fabulexa_forge/errors.py` |
| Modify | `src/fabulexa_forge/exporters/source/renders.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/columns.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/validation.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Create | `tests/exporters/test_duration_election.py` |
| Modify | `tests/config/test_models.py` |
| Modify | `tests/config/test_base_config.py` |

**Tests (one fixture world, the pathway or billing recipe world, with a BIGINT ns payload property;
add a part if none has one):**
- `{duration: days}` on 864,000,000,000,000 ns gives `10` in a source table, a dimensional column, a
  stream (`10`, `int64`) and the event log's `changes` (`"10"`); the four agree.
- `hours`, `minutes`; a negative whole length; NULL.
- 90,000,000,000,000 ns under `days` on an unmarked bundle: `DurationNotWhole` naming the table,
  column, value and unit, before any stream event; on a marked bundle NULL and one
  `duration-not-whole` notice with its count in a table, and the text `"90000000000000"` in the stream
  (counted by `stream-value-sent-as-text`) and in the event log.
- A DOUBLE or VARCHAR source, and a structural instant: refused at plan time.
- A base config with a `duration` entry: refused at load.
- A drip window and a shaped `state` at a horizon equal the full export's rendered values.

### Phase 6b: A text of two values renders as a boolean — 5 h
**Cause:** names list row 3 (Cascade's `back_ordered`, `yes` / `no`), Decision 19.
**Delivers:** `BoolParseElection`, `BoolParseSpec`, `render_bool_parse_expr`; attaches where phase 6's
`duration` does: source declared tables and the event log's sources, dimensional derived columns, stream
`render:` (`true` / `false`, `boolean` in the Debezium schema); `BoolParseSourceIsVarchar`,
`BoolTextUnmatched`, the `bool-text-unmatched` notice; the stream pre-pass check.
**Moves:** nothing (opt-in grammar; no world config changes here).
**Steps:** none.

| Action | File |
|--------|------|
| Modify | the source files of phase 6 |
| Create | `tests/exporters/test_bool_parse.py` |
| Modify | `tests/config/test_models.py`, `tests/config/test_base_config.py` |

**Tests:**
- `yes` / `no` / NULL give TRUE / FALSE / NULL in a source table, a dimensional column, a stream and the
  event log's `changes` (`"true"`); the DuckDB column and the manifest say BOOLEAN.
- `maybe` on an unmarked bundle: `BoolTextUnmatched` in each mode, before any stream event. On a marked
  one: NULL and one notice with its count in tables; `"maybe"` in the stream (counted) and the log.
- `YES` and ` yes` are not `yes`.
- Unquoted `{true: yes, false: no}`: refused at load with "quote it"; a missing side, equal texts, a
  BIGINT source, a base config: refused.
- A drip window and a shaped `state` equal the full export's values.

### Phase 7: TAKEN OUT — a history fact's value has its property's type
**Control, 2026-12-23: session typed-history builds row 6 now**, in its own branch; this sprint does
not build it, and its rows are not in this sprint's allowed moves. What this plan had proposed is
Decision 13 and the commented contract above (the grains read `value` through
`read_history_value`; `_resolve_grain_source_type` reports the property's type; published moves in
nhs `fact_consultant_caseload`, ride-sharing `fact_driver_busy`, ride-sharing-marketplace
`fact_zone_demand_pressure`, `fact_zone_supply_pressure`, `fact_zone_rider_pull`,
`fact_zone_driver_pull`, saas `fact_account_engagement`; CSV cells unchanged on a clean bundle).
It meets phase 6 in `exporters/dimensional/validation.py`: whichever lands second merges the other.

### Phase 8: Cleanup — 7 h
Two named items first:
- **A dropped property's history value** (Decision 20; from typed-history, medium). Test: `corrupt`
  drops the column of a property a history fact names; `decimal`, `date_parse` and `json_keys` over
  `value` each render, with the notice's count equal to the NULLs; the clean bundle still refuses.
- **The vendored contract's C5 pseudocode** (control, 2026-12-23): copy the corrected text of composite's
  `docs/contract/base-format.md` at commit 2e5c73e3e (tag base-format-20-freeze-6) into
  `contract/base-format.md`. A text-only commit of its own: no code, no version change.

The small findings of the sprint's touched code and its phase reviews, area-suite gates, no rows
move. Also the docs commit that ships after archival (not in a Files table): `streaming.md`,
`stream-playback.md`, `key-election.md`, `value-rendering-elections.md`, `temporal-elections.md`,
`declared-types.md` (a stream is typed, and text where its type cannot carry the value), `defect-visibility.md`,
`dimensional.md`, `recipes/README.md`, and the porter note promoted to
`docs/migrations/stream-values-entity-and-lengths.md`.
**Steps:** none.

| Action | File |
|--------|------|
| Modify | files named by the findings, within phases 1-6's files |

### Sprint end: the cost of the cast — 1 h
One Cascade stream export before (the build's baseline) and after (the final commit), wall and peak,
once each, under `gate --exclusive` (Decision 18). Under 50 % worse: lands, and the numbers become a
vault finding if it is worse at all; over: fixed in the sprint before review closes. Also the
example worlds whose goldens moved, one per process, to re-baseline (`allowed-moves.toml`).

**Total: 51 h** (phases 1-6: 38 h; 6b: 5 h; cleanup 7 h; sprint-end measurement 1 h).

## What Doesn't Change

- The shared folds (`derivations/`): every column stays codec VARCHAR; their SQL goldens do not move.
- Source's event log `changes` text (a duration entry adds its whole number as text there).
- Tier-1 playback (`playback/events.py`, `snapshot.py`) and its goldens.
- Base mode and `BaseRenderDecl`.
- `ts`, `seq`, merge order, topic set, `route_table`, the Debezium `source` block and `ts_ms`.
- The mixer's release order (`mixer_ticks.json`).
- `defects.json` and the corrupters.
- `StreamEvent.kind`'s attribute name; `kind_labels` / `kind_label` grammar and values.
- `writers/` (forge-perf-2's phase 7 owns them).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/streaming/wire.py` | new: the wire type of every streamed column (1) |
| `src/fabulexa_forge/exporters/streaming/presentation.py` | `OutputEntry.wire` (1); `PairRename` resolution (5) |
| `src/fabulexa_forge/exporters/streaming/engine.py` | typed render seam, identity index and key (1); unreadable notice (2); instant form (3); duration pre-pass check (6) |
| `src/fabulexa_forge/exporters/streaming/encoding.py` | `ExactNumber` token (1) |
| `src/fabulexa_forge/exporters/streaming/debezium.py` | typed value schema (1) |
| `src/fabulexa_forge/exporters/streaming/jsonl.py` | docstring (1); entity field (4) |
| `src/fabulexa_forge/exporters/streaming/types.py` | typed `after` / `key_value` (1) |
| `src/fabulexa_forge/playback/stream_render.py` | typed schema map (1); envelope field (4) |
| `src/fabulexa_forge/exporters/history_notice.py` | stream site label (2) |
| `src/fabulexa_forge/exporters/partial_elections.py` | new: what `duration` and `bool_parse` share in every mode, the source gates and the notices (6, 6b); the reference rule for `json_keys` and `date_parse` (8) |
| `src/fabulexa_forge/_sql.py` | `render_wire_instant_expr` (3); `render_duration_expr` (6) |
| `src/fabulexa_forge/config/models.py` | `StreamEnvelope` (4); `PairRename` (5); `DurationElection`, `DurationSpec` (6) |
| `src/fabulexa_forge/errors.py` | `StreamKindFieldRequired` (5); `DurationSourceIsInteger`, `DurationNotWhole` (6) |
| `src/fabulexa_forge/exporters/source/renders.py`, `events.py` | duration attach (6) |
| `src/fabulexa_forge/exporters/dimensional/columns.py` | `derived: duration` (6) |
| `src/fabulexa_forge/exporters/dimensional/validation.py` | duration gate (6) |
| tests | `test_wire_types.py`, `test_duration_election.py` new; the migrations in `state.yaml` |

## Risks

- **Phase 1's migration is wide** (26 files plus goldens and recipe expectations). Fan-out keeps each
  agent small; a file that fails and is not listed is fixed in the phase's fix loop, not a new phase.
- **The identity index becomes typed.** It is built in Python from text today
  (`build_stream_identity`); a missed site would stream a string key beside a numeric reference.
  The join test (a reference value equals the target's key value, same JSON type) guards it.
- **Performance:** every value of every streamed event is now cast (one `TRY_CAST` per streamed
  column per event inside the existing SELECT), and Python builds ints, floats and Decimals instead
  of strs. No new query shape over the large tables, but the cast is per value: measured once at
  the sprint end on Cascade's stream (Decision 18, control 2026-12-23). Phase 2's count runs only
  for properties holding an unreadable text.
- **The duration check reads the elected columns' history** at the stream pre-pass: one aggregate per
  elected property; small.
- **Recipe harness** (`tests/recipes/_harness.py`) compares expectation values to event fields; typed
  values need typed expectations (`after.level: 1.25`, not `'1.25'`). The migrate step owns it.

## Visible to authors and consumers

- **Streams, every world, JSONL and Debezium:** numbers and booleans by declared type
  (`"retiring":false`, `"price_cents":90600`, `"level":1.25`); `record_index`, `join_index` and an
  integer `presentation_id` are numbers in the after-image, the `key` map and the Kafka key; a
  reference takes its target key's type; a decimal keeps its fraction digits (`12.50`); `NaN` and
  `Infinity` are strings; three wide integer types stay strings.
- **Debezium value schema:** after-image fields are `int8`…`int64`, `float32` / `float64`, `boolean`
  or `string` (today all strings); a decimal is `float64`.
- **Instants on streams** read `2026-01-05T08:00:00` (today `2026-01-05 08:00:00`); a `timestamptz`
  reads as `ts` does.
- **Corrupted streams:** a value that is not its type's own text goes out as that text, a JSON string in
  a field the Debezium schema types as a number or boolean (`"abc"`, `" 7"`, `"TRUE"`); today every
  value is a string, so the text itself does not change. So does an id no key is known for under an
  integer surface. A new `stream-value-sent-as-text` notice per stream and field counts them. A consumer
  that checks types rejects such a message; Kafka Connect's own `JsonConverter` reads `0`, `0.0` or
  `false` and rejects nothing. A `decimal` value the DECIMAL cannot hold goes out as its text too,
  where it stopped the stream. No table changes.
- **`json_keys` and `date_parse` on a reference property** are refused when the config is planned
  (`JsonKeysSourceIsVarchar`, `DateParseSourceColumn`), in source tables and (`json_keys`) streams;
  they failed at run time before.
- **JSONL envelope:** `entity` replaces `kind`; new optional `envelope: {entity: <name> | false}`.
- **Stream `rename`:** new object form `{id: …, kind: … | false}` for a reference pair; new refusal
  `StreamKindFieldRequired`.
- **New election `{duration: days | hours | minutes}`** in source `render:`, stream `render:`, and
  `derived: {duration: {from, unit}}` in dimensional; new refusals `DurationSourceIsInteger`,
  `DurationNotWhole`; new notice `duration-not-whole`; a base config naming it is refused at load.
- **New election `{bool_parse: {true: "yes", false: "no"}}`** in the same places (dimensional
  `derived: {bool_parse: {from, texts}}`); new refusals `BoolParseSourceIsVarchar`,
  `BoolTextUnmatched`; new notice `bool-text-unmatched`; refused in base at load.
- **A dimensional config over a corrupted bundle** whose property column was dropped: `decimal`,
  `date_parse` and `json_keys` over a history fact's `value` render, where they refused.
- **Dimensional history facts:** not in this sprint (session typed-history).
- **Library (`fabulexa_forge.playback`):** `StreamEvent.after` / `key_value` are typed;
  `render_bytes`, `render_key_bytes` and `value_schema_for` change as above.
- **Cascade's app database (source mode) and its stream** can publish their lengths as whole units
  once the config elects `duration` (the config session's edit); only the separate base export
  stays nanoseconds.
- Not changed: `ts`, `seq`, topics, the event set, tier-1 playback, source's event log `changes`,
  base mode, `defects.json`, CLI flags, dimensional history facts (another session's).

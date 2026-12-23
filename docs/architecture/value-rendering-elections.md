# Value Rendering Elections

The cross-mode surface for author-elected renderings of payload column
*values* — numeric precision (`decimal`: DOUBLE → exact `DECIMAL(p, s)`),
payload sim-instants (`instant`: a BIGINT declared to carry sim-time ns,
rendered through the temporal-election vocabulary and the anchor), and
the keys of a JSON payload (`json_keys`: which top-level keys are
published, and which numeric ones are rounded). Together with the
temporal family's structural shorthand and declared parse, the elections
are declared in one property-first `render:` map on the source and base
declaration grammars; dimensional declares the numeric pair through its
derived one-of, and streaming per declared stream (`decimal` /
`json_keys` / payload `instant` — the text-only forms).
Elections are renderings composed **above** the faithful read: the reader
and the derivations layer serve unrendered values, conformance and the
corrupters read unrendered values, and one rendering authority per
election kind keeps every mode byte-identical for the same election.

**Source:** the election grammar in
[`config/models.py`](../../src/fabulexa_forge/config/models.py)
(`RenderElection` and its members `DecimalElection` / `InstantElection` /
`JsonKeysElection` / `DateParseElection`; `StreamRenderElection`;
the dimensional spellings `DecimalSpec` / `JsonKeysSpec`); the
rendering authorities in [`_sql.py`](../../src/fabulexa_forge/_sql.py)
(`render_decimal_expr`, `render_json_keys_expr`, the two registered JSON
functions, `register_render_functions`). Per-mode
wiring lives with each mode's own compile code. Examples: the per-mode
test suites under [`tests/`](../../tests/).

---

## Boundary

- **Inputs.** A payload column's values as the faithful read serves them —
  a declared-DOUBLE source for `decimal`, a declared-BIGINT sim-offset
  source for `instant`, a declared-VARCHAR JSON payload for
  `json_keys`; the resolved `EffectiveAnchor` for `instant`; the
  author's election declarations from the config grammar.
- **Outputs.** SQL SELECT-list fragments producing the elected
  representation, compiled by the one authority per election kind.
- **Above the read surface.** No read the reader serves changes under an
  election: the faithful read, the sidecar surface, and every query API
  serve unrendered values, and conformance and the corrupters read
  them unrendered. The reader's one contribution is session setup, not
  reading: `register_render_functions` registers the JSON rendering and
  comparison functions on the emit's connection at open — the same species
  of connection-scoped setup as the session-zone pin
  ([`reader.md`](reader.md)).
- **Closed surface.** The election set covers the three value renderings
  plus the temporal family's spellings only — there is no general "cast
  this column to that type" grammar (§ Rationale).

## Semantics

### The unified render map

On a source declared table and a base render entry, `render:` is one
property-first map answering "how does this column render". Keys are
**source identities** (the `rename` posture: a renamed column stays
addressable by its source name). Map values are:

| Value shape | Meaning |
|---|---|
| bare scalar (`date`, `time`, `timestamp`, `timestamptz`) | Temporal election on a structural instant column ([`temporal-elections.md`](temporal-elections.md)) |
| `{date_parse: "<format>"}` | The declared parse ([`temporal-elections.md`](temporal-elections.md) § The declared parse) |
| `{instant: <temporal election>}` | Payload sim-instant declaration + rendering |
| `{decimal: [p, s]}` | Numeric precision rendering |
| `{json_keys: {keep: [<key>, …], round: {<key>: <digits>, …}}}` | The keys of a JSON payload to publish, and to round; either part alone, or both ([`json-keys.md`](json-keys.md)) |

One column, one election — YAML key uniqueness makes a conflicting pair
unrepresentable. Every entry re-renders the projected column **in place**:
no column is added, and output naming stays governed by the mode's
defaults and `rename`. A key must name a column the table emits; a key
naming an omitted or non-existent column is refused at plan time (the
modes' posture for declarations naming omitted columns). Each value form
has a fixed key domain: the bare shorthand addresses instant-carrying
structural columns only, and the typed forms address payload columns of
the table's kind only — a typed election naming a structural column
(`created_sim_time: {instant: timestamp}`) is refused at plan time, so no
rendering ever has two spellings.

On a source `junction` table the typed forms key the `elem__<f>` element
columns — the junction's source identities, exactly as `columns` /
`rename` and the parse address them — and the source-type gates read each
`elem__<f>` column's declared type. The member pair columns
(`member__<f>__kind` / `member__<f>__id`) are outside the typed-election
key domain — reference identity is key election's surface
([`key-election.md`](key-election.md)). The structural-instant shorthand
keys (`joined_sim_time` / `left_sim_time`) follow the temporal family's
rules. An elected column's source joins the `slice_only` refusal surface
([`slice-only.md`](slice-only.md)) exactly as a `date_parse` source does.

The events *block*'s own map carries one structural shorthand key,
`event_sim_time` — the typed forms are unrepresentable there, not
representable-but-refused. An `events` *source* carries a map of its own,
keyed by audited bare name (an element-field name on a membership source,
the source's `rename` vocabulary), taking the typed forms only: its keys are
payload properties, never a reference or `join_index`. Each entry passes the
table sites' source-type gate, and the source joins the declared tables in the
agreement gate (§ Event-log and after-image reach).

Dimensional keeps its per-column posture: `derived: {decimal: …}` and
`derived: {json_keys: …}` are members of the derived one-of, siblings
of `derived: {timestamp: …}` (which covers the payload-instant case
there). The cross-mode story: dimensional elects on the column
declaration, source and base elect on the column key.

### The `decimal` election

Output type `DECIMAL(p, s)` (`1 ≤ p ≤ 38`, `0 ≤ s ≤ p`), rendered by the
one decimal authority (`render_decimal_expr`).

| Condition | Result |
|---|---|
| Source value is a finite float within `DECIMAL(p, s)` range | The value rounded to `s` fraction digits; ties round away from zero |
| Source value is `NULL` | `NULL` of the output type |
| Source value overflows `p − s` integer digits | Loud export-time error naming the table, column, and offending value — never a silent `NULL` or saturation |
| Source value is `NaN` / `±Infinity` | The same loud export-time error — no decimal representation exists |
| A reconstructed `history` value is no DOUBLE | As `NULL` in a typed column; the text itself in the event log and a stream ([`declared-types.md`](declared-types.md) § Reading a `history` value) |
| Source column's declared type is not DOUBLE — the contract's one floating-point type | Plan-time error; integers and VARCHARs have no precision to elect |

Every mode rounds the `DOUBLE`, never its text: a `history` text is read as a `DOUBLE` first, so
one value is one number in every mode and at every horizon.
Rounding is a pure function of the value — no anchor, no zone, no tzdata
qualifier. The tie rule is stated (away from zero) and testable on exact
binary halves; values that are not exact binary halves round by their
actual binary value, which is the honest reading of a float64 source.

### The `instant` election

An author assertion that a payload BIGINT column carries sim-time ns,
plus a rendering from the instant vocabulary
([`temporal-elections.md`](temporal-elections.md) § The election
vocabulary). Everything downstream of the assertion is the temporal
family's contract:

| Condition | Result |
|---|---|
| Election present, anchor resolves | The elected rendering via the shared wallclock renderer — identical semantics to a structural instant (DST posture, µs precision or the anchor's elected grain, tzdata qualifier) |
| Election present, anchor is `None` | Load/plan-time error — an elected rendering never falls back to raw integers (the explicit-election posture; source's global anchor requirement subsumes this for source) |
| Source value is `NULL` | `NULL` of the elected type |
| Source column's declared type is not BIGINT | Plan-time error — the assertion is checkable only against an integer sim-offset column |

The assertion itself is author-supplied and unverifiable — the sidecar
declares no instant marker for payload properties, and forge does not
sniff. A wrong assertion renders garbage wallclocks deterministically;
that is the same trust the `date_parse` format receives.

### The `json_keys` election

One election on a JSON payload column, with two optional parts: `keep` names the top-level
keys to publish, `round` the numeric ones to show at a declared number of fraction digits.
[`json-keys.md`](json-keys.md) owns it. Two of its facts matter to this doc:

- `round` is a rendering like the others: it never moves an event set or a version.
- `keep` decides what the column contains, so a write that changes only left-out keys is no
  change of it. It is the one election that moves an event set.

### Cross-mode identity and determinism

One rendering authority per election kind: every mode compiles the same
election to the same expression, so the same emit + config renders
byte-identically in every mode that attaches it. `decimal` and
`json_keys` are pure value functions (no tzdata qualifier) — the
registered JSON functions are pure functions of their arguments, so
routing through them changes nothing in the determinism statement;
`instant` inherits the temporal family's determinism statement.

### Streaming attach

A declared stream's `render:` map accepts `decimal`, `json_keys`,
and payload `instant` entries keyed by the stream's bare property (or
membership field) names.

| Site | Rendering |
|---|---|
| After-image entry of an elected property (`c` / `u`, `join` / `leave`) | The elected text form — the decimal string with `s` fraction digits, the payload's published keys, or the pinned temporal text of the anchor-rendered instant — in place of the raw codec string |
| `d` tombstone | Unaffected — carries no after-image |
| Debezium value schema | Unaffected — elected entries remain string-typed by codec; the election changes value text only |
| Message key, merge order, `seq`, `ts` | Unaffected — identity is key election's, ordering is raw sim-time's, and `ts` remains the event's own separate rendering contract |

The authorities apply at the codec seam — the fold's output values stay raw:
`decimal` applies to the after-image entry's codec string cast back to
its declared `DOUBLE` type (exact — the codec round-trips float64
values), `json_keys` to the payload string directly (it is already
the payload's own text), and `instant` to the codec string cast back to
its declared `BIGINT` type, rendered through the shared wallclock
renderer and pinned to the writers' temporal text form — the same pinned
text the event log's `changes` entries carry (§ Event-log and
after-image reach). All compile through the shared authorities in
the stream's SQL pipeline — the post-fold SELECT that assembles
after-images — so payload assembly receives already-elected text and no
mode carries a second rounding or temporal-text implementation. The
elected text is therefore identical to the table modes' render of the
same value. The stream also hands the fold the keys its `json_keys.keep`
entries publish, which is what its `u` events are decided on
([`json-keys.md`](json-keys.md) § A change to a left-out key is not a change).

An `instant` entry requires a resolved anchor — the eager pass refuses an
anchorless invocation (`TemporalRenderRequiresAnchor`), never falls back
to raw integers. `date_parse` does not attach to streaming (§ Boundaries). The bare
structural shorthand attaches at one key: `created_sim_time`, on a kind stream that
publishes the record's creation instant ([`streaming.md`](streaming.md) § The record's
creation instant), rendered and pinned as an `instant` entry is.

### Event-log and after-image reach (source mode)

The source event log renders `changes` values per **kind**, but elections
are declared per **declared table**, and per events source in its own
`render`. A kind may have several declared tables
(column subsets, `where` row splits), so the reach rule resolves the grain difference
explicitly. Per property of a kind (per element field of a
`(kind, property)` membership — a junction table's `elem__<f>` election
reaches the log's bare field `<f>`, the junction render's own name
strip):

| Declaring parties: tables emitting the property, sources electing it | Its `changes` rendering |
|---|---|
| Every one declares the identical election (two `json_keys.keep` lists with the same keys in another order are identical: a cell shows its keys in its own order) | The elected form, for every source of the kind (a silent source takes it) |
| None elects it (no source elects, and every emitting table is silent or there is none) | The raw codec string |
| The declarations differ — two differing elections, or an electing party beside a silent table (silence on a table asserts the default raw rendering; a silent source asserts nothing) — and the log renders the property | Plan-time refusal (`ElectionKindConflict`) — the log has one rendering per property, and a raw table column beside an elected log is the same mixed rendering |
| The declarations differ, and no log renders the property (no `events` block, no source addressing the kind, or the property outside every addressing source's audited set) | Legal — the tables are independent output surfaces, with no log rendering to disagree about |

The gate is scoped to what the log renders: adding an `events` source
over a kind can make a previously-legal pair of differing — or
elected-beside-silent — table declarations illegal; the moment one log
must render the property, the refusal fires, naming both tables. The
escape hatch is the audited set itself: narrowing the property out of
every source's audited set (`only` / `ignore`) removes it from the gate's
scope, so a deliberately mixed table rendering stays representable — at
the declared price of not auditing the property. A kind audited with no
declared table renders raw codec text unless a source elects
([`source.md`](source.md) § The event log — one rendering per property).

**Every election kind reaches the log.** `decimal` and `json_keys`
entries carry the elected text; an `instant` or `date_parse` election
renders its `changes` entries as the elected temporal value's text.
In-JSON temporal text is pinned to the same per-type forms the writers
pin for CSV ([`writers.md`](writers.md) § Pinned text forms). Naive
`TIMESTAMP` — which the writers deliberately leave at the default
serialization — is pinned here for the in-JSON site:
`YYYY-MM-DD HH:MM:SS.ffffff`, the six-digit µs field omitted entirely
when the instant's microseconds are zero. That *is* the writer's
default-timestamp serialization, stated as a form so the table-column ↔
`changes`-entry identity stays byte-testable. All forms are produced by
explicit formatting in the JSON assembly — never an incidental `VARCHAR`
cast, whose fraction field trims to significant digits and matches no
pinned form.

Under that resolution an elected property renders identically — as text
— in the declaring table's column and in the log's `changes` entries.
The application site is the mode's, not the fold's: the derivations
folds emit codec `VARCHAR` after-images, and the log applies each
authority to the codec string cast back to its declared source type
(exact — the codec round-trips `DOUBLE` and `BIGINT`; a `date_parse` or
`json_keys` source is already `VARCHAR`), applied to the emitted
`[old, new]` values — the site at which key election renders reference
entries; rendering is a pure per-value function, so lag-then-render and
render-then-lag agree over the displayed pair. The diff's *comparison*
inputs are never rendered (below): key election may sit on either side
of the diff because elected surfaces are injective, but rounding is not,
so here the raw-diff rule is load-bearing. The `create` after-image and
every `u` delta carry the elected form, and the export-time guards —
parse mismatch, decimal overflow, the JSON payload guards — fire at the
log site exactly as at a table site: a log can fail loudly on a value no
declared table selects.

**Changeset membership is decided before rendering.** The audited-property diff —
which properties an `update` row carries, and whether the row exists at
all — compares unrendered after-image values, so a presentation choice can
never suppress or renumber a row of the log. A property under
`json_keys.keep` compares the kept members of those values, also unrendered:
`keep` is a choice of content, as `only` and `ignore` are, and a write it
leaves out is no event ([`json-keys.md`](json-keys.md)). Two raw values
that round to one decimal text therefore display as an equal-looking
`[old, new]` pair — the honest rendering, at the elected precision, of a
real underlying change.

## Invariants

1. **Closed election set.** Each election admits one source type, renders
   one declared representation, and refuses out-of-range values loudly
   instead of mangling them. There is no general cast surface.
2. **Default renderings are byte-identical.** A config with no election
   renders exactly the default SQL — DOUBLE payloads verbatim, BIGINT
   payload instants raw ns, JSON payloads untouched.
3. **One rendering authority per election kind.** `decimal` compiles
   through `render_decimal_expr`, `json_keys` through
   `render_json_keys_expr` (the registered function its one
   implementation), payload `instant` through the shared
   `render_anchor_temporal_expr` — no mode carries a second
   implementation, and the elected text is identical at every attach
   site: table column, `changes` entry, streaming after-image.
4. **Rendering never moves an event set or an order.** Changeset membership,
   `update` suppression, and audit `id` numbering compare unrendered values;
   row ordering is over raw sim-time keys and identity. How a value is shown
   can never create, suppress, renumber, or reorder a row. `json_keys.keep`
   is the one election that decides content: it removes the events and
   versions of left-out keys, and reorders nothing.
5. **Determinism.** `decimal` and `json_keys` are pure value
   functions of their inputs; `instant` inherits the temporal family's
   determinism statement.
6. **Above the faithful read.** The reader's read surfaces, the
   derivations layer, conformance, and the corrupters serve and consume
   unrendered values; elections compose in mode compile only. A fold takes
   the kept keys as a plain mapping, for its comparisons alone.

## Validation Rules

| Rule | Checks | Error Message |
|---|---|---|
| `RenderKeyResolves` | Every render-map key names a column the table emits, in its form's domain: the structural-shorthand form requires an instant-carrying structural column; the typed forms require payload columns of the table's kind (`elem__<f>` element columns on a junction; the member pair columns are outside the domain) — a typed election naming a structural column is refused | Per-form message shapes — see [`errors.py`](../../src/fabulexa_forge/errors.py) |
| `ElectionKindConflict` | Across the declared tables of one kind (one `(kind, property)` membership: junction tables) that emit a source property **the event log renders**, and the events sources of it that elect the property in their own `render`, every party declares the identical election — a silent emitting table counts as differing, its column asserting the default raw rendering, a silent source does not; the gate runs only for properties inside some `events` source's audited set; tables differing on a property no log renders are legal (§ Event-log and after-image reach) | `"property '{column}' of kind '{kind}': '{a}' and '{b}' declare conflicting render elections"` — or, silent-table shape, `"… '{a}' declares a render election and '{b}' declares none"` — `{a}` / `{b}` naming the two parties, a source as `events source #<n>` |
| `DecimalSourceIsDouble` | A `decimal` election's source column carries a declared DOUBLE type | `"render key '{column}' on '{table}': decimal rendering requires a DOUBLE source (got {type})"` |
| `InstantSourceIsBigint` | An `instant` election's source column carries a declared BIGINT type | `"render key '{column}' on '{table}': instant rendering requires a BIGINT sim-time source (got {type})"` |
| `TemporalRenderRequiresAnchor` | Payload `instant` elections belong to the explicitly-elected instant set the rule covers ([`temporal-elections.md`](temporal-elections.md) § Validation Rules) | The rule's message |
| `JsonKeysSourceIsVarchar` | A `json_keys` election's source column carries a declared VARCHAR type | `"render key '{column}' on '{table}': json_keys requires a VARCHAR JSON column (got {type})"` |
| Slice-only refusal | An elected source column is not `slice_only` ([`slice-only.md`](slice-only.md)) | The surface's per-mode messages |
| Export-time overflow guard | In-SQL, per the decimal authority: overflow / NaN / infinity | `"column '{column}' on '{table}': value {value} does not fit DECIMAL({p},{s})"` |
| Export-time payload guards | In-SQL, per the JSON authority: a payload that is no JSON object, and a rounded key that is no number, occurs twice or is too long | What each message may show: [`json-keys.md`](json-keys.md) § What an error may show |

The parse-time (Pydantic) validators — decimal bounds, the
`json_keys` shape — live on the election models in
[`config/models.py`](../../src/fabulexa_forge/config/models.py). The
source-type gates cover every attach point of their election, not the
render-key form alone: the dimensional `derived` spellings check the
same rules against their `from` column through the mode's
grain-projection resolution; streaming runs them per declared stream
against the kind's sidecar types (a stream `render:` key must name a
declared property or membership field of that stream's projection) — one
rule per check, each mode's message naming its own addressing.

## Rationale

**The closed set stays closed.** These are elections, not a cast knob:
each admits one source type, renders one declared representation, and
refuses out-of-range values loudly instead of mangling them. `decimal`
on a DOUBLE is the numeric analog of ns→µs truncation — a declared,
deterministic, presentation-precision choice; `instant` is the same
declaration `date_parse` makes for strings, applied to the contract's
own ns encoding; `json_keys` publishes or rounds exactly the keys the
author names.

**Property-first, one map.** A map per election kind lets one column be
claimed twice and needs a cross-map disjointness validator; five kinds
would need ten. Property-first makes the conflict unrepresentable, gives
authors one place that answers "how does this column render", and
matches dimensional's per-column posture — the cross-mode story is:
dimensional elects on the column declaration, source/base elect on the
column key. The declared parse shares the map for the same reason: one
map, no permanent two-map asymmetry.

**Every election kind reaches the log.** A property that renders
wallclock in its table column but raw ns in the same export's `changes`
entries would reproduce, inside one mode, exactly the cross-surface
inconsistency the election surface exists to close — one property, one
rendering, every surface. Pinning the in-JSON temporal text to the
writers' CSV forms keeps that identity byte-testable instead of resting
on an incidental cast.

**Changeset diffs are taken before rendering.** The audited-property diff compares
unrendered after-image values because the alternative lets a presentation election
change row sets: two raw values rounding to one decimal text would
suppress the `update` and renumber every later `id`. Event existence and
numbering are facts of the data the log publishes; a rendering shows values
only — the same line "ordering never derives from a rendered value" draws.
`json_keys.keep` sits on the other side of that line because it chooses the
data: an `update` for a key the log does not show would publish the moment a
hidden value moved.

**One rendering per kind in the log, gated not resolved — and silence
is a side.** The log's `changes` is a per-kind surface fed by per-table
declarations. Conflicting elections are refused (`ElectionKindConflict`)
rather than resolved by precedence, because any precedence would make
the log's rendering depend on declaration order — the same reason the
unified map makes the per-column conflict unrepresentable instead of
picking a winner. A silent emitting table counts as a conflict, not an
abstention: its column ships the default raw rendering, and letting the
lone election win the log would put a raw table column beside an elected
log — inside one export, exactly the mixed rendering the reach rule
exists to close. The loud fix is one repeated line per sibling table;
the deliberate escape is `only` / `ignore` (§ Event-log and after-image
reach). An events source's own `render` is one more party under the same
rule, with one difference: a silent source abstains, because it ships no
column of its own; only its election is a side. The gate still reaches exactly as far as its reason: tables
differing on a property no log renders are legal, because they are
independent output surfaces and refusing them would constrain table
rendering for a log that does not exist — dimensional's per-column
freedom, kept wherever the log imposes no identity.

**Elections ride table declarations.** The log carries no declaration
surface of its own, so a kind audited with no declared table renders raw
codec `changes` text. An events-source `render:` map would add a second
declarer species — bare-name addressing, its own key-domain rule, a
cross-source conflict branch — to serve a case none of the motivating
payloads exhibit, and what its absence costs is the default rendering,
not an inconsistency. The agreement gate states what such a surface
would have to satisfy.

**Ties away from zero.** The rendering engine's native double→DECIMAL
conversion rule, verified on exact binary halves; adopting it keeps the
authority a single cast-shaped expression instead of a hand-rolled
rounding pipeline, and float64 sources make the tie case vanishingly
rare (only exact binary halves tie).

**Streaming gets the text-only elections.** A stream render entry can
change value *text*, which is exactly what a codec surface can carry —
`decimal`, `json_keys`, and the payload `instant` all qualify,
because the `changes` entries already pin an elected instant to a text
form and the streaming after-image carries that same pinned text. What
stays excluded is what the codec cannot carry or already owns: the
event instant's rendering is `ts`'s separate contract (the bare
shorthand addresses the record's creation instant and nothing else on a
stream), and `date_parse` re-reads a
producer string convention the wire has no reason to re-interpret — the
temporal family's own boundary
([`temporal-elections.md`](temporal-elections.md) § Boundaries).

**Not the reader.** Placing elections at the read surface would redefine
"faithful" for every consumer at once — conformance and the corrupters
read through the reader, and each must keep seeing the emit's own
values. Mode-level composition above one shared authority gives the same
cross-mode identity without touching the read surface. The reader's one
involvement — registering the two JSON functions at open — installs
capability, not transformation: no read the reader serves changes. The
folds call the comparison function only where a mode hands them kept keys.

**No `init` proposals, no sidecar extension.** No proposal engine can
know that a DOUBLE is a percentage or a BIGINT payload is an instant;
elections remain author-added edits. A per-column unit/instant
annotation in the sidecar would let upstream declare what forge asks the
author to assert — a plausible future contract extension, but the
contract is external and vendored, and this surface reads it as-is.

## Boundaries

- **No general cast surface.** Integer sources, VARCHAR-to-number
  parses, and free-form type changes stay outside the election set.
- **No streaming `date_parse`** — the payload `instant` election attaches per
  stream, and the structural shorthand at `created_sim_time` alone (§ Streaming
  attach); the rest remains the temporal family's exclusion
  ([`temporal-elections.md`](temporal-elections.md) § Boundaries).
- **No corrupter change** — `schema_drift.retype_to` remains the only
  type-breaking surface; a corrupted payload that is no JSON object, or
  breaks a rounded key, fails the export loudly, the `date_parse` composition posture.
- **No election-specific fingerprint rule** — an election is ordinary
  config content under the incremental driver's fingerprint
  ([`incremental.md`](incremental.md)).
- **The reader seam is registration-only.** `register_render_functions`
  is connection setup at open; no read surface, sidecar accessor, or
  query API is election-aware.
- **No conformance change** — the conformance checks read the base layer unrendered.
  `compare`'s decimal canonical family ([`compare.md`](compare.md)) is
  the one accompaniment that keeps a decimal-elected render comparable;
  no other family, tolerance, or verdict semantics belong to this
  surface.

## Related

| Document | Why |
|---|---|
| [`temporal-elections.md`](temporal-elections.md) | The election-family sibling; the instant vocabulary and anchor rules the payload `instant` election reuses; the `date_parse` semantics the unified map hosts. |
| [`json-keys.md`](json-keys.md) | The `json_keys` election whole: what a cell shows, what counts as a change, what `keep` does not hide, the unseen-key notice. |
| [`key-election.md`](key-election.md) | The sibling cross-mode election surface, including the after-image render sites the source/streaming reach mirrors. |
| [`source.md`](source.md) / [`base.md`](base.md) / [`dimensional.md`](dimensional.md) / [`streaming.md`](streaming.md) | The modes' attach grammars. |
| [`writers.md`](writers.md) | The pinned DECIMAL CSV text form; the per-type temporal text forms the log's `changes` entries pin to. |
| [`reader.md`](reader.md) | The session-setup site (the session-zone pin's species) where the JSON functions are registered at open. |
| [`compare.md`](compare.md) | The decimal canonical family that keeps a decimal-elected render comparable. |
| [`slice-only.md`](slice-only.md) | The refusal surface every elected source column joins. |
| [`anchor.md`](anchor.md) | The wallclock renderer the payload `instant` election compiles through. |

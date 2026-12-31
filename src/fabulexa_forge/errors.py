"""Export-pipeline exception hierarchy for fabulexa_forge.

Three types under one base, covering the three phases of the export pipeline:
config parsing, engine query planning, and writer materialization.

These do NOT subclass the reader's ReaderError; the export pipeline and the
reader are separate failure domains. cmd_export catches (ReaderError,
ExporterError) — the full set of handled failures.
"""

from __future__ import annotations


class ExporterError(Exception):
    """Base for export-pipeline errors (config, build, write)."""


class ConfigError(ExporterError):
    """Loader: the config file is missing, is not valid YAML, or fails Pydantic
    validation (unknown / missing field, or a model validator)."""


class ReadmeOverlayInvalid(ConfigError):
    """The `readme_overlay` file is unreadable, is not UTF-8, or violates the
    slot grammar — content before the first H2, a heading matching neither
    slot form, or a duplicate slot key. Names the offending heading or key."""


class ExportError(ExporterError):
    """Engine: the config is well-formed but does not fit the emit — the
    multi-branch guard or any business rule fails."""


class ReadmeOverlayUnknownTable(ExportError):
    """An overlay `table:` slot names a table the compiled plan does not
    produce. Raised post-compile, before any data or artifact is written.
    Names the slot and lists the plan's output tables."""


class ExportRuntimeError(ExporterError):
    """Writers: query materialization or output file write fails."""


class MultiPartQuery(ExportRuntimeError):
    """A consumer that runs one query met a table compiled to several ordered
    parts (`QuerySpec.parts`). Message names the table and its part count."""


class OutputTargetExists(ExportRuntimeError):
    """An export or a file stream would write over a file or a table that already
    exists. Names them."""


class RebaseError(ExporterError):
    """Base class for anchor-resolution failures (a config/usage error class)."""


class RebaseTimezoneUnresolvable(RebaseError):
    """A base_date resolves but no timezone does (from CLI, config, or the sidecar)."""


class RebaseOriginUnresolvable(RebaseError):
    """A timezone override resolves but there is no origin to apply it to."""


class RebaseDateNotNaive(RebaseError):
    """The winning base_date carries tzinfo/offset."""


class RebaseDateUnresolvable(RebaseError):
    """localize(base_date, timezone) is nonexistent (DST gap) or ambiguous (fold)."""


class RebaseUnknownTimezone(RebaseError):
    """A supplied IANA zone string is not a known zone."""


class RebaseInvalidRuntimeAnchor(RebaseError):
    """The sidecar start_datetime is not a parseable ISO-8601 tz-aware datetime."""


class StreamInitNothingToStream(ExporterError):
    """`init --mode streaming` was run against an emit with nothing to propose.

    Raised when the emit carries no records kind, or no records kind has rows
    (and therefore no membership interval either — an interval requires an
    owner record within the slice). A
    candidate config that cannot stream is not proposed.

    A direct child of `ExporterError`: `init` runs no engine and reads no
    config, so its failure is not an `ExportError`. Caught by the CLI's
    `(ReaderError, ExporterError)` handler.
    """


class IncrementalError(ExporterError):
    """Base for incremental-driver failures (regime, cursor, fingerprint)."""


class IncrementalConfigMissing(IncrementalError):
    """--next requires an `incremental` block in the config."""


class IncrementalAnchorRequired(IncrementalError):
    """A calendar `period` is declared but no EffectiveAnchor resolves."""


class IncrementalPeriodRegimeMismatch(IncrementalError):
    """`sim_period_ns` is declared but an EffectiveAnchor resolves."""


class IncrementalFingerprintMismatch(IncrementalError):
    """Stored drip fingerprint differs from the computed one."""


class IncrementalCursorInvalid(IncrementalError):
    """Cursor state is unreadable or structurally invalid, or absent from a
    non-fresh target — a non-empty DuckDB catalog without _export_meta, or
    CSV non-hidden entries without the cursor file (beyond the CSV window-0
    crash-recovery state)."""


class IncrementalRangeInvalid(IncrementalError):
    """--from/--to fail to parse, localize, or order in the active regime."""


class IncrementalRangeTargetExists(IncrementalError):
    """--from/--to refuses an `out` that already exists; a range never
    appends into or overwrites an existing target."""


class ClockSpeedUnresolvable(ExporterError):
    """A realtime stream run resolves to realtime (a realtime `clock` config, or
    `--speed`/`--idle-cap` given) but no speed is resolvable — e.g. `--idle-cap` over a
    fast/absent config with no `--speed`.

    A direct child of `ExporterError` (sibling of `ConfigError`, `ExportError`,
    `ExportRuntimeError`, `RebaseError`, `IncrementalError`,
    `StreamInitNothingToStream`); deliberately NOT an `ExportError`, since clock
    resolution runs no engine and reads no config, exactly as
    `StreamInitNothingToStream` is placed. Caught by the CLI's
    `(ReaderError, ExporterError)` funnel as exit 1.
    """


class KafkaBootstrapUnresolvable(ExporterError):
    """sink='kafka' but no bootstrap-servers string resolves from --bootstrap-servers,
    the config `kafka` block, or FABEXPORT_KAFKA_BOOTSTRAP. A direct child of
    ExporterError (sibling of ClockSpeedUnresolvable); caught by the CLI funnel."""


class KafkaClientUnavailable(ExporterError):
    """sink='kafka' but confluent-kafka is not importable — the optional `kafka` install
    extra is absent. The message names the fix (install the extra). A direct child of
    ExporterError; caught by the CLI funnel."""


class KafkaDeliveryError(ExportRuntimeError):
    """A Kafka delivery failure: connection, topic creation, produce, or flush failed; a
    delivery callback reported failure; flush left unacked messages; or a pre-existing
    topic has a partition count other than 1. A child of ExportRuntimeError (the writer
    failure domain), since it surfaces at the sink boundary."""


class KafkaConsumeError(ExportRuntimeError):
    """A Kafka consume failure: subscription, metadata, poll, offset read, or close
    failed. A child of ExportRuntimeError; caught by the CLI's (ReaderError,
    ExporterError) funnel as exit 1."""


class MixerExtraUnavailable(ExporterError):
    """`fabulexa-forge mixer` was invoked but FastAPI / the ASGI server is not
    importable — the optional `mixer` install extra is absent. The message names the
    fix (install the extra). A direct child of ExporterError (sibling of
    KafkaClientUnavailable); caught by the CLI's (ReaderError, ExporterError) funnel
    as exit 1."""


class CorruptError(ExporterError):
    """Base for corrupter-engine failures. A direct child of ExporterError (the
    package's CLI-funnel base, sibling of IncrementalError and the Kafka / Mixer
    errors), so `fabulexa-forge corrupt` catches it under the same
    (ReaderError, ExporterError) handler cmd_export uses and exits 1."""


class CorruptValidationError(CorruptError):
    """An emit-dependent check fails: a business rule (table / column existence
    and column eligibility, each resolved against the schema as of the
    operation's position -- the evolved-schema simulation), a source emit that
    fails a C1-C26 check (the corrupter refuses a non-conformant input), a
    schema_drift retype that cannot cast or names an unrecognized DuckDB type,
    or an out_dir that already holds an emit. The message names the operation
    index and the offending table / column / rule -- or, for a non-conformant
    source, the failing check ids."""


class SourceNameCollision(ExportError):
    """Two resolved output tables share a name, or two columns of one resolved
    output table share a name, after defaults and `rename` are applied. Never
    silently suffixed or dropped — the author resolves it via `rename`."""


class SourceKindLabelUnknown(ExportError):
    """A `source.kind_labels` key names no records kind in the sidecar
    (no `records__<kind>` table) — the sidecar-facts-gate-declarations
    posture. Message: `"kind_labels: kind '{kind}' not in this emit"`."""


class SourceKindLabelCollision(ExportError):
    """After labeling, kind -> rendered name is not injective over the
    emit's whole kind universe: a label equals another kind's label or an
    unlabeled kind's own name, so two kinds would be indistinguishable in
    a `<f>_kind` column. Message:
    `"kind_labels: label '{label}' collides with kind '{kind}'"`."""


class SourceItemTypeCollision(ExportError):
    """Two events sources resolve one item-type over two audited item
    spaces (different kinds, or a membership source sharing any source's
    item-type), or a resolved item-type equals the rendered name of
    another kind (any kind, for a membership source) — ranged over the
    emit's whole kind universe. Messages per the design doc § Business
    Rules row."""


class SourceAnchorRequired(ExportError):
    """A `mode: source` export ran with no resolved `EffectiveAnchor`. Source
    renders every structural sim-time column as wallclock and never falls back to
    raw nanosecond integers; the emit declares no `runtime` block, and no
    `rebase`/CLI override supplied one."""


class SourceUnclassifiedColumn(ExportError):
    """
    A records-category column matched no records-column taxonomy role during
    source export planning.

    Raised at plan/validation time, before any output is written. Names the
    table and column. The exporter-side counterpart of C5's recorded failure: a
    contract column family forge does not know is an error, never a silent
    pass-through.
    """


class SourceTableKindUnknown(ExportError):
    """A declared `kind` has no `records__<kind>` table in the sidecar.

    Raised by `check_kind_declared`, the shared kind-existence check consumed
    by both `tables` entries and `events` sources. The message is
    prefixed with the declaring unit's label, verbatim — `table '<name>'`
    for a `tables` entry, `events source #<n>` (1-based, declaration order)
    for an `events` source.
    """


class SourceTableMembershipUnknown(ExportError):
    """A declared `membership` reference resolves to no
    `membership__<K>__<p>` table in the sidecar. Owner-prefixed message,
    per `SourceTableKindUnknown`."""


class SourceColumnUnresolved(ExportError):
    """A `columns` / `rename` / `only` / `ignore` entry names no column or
    property of its source surface — including a non-elected, unrendered
    identity surface name, and, under a windowed invocation,
    `last_mutation_sim_time` (the windowed state render omits it —
    horizon honesty). The message names the election or the omission
    reason, not just the entry."""


class SourceColumnNotAddressable(ExportError):
    """A declaration entry names a mechanism column (`fork_path`,
    `record_index` outside its role as a table's elected identity surface,
    `ref_index__*`), or a `columns` entry names a state table's *elected*
    identity surface — identity is election-governed there, not
    selection-governed."""


class SourceSliceOnlyRead(ExportError):
    """A declaration entry (`columns` / `rename` / `only` / `ignore`) names
    a `temporal_class: slice_only` column — the column carries no
    deliverable value under the export-wide slice_only policy, so the
    reference is unsatisfiable rather than silently omitted."""


class SourceEventSourceOverlap(ExportError):
    """Two `events.sources` entries resolve overlapping populations
    (records sources distinct by kind, membership sources by
    `(kind, property)`) — each population may be audited by exactly one
    source, so the total event order stays tie-free and no event is
    double-logged."""


class SourceWhereColumnUnresolved(ExportError):
    """A `where` key is not a records column of the declaring unit's subject
    kind (the owner kind for a membership unit) that row selection can read:
    keys are source column names — a `prop__<p>`, `origin`, `origin_number`,
    or a `ref_kind__<p>` — so an identity or lifecycle column, a membership
    element field or `member__` column, a bare property name, and an unknown
    column all land here. On a membership unit an `elem__<f>` /
    `member__<f>__kind` / `member__<f>__id` key resolves against the
    membership table instead (row-predicates.md), and one that table lacks lands here
    too; a structural membership column (`fork_path`, `record_id`,
    `join_index`, `joined_sim_time`, `left_sim_time`) stays refused. Message
    per source.md § Validation Rules: `"{owner}: where key '{key}' is not a
    records column of kind '{kind}' that row selection can read"`; for an
    element / member key the membership table lacks: `"{owner}: where key
    '{key}' is not a column of membership table '{table}' that row selection
    can read"`."""


class SourceWhereNotConstant(ExportError):
    """A resolved `where` column's `temporal_class` is not `constant` —
    `tracked` and `slice_only` each carry their own message variant, per
    doc § Business Rules. `where` keys are this rule's to refuse; the
    existing `SourceSliceOnlyRead` population does not extend to them."""


class PredicateValueUncastable(ExportError):
    """A predicate element does not cast to its column's declared type; every
    mode, at load. Message: `"{location}: '{element}' does not cast to
    {type}"`, the location being the config path the author wrote."""


class PredicateValueOutsideDomain(ExportError):
    """A predicate element is outside its column's declared domain; every
    mode, at load. The message names the config location, the element, what
    the domain is, its first 40 values (the remainder counted) and the
    closest declared value when one is close."""


class PredicateSelectsNothing(ExportError):
    """A not_in over a closed domain excludes every value and NULL."""


class StateLifecycleUnknown(ExportError):
    """A `state` key is not a lifecycle of the unit's subject kind, or the kind
    is an engine kind (state-selection.md). Message names the location, the key, the
    kind's lifecycles in registry order (or "runs no lifecycle") and the
    closest match when one is close (difflib, default cutoff)."""


class StateColumnAsWhereKey(ExportError):
    """A `where` key is `prop__state__<L>` (row-predicates.md), on any unit of
    any mode. Message: "{location}: select the state of lifecycle '{L}'
    with `state: {{{L}: …}}`". Raised before the mode's creation-constant gate, so
    source and streaming name this error, not their not-constant error."""


class JourneyLifecycleUnknown(ExportError):
    """A journey `lifecycles` entry is not in `types[kind].lifecycles`, or
    `kind` is not a declared type. Message names the location, the entry,
    the kind's lifecycles and the closest match."""


class FkIntoJourneyTable(ExportError):
    """An `fk` names a `grain: journey` dimension. A journey's rows are a
    record's lifecycle intervals, compiled one part per lifecycle, and an
    fk names a record: its population would plan every lifecycle's
    intervals inside the referring table's one query. Message names the fk
    column, the journey table and its kind."""


class FkValueNotReference(ExportError):
    """An `fk: {via: value}` on a grain that is not history_point or
    history_interval, or over a property that is not a reference. Message
    names the fk column and either the grain and the two grains that carry a
    history value, or the kind and property."""


class MembershipOwnerWhereNotConstant(ExportError):
    """A dimensional membership grain's `where` key names a records column of
    the owner kind whose gating column's `temporal_class` is not `constant`
    (row-predicates.md): the owner side is read through the selection spine at the
    tape's end, so only a creation-constant column selects the same rows at
    every horizon."""


class BaseExcludeUnresolved(ExportError):
    """A `base.exclude` entry names no records kind."""


class BaseRenameUnresolved(ExportError):
    """A `base.rename` entry's `table` is not a surviving `records__<kind>`, or a
    `columns` key does not name a state-at column of that kind."""


class BaseRenameSliceOnly(ExportError):
    """A `base.rename` entry's `columns` key names a column omitted by the
    `slice_only` policy — the rename is unsatisfiable rather than silently ignored."""


class BaseOriginNotIncluded(ExportError):
    """A `rename` or `render` key names `origin` or `origin_number` while
    `base.include_origin` is not on, so the export has neither column."""


class BaseNameCollision(ExportError):
    """Two resolved base output tables share a name, or two columns of one output
    table do, after presentation defaults and `base.rename`. Never suffixed."""


class ElectionKindUnknown(ExportError):
    """A `keys` entry names a kind with no records table in the emit."""


class ElectionPresentationUndeclared(ExportError):
    """presentation_id is elected or published on a kind with no
    presentation_keys claim — a `keys` election, a dimensional FK's
    `target_key: presentation_id` (inherited or explicit), or a stream
    publishing a non-elected presentation_id. Runs on every kind target."""


class ElectionDimKeyDisagrees(ExportError):
    """A dimensional FK's resolved surface (inherited from the destination
    dim's source kind's election, with no explicit target_key override)
    is not among the destination dim's declared key columns' sources;
    names the dim, its key sources, and the elected surface."""


class ElectedKeyDuplicate(ExportError):
    """The render-time uniqueness guard: over a composed identity
    relation, row count, COUNT(DISTINCT record_id), and COUNT(DISTINCT
    elected value) are not all equal, or an elected value is NULL; names the
    table or edge and the surface."""


class TemporalRenderRequiresAnchor(ExportError):
    """An explicitly-elected instant rendering (dimensional `as`, the
    `scd_window` object form, a source/base `render` entry, or a stream
    `render` map's `instant` entry) has no resolved effective anchor. An
    elected rendering never falls back to raw integers — without a declared
    calendar the offset is uninterpretable."""


class DateParseSourceColumn(ExportError):
    """A `date_parse` source does not carry a declared VARCHAR type behind
    it (the sidecar type for `prop__` columns, or the `history` table's
    `value` column type on the history_interval grain) — a structural,
    virtual, or grain-constant source, or a non-VARCHAR declared column. In a
    source table a reference property is refused too: its values are ids."""


class DateRefOutOfRange(ExportError):
    """A `date_ref` column carries a non-NULL date outside the declared
    `date_dimension` range — a reference no `dim_date` row answers. Raised
    before any write. Message: `"table '{table}' column '{column}': date key
    {key} lies outside date_dimension {from}..{to}"` — `{key}` the integer
    as it appears in the column, `{from}` / `{to}` ISO dates."""


class RenderKeyResolves(ExportError):
    """A source declared-table or base-entry `render` key does not name a
    column in its value form's key domain: the bare shorthand form requires
    an instant-carrying structural column of the table's category (per the
    reader's `structural_instant_columns`); a typed election
    (`date_parse` / `instant` / `decimal` / `json_keys`, and source's
    `duration` / `bool_parse`) requires a
    payload column of the table's kind (`elem__<f>` element columns on a
    junction; the member pair columns are outside the domain) — a typed
    election naming a structural column is refused, so no rendering ever has
    two spellings. The event log's one legal key is `event_sim_time`
    (mode-definitional); any other key is refused the same way. A stream's
    `render` key must likewise resolve to a declared property or
    element-schema field of that stream's own projection (`decimal` /
    `json_keys` / `instant` / `duration` / `bool_parse`; the bare shorthand and
    `date_parse` are
    unrepresentable there, and a membership stream's reference-field pair is
    outside the domain)."""


class ElectionKindConflict(ExportError):
    """Across the declared tables of one `(kind, property)` membership
    (junction tables share the membership grain) that emit a source
    property the event log renders, every table must declare the identical
    render election — a silent emitting table counts as differing, its
    column asserting the default raw rendering, and two `json_keys` `keep`
    lists with the same keys in another order do not. Scoped to properties inside
    some `events` source's audited set; tables differing on a property no
    log renders are legal. Message names the property, the membership, and
    the two disagreeing tables — either the "conflicting elections" shape
    (both elect, differently) or the "declares none" shape (one elects, one
    is silent)."""


class DecimalSourceIsDouble(ExportError):
    """A `decimal` election's source column does not carry a declared DOUBLE
    type — the contract's one floating-point type; integers and VARCHARs
    have no precision to elect. A history fact's `value` whose property's column a
    corrupt run dropped has no type, so no election over it is refused for one."""


class DurationSourceIsInteger(ExportError):
    """A `duration` election's source is not a payload column of a declared
    integer type: a DOUBLE or VARCHAR holds no whole nanoseconds, and a
    structural column is an instant, an index or an id, not a length."""


class DurationNotWhole(ExportError):
    """On an unmarked bundle, a value under a `duration` election is not a whole
    number of the elected unit. A table's is raised by the query that renders
    the value, so an export's writer wraps it (it is the `ExportRuntimeError`'s
    cause); a stream's before the first event. Message: `"column
    '{column}' on '{table}': value {ns} ns is not a whole number of {unit}"`,
    `{table}` an output table or a stream."""


class BoolParseSourceIsVarchar(ExportError):
    """A `bool_parse` election's source is not a payload column of the declared
    type VARCHAR: any other type's values are no texts to match, and a
    structural column is an id or an instant, not a truth value. In a source
    table and a kind stream a reference property is refused too: its values are
    ids, which render in the target's elected key."""


class BoolTextUnmatched(ExportError):
    """On an unmarked bundle, a value under a `bool_parse` election is neither of
    its two texts. Raised where `DurationNotWhole` is: a table's by the query
    that renders the value, a stream's before the first event. Message:
    `"column '{column}' on '{table}': value '{text}' is neither '{true}' nor
    '{false}'"`, `{table}` an output table or a stream."""


class InstantSourceIsBigint(ExportError):
    """An `instant` election's source column does not carry a declared
    BIGINT type — the assertion is checkable only against an integer
    sim-offset column."""


class JsonKeysSourceIsVarchar(ExportError):
    """A `json_keys` election's source column does not carry a declared
    VARCHAR type — electing the column asserts it is a JSON object payload.
    In a source table and a kind stream a reference property is refused too: its
    values are ids."""


class JsonKeepOnHistoryGrain(ExportError):
    """A dimensional `derived: json_keys` column on a `history_point` or
    `history_interval` grain sets `keep`. The grain has one row per write, so
    a write to a left-out key would be a row. Message: `"column '{column}' on
    '{table}': json_keys.keep is not available on a {grain} grain, which has
    one row per write; use an scd: type2 dimension"`."""


class StreamRenameUnresolvable(ExportError):
    """A stream's `rename` key names neither a selected property
    (kind-shaped) or field (membership-shaped) nor a published identity
    surface's contract column name — rename keys are source identities and
    must name a member of the stream's own projection or its published
    identity set — or its `{id, kind}` object names a key that publishes one
    field, not a reference pair. Message, engine-wrapped with the declaring
    stream's name:
    `"stream '{name}': rename key '{key}' names no selected property"`
    (field-variant for membership); when the key is itself a KeySurface name
    this stream simply does not publish, the message appends the published
    set. For the object: `"stream '{name}': rename key '{key}' takes one output
    name, not {{id, kind}}: it publishes no reference pair"`."""


class StreamKindFieldRequired(ExportError):
    """A stream's `rename` drops the kind field (`kind: false`) of a reference
    that may name more than one kind by the bundle's sidecar
    (`references_kinds`): the id alone could not be joined. Message,
    engine-wrapped with the declaring stream's name:
    `"stream '{name}': rename.{key}.kind is false, but '{key}' may name more
    than one kind ({kinds}): its id cannot be joined without the kind field"`."""


class StreamOutputNameCollision(ExportError):
    """Two of a stream's resolved after-image output keys collide — two
    rename targets, a target vs an unrenamed bare default, a renamed
    reference pair member vs anything — or an output key equals a reserved
    name on that stream: a published identity surface's resolved output key,
    or the membership `event` column. Message, engine-wrapped with the
    declaring stream's name:
    `"stream '{name}': output name '{key}' collides with '{other}'"`."""


class StreamKindLabelUnknown(ExportError):
    """A `kind_labels` key names no sidecar kind (no `records__<kind>`
    table) — the sidecar-facts-gate-declarations posture. Message:
    `"kind_labels: '{kind}' is not a kind in this emit"`."""


class StreamKindLabelCollision(ExportError):
    """A `kind_labels` label, or a per-stream `kind_label`, equals a
    *different* kind's rendered name (its label, or its verbatim name when
    unlabeled) — the masquerade refusal. Two streams sharing one
    `kind_label` is legal; this is not a cross-stream uniqueness rule.
    Message: `"kind_labels: label '{label}' collides with kind '{kind}'"`
    (config-level) or `"stream '{name}': kind_label '{label}' collides with
    kind '{kind}'"` (per-stream)."""


class StreamWhereNotConstant(ExportError):
    """A `where` key names a records column of the subject kind (the
    declared kind for a kind stream, the owner kind for a membership stream)
    whose gating column's `temporal_class` is not `constant` — a stream
    replays every instant of the tape, so only a value identical at every
    horizon can select rows without making the event set time-dependent.
    Message: `"stream '{name}': where key '{key}' is not creation-constant
    ({class})"`."""


class StreamWhereColumnUnresolved(ExportError):
    """A `where` key names no records column of the subject kind that row
    selection can read — structural columns and unknown columns land here,
    as does an `elem__<f>` / `member__<f>__kind` / `member__<f>__id` key a
    membership stream's table lacks (one it carries resolves, row-predicates.md).
    Message:
    `"stream '{name}': where key '{key}' is not a records column of kind
    '{kind}' that row selection can read"`; for an element / member key the
    membership table lacks: `"stream '{name}': where key '{key}' is not a
    column of membership table '{table}' that row selection can read"`; for a
    `state` entry whose state column an unmarked bundle lacks: `"stream
    '{name}': state key '{lifecycle}' reads column '{column}', which is not a
    records column of kind '{kind}'"`."""


class StreamChangeScopeUnresolvable(ExportError):
    """An `only` / `ignore` entry names no `prop__` column of the stream's
    kind. Message: `"stream '{name}': {field} entry '{property}' has no
    prop__{property} column on kind '{kind}'"` (`field` is `only` or
    `ignore`)."""


class StreamIdentityMissingElected(ExportError):
    """A stream's declared `identity` omits its own gated elected surface —
    a topic must publish the surface it keys on. Message:
    `"stream '{name}': identity omits the elected surface '{surface}'; a
    topic must publish its own key"`."""


class StreamIdentityUnavailable(ExportError):
    """A stream publishes `presentation_id` on a kind (the owner kind, for a
    membership stream) that mints no surrogate. Message:
    `"stream '{name}': the kind '{kind}' mints no presentation_id"`."""


class StreamPropertyNotAddressable(ExportError):
    """A kind-shaped stream's `properties` names an identity surface
    (`record_id`, `record_index`, `presentation_id`) — identity is projected
    through `identity`, never selected through `properties`, so a
    same-named producer payload property is unaddressable, full stop.
    Message: `"stream '{name}': '{property}' is an identity surface —
    declare it in identity, not properties"`."""


class InstantFormatMissing(ExportError):
    """A config ships columns the sidecar marks moments (`time: instant`) and
    names no format for them. The message lists every such column with the
    setting to add (docs/architecture/date-formats.md). Raised as the config is
    checked against the emit, before any row is read or written."""


class QueryTableRefused(ExportError):
    """A query table is refused for what its columns or its rows show: the query
    fails; a result column has no usable name; its key, descriptions or links name
    a column or a table that does not exist; its key repeats; a link's value has no
    row in its target. On a bundle `corrupt` marked only a query that fails on a value
    is; the rest are notices. Names the query table, and leaves nothing written."""


class SupplementFileMissing(ConfigError):
    """A supplement's resolved `file` does not exist or is not a regular file,
    or the config has no directory to resolve it against."""


class SupplementFileInvalid(ConfigError):
    """A supplement's file is not UTF-8, is not valid CSV under the strict
    dialect, or has a data row whose field count differs from the header's."""


class SupplementHeaderMismatch(ConfigError):
    """A supplement's CSV header differs from the declared column names in
    count, order, or spelling; the message names the first differing position."""


class SupplementValueInvalid(ExportError):
    """A supplement cell does not cast to its declared type; names the table,
    the column, the 1-based data row, and the cell text. Raised at plan
    compile, before any write."""


class SupplementSourceIsOutput(ExportError):
    """A file supplement's resolved source path is a file this invocation
    writes or lies under a directory it removes. Raised before any write. A full
    export's target rule (`exporters.output_target`) refuses first, naming the
    path, a source at the `.duckdb` path or at a CSV target's companion path."""

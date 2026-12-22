# Loom on base format 20: what the re-pin adds

What loom meets when it pins a forge built on base format 20, beside
[`loom-base-format-19.md`](loom-base-format-19.md) and
[`loom-base-format-15.md`](loom-base-format-15.md), which still state the playback seam
and the stream head. Loom's first half is on its branch `loom-port`, pinned at
`5bb1fa2d`; this note says only what the second half meets. No call on the playback
surface changes beyond the one the 19 note gives (a shaped head resolves its own
supplements). What moves is the packs, a value that can now be emptied, the answer
key, the fixture builder, the origin columns in exports, and some values that read
differently.

Loom's re-pin is loom's own step. Nothing here is a forge task.

## Pin and packs

`open_emit` refuses every `base_format_version` but the supported one, so a format-19
pack does not open. No pack is published yet for base format 20; the next dataset
release carries one, so loom main moves with that release, as planned.
`fabulexa-forge datasets list` shows no entries and says why.

## An empty value can come later in a series

A `history` row after a series' first may now hold NULL: the property was emptied at
that instant, and holds no value until a later row fills it again. Only a column whose
sidecar entry carries `may_be_emptied: true` has one; among the published worlds only
Cascade does. The mark says "may", not "does": a marked column need never be emptied.

- `events` and `window` deliver an update whose value is null, and `state` and
  `snapshot` show the cell empty from then on, until the next value.
- Loom must not read null as "no change", nor keep the last value on a board.
- Debezium value fields are optional already, so the stream head's schema does not
  change.
- **A tracked reference can become empty.** A strip keyed or joined on it needs a place
  for "nobody".

## When a record was created, on a stream

A kind stream can now name its record's creation instant (`created_sim_time: placed_at`),
so a table built from the topic has the column the source export has. It is opt-in: a
stream config without the field gives the bytes it gave. What the stream head delivers is
in [`loom-base-format-19.md`](loom-base-format-19.md) § When a record was created, on a
stream.

## Origin leaves the exports

`origin` and `origin_number` say which step of the simulation made a row, and can give
away a planted cause, so forge's exports leave them out unless the author asks
([`origin-columns.md`](../architecture/origin-columns.md)). Tier-1 playback is unchanged:
`identity` still offers both, and `None` still includes them. A shaped head over a
published world's config loses these columns: ride-sharing's `rider_trip_number`,
saas-billing's `seat_number`, security-logs' `fleet_number` and `provisioning`. A base
export (which no head opens) drops both from every table unless its config sets
`base: {include_origin: true}`, which is for a teacher's file only.

## The answer key is version 5

`defects.json` carries `defect_manifest_version` 5. The second vocabulary is gone:
`impact` holds check codes, C3 to C26, or `none`, and no member names a rule beside
them. A loom check that pins version 4 fails; what changed for a reader is in
[`defects-json-5.md`](defects-json-5.md). The headless run over a corrupted tape still
ends at `slice_at`.

## The fixture builder

`build_fixture_emit.py` uses forge's `tests/_support/sidecar_builder.py`:

- `key` is gone from `TypeDecl` and `LifecycleDecl`; `LifecycleDecl.roles` is new, a
  tuple of `RoleDecl(name, kind, collection)`, `()` for none.
- A binding row that names an undeclared role is refused.
- A holder or waiter field is named `subject`.
- C21 to C26 now judge the fixture: no instant past the slice, no tie or repeated value
  in a series, `record_index` in creation order, `required` and never-NULL columns
  filled, a presentation key for every kind with a `presentation_id`, and no hold or
  wait outliving its record, run or state.

## Values that read differently

- **`origin` of a made row** is `made_by:<lifecycle>.<state>.<step>`, where it was
  `made_by:<type>.<step>`; streams and named entries show names. Compare it, never
  parse it.
- **Identity.** The emits were made again after the format froze, and the invented
  values were drawn again, once, in every projected world but ride-sharing and Cascade:
  the names of people, companies and products, their addresses, birth dates and emails.
  A board text or test that quotes one is stale. Ids, counts, keys, event dates, amounts
  and states did not change. From these emits on, rewording a projection's description
  renames nobody.

## An ask forge cannot answer

A playback ask that forge cannot answer raises `PlaybackRefused`, imported from
`fabulexa_forge.playback`: a statement that failed (DuckDB's memory limit, an unreadable
`run.duckdb`) or a data guard that refuses the ask whole (a key the shape declares unique
is not, a calendar key outside its range). It covers every ask: tier 1's `events`,
`snapshot` tables and both halves of `seek`, tier 2's `window` and `state`, and a stream
head's `events` and `seek`; for a lazy ask it comes from the pull. Its message is the
reader's or the exporters' own, and that error is its `__cause__`. `PlaybackError` still
means the caller broke the seam's contract. Opening a head is not an ask: what it raises
is unchanged. Loom's `heads.asking` can narrow its catch-all to `PlaybackRefused`.

## Fixed bounds and one rendering

- **A range or `--next` window across a clock change.** Forge counted a wall-clock bound
  from the tape's start on the two wall clocks, so between November and March a bound in
  Portland was an hour early (`--to 2025-12-07T00:00:00` ended at 23:00 PST on the 6th).
  A bound is now the zone's own instant. Loom's `wall` workaround in
  `tests/integration/test_cascade_board.py` (the start's wall clock plus the elapsed
  time) can go. A drip begun before the fix refuses its next window (fingerprint
  mismatch, naming the clock change); start it again into a fresh target.
- **Instants inside `changes`.** A whole export and a range of one config write them
  alike. The log takes an instant's rendering from the declared table whose `render`
  elects it, so a config without `invoices` writes `issued_at` as nanoseconds on every
  path. Compare `versions` whole at the daily edge with the same config on both sides.

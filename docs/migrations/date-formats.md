# Dates have a named format: what a consumer reads and a config must say

For whoever pins a forge with the date-format change: a dataset author, and loom, which reads
streams through `fabulexa_forge.playback`. A consumer's re-pin is its own step; nothing here is a
forge task. The page behind it: [`../architecture/date-formats.md`](../architecture/date-formats.md).

**Nothing changes over data without marks.** An emit whose `base.json` has no `time: instant`
exports, streams and plays byte for byte as before. The rest of this note is about an emit that
has them.

**A marked date without a format is refused.** `InstantFormatMissing`, a child of `ExportError`,
is raised as a config is checked against the emit, before a row is read: by the CLI's `export` and
`stream`, by `open_shaped_playback` and by `open_stream_playback`, and as a mixer run is seeded.
Its message lists every such column with the line to add. It takes the place of the notice
`instant-written-as-nanoseconds`, which now comes only from emits without marks.

| In a stream config | Before, on a marked emit | Now |
|---|---|---|
| `properties: [due_on]`, no `render` entry | `"due_on":1900800000000000` and a notice | refused |
| `render: {due_on: {instant: nanoseconds_from_start}}` | refused at load | `"due_on":1900800000000000`, no notice |
| `render: {due_on: {instant: epoch_seconds}}` | refused at load | `"due_on":1705968000` |
| `render: {due_on: {instant: timestamp}}` | `"due_on":"2024-01-23T00:00:00"` | the same |

To keep what a raw stream sent, name `nanoseconds_from_start` for each date the refusal lists.

**A date may now be a JSON integer by choice.** Under the three `epoch_*` formats and
`nanoseconds_from_start` the field is an integer, `int64` in a Debezium value schema, also for a
stream's `created_sim_time`. A consumer that turns an elected instant's text into a time asks the
stream's `render` which form it has; the type of the value says it too. Epoch time is rounded down
to its unit and negative before 1970. An `epoch_microseconds` value stays below 2^53 until
the year 2255, so JavaScript reads it exactly; a raw count passes 2^53 after 104 days.

**Without a start date** (`runtime` absent and no `rebase`) only `nanoseconds_from_start` is
accepted. A stream's `created_sim_time` takes it too, where it was refused before.

**A bare base export** still ships the raw count. A base config that renames or describes a marked
date must give it a format in `base.render`.

**In a manifest** a column in epoch time has `"unit": "seconds"` (or `milliseconds`,
`microseconds`), `"time": "instant"` and a new optional key `"since": "1970-01-01T00:00:00Z"`.
The manifest's format version stays 7.

**Tier-1 playback** (`open_playback`) takes no config and is unchanged: its events carry the base
layer's own values.

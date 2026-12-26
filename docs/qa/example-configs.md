# Example configs: what their comments leave to us

The configs in `docs/examples/<world>/` that a pack carries are read by the person who
downloaded it. Their comments say what the config does and why, with counts of the bundle
beside it. What only a maintainer needs is on this page: which emit a config was written
from and checked on, how it is checked, and what was left out on purpose.

**The rule for a config's comments:** no commit, pull request, release tag, sprint or
skill; no path that is in this repo and not in the pack (`docs/`, `tools/`,
`labels.yaml`, `expected-empty.yaml`); commands as they run in the folder of the extracted
pack. A new emit moves the counts in the comments and one row of the table below.

## Which emit

All are base format 20. Each config was first written on the emit of composite
`4a284c048` (base format 19), from `fabulexa-forge init`, the emit's `ATLAS.md` and the
export-config or corrupt-config skill, and then checked count by count on the emit named
here. Cascade's have no row: they were written on base format 20, on the published copy of
the world's one pinned run.

| World | Checked on composite | Tag | What moved since `4a284c048` |
|---|---|---|---|
| nhs | `116b9919c` | `base-format-20-freeze-7` | composite #221: the maternity stream, three obstetric consultants, one survey invitation per patient. 15,481 patients became 15,359, 6,614 emergencies 6,566, 9,668 bookings 9,580; `corrupt.yaml`'s rates were sized on the old counts |
| parent-child | `116b9919c` | `base-format-20-freeze-7` | no row |
| retail | `116b9919c` | `base-format-20-freeze-7` | composite #220, the deals email list and its Black Friday deal visits; #223, prices and margins by category; then prices and invented names by market tier too: no count moved |
| ride-sharing | `116b9919c` | `base-format-20-freeze-7` | composite #221: 10,000 generated riders |
| ride-sharing-marketplace | `116b9919c` | `base-format-20-freeze-7` | composite #221: rider status, the surge rule |
| saas-billing | `116b9919c` | `base-format-20-freeze-7` | composite #220: a cancelling month before every cancellation, no offboarding state, the data ends 2030-12-31 23:59:59.999999999, every user renamed |
| security-logs | `116b9919c` | `base-format-20-freeze-7` | no row; `corrupt.yaml` was written on `65e40fad5`, and writes the same defects |

What the moves did to the profiles is in
[`merge-gate/domain-reading.md`](merge-gate/domain-reading.md).

saas-billing's `custom_tier.csv` was derived on `65e40fad5`; on `116b9919c` the rule
picks the same four companies in the same order, with the same review dates.

## How they are checked

- `expected-empty.yaml` lists the tables a mode may ship empty, for
  `tools/qa/zero_rows.py`.
- security-logs promises that no row, event or page of its unlabeled tier (`source.yaml`,
  `stream.yaml`) names the attack. `labels.yaml` lists every value that would, and
  `tools/qa/label_free.py --labels labels.yaml` looks for them, in a dataset
  (`--dataset`), a feed (`--stream-dir`), and a README and manifest (`--readme
  --manifest`).
- A dimensional table that delivers an id twice, once as its key and once as a reference
  to its own record, writes the second as an `fk` with no path: a second
  `from: presentation_id` would leave the reference gate (`tools/qa/refs_resolve.py`)
  without the table's key. The SCD-2 gate (`tools/qa/scd2_windows.py`) reads a key less
  `valid_from` as the entity a history belongs to.
- Why no config ships `origin` or `origin_number`:
  [`../architecture/origin-columns.md`](../architecture/origin-columns.md).

## Cascade: what is left out, and what stands on the teacher's page

No export carries the type `outside_cause`, nor the two references to it,
`channel_thread.prop__news_of` (it would be `conversations.news_of`) and the
conversation member's `prop__told_about` (`conversation_members.told_about`). The type is
"something outside the company that touches its work", and finding that is a learner's
work. No page and no comment a learner gets says that something is left out; `source.yaml`
and `base.yaml` still name the two columns under `ignore`, without which they would ship.
The bundle holds all of it, and has no `ATLAS.md` for the same reason. This is why `base.yaml` is `mode: source`: base mode can
leave out a whole kind, but no single column except `origin` and `origin_number`.

Where a query runs and is wrong is on `README-traps.md`, not in the dictionary; the rule
is in [Cascade's README](../examples/cascade-coffee-supply/README.md) § Where the lessons
live.

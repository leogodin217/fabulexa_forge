# Loom on base format 19: what the re-pin adds

What loom meets when it pins a forge built on base format 19, beside
[`loom-base-format-15.md`](loom-base-format-15.md), which still states the playback
seam and the stream head. Nothing on the playback call surface changes: every call,
selection, answer shape, notice and error in that note holds as written. What moves
is one key in the export manifest and the columns a selection can now meet.

Loom's re-pin is loom's own step. Nothing here is a forge task.

## The export manifest

- The `emit` block carries `forked_at` after `fork_path`: the `sim_time` the emit's
  branch forked from its parent, the instant it starts at. It is JSON `null` on a
  trunk emit (a root branch has no start) and an integer on a non-root emit, never
  later than `slice_at`. The README's emit-identity section renders it as
  `forked_at: none (root branch)` on a trunk emit.
- `manifest_format_version` is 6, one past the last pin: a key every manifest
  carries was added. A loom check that pins the manifest format version sees it
  move; nothing else in the document changes meaning.
- Forge cuts nothing at a branch's start: no playback ask, window or export begins
  at `forked_at`. It is identity, carried for loom to read.

## Columns a selection can meet

Each passes through by the sidecar: loom lands it by name like any other column, and
no selection or call changes to reach it.

- **`prop__capacity__open`** on a gated unit-capacity type (its capacity declares
  `open_when`): a tracked BOOLEAN, never NULL, `false` at creation — whether the row
  is taking work now. It is engine-written, so it is in the default property set of
  `record_state` and the record event `after` map, and versions like
  `capacity__units`. On the stream head it is payload.
- **`elem__acquired_delay`** on `engine__queue`'s `waiters`: the last element field,
  BIGINT nanoseconds, the delay a queued seize drew before its acquire (0 when it
  declares none). A `MembershipAtomSelection(owner_kind="engine__queue",
  property_name="waiters", fields=None, ...)` carries it in the membership `after`
  map and `membership_state`.
- **Several `prop__shared__<p>`** on an `engine__queue` row: a shared queue lists its
  `shared_by` properties, and the row carries one column per listed property.
- **`rate_per` origins.** A record a parent's own arrival chain made has `origin`
  `rate_per:<stream key>`, an `origin_number` that restarts per parent, and a parent
  link (`prop__<link>`, a reference like a `made_by` link). The identity surfaces
  (`origin`, `origin_number`) carry them unchanged.

A DuckDB or Postgres target loom provisioned over an emit without these columns does
not match an emit with them; provision it afresh, as the base-format-15 note says.

## Packs

`open_emit` refuses every `base_format_version` but the supported one, so a base
format 15 pack does not open. No pack is published yet for base format 19; the next
dataset release carries one. `fabulexa-forge datasets list` shows no entries and says
why, and `datasets get <name>` fails naming the same reason. The `datasets-v11`
release holds the base format 15 packs, for forge commits before the re-vendor (tag
`base-format-15`). Loom's recordings stay bound to a pack hash.

# Sprint: origin-off

Plan `finish`. Standard tier, small. Runs on branch `origin-off`, cut from `revendor-20` at 7a8058cf; lands after it.

## Purpose

Somebody who opens a dataset forge wrote no longer sees which step of the simulation made each row, unless the author asked for it.

**The owner (2026-12-21):** "We're going to leave origin in the published bundles, but remove it by default in Forge exports. If Workshop needs them, we will turn it on. This means we should probably update forge init to not include the origin columns (Maybe have it commented out so people can turn it on if they want)." On ride-sharing's `rider_trip_number` and saas-billing's `seat_number`: "Drop both."

## Cause

`origin` and `origin_number` name the scenario entry that made a row. Where a scenario plants a cause, they name it (Cascade: exactly the 11 cases of one planted event). No business database has them.

| Mode | Today | After |
|---|---|---|
| base | both, on every table, always | neither; `include_origin: true` brings both back |
| source | only when `columns` names them | the same |
| dimensional | only when a column reads them | the same |
| streaming | never | the same |
| `init` dimensional | an active `origin` column on a type with several origin entries | commented lines |
| `init` source | a comment that names `origin` | a commented line that works |
| `init` streaming | nothing | nothing |
| `init` base | there is no such mode | the same |

## Grammar

```yaml
mode: base
base:
  include_origin: true     # absent or false: neither column
```

`BaseConfig.include_origin: bool | None = None`, off when absent, as `declare_keys` is. On: both columns on every table, where they stand today, with today's names, rename keys, text and provenance.

Off, the two names are outside the table: a `rename.columns`, `rename.descriptions` or `render` key naming one raises `BaseOriginNotIncluded`, on a corrupted bundle too (the bundle holds the column; the config left it out):

`table 'records__trip': column 'origin_number' is not in this export: base leaves origin and origin_number out unless the config sets base.include_origin: true`

**Options that lost.**
1. *A per-table list (`include: [origin]`).* Finer than anyone asked for. The setting is for a teacher's file, which wants the whole answer.
2. *A general per-table `ignore`, with origin ignored by default.* It is the open finding `base-mode-cannot-leave-out-a-column-or-a-row`; an `ignore` that is on until somebody turns it off reads backwards. The finding stays open for its own columns and rows.
3. *One top-level switch for every mode.* Source and dimensional already name each column they ship; a second way to say it could contradict the first.
4. *Two settings, one per column.* `origin_number` means nothing without `origin`.
5. *A notice when they are left out.* It would print on every base export and name what the author should not have to know about.

## Changes

### Phase 1: the setting and `init`
**Cause:** the ruling, in the code.

- `config/models.py`: the field. `errors.py`: `BaseOriginNotIncluded`.
- `exporters/base/plan.py`: `BaseTableSpec.include_origin`; the two identities join the table's column set only when on; the refusal in the one key check that `columns`, `descriptions` and `render` share.
- `exporters/base/renders.py`: off, no origin columns and no origin join. The order stays the same: copies of one record carry one origin, so it never decided a tie.
- README, manifest, dictionary, `compare`, windows and the QA gates read the plan or the written table, so they follow. A drip begun under an earlier forge version is refused by its fingerprint (the package version is in it); the setting left absent does not change the fingerprint of a config.
- `exporters/init_annotations.py`: the sentence, once. Dimensional, on a type with several origin entries, in place of the active column:

```yaml
        # origin and origin_number say which step of the simulation made the row; they are left out because they can give away planted causes
        # - {name: origin, from: origin}  # origin ids: listed (form listed); arrives:signup (form arrives, name signup)
        # - {name: origin_number, from: origin_number}
```

  Source, in the type's entry. `columns` lists the whole projection, so the line names the default columns after the two; it is computed by the exporter's own classification:

```yaml
    - name: customer
      kind: customer
      # origin and origin_number say ...
      # columns: [origin, origin_number, created_sim_time, ...]
```

  The comment that `where: {origin: ...}` splits the table stays: it shows no column.
- One recipe turns the setting on: `base/base-include-origin`. The six other base recipes expect neither column.

**Tests.** Every base table, both ways, at the tape's end and sliced, rows and order equal but for the two columns; a duplicated row; the drip, the README and manifest by the goldens; the refusal on all three keys; an author property `origin` renamed to `origin` beside the setting off, and colliding when on; every commented `init` line uncommented, loaded and exported in both modes; streaming's proposal names no origin; `where: {origin: ...}` still selects.

### Phase 2: the published worlds and the pages
**Cause:** the ruling, in what we publish.

| Config | Leaves | Key it leaves behind |
|---|---|---|
| ride-sharing source | `trips.rider_trip_number` | `trips.id` |
| ride-sharing dimensional | `fact_trip.rider_trip_number` | `trip_id` (`trip_number` beside it) |
| ride-sharing base | `trips.origin`, `trips.rider_trip_number`; both on the other tables | `trip_id`, `trip_key` |
| saas-billing dimensional | `dim_user.seat_number` | `user_id` |
| security-logs source | `fleet_hosts.fleet_number` | `id`; `hostname` is the natural key |
| security-logs dimensional | `dim_host.provisioning` | `host_id` |
| security-logs base | both on every table | the `_key` columns |
| nhs, retail, ride-sharing-marketplace, parent-child base | both on every table | unchanged |

No config's `key:` used either column.

- `provisioning` is dropped, not relabelled: `dim_fleet_host.fleet_host_id` is the same value as `dim_host.host_id`, so the fleet table says it. A value map would also call the four attackers "managed".
- Guard rule R9: no published config names `origin` or `origin_number` outside a `where`, or sets `include_origin`.
- The two counters become exercises in the worlds' READMEs, without the answer.
- `docs/architecture/origin-columns.md` holds the rule, its reason, what stays (the bundle, `where`, tier-1 playback) and who turns it on; the mode pages, CAPABILITIES, the recipe index and the export-config skill point to it.

**Tests.** R9 with its negative cases. Each changed config runs once before and once after on the 65e40fad5 bundles: the same tables, the same rows in the same order, only the named columns gone.

## Predicted moves

- `tests/integration/golden/clean_identity/*.json`: `init-dimensional`, `init-source`; `export-dimensional` (it exports the proposal: `dim_customer`, `dim_courier`, `fact_order` and the companions); `export-base`, `export-base-slice-50`, `drip-base` (its cursor does not move). Nothing else.
- The seven worlds' exports named above, and their READMEs and manifests.
- No streaming, corrupter, playback or derivations golden.

## Decisions

1. `include_origin` at the section, both columns at once: above.
2. A refusal of its own, not `BaseRenameUnresolved`: the column exists, and the fix is one line of config the message can give.
3. `init` offers the lines on types with several origin entries only, as now. With one entry `origin` is one value on every row.
4. `init` source writes the full `columns` list. Lost: *a second, additive grammar in source*: a new way to say what `columns` says, for one use.
5. `provisioning`: above.
6. Tier-1 playback keeps both: a player's raw view of the bundle, not an export.
7. Built by this session, one independent review of the whole diff at the end (standard tier).

## Not in

The bundles, the contract, composite; a general `ignore` or `where` in base; Cascade; the pages' other numbers (`format-20-examples`); `docs/qa/merge-gate/` (regenerated there).

# Lifecycle selection and journey facts: what a consumer reads

What complex_queries, loom and workshop read when they pin a forge whose configs select
by lifecycle state and whose nhs warehouse has one journey table (forge main from
`ef1f1ab`, pull requests #105–#107). The contracts behind it are
[`../architecture/state-selection.md`](../architecture/state-selection.md),
[`../architecture/row-predicates.md`](../architecture/row-predicates.md) and
[`../architecture/dimensional.md`](../architecture/dimensional.md); this note is the
consumer's working view and needs nothing else.

**What moves on a clean emit.** Among the published worlds' exports and streams, only
two warehouses change their data: nhs's dimensional export (its journey tables) and
ride-sharing-marketplace's (one new table). Every other table, event log and stream is
byte-identical to the previous pin's. The manifest's copy of the config changes on every
dimensional and source export.

Each consumer's re-pin is its own step. Nothing here is a forge task.

| If you | Read |
|---|---|
| query nhs's warehouse (complex_queries, loom's board) | § nhs: one journey table |
| write or ship an export or stream config | § Configs to rewrite, § Predicate values |
| consume a stream or an audit log split by state | § Split streams and logs |
| compare manifests, or resume a drip | § Manifests and drips |

## nhs: one journey table

`fact_pathway_state` is back as one table over the nine pathways. The nine
`fact_<pathway>_state` tables (`fact_ed_attendance_state`, `fact_inpatient_spell_state`,
…) are gone; each one is `WHERE pathway_type = '<pathway>'`.

One row is one interval a patient held one state of one episode of one pathway.

| Column | Type | Meaning |
|---|---|---|
| `patient_id` | `VARCHAR` | The patient; joins `dim_patient.patient_id` |
| `pathway_type` | `VARCHAR` | `patient_intake`, `ed_attendance`, `inpatient_spell`, `outpatient_pathway`, `diagnostic_request`, `cancer_pathway`, `surgical_pathway`, `post_discharge_followup`, `fft_survey` |
| `episode_number` | `BIGINT` | Which run of that pathway for that patient, from 1 |
| `state` | `VARCHAR` | The state held; never NULL |
| `entered_sim_time` | `BIGINT` | The interval's start, simulated nanoseconds from the run's start |
| `entered_at`, `entered_date_key` | `TIMESTAMP`, `INTEGER` | The same instant as wallclock, and its `dim_date` key |
| `exited_at`, `exited_date_key` | `TIMESTAMP`, `INTEGER` | The interval's end; NULL while it is still open at the horizon |

- **Key:** (`patient_id`, `pathway_type`, `episode_number`, `entered_sim_time`). Key on
  `entered_sim_time`, not `entered_at`: a rendered wall clock can repeat.
- **Row order:** by pathway first, in the order listed above, then patient, episode and
  start. A query that relied on patient-major order needs an `ORDER BY`.
- **Rows:** 187,301 on the published emit. That is exactly the nine tables' rows with a
  state.
- **The NULL-state rows are gone.** Each of the nine tables gave every patient a first
  row with a NULL state, from the patient's creation to the pathway's first start, even
  for a pathway never entered (123,848 rows). A patient who never enters a pathway has no
  row for it. Drop `WHERE state IS NOT NULL`, and count patients from `dim_patient`.
- **A restart opens a row even in the same state,** with `episode_number` one higher.

### From format 12's `episode_id`

The table keeps format 12's name and its other columns. The single `episode_id` is three
columns: (`patient_id`, `pathway_type`, `episode_number`).

| Format 12 | This export |
|---|---|
| `GROUP BY episode_id` | `GROUP BY patient_id, pathway_type, episode_number` |
| `PARTITION BY episode_id ORDER BY entered_at` | `PARTITION BY patient_id, pathway_type, episode_number ORDER BY entered_sim_time` |
| join a care fact on `episode_id` | join on `patient_id` and `episode_number`, and filter `pathway_type` to the fact's pathway |

A care fact (`fact_emergency_care`, `fact_admitted_care`, …) carries (`patient_id`,
`episode_number`) for the one pathway it covers. `episode_number` counts per pathway, so a
join that leaves `pathway_type` out pairs a patient's second attendance with their second
spell. `fact_waiting_list_deterioration` spans pathways and names its own in `pathway`.

## ride-sharing-marketplace: where each driver was

`fact_driver_zone` is new: one row per stay of a driver in a zone (5,777 rows), key
(`driver_id`, `entered_sim_time`). `zone_id` joins `dim_zone.zone_id` and is the zone of
that stay; the driver's home zone is `dim_driver.base_zone_id`. A driver's last stay has
no `exited_at`, even after the driver logs off.

## Configs to rewrite

A dimensional config written for the previous pin may not load. Each refusal names the
spelling to write.

| Written before | Write |
|---|---|
| dimensional `source.filter: {…}` | `source.where: {…}` |
| dimensional `source.value: v` | `source.where: {value: v}` |
| dimensional `filter: {prop__state__<L>: …}` | `source.state: {<L>: …}` |
| a key with no value, or `key: null` | `key: [null]` to select the NULL rows; otherwise delete the key |
| a value the emit does not declare for that column | the declared value the error suggests |

The last one shipped an empty table with a `predicate-value-outside-domain` notice; it is
an error in every mode, and the notice no longer exists. A value the emit declares and
no row holds is still fine. A typo'd **role name** was not caught at this pin: the emit
did not declare role names, so `elem__role_name: drivr` gave an empty table at exit 0.
From base format 20 the lifecycles declare their roles, and a role name no lifecycle
declares for that collection is refused at load, with the close match, like any other
value; a declared role no row holds is still fine.

`init --mode dimensional` proposes one `fact_<T>_journey` per type that runs a lifecycle,
in place of one `fact_<T>_<L>` per lifecycle.

A dimensional `via: membership` foreign key gives one fact row per distinct member. An
owner holding one member in several rows (it left and rejoined) no longer repeats the
fact row. No published table moves; a config of your own over such an owner has fewer
rows.

## Predicate values

`where` and `state` take one grammar in every mode: a value, a list, a list naming
`null`, or `{not_in: …}`.

**`not_in` includes NULL rows. SQL's `NOT IN` does not.** `{not_in: [discharged]}` selects
the rows that are not `discharged` *and* the rows where the column is NULL. To leave the
NULLs out, name them: `{not_in: [discharged, null]}`.

| Config | SQL that selects the same rows |
|---|---|
| `{not_in: [a, b]}` | `WHERE (c IN ('a', 'b')) IS NOT TRUE` — not `WHERE c NOT IN ('a', 'b')` |
| `{not_in: [a, b, null]}` | `WHERE c NOT IN ('a', 'b')` |
| `[a, null]` | `WHERE c = 'a' OR c IS NULL` |

An answer key or a lesson that restates a forge selection in SQL uses the second column.
A unit split by a value and by its `not_in` places every row in exactly one of the two.

## Split streams and logs

No published config splits by state. These are the readings of one that does.

**A stream with a `state`** carries a record only while its state is admitted:

- `c` when the record enters, with its full image. It is not always the record's
  creation, and a record that comes back gets another `c`.
- `d` when the record leaves, or is deactivated while in. A `d` does not mean the record
  is gone from the world: look for its `c` on the sibling topic, at the same `ts`.
- A consumer that upserts on `c` / `u` / `r` and deletes on `d` holds exactly the rows of
  the source table with the same `state`, at every instant.
- A consumer that assumed one `c` and at most one `d` per key must allow several.

**`seek(T)`** on the stream head (loom): the snapshot phase's `r` events are the records
selected at T. A record outside the admitted states at T is absent from the snapshot and
arrives later as a `c`. The call, the event shape and `seq` are unchanged.

**A source event log with a `state` on a source** logs `create` with `[null, value]`
entries when a record enters and `destroy` with `[value, null]` entries when it leaves. A
`destroy` on a record source means only that; a deactivation is still an `update` of
`active` and `deactivated_at`. A move between two split sources is a `destroy` under one
`item_type` and a `create` under the other at one instant.

**A state table** (source or dimensional) holds the records in those states at the
export's horizon, so under a drip a record leaves one table and appears in another
between two windows. A foreign key into a state-split dimension is NULL for a record the
dimension does not hold at that horizon.

## Manifests and drips

- **The manifest's `config` block** is a dump of the config models, unset fields as
  `null`, so its keys move on every dimensional and source export, whatever the config
  uses. `manifest_format_version` does not change.

| Export | In `config` |
|---|---|
| dimensional, each table's `source` | `filter` and `value` are gone; `where` carries what they held (`value: v` as `where: {value: v}`); `state` and `lifecycles` are added |
| source, each `tables` and `events.sources` entry | `state` is added |
| base | unchanged |

  A stream writes no manifest. A check that compares manifests across pins should drop
  these keys or re-baseline once.
- **In the dictionary** (the README and the manifest's column entries), a journey
  table's lifecycle and state columns carry their declared values.
- **A drip started before this pin does not resume.** The cursor's fingerprint covers the
  same config dump, so the next `--next` on a dimensional or source drip refuses with
  `IncrementalFingerprintMismatch`. Start the drip again into a new target. A drip is
  also refused across a package version change, as before.
- **Journey tables drip as other interval facts do:** each window delivers the rows that
  are new or whose open interval closed, reconciled by the key.

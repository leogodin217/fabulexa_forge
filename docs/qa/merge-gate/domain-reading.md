# Merge-gate domain reading

Every export and stream profile in `profiles/`, read against its world's `ATLAS.md`
(the emit's own description of its world), the emit's sidecar (`base.json`: the row
census, quoted in the header of the world's `expected-empty.yaml`, types and membership
tables), the config's header comment and the world's `expected-empty.yaml`.
The profiles come from one real run of 2026-12-23 on the seven named worlds, recorded in
`matrix.md`: 53 rows, every row clean, every peak under 4 GiB, THP `madvise`. Six worlds
are the emits of composite fdd34de09 (tag `base-format-20-freeze-4`); retail is the emit
of composite 140088cdf (tag `base-format-20-freeze-5`). The base format is 20, as on
2026-12-22. Of the 35 profiles, the 10 of parent-child and security-logs are what the run
of 2026-12-22 wrote: their emits' tables are identical, record for record. The other 25
moved, every one by rows, and their entries below are re-read. A second run the same day, on
the same emits, gave the profiles the names and types the owner approved on 2026-12-23
(15 profiles moved, none by rows of an existing table but one: the corrupted ride-sharing
source's versions, read below); times and peaks stay those of the
first run. The owner's names of 2026-12-24 stand in the profiles and in every entry below; they
moved no row. "No table or column moved" in an entry speaks of the emit it names.

**Since that run** the published data is of composite 116b9919c (tag
`base-format-20-freeze-7`), and the matrix has not been run again. Of the seven worlds only
retail has other rows: the prices of 195 products and the invented names of 169 (composite
#229), no count, table or column. nhs's base export writes `engine__waiter`'s two dates as
timestamps; the table is empty. Every `base.json` now marks its times, so the digests that the
generated `corrupt-every-op.yaml` configs name are those of the emits before.

What moved in the run of 2026-12-23:

| Profile | What moved it |
|---|---|
| all five of nhs | The maternity stream (composite #221): obstetric patients arrive on a stream of their own and are seen by 3 new consultants (33, specialty `501`, a 12th queue); a patient is invited to the survey once; infection is caught only on a ward; respiratory medicine's diaries gain extra sessions. 15,359 patients instead of 15,481, 42 queue waits instead of 52 |
| all five of retail | The deals email list (composite #220): each Black Friday some shoppers on it come back in a deal visit of their own, 5,300 new actions in 884 visits, and the storefront's `is_deal_day` marks the day. This branch's configs ship the new columns: `visit_type` on fact_customer_action and customer_actions, `is_deal_day` on dim_storefront and storefront_hosts, and leave the deal lifecycles' series out of versions and the feed |
| all five of ride-sharing | 10,000 generated riders instead of 12 listed ones, and a free driver drawn at random (composite #221): 1,531 trips instead of 1,454, most riders with no trip |
| all five of ride-sharing-marketplace | The rider's `status` gains `matched`, and the surge counts only riders still waiting (composite #221): about 1 % of riders and drivers are other records, 6,374 matches instead of 6,520, and demand level holds 206 intervals instead of 675 |
| all five of saas-billing | The `cancelling` month (composite #220): a cancelling company runs to the end of the month, then every seat closes at once; the user state `offboarding` is gone; 149 more users; the data ends at 2030-12-31 23:59:59.999999999. Rate bands now meet end to end (`from_units` has a new meaning) |

Notice counts moved in two worlds: retail's source and base rows carry the deal
lifecycles' `slice_only` `entered__` columns (8 and 4 notices), and its corrupted-source
row those and three for a drifted column the source now ships (12); ride-sharing's
corrupted-source row adds three for a drifted rider column and one for a rider key that
is no longer one-to-one (8).
Declared-defect counts moved wherever rows did; parent-child's and security-logs' did not.
Main's typed-history change (dimensional history-fact values carry their property's
declared type: caseload and busy are BIGINT, the marketplace's levels and multipliers and
saas-billing's engagement_score DOUBLE, not VARCHAR) moved no profile line: a profile
names a column's type only when the column is flagged, and none of these is.

The configs this matrix generates moved too: every `corrupt-every-op.yaml` names the new
emit's `base.json` digest; ride-sharing's now aims its records-level operations at
records__rider, no longer records__engine__decision, and the marketplace's freezes every
series but `status`, no longer every series but `state__rider_journey`; parent-child's
and saas-billing's `init` source configs gain a comment on a source's `render`, and their
stream configs carry the new emits' descriptions. None of them moved a profile but those
above.

Each entry states four things:

- **Names:** are the table and topic names the world's domain words? Base mode is
  kind-shaped by definition. An unedited `init` proposal may be kind-shaped too, and
  that is what an author starts from.
- **Populations:** do the row counts match the populations the atlas and census name?
- **Flags:** is every flagged column explained? The profiler flags 100 %-NULL
  columns, columns over 30 % NULL, and tables with more rows than distinct first
  column.
- **Empty tables and topics:** is each one a census fact?

`corrupted-source` entries read the every-operation corrupt bundle's declared defects
(`defects.json`) against the source export of that bundle, compared with the clean
source export of the same config.

How to read two kinds of gate cell:

- **`PASS(none-declared)`.** The scd2 and refs gates check only what is declared: a
  dimensional config's `scd: type2` tables; its `fk:` columns, and every reference the
  export's companion manifest states, in any mode. A gate with nothing declared passes
  with nothing to check, and the matrix says so: scd2 on every source and base row,
  refs only where neither the config nor the manifest states an edge. Whether a declared
  defect reached the export is answered in the entries below, from the data. A
  reference whose target is gone shows the key the corrupter recorded for it, which joins
  nothing (-1 for a dangled one): `docs/architecture/key-election.md`. That is what
  `info:FAIL` says in the refs cell of a `corrupted-source` row.
- **`coverage: I/13 injected (T targeted)`.** On `corrupt-every-op`, I counts the
  operations that declared at least one defect and T the operations the generator
  found a target for. When a targeted operation injects nothing, the row names it.

## Findings across the worlds, and their handling

- **No data or config defect.** Every population below traces to the census or to
  the config's header, every flag is explained, and every empty table or topic is a
  census fact.
- **One header gap, recorded:** security-logs' dimensional calendar spans
  2026-01-01..2026-04-30 (120 dates) around a 90-day run (2026-01-05 to 2026-04-05).
  The range is the config's `date_dimension`, so the rows are what the author declared;
  the header does not say why the calendar is padded to whole months.
- **Unedited `init` proposals, recorded:** source `init` proposes every engine kind, each
  as a state table (the collection junctions stay commented stubs), so saas-billing's and
  parent-child's source rows carry `decision` and an empty `pairing` (parent-child's
  `decision` is empty too). `expected-empty.yaml` allowlists each with its census line.
  Streaming `init` leaves out a kind with no rows, so no proposed topic is empty.
- **Matrix design, recorded:** the scd2 and refs gates cannot tell a checked PASS from
  a vacuous one. The matrix's cell text says which.

## What remains for a human

Counts, names and gates show that every population, interval and flag traces to the
census and the configs. They cannot show whether the distributions tell each world's
story: the seasonal surges, shocks, saturation and incidents its atlas names. Each
world's "For a human" section below lists the lessons to look for. nhs's queue lesson
is present but thin: 42 waits in three years (33 for a consultant, 9 for a bed), and only
21 of them start in November to March, so a teacher should show it as occasional
pressure, not as a standing backlog, and not as winter pressure alone.

## nhs / dimensional

Config: curated `docs/examples/nhs/dimensional.yaml`. Gates: scd2, refs, trace, zero, determinism and profile all PASS.

Moved since 2026-12-22: the emit's rows (composite #221). Maternity patients arrive on a stream of their own and are seen by 3 new obstetric consultants, so dim_consultant has 33 rows and dim_specialty_queue 12; a patient is invited to the survey at most once, so fact_fft_response is no longer flagged; infection is caught only on a ward, so fact_hai_status is nearly one open interval per patient. No table or column moved.

1. **Names.** All domain words. Thirteen dims: patient, consultant, ward, theatre, diagnostic_test, procedure, medication, the three clinic diaries (outpatient_clinic, cancer_clinic, operating_list), specialty_queue, clinical_event and date. The facts are named for NHS care processes: emergency_care, admitted_care, outpatient, diagnostics, cancer_pathway, surgical_pathway, post_discharge, fft, fft_response, waiting_list_deterioration, booking, ward_stay, specialty_queue_wait, consultant_allocation/caseload, the catalogue bridges (medication_administration, diagnostic_test, procedure, operation), hai_status, patient_status and `fact_pathway_state`, one journey table over the nine patient pathways (`pathway_type`, `pathway_number`). The header's name table keeps 29 of the vendored warehouse's 31 names, renames 2 (dim_appointment_book, into the three diary dims, and fact_theatre_session, to fact_operation) and adds dim_specialty_queue, fact_specialty_queue_wait and dim_clinical_event.
2. **Populations.** All counts match the census. dim_patient has 51,209 Type-2 versions over 15,359 distinct patient_id (records__patient 15,359). Consultant 33, ward 10, theatre 5, diagnostic_test 12, procedure 30, medication 10 and each clinic diary 5 equal their records__ counts; dim_specialty_queue is 12 (records__engine__queue: 7 consultant specialties, obstetrics' `501` among them, and 5 ward specialties). The care facts split engine__decision (119,757) by decision type, as the header's name table lists. fact_booking 9,580 = records__engine__booking. fact_consultant_allocation 13,130 = membership__consultant__capacity__holders. fact_ward_stay 2,843 = membership__ward__capacity__holders. fact_specialty_queue_wait 42 = membership__engine__queue__waiters. The four bridges sum to the decision bindings: 5,889 + 10,585 + 3,623 + 1,747 = 21,844. fact_consultant_caseload 26,047, fact_hai_status 15,445 and fact_patient_status 46,614 equal their history series (the header's counts). dim_date has 1,096 rows: 1,095 days to the horizon plus 1.
3. **Occupancy and correspondence.** The overlay's three `-- expect: no rows` blocks return nothing on this row's export (`readme_sql.py` over `README-overlay.md`: 7 blocks run, 4 with an expectation, 3 printed results compared, 0 findings). No ward holds more patients than its `total_beds` at any instant. Every one of the 2,843 stays has its spell's `ward_assignment` milestone in fact_admitted_care (same patient, `assigned_at = occurred_at`), and every one of the 2,843 milestones has its stay.
4. **Flags.** All explained.
   - fact_booking has three per-diary fks and each row fills exactly one of them: outpatient_clinic_id 44.0 %, cancer_clinic_id 75.5 % and operating_list_id 80.5 % NULL sum to 200 %, two NULLs per row.
   - fact_pathway_state carries no NULL state: a pathway's rows start when it first starts (`pathway_number` 1-9, never 0). `exited_at` is NULL on the 41,991 open intervals at the horizon (41,991 / 187,135 = 22.4 %, under the flag line).
   - The same open interval explains fact_hai_status.exited_at (15,359 / 15,445 = 99.4 %) and fact_patient_status.exited_at (15,359 / 46,614 = 32.9 %). fact_hai_status is nearly all open intervals because a patient's status rarely changes: 654 patients arrive colonized and 86 more pick it up, each while in a ward bed (header). A reader should not take the 99.4 % for a table that failed to close its intervals.
   - fact_surgical_pathway.theatre_id 83.9 % and procedure_id 66.7 % NULL: an operation and a pre-op assessment are two rows each, and the two links tell them apart (the table's description). theatre_id is filled on the 1,747 theatre rows (= fact_operation) and procedure_id on the 3,623 rows that pick or perform a procedure (= fact_procedure); no row fills both. A learner who counts operations counts the theatre rows, not the milestones.
   - Rows greater than the distinct first column:
     - dim_patient: Type 2.
     - The state, hai and status facts: long-form intervals keyed by patient_id.
     - fact_consultant_allocation and fact_consultant_caseload: many holds or intervals per consultant (33).
     - fact_ward_stay: 2,843 stays over 10 wards, keyed `[ward_id, sequence_number]`.
     - fact_specialty_queue_wait: 42 waits over 2 queues. The header says why: all 33 consultant waits are on specialty 300 and all 9 bed waits on specialty 340.
     - fact_medication_administration: 5,889 rows over 2,843 event_id, several drugs per admission; 2,843 is also the stay count.
   - fact_fft_response is no longer flagged: 1,861 responses over 1,861 patients, because a patient is invited once (fact_fft: 1,866 invitations, one per invited patient).
5. **Empty tables.** None. The census has six empty tables (each diary's supply_modulations now holds 1 row: respiratory medicine's extra sessions); `expected-empty.yaml` records that no declared table reads one.

## nhs / source

Config: curated `docs/examples/nhs/source.yaml`. All gates PASS, with 20 notices, all of them `slice_only` omissions (the nine `entered__` columns on patients and in the log, and `attended_at` on appointments and in the log).

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. No table or column moved.

1. **Names.** All domain words: the trust's app-database nouns patients, consultants, wards, theatres, diagnostic_tests, procedures, medications, outpatient_clinics, cancer_clinics, operating_lists, specialty_queues, clinical_events, clinical_event_resources, appointments, consultant_assignments, ward_stays and specialty_queue_waits. `versions` is the audit log's conventional name.
2. **Populations.** All match. patients 15,359, consultants 33, wards 10, theatres 5, diagnostic_tests 12, procedures 30, medications 10 and the diaries 5 each equal their records__ counts; specialty_queues 12. clinical_events 119,757 (engine__decision), clinical_event_resources 21,844 (the decision bindings), appointments 9,580, consultant_assignments 13,130, ward_stays 2,843 and specialty_queue_waits 42 equal their census tables. versions is 245,212: patient 186,896 (15,359 creates, 171,537 updates), consultant 26,047, appointment 17,344, outpatient_clinic 5,370, ward 5,327, cancer_clinic 2,352 and operating_list 1,876. Each diary's count includes one cursor move more than its bookings: the day respiratory medicine's extra sessions begin.
3. **Flags.** All explained.
   - `deactivated_at` is 100 % NULL on consultants and on every catalogue, diary, ward and queue: fixed records that are never deactivated.
   - patients.deactivated_at is 99.5 % NULL: 76 patients died in hospital (the stream's 76 deletes), out of 15,359.
   - min_lead_days and working_window are 100 % NULL on the three diaries: the census carries no value for either on any diary, and source ships the NULL as it is.
   - The eight `state__<pathway>` columns are 57.2–87.9 % NULL: the current state is NULL until that lifecycle starts.
   - clinical_event_resources has 21,844 rows over 18,798 events, because an admission binds several drugs.
   - consultant_assignments has 13,130 holds over 33 consultants, ward_stays 2,843 over 10 wards and specialty_queue_waits 42 over 2 queues, as in the warehouse.
4. **Empty tables.** None.

## nhs / base

Config: curated `docs/examples/nhs/base.yaml`. All gates PASS, with 10 `slice_only` notices.

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. No table or column moved.

1. **Names.** Base mode is kind-shaped by definition, but this config renames every populated kind to source's nouns: engine__decision ships as clinical_events, engine__booking as appointments, engine__queue as specialty_queues. engine__pairing and engine__waiter keep their contract names: they are empty, and the names say which engine surface this world never uses.
2. **Populations.** All match: patients 15,359, clinical_events 119,757, appointments 9,580, specialty_queues 12, and the catalogue and diary counts as in source. Base writes no membership table, so stays, holds and waits are not in this export.
3. **Flags.** All explained.
   - `deactivated_at` is 100 % NULL on everything except patients (76 deaths, 99.5 %): appointments and clinical_events are never deactivated, and neither is any fixed record.
   - rebooked_from_key, rebooked_to, rebooked_to_kind and rebooked_to_key are 100 % NULL on appointments: no booking was rebooked (the source header: rebooked_from and rebooked_to NULL on every row, because no diary cut its supply). Each diary's supply_modulations does hold 1 row now, respiratory medicine's extra sessions, but that change adds supply and moves no booking.
   - The min_lead_ns (min_lead_days in source), working_window and patients `state__` flags are the same as in source.
4. **Empty tables.** engine__pairing 0 rows (census records__engine__pairing 0: the world declares no match) and engine__waiter 0 rows (census records__engine__waiter 0: no booking demand ever went unmet). Both are allowlisted in `expected-empty.yaml` with these census lines.

## nhs / stream

Config: curated `docs/examples/nhs/stream.yaml`. profile PASS.

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. No topic moved.

1. **Names.** All domain words: nhs.patient, nhs.appointment, nhs.consultant, nhs.ward and nhs.clinical_event, each a source table's word.
2. **Populations.** All match.
   - nhs.patient: c = 15,359, the patients; d = 76, the in-hospital deaths; u = 171,461, which plus the 76 deaths equals versions' 171,537 patient updates (source counts a death as an update).
   - nhs.appointment: c = 9,580 and u = 7,764, 17,344 in all, the status series.
   - nhs.consultant: c = 33 and u = 26,014, 26,047 in all (capacity__allocated).
   - nhs.ward: c = 10 and u = 5,317, 5,327 in all (capacity__allocated: every bed taken or freed is a `u` on occupied_beds).
   - nhs.clinical_event: c = 119,757.
3. **Flags.** None (topics carry no null profile).
4. **Empty topics.** None.

## nhs / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/nhs/corrupt-every-op.yaml`: 6,426 defects declared, coverage `13/13 injected (13 targeted)`. It was exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned references below. There are 23 notices: the clean 20, plus 3 naming the drifted column.

Moved since 2026-12-22: the clean emit's rows (composite #221), so every count below; the operations target the same tables and properties.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - clinical_events has 119,760 rows over 119,757 distinct id: 3 deleted rows, 3 phantoms and 3 duplicates.
   - clinical_events has 5 columns instead of 6. schema_drift renamed prop__lifecycle to prop__lifecycle__drifted; the `columns`, `rename` and `descriptions` entries for `pathway` each raised a notice, and the column is omitted.
   - clinical_event_resources is identical to clean: the binding of a deleted decision keeps that decision's id, which names no event.
   - versions has 245,332 rows instead of 245,212 (+120). Creates are unchanged. Patient updates rise from 171,537 to 171,747 and appointment updates fall from 7,764 to 7,674; every other type keeps its count.
   - 79 patients and 166 appointments differ from clean in `updated_at` alone. Every other table is identical, consultants included.
3. **Where each declared defect shows.**
   - **dangle_reference (3), null_cells (3) and mistype_reference (3)**, all on prop__subject, can be told apart in clinical_events.patient_id: `__dangling__0` on 3 rows, NULL on 3 (0 in clean), and three misspelt ids (`PAT0_005886`, `APT_0010116`, `APT_0013787`) that name no patient.
   - **mispoint_reference (3)** names another real patient, which resolves by design and is invisible in the export.
   - **delete_rows, insert_rows and duplicate_rows (3 each)** show as the row changes above.
   - **schema_drift (1)** shows as the omitted `pathway` column and its 3 notices.
   - **drop_events (1,220)** falls on three properties, patient `state__ed_attendance` and `status` and booking `status`; **freeze_series (2,095)** on patient history; **shift_sim_time collide (2,904)** on patient, consultant, ward, booking and diary history. They show in `versions`. An entry holds everything that changed on one record at one instant, so a dropped or frozen change removes an entry only when it stood alone, and a collided change leaves the entry it shared and makes one of its own: patient updates rise although changes were lost.
4. **Not carried, so the export cannot show them.**
   - mutate_cells typo (3) on prop__lifecycle: the column was renamed away afterwards and is omitted.
   - distort_intervals (182 interval_gap on membership__patient__roles__bound): source ships no roles__bound table.
5. **Coverage.** 11 of the 13 operations reach the export; mutate_cells and distort_intervals do not.
6. **Flags.** clinical_events rows exceed distinct id because of the 3 duplicates. The other flags are the same as in clean source.
7. **Empty tables.** None.

### For a human (nhs)

Counts and names show that every population, interval and flag traces to the census. They cannot show whether the atlas's story is visible in the data. Look for:

- **Seasonal demand.** winter_pressure (November–March) plus worst_winter_shock in arrivals by month in fact_patient_intake and fact_emergency_care.
- **Maternity.** The obstetric patients arrive on a stream of their own, all female, and are seen by the 3 obstetric consultants (specialty `501`, its own queue). In fact_consultant_allocation their inpatient and surgical holds are with those 3 (210 and 131), but at A&E they are seen by emergency medicine (specialty 180, 597 holds), like every arrival: a reader should not take those for a routing fault. Their 210 stays are on general medicine's wards (specialty 300), as the atlas says.
- **infection_outbreak.** A three-week spring-2024 rise in respiratory arrivals. Do not expect fact_hai_status colonisations to rise with it: infection is now caught only on a ward, and the 86 patients who pick it up there are spread across the three years (no more in spring 2024 than in other months).
- **cancer_staffing_shock (2024–25).** The two-week-wait lead time from fact_booking for cancer clinics should lengthen.
- **diagnostics_capacity_decline.** The time from diagnostic_ordered to diagnostic_performed should grow through 2024–25.
- **Elective backlog.** 179 bookings are still confirmed at the horizon, opening after it up to 2026-07-07 (the dimensional header).
- **Bed and consultant pressure.** The 42 waits in fact_specialty_queue_wait: 33 for a consultant in January and April to July 2024 and in February, March, June, August, October and November 2025, and 9 for a bed, all in December 2025 (the header). Only 21 start in November to March, so check them against the winter peaks without expecting them to follow those alone, and check that each ends at its stay's or hold's start, as the overlay says.

## parent-child / dimensional

Unedited `init` proposal (`docs/qa/merge-gate/configs/parent-child/dimensional.yaml`). All gates PASS.

Moved since 2026-12-16: dim_group and fact_member lost `origin`, which `init` now writes commented, under one sentence on why (origin-off, #135). The rest of the profile is unchanged.

1. **Names.** Kind-shaped, as `init` proposes: dim_group, fact_member (the member as a fact) and fact_member_journey (the membered journey). The world's types are group and member, so the names are already its words.
2. **Populations.** All match: dim_group 12 (records__group: 5 at the start, 7 founded mid-run), fact_member 27 (records__member: 23 with a group, 4 solo), fact_member_journey 27 (one interval per member, `lifecycle` and `run` beside its state). No dim_date: the proposal declares none.
3. **Flags.** All explained.
   - dim_group.label is 100 % NULL: the census line in `base.yaml`'s header says label is NULL on all 12 groups (the name is the identity).
   - fact_member_journey.left_at is 100 % NULL: every member lands in the terminal state `joined` at creation and never leaves (atlas: "every arrival lands in a single terminal state").
4. **Empty tables.** None. The census's five empty tables (both engine kinds, the decision bindings and both member role collections) are read by no declared table.

## parent-child / source

Unedited `init` proposal (`docs/qa/merge-gate/configs/parent-child/source.yaml`). All gates PASS, with 2 `slice_only` notices (`entered__membered` on member and in the log).

1. **Names.** Kind-shaped: `group`, `member` and `versions` are the world's own words; `decision` and `pairing` are the engine kinds' names with the `engine__` prefix dropped.
2. **Populations.** group 12 and member 27 equal the census. versions 27 = 27 member creates: member is the only type with a tracked column, so it is the only audited type.
3. **Flags.** All explained.
   - group.label 100 % NULL: as in dimensional.
   - group.deactivated_at and member.deactivated_at 100 % NULL: no record is deactivated (census).
   - member.group is NULL on the 4 solo members, under the flag line; the atlas calls it "honest NULL membership".
4. **Empty tables.** decision and pairing, 0 rows each: census records__engine__decision 0 and records__engine__pairing 0. The proposal carries both, and `expected-empty.yaml` allowlists them under `source:`.

## parent-child / base

Curated `docs/examples/parent-child/base.yaml`. All gates PASS, with 1 `slice_only` notice.

Moved since 2026-12-16: `origin` and `origin_number` left every table (origin-off, #135); a learner meets neither, so no column says which step of the simulation made a row. Nothing else moved.

1. **Names.** Kind-shaped by definition; the config names the two types' tables groups and members.
2. **Populations.** groups 12 and members 27 match the census.
3. **Flags.** groups.label and both `deactivated_at` columns 100 % NULL, as in source.
4. **Empty tables.** engine__decision 0 (census records__engine__decision 0: the one lifecycle lands every member in its terminal state and records no decision) and engine__pairing 0 (census 0: the world declares no match). Both are allowlisted in `expected-empty.yaml` with these census lines.

## parent-child / stream

Unedited `init` proposal (`docs/qa/merge-gate/configs/parent-child/stream.yaml`). profile PASS.

1. **Names.** Kind-shaped topic names: group and member.
2. **Populations.** group c = 12 and member c = 27: creates only, since no record changes after creation (the single terminal state).
3. **Flags.** None.
4. **Empty topics.** None. The proposal leaves the two empty engine kinds commented.

## parent-child / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/parent-child/corrupt-every-op.yaml`: 12 defects, coverage `10/13 injected (12 targeted)`, no defects from freeze_series and shift_sim_time. It was exported with the source row's `init` config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the two orphaned groups below. 2 notices, as clean.

1. **Names.** As in source, except that member's state column arrives as `state__membered__drifted`: the unedited proposal names no column list, so the drifted column passes through under its new name.
2. **Populations versus the clean source.** member has 28 rows over 27 distinct id: id 15 is deleted, id 21 appears twice and id 27 is a phantom. versions has 28 member creates (27 − 1 + 1 + 1). group is unchanged.
3. **Where each declared defect shows.**
   - delete_rows, duplicate_rows and insert_rows (1 each): the row changes above.
   - dangle_reference (1) and mistype_reference (1) on prop__group: member 7's group is -1 and member 18's is 55, and no group has either id; both keep their group_domain. group and group_domain are NULL on 5 rows against 4 in clean: the phantom joins the 4 solos.
   - mispoint_reference (1) names another real group, invisible by design.
   - schema_drift (1): the renamed state column. mutate_cells typo (1) shows in it as `jioned` on one row, and null_cells (1) as one NULL state.
   - drop_events (3) remove genesis rows of member.first_name (2) and member.email (1): three create entries in versions lack the key, and member's own cells keep the value.
4. **Not carried.** distort_intervals targets nothing: every membership table is 0 rows.
5. **Coverage.** freeze_series and shift_sim_time inject nothing: each history series has one row per record, so there is no change to freeze or collide.
6. **Flags.** member's rows exceed distinct id by the duplicate. The others are the clean ones.
7. **Empty tables.** decision and pairing, as in source.

### For a human (parent-child)

The world has no story beyond its shape. Check that the 4 solo members' NULL group and the email domain borrowed from the group read as the atlas describes, and that the 7 founded groups are joined only by members arriving after them.

## retail / dimensional

Config: curated `docs/examples/retail/dimensional.yaml`. All gates PASS.

Moved since 2026-12-22: the emit's rows (composite #220, the deals email list), and two columns this branch's config adds. fact_customer_action gains `visit_type`, the lifecycle that made the action: `shopping_session` on 123,565 rows, `deal_visit` on the 5,300 actions of 884 Black Friday deal visits. Without it the deal visits would mix silently into the ordinary funnel. dim_storefront gains `is_deal_day`, true while the Black Friday deals run, and with it six versions.

1. **Names.** Domain words: dim_customer, dim_product, dim_storefront, dim_product_comparison, dim_date, fact_customer_action, fact_product_comparison.
2. **Populations.** dim_customer 11,447 = records__customer. dim_product 199 = records__product. fact_customer_action 128,865 = records__engine__decision. fact_product_comparison 8,090 = the compared_products bindings, two per comparison (4,045 comparisons). dim_storefront 125 = the one storefront host's Type-2 versions (1 create plus 118 status and error_rate changes, the five incidents, and 6 is_deal_day changes, the deals starting and ending on three Black Fridays). dim_date 1,038 = 2022-03-01..2025-01-01.
3. **Flags.** All explained.
   - dim_product.retired_at 94.0 % NULL: 12 of 199 products retired (187 NULL).
   - fact_customer_action.product_id 30.1 % NULL: NULL on visits (32,184, deal visits included), checkouts (2,612) and comparisons (4,045), 38,841 of 128,865; a comparison's two products are in fact_product_comparison (header).
   - dim_storefront: 125 rows over 1 storefront_id, Type 2; the header says to join on time, not on the id.
   - fact_product_comparison: 8,090 rows over 4,045 actions, two products per comparison.
4. **Empty tables.** None. The census's four empty tables are read by no declared table.

## retail / source

Config: curated `docs/examples/retail/source.yaml`. All gates PASS, with 8 `slice_only` notices: `entered__` of shopping_session, deal_emails and deal_visit on customers and in the log, and of storefront_health on storefront_hosts and in the log.

Moved since 2026-12-22: the emit's rows (composite #220), and two columns this branch's config adds: customer_actions.visit_type (`shopping_session` or `deal_visit`) and storefront_hosts.is_deal_day. The state and run of the two new lifecycles are not shipped, on customers or in versions, as the shopping session's are not. Four of the notices are new: the deal lifecycles' `entered__` columns.

1. **Names.** The shop database's nouns: customers, products, storefront_hosts, customer_actions, customer_action_products, versions.
2. **Populations.** customers 11,447, products 199, storefront_hosts 1, customer_actions 128,865, customer_action_products 98,114 (engine__decision.bindings). versions 13,781 = customer 11,447 creates + 1,998 updates (purchase_session_count, one per purchasing visit, deal visits included), product 199 + 12 (retirements), storefront_host 1 + 124 (118 incident changes, 6 is_deal_day changes). The ignored deal lifecycles leave no update: without the ignore they would add 43,652 customer updates that change no column of customers (header).
3. **Flags.** All explained.
   - products.retired_at 94.0 %: as in dimensional.
   - customer_action_products: 98,114 rows over 94,069 actions: 90,024 single-product actions plus 4,045 comparisons with two products each.
4. **Empty tables.** None.

## retail / base

Config: curated `docs/examples/retail/base.yaml`. All gates PASS, with 4 `slice_only` notices (`entered__` of the three customer lifecycles and of storefront_health).

Moved since 2026-12-22: the emit's rows (composite #220) and five columns this branch's config adds. customers gains the deals list's and the deal visits' state and count (deals_list_state, deals_list_count, deal_visit_state, deal_visit_count), and storefront_hosts gains is_deal_day. customer_actions keeps its 13 columns, its `lifecycle` column renamed visit_type, source's word: it reads `deal_visit` on 5,300 rows, no longer `shopping_session` on every row.

1. **Names.** Kind-shaped by definition, renamed to source's nouns: customers, products, storefront_hosts, customer_actions; engine__pairing keeps its contract name.
2. **Populations.** As in source: 11,447 / 199 / 1 / 128,865.
3. **Flags.** All explained.
   - customers.deactivated_at, customer_actions.deactivated_at and storefront_hosts.deactivated_at 100 % NULL: no customer is deactivated, a decision is never deactivated, and the host stays up.
   - customers.deal_visit_state 92.3 % NULL: empty for a customer who never made a deal visit; 880 of 11,447 did. deals_list_state is not flagged: every customer joins the list after a first visit (11,447 runs).
   - products.retired_at 94.0 %: as in dimensional.
4. **Empty tables.** engine__pairing 0 rows: census records__engine__pairing 0 (the world declares no match), allowlisted in `expected-empty.yaml` with that line.

## retail / stream

Config: curated `docs/examples/retail/stream.yaml`. profile PASS.

Moved since 2026-12-22: the emit's rows (composite #220). The customer_action payload carries visit_type and the storefront_host payload is_deal_day (this branch's config); the deal lifecycles' state and run stay out of retail.customer's change scope, so they add no `u`.

1. **Names.** retail.customer, retail.customer_action, retail.product, retail.storefront_host: source's words.
2. **Populations.** customer c = 11,447 and u = 1,998 (as versions); customer_action c = 128,865; product c = 199 and d = 12 (the retirements); storefront_host c = 1 and u = 124 (the incident timeline, 118, and the is_deal_day changes, 6).
3. **Flags.** None.
4. **Empty topics.** None.

## retail / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/retail/corrupt-every-op.yaml`: 11,087 defects, coverage `13/13 injected (13 targeted)`. Exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned references below. 12 notices: the clean 8, 3 naming the drifted column, and one saying the elected key `presentation_id` of engine__decision is no longer one-to-one with record_id (distinct 128,858, NULL 3).

Moved since 2026-12-22: the emit's rows (composite #220), and the visit_type column source now ships, which schema_drift renames away. drop_events now falls on properties source does not show.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - customer_actions has 128,868 rows over 128,858 distinct id: 3 deleted, 3 phantoms, 3 duplicates. 3 ids are NULL and 7 ids appear twice (the 3 duplicates, and phantom or scaled ids that coincide with existing ones); the largest id is 933,100, outside the clean 1..128,865.
   - customer_actions has 7 columns instead of 8: schema_drift renamed prop__lifecycle to prop__lifecycle__drifted, the `columns`, `rename` and `descriptions` entries for visit_type each raised a notice, and visit_type is omitted. A learner given this extract cannot tell a deal visit from an ordinary one.
   - customer_action_products keeps 98,114 rows; its distinct action_id falls from 94,069 to 94,067: two rows' are NULL and a third reads 933,100 for 93,310, because their actions lost or changed their id. The bindings of the 3 deleted actions keep the deleted id, which names no action.
   - versions has 13,755 rows instead of 13,781: customer updates fall from 1,998 to 1,971 and storefront_host updates rise from 124 to 125. customers is identical to clean.
3. **Where each declared defect shows.**
   - null_cells (3) and mutate_cells scale (3) both target `presentation_id`, the elected key: the NULL ids and the out-of-range ids above.
   - dangle_reference (3) and mistype_reference (3) on prop__subject: customer_actions.customer_id is `__dangling__0` on 3 rows, and `CUS_T000162`, `UCST_003317` and `UCST_009590` on one each; none names a customer. mispoint_reference (3) is invisible by design.
   - delete_rows, insert_rows and duplicate_rows (3 each): the row changes above.
   - schema_drift (1): the omitted visit_type and its 3 notices.
   - freeze_series and shift_sim_time on customer history: the 27 frozen purchase_session_count changes are the fall in versions' customer updates (1,998 to 1,971). A collided purchase_session_count change (25) is the only audited change in its entry, so it moves the entry and adds none; the rest of both operations falls on the lifecycle series source does not ship. The one collided storefront error_rate change leaves the entry it shared: 1 more update.
4. **Not carried.** drop_events (5,300) falls on the customer's shopping-session state (4,006), which source does not ship, and on engine__decision's session_key history (1,294), which source does not read: every customer_actions.session_key is as in clean. distort_intervals (664 interval_gap on membership__customer__roles__bound): source does not ship roles__bound (header).
5. **Coverage.** 11 of the 13 operations reach the export; drop_events and distort_intervals do not.
6. **Flags.** customer_actions and customer_action_products rows exceed their distinct id, from the defects above. The others are the clean ones.
7. **Empty tables.** None.

### For a human (retail)

Look for the seasonal calendar (weekend lifts, Black Friday and Cyber Monday spikes, the holiday bell, off-season slumps) in customer_actions by day, and for the five storefront incidents: dim_storefront's error_rate versions against begin_checkout and purchase rates in the same windows, and the traffic dip the `_traffic` influences describe. Black Friday is now each year's best day by orders and by revenue: check how much of it is the deal visits (`visit_type = 'deal_visit'`, on the days dim_storefront's is_deal_day is true) and how much ordinary traffic, and that a product's price fits its category (composite #223: smartphones $129 to $1,199, accessories $7 to $149) and its market tier: within a category budget is cheaper than mainstream and mainstream than premium, and the four `flagship` products stand outside that order.

## ride-sharing / dimensional

Config: curated `docs/examples/ride-sharing/dimensional.yaml`. All gates PASS.

Moved since 2026-12-22: the emit's rows (composite #221). The 12 listed riders are now 10,000 generated ones, each requesting trips at a small rate, so most make none in the week, and a free driver is drawn at random rather than the first. No table or column moved.

1. **Names.** Domain words: dim_rider, dim_zone, dim_driver, dim_trip, dim_date, fact_trip, fact_trip_state, fact_match_wait, fact_driver_assignment, fact_driver_busy.
2. **Populations.** dim_rider 10,000, dim_zone 5, dim_driver 6 equal the census. fact_trip 1,531 = records__trip, each with its rider fk (the trip's own `prop__rider` link). Only 1,406 riders made a trip (1,284 one, 119 two, 3 three; header): the other 8,594 rows of dim_rider are riders who never rode, a census fact, not padding. fact_trip_state 6,937 state intervals. fact_match_wait 1,028 = engine__queue.waiters. fact_driver_assignment 1,531 = driver.capacity__holders. fact_driver_busy 1,009 = driver.capacity__allocated history. dim_date 8 = the 7-day run plus 1.
3. **Flags.** All explained: the interval and hold facts have many rows per driver (6) or trip (1,531). No column passes 30 % NULL.
4. **Empty tables.** None. engine__pairing and trip.roles__output (0 rows each) are read by no declared table.

## ride-sharing / source

Config: curated `docs/examples/ride-sharing/source.yaml`. All gates PASS, with 4 `slice_only` notices (entered__trip and surge_tier).

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. riders.name is now a first name minted by the projection, 647 distinct over 10,000 riders (header), so it is not an id. No table or column moved.

1. **Names.** The ride platform's nouns: trips, riders, zones, drivers, trip_pickup_zones, trip_drivers, driver_assignments, dispatch_queues, dispatch_queue_waits, versions.
2. **Populations.** trips 1,531, riders 10,000, zones 5, drivers 6, trip_pickup_zones 1,531 and trip_drivers 1,531 (trip.roles__bound, one table per role), driver_assignments 1,531, dispatch_queues 1, dispatch_queue_waits 1,028. versions 9,474 = trip 1,531 creates + 6,934 updates (5,406 status changes, 1,528 trip ends) + driver 6 + 1,003.
3. **Flags.** All explained.
   - trip_drivers.released_at is NULL on the 3 trips underway, under the flag line.
   - dispatch_queue_waits: 1,028 rows over the one queue. driver_assignments: 1,531 over 6 drivers.
4. **Empty tables.** None.

## ride-sharing / base

Config: curated `docs/examples/ride-sharing/base.yaml`. All gates PASS, with 2 `slice_only` notices.

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. No table or column moved.

1. **Names.** Kind-shaped, renamed to source's nouns; engine__decision ships as pickup_assignments (its decisions are pickup_assigned) and engine__queue as dispatch_queues. engine__pairing keeps its contract name.
2. **Populations.** trips 1,531, pickup_assignments 1,531, riders 10,000, zones 5, drivers 6, dispatch_queues 1.
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL on dispatch_queues, drivers, riders, zones and pickup_assignments: no fixed record is deactivated and a decision never is. trips are deactivated when they end (1,528 of 1,531), so theirs is not flagged.
4. **Empty tables.** engine__pairing 0 rows: census 0 (no match declared), allowlisted with that line.

## ride-sharing / stream

Config: curated `docs/examples/ride-sharing/stream.yaml`. profile PASS.

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. No topic moved; riders are still not streamed (created at seed and never changed, header).

1. **Names.** rides.trip and rides.driver.
2. **Populations.** rides.trip c = 1,531, u = 5,406, d = 1,528 (the ended trips; 3 underway), 8,465 events, the trip audit in versions. rides.driver c = 6, u = 1,003, 1,009 events = fact_driver_busy.
3. **Flags.** None.
4. **Empty topics.** None.

## ride-sharing / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/ride-sharing/corrupt-every-op.yaml`: 398 defects, coverage `13/13 injected (13 targeted)`. Exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:PASS`: no orphaned reference is in a table this config ships. 8 notices: the clean 4, 3 naming the drifted rider column, and one saying the elected key `presentation_id` of rider is no longer one-to-one with record_id (distinct 9,993, NULL 3).

Moved since 2026-12-22: the emit's rows (composite #221), and the generator now aims the records-level operations (null_cells, mutate_cells, delete/insert/duplicate_rows, schema_drift) at records__rider, no longer records__engine__decision, so they reach the export. The three reference operations stay on records__engine__decision.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - riders has 10,003 rows over 9,993 distinct id: 3 deleted, 3 phantoms, 3 duplicates. 3 ids are NULL and 7 ids appear twice (the 3 duplicates, phantom ids that coincide with existing ones, and one scaled id that is another rider's); the largest id is 78,940, outside the clean 1..10,000.
   - riders has 2 columns instead of 3: schema_drift renamed prop__loyalty to prop__loyalty__drifted, the `columns`, `rename` and `descriptions` entries for `loyalty` each raised a notice, and the column is omitted.
   - trips differs from clean on one row: trip 1,361's rider_id reads 6,950 for 695, the scaled id of its rider, which is another real rider's id. The join resolves, to the wrong rider, so refs cannot see it. No trip belongs to a deleted or NULL-id rider.
   - versions has 9,353 rows instead of 9,474: trip updates 6,934 → 6,813; driver updates keep 1,003. trip_drivers differs on 3 rows; trip_pickup_zones on none.
3. **Where each declared defect shows.**
   - null_cells (3) and mutate_cells scale (3) on rider `presentation_id`, the elected key: the NULL ids and the scaled ids above (6,950, 68,380, 78,940).
   - delete_rows, insert_rows and duplicate_rows (3 each) on records__rider: the row changes above.
   - schema_drift (1): the omitted loyalty column and its 3 notices.
   - drop_events, freeze_series and shift_sim_time on trip history, and shift_sim_time on driver history: versions. The log audits a trip's state__trip alone (as `status`), so each of its 136 lost changes (71 dropped, 65 frozen) shows: 121 remove an update, and 15, a trip's first state, leave a create without a status. The collisions leave the count as it is, and what hit the producer's status property (33 frozen, 41 collided) shows nowhere. The 13 collided driver changes leave the count as it is. drop_events' 98 rider `name` drops show nowhere: source does not audit riders, and the name on each rider is as in clean.
   - distort_intervals (3 interval_gap on membership__trip__roles__bound): the 3 changed trip_drivers rows.
4. **Not carried.** dangle_reference, mispoint_reference and mistype_reference (3 each) target records__engine__decision's prop__subject, which this config does not ship (the answer key ships it as pickup_assignments).
5. **Coverage.** 10 of the 13 operations reach the export.
6. **Flags.** riders' rows exceed its distinct id, from the defects above. The others are the clean ones.
7. **Empty tables.** None.

### For a human (ride-sharing)

The atlas's headline is the match wait. Check that fact_match_wait's waits (1,028 of 1,531 trips, 1.4 seconds to 78.5 minutes, mean 28.2, per the header) pile up in the hours when fact_driver_busy shows all six drivers busy, and that demand peaks through the day. Drivers are now drawn at random among the free ones, so the trips should be shared out across the six (239 to 269 holds each, header), not stacked on Driver-1. A per-rider average over dim_rider (0.15 trips) is dominated by the riders who never rode; over the riders who did, it is 1.09.

## ride-sharing-marketplace / dimensional

Config: curated `docs/examples/ride-sharing-marketplace/dimensional.yaml`. All gates PASS.

Moved since 2026-12-22: the emit's rows (composite #221). A rider's `status` gains `matched`, and the surge's demand count is now the riders still waiting, while a zone with no available driver surges whether anybody waits or not: demand level moves far less often (206 intervals instead of 675). About 1 % of riders and drivers are other records. No table or column moved.

1. **Names.** Domain words: dim_rider, dim_driver, dim_zone, dim_date, fact_match, fact_rider_state_history, fact_driver_state_history, fact_driver_zone, fact_rider_loyalty and the four zone signals fact_zone_demand_level, fact_zone_supply_level, fact_zone_rider_signup_multiplier, fact_zone_driver_logon_multiplier.
2. **Populations.** dim_rider 2,454, dim_driver 2,040 and dim_zone 3 equal the census; the rider dim carries its pickup and dropoff zone links, the driver dim its base zone. fact_match 6,374 = records__engine__pairing. The interval facts equal their history series (header): rider states 36,337, driver states 23,378, driver zone 5,642, loyalty 4,897, supply level 1,409, demand level 206, each multiplier 447. dim_date 31 = the 30-day run plus 1.
3. **Flags.** All explained.
   - fact_rider_loyalty.exited_at 50.1 % NULL: each rider's current band is open at the horizon, 2,454 of 4,897.
   - fact_driver_zone.exited_at 36.2 % NULL: each driver's last stay is open, 2,040 of 5,642, though only 11 drivers are online at the horizon (header, Traps).
   - The state, loyalty and zone facts have many intervals per rider, driver or zone.
   - Not a flag, but a reader can be misled: the levels do not show every surge. A zone with no free driver surges whether anybody waits or not, with both levels at 1.0, so of Downtown's 53 boosted hours only 13 have demand level above supply (Midtown 41 of 115, Riverside 43 of 139; header, Traps). The multipliers say when a zone surges.
4. **Empty tables.** None. engine__decision and every membership table (0 rows) are read by no declared table.

## ride-sharing-marketplace / source

Config: curated `docs/examples/ride-sharing-marketplace/source.yaml`. All gates PASS, with 4 `slice_only` notices.

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. riders.status can now read `matched` (from the match to the pickup), and `seeking` is the wait itself. No table or column moved.

1. **Names.** The app database's nouns: riders, drivers, zones, matches, versions.
2. **Populations.** riders 2,454, drivers 2,040, zones 3, matches 6,374. versions 63,198 = driver 2,040 + 23,367, rider 2,454 + 33,883, zone 3 + 1,451.
3. **Flags.** None.
4. **Empty tables.** None.

## ride-sharing-marketplace / base

Config: curated `docs/examples/ride-sharing-marketplace/base.yaml`. All gates PASS, with 2 `slice_only` notices.

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. No table or column moved.

1. **Names.** Kind-shaped, renamed to source's nouns (engine__pairing ships as matches, zone_market as zones). engine__decision keeps its contract name.
2. **Populations.** riders 2,454, drivers 2,040, zones 3, matches 6,374.
3. **Flags.** All explained.
   - riders.deactivated_at and zones.deactivated_at 100 % NULL: every rider is still active at the horizon, and zones are fixed. 2,029 of 2,040 drivers logged off for good, so drivers' is not flagged.
4. **Empty tables.** engine__decision 0 rows: census 0 (the world makes no decisions; its events are the matches), allowlisted with that line.

## ride-sharing-marketplace / stream

Config: curated `docs/examples/ride-sharing-marketplace/stream.yaml`. profile PASS.

Moved since 2026-12-22: the emit's rows (composite #221), as in dimensional. The rider topic has 25,029 `u` events instead of 20,746: `status` is now written at every request, not only the first, and reads `matched` from the match to the pickup.

1. **Names.** marketplace.rider, marketplace.driver, marketplace.zone, marketplace.match.
2. **Populations.** rider c = 2,454, u = 25,029, no d (no rider leaves). driver c = 2,040, u = 11,833, d = 2,029 (logged off for good). match c = 6,374, d = 6,372 (two still held at the tape's end). zone c = 3, u = 1,451. All as the header's census.
3. **Flags.** None.
4. **Empty topics.** None.

## ride-sharing-marketplace / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/ride-sharing-marketplace/corrupt-every-op.yaml`: 2,440 defects, coverage `12/13 injected (12 targeted)`; distort_intervals found no target, because every membership table is 0 rows. Exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned riders below. 4 notices, as clean.

Moved since 2026-12-22: the emit's rows (composite #221), and the generated config now freezes every series but `status` (before, every series but `state__rider_journey`); drop_events keeps its two properties, `status` and `state__rider_journey`.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - matches has 6,377 rows over 6,374 distinct match_id: 3 deleted, 3 phantoms, 3 duplicates. 15 clean rows are gone and 18 rows are new.
   - versions has 63,838 rows instead of 63,198: driver updates 23,367 → 23,577, rider 33,883 → 34,303, zone 1,451 → 1,461. 55 riders differ from clean in `updated_at` alone.
3. **Where each declared defect shows.**
   - dangle_reference (3), null_cells (3) and mistype_reference (3) on prop__requester: matches.rider_id is -1 on 3 rows, NULL on 3, and 8,844, 5,112 and 9,151 on one each; none of the four numbers is a rider. mispoint_reference (3) is invisible by design.
   - delete_rows, insert_rows and duplicate_rows (3 each): the row changes above.
   - drop_events and freeze_series on rider and driver history and shift_sim_time on rider, driver and zone history: versions. Most changes share their instant's entry with others, so a lost one seldom removes an entry and a collided one makes its own: the updates rise.
4. **Not carried.** schema_drift and mutate_cells typo target prop__match_type, which source does not ship (`ride_match` on every match).
5. **Coverage.** 10 of the 12 injected operations reach the export.
6. **Flags.** matches' rows exceed distinct match_id by the duplicates.
7. **Empty tables.** None.

### For a human (ride-sharing-marketplace)

Look for weekend_evening_demand (Friday and Saturday evenings) and the concert_letout_shock on the opening Friday night in fact_match and fact_rider_state_history, for the surge loop (fact_zone_demand_level rising, then fact_zone_rider_signup_multiplier damping and fact_zone_driver_logon_multiplier lifting signups and log-ons by zone), and for loyalty-driven churn in fact_rider_loyalty. Read the surge from the multipliers, not from demand level alone: in most boosted hours (210 of 307) demand level is not above supply, because a zone with no free driver surges with both levels at 1.0. In fact_driver_zone, check that trips drain drivers into Downtown (3,290.9 driver-hours there against 2,580.5 for the drivers based there) and out of Riverside (1,711.5 against 1,975.7).

## saas-billing / dimensional

Config: curated `docs/examples/saas-billing/dimensional.yaml`. All gates PASS.

Moved since 2026-12-22: the emit's rows (composite #220). A company that cancels now runs to the end of that month in the new state `cancelling`, seats and usage included, and is cancelled at 00:00 on the 1st, when every seat closes into offboarded at once; the user state `offboarding` is gone. 149 more users hold seats, and the data ends at 2030-12-31 23:59:59.999999999. No table or column moved. Since 2026-12-24 `valid_from` and `valid_to` of dim_company and dim_user_status are timestamps (they were days), so `(id, valid_from)` is unique and the warehouse loads month by month.

1. **Names.** The billing track's twelve complex_queries names (dim_company, dim_account, dim_account_terms, dim_plan_terms, dim_sku, dim_rate_tier, dim_promotion, dim_user, dim_user_status, fact_credit, fact_usage_event, and fact_company_status_history, there fact_lifecycle_interval), plus custom_tier, fact_user_status_history, fact_account_engagement and dim_date: 16 tables, the config's set. The header explains each: dim_account, dim_account_terms and fact_account_engagement read the company record, the one commercial entity, and account_id carries its CMP- id.
2. **Populations.** dim_account 533 = records__company. dim_company 1,624 = company.status history (onboarding 533, active 533, cancelling 284, cancelled 274: 10 companies are still cancelling at the end of the data). dim_account_terms 3,094 = the company's term versions. dim_user 10,281 = records__user; dim_user_status 24,351 = user.status history (provisioned 10,281, active 10,265, offboarded 3,805). fact_credit 370 = records__credit. dim_plan_terms 3, dim_promotion 5, dim_rate_tier 10 and dim_sku 7 equal their kinds. fact_usage_event 432,720 = records__engine__decision. fact_company_status_history 7,366, fact_user_status_history 889,741 (= the stream's `user` events) and fact_account_engagement 8,948 equal their series. custom_tier 28 = the supplement CSV. dim_date 2,222 = 2025-12-01..2031-12-31. A reader counting churn should count `cancelled` (274), not `cancelling` (284): a cancelling company still has its seats and its usage.
3. **No two tables are one-to-one copies.** The 16 tables have 16 distinct row counts. The three that read the company differ in grain: dim_account 533 (one row per company), dim_account_terms 3,094 (term versions) and dim_company 1,624 (status versions), with disjoint attribute columns.
4. **Flags.** All explained.
   - dim_company.valid_to 32.8 % and dim_user_status.valid_to 42.2 % (and their date keys): the open current version, 533 / 1,624 and 10,281 / 24,351.
   - dim_account_terms.included_units_per_seat_override 87.1 %: absent until an enterprise renewal sets it (atlas, header).
   - dim_rate_tier.to_units 40 %: the open-ended top band of each ladder (4 of 10). effective_to 90 %: 9 bands never repriced, 1 deactivated (the stream's rate_tier d = 1). The bands now meet end to end: each from_units equals the to_units of the band below (5,000 and 5,000), and a band applies above its from_units, so a volume of exactly 5,000 belongs to the lower band. A reader who takes both bounds as inclusive counts it twice.
   - dim_sku.flat_fee 71.4 %: the 5 metered SKUs; only the 2 flat add-ons carry a fee.
   - custom_tier.pct_of_list 89.3 % and effective_to 71.4 %: the author's supplement cells; forge makes no claim about them.
   - Rows greater than distinct first column: the version tables, the interval facts, the engagement series, and custom_tier (28 rows over 4 companies, several ladder rows each).
5. **Empty tables.** None. The census's three empty tables (records__engine__pairing and both roles__output) are read by no declared table.

## saas-billing / source

Unedited `init` proposal (`docs/qa/merge-gate/configs/saas-billing/source.yaml`). All gates PASS, with 4 `slice_only` notices.

Moved since 2026-12-22: the emit's rows (composite #220), as in dimensional; the proposal gains one comment, on a source's `render`. No table or column moved.

1. **Names.** Kind-shaped, as `init` proposes: company, credit, decision, pairing, plan_terms, promotion, rate_tier, sku, user, versions. The world's type names are already billing words; `decision` and `pairing` are the engine kinds' names with the `engine__` prefix dropped. An author would rename `decision` (usage events, say).
2. **Populations.** Every state table equals its census kind (533 / 370 / 432,720 / 0 / 3 / 5 / 10 / 7 / 10,281). versions 905,284 = company 533 creates + 15,010 updates, user 10,281 + 879,460: the proposal audits the two types with tracked columns; neither engine kind has a tracked property, so both stay commented alternatives in `versions` (lifecycle-only). The junctions stay commented stubs until an author names them (Decision 9). Company updates are fewer than before (16,264) although status changes are more (1,624, 1,350 before): the engagement score, the company's most frequent change, has 8,948 intervals instead of 10,245.
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL on company, credit, decision, plan_terms, sku and user: none of those records is ever deactivated. A cancelled company or an offboarded seat is a lifecycle state, not a deactivation; a decision is archival and never rewritten.
   - rate_tier.deactivated_at 90 %: the 1 repriced band. rate_tier.to_units 40 %: the open top bands. sku.flat_fee 71.4 %: the metered SKUs.
   - company.allowance_override 87.1 %: the current state; most companies never had an enterprise review set it.
4. **Empty tables.** pairing 0 rows: census records__engine__pairing 0 (the world declares no match); the proposal carries the comment `engine__pairing has no rows in this emit` above it. `expected-empty.yaml` allowlists it under `source:` with that census line.

## saas-billing / base

Bare `mode: base` config (`docs/qa/merge-gate/configs/saas-billing/base.yaml`). All gates PASS, with 2 `slice_only` notices.

Moved since 2026-12-22: the emit's rows (composite #220), as in dimensional. No table or column moved.

1. **Names.** Kind-shaped by definition: company, credit, engine__decision, engine__pairing, plan_terms, promotion, rate_tier, sku, user. A bare config renames nothing.
2. **Populations.** Every table equals its census kind, engine__decision 432,720 and user 10,281 included.
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL: as in source, plus engine__decision, whose decisions are never deactivated. promotion's is not flagged: all 5 campaigns end.
   - prop__allowance_override 87.1 %, prop__to_units 40 % and prop__flat_fee 71.4 %: as under source.
4. **Empty tables.** engine__pairing 0 rows: census records__engine__pairing 0 (the world declares no match). The bare config ships every kind, and `docs/examples/saas-billing/expected-empty.yaml` allowlists it under `base:` with that census line.

## saas-billing / stream

Unedited `init` proposal (`docs/qa/merge-gate/configs/saas-billing/stream.yaml`). profile PASS.

Moved since 2026-12-22: the emit's rows (composite #220), as in dimensional; the proposal carries the new emit's descriptions. No topic moved.

1. **Names.** Kind-shaped topic names: the seven world types plus engine__decision. An author would rename engine__decision (usage events, say).
2. **Populations.** Creates equal the census on every topic: company 533, credit 370, engine__decision 432,720, plan_terms 3, promotion 5, rate_tier 10, sku 7, user 10,281. company u = 15,010 and user u = 879,460, as in versions; user's 889,741 events equal fact_user_status_history. promotion d = 5 (every campaign ends), rate_tier d = 1 (the repriced band). credit, plan_terms and sku are creates only.
3. **Flags.** None.
4. **Empty topics.** None. The proposal leaves engine__pairing, which has no rows, commented.

## saas-billing / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/saas-billing/corrupt-every-op.yaml`: 21,295 defects, coverage `13/13 injected (13 targeted)`. Exported with the source row's `init` config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned subjects below. 4 notices, as clean.

Moved since 2026-12-22: the clean emit's rows (composite #220), so every count below; the operations target the same tables and properties.

1. **Names.** As in source, except that decision's lifecycle column arrives as `lifecycle__drifted`: the unedited proposal names no column list, so the drifted column passes through under its new name.
2. **Populations versus the clean source.** decision has 432,723 rows over 432,720 distinct id (432,720 − 3 deleted + 3 phantoms + 3 duplicates). Against clean, 15 decision rows are gone or changed and 18 are new or changed, all accounted for below; every other decision row is identical. 131 users and 6 companies differ from clean in `updated_at` alone; credit, plan_terms, promotion, rate_tier, sku and pairing are identical. versions has 896,855 rows instead of 905,284: company updates 15,010 → 14,962, user 879,460 → 871,079.
3. **Where each declared defect shows.**
   - delete_rows (3): ids 362,391, 399,822 and 412,804 are absent. insert_rows (3): phantom ids 432,720–432,722. duplicate_rows (3): ids 106,749, 209,701 and 368,597 appear twice.
   - dangle_reference (3), null_cells (3) and mistype_reference (3) on prop__subject: decision.subject is -1 on 3 rows, NULL on 3, and 20,822, 15,200 and 48,999 on one each (2,082, 1,520 and 4,899 in clean); none of the four numbers is a user.
   - mispoint_reference (3) on prop__subject: subject names another real user (1,457 → 3,471, 4,705 → 1,394, 5,189 → 3,866).
   - schema_drift (1): the renamed column. mutate_cells typo (3) shows in it as `user_lfiecycle`, `user_lifceycle` and `user_ilfecycle`.
   - drop_events, freeze_series and shift_sim_time on company and user history (most on `state__user_lifecycle`: 8,892 drops and 8,646 collisions) show as the fall in versions' updates and in the changed `updated_at` cells.
4. **Not carried.** distort_intervals (2,835 interval_gap on membership__user__roles__bound): the collection junctions stay commented stubs (Decision 9).
5. **Coverage.** 12 of the 13 operations reach the export.
6. **Flags.** The source entry's, plus decision's rows exceeding distinct id by the 3 duplicates.
7. **Empty tables.** pairing 0 rows, allowlisted as in source.

### For a human (saas-billing)

Look for invite_only_launch (near-empty early accounts), the spring_push fortnight each March in fact_usage_event, the fall_buying_season signup surge each September in dim_account, and engagement_refresh's daily score in fact_account_engagement. The score follows how many seats are live, and seats now stay live through the cancelling month, so do not expect it to fall before a cancellation (in the cancelling months it only rises): it drops to 1.0 on the day the company is cancelled, when every seat closes (238 of the 274 cancelled companies take that last roll-up). The billing exercises in the overlay are the real test: none of their outcomes is stored.

## security-logs / dimensional

Config: curated `docs/examples/security-logs/dimensional.yaml` (the labeled tier). All gates PASS.

Moved since 2026-12-16: dim_host lost provisioning, read from `origin` (origin-off, #135). A host of the generated fleet still has its row in dim_fleet_host. Nothing else moved.

1. **Names.** SIEM words: dim_host, dim_fleet_host, dim_account, dim_server, dim_firewall_rule, dim_date, fact_security_event and one fact_host_<lifecycle> journey per lifecycle a session or an approach runs (the session_ and weekend_ lifecycles, and the three approach_ walks; dispatch has no table). The labeled tier keeps the approach names by design (header).
2. **Populations.** dim_host 121 (117 internal, 4 external), dim_fleet_host 104 (the generated fleet), dim_account 117, dim_firewall_rule 9, dim_server 48 versions over 42 servers. fact_security_event 438,499 = records__engine__decision. dim_date 120 = the declared 2026-01-01..2026-04-30 (see the header gap in Findings).
3. **Flags.** All explained.
   - fact_security_event's sparse fks: dst_server_id 74.6 % NULL (set on the 111,565 connection rows), rule_id 76.5 % (set on 103,249 of the 111,565 firewall rows; 8,316 matched no rule), account_id 74.7 % (set on the 111,125 auth rows). The header calls this the SIEM shape.
   - dim_server.valid_to 87.5 %: 42 open versions of 48; mail01..03 move port and back.
   - fact_host_approach_business_hours.state and left_at 79.1 %: one pre-start interval (state NULL) and one open interval per host, the same row on a host that never runs the walk (121 of 153).
   - The journey facts have many intervals per host (121).
4. **Empty tables.** None. engine__pairing (0) is not declared.

## security-logs / source

Config: curated `docs/examples/security-logs/source.yaml` (the unlabeled tier). All gates PASS, label PASS, with 44 `slice_only` notices (the eleven lifecycles' `entered__` columns on both host tables and in two host audit sources).

Moved since 2026-12-16: fleet_hosts lost fleet_number, read from `origin_number` (origin-off, #135). Nothing else moved.

1. **Names.** A SIEM's backing store: named_hosts, fleet_hosts, accounts, servers, firewall_rules, security_events, event_entities, versions. No name carries a label.
2. **Populations.** named_hosts 17 + fleet_hosts 104 = 121 hosts; accounts 117, servers 42, firewall_rules 9, security_events 438,499, event_entities 325,939 (the decision bindings, at most one per event). security_events carries `details`, the event's JSON payload reduced to `bytes_transferred`, which the 98,290 session_opened events have; the other 340,209 rows read `{}` (header). versions 172 = 121 host creates + 42 server creates + 6 port changes + 3 decommissions.
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL on accounts, firewall_rules and both host tables: never deactivated.
   - servers.deactivated_at 92.9 %: metrics01..03 are decommissioned on 2026-02-14 (header: "do not fix the sparse column").
4. **Empty tables.** None.

## security-logs / base

Config: curated `docs/examples/security-logs/base.yaml` (the answer key). All gates PASS, with 11 `slice_only` notices.

Moved since 2026-12-16: `origin` and `origin_number` left every table (origin-off, #135); a learner meets neither, so no column says which step of the simulation made a row. Nothing else moved.

1. **Names.** Kind-shaped, renamed: hosts, accounts, servers, firewall_rules, security_events; engine__pairing keeps its contract name. The lifecycle state columns are named for their lifecycle.
2. **Populations.** hosts 121, accounts 117, servers 42, firewall_rules 9, security_events 438,499.
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL on accounts, firewall_rules, hosts and security_events; servers 92.9 % (the 3 decommissions).
   - The hosts' lifecycle states are the current state, NULL where the host does not run that lifecycle: session_developer and weekend_developer 63.6 % (44 developer hosts), the finance and kiosk lifecycles 71.1 % (35 hosts each), session_service_account 97.5 % (3 hosts). Those sum to the 117 internal hosts. The approach walks run only on the 4 external hosts: 2, 1 and 1 are in a walk's state at the horizon (98.3 %, 99.2 %, 99.2 %).
4. **Empty tables.** engine__pairing 0 rows: census 0 (no match declared), allowlisted with that line.

## security-logs / stream

Config: curated `docs/examples/security-logs/stream.yaml` (unlabeled). profile PASS, label PASS.

1. **Names.** security_events and server_inventory.
2. **Populations.** security_events c = 438,499. server_inventory c = 42, u = 6 (mail01..03 to port 9999 and back), d = 3 (the metrics decommissions): 51 events, as the header says.
3. **Flags.** None.
4. **Empty topics.** None.

## security-logs / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/security-logs/corrupt-every-op.yaml`: 17,854 defects, coverage `13/13 injected (13 targeted)`. Exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned references below. 44 notices, as clean.

Moved since 2026-12-16: fleet_hosts lost fleet_number, as in source (origin-off, #135). No defect count moved.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - security_events has 438,502 rows over 438,499 distinct id: 3 deleted, 3 phantoms, 3 duplicates.
   - event_entities is identical to clean: the bindings of the 3 deleted events keep their ids, which name no event.
   - versions keeps its 172 rows; one server's return to port 25 stands at the instant it left it. That server and 3 fleet_hosts differ from clean in `updated_at` alone.
3. **Where each declared defect shows.**
   - dangle_reference (3), null_cells (3) and mistype_reference (3) on prop__subject: security_events.src_host_id is -1 on 3 rows, NULL on 3, and 141, 150 and 1,144 on one each; none of the four numbers is a host. mispoint_reference (3) is invisible by design.
   - delete_rows, insert_rows and duplicate_rows (3 each): the row changes above.
   - shift_sim_time: one of its collisions is on server `port`, the moved return above.
4. **Not carried.** schema_drift and mutate_cells typo target prop__lifecycle, which the unlabeled tier drops. drop_events, freeze_series and every other collision fall on host lifecycle and generator properties the audit does not carry. distort_intervals (3,251 interval_gap on membership__host__roles__bound): not exported.
5. **Coverage.** 8 of the 13 operations reach the export.
6. **Flags.** security_events rows exceed distinct id by the 3 duplicates.
7. **Empty tables.** None.

### For a human (security-logs)

The atlas puts the attack signal in a shift in per-host reach and denies after a 30-day clean baseline, not in any labeled event. Look for the four external hosts' destination breadth and deny rate rising after day 30, for segment_reach and subnet_spread widening neighbours' reach, and for the credential_service_wobble (a day of auth_rejected) and mail_maintenance (refused connections while mail01..03 sit on port 9999) as the benign look-alikes.

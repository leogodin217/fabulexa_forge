# Merge-gate domain reading

Every export and stream profile in `profiles/`, read against its world's `ATLAS.md`
(the emit's own description of its world), the emit's sidecar (`base.json`: the row
census, quoted in the header of the world's `expected-empty.yaml`, types and membership
tables), the config's header comment and the world's `expected-empty.yaml`.
The profiles come from one real run of 2026-12-22 on the seven named worlds at composite
65e40fad5 (base format 20), recorded in `matrix.md`: 53 rows, every row clean, every peak
under 4 GiB, THP `madvise`. Every row count, notice count and declared-defect count is
the run of 2026-12-16's (composite 4a284c048, format 19). Of the 35 profiles, 19 are what
that run wrote. Sixteen moved, by columns only, and their entries below are re-read:

| Profile | What moved it |
|---|---|
| every `base` (seven) | `origin` and `origin_number` leave every base table unless the config sets `base.include_origin`, which no published base config does (origin-off, #135) |
| parent-child `dimensional` | Dimensional `init` writes `origin` and `origin_number` as commented columns, so dim_group and fact_member lose `origin` (origin-off, #135) |
| ride-sharing `dimensional` and `source` (and its `corrupted-source`) | rider_trip_number, read from `origin_number`, leaves fact_trip and trips (origin-off, #135) |
| saas-billing `dimensional` | seat_number, read from `origin_number`, leaves dim_user (origin-off, #135) |
| security-logs `dimensional` | provisioning, read from `origin`, leaves dim_host (origin-off, #135) |
| security-logs `source` (and its `corrupted-source`) | fleet_number, read from `origin_number`, leaves fleet_hosts (origin-off, #135) |
| nhs `dimensional` | fact_surgical_pathway gains theatre_id and procedure_id, its two role-bound links (forge-prep, #130) |

The configs this matrix generates moved too, in comments only: every `corrupt-every-op.yaml`
names the new emit's `base.json` digest; parent-child's `init` configs and saas-billing's
source and stream `init` configs carry the 65e40fad5 emit's descriptions, and parent-child's
dimensional and source proposals leave `origin` and `origin_number` commented, each under one
sentence saying why (origin-off, #135). None of them moved a profile but those above.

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
is present but thin: 52 waits in three years (45 for a consultant, 7 for a bed), so a
teacher should show it as winter pressure, not as a standing backlog.

## nhs / dimensional

Config: curated `docs/examples/nhs/dimensional.yaml`. Gates: scd2, refs, trace, zero, determinism and profile all PASS.

Moved since 2026-12-16: fact_surgical_pathway gained theatre_id and procedure_id (forge-prep, #130), read from the decision's bindings by role (`surgery_theatre`, `surgery_procedure`). The table now says which theatre an operation used and which procedure was picked or performed. Nothing else moved.

1. **Names.** All domain words. Twelve dims: patient, consultant, ward, theatre, diagnostic_test, procedure, medication, the three clinic diaries (outpatient_clinic, cancer_clinic, operating_list), specialty_queue and date. The facts are named for NHS care processes: emergency_care, admitted_care, outpatient, diagnostics, cancer_pathway, surgical_pathway, post_discharge, fft, fft_response, waiting_list_deterioration, booking, ward_stay, specialty_queue_wait, consultant_allocation/caseload, the catalogue bridges (medication_administration, diagnostic_test, procedure, theatre_session), hai_status, patient_status and `fact_pathway_state`, one journey table over the nine patient pathways (`pathway_type`, `episode_number`). The header's name table keeps 29 legacy warehouse names, renames 2 and adds dim_specialty_queue and fact_specialty_queue_wait.
2. **Populations.** All counts match the census. dim_patient has 55,298 Type-2 versions over 15,481 distinct patient_id (records__patient 15,481). Consultant 30, ward 10, theatre 5, diagnostic_test 12, procedure 30, medication 10 and each clinic diary 5 equal their records__ counts; dim_specialty_queue is 11 (records__engine__queue: 6 consultant specialties, 5 ward specialties). The care facts split engine__decision (119,968) by decision type, as the header's name table lists. fact_booking 9,668 = records__engine__booking. fact_consultant_allocation 12,979 = membership__consultant__capacity__holders. fact_ward_stay 2,864 = membership__ward__capacity__holders. fact_specialty_queue_wait 52 = membership__engine__queue__waiters. The four bridges sum to the decision bindings: 5,844 + 10,641 + 3,371 + 1,486 = 21,342. fact_consultant_caseload 25,808, fact_hai_status 19,914 and fact_patient_status 46,325 equal their history series (the header's counts). dim_date has 1,096 rows: 1,095 days to the horizon plus 1.
3. **Occupancy and correspondence.** The overlay's three `-- expect: no rows` blocks return nothing on this row's export (`readme_sql.py` over `README-overlay.md`: 7 blocks run, 4 with an expectation, 3 printed results compared, 0 findings). No ward holds more patients than its `total_beds` at any instant. Every one of the 2,864 stays has its spell's `ward_assignment` milestone in fact_admitted_care (same patient, `assigned_at = occurred_at`), and every one of the 2,864 milestones has its stay.
4. **Flags.** All explained.
   - fact_booking has three per-diary fks and each row fills exactly one of them: outpatient_clinic_id 44.0 %, cancer_clinic_id 75.4 % and operating_list_id 80.6 % NULL sum to 200 %, two NULLs per row.
   - fact_pathway_state carries no NULL state: a pathway's rows start when it first starts (`episode_number` 1-9, never 0). `exited_at` is NULL on the 42,334 open intervals at the horizon (42,334 / 187,301 = 22.6 %, under the flag line).
   - The same open interval explains fact_hai_status.exited_at (15,481 / 19,914 = 77.7 %) and fact_patient_status.exited_at (15,481 / 46,325 = 33.4 %).
   - fact_surgical_pathway.theatre_id 85.3 % and procedure_id 66.7 % NULL: an operation and a pre-op assessment are two rows each, and the two links tell them apart (the table's description). theatre_id is filled on the 1,486 theatre rows (= fact_theatre_session) and procedure_id on the 3,371 rows that pick or perform a procedure (= fact_procedure); no row fills both. A learner who counts operations counts the theatre rows, not the milestones.
   - Rows greater than the distinct first column:
     - dim_patient: Type 2.
     - The state, hai and status facts: long-form intervals keyed by patient_id.
     - fact_consultant_allocation and fact_consultant_caseload: many holds or intervals per consultant (30).
     - fact_ward_stay: 2,864 stays over 10 wards, keyed `[ward_id, join_index]`.
     - fact_specialty_queue_wait: 52 waits over 2 queues. The header says why: all 45 consultant waits are on specialty 300 and all 7 bed waits on specialty 340.
     - fact_medication_administration: 5,844 rows over 2,864 event_id, several drugs per admission; 2,864 is also the stay count.
     - fact_fft_response: 2,208 rows over 1,871 patients, because a patient can be surveyed more than once (2,338 invitations).
5. **Empty tables.** None. The census has nine empty tables; `expected-empty.yaml` records that no declared table reads one.

## nhs / source

Config: curated `docs/examples/nhs/source.yaml`. All gates PASS, with 20 notices, all of them `slice_only` omissions (the nine `entered__` columns on patients and in the log, and `attended_at` on appointments and in the log).

1. **Names.** All domain words: the trust's app-database nouns patients, consultants, wards, theatres, diagnostic_tests, procedures, medications, outpatient_clinics, cancer_clinics, operating_lists, specialty_queues, clinical_events, clinical_event_resources, appointments, consultant_assignments, ward_stays and specialty_queue_waits. `versions` is the audit log's conventional name.
2. **Populations.** All match. patients 15,481, consultants 30, wards 10, theatres 5, diagnostic_tests 12, procedures 30, medications 10 and the diaries 5 each equal their records__ counts; specialty_queues 11. clinical_events 119,968 (engine__decision), clinical_event_resources 21,342 (the decision bindings), appointments 9,668, consultant_assignments 12,979, ward_stays 2,864 and specialty_queue_waits 52 equal their census tables. versions is 249,068: patient 191,422 (15,481 creates, 175,941 updates), consultant 25,808, appointment 16,765, outpatient_clinic 5,419, ward 5,390, cancer_clinic 2,380 and operating_list 1,884.
3. **Flags.** All explained.
   - `deactivated_at` is 100 % NULL on consultants and on every catalogue, diary, ward and queue: fixed records that are never deactivated.
   - patients.deactivated_at is 99.5 % NULL: 84 patients died in hospital (the stream's 84 deletes), out of 15,481.
   - min_lead_ns and working_window are 100 % NULL on the three diaries: the census carries no value for either on any diary, and source ships the NULL as it is.
   - The eight `state__<pathway>` columns are 57.3–87.8 % NULL: the current state is NULL until that lifecycle starts.
   - clinical_event_resources has 21,342 rows over 18,362 events, because an admission binds several drugs.
   - consultant_assignments has 12,979 holds over 30 consultants, ward_stays 2,864 over 10 wards and specialty_queue_waits 52 over 2 queues, as in the warehouse.
4. **Empty tables.** None.

## nhs / base

Config: curated `docs/examples/nhs/base.yaml`. All gates PASS, with 10 `slice_only` notices.

Moved since 2026-12-16: `origin` and `origin_number` left every table (origin-off, #135); a learner meets neither, so no column says which step of the simulation made a row. Nothing else moved.

1. **Names.** Base mode is kind-shaped by definition, but this config renames every populated kind to source's nouns: engine__decision ships as clinical_events, engine__booking as appointments, engine__queue as specialty_queues. engine__pairing and engine__waiter keep their contract names: they are empty, and the names say which engine surface this world never uses.
2. **Populations.** All match: patients 15,481, clinical_events 119,968, appointments 9,668, specialty_queues 11, and the catalogue and diary counts as in source. Base writes no membership table, so stays, holds and waits are not in this export.
3. **Flags.** All explained.
   - `deactivated_at` is 100 % NULL on everything except patients (84 deaths, 99.5 %): appointments and clinical_events are never deactivated, and neither is any fixed record.
   - rebooked_from_key, rebooked_to, rebooked_to_kind and rebooked_to_key are 100 % NULL on appointments: no booking was rebooked (the dimensional header's census: rebooked_from NULL on every row; every diary's supply_modulations collection is 0 rows).
   - The min_lead_ns, working_window and patients `state__` flags are the same as in source.
4. **Empty tables.** engine__pairing 0 rows (census records__engine__pairing 0: the world declares no match) and engine__waiter 0 rows (census records__engine__waiter 0: no booking demand ever went unmet). Both are allowlisted in `expected-empty.yaml` with these census lines.

## nhs / stream

Config: curated `docs/examples/nhs/stream.yaml`. profile PASS.

1. **Names.** All domain words: nhs.patient, nhs.appointment, nhs.consultant, nhs.ward and nhs.clinical_event, each a source table's word.
2. **Populations.** All match.
   - nhs.patient: c = 15,481, the patients; d = 84, the in-hospital deaths; u = 175,857, which plus the 84 deaths equals versions' 175,941 patient updates (source counts a death as an update).
   - nhs.appointment: c = 9,668 and u = 7,097, 16,765 in all, the status series.
   - nhs.consultant: c = 30 and u = 25,778, 25,808 in all (capacity__allocated).
   - nhs.ward: c = 10 and u = 5,380, 5,390 in all (capacity__allocated: every bed taken or freed is a `u` on occupied_beds).
   - nhs.clinical_event: c = 119,968.
3. **Flags.** None (topics carry no null profile).
4. **Empty topics.** None.

## nhs / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/nhs/corrupt-every-op.yaml`: 6,407 defects declared, coverage `13/13 injected (13 targeted)`. It was exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned references below. There are 23 notices: the clean 20, plus 3 naming the drifted column.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - clinical_events has 119,971 rows over 119,968 distinct id: 3 deleted rows, 3 phantoms and 3 duplicates.
   - clinical_events has 5 columns instead of 6. schema_drift renamed prop__lifecycle to prop__lifecycle__drifted; the `columns`, `rename` and `descriptions` entries for `pathway` each raised a notice, and the column is omitted.
   - clinical_event_resources is identical to clean: the binding of a deleted decision keeps that decision's id, which names no event.
   - versions has 249,230 rows instead of 249,068 (+162). Creates are unchanged. Patient updates rise from 175,941 to 176,172 and appointment updates fall from 7,097 to 7,028; every other type keeps its count.
   - 88 patients, 141 appointments and 1 consultant differ from clean in `updated_at` alone. Every other table is identical.
3. **Where each declared defect shows.**
   - **dangle_reference (3), null_cells (3) and mistype_reference (3)**, all on prop__subject, can be told apart in clinical_events.patient_id: `__dangling__0` on 3 rows, NULL on 3 (0 in clean), and three misspelt ids (`APT_0010191`, `APT_0001235`, `PAT0_004038`) that name no patient.
   - **mispoint_reference (3)** names another real patient, which resolves by design and is invisible in the export.
   - **delete_rows, insert_rows and duplicate_rows (3 each)** show as the row changes above.
   - **schema_drift (1)** shows as the omitted `pathway` column and its 3 notices.
   - **drop_events (1,217)** falls on three properties, patient `state__ed_attendance` and `status` and booking `status`; **freeze_series (2,159)** on patient history; **shift_sim_time collide (2,997)** on patient, consultant, ward, booking and diary history. They show in `versions`. An entry holds everything that changed on one record at one instant, so a dropped or frozen change removes an entry only when it stood alone, and a collided change leaves the entry it shared and makes one of its own: patient updates rise although changes were lost.
4. **Not carried, so the export cannot show them.**
   - mutate_cells typo (3) on prop__lifecycle: the column was renamed away afterwards and is omitted.
   - distort_intervals (181 interval_gap on membership__patient__roles__bound): source ships no roles__bound table.
5. **Coverage.** 11 of the 13 operations reach the export; mutate_cells and distort_intervals do not.
6. **Flags.** clinical_events rows exceed distinct id because of the 3 duplicates. The other flags are the same as in clean source.
7. **Empty tables.** None.

### For a human (nhs)

Counts and names show that every population, interval and flag traces to the census. They cannot show whether the atlas's story is visible in the data. Look for:

- **Seasonal demand.** winter_pressure (November–March) plus worst_winter_shock in arrivals by month in fact_patient_intake and fact_emergency_care.
- **infection_outbreak.** A three-week spring-2024 rise in respiratory arrivals, with fact_hai_status colonisations rising with it.
- **cancer_staffing_shock (2024–25).** The two-week-wait lead time from fact_booking for cancer clinics should lengthen.
- **diagnostics_capacity_decline.** The time from diagnostic_ordered to diagnostic_performed should grow through 2024–25.
- **Elective backlog.** 949 bookings are still confirmed past the horizon, up to 2028-10-31 (the dimensional header).
- **Bed and consultant pressure.** The 52 waits in fact_specialty_queue_wait fall in February to June 2024 and in January, March, October and December 2025 (the header). Check that they line up with the winter peaks and that each ends at its stay's or hold's start, as the overlay says.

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

1. **Names.** Domain words: dim_customer, dim_product, dim_storefront, dim_date, fact_customer_action, fact_product_comparison.
2. **Populations.** dim_customer 11,447 = records__customer. dim_product 199 = records__product. fact_customer_action 123,565 = records__engine__decision. fact_product_comparison 7,882 = the compared_products bindings, two per comparison (3,941 comparisons). dim_storefront 119 = the one storefront host's Type-2 versions (1 create plus 118 status and error_rate changes, the five incidents). dim_date 1,038 = 2022-03-01..2025-01-01.
3. **Flags.** All explained.
   - dim_product.retired_at 94.0 % NULL: 12 of 199 products retired (187 NULL).
   - fact_customer_action.product_id 30.5 % NULL: NULL on visits (31,300), checkouts (2,485) and comparisons (3,941), 37,726 of 123,565; a comparison's two products are in fact_product_comparison (header).
   - dim_storefront: 119 rows over 1 storefront_id, Type 2; the header says to join on time, not on the id.
   - fact_product_comparison: 7,882 rows over 3,941 actions, two products per comparison.
4. **Empty tables.** None. The census's four empty tables are read by no declared table.

## retail / source

Config: curated `docs/examples/retail/source.yaml`. All gates PASS, with 4 `slice_only` notices.

1. **Names.** The shop database's nouns: customers, products, storefront_hosts, customer_actions, customer_action_products, versions.
2. **Populations.** customers 11,447, products 199, storefront_hosts 1, customer_actions 123,565, customer_action_products 93,721 (engine__decision.bindings). versions 13,668 = customer 11,447 creates + 1,891 updates (total_purchases, one per purchasing session), product 199 + 12 (retirements), storefront_host 1 + 118.
3. **Flags.** All explained.
   - products.retired_at 94.0 %: as in dimensional.
   - customer_action_products: 93,721 rows over 89,780 actions: 85,839 single-product actions plus 3,941 comparisons with two products each.
4. **Empty tables.** None.

## retail / base

Config: curated `docs/examples/retail/base.yaml`. All gates PASS, with 2 `slice_only` notices.

Moved since 2026-12-16: `origin` and `origin_number` left every table (origin-off, #135); a learner meets neither, so no column says which step of the simulation made a row. Nothing else moved.

1. **Names.** Kind-shaped by definition, renamed to source's nouns: customers, products, storefront_hosts, customer_actions; engine__pairing keeps its contract name.
2. **Populations.** As in source: 11,447 / 199 / 1 / 123,565.
3. **Flags.** All explained.
   - customers.deactivated_at, customer_actions.deactivated_at and storefront_hosts.deactivated_at 100 % NULL: no customer is deactivated, a decision is never deactivated, and the host stays up.
   - products.retired_at 94.0 %: as in dimensional.
4. **Empty tables.** engine__pairing 0 rows: census records__engine__pairing 0 (the world declares no match), allowlisted in `expected-empty.yaml` with that line.

## retail / stream

Config: curated `docs/examples/retail/stream.yaml`. profile PASS.

1. **Names.** retail.customer, retail.customer_action, retail.product, retail.storefront_host: source's words.
2. **Populations.** customer c = 11,447 and u = 1,891 (as versions); customer_action c = 123,565; product c = 199 and d = 12 (the retirements); storefront_host c = 1 and u = 118 (the incident timeline).
3. **Flags.** None.
4. **Empty topics.** None.

## retail / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/retail/corrupt-every-op.yaml`: 10,190 defects, coverage `13/13 injected (13 targeted)`. Exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned references below. 5 notices: the clean 4, plus one saying the elected key `presentation_id` of engine__decision is no longer one-to-one with record_id (distinct 123,558, NULL 3).

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - customer_actions has 123,568 rows over 123,558 distinct id: 3 deleted, 3 phantoms, 3 duplicates. 3 ids are NULL and 7 ids appear twice (the 3 duplicates, and phantom or scaled ids that coincide with existing ones); the largest id is 494,900, outside the clean 1..123,565.
   - customer_action_products keeps 93,721 rows; its distinct customer_action_id falls from 89,780 to 89,778: one row's is NULL and another's reads 3,360 for 336, an id another action already has, because their actions lost or changed their id. The bindings of the 3 deleted actions keep the deleted id, which names no action.
   - versions has 13,654 rows instead of 13,668: customer updates fall from 1,891 to 1,873 and storefront_host updates rise from 118 to 122. customers is identical to clean.
3. **Where each declared defect shows.**
   - null_cells (3) and mutate_cells scale (3) both target `presentation_id`, the elected key: the NULL ids and the out-of-range ids above.
   - dangle_reference (3) and mistype_reference (3) on prop__subject: customer_actions.customer_id is `__dangling__0` on 3 rows, and `CUS_T000590`, `UCST_010599` and `UCST_008958` on one each; none names a customer. mispoint_reference (3) is invisible by design.
   - delete_rows, insert_rows and duplicate_rows (3 each): the row changes above.
   - drop_events, freeze_series and shift_sim_time on customer history show as the fall in versions' customer updates. Six collided storefront_host changes leave the entries they shared: 4 more updates.
4. **Not carried.** schema_drift (1) renames prop__lifecycle, which source does not ship (shopping_session on every row). distort_intervals (649 interval_gap on membership__customer__roles__bound): source does not ship roles__bound (header).
5. **Coverage.** 11 of the 13 operations reach the export.
6. **Flags.** customer_actions and customer_action_products rows exceed their distinct id, from the defects above. The others are the clean ones.
7. **Empty tables.** None.

### For a human (retail)

Look for the seasonal calendar (weekend lifts, Black Friday and Cyber Monday spikes, the holiday bell, off-season slumps) in customer_actions by day, and for the five storefront incidents: dim_storefront's error_rate versions against begin_checkout and purchase rates in the same windows, and the traffic dip the `_traffic` influences describe.

## ride-sharing / dimensional

Config: curated `docs/examples/ride-sharing/dimensional.yaml`. All gates PASS.

Moved since 2026-12-16: fact_trip lost rider_trip_number, read from `origin_number` (origin-off, #135). A rider's trips are still ordered by requested_at. Nothing else moved.

1. **Names.** Domain words: dim_rider, dim_zone, dim_driver, dim_date, fact_trip, fact_trip_state, fact_match_wait, fact_driver_assignment, fact_driver_busy.
2. **Populations.** dim_rider 12, dim_zone 5, dim_driver 6 equal the census. fact_trip 1,454 = records__trip, each with its rider fk (the trip's own `prop__rider` link). fact_trip_state 6,520 state intervals. fact_match_wait 914 = engine__queue.waiters. fact_driver_assignment 1,454 = driver.capacity__holders. fact_driver_busy 1,083 = driver.capacity__allocated history. dim_date 8 = the 7-day run plus 1.
3. **Flags.** All explained: the interval and hold facts have many rows per driver (6) or trip (1,454). No column passes 30 % NULL.
4. **Empty tables.** None. engine__pairing and trip.roles__output (0 rows each) are read by no declared table.

## ride-sharing / source

Config: curated `docs/examples/ride-sharing/source.yaml`. All gates PASS, with 4 `slice_only` notices (entered__trip and surge_tier).

Moved since 2026-12-16: trips lost rider_trip_number, read from `origin_number` (origin-off, #135). Nothing else moved.

1. **Names.** The ride platform's nouns: trips, riders, zones, drivers, trip_parties, driver_assignments, dispatch_queues, dispatch_queue_waits, versions.
2. **Populations.** trips 1,454, riders 12, zones 5, drivers 6, trip_parties 2,908 (trip.roles__bound: pickup zone and driver per trip), driver_assignments 1,454, dispatch_queues 1, dispatch_queue_waits 914. versions 9,054 = trip 1,454 creates + 6,517 updates (5,066 state and status changes, 1,451 trip ends) + driver 6 + 1,077.
3. **Flags.** All explained.
   - trip_parties.released_at 50.1 % NULL: the pickup zone is never released (1,454) and 3 drivers are still bound to the trips underway, 1,457 of 2,908.
   - dispatch_queue_waits: 914 rows over the one queue. driver_assignments: 1,454 over 6 drivers. trip_parties: 2,908 over 1,454 trips, two roles each.
4. **Empty tables.** None.

## ride-sharing / base

Config: curated `docs/examples/ride-sharing/base.yaml`. All gates PASS, with 2 `slice_only` notices.

Moved since 2026-12-16: `origin` and `origin_number` left every table (origin-off, #135); a learner meets neither, so no column says which step of the simulation made a row. Nothing else moved.

1. **Names.** Kind-shaped, renamed to source's nouns; engine__decision ships as pickup_assignments (its decisions are pickup_assigned) and engine__queue as dispatch_queues. engine__pairing keeps its contract name.
2. **Populations.** trips 1,454, pickup_assignments 1,454, riders 12, zones 5, drivers 6, dispatch_queues 1.
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL on dispatch_queues, drivers, riders, zones and pickup_assignments: no fixed record is deactivated and a decision never is. trips are deactivated when they end (1,451 of 1,454), so theirs is not flagged.
4. **Empty tables.** engine__pairing 0 rows: census 0 (no match declared), allowlisted with that line.

## ride-sharing / stream

Config: curated `docs/examples/ride-sharing/stream.yaml`. profile PASS.

1. **Names.** rides.trip and rides.driver.
2. **Populations.** rides.trip c = 1,454, u = 5,066, d = 1,451 (the ended trips; 3 underway), 7,971 events, the trip audit in versions. rides.driver c = 6, u = 1,077, 1,083 events = fact_driver_busy.
3. **Flags.** None.
4. **Empty topics.** None.

## ride-sharing / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/ride-sharing/corrupt-every-op.yaml`: 285 defects, coverage `13/13 injected (13 targeted)`. Exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:PASS`: no orphaned reference is in a table this config ships. 4 notices, as clean.

Moved since 2026-12-16: trips lost rider_trip_number, as in source (origin-off, #135). No defect count moved.

1. **Names.** As in source.
2. **Populations versus the clean source.** Every state and junction table keeps its row count. versions has 9,118 rows instead of 9,054: trip updates 6,517 → 6,581. trips is identical to clean; trip_parties differs on 3 rows.
3. **Where each declared defect shows.**
   - drop_events and freeze_series on trip history and shift_sim_time on trip and driver history: versions. A trip's `status` and `state__trip` change at one instant and share an entry, so losing one of them seldom removes an entry, and a collided one makes an entry of its own: 64 more updates.
   - distort_intervals (3 interval_gap on membership__trip__roles__bound): the 3 changed trip_parties rows.
4. **Not carried.** The 25 records-level defects (null_cells, mutate_cells, delete/insert/duplicate_rows, dangle, mispoint and mistype_reference, schema_drift) target records__engine__decision, which this config does not ship (the answer key ships it as pickup_assignments).
5. **Coverage.** 4 of the 13 operations reach the export.
6. **Flags.** As in clean source.
7. **Empty tables.** None.

### For a human (ride-sharing)

The atlas's headline is the match wait. Check that fact_match_wait's waits (914 of 1,454 trips, 8 seconds to 97.6 minutes, mean 21.9, per the header) pile up in the hours when fact_driver_busy shows all six drivers busy, and that demand peaks through the day.

## ride-sharing-marketplace / dimensional

Config: curated `docs/examples/ride-sharing-marketplace/dimensional.yaml`. All gates PASS.

1. **Names.** Domain words: dim_rider, dim_driver, dim_zone, dim_date, fact_match, fact_rider_journey, fact_driver_journey, fact_driver_zone, fact_rider_loyalty and the four zone signals fact_zone_demand_pressure, fact_zone_supply_pressure, fact_zone_rider_pull, fact_zone_driver_pull.
2. **Populations.** dim_rider 2,421, dim_driver 2,073 and dim_zone 3 equal the census; the rider dim carries its pickup and dropoff zone links, the driver dim its base zone. fact_match 6,520 = records__engine__pairing. The interval facts equal their history series (header): rider journey 37,123, driver journey 23,934, driver zone 5,777, loyalty 4,978, supply pressure 1,355, demand pressure 675, each pull 472. dim_date 31 = the 30-day run plus 1.
3. **Flags.** All explained.
   - fact_rider_loyalty.exited_at 48.6 % NULL: each rider's current band is open at the horizon, 2,421 of 4,978.
   - fact_driver_zone.exited_at 35.9 % NULL: each driver's last stay is open, 2,073 of 5,777, though only 13 drivers are online at the horizon (header, Traps).
   - The journey, loyalty and zone facts have many intervals per rider, driver or zone.
4. **Empty tables.** None. engine__decision and every membership table (0 rows) are read by no declared table.

## ride-sharing-marketplace / source

Config: curated `docs/examples/ride-sharing-marketplace/source.yaml`. All gates PASS, with 4 `slice_only` notices.

1. **Names.** The app database's nouns: riders, drivers, zones, matches, versions.
2. **Populations.** riders 2,421, drivers 2,073, zones 3, matches 6,520. versions 64,680 = driver 2,073 + 23,921, rider 2,421 + 34,702, zone 3 + 1,560.
3. **Flags.** None.
4. **Empty tables.** None.

## ride-sharing-marketplace / base

Config: curated `docs/examples/ride-sharing-marketplace/base.yaml`. All gates PASS, with 2 `slice_only` notices.

Moved since 2026-12-16: `origin` and `origin_number` left every table (origin-off, #135); a learner meets neither, so no column says which step of the simulation made a row. Nothing else moved.

1. **Names.** Kind-shaped, renamed to source's nouns (engine__pairing ships as matches, zone_market as zones). engine__decision keeps its contract name.
2. **Populations.** riders 2,421, drivers 2,073, zones 3, matches 6,520.
3. **Flags.** All explained.
   - riders.deactivated_at and zones.deactivated_at 100 % NULL: every rider is still active at the horizon, and zones are fixed. 2,060 of 2,073 drivers logged off for good, so drivers' is not flagged.
4. **Empty tables.** engine__decision 0 rows: census 0 (the world makes no decisions; its events are the matches), allowlisted with that line.

## ride-sharing-marketplace / stream

Config: curated `docs/examples/ride-sharing-marketplace/stream.yaml`. profile PASS.

1. **Names.** marketplace.rider, marketplace.driver, marketplace.zone, marketplace.match.
2. **Populations.** rider c = 2,421, u = 20,746, no d (no rider leaves). driver c = 2,073, u = 12,289, d = 2,060 (logged off for good). match c = 6,520, d = 6,519 (one still held at the tape's end). zone c = 3, u = 1,560. All as the header's census.
3. **Flags.** None.
4. **Empty topics.** None.

## ride-sharing-marketplace / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/ride-sharing-marketplace/corrupt-every-op.yaml`: 2,584 defects, coverage `12/13 injected (12 targeted)`; distort_intervals found no target, because every membership table is 0 rows. Exported with the curated source config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned riders below. 4 notices, as clean.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - matches has 6,523 rows over 6,520 distinct match_id: 3 deleted, 3 phantoms, 3 duplicates. 15 clean rows are gone and 18 rows are new.
   - versions has 65,288 rows instead of 64,680: driver updates 23,921 → 24,042, rider 34,702 → 35,171, zone 1,560 → 1,578. 35 riders differ from clean in `updated_at` alone.
3. **Where each declared defect shows.**
   - dangle_reference (3), null_cells (3) and mistype_reference (3) on prop__requester: matches.rider_id is -1 on 3 rows, NULL on 3, and 6,106, 20,111 and 23,333 on one each; none of the four numbers is a rider. mispoint_reference (3) is invisible by design.
   - delete_rows, insert_rows and duplicate_rows (3 each): the row changes above.
   - drop_events and freeze_series on rider and driver history and shift_sim_time on rider, driver and zone history: versions. Most changes share their instant's entry with others, so a lost one seldom removes an entry and a collided one makes its own: the updates rise.
4. **Not carried.** schema_drift and mutate_cells typo target prop__match_type, which source does not ship (`ride_match` on every match).
5. **Coverage.** 10 of the 12 injected operations reach the export.
6. **Flags.** matches' rows exceed distinct match_id by the duplicates.
7. **Empty tables.** None.

### For a human (ride-sharing-marketplace)

Look for weekend_evening_demand (Friday and Saturday evenings) and the concert_letout_shock on the opening Friday night in fact_match and fact_rider_journey, for the surge loop (fact_zone_demand_pressure rising, then fact_zone_rider_pull damping and fact_zone_driver_pull lifting signups and log-ons by zone), and for loyalty-driven churn in fact_rider_loyalty. In fact_driver_zone, check that trips drain drivers into Downtown (3,440.7 driver-hours there against 2,664.3 for the drivers based there) and out of Riverside (1,699.4 against 2,099.6).

## saas-billing / dimensional

Config: curated `docs/examples/saas-billing/dimensional.yaml`. All gates PASS.

Moved since 2026-12-16: dim_user lost seat_number, read from `origin_number` (origin-off, #135). A seat's company and its creation time stay. Nothing else moved.

1. **Names.** The billing track's twelve complex_queries names (dim_company, dim_account, dim_account_terms, dim_plan_terms, dim_sku, dim_rate_tier, dim_promotion, dim_user, dim_user_status, fact_credit, fact_usage_event, fact_lifecycle_interval), plus custom_tier, fact_seat_lifecycle_interval, fact_account_engagement and dim_date: 16 tables, the config's set. The header explains each: dim_account, dim_account_terms and fact_account_engagement read the company record, the one commercial entity, and account_id carries its CMP- id.
2. **Populations.** dim_account 533 = records__company. dim_company 1,350 = company.status history. dim_account_terms 3,089 = the company's term versions. dim_user 10,132 = records__user; dim_user_status 24,043 = user.status history. fact_credit 370 = records__credit. dim_plan_terms 3, dim_promotion 5, dim_rate_tier 10 and dim_sku 7 equal their kinds. fact_usage_event 425,794 = records__engine__decision. fact_lifecycle_interval 7,085, fact_seat_lifecycle_interval 879,411 (= the stream's `user` events) and fact_account_engagement 10,245 equal their series. custom_tier 28 = the supplement CSV. dim_date 2,222 = 2025-12-01..2031-12-31.
3. **No two tables are one-to-one copies.** The 16 tables have 16 distinct row counts. The three that read the company differ in grain: dim_account 533 (one row per company), dim_account_terms 3,089 (term versions) and dim_company 1,350 (status versions), with disjoint attribute columns.
4. **Flags.** All explained.
   - dim_company.valid_to 39.5 % and dim_user_status.valid_to 42.1 % (and their date keys): the open current version, 533 / 1,350 and 10,132 / 24,043.
   - dim_account_terms.allowance_override 87.2 %: absent until an enterprise renewal sets it (atlas, header).
   - dim_rate_tier.to_units 40 %: the open-ended top band of each ladder (4 of 10). effective_to 90 %: 9 bands never repriced, 1 deactivated (the stream's rate_tier d = 1).
   - dim_sku.flat_fee 71.4 %: the 5 metered SKUs; only the 2 flat add-ons carry a fee.
   - custom_tier.pct_of_list 89.3 % and effective_to 71.4 %: the author's supplement cells; forge makes no claim about them.
   - Rows greater than distinct first column: the version tables, the interval facts, the engagement series, and custom_tier (28 rows over 4 companies, several ladder rows each).
5. **Empty tables.** None. The census's three empty tables (records__engine__pairing and both roles__output) are read by no declared table.

## saas-billing / source

Unedited `init` proposal (`docs/qa/merge-gate/configs/saas-billing/source.yaml`). All gates PASS, with 4 `slice_only` notices.

1. **Names.** Kind-shaped, as `init` proposes: company, credit, decision, pairing, plan_terms, promotion, rate_tier, sku, user, versions. The world's type names are already billing words; `decision` and `pairing` are the engine kinds' names with the `engine__` prefix dropped. An author would rename `decision` (usage events, say).
2. **Populations.** Every state table equals its census kind (533 / 370 / 425,794 / 0 / 3 / 5 / 10 / 7 / 10,132). versions 896,208 = company 533 creates + 16,264 updates, user 10,132 + 869,279: the proposal audits the two types with tracked columns; neither engine kind has a tracked property, so both stay commented alternatives in `versions` (lifecycle-only). The junctions stay commented stubs until an author names them (Decision 9).
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL on company, credit, decision, plan_terms, sku and user: none of those records is ever deactivated. A cancelled company or an offboarded seat is a lifecycle state, not a deactivation; a decision is archival and never rewritten.
   - rate_tier.deactivated_at 90 %: the 1 repriced band. rate_tier.to_units 40 %: the open top bands. sku.flat_fee 71.4 %: the metered SKUs.
   - company.allowance_override 87.1 %: the current state; most companies never had an enterprise review set it.
4. **Empty tables.** pairing 0 rows: census records__engine__pairing 0 (the world declares no match); the proposal carries the comment `engine__pairing has no rows in this emit` above it. `expected-empty.yaml` allowlists it under `source:` with that census line.

## saas-billing / base

Bare `mode: base` config (`docs/qa/merge-gate/configs/saas-billing/base.yaml`). All gates PASS, with 2 `slice_only` notices.

Moved since 2026-12-16: `origin` and `origin_number` left every table (origin-off, #135); a learner meets neither, so no column says which step of the simulation made a row. Nothing else moved.

1. **Names.** Kind-shaped by definition: company, credit, engine__decision, engine__pairing, plan_terms, promotion, rate_tier, sku, user. A bare config renames nothing.
2. **Populations.** Every table equals its census kind, engine__decision 425,794 included.
3. **Flags.** All explained.
   - `deactivated_at` 100 % NULL: as in source, plus engine__decision, whose decisions are never deactivated. promotion's is not flagged: all 5 campaigns end.
   - prop__allowance_override 87.1 %, prop__to_units 40 % and prop__flat_fee 71.4 %: as under source.
4. **Empty tables.** engine__pairing 0 rows: census records__engine__pairing 0 (the world declares no match). The bare config ships every kind, and `docs/examples/saas-billing/expected-empty.yaml` allowlists it under `base:` with that census line.

## saas-billing / stream

Unedited `init` proposal (`docs/qa/merge-gate/configs/saas-billing/stream.yaml`). profile PASS.

1. **Names.** Kind-shaped topic names: the seven world types plus engine__decision. An author would rename engine__decision (usage events, say).
2. **Populations.** Creates equal the census on every topic: company 533, credit 370, engine__decision 425,794, plan_terms 3, promotion 5, rate_tier 10, sku 7, user 10,132. company u = 16,264 and user u = 869,279, as in versions; user's 879,411 events equal fact_seat_lifecycle_interval. promotion d = 5 (every campaign ends), rate_tier d = 1 (the repriced band). credit, plan_terms and sku are creates only.
3. **Flags.** None.
4. **Empty topics.** None. The proposal leaves engine__pairing, which has no rows, commented.

## saas-billing / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/saas-billing/corrupt-every-op.yaml`: 21,044 defects, coverage `13/13 injected (13 targeted)`. Exported with the source row's `init` config. trace, zero, determinism and profile PASS; scd2 reads `info:PASS(none-declared)` and refs `info:FAIL`, the orphaned subjects below. 4 notices, as clean.

1. **Names.** As in source, except that decision's lifecycle column arrives as `lifecycle__drifted`: the unedited proposal names no column list, so the drifted column passes through under its new name.
2. **Populations versus the clean source.** decision has 425,797 rows over 425,794 distinct id (425,794 − 3 deleted + 3 phantoms + 3 duplicates). Against clean, 15 decision rows are gone or changed and 18 are new or changed, all accounted for below; every other decision row is identical. 126 users and 9 companies differ from clean in `updated_at` alone; credit, plan_terms, promotion, rate_tier, sku and pairing are identical. versions has 887,838 rows instead of 896,208: company updates 16,264 → 16,192, user 869,279 → 860,981.
3. **Where each declared defect shows.**
   - delete_rows (3): ids 125,385, 210,963 and 285,028 are absent. insert_rows (3): phantom ids 425,794–425,796. duplicate_rows (3): ids 136,758, 213,811 and 402,134 appear twice.
   - dangle_reference (3), null_cells (3) and mistype_reference (3) on prop__subject: decision.subject is -1 on 3 rows, NULL on 3, and 21,255, 44,300 and 45,300 on one each (2,125, 4,430 and 4,530 in clean); none of the four numbers is a user.
   - mispoint_reference (3) on prop__subject: subject names another real user (2,061 → 6,525, 1,297 → 1,157, 6,334 → 6,917).
   - schema_drift (1): the renamed column. mutate_cells typo (3) shows in it as `user_lfiecycle`, `user_lifceycle` and `user_ilfecycle`.
   - drop_events, freeze_series and shift_sim_time on company and user history (most on `state__user_lifecycle`: 8,812 drops and 8,535 collisions) show as the fall in versions' updates and in the changed `updated_at` cells.
4. **Not carried.** distort_intervals (2,789 interval_gap on membership__user__roles__bound): the collection junctions stay commented stubs (Decision 9).
5. **Coverage.** 12 of the 13 operations reach the export.
6. **Flags.** The source entry's, plus decision's rows exceeding distinct id by the 3 duplicates.
7. **Empty tables.** pairing 0 rows, allowlisted as in source.

### For a human (saas-billing)

Look for invite_only_launch (near-empty early accounts), the spring_push fortnight each March in fact_usage_event, the fall_buying_season signup surge each September in dim_account, and engagement_refresh's daily score in fact_account_engagement falling as seats offboard before cancellation. The billing exercises in the overlay are the real test: none of their outcomes is stored.

## security-logs / dimensional

Config: curated `docs/examples/security-logs/dimensional.yaml` (the labeled tier). All gates PASS.

Moved since 2026-12-16: dim_host lost provisioning, read from `origin` (origin-off, #135). A host of the generated fleet still has its row in dim_fleet_host. Nothing else moved.

1. **Names.** SIEM words: dim_host, dim_fleet_host, dim_account, dim_server, dim_firewall_rule, dim_date, fact_security_event and one fact_host_<lifecycle> journey per lifecycle (dispatch, the session_ and weekend_ lifecycles, and the three approach_ walks). The labeled tier keeps the approach names by design (header).
2. **Populations.** dim_host 121 (117 internal, 4 external), dim_fleet_host 104 (the generated fleet), dim_account 117, dim_firewall_rule 9, dim_server 48 versions over 42 servers. fact_security_event 438,499 = records__engine__decision. dim_date 120 = the declared 2026-01-01..2026-04-30 (see the header gap in Findings).
3. **Flags.** All explained.
   - fact_security_event's sparse fks: dst_server_id 74.6 % NULL (set on the 111,565 connection rows), rule_id 76.5 % (set on 103,249 of the 111,565 firewall rows; 8,316 matched no rule), account_id 74.7 % (set on the 111,125 auth rows). The header calls this the SIEM shape.
   - dim_server.valid_to 87.5 %: 42 open versions of 48; mail01..03 move port and back.
   - fact_host_dispatch.left_at 50.0 %: 242 intervals over 121 hosts, one open per host at the horizon (121 of 242).
   - fact_host_approach_business_hours.state and left_at 79.1 %: one pre-start interval (state NULL) and one open interval per host, the same row on a host that never runs the walk (121 of 153).
   - The journey facts have many intervals per host (121).
4. **Empty tables.** None. engine__pairing (0) is not declared.

## security-logs / source

Config: curated `docs/examples/security-logs/source.yaml` (the unlabeled tier). All gates PASS, label PASS, with 44 `slice_only` notices (the eleven lifecycles' `entered__` columns on both host tables and in two host audit sources).

Moved since 2026-12-16: fleet_hosts lost fleet_number, read from `origin_number` (origin-off, #135). Nothing else moved.

1. **Names.** A SIEM's backing store: managed_hosts, fleet_hosts, accounts, servers, firewall_rules, security_events, event_entities, versions. No name carries a label.
2. **Populations.** managed_hosts 17 + fleet_hosts 104 = 121 hosts; accounts 117, servers 42, firewall_rules 9, security_events 438,499, event_entities 325,939 (the decision bindings, at most one per event). security_events carries `details`, the event's JSON payload reduced to `bytes_transferred`, which the 98,290 session_opened events have; the other 340,209 rows read `{}` (header). versions 172 = 121 host creates + 42 server creates + 6 port changes + 3 decommissions.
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
   - dangle_reference (3), null_cells (3) and mistype_reference (3) on prop__subject: security_events.subject_id is -1 on 3 rows, NULL on 3, and 141, 150 and 1,144 on one each; none of the four numbers is a host. mispoint_reference (3) is invisible by design.
   - delete_rows, insert_rows and duplicate_rows (3 each): the row changes above.
   - shift_sim_time: one of its collisions is on server `port`, the moved return above.
4. **Not carried.** schema_drift and mutate_cells typo target prop__lifecycle, which the unlabeled tier drops. drop_events, freeze_series and every other collision fall on host lifecycle and generator properties the audit does not carry. distort_intervals (3,251 interval_gap on membership__host__roles__bound): not exported.
5. **Coverage.** 8 of the 13 operations reach the export.
6. **Flags.** security_events rows exceed distinct id by the 3 duplicates.
7. **Empty tables.** None.

### For a human (security-logs)

The atlas puts the attack signal in a shift in per-host reach and denies after a 30-day clean baseline, not in any labeled event. Look for the four external hosts' destination breadth and deny rate rising after day 30, for segment_reach and subnet_spread widening neighbours' reach, and for the credential_service_wobble (a day of auth_rejected) and mail_maintenance (refused connections while mail01..03 sit on port 9999) as the benign look-alikes.

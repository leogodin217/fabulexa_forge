# Merge-gate domain reading

Every export and stream profile in `profiles/`, read against its world's `ATLAS.md`
(the emit's own description of its world), the sidecar's row census
(`base.json` `row_census`), the config's header comment and the world's
`expected-empty.yaml`. The profiles come from the real run on the seven named worlds
at composite 5f64ab82 recorded in `matrix.md`.

Each entry states four things:

- **Names:** are the table and topic names the world's domain words? Base mode is
  kind-shaped by definition. An unedited `init` proposal may be kind-shaped too, and
  that is what an author starts from.
- **Populations:** do the row counts match the populations the atlas and census name?
- **Flags:** is every flagged column explained? The profiler flags 100 %-NULL
  columns, columns over 30 % NULL, and dimensions with more rows than distinct keys.
- **Empty tables and topics:** is each one a census fact?

`corrupted-source` entries read the every-operation corrupt bundle's declared defects
(`defects.json`) against the source export of that bundle.

How to read two kinds of gate cell:

- **`PASS(none-declared)`.** The scd2 and refs gates check only what a dimensional
  config declares (`scd: type2` tables, `fk:` columns). On source and base rows they
  therefore pass with nothing to check, and the matrix says so. Whether a declared
  defect reached the export is answered in the entries below, from the data. A
  dangling reference reaches a source export as a NULL id, because the key election
  renders it that way (`docs/architecture/key-election.md`).
- **`coverage: I/12 injected (T targeted)`.** On `corrupt-every-op`, I counts the
  operations that declared at least one defect. When an operation injects nothing,
  the row names it.

## Findings across the worlds, and their handling

- **Fixed before this report:**
  - **security-logs' unlabeled source tier** had carried session lifecycles and the
    generator's destination intent in its `versions` audit. Its audit carries only
    host name, IP, zone and subnet, plus server changes. `labels.yaml` carries the
    lifecycle and intent tokens, and the datasets-v11 asset is the fixed one.
  - **The every-operation generator** had targeted columns and memberships where
    operations could not land. Among the targets forge's validator accepts, it
    prefers one where the operation can land.
  - **saas-billing's bare base export** ships the empty `engine__pairing` table
    (census 0). It is allowlisted, with the reason quoting the census.
  - **security-logs' unlabeled hunt readme and manifest** had embedded the emit's
    scenario description ("four external hosts walk an approach FSM toward
    intrusion") and type glosses naming the external approach hosts. The hunt
    overlay's `## scenario` slot replaces the description with neutral text, the
    two host events sources carry neutral `description:` glosses, and
    `label_free.py --readme --manifest` checks the prose against `labels.yaml`'s
    `prose_tokens:` (PASS on this row's export). The labeled tier keeps the full
    scenario text.
- **Curation, recorded:**
  - **security-logs' `zone`/`subnet = 'external'`** selects exactly the 2,687
    intrusion events. `labels.yaml` keeps `external` on purpose, as what a SIEM sees.
  - **ride-sharing's and saas-billing's `corrupted-source`** run an unedited `init`
    source proposal that leaves the decision table out. Only 4 and 3 of the 12
    operations reach those exports.
- **Matrix design, recorded:** the scd2 and refs gates cannot tell a checked PASS from
  a vacuous one. The matrix's cell text says which, and the gates themselves are a
  vault finding.

## What remains for a human

Counts, names and gates show that every population, interval and flag traces to
the census and the configs. They cannot show whether the distributions tell each
world's story: the seasonal surges, shocks, saturation and incidents its atlas names.
Each world's "For a human" section below lists the specific lessons to look for. One atlas lesson is absent
from its emit, and a teacher should know before promising it: in nhs no patient ever
waited for a consultant (`engine__waiter` 0), so the consultant-queue lesson cannot be
taught from this emit.

## nhs / dimensional

Config: curated `docs/examples/nhs/dimensional.yaml`. Gates: scd2, refs, trace, zero, determinism and profile all PASS.

1. **Names.** All domain words. There are eleven dims: patient, consultant, ward, theatre, diagnostic_test, procedure, medication, the three clinic diaries and date. The facts are named for NHS care processes: emergency_care, admitted_care, outpatient, diagnostics, cancer_pathway, surgical_pathway, post_discharge, fft, ward_stay, booking, consultant_allocation/caseload, and one `fact_<lifecycle>_state` per patient pathway. The header's name table keeps 29 legacy warehouse names and renames 2.
2. **Populations.** All counts match the census. dim_patient has 54,741 Type-2 versions over 15,313 distinct patient_id, and records__patient is 15,313. Consultant 30, ward 10, theatre 5, diagnostic 12, procedure 30 and medication 10 each equal their records__ count, and each clinic diary has 5. The care facts sum to engine__decision (118,764) split by decision type. fact_booking is 9,554, matching records__engine__booking. fact_consultant_allocation is 12,865, matching membership__consultant__capacity__holders. Each state fact equals its history series in the census: for example state__ed_attendance is 58,043 and state__cancer_pathway is 32,597. fact_hai_status is 19,694, fact_patient_status 45,883 and fact_consultant_caseload 25,661, each equal to its series. dim_date has 1,096 rows, which is 1,095 days to the horizon plus 1.
3. **Flags.** All explained.
   - fact_booking has three per-diary fks. Each row fills exactly one of them. The NULL rates are the complements of the booking split 5,359 / 2,337 / 1,858: outpatient_clinic_id 43.9 %, cancer_clinic_id 75.5 %, operating_list_id 80.6 %.
   - `fact_*_state.state` and `left_at` are NULL on exactly 15,313 rows in every pathway table. That is one pre-start interval per patient (state NULL until the lifecycle first starts, as the header states) and one open interval per patient (left_at NULL at the horizon). Example: cancer 32,597 − 17,284 with a state = 15,313, which is 47.0 %. fact_patient_intake_state has state 0 % NULL, because intake starts at arrival. Its left_at is 44.2 %, which is 15,313 / 34,616 open intervals.
   - The open-interval end explains the other two: fact_hai_status.exited_at is 77.8 % NULL (15,313 / 19,694), and fact_patient_status.exited_at is 33.4 % NULL (15,313 / 45,883).
   - Rows greater than the distinct first column:
     - dim_patient: Type 2.
     - The state, hai and status facts: long-form intervals, keyed by patient_id.
     - fact_consultant_allocation and fact_consultant_caseload: many holds or intervals per consultant (30).
     - fact_medication_administration: 5,790 rows over 2,837 event_id. The 2,837 equals the admissions (spell_ward 2,837), with several drugs per admission.
     - fact_fft_response: 2,192 rows over 1,858 patients, because patients are surveyed more than once (2,315 invitations).
4. **Empty tables.** None. The census has ten empty tables, and none of them is read.

## nhs / source

Config: curated `docs/examples/nhs/source.yaml`. All gates PASS, with 20 notices, all of them slice_only omissions.

1. **Names.** All domain words. The trust's app-database nouns are: patients, consultants, wards, theatres, diagnostic_tests, procedures, medications, outpatient_clinics, cancer_clinics, operating_lists, clinical_events, clinical_event_resources, appointments and consultant_assignments. `versions` is the audit log's conventional name.
2. **Populations.** All match. patients 15,313, consultants 30, wards 10, theatres 5, diagnostic_tests 12, procedures 30, medications 10 and the diaries 5 each equal their records__ counts. clinical_events is 118,764 (engine__decision). clinical_event_resources is 23,974 (decision bindings). appointments is 9,554 and consultant_assignments 12,865. versions is 241,224, which is the sum of the audited series: patient 189,420, consultant 25,661, the three diaries 5,364 + 2,342 + 1,863, and appointment status 16,574.
3. **Flags.** All explained.
   - `deactivated_at` is 100 % NULL on every catalogue and diary: these are fixed records that are never deactivated.
   - patients.deactivated_at is 99.5 % NULL: 80 patients died in hospital, out of 15,313.
   - min_lead_ns and working_window are 100 % NULL on the three diaries. The header explains: these are 24/7 diaries with no minimum lead, and the NULLs are faithful, not filled.
   - The eight `state__<pathway>` columns are 57.2–87.9 % NULL. The current state is NULL until the lifecycle starts. The rates agree with the warehouse: state__inpatient_spell is 87.0 % NULL, so 1,991 patients were ever admitted, against 2,837 admissions.
   - clinical_event_resources has 23,974 rows over 21,021 events, because an event can have several bindings (drugs).
   - consultant_assignments has 12,865 holds over 30 consultants.
4. **Empty tables.** None.

## nhs / base

Config: curated `docs/examples/nhs/base.yaml`. All gates PASS, with 10 slice_only notices.

1. **Names.** Base mode is kind-shaped by definition, but this config renames every populated kind to source's nouns. engine__queue ships as specialty_queues. engine__pairing and engine__waiter keep their contract names on purpose: they are empty, and the names say which engine surface this world never uses.
2. **Populations.** All match: patients 15,313, clinical_events 118,764, appointments 9,554, specialty_queues 6 (records__engine__queue), and the catalogue and diary counts as in source.
3. **Flags.** All explained.
   - `deactivated_at` is 100 % NULL on everything except patients (80 deaths, so 99.5 %).
   - `origin_number` is 100 % NULL on the catalogues, the diaries and specialty_queues. The contract makes it NULL for a listed row or a record the engine declared by name.
   - Four appointments columns are 100 % NULL: rebooked_from_key, rebooked_to, rebooked_to_kind and rebooked_to_key. The header's census says rebooked_from / rebooked_to are NULL on every row because no diary cut its supply.
   - The min_lead_ns and working_window flags are the same as in source.
   - The patients state__ flags are the same as in source.
4. **Empty tables.** engine__pairing has 0 rows (census records__engine__pairing 0) and engine__waiter has 0 rows (census records__engine__waiter 0). Both are allowlisted in `expected-empty.yaml` with these census lines.

## nhs / stream

Config: curated `docs/examples/nhs/stream.yaml`. profile PASS.

1. **Names.** All domain words: nhs.patient, nhs.appointment, nhs.consultant and nhs.clinical_event, each matching a source table's word.
2. **Populations.** All match.
   - nhs.patient: c = 15,313, the patients. d = 80, the in-hospital deaths. u = 174,027, which plus the 80 deaths equals versions' 174,107 patient updates, because source counts a death as an update.
   - nhs.appointment: c = 9,554 and u = 7,020. That sums to 16,574, the status series.
   - nhs.consultant: c = 30 and u = 25,631. That sums to 25,661 (capacity__allocated).
   - nhs.clinical_event: c = 118,764.
3. **Flags.** None (topics carry no null profile).
4. **Empty topics.** None.

## nhs / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/nhs/corrupt-every-op.yaml`. It declares 12,926 defects, and the matrix's coverage note reads `12/12 injected (12 targeted)`. It was exported with the curated source config. trace, zero, determinism and profile PASS. scd2 and refs read `info:PASS(none-declared)`: those gates check only the `scd: type2` tables and `fk:` columns a dimensional config declares, and a source config declares neither, so on this row they check nothing. The defects are read against the export directly. There are 23 notices: the clean 20, plus 3 for the drifted column.

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - clinical_events has 118,767 rows over 118,764 distinct id (clean 118,764). That is 3 deleted rows (ids 39654, 94749, 116079), 3 phantoms (ids 118764–118766, past the clean maximum 118763) and 3 duplicates (ids 20132, 45737, 71097 twice each).
   - clinical_events has 5 columns instead of 6. schema_drift renamed prop__lifecycle to prop__lifecycle__drifted. The `columns`, `rename` and `descriptions` entries for `pathway` each raised a notice naming the corruption, and the column is omitted.
   - clinical_event_resources is unchanged at 23,974. No deleted, duplicated or phantom event carries a binding in the export.
   - versions has 236,679 rows instead of 241,224 (−4,545). Creates are unchanged. Updates fall as follows: patient 174,107 → 170,946, consultant 25,631 → 24,642, appointment 7,020 → 6,811, and the diaries 5,359 → 5,254, 2,337 → 2,288 and 1,858 → 1,826.
   - Every other table keeps its row count. 130 patients and 209 appointments differ from clean only in `updated_at`, which is earlier because their last audited change was dropped or frozen.
3. **Where each declared defect shows.**
   - **dangle_reference (3) and null_cells (3)**, both on prop__subject, show as clinical_events.patient_id NULL on 6 rows (8021, 10413, 17596, 21262, 32939, 65383). The table has no subject-type column, so the export cannot tell a dangle from a nulled cell. A dangled sentinel renders NULL under key election (key-election.md, "Dangled sentinel → NULL"), so there is no non-NULL orphan to find.
   - **mispoint_reference (3)** shows on rows 8624, 60038 and 117905. Each now names another real patient, which resolves by design.
   - **delete_rows, insert_rows and duplicate_rows (3 each)** show as the row changes above.
   - **schema_drift (1)** shows as the omitted `pathway` column and its 3 notices.
   - **drop_events (7,437), freeze_series (2,473) and shift_sim_time collide (2,835)** show in `versions` in three ways.
     - A dropped genesis row removes a key from its create entry. 3,217 keys are gone: 3,117 from patient creates across 20 properties, and `status` from 100 appointment creates.
     - A dropped or frozen change removes its update. The fall can exceed the defect count. For example, consultants lose 989 updates for 276 drops and 248 collisions, because a dropped change often leaves the next one rewriting the value already held, which the log omits. The corrupted history has 477 such rows on `capacity__allocated`.
     - A collided change moves onto its predecessor's instant, and the log folds the two into one entry. A collision therefore reads as a missing intermediate update, never as two entries at one instant: (item, instant) pairs with more than one entry stay at 81, as in clean, and occurred_at stays monotonic.
4. **Not carried, so the export cannot show them.**
   - mutate_cells typo (3) on prop__lifecycle. The column was renamed away afterwards and is omitted.
   - distort_intervals (159 interval_gap on membership__patient__roles__bound). Source ships no roles__bound table.
   - History defects on `fft_invited` (154 drops, 2 collisions). The audit ignores that property.
5. **Coverage.** 10 of the 12 operations reach the export. The two that do not are mutate_cells and distort_intervals.
6. **Flags.** clinical_events rows exceed distinct id because of the 3 duplicates. The other flags are the same as in clean source.
7. **Empty tables.** None.

### Findings (nhs)

- None. On corrupted-source, every declared defect that the export carries is visible in the export (above). The scd2 and refs cells check nothing on a source row, and the matrix says so: `PASS(none-declared)`.

### For a human (nhs)

Counts and names show that every population, interval and flag traces to the census. They cannot show whether the atlas's story is visible in the data. A human should look for each of these lessons:

- **Seasonal demand.** winter_pressure (November–March) plus worst_winter_shock should show in arrivals by month in fact_patient_intake and fact_emergency_care. Weekend_reduction and monday_surge should show by weekday.
- **infection_outbreak.** A three-week spring-2024 rise in respiratory arrivals, with hai_transmission raising fact_hai_status colonisations within condition cohorts.
- **cancer_staffing_shock (2024–25).** The two-week-wait lead time from fact_booking for cancer_clinic should lengthen.
- **diagnostics_capacity_decline.** The time from diagnostic_ordered to diagnostic_performed should grow through 2024–25, which is the DM01 lesson.
- **Elective backlog.** 897 bookings are still confirmed past the horizon, up to 2028-10-17. Check that this backlog reads plausibly.
- **Consultant saturation.** The atlas says a saturated specialty queues patients by clinical priority. The census shows that no patient ever waited (engine__waiter 0, queue waiters 0). The consultant-queue lesson is absent from this emit, and only caseload against case_capacity shows load. That is a world fact a teacher should know before promising it.

## retail / dimensional

Config: curated `docs/examples/retail/dimensional.yaml`. All gates PASS, with 0 notices.

1. **Names.** All domain words: dim_customer, dim_product, dim_storefront, dim_date, fact_customer_action and fact_product_comparison.
2. **Populations.** All match. dim_customer is 11,400 (records__customer). dim_product is 199 (records__product). dim_storefront has 119 rows: the 119 status/error_rate versions of the one host (records__infrastructure 1, status series 119). fact_customer_action is 122,886 (records__engine__decision). fact_product_comparison is 7,848, the compared_products bindings, which is 2 × 3,924 comparisons. dim_date has 1,038 rows, which is 1,037 days plus 1.
3. **Flags.** All explained.
   - dim_product.retired_at is 94.0 % NULL. 12 of 199 products are retired (11 gaming, 1 smartphone).
   - fact_customer_action.product_id is 30.5 % NULL. By the header, product_id is NULL on visits (31,148), begin_checkout (2,461) and comparisons (3,924). That totals 37,533 / 122,886 = 30.5 %.
   - dim_storefront has 119 rows over 1 storefront_id, because it is Type 2 (the incident timeline).
   - fact_product_comparison has 7,848 rows over 3,924 action_id: two picks per comparison.
4. **Empty tables.** None. The four empty tables in the census are not read.

## retail / source

Config: curated `docs/examples/retail/source.yaml`. All gates PASS, with 4 slice_only notices.

1. **Names.** All domain words: customers, products, storefront_hosts, customer_actions, customer_action_products and versions.
2. **Populations.** All match. customers 11,400, products 199, storefront_hosts 1 and customer_actions 122,886 equal their records__ counts. customer_action_products is 93,201, which is membership__engine__decision__bindings. versions is 13,596: customer 13,266 + product 211 + storefront_host 119.
3. **Flags.** All explained.
   - products.retired_at is 94.0 % NULL (12 retired).
   - customer_action_products has 93,201 rows over 89,277 actions. That equals 93,201 − 3,924 second comparison picks: one binding per view, cart add and purchase line, two per comparison.
4. **Empty tables.** None.

## retail / base

Config: curated `docs/examples/retail/base.yaml`. All gates PASS, with 2 slice_only notices.

1. **Names.** Base mode is kind-shaped by definition. This config renames every populated kind to source's nouns: customers, products, storefront_hosts and customer_actions. engine__pairing keeps its contract name because it is empty.
2. **Populations.** All match: 11,400, 199, 1 and 122,886.
3. **Flags.** All explained.
   - deactivated_at is 100 % NULL on customers ("all active" in the census), customer_actions (never deactivated) and storefront_hosts (the host is never decommissioned; its status is healthy at the horizon).
   - storefront_hosts.origin_number is 100 % NULL because it is a listed row, which the contract makes NULL.
   - products.retired_at is 94.0 % NULL (12 retired).
4. **Empty tables.** engine__pairing has 0 rows (census records__engine__pairing 0). It is allowlisted in `expected-empty.yaml` with that census line.

## retail / stream

Config: curated `docs/examples/retail/stream.yaml`. profile PASS.

1. **Names.** All domain words: retail.customer, retail.customer_action, retail.product and retail.storefront_host.
2. **Populations.** All match.
   - retail.customer: c = 11,400 and u = 1,866, the total_purchases increments. That sums to 13,266, the series.
   - retail.customer_action: c = 122,886.
   - retail.product: c = 199 and d = 12, the retirements.
   - retail.storefront_host: c = 1 and u = 118, which sums to the 119 status changes.
3. **Flags.** None.
4. **Empty topics.** None.

## retail / corrupted-source

The bundle was built by `docs/qa/merge-gate/configs/retail/corrupt-every-op.yaml`. It declares 15,469 defects, and the matrix's coverage note reads `12/12 injected (12 targeted)`. It was exported with the curated source config. trace, zero, determinism and profile PASS. scd2 and refs read `info:PASS(none-declared)`: those gates check only what a dimensional config declares (`scd: type2`, `fk:`), so on this source row they check nothing. The defects are read against the export directly. There are 5 notices: the clean 4, plus one saying that engine__decision's elected presentation_id is not one-to-one (122,886 rows, 122,880 distinct, 3 NULL).

1. **Names.** As in source.
2. **Populations versus the clean source.**
   - customer_actions has 122,889 rows over 122,880 distinct id (clean 122,886 over 122,886). That breaks down as follows:
     - 3 rows are deleted (8560, 35465, 75808).
     - 3 duplicates and 3 phantoms leave 6 ids appearing twice.
     - 3 ids are NULL.
   - customer_action_products still has 93,201 rows, but over 89,272 distinct customer_action_id (clean 89,277).
   - versions has 13,537 rows instead of 13,596 (−59). Every change is in customer updates (1,866 → 1,807). Product and storefront updates and every create count are unchanged.
   - customers, products and storefront_hosts are identical to clean.
3. **Where each declared defect shows.**
   - **null_cells (3) on presentation_id.** customer_actions.id is NULL on 3 rows (clean ids 28903, 33439, 37778).
   - **mutate_cells `scale` ×10 (3) on presentation_id.** The ids 47334, 47922 and 59273 become 473340, 479220 and 592730.
   - **The junction.** customer_action_products follows the key: 5 bindings have customer_action_id NULL (those of the 3 nulled actions and of deleted 8560 and 35465), and 3 carry the scaled ids. That is the 5 lost distinct ids.
   - **dangle_reference (3).** customer_id is NULL on 3 actions (31751, 76553, 101004). The dangled sentinel renders NULL under key election, so there are 0 non-NULL orphans.
   - **mispoint_reference (3).** Actions 19229, 58016 and 111251 now name other real customers.
   - **drop_events, freeze_series and shift_sim_time** show only on audited customer and product properties.
     - Dropped genesis rows remove 1,500 keys from create entries: 1,495 from customers across 13 properties (for example, email on 98 and total_purchases on 117) and 5 from products (brand, market_tier, product_line).
     - The total_purchases drops, 17 freezes and 21 collisions account for the 59 lost updates.
     - The collisions fold into their predecessor's entry. No (item, instant) pair repeats, as in clean, and occurred_at stays monotonic.
4. **Not carried, so the export cannot show them.**
   - schema_drift on prop__lifecycle. source.yaml does not ship the lifecycle column, so there is no drift notice.
   - distort_intervals (646 interval_gap on membership__customer__roles__bound). Source ships no roles__bound table.
   - The shopping-session series. The state__/run__shopping_session drops, freezes and collisions (4,316 / 3,723 / 3,994) are on properties the audit ignores.
   - 1,203 session_key drops on decision history. customer_actions reads session_key from the records table.
   - The storefront-health drops (3) and the product designator / naming_style drops (3). The audit ignores those properties too.
5. **Coverage.** 10 of the 12 operations reach the export. The two that do not are schema_drift and distort_intervals.
6. **Flags.** The new customer_actions signature (rows over distinct id) and the lower distinct count on customer_action_products are the defects above. The other flags are the same as in clean source.
7. **Empty tables.** None.

### Findings (retail)

- None. On corrupted-source, every declared defect that the export carries is visible in the export (above). The scd2 and refs cells check nothing on a source row, and the matrix says so: `PASS(none-declared)`. The coverage note reads `12/12 injected (12 targeted)`; distort_intervals lands 646 gaps.

### For a human (retail)

Counts and names confirm the populations and the funnel arithmetic. They cannot show whether the atlas's story is visible. A human should look for each of these lessons:

- **Five storefront incidents** (Oct 2022, Mar 2023, Feb 2024, May 2024 the worst, Sep 2024 the mildest). Each should show as a degraded run in dim_storefront, with traffic dipping and checkout completion collapsing for regular shoppers. The header measures 31 % of checkouts converting while degraded against 78 % while healthy.
- **Black Friday and Cyber Monday** peaks in each of the three years, with Black Friday conversion lifted, not just traffic.
- **holiday_season** lift, with larger carts in that window, followed by post_holiday_slump.
- **summer_slowdown, back_to_school** (demand concentrating on popular products) and **weekend_surge**.
- **spring_flash_sale_2024**: a cart-add rate near 90 %.
- **secular_growth**: each year's visits above the last.
- **vip_october_2024_retention**: VIP visits rise in October 2024. The header measures 5.0 % against 3.4 %.
- **product_minting** drift: 155 SKUs added over the run, mostly accessories, with the category mix shifting. The gaming line retires (11 of the 12 retirements).

## ride-sharing / dimensional

Config: curated `docs/examples/ride-sharing/dimensional.yaml`. Census: records__trip 1,407, records__rider 12, records__zone 5, records__driver 6, membership__engine__queue__waiters 840, membership__driver__capacity__holders 1,407, membership__trip__roles__bound 4,221.

1. Names: domain words throughout: dim_rider, dim_zone, dim_driver, fact_trip, fact_trip_state, fact_match_wait, fact_driver_assignment, fact_driver_busy, plus the generated dim_date.
2. Populations match: dim_rider 12, dim_zone 5, dim_driver 6 (the atlas's "small finite driver fleet"), fact_trip 1,407 = records__trip, fact_match_wait 840 = the queue's waiters, fact_driver_assignment 1,407 = capacity__holders (one hold per trip). fact_trip_state 6,260 and fact_driver_busy 1,140 are the state__trip and capacity__allocated interval counts the config header queried. dim_date 8 = 2026-01-05..2026-01-12 inclusive (7-day tape).
3. Flags: no column over 30 % NULL. The three rows-over-distinct signatures are the grain: fact_driver_assignment 1,407 over 6 drivers and fact_driver_busy 1,140 over 6 drivers (about 234 holds and 190 busy/free intervals per driver), fact_trip_state 6,260 over 1,407 trips (one row per state a trip occupied). The open-end columns stay under threshold: fact_trip_state.exited_at is NULL only on each trip's final state (1,407 of 6,260, 22.5 %); fact_driver_busy.exited_at only on each driver's last interval (6).
4. Empty tables: none. The census's empty records__engine__pairing and membership__trip__roles__output are read by no declared table.

## ride-sharing / source

Config: curated `docs/examples/ride-sharing/source.yaml`.

1. Names: domain words: trips, riders, zones, drivers, trip_parties, driver_assignments, dispatch_queues, dispatch_queue_waits, versions (the app's audit log).
2. Populations match: trips 1,407, riders 12, zones 5, drivers 6, dispatch_queues 1 (= records__engine__queue), dispatch_queue_waits 840 (= waiters), driver_assignments 1,407 (= capacity__holders), trip_parties 4,221 (= roles__bound: rider, pickup_zone, driver per trip). versions 8,807 = trip 7,667 + driver 1,140, as the header states.
3. Flags: trip_parties.released_at 66.7 % NULL = 2,814 of 4,221: the rider and pickup_zone bindings are never released (two per trip); only the driver binding closes at the trip's end. Explained by the header. Signatures: dispatch_queue_waits 840 rows over 1 dispatch_queue_id (the one shared queue); driver_assignments 1,407 over 6 drivers; trip_parties 4,221 over 1,407 trips (three roles each). All grain.
4. Empty tables: none.

## ride-sharing / base

Config: curated `docs/examples/ride-sharing/base.yaml`; base is kind-shaped by definition, here renamed to the source extract's nouns.

1. Names: trips, riders, zones, drivers, dispatch_queues, trip_assignments (records__engine__decision, named from the atlas's "assigned rider/pickup zone"). engine__pairing keeps its contract name on purpose (empty; the header says why).
2. Populations match the census one to one: trips 1,407, riders 12, zones 5, drivers 6, dispatch_queues 1, trip_assignments 2,814 (= records__engine__decision: rider_assigned + pickup_assigned per trip), engine__pairing 0.
3. Flags, all explained:
   - deactivated_at 100 % NULL on dispatch_queues, drivers, riders, zones and trip_assignments: none of those records ever ends in this world (the fleet never shrinks: retiring false on every driver; a decision is a point record). trips is not flagged because every trip ended (completed 1,199 + cancelled 208 = 1,407).
   - origin_number 100 % NULL on dispatch_queues, drivers, riders, zones: they are seed records; the atlas's only stream is trip_requests, so only trips carry an arrival origin number.
4. Empty tables: engine__pairing, 0 rows: the census counts 0 in records__engine__pairing ("the world declares no match": a trip seizes a driver, nothing is paired). Allowlisted in expected-empty.yaml with that census line.

## ride-sharing / stream

Config: curated `docs/examples/ride-sharing/stream.yaml` (state-changes).

1. Names: rides.trip, rides.driver: domain words, the source tables' nouns.
2. Populations match: rides.trip c=1,407 (every trip), d=1,407 (every trip ended), u=4,853 (state and status steps; total 7,667 = versions' trip rows). rides.driver c=6 (the fleet), u=1,134 (busy changes; 1,140 = capacity__allocated history), no d (no driver leaves).
3. Flags: none (a stream profile has no column flags).
4. Empty topics: none. rider, zone, engine__decision, engine__queue and engine__pairing are not streamed, each reason in the header (riders/zones have no tracked property; pairing has 0 rows).

## ride-sharing / corrupted-source

Config: the curated source.yaml over the every-op bundle (`docs/qa/merge-gate/configs/ride-sharing/corrupt-every-op.yaml`, 351 defects). The matrix's coverage note reads `12/12 injected (12 targeted)`. Notices: 4, the same as clean. scd2 and refs read `info:PASS(none-declared)`: those gates check only what a dimensional config declares (`scd: type2`, `fk:`), so on this source row they check nothing. The defects are read against the export directly.

1. Names: as source.
2. Populations: the same as source except versions, which is 8,742 against 8,807 (−65). Driver updates fall 1,134 → 1,092 and trip updates 6,260 → 6,237; creates are unchanged. trips, riders, zones, drivers, driver_assignments, dispatch_queues and dispatch_queue_waits are byte-equal to the clean export (EXCEPT queries return 0 rows in both directions).
3. Where each declared defect shows:
   - distort_intervals (3 interval_gap on membership__trip__roles__bound, impact none) is carried. On the driver binding of trips 393, 418 and 1246, trip_parties.released_at now falls partway through the ride. For trip 1246 it reads 09:07:49 against 09:14:13 clean, which disagrees with driver_assignments.released_at for the same trip (still 09:14:13).
   - drop_events (142), freeze_series (87) and shift_sim_time collide (97) on the trip state__trip/status and driver capacity__allocated series land in versions.
     - 28 trip creates lose a key: state on 17 and status on 11, from dropped genesis rows.
     - The other drops and freezes remove update entries.
     - Collided changes fold into their predecessor's entry. (item, instant) pairs with more than one entry go from 1,407 to 1,405, and occurred_at stays monotonic, so no collision reads as a timestamp clash.
4. Not carried: the 22 records-level defects. null_cells, mutate_cells, duplicate_rows, delete_rows, insert_rows, dangle_reference and mispoint_reference (3 each) and schema_drift (1) all target records__engine__decision, and source.yaml ships no table over that kind. Also not carried: the 17 run__trip drops, which the audit ignores.
5. Coverage: 4 of the 12 operations reach this export: drop_events, freeze_series, shift_sim_time and distort_intervals.
6. Flags: trip_parties.released_at is 66.7 % NULL, as in source. The 3 gapped ends are non-NULL.
7. Empty tables: none.

### Findings (ride-sharing)

- FINDING (matrix coverage, not a forge defect): the corrupted-source row exercises only 4 of the 12 operations. The every-op generator aims all eight records-level operations at records__engine__decision, which the curated source does not export. As a result, this row never shows how the source exporter renders a dangled, nulled, duplicated or deleted record.

### For a human (ride-sharing)

Counts confirm the populations; they cannot show the atlas's one lesson: rider match-wait emerges from a peaking demand stream contending for a fixed six-driver fleet. Look for: requests (fact_trip.requested_at) peaking at the morning and evening rush and falling overnight; the 840 waits (fact_match_wait, mean 25.1 min per the header) clustered at those peaks, exactly where fact_driver_busy shows all six drivers busy at once; FIFO (join_index order agreeing with matched_at order); the trap that status never reads `matching` (the wait is visible only in state/dispatch_queue_waits); cancellations (208) as rider no-shows after en_route, i.e. every cancelled trip still has a driver.

## ride-sharing-marketplace / dimensional

Config: curated `docs/examples/ride-sharing-marketplace/dimensional.yaml`. Census: records__rider 2,369, records__driver 2,162, records__zone_market 3, records__engine__pairing 6,233, records__engine__decision 0, every membership table 0, history 184,650.

1. Names: domain words: dim_rider, dim_driver, dim_zone, fact_match, fact_rider_journey, fact_driver_journey, fact_rider_loyalty, fact_zone_demand_pressure, fact_zone_supply_pressure, dim_date.
2. Populations match: dim_rider 2,369, dim_driver 2,162, dim_zone 3 (Downtown, Midtown, Riverside), fact_match 6,233 = records__engine__pairing. The interval facts equal the header's history counts: rider journey 35,607, driver journey 23,203, loyalty 4,824, supply pressure 1,328, demand pressure 620. dim_date 31 = 2026-01-09..2026-02-08 (30-day tape).
3. Flags:
   - fact_rider_loyalty.exited_at 49.1 % NULL = 2,369 of 4,824: every rider's current band is an open interval at the horizon (no rider leaves), so the open share is riders/tenures. Explained.
   - Rows-over-distinct signatures are the interval grain: 35,607 over 2,369 riders, 23,203 over 2,162 drivers, 4,824 over 2,369 riders, 620 and 1,328 over 3 zones.
4. Empty tables: none. No declared table reads the empty engine__decision or membership tables.

## ride-sharing-marketplace / source

Config: curated `docs/examples/ride-sharing-marketplace/source.yaml`.

1. Names: domain words: riders, drivers, zones, matches, versions.
2. Populations match: riders 2,369, drivers 2,162, zones 3, matches 6,233. versions 62,506 = rider 35,607 + driver 25,356 + zone 1,543 (header).
3. Flags: none. The open-ended columns are tiny: matches.released_at NULL on 3 (held at the horizon), drivers' end NULL on the 9 still online.
4. Empty tables: none. No events table over the empty engine__decision, by design (header).

## ride-sharing-marketplace / base

Config: curated `docs/examples/ride-sharing-marketplace/base.yaml`; kind-shaped, renamed to the extract's nouns.

1. Names: riders, drivers, zones, matches; engine__decision keeps its contract name (empty, deliberate).
2. Populations match the census: riders 2,369, drivers 2,162, zones 3 (= records__zone_market), matches 6,233 (= records__engine__pairing), engine__decision 0.
3. Flags, all explained:
   - riders.deactivated_at 100 % NULL: no rider leaves (every account active at the horizon; lapsed is a lifecycle state, not a deactivation).
   - zones.deactivated_at and zones.origin_number 100 % NULL: the three zones are listed seed records that never end; riders and drivers arrive from the six acquisition streams and carry origin numbers, zones do not.
   - drivers.deactivated_at is NULL only on the 9 online drivers (2,153 logged off), not flagged.
4. Empty tables: engine__decision, 0 rows: the census counts 0 in records__engine__decision ("the world makes no decisions; its events are the matches"). Allowlisted with that census line.

## ride-sharing-marketplace / stream

Config: curated `docs/examples/ride-sharing-marketplace/stream.yaml` (state-changes).

1. Names: marketplace.rider, marketplace.driver, marketplace.match, marketplace.zone: domain words.
2. Populations match: rider c=2,369 (every rider), u=19,920, no d (no rider leaves); driver c=2,162, d=2,153 (logged off for good; 9 remain), u=11,835; match c=6,233, d=6,230 (3 held at the horizon), no u (a match never changes); zone c=3, u=1,540 (= versions' zone updates). Rider/driver u is below versions' counts because the journey state and run are ignored (header: status only).
3. Flags: none.
4. Empty topics: none; engine__decision (0 rows) not streamed.

## ride-sharing-marketplace / corrupted-source

Config: the curated source.yaml over the every-op bundle (`docs/qa/merge-gate/configs/ride-sharing-marketplace/corrupt-every-op.yaml`, 3,674 defects). The matrix's coverage note reads `11/12 injected (11 targeted)`: distort_intervals is ineligible because every membership table is 0 rows. Notices: 4, the same as clean. scd2 and refs read `info:PASS(none-declared)`: those gates check only dimensional declarations (`scd: type2`, `fk:`), so on this source row they check nothing. The defects are read against the export directly.

1. Names: as source.
2. Populations:
   - matches has 6,236 rows over 6,233 distinct match_id: 3 deleted (4965, 5351, 6110), 3 phantoms (6233–6235, past the clean maximum 6232) and 3 duplicates (894, 2820 and 5489, each twice).
   - versions is 61,887 against 62,506 (−619): driver updates 23,194 → 22,885, rider 33,238 → 32,966 and zone 1,540 → 1,502.
   - riders, drivers and zones keep their counts. 45 riders differ from clean only in an earlier updated_at, because their last change was dropped or frozen.
3. Where each declared defect shows:
   - dangle_reference (3) and null_cells (3), both on prop__requester, show as matches.rider_id NULL on 6 rows (1129, 2564, 3045, 3343, 3909, 5918), with driver_id set. The table has no requester-type column, so a dangle and a nulled cell look the same. A dangled sentinel renders NULL under the rider's election (key-election.md), so there are 0 orphan rider_ids.
   - mispoint_reference (3) shows on matches 877 (rider 398 → 517), 1330 (537 → 4) and 4071 (1511 → 225), all real riders.
   - delete_rows, insert_rows and duplicate_rows (3 each) show as the matches counts above. released_at is NULL on the 3 held matches only, as in clean.
   - drop_events (1,846), freeze_series (800) and shift_sim_time collide (1,006) show in versions:
     - Dropped genesis rows remove 701 keys from rider and driver create entries, across 33 properties at 15–29 each.
     - Dropped and frozen changes remove updates.
     - Collisions fold into their predecessor's entry. (item, instant) pairs with more than one entry go from 2,153 to 2,152, and occurred_at stays monotonic.
4. Not carried:
   - mutate_cells typo (3) and schema_drift (1) on prop__match_type: matches ships no match_type column.
   - History drops on the properties the audit ignores: rider home_place_subdivision (26), driver full_name (13) and run__driver_journey (22).
5. Coverage: 9 of the 11 injected operations reach the export. The two that do not are mutate_cells and schema_drift.
6. Flags: matches now has more rows than distinct match_id because of the 3 duplicates. No column is over threshold.
7. Empty tables: none.

### Findings (ride-sharing-marketplace)

- None. Every declared defect that the export carries is visible in matches or versions. The scd2 and refs cells check nothing on a source row, and the matrix says so: `PASS(none-declared)`.

### For a human (ride-sharing-marketplace)

Nothing in the counts shows whether the market behaves as the atlas says. Look for: diurnal rider-acquisition peaks outrunning flatter driver log-ons, with demand_pressure rising above supply_pressure at those peaks (surge episodes; cast the VARCHAR pressures to DOUBLE); Friday/Saturday evenings hotter (weekend_evening_demand), and a sharp spike decaying on the opening Friday night, 2026-01-09 (concert_letout_shock); per-zone surge damping new riders and pulling drivers (surge_suppresses_riders / surge_attracts_drivers); the Downtown drain (trips end in Downtown far more than they start there) emptying Midtown and Riverside of supply, with repositioning deadheads (1,055) diffusing it back; and churn in fact_rider_loyalty: bad outcomes (decline 1,918, no-show 417, abandon 552) dropping bands, lapsed riders returning less often. Also check the trap that the rider journey never records `seeking`, so the wait is requesting plus waiting.

## saas-billing / dimensional

Curated config (`docs/examples/saas-billing/dimensional.yaml`).

- **Names.** Domain words throughout: `dim_account`, `dim_account_terms`, `dim_plan_terms`, `dim_sku`, `dim_rate_tier`, `dim_promotion`, `dim_user`, `dim_user_status`, `fact_usage_event`, `fact_credit`, `fact_lifecycle_interval`, `fact_seat_lifecycle_interval`, `fact_account_engagement`, `custom_tier`. These are the billing track's names, kept on purpose. One oddity, explained in the header: `dim_company` is a status-history table (1,360 rows over 533 companies), not one row per company.
- **Populations.** These match the census. `dim_account` 533 = `records__company_hub` 533. `dim_user` 9,749 = `records__user`. `fact_credit` 406 = `records__credit`. `dim_plan_terms` 3, `dim_promotion` 5, `dim_rate_tier` 10 and `dim_sku` 7 each equal their records kind. `fact_usage_event` 474,354 = `records__engine__decision` 474,354, and every decision is `decision_type = usage_event` from `user_lifecycle`, so no other decision type is folded in. `fact_account_engagement` 10,929 = the emit's `company_hub.engagement_score` history rows (10,929). The seat-journey fact (974,260 rows over 9,749 users) equals the stream's `user` topic. `dim_date` 2,222 = 2025-12-01..2031-12-31, the calendar the config declares. `custom_tier` 28 = the supplement CSV.
- **Flags.** All explained:
  - `dim_company.valid_to` 39.2 % and `dim_user_status.valid_to` 38.1 %, plus their `_date_key`s, are the open current version: 533/1,360 = 39.2 % and 9,749/25,567 = 38.1 %.
  - `dim_account_terms.allowance_override` 85.1 % is an optional property, absent until an enterprise renewal sets it (atlas).
  - `dim_rate_tier.to_units` 40 % is the open-ended top band of each ladder (4 of 10). `effective_to` 90 % is the 9 bands never repriced; 1 band was deactivated (the stream's `rate_tier d=1`).
  - `dim_sku.flat_fee` 71.4 % is the 5 metered SKUs; only the 2 flat add-ons (sso, premium_support) carry a fee.
  - `custom_tier.pct_of_list` 89.3 % and `effective_to` 50 % are the author's supplement cells (a rate ladder row leaves `pct_of_list` blank; a blank `effective_to` is an open term). Forge makes no claim about them.
  - Rows > distinct first column: the version tables (`dim_company`, `dim_account_terms`, `dim_user_status`), the interval facts (`fact_lifecycle_interval` 7,119 / 533, `fact_seat_lifecycle_interval` 974,260 / 9,749), the engagement series (10,929 / 533), and `custom_tier` (28 rows over 4 accounts, several ladder rows per account).
- **Empty tables.** None. The census's three empty tables (`records__engine__pairing` 0, both `roles__output` 0) are read by no declared table.

## saas-billing / source

Unedited `init` proposal (`docs/qa/merge-gate/configs/saas-billing/source.yaml`).

- **Names.** Kind-shaped, as `init` proposes, which is what an author starts from: `company`, `company_hub`, `credit`, `plan_terms`, `promotion`, `rate_tier`, `sku`, `user`, `versions`. Most are already domain words because the world's type names are. `company_hub` is the world's modelling word, not a billing term.
- **Populations.** Every state table equals its census kind (533 / 533 / 406 / 3 / 5 / 10 / 7 / 9,749). `versions` 995,170 = creates (533 + 533 + 9,749) + updates (company 6,586, company_hub 13,258, user 964,511) of the three audited kinds. Mismatch, by the proposal's construction: the export holds **no usage at all**. The 474,354 `engine__decision` usage events (the billing world's core fact) and the junctions are left commented, because `init` asks the author to name engine tables (`<name this engine__decision table>`). An author must add that table before this dump can bill anything.
- **Flags.**
  - `deactivated_at` 100 % NULL on company, company_hub, credit, plan_terms, sku and user: none of those records is ever deactivated. Churn is a lifecycle state plus `churn_flag`, not a deactivation; `active` is record existence.
  - `rate_tier.deactivated_at` 90 % is the 1 repriced band. `rate_tier.to_units` 40 % is the open top bands.
  - `sku.flat_fee` 71.4 % is the metered SKUs.
  - `company_hub.allowance_override` 85.4 % is the current state: 455 of 533 accounts never had an enterprise review set it.
- **Empty tables.** None.

## saas-billing / base

Bare `mode: base` config (`docs/qa/merge-gate/configs/saas-billing/base.yaml`).

- **Names.** Kind-shaped by definition: `company`, `company_hub`, `credit`, `engine__decision`, `engine__pairing`, `plan_terms`, `promotion`, `rate_tier`, `sku`, `user`. A bare config renames nothing, so the usage events ship as `engine__decision`.
- **Populations.** Every table equals its census kind, `engine__decision` 474,354 included.
- **Flags.**
  - `deactivated_at` 100 % NULL: same as source, plus `engine__decision`, whose decisions are immortal by contract.
  - `origin_number` 100 % NULL on plan_terms, promotion, rate_tier and sku: these are listed catalogue rows, and the contract makes `origin_number` NULL exactly on a listed row. Promotion's `deactivated_at` is not flagged because all 5 promotions are deactivated (each spring push's active window ends).
  - `prop__allowance_override` 85.4 %, `prop__to_units` 40 % and `prop__flat_fee` 71.4 % are explained as under source.
- **Empty tables.** `engine__pairing` 0 rows is a census fact: `records__engine__pairing: 0`, because the world declares no match. The bare config excludes nothing, so it ships. `docs/examples/saas-billing/expected-empty.yaml` allowlists it under `base:`, quoting that census line, and the row reads `zero=PASS`, clean.

## saas-billing / stream

Unedited `init` proposal (`docs/qa/merge-gate/configs/saas-billing/stream.yaml`); state-changes content.

- **Names.** Kind-shaped topic names (`init`): the eight world types plus `engine__decision` and `engine__pairing`. An author would rename `engine__decision` (to usage events, say).
- **Populations.**
  - Creates equal the census on every topic: company 533, company_hub 533, credit 406, `engine__decision` 474,354, plan_terms 3, promotion 5, rate_tier 10, sku 7, user 9,749.
  - `company` 7,119 events = `fact_lifecycle_interval` 7,119. `user` 974,260 = `fact_seat_lifecycle_interval` 974,260, the weekly seat cycling.
  - `promotion` d=5: all five campaigns ended. `rate_tier` d=1: the one repriced band.
  - Credit, plan_terms and sku are creates only: no tracked change.
- **Flags.** None (stream rows are profiled, not column-flagged).
- **Empty topics.** `engine__pairing` 0 events is a census fact (`records__engine__pairing: 0`). The unedited proposal streams it; an author would drop it.

## saas-billing / corrupted-source

The every-op corrupted bundle (`docs/qa/merge-gate/configs/saas-billing/corrupt-every-op.yaml`, 33,852 defects), exported with the source row's `init` config. The matrix's coverage note reads `12/12 injected (12 targeted)`. There are 4 notices, the same slice_only omissions as clean.

- **scd2 / refs.** Both read `info:PASS(none-declared)`. Those gates check only the `scd: type2` tables and `fk:` columns a dimensional config declares. A source config declares neither, so they check nothing here, and the defects are read against the export directly.
- **Populations versus the clean source.**
  - The state tables keep their counts (533 / 533 / 406 / 3 / 5 / 10 / 7 / 9,749).
  - `versions` is 948,682 against 995,170 (−46,488). Creates are unchanged. Updates fall: company 6,586 → 6,278, company_hub 13,258 → 12,953, user 964,511 → 918,636.
- **Where the declared defects show.** Only the history operations reach this export.
  - drop_events (11,205), freeze_series (9,716) and shift_sim_time collide (9,826) all fall on company, company_hub and user history.
  - Dropped genesis rows remove 1,159 keys from create entries: user 1,059 across 11 properties, company_hub 87, company 13.
  - Dropped and frozen changes remove updates. The user lifecycle carries most of them (9,755 drops and 9,389 freezes on `state__user_lifecycle`).
  - Collisions fold into their predecessor's entry. No (item, instant) pair repeats, as in clean, and occurred_at stays monotonic.
  - In the state tables, `updated_at` is earlier on 112 users, 8 companies and 11 company_hubs whose last change was dropped or frozen. One user's moves from 2030-12-22 back to 2026-06-09.
- **Not carried.**
  - The 22 records-level defects (null_cells, mutate_cells, duplicate/delete/insert_rows, dangle_reference and mispoint_reference ×3 each, schema_drift ×1) all target `records__engine__decision`. The `init` proposal leaves that table commented (`<name this engine__decision table>`).
  - distort_intervals (3,083 interval_gap on `membership__user__roles__bound`): the junctions are commented too.
- **Coverage.** 3 of the 12 operations reach the export: drop_events, freeze_series and shift_sim_time.
- **Flags.** Identical to the source entry, all explained there.
- **Empty tables.** None.

## security-logs / dimensional

Curated config (`docs/examples/security-logs/dimensional.yaml`), the labeled tier.

- **Names.** Domain words: `dim_host`, `dim_fleet_host`, `dim_server`, `dim_account`, `dim_firewall_rule`, `fact_security_event`. The journey facts `fact_host_<lifecycle>` name the lifecycles, `approach_*` included, which is correct for the labeled tier (header).
- **Populations.**
  - Inventory matches the census: `dim_host` 121 (117 internal + 4 external), `dim_fleet_host` 104 (the `generated` origin), `dim_account` 117, `dim_firewall_rule` 9.
  - `dim_server` is 48 versions over the census's 42 servers: 6 extra versions, mail01..03 moving port 25 → 9999 → 25.
  - `fact_security_event` 438,499 = `records__engine__decision`.
  - Each `fact_host_<L>` equals the emit's `host.state__<L>` history count exactly, for example session_developer 332,260, approach_burst 3,411 and dispatch 242.
  - `dim_date` 120 = 2026-01-01..2026-04-30.
- **Flags.** All explained:
  - `dim_server.valid_to` 87.5 % = 42/48, the open current versions.
  - `fact_host_approach_business_hours.state` and `left_at` 79.1 % = 121/153. Every host has a creation row with NULL state (the contract's "empty until the lifecycle first starts", kept verbatim per the header) and one open last interval. On this lifecycle, run by a single external host, those two sets dominate.
  - `fact_host_dispatch.left_at` 50 % = 121 open `routed` intervals over 242.
  - `fact_security_event.dst_server_id` 74.6 %, `rule_id` 76.5 % and `account_id` 74.7 % are the sparse SIEM shape. Bindings exist only on their event types (server 111,565, firewall_rule 103,249, account 111,125 of 438,499), and `rule_id` is also NULL on 8,316 default-deny evaluations.
  - Rows > distinct: `dim_server` (versions) and the `fact_host_*` interval facts (121 hosts each).
- **Empty tables.** None. `engine__pairing` (census 0) is not declared.

## security-logs / source

Curated config, the **unlabeled tier**. Label check PASS against `labels.yaml`'s 59 tokens (hits: none). There are 44 notices: the 11 `entered__<lifecycle>` columns omitted as slice_only from each of the four host surfaces (both tables and both audit sources).

- **What the tier withholds.**
  - No table has a lifecycle, run or session column.
  - `security_events` drops session_type, session_number and details.
  - `event_entities` drops the role names.
  - The hosts drop host_role and the generator internals.
  - The `versions` audit selects each host source's properties with `only: [name, ip_address, zone, subnet]`. As a result it holds one create per host with exactly those four keys and **no host update at all**. Its only other entries are the 42 server creates and 9 server updates. The session walks (the 110,674 run increments) and the destination intent (`habitual_` / `exploratory_` / `stale_destination`) are gone. The header's "sessions are found, not given" holds for this tier.
- **Names.** Domain words: `managed_hosts`, `fleet_hosts`, `accounts`, `servers`, `firewall_rules`, `security_events`, `event_entities`, `versions`. No table, column or audit key names a label.
- **Populations.**
  - `managed_hosts` 17 + `fleet_hosts` 104 = `records__host` 121. `accounts` 117, `servers` 42 and `firewall_rules` 9 also match the census.
  - `security_events` 438,499 = `records__engine__decision`.
  - `event_entities` 325,939 = `membership__engine__decision__bindings`, one per event (`join_index` 0): server 111,565, account 111,125, firewall_rule 103,249.
  - `versions` 172 = 121 host creates + 42 server creates + 9 server updates. The updates are mail01..03 moving to port 9999 on 2026-03-06 and back on 03-07, and metrics01..03 deactivated on 2026-02-14.
- **Flags.** `deactivated_at` is 100 % NULL on accounts, firewall_rules and both host tables, which are never deactivated. `servers.deactivated_at` is 92.9 % = 39/42: the 3 decommissioned metrics servers. The header calls this faithful.
- **Empty tables.** None. `engine__pairing` (census 0) and the host roles collections are not declared.
- **`updated_at` (last_mutation_sim_time) on both host tables.**
  - It holds one timestamp per host: when the host's lifecycle last wrote anything.
  - On every host it falls 0 s to about 4 h after that host's last `security_events` row. On the four external hosts it falls 3–22 s after.
  - Internal hosts read 2026-04-03..04-05, near the horizon. ext01 reads 2026-02-14 and ext03 2026-03-18, the same days their events stop.
  - One value per host cannot mark the 110,734 session boundaries or any session's intent. It only repeats what the event log already shows (when a host went quiet). It is not a label.
- **What still reads as a label.**
  - `managed_hosts.zone` / `subnet` = `external` on exactly the 4 hosts named `ext01`..`ext04`. `zone = 'external'` selects exactly the 2,687 intrusion events (ext01 2,447, ext02 126, ext03 20, ext04 94) and nothing else (dmz 73,352, workstation 362,460). The firewall rules `r_ext_mail` / `r_ext_web` (`src_zone` external) repeat the word. `labels.yaml` now documents dropping `external` as a decision: where a host sits on the network is what a SIEM sees.
  - The export's README and manifest. The hunt overlay's `## scenario` slot replaces the emit's world description with "A SIEM backing store: 90 days of firewall and authentication events from a segmented corporate network, ...", and the `managed_host` / `fleet_host` events sources carry neutral `description:` glosses, so neither names an attacker, their count or their origin. `label_free.py` reads the readme and manifest against `prose_tokens:` (`approach`, `attacker`, `four external`): PASS.

## security-logs / base

Curated config, the labeled answer key.

- **Names.** Renamed to the source vocabulary (`accounts`, `firewall_rules`, `hosts`, `security_events`, `servers`). `engine__pairing` keeps its contract name on purpose (header: "the name says exactly which engine surface this world never uses").
- **Populations.** `hosts` 121, `accounts` 117, `servers` 42, `firewall_rules` 9 and `security_events` 438,499 all equal the census.
- **Flags.**
  - `deactivated_at` 100 % NULL: hosts, accounts and rules are never deactivated, and decisions are immortal. `servers.deactivated_at` 92.9 % is the 3 decommissioned metrics servers.
  - `origin_number` 100 % NULL on servers and firewall_rules: listed rows.
  - `hosts.<lifecycle>_state` NULL is the share of hosts that never started that lifecycle (empty until first start). session_developer 63.6 % = 77/121; session_service_account 97.5 % = 3 hosts ran it; the approach_* columns 98.3–99.2 % = 2 hosts and 1 host of the 4 external ones; the finance/kiosk family 71.1 % = 86/121.
- **Empty tables.** `engine__pairing` 0 is a census fact (`records__engine__pairing: 0`) and is allowlisted in `expected-empty.yaml` with that census line.

## security-logs / stream

Curated config, the **unlabeled tier**, live; label check PASS.

- **Names.** `security_events` and `server_inventory` are domain words. `kind_label`s are `security_event` / `server`, and `event_type` is in the collector's raw vocabulary (destination_chosen, firewall_evaluated, account_presented, session_opened, auth_rejected). No name reads as a label. The feed carries no host topic and no zone, so it alone cannot be split by `external`; a consumer joining `source_host` to the source database can.
- **Populations.**
  - `security_events` c=438,499 = `records__engine__decision`.
  - `server_inventory` is 51 events: c=42 servers; u=6, mail01..03 going 25 → 9999 on 2026-03-06 and back on 2026-03-07; d=3, metrics01..03 on 2026-02-14. This matches the header and the server history (90 rows).
- **Flags.** None.
- **Empty topics.** None.

## security-logs / corrupted-source

The every-op corrupted bundle (`docs/qa/merge-gate/configs/security-logs/corrupt-every-op.yaml`, 65,839 defects), exported with the curated `source.yaml`. The matrix's coverage note reads `12/12 injected (12 targeted)`. There are 44 notices, the same slice_only omissions as clean. No drift notice appears, because the config never names `prop__lifecycle`.

- **scd2 / refs.** Both read `info:PASS(none-declared)`. Those gates check only dimensional declarations (`scd: type2`, `fk:`). A source config has neither, so they check nothing here, and the defects are read against the export directly.
- **Populations versus the clean source.**
  - `security_events` has 438,502 rows over 438,499 distinct `id`:
    - 3 events are deleted (95760, 359546, 408207).
    - 3 phantoms are added (ids 438499–438501, past the clean maximum 438498).
    - 3 events are duplicated (184733, 227859, 361908, each twice). The duplicates keep their elected key, and no `elected-key-duplicate` notice is raised, as `source.md` documents for identity relations.
  - `event_entities` is still 325,939 rows, but over 325,936 distinct `event_id`. The 3 bindings of the deleted events remain with `event_id` NULL. The phantoms and duplicates carry no bindings.
  - The inventory tables and `versions` (172) keep their counts.
- **Where the declared defects show.**
  - dangle_reference (3): `subject_id` is NULL on events 77035, 177377 and 204379, with `subject_type` still `host`. A dangled sentinel renders NULL under `record_index`, which `source.md` documents.
  - null_cells (3) on `prop__subject`: `subject_id` *and* `subject_type` are both NULL on events 122661, 190165 and 258377. Here, unlike the worlds whose export has no type column, the export does separate a dangle from a nulled cell. There are 0 non-NULL orphans.
  - mispoint_reference (3): events 224198 (host 95 → 97), 369457 (dmz02 → host 25) and 418489 (dmz01 → host 25) are retargeted to existing hosts. They resolve by design.
  - The history operations reach the export only through the four audited host properties, the servers and `updated_at`.
    - drop_events (9,036) removes a key from 4 create entries: `ip_address` from ext03 and ws39, `ip_address` from mail01, and `port` from relay03. The state tables still show each value.
    - `updated_at` is earlier on 4 hosts whose last lifecycle write was dropped (ws75, ws88, ws106) or frozen (dmz02: 07:58:05 → 07:33:15).
  - The rest of the history defects fall on properties this tier withholds: the session and approach state/run series, pending_dst_*, failed_attempts, breadth, and the one account `owner_last` genesis drop (accounts are not audited). That covers drops, freeze_series (45,072, all host) and every one of the 8,458 shift_sim_time collisions, so no collision is visible.
- **Not carried.**
  - mutate_cells ×3 and the schema_drift rename on `prop__lifecycle`, the label column the config drops.
  - distort_intervals (3,251 interval_gap on `membership__host__roles__bound`), which source does not export.
- **Coverage.** 8 of the 12 operations reach the export: null_cells, duplicate, delete, insert, dangle, mispoint, drop_events and freeze_series (freeze only through one `updated_at`). The four that do not are mutate_cells, schema_drift, distort_intervals and shift_sim_time.
- **Flags.** Identical to source, plus the two new signatures (rows over distinct `id` / `event_id`) from the defects above.
- **Empty tables.** None.

## parent-child / dimensional

Unedited `init` proposal (`docs/qa/merge-gate/configs/parent-child/dimensional.yaml`). It ran without `--base-date`.

- **Names.** Kind-shaped `init` names (`dim_group`, `fact_member`, `fact_member_membered`). `group` / `member` are the world's own words, so this is what an author starts from. The `fact` role on members is a proposal to review.
- **Populations.**
  - `dim_group` 12 = `records__group` 12: 5 `generated` at start + 7 `arrives:group_arrivals`. The atlas Types text says "five groups exist from the start"; the Streams section adds the founded ones.
  - `fact_member` 27 = `records__member` 27: 23 `member_arrivals` + 4 `solo_arrivals`. `group_id` is non-NULL on 23, matching the atlas's "honest NULL membership" (14.8 %, unflagged).
  - `fact_member_membered` 27 = one interval per member.
- **Flags.**
  - `dim_group.label` 100 % NULL: the sidecar says "always NULL in the base layer; identity minted at presentation time".
  - `dim_group.valid_to` 100 % NULL: `init` proposed `scd: type2` because name/domain are history-tracked, but each group has exactly one version (1.0 versions/record). Every row is current.
  - `fact_member_membered.left_at` 100 % NULL: `joined` is terminal and entered at creation, so the interval never closes.
- **Timestamps.** With no runtime anchor and no `--base-date`, `entered_at` / `left_at` / `valid_*` are raw sim-time BIGINT ns. This is documented in `anchor.md` ("no anchor → raw integers"). An author would supply a base date before handing out `_at` columns that hold integers.
- **Empty tables.** None. The engine-kind stubs are commented (census `records__engine__decision` 0, `records__engine__pairing` 0).

## parent-child / source

Unedited `init` proposal. It ran with `--base-date 2024-01-01 --timezone UTC`, so every TIMESTAMP derives from that constant date, not from the world.

- **Names.** Kind-shaped (`group`, `member`, `versions`). They are the world's words.
- **Populations.**
  - `group` 12 and `member` 27 equal the census.
  - `versions` 27 = one `create` per member and no updates (the lifecycle lands in its terminal state at creation). Groups are not audited: `init` treats them as "lifecycle-only: no tracked property", because name/domain are presentation properties. History holds 186 = 162 member + 24 group genesis rows.
  - Timeline: groups 00:00–01:05 and members 00:05–01:19 on 2024-01-01. The whole world is about 80 minutes after the constant base date ("a short horizon").
- **Flags.** `group.deactivated_at` and `member.deactivated_at` 100 % NULL: no record is deactivated (census header). `group.label` 100 % NULL: as above.
- **Empty tables.** None.

## parent-child / base

Curated config (`docs/examples/parent-child/base.yaml`).

- **Names.** Kind-shaped by definition, with `groups` / `members` renamed. The empty `engine__decision` and `engine__pairing` keep their contract names (header).
- **Populations.** `groups` 12 and `members` 27 equal the census.
- **Flags.** `deactivated_at` 100 % NULL on both, as BIGINT because base carries no anchor (raw sim time). `groups.label` 100 % NULL: as above.
- **Empty tables.** Both are census facts, allowlisted with the census lines: `engine__decision` 0 (`records__engine__decision: 0`, no step records a decision) and `engine__pairing` 0 (`records__engine__pairing: 0`, no match declared).

## parent-child / stream

Unedited `init` proposal. It ran with `--base-date 2024-01-01 --timezone UTC`; event `ts` values are 2024-01-01T00:05:16Z onward, derived from that constant.

- **Names.** Kind-shaped topics (`group`, `member`, `engine__decision`, `engine__pairing`).
- **Populations.** `group` c=12 and `member` c=27 equal the census. Creates only, since nothing changes after creation.
- **Flags.** None.
- **Empty topics.** `engine__decision` 0 and `engine__pairing` 0 are census facts (`records__engine__decision: 0`, `records__engine__pairing: 0`). The unedited proposal streams both; an author would drop them.

## parent-child / corrupted-source

The every-op corrupted bundle (`docs/qa/merge-gate/configs/parent-child/corrupt-every-op.yaml`, 11 defects), exported with the source row's `init` config, `--base-date 2024-01-01 --timezone UTC`. The matrix's coverage note reads `9/12 injected (11 targeted); no defects: freeze_series, shift_sim_time`:
- Every history series here is a single genesis row, because a member lands in its terminal state at creation and nothing changes afterwards. There is no change after the first to freeze, and no predecessor tick to collide onto.
- distort_intervals is ineligible because every membership table is 0 rows.

There are 2 notices, the same as clean.

- **scd2 / refs.** Both read `info:PASS(none-declared)`: they check only what a dimensional config declares, and a source config declares nothing. The defects are read against the export directly.
- **Populations versus the clean source.**
  - `member` has 28 rows over 27 distinct id (clean 27). That is clean −1 +1 +1:
    - delete_rows removed member 15 from both `member` and the audit.
    - duplicate_rows copied member 21, which now has two identical rows and two identical audit creates.
    - insert_rows added phantom id 27, a "John Becker" with `group`, `group_domain` and `email` NULL. It reads like a fifth solo member, and its audit create is `{}`.
  - `versions` is 28. `group` is unchanged at 12.
- **Where the declared defects show.**
  - schema_drift: the column ships as `state__membered__drifted`. The `init` config names no columns, so it passes through without a notice. No audit entry carries a state key (clean: 27 of 27).
  - mutate_cells: `jioned` on member 11.
  - null_cells: state NULL on member 16.
  - dangle_reference: member 7 has `group` NULL beside `group_domain` `cobaltsummit.example`, which is group 2's domain. This is the documented `record_index` NULL rendering.
  - mispoint_reference: member 19 has `group` 8 (Cobalt Falcon) beside `group_domain` `ivoryharbor.example` (group 10). This is visible only by joining `group.domain`.
  - drop_events (3): member 17's `run__membered` genesis is gone from its create entry. Group 7's `domain` genesis drop is invisible, because groups are not audited and `group` keeps the domain. Member 15's `group_domain` drop is invisible because that member is deleted (declared impact `none`).
- **Coverage.** All 9 injected operations reach the export, through the cells above.
- **Flags.** As source, plus `member` rows over distinct id (the duplicate).
- **Empty tables.** None.

### Findings (saas-billing, security-logs, parent-child)

- saas-billing / corrupted-source (matrix coverage, not forge): only 3 of the 12 operations reach the `init` export. The eight records-level operations target `records__engine__decision`, and distort_intervals targets `membership__user__roles__bound`; the unedited proposal leaves both commented. The row never shows how the exporter renders a records-level defect.
- security-logs / source, unlabeled tier (curation): `managed_hosts.zone` / `subnet` = `external` and the hostnames `ext01`..`ext04` select exactly the 2,687 intrusion events. `labels.yaml` drops `external` by documented decision, but a student still reads it as the label.

### For a human (saas-billing, security-logs, parent-child)

Counts and names show the populations are right. They cannot show whether the distributions tell each atlas's story. A human should look for the following.

**saas-billing**
- `invite_only_launch`: the earliest accounts sit near-empty until general availability (user `created_at` lagging company `created_at` at the start).
- `fall_buying_season`: company sign-ups well above baseline each September.
- `spring_push`: a usage spike in a March fortnight in `fact_usage_event`, lining up with the 5 promotions' active windows, with no new accounts.
- Preferential attachment: seats concentrate on large accounts and stop on churned ones (`attach_weight` zeroed).
- The churn cascade: seats offboard after their company's `churned` interval.
- Quarterly renewal reviews: about a 10 % `seat_price` uplift per renegotiation; enterprise accounts alone get `pct_of_list_rate` < 100 and `allowance_override`.
- Credits follow reviews.
- The engagement score tracks active seats and saturates: 10,929 changes over 533 accounts across five years of a *daily* roll-up suggests long flat stretches.

**security-logs**
- The 30-day clean baseline, then the four external hosts' approach.
- The headline signal is a per-host shift in distinct destinations per day and in denies, not any event.
- `approach_burst` is one sitting; `approach_business_hours` hides inside working hours; `approach_anytime` is off-calendar.
- The confounders `segment_reach` / `subnet_spread`: benign hosts widening with their segment and subnet.
- `credential_service_wobble`: a day of benign `auth_rejected`.
- `mail_maintenance`: denied/refused mail traffic on 2026-03-06..07.
- The weekend regimes are sparser than the weekday cohorts.
- Whether the unlabeled tier still poses a hunt, given the `external` zone above. With no lifecycle in the audit, sessionizing is the student's real work.

**parent-child**
- Uniform group choice among the groups *existing at arrival*: early groups should hold more members than the 7 founded mid-run.
- The 4 solo members' NULL group, domain and email.
- Shared group domains in member emails.
- The whole world spans about 80 minutes from a base date the check fixed (2024-01-01), not one the world authored. No calendar story is available here, and the dimensional and base outputs show raw sim-time integers for the same reason.

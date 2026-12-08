## overview

An acute NHS hospital trust: emergency and elective patients flow from a
single arrivals stream through A&E, inpatient wards, outpatient clinics,
diagnostics, cancer and surgical pathways, then post-discharge follow-up and
the Friends and Family Test, competing for consultants and for three kinds of
booking diary (outpatient clinics, cancer clinics, operating lists) over
three years (2023-01-01 to the extract's end at 2025-12-31 00:00).

This warehouse is the clinical substrate for the **NHS performance pack**
teaching track. It carries every *ingredient* of a monthly trust performance
pack (the clinical milestone streams, the per-pathway state journeys, the
reference catalogues and tariffs) and none of the computed **metrics**: there
is no monthly A&E percentage, no readmission rate, no occupancy census, no
income summary. Those are the reference query's job, and the spec below is
what that query implements.

The exercises themselves (one canonical layered reference query, the monthly
performance pack, and the maintenance exercises against it) live in
[fabulexa_complex_queries](https://github.com/leogodin217/fabulexa_complex_queries),
which also publishes an nhs warehouse as a ready-made DuckDB file so the
track can be run without forge. **That vendored file is an older build
(base format 12) and differs from this export**: its single all-pathway
journey table is nine tables here, its one appointment-book dimension is
three here, and its derived clock columns (minutes or hours from arrival,
referral or order) are gone, since every clock below is computed from two
instants. The mapping of its 31 table names onto this warehouse (kept or
renamed, with reasons) is the table in `dimensional.yaml`'s header.

The metric catalog descends from the retired
[nhs_sql_practice_data](https://github.com/leogodin217/nhs_sql_practice_data)
practice track, recalibrated to this warehouse. Three of that track's
documented limitations are lifted here and become material:

- **The true 4-hour standard.** The old data had no ED departure event, so
  time-to-assessment stood in as a proxy. Here the A&E journey
  (`fact_ed_attendance_state`) carries both ends: all 8,546 attendances
  reach a departure state, so arrival-to-departure is directly computable.
- **True bed occupancy.** The old track could only count assignments per bed
  (throughput). Here a stay's start (`fact_ward_stay.assigned_at`) and its
  spell's discharge or death instant (`fact_inpatient_spell_state`) both
  exist, so a real midnight census is computable for 2,810 of the 2,837
  stays; the other 27 are still in a bed at the extract's end.
- **Interval-based consultant utilisation.** Each hold of a consultant is an
  interval (`fact_consultant_allocation`, allocated to released) and each
  consultant has a capacity denominator (`dim_consultant.case_capacity`);
  `fact_consultant_caseload` is the same holds already summed per
  consultant, and it agrees with a count of open holds at every one of its
  25,661 change points.

### NHS metric catalog — definitions and national targets

Monthly, and by specialty where attribution is defined (see the spec below).
Every derivation names only tables and columns in this export. An
"episode" of a milestone fact is one `(patient_id, episode_number)` pair:
`episode_number` counts the runs of that one lifecycle for that patient.

**Access and performance targets**

1. **A&E 4-hour standard** —
   [target: 78% by March 2026, 95% constitutional](https://www.england.nhs.uk/statistics/statistical-work-areas/ae-waiting-times-and-activity/).
   Per ED attendance: the clock runs from the `arrived` row's
   `fact_ed_attendance_state.entered_at` to the `entered_at` of the next
   `discharged_home` or `admitted` row for the same patient: arrival to
   *departure*, the real standard. The `ed_arrival` milestone's
   `fact_emergency_care.occurred_at` is the same arrival instant on all
   8,546 attendances. Over the whole extract 98.3% of attendances depart
   within four hours (median 113 minutes, longest 7.5 hours). The
   `ed_assessment` milestone is the old track's proxy, **not** the standard's
   endpoint.
2. **Cancer 28-day Faster Diagnosis Standard** —
   [target: 75%, rising to 80% by March 2026](https://www.england.nhs.uk/statistics/statistical-work-areas/cancer-waiting-times/).
   Per cancer episode (`fact_cancer_pathway`): the `cancer_referral`
   milestone's `occurred_at` to the `cancer_diagnosis_confirmed` milestone's
   (28 days). The same pair of instants reads the two-week-wait first-seen
   standard (`cancer_first_seen`, 14 days) and the 62-day standard
   (`cancer_treatment_decision`, 62 days). There are 2,337 referrals; 1,966
   reach a confirmed diagnosis, and only 39.5% of those within 28 days.
3. **Diagnostic 6-week wait (DM01)** —
   [target: ≥99% within 42 days](https://www.england.nhs.uk/statistics/statistical-work-areas/diagnostics-waiting-times-and-activity/monthly-diagnostics-waiting-times-and-activity/).
   Per diagnostic episode (`fact_diagnostics`): `diagnostic_ordered` to
   `diagnostic_performed`. A request ordered but never performed (5 of 5,264
   at the extract's end) is still waiting: it stays in the denominator. The
   modality is `dim_diagnostic_test.test_type`, reached through
   `fact_diagnostic_test` on `event_id`.

**Quality and outcome measures**

4. **30-day emergency readmission rate** —
   [benchmark: 12–14%](https://digital.nhs.uk/data-and-information/publications/statistical/compendium-emergency-readmissions/current).
   A discharge is an `inpatient_discharged` row's `entered_at` in
   `fact_inpatient_spell_state`; a readmission is the same patient's next
   `admission` milestone in `fact_admitted_care` within 30 days (269 of
   2,730 discharges). The care system also records its own loop:
   `fact_post_discharge` checks resolve through the
   `fact_post_discharge_followup_state` journey's `readmitting` state (282
   rows). The two disagree by design (see the ambiguities).
5. **In-hospital mortality** —
   [context for SHMI / HSMR](https://digital.nhs.uk/data-and-information/publications/statistical/shmi).
   A death is a `fact_patient_status` interval with status `deceased` (80),
   equivalently the spell journey's `deceased` state. Crude rate = deaths
   over admissions (2,837 `admission` milestones); `dim_patient.comorbidity_count`
   and `dim_patient.frailty_band` are the casemix-stratification material
   the SHMI discussion needs.
6. **Delayed Transfer of Care (DTOC) delay** —
   [discontinued Feb 2020](https://www.england.nhs.uk/statistics/statistical-work-areas/delayed-transfers-of-care/);
   successor: [Discharge Delays](https://www.england.nhs.uk/statistics/statistical-work-areas/discharge-delays/acute-discharge-situation-report/).
   Per spell: the gap from the `medically_fit` row's `entered_at` in
   `fact_inpatient_spell_state` to the next `inpatient_discharged` (or
   `deceased`) row's (median 2.2 days). `dtoc_assessment` milestones in
   `fact_admitted_care` mark the formal assessments along the wait.
7. **Friends and Family Test recommendation rate** —
   [national positive rate typically ~85–90%](https://www.england.nhs.uk/fft/friends-and-family-test-data/).
   Outcomes on `fact_fft_response.outcome` (`very_good` … `very_poor`,
   `no_response`); invitations on `fact_fft` (2,315). Recommend rate =
   (`very_good` + `good`) over the chosen denominator (see the ambiguities,
   and the trap on repeated answers).

**Capacity, income and inequality**

8. **Bed occupancy vs the 85% standard** — NHS guidance treats sustained
   occupancy above 85% as a risk marker (infection, cancellations, handover
   delays). True midnight census: a stay runs from
   `fact_ward_stay.assigned_at` to the first `inpatient_discharged` or
   `deceased` row of `fact_inpatient_spell_state` for the same patient at or
   after it. Count stays open at each `dim_date.date` midnight per ward
   against `dim_ward.total_beds`. `fact_ward_stay` has **no end column of its
   own**; the end is the spell's, and a spell still open at the extract's
   end has none. Over the extract the trust runs at 25.6% of its 75 beds;
   114 ward-days are above 85%.
9. **Theatre utilisation** — `fact_theatre_session` rows per theatre per
   `fact_theatre_session.used_date_key` against
   `dim_theatre.sessions_per_day`.
10. **Casemix income** — `dim_procedure.tariff` × performed procedures:
    `fact_procedure` joined to `fact_surgical_pathway` on `event_id`,
    keeping `milestone = 'surgery_performed'` only (see the traps).
11. **Bed-day cost** — stay-interval days × `dim_ward.cost_per_bed_day`,
    stays bounded as in the census (8).
12. **Inequalities stratification** — `dim_patient.imd_decile` (1 most
    deprived … 10 least), quintile = `ceil(CAST(imd_decile AS INTEGER) / 2.0)`.
    The decile is constant per patient, but read it through the as-of join
    like any other patient attribute: uniformity is what keeps the join
    honest.
13. **Consultant utilisation** — per consultant, time-weighted
    `CAST(caseload AS INTEGER)` over `fact_consultant_caseload` intervals
    (`entered_at` to `exited_at`, or the extract's end) against
    `dim_consultant.case_capacity`. Over the extract the 30 consultants run
    at 12.1% of capacity, and no caseload ever reaches its capacity.

### Performance pack spec — the reference query's shape

One row per **month × specialty × metric**. The pack is a single `WITH`
chain, strictly layered: base extracts → conforming CTEs → one CTE family
per metric — each independently SELECT-able — → spine assembly → final
presentation. The final SELECT's key (month, specialty, metric) is unique,
so set-diff verification against a known-good pack works row-for-row.

**Conventions.**

- **Month.** An instant belongs to the month of its `*_date_key` row on
  `dim_date` (`dim_date.year`, `dim_date.month`). The calendar is exactly
  the extract's span, 2023-01-01 to 2025-12-31 (1,096 dates). The extract
  ends at midnight starting 31 December 2025, so that last date carries no
  activity and December 2025 is one day short. A journey fact has no date
  key: take its month from `entered_at`.
- **Specialty.** A patient-level event is attributed to the main specialty
  of the consultant holding the patient at the event's instant
  (`fact_consultant_allocation` interval join on `patient_id`,
  `allocated_at <= instant AND (released_at IS NULL OR instant <
  released_at)`, then `dim_consultant.main_specialty`), `unattributed` when
  no hold covers it. Families with a native specialty surface
  (`dim_procedure`, `dim_diagnostic_test`, `dim_ward`,
  `dim_outpatient_clinic`, `dim_cancer_clinic`, `dim_operating_list` all
  carry `main_specialty`) may use their own; the reference query documents
  which rule each family uses. Specialties are NHS treatment-function codes
  held as text (`'110'`, `'180'`, `'300'`, `'301'`, `'320'`, `'340'`).
- **Patient attributes as of an event** are the `dim_patient` version whose
  `[valid_from, valid_to)` window contains the event instant — never the
  current (`valid_to IS NULL`) version.
- **Targets** are literals, each defined once in a header contract comment
  with its national definition and source (a later change request converts
  them to a `VALUES` CTE).
- **Denominators** follow the metric definitions above; every exclusion is
  a stated rule, not a join accident.

### Deliberate ambiguities

The spec picks one reading. The alternatives are real, and a reviewer of a
variant query should be able to say which one it implements.

- **Readmission source of truth** — the computed 30-day window over
  discharges and admissions, or the care system's own recorded loop
  (`readmitting` in `fact_post_discharge_followup_state`). In this extract
  they give 269 vs 282; 267 readmissions are in both. The recorded loop has
  no 30-day cutoff: 15 of its 282 come more than 30 days after the
  discharge.
- **FFT denominator** — all recorded outcomes, outcomes excluding
  `no_response`, or all invitations (`fact_fft`). Three defensible rates.
- **Specialty attribution** — allocation-based vs the family's native
  dimension; they disagree whenever a patient's consultant works a
  different specialty than the ward, test, clinic or procedure involved. A
  consultant is held only by an A&E attendance, an inpatient spell or an
  operation (`fact_consultant_allocation.seized_by` says which), so under
  the allocation rule every outpatient and cancer milestone is
  `unattributed`, and a diagnostic milestone is attributed only when the
  patient happens to be in A&E or a spell (3,599 of 15,781).
- **The 4-hour clock's end for admitted patients** — the `admitted` state
  entry (chosen) vs the spell's first `ward_assignment` milestone in
  `fact_admitted_care` (a median 49 minutes later); decision-to-admit vs
  arrival-on-ward is a real NHS definitional argument.
- **Census instant** — midnight head-count vs bed-days-over-days ratio;
  they differ for same-day stays.
- **Winter** — grouping by calendar year splits each winter across two
  rows; a winter season (Nov–Mar) belongs to the year it starts
  (`CASE WHEN month >= 11 THEN year ELSE year - 1 END`).

### Known traps

- **The old all-pathway journey table is nine tables.** Each lifecycle's
  journey is its own fact: `fact_patient_intake_state`,
  `fact_ed_attendance_state`, `fact_inpatient_spell_state`,
  `fact_outpatient_pathway_state`, `fact_diagnostic_request_state`,
  `fact_cancer_pathway_state`, `fact_surgical_pathway_state`,
  `fact_post_discharge_followup_state` and `fact_fft_survey_state`. They
  share one shape (`patient_id`, `pathway`, `state`, `entered_at`,
  `left_at`), so their `UNION ALL` is the all-pathway table, and `pathway`
  says which journey each row came from. A query that reads one journey
  never needs the union.
- **Every journey but intake opens with a `NULL` state.** Each patient's
  first row in eight of the nine journeys has `state` NULL, running from
  arrival until that lifecycle first starts: 15,313 such rows per journey,
  one per patient, most of them still open at the extract's end (8,762 in
  `fact_ed_attendance_state` alone, the patients who never came to A&E).
  Counting rows, or averaging durations, without `WHERE state IS NOT NULL`
  counts patients who never entered the pathway.
- **A terminal state's interval is not a clinical duration.** A
  `discharged_home` or `admitted` row in `fact_ed_attendance_state` stays
  open (`fact_ed_attendance_state.left_at` NULL) until the patient's next
  arrival, which for 4,556 of 5,991 home discharges never comes. Time spent
  "in" a departure state is the gap between visits, not care.
- **Two different `pathway` columns.** `fact_ed_attendance_state.pathway`
  (and every journey's) holds the journey's property name,
  `state__ed_attendance`; `fact_waiting_list_deterioration.pathway` holds the
  bare lifecycle name, `cancer_pathway`, `outpatient_pathway` or
  `surgical_pathway`. Joining or filtering one against the other matches
  nothing.
- **`episode_number` is per lifecycle, not per patient journey.** It counts
  one lifecycle's runs for one patient, so the second A&E attendance and
  the second inpatient spell both carry 2 and are unrelated. Joining
  `fact_emergency_care` to `fact_admitted_care` on `(patient_id,
  episode_number)` links 2,555 pairs, 81 of them an admission *before* its
  supposed A&E arrival. The journey facts carry no `episode_number` at all.
- **No episode references another episode.** An A&E attendance that
  converts and the spell it becomes share only the patient and the clock;
  so do a discharge and its follow-up. Linking them is a temporal join (the
  `admission` milestone lands within a second of the A&E `admitted` state
  entry on all 2,555 conversions), the same technique real NHS data
  linkage uses. The other 282 spells start from a readmission, not from
  A&E. This is by construction in the emit, deliberately preserved: no
  foreign key was withheld, and none exists to withhold.
- **`dim_patient` is SCD-2: versions are not patients.** 54,741 version
  rows over 15,313 patients (up to 25 versions of one person). Each new
  version changes at least one of `dim_patient.status`,
  `dim_patient.admission_count`, `dim_patient.hai_status`,
  `dim_patient.surgical_referred` or `dim_patient.cancer_referred`; 30,570 of
  the 39,428 version transitions change `status`. `COUNT(*)` does not count
  patients; counting versions does not count status changes; `LAG` over
  `status` does.
- **The window is timestamp-grain; the day is not the version.** 12,874
  patient-days carry more than one `dim_patient` version (up to 3: a
  patient can be `in_ed` and `admitted` within one afternoon), so
  `(patient_id, valid_from_date_key)` is **not** unique. As-of joins
  compare instants (the event timestamp against `[valid_from, valid_to)`),
  and joining or deduplicating at day grain through `*_date_key` columns
  collapses real same-day versions and fans out events. There are no
  zero-length versions: the instants carry the order.
- **The current version is the tape's end, not "now".** Joining facts to
  `valid_to IS NULL` rows reads every patient's final status (mostly
  `discharged` / `op_attended` / `cancer_treatment_started`, 80 `deceased`)
  into all of history. A patient attribute at event time is the
  `[valid_from, valid_to)` as-of join, always.
- **`status = 'active'` means *between episodes*** — the patient is alive
  and under no active care — not "the row is live" and not "currently an
  inpatient".
- **Milestone facts are milestone-grain.** `COUNT(*)` on
  `fact_emergency_care` counts milestones (34,184), not attendances
  (8,546): count distinct `(patient_id, episode_number)`, or filter one
  `milestone` per episode.
- **Catalogue facts are binding-grain.** `fact_medication_administration`
  carries 5,790 rows over 2,837 spells (several medicines per
  `medication_administered` decision); its `event_id` joins
  `fact_admitted_care.event_id`, not a spell key.
- **Procedures bind twice.** `fact_procedure` carries one row per binding:
  3,342 = 1,860 planned (`pre_op_assessment`) + 1,482 performed
  (`surgery_performed`). Income over bridge rows without the milestone
  filter more than doubles (12,979,130 vs 5,753,210 in tariff).
- **Interval facts fan out.** The nine journey facts,
  `fact_consultant_allocation`, `fact_consultant_caseload`,
  `fact_patient_status` and `fact_hai_status` are interval tables: joining
  one to an event without the full three-predicate interval join (`key
  match AND event >= entered AND (exited IS NULL OR event < exited)`)
  multiplies rows.
- **Open intervals are `NULL`-ended, and that is information.** A spell
  with no discharge instant is still open at the extract's end. Dropping
  `NULL` ends from the census understates recent months; readmission and
  FDS/DM01 clocks near the extract edge are right-censored — the pack must
  state its cutoff.
- **Beds are a label, not a limit.** `dim_ward.total_beds` is the ward's
  published bed count; nothing in the trust stops a ward taking one more
  patient. On 26 ward-days the midnight census exceeds it (up to 9 patients
  on a 6-bed ward), so occupancy above 100% is data, not a join error.
  Theatres likewise: on 38 theatre-days a theatre runs more operations
  than `dim_theatre.sessions_per_day`.
- **Text that looks numeric.** `fact_consultant_caseload.caseload`,
  `dim_patient.imd_decile` and `dim_patient.comorbidity_count` are
  `VARCHAR`: cast before aggregating or comparing. Sorted as text, decile
  `'10'` lands between `'1'` and `'2'`.
- **`fact_fft_response` records changes of answer, not answers.** It is
  the patient's `fft_outcome` history, which records a value only when it
  differs from the one before. A patient surveyed twice who gives the same
  answer twice appears once: the survey journey has 2,296 outcomes
  (`responded` + `no_response` in `fact_fft_survey_state`) but the fact has
  2,192, the 104 repeats spread over 96 patients. Every response row does
  match a survey outcome's instant.
- **Three clinic books, three dimensions, one fk each.** A booking
  (`fact_booking`) names exactly one of `fact_booking.outpatient_clinic_id`,
  `fact_booking.cancer_clinic_id` or `fact_booking.operating_list_id`; the
  other two are NULL. The clinic ids are each book's own record index, 0
  to 4, so `outpatient_clinic_id = 1` and `cancer_clinic_id = 1` are
  different diaries: join each fk to its own dimension, never the three
  dimensions to each other on id.
- **Bookings and clinic events are different systems that reconcile.**
  `fact_booking` spans all three books. Its outpatient-clinic slice (4,193
  attended / 978 no-show) matches `fact_outpatient`'s `appointment_attended`
  / `appointment_dna` exactly; its cancer-clinic attendances (2,004) match
  `cancer_first_seen`; its operating-list attendances (1,482) match
  `surgery_performed`. Comparing whole-table counts across the two
  "systems" is a scope error, not a data gap.
- **A booking's slot can lie past the calendar.** `fact_booking.status` is
  the status at the extract's end, and every one of the 897 bookings still
  `confirmed` opens after it (up to 2028-10-17). `fact_booking.opening_at`
  therefore has no date key: a month spine built from it runs years past
  `dim_date`, and a join from it to `dim_date` drops exactly the waiting
  list.

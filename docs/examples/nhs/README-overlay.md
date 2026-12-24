## overview

An acute NHS hospital trust: emergency and elective patients flow from two
arrival streams (maternity patients arrive on one of their own) through A&E,
inpatient wards, outpatient clinics, diagnostics, cancer and surgical
pathways, then post-discharge follow-up and the Friends and Family Test,
competing for consultants and for three kinds of booking diary (outpatient
clinics, cancer clinics, operating lists) over three years (2023-01-01 to
the extract's end at 2025-12-31 00:00).

This warehouse is the clinical substrate for the **NHS performance pack**
teaching track. It carries every *ingredient* of a monthly trust performance
pack (the clinical milestone streams, the pathway state journeys, the
reference catalogues and tariffs) and none of the computed **metrics**: there
is no monthly A&E percentage, no readmission rate, no occupancy census, no
income summary. Those are the reference query's job, and the spec below is
what that query implements.

The exercises themselves (one canonical layered reference query, the monthly
performance pack, and the maintenance exercises against it) live in
[fabulexa_complex_queries](https://github.com/leogodin217/fabulexa_complex_queries),
which also publishes an nhs warehouse as a ready-made DuckDB file so the
track can be run without forge. **That vendored file is an older build
(base format 12) and differs from this export**: its all-pathway journey
table `fact_pathway_state` keeps its name here but its `episode_id` is
three columns (`patient_id`, `pathway_type`, `pathway_number`), its one
appointment-book dimension is three here, and its derived clock columns (minutes or hours from arrival,
referral or order) are gone, since every clock below is computed from two
instants. The mapping of its 31 table names onto this warehouse (kept or
renamed, with reasons) is the table in `dimensional.yaml`'s header.

The metric catalog descends from the retired
[nhs_sql_practice_data](https://github.com/leogodin217/nhs_sql_practice_data)
practice track, recalibrated to this warehouse. Three of that track's
documented limitations are lifted here and become material:

- **The true 4-hour standard.** The old data had no ED departure event, so
  time-to-assessment stood in as a proxy. Here the A&E journey
  (`fact_pathway_state` rows with `pathway_type = 'ed_attendance'`)
  carries both ends: 8,539 of the 8,540
  attendances reach a departure state by the extract's end, so
  arrival-to-departure is directly computable.
- **True bed occupancy.** The old track could only count assignments per bed
  (throughput). Here every stay is an interval of its own, from the bed taken
  (`fact_ward_stay.assigned_at`) to the bed freed at discharge or death
  (`fact_ward_stay.left_at`), so a real midnight census is computable for all
  2,843 stays; 31 are still in a bed at the extract's end. A ward's beds are
  its capacity: it never holds more patients than `dim_ward.total_beds`, and
  a patient who finds every bed of their specialty taken waits for one
  (`fact_specialty_queue_wait`).
- **Interval-based consultant utilisation.** Each hold of a consultant is an
  interval (`fact_consultant_allocation`, allocated to released) and each
  consultant has a capacity denominator (`dim_consultant.case_capacity`);
  `fact_consultant_caseload` is the same holds already summed per
  consultant, and it agrees with a count of open holds at every one of its
  26,047 change points.

### NHS metric catalog — definitions and national targets

Monthly, and by specialty where attribution is defined (see the spec below).
Every derivation names only tables and columns in this export. One pass
through a pathway (one attendance, one spell, one referral) is one
`(patient_id, pathway_number)` pair in a milestone fact:
`pathway_number` counts that patient's passes through that one pathway. In
`fact_pathway_state` a pass is `(patient_id, pathway_type,
pathway_number)`, and a milestone fact joins it on `(patient_id,
pathway_number)` plus the `pathway_type` its milestones belong to.

**Access and performance targets**

1. **A&E 4-hour standard** —
   [target: 78% by March 2026, 95% constitutional](https://www.england.nhs.uk/statistics/statistical-work-areas/ae-waiting-times-and-activity/).
   Per ED attendance (`fact_pathway_state` with `pathway_type =
   'ed_attendance'`): the clock runs from the `arrived` row's
   `fact_pathway_state.entered_at` to the `entered_at` of the
   `discharged_home` or `admitted` row of the same attendance: arrival to
   *departure*, the real standard. The `ed_arrival` milestone's
   `fact_emergency_care.occurred_at` is the same arrival instant on all
   8,540 attendances. Over the whole extract 98.2% of attendances depart
   within four hours (median 113 minutes, longest 7.5 hours). The
   `ed_assessment` milestone is the old track's proxy, **not** the standard's
   endpoint.

   ```sql
   -- on the dimensional.yaml export
   WITH attendance AS (
       SELECT patient_id, pathway_number,
              min(entered_at) FILTER (WHERE state = 'arrived') AS arrived_at,
              min(entered_at) FILTER (
                  WHERE state IN ('discharged_home', 'admitted')) AS departed_at
       FROM fact_pathway_state
       WHERE pathway_type = 'ed_attendance'
       GROUP BY patient_id, pathway_number
   )
   SELECT count(*) AS attendances,
          count(departed_at) AS departed,
          round(100.0 * count(*) FILTER (
              WHERE departed_at - arrived_at <= INTERVAL 4 HOUR)
              / count(departed_at), 1) AS within_4h_pct
   FROM attendance;
   ```

   Result:

   | attendances | departed | within_4h_pct |
   |---:|---:|---:|
   | 8,540 | 8,539 | 98.2 |

2. **Cancer 28-day Faster Diagnosis Standard** —
   [target: 75%, rising to 80% by March 2026](https://www.england.nhs.uk/statistics/statistical-work-areas/cancer-waiting-times/).
   Per cancer referral (`fact_cancer_pathway`): the `cancer_referral`
   milestone's `occurred_at` to the `cancer_diagnosis_confirmed` milestone's
   (28 days). There are 2,346 referrals; 2,270 reach a confirmed diagnosis,
   and only 36.3% of those within 28 days. The 62-day standard runs from the
   same referral to the first treatment. That is not a milestone: it is the
   `entered_at` of the state `treatment_started` in `fact_pathway_state`
   (`pathway_type = 'cancer_pathway'`, joined on `patient_id` and
   `pathway_number`), and 2,213 of the 2,346 referrals reach it. The decision
   to treat (`cancer_treatment_decision`) starts the 31-day standard instead,
   which ends at the same treatment. The two-week wait, from the referral to
   `cancer_first_seen` (14 days), was
   [retired as a standard on 1 October 2023](https://www.england.nhs.uk/wp-content/uploads/2023/08/PRN00654ii-changes-to-cancer-waiting-times-standards-from-1-october-2023-letter.pdf),
   inside this data's years.
3. **Diagnostic 6-week wait (DM01)** —
   [target: ≥99% within 42 days](https://www.england.nhs.uk/statistics/statistical-work-areas/diagnostics-waiting-times-and-activity/monthly-diagnostics-waiting-times-and-activity/).
   Per diagnostic request (`fact_diagnostics`): `diagnostic_ordered` to
   `diagnostic_performed`. A request ordered but never performed (5 of 5,295
   at the extract's end) is still waiting: it stays in the denominator. The
   modality is `dim_diagnostic_test.test_type`, reached through
   `fact_diagnostic_test` on `event_id`.

**Quality and outcome measures**

4. **30-day emergency readmission rate** —
   [benchmark: 12–14%](https://digital.nhs.uk/data-and-information/publications/statistical/compendium-emergency-readmissions/current).
   A discharge is an `inpatient_discharged` row's `entered_at` in
   `fact_pathway_state` (`pathway_type = 'inpatient_spell'`); a readmission
   is the same patient's next `admission` milestone in `fact_admitted_care`
   within 30 days (279 of 2,736 discharges). The care system also records
   its own loop: `fact_post_discharge` checks resolve through the
   post_discharge_followup journey's `readmitting` state in
   `fact_pathway_state` (293 rows). The two disagree by design (see the
   ambiguities).
5. **In-hospital mortality** —
   [context for SHMI / HSMR](https://digital.nhs.uk/data-and-information/publications/statistical/shmi).
   A death is a `fact_patient_status` interval with status `deceased` (76),
   equivalently the spell journey's `deceased` state. Crude rate = deaths
   over admissions (2,843 `admission` milestones); `dim_patient.comorbidity_count`
   and `dim_patient.frailty_band` are the casemix-stratification material
   the SHMI discussion needs.
6. **Delayed Transfer of Care (DTOC) delay** —
   [discontinued Feb 2020](https://www.england.nhs.uk/statistics/statistical-work-areas/delayed-transfers-of-care/);
   successor: [Discharge Delays](https://www.england.nhs.uk/statistics/statistical-work-areas/discharge-delays/acute-discharge-situation-report/).
   Per spell: the gap from the `medically_fit` row's `entered_at` in
   `fact_pathway_state` (`pathway_type = 'inpatient_spell'`) to the next
   `inpatient_discharged` (or `deceased`) row's of the same spell (median
   2.3 days). `dtoc_assessment` milestones in
   `fact_admitted_care` mark the formal assessments along the wait.
7. **Friends and Family Test recommendation rate** —
   [national positive rate typically ~85–90%](https://www.england.nhs.uk/fft/friends-and-family-test-data/).
   Outcomes on `fact_fft_response.outcome` (`very_good` … `very_poor`,
   `no_response`); invitations on `fact_fft` (1,866). Recommend rate =
   (`very_good` + `good`) over the chosen denominator (see the ambiguities,
   and the trap on how answers are recorded).

**Capacity, income and inequality**

8. **Bed occupancy vs the 85% standard** — NHS guidance treats sustained
   occupancy above 85% as a risk marker (infection, cancellations, handover
   delays). True midnight census: a stay occupies its bed from
   `fact_ward_stay.assigned_at` to `fact_ward_stay.left_at` (NULL while the
   patient is still in it). Count stays open at each `dim_date.date`
   midnight per ward against `dim_ward.total_beds`. Over the extract the
   trust runs at 25.9% of its 75 beds; 57 ward-days are above 85%, 23 of
   them full, and none is ever over (see the bed checks below).

   ```sql
   -- on the dimensional.yaml export
   SELECT w.ward_id, d.date,
          count(s.ward_id) AS occupied, w.total_beds,
          round(100.0 * count(s.ward_id) / w.total_beds, 1) AS occupancy_pct
   FROM dim_ward w
   CROSS JOIN dim_date d
   LEFT JOIN fact_ward_stay s
          ON s.ward_id = w.ward_id
         AND s.assigned_at <= CAST(d.date AS TIMESTAMP)
         AND (s.left_at IS NULL OR s.left_at > CAST(d.date AS TIMESTAMP))
   GROUP BY w.ward_id, d.date, w.total_beds
   ORDER BY occupancy_pct DESC, d.date, w.ward_id
   LIMIT 20;
   ```

   Result:

   | ward_id | date | occupied | total_beds | occupancy_pct |
   |---|---|---:|---:|---:|
   | WARD_002 | 2024-08-12 | 8 | 8 | 100.0 |
   | WARD_002 | 2024-08-13 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-26 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-27 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-06-06 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-08 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-12-08 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-09 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-10 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-11 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-12-11 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-12 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-12-12 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-13 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-12-13 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-14 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-12-14 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-15 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-12-15 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-12-16 | 8 | 8 | 100.0 |

9. **Theatre utilisation** — `fact_theatre_session` rows per theatre per
   `fact_theatre_session.used_date_key` against
   `dim_theatre.sessions_per_day`.
10. **Casemix income** — `dim_procedure.tariff` × performed procedures:
    `fact_surgical_pathway.procedure_id` joined to `dim_procedure`, keeping
    `milestone = 'surgery_performed'` only (see the traps).
11. **Bed-day cost** — stay-interval days (`assigned_at` to `left_at`, or
    the extract's end) × `dim_ward.cost_per_bed_day`.
12. **Inequalities stratification** — `dim_patient.imd_decile` (1 most
    deprived … 10 least), quintile = `ceil(imd_decile / 2.0)`.
    The decile is constant per patient, but read it through the as-of join
    like any other patient attribute: uniformity is what keeps the join
    honest.
13. **Consultant utilisation** — per consultant, time-weighted
    `CAST(caseload AS INTEGER)` over `fact_consultant_caseload` intervals
    (`entered_at` to `exited_at`, or the extract's end) against
    `dim_consultant.case_capacity`. Over the extract the 33 consultants run
    at 13.5% of capacity. A patient gets a consultant picked at random among
    the free ones of the specialty, so one consultant can be full while the
    others are free: consultants of six of the seven specialties reach
    their capacity at some point (533 caseload intervals at it, 425 of them
    in specialty 300, whose five consultants carry one or two patients
    each). A consultant at capacity is not a wait: a patient queues only
    when every consultant of the specialty is full, and that happens only
    in specialty 300 (see the waits below).

### Performance pack spec — the reference query's shape

One row per **month × specialty × metric**. The pack is a single `WITH`
chain, strictly layered: base extracts → conforming CTEs → one CTE family
per metric — each independently SELECT-able — → assembly on the list of
months → final presentation. The final SELECT's key (month, specialty,
metric) is unique, so set-diff verification against a known-good pack works row-for-row.

**Conventions.**

- **Month.** An instant belongs to the month of its `*_date_key` row on
  `dim_date` (`dim_date.year`, `dim_date.month`). The calendar is exactly
  the extract's span, 2023-01-01 to 2025-12-31 (1,096 dates). The extract
  ends at midnight starting 31 December 2025, so that last date carries no
  activity and December 2025 is one day short. A journey row's month is
  its `fact_pathway_state.entered_date_key`.
- **Specialty.** A patient-level event is attributed to the main specialty
  of the consultant holding the patient at the event's instant
  (`fact_consultant_allocation` interval join on `patient_id`,
  `allocated_at <= instant AND (released_at IS NULL OR instant <
  released_at)`, then `dim_consultant.main_specialty`), `unattributed` when
  no hold covers it. Families with a native specialty surface
  (`dim_procedure`, `dim_diagnostic_test`, `dim_ward`,
  `dim_outpatient_clinic`, `dim_cancer_clinic`, `dim_operating_list`,
  `dim_specialty_queue` all carry `main_specialty`) may use their own; the reference query documents
  which rule each family uses. Specialties are NHS treatment-function codes
  held as text (`'110'`, `'180'`, `'300'`, `'301'`, `'320'`, `'340'`,
  `'501'`). Obstetrics (`'501'`) has consultants and a
  consultant queue but no ward, clinic or operating list of its own: its
  patients' beds, clinics and operating lists are general medicine's (`'300'`).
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
  (`readmitting` on the post_discharge_followup rows of
  `fact_pathway_state`). In this extract they give 279 vs 293; 277 readmissions are in both. The recorded loop has
  no 30-day cutoff: 16 of its 293 come more than 30 days after the
  discharge.
- **FFT denominator** — all recorded outcomes, outcomes excluding
  `no_response`, or all invitations (`fact_fft`). Three defensible rates.
- **Specialty attribution** — allocation-based vs the family's native
  dimension; they disagree whenever a patient's consultant works a
  different specialty than the ward, test, clinic or procedure involved. A
  consultant is held only by an A&E attendance, an inpatient spell or an
  operation (`fact_consultant_allocation.allocation_reason` says which), so under
  the allocation rule every outpatient and cancer milestone is
  `unattributed`, and a diagnostic milestone is attributed only when the
  patient happens to be in A&E or a spell (3,616 of 15,872).
- **The 4-hour clock's end for admitted patients** — the `admitted` state
  entry (chosen) vs the spell's first `ward_assignment` milestone in
  `fact_admitted_care` (a median 49 minutes later: admission triage and any wait for a bed);
  decision-to-admit vs
  arrival-on-ward is a real NHS definitional argument.
- **Census instant** — midnight head-count vs bed-days-over-days ratio: over
  the extract, 25.9% of the beds against 25.4%. They differ here because of
  the hour patients leave. About three quarters of the stays that end do so
  between 08:00 and 09:00, and the beds fill again through the day and the
  night, so midnight finds more of them taken than the average hour does. A
  stay that starts and ends on one day would also set them apart, since no
  midnight counts it; there is none in this extract.
- **Winter** — grouping by calendar year splits each winter across two
  rows; a winter season (Nov–Mar) belongs to the year it starts
  (`CASE WHEN month >= 11 THEN year ELSE year - 1 END`).

### Beds: three queries that return nothing

A bed is a unit of its ward's capacity: `dim_ward.total_beds` is both the
estate's bed count and the most patients the ward can hold at once. A spell
takes a bed when one is free on a ward of its specialty (or waits for one,
see `fact_specialty_queue_wait`) and keeps it to discharge or death:
`fact_ward_stay` is one row per bed held, `fact_ward_stay.assigned_at` to
`fact_ward_stay.left_at` (NULL while the patient is still in the bed at the
extract's end). Each query below states an invariant as the rows that would
break it, so on this export each returns nothing.

No ward is ever over its beds. Occupancy changes only when a stay starts or
ends; at an instant where one patient leaves and another arrives, the leaver
is counted out first.

```sql
-- on the dimensional.yaml export
-- expect: no rows
WITH edges AS (
    SELECT ward_id, assigned_at AS instant, 1 AS delta FROM fact_ward_stay
    UNION ALL
    SELECT ward_id, left_at, -1 FROM fact_ward_stay WHERE left_at IS NOT NULL
),
occupancy AS (
    SELECT ward_id, instant,
           SUM(delta) OVER (PARTITION BY ward_id ORDER BY instant, delta
                            ROWS UNBOUNDED PRECEDING) AS occupied
    FROM edges
)
SELECT o.ward_id, o.instant, o.occupied, w.total_beds
FROM occupancy o JOIN dim_ward w USING (ward_id)
WHERE o.occupied > w.total_beds;
```

A stay names no clinical event, but every stay starts at its spell's
`ward_assignment` milestone: the same patient, the same instant. No stay
lacks one:

```sql
-- on the dimensional.yaml export
-- expect: no rows
SELECT s.ward_id, s.sequence_number, s.patient_id, s.assigned_at
FROM fact_ward_stay s
WHERE NOT EXISTS (
    SELECT 1 FROM fact_admitted_care m
    WHERE m.milestone = 'ward_assignment'
      AND m.patient_id = s.patient_id
      AND m.occurred_at = s.assigned_at
);
```

and no `ward_assignment` milestone lacks its stay:

```sql
-- on the dimensional.yaml export
-- expect: no rows
SELECT m.event_id, m.patient_id, m.occurred_at
FROM fact_admitted_care m
WHERE m.milestone = 'ward_assignment'
  AND NOT EXISTS (
    SELECT 1 FROM fact_ward_stay s
    WHERE s.patient_id = m.patient_id AND s.assigned_at = m.occurred_at
);
```

Together they are the join that links a stay to its spell's care: on
`patient_id` and `fact_ward_stay.assigned_at = fact_admitted_care.occurred_at`
(2,843 stays, 2,843 `ward_assignment` milestones, one each).

### Waiting for a bed or a consultant

The consultants of a specialty share one queue, and so do its wards
(`dim_specialty_queue`: 12 queues, `dim_specialty_queue.waiting_for` saying which
resource). A patient who finds every consultant or every bed of their
specialty taken waits in that queue, sickest first, and
`fact_specialty_queue_wait` is one row per wait, `enqueued_at` to `left_at`
(when the patient gets one of them). Each wait ends at the instant its hold
starts: the 9 bed waits at their `fact_ward_stay.assigned_at`, the 33
consultant waits at their
`fact_consultant_allocation.allocated_at`, with the same `allocation_reason`.
A wait can also end without a hold, three ways: the patient gives up (their
patience runs out), is turned away, or leaves the queue on their own (a
transition of their own, or a discharge or death that ends the record). Such a
wait's `left_at` is not the start of any stay or allocation, and the patient's
next state, entered at that instant, tells which. Here none did: every one of
the 42 waits ends at its hold.

There are only 42 waits in three years, and only half of them are winter
pressure: 21 start between November and March. The biggest run of
consultant waits is April 2024 (14), and the bed waits all fall in
December 2025.

```sql
-- on the dimensional.yaml export
SELECT q.waiting_for, q.main_specialty, w.allocation_reason,
       count(*) AS waits,
       round(median(epoch(w.left_at - w.enqueued_at)) / 3600, 1) AS median_hours,
       round(max(epoch(w.left_at - w.enqueued_at)) / 3600, 1) AS longest_hours,
       count(*) FILTER (WHERE d.month >= 11 OR d.month <= 3) AS winter_waits
FROM fact_specialty_queue_wait w
JOIN dim_specialty_queue q USING (specialty_queue_id)
JOIN dim_date d ON d.date_key = w.enqueued_date_key
GROUP BY ALL
ORDER BY waits DESC;
```

Result:

| waiting_for | main_specialty | allocation_reason | waits | median_hours | longest_hours | winter_waits |
|---|---|---|---:|---:|---:|---:|
| consultant | 300 | inpatient_admission | 23 | 24.2 | 94.4 | 9 |
| consultant | 300 | operation | 10 | 62.0 | 92.0 | 3 |
| ward | 340 | ward_bed | 9 | 30.8 | 83.9 | 9 |

Specialty 300's consultants make 33 of the waits: 23 admitted patients
waiting to be triaged in (a median 24.2 hours, the longest 94.4) and 10 on
the day of surgery (median 62.0, longest 92.0). The 9 bed waits are all on
specialty 340's wards (median 30.8 hours). `fact_specialty_queue_wait.acquired_delay_ns`
is how much longer the patient waited once the consultant or the bed was
theirs, in nanoseconds (BIGINT; divide by 60e9 for minutes): 46.1 minutes on
average on the admission waits, 0 on the others. It is not in minutes because no
admission wait's delay is a whole number of them.

### Known traps

- **One journey table over nine pathways.** `fact_pathway_state` holds
  every pathway's state intervals (187,135 rows); `pathway_type` says which
  one a row belongs to. A query that reads one journey filters it:
  `WHERE pathway_type = 'ed_attendance'`. A patient who never entered a
  pathway has no rows for it, so counting rows or averaging durations per
  `pathway_type` counts only patients who entered. One row is one state
  interval of one pass, so the key is unique:

  ```sql
  -- on the dimensional.yaml export
  -- expect: no rows
  SELECT patient_id, pathway_type, pathway_number, entered_at, count(*)
  FROM fact_pathway_state
  GROUP BY ALL
  HAVING count(*) > 1;
  ```
- **A restart is a new row.** A row ends when the state changes or when the
  pathway starts again: the next pass's first row opens with
  `fact_pathway_state.pathway_number` one higher. Group a journey by
  `(patient_id, pathway_type, pathway_number)`, never by `state` alone.
- **A terminal state's interval is not a clinical duration.** A
  `discharged_home` or `admitted` row of the ed_attendance journey stays
  open (`fact_pathway_state.exited_at` NULL) until the patient's next
  arrival, which for 4,566 of 5,989 home discharges never comes. Time spent
  "in" a departure state is the gap between visits, not care.
- **Two `pathway` columns, one vocabulary.**
  `fact_pathway_state.pathway_type` and
  `fact_waiting_list_deterioration.pathway` both hold the bare pathway
  name (`ed_attendance`, `cancer_pathway`, ...), so a deterioration joins
  its journey on `(patient_id, pathway_number)` and `pathway_type =
  pathway`.
- **`pathway_number` is per pathway, not per patient.** It counts one
  patient's passes through one pathway, so the second A&E attendance and
  the second inpatient spell both carry 2 and are unrelated. Joining
  `fact_emergency_care` to `fact_admitted_care` on `(patient_id,
  pathway_number)` links 2,550 pairs, 81 of them an admission *before* its
  supposed A&E arrival. A join to `fact_pathway_state` on `(patient_id,
  pathway_number)` needs its `pathway_type` too.
- **No pass references another pass.** An A&E attendance that
  converts and the spell it becomes share only the patient and the clock;
  so do a discharge and its follow-up. Linking them is a temporal join (the
  `admission` milestone lands within a second of the A&E `admitted` state
  entry on all 2,550 conversions), the same technique real NHS data
  linkage uses. The other 293 spells start from a readmission, not from
  A&E. This is by construction in the data, deliberately preserved: no
  foreign key was withheld, and none exists to withhold.
- **`dim_patient` is SCD-2: versions are not patients.** 51,209 version
  rows over 15,359 patients (up to 24 versions of one person). Each new
  version changes at least one of `dim_patient.status`,
  `dim_patient.admission_count`, `dim_patient.hai_status`,
  `dim_patient.surgical_referred` or `dim_patient.cancer_referred`; 31,255 of
  the 35,850 version transitions change `status`. `COUNT(*)` does not count
  patients; counting versions does not count status changes; `LAG` over
  `status` does.
- **The window is timestamp-grain; the day is not the version.** 12,281
  patient-days carry more than one `dim_patient` version (up to 3: a
  patient can be `in_ed` and `admitted` within one afternoon), so
  `(patient_id, valid_from_date_key)` is **not** unique. As-of joins
  compare instants (the event timestamp against `[valid_from, valid_to)`),
  and joining or deduplicating at day grain through `*_date_key` columns
  collapses real same-day versions and fans out events. There are no
  zero-length versions: the instants carry the order.
- **The current version is the end of the data, not "now".** Joining facts
  to `valid_to IS NULL` rows reads every patient's final status (mostly
  `discharged` / `op_attended` / `cancer_treatment_started`, 76 `deceased`)
  into all of history. A patient attribute at event time is the
  `[valid_from, valid_to)` as-of join, always.
- **`status = 'active'` means *no result yet*.** It is every patient's first
  status, held from arrival until something replaces it: triage in A&E for an
  emergency (`in_ed`), and for the others the clinic appointment kept or
  missed, the review after an operation or the start of cancer treatment. No
  patient goes back to it. It is not "the row is live", not "currently an
  inpatient", and not "under no care": a patient waiting for an operation is
  `active`.
- **Milestone facts are milestone-grain.** `COUNT(*)` on
  `fact_emergency_care` counts milestones (34,159), not attendances
  (8,540): count distinct `(patient_id, pathway_number)`, or filter one
  `milestone` per pass.
- **An operation is two milestone rows.** Each operation records two
  `surgery_performed` events at one instant, one naming the procedure
  (`fact_procedure`) and one the theatre (`fact_theatre_session`), and each
  pre-op assessment two `pre_op_assessment` events: 3,494
  `surgery_performed` rows are 1,747 operations. Count distinct
  `(patient_id, pathway_number)` for operations. The filled key tells the
  pair apart: an operation's theatre row has
  `fact_surgical_pathway.theatre_id` (1,747), its procedure row
  `fact_surgical_pathway.procedure_id` (1,747); a pre-op assessment's
  procedure pick has `procedure_id` (1,876), the assessment itself neither
  (1,876). `surgeon_assigned` and `recovery_started` rows fill neither.
- **Catalogue facts are one row per item used.**
  `fact_medication_administration` carries 5,889 rows over 2,843 spells (several medicines per
  `medication_administered` event); its `event_id` joins
  `fact_admitted_care.event_id`, not a spell key. `dim_clinical_event` is
  there to carry each event's own number, the one the app database uses, to
  all the care facts.
- **A procedure is named twice.** `fact_procedure` carries one row per naming:
  3,623 = 1,876 planned (`pre_op_assessment`) + 1,747 performed
  (`surgery_performed`). Income over bridge rows without the milestone
  filter more than doubles (15,574,960 vs 7,460,780 in tariff). The same
  holds for `fact_surgical_pathway.procedure_id`: it is filled on the
  pre-op's procedure pick as well as on the operation's procedure row, so
  keep `milestone = 'surgery_performed'`.
- **Interval facts fan out.** `fact_pathway_state`,
  `fact_ward_stay`, `fact_consultant_allocation`, `fact_consultant_caseload`,
  `fact_specialty_queue_wait`, `fact_patient_status` and `fact_hai_status`
  are interval tables: joining
  one to an event without the full three-predicate interval join (`key
  match AND event >= entered AND (exited IS NULL OR event < exited)`)
  multiplies rows.
- **Open intervals are `NULL`-ended, and that is information.** A stay
  with no `fact_ward_stay.left_at` is still in its bed at the extract's end. Dropping
  `NULL` ends from the census understates recent months; readmission and
  FDS/DM01 clocks near the extract edge are right-censored — the pack must
  state its cutoff.
- **Theatre sessions are a published figure, not a cap.** Unlike a ward's
  beds, nothing holds a theatre to `dim_theatre.sessions_per_day`. In this
  extract no theatre-day goes over it (THTR_001 reaches its 2 on 69
  days, the others never), so utilisation tops out at 100%; that is how
  the operations fell, not a limit the data enforces, so a utilisation
  query must not cap at 100% or treat a figure above it as an error.
- **Text that looks numeric.** `dim_patient.comorbidity_count` is `VARCHAR`,
  because its top band is `4_plus`: do not average it.
- **`fact_fft_response` records changes of answer, not answers.** It is
  the patient's `fft_outcome` history, which records a value only when it
  differs from the one before. Here every patient is invited once (1,866
  invitations, 1,866 patients), so each answer is a change and the counts
  agree: the survey journey has 1,861 outcomes (`responded` +
  `no_response` on the fft_survey rows of `fact_pathway_state`) and the
  fact has 1,861, each at a survey outcome's instant; the other 5
  invitations have no outcome yet at the extract's end. Do not read the
  agreement as one row per answer: were a patient surveyed again and gave
  the same answer, the repeat would leave no row.
- **Three clinic books, three dimensions, one fk each.** A booking
  (`fact_booking`) names exactly one of `fact_booking.outpatient_clinic_id`,
  `fact_booking.cancer_clinic_id` or `fact_booking.operating_list_id`; the
  other two are NULL. The clinic ids are each book's own record index, 0
  to 4, so `outpatient_clinic_id = 1` and `cancer_clinic_id = 1` are
  different diaries: join each fk to its own dimension, never the three
  dimensions to each other on id.
- **Bookings and clinic events are different systems that reconcile.**
  `fact_booking` spans all three books. Its outpatient-clinic slice (4,323
  attended / 1,012 no-show) matches `fact_outpatient`'s `appointment_attended`
  / `appointment_dna` exactly; its cancer-clinic attendances (2,319) match
  `cancer_first_seen`; its operating-list attendances (1,747) match the
  operations (distinct `surgery_performed` passes, see above). Comparing whole-table counts across the two
  "systems" is a scope error, not a data gap.
- **Respiratory medicine's extra sessions are in no table.** Specialty 340
  runs extra cancer clinics and operating lists from 2023-04-01 and extra
  outpatient clinics from 2023-08-01, to the end of the data, and its booking
  waits shorten in the months after each, until a winter lengthens them again.
  The tables show the shorter waits and not the cause: a query over
  `fact_booking` finds the change, this line dates it.
- **A booking's slot can lie past the calendar.** `fact_booking.status` is
  the status at the extract's end, and every one of the 179 bookings still
  `confirmed` opens after it (up to 2026-07-07). `fact_booking.opening_at`
  therefore has no date key: a list of months built from it runs months past
  `dim_date`, and a join from it to `dim_date` drops 174 of the 179. The
  other 5 open on 2025-12-31, the calendar's last day.

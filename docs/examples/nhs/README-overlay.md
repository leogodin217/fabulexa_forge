## overview

An acute NHS hospital trust: emergency and elective patients flow from a
single arrivals stream through A&E, inpatient wards, outpatient clinics,
diagnostics, cancer and surgical pathways, then post-discharge follow-up and
the Friends and Family Test, competing for consultants and for three kinds of
booking diary (outpatient clinics, cancer clinics, operating lists) over
three years (2023-01-01 to the extract's end at 2025-12-31 00:00).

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
three columns (`patient_id`, `pathway_type`, `episode_number`), its one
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
  carries both ends: 8,627 of the 8,629
  attendances reach a departure state by the extract's end, so
  arrival-to-departure is directly computable.
- **True bed occupancy.** The old track could only count assignments per bed
  (throughput). Here every stay is an interval of its own, from the bed taken
  (`fact_ward_stay.assigned_at`) to the bed freed at discharge or death
  (`fact_ward_stay.left_at`), so a real midnight census is computable for all
  2,864 stays; 19 are still in a bed at the extract's end. A ward's beds are
  its capacity: it never holds more patients than `dim_ward.total_beds`, and
  a patient who finds every bed of their specialty taken waits for one
  (`fact_specialty_queue_wait`).
- **Interval-based consultant utilisation.** Each hold of a consultant is an
  interval (`fact_consultant_allocation`, allocated to released) and each
  consultant has a capacity denominator (`dim_consultant.case_capacity`);
  `fact_consultant_caseload` is the same holds already summed per
  consultant, and it agrees with a count of open holds at every one of its
  25,808 change points.

### NHS metric catalog — definitions and national targets

Monthly, and by specialty where attribution is defined (see the spec below).
Every derivation names only tables and columns in this export. An
"episode" of a milestone fact is one `(patient_id, episode_number)` pair:
`episode_number` counts the runs of that one lifecycle for that patient. In
`fact_pathway_state` an episode is `(patient_id, pathway_type,
episode_number)`, and a milestone fact joins it on `(patient_id,
episode_number)` plus the `pathway_type` its milestones belong to.

**Access and performance targets**

1. **A&E 4-hour standard** —
   [target: 78% by March 2026, 95% constitutional](https://www.england.nhs.uk/statistics/statistical-work-areas/ae-waiting-times-and-activity/).
   Per ED attendance (`fact_pathway_state` with `pathway_type =
   'ed_attendance'`): the clock runs from the `arrived` row's
   `fact_pathway_state.entered_at` to the `entered_at` of the
   `discharged_home` or `admitted` row of the same episode: arrival to
   *departure*, the real standard. The `ed_arrival` milestone's
   `fact_emergency_care.occurred_at` is the same arrival instant on all
   8,629 attendances. Over the whole extract 98.3% of attendances depart
   within four hours (median 113 minutes, longest 7.5 hours). The
   `ed_assessment` milestone is the old track's proxy, **not** the standard's
   endpoint.

   ```sql
   -- on the dimensional.yaml export
   WITH attendance AS (
       SELECT patient_id, episode_number,
              min(entered_at) FILTER (WHERE state = 'arrived') AS arrived_at,
              min(entered_at) FILTER (
                  WHERE state IN ('discharged_home', 'admitted')) AS departed_at
       FROM fact_pathway_state
       WHERE pathway_type = 'ed_attendance'
       GROUP BY patient_id, episode_number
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
   | 8,629 | 8,627 | 98.3 |

2. **Cancer 28-day Faster Diagnosis Standard** —
   [target: 75%, rising to 80% by March 2026](https://www.england.nhs.uk/statistics/statistical-work-areas/cancer-waiting-times/).
   Per cancer episode (`fact_cancer_pathway`): the `cancer_referral`
   milestone's `occurred_at` to the `cancer_diagnosis_confirmed` milestone's
   (28 days). The same pair of instants reads the two-week-wait first-seen
   standard (`cancer_first_seen`, 14 days) and the 62-day standard
   (`cancer_treatment_decision`, 62 days). There are 2,375 referrals; 1,981
   reach a confirmed diagnosis, and only 39.4% of those within 28 days.
3. **Diagnostic 6-week wait (DM01)** —
   [target: ≥99% within 42 days](https://www.england.nhs.uk/statistics/statistical-work-areas/diagnostics-waiting-times-and-activity/monthly-diagnostics-waiting-times-and-activity/).
   Per diagnostic episode (`fact_diagnostics`): `diagnostic_ordered` to
   `diagnostic_performed`. A request ordered but never performed (3 of 5,322
   at the extract's end) is still waiting: it stays in the denominator. The
   modality is `dim_diagnostic_test.test_type`, reached through
   `fact_diagnostic_test` on `event_id`.

**Quality and outcome measures**

4. **30-day emergency readmission rate** —
   [benchmark: 12–14%](https://digital.nhs.uk/data-and-information/publications/statistical/compendium-emergency-readmissions/current).
   A discharge is an `inpatient_discharged` row's `entered_at` in
   `fact_pathway_state` (`pathway_type = 'inpatient_spell'`); a readmission
   is the same patient's next `admission` milestone in `fact_admitted_care`
   within 30 days (272 of 2,761 discharges). The care system also records
   its own loop: `fact_post_discharge` checks resolve through the
   post_discharge_followup journey's `readmitting` state in
   `fact_pathway_state` (286 rows). The two disagree by design (see the
   ambiguities).
5. **In-hospital mortality** —
   [context for SHMI / HSMR](https://digital.nhs.uk/data-and-information/publications/statistical/shmi).
   A death is a `fact_patient_status` interval with status `deceased` (84),
   equivalently the spell journey's `deceased` state. Crude rate = deaths
   over admissions (2,864 `admission` milestones); `dim_patient.comorbidity_count`
   and `dim_patient.frailty_band` are the casemix-stratification material
   the SHMI discussion needs.
6. **Delayed Transfer of Care (DTOC) delay** —
   [discontinued Feb 2020](https://www.england.nhs.uk/statistics/statistical-work-areas/delayed-transfers-of-care/);
   successor: [Discharge Delays](https://www.england.nhs.uk/statistics/statistical-work-areas/discharge-delays/acute-discharge-situation-report/).
   Per spell: the gap from the `medically_fit` row's `entered_at` in
   `fact_pathway_state` (`pathway_type = 'inpatient_spell'`) to the next
   `inpatient_discharged` (or `deceased`) row's of the same episode (median
   2.3 days). `dtoc_assessment` milestones in
   `fact_admitted_care` mark the formal assessments along the wait.
7. **Friends and Family Test recommendation rate** —
   [national positive rate typically ~85–90%](https://www.england.nhs.uk/fft/friends-and-family-test-data/).
   Outcomes on `fact_fft_response.outcome` (`very_good` … `very_poor`,
   `no_response`); invitations on `fact_fft` (2,338). Recommend rate =
   (`very_good` + `good`) over the chosen denominator (see the ambiguities,
   and the trap on repeated answers).

**Capacity, income and inequality**

8. **Bed occupancy vs the 85% standard** — NHS guidance treats sustained
   occupancy above 85% as a risk marker (infection, cancellations, handover
   delays). True midnight census: a stay occupies its bed from
   `fact_ward_stay.assigned_at` to `fact_ward_stay.left_at` (NULL while the
   patient is still in it). Count stays open at each `dim_date.date`
   midnight per ward against `dim_ward.total_beds`. Over the extract the
   trust runs at 26.0% of its 75 beds; 35 ward-days are above 85%, 13 of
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
   | WARD_002 | 2025-01-11 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-12 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-01-12 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-13 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-01-13 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-17 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-01-17 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-18 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-01-18 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-19 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-01-19 | 8 | 8 | 100.0 |
   | WARD_002 | 2025-01-20 | 8 | 8 | 100.0 |
   | WARD_006 | 2025-01-20 | 8 | 8 | 100.0 |
   | WARD_002 | 2024-04-12 | 7 | 8 | 87.5 |
   | WARD_002 | 2024-04-15 | 7 | 8 | 87.5 |
   | WARD_002 | 2024-06-03 | 7 | 8 | 87.5 |
   | WARD_002 | 2025-01-06 | 7 | 8 | 87.5 |
   | WARD_006 | 2025-01-11 | 7 | 8 | 87.5 |
   | WARD_002 | 2025-01-14 | 7 | 8 | 87.5 |
   | WARD_006 | 2025-01-14 | 7 | 8 | 87.5 |

9. **Theatre utilisation** — `fact_theatre_session` rows per theatre per
   `fact_theatre_session.used_date_key` against
   `dim_theatre.sessions_per_day`.
10. **Casemix income** — `dim_procedure.tariff` × performed procedures:
    `fact_surgical_pathway.procedure_id` joined to `dim_procedure`, keeping
    `milestone = 'surgery_performed'` only (see the traps).
11. **Bed-day cost** — stay-interval days (`assigned_at` to `left_at`, or
    the extract's end) × `dim_ward.cost_per_bed_day`.
12. **Inequalities stratification** — `dim_patient.imd_decile` (1 most
    deprived … 10 least), quintile = `ceil(CAST(imd_decile AS INTEGER) / 2.0)`.
    The decile is constant per patient, but read it through the as-of join
    like any other patient attribute: uniformity is what keeps the join
    honest.
13. **Consultant utilisation** — per consultant, time-weighted
    `CAST(caseload AS INTEGER)` over `fact_consultant_caseload` intervals
    (`entered_at` to `exited_at`, or the extract's end) against
    `dim_consultant.case_capacity`. Over the extract the 30 consultants run
    at 14.1% of capacity. The five consultants of specialty 300 reach their
    capacity (391 caseload intervals at it), and those are the instants
    patients queue for a consultant (see the waits below).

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
  (`readmitting` on the post_discharge_followup rows of
  `fact_pathway_state`). In this extract they give 272 vs 286; 271 readmissions are in both. The recorded loop has
  no 30-day cutoff: 15 of its 286 come more than 30 days after the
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
  patient happens to be in A&E or a spell (3,620 of 15,959).
- **The 4-hour clock's end for admitted patients** — the `admitted` state
  entry (chosen) vs the spell's first `ward_assignment` milestone in
  `fact_admitted_care` (a median 49 minutes later: admission triage and any wait for a bed);
  decision-to-admit vs
  arrival-on-ward is a real NHS definitional argument.
- **Census instant** — midnight head-count vs bed-days-over-days ratio;
  they differ for same-day stays.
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

A stay names no decision, but every stay starts at its spell's
`ward_assignment` milestone: the same patient, the same instant. No stay
lacks one:

```sql
-- on the dimensional.yaml export
-- expect: no rows
SELECT s.ward_id, s.join_index, s.patient_id, s.assigned_at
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
(2,864 stays, 2,864 `ward_assignment` milestones, one each).

### Waiting for a bed or a consultant

The consultants of a specialty share one queue, and so do its wards
(`dim_specialty_queue`: 11 queues, `dim_specialty_queue.serves` saying which
resource). A patient who finds every consultant or every bed of their
specialty taken waits in that queue, sickest first, and
`fact_specialty_queue_wait` is one row per wait, `enqueued_at` to `left_at`
(the promotion). Each wait ends at the instant its hold starts: the 7 bed
waits at their `fact_ward_stay.assigned_at`, the 45 consultant waits at their
`fact_consultant_allocation.allocated_at`, with the same `seized_by`.
A wait can also end without a hold, three ways: the patient gives up (their
patience runs out), is turned away, or leaves the queue on their own (a
transition of their own, or a discharge or death that ends the record). Such a
wait's `left_at` is not the start of any stay or allocation, and the patient's
next state, entered at that instant, tells which. Here none did: every one of
the 52 waits ends at its hold.

There are only 52 waits in three years, and they are the winter pressure:
44 of them start between November and March.

```sql
-- on the dimensional.yaml export
SELECT q.serves, q.main_specialty, w.seized_by,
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

| serves | main_specialty | seized_by | waits | median_hours | longest_hours | winter_waits |
|---|---|---|---:|---:|---:|---:|
| consultant | 300 | inpatient_spell:admission_triage:advance_to_ward_assignment | 32 | 34.4 | 182.6 | 26 |
| consultant | 300 | surgical_pathway:surgery_day:begin_operation | 13 | 56.0 | 240.8 | 11 |
| ward | 340 | inpatient_spell:awaiting_bed:take_bed | 7 | 43.5 | 53.6 | 7 |

Specialty 300's consultants make 45 of the waits: 32 admitted patients
waiting to be triaged in (a median 34.4 hours, the longest 182.6) and 13 on
the day of surgery (median 56.0, longest 240.8). The 7 bed waits are all on
specialty 340's wards (median 43.5 hours). `fact_specialty_queue_wait.acquired_delay`
is a further delay the step takes after the promotion, in nanoseconds
(BIGINT; divide by 60e9 for minutes): 50.5 minutes on average on the
admission waits, 0 on the others.

### Known traps

- **One journey table over nine pathways.** `fact_pathway_state` holds
  every pathway's state intervals (187,301 rows); `pathway_type` says which
  lifecycle a row belongs to. A query that reads one journey filters it:
  `WHERE pathway_type = 'ed_attendance'`. A patient who never entered a
  pathway has no rows for it, so counting rows or averaging durations per
  `pathway_type` counts only patients who entered. One row is one state
  interval of one episode, so the key is unique:

  ```sql
  -- on the dimensional.yaml export
  -- expect: no rows
  SELECT patient_id, pathway_type, episode_number, entered_sim_time, count(*)
  FROM fact_pathway_state
  GROUP BY ALL
  HAVING count(*) > 1;
  ```
- **A restart is a new row, even in the same state.** A row ends when the
  state changes or when the pathway starts again: the next episode's first
  row opens with `fact_pathway_state.episode_number` one higher, even when
  its state value equals the one held. Group a journey by
  `(patient_id, pathway_type, episode_number)`, never by `state` alone.
- **A terminal state's interval is not a clinical duration.** A
  `discharged_home` or `admitted` row of the ed_attendance journey stays
  open (`fact_pathway_state.exited_at` NULL) until the patient's next
  arrival, which for 4,597 of 6,049 home discharges never comes. Time spent
  "in" a departure state is the gap between visits, not care.
- **Two `pathway` columns, one vocabulary.**
  `fact_pathway_state.pathway_type` and
  `fact_waiting_list_deterioration.pathway` both hold the bare lifecycle
  name (`ed_attendance`, `cancer_pathway`, ...), so a deterioration joins
  its journey on `(patient_id, episode_number)` and `pathway_type =
  pathway`.
- **`episode_number` is per lifecycle, not per patient journey.** It counts
  one lifecycle's runs for one patient, so the second A&E attendance and
  the second inpatient spell both carry 2 and are unrelated. Joining
  `fact_emergency_care` to `fact_admitted_care` on `(patient_id,
  episode_number)` links 2,578 pairs, 81 of them an admission *before* its
  supposed A&E arrival. A join to `fact_pathway_state` on `(patient_id,
  episode_number)` needs its `pathway_type` too.
- **No episode references another episode.** An A&E attendance that
  converts and the spell it becomes share only the patient and the clock;
  so do a discharge and its follow-up. Linking them is a temporal join (the
  `admission` milestone lands within a second of the A&E `admitted` state
  entry on all 2,578 conversions), the same technique real NHS data
  linkage uses. The other 286 spells start from a readmission, not from
  A&E. This is by construction in the data, deliberately preserved: no
  foreign key was withheld, and none exists to withhold.
- **`dim_patient` is SCD-2: versions are not patients.** 55,298 version
  rows over 15,481 patients (up to 25 versions of one person). Each new
  version changes at least one of `dim_patient.status`,
  `dim_patient.admission_count`, `dim_patient.hai_status`,
  `dim_patient.surgical_referred` or `dim_patient.cancer_referred`; 30,844 of
  the 39,817 version transitions change `status`. `COUNT(*)` does not count
  patients; counting versions does not count status changes; `LAG` over
  `status` does.
- **The window is timestamp-grain; the day is not the version.** 12,991
  patient-days carry more than one `dim_patient` version (up to 4: a
  patient can be `in_ed` and `admitted` within one afternoon), so
  `(patient_id, valid_from_date_key)` is **not** unique. As-of joins
  compare instants (the event timestamp against `[valid_from, valid_to)`),
  and joining or deduplicating at day grain through `*_date_key` columns
  collapses real same-day versions and fans out events. There are no
  zero-length versions: the instants carry the order.
- **The current version is the end of the data, not "now".** Joining facts
  to `valid_to IS NULL` rows reads every patient's final status (mostly
  `discharged` / `op_attended` / `cancer_treatment_started`, 84 `deceased`)
  into all of history. A patient attribute at event time is the
  `[valid_from, valid_to)` as-of join, always.
- **`status = 'active'` means *between episodes*** — the patient is alive
  and under no active care — not "the row is live" and not "currently an
  inpatient".
- **Milestone facts are milestone-grain.** `COUNT(*)` on
  `fact_emergency_care` counts milestones (34,513), not attendances
  (8,629): count distinct `(patient_id, episode_number)`, or filter one
  `milestone` per episode.
- **An operation is two milestone rows.** Each operation records two
  `surgery_performed` decisions at one instant, one binding the procedure
  (`fact_procedure`) and one the theatre (`fact_theatre_session`), and each
  pre-op assessment two `pre_op_assessment` decisions: 2,972
  `surgery_performed` rows are 1,486 operations. Count distinct
  `(patient_id, episode_number)` for operations. The filled key tells the
  pair apart: an operation's theatre row has
  `fact_surgical_pathway.theatre_id` (1,486), its procedure row
  `fact_surgical_pathway.procedure_id` (1,486); a pre-op assessment's
  procedure pick has `procedure_id` (1,885), the assessment itself neither
  (1,885). `surgeon_assigned` and `recovery_started` rows fill neither.
- **Catalogue facts are binding-grain.** `fact_medication_administration`
  carries 5,844 rows over 2,864 spells (several medicines per
  `medication_administered` decision); its `event_id` joins
  `fact_admitted_care.event_id`, not a spell key.
- **Procedures bind twice.** `fact_procedure` carries one row per binding:
  3,371 = 1,885 planned (`pre_op_assessment`) + 1,486 performed
  (`surgery_performed`). Income over bridge rows without the milestone
  filter more than doubles (13,119,950 vs 5,775,740 in tariff). The same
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
  beds, nothing holds a theatre to `dim_theatre.sessions_per_day`: on 26
  theatre-days a theatre runs one more operation than it. Theatre
  utilisation above 100% is data, not a join error.
- **Text that looks numeric.** `fact_consultant_caseload.caseload`,
  `dim_patient.imd_decile` and `dim_patient.comorbidity_count` are
  `VARCHAR`: cast before aggregating or comparing. Sorted as text, decile
  `'10'` lands between `'1'` and `'2'`.
- **`fact_fft_response` records changes of answer, not answers.** It is
  the patient's `fft_outcome` history, which records a value only when it
  differs from the one before. A patient surveyed twice who gives the same
  answer twice appears once: the survey journey has 2,313 outcomes
  (`responded` + `no_response` on the fft_survey rows of
  `fact_pathway_state`) but the fact has
  2,208, the 105 repeats spread over 97 patients. Every response row does
  match a survey outcome's instant.
- **Three clinic books, three dimensions, one fk each.** A booking
  (`fact_booking`) names exactly one of `fact_booking.outpatient_clinic_id`,
  `fact_booking.cancer_clinic_id` or `fact_booking.operating_list_id`; the
  other two are NULL. The clinic ids are each book's own record index, 0
  to 4, so `outpatient_clinic_id = 1` and `cancer_clinic_id = 1` are
  different diaries: join each fk to its own dimension, never the three
  dimensions to each other on id.
- **Bookings and clinic events are different systems that reconcile.**
  `fact_booking` spans all three books. Its outpatient-clinic slice (4,229
  attended / 983 no-show) matches `fact_outpatient`'s `appointment_attended`
  / `appointment_dna` exactly; its cancer-clinic attendances (2,021) match
  `cancer_first_seen`; its operating-list attendances (1,486) match the
  operations (distinct `surgery_performed` episodes, see above). Comparing whole-table counts across the two
  "systems" is a scope error, not a data gap.
- **A booking's slot can lie past the calendar.** `fact_booking.status` is
  the status at the extract's end, and every one of the 949 bookings still
  `confirmed` opens after it (up to 2028-10-31). `fact_booking.opening_at`
  therefore has no date key: a list of months built from it runs years past
  `dim_date`, and a join from it to `dim_date` drops 941 of the 949. The
  other 8 open on 2025-12-31, the calendar's last day.

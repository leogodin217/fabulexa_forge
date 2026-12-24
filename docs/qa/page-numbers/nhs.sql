-- What nhs's pages say, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.

-- The three books' bookings, with the specialty of the book and the days from asking to the slot.
CREATE VIEW bookings AS
SELECT b.*, year(requested_at) AS asked_in,
  CASE WHEN outpatient_clinic_id IS NOT NULL THEN 'outpatient_clinic'
    WHEN cancer_clinic_id IS NOT NULL THEN 'cancer_clinic' ELSE 'operating_list' END AS book,
  coalesce(o.main_specialty_code, c.main_specialty_code, l.main_specialty_code) AS specialty,
  epoch(opening_at - requested_at) / 86400 AS wait_days
FROM dimensional.fact_booking b
LEFT JOIN dimensional.dim_outpatient_clinic o USING (outpatient_clinic_id)
LEFT JOIN dimensional.dim_cancer_clinic c USING (cancer_clinic_id)
LEFT JOIN dimensional.dim_operating_list l USING (operating_list_id);

-- Respiratory medicine's extra sessions, one row per book, with the day they begin.
CREATE VIEW extra_sessions AS
SELECT book, c.main_specialty_code, make_timestamp(window_start // 1000) + INTERVAL 19358 DAY AS begins,
  make_timestamp(window_end // 1000) + INTERVAL 19358 DAY AS ends
FROM (
  SELECT 'outpatient_clinic' AS book, record_id, elem__window_start AS window_start,
    elem__window_end AS window_end
  FROM bundle.membership__outpatient_clinic__booking__supply_modulations
  UNION ALL SELECT 'cancer_clinic', record_id, elem__window_start, elem__window_end
  FROM bundle.membership__cancer_clinic__booking__supply_modulations
  UNION ALL SELECT 'operating_list', record_id, elem__window_start, elem__window_end
  FROM bundle.membership__operating_list__booking__supply_modulations
) m JOIN (
  SELECT record_id, prop__main_specialty AS main_specialty_code FROM bundle.records__outpatient_clinic
  UNION ALL SELECT record_id, prop__main_specialty FROM bundle.records__cancer_clinic
  UNION ALL SELECT record_id, prop__main_specialty FROM bundle.records__operating_list
) c USING (record_id);

-- Arrivals a day in each season: winter is November to March and belongs to the year it starts.
CREATE VIEW seasons AS
SELECT month >= 11 OR month <= 3 AS winter, CASE WHEN month <= 3 THEN year - 1 ELSE year END AS starts,
  sum(arrivals) / count(*) AS arrivals_a_day
FROM (
  SELECT d.year, d.month, d.date, count(p.id) AS arrivals
  FROM dimensional.dim_date d LEFT JOIN source.patients p ON p.created_at::DATE = d.date
  WHERE d.date < DATE '2025-12-31' GROUP BY ALL
) GROUP BY ALL;

-- One row per pass through the pathway: an attendance, a spell, a referral.
CREATE VIEW attendances AS
SELECT patient_id, pathway_number,
  min(entered_at) FILTER (WHERE state = 'arrived') AS arrived_at,
  min(entered_at) FILTER (WHERE state IN ('discharged_home', 'admitted')) AS departed_at
FROM dimensional.fact_pathway_state WHERE pathway_type = 'ed_attendance' GROUP BY ALL;

-- The state changes the feed outages lost, from the defects of the corrupted copy.
CREATE VIEW lost_changes AS
SELECT key ->> 2 AS record_id, key ->> 3 AS property,
  make_timestamp((key ->> 4)::BIGINT // 1000) + INTERVAL 19358 DAY AS lost_at,
  (key ->> 4)::BIGINT AS sim_time
FROM (
  SELECT json_extract_string(defect, '$.location.row.keys[*][1]') AS key
  FROM corrupt.defects WHERE (defect ->> 'class') = 'dropped_event'
);

-- A lost change takes its fact_pathway_state row with it, unless the pathway started at the same
-- instant: the pass's own number is not lost, and still opens the row.
CREATE VIEW lost_rows AS
SELECT replace(l.property, 'state__', '') AS pathway_type
FROM lost_changes l ANTI JOIN bundle.history h
  ON h.kind = 'patient' AND h.record_id = l.record_id AND h.sim_time = l.sim_time
  AND h.property = replace(l.property, 'state__', 'run__');

CREATE VIEW lost_cells AS
SELECT p.presentation_id AS patient_id, p.prop__pathway_type AS pathway_type,
  defect ->> '$.location.column' AS lost_column
FROM corrupt.defects
JOIN bundle.records__patient p ON p.record_id = (defect ->> '$.location.row.keys[1][1]')
WHERE (defect ->> 'class') = 'missing_value';

CREATE VIEW doubled_bookings AS
SELECT DISTINCT b.record_index AS booking_id
FROM corrupt.defects
JOIN bundle.records__engine__booking b
  ON b.record_id = (defect ->> '$.location.row.keys[1][1]')
WHERE (defect ->> 'class') = 'duplicate_row';

-- Each wait for a bed: the beds of the specialty's wards, and how many were taken as it began.
CREATE VIEW bed_waits AS
SELECT w.enqueued_at,
  (SELECT sum(total_beds) FROM dimensional.dim_ward d WHERE d.main_specialty_code = q.main_specialty_code)
    AS beds,
  (SELECT count(*) FROM dimensional.fact_ward_stay s JOIN dimensional.dim_ward d USING (ward_id)
    WHERE d.main_specialty_code = q.main_specialty_code AND s.assigned_at <= w.enqueued_at
      AND (s.left_at IS NULL OR s.left_at > w.enqueued_at)) AS taken
FROM dimensional.fact_specialty_queue_wait w
JOIN dimensional.dim_specialty_queue q USING (specialty_queue_id) WHERE q.waiting_for = 'ward';

-- Each consultant's caseload intervals, the open ones closed at the end of the data.
CREATE VIEW caseloads AS
SELECT f.*, c.main_specialty_code, c.case_capacity, coalesce(exited_at, TIMESTAMP '2025-12-31') AS ended_at,
  epoch(coalesce(exited_at, TIMESTAMP '2025-12-31') - entered_at) AS held_for
FROM dimensional.fact_consultant_caseload f JOIN dimensional.dim_consultant c USING (consultant_id);

-- Each wait for a consultant: how many patients the specialty's consultants can carry, and carried.
CREATE VIEW consultant_waits AS
SELECT w.enqueued_at, sum(c.case_capacity) AS capacity, sum(c.caseload) AS carried
FROM dimensional.fact_specialty_queue_wait w
JOIN dimensional.dim_specialty_queue q USING (specialty_queue_id)
JOIN caseloads c ON c.main_specialty_code = q.main_specialty_code AND c.entered_at <= w.enqueued_at
  AND c.ended_at > w.enqueued_at
WHERE q.waiting_for = 'consultant' GROUP BY w.specialty_queue_id, w.sequence_number, w.enqueued_at;

CREATE VIEW admission_waits AS
SELECT * FROM dimensional.fact_specialty_queue_wait WHERE allocation_reason = 'inpatient_admission';

-- Each discharge from a ward, with the same patient's next admission.
CREATE VIEW discharges AS
SELECT d.patient_id, d.entered_at AS discharged_at, min(a.occurred_at) AS next_admission
FROM dimensional.fact_pathway_state d
LEFT JOIN dimensional.fact_admitted_care a ON a.patient_id = d.patient_id
  AND a.milestone = 'admission' AND a.occurred_at > d.entered_at
WHERE d.pathway_type = 'inpatient_spell' AND d.state = 'inpatient_discharged' GROUP BY ALL;

-- The events of the ten care facts.
CREATE VIEW care_events AS
SELECT event_id, occurred_at FROM dimensional.fact_patient_intake
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_emergency_care
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_admitted_care
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_outpatient
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_diagnostics
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_cancer_pathway
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_surgical_pathway
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_post_discharge
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_fft
UNION ALL SELECT event_id, occurred_at FROM dimensional.fact_waiting_list_deterioration;

-- @ README.md
-- > {three years}
SELECT min(date) = DATE '2023-01-01' AND max(date) - min(date) = 1095 FROM dimensional.dim_date;

-- @ README.md
-- > An acute NHS hospital trust from {} to {}. {} patients arrive in {} streams ({maternity
--   patients on one of their own})
SELECT
  (SELECT min(date) FROM dimensional.dim_date),
  (SELECT max(date) FROM dimensional.dim_date),
  count(*), count(DISTINCT origin),
  bool_and((origin LIKE '%maternity%') = (prop__primary_condition = 'obstetric'))
FROM bundle.records__patient;

-- @ README.md
-- > They compete for {} consultants and {} beds on {} wards ({the consultants of a specialty share
--   one priority queue, and so do its wards})
SELECT
  (SELECT count(*) FROM dimensional.dim_consultant),
  (SELECT sum(total_beds) FROM dimensional.dim_ward),
  (SELECT count(*) FROM dimensional.dim_ward),
  (SELECT bool_and(queues = 1) AND count(DISTINCT queue) = count(*) AND bool_and(in_priority)
    FROM (
      SELECT u.main_specialty_code, resource, count(DISTINCT specialty_queue_id) AS queues,
        min(specialty_queue_id) AS queue, bool_and(q.priority_rule = 'priority') AS in_priority
      FROM (
        SELECT 'consultant' AS resource, main_specialty_code, specialty_queue_id FROM source.consultants
        UNION ALL SELECT 'ward', main_specialty_code, specialty_queue_id FROM source.wards
      ) u JOIN source.specialty_queues q ON q.id = specialty_queue_id
      GROUP BY ALL));

-- @ README.md
-- > and for {} kinds of booking diary: outpatient clinics, cancer clinics and operating lists.
SELECT count(DISTINCT book) FROM bookings;

-- @ README.md
-- > {Arrivals rise every winter}, {most of all in the winter of 2024–25}.
-- Every winter's patients a day are above those of every spring-to-autumn beside it.
SELECT bool_and(w.arrivals_a_day > s.arrivals_a_day),
  arg_max(w.starts, w.arrivals_a_day) = 2024
FROM seasons w JOIN seasons s ON w.winter AND NOT s.winter AND s.starts IN (w.starts, w.starts + 1);

-- @ README.md
-- > {Two things worsen over the three years}: general medicine's operating lists, {which also take
--   the neurology and obstetric operations}, {book further ahead each year} ({from about two months
--   between booking and operation in 2023} to {five and a half in 2025})
WITH by_year AS (
  SELECT asked_in, avg(wait_days) / 30.44 AS months FROM bookings
  WHERE book = 'operating_list' AND specialty = '300' GROUP BY 1
), put_off AS (
  SELECT year(started) AS started_in, avg(put_off::INT) AS share FROM (
    SELECT min(entered_at) AS started, bool_or(state = 'scheduling_deferred') AS put_off
    FROM dimensional.fact_pathway_state WHERE pathway_type = 'diagnostic_request'
    GROUP BY patient_id, pathway_number) GROUP BY 1
)
SELECT
  max(months) FILTER (WHERE asked_in = 2025) > max(months) FILTER (WHERE asked_in = 2023)
    AND (SELECT max(share) FILTER (WHERE started_in = 2025)
      > max(share) FILTER (WHERE started_in = 2023) FROM put_off),
  (SELECT count(*) > 0 AND bool_and(specialty = '300') FROM bookings
    JOIN source.patients p ON p.id = patient_id
    WHERE book = 'operating_list' AND primary_condition IN ('neuro', 'obstetric')),
  max(months) FILTER (WHERE asked_in = 2023) < max(months) FILTER (WHERE asked_in = 2024)
    AND max(months) FILTER (WHERE asked_in = 2024) < max(months) FILTER (WHERE asked_in = 2025),
  max(months) FILTER (WHERE asked_in = 2023) BETWEEN 1.8 AND 2.2,
  max(months) FILTER (WHERE asked_in = 2025) BETWEEN 5.3 AND 5.7
FROM by_year;

-- @ README.md
-- > the share of diagnostic requests put off before they are scheduled goes from {one in ten in
--   2023} to {one in eight in 2025}
WITH by_year AS (
  SELECT year(started) AS started_in, count(*) / count(*) FILTER (WHERE put_off) AS one_in FROM (
    SELECT min(entered_at) AS started, bool_or(state = 'scheduling_deferred') AS put_off
    FROM dimensional.fact_pathway_state WHERE pathway_type = 'diagnostic_request'
    GROUP BY patient_id, pathway_number) GROUP BY 1
)
SELECT round(max(one_in) FILTER (WHERE started_in = 2023)) = 10,
  round(max(one_in) FILTER (WHERE started_in = 2025)) = 8
FROM by_year;

-- @ README.md
-- > Respiratory medicine's waits, {the longest at first}, {shorten once its extra clinics and lists
--   begin in 2023}.
-- In each kind of diary: the longest mean wait of any specialty before the extra sessions begin,
-- and a shorter one in 2025 than in the three months before they begin.
SELECT
  (SELECT count(*) = 3 AND bool_and(longest = '340') FROM (
    SELECT book, arg_max(specialty, mean_wait) AS longest FROM (
      SELECT book, specialty, avg(wait_days) AS mean_wait
      FROM bookings JOIN extra_sessions USING (book) WHERE requested_at < begins GROUP BY ALL)
    GROUP BY 1)),
  (SELECT count(*) = 3 AND bool_and(later < earlier AND year(begins) = 2023) FROM (
    SELECT book, begins, avg(wait_days) FILTER (WHERE asked_in = 2025) AS later,
      avg(wait_days) FILTER (WHERE requested_at BETWEEN begins - INTERVAL 3 MONTH AND begins)
        AS earlier
    FROM bookings JOIN extra_sessions USING (book) WHERE specialty = '340' GROUP BY ALL));

-- @ README.md
-- > `dim_patient` (Type 2, {} versions)
SELECT count(*) FROM dimensional.dim_patient;

-- @ README.md
-- > one journey fact over the {} pathways (`fact_pathway_state`, {} state intervals)
SELECT count(DISTINCT pathway_type), count(*) FROM dimensional.fact_pathway_state;

-- @ README.md
-- > the `versions` audit log ({} rows)
SELECT count(*) FROM source.versions;

-- @ README.md
-- > {every tracked change in the audit log}
-- Of the things that change after their creation, one log row per instant something changed, and one
-- per death.
SELECT sum(instants) + (SELECT count(deactivated_at) FROM source.patients)
  = (SELECT count(*) FROM source.versions)
FROM (
  SELECT kind, count(DISTINCT (record_id, sim_time)) AS instants FROM bundle.history
  GROUP BY 1 HAVING instants > count(DISTINCT record_id)
);

-- @ README.md
-- > {`engine__pairing` (the world declares no match) and `engine__waiter` (no booking demand ever
--   went unmet) are the only tables any config writes empty}.
SELECT list(table_name ORDER BY table_name) = ['engine__pairing', 'engine__waiter']
  AND (SELECT count(*) = 0 FROM bundle.records__engine__waiter)
FROM duckdb_tables()
WHERE database_name IN ('dimensional', 'source', 'base') AND estimated_size = 0;

-- @ README.md
-- > Timestamps render as wallclock through the emit's own anchor ({} UTC)
SELECT strftime(min(created_at), '%Y-%m-%dT%H:%M') FROM source.wards;

-- @ README.md
-- > The dose, from `corrupt.yaml`'s header: {} patients ({}%) lose their ethnic category, the draw
--   weighted {three times} toward emergency arrivals, so {} of the losses ({}%) are emergencies
--   against their {}% share of patients;
WITH p AS (
  SELECT id, pathway_type = 'emergency' AS emergency,
    id IN (SELECT patient_id FROM lost_cells WHERE lost_column = 'prop__ethnic_category') AS lost
  FROM source.patients
)
SELECT count(*) FILTER (WHERE lost), 100 * avg(lost::INT),
  round(avg(lost::INT) FILTER (WHERE emergency) / avg(lost::INT) FILTER (WHERE NOT emergency)) = 3,
  count(*) FILTER (WHERE lost AND emergency), 100 * avg(emergency::INT) FILTER (WHERE lost),
  100 * avg(emergency::INT)
FROM p;

-- @ README.md
-- > {} patients ({}%) lose their GP practice code, {uniformly};
-- Emergencies lose it as often as the others, within a fifth.
WITH p AS (
  SELECT pathway_type = 'emergency' AS emergency,
    id IN (SELECT patient_id FROM lost_cells WHERE lost_column = 'prop__gp_practice_code') AS lost
  FROM source.patients
)
SELECT count(*) FILTER (WHERE lost), 100 * avg(lost::INT),
  avg(lost::INT) FILTER (WHERE emergency) / avg(lost::INT) FILTER (WHERE NOT emergency)
    BETWEEN 0.8 AND 1.25
FROM p;

-- @ README.md
-- > {} bookings are {keyed twice}; and the admission/discharge/transfer feed is down for {about two
--   days twice} ({20–22 March 2023 and 5–7 December 2024}).
WITH outages AS (
  SELECT year(lost_at) AS happened_in, min(lost_at) AS first_lost, max(lost_at) AS last_lost
  FROM lost_changes GROUP BY 1
)
SELECT (SELECT count(*) FROM doubled_bookings),
  (SELECT count(*) FROM corrupt.defects WHERE (defect ->> 'class') = 'duplicate_row')
    = (SELECT count(*) FROM doubled_bookings),
  count(*) = 2 AND bool_and(last_lost - first_lost BETWEEN INTERVAL 42 HOUR AND INTERVAL 48 HOUR),
  list((first_lost::DATE, last_lost::DATE) ORDER BY first_lost)
    = [(DATE '2023-03-20', DATE '2023-03-22'), (DATE '2024-12-05', DATE '2024-12-07')]
FROM outages;

-- @ README.md
-- > One feed carries all {} journeys, so one outage loses all {} of their state changes inside those
--   windows, over {} patients.
SELECT count(DISTINCT property), count(*), count(DISTINCT record_id) FROM lost_changes;

-- @ README.md
-- > In the dimensional export that shows as {`dim_patient` rows with an empty `ethnic_category`}, {}
--   booking ids {twice} in `fact_booking`, and `fact_pathway_state` {} rows short ({} of {}), {across
--   all nine pathways}: {} of them ed_attendance, {} fft_survey.
-- No patient lacks an ethnic category in the clean export.
SELECT
  (SELECT count(*) > 0 FROM lost_cells WHERE lost_column = 'prop__ethnic_category')
    AND (SELECT bool_and(ethnic_category IS NOT NULL) FROM dimensional.dim_patient),
  (SELECT count(*) FROM doubled_bookings),
  (SELECT count(*) FROM corrupt.defects WHERE (defect ->> 'class') = 'duplicate_row')
    = (SELECT count(*) FROM doubled_bookings),
  count(*),
  (SELECT count(*) FROM dimensional.fact_pathway_state) - count(*),
  (SELECT count(*) FROM dimensional.fact_pathway_state),
  count(DISTINCT pathway_type) = 9,
  count(*) FILTER (WHERE pathway_type = 'ed_attendance'),
  count(*) FILTER (WHERE pathway_type = 'fft_survey')
FROM lost_rows;

-- @ README.md
-- > {No operation touches the bed stays or the queue waits}.
SELECT list(DISTINCT tbl ORDER BY tbl) = ['history', 'records__engine__booking', 'records__patient']
FROM (SELECT defect ->> '$.location.table' AS tbl FROM corrupt.defects);

-- @ README.md
-- > `dim_patient` is Type 2: {} versions of {} patients.
SELECT count(*), count(DISTINCT patient_id) FROM dimensional.dim_patient;

-- @ README.md
-- > `fact_pathway_state` holds all {} pathways: filter `pathway_type` to read one. {A patient who
--   never entered a pathway has no rows for it}.
SELECT count(DISTINCT pathway_type),
  (SELECT count(*) = 0 FROM dimensional.fact_pathway_state WHERE state IS NULL)
    AND (SELECT count(*) = 0 FROM dimensional.fact_pathway_state s
      JOIN source.patients p ON p.id = s.patient_id
      WHERE s.pathway_type = 'cancer_pathway' AND p.cancer_pathway_status IS NULL)
FROM dimensional.fact_pathway_state;

-- @ README.md
-- > One attendance, spell or referral is `patient_id` + `pathway_number`, and {`pathway_number`
--   counts per pathway, not per patient}
-- The numbers of a patient's passes through one pathway run from 1 without a gap.
SELECT bool_and(first_number = 1 AND numbers = last_number) AND count(DISTINCT pathway_type) = 9
FROM (
  SELECT patient_id, pathway_type, min(pathway_number) AS first_number,
    max(pathway_number) AS last_number, count(DISTINCT pathway_number) AS numbers
  FROM dimensional.fact_pathway_state GROUP BY ALL
);

-- @ README.md
-- > `dim_clinical_event` is there to carry each event's own number, {the one the app database uses},
--   to every care fact: join them on `event_id`.
SELECT count(*) = (SELECT count(*) FROM source.clinical_events)
  AND count(*) FILTER (WHERE e.occurred_at = s.occurred_at AND e.milestone = s.event_type) = count(*)
FROM dimensional.dim_clinical_event e LEFT JOIN source.clinical_events s ON s.id = e.event_id;

-- @ README.md
-- > `fact_booking` fills {exactly one of its three diary keys} per row.
SELECT bool_and((outpatient_clinic_id IS NOT NULL)::INT + (cancer_clinic_id IS NOT NULL)::INT
  + (operating_list_id IS NOT NULL)::INT = 1)
FROM dimensional.fact_booking;

-- @ README.md
-- > `fact_ward_stay` names no clinical event: join it to `fact_admitted_care` on `patient_id` and
--   `assigned_at = occurred_at` ({} stays, {one milestone each}). {} stays are still open at the end
--   of the data, with `left_at` NULL.
SELECT count(*), bool_and(milestones = 1), count(*) FILTER (WHERE left_at IS NULL)
FROM (
  SELECT s.ward_id, s.sequence_number, s.left_at, count(m.event_id) AS milestones
  FROM dimensional.fact_ward_stay s LEFT JOIN dimensional.fact_admitted_care m
    ON m.patient_id = s.patient_id AND m.occurred_at = s.assigned_at
  GROUP BY ALL
);

-- @ README.md
-- > {} bookings are still confirmed at the end of the data and {open after it} (up to {}). {} of
--   those openings lie past the calendar's last day
SELECT count(*), bool_and(opening_at > (SELECT max(occurred_at) FROM source.clinical_events)),
  max(opening_at)::DATE,
  count(*) FILTER (WHERE opening_at::DATE > (SELECT max(date) FROM dimensional.dim_date))
FROM dimensional.fact_booking WHERE status = 'confirmed';

-- @ README.md
-- > `slot_interval_ns` is `slot_interval_minutes` times {}, and `booking_horizon_ns` is
--   `booking_horizon_days` times {}
-- One ratio on all fifteen diaries, or none.
SELECT CASE WHEN count(*) = 15 AND min(slot) = max(slot) THEN min(slot) END,
  CASE WHEN count(*) = 15 AND min(horizon) = max(horizon) THEN min(horizon) END
FROM (
  SELECT b.slot_interval_ns / s.slot_interval_minutes AS slot,
    b.booking_horizon_ns / s.booking_horizon_days AS horizon
  FROM base.outpatient_clinics b JOIN source.outpatient_clinics s ON s.id = b.outpatient_clinic_key
  UNION ALL SELECT b.slot_interval_ns / s.slot_interval_minutes, b.booking_horizon_ns / s.booking_horizon_days
  FROM base.cancer_clinics b JOIN source.cancer_clinics s ON s.id = b.cancer_clinic_key
  UNION ALL SELECT b.slot_interval_ns / s.slot_interval_minutes, b.booking_horizon_ns / s.booking_horizon_days
  FROM base.operating_lists b JOIN source.operating_lists s ON s.id = b.operating_list_key
);

-- @ README.md
-- > On the live feed, {an `nhs.ward` update says a bed was taken, or some freed},
--   not by whom
SELECT bool_and((after ->> 'occupied_beds')::INT = before_beds + 1
  OR (after ->> 'occupied_beds')::INT < before_beds)
FROM (
  SELECT op, after, lag((after ->> 'occupied_beds')::INT) OVER (
    PARTITION BY (after ->> 'ward_id') ORDER BY (seq ->> '$')::BIGINT) AS before_beds
  FROM stream."nhs.ward"
) WHERE (op ->> '$') = 'u';

-- @ README-overview.md
-- > An acute NHS hospital trust over {three years, from the start of 2023 to the end of 2025}
SELECT min(created_at)::DATE = DATE '2023-01-01'
  AND max(occurred_at)::DATE = DATE '2025-12-30'
FROM source.patients, (SELECT max(occurred_at) AS occurred_at FROM source.clinical_events);

-- @ README-overview.md
-- > {One patient can take several of these paths}, and {some of them more than once}.
SELECT
  (SELECT count(*) FILTER (WHERE paths > 2) > 1000 FROM (
    SELECT count(DISTINCT pathway) AS paths FROM source.clinical_events GROUP BY patient_id)),
  (SELECT count(DISTINCT pathway) > 1 FROM source.clinical_events WHERE pathway_number > 1);

-- @ README-overview.md
-- > Consultants and beds are limited, and {now and then a patient has to wait for one}.
SELECT count(DISTINCT patient_id) BETWEEN 10 AND 100 FROM source.specialty_queue_waits;

-- @ README-overview.md
-- > {Demand rises every winter}, {most of all in the winter of 2024 to 2025}, and the wait for a
--   planned operation in general medicine grows from {about two months} to {more than five}.
SELECT bool_and(w.arrivals_a_day > s.arrivals_a_day), arg_max(w.starts, w.arrivals_a_day) = 2024,
  (SELECT avg(wait_days) / 30.44 BETWEEN 1.8 AND 2.2 FROM bookings
    WHERE book = 'operating_list' AND specialty = '300' AND asked_in = 2023),
  (SELECT avg(wait_days) / 30.44 BETWEEN 5 AND 6 FROM bookings
    WHERE book = 'operating_list' AND specialty = '300' AND asked_in = 2025)
FROM seasons w JOIN seasons s ON w.winter AND NOT s.winter AND s.starts IN (w.starts, w.starts + 1);

-- @ README-overview.md
-- > There are {} patients, {} consultants and {} wards with {} beds between them. Over the {} years {}
--   appointments were booked, and {} clinical events were recorded.
SELECT
  (SELECT count(*) FROM base.patients),
  (SELECT count(*) FROM base.consultants),
  (SELECT count(*) FROM base.wards),
  (SELECT sum(total_beds) FROM base.wards),
  (SELECT count(DISTINCT year(requested_at)) FROM base.appointments),
  (SELECT count(*) FROM base.appointments),
  (SELECT count(*) FROM base.clinical_events);

-- @ README-overview.md
-- > read that patient's rows in `clinical_events` in time order, and you have their story
SELECT count(*) = 0 FROM source.patients p ANTI JOIN source.clinical_events e ON e.patient_id = p.id;

-- @ README-overview.md
-- > {An appointment can be booked for a date after the data ends}, {in some cases months after}, so
--   {some are still only confirmed}.
SELECT max(appointment_at) > TIMESTAMP '2025-12-31',
  count(*) FILTER (WHERE appointment_at > TIMESTAMP '2025-12-31' + INTERVAL 2 MONTH) > 1,
  bool_and(status = 'confirmed') FILTER (WHERE appointment_at >= TIMESTAMP '2025-12-31')
FROM source.appointments;

-- @ README-overview.md
-- > And {`clinical_events.pathway_number` counts from 1 on each path}, so {one visit is the patient,
--   the path and that number together}.
-- A number starts one pass: no pass has two first events.
SELECT
  (SELECT bool_and(first_number = 1 AND numbers = last_number) FROM (
    SELECT min(pathway_number) AS first_number, max(pathway_number) AS last_number,
      count(DISTINCT pathway_number) AS numbers
    FROM source.clinical_events GROUP BY patient_id, pathway)),
  (SELECT max(n) = 1 FROM (
    SELECT count(*) AS n FROM source.clinical_events
    WHERE event_type IN ('ed_arrival', 'admission', 'referral_created', 'cancer_referral')
    GROUP BY patient_id, pathway, pathway_number));

-- @ README-overlay.md
-- > emergency and elective patients flow from {} arrival streams ({maternity patients arrive on one
--   of their own})
SELECT count(DISTINCT origin),
  bool_and((origin LIKE '%maternity%') = (prop__primary_condition = 'obstetric'))
FROM bundle.records__patient;

-- @ README-overlay.md
-- > for {} kinds of booking diary (outpatient clinics, cancer clinics, operating lists) over {}
--   years ({} to the extract's end at {}).
-- The end is the midnight after the last event.
SELECT count(DISTINCT book), count(DISTINCT asked_in),
  (SELECT min(date) FROM dimensional.dim_date),
  (SELECT strftime(date_trunc('day', max(occurred_at)) + INTERVAL 1 DAY, '%Y-%m-%d %H:%M')
    FROM dimensional.dim_clinical_event)
FROM bookings;

-- @ README-overlay.md
-- > {} of the {} attendances reach a departure state by the extract's end
SELECT count(departed_at), count(*) FROM attendances;

-- @ README-overlay.md
-- > Here {every stay is an interval of its own}, from the bed taken (`fact_ward_stay.assigned_at`)
--   to {the bed freed at discharge or death} (`fact_ward_stay.left_at`), so a real midnight census
--   is computable for all {} stays; {} are still in a bed at the extract's end.
-- A patient's stays never overlap; a freed bed's instant is that of a discharge or a death.
SELECT
  (SELECT count(*) = 0 FROM dimensional.fact_ward_stay a JOIN dimensional.fact_ward_stay b
    ON a.patient_id = b.patient_id AND a.assigned_at < b.assigned_at
      AND (a.left_at IS NULL OR b.assigned_at < a.left_at)),
  (SELECT count(*) = 0 FROM dimensional.fact_ward_stay s ANTI JOIN dimensional.fact_pathway_state p
    ON p.patient_id = s.patient_id AND p.pathway_type = 'inpatient_spell'
      AND p.state IN ('inpatient_discharged', 'deceased') AND p.entered_at = s.left_at
    WHERE s.left_at IS NOT NULL),
  count(*), count(*) FILTER (WHERE left_at IS NULL)
FROM dimensional.fact_ward_stay;

-- @ README-overlay.md
-- > {it never holds more patients than `dim_ward.total_beds`}, and {a patient who finds every bed of
--   their specialty taken waits for one}
SELECT
  (SELECT bool_and((changes ->> '$.occupied_beds[1]')::INT <= total_beds)
    FROM source.versions JOIN source.wards w ON w.id = item_id
    WHERE item_type = 'ward' AND json_exists(changes, '$.occupied_beds')),
  (SELECT count(*) > 0 AND bool_and(taken = beds) FROM bed_waits);

-- @ README-overlay.md
-- > `fact_consultant_caseload` is the same holds already summed per consultant, and {it agrees with a
--   count of open holds at every one} of its {} change points.
SELECT bool_and(caseload = open_holds), count(*)
FROM (
  SELECT c.consultant_id, c.entered_at, c.caseload, count(a.consultant_id) AS open_holds
  FROM dimensional.fact_consultant_caseload c
  LEFT JOIN dimensional.fact_consultant_allocation a
    ON a.consultant_id = c.consultant_id AND a.allocated_at <= c.entered_at
      AND (a.released_at IS NULL OR a.released_at > c.entered_at)
  GROUP BY ALL
);

-- @ README-overlay.md
-- > {`pathway_number` counts that patient's passes through that one pathway}. In
--   `fact_pathway_state` a pass is `(patient_id, pathway_type, pathway_number)`, and {a milestone
--   fact joins it on `(patient_id, pathway_number)` plus the `pathway_type` its milestones belong to}.
SELECT
  (SELECT bool_and(first_number = 1 AND numbers = last_number) FROM (
    SELECT min(pathway_number) AS first_number, max(pathway_number) AS last_number,
      count(DISTINCT pathway_number) AS numbers
    FROM dimensional.fact_pathway_state GROUP BY patient_id, pathway_type)),
  (SELECT count(*) = 0 FROM source.clinical_events e ANTI JOIN dimensional.fact_pathway_state s
    ON s.patient_id = e.patient_id AND s.pathway_number = e.pathway_number
      AND s.pathway_type = e.pathway);

-- @ README-overlay.md
-- > The `ed_arrival` milestone's `fact_emergency_care.occurred_at` is {the same arrival instant on
--   all} {} attendances. Over the whole extract {}% of attendances depart {within
--   four hours} (median {}
--   minutes, longest {} hours).
-- Four is the first whole hour by which 98 in 100 have departed.
SELECT
  (SELECT count(*) = 0 FROM attendances a ANTI JOIN dimensional.fact_emergency_care e
    ON e.patient_id = a.patient_id AND e.pathway_number = a.pathway_number
      AND e.milestone = 'ed_arrival' AND e.occurred_at = a.arrived_at),
  count(*),
  100 * avg((departed_at - arrived_at <= INTERVAL 4 HOUR)::INT),
  ceil(quantile_cont(epoch(departed_at - arrived_at) / 3600, 0.98)) = 4,
  median(epoch(departed_at - arrived_at)) / 60,
  max(epoch(departed_at - arrived_at)) / 3600
FROM attendances;

-- @ README-overlay.md
-- > There are {} referrals; {} reach a confirmed diagnosis, and {only} {}% of those within 28 days.
WITH referral AS (
  SELECT min(occurred_at) FILTER (WHERE milestone = 'cancer_referral') AS referred_at,
    min(occurred_at) FILTER (WHERE milestone = 'cancer_diagnosis_confirmed') AS diagnosed_at
  FROM dimensional.fact_cancer_pathway GROUP BY patient_id, pathway_number
)
SELECT count(referred_at), count(diagnosed_at),
  avg((diagnosed_at - referred_at <= INTERVAL 28 DAY)::INT) < 0.75,
  100 * avg((diagnosed_at - referred_at <= INTERVAL 28 DAY)::INT)
FROM referral;

-- @ README-overlay.md
-- > {That is not a milestone}: it is the `entered_at` of the state `treatment_started` in
--   `fact_pathway_state` (`pathway_type = 'cancer_pathway'`, joined on `patient_id` and
--   `pathway_number`), and {} of the {} referrals reach it.
SELECT
  (SELECT count(*) = 0 FROM dimensional.fact_cancer_pathway WHERE milestone LIKE '%started%'),
  count(s.entered_at), count(*)
FROM dimensional.fact_cancer_pathway r LEFT JOIN dimensional.fact_pathway_state s
  ON s.patient_id = r.patient_id AND s.pathway_number = r.pathway_number
  AND s.pathway_type = 'cancer_pathway' AND s.state = 'treatment_started'
WHERE r.milestone = 'cancer_referral';

-- @ README-overlay.md
-- > {The decision to treat (`cancer_treatment_decision`) starts the 31-day standard instead, which
--   ends at the same treatment}.
-- In the data: every first treatment comes after a decision to treat in the same pass.
SELECT count(*) > 0 AND bool_and(d.occurred_at < s.entered_at)
FROM dimensional.fact_pathway_state s LEFT JOIN dimensional.fact_cancer_pathway d
  ON d.patient_id = s.patient_id AND d.pathway_number = s.pathway_number
  AND d.milestone = 'cancer_treatment_decision'
WHERE s.pathway_type = 'cancer_pathway' AND s.state = 'treatment_started';

-- @ README-overlay.md
-- > (14 days), was [retired as a standard on {1 October 2023}](https://www.england.nhs.uk/wp-content/uploads/2023/08/PRN00654ii-changes-to-cancer-waiting-times-standards-from-1-october-2023-letter.pdf),
--   {inside this data's years}.
SELECT DATE '2023-10-01' BETWEEN min(occurred_at) AND max(occurred_at),
  bool_or(occurred_at < '2023-10-01') AND bool_or(occurred_at >= '2023-10-01')
FROM dimensional.fact_cancer_pathway WHERE milestone = 'cancer_first_seen';

-- @ README-overlay.md
-- > A request ordered but never performed ({} of {} at the extract's end) is still waiting
SELECT count(*) FILTER (WHERE performed_at IS NULL), count(*)
FROM (
  SELECT min(occurred_at) FILTER (WHERE milestone = 'diagnostic_performed') AS performed_at
  FROM dimensional.fact_diagnostics GROUP BY patient_id, pathway_number
  HAVING bool_or(milestone = 'diagnostic_ordered')
);

-- @ README-overlay.md
-- > a readmission is the same patient's next `admission` milestone in `fact_admitted_care` within 30
--   days ({} of {} discharges).
SELECT count(*) FILTER (WHERE next_admission - discharged_at <= INTERVAL 30 DAY), count(*)
FROM discharges;

-- @ README-overlay.md
-- > `readmitting` state in `fact_pathway_state` ({} rows). The two disagree by design
SELECT count(*) FROM dimensional.fact_pathway_state
WHERE pathway_type = 'post_discharge_followup' AND state = 'readmitting';

-- @ README-overlay.md
-- > A death is a `fact_patient_status` interval with status `deceased` ({}), {equivalently the spell
--   journey's `deceased` state}.
SELECT count(*), count(s.patient_id) = count(*)
    AND count(*) = (SELECT count(*) FROM dimensional.fact_pathway_state WHERE state = 'deceased')
FROM dimensional.fact_patient_status d LEFT JOIN dimensional.fact_pathway_state s
  ON s.patient_id = d.patient_id AND s.pathway_type = 'inpatient_spell' AND s.state = 'deceased'
    AND s.entered_at = d.entered_at
WHERE d.status = 'deceased';

-- @ README-overlay.md
-- > Crude rate = deaths over admissions ({} `admission` milestones)
SELECT count(*) FROM dimensional.fact_admitted_care WHERE milestone = 'admission';

-- @ README-overlay.md
-- > to the next `inpatient_discharged` (or `deceased`) row's of the same spell (median {} days).
SELECT median(epoch(left_ward - fit_at)) / 86400
FROM (
  SELECT min(entered_at) FILTER (WHERE state = 'medically_fit') AS fit_at,
    min(entered_at) FILTER (WHERE state IN ('inpatient_discharged', 'deceased')) AS left_ward
  FROM dimensional.fact_pathway_state WHERE pathway_type = 'inpatient_spell'
  GROUP BY patient_id, pathway_number
);

-- @ README-overlay.md
-- > `dtoc_assessment` milestones in `fact_admitted_care` {mark the formal assessments along the wait}.
-- Each falls between the patient found fit and the end of the spell.
SELECT count(*) > 0 AND bool_and(m.occurred_at >= f.fit_at
  AND (f.ended_at IS NULL OR m.occurred_at <= f.ended_at))
FROM dimensional.fact_admitted_care m JOIN (
  SELECT patient_id, pathway_number,
    min(entered_at) FILTER (WHERE state = 'medically_fit') AS fit_at,
    min(entered_at) FILTER (WHERE state IN ('inpatient_discharged', 'deceased')) AS ended_at
  FROM dimensional.fact_pathway_state WHERE pathway_type = 'inpatient_spell' GROUP BY ALL
) f USING (patient_id, pathway_number)
WHERE m.milestone = 'dtoc_assessment';

-- @ README-overlay.md
-- > {(`very_good` … `very_poor`, `no_response`)}; invitations on `fact_fft` ({}).
SELECT
  (SELECT list(DISTINCT outcome ORDER BY outcome)
      = ['good', 'neutral', 'no_response', 'poor', 'very_good', 'very_poor']
    FROM dimensional.fact_fft_response),
  (SELECT count(*) FROM dimensional.fact_fft);

-- @ README-overlay.md
-- > Over the extract the trust runs at {}% of its {} beds; {} ward-days are above 85%, {} of them
--   full, and {none is ever over}
SELECT 100 * sum(occupied) / sum(total_beds),
  (SELECT sum(total_beds) FROM dimensional.dim_ward),
  count(*) FILTER (WHERE occupied > 0.85 * total_beds),
  count(*) FILTER (WHERE occupied = total_beds),
  max(occupied - total_beds) = 0
FROM (
  SELECT w.ward_id, d.date, w.total_beds, count(s.ward_id) AS occupied
  FROM dimensional.dim_ward w CROSS JOIN dimensional.dim_date d
  LEFT JOIN dimensional.fact_ward_stay s ON s.ward_id = w.ward_id AND s.assigned_at <= d.date
    AND (s.left_at IS NULL OR s.left_at > d.date)
  GROUP BY ALL
);

-- No pass opens in the state the one before it ended in, so every row's end is a change of state.
-- @ README-overlay.md
-- > {A row ends when the state changes or when the pathway starts again}: {the next pass's first row
--   opens with `fact_pathway_state.pathway_number` one higher}.
SELECT bool_and(state <> state_before), bool_and(pathway_number - number_before IN (0, 1))
FROM (
  SELECT state, pathway_number, lag(state) OVER w AS state_before,
    lag(pathway_number) OVER w AS number_before
  FROM dimensional.fact_pathway_state
  WINDOW w AS (PARTITION BY patient_id, pathway_type ORDER BY pathway_number, entered_at)
) WHERE state_before IS NOT NULL;

-- @ README-overlay.md
-- > midnight head-count vs bed-days-over-days ratio: over the extract, {}% of the beds against {}%.
WITH extract AS (
  SELECT min(date)::TIMESTAMP AS starts, max(date)::TIMESTAMP AS ends FROM dimensional.dim_date
), beds AS (SELECT sum(total_beds) AS n FROM dimensional.dim_ward)
SELECT
  (SELECT 100 * count(s.ward_id) / (count(DISTINCT d.date) * any_value(beds.n))
    FROM dimensional.dim_date d CROSS JOIN beds LEFT JOIN dimensional.fact_ward_stay s
      ON s.assigned_at <= d.date AND (s.left_at IS NULL OR s.left_at > d.date)),
  (SELECT 100 * sum(epoch(coalesce(left_at, ends) - assigned_at)) / 86400
      / (any_value(beds.n) * date_diff('day', any_value(starts), any_value(ends)))
    FROM dimensional.fact_ward_stay, extract, beds);

-- Patients in a bed at each full hour: fewest at 08:00, more at midnight than on average.
-- @ README-overlay.md
-- > {About three quarters} of the stays that end do so between {08:00} and {09:00}, and {the beds
--   fill again through the day and the night}, so {midnight finds more of them taken than the
--   average hour does}. A stay that starts and ends on one day would also set them apart, since
--   no midnight counts it; {there is none in this extract}.
WITH hours AS (
  SELECT hour(t) AS hour, count(s.ward_id) AS taken
  FROM (SELECT unnest(generate_series(min(date)::TIMESTAMP, max(date) - INTERVAL 1 HOUR,
    INTERVAL 1 HOUR)) AS t FROM dimensional.dim_date)
  LEFT JOIN dimensional.fact_ward_stay s ON s.assigned_at <= t AND (s.left_at IS NULL OR s.left_at > t)
  GROUP BY 1
), leaving AS (
  SELECT mode(hour(left_at)) AS hour FROM dimensional.fact_ward_stay
)
SELECT
  (SELECT avg((hour(left_at) = 8)::INT) BETWEEN 0.72 AND 0.78
    FROM dimensional.fact_ward_stay WHERE left_at IS NOT NULL),
  (SELECT make_time(hour, 0, 0) FROM leaving) = TIME '08:00',
  (SELECT make_time(hour + 1, 0, 0) FROM leaving) = TIME '09:00',
  arg_min(hour, taken) = 8 AND arg_max(hour, taken) = 7
    AND max(taken) FILTER (WHERE hour = 8) < max(taken) FILTER (WHERE hour = 16)
    AND max(taken) FILTER (WHERE hour = 16) < max(taken) FILTER (WHERE hour = 0),
  max(taken) FILTER (WHERE hour = 0) > avg(taken),
  (SELECT count(*) = 0 FROM dimensional.fact_ward_stay WHERE left_at::DATE = assigned_at::DATE)
FROM hours;

-- @ README-overlay.md
-- > `dim_patient.imd_decile` ({} most deprived … {} least)
SELECT min(imd_decile), max(imd_decile) FROM dimensional.dim_patient;

-- @ README-overlay.md
-- > {The decile is constant per patient}
SELECT max(deciles) = 1
FROM (SELECT count(DISTINCT imd_decile) AS deciles FROM dimensional.dim_patient GROUP BY patient_id);

-- @ README-overlay.md
-- > Over the extract the {} consultants run at {}% of capacity.
SELECT count(DISTINCT consultant_id),
  100 * sum(caseload * held_for) / sum(case_capacity * held_for)
FROM caseloads;

-- @ README-overlay.md
-- > so {one consultant can be full while the others are free}: consultants of {} of the {}
--   specialties reach their capacity at some point ({} caseload intervals at it, {} of them in
--   specialty {}, whose {} consultants carry {one or two patients each}).
SELECT
  (SELECT count(*) > 0 FROM caseloads a WHERE a.caseload = a.case_capacity AND NOT EXISTS (
    FROM caseloads b WHERE b.main_specialty_code = a.main_specialty_code AND b.consultant_id <> a.consultant_id
      AND b.entered_at <= a.entered_at AND b.ended_at > a.entered_at AND b.caseload > 0)),
  count(DISTINCT main_specialty_code) FILTER (WHERE caseload >= case_capacity),
  count(DISTINCT main_specialty_code),
  count(*) FILTER (WHERE caseload >= case_capacity),
  count(*) FILTER (WHERE caseload >= case_capacity AND main_specialty_code = '300'),
  (SELECT main_specialty_code FROM caseloads WHERE caseload >= case_capacity
    GROUP BY 1 ORDER BY count(*) DESC LIMIT 1),
  count(DISTINCT consultant_id) FILTER (WHERE main_specialty_code = '300'),
  min(case_capacity) FILTER (WHERE main_specialty_code = '300') = 1
    AND max(case_capacity) FILTER (WHERE main_specialty_code = '300') = 2
FROM caseloads;

-- @ README-overlay.md
-- > A consultant at capacity is not a wait: {a patient queues only when every consultant of the
--   specialty is full}, and {that happens only in specialty 300} (see the waits below).
SELECT
  (SELECT count(*) > 0 AND bool_and(carried = capacity) FROM consultant_waits),
  (SELECT list(DISTINCT main_specialty_code) = ['300'] FROM (
    SELECT c.main_specialty_code, c.entered_at, sum(o.caseload) AS carried, sum(o.case_capacity) AS capacity
    FROM caseloads c JOIN caseloads o ON o.main_specialty_code = c.main_specialty_code
      AND o.entered_at <= c.entered_at AND o.ended_at > c.entered_at
    GROUP BY ALL HAVING carried >= capacity));

-- @ README-overlay.md
-- > The calendar is exactly the extract's span, {} to {} ({} dates). The extract ends at {midnight
--   starting 31 December 2025}, so {that last date carries no activity} and December 2025 is one day
--   short.
SELECT min(date), max(date), count(*),
  (SELECT date_trunc('day', max(occurred_at)) + INTERVAL 1 DAY = TIMESTAMP '2025-12-31'
    FROM dimensional.dim_clinical_event),
  (SELECT count(*) = 0 FROM dimensional.dim_clinical_event WHERE occurred_at >= DATE '2025-12-31')
    AND (SELECT count(*) = 0 FROM dimensional.fact_pathway_state
      WHERE entered_at >= DATE '2025-12-31')
FROM dimensional.dim_date;

-- @ README-overlay.md
-- > (`dim_procedure`, `dim_diagnostic_test`, `dim_ward`, `dim_outpatient_clinic`,
--   `dim_cancer_clinic`, `dim_operating_list`, `dim_specialty_queue` {all carry `main_specialty_code`})
SELECT count(*) = 7 FROM duckdb_columns()
WHERE database_name = 'dimensional' AND column_name = 'main_specialty_code'
  AND table_name IN ('dim_procedure', 'dim_diagnostic_test', 'dim_ward', 'dim_outpatient_clinic',
    'dim_cancer_clinic', 'dim_operating_list', 'dim_specialty_queue');

-- @ README-overlay.md
-- > {(`'110'`, `'180'`, `'300'`, `'301'`, `'320'`, `'340'`, `'501'`)}. Obstetrics
--   (`'501'`) has {consultants and a consultant queue but no ward, clinic or operating list of its
--   own}: {its patients' beds, clinics and operating lists are general medicine's (`'300'`)}.
SELECT
  (SELECT list(DISTINCT main_specialty_code ORDER BY main_specialty_code)
      = ['110', '180', '300', '301', '320', '340', '501'] FROM dimensional.dim_consultant),
  (SELECT list(DISTINCT waiting_for) = ['consultant'] FROM dimensional.dim_specialty_queue
      WHERE main_specialty_code = '501')
    AND (SELECT count(*) = 0 FROM (
      SELECT main_specialty_code FROM dimensional.dim_ward
      UNION ALL SELECT main_specialty_code FROM dimensional.dim_outpatient_clinic
      UNION ALL SELECT main_specialty_code FROM dimensional.dim_cancer_clinic
      UNION ALL SELECT main_specialty_code FROM dimensional.dim_operating_list)
      WHERE main_specialty_code = '501'),
  (SELECT count(DISTINCT place) = 4 AND bool_and(specialty = '300') FROM (
    SELECT book AS place, specialty, patient_id FROM bookings
    UNION ALL SELECT 'ward', main_specialty_code, patient_id
    FROM dimensional.fact_ward_stay JOIN dimensional.dim_ward USING (ward_id))
    JOIN source.patients p ON p.id = patient_id WHERE p.primary_condition = 'obstetric');

-- @ README-overlay.md
-- > In this extract they give {} vs {}; {} readmissions are in both. {The recorded loop has no 30-day
--   cutoff}: {} of its {} come more than 30 days after the discharge.
-- Each `readmitting` state belongs to the patient's latest discharge before it.
WITH recorded AS (
  SELECT s.patient_id, s.entered_at, max(d.discharged_at) AS discharged_at
  FROM dimensional.fact_pathway_state s
  JOIN discharges d ON d.patient_id = s.patient_id AND d.discharged_at <= s.entered_at
  WHERE s.pathway_type = 'post_discharge_followup' AND s.state = 'readmitting' GROUP BY ALL
), computed AS (
  SELECT * FROM discharges WHERE next_admission - discharged_at <= INTERVAL 30 DAY
)
SELECT (SELECT count(*) FROM computed), count(*),
  (SELECT count(*) FROM computed SEMI JOIN recorded USING (patient_id, discharged_at)),
  max(entered_at - discharged_at) > INTERVAL 30 DAY,
  count(*) FILTER (WHERE entered_at - discharged_at > INTERVAL 30 DAY), count(*)
FROM recorded;

-- @ README-overlay.md
-- > {A consultant is held only by an A&E attendance, an inpatient spell or an operation}
--   (`fact_consultant_allocation.allocation_reason` says which), so under the allocation rule {every
--   outpatient and cancer milestone is `unattributed`}, and {a diagnostic milestone is attributed
--   only when the patient happens to be in A&E or a spell} ({} of {}).
WITH attributed AS (
  SELECT e.id, e.pathway, bool_or(a.patient_id IS NOT NULL) AS held,
    bool_and(a.allocation_reason IN ('ed_triage', 'inpatient_admission')) AS by_care
  FROM source.clinical_events e
  LEFT JOIN dimensional.fact_consultant_allocation a ON a.patient_id = e.patient_id
    AND a.allocated_at <= e.occurred_at AND (a.released_at IS NULL OR e.occurred_at < a.released_at)
  WHERE e.pathway IN ('outpatient_pathway', 'cancer_pathway', 'diagnostic_request')
  GROUP BY ALL
)
SELECT
  (SELECT list(DISTINCT allocation_reason ORDER BY allocation_reason)
      = ['ed_triage', 'inpatient_admission', 'operation'] FROM dimensional.fact_consultant_allocation),
  count(*) FILTER (WHERE held AND pathway <> 'diagnostic_request') = 0,
  bool_and(by_care) FILTER (WHERE held),
  count(*) FILTER (WHERE held AND pathway = 'diagnostic_request'),
  count(*) FILTER (WHERE pathway = 'diagnostic_request')
FROM attributed;

-- @ README-overlay.md
-- > the spell's first `ward_assignment` milestone in `fact_admitted_care` (a median {} minutes later:
--   admission triage and any wait for a bed);
SELECT median(epoch(bedded_at - departed_at)) / 60
FROM (
  SELECT a.departed_at, min(m.occurred_at) AS bedded_at
  FROM attendances a JOIN dimensional.fact_pathway_state s
    ON s.patient_id = a.patient_id AND s.pathway_number = a.pathway_number
      AND s.pathway_type = 'ed_attendance' AND s.state = 'admitted'
  JOIN dimensional.fact_admitted_care m ON m.patient_id = a.patient_id
    AND m.milestone = 'ward_assignment' AND m.occurred_at >= a.departed_at
  GROUP BY ALL
);

-- @ README-overlay.md
-- > {grouping by calendar year splits each winter across two rows}
SELECT count(*) = 2 AND bool_and(years = 2)
FROM (
  SELECT count(DISTINCT year) AS years FROM dimensional.dim_date
  WHERE month >= 11 OR month <= 3
  GROUP BY CASE WHEN month >= 11 THEN year ELSE year - 1 END HAVING count(DISTINCT month) = 5
);

-- @ README-overlay.md
-- > {A spell takes a bed when one is free on a ward of its specialty} (or waits for one, see
--   `fact_specialty_queue_wait`) and {keeps it to discharge or death}: {`fact_ward_stay` is one row
--   per bed held}
-- One stay per spell, started at the spell's ward assignment and ended with the spell; a wait only
-- where the patient found the wards full.
SELECT
  (SELECT count(*) = 0 FROM bed_waits WHERE taken < beds)
    AND (SELECT count(*) = 0 FROM dimensional.fact_ward_stay s
      JOIN dimensional.dim_ward w USING (ward_id) JOIN source.patients p ON p.id = s.patient_id
      WHERE w.main_specialty_code <> CASE p.primary_condition WHEN 'ortho' THEN '110'
        WHEN 'GI' THEN '301' WHEN 'cardiac' THEN '320' WHEN 'neuro' THEN '300'
        WHEN 'obstetric' THEN '300' ELSE '340' END),
  (SELECT count(*) = 0 FROM dimensional.fact_ward_stay s ANTI JOIN dimensional.fact_pathway_state p
    ON p.patient_id = s.patient_id AND p.state IN ('inpatient_discharged', 'deceased')
      AND p.entered_at = s.left_at WHERE s.left_at IS NOT NULL),
  (SELECT count(*) = (SELECT count(*) FROM (SELECT DISTINCT patient_id, pathway_number
    FROM dimensional.fact_admitted_care)) FROM dimensional.fact_ward_stay);

-- @ README-overlay.md
-- > A stay names no clinical event, but {every stay starts at its spell's `ward_assignment`
--   milestone}
SELECT count(*) = 0 FROM dimensional.fact_ward_stay s ANTI JOIN dimensional.fact_admitted_care m
  ON m.patient_id = s.patient_id AND m.occurred_at = s.assigned_at
    AND m.milestone = 'ward_assignment';

-- @ README-overlay.md
-- > ({} stays, {} `ward_assignment` milestones, {one each}).
SELECT (SELECT count(*) FROM dimensional.fact_ward_stay),
  (SELECT count(*) FROM dimensional.fact_admitted_care WHERE milestone = 'ward_assignment'),
  (SELECT count(*) = count(DISTINCT (s.ward_id, s.sequence_number))
      AND count(*) = count(DISTINCT m.event_id)
    FROM dimensional.fact_ward_stay s JOIN dimensional.fact_admitted_care m
      ON m.patient_id = s.patient_id AND m.occurred_at = s.assigned_at
        AND m.milestone = 'ward_assignment');

-- @ README-overlay.md
-- > {The consultants of a specialty share one queue, and so do its wards} (`dim_specialty_queue`: {}
--   queues, `dim_specialty_queue.waiting_for` saying which resource). {A patient who finds every
--   consultant or every bed of their specialty taken waits in that queue}, {sickest first}
-- No patient left the queue while a patient of higher priority went on waiting in it.
SELECT
  (SELECT count(*) = count(DISTINCT (waiting_for, main_specialty_code))
    FROM dimensional.dim_specialty_queue),
  (SELECT count(*) FROM dimensional.dim_specialty_queue),
  (SELECT count(*) > 0 AND bool_and(taken = beds) FROM bed_waits)
    AND (SELECT count(*) > 0 AND bool_and(carried = capacity) FROM consultant_waits),
  (SELECT count(*) = 0 FROM dimensional.fact_specialty_queue_wait w
    JOIN dimensional.fact_specialty_queue_wait o ON o.specialty_queue_id = w.specialty_queue_id
      AND o.enqueued_at < w.left_at AND o.left_at > w.left_at AND o.priority > w.priority);

-- @ README-overlay.md
-- > {Each wait ends at the instant its hold starts}: the {} bed waits at their
--   `fact_ward_stay.assigned_at`, the {} consultant waits at their
--   `fact_consultant_allocation.allocated_at`, {with the same `allocation_reason`}.
SELECT count(*) FILTER (WHERE bed OR consultant) = count(*),
  count(*) FILTER (WHERE waiting_for = 'ward' AND bed),
  count(*) FILTER (WHERE waiting_for = 'consultant' AND consultant),
  bool_and(same_reason) FILTER (WHERE waiting_for = 'consultant')
FROM (
  SELECT q.waiting_for,
    EXISTS (FROM dimensional.fact_ward_stay s
      WHERE s.patient_id = w.patient_id AND s.assigned_at = w.left_at) AS bed,
    EXISTS (FROM dimensional.fact_consultant_allocation a
      WHERE a.patient_id = w.patient_id AND a.allocated_at = w.left_at) AS consultant,
    EXISTS (FROM dimensional.fact_consultant_allocation a
      WHERE a.patient_id = w.patient_id AND a.allocated_at = w.left_at
        AND a.allocation_reason = w.allocation_reason) AS same_reason
  FROM dimensional.fact_specialty_queue_wait w
  JOIN dimensional.dim_specialty_queue q USING (specialty_queue_id)
);

-- @ README-overlay.md
-- > Here {none did}: every one of the {} waits {ends at its hold}.
SELECT count(*) FILTER (WHERE NOT held) = 0, count(*), count(*) FILTER (WHERE held) = count(*)
FROM (
  SELECT EXISTS (FROM dimensional.fact_ward_stay s
      WHERE s.patient_id = w.patient_id AND s.assigned_at = w.left_at)
    OR EXISTS (FROM dimensional.fact_consultant_allocation a
      WHERE a.patient_id = w.patient_id AND a.allocated_at = w.left_at) AS held
  FROM dimensional.fact_specialty_queue_wait w
);

-- @ README-overlay.md
-- > {There are only} {} waits in {} years, and {only half of them are winter pressure}: {} start
--   between November and March. The biggest run of consultant waits is {April 2024} ({}), and {the
--   bed waits all fall in December 2025}.
WITH w AS (
  SELECT waiting_for, enqueued_at, month(enqueued_at) >= 11 OR month(enqueued_at) <= 3 AS in_winter
  FROM dimensional.fact_specialty_queue_wait JOIN dimensional.dim_specialty_queue
    USING (specialty_queue_id)
), months AS (
  SELECT date_trunc('month', enqueued_at) AS month, count(*) AS waits FROM w
  WHERE waiting_for = 'consultant' GROUP BY 1
)
SELECT count(*) < 50, count(*), (SELECT count(DISTINCT year) FROM dimensional.dim_date),
  count(*) FILTER (WHERE in_winter) = count(*) / 2,
  count(*) FILTER (WHERE in_winter),
  (SELECT arg_max(month, waits) = DATE '2024-04-01' FROM months),
  (SELECT max(waits) FROM months),
  bool_and(date_trunc('month', enqueued_at) = DATE '2025-12-01') FILTER (WHERE waiting_for = 'ward')
FROM w;

-- @ README-overlay.md
-- > Specialty {}'s consultants make {} of the waits: {} admitted patients waiting to be triaged in
--   (a median {} hours, the longest {}) and {} on the day of surgery (median {}, longest {}). {The 9
--   bed waits are all on specialty 340's wards} (median {} hours).
SELECT min(main_specialty_code) FILTER (WHERE waiting_for = 'consultant'),
  count(*) FILTER (WHERE waiting_for = 'consultant' AND main_specialty_code = '300'),
  count(*) FILTER (WHERE main_specialty_code = '300' AND allocation_reason = 'inpatient_admission'),
  median(hours) FILTER (WHERE main_specialty_code = '300' AND allocation_reason = 'inpatient_admission'),
  max(hours) FILTER (WHERE main_specialty_code = '300' AND allocation_reason = 'inpatient_admission'),
  count(*) FILTER (WHERE main_specialty_code = '300' AND allocation_reason = 'operation'),
  median(hours) FILTER (WHERE main_specialty_code = '300' AND allocation_reason = 'operation'),
  max(hours) FILTER (WHERE main_specialty_code = '300' AND allocation_reason = 'operation'),
  count(*) FILTER (WHERE waiting_for = 'ward') = 9
    AND bool_and(main_specialty_code = '340') FILTER (WHERE waiting_for = 'ward'),
  median(hours) FILTER (WHERE waiting_for = 'ward')
FROM (
  SELECT *, epoch(left_at - enqueued_at) / 3600 AS hours
  FROM dimensional.fact_specialty_queue_wait JOIN dimensional.dim_specialty_queue
    USING (specialty_queue_id)
);

-- @ README-overlay.md
-- > {how much longer the patient waited once the consultant or the bed was theirs}, in nanoseconds
--   (BIGINT; {divide by 60e9 for minutes}): {} minutes on average on the admission waits, {} on the
--   others.
-- The bed is assigned that much later than the consultant, in minutes.
SELECT
  (SELECT count(*) = (SELECT count(*) FROM admission_waits) AND bool_and(s.assigned_at > w.left_at) FROM admission_waits w
    JOIN dimensional.fact_ward_stay s USING (patient_id)
    WHERE s.assigned_at BETWEEN w.left_at AND w.left_at + INTERVAL 1 DAY),
  (SELECT bool_and(abs(epoch(s.assigned_at - w.left_at) / 60 - w.acquired_delay_ns / 60e9) < 0.001)
    FROM admission_waits w JOIN dimensional.fact_ward_stay s USING (patient_id)
    WHERE s.assigned_at BETWEEN w.left_at AND w.left_at + INTERVAL 1 DAY),
  avg(acquired_delay_ns) FILTER (WHERE allocation_reason = 'inpatient_admission') / 60e9,
  max(acquired_delay_ns) FILTER (WHERE allocation_reason <> 'inpatient_admission')
FROM dimensional.fact_specialty_queue_wait;

-- @ README-overlay.md
-- > {`fact_pathway_state` holds every pathway's state intervals} ({} rows)
SELECT count(DISTINCT pathway_type) = 9
    AND (SELECT count(DISTINCT pathway) = 9 FROM source.clinical_events), count(*)
FROM dimensional.fact_pathway_state;

-- @ README-overlay.md
-- > {A patient who never entered a pathway has no rows for it}, so {counting rows or averaging
--   durations per `pathway_type` counts only patients who entered}.
SELECT (SELECT count(*) = 0 FROM dimensional.fact_pathway_state s
    JOIN source.patients p ON p.id = s.patient_id
    WHERE (s.pathway_type = 'cancer_pathway' AND p.cancer_pathway_status IS NULL)
      OR (s.pathway_type = 'inpatient_spell' AND p.inpatient_spell_status IS NULL)
      OR (s.pathway_type = 'ed_attendance' AND p.ed_attendance_status IS NULL)),
  (SELECT count(DISTINCT patient_id) FROM dimensional.fact_pathway_state
    WHERE pathway_type = 'inpatient_spell') < (SELECT count(*) FROM source.patients);

-- @ README-overlay.md
-- > {One journey table over nine pathways}
SELECT count(DISTINCT pathway_type) = 9 FROM dimensional.fact_pathway_state;

-- @ README-overlay.md
-- > A row ends when the state changes or when the pathway starts again: {the next pass's first row
--   opens with `fact_pathway_state.pathway_number` one higher}
SELECT count(*) > 1000 AND bool_and(pathway_number = before + 1) FROM (
  SELECT pathway_number, lag(pathway_number) OVER (
    PARTITION BY patient_id, pathway_type ORDER BY entered_at) AS before
  FROM dimensional.fact_pathway_state
) WHERE pathway_number <> before;

-- @ README-overlay.md
-- > A `discharged_home` or `admitted` row of the ed_attendance journey stays open
--   (`fact_pathway_state.exited_at` NULL) {until the patient's next arrival}, which for {} of {} home
--   discharges never comes.
SELECT bool_and(exited_at = next_arrival) FILTER (WHERE exited_at IS NOT NULL),
  count(*) FILTER (WHERE state = 'discharged_home' AND exited_at IS NULL),
  count(*) FILTER (WHERE state = 'discharged_home')
FROM (
  SELECT state, exited_at, entered_at, min(entered_at) FILTER (WHERE state = 'arrived') OVER (
    PARTITION BY patient_id ORDER BY entered_at
    ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS next_arrival
  FROM dimensional.fact_pathway_state WHERE pathway_type = 'ed_attendance'
) WHERE state IN ('discharged_home', 'admitted');

-- @ README-overlay.md
-- > {Two `pathway` columns, one vocabulary}.** `fact_pathway_state.pathway_type` and
--   `fact_waiting_list_deterioration.pathway` {both hold the bare pathway name} (`ed_attendance`,
--   `cancer_pathway`, ...), so {a deterioration joins its journey on `(patient_id, pathway_number)`
--   and `pathway_type = pathway`}.
SELECT
  (SELECT count(*) = 2 FROM duckdb_columns() WHERE database_name = 'dimensional'
    AND table_name LIKE 'fact_%' AND column_name IN ('pathway', 'pathway_type')),
  (SELECT count(*) = 0 FROM dimensional.fact_waiting_list_deterioration d
    ANTI JOIN dimensional.fact_pathway_state s ON s.pathway_type = d.pathway),
  (SELECT count(*) = 0 FROM dimensional.fact_waiting_list_deterioration d
    ANTI JOIN dimensional.fact_pathway_state s ON s.pathway_type = d.pathway
      AND s.patient_id = d.patient_id AND s.pathway_number = d.pathway_number);

-- @ README-overlay.md
-- > It counts one patient's passes through one pathway, so {the second A&E attendance and the second
--   inpatient spell both carry 2 and are unrelated}. Joining `fact_emergency_care` to
--   `fact_admitted_care` on `(patient_id, pathway_number)` links {} pairs, {} of them an admission
--   *before* its supposed A&E arrival.
SELECT
  count(*) FILTER (WHERE pathway_number = 2 AND admitted_at <> departed_at
    AND NOT admitted_at BETWEEN departed_at AND departed_at + INTERVAL 1 SECOND) > 0,
  count(*), count(*) FILTER (WHERE admitted_at < arrived_at)
FROM attendances JOIN (
  SELECT patient_id, pathway_number, occurred_at AS admitted_at
  FROM dimensional.fact_admitted_care WHERE milestone = 'admission'
) USING (patient_id, pathway_number);

-- @ README-overlay.md
-- > {(the `admission` milestone lands within a second of the A&E `admitted` state entry} on all {}
--   conversions), the same technique real NHS data linkage uses. The other {} spells {start from a
--   readmission, not from A&E}.
SELECT count(*) FILTER (WHERE after_ed) = (SELECT count(*) FROM dimensional.fact_pathway_state
    WHERE pathway_type = 'ed_attendance' AND state = 'admitted'),
  count(*) FILTER (WHERE after_ed),
  count(*) FILTER (WHERE NOT after_ed),
  bool_and(after_readmitting) FILTER (WHERE NOT after_ed)
FROM (
  SELECT EXISTS (FROM dimensional.fact_pathway_state s WHERE s.patient_id = a.patient_id
      AND s.pathway_type = 'ed_attendance' AND s.state = 'admitted'
      AND a.occurred_at BETWEEN s.entered_at AND s.entered_at + INTERVAL 1 SECOND) AS after_ed,
    EXISTS (FROM dimensional.fact_pathway_state s WHERE s.patient_id = a.patient_id
      AND s.pathway_type = 'post_discharge_followup' AND s.state = 'readmitting'
      AND a.occurred_at BETWEEN s.entered_at AND s.entered_at + INTERVAL 1 DAY)
      AS after_readmitting
  FROM dimensional.fact_admitted_care a WHERE a.milestone = 'admission'
);

-- @ README-overlay.md
-- > {} version rows over {} patients (up to {} versions of one person). {Each new version changes at
--   least one of `dim_patient.status`, `dim_patient.admission_count`, `dim_patient.hai_status`,
--   `dim_patient.surgical_referred` or `dim_patient.cancer_referred`}; {} of the {} version
--   transitions change `status`.
WITH v AS (
  SELECT *, row_number() OVER w AS version, lag(status) OVER w AS s, lag(admission_count) OVER w AS a,
    lag(hai_status) OVER w AS h, lag(surgical_referred) OVER w AS o, lag(cancer_referred) OVER w AS c
  FROM dimensional.dim_patient WINDOW w AS (PARTITION BY patient_id ORDER BY valid_from)
)
SELECT count(*), count(DISTINCT patient_id), max(version),
  bool_and((s, a, h, o, c) IS DISTINCT FROM
      (status, admission_count, hai_status, surgical_referred, cancer_referred))
    FILTER (WHERE version > 1),
  count(*) FILTER (WHERE version > 1 AND s IS DISTINCT FROM status),
  count(*) FILTER (WHERE version > 1)
FROM v;

-- @ README-overlay.md
-- > {} patient-days carry more than one `dim_patient` version (up to {}: {a patient can be `in_ed`
--   and `admitted` within one afternoon})
SELECT count(*), max(versions), bool_or(in_ed_then_admitted)
FROM (
  SELECT count(*) AS versions,
    bool_or(status = 'in_ed' AND hour(valid_from) >= 12)
      AND bool_or(status = 'admitted' AND hour(valid_from) BETWEEN 12 AND 17) AS in_ed_then_admitted
  FROM dimensional.dim_patient GROUP BY patient_id, valid_from_date_key HAVING count(*) > 1
);

-- @ README-overlay.md
-- > {There are no zero-length versions}
SELECT bool_and(valid_to > valid_from) FROM dimensional.dim_patient WHERE valid_to IS NOT NULL;

-- @ README-overlay.md
-- > ({mostly `discharged` / `op_attended` / `cancer_treatment_started`}, {} `deceased`)
SELECT (SELECT list(status ORDER BY n DESC)[1:3] = ['discharged', 'op_attended',
      'cancer_treatment_started'] AND sum(n) FILTER (WHERE status IN ('discharged', 'op_attended',
      'cancer_treatment_started')) > 0.5 * sum(n)
    FROM (SELECT status, count(*) AS n FROM dimensional.dim_patient WHERE valid_to IS NULL
      GROUP BY 1)),
  count(*) FROM dimensional.dim_patient WHERE valid_to IS NULL AND status = 'deceased';

-- @ README-overlay.md
-- > {It is every patient's first status, held from arrival until something replaces it}: {triage in
--   A&E for an emergency (`in_ed`), and for the others the clinic appointment kept or missed, the
--   review after an operation or the start of cancer treatment}. {No patient goes back to it}. It is
--   not "the row is live", not "currently an inpatient", and not "under no care": {a patient waiting
--   for an operation is `active`}.
WITH s AS (
  SELECT patient_id, status, entered_at, exited_at,
    row_number() OVER (PARTITION BY patient_id ORDER BY entered_at) AS place,
    lead(status) OVER (PARTITION BY patient_id ORDER BY entered_at) AS next_status
  FROM dimensional.fact_patient_status
), ends AS (
  SELECT s.*, p.pathway_type, p.created_at, EXISTS (
    FROM dimensional.fact_pathway_state j WHERE j.patient_id = s.patient_id
      AND j.entered_at = s.exited_at AND j.state = CASE s.next_status WHEN 'in_ed' THEN 'triaged'
        WHEN 'op_attended' THEN 'attended_done' WHEN 'op_dna' THEN 'dna_done'
        WHEN 'post_op_review' THEN 'post_op_review'
        WHEN 'cancer_treatment_started' THEN 'treatment_started' END) AS at_its_step
  FROM s JOIN source.patients p ON p.id = s.patient_id WHERE s.status = 'active'
)
SELECT
  count(*) = (SELECT count(*) FROM source.patients) AND bool_and(place = 1 AND entered_at = created_at),
  bool_and(at_its_step AND (next_status = 'in_ed') = (pathway_type = 'emergency'))
    FILTER (WHERE next_status IS NOT NULL),
  max(place) = 1,
  (SELECT count(*) = 0 FROM dimensional.fact_pathway_state j JOIN ends e USING (patient_id)
    WHERE j.pathway_type = 'surgical_pathway' AND j.state LIKE 'awaiting_surgeon_%'
      AND NOT (j.entered_at >= e.entered_at
        AND (e.exited_at IS NULL OR j.entered_at < e.exited_at)))
FROM ends;

-- @ README-overlay.md
-- > `fact_emergency_care` counts milestones ({}), not attendances ({}): count distinct
SELECT count(*), count(DISTINCT (patient_id, pathway_number)) FROM dimensional.fact_emergency_care;

-- @ README-overlay.md
-- > {An operation is two milestone rows}.** {Each operation records two `surgery_performed` events at
--   one instant}, {one naming the procedure (`fact_procedure`) and one the theatre
--   (`fact_operation`)}, and {each pre-op assessment two `pre_op_assessment` events}: {}
--   `surgery_performed` rows are {} operations.
SELECT
  bool_and(events = 2) FILTER (WHERE milestone = 'surgery_performed'),
  bool_and(events = 2 AND instants = 1) FILTER (WHERE milestone = 'surgery_performed'),
  bool_and(procedures = 1 AND theatres = 1) FILTER (WHERE milestone = 'surgery_performed'),
  bool_and(events = 2) FILTER (WHERE milestone = 'pre_op_assessment'),
  sum(events) FILTER (WHERE milestone = 'surgery_performed'),
  count(*) FILTER (WHERE milestone = 'surgery_performed')
FROM (
  SELECT m.milestone, count(*) AS events, count(DISTINCT m.occurred_at) AS instants,
    count(p.event_id) AS procedures, count(t.event_id) AS theatres
  FROM dimensional.fact_surgical_pathway m
  LEFT JOIN dimensional.fact_procedure p USING (event_id)
  LEFT JOIN dimensional.fact_operation t USING (event_id)
  GROUP BY m.patient_id, m.pathway_number, m.milestone
);

-- @ README-overlay.md
-- > an operation's theatre row has `fact_surgical_pathway.theatre_id` ({}), its procedure row
--   `fact_surgical_pathway.procedure_id` ({}); a pre-op assessment's procedure pick has
--   `procedure_id` ({}), the assessment itself neither ({}). {`surgeon_assigned` and
--   `recovery_started` rows fill neither}.
SELECT
  count(theatre_id) FILTER (WHERE milestone = 'surgery_performed' AND procedure_id IS NULL),
  count(procedure_id) FILTER (WHERE milestone = 'surgery_performed' AND theatre_id IS NULL),
  count(procedure_id) FILTER (WHERE milestone = 'pre_op_assessment'),
  count(*) FILTER (WHERE milestone = 'pre_op_assessment' AND procedure_id IS NULL
    AND theatre_id IS NULL),
  count(coalesce(theatre_id, procedure_id))
    FILTER (WHERE milestone IN ('surgeon_assigned', 'recovery_started')) = 0
FROM dimensional.fact_surgical_pathway;

-- @ README-overlay.md
-- > `fact_medication_administration` carries {} rows over {} spells ({several medicines per
--   `medication_administered` event}); {its `event_id` joins `fact_admitted_care.event_id`}
SELECT count(*), count(DISTINCT (m.patient_id, m.pathway_number)),
  max(f.sequence_number) >= 2, count(m.event_id) = count(*)
FROM dimensional.fact_medication_administration f
LEFT JOIN dimensional.fact_admitted_care m USING (event_id);

-- @ README-overlay.md
-- > `dim_clinical_event` is there to carry each event's own number, {the one the app database uses},
--   {to all the care facts}.
SELECT
  (SELECT bool_and(e.occurred_at = s.occurred_at AND e.milestone = s.event_type)
      AND count(*) = (SELECT count(*) FROM source.clinical_events)
    FROM dimensional.dim_clinical_event e JOIN source.clinical_events s ON s.id = e.event_id),
  (SELECT count(*) = 0 FROM care_events c ANTI JOIN dimensional.dim_clinical_event e
    ON e.event_id = c.event_id AND e.occurred_at = c.occurred_at);

-- @ README-overlay.md
-- > `fact_procedure` carries one row per naming: {} = {} planned (`pre_op_assessment`) + {} performed
--   (`surgery_performed`). Income over bridge rows without the milestone filter {more than doubles}
--   ({} vs {} in tariff).
SELECT count(*), count(*) FILTER (WHERE m.milestone = 'pre_op_assessment'),
  count(*) FILTER (WHERE m.milestone = 'surgery_performed'),
  sum(tariff_gbp) > 2 * sum(tariff_gbp) FILTER (WHERE m.milestone = 'surgery_performed'),
  sum(tariff_gbp), sum(tariff_gbp) FILTER (WHERE m.milestone = 'surgery_performed')
FROM dimensional.fact_procedure p JOIN dimensional.dim_procedure USING (procedure_id)
LEFT JOIN dimensional.fact_surgical_pathway m USING (event_id);

-- @ README-overlay.md
-- > In this extract {no theatre-day goes over it} ({THTR_001 reaches its 2} on {} days, {the others
--   never}), so {utilisation tops out at 100%}
SELECT max(sessions - sessions_per_day) = 0,
  max(sessions) FILTER (WHERE theatre_id = 'THTR_001') = 2
    AND min(sessions_per_day) FILTER (WHERE theatre_id = 'THTR_001') = 2,
  count(*) FILTER (WHERE theatre_id = 'THTR_001' AND sessions = sessions_per_day),
  count(*) FILTER (WHERE theatre_id <> 'THTR_001' AND sessions = sessions_per_day) = 0,
  max(100 * sessions / sessions_per_day) = 100
FROM (
  SELECT theatre_id, used_date_key, count(*) AS sessions
  FROM dimensional.fact_operation GROUP BY ALL
) JOIN dimensional.dim_theatre USING (theatre_id);

-- @ README-overlay.md
-- > {`dim_patient.comorbidity_count` is `VARCHAR`, because its top band is `4_plus`}
SELECT max(comorbidity_count) = '4_plus' AND min(typeof(comorbidity_count)) = 'VARCHAR'
  AND count(*) FILTER (WHERE try_cast(comorbidity_count AS INT) IS NULL
    AND comorbidity_count <> '4_plus') = 0
FROM dimensional.dim_patient;

-- @ README-overlay.md
-- > Here {every patient is invited once} ({} invitations, {} patients), so {each answer is a change
--   and the counts agree}: the survey journey has {} outcomes (`responded` + `no_response` on the
--   fft_survey rows of `fact_pathway_state`) and the fact has {}, {each at a survey outcome's
--   instant}; the other {} invitations have no outcome yet at the extract's end.
WITH outcomes AS (
  SELECT patient_id, entered_at FROM dimensional.fact_pathway_state
  WHERE pathway_type = 'fft_survey' AND state IN ('responded', 'no_response')
)
SELECT count(*) = count(DISTINCT patient_id), count(*), count(DISTINCT patient_id),
  (SELECT count(*) FROM outcomes) = (SELECT count(*) FROM dimensional.fact_fft_response),
  (SELECT count(*) FROM outcomes), (SELECT count(*) FROM dimensional.fact_fft_response),
  (SELECT count(*) = 0 FROM dimensional.fact_fft_response r ANTI JOIN outcomes o
    ON o.patient_id = r.patient_id AND o.entered_at = r.recorded_at),
  count(*) - (SELECT count(*) FROM outcomes)
FROM dimensional.fact_fft;

-- @ README-overlay.md
-- > {A booking (`fact_booking`) names exactly one of `fact_booking.outpatient_clinic_id`,
--   `fact_booking.cancer_clinic_id` or `fact_booking.operating_list_id`}; {the other two are NULL}.
--   The clinic ids are each book's own record index, {} to {}
SELECT bool_and((outpatient_clinic_id IS NOT NULL)::INT + (cancer_clinic_id IS NOT NULL)::INT
    + (operating_list_id IS NOT NULL)::INT = 1),
  bool_and((outpatient_clinic_id IS NULL)::INT + (cancer_clinic_id IS NULL)::INT
    + (operating_list_id IS NULL)::INT = 2),
  least(min(outpatient_clinic_id), min(cancer_clinic_id), min(operating_list_id)),
  greatest(max(outpatient_clinic_id), max(cancer_clinic_id), max(operating_list_id))
FROM dimensional.fact_booking;

-- @ README-overlay.md
-- > {`fact_booking` spans all three books}. Its outpatient-clinic slice ({} attended / {} no-show)
--   {matches `fact_outpatient`'s `appointment_attended` / `appointment_dna` exactly}; its
--   cancer-clinic attendances ({}) {match `cancer_first_seen`}; its operating-list attendances ({})
--   {match the operations}
SELECT count(DISTINCT book) = 3,
  count(*) FILTER (WHERE book = 'outpatient_clinic' AND status = 'attended'),
  count(*) FILTER (WHERE book = 'outpatient_clinic' AND status = 'no_show'),
  count(*) FILTER (WHERE book = 'outpatient_clinic' AND status = 'attended') = (
      SELECT count(*) FROM dimensional.fact_outpatient WHERE milestone = 'appointment_attended')
    AND count(*) FILTER (WHERE book = 'outpatient_clinic' AND status = 'no_show') = (
      SELECT count(*) FROM dimensional.fact_outpatient WHERE milestone = 'appointment_dna'),
  count(*) FILTER (WHERE book = 'cancer_clinic' AND status = 'attended'),
  count(*) FILTER (WHERE book = 'cancer_clinic' AND status = 'attended') = (
    SELECT count(*) FROM dimensional.fact_cancer_pathway WHERE milestone = 'cancer_first_seen'),
  count(*) FILTER (WHERE book = 'operating_list' AND status = 'attended'),
  count(*) FILTER (WHERE book = 'operating_list' AND status = 'attended') = (
    SELECT count(DISTINCT (patient_id, pathway_number)) FROM dimensional.fact_surgical_pathway
    WHERE milestone = 'surgery_performed')
FROM bookings;

-- @ README-overlay.md
-- > {Respiratory medicine's extra sessions are in no table}.** Specialty {} runs extra cancer clinics
--   and operating lists from {} and extra outpatient clinics from {}, {to the end of the data}, and
--   {its booking waits shorten in the months after each}, {until a winter lengthens them again}.
--   {The tables show the shorter waits} and not the cause
-- In each kind of diary: a shorter mean wait three to six months on than in the month the extra
-- sessions begin; a longer one in January to March 2025 than in the three months before; a quarter
-- off the wait of the three months before the sessions by 2025.
WITH waits AS (
  SELECT book, begins,
    avg(wait_days) FILTER (WHERE requested_at BETWEEN begins - INTERVAL 3 MONTH AND begins) AS before,
    avg(wait_days) FILTER (WHERE requested_at BETWEEN begins AND begins + INTERVAL 1 MONTH) AS at_start,
    avg(wait_days) FILTER (WHERE requested_at BETWEEN begins + INTERVAL 3 MONTH
      AND begins + INTERVAL 6 MONTH) AS soon_after,
    avg(wait_days) FILTER (WHERE requested_at BETWEEN '2024-10-01' AND '2025-01-01') AS autumn,
    avg(wait_days) FILTER (WHERE requested_at BETWEEN '2025-01-01' AND '2025-04-01') AS winter,
    avg(wait_days) FILTER (WHERE asked_in = 2025) AS in_2025
  FROM bookings JOIN extra_sessions USING (book) WHERE specialty = '340' GROUP BY ALL
)
SELECT
  (SELECT count(*) = 0 FROM duckdb_columns() WHERE database_name = 'dimensional'
    AND (column_name LIKE '%modulation%' OR column_name LIKE '%factor%' OR column_name LIKE '%extra%')),
  (SELECT min(main_specialty_code) FROM extra_sessions HAVING count(DISTINCT main_specialty_code) = 1),
  (SELECT min(begins)::DATE FROM extra_sessions WHERE book IN ('cancer_clinic', 'operating_list')
    HAVING count(DISTINCT begins) = 1),
  (SELECT begins::DATE FROM extra_sessions WHERE book = 'outpatient_clinic'),
  (SELECT bool_and(ends >= TIMESTAMP '2025-12-31') FROM extra_sessions),
  (SELECT count(*) = 3 AND bool_and(soon_after < at_start) FROM waits),
  (SELECT bool_and(winter > autumn) FROM waits),
  (SELECT bool_and(in_2025 < 0.75 * before) FROM waits);

-- @ README-overlay.md
-- > `fact_booking.status` is the status at the extract's end, and every one of the {} bookings still
--   `confirmed` {opens after it} (up to {}).
SELECT count(*), bool_and(opening_at >= TIMESTAMP '2025-12-31'), max(opening_at)::DATE
FROM dimensional.fact_booking WHERE status = 'confirmed';

-- @ README-overlay.md
-- > a join from it to `dim_date` drops {} of the {}. The other {} open on {}, the calendar's last day.
SELECT count(*) FILTER (WHERE d.date IS NULL), count(*), count(d.date), max(d.date)
FROM dimensional.fact_booking b LEFT JOIN dimensional.dim_date d ON d.date = b.opening_at::DATE
WHERE b.status = 'confirmed';

-- @ README.md
-- > the answer key (`base.yaml`) adds {what those two leave out}
SELECT count(*) = 8 FROM duckdb_columns()
WHERE database_name = 'base' AND table_name = 'patients' AND column_name NOT IN (
  SELECT column_name FROM duckdb_columns() WHERE database_name IN ('source', 'dimensional'))
  AND column_name NOT LIKE '%_key';

-- @ README.md
-- > The answer key: {one table per kind}, {everything the bundle holds of each but `origin`,
--   `origin_number` and a few times (a record's last change, a patient's entry into the current state
--   of a pathway, an appointment's attendance)}, {the same ids as `source.yaml`}
-- The bundle's columns of the kinds that name no other record, less those, are the answer key's.
SELECT
  (SELECT count(*) FROM duckdb_tables() WHERE database_name = 'base')
    = (SELECT count(*) FROM duckdb_tables() WHERE database_name = 'bundle'
      AND table_name LIKE 'records\_\_%' ESCAPE '\'),
  (SELECT list(columns ORDER BY kind) FROM (
    SELECT table_name AS kind, count(*) AS columns FROM duckdb_columns()
    WHERE database_name = 'bundle' AND table_name IN ('records__patient', 'records__theatre',
        'records__operating_list', 'records__engine__queue', 'records__engine__decision')
      AND column_name NOT IN ('fork_path', 'record_id', 'origin', 'origin_number',
        'last_mutation_sim_time', 'prop__attended_at')
      AND column_name NOT LIKE 'prop\_\_entered\_\_%' ESCAPE '\' GROUP BY 1))
  = (SELECT list(columns ORDER BY kind) FROM (
    SELECT CASE table_name WHEN 'clinical_events' THEN 'records__engine__decision'
        WHEN 'specialty_queues' THEN 'records__engine__queue'
        WHEN 'operating_lists' THEN 'records__operating_list'
        WHEN 'patients' THEN 'records__patient' ELSE 'records__theatre' END AS kind,
      count(*) AS columns FROM duckdb_columns()
    WHERE database_name = 'base' AND table_name IN ('patients', 'theatres', 'operating_lists',
      'specialty_queues', 'clinical_events') GROUP BY 1)),
  (SELECT count(*) = 0 FROM base.patients b ANTI JOIN source.patients s ON s.id = b.patient_id)
    AND (SELECT count(*) = 0 FROM base.clinical_events b ANTI JOIN source.clinical_events s
      ON s.id = b.event_key AND s.occurred_at = b.occurred_at AND s.patient_id = b.patient_id)
    AND (SELECT count(*) = 0 FROM base.appointments b ANTI JOIN source.appointments s
      ON s.id = b.appointment_key AND s.patient_id = b.patient_id
        AND s.appointment_at = b.appointment_at);

-- @ README.md
-- > including {the pathway dice rolled at arrival that the warehouse and the app database leave out}
SELECT count(DISTINCT column_name) = 7 AND count(*) = 7 FROM duckdb_columns()
WHERE database_name IN ('base', 'source', 'dimensional') AND column_name IN (
  'admission_disposition', 'diagnostic_required', 'outpatient_diagnostic_required',
  'diagnostic_test_type', 'suspicious_finding', 'surgical_indicated', 'procedure_code');

-- @ README.md
-- > The app database going live as CDC, {joinable against the source export by the same ids}
SELECT (SELECT count(*) = 0 FROM stream."nhs.clinical_event" m ANTI JOIN source.clinical_events e
    ON e.id = (m.after ->> 'event_id')::BIGINT AND e.patient_id = (m.after ->> 'patient_id')
      AND e.event_type = (m.after ->> 'event_type'))
  AND (SELECT count(*) = 0 FROM stream."nhs.appointment" m ANTI JOIN source.appointments a
    ON a.id = (m.after ->> 'appointment_id')::BIGINT AND a.patient_id = (m.after ->> 'patient_id'));

-- @ README.md
-- > `dim_clinical_event` is there to carry each event's own number, the one the app database uses,
--   {to every care fact}
SELECT count(*) = 0 FROM care_events c ANTI JOIN dimensional.dim_clinical_event e
  ON e.event_id = c.event_id AND e.occurred_at = c.occurred_at;

-- @ README-overlay.md
-- > The extract ends at midnight starting 31 December 2025, so that last date carries no activity and
--   {December 2025 is one day short}.
SELECT count(DISTINCT occurred_at::DATE) = 30 FROM dimensional.dim_clinical_event
WHERE occurred_at >= DATE '2025-12-01';

-- @ README-overlay.md
-- > {Three clinic books, three dimensions, one fk each}
SELECT count(DISTINCT book) = 3
  AND (SELECT count(*) = 3 FROM duckdb_columns() WHERE database_name = 'dimensional'
    AND table_name = 'fact_booking' AND column_name IN (
      'outpatient_clinic_id', 'cancer_clinic_id', 'operating_list_id'))
FROM bookings;

-- @ README-overlay.md
-- > {A procedure is named twice}
SELECT bool_and(namings = 2) FROM (
  SELECT count(*) AS namings, bool_or(m.milestone = 'surgery_performed') AS operated
  FROM dimensional.fact_procedure p JOIN dimensional.fact_surgical_pathway m USING (event_id)
  GROUP BY m.patient_id, m.pathway_number
) WHERE operated;

-- @ README-overlay.md
-- > The same holds for `fact_surgical_pathway.procedure_id`: {it is filled on the pre-op's procedure
--   pick as well as on the operation's procedure row}
SELECT list(DISTINCT milestone ORDER BY milestone) = ['pre_op_assessment', 'surgery_performed']
FROM dimensional.fact_surgical_pathway WHERE procedure_id IS NOT NULL;

-- @ README-overlay.md
-- > so `(patient_id, valid_from_date_key)` is {**not** unique}
SELECT count(*) > count(DISTINCT (patient_id, valid_from_date_key)) FROM dimensional.dim_patient;

-- @ README-overlay.md
-- > {No ward is ever over its beds}. {Occupancy changes only when a stay starts or ends}
SELECT
  (SELECT bool_and(occupied <= total_beds) FROM (
    SELECT ward_id, sum(delta) OVER (PARTITION BY ward_id ORDER BY moment, delta
      ROWS UNBOUNDED PRECEDING) AS occupied
    FROM (SELECT ward_id, assigned_at AS moment, 1 AS delta FROM dimensional.fact_ward_stay
      UNION ALL SELECT ward_id, left_at, -1 FROM dimensional.fact_ward_stay
      WHERE left_at IS NOT NULL)) JOIN dimensional.dim_ward USING (ward_id)),
  (SELECT count(*) = 0 FROM source.versions v ANTI JOIN (
      SELECT ward_id, assigned_at AS moment FROM dimensional.fact_ward_stay
      UNION SELECT ward_id, left_at FROM dimensional.fact_ward_stay) e
    ON e.ward_id = v.item_id AND e.moment = v.occurred_at
    WHERE v.item_type = 'ward' AND v.event = 'update');

-- @ README-overlay.md
-- > {No stay lacks one}
SELECT count(*) = 0 FROM dimensional.fact_ward_stay s ANTI JOIN dimensional.fact_admitted_care m
  ON m.patient_id = s.patient_id AND m.occurred_at = s.assigned_at
    AND m.milestone = 'ward_assignment';

-- @ README-overlay.md
-- > and {no `ward_assignment` milestone lacks its stay}
SELECT count(*) = 0 FROM dimensional.fact_admitted_care m ANTI JOIN dimensional.fact_ward_stay s
  ON m.patient_id = s.patient_id AND m.occurred_at = s.assigned_at
WHERE m.milestone = 'ward_assignment';

-- @ README-overlay.md
-- > {`dim_ward.total_beds` is both the estate's bed count and the most patients the ward can hold at
--   once}
SELECT bool_and(bed_capacity = total_beds) FROM base.wards;

-- The configs' descriptions.

-- @ dimensional.yaml
-- > {a new version opens whenever status, admission_count, hai_status or a referral flag changes}.
SELECT (SELECT count(*) FROM dimensional.dim_patient) = count(DISTINCT (record_id, sim_time))
FROM bundle.history WHERE kind = 'patient' AND property IN (
  'status', 'admission_count', 'hai_status', 'surgical_referred', 'cancer_referred');

-- @ dimensional.yaml, source.yaml
-- > {The patient's age in years when they first came to the trust}.
SELECT bool_and(age_at_first_contact = date_part('year', age(created_at, birth_date)))
FROM source.patients;

-- @ dimensional.yaml
-- > Index of Multiple Deprivation decile of the patient's home area: {} the most deprived, {} the
--   least.
SELECT min(imd_decile), max(imd_decile) FROM dimensional.dim_patient;

-- @ dimensional.yaml, base.yaml, source.yaml
-- > ({A&E attendances, inpatient spells and operations together}).
-- The consultants' caseload is the open holds of all three; no other hold exists.
SELECT count(DISTINCT allocation_reason) = 3 FROM dimensional.fact_consultant_allocation;

-- @ dimensional.yaml
-- > What its patients wait for: {consultant (a consultant of the specialty) or ward (a bed on a ward
--   of the specialty)}.
SELECT list(DISTINCT waiting_for ORDER BY waiting_for) = ['consultant', 'ward']
FROM dimensional.dim_specialty_queue;

-- @ dimensional.yaml, source.yaml
-- > The order waiting patients are taken in: {priority (sickest first)}.
-- Priority is 1 for a patient with no other illness and 5 for one with four or more.
SELECT (SELECT bool_and(priority_rule = 'priority') FROM dimensional.dim_specialty_queue)
  AND (SELECT count(*) = 0 FROM dimensional.fact_specialty_queue_wait w
    JOIN dimensional.fact_specialty_queue_wait o ON o.specialty_queue_id = w.specialty_queue_id
      AND o.enqueued_at < w.left_at AND o.left_at > w.left_at AND o.priority > w.priority)
  AND (SELECT bool_and(a.priority = 1 + left(p.comorbidity_count, 1)::INT)
    FROM dimensional.fact_consultant_allocation a JOIN source.patients p ON p.id = a.patient_id);

-- @ dimensional.yaml
-- > {The care facts hold the same events split by process, with their patients}.
SELECT count(*) = count(DISTINCT event_id)
  AND count(*) = (SELECT count(*) FROM dimensional.dim_clinical_event)
FROM care_events;

-- @ dimensional.yaml
-- > The event's number, from {}; {the same number as clinical_events.id in the app database and
--   event_id in the live feed}.
SELECT min(event_id), count(*) = count(s.id) AND count(*) = count(m.seq)
FROM dimensional.dim_clinical_event e
LEFT JOIN source.clinical_events s ON s.id = e.event_id AND s.occurred_at = e.occurred_at
LEFT JOIN stream."nhs.clinical_event" m ON (m.after ->> 'event_id')::BIGINT = e.event_id
  AND (m.after ->> 'patient_id') = s.patient_id;

-- @ dimensional.yaml
-- > {one row each time a patient is sent on to A&E, an outpatient referral, a cancer referral or
--   surgery}.
SELECT (SELECT count(*) FROM dimensional.fact_patient_intake) = count(*)
  AND list(DISTINCT state ORDER BY state) = ['routed_cancer', 'routed_elective',
    'routed_emergency', 'routed_surgical']
FROM dimensional.fact_pathway_state WHERE pathway_type = 'patient_intake' AND state <> 'routing';

-- @ dimensional.yaml
-- > Which time through this pathway it is for the patient, from {}; {patient_id, the pathway and
--   pathway_number together name one attendance, spell or referral}.
SELECT min(pathway_number),
  (SELECT max(n) = 1 FROM (
    SELECT count(*) AS n FROM source.clinical_events
    WHERE event_type IN ('ed_arrival', 'admission', 'referral_created', 'cancer_referral')
    GROUP BY patient_id, pathway, pathway_number))
FROM source.clinical_events;

-- @ dimensional.yaml
-- > {one row per arrival, triage, assessment or diagnosis}.
SELECT list(DISTINCT milestone ORDER BY milestone)
  = ['ed_arrival', 'ed_assessment', 'ed_diagnosis', 'triage'] FROM dimensional.fact_emergency_care;

-- @ dimensional.yaml
-- > What happened during each inpatient spell, {one row per milestone: the admission, the ward bed
--   taken, specialist care started, medicines given, a safety incident, intensive care, the patient
--   found medically fit, a delayed discharge assessed}. {The rows of one patient_id and
--   pathway_number are one spell}.
SELECT list(DISTINCT milestone ORDER BY milestone) = ['admission', 'dtoc_assessment', 'icu_care',
    'medically_fit', 'medication_administered', 'safety_incident', 'specialty_care_start',
    'ward_assignment'],
  (SELECT bool_and(admissions = 1) FROM (
    SELECT count(*) FILTER (WHERE milestone = 'admission') AS admissions
    FROM dimensional.fact_admitted_care GROUP BY patient_id, pathway_number))
FROM dimensional.fact_admitted_care;

-- @ dimensional.yaml
-- > {one row per referral, attendance or missed appointment (DNA)}.
SELECT list(DISTINCT milestone ORDER BY milestone)
  = ['appointment_attended', 'appointment_dna', 'referral_created'] FROM dimensional.fact_outpatient;

-- @ dimensional.yaml
-- > {one row per referral, first appointment, confirmed diagnosis or decision to treat}. {The first
--   treatment, where the 62-day standard ends, is not among them: it is the state treatment_started
--   in fact_pathway_state}.
SELECT list(DISTINCT milestone ORDER BY milestone) = ['cancer_diagnosis_confirmed',
  'cancer_first_seen', 'cancer_referral', 'cancer_treatment_decision'],
  (SELECT count(*) > 0 FROM dimensional.fact_pathway_state
    WHERE pathway_type = 'cancer_pathway' AND state = 'treatment_started')
FROM dimensional.fact_cancer_pathway;

-- @ dimensional.yaml
-- > {one row per pre-op assessment, surgeon assigned, operation or start of recovery}. {An operation
--   and a pre-op assessment are two rows each}; {theatre_id and procedure_id tell them apart}.
SELECT list(DISTINCT milestone ORDER BY milestone) = ['pre_op_assessment', 'recovery_started',
    'surgeon_assigned', 'surgery_performed'],
  (SELECT bool_and(n = 2) FROM (SELECT count(*) AS n FROM dimensional.fact_surgical_pathway
    WHERE milestone IN ('pre_op_assessment', 'surgery_performed')
    GROUP BY patient_id, pathway_number, milestone)),
  (SELECT bool_and(n = 1) FROM (SELECT count(*) AS n FROM dimensional.fact_surgical_pathway
    WHERE milestone IN ('pre_op_assessment', 'surgery_performed')
    GROUP BY patient_id, pathway_number, milestone, theatre_id IS NULL, procedure_id IS NULL))
FROM dimensional.fact_surgical_pathway;

-- @ dimensional.yaml
-- > The theatre an operation used; {filled on one of an operation's two surgery_performed rows (the
--   theatre row), NULL on every other row}.
SELECT count(theatre_id) = count(theatre_id) FILTER (WHERE milestone = 'surgery_performed')
  AND count(theatre_id) * 2 = count(*) FILTER (WHERE milestone = 'surgery_performed')
  AND count(theatre_id) = count(DISTINCT (patient_id, pathway_number))
    FILTER (WHERE theatre_id IS NOT NULL)
FROM dimensional.fact_surgical_pathway;

-- @ dimensional.yaml
-- > {filled on the pre_op_assessment row that picks it and on the surgery_performed row that performs
--   it}. {NULL on the theatre row, on the assessment itself, and on surgeon_assigned and
--   recovery_started}.
SELECT bool_and(milestone IN ('pre_op_assessment', 'surgery_performed'))
    FILTER (WHERE procedure_id IS NOT NULL),
  bool_and(procedure_id IS NULL)
    FILTER (WHERE theatre_id IS NOT NULL OR milestone IN ('surgeon_assigned', 'recovery_started'))
FROM dimensional.fact_surgical_pathway;

-- @ dimensional.yaml
-- > {one row per test ordered, test performed or result passed to the team that asked for it}.
SELECT list(DISTINCT milestone ORDER BY milestone) = ['diagnostic_ordered', 'diagnostic_performed',
  'diagnostic_result_communicated'] FROM dimensional.fact_diagnostics;

-- @ dimensional.yaml
-- > {one row per check on a patient at home}.
SELECT count(*) > 0 AND count(*) = count(s.patient_id)
FROM dimensional.fact_post_discharge m LEFT JOIN dimensional.fact_pathway_state s
  ON s.patient_id = m.patient_id AND s.pathway_type = 'post_discharge_followup'
    AND s.pathway_number = m.pathway_number AND s.state = 'at_home' AND s.entered_at = m.occurred_at;

-- @ dimensional.yaml
-- > {one row per medication picked for a spell}.
SELECT count(*) = count(DISTINCT (event_id, medication_id))
  AND count(DISTINCT event_id) = (SELECT count(*) FROM dimensional.fact_admitted_care
    WHERE milestone = 'admission')
FROM dimensional.fact_medication_administration;

-- @ dimensional.yaml
-- > {one row per test on a diagnostic order, and one more when it is performed}.
SELECT count(*) FILTER (WHERE m.milestone = 'diagnostic_ordered')
    = (SELECT count(*) FROM dimensional.fact_diagnostics WHERE milestone = 'diagnostic_ordered')
  AND count(*) FILTER (WHERE m.milestone = 'diagnostic_performed')
    = (SELECT count(*) FROM dimensional.fact_diagnostics WHERE milestone = 'diagnostic_performed')
  AND bool_and(m.milestone IN ('diagnostic_ordered', 'diagnostic_performed'))
FROM dimensional.fact_diagnostic_test JOIN dimensional.fact_diagnostics m USING (event_id);

-- @ dimensional.yaml
-- > {one row when a pre-op assessment picks the procedure, and one more when the operation performs
--   it}.
SELECT bool_and(m.milestone IN ('pre_op_assessment', 'surgery_performed')) AND count(*)
  = (SELECT count(DISTINCT (patient_id, pathway_number, milestone))
    FROM dimensional.fact_surgical_pathway
    WHERE milestone IN ('pre_op_assessment', 'surgery_performed'))
FROM dimensional.fact_procedure JOIN dimensional.fact_surgical_pathway m USING (event_id);

-- @ dimensional.yaml
-- > {One row per operation, with the patient and the theatre it used}.
SELECT count(*) = count(theatre_id) AND count(*) = count(patient_id) AND count(*) = (SELECT count(DISTINCT (patient_id, pathway_number))
  FROM dimensional.fact_surgical_pathway WHERE milestone = 'surgery_performed')
FROM dimensional.fact_operation;

-- @ dimensional.yaml
-- > {one row each time a waiting patient's condition worsened, on a cancer, outpatient or surgical
--   waiting list}.
-- Each falls while the patient waits for a slot of that pathway; some patients worsen twice.
SELECT count(*) = count(s.patient_id)
    AND bool_and(s.state LIKE 'awaiting\_%' ESCAPE '\')
    AND count(*) > count(DISTINCT d.patient_id)
FROM dimensional.fact_waiting_list_deterioration d LEFT JOIN dimensional.fact_pathway_state s
  ON s.patient_id = d.patient_id AND s.pathway_type = d.pathway
    AND s.pathway_number = d.pathway_number AND s.entered_at <= d.occurred_at
    AND (s.exited_at IS NULL OR d.occurred_at < s.exited_at);

-- @ dimensional.yaml
-- > The waiting list's pathway: {cancer_pathway, outpatient_pathway or surgical_pathway}.
SELECT list(DISTINCT pathway ORDER BY pathway)
  = ['cancer_pathway', 'outpatient_pathway', 'surgical_pathway']
FROM dimensional.fact_waiting_list_deterioration;

-- @ dimensional.yaml
-- > The booking's number, from {}; {the same number as appointments.id in the app database}.
SELECT min(booking_id), count(*) = count(a.id)
FROM dimensional.fact_booking b LEFT JOIN source.appointments a
  ON a.id = b.booking_id AND a.patient_id = b.patient_id AND a.appointment_at = b.opening_at;

-- @ dimensional.yaml
-- > The appointment slot assigned. {} bookings still confirmed at the end of the data {open after it}
--   ({up to July 2026})
SELECT count(*), bool_and(opening_at >= TIMESTAMP '2025-12-31'),
  date_trunc('month', max(opening_at)) = DATE '2026-07-01'
FROM dimensional.fact_booking WHERE status = 'confirmed';

-- @ dimensional.yaml
-- > The booking's status at the end of the data ({attended, no_show or still confirmed}); {the earlier
--   statuses it passed through are not in this table}.
SELECT list(DISTINCT status ORDER BY status) = ['attended', 'confirmed', 'no_show'],
  count(*) = count(DISTINCT booking_id)
    AND (SELECT count(*) > 0 FROM bundle.history WHERE kind = 'engine__booking' AND value = 'confirmed')
FROM dimensional.fact_booking;

-- @ dimensional.yaml
-- > {a spell takes a bed on a ward of its specialty and keeps it to discharge or death}.
SELECT count(*) = 0 FROM dimensional.fact_ward_stay s ANTI JOIN dimensional.fact_pathway_state p
  ON p.patient_id = s.patient_id AND p.pathway_type = 'inpatient_spell'
    AND p.state IN ('inpatient_discharged', 'deceased') AND p.entered_at = s.left_at
WHERE s.left_at IS NOT NULL;

-- @ dimensional.yaml
-- > The patient's clinical priority, {} to {}: {when every bed of the specialty is taken, the queue
--   gives the next free bed to the highest (sickest first)}.
SELECT min(priority), max(priority),
  (SELECT count(*) > 0 AND bool_and(taken = beds) FROM bed_waits)
    AND (SELECT count(*) = 0 FROM dimensional.fact_specialty_queue_wait w
      JOIN dimensional.fact_specialty_queue_wait o ON o.specialty_queue_id = w.specialty_queue_id
        AND o.enqueued_at < w.left_at AND o.left_at > w.left_at AND o.priority > w.priority)
FROM dimensional.fact_ward_stay;

-- @ dimensional.yaml
-- > {When the bed was freed (discharge or death)}; {NULL while the patient is still in it at the end
--   of the data}.
SELECT
  (SELECT count(*) = 0 FROM dimensional.fact_ward_stay s ANTI JOIN dimensional.fact_pathway_state p
    ON p.patient_id = s.patient_id AND p.state IN ('inpatient_discharged', 'deceased')
      AND p.entered_at = s.left_at WHERE s.left_at IS NOT NULL),
  (SELECT sum(occupied_beds) FROM source.wards) = count(*)
FROM dimensional.fact_ward_stay WHERE left_at IS NULL;

-- @ dimensional.yaml
-- > What the consultant was taken for: {ed_triage (an A&E attendance, from arrival on),
--   inpatient_admission (an inpatient spell, from admission on) or operation}.
-- Each hold begins as the patient enters the first state, or as their wait for a consultant ends.
SELECT count(*) = count(s.patient_id)
FROM dimensional.fact_consultant_allocation a LEFT JOIN dimensional.fact_pathway_state s
  ON s.patient_id = a.patient_id AND s.entered_at <= a.allocated_at
    AND (s.exited_at IS NULL OR a.allocated_at < s.exited_at)
    AND (s.pathway_type, s.state) = CASE a.allocation_reason
      WHEN 'ed_triage' THEN ('ed_attendance', 'arrived')
      WHEN 'inpatient_admission' THEN ('inpatient_spell', 'admission_triage')
      WHEN 'operation' THEN ('surgical_pathway', 'surgery_performed') END
    AND (s.entered_at = a.allocated_at OR a.allocation_reason = 'inpatient_admission');

-- @ dimensional.yaml
-- > The patient's clinical priority, {} to {} ({5 the sickest}).
SELECT min(a.priority), max(a.priority),
  bool_and((a.priority = 5) = (p.comorbidity_count = '4_plus'))
FROM dimensional.fact_consultant_allocation a JOIN source.patients p ON p.id = a.patient_id;

-- @ dimensional.yaml
-- > {When the consultant was released; NULL while the hold is still open at the end of the data}.
SELECT count(*) = (SELECT sum(active_cases) FROM source.consultants)
FROM dimensional.fact_consultant_allocation WHERE released_at IS NULL;

-- @ dimensional.yaml
-- > {a patient queued for a consultant or a bed of a specialty while every one of them was taken}.
SELECT (SELECT count(*) > 0 AND bool_and(taken = beds) FROM bed_waits)
  AND (SELECT count(*) > 0 AND bool_and(carried = capacity) FROM consultant_waits);

-- @ dimensional.yaml
-- > {a consultant for an inpatient_admission or an operation (the same word as the
--   fact_consultant_allocation row the wait ends in), or a ward_bed}.
SELECT list(DISTINCT w.allocation_reason ORDER BY w.allocation_reason)
    = ['inpatient_admission', 'operation', 'ward_bed']
  AND bool_and(a.allocation_reason = w.allocation_reason)
    FILTER (WHERE w.allocation_reason <> 'ward_bed')
FROM dimensional.fact_specialty_queue_wait w LEFT JOIN dimensional.fact_consultant_allocation a
  ON a.patient_id = w.patient_id AND a.allocated_at = w.left_at;

-- @ dimensional.yaml, source.yaml
-- > when they joined the queue, {} to {}; {the highest is taken first}
SELECT min(priority), max(priority),
  (SELECT count(*) = 0 FROM dimensional.fact_specialty_queue_wait w
    JOIN dimensional.fact_specialty_queue_wait o ON o.specialty_queue_id = w.specialty_queue_id
      AND o.enqueued_at < w.left_at AND o.left_at > w.left_at AND o.priority > w.priority)
FROM source.specialty_queue_waits;

-- @ dimensional.yaml
-- > {How long the patient waited on after getting the consultant or the bed, before care went ahead,
--   in nanoseconds: divide by 60e9 for minutes}. {} for a bed and for an operation.
SELECT (SELECT bool_and(abs(epoch(s.assigned_at - w.left_at) - w.acquired_delay_ns / 60e9 * 60) < 0.001)
    FROM dimensional.fact_specialty_queue_wait w JOIN dimensional.fact_ward_stay s
      ON s.patient_id = w.patient_id AND s.assigned_at BETWEEN w.left_at AND w.left_at + INTERVAL 1 DAY
    WHERE w.allocation_reason = 'inpatient_admission'),
  max(acquired_delay_ns)
FROM dimensional.fact_specialty_queue_wait WHERE allocation_reason IN ('ward_bed', 'operation');

-- @ dimensional.yaml
-- > one healthcare-associated-infection status ({clear or colonized}).
SELECT list(DISTINCT hai_status ORDER BY hai_status) = ['clear', 'colonized']
FROM dimensional.fact_hai_status;

-- @ dimensional.yaml
-- > {(patient_id, pathway_type, pathway_number) is one pass through a pathway (one attendance, spell
--   or referral)}, and {a care fact joins it on patient_id and pathway_number plus the pathway its
--   milestones belong to}.
SELECT
  (SELECT bool_and(first_number = 1 AND numbers = last_number) FROM (
    SELECT min(pathway_number) AS first_number, max(pathway_number) AS last_number,
      count(DISTINCT pathway_number) AS numbers
    FROM dimensional.fact_pathway_state GROUP BY patient_id, pathway_type)),
  (SELECT count(*) = 0 FROM source.clinical_events e ANTI JOIN dimensional.fact_pathway_state s
    ON s.patient_id = e.patient_id AND s.pathway_number = e.pathway_number
      AND s.pathway_type = e.pathway);

-- @ dimensional.yaml
-- > {When the patient left the state, or started the pathway again; NULL on the interval still open at
--   the end of the data}.
SELECT bool_and(open_rows = 1) FROM (
  SELECT count(*) FILTER (WHERE exited_at IS NULL) AS open_rows
  FROM dimensional.fact_pathway_state GROUP BY patient_id, pathway_type
);

-- @ dimensional.yaml
-- > One row per Friends and Family Test outcome recorded: {a score, or no_response}.
SELECT list(DISTINCT outcome ORDER BY outcome)
  = ['good', 'neutral', 'no_response', 'poor', 'very_good', 'very_poor']
FROM dimensional.fact_fft_response;

-- @ base.yaml, source.yaml
-- > {NULL if they never had one}.
SELECT count(*) = 0 FROM source.patients
WHERE (ed_attendance_status IS NULL) <> (ed_attendance_count = 0)
  OR (inpatient_spell_status IS NULL) <> (inpatient_spell_count = 0)
  OR (outpatient_pathway_status IS NULL) <> (outpatient_pathway_count = 0)
  OR (diagnostic_request_status IS NULL) <> (diagnostic_request_count = 0)
  OR (cancer_pathway_status IS NULL) <> (cancer_pathway_count = 0)
  OR (surgical_pathway_status IS NULL) <> (surgical_pathway_count = 0)
  OR (post_discharge_followup_status IS NULL) <> (post_discharge_followup_count = 0)
  OR (fft_survey_status IS NULL) <> (fft_survey_count = 0);

-- @ base.yaml, source.yaml
-- > {How many times the patient has started}
-- As often as the pathway's passes, in each of four pathways.
SELECT bool_and(ed_attendance_count = ed AND inpatient_spell_count = spells
  AND diagnostic_request_count = tests AND fft_survey_count = surveys)
FROM source.patients p LEFT JOIN (
  SELECT patient_id, count(DISTINCT pathway_number) FILTER (WHERE pathway_type = 'ed_attendance') AS ed,
    count(DISTINCT pathway_number) FILTER (WHERE pathway_type = 'inpatient_spell') AS spells,
    count(DISTINCT pathway_number) FILTER (WHERE pathway_type = 'diagnostic_request') AS tests,
    count(DISTINCT pathway_number) FILTER (WHERE pathway_type = 'fft_survey') AS surveys
  FROM dimensional.fact_pathway_state GROUP BY 1
) ON patient_id = p.id;

-- @ base.yaml
-- > The patient's trust number (PAT_0000001); {every patient_id joins it, here and in the source
--   extract}.
SELECT (SELECT count(*) = 0 FROM base.clinical_events ANTI JOIN base.patients USING (patient_id))
  AND (SELECT count(*) = 0 FROM base.appointments ANTI JOIN base.patients USING (patient_id))
  AND (SELECT count(*) = 0 FROM base.patients b ANTI JOIN source.patients s ON s.id = b.patient_id);

-- @ base.yaml
-- > Integer key of this patient; {every patient_key joins it}.
SELECT (SELECT count(*) = 0 FROM base.clinical_events ANTI JOIN base.patients USING (patient_key))
  AND (SELECT count(*) = 0 FROM base.appointments ANTI JOIN base.patients USING (patient_key));

-- @ base.yaml
-- > Pre-rolled at arrival: {where an A&E attendance sends the patient}.
SELECT count(*) = 0 FROM base.patients p JOIN dimensional.fact_pathway_state s USING (patient_id)
WHERE s.pathway_type = 'ed_attendance' AND s.state IN ('admitted', 'discharged_home')
  AND (s.state = 'admitted') <> (p.admission_disposition = 'admit');

-- @ base.yaml
-- > Pre-rolled at arrival: {whether an A&E attendance orders a test}.
SELECT count(*) > 0 AND bool_and((diagnostic_required = 'req') = (diagnostic_request_count > 0))
FROM base.patients WHERE ed_attendance_count > 0;

-- @ base.yaml
-- > Pre-rolled at arrival: {whether an outpatient referral orders a test}.
SELECT count(*) > 0
  AND bool_and((outpatient_diagnostic_required = 'req') = (diagnostic_request_count > 0))
FROM base.patients WHERE outpatient_pathway_count > 0;

-- @ base.yaml
-- > Pre-rolled at arrival: {which kind of test a diagnostic request orders}.
SELECT count(*) > 0 AND bool_and(starts_with(p.diagnostic_test_type, t.test_type))
FROM dimensional.fact_diagnostic_test JOIN dimensional.dim_diagnostic_test t USING (diagnostic_test_id)
JOIN base.patients p USING (patient_id);

-- @ base.yaml
-- > Pre-rolled at arrival: {whether an outpatient referral also sends the patient down the cancer
--   pathway}.
SELECT count(*) > 0 AND bool_and((suspicious_finding = 'yes') = (cancer_pathway_count > 0))
FROM base.patients WHERE outpatient_pathway_count > 0;

-- @ base.yaml
-- > Pre-rolled at arrival, and {used by no pathway}: {the patients with pathway_type surgical are the
--   ones referred for surgery}.
-- As many of the patients who had no surgery were marked as of those who had.
SELECT abs(avg((surgical_indicated = 'yes')::INT) FILTER (WHERE surgical_pathway_count > 0)
    - avg((surgical_indicated = 'yes')::INT) FILTER (WHERE surgical_pathway_count = 0)) < 0.02,
  bool_and((pathway_type = 'surgical') = (surgical_pathway_count > 0))
FROM base.patients;

-- @ base.yaml
-- > {used by no pathway}: {it does not say which procedure the patient's operation was};
--   clinical_event_resources in the extract does.
-- The kind of operation drawn is spread over the patients of every condition alike, and most
-- operations are of another kind.
SELECT
  (SELECT max(share) - min(share) < 0.05 FROM (
    SELECT primary_condition, avg((procedure_code = 'hip_replacement')::INT) AS share
    FROM base.patients GROUP BY 1)),
  (SELECT avg((CASE p.procedure_code WHEN 'hip_replacement' THEN 'Total Hip Replacement'
      WHEN 'cholecystectomy' THEN 'Laparoscopic Cholecystectomy' WHEN 'appendectomy' THEN 'Appendicectomy'
      WHEN 'colonoscopy' THEN 'Therapeutic Colonoscopy' WHEN 'cardiac_cath' THEN 'Cardiac Catheterisation'
      END = r.name)::INT) < 0.1
    FROM source.clinical_events e
    JOIN source.clinical_event_resources x ON x.event_id = e.id AND x.resource_type = 'procedure'
    JOIN source.procedures r ON r.id = x.resource_id
    JOIN base.patients p USING (patient_id) WHERE e.event_type = 'surgery_performed');

-- @ base.yaml
-- > {whether the patient has been invited to the survey}.
SELECT bool_and((fft_invited = 'yes') = (fft_survey_count > 0)) FROM base.patients;

-- @ base.yaml
-- > {consultants of a specialty share one priority queue}.
SELECT max(queues) = 1 FROM (
  SELECT count(DISTINCT specialty_queue_key) AS queues FROM base.consultants GROUP BY main_specialty_code);

-- @ base.yaml, source.yaml
-- > {its beds are its capacity, so occupied_beds never exceeds total_beds}
SELECT bool_and((changes ->> '$.occupied_beds[1]')::INT <= total_beds)
  AND (SELECT bool_and(bed_capacity = total_beds) FROM base.wards)
FROM source.versions JOIN source.wards w ON w.id = item_id
WHERE item_type = 'ward' AND json_exists(changes, '$.occupied_beds');

-- @ base.yaml
-- > {wards of a specialty share one bed queue}.
SELECT max(queues) = 1 FROM (
  SELECT count(DISTINCT specialty_queue_key) AS queues FROM base.wards GROUP BY main_specialty_code);

-- @ base.yaml
-- > {equals total_beds}.
SELECT bool_and(bed_capacity = total_beds) FROM base.wards;

-- @ base.yaml
-- > {the extract's clinical_events, row for row}.
SELECT count(*) = (SELECT count(*) FROM source.clinical_events) AND count(*) = count(s.id)
FROM base.clinical_events b LEFT JOIN source.clinical_events s ON s.id = b.event_key
  AND s.occurred_at = b.occurred_at AND s.patient_id = b.patient_id AND s.pathway = b.pathway
  AND s.pathway_number = b.pathway_number AND s.event_type = b.event_type;

-- @ base.yaml
-- > {patient on every row}.
SELECT bool_and(subject_kind = 'patient') FROM base.clinical_events;

-- @ base.yaml, source.yaml
-- > Which pass through that pathway for this patient, from {}
SELECT min(pathway_number) FROM source.clinical_events;

-- @ base.yaml
-- > on every row: {the pathway state the event was recorded in}.
-- The stage is the state the patient was in at that instant, a waiting list's without its specialty.
SELECT bool_and(json_keys(context) = ['stage']) AND count(*) FILTER (WHERE EXISTS (
    FROM dimensional.fact_pathway_state s WHERE s.patient_id = e.patient_id
      AND s.pathway_type = e.pathway AND s.pathway_number = e.pathway_number
      AND s.entered_at <= e.occurred_at AND (s.exited_at IS NULL OR e.occurred_at <= s.exited_at)
      AND starts_with(s.state, e.context ->> '$.stage'))) = count(*)
FROM base.clinical_events e;

-- @ base.yaml
-- > {the extract's appointments, row for row}.
SELECT count(*) = (SELECT count(*) FROM source.appointments) AND count(*) = count(s.id)
FROM base.appointments b LEFT JOIN source.appointments s ON s.id = b.appointment_key
  AND s.patient_id = b.patient_id AND s.appointment_at = b.appointment_at AND s.status = b.status
  AND s.diary_type = b.diary_type AND s.diary_id = b.diary_key;

-- @ base.yaml
-- > Time the appointment was requested; {equals created_at}.
SELECT bool_and(requested_at = created_at) FROM base.appointments;

-- @ base.yaml, source.yaml
-- > {Confirmed appointments can open after}
SELECT count(*) > 0 FROM source.appointments
WHERE status = 'confirmed' AND appointment_at >= TIMESTAMP '2025-12-31';

-- @ base.yaml, source.yaml
-- > {confirmed, attended or no_show}.
SELECT list(DISTINCT status ORDER BY status) = ['attended', 'confirmed', 'no_show']
FROM source.appointments;

-- @ base.yaml, source.yaml
-- > {outpatient_clinic, cancer_clinic or operating_list}
SELECT list(DISTINCT diary_type ORDER BY diary_type)
  = ['cancer_clinic', 'operating_list', 'outpatient_clinic'] FROM source.appointments;

-- @ base.yaml
-- > {where a patient waits when every one of them is taken}.
SELECT (SELECT count(*) > 0 AND bool_and(taken = beds) FROM bed_waits)
  AND (SELECT count(*) > 0 AND bool_and(carried = capacity) FROM consultant_waits);

-- @ base.yaml
-- > The specialty queue a patient waits in {when every consultant of this specialty is busy}
SELECT count(*) > 0 AND bool_and(carried = capacity) FROM consultant_waits;

-- @ base.yaml
-- > The specialty queue a patient waits in {when every bed of this specialty is taken}
SELECT count(*) > 0 AND bool_and(taken = beds) FROM bed_waits;

-- @ base.yaml
-- > {priority on every row}.
SELECT bool_and(priority_rule = 'priority') FROM base.specialty_queues;

-- @ base.yaml
-- > What a request does when none is free; {queue on every row}.
SELECT bool_and(on_full = 'queue') FROM base.specialty_queues;

-- @ source.yaml
-- > The patient's trust number; {join target of every patient_id}.
SELECT count(*) = 0 FROM (
  SELECT patient_id FROM source.clinical_events UNION ALL SELECT patient_id FROM source.appointments
  UNION ALL SELECT patient_id FROM source.consultant_assignments
  UNION ALL SELECT patient_id FROM source.ward_stays
  UNION ALL SELECT patient_id FROM source.specialty_queue_waits
) r ANTI JOIN source.patients p ON p.id = r.patient_id;

-- @ source.yaml
-- > {a patient who finds every one of them taken waits here}.
SELECT (SELECT count(*) > 0 AND bool_and(taken = beds) FROM bed_waits)
  AND (SELECT count(*) > 0 AND bool_and(carried = capacity) FROM consultant_waits);

-- @ source.yaml
-- > Position of this resource among its event's, from {}.
SELECT min(sequence_number) FROM source.clinical_event_resources;

-- @ source.yaml
-- > What the resource was used as: {dx_test, admitted_meds, surgery_procedure or surgery_theatre}.
SELECT list(DISTINCT role ORDER BY role)
  = ['admitted_meds', 'dx_test', 'surgery_procedure', 'surgery_theatre']
FROM source.clinical_event_resources;

-- @ source.yaml
-- > Which table resource_id joins: {diagnostic_test, medication, procedure or theatre}.
SELECT list(DISTINCT resource_type ORDER BY resource_type)
  = ['diagnostic_test', 'medication', 'procedure', 'theatre']
FROM source.clinical_event_resources;

-- @ source.yaml
-- > ({ed_attendance:arrived:..., inpatient_spell:admission_triage:...,
--   surgical_pathway:surgery_day:...}).
SELECT list_sort(list(DISTINCT regexp_extract(allocation_reason, '^\w+:\w+')))
  = ['ed_attendance:arrived', 'inpatient_spell:admission_triage', 'surgical_pathway:surgery_day']
FROM source.consultant_assignments;

-- @ source.yaml
-- > The patient's clinical priority, {} to {}.
SELECT min(priority), max(priority) FROM (
  SELECT priority FROM source.consultant_assignments UNION ALL SELECT priority FROM source.ward_stays);

-- @ source.yaml
-- > {a consultant assignment that ends the wait carries the same allocation_reason}.
SELECT count(*) > 0 AND bool_and(a.allocation_reason = w.allocation_reason)
FROM source.specialty_queue_waits w
JOIN source.specialty_queues q ON q.id = w.specialty_queue_id AND q.waiting_for = 'consultant'
LEFT JOIN source.consultant_assignments a ON a.patient_id = w.patient_id AND a.assigned_at = w.left_at;

-- @ source.yaml
-- > {How long the patient waited on after getting the consultant or the bed, before care went ahead,
--   in nanoseconds}; {} for a bed and for an operation.
SELECT (SELECT bool_and(abs(epoch(s.assigned_at - w.left_at) - w.acquired_delay_ns / 1e9) < 0.001)
    FROM source.specialty_queue_waits w JOIN source.ward_stays s
      ON s.patient_id = w.patient_id AND s.assigned_at BETWEEN w.left_at AND w.left_at + INTERVAL 1 DAY
    WHERE w.allocation_reason LIKE 'inpatient_spell:admission_triage%'),
  max(acquired_delay_ns)
FROM source.specialty_queue_waits
WHERE allocation_reason NOT LIKE 'inpatient_spell:admission_triage%';

-- @ README.md
-- no query: what the repository and the commands hold and do, or a name, checked by reading
-- > Six configs read the same data.
-- > maps the older nhs warehouse's 31 table names onto this one
-- > Every command reads one emit
-- > (Type 2,
-- > the three diary dims
-- > The A&E 4-hour standard, length of stay and bed occupancy, the DM01 diagnostic wait, the
--   62-day cancer standard and the two-week wait ([retired as a standard on 1 October 2023]
-- > two joins, `nhs.appointment` and `nhs.clinical_event` to `nhs.patient`
-- > double-keyed appointments
-- > `defects.json` names every defect
-- > what it keeps, what it drops and why
-- > never writes over an earlier one
-- > no `rebase:` is needed
-- > three bed queries that must return nothing
-- > `dim_patient` is Type 2

-- @ README-overview.md
-- no query: the two things the sentences after it say
-- > Two things to know before you count.

-- @ README-overlay.md
-- no query: a national standard, target or benchmark of the NHS, or its name
-- > **The true 4-hour standard.** The old data had no ED departure event
-- > **A&E 4-hour standard** — [target: 78% by March 2026, 95% constitutional]
-- > **Cancer 28-day Faster Diagnosis Standard** — [target: 75%, rising to 80% by March 2026]
-- > milestone's (28 days).
-- > The 62-day standard runs from the same referral to the first treatment.
-- > The two-week wait, from the referral to `cancer_first_seen` (14 days)
-- > within 28 days
-- > **Diagnostic 6-week wait (DM01)** — [target: ≥99% within 42 days]
-- > **30-day emergency readmission rate** — [benchmark: 12–14%]
-- > [discontinued Feb 2020]
-- > [national positive rate typically ~85–90%]
-- > **Bed occupancy vs the 85% standard** — NHS guidance treats sustained occupancy above 85% as a
--   risk marker
-- > ward-days are above 85%
-- > The 4-hour clock's end for admitted patients

-- @ README-overlay.md
-- no query: the older warehouse and practice track, which are not in this repository
-- > an older build (base format 12) and differs from this export**: its all-pathway journey table
--   `fact_pathway_state` keeps its name here but its `episode_id` is three columns (`patient_id`,
--   `pathway_type`, `pathway_number`), its one appointment-book dimension is three here
-- > every clock below is computed from two instants. The mapping of its 31 table names
-- > Three of that track's documented limitations
-- > The old track could only count assignments per bed

-- @ README-overlay.md
-- no query: how a metric or the reference query is defined, or how to write a query
-- > there is no monthly A&E percentage, no readmission rate, no occupancy census, no income summary
-- > `admission` milestone in `fact_admitted_care` within 30 days
-- > The two disagree by design (see the ambiguities)
-- > the computed 30-day window over discharges and admissions
-- > come more than 30 days after the discharge
-- > all recorded outcomes, outcomes excluding `no_response`, or all invitations (`fact_fft`). Three
--   defensible rates.
-- > Beds: three queries that return nothing
-- > A wait can also end without a hold, three ways
-- > without the full three-predicate interval join
-- > so a utilisation query must not cap at 100%
-- > join each fk to its own dimension, never the three dimensions to each other on id
-- > Comparing whole-table counts across the two "systems" is a scope error

-- @ dimensional.yaml, base.yaml, source.yaml
-- no query: the clinic's NHS name, and the day NHS England retired the standard
-- > (the two-week wait, retired as a standard on 1 October 2023)

-- @ README-overlay.md
-- > It is not in minutes because {no admission wait's delay is a whole number of them}.
SELECT bool_and(acquired_delay_ns % 60000000000 <> 0)
FROM dimensional.fact_specialty_queue_wait WHERE allocation_reason = 'inpatient_admission';

-- @ dimensional.yaml, source.yaml
-- > It is not in minutes because {no other delay is a whole number of them}.
SELECT bool_and(acquired_delay_ns % 60000000000 <> 0) FILTER (WHERE acquired_delay_ns <> 0)
FROM source.specialty_queue_waits;

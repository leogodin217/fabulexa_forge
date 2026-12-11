# nhs / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| appointments | 9668 | 8 | 9668 |
| cancer_clinics | 5 | 13 | 5 |
| clinical_event_resources | 21342 | 5 | 18361 |
| clinical_events | 119971 | 5 | 119968 |
| consultant_assignments | 12979 | 7 | 30 |
| consultants | 30 | 13 | 30 |
| diagnostic_tests | 12 | 11 | 12 |
| medications | 10 | 10 | 10 |
| operating_lists | 5 | 13 | 5 |
| outpatient_clinics | 5 | 13 | 5 |
| patients | 15481 | 42 | 15481 |
| procedures | 30 | 12 | 30 |
| specialty_queue_waits | 52 | 8 | 2 |
| specialty_queues | 11 | 9 | 11 |
| theatres | 5 | 10 | 5 |
| versions | 244047 | 6 | 244047 |
| ward_stays | 2864 | 6 | 10 |
| wards | 10 | 15 | 10 |

## Signatures

- cancer_clinics.deactivated_at: 100 % NULL
- cancer_clinics.min_lead_ns: 100 % NULL
- cancer_clinics.working_window: 100 % NULL
- clinical_event_resources: 21342 rows over 18361 distinct event_id
- clinical_events: 119971 rows over 119968 distinct id
- consultant_assignments: 12979 rows over 30 distinct consultant_id
- consultants.deactivated_at: 100 % NULL
- diagnostic_tests.deactivated_at: 100 % NULL
- medications.deactivated_at: 100 % NULL
- operating_lists.deactivated_at: 100 % NULL
- operating_lists.min_lead_ns: 100 % NULL
- operating_lists.working_window: 100 % NULL
- outpatient_clinics.deactivated_at: 100 % NULL
- outpatient_clinics.min_lead_ns: 100 % NULL
- outpatient_clinics.working_window: 100 % NULL
- patients.deactivated_at: 99.5 % NULL
- patients.state__ed_attendance: 57.3 % NULL
- patients.state__inpatient_spell: 87.0 % NULL
- patients.state__outpatient_pathway: 65.0 % NULL
- patients.state__diagnostic_request: 69.6 % NULL
- patients.state__cancer_pathway: 84.6 % NULL
- patients.state__surgical_pathway: 87.8 % NULL
- patients.state__post_discharge_followup: 87.4 % NULL
- patients.state__fft_survey: 87.8 % NULL
- procedures.deactivated_at: 100 % NULL
- specialty_queue_waits: 52 rows over 2 distinct specialty_queue_id
- specialty_queues.deactivated_at: 100 % NULL
- theatres.deactivated_at: 100 % NULL
- ward_stays: 2864 rows over 10 distinct ward_id
- wards.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### cancer_clinics

- deactivated_at (TIMESTAMP): 100.0 %
- min_lead_ns (BIGINT): 100.0 %
- working_window (VARCHAR): 100.0 %

### consultants

- deactivated_at (TIMESTAMP): 100.0 %

### diagnostic_tests

- deactivated_at (TIMESTAMP): 100.0 %

### medications

- deactivated_at (TIMESTAMP): 100.0 %

### operating_lists

- deactivated_at (TIMESTAMP): 100.0 %
- min_lead_ns (BIGINT): 100.0 %
- working_window (VARCHAR): 100.0 %

### outpatient_clinics

- deactivated_at (TIMESTAMP): 100.0 %
- min_lead_ns (BIGINT): 100.0 %
- working_window (VARCHAR): 100.0 %

### patients

- deactivated_at (TIMESTAMP): 99.5 %
- state__ed_attendance (VARCHAR): 57.3 %
- state__inpatient_spell (VARCHAR): 87.0 %
- state__outpatient_pathway (VARCHAR): 65.0 %
- state__diagnostic_request (VARCHAR): 69.6 %
- state__cancer_pathway (VARCHAR): 84.6 %
- state__surgical_pathway (VARCHAR): 87.8 %
- state__post_discharge_followup (VARCHAR): 87.4 %
- state__fft_survey (VARCHAR): 87.8 %

### procedures

- deactivated_at (TIMESTAMP): 100.0 %

### specialty_queues

- deactivated_at (TIMESTAMP): 100.0 %

### theatres

- deactivated_at (TIMESTAMP): 100.0 %

### wards

- deactivated_at (TIMESTAMP): 100.0 %

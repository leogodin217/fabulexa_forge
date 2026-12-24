# nhs / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| appointments | 9580 | 8 | 9580 |
| cancer_clinics | 5 | 13 | 5 |
| clinical_event_resources | 21844 | 5 | 18798 |
| clinical_events | 119760 | 5 | 119757 |
| consultant_assignments | 13130 | 7 | 33 |
| consultants | 33 | 13 | 33 |
| diagnostic_tests | 12 | 11 | 12 |
| medications | 10 | 10 | 10 |
| operating_lists | 5 | 13 | 5 |
| outpatient_clinics | 5 | 13 | 5 |
| patients | 15359 | 42 | 15359 |
| procedures | 30 | 12 | 30 |
| specialty_queue_waits | 42 | 8 | 2 |
| specialty_queues | 12 | 8 | 12 |
| theatres | 5 | 10 | 5 |
| versions | 245332 | 6 | 245332 |
| ward_stays | 2843 | 6 | 10 |
| wards | 10 | 15 | 10 |

## Signatures

- cancer_clinics.deactivated_at: 100 % NULL
- cancer_clinics.min_lead_days: 100 % NULL
- cancer_clinics.working_window: 100 % NULL
- clinical_event_resources: 21844 rows over 18798 distinct event_id
- clinical_events: 119760 rows over 119757 distinct id
- consultant_assignments: 13130 rows over 33 distinct consultant_id
- consultants.deactivated_at: 100 % NULL
- diagnostic_tests.deactivated_at: 100 % NULL
- medications.deactivated_at: 100 % NULL
- operating_lists.deactivated_at: 100 % NULL
- operating_lists.min_lead_days: 100 % NULL
- operating_lists.working_window: 100 % NULL
- outpatient_clinics.deactivated_at: 100 % NULL
- outpatient_clinics.min_lead_days: 100 % NULL
- outpatient_clinics.working_window: 100 % NULL
- patients.deactivated_at: 99.5 % NULL
- patients.ed_attendance_status: 57.2 % NULL
- patients.inpatient_spell_status: 87.0 % NULL
- patients.outpatient_pathway_status: 65.1 % NULL
- patients.diagnostic_request_status: 69.5 % NULL
- patients.cancer_pathway_status: 84.7 % NULL
- patients.surgical_pathway_status: 87.8 % NULL
- patients.post_discharge_followup_status: 87.5 % NULL
- patients.fft_survey_status: 87.9 % NULL
- procedures.deactivated_at: 100 % NULL
- specialty_queue_waits: 42 rows over 2 distinct specialty_queue_id
- specialty_queues.deactivated_at: 100 % NULL
- theatres.deactivated_at: 100 % NULL
- ward_stays: 2843 rows over 10 distinct ward_id
- wards.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### cancer_clinics

- deactivated_at (TIMESTAMP): 100.0 %
- min_lead_days (BIGINT): 100.0 %
- working_window (VARCHAR): 100.0 %

### consultants

- deactivated_at (TIMESTAMP): 100.0 %

### diagnostic_tests

- deactivated_at (TIMESTAMP): 100.0 %

### medications

- deactivated_at (TIMESTAMP): 100.0 %

### operating_lists

- deactivated_at (TIMESTAMP): 100.0 %
- min_lead_days (BIGINT): 100.0 %
- working_window (VARCHAR): 100.0 %

### outpatient_clinics

- deactivated_at (TIMESTAMP): 100.0 %
- min_lead_days (BIGINT): 100.0 %
- working_window (VARCHAR): 100.0 %

### patients

- deactivated_at (TIMESTAMP): 99.5 %
- ed_attendance_status (VARCHAR): 57.2 %
- inpatient_spell_status (VARCHAR): 87.0 %
- outpatient_pathway_status (VARCHAR): 65.1 %
- diagnostic_request_status (VARCHAR): 69.5 %
- cancer_pathway_status (VARCHAR): 84.7 %
- surgical_pathway_status (VARCHAR): 87.8 %
- post_discharge_followup_status (VARCHAR): 87.5 %
- fft_survey_status (VARCHAR): 87.9 %

### procedures

- deactivated_at (TIMESTAMP): 100.0 %

### specialty_queues

- deactivated_at (TIMESTAMP): 100.0 %

### theatres

- deactivated_at (TIMESTAMP): 100.0 %

### wards

- deactivated_at (TIMESTAMP): 100.0 %

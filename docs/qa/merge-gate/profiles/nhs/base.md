# nhs / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| appointments | 9580 | 16 | 9580 |
| cancer_clinics | 5 | 12 | 5 |
| clinical_events | 119757 | 11 | 119757 |
| consultants | 33 | 13 | 33 |
| diagnostic_tests | 12 | 11 | 12 |
| engine__pairing | 0 | 11 | 0 |
| engine__waiter | 0 | 23 | 0 |
| medications | 10 | 10 | 10 |
| operating_lists | 5 | 12 | 5 |
| outpatient_clinics | 5 | 12 | 5 |
| patients | 15359 | 50 | 15359 |
| procedures | 30 | 12 | 30 |
| specialty_queues | 12 | 8 | 12 |
| theatres | 5 | 10 | 5 |
| wards | 10 | 16 | 10 |

## Signatures

- appointments.deactivated_at: 100 % NULL
- appointments.rebooked_from_key: 100 % NULL
- appointments.rebooked_to: 100 % NULL
- appointments.rebooked_to_kind: 100 % NULL
- appointments.rebooked_to_key: 100 % NULL
- cancer_clinics.deactivated_at: 100 % NULL
- cancer_clinics.min_lead_ns: 100 % NULL
- cancer_clinics.working_window: 100 % NULL
- clinical_events.deactivated_at: 100 % NULL
- consultants.deactivated_at: 100 % NULL
- diagnostic_tests.deactivated_at: 100 % NULL
- engine__pairing: 0 rows
- engine__waiter: 0 rows
- medications.deactivated_at: 100 % NULL
- operating_lists.deactivated_at: 100 % NULL
- operating_lists.min_lead_ns: 100 % NULL
- operating_lists.working_window: 100 % NULL
- outpatient_clinics.deactivated_at: 100 % NULL
- outpatient_clinics.min_lead_ns: 100 % NULL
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
- specialty_queues.deactivated_at: 100 % NULL
- theatres.deactivated_at: 100 % NULL
- wards.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### appointments

- deactivated_at (TIMESTAMP): 100.0 %
- rebooked_from_key (BIGINT): 100.0 %
- rebooked_to (VARCHAR): 100.0 %
- rebooked_to_kind (VARCHAR): 100.0 %
- rebooked_to_key (BIGINT): 100.0 %

### cancer_clinics

- deactivated_at (TIMESTAMP): 100.0 %
- min_lead_ns (BIGINT): 100.0 %
- working_window (VARCHAR): 100.0 %

### clinical_events

- deactivated_at (TIMESTAMP): 100.0 %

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

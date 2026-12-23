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
- patients.state__ed_attendance: 57.2 % NULL
- patients.state__inpatient_spell: 87.0 % NULL
- patients.state__outpatient_pathway: 65.1 % NULL
- patients.state__diagnostic_request: 69.5 % NULL
- patients.state__cancer_pathway: 84.7 % NULL
- patients.state__surgical_pathway: 87.8 % NULL
- patients.state__post_discharge_followup: 87.5 % NULL
- patients.state__fft_survey: 87.9 % NULL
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
- state__ed_attendance (VARCHAR): 57.2 %
- state__inpatient_spell (VARCHAR): 87.0 %
- state__outpatient_pathway (VARCHAR): 65.1 %
- state__diagnostic_request (VARCHAR): 69.5 %
- state__cancer_pathway (VARCHAR): 84.7 %
- state__surgical_pathway (VARCHAR): 87.8 %
- state__post_discharge_followup (VARCHAR): 87.5 %
- state__fft_survey (VARCHAR): 87.9 %

### procedures

- deactivated_at (TIMESTAMP): 100.0 %

### specialty_queues

- deactivated_at (TIMESTAMP): 100.0 %

### theatres

- deactivated_at (TIMESTAMP): 100.0 %

### wards

- deactivated_at (TIMESTAMP): 100.0 %

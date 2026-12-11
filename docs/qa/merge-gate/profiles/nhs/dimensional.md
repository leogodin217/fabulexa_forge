# nhs / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_cancer_clinic | 5 | 2 | 5 |
| dim_consultant | 30 | 6 | 30 |
| dim_date | 1096 | 13 | 1096 |
| dim_diagnostic_test | 12 | 7 | 12 |
| dim_medication | 10 | 6 | 10 |
| dim_operating_list | 5 | 2 | 5 |
| dim_outpatient_clinic | 5 | 2 | 5 |
| dim_patient | 55298 | 20 | 15481 |
| dim_procedure | 30 | 8 | 30 |
| dim_specialty_queue | 11 | 5 | 11 |
| dim_theatre | 5 | 6 | 5 |
| dim_ward | 10 | 8 | 10 |
| fact_admitted_care | 16716 | 6 | 16716 |
| fact_booking | 9668 | 9 | 9668 |
| fact_cancer_pathway | 8337 | 6 | 8337 |
| fact_cancer_pathway_state | 32974 | 5 | 15481 |
| fact_consultant_allocation | 12979 | 9 | 30 |
| fact_consultant_caseload | 25808 | 5 | 30 |
| fact_diagnostic_request_state | 42727 | 5 | 15481 |
| fact_diagnostic_test | 10641 | 6 | 10641 |
| fact_diagnostics | 15959 | 6 | 15959 |
| fact_ed_attendance_state | 58621 | 5 | 15481 |
| fact_emergency_care | 34513 | 6 | 34513 |
| fact_fft | 2338 | 6 | 2338 |
| fact_fft_response | 2208 | 4 | 1871 |
| fact_fft_survey_state | 20132 | 5 | 15481 |
| fact_hai_status | 19914 | 5 | 15481 |
| fact_inpatient_spell_state | 31512 | 5 | 15481 |
| fact_medication_administration | 5844 | 6 | 2864 |
| fact_outpatient | 10626 | 6 | 10626 |
| fact_outpatient_pathway_state | 40743 | 5 | 15481 |
| fact_patient_intake | 17496 | 6 | 17496 |
| fact_patient_intake_state | 34992 | 5 | 15481 |
| fact_patient_status | 46325 | 5 | 15481 |
| fact_post_discharge | 2760 | 6 | 2760 |
| fact_post_discharge_followup_state | 23893 | 5 | 15481 |
| fact_procedure | 3371 | 6 | 3371 |
| fact_specialty_queue_wait | 52 | 9 | 2 |
| fact_surgical_pathway | 10112 | 6 | 10112 |
| fact_surgical_pathway_state | 25555 | 5 | 15481 |
| fact_theatre_session | 1486 | 6 | 1486 |
| fact_waiting_list_deterioration | 1111 | 6 | 1111 |
| fact_ward_stay | 2864 | 7 | 10 |

## Signatures

- dim_patient: 55298 rows over 15481 distinct patient_id
- fact_booking.outpatient_clinic_id: 44.0 % NULL
- fact_booking.cancer_clinic_id: 75.4 % NULL
- fact_booking.operating_list_id: 80.6 % NULL
- fact_cancer_pathway_state.state: 46.9 % NULL
- fact_cancer_pathway_state.left_at: 46.9 % NULL
- fact_cancer_pathway_state: 32974 rows over 15481 distinct patient_id
- fact_consultant_allocation: 12979 rows over 30 distinct consultant_id
- fact_consultant_caseload: 25808 rows over 30 distinct consultant_id
- fact_diagnostic_request_state.state: 36.2 % NULL
- fact_diagnostic_request_state.left_at: 36.2 % NULL
- fact_diagnostic_request_state: 42727 rows over 15481 distinct patient_id
- fact_ed_attendance_state: 58621 rows over 15481 distinct patient_id
- fact_fft_response: 2208 rows over 1871 distinct patient_id
- fact_fft_survey_state.state: 76.9 % NULL
- fact_fft_survey_state.left_at: 76.9 % NULL
- fact_fft_survey_state: 20132 rows over 15481 distinct patient_id
- fact_hai_status.exited_at: 77.7 % NULL
- fact_hai_status: 19914 rows over 15481 distinct patient_id
- fact_inpatient_spell_state.state: 49.1 % NULL
- fact_inpatient_spell_state.left_at: 49.1 % NULL
- fact_inpatient_spell_state: 31512 rows over 15481 distinct patient_id
- fact_medication_administration: 5844 rows over 2864 distinct event_id
- fact_outpatient_pathway_state.state: 38.0 % NULL
- fact_outpatient_pathway_state.left_at: 38.0 % NULL
- fact_outpatient_pathway_state: 40743 rows over 15481 distinct patient_id
- fact_patient_intake_state.left_at: 44.2 % NULL
- fact_patient_intake_state: 34992 rows over 15481 distinct patient_id
- fact_patient_status.exited_at: 33.4 % NULL
- fact_patient_status: 46325 rows over 15481 distinct patient_id
- fact_post_discharge_followup_state.state: 64.8 % NULL
- fact_post_discharge_followup_state.left_at: 64.8 % NULL
- fact_post_discharge_followup_state: 23893 rows over 15481 distinct patient_id
- fact_specialty_queue_wait: 52 rows over 2 distinct specialty_queue_id
- fact_surgical_pathway_state.state: 60.6 % NULL
- fact_surgical_pathway_state.left_at: 60.6 % NULL
- fact_surgical_pathway_state: 25555 rows over 15481 distinct patient_id
- fact_ward_stay: 2864 rows over 10 distinct ward_id

## Columns over 30 % NULL

### fact_booking

- outpatient_clinic_id (BIGINT): 44.0 %
- cancer_clinic_id (BIGINT): 75.4 %
- operating_list_id (BIGINT): 80.6 %

### fact_cancer_pathway_state

- state (VARCHAR): 46.9 %
- left_at (TIMESTAMP): 46.9 %

### fact_diagnostic_request_state

- state (VARCHAR): 36.2 %
- left_at (TIMESTAMP): 36.2 %

### fact_fft_survey_state

- state (VARCHAR): 76.9 %
- left_at (TIMESTAMP): 76.9 %

### fact_hai_status

- exited_at (TIMESTAMP): 77.7 %

### fact_inpatient_spell_state

- state (VARCHAR): 49.1 %
- left_at (TIMESTAMP): 49.1 %

### fact_outpatient_pathway_state

- state (VARCHAR): 38.0 %
- left_at (TIMESTAMP): 38.0 %

### fact_patient_intake_state

- left_at (TIMESTAMP): 44.2 %

### fact_patient_status

- exited_at (TIMESTAMP): 33.4 %

### fact_post_discharge_followup_state

- state (VARCHAR): 64.8 %
- left_at (TIMESTAMP): 64.8 %

### fact_surgical_pathway_state

- state (VARCHAR): 60.6 %
- left_at (TIMESTAMP): 60.6 %

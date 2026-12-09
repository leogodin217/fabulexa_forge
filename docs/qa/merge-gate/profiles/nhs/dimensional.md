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
| dim_patient | 54741 | 20 | 15313 |
| dim_procedure | 30 | 8 | 30 |
| dim_theatre | 5 | 6 | 5 |
| dim_ward | 10 | 8 | 10 |
| fact_admitted_care | 16562 | 6 | 16562 |
| fact_booking | 9554 | 9 | 9554 |
| fact_cancer_pathway | 8251 | 6 | 8251 |
| fact_cancer_pathway_state | 32597 | 5 | 15313 |
| fact_consultant_allocation | 12865 | 9 | 30 |
| fact_consultant_caseload | 25661 | 5 | 30 |
| fact_diagnostic_request_state | 42250 | 5 | 15313 |
| fact_diagnostic_test | 10523 | 6 | 10523 |
| fact_diagnostics | 15781 | 6 | 15781 |
| fact_ed_attendance_state | 58043 | 5 | 15313 |
| fact_emergency_care | 34184 | 6 | 34184 |
| fact_fft | 2315 | 6 | 2315 |
| fact_fft_response | 2192 | 4 | 1858 |
| fact_fft_survey_state | 19924 | 5 | 15313 |
| fact_hai_status | 19694 | 5 | 15313 |
| fact_inpatient_spell_state | 31179 | 5 | 15313 |
| fact_medication_administration | 5790 | 6 | 2837 |
| fact_outpatient | 10530 | 6 | 10530 |
| fact_outpatient_pathway_state | 40316 | 5 | 15313 |
| fact_patient_intake | 17308 | 6 | 17308 |
| fact_patient_intake_state | 34616 | 5 | 15313 |
| fact_patient_status | 45883 | 5 | 15313 |
| fact_post_discharge | 2729 | 6 | 2729 |
| fact_post_discharge_followup_state | 23634 | 5 | 15313 |
| fact_procedure | 3342 | 6 | 3342 |
| fact_surgical_pathway | 10026 | 6 | 10026 |
| fact_surgical_pathway_state | 25296 | 5 | 15313 |
| fact_theatre_session | 1482 | 6 | 1482 |
| fact_waiting_list_deterioration | 1078 | 6 | 1078 |
| fact_ward_stay | 2837 | 6 | 2837 |

## Signatures

- dim_patient: 54741 rows over 15313 distinct patient_id
- fact_booking.outpatient_clinic_id: 43.9 % NULL
- fact_booking.cancer_clinic_id: 75.5 % NULL
- fact_booking.operating_list_id: 80.6 % NULL
- fact_cancer_pathway_state.state: 47.0 % NULL
- fact_cancer_pathway_state.left_at: 47.0 % NULL
- fact_cancer_pathway_state: 32597 rows over 15313 distinct patient_id
- fact_consultant_allocation: 12865 rows over 30 distinct consultant_id
- fact_consultant_caseload: 25661 rows over 30 distinct consultant_id
- fact_diagnostic_request_state.state: 36.2 % NULL
- fact_diagnostic_request_state.left_at: 36.2 % NULL
- fact_diagnostic_request_state: 42250 rows over 15313 distinct patient_id
- fact_ed_attendance_state: 58043 rows over 15313 distinct patient_id
- fact_fft_response: 2192 rows over 1858 distinct patient_id
- fact_fft_survey_state.state: 76.9 % NULL
- fact_fft_survey_state.left_at: 76.9 % NULL
- fact_fft_survey_state: 19924 rows over 15313 distinct patient_id
- fact_hai_status.exited_at: 77.8 % NULL
- fact_hai_status: 19694 rows over 15313 distinct patient_id
- fact_inpatient_spell_state.state: 49.1 % NULL
- fact_inpatient_spell_state.left_at: 49.1 % NULL
- fact_inpatient_spell_state: 31179 rows over 15313 distinct patient_id
- fact_medication_administration: 5790 rows over 2837 distinct event_id
- fact_outpatient_pathway_state.state: 38.0 % NULL
- fact_outpatient_pathway_state.left_at: 38.0 % NULL
- fact_outpatient_pathway_state: 40316 rows over 15313 distinct patient_id
- fact_patient_intake_state.left_at: 44.2 % NULL
- fact_patient_intake_state: 34616 rows over 15313 distinct patient_id
- fact_patient_status.exited_at: 33.4 % NULL
- fact_patient_status: 45883 rows over 15313 distinct patient_id
- fact_post_discharge_followup_state.state: 64.8 % NULL
- fact_post_discharge_followup_state.left_at: 64.8 % NULL
- fact_post_discharge_followup_state: 23634 rows over 15313 distinct patient_id
- fact_surgical_pathway_state.state: 60.5 % NULL
- fact_surgical_pathway_state.left_at: 60.5 % NULL
- fact_surgical_pathway_state: 25296 rows over 15313 distinct patient_id

## Columns over 30 % NULL

### fact_booking

- outpatient_clinic_id (BIGINT): 43.9 %
- cancer_clinic_id (BIGINT): 75.5 %
- operating_list_id (BIGINT): 80.6 %

### fact_cancer_pathway_state

- state (VARCHAR): 47.0 %
- left_at (TIMESTAMP): 47.0 %

### fact_diagnostic_request_state

- state (VARCHAR): 36.2 %
- left_at (TIMESTAMP): 36.2 %

### fact_fft_survey_state

- state (VARCHAR): 76.9 %
- left_at (TIMESTAMP): 76.9 %

### fact_hai_status

- exited_at (TIMESTAMP): 77.8 %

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

- state (VARCHAR): 60.5 %
- left_at (TIMESTAMP): 60.5 %

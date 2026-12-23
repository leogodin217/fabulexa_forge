# nhs / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_cancer_clinic | 5 | 2 | 5 |
| dim_clinical_event | 119757 | 4 | 119757 |
| dim_consultant | 33 | 6 | 33 |
| dim_date | 1096 | 13 | 1096 |
| dim_diagnostic_test | 12 | 7 | 12 |
| dim_medication | 10 | 6 | 10 |
| dim_operating_list | 5 | 2 | 5 |
| dim_outpatient_clinic | 5 | 2 | 5 |
| dim_patient | 51209 | 20 | 15359 |
| dim_procedure | 30 | 8 | 30 |
| dim_specialty_queue | 12 | 4 | 12 |
| dim_theatre | 5 | 6 | 5 |
| dim_ward | 10 | 8 | 10 |
| fact_admitted_care | 16622 | 6 | 16622 |
| fact_booking | 9580 | 9 | 9580 |
| fact_cancer_pathway | 9186 | 6 | 9186 |
| fact_consultant_allocation | 13130 | 9 | 33 |
| fact_consultant_caseload | 26047 | 5 | 33 |
| fact_diagnostic_test | 10585 | 6 | 10585 |
| fact_diagnostics | 15872 | 6 | 15872 |
| fact_emergency_care | 34159 | 6 | 34159 |
| fact_fft | 1866 | 6 | 1866 |
| fact_fft_response | 1861 | 4 | 1861 |
| fact_hai_status | 15445 | 5 | 15359 |
| fact_medication_administration | 5889 | 6 | 2843 |
| fact_outpatient | 10699 | 6 | 10699 |
| fact_pathway_state | 187135 | 8 | 15359 |
| fact_patient_intake | 17333 | 6 | 17333 |
| fact_patient_status | 46614 | 5 | 15359 |
| fact_post_discharge | 2735 | 6 | 2735 |
| fact_procedure | 3623 | 6 | 3623 |
| fact_specialty_queue_wait | 42 | 9 | 2 |
| fact_surgical_pathway | 10869 | 8 | 10869 |
| fact_theatre_session | 1747 | 6 | 1747 |
| fact_waiting_list_deterioration | 416 | 6 | 416 |
| fact_ward_stay | 2843 | 7 | 10 |

## Signatures

- dim_patient: 51209 rows over 15359 distinct patient_id
- fact_booking.outpatient_clinic_id: 44.0 % NULL
- fact_booking.cancer_clinic_id: 75.5 % NULL
- fact_booking.operating_list_id: 80.5 % NULL
- fact_consultant_allocation: 13130 rows over 33 distinct consultant_id
- fact_consultant_caseload: 26047 rows over 33 distinct consultant_id
- fact_hai_status.exited_at: 99.4 % NULL
- fact_hai_status: 15445 rows over 15359 distinct patient_id
- fact_medication_administration: 5889 rows over 2843 distinct event_id
- fact_pathway_state: 187135 rows over 15359 distinct patient_id
- fact_patient_status.exited_at: 32.9 % NULL
- fact_patient_status: 46614 rows over 15359 distinct patient_id
- fact_specialty_queue_wait: 42 rows over 2 distinct specialty_queue_id
- fact_surgical_pathway.theatre_id: 83.9 % NULL
- fact_surgical_pathway.procedure_id: 66.7 % NULL
- fact_ward_stay: 2843 rows over 10 distinct ward_id

## Columns over 30 % NULL

### fact_booking

- outpatient_clinic_id (BIGINT): 44.0 %
- cancer_clinic_id (BIGINT): 75.5 %
- operating_list_id (BIGINT): 80.5 %

### fact_hai_status

- exited_at (TIMESTAMP): 99.4 %

### fact_patient_status

- exited_at (TIMESTAMP): 32.9 %

### fact_surgical_pathway

- theatre_id (VARCHAR): 83.9 %
- procedure_id (VARCHAR): 66.7 %

# nhs

## Identity

- base format 19
- runtime start: 2023-01-01T00:00:00+00:00
- branch `trunk`: parent null, forked_at null, slice_at 94608000000000000

## Tables

| table | category | rows |
|---|---|---:|
| `history` | fixed | 757011 |
| `records__cancer_clinic` | records | 5 |
| `records__consultant` | records | 30 |
| `records__diagnostic` | records | 12 |
| `records__engine__booking` | records | 9668 |
| `records__engine__decision` | records | 119968 |
| `records__engine__pairing` | records | 0 |
| `records__engine__queue` | records | 11 |
| `records__engine__waiter` | records | 0 |
| `records__medication` | records | 10 |
| `records__operating_list` | records | 5 |
| `records__outpatient_clinic` | records | 5 |
| `records__patient` | records | 15481 |
| `records__procedure` | records | 30 |
| `records__theatre` | records | 5 |
| `records__ward` | records | 10 |
| `membership__cancer_clinic__booking__free_list` | membership | 0 |
| `membership__cancer_clinic__booking__supply_modulations` | membership | 0 |
| `membership__consultant__capacity__holders` | membership | 12979 |
| `membership__engine__decision__bindings` | membership | 21342 |
| `membership__engine__queue__waiters` | membership | 52 |
| `membership__engine__waiter__priority_map` | membership | 0 |
| `membership__operating_list__booking__free_list` | membership | 0 |
| `membership__operating_list__booking__supply_modulations` | membership | 0 |
| `membership__outpatient_clinic__booking__free_list` | membership | 0 |
| `membership__outpatient_clinic__booking__supply_modulations` | membership | 0 |
| `membership__patient__roles__bound` | membership | 38562 |
| `membership__patient__roles__output` | membership | 1486 |
| `membership__ward__capacity__holders` | membership | 2864 |

Empty tables: `records__engine__pairing`, `records__engine__waiter`, `membership__cancer_clinic__booking__free_list`, `membership__cancer_clinic__booking__supply_modulations`, `membership__engine__waiter__priority_map`, `membership__operating_list__booking__free_list`, `membership__operating_list__booking__supply_modulations`, `membership__outpatient_clinic__booking__free_list`, `membership__outpatient_clinic__booking__supply_modulations`

## Types

### `cancer_clinic`

- tracked columns: `prop__booking__next_opening`
- capacity: booking
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `consultant`

- tracked columns: `prop__capacity__allocated`, `prop__capacity__queue`
- capacity: units
- gated: no
- shared_by: `main_specialty`
- origins:
  - `listed`: listed

### `diagnostic`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `medication`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `operating_list`

- tracked columns: `prop__booking__next_opening`
- capacity: booking
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `outpatient_clinic`

- tracked columns: `prop__booking__next_opening`
- capacity: booking
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `patient`

- tracked columns: `prop__state__patient_intake`, `prop__run__patient_intake`, `prop__state__ed_attendance`, `prop__run__ed_attendance`, `prop__state__inpatient_spell`, `prop__run__inpatient_spell`, `prop__state__outpatient_pathway`, `prop__run__outpatient_pathway`, `prop__state__diagnostic_request`, `prop__run__diagnostic_request`, `prop__state__cancer_pathway`, `prop__run__cancer_pathway`, `prop__state__surgical_pathway`, `prop__run__surgical_pathway`, `prop__state__post_discharge_followup`, `prop__run__post_discharge_followup`, `prop__state__fft_survey`, `prop__run__fft_survey`, `prop__status`, `prop__admission_count`, `prop__surgical_referred`, `prop__cancer_referred`, `prop__fft_outcome`, `prop__fft_invited`, `prop__hai_status`
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `arrives:patient_arrivals`: arrives

### `procedure`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `theatre`

- tracked columns: none
- capacity: none
- gated: no
- shared_by: none
- origins:
  - `listed`: listed

### `ward`

- tracked columns: `prop__capacity__allocated`, `prop__capacity__queue`
- capacity: units
- gated: no
- shared_by: `main_specialty`
- origins:
  - `listed`: listed

## Membership tables

| table | rows |
|---|---:|
| `membership__cancer_clinic__booking__free_list` | 0 |
| `membership__cancer_clinic__booking__supply_modulations` | 0 |
| `membership__consultant__capacity__holders` | 12979 |
| `membership__engine__decision__bindings` | 21342 |
| `membership__engine__queue__waiters` | 52 |
| `membership__engine__waiter__priority_map` | 0 |
| `membership__operating_list__booking__free_list` | 0 |
| `membership__operating_list__booking__supply_modulations` | 0 |
| `membership__outpatient_clinic__booking__free_list` | 0 |
| `membership__outpatient_clinic__booking__supply_modulations` | 0 |
| `membership__patient__roles__bound` | 38562 |
| `membership__patient__roles__output` | 1486 |
| `membership__ward__capacity__holders` | 2864 |

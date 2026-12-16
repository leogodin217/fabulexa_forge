# parent-child / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_group | 12 | 5 | 12 |
| fact_member | 27 | 9 | 27 |
| fact_member_journey | 27 | 7 | 27 |

## Signatures

- dim_group.label: 100 % NULL
- fact_member_journey.left_at: 100 % NULL

## Columns over 30 % NULL

### dim_group

- label (VARCHAR): 100.0 %

### fact_member_journey

- left_at (TIMESTAMP): 100.0 %

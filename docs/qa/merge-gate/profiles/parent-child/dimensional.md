# parent-child / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_group | 12 | 7 | 12 |
| fact_member | 27 | 9 | 27 |
| fact_member_membered | 27 | 5 | 27 |

## Signatures

- dim_group.label: 100 % NULL
- dim_group.valid_to: 100 % NULL
- fact_member_membered.left_at: 100 % NULL

## Columns over 30 % NULL

### dim_group

- label (VARCHAR): 100.0 %
- valid_to (TIMESTAMP): 100.0 %

### fact_member_membered

- left_at (TIMESTAMP): 100.0 %

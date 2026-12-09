# parent-child / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| group | 12 | 8 | 12 |
| member | 28 | 12 | 27 |
| versions | 28 | 6 | 28 |

## Signatures

- group.deactivated_at: 100 % NULL
- group.label: 100 % NULL
- member.deactivated_at: 100 % NULL
- member: 28 rows over 27 distinct id

## Columns over 30 % NULL

### group

- deactivated_at (TIMESTAMP): 100.0 %
- label (VARCHAR): 100.0 %

### member

- deactivated_at (TIMESTAMP): 100.0 %

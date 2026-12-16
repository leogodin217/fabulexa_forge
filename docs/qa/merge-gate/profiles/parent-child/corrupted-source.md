# parent-child / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| decision | 0 | 11 | 0 |
| group | 12 | 8 | 12 |
| member | 28 | 12 | 27 |
| pairing | 0 | 10 | 0 |
| versions | 28 | 6 | 28 |

## Signatures

- decision: 0 rows
- group.deactivated_at: 100 % NULL
- group.label: 100 % NULL
- member.deactivated_at: 100 % NULL
- member: 28 rows over 27 distinct id
- pairing: 0 rows

## Columns over 30 % NULL

### group

- deactivated_at (TIMESTAMP): 100.0 %
- label (VARCHAR): 100.0 %

### member

- deactivated_at (TIMESTAMP): 100.0 %
